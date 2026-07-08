#!/usr/bin/env python3
"""
mediacontrol.py — macOS system-wide media-key remote control

A menu-bar service (rumps) that runs a PIN-protected Flask web UI. Any device on
the same Wi-Fi can open the UI and emulate the system media keys:
volume up/down, mute, play/pause, next and previous.

Media keys are posted as native NSSystemDefined events (NX_KEYTYPE_*), exactly
as if the physical keys on the keyboard were pressed — so they drive whatever app
currently owns media (Music, Spotify, browsers, …) and show the native HUD.

Requires:  pip install -r requirements.txt
Platform:  macOS. Needs Accessibility permission to post key events
           (System Settings → Privacy & Security → Accessibility).
Usage:     python3 mediacontrol.py   →   a menu-bar icon appears
"""

import json
import os
import re
import secrets
import socket
import subprocess
import threading
from functools import wraps

import rumps
from AppKit import NSEvent
from Quartz import CGEventPost, kCGHIDEventTap
from flask import (
    Flask, jsonify, redirect, render_template, request, session, url_for,
)
from werkzeug.serving import make_server

try:
    from ApplicationServices import (
        AXIsProcessTrusted, AXIsProcessTrustedWithOptions,
        kAXTrustedCheckOptionPrompt,
    )
except Exception:  # pragma: no cover - framework layout varies by OS version
    AXIsProcessTrusted = None
    AXIsProcessTrustedWithOptions = None
    kAXTrustedCheckOptionPrompt = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# ── Media-key emulation ─────────────────────────────────────────────────────────
# NX_KEYTYPE_* codes for the AUX/system control buttons.
NX_KEYTYPE_SOUND_UP = 0
NX_KEYTYPE_SOUND_DOWN = 1
NX_KEYTYPE_MUTE = 7
NX_KEYTYPE_PLAY = 16
NX_KEYTYPE_NEXT = 17
NX_KEYTYPE_PREVIOUS = 18

NSSystemDefined = 14              # NSEventTypeSystemDefined
NX_SUBTYPE_AUX_CONTROL_BUTTONS = 8

ACTIONS = {
    "volume_up": NX_KEYTYPE_SOUND_UP,
    "volume_down": NX_KEYTYPE_SOUND_DOWN,
    "mute": NX_KEYTYPE_MUTE,
    "playpause": NX_KEYTYPE_PLAY,
    "next": NX_KEYTYPE_NEXT,
    "prev": NX_KEYTYPE_PREVIOUS,
}


def _post_aux_key(key: int, down: bool) -> None:
    """Post a single NSSystemDefined AUX-button event (key down or up)."""
    flags = 0xA00 if down else 0xB00
    data1 = (key << 16) | ((0xA if down else 0xB) << 8)
    ev = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
        NSSystemDefined,
        (0, 0),
        flags,
        0,
        0,
        None,
        NX_SUBTYPE_AUX_CONTROL_BUTTONS,
        data1,
        -1,
    )
    CGEventPost(kCGHIDEventTap, ev.CGEvent())


def press_media_key(action: str) -> bool:
    """Emulate a full press (down + up) of the media key for `action`."""
    key = ACTIONS.get(action)
    if key is None:
        return False
    _post_aux_key(key, True)
    _post_aux_key(key, False)
    return True


def get_system_volume() -> dict | None:
    """Read current system output volume (0-100) and mute state via AppleScript."""
    try:
        out = subprocess.check_output(
            ["osascript", "-e", "get volume settings"],
            text=True, stderr=subprocess.DEVNULL, timeout=3,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    vol = re.search(r"output volume:(\d+)", out)
    muted = re.search(r"output muted:(true|false)", out)
    return {
        "volume": int(vol.group(1)) if vol else None,
        "muted": bool(muted) and muted.group(1) == "true",
    }


def set_system_volume(v: int) -> bool:
    """Set absolute system output volume (0-100) via AppleScript."""
    v = max(0, min(100, int(v)))
    try:
        subprocess.check_call(
            ["osascript", "-e", f"set volume output volume {v}"],
            stderr=subprocess.DEVNULL, timeout=3,
        )
        return True
    except (subprocess.SubprocessError, OSError):
        return False


def accessibility_trusted(prompt: bool = False) -> bool:
    """Whether this process may post key events. Optionally show the system prompt."""
    if AXIsProcessTrusted is None:
        return True  # can't check on this OS build; assume ok
    if prompt and AXIsProcessTrustedWithOptions and kAXTrustedCheckOptionPrompt:
        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True}))
    return bool(AXIsProcessTrusted())


# ── Config ───────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    """Load config.json, creating it with a random PIN on first run."""
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH) as fh:
                cfg = json.load(fh)
        except (json.JSONDecodeError, OSError):
            cfg = {}
    else:
        cfg = {}

    changed = False
    if not cfg.get("pin"):
        cfg["pin"] = f"{secrets.randbelow(10000):04d}"
        changed = True
    if not cfg.get("port"):
        cfg["port"] = 5005
        changed = True
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    with open(CONFIG_PATH, "w") as fh:
        json.dump(cfg, fh, indent=2)


def get_lan_ip() -> str:
    """Best-effort LAN IP of this machine (no traffic actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ── Flask app ──────────────────────────────────────────────────────────────────

def create_app(config: dict) -> Flask:
    app = Flask(__name__)
    app.secret_key = secrets.token_hex(32)

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not session.get("authed"):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "unauthorized"}), 401
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapper

    @app.route("/")
    @login_required
    def index():
        return render_template("remote.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("authed"):
            return redirect(url_for("index"))
        if request.method == "POST":
            if request.is_json:
                pin = (request.get_json(silent=True) or {}).get("pin", "")
            else:
                pin = request.form.get("pin", "")
            if secrets.compare_digest(str(pin), str(config["pin"])):
                session["authed"] = True
                session.permanent = True
                if request.is_json:
                    return jsonify({"ok": True})
                return redirect(url_for("index"))
            if request.is_json:
                return jsonify({"ok": False, "error": "wrong pin"}), 401
            return render_template("login.html", error=True), 401
        return render_template("login.html", error=False)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return jsonify({"ok": True})

    @app.route("/api/cmd", methods=["POST"])
    @login_required
    def api_cmd():
        body = request.get_json(silent=True) or {}
        action = body.get("action")
        if action not in ACTIONS:
            return jsonify({"ok": False, "error": f"unknown action: {action}"}), 400
        if not accessibility_trusted():
            return jsonify({
                "ok": False,
                "error": "Accessibility permission not granted on the Mac.",
            }), 403
        ok = press_media_key(action)
        return jsonify({"ok": ok, "action": action}), (200 if ok else 500)

    @app.route("/api/volume", methods=["GET"])
    @login_required
    def api_volume_get():
        data = get_system_volume()
        if data is None:
            return jsonify({"ok": False, "error": "could not read volume"}), 500
        return jsonify({"ok": True, **data})

    @app.route("/api/volume", methods=["POST"])
    @login_required
    def api_volume_set():
        body = request.get_json(silent=True) or {}
        vol = body.get("volume")
        if vol is None:
            return jsonify({"ok": False, "error": "volume required"}), 400
        try:
            vol = int(vol)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "volume must be a number"}), 400
        vol = max(0, min(100, vol))
        ok = set_system_volume(vol)
        return jsonify({"ok": ok, "volume": vol}), (200 if ok else 500)

    return app


# ── Server thread (start/stop control) ───────────────────────────────────────────

class ServerThread(threading.Thread):
    def __init__(self, app: Flask, host: str, port: int):
        super().__init__(daemon=True)
        self._srv = make_server(host, port, app, threaded=True)

    def run(self):
        self._srv.serve_forever()

    def shutdown(self):
        self._srv.shutdown()


# ── Menu-bar app ─────────────────────────────────────────────────────────────────

class MediaControlApp(rumps.App):
    def __init__(self):
        super().__init__("MediaControl", title="🎛", quit_button=None)
        self.config = load_config()
        self.host = "0.0.0.0"
        self.port = int(self.config["port"])
        self.server: ServerThread | None = None

        self.status_item = rumps.MenuItem("Service: stopped")
        self.status_item.set_callback(None)
        self.url_item = rumps.MenuItem("")
        self.url_item.set_callback(None)
        self.pin_item = rumps.MenuItem(f"PIN: {self.config['pin']}")

        self.menu = [
            self.status_item,
            self.url_item,
            None,
            rumps.MenuItem("Start Service", callback=self.start_service),
            rumps.MenuItem("Stop Service", callback=self.stop_service),
            None,
            rumps.MenuItem("Open in Browser", callback=self.open_browser),
            self.pin_item,
            rumps.MenuItem("Regenerate PIN", callback=self.regenerate_pin),
            None,
            rumps.MenuItem("Grant Accessibility…", callback=self.grant_accessibility),
            None,
            rumps.MenuItem("Quit", callback=self.quit_app),
        ]
        self._refresh_menu(running=False)

        # Auto-start the service, and nudge for Accessibility if needed.
        self.start_service(None)
        if not accessibility_trusted():
            accessibility_trusted(prompt=True)

    # ── helpers ──
    @property
    def base_url(self) -> str:
        return f"http://{get_lan_ip()}:{self.port}"

    def _refresh_menu(self, running: bool) -> None:
        self.status_item.title = "Service: running" if running else "Service: stopped"
        self.url_item.title = f"  {self.base_url}" if running else "  (stopped)"
        self.menu["Start Service"].set_callback(None if running else self.start_service)
        self.menu["Stop Service"].set_callback(self.stop_service if running else None)
        self.title = "🎛" if running else "🎛"

    # ── menu actions ──
    def start_service(self, _):
        if self.server is not None:
            return
        app = create_app(self.config)
        try:
            self.server = ServerThread(app, self.host, self.port)
            self.server.start()
        except OSError as exc:
            self.server = None
            rumps.alert("MediaControl", f"Could not start service:\n{exc}")
            return
        self._refresh_menu(running=True)
        rumps.notification(
            "MediaControl", "Service running",
            f"{self.base_url}   PIN {self.config['pin']}",
        )

    def stop_service(self, _):
        if self.server is None:
            return
        self.server.shutdown()
        self.server = None
        self._refresh_menu(running=False)

    def open_browser(self, _):
        import webbrowser
        webbrowser.open(self.base_url if self.server else f"http://127.0.0.1:{self.port}")

    def regenerate_pin(self, _):
        self.config["pin"] = f"{secrets.randbelow(10000):04d}"
        save_config(self.config)
        self.pin_item.title = f"PIN: {self.config['pin']}"
        # Restart server so the new PIN and a fresh session key take effect.
        if self.server is not None:
            self.stop_service(None)
            self.start_service(None)
        rumps.notification("MediaControl", "PIN changed", f"New PIN: {self.config['pin']}")

    def grant_accessibility(self, _):
        if accessibility_trusted():
            rumps.alert("MediaControl", "Accessibility is already granted.")
            return
        accessibility_trusted(prompt=True)
        os.system(
            "open 'x-apple.systempreferences:com.apple.preference.security"
            "?Privacy_Accessibility'"
        )

    def quit_app(self, _):
        if self.server is not None:
            self.server.shutdown()
        rumps.quit_application()


if __name__ == "__main__":
    MediaControlApp().run()
