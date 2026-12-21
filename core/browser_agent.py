from __future__ import annotations

import json
import queue
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright
from playwright._impl._driver import compute_driver_executable

from core.config import load_config
from core.providers import ask_llm
from core.security import validate_safe_url

BROWSER_SYSTEM_PROMPT = """You are Vekto Browser Agent.
Given a user goal, the page accessibility snapshot, and indexed interactive controls,
return ONLY a JSON array containing up to 5 next actions:
- {"action": "goto", "url": "https://..."}
- {"action": "click", "id": int}
- {"action": "type", "id": int, "text": "string", "press_enter": true|false}
- {"action": "scroll", "direction": "down"|"up"}
- {"action": "pause_for_user", "reason": "string"}
- {"action": "done", "summary": "string"}
ALWAYS emit pause_for_user before OTP entry, login credentials, payment, or final booking confirmation.
Use only indexed control IDs from the current page. Stop the batch after navigation or a page-changing action.
Return strictly valid JSON array. No markdown."""


def _extract_interactive_elements(page) -> list[dict]:
    return page.evaluate("""() => {
        const els = Array.from(document.querySelectorAll(
            'a, button, input, select, textarea, [role="button"], [role="combobox"], ' +
            '[role="link"], [role="menuitem"], [role="option"], [role="checkbox"], ' +
            '[role="radio"], [role="tab"], [role="switch"], [role="textbox"], [contenteditable="true"]'
        ));
        const results = [];
        let id = 0;
        for (const el of els) {
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) continue;
            el.setAttribute('data-vekto-id', id);
            const implicitRoles = {
                A: 'link',
                BUTTON: 'button',
                SELECT: 'combobox',
                TEXTAREA: 'textbox',
                INPUT: ['checkbox', 'radio', 'button', 'submit', 'reset', 'range'].includes(el.type)
                    ? (el.type === 'range' ? 'slider' : (['button', 'submit', 'reset'].includes(el.type) ? 'button' : el.type))
                    : 'textbox'
            };
            const label = el.labels && el.labels.length
                ? Array.from(el.labels).map(label => label.innerText).join(' ')
                : '';
            const metadata = [
                el.getAttribute('name'),
                el.id,
                el.getAttribute('aria-label'),
                el.getAttribute('placeholder'),
                label
            ].join(' ').toLowerCase();
            const sensitiveTerms = [
                'password', 'passcode', 'username', 'user name', 'login',
                'email', 'phone number', 'one-time-code', 'otp',
                'verification code', 'credit card', 'card number', 'cvv',
                'security code', 'billing', 'payment'
            ];
            const autocomplete = (el.getAttribute('autocomplete') || '').toLowerCase();
            results.push({
                id: id,
                tag: el.tagName.toLowerCase(),
                type: el.getAttribute('type') || '',
                role: el.getAttribute('role') || implicitRoles[el.tagName] || '',
                editable: el.isContentEditable || el.tagName === 'TEXTAREA' ||
                    (el.tagName === 'INPUT' && !['button', 'submit', 'reset', 'checkbox', 'radio', 'file'].includes(el.type)),
                sensitive: ['password', 'email', 'tel'].includes((el.type || '').toLowerCase()) ||
                    autocomplete.includes('password') || autocomplete.includes('one-time-code') ||
                    autocomplete.includes('cc-') || autocomplete.includes('username') ||
                    sensitiveTerms.some(term => metadata.includes(term)),
                text: (el.getAttribute('aria-label') || label || el.innerText ||
                    el.getAttribute('placeholder') || el.getAttribute('title') || '').trim().slice(0, 80)
            });
            id++;
            if (id >= 120) break;
        }
        return results;
    }""")


def _parse_action_batch(raw: str) -> list[dict]:
    cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    parsed = json.loads(cleaned)
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list) or not parsed or len(parsed) > 5:
        raise ValueError("Browser agent must return a non-empty array of at most 5 actions.")
    if any(not isinstance(action, dict) for action in parsed):
        raise ValueError("Browser agent returned a malformed action.")
    return parsed


def _validate_action_batch(decisions: list[dict], elements: list[dict]) -> None:
    elements_by_id = {element["id"]: element for element in elements}
    for decision in decisions:
        action = decision.get("action")
        if action == "goto":
            if not isinstance(decision.get("url"), str) or not decision["url"].strip():
                raise ValueError("Browser agent returned an invalid URL.")
            validate_safe_url(decision["url"])
        elif action == "click":
            target_id = decision.get("id")
            if isinstance(target_id, bool) or not isinstance(target_id, int) or target_id not in elements_by_id:
                raise ValueError("Browser agent selected a control ID not present on the current page.")
        elif action == "type":
            target_id = decision.get("id")
            if isinstance(target_id, bool) or not isinstance(target_id, int):
                raise ValueError("Browser agent returned an invalid control ID.")
            target = elements_by_id.get(target_id)
            if target is None or not target["editable"]:
                raise ValueError("Browser agent selected a non-editable or unknown control for typing.")
            if not isinstance(decision.get("text"), str):
                raise ValueError("Browser agent returned invalid text input.")
            if "press_enter" in decision and not isinstance(decision["press_enter"], bool):
                raise ValueError("Browser agent returned an invalid press_enter value.")
        elif action == "scroll":
            if decision.get("direction") not in ("down", "up"):
                raise ValueError("Browser agent returned an invalid scroll direction.")
        elif action == "done":
            if not isinstance(decision.get("summary"), str):
                raise ValueError("Browser agent returned an invalid completion summary.")
        elif action != "pause_for_user":
            raise ValueError(f"Browser agent returned unsupported action: {action}")


def _sensitive_action_reason(decisions: list[dict], elements: list[dict]) -> str | None:
    elements_by_id = {element["id"]: element for element in elements}
    confirmation_terms = {
        "pay", "payment", "purchase", "checkout", "book", "booking",
        "confirm", "confirmation", "order", "reserve", "reservation",
    }
    for decision in decisions:
        action = decision.get("action")
        target = elements_by_id.get(decision.get("id"))
        if action == "type" and target and target.get("sensitive"):
            return "This field may contain login, one-time-code, or payment information."
        if action == "click" and target:
            words = set(target.get("text", "").casefold().replace("-", " ").split())
            if words.intersection(confirmation_terms):
                return "This action may submit payment or confirm a booking or order."
    return None


def _wait_for_dom_after_action(page) -> None:
    try:
        page.wait_for_load_state("domcontentloaded", timeout=1500)
    except PlaywrightTimeoutError:
        pass


def _ensure_managed_chromium(playwright) -> None:
    executable = Path(playwright.chromium.executable_path)
    if executable.is_file():
        return

    node_executable, driver_cli = compute_driver_executable()
    print("[Browser Agent] Chromium is missing; installing the browser on first use.", flush=True)
    result = subprocess.run(
        [node_executable, driver_cli, "install", "--no-shell", "chromium"],
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip()[-2000:] or result.stdout.strip()[-2000:]
        raise RuntimeError(
            f"Unable to install managed Chromium (exit code {result.returncode}). "
            f"Check the network and retry. {detail}"
        )
    if not executable.is_file():
        raise RuntimeError(f"Chromium installer completed but the expected browser is missing: {executable}")
    print("[Browser Agent] Chromium installation completed.", flush=True)


def _run_browser_steps(page, goal: str, step_budget: int) -> dict:
    from desktop.agent import STOP_EVENT

    history = []
    for step_num in range(1, step_budget + 1):
        from desktop.agent_status import set_agent_status

        print(f"[Browser Agent] Step {step_num}/{step_budget} at {page.url}", flush=True)
        set_agent_status("thinking")
        elements = _extract_interactive_elements(page)
        accessibility_snapshot = page.locator("body").aria_snapshot()[:12000]
        prompt = (
            f"Goal: {goal}\n"
            f"Current URL: {page.url}\n"
            f"History: {json.dumps(history[-5:])}\n"
            f"Accessibility snapshot:\n{accessibility_snapshot}\n"
            f"Indexed interactive controls: {json.dumps(elements)}"
        )
        raw = ask_llm(system_prompt=BROWSER_SYSTEM_PROMPT, user_prompt=prompt)
        decisions = _parse_action_batch(raw)
        history.append({"step": step_num, "decisions": decisions})

        pause = next((item for item in decisions if item.get("action") == "pause_for_user"), None)
        if pause is not None:
            print(f"[Browser Agent] Paused for user: {pause.get('reason', 'user input required')}", flush=True)
            return {"status": "pause_for_user", "details": pause, "url": page.url, "history": history}
        _validate_action_batch(decisions, elements)
        sensitive_reason = _sensitive_action_reason(decisions, elements)
        if sensitive_reason:
            print(f"[Browser Agent] Paused for user: {sensitive_reason}", flush=True)
            return {
                "status": "pause_for_user",
                "details": {"action": "pause_for_user", "reason": sensitive_reason},
                "url": page.url,
                "history": history,
            }

        page_url_before_batch = page.url
        set_agent_status("acting")
        for decision in decisions:
            if STOP_EVENT.is_set():
                print("[Browser Agent] Stopped by user.", flush=True)
                return {"status": "stopped", "url": page.url, "history": history}
            action = decision.get("action")
            if action == "goto":
                print(f"[Browser Agent] Navigating to {decision['url']}", flush=True)
            elif action == "type":
                print(f"[Browser Agent] Action: type into control {decision['id']} ({len(decision['text'])} chars)", flush=True)
            else:
                print(f"[Browser Agent] Action: {action}", flush=True)
            if action == "goto":
                page.goto(validate_safe_url(decision["url"]), wait_until="domcontentloaded")
            elif action == "click":
                target_id = decision.get("id")
                locator = page.locator(f'[data-vekto-id="{target_id}"]').first
                locator.click(timeout=5000)
                _wait_for_dom_after_action(page)
            elif action == "type":
                target_id = decision.get("id")
                locator = page.locator(f'[data-vekto-id="{target_id}"]').first
                locator.fill(decision["text"])
                if decision.get("press_enter"):
                    locator.press("Enter")
                    _wait_for_dom_after_action(page)
            elif action == "scroll":
                page.mouse.wheel(0, 600 if decision["direction"] == "down" else -600)
            elif action == "done":
                print("[Browser Agent] Goal completed.", flush=True)
                return {"status": "done", "details": decision, "url": page.url, "history": history}

            if page.url != page_url_before_batch:
                break
            if page.locator("body").aria_snapshot() != accessibility_snapshot:
                break

    print(f"[Browser Agent] Reached max_steps={step_budget}; browser left open.", flush=True)
    return {"status": "max_steps_reached", "url": page.url, "history": history}


@dataclass
class _BrowserJob:
    goal: str
    start_url: Optional[str]
    max_steps: Optional[int]
    completed: threading.Event = field(default_factory=threading.Event)
    result: Optional[dict] = None
    error: Optional[Exception] = None


def _select_or_open_page(context, start_url: Optional[str], default_url: str):
    pages = [page for page in context.pages if not page.is_closed()]
    if start_url:
        target = urlsplit(start_url)
        for page in reversed(pages):
            current = urlsplit(page.url)
            if current.hostname == target.hostname and current.path.rstrip("/") == target.path.rstrip("/"):
                if target.query and current.query != target.query:
                    print(f"[Browser Agent] Navigating to {start_url}", flush=True)
                    page.goto(start_url, wait_until="domcontentloaded")
                return page
        page = next((item for item in pages if item.url == "about:blank"), None)
        if page is None:
            page = context.new_page()
        print(f"[Browser Agent] Navigating to {start_url}", flush=True)
        page.goto(start_url, wait_until="domcontentloaded")
        return page

    if pages:
        return pages[-1]
    page = context.new_page()
    print(f"[Browser Agent] Navigating to {default_url}", flush=True)
    page.goto(default_url, wait_until="domcontentloaded")
    return page


class _BrowserWorker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: queue.Queue[_BrowserJob | None] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._closing = False

    def submit(self, job: _BrowserJob) -> dict:
        with self._lock:
            if self._closing:
                raise RuntimeError("Browser agent is shutting down.")
            if self._thread is None or not self._thread.is_alive():
                self._jobs = queue.Queue()
                self._thread = threading.Thread(
                    target=self._run,
                    name="vekto-browser-agent",
                    daemon=True,
                )
                self._thread.start()
            self._jobs.put(job)

        job.completed.wait()
        if job.error:
            raise job.error
        if job.result is None:
            raise RuntimeError("Browser agent finished without an execution result.")
        return job.result

    def close(self) -> None:
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                self._thread = None
                return
            self._closing = True
            self._jobs.put(None)
        thread.join(timeout=15)
        if thread.is_alive():
            print("[Browser Agent] Shutdown timed out; browser worker remains active.", flush=True)
            return
        with self._lock:
            if self._thread is thread:
                self._thread = None
                self._closing = False
                self._jobs = queue.Queue()

    def _run(self) -> None:
        context = None
        browser = None
        try:
            with sync_playwright() as playwright:
                _ensure_managed_chromium(playwright)
                while True:
                    job = self._jobs.get()
                    if job is None:
                        break
                    try:
                        config = load_config()
                        default_url = validate_safe_url(config.browser_start_url)
                        start_url = validate_safe_url(job.start_url) if job.start_url else None
                        step_budget = job.max_steps or config.browser_max_steps
                        if context is None:
                            if config.browser_persistent_context:
                                profile_path = Path.home() / ".vekto" / "browser_profile"
                                profile_path.mkdir(parents=True, exist_ok=True)
                                context = playwright.chromium.launch_persistent_context(
                                    str(profile_path),
                                    headless=False,
                                )
                            else:
                                browser = playwright.chromium.launch(headless=False)
                                context = browser.new_context()
                        page = _select_or_open_page(context, start_url, default_url)
                        job.result = _run_browser_steps(page, job.goal, step_budget)
                    except Exception as exc:
                        job.error = exc
                        print(f"[Browser Agent] Error: {type(exc).__name__}: {exc}", flush=True)
                    finally:
                        job.completed.set()
        except Exception as exc:
            print(f"[Browser Agent] Error: {type(exc).__name__}: {exc}", flush=True)
            while True:
                try:
                    job = self._jobs.get_nowait()
                except queue.Empty:
                    break
                if job is not None:
                    job.error = exc
                    job.completed.set()
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception as exc:
                    print(f"[Browser Agent] Error while closing context: {exc}", flush=True)
            if browser is not None:
                try:
                    browser.close()
                except Exception as exc:
                    print(f"[Browser Agent] Error while closing browser: {exc}", flush=True)


_browser_worker = _BrowserWorker()


def run_browser_task(goal: str, start_url: Optional[str] = None, max_steps: Optional[int] = None) -> dict:
    return _browser_worker.submit(_BrowserJob(goal, start_url, max_steps))


def close_browser_agent() -> None:
    _browser_worker.close()
