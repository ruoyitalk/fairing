"""Local editorial picks. No play history, remote profiles or requests on page load."""
from datetime import date, timedelta
from pathlib import Path


# Seerr / TMDB public metadata checked 2026-12-14. These are editorial snapshots,
# not live ratings. A click only opens a title; Seerr owns the actual request.
SHELVES = {
    '群像人生': [
        ('tv/64010', '请回答1988', 8.7, '五户人家住在同一条巷子里。再看一遍，你可能会开始留意父母。'),
        ('movie/505192', '小偷家族', 7.8, '一家人各有秘密，什么才让他们成了一家人？'),
        ('tv/76662', '我的大叔', 8.5, '两个疲惫的人怎样一点点听懂对方。'),
        ('movie/315846', '海街日记', 7.6, '父亲葬礼之后，三姐妹邀请同父异母的妹妹搬来同住。'),
        ('tv/67136', '我们这一天', 8.2, '同一段家庭往事，换个孩子来讲，意思就变了。'),
        ('movie/31439', '活着', 8.3, '时代一变再变，镜头始终跟着一家人。'),
        ('movie/25050', '步履不停', 7.8, '一顿家宴里，最重的话常常说得最轻。'),
        ('movie/374671', '比海更深', 7.2, '一个台风夜，把已经分开的一家人困在同一间屋子里。'),
    ],
    '悬疑反转': [
        ('tv/64840', '信号', 8.1, '一台旧对讲机让两代刑警重新面对同一桩悬案。'),
        ('movie/1124', '致命魔术', 8.2, '两位魔术师为守住秘密，愿意付出什么？'),
        ('tv/99494', '恶之花', 8.3, '追查旧案的刑警开始怀疑最熟悉的那个人。'),
        ('movie/77', '记忆碎片', 8.2, '记忆靠不住时，你会相信自己留下的纸条吗？'),
        ('tv/70523', '暗黑', 8.4, '孩子失踪后，整个小镇几代人的生活连在了一起。'),
        ('movie/11324', '禁闭岛', 8.2, '一座封闭的岛上，连调查的前提都值得怀疑。'),
        ('tv/19885', '神探夏洛克', 8.5, '华生站在现场，看到的东西和搭档完全不同。'),
        ('movie/210577', '消失的爱人', 7.9, '失踪案里的婚姻，随着讲述者更换而变样。'),
    ],
    '人物纪实与改编': [
        ('movie/532753', '我不是药神', 8.2, '药价背后的不同处境，让一个生意人反复改变选择。'),
        ('movie/314365', '聚焦', 7.8, '跟着记者把零散的证词拼成能刊登的调查。'),
        ('movie/77338', '触不可及', 8.3, '一次出人意料的招聘，改变了雇主和护工两个人。'),
        ('tv/87108', '切尔诺贝利', 8.7, '一层层传递的消息，怎么离现场越来越远？'),
        ('movie/1402', '当幸福来敲门', 7.9, '一个单亲父亲要把生计和没有保障的机会排进同一天。'),
        ('movie/242452', '辩护人', 7.8, '一个擅长赚钱的律师，为什么愿意接一桩棘手的案子？'),
        ('movie/205596', '模仿游戏', 8.0, '看一支性格各异的队伍如何一起应对时间压力。'),
        ('movie/453', '美丽心灵', 7.9, '离开数学家的光环，看看他的家庭生活。'),
    ],
    '行当里的门道': [
        ('movie/60308', '点球成金', 7.3, '预算紧的小球队改变选人的指标，谁会重新获得机会？'),
        ('tv/60059', '风骚律师', 8.7, '从找第一位客户开始，看看小律师怎么谋生。'),
        ('movie/318846', '大空头', 7.4, '不同职业的人从不同角落发现同一个问题。'),
        ('tv/197067', '非常律师禹英禑', 8.5, '同一个委托，换一种提问方式会发生什么？'),
        ('movie/16804', '入殓师', 7.9, '一个失去工作的乐手，开始学一门很少有人谈起的手艺。'),
        ('tv/76331', '继承之战', 8.3, '公司董事会和家庭餐桌，哪一边才决定接班人？'),
        ('movie/209764', '恐怖直播', 7.2, '一间直播室里，新闻判断和收视率争抢同一秒。'),
        ('tv/96162', '梨泰院 Class', 8.3, '从一间小店走到连锁经营，谁还愿意留在团队？'),
    ],
    '换个世界': [
        ('tv/95396', '人生切割术', 8.4, '公司和家里的你不共享记忆。省下的时间究竟归谁？'),
        ('tv/82856', '曼达洛人', 8.4, '留意第一季第七集，一个机器人怎样重新学会走路。'),
        ('tv/86831', '爱，死亡和机器人', 8.2, '找《冰河时代》这一小集，一台旧冰箱里出现了文明。'),
        ('tv/42009', '黑镜', 8.3, '看《急转直下》，人人想提高评分，整个社会会变成什么样？'),
        ('movie/152601', '她', 7.8, '一个靠替人写信谋生的人，与操作系统谈起感情。'),
        ('movie/10681', '机器人总动员', 8.1, '重复工作之外，一个小机器人会给自己找到什么乐趣？'),
        ('tv/125988', '末日地堡', 8.2, '一座封闭的地下城靠什么让一代代居民接受同一套规则？'),
        ('movie/333339', '头号玩家', 7.6, '当所有人都生活在虚拟世界里，谁有权改变规则？'),
    ],
}

LABS = ('time', 'life', 'vote', 'road')


def edition(day):
    d = date.fromisoformat(day)
    monday = d - timedelta(days=d.weekday())
    week = (monday - date(2026, 12, 14)).days // 7
    rows = []
    for name, pool in SHELVES.items():
        start = week % len(pool)
        rows.append({'theme': name, 'choices': [
            {'path': path, 'title': title, 'score': score, 'reason': reason}
            for path, title, score, reason in pool[start:] + pool[:start]
        ]})
    return {'week': monday.isoformat(), 'lab': LABS[week % len(LABS)], 'films': rows}


def takeaway(key):
    """Assemble only the public demonstration code. Never serialize a reader or DOM."""
    if key not in LABS:
        raise KeyError(key)
    web = Path(__file__).parent / 'web'
    style = (web / 'lab.css').read_text(encoding='utf-8')
    script = (web / 'lab.js').read_text(encoding='utf-8')
    return f'''<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>试一试 · 离线小实验</title><style>{style}</style>
<body class="lab-offline"><main id="lab"></main>
<script type="module">{script}
mountLab(document.getElementById('lab'), '{key}');</script></body></html>'''
