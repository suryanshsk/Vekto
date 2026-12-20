# Security Policy & Architecture

1. **Loopback-Only Binding:** Binds strictly to `127.0.0.1` (configurable port in `~/.vekto/config.json`).
2. **Session Token Authentication:** Every protected route requires `X-Vekto-Token`, verified with `hmac.compare_digest`.
3. **Dynamic App Resolution (No Arbitrary Shell):** `core/app_discovery.py` resolves installed OS apps to verified executable paths/bundles and launches them with `shell=False`.
4. **URL & Key Validation:** Only `http://` and `https://` URLs are accepted. Keyboard actions validate against a strict key set.
5. **Electron Hardening:** `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, strict CSP, and navigation blocking.
6. **Secret Protection:** API keys live only in `~/.vekto/config.json` (`0600` on POSIX) and are masked in API responses.
7. **Human-in-the-Loop Checkpoints:** Browser automation pauses before login, OTP, or payment. Pressing `Esc` triggers an immediate kill switch.
