#!/bin/bash
# Protects a configured FX-Kit Raspberry image from power cuts: read-only
# system, and a journaled FXDATA partition for scenes, recordings and settings.
# Usage: sudo protect-image.sh <image or card> <system GiB> <total size, e.g. 7400M> [chroot hook]
# On a card (/dev/sdX, not mounted) the total is its own size: pass "-".
# The hook runs with the mounted root as argument, before the image is closed.
set -euo pipefail
image=$(realpath "$1") system=$2 total=$3 hook=${4:-}
here=$(cd "$(dirname "$0")" && pwd)
user=${FX_KIT_USER:-localuser}
[ -n "${FX_KIT_IN_NS:-}" ] || exec env FX_KIT_IN_NS=1 unshare -m --propagation private "$0" "$@"
root=$(mktemp -d); loop=
cleanup() {
    set +e
    umount -R "$root" 2>/dev/null
    [ -z "$loop" ] || losetup -d "$loop"
    rmdir "$root"
}
trap cleanup EXIT
[ -b "$image" ] || truncate -s "$total" "$image"
if [ -b "$image" ] && findmnt -rno SOURCE | grep -q "^$image"; then echo "Scheda ancora montata: $image" >&2; exit 1; fi
if blkid -L FXDATA >/dev/null && [ -b "$image" ]; then echo 'Partizione FXDATA già presente' >&2; exit 1; fi
start=$(sfdisk --json "$image" | jq '.partitiontable.partitions[1].start')
old=$(sfdisk --json "$image" | jq '.partitiontable.partitions[1].size')
[ "$(sfdisk --json "$image" | jq '.partitiontable.partitions | length')" = 2 ] || { echo 'Servono esattamente due partizioni' >&2; exit 1; }
size=$((system * 1024 * 1024 * 2))
attach() { loop=$(losetup -fP --show "$image"); udevadm settle; }
attach
e2fsck -fp "${loop}p2" || [ $? -le 1 ]
[ "$old" -le "$size" ] || resize2fs "${loop}p2" "${size}s" >/dev/null
losetup -d "$loop"; loop=
echo ",$size" | sfdisk -q --no-reread -N 2 "$image"
echo "$((start + size)),,L" | sfdisk -q --no-reread -a "$image"
attach
resize2fs "${loop}p2" >/dev/null
mkfs.ext4 -q -L FXDATA -m 0 "${loop}p3"
mount "${loop}p2" "$root"; mount "${loop}p1" "$root/boot/firmware"; mkdir -p "$root/data"; mount "${loop}p3" "$root/data"
for folder in config share; do
    case $folder in config) target=.config/fx-kit ;; share) target=.local/share/fx-kit ;; esac
    mkdir -p "$root/data/$folder" "$root/home/$user/$target"
    cp -a "$root/home/$user/$target/." "$root/data/$folder/"
    chown 1000:1000 "$root/data/$folder" "$root/home/$user/$target" "$root/home/$user/${target%/*}"
done
chown 1000:1000 "$root/home/$user/.local"
sed -i -E 's#(/boot/firmware\s+vfat\s+)defaults#\1ro,nofail#' "$root/etc/fstab"
# The card is already divided: the system must not grow over the data.
sed -i 's/,x-systemd.growfs//' "$root/etc/fstab"
ln -sf /dev/null "$root/etc/systemd/system/systemd-growfs-root.service"
mkdir -p "$root/etc/systemd/system/systemd-remount-fs.service.d"
printf '[Unit]\nConditionKernelCommandLine=!overlayroot=tmpfs:recurse=0\n' > "$root/etc/systemd/system/systemd-remount-fs.service.d/fx-kit.conf"
# Every write reaches the card within a second, data before its journal entry.
cat >> "$root/etc/fstab" <<FSTAB
LABEL=FXDATA /data ext4 noatime,commit=1,data=journal,errors=remount-ro 0 2
/data/config /home/$user/.config/fx-kit none bind,x-systemd.requires-mounts-for=/data 0 0
/data/share /home/$user/.local/share/fx-kit none bind,x-systemd.requires-mounts-for=/data 0 0
FSTAB
mkdir -p "$root/etc/systemd/journald.conf.d"
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=32M\n' > "$root/etc/systemd/journald.conf.d/fx-kit.conf"
# No swap file on the card: compressed memory only.
if [ -d "$root/etc/rpi" ]; then
    mkdir -p "$root/etc/rpi/swap.conf.d"
    printf '[Main]\nMechanism=zram\n' > "$root/etc/rpi/swap.conf.d/fx-kit.conf"
fi
install -m 755 "$here/fx-kit-pi-root" "$root/usr/bin/"
for d in proc sys dev; do mount --rbind "/$d" "$root/$d"; done
mount -t tmpfs tmpfs "$root/run"
mkdir -p "$root/usr/libexec/qemu-binfmt"
interpreter=$(awk '/^interpreter/{print $2}' /proc/sys/fs/binfmt_misc/qemu-arm)
install -D -m 755 "${QEMU_ARM_STATIC:-$interpreter}" "$root$interpreter"
mv "$root/etc/resolv.conf" "$root/etc/resolv.conf.saved" 2>/dev/null || true
cp -L /etc/resolv.conf "$root/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"; chmod 755 "$root/usr/sbin/policy-rc.d"
export DEBIAN_FRONTEND=noninteractive LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
chroot "$root" apt-get update -qq
chroot "$root" apt-get install -y -qq --no-install-recommends overlayroot network-manager >/dev/null
sed -i 's/^overlayroot_cfgdisk=.*/overlayroot_cfgdisk="disabled"/' "$root/etc/overlayroot.conf" 2>/dev/null || true
[ -z "$hook" ] || "$hook" "$root"
chroot "$root" update-initramfs -u -k all
# FX_KIT_WRITABLE: the first start still has to write, then protects itself.
[ -n "${FX_KIT_WRITABLE:-}" ] || sed -i -E 's/ *overlayroot=[^ ]*//g; s/$/ overlayroot=tmpfs:recurse=0/' "$root/boot/firmware/cmdline.txt"
chroot "$root" apt-get clean
rm -f "$root/usr/sbin/policy-rc.d" "$root$interpreter" "$root/etc/resolv.conf"
mv "$root/etc/resolv.conf.saved" "$root/etc/resolv.conf" 2>/dev/null || true
cat "$root/boot/firmware/cmdline.txt"
sync
