"""Add only the newly named spell families to both libraries."""
import json
import server
from apply_style_rules_v4 import apply

if __name__=='__main__':
 server.DB=server.ROOT/'data/reviews.sqlite';server.initialize()
 print(json.dumps([apply(module,('挖石','荆棘')) for module in (server,server.legacy_context())],ensure_ascii=False,indent=2))
