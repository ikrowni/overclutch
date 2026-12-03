# Overclutch

A macro studio for Windows. Bind controller buttons, keys or mouse buttons to timed sequences of keyboard and
mouse input, tuned to the millisecond, for any game or app. Starter macros for Rocket League are included.

## Download

Grab **Overclutch-Setup.exe** from the [latest release](https://github.com/ikrowni/overclutch/releases/latest) and run
it, or **Overclutch.exe** to use it without installing. No administrator rights and no Python needed. Once it's running, it updates itself: new versions show up in the sidebar with an
**Update now** button.

Windows may warn the first time ("Windows protected your PC") because the .exe isn't code-signed. Click
**More info → Run anyway**. Some antivirus tools flag programs that send keypresses; add an exception if yours does.

## Features

- **Controller, keyboard and mouse hotkeys.** Xbox, PlayStation, Switch and generic USB pads, combos of up to three
  buttons.
- **Layers.** Switch every button to a second set of macros with one button or two held together: while held, on/off,
  or for the next macro only.
- **Triggers.** Press, tap, hold, double tap, release, or both press and release.
- **Playback modes.** Once, repeat while held, repeat on/off, hold until pressed again, press/hold/release, 2-stage.
- **Timing tools.** Snap to the tick grid, change speed, shift one key, remove chatter, merge overlaps.
- **Games and apps.** Match by program, window title or window class, each with its own tick grid and key bindings.
- **Stick to keys** for games that only read the keyboard, **shaky-press filtering**, a one-handed controller preset,
  and any macro explained in plain words.
- **Precise timing editor.** Piano-roll view on a 120 Hz game-tick grid, warnings for presses too short for the game
  to see, repeat-while-held, 2-stage macros, stick-direction pickers and optional humanized timing.
- **Timing lab.** Logs when every input was due and when it was really sent, with p50/p95/p99, a histogram, a
  benchmark, a Windows delivery check and CSV export.
- **Stop key** (F9 by default). Stops every running macro at once, even mid-wait, and lets go of held keys.
- **Administrator-window warning.** Windows silently drops input sent to apps with higher rights; Overclutch says so.
- **Timing check.** Plays a macro without pressing anything and shows how closely each input lands on time.
- **Undo/redo** in the editor (Ctrl+Z / Ctrl+Y).
- **Practice.** Play a macro's inputs yourself and get a score (controller or keyboard), the timing of every press and one tip. Sends nothing.
- **Flows.** Build a macro from blocks: play other macros, wait for a button, if / otherwise, repeat, count.
- **Preview GIFs.** Add a GIF to a macro to show what it does. It travels with the macro when you share it.
- **Organized by game.** Pick a game in the sidebar and everything shows only that game. Macros can be put in groups.
- **App steps.** Open or switch to an app, open a link, move a window.
- **Game rules.** Each game shows a short note on its rules, with the source. "One action per press" keeps a macro to one thing per
  press. Input sent by Overclutch is marked by Windows as synthetic and can be seen by games and anti-cheat.
- **Local control.** A WebSocket on 127.0.0.1 (off by default, token needed) for a Stream Deck or scripts.
- **Extras, all off until you switch them on:**
  - Lua scripts that can press keys and read buttons, but can't touch files, the internet or other programs
  - Screen color checks in flows, for desktop apps only
  - Flick stick: turn the camera with the right stick
  - Game events from Rocket League and Counter-Strike 2's official feeds, to pause music or play a sound
  - Describe a macro and get a draft from an AI on your own PC ([Ollama](https://ollama.com))
- **Export to AutoHotkey v2.**
- **Macro packs.** Install ready-made macros from the [`packs`](packs) folder of this repo, right from the app.
- **Recorder.** Record keys and mouse with timings from anywhere, even in-game.
- **Per-game profiles.** Macros switch on only while their game is the active window, with per-game key bindings.
- **Tray app.** Keeps running when closed, optional start with Windows, master on/off key (F8) with a controller
  rumble to confirm. Only one copy ever runs, so macros can't fire twice.
- **Backups, import/export.** Automatic backups and shareable `.ocmacro` files.

Everything runs locally. The only network requests go to this repository: the update check and, when you open
**Packs**, the pack list.

## Sharing macro packs

A pack is an exported `.ocmacro` file in [`packs/`](packs) plus an entry in `packs/index.json`
(`id`, `name`, `description`, `file`, `version`, `risk`). Run `python tools/packs.py index` to fill in the checksum;
GitHub checks every change with `tools/packs.py check`. Packs are plain data: steps that open programs or links are
refused. Anything merged into `main` shows up in every copy's **Packs** window right away;
installed macros start switched off.

## Local control

Switch it on in Settings and copy the token. Connect to `ws://127.0.0.1:17817` and send one JSON message at a time:

```json
{"token": "your token"}
{"cmd": "run", "macro": "Macro name or id"}
```

Other commands: `stop` (with `macro`), `stop_all`, `list`, `state`, `layer` (with `layer` and `on`), `pause` (with `on`).
A macro still needs to be switched on and its game or app in front.

## Your data

Macros, settings and backups live in `%LOCALAPPDATA%\Overclutch`. Updating or replacing the .exe never touches them.
If something goes wrong, `crash.log` in that folder has the details.

## Building from source

Requires Python 3.11+ on Windows. `lupa` is only needed for Lua scripts.

```powershell
python app.py                      # run from source
python -m pip install pyinstaller lupa
.\build.ps1                        # builds dist\Overclutch.exe + its .sha256
.\build.ps1 -Release -Notes "..."  # also publishes GitHub release v<APP_VERSION>
```

Bump `APP_VERSION` in `app.py` before releasing; the updater offers any release whose tag is newer than the running
version. Each release must include `Overclutch.exe` and `Overclutch.exe.sha256` — updates without a matching checksum
are refused. License notices for bundled packages are in `THIRD_PARTY.txt`.
