"""Blender helpers for source-driven native cargo/crane attachments."""
import bpy
import numpy as np
from mathutils import Matrix,Vector
from face_partition import eligible,face_families

def bind(obj,used,row,data,arm,root,bindings,paths):
 key=row['key'];ids=data.get(key+'_bones');weights=data.get(key+'_weights');assignments={root:np.ones(len(used))}
 for idx,name in bindings.items():
  family=[i for i,p in enumerate(paths) if p==paths[idx] or p.startswith(paths[idx]+'|')]
  family=[i for i in family if not any(other!=idx and (paths[i]==paths[other] or paths[i].startswith(paths[other]+'|')) and paths[other].startswith(paths[idx]+'|') for other in bindings)]
  if ids is not None:
   ww=weights[used].astype(float);ww/=ww.sum(1)[:,None];v=np.where(np.isin(ids[used],family),ww,0).sum(1)
  else:v=np.full(len(used),float(row['node'] in family))
  assignments[name]=v;assignments[root]-=v
 for name,v in assignments.items():
  group=obj.vertex_groups.new(name=name)
  for weight in np.unique(np.round(v[v>1e-7],7)):group.add(np.flatnonzero(np.isclose(v,weight,atol=1e-7)).tolist(),float(weight),'REPLACE')
 modifier=obj.modifiers.new('Rig','ARMATURE');modifier.object=arm;obj.parent=arm

def effector_markers(arm,entries):
 for entry in entries:
  # Keep otherwise unweighted IK effectors in the native skeleton.
  material=bpy.data.materials.get('rc_hydraulic_steel') or bpy.data.materials.new('rc_hydraulic_steel')
  anchor=Vector(np.array(entry['position'])*[1,1,-1])
  bpy.ops.mesh.primitive_uv_sphere_add(segments=8,ring_count=4,radius=.008,location=anchor)
  marker=bpy.context.object;marker.name='hydraulic_effector'
  bpy.ops.object.transform_apply(location=True,rotation=False,scale=False)
  marker.data.materials.append(material)
  marker.vertex_groups.new(name=entry['frame']).add(list(range(len(marker.data.vertices))),1.,'REPLACE')
  marker.modifiers.new('Rig','ARMATURE').object=arm;marker.parent=arm;yield marker

def export_attachment(kind,spec,a,bd,data,coord,make,export):
 root=spec['root'];origin=np.array(spec['origin']);origin_bl=origin*[1,1,-1];mat=data['matrices'];paths=bd['paths'];bindings={};physical={};objects=[]
 bpy.ops.object.select_all(action='DESELECT');arm=bpy.data.objects.new('Armature',bpy.data.armatures.new(kind+'_rig'));bpy.context.collection.objects.link(arm);bpy.context.view_layer.objects.active=arm;arm.select_set(True);bpy.ops.object.mode_set(mode='EDIT');r=arm.data.edit_bones.new(root);r.head=(0,0,0);r.tail=(0,.2,0)
 for d in spec['definitions']:
  idx=d['source'];b=arm.data.edit_bones.new(d['name']);b.head=Vector(np.array(d['position'])*[1,1,-1])-Vector(origin_bl) if 'position' in d else coord(mat[idx,3,:3])-Vector(origin_bl);direction=Vector((0,.2,0))
  if 'axisTo' in d:
   direction=Vector(coord(mat[d['axisTo'],3,:3]-mat[idx,3,:3]));direction.normalize();direction*=.2
  b.tail=b.head+direction;b.parent=arm.data.edit_bones[d['parent']]
  if d.get('bind',True):bindings[idx]=d['name']
  if d.get('physical'):physical[idx]=d['name']
 markers=[{'frame':entry['frame'],'position':(np.array(entry['position'])-origin).tolist()}
          for entry in spec.get('ikEffectors',[])]
 for link in spec.get('links',[]):
  terminal=link.get('terminalRod')
  if not terminal:continue
  markers.append({'frame':terminal['aimFrame'],'position':terminal['anchor']})
  for name,position,parent in [(terminal['frame'],terminal['tip'],root),
                               (terminal['aimFrame'],terminal['anchor'],terminal['frame'])]:
   bone=arm.data.edit_bones.new(name)
   bone.head=Vector(np.array(position)*[1,1,-1]);bone.tail=bone.head+Vector((0,.2,0))
   bone.parent=arm.data.edit_bones[parent]
 bpy.ops.object.mode_set(mode='OBJECT');collision_frames=set();faces_count=0
 jaws=[(paths[jaw['source']],coord(mat[jaw['source'],3,:3])-origin_bl,
        np.asarray(jaw['openRotation'])*np.outer([1,1,-1],[1,1,-1]))
       for jaw in spec.get('grapple',{}).get('jaws',[]) if 'openRotation' in jaw]
 jaw_families=[([i for i,path in enumerate(paths) if path==branch or path.startswith(branch+'|')],
                pivot,rotation) for branch,pivot,rotation in jaws]
 for row in bd['rows']:
  if not eligible(row,a.get('hiddenNodes',[])):continue
  tri=face_families(row,data,a['attachments'])[kind]
  key=row['key'];ids=data.get(key+'_bones');weights=data.get(key+'_weights')
  if ids is not None:
   for link in spec.get('links',[]):
    if not link.get('terminalRod'):continue
    # Fully sliding fragments are replaced by the independently pinned shaft.
    owned=np.where(ids==link['rod'],weights,0).sum(1)
    terminal=(owned>0)&(owned==weights.sum(1))
    tri=tri[~terminal[tri].all(1)]
  if not len(tri):continue
  k=row['key'];stem=row['material'].get('shadingMtl_Tex');xyz=data[k+'_xyz']@mat[row['node'],:3,:3]+mat[row['node'],3,:3];points=coord(xyz)-origin_bl
  if jaw_families:
   posed=points.copy()
   for family,pivot,rotation in jaw_families:
    delta=(points-pivot)@rotation-(points-pivot)
    if ids is None:
     if row['node'] in family:posed+=delta
    else:
     influence=np.where(np.isin(ids,family),weights,0).sum(1)/np.maximum(weights.sum(1),1)
     posed+=delta*influence[:,None]
   points=posed
  for obj,used in make(row,points,tri,data[k+'_uv']):
   if stem:bind(obj,used,row,data,arm,root,bindings,paths)
   else:
    candidates=[(len(paths[i]),name) for i,name in physical.items() if row['path']==paths[i] or row['path'].startswith(paths[i]+'|')];parent=max(candidates)[1] if candidates else root
    obj.name='cdt_'+obj.name;obj.parent=arm;obj.parent_type='BONE';obj.parent_bone=parent;bpy.context.view_layer.update();obj.matrix_world=Matrix.Identity(4)
    collision_frames.add(parent)
   objects.append(obj)
  faces_count+=len(tri)
 def add_bearing(frame,name,position,dimensions):
  bpy.ops.mesh.primitive_cube_add(size=1,location=position)
  obj=bpy.context.object
  obj.name=name
  obj.scale=dimensions
  bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
  obj.parent=arm
  obj.parent_type='BONE'
  obj.parent_bone=frame
  bpy.context.view_layer.update()
  obj.matrix_world=Matrix.Translation(Vector(position))
  objects.append(obj)

 if root not in collision_frames:
  add_bearing(root,'cdt_attachment_bearing',(0,-.04,0),(.30,.08,.30))
 for link in spec.get('links',[]):
  rod=link.get('terminalRod')
  if not rod:continue
  axis=Vector(np.array(rod['axis'])*[1,1,-1])
  tip=Vector(np.array(rod['tip'])*[1,1,-1])
  bpy.ops.mesh.primitive_cylinder_add(vertices=20,radius=rod['radius'],depth=rod['length'],
                                     location=tip-axis*(rod['length']*.5))
  obj=bpy.context.object;obj.name='telescoping_terminal_rod'
  obj.rotation_euler=axis.to_track_quat('Z','Y').to_euler()
  bpy.ops.object.transform_apply(location=True,rotation=True,scale=True)
  material=bpy.data.materials.get('rc_hydraulic_steel') or bpy.data.materials.new('rc_hydraulic_steel')
  obj.data.materials.append(material)
  for face in obj.data.polygons:face.use_smooth=len(face.vertices)==4
  obj.vertex_groups.new(name=rod['frame']).add(list(range(len(obj.data.vertices))),1.,'REPLACE')
  obj.modifiers.new('Rig','ARMATURE').object=arm;obj.parent=arm
  objects.append(obj)
 objects.extend(effector_markers(arm,markers))
 # FBX container is named exactly Armature for physical_root_fbx normalization.
 previous=bpy.data.objects.get('Armature')
 if previous is not arm:
  if previous:previous.name='BodyRig'
  arm.name='Armature'
 export('auto_'+kind,objects+[arm],True,root)
 arm.location=Vector(origin_bl)
 return objects+[arm],faces_count
