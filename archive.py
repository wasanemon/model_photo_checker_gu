import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import cv2
import numpy as np
import catalog as gu


def home():
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/PhotoShelf"
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "PhotoShelf"
    return Path.home() / ".local/share/PhotoShelf"


def now():
    return datetime.now().isoformat(timespec="seconds")


class Archive:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(root / "shelf.sqlite", timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,name TEXT NOT NULL,refs TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
        CREATE TABLE IF NOT EXISTS history(stamp TEXT,region TEXT,status TEXT,message TEXT);
        CREATE TABLE IF NOT EXISTS photos(
         model TEXT,region TEXT,digest TEXT,kind TEXT,title TEXT,product TEXT,color TEXT,
         url TEXT,page TEXT,file TEXT,created TEXT,decision TEXT DEFAULT '',
         PRIMARY KEY(model,region,digest,product,color));
        CREATE TABLE IF NOT EXISTS trash(
         model TEXT,region TEXT,digest TEXT,PRIMARY KEY(model,region,digest));
        CREATE TEMP VIEW library AS
         SELECT p.rowid AS seq, p.*, t.digest IS NOT NULL AS trashed,
                (p.kind='ID' OR p.decision='keep') AS saved
         FROM photos p LEFT JOIN trash t USING(model,region,digest);
        """)

    def photo_counts(self):
        counts = {}
        for row in self.db.execute("""
            SELECT model, saved, COUNT(*) AS n FROM (
                SELECT DISTINCT model, region, digest, saved FROM library
                WHERE NOT trashed AND (saved OR decision!='hide')
            ) GROUP BY model, saved
        """):
            counts.setdefault(row["model"], [0, 0])[0 if row["saved"] else 1] = row["n"]
        return counts

    def remove_profile(self, mid, include_photos=False):
        with self.db:
            if self.db.execute("DELETE FROM profiles WHERE id=?", (mid,)).rowcount != 1:
                raise ValueError("このモデルはすでに削除されています。")
            if include_photos:
                self.db.execute(
                    "INSERT OR IGNORE INTO trash SELECT model,region,digest FROM photos WHERE model=?",
                    (mid,),
                )

    def set_trashed(self, row, trashed):
        # Use the gallery's identity across duplicate product/color placements.
        key = row["model"], row["region"], row["digest"]
        with self.db:
            if trashed:
                self.db.execute("INSERT OR IGNORE INTO trash VALUES (?,?,?)", key)
            else:
                self.db.execute(
                    "DELETE FROM trash WHERE model=? AND region=? AND digest=?", key
                )

    def get(self, k, default=None):
        row = self.db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, k, v):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v))
            )

    def profiles(self):
        return {
            r["id"]: (r["name"], json.loads(r["refs"]))
            for r in self.db.execute("SELECT * FROM profiles ORDER BY name")
        }

    def profile(self, mid, name, refs):
        if not re.fullmatch("[0-9]{1,12}", mid):
            raise ValueError("モデルIDを半角数字で入力してください。")
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO profiles VALUES (?,?,?)",
                (mid, name.strip() or "ID " + mid, json.dumps(refs)),
            )

    def log(self, region, status, msg):
        with self.db:
            self.db.execute(
                "INSERT INTO history VALUES (?,?,?,?)", (now(), region, status, msg)
            )

    def save(self, region, rows, links, raw):
        digest = hashlib.sha256(raw).hexdigest()
        suffix = (
            "jpg"
            if raw.startswith(b"\xff\xd8")
            else "png"
            if raw.startswith(b"\x89PNG")
            else "webp"
        )
        if (
            cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_REDUCED_COLOR_8)
            is None
        ):
            raise ValueError("画像が壊れています。")
        new = 0
        with self.db:
            for mid, kind, d, url, color in rows:
                path = Path("Photos") / mid / region / kind / (digest + "." + suffix)
                target = self.root / path
                if (
                    not target.exists()
                    or hashlib.sha256(target.read_bytes()).hexdigest() != digest
                ):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_suffix(".part")
                    tmp.write_bytes(raw)
                    tmp.replace(target)
                args = (
                    mid,
                    region,
                    digest,
                    kind,
                    d["name"],
                    d["productId"],
                    color,
                    url,
                    links.resolve(d, color),
                    str(path),
                    now(),
                )
                old = self.db.execute(
                    "SELECT 1 FROM photos WHERE model=? AND region=? AND digest=?",
                    (mid, region, digest),
                ).fetchone()
                self.db.execute(
                    """INSERT INTO photos(model,region,digest,kind,title,product,color,url,page,file,created)
                VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(model,region,digest,product,color) DO UPDATE SET
                title=excluded.title,page=excluded.page,url=excluded.url,
                kind=CASE WHEN excluded.kind='ID' THEN 'ID' ELSE kind END,
                file=CASE WHEN excluded.kind='ID' THEN excluded.file ELSE file END""",
                    args,
                )
                new += int(not old)
        return new


def selection(products, profiles, weekly):
    direct = defaultdict(list)
    other = defaultdict(list)
    tagged = defaultdict(set)
    entries = []
    for d in products:
        for url, ids, color, _ in gu.walk_images(d["images"]):
            entries.append((d, url, ids, color))
            for mid in sorted(ids & profiles.keys()):
                tagged[mid].add(d["productId"])
                direct[url].append((mid, "ID", d, url, color))
    known = {u for _, u, ids, _ in entries if ids}
    for mid, (_, paths) in profiles.items():
        if not paths:
            continue
        for d, u, ids, color in entries:
            if any(x[0] == mid for x in direct.get(u, ())):
                continue
            if weekly or (d["productId"] in tagged[mid] and u not in known):
                other[u].append((mid, "Candidates", d, u, color))
    return direct, other


def preview(url):
    u = urlsplit(url)
    query = dict(parse_qsl(u.query))
    query["width"] = "640"
    return urlunsplit(u._replace(query=urlencode(query)))


def process(store, net, region, products, progress, weekly):
    profiles = store.profiles()
    direct, other = selection(products, profiles, weekly)
    links = gu.Links(region, products)
    counts = [0, 0, 0]

    def originals(mapping, i, label):
        for url, raw in gu.parallel(net, sorted(mapping), net.read, progress, label):
            if not raw:
                counts[2] += 1
                continue
            try:
                counts[i] += store.save(region, mapping[url], links, raw)
            except ValueError:
                counts[2] += 1

    originals(direct, 0, "原寸写真を保存中")
    if other:
        from matching import Matcher

        progress("比較写真を確認中（初回は照合モデルを取得）")
        engine = Matcher(store.root)
        refs = {}
        for mid, (name, paths) in profiles.items():
            if paths:
                try:
                    refs[mid] = engine.reference(paths)
                except Exception:
                    counts[2] += 1
                    store.log(
                        region,
                        "要確認",
                        name + " の比較写真を開けないか、顔を1人に絞れません。",
                    )
        queue = [u for u, v in other.items() if any(x[0] in refs for x in v)]
        matches = {}
        for url, raw in gu.parallel(
            net,
            sorted(queue),
            lambda u: net.read(preview(u)),
            progress,
            "別カットを照合中",
        ):
            if not raw:
                counts[2] += 1
                continue
            try:
                vectors = engine.vectors(raw)
            except (ValueError, cv2.error):
                counts[2] += 1
                continue
            picked = [
                x
                for x in other[url]
                if x[0] in refs and engine.matches(refs[x[0]], vectors)
            ]
            if picked:
                matches[url] = picked
            if len(matches) >= 8:
                originals(matches, 1, "候補を保存中")
                matches.clear()
        originals(matches, 1, "候補を保存中")
    return counts


def scan(root, progress=print, event=None, product=None):
    event = event or threading.Event()
    store = Archive(root)
    if not store.profiles():
        raise ValueError("先にモデルを登録してください。")
    weekly = datetime.now().weekday() == 6 and store.get("weekly", True)
    regions = store.get("regions", ["JP", "US"])
    if product:
        r, k, _ = gu.parse_url(product)
        regions = [r]
    results = []
    for region in regions:
        if event.is_set():
            break
        net = gu.Network(event)

        def show(msg):
            progress(region + "   " + msg)

        try:
            show("商品一覧を確認中")
            keys = [k] if product else gu.keys(net, region)
            if not keys:
                raise ValueError("商品一覧が空です。")
            products = {}
            missed = 0
            for _, d in gu.parallel(
                net,
                keys,
                lambda key: gu.detail(net, region, key),
                show,
                "商品情報を取得中",
            ):
                if d is None:
                    missed += 1
                else:
                    products[(d["productId"], d["priceGroup"])] = d
            if not products or not any(
                ids
                for d in products.values()
                for _, ids, _, _ in gu.walk_images(d["images"])
            ):
                raise ValueError(
                    "モデル情報を確認できません。別の商品か後の時間にお試しください。"
                )
            primary, extra, errors = process(
                store, net, region, list(products.values()), show, weekly
            )
            msg = f"{len(products):,}ページ確認　新規 {primary}枚・候補 {extra}枚"
            status = "完了"
            if missed + errors:
                status = "一部未完了"
                msg += f"　未確認 {missed + errors}件"
        except gu.Cancelled:
            status, msg = "中断", "保存済みの写真は残っています。"
        except Exception as e:
            status = "未完了"
            msg = (
                str(e)[:160]
                if isinstance(e, (ValueError, RuntimeError))
                else "通信または保存に失敗しました。ネット接続・空き容量を確認してください。"
            )
        store.log(region, status, msg)
        results.append(f"{region} {status}　{msg}")
    store.db.close()
    return results
