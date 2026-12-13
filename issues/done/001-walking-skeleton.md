---
title: "Walking skeleton: one-command start, safe by default"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

A single command (via uv, inside the project's own virtual environment) starts the app: one FastAPI process bound to `127.0.0.1:8000` that serves the static frontend and the API, and opens the browser. The page shows an empty three-pane shell (library sidebar, viewer, chat panel) built with plain HTML/CSS/JS — no build step, no framework.

Config covers: data directory (git-ignored `data/`), host/port, default model, web search toggle (default on), `allow_api_key` (default off). If `ANTHROPIC_API_KEY` is set and `allow_api_key` is off, the app refuses to start with a clear message explaining why and how to fix it.

Also establishes the test harness the rest of the tickets build on: pytest + FastAPI test client, real temporary data directory, real SQLite file.

## Acceptance criteria

- [ ] One uv command starts the app; system Python is never used
- [ ] Server listens only on 127.0.0.1:8000 and opens the browser on startup
- [ ] Static three-pane shell is served at `/`
- [ ] Config exposes data dir, host/port, default model, web search (on), `allow_api_key` (off)
- [ ] With `ANTHROPIC_API_KEY` set and `allow_api_key` off, startup exits with an explanatory message (tested)
- [ ] With `allow_api_key` on, startup proceeds despite the key (tested)
- [ ] `data/` is git-ignored
- [ ] Test harness with temp data dir and real SQLite is in place

## Blocked by

None (can start immediately)
