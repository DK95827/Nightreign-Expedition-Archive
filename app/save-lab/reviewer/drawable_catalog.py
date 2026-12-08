"""Effect IDs reachable from positive-weight random relic pools."""
import functools
import json
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / 'relic-lab/data/drawable-effects.json'


@functools.lru_cache(maxsize=1)
def effects():
    data = json.loads(PATH.read_text('utf-8-sig'))
    return {int(row['id']): row for row in data['effects']}


def allowed(effect_id, mode=None, negative=None):
    row = effects().get(effect_id)
    return bool(row and (mode is None or row.get(mode)) and
                (negative is None or bool(row['debuff']) == negative))
