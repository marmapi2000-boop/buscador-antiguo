"""Read-only, opt-in gallery of photographs curated by an authorized Discord publisher."""
import hmac
import os
import re
import unicodedata
from urllib.parse import urlparse

import requests
import streamlit as st

API = "https://discord.com/api/v10"
PAGE_SIZE = 50
CHANNEL_MARKER = "[GALERIA PUBLICA]"
POST_MARKER = "[GALERIA]"
VIEW_CHANNEL = 1 << 10
ADMINISTRATOR = 1 << 3
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
SECRET_NAMES = (
    "DISCORD_GALLERY_BOT_TOKEN",
    "DISCORD_GALLERY_GUILD_ID",
    "DISCORD_GALLERY_CHANNEL_ID",
    "DISCORD_GALLERY_PUBLISHER_ID",
    "DISCORD_GALLERY_ACCESS_KEY",
)


class GalleryError(Exception):
    pass


def secret(name):
    value = os.environ.get(name)
    if value is None:
        try:
            value = st.secrets.get(name, "")
        except Exception:
            value = ""
    return str(value or "").strip()


def snowflake(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9]{17,20}", value))


def get_discord(token, path, params=None):
    try:
        reply = requests.get(
            API + path,
            headers={"Authorization": "Bot " + token, "User-Agent": "BuscadorAntiguoGallery/8.0"},
            params=params,
            timeout=(5, 15),
            allow_redirects=False,
        )
        if reply.status_code == 429:
            raise GalleryError("Discord solicita esperar antes de volver a consultar.")
        if reply.status_code in (401, 403, 404):
            raise GalleryError("No hay acceso al canal. Revisa el bot y sus permisos.")
        if reply.status_code != 200:
            raise GalleryError("Discord no completó la consulta.")
        return reply.json()
    except requests.exceptions.RequestException:
        raise GalleryError("No se pudo conectar con Discord.") from None
    except ValueError:
        raise GalleryError("Discord devolvió una respuesta inesperada.") from None


def approved_channel(channel, roles, guild_id, channel_id):
    """Fail closed: only a marked, ordinary, non age-restricted guild gallery
    accessible to the server's default @everyone role."""
    if not isinstance(channel, dict) or not isinstance(roles, list):
        return False
    if (str(channel.get("id")) != channel_id
            or str(channel.get("guild_id")) != guild_id
            or channel.get("type") != 0
            or channel.get("nsfw") is not False
            or CHANNEL_MARKER not in str(channel.get("topic") or "")):
        return False
    everyone = next((role for role in roles if isinstance(role, dict)
                     and str(role.get("id")) == guild_id), None)
    if not everyone or not isinstance(channel.get("permission_overwrites"), list):
        return False
    try:
        perms = int(everyone["permissions"])
        if perms & ADMINISTRATOR:
            return False
        for override in channel["permission_overwrites"]:
            if str(override.get("id")) == guild_id and override.get("type") == 0:
                perms &= ~int(override["deny"])
                perms |= int(override["allow"])
            elif int(override.get("deny", 0)) & VIEW_CHANNEL:
                # A non-default role or member is intentionally denied access.
                # Do not expose such a channel in this app.
                return False
        return bool(perms & VIEW_CHANNEL)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def normalize(text):
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return " ".join(re.sub(r"[^\w]+|_", " ", text).split())


def matches(query, caption, filename):
    phrases = re.findall(r'["“]([^"”]+)["”]', query)
    rest = re.sub(r'["“][^"”]+["”]', " ", query)
    terms = [normalize(p) for p in phrases] + normalize(rest).split()
    fields = [normalize(caption), normalize(filename)]
    return all(any(re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", f)
                   for f in fields) for t in terms if t)


def valid_photo(attachment, channel_id):
    if not isinstance(attachment, dict) or attachment.get("content_type") not in PHOTO_TYPES:
        return False
    if not str(attachment.get("filename") or "") or str(attachment.get("filename")).upper().startswith("SPOILER_"):
        return False
    if not snowflake(str(attachment.get("id") or "")):
        return False
    url = attachment.get("url")
    if not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
        return (parsed.scheme == "https"
                and parsed.hostname in ("cdn.discordapp.com", "media.discordapp.net")
                and not parsed.username and not parsed.password and parsed.port is None
                and parsed.path.startswith("/attachments/" + channel_id + "/" + str(attachment["id"]) + "/"))
    except ValueError:
        return False


def gallery_items(messages, guild_id, channel_id, publisher_id, query):
    """Only explicitly exported posts from the configured gallery curator.
    No general message search, profiles, embeds, linked servers or unmarked posts."""
    output = []
    seen = set()
    for msg in messages:
        if not isinstance(msg, dict) or str(msg.get("channel_id")) != channel_id:
            continue
        mid = str(msg.get("id") or "")
        author = msg.get("author") or {}
        if (not snowflake(mid) or not isinstance(author, dict)
                or str(author.get("id")) != publisher_id or msg.get("webhook_id")):
            continue
        content = msg.get("content")
        if not isinstance(content, str) or not content.startswith(POST_MARKER):
            continue
        caption = " ".join(content[len(POST_MARKER):].split())[:500]
        attachments = msg.get("attachments") or []
        if not isinstance(attachments, list):
            continue
        for attachment in attachments:
            if not valid_photo(attachment, channel_id):
                continue
            aid = str(attachment["id"])
            filename = str(attachment["filename"])[:180]
            if aid in seen or not matches(query, caption, filename):
                continue
            seen.add(aid)
            output.append({
                "url": attachment["url"],
                "caption": caption or filename,
                "filename": filename,
                "date": str(msg.get("timestamp") or "")[:10],
                "origin": f"https://discord.com/channels/{guild_id}/{channel_id}/{mid}",
            })
    return output


def load_gallery(token, guild_id, channel_id, publisher_id, query, before=None):
    channel = get_discord(token, "/channels/" + channel_id)
    roles = get_discord(token, "/guilds/" + guild_id + "/roles")
    if not approved_channel(channel, roles, guild_id, channel_id):
        raise GalleryError("El canal no está autorizado como galería pública o tiene acceso restringido.")
    params = {"limit": PAGE_SIZE}
    if snowflake(before):
        params["before"] = before
    messages = get_discord(token, "/channels/" + channel_id + "/messages", params)
    if not isinstance(messages, list):
        raise GalleryError("Discord devolvió una respuesta inesperada.")
    ids = [str(m.get("id")) for m in messages if isinstance(m, dict) and snowflake(str(m.get("id")))]
    cursor = min(ids, key=int) if len(messages) == PAGE_SIZE and ids else None
    if before and cursor and int(cursor) >= int(before):
        cursor = None
    return gallery_items(messages, guild_id, channel_id, publisher_id, query), cursor


def setup_help():
    st.info("Para activar Discord, configura un bot y una galería que administras o tienes permiso expreso para publicar.")
    st.link_button("Portal de desarrolladores de Discord", "https://discord.com/developers/applications")
    with st.expander("Cómo activar la galería", expanded=True):
        st.markdown(
            "1. Crea un bot para tu servidor y autorízalo únicamente con **Ver canal** y "
            "**Leer historial de mensajes** en la galería que vas a compartir. "
            "No necesita permisos de administrador.\n"
            "2. Habilita **Message Content Intent** en el portal si el bot lo necesita para leer los pies de foto y adjuntos.\n"
            "3. Crea un canal de texto accesible a todos los miembros, no marcado como adulto, "
            "con el texto **[GALERIA PUBLICA]** en su tema. Elige un responsable que publique exclusivamente "
            "fotografías propias o autorizadas para mostrarse en esta aplicación.\n"
            "4. El responsable publica cada foto adjunta con **[GALERIA]** al inicio de su descripción. "
            "No aparecerán mensajes de otros participantes, mensajes sin esa marca ni adjuntos ocultos.\n"
            "5. En los Secrets de Streamlit, configura estos campos. Genera una clave de acceso larga y aleatoria "
            "y mantenla privada. No publiques los secretos en GitHub ni en el chat."
        )
        st.code(
            'DISCORD_GALLERY_BOT_TOKEN = "TOKEN_DEL_BOT"\n'
            'DISCORD_GALLERY_GUILD_ID = "ID_SERVIDOR"\n'
            'DISCORD_GALLERY_CHANNEL_ID = "ID_CANAL"\n'
            'DISCORD_GALLERY_PUBLISHER_ID = "ID_RESPONSABLE"\n'
            'DISCORD_GALLERY_ACCESS_KEY = "CLAVE_PRIVADA_DE_24_O_MAS_CARACTERES"',
            language="toml",
        )


def discord_native_search():
    st.subheader("Buscador interno de Discord")
    st.caption("No requiere bot ni clave de API. Utiliza tu cuenta de Discord y los canales de fotografía a los que tienes acceso autorizado.")
    left, right = st.columns(2)
    left.link_button("Abrir Discord", "https://discord.com/channels/@me", type="primary")
    right.link_button("Explorar comunidades públicas", "https://discord.com/discovery")
    st.markdown("**Desde el móvil:**\n"
                "1. Abre Discord y entra en una comunidad fotográfica.\n"
                "2. Pulsa la lupa y escribe las palabras que buscas.\n"
                "3. En los filtros, elige el tipo de contenido de imagen o archivo.\n"
                "4. Abre las publicaciones que coincidan.")
    st.caption("En el ordenador también puedes usar el filtro has: y combinarlo con tus palabras.")
    st.link_button("Ayuda oficial de búsqueda", "https://support.discord.com/hc/es/articles/115000468588")
    st.info("Discord realiza la consulta y muestra sus resultados dentro de Discord. Esta opción no importa ni rastrea conversaciones, ni realiza una búsqueda universal de todos los servidores.")


def show_discord_gallery():
    option = st.radio("Modo de Discord", ["Buscador interno (sin bot)", "Galería autorizada (con bot)"],
                      key="discord_access_mode")
    if option == "Buscador interno (sin bot)":
        st.session_state.pop("discord_gallery_page", None)
        discord_native_search()
        return
    st.subheader("Galería de Discord")
    st.caption("Busca en fotografías que el responsable de una galería autorizada ha publicado expresamente para compartir. No explora servidores ajenos ni mensajes privados.")
    token, guild_id, channel_id, publisher_id, key = [secret(n) for n in SECRET_NAMES]
    if (not token or not all(snowflake(v) for v in (guild_id, channel_id, publisher_id))
            or len(key) < 24 or key == 'CLAVE_PRIVADA_DE_24_O_MAS_CARACTERES'):
        st.session_state.pop("discord_gallery_page", None)
        setup_help()
        return
    entered = st.text_input("Clave privada de acceso a la galería", type="password",
                            key="discord_gallery_access")
    if not hmac.compare_digest(entered.encode("utf-8"), key.encode("utf-8")):
        st.session_state.pop("discord_gallery_page", None)
        if entered:
            st.warning("Clave incorrecta.")
        return
    query = st.text_input("Palabras o frase exacta", placeholder='"paisaje de montaña"', max_chars=180,
                          key="discord_gallery_query").strip()
    state = st.session_state.get("discord_gallery_page")
    same_query = bool(state and state["query"] == query)
    left, right = st.columns(2)
    first = left.button("Buscar fotos", type="primary", key="discord_gallery_search")
    more = right.button("Publicaciones anteriores", disabled=not (same_query and state["next"]),
                        key="discord_gallery_older")
    if first or more:
        before = state["next"] if more and same_query else None
        try:
            with st.spinner("Consultando la galería de Discord…"):
                photos, cursor = load_gallery(token, guild_id, channel_id, publisher_id, query, before)
            state = {"query": query, "photos": photos, "next": cursor}
            st.session_state["discord_gallery_page"] = state
            st.rerun()
        except GalleryError as error:
            st.session_state.pop("discord_gallery_page", None)
            st.warning(str(error))
            return
    if not same_query:
        return
    photos = state["photos"]
    st.subheader(f"{len(photos)} fotografías en esta página")
    if not photos:
        st.info("No hay coincidencias autorizadas en esta página. Si hay publicaciones anteriores, puedes revisarlas.")
    for i, photo in enumerate(photos):
        if i % 2 == 0:
            columns = st.columns(2)
        with columns[i % 2]:
            st.image(photo["url"])
            st.text(photo["caption"] + (" · " + photo["date"] if photo["date"] else ""))
            st.link_button(f"Abrir publicación original · {i + 1}", photo["origin"])
    st.caption("Cada consulta revisa hasta 50 publicaciones de la galería. Los adjuntos pueden caducar; vuelve a buscar para obtener sus enlaces vigentes.")
