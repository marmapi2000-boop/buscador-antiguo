import streamlit as st
from PIL import Image, ImageOps
from io import BytesIO
import math

st.title('🎬 Buscador Antiguo 8.0 experimental')
mode = st.radio('Herramienta', ['Animación gratuita', 'IA generativa'])
if mode == 'IA generativa':
    st.info('Motor generativo externo: requiere una cuenta y disponibilidad de GPU. No se garantiza una cuota ilimitada.')
    st.link_button('Explorar modelos de imagen a vídeo en Hugging Face', 'https://huggingface.co/models?pipeline_tag=image-to-video')
    st.caption('Utiliza fotografías propias o autorizadas y respeta las políticas del proveedor. La generación integrada aún no está conectada.')
    st.stop()
uploaded = st.file_uploader('Fotografía propia o autorizada', type=['jpg','jpeg','png','webp'])
effect = st.selectbox('Movimiento', ['Zoom suave','Desplazamiento horizontal','Zoom de salida'])
seconds = st.slider('Duración en segundos', 2, 10, 5)
if uploaded:
    try:
        im = ImageOps.exif_transpose(Image.open(uploaded)).convert('RGB')
        im.thumbnail((640,640))
        st.image(im)
        if st.button('Crear animación', type='primary'):
            frames=[]
            w,h=im.size
            for i in range(seconds*12):
                t=i/max(1,seconds*12-1)
                t=(1-math.cos(math.pi*t))/2
                scale=1+0.2*(1-t if effect=='Zoom de salida' else t)
                if effect=='Desplazamiento horizontal': scale=1.2
                cw,ch=max(1,int(w/scale)),max(1,int(h/scale))
                x=int((w-cw)*(t if effect=='Desplazamiento horizontal' else .5))
                y=(h-ch)//2
                frames.append(im.crop((x,y,x+cw,y+ch)).resize((w,h),Image.Resampling.LANCZOS))
            out=BytesIO()
            frames[0].save(out,format='GIF',save_all=True,append_images=frames[1:],duration=83,loop=0)
            st.session_state['animation_gif']=out.getvalue()
        if st.session_state.get('animation_gif'):
            st.image(st.session_state['animation_gif'])
            st.download_button('Descargar animación GIF',st.session_state['animation_gif'],'animacion.gif','image/gif')
    except Exception:
        st.error('No se pudo procesar la fotografía.')
st.caption('Sin cuota de generaciones propia. Duración y resolución limitadas para proteger los recursos del servidor.')
