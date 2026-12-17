from tempfile import TemporaryDirectory
from threading import Thread
from playwright.sync_api import sync_playwright
import server

with TemporaryDirectory() as tmp, server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http, sync_playwright() as pw:
    server.DB = tmp+'/test.sqlite'
    Thread(target=http.serve_forever,daemon=True).start()
    browser = pw.chromium.launch(executable_path='/usr/bin/chromium')
    p = browser.new_page(viewport=dict(width=375,height=812))
    p.set_default_timeout(3000)
    p.on('pageerror',lambda e: print(e))
    p.goto(f'http://127.0.0.1:{http.server_port}')
    p.click('#add')
    p.fill('[name=name]','PLA biały')
    p.select_option('select','A1')
    p.fill('#gross','792')
    p.fill('[name=tare]','184')
    assert p.input_value('[name=grams]')=='608'
    p.click('form .accent')
    p.get_by_text('Liczba kopii przy tej rezerwie: 4').wait_for()
    p.get_by_text('Rozlicz wydruk').click()
    p.fill('[name=title]','Model')
    p.click('form .accent')
    p.get_by_text('483 g',exact=True).wait_for()
    p.reload()
    p.get_by_text('483 g',exact=True).wait_for()
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.click('#log')
    p.get_by_text('Model', exact=True).wait_for()
    with p.expect_download() as download:
        p.click('#csv')
    assert '10,00' in download.value.path().read_text()
    browser.close()
    http.shutdown()
