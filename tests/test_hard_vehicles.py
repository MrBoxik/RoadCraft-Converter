import importlib.util,json,math,sys,tempfile,unittest
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from rc_converter.capabilities import wheel_layout,merged
from rc_converter.native_cache import NativeCache
from rc_converter.attachments import discover,recover_anchors
from rc_converter.attachment_xml import configure_attachments,configure_pump
from rc_converter.lighting import islands,recover
HAS_ROADCRAFT_MESH_READER = importlib.util.find_spec('rc_converter.geometry') is not None
if HAS_ROADCRAFT_MESH_READER:
 from rc_converter.geometry import node_transforms,packed_uv_scale,uv_binding,valid_skin_binding
from rc_converter.driving import driver_pose,recover_winch_points,suspension_tuning,wheel_suspension_tuning,fixed_wheel_setup,native_wheel_torques,water_intake
from rc_converter.equipment import recover_pump,recover_rotators,recover_visual_ik
from rc_converter.textures import albedo_alpha,read_mip,texture_name,source_paint_mask
from rc_converter.paint import prepare_paint
from rc_converter.configure import rename_template
from rc_converter.cameras import configure_cockpit,configure_garage
from rc_converter.machinery import add_grapple
from PIL import Image
from rc_converter.chassis import recover_chassis,recover_linked_rear,exhaust_locators
from rc_converter.tracks import recover_tracks
from rc_converter.dump_bed import configure_dump_bed,limit_lift_for_tyres
import xml.etree.ElementTree as E
spec=importlib.util.spec_from_file_location('partition',ROOT/'assets/face_partition.py');partition=importlib.util.module_from_spec(spec);spec.loader.exec_module(partition)

def descriptor():
 return {'wheelPool':{'single':{'scale':.6,'wheel':{'__type':'WheelSingle'}},'dual':{'scale':.6,'wheel':{'__type':'WheelDual'}}},'truckSettings':{'wheelSlots':[{'geomName':'fl','editableWheel':'single'},{'geomName':'fr','editableWheel':'single'},{'geomName':'rl','editableWheel':'dual','isRear':True},{'geomName':'rr','editableWheel':'dual','isRear':True}]}}

class MixedWheelTests(unittest.TestCase):
 def test_front_rear_duals(self):
  result=wheel_layout(descriptor());self.assertTrue(result['supported']);self.assertEqual(result['groups'],[[0,1],[2,3]])
 def test_interleaved_layout_uses_fixed_original_groups(self):
  b=descriptor();b['truckSettings']['wheelSlots'][0]['editableWheel']='dual'
  layout=wheel_layout(b)
  self.assertEqual(layout['kind'],'fixed')
  self.assertEqual(layout['groups'],[[0,2,3],[1]])

 def test_three_contact_drum_is_excluded(self):
  b=descriptor();b['truckSettings']['wheelSlots'].pop(0)
  b['asphaltRollerSettings']={'isEnabled':True}
  layout=wheel_layout(b)
  self.assertFalse(layout['supported'])
  self.assertEqual(layout['kind'],'roller')
 def test_source_track_flag_overrides_ordinary_names(self):
  b=descriptor();b['towing']={'isCaterpillars':True};self.assertEqual(wheel_layout(b)['kind'],'tracked')
 def test_two_contact_layout_distinguishes_full_width_drums(self):
  b=descriptor();b['truckSettings']['wheelSlots']=b['truckSettings']['wheelSlots'][::2]
  self.assertEqual(wheel_layout(b)['kind'],'no-chassis')
  for entry in b['wheelPool'].values():entry['wheel']['truckWheel']={'width':4}
  self.assertEqual(wheel_layout(b)['kind'],'roller')
 def test_stationary_crane_is_a_map_model(self):
  b=descriptor();b['craneSettings']={'isEnabled':True,'isTowerCrane':True}
  self.assertEqual(wheel_layout(b)['kind'],'map-model')
 def test_pool_overrides_preserve_template_and_other_properties(self):
  result=merged({'tpl':'wheel','truckWheel':{'mass':100,'width':.6}},{'truckWheel':{'mass':250}});self.assertEqual(result,{'tpl':'wheel','truckWheel':{'mass':250,'width':.6}})

class CacheTests(unittest.TestCase):
 def test_template_rename_does_not_rewrite_inserted_vehicle_id(self):
  result=rename_template('rc_wayfarer_engine wayfarer_rim Wayfarer','wayfarer',
                         'rcauto_wayfarer_st7050','Wayfarer ST7050')
  self.assertEqual(result,'rcauto_wayfarer_st7050_engine rcauto_wayfarer_st7050_rim Wayfarer ST7050')
 def test_input_and_output_hashes_are_checked(self):
  with tempfile.TemporaryDirectory() as t:
   t=Path(t);src=t/'source';dst=t/'native';src.write_bytes(b'input');dst.write_bytes(b'output');cache=NativeCache(t/'cache.json',{'version':'one'});key=cache.key([src],[]);cache.remember(key,dst);self.assertTrue(cache.hit(key,dst));dst.write_bytes(b'tampered');self.assertFalse(cache.hit(key,dst));src.write_bytes(b'changed');self.assertNotEqual(key,cache.key([src],[]))
 def test_xml_and_compiler_change_invalidate_cache(self):
  with tempfile.TemporaryDirectory() as t:
   t=Path(t);fbx=t/'a.fbx';xml=t/'a.xml';fbx.write_bytes(b'fbx');xml.write_bytes(b'one');a=NativeCache(t/'cache.json','compiler1');key=a.key([fbx,xml],[]);xml.write_bytes(b'two');self.assertNotEqual(key,a.key([fbx,xml],[]));b=NativeCache(t/'cache.json','compiler2');self.assertNotEqual(a.key([fbx,xml],[]),b.key([fbx,xml],[]))

class CameraAndMaterialTests(unittest.TestCase):
 def test_garage_uses_geometry_and_stock_camera_names(self):
  wheels=[{'pos':[x,.7,z],'radius':.7} for x in (-4,3) for z in (-1,1)]
  analysis={'bounds':[[-6,.3,-1.2],[5,3,1.2]],'wheels':wheels,
            'attachments':{'crane':{'origin':[-3,2,0]}}}
  game=E.Element('GameData')
  configure_garage(game,analysis,[3,2.7,.6])
  cameras={el.get('Name'):el for el in game.findall('CustomizationCameras/CameraPos')}
  self.assertTrue({'default','wheels','roof','rear','hoods','side_l','side_r','addon_1','addon_2'}<=cameras.keys())
  def x(name,attr='InterestPosition'):return float(cameras[name].get(attr).strip('()').split(';')[0])
  self.assertAlmostEqual(x('addon_2'),-3)
  self.assertAlmostEqual(x('wheels'),3)
  self.assertGreater(x('default','Position'),5)

 def test_cockpit_preserves_source_eye_offset_and_scan_limits(self):
  camera=E.Element('Cockpit')
  configure_cockpit(camera,np.eye(4),np.array([3,2,1]),{'cockpitCameraPreset':{
   'eyeOffset':{'z':.13,'y':.05},'rotationLimitsY':{'x':-120,'y':150}}})
  self.assertEqual(camera.get('ViewPos'),'(3.13000000;2.05000000;1.00000000)')
  self.assertEqual(camera.get('ViewDir'),'(1.00000000;0.00000000;0.00000000)')
  self.assertTrue(camera.get('LimitsHor').startswith('(-2.094'))

 def test_alpha_maps_require_a_matching_material_role(self):
  img=Image.new('RGBA',(2,1))
  img.putdata([(40,40,40,0),(75,75,75,255)])
  self.assertEqual(albedo_alpha('cab_body',img,[]),('d',{}))
  self.assertEqual(albedo_alpha('radiator_grille',img,[]),('d_a',{'AlphaKill':'true'}))
  self.assertEqual(albedo_alpha('decals_02',img,[])[1]['Blending'],'alpha')
  self.assertEqual(np.asarray(img.getchannel('A')).flatten().tolist(),[0,255])
  self.assertEqual(albedo_alpha('cab_glass',img,[])[1]['Blending'],'alpha')
  self.assertEqual(np.asarray(img.getchannel('A')).flatten().tolist(),[0,87])

 def test_interlocked_hinge_and_slide_recover_as_deployable_legs(self):
  paths=['|chassis','|chassis|BoneLeg_A_cdt','|chassis|BoneLeg_A_cdt|BoneLeg_B_cdt']
  matrices=np.array([np.eye(4) for _ in paths])
  matrices[1,3,:3]=[1,.7,0]
  matrices[2,3,:3]=[1,1.5,.02]
  controls=[{'constraintName':'Leg_lock_open','maxPosition':.25},
            {'constraintName':'Leg_Hinge','isAngular':True,'maxAngle':130},
            {'constraintName':'Leg_lock_closed','maxPosition':.25},
            {'constraintName':'Leg_Prismatic','maxPosition':.2}]
  bro={'anchorsSettings':{'isEnabled':True,'anchors':[{'anchorConstraints':controls}]}}
  defs,anchors,roots=recover_anchors(bro,{'paths':paths,'rows':[]},{'matrices':matrices},
                                    [{'pos':[0,.7,0],'radius':.7}],'RC_ROOT_cdt',[])
  self.assertEqual(roots,[1,2])
  self.assertEqual(defs[1]['parent'],defs[0]['name'])
  self.assertEqual(anchors[0]['deploy']['type'],'Hinge')
  self.assertGreater(anchors[0]['drop'],0)


class PartitionTests(unittest.TestCase):
 def test_no_triangles_duplicated_or_lost(self):
  row={'key':'a','node':0};faces=np.array([[0,1,2],[3,4,5],[6,7,8]]);data={'a_faces':faces,'a_xyz':np.zeros((9,3)),'a_bones':np.array([[i//3] for i in range(9)]),'a_weights':np.full((9,1),255)};result=partition.face_families(row,data,{'crane':{'sourceIndices':[1]},'cargo':{'sourceIndices':[2]}})
  self.assertEqual({k:len(v) for k,v in result.items()},{'crane':1,'cargo':1,'body':1});self.assertEqual(len({tuple(f) for v in result.values() for f in v}),3)
 def test_camera_shell_is_not_a_chassis_collider(self):
  self.assertFalse(partition.eligible({'path':'root|body|cam_cdt'},[]))
  self.assertTrue(partition.eligible({'path':'root|body|cdt_BoneCabin_1'},[]))

 def test_preview_duplicates_are_hidden_by_exact_node(self):
  self.assertFalse(partition.eligible({'path':'root|leg_truck|mesh'},['leg_truck']));self.assertTrue(partition.eligible({'path':'root|leg_truck_extra|mesh'},['leg_truck']))
 def test_rigid_bed_visual_can_be_weighted_to_chassis(self):
  # Alces sideboards are skinned to the chassis, not their cargo-slot pivot.
  row={'key':'bed','node':7};faces=np.array([[0,1,2]]);data={'bed_faces':faces,'bed_xyz':np.zeros((3,3)),'bed_bones':np.zeros((3,1),dtype=int),'bed_weights':np.full((3,1),255)}
  result=partition.face_families(row,data,{'cargo':{'sourceIndices':[9],'visualNodes':[7]}})
  self.assertEqual(len(result['cargo']),1);self.assertEqual(len(result['body']),0)
 def test_explicit_bed_owner_does_not_steal_unrelated_chassis_faces(self):
  row={'key':'cab','node':8};faces=np.array([[0,1,2]]);data={'cab_faces':faces,'cab_xyz':np.zeros((3,3)),'cab_bones':np.zeros((3,1),dtype=int),'cab_weights':np.full((3,1),255)}
  result=partition.face_families(row,data,{'cargo':{'sourceIndices':[9],'visualNodes':[7]}})
  self.assertEqual(len(result['cargo']),0);self.assertEqual(len(result['body']),1)

def attachment_fixture():
 names=['Body','Tower','Boom','Ext','LinkA','LinkB','BoneLeg_L_A_cdt','BoneLeg_L_B_cdt','BoneLeg_L_C_cdt','Cargo','wheel0','wheel1','wheel2','wheel3'];paths=['root|Body']+['root|Body|'+n for n in names[1:]];paths[2]=paths[1]+'|Boom';paths[3]=paths[2]+'|Ext';paths[4]=paths[1]+'|LinkA';paths[5]=paths[4]+'|LinkB';paths[7]=paths[6]+'|BoneLeg_L_B_cdt';paths[8]=paths[7]+'|BoneLeg_L_C_cdt';mat=np.repeat(np.eye(4)[None],len(paths),axis=0)
 for i,p in {1:[0,1.5,-1],2:[0,2,0],3:[0,2,3],4:[0,1.6,-.8],5:[0,2,.5],6:[1.5,1,0],7:[1.5,.4,0],8:[1.5,.2,0],9:[0,1.2,-1]}.items():mat[i,3,:3]=p
 bro={'craneSettings':{'isEnabled':True,'propCraneIK':{'bodyNames':['Body','Tower','Boom','Ext']},'winchSettings':{'winchSource':{'bodyName':'Ext'}}},'ikSettings':{'chains':{'lift':{'ikChainBodies':['Tower','LinkA','LinkB'],'ikConstraints':[{'vAxis':[1,0,0]},{'type':'PRISMATIC','vAxis':[0,0,1]}],'effectors':[{'bodyPhysName':'Boom','bodyIKName':'LinkB'}]}}},'anchorsSettings':{'anchors':[{'anchorConstraints':[{'constraintName':'Leg_L_A','maxPosition':1},{'constraintName':'Leg_L_B','maxPosition':.6}]}]},'cargoSettings':{'isEnabled':True,'firstCargoSlotBone':'Cargo'},'cargoConstraint':{'constraintBone':'Body','internalConstraintAreaSize':{'x':2.5,'y':4,'z':6.8},'internalConstraintAreaOffset':{'x':-1.25,'y':.8,'z':-3.4}}};wheels=[{'frame':i,'pos':[0,.6,1],'radius':.6} for i in range(10,14)]
 return bro,{'paths':paths,'rows':[]},{'matrices':mat},wheels

class AttachmentTests(unittest.TestCase):
 def test_folded_logging_elbow_can_straighten_in_either_direction(self):
  for offset in (-.4,.4):
   with self.subTest(offset=offset):
    b,r,d,w=attachment_fixture();settings=b.pop('craneSettings')['propCraneIK']
    settings['bodyNames'].append('Last');b['logCraneSettings']={'isEnabled':True,'propLogCraneIK':settings}
    r['paths'].append(r['paths'][3]+'|Last');last=np.eye(4);last[3,:3]=[0,2+offset,.5]
    d['matrices']=np.concatenate([d['matrices'],last[None]])
    attachments,_,_=discover(b,r,d,w)
    elbow=next(part for part in attachments['crane']['definitions'] if part.get('role')=='knuckle')
    self.assertGreater(abs(elbow['straightenAngle']),160)
    self.assertLessEqual(elbow['limits'][0],elbow['straightenAngle'])
    self.assertGreaterEqual(elbow['limits'][1],elbow['straightenAngle'])
    with tempfile.TemporaryDirectory() as folder:
     configure_attachments({'id':'test','mass':18000,'attachments':attachments},E.fromstring('<Truck><GameData/></Truck>'),Path(folder))
     joint=E.parse(Path(folder)/'classes/trucks/test_crane.xml').find(".//Constraint[@Name='RC_CRANE_2']")
     self.assertLessEqual(float(joint.get('MinLimit')),elbow['straightenAngle'])
     self.assertGreaterEqual(float(joint.get('MaxLimit')),elbow['straightenAngle'])

 def test_logging_fold_arm_is_not_a_slider_when_solver_allows_sliding(self):
  b,r,d,w=attachment_fixture()
  settings=b.pop('craneSettings')['propCraneIK']
  settings['ikSystem']={'maxPrismaticConstraintVelocity':2,'maxHingeConstraintVelocityInDegPerSecond':30}
  b['logCraneSettings']={'isEnabled':True,'propLogCraneIK':settings}
  attachments,_,_=discover(b,r,d,w)
  self.assertEqual([part['role'] for part in attachments['crane']['definitions'][:3]],['tower','boom','knuckle'])
  with tempfile.TemporaryDirectory() as folder:
   configure_attachments({'id':'test','mass':18000,'attachments':attachments},E.fromstring('<Truck><GameData/></Truck>'),Path(folder))
   crane=E.parse(Path(folder)/'classes/trucks/test_crane.xml')
   joint=crane.find(".//Constraint[@Name='RC_CRANE_2']")
   self.assertEqual(joint.get('Type'),'Hinge')

 def test_hydraulic_axes_and_dependent_rocker_are_preserved(self):
  paths=['root|tower','root|tower|boom','root|tower|rocker_a',
         'root|tower|rocker_a|rocker_b','root|tower|piston_a','root|tower|piston_a|piston_b']
  matrices=np.repeat(np.eye(4)[None],len(paths),axis=0)
  matrices[3,3,:3]=[0,1,1]
  matrices[5,3,:3]=[0,1,.5]
  bro={'ikSettings':{'chains':{
   'piston':{'ikChainBodies':['tower','piston_a','piston_b'],
             'ikConstraints':[{'vAxis':[1,0,0]},{'type':'PRISMATIC','vAxis':[0,0,1]}],
             'effectors':[{'bodyPhysName':'rocker_b','bodyIKName':'piston_b'}]},
   'rocker':{'ikChainBodies':['tower','rocker_a','rocker_b'],
             'ikConstraints':[{'vAxis':[1,0,0]},{'vAxis':[1,0,0]}],
             'effectors':[{'bodyPhysName':'boom','bodyIKName':'rocker_b','offsetIk':[.38,0,0]}]}}}}
  definitions,links,markers=recover_visual_ik(bro,paths,matrices,{'tower':'tower_native','boom':'boom_native'})
  self.assertEqual(len(links),2)
  self.assertEqual(links[1]['target'],'RC_LINK_0_B')
  self.assertEqual(links[1]['bones'][0]['axis'],[0,0,-1])
  self.assertEqual(links[1]['bones'][1]['axis'],[1,0,0])
  self.assertEqual(markers[0]['frame'],'RC_LINK_0_END')
  np.testing.assert_allclose(markers[0]['position'],[1,1,.38])
  self.assertFalse(next(d for d in definitions if d['name']=='RC_LINK_0_END')['bind'])

 def test_wiper_declarations_keep_geometry_without_manual_controls(self):
  b,r,d,w=attachment_fixture()
  r['paths'].append(r['paths'][1]+'|BoneWiper_Crane')
  d['matrices']=np.concatenate([d['matrices'],np.eye(4)[None]])
  b['tplAnimation']={'controller':{'animations':[{'animation':{'tplAnimationName':'wipers'}}]}}
  attachments,_,_=discover(b,r,d,w)
  self.assertNotIn('wipers',attachments)
  self.assertNotIn('wipers',attachments['crane'])
  self.assertIn(len(r['paths'])-1,attachments['crane']['sourceIndices'])
 def test_log_grabber_uses_native_log_crane_commands(self):
  b,r,d,w=attachment_fixture()
  settings=b.pop('craneSettings')
  b['logCraneSettings']={'isEnabled':True,'propLogCraneIK':settings['propCraneIK']}
  r['paths'] += [r['paths'][3]+'|Mount_cdt',r['paths'][3]+'|Mount_cdt|BoneClaw_L_cdt',
                 r['paths'][3]+'|Mount_cdt|BoneClaw_R_cdt']
  extra=np.repeat(np.eye(4)[None],3,axis=0);extra[1,3,0]=.3;extra[2,3,0]=-.3
  d['matrices']=np.concatenate([d['matrices'],extra])
  b['constraintControllerSettings']={'constraintSequentialChains':{
   'Claw_'+side:{'links':{'s':{'constraints':[{'constraintName':'Claw_'+side,'isAngular':True,'maxAngle':90}]}}}
   for side in ('L','R')}}
  mount=r['paths'][-3]
  r['paths'] += [mount+'|Cylinder',mount+'|Cylinder|Rod',mount+'|BoneClaw_L_cdt|Pin']
  extra=np.repeat(np.eye(4)[None],3,axis=0);extra[0,3,1]=1;extra[1:,3,1]=2
  d['matrices']=np.concatenate([d['matrices'],extra])
  b['ikSettings']['chains']['claw']={'ikChainBodies':['Mount_cdt','Cylinder','Rod'],
    'ikConstraints':[{'vAxis':[1,0,0]},{'type':'PRISMATIC','vAxis':[0,1,0]}],
    'effectors':[{'bodyPhysName':'Pin','bodyIKName':'Rod'}]}
  attachments,_,_=discover(b,r,d,w)
  claw_link=next(link for link in attachments['crane']['ik'] if link['target']=='RC_GRAPPLE_JAW_L')
  self.assertTrue(claw_link['parent'].startswith('RC_GRAPPLE_MOUNT_'))
  with tempfile.TemporaryDirectory() as t:
   configure_attachments({'id':'test','mass':18000,'attachments':attachments},E.fromstring('<Truck><GameData/></Truck>'),Path(t))
   crane=E.parse(Path(t)/'classes/trucks/test_crane.xml')
   self.assertEqual(crane.find('GameData/AddonType').get('Name'),'LogCrane')
   self.assertEqual(len(crane.findall("PoweredConstraints/Group[@Id='crane_grab']/Constraint")),2)
   self.assertTrue(all(j.get('InitialFix') is None for j in crane.findall("PoweredConstraints/Group[@Id='crane_grab']/Constraint")))
   self.assertIsNotNone(crane.find("ControlledConstraints/Constraint[@Id='fork_crane']"))
 def test_grapple_uses_opposed_jaws_and_preserves_existing_chain_on_failure(self):
  paths=['root|Boom','root|Boom|Mount_cdt','root|Boom|Mount_cdt|BoneClaw_L_cdt',
         'root|Boom|Mount_cdt|BoneClaw_R_cdt']
  matrices=np.repeat(np.eye(4)[None],4,axis=0);matrices[2,3,0]=2;matrices[3,3,0]=1
  crane={'definitions':[{'source':0,'name':'boom','role':'extension'}]}
  b={'logCraneSettings':{'isEnabled':True},'constraintControllerSettings':{'constraintSequentialChains':{
    'Claw_'+side:{'links':{'stage':{'constraints':[{'constraintName':'Claw_'+side,'isAngular':True,'maxAngle':80}]}}}
    for side in ('L','R')}}}
  self.assertTrue(add_grapple(b,paths,matrices,crane))
  jaws=crane['grapple']['jaws']
  self.assertEqual([jaw['angle'] for jaw in jaws],[80,80])
  np.testing.assert_allclose(jaws[0]['axis'], -np.array(jaws[1]['axis']))
  tip=np.array([0,-1,0])
  self.assertGreater((tip@jaws[0]['openRotation'])[2],.9)
  self.assertLess((tip@jaws[1]['openRotation'])[2],-.9)
  original={'definitions':[{'source':0,'name':'boom','role':'extension'}]}
  self.assertFalse(add_grapple({'logCraneSettings':{'isEnabled':True}},paths,matrices,original))
  self.assertEqual(len(original['definitions']),1)
 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_unused_skin_indices_do_not_discard_moving_parts(self):
  weights=np.array([[255,0,0,0],[128,127,0,0]],dtype=np.uint8)
  bones=np.array([[1,255,255,255],[1,2,255,255]],dtype=np.uint8)
  self.assertTrue(valid_skin_binding(weights,bones,10))
  bones[0,0]=255
  self.assertFalse(valid_skin_binding(weights,bones,10))
 def test_logging_controller_recovers_lifting_boom(self):
  b,r,d,w=attachment_fixture()
  settings=b.pop('craneSettings')
  b['logCraneSettings']={'isEnabled':True,'propLogCraneIK':settings['propCraneIK']}
  attachments,notes,_=discover(b,r,d,w)
  self.assertIn('crane',attachments)
  self.assertTrue(any('Grapple' in note for note in notes))
  attachments['crane']['parentFrame']='RC_REAR_cdt'
  with tempfile.TemporaryDirectory() as t:
   truck=E.fromstring('<Truck><GameData/></Truck>')
   configure_attachments({'id':'test','mass':18000,'attachments':attachments},truck,Path(t))
   self.assertEqual(truck.find('GameData/AddonSockets/Socket').get('ParentFrame'),'RC_REAR_cdt')
   crane=E.parse(Path(t)/'classes/trucks/test_crane.xml')
   self.assertEqual(crane.find('PoweredConstraints/Chain').get('Action'),'1')
 def test_crane_chain_linkage_and_anchor_target(self):
  b,r,d,w=attachment_fixture();attachments,notes,_=discover(b,r,d,w);self.assertFalse(notes);c=attachments['crane'];self.assertEqual(len(c['ik']),1);self.assertEqual(len(c['anchors']),1);self.assertAlmostEqual(c['anchors'][0]['drop'],.225);self.assertNotIn(10,c['sourceIndices'])
 def test_angular_anchor_alias_and_missing_anchor_do_not_disable_crane(self):
  b,r,d,w=attachment_fixture()
  r['paths']=[p.replace('BoneLeg_L_A','BoneLegRR_a').replace('BoneLeg_L_B','BoneLegRR_b') for p in r['paths']]
  b['anchorsSettings']['anchors']=[
   {'anchorConstraints':[{'constraintName':'LegRearRright_a','isAngular':True,'maxAngle':-90},
                         {'constraintName':'LegRearRight_b','maxPosition':-.515}]},
   {'anchorConstraints':[{'constraintName':'NoFrame','maxPosition':.6}]},
  ]
  spec,notes,_=discover(b,r,d,w)
  anchor,=spec['crane']['anchors']
  self.assertEqual(anchor['deploy']['type'],'Hinge')
  self.assertEqual(anchor['deploy']['target'],90)
  self.assertEqual(anchor['axis'],[0,-1,0])
  self.assertEqual(anchor['maxDrop'],.515)
  self.assertEqual(len(notes),1)

 def test_cargo_slots_do_not_start_below_bed_pivot(self):
  b,r,d,w=attachment_fixture();a,_,_=discover(b,r,d,w);self.assertEqual(a['cargo']['slotCount'],3);self.assertGreaterEqual(a['cargo']['slotFirst'][1],.0399)
 def test_xml_has_real_parent_chain_and_cargo_socket(self):
  b,r,d,w=attachment_fixture();a,_,_=discover(b,r,d,w)
  with tempfile.TemporaryDirectory() as t:
   truck=E.fromstring('<Truck><GameData/></Truck>');configure_attachments({'id':'test','mass':18000,'attachments':a},truck,Path(t));crane=E.parse(Path(t)/'classes/trucks/test_crane.xml');chain=crane.find('ControlledIK/Chain').get('ModelFrames').split(',');physical={e.get('ModelFrame') for e in crane.findall('.//Body')};self.assertTrue(set(chain)<=physical);self.assertEqual(len(crane.findall('PoweredConstraints/Chain/Group/Constraint')),2);cargo=E.parse(Path(t)/'classes/trucks/test_cargo.xml');self.assertEqual(cargo.find('GameData/AddonSlots').get('Quantity'),'3')
 def test_unrecognized_crane_is_reported_not_partly_generated(self):
  b,r,d,w=attachment_fixture();b['craneSettings']['propCraneIK']['bodyNames'].append('missing');a,notes,_=discover(b,r,d,w);self.assertNotIn('crane',a);self.assertTrue(notes)
 def test_hydraulic_rod_is_nested_in_its_piston_chain(self):
  b,r,d,w=attachment_fixture();a,_,_=discover(b,r,d,w)
  with tempfile.TemporaryDirectory() as t:
   configure_attachments({'id':'test','mass':18000,'attachments':a},E.fromstring('<Truck><GameData/></Truck>'),Path(t));crane=E.parse(Path(t)/'classes/trucks/test_crane.xml');roots=crane.findall('AutomaticIK/IKBone');self.assertEqual(len(roots),1);self.assertEqual(roots[0].find('IKBone').get('ModelFrame'),'RC_LINK_0_B');self.assertEqual(roots[0].find('IKBone/IKJoint').get('Type'),'Slider')
 def test_cargo_has_no_free_joint_but_crane_retains_dynamic_children(self):
  b,r,d,w=attachment_fixture();a,_,_=discover(b,r,d,w)
  with tempfile.TemporaryDirectory() as t:
   configure_attachments({'id':'test','mass':18000,'attachments':a},E.fromstring('<Truck><GameData/></Truck>'),Path(t))
   cargo=E.parse(Path(t)/'classes/trucks/test_cargo.xml');crane=E.parse(Path(t)/'classes/trucks/test_crane.xml')
   self.assertEqual(cargo.find('PhysicsModel/Body/Constraint').get('Type'),'Rigid');self.assertEqual(crane.find('PhysicsModel/Body/Constraint').get('Type'),'Fixed');self.assertGreater(len(crane.findall('.//Body')),1)
   self.assertNotIn('ParentFrames',cargo.find('GameData/AddonSlots').attrib)

class LightingTests(unittest.TestCase):
 def test_disconnected_bulbs_are_not_averaged(self):
  xyz=np.array([[0,0,0],[0,1,0],[0,0,1],[5,0,0],[5,1,0],[5,0,1]],dtype=float);self.assertEqual(len(islands(xyz,np.array([[0,1,2],[3,4,5]]))),2)
 def test_source_brake_and_reverse_groups_are_preserved(self):
  declarations={'brake':{'lightData':{'__type':'BrakeHeadlights','geomNames':['brake']}},'reverse':{'lightData':{'__type':'ReverseHeadlights','geomNames':['reverse']}}}
  a={'bro':{'vehicleLightMaterials':{'lights':declarations}}};r={'paths':['root'],'rows':[{'key':'a','node':0,'path':'root|brake'},{'key':'b','node':0,'path':'root|reverse'}]};data={'matrices':np.eye(4)[None]}
  for k in ['a','b']:data[k+'_xyz']=np.array([[0,0,0],[0,.1,0],[0,0,.1]]);data[k+'_faces']=np.array([[0,1,2]])
  self.assertEqual({x['group'] for x in recover(a,r,data)},{'StopSignals','ReverseSignals'})

class ChassisTests(unittest.TestCase):
 def test_articulation_uses_source_joint_but_leaves_wheel_steering_alone(self):
  paths=['root|rear','root|rear|pivot','root|rear|pivot|front|wheel','root|rear|wheel']
  matrices=np.repeat(np.eye(4)[None],len(paths),axis=0);matrices[1,3,:3]=[0,1,.7]
  bro={'truckSettings':{'controllableSteeringConstraints':[{'isAngular':True,'minAngle':-25,'maxAngle':30}]}}
  wheels=[{'frame':2,'rear':False,'steering':0},{'frame':3,'rear':True,'steering':0}]
  self.assertEqual(recover_chassis(bro,paths,matrices,wheels)['pivot'],[.7,1,0])
  wheels[0]['steering']=35
  self.assertIsNone(recover_chassis(bro,paths,matrices,wheels))

 def test_steering_links_attach_rear_to_the_joint_carrier(self):
  paths=['root|rear','root|rear|carrier','root|rear|carrier|cab|wheel','root|rear|wheel','root|rear|base','root|rear|base|rod']
  matrices=np.repeat(np.eye(4)[None],len(paths),axis=0);matrices[5,3,:3]=[.47,1.61,.878]
  link={'ikChainBodies':['rear','base','rod'],'effectors':[{'bodyPhysName':'carrier'}],'ikConstraints':[{'type':'HINGE'},{'type':'PRISMATIC'}]}
  bro={'truckSettings':{'controllableSteeringConstraints':[{'isAngular':True,'minAngle':-30,'maxAngle':30}]},'ikSettings':{'chains':{'steeringLink':link}}}
  wheels=[{'frame':2,'rear':False,'steering':0},{'frame':3,'rear':True,'steering':0}]
  result=recover_chassis(bro,paths,matrices,wheels)
  self.assertEqual(result['carrier'],'root|rear|carrier')
  self.assertEqual(result['links'],[{'base':4,'rod':5,'offset':[.878,1.61,.47]}])

 def test_articulation_resolves_bogies_and_reversed_authored_limits(self):
  paths=['root|rear_cdt','root|rear_cdt|pivot_cdt','root|rear_cdt|pivot_cdt|cab_cdt|left|wheel',
         'root|rear_cdt|pivot_cdt|cab_cdt|right|wheel','root|rear_cdt|bogieL|wheel','root|rear_cdt|bogieR|wheel']
  controls=[{'constraintName':'steering','isAngular':True,'minAngle':32,'maxAngle':-25},
            {'constraintName':'ShaftSteering','isAngular':True,'minAngle':-720,'maxAngle':720}]
  wheels=[{'frame':i,'rear':i>=4,'steering':0} for i in range(2,6)]
  spec=recover_chassis({'truckSettings':{'controllableSteeringConstraints':controls}},
                       paths,np.repeat(np.eye(4)[None],len(paths),axis=0),wheels)
  self.assertEqual(spec['pivotIndex'],1)
  self.assertEqual(spec['limits'],[-25,32])

 def test_linked_trailer_keeps_tractor_wheel_roles_separate(self):
  paths=['root|tractor|front','root|tractor|rear','root|tractor|coupler_cdt','root|tractor|coupler_cdt|dolly|left',
         'root|tractor|coupler_cdt|trailer|right']
  matrices=np.repeat(np.eye(4)[None],len(paths),axis=0)
  matrices[2,3,2]=-3.25
  wheels=[{'name':name,'frame':i,'rear':i!=0,'steering':30 if i==0 else 0}
          for i,name in ((0,'front'),(1,'rear'),(3,'trailer_left'),(4,'trailer_right'))]
  spec=recover_linked_rear({},paths,matrices,wheels)
  self.assertEqual(spec['pivot'],[-3.25,0,0])
  self.assertFalse(wheels[1].get('linked',False))
  self.assertTrue(all(w['linked'] and w['torque']=='none' for w in wheels[2:]))

 def test_linked_fixed_wheels_align_contact_and_keep_free_wheels(self):
  wheels=[{'name':str(i),'pos':[x,y,1],'rear':i>0,'linked':i>=3,
           'wheelGroup':int(i>=3),'torque':drive}
          for i,(x,y,drive) in enumerate([(2,.7,'full'),(-1,.7,'defaults'),(-3,.7,'none'),(-6,.45,'none')])]
  settings={'useSuspensionCollection':True,
            'wheelSlots':[{'geomName':w['name'],'suspensionCollectionItem':'trailer' if w['linked'] else 'rigid'} for w in wheels],
            'suspensionCollection':{'rigid':{'min':0,'max':0},'trailer':{'height':.1,'min':-.2,'max':.5}}}
  tuning,offsets=fixed_wheel_setup({'wheels':wheels,'bro':{'truckSettings':settings},'scout':True,'linkedRear':True,
                                  'wheelGroups':[{'radius':.7,'radiusOffset':.05},{'radius':.5,'radiusOffset':.03}]})
  self.assertEqual(native_wheel_torques(wheels),['full','default','none','none'])
  self.assertEqual(offsets[:3],[0,0,0])
  self.assertAlmostEqual(offsets[3],.17)
  self.assertLess(float(tuning[2]['SuspensionMin']),0)
  self.assertEqual(float(tuning[3]['SuspensionMax']),.5)

 def test_smoke_uses_outlet_not_cap_hinge(self):
  paths=['cab|sfx|sfx_exhaust_02','cab|BoneExhaustCap_L'];matrices=np.repeat(np.eye(4)[None],2,axis=0)
  matrices[0,3,:3]=[.5,3,2]
  self.assertEqual(exhaust_locators(paths,matrices),[[2,3,.5]])

class DumpRegressionTests(unittest.TestCase):
 def test_lift_preserves_rest_pose_ik_endpoints(self):
  addon=E.Element('TruckAddon');body=E.SubElement(addon,'Body')
  configure_dump_bed(addon,body,{'root':'mount','lift':42,'gate':-45,'links':[{'name':'piston','axis':[1,0,0]}]},15000)
  rod=addon.find('AutomaticIK/IKBone/IKBone')
  self.assertEqual(rod.get('AttachToFrame'),'mount')
  self.assertEqual(rod.get('AttachOffset'),'(0;0;0)')
  self.assertEqual(len(addon.findall('PoweredConstraints/Chain')),2)

 def test_terminal_rod_aims_from_fixed_pin_toward_the_bed(self):
  addon=E.Element('TruckAddon');body=E.SubElement(addon,'Body')
  link={'name':'piston','axis':[1,0,0],'terminalRod':{'frame':'lower_pin','aimFrame':'upper_target'}}
  configure_dump_bed(addon,body,{'root':'mount','lift':44,'gate':-18,'links':[link]},15000)
  pin=addon.find("AutomaticIK/IKBone[@ModelFrame='lower_pin']")
  self.assertEqual(pin.get('ParentFrame'),'mount')
  aim=pin.find('IKBone')
  self.assertEqual(aim.get('ModelFrame'),'upper_target')
  self.assertEqual(aim.get('AttachToFrame'),'RC_DUMP_BED_cdt')

 def test_lift_stops_before_dump_geometry_reaches_tyre(self):
  spec={'sourceIndices':[0],'origin':[0,0,0],'lift':45}
  report={'rows':[{'key':'bed','node':0,'path':'root|cdt_bed'}]}
  data={'matrices':np.eye(4)[None], 'bed_xyz':np.array([[1,1,-1]])}
  wheels=[{'pos':[-1,0,1],'wheelGroup':0}]
  limit_lift_for_tyres(spec,report,data,wheels,[{'radius':.75,'width':.5}])
  self.assertLess(spec['lift'],45)

class CockpitRegressionTests(unittest.TestCase):
 def test_different_suspension_on_same_axle_group_requires_individual_wheels(self):
  b=descriptor();s=b['truckSettings'];s['useSuspensionCollection']=True
  s['suspensionCollection']={'rigid':{'strength':.2},'soft':{'strength':.05}}
  for slot in s['wheelSlots']:slot['suspensionCollectionItem']='rigid'
  s['wheelSlots'][3]['suspensionCollectionItem']='soft'
  self.assertEqual(wheel_layout(b)['kind'],'fixed')

 def test_active_suspension_collection_preserves_rigid_axles_and_trailer_travel(self):
  b=descriptor();s=b['truckSettings'];s['useSuspensionCollection']=True
  s['suspensionSet']={'front':{'strength':1,'height':.8}}
  s['suspensionCollection']={'tractor':{'min':0,'max':0,'height':0,'strength':.25,'damping':1},
    'trailer':{'min':-.22,'max':.5,'height':.1,'strength':.045,'damping':.35}}
  for slot in s['wheelSlots']:slot['suspensionCollectionItem']='tractor' if not slot.get('isRear') else 'trailer'
  self.assertEqual(wheel_layout(b)['kind'],'front-rear')
  front=wheel_suspension_tuning(b,{'name':'fl','rear':False},True)
  rear=wheel_suspension_tuning(b,{'name':'rl','rear':True},True)
  self.assertEqual(float(front['Height']),0)
  self.assertEqual(float(front['SuspensionMin']),0)
  self.assertEqual(float(front['SuspensionMax']),0)
  self.assertAlmostEqual(float(front['Strength']),.25)
  self.assertAlmostEqual(float(rear['SuspensionMax']),.5)
  self.assertAlmostEqual(float(rear['Strength']),.045)
  del s['suspensionCollection']['trailer']
  with self.assertRaisesRegex(ValueError,'Missing source suspension'):
   wheel_suspension_tuning(b,{'name':'rl','rear':True},True)

 def test_driver_hands_target_grip_plane_and_animation_matches_wheel(self):
  pose=driver_pose({'pos':[1,2,.5],'gripPos':[1.02,1.96,.5],'axis':[-.6,.8,0]},False)
  self.assertEqual(pose['wheel'],[1.02,1.96,.5])
  self.assertEqual(pose['animation'],'HeavyTruck')

 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_color_stream_does_not_replace_uv_stream(self):
  self.assertEqual(uv_binding([(0,0),(1,20),(2,80),(3,0)],[8,4,8,6]),(2,80))

 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_packed_tangent_stream_can_include_uvs(self):
  self.assertEqual(uv_binding([(0,0),(1,80),(2,0)],[8,12,6]),(1,80))

 def test_misspelled_mirror_overlay_does_not_cover_lens(self):
  self.assertFalse(partition.eligible({'path':'cab|mirror_right_dacals'},[]))
  self.assertTrue(partition.eligible({'path':'cab|_hp_cab_inerior_mirror_right'},[]))

 def test_water_probe_is_relative_to_its_source_body(self):
  matrix=np.eye(4);matrix[3,:3]=[0,1,3.37]
  bro={'propUnderwaterSettings':{'chekerAttachBody':'cab','rootOffsetPosition':{'x':1.134,'y':1.6,'z':-.646}}}
  np.testing.assert_allclose(water_intake(bro,['root|cab'],[matrix]),[2.724,2.6,1.134])

 def test_cargo_springs_retain_source_rear_support(self):
  bro={'truckSettings':{'suspensionSet':{'rearDiffers':True,'front':{'strength':.02},'rear':{'strength':.035}}}}
  tuning=suspension_tuning(bro,False)
  self.assertAlmostEqual(float(tuning['rear']['Strength'])/float(tuning['front']['Strength']),1.75,places=4)
  self.assertEqual(tuning['front']['Height'],tuning['rear']['Height'])

class RecoveryRegressionTests(unittest.TestCase):
 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_uv_packing_uses_draw_density_even_with_repeating_coordinates(self):
  xyz=np.array([[0,0,0],[2,0,0],[0,2,0]],dtype=float)
  uv=np.array([[.5,0],[1,0],[.5,.5]])
  triangles=np.array([[0,1,2]])
  self.assertEqual(packed_uv_scale(xyz,uv,triangles,(.5,.5),{}),2)
  self.assertEqual(packed_uv_scale(xyz,uv,triangles,(.25,.25),{}),1)
  self.assertEqual(packed_uv_scale(xyz,uv,triangles,(.5,.25),{}),1)
  self.assertEqual(packed_uv_scale(xyz,uv,triangles,(.5,.5),{'tilingU':2}),1)

 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_uv_packing_keeps_a_legitimate_small_atlas_region(self):
  xyz=np.array([[0,0,0],[1,0,0],[0,1,0]],dtype=float)
  uv=np.array([[.1,.1],[.3,.1],[.1,.3]])
  triangles=np.array([[0,1,2]])
  self.assertEqual(packed_uv_scale(xyz,uv,triangles,(.2,.2),{}),1)
  self.assertEqual(packed_uv_scale(xyz,uv,triangles,None,{}),1)

 @unittest.skipUnless(HAS_ROADCRAFT_MESH_READER, 'Requires the local RoadCraft mesh reader')
 def test_exceptional_scales_require_consistent_world_and_local_transforms(self):
  local=np.repeat(np.eye(4)[None],3,axis=0).astype('<f4')
  local[1,:3,:3]*=.0005
  local[1,3,2]=2
  local[2,3,1]=5
  world=local.copy()
  world[2]=local[2]@world[1]
  blob=b'metadata'+world.tobytes()+b'local'+local.tobytes()
  result,offset=node_transforms(blob,['root','root|scaled','root|scaled|wheel'])
  np.testing.assert_allclose(result,world)
  self.assertEqual(offset,8)

 def test_fallback_winches_require_authored_points(self):
  paths=['root|BoneTowLoop_cdt_03','root|crane|hook']
  matrices=np.repeat(np.eye(4)[None],len(paths),axis=0)
  matrices[0,3,:3]=[.3,.5,2]
  points,note=recover_winch_points({},paths,matrices)
  self.assertEqual(len(points),1)
  self.assertEqual(points[0][1].tolist(),[2,.5,.3])
  self.assertIn('tow fixtures',note)
  self.assertEqual(recover_winch_points({},['root|crane|hook'],matrices[1:])[0],[])

 def test_track_plan_uses_original_rollers_only_for_visuals(self):
  slots=[{'geomName':k} for k in ('fl','rl','fr','rr')]
  positions={'fl':[2,.5,1.2],'rl':[-2,.5,1.2],'fr':[2,.5,-1.2],'rr':[-2,.5,-1.2]}
  section={'tpl':'belt','height':.1,'segmentLength':.2,'segmentBones':['a','b','c','d']}
  settings={'tracks':[{'wheelIds':ids,'section':section} for ids in ([0,1],[2,3])]}
  touched=set()
  def decode_model(name):
   touched.add(name)
   return name
  belts,wheels,group=recover_tracks(settings,slots,positions.__getitem__,
           lambda slot:('roller',.35,{'truckWheel':{'width':1.3,'radius':1}}),decode_model)
  self.assertEqual(touched,{'belt','roller'})
  self.assertEqual(len(belts),2)
  self.assertIsNone(group['template'])
  self.assertEqual(len(wheels),6)
  self.assertEqual([w['steering'] for w in wheels[:3]],[16,0,-16])
  self.assertEqual(sum(w['right'] for w in wheels),3)


class EquipmentRegressionTests(unittest.TestCase):
 def test_pump_resolves_hinges_by_parentage(self):
  paths=['root|Slew_cdt','root|Slew_cdt|BoneSegment_1_cdt',
         'root|Slew_cdt|BoneSegment_1_cdt|BoneSegment_2_cdt',
         'root|Slew_cdt|BoneSegment_1_cdt|BoneSegment_2_cdt|BoneSegment_3_cdt']
  stages={str(i):{'constraints':[{'constraintName':f'segment_{j}','isAngular':True,'maxAngle':a}
                                for j,a in entries]}
          for i,entries in enumerate([[(1,50)],[(3,-130),(2,85)]])}
  bro={'concretePaverSettings':{'armSequentialChain':'deploy','armVerticalConstraint':'segment_1'},
       'resetModuleSettings':{'moduleRootBody':'Slew_cdt'},
       'constraintControllerSettings':{'constraintSequentialChains':{'deploy':{'links':stages}}}}
  spec=recover_pump(bro,paths,np.repeat(np.eye(4)[None],len(paths),axis=0),
                    lambda name: next(i for i,p in enumerate(paths) if p.endswith('|'+name)))
  self.assertEqual([d['source'] for d in spec['definitions']],[0,1,2,3])
  self.assertEqual(spec['definitions'][-1]['limits'],[-130,0])
  self.assertEqual(spec['definitions'][1]['axis'],[0,0,-1])
  spec['anchors']=[{'a':'jack','b':'jack','deploy':None,'axis':[0,-1,0],'drop':.5,'maxDrop':.7}]
  spec['definitions'].extend([{'name':'jack','parent':spec['root'],'physical':True,'role':'anchor_b'},
                              {'name':'visual_rod'}])
  addon=E.Element('TruckAddon')
  configure_pump(addon,E.SubElement(addon,'Body'),spec,12000)
  self.assertEqual(addon.find("PoweredConstraints/Chain[@Name='PumpArm']/Group/Constraint").get('Position'),'50.0')
  self.assertEqual(addon.find("PoweredConstraints/Chain[@Name='Anchors']/Group/Constraint").get('Position'),'0.5')

 def test_engine_driven_rotator_uses_transformed_axis(self):
  source={'rotatorBone':'drum','axis':[1,0,0],
          'rotatorStartStopCondition':{'__type':'RotatorStartStopConditionEngineOnOffNative'},
          'velocityScalers':{'Speed':{'value':60}}}
  spec,=recover_rotators({'propTruckRotatorController':{'rotators':{'drum':source}}},
                         ['root|drum'],np.eye(4)[None])
  self.assertEqual(spec['axis'],[0,0,-1])
  self.assertAlmostEqual(spec['speed'],math.pi/3)

 def test_mixer_uses_only_the_travel_direction(self):
  source={'rotatorBone':'drum','axis':[1,0,0],'velocityScalers':{'scale':{'value':45}}}
  bro={'concreteMixerSettings':{'isEnabled':True,'mixerDisabledRotatorName':'travel'},
       'propTruckRotatorController':{'rotators':{'pour':dict(source,axis=[-1,0,0]),'travel':source}}}
  rotator,=recover_rotators(bro,['root|drum'],np.eye(4)[None])
  self.assertEqual(rotator['axis'],[0,0,-1])
  self.assertAlmostEqual(rotator['speed'],math.pi/4)


class TextureRegressionTests(unittest.TestCase):
 def test_neutral_body_paint_keeps_metal_unmasked(self):
  with tempfile.TemporaryDirectory() as t:
   mod=Path(t);textures=mod/'textures/auto';textures.mkdir(parents=True)
   Image.new('RGB',(32,32),(65,65,65)).save(textures/'body__d.tga')
   shading=np.full((32,32,3),[0,115,245],dtype=np.uint8)
   shading[:,16:,0]=255
   Image.fromarray(shading).save(textures/'body__sh_d.tga')
   painted=prepare_paint(mod,{'body':{'AlbedoMap':'auto/body__d.tga','ShadingMap':'auto/body__sh_d.tga'}},
                         {'main':['body']},'test')
   with Image.open(mod/'textures'/painted['body'][2]) as mask:
    self.assertGreater(mask.getpixel((4,4))[0],200)
    self.assertEqual(mask.getpixel((20,4))[0],0)

 def test_shared_cab_uses_variant_livery_with_matching_atlas_proportions(self):
  resource='pct/truck_100_mixer_cabin_new_livery_01_cc.pct.resource'
  resources={resource:b'format: 22\nsx: 2\nsy: 2\n- mask_0.pct_mip',
             'pct/mask_0.pct_mip':bytes([0,193,0,255])*4}
  archives=type('Archives',(),{'entries':resources,'read':staticmethod(resources.__getitem__)})()
  mask=source_paint_mask(archives,'truck_100_cabin_01_new',(4096,4096),'truck_100_mixer_new')
  self.assertEqual(mask.getpixel((0,0)),193)
  self.assertIsNone(source_paint_mask(archives,'truck_100_cabin_01_new',(4096,2048),'truck_100_mixer_new'))
  self.assertIsNone(source_paint_mask(archives,'other_100_cabin_01_new',(4096,4096),'truck_100_mixer_new'))

 def test_reserved_delimiter_has_a_single_native_postfix(self):
  name=texture_name('glass__d','d_a')
  self.assertEqual(name.count('__'),1)
  self.assertTrue(name.endswith('__d_a.tga'))
  self.assertNotEqual(name,texture_name('glass_d','d_a'))
  self.assertEqual(texture_name('x'*74+'__'+'body'*12,'d').count('__'),1)

 def test_uncompressed_source_normals_use_the_descriptor_layout(self):
  resources={'pct/test.pct.resource':b'format: 22\nsx: 1\nsy: 1\n- test_0.pct_mip',
             'pct/test_0.pct_mip':bytes([128,129,255,255])}
  archives=type('Archives',(),{'read':staticmethod(resources.__getitem__)})()
  self.assertEqual(read_mip(archives,'pct/test.pct.resource').getpixel((0,0)),(128,129,255,255))


if __name__=='__main__':unittest.main()
