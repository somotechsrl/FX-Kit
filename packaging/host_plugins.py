#!/usr/bin/python3
"""Print NUL-separated read-only plugin/data mounts; never mount host system libraries."""
from pathlib import Path
import subprocess,sys,re

FORMATS=('lv2','ladspa','vst','vst3','dssi','clap')
EXCLUDED_SHARE={'doc','doc-base','man','icons','applications','mime','menu','bash-completion','lintian','metainfo','appdata','pixmaps','themes','fonts','carla','X11','alsa','info','libdrm','libthai','libwacom','locale','pkgconfig','readline'}


def plugin_mounts():
    roots=[Path('/usr/lib')/name for name in FORMATS]+[Path('/usr/local/lib')/name for name in FORMATS]
    for library in Path('/usr/lib').glob('*-linux-gnu'):
        roots.extend(library/name for name in FORMATS)
    roots.extend(Path.home()/('.'+name) for name in FORMATS)
    mounts={path for path in roots if path.is_dir()}
    # Plugin assets outside their bundles keep the same absolute paths.
    children=[str(path) for root in mounts for path in root.iterdir()]
    if children:
        result=subprocess.run(['dpkg-query','-S',*children],capture_output=True,text=True)
        packages={package.strip() for line in result.stdout.splitlines() if ': /' in line for package in line.split(': /')[0].split(',')}
        if packages:
            ownership=subprocess.run(['dpkg-query','-W','-f=${Package}\t${Depends}\n'],capture_output=True,text=True).stdout
            dependencies={}
            for line in ownership.splitlines():
                name,_,requires=line.partition('\t');dependencies[name]=re.findall(r'(?:^|[,|])\s*([a-z0-9][a-z0-9+.-]*)',requires)
            pending=list(packages);seen=set(packages)
            while pending:
                name=pending.pop()
                for dependency in dependencies.get(name,[]):
                    if dependency not in seen:seen.add(dependency);pending.append(dependency)
            packages.update(name for name in seen if name.endswith(('-data','-common')) or 'soundfont' in name)
            files=subprocess.run(['dpkg-query','-L',*sorted(packages)],capture_output=True,text=True).stdout.splitlines()
            for text in files:
                path=Path(text);parts=path.parts
                if len(parts)>=4 and parts[1:3]==('usr','share') and parts[3] not in EXCLUDED_SHARE:
                    asset=Path('/usr/share')/parts[3]
                    if asset.is_dir():mounts.add(asset)
    # Optional rendering helpers used by plugin UIs, outside the bundle directory.
    for path in (Path('/usr/lib/lsp-plugins'),Path('/usr/lib/csound')):
        if path.is_dir():mounts.add(path)
    return sorted(mounts,key=str)


if __name__=='__main__':
    for path in plugin_mounts():sys.stdout.buffer.write(str(path).encode()+b'\0')
