"""Prevent an empty/failed first run from replacing a working site."""
import json
from pathlib import Path

root = Path('public/data/v1')
status = json.loads((root/'status.json').read_bytes())
if not any(report.get('ok') for report in status['sources']):
    raise SystemExit('No source succeeded. Keep the last published site and inspect the job log.')
if not any(json.loads(path.read_bytes())['announcements'] for path in root.glob('games/*/index.json')):
    raise SystemExit('No verified announcements. Keeping the last published site.')
if status['overall'] != 'ok':
    print('::warning::Some sources are unavailable. Their last verified records and timestamps are retained.')
