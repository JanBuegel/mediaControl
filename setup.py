"""
py2app build script — packages mediacontrol.py into MediaControl.app.

    pip install py2app
    python setup.py py2app

The resulting dist/MediaControl.app is a proper LSUIElement menu-bar app. Package
it so macOS attributes the Accessibility permission to a stable app identity (and
so you can add it as a Login Item). Add it under
System Settings → Privacy & Security → Accessibility.
"""

from setuptools import setup

APP = ["mediacontrol.py"]
DATA_FILES = [("templates", ["templates/login.html", "templates/remote.html"])]
OPTIONS = {
    "argv_emulation": False,
    "packages": ["flask", "rumps", "werkzeug", "jinja2"],
    "plist": {
        "CFBundleName": "MediaControl",
        "CFBundleIdentifier": "dev.mediacontrol.app",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "LSUIElement": True,  # menu-bar only, no Dock icon
        "LSMinimumSystemVersion": "12.0",
        "NSHumanReadableCopyright": "",
    },
    "iconfile": None,
}

setup(
    app=APP,
    name="MediaControl",
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
