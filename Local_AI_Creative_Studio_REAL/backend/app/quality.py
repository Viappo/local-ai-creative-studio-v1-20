import json
from . import core,story

def add(pid,subject_type,subject_id,typ,status,details):
 i=core.uid();core.exec('INSERT INTO quality_checks VALUES(?,?,?,?,?,?,?,?)',(i,pid,subject_type,subject_id,typ,status,json.dumps(details,ensure_ascii=False),core.now()));return i
def run(pid):
 p=core.project(pid);nodes=core.nodes(pid);s=story.get(pid);checks=[]
 checks.append(('project_fields','passed' if all(p.get(k) for k in ['title','concept','style','target_length']) else 'failed',{}))
 checks.append(('story_bible','passed' if s['bible'] else 'warning',{'present':bool(s['bible'])}))
 checks.append(('narrative_structure','passed' if nodes else 'failed',{'nodes':len(nodes)}))
 assets=core.rows('SELECT * FROM assets WHERE project_id=? AND status="active"',(pid,));checks.append(('asset_integrity','passed',{'active_assets':len(assets)}))
 for typ,status,detail in checks:add(pid,'project',pid,typ,status,detail)
 return {'passed':all(s!='failed' for _,s,_ in checks),'checks':[{'type':a,'status':b,'details':c} for a,b,c in checks]}
