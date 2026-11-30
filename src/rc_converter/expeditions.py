"""Import the shared vehicle format from an installed copy of Expeditions."""
from collections import defaultdict
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET
import zipfile

from .archive import safe_name, safe_relative
from .configure_values import write
from .native_classes import document, resolve_class
from .package import has_native_frame
from .pct_stream import boundaries
from .runtime import snowrunner_layout


class Expeditions:
    source_game = 'Expeditions'

    def __init__(self, root, log=lambda s:None, cancel=lambda:None):
        self.root = Path(root).resolve()
        self.paks = self.root/'preload/paks/client'
        self.initial = self.paks/'initial.pak'
        self.log = log
        if not self.initial.is_file() or not (self.paks/'shared.pak').is_file():
            raise ValueError('Select the Expeditions installation folder containing preload/paks/client.')
        self.classes = {}
        self.tuning = defaultdict(list)
        self.meshes = {}
        self.textures = {}
        with zipfile.ZipFile(self.initial) as archive:
            self.names = {n.lower():n for n in archive.namelist()}
            for name in self.names:
                if '/classes/' in name and name.endswith('.xml'):
                    key = name.split('/classes/',1)[1]
                    self.classes.setdefault(key,[]).append(name)
                    if re.fullmatch(r'trucks/[^/]+_tuning/[^/]+\.xml',key):
                        self.tuning[Path(name).stem].append(name)
        for path in sorted(self.paks.glob('*.pak')):
            cancel()
            if path.name in ('editor.pak','mod.pak'):
                continue
            with zipfile.ZipFile(path) as archive:
                for info in archive.infolist():
                    name = info.filename.lower()
                    if name.startswith('[meshes]/') and '/' not in name[9:] and not info.is_dir():
                        if name not in self.meshes or path.name=='shared.pak':
                            self.meshes[name] = (path,info.filename)
                    if name.startswith('[textures]/pct/') and name.endswith(('.pct','.pct_base')):
                        key = name.removesuffix('_base')
                        priority = (name.endswith('.pct'),info.file_size)
                        if key not in self.textures or priority>self.textures[key][0]:
                            self.textures[key] = (priority,path,info.filename)

    def class_name(self, key, context=''):
        paths = self.classes.get(key.lower(),[])
        if len(paths)==1:
            return paths[0]
        root = context.split('/classes/',1)[0]
        local = [p for p in paths if p.split('/classes/',1)[0]==root]
        if len(local)==1:
            return local[0]
        base = [p for p in paths if p.startswith('[media]/classes/')]
        if len(base)==1:
            return base[0]
        raise ValueError('Missing or ambiguous Expeditions class '+key)

    def tuning_path(self, name, context):
        candidates = self.tuning.get(name.lower(), ())
        local = [p for p in candidates if p.split('/classes/',1)[0] == context.split('/classes/',1)[0]]
        if len(local) == 1:
            return local[0]
        if len(candidates) == 1:
            return candidates[0]
        return None

    def resolve(self, archive, path):
        return resolve_class(archive,self.names,self.class_name,path)

    def catalog(self, cancel=lambda:None):
        rows = []
        with zipfile.ZipFile(self.initial) as archive:
            for key in sorted(self.classes):
                if not re.fullmatch(r'trucks/[^/]+\.xml',key):
                    continue
                cancel()
                path = self.class_name(key)
                try:
                    root = document(archive.read(self.names[path])).find('Truck')
                    if root is None:
                        continue
                    td = root.find('TruckData')
                    wheels = td.findall('Wheels/Wheel') if td is not None else []
                    if len(wheels)<3:
                        continue
                    physics = root.find('PhysicsModel')
                    mesh = physics.get('Mesh') if physics is not None else None
                    if not mesh or '[meshes]/'+mesh.lower().replace('/','_') not in self.meshes:
                        continue
                    rows.append({'id':safe_name(Path(key).stem),'entry':path,'tpl':mesh,'errors':[],
                                 'chassisType':td.get('TruckType','Truck'),'sourceGame':self.source_game,
                                 'supportNote':'Experimental PC export from Expeditions. Local installation needs editable meshes.'})
                except (ET.ParseError,ValueError) as exc:
                    self.log(f'Skipped Expeditions class {key} ({exc})')
        return rows

    def vehicle_row(self, entry):
        return next((row for row in self.catalog() if row['entry']==entry),
                    {'entry':entry,'errors':['The Expeditions truck is no longer available.']})

    def build(self, row, job, target, assets, cancel):
        _, target_paks = snowrunner_layout(target)
        mod = Path(job)/'mod'
        identifier = 'exauto_'+row['id']
        with ExitStack() as stack:
            opened = {}
            def archive(path):
                if path not in opened:
                    opened[path] = stack.enter_context(zipfile.ZipFile(path))
                return opened[path]
            importer = Import(self,archive,archive(self.initial),mod,identifier,row['entry'],target_paks,assets,cancel)
            warnings = importer.truck()
        return {'id':identifier,'warnings':warnings},mod


class Import:
    def __init__(self, source, archive, initial, mod, identifier, path, target_paks, assets, cancel):
        self.source, self.archive, self.initial = source, archive, initial
        self.mod, self.id, self.path = mod, identifier, path
        self.cancel = cancel
        self.assets = Path(assets)
        self.meshes = {}
        self.textures = {}
        self.classes = {}
        self.target_meshes = {n.lower() for n in archive(target_paks/'shared.pak').namelist()}
        self.target_textures = set()
        for name in ('shared_textures.pak','shared_textures_base.pak','main_menu_textures.pak'):
            path = target_paks/name
            if path.is_file():
                self.target_textures.update(n.lower().removesuffix('_base') for n in archive(path).namelist())
        self.warnings = []

    def put(self, name, data):
        path = self.mod/str(safe_relative(name))
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)

    def texture(self, value, required=True):
        flat = value.lower().replace('\\','/').replace('/','_').removesuffix('.tga')
        key = f'[textures]/pct/{flat}.pct'
        if key not in self.source.textures and '_сс__' in flat:
            # Some authored color-mask references use Cyrillic c while the
            # archived filename uses the ASCII color-customization suffix.
            alternate = flat.replace('_сс__','_cc__')
            alternate_key = f'[textures]/pct/{alternate}.pct'
            if alternate_key in self.source.textures:
                flat, key = alternate, alternate_key
        if key in self.textures:
            return self.textures[key]
        if key not in self.source.textures:
            if key in self.target_textures:
                return value
            if required:raise ValueError('Missing Expeditions texture '+value)
            return None
        self.cancel()
        _, path, name = self.source.textures[key]
        data = self.archive(path).read(name)
        boundaries(data)
        alias = self.id+'_'+flat
        self.put('prebuild/textures/pct/'+alias+'.pct',data)
        self.textures[key] = alias+'.tga'
        return self.textures[key]

    def mesh(self, value, main=False):
        value = str(safe_relative(value))
        flat = value.lower().replace('/','_')
        key = '[meshes]/'+flat
        if key in self.meshes:
            return self.meshes[key]
        if key not in self.source.meshes:
            if key in self.target_meshes and not main:
                return value
            raise ValueError('Missing Expeditions native mesh '+value)
        self.cancel()
        path, name = self.source.meshes[key]
        data = self.archive(path).read(name)
        length, = struct.unpack_from('<I',data)
        payload = data[4+length:]
        if not 0<length<1024*1024 or payload[:4]!=b'c\xef3\x01':
            raise ValueError('Unsupported Expeditions native mesh layout '+value)
        header = document(data[4:4+length].rstrip(b'\0')).find('CombineXMesh')
        if header is None or main and header.get('Type')!='Truck':
            raise ValueError('Unsupported Expeditions mesh type '+value)
        self.resources(header)
        alias = self.id+'_'+flat
        xml = ET.tostring(header,encoding='utf-8')
        prefix = xml+b'\0'
        self.put('prebuild/meshes/'+alias,struct.pack('<I',len(prefix))+prefix+payload)
        self.put('meshes/'+alias+'.xml',xml)
        self.meshes[key] = alias
        return alias

    def resources(self, root):
        for item in root.iter():
            for key,value in list(item.attrib.items()):
                if key=='Mesh' and value:
                    item.set(key,self.mesh(value))
                elif value.lower().endswith('.tga'):
                    texture = self.texture(value,required=key=='AlbedoMap')
                    if texture:item.set(key,texture)
                    else:
                        item.attrib.pop(key)
                        self.warnings.append('Optional source texture omitted: '+value)

    def upgrade(self, family, name):
        key = (family,name.lower())
        if key in self.classes:
            return self.classes[key]
        path = self.source.class_name(f'{family}/{name}.xml',self.path)
        root = self.source.resolve(self.initial,path)
        self.clean(root)
        self.resources(root)
        if root.tag=='TruckWheels' and 'WidthRear' in root.attrib and not root.get('RadiusRear'):
            # Some Expeditions sets define per-axle collision width with
            # a single mesh. SnowRunner reserves the rear fields for pairs.
            meshes = [(e.get('Mesh'),'tire' if e.tag=='TruckTire' else 'rim')
                      for e in root.iter() if e.tag in ('TruckTire','TruckRim')]
            def paired(mesh, kind):
                path = self.mod/'prebuild/meshes'/mesh
                return path.is_file() and (kind+'_back\0').encode() in path.read_bytes()
            if meshes and not any(paired(mesh,kind) for mesh,kind in meshes):
                root.attrib.pop('WidthRear')
                for element in root.iter('TruckTire'):element.attrib.pop('WidthRear',None)
        alias = self.id+'_'+safe_name(name)
        write(self.mod/'classes'/family/(alias+'.xml'),root)
        self.classes[key] = alias,root
        return alias,root

    @staticmethod
    def clean(root):
        excluded = {'Inventory','DeployCost','Binocular','TiresInflationSystemSettings',
                    'ExpeditionCapabilities','Roof','GroundSearch','JackScrew','MetalDetector'}
        attributes = {'SignalRadius','ElectricChargeCapacity','IsResistantToRollover','NoSpawnOilDecals',
                      'EngineTowingTorqueModifier','CamberAnglePhysics','CamberAngleRender',
                      'CamberSuspensionMultiplier','EngineIconMesh','EngineIconScale',
                      'IsBuoyant','PushUpFactor','RowingFactor'}
        for item in root.iter():
            for child in list(item):
                if child.tag in excluded:item.remove(child)
            for attr in attributes:item.attrib.pop(attr,None)

    def truck(self):
        root = self.source.resolve(self.initial,self.path)
        td = root.find('TruckData')
        game = root.find('GameData')
        physics = root.find('PhysicsModel')
        if root.tag!='Truck' or td is None or game is None or physics is None:
            raise ValueError('Expeditions class is missing the truck, physics or garage definition.')
        kind = td.get('TruckType','HEAVY')
        scout = kind=='SCOUT'
        template = ET.parse(self.assets/'templates'/('scout' if scout else 'heavy')/'truck.xml')
        self.clean(root)
        for tag in ('Sounds','SoundsWheels','SoundsDamage'):
            previous = td.find(tag)
            if previous is not None:td.remove(previous)
            donor = template.find('TruckData/'+tag)
            if donor is not None:td.append(deepcopy(donor))
        td.set('TruckType',kind if kind in ('SCOUT','OFFROAD','HEAVY','HEAVY_DUTY','HIGHWAY') else 'HEAVY')
        td.attrib.pop('TruckImage',None)
        for tag in ('WinchUpgradeSocket','EngineSocket','GearboxSocket','SuspensionSocket'):
            socket = td.find(tag)
            if socket is None:
                continue
            family = {'WinchUpgradeSocket':'winches','EngineSocket':'engines','GearboxSocket':'gearboxes',
                      'SuspensionSocket':'suspensions'}[tag]
            choices = []
            has_default = False
            for name in socket.get('Type','').split(','):
                name = name.strip()
                if not name:continue
                alias,items = self.upgrade(family,name)
                choices.append(alias)
                has_default |= any(e.get('Name')==socket.get('Default') for e in items)
            if not choices or socket.get('Default') and not has_default:
                raise ValueError('Missing default Expeditions upgrade '+tag)
            socket.set('Type',','.join(choices))
        wheels = td.find('Wheels')
        if wheels is None:
            raise ValueError('Missing Expeditions wheel geometry.')
        for item,attribute in [(wheels,'DefaultWheelType'),*((w,'Type') for w in wheels),
                               *((w,'Type') for w in td.findall('CompatibleWheels'))]:
            if item.get(attribute):
                alias, wheel_class = self.upgrade('wheels',item.get(attribute))
                item.set(attribute,alias)
                if item is wheels:
                    self.repair_wheel_defaults(wheels,wheel_class)
        physics.set('Mesh',self.mesh(physics.get('Mesh'),main=True))
        self.remove_orphan_ik(root,physics.get('Mesh'))
        self.paint(row_name=Path(self.path).stem, mesh=physics.get('Mesh'))
        truck_mesh = (self.mod/'prebuild/meshes'/physics.get('Mesh')).read_bytes()
        addon_count = self.default_addons(game,truck_mesh)
        game.attrib.update(UnlockByExploration='false',UnlockByRank='1',Country='US,RU,CAS,NE,CE,WA,CA')
        game.attrib.pop('UnlockByObjective',None)
        ui = game.find('UiDesc')
        if ui is None:ui=ET.SubElement(game,'UiDesc')
        ui.attrib.clear()
        ui.attrib.update(UiName=self.id.removeprefix('exauto_').replace('_',' ').title(),
                         UiDesc='Expeditions vehicle imported for SnowRunner.',
                         UiIcon30x30='scoutVehicleImg30' if scout else 'heavyVehicleImg30')
        # The main cache was already copied and rewritten above.
        for child in root:
            if child is not physics:self.resources(child)
        write(self.mod/'classes/trucks'/(self.id+'.xml'),root)
        return list(dict.fromkeys([
            'Experimental Expeditions import uses the original compiled chassis, rig and wheels. '
            'The local SnowRunner loader requires editable meshes. Published package acceptance is unverified.',
            'Expeditions inventory, deployment and scouting devices are omitted. '
            'Engine sounds use the SnowRunner scout or heavy template.',
            f'Source default body and drivetrain add-ons retained: {addon_count}.',
            *self.warnings]))

    def repair_wheel_defaults(self, wheels, wheel_class):
        for attr, part in (('DefaultTire','TruckTire'),('DefaultRim','TruckRim')):
            options = [p for p in wheel_class.iter(part) if p.get('Name')]
            requested = wheels.get(attr,'')
            if not options or any(p.get('Name') == requested for p in options):
                continue
            mesh_matches = [p for p in options if p.get('Mesh','').rsplit('/',1)[-1].removeprefix(
                self.id+'_').removeprefix('wheels_') == requested]
            name_matches = [p for p in options if requested.startswith(p.get('Name'))]
            selection = (mesh_matches or sorted(name_matches,key=lambda p:len(p.get('Name')),reverse=True) or options)[0]
            wheels.set(attr,selection.get('Name'))
            self.warnings.append(f'{attr} {requested!r} resolved to {selection.get("Name")!r} in the original wheel set.')

    def default_addons(self, game, truck_mesh):
        imported = {}
        count = 0
        for group in game.findall('AddonSockets'):
            game.remove(group)
            default = group.get('DefaultAddon')
            if not default:
                continue
            if default not in imported:
                path = self.source.tuning_path(default,self.path)
                try:
                    imported[default] = self.default_addon(path,truck_mesh) if path else None
                except (KeyError, ValueError, ET.ParseError, struct.error) as exc:
                    self.warnings.append(f'Default add-on {default} omitted: {exc}')
                    imported[default] = None
            addon = imported[default]
            if addon is None:
                continue
            name, original_socket, install_socket = addon
            source_socket = next((s for s in group.findall('Socket')
                                  if original_socket in (n.strip() for n in s.get('Names','').split(','))),None)
            if source_socket is None:
                self.warnings.append('Default add-on has no matching mount: '+default)
                continue
            socket = deepcopy(source_socket)
            socket.set('Names',install_socket)
            socket.attrib.pop('NamesBlock',None)
            for shift in socket.findall('AddonsShift'):
                socket.remove(shift)
            replacement = ET.SubElement(game,'AddonSockets',DefaultAddon=name)
            replacement.append(socket)
            count += 1
        return count

    def default_addon(self, path, truck_mesh):
        root = self.source.resolve(self.initial,path)
        if root.tag != 'TruckAddon':
            return None
        physics = root.find('PhysicsModel')
        install = root.find('GameData/InstallSocket')
        game = root.find('GameData')
        truck_data = root.find('TruckData')
        if physics is None or install is None or not install.get('Type') or not physics.get('Mesh'):
            return None
        drivetrain = truck_data is not None and any(key in truck_data.attrib
                                                    for key in ('DiffLockInstalled','AllWheelDriveInstalled'))
        passive = truck_data is None or not truck_data.attrib and all(e.tag == 'Damage' for e in truck_data)
        body_part = (physics.get('MeshFrame') and passive and
                     game.get('Category') in ('fender_front','rear','miscellenious','snorkel','exhaust','footstep'))
        snorkel = game.get('Category') == 'snorkel' and root.find('Snorkel') is not None and passive
        if not (drivetrain or body_part or snorkel) or game.find('RequiredAddon') is not None:
            return None
        if root.find('PoweredConstraints') is not None or root.find('ControlledIK') is not None:
            return None

        name = self.id+'_'+safe_name(Path(path).stem)
        original = install.get('Type')
        install_type = name+'_socket'
        install.set('Type',install_type)
        game.attrib.update(UnlockByExploration='false',UnlockByRank='1')
        game.attrib.pop('UnlockByObjective',None)
        self.clean(root)
        if (physics.get('Mesh').lower() != 'trucks/addons/invisible_mesh' or
                '[meshes]/trucks_addons_invisible_mesh' not in self.target_meshes):
            self.resources(root)
        mesh_cache = self.mod/'prebuild/meshes'/physics.get('Mesh')
        if body_part and mesh_cache.is_file():
            data = mesh_cache.read_bytes()
            for parent in physics.iter('Body'):
                for child in parent.findall('Body'):
                    frame = child.get('ModelFrame','')
                    if frame and child.get('Collisions') == 'None' and not has_native_frame(data,frame):
                        parent.remove(child)
                        self.warnings.append(f'Absent non-colliding frame {frame} omitted from {Path(path).stem}.')
            frames = [e.get('ModelFrame') for e in physics.iter('Body') if e.get('ModelFrame')]
            frames.extend(frame.strip() for frame in physics.get('MeshFrame').split(','))
            missing = [frame for frame in frames if not has_native_frame(data,frame)]
            if missing:
                raise ValueError('missing native frames '+', '.join(missing))
            for parent in root.iter():
                for item in list(parent):
                    frame = item.get('ParentFrame')
                    if not frame or item.tag not in ('Flare','Light','Model','WinchSocket') or has_native_frame(data,frame):
                        continue
                    if item.tag in ('Flare','Light','Model') and has_native_frame(truck_mesh,frame):
                        continue
                    parent.remove(item)
                    self.warnings.append(f'Unresolved {item.tag} frame {frame} omitted from {Path(path).stem}.')
        write(self.mod/'classes/trucks'/(name+'.xml'),root)
        return name,original,install_type

    def remove_orphan_ik(self, root, mesh):
        automatic = root.find('AutomaticIK')
        if automatic is None:return
        data = (self.mod/'prebuild/meshes'/mesh).read_bytes()
        for chain in automatic.findall('IKBone'):
            frames = [item.get('ModelFrame').encode()+b'\0' for item in chain.iter('IKBone')
                      if item.get('ModelFrame')]
            if frames and all(struct.pack('<I',len(frame))+frame not in data for frame in frames):
                automatic.remove(chain)
                self.warnings.append('Source mesh has no bones for automatic IK chain '+chain.get('ModelFrame',''))

    def paint(self, row_name, mesh):
        material = ET.parse(self.mod/'meshes'/(mesh+'.xml'))
        overrides = {e.get('Name') for e in material.iter('MaterialOverride')}
        if not overrides:return
        for path in self.source.names:
            if '/classes/customization_presets/' not in path or not path.endswith('.xml'):
                continue
            raw = self.initial.read(self.source.names[path])
            if row_name.encode() not in raw.lower():
                continue
            try:
                presets = document(raw).find('TruckSet')
            except ET.ParseError:
                continue
            if presets is None:continue
            source = next((t for t in presets.findall('Truck') if t.get('Name','').lower()==row_name),None)
            if source is None:continue
            out = ET.Element('TruckSet')
            truck = ET.SubElement(out,'Truck',Name=self.id)
            for preset in source.findall('CustomizationPreset'):
                if preset.get('MaterialOverrideName') in overrides and '_template' not in preset.attrib:
                    truck.append(deepcopy(preset))
            if len(truck):
                write(self.mod/'classes/customization_presets/customization_preset.xml',out)
                return
