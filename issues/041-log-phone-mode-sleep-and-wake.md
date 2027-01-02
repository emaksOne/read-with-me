---
title: "Phone mode: a log that explains when the Mac was kept awake, slept and woke"
labels: [ready-for-agent]
status: open
---

## Parent

030-keep-mac-awake-while-reading.md

## Problem

After a night in phone mode I can't tell what happened. On 2 January 2027 the page opened in the morning, though I expected the Mac to be asleep, and it said "Your Mac may go to sleep after 0:46".

The macOS power log showed that the app stopped holding the Mac awake at 00:36 and that the Mac then slept, waking briefly about every 15 minutes. But the app left no record of why it let go, when the phone was last active, or when the phone came back. The terminal output has no times, and is gone once the terminal is closed.

## What to build

In phone mode, the app writes a log file, `data/logs/phone-mode.log`, with one line per event. Each line has the local date, the time to the second and the UTC offset.

| Event | What the line says |
|---|---|
| Phone mode starts | App process id, when the 2-hour limit ends, the inactivity limit |
| The hold on the Mac starts, or starts again | Why (start, phone active, reply in progress) and the `caffeinate` process id |
| The hold ends | Why (30 minutes without activity, the 2-hour limit, the app stopping), the time of the last activity and whether it was the phone or a reply |
| `caffeinate` can't start, or ended by itself | The error or exit code |
| The phone becomes active | How long it was away, whether the Mac is held, and the time left until the limit |
| The phone goes quiet | The time of its last heartbeat |
| A reply starts or ends | Only that it did |
| The Mac was probably asleep | From when to when, and for how long |
| Phone mode stops | That it was a normal stop |

Example, with made-up times:

```
2027-01-02 22:46:41 +0000 phone mode started pid=79300 limit=00:46:41 inactivity=30m
2027-01-02 22:46:41 +0000 hold started reason=start caffeinate=79321
2027-01-03 00:07:30 +0000 phone quiet last_heartbeat=00:06:43
2027-01-03 00:36:43 +0000 hold ended reason=inactivity last_activity=00:06:43 source=phone
2027-01-03 00:53:28 +0000 mac was probably asleep from=00:36:48 to=00:53:28 duration=16m40s
2027-01-03 08:05:10 +0000 phone active away=7h58m hold=no limit=passed
```

## Implementation notes

- The timing logic is `KeepAwake` in `keep_awake.py`. Log changes of state only: the heartbeat comes every 15 seconds and the clock check every 5, and neither may write a line each time.
- The phone is quiet after 45 seconds (three heartbeats) without one. Locking the phone sends nothing, so this is the only sign.
- Sleep is noticed when the 5-second check comes much later than planned in wall-clock time, say 30 seconds. It is a guess: a blocked event loop looks the same, so the line says "probably". Do not call `pmset` from the app.
- After a gap, a heartbeat may be handled before the late check. Log the sleep first in that case too, and only once.
- `Caffeinate.hold()` silently starts a new process if the old one has ended. Log that the old one ended.
- Nothing configures the app's own loggers today, so INFO lines would be dropped. Attach a file handler to one dedicated logger, next to `_log_config()` in `__main__.py`, and leave uvicorn's output as it is.
- Flush each line, so a crash loses nothing. A start without a stop before it means that the previous run crashed or was killed.
- Append across restarts, and limit the size with `RotatingFileHandler` (1 MB, 3 old files). `data/` is already ignored by git.
- If the file can't be written, warn once in the terminal and carry on.
- **Privacy**: never log the pairing secret or code, cookies, URLs, IP addresses, book titles, or the text of questions and replies.
- Add a short README section: where the file is, and how to compare it with `pmset -g log`.

## What must not change

- The 30-minute and 2-hour limits, and when the Mac is held or released
- The heartbeat's request and answer
- The normal start, without `--phone`, writes no log file

## Out of scope

- The notice that still shows a limit that has passed
- Showing the log in the app
- Logging failed attempts on the phone while the Mac can't be reached

## Acceptance criteria

- [x] Each event in the table writes one line with the details listed
- [x] The reason for the end of a hold is right for inactivity, the 2-hour limit and a normal stop
- [x] An hour of steady reading adds no line per heartbeat or per check
- [x] A late check writes one "probably asleep" line, before the phone's return
- [x] The log survives a restart and its size is limited
- [x] None of the private data listed above is in the log
- [x] A log file that can't be written doesn't stop the app
- [x] The events are tested with the fake clock and sleep blocker in `tests/test_keep_awake.py`
- [ ] Checked for real: the overnight test below

## Overnight test

1. Lid open, charger connected. Run `uv run read-with-me --phone` and leave the terminal open.
2. Read on the phone for a while. Lock it, and note the time.
3. In the morning, **before touching the Mac**, open the page on the phone. Note the time, whether the page loaded, and the message at the top.
4. Save the Mac's own record: `pmset -g log | grep -E " (Sleep|Wake|DarkWake) +" > ~/Desktop/mac-sleep.txt`
5. Compare it with `data/logs/phone-mode.log`. Together they should show why the hold ended, when the Mac slept, and which wake let the page load.

## Blocked by

Nothing
