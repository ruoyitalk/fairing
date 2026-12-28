"""Read immutable originals. Nothing in an archive is extracted onto disk."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import posixpath
import re
import unicodedata
from urllib.parse import unquote
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup
from PIL import Image, ImageOps

EXT = {'.pdf', '.epub', '.cbz'}
PICTURE = re.compile(r'\.(?:png|jpe?g|webp|gif)$', re.I)
HAN = re.compile('[\u3400-\u9fff]')


def norm(text):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', text).casefold())


def file_id(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()[:32]


def member(z, name, limit=12_000_000):
    info = z.getinfo(name)
    if info.file_size > limit or info.flag_bits & 1:
        raise ValueError("Unsupported archive entry")
    return z.read(info)


def xml(z, name):
    data = member(z, name, 4_000_000)
    if re.search(br'<!ENTITY', data, re.I):
        raise ValueError("Unexpected entity")
    return ET.fromstring(data)


def relative(doc, href):
    return posixpath.normpath(posixpath.join(posixpath.dirname(doc), unquote(href.split('#')[0])))


def plain(html):
    soup = BeautifulSoup(html, 'html.parser')
    for tag in soup.select('script,style,svg,noscript,nav,iframe,footer,form'):
        tag.decompose()
    nodes = (soup.body or soup).find_all(['h1','h2','h3','h4','p','li','pre','blockquote'])
    lines = [n.get_text('', strip=False).strip() for n in nodes if not n.find(['p','li'])]
    if not any(lines):
        lines = (soup.body or soup).get_text('\n',strip=True).splitlines()
    return '\n\n'.join(re.sub(r'\s+', ' ', s).strip() for s in lines if s.strip())


class Archive:
    def __init__(self, z, comic=False):
        self.z = z
        self.title = self.author = self.cover = ''
        self.docs = []
        self.labels = {}
        if len(z.infolist()) > 12000:
            raise ValueError("Too many members")
        if comic:
            def order(s):
                return [int(x) if x.isdigit() else x.casefold() for x in re.split(r'(\d+)',s)]
            self.docs = sorted((s for s in z.namelist() if PICTURE.search(s)
                                and not s.startswith('__MACOSX/')),key=order)
            self.cover = self.docs[0]
            return
        opf = xml(z,'META-INF/container.xml').find('.//{*}rootfile').get('full-path')
        root = xml(z,opf)
        self.title = (root.findtext('.//{*}metadata/{*}title') or '').strip()[:160]
        self.author = (root.findtext('.//{*}metadata/{*}creator') or '').strip()[:90]
        manifest = root.findall('.//{*}manifest/{*}item')
        names = {it.get('id'):relative(opf,it.get('href','')) for it in manifest}
        spine = root.find('.//{*}spine')
        self.docs = [names[it.get('idref')] for it in spine.findall('{*}itemref')
                     if names.get(it.get('idref')) in z.NameToInfo]
        if not self.docs:
            raise ValueError("Missing content")
        cover = root.find(".//{*}metadata/{*}meta[@name='cover']")
        if cover is not None:
            self.cover = names.get(cover.get('content'),'')
        for it in manifest:
            f = names[it.get('id')]
            props = it.get('properties','').split()
            if 'cover-image' in props or (not self.cover and 'cover' in f.lower() and PICTURE.search(f)):
                self.cover = f
            if 'nav' in props and f in z.NameToInfo:
                for a in BeautifulSoup(member(z,f,3000000),'html.parser').select('nav a[href]'):
                    self.labels.setdefault(relative(f,a['href']),a.get_text(strip=True)[:80])
        # Some EPUB2 packages only link the jacket from the first XHTML
        # document. Never use a logo or an arbitrary interior illustration.
        if not self.cover or self.cover not in z.NameToInfo or not PICTURE.search(self.cover):
            first = self.docs[0]
            if z.getinfo(first).file_size < 250_000:
                page = BeautifulSoup(member(z,first,250_000),'html.parser')
                pictures = page.find_all(['img','image'])
                if len(pictures)==1 and len(page.get_text(strip=True))<100:
                    node=pictures[0]
                    name=relative(first,node.get('src') or node.get('xlink:href') or node.get('href') or '')
                    if name in z.NameToInfo and PICTURE.search(name):
                        self.cover=name
        toc = names.get(spine.get('toc')) or next((f for f in names.values() if f.endswith('.ncx')),'')
        if toc in z.NameToInfo:
            try:
                for point in xml(z,toc).findall('.//{*}navPoint'):
                    child = point.find('{*}content')
                    label = point.findtext('{*}navLabel/{*}text')
                    if child is not None and label:
                        self.labels.setdefault(relative(toc,child.get('src','')),label.strip()[:80])
            except (ET.ParseError,ValueError):
                pass

    def toc(self):
        return [self.labels.get(doc) or f'第 {i+1} 节' for i,doc in enumerate(self.docs)]

    def text(self, i):
        return plain(member(self.z,self.docs[i],8_000_000))

    def first_text(self, preview):
        """Only discount confirmed front matter. A short preface still counts."""
        for i in range(min(preview, len(self.docs)-1, 8)):
            doc = self.docs[i]
            try:
                if self.z.getinfo(doc).file_size > 32_768:
                    return i
                page = self.text(i)
            except (KeyError, ValueError):
                return i
            if page and page not in (self.title, self.labels.get(doc)):
                return i
        return max(0, min(preview, len(self.docs)-1, 8))

    def picture_pages(self):
        """Follow the spine, not archive order. Keep only embedded page images."""
        pages=[]
        budget=16_000_000
        for doc in self.docs:
            if PICTURE.search(doc):
                pages.append(doc)
                continue
            budget-=self.z.getinfo(doc).file_size
            if budget<0:
                return []
            body=BeautifulSoup(member(self.z,doc),'html.parser')
            if len(plain(str(body)))>90:
                return []
            for tag in body.find_all(['img','image']):
                ref=tag.get('src') or tag.get('xlink:href') or tag.get('href') or ''
                name=relative(doc,ref)
                if name in self.z.NameToInfo and PICTURE.search(name):
                    pages.append(name)
        return pages if 1<len(pages)<=12000 else []

    def sample(self):
        choices = []
        for i in range(min(32,len(self.docs))):
            label = self.labels.get(self.docs[i],'')
            if re.search('封面|版权|目录|扉页|书名页|出版社|广告|封底|出版信息|contents',label,re.I):
                continue
            try:
                snippet = self.text(i)
            except (KeyError,ValueError):
                continue
            if len(snippet)<400:
                continue
            priority = 0 if re.search('前言|推荐|序|导言|代序|致谢',label) else 1
            choices.append((priority,i,snippet[:2200]))
            if sum(c[0] for c in choices)>=2:
                break
        choices.sort(key=lambda c:-c[0])
        return (choices[0][1], '\n'.join(c[2] for c in choices[:2])) if choices else (0,'')


def render_picture(path, page=None, pages=None):
    with ZipFile(path) as z:
        if pages:
            name = pages[0 if page is None else page]
        else:
            book = Archive(z,path.suffix.lower()=='.cbz')
            name = book.cover if page is None else book.docs[page]
        if not name or not PICTURE.search(name):
            raise KeyError('no cover')
        data = member(z,name,24_000_000)
    out = io.BytesIO()
    with Image.open(io.BytesIO(data)) as im:
        if im.width*im.height>32_000_000:
            raise ValueError('Oversize image')
        im.thumbnail((400,600) if page is None else (1800,3600))
        ImageOps.exif_transpose(im).convert('RGB').save(out,format='JPEG',quality=85)
    return out.getvalue()


def describe(p, ident):
    fmt = p.suffix[1:].lower()
    title = re.sub(r'_+',' ',p.stem).strip()
    item = dict(id=ident,kind='comic' if fmt=='cbz' else 'book',fmt=fmt,title=title,
                author='',source='家庭藏书',location=p.name,cover=0,units=0,preview=0,excerpt='')
    if fmt=='pdf':
        return item
    with ZipFile(p) as z:
        a = Archive(z,fmt=='cbz')
        if a.title and norm(a.title) not in ('unknown','untitled','无题','未知'):
            item['title']=a.title
        item.update(author=a.author,units=len(a.docs),cover=int(bool(a.cover and a.cover in z.NameToInfo)))
        if fmt=='epub':
            item['preview'],item['excerpt']=a.sample()
            if not item['excerpt']:
                pages=a.picture_pages()
                if pages:
                    # For scanned EPUBs the body is the local image index, never sent as prose.
                    item.update(units=len(pages),body=json.dumps(pages),cover=1)
    return item
