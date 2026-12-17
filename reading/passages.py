"""Bounded, literal excerpts for discovery. Never call a model or fetch a book."""
from functools import lru_cache
import re
from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError

from . import guide, illustrations, store
from .library import Archive, HAN, norm

_CREDITS = re.compile(
    r'目录|序言|译者序|作者序|出版[社年]|出版发行|图书在版|责任编辑|版权|版次|书号|出品人|'
    r'内容简介|作者[：:]|作者介绍|封面设计|图源|图片来源|摄影[：/]|排版[：:]|ISBN|'
    r'点击|扫码|关注我们|购买链接|折扣|优惠|转发|赞助|二维码|推广|广告|欢迎订阅|全文共|本书|'
    r'用法用量|适应症|不良反应|禁忌|规格[：:]|说明书|药品名称|药物剂量|'
    r'剧透|大结局|凶手(?:竟|原来|就)?是|真凶|真相大白|原来这一切|结局是|谜底|'
    r'www\.|\.com\b|https?:|@|gutenberg|copyright|all rights reserved|'
    r'\b(?:contents|preface|foreword|published by|illustrated by|dedication|translator|spoilers?|subscribe|sign up|advertisement|the killer was)\b',re.I)
_SCENE = re.compile(r'那[天晚年]|第一次|小时候|家里|父亲|母亲|邻居|同事|朋友|老板|那时候|回家|'
                    r'打开|走进|敲门|坐在|推开|站在|抬头|说[，：]|问[，：]|[“「]|'
                    r'\b(?:one day|first time|that night|mother|father|walked|asked|told me|said)\b',re.I)
_TURN = re.compile(r'为什么|究竟|怎么|没想到|竟然|直到|却|从没|偏偏|只有|[?？]|'
                   r'\b(?:but|why|how|never|until|instead)\b',re.I)
_END = re.compile(r'[。？！!?]+[”」』’"\)]*|\.+[”"\)]*(?=\s|$)')
_LEADING = re.compile(r'(?:本文|在本文|本期|以下|编者按|原标题|原文|参考文献|图\d|第.{1,6}[章节回卷]|'
                      r'[\d一二三四五六七八九十]+[、.)]|chapter\b|figure\b|by\b|(?:[一二三四五六七八九十\d]+[\s.]){2})',re.I)


def usable(line):
    if not line or guide._BOILER.search(line) or _CREDITS.search(line) or _LEADING.match(line):
        return False
    if re.match(r'^(?:对此|上述|此外|其中|总而言之|由此|(?:this is why|in addition|however|therefore)\b)',line,re.I):
        return False
    if any(line.count(a)!=line.count(b) for a,b in [('“','”'),('「','」'),('『','』'),('（','）')]):
        return False
    if line.count('"')%2 or line.startswith(('，','：','；','、','。','…','|','【','◆','#','—')):
        return False
    return not (line.count('…')>1 or sum(c.isdigit() for c in line)>len(line)*.24)


@lru_cache(maxsize=256)
def choose(title, opening):
    """One or two consecutive complete sentences, in the author's own order."""
    best,score='',-100
    title_words=guide.terms(title)
    for raw in opening.splitlines():
        paragraph=raw.strip()
        if len(paragraph)<13 or _LEADING.match(paragraph) or guide._BOILER.search(paragraph):
            continue
        start=0
        previous=''
        for mark in _END.finditer(paragraph):
            sentence=paragraph[start:mark.end()]
            start=mark.end()
            for candidate in (sentence,previous+sentence if previous else ''):
                line=candidate.strip()
                if not 13<=len(line)<=148 or not usable(line):
                    continue
                chinese=bool(HAN.search(line))
                if chinese and (len(line)>66 or len(HAN.findall(line))<10):
                    continue
                if not chinese and len(line.split())<8:
                    continue
                if norm(line)==norm(title):
                    continue
                overlap=len(guide.terms(line) & title_words)
                value=2*min(2,overlap)+3*bool(_SCENE.search(line))+3*bool(_TURN.search(line))
                value+=2*bool(guide._POINT.search(line))
                value+=2 if (20<=len(line)<=49 if chinese else 53<=len(line)<=112) else 0
                value-=6*bool(re.match(r'^(?:这[些个种是时]|他|她|它|其|但|那么|此时|所以|然而|于是|当时|而|it |they |she |he |but |this )',line,re.I))
                if not chinese and len(line)>115:
                    value-=3
                if value>score:
                    best,score=line,value
            previous=sentence if sentence.strip() else ''
    return best if score>=0 else ''


def opening(text):
    # Limit how far into the story we can look. Never scan an ending to find a hook.
    end=min(2400,max(160,len(text)//4),len(text)//2)
    return text[:end]


def book_opening(row):
    if row['fmt']=='text':
        return opening(row['body'])
    if row['fmt']!='epub' or row.get('body'):
        return ''
    with ZipFile(store.path_for(row)) as z:
        book=Archive(z)
        start=book.first_text(row['preview'])
        for index in range(start,min(len(book.docs),start+3)):
            text=book.text(index)
            if len(text.strip())>=100 and choose(row['title'],opening(text)):
                return opening(text)
    return ''


def picture(row, before=None):
    for fig in illustrations.lookup(row)[:4]:
        if before is not None and fig['at']>before:
            continue
        if (fig['width']>=540 and fig['height']>=265 and
                1.27<=fig['width']/fig['height']<=2.25 and
                not illustrations.NOISE.search((fig.get('caption') or '')+(fig.get('alt') or ''))):
            return fig
    return None


def enrich(items, order):
    """Only decorate the selected library candidates. Archives never enter the discovery pool."""
    lookup={x['id']:x for x in items}
    books=articles=0
    for key in order:
        item=lookup[key]
        if not item.get('suggestible') or item.get('archive') or item.get('image_pages'):
            continue
        if item['kind']=='article':
            if articles>=16:
                continue
            articles+=1
        elif item['fmt'] in ('epub','text') and books<6:
            books+=1
        else:
            continue
        try:
            row=store.one(key)
            if item['kind']=='article':
                text=opening(row['body'])
                image=picture(row,len(text))
                if image:
                    item['frontFigure']=image
            else:
                text=book_opening(row)
            passage=choose(row['title'],text)
            if passage:
                item['passage']=passage
        except (OSError,ValueError,IndexError,KeyError,ParseError,BadZipFile,RuntimeError):
            continue
