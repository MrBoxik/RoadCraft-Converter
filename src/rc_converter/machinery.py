"""Recover bounded machinery controls from source controller and bone families."""
import re
import numpy as np


def add_grapple(bro,paths,matrices,crane):
 settings=bro.get('logCraneSettings',{})
 if not settings.get('isEnabled'):return False
 jaws=[i for i,p in enumerate(paths) if re.fullmatch(r'Bone.*Claw_[LR]_cdt',p.rsplit('|',1)[-1],re.I)]
 if len(jaws)!=2:return False
 parents={paths[i].rsplit('|',1)[0] for i in jaws}
 if len(parents)!=1:return False
 definitions=list(crane['definitions'])
 parent_path=parents.pop()
 leaf=next((d for d in reversed(definitions) if d.get('role') in ('extension','knuckle','boom')),None)
 if leaf is None or not parent_path.startswith(paths[leaf['source']]+'|'):return False
 branch=parent_path[len(paths[leaf['source']])+1:].split('|')
 parent=leaf['name'];prefix=paths[leaf['source']]
 wrist=[]
 for name in branch:
  prefix+='|'+name
  if paths.count(prefix)!=1:return False
  index=paths.index(prefix)
  frame='RC_GRAPPLE_MOUNT_'+str(index)
  wrist.append({'source':index,'name':frame,'parent':parent,'physical':True,'role':'grapple_mount'})
  parent=frame
 wrist[-1]['role']='grapple_slew'
 controls=bro.get('constraintControllerSettings',{}).get('constraintSequentialChains',{})
 preview=bro.get("previewConstraintMotorValueChanger",{}).get("changer",{}).get("sequences",{})
 open_targets={c["constraintName"]:abs(float(c.get("targetValue",0)))
               for c in preview.get("Open",{}).get("data",[]) if c.get("constraintName")}
 jaw_controls=[]
 separation=(matrices[jaws[0],3,:3]-matrices[jaws[1],3,:3])[[2,1,0]]
 down=-matrices[paths.index(parent_path),1,:3][[2,1,0]]
 axis=np.cross(separation,down)
 if np.linalg.norm(axis)<1e-6:return False
 axis/=np.linalg.norm(axis)
 # Like the stock log crane, let a pair of passive wrists hang the
 # grapple below the boom while its powered rotator follows the head.
 first=np.asarray(crane.get('boomAxis',axis),dtype=float)
 first-=down*np.dot(first,down)/np.dot(down,down)
 first=first/np.linalg.norm(first) if np.linalg.norm(first)>.01 else axis
 second=np.cross(down,first);second/=np.linalg.norm(second)
 for mount,direction,limits in zip(wrist[-3:-1],(first,second),((-135,135),(-70,70))):
  mount.update(role='grapple_wrist',axis=direction.tolist(),limits=limits)
 definitions.extend(wrist)
 for number,index in enumerate(jaws):
  side='L' if paths[index].lower().endswith('_l_cdt') else 'R'
  chain=controls.get('Claw_'+side,{})
  values=[c for stage in chain.get('links',{}).values() for c in stage.get('constraints',[])
          if c.get('isAngular') and c.get('constraintName')=='Claw_'+side]
  if not values:return False
  travel=max(abs(float(c.get('maxAngle',0))-float(c.get('minAngle',0))) for c in values)
  if not 1<=travel<=150:return False
  frame='RC_GRAPPLE_JAW_'+side
  definitions.append({'source':index,'name':frame,'parent':parent,'physical':True,'role':'grapple_jaw'})
  # The source mesh rests closed. A tip beneath its pivot must initially
  # travel away from the opposing jaw when opened.
  outward=separation if number==0 else -separation
  sign=1 if np.dot(np.cross(axis,down),outward)>0 else -1
  speed=max(abs(float(c.get('angularSpeed',90))) for c in values)
  opening=open_targets.get('Claw_'+side,travel)
  opening=opening if 1<=opening<=travel else travel
  close_axis=-sign*axis
  radians=np.radians(opening)
  basis=np.eye(3)
  # Row-vector rotation into the authored open pose. The native motor
  # travels by the inverse rotation to grip, and returns to zero to release.
  rotation=basis*np.cos(radians)+np.cross(-close_axis,basis)*np.sin(radians)
  rotation+=np.outer(close_axis,close_axis)*(1-np.cos(radians))
  jaw_controls.append({'frame':frame,'angle':opening,'axis':close_axis.tolist(),
                       'openRotation':rotation.tolist(),'source':index,
                       'speed':min(2,max(.5,speed/60))})
 slew_source=definitions[-len(jaws)-1]['source']
 slew_axis=-matrices[slew_source,1,:3][[2,1,0]]
 crane['grapple']={'jaws':jaw_controls,'slew':parent,'slewAxis':(slew_axis/np.linalg.norm(slew_axis)).tolist()}
 crane['endOffset']=(matrices[wrist[0]['source'],3,:3]-matrices[leaf['source'],3,:3])[[2,1,0]].tolist()
 crane['definitions']=definitions
 return True
