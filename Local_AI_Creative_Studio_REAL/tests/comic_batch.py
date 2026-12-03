import os,sys,uuid
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,comics,visual_comics,comic_batch,assets
core.migrate();p=core.create_project({'kind':'comic','title':'Batch '+uuid.uuid4().hex[:4],'concept':'test','style':'comic','target_length':'2 pagine'});pid=p['id'];pages=comics.plan(pid,2,2);w=visual_comics.save_workflow(pid,'mock','comic_panel',{'1':{'class_type':'Mock','inputs':{}}},{});orig=visual_comics.generate_panel
def fake(pid,panel,wid,timeout=0):
 a=assets.ingest(pid,panel+'.png',b'png'+panel.encode(),'image/png','test');core.exec('UPDATE comic_panels SET asset_id=?,status="generated" WHERE id=?',(a['id'],panel));return {'generation_id':core.uid(),'asset':a}
visual_comics.generate_panel=fake;b=comic_batch.create(pid,w['id'],{'skip_generated':True});assert b['total_panels']==4
for _ in range(100):
 if not comic_batch.process_one():break
s=comic_batch.status(b['id']);assert s['status']=='completed' and s['completed_panels']==4;assert len(core.rows('SELECT * FROM deliverables WHERE project_id=? AND type="comic_page"',(pid,)))==2;visual_comics.generate_panel=orig;print('COMIC BATCH OK')
