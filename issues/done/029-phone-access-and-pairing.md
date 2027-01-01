---
title: "Phone mode: open the app to a paired iPhone"
labels: [ready-for-agent]
status: done
---

## Parent

027-spec-read-on-iphone.md

## Problem

The app refuses any address except loopback, because it has no login: anyone who reached it could read and delete books and spend the Claude quota.

## What to build

- `uv run read-with-me --phone` starts **phone mode**: the app listens on the local network and prints a QR code in the terminal. Without the flag nothing changes, including the refusal of non-loopback `READ_WITH_ME_HOST`.
- **Pairing**: the QR code opens a link with a secret. The server exchanges it for a cookie and redirects to a clean URL, so the secret doesn't stay in the address bar.
- **Every request from another device needs the cookie**: API, book files and frontend. Without it, only a short "Scan the QR code on your Mac" page is served.
- **The Mac's own browser** works without pairing, also in phone mode.
- **Pairing lasts** until `uv run read-with-me --reset-phone`, which makes a new secret and disconnects every paired device.
- **Address** (changed by 037): the QR link uses `read-with-me.local`, a name the app announces itself, so a saved bookmark survives IP changes. macOS doesn't always announce the Mac's own `.local` name. A link with the plain IP address is printed too, in case the name doesn't resolve.

## Implementation notes

- Create the secret with `secrets`, store it in the data directory readable only by the user, and compare it in constant time. Don't write it to logs, including uvicorn's access log.
- Cookie: `HttpOnly`, `SameSite=Strict`, long-lived and renewed on use. `Secure` is impossible over HTTP.
- Decide "the Mac itself" by the connection's peer address, never by a header such as `X-Forwarded-For`; make sure uvicorn's proxy headers are off.
- Check the `Host` header against the known names and addresses, so another website can't reach the app through DNS rebinding.
- The cookie belongs to one address: `read-with-me.local` and the IP address pair separately. A Home Screen icon may also not share Safari's cookie. Test on the device; if so, document pairing from the Home Screen or let the pairing page accept a typed code.
- Cover the gate in one place (middleware), so new routes are protected by default.

## Acceptance criteria

- [x] Without `--phone`, the app is reachable only from the Mac
- [x] In phone mode, an unpaired device gets no book, chat or frontend data from any route, and cannot change anything
- [ ] Scanning the QR code once opens the app; it still opens the next evening after both were restarted
- [x] `--reset-phone` makes the old pairing stop working
- [x] The Mac's browser works unpaired in both modes
- [x] Requests with an unknown `Host` are refused
- [x] The secret does not appear in the address bar after pairing, or in the logs
- [x] The gate, pairing, reset and startup rules are tested through the HTTP API
- [x] README describes phone mode and that its traffic is not encrypted

## Blocked by

None
## To check on the iPhone

The Mac and the iPhone must be on the same Wi-Fi, with any VPN off.

1. On the Mac, run `uv run read-with-me --phone`. If macOS asks about incoming connections, allow them.
2. Before pairing, open `http://read-with-me.local:8000/` in Safari on the iPhone. Only "Scan the QR code on your Mac" should show. If the page doesn't open at all, the name doesn't resolve: try `http://<IP address>:8000/` and note it here.
3. Scan the QR code with the Camera app and open the link. The app should open, and the address bar should show no `/pair` and no `key`. Reload: it should still open.
4. Open the printed IP address link on the phone. It should pair separately and open the app.
5. **Home Screen icon**: in Safari, at `read-with-me.local`, tap Share > Add to Home Screen, then open the app from the icon.
   - The app opens: the icon shares or copies Safari's cookie. Close it, restart the Mac app and open the icon again to make sure it lasts.
   - "Scan the QR code on your Mac" shows: the icon has its own cookies. **This is what happened on 2027-01-01.** Type the 6-digit code from the Mac's terminal; the steps are in 038.
6. Quit the app with Ctrl+C and restart the iPhone. The next evening, start phone mode again and open the bookmark without scanning. The app should open.
7. With the app still running, run `uv run read-with-me --reset-phone` in a second terminal and reload on the phone. "Scan the QR code on your Mac" should show. Restart phone mode and scan the new code to pair again.
