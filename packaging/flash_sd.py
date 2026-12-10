#!/usr/bin/python3
"""Write a prepared image to an identified removable SD, then verify every byte."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import time


def flash(image, device, diskseq, size, expected, partition, report):
    with image.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError('Checksum immagine diverso da quello verificato')
    length = image.stat().st_size
    if length > size:
        raise ValueError('Immagine più grande della SD')
    info = json.loads(subprocess.check_output(['lsblk', '-J', '-o', 'PATH,MOUNTPOINTS', str(device)]))

    def unmounted(node):
        if any(node.get('mountpoints') or []):
            raise ValueError(f'Dispositivo montato: {node["path"]}')
        for child in node.get('children', []):
            unmounted(child)

    unmounted(info['blockdevices'][0])
    # O_EXCL refuses a device still in use. Keep the same descriptor for write/readback.
    fd = os.open(device, os.O_RDWR | os.O_EXCL)
    try:
        identity = os.fstat(fd)
        if not stat.S_ISBLK(identity.st_mode):
            raise ValueError('La destinazione non è un dispositivo a blocchi')
        sysdev = Path(f'/sys/dev/block/{os.major(identity.st_rdev)}:{os.minor(identity.st_rdev)}')
        if (sysdev / 'removable').read_text().strip() != '1':
            raise ValueError('La destinazione non è rimovibile')
        actual_sequence = struct.unpack('Q', fcntl.ioctl(fd, 0x80081280, bytes(8)))[0]
        actual_size = struct.unpack('Q', fcntl.ioctl(fd, 0x80081272, bytes(8)))[0]
        if actual_sequence != diskseq or actual_size != size:
            raise ValueError('Identità, inserimento o capacità della SD cambiati')
        print(f'Scrittura di {image.name} su {device}, diskseq {diskseq}, {size} byte.', flush=True)
        last = time.monotonic()
        written = 0
        with image.open('rb') as stream:
            while data := stream.read(4 * 1024**2):
                pending = memoryview(data)
                while pending:
                    count = os.write(fd, pending)
                    if not count:
                        raise OSError('Scrittura SD incompleta')
                    pending = pending[count:]
                    written += count
                if time.monotonic() - last >= 20:
                    print(f'Scrittura {written / length:.0%}', flush=True)
                    last = time.monotonic()
        os.fsync(fd)
        fcntl.ioctl(fd, 0x1261)  # BLKFLSBUF: force readback from the device.
        os.lseek(fd, 0, os.SEEK_SET)
        digest = hashlib.sha256()
        read = 0
        while read < length:
            data = os.read(fd, min(8 * 1024**2, length - read))
            if not data:
                raise OSError('Rilettura SD incompleta')
            digest.update(data)
            read += len(data)
            if time.monotonic() - last >= 20:
                print(f'Verifica {read / length:.0%}', flush=True)
                last = time.monotonic()
        if digest.hexdigest() != expected:
            raise ValueError('Dati riletti dalla SD diversi dall’immagine')
        if struct.unpack('Q', fcntl.ioctl(fd, 0x80081280, bytes(8)))[0] != diskseq:
            raise ValueError('SD cambiata durante la verifica')
    finally:
        os.close(fd)
    def checked(*command):
        # A reinserted reader can keep the same by-id path but gets a new diskseq.
        tree = json.loads(subprocess.check_output(['lsblk', '-J', '-o', 'PATH,MOUNTPOINTS', str(device)]))
        unmounted(tree['blockdevices'][0])
        with device.open('rb', buffering=0) as current:
            sequence = struct.unpack('Q', fcntl.ioctl(current.fileno(), 0x80081280, bytes(8)))[0]
            if sequence != diskseq:
                raise ValueError('SD cambiata prima dell’espansione del filesystem')
        return subprocess.run(command, check=True)

    checked('blockdev', '--rereadpt', str(device))
    subprocess.run(['udevadm', 'settle'], check=True)
    checked('parted', '-s', str(device), 'resizepart', str(partition), '100%')
    subprocess.run(['udevadm', 'settle'], check=True)
    part = str(device) + f'-part{partition}'
    if not Path(part).is_block_device():
        raise ValueError('Usare un percorso stabile /dev/disk/by-id per la SD')
    try:
        checked('e2fsck', '-pf', part)
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
    checked('resize2fs', part)
    checked('e2fsck', '-fn', part)
    subprocess.run(['sync'], check=True)
    report.write_text(json.dumps(dict(device=str(device), diskseq=diskseq, size=size,
        image_sha256=expected, readback_sha256=digest.hexdigest(), verified_bytes=length,
        root_expanded=True, filesystems_checked=True), indent=2) + '\n')
    print('SD verificata, filesystem esteso e controllato.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--device', type=Path, required=True)
    parser.add_argument('--expected-diskseq', type=int, required=True)
    parser.add_argument('--expected-size', type=int, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--root-partition', type=int, default=1)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if not str(args.device).startswith('/dev/disk/by-id/'):
        parser.error('Specificare un dispositivo stabile in /dev/disk/by-id/')
    flash(args.image, args.device, args.expected_diskseq, args.expected_size,
          args.sha256, args.root_partition, args.report)
