"""Files every self-contained package (Windows, macOS) takes from the project."""
import json
from pathlib import Path
import shutil

from notices import install as install_notices

ROOT = Path(__file__).resolve().parents[1]


def headless_carla(profile, plugins):
    """Carla without its editor: the rack comes from a .carxp project."""
    profile.pop("native_editor", None)
    profile["empty_text"] = f"Carla · Carica un progetto .carxp con {plugins} installati"


def resources(stage, devices, platform):
    """Interface, drum library, manuals, licences and configuration.

    `devices` are the PRE processors of the platform; the pedalboards driven
    over MIDI have no external editor to start.
    """
    licenses = stage / "licenses"
    licenses.mkdir(exist_ok=True)
    for name in ("apps.json", "VERSION"):
        shutil.copy2(ROOT / name, stage)
    runtime = stage / "runtime"
    runtime.mkdir()
    for name in ("web", "locales", "pocket"):
        shutil.copytree(ROOT / "runtime" / name, runtime / name)
    for name in ("fx-kit.png", "zoom_parameters.json"):
        shutil.copy2(ROOT / "runtime" / name, runtime)
    docs = stage / "docs"
    docs.mkdir()
    for manual in ("manuale-fx-kit.pdf", "fx-kit-manual-en.pdf"):
        shutil.copy2(ROOT / "docs" / manual, docs)
    for name in ("sooperlooper-sync-bounds.patch", "sooperlooper-resume-fade.patch"):
        shutil.copy2(ROOT / "packaging" / name, licenses)
    shutil.copy2(ROOT / "packaging/windows/liblo-loopback.patch", licenses)
    # Licenza di FX-Kit: GPL-3.0-or-later.
    shutil.copy2(ROOT / "LICENSE", licenses / "FX-Kit-LICENSE.txt")
    install_notices(licenses, platform)
    source = ROOT / "apps/tlzoom-kit"
    app = stage / "apps/tlzoom-kit"
    shutil.copytree(source / "data/drums", app / "data/drums")
    config = json.loads((source / "config/kit.json").read_text())
    profiles = config["effect_control"]
    known = profiles["devices"]
    profiles["devices"] = {
        name: {**known[name], "native_editor": None} if name in ("pocket", "zoom") else known[name]
        for name in devices
    }
    if platform == "macos":
        headless_carla(profiles["devices"]["carla"], "plug-in")
    profiles["default_device"] = "direct"
    config["desktop_editors"] = True
    (app / "config").mkdir()
    (app / "config/kit.json").write_text(json.dumps(config, indent=2) + "\n")
