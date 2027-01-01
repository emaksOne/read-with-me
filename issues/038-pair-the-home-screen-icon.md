---
title: "Phone mode: pair the Home Screen icon with a typed code"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md (follows 029)

## Problem

Checked on the iPhone on 2027-01-01: the QR code pairs Safari, but the app saved to the Home Screen shows "Scan the QR code on your Mac". A Home Screen web app has its own cookies, and a scan always opens Safari, so the icon can't be paired at all.

## What to build

- Phone mode prints a short code of digits beside the QR code. It is new at every start.
- The "Scan the QR code on your Mac" page also has a field for that code. The right code pairs this browser or icon, like the QR link, and opens the app.
- The pairing lasts like any other: across restarts, until `--reset-phone`.
- Opened from the Home Screen, the app fills the screen and looks right under the status bar and above the home bar.

## Implementation notes

- A short code can be guessed, so limit the wrong attempts over all devices together, and say on the page when the limit is reached and what to do. Devices already paired are not affected.
- The code stops working when phone mode ends or the pairing is reset. Keep it out of the logs and the address bar; compare it in constant time.
- The code is never the secret itself, or derived from it.
- The gate's other rules hold for the form as well: known host, no other website.

## Acceptance criteria

- [ ] Typing the code pairs a device that has no cookie, and the pairing survives a restart
- [ ] Wrong codes are refused, and guessing is stopped after a few attempts
- [ ] An old code, or a code after `--reset-phone`, is refused
- [ ] The code and the secret don't appear in the logs or the address bar
- [ ] The page is easy to use on the phone: number keyboard, no zoom on focus, clear error
- [ ] An unpaired device still gets nothing else
- [ ] On the iPhone, the Home Screen icon is paired once and still opens the app the next evening

## Blocked by

None
