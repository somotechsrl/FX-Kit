#!/usr/bin/python3
"""Allocate stable versions and derive reproducible development versions."""
import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STABLE = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')
SNAPSHOT = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+~git\.[0-9]{14}\.[0-9]+\.[0-9a-f]{12}(?:\.dirty\.[0-9a-f]{12})?')


def git(*args):
    return subprocess.check_output(['git', '-C', ROOT, *args])


def stable_parts(value):
    match = STABLE.fullmatch(value)
    if not match:
        raise ValueError(f'Versione stabile non valida: {value}')
    return tuple(map(int, match.groups()))


def stable_version():
    value = (ROOT / 'VERSION').read_text().strip()
    stable_parts(value)
    return value


def package_version():
    value = os.environ.get('FX_KIT_VERSION') or stable_version()
    if not (STABLE.fullmatch(value) or SNAPSHOT.fullmatch(value)):
        raise ValueError(f'Versione pacchetto non valida: {value}')
    return value


def runtime_image(version=None):
    value = version or package_version()
    if not (STABLE.fullmatch(value) or SNAPSHOT.fullmatch(value)):
        raise ValueError(f'Versione immagine non valida: {value}')
    return 'fx-kit-runtime:' + value.replace('~', '-')


def tagged_versions(*options):
    for tag in git('tag', '--list', *options, 'v*').decode().splitlines():
        if STABLE.fullmatch(tag[1:]):
            yield stable_parts(tag[1:])


def bump(parts, field):
    index = ('major', 'minor', 'patch').index(field)
    numbers = list(parts)
    numbers[index] += 1
    numbers[index + 1:] = [0] * (2 - index)
    return '.'.join(map(str, numbers))


def next_version(field):
    return bump(max([stable_parts(stable_version()), *tagged_versions()]), field)


# Files whose public shapes decide the version level: the API commands, and
# the settings saved on disk (struct name -> its serialized fields).
API = 'rust/core/src/api.rs'
SETTINGS = {'rust/engine/src/paths.rs': ('Preferences', 'Channel', 'Profile')}


def enum_variants(source, name):
    block = re.search(rf'pub enum {name} \{{\n(.*?)\n\}}', source, re.S)
    if not block:
        return set()
    return set(re.findall(r'^    ([A-Z][A-Za-z0-9]*)\b', block.group(1), re.M))


def struct_fields(source, name):
    block = re.search(rf'pub struct {name} \{{\n(.*?)\n\}}', source, re.S)
    if not block:
        return set()
    return set(re.findall(r'^    pub ([a-z_][a-z0-9_]*):', block.group(1), re.M))


def surface(read):
    """API commands and saved settings, as 'kind:name' strings."""
    items = {f'comando:{v}' for v in enum_variants(read(API), 'Command')}
    for path, structs in SETTINGS.items():
        source = read(path)
        for struct in structs:
            items |= {f'impostazione:{struct}.{f}' for f in struct_fields(source, struct)}
    return items


def published_release():
    """The last published release reachable from HEAD (its Git tag)."""
    versions = sorted(tagged_versions('--merged', 'HEAD'))
    return versions[-1] if versions else None


def change_level(base):
    """major when a command or saved setting disappears, minor when one is
    added, patch otherwise; compared with the published release `base`."""
    tag = 'v' + '.'.join(map(str, base))
    before = surface(lambda path: git('show', f'{tag}:{path}').decode())
    after = surface(lambda path: (ROOT / path).read_text())
    removed, added = sorted(before - after), sorted(after - before)
    if removed:
        return 'major', 'rimossi ' + ', '.join(removed)
    if added:
        return 'minor', 'aggiunti ' + ', '.join(added)
    return 'patch', 'nessun comando o impostazione nuovi o rimossi'


def automatic_version():
    """The level required by the changes since the published release; once
    the current version already reaches it, each build is an internal patch."""
    current = stable_parts(stable_version())
    base = published_release()
    if base is None:
        return bump(current, 'patch'), 'patch', 'nessuna release pubblicata'
    field, reason = change_level(base)
    target = stable_parts(bump(base, field))
    if current >= target:
        return bump(max(current, base), 'patch'), 'patch', f'interna ({field} già raggiunta: {reason})'
    return bump(base, field), field, reason


def worktree_fingerprint():
    diff = git('diff', '--no-ext-diff', '--binary', 'HEAD', '--')
    others = git('ls-files', '--others', '--exclude-standard', '-z').split(b'\0')
    if not diff and not any(others):
        return ''
    digest = hashlib.sha256(diff)
    for name in sorted(filter(None, others)):
        path = ROOT / os.fsdecode(name)
        digest.update(name + b'\0')
        if path.is_symlink():
            digest.update(os.fsencode(os.readlink(path)))
        else:
            with path.open('rb') as stream:
                digest.update(hashlib.file_digest(stream, 'sha256').digest())
        digest.update(b'\0')
    return '.dirty.' + digest.hexdigest()[:12]


def snapshot_version():
    reserved = stable_parts(stable_version())
    released = max(tagged_versions('--merged', 'HEAD'), default=reserved)
    target = stable_version() if reserved > released else bump(released, 'patch')
    timestamp, commit = git('show', '-s', '--format=%ct%n%H', 'HEAD').decode().splitlines()
    stamp = datetime.fromtimestamp(int(timestamp), timezone.utc).strftime('%Y%m%d%H%M%S')
    count = int(git('rev-list', '--first-parent', '--count', 'HEAD'))
    return f'{target}~git.{stamp}.{count}.{commit[:12]}{worktree_fingerprint()}'


def write_release(value):
    current = stable_version()
    (ROOT / 'VERSION').write_text(value + '\n')
    readme = ROOT / 'README.md'
    contents = readme.read_text()
    updated = contents.replace(f'{current}_amd64.deb', f'{value}_amd64.deb')
    if updated != contents:
        readme.write_text(updated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('current', help='Print the package version used by the build.')
    image = commands.add_parser('image', help='Print the matching Docker image name.')
    image.add_argument('version', nargs='?')
    commands.add_parser('snapshot', help='Derive a development version from Git and the working tree.')
    upcoming = commands.add_parser('next', help='Allocate the next stable version.')
    upcoming.add_argument('field', choices=('auto', 'patch', 'minor', 'major'), nargs='?', default='auto',
                          help='auto (default): major, minor or internal patch from the changes since the published release.')
    upcoming.add_argument('--write', action='store_true', help='Update VERSION and the README package names.')
    args = parser.parse_args()
    if args.command == 'current':
        value = package_version()
    elif args.command == 'image':
        value = runtime_image(args.version)
    elif args.command == 'snapshot':
        value = snapshot_version()
    else:
        if args.field == 'auto':
            value, field, reason = automatic_version()
            print(f'{field}: {reason}', file=sys.stderr)
        else:
            value = next_version(args.field)
        if args.write:
            write_release(value)
    print(value)


if __name__ == '__main__':
    main()
