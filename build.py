"""Package the desktop app from a fresh venv, without user data."""

from pathlib import Path
import shutil
import subprocess
import sys
import importlib.metadata as metadata

mac = sys.platform == "darwin"
icon = "assets/icon.icns" if mac else "assets/icon.ico"
licenses = Path("build/licenses")
licenses.mkdir(exist_ok=True, parents=True)
for pkg in (
    "pyside6-essentials",
    "shiboken6",
    "opencv-python-headless",
    "numpy",
    "requests",
    "urllib3",
    "charset-normalizer",
    "certifi",
    "idna",
):
    dist = metadata.distribution(pkg)
    for file in dist.files:
        if (
            file.name.lower().startswith(("license", "copying", "notice"))
            and not file.is_absolute()
            and ".." not in file.parts
        ):
            path = licenses / pkg / str(file)
            path.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(dist.locate_file(file), path)
subprocess.run(
    [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--windowed",
        "--name",
        "PhotoShelf",
        "--icon",
        icon,
        "--add-data",
        "assets:assets",
        "--add-data",
        "build/licenses:licenses",
        "--add-data",
        "THIRD_PARTY.md:licenses",
        "--exclude-module",
        "PIL",
        *(["--osx-bundle-identifier", "local.photoshelf.desktop"] if mac else []),
        "app.py",
    ],
    check=True,
)
exe = Path(
    "dist/PhotoShelf.app/Contents/MacOS/PhotoShelf"
    if mac
    else "dist/PhotoShelf/PhotoShelf.exe"
)
assert exe.exists()

if mac:
    bundle = "dist/PhotoShelf.app"
    subprocess.run(["xattr", "-cr", bundle], check=True)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", bundle], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", bundle], check=True)
