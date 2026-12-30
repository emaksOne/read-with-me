---
title: "Upgrade claude-agent-sdk so chats use the latest Claude models"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md (user story 58, the per-chat model dropdown)

## What's wrong

Picking Sonnet or Opus in the chat's model dropdown runs the previous model version (5.5), not the current one (5.6).

The app passes only an alias (`sonnet`, `opus`, `haiku`) to the Agent SDK. The Claude CLI bundled with the SDK decides which version the alias means, and the locked SDK bundles an older CLI. A newer global `claude` does not help: the app does not set `cli_path`, so the bundled one is used.

Measured by sending a small prompt to each bundled CLI:

| Alias | SDK 0.2.193 (locked now, CLI 2.1.346) | SDK 0.2.205 (CLI 2.1.358) |
|---|---|---|
| `sonnet` | `claude-sonnet-5-5` | `claude-sonnet-5-6` |
| `opus` | `claude-opus-5-5` | `claude-opus-5-6` |
| `haiku` | `claude-haiku-5-5` | `claude-haiku-5-5` |

## What to build

Upgrade `claude-agent-sdk` to 0.2.205 or later:

- Raise the minimum in `pyproject.toml` to `>=0.2.205`, so an older SDK cannot be installed again.
- Update `uv.lock` for this package only (`uv lock --upgrade-package claude-agent-sdk`), then `uv sync`.
- Read the SDK changelog between 0.2.193 and the new version, and fix anything that affects `src/read_with_me/claude_provider.py`.

Out of scope: pinning exact model IDs, setting `cli_path`, showing the model version in the UI, upgrading other dependencies.

## Acceptance criteria

- [x] `pyproject.toml` requires `claude-agent-sdk>=0.2.205` and `uv.lock` matches
- [x] With the project's bundled CLI, `sonnet` runs as `claude-sonnet-5-6` and `opus` as `claude-opus-5-6` (or newer)
- [x] `haiku` still works
- [x] The full test suite passes
- [x] Asking, streaming, stopping, resuming an existing chat, and translating still work in the app

## Blocked by

None

## Manual test steps

1. Check which model an alias runs as (the model ID is under `modelUsage` in the output):

   ```sh
   "$(find .venv -path '*claude_agent_sdk/_bundled/claude')" -p "Reply with ok" --model sonnet --output-format json </dev/null
   ```

   Repeat with `opus` and `haiku`.
2. Start the app and open a chat created before the upgrade. Ask a follow-up and check that it remembers the conversation.
3. Ask for a long reply and stop it midway.
4. Select text in the book and translate it.
