#!/usr/bin/python3
"""One locked Rust build for desktop and both Debian ARM targets."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
TARGETS={'amd64':('x86_64-unknown-linux-gnu','x86_64-linux-gnu'),
         'arm64':('aarch64-unknown-linux-gnu','aarch64-linux-gnu'),
         'armhf':('armv7-unknown-linux-gnueabihf','arm-linux-gnueabihf')}

def build(arch='amd64'):
    cargo=Path.home()/'.cargo/bin/cargo'
    target,triplet=TARGETS[arch]
    if arch=='amd64':
        subprocess.run([str(cargo),'build','--release','--locked','--workspace'],cwd=ROOT,check=True)
        return ROOT/'target/release'
    engine=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker'))
    image=f'fx-kit-rust-cross:{arch}'
    if subprocess.run([*engine,'image','inspect',image],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
        with tempfile.TemporaryDirectory(prefix='fx-kit-rust-cross-') as tmp:
            context=Path(tmp)
            (context/'Dockerfile').write_text(f'''FROM debian:trixie-slim
RUN dpkg --add-architecture {arch} && apt-get update -qq && apt-get install -y --no-install-recommends \\
    build-essential crossbuild-essential-{arch} pkg-config ca-certificates qemu-user \\
    libasound2-dev:{arch} libjack-jackd2-dev:{arch} \\
    && rm -rf /var/lib/apt/lists/*
''')
            subprocess.run([*engine,'build','--network','host','-t',image,str(context)],check=True)
    subprocess.run([str(Path.home()/'.cargo/bin/rustup'),'target','add',target],cwd=ROOT,check=True)
    toolchain=Path(subprocess.check_output([str(Path.home()/'.cargo/bin/rustup'),'which','cargo'],cwd=ROOT,text=True).strip()).parent
    target_env=target.upper().replace('-','_')
    command=[*engine,'run','--rm','--network','none','--user',f'{os.getuid()}:{os.getgid()}',
             '--mount',f'type=bind,src={ROOT},dst={ROOT}',
             '--mount',f'type=bind,src={Path.home()/".rustup"},dst={Path.home()/".rustup"},readonly',
             '--mount',f'type=bind,src={Path.home()/".cargo"},dst={Path.home()/".cargo"}',
             '--mount',f'type=bind,src={(Path.home()/".cargo/registry").resolve()},dst={(Path.home()/".cargo/registry").resolve()}',
             '--workdir',str(ROOT),'-e',f'HOME={Path.home()}',
             '-e',f'PATH={toolchain}:/usr/bin:/bin',
             '-e',f'CARGO_TARGET_{target_env}_LINKER={triplet}-gcc',
             '-e',f'CC_{target}={triplet}-gcc','-e','PKG_CONFIG_ALLOW_CROSS=1',
             '-e',f'PKG_CONFIG_LIBDIR=/usr/lib/{triplet}/pkgconfig',image,
             str(toolchain/'cargo'),'build','--offline','--release','--locked','--target',target,
             '-p','fx-kit-engine','-p','fx-kit-rust']
    subprocess.run(command,check=True)
    return ROOT/'target'/target/'release'

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch',choices=TARGETS,default='amd64')
    print(build(parser.parse_args().arch))
