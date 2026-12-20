import platform
import threading
import time
import webbrowser

import pyautogui
from pynput import keyboard

from core.app_discovery import launch_installed_app
from core.security import ALLOWED_BROWSER_SHORTCUTS, ALLOWED_KEYS, validate_safe_url

pyautogui.FAILSAFE = True
STOP_EVENT = threading.Event()


def _on_key_press(key):
    if key == keyboard.Key.esc:
        STOP_EVENT.set()
        print("\n[Vekto] Emergency STOP triggered (Esc).")


_listener = keyboard.Listener(on_press=_on_key_press)
_listener.daemon = True
_listener.start()


def bezier_move(target_x: int, target_y: int, duration: float = 0.25) -> None:
    start_x, start_y = pyautogui.position()
    ctrl_x = (start_x + target_x) / 2 + (target_y - start_y) * 0.12
    ctrl_y = (start_y + target_y) / 2 - (target_x - start_x) * 0.12

    steps = max(12, int(duration * 60))
    for i in range(1, steps + 1):
        if STOP_EVENT.is_set():
            return
        t = i / steps
        x = (1 - t) ** 2 * start_x + 2 * (1 - t) * t * ctrl_x + t ** 2 * target_x
        y = (1 - t) ** 2 * start_y + 2 * (1 - t) * t * ctrl_y + t ** 2 * target_y
        pyautogui.moveTo(int(x), int(y), _pause=False)
        time.sleep(duration / steps)


def execute_action(step: dict) -> dict:
    if STOP_EVENT.is_set():
        return {"status": "stopped", "reason": "Emergency kill switch active"}

    action = step.get("action")
    if action == "click":
        bezier_move(int(step["x"]), int(step["y"]))
        pyautogui.click()
    elif action == "double_click":
        bezier_move(int(step["x"]), int(step["y"]))
        pyautogui.doubleClick()
    elif action == "type_text":
        pyautogui.write(str(step.get("value", "")), interval=0.02)
    elif action == "press_key":
        key = str(step.get("value", "")).lower()
        if key not in ALLOWED_KEYS:
            return {"status": "blocked", "reason": f"Disallowed key: {key}"}
        pyautogui.press(key)
    elif action == "browser_shortcut":
        shortcut = str(step.get("value", ""))
        if shortcut not in ALLOWED_BROWSER_SHORTCUTS:
            return {"status": "blocked", "reason": f"Disallowed browser shortcut: {shortcut}"}
        if shortcut == "next_tab":
            pyautogui.hotkey("ctrl", "tab")
        elif shortcut == "previous_tab":
            pyautogui.hotkey("ctrl", "shift", "tab")
        else:
            modifier = "command" if platform.system() == "Darwin" else "ctrl"
            pyautogui.hotkey(modifier, "t")
    elif action == "scroll":
        pyautogui.scroll(int(step.get("amount", -500)))
    elif action == "open_url":
        safe_url = validate_safe_url(str(step.get("value", "")))
        webbrowser.open(safe_url)
    elif action == "open_app":
        return launch_installed_app(str(step.get("value", "")))
    elif action == "search":
        mod = "command" if platform.system() == "Darwin" else "ctrl"
        pyautogui.hotkey(mod, "l")
        time.sleep(0.1)
        pyautogui.write(str(step.get("value", "")), interval=0.02)
        pyautogui.press("enter")
    else:
        return {"status": "ignored", "reason": f"Unknown action: {action}"}

    return {"status": "ok", "executed": action}


def execute_accessible_action(step: dict, elements: list[dict]) -> dict:
    action = step.get("action")
    if action in ("click", "type_text"):
        target_id = step.get("id")
        element = next((item for item in elements if item.get("id") == target_id), None)
        if element is None:
            return {"status": "blocked", "reason": "Unknown accessibility control ID"}
        if action == "type_text" and element.get("type") not in {"Edit", "TextField", "TextArea", "ComboBox"}:
            return {"status": "blocked", "reason": "Typing is limited to editable controls"}
        if STOP_EVENT.is_set():
            return {"status": "stopped", "reason": "Emergency kill switch active"}
        pyautogui.click(int(element["x"]), int(element["y"]))
        if action == "type_text":
            if STOP_EVENT.is_set():
                return {"status": "stopped", "reason": "Emergency kill switch active"}
            pyautogui.write(str(step["value"]), interval=0.02)
        return {"status": "ok", "executed": action, "control_id": target_id}
    return execute_action(step)
