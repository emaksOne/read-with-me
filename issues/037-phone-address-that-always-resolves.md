---
title: "Phone mode: an address the iPhone can always find, and no second copy of the app"
labels: [ready-for-agent]
status: open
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

- [ ] `read-with-me.local` resolves through multicast while phone mode runs, and no longer after it ends, including `kill -9`
- [ ] The name follows a new IP address without a restart
- [ ] A name that can't be announced leads to a QR code with a working link
- [ ] The normal start announces nothing
- [ ] A second start on the same port is refused with a clear message, in every combination of modes
- [ ] Scanning the QR code on the iPhone opens the app

## Blocked by

None
