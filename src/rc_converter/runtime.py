from pathlib import Path
import ctypes,json,os,re,subprocess,threading,time

class Cancelled(Exception):pass
class Runner:
 def __init__(self,event=None,log=lambda s:None):self.event=event or threading.Event();self.log=log
 def check(self):
  if self.event.is_set():raise Cancelled('Cancelled; completed outputs and logs were preserved.')
 def run(self,args,logfile,cwd=None,timeout=600,env=None):
  self.check();logfile=Path(logfile);logfile.parent.mkdir(parents=True,exist_ok=True);self.log('Running '+Path(args[0]).name)
  flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
  with logfile.open('wb') as f:
   p=subprocess.Popen([str(x) for x in args],cwd=cwd,stdout=f,stderr=subprocess.STDOUT,env=env,creationflags=flags)
   try:
    start=time.monotonic()
    while p.poll() is None:
     self.check()
     if time.monotonic()-start>timeout:raise TimeoutError('Process timeout; see '+str(logfile))
     time.sleep(.2)
   except BaseException:
    if os.name=='nt':subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],capture_output=True,creationflags=flags)
    else:p.kill()
    p.wait();raise
  output=logfile.read_text(encoding='utf-8',errors='replace')
  if p.returncode:
   error=next((line.strip() for line in reversed(output.splitlines())
               if re.match(r'\s*(?:[A-Z]\w*Error:|Error:|Fatal:)',line)),None)
   detail=f' {error}' if error else ''
   raise RuntimeError(f'{Path(args[0]).name} failed ({p.returncode}).{detail} See {logfile}')
  return output

def game_running():
 if os.name!='nt':return False
 r=subprocess.run(['tasklist','/FI','IMAGENAME eq SnowRunner.exe','/FO','CSV','/NH'],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
 return b'"snowrunner.exe"' in r.stdout.lower()

def find_installs():
 candidates=[]
 if os.name=='nt':
  import winreg
  for hive,key,name in [(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam','SteamPath'),(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\WOW6432Node\Valve\Steam','InstallPath')]:
   try:
    with winreg.OpenKey(hive,key) as k:candidates.append(Path(winreg.QueryValueEx(k,name)[0]))
   except OSError:pass
  for ch in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
   for name in ['SteamLibrary','Steam','Program Files (x86)/Steam']:
    p=Path(ch+':/')/name
    if p.is_dir():candidates.append(p)
 roots=set(candidates)
 import re
 for root in candidates:
  p=root/'steamapps/libraryfolders.vdf'
  if p.exists():
   for value in re.findall(r'"path"\s*"([^"]+)"',p.read_text(errors='replace')):roots.add(Path(value.replace('\\\\','\\')))
 result={}
 for root in roots:
  for name,folder in [('RoadCraft','RoadCraft'),('SnowRunner','SnowRunner'),('Expeditions','Expeditions A MudRunner Game')]:
   p=root/'steamapps/common'/folder
   if p.is_dir():result[name]=str(p)
 return result

def snowrunner_layout(path):
 root=Path(path).resolve()
 if root.name.lower()=='bin' and (root/'SnowrunnerResourceConverter.exe').exists():root=root.parents[1]
 exe=root/'Sources/Bin/SnowrunnerResourceConverter.exe';paks=root/'preload/paks/client'
 if not exe.exists():raise ValueError('SnowRunner resource converter not found. Select the full SnowRunner installation.')
 for n in ['gfx','boot','initial','shader']:
  if not (paks/(n+'.pak')).exists():raise ValueError('Missing SnowRunner '+n+'.pak')
 return exe,paks

def default_workspace():
 # Native texture tools historically fail with non-ASCII TEMP/root paths.
 base=Path(os.environ.get('PUBLIC','C:/Users/Public'))/'Documents/RoadCraftConverter'
 if str(base).isascii():return base
 return Path('C:/RoadCraftConverter')
