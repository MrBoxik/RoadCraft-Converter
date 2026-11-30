"""Non-executing parser for RoadCraft's assignment-based BRO descriptions."""
import ast,re

class BroError(ValueError):pass
TOKEN=re.compile(r'\s+|//[^\n]*|\#[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|[A-Za-z_][\w.\-/]*|[{}\[\]=,;:]',re.S)

def loads(text):
 tokens=[];pos=0
 for m in TOKEN.finditer(text):
  if text[pos:m.start()].strip():raise BroError(f'Unrecognized BRO syntax near character {pos}')
  t=m.group();pos=m.end()
  if t.isspace() or t.startswith(('//','#','/*')):continue
  tokens.append(t)
 if text[pos:].strip():raise BroError(f'Unrecognized trailing BRO syntax at {pos}')
 i=0
 def value(depth=0):
  nonlocal i
  if depth>150 or i>=len(tokens):raise BroError('Incomplete or excessively nested BRO value')
  t=tokens[i];i+=1
  if t=='{':return mapping('}',depth+1)
  if t=='[':
   result=[]
   while i<len(tokens) and tokens[i]!=']':
    if tokens[i] in (',',';'):i+=1;continue
    result.append(value(depth+1))
   if i==len(tokens):raise BroError('Unclosed list')
   i+=1;return result
  if t.startswith('"'):return ast.literal_eval(t)
  if t in ('True','true'):return True
  if t in ('False','false'):return False
  if t in ('Null','null','None'):return None
  if re.fullmatch(r'[-+]?\d+',t):return int(t)
  try:return float(t)
  except ValueError:return t
 def mapping(end=None,depth=0):
  nonlocal i
  result={}
  while i<len(tokens) and tokens[i]!=end:
   if tokens[i] in (',',';'):i+=1;continue
   key=tokens[i];i+=1
   if key.startswith('"'):key=ast.literal_eval(key)
   if i>=len(tokens) or tokens[i]!='=':raise BroError(f'Expected assignment after {key!r}')
   i+=1;result[key]=value(depth)
  if end:
   if i==len(tokens):raise BroError('Unclosed object')
   i+=1
  return result
 return mapping()

def walk(value):
 if isinstance(value,dict):
  yield value
  for x in value.values():yield from walk(x)
 elif isinstance(value,list):
  for x in value:yield from walk(x)
