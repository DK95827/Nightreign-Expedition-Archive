"""Read-only history index and shared account annotations. No review-server startup."""
import collections
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
REVIEWER = ROOT / 'save-lab/reviewer'
sys.path.insert(0,str(ROOT/'save-lab'))
from ce_labels import PRIORITY,LABELS,kind as ce_kind,resolve_tags
import ce_marking


def json_file(path, default):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return default


@contextlib.contextmanager
def database(path):
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=2)
    connection.row_factory = sqlite3.Row
    try:
        with connection: yield connection
    finally:
        connection.close()


def rows(connection, table):
    # Table names are private constants, not input.
    if not connection.execute('SELECT 1 FROM sqlite_master WHERE type="table" AND name=?', (table,)).fetchone():
        return []
    return [dict(r) for r in connection.execute('SELECT * FROM ' + table)]


class HistoryIndex:
    def __init__(self, root=REVIEWER, player_path=None):
        self.root = Path(root)
        self.data = Path(os.environ.get('NIGHTREIGN_MAIN_DATA',self.root/'data'))
        self.player_path = Path(player_path or os.environ.get('NIGHTREIGN_PLAYER_LIBRARY') or
                                Path(os.environ['LOCALAPPDATA']) / 'NightreignShared/players.json')
        self.signature = None
        self.entries = {}
        self.records_by_id = {}
        self.record_count = 0

    def libraries(self):
        data = self.data
        libraries = [('current', data), ('legacy', Path(os.environ.get('NIGHTREIGN_LEGACY_ROOT',self.root.parent/'legacy-library'))/'data')]
        deleted = set()
        if (data / 'reviews.sqlite').exists():
            with database(data / 'reviews.sqlite') as connection:
                deleted = {r['id'] for r in rows(connection, 'deleted_libraries')}
                libraries.extend((r['id'], data / 'libraries' / r['id'] / 'data')
                                 for r in rows(connection, 'library_registry'))
        return [(key, folder) for key, folder in libraries if key not in deleted and (folder / 'records.json').exists()]

    def refresh(self, force=False):
        libraries = self.libraries()
        mapping_path = self.root.parent / 'merged/steam-profile-mappings.json'
        compact_path = self.data / 'source-metadata.json'
        files = [ce_marking.path(),self.player_path, mapping_path, compact_path, self.data / 'steam-profiles.sqlite',
                 self.data / 'steam-profiles.sqlite-wal']
        for _, folder in libraries:
            files.extend(folder / name for name in ('records.json', 'reviews.sqlite', 'reviews.sqlite-wal'))
        files.append(self.data / 'reviews.sqlite-wal')
        signature = []
        for path in files:
            try:
                stat = path.stat(); signature.append((str(path), stat.st_mtime_ns, stat.st_size))
            except FileNotFoundError:
                signature.append((str(path), None))
        if not force and signature == self.signature:
            return False
        compact = json_file(compact_path, {})
        mapping = {(r[0], r[1]): str(r[2]) for r in compact.get('steam', [])}
        if not mapping:
            mapping = {(r['对局ID'], r['队伍位置']): str(r['SteamID64'])
                       for r in json_file(mapping_path, {}).get('records', [])}
        result = collections.defaultdict(lambda: {'matches': set(), 'names': set(), 'records': [], 'ceRecords': []})
        # Build into a local table and publish it only after the full refresh.
        # Clearing the live table here makes a 3-second refresh briefly look like
        # "this record has no saved tags/Steam link" and the overlay flips between
        # the save snapshot and the website record.
        records_by_id = {}
        total = 0
        for library, folder in libraries:
            base = {r['id']: r for r in json_file(folder / 'records.json', [])}
            edits = {}; audits = {}; accounts = {}; excluded = set(); excluded_matches = set();initials={}
            if (folder / 'reviews.sqlite').exists():
                with database(folder / 'reviews.sqlite') as connection:
                    for row in rows(connection, 'additional_records'):
                        record = json.loads(row['payload'])
                        if record.get('recordSource') == 'library-move': base[record['id']] = record
                        else: base.setdefault(record['id'], record)
                    edits = {r['id']: r for r in rows(connection, 'reviews')}
                    audits = {r['id']: json.loads(r['payload']) for r in rows(connection, 'relic_audits')}
                    accounts = {r['id']: r['steam_id'] for r in rows(connection, 'record_accounts')}
                    excluded = {r['id'] for r in rows(connection, 'excluded_records')}
                    excluded_matches = {r['match_id'] for r in rows(connection, 'excluded_matches')}
                    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_settings'").fetchone():
                        initial=connection.execute("SELECT value FROM app_settings WHERE key='ce_tag_initials_v1'").fetchone()
                        if initial:initials=json.loads(initial[0])
            for rid, record in base.items():
                if rid in excluded or record['matchId'] in excluded_matches: continue
                total += 1
                sid = accounts.get(rid, mapping.get((record['matchId'], record['seat']), record.get('steamId', '')))
                if not sid or record['identity'] != '队友': continue
                entry = result[str(sid)]
                entry['matches'].add(record['matchId']); entry['names'].add(record['name'])
                saved = edits.get(rid, {}); audit = audits.get(rid, record.get('relicAudit') or {})
                initial=initials.get(rid,{})
                tags=resolve_tags(initial,saved)
                marks=ce_marking.audit_flags(audit,initial.get('marking') if isinstance(initial,dict) else None)
                kind=ce_kind(illegal=marks['visibleIllegalCe'],dark=marks['darkModifiedCe'],perfect=tags['perfect'],suspected=tags['suspected'])
                try: saved_tags=json.loads(saved.get('tags') or '[]')
                except (ValueError,TypeError): saved_tags=[]
                tags_list=saved_tags if saved and (saved.get('tags_manual',1) or saved.get('tag_sync_from')) else list(record.get('baseTags') or [])
                row = {'recordId': rid, 'library': library, 'matchId': record['matchId'], 'date': record['date'],
                       'name': record['name'], 'role': record['role'], 'ceKind': kind,
                       'seat': record.get('seat'), 'rosterId': record.get('rosterId'),
                       'steamId': str(sid), 'tags': list(tags_list), 'recordVersion': saved.get('version', 0)}
                entry['records'].append(row)
                records_by_id[rid] = row
                if kind: entry['ceRecords'].append(row)
        book = json_file(self.player_path, {'players': {}})
        all_ids = set(result) | set(book.get('players', {})) | set(book.get('accountPreferences', {}))
        names = {}
        profiles = self.data / 'steam-profiles.sqlite'
        if profiles.exists():
            with database(profiles) as connection:
                names = {r['steam_id']: r['name'] for r in rows(connection, 'profiles')}
        entries = {}
        for sid in all_ids:
            history = result[sid]; player = book.get('players', {}).get(sid, {})
            prefs = book.get('accountPreferences', {}).get(sid, {})
            # players.json is the canonical published account warning list.
            # Preserve its disabled/suppressed state instead of recreating deleted warnings.
            local_kinds={(r['library'],r['recordId']):r['ceKind'] for r in history['records']}
            source_kinds = [local_kinds.get((r.get('library'),r.get('recordId')),ce_marking.filter_kind(r.get('ceKind',''),manual=bool(r.get('manualCe')))) for r in player.get('sourceRecords', [])]
            manual=book.get('manualPlayers',{}).get(sid,{})
            if manual:source_kinds+=manual.get('ceKinds',[])+[manual.get('ceKind',manual.get('status',''))]
            elif not player.get('sourceRecords'):source_kinds.append(player.get('ceKind',player.get('status','')))
            kind = max((k for k in source_kinds if k in PRIORITY), key=PRIORITY.get, default='')
            enabled = player.get('enabled', True)
            entries[sid] = {'steamId': sid, 'steamName': names.get(sid, player.get('name', '')),
                            'gameNames': sorted(history['names']), 'matchCount': len(history['matches']),
                            'ceKind': kind if enabled else '', 'ceLabel': LABELS.get(kind, '') if enabled else '',
                            'warningEnabled': enabled, 'ceRecordCount': len({r['matchId'] for r in history['ceRecords']}),
                            'notes': prefs.get('notes', player.get('notes', '')),
                            'ceManualKind': book.get('manualPlayers',{}).get(sid,{}).get('ceKind',book.get('manualPlayers',{}).get(sid,{}).get('status','')),
                            'warningSources': [{'ceKind':local_kinds.get((r.get('library'),r.get('recordId')),ce_marking.filter_kind(r.get('ceKind',''),manual=bool(r.get('manualCe')))),
                                                'matchId':r.get('matchId') or str(r.get('recordId','')).rsplit(':',1)[0]}
                                               for r in player.get('sourceRecords',[])],
                            'records': sorted(history['records'], key=lambda r: r['date'], reverse=True)}
        self.entries = entries; self.record_count = total; self.signature = signature
        for row in records_by_id.values(): row['steamName'] = names.get(row['steamId'], '')
        self.records_by_id = records_by_id
        return True

    def record(self, record_id):
        return self.records_by_id.get(str(record_id), {})

    def lookup(self, sid):
        return self.entries.get(str(sid), {'steamId': str(sid), 'steamName': '', 'matchCount': 0, 'ceLabel': '',
                                           'ceKind': '', 'ceRecordCount': 0, 'notes': '', 'records': [], 'gameNames': []})

    def annotate(self, sid, notes):
        if not isinstance(notes, str) or len(notes) > 4000: raise ValueError('标注最多4000字')
        if str(REVIEWER) not in sys.path: sys.path.insert(0, str(REVIEWER))
        import player_library as book
        previous = book._override
        try:
            book._override = self.player_path
            sid = book.steam_id(sid)
            with book.locked():
                data = book._read(); book._prepare(data)
                data['accountPreferences'].setdefault(sid, {})['notes'] = notes.strip()
                if sid in data['manualPlayers']: data['manualPlayers'][sid]['notes'] = notes.strip()
                book._materialize(data); book._write(data)
        finally:
            book._override = previous
        self.refresh(force=True)
