from fastapi import FastAPI,HTTPException,UploadFile,File,Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from . import core,ai,assets,story
core.migrate();app=FastAPI(title='Local AI Creative Studio',version='0.2-assets-story');app.mount('/static',StaticFiles(directory=str(core.ROOT/'backend'/'static')),name='static')
class NewProject(BaseModel):kind:str;title:str;concept:str;style:str;target_length:str
class Revision(BaseModel):text:str
class Bible(BaseModel):title:str='Story Bible';canon_summary:str='';themes:list[str]=[];tone:str='';genres:list[str]=[];rules:dict={}
class Character(BaseModel):id:str|None=None;name:str;role:str='';description:str='';personality:dict={};motivation:str='';visual_identity:dict={};continuity_rules:list[str]=[]
class Location(BaseModel):id:str|None=None;name:str;description:str='';visual_rules:dict={};continuity_rules:list[str]=[]
class Fact(BaseModel):id:str|None=None;category:str;key:str;value:str;source_type:str|None=None;source_id:str|None=None
@app.get('/')
def home():return FileResponse(core.ROOT/'backend'/'static'/'index.html')
@app.get('/api/health')
def health():return core.health()
@app.get('/api/projects')
def projects():return core.projects()
@app.post('/api/projects')
def create(x:NewProject):return core.create_project(x.model_dump())
@app.get('/api/projects/{pid}')
def project(pid:str):
 p=core.project(pid)
 if not p:raise HTTPException(404)
 return {'project':p,'nodes':core.nodes(pid)}
@app.post('/api/projects/{pid}/plan')
async def plan(pid:str):
 p=core.project(pid);plan=await ai.production_plan(p)
 for d in plan['deliverables']:core.enqueue(pid,d['queue'],d['type'],d)
 return plan
@app.post('/api/projects/{pid}/revision')
async def revise(pid:str,x:Revision):return core.change(pid,x.text,await ai.make_change(core.project(pid),core.nodes(pid),x.text))
@app.post('/api/change-sets/{cid}/apply')
def apply(cid:str):return core.apply_change(cid)
@app.get('/api/jobs')
def jobs():return core.jobs()
@app.post('/api/projects/{pid}/backup')
def backup(pid:str):return core.backup(pid)
@app.get('/api/projects/{pid}/assets')
def asset_list(pid:str,type:str|None=None):return assets.listing(pid,type)
@app.post('/api/projects/{pid}/assets')
async def asset_upload(pid:str,files:list[UploadFile]=File(...),license_name:str=Form('user-provided')):
 out=[]
 for f in files:out.append(assets.ingest(pid,f.filename or 'file.bin',await f.read(),f.content_type,license_name))
 return out
@app.get('/api/assets/{aid}/download')
def asset_download(aid:str):
 a=core.one('SELECT * FROM assets WHERE id=?',(aid,))
 if not a:raise HTTPException(404)
 return FileResponse(core.ROOT/a['path'],filename=a['name'])
@app.delete('/api/assets/{aid}')
def asset_delete(aid:str):return {'ok':assets.remove(aid)}
@app.get('/api/projects/{pid}/story-bible')
def story_get(pid:str):return story.get(pid)
@app.post('/api/projects/{pid}/story-bible')
def story_save(pid:str,x:Bible):return story.save_bible(pid,x.model_dump())
@app.post('/api/projects/{pid}/characters')
def character_save(pid:str,x:Character):return story.upsert_character(pid,x.model_dump())
@app.post('/api/projects/{pid}/locations')
def location_save(pid:str,x:Location):return story.upsert_location(pid,x.model_dump())
@app.post('/api/projects/{pid}/facts')
def fact_save(pid:str,x:Fact):return story.upsert_fact(pid,x.model_dump())

from . import memory,pipelines,quality,exporters,integrations
@app.post('/api/projects/{pid}/memory/rebuild')
def memory_rebuild(pid:str):return {'chunks':memory.rebuild(pid)}
@app.get('/api/projects/{pid}/memory/search')
def memory_search(pid:str,q:str):return memory.search(pid,q)
@app.post('/api/projects/{pid}/pipeline/start')
def pipeline_start(pid:str):return pipelines.start(pid)
@app.get('/api/projects/{pid}/pipeline')
def pipeline_status(pid:str):return pipelines.status(pid)
@app.post('/api/projects/{pid}/quality')
def quality_run(pid:str):return quality.run(pid)
@app.post('/api/projects/{pid}/finalize')
def finalize(pid:str):return pipelines.finalize(pid)
@app.get('/api/deliverables/{did}/download')
def download_deliverable(did:str):
 d=core.one('SELECT * FROM deliverables WHERE id=?',(did,))
 if not d or not d['path']:raise HTTPException(404)
 return FileResponse(core.ROOT/d['path'],filename=(core.ROOT/d['path']).name)
@app.get('/api/projects/{pid}/godot/check')
def godot_check(pid:str):return integrations.godot_check(core.EX/pid/'godot_project')

from . import personalization,comics,media
class Personalization(BaseModel):
 id:str|None=None;display_name:str;traits:list[str]=[];quirks:list[str]=[];occasions:list[str]=[];relationship_notes:str='';cover_title:str|None=None;cover_subtitle:str|None=None;cover_style:str='bookstore'
class VisualIdentity(BaseModel):
 id:str|None=None;character_id:str|None=None;name:str;reference_asset_ids:list[str]=[];identity_prompt:str='';negative_prompt:str='';wardrobe:list= [];palette:list=[];approved:bool=False
class ComicPlan(BaseModel):pages:int=8;panels_per_page:int=4
class Clip(BaseModel):asset_id:str;track:str='video';duration:float=5
@app.get('/api/projects/{pid}/personalization')
def get_personalization(pid:str):return personalization.get(pid)
@app.post('/api/projects/{pid}/personalization')
def save_personalization(pid:str,x:Personalization):return personalization.save(pid,x.model_dump())
@app.post('/api/projects/{pid}/visual-identities')
def save_visual(pid:str,x:VisualIdentity):return personalization.visual_identity(pid,x.model_dump())
@app.post('/api/projects/{pid}/comic/plan')
def comic_plan(pid:str,x:ComicPlan):return comics.plan(pid,x.pages,x.panels_per_page)
@app.get('/api/projects/{pid}/comic/pages')
def comic_pages(pid:str):return comics.pages(pid)
@app.post('/api/projects/{pid}/comic/pages/{page_id}/compose')
def comic_compose(pid:str,page_id:str):
 f=comics.compose(pid,page_id);return {'path':str(f.relative_to(core.ROOT))}
@app.post('/api/projects/{pid}/timeline/clips')
def add_clip(pid:str,x:Clip):return media.add_clip(pid,x.asset_id,x.track,x.duration)
@app.post('/api/projects/{pid}/timeline/render')
def render_timeline(pid:str):return media.render(pid)

from . import visual_comics
class WorkflowIn(BaseModel):name:str;kind:str='comic_panel';workflow:dict;bindings:dict
class VisualRequest(BaseModel):workflow_id:str;timeout:int=900
@app.post('/api/projects/{pid}/visual-workflows')
def add_visual_workflow(pid:str,x:WorkflowIn):return visual_comics.save_workflow(pid,x.name,x.kind,x.workflow,x.bindings)
@app.get('/api/projects/{pid}/visual-workflows')
def list_visual_workflows(pid:str):return visual_comics.workflows(pid)
@app.post('/api/projects/{pid}/comic/panels/{panel_id}/generate')
def generate_panel(pid:str,panel_id:str,x:VisualRequest):return visual_comics.generate_panel(pid,panel_id,x.workflow_id,x.timeout)
@app.post('/api/projects/{pid}/comic/pages/{page_id}/generate')
def generate_page(pid:str,page_id:str,x:VisualRequest):return visual_comics.generate_page(pid,page_id,x.workflow_id)

from . import identity_control
class IdentityPreset(BaseModel):name:str;mode:str;reference_asset_id:str|None=None;strength:float=.8;settings:dict={}
@app.post('/api/projects/{pid}/identity-presets')
def identity_save(pid:str,x:IdentityPreset):return identity_control.save(pid,x.model_dump())
@app.get('/api/projects/{pid}/identity-presets')
def identity_list(pid:str):return identity_control.list_(pid)
@app.get('/api/visual-workflows/{wid}/validate')
def workflow_validate(wid:str):return identity_control.validate_workflow(wid)

from . import board_editor
class LayoutIn(BaseModel):layout:dict
class PanelEdit(BaseModel):prompt:str|None=None;caption:str|None=None;dialogue:list|None=None;asset_id:str|None=None
class BoardElement(BaseModel):id:str|None=None;panel_id:str|None=None;element_type:str;content:str='';x:float;y:float;width:float;height:float;z_index:int=10;style:dict={}
@app.get('/api/projects/{pid}/comic/pages/{page_id}/editor')
def board_get(pid:str,page_id:str):
 x=board_editor.get(pid,page_id)
 if not x:raise HTTPException(404)
 return x
@app.put('/api/projects/{pid}/comic/pages/{page_id}/layout')
def board_layout(pid:str,page_id:str,x:LayoutIn):return board_editor.save_layout(pid,page_id,x.layout)
@app.put('/api/projects/{pid}/comic/panels/{panel_id}')
def board_panel(pid:str,panel_id:str,x:PanelEdit):return board_editor.save_panel(pid,panel_id,x.model_dump(exclude_none=True))
@app.post('/api/projects/{pid}/comic/pages/{page_id}/elements')
def board_element(pid:str,page_id:str,x:BoardElement):return board_editor.element(pid,page_id,x.model_dump())
@app.delete('/api/projects/{pid}/comic/elements/{element_id}')
def board_element_delete(pid:str,element_id:str):return {'ok':board_editor.delete_element(pid,element_id)}
@app.get('/api/projects/{pid}/comic/pages/{page_id}/revisions')
def board_revisions(pid:str,page_id:str):return board_editor.revisions(page_id)
@app.post('/api/projects/{pid}/comic/pages/{page_id}/revisions/{rid}/restore')
def board_restore(pid:str,page_id:str,rid:str):return board_editor.restore(pid,page_id,rid)

from . import comic_batch
class ComicBatchIn(BaseModel):workflow_id:str;skip_generated:bool=True;timeout:int=900;priority:int=100
@app.post('/api/projects/{pid}/comic/batches')
def batch_create(pid:str,x:ComicBatchIn):return comic_batch.create(pid,x.workflow_id,x.model_dump(exclude={'workflow_id'}))
@app.get('/api/projects/{pid}/comic/batches')
def batch_list(pid:str):return comic_batch.list_(pid)
@app.get('/api/comic/batches/{bid}')
def batch_status(bid:str):return comic_batch.status(bid)
@app.post('/api/comic/batches/{bid}/pause')
def batch_pause(bid:str):return comic_batch.pause(bid)
@app.post('/api/comic/batches/{bid}/resume')
def batch_resume(bid:str):return comic_batch.resume(bid)
@app.post('/api/comic/batches/{bid}/cancel')
def batch_cancel(bid:str):return comic_batch.cancel(bid)
@app.post('/api/comic/batches/{bid}/retry-failed')
def batch_retry(bid:str):return comic_batch.retry_failed(bid)

from . import comic_export
class PriorityIn(BaseModel):priority:int
class ComicExportIn(BaseModel):dpi:int=150
@app.put('/api/comic/batches/{bid}/priority')
def batch_priority(bid:str,x:PriorityIn):return comic_batch.set_priority(bid,x.priority)
@app.put('/api/comic/batches/{bid}/items/{item_id}/priority')
def batch_item_priority(bid:str,item_id:str,x:PriorityIn):return comic_batch.set_item_priority(bid,item_id,x.priority)
@app.get('/api/comic/queue')
def comic_queue():return comic_batch.queue_view()
@app.post('/api/projects/{pid}/comic/export')
def export_comic(pid:str,x:ComicExportIn):return comic_export.export_all(pid,x.dpi)

from . import watermarks,review_notes
class WatermarkIn(BaseModel):id:str|None=None;name:str;enabled:bool=True;text_value:str='';image_asset_id:str|None=None;position:str='bottom-right';opacity:float=.35;scale:float=.16;margin:int=30;font_size:int=34;color:str='#FFFFFF';apply_preview:bool=True;apply_pdf:bool=False;apply_cbz:bool=False
class ReviewNoteIn(BaseModel):subject_type:str;subject_id:str;author:str='Stefano Viappiani';note:str;priority:int=100;category:str='general';page_id:str|None=None;panel_id:str|None=None
@app.post('/api/projects/{pid}/watermarks')
def watermark_save(pid:str,x:WatermarkIn):return watermarks.save(pid,x.model_dump())
@app.get('/api/projects/{pid}/watermarks')
def watermark_list(pid:str):return watermarks.list_(pid)
@app.post('/api/projects/{pid}/review-notes')
def review_note_add(pid:str,x:ReviewNoteIn):return review_notes.add(pid,x.model_dump())
@app.get('/api/projects/{pid}/review-notes')
def review_note_list(pid:str,subject_type:str|None=None,subject_id:str|None=None,status:str|None=None,category:str|None=None,priority_max:int|None=None,page_id:str|None=None,panel_id:str|None=None,author:str|None=None,q:str|None=None):return review_notes.list_(pid,subject_type,subject_id,status,category,priority_max,page_id,panel_id,author,q)
@app.post('/api/review-notes/{nid}/resolve')
def review_note_resolve(nid:str):return review_notes.resolve(nid)

@app.post('/api/review-notes/{nid}/reopen')
def review_note_reopen(nid:str):return review_notes.reopen(nid)

from . import advanced_memory,agent_orchestrator
class ChatIn(BaseModel):text:str
class AgentActionIn(BaseModel):action_id:str
class StoryObjectIn(BaseModel):id:str|None=None;name:str;description:str='';properties:dict={};continuity_rules:list[str]=[]
class RelationshipIn(BaseModel):source_type:str;source_id:str;target_type:str;target_id:str;relation:str;description:str=''
class TimelineIn(BaseModel):ordinal:int;title:str;description:str='';time_label:str='';participants:list[str]=[];location_id:str|None=None
class TagIn(BaseModel):tag:str
class CollectionIn(BaseModel):name:str;description:str=''
@app.post('/api/projects/{pid}/memory/vectorize')
def vectorize(pid:str):return advanced_memory.vectorize(pid)
@app.get('/api/projects/{pid}/memory/hybrid')
def hybrid(pid:str,q:str,limit:int=12):return advanced_memory.hybrid(pid,q,limit)
@app.get('/api/projects/{pid}/memory/conflicts')
def memory_conflicts(pid:str):return advanced_memory.conflicts(pid)
@app.get('/api/agents')
def agent_list():return agent_orchestrator.agents()
@app.post('/api/projects/{pid}/chat/sessions')
def chat_session(pid:str):return agent_orchestrator.session(pid)
@app.get('/api/projects/{pid}/chat/sessions')
def chat_sessions(pid:str):return agent_orchestrator.sessions(pid)
@app.get('/api/chat/sessions/{sid}/messages')
def chat_messages(sid:str):return agent_orchestrator.messages(sid)
@app.post('/api/projects/{pid}/chat/sessions/{sid}/messages')
async def chat_send(pid:str,sid:str,x:ChatIn):return await agent_orchestrator.chat(pid,sid,x.text)
@app.post('/api/agent-actions/{aid}/execute')
def action_execute(aid:str):return agent_orchestrator.execute(aid)
@app.post('/api/assets/{aid}/tags')
def asset_tag(aid:str,x:TagIn):assets.tag(aid,x.tag);return {'ok':True}
@app.delete('/api/assets/{aid}/tags/{tag}')
def asset_untag(aid:str,tag:str):assets.untag(aid,tag);return {'ok':True}
@app.get('/api/projects/{pid}/assets/search')
def asset_search(pid:str,q:str|None=None,type:str|None=None,tag:str|None=None):return assets.search(pid,q,type,tag)
@app.post('/api/projects/{pid}/asset-collections')
def asset_collection(pid:str,x:CollectionIn):return assets.collection(pid,x.name,x.description)
@app.get('/api/projects/{pid}/story-advanced')
def story_advanced(pid:str):return story.advanced(pid)
@app.post('/api/projects/{pid}/story-objects')
def story_object(pid:str,x:StoryObjectIn):return story.object_upsert(pid,x.model_dump())
@app.post('/api/projects/{pid}/story-relationships')
def story_relationship(pid:str,x:RelationshipIn):return story.relationship(pid,x.model_dump())
@app.post('/api/projects/{pid}/story-timeline')
def story_timeline(pid:str,x:TimelineIn):return story.timeline(pid,x.model_dump())

class AgentConfigIn(BaseModel):enabled:bool=True;auto_execute:bool=False;permissions:dict={}
class CollectionItemIn(BaseModel):asset_id:str;ordinal:int=0
class LineageIn(BaseModel):parent_asset_id:str;child_asset_id:str;relation:str='derived'
@app.get('/api/projects/{pid}/memory/stats')
def memory_stats(pid:str):return advanced_memory.stats(pid)
@app.put('/api/agents/{aid}')
def agent_config(aid:str,x:AgentConfigIn):
 core.exec('UPDATE agent_definitions SET enabled=?,auto_execute=?,permission_json=?,updated_at=? WHERE id=?',(int(x.enabled),int(x.auto_execute),__import__('json').dumps(x.permissions),core.now(),aid));return core.one('SELECT * FROM agent_definitions WHERE id=?',(aid,))
@app.get('/api/projects/{pid}/asset-tags')
def asset_tags(pid:str):return assets.tags(pid)
@app.get('/api/projects/{pid}/asset-collections')
def asset_collections(pid:str):return assets.collections(pid)
@app.post('/api/asset-collections/{cid}/items')
def asset_collection_item(cid:str,x:CollectionItemIn):assets.add_collection(cid,x.asset_id,x.ordinal);return {'ok':True}
@app.get('/api/asset-collections/{cid}/items')
def asset_collection_items(cid:str):return assets.collection_items(cid)
@app.get('/api/assets/{aid}/lineage')
def asset_lineage_get(aid:str):return assets.lineage_for(aid)
@app.post('/api/projects/{pid}/asset-lineage')
def asset_lineage_post(pid:str,x:LineageIn):return {'id':assets.lineage(pid,x.parent_asset_id,x.child_asset_id,x.relation)}
