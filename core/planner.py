import json

from core.providers import ask_llm

SYSTEM_PROMPT = """You are Vekto, an autonomous cross-platform computer-use agent.
You understand English, Hindi, and Hinglish.
Analyze the screenshot and return ONLY a JSON array of atomic actions to achieve the user's goal.
Allowed actions:
- {"action": "click", "x": int, "y": int}
- {"action": "double_click", "x": int, "y": int}
- {"action": "type_text", "value": "string"}
- {"action": "press_key", "value": "enter|tab|escape|backspace|space"}
- {"action": "scroll", "amount": int}
- {"action": "open_url", "value": "https://..."}
- {"action": "open_app", "value": "installed app name"}
Return strictly valid JSON array. No markdown fences."""

ACCESSIBILITY_SYSTEM_PROMPT = """You are Vekto, an autonomous computer-use agent.
Use the provided foreground-window accessibility controls to choose actions.
Return a JSON array with no more than 5 atomic actions:
- {"action": "click", "id": int}
- {"action": "type_text", "id": int, "value": "string"} (only for Edit, TextField, TextArea, or ComboBox controls)
- {"action": "press_key", "value": "enter|tab|escape|backspace|space|up|down|left|right|delete"}
- {"action": "scroll", "amount": int}
Use only IDs from the supplied controls. Never invent coordinates or IDs.
Return strictly valid JSON array. No markdown fences."""


def plan_actions(command: str, screenshot_b64: str) -> list[dict]:
    raw_text = ask_llm(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=f"User command: {command}",
        image_b64=screenshot_b64,
    )
    cleaned = raw_text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, list):
        raise ValueError("Planner did not return a JSON array of actions.")
    return parsed


def plan_accessible_actions(command: str, elements: list[dict]) -> list[dict]:
    raw_text = ask_llm(
        system_prompt=ACCESSIBILITY_SYSTEM_PROMPT,
        user_prompt=f"User command: {command}\nForeground controls: {json.dumps(elements)}",
    )
    cleaned = raw_text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, list) or len(parsed) > 5:
        raise ValueError("Accessibility planner must return an array of at most 5 actions.")

    valid_keys = {"enter", "tab", "escape", "backspace", "space", "up", "down", "left", "right", "delete"}
    element_by_id = {element["id"]: element for element in elements}
    for action in parsed:
        if not isinstance(action, dict):
            raise ValueError("Accessibility planner returned a malformed action.")
        kind = action.get("action")
        if kind == "click":
            target_id = action.get("id")
            if isinstance(target_id, bool) or not isinstance(target_id, int) or target_id not in element_by_id:
                raise ValueError("Accessibility planner returned an unknown control ID.")
        elif kind == "type_text":
            target_id = action.get("id")
            if isinstance(target_id, bool) or not isinstance(target_id, int) or target_id not in element_by_id:
                raise ValueError("Accessibility planner returned an unknown control ID.")
            if element_by_id[target_id].get("type") not in {"Edit", "TextField", "TextArea", "ComboBox"}:
                raise ValueError("Accessibility planner selected a non-editable control for typing.")
            if not isinstance(action.get("value"), str):
                raise ValueError("Accessibility planner returned invalid text input.")
        elif kind == "press_key":
            if action.get("value") not in valid_keys:
                raise ValueError("Accessibility planner returned a disallowed key.")
        elif kind == "scroll":
            amount = action.get("amount")
            if isinstance(amount, bool) or not isinstance(amount, int) or abs(amount) > 1200:
                raise ValueError("Accessibility planner returned an invalid scroll amount.")
        else:
            raise ValueError("Accessibility planner returned an unsupported action.")
    return parsed
