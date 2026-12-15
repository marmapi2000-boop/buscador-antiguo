import streamlit as st
from pathlib import Path
st.set_page_config(page_title='Buscador Antiguo',page_icon='🔎',layout='wide')
version=st.radio('Selecciona la versión de Buscador Antiguo',['6.2 · Actual','7.0 · Experimental','8.0 · Foto a vídeo'],key='__version_selector')
previous=st.session_state.get('__active_version')
if previous != version:
    for key in list(st.session_state.keys()):
        if not key.startswith('__'):
            del st.session_state[key]
    st.session_state['__active_version']=version
path=Path(__file__).with_name('version_estable.py' if version.startswith('6.2') else 'version_video.py' if version.startswith('8.0') else 'version_experimental.py')
source=path.read_text(encoding='utf-8')
source='\n'.join(line for line in source.splitlines() if not line.startswith('st.set_page_config('))
exec(compile(source,str(path),'exec'),{'__name__':'__main__','__file__':str(path)})
