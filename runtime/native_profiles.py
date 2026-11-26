"""Verified, versioned native-profile updates that preserve customized files."""
import hashlib,json,shutil,tempfile
from pathlib import Path


def apply_updates(root,package,backup):
    manifest=package/'updates.json'
    if not manifest.exists():return []
    data=json.loads(manifest.read_text())
    if data.get('version')!=1:raise ValueError('Versione aggiornamenti profilo non supportata')
    changed=[]
    for update in data['updates']:
        relative=Path(update['path'])
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Percorso aggiornamento profilo non valido')
        target=root/relative
        if not target.is_file():continue
        original=target.read_bytes();digest=hashlib.sha256(original).hexdigest()
        if digest!=update['before_sha256']:continue
        replacement=(package/relative).read_bytes()
        if hashlib.sha256(replacement).hexdigest()!=update['after_sha256']:raise ValueError('Integrità aggiornamento profilo non valida')
        saved=backup/digest/relative;saved.parent.mkdir(parents=True,exist_ok=True)
        if saved.exists():
            if saved.read_bytes()!=original:raise ValueError('Copia originale del profilo non corrispondente')
        else:shutil.copy2(target,saved)
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as stream:
                temporary=Path(stream.name);stream.write(replacement)
            shutil.copymode(target,temporary);temporary.replace(target);temporary=None
        finally:
            if temporary:temporary.unlink(missing_ok=True)
        changed.append(str(relative))
    return changed
