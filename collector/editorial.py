"""Publish traceable image-to-event associations for homepage cards and feature panels."""
import re
import unicodedata
from collections import defaultdict
from .parser import safe_url


def normalized(title):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',title or '')).casefold()


def bind_event_art(document, events):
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
    for event in events:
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
            event['editorialAssets']=[];continue
        event['editorialAssets']=[{'url':url,'sourceUrl':document['url'],'method':method,'evidence':evidence}]
