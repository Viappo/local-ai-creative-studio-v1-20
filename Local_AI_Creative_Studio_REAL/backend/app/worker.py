import json,time,traceback
from . import core,quality,comic_batch

def claim():
 with core.conn() as c:
  c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT * FROM jobs WHERE status IN ("pending","ready","retrying") ORDER BY priority,created_at LIMIT 1').fetchone()
  if not r:c.commit();return None
  c.execute('UPDATE jobs SET status="running",started_at=?,attempt=attempt+1 WHERE id=?',(core.now(),r['id']));c.commit();return dict(r)
def process(j):
 pid=j['project_id'];payload=json.loads(j['payload_json']);q=j['queue'];result={'stage':q,'message':'Stage beta completato'}
 if q=='quality-control':result=quality.run(pid)
 core.exec('UPDATE jobs SET status="completed",progress=1,result_json=?,finished_at=? WHERE id=?',(json.dumps(result,ensure_ascii=False),core.now(),j['id']))
def once():
 j=claim()
 if not j:return False
 try:process(j)
 except Exception as e:core.exec('UPDATE jobs SET status="failed",error=?,finished_at=? WHERE id=?',(str(e),core.now(),j['id']))
 return True
if __name__=='__main__':
 core.migrate();print('Worker beta avviato')
 while True:
  if comic_batch.process_one():continue
  if not once():time.sleep(1)
