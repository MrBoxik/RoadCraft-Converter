from pathlib import Path
import xml.etree.ElementTree as E
def vec(values):return '('+';'.join(f'{float(v):.8f}' for v in values)+')'
def sub(el,tag,**attrs):return E.SubElement(el,tag,{k:str(v) for k,v in attrs.items()})
def write(path,root):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);E.indent(root);path.write_text(E.tostring(root,encoding='unicode'),encoding='utf-8')
