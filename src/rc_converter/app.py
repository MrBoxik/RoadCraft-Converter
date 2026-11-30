"""Windows desktop front end. All Tk access stays on the main thread."""
from pathlib import Path
import json,os,queue,re,sys,threading,tkinter as tk
from tkinter import ttk,filedialog,messagebox
from . import __version__
from .archive import Archives
from .expeditions import Expeditions
from .pipeline import Pipeline,install_result,delete_build
from .runtime import Cancelled,default_workspace,find_installs

def assets_path():
 return Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[2]))/'assets'

def status_label(status):
 return {'BUILD_READY_RUNTIME_UNVERIFIED':'Built · gameplay check pending','SOURCE_READY':'Editable source exported','MAP_MODEL_READY':'Map model source exported','FAILED':'Failed · see job log','CANCELLED':'Cancelled','RUNNING':'Building…'}.get(status,status)

class App(tk.Tk):
 def __init__(self):
  super().__init__();self.title('RoadCraft Converter');self.geometry('1280x850');self.minsize(1000,690)
  self.queue=queue.Queue();self.thread=None;self.cancel_event=threading.Event();self.archives=None;self.rows=[];self.results={};self.closing=False
  self.assets=assets_path();self.settings_file=Path(os.environ.get('APPDATA',str(Path.home())))/'RoadCraftConverter/settings.json'
  if (self.assets/'app_icon.ico').exists():self.iconbitmap(str(self.assets/'app_icon.ico'))
  try:settings=json.loads(self.settings_file.read_text(encoding='utf-8'))
  except (OSError,ValueError):settings={}
  found=find_installs();blender=(Path(sys.executable).parent if getattr(sys,'frozen',False) else self.assets.parent)/'tools/blender/blender.exe'
  if settings.get('Blender') and not Path(settings['Blender']).is_file():settings.pop('Blender')
  self.vars={k:tk.StringVar(value=settings.get(k) or v) for k,v in {'RoadCraft':found.get('RoadCraft',''),'Expeditions':found.get('Expeditions',''),'SnowRunner':found.get('SnowRunner',''),'Blender':str(blender) if blender.exists() else '', 'Work folder':str(default_workspace()),'Install folder':str(Path.home()/'Documents/My Games/SnowRunner/Media/Mods')}.items()}
  self.auto_install=tk.BooleanVar(value=settings.get('Auto install test builds') is True)
  self.source_game=tk.StringVar(value='RoadCraft')
  self.query=tk.StringVar();self.status=tk.StringVar(value='Choose the game folders in Settings, then scan the source game.')
  style=ttk.Style(self);style.theme_use('clam');style.configure('.',font=('Segoe UI',10));style.configure('Treeview',rowheight=29);style.configure('Treeview.Heading',font=('Segoe UI',10,'bold'));style.configure('TButton',padding=(12,8));style.configure('Accent.TButton',background='#315fd7',foreground='white');style.map('Accent.TButton',background=[('active','#244cae'),('disabled','#7b8cad')],foreground=[('active','white'),('disabled','#edf0f6')])
  self.configure(background='#f5f7fb');style.configure('.',background='#f5f7fb',foreground='#1f2937');style.configure('Treeview',background='white',fieldbackground='white');style.configure('Treeview.Heading',background='#e8eef8');style.configure('TNotebook',background='#f5f7fb');style.configure('TNotebook.Tab',padding=(14,8));style.map('TNotebook.Tab',background=[('selected','white'),('!selected','#e8eef8')]);style.configure('TEntry',fieldbackground='white')
  top=ttk.Frame(self,padding=(24,18));top.pack(fill='x');ttk.Label(top,text='Vehicle Converter → SnowRunner',font=('Segoe UI',24,'bold')).pack(side='left');ttk.Label(top,text=f'Converter {__version__} · Preview',foreground='#677184').pack(side='right')
  ttk.Label(self,text='Build separate vehicle mods from your installed game using the shared automatic adapters.',padding=(26,0,20,14),foreground='#526078').pack(fill='x')
  self.tabs=ttk.Notebook(self);self.tabs.pack(fill='both',expand=True,padx=22)
  self.vehicles=ttk.Frame(self.tabs,padding=14);self.jobs=ttk.Frame(self.tabs,padding=14);self.settings=ttk.Frame(self.tabs,padding=18)
  for frame,name in [(self.vehicles,'Vehicles'),(self.jobs,'Builds & logs'),(self.settings,'Settings')]:self.tabs.add(frame,text=name)
  bar=ttk.Frame(self.vehicles);bar.pack(fill='x',pady=(0,12))
  self.source_picker=ttk.Combobox(bar,textvariable=self.source_game,values=('RoadCraft','Expeditions'),state='readonly',width=14)
  self.source_picker.pack(side='left',padx=(0,8));self.source_picker.bind('<<ComboboxSelected>>',self.switch_source)
  self.scan_btn=ttk.Button(bar,text='Scan source',command=self.scan,style='Accent.TButton');self.scan_btn.pack(side='left');ttk.Entry(bar,textvariable=self.query,width=40).pack(side='left',padx=14);ttk.Label(bar,text='Filter by vehicle or source ID').pack(side='left');self.query.trace_add('write',lambda *_:self.populate())
  self.tree=ttk.Treeview(self.vehicles,columns=('vehicle','type','route','source'),show='headings',selectmode='extended')
  for col,title,width in [('vehicle','Vehicle / source ID',460),('type','Chassis',110),('route','Build route',190),('source','Source resources',220)]:self.tree.heading(col,text=title);self.tree.column(col,width=width,minwidth=90,stretch=col=='vehicle')
  sc=ttk.Scrollbar(self.vehicles,orient='vertical',command=self.tree.yview);self.tree.configure(yscrollcommand=sc.set);sc.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True)
  self.tree.bind('<<TreeviewSelect>>',self.details)
  self.tree.bind('<Control-a>',lambda e:(self.tree.selection_set(self.tree.get_children()),'break')[-1])
  self.detail=tk.StringVar(value='Select one or more vehicles. Ctrl/Shift selects a batch.');ttk.Label(self.vehicles,textvariable=self.detail,wraplength=1100,padding=(0,10)).pack(fill='x')
  actions=ttk.Frame(self.vehicles);actions.pack(fill='x');self.build_btn=ttk.Button(actions,text='Build selected',command=lambda:self.build(False),style='Accent.TButton');self.build_btn.pack(side='right');self.source_btn=ttk.Button(actions,text='Export source only',command=lambda:self.build(True));self.source_btn.pack(side='right',padx=10)
  ttk.Label(self.vehicles,text='Tracked and drum-driven vehicles are excluded. Expeditions builds export experimental PC packages.',foreground='#6a5a37',wraplength=1100,padding=(0,12,0,2)).pack(fill='x')
  joblist=ttk.Frame(self.jobs);joblist.pack(fill='x')
  self.jobtree=ttk.Treeview(joblist,columns=('vehicle','status','version','path'),show='headings',height=7)
  for c,t,w in [('vehicle','Vehicle',270),('status','Result',250),('version','Converter',90),('path','Job folder',450)]:self.jobtree.heading(c,text=t);self.jobtree.column(c,width=w)
  jobscroll=ttk.Scrollbar(joblist,orient='vertical',command=self.jobtree.yview)
  self.jobtree.configure(yscrollcommand=jobscroll.set);jobscroll.pack(side='right',fill='y')
  self.jobtree.pack(side='left',fill='x',expand=True);self.jobtree.bind('<<TreeviewSelect>>',self.show_result)
  self.jobtree.bind('<Control-a>',lambda e:(self.jobtree.selection_set(self.jobtree.get_children()),'break')[-1])
  ttk.Button(self.jobs,text='Permanently delete selected conversions',command=self.delete_selected).pack(anchor='w',pady=(8,0))
  jb=ttk.Frame(self.jobs);jb.pack(fill='x',pady=10);ttk.Button(jb,text='Open selected job',command=self.open_job).pack(side='left');ttk.Button(jb,text='Rebuild selected job',command=self.rebuild_selected).pack(side='left',padx=10);ttk.Button(jb,text='Install selected build…',command=self.install).pack(side='left');ttk.Button(jb,text='Open work folder',command=self.open_work).pack(side='left',padx=10);ttk.Button(jb,text='Load previous builds',command=self.load_previous).pack(side='left')
  self.logbox=tk.Text(self.jobs,wrap='word',font=('Consolas',10),background='#18212f',foreground='#e5eafa',insertbackground='white',state='disabled');self.logbox.pack(fill='both',expand=True)
  self.logscroll=ttk.Scrollbar(self.jobs,command=self.logbox.yview);self.logbox.configure(yscrollcommand=self.logscroll.set)
  ttk.Label(self.settings,text='Game installations & output',font=('Segoe UI',16,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,18))
  for i,(key,var) in enumerate(self.vars.items(),1):
   ttk.Label(self.settings,text=key).grid(row=i,column=0,sticky='w',pady=9,padx=(0,16));ttk.Entry(self.settings,textvariable=var,width=75).grid(row=i,column=1,sticky='ew',pady=9);ttk.Button(self.settings,text='Browse…',command=lambda k=key:self.browse(k)).grid(row=i,column=2,padx=12)
  self.settings.columnconfigure(1,weight=1)
  ttk.Checkbutton(self.settings,text='Automatically install successful builds for testing',variable=self.auto_install,command=self.save_settings).grid(row=7,column=0,columnspan=3,sticky='w',pady=8)
  ttk.Label(self.settings,text='Rebuild selected job reuses its existing folder. SnowRunner must be closed for compilation and installation.\nTest installation backs up earlier converter builds of the same vehicle. Other mods are protected.',wraplength=1000,foreground='#526078').grid(row=8,column=0,columnspan=3,sticky='w',pady=20)
  ttk.Button(self.settings,text='Save settings',command=self.save_settings).grid(row=9,column=1,sticky='w')
  bottom=ttk.Frame(self,padding=(24,12));bottom.pack(fill='x',side='bottom',before=self.tabs);ttk.Label(bottom,textvariable=self.status,wraplength=1000).pack(side='left');self.cancel_btn=ttk.Button(bottom,text='Cancel build',command=self.cancel_event.set,state='disabled');self.cancel_btn.pack(side='right')
  self.protocol('WM_DELETE_WINDOW',self.close);self.after(150,self.poll);self.after(300,self.load_previous)
 def save_settings(self):
  values={k:v.get() for k,v in self.vars.items()};values['Auto install test builds']=self.auto_install.get()
  self.settings_file.parent.mkdir(parents=True,exist_ok=True);self.settings_file.write_text(json.dumps(values,indent=2),encoding='utf-8');self.status.set('Settings saved.')
 def install_after_build(self,pipe,result,destination):
  if result['status']!='BUILD_READY_RUNTIME_UNVERIFIED':return result
  if result.get('localInstallSupported') is False:
   self.log('Exported PC package. Local installation is unsupported because this build contains compiled Expeditions meshes only.')
   return result
  pipe.runner.check()
  try:
   if not destination.strip():raise ValueError('Choose an Install folder in Settings.')
   target=install_result(result,destination,replace_test=True)
  except (OSError,ValueError) as e:
   pipe.state(installationRoots=result.get('installationRoots',[]),installation={'status':'failed','error':str(e)});self.log('Build succeeded. Installation failed: '+str(e))
  else:
   pipe.state(installationRoots=result.get('installationRoots',[]),installation={'status':'installed','path':str(target)});self.log('Installed for testing: '+str(target))
  return pipe.result.copy()
 def browse(self,key):
  value=filedialog.askopenfilename(filetypes=[('Blender executable','blender.exe')]) if key=='Blender' else filedialog.askdirectory()
  if value:self.vars[key].set(value)
 def log(self,s):self.queue.put(('log',str(s)))
 def worker(self,fn):
  if self.thread and self.thread.is_alive():return
  self.cancel_event.clear();self.scan_btn.configure(state='disabled');self.source_picker.configure(state='disabled');self.build_btn.configure(state='disabled');self.source_btn.configure(state='disabled');self.cancel_btn.configure(state='normal')
  def run():
   try:fn()
   except Cancelled as e:self.queue.put(('status',str(e)))
   except Exception as e:self.log(str(e));self.queue.put(('status','Failed: '+str(e)))
   finally:self.queue.put(('idle',None))
  self.thread=threading.Thread(target=run,daemon=False);self.thread.start()
 def scan(self):
  self.save_settings();game=self.source_game.get();path=self.vars[game].get();self.status.set('Scanning source archives…')
  def run():
   def check():
    if self.cancel_event.is_set():raise Cancelled('Scan cancelled.')
   archives=(Expeditions if game=='Expeditions' else Archives)(path,self.log,check);rows=archives.catalog(check);self.queue.put(('catalog',(archives,rows)))
  self.worker(run)
 def switch_source(self,*_):
  self.archives=None;self.rows=[];self.populate()
  self.source_btn.configure(state='disabled' if self.source_game.get()=='Expeditions' else 'normal')
  self.status.set('Scan '+self.source_game.get()+' to load its vehicles.')
 def populate(self):
  selected=set(self.tree.selection());self.tree.delete(*self.tree.get_children());q=re.sub('[^a-z0-9]','',self.query.get().lower())
  for row in self.rows:
   if row.get('wheelLayout') in ('tracked','roller'):continue
   if q not in re.sub('[^a-z0-9]','',row['id'].lower()):continue
   routes={'map-model':'Static map model','no-chassis':'Needs adapter','fixed':'Needs wheel adapter · source export'}
   default='PC export · experimental' if row.get('sourceGame')=='Expeditions' else 'Automatic prototype'
   route='Source unavailable' if row['errors'] else routes.get(row.get('wheelLayout'),default)
   self.tree.insert('', 'end',iid=row['id'],values=(row['id'],row.get('chassisType','?'),route,'Missing / unsupported' if row['errors'] else 'Present'))
  self.tree.selection_set(*[i for i in selected if self.tree.exists(i)])
 def details(self,*_):
  ids=self.tree.selection()
  if len(ids)==1:
   row=next(r for r in self.rows if r['id']==ids[0]);self.detail.set('Template: '+str(row.get('tpl','?'))+' · '+('; '.join(row['errors']) if row['errors'] else row.get('supportNote') or 'Ready for source analysis. Build support is confirmed during analysis.'))
  else:self.detail.set(f'{len(ids)} vehicles selected. Each will build independently.')
 def build(self,source_only):
  if not self.archives:messagebox.showinfo('Scan first','Scan the selected game installation first.');return
  ids=set(self.tree.selection());rows=[r for r in self.rows if r['id'] in ids]
  if not rows:messagebox.showinfo('Select vehicles','Select at least one vehicle.');return
  values={k:v.get() for k,v in self.vars.items()};archives=self.archives;self.save_settings();self.tabs.select(self.jobs);self.status.set('Building selected vehicles…')
  auto_install=self.auto_install.get()
  def run():
   pipe=Pipeline(archives,self.assets,values['Work folder'],values['SnowRunner'],values['Blender'],self.cancel_event,self.log)
   for row in rows:
    pipe.runner.check();self.log('\nBUILD '+row['id']);self.queue.put(('status','Building '+row['id']))
    try:result=pipe.convert(row,compile_native=not source_only)
    except Cancelled:raise
    except Exception as e:self.log('FAILED: '+str(e));result=pipe.result.copy()
    if auto_install:result=self.install_after_build(pipe,result,values['Install folder'])
    self.queue.put(('result',result))
   self.queue.put(('status','Batch finished. See Builds & logs for build and installation results.'))
  self.worker(run)
 def poll(self):
  try:
   while True:
    kind,value=self.queue.get_nowait()
    if kind=='log':
     self.logbox.configure(state='normal');self.logbox.insert('end',value+'\n');self.logbox.see('end');self.logbox.configure(state='disabled')
    elif kind=='status':self.status.set(value)
    elif kind=='deleted':
     keys=[key for key,result in self.results.items() if result.get('job')==value]
     for key in keys:
      self.jobtree.delete(key)
      del self.results[key]
    elif kind=='deletion_finished':
     self.logbox.configure(state='normal');self.logbox.delete('1.0','end')
     if value:self.logbox.insert('end','\n'.join(value)+'\n')
     self.logbox.configure(state='disabled')
    elif kind=='catalog':self.archives,self.rows=value;self.populate();self.status.set(f'Found {len(self.rows)} descriptors. Select vehicles to build.')
    elif kind=='result':
     key=next((k for k,r in self.results.items() if r.get('job')==value['job']),str(max((int(k) for k in self.results),default=-1)+1));self.results[key]=value
     label={'installed':'Installed · gameplay check pending','removed':'Removed from game','failed':'Built · installation failed'}.get(value.get('installation',{}).get('status'),status_label(value['status'])) if value['status']=='BUILD_READY_RUNTIME_UNVERIFIED' else status_label(value['status'])
     if value.get('localInstallSupported') is False and value['status']=='BUILD_READY_RUNTIME_UNVERIFIED':label='Experimental PC package'
     values=(value['vehicle'],label,value.get('converterVersion','Legacy'),value['job'])
     if self.jobtree.exists(key):self.jobtree.item(key,values=values)
     else:self.jobtree.insert('',0,iid=key,values=values)
    elif kind=='idle':
     self.scan_btn.configure(state='normal');self.source_picker.configure(state='readonly');self.build_btn.configure(state='normal');self.source_btn.configure(state='disabled' if self.source_game.get()=='Expeditions' else 'normal');self.cancel_btn.configure(state='disabled')
  except queue.Empty:pass
  if self.closing and not (self.thread and self.thread.is_alive()):self.destroy();return
  self.after(150,self.poll)
 def selected_result(self):
  ids=self.jobtree.selection();return self.results.get(ids[0]) if ids else None
 def load_previous(self):
  known={r.get('job') for r in self.results.values()};base=Path(self.vars['Work folder'].get())
  if not base.is_dir():return
  for p in sorted(base.glob('*/result.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:250]:
   try:r=json.loads(p.read_text(encoding='utf-8'))
   except (OSError,ValueError):continue
   if not all(k in r for k in ('vehicle','status','job')) or r['job'] in known:continue
   label='Removed from game' if r.get('installation',{}).get('status')=='removed' else status_label(r['status'])
   if r.get('localInstallSupported') is False and r['status']=='BUILD_READY_RUNTIME_UNVERIFIED':label='Experimental PC package'
   key=str(max((int(k) for k in self.results),default=-1)+1);self.results[key]=r;known.add(r['job']);self.jobtree.insert('','end',iid=key,values=(r['vehicle'],label,r.get('converterVersion','Legacy'),str(p.parent)))
 def show_result(self,*_):
  r=self.selected_result()
  if r:
   self.logbox.configure(state='normal');self.logbox.delete('1.0','end');self.logbox.insert('end',json.dumps(r,indent=2));self.logbox.configure(state='disabled')
 def open_work(self):
  p=Path(self.vars['Work folder'].get());p.mkdir(parents=True,exist_ok=True);os.startfile(p)
 def rebuild_selected(self):
  r=self.selected_result()
  if not r:return
  if self.thread and self.thread.is_alive():messagebox.showinfo('Build in progress','Wait for the batch or cancel it before rebuilding.');return
  values={k:v.get() for k,v in self.vars.items()};auto_install=self.auto_install.get()
  def run():
   expeditions=r.get('sourceRow',{}).get('sourceGame')=='Expeditions'
   archives=(Expeditions if expeditions else Archives)(values['Expeditions' if expeditions else 'RoadCraft'],self.log)
   pipe=Pipeline(archives,self.assets,values['Work folder'],values['SnowRunner'],values['Blender'],self.cancel_event,self.log)
   try:result=pipe.rebuild(r['job'])
   except Cancelled:raise
   except Exception as e:self.log(str(e));result=pipe.result.copy() if hasattr(pipe,'result') else r
   else:
    if auto_install:result=self.install_after_build(pipe,result,values['Install folder'])
   self.queue.put(('result',result));self.queue.put(('status','Rebuild finished. Review the build and installation result.'))
  self.worker(run)
 def open_job(self):
  r=self.selected_result()
  if r:os.startfile(r['job'])
 def install(self):
  if self.thread and self.thread.is_alive():messagebox.showinfo('Build in progress','Wait for the batch or cancel it before installing.');return
  r=self.selected_result()
  if not r:return
  if r.get('localInstallSupported') is False:
   self.status.set('This experimental PC package has compiled assets only. Local installation requires editable meshes.');return
  dest=self.vars['Install folder'].get()
  if not messagebox.askyesno('Install local test mod',f"Install {r['vehicle']} into\n{dest}?\n\nThis is a local build. Read its warnings and test it in Proving Ground first."):return
  try:
   target=install_result(r,dest,replace_test=True)
   r['installation']={'status':'installed','path':str(target)}
   (Path(r['job'])/'result.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
   self.queue.put(('result',r));self.status.set('Installed: '+str(target))
  except Exception as e:messagebox.showerror('Installation stopped',str(e))
 def delete_selected(self):
  if self.thread and self.thread.is_alive():
   self.status.set('Wait for the current task before deleting conversions.');return
  selected=[self.results[key].copy() for key in self.jobtree.selection() if key in self.results]
  if not selected:return
  destination=self.vars['Install folder'].get()
  workspace=self.vars['Work folder'].get()
  self.logbox.configure(state='normal');self.logbox.delete('1.0','end');self.logbox.configure(state='disabled')
  def run():
   deleted=0;errors=[]
   for result in selected:
    try:
     delete_build(result,workspace,destination)
     self.queue.put(('deleted',result['job']))
     deleted+=1
    except (OSError,ValueError,KeyError) as error:errors.append('Deletion stopped for '+result.get('vehicle','build')+': '+str(error))
   self.queue.put(('deletion_finished',errors))
   self.queue.put(('status',f'Permanently deleted {deleted} of {len(selected)} selected conversions, including their build folders, packages, logs and owned game installs.'))
  self.worker(run)
 def close(self):
  if self.thread and self.thread.is_alive():
   if not messagebox.askyesno('Cancel current task?','Cancel the running task and close after its child processes stop?'):return
   self.cancel_event.set();self.closing=True;self.status.set('Stopping child processes…')
  else:self.destroy()

def main():App().mainloop()
