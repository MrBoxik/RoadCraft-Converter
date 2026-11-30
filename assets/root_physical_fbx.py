"""Make the exported physical chassis the FBX scene root, as in the SR SDK.

Removes only Blender's identity armature container; keeps mesh data, skin
clusters and bone bindings. Rewrites source FBX using Blender's FBX writer.
"""
from io_scene_fbx import parse_fbx,encode_bin
import sys,json
from pathlib import Path

def physical_root(path,root_name="BoneChassis_cdt"):
    tree,version=parse_fbx.parse(str(path))
    objects=next(e for e in tree.elems if e.id==b'Objects')
    models={e.props[1].split(b'\0')[0].decode():e for e in objects.elems if e.id==b'Model'}
    arm_id=models['Armature'].props[0]
    chassis_id=models[root_name].props[0]
    connections=next(e for e in tree.elems if e.id==b'Connections')
    # The container must be identity before this operation is safe.
    arm=models['Armature']
    for e in arm.elems:
        if e.id!=b'Properties70':continue
        for p in e.elems:
            if p.props[0] in (b'Lcl Translation',b'Lcl Rotation'):
                assert all(abs(v)<1e-6 for v in p.props[-3:]),p.props
            if p.props[0]==b'Lcl Scaling':
                assert all(abs(v-1)<1e-6 for v in p.props[-3:]),p.props
    revised=[]
    for c in connections.elems:
        if c.props[1]==arm_id:continue
        if c.props[2]==arm_id:
            if c.props[1] not in {m.props[0] for m in models.values()}:continue
            c.props[2]=0 if c.props[1]==chassis_id else chassis_id
        revised.append(c)
    connections.elems[:]=revised
    objects.elems[:]=[o for o in objects.elems if o is not arm]
    for pose in objects.elems:
        if pose.id!=b'Pose':continue
        pose.elems[:]=[e for e in pose.elems if not(e.id==b'PoseNode' and
                      any(p.id==b'Node' and p.props[0]==arm_id for p in e.elems))]
        for e in pose.elems:
            if e.id==b'NbPoseNodes':e.props[0]=sum(p.id==b'PoseNode' for p in pose.elems)
    # Encode parsed typed values through the public writer helpers.
    methods={ord(k):v for k,v in {
        'B':'add_bool','C':'add_char','Z':'add_int8','Y':'add_int16','I':'add_int32','L':'add_int64',
        'F':'add_float32','D':'add_float64','R':'add_bytes','S':'add_string',
        'f':'add_float32_array','d':'add_float64_array','i':'add_int32_array',
        'l':'add_int64_array','b':'add_bool_array','c':'add_byte_array'}.items()}
    def encode(e):
        out=encode_bin.FBXElem(e.id)
        for typ,value in zip(e.props_type,e.props):
            if typ==ord('B'):value=bool(value)
            if typ==ord('C') and not isinstance(value,bytes):value=bytes([value])
            getattr(out,methods[typ])(value)
        out.elems=[encode(ch) for ch in e.elems]
        return out
    encode_bin.write(str(path),encode(tree),version)
    print('PHYSICAL_ROOT_FBX',path)

if __name__=='__main__':physical_root(Path(sys.argv[sys.argv.index('--')+1]))
