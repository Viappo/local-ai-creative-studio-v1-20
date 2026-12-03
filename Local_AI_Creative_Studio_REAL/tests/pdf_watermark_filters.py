import os,sys,uuid
from pathlib import Path
from PIL import Image,ImageChops
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,comics,comic_export,watermarks,review_notes
core.migrate();p=core.create_project({'kind':'comic','title':'PDFWM '+uuid.uuid4().hex[:4],'concept':'test','style':'comic','target_length':'1 pagina'});pid=p['id'];pg=comics.plan(pid,1,1)[0];f=core.EX/pid/'comic_page_001.jpg';f.parent.mkdir(parents=True,exist_ok=True);Image.new('RGB',(500,700),'white').save(f);watermarks.save(pid,{'name':'PDF','text_value':'REVISIONE','apply_preview':False,'apply_pdf':True,'apply_cbz':False,'position':'center','opacity':.5});x=comic_export.export_pdf(pid,150);assert (core.ROOT/x['path']).exists() and x['metadata_json'].find('150')>=0
notes=[('visual',20,'Correggere volto'),('lettering',80,'Balloon troppo piccolo'),('visual',150,'Sfondo')]
for cat,pri,text in notes:review_notes.add(pid,{'subject_type':'project','subject_id':pid,'note':text,'category':cat,'priority':pri})
a=review_notes.list_(pid,status='open',category='visual',priority_max=100);assert len(a)==1 and a[0]['note']=='Correggere volto';assert review_notes.list_(pid,query='Balloon')[0]['category']=='lettering';review_notes.resolve(a[0]['id']);assert len(review_notes.list_(pid,status='resolved',category='visual'))==1;review_notes.reopen(a[0]['id']);assert len(review_notes.list_(pid,status='open',category='visual',priority_max=100))==1;print('PDF WATERMARK FILTERS OK')
