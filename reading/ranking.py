"""On-device preferences are explicit. Reading position alone never implies a like."""
import hashlib
import re
from collections import Counter

from .store import today
from .library import HAN, norm

TOPICS={
    '行业现场':'从业者|流水线|供应链|网约车|经营者|外卖骑手|一线工人|行业内幕|生产线|调查报道|口述史|创业者|小店老板|工厂调查',
    '科学与社会实验':'演化|人工生命|机器人|仿生|进化|科学发现|群体行为|社会实验|田野调查|自然实验|行为经济|生物学家|实验室|意识之谜|天文学家',
    '群像人生':'群像|一家人|众生|人世间|命运|乡村|家族|平凡的世界|白鹿原|大江大河|乡土|群体|时代|村庄|街坊',
    '反转推理':'凶手|谋杀|推理|推理|悬疑|谜团|嫌疑|案件|侦探|真相|反转|东野|怪谈|悬案',
    '人物纪实':'采访|人物|镜相|亲历|实录|访谈|讲述|口述|回忆|自述|纪录|传记|记者|非虚构|打工|叙述',
    '商业兴衰':'生意|企业|公司|商业|创始|经济|投资|商业|金融|创业|大败局|市场|老板|工厂|品牌|财富',
    '历史社会':'年代|历史|朝代|改革|社会|城市|政治|皇帝|文明|移民|战争|历史|乡绅|史记',
    '心理关系':'心理|关系|自我|焦虑|情绪|爱人|婚姻|亲密|父母|朋友|家庭|沟通|成长|记忆|认知',
    '文学故事':'故事|小说|散文|文学|作家|随笔|余华|王小波|鲁迅|汪曾祺|故事|诗人|荒诞',
    '实用新知':'方法|学习|体验|工具|指南|实践|如何|技术|效率|工作流|操作|技巧|教程'
}
BLOCK=re.compile(r'大模型.{0,6}(训练|架构|推理)|模型内核|显卡|GPU|CUDA|\barxiv\b|LLM.{0,8}(training|inference)|微调|预训练|跑分|论文速递|抽奖|折扣码|限时优惠|开售|促销|会议报名|征稿|早报|入群|招募',re.I)


def features(d):
    title=d['title']
    sample=d.get('excerpt','')[:3600]
    scores={topic: 5*len(re.findall(p,title)) + 2*len(re.findall(p,d['source'])) +
            min(4,len(re.findall(p,sample))) for topic,p in TOPICS.items()}
    topic=max(scores,key=scores.get)
    if not scores[topic]:
        topic='漫画' if d['kind']=='comic' else '其他'
    counts=[len(HAN.findall(t)) for t in re.split('[！。？!?]',sample)]
    lengths=[i for i in counts if i>2]
    avg=sum(lengths)/max(1,len(lengths))
    style=''
    if len(lengths)>=6:
        style='短句较多' if avg<26 else '长句较多' if avg>46 else '叙述平实'
        if len(re.findall('“|「|说：',sample))>=7:
            style='对话较多'
    d.update(topic=topic,style=style,ready=d['fmt'] not in ('listing','wanted'),
             minutes=max(1,round(d.get('length',0)/380)) if d['fmt']=='text' else 0)
    return d


def recommend(items,date=None,*,reading_order=None):
    date=date or today()
    pref=Counter()
    styles=Counter()
    for d in items:
        features(d)
        v=d.get('feedback')
        if v in ('收获','喜欢','没兴趣'):
            pref[d['topic']]+= -3 if v=='没兴趣' else 2
        if d['style'] and v in ('太啰嗦','不喜欢文风','喜欢'):
            styles[d['style']] += 1 if v=='喜欢' else -2
        if d.get('favorite'):
            pref[d['topic']]+=1
    def jitter(d):
        return int(hashlib.sha256((date+d['id']).encode()).hexdigest()[:6],16)/16777216
    def rank(d):
        base={'群像人生':6,'反转推理':5,'人物纪实':5,'商业兴衰':4,'历史社会':4,
              '行业现场':5,'科学与社会实验':4,
              '文学故事':4,'心理关系':3,'漫画':3,'实用新知':2}.get(d['topic'],0)
        base+=max(-5,min(4,pref[d['topic']]))+max(-4,min(2,styles[d['style']]))
        base+= {'短句较多':3,'对话较多':3,'长句较多':-4}.get(d['style'],0)
        if not HAN.search(d['title']): base-=3
        if d['kind']=='article' and d['day']:
            base+= 3 if d['day']==date else 1
        return base+4*jitter(d)
    for d in items:
        # Home suggestions and the new-article row use the same exclusion rules.
        # Explicit searches and the user's own shelf retain the original entry.
        d['dismissed']=d.get('feedback') in ('没兴趣','太啰嗦','不喜欢文风')
        d['suggestible']=bool(d['ready'] and not (d.get('position') or d.get('finished'))
                              and not d['dismissed'] and not BLOCK.search(d['title']))
    pool=[d for d in items if d['suggestible']]
    pool.sort(key=rank,reverse=True)
    if reading_order is not None:
        reading_order.extend(x['id'] for x in pool)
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
        choose(sorted(pool,key=jitter),'试点新鲜的')
    return [x['id'] for x in chosen]
