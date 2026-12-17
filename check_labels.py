"""Render 34 test labels using Chromium and check paper geometry in the PDFs."""
import os
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread
from contextlib import closing
from playwright.sync_api import sync_playwright
import fitz
import server
from inventory import connect, change

with TemporaryDirectory() as tmp, server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http, sync_playwright() as pw:
    server.DB = tmp+'/labels.sqlite'
    with closing(connect(server.DB)) as db:
        for i in range(34):
            change(db,'add',dict(name='Żółty <script>alert(1)</script>',material='PLA',grams=100,
                                 color='#fff333',price=60,tare=0))
    Thread(target=http.serve_forever,daemon=True).start()
    binary = os.getenv('SPOOL_BROWSER',which('chromium'))
    browser = pw.chromium.launch(executable_path=None if binary=='bundled' else binary)
    p = browser.new_page()
    p.goto(f'http://127.0.0.1:{http.server_port}')
    p.click('#labels summary')
    p.get_by_text('Etykiety dla wyników: 34').wait_for()
    p.fill('#search','SP-1')
    assert p.locator('#items article').count()==1
    p.fill('#search','')
    for paper, pages, width, height in [('a4',2,210,297),('roll',34,50,25)]:
        p.select_option('#paper',paper)
        with p.expect_download() as artifact:
            p.click('#downloadLabels')
        html=artifact.value.path().read_text(encoding='utf-8')
        assert '<script>' not in html
        export=browser.new_page()
        export.set_content(html)
        blob=export.pdf(prefer_css_page_size=True,print_background=True)
        with fitz.open(stream=blob,filetype='pdf') as doc:
            assert len(doc)==pages,(paper,len(doc))
            for page in doc:
                assert abs(page.rect.width*25.4/72-width)<0.6
                assert abs(page.rect.height*25.4/72-height)<0.6
            assert sum(page.get_text().count('SP-') for page in doc)==34
            print(paper,len(doc),doc[0].rect)
        export.close()
    browser.close()
    http.shutdown()
