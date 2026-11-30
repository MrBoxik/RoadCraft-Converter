"""Recover two source tread loops for the opt-in fixed-belt approximation."""
import numpy as np


def convex_hull(points):
    points = sorted(set(map(tuple, points)))

    def chain(order):
        result = []
        for point in order:
            while len(result) >= 2:
                a, b = result[-2:]
                turn = (b[0]-a[0])*(point[1]-a[1])-(b[1]-a[1])*(point[0]-a[0])
                if turn > 0:
                    break
                result.pop()
            result.append(point)
        return result

    return np.array(chain(points)[:-1] + chain(reversed(points))[:-1])


def recover_tracks(settings, slots, position, resolve_wheel, decode_model):
    tracks = settings.get('tracks', [])
    if not 2 <= len(tracks) <= 8:
        raise ValueError('Track export requires two to eight declared tread loops.')
    belt_specs = []
    for track in tracks:
        section = track['section']
        length = float(section['segmentLength']) * len(section['segmentBones'])
        height = float(section['height'])
        if length <= .1 or not 0 < height < .5:
            raise ValueError('Invalid source tread section dimensions.')
        rollers = []
        ids = track['wheelIds']
        if any(not isinstance(index, int) or not 0 <= index < len(slots) for index in ids):
            raise ValueError('Track references a wheel outside the source wheel table.')
        slots_and_roles=[(slots[i],False) for i in ids]
        slots_and_roles.extend((slot,True) for slot in track.get('visualWheelSlots',[]))
        for slot,visual_only in slots_and_roles:
            template, scale, definition = resolve_wheel(slot)
            if not template:
                continue
            name = slot['geomName']
            point = position(name)
            props = definition.get('truckWheel', {})
            radius = float(props.get('radius', 1)) * scale
            if visual_only and radius <= .025:
                continue
            if not .025 < radius < 2.5:
                raise ValueError(f'Invalid source track roller radius at {name}.')
            rollers.append({'name':name, 'pos':point, 'template':template, 'sourceScale':scale,
                            'radius':radius, 'width':float(props.get('width', .5))*scale})
            decode_model(template)
        if len(rollers)<2:
            raise ValueError('Track loop has fewer than two recoverable rollers.')
        side = float(np.median([r['pos'][2] for r in rollers]))
        if abs(side)<.15 or any(side*r['pos'][2]<=0 for r in rollers):
            raise ValueError('Track rollers do not form a single-side tread loop.')
        circle = np.stack((np.cos(np.arange(24)*np.pi/12),np.sin(np.arange(24)*np.pi/12)),axis=1)
        contour = convex_hull(np.concatenate([
            np.array(r['pos'][:2])+(r['radius']+.025)*circle for r in rollers
        ]))
        if len(contour)<4 or np.ptp(contour[:,0])<.1:
            raise ValueError('Track rollers do not span a usable tread loop.')
        template = decode_model(section['tpl'])
        belt_specs.append({'template':template, 'length':length, 'side':side, 'height':height,
                           'contour':contour.tolist(), 'rollers':rollers, 'segmentBones':section['segmentBones']})
    # Some machines have four ground belts. Others have two ground belts
    # plus smaller drive chains above them. Keep the chains visual only.
    ground = min(min(p[1] for p in b['contour']) for b in belt_specs)
    support=[]
    for sign in (1,-1):
        candidates=[]
        for belt in belt_specs:
            outline=np.array(belt['contour'])
            span=float(np.ptp(outline[:,0]))
            if sign*belt['side']>0 and span>=.8 and outline[:,1].min()<=ground+.30:
                candidates.append((span,belt))
        selected=[]
        for _,belt in sorted(candidates,key=lambda item:item[0],reverse=True):
            lo,hi=np.min(belt['contour'],axis=0)[0],np.max(belt['contour'],axis=0)[0]
            if any(min(hi,prev_hi)>max(lo,prev_lo)+.25 for prev_lo,prev_hi,_ in selected):
                continue
            selected.append((lo,hi,belt))
        support.append(selected)
    if not support[0] or len(support[0])!=len(support[1]):
        raise ValueError('Ground tread loops do not form balanced left/right contacts.')
    rollers=[r for side in support for _,_,belt in side for r in belt['rollers']]
    radius = max(.18,min(.55,float(np.median([r['radius'] for r in rollers]))))
    width = max(.20,min(.75,float(np.quantile([r['width'] for r in rollers],.75))))
    wheels = []
    for side in support:
        middle=(min(lo for lo,_,_ in side)+max(hi for _,hi,_ in side))*.5
        for lo,hi,belt in side:
            low,high=lo+radius,hi-radius
            if high-low < radius:
                raise ValueError('Track has insufficient space for independent support contacts.')
            ground=float(np.min(belt['contour'],axis=0)[1])-belt['height']*.5
            contacts=np.linspace(high,low,3 if len(side)==1 else 2)
            for i,x in enumerate(contacts):
                steer=(16,0,-16)[i] if len(side)==1 else (16 if x>middle else -16)
                wheels.append({'name':f'Track support {len(wheels)+1}','pos':[float(x),ground+radius,belt['side']],
                               'radius':radius,'rear':bool(x<middle-.03),'right':belt['side']<0,'steering':steer,
                               'wheelGroup':0,'handbrake':True,'torque':'defaults'})
    group={'template':None,'sourceScale':1,'sourceRadius':radius,'radius':radius,'width':width,
           'mass':160,'rimRadius':radius*.75,'softness':.2,'radiusOffset':0,'drum':False}
    return belt_specs,wheels,group
