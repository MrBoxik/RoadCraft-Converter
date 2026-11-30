"""Recover steering pivots and exhaust effects from the source rig."""
import re
from os.path import commonprefix

import numpy as np


def recover_chassis(bro, paths, matrices, wheels):
    controls = bro.get('truckSettings', {}).get('controllableSteeringConstraints', [])
    if not controls or any(w['steering'] for w in wheels):
        return None
    if recover_steering_rods(controls, wheels):
        return None
    named = [c for c in controls if c.get('constraintName', '').casefold() == 'steering']
    if named:
        controls = named
    front = [paths[w['frame']].rsplit('|', 1)[0] for w in wheels if not w['rear']]
    rear = [paths[w['frame']].rsplit('|', 1)[0] for w in wheels if w['rear']]
    # Some articulated sources omit the axle role on every socket.
    if not rear and len(controls)==1:
        parents={paths[w['frame']].rsplit('|',1)[0] for w in wheels}
        for carrier in parents:
            if all(p==carrier or p.startswith(carrier+'|') for p in parents):
                front=[p for p in front if p!=carrier]
                rear=[carrier]
                for wheel in wheels:
                    wheel['rear']=paths[wheel['frame']].rsplit('|',1)[0]==carrier
                break
    if len(controls) != 1:
        raise ValueError('Unsupported articulated steering layout')
    control = controls[0]
    low, high = sorted((float(control.get('minAngle', 0)), float(control.get('maxAngle', 0))))
    if not control.get('isAngular') or not -65 <= low < 0 < high <= 65:
        raise ValueError('Unsupported articulated steering limits')
    front_path = '|'.join(commonprefix([p.split('|') for p in front])) if front else ''
    rear_path = '|'.join(commonprefix([p.split('|') for p in rear])) if rear else ''
    pivot_path = front_path.rsplit('|', 1)[0]
    if pivot_path == rear_path and front_path.lower().endswith('_cdt'):
        pivot_path = front_path
    rear_branch = rear_path
    if rear_path.startswith(front_path+'|') and rear_path.lower().endswith('_cdt'):
        # The driven cab is the root; its trailing axle turns on the
        # first joint below the cab. Lock any additional roll/pitch joints.
        pivot_path = rear_path[:len(front_path)+1]+rear_path[len(front_path)+1:].split('|')[0]
        rear_branch = pivot_path
    elif not rear_path or not pivot_path.startswith(rear_path + '|') or paths.count(pivot_path) != 1:
        # Some rigs place every wheel socket under the scene root. The
        # driver body identifies the cab and its two physical ancestors
        # identify the steering carrier and the trailing chassis.
        driver = bro.get('driverBone')
        candidates = [path for path in paths if path.rsplit('|',1)[-1] == driver]
        if len(candidates) != 1 or controls[0].get('constraintName', '').lower() != 'steering':
            candidates = [path.rsplit('|',1)[0] for path in paths if path.endswith('|ctrl_steering_wheel')]
        if len(candidates) != 1:
            raise ValueError('Articulated steering pivot cannot be identified')
        front_path = candidates[0]
        while front_path and not front_path.lower().endswith('_cdt'):
            front_path = front_path.rpartition('|')[0]
        pivot_path = front_path.rsplit('|', 1)[0]
        rear_path = pivot_path.rsplit('|', 1)[0]
        if not rear_path.lower().endswith('_cdt'):
            rear_path,pivot_path = pivot_path,front_path
        if not all(path.lower().endswith('_cdt') and paths.count(path) == 1
                   for path in (front_path,pivot_path,rear_path)):
            raise ValueError('Articulated steering pivot cannot be identified')
        pivot_x = matrices[paths.index(pivot_path), 3, 2]
        rear_wheels = [matrices[w['frame'], 3, 2] < pivot_x for w in wheels]
        if not any(rear_wheels) or all(rear_wheels):
            raise ValueError('Articulated steering pivot does not separate axle groups')
        for wheel,is_rear in zip(wheels,rear_wheels):
            wheel['rear'] = bool(is_rear)
        rear_branch = rear_path
    front,rear = front_path,rear_path
    # The intermediate carrier owns the front half of the steering joint.
    # Its child supports the cab's roll joint, which is locked in this adapter.
    links = []
    for chain in bro.get('ikSettings', {}).get('chains', {}).values():
        bodies = chain.get('ikChainBodies', [])
        ends = chain.get('effectors', [])
        if len(bodies) != 3 or bodies[0] != rear.rsplit('|', 1)[-1] or len(ends) != 1:
            continue
        if ends[0].get('bodyPhysName') != pivot_path.rsplit('|', 1)[-1]:
            continue
        if [joint.get('type') for joint in chain.get('ikConstraints', [])] != ['HINGE', 'PRISMATIC']:
            continue
        matches = [[i for i, path in enumerate(paths) if path.rsplit('|', 1)[-1] == name] for name in bodies[1:]]
        if all(len(indices) == 1 for indices in matches):
            base, rod = (indices[0] for indices in matches)
            links.append({'base': base, 'rod': rod, 'offset': matrices[rod, 3, :3][[2, 1, 0]].tolist()})
    return {'front': front, 'carrier': '' if rear_branch == pivot_path else pivot_path,
            'rear': rear_branch, 'pivotIndex': paths.index(pivot_path), 'links': links,
            'pivot': matrices[paths.index(pivot_path), 3, :3][[2, 1, 0]].tolist(),
            'limits': [low, high], 'frame': 'RC_REAR_cdt'}


def recover_steering_rods(controls, wheels):
    rods = {c.get('constraintName', '').lower(): c for c in controls if c.get('isAngular')}
    front = rods.get('steering_rod')
    if not front:
        return False
    rear = rods.get('steering_rod_rear')
    for wheel in wheels:
        control = rear if wheel['rear'] else front
        if not control:
            continue
        angle = max(abs(float(control.get(key, 0))) for key in ('minAngle', 'maxAngle'))
        if not wheel['rear'] and not angle:
            return False
        wheel['steering'] = min(60, angle) * (-1 if wheel['rear'] else 1)
    return True


def recover_linked_rear(bro, paths, matrices, wheels):
    """Recover a permanently linked trailer from the source wheel hierarchy."""
    trailer = [w for w in wheels if re.search(r'(?:semi)?trailer', w['name'], re.I)]
    if not trailer:
        return None
    tractor = [w for w in wheels if w not in trailer]
    if not tractor or len(trailer)<2:
        raise ValueError('Trailer-only layout needs a separate drawbar or saddle class.')
    wheel_paths = [paths[w['frame']] for w in trailer]
    truck_paths = [paths[w['frame']] for w in tractor]
    parts = wheel_paths[0].split('|')
    candidates = ['|'.join(parts[:length]) for length in range(1,len(parts))]
    pivot = next((p for p in candidates if p.lower().endswith('_cdt') and paths.count(p)==1
                  and all(w.startswith(p+'|') for w in wheel_paths)
                  and not any(w.startswith(p+'|') for w in truck_paths)),None)
    if pivot is None:
        raise ValueError('Trailer wheel sockets have no unambiguous shared coupling frame.')
    for w in trailer:
        w.update(linked=True, rear=True, steering=0, torque='none')
    if not any(w['steering'] for w in tractor):
        controls=bro.get('truckSettings',{}).get('controllableSteeringConstraints',[])
        primary=next((c for c in controls if c.get('isAngular') and c.get('constraintName')=='steering_rod'),None)
        if primary:
            angle=min(60,max(abs(float(primary.get('minAngle',0))),abs(float(primary.get('maxAngle',0)))))
            front=max(w['pos'][0] for w in tractor)
            for wheel in tractor:
                if front-wheel['pos'][0]<.08:
                    wheel['steering']=angle
    point=matrices[paths.index(pivot),3,:3][[2,1,0]].tolist()
    return {'path':pivot,'frame':'RC_TRAILER_cdt','pivot':point,
            'massFraction':len(trailer)/len(wheels)}


def exhaust_locators(paths, matrices):
    outlets = []
    for index, path in enumerate(paths):
        leaf = path.rsplit('|', 1)[-1]
        if not re.fullmatch(r'(?:sfx_)?exhaust(?:_\w+)?', leaf, re.I):
            continue
        if paths.count(path) != 1:
            continue
        outlets.append(matrices[index, 3, :3][[2, 1, 0]].tolist())
    return outlets
