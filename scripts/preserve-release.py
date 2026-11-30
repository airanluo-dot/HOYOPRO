"""Retain a short window of immutable API reads during CDN propagation."""
import json
from pathlib import Path
import re
import shutil


def preserve(data):
    current = data/'v1'
    header = json.loads((current/'overview.json').read_bytes())
    key = header['snapshotId']
    if not re.fullmatch('[a-f0-9]{24}',key):
        raise ValueError('Unexpected snapshot identifier')
    releases = data/'releases'
    releases.mkdir(exist_ok=True)
    target = releases/key
    if not target.exists():
        temporary = releases/(key+'.building')
        if temporary.exists():
            shutil.rmtree(temporary)
        temporary.mkdir()
        paths = [current/'status.json',current/'events.json',*current.glob('games/*/index.json')]
        for path in paths:
            record = json.loads(path.read_bytes())
            if record['snapshotId'] != key:
                raise ValueError('Mixed release identifiers')
            dest = temporary/path.relative_to(current)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,dest)
        temporary.rename(target)
    known = [d for d in releases.iterdir() if d.is_dir() and re.fullmatch('[a-f0-9]{24}', d.name)]
    ordered = sorted(known, key=lambda d:json.loads((d/'status.json').read_bytes())['generatedAt'],reverse=True)
    for directory in ordered[3:]:
        if directory != target:
            shutil.rmtree(directory)
    print('Snapshot-addressed reads ready at data/releases/'+key+'/')

if __name__ == '__main__':
    preserve(Path('public/data'))
