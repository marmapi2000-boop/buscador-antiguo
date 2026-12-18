import streamlit as st
import requests, json, re, concurrent.futures, time
from urllib.parse import urlparse, unquote, quote, parse_qs, urlencode
from datetime import datetime, timedelta
st.set_page_config(page_title='Buscador Antiguo',page_icon='🔎',layout='wide')
st.title('🔎 Buscador Antiguo 7.0 experimental')
st.session_state.setdefault('favorites',{})
st.session_state.setdefault('history',[])
st.session_state.setdefault('api_calls',0)
def remember(value):
    if value not in st.session_state.history: st.session_state.history.append(value)
def favorite(url,title,key):
    if st.button('Guardar favorito',key=key): st.session_state.favorites[url]=title
with st.sidebar:
    st.write('Consultas API iniciadas en esta sesión:',st.session_state.api_calls)
    st.write('Historial de esta sesión')
    for entry in st.session_state.history: st.caption(entry)
    st.write('Favoritos de esta sesión')
    for url,title in st.session_state.favorites.items(): st.link_button(title or 'Fotografía',url)
    st.download_button('Exportar historial y favoritos',json.dumps({'history':st.session_state.history,'favorites':st.session_state.favorites},ensure_ascii=False),file_name='buscador.json')

st.caption('Archivos históricos públicos · consulta por palabra, perfil o dominio')
mode=st.radio('Modo de búsqueda',['Por dominio (6.2)','Por palabras en Internet','Por imagen','En alojamientos de archivos','Flickr en archivos','Archivo rápido'],horizontal=True)
if mode=='Archivo rápido':
    import archivo_rapido70
    # Streamlit can retain this module across a GitHub update.
    if not hasattr(archivo_rapido70, 'common_job'):
        from importlib import reload
        reload(archivo_rapido70)
    archivo_rapido70.show()
    st.stop()
if mode=='Flickr en archivos':
    from flickr_archive70 import show as show_flickr_archive
    show_flickr_archive()
    st.stop()
FILE_HOSTS = {
    'Bunkr': (('bunkr.si','bunkr.cr'), ('a','f')),
    'GoonBox': (('goonbox.cr',), ('a','album','img','u')),
    'Gofile': (('gofile.io',), ('d',)),
    'Filester': (('filester.me','filester.sh'), ('d','f')),
}


def indexed_file_query(words, selected):
    domains=[domain for name in selected for domain in FILE_HOSTS[name][0]]
    return words+' ('+' OR '.join('site:'+domain for domain in domains)+')'


def indexed_file_rows(raw, selected):
    recognized={}
    for name in selected:
        domains,paths=FILE_HOSTS[name]
        recognized.update((domain,(name,paths)) for domain in domains)
    results={}
    for item in raw:
        if not isinstance(item,dict) or not isinstance(item.get('link'),str):
            continue
        link=item['link']
        if any(c.isspace() or c=='\\' for c in link):
            continue
        try:
            u=urlparse(link)
            host=(u.hostname or '').removeprefix('www.')
            if u.scheme!='https' or host not in recognized or u.username or u.password or u.port is not None:
                continue
        except ValueError:
            continue
        name,paths=recognized[host]
        share=re.fullmatch(r'/([a-z]+)/([A-Za-z0-9._-]{1,160})/?',u.path)
        if not share or share[1] not in paths or share[2] in ('.','..'):
            continue
        public_link='https://'+host+u.path.rstrip('/')
        title=' '.join(str(item.get('title') or 'Enlace compartido').split())[:180]
        results.setdefault(public_link,(name,title,public_link))
    return list(results.values())


@st.cache_data(ttl=600,max_entries=120,show_spinner=False)
def indexed_file_search(words,selected,start,_key):
    q=indexed_file_query(words,selected)
    response=requests.get('https://serpapi.com/search.json',
                          params={'engine':'google','q':q,'start':start,'hl':'es','api_key':_key},
                          timeout=(5,15))
    response.raise_for_status()
    payload=response.json()
    if payload.get('error'):
        raise ValueError('El proveedor no completó la búsqueda')
    candidates=payload.get('organic_results') or []
    if not isinstance(candidates,list):
        raise ValueError('Respuesta del índice no válida')
    records=indexed_file_rows(candidates,selected)
    next_start=None
    next_page=(payload.get('serpapi_pagination') or {}).get('next')
    if isinstance(next_page,str):
        try:
            candidate=int(parse_qs(urlparse(next_page).query).get('start',[''])[0])
            if start<candidate<=1000:
                next_start=candidate
        except (ValueError,TypeError):
            pass
    return records,next_start,len(candidates)


if mode=='En alojamientos de archivos':
    import os
    st.subheader('Buscar enlaces de archivos públicos')
    st.caption('Busca páginas compartidas que Google haya indexado. No busca dentro de carpetas privadas ni comprueba o descarga los archivos.')
    words=' '.join(st.text_input('Nombre, tema o palabras del archivo',max_chars=200).split())
    selected=tuple(st.multiselect('Sitios',list(FILE_HOSTS),default=list(FILE_HOSTS)))
    try:
        index_key=os.environ.get('SERPAPI_KEY') or st.secrets.get('SERPAPI_KEY','')
    except Exception:
        index_key=os.environ.get('SERPAPI_KEY','')
    if words and selected:
        google='https://www.google.com/search?'+urlencode({'q':indexed_file_query(words,selected)})
        st.link_button('Abrir búsqueda en Google (sin usar la API)',google)
        if len(selected)>1:
            with st.expander('Probar un sitio por separado (sin usar la API)'):
                st.caption('Esto abre Google con un solo alojamiento cada vez.')
                for name in selected:
                    single='https://www.google.com/search?'+urlencode({'q':indexed_file_query(words,(name,))})
                    st.link_button('Buscar en '+name,single)
    if not index_key:
        st.info('No hay clave de SerpApi configurada para mostrar resultados aquí. Puedes abrir la misma búsqueda en Google.')
    elif selected and words:
        def load_indexed_page(start):
            with st.spinner('Consultando enlaces indexados…'):
                try:
                    return indexed_file_search(words,selected,start,index_key)
                except (requests.RequestException,ValueError,TypeError):
                    st.warning('No se pudo consultar el índice ahora. Puedes abrir la búsqueda en Google.')
                    return None

        if st.button('Buscar enlaces',type='primary'):
            st.session_state.pop('indexed_file_results',None)
            found=load_indexed_page(0)
            if found is not None:
                st.session_state.indexed_file_results={'query':(words,selected),'pages':[found],'page':0}
        search=st.session_state.get('indexed_file_results')
        if search and search['query']==(words,selected):
            left,right=st.columns(2)
            page=search['page']
            pages=search['pages']
            if left.button('Página anterior de enlaces',disabled=page==0):
                page-=1
            if right.button('Siguiente página del índice',disabled=page+1>=len(pages) and pages[page][1] is None,help='El índice puede tener más páginas sin enlaces útiles. Una página nueva puede consumir un crédito.'):
                if page+1<len(pages):
                    page+=1
                else:
                    found=load_indexed_page(pages[page][1])
                    if found is not None:
                        pages.append(found)
                        page+=1
            if search['page']!=page:
                search['page']=page
                st.rerun()
            records,next_start,total_candidates=pages[page]
            st.caption(f'Página {page+1} del índice: {len(records)} enlaces compartidos de {total_candidates} resultados web.')
            if not records:
                if total_candidates:
                    st.info('Google devolvió resultados, pero ninguno era un enlace de archivo o álbum reconocido de los sitios elegidos.')
                else:
                    st.info('Google no devolvió resultados web en esta página. Esto no significa que el archivo no exista.')
                if next_start is not None:
                    st.caption('Que haya una página siguiente no garantiza archivos. Puedes comprobar cada sitio en Google sin gastar créditos.')
            for name,title,link in records:
                st.text(f'{name} · {title}')
                st.link_button('Abrir enlace original',link)
    st.stop()
if mode=='Por imagen':
    import os
    st.subheader('Buscar copias de una fotografía')
    st.caption('Busca coincidencias de la imagen completa, no identidades ni caras similares.')
    image_url=st.text_input('Dirección pública de la imagen (URL)')
    uploaded=st.file_uploader('O previsualiza una foto de tu móvil',type=['jpg','jpeg','png','webp'])
    if uploaded is not None:
        st.image(uploaded)
        st.info('La API requiere una URL pública. La foto local no se sube automáticamente a ningún servidor externo.')
    if uploaded is not None:
        candidates=st.file_uploader('Comparar con otras fotografías guardadas en tu móvil',type=['jpg','jpeg','png','webp'],accept_multiple_files=True)
        if candidates and st.button('Comprobar copias locales'):
            from PIL import Image, ImageOps
            def fingerprint(file):
                file.seek(0)
                im=ImageOps.exif_transpose(Image.open(file)).convert('L').resize((9,8))
                pixels=list(im.getdata())
                return [pixels[y*9+x]>pixels[y*9+x+1] for y in range(8) for x in range(8)]
            try:
                reference=fingerprint(uploaded)
                for candidate in candidates:
                    try:
                        score=sum(x!=y for x,y in zip(reference,fingerprint(candidate)))
                        if score<=8:
                            candidate.seek(0)
                            st.image(candidate)
                            st.caption(f'{candidate.name} · posible copia visual ({score}/64 diferencias)')
                    except Exception: st.warning('No se pudo leer '+candidate.name)
                st.caption('Comparación aproximada de imágenes completas; no identifica personas.')
            except Exception: st.error('No se pudo leer la fotografía de referencia.')
    if st.button('Buscar copias',type='primary'):
        parsed=urlparse(image_url.strip())
        if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:
            st.error('Introduce una URL pública de la fotografía.')
        else:
            try:
                key=os.environ.get('SERPAPI_KEY') or st.secrets.get('SERPAPI_KEY','')
                if not key:
                    st.error('Falta configurar SERPAPI_KEY.')
                else:
                    with st.spinner('Buscando coincidencias exactas de la imagen…'):
                        response=requests.get('https://serpapi.com/search.json',params={'engine':'google_lens','url':image_url.strip(),'type':'exact_matches','api_key':key},timeout=45)
                        response.raise_for_status()
                        data=response.json()
                    if data.get('error'):
                        st.error('El proveedor no pudo completar la búsqueda.')
                    else:
                        st.session_state.reverse_matches=data.get('exact_matches',[])
                        st.session_state.reverse_url=image_url.strip()
            except Exception as e:
                st.error('Consulta no completada: '+type(e).__name__)
    if st.session_state.get('reverse_url')==image_url.strip():
        matches=st.session_state.get('reverse_matches',[])
        st.write(f'{len(matches)} coincidencias devueltas por el proveedor')
        for i,item in enumerate(matches):
            if i%2==0: cols=st.columns(2)
            with cols[i%2]:
                thumb=item.get('thumbnail')
                if thumb: st.image(thumb)
                st.caption(item.get('title') or item.get('source') or 'Coincidencia')
                link=item.get('link')
                if link and urlparse(link).scheme in ('http','https'): st.link_button('Página de origen',link)
    st.stop()
def image_content_filter(provider, reduced):
    # Only use levels exposed by the providers' image APIs.
    if provider=='google_images': return {'safe':'off' if reduced else 'active'}
    if provider=='bing_images': return {'safeSearch':'off'} if reduced else {}
    if provider=='Brave Imágenes': return {'safesearch':'off'} if reduced else {}
    if provider=='Pixabay': return {'safesearch':'false' if reduced else 'true'}
    if provider=='Unsplash': return {'content_filter':'low' if reduced else 'high'}
    if provider=='Openverse': return {'mature':'true'} if reduced else {}
    return {}


if mode=='Por palabras en Internet':
    words=st.text_input('Palabras o frase exacta',placeholder='"sesión de estudio"')
    size=st.selectbox('Imágenes por página',[20,40],index=0)
    quoted_query=bool(re.search(r'["“][^"”]+["”]',words))
    broad_results=st.checkbox('Mostrar también resultados aproximados',value=not quoted_query,
                              key='broad_results_quoted' if quoted_query else 'broad_results_plain',
                              help='Muestra lo que enviaron las fuentes, aunque sus metadatos no contengan todas tus palabras. Con comillas, las coincidencias textuales son el criterio predeterminado.')
    less_filter=st.checkbox('Menor filtrado de contenido',value=False,help='Puede mostrar contenido sensible. Al pulsar Buscar imágenes se aplica solo a las fuentes que lo permiten.')
    if less_filter:
        st.caption('Se solicita desactivar el filtro opcional de Google, Bing, Brave y Pixabay y reducirlo en Unsplash y Openverse, si están disponibles y seleccionados. Las demás fuentes conservan sus ajustes.')
    dated=st.checkbox('Limitar Google Imágenes por años',value=False)
    years=st.slider('Intervalo de años',1996,2026,(2005,2020)) if dated else None
    if dated: st.caption('Solo Google aplica este intervalo; no equivale a una fecha de captura archivada.')
    groups={'Buscadores generales':['Google Imágenes','Bing Imágenes','DuckDuckGo Imágenes','Brave Imágenes'],'Archivos históricos':['Internet Archive','Arquivo.pt Images','Páginas archivadas de Arquivo.pt','Library of Congress'],'Colecciones abiertas y arte':['Openverse','Wikimedia Commons','Art Institute of Chicago','Cleveland Museum of Art'],'Comunidades fotográficas':['Flickr Commons','Zenfolio API'],'Bancos de fotografías':['Pexels','Pixabay','Unsplash']}
    photo_sites={'Zenfolio':'zenfolio.com','500px':'500px.com','SmugMug':'smugmug.com','Photo.net':'photo.net','1x':'1x.com','Fotocommunity':'fotocommunity.com','YouPic':'youpic.com','Behance':'behance.net','DeviantArt':'deviantart.com','Flickr':'flickr.com'}
    site=st.selectbox('Comunidad fotográfica (búsqueda pública por dominio)',['Todas las fuentes']+list(photo_sites))
    if site!='Todas las fuentes':
        st.caption('Consulta mediante Google Imágenes; no es una API directa de la comunidad.')
    categories=st.multiselect('Grupos de fuentes',list(groups),default=list(groups))
    available=[name for group in categories for name in groups[group]]
    selected=st.multiselect('Proveedores',available,default=available,key='selected_providers_'+str(categories))
    if not selected: st.info('Selecciona al menos un proveedor.')

    if not less_filter:
        st.caption('Búsqueda amplia: se consultan en paralelo las fuentes disponibles y hasta dos páginas por fuente en cada tanda. Las API de pago pueden consumir créditos.')
    config={'q':words.strip(),'selected':tuple(selected),'site':photo_sites.get(site,''),'years':years,'reduced':less_filter}
    search_clicked=st.button('Buscar imágenes',type='primary',disabled=not words.strip() or not selected)
    if search_clicked:
        remember(words.strip())
        st.session_state.global_query=words.strip()
        st.session_state.global_less_filter=less_filter
        st.session_state.global_page=1
        st.session_state.global_search_v7={'config':config,'images':[],'active':tuple(selected),'next_page':1,'signatures':{},'failed':[],'unavailable':[],'raw_count':0,'gallery_page':1}
    with st.expander('Prueba de conexión de las API'):
        test_now=st.button('Probar todas las API',help='Consulta de prueba: landscape. Puede consumir créditos de las API configuradas.')
    if test_now or st.session_state.get('global_query'):
        q='landscape' if test_now else st.session_state.global_query
        page=1 if test_now else st.session_state.global_page
        applied_filter=False if test_now else st.session_state.get('global_less_filter',False)
        active_search=st.session_state.get('global_search_v7')
        if not test_now and active_search and config!=active_search['config']:
            st.caption('Pulsa «Buscar imágenes» para aplicar los nuevos criterios.')
        elif not test_now and less_filter!=applied_filter:
            st.caption('Pulsa «Buscar imágenes» para aplicar el cambio de filtrado.')
        import os
        def get_key(name):
            try: return os.environ.get(name) or st.secrets.get(name,'')
            except Exception: return os.environ.get(name,'')
        serp_key=get_key('SERPAPI_KEY')
        brave_key=get_key('BRAVE_SEARCH_API_KEY')
        flickr_key=get_key('FLICKR_API_KEY')
        def global_search(q,page,size,_serp_key,_brave_key,_flickr_key,selected,site_domain,probe=False,years=None,reduced=False,_report=None):
            def openverse():
                r=requests.get('https://api.openverse.org/v1/images/',params={'q':q,'page_size':size,'page':page,**image_content_filter('Openverse',reduced)},timeout=25)
                r.raise_for_status()
                d=r.json()
                return d.get('results',[]),page<d.get('page_count',page)
            def commons():
                r=requests.get('https://commons.wikimedia.org/w/api.php',params={'action':'query','generator':'search','gsrsearch':q,'gsrnamespace':6,'gsrlimit':size,'gsroffset':(page-1)*size,'prop':'imageinfo','iiprop':'url|mime','iiurlwidth':600,'format':'json'},headers={'User-Agent':'BuscadorAntiguo/6.2 (public image search)'},timeout=25)
                r.raise_for_status()
                d=r.json()
                if 'error' in d: raise ValueError(d['error'].get('info','API error'))
                items=[]
                for p in d.get('query',{}).get('pages',{}).values():
                    info=p.get('imageinfo',[{}])[0]
                    if not info.get('mime','').startswith('image/'): continue
                    items.append({'title':p.get('title'),'thumbnail':info.get('thumburl'),'url':info.get('url'),'foreign_landing_url':info.get('descriptionurl')})
                return items,'continue' in d
            def serp(engine):
                params={'engine':engine,'q':q+(' site:'+site_domain if site_domain else ''),'api_key':_serp_key}
                if engine=='google_images': params['ijn']=page-1
                elif page>1: return [],False
                params.update(image_content_filter(engine,reduced))
                if engine=='google_images' and years:
                    params.update({'start_date':str(years[0])+'0101','end_date':str(years[1])+'1231'})
                r=requests.get('https://serpapi.com/search.json',params=params,timeout=35)
                r.raise_for_status()
                d=r.json()
                if d.get('error'): raise ValueError('Error del proveedor')
                items=[]
                for x in d.get('images_results',[]):
                    url=x.get('original') or x.get('image') or x.get('thumbnail')
                    landing=(x.get('source') or x.get('source_url')) if engine=='bing_images' else (x.get('link') or x.get('source_url'))
                    if not isinstance(landing,str) or not landing.startswith(('https://','http://')): landing=None
                    if url: items.append({'url':url,'thumbnail':x.get('thumbnail'),'title':x.get('title'),'foreign_landing_url':landing})
                return items,engine=='google_images' and bool(d.get('serpapi_pagination',{}).get('next'))
            def brave():
                if page>1: return [],False
                r=requests.get('https://api.search.brave.com/res/v1/images/search',params={'q':q,'country':'ALL','count':200,'spellcheck':'false',**image_content_filter('Brave Imágenes',reduced)},headers={'X-Subscription-Token':_brave_key},timeout=30)
                r.raise_for_status()
                return [{'title':x.get('title'),'url':(x.get('properties') or {}).get('url'),'thumbnail':(x.get('thumbnail') or {}).get('src'),'foreign_landing_url':x.get('url')} for x in r.json().get('results',[])],False
            def internet_archive():
                r=requests.get('https://archive.org/advancedsearch.php',params={'q':'mediatype:image AND ('+q+')','fl[]':['identifier','title','description'],'rows':size,'page':page,'output':'json'},timeout=25)
                r.raise_for_status()
                d=r.json()['response']
                items=[]
                for x in d.get('docs',[]):
                    ident=x.get('identifier')
                    if not ident: continue
                    from urllib.parse import quote
                    ident=quote(ident,safe='')
                    items.append({'title':x.get('title'),'description':x.get('description'),'url':'https://archive.org/services/img/'+ident,'foreign_landing_url':'https://archive.org/details/'+ident})
                return items,page*size<d.get('numFound',0)
            def arquivo_images():
                r=requests.get('https://arquivo.pt/imagesearch',params={'q':q,'maxItems':size,'offset':(page-1)*size},timeout=25)
                r.raise_for_status()
                d=r.json()
                items=[]
                for x in d.get('response_items',[]):
                    url=x.get('imgLinkToArchive') or x.get('imgLinkToOriginal')
                    if url: items.append({'title':x.get('pageTitle') or x.get('imgAlt'),'url':url,'foreign_landing_url':x.get('pageLinkToArchive')})
                return items,len(items)>=size
            def arquivo_pages():
                # Official public full-text service; results are links to saved pages, not image files.
                offset=(page-1)*size
                r=requests.get('https://arquivo.pt/textsearch',params={
                    'q':q,'maxItems':size,'offset':offset,
                    'fields':'title,originalURL,linkToArchive,tstamp,mimeType',
                },timeout=(5,12))
                r.raise_for_status()
                payload=r.json()
                if payload.get('error'): raise ValueError('Arquivo.pt no completó la búsqueda')
                records=[]
                for x in payload.get('response_items') or []:
                    if not isinstance(x,dict): continue
                    replay=x.get('linkToArchive')
                    stamp=x.get('tstamp','')
                    if not isinstance(replay,str) or not replay.startswith(('https://arquivo.pt/wayback/','https://arquivo.pt/noFrame/replay/')):
                        continue
                    records.append({'title':x.get('title') or 'Página archivada','url':replay,
                                    'foreign_landing_url':replay,'original_url':x.get('originalURL'),
                                    'archive_stamp':stamp if isinstance(stamp,str) and re.fullmatch(r'[0-9]{14}',stamp) else '',
                                    'archive_page':True})
                return records,bool(payload.get('next_page'))

            def art_institute():
                r=requests.get('https://api.artic.edu/api/v1/artworks/search',params={'q':q,'page':page,'limit':size,'fields':'id,title,image_id,artist_display,is_public_domain'},timeout=25)
                r.raise_for_status()
                d=r.json()
                base=d.get('config',{}).get('iiif_url','https://www.artic.edu/iiif/2')
                items=[]
                for x in d.get('data',[]):
                    if not x.get('image_id') or not x.get('is_public_domain'): continue
                    url=base+'/'+x['image_id']+'/full/843,/0/default.jpg'
                    items.append({'title':x.get('title'),'description':x.get('artist_display'),'url':url,'foreign_landing_url':'https://www.artic.edu/artworks/'+str(x['id'])})
                return items,page<d.get('pagination',{}).get('total_pages',page)
            def flickr():
                r=requests.get('https://www.flickr.com/services/rest/',params={'method':'flickr.photos.search','api_key':_flickr_key,'text':q,'media':'photos','safe_search':1,'is_commons':True,'sort':'relevance','extras':'description,tags,date_taken,owner_name,license,url_m,url_l','page':page,'per_page':size,'format':'json','nojsoncallback':1},timeout=25)
                r.raise_for_status()
                d=r.json()
                if d.get('stat')!='ok': raise ValueError('Flickr API '+str(d.get('code','')))
                p=d.get('photos',{})
                items=[]
                for x in p.get('photo',[]):
                    url=x.get('url_l') or x.get('url_m')
                    if not url or str(x.get('ispublic'))!='1': continue
                    items.append({'title':x.get('title'),'description':(x.get('description') or {}).get('_content',''),'tags':x.get('tags'),'url':url,'thumbnail':x.get('url_m'),'foreign_landing_url':'https://www.flickr.com/photos/'+x['owner']+'/'+x['id']})
                return items,page<int(p.get('pages',page))
            def zenfolio():
                agent='BuscadorAntiguo/7.0'
                r=requests.post('https://api.zenfolio.com/api/1.8/zfapi.asmx',json={'method':'SearchPhotoByText','params':[None,'Rank',q,(page-1)*size,size],'id':1},headers={'User-Agent':agent,'X-Zenfolio-User-Agent':agent},timeout=25)
                r.raise_for_status()
                d=r.json()
                if d.get('error'): raise ValueError('Zenfolio RPC error')
                p=d.get('result') or {}
                if 'Photos' not in p: raise ValueError('Formato Zenfolio no reconocido')
                photos=p['Photos']
                items=[]
                for x in photos:
                    if (x.get('AccessDescriptor') or {}).get('AccessType')!='Public' or x.get('IsCensored') or x.get('IsVideo'): continue
                    link=x.get('PageUrl')
                    if not link or urlparse(link).scheme!='https': continue
                    items.append({'title':x.get('Title'),'description':x.get('Caption'),'tags':x.get('Keywords'),'url':link,'foreign_landing_url':link,'link_only':True})
                return items,page*size<int(p.get('Total',page*size))
            def cleveland():
                r=requests.get('https://openaccess-api.clevelandart.org/api/artworks/',params={'q':q,'limit':size,'skip':(page-1)*size,'has_image':1,'cc0':1},timeout=20)
                r.raise_for_status()
                d=r.json()
                items=[]
                for x in d.get('data',[]):
                    url=((x.get('images') or {}).get('web') or {}).get('url')
                    if url:
                        items.append({'title':x.get('title'),'description':x.get('creation_date'),'tags':str(x.get('creators') or []),'url':url,'foreign_landing_url':x.get('url')})
                return items,len(d.get('data',[]))==size
            providers=[('Cleveland Museum of Art',cleveland),('Zenfolio API',zenfolio),('Art Institute of Chicago',art_institute),('Openverse',openverse),('Wikimedia Commons',commons),('Internet Archive',internet_archive),('Arquivo.pt Images',arquivo_images),('Páginas archivadas de Arquivo.pt',arquivo_pages)]
            if _serp_key:
                for name,engine in [('Google Imágenes','google_images'),('Bing Imágenes','bing_images'),('DuckDuckGo Imágenes','duckduckgo_images')]:
                    providers.append((name,lambda engine=engine:serp(engine)))
            if _brave_key: providers.append(('Brave Imágenes',brave))
            if _flickr_key: providers.append(('Flickr Commons',flickr))
            def loc():
                r=requests.get('https://www.loc.gov/photos/',params={'q':q,'fo':'json','sp':page,'c':size},timeout=25)
                r.raise_for_status()
                d=r.json()
                items=[]
                for x in d.get('results',[]):
                    urls=x.get('image_url') or []
                    if isinstance(urls,str): urls=[urls]
                    if not urls: continue
                    items.append({'title':x.get('title'),'description':x.get('description'),'tags':x.get('subject'),'url':urls[-1],'foreign_landing_url':x.get('url') or x.get('id')})
                return items,bool(d.get('pagination',{}).get('next'))
            providers.append(('Library of Congress',loc))
            def stock(name,key):
                if name=='Pexels':
                    r=requests.get('https://api.pexels.com/v1/search',params={'query':q,'page':page,'per_page':size},headers={'Authorization':key},timeout=25)
                    r.raise_for_status(); d=r.json()
                    return [{'title':x.get('alt') or 'Fotografía','description':x.get('photographer'),'url':x['src']['large'],'thumbnail':x['src']['medium'],'foreign_landing_url':x.get('url')} for x in d.get('photos',[])],bool(d.get('next_page'))
                if name=='Pixabay':
                    r=requests.get('https://pixabay.com/api/',params={'key':key,'q':q,'image_type':'photo','page':page,'per_page':size,**image_content_filter(name,reduced)},timeout=25)
                    r.raise_for_status(); d=r.json()
                    return [{'title':x.get('tags'),'url':x.get('largeImageURL'),'thumbnail':x.get('webformatURL'),'foreign_landing_url':x.get('pageURL')} for x in d.get('hits',[])],page*size<d.get('totalHits',0)
                r=requests.get('https://api.unsplash.com/search/photos',params={'query':q,'page':page,'per_page':min(size,30),**image_content_filter(name,reduced)},headers={'Authorization':'Client-ID '+key},timeout=25)
                r.raise_for_status(); d=r.json()
                return [{'title':x.get('alt_description') or x.get('description'),'description':(x.get('user') or {}).get('name'),'url':x['urls']['regular'],'thumbnail':x['urls']['small'],'foreign_landing_url':(x.get('links') or {}).get('html')} for x in d.get('results',[])],page<d.get('total_pages',page)
            missing=[]
            for name,env in [('Pexels','PEXELS_API_KEY'),('Pixabay','PIXABAY_API_KEY'),('Unsplash','UNSPLASH_ACCESS_KEY')]:
                key=get_key(env)
                if key: providers.append((name,lambda name=name,key=key:stock(name,key)))
                else: missing.append(name+': pendiente de clave '+env)
            results=[]; messages=list(missing); more=False
            if not _flickr_key: messages.append('Flickr Commons: pendiente de clave FLICKR_API_KEY')
            if not _serp_key: messages.append('Google, Bing y DuckDuckGo: pendientes de clave SERPAPI_KEY')
            if not _brave_key: messages.append('Brave: pendiente de clave BRAVE_SEARCH_API_KEY')
            desired={name for name in selected if not site_domain or name=='Google Imágenes' or (site_domain=='zenfolio.com' and name=='Zenfolio API')}
            providers=[(name,fn) for name,fn in providers if name in desired]
            unavailable=sorted(desired-{name for name,fn in providers})
            import time, hashlib
            diagnostics=[]; more_sources=[]; failed_sources=[]; signatures={}; done=0
            if _report: _report(done,len(providers),0,'Iniciando consultas')
            def timed(fn):
                start=time.monotonic()
                try:
                    return fn(),None,round(time.monotonic()-start,2)
                except Exception as exc:
                    return None,exc,round(time.monotonic()-start,2)
            with concurrent.futures.ThreadPoolExecutor(max_workers=6 if reduced else 12) as pool:
                futures={pool.submit(timed,fn):name for name,fn in providers}
                for f in concurrent.futures.as_completed(futures):
                    name=futures[f]
                    try:
                        outcome,error,elapsed=f.result()
                        if error is not None:
                            status=error.response.status_code if isinstance(error,requests.exceptions.HTTPError) and error.response is not None else type(error).__name__
                            diagnostics.append({'Proveedor':name,'Estado':str(status),'Resultados':None,'Segundos':elapsed})
                            raise error
                        items,has_more=outcome
                        diagnostics.append({'Proveedor':name,'Estado':'Respuesta válida' if items else 'Sin resultados','Resultados':len(items),'Segundos':elapsed})
                        more=more or has_more
                        if has_more: more_sources.append(name)
                        keys=sorted(str(x.get('url') or x.get('thumbnail') or '') for x in items)
                        signatures[name]=hashlib.sha256(json.dumps(keys,ensure_ascii=False).encode()).hexdigest() if keys else None
                        for item in items: item['source']=name
                        results.extend(items)
                        messages.append(f'{name}: {len(items)} resultados')
                    except requests.exceptions.HTTPError as e:
                        failed_sources.append(name)
                        status=e.response.status_code if e.response is not None else 'desconocido'
                        messages.append(f'{name}: HTTP {status} (consulta incompleta)')
                    except requests.exceptions.Timeout:
                        failed_sources.append(name)
                        messages.append(f'{name}: tiempo de espera agotado (consulta incompleta)')
                    except Exception as e:
                        failed_sources.append(name)
                        messages.append(f'{name}: consulta fallida ({type(e).__name__})')
                    finally:
                        done+=1
                        if _report: _report(done,len(providers),len(results),name)
            import unicodedata
            def clean(value):
                value=unicodedata.normalize('NFKC',unquote(str(value or ''))).casefold()
                return ' '.join(re.sub(r'[^\w]+|_',' ',value).split())
            phrases=re.findall(r'["“]([^"”]+)["”]',q)
            rest=re.sub(r'["“][^"”]+["”]',' ',q)
            terms=[clean(x) for x in phrases]+clean(rest).split()
            terms=[x for x in terms if x]
            text_patterns=[re.compile(r'(?<!\w)'+re.escape(term)+r'(?!\w)') for term in terms]
            def matches(item):
                fields=[clean(item.get(k)) for k in ('title','description','tags')]
                for key in ('url','foreign_landing_url','original_url'):
                    raw=item.get(key)
                    if isinstance(raw,str):
                        try: fields.append(clean(urlparse(raw).path))
                        except ValueError: pass
                return all(any(pattern.search(field) for field in fields) for pattern in text_patterns)
            merged={}
            for item in results:
                address=item.get('url') or item.get('thumbnail')
                if not isinstance(address,str) or not address.startswith(('https://','http://')):
                    continue
                key=(bool(item.get('archive_page')),address)
                exact=matches(item)
                if key not in merged:
                    merged[key]=dict(item,sources=[item['source']],text_match=exact)
                else:
                    existing=merged[key]
                    if item['source'] not in existing['sources']:
                        existing['sources'].append(item['source'])
                    if exact and not existing['text_match']:
                        # Keep the more informative matching title while preserving source attribution.
                        merged[key]=dict(item,sources=existing['sources'],text_match=True)
            unique=list(merged.values())
            unique.sort(key=lambda item: (not item['text_match'],'Google Imágenes' in item['sources'],str(item.get('title') or '')))
            messages.append(f'{len(unique)} resultados distintos · {sum(x["text_match"] for x in unique)} con coincidencia textual')
            return {'results':unique,'page_count':page+int(more),'messages':messages,'diagnostics':diagnostics,
                    'more_sources':more_sources,'failed_sources':failed_sources,'unavailable':unavailable,
                    'signatures':signatures,'raw_count':len(results)}
        cached_global_search=st.cache_data(ttl=600,max_entries=120,show_spinner=False)(global_search)
        try:
            if test_now:
                import time
                with st.spinner('Probando proveedores desde Streamlit…'):
                    data=cached_global_search('landscape',1,20,serp_key,brave_key,flickr_key,tuple(n for g in groups.values() for n in g),'',time.time_ns())
                st.subheader('Prueba de proveedores')
                st.dataframe(data.get('diagnostics',[]),hide_index=True,use_container_width=True)
                for msg in data.get('messages',[]):
                    if 'pendiente' in msg: st.caption(msg)
                st.caption('Una respuesta válida no garantiza cobertura completa. Los resultados se cuentan antes del filtro textual.')
                st.stop()
            if not applied_filter:
                if not active_search:
                    st.info('Pulsa «Buscar imágenes» para iniciar una búsqueda con la versión actualizada.')
                    st.stop()
                search=active_search
                cfg=search['config']
                # Reuse completed batches on reruns, including when changing gallery pages.
                # Only request more pages when a source advertised a continuation.
                more_clicked=st.button('Buscar más resultados',disabled=not search['active'],help='Consulta hasta dos páginas adicionales por fuente con paginación. Puede consumir créditos.')
                run_more=search_clicked or more_clicked
                if run_more:
                    progress=st.progress(0,text='Iniciando búsqueda…')
                    count=st.empty()
                    rounds=2
                    for round_index in range(rounds):
                        if not search['active']: break
                        current=search['next_page']
                        def report(done,total,raw,name):
                            fraction=(round_index+done/max(total,1))/rounds
                            progress.progress(min(1.0,fraction),text=f'Página de fuentes {current} · {done}/{total} consultas terminadas')
                            num=sum(not x.get('archive_page') for x in search['images'])
                            count.caption(f"{num} imágenes acumuladas · {raw} resultados de proveedores en esta página")
                        data=global_search(cfg['q'],current,40,serp_key,brave_key,flickr_key,tuple(search['active']),cfg['site'],years=cfg['years'],reduced=False,_report=report)
                        search['raw_count']+=data['raw_count']
                        search['failed']=sorted(set(search['failed']+data['failed_sources']))
                        search['unavailable']=sorted(set(search['unavailable']+data['unavailable']))
                        by_url={(bool(x.get('archive_page')),x.get('url') or x.get('thumbnail')):x for x in search['images']}
                        for img in data['results']:
                            key=(bool(img.get('archive_page')),img.get('url') or img.get('thumbnail'))
                            if key not in by_url:
                                by_url[key]=img
                            else:
                                old=by_url[key]
                                sources=list(dict.fromkeys(old['sources']+img['sources']))
                                if img.get('text_match') and not old.get('text_match'):
                                    by_url[key]=dict(img,sources=sources)
                                else:
                                    old['sources']=sources
                                    if not old.get('thumbnail') and img.get('thumbnail'):
                                        old['thumbnail']=img['thumbnail']
                        search['images']=list(by_url.values())
                        following=[]
                        for name in data['more_sources']:
                            signature=data['signatures'].get(name)
                            seen=search['signatures'].setdefault(name,[])
                            if signature and signature in seen:
                                search['failed']=sorted(set(search['failed']+[name]))
                                continue
                            if signature: seen.append(signature)
                            following.append(name)
                        search['active']=tuple(following)
                        search['next_page']=current+1
                        num=sum(not x.get('archive_page') for x in search['images'])
                        count.caption(f"{num} imágenes acumuladas")
                    progress.progress(1.0,text='Tanda terminada')
                    count.empty()
                returned=search['images']
                shown=returned if broad_results else [x for x in returned if x.get('text_match')]
                images=sorted((x for x in shown if not x.get('archive_page')),key=lambda x:not x.get('text_match'))
                archive_pages=[x for x in shown if x.get('archive_page')]
                st.subheader(f"{len(images)} fotografías acumuladas")
                st.caption(cfg['q']+' · '+('Resultados aproximados incluidos' if broad_results else 'Coincidencia textual en los datos disponibles'))
                if search['failed'] or search['unavailable']:
                    st.warning('Búsqueda parcial: algunas fuentes no están disponibles o no completaron la consulta.')
                if search['active']:
                    st.caption(f"{len(search['active'])} fuentes indican que aún tienen más páginas. Pulsa «Buscar más resultados» para continuar.")
                else:
                    st.caption('No quedan más páginas indicadas por las fuentes que respondieron.')
                if not images:
                    st.info('No se han recuperado imágenes mostrables con estos criterios en las páginas consultadas.')
                if archive_pages:
                    with st.expander(f'Páginas archivadas ({len(archive_pages)})'):
                        st.caption('Son copias públicas que puedes abrir; no se cuentan como fotos.')
                        for i,item in enumerate(archive_pages,1):
                            stamp=item.get('archive_stamp','')
                            date=f' · {stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}' if stamp else ''
                            st.text(str(item.get('title') or 'Página archivada')[:180]+date)
                            st.link_button(f'Abrir copia archivada · {i}',item['foreign_landing_url'])
                pages=max(1,(len(images)+size-1)//size)
                search['gallery_page']=min(search['gallery_page'],pages)
                def gallery_move(n):
                    search['gallery_page']=max(1,min(pages,search['gallery_page']+n))
                left,middle,right=st.columns([1,2,1])
                left.button('Anterior',on_click=gallery_move,args=(-1,),disabled=search['gallery_page']<=1)
                middle.caption(f"Página de galería {search['gallery_page']}/{pages}")
                right.button('Siguiente',on_click=gallery_move,args=(1,),disabled=search['gallery_page']>=pages)
                start=(search['gallery_page']-1)*size
                for i,img in enumerate(images[start:start+size]):
                    if i%2==0: cols=st.columns(2)
                    with cols[i%2]:
                        url=img.get('thumbnail') or img.get('url')
                        if url and not img.get('link_only'): st.image(url)
                        st.caption(str(img.get('title') or 'Fotografía')+' · '+', '.join(img.get('sources',[img.get('source','')])))
                        if not img.get('text_match'): st.caption('Resultado aproximado')
                        if img.get('foreign_landing_url'): st.link_button(f'Página original · {start+i+1}',img['foreign_landing_url'])
                st.caption('Resultados sujetos a la cobertura y las políticas de los proveedores. Algunos solo permiten consultar una página.')
                st.stop()
            with st.spinner('Buscando fotografías…'):
                data=cached_global_search(q,page,size,serp_key,brave_key,flickr_key,tuple(selected),photo_sites.get(site,''),years=years,reduced=applied_filter)
            returned=data.get('results',[])
            shown=returned if broad_results else [x for x in returned if x.get('text_match')]
            archive_pages=[x for x in shown if x.get('archive_page')]
            images=[x for x in shown if not x.get('archive_page')]
            st.caption(f'{q} · Página {page} · '+('Menor filtrado solicitado' if applied_filter else 'Filtrado habitual'))
            google_responded=any(x.get('Proveedor')=='Google Imágenes' and x.get('Estado') in ('Respuesta válida','Sin resultados') for x in data.get('diagnostics',[]))
            if google_responded:
                if st.checkbox('Mostrar solo resultados sin coincidencia de URL en Google',key='outside_google'):
                    images=[x for x in images if 'Google Imágenes' not in x.get('sources',[])]
            st.caption(f'Resultados de imágenes: {len(images)} · Páginas archivadas: {len(archive_pages)}')
            with st.expander('Diagnóstico de proveedores',expanded=False):
                for msg in data.get('messages',[]): st.write(msg)
            if any('consulta incompleta' in m or 'consulta fallida' in m for m in data.get('messages',[])):
                st.warning('Algunas fuentes no respondieron correctamente. La búsqueda es parcial.')
            if not images and not archive_pages:
                if returned and not broad_results:
                    st.info('Hay resultados aproximados. Activa «Mostrar también resultados aproximados» para verlos.')
                else:
                    st.info('No hay resultados que mostrar en esta página. Si «Siguiente» está disponible, puedes revisar otra página.')
            if archive_pages:
                with st.expander(f'Páginas archivadas ({len(archive_pages)})'):
                    st.caption('Son copias públicas que puedes abrir; no se cuentan como fotos. No se ha comprobado si la página original sigue en línea.')
                    for i,item in enumerate(archive_pages,1):
                        stamp=item.get('archive_stamp','')
                        date=f' · {stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}' if stamp else ''
                        st.text(str(item.get('title') or 'Página archivada')[:180]+date)
                        st.link_button(f'Abrir copia archivada · {i}',item['foreign_landing_url'])
            def global_move(n):
                st.session_state.global_page=max(1,st.session_state.global_page+n)
            left,right=st.columns(2)
            left.button('Anterior',on_click=global_move,args=(-1,),disabled=page<=1)
            right.button('Siguiente',on_click=global_move,args=(1,),disabled=page>=data.get('page_count',page))
            for i,img in enumerate(images):
                if i%2==0: cols=st.columns(2)
                with cols[i%2]:
                    url=img.get('thumbnail') or img.get('url')
                    if url and not img.get('link_only'): st.image(url)
                    st.caption(str(img.get('title') or 'Fotografía')+' · '+', '.join(img.get('sources',[img.get('source','')])))
                    if not img.get('text_match'): st.caption('Resultado aproximado')
                    if img.get('foreign_landing_url'): st.link_button(f'Página original · {i+1}',img['foreign_landing_url'])
            st.caption('Resultados de proveedores disponibles, sujetos a su cobertura y políticas.')
        except Exception as e:
            st.error(f'No se pudo completar la búsqueda ({type(e).__name__}).')
    st.stop()
domain=st.text_input('Dominio o dirección de página','skinography.net')
st.caption('Admite dominios y direcciones completas. Para una página concreta busca imágenes archivadas bajo su ruta; no incluye automáticamente imágenes alojadas en otras rutas.')
archive_year=datetime.now().year
a,b=st.slider('Años',1996,archive_year,(1996,archive_year),key='archiveYears70All')
st.caption('Por defecto se consultan todos los años. Acota el rango si conoces la fecha o quieres buscar más rápido.')
BATCH=500
ARQUIVO_BATCH=2000
maximum=st.checkbox('Máxima cobertura',value=False)
if maximum:
    st.caption('Busca en el dominio completo y sus subdominios, sin filtrar por frase ni agrupar capturas. Puedes añadir galerías archivadas cuando necesites ampliar la búsqueda.')
phrase=st.text_input('Frase exacta (opcional)',disabled=maximum,placeholder='"sesión de estudio"')
st.caption('Busca en nombres y rutas de imágenes archivadas; no reconoce texto dentro de la foto ni descripciones de páginas.')

def normalized(value):
    return ' '.join(re.sub(r'[_-]+',' ',unquote(value)).casefold().split())

def archive_phrase(phrase):
    term=normalized(phrase.strip().strip('"“”').strip())
    return re.compile(r'(?<!\w)'+re.escape(term)+r'(?!\w)') if term else None


def archive_phrase_matches(pattern, row):
    parsed=urlparse(row[2])
    return pattern.search(normalized(parsed.path+' '+parsed.query))


def archive_get(endpoint, **kwargs):
    for attempt in range(3):
        try:
            response=requests.get(endpoint,**kwargs)
            response.raise_for_status()
            return response
        except requests.exceptions.HTTPError as e:
            if attempt==2 or e.response is None or e.response.status_code not in (502,503,504): raise
            delay=e.response.headers.get('Retry-After','')
            if delay:
                if not delay.isdigit() or int(delay)>30: raise
                time.sleep(max(2**(attempt+1),int(delay)))
            else: time.sleep(2**(attempt+1))
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            if attempt==2: raise
            time.sleep(2**attempt)

def query_arquivo(source, domain, start, end):
    """Split saturated Arquivo.pt queries using inclusive UTC date windows."""
    endpoint = 'https://arquivo.pt/wayback/cdx'
    second = timedelta(seconds=1)
    pending = [(start, end)]
    out, seen, gaps = [], set(), []
    unusable = False
    try:
        while pending:
            left, right = pending.pop()
            low, high = (t.strftime('%Y%m%d%H%M%S') for t in (left, right))
            params = {
                'url': domain, 'matchType': 'prefix' if '/' in domain else 'domain',
                'from': low, 'to': high, 'output': 'json', 'limit': ARQUIVO_BATCH,
                'filter': ['=status:200', '~mime:image/.*'],
            }
            response = archive_get(endpoint, params=params, timeout=(8,25),
                                   headers={'User-Agent': 'BuscadorAntiguo/7.0'})
            raw_rows = 0
            for line in response.text.splitlines():
                if not line.strip():
                    continue
                raw_rows += 1
                row = json.loads(line)
                url, stamp = row.get('url') or row.get('original'), row.get('timestamp')
                if not isinstance(stamp, str) or not re.fullmatch(r'[0-9]{14}', stamp):
                    unusable = True
                    continue
                if not low <= stamp <= high:
                    # Do not keep splitting if the provider doesn't honor the window.
                    return out, 'Consulta incompleta: Arquivo.pt devolvió registros fuera del intervalo solicitado'
                try:
                    valid_url = isinstance(url, str) and urlparse(url).scheme in ('http', 'https')
                except ValueError:
                    valid_url = False
                if not valid_url:
                    unusable = True
                    continue
                key = (url, stamp)
                if key not in seen:
                    seen.add(key)
                    out.append((source, stamp, url, 'https://arquivo.pt/wayback/'+stamp+'id_/'+url))
            # The limit counts raw rows, including duplicate or unusable records.
            if raw_rows >= ARQUIVO_BATCH:
                if left == right:
                    gaps.append(low)
                else:
                    # Adjacent inclusive windows: no overlap, no missing second.
                    middle = left + second * ((right - left) // second // 2)
                    pending.extend(((middle + second, right), (left, middle)))
            if pending:
                time.sleep(.6)
    except requests.exceptions.HTTPError as e:
        code = e.response.status_code if e.response is not None else 'desconocido'
        return out, f'Consulta incompleta: HTTP {code}'
    except Exception as e:
        return out, f'Consulta incompleta: {type(e).__name__}'
    reasons = []
    if gaps:
        reasons.append(f'intervalos de un segundo con el límite alcanzado: {len(gaps)} (primero: {gaps[0]} UTC)')
    if unusable:
        reasons.append('se omitieron registros con fecha o URL no utilizable')
    if reasons:
        return out, 'Consulta incompleta: ' + '; '.join(reasons)
    return out, 'Fin de resultados devueltos por el proveedor'


WAYBACK_CDX='https://web.archive.org/cdx/search/cdx'


def wayback_params(domain):
    return {'url':domain,'matchType':'prefix' if '/' in domain else 'domain',
            'output':'json','limit':BATCH,'filter':['statuscode:200','mimetype:image/.*'],
            'showResumeKey':'true'}


@st.cache_data(ttl=600,max_entries=64,show_spinner=False)
def wayback_first_page(domain):
    response=requests.get(WAYBACK_CDX,params=wayback_params(domain),
                          timeout=(6,28),headers={'User-Agent':'BuscadorAntiguo/7.0'})
    response.raise_for_status()
    return response.json()


def wayback_parse_page(data):
    if data==[]: return [],None
    if not isinstance(data,list) or not data or not isinstance(data[0],list):
        raise ValueError('Respuesta CDX no válida')
    fields=data[0]
    if not {'timestamp','original'}<=set(fields):
        raise ValueError('Faltan campos CDX')
    rows=[]; cursor=None
    for raw in data[1:]:
        if not isinstance(raw,list):
            raise ValueError('Fila CDX no válida')
        if len(raw)==len(fields): rows.append(dict(zip(fields,raw)))
        elif len(raw)==1 and isinstance(raw[0],str): cursor=raw[0]
        elif raw: raise ValueError('Fila CDX no válida')
    return rows,cursor


def wayback_small_index(source,domain,first,last):
    """Filter dates locally only when one page covers the complete index."""
    try:
        records,cursor=wayback_parse_page(wayback_first_page(domain))
        if cursor or len(records)>=BATCH: return None
        found=[]
        for item in records:
            url,t=item.get('original'),item.get('timestamp')
            if not isinstance(t,str) or not re.fullmatch(r'[0-9]{14}',t):
                return None
            if not isinstance(url,str) or urlparse(url).scheme not in ('http','https'):
                return None
            if first<=int(t[:4])<=last:
                found.append((source,t,url,'https://web.archive.org/web/'+t+'id_/'+url))
        return list(dict.fromkeys(found)), 'Fin de resultados devueltos por el proveedor (años filtrados en la app)'
    except requests.exceptions.HTTPError as error:
        if error.response is not None:
            code=error.response.status_code
            if code in (403,429) or (code==503 and error.response.headers.get('Retry-After')):
                return [],f'Consulta incompleta: HTTP {code}'
    except (requests.exceptions.RequestException,ValueError,TypeError):
        pass
    return None


def query_interval(source,domain,a,b):
    if source!='Wayback Machine':
        return query_arquivo(source,domain,datetime(a,1,1),datetime(b,12,31,23,59,59))
    out=[]; seen=set(); resume=None
    full=(a,b)==(1996,archive_year)
    try:
        while True:
            params=wayback_params(domain)
            if not full: params.update({'from':a,'to':b})
            if resume: params['resumeKey']=resume
            data=None
            if full and not resume:
                try:
                    data=wayback_first_page(domain)
                except requests.exceptions.HTTPError as error:
                    if error.response is not None and (error.response.status_code in (403,429) or error.response.headers.get('Retry-After')):
                        raise
                except (requests.exceptions.RequestException,ValueError):
                    pass
            if data is None:
                r=archive_get(WAYBACK_CDX,params=params,timeout=(8,25),headers={'User-Agent':'BuscadorAntiguo/7.0'})
                data=r.json() if r.text.strip() else []
            rows,nextkey=wayback_parse_page(data)
            if not rows: break
            fresh=0
            for x in rows:
                u=x.get('original') or x.get('url'); t=x.get('timestamp','')
                if not u or not re.fullmatch(r'\d{14}',t) or urlparse(u).scheme not in ('http','https'): continue
                if (u,t) in seen: continue
                seen.add((u,t)); fresh+=1
                out.append((source,t,u,'https://web.archive.org/web/'+t+'id_/'+u))
            if not fresh: return out,'Paginación repetida o sin registros válidos; cobertura no confirmada'
            if not nextkey: break
            if nextkey==resume: return out,'Cursor repetido; cobertura no confirmada'
            resume=nextkey
            time.sleep(.5)
        return out,'Fin de resultados devueltos por el proveedor'
    except requests.exceptions.ConnectionError: return out,'Consulta incompleta: conexión rechazada o no disponible tras 3 intentos'
    except requests.exceptions.Timeout: return out,'Consulta incompleta: tiempo de espera agotado tras 3 intentos'
    except requests.exceptions.HTTPError as e: return out,f'Consulta incompleta: HTTP {e.response.status_code if e.response is not None else "desconocido"}'
    except Exception as e: return out,f'Consulta incompleta: {type(e).__name__}'


def archive_windows(first,last):
    # Keep index requests bounded but avoid one network round trip per year.
    while first<=last:
        end=min(last,first+((5-first%5)%5))
        yield first,end
        first=end+1


def archive_priority(row):
    # Reorder only: small thumbnails and site graphics are never dropped.
    path=unquote(urlparse(row[2]).path).casefold()
    leaf=path.rsplit('/',1)[-1]
    if re.search(r'(?:^|[-_])(?:favicon|logo|icon|spinner|loading|sprite)(?:[-_.]|$)',leaf) or re.search(r'/(?:icons?|assets)/',path):
        return 2
    if '/thumbs/' not in path and re.search(r'\.(?:jpe?g|webp|avif|heic)$',leaf):
        return 0
    return 1


def archive_search(target, first, last, report):
    sources = ('Wayback Machine', 'Arquivo.pt')
    coverage = {source: {} for source in sources}
    windows=[(first,last)] if (first,last)==(1996,archive_year) else list(archive_windows(first,last))
    rows, messages, done = [], [], 0
    total = len(windows)*len(sources)

    def label(pair):
        left,right=pair
        return str(left) if left==right else f'{left}–{right}'

    def fetch_window(source, index):
        if index:
            time.sleep(.6)  # Keep requests paced separately for each archive.
        if source=='Wayback Machine' and index==0 and (first,last)!=(1996,archive_year):
            small=wayback_small_index(source,target,first,last)
            if small is not None:
                batch,status=small
                final_index=len(windows)-1 if status.startswith('Fin de resultados') else index
                return batch,status,final_index
        batch,status=query_interval(source,target,*windows[index])
        return batch,status,index

    report(done,total,f'Consultando {label(windows[0])} en ambos archivos',[])
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        pending = {pool.submit(fetch_window,source,0): (source,0) for source in sources}
        while pending:
            ready,_ = concurrent.futures.wait(pending,return_when=concurrent.futures.FIRST_COMPLETED)
            for future in ready:
                source,index = pending.pop(future)
                batch,status,final_index = future.result()
                left,right=windows[index][0],windows[final_index][1]
                rows.extend(batch)
                done += final_index-index+1
                state = 'completado' if status.startswith('Fin de resultados') else 'incompleto'
                coverage[source].update((year,state) for year in range(left,right+1))
                messages.append(f'{source} {label((left,right))}: {len(batch)} registros · {status}')
                if any(code in status for code in ('HTTP 429','HTTP 403','HTTP 503')):
                    coverage[source].update((year,'sin consultar') for year in range(right+1,last+1))
                elif final_index+1<len(windows):
                    pending[pool.submit(fetch_window,source,final_index+1)] = (source,final_index+1)
                waiting = ', '.join(f'{name} {label(windows[i])}' for name,i in sorted(pending.values()))
                message = f'{done}/{total} tramos consultados · {len(rows)} registros'
                if waiting:
                    message += ' · Pendiente: '+waiting
                report(done,total,message,sorted(batch,key=archive_priority))
    return rows, messages, coverage


def coverage_summary(coverage):
    labels = ('completado','incompleto','sin consultar')
    for source, years in coverage.items():
        categories = [', '.join(str(year) for year,state in years.items() if state==label) or 'ninguno' for label in labels]
        yield f'{source} · Completados: {categories[0]} · Incompletos: {categories[1]} · Sin consultar: {categories[2]}'


def in_gallery_scope(host, scope, include_subdomains):
    if not host or not scope:
        return False
    root = scope.removeprefix('www.')
    return host.removeprefix('www.') == root or (include_subdomains and host.endswith('.'+root))


explore=st.checkbox('Buscar también en galerías archivadas (más lento)',value=False)
def explore_archived(target,a,b,include_subdomains=False,scope_host=None):
    from html.parser import HTMLParser
    from urllib.parse import urljoin
    from collections import deque
    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(); self.images=[]; self.links=[]
        def handle_starttag(self,tag,attrs):
            d=dict(attrs)
            if tag in ('img','source'):
                for k in ('src','data-src','data-original','data-lazy-src','data-original-src'):
                    if d.get(k): self.images.append(d[k])
                for k in ('srcset','data-srcset'):
                    for part in (d.get(k) or '').split(','):
                        if part.strip(): self.images.append(part.strip().split()[0])
            if tag=='meta' and (d.get('property') or d.get('name')) in ('og:image','og:image:url','twitter:image') and d.get('content'):
                self.images.append(d['content'])
            if tag=='a' and d.get('href'): self.links.append(d['href'])
    endpoint='https://web.archive.org/cdx/search/cdx'
    host=scope_host or urlparse('https://'+target).hostname
    seeds=['https://'+target]
    if include_subdomains:
        seeds.extend(['http://'+target, 'https://'+host+'/', 'http://'+host+'/'])
        alternate=host[4:] if host.startswith('www.') else 'www.'+host
        seeds.extend(['https://'+alternate+'/', 'http://'+alternate+'/'])
    queue=deque(dict.fromkeys(seeds)); visited=set(); found={}; failures=0
    checked_captures=0; page_limit=40; capture_limit=120; limited=False
    deadline=time.monotonic()+35
    time_limited=False
    def gallery_timeout():
        return max(.1,min(10,deadline-time.monotonic()))
    session=requests.Session()
    session.headers['User-Agent']='BuscadorAntiguo/7.0'
    def original(base,ref):
        u=urljoin(base,ref)
        m=re.match(r'https?://web\.archive\.org/web/\d+(?:[a-z_]+)?/(https?://.*)',u)
        return m.group(1) if m else u
    while queue:
        if time.monotonic()>=deadline:
            time_limited=True
            break
        if len(visited)>=page_limit or checked_captures>=capture_limit:
            limited=True
            break
        page=queue.popleft()
        if page in visited: continue
        visited.add(page)
        try:
            resp=session.get(endpoint,params={'url':page,'matchType':'exact','from':a,'to':b,'output':'json','fl':'timestamp,original','filter':['statuscode:200','mimetype:text/html'],'collapse':'digest'},timeout=gallery_timeout())
            resp.raise_for_status()
            captures=resp.json() if resp.text.strip() else []
            for t,u in captures[1:]:
                if time.monotonic()>=deadline:
                    time_limited=True
                    queue.clear()
                    break
                if checked_captures>=capture_limit:
                    limited=True
                    break
                checked_captures+=1
                try:
                    replay='https://web.archive.org/web/'+t+'id_/'+u
                    rr=session.get(replay,timeout=gallery_timeout());rr.raise_for_status()
                    if 'text/html' not in rr.headers.get('Content-Type',''): continue
                    p=Parser();p.feed(rr.text)
                    for ref in p.images+p.links:
                        img=original(u,ref).split('#',1)[0]
                        parsed=urlparse(img)
                        if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password: continue
                        if ref in p.images or re.search(r'\.(?:jpg|jpeg|png|gif|webp|avif)(?:$|\?)',img,re.I):
                            key=(img,t) if include_subdomains else img
                            found.setdefault(key,('Referencia en galería (Wayback)',t,img,'https://web.archive.org/web/'+t+'id_/'+img))
                        elif ref in p.links:
                            parsed=urlparse(img)
                            if in_gallery_scope(parsed.hostname,host,include_subdomains) and re.search(r'galer|gallery|album|portfolio|photos|fotograf|/fp\d+|[?&]page=',parsed.path+'?'+parsed.query,re.I):
                                if re.search(r'logout|login|delete|register',img,re.I): continue
                                img=img.split('#')[0]
                                if img not in visited: queue.append(img)
                except requests.exceptions.HTTPError as error:
                    failures+=1
                    if error.response is not None and error.response.status_code in (403,429,503):
                        queue.clear()
                        break
                except Exception: failures+=1
                time.sleep(.3)
        except requests.exceptions.HTTPError as error:
            failures+=1
            if error.response is not None and error.response.status_code in (403,429,503):
                break
        except Exception: failures+=1
    summary=f'Exploración de galerías (Wayback): {len(visited)} páginas, {checked_captures} copias HTML revisadas, {len(found)} referencias a imágenes'
    if limited: summary+=f' · límite de exploración alcanzado ({page_limit} páginas o {capture_limit} copias HTML)'
    if time_limited: summary+=' · se alcanzó el tiempo máximo de exploración'
    if failures: summary+=f' · {failures} errores'
    return list(found.values()), ('Consulta incompleta: ' if limited or time_limited or failures else '')+summary

if st.button('Buscar fotografías archivadas',type='primary'):
    raw=domain.strip()
    try:
        parsed=urlparse(raw if '://' in raw else 'https://'+raw)
        host=parsed.hostname or ''
        if parsed.scheme not in ('http','https') or parsed.username or parsed.password or parsed.port or not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}',host): raise ValueError()
        path=parsed.path.rstrip('/')
        d=host+path+('?' + parsed.query if parsed.query else '')
        if parsed.query and not path: d=host+'/?'+parsed.query
    except ValueError:
        st.error('Introduce un dominio o una dirección web válida.');st.stop()
    scope=host.removeprefix('www.') if maximum else host
    target=scope if maximum else d
    if not maximum and '/' in d:
        st.info('Búsqueda por ruta de URL archivada; las imágenes guardadas fuera de esta ruta pueden no aparecer.')
    if maximum and d!=target:
        st.info(f'Consultando todo {target} y sus subdominios; la dirección introducida también se usa como punto de partida para las galerías.')
    remember(d)
    st.session_state.clear_result_mode=maximum
    st.session_state.page=1
    progress=st.progress(0,text='Iniciando búsqueda de archivos…')
    first_links=st.empty()
    preview={}
    text_match=None if maximum else archive_phrase(phrase)
    def report(done,total,message,batch):
        progress.progress(done/total,text=message)
        before=len(preview)
        for row in batch:
            if len(preview)>=8: break
            if text_match and not archive_phrase_matches(text_match,row): continue
            preview.setdefault(row[3],row)
        if len(preview)>before:
            links=[]
            for source,stamp,_,replay in preview.values():
                safe_replay=quote(replay,safe=':/?&=.%+_-~;@,')
                links.append(f'- [{source} · {stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}]({safe_replay})')
            first_links.markdown('**Primeras capturas disponibles mientras continúa la búsqueda**\n\n'+'\n'.join(links))
    rows,messages,coverage=archive_search(target,a,b,report)
    if explore:
        blocked=any(msg.startswith('Wayback Machine ') and any(code in msg for code in ('HTTP 429','HTTP 403','HTTP 503')) for msg in messages)
        if blocked:
            messages.append('Consulta incompleta: galerías no consultadas debido a la respuesta de Wayback Machine.')
        else:
            with st.spinner('Explorando páginas y galerías públicas archivadas…'):
                extra,msg=explore_archived(d,a,b,maximum,scope)
                rows.extend(extra)
                messages.append(msg)
    st.session_state.archive_incomplete=any(state!='completado' for years in coverage.values() for state in years.values()) or any('Consulta incompleta' in msg or 'cobertura no confirmada' in msg for msg in messages)
    st.session_state.rows=rows
    st.session_state.errors=messages
    st.session_state.archive_coverage=list(coverage_summary(coverage))
    first_links.empty()
if 'archive_incomplete' in st.session_state:
    if st.session_state.archive_incomplete:
        st.warning('Búsqueda parcial: al menos un archivo no completó la consulta. Si ves cero resultados, no significa que no haya fotos. Puedes volver a pulsar Buscar fotografías archivadas para reintentar.')
    else:
        st.info('Consulta completada. Esto no garantiza que los archivos hayan conservado todas las fotografías.')
for summary in st.session_state.get('archive_coverage',[]):
    st.write(summary)
for msg in st.session_state.get('errors',[]):
    if 'Consulta incompleta' in msg or 'cobertura no confirmada' in msg: st.warning(msg)
    else: st.write(msg)
if 'rows' in st.session_state:
    rows=list(dict.fromkeys(st.session_state.rows))
    result_maximum=st.session_state.get('clear_result_mode',False)
    text_match=None if result_maximum else archive_phrase(phrase)
    if text_match:
        rows=[row for row in rows if archive_phrase_matches(text_match,row)]
    if not result_maximum and st.checkbox('Agrupar capturas de la misma URL',value=False):
        rows=list({r[2]:r for r in rows}.values())
    rows.sort(key=archive_priority)
    verify=st.checkbox('Verificar archivos de esta página (más lento)',value=False,key='archive_verify_max' if result_maximum else 'archive_verify_standard')
    st.subheader(f'{len(rows)} registros (verificación por página)')
    if not rows:
        if any('Consulta incompleta' in m or 'cobertura no confirmada' in m for m in st.session_state.get('errors',[])):
            st.warning('No se puede confirmar la ausencia de fotografías: al menos un índice no completó la consulta.')
        else: st.info('Los índices consultados no devolvieron registros coincidentes.')
        st.stop()
    size=st.selectbox('Registros por página',[20,40,80,160],index=0)
    pages=(len(rows)+size-1)//size
    if st.session_state.get('page',1)>pages: st.session_state.page=pages
    def move(n): st.session_state.page=max(1,min(pages,st.session_state.page+n))
    c1,c2,c3=st.columns(3)
    c1.button('Anterior',on_click=move,args=(-1,),disabled=st.session_state.page<=1)
    c2.number_input('Página',min_value=1,max_value=pages,key='page',step=1)
    c3.button('Siguiente',on_click=move,args=(1,),disabled=st.session_state.page>=pages)
    start=(st.session_state.page-1)*size
    st.caption(f'Registros {start+1}–{min(start+size,len(rows))} de {len(rows)} · Página {st.session_state.page}/{pages}')
    @st.cache_data(ttl=1800,show_spinner=False)
    def verified(url):
        from PIL import Image
        from io import BytesIO
        try:
            with requests.get(url,timeout=12,stream=True) as resp:
                resp.raise_for_status()
                data=bytearray()
                for chunk in resp.iter_content(65536):
                    data.extend(chunk)
                    if len(data)>15000000: return None
            im=Image.open(BytesIO(data));im.verify()
            return bytes(data)
        except Exception: return None
    batch=rows[start:start+size]
    alternatives={}
    if verify and not result_maximum:
        for record in rows:
            alternatives.setdefault(record[2],[]).append(record[3])
    def recover(r):
        data=verified(r[3])
        if data or result_maximum: return data
        for replay in alternatives.get(r[2],[]):
            if replay!=r[3]:
                data=verified(replay)
                if data: return data
        return None
    if verify:
        with st.spinner('Verificando fotografías de esta página…'):
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                images=list(pool.map(recover,batch))
    else: images=[None]*len(batch)
    fingerprints=set()
    import hashlib
    displayed=0
    for i,r in enumerate(batch):
        data=images[i]
        if data and not result_maximum:
            digest=hashlib.sha256(data).hexdigest()
            if digest in fingerprints: continue
            fingerprints.add(digest)
        if displayed%2==0: cols=st.columns(2)
        with cols[displayed%2]:
            if data: st.image(data)
            elif not verify: st.image(r[3])
            if verify or result_maximum:
                st.caption('Imagen legible en esta captura' if data else 'Referencia: no se pudo abrir la imagen' if verify else 'Referencia: imagen aún no verificada')
            favorite(r[3],r[2],f'fav-{start+i}')
            st.caption(f'{start+i+1} · {r[0]} · {r[1][:8]}')
            st.link_button('Abrir captura',r[3])
        displayed+=1
    if displayed==0: st.info('No hay imágenes legibles en esta página. Puedes probar otra página o desactivar la verificación.')
    if verify: st.caption(f'{sum(x is not None for x in images)} archivos legibles de {len(batch)} registros en esta página.')
    st.button('Página siguiente ↓',on_click=move,args=(1,),disabled=st.session_state.page>=pages)
