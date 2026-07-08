# Media Control

A macOS menu-bar service that drives the **system media controls** and exposes
them through a PIN-protected web remote. Open the URL on your phone (same Wi-Fi)
and control playback and volume of whatever app currently owns media — Music,
Spotify, Safari, YouTube, etc.

Controls: **play / pause**, **next**, **previous**, **mute**, and a **volume slider**.

- **Transport & mute** are posted as native `NSSystemDefined` (`NX_KEYTYPE_*`)
  events — identical to pressing the physical media keys, so they drive whatever
  app currently owns media, system-wide.
- **Volume** uses AppleScript to read and set the absolute system output level, so
  the slider reflects and controls the real volume.

## Requirements

- macOS 12+
- Python 3.11+ (`brew install python`)

## Setup

```bash
cd ~/Developer/python/mediaControl

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run

```bash
./start.sh            # or: .venv/bin/python mediacontrol.py
```

A 🎛 icon appears in the menu bar and the service starts automatically.

**On first run macOS will ask for Accessibility permission** — this is required to
post media-key events (play/pause, next, previous, mute). Grant it under
*System Settings → Privacy & Security → Accessibility* (the menu has a
**Grant Accessibility…** shortcut that opens this pane). Without it, those
commands return a "permission not granted" error. The volume slider works without
Accessibility (it uses AppleScript).

## Using the remote

1. The menu bar shows the URL, e.g. `http://10.0.0.42:5005`, and the current **PIN**.
2. Open that URL on any device on the same Wi-Fi (or **Open in Browser** from the menu).
3. Enter the PIN on the keypad, then use the remote.

Desktop keyboard shortcuts on the remote page: `Space` play/pause,
`←/→` prev/next, `↑/↓` volume, `M` mute.

### Menu bar

| Item | Function |
|---|---|
| Service: running/stopped | Current state + URL |
| Start / Stop Service | Toggle the web server |
| Open in Browser | Open the remote UI |
| PIN: **••••** | Current PIN |
| Regenerate PIN | New random PIN (restarts the server) |
| Grant Accessibility… | Open the Accessibility settings pane |
| Quit | Stop the service and exit |

## Configuration

`config.json` holds the PIN and port. It is **auto-created on first run** with a
random PIN (and is git-ignored, since it contains your PIN). See
`config.example.json` for the shape:

```json
{ "pin": "0000", "port": 5005 }
```

Edit it and restart, or use **Regenerate PIN** from the menu. The web UI binds to
`0.0.0.0` so it is reachable from other devices on your LAN — the PIN is the
security boundary, so keep it private and use only on trusted networks.

## Build a standalone .app (optional)

Packaging as an app bundle gives a stable identity for the Accessibility
permission and lets you add it as a Login Item:

```bash
.venv/bin/pip install py2app
.venv/bin/python setup.py py2app
open dist/MediaControl.app
```

Then add `dist/MediaControl.app` under *Privacy & Security → Accessibility* and,
to launch at login, under *General → Login Items*.

## Files

| File | Description |
|---|---|
| `mediacontrol.py` | Menu-bar app (rumps) + Flask server + media-key & volume control |
| `templates/login.html` | PIN keypad (unlock screen) |
| `templates/remote.html` | Remote control UI |
| `config.example.json` | Example config (copy to `config.json`, or let it auto-create) |
| `setup.py` | py2app bundle build |
| `start.sh` | Launcher |

## Architecture

```
Phone / browser  (remote UI, PIN-gated)
    ↕ HTTP  http://<lan-ip>:5005
Flask server                     (thread, start/stop from menu)
    ├─ transport / mute → NSEvent NSSystemDefined → CGEventPost(kCGHIDEventTap)
    │      NX_KEYTYPE_PLAY / NEXT / PREVIOUS / MUTE
    └─ volume           → osascript  (get / set volume output volume)
```

All in one Python process; the rumps menu-bar item owns the run loop and toggles
the Flask server thread.
