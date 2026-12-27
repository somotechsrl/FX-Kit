#!/bin/bash
# Turns the Raspberry image into the DUT: generic ARM kernel for the emulated
# board, its own name and keys, an emulated sound card. Run by protect-image.sh.
set -eu
root=$1 name=dut-fx-kit-armhf home=$1/home/localuser
cp "$KERNEL_DEB" "$root/root/kernel.deb"
chroot "$root" apt-get install -y -qq --no-install-recommends /root/kernel.deb evtest a2jmidid >/dev/null
rm "$root/root/kernel.deb"
echo "$name" > "$root/etc/hostname"; sed -i "s/^127\.0\.1\.1.*/127.0.1.1 $name/" "$root/etc/hosts"
printf '%s\n' virtio_blk virtio_pci overlay > "$root/etc/initramfs-tools/modules"
rm -f "$root"/etc/ssh/ssh_host_*; chroot "$root" ssh-keygen -A >/dev/null
install -m 755 "$FX_KIT/packaging/raspberry/fx-kit-pi-wifi" "$root/usr/bin/"
printf 'FX_KIT_PI_OUTPUT_KIND=all\nFX_KIT_PI_OUTPUT=hw:CARD=Intel,DEV=0\nFX_KIT_PI_INPUT=hw:CARD=Intel,DEV=0\nFX_KIT_PI_INPUT_CHANNELS=2\nFX_KIT_PI_BUFFER_SIZE=1024\nFX_KIT_WEB_HOST=0.0.0.0\n' > "$root/data/config/raspberry.env"
chown -R 1000:1000 "$root/data/config"
rm -f "$root/etc/resolv.conf.saved.dut"
