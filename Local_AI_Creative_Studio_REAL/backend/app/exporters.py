from pathlib import Path
import json,html,zipfile,shutil
from . import core,story,quality

def register(pid,typ,title,path,meta=None):
 i=core.uid();t=core.now();core.exec('INSERT INTO deliverables VALUES(?,?,?,?,?,?,?,?,?,?)',(i,pid,typ,title,'ready',str(path.relative_to(core.ROOT)),1,json.dumps(meta or {},ensure_ascii=False),t,t));return core.one('SELECT * FROM deliverables WHERE id=?',(i,))
def book(pid):
 from docx import Document
 from reportlab.lib.pagesizes import A4
 from reportlab.pdfgen.canvas import Canvas
 p=core.project(pid);s=story.get(pid);nodes=core.nodes(pid);out=core.EX/pid;out.mkdir(parents=True,exist_ok=True)
 doc=Document();doc.core_properties.author='Stefano Viappiani';doc.add_heading(p['title'],0);doc.add_paragraph(p['concept'])
 if s['bible']:doc.add_heading('Story Bible',1);doc.add_paragraph(s['bible']['canon_summary'])
 for n in nodes:doc.add_heading(n['title'],1 if n['type'] in ('part','chapter') else 2);c=json.loads(n['content_json']);doc.add_paragraph(c.get('text') or c.get('brief') or '')
 dx=out/(p['title'].replace('/','_')+'.docx');doc.save(dx)
 pdf=out/(p['title'].replace('/','_')+'.pdf');c=Canvas(str(pdf),pagesize=A4);w,h=A4;y=h-60;c.setFont('Helvetica-Bold',18);c.drawString(50,y,p['title'][:70]);y-=35;c.setFont('Helvetica',10)
 for line in (p['concept']+'\n'+('\n'.join(n['title'] for n in nodes))).splitlines():
  if y<50:c.showPage();y=h-60;c.setFont('Helvetica',10)
  c.drawString(50,y,line[:100]);y-=14
 c.save();return [register(pid,'book_docx','DOCX',dx),register(pid,'book_pdf','PDF',pdf)]
def comic(pid):
 p=core.project(pid);assets=core.rows('SELECT * FROM assets WHERE project_id=? AND status="active" AND type="image" ORDER BY created_at',(pid,));out=core.EX/pid;out.mkdir(parents=True,exist_ok=True);f=out/'comic_preview.html';cards=''.join(f'<figure><img src="../../{html.escape(a["path"])}"><figcaption>{html.escape(a["name"])}</figcaption></figure>' for a in assets);f.write_text(f'<html><style>body{{background:#111;color:#fff;font-family:sans-serif}}main{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}figure{{margin:0}}img{{width:100%;max-height:600px;object-fit:cover}}</style><h1>{html.escape(p["title"])}</h1><main>{cards}</main></html>',encoding='utf-8');return [register(pid,'comic_html','Comic preview',f,{'panels':len(assets)})]
def game(pid):
 p=core.project(pid);d=core.EX/pid/'godot_project';d.mkdir(parents=True,exist_ok=True);(d/'project.godot').write_text('[application]\nconfig/name="'+p['title'].replace('"','')+'"\nrun/main_scene="res://main.tscn"\n[display]\nwindow/size/viewport_width=1280\nwindow/size/viewport_height=720\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n',encoding='utf-8');(d/'main.tscn').write_text('[gd_scene load_steps=2 format=3]\n\n[ext_resource path="res://main.gd" type="Script" id="1"]\n\n[node name="Main" type="Node2D"]\nscript = ExtResource("1")\n',encoding='utf-8');(d/'main.gd').write_text('extends Node2D\nfunc _ready():\n    print("Creative Studio beta project ready")\n',encoding='utf-8');z=core.EX/pid/'godot_project.zip';
 with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as a:
  for f in d.rglob('*'):
   if f.is_file():a.write(f,f.relative_to(d))
 return [register(pid,'godot_project','Godot project',z)]
def generic(pid):
 p=core.project(pid);out=core.EX/pid;out.mkdir(parents=True,exist_ok=True);f=out/(p['kind']+'_production_manifest.json');f.write_text(json.dumps({'project':p,'nodes':core.nodes(pid),'assets':core.rows('SELECT * FROM assets WHERE project_id=?',(pid,))},ensure_ascii=False,indent=2),encoding='utf-8');return [register(pid,p['kind']+'_manifest','Production manifest',f)]
def run(pid):
 p=core.project(pid);q=quality.run(pid)
 if not q['passed']:raise RuntimeError('Quality gate bloccante non superato')
 if p['kind']=='book':return book(pid)
 if p['kind']=='comic':return comic(pid)
 if p['kind']=='videogame':return game(pid)
 return generic(pid)
