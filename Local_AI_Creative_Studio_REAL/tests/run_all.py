import subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1];tests=['smoke.py','assets_story.py','beta.py','personalized_beta.py','visual_generator.py','identity_control.py','board_editor.py','comic_batch.py','comic_export_priority.py','watermark_review.py','pdf_watermark_filters.py','advanced_group.py','real_environment.py']
for t in tests:
 print('\n==',t,'==');r=subprocess.run([sys.executable,str(root/'tests'/t)],cwd=root)
 if r.returncode:raise SystemExit(r.returncode)
print('\nALL TESTS OK:',len(tests))
