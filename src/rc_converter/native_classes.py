"""Read vehicle classes and expand the game XML templates and inheritance."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .archive import safe_relative


def document(data):
    text = data.decode('utf-8-sig')
    text = re.sub(r'<!--.*?-->|<\?xml[^>]*\?>', '', text, flags=re.S)
    # Retail classes sometimes repeat an attribute. The last assignment
    # is the authored override. Ignore duplicate tokens in quoted values.
    def unique(match):
        attrs = {}
        for attr in re.finditer(r'''([\w:.-]+)\s*=\s*("[^"]*"|'[^']*')''', match[2]):
            attrs[attr[1]] = attr[2]
        return '<'+match[1]+''.join(f' {key}={value}' for key,value in attrs.items())+match[3]+'>'
    text = re.sub(r'''<([\w:.-]+)((?:\s+[\w:.-]+\s*=\s*(?:"[^"]*"|'[^']*'))*)\s*(/?)>''', unique, text)
    return ET.fromstring('<Root>'+text+'</Root>')


def merge(parent, child):
    if child.get('_noinherit')=='true' or parent is None:
        result = ET.Element(child.tag)
    else:
        result = deepcopy(parent)
    result.attrib.update((k,v) for k,v in child.attrib.items() if not k.startswith('_'))
    base = defaultdict(list)
    for element in result:
        base[element.tag].append(element)
    seen = defaultdict(int)
    for element in child:
        matches = base[element.tag]
        index = seen[element.tag]
        seen[element.tag] += 1
        old = matches[index] if index<len(matches) else None
        if old is not None:
            slot = list(result).index(old)
            result.remove(old)
        else:
            slot = len(result)
        if element.get('_inheritRemove')!='true':
            result.insert(slot,merge(old,element))
    return result


def expand(element, templates, stack=()):
    name = element.get('_template')
    if not name:
        result = ET.Element(element.tag, dict(element.attrib))
        for child in element:
            result.append(expand(child,templates,stack))
        return result
    key = (element.tag,name)
    if key in stack:
        raise ValueError('Cyclic vehicle XML template '+name)
    if key not in templates:
        raise ValueError(f'Unresolved vehicle XML template {element.tag}/{name}')
    parent = deepcopy(templates[key])
    parent.tag = element.tag
    parent = expand(parent,templates,(*stack,key))
    child = deepcopy(element)
    child.attrib.pop('_template')
    for i,node in enumerate(element):
        child[i] = expand(node,templates,stack)
    result = merge(parent,child)
    # Keep inheritance controls for the outer merge.
    for attr in ('_noinherit','_inheritRemove'):
        if attr in element.attrib:result.set(attr,element.get(attr))
    return result


def resolve_class(archive,names,class_name,path,stack=()):
    if path in stack:
        raise ValueError('Cyclic XML class '+path)
    doc = document(archive.read(names[path]))
    templates = {}
    local = doc.find('_templates')
    include = local.get('Include') if local is not None else None
    if include:
        key = '[media]/_templates/'+str(safe_relative(include.lower()))+'.xml'
        shared = document(archive.read(names[key])).find('_templates')
        templates.update(((family.tag,t.tag),t) for family in shared for t in family)
    if local is not None:
        templates.update(((family.tag,t.tag),t) for family in local for t in family)
    root = next((child for child in doc if not child.tag.startswith('_')),None)
    if root is None:
        raise ValueError('Vehicle class has no root '+path)
    root = expand(root,templates)
    parent = doc.find('_parent')
    if parent is None:
        return merge(None,root)
    filename = Path(str(safe_relative(parent.get('File').lower()))).stem+'.xml'
    key = path.split('/classes/',1)[1].rsplit('/',1)[0]+'/'+filename
    inherited = resolve_class(archive,names,class_name,class_name(key,path),(*stack,path))
    if inherited.tag != root.tag:
        raise ValueError('Incompatible vehicle parent class '+filename)
    return merge(inherited,root)
