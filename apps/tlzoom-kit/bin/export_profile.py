"""Export only safe ToneLib Zoom preferences; never patch data or login tokens."""
from pathlib import Path
import xml.etree.ElementTree as ET

def export_profile(source,target):
 source=Path(source)/'ToneLib Zoom.cfg'
 if not source.exists():return
 tree=ET.parse(source);root=tree.getroot()
 for node in list(root):
  name=node.get('name','')
  if name.startswith(('recent_','forum.')) or name.startswith('wnd.'):
   root.remove(node)
 for node in tree.iter():
  for key,value in list(node.attrib.items()):
   if any(part in value for part in ('/home/','/zpool/','file://')):node.set(key,'')
 target=Path(target);target.mkdir(parents=True,exist_ok=True)
 tree.write(target/'ToneLib Zoom.cfg',encoding='utf-8',xml_declaration=True)
