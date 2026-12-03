import sys,os,uuid
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,assets,story
core.migrate();p=core.create_project({'kind':'book','title':'Test '+uuid.uuid4().hex[:6],'concept':'Un racconto di prova','style':'Noir','target_length':'10 pagine'});pid=p['id']
a=assets.ingest(pid,'hero.txt',b'character reference','text/plain','user-provided');assert a['sha256'];d=assets.ingest(pid,'hero.txt',b'character reference','text/plain');assert d['deduplicated']
b=story.save_bible(pid,{'title':'Bible','canon_summary':'Canon','themes':['identita'],'tone':'noir','genres':['thriller'],'rules':{'time':'linear'}});assert b['version']==1
c=story.upsert_character(pid,{'name':'Ada','role':'Protagonista','description':'Investigatrice'});assert c['name']=='Ada'
c2=story.upsert_character(pid,{'name':'Ada','role':'Protagonista','description':'Investigatrice privata'});assert c2['version']==2
l=story.upsert_location(pid,{'name':'Archivio','description':'Sotterraneo'});assert l['name']=='Archivio'
f=story.upsert_fact(pid,{'category':'timeline','key':'start','value':'notte'});assert f['fact_value']=='notte'
assert len(story.get(pid)['characters'])==1
print('ASSET/STORY OK',pid)
