from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).parent/'src'))
from rc_converter.archive import Archives
from rc_converter.expeditions import Expeditions
from rc_converter.pipeline import Pipeline
from rc_converter.runtime import default_workspace
p=argparse.ArgumentParser();p.add_argument('action',choices=['scan','convert','rebuild'])
source=p.add_mutually_exclusive_group(required=True);source.add_argument('--roadcraft');source.add_argument('--expeditions')
p.add_argument('--snowrunner',default='');p.add_argument('--blender',default='');p.add_argument('--work',default=str(default_workspace()));p.add_argument('--ids',nargs='+');p.add_argument('--job');p.add_argument('--force-auto',action='store_true',help='Compatibility option; all builds use automatic adapters');p.add_argument('--source-only',action='store_true');p.add_argument('--experimental-tracks',action='store_true',help=argparse.SUPPRESS);args=p.parse_args()
if args.experimental_tracks:p.error('Tracked conversion has been removed; the tyre approximation is no longer supported.')
if args.expeditions and args.source_only:p.error('Retail Expeditions assets are compiled. Use convert without --source-only.')
a=Expeditions(args.expeditions,print) if args.expeditions else Archives(args.roadcraft,print)
rows=a.catalog()
if args.action=='scan':
 out=Path(args.work);out.mkdir(parents=True,exist_ok=True);(out/'catalog.json').write_text(json.dumps(rows,indent=2),encoding='utf-8');print('Catalog:',out/'catalog.json')
elif args.action=='rebuild':
 if not args.job:p.error('--job is required for rebuilding')
 pipe=Pipeline(a,Path(__file__).parent/'assets',args.work,args.snowrunner,args.blender,log=print,experimental_tracks=args.experimental_tracks)
 print(json.dumps(pipe.rebuild(args.job,not args.source_only),indent=2))
else:
 if not args.ids:p.error('--ids is required for conversion')
 missing=set(args.ids)-{r['id'] for r in rows}
 if missing:p.error('Unknown vehicle IDs: '+', '.join(sorted(missing)))
 pipe=Pipeline(a,Path(__file__).parent/'assets',args.work,args.snowrunner,args.blender,log=print,experimental_tracks=args.experimental_tracks);failed=False
 for row in rows:
  if row['id'] not in args.ids:continue
  try:print(json.dumps(pipe.convert(row,args.force_auto or args.source_only,not args.source_only),indent=2))
  except Exception as e:print('FAILED:',row['id'],str(e));failed=True
 sys.exit(1 if failed else 0)
