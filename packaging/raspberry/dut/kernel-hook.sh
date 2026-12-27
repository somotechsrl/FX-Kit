#!/bin/bash
# Lets the ready-made image start on the emulated board (FX_KIT_EXTRA_HOOK).
set -eu
root=$1
cp "$KERNEL_DEB" "$root/root/kernel.deb"
chroot "$root" apt-get install -y -qq --no-install-recommends /root/kernel.deb >/dev/null
rm "$root/root/kernel.deb"
printf '%s\n' virtio_blk virtio_pci overlay >> "$root/etc/initramfs-tools/modules"
[ -z "${DUT_SSH_KEY:-}" ] || sed -i "s|^ssh_key=.*|ssh_key=$DUT_SSH_KEY|" "$root/boot/firmware/fx-kit.txt"
