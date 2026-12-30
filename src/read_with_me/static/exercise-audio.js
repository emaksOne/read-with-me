// Exercise audio of the bundled book: the headphone badges of a processed page become play
// buttons, and the one in use has a small player over the page.
//
// There is one audio element and one player. Neither belongs to a page, so starting an
// exercise stops the one before, and playing goes on while pdf.js draws pages anew.

import { iconButton } from "./find.js";

const SPEEDS = [0.75, 1];
const PLAY_ICON = "M5.5 3.5v9l7-4.5z";
const PAUSE_ICON = "M5 3.5h2v9H5zM9 3.5h2v9H9z";

function formatTime(seconds) {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

const nameOf = (tracks) =>
  tracks.length === 1 ? `track ${tracks[0]}` : `tracks ${tracks.join(" and ")}`;

/** Makes a button a play or a pause button. subject is what it plays: "track 7". */
function showPlayPause(button, playing, subject) {
  const label = `${playing ? "Pause" : "Play"} ${subject}`;
  if (button.title === label) return; // called several times a second
  button.title = label;
  button.setAttribute("aria-label", label);
  button.innerHTML =
    `<svg viewBox="0 0 16 16" aria-hidden="true">` +
    `<path d="${playing ? PAUSE_ICON : PLAY_ICON}" fill="currentColor"/></svg>`;
}

/** A row of joined buttons, one per value. onPick(value) runs on a click.
 * Returns { element, select(value) }. */
function createChoice(label, choices, onPick) {
  const element = document.createElement("span");
  element.className = "segmented";
  element.setAttribute("role", "group");
  element.setAttribute("aria-label", label);
  const buttons = choices.map(({ value, text, name }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button";
    button.textContent = text;
    button.setAttribute("aria-label", name);
    button.addEventListener("click", () => onPick(value));
    return { value, button };
  });
  element.append(...buttons.map(({ button }) => button));
  return {
    element,
    select(selected) {
      for (const { value, button } of buttons) {
        button.setAttribute("aria-pressed", String(value === selected));
      }
    },
  };
}

/**
 * Returns { showOn({ bookId, description, pageView }), close() }: showOn() puts the play
 * buttons over the badges of a processed page, each time pdf.js has drawn it; close()
 * stops the audio and forgets the pages, when the book closes.
 */
export function createExerciseAudio() {
  const audio = new Audio();
  // The exercise whose player is open: { bookId, page, badge, tracks, index (of the track in
  // use), failed }, or null.
  let exercise = null;
  let speed = 1;
  // By page number: { description, pageView, layer, badges: [{ tracks, button, box }] }.
  const pages = new Map();

  // The player ------------------------------------------------------------------------

  const player = document.createElement("div");
  player.className = "audio-player";
  player.setAttribute("role", "group");
  player.setAttribute("aria-label", "Exercise audio");
  const row = document.createElement("div");
  row.className = "audio-row";
  const playButton = document.createElement("button");
  playButton.type = "button";
  playButton.className = "icon-button";
  playButton.addEventListener("click", togglePlaying);
  const trackSlot = document.createElement("span"); // which track plays
  trackSlot.className = "audio-tracks";
  let trackChoice = null; // in the slot if the exercise has several tracks
  const seek = document.createElement("input");
  seek.type = "range";
  seek.className = "audio-seek";
  seek.min = "0";
  seek.step = "any";
  seek.setAttribute("aria-label", "Position");
  const time = document.createElement("span");
  time.className = "audio-time";
  const speedChoice = createChoice(
    "Speed",
    SPEEDS.map((value) => ({ value, text: `${value}×`, name: `Speed ${value}` })),
    setSpeed,
  );
  const closeButton = iconButton("Close (Esc)", "M4 4l8 8M12 4l-8 8");
  closeButton.addEventListener("click", closePlayer);
  row.append(playButton, trackSlot, seek, time, speedChoice.element, closeButton);
  const errorNote = document.createElement("div");
  errorNote.className = "audio-error";
  errorNote.setAttribute("role", "alert");
  player.append(row, errorNote);

  seek.addEventListener("input", () => {
    audio.currentTime = Number(seek.value);
  });
  seek.addEventListener("keydown", (event) => {
    // The browser's own step of a slider without steps is a hundredth of the track.
    const step = { ArrowLeft: -5, ArrowDown: -5, ArrowRight: 5, ArrowUp: 5 }[event.key];
    if (!step || !Number.isFinite(audio.duration)) return;
    event.preventDefault();
    audio.currentTime = Math.min(Math.max(audio.currentTime + step, 0), audio.duration);
  });
  player.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.stopPropagation(); // Escape here closes only the player
    closePlayer();
  });

  /** Shows the state of the audio in the player and on the badges. */
  function render() {
    const playing = exercise !== null && !audio.paused;
    for (const [page, { badges }] of pages) {
      for (const badge of badges) {
        showPlayPause(badge.button, playing && badge === badgeInUse(page), nameOf(badge.tracks));
      }
    }
    speedChoice.select(speed);
    if (!exercise) return;
    const track = exercise.tracks[exercise.index];
    showPlayPause(playButton, playing, `track ${track}`);
    trackChoice?.select(exercise.index);
    const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
    seek.max = String(duration);
    seek.value = String(audio.currentTime);
    time.textContent = duration
      ? `${formatTime(audio.currentTime)} / ${formatTime(duration)}`
      : "–:–– / –:––";
    seek.setAttribute("aria-valuetext", time.textContent.replace("/", "of"));
    player.classList.toggle("failed", exercise.failed);
    errorNote.textContent = exercise.failed ? `Track ${track} could not be loaded.` : "";
  }

  // Playing -----------------------------------------------------------------------------

  function play() {
    audio.play().catch((error) => {
      // Paused or replaced before it started, or not loaded: the "error" event tells that.
      if (error.name !== "AbortError" && error.name !== "NotSupportedError") console.error(error);
    });
  }

  function loadTrack(index) {
    exercise.index = index;
    exercise.failed = false;
    audio.src = `/api/books/${exercise.bookId}/audio/${exercise.tracks[index]}`;
  }

  function playTrack(index) {
    loadTrack(index);
    play();
    render();
  }

  function togglePlaying() {
    if (exercise.failed) playTrack(exercise.index);
    else if (audio.paused) play();
    else audio.pause();
  }

  function setSpeed(value) {
    speed = value;
    audio.defaultPlaybackRate = value; // of the tracks loaded later
    audio.playbackRate = value;
    render();
  }

  for (const event of ["play", "pause", "timeupdate", "seeking", "durationchange", "emptied"]) {
    audio.addEventListener(event, render);
  }
  audio.addEventListener("ended", () => {
    if (!exercise) return;
    if (exercise.index + 1 < exercise.tracks.length) {
      playTrack(exercise.index + 1);
    } else if (exercise.index > 0) {
      loadTrack(0); // "play" starts the exercise again
      render();
    }
  });
  audio.addEventListener("error", () => {
    if (!exercise) return; // the audio was taken away by closePlayer()
    exercise.failed = true;
    audio.pause();
    render();
  });

  function openPlayer(bookId, page, badge) {
    exercise = { bookId, page, badge, tracks: badge.tracks, index: 0, failed: false };
    trackChoice = null;
    if (badge.tracks.length > 1) {
      trackChoice = createChoice(
        "Track",
        badge.tracks.map((track, index) => ({
          value: index, text: String(track), name: `Track ${track}`,
        })),
        playTrack,
      );
    }
    trackSlot.replaceChildren(trackChoice?.element ?? `Track ${badge.tracks[0]}`);
    placePlayer();
    playTrack(0);
    player.scrollIntoView({ block: "nearest", inline: "nearest" }); // on a large badge
  }

  function closePlayer() {
    if (!exercise) return;
    const badge = badgeInUse(exercise.page);
    const hadFocus = player.contains(document.activeElement);
    exercise = null;
    player.remove();
    audio.pause();
    audio.removeAttribute("src");
    audio.load(); // stops the download
    if (hadFocus) badge?.button.focus({ preventScroll: true });
    render();
  }

  // Pages -------------------------------------------------------------------------------

  /** The badge of the page that the player belongs to, if any. */
  function badgeInUse(page) {
    return exercise?.page === page ? exercise.badge : undefined;
  }

  function placePlayer() {
    const badge = badgeInUse(exercise.page);
    const [left, top, right] = badge.box;
    // Towards the middle of the page, so that it stays in view at the edges.
    const onTheLeft = left + right < 1;
    player.style.left = onTheLeft ? `${left * 100}%` : "auto";
    player.style.right = onTheLeft ? "auto" : `${(1 - right) * 100}%`;
    player.style.setProperty("--badge-top", `${top * 100}%`);
    badge.button.after(player);
  }

  function createBadge(bookId, page, { box, tracks }) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "audio-badge";
    const [left, top, right, bottom] = box;
    button.style.left = `${left * 100}%`;
    button.style.top = `${top * 100}%`;
    button.style.width = `${(right - left) * 100}%`;
    button.style.height = `${(bottom - top) * 100}%`;
    const badge = { tracks, button, box };
    button.addEventListener("click", () => {
      if (badge === badgeInUse(page)) togglePlaying();
      else openPlayer(bookId, page, badge);
    });
    return badge;
  }

  // pdf.js removes the layer when it starts to draw the page anew. Put back right away, it
  // never disappears; only the focus has to be restored.
  let focused = null; // the control of a layer that has the focus
  document.addEventListener("focusin", ({ target }) => {
    focused = target.closest?.(".audio-layer") ? target : null;
  });
  document.addEventListener("pointerdown", () => {
    focused = null; // a press on the page takes the focus away without a "focusin"
  });
  const observer = new MutationObserver(() => {
    for (const { pageView, layer } of pages.values()) {
      if (layer.parentNode === pageView.div) continue;
      pageView.div.append(layer);
      if (layer.contains(focused)) focused.focus({ preventScroll: true });
    }
  });

  function showOn({ bookId, description, pageView }) {
    const page = pageView.id;
    const shown = pages.get(page);
    if (shown?.description === description) return;
    // Shown for the first time, or processed again.
    const layer = document.createElement("div");
    layer.className = "audio-layer";
    // A click on the player is not a click on the highlight under it.
    layer.addEventListener("click", (event) => event.stopPropagation());
    const badges = description.badges.map((badge) => createBadge(bookId, page, badge));
    layer.append(...badges.map(({ button }) => button));
    pages.set(page, { description, pageView, layer, badges });
    shown?.layer.remove();
    pageView.div.append(layer);
    observer.observe(pageView.div, { childList: true });
    if (exercise?.page === page) {
      // Two exercises of a page can use the same track: the one at the same place goes first.
      const index = shown.badges.indexOf(exercise.badge);
      const same = ({ tracks }) => nameOf(tracks) === nameOf(exercise.tracks);
      const badge = [badges[index], ...badges].find((badge) => badge && same(badge));
      if (badge) {
        exercise.badge = badge;
        placePlayer();
      } else {
        closePlayer();
      }
    }
    render();
  }

  function close() {
    closePlayer();
    observer.disconnect();
    for (const { layer } of pages.values()) layer.remove();
    pages.clear();
  }

  return { showOn, close };
}
