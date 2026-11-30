from pathlib import Path
import hashlib,json,zipfile,xml.etree.ElementTree as E,uuid,struct
from .archive import safe_relative
from .pct_stream import write_pct,verify_entry

def digest(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def has_native_frame(data,name):
 value=name.encode()
 return struct.pack('<I',len(value)+1)+value+b'\0' in data

def validate(mod,mod_id,compiled=False):
 mod=Path(mod);errors=[];xmls=[];frame_checks=0;native_buffers={}
 def native(mesh):
  key=mesh.replace('\\','/').replace('/','_');p=mod/'prebuild/meshes'/key
  if not p.is_file():return None
  if key not in native_buffers:native_buffers[key]=p.read_bytes()
  return native_buffers[key]
 def check_frame(data,name,label,parent_data=b''):
  nonlocal frame_checks
  if not name:return
  if not has_native_frame(data,name) and not has_native_frame(parent_data,name):
   errors.append('Missing native frame '+name+' referenced by '+label)
  else:frame_checks+=1
 main_class=mod/'classes/trucks'/(mod_id+'.xml')
 main_data=b''
 default_addons=set()
 if compiled and main_class.is_file():
  try:
   truck=E.parse(main_class).getroot()
   physics=truck.find('PhysicsModel')
   if physics is not None:main_data=native(physics.get('Mesh','')) or b''
   default_addons={group.get('DefaultAddon') for group in truck.findall('GameData/AddonSockets')}
  except E.ParseError:
   pass
 for p in list((mod/'classes').rglob('*.xml'))+list((mod/'meshes').rglob('*.xml')):
  try:root=E.fromstring('<Root>'+p.read_text(encoding='utf-8-sig')+'</Root>');xmls.append((p,root))
  except E.ParseError as e:errors.append(f'{p.name}: {e}');continue
  for el in root.iter():
   families={'EngineSocket':'engines','GearboxSocket':'gearboxes','SuspensionSocket':'suspensions','WinchUpgradeSocket':'winches'}
   if el.tag in families and el.get('Type','').startswith(('rcauto_',mod_id)):
    has_default=False
    for upgrade_type in (t.strip() for t in el.get('Type').split(',')):
     reference=mod/'classes'/families[el.tag]/(upgrade_type+'.xml')
     if not reference.is_file():
      errors.append('Missing upgrade class '+upgrade_type)
      continue
     upgrades=E.fromstring('<Root>'+reference.read_text(encoding='utf-8-sig')+'</Root>')
     has_default|=any(item.get('Name')==el.get('Default') for item in upgrades.iter())
    if el.get('Default') and not has_default:errors.append('Missing default upgrade '+el.get('Default'))
   if el.tag in ('Wheel','Wheels','CompatibleWheels'):
    wheel_type=el.get('DefaultWheelType' if el.tag=='Wheels' else 'Type','')
    if wheel_type.startswith(mod_id+'_'):
     wheel_class=mod/'classes/wheels'/(wheel_type+'.xml')
     if not wheel_class.is_file():
      errors.append('Missing wheel class '+wheel_type)
     elif el.tag=='Wheels':
      try:wheel_set=E.parse(wheel_class).getroot()
      except E.ParseError:continue
      for attribute,part in (('DefaultTire','TruckTire'),('DefaultRim','TruckRim')):
       if el.get(attribute) and not any(item.get('Name')==el.get(attribute) for item in wheel_set.iter(part)):
        errors.append(f"Missing {attribute} {el.get(attribute)} in {wheel_type}")
   default_addon=el.get('DefaultAddon','')
   if el.tag=='AddonSockets' and default_addon.startswith(mod_id+'_'):
    if not (mod/'classes/trucks'/(default_addon+'.xml')).is_file():
     errors.append('Missing default addon '+default_addon)
   mesh=el.get('Mesh','')
   mesh_name=mesh.rsplit('/',1)[-1]
   if el.tag=='TruckWheel' and mesh_name.startswith(mod_id+'_fixed_wheel_'):
    if not (mod/'meshes'/(mesh+'.fbx')).is_file() or not (mod/'meshes'/(mesh+'.xml')).is_file():
     errors.append('Missing fixed wheel mesh '+mesh)
    if compiled:
     data=native(mesh)
     if data is None:errors.append('Missing fixed wheel native cache '+mesh)
     else:check_frame(data,'wheel',p.name)
   if el.tag in ('TruckTire','TruckRim') and mesh_name.startswith(mod_id+'_'):
    if not compiled or mod_id.startswith('rcauto_'):
     if not all((mod/'meshes'/(mesh+ext)).is_file() for ext in ('.fbx','.xml')):
      errors.append('Missing wheel mesh '+mesh)
    if compiled and native(mesh) is None:errors.append('Missing native wheel mesh '+mesh)
   for k,v in el.attrib.items():
    if k.endswith('Map') and v.endswith('.tga') and not v.startswith(('tracks/','env/')):
     try:q=mod/'textures'/str(safe_relative(v))
     except ValueError as e:errors.append(str(e));continue
     if not q.is_file() and not compiled:errors.append('Missing texture '+v)
     if compiled and q.stem.startswith(mod_id+'_'):
      flat=q.relative_to(mod/'textures').with_suffix('').as_posix().replace('/','_')
      if not (mod/'prebuild/textures/pct'/(flat+'.pct')).is_file():
       errors.append('Missing imported PC texture '+v)
  if compiled:
   for klass in root:
    physics=klass.find('PhysicsModel')
    if physics is not None and physics.get('Mesh'):
     data=native(physics.get('Mesh'))
     if data is not None:
      for el in klass.iter():
       if el.tag in ('Mirror','PhysicsModel') and el.get('MeshFrame'):
        for frame in el.get('MeshFrame').split(','):check_frame(data,frame.strip(),p.name)
       for attribute in ['ModelFrame','ParentFrame','AttachToFrame','Frame','FrameSteerLeft','FrameSteerRight']:
        if el.get(attribute):
         parent=main_data if (p.stem in default_addons and klass.tag=='TruckAddon' and
                              el.tag in ('Model','Flare','Light') and attribute=='ParentFrame') else b''
         check_frame(data,el.get(attribute),p.name,parent)
        for attribute in ['ModelFrames','ParentFrames','ParentBodies']:
         if el.get(attribute):
          for name in el.get(attribute).split(','):check_frame(data,name.strip(),p.name)
     elif physics.get('Mesh').startswith(mod_id):errors.append('Missing main/attachment native mesh '+physics.get('Mesh'))
    if klass.tag=='TruckWheels' and any(k in klass.attrib for k in ['RadiusRear','WidthRear']):
     for el in klass.findall('TruckTires/TruckTire')+klass.findall('TruckRims/TruckRim'):
      data=native(el.get('Mesh',''))
      if data is not None:
       kind='tire' if el.tag=='TruckTire' else 'rim'
       for suffix in ['_front','_back']:check_frame(data,kind+suffix,p.name)
 # Require the primary class and exact mesh caches for every FBX.
 if not (mod/'classes/trucks'/(mod_id+'.xml')).exists():errors.append('Main truck class missing')
 for p in (mod/'meshes').rglob('*.fbx'):
  rel=p.relative_to(mod/'meshes').with_suffix('');sidecar=p.with_suffix('.xml')
  if not sidecar.exists():errors.append('Missing mesh material XML '+str(rel))
  if compiled and not (mod/'prebuild/meshes'/str(rel).replace('\\','_').replace('/','_')).is_file():errors.append('Missing converted mesh '+str(rel))
 if compiled:
  for p in (mod/'textures').rglob('*.tga'):
   rel=p.relative_to(mod/'textures').with_suffix('').as_posix().replace('/','_')
   if not (mod/'prebuild/textures/pct'/(rel+'.pct')).exists():errors.append('Missing converted PC texture '+rel)
 if not list((mod/'prebuild/meshes').glob('*')) and compiled:errors.append('No native mesh caches')
 if errors:raise ValueError('Output validation failed:\n'+'\n'.join(errors[:30]))
 return {'xmlDocuments':len(xmls),'nativeMeshes':len(list((mod/'prebuild/meshes').glob('*'))),'sourceMeshes':len(list((mod/'meshes').rglob('*.fbx'))),'nativeFrameReferencesVerified':frame_checks}

def pack(mod,mod_id,destination):
 mod=Path(mod);destination=Path(destination);common=[];pc=[]
 for folder in ['classes','prebuild/meshes','ui']:
  common.extend(p for p in (mod/folder).rglob('*') if p.is_file())
 common.extend(p for p in (mod/'meshes').rglob('*.xml') if p.is_file())
 pc.extend(p for p in (mod/'prebuild/textures/pct').rglob('*.pct') if p.is_file())
 if not common or not pc:raise ValueError('Refusing incomplete package (missing common or PC resources)')
 destination.parent.mkdir(parents=True,exist_ok=True)
 parts=destination.parent/('package_parts_'+uuid.uuid4().hex[:6]);parts.mkdir()
 def inner(files,name):
  path=parts/name
  with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
   for p in sorted(files):
    name=p.relative_to(mod).as_posix()
    if p.suffix.lower()=='.pct':write_pct(z,p,name)
    else:z.write(p,name)
  with zipfile.ZipFile(path) as z:
   if z.testzip():raise ValueError('Inner archive CRC failure')
   for p in files:
    data=p.read_bytes();name=p.relative_to(mod).as_posix()
    if z.read(name)!=data:raise ValueError('Packed file differs from source')
    if p.suffix.lower()=='.pct':verify_entry(z,z.getinfo(name),data)
  return path
 common_pak=inner(common,mod_id+'.pak');pc_pak=inner(pc,'pc.pak')
 with zipfile.ZipFile(destination,'x',zipfile.ZIP_STORED) as z:
  z.write(common_pak,mod_id+'.pak');z.write(pc_pak,'pc.pak')
 with zipfile.ZipFile(destination) as z:
  if z.testzip():raise ValueError('Outer archive CRC failure')
 return {'file':str(destination),'sha256':digest(destination),'commonFiles':len(common),'pcFiles':len(pc),'packing':'PC ZIP/PAK CRC, source bytes and PCT streaming tables verified; game/mod.io acceptance requires a runtime check.'}
