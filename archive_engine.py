import json, re
import requests
from urllib.parse import urlsplit
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

def session():
    s=requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(total=2,backoff_factor=1,status_forcelist=[429,500,502,503,504],respect_retry_after_header=True)))
    return s

def parse_cdx(body):
    data=json.loads(body)
    if not data: return [],None
    header=data[0]
    rows=[]; cursor=None
    for row in data[1:]:
        if not row: continue
        if len(row)==1: cursor=row[0]
        elif len(row)==len(header): rows.append(dict(zip(header,row)))
    return rows,cursor

def wayback(domain,start,end,include_pages=False):
    s=session()
    for year in range(start,end+1):
        cursor=None; seen=set()
        while True:
            p=dict(url=domain,matchType="domain",output="json",limit=500,showResumeKey="true",**{"from":year,"to":year})
            if cursor: p["resumeKey"]=cursor
            try:
                r=s.get("https://web.archive.org/cdx/search/cdx",params=p,timeout=45)
                r.raise_for_status()
                if not r.text.strip(): break
                rows,nxt=parse_cdx(r.text)
            except Exception as e:
                yield "error",f"Wayback {year}: {e}"
                break
            for row in rows:
                u=row.get("original",""); t=row.get("timestamp","")
                if urlsplit(u).scheme not in ("http","https") or not t.isdigit(): continue
                mime=row.get("mimetype","")
                if row.get("statuscode") in ("401","403"):
                    yield "restricted",(t,u,row["statuscode"])
                    continue
                if row.get("statuscode")=="200" and (mime.startswith("image/") or re.search(r"\.(?:jpg|jpeg|png|gif|webp|bmp|tiff?|avif|ico|heic)(?:[?#]|$)",u,re.I) or mime=="application/octet-stream"):
                    yield "image",("Wayback",t,u,"https://web.archive.org/web/"+t+"id_/"+u)
                elif include_pages and row.get("statuscode")=="200" and (mime.startswith("text/") or mime in ("application/javascript","application/json","application/xml")):
                    yield "page",(t,u)
            if not nxt: break
            if nxt in seen:
                yield "error",f"Wayback {year}: cursor repetido"
                break
            seen.add(nxt);cursor=nxt
