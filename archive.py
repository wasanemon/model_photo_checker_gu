import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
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


def check_folder(folder):
    if not folder.is_dir():
        raise ValueError(
            f"写真の保存先が見つかりません。接続を確認してください。\n{folder}"
        )
    try:
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as exc:
        raise ValueError(
            f"保存先に書き込めません。権限と空き容量を確認してください。\n{folder}"
        ) from exc


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def photo_path(folder, relative):
    # Database paths retain the original Photos/ prefix across folder changes.
    suffix = Path(relative).relative_to("Photos")
    if not suffix.parts or ".." in suffix.parts:
        raise ValueError("写真のファイル名を確認してください。")
    return folder / suffix


def write_photo(folder, target, digest, raw):
    if not folder.is_dir():
        raise ValueError("保存先を接続してください。")
    if target.resolve() != target:
        raise ValueError(f"保存先にリンクが含まれています。\n{target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Never replace an unrelated existing file in a user-selected directory.
    if target.exists():
        if file_digest(target) != digest:
            raise ValueError(f"同名の別ファイルがあるため保存できません。\n{target}")
        return
    with target.open("xb") as stream:
        try:
            stream.write(raw)
            stream.flush()
            if file_digest(target) != digest:
                raise ValueError(f"写真のコピーを検証できませんでした。\n{target}")
        except Exception:
            stream.close()
            target.unlink(missing_ok=True)
            raise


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
        self.put_all({k: v})

    def put_all(self, settings):
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO settings VALUES (?,?)",
                [(k, json.dumps(v)) for k, v in settings.items()],
            )

    @property
    def default_folder(self):
        return (self.root / "Photos").resolve()

    @property
    def photo_folder(self):
        path = self.get("photo_folder")
        return Path(path) if path else self.default_folder

    def prepare_folder(self, folder, progress):
        source = self.photo_folder
        if folder == self.default_folder:
            folder.mkdir(exist_ok=True)
        if source in folder.parents or folder in source.parents:
            raise ValueError(
                "現在の保存先の内側や上位のフォルダは選べません。別のフォルダを選んでください。"
            )
        check_folder(folder)
        files = self.db.execute("SELECT DISTINCT file,digest FROM photos").fetchall()
        for i, (relative, digest) in enumerate(files, 1):
            if i == 1 or i % 10 == 0 or i == len(files):
                progress(f"写真をコピー・確認中　{i} / {len(files)} 枚")
            dest = photo_path(folder, relative)
            if dest.exists() and dest.resolve() == dest and file_digest(dest) == digest:
                continue
            original = photo_path(source, relative)
            if original.resolve() != original or not original.is_file():
                raise ValueError(f"コピー元の写真が見つかりません。\n{original}")
            raw = original.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError(f"コピー元の写真が変更されています。\n{original}")
            write_photo(folder, dest, digest, raw)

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
                folder = self.photo_folder
                if folder == self.default_folder:
                    folder.mkdir(exist_ok=True)
                write_photo(folder, photo_path(folder, path), digest, raw)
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
            if store.get("photo_folder"):
                check_folder(store.photo_folder)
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
