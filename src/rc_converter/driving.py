"""Source-to-native driving adapters, shared by every automatic conversion."""
from collections import defaultdict
import re

import numpy as np


def driver_pose(steering,scout,source_seat=None):
 """Fit the closest native driver animation to the recovered grip plane."""
 axis=np.asarray(steering.get('axis',[1,0,0]),dtype=float)
 inclination=abs(axis[1])/max(np.linalg.norm(axis),1e-8)
 grip=np.asarray(steering.get('gripPos',steering['pos']),dtype=float)
 # Stock animation families differ in both inclination and arm reach.
 profiles={'Scout':(.35,[.306,.387,-.003]),'Truck':(.63,[.383,.327,-.007]),
           'HeavyTruck':(.86,[.386,.345,.001])}
 candidates=['Scout','Truck'] if scout else ['Truck','HeavyTruck']
 source=np.asarray(source_seat) if source_seat is not None else None
 best=None
 for name in candidates:
  tilt,offset=profiles[name]
  inferred=grip-offset
  distance=float(np.linalg.norm(source-inferred)) if source is not None else 0
  score=abs(inclination-tilt)+min(distance,.3)*.3
  if best is None or score<best[0]:
   seat=inferred if distance>.12 or source is None else inferred*.7+source*.3
   best=(score,name,seat)
 return {'animation':best[1],'pos':best[2].tolist(),'wheel':grip.tolist()}


def recover_driver_seat(bro,paths,matrices):
 offset=bro.get('driverBoneOffset')
 bone=bro.get('driverBone')
 if isinstance(offset,dict) and bone:
  indices=[i for i,path in enumerate(paths) if path.rsplit('|',1)[-1]==bone]
  if len(indices)==1:
   matrix=matrices[indices[0]]
   local=np.asarray([offset.get(k,0) for k in 'xyz'],dtype=float)
   return (local@matrix[:3,:3]+matrix[3,:3])[[2,1,0]].tolist()
 camera=bro.get('cockpitCameraSettings',{}).get('attachmentBone','_cockpit_camera')
 matches=[p for p in paths if p.rsplit('|',1)[-1]==camera]
 if not isinstance(offset,dict) or len(matches)!=1:return None
 # The cockpit locator's closest physical ancestor supplies the cab space.
 parts=matches[0].split('|')
 for length in range(len(parts)-1,0,-1):
  if not parts[length-1].lower().endswith('_cdt'):continue
  parent='|'.join(parts[:length])
  if paths.count(parent)!=1:return None
  matrix=matrices[paths.index(parent)]
  local=np.asarray([offset.get(k,0) for k in 'xyz'],dtype=float)
  cockpit=matrices[paths.index(matches[0]),3,:3]
  return (local@matrix[:3,:3]+cockpit)[[2,1,0]].tolist()
 return None


def suspension_tuning(bro,scout,raised=False):
 """Retain the source rear/front spring ratio without copying its rest lift."""
 spec=bro.get('truckSettings',{}).get('suspensionSet',{})
 front=spec.get('front',{});rear=spec.get('rear',{}) if spec.get('rearDiffers') else front
 spring=float(front.get('strength',0));ratio=float(rear.get('strength',spring))/spring if spring>0 else 1
 ratio=max(.6,min(2.5,ratio));base=.014 if scout else .055
 result={}
 for kind,mult,source in [('front',1,front),('rear',ratio,rear)]:
  damping=max(.35,min(.65,float(source.get('damping',.3))+.10))
  # The wheel sockets are authored at the source rest position. Allow
  # enough compression for load support while respecting axle-specific travel.
  compression=max(.12,min(.33,abs(float(source.get('min',-.25)))))
  droop=max(.10,min(.30,float(source.get('max',.18))))
  source_strength=float(source.get('strength',0))
  floor=(.012 if scout else .045)
  strength=max(floor,base*mult,source_strength)
  # A heavily sprung axle needs additional ride height to keep its bump
  # travel under load. Limit the compensation to the available droop.
  lift=max(.04,min(.09,float(source.get('height',.12))*.4)) if source_strength>=.065 else .04
  if raised:lift+=.06
  result[kind]={'Height':f'{lift:.4f}','Strength':f'{strength*(1.12 if raised else 1):.6f}',
                'Damping':f'{damping:.6f}','SuspensionMin':f'{-compression:.4f}','SuspensionMax':f'{droop:.4f}'}
 return result


def wheel_suspension_tuning(bro,wheel,scout):
 """Use each authored axle collection instead of its inactive legacy set."""
 settings=bro.get('truckSettings',{})
 if not settings.get('useSuspensionCollection'):
  return suspension_tuning(bro,scout)['rear' if wheel['rear'] else 'front']
 slots=[slot for slot in settings.get('wheelSlots',[]) if slot.get('geomName')==wheel['name']]
 if len(slots)!=1:raise ValueError('Cannot resolve suspension for wheel '+wheel['name'])
 name=slots[0].get('suspensionCollectionItem')
 source=settings.get('suspensionCollection',{}).get(name)
 if not isinstance(source,dict):raise ValueError('Missing source suspension collection: '+str(name))
 values={'Height':float(source.get('height',0)),
         'Strength':float(source.get('strength',.014 if scout else .055)),
         'Damping':float(source.get('damping',.4)),
         'SuspensionMin':float(source.get('min',-.25)),
         'SuspensionMax':float(source.get('max',.18))}
 if not all(np.isfinite(v) for v in values.values()) or values['Strength']<=0 or values['SuspensionMin']>values['SuspensionMax']:
  raise ValueError('Invalid source suspension collection: '+str(name))
 return {key:f'{value:.6f}' for key,value in values.items()}


def fixed_wheel_setup(analysis):
 """Return per-wheel XML tuning and vertical socket corrections."""
 wheels=analysis['wheels']
 setup=[wheel_suspension_tuning(analysis['bro'],wheel,analysis['scout']) for wheel in wheels]
 corrections=[0.0]*len(wheels)
 if not analysis.get('linkedRear'):
  return setup,corrections

 groups=analysis['wheelGroups']
 def contact(index):
  wheel=wheels[index]
  tyre=groups[wheel['wheelGroup']]
  return wheel['pos'][1]-float(setup[index]['Height'])-tyre['radius']+tyre['radiusOffset']

 tractor=[i for i,wheel in enumerate(wheels) if not wheel.get('linked')]
 trailer=[i for i,wheel in enumerate(wheels) if wheel.get('linked')]
 if not tractor or not trailer:
  return setup,corrections
 # Preserve the authored axle spacing and keep the trailer level at the
 # coupling by lining up its unloaded rolling plane with the tractor.
 offset=float(np.median([contact(i) for i in tractor])-np.median([contact(i) for i in trailer]))
 if abs(offset)<=.30:
  for index in trailer:
   corrections[index]=offset
 # A rigid multi-axle tractor has no way to maintain contact when
 # the trailer applies tongue load or one tyre crosses uneven terrain.
 if len({round(wheels[i]['pos'][0],2) for i in tractor})>2:
  for index in tractor:
   attrs=setup[index]
   if float(attrs['SuspensionMin'])==float(attrs['SuspensionMax'])==0:
    attrs.update(SuspensionMin='-.06',SuspensionMax='.06')
 return setup,corrections


def native_wheel_torques(wheels):
 """Preserve free wheels and keep the default drive axle available."""
 driven=[wheel for wheel in wheels if not wheel.get('linked') and wheel.get('torque')!='none']
 permanent=any(wheel.get('torque','defaults') in ('default','defaults') for wheel in driven)
 return ['none' if wheel.get('linked') or wheel.get('torque')=='none'
         else 'full' if permanent and wheel.get('torque')=='full' else 'default'
         for wheel in wheels]


def water_intake(bro,paths,matrices):
 """Source drowning probe expressed in the native truck's identity root."""
 spec=bro.get('propUnderwaterSettings',{});name=spec.get('chekerAttachBody')
 matches=[i for i,p in enumerate(paths) if p.rsplit('|',1)[-1]==name]
 if len(matches)!=1:return None
 off=spec.get('rootOffsetPosition',{});local=np.array([off.get(k,0) for k in 'xyz'],dtype=float);m=matrices[matches[0]]
 return (local@m[:3,:3]+m[3,:3])[[2,1,0]].tolist()


def recover_winch_points(bro, paths, matrices):
 """Prefer explicit sockets, then authored recovery fixtures or strap points."""
 leaves=defaultdict(list)
 for i,path in enumerate(paths):
  leaves[path.rsplit('|',1)[-1].casefold()].append(i)
 explicit=[]
 for socket in bro.get('winchSockets',[]):
  indices=leaves.get(socket.get('bodyName','').casefold(),[])
  if len(indices)!=1:continue
  i=indices[0];matrix=matrices[i]
  offset=socket.get('offsetInBodySpace',{})
  point=np.array([offset.get(k,0) for k in 'xyz'])
  explicit.append((i,(point@matrix[:3,:3]+matrix[3,:3])[[2,1,0]]))
 if explicit:return explicit,''
 fixtures=[(ids[0],matrices[ids[0],3,:3][[2,1,0]]) for leaf,ids in leaves.items() if len(ids)==1
           and re.fullmatch(r'(?:bone|sfx|loc)?_?(?:winch_?(?:point|socket)|tow_?(?:loop|eye))(?:_[a-z0-9]+)*',leaf)]
 if fixtures:return fixtures,'Recovered winch sockets from source tow fixtures.'
 straps=[]
 for anchor in bro.get('truckConstraint',{}).get('strapPoints',[]):
  point=np.array([anchor.get(k,0) for k in 'zyx'],dtype=float)
  if np.isfinite(point).all() and np.linalg.norm(point)>.2:straps.append((None,point))
 if len(straps)>=2:return straps,'Reused source chassis tie-down points for winching.'
 return [],'No source chassis winch points were found. Driving and equipment builds can continue.'
