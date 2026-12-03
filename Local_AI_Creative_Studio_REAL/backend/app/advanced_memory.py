import json,math,urllib.request,urllib.error,os
from . import core,memory
OLLAMA=os.getenv('OLLAMA_URL','http://127.0.0.1:11434');MODEL=os.getenv('OLLAMA_EMBED_MODEL','embeddinggemma')
def embed(texts,model=MODEL):
 req=urllib.request.Request(OLLAMA+'/api/embed',data=json.dumps({'model':model,'input':texts}).encode(),headers={'Content-Type':'application/json'});r=json.loads(urllib.request.urlopen(req,timeout=120).read());return r['embeddings']
def vectorize(pid,model=MODEL):
 rows=core.rows('SELECT * FROM memory_chunks WHERE project_id=? ORDER BY created_at',(pid,));done=0
 if not rows:return {'embedded':0,'model':model}
 vecs=embed([x['content'] for x in rows],model)
 for x,v in zip(rows,vecs):core.exec('INSERT OR REPLACE INTO memory_embeddings VALUES(?,?,?,?,?)',(x['id'],model,len(v),json.dumps(v),core.now()));done+=1
 return {'embedded':done,'model':model}
def cosine(a,b):return sum(x*y for x,y in zip(a,b))/(math.sqrt(sum(x*x for x in a))*math.sqrt(sum(y*y for y in b)) or 1)
def hybrid(pid,query,limit=12,semantic_weight=.7):
 lexical=memory.search(pid,query,max(limit*3,20));lex={x['id']:1-(i/max(1,len(lexical))) for i,x in enumerate(lexical)}
 semantic={}
 try:
  qv=embed([query])[0]
  for x in core.rows('SELECT m.*,e.vector_json FROM memory_chunks m JOIN memory_embeddings e ON e.chunk_id=m.id WHERE m.project_id=?',(pid,)):semantic[x['id']]=cosine(qv,json.loads(x['vector_json']))
 except Exception:pass
 ids=set(lex)|set(semantic);rank=[]
 for i in ids:
  score=(1-semantic_weight)*lex.get(i,0)+semantic_weight*semantic.get(i,0);x=core.one('SELECT * FROM memory_chunks WHERE id=?',(i,));x['score']=score;x['lexical_score']=lex.get(i,0);x['semantic_score']=semantic.get(i,0);rank.append(x)
 return sorted(rank,key=lambda x:x['score'],reverse=True)[:limit]
def conflicts(pid):
 facts=core.rows('SELECT * FROM story_facts WHERE project_id=? ORDER BY category,fact_key,updated_at',(pid,));seen={};out=[]
 for f in facts:
  k=(f['category'],f['fact_key'])
  if k in seen and seen[k]['fact_value']!=f['fact_value']:out.append({'a':seen[k],'b':f})
  seen[k]=f
 return out

def stats(pid):
 return {'chunks':core.one('SELECT COUNT(*) n FROM memory_chunks WHERE project_id=?',(pid,))['n'],'embeddings':core.one('SELECT COUNT(*) n FROM memory_embeddings e JOIN memory_chunks m ON m.id=e.chunk_id WHERE m.project_id=?',(pid,))['n'],'sources':core.rows('SELECT source_type,COUNT(*) n FROM memory_chunks WHERE project_id=? GROUP BY source_type ORDER BY n DESC',(pid,))}
