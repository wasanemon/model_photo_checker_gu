"""PhotoShelf desktop entry point."""

import os
import sqlite3
import sys
import threading
import tempfile
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import (
    Qt,
    QThread,
    Signal,
    QUrl,
    QLockFile,
    QTime,
    QTimer,
    QSize,
    QCoreApplication,
    QSignalBlocker,
)
from PySide6.QtGui import (
    QIcon,
    QPixmap,
    QImageReader,
    QDesktopServices,
    QPalette,
    QColor,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QPushButton,
    QLabel,
    QLineEdit,
    QComboBox,
    QScrollArea,
    QStackedWidget,
    QCheckBox,
    QTimeEdit,
    QMessageBox,
    QFileDialog,
    QFrame,
    QProgressBar,
    QInputDialog,
)
import archive
import catalog
import schedule

ASSETS = Path(__file__).resolve().parent / "assets"
A = Qt.AlignmentFlag
CENTER = A.AlignCenter

STYLE = """
QWidget {background:#f7f8fa;color:#192b34;font-size:14px}
QLabel {background:transparent}
QLabel#title {font-size:26px;font-weight:700}
QLabel#muted {font-size:12px;color:#607381}
QLabel#strong {font-size:15px;font-weight:600}
QLabel#tag {font-size:11px;font-weight:700;color:#117461}
QFrame#side {background:#142d37;border:0}
QFrame#side QLabel {color:#f3f9fa}
QFrame#side QLabel#muted {color:#b2c6cd}
QFrame#card, QFrame#modelCard {background:white;border:1px solid #e1e7eb;border-radius:14px}
QFrame#modelCard:hover {background:#f0faf7;border-color:#7eb9ad}
QPushButton#album {background:#e5f4ef;color:#106956;border:0;font-weight:600}
QPushButton#album:hover {background:#ccebe1}
QDialog#guide {background:white}
QFrame#example {background:#edf5f2;border:0;border-radius:14px}
QLabel#guideText {font-size:15px;color:#38535c}
QLabel#guideTitle {font-size:23px;font-weight:700}
QLabel#sample {background:white;border:1px solid #d6e5df;border-radius:8px;padding:10px 14px;color:#254650}
QLabel#result {background:#d5eee4;color:#0c5c50;border-radius:8px;padding:9px 14px;font-weight:600}
QPushButton {background:white;border:1px solid #d6dfe4;border-radius:8px;padding:8px 13px;font-weight:500}
QPushButton:hover {background:#eef6f4;border-color:#85ada4}
QPushButton:disabled {color:#91a3ab;background:#e8eef0;border-color:#dfe7e9}
QPushButton#action {background:#117463;color:white;border-color:#117463;font-weight:600}
QPushButton#action:hover {background:#0c5c50}
QPushButton#action:disabled {background:#b3c9c4;border-color:#b3c9c4}
QPushButton#nav {background:transparent;color:#c7d7dc;border:0;text-align:left;padding:11px 15px}
QPushButton#nav:checked {background:#30525b;color:white;font-weight:bold}
QPushButton#nav:hover {background:#274852}
QPushButton#light {background:transparent;border:0;color:#106956;padding:5px}
QPushButton#danger {color:#ad3b35}
QPushButton#danger:hover {background:#fff3f1;border-color:#d6a5a1}
QLineEdit,QTimeEdit,QComboBox {background:white;border:1px solid #d4dee1;border-radius:7px;padding:7px 9px;min-height:20px}
QComboBox QAbstractItemView {background:white;selection-background-color:#117463;selection-color:white}
QLineEdit:focus,QComboBox:focus {border:1px solid #117463}
QCheckBox {spacing:8px;padding:5px 0}
QScrollArea {border:none}
QProgressBar {height:4px;border:0;background:#dce8e7;border-radius:2px}
QProgressBar::chunk {background:#2aa88f}
QPushButton#photo {border:none;border-radius:0;background:#f2f4f4;padding:0}
QToolTip {color:white;background:#142d37;padding:4px}
"""


def label(text, style="", wrap=False):
    obj = QLabel()
    obj.setTextFormat(Qt.TextFormat.PlainText)
    obj.setText(str(text))
    obj.setObjectName(style)
    obj.setWordWrap(wrap)
    return obj


def btn(text, fn, style=""):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda checked=False: fn())
    return b


def line(*objects):
    layout = QHBoxLayout()
    layout.setSpacing(9)
    for x in objects:
        if x is None:
            layout.addStretch()
        else:
            layout.addWidget(x)
    return layout


def panel(style="card", margin=16):
    box = QFrame()
    box.setObjectName(style)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(margin, margin, margin, margin)
    lay.setSpacing(10)
    return box, lay


def error(parent, msg):
    box = QMessageBox(parent)
    box.setWindowTitle("PhotoShelf")
    box.setIcon(QMessageBox.Icon.Information)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(str(msg)[:460])
    box.exec()


def openfile(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def picture(path, w, h):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        reader.setScaledSize(
            size.scaled(w * 2, h * 2, Qt.AspectRatioMode.KeepAspectRatio)
        )
    pix = QPixmap.fromImage(reader.read())
    pix.setDevicePixelRatio(2)
    return pix


@contextmanager
def lock(root):
    obj = QLockFile(str(root / "monitor.lock"))
    obj.setStaleLockTime(0)
    if not obj.tryLock(0):
        raise RuntimeError("別のチェックが進行中です。完了をお待ちください。")
    try:
        yield
    finally:
        obj.unlock()


def checked_scan(root, progress, event=None, product=None):
    with lock(root):
        return archive.scan(root, progress, event, product)


class Worker(QThread):
    progress = Signal(str)

    def __init__(self, parent, func):
        super().__init__(parent)
        self.func = func
        self.result = None
        self.failure = None

    def run(self):
        try:
            self.result = self.func(self.progress.emit)
        except Exception as exc:
            self.failure = str(exc) or "処理に失敗しました。"


class Form(QDialog):
    def __init__(self, window, title):
        super().__init__(window)
        self.win = window
        self.store = window.store
        self.setWindowTitle("PhotoShelf")
        self.setMinimumWidth(505)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(26, 24, 26, 24)
        self.lay.setSpacing(13)
        self.lay.addWidget(label(title, "title"))

    def buttons(self, action, fn):
        self.lay.addSpacing(8)
        self.lay.addLayout(
            line(None, btn("キャンセル", self.reject), btn(action, fn, "action"))
        )


class Tutorial(QDialog):
    """An offline walkthrough. Only the final action can open the real form."""

    steps = (
        (
            "まずはGUの商品URLを用意",
            "PhotoShelfは、GUの日本版・米国版から着用写真を探して保存します。まずは担当モデルがメイン写真に写っている色を選び、商品ページのURLをコピーしましょう。",
            "モデルIDが分かる場合は、URLを用意せずに登録できます。",
        ),
        (
            "色とモデルIDを確認",
            "登録画面にURLを貼り、「IDを調べる」を押します。商品ページと同じ色のIDを選び、「登録する」を押します。",
            "IDが見つからないときは、別の色や別の商品で試してください。",
        ),
        (
            "登録した商品で試してみる",
            "「URLで確認」に同じ商品のURLを貼ると、1商品だけ試せます。全商品を検索するときは「今すぐチェック」を押します。",
            "比較写真は任意です。本人の同意を得た写真を使い、候補は目で確認してください。",
        ),
        (
            "毎日のチェックを設定するには",
            "最初は手動です。自動で探すには「チェックの設定」で対象ストアと時刻を選び、「毎日チェックする」をオンにして設定を保存します。",
            "パソコンが起動し、ログインしている時間を選びます。結果は「実行履歴」で確認できます。",
        ),
    )

    def __init__(self, window, register):
        super().__init__(window)
        self.setObjectName("guide")
        self.setWindowTitle("PhotoShelf  ·  はじめての使い方")
        self.setFixedWidth(570)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 22, 30, 26)
        lay.setSpacing(15)
        self.count = label("", "tag")
        self.skip = btn("スキップ", self.reject, "light")
        lay.addLayout(line(self.count, None, self.skip))
        self.preview = QStackedWidget()
        self.preview.setFixedHeight(166)
        self.preview.setStyleSheet("QStackedWidget {background:white}")
        lay.addWidget(self.preview)
        cover, top = panel("example", 4)
        art = label("")
        art.setPixmap(picture(ASSETS / "welcome.png", 280, 150))
        top.addWidget(art, 1, CENTER)
        self.preview.addWidget(cover)

        lookup, demo = panel("example", 20)
        demo.addWidget(label("練習用の例  ·  通信や登録は行いません", "tag"))
        self.try_id = btn("IDを調べる", self.show_example)
        demo.addLayout(line(label("www.gu-global.com/…", "sample"), self.try_id))
        self.result = label("上の「IDを調べる」を押してみましょう。", "result")
        demo.addWidget(self.result)
        self.preview.addWidget(lookup)

        for heading, items in [
            (
                "写真はこのパソコンに保存されます",
                [
                    ("保存写真", "モデルIDが一致した写真"),
                    ("追加候補", "比較写真と顔が似ている写真"),
                ],
            ),
            (
                "チェックの設定  ·  設定例",
                [
                    ("対象ストア", "日本版・米国版"),
                    ("毎日チェックする", "オン　　午前 9 時"),
                ],
            ),
        ]:
            example, rows = panel("example", 18)
            rows.addWidget(label(heading, "tag"))
            for name, description in items:
                tag = label(name, "result")
                tag.setFixedWidth(172)
                rows.addLayout(line(tag, label(description, "sample")))
            self.preview.addWidget(example)

        self.title = label("", "guideTitle")
        self.body = label("", "guideText", True)
        self.hint = label("", "muted", True)
        for field in (self.title, self.body, self.hint):
            lay.addWidget(field)
        self.body.setMinimumHeight(62)
        self.hint.setMinimumHeight(38)
        lay.addStretch()
        self.register = register
        self.back = btn("戻る", lambda: self.page(-1))
        self.next = btn("", self.advance, "action")
        for button in (self.back, self.try_id, self.skip):
            button.setAutoDefault(False)
        self.next.setDefault(True)
        self.next.setMinimumWidth(124)
        lay.addLayout(line(self.back, None, self.next))
        self.page(0)

    def show_example(self):
        self.result.setText("例　色 07 GRAY　／　モデルID 1234")
        self.try_id.setDisabled(True)
        self.next.setFocus()

    def page(self, delta):
        index = self.preview.currentIndex() + delta
        self.preview.setCurrentIndex(index)
        self.count.setText(f"はじめての使い方　　{index + 1} / {len(self.steps)}")
        title, body, hint = self.steps[index]
        self.title.setText(title)
        self.body.setText(body)
        self.hint.setText(hint)
        self.back.setVisible(index > 0)
        last = index == len(self.steps) - 1
        self.skip.setText("閉じる" if last else "スキップ")
        self.skip.setVisible(not last or self.register)
        self.next.setText(
            ("モデルを登録する" if self.register else "完了") if last else "次へ"
        )
        self.next.setFocus()

    def advance(self):
        if self.preview.currentIndex() == len(self.steps) - 1:
            self.accept()
        else:
            self.page(1)


class Profile(Form):
    def __init__(self, window, mid=""):
        super().__init__(window, "モデルの編集" if mid else "モデルを登録")
        self.task = None
        name, self.paths = self.store.profiles().get(mid, ("", []))
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("表示名（任意）")
        self.name.setMaxLength(40)
        self.lay.addWidget(self.name)
        self.mid = QLineEdit(mid)
        self.mid.setReadOnly(bool(mid))
        self.mid.setPlaceholderText("GUのモデルID（半角数字）")
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://www.gu-global.com/…")
        self.detect = btn("IDを調べる", self.lookup)
        if not mid:
            self.lay.addWidget(
                label("掲載された色を選んだGU商品ページのURLを貼り付けます。", "muted")
            )
            self.lay.addLayout(line(self.url, self.detect))
            self.lay.addWidget(label("IDが分かる場合は下に直接入力できます。", "muted"))
        self.lay.addWidget(self.mid)
        self.lay.addSpacing(6)
        self.lay.addWidget(label("顔の比較写真（任意）", "strong"))
        self.lay.addWidget(
            label(
                "本人の同意を得た、顔が1人だけ写る写真を選んでください。指定したファイルは移動せずに保管してください。",
                "muted",
                True,
            )
        )
        self.count = label("", "tag")
        self.refs()
        self.lay.addLayout(
            line(
                self.count,
                None,
                btn("選び直す" if self.paths else "写真を選ぶ", self.choose),
                btn("クリア", self.clear, "light"),
            )
        )
        self.lay.addWidget(
            label(
                "比較写真がない場合はIDだけで保存します。顔照合を使う場合は、初回にOpenCVのモデルを取得します。写真の送信はありません。",
                "muted",
                True,
            )
        )
        if mid:
            self.lay.addWidget(btn("モデル登録を削除", self.remove, "danger"))
        self.buttons("保存" if mid else "登録する", self.save)

    def refs(self):
        self.count.setText(f"{len(self.paths)}枚を選択中" if self.paths else "IDのみ")
        self.count.setToolTip("\n".join(self.paths))

    def choose(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "比較写真を選択",
            "",
            "写真 (*.jpg *.jpeg *.png *.webp *.JPG *.JPEG *.PNG)",
        )
        if files:
            self.paths = files
            self.refs()

    def clear(self):
        self.paths = []
        self.refs()

    def lookup(self):
        url = self.url.text()
        self.detect.setDisabled(True)
        self.detect.setText("確認中…")
        self.task = Worker(self, lambda cb: catalog.lookup(url))
        self.task.finished.connect(self.found)
        self.task.start()

    def found(self):
        self.detect.setEnabled(True)
        self.detect.setText("IDを調べる")
        if self.task.failure:
            return error(self, "商品を読み取れませんでした。\n" + self.task.failure)
        title, found = self.task.result
        opts = [f"色 {color}    /    ID {mid}" for color, mid in found]
        text, ok = QInputDialog.getItem(
            self, "メイン写真のモデルID", title, opts, 0, False
        )
        if ok:
            self.mid.setText(found[opts.index(text)][1])

    def reject(self):
        if not self.task or not self.task.isRunning():
            super().reject()

    def save(self):
        if self.task and self.task.isRunning():
            return
        mid = self.mid.text().strip()
        if not self.mid.isReadOnly() and mid in self.store.profiles():
            return error(self, "登録済みのIDです。モデルの編集から変更できます。")
        try:
            self.store.profile(mid, self.name.text(), self.paths)
        except ValueError as exc:
            return error(self, exc)
        self.accept()

    def remove(self):
        if self.win.delete_model(self.mid.text(), self):
            self.accept()


def save_settings(root, folder, values, progress):
    with lock(root):
        store = archive.Archive(root)
        try:
            if folder != store.photo_folder:
                store.prepare_folder(folder, progress)
            if values["clock"] or store.get("clock"):
                schedule.configure(values["clock"])
            store.put_all(
                dict(
                    values,
                    photo_folder=None
                    if folder == store.default_folder
                    else str(folder),
                )
            )
        finally:
            store.db.close()


class Settings(Form):
    def __init__(self, window):
        super().__init__(window, "チェックの設定")
        self.task = None
        self.folder = self.store.photo_folder
        self.setMinimumWidth(555)
        self.lay.addLayout(
            line(
                label("写真の保存先", "strong"),
                None,
                btn(
                    "標準に戻す",
                    lambda: self.select(self.store.default_folder),
                    "light",
                ),
                btn("フォルダを選ぶ", self.choose),
            )
        )
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.select(self.folder)
        self.lay.addWidget(self.path)
        self.status = label(
            "変更すると、候補とゴミ箱を含む写真をコピーします。元の写真は残ります。",
            "muted",
            True,
        )
        self.lay.addWidget(self.status)
        self.lay.addWidget(label("対象のオンラインストア", "strong"))
        self.regions = {}
        for region, name in [("JP", "日本版"), ("US", "米国版")]:
            check = QCheckBox(name)
            check.setChecked(region in self.store.get("regions", ["JP", "US"]))
            self.regions[region] = check
        self.lay.addLayout(line(*self.regions.values(), None))
        self.auto = QCheckBox("毎日チェックする")
        clock = self.store.get("clock")
        self.auto.setChecked(bool(clock))
        self.time = QTimeEdit(QTime.fromString(clock or "09:00", "HH:mm"))
        self.time.setDisplayFormat("HH:mm")
        self.lay.addLayout(line(self.auto, None, self.time))
        self.lay.addWidget(
            label(
                "パソコンの現地時刻です。アプリを閉じても、電源が入りログイン中なら実行できます。アプリを移動したときは設定を保存し直してください。",
                "muted",
                True,
            )
        )
        self.week = QCheckBox("日曜日は全商品の写真を顔照合する")
        self.week.setChecked(self.store.get("weekly", True))
        self.lay.addWidget(self.week)
        self.lay.addWidget(
            label(
                "比較写真を登録したモデルが対象です。通常はIDが一致した商品のIDなし写真だけを照合します。日曜の全件照合は通信量が多く、数時間かかる場合があります。",
                "muted",
                True,
            )
        )
        self.buttons("設定を保存", self.save)

    def select(self, folder):
        self.folder = folder
        self.path.setText(str(folder))
        self.path.setToolTip(str(folder))

    def choose(self):
        path = QFileDialog.getExistingDirectory(
            self,
            "写真の保存先を選択",
            str(self.folder if self.folder.is_dir() else Path.home()),
        )
        if path:
            self.select(Path(path).resolve())

    def reject(self):
        if not self.task:
            super().reject()

    def saved(self):
        task, self.task = self.task, None
        task.deleteLater()
        if task.failure:
            self.setEnabled(True)
            self.status.setText(
                "設定を保存できませんでした。元の保存先は変更していません。"
            )
            return error(self, task.failure)
        self.accept()

    def save(self):
        regions = [r for r, b in self.regions.items() if b.isChecked()]
        if not regions:
            return error(self, "ストアを1つ以上選択してください。")
        clock = self.time.time().toString("HH:mm") if self.auto.isChecked() else None
        if clock and not self.store.profiles():
            return error(self, "先にモデルを登録してください。")
        if self.task:
            return
        root, folder = self.store.root, self.folder
        if folder != self.store.photo_folder:
            box = QMessageBox(self)
            box.setWindowTitle("写真の保存先を変更")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(
                f"写真を次のフォルダにコピーして、今後もここに保存しますか？\n\n{folder}"
            )
            box.setInformativeText(
                "追加候補とゴミ箱の写真もコピーされます。元のファイルは削除されません。"
                "共有・同期フォルダでは他の人や端末から見える場合があります。"
            )
            change = box.addButton("保存先を変更", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(
                box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
            )
            box.exec()
            if box.clickedButton() != change:
                return
        values = dict(clock=clock, weekly=self.week.isChecked(), regions=regions)
        self.setEnabled(False)
        self.status.setText("設定を保存中…")
        self.task = Worker(
            self, lambda progress: save_settings(root, folder, values, progress)
        )
        self.task.progress.connect(self.status.setText)
        self.task.finished.connect(self.saved)
        self.task.start()


class ModelCard(QFrame):
    def __init__(self, window, mid, name, paths, counts):
        super().__init__()
        self.setObjectName("modelCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("クリックして保存写真を見る")
        self.album = btn(
            f"保存写真  {counts[0]} 枚  ›", lambda: window.album(mid), "album"
        )
        self.album.setAccessibleName(f"{name} の保存写真 {counts[0]} 枚")
        candidates = btn(
            f"追加候補  {counts[1]} 枚", lambda: window.album(mid, "追加候補"), "light"
        )
        edit = btn("編集", lambda: window.profile(mid))
        remove = btn("削除", lambda: window.delete_model(mid), "danger")
        edit.setDisabled(bool(window.worker))
        remove.setDisabled(bool(window.worker))
        remove.setAccessibleName(f"{name} のモデル登録を削除")
        remove.setToolTip("モデル登録を削除")
        info = QVBoxLayout()
        info.setSpacing(6)
        info.addWidget(label(name, "strong", True))
        mode = f"比較写真 {len(paths)}枚" if paths else "IDのみ"
        info.addWidget(label(f"GU ID  {mid}    /    {mode}", "muted"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 17, 16, 17)
        layout.addLayout(info, 1)
        layout.addLayout(line(self.album, candidates, edit, remove))

    def mousePressEvent(self, event):
        self.pressed = event.button() == Qt.MouseButton.LeftButton
        event.accept()

    def mouseReleaseEvent(self, event):
        if (
            getattr(self, "pressed", False)
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.album.click()
        self.pressed = False


class Main(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.worker = None
        self.view = "保存写真"
        self.page = 0
        self.setWindowTitle("PhotoShelf 1.3.0  ·  GU 掲載写真")
        self.resize(1130, 780)
        self.setMinimumSize(920, 640)
        outer = QWidget()
        self.setCentralWidget(outer)
        layout = QHBoxLayout(outer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side, sl = panel("side", 18)
        side.setFixedWidth(215)
        layout.addWidget(side)
        sl.addSpacing(10)
        logo = label("")
        logo.setPixmap(
            QPixmap(str(ASSETS / "icon.png")).scaled(
                38,
                38,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        brand = label("PhotoShelf")
        brand.setStyleSheet("font-size:21px;font-weight:bold")
        sl.addLayout(line(logo, brand, None))
        sl.addSpacing(25)
        sl.addWidget(label(" ライブラリ", "muted"))
        self.nav = {}
        for title in ["保存写真", "追加候補", "モデル管理", "実行履歴", "ゴミ箱"]:
            button = btn(title, lambda v=title: self.go(v), "nav")
            button.setCheckable(True)
            sl.addWidget(button)
            self.nav[title] = button
        sl.addStretch()
        self.plan = label("", "muted", True)
        sl.addWidget(self.plan)
        self.config = btn("チェックの設定", self.settings, "nav")
        sl.addWidget(self.config)
        self.open_folder = btn("保存先を開く", self.show_folder, "nav")
        sl.addWidget(self.open_folder)
        sl.addWidget(btn("はじめての使い方", self.tutorial, "nav"))
        store.default_folder.mkdir(exist_ok=True)
        main = QVBoxLayout()
        main.setContentsMargins(28, 26, 28, 20)
        main.setSpacing(15)
        layout.addLayout(main, 1)
        self.title = label("", "title")
        self.add = btn("＋ モデル登録", self.profile)
        self.one = btn("URLで確認", self.quick)
        self.start = btn("今すぐチェック", self.run, "action")
        main.addLayout(line(self.title, None, self.add, self.one, self.start))
        self.note = label("", "muted", True)
        main.addWidget(self.note)
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.setFixedHeight(4)
        self.prog.setRange(0, 0)
        self.prog.hide()
        main.addWidget(self.prog)
        self.filters = QWidget()
        bar = QHBoxLayout(self.filters)
        bar.setContentsMargins(0, 0, 0, 0)
        main.addWidget(self.filters)
        self.people = QComboBox()
        self.people.setMaximumWidth(200)
        self.region = QComboBox()
        self.region.addItems(["全ストア", "日本版", "米国版"])
        self.text = QLineEdit()
        self.text.setPlaceholderText("商品名・商品番号を検索")
        self.text.setClearButtonEnabled(True)
        self.rejected = QCheckBox("除外も表示")
        for el in [self.people, self.region, self.text, self.rejected]:
            bar.addWidget(el)
        self.total = label("", "muted")
        bar.addWidget(self.total)
        self.scroller = QScrollArea()
        self.scroller.setWidgetResizable(True)
        main.addWidget(self.scroller, 1)
        self.people.currentIndexChanged.connect(self.filter)
        self.region.currentIndexChanged.connect(self.filter)
        self.text.textChanged.connect(self.filter)
        self.rejected.toggled.connect(self.filter)
        self.reload()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(10000)

    def refresh(self):
        if self.worker:
            return
        changed = self.store.db.execute("PRAGMA data_version").fetchone()[0]
        if changed != self.version:
            self.reload()

    def go(self, v):
        self.view = v
        self.filter()

    def album(self, mid, view="保存写真"):
        with (
            QSignalBlocker(self.people),
            QSignalBlocker(self.region),
            QSignalBlocker(self.text),
            QSignalBlocker(self.rejected),
        ):
            self.people.setCurrentIndex(self.people.findData(mid))
            self.region.setCurrentIndex(0)
            self.text.clear()
            self.rejected.setChecked(False)
        self.go(view)
        self.scroller.verticalScrollBar().setValue(0)

    def delete_model(self, mid, parent=None):
        name = self.store.profiles().get(mid, (mid, []))[0]
        box = QMessageBox(parent or self)
        box.setWindowTitle("モデル登録を削除")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"「{name}」（GU ID {mid}）の登録を削除しますか？")
        box.setInformativeText(
            "このモデルのチェックを停止し、登録名と比較写真の設定を削除します。"
            "比較写真の元ファイルは残ります。\n\n"
            "下の項目を選ばなければ、掲載写真はモデルIDで引き続き閲覧できます。"
        )
        include = QCheckBox("保存写真と追加候補もゴミ箱に移す（除外済みを含む）")
        box.setCheckBox(include)
        remove = box.addButton("登録を削除", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() != remove:
            return False
        try:
            with lock(self.store.root):
                self.store.remove_profile(mid, include.isChecked())
        except (RuntimeError, ValueError, OSError, sqlite3.Error) as exc:
            error(parent or self, exc)
            return False
        self.people.setCurrentIndex(0)
        self.reload()
        return True

    def filter(self):
        self.page = 0
        self.draw()

    def reload(self):
        self.open_folder.setToolTip(str(self.store.photo_folder))
        self.version = self.store.db.execute("PRAGMA data_version").fetchone()[0]
        self.people.blockSignals(True)
        current = self.people.currentData()
        self.people.clear()
        self.people.addItem("全モデル", "")
        names = {mid: v[0] for mid, v in self.store.profiles().items()}
        for row in self.store.db.execute("SELECT DISTINCT model FROM photos"):
            names.setdefault(row[0], "ID " + row[0])
        for mid, name in names.items():
            self.people.addItem(name, mid)
        self.people.setCurrentIndex(max(0, self.people.findData(current)))
        self.people.blockSignals(False)
        self.plan.setText(
            "  ".join(self.store.get("regions", ["JP", "US"]))
            + "   /   "
            + (
                ("毎日 " + self.store.get("clock"))
                if self.store.get("clock")
                else "手動チェック"
            )
        )
        if not self.worker:
            history = self.store.db.execute(
                "SELECT * FROM history ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            self.note.setText(
                (
                    "前回  "
                    + history["stamp"].replace("T", " ")
                    + "   "
                    + history["region"]
                    + "   "
                    + history["status"]
                    + "   "
                    + history["message"]
                )
                if history
                else "GU公式オンラインストア  /  写真はこのパソコンに保存されます"
            )
        self.draw()

    def first_launch(self):
        if self.store.get("tutorial_seen"):
            return
        # An upgrade may have photos or history even after a model was removed.
        if self.store.db.execute(
            "SELECT EXISTS(SELECT 1 FROM profiles) OR EXISTS(SELECT 1 FROM photos) "
            "OR EXISTS(SELECT 1 FROM history) OR EXISTS(SELECT 1 FROM settings)"
        ).fetchone()[0]:
            self.store.put("tutorial_seen", True)
            return
        self.tutorial()

    def tutorial(self):
        register = not self.store.profiles() and not self.worker
        guide = Tutorial(self, register)

        def finish(result):
            guide.deleteLater()
            if not self.store.get("tutorial_seen"):
                self.store.put("tutorial_seen", True)
            if result == QDialog.DialogCode.Accepted and register and not self.worker:
                self.profile()

        guide.finished.connect(finish)
        guide.open()

    def profile(self, mid=""):
        form = Profile(self, mid)
        if form.exec():
            self.people.setCurrentIndex(0)
            self.reload()

    def show_folder(self):
        folder = self.store.photo_folder
        if not folder.is_dir():
            return error(
                self,
                f"保存先が見つかりません。ドライブの接続を確認してください。\n{folder}",
            )
        openfile(folder)

    def settings(self):
        if Settings(self).exec():
            self.reload()

    def draw(self):
        self.title.setText(self.view)
        for key, b in self.nav.items():
            b.setChecked(self.view == key)
        old = self.scroller.takeWidget()
        if old:
            old.deleteLater()
        area = QWidget()
        lay = QVBoxLayout(area)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(12)
        self.scroller.setWidget(area)
        profiles = self.store.profiles()
        self.start.setEnabled(bool(profiles) or bool(self.worker))
        self.add.setEnabled(not self.worker)
        self.one.setEnabled(bool(profiles) and not self.worker)
        self.config.setEnabled(not self.worker)
        self.filters.hide()
        if self.view == "実行履歴":
            rows = self.store.db.execute(
                "SELECT * FROM history ORDER BY rowid DESC LIMIT 100"
            ).fetchall()
            if not rows:
                lay.addWidget(label("まだチェックを実行していません。", "muted"))
            for r in rows:
                box, b = panel()
                b.addWidget(
                    label(
                        r["stamp"].replace("T", " ")
                        + "     "
                        + r["region"]
                        + "   ·   "
                        + r["status"],
                        "tag",
                    )
                )
                b.addWidget(label(r["message"], "", True))
                lay.addWidget(box)
            lay.addStretch()
            return
        if self.view == "モデル管理":
            counts = self.store.photo_counts()
            for mid, (name, paths) in profiles.items():
                lay.addWidget(
                    ModelCard(self, mid, name, paths, counts.get(mid, (0, 0)))
                )
            if profiles:
                lay.addStretch()
                return
        if not profiles and (
            self.view == "モデル管理"
            or (
                self.view != "ゴミ箱"
                and not self.store.db.execute("SELECT 1 FROM photos LIMIT 1").fetchone()
            )
        ):
            box, b = panel(margin=25)
            b.addStretch()
            welcome = label("")
            welcome.setPixmap(
                QPixmap(str(ASSETS / "welcome.png")).scaled(
                    280,
                    150,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            b.addWidget(welcome, 0, CENTER)
            b.addWidget(label("最初のモデルを登録しましょう", "title"), 0, CENTER)
            text = label(
                "GUの商品URLかモデルIDがあれば始められます。\n日本版と米国版の掲載写真をまとめて確認できます。",
                "muted",
            )
            text.setAlignment(CENTER)
            b.addWidget(text, 0, CENTER)
            b.addSpacing(9)
            b.addWidget(btn("＋  モデルを登録する", self.profile, "action"), 0, CENTER)
            b.addStretch()
            lay.addWidget(box)
            return
        self.filters.show()
        candidates = self.view == "追加候補"
        trash = self.view == "ゴミ箱"
        self.rejected.setVisible(candidates)
        rows = []
        seen = set()
        for r in self.store.db.execute(
            "SELECT * FROM library WHERE trashed=? ORDER BY created DESC, seq DESC",
            (trash,),
        ):
            if self.people.currentData() and self.people.currentData() != r["model"]:
                continue
            if (
                self.region.currentIndex()
                and r["region"] != ["", "JP", "US"][self.region.currentIndex()]
            ):
                continue
            if (
                self.text.text().casefold().strip()
                not in (r["title"] + r["product"]).casefold()
            ):
                continue
            if not trash:
                if bool(r["saved"]) == candidates:
                    continue
                if (
                    candidates
                    and r["decision"] == "hide"
                    and not self.rejected.isChecked()
                ):
                    continue
            key = r["model"], r["region"], r["digest"]
            if key not in seen:
                rows.append(r)
                seen.add(key)
        self.total.setText(f"{len(rows)} 枚")
        if trash:
            lay.addWidget(
                label(
                    "写真を開くと元の一覧に戻せます。ファイルはパソコンに残ります。",
                    "muted",
                    True,
                )
            )
        if candidates:
            lay.addWidget(
                label(
                    "顔の類似で選んだ未確認の写真です。写真を開いて、保存写真に加えるかを選べます。",
                    "muted",
                    True,
                )
            )
        if not rows:
            lay.addStretch()
            lay.addWidget(label("該当する写真はありません", "strong"), 0, CENTER)
            if not candidates and not trash:
                lay.addWidget(
                    label(
                        "「URLで確認」で1商品、「今すぐチェック」で全商品を確認します。",
                        "muted",
                    ),
                    0,
                    CENTER,
                )
            lay.addStretch()
            return
        grid = QGridLayout()
        grid.setSpacing(14)
        lay.addLayout(grid)
        self.page = min(self.page, (len(rows) - 1) // 12)
        for i, r in enumerate(rows[self.page * 12 : self.page * 12 + 12]):
            box, b = panel(margin=10)
            photo = btn("", lambda row=r: self.detail(row), "photo")
            photo.setIcon(
                QIcon(
                    picture(
                        archive.photo_path(self.store.photo_folder, r["file"]), 185, 244
                    )
                )
            )
            photo.setIconSize(QSize(185, 244))
            photo.setMinimumHeight(234)
            photo.setMinimumWidth(120)
            b.addWidget(photo)
            who = profiles.get(r["model"], ("ID " + r["model"], []))[0]
            b.addWidget(
                label(
                    r["region"]
                    + "   /   "
                    + who
                    + ("   除外済み" if r["decision"] == "hide" else ""),
                    "tag",
                    True,
                )
            )
            b.addWidget(label(r["title"], "strong", True))
            b.addLayout(
                line(
                    label(
                        r["product"][1:7]
                        + ("　色 " + r["color"] if r["color"] else ""),
                        "muted",
                    ),
                    None,
                    btn("開く", lambda row=r: self.detail(row), "light"),
                )
            )
            grid.addWidget(box, i // 3, i % 3)
        for n in range(3):
            grid.setColumnStretch(n, 1)
        if len(rows) > 12:
            prev = btn("前へ", lambda: self.turn(-1))
            nex = btn("次へ", lambda: self.turn(1))
            prev.setEnabled(self.page > 0)
            nex.setEnabled((self.page + 1) * 12 < len(rows))
            lay.addLayout(
                line(
                    None,
                    prev,
                    label(f"{self.page + 1} / {(len(rows) + 11) // 12}"),
                    nex,
                    None,
                )
            )
        lay.addStretch()

    def turn(self, delta):
        self.page += delta
        self.draw()

    def detail(self, row):
        form = Form(self, row["title"])
        file = archive.photo_path(self.store.photo_folder, row["file"])
        image = label("")
        image.setPixmap(
            picture(
                file, 390, min(480, self.screen().availableGeometry().height() - 300)
            )
        )
        form.lay.addWidget(image, 0, CENTER)
        form.lay.addWidget(
            label(
                f"{row['region']}   /   {row['product']}   /   {row['color'] or '共通'}    ·    {row['created'][:10]}",
                "muted",
            )
        )
        gu = btn("GU商品ページ ↗", lambda: QDesktopServices.openUrl(QUrl(row["page"])))
        gu.setEnabled(bool(row["page"]))
        if not row["page"]:
            gu.setText("該当色のリンク未確認")
        form.lay.addLayout(
            line(
                gu,
                None,
                btn("原寸を開く", lambda: openfile(file)),
                btn("フォルダ", lambda: openfile(file.parent)),
            )
        )

        def change_trash():
            if (
                not row["trashed"]
                and QMessageBox.question(
                    form,
                    "写真を削除",
                    f"この写真をゴミ箱に移しますか？\nGU ID {row['model']} ・ {row['region']} の同じ写真だけが対象です。あとで元に戻せます。",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            try:
                with lock(self.store.root):
                    self.store.set_trashed(row, not row["trashed"])
            except (RuntimeError, OSError, sqlite3.Error) as exc:
                return error(form, exc)
            form.accept()
            self.draw()

        if row["trashed"]:
            trash_button = btn("元に戻す", change_trash, "action")
        else:
            trash_button = btn("写真を削除", change_trash, "danger")
        trash_button.setDisabled(bool(self.worker))
        form.lay.addWidget(trash_button)
        if row["kind"] != "ID" and not row["trashed"]:

            def decide(value):
                with self.store.db:
                    self.store.db.execute(
                        "UPDATE photos SET decision=? WHERE model=? AND digest=?",
                        (value, row["model"], row["digest"]),
                    )
                form.accept()
                self.draw()

            if row["decision"]:
                form.lay.addWidget(btn("未確認に戻す", lambda: decide("")))
            else:
                form.lay.addLayout(
                    line(
                        btn("候補から除外", lambda: decide("hide")),
                        btn("保存写真に加える", lambda: decide("keep"), "action"),
                    )
                )
        form.exec()

    def quick(self):
        url, ok = QInputDialog.getText(
            self, "1商品だけ確認", "登録したモデルが掲載されたGUの商品URL"
        )
        if not ok:
            return
        try:
            catalog.parse_url(url)
        except ValueError as e:
            return error(self, e)
        self.run(url)

    def run(self, product=None):
        if self.worker:
            self.event.set()
            self.start.setText("停止中…")
            self.start.setDisabled(True)
            return
        self.event = threading.Event()
        root = self.store.root

        def work(progress):
            return checked_scan(root, progress, self.event, product)

        self.worker = Worker(self, work)
        self.worker.progress.connect(self.note.setText)
        self.worker.finished.connect(self.finish)
        self.start.setText("停止")
        self.note.setText("チェックを開始しています…")
        self.prog.show()
        self.draw()
        self.worker.start()

    def finish(self):
        obj = self.worker
        self.worker = None
        self.start.setText("今すぐチェック")
        self.prog.hide()
        self.reload()
        error(self, obj.failure or "\n".join(obj.result) or "停止しました。")
        obj.deleteLater()

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
            error(self, "チェック中です。停止してから閉じてください。")


def main():
    if os.name != "nt":
        os.umask(0o077)
    smoke = tempfile.TemporaryDirectory() if "--smoke-test" in sys.argv else None
    root = Path(smoke.name) if smoke else archive.home()
    store = archive.Archive(root)
    if "--scheduled" in sys.argv:
        app = QCoreApplication(sys.argv)
        try:
            if not store.get("clock") or not store.profiles():
                return 0
            results = checked_scan(root, lambda _: None)
            return int(any("未完了" in item for item in results))
        except Exception as exc:
            store.log("自動", "未完了", str(exc)[:160])
            return 1
        finally:
            store.db.close()
    app = QApplication(sys.argv)
    app.setApplicationName("PhotoShelf")
    app.setStyle("Fusion")
    colors = app.palette()
    for role, hexcode in [
        ("Window", "#f7f8fa"),
        ("WindowText", "#192b34"),
        ("Base", "#ffffff"),
        ("Button", "#ffffff"),
        ("Text", "#192b34"),
        ("ButtonText", "#192b34"),
        ("PlaceholderText", "#78878e"),
        ("Highlight", "#117463"),
        ("HighlightedText", "#ffffff"),
    ]:
        colors.setColor(getattr(QPalette.ColorRole, role), QColor(hexcode))
    app.setPalette(colors)
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
    window = Main(store)
    window.show()
    if "--models" in sys.argv:
        window.go("モデル管理")
    if "--settings" in sys.argv and not smoke:
        QTimer.singleShot(0, window.settings)
    if "--tutorial" in sys.argv:
        window.tutorial()
    else:
        window.first_launch()
    if smoke:
        guide = window.findChild(Tutorial)
        assert guide and guide.isVisible()
        guide.reject()
        assert store.get("tutorial_seen")
        # Use the same check entry point as the buttons and scheduler, offline.
        store.profile("1", "Test", [])
        store.put("regions", [])
        checked_scan(root, lambda _: None)
        with lock(root):
            QTimer.singleShot(450, app.quit)
            result = app.exec()
        store.db.close()
        smoke.cleanup()
        return result
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
