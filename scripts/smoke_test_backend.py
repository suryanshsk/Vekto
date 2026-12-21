from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "desktop_app" / "backend" / "vekto-core"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> None:
    executable = BACKEND_DIR / ("vekto-core.exe" if sys.platform == "win32" else "vekto-core")
    if not executable.is_file():
        raise FileNotFoundError(f"Packaged Core Hub executable not found: {executable}")

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="vekto-smoke-") as home:
        env = os.environ.copy()
        env.update(
            {
                "HOME": home,
                "USERPROFILE": home,
                "APPDATA": str(Path(home) / "AppData" / "Roaming"),
                "LOCALAPPDATA": str(Path(home) / "AppData" / "Local"),
                "VEKTO_HOST": "127.0.0.1",
                "VEKTO_PORT": str(port),
            }
        )
        config_path = Path(home) / ".vekto" / "config.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps({"always_listen": False}), encoding="utf-8")

        process = subprocess.Popen(
            [str(executable)],
            cwd=BACKEND_DIR,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            shell=False,
        )
        try:
            endpoint = f"http://127.0.0.1:{port}/health"
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"Packaged Core Hub exited before becoming healthy ({process.returncode}).")
                try:
                    with urllib.request.urlopen(endpoint, timeout=1) as response:
                        result = json.loads(response.read().decode("utf-8"))
                    if result.get("status") != "ok" or result.get("service") != "vekto-core":
                        raise RuntimeError(f"Unexpected Core Hub health response: {result!r}")
                    print(f"Packaged Core Hub smoke test passed on 127.0.0.1:{port}.", flush=True)
                    return
                except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                    time.sleep(0.25)
            raise TimeoutError("Packaged Core Hub did not answer /health within 30 seconds.")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
