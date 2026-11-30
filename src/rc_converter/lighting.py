"""Recover individual source lamp islands and their moving attachment parents."""
import numpy as np

def islands(xyz,faces):
 unique,inverse=np.unique(np.round(xyz,4),axis=0,return_inverse=True);parents=np.arange(len(unique))
 def find(i):
  while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
  return int(i)
 for a,b,c in inverse[faces]:
  a,b,c=find(a),find(b),find(c);parents[b]=a;parents[c]=a
 sets={}
 for vertex in np.unique(faces):sets.setdefault(find(inverse[vertex]),[]).append(int(vertex))
 return list(sets.values())

def recover(a,report,data):
 declarations={};lamps=[];paths=report['paths'];mat=data['matrices']
 for label,spec in (a['bro'].get('vehicleLightMaterials',{}).get('lights') or {}).items():
  info=spec.get('lightData',{});kind=info.get('__type','')
  if kind=='CockpitLights':continue
  group='StopSignals' if kind=='BrakeHeadlights' else 'ReverseSignals' if kind=='ReverseHeadlights' else 'HeadLight' if kind=='Headlights' else None
  if group:
   for name in info.get('geomNames',[]):declarations[name]=(group,label.lower()=='marker')
 for row in report['rows']:
  key=row['key'];leaf=row['path'].rsplit('|',1)[-1]
  if leaf not in declarations:continue
  group,marker=declarations[leaf];xyz=(data[key+'_xyz']@mat[row['node'],:3,:3]+mat[row['node'],3,:3])[:,[2,1,0]];tri=data[key+'_faces'];ids=data.get(key+'_bones');weights=data.get(key+'_weights')
  for vertices in islands(xyz,tri):
   points=xyz[vertices];p=(points.min(0)+points.max(0))/2;owner='body';frame='RC_ROOT_cdt';origin=np.zeros(3)
   for kind,attachment in a.get('attachments',{}).items():
    amount=(np.where(np.isin(ids[vertices],attachment['sourceIndices']),weights[vertices],0).sum() / max(weights[vertices].sum(),1)) if ids is not None else float(row['node'] in attachment['sourceIndices'])
    if amount<.5:continue
    owner=kind;frame=attachment['root'];origin=np.array(attachment['origin']);candidates=[]
    for definition in attachment['definitions']:
     if not definition.get('physical'):continue
     family=[i for i,path in enumerate(paths) if path==paths[definition['source']] or path.startswith(paths[definition['source']]+'|')]
     score=np.where(np.isin(ids[vertices],family),weights[vertices],0).sum() if ids is not None else int(row['node'] in family)
     if score:candidates.append((len(paths[definition['source']]),definition['name']))
    if candidates:frame=max(candidates)[1]
    break
   direction=[1,-.1,0] if group=='HeadLight' else [-1,0,0]
   if marker:direction=[0,0,1 if p[2]>0 else -1]
   color='g(255;0;0) x .5' if group=='StopSignals' or marker and p[0]<0 else 'g(255;120;5) x .4' if marker else 'g(255;235;210) x .6'
   if any(l['owner']==owner and l['group']==group and np.linalg.norm(np.array(l['pos'])-(p-origin))<.035 for l in lamps):continue
   lamps.append({'owner':owner,'group':group,'marker':marker,'pos':(p-origin).tolist(),'frame':frame,'direction':direction,'color':color})
 return lamps

def apply(root,lamps,owner):
 from .configure_values import sub,vec
 attachments=sub(root,'ModelAttachments');groups={k:sub(attachments,k) for k in ['HeadLight','StopSignals','ReverseSignals','Ignition']}
 for lamp in lamps:
  if lamp['owner']!=owner:continue
  sub(groups[lamp['group']],'Flare',Pos=vec(lamp['pos']),Dir=vec(lamp['direction']),Color=lamp['color'],Size='.12',DirAngle='140',ParentFrame=lamp['frame'])
  if lamp['group']=='HeadLight' and not lamp['marker']:sub(root,'HeadLight',Pos=vec(lamp['pos']),Dir=vec(lamp['direction']),Color='g(255;235;210) x .8',AttenStart='-10',AttenEnd='60',InnerCone='0',OuterCone='65',ParentFrame=lamp['frame'])
