#!/bin/sh
# Inside the Debian container (packages: qemu-system-arm qemu-utils mtools fdisk
# socat iproute2 e2fsprogs python3): bridge for the board's own address, board
# service, and the names and ports the NoWireOS DUT manager expects:
# nowireos-qemu, console-nowireos-dut, SSH on 2222, dashboard on 8080.
set -eu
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
Alias=nowireos-qemu.service
U
# QEMU keeps the caller's address: passing by loopback, the board answers on the
# same card instead of its own one.
for ports in 2222:12222 17890:12890; do
    cat > "/etc/systemd/system/fx-kit-dut-port-${ports%:*}.service" <<U
[Unit]
Description=Port ${ports%:*} of the emulated board
[Service]
ExecStart=/usr/bin/socat TCP-LISTEN:${ports%:*},fork,reuseaddr TCP:127.0.0.1:${ports#*:}
Restart=always
[Install]
WantedBy=multi-user.target
U
done
# Dashboard button: to the interface, with its access code (kept in "token").
cat > /etc/systemd/system/fx-kit-dut-web.service <<'U'
[Unit]
Description=Way to the FX-Kit interface of the emulated board
[Service]
ExecStart=/usr/local/bin/fx-kit-dut-web
Restart=always
[Install]
WantedBy=multi-user.target
U
cat > /usr/local/bin/fx-kit-dut-web <<'U'
#!/usr/bin/python3
import http.server
import os


class Way(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open('/var/lib/fx-kit-dut/token') as file:
            token = file.read().strip()
        host = os.popen('ip -4 -o addr show br0').read().split()[3].split('/')[0]
        self.send_response(302)
        self.send_header('Location', f'http://{host}:17890/#{token}')
        self.end_headers()

    def log_message(self, *args):
        pass


http.server.ThreadingHTTPServer(('', 8080), Way).serve_forever()
U
cat > /usr/local/bin/console-nowireos-dut <<'U'
#!/usr/bin/python3
import os
print('Console della scheda. Ctrl+] per uscire senza spegnerla.', flush=True)
os.execvp('socat', ['socat', '-,raw,echo=0,escape=0x1d', 'UNIX-CONNECT:/run/fx-kit-dut.console'])
U
chmod 755 /usr/local/bin/fx-kit-dut-web /usr/local/bin/console-nowireos-dut
systemctl daemon-reload
systemctl enable -q fx-kit-dut fx-kit-dut-web fx-kit-dut-port-2222 fx-kit-dut-port-17890
