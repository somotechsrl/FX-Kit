#!/usr/bin/env python3
"""Stage the native Windows engine and its offline audio dependencies."""
import argparse
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]


def fix_carla_control(library):
    patched = library.with_name("library.patched.zip")
    with ZipFile(library) as original, ZipFile(patched, "w", ZIP_DEFLATED) as output:
        module = "carla_host_control.pyc"
        output.writestr("_" + module, original.read(module))
        for member in original.infolist():
            if member.filename != module:
                output.writestr(member, original.read(member))
        output.write(Path(__file__).with_name("carla_host_control.py"), "carla_host_control.py")
    patched.replace(library)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--launcher", type=Path, required=True)
    parser.add_argument("--carla", type=Path, required=True,
                        help="Carla folder alongside Carla-Control in the official Windows x64 archive")
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    stage = args.destination
    liblo = args.audio / "bin/cyglo-7.dll"
    if not liblo.is_file() or b"127.0.0.1\x00" not in liblo.read_bytes():
        parser.error("Serve cyglo-7.dll compilata da build-audio.sh con il binding OSC locale")
    stage.mkdir(parents=True, exist_ok=False)

    for folder in ("bin", "jack", "licenses"):
        shutil.copytree(args.audio / folder, stage / folder)
    shutil.copy2(args.engine, stage / "bin/fx-kit-engine.exe")
    shutil.copy2(args.launcher, stage / "fx-kit-launcher.exe")
    carla = stage / "carla"
    carla.mkdir()
    shutil.copy2(args.carla / "libcarla_standalone2.dll", carla)
    for binary in args.carla.glob("carla-*"):
        if binary.is_file():
            shutil.copy2(binary, carla)
    shutil.copytree(args.carla / "resources", carla / "resources")
    shutil.copytree(args.carla.with_name("Carla-Control"), carla / "control")
    fix_carla_control(carla / "control/lib/library.zip")
    shutil.copy2(args.carla.parent / "README.txt", stage / "licenses/Carla-README.txt")
    shutil.copy2(ROOT / "packaging/windows/jack-start.sh", stage / "jack")
    for name in ("apps.json", "VERSION"):
        shutil.copy2(ROOT / name, stage)
    for name in ("launch.ps1", "install-tonelib.ps1", "LEGGIMI.txt", "PLUG-IN.html"):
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
        "carla": profiles["devices"]["carla"],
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
