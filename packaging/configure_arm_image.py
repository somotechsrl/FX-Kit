#!/usr/bin/python3
"""Configure a mounted Debian ARM image, preserving a saved FX-Kit user home."""
import argparse
from pathlib import Path
import re
import subprocess
import tarfile

from build_raspberry_deb import TARGETS


def configure(root, target, username, archive, public_key):
    root = root.resolve()
    if root == Path('/') or not root.is_mount() or not (root / 'etc/debian_version').is_file():
        raise ValueError('Serve il filesystem Debian dell’immagine montato, diverso dalla root del PC')
    if not re.fullmatch(r'[a-z_][a-z0-9_-]*', username):
        raise ValueError('Nome utente non valido')
    profile = TARGETS[target]

    def run(*args, **kwargs):
        return subprocess.run(['chroot', str(root), *args], check=True, **kwargs)

    def write(name, content, mode=0o644):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            path.unlink()
        path.write_text(content)
        path.chmod(mode)

    actual = run('dpkg', '--print-architecture', capture_output=True, text=True).stdout.strip()
    if actual != profile['arch']:
        raise ValueError(f'Architettura immagine {actual}, richiesta {profile["arch"]}')
    with tarfile.open(archive) as saved:
        rows = saved.extractfile('etc/shadow').read().decode().splitlines()
        password = next(row.split(':')[1] for row in rows if row.startswith(username + ':'))
    users = (root / 'etc/passwd').read_text().splitlines()
    if not any(row.startswith(username + ':') for row in users):
        run('useradd', '-M', '-u', '1000', '-d', f'/home/{username}', '-s', '/bin/bash', username)
    run('usermod', '-aG', 'audio,sudo', username)
    run('chpasswd', '-e', input=f'{username}:{password}\n', text=True)
    run('passwd', '-l', 'root')
    home = root / 'home' / username
    if home.is_symlink():
        raise ValueError('La home di destinazione non deve essere un collegamento')
    subprocess.run(['tar', '-xpf', str(archive), '-C', str(root), f'home/{username}'], check=True)
    keys = home / '.ssh/authorized_keys'
    current = keys.read_text().splitlines() if keys.exists() else []
    current.append(public_key.read_text().strip())
    write(f'home/{username}/.ssh/authorized_keys', '\n'.join(dict.fromkeys(filter(None, current))) + '\n', 0o600)
    (home / '.ssh').chmod(0o700)
    write(f'etc/sudoers.d/090-fx-kit-{username}', f'{username} ALL=(ALL) NOPASSWD: ALL\n', 0o440)
    hostname = profile['hostname']
    write('etc/hostname', hostname + '\n')
    write('etc/machine-id', '')
    bus_id = root / 'var/lib/dbus/machine-id'
    bus_id.unlink(missing_ok=True)
    bus_id.symlink_to('/etc/machine-id')
    hosts = (root / 'etc/hosts').read_text().splitlines()
    hosts = [row for row in hosts if not row.startswith('127.0.1.1')]
    write('etc/hosts', '\n'.join(hosts) + f'\n127.0.1.1 {hostname}\n')
    write('etc/timezone', 'Europe/Rome\n')
    (root / 'etc/localtime').unlink(missing_ok=True)
    (root / 'etc/localtime').symlink_to('/usr/share/zoneinfo/Europe/Rome')
    settings = home / '.config/fx-kit'
    old = settings / 'raspberry.env'
    env = old.read_text().splitlines() if old.exists() else []
    env = [line for line in env if line.startswith('FX_KIT_') and
           not line.startswith(('FX_KIT_PI_OUTPUT=', 'FX_KIT_PI_OUTPUT_KIND=', 'FX_KIT_WEB_HOST='))]
    env += [f'FX_KIT_PI_OUTPUT_KIND={profile["output_kind"]}', 'FX_KIT_WEB_HOST=0.0.0.0']
    write(f'home/{username}/.config/fx-kit/{profile["config"]}', '\n'.join(env) + '\n', 0o600)
    units = home / '.config/systemd/user/default.target.wants'
    units.mkdir(parents=True, exist_ok=True)
    for board in TARGETS:
        (units / f'fx-kit-{board}.service').unlink(missing_ok=True)
    (units / f'fx-kit-{target}.service').symlink_to(f'/usr/lib/systemd/user/fx-kit-{target}.service')
    write(f'var/lib/systemd/linger/{username}', '')
    (root / 'root/.not_logged_in_yet').unlink(missing_ok=True)
    for service in ('ssh.service', 'avahi-daemon.service'):
        subprocess.run(['systemctl', '--root', str(root), 'enable', service], check=True)
    run('chown', '-R', '--no-dereference', f'{username}:{username}', f'/home/{username}')
    # Rebuild per-user drivers from the installed target ABI; retain scenes and audio.
    run('runuser', '-u', username, '--', 'env', f'HOME=/home/{username}',
        'PYTHONPATH=/opt/fx-kit/runtime', 'python3', '-c',
        'import entry; entry.prepare("tlzoom-kit")')
    for key in (root / 'etc/ssh').glob('ssh_host_*'):
        if key.is_file():
            key.unlink()
    run('ssh-keygen', '-A')
    (root / 'run/sshd').mkdir(parents=True, exist_ok=True)
    run('sshd', '-t')
    # Some community images ship writable sudoers fragments; normalize before validating.
    for fragment in [root / 'etc/sudoers', *(root / 'etc/sudoers.d').iterdir()]:
        if fragment.is_file() and not fragment.is_symlink():
            fragment.chmod(0o440)
            run('chown', 'root:root', '/' + str(fragment.relative_to(root)))
    run('visudo', '-c')
    run(profile['launcher'], '--help')
    print(f'Configurata immagine {hostname}, utente {username}, profilo {target}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--target', required=True, choices=TARGETS)
    parser.add_argument('--username', default='localuser')
    parser.add_argument('--preserve-archive', required=True, type=Path)
    parser.add_argument('--ssh-public-key', required=True, type=Path)
    args = parser.parse_args()
    configure(args.root, args.target, args.username, args.preserve_archive, args.ssh_public_key)
