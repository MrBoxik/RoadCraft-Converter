"""Recover paint masks for SnowRunner customization presets."""
import hashlib
import re

import numpy as np
from PIL import Image

from .configure_values import sub, write
from .textures import texture_name
import xml.etree.ElementTree as ET


def prepare_paint(mod, maps, meshes, mod_id):
    painted = {}
    used = {stem for materials in meshes.values() for stem in materials}
    for stem, props in maps.items():
        if stem not in used or props.get('Blending')=='alpha' or props.get('AlphaKill')=='true':
            continue
        source_mask = props.get('SourcePaintMask')
        # Infer color only on structural atlases. Existing source masks remain
        # authoritative for trim, interior, wheels and mixed-material panels.
        tokens = set(re.split(r'[^a-z0-9]+', stem.lower()))
        exterior = bool(tokens & {'cab', 'cabin', 'cabine', 'body', 'base', 'mixer', 'sideboard', 'kung',
                                  'chassis', 'crane', 'tipper', 'bucket', 'bumper', 'fender', 'arrow'})
        exterior &= not bool(tokens & {'hd', 'glass', 'gauge', 'gauges', 'rim', 'tire', 'pipe', 'grille'})
        if not (source_mask or exterior):
            continue
        original = props['AlbedoMap']
        rgba = np.array(Image.open(mod/'textures'/original).convert('RGBA'))
        rgb = rgba[:, :, :3].astype(float)
        if source_mask:
            with Image.open(source_mask) as source:
                factory = source.getchannel('R') if 'R' in source.getbands() else source.convert('L')
                weight = np.asarray(factory.resize((rgba.shape[1], rgba.shape[0]), Image.Resampling.LANCZOS), dtype=float)/255
        else:
            # Select the dominant enamel hue and leave neutral trim, decals,
            # deep shadows and unrelated saturated colors out of the mask.
            hsv = np.asarray(Image.fromarray(rgba[:, :, :3]).convert('HSV'), dtype=float)
            hue, saturation, value = hsv.transpose(2, 0, 1)
            candidates = (saturation > 48) & (value > 58) & (rgba[:, :, 3] > 128)
            weight = np.zeros(hue.shape)
            if candidates.sum() >= max(100, .015*hue.size):
                histogram = np.bincount(hue[candidates].astype(int)//8, minlength=32)
                smooth = histogram + np.roll(histogram, 1) + np.roll(histogram, -1)
                dominant = int(smooth.argmax())
                if smooth[dominant] >= max(.03*hue.size, .5*candidates.sum()):
                    distance = np.abs((hue-(dominant*8+4)+128)%256-128)
                    weight = np.clip((21-distance)/10, 0, 1)*np.clip((saturation-35)/28, 0, 1)
                    weight *= np.clip((value-35)/35, 0, 1)*(rgba[:, :, 3] > 128)
            # Gray enamel cannot be separated from trim by hue. On panels
            # whose dominant finish is neutral, use the PBR atlas to reject
            # bare metal, rough rubber and dark cavities.
            shading = props.get('ShadingMap')
            panel = bool(tokens & {'cab','cabin','cabine','body','base','mixer','sideboard','kung','crane','tipper','bucket','fender','arrow'})
            if shading and panel and (saturation<42).mean()>.55 and np.count_nonzero(weight>.35)<.25*hue.size:
                with Image.open(mod/'textures'/shading) as source_shading:
                    pbr = np.asarray(source_shading.convert('RGB').resize((rgba.shape[1],rgba.shape[0])),dtype=float)
                metal,roughness,occlusion = pbr.transpose(2,0,1)
                neutral = (1-np.clip((saturation-24)/25,0,1))*np.clip((value-35)/22,0,1)
                neutral *= np.clip((52-metal)/42,0,1)*np.clip((208-roughness)/45,0,1)
                neutral *= np.clip((occlusion-115)/62,0,1)*(rgba[:,:,3]>128)
                if np.count_nonzero(neutral>.35) >= .12*hue.size:
                    weight = np.maximum(weight,neutral)
        if np.count_nonzero(weight>.35)<100:
            continue
        luminance=rgb.mean(2)
        reference=np.median(luminance[weight>.35])
        light = np.clip(220+(luminance-reference)*1.15, 0, 255)
        rgba[:, :, :3] = (rgb*(1-weight[:, :, None])+light[:, :, None]*weight[:, :, None]).astype('uint8')
        tint = np.zeros_like(rgba[:, :, :3])
        tint[:, :, 0] = (weight*255).astype('uint8')
        mask_id = hashlib.sha256(tint.tobytes()).hexdigest()[:12]
        albedo = texture_name(f'{stem}_wt_{mask_id}', 'd')
        mask = texture_name(f'{stem}_cc_{mask_id}', 'd')
        Image.fromarray(rgba).save(mod/'textures'/albedo)
        Image.fromarray(tint).save(mod/'textures'/mask)
        painted[stem] = (original, albedo, mask)
    if painted:
        presets = ET.Element('TruckSet')
        truck = sub(presets, 'Truck', Name=mod_id)
        for index, (name, color) in enumerate([
            ('Original', '255;255;255'), ('Forest green', '65;98;63'),
            ('Industrial orange', '225;117;39'), ('Slate blue', '62;99;148'),
        ]):
            tint = 'g('+color+')'
            preset = sub(truck, 'CustomizationPreset', Id=index, MaterialOverrideName='rc_paint' if index else 'rc_original',
                         TintColor1=tint, TintColor2=tint, TintColor3=tint)
            sub(sub(preset,'GameData',Price=500 if index else 0), 'UiDesc', UiName=name, UiDesc=name+' finish')
        write(mod/'classes/customization_presets/customization_preset.xml',presets)
    return painted
