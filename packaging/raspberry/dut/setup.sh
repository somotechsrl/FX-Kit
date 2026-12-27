#!/bin/sh
# Inside the Debian container: bridge for the board's own address, board
# service, and the container's console turned into the board's serial console.
set -eu
rm -f /etc/systemd/network/*.network
printf '[NetDev]\nName=br0\nKind=bridge\n' > /etc/systemd/network/br0.netdev
printf '[Match]\nName=eth0\n[Network]\nBridge=br0\nLinkLocalAddressing=no\n' > /etc/systemd/network/eth0.network
printf '[Match]\nName=br0\n[Network]\nDHCP=ipv4\n[DHCPv4]\nSendHostname=no\n' > /etc/systemd/network/br0.network
cat > /etc/systemd/system/fx-kit-dut.service <<'U'
[Unit]
Description=FX-Kit on an emulated ARM board
After=systemd-networkd.service
[Service]
ExecStart=/usr/local/bin/fx-kit-dut-run
# As with a power switch: the guest is not asked to shut down.
KillSignal=SIGKILL
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
U
mkdir -p /etc/systemd/system/console-getty.service.d
cat > /etc/systemd/system/console-getty.service.d/fx-kit.conf <<'U'
[Unit]
ConditionPathExists=
[Service]
ExecStart=
ExecStart=/usr/bin/socat -,raw,echo=0 UNIX-CONNECT:/run/fx-kit-dut.console
RestartSec=2
U
systemctl daemon-reload
systemctl enable -q fx-kit-dut console-getty
