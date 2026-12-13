import streamlit as st
import requests, concurrent.futures, re
from urllib.parse import urlparse
st.set_page_config(page_title='Buscador Antiguo',page_icon='🔎',layout='wide')
st.title('🔎 Buscador Antiguo 6.0')
st.caption('Explorador de archivos históricos públicos')
domain=st.text_input('Dominio','skinography.net')
a,b=st.slider('Años',1996,2026,(2016,2024))
limit=st.selectbox('Máximo de registros por fuente',[50,100,250],index=1)
def query(source,domain,a,b,limit):
    way=source=='Wayback Machine'
    endpoint='https://web.archive.org/cdx/search/cdx' if way else 'https://arquivo.pt/wayback/cdx'
    params={'url':domain,'matchType':'domain','from':a,'to':b,'output':'json','limit':limit,'filter':['statuscode:200','mimetype:image/.*'] if way else ['=status:200','~mime:image/.*']}
    r=requests.get(endpoint,params=params,timeout=45,headers={'User-Agent':'BuscadorAntiguo/6.0'});r.raise_for_status()
    if not r.text.strip(): return []
    if way:
        data=r.json(); rows=[dict(zip(data[0],x)) for x in data[1:]] if data else []
    else:
        import json
        rows=[json.loads(x) for x in r.text.splitlines() if x.strip()]
    out=[]
    for x in rows:
        u=x.get('original') or x.get('url'); t=x.get('timestamp','')
        if u and re.fullmatch(r'\d{14}',t) and urlparse(u).scheme in ('http','https'):
            out.append((source,t,u,('https://web.archive.org/web/' if way else 'https://arquivo.pt/wayback/')+t+'id_/'+u))
    return out
if st.button('Buscar fotografías archivadas',type='primary'):
    d=domain.strip().lower()
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}',d): st.error('Introduce un dominio válido.');st.stop()
    st.session_state.rows=[];st.session_state.errors=[]
    with st.spinner('Consultando archivos históricos…'):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures={pool.submit(query,s,d,a,b,limit):s for s in ['Wayback Machine','Arquivo.pt']}
            for f in concurrent.futures.as_completed(futures):
                try:
                    rows=f.result();st.session_state.rows.extend(rows);st.session_state.errors.append(f'{futures[f]}: {len(rows)} registros')
                except Exception as e: st.session_state.errors.append(f'{futures[f]}: error de consulta ({type(e).__name__})')
for msg in st.session_state.get('errors',[]): st.write(msg)
rows=list({r[2]:r for r in st.session_state.get('rows',[])}.values())
if 'rows' in st.session_state:
    st.subheader(f'{len(rows)} registros únicos (no imágenes verificadas)')
    if not rows: st.info('No se han obtenido registros. Revisa los diagnósticos; un error no significa que no existan fotos.')
    for i,r in enumerate(rows[:100]):
        if i%3==0: cols=st.columns(3)
        with cols[i%3]:
            st.image(r[3]);st.caption(f'{r[0]} · {r[1][:8]}');st.link_button('Abrir captura',r[3])
