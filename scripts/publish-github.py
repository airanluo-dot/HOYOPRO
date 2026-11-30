"""Provision and resume publication of this checkout to a new, public, owner-controlled GitHub project."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time


def out(*args, **options):
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE, **options).stdout.strip()


def gh_json(*args):
    return json.loads(out('gh', *args))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--owner', required=True, help='Expected GitHub login, verified before writes')
    cli.add_argument('--name', default='mihoyo-game-progress')
    cli.add_argument('--provision-only', action='store_true', help='Set up repository, board and tracked tasks without pushing the checkout')
    args = cli.parse_args()
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    if not (root/'.git').exists():
        subprocess.run(['git','init','-b','main'],check=True)
    if out('git','branch','--show-current') != 'main':
        raise SystemExit('Please use the main branch in this standalone checkout.')
    if out('gh','api','user','--jq','.login').casefold() != args.owner.casefold():
        raise SystemExit('The authenticated GitHub account differs from --owner.')
    # Verify access to user-level Projects before creating resources.
    boards = gh_json('project','list','--owner',args.owner,'--limit','100','--format','json')['projects']
    local = Path(out('git','rev-parse','--absolute-git-dir'))/'hoyo-publication.json'
    progress = json.loads(local.read_text()) if local.exists() else {}
    def save():
        tmp = local.with_suffix('.tmp'); tmp.write_text(json.dumps(progress,indent=2,ensure_ascii=False)); tmp.replace(local)
    if progress.get('owner',args.owner) != args.owner:
        raise SystemExit('Existing publication belongs to a different account.')
    if 'repository' not in progress:
        if out('git','remote'):
            raise SystemExit('Checkout already has a remote; this tool only provisions new repositories.')
        name = args.name
        existing = gh_json('repo','list',args.owner,'--limit','1000','--json','name')
        taken = {r['name'].casefold() for r in existing}
        i = 1
        while name.casefold() in taken:
            i += 1; name = f'{args.name}-{i}'
        # POST /user/repos never overwrites an existing name; disable wiki for this source repo.
        repo = gh_json('api','--method','POST','user/repos','-f',f'name={name}','-F','private=false','-F','has_wiki=false','-f','description=米哈游旗下十款游戏的官方公开进度与日程')
        progress.update(owner=args.owner,repository=repo['full_name'],repositoryId=repo['id'],url=repo['html_url']);save()
    repo = progress['repository']; url = progress['url']
    if str(gh_json('api',f'repos/{repo}')['id']) != str(progress['repositoryId']):
        raise SystemExit('Repository identity changed; stopping.')
    if 'project' not in progress:
        title = '米哈游游戏进度'; titles = {b['title'] for b in boards}; suffix = 1
        while title in titles:
            suffix += 1; title = f'米哈游游戏进度 {suffix}'
        board = gh_json('project','create','--owner',args.owner,'--title',title,'--format','json')
        progress.update(project=board['number'],projectUrl=board.get('url') or f'https://github.com/users/{args.owner}/projects/{board["number"]}');save()
    number = str(progress['project'])
    out('gh','project','link',number,'--owner',args.owner,'--repo',repo)
    tasks = [
        ('核实十款游戏的官方来源与数据覆盖','逐款核对正式服、预约、测试与开发进度，以及各来源故障时的回退。'),
        ('验证首页与十个独立游戏页面','检查统一的重点展示、游戏顺序、移动端导航、日期精度和官方来源。'),
        ('核验首轮定时与手动采集、快照持久化及 Pages 发布','记录正式任务和网页地址，并在下一次小时调度后确认后台更新。'),
    ]
    for title,body in tasks:
        issues = gh_json('issue','list','-R',repo,'--state','all','--limit','100','--json','title,url')
        item = next((r['url'] for r in issues if r['title'] == title),None)
        if not item:
            import tempfile
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8') as handle:
                handle.write(body+'\n');handle.flush()
                item = out('gh','issue','create','-R',repo,'--title',title,'--body-file',handle.name)
        out('gh','project','item-add',number,'--owner',args.owner,'--url',item)
    if not out('git','remote'):
        out('git','remote','add','origin',url+'.git')
    if out('git','remote','get-url','origin') != url+'.git':
        raise SystemExit('Unexpected remote URL.')
    if args.provision_only:
        print(json.dumps(progress,ensure_ascii=False,indent=2)); return
    if subprocess.run(['git','rev-parse','--verify','HEAD'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
        out('git','add','--','.')
        out('git','-c','user.name=Hoyo Progress','-c','user.email=hoyo-progress@users.noreply.github.com','commit','-m','Build official game progress site and hourly publication')
    if out('git','status','--porcelain'):
        raise SystemExit('Commit the intended local changes before publishing.')
    out('git','-c','credential.helper=','-c','credential.helper=!gh auth git-credential','push','--set-upstream','origin','main')
    p = subprocess.run(['gh','api',f'repos/{repo}/pages'],text=True,capture_output=True)
    if p.returncode:
        if '404' not in p.stderr:
            raise RuntimeError(p.stderr.strip())
        pages = gh_json('api','--method','POST',f'repos/{repo}/pages','-f','build_type=workflow')
    else:
        pages = json.loads(p.stdout)
        if pages.get('build_type') != 'workflow':
            out('gh','api','--method','PUT',f'repos/{repo}/pages','-f','build_type=workflow')
    progress['pagesUrl'] = pages.get('html_url'); save()
    if not progress.get('dispatched'):
        for attempt in range(4):
            trigger = subprocess.run(['gh','workflow','run','collect.yml','--ref','main','-R',repo],text=True,capture_output=True)
            if not trigger.returncode:
                progress['dispatched']=True;save();break
            if '404' not in trigger.stderr or attempt == 3:
                raise RuntimeError(trigger.stderr.strip())
            time.sleep(5)
    print(json.dumps(progress,ensure_ascii=False,indent=2))

if __name__ == '__main__':
    main()
