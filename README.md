# PiGate

> Drive your local [Pi](https://pi.dev) coding agent from your phone, in any browser.

PiGate is a self-hosted web gateway that turns your desktop [Pi Coding Agent](https://pi.dev) into a mobile remote-control app. It speaks directly to a single `pi --mode rpc` process over JSONL, and serves a phone-first React frontend over WebSocket — no terminal, no SSH, no cloud dependency.

Think "the `pi` TUI, but in your phone's browser."

---

## ✨ Features

- **Phone-first chat UI** — streaming replies, thinking stream, and live tool-call feed
- **Voice input** 🎤 — hold-to-talk recording (AudioWorklet PCM) → optional local ASR (`SenseVoiceSmall` at `:8000`)
- **Session manager** — switch, create, rename, delete sessions; browse terminal sessions grouped by project
- **Real token usage** — live context-window progress bar (tokens, %, message count)
- **Slash commands** — `/new`, `/switch`, `/model`, `/compact`, ... with Tab autocomplete
- **Abort & fork** — abort a running prompt, fork a clean context
- **Model switching** — pick any configured model
- **Windows-friendly** — one-click `start_pigate.bat` / `start_pigate.ps1` startup, optional mkcert HTTPS, Tailscale-ready
- **Optional PWA** — `manifest.json` + service worker included

## 🏗 Architecture

```
[phone browser] ← WebSocket/JSON → [web.py (aiohttp)] → [bridge.py] → stdin/stdout → [single pi --mode rpc]
```

- **One Pi RPC process** shared by all clients (not one process per session)
- **Generic `call(method, params)`** passthrough for all 55+ Pi RPC commands
- **Async non-blocking stdout** reader (`run_in_executor`), request/response correlated by `id`
- **Event callbacks** — streamed `text_chunk` / `thinking_chunk` / `tool_start` during prompts
- **Session index** — maps session names ↔ session file paths; Pi RPC remains the source of truth

## 📁 Layout

```
pigate/
├── server/                  # Python backend (aiohttp)
│   ├── bridge.py            # Pi RPC bridge — single process + generic passthrough
│   ├── sessions.py          # Session index — name ↔ file path mapping
│   ├── web.py               # WebSocket server + protocol translation
│   └── test_pigate*.py      # Integration test suites
├── frontend/                # React + Vite + Tailwind
│   └── src/
│       ├── components/      # Chat, Sidebar, Layout, ChatMessage
│       ├── hooks/useWebSocket.ts
│       ├── commands.ts      # Slash command definitions + autocomplete
│       └── types.ts
├── start_pigate.bat         # One-click startup (Windows)
├── start_pigate.ps1         # PowerShell startup (with -Silent/-NoBuild)
└── create_shortcut.bat      # Desktop shortcut helper
```

## 🚀 Quick Start

### Prerequisites

- [Pi Coding Agent](https://pi.dev) installed and working (`pi --version`)
- Python 3.11+
- Node.js 18+ (frontend build)

### 1. Install & start the server

```bash
cd server
pip install -r requirements.txt
PYTHONIOENCODING=utf-8 python web.py
```

On Windows you can double-click `start_pigate.bat` instead — it builds the frontend, starts the server and verifies it's up.

### 2. Build the frontend (once)

```bash
cd frontend
npm install
npm run build
```

### 3. Open it on your phone

The server prints URLs on startup, e.g. `http://<your-lan-ip>:8787`. Open that from your phone browser.

**For mic access over the internet** (voice input + `getUserMedia`), a secure context is required — generate an mkcert cert pair into `server/` (e.g. `myhost.pem` + `myhost-key.pem`) and PiGate auto-detects it, serving HTTPS + WSS. Over a Tailscale network you can reuse your Tailscale HTTPS cert.

### Configuration (environment variables)

| Variable | Purpose | Default |
| --- | --- | --- |
| `PIGATE_MODEL` | Preferred model at startup, format `provider/modelId` (e.g. `ark/ark-code-latest`). Only applied if that model is actually available. | keep current |
| `PIGATE_CERT` / `PIGATE_KEY` | Explicit HTTPS cert/key paths. If unset, auto-detect any `*.pem` / `*-key.pem` pair in `server/`. | auto-detect |

### 4. (Optional) Local speech recognition

PiGate sends recorded PCM to `http://localhost:8000/v1/audio/pcm` for transcription. Point this at any ASR server implementing that endpoint (e.g. [SenseVoiceSmall](https://github.com/FunAudioLLM/SenseVoice) via a small wrapper). Without it, everything else works — only the mic button is affected.

## 🧪 Tests

```bash
cd server
PYTHONIOENCODING=utf-8 python test_pigate.py
```

## 🛣 Roadmap

See [ROADMAP.md](ROADMAP.md). Highlights: faster history pagination, model-switch UI, quick-action pills, edit & resend, PWA install prompt, pull-to-reconnect, session search.

## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## 🔒 Security

PiGate exposes a remote control surface over your network. See [SECURITY.md](SECURITY.md) — in particular, do not expose it to the public internet without a token/reverse proxy, and keep your Pi session data private.

## 📄 License

[MIT](LICENSE)
