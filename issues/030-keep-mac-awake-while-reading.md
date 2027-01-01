---
title: "Phone mode: keep the Mac awake while I read"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md

## Problem

My Mac goes to sleep after one idle minute, and the phone then loses the app. I don't want to change its sleep settings or leave it awake all night.

## What to build

In phone mode the app prevents idle sleep. The display may still turn off and lock. It lets the Mac sleep again when either comes first:

- **30 minutes of inactivity**
- **2 hours after phone mode started**, a hard limit

**Active** means the app is open and visible on an unlocked phone, or a reply is in progress. Falling asleep locks the phone, which starts the 30 minutes. If I come back while the Mac is still awake and within the 2 hours, it is kept awake again.

On the phone:

- 10 minutes before the hard limit, a small dismissible notice says when the Mac may go to sleep. No extend button.
- When the Mac can't be reached, a clear message such as "Your Mac is asleep or phone mode is off" replaces raw network errors. It goes away by itself once the Mac is back.

After release the app keeps running; macOS sleeps by its own settings. Getting another 2 hours needs a restart of phone mode.

## Implementation notes

- Use `caffeinate -i`, tied to the app's process with `-w`, so a crash also releases it. Never change `pmset` settings.
- The phone sends a heartbeat while `document.visibilityState` is `visible`. Requests from the Mac's own browser don't count.
- Measure the limits in wall-clock time: a monotonic clock may pause while the Mac sleeps.
- Put the timing logic in a small module with an injected clock and an injected way to hold and release, passed in where the app is created, like the FakeProvider. Test it through the HTTP API.
- Closing the lid still puts the Mac to sleep. The start message says: lid open, charger connected.

## Acceptance criteria

- [ ] In phone mode the Mac stays awake past its normal idle time, with the screen off or locked
- [ ] It is released after 30 inactive minutes, and always at 2 hours, even during a reply or while reading
- [ ] Returning within the limits holds it awake again
- [ ] Quitting, Ctrl+C or a crash releases it; no permanent setting is changed
- [ ] The notice appears 10 minutes before the limit
- [ ] With the Mac asleep, the phone shows the clear message and recovers without a manual reload
- [ ] The normal start never keeps the Mac awake
- [ ] Timing rules are tested through the HTTP API with a fake clock
- [ ] Checked for real: a full session on the iPhone, ending with `pmset -g assertions` showing no hold by the app

## Blocked by

029
