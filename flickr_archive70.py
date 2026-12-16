"""Keyword discovery of public Flickr copies, not a deletion-status checker."""
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from io import BytesIO
import re
from urllib.parse import quote, urlsplit

import requests
import streamlit as st
from PIL import Image

PAGE_SIZE = 12
FLICKR = 'https://www.flickr.com'
WAYBACK = 'https://web.archive.org'
ARQUIVO = 'https://arquivo.pt'
PHOTO = re.compile(r'/photos/[\w.@%-]{1,99}/(\d{3,})(?:/|$)', re.ASCII)
CDN_PHOTO = re.compile(r'(?:https?:)?//(?:[a-z0-9-]+\.)*(?:staticflickr\.com|static\.flickr\.com)/\d+/(\d{3,})_[0-9a-f]{5,}(?:_[a-z0-9]+)?\.(?:jpg|jpeg|png|webp)(?![\w.])', re.I)
CAPTURE = re.compile(r'^/web/(\d{14})(?:[a-z_]+)?/(https?://.+)$')
TIMEOUT = (5, 14)
HEADERS = {'User-Agent':'BuscadorAntiguo/7.0'}


def http_url(value):
    if not isinstance(value, str) or re.search(r'[\s\\<>]',value):
        return None
    try:
        p = urlsplit(value)
        if p.scheme in ('http','https') and p.hostname and not p.username and not p.password and not p.port:
            return p
    except ValueError:
        pass
    return None


def flickr_url(value):
    p = http_url(value)
    return p if p and p.hostname in ('www.flickr.com', 'flickr.com') else None


def archive_link(value, image=False):
    p = http_url(value)
    if not p or p.hostname != 'arquivo.pt':
        return None
    match = re.match(r'^/(?:wayback|noFrame/replay)/(\d{14})(?:[a-z_]+)?/(https?://.+)$', p.path)
    if not match:
        return None
    origin = http_url(match[2])
    if not origin:
        return None
    if image:
        if not (origin.hostname in ('static.flickr.com','staticflickr.com') or origin.hostname.endswith(('.static.flickr.com','.staticflickr.com'))):
            return None
    elif not flickr_url(match[2]):
        return None
    return ARQUIVO + p.path + ('?'+p.query if p.query else '')


def as_text(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()[:180]
        if isinstance(value, list):
            text = as_text(*(x for x in value if isinstance(x,str)))
            if text: return text
    return ''


def stamp(value):
    if isinstance(value,str) and re.match(r'^\d{8}',value):
        return f'{value[:4]}-{value[4:6]}-{value[6:8]}'
    return ''


def remote_json(endpoint, params):
    r = requests.get(endpoint, params=params, timeout=TIMEOUT,headers=HEADERS)
    r.raise_for_status()
    obj = r.json()
    if not isinstance(obj,dict): raise ValueError('Respuesta inesperada')
    return obj


@st.cache_data(ttl=900,max_entries=180,show_spinner=False)
def arquivo(q, page, images):
    endpoint = '/imagesearch' if images else '/textsearch'
    limit=PAGE_SIZE if images else 20
    params={'q':q,'siteSearch':'flickr.com' if images else 'www.flickr.com','maxItems':limit}
    if page: params['offset']=page*limit
    obj = remote_json(ARQUIVO+endpoint,params)
    key = 'responseItems' if images else 'response_items'
    records = obj.get(key)
    if not isinstance(records,list): raise ValueError('Faltan resultados')
    found = {}
    for row in records:
        if not isinstance(row,dict): continue
        p = flickr_url(row.get('pageURL' if images else 'originalURL'))
        if not p: continue
        saved_page = archive_link(row.get('pageLinkToArchive' if images else 'linkToArchive'))
        if images:
            image = archive_link(row.get('imgLinkToArchive'), image=True)
            if not image: continue
            k = as_text(row.get('imgDigest')) or image
            found.setdefault(k,(as_text(row.get('imgAlt'),row.get('imgTitle'),row.get('pageTitle')) or 'Imagen de Flickr',
                                stamp(row.get('imgTstamp')),image,saved_page))
        elif saved_page:
            found.setdefault(p.path.rstrip('/'),(as_text(row.get('title')) or 'Página de Flickr',
                              stamp(row.get('tstamp')),None,saved_page))
    return list(found.values()),bool(records and obj.get('nextPage' if images else 'next_page'))


@st.cache_data(ttl=900,max_entries=120,show_spinner=False)
def archived_preview(url):
    # Only use actual image bytes served by the public archive, never by Flickr live.
    if not archive_link(url,image=True):
        return None
    try:
        with requests.get(url,timeout=(4,5),headers=HEADERS,allow_redirects=False,stream=True) as resp:
            if resp.status_code!=200 or not resp.headers.get('Content-Type','').lower().startswith('image/'):
                return None
            data=bytearray()
            for chunk in resp.iter_content(65536):
                data.extend(chunk)
                if len(data)>2000000:
                    return None
        with Image.open(BytesIO(data)) as im:
            if im.width*im.height>20000000: return None
            im.thumbnail((720,720))
            out=BytesIO()
            im.convert('RGB').save(out,format='JPEG',quality=84)
            return out.getvalue()
    except (requests.exceptions.RequestException, OSError, ValueError, Image.DecompressionBombError):
        return None


def tag_url(q):
    # Flickr's public tag URLs compact whitespace in multiword tags.
    tag = ''.join(c for c in q.casefold() if c.isalnum() or c in '-_')
    return FLICKR+'/photos/tags/'+quote(tag,safe='')+'/' if tag else None


def wayback_refs(markup, capture):
    # Captures have used both ordinary links and escaped inline Flickr data.
    markup = unescape(markup.replace(r'\/', '/'))
    assets = {}
    for m in CDN_PHOTO.finditer(markup):
        u=m[0]
        if u.startswith('//'): u='https:'+u
        assets.setdefault(m[1],u)
    seen=set()
    found=[]
    for m in PHOTO.finditer(markup):
        ident=m[1]
        if ident in seen: continue
        seen.add(ident)
        path=m[0].rstrip('/')+'/'
        photo=WAYBACK+'/web/'+capture+'/'+FLICKR+path
        asset=assets.get(ident)
        replay=WAYBACK+'/web/'+capture+'id_/'+asset if asset else None
        found.append((ident,photo,replay))
        if len(found)>=18: break
    return found


@st.cache_data(ttl=900,max_entries=80,show_spinner=False)
def wayback(q):
    tag = tag_url(q)
    if not tag: return [],None,None,None
    timeline=WAYBACK+'/web/*/'+tag
    data=remote_json('https://archive.org/wayback/available',{'url':tag,'timestamp':'20140101'})
    snapshots=data.get('archived_snapshots',{})
    if not isinstance(snapshots,dict): raise ValueError('Captura inválida')
    item=snapshots.get('closest',{})
    if not isinstance(item,dict) or not item.get('available'):
        return [],None,None,timeline
    p=http_url(item.get('url'))
    m=CAPTURE.fullmatch(p.path) if p and p.hostname=='web.archive.org' else None
    origin=flickr_url(m[2]) if m else None
    if not origin or origin.path.rstrip('/')!=urlsplit(tag).path.rstrip('/'):
        return [],None,None,timeline
    when=m[1]
    normal=WAYBACK+'/web/'+when+'/'+m[2]
    raw=WAYBACK+'/web/'+when+'id_/'+m[2]
    with requests.get(raw,timeout=TIMEOUT,headers=HEADERS,allow_redirects=False,stream=True) as resp:
        if resp.status_code!=200 or 'text/html' not in resp.headers.get('Content-Type','').lower():
            return [],normal,stamp(when),timeline
        data=bytearray()
        for chunk in resp.iter_content(65536):
            data.extend(chunk)
            if len(data)>2500000:
                return [],normal,stamp(when),timeline
    return wayback_refs(data.decode('utf-8','replace'),when),normal,stamp(when),timeline


def plain(value):
    return re.sub(r'([\\`*_{}<>\[\]#|!~])',r'\\\1',value)


def result_or_error(future):
    try:
        return future.result(),None
    except requests.exceptions.HTTPError as error:
        return None,f'El archivo devolvió HTTP {error.response.status_code if error.response is not None else "desconocido"}.'
    except requests.exceptions.Timeout:
        return None,'El archivo tardó demasiado en responder.'
    except (requests.exceptions.RequestException,ValueError,TypeError):
        return None,'El archivo no respondió con resultados utilizables.'


def show():
    st.subheader('Flickr en archivos')
    st.caption('Busca fotos y páginas públicas archivadas. Una copia puede conservarse aunque el original ya no abra. No se comprueba si el original fue borrado.')
    with st.form('flickr_archive_form'):
        keyword=st.text_input('Palabra o tema',placeholder='Ejemplo: Lisboa',max_chars=120)
        submitted=st.form_submit_button('Buscar fotos archivadas de Flickr',type='primary')
    if submitted:
        q=' '.join(keyword.split())
        if not q or not any(c.isalnum() for c in q):
            st.info('Escribe una palabra o tema para buscar.')
        else:
            st.session_state.flickr_archive_q=q
            st.session_state.flickr_archive_page=0
    q=st.session_state.get('flickr_archive_q')
    if not q: return
    page=st.session_state.get('flickr_archive_page',0)
    def step(amount):
        st.session_state.flickr_archive_page=max(0,st.session_state.flickr_archive_page+amount)

    st.caption('Búsqueda: '+plain(q))
    with st.spinner('Consultando los archivos públicos…'):
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs=[pool.submit(arquivo,q,page,True),pool.submit(wayback,q),
                  pool.submit(arquivo,q,page,False)]
            results=[result_or_error(future) for future in jobs]

    pics, wb, pages=st.tabs(['Fotos · Arquivo.pt','Wayback','Páginas · Arquivo.pt'])
    with pics:
        data,err=results[0]
        if err: st.warning(err)
        elif not data[0]: st.info('Arquivo.pt no devolvió fotos utilizables en esta página.')
        else:
            st.write(f'{len(data[0])} imágenes archivadas de Flickr')
            with st.spinner('Abriendo las imágenes guardadas…'):
                with ThreadPoolExecutor(max_workers=4) as pool:
                    previews=list(pool.map(archived_preview,(row[2] for row in data[0])))
            st.caption(f'{sum(bool(x) for x in previews)} vistas previas disponibles. Los enlaces se conservan cuando una imagen no abre.')
            for (title,date,image,saved_page),preview in zip(data[0],previews):
                st.markdown('**'+plain(title)+'**')
                if date: st.caption('Captura: '+date)
                if preview: st.image(preview)
                st.link_button('Abrir imagen archivada',image)
                if saved_page: st.link_button('Ver página archivada',saved_page)
    with wb:
        st.caption('Wayback busca la página de una etiqueta, no todo el texto de Flickr. Las referencias enlazadas pueden no tener el archivo de imagen guardado.')
        data,err=results[1]
        if err: st.warning(err)
        if data:
            refs,normal,date,timeline=data
            if normal:
                st.link_button('Abrir etiqueta archivada · '+date,normal)
                st.write(f'{len(refs)} referencias en la selección de esta captura')
                if not refs: st.info('La captura no pudo leerse o no mostró enlaces a fotos.')
                for ident,photo,image in refs:
                    st.caption('Foto Flickr '+ident+' · referencia sin verificar')
                    if image: st.link_button('Probar copia de imagen · '+ident,image)
                    st.link_button('Buscar la foto en Wayback · '+ident,photo)
            else:
                st.info('Wayback no ha devuelto una captura de esta etiqueta.')
            if timeline: st.link_button('Ver otras fechas en Wayback',timeline)
    with pages:
        data,err=results[2]
        if err: st.warning(err)
        elif not data[0]: st.info('Arquivo.pt no devolvió páginas de Flickr utilizables aquí.')
        else:
            for title,date,_,saved_page in data[0]:
                st.markdown('**'+plain(title)+'**')
                if date: st.caption('Captura: '+date)
                st.link_button('Abrir página archivada',saved_page)

    more=any(results[i][0] and results[i][0][1] for i in (0,2))
    controls=st.columns(2)
    controls[0].button('Anterior en Arquivo.pt',on_click=step,args=(-1,),disabled=page==0)
    controls[1].button('Más en Arquivo.pt',on_click=step,args=(1,),disabled=not more or page>=49)
    st.caption(f'Arquivo.pt · página {page+1}')
