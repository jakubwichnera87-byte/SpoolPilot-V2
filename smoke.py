import os
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread
from playwright.sync_api import sync_playwright
import server
from test_slices import project

with TemporaryDirectory() as tmp, server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http, sync_playwright() as pw:
    server.DB = tmp+'/test.sqlite'
    Thread(target=http.serve_forever,daemon=True).start()
    binary = os.getenv('SPOOL_BROWSER', which('chromium'))
    browser = pw.chromium.launch(executable_path=None if binary == 'bundled' else binary)
    p = browser.new_page(viewport=dict(width=375,height=812))
    p.set_default_timeout(10000)
    errors = []
    p.on('pageerror', lambda e: errors.append(str(e)))
    server.monitor.update({"print":{"gcode_state":"RUNNING","mc_percent":46,
                           "bed_temper":62,"ams":{"tray_now":"254"}}})
    p.goto(f'http://127.0.0.1:{http.server_port}')
    p.get_by_text('Aktywny podajnik · EXT').wait_for()
    p.get_by_text('Stół 62 °C').wait_for()
    assert p.locator('#live progress').get_attribute('value')=='46'
    server.monitor.connection('offline')
    p.reload()
    p.get_by_text('Brak połączenia',exact=False).wait_for()
    assert not p.locator('#readings').inner_text()
    server.monitor.connection('disabled')
    p.reload()
    p.click('#slice summary')
    model = project({'Metadata/plate_1.gcode':'; filament used [g] = 900',
                     'Metadata/plate_2.gcode':'; filament used [g] = 125, 6.5'})
    p.set_input_files('#model',dict(name='test.3mf',mimeType='application/octet-stream',buffer=model))
    p.select_option('#plates select','2')
    p.get_by_text('Użyj T1 · 6.5 g').click()
    assert p.input_value('#need')=='6.5'
    p.get_by_text('Użyj T0 · 125 g').click()
    assert p.input_value('#need')=='125'
    p.click('#slice > summary')
    p.click('#add')
    p.fill('dialog [name=name]','PLA biały')
    p.select_option('dialog [name=slot]','A1')
    p.fill('dialog [name=diameter]','1.75')
    p.fill('dialog [name=density]','1.24')
    p.fill('#gross','792')
    p.fill('dialog [name=tare]','184')
    assert p.input_value('dialog [name=grams]')=='608'
    p.click('form .accent')
    p.get_by_text('Liczba kopii przy tej rezerwie: 4').wait_for()
    p.click('#labels summary')
    image = p.locator('#sample svg').screenshot()
    p.set_input_files('#labelPhoto',dict(name='qr.png',mimeType='image/png',buffer=image))
    p.get_by_text('Odczytano SP-1').wait_for()
    assert p.input_value('#search')=='SP-1'
    p.fill('#search','')
    for paper in ('a4','roll'):
        p.select_option('#paper',paper)
        with p.expect_download() as label_file:
            p.click('#downloadLabels')
        html = label_file.value.path().read_text(encoding="utf-8")
        assert 'SP-1' in html and '<svg' in html and 'spoolpilot://' not in html
        assert ('size:50mm 25mm' if paper=='roll' else 'size:A4') in html
    p.click('#labels summary')
    p.get_by_label('Do serii · SP-1').check()
    p.select_option('#unit','m')
    p.fill('#need','10')
    p.fill('#count','19')
    p.get_by_text('Brakuje materiału na 1 szt.').wait_for()
    p.get_by_text('SP-1 · PLA biały · 18 szt. · 540 g · pozostanie 68 g').wait_for()
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.select_option('#unit','g')
    p.fill('#need','125')
    p.click('#unpick')
    p.get_by_text('Rozlicz wydruk').click()
    p.fill('dialog [name=title]','Model')
    p.click('form .accent')
    p.get_by_text('483 g',exact=True).wait_for()
    p.reload()
    p.get_by_text('483 g',exact=True).wait_for()
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.click('#log')
    p.get_by_text('Model', exact=True).wait_for()
    with p.expect_download() as download:
        p.click('#csv')
    assert '10,00' in download.value.path().read_text(encoding='utf-8-sig')
    p.click('#stock')
    p.click('#add')
    p.fill('dialog [name=name]','Czarny')
    p.fill('dialog [name=grams]','608')
    p.click('form .accent')
    p.locator('article').filter(has_text='Czarny').get_by_text('Rozlicz wydruk').click()
    p.fill('dialog [name=title]','Dwie szpule')
    p.fill('dialog [name=grams]','30')
    p.click('#extras summary')
    p.fill('#amounts input','15')
    p.click('form .accent')
    p.get_by_text('578 g',exact=True).wait_for()
    p.locator('article').filter(has_text='Czarny').get_by_text('Edytuj').click()
    p.fill('#gross','570')
    p.click('form .accent')
    p.get_by_text('570 g',exact=True).wait_for()
    p.click('#log')
    p.locator('article').filter(has_text='Dwie szpule').get_by_text('Skoryguj zużycie').click()
    p.fill('#amounts [data-id="2"]','32')
    p.fill('#amounts [data-id="1"]','12')
    p.click('form .accent')
    p.get_by_text('44 g',exact=False).wait_for()
    p.reload()
    p.get_by_text('570 g',exact=True).wait_for()
    p.get_by_text('471 g',exact=True).wait_for()
    p.click('#log')
    p.locator('article').filter(has_text='Dwie szpule').get_by_text('Opis wydruku').click()
    p.fill('dialog [name=printer]','P1S')
    p.fill('dialog [name=note]','Uchwyt na ścianę')
    p.check('dialog [name=favorite]')
    p.click('form .accent')
    p.get_by_text('Uchwyt na ścianę',exact=True).wait_for()
    p.check('#star')
    p.fill('#query','ŚCIANĘ')
    p.select_option('#machine','P1S')
    assert p.locator('#jobs article').count()==1
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    with p.expect_download() as download:
        p.click('#csv')
    rows=download.value.path().read_text(encoding='utf-8-sig').splitlines()
    assert len(rows)==2 and 'Dwie szpule' in rows[1] and 'Model' not in rows[1] and 'Uchwyt na ścianę' in rows[1]
    p.click('#clear')
    assert p.locator('#jobs article').count()==2
    p.click('#stock')
    card=p.locator('#items article').filter(has_text='Czarny')
    card.locator('summary').click()
    card.locator('[name=quantity]').fill('3')
    card.get_by_text('Dodaj do zakupów').click()
    p.get_by_text('Zakupy (1) · Aktywne suszenie (0)').wait_for()
    p.click('#workSummary')
    p.click('#orders summary')
    p.fill('#orders [name=quantity]','2')
    p.click('#orders details button')
    p.get_by_text('Szpula · do odbioru 1 szt.').wait_for()
    assert p.locator('#items article').count()==4
    first=p.locator('#items article').first
    first.locator('summary').click()
    first.locator('[name=minutes]').fill('60')
    first.locator('[name=temperature]').fill('42')
    first.get_by_text('Uruchom minutnik').click()
    p.get_by_text('Zakupy (1) · Aktywne suszenie (1)').wait_for()
    p.reload()
    p.click('#workSummary')
    p.locator('#sessions').get_by_text('Zakończ',exact=True).click()
    p.locator('#sessions').get_by_text('Zakończono',exact=False).wait_for()
    p.click('#recovery summary')
    with p.expect_download() as download:
        p.click('#backup')
    backup = dict(name='private.json',mimeType='application/json',buffer=download.value.path().read_bytes())
    p.set_input_files('#backupFile',backup)
    p.get_by_text('Dostępny tylko podgląd.',exact=False).wait_for()
    assert p.locator('#restoreBackup').is_hidden()
    server.DB = tmp+'/fresh.sqlite'
    p.reload()
    p.click('#recovery summary')
    p.set_input_files('#backupFile',backup)
    p.get_by_text('Możesz odtworzyć tę kopię.',exact=False).wait_for()
    p.once('dialog',lambda dialog:dialog.accept())
    with p.expect_navigation():
        p.click('#restoreBackup')
    p.get_by_text('Zakupy (1) · Aktywne suszenie (0)').wait_for()
    assert p.locator('#items article').count()==4
    p.click('#log')
    p.get_by_text('Dwie szpule',exact=True).wait_for()
    assert not errors, errors
    browser.close()
    http.shutdown()
