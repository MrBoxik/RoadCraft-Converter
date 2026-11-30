import hashlib,io,re,struct
from pathlib import Path
import numpy as np
from PIL import Image
from .archive import safe_name

def texture_name(stem, postfix):
 # "__" is reserved as the native converter's postfix delimiter.
 clean=re.sub(r'_+', '_', safe_name(stem))
 if clean!=stem:
  clean=clean[:75].rstrip('_')+'_'+hashlib.sha256(stem.encode()).hexdigest()[:10]
 return f'auto/{clean}__{postfix}.tga'

def read_mip(archives, resource, descriptor=None):
 desc=descriptor if descriptor is not None else archives.read(resource).decode()
 w=int(re.search(r'\bsx:\s*(\d+)',desc)[1]);h=int(re.search(r'\bsy:\s*(\d+)',desc)[1])
 if not 0<w<=16384 or not 0<h<=16384:raise ValueError('Invalid texture dimensions')
 match=re.search(r'^-\s+(\S+\.pct_mip)',desc,re.M)
 if not match:raise ValueError('Unrecognized texture mip descriptor: '+resource)
 fmt=int(re.search(r'\bformat:\s*(\d+)',desc)[1])
 raw=archives.read('pct/'+match[1])
 if fmt==22:
  if len(raw)!=w*h*4:raise ValueError('Invalid uncompressed texture size: '+resource)
  return Image.frombytes('RGBA',(w,h),raw)
 dxgi={36:83,51:98,52:99}.get(fmt)
 if dxgi is None:raise ValueError(f'Unsupported RoadCraft texture format {fmt}: {resource}')
 if len(raw)!=((w+3)//4)*((h+3)//4)*16:raise ValueError('Invalid block-compressed texture size: '+resource)
 header=[124,0x81007,h,w,len(raw),0,1]+[0]*11+[32,4,struct.unpack('<I',b'DX10')[0],0,0,0,0,0]+[0x1000,0,0,0,0]
 image=Image.open(io.BytesIO(b'DDS '+struct.pack('<31I',*header)+struct.pack('<5I',dxgi,3,0,1,0)+raw))
 image.load()
 return image.convert('RGBA')

def source_paint_mask(archives,stem,atlas_size=None,vehicle=None):
 def read_mask(path):
  descriptor=archives.read(path).decode()
  return read_mip(archives,path,descriptor)
 exact=f'pct/{stem}_cc.pct.resource'
 if exact.lower() in archives.entries:return read_mask(exact).getchannel('R')
 # Livery atlases are authored for the base surface. Their names omit
 # the albedo's numeric revision and sometimes the cosmetic state.
 base=re.sub(r'_\d{2}(?=_(?:old|new|res)$|$)','',stem)
 surface=re.sub(r'_(?:old|new|res)$','',base)
 names=[base,surface,re.sub(r'_(?:cab|cabin|cabine)$','',surface)]
 if vehicle:
  vehicle_base=re.sub(r'_(?:old|new|res)$','',vehicle)
  model_parts=vehicle_base.split('_')
  surface_parts=surface.split('_')
  common=0
  for model_part,surface_part in zip(model_parts,surface_parts):
   if model_part!=surface_part:break
   common+=1
  # Shared cab and equipment atlases can have liveries named after the
  # complete vehicle variant. Only expand names from the same model family.
  if 2<=common<len(model_parts) and common<len(surface_parts):
   tail=surface_parts[common:]
   alias=vehicle_base if model_parts[-len(tail):]==tail else '_'.join([vehicle_base,*tail])
   revision=base[len(surface):]
   names[2:2]=[alias+revision,alias]
 for candidate in dict.fromkeys(names):
  layers=[f'pct/{candidate}_livery_{i:02}_cc.pct.resource' for i in range(1,5)]
  layers=[p for p in layers if p in archives.entries]
  if not layers:continue
  masks=[read_mask(p).convert('RGB') for p in layers]
  size=masks[0].size
  if any(abs(m.width/m.height-size[0]/size[1])>.01 for m in masks):continue
  if atlas_size and abs(size[0]/size[1]-atlas_size[0]/atlas_size[1])>.01:continue
  combined=np.maximum.reduce([np.asarray(m.resize(size)).max(2) for m in masks])
  return Image.fromarray(combined)
 if not stem.endswith('_old'):return None
 restored=stem[:-4]+'_res'
 names=[f'pct/{s}.pct.resource' for s in (stem+'_nm',restored+'_nm',restored+'_cc')]
 if not all(n.lower() in archives.entries for n in names):return None
 first,second=(read_mip(archives,n) for n in names[:2])
 if first.size!=second.size:return None
 a,b=(np.asarray(im.resize((256,256)),dtype=float)[:,:,:2] for im in (first,second))
 # Only borrow a restored sibling's mask when the normal atlases align.
 if np.abs(a-b).mean()>2 or (np.abs(a-b).max(2)>12).mean()>.04:return None
 return read_mask(names[2]).getchannel('R')

def albedo_alpha(stem, image, materials):
 name=stem.lower()
 alpha=image.getchannel('A')
 lo,hi=alpha.getextrema()
 if 'glass' in name:
  # RoadCraft glass is denser than the SnowRunner material. Keep the
  # variation across the atlas while matching the baseline cab opacity.
  image.putalpha(55 if hi-lo<8 else alpha.point(lambda value: round(value*.34)))
  return 'd_a',{'Blending':'alpha','SnowUpIntensity':'0','ReflectivityMultiplier':'.5'}
 if lo>=245 or hi-lo<32:
  return 'd',{}
 if any(token in name for token in ('grill','grille','mesh','screen','perforated')) and lo<64 and hi>192:
  return 'd_a',{'AlphaKill':'true'}
 if any(token in name for token in ('decal','sticker','label','livery')) or any(
   material.get('extraParams',{}).get('transparency',{}).get('enabled') for material in materials):
  return 'd_a',{'Blending':'alpha','SnowUpIntensity':'0'}
 return 'd',{}


def prepare(archives,analysis,job,log,cancel,max_size=2048):
 job=Path(job);mod=job/'mod';source=job/'source';stems={}
 templates=[g['template'] for g in analysis.get('wheelGroups',[{'template':analysis['wheel']}]) if g['template']]
 for track in analysis.get('tracks',[]):
  templates.extend([track['template'],*(roller['template'] for roller in track['rollers'])])
 for name in dict.fromkeys([analysis['body'],*templates]):
  import json
  for row in json.loads((source/(name+'.json')).read_text())['rows']:
   stem=row['material'].get('shadingMtl_Tex')
   if stem:stems.setdefault(stem,[]).append(row['material'])
 maps={};out=mod/'textures/auto';out.mkdir(parents=True,exist_ok=True)
 for stem in sorted(stems):
  cancel();values={};atlas_size=None
  for suffix,tag,postfix in [('', 'AlbedoMap','d'),('_nm','NormalMap','n_d'),('_spec','ShadingMap','sh_d'),('_em','EmissiveMap','em_d')]:
   resource=f'pct/{stem}{suffix}.pct.resource'
   if resource.lower() not in archives.entries:
    if not suffix:raise ValueError('Missing required source albedo: '+resource)
    continue
   descriptor=archives.read(resource).decode()
   try:im=read_mip(archives,resource,descriptor)
   except ValueError as exc:
    if not suffix:raise
    log(str(exc));analysis['warnings'].append(str(exc));continue
   if suffix=='_nm':
    arr=np.array(im);xy=arr[:,:,:2].astype(float)/127.5-1;arr[:,:,2]=(np.sqrt(np.maximum(0,1-(xy*xy).sum(2)))*127.5+127.5).astype('uint8');im=Image.fromarray(arr)
   if not suffix:
    atlas_size=im.size
    postfix,params=albedo_alpha(stem,im,stems[stem]);values.update(params)
   if max(im.size)>max_size:im.thumbnail((max_size,max_size),Image.Resampling.LANCZOS)
   rel=texture_name(stem,postfix)
   if analysis.get('wheelLayout')=='map-model':rel='models/'+analysis['id']+'/'+Path(rel).name
   (mod/'textures'/rel).parent.mkdir(parents=True,exist_ok=True)
   im.save(mod/'textures'/rel);values[tag]=rel
  try:mask=None if 'Blending' in values or 'AlphaKill' in values else source_paint_mask(archives,stem,atlas_size,analysis.get('sourceId'))
  except ValueError as exc:
   log(str(exc));analysis['warnings'].append(str(exc));mask=None
  if mask is not None:
   mask.thumbnail((max_size,max_size),Image.Resampling.LANCZOS)
   mask_dir=source/'paint_masks';mask_dir.mkdir(exist_ok=True)
   path=mask_dir/(safe_name(stem)+'.png');mask.save(path);values['SourcePaintMask']=str(path)
  maps[stem]=values;log('Textures: '+stem)
 return maps
