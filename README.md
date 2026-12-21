<p align="center">
  <img src="assets/vekto-logo.svg" alt="Vekto" width="300">
</p>

<p align="center">
  <a href="https://github.com/suryanshsk/Vekto/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/suryanshsk/Vekto/release.yml?branch=main&label=build" alt="Build status"></a>
  <a href="https://github.com/suryanshsk/Vekto/releases"><img src="https://img.shields.io/github/v/release/suryanshsk/Vekto?display_name=tag&label=latest%20release" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6b5cff" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/Windows-supported-0876d1" alt="Windows">
  <img src="https://img.shields.io/badge/macOS%20%2F%20Linux-preview-59627a" alt="macOS and Linux preview">
</p>

<h1 align="center">A voice-first desktop and browser assistant</h1>

<p align="center">Speak naturally. Let Vekto take the next step. Stay in control.</p>

<p align="center">
  <img src="assets/vekto-product-hero.svg" alt="Vekto routes a voice request through local controls and safely interacts with desktop and browser apps." width="900">
</p>

<p align="center">
  <a href="https://github.com/suryanshsk/Vekto/releases"><strong>Downloads and release notes</strong></a>
  ·
  <a href="#quick-start"><strong>Run from source</strong></a>
  ·
  <a href="SECURITY.md"><strong>Security</strong></a>
</p>

> **Early access:** Vekto is under active development. The cross-platform installer pipeline is being prepared; no downloadable release has been published yet. Do not treat the feature roadmap as shipped functionality.

## What works today

- **Hands-free voice:** A local Faster-Whisper listener with configurable wake phrase, language, VAD, and wake-word enforcement. An utterance can include the wake phrase and its command in one go.
- **Fast local controls:** Direct app and URL launches, common web destinations, search, scroll, and a small set of safe browser-tab shortcuts avoid a planner request.
- **Browser tasks:** Playwright uses page accessibility information and bounded action batches. The browser profile can persist across sessions. Login, OTP, payment, and booking-confirmation steps pause for you.
- **Desktop interaction:** Windows UI Automation and macOS accessibility controls are preferred; screenshot planning is a fallback when a useful accessibility tree is unavailable.
- **Model choice:** Gemini, NVIDIA NIM, OpenAI, Anthropic, OpenRouter, Ollama, LM Studio, and configurable OpenAI-compatible endpoints. Local endpoints are supported without a hosted API key; remote custom endpoints must use HTTPS.
- **Action control:** Settings offers Drive (the existing action behavior) and Dry run. Dry run may plan with the configured model, but it does not execute desktop input, open applications, or navigate browser pages.
- **Local status and settings:** The floating Electron pill shows current listening/execution status and transcript subtitles. Settings cover model/provider credentials, wake behavior, Whisper, and browser profile.
- **CLI and MCP:** `vekto status`, `vekto command`, `vekto stop`, `vekto doctor`, and a stdio MCP server expose the same local Core Hub to scripts and compatible agent clients.
- **Local service security:** The Core Hub binds to loopback by default, protects private endpoints with a session token, and the Electron renderer uses context isolation, sandboxing, and a restrictive CSP.

The desktop shell starts a bundled Core Hub in packaged builds. Chromium downloads on the first browser task and is cached in the user's Playwright browser directory; this keeps the installer smaller and lets direct desktop commands work before the browser download. Development mode can start the Core Hub from the repository virtual environment. Windows packaging has been smoke-tested here; macOS and Linux still need their platform CI and real-machine validation before their installers should be considered production-ready.

## Roadmap toward the full agent

Vekto is not yet feature-complete with larger desktop agents. Work remaining includes:

- Incremental streaming execution, a separate fast decision layer, and model-specific quality/safety benchmarks. Providers stream model response chunks internally; current planners still validate a complete response before acting.
- Partial-transcript planning, multilingual speech workflows, spoken responses, and real-time duplex conversations.
- Explicit Dry Run / Background / Drive / Guide modes, clearer consent and permission onboarding, and reliable pause/resume behavior.
- A documented command-line interface, an MCP server, offline demos, diagnostics, and repeatable latency benchmarks.
- Signed/notarized installers, release smoke tests on real Windows/macOS/Linux desktops, and published feature-specific evidence.

These are real engineering milestones, not features implied by the design artwork or download page.

## Download

<p align="center">
  <a href="https://github.com/suryanshsk/Vekto/releases/latest/download/Vekto-Windows-Setup.exe">Windows installer</a>
  ·
  <a href="https://github.com/suryanshsk/Vekto/releases/latest/download/Vekto-macOS.dmg">macOS disk image</a>
  ·
  <a href="https://github.com/suryanshsk/Vekto/releases/latest/download/Vekto-Linux.AppImage">Linux AppImage</a>
</p>

**No release is published yet**, so these download links become active after the first successful tagged build. Follow the [Vekto Releases page](https://github.com/suryanshsk/Vekto/releases) for installers and release notes. A `v*` tag triggers Windows, macOS, and Linux build jobs; the workflow publishes their artifacts to that release. Builds are currently unsigned, so operating systems may show a first-run warning.

## Quick start

### Windows

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
cd desktop_app
npm ci
npm start
```

### macOS or Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
cd desktop_app
npm ci
npm start
```

The Electron shell starts the Core Hub from `.venv` when it is available. You can also start the service explicitly in another terminal with `python -m core.server`. Install Chromium for local development with `python -m playwright install chromium`.

The first voice model load may download the selected Faster-Whisper model. Add a key for the selected hosted provider in Settings, or choose a running Ollama/LM Studio service. Direct local shortcuts do not need a model key.

## CLI and MCP

Install Vekto into the active Python environment (`python -m pip install -e .`) and start the Core Hub or desktop app. Then:

```bash
vekto doctor
vekto status
vekto command "open YouTube"
vekto stop
```

The MCP server uses standard input/output and forwards tool calls to the authenticated loopback Core Hub; it does not open a separate network listener:

```bash
vekto mcp
```

Example MCP client entry:

```json
{
  "mcpServers": {
    "vekto": {
      "command": "vekto",
      "args": ["mcp"]
    }
  }
}
```

MCP tools are `vekto_status`, `vekto_run_command`, and `vekto_stop`. The run-command tool can control desktop/browser actions through the same Core Hub, so only configure it in clients you trust.

## Build installers

Create and activate a Python environment, then install runtime and packaging dependencies:

```bash
python -m pip install -r core/requirements.txt -r scripts/requirements-build.txt
cd desktop_app
npm ci
npm run dist:win     # Windows
npm run dist:mac     # macOS
npm run dist:linux   # Linux
```

The build preparation step bundles the Python service, downloads Chromium for the current platform, and generates platform icons. Building a macOS installer requires macOS and Xcode command-line tools; it cannot be cross-built from Windows.

## Configuration and data

- Configuration and API keys: `~/.vekto/config.json`
- Session token: `~/.vekto/session.token`
- Persistent Playwright browser profile: `~/.vekto/browser_profile`
- Whisper model files: Faster-Whisper's local model cache

The wake listener is enabled by default. Configure `always_listen`, `require_wake_word`, `wake_word`, `whisper_model`, `whisper_language`, and `browser_persistent_context` in Settings or `~/.vekto/config.json`. Voice is transcribed locally; text prompts and any screenshots needed for desktop vision are sent to the configured model provider.

## Development checks

```bash
python -m compileall -q core desktop tests
python -m unittest discover -s tests -v
node --check desktop_app/main.js
node --check desktop_app/preload.js
node --check desktop_app/pill.js
```

## License

Vekto is MIT licensed. See [LICENSE](LICENSE).
