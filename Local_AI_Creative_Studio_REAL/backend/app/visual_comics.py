import json,time,random,urllib.request,urllib.parse,copy
from pathlib import Path
from . import core,assets,story,personalization
COMFY='http://127.0.0.1:8188'

def save_workflow(pid,name,kind,workflow,bindings):
 i=core.uid();t=core.now();core.exec('INSERT INTO visual_workflows VALUES(?,?,?,?,?,?,?,?,?)',(i,pid,name,kind,json.dumps(workflow),json.dumps(bindings),1,t,t));return core.one('SELECT * FROM visual_workflows WHERE id=?',(i,))
def workflows(pid):return core.rows('SELECT id,name,kind,enabled,bindings_json,created_at FROM visual_workflows WHERE project_id IS NULL OR project_id=? ORDER BY created_at DESC',(pid,))
def set_path(obj,path,value):
 cur=obj
 for key in path[:-1]:cur=cur[str(key)] if isinstance(cur,dict) and str(key) in cur else cur[key]
 cur[str(path[-1]) if isinstance(cur,dict) else path[-1]]=value
def build_prompt(pid,panel):
 p=core.project(pid);s=story.get(pid);pers=personalization.get(pid);bits=[p['style'],'professional comic panel',panel['prompt']]
 if pers:bits += [f"protagonist named {pers['display_name']}",'traits '+pers['traits_json'],'quirks '+pers['quirks_json']]
 for c in s['characters']:bits += [f"character {c['name']}: {c['description']}",c['visual_identity_json']]
 for l in s['locations']:bits += [f"location {l['name']}: {l['description']}"]
 return ', '.join(x for x in bits if x), 'text, watermark, logo, low quality, duplicate person, inconsistent face, malformed hands'
def upload_reference(path):
 boundary='----CreativeStudio'+core.uid().replace('-','');data=path.read_bytes();body=(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+data+f'\r\n--{boundary}--\r\n'.encode();req=urllib.request.Request(COMFY+'/upload/image',data=body,headers={'Content-Type':'multipart/form-data; boundary='+boundary});return json.loads(urllib.request.urlopen(req,timeout=60).read())
def queue(workflow):
 req=urllib.request.Request(COMFY+'/prompt',data=json.dumps({'prompt':workflow,'client_id':core.uid()}).encode(),headers={'Content-Type':'application/json'});return json.loads(urllib.request.urlopen(req,timeout=60).read())
def history(prompt_id):return json.loads(urllib.request.urlopen(COMFY+'/history/'+prompt_id,timeout=30).read())
def fetch_image(meta):
 q=urllib.parse.urlencode({'filename':meta['filename'],'subfolder':meta.get('subfolder',''),'type':meta.get('type','output')});return urllib.request.urlopen(COMFY+'/view?'+q,timeout=120).read()
def generate_panel(pid,panel_id,workflow_id,timeout=900):
 panel=core.one('SELECT p.*,g.project_id,g.id page_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE p.id=? AND g.project_id=?',(panel_id,pid));wf=core.one('SELECT * FROM visual_workflows WHERE id=? AND enabled=1',(workflow_id,));
 if not panel or not wf:raise ValueError('Pannello o workflow non valido')
 prompt,negative=build_prompt(pid,panel);seed=random.randint(1,2**31-1);graph=json.loads(wf['workflow_json']);b=json.loads(wf['bindings_json']);
 for name,value in [('prompt',prompt),('negative_prompt',negative),('seed',seed),('width',b.get('width_value',896)),('height',b.get('height_value',1152))]:
  if name in b and isinstance(b[name],list):set_path(graph,b[name],value)
 applied_controls=apply_identity_controls(pid,graph,b)
 # optional reference image binding uses first approved visual identity asset
 if 'reference_image' in b:
  vi=core.one('SELECT * FROM visual_identities WHERE project_id=? AND approved=1 ORDER BY created_at DESC LIMIT 1',(pid,));
  if vi:
   ids=json.loads(vi['reference_asset_ids_json'])
   if ids:
    a=core.one('SELECT * FROM assets WHERE id=?',(ids[0],));up=upload_reference(core.ROOT/a['path']);set_path(graph,b['reference_image'],up.get('name') or up.get('filename'))
 gid=core.uid();core.exec('INSERT INTO visual_generations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(gid,pid,panel['page_id'],panel_id,workflow_id,'queued',prompt,negative,seed,None,None,None,core.now(),None));resp=queue(graph);pr=resp.get('prompt_id')
 if not pr:raise RuntimeError('ComfyUI ha rifiutato il workflow: '+json.dumps(resp))
 core.exec('UPDATE visual_generations SET comfy_prompt_id=?,status="running" WHERE id=?',(pr,gid));start=time.time();meta=None
 while time.time()-start<timeout:
  h=history(pr);item=h.get(pr) or next(iter(h.values()),None)
  if item:
   for out in item.get('outputs',{}).values():
    if out.get('images'):meta=out['images'][0];break
   if meta:break
   if item.get('status',{}).get('completed') and not meta:raise RuntimeError('Workflow completato senza immagini')
  time.sleep(2)
 if not meta:raise TimeoutError('Timeout generazione pannello')
 data=fetch_image(meta);a=assets.ingest(pid,meta['filename'],data,'image/png','generated-local',{'engine':'ComfyUI','prompt_id':pr,'seed':seed,'workflow_id':workflow_id});core.exec('UPDATE comic_panels SET asset_id=?,status="generated",updated_at=? WHERE id=?',(a['id'],core.now(),panel_id));core.exec('UPDATE visual_generations SET status="completed",output_asset_id=?,finished_at=? WHERE id=?',(a['id'],core.now(),gid));return {'generation_id':gid,'asset':a,'prompt_id':pr,'seed':seed}
def generate_page(pid,page_id,workflow_id):
 out=[]
 for p in core.rows('SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no',(page_id,)):
  try:out.append(generate_panel(pid,p['id'],workflow_id))
  except Exception as e:out.append({'panel_id':p['id'],'error':str(e)})
 return out

def apply_identity_controls(pid,graph,bindings):
 from . import identity_control
 applied=[]
 for mode in ('ipadapter','controlnet','faceid'):
  preset=identity_control.bindings_for(pid,mode)
  cfg=bindings.get(mode)
  if not preset or not isinstance(cfg,dict):continue
  if preset.get('reference_asset_id') and isinstance(cfg.get('image'),list):
   a=core.one('SELECT * FROM assets WHERE id=?',(preset['reference_asset_id'],))
   if a:
    up=upload_reference(core.ROOT/a['path']);set_path(graph,cfg['image'],up.get('name') or up.get('filename'))
  if isinstance(cfg.get('strength'),list):set_path(graph,cfg['strength'],preset['strength'])
  settings=json.loads(preset['settings_json'])
  for key,path in cfg.get('settings',{}).items():
   if key in settings:set_path(graph,path,settings[key])
  applied.append(mode)
 return applied
