"""SDK-compatible PCT mip boundaries and independent raw-deflate restart points.

The 0xf002 central-directory extra field is observed in accepted SnowRunner PC
PAKs. Local headers intentionally have no extra field, matching SDK output.
"""
import struct,zlib

def boundaries(data):
 p=0;table=None;data_start=None;data_end=None
 while p+6<=len(data):
  tag,end=struct.unpack_from('<HI',data,p)
  if not p+6<=end<=len(data):raise ValueError('Unrecognized PCT tag boundary')
  if tag==0x107:
   if (end-p-6)%8:raise ValueError('Unrecognized PCT mip table')
   table=[struct.unpack_from('<II',data,at) for at in range(p+6,end,8)]
  if tag==0xff:data_start=p+6;data_end=end
  p=end
 if p!=len(data) or not table or data_start is None:raise ValueError('Missing or incomplete PCT streaming metadata')
 ends=[data_start]+[data_start+offset+size for offset,size in table]
 if ends!=sorted(set(ends)) or ends[-1]!=data_end or ends[-1]>len(data):raise ValueError('PCT mip boundaries are inconsistent')
 return ends

class ChunkCompressor:
 def __init__(self,ends):self.ends=list(ends);self.position=0;self.compressed=0;self.points=[];self.z=zlib.compressobj(6,zlib.DEFLATED,-15)
 def compress(self,data):
  output=[];at=0
  while at<len(data):
   stop=min(len(data),at+self.ends[0]-self.position) if self.ends else len(data)
   part=self.z.compress(data[at:stop]);self.compressed+=len(part);output.append(part);self.position+=stop-at;at=stop
   if self.ends and self.position==self.ends[0]:
    part=self.z.flush(zlib.Z_FULL_FLUSH);self.compressed+=len(part);output.append(part);self.points.append((self.position,self.compressed));self.ends.pop(0)
  return b''.join(output)
 def flush(self):
  if self.ends:raise ValueError('Truncated PCT data during packing')
  return self.z.flush(zlib.Z_FINISH)
 def extra(self):
  payload=b''.join(struct.pack('<QQ',*p) for p in self.points)
  return struct.pack('<HH',0xf002,len(payload))+payload

def write_pct(archive,path,name):
 import zipfile
 data=path.read_bytes();compressor=ChunkCompressor(boundaries(data));info=zipfile.ZipInfo(name);info.compress_type=zipfile.ZIP_DEFLATED
 with archive.open(info,'w') as stream:
  # CPython's zip writer owns headers/CRC/size accounting; only the deflater
  # changes. The portable app pins this tested Python runtime.
  stream._compressor=compressor
  stream.write(data)
 info.extra=compressor.extra()

def verify_entry(archive,info,data):
 expected=boundaries(data)
 # Large collections also have a ZIP64 field for offsets beyond 2 GiB.
 offset=0;table=None
 while offset<len(info.extra):
  if offset+4>len(info.extra):raise ValueError('Truncated ZIP extra field')
  tag,size=struct.unpack_from('<HH',info.extra,offset);offset+=4
  if offset+size>len(info.extra):raise ValueError('Truncated ZIP extra field')
  if tag==0xf002:
   if table is not None:raise ValueError('Duplicate PCT streaming table')
   table=info.extra[offset:offset+size]
  offset+=size
 if table is None or len(table)!=16*len(expected):raise ValueError('Missing/malformed PCT streaming table')
 values=struct.unpack('<'+'Q'*(2*len(expected)),table);previous_plain=previous_compressed=0
 with open(archive.filename,'rb') as f:
  f.seek(info.header_offset+26);n,x=struct.unpack('<HH',f.read(4));start=info.header_offset+30+n+x
  for want,plain,compressed in zip(expected,values[::2],values[1::2]):
   if plain!=want or not previous_compressed<compressed<=info.compress_size:raise ValueError('Invalid PCT restart offset')
   f.seek(start+previous_compressed);chunk=f.read(compressed-previous_compressed)
   if zlib.decompressobj(-15).decompress(chunk)!=data[previous_plain:plain]:raise ValueError('PCT restart point does not reconstruct its mip')
   previous_plain,previous_compressed=plain,compressed
