"""On-device preferences are explicit. Reading position alone never implies a like."""
import hashlib
import json
import os
from datetime import date as calendar_date
from math import log2
from functools import lru_cache
from pathlib import Path
import re
from collections import Counter

from . import guide
from .catalogue import normalized
from .store import today
from .library import HAN, norm

TOPICS={
    '行业现场':'从业者|流水线|供应链|网约车|经营者|外卖骑手|一线工人|行业内幕|生产线|调查报道|口述史|创业者|小店老板|工厂调查',
    '科学与社会实验':'演化|人工生命|机器人|仿生|进化|科学发现|群体行为|社会实验|田野调查|自然实验|行为经济|生物学家|实验室|意识之谜|天文学家',
    '群像人生':'群像|一家人|众生|人世间|命运|乡村|家族|平凡的世界|白鹿原|大江大河|乡土|[一二两三四五几]代人|村庄|街坊',
    '反转推理':'凶手|谋杀|推理|悬疑|谜团|嫌疑|案件|侦探|真相|反转|东野|怪谈|悬案',
    '人物纪实':'采访|人物|镜相|亲历|实录|访谈|讲述|口述|回忆|自述|纪录|传记|记者|非虚构|打工|叙述',
    '商业兴衰':'生意|企业|公司|商业|创始|经济|投资|金融|创业|大败局|市场|老板|工厂|品牌|财富',
    '历史社会':'年代|历史|朝代|改革|社会|城市|政治|皇帝|文明|移民|战争|乡绅|史记',
    '心理关系':'心理|关系|自我|焦虑|情绪|爱人|婚姻|亲密|父母|朋友|家庭|沟通|成长|记忆|认知',
    '文学故事':'故事|小说|散文|文学|作家|随笔|余华|鲁迅|汪曾祺|诗人|荒诞',
    '实用新知':'方法|学习|体验|工具|指南|实践|如何|技术|效率|工作流|操作|技巧|教程'
}
BLOCK=re.compile(r'大模型.{0,6}(训练|架构|推理)|模型内核|显卡|GPU|CUDA|\barxiv\b|LLM.{0,8}(training|inference)|微调|预训练|跑分|论文速递|抽奖|折扣码|限时优惠|开售|促销|会议报名|征稿|早报|入群|招募',re.I)


ENGLISH={
    '行业现场':r'working conditions|workers|supply chain|factory|industry|behind the scenes',
    '科学与社会实验':r'experiment|science|physicist|researchers|evolution|biology|discovery',
    '群像人生':r'generations|families|villagers|neighbourhood|community|childhood',
    '反转推理':r'mystery|detective|murder|investigation|suspects?|crime',
    '人物纪实':r'interview|memoir|biography|portrait|life story|recounts?',
    '商业兴衰':r'company|companies|market|business|founder|startup|store|monopoly|antitrust',
    '历史社会':r'history|historical|war|civilisation|congress|politics|democracy|society',
    '心理关系':r'anxiety|friendship|relationships?|marriage|emotions?|psychology',
    '文学故事':r'novel|literature|short stories|poetry|writer|fiction',
    '实用新知':r'how to|practical|productivity|workplace|persuade|skills'
}
CUES={key:re.compile(pattern+r'|\b(?:'+ENGLISH[key]+r')\b',re.I) for key,pattern in TOPICS.items()}
NEGATIVE=('没兴趣','太啰嗦','不喜欢文风')


def features(d):
    title=d['title']
    sample=d.get('excerpt','')[:3600]
    scores={topic:5*len(pattern.findall(title))+min(4,len(pattern.findall(sample)))
            for topic,pattern in CUES.items()}
    topic=max(scores,key=scores.get)
    if not scores[topic]:
        topic='漫画' if d['kind']=='comic' else '其他'
    counts=[len(HAN.findall(t)) for t in re.split('[！。？!?]',sample)]
    lengths=[i for i in counts if i>2]
    avg=sum(lengths)/max(1,len(lengths))
    style=''
    if len(lengths)>=6:
        style='短句较多' if avg<26 else '长句较多' if avg>46 else '叙述平实'
        # Quoted product names and jargon are not evidence of dialogue.
        if len(re.findall(r'(?:说|问|答|笑|喊|道)[，：,:\s]*[“「]|(?:^|\n)\s*[“「]',sample))>=3:
            style='对话较多'
    category=guide.subject_filter(d)
    if category:
        topic=category
    d.update(topic=d.get('subject') or topic,style=style,ready=d['fmt'] not in ('listing','wanted'),
             filtered=bool(category or BLOCK.search(title)),
             minutes=max(1,round(d.get('length',0)/380)) if d['fmt']=='text' else 0)
    if d['kind']=='article':
        d['intro']=guide.extract(title,sample)
    return d


@lru_cache(maxsize=2)
def _archive(path,stamp):
    # Match the legacy append-override semantics without creating its lock file.
    labels={}
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            try:
                row=json.loads(line)
            except ValueError:
                continue
            if isinstance(row,dict) and row.get('url'):
                labels[row['url']]=row
    return tuple((url,guide.terms(row.get('title') or ''),row['label']) for url,row in labels.items()
                 if row.get('annotator')!='assistant' and row.get('label') in (-1,1))


def local_history():
    base=os.environ.get('DATA_DIR')
    if not base:
        return ()
    path=Path(base)/'data'/'feedback.jsonl'
    try:
        info=path.stat()
        return _archive(path,(info.st_mtime_ns,info.st_size))
    except OSError:
        return ()


def _daily_author(eligible,relevance,date):
    # A prolific author otherwise wins the first slot almost every day.
    # Rotate equally relevant authors, with at most two per topic. The
    # choice needs no impression log and is stable across devices.
    best=max(relevance.values(),default=0)
    leads={}
    for x in sorted(eligible,key=lambda d:(-relevance[d['id']],d['id'])):
        if relevance[x['id']]<best-2.5 or len(leads)>=10:
            break
        if x.get('author') and list(leads.values()).count(x['topic'])<2:
            leads.setdefault(x['author'],x['topic'])
    ordinal=calendar_date.fromisoformat(date).toordinal()
    # Offset each lap to avoid the same first author every weekend.
    cursor=ordinal+(ordinal//len(leads) if len(leads)>2 else 0)
    return (list(leads)[cursor%len(leads)] if leads else ''),best-2.5


def _rank_offers(offers,date,pref,credit,rank,jitter):
    # Book suggestions can include downloads, independently from the ready-only feed.
    eligible=[]
    for d in offers:
        features(d)
        d['dismissed']=False
        d['suggestible']=False
        if not d['filtered'] and not d.get('archive'):
            eligible.append(d)
    # Daily variation is deterministic across devices. A short, readable
    # sample matters more than whether someone added an editorial blurb.
    def book_score(x):
        score=rank(x,vary=False)+1.5*(x.get('language')=='中文')+1.5*bool(x.get('approachable'))
        if x.get('earlyAuthor') and not (x.get('favorite') or x.get('want') or x.get('feedback')):
            score-=3
        elif x.get('short'):
            score+=.5
        if x.get('intro') and not x.get('unlisted'):
            score+=1
        return score
    relevance={x['id']:book_score(x) for x in eligible}
    counts=Counter(x['author'] for x in eligible if x.get('author'))
    def adjusted(x):
        author=x.get('author')
        # One author with 30 short pieces shouldn't get 30 independent
        # chances to beat one equally suitable book by another writer.
        if counts[author]>2 and credit[x['kind'],author]<=0:
            bonus=1.6*jitter({'id':author})+1.55*jitter(x)-min(1,log2(counts[author])*.2)
        else:
            bonus=3.15*jitter(x)
        return relevance[x['id']]+bonus
    weights={x['id']:adjusted(x) for x in eligible}
    lead,threshold=_daily_author(eligible,relevance,date)
    offers.clear()
    topics,authors=Counter(),Counter()
    seen=set()
    # Bound response size independently of the catalogue's size. Include
    # at least one less familiar title in the first turn of the shelf.
    while eligible and len(offers)<36:
        pool=eligible
        if not offers and lead:
            pool=[x for x in eligible if x['author']==lead and relevance[x['id']]>=threshold]
        elif len(offers)==3 and not any(x.get('unlisted') for x in offers):
            pool=[x for x in eligible if x.get('unlisted') and not x.get('earlyAuthor') and x['topic']!='其他'
                  and pref[x['kind'],x['topic']]>=0] or eligible
        pick=max(pool,key=lambda x:weights[x['id']]-3.5*topics[x['topic']]-3*authors[x['author']])
        eligible.remove(pick)
        key=normalized(pick.get('shortTitle') or pick['title'])
        if key in seen:
            continue
        seen.add(key)
        offers.append(pick)
        topics[pick['topic']]+=1
        if pick.get('author'):
            authors[pick['author']]+=1


def preference(d):
    """A title contributes one explicit signal before implicit activity."""
    v=d.get('feedback')
    if v in NEGATIVE:
        return -4 if v=='没兴趣' else 0
    if d.get('stars'):
        return (d['stars']-3)*2
    if v in ('喜欢','收获'):
        return 4
    return 2 if d.get('favorite') else 1 if d.get('want') or d.get('finished') else 0


def recommend(items,date=None,*,reading_order=None,history=(),offers=None):
    date=date or today()
    pref,styles,credit=Counter(),Counter(),Counter()
    explicit=[]
    downranked_titles=set()
    for d in items:
        features(d)
        d['dismissed']=False
        if d.get('archive'):
            d['suggestible']=False
            continue
        kind=d['kind']
        v=d.get('feedback')
        if v in NEGATIVE:
            downranked_titles.add((kind,normalized(d['title'])))
            if d.get('shortTitle'):
                downranked_titles.add((kind,normalized(d['shortTitle'])))
        strength=preference(d)
        if strength:
            if d['topic']!='其他':
                pref[kind,d['topic']]+=strength
            by=d.get('author') or (d['source'] if kind=='article' else None)
            if by:
                credit[kind,by]+=strength/4
            explicit.append((kind,guide.terms(d['title']),strength))
        if d['style'] and (v in ('太啰嗦','不喜欢文风') or v=='喜欢' and not d.get('stars')):
            styles[kind,d['style']]+=1 if v=='喜欢' else -3
    def jitter(d):
        return int(hashlib.sha256((date+d['id']).encode()).hexdigest()[:6],16)/16777216
    old_dislikes={url for url,_,v in history if v<0}
    def rank(d,*,vary=True):
        kind=d['kind']
        base={'群像人生':6,'反转推理':5,'人物纪实':5,'商业兴衰':3,'历史社会':4,
              '行业现场':5,'科学与社会实验':4,'文学故事':4,'心理关系':3,
              '漫画':3,'实用新知':2}.get(d['topic'],0)
        by=d.get('author') or (d['source'] if kind=='article' else None)
        base+=max(-6,min(5,pref[kind,d['topic']]))+max(-4,min(2,styles[kind,d['style']]))
        base+=max(-2,min(2,credit[kind,by]))
        base+= {'短句较多':2,'对话较多':2,'长句较多':-3}.get(d['style'],0)
        words=guide.terms(d['title'])
        similar=sum(weight for k,other,weight in explicit if kind==k and len(words & other)>=2)
        base+=max(-4,min(3,similar))
        if kind=='article':
            # Old technical-news labels are weak evidence, only for overlapping
            # subjects. Never transfer assistant labels to the reader's profile.
            legacy=sum(v for url,other,v in history if len(words & other)>=2)
            base+=max(-1,min(1,legacy))
            if d.get('day')==date:
                base+=1
        if not HAN.search(d['title']) and not d.get('shortTitle'):
            base-=1
        if d.get('stars'):
            base+=preference(d)/2
        elif d.get('feedback') in ('收获','喜欢') or d.get('favorite'):
            base+=2
        # A preference is a weight. It never revokes a readable work, a
        # catalogue match, an arrival notification or the saved place.
        if d.get('feedback') in NEGATIVE:
            base-=9
        elif preference(d)<2:
            if any((kind,normalized(t)) in downranked_titles for t in (d['title'],d.get('shortTitle')) if t):
                base-=3
            if kind=='article' and d.get('url') in old_dislikes:
                base-=2
        return base+(jitter(d)*.65 if vary else 0)
    for d in items:
        if not d.get('archive'):
            d['suggestible']=bool(d['ready'] and not (d.get('position') or d.get('finished') or d['filtered']))
    if offers is not None:
        _rank_offers(offers,date,pref,credit,rank,jitter)
    pool=[d for d in items if d['suggestible']]
    scores={d['id']:rank(d) for d in pool}
    pool.sort(key=lambda d:scores[d['id']],reverse=True)
    # Do not let three stories from the same column occupy the front page.
    # Reorder article slots only. An explicit preference can outweigh variety.
    slots=[i for i,d in enumerate(pool) if d['kind']=='article']
    news=[pool[i] for i in slots]
    columns,subjects=Counter(),Counter()
    for index in slots[:10]:
        current=max(news,key=lambda x:scores[x['id']]-2*columns[x['source']]-1.5*subjects[x['topic']])
        news.remove(current)
        pool[index]=current
        columns[current['source']]+=1
        subjects[current['topic']]+=1
    for index,current in zip(slots[10:],news):
        pool[index]=current
    if reading_order is not None:
        reading_order.extend(x['id'] for x in pool)
    # A diversity slot should not promote a very low score ahead of
    # stronger alternatives. Keep the full reading order accessible.
    if len(pool)>5:
        floor=sorted(scores.values(), reverse=True)[4]
        pool=[x for x in pool if scores[x['id']]>=min(floor,0)]
    chosen=[]
    def choose(candidates,reason):
        for d in candidates:
            if d in chosen or any(norm(x['title'])==norm(d['title']) for x in chosen):
                continue
            if any(x['source']==d['source'] and d['kind']=='article' for x in chosen):
                continue
            if sum(x['topic']==d['topic'] for x in chosen)>=2:
                continue
            d['reason']=reason
            chosen.append(d)
            return True
        return False
    for kind in ('article','book',None):
        choose([d for d in pool if not kind or d['kind']==kind], '合口味')
    while len(chosen)<3 and choose(pool,'合口味'):
        pass
    topics={d['topic'] for d in chosen}
    choose([d for d in pool if d['topic'] not in topics] or pool, '换个角度')
    # Keep one opening for a concrete case. Apply all the same exclusions and
    # diversity caps, including when the most suitable story was already picked.
    if not any(d['topic'] in ('行业现场','科学与社会实验') for d in chosen):
        choose([d for d in pool if d['topic'] in ('行业现场','科学与社会实验')], '换个领域')
    if len(chosen)<5:
        choose(pool,'其他推荐')
    return [x['id'] for x in chosen]
