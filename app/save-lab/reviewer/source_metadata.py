"""Share extracted lookup tables across library modules within one server."""
import functools,json
from pathlib import Path

@functools.lru_cache(maxsize=4)
def load(root):
 root=Path(root)
 import os
 compact=Path(os.environ.get('NIGHTREIGN_MAIN_DATA',root/'data'))/'source-metadata.json'
 if not compact.exists():compact=root/'data/source-metadata.json'
 if compact.is_file():
  d=json.loads(compact.read_text('utf8'));return set(d['repaired']),{(x[0],x[1]):x[2] for x in d['roster']},{(x[0],x[1]):x[2] for x in d['steam']}
 repair=root.parent/'pair-repair-report.json'
 repaired={r['key'] for r in json.loads(repair.read_text('utf8')).get('changes',[])} if repair.exists() else set()
 raw=root.parent/'merged/all-loadouts-raw.json'
 roster={(m['key'],p['seat']):p['roster_id'] for m in json.loads(raw.read_text('utf8')) for p in m['players']} if raw.exists() else {}
 path=root.parent/'merged/steam-profile-mappings.json'
 profiles=json.loads(path.read_text('utf8')).get('records',[]) if path.exists() else []
 steam={(p['对局ID'],p['队伍位置']):p['SteamID64'] for p in profiles}
 return repaired,roster,steam
