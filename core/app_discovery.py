from __future__ import annotations

import json
import logging
import os
import platform
import shlex
import shutil
import subprocess
import threading
import time
import webbrowser
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WindowsStartApp:
    app_id: str


_index_lock = threading.RLock()
_app_index: dict[str, Path | list[str] | WindowsStartApp] = {}
_index_ready = threading.Event()
_refresh_thread: threading.Thread | None = None
_refresh_interval_seconds = 900


def _index_windows_store_apps() -> dict[str, WindowsStartApp]:
    command = (
        "$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "Get-StartApps | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        entries = json.loads(result.stdout.lstrip("\ufeff"))
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            logger.warning("Get-StartApps returned unexpected JSON; no Store apps were indexed.")
            return {}
        apps = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("Name")
            app_id = entry.get("AppID")
            if isinstance(name, str) and name.strip() and isinstance(app_id, str) and app_id.strip():
                apps.setdefault(name.casefold().strip(), WindowsStartApp(app_id.strip()))
        return apps
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        logger.warning("Unable to enumerate Windows Start Apps; indexed shortcuts remain available: %s", exc)
        return {}


def _index_windows_apps() -> dict[str, Path | WindowsStartApp]:
    apps: dict[str, Path | WindowsStartApp] = {}
    start_dirs = [
        Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        for base in (os.getenv("PROGRAMDATA"), os.getenv("APPDATA"))
        if base
    ]
    for base in start_dirs:
        if not base.exists():
            continue
        for shortcut in base.rglob("*.lnk"):
            apps.setdefault(shortcut.stem.casefold(), shortcut)
    for name, app in _index_windows_store_apps().items():
        apps[name] = app
    return apps


def _index_macos_apps() -> dict[str, Path]:
    apps: dict[str, Path] = {}
    for base in (Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")):
        if not base.exists():
            continue
        for bundle in base.glob("*.app"):
            apps.setdefault(bundle.stem.casefold(), bundle)

    try:
        result = subprocess.run(
            ["mdfind", "kMDItemKind == 'Application'"],
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=True,
        )
        for item in result.stdout.splitlines():
            bundle = Path(item.strip())
            if bundle.suffix.casefold() == ".app" and bundle.exists():
                apps.setdefault(bundle.stem.casefold(), bundle)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Spotlight application discovery failed; indexed standard app folders only: %s", exc)
    return apps


def _index_linux_apps() -> dict[str, list[str]]:
    apps: dict[str, list[str]] = {}
    dirs = [
        Path("/usr/share/applications"),
        Path.home() / ".local" / "share" / "applications",
    ]
    for base in dirs:
        if not base.exists():
            continue
        for desktop in base.glob("*.desktop"):
            name = None
            exec_cmd = None
            try:
                for line in desktop.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("Name=") and name is None:
                        name = line.split("=", 1)[1].strip().casefold()
                    elif line.startswith("Exec=") and exec_cmd is None:
                        exec_cmd = line.split("=", 1)[1].strip()
                if name and exec_cmd:
                    command = shlex.split(exec_cmd)
                    command = [arg for arg in command if "%" not in arg]
                    if command:
                        apps.setdefault(name, command)
            except (OSError, ValueError):
                logger.debug("Skipping unreadable or malformed desktop entry: %s", desktop, exc_info=True)
    return apps


def _scan_installed_apps() -> dict[str, Path | list[str] | WindowsStartApp]:
    system = platform.system()
    if system == "Windows":
        return _index_windows_apps()
    if system == "Darwin":
        return _index_macos_apps()
    return _index_linux_apps()


def refresh_app_index() -> int:
    """Rebuild the in-memory app index and return its entry count."""
    global _app_index
    refreshed = _scan_installed_apps()
    with _index_lock:
        _app_index = refreshed
        _index_ready.set()
    logger.info("Indexed %d installed applications.", len(refreshed))
    print(f"[App Discovery] Indexed {len(refreshed)} applications.", flush=True)
    return len(refreshed)


def get_app_index() -> dict[str, Path | list[str] | WindowsStartApp]:
    with _index_lock:
        return dict(_app_index)


def start_app_index_refresh(interval_seconds: int = _refresh_interval_seconds) -> None:
    """Start one daemon refresher; the initial index is built before returning."""
    global _refresh_thread, _refresh_interval_seconds
    _refresh_interval_seconds = max(60, interval_seconds)
    if _refresh_thread and _refresh_thread.is_alive():
        return
    try:
        refresh_app_index()
    except Exception:
        logger.exception("Unable to build the installed application index at startup.")
        _index_ready.set()

    def refresh_loop() -> None:
        while True:
            time.sleep(_refresh_interval_seconds)
            try:
                refresh_app_index()
            except Exception:
                logger.exception("Unable to refresh the installed application index.")

    _refresh_thread = threading.Thread(target=refresh_loop, name="vekto-app-index", daemon=True)
    _refresh_thread.start()


def _find_local_match(query: str, index: dict[str, Path | list[str] | WindowsStartApp]) -> str | None:
    target = " ".join(query.casefold().split())
    if target in index:
        return target

    substring_matches = [name for name in index if target and target in name]
    if len(substring_matches) == 1:
        return substring_matches[0]
    if substring_matches:
        return min(substring_matches, key=len)

    close = get_close_matches(target, list(index), n=1, cutoff=0.72)
    return close[0] if close else None


def _resolve_alias(query: str, index: dict[str, Path | list[str] | WindowsStartApp]) -> str | None:
    if not index:
        return None

    from core.providers import ask_llm

    candidates = sorted(index)
    raw = ask_llm(
        system_prompt=(
            "Resolve the user's application alias to exactly one name from the installed application "
            "list. Return only JSON: {\"app\": \"exact installed name\"} or {\"app\": null}. "
            "Never suggest a command, URL, or app outside the list."
        ),
        user_prompt=f"User app name: {query}\nInstalled applications: {json.dumps(candidates)}",
    )
    cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    result = json.loads(cleaned)
    resolved = result.get("app")
    return resolved if isinstance(resolved, str) and resolved in index else None


def lookup_installed_app(query: str, resolve_alias: bool = False) -> str | None:
    index = get_app_index()
    if not _index_ready.is_set():
        try:
            refresh_app_index()
        except Exception:
            logger.exception("Unable to build the installed application index.")
            return None
        index = get_app_index()

    match = _find_local_match(query, index)
    if match:
        return match
    if resolve_alias:
        try:
            return _resolve_alias(query, index)
        except Exception:
            logger.warning("LLM app-alias resolution failed for %r.", query, exc_info=True)
    return None


def _focus_existing_windows_app(app_name: str) -> bool:
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        matching_windows = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def inspect_window(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            title_length = user32.GetWindowTextLengthW(hwnd)
            if not title_length:
                return True
            title = ctypes.create_unicode_buffer(title_length + 1)
            user32.GetWindowTextW(hwnd, title, len(title))
            if app_name.casefold() in title.value.casefold():
                matching_windows.append(hwnd)
                return False
            return True

        user32.EnumWindows(callback_type(inspect_window), 0)
        if not matching_windows:
            return False
        hwnd = matching_windows[0]
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        logger.warning("Unable to focus an existing Windows window for %r.", app_name, exc_info=True)
        return False


def _activate_existing_macos_app(app_name: str) -> bool:
    safe_name = app_name.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")
    process_query = (
        'tell application "System Events" to get name of every application process '
        f'whose name is "{safe_name}"'
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", process_query],
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or app_name.casefold() not in result.stdout.casefold():
            return False
        activate = f'tell application "{safe_name}" to activate'
        subprocess.run(
            ["osascript", "-e", activate],
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        logger.warning("Unable to activate an existing macOS app %r via osascript.", app_name, exc_info=True)
        return False


def _is_whatsapp(query: str, match: str | None = None) -> bool:
    return any(
        name.casefold().strip().startswith("whatsapp")
        for name in (query, match or "")
        if name.strip()
    )


def _open_whatsapp_web() -> dict:
    url = "https://web.whatsapp.com"
    try:
        opened = webbrowser.open(url)
    except Exception as exc:
        logger.exception("Unable to launch the WhatsApp Store app or web fallback.")
        return {"status": "error", "reason": f"Unable to open {url}: {exc}"}
    if not opened:
        logger.error("No browser accepted the WhatsApp web fallback URL.")
        return {"status": "error", "reason": f"No browser opened {url}"}
    print(f"[App Discovery] WhatsApp fallback opened: {url}", flush=True)
    return {"status": "ok", "executed": "open_url", "resolved": url}


def launch_installed_app(query: str) -> dict:
    """Launch a cached installed app without shell interpretation."""
    match = lookup_installed_app(query, resolve_alias=True)
    index = get_app_index()
    if match:
        target = index[match]
        system = platform.system()
        try:
            if system == "Windows":
                if _focus_existing_windows_app(match):
                    return {"status": "ok", "executed": "focus_app", "resolved": match}
                if isinstance(target, WindowsStartApp):
                    os.startfile(f"shell:AppsFolder\\{target.app_id}")
                    return {"status": "ok", "executed": "open_app", "resolved": match}
                os.startfile(str(target))
                return {"status": "ok", "executed": "open_app", "resolved": Path(target).name}
            if system == "Darwin":
                app_name = Path(target).stem
                if _activate_existing_macos_app(app_name):
                    return {"status": "ok", "executed": "focus_app", "resolved": app_name}
                subprocess.Popen(["open", "-a", str(target)], shell=False)
                return {"status": "ok", "executed": "open_app", "resolved": Path(target).name}

            executable = shutil.which(target[0]) if isinstance(target, list) else None
            if executable:
                subprocess.Popen([executable, *target[1:]], shell=False)
                return {"status": "ok", "executed": "open_app", "resolved": executable}
        except Exception:
            if not _is_whatsapp(query, match):
                raise
            logger.exception("WhatsApp app launch failed; opening WhatsApp Web instead.")
            return _open_whatsapp_web()

    executable = shutil.which(query.strip())
    if executable:
        subprocess.Popen([executable], shell=False)
        return {"status": "ok", "executed": "open_app", "resolved": executable}

    if _is_whatsapp(query, match):
        logger.info("WhatsApp app was not indexed; opening WhatsApp Web.")
        return _open_whatsapp_web()

    return {"status": "not_found", "reason": f"No installed application matched '{query}'"}
