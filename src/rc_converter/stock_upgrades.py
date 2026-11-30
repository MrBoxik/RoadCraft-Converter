"""Use the installed SnowRunner component classes on compatible RoadCraft chassis."""
from copy import deepcopy
from math import isfinite, log
import struct
from xml.etree import ElementTree as ET

from .configure_values import sub, write
from .native_classes import resolve_class


ENGINE_TYPES = {
    'scout': ('e_ru_scout_old', 'e_ru_scout_modern', 'e_us_scout_old', 'e_us_scout_modern'),
    'truck': ('e_ru_truck_old', 'e_ru_truck_modern', 'e_us_truck_old_heavy', 'e_us_truck_modern'),
    'special': ('e_ru_special', 'e_us_special'),
}
WHEEL_TYPES = {
    True: ('wheels_scout1', 'wheels_scout2'),
    False: ('wheels_medium_double_front', 'wheels_heavy_single', 'wheels_heavy_single2'),
}

PAIRED_WHEELS = 'wheels_medium_double'


def mesh_bounds(archive, mesh):
    with archive.open('[meshes]/'+mesh.replace('/', '_').lower()) as file:
        length, = struct.unpack('<I', file.read(4))
        if not 0 < length < 1024*1024:
            raise ValueError('Invalid mesh header')
        file.seek(length, 1)
        magic, _, *bounds = struct.unpack('<2I6f', file.read(32))
    if magic != 20180835 or not all(isfinite(v) for v in bounds):
        raise ValueError('Invalid mesh bounds')
    return bounds


def read_stock_upgrades(classes, meshes):
    names = {name.lower(): name for name in classes.namelist()}
    upgrades = {}
    families = {
        'engines': tuple(name for choices in ENGINE_TYPES.values() for name in choices),
        'gearboxes': ('gearboxes_scouts', 'gearboxes_trucks', 'gearboxes_special'),
        'winches': ('winches_scouts', 'winches_medium_trucks', 'winches_heavy_trucks'),
        'wheels': (*WHEEL_TYPES[True], *WHEEL_TYPES[False], PAIRED_WHEELS),
    }

    def base_class(key, context):
        return '[media]/classes/'+key

    for family, items in families.items():
        for name in items:
            try:
                root = resolve_class(classes, names, base_class, base_class(f'{family}/{name}.xml', ''))
            except (KeyError, ValueError, ET.ParseError):
                continue
            upgrades[name] = root

    bounds = {}
    for name in families['wheels']:
        root = upgrades.get(name)
        if root is None:
            continue
        for part in root.iter():
            mesh = part.get('Mesh')
            if mesh is None or mesh in bounds:
                continue
            try:
                bounds[mesh] = mesh_bounds(meshes, mesh)
            except (KeyError, ValueError, struct.error):
                continue
    return upgrades, bounds


def vehicle_class(a):
    if a['scout']:
        return 'scout'
    if a['mass'] >= 18000 and a['wheelRadius'] >= .95:
        return 'special'
    return 'truck'


def append_powertrain_variants(family, variants, a, stock, base_torque=None):
    catalog, _ = stock
    kind = vehicle_class(a)
    if family == 'engines':
        candidates = [catalog[name] for name in ENGINE_TYPES[kind] if name in catalog]
        if not candidates:
            return 0
        donor = min(candidates, key=lambda root: abs(log(float(root[0].get('Torque'))/base_torque)))
        ratio = base_torque/float(donor[0].get('Torque'))
    elif family == 'gearboxes':
        donor = catalog.get({'scout':'gearboxes_scouts', 'truck':'gearboxes_trucks',
                             'special':'gearboxes_special'}[kind])
    else:
        if not a.get('hasWinchSockets'):
            return 0
        name = 'winches_scouts' if kind == 'scout' else (
            'winches_heavy_trucks' if a['mass'] >= 13500 else 'winches_medium_trucks')
        donor = catalog.get(name)

    if donor is None or donor.tag != variants.tag:
        return 0
    for item in donor:
        entry = deepcopy(item)
        entry.set('Name',a['id']+'_sr_'+entry.get('Name'))
        if family == 'engines':
            entry.set('Torque',str(round(float(entry.get('Torque'))*ratio)))
        game = entry.find('GameData')
        if game is not None:
            game.set('UnlockByExploration','false')
            game.attrib.pop('UnlockByObjective',None)
        variants.append(entry)
    return len(donor)


def wheel_mesh_fits(limits, group, scale):
    if limits is None or not group.get('meshWidth'):
        return False
    lateral = max(abs(limits[2]),abs(limits[5]))*scale
    radial = max(abs(v) for v in (limits[0],limits[1],limits[3],limits[4]))*scale
    return lateral <= group['meshWidth']*.5+.025 and radial <= group['radius']*1.075


def configure_stock_wheels(truck_data, a, mod, stock):
    # Per-slot wheel classes cannot take garage tyre sets.
    layout = a.get('wheelLayout')
    if layout == 'uniform':
        names = WHEEL_TYPES[a['scout']]
    elif layout == 'front-rear' and not a['scout']:
        names = (PAIRED_WHEELS,)
    else:
        return 0
    catalog, mesh_limits = stock
    front, *rear = a['wheelGroups']
    added = 0
    for name in names:
        if name not in catalog:
            continue
        root = deepcopy(catalog[name])
        scale = front['radius']/float(root.get('Radius'))
        if rear:
            rear_radius = float(root.get('RadiusRear',root.get('Radius')))*scale
            if abs(rear_radius-rear[0]['radius']) > rear[0]['radius']*.025:
                continue
            front_class = catalog.get('wheels_medium_double_front')
            if front_class is None:
                continue
            front_meshes = {(p.tag,p.get('Name')):mesh_limits.get(p.get('Mesh'))
                           for p in front_class.iter() if p.get('Mesh')}
        for tag in ('TruckTires','TruckRims'):
            parts = root.find(tag)
            for part in list(parts):
                mesh = part.get('Mesh','')
                limits = mesh_limits.get(mesh)
                dlc = 'dlc' in mesh.lower() or not part.get('Name','').lower().startswith(
                    ('rim','highway','allterrain','offroad','mudtires','chains'))
                if rear:
                    # The combined stock mesh bounds include the wider rear.
                    # Its matching front-only variant supplies the front limit.
                    fits = (wheel_mesh_fits(front_meshes.get((part.tag,part.get('Name'))),front,scale)
                            and wheel_mesh_fits(limits,rear[0],scale))
                else:
                    fits = wheel_mesh_fits(limits,front,scale)
                if dlc or not fits:
                    parts.remove(part)
                    continue
                part.set('Name',a['id']+'_sr_'+name+'_'+part.get('Name'))
        if not len(root.find('TruckTires')) or not len(root.find('TruckRims')):
            continue
        alias = a['id']+'_sr_'+name
        write(mod/'classes/wheels'/(alias+'.xml'),root)
        sub(truck_data,'CompatibleWheels',Type=alias,Scale=f'{scale:.8f}')
        added += 1
    return added
