from pathlib import Path
import json,re,xml.etree.ElementTree as E
import numpy as np
from PIL import Image,ImageDraw
from .attachment_xml import configure_attachments,configure_anchor_joint,configure_anchor_controls,configure_hydraulics
from .lighting import recover as recover_lamps,apply as apply_lamps
from .driving import driver_pose,recover_driver_seat,suspension_tuning,wheel_suspension_tuning,fixed_wheel_setup,native_wheel_torques,water_intake,recover_winch_points
from .paint import prepare_paint
from .cameras import configure_cockpit,configure_garage,configure_windshield
from .textures import texture_name
from .stock_addons import configure_stock_addons
from .stock_upgrades import append_powertrain_variants, configure_stock_wheels

def vec(values):return '('+';'.join(f'{float(v):.8f}' for v in values)+')'
def sub(el,tag,**attrs):return E.SubElement(el,tag,{k:str(v) for k,v in attrs.items()})
def write(path,root):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);E.indent(root);path.write_text(E.tostring(root,encoding='unicode'),encoding='utf-8')

def rename_template(text,old,prefix,display_name):
 replacements={'rc_'+old:prefix,old+'_':prefix+'_',old.title():display_name}
 return re.sub('|'.join(re.escape(key) for key in replacements),
               lambda match:replacements[match.group()],text)

def material_parameters(stem,attrs):
 props={'Name':stem,'SnowUpNormalsSpace':'object',**{k:v for k,v in attrs.items() if k!='SourcePaintMask'}}
 if 'glass' in stem.lower():props.update(Blending='alpha',SnowUpIntensity='0',ReflectivityMultiplier='.5')
 return props

def configure_map_model(a,job,maps):
 mod=job/'mod'
 export=json.loads((job/'export.json').read_text())
 name=a['id'];mesh='models/'+name
 materials=export['meshMaterials'][mesh]
 if not materials or not (mod/'meshes'/(mesh+'.fbx')).is_file():
  raise ValueError('Map model export is missing its mesh or materials')
 model=E.Element('CombineXMesh',Type='Model')
 for stem in materials:sub(model,'Material',**material_parameters(stem,maps[stem]))
 write(mod/'meshes'/(mesh+'.xml'),model)
 model_class=E.Element('ModelBrand',Instanced='true',InstancedAsModel='true')
 sub(sub(model_class,'PhysicsModel'),'Body',Collisions='Dynamic')
 write(mod/'classes'/(mesh+'.xml'),model_class)
 return mod

def configure(a,job,assets,maps,stock=None):
 job=Path(job);mod=job/'mod';export=json.loads((job/'export.json').read_text());heavy=not a['scout'];templates=Path(assets)/'templates'/('heavy' if heavy else 'scout');old='wayfarer' if heavy else 'minuteman';prefix=a['id'];rootframe='RC_ROOT_cdt'
 def load(p):return E.fromstring(rename_template(p.read_text(encoding='utf-8-sig'),old,prefix,a['displayName']))
 truck=load(templates/'truck.xml');td=truck.find('TruckData');td.attrib.update(FuelCapacity=str(a['fuel']),DiffLockType='Always',TruckImage=prefix+'_garage',TruckType='HEAVY' if heavy else 'SCOUT')
 for element in truck.iter():
  if 'ParentFrame' in element.attrib:element.set('ParentFrame',rootframe)
 for tag in ['Wheels','AWD','Axles','Dashboard','SteeringWheel','Exhaust','Shafts']:
  for el in td.findall(tag):td.remove(el)
 fixed=a.get('wheelLayout')=='fixed'
 wheel_attributes={} if fixed else {'DefaultRim':prefix+'_rim','DefaultTire':prefix+'_offroad','DefaultWheelType':prefix+'_wheels'}
 wheels=sub(td,'Wheels',**wheel_attributes)
 articulation=a.get('articulation')
 linked=a.get('linkedRear')
 rear_frame=(articulation or linked or {}).get('frame',rootframe)
 fixed_meshes={}
 wheel_prefix='wheels/'+prefix
 torques=native_wheel_torques(a['wheels'])
 if fixed:
  fixed_tuning,wheel_offsets=fixed_wheel_setup(a)
 for i,(w,native_torque) in enumerate(zip(a['wheels'],torques)):
  p=w['pos'].copy();p[2]=abs(p[2])
  if fixed:p[1]+=wheel_offsets[i]
  location='rear' if w['rear'] else 'front'
  on_rear=w.get('linked') or (articulation and w['rear'])
  attrs=dict(Location=location,ParentFrame=rear_frame if on_rear else rootframe,
             Pos=vec(p),Torque=native_torque,ConnectedToHandbrake=str(w['handbrake']).lower())
  if fixed:
   attrs['Type']=f"{prefix}_fixed_wheel_{w['wheelGroup']}"
   attrs.update({'Suspension'+key.removeprefix('Suspension'):value for key,value in fixed_tuning[i].items()})
  if w['right']:attrs['RightSide']='true'
  if w['steering'] and not articulation:attrs.update(SteeringAngle=str(w['steering']),SteeringCastor='2')
  sub(wheels,'Wheel',**attrs)
 if fixed:
  for element in td.findall('CompatibleWheels'):td.remove(element)
  for i,group in enumerate(a['wheelGroups']):
   name=f'{prefix}_fixed_wheel_{i}'
   mesh=f'{wheel_prefix}_fixed_wheel_{i}'
   fixed_meshes[mesh]=group
   wheel=E.Element('TruckWheel',Mesh=mesh,Mass=str(group['mass']),Radius=str(group['radius']),
                   Width=str(group['width']),DamageCapacity='250')
   sub(wheel,'WheelTracks',TextureAlpha='tracks/offroad_alpha__s_d.tga',TextureHeight='tracks/offroad_height__s_d.tga')
   sub(wheel,'WheelSoftness',SoftForceScale=group['softness'],RadiusOffset=group['radiusOffset'])
   sub(wheel,'WheelFriction',BodyFriction='1.5',BodyFrictionAsphalt='1.0',SubstanceFriction='1.8')
   write(mod/'classes/wheels'/(name+'.xml'),wheel)
 else:
  for e in td.findall('CompatibleWheels'):e.set('Scale',f"{a['wheelRadius']:.8f}");e.set('Type',prefix+'_wheels')
  td.find('SuspensionSocket').set('MaxWheelRadiusWithoutSuspension',f"{a['wheelRadius']:.8f}")
 if fixed:td.remove(td.find('SuspensionSocket'))
 # World-space source sockets are used once, under the identity physical root.
 bd=json.loads((job/'source'/(a['body']+'.json')).read_text());data=np.load(job/'source'/(a['body']+'.npz'));mat=data['matrices'];paths=bd['paths']
 def pos(name):
  ids=[i for i,p in enumerate(paths) if p.rsplit('|',1)[-1]==name]
  return mat[ids[0],3,:3][[2,1,0]] if len(ids)==1 else None
 def source_parent(path):
  if linked and (path==linked['path'] or path.startswith(linked['path']+'|')):return rear_frame
  if articulation and (path==articulation['rear'] or path.startswith(articulation['rear']+'|')) and not (
      path==articulation['carrier'] or path.startswith(articulation['carrier']+'|')):return rear_frame
  return rootframe
 camera=td.find('Camera');cock=camera.find('Cockpit')
 cockpit_spec=a['bro'].get('cockpitCameraSettings',{})
 camera_name=cockpit_spec.get('attachmentBone','_cockpit_camera')
 cp=pos(camera_name) if cockpit_spec.get('isEnabled',True) else None
 seat=recover_driver_seat(a['bro'],paths,mat)
 driver_name=a['bro'].get('driverBone')
 cab_path=next((path for path in paths if path.rsplit('|',1)[-1]==(camera_name if cp is not None else driver_name)),None)
 cab_frame=source_parent(cab_path) if cab_path else rootframe
 if articulation or linked:camera.set('ParentFrame',cab_frame)
 if cp is None:
  camera.remove(cock)
  a['warnings'].append('Source has no enabled cockpit locator. Exterior camera only.')
 else:
  for e in list(cock):cock.remove(e)
  locator=next(i for i,path in enumerate(paths) if path.rsplit('|',1)[-1]==camera_name)
  configure_cockpit(cock,mat[locator],cp,cockpit_spec)
  configure_windshield(cock,bd['rows'],maps,export.get('meshMaterials',{}).get(prefix+'_body',[]))
  for m in export['mirrors']:sub(cock,'Mirror',MeshFrame=m['frame'],Pos=vec(m['pos']),ClipDir=vec(m['normal']),ReflectionDir=vec(m['normal']),Size=vec(m['size']),ClipOffset='.025',FOVScale='1.3',CurveAngle='10',UnskinnedCoordinates='true')
 steer=export['steering'];driver=td.find('Driver')
 if steer:
  pose=driver_pose(steer,a['scout'],seat);driver.attrib.update(AnimationSet=pose['animation'],Pos=vec(pose['pos']),SteeringWheelPos=vec(pose['wheel']),ParentFrame=cab_frame);sub(td,'SteeringWheel',Frame=steer['frame'])
 elif seat is not None or cp is not None:
  driver_pos=np.asarray(seat) if seat is not None else cp+[-.2,-.6,0]
  driver.attrib.update(Pos=vec(driver_pos),SteeringWheelPos=vec(driver_pos+[.4,.3,0]),ParentFrame=cab_frame)
 else:td.remove(driver)
 if export['axles']:
  ax=sub(td,'Axles')
  for item in export['axles']:sub(ax,'Axle',**item)
 shaft_points=[];source_shafts=a['bro'].get('cardanShaft',{})
 if source_shafts.get('isEnabled'):
  shafts=sub(td,'Shafts')
  for i,shaft in enumerate(source_shafts.get('shafts',[])):
   pa,pb=pos(shaft.get('shaftFasteningPositionA','')),pos(shaft.get('shaftFasteningPositionB',''))
   if pa is None or pb is None:continue
   na,nb='RC_Shaft_'+str(i)+'A','RC_Shaft_'+str(i)+'B';shaft_points.extend([(na,pa),(nb,pb)]);sub(shafts,'Shaft',SocketPointA=na,SocketPointB=nb,Mesh='env/minishaft' if a['scout'] else 'env/shaft')
 if export['gauges']:
  dash=sub(td,'Dashboard')
  for g in export['gauges']:sub(dash,'Gauge',Mesh=g['mesh'],Org=vec(g['org']),Dir=vec(g['axis']),InputType=g['input'],InputRange=vec(g['range']),OutputAngles=vec(g['angles']),Damping='.9')
 low,high=np.asarray(a['bounds'])
 center=(low+high)/2
 if linked:
  front_wheels=[w['pos'][0] for w in a['wheels'] if not w.get('linked')]
  if front_wheels:center[0]=(min(front_wheels)+max(front_wheels))*.5
 camera.set('Center',vec(center))
 camera.set('RadiusMultiplier',str(1.15 if linked else .9 if a['scout'] else 1.1))
 for el in list(truck):
  if el.tag in ['PhysicsModel','ModelAttachments','HeadLight','AutomaticIK','ControlledIK','PoweredConstraints','Snorkel','Rotator']:truck.remove(el)
 for rotator in export.get('rotators',[]):
  sub(truck,'Rotator',Frame=rotator['frame'],Name=rotator['frame'],EngineTorqueFactor='0',
      RotationSpeed=rotator['speed'],RotationAxis=vec(rotator['axis']))
 physics=sub(truck,'PhysicsModel',Mesh=prefix+'_body');sub(physics,'NetSync',Legacy='false')
 rear_mass=round(a['mass']*(linked['massFraction'] if linked else .55)) if articulation or linked else 0
 body=sub(physics,'Body',ModelFrame=rootframe,Mass=a['mass']-rear_mass,ImpactType='Truck',NetSync='pv',CenterOfMassOffset='(0;-.15;0)')
 if articulation:
  rear=sub(body,'Body',ModelFrame=rear_frame,Mass=rear_mass,ImpactType='Truck',NetSync='pv')
  low,high=articulation['limits']
  joint=sub(rear,'Constraint',Name='RCChassisSteer',Type='Hinge',AxisLocal='(0;1;0)',MinLimit=-high,MaxLimit=-low)
  sub(joint,'Motor',Type='Position',Force=max(50000,a['mass']*9),Damping='1',Tau='.03')
  sub(sub(truck,'ControlledConstraints'),'Constraint',Name='RCChassisSteer',Id='chassis_steer',IsLinkedSteering='true')
 if linked:
  trailer=sub(body,'Body',ModelFrame=rear_frame,Mass=rear_mass,ImpactType='Truck',NetSync='pv')
  sub(trailer,'Constraint',Type='Ragdoll',PlaneAxisLocal='(0;0;1)',TwistAxisLocal='(0;1;0)',
      PlaneMin='-18',PlaneMax='18',TwistMin='-85',TwistMax='85',Cone='18')
 equipment=linked.get('equipment',{}) if linked else a.get('chassisAnchors',{})
 if equipment:
  configure_hydraulics(truck,equipment.get('ik',[]))
  if equipment.get('ramps') or equipment.get('anchors'):
   powered=sub(truck,'PoweredConstraints')
   bodies={rootframe:body}
   if articulation:bodies[rear_frame]=rear
   if linked:bodies[rear_frame]=trailer
   ramps=equipment.get('ramps',[])
   for definition in equipment['anchorDefinitions']+ramps:
    frame=definition['name']
    piece=sub(bodies[definition['parent']],'Body',ModelFrame=frame,Mass='100',ImpactType='Truck')
    bodies[frame]=piece
    if definition.get('role')=='pad':sub(piece,'Constraint',Type='Fixed')
    elif definition.get('role'):configure_anchor_joint(piece,definition,equipment)
    else:
     angle=definition['target']
     joint=sub(piece,'Constraint',Name=frame,Type=definition.get('jointType','Hinge'),AxisLocal=vec(definition['axis']),
               MinLimit=min(0,angle),MaxLimit=max(0,angle))
     sub(joint,'Motor',Type='Position',Force='150000',Tau='.15',Damping='1')
   if equipment['anchors']:configure_anchor_controls(powered,equipment)
   if ramps:
    ramps={r['name']:r for r in ramps}
    chain=sub(powered,'Chain',Name='TrailerRamps',Action='2',LocaleUid='Deploy or fold trailer ramps',
              ParentBodies=','.join(ramps))
    for i,stage in enumerate(equipment['stages']):
     group=sub(chain,'Group',Id=f'trailer_ramp_{i}',UnfoldingDelay='.3',FoldingDelay='.3')
     for frame,target in stage.items():
      ramp=ramps[frame]
      speed_scale=.5 if ramp.get('jointType')=='Prismatic' else 50
      sub(group,'Constraint',Name=frame,Position=target,InitialFix='true',TerminalFix='true',
          SpeedMult=min(.9,max(.1,ramp['speed']/speed_scale)))
 gd=truck.find('GameData');gd.attrib.update(Country='US,RU,CAS,NE,CE,WA,CA',UnlockByExploration='false',UnlockByRank='1',Price=str(max(10000,int(a['mass']*8))))
 ui=gd.find('UiDesc');ui.attrib.update(UiName=a['displayName'],UiDesc='Automatic RoadCraft conversion prototype. See the job report for unsupported equipment and pending driving checks.',UiIcon328x458=prefix+'_store')
 for el in list(gd):
  if el.tag in ['AddonSockets','WinchSocket','CraneSocket','CustomizationPreset','CustomizationCameras']:gd.remove(el)
 gd.find('UiDesc').set('UiIcon30x30','scoutVehicleImg30' if a['scout'] else 'heavyVehicleImg30')
 a['movingWinchSockets']={}
 points,winch_note=recover_winch_points(a['bro'],paths,mat)
 if winch_note:a['warnings'].append(winch_note)
 for idx,v in points:
  if idx is None:
   sub(gd,'WinchSocket',Pos=vec(v),ParentFrame=rootframe)
   continue
  for kind,spec in a.get('attachments',{}).items():
   if idx not in spec['sourceIndices']:continue
   owners=[d for d in spec['definitions'] if d.get('physical') and (paths[idx]==paths[d['source']] or paths[idx].startswith(paths[d['source']]+'|'))]
   owner=max(owners,key=lambda d:len(paths[d['source']]))['name'] if owners else spec['root']
   a['movingWinchSockets'].setdefault(kind,[]).append((owner,(v-spec['origin']).tolist()))
   break
  else:
   sub(gd,'WinchSocket',Pos=vec(v),ParentFrame=source_parent(paths[idx]))
 if export.get('previewError'):a['warnings'].append('Thumbnail renderer: '+export['previewError'])
 groups={}
 attachments=sub(truck,'ModelAttachments')
 for group in ['HeadLight','StopSignals','ReverseSignals','Ignition']:groups[group]=sub(attachments,group)
 for row in bd['rows']:
  name=row['path'].lower();stem=row['material'].get('shadingMtl_Tex','')
  if not stem or 'reflector' not in name:continue
  group='ReverseSignals' if 'reverse' in name else 'StopSignals' if any(t in name for t in ['brake','stop','backlight']) else 'HeadLight' if 'headlight' in name else None
  if not group:continue
  xyz=data[row['key']+'_xyz']@mat[row['node'],:3,:3]+mat[row['node'],3,:3];p=((xyz.min(0)+xyz.max(0))/2)[[2,1,0]];direction='(1;0;0)' if group=='HeadLight' else '(-1;0;0)';color='g(255;0;0) x .5' if group=='StopSignals' else 'g(255;235;210) x .6';sub(groups[group],'Flare',Pos=vec(p),Dir=direction,Color=color,Size='.12',DirAngle='140',ParentFrame=rootframe)
  if group=='HeadLight':sub(truck,'HeadLight',Pos=vec(p),Dir='(1;-.1;0)',Color='g(255;235;210) x .8',AttenStart='-10',AttenEnd='60',InnerCone='0',OuterCone='65',ParentFrame=rootframe)
 for spec in a.get('attachments',{}).values():
  if spec.get('mountPath'):spec['parentFrame']=source_parent(spec['mountPath'])
 configure_attachments(a,truck,mod)
 configure_stock_addons(gd,a,bd,data,stock)
 configure_garage(gd,a,cp if cp is not None else seat)
 if articulation:
  if articulation['links']:
   automatic=truck.find('AutomaticIK')
   if automatic is None:automatic=sub(truck,'AutomaticIK')
   for i,link in enumerate(articulation['links']):
    name=f'RC_STEER_LINK_{i}'
    base=sub(automatic,'IKBone',ModelFrame=name,ParentFrame=rear_frame)
    sub(base,'IKJoint',Type='Hinge',AxisLocal='(0;1;0)')
    rod=sub(base,'IKBone',ModelFrame=name+'_ROD',AttachToFrame=rootframe,AttachOffset='(0;0;0)')
    axis=(mat[link['rod'],3,:3]-mat[link['base'],3,:3])[[2,1,0]]
    sub(rod,'IKJoint',Type='Slider',AxisLocal=vec(axis/np.linalg.norm(axis)))
 if articulation or linked:
  for socket in gd.findall('AddonSockets/Socket'):
   coords=socket.get('Offset') or socket.get('Pos')
   if coords and float(coords.strip('()').split(';')[0])<(articulation or linked)['pivot'][0]:
    socket.set('ParentFrame',rear_frame)
 for item in td.findall('Shakers'):td.remove(item)
 for outlet in a.get('exhaustOutlets',[]):
  sub(td,'Exhaust',Origin=vec(outlet),Dir='(0;1;0)',ParentFrame=rear_frame if articulation and outlet[0]<articulation['pivot'][0] else rootframe)
 caps=export.get('exhaustCaps',[])
 if caps:
  shakers=sub(td,'Shakers')
  for cap in caps:sub(shakers,'Shaker',Frame=cap['frame'],ParentFrame=cap['parent'],LimitDirectionZ=cap['direction'],MinAngle='(0;0;6)',MaxAngle='(0;0;32)',MaxFrequency='.18')
 # Never carry a donor truck's unrelated water-damage point into a new vehicle.
 for intake in td.findall('Intake'):td.remove(intake)
 intake=water_intake(a['bro'],paths,mat)
 if intake is not None:
  sub(td,'Intake',Origin=vec(intake),Dir='(1;0;0)',Size='1')
  sub(truck,'Snorkel',Origin=vec(intake))
 else:a['warnings'].append('No unambiguous source drowning probe was recovered; water-depth behavior needs a manual adapter.')
 lamps=recover_lamps(a,bd,data);a['lamps']=lamps
 if articulation or linked:
  for lamp in lamps:
   if lamp['owner']=='body' and lamp['pos'][0]<(articulation or linked)['pivot'][0]:lamp['frame']=rear_frame
 if lamps:
  for old_attachment in truck.findall('ModelAttachments')+truck.findall('HeadLight'):truck.remove(old_attachment)
  apply_lamps(truck,lamps,'body')
  for kind in a.get('attachments',{}):
   path=mod/'classes/trucks'/(prefix+'_'+kind+'.xml');attachment=E.fromstring(path.read_text());apply_lamps(attachment,lamps,kind);write(path,attachment)
 (job/'lamps.json').write_text(json.dumps(lamps,indent=2),encoding='utf-8')
 stock_upgrades=(stock or {}).get('upgrades')
 counts={}
 a['hasWinchSockets']=bool(points)
 if stock_upgrades:
  counts['wheel sets']=configure_stock_wheels(td,a,mod,stock_upgrades)
 write(mod/'classes/trucks'/(prefix+'.xml'),truck)
 for family in ['engines','gearboxes','suspensions','winches','wheels']:
  if fixed and family in ('wheels','suspensions'):continue
  for path in (templates/'classes'/family).glob('*.xml'):
   tree=load(path)
   for label in tree.iter():
    name=label.get('UiName','');vehicle_prefix=a['displayName']+' '
    if name.startswith(vehicle_prefix):label.set('UiName',name[len(vehicle_prefix):].capitalize())
   if family=='wheels':
    groups=a.get('wheelGroups');tree.attrib.update(Radius='1',Width=f"{a['wheelWidth']/a['unitWheelRadius']:.8f}")
    if groups:
     tree.set('Width',f"{groups[0]['width']/a['wheelRadius']:.8f}")
     if len(groups)==2:tree.attrib.update(RadiusRear=f"{groups[1]['radius']/a['wheelRadius']:.8f}",WidthRear=f"{groups[1]['width']/a['wheelRadius']:.8f}")
    for rim in tree.findall('TruckRims/TruckRim'):rim.set('Name',prefix+'_rim');rim.set('Mesh',wheel_prefix+'_rim')
    kept=0
    for tire in list(tree.find('TruckTires')):
     if 'chain' in tire.get('Name','').lower():
      if wheel_prefix+'_tire_chains' not in export['meshes']:tree.find('TruckTires').remove(tire);continue
      tire.attrib.update(Name=prefix+'_chained',Mesh=wheel_prefix+'_tire_chains',Mass=str(groups[0]['mass'] if groups else a['wheelMass']))
      if groups and len(groups)==2:tire.set('RearMassScale',f"{groups[1]['mass']/groups[0]['mass']:.8f}")
      tire.find('WheelFriction').set('IsIgnoreIce','true')
      tire.find('GameData/UiDesc').set('UiName','Chained winter tyres')
      continue
     tire.set('Name',prefix+('_offroad' if kept==0 else '_allterrain_'+str(kept)));kept+=1;tire.set('Mesh',wheel_prefix+'_tire');tire.set('Mass',str(groups[0]['mass'] if groups else a['wheelMass']));tire.find('WheelFriction').attrib.update(BodyFriction='1.5',BodyFrictionAsphalt='1',SubstanceFriction='1.8' if kept==1 else '1.3')
     if groups and len(groups)==2:tire.set('RearMassScale',f"{groups[1]['mass']/groups[0]['mass']:.8f}")
   elif family=='engines':
    base_torque=int(a['mass']*(18 if a['scout'] else 14))
    original_torque=float(tree[0].get('Torque'))
    for eng in tree:
     eng.set('Torque',str(round(float(eng.get('Torque'))*base_torque/original_torque)))
   elif family=='suspensions':
    for variant in tree:
     tuning=suspension_tuning(a['bro'],a['scout'],'raised' in variant.get('Name',''))
     if a['bro'].get('truckSettings',{}).get('useSuspensionCollection'):
      for kind in ('front','rear'):
       axle=next((w for w in a['wheels'] if bool(w['rear'])==(kind=='rear')),a['wheels'][0])
       tuning[kind]=wheel_suspension_tuning(a['bro'],axle,a['scout'])
       if 'raised' in variant.get('Name',''):
        tuning[kind]['Height']=f"{float(tuning[kind]['Height'])+.06:.6f}"
     for susp in variant.findall('Suspension'):
      susp.attrib.update(tuning[susp.get('WheelType','front')])
   if stock_upgrades and family in ('engines','gearboxes','winches'):
    counts[family]=append_powertrain_variants(family,tree,a,stock_upgrades,
                                               base_torque if family=='engines' else None)
   write(mod/'classes'/family/path.name.replace('rc_'+old,prefix),tree)
 if any(counts.values()):
  a['warnings'].append('SnowRunner garage options added: '+', '.join(f'{n} {family}' for family,n in counts.items() if n)+'.')
 if not fixed and wheel_prefix+'_tire_chains' not in export['meshes']:
  a['warnings'].append('Winter chains could not be fitted to the original tyre surfaces within the native mesh budget.')
 paint=prepare_paint(mod,maps,export.get('meshMaterials',{}),prefix)
 if paint:a['warnings'].append('Paint presets use source color masks where available, with inferred exterior enamel masks as a fallback. Check coverage and shared trim in the garage.')
 for rel in export['meshes']:
  tree=E.Element('CombineXMesh',Type='Truck' if rel==prefix+'_body' else 'Wheel' if rel in fixed_meshes or rel in [wheel_prefix+'_rim',wheel_prefix+'_tire',wheel_prefix+'_tire_chains'] else 'Mesh')
  if tree.get('Type')=='Mesh':tree.attrib.clear()
  if rel in fixed_meshes:sub(tree,'WheelMesh',RubberRadius=f"{fixed_meshes[rel]['rimRadius']:.8f}")
  if rel in fixed_meshes and not fixed_meshes[rel]['template']:
   invisible=texture_name('rc_track_contact','d_a')
   Image.new('RGBA',(16,16),(0,0,0,0)).save(mod/'textures'/invisible)
   sub(tree,'Material',Name='rc_track_contact',AlbedoMap=invisible,Blending='alpha',AlphaKill='true',SnowUpIntensity='0')

  for stem,attrs in maps.items():
   if stem not in export.get('meshMaterials',{}).get(rel,maps):continue
   sub(tree,'Material',**material_parameters(stem,attrs))
  if rel==wheel_prefix+'_tire_chains':
   chain_texture=texture_name('rc_chain_metal','d');metal=mod/'textures'/chain_texture;metal.parent.mkdir(parents=True,exist_ok=True)
   Image.new('RGB',(16,16),(115,120,125)).save(metal)
   sub(tree,'Material',Name='rc_chain_metal',AlbedoMap=chain_texture,ReflectivityMultiplier='.4')
  if 'rc_hydraulic_steel' in export.get('meshMaterials',{}).get(rel,[]):
   rod_texture=texture_name('rc_hydraulic_steel','d');metal=mod/'textures'/rod_texture
   Image.new('RGB',(16,16),(145,149,151)).save(metal)
   sub(tree,'Material',Name='rc_hydraulic_steel',AlbedoMap=rod_texture,ReflectivityMultiplier='.55')
  applicable={stem:variants for stem,variants in paint.items() if stem in export.get('meshMaterials',{}).get(rel,[])}
  if applicable:
   overrides=sub(tree,'MaterialOverrides')
   for stem,(original,albedo,mask) in applicable.items():
    sub(overrides,'MaterialOverride',Name='rc_original',TargetMaterialName=stem,AlbedoMap=original)
    sub(overrides,'MaterialOverride',Name='rc_paint',TargetMaterialName=stem,AlbedoMap=albedo,TintMap=mask)
  if rel==prefix+'_body' and shaft_points:
   sockets=sub(tree,'SocketPoints')
   for name,p in shaft_points:sub(sockets,'SocketPoint',Name=name,Pos=vec(p))
  write(mod/'meshes'/(rel+'.xml'),tree)
 ui_dir=mod/'ui/textures';ui_dir.mkdir(parents=True,exist_ok=True)
 preview=job/'preview.png'
 if preview.exists():im=Image.open(preview).convert('RGBA')
 else:
  im=Image.new('RGBA',(640,480));ImageDraw.Draw(im).text((40,210),a['displayName'],fill='white');a['warnings'].append('3D thumbnail rendering failed; a text placeholder was used.')
 for name,size,fit in [(prefix+'_garage',(380,110),(200,100)),(prefix+'_store',(328,458),(320,350))]:
  image=im.copy();box=image.getbbox()
  if box:image=image.crop(box)
  image.thumbnail(fit,Image.Resampling.LANCZOS);canvas=Image.new('RGBA',size);canvas.alpha_composite(image,((fit[0]-image.width)//2,(size[1]-image.height)//2));canvas.save(ui_dir/(name+'.png'))
 return mod
