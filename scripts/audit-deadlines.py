"""Read-only, independent review of saved official text against published events (no network).

Only a title-matched event with a single comparable window gets a definite finding.
Other matches are review evidence: an article can discuss many different deadlines.
"""
import argparse
import collections
from datetime import datetime, timedelta, timezone
import gzip
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
CN = timezone(timedelta(hours=8))
DAY = r'(?:(?P<year>20\d\d)\s*[年./-]\s*)?(?P<month>\d{1,2})\s*[月./-]\s*(?P<day>\d{1,2})[日号]?(?:[ \t]*(?P<hour>\d{1,2}):(?P<minute>\d\d)(?::(?P<second>\d\d))?)?'
CONNECT = re.compile(r'\s*(?:[~～—–﹣-]|起?至|起?到)\s*')
DATE = re.compile(DAY + r'(?!\d|\.\d|\s*版本)')
HEAD = re.compile(r'^[\s▶●◆◇✨☆※>➤【〔〓▌|\[()一二三四五六七八九十0-9、.]*'
                  r'(?P<label>(?:整体|限时|本次)?活动(?:开放|开启|参与)?时间|'
                  r'(?:活动)?(?:祈愿|跃迁|调频|补给)时间|(?:开放|开启)时间|网页活动时间|'
                  r'(?:奖励|邮件)?领取时间|(?:活动)?商店(?:开放|兑换|关闭)时间|'
                  r'(?:测试)?招募时间|测试时间|资格申请时间|维护时间|兑换码有效期|'
                  r'活动截止时间|领取截止时间|活动结束时间|结束时间)')
EXPIRY = re.compile(r'(?:本次|本期)?(?:兑换码|礼包码)(?:有效期)?(?:将于|截至|截止至|截止于|截止|失效时间[：:]?)\s*')
TEMPORARY = {'activity','web','reward','banner','claim','shop','code','test','cycle','launch','livestream'}
FAMILIES = {
    'launch_subject': re.compile(r'原声|主题曲|歌曲|音乐活动|签约计划|全新绮思|网页活动|系统更新|篇章|角色展示'),
    'recap': re.compile(r'回顾|录播|回放|重播'),
}
COND = re.compile(r'\d+(?:\.\d+){1,2}\s*版本\s*(?:更新(?:完成)?后|开启后|开服后)|(?:更新|维护)(?:完成)?后|今日|即日|即刻')
OFFLINE = re.compile(r'线下|展台|观展|活动地点|展会|打卡地点')
NONLIMIT = re.compile(r'永久开放|永久开启|永久有效|常驻玩法|另行通知|长期有效')
GENERIC_POOL = {'神铸赋形','流光定影','铭心之萃','武器活动祈愿','活动祈愿'}
NORMAL_TITLE = re.compile(r'^(?:【(?:公告|活动|补给|资讯)】|《(?:原神|崩坏3|绝区零|崩坏:星穹铁道|未定事件簿)》)\s*')


def normal(s):
    return unicodedata.normalize('NFKC', str(s or '')).replace('\u200b','').strip()


def brief(s, n=150):
    return ' '.join(normal(s).split())[:n]


def stamp(s):
    if not s: return None
    try:
        d = datetime.fromisoformat(s.replace('Z','+00:00'))
        return d.astimezone(CN) if d.tzinfo else d.replace(tzinfo=CN)
    except (TypeError,ValueError): return None


def read_boundary(match, anchor, start_month=None):
    if not match: return None
    d=match.groupdict(); year=int(d['year']) if d['year'] else (anchor.year if anchor else None)
    if not year: return None
    month=int(d['month']); day=int(d['day'])
    if not d['year'] and anchor:
        if start_month==12 and month==1:year+=1
        elif not start_month and anchor.month==12 and month==1:year+=1
        elif not start_month and anchor.month==1 and month==12:year-=1
    try:
        h=int(d['hour'] or 0);m=int(d['minute'] or 0);s=int(d['second'] or 0)
        if h==24 and (m or s):return None
        value=datetime(year,month,day,0 if h==24 else h,m,s,tzinfo=CN)+timedelta(days=(h==24))
        # Don't infer a year far away from publication for an unlabeled year.
        if not d['year'] and anchor and abs((value.date()-anchor.date()).days)>186:return None
        precision=('second' if d['second'] else 'minute') if d['hour'] is not None else 'day'
        return {'value':value.date().isoformat() if precision=='day' else value.isoformat(),
                'precision':precision,'yearSource':'explicit' if d['year'] else 'dated-publication'}
    except (ValueError,OverflowError):return None


def kind(label):
    if '兑换码' in label:return 'code'
    if '商店' in label:return 'shop'
    if '领取' in label:return 'claim'
    if '测试' in label or '招募' in label or '资格' in label:return 'test'
    if '维护' in label:return 'maintenance'
    if re.search('祈愿|跃迁|调频|补给',label):return 'banner'
    return 'participation'


def boundaries(raw):
    meta=raw.get('metadata') or {}
    text=normal(meta.get('timeScopeText',raw.get('text','')))
    pub=stamp(raw.get('publishedAt'))
    lines=[l.strip() for l in text.splitlines() if l.strip()]
    result=[]
    for i,line in enumerate(lines):
        match=HEAD.match(line)
        if match:
            label=match['label']; tail=line[match.end():].lstrip('】〕〓 :[]')
            if not tail:tail=' '.join(lines[i+1:i+3])
            full=brief(label+' '+tail,170)
            clock=DATE.match(tail)
            # Separate the end of a window from a second date in unrelated prose.
            starting=read_boundary(clock,pub) if clock else None
            sep=None
            if clock:
                continuation=tail[clock.end():]
                continuation=re.sub(r'^\s*(?:\((?:UTC|GMT)\s*\+?8(?::00)?\)|(?:版本)?更新(?:完成)?后)\s*','',continuation)
                sep=CONNECT.match(continuation)
            else:
                conditional=COND.match(tail)
                continuation=tail[conditional.end():] if conditional else ''
                sep=CONNECT.match(continuation)
            if sep:
                end_match=DATE.match(continuation[sep.end():])
                end=read_boundary(end_match,stamp(starting['value']) if starting else pub,
                                  int(clock['month']) if clock and starting else None)
                if end:result.append({'scope':kind(label),'end':end,'evidence':full})
            elif ('截止' in label or '结束' in label or '关闭' in label) and starting:
                result.append({'scope':kind(label),'end':starting,'evidence':full})
        for expiry in EXPIRY.finditer(line):
            end=read_boundary(DATE.match(line,expiry.end()),pub)
            if end:result.append({'scope':'code','end':end,'evidence':brief(line)})
    if meta.get('evidenceTimeText') and (meta.get('endTime') or meta.get('endDate')):
        result.append({'scope':meta.get('eventType') or 'participation',
                       'end':{'value':meta.get('endTime') or meta['endDate'],'yearSource':'structured','precision':
                              meta.get('endTimePrecision','minute') if meta.get('endTime') else 'day'},
                       'evidence':brief(meta['evidenceTimeText'])})
    return list({(r['scope'],r['end']['value']):r for r in result}.values())


def quote_key(title):
    return re.findall('「([^」]{2,55})」',normal(title))


def normal_title(title):
    return re.sub(r'[\s、,，:：·!！。]','',NORMAL_TITLE.sub('',normal(title)))


def compatible(e,other):
    if e['sourceId']==other['sourceId'] or e['eventType']!=other['eventType']:return False
    if not other.get('endDate') and not other.get('endTime'):return False
    if e.get('version') and other.get('version') and e['version']!=other['version']:return False
    a,b=normal_title(e['title']),normal_title(other['title'])
    exact=a==b
    if not exact:
        keys=quote_key(a);other_keys=quote_key(b)
        if not keys or not other_keys or keys[0]!=other_keys[0] or e['eventType']!='banner':return False
        if keys[0] in GENERIC_POOL and not set(keys[1:]) & set(other_keys[1:]):return False
    at=stamp(e.get('publishedAt'));peer=stamp(other.get('publishedAt'))
    if at and peer:return abs((at-peer).total_seconds())<=8*86400
    start=stamp(other.get('startTime') or other.get('startDate'))
    return bool(at and start and abs((at.date()-start.date()).days)<=8)


def is_past(value,now):
    if len(value)==10:return value<now.date().isoformat()
    moment=stamp(value)
    return bool(moment and moment<=now)


class PageInventory(HTMLParser):
    """Identify exact section links, including controls inside the section's expandable template."""
    def __init__(self):
        super().__init__()
        self.sections=[]
        self.events=collections.defaultdict(set)
        self.snapshot=None
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag=='html':self.snapshot=d.get('data-prerendered')
        if tag=='section':self.sections.append(d.get('id') or (self.sections[-1] if self.sections else ''))
        if d.get('data-event'):self.events[d['data-event']].add(self.sections[-1] if self.sections else '')
    def handle_endtag(self,tag):
        if tag=='section' and self.sections:self.sections.pop()


def audit(state,api,registry,as_of,pages):
    by_game=collections.defaultdict(list)
    summary={g['id']:collections.Counter() for g in registry}
    events=api['events']
    for e in events:by_game[e['gameId']].append(e)
    raw_by_key={}; windows={}; seen_ids=set()
    for rec in state['records'].values():
        raw=rec['raw'];k=(raw['gameId'],raw['id']); cnt=summary[k[0]]
        raw_by_key[k]=raw;windows[k]=boundaries(raw);cnt['sourceDocuments']+=1
        cnt['sourceDocumentsWithDeadline']+=bool(windows[k])
        for rev in rec.get('archive',[]):
            if 'raw' in rev:
                cnt['historicalBodies']+=1
                cnt['historicalBodiesWithDeadline']+=bool(boundaries(rev['raw']))
    page_ids={}
    if pages:
        for gid in summary:
            file=pages/gid/'index.html'
            if file.exists():
                parsed=PageInventory();parsed.feed(file.read_text())
                if parsed.snapshot and parsed.snapshot!=api['snapshotId']:
                    raise ValueError('Game page and API snapshot disagree: '+gid)
                page_ids[gid]=parsed.events
    findings=[]
    for g in registry:
        gid=g['id'];ev=by_game[gid];cnt=summary[gid];now_ver=g.get('currentVersion')
        for e in ev:
            key=(gid,e['sourceId']); raw=raw_by_key.get(key,{})
            seen_ids.add(key)
            for alt in e.get('additionalSources',[]):seen_ids.add((gid,alt.get('sourceId')))
            cnt['events']+=1
            if e.get('status') in ('ended','cancelled'):cnt['endedOrCancelled']+=1;continue
            et=e['eventType']; title=normal(e['title'])
            actual=e.get('endTime') or e.get('endDate')
            if not actual:cnt['withoutEnd']+=1
            matches=windows.get(key,[])
            flags=[]; support=[]; src=raw.get('metadata') or {}
            if et=='launch' and FAMILIES['launch_subject'].search(title):
                flags.append('non_game_launch')
            if et=='livestream' and (FAMILIES['recap'].search(title) or re.search(r'特别节目.{0,8}(?:现已结束|已圆满结束)',raw.get('text',''))):
                flags.append('replay_or_recap')
            if not actual and et in TEMPORARY:
                peer=next((p for p in ev if compatible(e,p) and is_past(p.get('endTime') or p.get('endDate'),as_of)),None)
                if peer:
                    flags.append('expired_counterpart');support.append({'url':peer['sourceUrl'],'title':peer['title'],
                                                                     'end':peer.get('endTime') or peer['endDate']})
                elif any(compatible(e,p) for p in ev):flags.append('dated_counterpart_review')
            identity=(normal_title(e['title'])==normal_title(raw.get('title')) or src.get('derivedSection') or
                      bool(src.get('eventType')==et and src.get('evidenceTimeText')))
            compatible_scopes={et}
            if et in ('activity','web','reward','banner','test') or 'non_game_launch' in flags:compatible_scopes.add('participation')
            candidates=[m for m in matches if m['scope'] in compatible_scopes]
            different=[m for m in matches if m['scope'] not in compatible_scopes]
            unique={m['end']['value'] for m in candidates}
            if not actual and identity and len(unique)==1 and et in TEMPORARY:
                found=unique.pop()
                def related(p):
                    if p['eventId']==e['eventId'] or not (p.get('endTime') or p.get('endDate')):return False
                    keys={p['sourceId']} | {a.get('sourceId') for a in p.get('additionalSources',[])}
                    return e['sourceId'] in keys and (p.get('endTime') or p.get('endDate'))==found and p['eventType']!=et
                if any(related(p) for p in ev):
                    flags.append('boundary_captured_as_distinct_event')
                elif re.search(r'常驻上架|主线更新|章节.{0,10}(?:开启|开放)',title):
                    flags.append('primary_content_and_timed_benefit_review')
                else:
                    flags.append('past_labelled_window' if is_past(found,as_of) else 'future_labelled_window')
                support.extend(candidates)
            elif not actual and identity and candidates and et in TEMPORARY:flags.append('multiple_windows_review');support.extend(candidates[:5])
            elif not actual and different and et in TEMPORARY:flags.append('other_scope_only');support.extend(different[:3])
            elif not actual and matches and not identity:flags.append('parent_has_other_sections')
            if not actual and et in ('banner','cycle','activity','web','reward') and now_ver and e.get('version'):
                def version(t):return tuple(int(n) for n in re.findall(r'\d+',t)[:2])
                # Check an explicit ending release against the article before using it.
                limit = e.get('endVersion')
                if not limit or not re.search(r'(?<![\d.])'+re.escape(limit)+r'\s*版本\s*结束前',normal(raw.get('text'))):
                    limit = e['version']
                if version(limit)<version(now_ver) and not NONLIMIT.search(raw.get('text','')):
                    flags.append('older_version_review')
            if et in ('activity','web','reward') and OFFLINE.search(title):flags.append('offline_scope_review')
            if actual and is_past(actual,as_of) and e['status'] not in ('awaiting_confirmation','conflict'):
                flags.append('past_timestamp_not_ended')
            if not flags:continue
            row={'gameId':gid,'eventId':e['eventId'],'sourceId':e['sourceId'],'title':e['title'],'type':et,'status':e['status'],
                 'storedEnd':actual,'source':raw.get('url') or e['sourceUrl'],'publishedAt':raw.get('publishedAt'),
                 'pageContainsEventLink':(e['eventId'] in page_ids[gid]) if gid in page_ids else None,
                 'pageSections':sorted(page_ids.get(gid,{}).get(e['eventId'],set())),
                 'flags':flags,'evidence':support}
            findings.append(row)
            for flag in flags:cnt[flag]+=1
    for key,vals in windows.items():
        if vals and key not in seen_ids:summary[key[0]]['sourceWithWindowWithoutPublicEvent']+=1
    return {'snapshotId':api['snapshotId'],'asOf':as_of.isoformat(),
            'counts':summary,'findings':findings}


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--state',type=Path,default=ROOT/'config/initial-state.json.gz')
    cli.add_argument('--data',type=Path,default=ROOT/'public/data/v1')
    cli.add_argument('--pages',type=Path,help='Optional matching static games directory to inspect for event links')
    cli.add_argument('--as-of',help='Explicit comparison time; defaults to the snapshot generation time')
    args=cli.parse_args()
    with gzip.open(args.state,'rt',encoding='utf-8') as f:state=json.load(f)
    data=json.loads((args.data/'events.json').read_text())
    games=json.loads((args.data/'games.json').read_text())
    if games['snapshotId']!=data['snapshotId']:raise SystemExit('Mismatched API snapshots.')
    now=stamp(args.as_of or data['generatedAt'])
    if not now:raise SystemExit('Invalid comparison timestamp.')
    json.dump(audit(state,data,games['games'],now,args.pages),sys.stdout,ensure_ascii=False,indent=2)
    print()


if __name__=='__main__':main()
