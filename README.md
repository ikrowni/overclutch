# Overclutch

A macro studio for Windows. Bind controller buttons, keys or mouse buttons to timed sequences of keyboard and
mouse input, tuned to the millisecond — built for Rocket League mechanics, usable with any game or app.

## Download

Grab **Overclutch.exe** from the [latest release](https://github.com/ikrowni/overclutch/releases/latest) and run it.
No install and no Python needed. Once it's running, it updates itself: new versions show up in the sidebar with an
**Update now** button.

Windows may warn the first time ("Windows protected your PC") because the .exe isn't code-signed. Click
**More info → Run anyway**. Some antivirus tools flag programs that send keypresses; add an exception if yours does.

## Features

- **Controller, keyboard and mouse hotkeys.** Xbox, PlayStation, Switch and generic USB pads, combos of up to three
  buttons.
- **Modifier layer.** Hold a button you don't use (like Back) to switch every hotkey to an alternate macro.
- **Tap vs. hold.** One button, two macros: a quick tap runs one, holding runs the other.
- **Precise timing editor.** Piano-roll view on a 120 Hz game-tick grid, warnings for presses too short for the game
  to see, repeat-while-held, 2-stage macros, stick-direction pickers and optional humanized timing.
- **Timing lab.** Logs when every input was due and when it was really sent, with p50/p95/p99, a histogram, a
  benchmark, a Windows delivery check and CSV export.
- **Stop key** (F9 by default). Stops every running macro at once, even mid-wait, and lets go of held keys.
- **Administrator-window warning.** Windows silently drops input sent to apps with higher rights; Overclutch says so.
- **Timing check.** Plays a macro without pressing anything and shows how closely each input lands on time.
- **Undo/redo** in the editor (Ctrl+Z / Ctrl+Y).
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
(`name`, `description`, `file`). Anything merged into `main` shows up in every copy's **Packs** window right away;
installed macros start switched off.

## Your data

Macros, settings and backups live in `%LOCALAPPDATA%\Overclutch`. Updating or replacing the .exe never touches them.
If something goes wrong, `crash.log` in that folder has the details.

## Building from source

Requires Python 3.11+ on Windows (no third-party packages are needed to run it).

```powershell
python app.py                      # run from source
python -m pip install pyinstaller
.\build.ps1                        # builds dist\Overclutch.exe + its .sha256
.\build.ps1 -Release -Notes "..."  # also publishes GitHub release v<APP_VERSION>
```

Bump `APP_VERSION` in `app.py` before releasing; the updater offers any release whose tag is newer than the running
version. Each release must include `Overclutch.exe` and `Overclutch.exe.sha256` — updates without a matching checksum
are refused.
