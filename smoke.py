import re
import os
import json
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread
from contextlib import closing, ExitStack
from playwright.sync_api import sync_playwright
import server
from test_slices import project

class StartupHandler(server.Handler):
    def do_GET(self):
        if self.path=="/telemetry" and not self.server.first_poll:
            self.server.first_poll=True
            return self.reply({"error":"monitor starting"},status=503)
        super().do_GET()


with TemporaryDirectory() as tmp, server.ThreadingHTTPServer(('127.0.0.1',0),StartupHandler) as http, ExitStack() as cleanup, sync_playwright() as pw:
    http.first_poll=False
    server.DB = tmp+'/test.sqlite'
    with closing(server.connect(server.DB)):
        pass
    http.daemon_threads=False
    Thread(target=http.serve_forever,daemon=True).start()
    cleanup.callback(http.shutdown)
    binary = os.getenv('SPOOL_BROWSER', which('chromium'))
    browser = pw.chromium.launch(executable_path=None if binary == 'bundled' else binary)
    p = browser.new_page(viewport=dict(width=375,height=812))
    p.set_default_timeout(10000)
    errors = []
    p.on('pageerror', lambda e: errors.append(str(e)))
    # Exercise the actual HTTP poller. Inject one transient status without
    # intercepting the browser's network stack or delaying unrelated requests.
    def telemetry(status):
        return lambda response: response.url.endswith("/telemetry") and response.status==status
    p.on("requestfailed",lambda req: print("Failed request",req.url,req.failure,flush=True))
    server.monitor.update({"print":{"gcode_state":"RUNNING","mc_percent":46,"mc_remaining_time":1500,
                           "bed_temper":62,"ams":{"tray_now":"254"}}})
    with p.expect_response(telemetry(200),timeout=25000) as retried:
        with p.expect_response(telemetry(503),timeout=15000):
            p.goto(f'http://127.0.0.1:{http.server_port}')
    assert retried.value.json()["values"]["active"]=="EXT"
    p.get_by_text('Aktywny podajnik · EXT').wait_for()
    p.get_by_text('Stół 62 °C').wait_for()
    p.get_by_text(re.compile(r'Pozostało 1500 min · Koniec ok\. \d{2}\.\d{2}.*\d{2}:\d{2}')).wait_for()
    assert p.locator('#live progress').get_attribute('value')=='46'
    server.monitor.update({"print":{"gcode_state":"RUNNING","subtask_id":"simulation","total_layer_num":37,"layer_num":2}})
    with server.monitor.lock:
        server.monitor.file_key=("simulation",(),37)
        server.monitor.file_info=dict(plate=3,grams=44.25,layers=37,curve=(0,148,620)+tuple(620+i*108 for i in range(1,35))+(4425,))
    p.get_by_text('Plan całej płyty nr 3 · 44,25 g · FTPS').wait_for()
    p.get_by_text('1,48 g na początku warstwy 2 · 6,20 g po tej warstwie',exact=False).wait_for()
    server.monitor.update({"print":dict(layer_num=37,mc_percent=95,mc_remaining_time=6,
                                        nozzle_temper=87,bed_temper=52,bed_target_temper=0,nozzle_target_temper=0)})
    p.locator("#readings h2").filter(has_text="Chłodzenie").wait_for()
    summary=p.locator("#readings").inner_text()
    assert "Drukarka podaje 95%" in summary and "87 °C" in summary and "Pozostało" not in summary
    server.monitor.update({"print":{"gcode_state":"PAUSE"}})
    p.reload()
    p.get_by_text('Pauza',exact=True).wait_for()
    assert 'Koniec ok.' not in p.locator('#readings').inner_text()
    server.monitor.connection('offline')
    p.reload()
    p.locator('#link').filter(has_text='Brak połączenia').wait_for()
    assert not p.locator('#readings').inner_text()
    p.locator('#printUnknown').wait_for()
    server.monitor.connection('disabled')
    p.reload()
    p.locator('#printUnknown').wait_for()
    server.monitor.connection('waiting')
    server.monitor.update({"print":{"gcode_state":"IDLE"}})
    p.reload()
    p.get_by_text('Gotowa',exact=True).wait_for()
    assert p.is_hidden('#printUnknown')
    server.monitor.connection('disabled')
    p.reload()
    p.click('#plan')
    p.click('#slice > summary')
    model = project({'Metadata/plate_1.gcode':'; filament used [g] = 900',
                     'Metadata/plate_2.gcode':'; filament used [g] = 125, 6.5'})
    from unittest.mock import patch
    from printer_files import PrinterFiles
    from io import BytesIO
    from slices import inspect_stream
    server.files_source=PrinterFiles('127.0.0.1','fixture',None)
    p.click('#printerFiles summary')
    def remote(folder,name=None):
        if not name:
            return dict(files=['test.3mf'])
        server.files_source.stream=BytesIO(model)
        server.files_source.token='demo'
        return dict(inspect_stream(server.files_source.stream),token='demo')
    with patch.object(server.files_source,'remote',side_effect=remote):
        p.click('#listFiles')
        p.click('#readFile')
        p.select_option('#plates select','2')
        p.get_by_text('Użyj T1 · 6.5 g').wait_for()
        p.click('#clearFile')
        p.locator('#clearFile').wait_for(state='hidden')
        p.locator('#listFiles:enabled').wait_for()
        assert server.files_source.stream is None
    server.files_source=None
    p.click('#printerFiles summary')
    p.set_input_files('#model',dict(name='test.3mf',mimeType='application/octet-stream',buffer=model))
    p.select_option('#plates select','2')
    p.get_by_text('Użyj T1 · 6.5 g').click()
    assert p.input_value('#need')=='6.5'
    p.get_by_text('Użyj T0 · 125 g').click()
    assert p.input_value('#need')=='125'
    p.click('#slice > summary')
    p.click('#stock')
    p.click('#add')
    p.click('#palette summary')
    p.fill('dialog [name=price]','61.25')
    p.fill('dialog [name=tare]','165')
    p.fill('dialog [name=grams]','500')
    assert p.evaluate("document.querySelector('dialog').scrollWidth <= document.querySelector('dialog').clientWidth")
    p.locator('#swatches button').filter(has_text='Lemon Yellow').click()
    for key,value in dict(name="Bambu Lab · Matte · Lemon Yellow",material="PLA",subtype="Matte",
                          color="#f7d959",tare="165",price="61.25",grams="500").items():
        assert p.input_value('dialog [name='+key+']')==value,key
    p.click('#cancel')
    p.click('#add')
    p.fill('dialog [name=name]','PLA biały')
    p.select_option('dialog [name=slot]','A1')
    p.fill('dialog [name=diameter]','1.75')
    p.fill('dialog [name=density]','1.24')
    p.fill('dialog [name=barcode]','0012345678905')
    p.fill('dialog [name=nominal]','750')
    p.fill('dialog [name=flow]','0.9832')
    p.fill('dialog [name=pa]','0')
    p.fill('dialog [name=memo]','Prywatna uwaga')
    p.fill('#gross','921.23')
    p.click('#calibration summary')
    assert p.is_disabled('#setTare')
    p.check('#isFull')
    p.click('#setTare')
    assert p.input_value('dialog [name=tare]')=='171.2'
    assert p.input_value('dialog [name=grams]')=='750.03'
    p.fill('dialog [name=tare]','201.75')
    p.fill('#gross','322.04')
    assert p.input_value('dialog [name=grams]')=='120.29'
    assert p.is_disabled('#setTare')
    p.fill('#gross','792')
    p.fill('dialog [name=tare]','184')
    assert p.input_value('dialog [name=grams]')=='608'
    p.click('#saveEntry')
    p.locator('#items article').wait_for()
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
    p.click('#plan')
    p.get_by_text('Liczba kopii przy tej rezerwie: 4').wait_for()
    p.get_by_label('Do serii · SP-1').check()
    p.fill('#need','605')
    p.locator('#allocation .stockWarning').filter(has_text='Ryzyko wyczerpania').wait_for()
    p.fill('#need','633')
    p.locator('#allocation .stockWarning').filter(has_text='Zabraknie 25 g').wait_for()
    p.select_option('#unit','m')
    p.fill('#need','10')
    p.fill('#count','19')
    p.get_by_text('Brakuje materiału na 1 szt.').wait_for()
    p.get_by_text('SP-1 · PLA biały · 18 szt. · 540 g · pozostanie 68 g').wait_for()
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.select_option('#unit','g')
    p.fill('#need','125')
    p.click('#stock')
    p.check('#archived')
    p.locator('.empty').wait_for()
    p.click('#plan')
    p.get_by_label('Do serii · SP-1').wait_for()
    assert p.get_by_label('Do serii · SP-1').is_checked()
    p.click('#unpick')
    p.click('#stock')
    p.uncheck('#archived')
    p.get_by_text('Rozlicz wydruk').click()
    p.fill('dialog [name=title]','Model')
    p.click('#saveEntry')
    p.locator('#items').get_by_text('483 g',exact=True).wait_for()
    p.reload()
    p.locator('#items').get_by_text('483 g',exact=True).wait_for()
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.click('#log')
    p.locator('#jobs').get_by_text('Model', exact=True).wait_for()
    with p.expect_download() as download:
        p.click('#csv')
    assert '10,00' in download.value.path().read_text(encoding='utf-8-sig')
    p.click('#stock')
    p.click('#add')
    p.fill('dialog [name=name]','Czarny')
    p.fill('dialog [name=grams]','608')
    p.click('#saveEntry')
    p.locator('article').filter(has_text='Czarny').get_by_text('Rozlicz wydruk').click()
    p.fill('dialog [name=title]','Dwie szpule')
    p.select_option('dialog [name=tariff]','G12')
    p.fill('dialog [name=minutes]','120')
    p.fill('dialog [name=reduced]','0.40')
    p.fill('dialog [name=nightStart]','00:00')
    p.fill('dialog [name=nightEnd]','00:00')
    p.check('dialog [name=estimatePower]')
    p.fill('dialog [name=watts]','100')
    p.check('#rememberRates')
    assert '200 Wh' in p.inner_text('#energyPreview')
    assert '0,20' in p.inner_text('#energyPreview')
    assert p.locator('dialog[open]').evaluate('el=>el.scrollWidth <= el.clientWidth')
    p.fill('dialog [name=grams]','30')
    p.click('#extras summary')
    p.fill('#amounts input','15')
    p.click('#saveEntry')
    p.get_by_text('578 g',exact=True).wait_for()
    p.locator('article').filter(has_text='Czarny').get_by_text('Edytuj').click()
    p.fill('#gross','570')
    p.click('#saveEntry')
    p.get_by_text('570 g',exact=True).wait_for()
    p.click('#log')
    p.locator('#jobs').get_by_text('200 Wh',exact=False).wait_for()
    p.locator('article').filter(has_text='Dwie szpule').get_by_text('Skoryguj zużycie').click()
    p.fill('#amounts [data-id="2"]','32')
    p.fill('#amounts [data-id="1"]','12')
    p.click('#saveEntry')
    p.get_by_text('44 g',exact=False).wait_for()
    p.reload()
    p.get_by_text('570 g',exact=True).wait_for()
    p.get_by_text('471 g',exact=True).wait_for()
    p.click('#log')
    p.locator('article').filter(has_text='Dwie szpule').get_by_text('Opis wydruku').click()
    p.fill('dialog [name=printer]','P1S')
    p.fill('dialog [name=note]','Uchwyt na ścianę')
    p.check('dialog [name=favorite]')
    p.click('#saveEntry')
    p.get_by_text('Uchwyt na ścianę',exact=True).wait_for()
    p.check('#star')
    p.fill('#query','ŚCIANĘ')
    p.select_option('#machine','P1S')
    assert p.locator('#jobs article').count()==1
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    with p.expect_download() as download:
        p.click('#csv')
    rows=download.value.path().read_text(encoding='utf-8-sig').splitlines()
    assert 'G12' in rows[1] and '0,20' in rows[1]
    assert len(rows)==2 and 'Dwie szpule' in rows[1] and 'Model' not in rows[1] and 'Uchwyt na ścianę' in rows[1]
    p.click('#clear')
    assert p.locator('#jobs article').count()==2
    p.click('#stock')
    card=p.locator('#items article').filter(has_text='Czarny')
    card.get_by_text('Zakupy i suszenie',exact=True).click()
    card.locator('[name=quantity]').fill('3')
    card.get_by_text('Dodaj do zakupów').click()
    p.click('#workTab')
    p.get_by_text('Zakupy (1) · Aktywne suszenie (0)').wait_for()
    p.click('#orders summary')
    p.fill('#orders [name=quantity]','2')
    p.click('#orders details button')
    p.get_by_text('Szpula · do odbioru 1 szt.').wait_for()
    assert p.locator('#items article').count()==4
    p.click('#stock')
    first=p.locator('#items article').first
    first.get_by_text('Zakupy i suszenie',exact=True).click()
    first.locator('[name=minutes]').fill('60')
    first.locator('[name=temperature]').fill('42')
    first.get_by_text('Uruchom minutnik').click()
    p.click('#workTab')
    p.get_by_text('Zakupy (1) · Aktywne suszenie (1)').wait_for()
    p.reload()
    p.click('#workTab')
    p.locator('#sessions').get_by_text('Zakończ',exact=True).click()
    p.locator('#sessions').get_by_text('Zakończono',exact=False).wait_for()
    p.locator('#sessions').filter(has_text='Zapisano 0 min · Do uzupełnienia 60 min').wait_for()
    p.click('#drySettings summary')
    p.fill('[data-category=pla] input','17')
    with p.expect_response('**/dry_interval') as saved:
        p.locator('#intervals form').filter(has=p.locator('[data-category=pla]')).locator('button').click()
    assert saved.value.ok
    p.reload()
    p.click('#workTab')
    p.click('#drySettings summary')
    p.wait_for_function("document.querySelector('[data-category=pla] input')?.value==='17'")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.click('#serviceSummary')
    p.click('#newEquipment summary')
    p.fill('#newEquipment [name=name]','Warsztat A')
    p.fill('#newEquipment [name=meter]','62.5')
    p.click('#newEquipment button')
    p.get_by_text('Nowe zadanie serwisowe').click()
    p.fill('#service [name=title]','Kontrola prowadnic')
    p.fill('[data-action=schedule] [name=period]','50')
    p.fill('#service [name=baseline]','20')
    p.click('[data-action=schedule] button')
    p.get_by_text('Pozostało 7,5 h').wait_for()
    p.fill('[data-action=meter] input','71.5')
    p.click('[data-action=meter] button')
    p.get_by_text('Po terminie o 1,5 h').wait_for()
    p.get_by_text('Zarejestruj wykonanie').click()
    p.fill('[data-action=service_done] input','Przegląd zakończony')
    p.once('dialog',lambda dialog:dialog.accept())
    p.click('[data-action=service_done] button')
    p.get_by_text('Pozostało 50 h').wait_for()
    p.locator('.serviceEntry').filter(has_text='Przegląd zakończony').wait_for()
    assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.click('#settings')
    p.select_option('#theme','dark')
    p.click('#recovery summary')
    with p.expect_download() as download:
        p.click('#backup')
    backup = dict(name='private.json',mimeType='application/json',buffer=download.value.path().read_bytes())
    p.set_input_files('#backupFile',backup)
    p.get_by_text('Dostępny tylko podgląd.',exact=False).wait_for()
    assert p.locator('#restoreBackup').is_hidden()
    server.DB = tmp+'/fresh.sqlite'
    with p.expect_response(lambda r:r.url.endswith('/state') and r.status==200,timeout=25000):
        p.reload()
    p.click('#settings')
    assert p.input_value('#theme')=='dark'
    p.click('#recovery summary')
    p.set_input_files('#backupFile',backup)
    p.get_by_text('Możesz odtworzyć tę kopię.',exact=False).wait_for()
    p.locator('#backupStatus').filter(has_text='Masa aktywnych szpul').wait_for()
    server.monitor.update(dict(print=dict(gcode_state="RUNNING",subtask_id=0)))
    server.monitor.connection("offline")
    p.once('dialog',lambda dialog:dialog.accept())
    p.click('#restoreBackup')
    p.locator('#backupStatus').filter(has_text='Druk w toku').wait_for()
    assert p.locator('#restoreBackup').is_hidden()
    server.monitor.connection("waiting")
    server.monitor.update(dict(print=dict(gcode_state="FINISH")))
    p.set_input_files('#backupFile',backup)
    p.get_by_text('Możesz odtworzyć tę kopię.',exact=False).wait_for()
    p.once('dialog',lambda dialog:dialog.accept())
    with p.expect_navigation():
        p.click('#restoreBackup')
    server.monitor.connection('disabled')
    p.click('#workTab')
    p.click('#serviceSummary')
    p.locator('.serviceEntry').filter(has_text='Przegląd zakończony').wait_for()
    p.get_by_text('Zakupy (1) · Aktywne suszenie (0)').wait_for()
    assert p.locator('#items article').count()==4
    p.click('#log')
    p.get_by_text('Dwie szpule',exact=True).wait_for()
    for width in (375,1280):
        p.set_viewport_size(dict(width=width,height=812))
        for tab in ('stock','plan','workTab','log','settings'):
            p.click('#'+tab)
            assert p.locator('nav [aria-current]').get_attribute('id')==tab
            assert p.evaluate('document.documentElement.scrollWidth <= innerWidth'),(width,tab)
    p.emulate_media(color_scheme='light')
    assert p.locator('html').get_attribute('data-theme')=='dark'
    p.select_option('#theme','auto')
    p.wait_for_selector('html[data-theme=light]')
    p.emulate_media(color_scheme='dark')
    p.wait_for_selector('html[data-theme=dark]')
    p.click("#stock")
    p.click("#batch")
    p.click("#skipScale")
    assert "2 z 4" in p.inner_text("#position")
    p.fill("#reading","512.25")
    p.click("#confirmScale")
    p.locator("#position").filter(has_text="3 z 4").wait_for()
    p.click("#stopScale")
    p.locator("#batchStatus").filter(has_text="Zapisano 1 z 4").wait_for()
    p.fill("#search","SP-1")
    p.click("#batch")
    p.fill("#reading","183")
    assert not p.locator("#reading").evaluate("el=>el.validity.valid")
    p.fill("#reading","650.25")
    assert "466.25 g" in p.inner_text("#difference")
    p.click("#confirmScale")
    p.locator("#items").get_by_text("466.25 g",exact=True).wait_for()
    p.reload()
    p.locator("#items").get_by_text("466.25 g",exact=True).wait_for()
    p.fill("#search","SP-1")
    p.click("#batch")
    assert "466.25 g" in p.inner_text("#reference")
    p.fill("#reading","651.25")
    assert "odchylenie od prognozy +1 g" in p.inner_text("#difference")
    p.click("#stopScale")
    p.fill('#search','0012345678905')
    assert p.locator('#items article').count()==1
    p.click('#add')
    p.click('#catalogue summary')
    p.fill('#findProfile','0012345678905')
    assert p.locator('#templateReel option').count()==1
    p.click('#copyCore')
    assert p.input_value('dialog [name=tare]')=='184'
    assert not p.input_value('dialog [name=name]')
    p.click('#copyProfile')
    for key,value in dict(name="PLA biały",grams="750",slot="",memo="",flow="0.9832",pa="0",
                          barcode="0012345678905",diameter="1.75").items():
        assert p.input_value('dialog [name='+key+']')==value,key
    p.click('#cancel')
    legacy=dict(name='export.json',mimeType='application/json',buffer=json.dumps(dict(
        settings=dict(default_cost_per_kg=60,energy_cost_per_kwh=1.2,printer_avg_watts=100),
        spools=[dict(id=34,brand="Test importu",material="PLA",label_weight=750,weight_used=20,
                     cost_per_kg=80,last_weighed_at="2025-03-30 11:10:00")],
        prints=[dict(id=2,title="Wspornik",cloud_task_id="802",status="completed",completed_at="2025-03-29T23:15:00Z",
                     filament_grams=20,planned_grams=21.24,has_3mf=True,duration_seconds=5400,cost_pln=1.6,energy_cost_pln=0,
                     slot_breakdown=[dict(spool_id=34,grams=20)]),
                dict(id=3,title="Adapter",status="success",completed_at="2025-04-04T10:00:00Z",
                     filament_grams=12.5)])).encode())
    p.click("#settings")
    p.click("#legacy summary")
    p.set_input_files("#legacyFile",legacy)
    p.locator("#legacyStatus").filter(has_text="tylko podgląd").wait_for()
    assert p.locator("#applyLegacy").is_hidden()
    server.DB = tmp+'/migration.sqlite'
    with p.expect_response(lambda r:r.url.endswith('/state') and r.status==200,timeout=25000):
        p.reload()
    p.click("#settings")
    p.click("#legacy summary")
    p.set_input_files("#legacyFile",legacy)
    p.locator("#applyLegacy").wait_for()
    p.locator("#legacyReport").filter(has_text="1.2 zł/kWh").wait_for()
    p.locator("#verifiedImport").filter(has_text="Wydruki 32,5 g").wait_for()
    assert "1,60 zł (brak danych dla 1 wydr.)" in p.inner_text("#verifiedImport")
    for old, expected in [("34","SP-1"), ("constructor","Brak numeru"), ("35","Brak numeru")]:
        p.fill("#legacyLookup input",old)
        assert expected in p.inner_text("#legacyLookup output")
    for label in ("Daty ważeń","Rozpoznane zadania Cloud"):
        assert p.locator("#legacyReport div").filter(has_text=re.compile("^"+label)).locator("b").inner_text()=="1"
    assert p.locator("#legacyReport div").filter(has_text="Wydruki z korektą").locator("b").inner_text()=="1"
    p.once("dialog",lambda d:d.accept())
    with p.expect_navigation():
        p.click("#applyLegacy")
    p.locator("#items").get_by_text("730 g",exact=True).wait_for()
    p.click("#add")
    assert p.input_value("dialog [name=price]")=="60"
    p.click("#cancel")
    p.evaluate("localStorage.removeItem('electricity')")
    p.get_by_text("Rozlicz wydruk").click()
    assert p.input_value("dialog [name=rate]")=="1.2"
    assert p.input_value("dialog [name=watts]")=="100"
    p.click("#cancel")
    p.click("#settings")
    p.click("#costSettings summary")
    p.fill("#costForm [name=rate]","0.8675")
    p.click("#costForm button")
    p.locator("#costStatus").filter(has_text="Zapisano").wait_for()
    p.reload()
    p.get_by_text("Rozlicz wydruk").click()
    assert p.input_value("dialog [name=rate]")=="0.8675"
    p.click("#cancel")
    p.click("#log")
    imported=p.locator("#jobs article").filter(has_text="Wspornik")
    p.select_option("#planFilter","below")
    assert p.locator("#jobs article").count()==1
    imported.get_by_text("Zużycie niższe od planu o 1,24 g",exact=False).wait_for()
    p.select_option("#planFilter","")
    imported.get_by_text("Zaplanuj powtórkę").click()
    imported.get_by_label("Liczba kopii").fill("3")
    imported.get_by_text("Szacunek 450 Wh",exact=False).wait_for()
    p.get_by_text("Skoryguj zużycie").click()
    p.locator("#amounts input").fill("24")
    p.click("#saveEntry")
    p.locator("#jobs").get_by_text("24 g",exact=False).first.wait_for()
    p.click("#stock")
    p.locator("#items").get_by_text("730 g",exact=True).wait_for()
    server.monitor.connection("waiting")
    tray=dict(id=1,tray_type="PETG",tray_info_idx="GFG02",tray_color="AABBCCFF",remain=60,tray_weight=750,tag_uid="CAFE9933")
    server.monitor.update(dict(print=dict(ams=dict(ams=[dict(id=0,tray=[tray])],tray_now=1))))
    p.set_viewport_size(dict(width=375,height=812))
    p.reload()
    p.locator('#readings').filter(has_text='PETG HF · ≈ Light Blue · #AABBCC').wait_for()
    p.click("#rfid summary")
    p.click("#previewTags")
    assert p.input_value("#tagOptions [name=grams]")=="450"
    p.fill("#tagOptions [name=tare]","175")
    p.fill("#tagOptions [name=price]","65")
    p.once("dialog",lambda d:d.accept())
    p.click("#tagOptions button")
    p.get_by_text("Zapisano A2 · SP-2").wait_for()
    p.locator("#items").get_by_text("SP-2 · A2 · RFID").wait_for()
    p.locator("#items article").filter(has_text="SP-2").get_by_text("Edytuj").click()
    p.check("dialog [name=locked]")
    p.click("#saveEntry")
    p.locator("#items").get_by_text("SP-2 · A2 · Blokada · RFID").wait_for()
    p.click("#previewTags")
    p.get_by_text("Przypisanie zablokowane").wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.click("#add")
    p.fill("dialog [name=name]","Druga")
    p.fill("dialog [name=material]","PETG")
    p.fill("dialog [name=subtype]","HF")
    p.select_option("dialog [name=slot]","A3")
    p.locator("dialog [name=color]").evaluate("el=>el.value='#aabbcc'")
    p.click("#saveEntry")
    p.locator("#items").get_by_text("SP-3 · A3",exact=True).wait_for()
    p.click("#plan")
    p.fill("#need","500")
    p.get_by_label("Do serii · SP-2").check()
    p.locator(".refill").filter(has_text="pozostanie 950 g").wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.click("#slice > summary")
    from test_slices import MaterialRegions
    p.set_input_files("#model",dict(name="Start.gcode",mimeType="application/octet-stream",buffer=MaterialRegions.payload))
    p.get_by_text("Rozlicz warstwy i zmiany szpul").click()
    p.select_option("#segments select","2")
    p.locator("#auxInfo").filter(has_text="płukanie · 20 mm ≈ 2 g").wait_for()
    p.locator("#estimateResult").filter(has_text="2/2 · 40 g").wait_for()
    p.check("#startFromFile")
    assert p.is_disabled("#startup")
    p.locator("#estimateResult").filter(has_text="2/2 · 40,").wait_for()
    p.fill("#segments .changes","1")
    p.fill("#purge","0.1")
    assert p.is_disabled("#reviewUsage")
    p.check("#extraFromSwap")
    assert p.is_enabled("#reviewUsage")
    p.fill("#stopAt","1")
    assert not p.is_checked("#extraFromSwap")
    assert p.is_disabled("#reviewUsage")
    gcode=b"""; filament used [g] = 100
; layer_count = 4
M83
;LAYER:0
G0 X0 Y0
G1 X20 Y10 E100
;LAYER:1
; start printing object, unique label id: 8
G1 X10 Y10 E200
; stop printing object, unique label id: 8
;LAYER:2
; printing object Lid
G3 X10 Y20 I0 J5 E300
; stop printing object Lid
;LAYER:3
G1 E400"""
    p.set_input_files("#model",dict(name="Przerwa.gcode",mimeType="application/octet-stream",buffer=gcode))
    p.get_by_text("Rozlicz warstwy i zmiany szpul").click()
    p.select_option("#segments select","2")
    p.click("#newSegment button")
    p.locator("#segments select").nth(1).select_option("3")
    p.click("#excludedObjects summary")
    p.fill("#skipLayers label:first-child input","2")
    p.locator("#estimateResult").filter(has_text="Zmiana po pominięciach: -20 g").wait_for()
    p.click(".toolpath summary")
    p.get_by_text("Zakres XY · 20 × 10 mm",exact=False).wait_for()
    p.get_by_label("Warstwa do wyświetlenia").fill("3")
    p.get_by_text("Pokaż warstwę",exact=True).click()
    p.get_by_text("Zakres XY · 5 × 10 mm",exact=False).wait_for()
    p.get_by_text("Przyjmij zatrzymanie na warstwie 3").click()
    assert p.input_value("#stopAt")=="3"
    assert p.input_value("#skipLayers label:first-child input")=="2"
    p.locator("#estimateResult").filter(has_text="10–40 g").wait_for()
    p.click("#reviewUsage")
    assert p.input_value("dialog [name=grams]")=="10"
    assert p.input_value("#amounts input[data-id='3']")=="30"
    assert "unique label id: 8 od warstwy 2" in p.input_value("dialog [name=note]")
    p.click("#cancel")
    p.fill("#skipLayers label:first-child input","")
    assert p.locator("#segments select").nth(1).input_value()=="3"
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.fill("#allowance","2")
    p.fill("#startup","1.5")
    p.locator("#estimateResult").filter(has_text="32,1–62,7 g").wait_for()
    p.uncheck("#includeStop")
    p.check("#includeStop")
    p.fill("#skipLayers label:last-child input","3")
    p.click("#reviewUsage")
    assert p.input_value("dialog [name=grams]")=="11.7"
    assert p.input_value("#amounts input[data-id='3']")=="20.4"
    assert p.is_checked("dialog [name=failed]")
    p.select_option("dialog [name=tariff]","flat")
    p.click("#saveEntry")
    p.locator("dialog[open]").wait_for(state="hidden")
    p.reload()
    p.locator("#items").get_by_text("438.3 g",exact=True).wait_for()
    p.locator("#items").get_by_text("979.6 g",exact=True).wait_for()
    p.click("#log")
    p.get_by_text("Przerwa.gcode",exact=True).wait_for()
    p.locator("#jobs .note").filter(has_text="Lid od warstwy 3").wait_for()
    from capture import Recorder
    record=Recorder(server.DB, "sim-1")
    record(dict(state="RUNNING", task="802",name="Wspornik",layer_num=1,total_layer_num=4,active="A2"))
    record(dict(state="FINISH",task="802",layer_num=4,total_layer_num=4,active="A2"))
    p.reload()
    p.click("#log")
    p.get_by_text("Wspornik",exact=True).wait_for()
    assert p.locator("#reviewRuns").is_hidden()
    record(dict(state="RUNNING", task="job-1",name="Druk LAN",layer_num=1,total_layer_num=4,active="A2",
                platePlan=dict(plate=1,layers=4,grams=50,single=True)))
    record(dict(state="RUNNING", task="job-1",layer_num=3,active="A3"))
    p.reload()
    p.click("#log")
    p.click("#reviewRuns")
    p.select_option("#runChoice","1")
    assert p.locator("#segments select").evaluate_all("els=>els.map(e=>e.value)")==["2","3"]
    p.locator("#runLog").get_by_text("Plan FTPS · płyta 1 · 50 g",exact=False).wait_for()
    assert p.input_value("#fullMass")==""
    p.fill("#fullMass","870")
    p.locator("#estimateResult .stockWarning").filter(has_text="SP-2 · Ryzyko wyczerpania").wait_for()
    p.fill("#fullMass","885")
    p.locator("#estimateResult .stockWarning").filter(has_text="SP-2 · Zabraknie 4,2 g").wait_for()
    p.fill("#fullMass","50")
    assert p.locator("#estimateResult .stockWarning").count()==0
    p.locator("#estimateResult").filter(has_text="967,1–979,6 g").wait_for()
    assert p.is_disabled("#reviewUsage")
    p.locator("#segments .changes").nth(1).fill("2")
    record(dict(state="RUNNING", task="job-1",layer_num=4,active="A3"))
    p.click("#updateRun")
    p.locator("#estimateResult").filter(has_text="Warstwa 4").wait_for()
    assert p.locator("#segments .changes").nth(1).input_value()=="2"
    p.locator("#segments .changes").nth(1).fill("0")
    record(dict(state="FINISH",task="job-1",layer_num=4,total_layer_num=4,mc_percent=100))
    p.click("#updateRun")
    p.click("#reviewUsage")
    assert p.input_value("dialog [name=grams]")=="25"
    p.click("#saveEntry")
    p.locator("#runPanel").wait_for(state="hidden")
    p.reload()
    for grams in ("413.3 g","954.6 g"):
        p.locator("#items").get_by_text(grams,exact=True).wait_for()
    p.click("#log")
    p.get_by_text("Druk LAN",exact=True).wait_for()
    assert p.locator("#reviewRuns").is_hidden()
    card=p.locator("#jobs article").filter(has_text="Druk LAN")
    card.get_by_text("Plan FTPS · płyta 1 · 50 g",exact=True).wait_for()
    card.get_by_text("Zaplanuj powtórkę").click()
    card.get_by_label("Liczba kopii").fill("3")
    card.get_by_text("150 g",exact=False).first.wait_for()
    card.get_by_text("pozostanie 338.3 g",exact=False).wait_for()
    card.get_by_label("Liczba kopii").fill("50")
    card.get_by_text("Brak dostępnej szpuli",exact=False).first.wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    from test_cloud import task
    report=task()
    report["amsDetailMapping"][0]["ams"]=1
    report["amsDetailMapping"][1]["ams"]=2
    data=dict(name="task.json",mimeType="application/json",buffer=json.dumps(report).encode())
    p.click("#cloudImport summary")
    from unittest.mock import patch
    server.monitor.connection("disabled")
    def simulate_broker(monitor,host,serial,password,tls,**kwargs):
        assert host=="us.mqtt.bambulab.com" and serial=="PRIVATE123" and password=="test-access"
        assert kwargs["username"]=="u_99" and tls.check_hostname
        monitor.source="cloud"
        monitor.connection("waiting",serial=serial)
        monitor.update({"print":{"gcode_state":"IDLE","nozzle_temper":71}})
        return lambda:monitor.connection("disabled")
    with patch("lan.start",side_effect=simulate_broker),patch("bambu.exchange",side_effect=[
          dict(loginType="verifyCode"),{},dict(accessToken="test-access"),
          dict(devices=[dict(dev_id="PRIVATE123",name="Testowa")]),
          dict(devices=[dict(dev_id="PRIVATE123")]),dict(uid=99),
          dict(hits=[dict(report,deviceId="OTHER")]*20),dict(hits=[
              dict(report,status=4,title="Aktywny",weight=62.5,amsDetailMapping=[dict(ams=0,weight=62.5)]),report])]):
        p.fill("#cloudUser","test@example.invalid")
        p.fill("#cloudPassword","dummy-pass")
        p.click("#cloudLogin")
        p.fill("#cloudCode","001234")
        assert p.input_value("#cloudPassword")==""
        p.click("#cloudVerify")
        p.select_option("#cloudDevice","PRIVATE123")
        assert p.input_value("#cloudCode")==""
        p.click("#cloudLive")
        p.click("#stock")
        p.locator("#liveSource").filter(has_text="Bambu Cloud · MQTT").wait_for()
        p.locator("#readings").filter(has_text="71 °C").wait_for()
        p.click("#log")
        p.click("#cloudSync")
        p.click("#cloudNext")
        server.monitor.update({"print":dict(gcode_state="RUNNING",subtask_id="801",mc_percent=23)})
        p.locator("#cloudTasks button").filter(has_text="Aktywny").click()
        p.locator("#cloudPreview").filter(has_text="Postęp z MQTT").wait_for()
        assert p.get_by_label("Aktualny postęp wydruku").input_value()=="23"
        server.monitor.update({"print":dict(gcode_state="IDLE")})
        p.locator("#cloudPreview select").select_option("2")
        p.get_by_label("Aktualny postęp wydruku").fill("21")
        p.get_by_text("Oszacuj zapas",exact=True).click()
        p.locator("#cloudPreview").filter(has_text="zużyto około 13,1 g · potrzeba jeszcze 49,4 g").wait_for()
        assert p.locator("dialog[open]").count()==0
        p.locator("#cloudTasks button").filter(has_text="Test Cloud").click()
        p.locator("#cloudPreview select").first.wait_for()
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert "test-access" not in p.content()
        p.click("#cloudLogout")
        p.locator("#cloudLogin").wait_for()
        assert server.shutdown is None
        p.click("#stock")
        p.locator("#live").wait_for(state="hidden")
        p.click("#log")
        assert p.locator("#cloudPreview select").count()==0
    check=dict(report,amsDetailMapping=[dict(ams=0,weight=45,targetFilamentType="ABS-TEST")])
    p.set_input_files("#cloudFile",dict(data,buffer=json.dumps(check).encode()))
    p.locator("#cloudPreview").get_by_text("Brak pasującej szpuli w magazynie.").wait_for()
    assert p.locator("#cloudPreview option").count()==1
    p.set_input_files("#cloudFile",data)
    for i,rid in enumerate(["2","3"]):
        p.locator("#cloudPreview select").nth(i).select_option(rid)
    p.click("#cloudPreview button")
    assert p.input_value("dialog [name=minutes]")=="60"
    assert p.input_value("dialog [name=grams]")=="30"
    assert p.input_value("#amounts input[data-id='3']")=="15"
    p.click("#saveEntry")
    p.locator("#jobs").get_by_text("Test Cloud",exact=True).wait_for()
    p.set_input_files("#cloudFile",data)
    p.locator("#cloudStatus").filter(has_text="już w historii").wait_for()
    report["id"]=802
    p.set_input_files("#cloudFile",dict(data,buffer=json.dumps(report).encode()))
    p.locator("#cloudStatus").filter(has_text="historii z 20.0.3").wait_for()
    card=p.locator("#jobs article").filter(has_text="Adapter")
    card.get_by_text("Powiąż zużycie ze szpulą").click()
    card.locator("select").first.wait_for()
    card.get_by_role("combobox",name="Szpula",exact=True).select_option("1")
    card.get_by_role("combobox",name="Rozliczenie",exact=True).select_option("debit")
    card.get_by_label("Już odjęto (g)").fill("10")
    p.once("dialog",lambda d:d.accept())
    card.get_by_text("Zapisz powiązania").click()
    card.get_by_text("Zaplanuj powtórkę").wait_for()
    p.click("#stock")
    p.locator("#items").get_by_text("727.5 g",exact=True).wait_for()
    p.click("#settings")
    p.click("#repair summary")
    p.select_option("#repairRoll","2")
    p.select_option(".repairJob",label="#4 · Druk LAN · 25 g")
    p.fill("#repairRows .base","20")
    p.fill("#repairRows .waste","2")
    p.fill("#repairRows .extra","1.5")
    p.click("#repairCheck")
    p.locator("#repairResult").filter(has_text="25 → 21,9 g").wait_for()
    assert p.is_disabled("#repairApply")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.click("#recovery summary")
    with p.expect_download() as downloaded:
        p.click("#backup")
    p.set_input_files("#backupFile",dict(name="copy.json",mimeType="application/json",
                                        buffer=downloaded.value.path().read_bytes()))
    p.once("dialog",lambda d:d.accept())
    p.click("#repairApply")
    p.locator("#repairStatus").filter(has_text="Zapisano naprawę").wait_for()
    p.click("#log")
    p.locator("#jobs article").filter(has_text="Druk LAN").filter(has_text="46.9 g").wait_for()
    from types import SimpleNamespace
    from pairing import Access, prepare
    server.monitor=server.Monitor()
    server.DB=tmp+'/replace.sqlite'
    with closing(server.connect(server.DB)) as db:
        identity=prepare(db)
        server.change(db,'add',dict(name='Temporary',material='PLA',grams=100,price=60,
                                    color='#123456',tare=100,density=1.24,diameter=1.75))
    access=Access('127.0.0.1:8443','a'*64)
    old=access.exchange(access.invite().split('/')[-1])
    pending=access.invite().split('/')[-1]
    server.phone=SimpleNamespace(identity=identity,access=access)
    p.reload()
    p.locator('#items article').filter(has_text='Temporary').first.wait_for()
    p.click('#settings')
    p.click('#pairSummary')
    assert not p.is_checked('#shareNotes')
    p.check('#shareNotes')
    p.click('#invite')
    p.locator('#pairStatus').filter(has_text='odczyt i zmiana notatek').wait_for()
    assert not p.is_checked('#shareNotes')
    note_token=access.exchange(p.input_value('#ticket').split('/')[-1])
    assert access.can_edit(note_token,'memo') and not access.can_edit(note_token)
    assert not access.can_edit(old,'memo')
    p.click('#pairSummary')
    pending=access.invite().split('/')[-1]
    p.click('#recovery summary')
    p.set_input_files('#backupFile',backup)
    p.locator('#replacePanel').wait_for()
    p.set_input_files('#safetyFile',backup)
    p.locator('#safetyStatus').filter(has_text='nie odpowiada').wait_for()
    p.fill('#replaceConfirm','ZASTĄP')
    assert p.is_disabled('#replaceBackup')
    with p.expect_download() as downloaded:
        p.click('#backup')
    p.set_input_files('#safetyFile',dict(name="safe.json",mimeType="application/json",
                                        buffer=downloaded.value.path().read_bytes()))
    p.locator('#safetyStatus').filter(has_text='zgodna').wait_for()
    assert p.is_disabled('#replaceBackup')
    p.fill('#replaceConfirm','ZASTĄP')
    p.once('dialog',lambda dialog:dialog.accept())
    with p.expect_navigation():
        p.click('#replaceBackup')
    p.locator('#items article').first.wait_for()
    assert p.locator('#items article').count()==4
    assert not access.valid(old) and not access.exchange(pending)
    assert server.phone.identity!=identity
    stale=p.evaluate("""async()=>await (await fetch('/archive',{method:'POST',
        headers:{'Content-Type':'application/json'},body:'{"id":1,"version":1}'})).json()""")
    assert 'Odśwież' in stale['error']
    p.click('#settings')
    p.click('#recovery summary')
    with p.expect_download():
        p.click('#backup')
    server.phone=None
    server.DB=tmp+'/combine.sqlite'
    with closing(server.connect(server.DB)) as db:
        for name in ('Pierwsza','Druga'):
            server.change(db,'add',dict(name=name,material='PLA',grams=600,price=60,
                                        color='#123456',tare=100,density=1.24,diameter=1.75))
    p.reload()
    p.set_viewport_size(dict(width=375,height=812))
    p.click('#combine summary')
    p.select_option('#keepReel','1')
    p.select_option('#otherReel','2')
    p.fill('#combineGross','490.25')
    p.click('#combineForm button')
    p.locator('#combineReport').filter(has_text='390,25 g netto').wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.fill('#combineGross','491')
    assert p.is_hidden('#combineApply')
    p.click('#combineForm button')
    p.once('dialog',lambda dialog:dialog.accept())
    p.click('#combineApply')
    p.locator('#batchStatus').filter(has_text='Zachowano SP-1').wait_for()
    assert p.locator('#items article').count()==1
    assert p.inner_text('#weight')=='391 g'
    p.locator('#items article').get_by_text('Zakupy i suszenie',exact=True).click()
    p.fill('#items [name=quantity]','5')
    p.fill('#items [name=refills]','3')
    p.fill('#items [name=note]','Sklep')
    p.get_by_text('Dodaj do zakupów').click()
    p.click('#workTab')
    p.locator('#orders').filter(has_text='Szpule: 2 · Wkłady: 3').wait_for()
    p.click('#orders summary')
    p.fill('#orders [name=quantity]','2')
    p.fill('#orders [name=refills]','1')
    p.fill('#orders [name=refill_tare]','146.25')
    p.click('#orders details button')
    p.locator('#orders').filter(has_text='Szpule: 1 · Wkłady: 2').wait_for()
    p.click('#reserveSettings summary')
    p.fill('[data-material=PLA] input','2391.01')
    p.locator('#reserves form').filter(has=p.locator('[data-material=PLA]')).locator('button').click()
    p.locator('#low').filter(has_text='PLA · 2391 g').wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.reload()
    p.click('#workTab')
    p.locator('#low').filter(has_text='PLA · 2391 g').wait_for()
    p.click('#stock')
    p.locator('#items small').filter(has_text='Wkład').wait_for()
    from migrate import build
    server.DB=tmp+'/periods.sqlite'
    with closing(server.connect(server.DB)) as db:
        build(db,dict(spools=[],prints=[
            dict(id=1,status="completed",title="Bieżący",filament_grams=30.01,cost_pln=1.1,
                 energy_cost_pln=0.05,created_at="2024-03-01T10:00:00Z"),
            dict(id=2,status="failed",title="Poprzedni",filament_grams=0.02,cost_pln=1.2,
                 completed_at="2024-02-29T10:00:00Z")]))
    p.reload()
    p.click('#log')
    p.locator('#jobs article').filter(has_text="Utworzono").wait_for()
    p.click('[data-period=week]')
    assert p.input_value('#from') and p.input_value('#to')
    p.fill('#from','2024-03-01')
    p.fill('#to','2024-03-01')
    p.click('#comparison summary')
    p.locator('#prior').filter(has_text='2024-02-29').wait_for()
    assert 'Zmiana kosztu' not in p.inner_text('#prior')
    assert 'Zmiana' not in p.locator('#periodTotals div').filter(has_text='Łączny koszt').inner_text()
    assert p.locator('#jobs article').count()==1
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with p.expect_download() as downloaded:
        p.click('#csv')
    report=downloaded.value.path().read_text(encoding='utf-8-sig')
    assert '30,01' in report and 'Utworzenie' in report and 'Poprzedni' not in report
    p.click('#clear')
    assert p.locator('#comparison').is_hidden()
    server.DB=tmp+'/disputed.sqlite'
    with closing(server.connect(server.DB)) as db:
        build(db,dict(spools=[dict(id=101,brand="Test",material="PLA",remaining_g=300),
                              dict(id=102,brand="Test",material="PETG",remaining_g=200)],
                      prints=[dict(id=3,status="completed",title="Korpus",filament_grams=40,
                              completed_at="2025-03-01T10:00:00Z",filament_type="PETG",spool_id=101)]))
    p.reload()
    p.click('#log')
    disputed=p.locator('#jobs article').filter(has_text="Niezgodne materiały")
    assert disputed.get_by_text("Zaplanuj powtórkę").count()==0
    disputed.get_by_text("Powiąż zużycie ze szpulą").click()
    disputed.get_by_role("combobox",name="Szpula",exact=True).select_option("2")
    assert disputed.locator('option[value=debit]').evaluate('option=>option.disabled')
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.once("dialog",lambda d:d.accept())
    disputed.get_by_text("Zapisz powiązania").click()
    p.locator('#jobs article').filter(has_text="Korpus").filter(has_text="SP-2").wait_for()
    p.click('#stock')
    p.locator("#items").get_by_text("200 g",exact=True).wait_for()
    server.DB=tmp+'/concurrent.sqlite'
    with closing(server.connect(server.DB)) as db:
        build(db,dict(spools=[dict(id=101,brand="Test",material="PLA",remaining_g=300)]))
    peer=browser.new_page()
    peer.set_default_timeout(6000)
    peer.goto(p.url)
    def edit(page,field,value):
        page.locator('#items article').get_by_text('Edytuj').click()
        page.fill('dialog [name='+field+']',value)
    def submit_text(page,field):
        with page.expect_request(lambda r:r.url.endswith('/edit')) as req:
            page.click('#saveEntry')
        assert set(req.value.post_data_json['patch'])=={field}
        page.wait_for_selector('dialog[open]',state='hidden')
    p.reload()
    edit(p,'memo','Moja notatka')
    edit(peer,'shelf','Półka B')
    submit_text(peer,'shelf')
    submit_text(p,'memo')
    edit(p,'memo','Druga')
    assert p.input_value('dialog [name=shelf]')=='Półka B'
    peer.reload()
    edit(peer,'memo','Pierwsza')
    submit_text(peer,'memo')
    p.click('#saveEntry')
    p.locator('#conflictValues').filter(has_text='Pierwsza').wait_for()
    assert 'Druga' in p.inner_text('#conflictValues')
    edit(peer,'memo','Nowsza')
    submit_text(peer,'memo')
    p.click('#useMine')
    assert p.input_value('dialog [name=memo]')=='Druga'
    assert 'Sprawdź formularz' in p.inner_text('#warning')
    p.click('#saveEntry')
    p.locator('#conflictValues').filter(has_text='Nowsza').wait_for()
    p.click('#useServer')
    assert p.input_value('dialog [name=memo]')=='Nowsza'
    p.fill('dialog [name=memo]','Ostateczna')
    edit(peer,'memo','Konflikt')
    submit_text(peer,'memo')
    p.click('#saveEntry')
    p.locator('#conflictValues').filter(has_text='Konflikt').wait_for()
    p.click('#useMine')
    submit_text(p,'memo')
    peer.reload()
    edit(peer,'price','61.40')
    assert peer.input_value('dialog [name=memo]')=='Ostateczna'
    edit(p,'price','87.75')
    p.fill('dialog [name=diameter]','1.75')
    peer.fill('dialog [name=density]','1.24')
    peer.click('#saveEntry')
    peer.wait_for_selector('dialog[open]',state='hidden')
    p.click('#saveEntry')
    p.locator('#conflictValues').filter(has_text='61.4').wait_for()
    p.click('#useMine')
    assert p.input_value('dialog [name=density]')=='1.24'
    assert p.input_value('dialog [name=diameter]')=='1.75'
    assert p.input_value('dialog [name=price]')=='87.75'
    with p.expect_request(lambda r:r.url.endswith('/edit')) as req:
        p.click('#saveEntry')
    assert set(req.value.post_data_json['patch'])=={'price','diameter'}
    p.wait_for_selector('dialog[open]',state='hidden')
    peer.reload()
    edit(peer,'name','Test 2')
    assert peer.input_value('dialog [name=density]')=='1.24'
    assert peer.input_value('dialog [name=diameter]')=='1.75'
    assert peer.input_value('dialog [name=price]')=='87.75'
    peer.close()
    server.DB=tmp+'/shelves.sqlite'
    with closing(server.connect(server.DB)) as db:
        for i,(shelf,hex_code) in enumerate([('Regał A / 2','#00ae42'),('Regał A / 20','#00ae42'),
                                            ('Regał A / 2','#ffffff'),('','#000000')]):
            server.change(db,'add',dict(name='Test',material='PLA',subtype='Basic',grams=100+i,
                                        shelf=shelf,price=10,tare=100,color=hex_code))
    p.set_viewport_size(dict(width=375,height=812))
    p.reload()
    p.locator('#items article').filter(has_text='SP-1').locator('.shelfLink').click()
    assert p.inner_text('#total')=='2'
    assert p.inner_text('#weight')=='202 g'
    assert 'SP-2' not in p.inner_text('#items')
    p.fill('#search','ZIELONY')
    assert p.inner_text('#total')=='1'
    p.click('#shelfFilter')
    assert p.inner_text('#total')=='2'
    p.fill('#search','Bambu Green')
    assert p.inner_text('#total')=='2'
    p.fill('#search','')
    p.click('#labels summary')
    p.fill('#search','SP-1')
    assert p.evaluate("""() => {
        const qr=document.querySelector('#sample svg')
        document.querySelector('#labels').dispatchEvent(new Event('toggle'))
        return qr && qr===document.querySelector('#sample svg')
    }""")
    code=p.locator('#sample svg').screenshot()
    p.fill('#search','')
    p.get_by_text('Bez lokalizacji',exact=True).click()
    assert p.inner_text('#weight')=='103 g'
    p.set_input_files('#labelPhoto',dict(name='qr.png',mimeType='image/png',buffer=code))
    p.get_by_text('Odczytano SP-1').wait_for()
    assert p.is_hidden('#shelfFilter')
    assert p.inner_text('#weight')=='100 g'
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    server.monitor.connection("disabled")
    p.click("#settings")
    p.click("#stationSettings summary")
    for n in (1,2):
        p.click("#newStation")
        form=p.locator("#stationForm")
        for key,value in dict(label=f"Stół {n}",model="A1",host=f"192.168.3.{n}",serial=f"TEST00{n}").items():
            form.locator(f"[name={key}]").fill(value)
        form.locator("[name=feeder]").select_option(label="AMS Lite")
        with p.expect_navigation():
            form.locator(".accent").click()
        p.locator("#stationList").get_by_text(f"Stół {n} · A1").wait_for()
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.click("#stock")
    p.once("dialog",lambda d:d.accept())
    with p.expect_navigation():
        p.select_option("#chooseStation","2")
    p.locator("#stationBar").wait_for()
    assert p.input_value("#chooseStation")=="2"
    assert p.input_value("#printerForm [name=serial]")=="TEST002"
    assert not errors, errors
    server.DB=tmp+'/depletion.sqlite'
    with closing(server.connect(server.DB)) as db:
        for index in range(2):
            server.change(db,'add',dict(name='Test',material='PLA',grams=1000,
                                        price=60,tare=160,color='#004444',weighed=True,slot='A2' if index else ''))
        server.change(db,'job',dict(id=1,version=1,title='Test',grams=970,wh=68,rate=1,request_id='sim'))
    p.reload()
    depletion=p.locator("#items details").filter(has_text="Od ważenia 1000 g odliczono 970 g")
    depletion.locator("summary").click()
    depletion.locator("input").check()
    p.once("dialog",lambda d:d.accept())
    depletion.get_by_text("Zapisz 0 g").click()
    p.locator("#items").get_by_text("Korekta dla tego wariantu +3,093%").first.wait_for()
    p.click("#plan")
    p.click("#split>summary")
    p.fill("#fullMass","100")
    p.select_option("#segments select","2")
    p.check("#useCalibration")
    p.locator("#estimateResult").get_by_text("Warstwy 1/1 · 103,09 g").wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors,errors
    p.fill("#startup","1.5")
    p.click("#reviewUsage")
    p.fill("dialog [name=title]","Próba korekty")
    assert p.input_value("dialog [name=grams]")=="104.59"
    p.click("#saveEntry")
    p.locator("dialog[open]").wait_for(state="hidden")
    with closing(server.connect(server.DB)) as check:
        assert tuple(check.execute("SELECT base,fixed,booked FROM usage_basis WHERE reel_id=2").fetchone())==(10000,150,10459)
    p.click("#stock")
    p.locator("#items").filter(has_text="Masa bazowa 100 g · start i płukanie 1,5 g · zapas 3,09 g").wait_for(state="attached")
    record=Recorder(server.DB,"sim-2")
    record(dict(state="RUNNING",task="11",active="A2",layer_num=1,total_layer_num=4,
                platePlan=dict(plate=2,layers=4,grams=41.25,single=True)))
    record(dict(state="FINISH",task="11",layer_num=4,total_layer_num=4))
    p.reload()
    p.click("#log")
    p.click("#reviewRuns")
    p.select_option("#runChoice","1")
    assert p.input_value("#fullMass")=="41.25"
    assert p.input_value("#segments select")=="2"
    assert not errors,errors
    from studio import submit
    from pathlib import Path
    gcode=Path(tmp)/"Input.gcode"
    gcode.write_text("; total layer number: 3\n; filament used [g] = 27.1\n")
    submit(server.DB,gcode)
    record(dict(state="RUNNING",task="12",name="Input",active="A2",layer_num=1,total_layer_num=3))
    record(dict(state="FINISH",task="12",layer_num=3,total_layer_num=3))
    p.reload()
    p.click("#log")
    p.click("#reviewRuns")
    p.select_option("#runChoice","2")
    assert p.input_value("#fullMass")==""
    p.once("dialog",lambda d:d.accept())
    p.get_by_text("Użyj 27,1 g z programu do cięcia").click()
    p.locator("#estimateResult").get_by_text("Warstwy 3/3 · 27,1 g").wait_for()
    assert p.input_value("#fullMass")=="27.1"
    assert not errors,errors
    record(dict(state="RUNNING",task="13",name="Góra",active="A2",layer_num=1,total_layer_num=5,
                platePlan=dict(plate=1,layers=5,grams=35.5,single=True)))
    p.reload()
    p.click("#log")
    p.click("#reviewRuns")
    p.select_option("#runChoice","3")
    p.once("dialog",lambda d:d.accept())
    p.get_by_text("Zatwierdź odjęcie po zakończeniu").click()
    p.get_by_text("Wycofaj zgodę").wait_for()
    record(dict(state="RUNNING",task="13",active="A2",layer_num=5,total_layer_num=5,cooling=True))
    p.click("#updateRun")
    p.locator("#runLog").get_by_text("warstwa 5/5",exact=False).wait_for()
    p.get_by_text("Wycofaj zgodę").wait_for()
    for _ in range(2):
        record(dict(state="FINISH",task="13",layer_num=5,total_layer_num=5))
    p.reload()
    p.click("#log")
    p.locator("#jobs .note").filter(has_text="Plan FTPS zatwierdzony przed zakończeniem").wait_for()
    with closing(server.connect(server.DB)) as check:
        assert check.execute("SELECT grams FROM jobs WHERE title='Góra'").fetchall()[0][0]==35.5
        assert check.execute("SELECT COUNT(*) FROM jobs WHERE title='Góra'").fetchone()[0]==1
    assert not errors,errors
    server.monitor.connection("disabled")
    p.reload()
    p.click("#settings")
    p.click("#directLAN > summary")
    p.fill("#printerForm [name=host]","192.168.10.1")
    p.fill("#printerForm [name=serial]","DEMO001")
    p.fill("#printerForm [name=code]","dummy-code")
    p.check("#printerForm [name=remember]")
    with patch("lan.certificate",return_value=dict(fingerprint="TEST_PIN",pem="TEST_ONLY")):
        p.once("dialog",lambda dialog:dialog.dismiss())
        with p.expect_request(lambda r:r.url.endswith("/lan")) as first:
            p.click("#printerForm button")
        assert "code" not in first.value.post_data_json
        p.locator("#lanMessage").filter(has_text="Przerwano").wait_for()
        assert p.input_value("#printerForm [name=code]")==""
        p.fill("#printerForm [name=code]","another-code")
        p.once("dialog",lambda dialog:dialog.accept() if "TEST_PIN" in dialog.message else dialog.dismiss())
        with patch("lan.session",side_effect=ValueError("Próba testowa")) as called:
            p.click("#printerForm button")
            p.locator("#lanMessage").filter(has_text="Próba testowa").wait_for()
            params=called.call_args.args[3]
            assert params["code"]=="another-code" and params["pem"]=="TEST_ONLY" and params["remember"] is True
            assert "another-code" not in p.content()
        assert not errors,errors
    from datetime import datetime,timezone
    server.DB=tmp+'/missed-finish.sqlite'
    server.monitor=server.Monitor()
    with closing(server.connect(server.DB)) as db:
        server.change(db,"add",dict(name="Blue Gray",slot="A2",grams=924,tare=180,price=60,color="#333333",material="PLA"))
    record=Recorder(server.DB,"PRIVATE123")
    server.recorder=record
    server.monitor.source="cloud"
    server.monitor.connection("waiting","PRIVATE123")
    server.monitor.update({"print":dict(subtask_id="801",layer_num=45,total_layer_num=225,
                          gcode_state="RUNNING",subtask_name="Płyta",ams=dict(tray_now=1))})
    record(server.monitor.read(private=True)["values"])
    server.monitor.track_cloud(lambda ids:dict(grams=195.87,slot="A2",material="PLA"))
    p.reload()
    p.click("#stock")
    p.locator("#readings").filter(has_text="po wydruku około 728,13 g").wait_for()
    server.monitor.connection("disabled")
    server.recorder=None
    finished=dict(task(),endTime=datetime.now(timezone.utc).isoformat(),weight=195.87,
                  amsDetailMapping=[dict(ams=1,weight=195.87,filamentType="PLA")])
    p.reload()
    p.click("#log")
    p.click("#cloudImport summary")
    with patch("bambu.exchange",side_effect=[{},dict(accessToken="test-access"),
          dict(devices=[dict(dev_id="PRIVATE123",name="A1 mini")]),dict(hits=[finished])]):
        p.fill("#cloudUser","test@example.invalid")
        p.click("#cloudEmail")
        p.fill("#cloudCode","001234")
        p.click("#cloudVerify")
        p.select_option("#cloudDevice","PRIVATE123")
        p.click("#cloudSync")
        p.locator("#cloudTasks button").first.click()
        p.locator("#cloudPreview select").select_option("1")
        p.click("#cloudPreview button")
        p.locator("#cloudStatus").filter(has_text="Potwierdź połączenie").wait_for()
        p.check("#cloudPreview input[type=checkbox]")
        p.click("#cloudPreview button")
        p.click("#saveEntry")
        p.locator("#jobs").get_by_text("Test Cloud",exact=True).wait_for()
        p.click("#cloudLogout")
    record(dict(state="FINISH",task="801"))
    with closing(server.connect(server.DB)) as db:
        state=server.snapshot(db)
        assert not state["runs"] and len(state["jobs"])==1
        assert state["reels"][0]["grams"]==728.13
    server.DB=tmp+'/matching-ams.sqlite'
    with closing(server.connect(server.DB)) as db:
        for slot in ("A2","A3"):
            server.change(db,"add",dict(name="Black",slot=slot,grams=500,tare=180,price=60,
                                        color="#000000",material="PLA"))
    server.monitor.source="cloud"
    server.monitor.connection("waiting","PRIVATE123")
    server.monitor.update({"print":dict(gcode_state="RUNNING",subtask_id="801",layer_num=1,total_layer_num=3)})
    server.monitor.track_cloud(lambda ids:dict(grams=45,slotGrams={"A2":30,"A3":15}))
    p.reload()
    p.click("#stock")
    p.locator("#readings").filter(has_text="Plan AMS · A2 30,00 g · A3 15,00 g").wait_for()
    server.monitor.connection("disabled")
    record=Recorder(server.DB,"PRIVATE123")
    for layer,slot in enumerate(("A2","A3","A2"),1):
        record(dict(task="801",state="RUNNING",layer_num=layer,total_layer_num=3,active=slot,
                    slots={slot:dict(color="000000",material="PLA")}))
    record(dict(task="801",state="FINISH",layer_num=3))
    finished=dict(task(),endTime=datetime.now(timezone.utc).isoformat(),
                  amsDetailMapping=[dict(ams=1,weight=30,filamentType="PLA"),dict(ams=2,weight=15,filamentType="PLA")])
    p.reload()
    p.click("#log")
    p.click("#cloudImport summary")
    p.set_input_files("#cloudFile",dict(name="test.json",mimeType="application/json",buffer=json.dumps(finished).encode()))
    p.locator("#cloudPreview").filter(has_text="pasuje do historii podajników AMS").wait_for()
    for i in range(2):
        selector=p.locator("#cloudPreview select").nth(i)
        assert selector.is_disabled() and selector.input_value()==str(i+1)
    p.click("#cloudPreview button")
    assert p.input_value("dialog [name=grams]")=="30"
    assert p.input_value("#amounts input[data-id='2']")=="15"
    p.click("#saveEntry")
    p.locator("#jobs").get_by_text("Test Cloud",exact=True).wait_for()
    with closing(server.connect(server.DB)) as db:
        state=server.snapshot(db)
        assert not state["runs"] and len(state["jobs"])==1
        assert {r["slot"]:r["grams"] for r in state["reels"]}=={"A2":470,"A3":485}
    server.DB=tmp+'/studio-fallback.sqlite'
    with closing(server.connect(server.DB)) as db:
        server.change(db,"add",dict(name="Blue Gray",slot="A2",grams=924,tare=180,price=60,
                                     color="#334455",material="PLA"))
    gcode.write_text("; total layer number: 225\n; filament used [g] = 0,195.87\n; filament_type = PETG;PLA\n")
    submit(server.DB,gcode)
    server.recorder=Recorder(server.DB,"A1MINI")
    server.monitor=server.Monitor()
    server.monitor.connection("waiting","A1MINI")
    server.monitor.update({"print":dict(gcode_state="RUNNING",subtask_id="234",subtask_name="Input",
                       layer_num=1,total_layer_num=225,ams=dict(tray_now=1,ams=[dict(id=0,
                       tray=[dict(id=0),dict(id=1,tray_type="PLA",tray_color="334455FF")])]))})
    server.monitor.file_key=("234",(),225)
    server.monitor.file_info=dict(reason="login")
    server.recorder(server.monitor.read(private=True)["values"])
    p.reload()
    p.click("#stock")
    p.locator("#readings").filter(has_text="Drukarka odrzuciła logowanie").wait_for()
    p.locator("#readings").filter(has_text="Bambu Studio · lokalny plan 195,87 g").wait_for()
    p.locator("#readings").filter(has_text="po wydruku około 728,13 g").wait_for()
    server.monitor.connection("disabled")
    server.recorder=None
    assert not errors,errors
    browser.close()
