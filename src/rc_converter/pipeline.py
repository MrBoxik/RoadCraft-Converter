from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import datetime,json,os,shutil,traceback,uuid,xml.etree.ElementTree as ET
from .archive import safe_relative
from .runtime import Runner,Cancelled,game_running,snowrunner_layout
from .analyze import analyze
from .textures import prepare
from .configure import configure,configure_map_model
from .package import validate,pack,digest
from .native_cache import NativeCache
from .stock_addons import stock_addons
from . import __version__

class Pipeline:
 def __init__(self,archives,assets,workspace,snowrunner='',blender='',cancel=None,log=lambda s:None,experimental_tracks=False):
  self.experimental_tracks=experimental_tracks;self.stock=None
  self.texture_cache={};self.texture_cache_context=None
  self.archives=archives;self.assets=Path(assets);self.workspace=Path(workspace).resolve();self.snowrunner=snowrunner;self.blender=blender;self.runner=Runner(cancel,log);self.log=log
  if not str(self.workspace).isascii():raise ValueError('Choose an ASCII-only work folder for the native converter (no accents).')
  self.workspace.mkdir(parents=True,exist_ok=True)
 def state(self,**values):
  self.result.update(values);(self.job/'result.json').write_text(json.dumps(self.result,indent=2),encoding='utf-8')
 def convert(self,row,force_generic=False,compile_native=True):
  self.runner.check();self.job=self.workspace/(row['id']+'_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);self.job.mkdir()
  self.result={'vehicle':row['id'],'job':str(self.job),'status':'RUNNING','runtimeVerified':False,'warnings':[],'sourceRow':row,'converterVersion':__version__}
  self.state(stage='checking source')
  try:
   if row['errors']:raise ValueError('; '.join(row['errors']))
   if row.get('sourceGame')=='Expeditions':return self.import_native(row,compile_native)
   a,mod=self.automatic(row,compile_native);mid=a['id']
   if a['wheelLayout']=='map-model' or not compile_native:return self.finish_source(a,mod)
   self.compile(mod)
   self.state(stage='validating native resources');checks=validate(mod,mid,compiled=True)
   self.state(stage='building PC package');package=pack(mod,mid,self.job/(mid+'_pc.zip'))
   self.state(status='BUILD_READY_RUNTIME_UNVERIFIED',stage='complete',mod=str(mod),checks=checks,package=package)
   return self.result.copy()
  except Cancelled as e:self.state(status='CANCELLED',stage='cancelled',error=str(e));raise
  except Exception as e:
   self.state(status='FAILED',failedStage=self.result.get('stage'),stage='failed',error=str(e));(self.job/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');raise
 def import_native(self,row,compile_native):
  self.state(mode='expeditions import',stage='importing Expeditions native assets')
  if not compile_native:raise ValueError('Retail Expeditions assets are compiled. Use Build selected.')
  staging=self.job/('import_'+uuid.uuid4().hex[:8]);staging.mkdir()
  a,mod=self.archives.build(row,staging,self.snowrunner,self.assets,self.runner.check)
  mid=a['id'];self.state(modId=mid,warnings=a['warnings'],stage='validating native resources')
  checks=validate(mod,mid,compiled=True)
  self.state(stage='building PC package')
  package=pack(mod,mid,self.job/(mid+'_'+uuid.uuid4().hex[:8]+'_pc.zip'))
  # Keep an earlier rebuild usable until the replacement has passed both
  # validation and packaging. Unique staging folders belong to this job.
  self.state(status='BUILD_READY_RUNTIME_UNVERIFIED',stage='complete',mod=str(mod),checks=checks,package=package,
             localInstallSupported=False,installation={'status':'unsupported',
             'error':'The local SnowRunner loader needs editable meshes. This Expeditions build contains compiled meshes only.'})
  return self.result.copy()
 def automatic(self,row,compile_native=True):
  self.state(mode='automatic prototype',stage='recovering source geometry')
  with self.archives.read_batch():
   a=analyze(self.archives,row,self.job,self.log,self.runner.check,self.experimental_tracks or not compile_native);self.state(modId=a['id'],warnings=a['warnings'])
   if compile_native and a['wheelLayout']=='fixed':
    raise ValueError('This chassis requires individual wheel physics. SnowRunner replaces these wheels when spawning a driveable truck. Export editable source until a compatible garage wheel adapter is available.')
   self.state(stage='decoding textures');maps=prepare(self.archives,a,self.job,self.log,self.runner.check)
  (self.job/'texture_maps.json').write_text(json.dumps(maps),encoding='utf-8')
  if not Path(self.blender).is_file():raise ValueError('Select Blender or use the bundled Blender installation.')
  self.state(stage='exporting model, rig, cockpit and wheels')
  self.runner.run([self.blender,'--background','--factory-startup','--threads','2','--python-exit-code','1','--python',self.assets/'blender_export.py','--',self.job],self.job/'logs/blender.log',timeout=1200)
  self.state(stage='writing SnowRunner configuration')
  if a['wheelLayout']=='map-model':return a,configure_map_model(a,self.job,maps)
  if self.stock is None:self.stock=stock_addons(self.snowrunner)
  mod=configure(a,self.job,self.assets,maps,self.stock)
  retire_obsolete_resources(self.job,mod,a)
  self.state(warnings=a['warnings'],experimentalTracks=bool(a.get('tracks')));validate(mod,a['id']);return a,mod
 def finish_source(self,a,mod):
  if a['wheelLayout']=='map-model':
   self.state(status='MAP_MODEL_READY',stage='finished map model source',mapModel=str(mod))
  else:
   self.state(status='SOURCE_READY',stage='finished editable source only',mod=str(mod))
  return self.result.copy()
 def rebuild(self,job,compile_native=True):
  self.runner.check();job=Path(job).resolve()
  if not job.is_relative_to(self.workspace) or job==self.workspace:raise ValueError('Choose an existing job inside the selected work folder')
  previous=json.loads((job/'result.json').read_text(encoding='utf-8'))
  if previous.get('mode') not in ('automatic prototype','expeditions import'):raise ValueError('Use Build selected to replace a legacy recipe with a current automatic conversion.')
  self.job=job;self.result=previous;self.result['converterVersion']=__version__
  if previous.get('package'):self.result.setdefault('previousPackages',[]).append(previous['package'])
  previous_install=previous.get('installation',{}).get('path')
  if previous_install:
   roots=previous.setdefault('installationRoots',[])
   parent=str(Path(previous_install).parent)
   if parent not in roots:roots.append(parent)
  self.result.pop('error',None);self.result.pop('failedStage',None);self.result.pop('installation',None);self.result.pop('package',None);self.state(status='RUNNING',runtimeVerified=False,stage='rebuilding')
  try:
   row=previous.get('sourceRow')
   if row is None:row=next(r for r in self.archives.catalog(self.runner.check) if r['id']==previous['vehicle'])
   else:row=self.archives.vehicle_row(row['entry'])
   if row['errors']:raise ValueError('; '.join(row['errors']))
   self.state(sourceRow=row)
   if row.get('sourceGame')=='Expeditions':return self.import_native(row,compile_native)
   a,mod=self.automatic(row,compile_native);mid=a['id']
   if a['wheelLayout']=='map-model' or not compile_native:return self.finish_source(a,mod)
   self.compile(mod);checks=validate(mod,mid,True);self.state(stage='building PC package');package=pack(mod,mid,job/(mid+'_rebuild_'+uuid.uuid4().hex[:8]+'_pc.zip'))
   self.state(status='BUILD_READY_RUNTIME_UNVERIFIED',stage='complete',mod=str(mod),checks=checks,package=package);return self.result.copy()
  except Cancelled as e:self.state(status='CANCELLED',stage='cancelled',error=str(e));raise
  except Exception as e:self.state(status='FAILED',failedStage=self.result.get('stage'),stage='failed',error=str(e));(job/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');raise
 def compile(self,mod):
  if game_running():raise ValueError('Close SnowRunner before native resource conversion. This app will not close it automatically.')
  exe,paks=snowrunner_layout(self.snowrunner);self.state(stage='compiling native resources')
  base=[exe,'-r',mod,'--fake-phys-fs','--mod-convert','--root-mod-path',mod]
  for name in ['gfx','boot','initial','shader']:base+=['--initial-pak',paks/(name+'.pak')]
  temp=self.job/'temp';temp.mkdir(exist_ok=True);env=os.environ.copy();env['TEMP']=env['TMP']=str(temp)
  context={'converter':digest(exe),'paks':[(str(paks/(n+'.pak')),(paks/(n+'.pak')).stat().st_size,(paks/(n+'.pak')).stat().st_mtime_ns) for n in ['gfx','boot','initial','shader']]}
  if context!=self.texture_cache_context:
   self.texture_cache.clear()
   self.texture_cache_context=context
  cache=NativeCache(self.job/'conversion_cache.json',context)
  cache_lock=Lock()
  reused=executed=shared_hits=0

  def convert(source,out,extra=(),legacy_extra=None,timeout=360,run_env=env,texture=False):
   nonlocal reused,executed,shared_hits
   self.runner.check()
   out.parent.mkdir(parents=True,exist_ok=True)
   input_path=mod/source
   if not input_path.is_file():input_path=input_path.with_suffix('.fbx')
   inputs=[input_path,input_path.with_suffix('.xml')] if input_path.suffix.lower()=='.fbx' else [input_path]
   hashes=[digest(path) for path in inputs]
   key=cache.key(inputs,extra,hashes)
   shared_key=(source,hashes[0],extra)
   with cache_lock:
    checksum=cache.verified_digest(key,out)
    if checksum is None and legacy_extra is not None:
     checksum=cache.verified_digest(cache.key(inputs,legacy_extra,hashes),out)
     if checksum is not None:cache.remember(key,out,checksum)
    if checksum is not None:
     if texture:self.texture_cache[shared_key]=(out,checksum)
     reused+=1
     self.log('Reusing verified native resource: '+source)
     return
    shared=self.texture_cache.get(shared_key) if texture else None
   if shared:
    candidate,checksum=shared
    # The cache points into completed job folders. A deleted or changed
    # job is a cache miss and the texture can be compiled normally.
    try:
     if candidate!=out and digest(candidate)==checksum:
      shutil.copy2(candidate,out)
      if digest(out)==checksum:
       with cache_lock:
        cache.remember(key,out,checksum)
        self.texture_cache[shared_key]=(out,checksum)
        reused+=1
        shared_hits+=1
       self.log('Reusing texture from this batch: '+source)
       return
    except FileNotFoundError:
     pass
   out.unlink(missing_ok=True)
   log=self.runner.run(base+list(extra)+['-i',source,'-o',out],self.job/'logs'/(out.name+'.log'),cwd=exe.parent,env=run_env,timeout=timeout)
   bad=['failed to load',"can't load",'unable to run','exceeded limit','failed!','clamping node scale value 0.00','assertion failed']
   if any(x in log.lower() for x in bad) or not out.exists() or out.stat().st_size==0:raise ValueError('Native conversion rejected '+source+'; see logs.')
   with cache_lock:
    checksum=cache.remember(key,out)
    if texture:self.texture_cache[shared_key]=(out,checksum)
    executed+=1

  def compile_texture(rel,flat):
   self.log('Compiling texture '+rel)
   with TemporaryDirectory(prefix='texture_',dir=temp) as scratch:
    run_env=dict(env,TEMP=scratch,TMP=scratch)
    for family,extra in [('dds',()),('pct',('--singl-thread-pct-convert','-t','runtime_husky_pc'))]:
     legacy=('--all-pct','--singl-thread-pct-convert') if family=='pct' else None
     dest=mod/'prebuild/textures'/family/(flat+'.'+family)
     convert('textures/'+rel,dest,extra,legacy,run_env=run_env,texture=True)
     shutil.copy2(dest,dest.with_name('textures_'+dest.name))

  textures={}
  for path in sorted((mod/'textures').rglob('*.tga')):
   rel=path.relative_to(mod/'textures').as_posix()
   flat=rel.rsplit('.',1)[0].replace('/','_')
   alias='textures_'+flat
   if flat.casefold() in textures or alias.casefold() in textures:
    raise ValueError('Native texture paths collide: '+rel)
   textures[flat.casefold()]=(rel,flat)
   textures[alias.casefold()]=None
  worker_count=min(3,max(1,(os.cpu_count() or 2)//2))
  with ThreadPoolExecutor(max_workers=worker_count) as workers:
   futures=[workers.submit(compile_texture,*texture) for texture in textures.values() if texture is not None]
   try:
    for future in as_completed(futures):future.result()
   finally:
    for future in futures:future.cancel()
  for p in sorted((mod/'meshes').rglob('*.fbx')):
   # Mesh compilation also launches texture conversion for its materials.
   # Large machinery meshes need the same time budget as model export.
   rel=p.relative_to(mod/'meshes').with_suffix('').as_posix();self.log('Compiling mesh '+rel);convert('meshes/'+rel,mod/'prebuild/meshes'/rel.replace('/','_'),timeout=1200)
  self.state(nativeResourcesExecuted=executed,nativeResourcesReused=reused,nativeTexturesReusedFromBatch=shared_hits)

def retire_obsolete_resources(job,mod,analysis):
 """Keep rebuilds from publishing classes or native caches for removed assets."""
 export=json.loads((job/'export.json').read_text(encoding='utf-8'))
 mid=analysis['id']
 meshes=set(export['meshes'])
 textures=set();has_tint=False
 for name in meshes:
  sidecar=ET.parse(mod/'meshes'/(name+'.xml'))
  has_tint|=any(element.get('TintMap') for element in sidecar.iter('MaterialOverride'))
  textures.update(mod/'textures'/str(safe_relative(value))
                  for element in sidecar.iter() for key,value in element.attrib.items()
                  if key.endswith('Map') and value.startswith('auto/'))
 mesh_root=mod/'meshes'
 obsolete=[p for directory in (mesh_root,mesh_root/'wheels') for p in directory.glob(mid+'_*')
           if p.is_file() and p.relative_to(mesh_root).with_suffix('').as_posix() not in meshes]
 native_names={name.replace('/','_') for name in meshes}
 obsolete.extend(p for p in (mod/'prebuild/meshes').glob('*')
                 if p.is_file() and p.name.startswith((mid+'_','wheels_'+mid+'_')) and p.name not in native_names)
 obsolete.extend(p for p in (mod/'textures/auto').glob('*.tga') if p not in textures)
 flat={p.relative_to(mod/'textures').with_suffix('').as_posix().replace('/','_') for p in textures}
 flat|={'textures_'+name for name in flat}
 for family in ('dds','pct'):
  for p in (mod/'prebuild/textures'/family).glob('*.{}'.format(family)):
   if p.stem.startswith(('auto_','textures_auto_')) and p.stem not in flat:obsolete.append(p)
 wheel_classes=mod/'classes/wheels'
 truck=ET.parse(mod/'classes/trucks'/(mid+'.xml'))
 wheel_sets={element.get('Type') for element in truck.findall('TruckData/CompatibleWheels')}
 obsolete.extend(p for p in wheel_classes.glob(mid+'_sr_*.xml') if p.stem not in wheel_sets)
 for p in wheel_classes.glob(mid+'_fixed_wheel_*.xml'):
  if 'wheels/'+p.stem not in meshes:obsolete.append(p)
 if analysis['wheelLayout']=='fixed':
  obsolete.extend(p for p in (wheel_classes/(mid+'_wheels.xml'),
                             mod/'classes/suspensions'/(mid+'_suspensions.xml')) if p.is_file())
 addons={mid+'_'+kind for kind in analysis['attachments']}
 obsolete.extend(p for p in (mod/'classes/trucks').glob(mid+'_*.xml') if p.stem not in addons)
 preset=mod/'classes/customization_presets/customization_preset.xml'
 if preset.exists() and not has_tint:obsolete.append(preset)
 if obsolete:
  backup=job/('superseded_resources_'+uuid.uuid4().hex[:8])
  for p in obsolete:
   dest=backup/p.relative_to(mod)
   dest.parent.mkdir(parents=True,exist_ok=True)
   p.rename(dest)


def legacy_converter_install(target,mod_id):
 if not mod_id.startswith('rcauto_'):return False
 main=target/'classes/trucks'/(mod_id+'.xml')
 try:
  truck=ET.parse(main).getroot()
  physics=truck.find('PhysicsModel')
  body=truck.find('PhysicsModel/Body')
  engine=truck.find('TruckData/EngineSocket')
  ui=truck.find('GameData/UiDesc')
  return (truck.tag=='Truck' and physics.get('Mesh')==mod_id+'_body' and
          body.get('ModelFrame')=='RC_ROOT_cdt' and engine.get('Type')==mod_id+'_engines' and
          ui.get('UiDesc','').startswith('Automatic RoadCraft conversion prototype.') and
          (target/'meshes'/(mod_id+'_body.fbx')).is_file())
 except (OSError,ET.ParseError,AttributeError):
  return False


def install_result(result,destination,replace_test=False):
 if result.get('status')!='BUILD_READY_RUNTIME_UNVERIFIED':raise ValueError('Only completed native builds can be installed.')
 if result.get('localInstallSupported') is False:
  raise ValueError('This Expeditions build has compiled assets only. The local SnowRunner truck loader requires editable meshes.')
 if game_running():raise ValueError('Close SnowRunner before installation.')
 if not str(destination).strip():raise ValueError('Choose an Install folder in Settings.')
 from .archive import safe_name
 if safe_name(result['modId'])!=result['modId']:raise ValueError('Invalid mod identifier')
 source=Path(result['mod']);base=Path(destination).resolve();target=base/result['modId']
 # PC packages contain PCT textures, but the local editor also reads DDS caches.
 # Copying a package back into Media/Mods without these can trigger an in-game
 # texture rebuild, outside our isolated native-converter workspace.
 for texture in (source/'textures').rglob('*.tga'):
  flat=texture.relative_to(source/'textures').with_suffix('').as_posix().replace('/','_')
  cache=source/'prebuild/textures/dds'/(flat+'.dds')
  if not cache.is_file():
   raise ValueError('Local testing requires DDS texture caches. Rebuild this conversion before installing: '+flat)
  with cache.open('rb') as stream:
   header=stream.read(128)
  if len(header)!=128 or header[:4]!=b'DDS ':
   raise ValueError('Invalid local DDS texture cache. Rebuild this conversion: '+flat)
 if not target.resolve().is_relative_to(base):raise ValueError('Install target escapes the selected Mods folder')
 marker='.roadcraft-converter-job.json'
 owner={'job':str(Path(result['job']).resolve()),'modId':result['modId']} if result.get('job') else None
 backup=None
 legacy=False
 if target.exists() or target.is_symlink():
  if target.is_symlink() or target.is_junction() or not target.is_dir():
   raise ValueError('Install target is not a regular mod folder: '+str(target))
  try:installed_owner=json.loads((target/marker).read_text(encoding='utf-8'))
  except (OSError,ValueError):installed_owner=None
  managed=installed_owner is not None and installed_owner==owner
  if not managed and isinstance(installed_owner,dict) and installed_owner.get('modId')==result['modId']:
   previous_job=Path(installed_owner.get('job',''))
   if previous_job.is_absolute():
    try:
     previous=json.loads((previous_job/'result.json').read_text(encoding='utf-8'))
     managed=previous.get('modId')==result['modId'] and Path(previous.get('job','')).resolve()==previous_job.resolve()
    except (OSError,ValueError):
     pass
  legacy=not (target/marker).exists() and legacy_converter_install(target,result['modId'])
  if not (replace_test and owner and (managed or legacy)):
   raise ValueError('An unrelated mod already uses this folder: '+str(target))
  backups=base.parent/'ConverterTestBackups'
  if backups.resolve().parent!=base.parent:raise ValueError('Backup folder escapes the installation directory')
  backups.mkdir(exist_ok=True);backup=backups/(target.name+'_'+uuid.uuid4().hex)
 if owner:
  # Remember each destination before staging so a failed copy can be deleted
  # even if Settings later point at a different Mods folder.
  record=Path(owner['job'])/'result.json'
  if record.is_file():
   saved=json.loads(record.read_text(encoding='utf-8'))
   if saved.get('job') and Path(saved['job']).resolve()==record.parent and saved.get('modId')==result['modId']:
    roots=sorted(set(saved.get('installationRoots',[]))|{str(base)})
    saved['installationRoots']=result['installationRoots']=roots
    temp_record=record.with_name('.install_roots_'+uuid.uuid4().hex+'.tmp')
    temp_record.write_text(json.dumps(saved,indent=2),encoding='utf-8')
    temp_record.replace(record)
 target.parent.mkdir(parents=True,exist_ok=True)
 staging=base.parent/'ConverterInstallStaging'
 if staging.resolve().parent!=base.parent:raise ValueError('Staging folder escapes the installation directory')
 staging.mkdir(exist_ok=True);temp=staging/(target.name+'_'+uuid.uuid4().hex)
 # Mark staging before copying, so an interrupted or failed installation
 # remains owned and can be permanently deleted with its conversion.
 temp.mkdir()
 if owner:(temp/marker).write_text(json.dumps(owner),encoding='utf-8')
 shutil.copytree(source,temp,dirs_exist_ok=True,ignore=shutil.ignore_patterns(marker))
 for p in source.rglob('*'):
  if p.is_file() and digest(p)!=digest(temp/p.relative_to(source)):raise ValueError('Installation hash mismatch; incomplete copy preserved at '+str(temp))
 if owner:(temp/marker).write_text(json.dumps(owner),encoding='utf-8')
 if game_running():raise ValueError('SnowRunner started during installation. Close it and retry.')
 if backup is not None:
  target.rename(backup)
  if legacy:
   try:(backup/marker).write_text(json.dumps(owner),encoding='utf-8')
   except OSError:
    backup.rename(target)
    raise
 try:temp.rename(target)
 except OSError:
  if backup is not None and not target.exists():
   if legacy:(backup/marker).unlink(missing_ok=True)
   backup.rename(target)
  raise
 return target


def remove_installation(result,destination):
 """Remove only this job's managed install from the game's active Mods tree."""
 from .archive import safe_name
 if not str(destination).strip():raise ValueError('Choose an Install folder in Settings.')
 if game_running():raise ValueError('Close SnowRunner before removing installed mods.')
 mod_id=result.get('modId','')
 if not mod_id or safe_name(mod_id)!=mod_id:raise ValueError('Invalid mod identifier')
 base=Path(destination).resolve();target=base/mod_id
 if target.is_symlink() or not target.resolve().is_relative_to(base):
  raise ValueError('Install target escapes the selected Mods folder')
 if not target.exists():return None
 owner={'job':str(Path(result['job']).resolve()),'modId':mod_id}
 try:installed_owner=json.loads((target/'.roadcraft-converter-job.json').read_text(encoding='utf-8'))
 except (OSError,ValueError):installed_owner=None
 if installed_owner!=owner:
  raise ValueError('This folder belongs to another build or an unrelated mod: '+str(target))
 removed=base.parent/'ConverterRemovedMods'
 if removed.resolve().parent!=base.parent:raise ValueError('Removal folder escapes the installation directory')
 removed.mkdir(exist_ok=True)
 backup=removed/(mod_id+'_'+uuid.uuid4().hex)
 if game_running():raise ValueError('SnowRunner started during removal. Close it and retry.')
 target.rename(backup)
 return backup


def delete_build(result,workspace,destination):
 """Permanently delete one selected job and every owned installation copy."""
 if game_running():raise ValueError('Close SnowRunner before deleting conversions.')
 workspace=Path(workspace).resolve()
 job=Path(result['job'])
 if job.is_symlink() or job.is_junction():
  raise ValueError('A build folder cannot be a link or junction.')
 job=job.resolve()
 if job.parent!=workspace:
  raise ValueError('Choose a build directly inside the selected work folder.')
 if job.exists() and not job.is_dir():raise ValueError('The build path is not a folder.')
 present=job.is_dir()
 saved=json.loads((job/'result.json').read_text(encoding='utf-8')) if present else result
 if Path(saved['job']).resolve()!=job or saved['vehicle']!=result['vehicle']:
  raise ValueError('The selected result does not match its build folder.')
 roots={Path(root).resolve() for root in saved.get('installationRoots',[]) if Path(root).is_absolute()}
 if str(destination).strip():roots.add(Path(destination).resolve())
 installed=saved.get('installation',{}).get('path')
 if installed:
  target=Path(installed)
  if target.is_absolute() and target.name==saved.get('modId'):
   roots.add(target.parent.resolve())
 targets=[]
 for base in sorted(roots):
  for folder in (base,base.parent/'ConverterTestBackups',
                 base.parent/'ConverterRemovedMods',base.parent/'ConverterInstallStaging'):
   if not folder.is_dir():continue
   if folder.is_symlink() or folder.is_junction():
    raise ValueError('An installation storage folder cannot be a link or junction.')
   for candidate in folder.iterdir():
    if not candidate.is_dir():continue
    marker=candidate/'.roadcraft-converter-job.json'
    if not marker.is_file():continue
    try:owner=json.loads(marker.read_text(encoding='utf-8'))
    except (OSError,ValueError):continue
    if Path(owner.get('job','')).resolve()!=job:continue
    if saved.get('modId') and owner.get('modId')!=saved['modId']:
     raise ValueError('An installation has conflicting ownership metadata.')
    if candidate.is_symlink() or candidate.is_junction() or candidate.resolve().parent!=folder.resolve():
     raise ValueError('An installation escapes its storage folder.')
    targets.append(candidate.resolve())
 targets=list(dict.fromkeys(targets))
 # Preflight every descendant before deleting any part of the conversion.
 for target in [*targets,*([job] if present else [])]:
  for current,directories,files in os.walk(target,followlinks=False):
   for name in [*directories,*files]:
    child=Path(current)/name
    if child.is_symlink() or child.is_junction():
     raise ValueError('Generated output contains a link or junction: '+str(child))
    if not child.resolve().is_relative_to(target):
     raise ValueError('Generated output escapes its conversion folder.')
 if game_running():raise ValueError('SnowRunner started during deletion. Close it and retry.')
 for target in targets:
  shutil.rmtree(target)
 if present:
  result_file=job/'result.json'
  for child in job.iterdir():
   if child==result_file:continue
   if child.is_dir():shutil.rmtree(child)
   else:child.unlink()
  result_file.unlink()
  job.rmdir()
 return [str(target) for target in [*targets,*([job] if present else [])]]
