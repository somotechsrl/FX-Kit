#!/usr/bin/env python3
"""Stage the platform-independent files of the macOS package and the sources
of the bundled GPL programs. `build-pkg.sh` completes the package on the Mac."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging"))
from payload import resources  # noqa: E402

# Only used to build; not part of the package.
TOOLS = ("cmake", "pkgconf", "m4", "autoconf", "automake", "libtool")
LICENCE = re.compile(r"[^/]+/((COPYING|LICENSE|COPYRIGHT|AUTHORS)[^/]*|doc/L?GPL\.txt)", re.I)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    stage = args.destination
    stage.mkdir(parents=True, exist_ok=False)
    resources(stage, ("direct", "carla", "pocket", "zoom"), "macos")
    shutil.copy2(ROOT / "packaging/carla-lv2-dry-wet.patch", stage / "licenses")
    shutil.copy2(ROOT / "packaging/macos/jack-client-close.patch", stage / "licenses")
    sources, texts = stage / "licenses/sources", stage / "licenses/texts"
    sources.mkdir()
    texts.mkdir()
    listing = []
    for line in (ROOT / "packaging/macos/SOURCES.sha256").read_text().splitlines():
        digest, name = line.split()
        archive = args.sources / name
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            parser.error(f"SHA256 non valido: {archive}")
        project = name.split(".tar")[0]
        if project in TOOLS:
            continue
        shutil.copy2(archive, sources)
        listing.append(line)
        with tarfile.open(archive) as bundle:
            for member in bundle:
                if member.isfile() and LICENCE.fullmatch(member.name):
                    target = texts / f"{project}-{Path(member.name).name}"
                    target.write_bytes(bundle.extractfile(member).read())
    (sources / "SHA256SUMS").write_text("\n".join(listing) + "\n")
    print(stage)


if __name__ == "__main__":
    main()
