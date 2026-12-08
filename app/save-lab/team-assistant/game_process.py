"""Read-only native process inventory, shared with the result listener's method."""
import csv,json,subprocess,time
from pathlib import Path

def discover():
 result=subprocess.run(['tasklist','/FI','IMAGENAME eq nightreign.exe','/FO','CSV','/NH'],capture_output=True,encoding='utf8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW,timeout=8,check=True)
 ids=sorted({int(row[1]) for row in csv.reader(result.stdout.splitlines()) if len(row)>1 and row[0].lower()=='nightreign.exe' and row[1].isdigit()})
 return {'gamePid':ids[0] if len(ids)==1 else 0,'gameProcessIds':ids,'observedAt':time.time()}

def save(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value),encoding='utf8');temp.replace(path)
