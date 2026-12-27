#!/bin/bash
# Installs FX-Kit in the official Raspberry Pi OS image; run by protect-image.sh.
set -euo pipefail
root=$1 user=fxkit here=$(cd "$(dirname "$0")" && pwd)
export DEBIAN_FRONTEND=noninteractive
install -m 644 "$FX_KIT_DEB" "$root/root/fx-kit.deb"
chroot "$root" apt-get install -y -qq --no-install-recommends /root/fx-kit.deb \
    x42-plugins guitarix-lv2 calf-plugins dragonfly-reverb-lv2 >/dev/null
rm "$root/root/fx-kit.deb"
if grep -q '^pi:' "$root/etc/passwd"; then
    chroot "$root" usermod -l $user -d /home/$user -s /bin/bash pi
    chroot "$root" groupmod -n $user pi
    sed -i "s/^pi:/$user:/" "$root/etc/subuid" "$root/etc/subgid"
else
    chroot "$root" useradd -M -u 1000 -s /bin/bash $user
fi
chroot "$root" usermod -aG audio,sudo,video,render,plugdev,netdev $user
chroot "$root" passwd -l $user >/dev/null; chroot "$root" passwd -l root >/dev/null
cp -rn "$root/etc/skel/." "$root/home/$user/"
echo "$user ALL=(ALL) NOPASSWD: ALL" > "$root/etc/sudoers.d/090-fx-kit"; chmod 440 "$root/etc/sudoers.d/090-fx-kit"
chroot "$root" visudo -cq
echo fx-kit > "$root/etc/hostname"; sed -i 's/^127\.0\.1\.1.*/127.0.1.1 fx-kit/' "$root/etc/hosts"
install -m 755 "$here"/fx-kit-pi-{first-boot,cards,welcome} "$root/usr/bin/"
install -m 644 "$here/fx-kit.txt" "$root/boot/firmware/fx-kit.txt"
touch "$root/var/lib/fx-kit-first-boot"
cat > "$root/etc/systemd/system/fx-kit-first-boot.service" <<'U'
[Unit]
Description=FX-Kit: first start of the card
ConditionPathExists=/var/lib/fx-kit-first-boot
After=NetworkManager.service data.mount
[Service]
Type=oneshot
ExecStart=/usr/bin/fx-kit-pi-first-boot
StandardOutput=journal+console
[Install]
WantedBy=multi-user.target
U
cat > "$root/etc/systemd/system/fx-kit-welcome.service" <<'U'
[Unit]
Description=FX-Kit: addresses on the monitor
ConditionPathExists=!/var/lib/fx-kit-first-boot
[Service]
Type=oneshot
ExecStart=/usr/bin/fx-kit-pi-welcome
[Install]
WantedBy=multi-user.target
U
drop="$root/etc/systemd/user/fx-kit-raspberry.service.d"; mkdir -p "$drop"
cat > "$drop/cards.conf" <<'U'
[Service]
ExecStartPre=/usr/bin/fx-kit-pi-cards
EnvironmentFile=
EnvironmentFile=-%t/fx-kit-cards.env
EnvironmentFile=-%h/.config/fx-kit/raspberry.env
U
# Phone access on from the start: the Wi-Fi network leads there. FX-Kit writes
# its own random codes at the first start; none is in the image.
touch "$root/data/config/stage-token"; chmod 600 "$root/data/config/stage-token"
wants="$root/home/$user/.config/systemd/user/default.target.wants"; mkdir -p "$wants"
ln -sf /usr/lib/systemd/user/fx-kit-raspberry.service "$wants/"
mkdir -p "$root/var/lib/systemd/linger"; touch "$root/var/lib/systemd/linger/$user"
mkdir -p "$root/etc/cloud"; touch "$root/etc/cloud/cloud-init.disabled"
systemctl --root "$root" -q disable userconfig.service ssh.service 2>/dev/null || true
systemctl --root "$root" -q enable NetworkManager.service avahi-daemon.service fx-kit-first-boot.service fx-kit-welcome.service
rm -f "$root/etc/ssh/sshd_config.d/rename_user.conf" "$root"/etc/ssh/ssh_host_*
printf 'PasswordAuthentication no\nPermitRootLogin no\n' > "$root/etc/ssh/sshd_config.d/fx-kit.conf"
printf 'uninitialized\n' > "$root/etc/machine-id"
printf '\n[all]\n# Green LED: heartbeat while the system is alive\ndtparam=act_led_trigger=heartbeat\n' >> "$root/boot/firmware/config.txt"
sed -i 's/ resize\b//; s/ init=[^ ]*//' "$root/boot/firmware/cmdline.txt"
chown -R --no-dereference 1000:1000 "$root/home/$user" "$root/data/config" "$root/data/share"
[ -z "${FX_KIT_EXTRA_HOOK:-}" ] || "$FX_KIT_EXTRA_HOOK" "$root"
