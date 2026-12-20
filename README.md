# Vekto v2 — Dynamic, Zero-Hardcode Cross-Platform Voice & Computer-Use Agent

**Vekto** (*VEK-toh*) is a local-first, open-source voice and computer-use agent for **Windows, macOS, and Linux**. v2 removes static app lists, regex-only routing, and fixed model/port defaults in favor of dynamic OS discovery, structured LLM intent routing, and config-driven execution.

## Architecture Upgrades in v2
- **Dynamic OS App Discovery (`core/app_discovery.py`):** Indexes Windows Start Menu shortcuts plus `Get-StartApps` Store/UWP IDs, macOS app folders plus Spotlight `mdfind`, and Linux XDG `.desktop` files—no hardcoded app allowlist. Reuses running apps when possible.
- **Two-Stage Intent Router (`core/router.py`):** Resolves direct URLs, common web destinations, search requests, cached installed-app names, scrolling, and safe browser-tab shortcuts locally before using Gemini or NVIDIA NIM for broader English, Hindi, and Hinglish intent. Commands log router and execution timings for local latency comparisons.
- **Cached App Discovery (`core/app_discovery.py`):** Builds an in-memory installed-app index at startup and refreshes it periodically. Fuzzy matching is local; model-based alias resolution is only attempted when local lookup fails.
- **Text-First Computer Use:** Native Windows/macOS controls are read from the active-window accessibility tree first; screenshots are retained as a fallback for inaccessible interfaces. Browser tasks include a Playwright accessibility snapshot and indexed interactive controls.
- **Always-On Voice:** The default-enabled wake-word daemon starts in a background thread with the Core Hub, logs captures/transcripts, filters quiet audio using the configured VAD threshold, and sends any command spoken after the wake phrase directly to the router. Whisper transcription starts during the end-of-speech pause; if speech resumes, Vekto discards that partial result and transcribes the complete utterance. Wake-word enforcement is configurable, and the authenticated `GET /status` endpoint exposes live transcript, action, and state updates to the pill.
- **Batched Browser Agent:** Browser actions are planned in small batches, navigation waits are event-driven, sensitive actions pause for the user, and the managed browser remains open after pauses, step limits, and recoverable errors for inspection or continuation. Train and flight requests start at a populated search page.
- **Live Pill Status:** The Electron pill polls the authenticated status endpoint and reflects listening, thinking, acting, error, and offline states, with a temporary subtitle for recognized speech and the current action.
- **Config-Driven Runtime (`core/config.py`):** Server host/port, rate limit, LLM models, Whisper model size, VAD thresholds, browser start URL, and max-step budgets are all configurable via `~/.vekto/config.json`, environment variables, or the Electron Settings UI.
- **Security-First:** Loopback binding, constant-time `X-Vekto-Token` auth (`hmac.compare_digest`), per-IP rate limiting, strict `http`/`https` URL validation, `shell=False` execution, hardened Electron (`contextIsolation`, `sandbox`, CSP), and a global `Esc` kill switch.

Wake-word listening, wake-word enforcement, and the persistent browser profile are enabled by default. `tiny` and `base` Whisper models are recommended for CPU-only systems; `small` remains configurable. Configure `always_listen`, `require_wake_word`, and `browser_persistent_context` in `~/.vekto/config.json` or from Settings to change these defaults. The browser profile is stored under `~/.vekto/browser_profile`.

## Quick Start
```bash
# 1. Core Hub
python -m venv .venv
# Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate
pip install -r core/requirements.txt
playwright install chromium
python -m core.server

# 2. Floating Pill UI (new terminal)
cd desktop_app
npm install
npm start
```
