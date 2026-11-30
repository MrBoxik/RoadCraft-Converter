"""Derive attachment adapters from source frames/settings; no per-vehicle draw IDs."""
import re

import numpy as np

from .equipment import recover_pump,recover_visual_ik
from .machinery import add_grapple

def vec(v):return np.array([v.get(k,0) for k in 'xyz'],dtype=float) if isinstance(v,dict) else np.array(v,dtype=float)

def discover(bro,report,data,wheels):
 paths=report['paths'];m=data['matrices'];notes=[];result={}
 def frame(name):
  hits=[i for i,p in enumerate(paths) if p==name or p.rsplit('|',1)[-1].casefold()==name.casefold()]
  if len(hits)!=1:raise ValueError(f'Attachment frame {name}: expected one, found {len(hits)}')
  return hits[0]
 def descendants(ids):return sorted({i for i,p in enumerate(paths) if any(p==paths[j] or p.startswith(paths[j]+'|') for j in ids)})
 def pos(i):return m[i,3,:3][[2,1,0]]
 crane=bro.get('craneSettings') or {}
 logging=bro.get('logCraneSettings') or {}
 if not crane.get('isEnabled') and logging.get('isEnabled'):
  crane={'isEnabled':True,'propCraneIK':logging.get('propLogCraneIK',{})}
  names=crane['propCraneIK'].get('bodyNames',[])
  if names:
   crane['winchSettings']={'winchSource':{'bodyName':names[-1],
     'offsetInBodySpace':crane['propCraneIK'].get('effectorAttachOffset',{})}}
  notes.append('Logging boom translated to native crane joints.')
 if crane.get('isEnabled'):
  try:
   source_ik=crane.get('propCraneIK',{})
   names=source_ik.get('bodyNames',[])
   if len(names) not in (4,5):raise ValueError('No supported tower and boom chain')
   chain=[frame(n) for n in names]
   if any(not paths[child].startswith(paths[parent]+'|') for parent,child in zip(chain,chain[1:])):
    raise ValueError('Crane bodies do not form a single parent chain')
   tower,boom,first_arm=chain[1:4]
   wheel_names={slot['geomName'] for slot in bro.get('truckSettings',{}).get('wheelSlots',[])}
   wheel_paths=[paths[w['frame']] for w in wheels if 'frame' in w]
   if not wheel_paths:wheel_paths=[p for p in paths if p.rsplit('|',1)[-1] in wheel_names]
   base_path=paths[chain[0]]
   def under_base(path):return path==base_path or path.startswith(base_path+'|')
   chassis_markers={bro.get('driverBone'),bro.get('cockpitCameraSettings',{}).get('attachmentBone','_cockpit_camera')}
   colliders=[r['path'] for r in report.get('rows',[]) if not r['material'].get('shadingMtl_Tex')]
   separate_base=bool(wheel_paths) and not any(map(under_base,wheel_paths))
   if any(under_base(p) and p.rsplit('|',1)[-1] in chassis_markers for p in paths) or (
       colliders and all(map(under_base,colliders))):
    separate_base=False
   if any('frame' not in w for w in wheels):
    # Synthetic track contacts don't own source frames. Keep the track
    # carrier with the chassis, even when the crane's base is a branch.
    separate_base=False
   origin=pos(chain[0] if separate_base else tower);defs=[]
   ik_system=source_ik.get('ikSystem',{})
   # The solver's velocity settings describe capabilities, not joint types.
   # A four-body logging chain ends in a folding arm; five-body logging
   # chains add a telescopic stage after that arm.
   telescopic=(len(names)==5) if logging.get('isEnabled') else (bool(ik_system.get('maxPrismaticConstraintVelocity')) or not ik_system.get('maxHingeConstraintVelocityInDegPerSecond'))
   for j,idx in enumerate(chain[1:]):
    role='tower' if j==0 else 'boom' if j==1 else 'extension' if idx==chain[-1] and telescopic else 'knuckle'
    defs.append({'source':idx,'name':'RC_CRANE_'+str(j),'parent':'RC_CRANE_ROOT_cdt' if j==0 else 'RC_CRANE_'+str(j-1),'physical':True,'role':role})
   roots=chain[1:]+([chain[0]] if separate_base else []);ik=[]
   anchor_defs,anchors,anchor_roots=recover_anchors(bro,report,data,wheels,'RC_CRANE_ROOT_cdt',notes)
   defs.extend(anchor_defs);roots.extend(anchor_roots)
   winch=crane.get('winchSettings',{}).get('winchSource',{});hook_idx=frame(winch.get('bodyName',names[-1]));hook=(vec(winch.get('offsetInBodySpace',{}))@m[hook_idx,:3,:3]+m[hook_idx,3,:3])[[2,1,0]]
   direction=pos(first_arm)-pos(boom);length=float(np.linalg.norm(direction))
   axis=np.cross(direction,[0,1,0])
   if np.linalg.norm(axis)<.01:raise ValueError('Crane boom has no usable horizontal direction')
   axis/=np.linalg.norm(axis)
   for definition in defs:
    if definition.get('role')!='knuckle':continue
    joint=chain.index(definition['source'])
    incoming=pos(chain[joint])-pos(chain[joint-1])
    outgoing=(pos(chain[joint+1]) if joint+1<len(chain) else hook)-pos(chain[joint])
    incoming-=axis*np.dot(axis,incoming);outgoing-=axis*np.dot(axis,outgoing)
    if min(np.linalg.norm(incoming),np.linalg.norm(outgoing))<.05:continue
    straighten=float(np.degrees(np.arctan2(np.dot(axis,np.cross(outgoing,incoming)),np.dot(outgoing,incoming))))
    # A folded source arm can need almost half a turn to straighten.
    # Preserve clearance around that pose instead of imposing a 70-degree
    # elbow stop that traps the native IK inside the transport position.
    limits=[min(-8,straighten-8),max(8,straighten+8)] if abs(straighten)>100 else [min(-95,straighten-15),max(70,straighten+15)]
    definition['limits']=[max(-180,limits[0]),min(180,limits[1])]
    definition['straightenAngle']=straighten
   extension=pos(chain[-1])-pos(chain[-2])
   extension_length=float(np.linalg.norm(extension))
   extension=extension/extension_length if extension_length>.01 else direction/length
   result['crane']={'root':'RC_CRANE_ROOT_cdt','origin':origin.tolist(),'definitions':defs,'sourceIndices':descendants(roots),'ik':[],'ikEffectors':[],'anchors':anchors,'hook':(hook-origin).tolist(),'hookFrame':'RC_CRANE_'+str(names[1:].index(winch.get('bodyName',names[-1]))),'boomAxis':axis.tolist(),'extensionAxis':extension.tolist(),'travel':max(1,min(7.5,max(length,extension_length)*.8))}
   result['crane']['mountPath']=paths[chain[0]]
   result['crane']['endOffset']=(hook-pos(chain[-1])).tolist()
   if logging.get('isEnabled'):
    if add_grapple(bro,paths,m,result['crane']):
     notes.append('Source grapple jaws have physical collision and open/close controls. Log holding requires a gameplay check.')
    else:notes.append('Grapple remains fixed because its jaw controller or pivots could not be resolved.')
   # Recover visual links after all moving physical bodies exist. Grabber
   # and jack linkages can attach to those bodies just like boom pistons.
   spec=result['crane']
   physical={paths[d['source']].rsplit('|',1)[-1]:d['name'] for d in spec['definitions'] if d.get('physical')}
   visual_defs,spec['ik'],spec['ikEffectors']=recover_visual_ik(bro,paths,m,physical)
   jaw_rotations={jaw['frame']:np.array(jaw['openRotation']) for jaw in spec.get('grapple',{}).get('jaws',[])}
   for link in spec['ik']:
    if link['target'] in jaw_rotations:
     link['offset']=(np.array(link['offset'])@jaw_rotations[link['target']]).tolist()
   spec['definitions'].extend(visual_defs)
   spec['sourceIndices']=descendants([*roots,*(d['source'] for d in visual_defs)])
   cameras=[i for i,p in enumerate(paths) if p.rsplit('|',1)[-1]=='_equipment_cockpit_camera']
   if len(cameras)==1:result['crane']['camera']={'pos':(pos(cameras[0])-origin).tolist(),'direction':m[cameras[0],2,:3][[2,1,0]].tolist()}
  except (ValueError,KeyError) as e:
   result.pop('crane',None)
   notes.append('Crane remains fixed: '+str(e))
 pump=bro.get('concretePaverSettings',{})
 if pump.get('isEnabled') and pump.get('armSequentialChain'):
  try:
   result['pump']=recover_pump(bro,paths,m,frame)
   anchor_defs,anchors,anchor_roots=recover_anchors(bro,report,data,wheels,result['pump']['root'],notes)
   result['pump']['definitions'].extend(anchor_defs)
   result['pump']['anchors']=anchors
   spec=result['pump']
   physical_defs=[d for d in spec['definitions'] if d.get('physical')]
   physical={paths[d['source']].rsplit('|',1)[-1]:d['name'] for d in physical_defs}
   visual_defs,spec['ik'],spec['ikEffectors']=recover_visual_ik(bro,paths,m,physical,'RC_PUMP_HYDRAULIC')
   spec['definitions']=physical_defs+visual_defs
   spec['sourceIndices']=descendants([d['source'] for d in spec['definitions']])
   notes.append('Concrete pump deploys and slews its boom. RoadCraft concrete pouring is unavailable in SnowRunner.')
  except (KeyError,ValueError) as e:
   result.pop('pump',None)
   notes.append('Concrete pump remains fixed: '+str(e))
 cargo=bro.get('cargoSettings') or {};box=bro.get('cargoConstraint') or {}
 if cargo.get('isEnabled') and box.get('internalConstraintAreaSize'):
  try:
   root=frame(cargo['firstCargoSlotBone']);reference=frame(box['constraintBone']);size=vec(box['internalConstraintAreaSize']);offset=vec(box.get('internalConstraintAreaOffset',{}));center=(offset+size/2)@m[reference,:3,:3]+m[reference,3,:3];center=center[[2,1,0]];floor=(np.array([offset[0]+size[0]/2,offset[1],offset[2]+size[2]/2])@m[reference,:3,:3]+m[reference,3,:3])[[2,1,0]]
   count=max(1,min(4,int(size[2]/2.2)));step=2.2;first=floor.copy();first[0]+=(count-1)*step/2;first[1]=max(first[1],pos(root)[1])+.04
   visual_nodes=sorted({row['node'] for row in report['rows'] if row['path'].rsplit('|',1)[-1].lower() in ('sideboard','flatbed','cargo_bed')})
   result['cargo']={'root':'RC_CARGO_ROOT_cdt','origin':pos(root).tolist(),'definitions':[],'sourceIndices':descendants([root]),'visualNodes':visual_nodes,'slotCount':count,'slotFirst':(first-pos(root)).tolist(),'slotStep':[-step,0,0],'sourceBedLength':float(size[2])}
  except (ValueError,KeyError) as e:notes.append('Cargo packing is unavailable: '+str(e))
 hidden=(bro.get('previewGeomHiding') or {}).get('geomHiding',{}).get('geomObjNames',[])
 return result,notes,hidden


def recover_linked_equipment(bro, report, data, wheels, linked, notes):
 paths=report['paths'];base=linked['path']+'|';frame=linked['frame']
 def leaf(path):return path.rsplit('|',1)[-1]
 def key(value):return re.sub('[^a-z0-9]','',value.lower())
 pivots={}
 for index,path in enumerate(paths):
  if not path.startswith(base):continue
  match=re.fullmatch(r'Bone(Ramp\w+|Leg(?:Rot|Prism))_cdt',leaf(path),re.I)
  if not match:continue
  joint=key(match[1])
  if joint.startswith('leg'):
   if not any(re.fullmatch(r'BoneRamp\w+_cdt',parent,re.I) for parent in path.split('|')[:-1]):
    continue
   joint='ramp'+joint[3:]
  pivots.setdefault(joint,[]).append(index)
 stages=[];definitions={}
 for name,chain in bro.get('constraintControllerSettings',{}).get('constraintSequentialChains',{}).items():
  if 'ramp' not in name.lower():continue
  for stage in chain.get('links',{}).values():
   moves={}
   for control in stage.get('constraints',[]):
    joint=key(control.get('constraintName',''))
    candidates=pivots.get(joint,[])
    if len(candidates)!=1:continue
    index=candidates[0]
    angular=control.get('isAngular',False)
    target=float(control.get('maxAngle' if angular else 'maxPosition',0))
    if not target:continue
    point=data['matrices'][index,3,:3]
    if angular:
     # The support leg uses its authored hinge plane. The bed hinges
     # are lengthwise for side panels and across the chassis at the tail.
     if joint=='ramprot':
      direction=-data['matrices'][index,1,:3][[2,1,0]]
      axis=(direction/np.linalg.norm(direction)).tolist()
     elif 'left' in joint or 'right' in joint:
      axis=[1 if point[0]>linked['pivot'][2] else -1,0,0]
     else:axis=[0,0,1]
    else:
     parent=paths[index].rsplit('|',1)[0]
     if parent not in paths:continue
     direction=(point-data['matrices'][paths.index(parent),3,:3])[[2,1,0]]
     length=np.linalg.norm(direction)
     if length<.02:continue
     axis=(direction/length*np.sign(target)).tolist()
    label=f'RC_RAMP_{index}_cdt'
    definitions[index]={'source':index,'name':label,'axis':axis,'target':target,
                        'jointType':'Hinge' if angular else 'Prismatic',
                        'speed':abs(float(control.get('angularSpeed' if angular else 'speed',20 if angular else .3)))}
    moves[label]=target
   if moves:stages.append(moves)
 for index,definition in definitions.items():
  parent=paths[index].rsplit('|',1)[0]
  definition['parent']=next((d['name'] for i,d in definitions.items() if paths[i]==parent),frame)
 definitions=sorted(definitions.values(),key=lambda d:paths[d['source']].count('|'))
 anchor_defs,anchors,_=recover_anchors(bro,report,data,wheels,frame,notes)
 anchor_defs=[d for d in anchor_defs if paths[d['source']].startswith(base)]
 drop_frames={d['name'] for d in anchor_defs}
 anchors=[anchor for anchor in anchors if anchor['a'] in drop_frames and anchor['b'] in drop_frames]
 physical={leaf(paths[d['source']]):d['name'] for d in definitions+anchor_defs}
 visual,ik,effectors=recover_visual_ik(bro,paths,data['matrices'],physical,'RC_TRAILER_LINK')
 return {'ramps':definitions,'stages':stages,'anchorDefinitions':anchor_defs,'anchors':anchors,
         'visualDefinitions':visual,'ik':ik,'ikEffectors':effectors}


def recover_anchors(bro, report, data, wheels, parent, notes):
 """Recover one- and two-stage stabilizers independently of the boom."""
 paths = report['paths']
 matrices = data['matrices']
 definitions, anchors, roots = [], [], []
 settings=bro.get('anchorsSettings', {})
 if settings.get('isEnabled') is False or not settings.get('anchors'):
  return definitions, anchors, roots
 ground = min(w['pos'][1] - w.get('radius', .6) for w in wheels)
 sequences=bro.get('previewConstraintMotorValueChanger',{}).get('changer',{}).get('sequences',{})
 opening={item['constraintName']:item['targetValue'] for name,sequence in sequences.items() if name.lower() in ('open','deploy')
          for item in sequence.get('data',[]) if 'constraintName' in item and 'targetValue' in item}

 def anchor_frame(name):
  def normalize(value):
   value = re.sub(r'[^a-z0-9]', '', value.lower())
   value = value.removeprefix('bone').removesuffix('cdt')
   value = value.replace('legpush','pushleg')
   value = re.sub(r'^anchor([lr])(\d+)$',lambda m: 'leg'+{'l':'left','r':'right'}[m[1]]+m[2],value)
   value = re.sub(r'frontl+eft', 'fl', value)
   value = re.sub(r'frontr+ight', 'fr', value)
   value = re.sub(r'rearl+eft', 'rl', value)
   return re.sub(r'rearr+ight', 'rr', value)
  matches = [i for i, path in enumerate(paths)
             if path.lower().endswith('_cdt') and normalize(path.rsplit('|', 1)[-1]) == normalize(name)]
  if len(matches) != 1:
   raise ValueError(f'could not resolve stabilizer frame {name}')
  return matches[0]

 def pos(index):
  return matrices[index, 3, :3][[2, 1, 0]]

 for i, anchor in enumerate(settings['anchors']):
  try:
   controls = anchor['anchorConstraints']
   interlocked = False
   if len(controls)==4:
    lock,hinge,latch,slide=controls
    hinge_name,slide_name=hinge['constraintName'],slide['constraintName']
    base,suffix=hinge_name.rsplit('_',1)
    if (suffix.lower()!='hinge' or slide_name.lower()!=base.lower()+'_prismatic'
        or not hinge.get('isAngular') or slide.get('isAngular')
        or [lock['constraintName'].lower(),latch['constraintName'].lower()]!=[
            base.lower()+'_lock_open',base.lower()+'_lock_closed']):
     raise ValueError('unrecognized four-stage stabilizer sequence')
    indices=[anchor_frame(base+'_A'),anchor_frame(base+'_B')]
    if not paths[indices[1]].startswith(paths[indices[0]]+'|'):
     raise ValueError('stabilizer slide is outside the hinge hierarchy')
    controls=[hinge,slide]
    interlocked=True
   elif len(controls) in (1, 2):
    indices=[anchor_frame(c['constraintName']) for c in controls]
   else:
    raise ValueError('unrecognized stabilizer sequence')
   drop_index = indices[-1]
   pad_paths = [j for j,p in enumerate(paths) if p.rsplit('|',1)[0] == paths[drop_index]
                and p.lower().endswith('_c_cdt')]
   pad = pad_paths[0] if len(pad_paths)==1 else drop_index
   pad_ids = [j for j,p in enumerate(paths) if p == paths[pad] or p.startswith(paths[pad]+'|')]
   pad_points = []
   for row in report['rows']:
    key = row['key']
    ids = data.get(key+'_bones')
    if ids is not None and row['material'].get('shadingMtl_Tex'):
     mask = (np.isin(ids, pad_ids) & (data[key+'_weights'] > 127)).any(1)
    elif row['node'] in pad_ids:
     mask = slice(None)
    else:
     continue
    xyz = data[key+'_xyz'][mask]
    if len(xyz):
     transform = matrices[row['node']]
     pad_points.append((xyz@transform[:3,:3]+transform[3,:3])[:,[2,1,0]])
   points=np.concatenate(pad_points) if pad_points else pos(pad)[None,:]
   lowest=float(points[:,1].min())
   max_drop = abs(float(controls[-1].get('maxPosition', .5)))
   if max_drop <= 0:
    raise ValueError('no jack travel')
   prefix = f'RC_ANCHOR_{i}'
   drop_frame = prefix+'_B_cdt'
   deploy = None
   drop_axis = np.array([0., -1., 0.])
   if len(indices) == 2:
    stage, jack = indices
    stage_control = controls[0]
    extension = prefix+'_A_cdt'
    side = 1 if pos(stage)[2] >= 0 else -1
    if stage_control.get('isAngular'):
     limit=float(stage_control.get('maxAngle',0))
     angle=float(opening.get(stage_control['constraintName'],limit))
     if not angle:
      raise ValueError('no swing travel')
     if interlocked:
      try:
       axis,target,drop_axis,down_component,lowest=folding_leg_pose(matrices,stage,jack,points,angle)
      except ValueError:
       if abs(limit)<=abs(angle):raise
       axis,target,drop_axis,down_component,lowest=folding_leg_pose(matrices,stage,jack,points,limit)
     else:
      # These source stabilizer carriers swing laterally with a vertical jack.
      axis,target=[0.,1.,0.],-angle
     deploy = {'frame':extension,'type':'Hinge','axis':axis,'target':target}
    else:
     limit=abs(float(stage_control.get('maxPosition',.5)))
     travel=min(2.5,limit,abs(float(opening.get(stage_control['constraintName'],limit))))
     if travel <= 0:
      raise ValueError('no beam travel')
     deploy = {'frame':extension,'type':'Prismatic','axis':[0,0,side],'target':travel}
    definitions.append({'source':stage,'name':extension,'parent':parent,'physical':True,'role':'anchor_a'})
    drop_parent = extension
   else:
    # Diagonal telescopic jacks have an inclined source slide direction.
    up = matrices[drop_index,1,:3][[2,1,0]]
    if abs(up[1]) > .35:
     drop_axis = -up*np.sign(up[1])/np.linalg.norm(up)
    drop_parent = parent
   if not interlocked:down_component=abs(drop_axis[1])
   drop=max(min(.025,max_drop),min(max_drop,(lowest-ground+.025)/down_component))
   definitions.append({'source':drop_index,'name':drop_frame,'parent':drop_parent,'physical':True,'role':'anchor_b'})
   if pad != drop_index:
    definitions.append({'source':pad,'name':prefix+'_C_cdt','parent':drop_frame,'physical':True,'role':'pad'})
   roots.extend(indices)
   anchors.append({'a':deploy['frame'] if deploy else drop_frame,'b':drop_frame,'deploy':deploy,
                   'axis':drop_axis.tolist(),'drop':drop,'maxDrop':max_drop})
   if interlocked:
    notes.append(f'Stabilizer {i+1}: folding and extension converted. Source latch interlocks stay fixed.')
  except (KeyError,ValueError) as exc:
   notes.append(f'Stabilizer {i+1} stays fixed: {exc}')
 return definitions, anchors, roots


def folding_leg_pose(matrices, stage, jack, points, angle):
 """Find the source hinge axis and signed swing that put the foot down and out."""
 pivot=matrices[stage,3,:3][[2,1,0]]
 tip=matrices[jack,3,:3][[2,1,0]]
 side=np.sign(pivot[2])
 foot=points.mean(0)-pivot
 stowed_axis=tip-pivot
 if np.linalg.norm(stowed_axis)<.05:
  raise ValueError('coincident stabilizer hinge and slide')
 stowed_axis/=np.linalg.norm(stowed_axis)
 choices=[]
 for axis in matrices[stage,:3,:3][:,[2,1,0]]:
  if np.linalg.norm(axis)<.5 or abs(axis[1])>.35:
   continue
  axis=axis/np.linalg.norm(axis)
  for target in (-abs(angle),abs(angle)):
   # The source axes are reflected into SnowRunner model coordinates.
   theta=np.radians(-target)
   c,s=np.cos(theta),np.sin(theta)
   rotation=np.eye(3)*c+np.cross(axis,np.eye(3))*s+np.outer(axis,axis)*(1-c)
   placed=foot@rotation
   if placed[1]>=-.05 or side*placed[2]<-.05:
    continue
   lowest=float(((points-pivot)@rotation+pivot)[:,1].min())
   down_axis=stowed_axis@rotation
   down=-down_axis[1]
   if down>.25:
    choices.append((placed[1]-.25*side*placed[2],axis.tolist(),target,stowed_axis,down,lowest))
 if not choices:
  raise ValueError('no supported outward hinge swing')
 return min(choices,key=lambda choice:choice[0])[1:]
