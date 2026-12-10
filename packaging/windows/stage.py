#!/usr/bin/env python3
"""Stage the native Windows engine and its offline audio dependencies."""
import argparse
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--carla", type=Path, required=True, help="Carla folder from the official Windows x64 archive")
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    stage = args.destination
    stage.mkdir(parents=True, exist_ok=False)

    for folder in ("bin", "jack", "licenses"):
        shutil.copytree(args.audio / folder, stage / folder)
    shutil.copy2(args.engine, stage / "bin/fx-kit-engine.exe")
    (stage / "carla").mkdir()
    shutil.copy2(args.carla / "libcarla_standalone2.dll", stage / "carla")
    shutil.copy2(ROOT / "packaging/windows/jack-start.sh", stage / "jack")
    for name in ("apps.json", "VERSION"):
        shutil.copy2(ROOT / name, stage)
    for name in ("launch.ps1", "install-tonelib.ps1", "LEGGIMI.txt"):
        shutil.copy2(ROOT / "packaging/windows" / name, stage)
    runtime = stage / "runtime"
    runtime.mkdir()
    for name in ("web", "locales", "pocket"):
        shutil.copytree(ROOT / "runtime" / name, runtime / name)
    for name in ("fx-kit.png", "zoom_parameters.json"):
        shutil.copy2(ROOT / "runtime" / name, runtime)
    docs = stage / "docs"
    docs.mkdir()
    shutil.copy2(ROOT / "docs/manuale-fx-kit.pdf", docs)
    for name in ("sooperlooper-sync-bounds.patch", "sooperlooper-resume-fade.patch"):
        shutil.copy2(ROOT / "packaging" / name, stage / "licenses")
    shutil.copy2(ROOT / "packaging/windows/liblo-loopback.patch", stage / "licenses")
    source = ROOT / "apps/tlzoom-kit"
    app = stage / "apps/tlzoom-kit"
    shutil.copytree(source / "data/drums", app / "data/drums")
    config = json.loads((source / "config/kit.json").read_text())
    profiles = config["effect_control"]
    profiles["devices"] = {
        "direct": {"label": "Ingresso diretto", "backend": "direct"},
        "gfx": profiles["devices"]["gfx"],
        **{
            name: {**profiles["devices"][name], "native_editor": None}
            for name in ("pocket", "zoom")
        },
    }
    profiles["default_device"] = "direct"
    config["desktop_editors"] = True
    config["looper_post_fx"] = False
    (app / "config").mkdir()
    (app / "config/kit.json").write_text(json.dumps(config, indent=2) + "\n")
    print(stage)


if __name__ == "__main__":
    main()
