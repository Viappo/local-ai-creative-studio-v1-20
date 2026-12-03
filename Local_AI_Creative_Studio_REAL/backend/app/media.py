import json,subprocess,shutil
from pathlib import Path
from . import core,integrations,exporters

def timeline(pid,kind='video',name='Master'):
 row=core.one('SELECT * FROM media_timelines WHERE project_id=? AND kind=?',(pid,kind))
 if row:return row
 i=core.uid();t=core.now();core.exec('INSERT INTO media_timelines VALUES(?,?,?,?,?,?,?,?)',(i,pid,kind,name,'draft',json.dumps({'fps':24,'resolution':'1920x1080'}),t,t));return core.one('SELECT * FROM media_timelines WHERE id=?',(i,))
def add_clip(pid,asset_id,track='video',duration=5):
 tl=timeline(pid);n=core.one('SELECT COALESCE(MAX(ordinal),0)+1 AS n FROM media_clips WHERE timeline_id=?',(tl['id'],))['n'];i=core.uid();core.exec('INSERT INTO media_clips VALUES(?,?,?,?,?,?,?,?,?)',(i,tl['id'],track,n,asset_id,0,duration,'[]','{}'));return core.one('SELECT * FROM media_clips WHERE id=?',(i,))
def render(pid):
 clips=core.rows('''SELECT c.*,a.path FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id LEFT JOIN assets a ON a.id=c.asset_id WHERE t.project_id=? AND c.track='video' ORDER BY c.ordinal''',(pid,));out=core.EX/pid;out.mkdir(parents=True,exist_ok=True)
 if not clips:raise RuntimeError('Aggiungi almeno una clip video alla timeline')
 lst=out/'concat.txt';lst.write_text('\n'.join("file '"+str((core.ROOT/c['path']).resolve()).replace("'","'\\''")+"'" for c in clips if c['path']),encoding='utf-8');f=out/'master.mp4';integrations.ffmpeg(['-y','-f','concat','-safe','0','-i',str(lst),'-c:v','libx264','-c:a','aac',str(f)]);return exporters.register(pid,'video_master','Video master',f)
