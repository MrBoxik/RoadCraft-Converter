"""Build a portable Windows application with no Python installation requirement."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--distpath', type=Path, default=ROOT / 'release')
parser.add_argument('--blender', type=Path, help='Optional Blender distribution folder containing blender.exe')
parser.add_argument('--public', action='store_true', help='Exclude the separately maintained local mesh reader')
options = parser.parse_args()
dist = options.distpath.resolve()
blender = options.blender.resolve() if options.blender else None
if blender and not (blender / 'blender.exe').is_file():
    parser.error('--blender must point to a folder containing blender.exe')

assets = ROOT / 'assets'
args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--windowed',
        '--name', 'RoadCraftConverter', '--paths', str(ROOT / 'src'), '--distpath', str(dist),
        '--workpath', str(ROOT / 'build'), '--specpath', str(ROOT / 'build'),
        '--hidden-import', 'PIL.DdsImagePlugin', '--hidden-import', 'PIL.TgaImagePlugin',
        '--icon', str(assets / 'app_icon.ico')]
for asset in [*sorted(assets.glob('*.py')), assets / 'app_icon.ico', assets / 'templates']:
    destination = f'assets/{asset.name}' if asset.is_dir() else 'assets'
    args.extend(['--add-data', f'{asset}{os.pathsep}{destination}'])
if options.public:
    args.extend(['--exclude-module', 'rc_converter.geometry'])
args.append(str(ROOT / 'launch.py'))
subprocess.run(args, check=True, cwd=ROOT)

release = dist / 'RoadCraftConverter'
if blender:
    shutil.copytree(blender, release / 'tools/blender',
                    ignore=shutil.ignore_patterns('*.pdb', '*.lib', '__pycache__'))
for name in ('README.md', 'LIMITATIONS.md', 'LICENSE'):
    shutil.copy2(ROOT / name, release / name)
print('Portable EXE:', release / 'RoadCraftConverter.exe')
