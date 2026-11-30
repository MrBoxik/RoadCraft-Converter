"""Position SnowRunner garage and cockpit cameras from the converted rig."""
from itertools import product
from math import radians, tan

import numpy as np

from .configure_values import sub, vec

ADDON_CAMERAS = {'cargo': 'addon_1', 'dump': 'addon_1', 'crane': 'addon_2', 'pump': 'addon_2'}


def configure_garage(game, analysis, cockpit=None):
    low, high = np.asarray(analysis['bounds'], dtype=float)
    wheels = analysis['wheels']
    contacts = np.array([wheel['pos'] for wheel in wheels], dtype=float)
    radii = np.array([wheel['radius'] for wheel in wheels])
    low = np.minimum(low, (contacts - radii[:, None] * [1, 1, 0]).min(0))
    high = np.maximum(high, (contacts + radii[:, None] * [1, 1, 0]).max(0))
    center = (low + high) / 2
    length, height, width = high - low
    half = (high - low) / 2
    front_axle = max(wheels, key=lambda wheel: wheel['pos'][0])
    rear_axle = min(wheels, key=lambda wheel: wheel['pos'][0])
    cab_x, cab_y = np.clip(cockpit, low, high)[:2] if cockpit is not None else (
        front_axle['pos'][0], center[1])
    cameras = sub(game, 'CustomizationCameras')

    def add(name, target, size, direction):
        target = np.asarray(target, dtype=float)
        direction = np.asarray(direction, dtype=float)
        direction /= np.linalg.norm(direction)
        side = np.cross([0, 1, 0], direction)
        side /= np.linalg.norm(side)
        up = np.cross(direction, side)
        corners = np.array(list(product(*[(-extent, extent) for extent in size])))
        # Fit the requested region in both axes, allowing for garage panels.
        aperture = tan(radians(36 / 2))
        projected = np.maximum(abs(corners @ up), abs(corners @ side) / 1.15)
        distance = max(2, float((corners @ direction + projected / aperture).max()) * 1.18)
        sub(cameras, 'CameraPos', Name=name, FOV=36, InterestPosition=vec(target),
            Position=vec(target + direction * distance), MaxXRotation=360, MaxYRotation=360, MaxZoom=2)

    add('default', center, half, [1, .42, -1])
    add('side_l', center, half, [.2, .22, -1])
    add('side_r', center, half, [.2, .22, 1])
    wheel = front_axle['pos']
    add('wheels', [wheel[0], wheel[1], center[2]], [front_axle['radius'], front_axle['radius'], half[2]], [1, .2, -1])
    add('rear', [rear_axle['pos'][0], center[1], center[2]], [length*.20, half[1], half[2]], [-1, .3, -1])
    add('front', [front_axle['pos'][0], center[1], center[2]], [length*.20, half[1], half[2]], [1, .3, -1])
    add('roof', [cab_x, max(cab_y, low[1]+height*.60), center[2]], [length*.20, height*.28, half[2]], [.8, .75, -1])
    add('hoods', [max(cab_x, front_axle['pos'][0]), cab_y, center[2]], [length*.24, height*.33, half[2]], [1, .45, -1])

    focus = {'addon_1': [center[0]-length*.14, center[1], center[2]],
             'addon_2': [center[0]-length*.24, center[1], center[2]]}
    for kind, spec in analysis.get('attachments', {}).items():
        if kind not in ADDON_CAMERAS:
            continue
        x, y, z = spec['origin']
        if kind == 'cargo':
            x += spec['slotFirst'][0] + (spec['slotCount']-1)*spec['slotStep'][0]/2
        focus[ADDON_CAMERAS[kind]] = [x, min(high[1], max(y, center[1])), z]
    for name, target in focus.items():
        add(name, target, [length*.32, half[1], half[2]], [-.72, .48, -1])
    add('loglift_front', focus['addon_2'], [length*.32, half[1], half[2]], [1, .43, -1])


def configure_cockpit(camera, locator, position, settings):
    preset = settings.get('cockpitCameraPreset', {})
    eye = preset.get('eyeOffset', {})
    offset = np.array([eye.get(axis, 0) for axis in 'xyz'], dtype=float)
    if np.all(np.isfinite(offset)) and np.linalg.norm(offset) <= .4:
        position = position + (offset @ locator[:3, :3])[[2, 1, 0]]
    camera.set('ViewPos', vec(position))
    direction = locator[2, :3][[2, 1, 0]]
    if np.all(np.isfinite(direction)) and direction[0] > .5:
        camera.set('ViewDir', vec(direction / np.linalg.norm(direction)))
    for source, native in (('rotationLimitsX', 'LimitsVer'), ('rotationLimitsY', 'LimitsHor')):
        angles = preset.get(source)
        if not angles:
            continue
        lower, upper = angles.get('x', 0), angles.get('y', 0)
        if -200 <= lower <= 0 <= upper <= 200 and upper > lower:
            camera.set(native, vec([radians(max(-180, lower)), radians(min(180, upper))]))


def configure_windshield(camera, body_rows, maps, body_materials):
    # The source marks the interior windshield separately from the outer
    # glass, light lenses and instrument faces even when they share an atlas.
    candidates = {}
    for row in body_rows:
        material = row['material']
        stem = material.get('shadingMtl_Tex')
        if stem not in body_materials:
            continue
        if material.get('shadingMtl_Mtl') != 'inner' or 'glass' not in stem.lower():
            continue
        if 'cab' not in row['path'].lower() or 'gauge' in row['path'].lower():
            continue
        candidates[stem] = candidates.get(stem, 0) + 1
    if candidates:
        props = maps[max(candidates, key=candidates.get)]
        if props.get('AlbedoMap'):
            camera.set('WindshieldDiffuseTexture', props['AlbedoMap'])
        if props.get('ShadingMap'):
            camera.set('WindshieldShadingTexture', props['ShadingMap'])
