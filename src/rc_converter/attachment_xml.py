"""Write native attachment controls for recognized source-driven adapters."""
import xml.etree.ElementTree as E
from .configure_values import vec,sub,write
from .dump_bed import configure_dump_bed
from .cameras import ADDON_CAMERAS

def configure_attachments(a,truck,mod):
 gd=truck.find('GameData');prefix=a['id']
 for kind,spec in a.get('attachments',{}).items():
  name=prefix+'_'+kind;socket_type=name+'_socket';root_frame=spec['root'];out=E.Element('TruckAddon');physics=sub(out,'PhysicsModel',Mesh=name);sub(physics,'NetSync',Legacy='false');base=sub(physics,'Body',ModelFrame=root_frame,Mass='500' if kind=='crane' else '350',ImpactType='Truck',Collisions='Default');sub(base,'Constraint',Type='Rigid' if kind=='cargo' else 'Fixed')
  socket=sub(gd,'AddonSockets',DefaultAddon=name);sub(socket,'Socket',Names=socket_type,Offset=vec(spec['origin']),ParentFrame=spec.get('parentFrame','RC_ROOT_cdt'))
  game=sub(out,'GameData',Category='frame_addons',Price='0',UnlockByExploration='false',UnlockByRank='1',IsCustomizable='true');sub(game,'UiDesc',UiName={'cargo':'Built-in cargo bed','crane':'Automatic crane','dump':'Dump bed','pump':'Concrete pump boom'}[kind],UiDesc='Converted from source frames; see the build report.');sub(game,'InstallSocket',Type=socket_type)
  game.set('CameraPreset',ADDON_CAMERAS[kind])
  for frame,point in a.get('movingWinchSockets',{}).get(kind,[]):sub(game,'WinchSocket',Pos=vec(point),ParentFrame=frame)
  if kind=='cargo':
   # A rigid add-on is merged into its truck body. Explicitly attaching cargo
   # slots to its discarded physical frame fails in the live loader.
   sub(game,'AddonSlots',InitialOffset=vec(spec['slotFirst']),OffsetStep=vec(spec['slotStep']),Quantity=str(spec['slotCount']))
  elif kind=='dump':
   configure_dump_bed(out,base,spec,a['mass'])
  elif kind=='pump':
   configure_pump(out,base,spec,a['mass'])

  else:
   bodies={root_frame:base};total=a['mass']
   for d in spec['definitions']:
    if not d.get('physical'):continue
    role=d['role'];mass={'tower':total*.35,'boom':total*.14,'knuckle':total*.09,'extension':total*.07,'anchor_a':180,'anchor_b':120,'pad':60,'grapple_mount':40,'grapple_wrist':40,'grapple_slew':40,'grapple_jaw':100}[role]
    if spec.get('grapple') and role in ('tower','boom','knuckle','extension'):
     mass=min(mass,{'tower':900,'boom':750,'knuckle':450,'extension':300}[role])
    body=sub(bodies[d['parent']],'Body',ModelFrame=d['name'],Mass=str(int(mass)),ImpactType='Truck',Collisions='Default',AngularDamping='.4',LinearDamping='.3');bodies[d['name']]=body
    if role=='grapple_mount':sub(body,'Constraint',Type='Fixed');continue
    if role=='grapple_wrist':
     body.set('Collisions','None')
     joint=sub(body,'Constraint',Type='Hinge',AxisLocal=vec(d['axis']),MinLimit=d['limits'][0],MaxLimit=d['limits'][1])
     sub(joint,'Motor',Type='Spring',Spring='0',Damping='200')
     continue
    if role=='grapple_slew':
     body.set('ForceBodyParams','true')
     joint=sub(body,'Constraint',Name=d['name'],Type='Hinge',AxisLocal=vec(spec['grapple']['slewAxis']),MinLimit='-180',MaxLimit='180')
     sub(joint,'Motor',Type='Position',Force='120000',Tau='.4')
     continue
    if role=='grapple_jaw':
     body.attrib.update(ForceBodyParams='true',Friction='2',NoClientCollisions='true',Collisions='All')
     jaw=next(j for j in spec['grapple']['jaws'] if j['frame']==d['name'])
     angle=jaw['angle'];joint=sub(body,'Constraint',Name=d['name'],Type='Hinge',AxisLocal=vec(jaw['axis']),MinLimit=min(0,angle),MaxLimit=max(0,angle))
     sub(joint,'Motor',Type='Position',Force='50000',Tau='.04',Damping='1')
     continue
    if role=='pad':sub(body,'Constraint',Type='Fixed');continue
    if role.startswith('anchor'):
     configure_anchor_joint(body,d,spec)
     continue
    axis,lo,hi={'tower':([0,1,0],-355,355),'boom':(spec['boomAxis'],0,80),'knuckle':(spec['boomAxis'],-95,70),
                'extension':(spec['extensionAxis'],0,spec['travel'])}[role]
    lo,hi=d.get('limits',[lo,hi])
    c=sub(body,'Constraint',Name=d['name'],Type='Prismatic' if role=='extension' else 'Hinge',AxisLocal=vec(axis),MinLimit=str(lo),MaxLimit=str(hi));sub(c,'Motor',Type='Position',Force=str(int(total*300)),Tau='.2')
   sub(game,'AddonType',Name='LogCrane' if spec.get('grapple') else 'Crane')
   if not spec.get('grapple'):sub(game,'CraneSourceSocket',Pos=vec(spec['hook']),ParentFrame=spec['hookFrame'])
   if spec.get('camera'):sub(out,'AddonCamera',FirstPersonPos=vec(spec['camera']['pos']),FirstPersonDir=vec(spec['camera']['direction']),ParentFrame='RC_CRANE_0')
   for tag,sound in [('SoundIKStart','addons/bigcrane_ru/bigcrane_ru_turn_start'),('SoundIKLoop','addons/bigcrane_ru/bigcrane_ru_turn_loop'),('SoundIKStop','addons/bigcrane_ru/bigcrane_ru_turn_stop'),('SoundPoweredGroupLoop','addons/common/crane_powergroups_loop')]:sub(game,tag,Name=sound,Range='30',Volume='1')
   joints=[d['name'] for d in spec['definitions'] if d.get('role') in ('tower','boom','knuckle','extension')]
   ik=sub(out,'ControlledIK',CoeffEndMovementSpeedOY='1.0',CoeffEndMovementSpeedOYWithLoad='.5',CoeffEndMovementSpeedXZ='1.0',CoeffEndMovementSpeedXZWithLoad='.5');sub(ik,'Chain',EndOffset=vec(spec.get('endOffset',[0,0,0])),ModelFrames=','.join([root_frame,*joints]))
   configure_hydraulics(out,spec['ik'])
   if spec['anchors']:configure_anchor_controls(sub(out,'PoweredConstraints'),spec)
   if spec.get('grapple'):
    powered=out.find('PoweredConstraints')
    if powered is None:powered=sub(out,'PoweredConstraints')
    group=sub(powered,'Group',Id='crane_grab',Action='2',LocaleUid='UI_CRANE_GRAB')
    for jaw in spec['grapple']['jaws']:sub(group,'Constraint',Name=jaw['frame'],Position=jaw['angle'],SpeedMult=jaw['speed'])
    sub(sub(out,'ControlledConstraints'),'Constraint',Name=spec['grapple']['slew'],Id='fork_crane',ActionId='fork_crane',Action='9',LocaleUid='UI_FORK_CRANE',SpeedMult='.03')
  write(mod/'classes/trucks'/(name+'.xml'),out)


def configure_hydraulics(addon,links):
 if not links:return
 automatic=addon.find('AutomaticIK')
 if automatic is None:automatic=sub(addon,'AutomaticIK')
 for link in links:
  if link.get('bones'):
   parent=automatic
   for i,definition in enumerate(link['bones']):
    attrs={'ParentFrame':link['parent']} if i==0 else {}
    if i==len(link['bones'])-1:
     attrs.update(AttachToFrame=link['target'],AttachOffset=vec(link['offset']))
    parent=sub(parent,'IKBone',ModelFrame=definition['frame'],**attrs)
    sub(parent,'IKJoint',Type=definition['type'],AxisLocal=vec(definition['axis']))
   continue
  base=sub(automatic,'IKBone',ModelFrame=link['base'],ParentFrame=link['parent'])
  sub(base,'IKJoint',Type='Hinge2',AxisLocal='(0;1;0)')
  rod=sub(base,'IKBone',ModelFrame=link['rod'],AttachToFrame=link['target'],AttachOffset=vec(link['offset']))
  sub(rod,'IKJoint',Type='Slider',AxisLocal='(0;1;0)')


def configure_anchor_joint(body, definition, spec):
 frame=definition['name'];role=definition['role']
 anchor=next(v for v in spec['anchors'] if frame in (v['a'],v['b']))
 if role=='anchor_a':
  deploy=anchor['deploy']
  kind,axis,target=deploy['type'],deploy['axis'],deploy['target']
 else:
  kind,axis,target='Prismatic',anchor['axis'],anchor['maxDrop']
 joint=sub(body,'Constraint',Name=frame,Type=kind,AxisLocal=vec(axis),MinLimit=min(0,target),MaxLimit=max(0,target))
 sub(joint,'Motor',Type='Position',Force='150000',Tau='.1',Damping='1')


def configure_anchor_controls(powered,spec):
 anchors=spec['anchors']
 attrs={'Action':'1','LocaleUid':'Deploy or retract stabilizers'}
 chain=sub(powered,'Chain',Name='Anchors',ParentBodies=','.join(v['a'] for v in anchors),**attrs)
 beams=[v['deploy'] for v in anchors if v['deploy']]
 if beams:
  extend=sub(chain,'Group',Id='anchors_extend',FoldingDelay='.4')
  for beam in beams:
   sub(extend,'Constraint',Name=beam['frame'],Position=beam['target'],InitialFix='true',TerminalFix='true')
 push=sub(chain,'Group',Id='anchors_push',UnfoldingDelay='.6' if beams else '0',FoldingDelay='.3')
 for anchor in anchors:
  sub(push,'Constraint',Name=anchor['b'],Position=anchor['drop'],InitialFix='true',TerminalFix='true')


def configure_pump(addon,base,spec,mass):
 bodies={spec['root']:base}
 for definition in spec['definitions']:
  if not definition.get('physical'):continue
  frame=definition['name'];role=definition['role']
  body=sub(bodies[definition['parent']],'Body',ModelFrame=frame,Mass=max(100,round(mass*(.10 if role=='slew' else .035))),ImpactType='Truck',AngularDamping='.5')
  bodies[frame]=body
  if role.startswith('anchor'):
   configure_anchor_joint(body,definition,spec)
  elif role=='pad':
   sub(body,'Constraint',Type='Fixed')
  else:
   low,high=definition.get('limits',[-355,355])
   joint=sub(body,'Constraint',Name=frame,Type='Hinge',AxisLocal=vec(definition['axis']),MinLimit=low,MaxLimit=high)
   sub(joint,'Motor',Type='Position',Force=round(mass*140),Tau='.12',Damping='1')
 powered=sub(addon,'PoweredConstraints')
 if spec['anchors']:configure_anchor_controls(powered,spec)
 stages=spec['stages']
 targets={}
 # A joint may have different intermediate targets in the source. The
 # powered chain emits one target per joint to keep folding reversible.
 for stage in stages:targets.update(stage)
 targets[spec['lift']]=next(stage[spec['lift']] for stage in stages if spec['lift'] in stage)
 chain=sub(powered,'Chain',Name='PumpArm',Action='2',LocaleUid='Deploy or fold concrete pump boom',ParentBodies=','.join(targets))
 for i,stage in enumerate(stages):
  moves={frame:targets.pop(frame) for frame in stage if frame in targets}
  if not moves:continue
  group=sub(chain,'Group',Id=f'pump_stage_{i}',UnfoldingDelay='.5',FoldingDelay='.5')
  for frame,angle in moves.items():
   speed=min(.8,max(.15,spec['speeds'].get(frame,15)/50))
   sub(group,'Constraint',Name=frame,Position=angle,InitialFix='true',TerminalFix='true',SpeedMult=speed)
 configure_hydraulics(addon,spec['ik'])
 category=sub(sub(addon,'ActionCategories'),'ActionCategory',Action='3',Id='pump_control',LocaleUid='Concrete pump controls',AvailableForFastMode='true',RemoveChildActionsFromCustomPanelShowCounter='true')
 sub(sub(addon,'ControlledConstraints'),'Constraint',Name=spec['slew'],Id='pump_slew',Action='9',LocaleUid='Slew boom',BelongToCategorie=category.get('Id'),SpeedMult='.35')
