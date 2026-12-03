from pathlib import Path
import sqlite3,json,uuid,datetime,hashlib,zipfile,shutil,subprocess,urllib.request
ROOT=Path(__file__).resolve().parents[2]; DB=ROOT/'workspace'/'studio.db'; MIG=ROOT/'database'/'migrations'; AS=ROOT/'workspace'/'assets'; BK=ROOT/'workspace'/'backups'; EX=ROOT/'workspace'/'exports'
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def uid():return str(uuid.uuid4())
def conn():
 c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA journal_mode=WAL');return c
def migrate():
 DB.parent.mkdir(parents=True,exist_ok=True)
 with conn() as c:
  c.execute('CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY,name TEXT NOT NULL,applied_at TEXT NOT NULL)')
  applied={r[0] for r in c.execute('SELECT version FROM schema_migrations').fetchall()}
  for f in sorted(MIG.glob('*.sql')):
   try: version=int(f.name.split('_',1)[0])
   except ValueError: continue
   if version in applied: continue
   c.executescript(f.read_text(encoding='utf-8'));applied.add(version)
def rows(sql,p=()):
 with conn() as c:return [dict(x) for x in c.execute(sql,p).fetchall()]
def one(sql,p=()):
 r=rows(sql,p);return r[0] if r else None
def exec(sql,p=()):
 with conn() as c:c.execute(sql,p);c.commit()
def audit(pid,event,details={}):exec('INSERT INTO audit_events VALUES(?,?,?,?,?)',(uid(),pid,event,json.dumps(details,ensure_ascii=False),now()))
def create_project(x):
 i=uid();t=now();exec('INSERT INTO projects VALUES(?,?,?,?,?,?,?,?,?,?)',(i,x['kind'],x['title'],x['concept'],x['style'],x['target_length'],'draft',1,t,t));seed_structure(i,x['kind'],x['concept']);audit(i,'project.created',x);return project(i)
def project(i):return one('SELECT * FROM projects WHERE id=?',(i,))
def projects():return rows('SELECT * FROM projects ORDER BY updated_at DESC')
def seed_structure(pid,kind,concept):
 spec={'book':[('part',3),('chapter',12)],'comic':[('chapter',4),('page',40)],'film':[('sequence',8),('scene',24)],'animation':[('sequence',8),('scene',24)],'music':[('part',5),('scene',8)],'audio':[('part',5),('scene',8)],'videogame':[('level',6),('quest',12)]}[kind]
 parent=None
 for typ,n in spec:
  first=None
  for k in range(1,n+1):
   i=uid();exec('INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)',(i,pid,parent,typ,k,f'{typ.title()} {k}','draft',json.dumps({'brief':concept}),now(),now()));first=first or i
  parent=first
def nodes(pid):return rows('SELECT * FROM narrative_nodes WHERE project_id=? ORDER BY parent_id,ordinal',(pid,))
def health():
 migrate();out={'database':{'ok':True,'path':str(DB)},'ollama':{'ok':False},'comfyui':{'ok':False},'ffmpeg':{'ok':shutil.which('ffmpeg') is not None},'godot':{'ok':shutil.which('godot') is not None or shutil.which('godot4') is not None}}
 for name,url in [('ollama','http://127.0.0.1:11434/api/tags'),('comfyui','http://127.0.0.1:8188/system_stats')]:
  try:
   with urllib.request.urlopen(url,timeout=1) as r:out[name]={'ok':200<=r.status<300}
  except Exception as e:out[name]={'ok':False,'error':str(e)}
 return out
def backup(pid=None,kind='manual'):
 BK.mkdir(parents=True,exist_ok=True);stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S');dst=BK/f'{stamp}_{pid or "workspace"}.db'
 src=conn();tar=sqlite3.connect(dst);src.backup(tar);tar.close();src.close();h=hashlib.sha256(dst.read_bytes()).hexdigest();exec('INSERT INTO backup_runs VALUES(?,?,?,?,?,?,?)',(uid(),pid,kind,str(dst.relative_to(ROOT)),'completed',h,now()));return {'path':str(dst),'sha256':h}
def enqueue(pid,q,typ,payload):
 i=uid();exec('INSERT INTO jobs(id,project_id,queue,type,payload_json,created_at) VALUES(?,?,?,?,?,?)',(i,pid,q,typ,json.dumps(payload,ensure_ascii=False),now()));return one('SELECT * FROM jobs WHERE id=?',(i,))
def jobs():return rows('SELECT * FROM jobs ORDER BY created_at DESC LIMIT 200')
def change(pid,text,plan):
 i=uid();exec('INSERT INTO change_sets VALUES(?,?,?,?,?,?,?)',(i,pid,text,'proposed',json.dumps(plan,ensure_ascii=False),now(),None));return one('SELECT * FROM change_sets WHERE id=?',(i,))
def apply_change(cid):
 c=one('SELECT * FROM change_sets WHERE id=?',(cid,));plan=json.loads(c['plan_json']);pid=c['project_id'];backup(pid,'pre_change')
 for op in plan.get('operations',[]):
  if op['action']=='remove':exec('UPDATE narrative_nodes SET status="stale",updated_at=? WHERE id=? AND project_id=?',(now(),op['target'],pid))
  elif op['action']=='update':exec('UPDATE narrative_nodes SET content_json=?,updated_at=? WHERE id=? AND project_id=?',(json.dumps(op.get('content',{}),ensure_ascii=False),now(),op['target'],pid))
  elif op['action']=='add':exec('INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)',(uid(),pid,None,op.get('type','scene'),999,op.get('title','Nuovo elemento'),'draft',json.dumps(op.get('content',{})),now(),now()))
 exec('UPDATE change_sets SET status="applied",applied_at=? WHERE id=?',(now(),cid));exec('UPDATE projects SET version=version+1,updated_at=? WHERE id=?',(now(),pid));audit(pid,'change.applied',{'change_set':cid});return project(pid)
