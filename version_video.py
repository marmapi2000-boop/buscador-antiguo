import math
from io import BytesIO

import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageOps

WAN_SPACE = 'https://huggingface.co/spaces/zerogpu-aoti/wan2-2-fp8da-aoti-faster'
WAN_EMBED = 'https://zerogpu-aoti-wan2-2-fp8da-aoti-faster.hf.space/'
SCENE_SPACE = 'https://huggingface.co/spaces/black-forest-labs/FLUX.1-Kontext-Dev'
SCENE_EDITOR = 'https://black-forest-labs-flux-1-kontext-dev.hf.space/'


def free_video():
    st.subheader('Anima una foto con IA gratis')
    st.write('Wan 2.2 crea movimiento en la foto y devuelve un vídeo MP4. No necesitas una clave de API ni créditos de Runway.')
    st.caption('Hugging Face procesa la foto. Usa una imagen propia o autorizada y evita fotos sensibles.')
    st.info('La GPU gratuita es compartida y tiene cola y un límite diario. Si te pide iniciar sesión, basta con una cuenta gratuita.')
    st.markdown('En **Input Image**, sube la foto. En **Prompt**, describe el movimiento. Empieza con un clip corto y pulsa **Generate Video**. Descárgalo desde el reproductor.')
    # Gradio is on another origin, so Streamlit cannot make its iframe contents
    # responsive. Give phones the full viewport instead of nesting the form.
    st.markdown("""
        <style>
        @media (max-width: 930px), (hover: none) and (pointer: coarse) {
            .st-key-wan_desktop_embed { display: none !important; }
        }
        </style>
    """, unsafe_allow_html=True)
    st.link_button('Abrir generador a pantalla completa', WAN_EMBED, type='primary',
                   use_container_width=True)
    st.caption('Se abre en otra pestaña. En el móvil, puedes subir la foto y descargar el MP4 desde allí.')
    st.markdown(f'[Abrir en Hugging Face si necesitas iniciar sesión]({WAN_SPACE})')
    with st.container(key='wan_desktop_embed'):
        if st.toggle('Mostrar el generador aquí (ordenador)', key='free_video_embed'):
            components.iframe(WAN_EMBED, height=800, scrolling=True)


def free_scene():
    st.subheader('Crea una escena nueva a partir de una foto')
    st.write('Sube una foto de referencia y describe la escena que quieres. FLUX.1 Kontext genera una imagen nueva e intenta mantener los rasgos del rostro, aunque puede cambiarlos.')
    st.link_button('Abrir editor de escenas a pantalla completa', SCENE_EDITOR, type='primary',
                   use_container_width=True)
    st.markdown('1. Sube la foto en **Upload the image for editing**.\n'
                '2. Escribe la escena y pulsa **Run**.\n'
                '3. Descarga la imagen. Si quieres animarla, súbela después en **IA generativa gratis**.')
    st.caption('Ejemplo para copiar y adaptar:')
    st.code('Coloca a la persona de la foto en una calle de Tokio bajo la lluvia, con luces de neón. Conserva sus rasgos y la textura natural de la piel.', language=None)
    st.caption('Hugging Face y Black Forest Labs procesan la foto. Usa tu propia imagen o una autorizada. El servicio es gratuito con cupo y mantiene sus protecciones.')
    st.markdown(f'[Abrir en Hugging Face si necesitas iniciar sesión]({SCENE_SPACE})')



BOUDOIR_PRESETS = {
    'Luz suave de ventana': (
        'Edita esta foto de una persona adulta. Crea un retrato de boudoir '
        'editorial no explícito junto a una ventana, con cortinas claras, '
        'luz suave y un conjunto de satén opaco que cubra el cuerpo. '
        'Conserva el rostro y la textura natural de la piel. Sin desnudos.'
    ),
    'Blanco y negro de estudio': (
        'Edita esta foto de una persona adulta. Crea un retrato de boudoir '
        'editorial no explícito en blanco y negro, con fondo oscuro, '
        'iluminación lateral suave y una bata de terciopelo opaca y cerrada. '
        'Conserva el rostro y la textura natural de la piel. Sin desnudos.'
    ),
    'Editorial con luz cálida': (
        'Edita esta foto de una persona adulta. Crea un retrato editorial '
        'no explícito con lámparas cálidas, un fondo elegante y una camisa '
        'de seda opaca y abotonada. Mantén un encuadre de retrato y conserva '
        'el rostro y la textura natural de la piel. Sin desnudos.'
    ),
}


def free_boudoir():
    st.subheader('Boudoir no explícito')
    st.write('Elige un estilo de retrato para cambiar la luz, el fondo o el vestuario.')
    style = st.selectbox('Estilo de retrato', list(BOUDOIR_PRESETS), key='boudoir_style')
    st.caption('Copia este texto para usarlo en el editor:')
    st.code(BOUDOIR_PRESETS[style], language=None, wrap_lines=True)
    st.markdown('1. Copia el texto con el icono del recuadro.\n'
                '2. Abre el editor y sube la foto. Pega el texto en **Prompt**.\n'
                '3. Ejecuta la edición y descarga el resultado.')
    st.caption('El Buscador no recibe la foto. Solo se envía al editor externo si la subes allí. '
               'Hugging Face ofrece un cupo gratuito compartido; puede pedir inicio de sesión.')
    authorized = st.checkbox('La foto es de una persona adulta y es mía o tengo su permiso para editarla.',
                             key='boudoir_authorized')
    if authorized:
        st.link_button('Abrir editor boudoir a pantalla completa', SCENE_EDITOR,
                       type='primary', use_container_width=True)
        st.markdown(f'[Abrir en Hugging Face si necesitas iniciar sesión]({SCENE_SPACE})')


st.title('🎬 Buscador Antiguo 8.0 experimental')
mode = st.radio('Herramienta', ['IA generativa gratis', 'Crear escena con una foto', 'Boudoir no explícito', 'Animación GIF gratis (sin IA)', 'Galería de Discord'])
if mode == 'Galería de Discord':
    from discord_gallery import show_discord_gallery
    show_discord_gallery()
    st.stop()
if mode == 'Boudoir no explícito':
    free_boudoir()
    st.stop()
if mode == 'Crear escena con una foto':
    free_scene()
    st.stop()
if mode == 'IA generativa gratis':
    free_video()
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
st.caption('El GIF aplica zoom o desplazamiento; no genera movimiento dentro de la foto.')
