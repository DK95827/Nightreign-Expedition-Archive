"""Build a clean portable release using a matching release as the runtime donor.

The donor's installed workspace is never copied. Its original program manifest
and empty seed are checked before source files are overlaid and native code built.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe(name):
    return bool(name) and not name.startswith(('/', '\\')) and ':' not in name and '..' not in Path(name).parts


def empty_seed(path):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        allowed = {'main/records.json', 'shared/players.json', 'shared/decision-rules.json', 'shared/effective-rules.json'}
        if set(manifest['files']) - allowed:
            raise ValueError('Runtime donor contains unexpected seed files')
        for name, info in manifest['files'].items():
            value = archive.read('data/' + name)
            if hashlib.sha256(value).hexdigest() != info['sha256']:
                raise ValueError('Seed integrity check failed')
        if json.loads(archive.read('data/main/records.json')) != []:
            raise ValueError('Runtime donor contains personal records')
        players = json.loads(archive.read('data/shared/players.json'))
        if any(players.get(key) for key in ('players', 'manualPlayers', 'accountPreferences', 'recordNotes')):
            raise ValueError('Runtime donor contains personal players or notes')


def build(source, donor, dest):
    source, donor, dest = map(lambda p: Path(p).resolve(), (source, donor, dest))
    if (donor/'程序文件/package.json').is_file():donor=donor/'程序文件'
    if dest.exists():
        raise ValueError('Output must be a new directory')
    if dest.is_relative_to(source) or dest.is_relative_to(donor):
        raise ValueError('Output must be outside the source and donor folders')
    metadata = json.loads((donor / 'package.json').read_text('utf8'))
    if metadata.get('distribution') != 'public-empty':
        raise ValueError('Use the matching public-empty portable release')
    program = json.loads((donor / 'program-manifest.json').read_text('utf8'))
    for name, expected in program.items():
        if not safe(name) or digest(donor / name) != expected:
            raise ValueError('Runtime donor file mismatch: ' + name)
    for name in ('baseline.nrpack', 'current.nrpack'):
        empty_seed(donor / 'data' / name)
    dest.mkdir(parents=True)
    # Only manifest-tracked programs and explicitly verified empty seeds are copied.
    for name in program:
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(donor / name, target)
    for name in ('package.json', 'data/baseline.nrpack', 'data/current.nrpack'):
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(donor / name, target)
    for path in (source / 'app').rglob('*'):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix == '.pyc':
            continue
        relative = path.relative_to(source).as_posix()
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        program[relative] = ''
    for name in ('core.py', 'launcher.py', 'check_dependencies.py', 'migrate_data.py', '启动出击档案.cmd', 'README.txt', 'LICENSE.txt', '.gitignore'):
        shutil.copy2(source / name, dest / name)
        program[name] = ''
    build_native = dest / 'app/save-lab/team-assistant/build-native.ps1'
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(build_native)], check=True)
    program = {name: digest(dest / name) for name in program}
    (dest / 'program-manifest.json').write_text(json.dumps(program, ensure_ascii=False, indent=2) + '\n', 'utf8')
    assert not (dest / 'data/workspace').exists()
    python = dest / 'runtime/python/python.exe'
    result = subprocess.run([str(python), str(dest / 'check_dependencies.py'), str(dest)], capture_output=True, encoding='utf8', errors='replace', env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    if result.returncode:
        raise ValueError(result.stdout + result.stderr)
    print(json.dumps({'output': str(dest), 'programFiles': len(program), 'nativeBuild': True, 'emptySeed': True}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-package', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    requested=args.output.resolve()
    if requested.exists():raise ValueError('Output must be a new directory')
    build(Path(__file__).resolve().parents[1], args.runtime_package, requested/'程序文件')
    from user_bundle import wrap
    wrap(requested/'程序文件',requested,Path(__file__).parent)
