import os,sys,uuid
from pathlib import Path
from PIL import Image
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,watermarks,review_notes
core.migrate();p=core.create_project({'kind':'comic','title':'WM '+uuid.uuid4().hex[:4],'concept':'test','style':'comic','target_length':'1 pagina'});pid=p['id'];w=watermarks.save(pid,{'name':'Review','text_value':'BOZZA','position':'bottom-right','opacity':.4,'apply_preview':True,'apply_pdf':True,'apply_cbz':False});assert w['apply_pdf']==1;src=core.EX/pid/'wm_source.jpg';src.parent.mkdir(parents=True,exist_ok=True);Image.new('RGB',(500,700),'navy').save(src);out=core.EX/pid/'wm_result.jpg';watermarks.apply(src,w,out);assert out.exists() and out.stat().st_size>0;n=review_notes.add(pid,{'subject_type':'project','subject_id':pid,'note':'Controllare lettering'});assert n['status']=='open';assert review_notes.resolve(n['id'])['status']=='resolved';print('WATERMARK REVIEW OK')
