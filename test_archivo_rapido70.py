import os
import unittest
from unittest.mock import patch
from io import BytesIO

from PIL import Image
from streamlit.testing.v1 import AppTest
import archivo_rapido70 as a

STAMP='20140202121212'
ORIG='https://example.org/fotos/torre.jpg'
ROW=a.record(a.FONTS[1],STAMP,ORIG,a.replay(STAMP,ORIG),
             'https://web.archive.org/web/'+STAMP+'/https://example.org/galeria/',
             'Torre de Bélem','Viaje a Lisboa','https://example.org/galeria/')


class ArchiveTests(unittest.TestCase):
    def test_literal_and_accentless_search(self):
        db=a.open_index()
        a.remember(db,ROW)
        self.assertEqual(len(list(a.search(db,'Belem','example.org'))),1)
        self.assertEqual(len(list(a.search(db,'NEAR("Lisboa")','example.org'))),1)
        self.assertEqual(list(a.search(db,'Belem','notexample.org')),[])

    def test_dedup_and_metadata_from_gallery(self):
        db=a.open_index()
        a.remember(db,a.record(a.FONTS[1],STAMP,ORIG,a.replay(STAMP,ORIG)))
        ident=a.remember(db,ROW)
        result=list(a.search(db,'Lisboa','example.org'))
        self.assertEqual([x[0] for x in result],[ident])

    def test_cross_domain_image_retains_profile_scope(self):
        db=a.open_index()
        a.remember(db,a.record(a.FONTS[1],STAMP,
                  'https://live.staticflickr.com/1/1_123abc.jpg','','','Lisboa','',
                  'https://www.flickr.com/photos/exemplo/123/'))
        self.assertEqual(len(list(a.search(db,'Lisboa','flickr.com/photos/exemplo'))),1)
        self.assertEqual(list(a.search(db,'Lisboa','flickr.com/photos/ex')) ,[])

    def test_nonarchive_urls_and_bad_targets(self):
        for url in ('https://arquivo.pt.evil.example/web/' + STAMP + '/https://example.org/a.jpg',
                    'https://arquivo.pt@evil.example/web/' + STAMP + '/https://example.org/a.jpg',
                    'https://web.archive.org/cdx/search/cdx'):
            self.assertIsNone(a.archive_url(url,'arquivo.pt'))
        for target in ('http://127.0.0.1','https://localhost','https://example.org:81','https://example.org/?x=1'):
            with self.assertRaises(ValueError):
                a.scope_url(target)

    def test_no_follow_redirect_from_archives_to_original(self):
        class Redirect:
            is_redirect=True
            status_code=302
            headers={'Location':'https://example.org/img.jpg'}
            def __enter__(self): return self
            def __exit__(self, *exc): pass
            def raise_for_status(self): pass
        with patch.object(a.requests,'get',return_value=Redirect()) as api:
            self.assertIsNone(a.bounded(ROW[3],500,follow_archive=True))
            self.assertEqual(api.call_count,1)
            self.assertFalse(api.call_args.kwargs['allow_redirects'])

    def test_preview_decodes_real_bytes(self):
        db=a.open_index()
        a.remember(db,ROW)
        r=list(a.search(db,'Lisboa','example.org'))[0]
        with patch.object(a,'bounded',return_value=b'<html>not an image</html>'):
            self.assertEqual(a.preview(r),('referencia',None,None))
        b=BytesIO()
        Image.new('RGB',(90,90),'red').save(b,'PNG')
        with patch.object(a,'bounded',return_value=b.getvalue()), patch.object(a.requests,'get') as api:
            status,thumbnail,digest=a.preview(r)
            self.assertEqual(status,'archivada')
            self.assertTrue(thumbnail and digest)
            api.assert_not_called()

    def test_streamed_result_remains_searchable_after_job(self):
        from concurrent.futures import Future
        from queue import Queue
        job = Queue()
        job.put(('rows',[ROW]))
        state = dict(workers={},queue=job,checks={},checked=set(),attempted=set(),
                     errors=[],blocked=set(),ids=set())
        db = a.open_index()
        class InlinePool:
            def submit(self, func, row):
                f = Future()
                f.set_result(('archivada',b'thumbnail','digest'))
                return f
        with patch.object(a,'pool',return_value=InlinePool()):
            self.assertTrue(a.read_job(state,db,'Lisboa','example.org'))
            self.assertFalse(a.read_job(state,db,'Lisboa','example.org'))
        self.assertEqual(list(a.search(db,'Belem','example.org'))[0][9],'archivada')
        self.assertEqual(db.execute('SELECT thumb FROM photo').fetchone()[0],b'thumbnail')

    def test_cdx_respects_pagination_cursor_and_scope(self):
        sample = ('[["timestamp","original"],["'+STAMP+'","'+ORIG+'"],'
                  '["'+STAMP+'","https://elsewhere.org/other.jpg"],[],["abc123"]]').encode()
        with patch.object(a,'bounded',return_value=sample) as api:
            rows, cursor = a.cdx('example.org',kind='imagen',cursor='before')
        self.assertEqual(rows,[(STAMP,ORIG)])
        self.assertEqual(cursor,'abc123')
        self.assertEqual(api.call_args.kwargs['params']['resumeKey'],'before')

    def test_express_asset_index_does_not_download_images(self):
        from queue import Queue
        q = Queue()
        with patch.object(a,'cdx',return_value=([(STAMP,ORIG)],'next')) as index, \
                patch.object(a,'from_gallery') as gallery:
            self.assertEqual(a.way_index_job('example.org',0,('prior',False,False),q),'')
            index.assert_called_once_with('example.org',kind='imagen',cursor='prior',quick=True)
            gallery.assert_not_called()
        kind, rows = q.get_nowait()
        self.assertEqual(kind,'rows')
        self.assertEqual(rows[0][3],a.replay(STAMP,ORIG))
        self.assertEqual(q.get_nowait(),('way-assets',('next',False)))

    def test_express_gallery_keeps_page_link_without_claiming_image(self):
        from queue import Queue
        q = Queue()
        origin='https://example.org/galeria/'
        with patch.object(a,'cdx',return_value=([(STAMP,origin)],'')):
            self.assertEqual(a.way_index_job('example.org/galeria',0,('',False,False),q,True),'')
        kind, rows = q.get_nowait()
        self.assertEqual(kind,'rows')
        self.assertEqual(rows[0][3],'')
        self.assertIn(origin,rows[0][4])
        self.assertEqual(q.get_nowait(),('way-gallery',True))

    def test_express_results_remain_visible_without_preview(self):
        from queue import Queue
        job=Queue()
        job.put(('rows',[ROW]))
        job.put(('way-assets',('next',False)))
        job.put(('way-gallery',True))
        state=dict(workers={},queue=job,checks={},checked=set(),attempted=set(),
                   errors=[],blocked=set(),ids=set(),quick=True,state='search',way=('',False,False))
        db=a.open_index()
        with patch.object(a,'pool') as pool:
            self.assertFalse(a.read_job(state,db,'','example.org'))
            pool.assert_not_called()
        self.assertEqual(state['way'],('next',True,False))
        self.assertEqual(list(a.search(db,'','example.org'))[0][9],'referencia')

    def test_express_launch_queries_both_indices_without_common_crawl(self):
        state=dict(batch=0,way=('',False,False),quick=True)
        with patch.object(a,'pool') as pool:
            a.launch(state,'','example.org','search')
            functions=[call.args[0] for call in pool.return_value.submit.call_args_list]
        self.assertEqual(functions.count(a.way_index_job),2)
        self.assertIn(a.reply_arq,functions)
        self.assertNotIn(a.common_job,functions)

    def test_unreadable_cdx_does_not_mark_coverage_complete(self):
        from queue import Queue
        q=Queue()
        with patch.object(a,'bounded',return_value=None):
            self.assertIn('incompleta',a.way_index_job('example.org',0,('',False,False),q))
        self.assertTrue(q.empty())

    def test_gallery_indexes_photo_captions_and_next_pages(self):
        html = b'<title>Excursion a Lisboa</title><img data-defer-src="/fotos/torre.jpg" alt="Mirador"><a href="?page=2" rel="next">Next</a>'
        with patch.object(a,'bounded',return_value=html):
            rows, pages = a.from_gallery('https://example.org/galeria/',STAMP)
        self.assertEqual(rows[0][2],ORIG)
        self.assertEqual(rows[0][5:7],('Mirador','Excursion a Lisboa'))
        self.assertEqual(pages,['https://example.org/galeria/?page=2'])

    def test_app_selects_new_mode_without_disturbing_others(self):
        app=AppTest.from_file(os.path.join(os.path.dirname(__file__),'app.py')).run()
        self.assertFalse(app.exception)
        app.radio[0].set_value('7.0 · Experimental').run()
        self.assertFalse(app.exception)
        self.assertIn('Flickr en archivos',app.radio[1].options)
        app.radio[1].set_value('Archivo rápido').run()
        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value,'Archivo rápido')
        app.text_input[0].set_value('Lisboa')
        def run_fast(snapshot,q,scope,mode):
            snapshot.update(errors=[],state='done')
        with patch.object(a,'launch',side_effect=run_fast):
            next(x for x in app.button if x.label == 'Buscar en archivos').click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any('0 copias' in x.value for x in app.markdown))
        app.radio[0].set_value('8.0 · Foto a vídeo').run()
        self.assertFalse(app.exception)


if __name__ == '__main__':
    unittest.main()
