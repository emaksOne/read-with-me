---
title: "Phone mode: an address the iPhone can always find, and no second copy of the app"
labels: [ready-for-agent]
status: done
---

## Parent

027-spec-read-on-iphone.md (fixes 029)

## Problem

1. The QR code doesn't open on the iPhone. Its link uses the Mac's own `.local` name, which doesn't resolve, not even on the Mac: macOS isn't announcing it, although its name service (mDNSResponder) is running. Only the IP link works, and that one breaks when the address changes.
2. `--phone` starts while the normal app is already running on the same port: macOS allows `0.0.0.0` beside `127.0.0.1`. Two servers then share one data directory, and the Mac's browser reaches the old one.

## Evidence (2027-01-01)

- `dns-sd -G v4 admins-macbook-pro.local` and a raw multicast query get no answer. The firewall is off and the Mac isn't managed. An Apple ID plays no part in this.
- `dns-sd -P rwmtest _http._tcp local 8399 rwm-test.local <ip>` made `rwm-test.local` resolve at once, also for the raw multicast query.

## What to build

- In phone mode the app announces its own name, `read-with-me.local`, and the QR code uses it. The IP link stays as the fallback.
- The name follows a change of the Mac's IP address while the app runs, and disappears when the app ends, also after a crash.
- If the name can't be announced (for example, another Mac on the network has it), the start message says so and the QR code carries a link that works.
- If the app is already running on the port, starting it again, in either mode, stops with a message saying what to do.

## Acceptance criteria

- [x] `read-with-me.local` resolves through multicast while phone mode runs, and no longer after it ends, including `kill -9`
- [x] The name follows a new IP address without a restart
- [x] A name that can't be announced leads to a QR code with a working link
- [x] The normal start announces nothing
- [x] A second start on the same port is refused with a clear message, in every combination of modes
- [x] Scanning the QR code on the iPhone opens the app (reader, 2027-01-01)

## Blocked by

None

## To check on the iPhone

The Mac and the iPhone must be on the same Wi-Fi, with any VPN off.

1. Stop the running app with Ctrl+C in its terminal, then run `uv run read-with-me --phone`. The link under the QR code should start with `http://read-with-me.local:8000/`.
2. Scan the code with the Camera app and open the link. The app should open at `read-with-me.local:8000`, with no `/pair` or `key` in the address. A phone paired earlier needs this one scan, because each address pairs separately.
3. Press Ctrl+C on the Mac and reload on the phone: the page should no longer load. Start phone mode again and reload: the app should open without scanning.
4. If step 2 fails, open the printed link with the IP address. If that one works, run `dns-sd -G v4 read-with-me.local` on the Mac and note here whether it prints the Mac's address.
