"""Fit a limited set of stock add-ons to a recovered chassis."""
import re
import struct
import zipfile
import xml.etree.ElementTree as ET

import numpy as np

from .configure_values import sub, vec
from .runtime import snowrunner_layout
from .stock_upgrades import mesh_bounds, read_stock_upgrades


def stock_addons(snowrunner):
    if not snowrunner:
        return {}
    try:
        _, paks = snowrunner_layout(snowrunner)
    except ValueError:
        return {}
    if not (paks/'shared.pak').is_file():
        return {}
    result = {}
    with zipfile.ZipFile(paks/'initial.pak') as classes, zipfile.ZipFile(paks/'shared.pak') as meshes:
        result['upgrades'] = read_stock_upgrades(classes, meshes)
        for name in ('frame_addon_flatbed_2', 'frame_addon_sideboard_2', 'saddle_low', 'saddle_high',
                     'frame_addon_tank', 'frame_addon_kung', 'frame_addon_maintainer', 'frame_addon_maintainer_big'):
            path = f'[media]/classes/trucks/addons/{name}.xml'
            try:
                xml = re.sub(r'<!--.*?-->', '', classes.read(path).decode('utf-8-sig'), flags=re.S)
                root = ET.fromstring('<Root>'+xml+'</Root>').find('TruckAddon')
                mesh = root.find('PhysicsModel').get('Mesh')
                bounds = mesh_bounds(meshes, mesh)
            except (KeyError, ValueError, ET.ParseError, struct.error):
                continue
            socket = root.find('GameData/InstallSocket')
            offset = np.fromstring(socket.get('Offset', '(0;0;0)').strip('()'), sep=';')
            limits = np.asarray(bounds).reshape(2, 3)+offset
            if (limits[1] <= limits[0]).any():
                continue
            result[name] = (socket.get('Type'), limits)
        trailer_root = '[media]/classes/trucks/trailers/'
        for path in classes.namelist():
            if not path.startswith(trailer_root) or not path.endswith('.xml'):
                continue
            raw = classes.read(path)
            for socket in re.findall(rb'<InstallSocket\s+[^>]*?\bType="(Trailer|ScautTrailer)"', raw):
                result.setdefault('trailers', set()).add(socket.decode())
    return result


def configure_stock_addons(game, a, report, data, stock):
    if not stock or a.get('articulation') or a.get('linkedRear'):
        return
    cargo = a['attachments'].get('cargo')
    boxes = []
    for row in report['rows']:
        if row['material'].get('shadingMtl_Tex') or not row['path'].rsplit('|',1)[-1].lower().startswith('cdt_'):
            continue
        if cargo and row['node'] in cargo['sourceIndices']:
            continue
        transform = data['matrices'][row['node']]
        points = (data[row['key']+'_xyz']@transform[:3,:3]+transform[3,:3])[:, [2,1,0]]
        boxes.append(np.array([points.min(0), points.max(0)]))
    rails = [b for b in boxes if b[0,2]<-.19 and b[1,2]>.19 and
             (b[1]-b[0])[0]>2.5 and (b[1]-b[0])[1]<.65 and (b[1]-b[0])[2]<1.65]
    if not rails:
        return
    rail = max(rails,key=lambda b:b[1,0]-b[0,0])
    x0, y0 = rail[0,:2]
    _, deck = rail[1,:2]
    attachments = set(a['attachments'])-{'cargo'}
    wheel_positions = [w['pos'][0] for w in a['wheels']]
    rear = min(wheel_positions)
    stock_names = []

    def clear(limits):
        return all(not np.all(np.minimum(box[1],limits[1])-np.maximum(box[0],limits[0])>.07)
                   for box in boxes)

    def mount(group, names, offset, **attributes):
        socket = sub(group,'Socket',Names=names,Offset=vec(offset),ParentFrame='RC_ROOT_cdt',**attributes)
        # Stock beds and saddles have two explicit mounting bodies.
        for side in (-.04,.04):
            sub(socket,'ExtraParent',Frame='RC_ROOT_cdt',Offset=vec([0,0,side]))

    group = None
    if cargo:
        group = next((g for g in game.findall('AddonSockets') if g.get('DefaultAddon')==a['id']+'_cargo'),None)
    if not attachments and not a['scout']:
        flatbed = stock.get('frame_addon_flatbed_2')
        sideboard = stock.get('frame_addon_sideboard_2')
        if flatbed and sideboard and flatbed[0]==sideboard[0]:
            limits = np.stack([np.minimum(flatbed[1][0],sideboard[1][0]),
                               np.maximum(flatbed[1][1],sideboard[1][1])])
            offset = np.array([0.,deck-limits[0,1],0.])
            if cargo and cargo['slotCount']>=2:
                offset[0] = cargo['origin'][0]+cargo['slotFirst'][0]+.5*(cargo['slotCount']-1)*cargo['slotStep'][0]
                offset[1] = max(offset[1],cargo['origin'][1]-limits[0,1])
            else:
                offset[0] = x0-limits[0,0]
            back_limit = a['bounds'][0][0]-.10 if cargo else x0-.40
            if (not cargo or group is not None) and offset[0]+limits[0,0]>=back_limit and clear(limits+offset):
                if group is None:group=sub(game,'AddonSockets')
                mount(group,flatbed[0],offset)
                stock_names.append('stock flatbed and sideboard')
        if not cargo or group is not None:
            for name, label in (('frame_addon_tank','fuel tank'), ('frame_addon_kung','van body'),
                                ('frame_addon_maintainer','maintenance body'),
                                ('frame_addon_maintainer_big','large maintenance body')):
                addon = stock.get(name)
                if not addon:
                    continue
                socket, limits = addon
                support = max(deck,cargo['origin'][1]) if cargo else deck
                rear_edge = max(x0-.2,a['bounds'][0][0])
                for rear_edge_candidate in np.linspace(rear_edge,x0+.6,9):
                    offset = np.array([rear_edge_candidate-limits[0,0],support-limits[0,1],0.])
                    if clear(limits+offset):
                        break
                else:
                    continue
                if group is None:
                    group = sub(game,'AddonSockets')
                mount(group,socket,offset)
                stock_names.append(label)
        if not cargo:
            rear_axles = sorted({round(x,2) for x in wheel_positions if x < rear+2.6})
            center = float(np.mean(rear_axles))
            for name in ('saddle_low', 'saddle_high'):
                saddle = stock.get(name)
                if not saddle:
                    continue
                socket, limits = saddle
                offset = np.array([center,deck-limits[0,1],0.])
                approach = np.array([limits[0]+offset,limits[1]+offset])
                approach[1,0] += 1.0
                if clear(approach):
                    if group is None:group=sub(game,'AddonSockets')
                    mount(group,socket,offset,NamesBlock='Trailer, LogTrailer')
                    stock_names.append(name.replace('_',' '))
    trailer = 'ScautTrailer' if a['scout'] else 'Trailer'
    if trailer in stock.get('trailers',()) and x0 < rear-.2:
        hitch = np.array([min(x0,a['bounds'][0][0]+.25)-.12,(y0+deck)/2,0.])
        if clear(hitch+np.array([[-.16,-.12,-.18],[.04,.12,.18]])):
            sub(sub(game,'AddonSockets'),'Socket',Names=trailer,Offset=vec(hitch),ParentFrame='RC_ROOT_cdt')
            stock_names.append('drawbar trailers')
    if stock_names:
        a['warnings'].append('Stock mounts fitted from frame clearance: '+', '.join(stock_names)+'. Coupled clearances require a driving check.')
