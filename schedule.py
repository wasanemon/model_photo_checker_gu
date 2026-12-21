"""Per-user, explicitly enabled OS scheduling. No login credentials saved."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "local.photoshelf.daily"
TASK = "PhotoShelfDaily"


def command():
    binary = str(Path(sys.executable).resolve())
    return (
        [binary]
        + (
            []
            if getattr(sys, "frozen", False)
            else [str(Path(__file__).with_name("app.py").resolve())]
        )
        + ["--scheduled"]
    )


def run(*args, required=True):
    result = subprocess.run(
        args,
        capture_output=True,
        timeout=25,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if required and result.returncode:
        raise RuntimeError(
            "OSへの登録を変更できません。アプリの場所とアカウントの権限を確認してください。"
        )
    return result.returncode == 0


def configure(clock):
    if sys.platform == "darwin":
        domain = f"gui/{os.getuid()}"
        path = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
        args = command()
        if clock and (
            "/AppTranslocation/" in args[0] or args[0].startswith("/Volumes/")
        ):
            raise ValueError(
                "アプリを「アプリケーション」に移してから登録してください。"
            )
        previous = path.read_bytes() if path.exists() else None
        loaded = run("launchctl", "print", domain + "/" + LABEL, required=False)
        if loaded:
            run("launchctl", "bootout", domain + "/" + LABEL)
        try:
            if not clock:
                path.unlink(missing_ok=True)
                return
            hour, minute = map(int, clock.split(":"))
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(
                plistlib.dumps(
                    dict(
                        Label=LABEL,
                        ProgramArguments=args,
                        StartCalendarInterval=dict(Hour=hour, Minute=minute),
                        ProcessType="Background",
                    )
                )
            )
            run("launchctl", "bootstrap", domain, str(path))
        except Exception:
            if previous:
                path.write_bytes(previous)
                if loaded:
                    run("launchctl", "bootstrap", domain, str(path), required=False)
            else:
                path.unlink(missing_ok=True)
            raise
    elif os.name == "nt":
        if clock:
            run(
                "schtasks.exe",
                "/Create",
                "/SC",
                "DAILY",
                "/TN",
                TASK,
                "/TR",
                subprocess.list2cmdline(command()),
                "/ST",
                clock,
                "/IT",
                "/F",
            )
        elif run("schtasks.exe", "/Query", "/TN", TASK, required=False):
            run("schtasks.exe", "/Delete", "/TN", TASK, "/F")
    else:
        raise RuntimeError("定期実行はmacOSとWindowsで使えます。")
