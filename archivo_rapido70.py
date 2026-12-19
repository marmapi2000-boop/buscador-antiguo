"""Public archive search for the experimental mode. No live crawl or browser bypass."""
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from io import BytesIO
from queue import Empty, Queue
import hashlib
import json
from html import unescape
import re
import sqlite3
import time
from urllib.parse import unquote, urljoin, urlsplit

from PIL import Image
import requests
import streamlit as st

WAY = 'https://web.archive.org'
ARQ = 'https://arquivo.pt'
HEADERS = {'User-Agent': 'BuscadorAntiguo/7.0 (public archives)'}
WAIT = (7, 10)
QUICK_WAIT = 5
PAGE = 12
FONTS = ('Arquivo.pt', 'Wayback Machine', 'Common Crawl')
BNE = 'https://bnelab.bne.es/dato/archivo-de-la-web-espanola/'
RASTER = re.compile(r'\.(?:png|jpe?g|webp|gif|avif|bmp|tiff?)(?:$|\?)', re.I)
CAPTURE = re.compile(r'^/(?:web|wayback|noFrame/replay)/(\d{8,14})(?:[a-z_]+)?/(https?://.+)$')
SCOPE = re.compile(r'^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$', re.I)
WAY_PAGE = 64
ARQ_PAGE = 24


def web_url(value, *, old_port=False):
    if not isinstance(value, str) or len(value) > 2500 or re.search(r'[\s\\<>]', value):
        return None
    try:
        p = urlsplit(value)
        if (p.scheme in ('http', 'https') and p.hostname and SCOPE.fullmatch(p.hostname)
                and not (p.username or p.password)
                and (not p.port or (old_port and p.port in (80, 443)))):
            return p
    except ValueError:
        pass
    return None


def scope_url(value):
    p = web_url(value if '://' in value else 'https://' + value)
    if not p or p.query or p.fragment:
        raise ValueError('Escribe un dominio o la URL pública de un perfil, sin parámetros.')
    if re.search(r'(?:^|/)(?:login|logout|private|admin|wp-admin)(?:/|$)', p.path, re.I):
        raise ValueError('Usa la dirección pública de una galería, no una página de acceso.')
    return p.hostname + p.path.rstrip('/')


def in_scope(value, scope):
    p = web_url(value, old_port=True)
    if not p:
        return False
    if not scope:
        return True
    host, _, path = scope.partition('/')
    host = host.removeprefix('www.')
    origin = p.hostname.removeprefix('www.')
    if not (origin == host or origin.endswith('.' + host)):
        return False
    return not path or p.path == '/' + path or p.path.startswith('/' + path + '/')


def archive_url(url, host):
    p = web_url(url)
    if not p or p.hostname != host or not p.path:
        return None
    m = CAPTURE.fullmatch(p.path)
    if not m or not web_url(m[2], old_port=True):
        return None
    # Compare exact service host and enforce https rather than trusting its input URL.
    return 'https://' + host + p.path + ('?' + p.query if p.query else '')


def replay(t, original):
    if re.fullmatch(r'\d{14}', t or '') and web_url(original, old_port=True):
        return WAY + '/web/' + t + 'id_/' + original.split('#', 1)[0]
    return ''


def bounded(url, limit, *, params=None, expected=None, follow_archive=False,
            time_limit=12):
    allowed = {'web.archive.org', 'arquivo.pt'}
    p = web_url(url)
    if not p or p.hostname not in allowed:
        raise ValueError('Destino de archivo no válido')
    host = p.hostname
    deadline = time.monotonic() + time_limit
    for _ in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout('Plazo del archivo agotado')
        timeout = requests.adapters.TimeoutSauce(
            total=remaining, connect=min(WAIT[0], remaining), read=min(WAIT[1], remaining))
        with requests.get(url, params=params, headers=HEADERS, timeout=timeout, stream=True,
                          allow_redirects=False) as response:
            if follow_archive and response.is_redirect:
                new = archive_url(urljoin(url, response.headers['Location']), host)
                if new and new != url:
                    url, params = new, None
                    continue
            response.raise_for_status()
            if response.status_code != 200:
                return None
            if expected and not response.headers.get('Content-Type', '').casefold().startswith(expected):
                return None
            data = bytearray()
            for chunk in response.iter_content(64 * 1024):
                data.extend(chunk)
                if time.monotonic() > deadline:
                    raise requests.Timeout('Plazo del archivo agotado')
                if len(data) > limit:
                    return None
            return bytes(data)
    return None


def text(value):
    return ' '.join(value.split())[:220] if isinstance(value, str) else ''


def date_label(stamp):
    return f'{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}' if re.match(r'^\d{8}', stamp) else ''


def record(source, stamp, original, saved='', page='', title='', context='', page_orig=''):
    return (source, stamp, original, saved, page, text(title) or text(unquote(
        urlsplit(original).path.rsplit('/', 1)[-1])) or 'Imagen sin título',
        text(context) or text(page_orig), page_orig)


def terms(q):
    # Literal, prefix matching only: user punctuation cannot become an FTS operator.
    return ' OR '.join('"' + word + '"*' for word in re.findall(r'[^\W_]+', q.casefold())[:12])


def open_index():
    db = sqlite3.connect(':memory:', check_same_thread=False)
    db.execute('''CREATE TABLE photo(id INTEGER PRIMARY KEY, source TEXT, stamp TEXT,
        original TEXT, saved TEXT, page TEXT, title TEXT, context TEXT, page_orig TEXT,
        state TEXT DEFAULT 'referencia', thumb BLOB, digest TEXT, UNIQUE(source, original))''')
    db.execute('''CREATE VIRTUAL TABLE words USING fts5(title, context, original,
        tokenize='unicode61 remove_diacritics 2')''')
    return db


def remember(db, row):
    with db:
        existing = db.execute('SELECT id, state, saved, page FROM photo WHERE source=? AND original=?',
                              (row[0], row[2])).fetchone()
        if existing:
            ident, state, old_saved, old_page = existing
            if row[3] and not old_saved:
                db.execute('UPDATE photo SET saved=?,stamp=? WHERE id=?',(row[3],row[1],ident))
            if row[4] and not old_page:
                db.execute('UPDATE photo SET page=?, page_orig=?, title=?, context=? WHERE id=?',
                           (row[4], row[7], row[5], row[6], ident))
                db.execute('UPDATE words SET title=?, context=? WHERE rowid=?',
                           (row[5], row[6] + ' ' + unquote(row[7]), ident))
            return ident
        if db.execute('SELECT count(*) FROM photo').fetchone()[0] >= 1800:
            drop = db.execute('SELECT id FROM photo ORDER BY id LIMIT 100').fetchall()
            db.executemany('DELETE FROM words WHERE rowid=?', drop)
            db.executemany('DELETE FROM photo WHERE id=?', drop)
        ident = db.execute('''INSERT INTO photo(source,stamp,original,saved,page,title,context,page_orig)
                          VALUES (?,?,?,?,?,?,?,?)''', row).lastrowid
        db.execute('INSERT INTO words(rowid,title,context,original) VALUES (?,?,?,?)',
                   (ident, row[5], row[6] + ' ' + unquote(row[7]), unquote(row[2])))
        return ident


def search(db, q, scope, provider_ids=()):
    fields = '''p.id,p.source,p.stamp,p.original,p.saved,p.page,p.title,p.context,p.page_orig,
                p.state,p.digest'''
    if q:
        if not terms(q):
            return []
        rows = list(db.execute(f'''SELECT {fields} FROM words JOIN photo p ON p.id=words.rowid
             WHERE words MATCH ? ORDER BY rank, p.stamp DESC''', (terms(q),)))
        ids = sorted(set(provider_ids) - {row[0] for row in rows})[:500]
        if ids:
            rows.extend(db.execute(f'SELECT {fields} FROM photo p WHERE p.id IN ('
                                   + ','.join('?' for _ in ids) + ')', ids))
    else:
        rows = db.execute(f'SELECT {fields} FROM photo p ORDER BY p.stamp DESC')
    found = []
    seen = set()
    for r in rows:
        if not (in_scope(r[3], scope) or (r[8] and in_scope(r[8], scope))):
            continue
        found.append(r)
    # Display each verified photo once, never let a reference hide a verified copy.
    order = {'publica': 0, 'archivada': 1, 'referencia': 2}
    for r in sorted(found, key=lambda x: order[x[9]]):
        if r[3] in seen or (r[10] and r[10] in seen):
            continue
        seen.add(r[3])
        if r[10]:
            seen.add(r[10])
        yield r


def arq_rows(q, scope, batch, *, time_limit=12):
    import json
    params = {'q': q, 'maxItems': ARQ_PAGE, 'offset': batch * ARQ_PAGE}
    if scope:
        params['siteSearch'] = scope.partition('/')[0]
    data = bounded(ARQ + '/imagesearch', 900_000, params=params, time_limit=time_limit)
    if not data:
        raise ValueError('No se pudo leer la respuesta de Arquivo.pt')
    obj = json.loads(data)
    for it in obj.get('responseItems', []):
        orig, page_orig = it.get('imgSrc', ''), it.get('pageURL', '')
        if not web_url(orig, old_port=True) or not (in_scope(orig, scope) or in_scope(page_orig, scope)):
            continue
        saved = archive_url(it.get('imgLinkToArchive'), 'arquivo.pt') or ''
        page = archive_url(it.get('pageLinkToArchive'), 'arquivo.pt') or ''
        name = next((text(it.get(x)) for x in ('imgCaption','imgAlt','imgTitle','pageTitle')
                     if text(it.get(x))), '')
        yield record(FONTS[0], str(it.get('imgTstamp', '')), orig, saved, page, name,
                     it.get('pageTitle', ''), page_orig)


def arquivo_pages(q, scope, batch, queue, quick=False):
    """Use public full-text results and read two archived HTML pages per batch."""
    params = {'q':q,'maxItems':12,'offset':12*batch,'type':'html'}
    if scope:
        params['siteSearch'] = scope.partition('/')[0]
    doc = bounded(ARQ+'/textsearch', 450_000, params=params, time_limit=QUICK_WAIT if quick else 12)
    if not doc:
        raise ValueError('Respuesta incompleta de Arquivo.pt')
    results = []
    for it in json.loads(doc).get('response_items',[]):
        origin = it.get('originalURL')
        stamp = str(it.get('tstamp',''))
        link = archive_url(it.get('linkToArchive'),'arquivo.pt')
        raw = archive_url(it.get('linkToOriginalFile'),'arquivo.pt')
        if not (link and in_scope(origin,scope) and re.fullmatch(r'\d{14}',stamp)
                and 'html' in str(it.get('mimeType','')).lower()):
            continue
        description = unescape(re.sub(r'<[^>]+>', ' ', str(it.get('snippet',''))))
        results.append((origin, stamp, link, raw, it.get('title',''), description))
    queue.put(('rows',[record(FONTS[0],t,u,'',link,title,summary,u)
                       for u,t,link,_,title,summary in results]))
    if quick:
        return
    for origin, stamp, link, raw, title, summary in results[:2]:
        if not raw:
            continue
        data = bounded(raw,1_600_000,expected='text/html',follow_archive=True)
        if not data:
            continue
        g = Gallery()
        g.feed(data.decode('utf-8','replace'))
        images = []
        for ref, alt in g.images[:45]:
            orig = urljoin(origin,ref).split('#',1)[0]
            if not web_url(orig,old_port=True):
                continue
            candidate = archive_url(orig,'arquivo.pt')
            if candidate:
                parts = urlsplit(candidate)
                capture = CAPTURE.fullmatch(parts.path)
                orig = capture[2]+('?' + parts.query if parts.query else '')
            else:
                candidate = archive_url(ARQ+'/wayback/'+stamp+'im_/'+orig,'arquivo.pt')
            if candidate:
                images.append(record(FONTS[0],stamp,orig,candidate,link,alt or title,summary,origin))
        if images:
            queue.put(('rows',images))


def arquivo_domain(scope,batch,queue,quick=False):
    # The Arquivo CDX endpoint does not support a numeric offset. Walk distinct date intervals.
    last = time.gmtime().tm_year
    if batch and last-3*(batch-1)<1996:
        return
    params = {'url':scope,'output':'json','matchType':'prefix' if '/' in scope else 'domain',
              'filter':['=status:200','~mime:image/.*'],'limit':80,'collapse':'urlkey'}
    if batch:
        hi=last-3*(batch-1)
        params.update({'from':max(1996,hi-2),'to':hi})
    doc = bounded(ARQ+'/wayback/cdx',600_000,params=params,time_limit=QUICK_WAIT if quick else 12)
    if doc is None:
        raise ValueError('Respuesta incompleta de Arquivo.pt')
    if not doc:
        return
    rows = []
    for line in doc.splitlines():
        if not line.strip():
            continue
        it = json.loads(line)
        orig,t = it.get('url') or it.get('original'),str(it.get('timestamp',''))
        if not in_scope(orig,scope) or not re.fullmatch(r'\d{14}',t):
            continue
        saved = archive_url(ARQ+'/wayback/'+t+'im_/'+orig,'arquivo.pt')
        if saved:
            rows.append(record(FONTS[0],t,orig,saved))
    if rows:
        queue.put(('scoped-rows',rows))


def common_job(scope,batch,queue):
    import archivo_common70 as cc
    try:
        index, records = cc.records_for(scope,batch)
        rows = [record(FONTS[2],str(it['timestamp']),it['url'],it['stored_range'],index)
                for it in records if in_scope(it.get('url'),scope)
                and re.fullmatch(r'\d{14}',str(it.get('timestamp','')))]
        queue.put(('rows',rows))
        if index:
            release = re.search(r'CC-MAIN-(\d{4}-\d{2})',index)
            if release:
                queue.put(('info','Common Crawl: muestra del índice '+release[1].replace('-','/ semana ')+'.'))
        return ''
    except (requests.RequestException, ValueError, TypeError, OSError) as exc:
        return error_label(exc)


def cdx(scope, *, kind, cursor='', limit=WAY_PAGE, page_number=0, quick=False):
    import json
    if kind == 'galería':
        params = dict(url=scope, matchType='exact', output='json', fl='timestamp,original',
                      limit=limit, filter=['statuscode:200','mimetype:text/html'], collapse='digest')
        # Exact galleries can use an offset without repeating prior results.
        params['offset'] = page_number * limit
    else:
        params = dict(url=scope, matchType='prefix' if '/' in scope else 'domain',
                      output='json', fl='timestamp,original', limit=limit,
                      filter=['statuscode:200','mimetype:image/.*'], showResumeKey='true',
                      collapse='urlkey')
        if cursor:
            params['resumeKey'] = cursor
    data = bounded(WAY + '/cdx/search/cdx', 600_000, params=params, time_limit=QUICK_WAIT if quick else 12)
    if data is None:
        raise ValueError('Respuesta incompleta de Wayback')
    if not data:
        return [], ''
    result = json.loads(data)
    records, next_cursor = [], ''
    for line in result[1:]:
        if isinstance(line,list) and len(line) == 2:
            stamp, original = line
            if replay(stamp, original) and in_scope(original,scope):
                records.append((stamp, original))
        elif isinstance(line,list) and len(line) == 1 and isinstance(line[0],str):
            next_cursor = line[0][:600]
    return records, next_cursor


class Gallery(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ''
        self.in_title = False
        self.images, self.pages = [], []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == 'title':
            self.in_title = True
        if tag == 'img':
            for key in ('data-defer-src','data-src','data-original','src'):
                if d.get(key):
                    self.images.append((d[key], d.get('alt') or d.get('title') or ''))
                    break
        if tag == 'a' and d.get('href'):
            if RASTER.search(d['href']):
                self.images.append((d['href'], d.get('title') or ''))
            elif (d.get('rel') == 'next' or
                  re.search(r'/page\d+/?(?:$|\?)|[?&]page=\d+|/(?:albums|sets|galerias?|galleries)/',
                            d['href'], re.I)):
                self.pages.append(d['href'])

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title = text(self.title + ' ' + data)


def from_gallery(original, stamp):
    raw = replay(stamp, original)
    data = bounded(raw, 2_500_000, expected='text/html', follow_archive=True) if raw else None
    if not data:
        return [], []
    parser = Gallery()
    parser.feed(data.decode('utf-8','replace'))
    def resolved(ref):
        u = urljoin(original, ref).split('#',1)[0]
        if (p := web_url(u, old_port=True)) and p.hostname == 'web.archive.org':
            m = CAPTURE.fullmatch(p.path)
            if m:
                return m[2] + ('?' + p.query if p.query else '')
        return u
    sources = {}
    page = WAY + '/web/' + stamp + '/' + original
    for ref, title in parser.images[:200]:
        img = resolved(ref)
        saved = replay(stamp, img)
        if saved:
            sources.setdefault(img, record(FONTS[1], stamp, img, saved, page, title,
                                           parser.title, original))
    return list(sources.values()), [resolved(ref) for ref in parser.pages[:24]]


def way_job(scope, batch, state, queue):
    # Independent CDX and gallery coverage. A provider error must not discard the other results.
    deadline = time.monotonic() + 38
    errors = []
    added = []
    cursor, gallery_done, assets_done = state
    if not assets_done:
        try:
            rows, next_cursor = cdx(scope, kind='imagen', cursor=cursor)
            added.extend(record(FONTS[1], t, u, replay(t,u)) for t,u in rows)
            assets_done = not next_cursor or next_cursor == cursor
            if assets_done and len(rows) >= WAY_PAGE:
                errors.append('El índice de imágenes no ofreció un cursor utilizable.')
            cursor = next_cursor
        except (requests.RequestException, ValueError) as e:
            errors.append(error_label(e))
    if added:
        queue.put(('rows', added))
    try:
        roots = [scope] if '/' in scope else [scope + '/']
        if not gallery_done:
            captures, _ = cdx(roots[0], kind='galería', limit=5, page_number=batch)
            extras = {}
            for stamp, original in captures:
                if time.monotonic() > deadline:
                    errors.append('Tanda de galerías parcial por tiempo de espera.')
                    break
                rows, pages = from_gallery(original, stamp)
                if rows:
                    queue.put(('rows', rows))
                for page in pages:
                    if in_scope(page, scope) and page not in extras:
                        extras[page] = stamp
            # Follow at most three public pagination/album links in each batch.
            for page, _ in list(extras.items())[:3]:
                if time.monotonic() > deadline:
                    errors.append('Algunas páginas de galería quedaron sin consultar.')
                    break
                # CDX indexes the current link separately; use the HTML as seen in the archive.
                matches, _ = cdx(page, kind='galería', limit=2)
                for stamp, original in matches:
                    if time.monotonic() > deadline:
                        break
                    rows, _ = from_gallery(original, stamp)
                    if rows:
                        queue.put(('rows', rows))
            gallery_done = len(captures) < 5
    except (requests.RequestException, ValueError) as e:
        errors.append(error_label(e))
    queue.put(('way-state', (cursor, gallery_done, assets_done)))
    return ' · '.join(dict.fromkeys(errors))


def way_index_job(scope, batch, state, queue, gallery=False):
    """Query one public index; never open captures or download thumbnails here."""
    cursor, _, _ = state
    try:
        if gallery:
            root = scope if '/' in scope else scope + '/'
            captures, _ = cdx(root, kind='galería', limit=5, page_number=batch, quick=True)
            queue.put(('rows', [
                record(FONTS[1], t, u, page=WAY+'/web/'+t+'/'+u,
                       title='Página archivada', page_orig=u) for t, u in captures
            ]))
            queue.put(('way-gallery', len(captures) < 5))
        else:
            captures, next_cursor = cdx(scope, kind='imagen', cursor=cursor, quick=True)
            queue.put(('rows', [record(FONTS[1], t, u, replay(t,u)) for t,u in captures]))
            done = not next_cursor or next_cursor == cursor
            queue.put(('way-assets', (next_cursor, done)))
            if done and len(captures) >= WAY_PAGE:
                return 'El índice de imágenes no ofreció un cursor utilizable.'
        return ''
    except (requests.RequestException, ValueError, TypeError) as exc:
        return error_label(exc)


def error_label(exc):
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return 'Respuesta del archivo HTTP ' + str(exc.response.status_code)
    if isinstance(exc, requests.Timeout):
        return 'El archivo no respondió a tiempo'
    return 'Respuesta incompleta del archivo'


def preview(row):
    saved, original = row[4], row[3]
    try:
        if row[1] == FONTS[2]:
            from archivo_common70 import payload
            data = payload(saved, original)
        elif archive_url(saved,'web.archive.org') or archive_url(saved,'arquivo.pt'):
            data = bounded(saved, 2_000_000, expected='image/', follow_archive=True, time_limit=9)
        else:
            return 'referencia', None, None
        if not data:
            return 'referencia', None, None
        with Image.open(BytesIO(data)) as photo:
            if photo.width * photo.height > 20_000_000:
                return 'referencia', None, None
            photo.thumbnail((440,440))
            out = BytesIO()
            photo.convert('RGB').save(out, 'JPEG', quality=79, optimize=True)
        state = 'archivada'
        # Direct checks only to the fixed, public Flickr image CDN, with no redirects.
        # Other original hosts remain explicitly unverified rather than being fetched by the server.
        p = web_url(original, old_port=True)
        if p and p.hostname in ('live.staticflickr.com','staticflickr.com','static.flickr.com',
                                *(f'farm{i}.staticflickr.com' for i in range(1,10))) and re.fullmatch(
                                    r'/\d+/\d+_[a-f0-9]+(?:_[a-z0-9]+)?\.(?:jpg|jpeg|png|webp|gif)',
                                    p.path, re.I):
            try:
                with requests.get('https://live.staticflickr.com'+p.path, headers=HEADERS,
                                  timeout=(2,3), allow_redirects=False, stream=True) as resp:
                    if resp.status_code == 200 and resp.headers.get('Content-Type','').startswith('image/'):
                        if next(resp.iter_content(65536), b''):
                            state = 'publica'
            except requests.RequestException:
                pass
        return state, out.getvalue(), hashlib.sha256(data).hexdigest()
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code in (403,429,503):
            return 'restricted', None, str(error.response.status_code)
        return 'referencia', None, None
    except (requests.RequestException, ValueError, OSError, EOFError, Image.DecompressionBombError):
        return 'referencia', None, None


@st.cache_resource(show_spinner=False)
def pool():
    return ThreadPoolExecutor(max_workers=8, thread_name_prefix='archivo-publico')


def send_arq(q, scope, batch, queue, quick=False):
    try:
        queue.put(('rows', list(arq_rows(q,scope,batch,time_limit=QUICK_WAIT if quick else 12))))
        return ''
    except (requests.RequestException, ValueError, TypeError) as e:
        return error_label(e)


def reply_arq(job, *args):
    try:
        job(*args)
        return ''
    except (requests.RequestException,ValueError,TypeError) as e:
        return error_label(e)


def launch(snapshot, q, scope, mode):
    snapshot.update(queue=Queue(), workers={}, checks={}, checked=set(), errors=[], state=mode)
    job = snapshot['queue']
    if mode == 'search':
        batch = snapshot['batch']
        quick = snapshot.get('quick', False)
        snapshot['way-at-start'] = snapshot['way']
        if q:
            snapshot['workers'][FONTS[0]+' · imágenes'] = pool().submit(send_arq, q, scope, batch, job, quick)
            snapshot['workers'][FONTS[0]+' · páginas'] = pool().submit(
                reply_arq,arquivo_pages,q,scope,batch,job,quick)
        if scope:
            snapshot['workers'][FONTS[0]+' · capturas por URL'] = pool().submit(
                reply_arq,arquivo_domain,scope,batch,job,quick)
            if quick:
                _, gallery_done, assets_done = snapshot['way']
                if not assets_done:
                    snapshot['workers'][FONTS[1]+' · imágenes'] = pool().submit(
                        way_index_job,scope,batch,snapshot['way'],job)
                if not gallery_done:
                    snapshot['workers'][FONTS[1]+' · páginas'] = pool().submit(
                        way_index_job,scope,batch,snapshot['way'],job,True)
            else:
                snapshot['workers'][FONTS[1]] = pool().submit(
                    way_job, scope, batch, snapshot['way'], job)
                snapshot['workers'][FONTS[2]] = pool().submit(common_job,scope,batch,job)


def read_job(snapshot, db, q, scope):
    # Only the Streamlit session touches SQLite, worker threads pass data by queue.
    for source, future in list(snapshot['workers'].items()):
        if future.done():
            try:
                issue = future.result()
                if issue:
                    snapshot['errors'].append(source+': '+issue)
            except Exception:
                snapshot['errors'].append(source+': la consulta quedó incompleta.')
            del snapshot['workers'][source]
    try:
        while True:
            kind, body = snapshot['queue'].get_nowait()
            if kind == 'way-state':
                snapshot['way'] = body
            elif kind == 'way-gallery':
                cursor, _, assets_done = snapshot['way']
                snapshot['way'] = (cursor, body, assets_done)
            elif kind == 'way-assets':
                _, gallery_done, _ = snapshot['way']
                snapshot['way'] = (body[0], gallery_done, body[1])
            elif kind == 'info':
                snapshot.setdefault('info',set()).add(body)
            elif kind in ('rows', 'scoped-rows'):
                for row in body:
                    ident = remember(db, row)
                    if row[0] == FONTS[0] and kind == 'rows':
                        snapshot['ids'].add(ident)
    except Empty:
        pass
    for ident, f in list(snapshot['checks'].items()):
        if f.done():
            try:
                status, thumb, digest = f.result()
                if status == 'restricted':
                    match = db.execute('SELECT source FROM photo WHERE id=?',(ident,)).fetchone()
                    if match and match[0] not in snapshot['blocked']:
                        snapshot['blocked'].add(match[0])
                        snapshot['errors'].append(f'{match[0]}: verificación detenida (HTTP {digest}).')
                if thumb:
                    with db:
                        db.execute('UPDATE photo SET state=?, thumb=?, digest=? WHERE id=?',
                                   (status, thumb, digest, ident))
                        # Cap stored thumbnails as well as the metadata count.
                        db.execute('''UPDATE photo SET thumb=NULL, digest=NULL, state='referencia'
                                      WHERE id IN (SELECT id FROM photo WHERE thumb IS NOT NULL
                                      ORDER BY id DESC LIMIT -1 OFFSET 180)''')
            except Exception:
                pass  # The unverified reference stays visible.
            del snapshot['checks'][ident]
    # In quick search, results are links first; verification is an explicit action.
    budget = 0 if snapshot.get('quick') and snapshot['state'] == 'search' else 18
    available = min(3-len(snapshot['checks']), budget-len(snapshot['checked']))
    if available > 0:
        rows = search(db, q, scope, snapshot['ids'])
        for row in rows:
            ident, source = row[:2]
            if row[9] != 'referencia' or not row[4] or source in snapshot['blocked']:
                continue
            if any(e.startswith(source+':') and f'HTTP {code}' in e
                   for e in snapshot['errors'] for code in (403,429,503)):
                snapshot['blocked'].add(source)
                continue
            if ident in snapshot['attempted'] or ident in snapshot['checked']:
                continue
            snapshot['checked'].add(ident)
            snapshot['attempted'].add(ident)
            snapshot['checks'][ident] = pool().submit(preview,row)
            available -= 1
            if not available:
                break
    return bool(snapshot['workers'] or snapshot['checks'])


def display(snapshot, db, q, scope):
    if snapshot['state'] != 'done':
        pending = read_job(snapshot, db, q, scope)
        if not pending:
            snapshot['state'] = 'done'
            st.rerun()
    rows = list(search(db,q,scope,snapshot['ids']))
    verified = [x for x in rows if x[9] == 'archivada']
    live = [x for x in rows if x[9] == 'publica']
    refs = [x for x in rows if x[9] == 'referencia']
    status = (f'{len(verified)} copias archivadas verificadas · '
              f'{len(live)} originales de imagen aún públicos · {len(refs)} referencias')
    if snapshot['state'] != 'done':
        action = 'Consultando índices… ' if snapshot.get('quick') and snapshot['state'] == 'search' else 'Ampliando el índice y comprobando imágenes… '
        st.info(action + status)
    else:
        st.write(status)
    if snapshot['errors']:
        st.warning('Cobertura parcial. ' + ' · '.join(snapshot['errors']))
    for info in sorted(snapshot.get('info',())):
        st.caption(info)
    if not rows:
        if snapshot['state'] == 'done':
            st.caption('No hay coincidencias verificadas en esta tanda. No significa que la foto no exista.')
        return
    names = ['Copias archivadas', 'Originales aún públicos', 'Referencias sin foto comprobada']
    sections = (verified,live,refs)
    order = (2,0,1) if snapshot.get('quick') and not (verified or live) else (0,1,2)
    tabs = st.tabs([names[i] for i in order])
    for i, tab in zip(order,tabs):
        section = sections[i]
        with tab:
            if i == 0:
                st.caption('Se abrió una copia en el archivo. No implica que el original esté borrado.')
            elif i == 1:
                st.caption('El archivo original de imagen respondió públicamente en el CDN de Flickr.')
            else:
                st.caption('El archivo solo devolvió una referencia o aún no se pudo abrir la imagen.')
            if not section:
                st.caption('Nada en esta sección por ahora.')
                continue
            key = f'__fast_page{snapshot["token"]}:{i}'
            total = (len(section)-1)//PAGE+1
            if st.session_state.get(key, 1) > total:
                st.session_state[key] = total
            page = st.number_input('Página', min_value=1, max_value=total, value=1,
                                   disabled=total == 1, key=key)
            visible = section[(page-1)*PAGE:page*PAGE]
            for j in range(0,len(visible),2):
                for box,x in zip(st.columns(2), visible[j:j+2]):
                    with box:
                        if i < 2:
                            thumb = db.execute('SELECT thumb FROM photo WHERE id=?',(x[0],)).fetchone()
                            if thumb and thumb[0]:
                                st.image(thumb[0], width='stretch')
                        st.text(x[6])
                        st.caption(' · '.join(filter(None,(x[1],date_label(x[2])))))
                        if x[1] == FONTS[2]:
                            if thumb := db.execute('SELECT thumb FROM photo WHERE id=?',(x[0],)).fetchone():
                                if thumb[0]:
                                    st.download_button('Descargar miniatura',thumb[0],file_name='imagen-archivada.jpg',
                                                       mime='image/jpeg',key=f"fast_cc_{snapshot['token']}_{x[0]}")
                            if x[5]:
                                st.link_button('Ver registro de Common Crawl', x[5])
                        else:
                            if x[4]:
                                st.link_button('Abrir copia archivada' if i < 2 else 'Comprobar enlace', x[4])
                            if x[5]:
                                st.link_button('Abrir página archivada', x[5])


def show():
    st.subheader('Archivo rápido')
    st.caption('Busca en archivos públicos por palabra, alias o dominio. Sin frase exacta. La cobertura depende de cada archivo.')
    with st.form('fast_archive_start'):
        word = st.text_input('Palabra o alias', max_chars=120, placeholder='Ej.: Lisboa')
        target = st.text_input('Dominio o URL de perfil (opcional)', max_chars=240,
                               placeholder='Ej.: www.flickr.com/photos/jorgedeandres/')
        quick = st.checkbox('Modo exprés de archivos', value=True,
                            help='Primero muestra enlaces de Wayback y Arquivo.pt. Para buscar también dentro de galerías y probar Common Crawl, desactívalo.')
        submit = st.form_submit_button('Buscar en archivos')
    ctx = st.session_state.get('__fast_archive70')
    if ctx is None:
        ctx = {'db': open_index(), 'history': {}, 'selected': None}
        st.session_state['__fast_archive70'] = ctx
    if submit:
        try:
            q = word.strip()
            scope = scope_url(target.strip()) if target.strip() else ''
            if not (terms(q) or scope):
                raise ValueError('Escribe una palabra o un dominio para buscar.')
        except ValueError as exc:
            st.warning(str(exc))
            return
        key = (q,scope,quick)
        ctx['selected'] = key
        if key not in ctx['history']:
            data = dict(batch=0,way=('',False,False),ids=set(),attempted=set(),
                        blocked=set(), token=time.monotonic_ns(),quick=quick)
            ctx['history'][key] = data
            if len(ctx['history']) > 20:
                ctx['history'].pop(next(iter(ctx['history'])))
            launch(data,q,scope,'search')
    if ctx['selected'] is None:
        st.caption('Exprés: enlaces sin esperar a cargar miniaturas. Modo completo: explora galerías, verifica imágenes y consulta muestras de Common Crawl.')
        return
    q,scope,*_ = ctx['selected']
    data = ctx['history'][ctx['selected']]
    with st.expander('Otros buscadores y archivos'):
        st.caption('Estos buscadores sirven para descubrir enlaces. Sus resultados no se cuentan como fotos archivadas.')
        host, _, section = scope.partition('/')
        hint = q or (unquote(section.rsplit('/',1)[-1]) if section else '')
        query = ' '.join(filter(None,(hint, 'site:'+host if host else '')))
        from urllib.parse import urlencode
        for label, base, param, extras in (
                ('Google España','https://www.google.es/search','q',{}),
                ('Bing','https://www.bing.com/images/search','q',{}),
                ('DuckDuckGo','https://duckduckgo.com/','q',{'ia':'images','iax':'images'}),
                ('Brave Search','https://search.brave.com/images','q',{})):
            st.link_button(label,base+'?'+urlencode({param:query,**extras}))
        st.link_button('España · colecciones del Archivo de la Web Española (BNE)',BNE)
        st.caption('Las copias de las recolecciones masivas de la BNE se consultan en sus instalaciones.')
    if data['state'] == 'done':
        st.caption('Índice privado de esta sesión. Las consultas nuevas tardan más que las repetidas.')
        if data.get('quick'):
            st.caption('Son referencias del índice, no imágenes verificadas. Pulsa «Comprobar más imágenes» para cargar miniaturas.')
        col1,col2=st.columns(2)
        with col1:
            if st.button('Consultar otra tanda', key='fast_archive_more'):
                data['batch']+=1
                launch(data,q,scope,'search')
        with col2:
            if st.button('Comprobar más imágenes', key='fast_archive_verify'):
                launch(data,q,scope,'verify')
        if data['errors'] and st.button('Reintentar esta tanda',key='fast_archive_retry'):
            data['blocked'].clear()
            data['attempted'].clear()
            if data.get('quick'):
                data['way'] = data.get('way-at-start',data['way'])
            launch(data,q,scope,'search')
    @st.fragment(run_every=1.5 if data['state'] != 'done' else None)
    def results():
        display(data,ctx['db'],q,scope)
    results()
