"""Classify layouts from source data, without confusing track rollers with road wheels."""


def road_slots(bro):
 pool=bro.get('wheelPool',{})
 return [slot for slot in bro.get('truckSettings',{}).get('wheelSlots',[])
         if not (slot.get('parentFrame') and
                 pool.get(slot.get('editableWheel'),{}).get('wheel',{}).get('__type')=='WheelFake')]


def wheel_layout(bro):
 settings=bro.get('truckSettings',{});slots=road_slots(bro);pool=bro.get('wheelPool',{})
 dual_drum=len(slots)==2 and all(
  pool.get(slot.get('editableWheel'),{}).get('wheel',{}).get('truckWheel',{}).get('width',0)>=1.5
  for slot in slots)
 roller=bro.get('asphaltRollerSettings',{}).get('isEnabled') or dual_drum
 track_names=any('roller' in w.get('geomName','').lower() or 'fakewheel' in w.get('geomName','').lower() for w in slots)
 if settings.get('tracks') or bro.get('towing',{}).get('isCaterpillars') or (track_names and not roller):
  return {'supported':False,'kind':'tracked','reason':'Tracked running gear has no native track adapter and is excluded from conversion.'}
 if roller:
  return {'supported':False,'kind':'roller','reason':'Drum running gear is excluded from conversion.'}
 if bro.get('craneSettings',{}).get('isTowerCrane') or (slots and all(
  pool.get(slot.get('editableWheel'),{}).get('wheel',{}).get('__type')=='WheelEmpty'
  for slot in slots)):
  return {'supported':True,'kind':'map-model','reason':'Exports the original machine as a static SnowRunner map model.'}
 if len(slots)<3:return {'supported':False,'kind':'no-chassis','reason':'Fewer than three source wheel contacts; no supported chassis layout.'}
 groups={}
 for i,slot in enumerate(slots):
  entry=pool.get(slot.get('editableWheel'),{})
  wheel=entry.get('wheel',{})
  physics=wheel.get('truckWheel',{})
  signature=(wheel.get('__type'),wheel.get('tpl'),float(entry.get('scale',1)),
             *(physics.get(k) for k in ('radius','width','mass','rimRadius','softForceScale','radiusOffset')))
  groups.setdefault(signature,[]).append(i)
 collection=settings.get('suspensionCollection',{})
 per_axle={}
 if settings.get('useSuspensionCollection'):
  for slot in slots:
   location=bool(slot.get('isRear',False))
   spec=collection.get(slot.get('suspensionCollectionItem'))
   if location in per_axle and per_axle[location]!=spec:
    return {'supported':True,'kind':'fixed','groups':list(groups.values()),'reason':''}
   per_axle[location]=spec
 if len(slots)==3:
  return {'supported':True,'kind':'fixed','groups':list(groups.values()),'reason':''}
 if len(groups)==1:return {'supported':True,'kind':'uniform','groups':list(groups.values()),'reason':''}
 if len(groups)==2:
  locations=[{bool(slots[i].get('isRear',False)) for i in ids} for ids in groups.values()]
  if all(len(v)==1 for v in locations) and locations[0]!=locations[1]:
   ordered=sorted(groups.values(),key=lambda ids:bool(slots[ids[0]].get('isRear',False)))
   return {'supported':True,'kind':'front-rear','groups':ordered,'reason':''}
 return {'supported':True,'kind':'fixed','groups':list(groups.values()),'reason':''}

def merged(base,override):
 result=dict(base)
 for k,v in override.items():
  if isinstance(v,dict) and isinstance(result.get(k),dict):result[k]=merged(result[k],v)
  else:result[k]=v
 return result
