"""Build rigid source tread loops and original roller visuals in Blender."""
import json

import numpy as np


def source_parts(source, template):
    report=json.loads((source/(template+'.json')).read_text())
    with np.load(source/(template+'.npz')) as data:
        matrices=data['matrices']
        for row in report['rows']:
            if not row['material'].get('shadingMtl_Tex'):
                continue
            key=row['key']
            frame=matrices[row['node']]
            points=data[key+'_xyz']@frame[:3,:3]+frame[3,:3]
            faces=data[key+'_faces']
            if np.linalg.det(frame[:3,:3])<0:
                faces=faces[:,::-1]
            yield row,points,faces,data[key+'_uv']


def section_basis(source, track):
    template=track['template']
    paths=json.loads((source/(template+'.json')).read_text())['paths']
    names=track['segmentBones']
    with np.load(source/(template+'.npz')) as data:
        positions=data['matrices'][:,3,:3]
    ends=[]
    for name in (names[0],names[-1]):
        indices=[i for i,path in enumerate(paths) if path.rsplit('|',1)[-1]==name]
        if len(indices)!=1:
            raise ValueError(f'Cannot resolve tread segment frame {name}.')
        ends.append(positions[indices[0]])
    along=ends[1]-ends[0]
    length=np.linalg.norm(along)
    if length<.05 or abs(along[1])>length*.25:
        raise ValueError('Source tread segment frames do not form a horizontal section.')
    along/=length
    side=np.cross(along,[0,1,0])
    side/=np.linalg.norm(side)
    return np.array([along,np.cross(side,along),side])


def export_tracks(source, tracks, make, coord):
    objects=[]
    for track in tracks:
        points=np.array(track['contour'])
        delta=np.roll(points,-1,axis=0)-points
        lengths=np.linalg.norm(delta,axis=1)
        tangents=delta/lengths[:,None]
        outward=tangents[:,[1,0]]*[1,-1]
        edges=np.concatenate(([0],np.cumsum(lengths)))
        count=max(3,round(edges[-1]/track['length']))
        if count>100:
            raise ValueError('Track section count exceeds the export budget.')
        pitch=edges[-1]/count
        basis=section_basis(source,track)
        parts=[(row,xyz@basis.T,tri,uv) for row,xyz,tri,uv in source_parts(source,track['template'])]
        if not parts:
            raise ValueError('Source tread section has no textured render mesh.')
        atlas_points=np.concatenate([part[1] for part in parts])
        extent=np.ptp(atlas_points,axis=0)
        if not .60*track['length']<extent[0]<1.65*track['length']:
            raise ValueError('Source tread mesh length does not match its segment frames.')
        center=(atlas_points.max(0)+atlas_points.min(0))*.5
        for row,xyz,tri,uv in parts:
            step=np.arange(count)[:,None]*pitch
            distances=(step+(xyz[None,:,0]-center[0])*pitch/track['length'])%edges[-1]
            segment=np.searchsorted(edges,distances,side='right')-1
            travel=distances-edges[segment]
            xy=points[segment]+travel[:,:,None]*tangents[segment]
            xy+=(xyz[None,:,1,None]-center[1])*outward[segment]
            width=np.broadcast_to((xyz[:,2]-center[2])+track['side'],distances.shape)
            world=np.concatenate((xy,width[:,:,None]),axis=2).reshape(-1,3)
            faces=(tri[None,:,:]+np.arange(count)[:,None,None]*len(xyz)).reshape(-1,3)
            for obj,_ in make(row,world*[1,1,-1],faces,np.tile(uv,(count,1))):
                objects.append(obj)
        for roller in track['rollers']:
            for row,xyz,faces,uv in source_parts(source,roller['template']):
                xyz=xyz*roller['sourceScale']
                if roller['pos'][2]<0:
                    xyz[:,0]*=-1
                    faces=faces[:,::-1]
                points=coord(xyz)+np.array(roller['pos'])*[1,1,-1]
                objects.extend(obj for obj,_ in make(row,points,faces,uv))
    return objects
