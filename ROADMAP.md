# Roadmap

> Features that are planned or already shipped. Pick something from the list and send a PR!

## Shipped

- ✅ Generic RPC passthrough channel (`rpc_command`)
- ✅ Slash command parsing + autocomplete (Tab / arrows / Escape)
- ✅ Session switch + message history loading
- ✅ Abort then fork (drop aborted content from context)
- ✅ Terminal session discovery — scan `~/.pi/agent/sessions/`, group by project, preview summaries
- ✅ Terminal session load — click to load history into the PiGate index
- ✅ Session delete — "remove from list" vs "delete file on disk"
- ✅ Bottom status bar — session | model | think level | context % | tokens
- ✅ Theme persistence (dark/light, localStorage)
- ✅ Per-message timestamp (HH:MM)
- ✅ Per-message copy button
- ✅ Code syntax highlighting (highlight.js, on-demand loading)
- ✅ Markdown table rendering
- ✅ Voice input — AudioWorklet PCM → optional local ASR
- ✅ Desktop shortcut + startup scripts (Windows)

## P1 — Next up

- **History pagination** — big sessions have thousands of messages; load in pages of ~50, with search/filter

## P2

- **Slash-command help UI** — a command palette (VSCode Ctrl+Shift+P style) browsing extensions / skills / templates, loaded from `get_commands`
- **Quick-action pills** — one-tap "Continue / Explain / Fix bug / Summarize" buttons above the input

## P3

- **Edit last message + resend** — ↑ recalls the last user message; "regenerate" button on AI messages (fork to previous user message)
- **Model switcher UI** — sidebar list of available models instead of typing `/model ark/ark-code-latest`

## P4

- **Completion notification** — browser Notification API when a reply finishes
- **PWA install prompt** — `manifest.json` + `sw.js` already exist; add `beforeinstallprompt` banner and splash screen
- **Pull-to-reconnect** — refresh WebSocket without reloading the page
- **Haptic feedback** — `navigator.vibrate(10)` on send (optional on reply)

## P5

- **Session search / filter** — filter terminal sessions by name and preview text
- **Pin / favorite sessions** — pin to top of PiGate Sessions (localStorage)
- **Export session** — export as Markdown/HTML (Pi RPC already has `export_html`)
- **One-tap compact warning** — warn + `/compact` when context usage > 80%

## P6

- **Auto-start on boot** — one-click registration in Windows Task Scheduler / nssm service
- **Startup polish** — progress window, failure dialog, system-tray management
