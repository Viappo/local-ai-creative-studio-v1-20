import sys,os,uuid,json
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,story,assets,memory,pipelines,quality,exporters,worker
core.migrate();title='Beta '+uuid.uuid4().hex[:6];p=core.create_project({'kind':'book','title':title,'concept':'Mistero in una biblioteca sotterranea','style':'Noir','target_length':'20 pagine'});pid=p['id'];story.save_bible(pid,{'title':'Bible','canon_summary':'Una investigatrice cerca un archivio scomparso.','themes':['memoria'],'tone':'noir','genres':['thriller'],'rules':{'timeline':'linear'}});story.upsert_character(pid,{'name':'Ada','role':'Protagonista','description':'Investigatrice'});story.upsert_location(pid,{'name':'Archivio','description':'Biblioteca sotterranea'});assert memory.rebuild(pid)>=3;assert memory.search(pid,'Archivio');r=pipelines.start(pid);assert r['queues'];count=0
while worker.once():count+=1
assert count>=3;q=quality.run(pid);assert q['passed'];d=exporters.book(pid);assert all((core.ROOT/x['path']).exists() for x in d)
with core.conn() as c:assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok';assert not c.execute('PRAGMA foreign_key_check').fetchall()
print('BETA E2E OK',pid,'jobs',count,'deliverables',len(d))
