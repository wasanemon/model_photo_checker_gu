import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PySide6.QtTest import QTest

import app
import archive


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt = app.QApplication.instance() or app.QApplication([])
        cls.qt.setStyleSheet(app.STYLE)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = archive.Archive(Path(tmp.name))
        self.addCleanup(self.store.db.close)
        self.store.profile("11", "モデル A", [])
        self.store.profile("22", "モデル B", ["sample.jpg"])
        self.raw = cv2.imencode(".png", np.zeros((100, 100, 3), np.uint8))[1].tobytes()
        self.save("11")
        self.save("11", color="05")
        self.save("11", "US")
        self.save("22")
        self.save(
            "22",
            kind="Candidates",
            raw=cv2.imencode(".png", np.ones((100, 100, 3), np.uint8))[1].tobytes(),
        )
        self.w = app.Main(self.store)
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.close)
        self.w.resize(920, 640)
        self.w.show()
        self.w.go("モデル管理")
        self.qt.processEvents()

    def save(self, mid, region="JP", kind="ID", color="09", raw=None):
        rows = [
            (mid, kind, dict(name="シャツ", productId="E000001-000"), "test", color)
        ]
        self.store.save(
            region, rows, Mock(resolve=Mock(return_value="")), raw or self.raw
        )

    def cards(self):
        return self.w.scroller.widget().findChildren(app.ModelCard)

    def test_click_and_filter(self):
        self.w.text.setText("no match")
        self.w.region.setCurrentIndex(2)
        self.w.rejected.setChecked(True)
        self.qt.processEvents()
        card = self.cards()[1]
        title = next(x for x in card.findChildren(app.QLabel) if x.text() == "モデル B")
        QTest.mouseClick(title, app.Qt.MouseButton.LeftButton)
        self.assertEqual(self.w.view, "保存写真")
        self.assertEqual(self.w.people.currentData(), "22")
        self.assertEqual(self.w.total.text(), "1 枚")
        self.assertEqual(self.w.text.text(), "")
        self.assertFalse(self.w.rejected.isChecked())
        self.w.go("モデル管理")
        self.cards()[0].album.click()
        self.assertEqual(self.w.total.text(), "2 枚")
        self.w.go("モデル管理")
        candidate = next(
            b
            for b in self.cards()[1].findChildren(app.QPushButton)
            if b.text().startswith("追加候補")
        )
        candidate.click()
        self.assertEqual(self.w.view, "追加候補")
        self.assertEqual(self.w.total.text(), "1 枚")

    def test_delete_cancel_and_keep_photos(self):
        def confirm():
            box = self.qt.activeModalWidget()
            next(b for b in box.buttons() if b.text() == "登録を削除").click()

        app.QTimer.singleShot(0, lambda: self.qt.activeModalWidget().reject())
        self.assertFalse(self.w.delete_model("11"))
        self.assertIn("11", self.store.profiles())
        app.QTimer.singleShot(0, confirm)
        self.assertTrue(self.w.delete_model("11"))
        self.assertNotIn("11", self.store.profiles())
        self.assertEqual(self.store.photo_counts()["11"], [2, 0])
        self.assertEqual(len(self.cards()), 1)
        self.store.remove_profile("22", True)
        self.w.reload()
        self.assertFalse(self.cards())
        self.assertFalse(self.w.filters.isVisible())
        self.w.go("ゴミ箱")
        self.assertEqual(self.w.total.text(), "2 枚")
        self.assertEqual(self.store.photo_counts(), {"11": [2, 0]})

    def test_delete_photo_and_restore(self):
        row = self.store.db.execute(
            "SELECT * FROM library WHERE model='11' AND region='JP'"
        ).fetchone()
        self.w.album("11")

        def click_action():
            dialog = self.qt.activeModalWidget()
            next(
                b
                for b in dialog.findChildren(app.QPushButton)
                if b.text() in ("写真を削除", "元に戻す")
            ).click()

        with patch.object(
            app.QMessageBox, "question", return_value=app.QMessageBox.StandardButton.Yes
        ):
            app.QTimer.singleShot(0, click_action)
            self.w.detail(row)
        self.save("11")
        self.assertEqual(self.store.photo_counts(), {"11": [1, 0], "22": [1, 1]})
        self.assertTrue((self.store.root / row["file"]).exists())
        self.w.go("ゴミ箱")
        self.assertEqual(self.w.total.text(), "1 枚")
        app.QTimer.singleShot(0, click_action)
        self.w.detail(
            self.store.db.execute("SELECT * FROM library WHERE trashed").fetchone()
        )
        self.assertEqual(self.store.photo_counts()["11"], [2, 0])
        self.assertEqual(self.w.total.text(), "0 枚")
