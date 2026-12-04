"""Publish traceable image-to-event associations for homepage cards and feature panels."""
import re
import unicodedata
from collections import defaultdict
from .parser import safe_url


def normalized(title):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',title or '')).casefold()


def bind_event_art(document, events, *, mirror_events=None):
    meta = document.get('metadata') or {}
    title = normalized(document['title'])
    sections = defaultdict(set)
    image_subjects = defaultdict(set)
    for item in meta.get('imageSections',[]):
        if safe_url(item.get('url'),media=True):
            subject = normalized(item.get('heading'))
            sections[subject].add(item['url'])
            image_subjects[item['url']].add(subject)
    dedicated = [e for e in events if normalized(e.get('title')) == title]
    cover = safe_url(meta.get('articleCover'),media=True)
    # An aggregate/round-up cover cannot identify any one sub-event, even if it is first in the article.
    shared = meta.get('derivedSection') or re.search(r'活动速递|活动日历|活动一览|活动汇总|活动总览|卡池汇总|限时频段[（(]|跃迁活动一览',title)
    lead = safe_url(meta.get('bodyLeadImage'),media=True)
    # A claim/shop deadline can belong to one activity without becoming a second topic.
    primary = dedicated[0] if len(dedicated)==1 else None
    single_activity = primary is not None and all(
        e is primary or (e.get('eventType') in ('claim','shop') and e.get('eventId') in primary.get('relatedEvents',[]))
        for e in events)
    overview = re.search(r'生日活动预告|版本(?:内容一览|总览|更新说明|更新公告)|合集|汇总|一览|总览',title)
    # A mirror can contain sub-events the text-only source did not parse.
    donor_art = {(e.get('eventType'), normalized(e.get('title')), a['url'])
                 for e in mirror_events or () for a in e.get('editorialAssets', [])
                 if a['sourceUrl'] == document['url']}
    for event in events:
        if mirror_events is None:
            event['editorialAssets'] = []
        elif (meta.get('server', 'CN') != event.get('server', 'CN') or
              meta.get('timezone', 'Asia/Shanghai') != event.get('timezone', 'Asia/Shanghai')):
            continue
        label = normalized(event.get('title')); urls = sections.get(label, set())
        if len(urls)==1 and len(image_subjects[next(iter(urls))])==1:
            url,method = next(iter(urls)),'named_section'
            evidence = event['title']
        elif (len(dedicated)==1 and event is dedicated[0] and cover and not shared and
              not (event.get('publicLaunch') and re.search(r'礼遇|福利|领奖|奖励|签到',title)) and
              not event.get('relatedEvents') and not image_subjects.get(cover,set()).difference({label})):
            url,method = cover,'publisher_cover'
            evidence = document['title']
        elif (lead and event is primary and single_activity and not shared and not overview and
              event.get('eventType') in ('activity','web','reward','banner','cycle') and
              not image_subjects.get(lead,set()).difference({label})):
            url,method = lead,'body_lead'
            evidence = document['title']
        else:
            continue
        if mirror_events and method != 'named_section' and (event.get('eventType'), label, url) not in donor_art:
            continue
        proof = {'url':url,'sourceUrl':document['url'],'method':method,'evidence':evidence}
        if proof not in event['editorialAssets']:
            event['editorialAssets'].append(proof)


def bind_version_art(game, events, documents):
    """An official poster can describe a version without announcing its launch date."""
    for event in events:
        if event.get('milestoneKind') != 'version_launch' or event.get('conflict') or not event.get('versionName'):
            continue
        reports = [event, *(s for s in event.get('additionalSources', []) if not s.get('change'))]
        names = {normalized(s['versionName']) for s in reports if s.get('versionName')}
        if len(names) != 1:
            continue
        launch_sources = {s['sourceUrl'] for s in reports}
        name = re.escape(normalized(event['versionName']))
        label = f'(?:「{name}」|“{name}”|【{name}】|{name})'
        version = re.escape(normalized(event['version'])) + '版本'
        media = r'(?:pv|宣传片|预告片|主视觉(?:海报)?)'
        sep = r'[:|丨·-]?'
        poster = re.compile(version + f'(?:{media}{sep}{label}|{label}{sep}{media})')
        preview = re.compile(version + label + sep + r'前瞻(?:特别)?节目')
        prefix = '《' + normalized(game['name']) + '》'
        for doc in documents:
            meta = doc.get('metadata') or {}
            if (doc['gameId'] != event['gameId'] or doc.get('sourceTier') not in ('P0', 'P1', 'P2')
                    or meta.get('server', 'CN') != event['server'] or meta.get('derivedSection')
                    or meta.get('timezone', 'Asia/Shanghai') != event.get('timezone', 'Asia/Shanghai')):
                continue
            title = normalized(doc['title']).removeprefix(prefix)
            if poster.fullmatch(title):
                method = 'version_poster'
            elif preview.fullmatch(title) and doc['url'] in launch_sources:
                method = 'version_preview_cover'
            else:
                continue
            url = safe_url(meta.get('articleCover'), media=True)
            if url:
                proof = {'url':url, 'sourceUrl':doc['url'], 'method':method, 'evidence':doc['title']}
                if proof not in event['editorialAssets']:
                    event['editorialAssets'].append(proof)
