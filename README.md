# Read With Me

A local, single-user PDF reader with an AI chat about the book you're reading. See `issues/000-spec.md`.

## Run

```sh
uv run read-with-me
```

uv creates the project's virtual environment with its own managed Python 3.12 (the system Python is never used), then the app starts on http://127.0.0.1:8000 and opens your browser.

Only one copy can run on a port. To restart the app, or to switch phone mode on or off, first stop the running copy with Ctrl+C in its terminal.

## Read on your iPhone

```sh
uv run read-with-me --phone
```

This starts **phone mode**: the app also listens on your home network and prints a QR code. Scan it with the iPhone's camera while both devices are on the same Wi-Fi. That pairs the phone, and the app opens in Safari.

- You scan only once. The phone stays paired across restarts, and each use renews the pairing. Bookmark the page to return to it.
- To open the app like any other, tap Share > **Add to Home Screen** in Safari. The icon is a separate browser to iOS, so pair it once too: open it and type the 6-digit code printed below the QR code. The code is new each time phone mode starts, but the icon stays paired.
- After 5 wrong codes, counted over all devices, typing a code is switched off until you restart phone mode. Paired devices and the QR code keep working. If you didn't type those codes, someone else on the Wi-Fi did.
- The QR code opens `read-with-me.local`, a name the app announces on your network while phone mode runs. It keeps working when the Mac's IP address changes. If the phone can't open it, use the printed link with the IP address. The phone pairs with each address separately.
- If the name can't be used, for example because another Mac on the network has it, the start message says so and the QR code has the IP address instead. Scan again if that address changes.
- Devices that aren't paired see only a page that explains how to pair. The Mac's own browser never needs pairing.
- If macOS asks whether to accept incoming network connections, allow it.
- To disconnect every phone, for example after losing one, run `uv run read-with-me --reset-phone`. It takes effect at once, even while the app is running. Then start phone mode again to get new codes.

### Selected text

Select text in a book and the actions appear at the bottom of the screen:

- **Add to current chat**, **Add to new chat** or **Add to specific chat** attaches the passage, with its page number, and opens that chat. The last one lists the book's other chats. A book without chats offers only a new one.
- **Translate** asks for the language first and marks the one you used last. It opens in the center of the screen; tap outside it to close it. The selected text stays above the translation, where you can switch to another language.

For text in a chat message, the actions are **Add to chat**, **Quick question** and **Translate**.

### Text mode

On the phone, a book with a text layer opens as text that wraps to the screen, in one continuous scroll. A line with a page number marks where each PDF page starts.

- **Pictures.** Diagrams, tables, formulas and anything the app isn't sure about are pictures of the original page. Code, tables and wide formulas scroll sideways. Tap a picture to see it full screen: pinch or double-tap to zoom, drag to move, ✕ to close. **Add to chat** attaches the whole picture, with its page number, to the open chat, like a screenshot on the Mac.
- **Highlights** made on the Mac show on the same words and pictures. On the phone you can't add or change them. Changes made on the Mac appear when you scroll or come back to the app.
- **Text size.** Tap **Aa**. The phone remembers the size.
- **Original** shows the PDF page you're on, and **Text** goes back. The phone remembers the choice for each book. Use it when something looks wrong: text mode leaves out colours, underlines and links, and may misread an unusual layout.

The Mac converts the pages by rules, without Claude. It starts with the page you open and keeps the result in `data/text-mode` until you delete the book. Scanned books always show original pages.

### While you read, the Mac stays awake

Leave the Mac's **lid open and its charger connected**. Closing the lid puts it to sleep. The screen can turn off or lock.

Phone mode prevents idle sleep until whichever comes first:

- **30 minutes without activity.** Activity means the app is visible on an unlocked phone, or Claude is replying. The Mac's own browser doesn't count. If you come back while the Mac is still awake, it is kept awake again.
- **2 hours after phone mode started**, whatever you're doing. The phone shows a notice 10 minutes before. For another 2 hours, restart phone mode.

After that the app keeps running and the Mac sleeps by its own settings, which the app never changes. Quitting the app, or a crash, ends it too. To check, run `pmset -g assertions`: the app's hold is listed as `caffeinate`.

When the phone can't reach the Mac, it says "Your Mac is asleep or phone mode is off". The message goes away and the page repairs itself once the Mac is back.

**The traffic is not encrypted.** The app uses plain HTTP, so someone on the same Wi-Fi with the right tools could read the pages and chats you load, and copy the pairing. Use phone mode only on a network you trust, never on public Wi-Fi. Treat the QR code, the printed links and the 6-digit code like a password.

Without `--phone`, the app can be reached only from the Mac.

### What happened overnight

Phone mode keeps a log in `data/logs/phone-mode.log` (in `READ_WITH_ME_DATA_DIR`, if you set it). It says when and why the Mac was kept awake or let go, when the phone was active, when a reply ran, and when the Mac was probably asleep. Each line has the local time. The file is kept across restarts, and older lines move to `phone-mode.log.1` to `.3`. It holds no book titles, chat text, addresses or pairing codes.

"Probably asleep" is a guess: the app only notices that time has passed. To compare it with the Mac's own record, which has the same local times, run:

```sh
pmset -g log | grep -E " (Sleep|Wake|DarkWake) +"
```

A `phone mode started` line with no `phone mode stopped` line before it means that the previous run crashed or was killed.

## Configuration

Set any of these environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `READ_WITH_ME_DATA_DIR` | `./data` | Where books, chats and the SQLite database live (git-ignored) |
| `READ_WITH_ME_HOST` | `127.0.0.1` | Bind address. Only IPv4 loopback (127.x.x.x) is accepted; to use a phone, start with `--phone` |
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
