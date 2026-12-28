"""Read-only acquisition of the requested historical snapshot; no target-site traffic."""
import hashlib,json,tarfile,urllib.request
from pathlib import Path
SHA='cd5c3aa8f7914dc46a0a5d22cd43ee4aa83772b2'
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'node_modules/.cache/check08-followup/input'
OUT.mkdir(parents=True,exist_ok=True)
slugs={'bitdegree','busykid','cosmic-kids-yoga','bark-jr','dragonbox','hopscotch'}
from urllib.parse import urlparse
hosts=set()
def urls(value):
 if isinstance(value,dict):
  for v in value.values():yield from urls(v)
 elif isinstance(value,list):
  for v in value:yield from urls(v)
 elif isinstance(value,str) and value.startswith(('http://','https://')):yield value
for path in (OUT/'latest/kids-products/raw').glob('*/*/*/*.json'):
 for value in urls(json.loads(path.read_text())):
  host=urlparse(value).hostname
  if host and host!='r.jina.ai': hosts.add(host.removeprefix('www.'))
domains=tuple(sorted(hosts))
manifest=[]
url=f'https://codeload.github.com/kostruband-blip/creator-directory/tar.gz/{SHA}'
with urllib.request.urlopen(url,timeout=60) as response, tarfile.open(fileobj=response,mode='r|gz') as archive:
 for member in archive:
  if not member.isfile():continue
  parts=Path(member.name).parts[1:]
  rel='/'.join(parts)
  selected=(rel.startswith('latest/kids-products/raw/') and len(parts)>5 and parts[4] in slugs)
  selected|=(rel.startswith('latest/kids-products/raw-http/') and (rel.endswith('index.jsonl') or any(d in Path(rel).name for d in domains)))
  selected|=rel in ('latest/kids-products/status.json','latest/kids-products/rejected-report.json')
  if not selected:continue
  data=archive.extractfile(member).read()
  digest=hashlib.sha256(data).hexdigest()
  if rel.endswith('index.jsonl'):
   records=[json.loads(line) for line in data.decode().splitlines() if line.strip()]
   # Preserve only requested target-site rows, not unrelated model/API calls.
   records=[r for r in records if any(d in str(r.get('requested_url','')) for d in domains)]
   data=('\n'.join(json.dumps(r,ensure_ascii=False) for r in records)+'\n').encode()
  dest=OUT/rel
  dest.parent.mkdir(parents=True,exist_ok=True)
  dest.write_bytes(data)
  manifest.append({'path':rel,'source_sha256':digest,'saved_sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'filtered':rel.endswith('index.jsonl')})
(Path(__file__).parent/'input-manifest.json').write_text(json.dumps({'snapshot_sha':SHA,'files':manifest},ensure_ascii=False,indent=2)+'\n')
print('snapshot files acquired:',len(manifest))
