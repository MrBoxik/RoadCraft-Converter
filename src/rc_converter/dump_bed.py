"""Map a source tipper rig to a native powered addon."""
import numpy as np

from .configure_values import sub, vec


def recover_dump_bed(bro, paths, matrices):
    settings = bro.get('dumpConstraintSettings', {})
    if not settings.get('isEnabled'):
        return None
    controller = bro.get('constraintControllerSettings', {})
    lift = next((c for c in controller.get('controllableConstraints', [])
                 if c.get('constraintName') == settings.get('dumpConstraintName') and c.get('isAngular')), None)
    lid = next((state for c in controller.get('poweredConstraints', [])
                if c.get('constraintName', '').lower() in ('lid', 'tailgate')
                for name,state in c.get('states', {}).items()
                if name.lower() in ('open','opened') and state.get('isAngular')), None)
    beds = [i for i, path in enumerate(paths)
            if path.rsplit('|', 1)[-1].lower() in ('bonesideboard_cdt','bonecart_cdt','bonedump_cdt')]
    if not lift or len(beds) != 1:
        return None
    bed = beds[0]
    gates = [i for i, path in enumerate(paths) if path.rsplit('|', 1)[0] == paths[bed]
             and path.rsplit('|', 1)[-1].lower() in ('bonecartlid_cdt','bonelid_cdt','bonetailgate_cdt')]
    gate = gates[0] if lid and len(gates)==1 else None
    origin = matrices[bed, 3, :3][[2, 1, 0]]
    root = 'RC_DUMP_ROOT_cdt'
    definitions = [
        {'source': bed, 'name': 'RC_DUMP_BED_cdt', 'parent': root, 'physical': True},
    ]
    if gate is not None:
        definitions.append({'source':gate,'name':'RC_DUMP_GATE_cdt','parent':'RC_DUMP_BED_cdt','physical':True})
    rear = paths[bed].rsplit('|', 2)[-2]
    links = []
    for chain in bro.get('ikSettings', {}).get('chains', {}).values():
        nodes = chain.get('ikChainBodies', [])
        ends = chain.get('effectors', [])
        joints = chain.get('ikConstraints', [])
        if (gate is not None and len(nodes)==4 and len(ends)==1 and nodes[0]==paths[gate].rsplit('|',1)[-1]
                and ends[0].get('bodyPhysName')==paths[bed].rsplit('|',1)[-1]
                and len(joints)==3 and joints[0].get('type')==joints[2].get('type')=='PRISMATIC'
                and joints[1].get('limitType')=='DEGREE'):
            ids=[[i for i,path in enumerate(paths) if path.rsplit('|',1)[-1]==name] for name in nodes[1:]]
            if all(len(match)==1 for match in ids):
                segments=[]
                parent='RC_DUMP_GATE_cdt'
                for i,(match,joint) in enumerate(zip(ids,joints)):
                    idx=match[0]
                    name=f'RC_GATE_LINK_{i}'
                    axis=(np.array(joint['vAxis'])@matrices[idx,:3,:3])[[2,1,0]]
                    definitions.append({'source':idx,'name':name,'parent':parent})
                    segments.append({'name':name,'axis':axis.tolist(),'type':'Hinge' if i==1 else 'Slider'})
                    parent=name
                links.append({'gateSegments':segments})
            continue
        if len(nodes) != 3 or nodes[0] != paths[bed].rsplit('|', 1)[-1] or len(ends) != 1 or ends[0].get('bodyPhysName') != rear:
            continue
        if [joint.get('type') for joint in chain.get('ikConstraints', [])] != ['HINGE2', 'PRISMATIC']:
            continue
        matches = [[i for i, path in enumerate(paths) if path.rsplit('|', 1)[-1] == name] for name in nodes[1:]]
        if not all(len(indices) == 1 for indices in matches):
            continue
        base, rod = (indices[0] for indices in matches)
        if np.linalg.norm(matrices[rod, 3, :3] - matrices[base, 3, :3]) < 1e-5:
            continue
        name = f'RC_DUMP_LINK_{len(links)}'
        definitions += [
            {'source': base, 'name': name, 'parent': 'RC_DUMP_BED_cdt'},
            {'source': rod, 'name': name + '_ROD', 'parent': name},
        ]
        axis = (matrices[rod, 3, :3] - matrices[base, 3, :3])[[2, 1, 0]]
        links.append({'name': name, 'axis': (axis / np.linalg.norm(axis)).tolist(), 'base': base, 'rod': rod,
                      'stroke': float(joints[1].get('max', 0))})
    preview = bro.get('previewConstraintMotorValueChanger', {}).get('changer', {}).get('sequences', {})
    gate_targets = [abs(float(item['targetValue'])) for sequence in preview.values()
                    for item in sequence.get('data', []) if item.get('constraintName') in ('lid','tailgate') and 'targetValue' in item]
    gate_angle = max([abs(float((lid or {}).get('targetAngle', 0))), *gate_targets])
    return {'root': root, 'origin': origin.tolist(), 'definitions': definitions,
            'sourceIndices': [i for i, path in enumerate(paths) if path == paths[bed] or path.startswith(paths[bed] + '|')],
            'links': links, 'lift': max(1, min(90, abs(float(lift.get('maxAngle', 0))))),
            'gate': -max(1, min(100, gate_angle)) if gate is not None else None}


def configure_dump_bed(addon, body, spec, mass):
    powered = sub(addon, 'PoweredConstraints')
    controls = [('RC_DUMP_BED_cdt', 'Raise or lower dump bed', spec['lift'], max(350, mass * .13))]
    if spec['gate'] is not None:
        controls.append(('RC_DUMP_GATE_cdt', 'Open or close tailgate', spec['gate'], max(40, mass * .01)))
    for action, (frame, title, angle, weight) in enumerate(controls, 1):
        body = sub(body, 'Body', ModelFrame=frame, Mass=round(weight), ImpactType='Truck', AngularDamping='.5')
        joint = sub(body, 'Constraint', Name=frame, Type='Hinge', AxisLocal='(0;0;1)',
                    MinLimit=min(0, angle), MaxLimit=max(0, angle))
        sub(joint, 'Motor', Type='Position', Force=round(mass * 100), Tau='.12', Damping='1')
        chain = sub(powered, 'Chain', Name=frame, Action=action, LocaleUid=title, ParentBodies=frame)
        group = sub(chain, 'Group', Id=frame)
        sub(group, 'Constraint', Name=frame, Position=angle, InitialFix='true', TerminalFix='true', SpeedMult='.25')
    if spec['links']:
        automatic = sub(addon, 'AutomaticIK')
        for link in spec['links']:
            if 'gateSegments' in link:
                parent=automatic
                for i,segment in enumerate(link['gateSegments']):
                    attrs={'ParentFrame':'RC_DUMP_GATE_cdt'} if i==0 else {'AttachToFrame':'RC_DUMP_BED_cdt','AttachOffset':'(0;0;0)'} if i==2 else {}
                    parent=sub(parent,'IKBone',ModelFrame=segment['name'],**attrs)
                    sub(parent,'IKJoint',Type=segment['type'],AxisLocal=vec(segment['axis']))
                continue
            base = sub(automatic, 'IKBone', ModelFrame=link['name'], ParentFrame='RC_DUMP_BED_cdt')
            sub(base, 'IKJoint', Type='Hinge2', AxisLocal=vec(link['axis']))
            rod = sub(base, 'IKBone', ModelFrame=link['name'] + '_ROD',
                      AttachToFrame=spec['root'], AttachOffset='(0;0;0)')
            sub(rod, 'IKJoint', Type='Slider', AxisLocal=vec(link['axis']))
            if terminal := link.get('terminalRod'):
                pin = sub(automatic, 'IKBone', ModelFrame=terminal['frame'], ParentFrame=spec['root'])
                sub(pin, 'IKJoint', Type='Hinge2', AxisLocal=vec(link['axis']))
                aim = sub(pin, 'IKBone', ModelFrame=terminal['aimFrame'],
                          AttachToFrame='RC_DUMP_BED_cdt', AttachOffset='(0;0;0)')
                sub(aim, 'IKJoint', Type='Slider', AxisLocal=vec(link['axis']))


def limit_lift_for_pistons(spec, report, data):
    """Measure each telescoping sleeve using the source skin weight fractions."""
    matrices = data['matrices']
    pivot = np.array(spec['origin'])
    for link in spec['links']:
        if 'base' not in link:
            continue
        base, rod = link['base'], link['rod']
        anchor = matrices[base, 3, :3][[2, 1, 0]]
        tip = matrices[rod, 3, :3][[2, 1, 0]]
        axis = np.array(link['axis'])
        projections = []
        fractions = []
        radii = []
        for row in report['rows']:
            key = row['key']
            ids, weights = data.get(key+'_bones'), data.get(key+'_weights')
            if ids is None:
                continue
            matrix = matrices[row['node']]
            weight_total=weights.sum(1)
            base_weight=np.where(ids==base,weights,0).sum(1)
            rod_weight=np.where(ids==rod,weights,0).sum(1)
            mask=(weight_total>0)&(base_weight+rod_weight==weight_total)
            if mask.any():
                points=(data[key+'_xyz'][mask]@matrix[:3,:3]+matrix[3,:3])[:,[2,1,0]]-anchor
                axial=points@axis
                projections.extend(axial)
                fractions.extend(rod_weight[mask]/weight_total[mask])
                radii.extend(np.linalg.norm(points-axial[:,None]*axis,axis=1))
        if not projections:
            continue
        axial=np.asarray(projections);fractions=np.round(fractions,2);radii=np.asarray(radii)
        stages=[]
        for fraction in sorted(set(fractions)):
            selected=fractions==fraction
            lo,hi=np.quantile(axial[selected],[.02,.98])
            if hi-lo>.1:
                stages.append((fraction,float(lo),float(hi),float(np.quantile(radii[selected],.5))))
        if len(stages)<2:
            continue
        rest = np.linalg.norm(tip-anchor)
        fraction,lo,hi,radius=stages[-1]
        # Some source rigs skin all visible sleeves to intermediate fractions.
        # Export a terminal rod where no full-weight shaft spans the final pin.
        if .5<fraction<.95 and .015<radius<.20:
            length=min(hi-lo,rest*.82)
            if length>.1 and rest-length<hi:
                link['terminalRod']={'frame':link['name']+'_PIN','aimFrame':link['name']+'_AIM',
                                     'tip':(tip-pivot).tolist(),'anchor':(anchor-pivot).tolist(),
                                     'axis':link['axis'],'length':float(length),'radius':radius*.63}
                stages.append((1.,float(rest-length),float(rest),radius*.63))
        stroke=min(max(0,(a[2]-b[1]-.045)/(b[0]-a[0])) for a,b in zip(stages,stages[1:]))
        if link['stroke']>0:
            stroke = min(stroke,link['stroke'])
        link['stageFractions']=[stage[0] for stage in stages]
        link['exportedStroke'] = float(stroke)
        for degrees in range(1,int(spec['lift'])+1):
            c,s = np.cos(np.deg2rad(degrees)),np.sin(np.deg2rad(degrees))
            x,y,z = anchor-pivot
            moved = pivot+[c*x-s*y,s*x+c*y,z]
            if np.linalg.norm(tip-moved)-rest > stroke:
                spec['lift'] = max(1,degrees-1)
                break


def limit_lift_for_tyres(spec, report, data, wheels, groups):
    bed_points = []
    for row in report['rows']:
        if row['node'] not in spec['sourceIndices'] or not row['path'].rsplit('|',1)[-1].startswith('cdt_'):
            continue
        matrix = data['matrices'][row['node']]
        bed_points.append((data[row['key']+'_xyz']@matrix[:3,:3]+matrix[3,:3])[:,[2,1,0]])
    if not bed_points:
        return
    pivot = np.array(spec['origin'])
    points = np.concatenate(bed_points)
    local = points-pivot
    for wheel in wheels:
        position = np.array(wheel['pos'])
        geometry = groups[wheel['wheelGroup']]
        # Include clearance for the chain and a small amount of wheel travel.
        selected = np.abs(points[:,2]-position[2]) < geometry['width']/2+.04
        if not selected.any():
            continue
        radius = geometry['radius']+.08
        rest = np.linalg.norm(points[selected,:2]-position[:2],axis=1).min()
        threshold = min(radius,rest-.025)
        for angle in range(1,int(spec['lift'])+1):
            c,s=np.cos(np.deg2rad(angle)),np.sin(np.deg2rad(angle))
            moved=local[selected,:2]@np.array([[c,s],[-s,c]])+pivot[:2]
            if np.linalg.norm(moved-position[:2],axis=1).min()<threshold:
                spec['lift']=max(1,angle-2)
                break
