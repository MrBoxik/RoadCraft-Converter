import numpy as np

def eligible(row,hidden):
 leaf=row['path'].rsplit('|',1)[-1]
 mirror_overlay='mirror' in leaf.lower() and any(t in leaf.lower() for t in ['decal','dacal'])
 return not (leaf.lower() in ('cam_cdt','camera_cdt') or leaf.startswith('_lp_') or 'raindrop' in leaf or leaf.endswith('_truck') or 'decal_logo' in leaf or mirror_overlay or any(n in row['path'].split('|') for n in hidden))

def face_families(row,data,attachments):
 key=row['key'];tri=data[key+'_faces'];ids=data.get(key+'_bones');weights=data.get(key+'_weights');remaining=np.ones(len(tri),dtype=bool);result={}
 for kind,spec in attachments.items():
  if row['node'] in spec.get('visualNodes',[]):belongs=np.ones(len(data[key+'_xyz']),dtype=bool)
  elif ids is None:belongs=np.full(len(data[key+'_xyz']),row['node'] in spec['sourceIndices'])
  else:belongs=np.where(np.isin(ids,spec['sourceIndices']),weights,0).sum(1)>=weights.sum(1)*.5
  chosen=(belongs[tri].sum(1)>=2)&remaining;result[kind]=tri[chosen];remaining&=~chosen
 result['body']=tri[remaining];return result
