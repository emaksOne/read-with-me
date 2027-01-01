---
title: "Phone mode: open the app to a paired iPhone"
labels: [ready-for-agent]
status: open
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
- **Address**: the QR link uses the Mac's `.local` name, so a saved bookmark survives IP changes. A link with the plain IP address is printed too, in case the name doesn't resolve.

## Implementation notes

- Create the secret with `secrets`, store it in the data directory readable only by the user, and compare it in constant time. Don't write it to logs, including uvicorn's access log.
- Cookie: `HttpOnly`, `SameSite=Strict`, long-lived and renewed on use. `Secure` is impossible over HTTP.
- Decide "the Mac itself" by the connection's peer address, never by a header such as `X-Forwarded-For`; make sure uvicorn's proxy headers are off.
- Check the `Host` header against the known names and addresses, so another website can't reach the app through DNS rebinding.
- The cookie belongs to one address: the `.local` name and the IP address pair separately. A Home Screen icon may also not share Safari's cookie. Test on the device; if so, document pairing from the Home Screen or let the pairing page accept a typed code.
- Cover the gate in one place (middleware), so new routes are protected by default.

## Acceptance criteria

- [ ] Without `--phone`, the app is reachable only from the Mac
- [ ] In phone mode, an unpaired device gets no book, chat or frontend data from any route, and cannot change anything
- [ ] Scanning the QR code once opens the app; it still opens the next evening after both were restarted
- [ ] `--reset-phone` makes the old pairing stop working
- [ ] The Mac's browser works unpaired in both modes
- [ ] Requests with an unknown `Host` are refused
- [ ] The secret does not appear in the address bar after pairing, or in the logs
- [ ] The gate, pairing, reset and startup rules are tested through the HTTP API
- [ ] README describes phone mode and that its traffic is not encrypted

## Blocked by

None
