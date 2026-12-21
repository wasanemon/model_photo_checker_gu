import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import archive
import app
import catalog
import schedule

IMG = catalog.IMAGE + "test.jpg"
EXAMPLE = {
    "name": "Item",
    "priceGroup": "00",
    "productId": "E000001-000",
    "colors": [{"displayCode": "07"}],
    "images": {
        "main": {"07": {"image": IMG, "model": [{"modelId": "11"}]}},
        "sub": [
            {"image": IMG + "?q=2"},
            {"image": IMG + "?q=3", "model": [{"modelId": "12"}]},
        ],
    },
}
URL = catalog.BASE["JP"] + "E000001-000/00?colorDisplayCode=07"


class Tests(unittest.TestCase):
    def test_input(self):
        self.assertEqual(catalog.parse_url(URL), ("JP", "E000001-000/00", "07"))
        for url in [
            URL.replace(".com/", ".com.invalid/"),
            URL.replace("/00", "/../00"),
            "file:///x",
        ]:
            with self.assertRaises(ValueError):
                catalog.parse_url(url)
        with patch("catalog.detail", return_value=EXAMPLE):
            self.assertEqual(catalog.lookup(URL), ("Item", [("07", "11")]))

    def test_no_photo_no_matching(self):
        direct, other = archive.selection([EXAMPLE], {"11": ("model", [])}, True)
        self.assertEqual(set(direct), {IMG})
        self.assertEqual(len(other), 0)

    def test_daily_and_weekly(self):
        profiles = {"11": ("A", ["a"]), "12": ("B", [])}
        direct, other = archive.selection([EXAMPLE], profiles, False)
        self.assertEqual(len(direct), 2)
        self.assertEqual(set(other), {IMG + "?q=2"})
        self.assertEqual(
            set(archive.selection([EXAMPLE], profiles, True)[1]),
            {IMG + "?q=2", IMG + "?q=3"},
        )

    def test_color(self):
        hidden = dict(
            EXAMPLE, colors=[{"displayCode": "07", "display": {"showFlag": False}}]
        )
        self.assertFalse(catalog.Links("JP", [hidden]).resolve(hidden, "07"))
        alt = dict(EXAMPLE, priceGroup="01")
        self.assertEqual(
            catalog.Links("JP", [hidden, alt]).resolve(hidden, "07"),
            URL.replace("/00?", "/01?"),
        )

    def test_scan_twice(self):
        with tempfile.TemporaryDirectory() as t:
            store = archive.Archive(Path(t))
            store.profile("11", "A", [])
            raw = cv2.imencode(".jpg", np.zeros((96, 72, 3), np.uint8))[1].tobytes()
            with patch(
                "catalog.Network.read",
                side_effect=lambda self_url: (
                    raw if self_url == IMG else json.dumps({"result": EXAMPLE}).encode()
                ),
            ):
                for _ in range(2):
                    result = app.checked_scan(Path(t), lambda x: None, product=URL)
                    self.assertIn("完了", result[0])
            self.assertEqual(len(list(Path(t).rglob("*.jpg"))), 1)
            self.assertEqual(
                store.db.execute("SELECT count(*) FROM photos").fetchone()[0], 1
            )
            store.db.close()

    def test_real_lock_rejects_overlap_and_releases_after_failure(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            with app.lock(root):
                with self.assertRaisesRegex(RuntimeError, "進行中"):
                    app.checked_scan(root, print)
            with patch("archive.scan", side_effect=ValueError("test failure")):
                with self.assertRaisesRegex(ValueError, "test failure"):
                    app.checked_scan(root, print)
            with app.lock(root):
                self.assertTrue((root / "monitor.lock").exists())
            self.assertFalse((root / "monitor.lock").exists())

    def test_schedule(self):
        self.assertEqual(schedule.command()[-1], "--scheduled")
        if os.name == "nt":
            with patch("schedule.run") as command:
                schedule.configure("09:05")
                self.assertIn("09:05", command.call_args.args)
                self.assertIn(
                    "--scheduled",
                    command.call_args.args[command.call_args.args.index("/TR") + 1],
                )


if __name__ == "__main__":
    unittest.main()
