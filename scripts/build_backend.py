from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "desktop_app"
BACKEND_DIR = APP_DIR / "backend"


def main() -> None:
    if BACKEND_DIR.exists():
        if BACKEND_DIR.parent != APP_DIR or BACKEND_DIR.name != "backend":
            raise RuntimeError(f"Refusing to replace unexpected build output path: {BACKEND_DIR}")
        shutil.rmtree(BACKEND_DIR)
    BACKEND_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vekto-build-") as build_dir:
        build_path = Path(build_dir)
        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--name",
            "vekto-core",
            "--distpath",
            str(BACKEND_DIR),
            "--workpath",
            str(build_path / "work"),
            "--specpath",
            str(build_path),
            "--paths",
            str(ROOT),
        ]
        for package in (
            "fastapi",
            "uvicorn",
            "httpx",
            "google.genai",
            "playwright",
            "faster_whisper",
            "ctranslate2",
            "numpy",
            "sounddevice",
            "pyautogui",
            "pynput",
            "mss",
            "PIL",
        ):
            command.extend(("--collect-all", package))

        if sys.platform == "win32":
            command.extend(("--collect-all", "uiautomation"))
        elif sys.platform == "darwin":
            for package in ("AppKit", "ApplicationServices", "Quartz"):
                command.extend(("--collect-all", package))

        command.extend(
            (
                "--hidden-import",
                "uvicorn.logging",
                "--hidden-import",
                "uvicorn.loops.auto",
                str(ROOT / "core" / "server.py"),
            )
        )
        subprocess.run(command, cwd=ROOT, check=True)

    print(f"Packaged Vekto Core under {BACKEND_DIR}; Chromium installs on first browser task.", flush=True)


if __name__ == "__main__":
    main()
