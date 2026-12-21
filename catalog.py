"""Public product data, no login, no recursive site traversal."""

import gzip
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, parse_qs, urljoin

import requests

WEB = "https://www.gu-global.com"
API = WEB + "/jp/api/commerce/v5/ja/products"
BASE = {"JP": WEB + "/jp/ja/products/", "US": WEB + "/us/en/products/"}
MAP = WEB + "/us/en/sitemap_us-en_products.xml.gz"
KEY = re.compile(r"(E[0-9]{6}-[0-9]{3})/([0-9]{2})")
IMAGE = "https://image.uniqlo.com/GU/"


class Blocked(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


class Network:
    def __init__(self, event):
        self.event = event
        self.local = threading.local()
        self.block = threading.Event()

    def check(self):
        if self.event.is_set():
            raise Cancelled()
        if self.block.is_set():
            raise Blocked("アクセス制限のため中断しました。時間をおいてください。")

    def get(self, url, limit=20_000_000):
        if not url.startswith((WEB + "/", IMAGE)):
            raise ValueError("GU以外のURL")
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
        for i in range(3):
            self.check()
            try:
                with self.local.session.get(
                    url, allow_redirects=False, timeout=(8, 25), stream=True
                ) as r:
                    if r.status_code in (401, 403, 429):
                        self.block.set()
                        self.check()
                    if r.is_redirect:
                        return None, urljoin(url, r.headers["Location"])
                    if r.status_code >= 500 and i < 2:
                        self.event.wait(2**i)
                        continue
                    r.raise_for_status()
                    data = bytearray()
                    for chunk in r.iter_content(65536):
                        self.check()
                        data.extend(chunk)
                        if len(data) > limit:
                            raise ValueError("ファイルが大きすぎます")
                    return bytes(data), None
            except (requests.ConnectionError, requests.Timeout):
                if i == 2:
                    raise
                self.event.wait(2**i)

    def read(self, url):
        data, redirect = self.get(url)
        if redirect:
            raise ValueError("予期しない転送先")
        return data


def parse_url(url):
    u = urlsplit(url.strip())
    region = next((r for r, b in BASE.items() if url.strip().startswith(b)), None)
    if not region:
        raise ValueError("GU公式の日本版または米国版の商品URLを入力してください。")
    key = u.path.split("/products/", 1)[1].rstrip("/")
    if not KEY.fullmatch(key):
        raise ValueError("商品ページのURLを確認してください。")
    return region, key, parse_qs(u.query).get("colorDisplayCode", [None])[0]


def keys(net, region):
    if region == "US":
        data = net.read(MAP)
        if data.startswith(b"\x1f\x8b"):
            data = gzip.decompress(data)
        return sorted(
            {
                parse_url(n.text)[1]
                for n in ET.fromstring(data).findall("{*}url/{*}loc")
                if n.text and n.text.startswith(BASE["US"])
            }
        )
    all_keys = set()
    for code in (2256, 2257, 2258):
        n, total = 0, None
        seen = set()
        while total is None or n < total:
            doc = json.loads(
                net.read(f"{API}?path={code}&sort=1&offset={n}&limit=100")
            )["result"]
            page = doc["pagination"]
            if total is None:
                total = page["total"]
            if (
                not total
                or page["offset"] != n
                or total != page["total"]
                or len(doc["items"]) != min(100, total - n)
            ):
                raise ValueError("商品一覧が更新されました。再実行してください。")
            for x in doc["items"]:
                k = x["productId"] + "/" + x["priceGroup"]
                if not KEY.fullmatch(k) or k in seen:
                    raise ValueError("商品番号が重複しました。")
                seen.add(k)
            n += len(doc["items"])
        all_keys.update(seen)
    return sorted(all_keys)


def detail(net, region, key):
    if not KEY.fullmatch(key):
        raise ValueError("不正な商品番号")
    if region == "JP":
        pid, g = key.split("/")
        d = json.loads(net.read(f"{API}/{pid}/price-groups/{g}/details"))["result"]
    else:
        for _ in range(5):
            data, redirect = net.get(BASE["US"] + key)
            if not redirect:
                break
            reg, key, _ = parse_url(redirect)
            if reg != "US":
                raise ValueError("米国外への転送")
        else:
            raise ValueError("転送回数超過")
        text = data.decode()
        marker = '"pdpEntity":'
        obj, _ = json.JSONDecoder().raw_decode(
            text[text.rindex(marker) + len(marker) :].lstrip()
        )
        d = obj[key.replace("/", "-")]["product"]
    if d["productId"] + "/" + d["priceGroup"] != key or not d["images"]:
        raise ValueError("商品データが不正です")
    return {k: d[k] for k in ("productId", "priceGroup", "name", "images", "colors")}


def walk_images(obj, path=()):
    if isinstance(obj, list):
        for i, a in enumerate(obj):
            yield from walk_images(a, path + (str(i),))
    elif isinstance(obj, dict):
        u = obj.get("image") or obj.get("imageUrl")
        if isinstance(u, str) and u.startswith(IMAGE):
            ids = {
                str(m["modelId"]) for m in obj.get("model") or [] if m.get("modelId")
            }
            color = (
                path[1]
                if len(path) > 1 and path[0] == "main"
                else str(obj.get("colorCode") or "")
            )
            yield u, ids, color, "/".join(path)
        for k, x in obj.items():
            if k != "chip" and isinstance(x, (dict, list)):
                yield from walk_images(x, path + (k,))


def lookup(url):
    region, key, color = parse_url(url)
    product = detail(Network(threading.Event()), region, key)
    found = [
        (c, mid)
        for _, ids, c, slot in walk_images(product["images"])
        if slot.startswith("main/") and (not color or color == c)
        for mid in sorted(ids)
    ]
    if not found:
        raise ValueError(
            "この色のメイン写真にはIDがありません。別の着用写真のURLをお試しください。"
        )
    return product["name"], found


class Links:
    def __init__(self, region, details):
        self.region = region
        self.table = defaultdict(list)
        for d in details:
            colors = {
                c["displayCode"]
                for c in d["colors"]
                if c.get("display", {}).get("showFlag", True)
            }
            if colors:
                self.table[d["productId"][:7]].append(
                    (d["productId"], d["priceGroup"], d["name"], colors)
                )

    def resolve(self, d, color):
        pid = d["productId"]
        options = [
            (p, g)
            for p, g, name, cs in self.table[pid[:7]]
            if (not color or color in cs)
            and (p == pid or (color and name == d["name"]))
        ]
        same = [x for x in options if x[0] == pid]
        if same:
            target = min(same, key=lambda x: (x[1] != d["priceGroup"], x[1]))
        elif len(options) == 1:
            target = options[0]
        else:
            return ""
        return (
            BASE[self.region]
            + "/".join(target)
            + (f"?colorDisplayCode={color}" if color else "")
        )


def parallel(net, items, func, progress, label):
    """Bound the queue so stop/denied requests never start a whole catalog."""
    errors = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for pos in range(0, len(items), 12):
            net.check()
            tasks = [(x, pool.submit(func, x)) for x in items[pos : pos + 12]]
            for x, task in tasks:
                net.check()
                try:
                    value = task.result()
                except (Blocked, Cancelled):
                    raise
                except (requests.RequestException, KeyError, ValueError, TypeError):
                    errors += 1
                    if errors >= 16:
                        raise RuntimeError(f"{label}でエラーが続いたため中断しました。")
                    value = None
                yield x, value
            progress(f"{label}  {min(pos + 12, len(items)):,} / {len(items):,}")
            net.event.wait(0.12)
