#!/bin/bash
# Ready-made SD image: official Raspberry Pi OS Lite armhf + FX-Kit.
# Usage: sudo build.sh <raspios.img.xz> <fx-kit armhf .deb> <destination.img.xz>
set -euo pipefail
source=$(realpath "$1") deb=$(realpath "$2") destination=$(realpath -m "$3")
here=$(cd "$(dirname "$0")" && pwd); image=${destination%.xz}
[ ! -e "$image" ] && [ ! -e "$destination" ] || { echo "Esiste già: $destination" >&2; exit 1; }
xz -dc "$source" > "$image"
FX_KIT_DEB=$deb FX_KIT_USER=fxkit FX_KIT_WRITABLE=1 "$here/../protect-image.sh" "$image" 5 5760M "$here/hook.sh"
# Free space becomes zeros, so that it takes no room in the archive.
loop=$(losetup -fP --show "$image"); udevadm settle
for part in 2 3; do e2fsck -fp -E discard "${loop}p$part" || [ $? -le 1 ]; done
losetup -d "$loop"
[ -n "${FX_KIT_NO_XZ:-}" ] && exit
xz -T0 -6 --memlimit-compress=50% -c "$image" > "$destination"
cd "$(dirname "$destination")" && sha256sum "$(basename "$destination")" > "$destination.sha256"
