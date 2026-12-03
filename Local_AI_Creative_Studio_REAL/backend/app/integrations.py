from pathlib import Path
import json,urllib.request,urllib.error,subprocess,shutil,time
from . import core

def comfy_submit(workflow):
 data=json.dumps({'prompt':workflow}).encode();req=urllib.request.Request('http://127.0.0.1:8188/prompt',data=data,headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=10) as r:return json.loads(r.read())
def comfy_history(prompt_id):
 with urllib.request.urlopen('http://127.0.0.1:8188/history/'+prompt_id,timeout=10) as r:return json.loads(r.read())
def ffmpeg(args):
 exe=shutil.which('ffmpeg')
 if not exe:raise RuntimeError('FFmpeg non disponibile')
 p=subprocess.run([exe,*args],capture_output=True,text=True)
 if p.returncode:raise RuntimeError(p.stderr[-3000:])
 return p.stdout
def godot_exe():return shutil.which('godot') or shutil.which('godot4')
def godot_check(project_dir):
 exe=godot_exe()
 if not exe:return {'ok':False,'error':'Godot non disponibile'}
 p=subprocess.run([exe,'--headless','--path',str(project_dir),'--quit-after','2'],capture_output=True,text=True,timeout=60)
 return {'ok':p.returncode==0,'stdout':p.stdout[-2000:],'stderr':p.stderr[-2000:]}
