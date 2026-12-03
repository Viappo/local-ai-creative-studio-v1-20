import os,sys,uuid,json
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,identity_control,visual_comics,assets
core.migrate();p=core.create_project({'kind':'comic','title':'Identity '+uuid.uuid4().hex[:4],'concept':'test','style':'comic','target_length':'1 pagina'});pid=p['id'];a=assets.ingest(pid,'ref.png',b'fakepng','image/png');
for mode in ('ipadapter','controlnet','faceid'):assert identity_control.save(pid,{'name':mode,'mode':mode,'reference_asset_id':a['id'],'strength':.75})['mode']==mode
wf={'1':{'class_type':'IPAdapterApply','inputs':{}},'2':{'class_type':'ControlNetApplyAdvanced','inputs':{}},'3':{'class_type':'InstantIDFaceAnalysis','inputs':{}}};w=visual_comics.save_workflow(pid,'identity-test','comic_panel',wf,{});v=identity_control.validate_workflow(w['id']);assert all(x['available'] for x in v['modes']);print('IDENTITY MODES OK')
