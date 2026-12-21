import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

import app
import archive


class StorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt = app.QApplication.instance() or app.QApplication([])
        cls.qt.setStyleSheet(app.STYLE)

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base = Path(t.name).resolve()
        self.new = base / "新しい 保存先"
        self.new.mkdir()
        self.root = base / "store"
        self.store = archive.Archive(self.root)
        self.addCleanup(self.store.db.close)
        self.store.profile("11", "Test", [])
        self.settings = dict(regions=["JP"], weekly=False, clock=None)
        self.photo = self.save(1)

    def save(self, value, kind="ID"):
        data = cv2.imencode(".png", np.full((96, 72, 3), value, np.uint8))[1].tobytes()
        item = ("11", kind, dict(name="Demo", productId="E000001-000"), "url", "07")
        self.store.save("JP", [item], Mock(resolve=Mock(return_value="")), data)
        return self.store.db.execute(
            "SELECT * FROM photos ORDER BY rowid DESC LIMIT 1"
        ).fetchone()

    def apply(self, folder):
        app.save_settings(self.root, folder, self.settings, lambda _: None)

    def test_change_restore_and_new_photos(self):
        candidate = self.save(2, "Candidates")
        self.store.set_trashed(self.photo, True)
        self.apply(self.new)
        self.assertEqual(self.store.photo_folder, self.new)
        for row in (self.photo, candidate):
            self.assertEqual(
                (self.root / row["file"]).read_bytes(),
                archive.photo_path(self.new, row["file"]).read_bytes(),
            )
        self.assertEqual(self.store.photo_counts(), {"11": [0, 1]})
        fresh = self.save(3)
        self.assertFalse((self.root / fresh["file"]).exists())
        self.apply(self.store.default_folder)
        self.assertEqual(
            archive.file_digest(self.root / fresh["file"]), fresh["digest"]
        )
        self.assertIsNone(self.store.get("photo_folder"))

    def test_conflict_and_lock(self):
        dest = archive.photo_path(self.new, self.photo["file"])
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b"keep this")
        with self.assertRaises(ValueError):
            self.apply(self.new)
        self.assertEqual(dest.read_bytes(), b"keep this")
        with app.lock(self.root), self.assertRaises(RuntimeError):
            self.apply(self.new)
        self.assertEqual(self.store.photo_folder, self.store.default_folder)
        self.assertIsNone(self.store.get("regions"))

    def test_missing_source_and_nested_target(self):
        with self.assertRaises(ValueError):
            self.apply(self.store.default_folder / "11")
        original = self.root / self.photo["file"]
        original.rename(original.with_suffix(".bak"))
        with self.assertRaises(ValueError):
            self.apply(self.new)
        self.assertEqual(self.store.photo_folder, self.store.default_folder)

    def test_unavailable_folder_no_fallback(self):
        self.apply(self.new)
        self.new.rename(self.new.with_name("offline"))
        with patch("catalog.keys") as lookup:
            self.assertIn("未完了", app.checked_scan(self.root, lambda _: None)[0])
            lookup.assert_not_called()
        self.assertFalse(self.new.exists())
        self.apply(self.store.default_folder)

    def test_dialog_and_sidebar(self):
        w = app.Main(self.store)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        dialog = app.Settings(w)
        dialog.show()
        with patch.object(
            app.QFileDialog, "getExistingDirectory", return_value=str(self.new)
        ):
            dialog.choose()

        def pick(confirm):
            box = self.qt.activeModalWidget()
            if confirm:
                next(b for b in box.buttons() if b.text() == "保存先を変更").click()
            else:
                box.reject()

        app.QTimer.singleShot(0, lambda: pick(False))
        dialog.save()
        self.assertEqual(self.store.photo_folder, self.store.default_folder)
        app.QTimer.singleShot(0, lambda: pick(True))
        with patch("app.error") as error:
            dialog.save()
            end = time.monotonic() + 5
            while dialog.task and time.monotonic() < end:
                self.qt.processEvents()
                time.sleep(0.01)
            error.assert_not_called()
        self.assertEqual(dialog.result(), app.QDialog.DialogCode.Accepted)
        with patch("app.openfile") as opened:
            w.open_folder.click()
            opened.assert_called_once_with(self.new)
