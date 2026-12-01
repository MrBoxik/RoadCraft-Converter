import importlib.util,io,json,os,sys,tempfile,threading,unittest,zipfile,struct,zlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from rc_converter.bro import loads,BroError
from rc_converter.archive import safe_relative,Archives
HAS_ROADCRAFT_MESH_READER = importlib.util.find_spec('rc_converter.geometry') is not None
if HAS_ROADCRAFT_MESH_READER:
 from rc_converter.geometry import Reader,LayoutError
from rc_converter.runtime import Runner,Cancelled,default_workspace
from rc_converter.package import pack,validate,digest
from rc_converter.pipeline import Pipeline,install_result,remove_installation,delete_build
from rc_converter.analyze import analyze
from rc_converter.pct_stream import boundaries,write_pct,verify_entry

PCT=struct.pack('<HI',0xf0,10)+b'TCIP'+struct.pack('<HI',0x107,24)+struct.pack('<II',0,16)+struct.pack('<HI',0xff,46)+b'texture_mip_data'+struct.pack('<HI',0xffff,52)

class BroTests(unittest.TestCase):
 def test_nested(self):
  v=loads('tpl="test" //comment\na={b=[1,-2.5,True,{c="hi"}], empty={}}')
  self.assertEqual(v,{'tpl':'test','a':{'b':[1,-2.5,True,{'c':'hi'}],'empty':{}}})
 def test_no_code_execution(self):
  with self.assertRaises(BroError):loads('x=__import__("os").system("x")')
 def test_truncated_list(self):
  with self.assertRaises(BroError):loads('x=[1,2')
 def test_truncated_mapping(self):
  with self.assertRaises(BroError):loads('x={a=3')
 def test_scientific_and_unicode(self):self.assertEqual(loads('x=1e-3 y="český"'),{'x':.001,'y':'český'})

class ResourceTests(unittest.TestCase):
 def test_saved_tracked_jobs_cannot_reenable_wheel_approximation(self):
  class Source:
   def read(self,key):return b'towing={isCaterpillars=True} truckSettings={wheelSlots=[]}'
  with tempfile.TemporaryDirectory() as folder,self.assertRaisesRegex(ValueError,'Tracked vehicles are excluded'):
   analyze(Source(),{'entry':'track.bro'},folder,lambda s:None,lambda:None,experimental_tracks=True)

 def test_legacy_recipes_cannot_bypass_current_shared_adapters(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);assets=root/'assets';(assets/'recipes').mkdir(parents=True)
   (assets/'recipes/index.json').write_text(json.dumps({'truck':{'archive':'old.zip'}}))
   # Isolate routing from the native tools' ASCII work-path requirement.
   pipe=object.__new__(Pipeline);pipe.workspace=root/'work';pipe.workspace.mkdir();pipe.runner=Runner()
   with patch.object(pipe,'automatic',return_value=({'id':'rcauto_truck','wheelLayout':'uniform'},root/'mod')) as automatic:
    result=pipe.convert({'id':'truck','errors':[]},compile_native=False)
   automatic.assert_called_once()
   self.assertEqual(result['status'],'SOURCE_READY')

 def test_catalog_excludes_tracked_but_keeps_wheeled_entries(self):
  a=object.__new__(Archives)
  a.entries={'designer_wizard/trucks/tracks.bro':None,'designer_wizard/trucks/wheels.bro':None}
  a.vehicle_row=lambda key:{'id':Path(key).stem,'wheelLayout':'tracked' if 'tracks.' in key else 'uniform'}
  self.assertEqual([row['id'] for row in a._catalog(lambda:None)],['wheels'])

 def test_traversal_blocked(self):
  for p in ['../x','/tmp/x','C:/x','a\\..\\x','x\0y']:
   with self.subTest(path=p),self.assertRaises(ValueError):safe_relative(p)
 def test_normal_relative(self):self.assertEqual(str(safe_relative('textures/a.tga')),'textures/a.tga')
 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_reader_bounds(self):
  with self.assertRaises(LayoutError):Reader(b'\0',0).take('I')
 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_unknown_variant(self):
  with self.assertRaises(LayoutError):Reader(b'\x63\0\0\0',0).value()
 def test_cancel_before_child(self):
  e=threading.Event();e.set()
  with self.assertRaises(Cancelled):Runner(e).check()
 def test_cancel_running_child(self):
  with tempfile.TemporaryDirectory() as t:
   event=threading.Event();timer=threading.Timer(.4,event.set);timer.start()
   try:
    with self.assertRaises(Cancelled):Runner(event).run([sys.executable,'-c','import time; time.sleep(30)'],Path(t)/'child.log',timeout=5)
   finally:timer.cancel()
 def test_archive_conflicts_refused(self):
  with tempfile.TemporaryDirectory() as t:
   for n,b in [('a',b'one'),('b',b'two')]:
    with zipfile.ZipFile(Path(t)/(n+'.pak'),'w') as z:z.writestr('a.tpl',b)
   a=Archives(t)
   with self.assertRaises(ValueError):a.read('a.tpl')

class PackageTests(unittest.TestCase):
 def test_failed_install_staging_is_owned_and_deletable(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);job=root/'work/job';job.mkdir(parents=True)
   self.fixture(job/'mod')
   result={'vehicle':'truck','status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(job/'mod'),'job':str(job)}
   (job/'result.json').write_text(json.dumps(result))
   with patch('rc_converter.pipeline.game_running',return_value=False):
    with patch('rc_converter.pipeline.shutil.copytree',side_effect=OSError('copy interrupted')),self.assertRaises(OSError):
     install_result(result,root/'Media/Mods')
    staging=root/'Media/ConverterInstallStaging'
    self.assertEqual(len(list(staging.glob('*/.roadcraft-converter-job.json'))),1)
    delete_build(result,job.parent,root/'Media/Mods')
    self.assertEqual(list(staging.iterdir()),[])

 def test_delete_owned_install_when_job_was_already_removed(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);job=root/'work/old_job';mods=root/'Media/Mods';target=mods/'test';target.mkdir(parents=True)
   result={'job':str(job),'vehicle':'truck','modId':'test'}
   (target/'.roadcraft-converter-job.json').write_text(json.dumps({'job':str(job),'modId':'test'}))
   with patch('rc_converter.pipeline.game_running',return_value=False):
    self.assertEqual(delete_build(result,job.parent,mods),[str(target.resolve())])
   self.assertFalse(target.exists())

 def test_delete_build_removes_job_packages_and_all_owned_install_copies(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);work=root/'work';job=work/'selected';job.mkdir(parents=True)
   self.fixture(job/'mod');mods=root/'Media/Mods'
   result={'vehicle':'truck','status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(job/'mod'),'job':str(job)}
   (job/'result.json').write_text(json.dumps(result));(job/'package.zip').write_bytes(b'archive')
   with patch('rc_converter.pipeline.game_running',return_value=False):
    install_result(result,mods)
    install_result(result,mods,replace_test=True)
    remove_installation(result,mods)
    other=mods/'unrelated';other.mkdir();(other/'keep').write_text('keep')
    removed=delete_build(result,work,mods)
    self.assertFalse(job.exists())
    self.assertTrue((other/'keep').exists())
    self.assertEqual(len(removed),3)
    for name in ('ConverterTestBackups','ConverterRemovedMods'):
     self.assertEqual(list((mods.parent/name).iterdir()),[])
    self.assertEqual(delete_build(result,work,mods),[])

 def test_delete_build_finds_previous_custom_install_directories(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);job=root/'work/job';job.mkdir(parents=True)
   self.fixture(job/'mod')
   result={'vehicle':'truck','status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(job/'mod'),'job':str(job)}
   (job/'result.json').write_text(json.dumps(result))
   old=root/'first-install';current=root/'second-install'
   with patch('rc_converter.pipeline.game_running',return_value=False):
    install_result(result,old)
    install_result(result,current)
    self.assertEqual(len(delete_build(result,job.parent,current)),3)
   self.assertFalse((old/'test').exists())
   self.assertFalse((current/'test').exists())

 def test_delete_build_refuses_uncontained_job_and_running_game(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);job=root/'unrelated';job.mkdir();(job/'keep').write_text('keep')
   result={'vehicle':'truck','job':str(job)}
   with patch('rc_converter.pipeline.game_running',return_value=False),self.assertRaises(ValueError):
    delete_build(result,root/'work',root/'mods')
   self.assertTrue((job/'keep').exists())
   with patch('rc_converter.pipeline.game_running',return_value=True),self.assertRaises(ValueError):
    delete_build(result,root,root/'mods')

 def test_delete_build_failure_keeps_result_for_retry(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);job=root/'job';job.mkdir();(job/'locked').mkdir()
   result={'vehicle':'truck','status':'FAILED','job':str(job)}
   (job/'result.json').write_text(json.dumps(result))
   with patch('rc_converter.pipeline.game_running',return_value=False):
    with patch('rc_converter.pipeline.shutil.rmtree',side_effect=PermissionError('locked')),self.assertRaises(PermissionError):
     delete_build(result,root,root/'mods')
    self.assertTrue((job/'result.json').exists())
    delete_build(result,root,root/'mods')
    self.assertFalse(job.exists())

 def fixture(self,path):
  for name,data in [('classes/trucks/test.xml',b'<Truck/>'),('prebuild/meshes/body',b'native'),('prebuild/textures/pct/t.pct',PCT),('ui/textures/icon.png',b'picture')]:
   p=path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
 def test_pack_exact_bytes(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t)/'mod';self.fixture(mod);out=Path(t)/'test_pc.zip'
   (mod/'meshes').mkdir();(mod/'meshes/body.xml').write_bytes(b'<CombineXMesh Type="Truck"/>')
   (mod/'meshes/body.fbx').write_bytes(b'editable mesh')
   report=pack(mod,'test',out)
   self.assertEqual(report['sha256'],digest(out))
   with zipfile.ZipFile(out) as z:
    self.assertEqual(set(z.namelist()),{'test.pak','pc.pak'})
    with zipfile.ZipFile(io.BytesIO(z.read('test.pak'))) as common:
     self.assertEqual(common.read('classes/trucks/test.xml'),b'<Truck/>')
     self.assertEqual(common.read('meshes/body.xml'),b'<CombineXMesh Type="Truck"/>')
     self.assertNotIn('meshes/body.fbx',common.namelist())
    with zipfile.ZipFile(io.BytesIO(z.read('pc.pak'))) as pc:self.assertEqual(pc.read('prebuild/textures/pct/t.pct'),PCT)
 def test_named_default_tire_must_exist_in_its_wheel_set(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t)/'mod';self.fixture(mod)
   (mod/'classes/trucks/test.xml').write_text(
      '<Truck><TruckData><Wheels DefaultWheelType="test_wheels" DefaultTire="wrong" '
      'DefaultRim="original_rim"/></TruckData></Truck>')
   wheel_file=mod/'classes/wheels/test_wheels.xml'
   wheel_file.parent.mkdir()
   wheel_file.write_text('<TruckWheels><TruckTires><TruckTire Name="original_tire"/></TruckTires>'
                         '<TruckRims><TruckRim Name="original_rim"/></TruckRims></TruckWheels>')
   with self.assertRaisesRegex(ValueError,'Missing DefaultTire wrong'):
    validate(mod,'test',compiled=True)

 def test_batch_texture_cache_reuses_only_verified_outputs(self):
  workspace=default_workspace()
  workspace.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=workspace) as folder:
   root=Path(folder)
   exe=root/'compiler.exe'
   exe.write_bytes(b'compiler')
   for name in ('gfx','boot','initial','shader'):(root/(name+'.pak')).touch()
   pipe=Pipeline(None,root,root/'work')
   def compile_texture(args,*unused,**kwargs):
    Path(args[-1]).write_bytes(b'native texture '+str(args[-1]).rsplit('.',1)[-1].encode())
    return ''
   with patch('rc_converter.pipeline.game_running',return_value=False), \
        patch('rc_converter.pipeline.snowrunner_layout',return_value=(exe,root)), \
        patch.object(pipe.runner,'run',side_effect=compile_texture):
    for name,executed,shared in [('first',4,0),('second',0,4),('third',1,3)]:
     pipe.job=pipe.workspace/name
     pipe.result={}
     mod=pipe.job/'mod'
     folder=mod/'textures/auto'
     folder.mkdir(parents=True)
     for texture in ('body','wheel'):(folder/(texture+'.tga')).write_bytes(texture.encode())
     pipe.compile(mod)
     self.assertEqual(pipe.result['nativeResourcesExecuted'],executed)
     self.assertEqual(pipe.result['nativeTexturesReusedFromBatch'],shared)
     if name=='second':(mod/'prebuild/textures/pct/auto_body.pct').write_bytes(b'damaged')

 def test_no_package_overwrite(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t)/'mod';self.fixture(mod);out=Path(t)/'test.zip';out.write_bytes(b'preserve')
   with self.assertRaises(FileExistsError):pack(mod,'test',out)
   self.assertEqual(out.read_bytes(),b'preserve')
 def test_missing_resource_rejected(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t);self.fixture(mod);p=mod/'meshes/body.xml';p.parent.mkdir();p.write_text('<CombineXMesh><Material AlbedoMap="missing.tga"/></CombineXMesh>')
   with self.assertRaises(ValueError):validate(mod,'test',False)
 def test_missing_native_frame_rejected(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t);self.fixture(mod);(mod/'classes/trucks/test.xml').write_text('<Truck><PhysicsModel Mesh="body"><Body ModelFrame="MissingRoot"/></PhysicsModel></Truck>')
   with self.assertRaisesRegex(ValueError,'Missing native frame'):validate(mod,'test',True)
 def test_install_refuses_overwrite(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t)/'source';self.fixture(mod);dest=Path(t)/'mods';(dest/'test').mkdir(parents=True);(dest/'test/keep').write_bytes(b'keep')
   result={'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(mod)}
   with patch('rc_converter.pipeline.game_running',return_value=False),self.assertRaises(ValueError):install_result(result,dest)
   self.assertEqual((dest/'test/keep').read_bytes(),b'keep')
 def test_native_ik_chain_members_checked_before_trailing_elements(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t);self.fixture(mod);(mod/'classes/trucks/test.xml').write_text('<Truck><PhysicsModel Mesh="body"/><ControlledIK><Chain ModelFrames="missing_a,missing_b"/></ControlledIK><GameData/></Truck>')
   with self.assertRaisesRegex(ValueError,'Missing native frame missing_a'):validate(mod,'test',True)
 def test_verified_install(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t)/'source';self.fixture(mod);result={'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(mod)}
   with patch('rc_converter.pipeline.game_running',return_value=False):target=install_result(result,Path(t)/'mods')
   self.assertEqual(digest(target/'classes/trucks/test.xml'),digest(mod/'classes/trucks/test.xml'))
 def test_local_install_requires_dds_in_addition_to_pc_package_textures(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t)/'source';self.fixture(mod);dest=Path(t)/'mods'
   texture=mod/'textures/auto/body.tga';texture.parent.mkdir(parents=True);texture.write_bytes(b'source texture')
   result={'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(mod)}
   with patch('rc_converter.pipeline.game_running',return_value=False):
    with self.assertRaisesRegex(ValueError,'requires DDS'):install_result(result,dest)
    self.assertFalse(dest.exists())
    cache=mod/'prebuild/textures/dds/auto_body.dds';cache.parent.mkdir(parents=True);cache.write_bytes(b'broken')
    with self.assertRaisesRegex(ValueError,'Invalid local DDS'):install_result(result,dest)
    self.assertFalse(dest.exists())
    cache.write_bytes(b'DDS '+bytes(124))
    target=install_result(result,dest)
    self.assertEqual((target/'prebuild/textures/dds/auto_body.dds').read_bytes(),cache.read_bytes())
 def test_upgrade_recognized_legacy_install_keeps_owned_backup(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);mod=root/'source';self.fixture(mod);mods=root/'Mods'
   name='rcauto_example';target=mods/name;classes=target/'classes/trucks'
   classes.mkdir(parents=True);(target/'meshes').mkdir()
   (classes/(name+'.xml')).write_text(
    '<Truck><TruckData><EngineSocket Type="rcauto_example_engines"/></TruckData>'
    '<PhysicsModel Mesh="rcauto_example_body"><Body ModelFrame="RC_ROOT_cdt"/></PhysicsModel>'
    '<GameData><UiDesc UiDesc="Automatic RoadCraft conversion prototype."/></GameData></Truck>')
   (target/'meshes'/(name+'_body.fbx')).write_bytes(b'old mesh')
   job=root/'job'
   result={'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':name,'mod':str(mod),'job':str(job)}
   with patch('rc_converter.pipeline.game_running',return_value=False):
    install_result(result,mods,replace_test=True)
   backup,=(root/'ConverterTestBackups').iterdir()
   self.assertEqual((backup/'meshes'/(name+'_body.fbx')).read_bytes(),b'old mesh')
   self.assertEqual(json.loads((backup/'.roadcraft-converter-job.json').read_text())['job'],str(job))
   self.assertTrue((target/'classes/trucks/test.xml').exists())
 def test_test_reinstall_backs_up_only_the_same_jobs_install(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);mod=root/'source';self.fixture(mod);mods=root/'Mods'
   result={'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(mod),'job':str(root/'job')}
   with patch('rc_converter.pipeline.game_running',return_value=False):
    target=install_result(result,mods,replace_test=True)
    updated=b'<Truck FuelCapacity="123"/>';relative='classes/trucks/test.xml';(mod/relative).write_bytes(updated)
    with self.assertRaises(ValueError):install_result(dict(result,job=str(root/'another-job')),mods,replace_test=True)
    self.assertEqual((target/relative).read_bytes(),b'<Truck/>')
    self.assertEqual(install_result(result,mods,replace_test=True),target)
   self.assertEqual((target/relative).read_bytes(),updated)
   self.assertEqual(next((root/'ConverterTestBackups').glob('test_*')).joinpath(relative).read_bytes(),b'<Truck/>')
 def test_failed_build_cannot_install(self):
  with self.assertRaises(ValueError):install_result({'status':'FAILED'},'.')
 def test_remove_managed_install_keeps_build_and_protects_other_jobs(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);mod=root/'source';self.fixture(mod);mods=root/'Mods'
   result={'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'test','mod':str(mod),'job':str(root/'job')}
   with patch('rc_converter.pipeline.game_running',return_value=False):
    target=install_result(result,mods)
    with self.assertRaises(ValueError):remove_installation(dict(result,job=str(root/'other')),mods)
    self.assertTrue(target.exists())
    backup=remove_installation(result,mods)
    self.assertFalse(target.exists())
    self.assertTrue((backup/'classes/trucks/test.xml').exists())
    self.assertTrue((mod/'classes/trucks/test.xml').exists())
    self.assertIsNone(remove_installation(result,mods))
   with patch('rc_converter.pipeline.game_running',return_value=True):
    with self.assertRaises(ValueError):remove_installation(result,mods)
 def test_install_identifier_traversal_rejected(self):
  with patch('rc_converter.pipeline.game_running',return_value=False),self.assertRaises(ValueError):install_result({'status':'BUILD_READY_RUNTIME_UNVERIFIED','modId':'../escape','mod':'.'},'.')
 def test_pct_restart_points(self):
  self.assertEqual(boundaries(PCT),[30,46])
  with tempfile.TemporaryDirectory() as t:
   src=Path(t)/'a.pct';src.write_bytes(PCT);out=Path(t)/'a.pak'
   with zipfile.ZipFile(out,'w') as z:write_pct(z,src,'a.pct')
   raw=out.read_bytes()
   with zipfile.ZipFile(out) as z:
    info=z.getinfo('a.pct');self.assertEqual(z.read(info),PCT);self.assertEqual(struct.unpack_from('<H',info.extra)[0],0xf002)
    n,x=struct.unpack_from('<HH',raw,26);self.assertEqual(x,0);at=30+n;points=struct.unpack('<4Q',info.extra[4:]);previous_plain=previous_compressed=0
    for plain,compressed in zip(points[::2],points[1::2]):
     decoded=zlib.decompressobj(-15).decompress(raw[at+previous_compressed:at+compressed]);self.assertEqual(decoded,PCT[previous_plain:plain]);previous_plain,previous_compressed=plain,compressed
 def test_invalid_pct_rejected(self):
  with self.assertRaises(ValueError):boundaries(b'not a PCT')

 def test_pct_stream_table_after_zip64_offset(self):
  with tempfile.TemporaryDirectory() as t, patch.object(zipfile,'ZIP64_LIMIT',100):
   src=Path(t)/'a.pct';src.write_bytes(PCT);out=Path(t)/'collection.pak'
   with zipfile.ZipFile(out,'w') as z:
    z.writestr('padding',bytes(120));write_pct(z,src,'a.pct')
   with zipfile.ZipFile(out) as z:
    info=z.getinfo('a.pct')
    self.assertGreater(info.header_offset,zipfile.ZIP64_LIMIT)
    verify_entry(z,info,z.read(info))

if __name__=='__main__':unittest.main()
