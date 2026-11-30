"""Coalesce recently completed manual requests after obtaining the publication lock."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

def recently_collected(store):
    if os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch':
        return False
    marker = store/'.git-prior-hoyo-oid'
    status = store/'public/data/v1/status.json'
    if not marker.exists() or not marker.read_text().strip() or not status.exists():
        return False
    snapshot = json.loads(status.read_bytes())
    if snapshot.get('overall') != 'ok':
        return False
    dt = datetime.fromisoformat(snapshot['lastAttemptAt'].replace('Z','+00:00'))
    delay = (datetime.now(timezone.utc)-dt).total_seconds()
    return 0 <= delay < 300

if __name__ == '__main__':
    skip = recently_collected(Path(sys.argv[1]))
    with open(os.environ['GITHUB_OUTPUT'],'a') as output:
        print('run=' + ('false' if skip else 'true'),file=output)
    if skip:
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as summary:
            print('五分钟内已有成功采集。本次手动请求共用那份快照，未再次访问官方来源。',file=summary)
