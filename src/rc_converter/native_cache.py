from pathlib import Path
import hashlib,json

def digest(path):
 with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

class NativeCache:
 def __init__(self,path,context):
  self.path=Path(path);self.context=context
  try:self.entries=json.loads(self.path.read_text(encoding='utf-8'))
  except (OSError,ValueError):self.entries={}
 def key(self,inputs,options,hashes=None):
  if hashes is None:hashes=[digest(path) for path in inputs]
  state={'context':self.context,'options':list(options),'inputs':[(str(path),checksum) for path,checksum in zip(inputs,hashes)]}
  return hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()
 def hit(self,key,target):
  return self.verified_digest(key,target) is not None

 def verified_digest(self,key,target):
  target=Path(target);entry=self.entries.get(str(target))
  if entry and entry['key']==key and target.is_file() and entry['sha256']==digest(target):
   return entry['sha256']
  return None

 def remember(self,key,target,checksum=None):
  sha=checksum if checksum is not None else digest(target)
  self.entries[str(target)]={'key':key,'sha256':sha}
  temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(self.entries,indent=2),encoding='utf-8');temp.replace(self.path)
  return sha
