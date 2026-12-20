from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal, Optional
from urllib.parse import quote_plus, urlsplit

from core.app_discovery import lookup_installed_app
from core.providers import ask_llm
from core.security import ALLOWED_KEYS, validate_safe_url

ROUTER_SYSTEM_PROMPT = """You are Vekto's fast human-intent planner.
Understand English, Hindi, and Hinglish, and classify the complete user goal into exactly one JSON object:
{
  "route": "local_os" | "web_browser" | "desktop_vision",
  "action": "open_app" | "open_url" | "search" | "type_text" | "scroll" | "none",
  "value": "string or null",
  "amount": int,
  "start_url": "safe http(s) URL or null"
}
Use local_os only for one direct computer action. Use web_browser for multi-step web goals
such as finding or booking travel, switching to a browser tab, or composing/submitting a
message in a web app; preserve the complete user goal for the browser agent and choose a
useful public search/start URL when appropriate. For a request to write in Gemini, use
https://gemini.google.com/app. Use desktop_vision only for an
ambiguous native-app task that needs visual interaction. Never turn a clear web goal into
desktop_vision. Return only valid JSON."""

_WEBSITE_TARGETS = {
    "youtube": "https://www.youtube.com",
    "you tube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "gemini": "https://gemini.google.com/app",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "wikipedia": "https://www.wikipedia.org",
    "reddit": "https://www.reddit.com",
    "github": "https://github.com",
    "amazon": "https://www.amazon.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "x": "https://x.com",
}

_OPEN_PREFIXES = ("open ", "launch ", "start ", "go to ", "visit ", "खोलो ", "खोल ")
_SEARCH_PREFIXES = ("search for ", "search ", "google ", "look up ", "find ")


@dataclass
class RouteDecision:
    route: Literal["local_os", "web_browser", "desktop_vision"]
    action: str = "none"
    value: Optional[str] = None
    amount: int = 0
    start_url: Optional[str] = None


def _strip_prefix(text: str, prefixes: tuple[str, ...]) -> str | None:
    normalized = " ".join(text.casefold().split())
    for prefix in prefixes:
        if normalized.startswith(prefix):
            return normalized[len(prefix):].strip()
    return None


def _direct_url(value: str) -> str | None:
    candidate = value.strip().rstrip(".,!?")
    if not candidate or any(char.isspace() for char in candidate):
        return None
    try:
        has_scheme = "://" in candidate
        parsed = urlsplit(candidate if has_scheme else f"https://{candidate}")
        if not parsed.hostname or (not has_scheme and "." not in parsed.hostname):
            return None
        return validate_safe_url(candidate if has_scheme else f"https://{candidate}")
    except ValueError:
        return None


def _multistep_tab_command(text: str) -> RouteDecision | None:
    words = {
        word.strip(".,!?;:'\"()[]{}").casefold()
        for word in text.split()
    }
    mentions_browser = bool(words.intersection({"chrome", "browser", "tab", "tabs"}))
    mentions_composition = bool(words.intersection({"write", "type", "enter", "send", "ask", "prompt"}))
    if mentions_browser and mentions_composition and "gemini" in words:
        return RouteDecision(
            route="web_browser",
            start_url=_WEBSITE_TARGETS["gemini"],
        )
    return None


def _travel_search_start_url(text: str) -> str | None:
    words = {
        word.strip(".,!?;:'\"()[]{}").casefold()
        for word in text.split()
    }
    flight_terms = {"flight", "flights", "airfare", "airline"}
    train_terms = {"train", "trains", "rail"}
    if words.intersection(flight_terms):
        return f"https://www.google.com/travel/flights?q={quote_plus(text.strip())}"
    if words.intersection(train_terms):
        return f"https://www.google.com/search?q={quote_plus(text.strip() + ' train ticket booking')}"
    return None


def _classify_instant_control(text: str) -> RouteDecision | None:
    words = [word.strip(".,!?;:'\"()[]{}").casefold() for word in text.split()]
    if not words:
        return None

    if words[0] == "please":
        words = words[1:]
    if words and words[-1] == "please":
        words = words[:-1]

    if len(words) >= 2 and words[0] == "scroll" and words[1] in {"up", "down"}:
        modifiers = words[2:]
        amount = 3
        if modifiers in (["a", "bit"], ["a", "little"], ["a", "little", "bit"]):
            amount = 2
        elif modifiers:
            if len(modifiers) not in (1, 2):
                return None
            try:
                amount = int(modifiers[0])
            except ValueError:
                return None
            if not 1 <= amount <= 10:
                return None
            if len(modifiers) == 2 and modifiers[1] not in {"notch", "notches", "step", "steps"}:
                return None
        return RouteDecision(
            route="local_os",
            action="scroll",
            amount=amount if words[1] == "up" else -amount,
        )

    phrases = {
        ("next", "tab"): ("browser_shortcut", "next_tab"),
        ("go", "to", "next", "tab"): ("browser_shortcut", "next_tab"),
        ("switch", "to", "next", "tab"): ("browser_shortcut", "next_tab"),
        ("previous", "tab"): ("browser_shortcut", "previous_tab"),
        ("prev", "tab"): ("browser_shortcut", "previous_tab"),
        ("go", "to", "previous", "tab"): ("browser_shortcut", "previous_tab"),
        ("switch", "to", "previous", "tab"): ("browser_shortcut", "previous_tab"),
        ("new", "tab"): ("browser_shortcut", "new_tab"),
        ("open", "new", "tab"): ("browser_shortcut", "new_tab"),
        ("open", "a", "new", "tab"): ("browser_shortcut", "new_tab"),
        ("press", "ctrl+t"): ("browser_shortcut", "new_tab"),
        ("press", "control+t"): ("browser_shortcut", "new_tab"),
        ("press", "cmd+t"): ("browser_shortcut", "new_tab"),
        ("press", "command+t"): ("browser_shortcut", "new_tab"),
        ("press", "ctrl+tab"): ("browser_shortcut", "next_tab"),
        ("press", "control+tab"): ("browser_shortcut", "next_tab"),
        ("press", "ctrl+shift+tab"): ("browser_shortcut", "previous_tab"),
        ("press", "control+shift+tab"): ("browser_shortcut", "previous_tab"),
    }
    phrase = phrases.get(tuple(words))
    if phrase:
        return RouteDecision(route="local_os", action=phrase[0], value=phrase[1])

    if len(words) == 2 and words[0] == "press":
        key = {"return": "enter", "esc": "escape"}.get(words[1], words[1])
        if key in ALLOWED_KEYS:
            return RouteDecision(route="local_os", action="press_key", value=key)
    return None


def classify_local_intent(text: str) -> RouteDecision | None:
    """Resolve unambiguous URLs, known web destinations, searches, and cached apps locally."""
    instant = _classify_instant_control(text)
    if instant:
        return instant
    normalized = " ".join(text.casefold().split())
    direct = _direct_url(normalized)
    if direct:
        return RouteDecision(route="local_os", action="open_url", value=direct)

    target = _strip_prefix(normalized, _OPEN_PREFIXES)
    if target is not None:
        if target in _WEBSITE_TARGETS:
            return RouteDecision(route="local_os", action="open_url", value=_WEBSITE_TARGETS[target])
        if target in {"whatsapp", "whats app"}:
            return RouteDecision(route="local_os", action="open_app", value="whatsapp")
        direct = _direct_url(target)
        if direct:
            return RouteDecision(route="local_os", action="open_url", value=direct)
        app = lookup_installed_app(target)
        if app:
            return RouteDecision(route="local_os", action="open_app", value=app)

    search_query = _strip_prefix(normalized, _SEARCH_PREFIXES)
    if search_query:
        search_url = f"https://www.google.com/search?q={quote_plus(search_query)}"
        return RouteDecision(route="local_os", action="open_url", value=search_url)

    app = lookup_installed_app(normalized)
    if app:
        return RouteDecision(route="local_os", action="open_app", value=app)
    return None


def classify_intent(text: str) -> RouteDecision:
    """Use a zero-model local route for obvious commands, then the configured LLM."""
    tab_decision = _multistep_tab_command(text)
    if tab_decision:
        return tab_decision

    local_decision = classify_local_intent(text)
    if local_decision:
        return local_decision

    try:
        raw = ask_llm(system_prompt=ROUTER_SYSTEM_PROMPT, user_prompt=text)
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        data = json.loads(cleaned)
        route = data.get("route")
        if route not in ("local_os", "web_browser", "desktop_vision"):
            raise ValueError("Intent planner returned an unsupported route.")
        action = str(data.get("action", "none"))
        start_url = data.get("start_url")
        if start_url is not None:
            if not isinstance(start_url, str):
                raise ValueError("Intent planner returned an invalid start URL.")
            start_url = validate_safe_url(start_url)
        if route == "web_browser":
            travel_url = _travel_search_start_url(text)
            if travel_url:
                configured_host = urlsplit(start_url).hostname if start_url else None
                configured_path = urlsplit(start_url).path if start_url else None
                if not start_url or (
                    configured_host in {"google.com", "www.google.com"}
                    and configured_path in {"", "/"}
                ):
                    start_url = travel_url
        value = data.get("value")
        if value is not None and not isinstance(value, str):
            raise ValueError("Intent planner returned an invalid action value.")
        return RouteDecision(
            route=route,
            action=action,
            value=value,
            amount=int(data.get("amount", 0) or 0),
            start_url=start_url,
        )
    except Exception as exc:
        raise RuntimeError("Unable to plan the command with the configured intent model.") from exc
