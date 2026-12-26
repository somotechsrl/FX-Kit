#!/usr/bin/env python3
"""Stage the native Windows engine and its offline audio dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
from notices import install as install_notices  # noqa: E402
# Native libsndfile/libsamplerate for the loop audio import/export of the engine: the
# Cygwin copies used by SooperLooper cannot be loaded by the native engine.
NATIVE_AUDIO = (
    ("https://github.com/libsndfile/libsndfile/releases/download/1.2.2/libsndfile-1.2.2-win64.zip",
     "2173935c0c1ed13cf627951d34483f9d405ead2eb473190461c42ba220643a3f",
     "libsndfile-1.2.2-win64/bin/sndfile.dll"),
    ("https://github.com/libsndfile/libsamplerate/releases/download/0.2.2/libsamplerate-0.2.2-win64.zip",
     "35686fa4cae633a7418e40eb4cc520c4d9c53438cbdd75007b10859e468bc5da",
     "libsamplerate-0.2.2-win64/bin/samplerate.dll"),
)


def native_audio(stage):
    cache = ROOT / ".cache-build/windows-native-audio"
    cache.mkdir(parents=True, exist_ok=True)
    licenses = stage / "licenses/native-audio"
    licenses.mkdir(parents=True)
    for url, digest, member in NATIVE_AUDIO:
        archive = cache / url.rsplit("/", 1)[1]
        if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            data = urllib.request.urlopen(url, timeout=60).read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"SHA256 non valido: {url}")
            archive.write_bytes(data)
        with ZipFile(archive) as bundle:
            (stage / "bin" / Path(member).name).write_bytes(bundle.read(member))
            for name in bundle.namelist():
                if name.lower().endswith(("license.md", "copying")):
                    (licenses / (Path(member).stem + "-" + Path(name).name)).write_bytes(bundle.read(name))
    (licenses / "README.txt").write_text(
        "sndfile.dll and samplerate.dll are the official Windows x64 builds of\n"
        + "".join(f"  {url}\n  SHA256 {digest}\n" for url, digest, _ in NATIVE_AUDIO)
        + "libsndfile is LGPL-2.1-or-later (text in licenses/cygwin/libsndfile); it statically\n"
        "includes FLAC, Ogg, Vorbis, Opus (BSD), mpg123 and LAME (LGPL).\n"
        "libsamplerate is BSD-2-Clause. Sources: https://github.com/libsndfile\n",
        encoding="utf-8")


def jack_client(stage, build):
    """Installs the JACK client library of build-jack-client.sh, its sources and licence."""
    for folder in ("bin", "jack"):
        shutil.copy2(build / "libjack64.dll", stage / folder)
    for name in ("jack2-1.9.22.tar.gz", "tre-0.8.0.tar.gz", "TRE-LICENSE.txt"):
        shutil.copy2(build / name, stage / "licenses")
    for name in ("jack-client-close.patch", "build-jack-client.sh"):
        shutil.copy2(ROOT / "packaging/windows" / name, stage / "licenses")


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
    parser.add_argument("--jack-client", type=Path, required=True,
                        help="Output folder of build-jack-client.sh")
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
    native_audio(stage)
    jack_client(stage, args.jack_client)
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
    for manual in ("manuale-fx-kit.pdf", "fx-kit-manual-en.pdf"):
        shutil.copy2(ROOT / "docs" / manual, docs)
    for name in ("sooperlooper-sync-bounds.patch", "sooperlooper-resume-fade.patch"):
        shutil.copy2(ROOT / "packaging" / name, stage / "licenses")
    shutil.copy2(ROOT / "packaging/windows/liblo-loopback.patch", stage / "licenses")
    # Licenza di FX-Kit: GPL-3.0-or-later.
    shutil.copy2(ROOT / "LICENSE", stage / "licenses/FX-Kit-LICENSE.txt")
    install_notices(stage / "licenses", "windows")
    source = ROOT / "apps/tlzoom-kit"
    app = stage / "apps/tlzoom-kit"
    shutil.copytree(source / "data/drums", app / "data/drums")
    config = json.loads((source / "config/kit.json").read_text())
    profiles = config["effect_control"]
    profiles["devices"] = {
        "direct": profiles["devices"]["direct"],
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
