from pathlib import Path
import argparse,hashlib,json,zipfile,sys
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--distpath',type=Path,default=ROOT/'release')
dist=parser.parse_args().distpath.resolve()
release=dist/'RoadCraftConverter'
sys.path.insert(0,str(ROOT/'src'))
from rc_converter import __version__
files=[p for p in sorted(release.rglob('*')) if p.is_file() and p.name!='release_manifest.json']
if not (release/'RoadCraftConverter.exe').is_file():parser.error(f'Build RoadCraftConverter.exe in {release} first.')
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
manifest={'version':__version__,'files':[{'path':p.relative_to(release).as_posix(),'bytes':p.stat().st_size,'sha256':digest(p)} for p in files],
 'note':'The manifest excludes itself. Python is bundled. Blender is bundled only if requested at build time. Game files are supplied by the user.'}
(release/'release_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
archive=dist/('RoadCraftConverter_'+__version__+'_Portable.zip')
archive.parent.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
 for p in sorted(release.rglob('*')):
  if p.is_file():z.write(p,'RoadCraftConverter/'+p.relative_to(release).as_posix())
with zipfile.ZipFile(archive) as z:
 bad=z.testzip()
 if bad:raise RuntimeError('Portable archive CRC error: '+bad)
result={'exe':str(release/'RoadCraftConverter.exe'),'exeSha256':digest(release/'RoadCraftConverter.exe'),
 'portableZip':str(archive),'zipSha256':digest(archive),'zipBytes':archive.stat().st_size,'fileCount':len(files)+1,'crcPassed':True}
(ROOT/'RELEASE.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
