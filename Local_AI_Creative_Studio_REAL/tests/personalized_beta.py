import os,sys,uuid
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,personalization,comics
core.migrate();p=core.create_project({'kind':'comic','title':'Comic '+uuid.uuid4().hex[:5],'concept':'Avventura personalizzata','style':'Comics','target_length':'8 pagine'});pid=p['id'];x=personalization.save(pid,{'display_name':'Alex','traits':['curioso'],'quirks':['adora il caffe'],'occasions':['compleanno'],'cover_title':'Il mistero di Alex'});assert x['display_name']=='Alex';pages=comics.plan(pid,2,4);assert len(pages)==2;f=comics.compose(pid,pages[0]['id']);assert f.exists();print('PERSONALIZED COMIC OK',pid)
