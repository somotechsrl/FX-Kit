#!/bin/bash
# The emulated board, started by fx-kit-dut.service in the Incus container. The
# command line is the one on the card, so fx-kit-pi-root works as on a Raspberry.
set -euo pipefail
cd /var/lib/fx-kit-dut
start=$(sfdisk -d disk.raw | awk '/raw1 :/{for(i=1;i<=NF;i++)if($i=="start=")print $(i+1)}' | tr -d ,)
cmdline=$(mtype -i "disk.raw@@$((start * 512))" ::cmdline.txt | tr -d '\r\n' | sed -E 's/console=[^ ]*//g; s/cfg80211[^ ]*//g')
ip link show tap0 >/dev/null 2>&1 || { ip tuntap add tap0 mode tap; ip link set tap0 master br0 up; }
exec qemu-system-arm -machine virt,highmem=off -cpu cortex-a15 -smp 4 -m 1G -accel tcg,thread=multi \
    -kernel boot/vmlinuz -initrd boot/initrd.img -append "console=ttyAMA0 $cmdline" \
    -drive file=disk.raw,format=raw,if=none,id=card,cache=none,discard=unmap -device virtio-blk-pci,drive=card \
    -netdev tap,id=net,ifname=tap0,script=no,downscript=no -device "virtio-net-pci,netdev=net,romfile=,mac=$(cat mac)" \
    -netdev user,id=admin,hostfwd=tcp:127.0.0.1:12222-:22,hostfwd=tcp:127.0.0.1:12890-:17890 -device virtio-net-pci,netdev=admin,romfile= \
    -audiodev none,id=audio -device virtio-sound-pci,audiodev=audio,streams=2 \
    -device virtio-rng-pci -display none \
    -chardev socket,id=console,path=/run/fx-kit-dut.console,server=on,wait=off,logfile=serial.log -serial chardev:console \
    -chardev socket,id=monitor,path=/run/fx-kit-dut.monitor,server=on,wait=off -mon chardev=monitor,mode=control
