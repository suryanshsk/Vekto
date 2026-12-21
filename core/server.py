import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager
from collections import defaultdict
from typing import Optional
from urllib.parse import urlsplit

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core.browser_agent import close_browser_agent, run_browser_task
from core.app_discovery import start_app_index_refresh
from core.config import ConfigUpdate, get_public_config, load_config, save_config
from core.planner import plan_accessible_actions, plan_actions
from core.router import classify_intent
from core.security import get_or_create_session_token, verify_session_token
from desktop.a11y_scanner import extract_active_window_ui
from desktop.agent_status import get_agent_status, set_agent_status, set_last_action, set_last_transcript
from desktop.agent import STOP_EVENT, execute_accessible_action, execute_action
from desktop.scanner import capture_screen_base64

logger = logging.getLogger(__name__)


def _get_voice_listener():
    from desktop.voice_engine import get_voice_listener

    return get_voice_listener()


def _log_voice_warmup_result(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    try:
        task.result()
    except Exception:
        logger.exception("Voice model warmup failed; it will be retried on the next wake request.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(start_app_index_refresh)
    warmup_task = asyncio.create_task(asyncio.to_thread(_get_voice_listener))
    warmup_task.add_done_callback(_log_voice_warmup_result)
    app.state.voice_warmup_task = warmup_task
    if load_config().always_listen:
        from desktop.wake_daemon import start_wake_daemon

        start_wake_daemon()
    try:
        yield
    finally:
        from desktop.wake_daemon import stop_wake_daemon

        stop_wake_daemon()
        await asyncio.to_thread(close_browser_agent)


app = FastAPI(title="Vekto Core Hub", version="2.0.0", docs_url=None, redoc_url=None, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1", "http://localhost", "null"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Vekto-Token"],
)

_rate_buckets: dict[str, list[float]] = defaultdict(list)
_status_log_lock = threading.Lock()
_last_status_log_signature = None


@app.middleware("http")
async def security_headers_and_rate_limit(request: Request, call_next):
    if request.url.path not in {"/health", "/status"}:
        cfg = load_config()
        now = time.time()
        client_ip = request.client.host if request.client else "unknown"
        bucket = [t for t in _rate_buckets[client_ip] if now - t < 60.0]
        if len(bucket) >= cfg.rate_limit_per_min:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded")
        bucket.append(now)
        _rate_buckets[client_ip] = bucket

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response


class CommandRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    device: str = Field(default="desktop", max_length=20)
    start_url: Optional[str] = None


def _action_description(action: str, value: Optional[str] = None) -> str:
    if action == "open_app":
        return f"Opening {value.title() if value else 'app'}..."
    if action == "open_url":
        host = urlsplit(value or "").hostname
        return f"Opening {host.removeprefix('www.') if host else 'website'}..."
    if action == "search":
        return "Searching the web..."
    if action == "type_text":
        return "Entering text..."
    if action == "click":
        return "Clicking control..."
    if action == "scroll":
        return "Scrolling..."
    if action == "press_key":
        return "Pressing key..."
    if action == "browser_shortcut":
        return "Switching browser tab..." if value != "new_tab" else "Opening a new browser tab..."
    return "Acting on desktop..."


@app.get("/health")
async def health():
    return {"status": "ok", "service": "vekto-core", "version": "2.0.0"}


@app.get("/config", dependencies=[Depends(verify_session_token)])
async def read_config():
    return get_public_config()


@app.post("/config", dependencies=[Depends(verify_session_token)])
async def update_config(payload: ConfigUpdate):
    save_config(payload)
    if payload.always_listen is not None:
        from desktop.wake_daemon import start_wake_daemon, stop_wake_daemon

        if payload.always_listen:
            start_wake_daemon()
        else:
            stop_wake_daemon()
    return {"status": "saved", "config": get_public_config()}


@app.post("/stop", dependencies=[Depends(verify_session_token)])
async def emergency_stop():
    STOP_EVENT.set()
    return {"status": "stopped"}


@app.get("/status", dependencies=[Depends(verify_session_token)])
async def read_status():
    global _last_status_log_signature
    from desktop.wake_daemon import wake_daemon_running

    result = {
        **get_agent_status(),
        "always_listen": load_config().always_listen,
        "wake_daemon_running": wake_daemon_running(),
    }
    signature = (
        result["state"],
        result["state_updated_at"],
        result["last_action_at"],
        result["wake_daemon_running"],
    )
    with _status_log_lock:
        if signature != _last_status_log_signature:
            print(
                f"[Status] state={result['state']} action={result['last_action']!r} "
                f"wake_daemon_running={result['wake_daemon_running']}",
                flush=True,
            )
            _last_status_log_signature = signature
    return result


@app.post("/wake", dependencies=[Depends(verify_session_token)])
async def wake_and_listen():
    STOP_EVENT.clear()
    try:
        listener = await asyncio.to_thread(_get_voice_listener)
    except Exception as exc:
        set_agent_status("error")
        set_last_action("Voice listener unavailable")
        logger.exception("Unable to initialize the voice listener.")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Voice model is unavailable.") from exc
    set_agent_status("listening")
    try:
        audio = await asyncio.to_thread(listener.record_until_silence)
        text = await asyncio.to_thread(listener.transcribe, audio)
    except Exception as exc:
        set_agent_status("error")
        set_last_action("Voice recording failed")
        logger.exception("Voice recording or transcription failed.")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Voice input is unavailable.") from exc
    set_last_transcript(text)
    if not text:
        set_agent_status("listening" if load_config().always_listen else "idle")
        return {"status": "no_speech", "transcript": ""}

    result = await run_command(CommandRequest(text=text, device="voice"))
    return {"status": "ok", "transcript": text, "execution": result}


@app.post("/command", dependencies=[Depends(verify_session_token)])
async def run_command(req: CommandRequest):
    command_started = time.perf_counter()
    route_ms = None
    execution_started = None
    STOP_EVENT.clear()
    set_agent_status("thinking")
    try:
        decision = await asyncio.to_thread(classify_intent, req.text)
        route_ms = (time.perf_counter() - command_started) * 1000
        execution_started = time.perf_counter()
        print(
            f"[Router] Command={req.text!r} -> route={decision.route} "
            f"action={decision.action} value={decision.value!r}",
            flush=True,
        )

        if decision.route == "local_os":
            if decision.action == "none":
                raise RuntimeError("Router selected local_os without an executable action.")
            step = {"action": decision.action, "value": decision.value, "amount": decision.amount}
            set_last_action(_action_description(decision.action, decision.value))
            set_agent_status("acting")
            execution_mode = load_config().execution_mode
            if execution_mode == "dry_run":
                res = {"status": "dry_run", "would_execute": step}
            else:
                res = await asyncio.to_thread(execute_action, step)
            print(f"[Router] Step 1 action={decision.action} result={res!r}", flush=True)
            result = {"tier": "local_os", "mode": execution_mode, "steps": [step], "results": [res]}
            print(f"[Router] Execution result={result!r}", flush=True)
            return result

        if decision.route == "web_browser":
            execution_mode = load_config().execution_mode
            if execution_mode == "dry_run":
                set_last_action("Dry run: browser task planned; no pages opened or actions performed.")
                response = {
                    "tier": "web_browser",
                    "mode": execution_mode,
                    "result": {
                        "status": "dry_run",
                        "goal": req.text,
                        "start_url": decision.start_url or req.start_url,
                    },
                }
                print(f"[Router] Execution result={response!r}", flush=True)
                return response
            set_last_action("Working on your browser task...")
            result = await asyncio.to_thread(
                run_browser_task,
                req.text,
                decision.start_url or req.start_url,
            )
            response = {"tier": "web_browser", "result": result}
            print(f"[Router] Execution result={response!r}", flush=True)
            return response

        elements = await asyncio.to_thread(extract_active_window_ui)
        if elements:
            steps = await asyncio.to_thread(plan_accessible_actions, req.text, elements)
            if not steps:
                raise RuntimeError("Desktop accessibility planner returned no executable actions.")
            execution_mode = load_config().execution_mode
            if execution_mode == "dry_run":
                set_last_action(f"Dry run: planned {len(steps)} desktop actions; no input sent.")
                response = {
                    "tier": "desktop_accessibility",
                    "mode": execution_mode,
                    "steps": steps,
                    "results": [{"status": "dry_run"}],
                }
                print(f"[Router] Execution result={response!r}", flush=True)
                return response
            results = []
            set_last_action("Acting on desktop controls...")
            set_agent_status("acting")
            for index, step in enumerate(steps, start=1):
                set_last_action(_action_description(step.get("action", "")))
                result = await asyncio.to_thread(execute_accessible_action, step, elements)
                results.append(result)
                print(
                    f"[Router] Step {index}/{len(steps)} action={step.get('action')} result={result!r}",
                    flush=True,
                )
                if STOP_EVENT.is_set():
                    break
            response = {"tier": "desktop_accessibility", "steps": steps, "results": results}
            print(f"[Router] Execution result={response!r}", flush=True)
            return response

        screen = await asyncio.to_thread(capture_screen_base64)
        steps = await asyncio.to_thread(plan_actions, req.text, screen["image_base64"])
        if not steps:
            raise RuntimeError("Desktop planner returned no executable actions.")
        execution_mode = load_config().execution_mode
        if execution_mode == "dry_run":
            set_last_action(f"Dry run: planned {len(steps)} desktop actions; no input sent.")
            response = {
                "tier": "desktop_vision",
                "mode": execution_mode,
                "steps": steps,
                "results": [{"status": "dry_run"}],
            }
            print(f"[Router] Execution result={response!r}", flush=True)
            return response
        results = []
        set_last_action("Acting on desktop...")
        set_agent_status("acting")
        for index, step in enumerate(steps, start=1):
            if "x" in step and "y" in step:
                step["x"] = int(step["x"] * screen["scale_x"])
                step["y"] = int(step["y"] * screen["scale_y"])
            set_last_action(_action_description(step.get("action", "")))
            result = await asyncio.to_thread(execute_action, step)
            results.append(result)
            print(
                f"[Router] Step {index}/{len(steps)} action={step.get('action')} result={result!r}",
                flush=True,
            )
            if STOP_EVENT.is_set():
                break
        response = {"tier": "desktop_vision", "steps": steps, "results": results}
        print(f"[Router] Execution result={response!r}", flush=True)
        return response
    except Exception as exc:
        print(f"[Router] Error: {type(exc).__name__}: {exc}", flush=True)
        set_agent_status("error")
        set_last_action("Command failed")
        raise
    finally:
        total_ms = (time.perf_counter() - command_started) * 1000
        execution_ms = (
            (time.perf_counter() - execution_started) * 1000
            if execution_started is not None
            else None
        )
        router_time = f"{route_ms:.1f}" if route_ms is not None else "unavailable"
        execution_time = f"{execution_ms:.1f}" if execution_ms is not None else "unavailable"
        print(
            f"[Timing] command total_ms={total_ms:.1f} router_ms={router_time} "
            f"execution_ms={execution_time}",
            flush=True,
        )
        if get_agent_status()["state"] != "error":
            set_agent_status("listening" if load_config().always_listen else "idle")


if __name__ == "__main__":
    cfg = load_config()
    get_or_create_session_token()
    print(f"[Vekto v2] Secure Core Hub running on http://{cfg.server_host}:{cfg.server_port}")
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)
