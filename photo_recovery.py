import io, hashlib
import requests
from PIL import Image, ImageOps

def recover(row):
    source,t,u,link=row
    urls=[link,link.replace(t+'id_/',t+'im_/')] if source.startswith('Wayback') else [link]
    for url in dict.fromkeys(urls):
        try:
            with requests.get(url,timeout=(8,15),stream=True) as r:
                r.raise_for_status()
                if not r.headers.get('Content-Type','').lower().startswith(('image/','application/octet-stream')): continue
                data=bytearray()
                for chunk in r.iter_content(65536):
                    data.extend(chunk)
                    if len(data)>25000000: raise ValueError('Image exceeds memory safety threshold')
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
