"""One standalone package layout and payload policy, shared by all six kits."""
from dataclasses import dataclass
from pathlib import PurePosixPath

SLUGS={'tsmega-kit':'tsmega','tonelib-kit':'tonelib','tlzoom-kit':'tlzoom',
       'sonicmaster-kit':'sonicmaster','glzoom-kit':'glzoom','triple-looper-kit':'quad-looper',
       'guitarix-kit':'guitarix'}

def is_native_looper_gui(path):
    return PurePosixPath(path).name in {
        'slgui', 'slgui-lock.so', 'slgui-lock.c', 'sooperlooper.desktop', 'sooperlooper.xpm',
    }


@dataclass(frozen=True)
class Standalone:
    app: str
    name: str
    version: str
    @property
    def package(self):return 'fx-kit-'+SLUGS[self.app]
    @property
    def base(self):return '/usr/lib/'+self.package
    @property
    def run(self):return '/run/'+self.package
    @property
    def data(self):return '/var/lib/'+self.package
    @property
    def service(self):return self.package+'-engine.service'
    @property
    def image(self):return 'fx-kit-standalone:'+SLUGS[self.app]+'-'+self.version
    @property
    def deb_version(self):return self.version+'-1'
    @property
    def filename(self):return f'{self.package}_{self.deb_version}_amd64.deb'
    def keep(self,name):
        name=name.removeprefix('./').lstrip('/').rstrip('/')
        parts=PurePosixPath(name).parts
        if is_native_looper_gui(name):return False
        if parts[:3]==('opt','fx-kit','apps') and len(parts)>3:
            if parts[3]!=self.app:return False
            if parts[4:6]==('data','drums'):return False
        if name=='usr/local/bin/ToneLib-GFX' and self.app not in ('tsmega-kit','tonelib-kit'):return False
        if name.startswith('opt/fx-kit/legacy/usr/share/tlzoom-kit/kit/data/drums'):return False
        if name.startswith('opt/fx-kit/legacy') and self.app!='tlzoom-kit':return False
        if name.startswith('opt/fx-kit/guitar-lab') and self.app!='glzoom-kit':return False
        if self.app!='glzoom-kit':
            for prefix in ('usr/lib/i386-linux-gnu','lib/i386-linux-gnu','usr/lib/x86_64-linux-gnu/wine',
                           'usr/lib/wine','usr/share/wine','usr/share/doc/wine','usr/share/fonts/wine'):
                if name==prefix or name.startswith(prefix+'/'):return False
            if len(parts)>2 and parts[:2] in (('usr','bin'),('etc','alternatives')) and parts[2].startswith('wine'):return False
        return True
    def launcher(self):
        return f'''#!/bin/bash
set -euo pipefail
export FX_KIT_BASE={self.base}
export FX_KIT_ENGINE_RUN={self.run}
export FX_KIT_ENGINE_SERVICE={self.service}
export FX_KIT_LAUNCHER=/usr/bin/{self.package}
exec {self.base}/launcher "${{1:-{self.app}}}"
'''
    def unit(self):
        return f'''[Unit]
Description={self.name} standalone offline container runtime
After=local-fs.target
RequiresMountsFor={self.data}

[Service]
Type=exec
Environment=FX_KIT_ENGINE_BASE={self.base}
Environment=FX_KIT_ENGINE_RUN={self.run}
Environment=FX_KIT_ENGINE_DATA={self.data}
Environment=FX_KIT_ENGINE_BRIDGE=none
RuntimeDirectory={self.package}
ExecStart={self.base}/engine-start
ExecStartPost={self.base}/load-image
Restart=on-failure
RestartSec=3
TimeoutStartSec=600
TimeoutStopSec=60
Delegate=yes
KillMode=process
LimitNOFILE=1048576
LimitNPROC=infinity
LimitCORE=infinity
TasksMax=infinity

[Install]
WantedBy=multi-user.target
'''
    def postinst(self):
        return f'''#!/bin/bash
set -e
if [[ $1 == configure ]]; then
    getent group fx-kit >/dev/null || addgroup --system fx-kit
    while IFS=: read -r name _ uid _ _ homedir shell; do
        if [[ $uid -ge 1000 && $uid -lt 60000 && $shell != */nologin && $shell != */false ]]; then
            adduser "$name" fx-kit
        fi
    done < /etc/passwd
    if [[ -d /run/systemd/system ]]; then
        systemctl daemon-reload
        systemctl enable {self.service}
        systemctl restart {self.service}
    fi
    command -v update-desktop-database >/dev/null && update-desktop-database -q || true
fi
'''
    def prerm(self):
        return f'''#!/bin/sh
set -e
case "$1" in remove|deconfigure)
    if [ -d /run/systemd/system ]; then
        systemctl stop {self.service}
        systemctl disable {self.service}
    fi;;
esac
'''
