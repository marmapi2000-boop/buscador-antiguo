import base64
import math
import time
from io import BytesIO
from urllib.parse import urlsplit
from uuid import UUID

import requests
import streamlit as st
from PIL import Image, ImageOps

RUNWAY = 'https://api.dev.runwayml.com/v1'
PORTAL = 'https://dev.runwayml.com/'
RATIOS = {'Horizontal (16:9)': (1280, 720), 'Vertical (9:16)': (720, 1280), 'Cuadrado (1:1)': (960, 960)}


class VideoError(Exception):
    pass


def photo_from_upload(upload):
    if not 0 < upload.size <= 12 * 1024 * 1024:
        raise VideoError('La foto debe ocupar como máximo 12 MB.')
    try:
        upload.seek(0)
        with Image.open(upload, formats=('JPEG', 'PNG', 'WEBP')) as source:
            if source.width * source.height > 32_000_000:
                raise VideoError('La foto no puede superar los 32 megapíxeles.')
            return ImageOps.exif_transpose(source).convert('RGB')
    except (OSError, ValueError, Image.DecompressionBombError):
        raise VideoError('No se pudo leer la foto. Usa un JPG, PNG o WebP válido.') from None


def image_payload(photo, size):
    # Re-encode without original EXIF, including location.
    frame = ImageOps.fit(photo, size, method=Image.Resampling.LANCZOS)
    frame.info.clear()
    out = BytesIO()
    frame.save(out, format='JPEG', quality=89)
    return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')


def task_id(value):
    try:
        return str(UUID(value.strip()))
    except (AttributeError, ValueError):
        raise VideoError('El identificador del trabajo no es válido.') from None


def runway_request(method, path, key, payload=None):
    try:
        response = requests.request(method, RUNWAY + path,
            headers={'Authorization': 'Bearer ' + key, 'X-Runway-Version': '2024-11-06'},
            json=payload, timeout=(5, 25), allow_redirects=False)
    except requests.RequestException:
        detail = (' No se sabe si se creó el trabajo. Comprueba tu cuenta antes de volver a generar.'
                  if method == 'POST' else ' Vuelve a consultar en unos segundos.')
        raise VideoError('No se pudo conectar con Runway.' + detail) from None
    if not 200 <= response.status_code < 300:
        messages = {
            400: 'Runway no aceptó la foto o la descripción. Revisa los datos.',
            401: 'Runway no reconoce esa clave de API.',
            402: 'La cuenta de Runway no tiene créditos suficientes.',
            403: 'La clave no tiene permiso para esta operación.',
            404: 'No se encontró el vídeo con esta cuenta.',
            429: 'Runway ha alcanzado su límite de solicitudes. Prueba más tarde.',
        }
        fallback = ('Runway no confirmó la solicitud. Comprueba tu cuenta antes de volver a generar.'
                    if method == 'POST' else 'Runway no pudo consultar el trabajo.')
        raise VideoError(messages.get(response.status_code, fallback))
    try:
        data = response.json()
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    raise VideoError('Runway respondió en un formato inesperado. Comprueba tu cuenta antes de repetir.')


def video_bytes(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ''
        # Only the provider's documented CDN or its own domains; never follow redirects.
        if (parsed.scheme != 'https' or parsed.username or parsed.password or
                parsed.port not in (None, 443) or not host.endswith(('.cloudfront.net', '.runwayml.com', '.runway.com'))):
            raise VideoError('No se reconoció el servidor del vídeo. Revisa el resultado en Runway.')
        with requests.get(url, timeout=(5, 20), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                raise VideoError('No se pudo descargar el vídeo. Prueba a consultar el estado otra vez.')
            if response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower() not in ('video/mp4', 'application/octet-stream'):
                raise VideoError('El archivo recibido no es un MP4.')
            out = bytearray()
            deadline = time.monotonic() + 30
            for chunk in response.iter_content(chunk_size=65536):
                out.extend(chunk)
                if len(out) > 40 * 1024 * 1024 or time.monotonic() > deadline:
                    raise VideoError('El vídeo supera el límite de descarga de la app.')
    except (requests.RequestException, ValueError, TypeError):
        raise VideoError('No se pudo descargar el vídeo de Runway.') from None
    if len(out) < 12 or out[4:8] != b'ftyp':
        raise VideoError('El archivo recibido no es un MP4 válido.')
    return bytes(out)


def generative_video():
    st.subheader('Anima una foto con IA')
    st.caption('Runway Gen-4 Turbo genera movimiento nuevo a partir de tu foto. El resultado es un MP4 sin sonido.')
    st.link_button('Abrir el portal de Runway', PORTAL)
    key = st.text_input('Clave de API de Runway', type='password', max_chars=512, key='rw_key').strip()
    st.caption('Usa tu propia clave. No se guarda en GitHub ni se comparte entre usuarios. Al generar, Runway recibe la foto y el texto.')
    upload = st.file_uploader('Sube una foto propia o autorizada', type=['jpg', 'jpeg', 'png', 'webp'], key='rw_upload')
    photo = None
    if upload is not None:
        try:
            photo = photo_from_upload(upload)
            preview = photo.copy()
            preview.thumbnail((560, 420))
            st.image(preview)
        except VideoError as error:
            st.warning(str(error))
    prompt = st.text_area('¿Qué quieres que se mueva?', max_chars=450,
                          placeholder='Ejemplo: las olas se acercan despacio a la orilla', key='rw_prompt')
    fmt = st.selectbox('Formato del vídeo', list(RATIOS), key='rw_fmt')
    seconds = st.radio('Duración del vídeo', [5, 10], horizontal=True, key='rw_seconds')
    st.caption('El encuadre se recorta al formato elegido.')
    st.caption(f'Coste estimado: {seconds * 5} créditos de Runway ({seconds * .05:.2f} USD) por vídeo.')
    st.markdown('[Tarifas de la API de Runway](https://docs.dev.runwayml.com/guides/pricing/)')
    allowed = st.checkbox('Tengo permiso para usar la foto y acepto enviarla a Runway y usar mis créditos.', key='rw_permission')
    current = st.session_state.get('rw_task', '')
    status = st.session_state.get('rw_status', '')
    active = bool(current and status not in ('SUCCEEDED', 'FAILED', 'CANCELLED', 'CANCELED'))
    if st.button('Generar vídeo con IA', type='primary',
                 disabled=not (key and photo is not None and prompt.strip() and allowed) or active):
        try:
            size = RATIOS[fmt]
            with st.spinner('Enviando la foto a Runway…'):
                data = runway_request('POST', '/image_to_video', key, {
                    'model': 'gen4_turbo', 'ratio': f'{size[0]}:{size[1]}',
                    'duration': seconds, 'promptText': prompt.strip(),
                    'promptImage': image_payload(photo, size),
                })
            st.session_state['rw_task'] = task_id(data.get('id'))
            st.session_state['rw_status'] = 'PENDING'
            st.session_state['rw_last_check'] = 0.0
            st.session_state.pop('rw_result', None)
            st.rerun()
        except VideoError as error:
            st.error(str(error))

    if current:
        st.caption('Guarda este identificador si vas a cerrar la pestaña:')
        st.code(current, language=None)
    with st.expander('Recuperar un vídeo de otra sesión'):
        previous = st.text_input('Identificador del trabajo', max_chars=36, key='rw_recover')
        if st.button('Cargar identificador', disabled=not (key and previous.strip()) or active):
            try:
                st.session_state['rw_task'] = task_id(previous)
                st.session_state['rw_status'] = 'PENDING'
                st.session_state['rw_last_check'] = 0.0
                st.session_state.pop('rw_result', None)
                st.rerun()
            except VideoError as error:
                st.warning(str(error))
    if not current:
        return
    if status in ('FAILED', 'CANCELLED', 'CANCELED'):
        st.warning('Runway no completó la generación. Puedes ajustar la foto o el texto y crear otro vídeo.')
    elif 'rw_result' not in st.session_state:
        st.info('El vídeo puede tardar unos minutos. Consultar el estado no crea otro vídeo.')
        if st.button('Consultar estado', disabled=not key):
            now = time.monotonic()
            if now - st.session_state.get('rw_last_check', 0.0) < 5:
                st.caption('Espera unos segundos antes de volver a consultar.')
            else:
                st.session_state['rw_last_check'] = now
                try:
                    with st.spinner('Consultando a Runway…'):
                        task = runway_request('GET', '/tasks/' + current, key)
                        new_status = task.get('status', 'PENDING')
                        if new_status == 'SUCCEEDED':
                            outputs = task.get('output')
                            if not isinstance(outputs, list) or not outputs or not isinstance(outputs[0], str):
                                raise VideoError('Runway no devolvió el archivo de vídeo.')
                            st.session_state['rw_result'] = video_bytes(outputs[0])
                        st.session_state['rw_status'] = new_status
                    if new_status in ('SUCCEEDED', 'FAILED', 'CANCELLED', 'CANCELED'):
                        st.rerun()
                    st.caption('Runway sigue preparando el vídeo.')
                except VideoError as error:
                    st.warning(str(error))
    if 'rw_result' in st.session_state:
        st.success('Vídeo generado')
        st.video(st.session_state['rw_result'])
        st.download_button('Descargar vídeo MP4', st.session_state['rw_result'], 'foto-animada-ia.mp4', 'video/mp4')
    elif st.button('Quitar este trabajo de la pantalla'):
        # This does not cancel the provider's task or change billing.
        for state in ('rw_task', 'rw_status', 'rw_last_check', 'rw_result'):
            st.session_state.pop(state, None)
        st.rerun()
    if 'rw_result' not in st.session_state:
        st.caption('Quitar el trabajo de la pantalla no lo cancela en Runway.')


st.title('🎬 Buscador Antiguo 8.0 experimental')
mode = st.radio('Herramienta', ['IA generativa', 'Animación gratuita'])
if mode == 'IA generativa':
    generative_video()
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
