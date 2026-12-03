import os,sys,uuid,zipfile
from pathlib import Path
from PIL import Image
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,comics,comic_export,visual_comics,comic_batch
core.migrate();p=core.create_project({'kind':'comic','title':'Export '+uuid.uuid4().hex[:4],'concept':'test','style':'comic','target_length':'2 pagine'});pid=p['id'];ps=comics.plan(pid,2,2)
for pg in ps:
 f=core.EX/pid/f'comic_page_{pg["page_no"]:03}.jpg';f.parent.mkdir(parents=True,exist_ok=True);Image.new('RGB',(800,1100),(255,255,255)).save(f)
x=comic_export.export_all(pid,150);assert (core.ROOT/x['pdf']['path']).exists();cb=core.ROOT/x['cbz']['path'];assert cb.exists()
with zipfile.ZipFile(cb) as z:assert 'ComicInfo.xml' in z.namelist() and '0001.jpg' in z.namelist()
w=visual_comics.save_workflow(pid,'mock','comic_panel',{'1':{'class_type':'Mock','inputs':{}}},{});b1=comic_batch.create(pid,w['id'],{'skip_generated':False,'priority':50});b2=comic_batch.create(pid,w['id'],{'skip_generated':False,'priority':10});q=comic_batch.queue_view();ids=[x['id'] for x in q if x['id'] in (b1['id'],b2['id'])];assert ids[0]==b2['id'];comic_batch.set_priority(b1['id'],5);q=comic_batch.queue_view();ids=[x['id'] for x in q if x['id'] in (b1['id'],b2['id'])];assert ids[0]==b1['id'];print('EXPORT PRIORITY OK')
