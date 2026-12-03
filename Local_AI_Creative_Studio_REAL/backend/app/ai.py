import json,httpx,os
OLLAMA=os.getenv('OLLAMA_URL','http://127.0.0.1:11434');MODEL=os.getenv('OLLAMA_MODEL','qwen3:8b')
async def structured(system,user,schema):
 async with httpx.AsyncClient(timeout=600) as c:
  r=await c.post(OLLAMA+'/api/chat',json={'model':MODEL,'stream':False,'format':schema,'messages':[{'role':'system','content':system},{'role':'user','content':user}]});r.raise_for_status();return json.loads(r.json()['message']['content'])
async def make_change(project,nodes,text):
 schema={'type':'object','properties':{'summary':{'type':'string'},'operations':{'type':'array','items':{'type':'object','properties':{'action':{'type':'string','enum':['add','update','remove']},'target':{'type':'string'},'type':{'type':'string'},'title':{'type':'string'},'content':{'type':'object'}},'required':['action','target']}}},'required':['summary','operations']}
 return await structured('Sei Revision Planner. Trasforma soltanto la modifica richiesta in operazioni strutturate.','Progetto: '+json.dumps(project,ensure_ascii=False)+'\nStruttura: '+json.dumps(nodes,ensure_ascii=False)+'\nRichiesta: '+text,schema)
async def production_plan(project):
 schema={'type':'object','properties':{'summary':{'type':'string'},'deliverables':{'type':'array','items':{'type':'object','properties':{'name':{'type':'string'},'queue':{'type':'string','enum':['text-high','image-gpu','video-gpu','audio-gpu','render-cpu','export','quality-control']},'type':{'type':'string'}},'required':['name','queue','type']}}},'required':['summary','deliverables']}
 return await structured('Sei Production Manager. Crea un piano professionale coerente col tipo di progetto.','Progetto: '+json.dumps(project,ensure_ascii=False),schema)
