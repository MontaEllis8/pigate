# Security Policy

## Reporting a vulnerability

PiGate is a personal-scale project. If you find a security issue, please **do not open a public issue** — report it privately:

- Open a GitHub [security advisory](https://github.com/) (preferred), or
- Email the maintainer (see GitHub profile).

We'll respond as soon as possible. Please include:

- Affected version(s)
- Steps to reproduce
- Impact assessment (what an attacker could do)

## Threat model

PiGate is designed to be run **on your own machine / trusted network**, controlling **your own** Pi agent. Please understand what that means:

- PiGate talks to a real `pi --mode rpc` process with **full system access**. Anyone who can reach the server can drive your agent — read files, run commands, spend your tokens.
- By default the server binds `0.0.0.0:8787` with **no authentication**. Do **not** expose it to the public internet directly.

## Recommended hardening

| Scenario | Recommendation |
| --- | --- |
| LAN only (home Wi-Fi) | Fine as-is; consider binding to your LAN IP only. |
| Remote access over the internet | Put it behind a reverse proxy (Caddy/nginx) with mTLS or a token, or use a private overlay network (Tailscale/ZeroTier) instead of port-forwarding. |
| Mic / `getUserMedia` | Requires a secure context (HTTPS). Use mkcert for LAN or your overlay's HTTPS cert. |
| Secrets | Never commit `*.pem`, `*-key.pem`, or `.env`. They are gitignored. |

## Supported versions

Only the latest commit on `main` is actively maintained. There are no formal releases yet.
