"""Library and scope settings for manual import versus automatic entry."""
import json
from pathlib import Path
from import_scope import normalize as normalize_scope

DEFAULT_OPTIONS = Path(__file__).parent.parent / 'team-assistant/default-settings.json'


def _default_options():
    try:
        return json.loads(DEFAULT_OPTIONS.read_text('utf8'))
    except (OSError, ValueError):
        return {}


def _default_scope():
    return normalize_scope(_default_options().get('defaultImportScope'))


def _rows(root):
    with root.connect() as c:
        return {row['key']: row['value'] for row in c.execute(
            "SELECT key,value FROM app_settings WHERE key IN "
            "('default_sync_library','import_library','import_scope','archive_scope')")}


def ensure_defaults(module):
    """Materialize the old shared values once, before the two scopes diverge."""
    from libraries import main, definitions
    root = main(module)
    libraries = definitions(root)
    if not libraries:
        return root
    valid = {d['id'] for d in libraries}
    with root.connect() as c:
        rows = {row['key']: row['value'] for row in c.execute(
            "SELECT key,value FROM app_settings WHERE key IN "
            "('default_sync_library','import_library','import_scope','archive_scope')")}
        changes = []
        if 'import_library' not in rows:
            value = rows.get('default_sync_library') or libraries[0]['id']
            if value not in valid:
                value = libraries[0]['id']
            changes.append(('import_library', value))
        if 'archive_scope' not in rows:
            value = rows.get('import_scope')
            try:
                scope = normalize_scope(json.loads(value)) if value else _default_scope()
            except (ValueError, TypeError):
                scope = _default_scope()
            changes.append(('archive_scope', json.dumps(scope, ensure_ascii=False)))
        for key, value in changes:
            c.execute(
                "INSERT INTO app_settings VALUES (?,?,?) ON CONFLICT(key) "
                "DO UPDATE SET value=excluded.value,updated=excluded.updated",
                (key, value, root.now()))
    return root


def _library(root, rows, key, fallback):
    from libraries import definitions
    libraries = definitions(root)
    valid = {d['id'] for d in libraries}
    value = rows.get(key) or rows.get(fallback) or libraries[0]['id']
    if value not in valid:
        value = libraries[0]['id']
    return value, libraries, next(d for d in libraries if d['id'] == value)


def get_import_config(module):
    from libraries import main
    root = ensure_defaults(module)
    rows = _rows(root)
    library, libraries, target = _library(root, rows, 'import_library', 'default_sync_library')
    try:
        scope = normalize_scope(json.loads(rows['import_scope']) if rows.get('import_scope') else None)
    except (ValueError, TypeError):
        scope = _default_scope()
    return {'scope': scope, 'targetLibrary': library, 'targetLibraryName': target['name'], 'libraries': libraries}


def save_import_config(module, target_library=None, scope=None):
    from libraries import main, context
    root = ensure_defaults(module)
    current = get_import_config(root)
    target = current['targetLibrary'] if target_library is None else target_library
    if target not in {d['id'] for d in current['libraries']}:
        context(root, target)
    next_scope = normalize_scope(current['scope'] if scope is None else scope)
    with root.connect() as c:
        for key, value in (('import_library', target), ('import_scope', json.dumps(next_scope, ensure_ascii=False))):
            c.execute(
                "INSERT INTO app_settings VALUES (?,?,?) ON CONFLICT(key) "
                "DO UPDATE SET value=excluded.value,updated=excluded.updated",
                (key, value, root.now()))
    return get_import_config(root)


def get_archive_config(module):
    from libraries import main
    root = ensure_defaults(module)
    rows = _rows(root)
    library, libraries, target = _library(root, rows, 'default_sync_library', 'default_sync_library')
    try:
        scope = normalize_scope(json.loads(rows['archive_scope']) if rows.get('archive_scope') else None)
    except (ValueError, TypeError):
        scope = _default_scope()
    return {'scope': scope, 'targetLibrary': library, 'targetLibraryName': target['name'], 'libraries': libraries}


def save_archive_config(module, scope=None):
    root = ensure_defaults(module)
    current = get_archive_config(root)
    next_scope = normalize_scope(current['scope'] if scope is None else scope)
    with root.connect() as c:
        c.execute(
            "INSERT INTO app_settings VALUES (?,?,?) ON CONFLICT(key) "
            "DO UPDATE SET value=excluded.value,updated=excluded.updated",
            ('archive_scope', json.dumps(next_scope, ensure_ascii=False), root.now()))
    return get_archive_config(root)
