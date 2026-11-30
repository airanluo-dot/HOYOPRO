"""Upgrade pre-gallery asset records after restoring a legacy data branch; idempotent."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


def restore(directory, read_tracked):
    manifest=directory/'games.json'
    if not manifest.is_file():return 0
    old=json.loads(manifest.read_text())
    if old and all('gallerySrc' in row for row in old.values()):return 0
    tracked=json.loads(read_tracked('public/assets/games.json'))
    changed=0
    with TemporaryDirectory(dir=directory) as staging:
        temp=Path(staging)
        for game,entry in tracked.items():
            if 'gallerySrc' in old.get(game,{}) or 'gallerySrc' not in entry:continue
            if not re.fullmatch(r'[a-z0-9-]+',game):raise ValueError('unexpected game asset namespace')
            if entry['gallerySrc']:
                for key,suffix in [('gallerySrc',''),('gallerySmall','-small')]:
                    name=game+suffix+'.webp'
                    if entry.get(key)!='assets/'+name:raise ValueError('mismatched certified rendition')
                    payload=read_tracked('public/assets/'+name)
                    if key=='gallerySrc' and hashlib.sha256(payload).hexdigest()!=entry.get('themeArtworkSha256'):
                        raise ValueError('tracked poster and theme hash disagree')
                    (temp/name).write_bytes(payload)
            old[game]=entry
            changed+=1
        if changed:
            for image in temp.glob('*.webp'):image.replace(directory/image.name)
            ready=temp/'games.json'
            ready.write_text(json.dumps(old,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
            ready.replace(manifest)
    return changed


if __name__=='__main__':
    def from_checkout(filename):
        return subprocess.check_output(['git','show','HEAD:'+filename])
    count=restore(Path('public/assets'),from_checkout)
    print(f'Upgraded {count} legacy game artwork records from the checked-out release.')
