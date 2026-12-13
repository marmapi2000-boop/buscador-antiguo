import requests, json, io, re
from warcio.archiveiterator import ArchiveIterator

def search(domain, start, end):
    try:
        r=requests.get('https://index.commoncrawl.org/collinfo.json',timeout=15)
        r.raise_for_status()
        indexes=r.json()
    except Exception as e:
        yield 'error',f'Common Crawl: {e}'
        return
    for idx in indexes:
        name=idx.get('id','')
        if not re.fullmatch(r'CC-MAIN-\d{4}-\d+',name) or not start<=int(name[8:12])<=end: continue
        endpoint='https://index.commoncrawl.org/'+name+'-index'
        params={'url':domain,'matchType':'domain','output':'json','filter':['status:200','mime:image/.*']}
        try:
            q=requests.get(endpoint,params={**params,'showNumPages':'true'},timeout=20)
            if q.status_code==404: continue
            q.raise_for_status()
            for page in range(int(q.json()['pages'])):
                with requests.get(endpoint,params={**params,'page':page},timeout=30,stream=True) as resp:
                    if resp.status_code==404: continue
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        if not line: continue
                        x=json.loads(line)
                        if x.get('status')!='200' or not x.get('mime','').startswith('image/'): continue
                        f=x['filename']; o=int(x['offset']); n=int(x['length'])
                        if not f.startswith('crawl-data/') or not 0<n<=25000000: continue
                        yield 'image',('Common Crawl',x['timestamp'],x['url'],f'https://data.commoncrawl.org/{f}#range={o},{n}')
        except Exception as e:
            yield 'error',f'{name}: {e}'

def fetch(link):
    url,range_spec=link.split('#range=')
    o,n=map(int,range_spec.split(','))
    if not url.startswith('https://data.commoncrawl.org/crawl-data/') or not 0<n<=25000000: raise ValueError('Invalid WARC range')
    with requests.get(url,headers={'Range':f'bytes={o}-{o+n-1}'},timeout=(8,25),stream=True) as r:
        if r.status_code!=206: raise ValueError('WARC range unavailable')
        raw=r.raw.read(n+1)
    for record in ArchiveIterator(io.BytesIO(raw)):
        if record.rec_type=='response' and record.http_headers and record.http_headers.get_statuscode()=='200':
            data=record.content_stream().read(25000001)
            if len(data)<=25000000: return data
    raise ValueError('No public image response')
