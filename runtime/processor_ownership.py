"""Identify only FX-Kit's live processor processes, including parked devices."""
import json
from pathlib import Path


def birth(pid):
    try:
        fields=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        return fields[19] if fields[0]!='Z' else None
    except (OSError,IndexError):return None


def register(root,pid,editor):
    if not editor.get('inputs') or not editor.get('outputs'):return
    started=birth(pid)
    if started is None:return
    path=root/'state/native/owners'/f'{pid}.json';path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(pid=pid,birth=started,editor=editor)))
    temporary.replace(path)


def owned_editors(root):
    result=[]
    for path in (root/'state/native/owners').glob('*.json'):
        try:
            item=json.loads(path.read_text());pid=item['pid']
            if type(pid) is not int or pid<=0 or not item.get('birth') or birth(pid)!=item['birth']:continue
            editor=item['editor']
            if all(isinstance(editor.get(key),list) and all(isinstance(port,str) for port in editor[key]) for key in ('inputs','outputs')):
                result.append(editor)
        except (OSError,ValueError,KeyError,TypeError,AttributeError):continue
    return result
