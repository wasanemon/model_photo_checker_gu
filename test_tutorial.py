"""Exercise the real dialogs in a disposable library, without a display."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import archive


class TutorialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.qt = app.QApplication.instance() or app.QApplication([])
        cls.qt.setStyleSheet(app.STYLE)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = archive.Archive(Path(folder.name))
        self.addCleanup(self.store.db.close)

    def launch(self):
        window = app.Main(self.store)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        window.first_launch()
        self.qt.processEvents()
        return window

    def test_sample_back_and_finish(self):
        window = self.launch()
        guide = window.findChild(app.Tutorial)
        self.assertTrue(guide.isVisible())
        with (
            patch("catalog.lookup") as lookup,
            patch.object(window, "profile") as register,
        ):
            guide.next.click()
            guide.try_id.click()
            self.assertIn("1234", guide.result.text())
            guide.back.click()
            self.assertEqual(guide.preview.currentIndex(), 0)
            for _ in range(3):
                guide.next.click()
            register.assert_not_called()
            guide.next.click()
            register.assert_called_once_with()
            lookup.assert_not_called()
        self.assertFalse(self.store.profiles())
        self.assertIsNone(self.store.get("clock"))
        self.assertTrue(self.store.get("tutorial_seen"))

    def test_skip_persists_and_can_replay(self):
        window = self.launch()
        window.findChild(app.Tutorial).skip.click()
        window.close()
        second = self.launch()
        self.assertIsNone(second.findChild(app.Tutorial))
        button = next(
            b
            for b in second.findChildren(app.QPushButton)
            if b.text() == "はじめての使い方"
        )
        button.click()
        guide = second.findChild(app.Tutorial)
        self.assertTrue(guide.isVisible())
        guide.close()
        self.assertTrue(self.store.get("tutorial_seen"))

    def test_existing_library_can_finish_without_registration(self):
        self.store.profile("11", "Demo", [])
        self.store.put("clock", "08:00")
        window = self.launch()
        self.assertIsNone(window.findChild(app.Tutorial))
        with patch.object(window, "profile") as register:
            window.tutorial()
            guide = window.findChild(app.Tutorial)
            for _ in range(4):
                guide.next.click()
            register.assert_not_called()
        self.assertEqual(self.store.get("clock"), "08:00")
        self.assertEqual(self.store.profiles(), {"11": ("Demo", [])})

    def test_scheduled_does_not_consume_first_launch(self):
        with (
            patch("archive.home", return_value=self.store.root),
            patch("sys.argv", ["PhotoShelf", "--scheduled"]),
            patch("app.QCoreApplication", return_value=self.qt),
            patch("app.Tutorial") as guide,
        ):
            self.assertEqual(app.main(), 0)
            guide.assert_not_called()
        self.assertIsNone(self.store.get("tutorial_seen"))
