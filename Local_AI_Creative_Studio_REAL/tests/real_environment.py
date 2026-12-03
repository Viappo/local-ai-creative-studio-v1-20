import sys,os,json,urllib.request,shutil,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core
core.migrate();report={'database':{},'ollama':{},'comfyui':{},'ffmpeg':{},'godot':{}}
with core.conn() as c:report['database']={'integrity':c.execute('PRAGMA integrity_check').fetchone()[0],'foreign_keys':len(c.execute('PRAGMA foreign_key_check').fetchall())}
def get(url):
 try:return True,json.loads(urllib.request.urlopen(url,timeout=3).read())
 except Exception as e:return False,str(e)
ok,x=get('http://127.0.0.1:11434/api/tags');report['ollama']={'online':ok,'detail':x}
ok,x=get('http://127.0.0.1:8188/system_stats');report['comfyui']={'online':ok,'detail':x if ok else str(x)}
for name in ('ffmpeg','godot'):
 exe=shutil.which(name) or (shutil.which('godot4') if name=='godot' else None);report[name]={'available':bool(exe),'path':exe}
print(json.dumps(report,ensure_ascii=False,indent=2,default=str));Path('workspace/logs/real_environment.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
assert report['database']['integrity']=='ok' and report['database']['foreign_keys']==0
