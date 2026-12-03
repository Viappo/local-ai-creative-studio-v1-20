import sys,tempfile,sqlite3,shutil,os
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core
core.migrate()
with core.conn() as c:
 assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 assert not c.execute('PRAGMA foreign_key_check').fetchall()
print('SMOKE OK',core.DB)
