#!/usr/bin/python3
"""Third-party notices shared by every package: Linux amd64, ARMHF, Windows and macOS.

Copies the licence texts of the bundled sounds and data, and generates the
notices of the Rust crates linked into the executables from the locked sources.
"""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {'amd64': 'x86_64-unknown-linux-gnu', 'armhf': 'armv7-unknown-linux-gnueabihf',
           'windows': 'x86_64-pc-windows-gnu', 'macos': 'x86_64-apple-darwin'}
TEXTS = ('LICEN', 'COPYING', 'COPYRIGHT', 'NOTICE', 'UNLICENSE')
COMMON = Path('/usr/share/common-licenses')


def crates(platform):
    command = [str(Path.home() / '.cargo/bin/cargo'), 'metadata', '--offline', '--locked',
               '--format-version', '1', '--filter-platform', TARGETS[platform]]
    packages = json.loads(subprocess.check_output(command, cwd=ROOT))['packages']
    return sorted((p for p in packages if p['source']), key=lambda p: (p['name'], p['version']))


def rust_notices(platform):
    """One list of crates, then every distinct licence text with its crates."""
    listing, texts, missing = [], {}, []
    for package in crates(platform):
        title = f"{package['name']} {package['version']}"
        authors = ', '.join(package['authors']) or 'see the repository'
        listing.append(f"{title}\n  Licence: {package['license'] or package['license_file']}\n"
                       f"  Authors: {authors}\n  Source: https://crates.io/crates/{package['name']}/{package['version']}\n")
        files = [f for f in sorted(Path(package['manifest_path']).parent.iterdir())
                 if f.is_file() and f.name.upper().startswith(TEXTS)]
        if not files:
            missing.append(title)
        for file in files:
            texts.setdefault(file.read_text(errors='replace').strip(), []).append(title)
    parts = ['Rust crates linked into the FX-Kit executables, from Cargo.lock.\n'
             'The unmodified source of each one is at its address below.\n',
             'The Rust standard library is Copyright (c) The Rust Project Contributors,\n'
             'MIT OR Apache-2.0: https://github.com/rust-lang/rust\n', *listing,
             'These crates ship no licence file; the texts of the licences they declare\n'
             'are in Apache-2.0.txt and MPL-2.0.txt, beside this file:\n  '
             + '\n  '.join(missing) + '\n']
    for text, names in texts.items():
        parts.append('=' * 78 + '\n' + ', '.join(names) + '\n' + '-' * 78 + '\n' + text + '\n')
    return '\n'.join(parts)


def install(destination, platform):
    destination = Path(destination)
    shutil.copytree(ROOT / 'apps/tlzoom-kit/LICENSES', destination, dirs_exist_ok=True)
    shutil.copy2(ROOT / 'apps/tlzoom-kit/NOTICE', destination / 'NOTICE.txt')
    for name in ('Apache-2.0', 'MPL-2.0'):
        shutil.copyfile(COMMON / name, destination / (name + '.txt'))
    (destination / 'Rust-crates.txt').write_text(rust_notices(platform), encoding='utf-8')
    sources = ROOT / 'packaging' / platform / 'SOURCES.txt'
    if sources.is_file():
        shutil.copy2(sources, destination / 'SOURCES.txt')
    for file in destination.iterdir():
        if file.is_file():
            file.chmod(0o644)


if __name__ == '__main__':
    install(sys.argv[2], sys.argv[1])
