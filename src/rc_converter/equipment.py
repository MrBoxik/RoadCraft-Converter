"""Translate source machinery controllers into available native motion."""
import math,re

import numpy as np


def recover_pump(bro, paths, matrices, frame):
    pump = bro['concretePaverSettings']
    controller = bro['constraintControllerSettings']
    source_stages = controller['constraintSequentialChains'][pump['armSequentialChain']]['links']
    slew = frame(bro['resetModuleSettings']['moduleRootBody'])
    joints = list(dict.fromkeys(c['constraintName'] for stage in source_stages.values()
                                for c in stage['constraints'] if c.get('isAngular')))
    if not joints or joints[0] != pump['armVerticalConstraint']:
        raise ValueError('arm sequence has no lift constraint')
    names = {joint: f'RC_PUMP_JOINT_{i}_cdt' for i, joint in enumerate(joints)}
    stages = [{names[c['constraintName']]: float(c['maxAngle']) for c in stage['constraints']
               if c.get('isAngular') and 'maxAngle' in c} for stage in source_stages.values()]
    root = 'RC_PUMP_ROOT_cdt'
    pivot = 'RC_PUMP_SLEW_cdt'
    definitions = [{'source': slew, 'name': pivot, 'parent': root, 'physical': True, 'role': 'slew',
                    'axis': reflected_axis(matrices[slew,1,:3])}]
    parent = pivot
    remaining = set(joints)
    while remaining:
        previous_path = paths[definitions[-1]['source']]
        children = [(i, re.sub(r'[^a-z0-9]', '', p.rsplit('|',1)[-1].lower()))
                    for i,p in enumerate(paths) if p.rsplit('|',1)[0] == previous_path]
        matches = [(joint, i) for joint in remaining for i, leaf in children
                   if leaf.endswith(re.sub(r'[^a-z0-9]', '', joint.lower())+'cdt')]
        if len(matches) != 1:
            raise ValueError('cannot match the next arm constraint to a unique boom hinge')
        joint, source = matches[0]
        remaining.remove(joint)
        name = names[joint]
        limits = [0, *(stage[name] for stage in stages if name in stage)]
        definitions.append({'source': source, 'name': name, 'parent': parent, 'physical': True,
                            'role': 'segment', 'limits': [min(limits), max(limits)],
                            'axis': reflected_axis(matrices[source,0,:3])})
        parent = name
    physical = {paths[d['source']].rsplit('|',1)[-1]: d['name'] for d in definitions}
    visual_defs, hydraulic, markers = recover_visual_ik(bro, paths, matrices, physical, 'RC_PUMP_HYDRAULIC')
    definitions.extend(visual_defs)
    speeds = {}
    for stage in source_stages.values():
        for c in stage['constraints']:
            if c['constraintName'] in names and c.get('angularSpeed'):
                speeds.setdefault(names[c['constraintName']], abs(float(c['angularSpeed'])))
    roots = [d['source'] for d in definitions]
    return {'root': root, 'origin': matrices[slew,3,:3][[2,1,0]].tolist(), 'definitions': definitions,
            'sourceIndices': [i for i,p in enumerate(paths) if any(p == paths[j] or p.startswith(paths[j]+'|') for j in roots)],
            'stages': stages, 'speeds':speeds, 'lift':names[pump['armVerticalConstraint']],
            'slew': pivot, 'ik':hydraulic, 'ikEffectors':markers}


def reflected_axis(vector):
    direction = -np.asarray(vector)[[2,1,0]]
    return (direction/np.linalg.norm(direction)).tolist()


def recover_visual_ik(bro, paths, matrices, physical, prefix='RC_LINK'):
    """Translate source visual joints, including dependent rocker linkages."""
    leaves = {path.rsplit('|', 1)[-1]: i for i, path in enumerate(paths)}
    source_chains = {}
    for spec in bro.get('ikSettings', {}).get('chains', {}).values():
        bodies, constraints = spec.get('ikChainBodies', []), spec.get('ikConstraints', [])
        effectors = spec.get('effectors', [])
        if not bodies or bodies[0] not in physical or len(effectors) != 1:
            continue
        if len(bodies) < 3 or len(constraints) != len(bodies)-1:
            continue
        if effectors[0].get('bodyIKName') != bodies[-1]:
            continue
        if not all(name in leaves for name in [*bodies, effectors[0].get('bodyPhysName')]):
            continue
        if any(c.get('type', 'HINGE') not in ('HINGE', 'HINGE2', 'PRISMATIC') for c in constraints):
            continue
        # Later source declarations supersede older declarations of the same chain.
        source_chains[tuple(bodies)] = spec
    pending = list(source_chains.values())
    pending_bones = {name for spec in pending for name in spec['ikChainBodies'][1:]}
    resolved = dict(physical)
    definitions, links, markers = [], [], []
    while pending:
        ready = []
        for spec in pending:
            target_name = spec['effectors'][0]['bodyPhysName']
            if target_name in pending_bones and target_name not in resolved:
                continue
            target_path = paths[leaves[target_name]]
            ancestors = [(len(paths[leaves[name]]), name) for name in resolved
                         if target_path == paths[leaves[name]] or target_path.startswith(paths[leaves[name]]+'|')]
            if ancestors:
                ready.append((spec, max(ancestors)[1]))
        if not ready:
            break
        for spec, target_name in ready:
            bodies = spec['ikChainBodies']
            parent = physical[bodies[0]]
            chain = []
            number = len(links)
            for joint, source_name in enumerate(bodies[1:]):
                index = leaves[source_name]
                name = f'{prefix}_{number}_{chr(65+joint)}'
                constraint = spec['ikConstraints'][joint]
                kind = constraint.get('type', 'HINGE')
                vector = np.asarray(constraint.get('vAxis', [1, 0, 0]), dtype=float)@matrices[index, :3, :3]
                axis = reflected_axis(vector) if kind != 'PRISMATIC' else vector[[2, 1, 0]]/np.linalg.norm(vector)
                definitions.append({'source': index, 'name': name, 'parent': parent, 'physical': False})
                chain.append({'frame': name, 'type': {'HINGE':'Hinge','HINGE2':'Hinge2','PRISMATIC':'Slider'}[kind],
                              'axis': list(axis)})
                resolved[source_name] = name
                parent = name
            end_index = leaves[bodies[-1]]
            effector = spec['effectors'][0]
            offset = effector.get('offsetIk', [0, 0, 0])
            offset = np.asarray([offset.get(k, 0) for k in 'xyz'] if isinstance(offset, dict) else offset)
            endpoint = offset@matrices[end_index, :3, :3]+matrices[end_index, 3, :3]
            endpoint = endpoint[[2, 1, 0]]
            if np.linalg.norm(offset) > 1e-6:
                name = f'{prefix}_{number}_END'
                definitions.append({'source': end_index, 'name': name, 'parent': parent,
                                    'physical': False, 'bind': False, 'position': endpoint.tolist()})
                chain.append({'frame': name, 'type': 'Hinge', 'axis': chain[-1]['axis']})
                markers.append({'frame': name, 'position': endpoint.tolist()})
            target_index = leaves[target_name]
            target_position = matrices[target_index, 3, :3][[2, 1, 0]]
            links.append({'base': chain[0]['frame'], 'rod': chain[-1]['frame'],
                          'parent': physical[bodies[0]], 'target': resolved[target_name],
                          'offset': (endpoint-target_position).tolist(), 'bones': chain})
            pending.remove(spec)
    return definitions, links, markers


def recover_rotators(bro, paths, matrices):
    rotators = []
    mixer = bro.get('concreteMixerSettings', {})
    travel_rotator = mixer.get('mixerDisabledRotatorName') if mixer.get('isEnabled') else None
    seen = set()
    for name, spec in bro.get('propTruckRotatorController', {}).get('rotators', {}).items():
        engine_driven = spec.get('rotatorStartStopCondition', {}).get('__type') == 'RotatorStartStopConditionEngineOnOffNative'
        if not engine_driven and name != travel_rotator:
            continue
        frames = [i for i,p in enumerate(paths) if p.rsplit('|',1)[-1] == spec.get('rotatorBone')]
        scalers = spec.get('velocityScalers', {})
        speed = float(scalers.get('Speed', next(iter(scalers.values())) if len(scalers)==1 else {}).get('value', 0))
        axis = np.asarray(spec.get('axis', [0,0,0]), dtype=float)
        if len(frames) != 1 or not speed or np.linalg.norm(axis) < 1e-6:
            continue
        index = frames[0]
        if index in seen:
            continue
        seen.add(index)
        direction = reflected_axis(axis@matrices[index,:3,:3])
        # RoadCraft stores degrees per second. Native Rotator uses radians.
        rotators.append({'source':index,'frame':f'RC_ROTATOR_{index}','axis':direction,'speed':math.radians(speed)})
    return rotators
