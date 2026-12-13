import re, html
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit,urldefrag
import requests

IMAGE=re.compile(r'\.(?:jpe?g|png|webp|gif|avif|bmp|tiff?)(?:[?#]|$)',re.I)
CSS=re.compile(r'url\(\s*["\']?([^)"\']+)',re.I)
LITERAL=re.compile(r'["\']([^"\'\s<>]+\.(?:jpe?g|png|webp|gif|avif)(?:\?[^"\'\s<>]*)?)["\']',re.I)
class Parser(HTMLParser):
    def __init__(self):
        super().__init__();self.images=set();self.links=set()
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        for k,v in attrs:
            if not v: continue
            if k in ('srcset','data-srcset'):
                self.images.update(x.strip().split()[0] for x in v.split(',') if x.strip())
            elif (tag in ('img','source') and k in ('src','data-src','data-original','data-lazy-src')) or IMAGE.search(v):
                self.images.add(v)
            elif (tag=='a' and k=='href') or (tag=='script' and k=='src') or (tag=='link' and k=='href' and 'stylesheet' in a.get('rel','')): self.links.add(v)
            elif k=='style': self.images.update(CSS.findall(v))
        if tag=='meta' and a.get('property') in ('og:image','twitter:image') and a.get('content'): self.images.add(a['content'])

def explore(domain,t,original):
    todo=[original];seen=set();images=set()
    root=domain.removeprefix('www.')
    def normalize(base,v):
        v=html.unescape(v.strip()).replace('\\/','/')
        v=re.sub(r'^(?:https?://web\.archive\.org)?/web/\d+[a-z_]*/','',v)
        u=urldefrag(urljoin(base,v))[0]
        return u if urlsplit(u).scheme in ('http','https') and urlsplit(u).hostname else ''
    while todo:
        page=todo.pop()
        if page in seen: continue
        seen.add(page)
        try:
            with requests.get('https://web.archive.org/web/'+t+'id_/'+page,timeout=(8,20),stream=True) as r:
                r.raise_for_status()
                if not any(x in r.headers.get('Content-Type','').lower() for x in ('html','text/','javascript','json','xml')): continue
                body=r.raw.read(4000000,decode_content=True).decode(r.encoding or 'utf-8',errors='replace')
            p=Parser();p.feed(body)
            p.images.update(CSS.findall(body));p.images.update(LITERAL.findall(body.replace('\\/','/')))
            for v in p.images:
                u=normalize(page,v)
                if u and u not in images:
                    images.add(u)
                    yield ('Wayback galería',t,u,'https://web.archive.org/web/'+t+'id_/'+u)
            for v in p.links:
                u=normalize(page,v)
                host=urlsplit(u).hostname or ''
                if u and (host==root or host.endswith('.'+root)) and u not in seen and not IMAGE.search(u):
                    if not re.search(r'\.(?:pdf|zip|mp4|mp3)(?:[?#]|$)',u,re.I): todo.append(u)
        except (requests.RequestException,ValueError,OSError): continue
