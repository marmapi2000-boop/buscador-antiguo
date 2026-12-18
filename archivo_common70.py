"""Small public Common Crawl lookups, using bounded WARC range reads."""
from functools import lru_cache
import gzip
from io import BytesIO
import json
import re
from urllib.parse import urlsplit, urlencode

import requests

INDEX = 'https://index.commoncrawl.org'
DATA = 'https://data.commoncrawl.org'
WAIT = (8, 10)
MAX = 2_000_000
UA = {'User-Agent':'BuscadorAntiguo/7.0 (public archives)', 'Accept-Encoding':'identity'}
COLLECTION = re.compile(r'CC-MAIN-20\d\d-\d\d')
PATH = re.compile(r'/crawl-data/CC-MAIN-20\d\d-\d\d/segments/[0-9.]+/warc/[A-Za-z0-9._-]+\.warc\.gz')
RANGE = re.compile(r'(\d{1,15}):(\d{1,7})')


def get(url, *, params=None, byte_range=None, limit=MAX, no_match_ok=False):
    headers = dict(UA)
    if byte_range:
        start, length = byte_range
        headers['Range'] = f'bytes={start}-{start+length-1}'
    with requests.get(url, params=params, headers=headers, timeout=WAIT, stream=True,
                      allow_redirects=False) as response:
        if no_match_ok and response.status_code == 404:
            return b''
        response.raise_for_status()
        if response.status_code != (206 if byte_range else 200):
            raise ValueError('Respuesta inesperada de Common Crawl')
        if byte_range and not re.fullmatch(
                f'bytes {start}-{start+length-1}/(?:\\d+|\\*)',
                response.headers.get('Content-Range','')):
            raise ValueError('Rango de Common Crawl no válido')
        content = bytearray()
        for block in response.iter_content(64*1024):
            content.extend(block)
            if len(content) > limit:
                raise ValueError('Archivo demasiado grande')
        if byte_range and len(content) != length:
            raise ValueError('Registro de Common Crawl incompleto')
        return bytes(content)


@lru_cache(maxsize=1)
def collection_samples():
    rows = json.loads(get(INDEX+'/collinfo.json',limit=350_000))
    yearly = {}
    for it in rows:
        key = it.get('id', '')
        if COLLECTION.fullmatch(key):
            yearly.setdefault(int(key[8:12]), key)
    ids = list(sorted(yearly.values()))
    # One release per year. Interleave older and newer years.
    return tuple(ids[i//2 if i%2 else -(i//2+1)] for i in range(len(ids)))


def location(row):
    filename = '/' + str(row.get('filename','')).lstrip('/')
    fields = f"{row.get('offset','')}:{row.get('length','')}"
    m = RANGE.fullmatch(fields)
    if m and PATH.fullmatch(filename) and 0 < int(m[2]) <= MAX:
        return DATA+filename+'#'+fields
    return ''


def records_for(scope, batch):
    samples = collection_samples()
    if batch >= len(samples):
        return '', []
    release = samples[batch]
    endpoint = INDEX+'/'+release+'-index'
    params = {'url':scope,'matchType':'prefix' if '/' in scope else 'domain',
              'output':'json','filter':['status:200','~mime:image/.*'],'limit':28,
              'collapse':'urlkey'}
    body = get(endpoint,params=params,limit=250_000,no_match_ok=True)
    records = []
    for line in body.splitlines()[:28]:
        row = json.loads(line)
        if str(row.get('status')) != '200' or not str(row.get('mime','')).startswith('image/'):
            continue
        link = location(row)
        if link:
            row['stored_range'] = link
            records.append(row)
    trace = endpoint + '?' + urlencode(params, doseq=True)
    return trace, records


def payload(link, original):
    p = urlsplit(link)
    m = RANGE.fullmatch(p.fragment)
    if ('https://'+p.netloc != DATA or p.scheme!='https' or p.query or not m
            or not PATH.fullmatch(p.path) or not 0 < int(m[2]) <= MAX):
        raise ValueError('Localizador de Common Crawl no válido')
    start,length = map(int,m.groups())
    raw = get(DATA+p.path, byte_range=(start,length),limit=length)
    with gzip.GzipFile(fileobj=BytesIO(raw)) as zipped:
        record = zipped.read(MAX+100_001)
    if len(record) > MAX+100_000:
        raise ValueError('Registro descomprimido demasiado grande')
    header, sep, body = record.partition(b'\r\n\r\n')
    if not sep or not header.startswith(b'WARC/'):
        raise ValueError('Registro archivado ilegible')
    fields = dict((k.strip().lower(),v.strip()) for line in header.split(b'\r\n')[1:]
                  for k, sep, v in [line.partition(b':')] if sep)
    if (fields.get(b'warc-type') != b'response'
            or fields.get(b'warc-target-uri',b'').decode('utf-8','replace').strip('<>') != original):
        raise ValueError('El registro no corresponde a la URL solicitada')
    http, sep, data = body.partition(b'\r\n\r\n')
    if not (sep and re.match(br'^HTTP/\d(?:\.\d)? 200\b',http)
            and re.search(br'(?im)^Content-Type:\s*image/',http)):
        raise ValueError('El archivo no guardó una respuesta de imagen')
    # Never render an HTML error, redirect, or partial transfer as a verified photograph.
    if len(data) > MAX:
        raise ValueError('Imagen archivada demasiado grande')
    return data
