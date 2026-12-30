from pathlib import Path
import shutil
root=Path(__file__).resolve().parents[2]
out=root/'run'
if out.exists():
    raise SystemExit('run already exists. Keep your database safe. Use a new extraction for a fresh build.')
for source,target in [('Backend','backend'),('Frontend','frontend'),('Database','data'),('Other_Files/tests','tests')]:
    shutil.copytree(root/'01_Source_Code'/source,out/target)
for path in ['ml/artifacts','data/processed']:
    (out/path).mkdir(parents=True,exist_ok=True)
print('Ready in',out)
