import streamlit as st
from archive_engine import wayback
from common_archive import search as cc_search
from photo_recovery import recover
from gallery_scan import explore
import requests, json, re, concurrent.futures, time, queue
from urllib.parse import urlparse
st.set_page_config(page_title='Buscador Antiguo',page_icon='🔎',layout='wide')
st.title('🔎 Buscador Antiguo 8.0 beta')
st.caption('Archivos históricos públicos · sin tope propio de resultados')
domain=st.text_input('Dominio','skinography.net')
a,b=st.slider('Años',1996,2026,(1996,2026))
size=st.selectbox('Fotos por página',[20,40,80,160],index=0)
BATCH=500
experimental=st.checkbox('Motor mejorado por años (experimental)',value=True)

def query(source,domain,a,b):
    if source=='Wayback Machine' and experimental:
        out=[]; errors=[]
        for kind,item in wayback(domain,a,b):
            if kind=='image': out.append(item)
            elif kind=='error': errors.append(item)
        return out, ' · '.join(errors) if errors else 'Consulta por años finalizada'
    way=source.startswith('Wayback')
    endpoint='https://web.archive.org/cdx/search/cdx' if way else 'https://arquivo.pt/wayback/cdx'
    out=[]; seen=set(); offset=0; resume=None
    try:
        while True:
            params={'url':domain,'matchType':'domain','from':a,'to':b,'output':'json','limit':BATCH,'filter':['statuscode:200','mimetype:image/.*'] if way else ['=status:200','~mime:image/.*']}
            if way:
                params['showResumeKey']='true'
                if resume: params['resumeKey']=resume
            else: params['offset']=offset
            r=requests.get(endpoint,params=params,timeout=60,headers={'User-Agent':'BuscadorAntiguo/6.2'});r.raise_for_status()
            if not r.text.strip(): break
            if way:
                data=r.json(); rows=[]; nextkey=None
                if not data: break
                for x in data[1:]:
                    if isinstance(x,list) and len(x)==len(data[0]): rows.append(dict(zip(data[0],x)))
                    elif isinstance(x,list) and len(x)==1: nextkey=x[0]
            else:
                rows=[json.loads(x) for x in r.text.splitlines() if x.strip()]
            if not rows: break
            fresh=0
            for x in rows:
                u=x.get('original') or x.get('url'); t=x.get('timestamp','')
                if not u or not re.fullmatch(r'\d{14}',t) or urlparse(u).scheme not in ('http','https'): continue
                if (u,t) in seen: continue
                seen.add((u,t)); fresh+=1
                out.append((source,t,u,('https://web.archive.org/web/' if way else 'https://arquivo.pt/wayback/')+t+'id_/'+u))
            if not fresh: return out,'Paginación repetida o sin registros válidos; cobertura no confirmada'
            if way:
                if not nextkey: break
                if nextkey==resume: return out,'Cursor repetido; cobertura no confirmada'
                resume=nextkey
            else:
                if len(rows)<BATCH: break
                offset+=len(rows)
            time.sleep(.5)
        return out,'Fin de resultados devueltos por el proveedor'
    except Exception as e: return out,f'Consulta incompleta: {type(e).__name__}: {e}'

if st.button('Buscar fotografías archivadas',type='primary'):
    d=domain.strip().lower()
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}',d): st.error('Introduce un dominio válido.');st.stop()
    st.session_state.restricted=set();st.session_state.rows=[];st.session_state.errors=[];st.session_state.page=1
    events=queue.Queue()
    tasks=[('Wayback Machine',y,y) for y in range(b,a-1,-1)] if experimental else [('Wayback Machine',a,b)]
    if experimental: tasks.append(('Wayback índice de imágenes',a,b))
    tasks.insert(0,('Common Crawl',a,b))
    tasks.insert(0,('Arquivo.pt',a,b))
    def worker(source,lo,hi):
        try:
            if source=='Common Crawl':
                for kind,item in cc_search(d,lo,hi): events.put((kind,item))
            elif source=='Wayback Machine' and experimental:
                for kind,item in wayback(d,lo,hi,include_pages=True):
                    events.put((kind,item))
            else:
                found,msg=query(source,d,lo,hi)
                for item in found: events.put(('image',item))
                events.put(('note',f'{source}: {msg}'))
        except Exception as e:
            events.put(('error',f'{source} {lo}: {e}'))
        finally:
            events.put(('done',f'{source} {lo}–{hi}'))
    status=st.empty()
    progress=st.progress(0)
    preview=st.container()
    seen=set(); scanned=set(); gallery_pending=0; done=0; pending=0; failed=[]; photos=[]; fingerprints={}
    st.session_state.photos=photos
    st.session_state.failed=failed
    st.session_state.records=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool, concurrent.futures.ThreadPoolExecutor(max_workers=2) as downloads, concurrent.futures.ThreadPoolExecutor(max_workers=1) as galleries:
        def scan(t,u):
            try:
                for row in explore(d,t,u): events.put(('image',row))
            finally: events.put(('gallery_done',None))
        def download(row):
            try: events.put(('photo',(row,recover(row))))
            except Exception: events.put(('photo',(row,None)))
        for task in tasks: pool.submit(worker,*task)
        while done<len(tasks) or pending or gallery_pending:
            try: kind,item=events.get(timeout=1)
            except queue.Empty:
                status.info(f'Registros: {len(seen)} · Fotos únicas: {len(photos)} · Galerías pendientes: {gallery_pending} · Pendientes: {pending}')
                continue
            if kind=='page' and item not in scanned:
                scanned.add(item); gallery_pending+=1; galleries.submit(scan,*item)
            elif kind=='restricted': st.session_state.restricted.add(item)
            elif kind=='gallery_done': gallery_pending-=1
            elif kind=='image' and (item[0].split()[0],item[1],item[2]) not in seen:
                seen.add((item[0].split()[0],item[1],item[2])); pending+=1
                downloads.submit(download,item)
            elif kind=='photo':
                pending-=1
                row,result=item
                if result is None: failed.append(row)
                else:
                    _,data,exact,h,area=result
                    idx=fingerprints.get(exact)
                    if idx is None:
                        # Conservative perceptual comparison, only for the same original URL.
                        idx=next((i for i,p in enumerate(photos) if p[0][2]==row[2] and (p[3]^h).bit_count()<=2),None)
                    if idx is None:
                        fingerprints[exact]=len(photos);photos.append(result)
                        if len(photos)<=20:
                            with preview:
                                st.image(data,caption=f'{row[0]} · {row[1][:8]}')
                    else:
                        fingerprints[exact]=idx
                        if area>photos[idx][4]: photos[idx]=result
            elif kind in ('error','note'): st.session_state.errors.append(item)
            elif kind=='done':
                done+=1; progress.progress(done/len(tasks))
            st.session_state.records=len(seen)
            status.info(f'Registros: {len(seen)} · Fotos únicas: {len(photos)} · Pendientes: {pending} · No recuperadas: {len(failed)}')
    if st.session_state.errors and not photos:
        status.warning('No se recuperaron imágenes. Revisa los avisos de conexión y cobertura; no se puede confirmar que no existan fotos.')
    else:
        status.success(f'Búsqueda terminada: {len(photos)} imágenes únicas recuperadas.')
    preview.empty()
for msg in st.session_state.get('errors',[]): st.write(msg)
if st.session_state.get('restricted'):
    with st.expander('Capturas con acceso restringido (401/403)'):
        st.caption('No se han solicitado estas capturas. Un código de acceso restringido no demuestra que existan fotografías privadas.')
        st.write(f'{len(st.session_state.restricted)} capturas restringidas en el índice')
if 'photos' in st.session_state:
    photos=st.session_state.photos
    st.subheader(f'{len(photos)} imágenes únicas recuperadas')
    st.caption(f"Registros: {st.session_state.records} · No recuperados: {len(st.session_state.failed)}")
    if st.session_state.failed:
        with st.expander('Registros no recuperados'):
            st.caption('Son candidatos, no fotografías confirmadas. Pueden ser archivos inexistentes, formatos incompatibles o errores del archivo histórico.')
            st.download_button('Descargar listado de diagnóstico', '\n'.join(f'{r[1]} {r[2]}' for r in st.session_state.failed), file_name='no_recuperados.txt')
    if not photos: st.info('No se han recuperado fotografías en esta búsqueda.');st.stop()
    pages=(len(photos)+size-1)//size
    st.session_state.page=min(st.session_state.get('page',1),pages)
    def move(n): st.session_state.page=max(1,min(pages,st.session_state.page+n))
    c1,c2,c3=st.columns(3)
    c1.button('Anterior',on_click=move,args=(-1,),disabled=st.session_state.page<=1)
    c2.number_input('Página',min_value=1,max_value=pages,key='page',step=1)
    c3.button('Siguiente',on_click=move,args=(1,),disabled=st.session_state.page>=pages)
    st.caption(f'Página {st.session_state.page} de {pages} · {len(photos)} fotos')
    start=(st.session_state.page-1)*size
    for i,p in enumerate(photos[start:start+size]):
        if i%2==0: cols=st.columns(2)
        with cols[i%2]:
            st.image(p[1]);st.caption(f'{start+i+1} · {p[0][0]} · {p[0][1][:8]}')
            st.link_button('Abrir captura',p[0][3])
    st.button('Página siguiente ↓',on_click=move,args=(1,),disabled=st.session_state.page>=pages)
