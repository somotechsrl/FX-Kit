"""Portable Master loop interchange, shared by desktop and HTTP clients."""
import json
import re
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from performance_scenes import session_audio, write_json

MAX_ARCHIVE_BYTES = 2 * 1024**3


def archive_filename(name):
    stem=re.sub(r'[\x00-\x1f<>:"/\\|?*]', '-', name).strip(' .')[:120]
    return (stem or 'master-loop')+'.fxloop'


def export_scene(store, name, destination, count):
    entry = store.find_name(name)
    if not entry:
        raise ValueError('Seleziona un loop salvato')
    folder, _ = store.validate(entry['scene'], count)
    destination = Path(destination)
    # Stage beside the destination so replacement is atomic, including on USB disks.
    with tempfile.TemporaryDirectory(prefix='.fx-kit-export-', dir=destination.parent) as temporary:
        temporary = Path(temporary)
        payload = temporary/'scene'
        shutil.copytree(folder, payload)
        for session in payload.glob('loop-*.slsess'):
            tree, _ = session_audio(folder/session.name)
            for loop in tree.findall('.//Looper'):
                if loop.get('loop_audio'):
                    source = Path(loop.get('loop_audio'))
                    if not source.is_absolute():
                        source = folder/source
                    if source.resolve().parent != folder.resolve():
                        raise ValueError('Audio esterno alla scena')
                    loop.set('loop_audio', source.name)
            tree.write(session, encoding='utf-8', xml_declaration=True)
        write_json(payload/'manifest.json', dict(format='fx-kit-master-loop', version=1, name=entry['name']))
        archive = temporary/'archive.zip'
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, allowZip64=True) as output:
            for file in payload.iterdir():
                if file.is_symlink() or not file.is_file():
                    raise ValueError('File della scena non valido')
                output.write(file, file.name)
        archive.replace(destination)
    return destination


def import_scene(store, archive, count):
    # Never extract paths or links supplied by an archive; accept flat regular files only.
    with tempfile.TemporaryDirectory(prefix='.import-', dir=store.root) as temporary:
        folder = Path(temporary)
        with zipfile.ZipFile(archive) as source:
            members = source.infolist()
            if len(members) > 1024 or sum(m.file_size for m in members) > MAX_ARCHIVE_BYTES:
                raise ValueError('Archivio troppo grande')
            if shutil.disk_usage(store.root).free < sum(m.file_size for m in members)*2+64*1024**2:
                raise ValueError('Spazio insufficiente per importare')
            names = set()
            for member in members:
                name = member.filename
                mode = member.external_attr >> 16
                if (not name or name in ('.', '..') or '/' in name or '\\' in name
                        or name in names or member.is_dir() or stat.S_ISLNK(mode)
                        or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))):
                    raise ValueError('Percorso archivio non valido')
                names.add(name)
                with source.open(member) as incoming, (folder/name).open('wb') as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
        manifest = json.loads((folder/'manifest.json').read_text())
        if manifest.get('format') != 'fx-kit-master-loop' or manifest.get('version') != 1:
            raise ValueError('Archivio Master Loop non valido')
        name = manifest.get('name')
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise ValueError('Nome loop non valido')
        data = json.loads((folder/'scene.json').read_text())
        if (data.get('version') != 1 or type(data.get('instances')) is not int
                or data['instances'] < 1 or type(count) is not int or count < 1
                or not isinstance(data.get('drums'), dict)):
            raise ValueError('Scena incompatibile con questo kit')
        for number in range(1, data['instances']+1):
            session = folder/f'loop-{number}.slsess'
            tree = ET.parse(session)
            for loop in tree.findall('.//Looper'):
                audio = loop.get('loop_audio')
                if audio and (Path(audio).name != audio or '\\' in audio or audio in ('.', '..')):
                    raise ValueError('Percorso audio non valido')
            _, audio = session_audio(session)
            if number > count and audio:
                raise ValueError(f'Scena incompatibile: il loop {number} contiene audio oltre i {count} disponibili')
        if data['instances'] > count:
            # Only unused trailing engines can be omitted on a smaller rig.
            data['instances'] = count
            write_json(folder/'scene.json', data)
        if (data.get('effects') or {}).get('kind') == 'carla' and not (folder/'effects.carxp').is_file():
            raise ValueError('Progetto effetti mancante')
        (folder/'manifest.json').unlink()
        base = name.strip()
        name = base
        suffix = 2
        while store.find_name(name):
            tail = f' ({suffix})'
            name = base[:128-len(tail)]+tail
            suffix += 1
        def capture(destination):
            for file in folder.iterdir():
                shutil.copy2(file, destination/file.name)
            store.relocate_audio(destination, destination, destination)
        return store.create(name, capture)
