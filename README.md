# Read With Me

A local, single-user PDF reader with an AI chat about the book you're reading. See `issues/000-spec.md`.

## Run

```sh
uv run read-with-me
```

uv creates the project's virtual environment with its own managed Python 3.12 (the system Python is never used), then the app starts on http://127.0.0.1:8000 and opens your browser.

## Configuration

Set any of these environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `READ_WITH_ME_DATA_DIR` | `./data` | Where books, chats and the SQLite database live (git-ignored) |
| `READ_WITH_ME_HOST` | `127.0.0.1` | Bind address. Only IPv4 loopback (127.x.x.x) is accepted |
| `READ_WITH_ME_PORT` | `8000` | Port |
| `READ_WITH_ME_DEFAULT_MODEL` | `sonnet` | Model for new chats: `sonnet`, `opus` or `haiku` |
| `READ_WITH_ME_WEB_SEARCH` | `true` | Let the assistant search the web |
| `READ_WITH_ME_ALLOW_API_KEY` | `false` | Allow starting while `ANTHROPIC_API_KEY` is set |

If `ANTHROPIC_API_KEY` is set, the app refuses to start unless `READ_WITH_ME_ALLOW_API_KEY=true`. Claude prefers an API key over your subscription login, so you'd be billed for API tokens without noticing.

## Develop

```sh
uv run pytest          # tests (Claude is replaced by a fake)
uv run mypy            # type check
uv run pytest --live   # also the live smoke test: calls the real Claude, uses subscription quota
```
