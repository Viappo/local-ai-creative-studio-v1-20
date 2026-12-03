import os,sys,uuid
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root));os.chdir(root)
from backend.app import core,comics,board_editor
core.migrate();p=core.create_project({'kind':'comic','title':'Board '+uuid.uuid4().hex[:4],'concept':'test','style':'comic','target_length':'2 pagine'});ps=comics.plan(p['id'],1,4);page=ps[0];assert board_editor.get(p['id'],page['id'])['panels'];e=board_editor.element(p['id'],page['id'],{'element_type':'speech','content':'Ciao','x':100,'y':100,'width':160,'height':80,'z_index':20,'style':{}});assert e['content']=='Ciao';e['content']='Salve';board_editor.element(p['id'],page['id'],{**e,'style':{}});assert board_editor.revisions(page['id']);board_editor.save_layout(p['id'],page['id'],{'grid':'hero3'});assert board_editor.get(p['id'],page['id'])['layout']['grid']=='hero3';print('BOARD EDITOR OK')
