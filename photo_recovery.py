import io, hashlib, base64, re
import requests
from PIL import Image, ImageOps

def recover(row):
    source,t,u,link=row
    urls=[link,link.replace(t+'id_/',t+'im_/')] if source.startswith('Wayback') else [link]
    for url in dict.fromkeys(urls):
        try:
            if source=='Common Crawl':
                from common_archive import fetch
                data=fetch(url)
            else:
                with requests.get(url,timeout=(8,15),stream=True) as r:
                    r.raise_for_status()
                    data=bytearray()
                    for chunk in r.iter_content(65536):
                        data.extend(chunk)
                        if len(data)>25000000: raise ValueError('Image exceeds memory safety threshold')
            match=re.fullmatch(rb'\s*(?:data:image/[\w.+-]+;base64,)?([A-Za-z0-9+/=\r\n]+)\s*',data)
            if match:
                try: data=base64.b64decode(re.sub(rb'\s+',b'',match.group(1)),validate=True)
                except ValueError: pass
            with Image.open(io.BytesIO(data)) as im:
                im=ImageOps.exif_transpose(im).convert('RGB')
                area=im.width*im.height
                small=im.resize((32,32))
                exact=hashlib.sha256(small.tobytes()).hexdigest()
                gray=im.convert('L').resize((9,8))
                p=list(gray.getdata())
                h=sum((p[y*9+x]>p[y*9+x+1])<< (y*8+x) for y in range(8) for x in range(8))
                im.thumbnail((1200,1200))
                buf=io.BytesIO();im.save(buf,format='JPEG',quality=85)
                return row,buf.getvalue(),exact,h,area
        except (requests.RequestException,OSError,ValueError,Image.DecompressionBombError): continue
    return None
