"""Public-source adapters and WARC replay validation."""
import gzip
import json
from queue import Queue
from unittest import TestCase
from unittest.mock import patch

import archivo_common70 as c
import archivo_rapido70 as a

T='20171108001213'
ORIG='https://example.org/lookout.jpg'
WARC='crawl-data/CC-MAIN-2023-50/segments/1704567890.12/warc/CC-MAIN-example.warc.gz'


class MoreSourcesTests(TestCase):
    def test_commoncrawl_batches_sample_older_and_newer_years(self):
        c.collection_samples.cache_clear()
        ids=['CC-MAIN-2026-32','CC-MAIN-2026-21','CC-MAIN-2022-05','CC-MAIN-2018-24']
        with patch.object(c,'get',return_value=json.dumps([{'id':i} for i in ids]).encode()):
            self.assertEqual(c.collection_samples(),(ids[0],ids[-1],ids[2]))
        c.collection_samples.cache_clear()

    def test_byte_range_validates_capture_and_rejects_another_url(self):
        header=(b'WARC/1.0\r\nWARC-Type: response\r\nWARC-Target-URI: '+
                ORIG.encode()+b'\r\n\r\nHTTP/1.1 200 OK\r\nContent-Type: image/png\r\n\r\npicture')
        raw=gzip.compress(header)
        locator=c.location({'filename':WARC,'offset':100,'length':len(raw)})
        with patch.object(c,'get',return_value=raw) as api:
            self.assertEqual(c.payload(locator,ORIG),b'picture')
            self.assertEqual(api.call_args.kwargs['byte_range'],(100,len(raw)))
            with self.assertRaises(ValueError):
                c.payload(locator,'https://different.example/a.jpg')
            with self.assertRaises(ValueError):
                c.payload(locator.replace(c.DATA,'https://evil.example'),ORIG)

    def test_commoncrawl_never_returns_raw_bucket_link_in_result_metadata(self):
        with patch.object(c,'records_for',return_value=(
                    c.INDEX+'/CC-MAIN-2023-50-index?url=example.org',
                    [{'timestamp':T,'url':ORIG,'stored_range':c.location(
                     {'filename':WARC,'offset':1,'length':120})}])):
            q=Queue()
            self.assertEqual(a.common_job('example.org',0,q),'')
            _, rows=q.get()
            self.assertEqual(rows[0][0], 'Common Crawl')
            self.assertTrue(rows[0][4].startswith(c.INDEX))

    def test_arquivo_page_returns_reference_before_photo_checks(self):
        page='https://example.org/galeria/'
        link='https://arquivo.pt/wayback/'+T+'/'+page
        raw='https://arquivo.pt/noFrame/replay/'+T+'id_/'+page
        found={'response_items':[{'title':'Miradores','originalURL':page,'tstamp':T,
               'linkToArchive':link,'linkToOriginalFile':raw,'mimeType':'text/html',
               'snippet':'Excursión a <b>Lisboa</b>'}]}
        with patch.object(a,'bounded',side_effect=[
                json.dumps(found).encode(), b'<img src="/lookout.jpg" alt="Mirador">']):
            q=Queue()
            a.arquivo_pages('Lisboa','example.org',0,q)
            _, pages=q.get()
            _, images=q.get()
        self.assertEqual(pages[0][2],page)
        self.assertEqual(pages[0][3],'')
        self.assertEqual(images[0][2],ORIG)
        self.assertIn('im_/',images[0][3])
        self.assertIn('Lisboa',images[0][6])

    def test_no_scope_mismatch_in_arquivo_domain(self):
        data='\n'.join(json.dumps({'url':u,'timestamp':T}) for u in [
                       ORIG,'https://other.example/test.jpg']).encode()
        with patch.object(a,'bounded',return_value=data):
            q=Queue()
            a.arquivo_domain('example.org',0,q)
        kind,rows=q.get()
        self.assertEqual(kind,'scoped-rows')
        self.assertEqual(len(rows),1)
