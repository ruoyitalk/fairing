"""Extract only title, byline, reference and announcement date from public book lists."""
import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from . import catalogue

WRITER='https://www.chinawriter.com.cn'
SCNU='https://lib.scnu.edu.cn'
FUDAN='https://library.fudan.edu.cn'
ZSIT='https://lib.zsit.edu.cn'
FJNU='https://cuc.fjnu.edu.cn'
ACCESSIONS={'zsit':ZSIT,'fjnu':FJNU}
BULLETINS={
    'writer':('中国作家网 · 新作快读',WRITER+'/404058/'),
    'scnu':('华南师大图书馆 · 新书导读',SCNU+'/news/peixunjiangzuo/'),
    'fudan':('复旦大学图书馆 · 中文新书推荐',FUDAN+'/52/list.htm'),
    'zsit':('绍兴理工学院图书馆 · 新增馆藏',ZSIT+'/zy/zhzy1/xstb.htm'),
    'fjnu':('福建师大协和学院图书馆 · 新增馆藏',FJNU+'/tsg/561/list.htm'),
}
WRITER_LINK=re.compile(r'/n1/(\d{4})/(\d{2})(\d{2})/c\d+-\d+\.html')
GUIDE_LINK=re.compile(r'/news/peixunjiangzuo/(\d{4})/(\d{2})(\d{2})/\d+\.html')
MONTH_LINK=re.compile(r'/[a-f0-9]{2}/[a-f0-9]{2}/c42831a\d+/page\.htm')


def html(raw):
    return BeautifulSoup(raw,'html.parser',from_encoding='utf8')


def column(provider,raw):
    from . import market
    site,pattern=(WRITER,WRITER_LINK) if provider=='writer' else (SCNU,GUIDE_LINK)
    results=[]
    for link in html(raw).select('a[href]'):
        path=urljoin(site,link['href']).removeprefix(site)
        match=pattern.fullmatch(path)
        if not match:
            continue
        text=' '.join(link.stripped_strings)
        if provider=='writer':
            # Require a signed book entry, never an adjacent review or an advert.
            book=re.fullmatch(r'《([^《》]+)》\s+(.{1,80}?)\s*(?:著|主编|编著)',text)
            if not book or not link.select_one('span'):
                continue
            title,author=book.groups()
        else:
            book=re.fullmatch(r'.{0,24}新书导读\s*[|｜·：:]\s*《([^《》]+)》',text)
            if not book:
                continue
            title,author=book[1],''
        day=date(*map(int,match.groups())).isoformat()
        results.append(market.entry(provider,path,title,author,'书讯',day))
    return results


def monthly_link(raw):
    links=[]
    for a in html(raw).select('a[href]'):
        path=a['href']
        title=re.match(r'(20\d\d)年(\d{1,2})月中文新书推荐',a.get_text(strip=True))
        if title and MONTH_LINK.fullmatch(path):
            links.append((path,date(int(title[1]),int(title[2]),1).isoformat()[:7]))
    if links:
        return max(links,key=lambda pair:pair[1])
    raise ValueError('Missing monthly book list')


def monthly(raw,month):
    from . import market
    records=[]
    title=author=''
    for p in html(raw).select('.wp_articlecontent p'):
        strong=''.join(a.get_text(strip=True) for a in p.select('strong'))
        text=p.get_text('',strip=True)
        if strong:
            title,author=strong,''
            text=text.removeprefix(strong)
        if not title:
            continue
        if not author and re.search(r'[(（](著|编|撰|作|主编)',text):
            author=re.split('[(（]',text)[0]
        match=re.fullmatch(r'【ISBN】(97[89]\d{10})',re.sub(r'[\s-]','',text))
        if match and author and len(author)<70:
            records.append(market.entry('fudan',match[1],title,author,'书讯',month))
            title=author=''
    return records


def accessions(raw,provider='zsit'):
    """Only dated book bulletins. One issue can have multiple distinct parts."""
    site=ACCESSIONS[provider]
    index=BULLETINS[provider][1]
    links=set()
    for a in html(raw).select('a[href]'):
        link=urljoin(index,a['href'])
        label=a.get_text(strip=True)
        if provider=='fjnu':
            path=re.fullmatch(re.escape(site)+r'/tsg/(20\d\d)/(\d\d)(\d\d)/c561a\d+/page\.htm',link)
            if not path or not re.fullmatch(r'图书馆20\d\d年\d{1,2}月新书\d+册(?:[（(][上中下][)）])?',label):
                continue
            day=date(*map(int,path.groups()))
        else:
            title=re.fullmatch(r'20\d\d年\d{1,2}月新书\s*\[(20\d\d-\d\d-\d\d)\]',label)
            if not title or not re.fullmatch(re.escape(site)+r'/info/1079/\d+\.htm',link):
                continue
            day=date.fromisoformat(title[1])
        links.add((day.isoformat(),link[len(site):]))
    if not links:
        raise ValueError('Missing dated accessions')
    return sorted(links,reverse=True)


def accession_titles(raw,day,path,provider='zsit'):
    from . import market
    # Chinese Library Classification. Use the public fiction, reportage,
    # essay and biography rows only. The date refers to the bulletin.
    start={'I24':'小说','I25':'纪实','I26':'散文','K82':'人物','K83':'人物'}
    result=[]
    for tr in html(raw).select('tr'):
        fields=[td.get_text(strip=True) for td in tr.find_all('td',recursive=False)]
        if len(fields)!=(5 if provider=='fjnu' else 6) or not fields[0].isdigit():
            continue
        _,code,title,credit,publisher=fields[:5]
        category=start.get(code[:3])
        if re.match(r'I[3-7]\d{2}\.4',code):
            category='小说'
        if not category or not title or re.search('教材|姓名录|论文集|练习册',title):
            continue
        author=re.sub(r'(?:\[著\]|编著|著|编|主编)$','',credit).strip()
        ref=path+'#'+fields[0]
        result.append(market.entry(provider,ref,title,author,category,day,publisher=publisher))
    return result


def update(provider,version):
    from . import market
    raw=catalogue.fetch_index(BULLETINS[provider][1])
    if provider in ACCESSIONS:
        links=accessions(raw,provider)
        latest=links[0][0]
        checked,_,parts=version.partition('|')
        if checked>latest:
            raise ValueError('Earlier library bulletin')
        # Detect a second instalment published on the same day. Keep the
        # previous month on the small monthly list when starting empty.
        paths={path for day,path in links if day==latest}
        if len(paths)>4:
            raise ValueError('Unexpected list size')
        if provider=='fjnu':
            newest=latest+'|'+'|'.join(sorted(paths))
            pending=[(latest,p) for p in sorted(paths) if latest>checked or p not in parts.split('|')]
        else:
            newest=latest
            pending=[(day,p) for day,p in links[:2] if day>checked]
        rows=[]
        for day,path in pending:
            batch=accession_titles(catalogue.fetch_index(ACCESSIONS[provider]+path),day,path,provider)
            if len(batch)<3:
                raise ValueError('Incomplete library bulletin')
            rows.extend(batch)
        market.install(provider,newest,rows or None)
    elif provider=='fudan':
        path,month=monthly_link(raw)
        if version>month:
            raise ValueError('Earlier library bulletin')
        rows=None if version==month else monthly(catalogue.fetch_index(FUDAN+path),month)
        market.install(provider,month,rows)
    else:
        market.install(provider,'column',column(provider,raw))
