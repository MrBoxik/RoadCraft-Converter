"""Read game archives in place. Extract only explicit resources into job folders."""
from collections import defaultdict
from contextlib import contextmanager,ExitStack
from threading import local
from pathlib import Path,PurePosixPath
import hashlib,json,re,zipfile
from .bro import loads
from .capabilities import wheel_layout

def safe_name(value):
 v=re.sub('[^a-z0-9_]+','_',value.lower()).strip('_')
 if not v:raise ValueError('Empty resource name')
 return v[:90]

def safe_relative(value):
 s=value.replace('\\','/');p=PurePosixPath(s)
 if p.is_absolute() or '..' in p.parts or ':' in s or '\x00' in s:raise ValueError('Unsafe resource path: '+value)
 return p

class Archives:
 def __init__(self,root,log=lambda s:None,cancel=lambda:None):
  root=Path(root).resolve()
  if (root/'root').is_dir():root=root/'root'
  self.root=root;self.entries={};self.conflicts={};self.log=log;self._read_scope=local()
  files=sorted(root.rglob('*.pak'))
  if not files:raise ValueError('No RoadCraft PAK archives found. Select its installation folder.')
  for p in files:
   cancel()
   try:
    with zipfile.ZipFile(p) as z:
     for info in z.infolist():
      if info.is_dir():continue
      n=info.filename.replace('\\','/');key=n.lower()
      if not (key.endswith(('.bro','.tpl','.tpl_data','.geom_dbg','.cdt','.pct.resource','.pct_mip')) or 'localization' in key or 'localisation' in key):continue
      if key in self.entries:
       old=self.entries[key]
       if (old[2],old[3])!=(info.CRC,info.file_size):self.conflicts.setdefault(key,[]).append(str(p))
      self.entries[key]=(p,n,info.CRC,info.file_size)
   except zipfile.BadZipFile:log('Skipped non-ZIP archive: '+str(p))
  self.resources_by_name=defaultdict(list)
  for key in self.entries:
   self.resources_by_name[key.rsplit('/',1)[-1]].append(key)
  log(f'Indexed {len(files)} archives; {len(self.entries)} relevant resources.')
 @contextmanager
 def read_batch(self):
  # Reuse central directories for a job. Close all archive handles when
  # it exits so the games and launcher can update their files afterwards.
  scope=self._read_scope
  if getattr(scope,'archives',None) is not None:
   yield
   return
  with ExitStack() as stack:
   scope.archives={};scope.stack=stack
   try:yield
   finally:scope.archives=None;scope.stack=None
 def read(self,name):
  key=name.replace('\\','/').lower()
  if key not in self.entries:raise FileNotFoundError('RoadCraft resource not found: '+name)
  if key in self.conflicts:raise ValueError('Conflicting versions of source resource; resolve archive selection: '+name)
  p,n,_,size=self.entries[key]
  if size>1024**3:raise ValueError('Resource exceeds 1 GiB safety bound: '+name)
  scope=getattr(self,'_read_scope',None)
  opened=getattr(scope,'archives',None)
  if opened is not None:
   if p not in opened:opened[p]=scope.stack.enter_context(zipfile.ZipFile(p))
   return opened[p].read(n)
  with zipfile.ZipFile(p) as z:return z.read(n)
 def locate(self,stem,suffix):
  wanted=stem.lower()+suffix.lower()
  exact=self.resources_by_name.get(wanted,())
  if len(exact)!=1:raise ValueError(f'Expected one {wanted}, found {len(exact)}')
  return exact[0]
 def catalog(self,cancel=lambda:None):
  with self.read_batch():return self._catalog(cancel)
 def _catalog(self,cancel):
  result=[]
  for key in sorted(self.entries):
   if not key.startswith('designer_wizard/trucks/') or not key.endswith('.bro') or '/templates/' in key:continue
   cancel()
   row=self.vehicle_row(key)
   if row.get('wheelLayout') not in ('tracked','roller'):result.append(row)
  return result
 def vehicle_row(self,key):
  row={'id':Path(key).stem,'entry':key,'errors':[]}
  try:
   d=loads(self.read(key).decode('utf-8-sig'));tpl=d.get('tpl')
   row.update(tpl=tpl,uiName=d.get('uiInfo',{}).get('uiName',''),category=d.get('uiInfo',{}).get('uiType',''),
              chassisType=d.get('detailsInfo',{}).get('chassisType',{}).get('__value','UNKNOWN'))
   layout=wheel_layout(d);row['wheelLayout']=layout['kind'];row['supportNote']=layout['reason']
   if not layout['supported']:row['errors'].append(layout['reason'])
   if not isinstance(tpl,str):row['errors'].append('No explicit model template in descriptor')
   else:
    for suffix in ('.tpl','.tpl_data','.geom_dbg'):
     try:self.locate(tpl,suffix)
     except ValueError as e:row['errors'].append(str(e))
  except Exception as e:row['errors'].append(str(e))
  return row
 def extract_model(self,stem,dest):
  dest=Path(dest);dest.mkdir(parents=True,exist_ok=True);manifest=[]
  for suffix in ('.tpl','.tpl_data','.geom_dbg'):
   key=self.locate(stem,suffix);b=self.read(key);name=safe_name(stem)+suffix
   (dest/name).write_bytes(b);manifest.append({'entry':key,'archive':str(self.entries[key][0]),'sha256':hashlib.sha256(b).hexdigest(),'file':name})
  return manifest
