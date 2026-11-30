import hashlib,json,re
from pathlib import Path
import numpy as np
from .archive import safe_name
from .bro import loads
from .capabilities import wheel_layout,merged,road_slots
from .attachments import discover,recover_anchors,recover_linked_equipment
from .equipment import recover_rotators,recover_visual_ik
from .dump_bed import recover_dump_bed, limit_lift_for_tyres, limit_lift_for_pistons
from .tracks import recover_tracks
from .chassis import recover_chassis, recover_linked_rear, exhaust_locators

def canonical(s):return re.sub('[^a-z0-9]','',s.lower())
def analyze(archives,row,job,log,cancel,experimental_tracks=False):
 job=Path(job);source=job/'source';source.mkdir(parents=True,exist_ok=True)
 raw=archives.read(row['entry']);bro=loads(raw.decode('utf-8-sig'));(source/'vehicle.bro').write_bytes(raw)
 layout=wheel_layout(bro)
 tracked=layout['kind']=='tracked'
 if tracked:
  raise ValueError('Tracked vehicles are excluded. The wheel approximation has been removed.')
 if not tracked and not layout['supported']:raise ValueError(layout['reason'])
 try:
  from .geometry import decode,require
 except ModuleNotFoundError as exc:
  if exc.name != f'{__package__}.geometry':raise
  raise ValueError('RoadCraft conversion requires the local RoadCraft mesh reader. This checkout supports RoadCraft scanning and Expeditions package export.') from exc
 source_slots=bro.get('truckSettings',{}).get('wheelSlots',[])
 slots=source_slots if tracked else road_slots(bro)
 pool=bro.get('wheelPool',{})
 wheel_entries={canonical(Path(k).stem):k for k in archives.entries if k.startswith('designer_wizard/wheels/') and k.endswith('.bro')}
 def resolve_wheel(slot):
  key=slot.get('editableWheel')
  if key not in pool:raise ValueError('Wheel pool reference not found: '+str(key))
  entry=pool[key];wheel=entry.get('wheel',{});ref=wheel.get('__type','');lookup=wheel_entries.get(canonical(ref))
  if not lookup:raise ValueError('Wheel definition is not resolvable: '+ref)
  definition=merged(loads(archives.read(lookup).decode('utf-8-sig')),wheel)
  template=definition.get('tpl')
  return safe_name(template) if template else None,float(entry.get('scale',1)),definition
 body=safe_name(row['tpl'])
 manifest=archives.extract_model(body,source);wheel_reports={}
 cancel();log('Decoding body: '+body);body_data=decode(source,body,cancel)
 if layout['kind']=='map-model':
  metadata={'id':'rcauto_'+safe_name(row['id']),'body':body,'wheel':None,'wheelLayout':'map-model',
            'hiddenNodes':bro.get('previewGeomHiding',{}).get('geomHiding',{}).get('geomObjNames',[]),
            'broSha256':hashlib.sha256(raw).hexdigest(),'sourceManifest':manifest,
            'warnings':['Static map model with source mesh, materials and collision. Rail movement and crane operation are unavailable.']}
  (job/'analysis.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
  return metadata
 def decode_model(template):
  template=safe_name(template)
  if template not in wheel_reports:
   cancel();manifest.extend(archives.extract_model(template,source));log('Decoding running gear: '+template)
   wheel_reports[template]=decode(source,template,cancel)
  return template
 data=np.load(source/(body+'.npz'));mat=data['matrices'];paths=body_data['paths']
 def frame(name):
  found=[i for i,p in enumerate(paths) if p==name or p.rsplit('|',1)[-1]==name]
  if len(found)!=1:raise ValueError(f'Ambiguous or absent frame {name!r}: {len(found)} matches')
  return found[0]
 track_specs=[]
 if tracked:
  def position(name):return mat[frame(name),3,:3][[2,1,0]].tolist()
  track_specs,wheel_slots,group=recover_tracks(bro['truckSettings'],slots,position,resolve_wheel,decode_model)
  wheel_groups=[group];wheel=None;scale=1;radius=group['radius'];wdef={'truckWheel':group}
  layout['kind']='fixed'
 else:
  choices=[resolve_wheel(slot) for slot in slots]
  for template,_,definition in choices:
   if not template:raise ValueError(f"Wheel {definition.get('__type','unknown')} has no tyre model.")
   decode_model(template)
  wheel,scale,wdef=choices[layout['groups'][0][0]]
  wheel_slots=[]
  for si,slot in enumerate(slots):
   idx=frame(slot['geomName']);p=mat[idx,3,:3][[2,1,0]]
   wheel_slots.append({'frame':idx,'name':slot['geomName'],'pos':p.tolist(),'rear':bool(slot.get('isRear',False)),
     'right':bool(p[2]<0) if abs(p[2])>.01 else bool(slot.get('isRightSided',False)),'steering':float(slot.get('steeringAngle',0)),'handbrake':bool(slot.get('isConnectedToHandbrake',False)),
     'wheelGroup':next(gi for gi,ids in enumerate(layout['groups']) if si in ids),
     'torque':slot.get('torqueType',{}).get('__value','defaults')})
  if not any(w['rear'] for w in wheel_slots) and any(w['steering'] for w in wheel_slots):
   first_steered=min(w['pos'][0] for w in wheel_slots if w['steering'])
   for w in wheel_slots:
    w['rear']=not w['steering'] and w['pos'][0]<first_steered-.05
  wheel_groups=[]
  for gi,indices in enumerate(layout['groups']):
   template,ws,definition=choices[indices[0]];template=safe_name(template);wd=np.load(source/(template+'.npz'))
   tires=[r for r in wheel_reports[template]['rows'] if 'tire' in (r['path']+' '+str(r['material'])).lower()]
   drum=(bool(bro.get('asphaltRollerSettings',{}).get('isEnabled')) or layout.get('dualDrum')) and not tires
   if drum:tires=[r for r in wheel_reports[template]['rows'] if r['material'].get('shadingMtl_Tex')]
   require(bool(tires),'No identifiable original tyre or drum geometry: '+template)
   transforms=wd['matrices']
   def wheel_points(row):
    transform=transforms[row['node']]
    return wd[row['key']+'_xyz']@transform[:3,:3]+transform[3,:3]
   radius=max(float(np.linalg.norm(wheel_points(r)[:,1:3],axis=1).max()) for r in tires)
   lateral=np.concatenate([wheel_points(r)[:,0] for r in wheel_reports[template]['rows']
                           if r['material'].get('shadingMtl_Tex')])
   mesh_width=max(0.,min(-float(lateral.min()),float(lateral.max()))*2*ws)
   require(.05<radius*ws<4,'Implausible wheel radius')
   wp=definition.get('truckWheel',{});wheel_groups.append({'template':template,'sourceScale':ws,'sourceRadius':radius,
     'radius':radius*ws,'meshWidth':mesh_width,'width':float(wp.get('width',.5))*ws,'mass':float(wp.get('mass',80)),
     'rimRadius':min(radius,float(wp.get('rimRadius',radius if drum else radius*.55)))*ws,
     'radiusOffset':0 if drum else float(wp.get('radiusOffset',.04))*ws,
     'softness':0 if drum else float(wp.get('softForceScale',.25)), 'drum':drum})
  radius=wheel_groups[0]['sourceRadius']
 bounds=[]
 for r in body_data['rows']:
  if not r['material'].get('shadingMtl_Tex'):continue
  xyz=data[r['key']+'_xyz']@mat[r['node'],:3,:3]+mat[r['node'],3,:3];bounds.extend([xyz.min(0),xyz.max(0)])
 bounds=np.array(bounds);bounds=[bounds.min(0)[[2,1,0]].tolist(),bounds.max(0)[[2,1,0]].tolist()]
 axle_count=len({round(w['pos'][0],2) for w in wheel_slots});scout='SCOUT' in row.get('category','')
 moving=any(word in row.get('category','') for word in ('CRANE','DUMP','ROLLER','PAVER','HARVEST','FORWARDER')) or bool(bro.get('craneSettings',{}).get('isEnabled',False)) or bool(bro.get('dumpConstraintSettings'))
 warnings=['Automatic prototype: driving, load balance, gauges and light calibration require an in-game check.',
  'Body mass is estimated; RoadCraft rigid-body mass layout is not yet decoded.']
 if len(slots)<len(source_slots):
  warnings.append('An implement-only fake wheel was excluded from the driving chassis.')
 for w in wheel_slots:w['radius']=wheel_groups[w['wheelGroup']]['radius']
 if len(wheel_slots)==3:
  points=np.array([w['pos'] for w in wheel_slots])[:,[0,2]]
  u,v=points[1:]-points[0]
  require(abs(u[0]*v[1]-u[1]*v[0])>.10,'Three wheel contacts do not form a stable support triangle.')
 linked=None if tracked else recover_linked_rear(bro,paths,mat,wheel_slots)
 if linked:
  layout['kind']='fixed'
  warnings.append('Source tractor and trailer have separate physics bodies and a permanent articulated coupling.')
  linked['equipment']=recover_linked_equipment(bro,body_data,data,wheel_slots,linked,warnings)
  if linked['equipment']['ramps'] or linked['equipment']['anchors']:
   warnings.append('Linked equipment retains supported folding ramps and stabilizers. Processing machinery stays in its source rest pose.')
 if layout['kind']=='fixed':
  warnings.append('This layout uses fixed wheel classes to preserve its source wheel types. Garage tyre upgrades are unavailable.')
 if tracked:warnings.append('Experimental running gear uses static source tread loops and hidden steering wheels. Belt motion and skid steering are unavailable.')
 if any(g['drum'] for g in wheel_groups):
  warnings.append('The source drum rolls on its original chassis. RoadCraft asphalt compaction is unavailable.')
 attachments,attachment_notes,hidden=discover(bro,body_data,data,wheel_slots);warnings+=attachment_notes
 dump=recover_dump_bed(bro,paths,mat)
 if dump:
  limit_lift_for_tyres(dump,body_data,data,wheel_slots,wheel_groups)
  limit_lift_for_pistons(dump,body_data,data)
  attachments['dump']=dump
 articulation=None if linked or tracked else recover_chassis(bro,paths,mat,wheel_slots)
 chassis_anchors={}
 if not linked and not any(spec.get('anchors') for spec in attachments.values()):
  definitions,anchors,_=recover_anchors(bro,body_data,data,wheel_slots,'RC_ROOT_cdt',warnings)
  if anchors:
   chassis_paths=[p for p in paths if p.lower().endswith(('|bonebody_cdt','|bonechassis_cdt'))]
   physical={p.rsplit('|',1)[-1]:'RC_ROOT_cdt' for p in chassis_paths}
   for definition in definitions:
    path=paths[definition['source']]
    if articulation and path.startswith(articulation['rear']+'|') and not path.startswith(articulation['carrier']+'|'):
     if definition['parent']=='RC_ROOT_cdt':definition['parent']=articulation['frame']
    physical[path.rsplit('|',1)[-1]]=definition['name']
   visual,ik,markers=recover_visual_ik(bro,paths,mat,physical,'RC_CHASSIS_LINK')
   chassis_anchors={'anchorDefinitions':definitions,'anchors':anchors,'visualDefinitions':visual,'ik':ik,'ikEffectors':markers}
   warnings.append('Source chassis stabilizers have a standalone deploy and retract control.')
 if layout.get('dualDrum'):
  require(articulation is not None,'Full-width drums require a recoverable steering hinge.')
  require(all(abs(w['pos'][2])<.15 and wheel_groups[w['wheelGroup']]['drum'] for w in wheel_slots)
          and abs(wheel_slots[0]['pos'][0]-wheel_slots[1]['pos'][0])>.5,
          'Expected separate full-width drums on the chassis centerline.')
  for g in wheel_groups:
   g['width']*=.5
   g['mass']*=.5
   g['drumHalfOffset']=g['width']*.5
  wheel_slots=[dict(w,pos=[*w['pos'][:2],sign*wheel_groups[w['wheelGroup']]['drumHalfOffset']],right=sign<0)
               for w in wheel_slots for sign in (1,-1)]
  warnings.append('Each full-width drum uses two side-by-side contacts for lateral support.')
 rotators=[r for r in recover_rotators(bro,paths,mat) if not any(r['source'] in spec['sourceIndices'] for spec in attachments.values())]
 if rotators:
  warnings.append('Engine-driven source rotators are mapped to native animation.')
  if any('mixer' in paths[r['source']].lower() for r in rotators):
   warnings.append('The mixer drum rotates. SnowRunner has no RoadCraft concrete production gameplay.')
 if articulation:warnings.append('Source articulated steering converted to a native powered hinge. Steering and joint clearance need a driving check.')
 if dump:
  equipment='dump bed and tailgate' if dump['gate'] is not None else 'dump bed'
  warnings.append(f'Powered {equipment} generated from source pivots. Travel, controls and clearance require an in-game check.')
 elif bro.get('dumpConstraintSettings'):warnings.append('Source dump rig does not match a supported bed and tailgate layout; its bed stays fixed.')
 elif moving and not attachments and not rotators:warnings.append('Special equipment is preserved visually in its rest pose; its machinery controls are not converted by the generic adapter.')
 if 'crane' in attachments:warnings.append('Automatic crane/anchor adapter generated from source frames; its motion and lifting require runtime checks.')
 metadata={'id':'rcauto_'+safe_name(row['id']), 'sourceId':row['id'],'displayName':row['id'].replace('_',' ').title(),
  'body':body,'wheel':wheel,'sourceWheelScale':scale,'wheelRadius':radius*scale,'unitWheelRadius':radius,
  'wheelLayout':layout['kind'],'wheelGroups':wheel_groups,
  'rotators':rotators,'tracks':track_specs,
  'attachments':attachments,'chassisAnchors':chassis_anchors,'hiddenNodes':hidden,'articulation':articulation,'linkedRear':linked,'exhaustOutlets':exhaust_locators(paths,mat),
  'wheelWidth':float(wdef.get('truckWheel',{}).get('width',.5)),'wheelMass':float(wdef.get('truckWheel',{}).get('mass',80)),
  'wheels':wheel_slots,'bounds':bounds,'scout':scout,'mass':max(1400,axle_count*(1100 if scout else 4500)),
  'fuel':bro.get('fuelSettings',{}).get('maxFuelTankVolume',80 if scout else 300),'broSha256':hashlib.sha256(raw).hexdigest(),
  'sourceManifest':manifest,'warnings':warnings,'equipment':moving,'bro':bro}
 (job/'analysis.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8');return metadata
