"""Minimal set-cover deduplication for bulk save-file imports."""
import collections
import hashlib
from pathlib import Path
import sys

REVIEWER_DIR = Path(__file__).resolve().parent
SAVE_LAB_DIR = REVIEWER_DIR.parent
MANUAL_DIR = SAVE_LAB_DIR / 'manual-steam-collector'


def _ensure_paths():
    for folder in (SAVE_LAB_DIR, REVIEWER_DIR, MANUAL_DIR):
        text = str(folder)
        if text not in sys.path:
            sys.path.insert(0, text)


def inspect_save(raw):
    """Return (owner_id, set_of_match_ids) for a save payload."""
    _ensure_paths()
    import loadout_versions
    import source_catalogue

    fp = loadout_versions.fingerprints(raw)
    try:
        owner = source_catalogue.owner(raw) or 'unknown'
    except Exception:
        owner = 'unknown'
    return str(owner), set(fp.keys())


def select_minimal_saves(paths, inspector=inspect_save):
    """Select the smallest save subset covering 100% of matchIds per owner.

    Input ``paths`` should be ordered newest-first; ties prefer newer saves so
    settled/complete versions win over earlier in-progress snapshots.
    """
    ordered = [Path(p) for p in paths]
    total = len(ordered)
    if total <= 1:
        return ordered, {
            'total': total,
            'selected': total,
            'duplicateFiles': 0,
            'coveredFiles': 0,
        }

    seen_sha = set()
    duplicate_files = 0
    inspected = []
    passthrough = []

    for index, path in enumerate(ordered):
        try:
            raw = path.read_bytes()
        except OSError:
            passthrough.append((index, path))
            continue
        sha = hashlib.sha256(raw).hexdigest()
        if sha in seen_sha:
            duplicate_files += 1
            continue
        seen_sha.add(sha)
        try:
            owner, mids = inspector(raw)
        except Exception:
            passthrough.append((index, path))
            continue
        if not mids:
            passthrough.append((index, path))
            continue
        inspected.append({'index': index, 'path': path, 'owner': owner, 'mids': set(mids)})

    selected_entries = []
    by_owner = collections.defaultdict(list)
    for item in inspected:
        by_owner[item['owner']].append(item)

    for group in by_owner.values():
        covered = set()
        remaining = list(group)
        while remaining:
            best_pos = -1
            best_gain = 0
            for pos, item in enumerate(remaining):
                gain = len(item['mids'] - covered)
                if gain > best_gain:
                    best_gain = gain
                    best_pos = pos
            if best_gain == 0:
                break
            chosen = remaining.pop(best_pos)
            selected_entries.append((chosen['index'], chosen['path']))
            covered |= chosen['mids']

    covered_files = len(inspected) - len(selected_entries)
    combined = sorted(selected_entries + passthrough, key=lambda pair: pair[0])
    result_paths = [path for _, path in combined]
    return result_paths, {
        'total': total,
        'selected': len(result_paths),
        'duplicateFiles': duplicate_files,
        'coveredFiles': covered_files,
    }
