import streamlit as st
from archive_engine import wayback
import requests, json, re, concurrent.futures, time, queue
from urllib.parse import urlparse
st.set_page_config(page_title='Buscador Antiguo',page_icon='🔎',layout='wide')
st.title('🔎 Buscador Antiguo 7.3 beta')
st.caption('Archivos históricos públicos · sin tope propio de resultados')
domain=st.text_input('Dominio','skinography.net')
a,b=st.slider('Años',1996,2026,(2016,2024))
BATCH=500
experimental=st.checkbox('Motor mejorado por años (experimental)',value=True)

def query(source,domain,a,b):
    if source=='Wayback Machine' and experimental:
        out=[]; errors=[]
        for kind,item in wayback(domain,a,b):
            if kind=='image': out.append(item)
            else: errors.append(item)
        return out, ' · '.join(errors) if errors else 'Consulta por años finalizada'
    way=source=='Wayback Machine'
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
    st.session_state.rows=[];st.session_state.errors=[];st.session_state.page=1
    events=queue.Queue()
    tasks=[('Wayback Machine',y,y) for y in range(b,a-1,-1)] if experimental else [('Wayback Machine',a,b)]
    tasks.append(('Arquivo.pt',a,b))
    def worker(source,lo,hi):
        try:
            if source=='Wayback Machine' and experimental:
                for kind,item in wayback(d,lo,hi):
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
    seen=set(); done=0; shown=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for task in tasks: pool.submit(worker,*task)
        while done<len(tasks):
            try: kind,item=events.get(timeout=1)
            except queue.Empty:
                status.info(f'Buscando… {len(seen)} registros encontrados · {done}/{len(tasks)} consultas terminadas')
                continue
            if kind=='image' and item not in seen:
                seen.add(item); st.session_state.rows.append(item)
                if shown<20:
                    with preview:
                        if shown==0: st.subheader('Primeras capturas encontradas')
                        if shown%2==0: cols=st.columns(2)
                        with cols[shown%2]:
                            st.image(item[3]); st.caption(f'{item[0]} · {item[1][:8]}')
                    shown+=1
            elif kind in ('error','note'): st.session_state.errors.append(item)
            elif kind=='done':
                done+=1; progress.progress(done/len(tasks))
            status.info(f'Buscando… {len(seen)} registros encontrados · {done}/{len(tasks)} consultas terminadas')
    status.success(f'Búsqueda terminada: {len(seen)} registros. Consulta todas las páginas debajo.')
for msg in st.session_state.get('errors',[]): st.write(msg)
if 'rows' in st.session_state:
    rows=list(dict.fromkeys(st.session_state.rows))
    if st.checkbox('Agrupar capturas de la misma URL',value=False): rows=list({r[2]:r for r in rows}.values())
    st.subheader(f'{len(rows)} registros (no imágenes verificadas)')
    if not rows: st.info('No se han obtenido registros. Revisa los diagnósticos.');st.stop()
    size=st.selectbox('Registros por página',[20,40,80,160],index=1)
    pages=(len(rows)+size-1)//size
    if st.session_state.get('page',1)>pages: st.session_state.page=pages
    def move(n): st.session_state.page=max(1,min(pages,st.session_state.page+n))
    c1,c2,c3=st.columns(3)
    c1.button('Anterior',on_click=move,args=(-1,),disabled=st.session_state.page<=1)
    c2.number_input('Página',min_value=1,max_value=pages,key='page',step=1)
    c3.button('Siguiente',on_click=move,args=(1,),disabled=st.session_state.page>=pages)
    start=(st.session_state.page-1)*size
    st.caption(f'Registros {start+1}–{min(start+size,len(rows))} de {len(rows)} · Página {st.session_state.page}/{pages}')
    for i,r in enumerate(rows[start:start+size]):
        if i%2==0: cols=st.columns(2)
        with cols[i%2]:
            st.image(r[3]);st.caption(f'{start+i+1} · {r[0]} · {r[1][:8]}');st.link_button('Abrir captura',r[3])
    st.button('Página siguiente ↓',on_click=move,args=(1,),disabled=st.session_state.page>=pages)
