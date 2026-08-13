# Contributing to PiGate

Thanks for your interest! PiGate is a small project with a deliberately simple stack — Python + aiohttp on the backend, React + Vite on the frontend. Contributions of any size are welcome.

## Getting started

1. Fork the repo and clone it.
2. Install dependencies:
   - Backend: `pip install -r server/requirements.txt`
   - Frontend: `cd frontend && npm install`
3. Run the server: `cd server && PYTHONIOENCODING=utf-8 python web.py`
4. Build the frontend: `cd frontend && npm run build`
5. Open `http://localhost:8787` (or the LAN URL printed on startup).

## What to work on

- Check [ROADMAP.md](ROADMAP.md) for planned features, or [open an issue](https://github.com/) describing what you'd like to build first — a one-liner is enough.
- Simple fixes (typos, docs, small bugs) are always welcome without prior discussion.

## Development workflow

- Keep the backend protocol-compatible: the WebSocket message shapes are documented at the top of `server/web.py`. If you change them, update the docs and the frontend `types.ts` together.
- Run the test suite before opening a PR: `cd server && PYTHONIOENCODING=utf-8 python test_pigate.py`.
- TypeScript: run `npm run lint` (`tsc --noEmit`) before committing.
- Follow the existing code style (the repo mixes Chinese and English comments — new code may use either, but keep it consistent within a file).

## PR checklist

- [ ] Changes are tested (backend test suite and/or frontend `tsc`)
- [ ] Protocol changes are documented in `server/web.py` header + `frontend/src/types.ts`
- [ ] Commit messages are concise and describe the *why* (e.g. `fix: abort then immediate send race`)

## Reporting bugs

Please include:

- PiGate version / commit
- Pi version (`pi --version`)
- OS + browser (especially if it's phone-related)
- Server startup log excerpt
- Steps to reproduce

## Code of conduct

Be kind. Assume good intent. This is a hobby-scale project — reviewers are volunteering their time.
