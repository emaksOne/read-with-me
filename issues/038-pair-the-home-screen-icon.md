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

- [x] Typing the code pairs a device that has no cookie, and the pairing survives a restart
- [x] Wrong codes are refused, and guessing is stopped after a few attempts
- [x] An old code, or a code after `--reset-phone`, is refused
- [x] The code and the secret don't appear in the logs or the address bar
- [ ] The page is easy to use on the phone: number keyboard, no zoom on focus, clear error
- [x] An unpaired device still gets nothing else
- [ ] On the iPhone, the Home Screen icon is paired once and still opens the app the next evening

## Decisions

- **6 digits, 5 wrong attempts** over all devices together, per start of phone mode: a stranger who uses them all finds the code with a chance of 1 in 200,000. A right code doesn't give attempts back, and something that isn't 6 digits uses none.
- Anyone on the Wi-Fi can use up the attempts. Then only typing a code stops, until phone mode is restarted. Paired devices and the QR code keep working.
- No manifest and no icon file, so nothing opens without pairing. The Home Screen look comes from tags in the two pages, which tell a stranger only the app's name. iOS chooses the icon's picture itself.
- The status bar is above the page, in the color of the app's theme, instead of over it: iOS has no style that stays readable over both a light and a dark page.

## To check on the iPhone

The Mac and the iPhone must be on the same Wi-Fi, with any VPN off.

1. Delete the old Read With Me icon from the Home Screen. On the Mac, stop the app with Ctrl+C and run `uv run read-with-me --phone`.
2. In Safari, open the app at `read-with-me.local:8000` (scan the QR code if it isn't paired). Tap Share > Add to Home Screen, leave **Open as Web App** on, and add it.
3. Open the icon. "Scan the QR code on your Mac" should show with a field. Tap the field: a number keyboard should open and the page shouldn't zoom in.
4. Type a wrong code and tap **Pair**. "That isn't the code" and "4 tries left" should show, still inside the icon's window, without Safari's bars.
5. Type the code from the terminal and tap **Pair**. The app should open in the same window.
6. Look at the top and the bottom, upright and sideways, in light and dark (switch with the app's own button, also when it differs from the iPhone's setting): the time and battery should be readable, nothing should be under them, and nothing should be under the home bar.
7. Tap a web link in a chat reply. It should open over the app or in Safari, and the app should still be there when you come back.
8. Close the app in the app switcher and open the icon again. It should open without a code.
9. The next evening, start phone mode again and open the icon. It should open without a code. Tick the last two open criteria.

## Blocked by

None
