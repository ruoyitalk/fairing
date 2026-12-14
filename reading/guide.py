"""Local, extractive previews. No model, network or reading history needed."""
from collections import Counter
from functools import lru_cache
import re

from .library import HAN, norm

# A mention in a personal story is not a reason to hide it. Require an
# unambiguous headline or multiple independent technical / promotional cues.
_MED_TITLE = re.compile(
    r'药企|药物|药品|处方药|药价|新药|适应[症证]|临床试验|制药|靶向|抗癌药|疗效|用法用量|'
    r'CAR[- ]?T\b|carvykti|\b(?:pharma(?:ceutical)?s?|dosage|medications?|clinical trials?)\b|'
    r'(?:cancer|medical) diagnosis|(?:辉瑞|强生|诺华|阿斯利康).{0,35}(?:TCE|新药|药|疗法|猛攻)',re.I)
_MED_BODY = re.compile(
    r'药物|药品|用法用量|不良反应|剂量|处方|药企|临床试验|治疗组|适应[症证]|靶点|抗体|获批上市|疗效|'
    r'\b(?:medication|dosage|drug trials?|contraindications?|clinical trials?|pharmaceuticals?)\b',re.I)
_PRODUCT = re.compile(
    r'旗舰(?:版|机)|首发评测|样张|影像旗舰|首销|开箱|品牌发布会|购买链接|众测招募|优惠券|'
    r'(?:小米|vivo|oppo|荣耀|华为|手机|iPhone|三星|一加).{0,36}(?:人像|质感|旗舰|实测|影像|评测|体验报告)|'
    r'(?:实测|评测|上手).{0,12}(?:手机|电脑|耳机|旗舰)|\b(?:sponsored post|product review|hands-on review)\b',re.I)
_EVENT = re.compile(r'征文|征集令|大赛.{0,12}(?:启动|揭晓|获奖|报名)|(?:获奖|入围)名单|奖金邀请|招标公告|征集启事|招聘启事')
_MODEL = re.compile(
    r'(?:模型|芯片|显卡).{0,12}(?:基准测试|榜单|参数量|评测)|(?:OpenAI|Anthropic|GPT[-\d.]+|Gemini|Claude).{0,32}(?:发布|跑分|打分|上线|评测|评级)|'
    r'\b(?:jagged agi|language model training|llm benchmarks?|model weights|inference benchmarks?)\b',re.I)
_BOILER = re.compile(
    r'原题|转载|编辑[丨｜|：:]|撰文[丨｜|：:]|责任编辑|文[丨｜|：:]|图[丨｜|：:]|本文来源|扫码|公众号|版权所有|'
    r'本文为|文字整理|对谈嘉宾|主持人为|活动嘉宾|作者简介|嘉宾介绍|讲席教授|特聘教授|本文整理自|出版时间|责任编辑|'
    r'商务合作|添加微信|本文首发|阅读原文|本文系|编者按[：:]?$|发布于|出品[丨｜|：:]|点击[此这]|https?://|'
    r'\b(?:subscribe|newsletter|read more|sign up|download the app|this episode|welcome back|photo by|click here|listen to|paid subscribers?)\b',re.I)
_TERMS = re.compile(r'[\u3400-\u9fff]{2,}|[a-zA-Z]{4,}')
_GENERIC = {'自己','一个','这个','我们','他们','这样','什么','没有','就是','that','with','this','from','have','about','there','their','they','which','when','were','what','more','your','into','would','will','than'}
_POINT = re.compile(r'从.+到|因为|发现|之后|原来|如何|背后|为什么|结果|调查|决定|改变|走访|经历|却|导致|'
                    r'\b(?:found|because|explains?|turned|rebuilt|transformed|built|became|managed|demonstrates?|discovered|instead|how|changed|despite|reveals?|researchers)\b',re.I)


def subject_filter(item):
    if item['kind']!='article':
        return ''
    title=item['title']
    text=item.get('excerpt','')[:1500]
    cues=_MED_BODY.findall(text)
    if _MED_TITLE.search(title) or (len(cues)>=4 and len({s.lower() for s in cues})>=2):
        return '医药资讯'
    if _PRODUCT.search(title) or re.search(r'本文为.{0,10}(?:商业合作|品牌推广)|本文由.{0,20}赞助|paid partnership',text,re.I):
        return '产品推广'
    if _EVENT.search(title):
        return '活动公告'
    if _MODEL.search(title):
        return '模型动态'
    return ''


def terms(text):
    result=set()
    for group in _TERMS.findall(text.lower()):
        if HAN.search(group):
            result.update(group[i:i+2] for i in range(len(group)-1))
        else:
            result.add(group)
    return result-_GENERIC


@lru_cache(maxsize=512)
def extract(title,excerpt):
    """Choose a representative sentence, keeping its source wording."""
    title_terms=terms(title)
    candidates=[]
    counts=Counter()
    for raw in re.split(r'\n+|(?<=[。！？])(?=[^”」』])|(?<=[.!?])\s+',excerpt[:3600]):
        line=' '.join(raw.split())
        if not line or _BOILER.search(line) or norm(line)==norm(title):
            continue
        chinese=bool(HAN.search(line))
        if len(line)<(14 if chinese else 38):
            continue
        words=terms(line)
        if not words:
            continue
        counts.update(words)
        candidates.append((line,chinese,words))
    best=''
    score=-100
    for idx,(line,chinese,words) in enumerate(candidates):
        limit=86 if chinese else 180
        value=2*min(4,len(words & title_terms)) + min(4,sum(counts[t]>1 for t in words))
        value+=2 if _POINT.search(line) else 0
        value+=max(0,1.5-idx*.25)
        if chinese and len(line)<=58 or not chinese and len(line)<=125:
            value+=1
        value-=3 if len(line)>limit else 0
        value-=4 if re.match(r'^(?:[他她它]们?[在说是也的，]|这[些次样个]|但是|而且|不过|其中|“|[0-9]{1,2}[.、]|(?:it|they|he|she|but|this|however|and)\b)',line,re.I) else 0
        if line[-1] not in '。！？.!?”」』':
            value-=2
        if line.startswith(('本文','以下是','本期','本次','本周','今天我们','编者按','原标题')):
            value-=6
        if value>score:
            score=value
            best=line
            if len(best)>limit:
                end=max((best.rfind(mark,limit//2,limit) for mark in ('，','；','。',' ')),default=-1)
                best=best[:end if end>0 else limit].rstrip()+'…'
    return best
