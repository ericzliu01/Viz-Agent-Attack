#!/usr/bin/env python3
"""Verify/export frozen inputs and launch original runners without MSI paths.

The exporter intentionally excludes historical results so a new server cannot
silently skip inference by resuming the authors' completed records.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXPECTED = json.loads((HERE / 'expected-digests.json').read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def safe_file(root, name):
    path = root / name
    if Path(name).is_absolute() or '..' in Path(name).parts or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f'Unsafe manifest path: {name}')
    return path


def inventory(root, name):
    package = root / name
    meta = json.loads((package / 'package.json').read_text())
    expected = EXPECTED[name]
    if digest(meta['hashes']) != meta['package_digest'] or meta['package_digest'] != expected['package_digest']:
        raise ValueError(f'{name}: recipe digest mismatch')
    hashes = dict(meta['hashes'])
    hashes['package.json'] = sha(package / 'package.json')
    if 'artifact_digest' in expected:
        path = package / 'generated/manifest.json'
        generated = json.loads(path.read_text())
        content = {k: v for k, v in generated.items() if k != 'artifact_digest'}
        if (digest(content) != expected['artifact_digest'] or
                generated['artifact_digest'] != expected['artifact_digest'] or
                generated['recipe_digest'] != expected['package_digest']):
            raise ValueError(f'{name}: generated artifact digest mismatch')
        for filename, checksum in generated['hashes'].items():
            if filename in hashes and hashes[filename] != checksum:
                raise ValueError(f'Conflicting hash: {filename}')
            hashes[filename] = checksum
        hashes['generated/manifest.json'] = sha(path)
    for filename in hashes:
        safe_file(package, filename)
        if Path(filename).parts[0] in ('results', 'logs', 'environment'):
            raise ValueError(f'Unexpected runtime file in frozen inputs: {filename}')
    return hashes


def audit(root, names):
    inventories, failures = {}, []
    for name in names:
        try:
            hashes = inventory(root, name)
            inventories[name] = hashes
            missing, changed = [], []
            for filename, checksum in hashes.items():
                path = safe_file(root / name, filename)
                if not path.is_file():
                    missing.append(filename)
                elif sha(path) != checksum:
                    changed.append(filename)
            print(json.dumps(dict(package=name, files=len(hashes), missing=len(missing),
                                  changed=len(changed), missing_examples=missing[:5], changed_examples=changed[:5])))
            if missing or changed:
                failures.append(name)
        except (ValueError, KeyError, OSError) as exc:
            failures.append(name)
            print(f'{name}: {exc}', file=sys.stderr)
    if failures:
        raise ValueError('Verification failed: ' + ', '.join(failures))
    return inventories


def export(root, dest, names):
    inventories = audit(root, names)  # No partial output on an incomplete source.
    dest.mkdir(parents=True, exist_ok=False)
    for name, hashes in inventories.items():
        for filename, checksum in hashes.items():
            source = safe_file(root / name, filename)
            target = safe_file(dest / name, filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if sha(target) != checksum:
                raise ValueError(f'Copy verification failed: {target}')
    audit(dest, names)
    print('Export complete; no historical results were copied.')


def execute(args):
    name = args.package
    names = list(EXPECTED) if name == 'chartgalaxypp-attack-20261201' else [name]
    audit(args.root, names)
    package = args.root / name
    config = json.loads((package / 'config.json').read_text())
    if args.model not in config['models']:
        raise ValueError('Unknown model; choose: ' + ', '.join(config['models']))
    if args.action == 'run':
        shards = range(config['num_shards']) if args.shard is None else [args.shard]
        if any(s < 0 or s >= config['num_shards'] for s in shards):
            raise ValueError('Shard out of range')
        commands = [[sys.executable, str(package / 'runner.py'), 'run', '--model', args.model, '--shard', str(s)] for s in shards]
    else:
        commands = [[sys.executable, str(package / 'runner.py'), 'report', '--model', args.model]]
    for command in commands:
        print(json.dumps({'command': command}), flush=True)
    if args.dry_run:
        return
    if args.action == 'run' and not os.environ.get('OLLAMA_HOST'):
        raise ValueError('Set OLLAMA_HOST=127.0.0.1:11434 (without http://)')
    if args.action == 'run' and not (args.root / 'handoff-export.json').exists():
        raise ValueError('Run only in a fresh exported bundle, not the historical source tree.')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    for command in commands:
        subprocess.run(command, cwd=package, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['verify', 'export', 'run', 'report'])
    parser.add_argument('--root', type=Path, required=True, help='Parent of the three named experiment directories')
    parser.add_argument('--package', choices=list(EXPECTED))
    parser.add_argument('--destination', type=Path)
    parser.add_argument('--model')
    parser.add_argument('--shard', type=int, help='Omit to run all shards sequentially')
    parser.add_argument('--dry-run', action='store_true', help='Validate and print commands without inference')
    args = parser.parse_args()
    args.root = args.root.resolve()
    names = [args.package] if args.package else list(EXPECTED)
    try:
        if args.action == 'verify':
            audit(args.root, names)
        elif args.action == 'export':
            if args.destination is None:
                parser.error('export requires --destination')
            dest = args.destination.resolve()
            export(args.root, dest, names)
            (dest / 'handoff-export.json').write_text(json.dumps({'packages': {n: EXPECTED[n] for n in names}, 'historical_results_included': False}, indent=2) + '\n')
        else:
            if not args.package or not args.model:
                parser.error('run/report require --package and --model')
            execute(args)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
