"""Resolve a server-owned catalogue ID to files from a known public provider."""
from pathlib import Path
import hashlib
import io
import json
import re
import shutil
import time
from urllib.parse import quote, urljoin, urlsplit
from zipfile import ZipFile, ZIP_STORED
from PIL import Image
from bs4 import BeautifulSoup
import requests

from .catalogue import AGENT, PG, PC, IA, LICENSE, public
from .library import xml

LIMIT=160*1024*1024


class Unavailable(Exception):
    """No supported edition is available at this time."""


class Cancelled(Exception):
    pass


def transfer(url,hosts,target,check,limit=LIMIT,archive=False,report=None):
    start=time.monotonic()
    size=0
    for _ in range(5):
        check()
        u=urlsplit(url)
        if u.scheme!='https' or not (u.netloc in hosts or (archive and
                re.fullmatch(r'[a-z0-9.-]+\.archive\.org',u.netloc))):
            raise Unavailable('来源地址不匹配')
        with requests.get(url,headers=AGENT,stream=True,timeout=(5,18),allow_redirects=False) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers['Location'])
                continue
            if r.status_code in (401,403,404,410,451):
                raise Unavailable('来源暂未开放此版本')
            r.raise_for_status()
            if r.status_code!=200:
                raise ValueError('Unexpected partial response')
            expected=int(r.headers.get('Content-Length',0))
            if expected>limit:
                raise Unavailable('文件超过单次获取上限')
            for chunk in r.iter_content(65536):
                check()
                if time.monotonic()-start>210:
                    raise TimeoutError()
                size+=len(chunk)
                if size>limit:
                    raise Unavailable('文件超过单次获取上限')
                target.write(chunk)
                if report:
                    total=expected if not r.headers.get('Content-Encoding') else 0
                    report(size,total,'bytes')
            if not size or (expected and not r.headers.get('Content-Encoding') and size!=expected):
                raise ValueError('Incomplete transfer')
            return size
    raise Unavailable('获取路径无效')


def small(url,hosts,check,limit=4_000_000):
    data=io.BytesIO()
    transfer(url,hosts,data,check,limit)
    return data.getvalue()


def validate_epub(path,ref):
    with ZipFile(path) as z:
        if len(z.infolist())>12000 or sum(x.file_size for x in z.infolist())>450_000_000:
            raise ValueError('Unexpected archive size')
        root=xml(z,'META-INF/container.xml').find('.//{*}rootfile')
        opf=xml(z,root.get('full-path'))
        rights=opf.findtext('.//{*}metadata/{*}rights') or ''
        if not rights.strip().casefold().startswith('public domain in the usa'):
            raise Unavailable('未确认此版本可公开下载')
        ids=[str(e.text or '') for e in opf.findall('.//{*}metadata/{*}identifier')]
        if not any(re.search(r'gutenberg\.org/(?:ebooks/)?'+re.escape(ref)+r'/?$',s) for s in ids):
            raise ValueError('Wrong edition')
        if z.testzip() is not None:
            raise ValueError('Damaged EPUB')


def book(row,path,check,report=None):
    ref=row['ref']
    if not ref.isdecimal():
        raise ValueError('Invalid book ID')
    for i,base in enumerate(['https://'+PG+'/cache/epub/','https://mirror.cs.odu.edu/gutenberg-epub/']):
        try:
            with path.open('wb') as out:
                transfer(f'{base}{ref}/pg{ref}-images.epub',{urlsplit(base).netloc},out,check,report=report)
            break
        except (requests.RequestException,Unavailable,TimeoutError):
            if i:
                raise
    validate_epub(path,ref)
    return ''


def comic_pages(row,check):
    if row['origin']=='xkcd':
        ref=row['ref']
        if not ref.isdecimal():
            raise ValueError()
        info=json.loads(small('https://xkcd.com/'+ref+'/info.0.json',{'xkcd.com'},check))
        if str(info['num'])!=ref or urlsplit(info['img']).netloc!='imgs.xkcd.com':
            raise ValueError()
        return [info['img']],str(info.get('alt',''))[:950]
    slug=row['ref']
    m=re.fullmatch(r'ep(\d+)_[-\w]+',slug)
    if not m:
        raise ValueError('Unknown episode')
    raw=small(public(row)['url'],{PC},check)
    doc=BeautifulSoup(raw,'html.parser',from_encoding='utf-8')
    pages={}
    for img in doc.select('img'):
        for attr in ('src','data-src'):
            u=urljoin('https://'+PC+'/',img.get(attr,''))
            match=re.fullmatch('/0_sources/'+re.escape(slug)+r'/low-res/cn_[-\w]+_E(\d+)P(\d+)\.(?:png|jpg|webp)',urlsplit(u).path)
            if match and match[1]==m[1] and int(match[2])>0:
                pages[int(match[2])]=u
    if not 2<=len(pages)<=90 or sorted(pages)!=list(range(1,len(pages)+1)):
        raise Unavailable('本集暂时没有连续完整的中文图页')
    return [pages[i] for i in sorted(pages)],''


def comic(row,path,check,report=None):
    urls,caption=comic_pages(row,check)
    remaining=LIMIT
    previous_width=None
    info=public(row)
    with ZipFile(path,'w',compression=ZIP_STORED) as z:
        for i,url in enumerate(urls,1):
            data=small(url,{'imgs.xkcd.com'} if row['origin']=='xkcd' else {PC},check,min(remaining,23_000_000))
            remaining-=len(data)
            with Image.open(io.BytesIO(data)) as img:
                ext={'JPEG':'jpg','PNG':'png','WEBP':'webp','GIF':'gif'}.get(img.format)
                # Pepper&Carrot numbers a full-width closing strip as the last
                # page (e.g. episode 1, 1200 by 24). Keep it in the original order.
                strip=(row['origin']=='pepper' and i==len(urls) and i>=3
                       and img.width==previous_width and img.width>=600 and img.height>=16)
                if not ext or img.width*img.height>32_000_000 or (min(img.size)<70 and not strip):
                    raise ValueError('Invalid page')
                img.load()
                previous_width=img.width
            z.writestr(f'{i:03}.{ext}',data)
            if report:
                report(i,len(urls),'pages')
        z.writestr('credits.txt','\n'.join((row['title'],row['author'],info['source'],info['url'],caption)))
    return caption


def archive(row,path,check,report=None):
    ref=row['ref']
    if not re.fullmatch('[a-zA-Z0-9_-][a-zA-Z0-9_.-]{1,119}',ref):
        raise ValueError('Invalid identifier')
    meta=json.loads(small('https://archive.org/metadata/'+ref,{IA},check))
    fields=meta['metadata']
    if (fields.get('identifier')!=ref or not LICENSE.fullmatch(str(fields.get('licenseurl','')))
            or str(fields.get('access-restricted-item','')).lower() in ('1','true','yes')
            or fields.get('mediatype')!='texts' or not re.fullmatch(r'18\d\d|19[0-2]\d|1930',str(fields.get('year') or fields.get('date',''))[:4])):
        raise Unavailable('来源没有确认公开下载权限')
    files=[f for f in meta['files'] if f.get('format')=='Text PDF' and
           f.get('name','').lower().endswith('.pdf') and not f.get('private') and
           0<int(f.get('size') or 0)<LIMIT and re.fullmatch('[a-f0-9]{40}',f.get('sha1',''))]
    if len(files)!=1:
        raise Unavailable('尚无唯一可用的完整 PDF 版本')
    f=files[0]
    url=f'https://archive.org/download/{ref}/'+quote(f['name'],safe='')
    with path.open('wb') as out:
        transfer(url,{IA},out,check,archive=True,report=report)
    with path.open('rb') as data:
        if data.read(5)!=b'%PDF-':
            raise ValueError('Invalid PDF')
        data.seek(0)
        if hashlib.file_digest(data,'sha1').hexdigest()!=f['sha1']:
            raise ValueError('PDF checksum mismatch')
    return ''


def fetch(row,path,check,report=None):
    if shutil.disk_usage(path.parent).free<2*1024**3:
        raise Unavailable('本地空间不足，已暂停获取')
    fn={'pg':book,'pepper':comic,'xkcd':comic,'ia':archive}[row['origin']]
    return fn(row,path,check,report)
