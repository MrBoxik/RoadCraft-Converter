"""Generic wheeled-vehicle exporter. Runs in bundled Blender, without a user session."""
import bpy,sys,json,math
from pathlib import Path
import numpy as np
from mathutils import Matrix,Vector
from io_scene_fbx import export_fbx_bin
sys.path.insert(0,str(Path(__file__).parent));from root_physical_fbx import physical_root
from attachment_export import face_families,eligible,export_attachment,effector_markers
job=Path(sys.argv[sys.argv.index('--')+1]);a=json.loads((job/'analysis.json').read_text());maps=json.loads((job/'texture_maps.json').read_text());source=job/'source';mod=job/'mod';root='RC_ROOT_cdt';output={'mirrors':[],'gauges':[],'axles':[],'steering':None,'meshes':[],'meshMaterials':{}}
preview_only='--preview-only' in sys.argv
map_model=a['wheelLayout']=='map-model'
def coord(x):return np.asarray(x)[...,[2,1,0]]*np.array([1,1,-1])
class Reporter:
 def report(self,*args):print(*args,flush=True)
def export(rel,objects,physical=False,physical_name=None,directory=''):
 rel=a['id']+'_'+rel.removeprefix('auto_')
 if directory:rel=directory+'/'+rel
 if map_model:rel='models/'+a['id']
 if preview_only:return rel
 bpy.ops.object.select_all(action='DESELECT')
 for obj in objects:obj.select_set(True)
 p=mod/'meshes'/(rel+'.fbx');p.parent.mkdir(parents=True,exist_ok=True)
 export_fbx_bin.save(Reporter(),bpy.context,filepath=str(p),global_matrix=Matrix.Identity(4),axis_forward='-Z',axis_up='Y',use_selection=True,object_types={'MESH','EMPTY'} if map_model else {'MESH','ARMATURE'},apply_unit_scale=True,apply_scale_options='FBX_SCALE_UNITS',bake_anim=False,path_mode='STRIP',add_leaf_bones=False)
 if physical:physical_root(p,physical_name or root)
 output['meshMaterials'][rel]=sorted({m.name for o in objects if o.type=='MESH' and not o.name.startswith('cdt_') for m in o.data.materials})
 output['meshes'].append(rel);return rel
def material(stem):
 m=bpy.data.materials.get(stem)
 if m:return m
 m=bpy.data.materials.new(stem);m.use_nodes=True;bs=m.node_tree.nodes.get('Principled BSDF')
 if stem in maps:
  tex=m.node_tree.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(mod/'textures'/maps[stem]['AlbedoMap']),check_existing=True);m.node_tree.links.new(tex.outputs['Color'],bs.inputs['Base Color'])
  props=maps[stem]
  if props.get('AlphaKill')=='true':
   threshold=m.node_tree.nodes.new('ShaderNodeMath');threshold.operation='GREATER_THAN';threshold.inputs[1].default_value=.5
   m.node_tree.links.new(tex.outputs['Alpha'],threshold.inputs[0]);m.node_tree.links.new(threshold.outputs[0],bs.inputs['Alpha'])
  elif props.get('Blending')=='alpha':m.node_tree.links.new(tex.outputs['Alpha'],bs.inputs['Alpha'])
  elif 'glass' in stem.lower():bs.inputs['Alpha'].default_value=.18
 return m
def make(row,xyz,faces,uv,ids=None):
 layer=row['material'].get('layer0',{})
 uv=uv*[layer.get('tilingU',1),layer.get('tilingV',1)]
 # Split large draws below the native per-mesh expanded vertex limit.
 objects=[]
 for at in range(0,len(faces),12000):
  tri=faces[at:at+12000];used=np.unique(tri);remap=np.full(len(xyz),-1,dtype=int);remap[used]=np.arange(len(used));verts=xyz[used];tri=remap[tri];srcids=used
  stem=row['material'].get('shadingMtl_Tex');name=row['key']+'_'+str(at//12000)
  if stem and 'glass' in stem.lower():
   tri=np.concatenate([tri,tri[:,::-1]+len(used)]);verts=np.concatenate([verts,verts]);srcids=np.tile(used,2)
  mesh=bpy.data.meshes.new(name);mesh.from_pydata(verts.tolist(),[],tri.tolist());mesh.update();obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
  if stem:
   mesh.materials.append(material(stem));layer=mesh.uv_layers.new(name='map1')
   for loop in mesh.loops:layer.data[loop.index].uv=(float(uv[srcids[loop.vertex_index],0]),1-float(uv[srcids[loop.vertex_index],1]))
   for face in mesh.polygons:face.use_smooth=True
  objects.append((obj,srcids))
 return objects

bpy.ops.wm.read_factory_settings(use_empty=True);bd=json.loads((source/(a['body']+'.json')).read_text());data=np.load(source/(a['body']+'.npz'));mat=data['matrices'];paths=bd['paths']
if map_model:
 model_root=bpy.data.objects.new('RootNode',None)
 bpy.context.collection.objects.link(model_root)
 objects=[model_root]
 for row in bd['rows']:
  if not eligible(row,a['hiddenNodes']):continue
  key=row['key'];transform=mat[row['node']]
  xyz=data[key+'_xyz']@transform[:3,:3]+transform[3,:3]
  for obj,_ in make(row,coord(xyz),data[key+'_faces'],data[key+'_uv']):
   prefix='mesh_' if row['material'].get('shadingMtl_Tex') else 'cdt_'
   obj.name=prefix+str(len(objects))
   obj.parent=model_root
   objects.append(obj)
 if not any(obj.name.startswith('cdt_') for obj in objects):
  raise RuntimeError('No original collision meshes for the map model')
 export('model',objects)
 (job/'export.json').write_text(json.dumps(output,indent=2))
 sys.exit(0)
def find(name):
 ids=[i for i,p in enumerate(paths) if p.rsplit('|',1)[-1]==name]
 return ids[0] if len(ids)==1 else None
arm=bpy.data.objects.new('Armature',bpy.data.armatures.new('Rig'));bpy.context.collection.objects.link(arm);bpy.context.view_layer.objects.active=arm;arm.select_set(True);bpy.ops.object.mode_set(mode='EDIT');r=arm.data.edit_bones.new(root);r.head=(0,0,0);r.tail=(0,.2,0);bindings={};defs={}
def bone(idx,name,parent=root,axis=None,position=None,bind=True):
 if idx is None:return
 b=arm.data.edit_bones.new(name);b.head=coord(mat[idx,3,:3]) if position is None else position;b.tail=b.head+Vector(coord(axis)*.2 if axis is not None else (0,.2,0));b.parent=arm.data.edit_bones[parent];defs[name]=idx
 if bind:bindings[idx]=name
articulation=a.get('articulation')
linked=a.get('linkedRear')
rear_frame=(articulation or linked or {}).get('frame',root)
def is_rear(index):
 if linked:
  path=paths[index];rear=linked['path']
  return path==rear or path.startswith(rear+'|')
 if not articulation:return False
 path=paths[index];rear=articulation['rear'];front=articulation['carrier']
 return (path==rear or path.startswith(rear+'|')) and not (path==front or path.startswith(front+'|'))
if articulation:
 rear_index=paths.index(articulation['rear']);bone(rear_index,articulation['frame'],position=coord(mat[articulation['pivotIndex'],3,:3]))
 for i,link in enumerate(articulation['links']):
  base,rod=link['base'],link['rod'];direction=mat[rod,3,:3]-mat[base,3,:3];direction/=np.linalg.norm(direction)
  name=f'RC_STEER_LINK_{i}'
  bone(base,name,articulation['frame']);bone(rod,name+'_ROD',name)
if linked:
 bone(paths.index(linked['path']),rear_frame)
equipment=linked.get('equipment',{}) if linked else a.get('chassisAnchors',{})
moving_parts={}
if equipment:
 for part in equipment.get('ramps',[])+equipment.get('anchorDefinitions',[]):
  bone(part['source'],part['name'],part['parent'])
  moving_parts[paths[part['source']]]=part['name']
 for part in equipment.get('visualDefinitions',[]):
  position=np.asarray(part['position'])*[1,1,-1] if 'position' in part else None
  bone(part['source'],part['name'],part['parent'],position=position,bind=part.get('bind',True))
for rotator in a.get('rotators',[]):
 bone(rotator['source'],rotator['frame'],rear_frame if is_rear(rotator['source']) else root)
output['exhaustCaps']=[]
for idx,path in enumerate(paths):
 leaf=path.rsplit('|',1)[-1].lower()
 if 'exhaust' not in leaf or not any(part in leaf for part in ('cap','flap')) or paths.count(path)!=1:continue
 frame='RC_EXHAUST_CAP_'+str(idx);parent=rear_frame if is_rear(idx) else root
 bone(idx,frame,parent);output['exhaustCaps'].append({'source':idx,'frame':frame,'parent':parent})
steering=list(a['bro'].get('dataDashboard',{}).get('steering',{}).values())
if not any('steering_wheel' in s.get('nameBone','').lower() for s in steering):
 if find('ctrl_steering_wheel') is not None:
  steering.insert(0,{'nameBone':'ctrl_steering_wheel','axis':'Y','steeringSubtype':'WHEEL'})
for spec in sorted(steering,key=lambda s:'button' in s.get('nameBone','').lower()):
 if spec.get('steeringSubtype')=='WHEEL':
  idx=find(spec['nameBone'])
  if idx is not None:
   axis=-mat[idx,'XYZ'.index(spec.get('axis','X')),:3];bone(idx,'RC_STEERING',rear_frame if is_rear(idx) else root,axis=axis);output['steering']={'frame':'RC_STEERING','pos':mat[idx,3,:3][[2,1,0]].tolist(),'axis':axis[[2,1,0]].tolist()};break
ax=a['bro'].get('axleControllerSettings',{})
for j,spec in enumerate(ax.get('axleSettings',[])):
 idx=find(spec.get('frameName',''));name='RC_AXLE_'+str(j);bone(idx,name,rear_frame if idx is not None and is_rear(idx) else root)
 if idx is not None:
  desc={'Frame':name}
  racks=ax.get('steeringRackSettings',[])
  if j<len(racks):
   for side,attr,key in [('L','FrameSteerLeft','leftWheelFrameName'),('R','FrameSteerRight','rightWheelFrameName')]:
    ri=find(racks[j].get(key,''));bone(ri,name+side,name)
    if ri is not None:desc[attr]=name+side
  output['axles'].append(desc)
bpy.ops.object.mode_set(mode='OBJECT');objects=[]
needles={}
for label,spec in a['bro'].get('dataDashboard',{}).get('dashboard',{}).items():
 idx=find(spec.get('nameBone',''))
 if idx is not None and 'pedal' not in spec.get('nameBone',''):needles[idx]=spec
needle_parts={i:[] for i in needles}
for row in bd['rows']:
 key=row['key'];leaf=row['path'].rsplit('|',1)[-1];stem=row['material'].get('shadingMtl_Tex')
 if not eligible(row,a.get('hiddenNodes',[])):continue
 xyz=data[key+'_xyz']@mat[row['node'],:3,:3]+mat[row['node'],3,:3];faces=face_families(row,data,a.get('attachments',{}))['body'];uv=data[key+'_uv'];weights=data.get(key+'_weights');ids=data.get(key+'_bones')
 if not len(faces):continue
 if ids is not None:
  for idx in needles:
   selected=((ids==idx)&(weights>127)).any(1);mask=selected[faces].all(1)
   if mask.any():needle_parts[idx].append((row,xyz,faces[mask],uv));faces=faces[~mask]
 if not len(faces):continue
 for obj,used in make(row,coord(xyz),faces,uv):
  if not stem:
   owner=rear_frame if is_rear(row['node']) else root
   part_path=max((p for p in moving_parts if row['path'].startswith(p+'|')),key=len,default=None)
   if part_path:owner=moving_parts[part_path]
   obj.name='cdt_'+obj.name;obj.parent=arm;obj.parent_type='BONE';obj.parent_bone=owner;bpy.context.view_layer.update();obj.matrix_world=Matrix.Identity(4)
  else:
   assignments={root:np.ones(len(used))}
   for idx,name in bindings.items():
    family=[i for i,p in enumerate(paths) if p==paths[idx] or p.startswith(paths[idx]+'|')]
    if (articulation or linked) and name==rear_frame:family=[i for i in family if is_rear(i)]
    # Most-specific bindings win: avoid assigning the same rack weight to its axle.
    family=[i for i in family if not any(other!=idx and (paths[i]==paths[other] or paths[i].startswith(paths[other]+'|')) and paths[other].startswith(paths[idx]+'|') for other in bindings)]
    if ids is not None:
     ww=weights[used].astype(float);ww/=ww.sum(1)[:,None];v=np.where(np.isin(ids[used],family),ww,0).sum(1)
    else:v=np.full(len(used),float(row['node'] in family))
    assignments[name]=v;assignments[root]-=v
    for cap in output['exhaustCaps']:
     if name!=cap['frame'] or not v.any():continue
     cap.setdefault('forwardOffsets',[]).extend((xyz[used[v>.5],2]-mat[idx,3,2]).tolist())
   for name,v in assignments.items():
    group=obj.vertex_groups.new(name=name)
    for weight in np.unique(np.round(v[v>1e-7],7)):
     group.add(np.flatnonzero(np.isclose(v,weight,atol=1e-7)).tolist(),float(weight),'REPLACE')
   modifier=obj.modifiers.new('Rig','ARMATURE');modifier.object=arm;obj.parent=arm
   if 'mirror' in stem.lower() and 'pip' in stem.lower():
    points=xyz[used][:,[2,1,0]];center=(points.min(0)+points.max(0))/2;normal=np.linalg.svd(points-points.mean(0))[2][-1]
    cam=find('_cockpit_camera');view=mat[cam,3,:3][[2,1,0]] if cam is not None else np.array([0,2,0])
    if np.dot(normal,view-center)<0:normal=-normal
    horizontal=np.cross([0,1,0],normal);horizontal/=max(np.linalg.norm(horizontal),1e-8)
    vertical=np.cross(normal,horizontal);vertical/=max(np.linalg.norm(vertical),1e-8)
    output['mirrors'].append({'frame':obj.name,'pos':center.tolist(),'normal':normal.tolist(),'size':[float(np.ptp((points-center)@horizontal))+.015,float(np.ptp((points-center)@vertical))+.015]})
  objects.append(obj)
if not any(o.name.startswith('cdt_') for o in objects):raise RuntimeError('No recovered body collision geometry; refusing to invent an unsafe collider')
if output['steering']:
 idx=defs['RC_STEERING'];hub=mat[idx,3,:3][[2,1,0]]
 axis=np.array(output['steering']['axis']);axis/=np.linalg.norm(axis)
 rim=[]
 for row in bd['rows']:
  key=row['key'];ids=data.get(key+'_bones');weights=data.get(key+'_weights')
  if ids is None:continue
  mask=((ids==idx)&(weights>127)).any(1)
  if mask.any():
   points=data[key+'_xyz'][mask]@mat[row['node'],:3,:3]+mat[row['node'],3,:3]
   rim.append(points[:,[2,1,0]]-hub)
 if rim:
  points=np.concatenate(rim);depth=points@axis
  radius=np.linalg.norm(points-depth[:,None]*axis,axis=1)
  if radius.max()>.1:
   depth=float(np.median(depth[radius>=radius.max()*.85]))
   if abs(depth)<.12:output['steering']['gripPos']=(hub+depth*axis).tolist()
if a.get('tracks'):
 from track_export import export_tracks
 for obj in export_tracks(source,a['tracks'],make,coord):
  group=obj.vertex_groups.new(name=root)
  group.add(list(range(len(obj.data.vertices))),1.0,'REPLACE')
  obj.parent=arm
  obj.modifiers.new('Rig','ARMATURE').object=arm
  objects.append(obj)
objects.extend(effector_markers(arm,equipment.get('ikEffectors',[])))
export('auto_body',objects+[arm],True)
output['exhaustCaps']=[c for c in output['exhaustCaps'] if c.get('forwardOffsets')]
for cap in output['exhaustCaps']:
 offsets=cap.pop('forwardOffsets');cap['direction']='Positive' if np.median(offsets)>0 else 'Negative'
output['rotators']=[r for r in a.get('rotators',[]) if any(
 o.type=='MESH' and (group:=o.vertex_groups.get(r['frame'])) is not None
 and any(any(g.group==group.index for g in v.groups) for v in o.data.vertices)
 for o in objects)]
output['attachmentFaces']={}
for kind,spec in a.get('attachments',{}).items():
 attachment_objects,count=export_attachment(kind,spec,a,bd,data,coord,make,export);objects+=attachment_objects;output['attachmentFaces'][kind]=count
# Render independent shop and compact garage images from this exact recovered body.
try:
 groups=a.get('wheelGroups',[{'template':a['wheel'],'sourceScale':a['sourceWheelScale']}])
 for slot in a['wheels']:
  group=groups[slot.get('wheelGroup',0)]
  if not group['template'] or (group.get('drumHalfOffset') and slot['right']):continue
  wr=json.loads((source/(group['template']+'.json')).read_text());wd=np.load(source/(group['template']+'.npz'))
  for row in wr['rows']:
   k=row['key'];transform=wd['matrices'][row['node']]
   local=(wd[k+'_xyz']@transform[:3,:3]+transform[3,:3])*group['sourceScale']
   if slot['right']:local[:,0]*=-1
   pos=slot['pos'][:2]+[0] if group.get('drumHalfOffset') else slot['pos']
   points=coord(local)+np.array(pos)*[1,1,-1]
   objects.extend(obj for obj,_ in make(row,points,wd[k+'_faces'],wd[k+'_uv']))
 scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=8;scene.render.resolution_x=640;scene.render.resolution_y=480;scene.render.resolution_percentage=100;scene.render.film_transparent=True
 for o in objects:
  if o.name.startswith('cdt_'):o.hide_render=True
 bounds=np.array(a['bounds']);center=(bounds[0]+bounds[1])/2;center=Vector([center[0],center[1],-center[2]]);length=float(np.max(bounds[1]-bounds[0]));camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));bpy.context.collection.objects.link(camera);camera.location=center+Vector([length,length*.55,-length]);forward=(center-camera.location).normalized();right=forward.cross(Vector((0,1,0))).normalized();up=right.cross(forward);camera.rotation_euler=Matrix((right,up,-forward)).transposed().to_euler();camera.data.type='ORTHO';camera.data.ortho_scale=length*1.25;scene.camera=camera
 light=bpy.data.objects.new('Key',bpy.data.lights.new('Key','AREA'));bpy.context.collection.objects.link(light);light.location=center+Vector([4,8,-4]);light.rotation_euler=(center-light.location).to_track_quat('-Z','Y').to_euler();light.data.energy=2200;light.data.size=8;scene.world=scene.world or bpy.data.worlds.new('World');scene.world.use_nodes=True;bg=scene.world.node_tree.nodes.get('Background');bg.inputs['Color'].default_value=(.65,.7,.8,1);bg.inputs['Strength'].default_value=.7;scene.render.filepath=str(job/'preview.png');bpy.ops.render.render(write_still=True)
except Exception as e:output['previewError']=str(e)
if preview_only:
 if output.get('previewError'):raise RuntimeError(output['previewError'])
 sys.exit(0)
# Fixed wheel classes use the original dimensions in each mesh.
def wheel_objects(group, kind=None, divisor=1):
 wr=json.loads((source/(group['template']+'.json')).read_text())
 parts=[]
 with np.load(source/(group['template']+'.npz')) as wd:
  transforms=wd['matrices']
  for row in wr['rows']:
   if not row['material'].get('shadingMtl_Tex'):continue
   if kind and kind not in (row['path']+' '+str(row['material'])).lower():continue
   k=row['key'];transform=transforms[row['node']]
   points=(wd[k+'_xyz']@transform[:3,:3]+transform[3,:3])*group['sourceScale']/divisor
   triangles=wd[k+'_faces']
   if np.linalg.det(transform[:3,:3])<0:triangles=triangles[:,::-1]
   for obj,_ in make(row,coord(points),triangles,wd[k+'_uv']):parts.append(obj)
 if not parts:raise RuntimeError('Missing original '+(kind or 'wheel')+' in '+group['template'])
 bpy.ops.object.select_all(action='DESELECT')
 for obj in parts:obj.select_set(True)
 bpy.context.view_layer.objects.active=parts[0]
 if len(parts)>1:bpy.ops.object.join()
 obj=bpy.context.view_layer.objects.active
 if group.get('drumHalfOffset'):
  import bmesh
  mesh=bmesh.new()
  try:
   mesh.from_mesh(obj.data)
   bmesh.ops.bisect_plane(mesh,geom=list(mesh.verts)+list(mesh.edges)+list(mesh.faces),
                          dist=.00001,plane_co=(0,0,0),plane_no=(0,0,1),clear_outer=True)
   bmesh.ops.translate(mesh,verts=list(mesh.verts),vec=Vector((0,0,group['drumHalfOffset'])))
   mesh.to_mesh(obj.data)
  finally:
   mesh.free()
  obj.data.update()
 if len(obj.data.vertices)>60000:raise RuntimeError('Combined wheel geometry exceeds native vertex budget')
 return obj

bpy.ops.wm.read_factory_settings(use_empty=True)
groups=a['wheelGroups']
if a['wheelLayout']=='fixed':
 for gi,group in enumerate(groups):
  bpy.ops.wm.read_factory_settings(use_empty=True)
  if group['template']:
   wheel=wheel_objects(group)
  else:
   bpy.ops.mesh.primitive_cylinder_add(vertices=24,radius=group['radius'],depth=group['width'])
   wheel=bpy.context.object
   wheel.data.materials.append(material('rc_track_contact'))
   wheel.data.uv_layers[0].name='map1'
  wheel.name='wheel'
  export(f'auto_fixed_wheel_{gi}',[wheel],directory='wheels')
else:
 # Upgradeable rims and tyres share a measured unit-radius normalization.
 for kind in ['rim','tire']:
  objects=[]
  for gi,group in enumerate(groups):
   obj=wheel_objects(group,kind,a['wheelRadius'])
   obj.name=kind+('_front' if gi==0 else '_back') if len(groups)==2 else kind
   objects.append(obj)
  export('auto_'+kind,objects,directory='wheels')
  if kind=='tire':
   from winter_chains import fit_chains
   chained=[]
   for tire in objects:
    chain=fit_chains(tire,material('rc_chain_metal'))
    if chain is None:break
    bpy.ops.object.select_all(action='DESELECT')
    tire.select_set(True);chain.select_set(True);bpy.context.view_layer.objects.active=tire
    bpy.ops.object.join()
    chained.append(tire)
   if len(chained)==len(objects):export('auto_tire_chains',chained,directory='wheels')
# Needles are individual resources in a canonical plane, with source pivot/axis retained.
for idx,parts in needle_parts.items():
 if not parts:continue
 bpy.ops.wm.read_factory_settings(use_empty=True);spec=needles[idx];org=mat[idx,3,:3];axis=mat[idx,'XYZ'.index(spec.get('axis','X')),:3][[2,1,0]];axis/=np.linalg.norm(axis)
 source_axis=axis.copy();cam=find('_cockpit_camera');view=mat[cam,3,:3][[2,1,0]] if cam is not None else org[[2,1,0]]+[-1,0,0]
 if np.dot(axis,view-org[[2,1,0]])<0:axis=-axis
 points=np.concatenate([xyz[np.unique(faces)] for row,xyz,faces,uv in parts])[:,[2,1,0]]-org[[2,1,0]];plane=points-np.outer(points@axis,axis);direction=plane[np.argmax(np.linalg.norm(plane,axis=1))];direction/=np.linalg.norm(direction);side=np.cross(direction,axis);side/=np.linalg.norm(side);rotation=np.array([direction,axis,-side]);up=np.array([0.,1.,0.]);up-=axis*np.dot(up,axis);up/=max(np.linalg.norm(up),1e-8);angle=math.degrees(math.atan2(np.dot(direction,np.cross(axis,up)),np.dot(direction,up)));objects=[]
 for row,xyz,faces,uv in parts:
  local=(xyz[:,[2,1,0]]-org[[2,1,0]])@rotation.T
  if np.linalg.det(rotation)*-1<0:faces=faces[:,::-1]
  objects.extend(obj for obj,_ in make(row,local,faces,uv))
 rel=export('auto_needle_'+str(idx),objects);kind={'SPEED':'speed','RPM':'rpm','FUEL':'fuel'}.get(spec.get('dashboardSubtype'),'engineEnabled')
 sweep=(float(spec.get('maxRotationAngle',120))-float(spec.get('minRotationAngle',0)))*(1 if np.dot(axis,-source_axis)>0 else -1)
 output['gauges'].append({'mesh':rel,'org':org[[2,1,0]].tolist(),'axis':axis.tolist(),'input':kind,'angles':[angle,angle+sweep],'range':[0,120] if kind=='speed' else [0,1]})
(job/'export.json').write_text(json.dumps(output,indent=2));print('EXPORT_COMPLETE',flush=True)
