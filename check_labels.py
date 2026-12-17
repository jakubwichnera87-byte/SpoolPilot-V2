"""Render 34 test labels using Chromium and check paper geometry in the PDFs."""
import os
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread
from contextlib import closing
from playwright.sync_api import sync_playwright, expect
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
    # Feed the real video decoder synthetic frames. No physical camera is opened.
    fake_camera="""async () => {
        const {graphic}=await import('/labels.js')
        const frame=document.createElement('canvas')
        frame.width=frame.height=348
        const ctx=frame.getContext('2d')
        window.paintLabel=async code=>{
            const svg=graphic(code)
            svg.setAttribute('width','348')
            svg.setAttribute('height','348')
            const copy=document.importNode(svg,true)
            copy.style.position='fixed'
            document.body.append(copy)
            const qr=copy.viewBox.baseVal
            ctx.fillStyle='white'
            ctx.fillRect(0,0,348,348)
            ctx.save()
            ctx.scale(348/qr.width,348/qr.height)
            ctx.translate(-qr.x,-qr.y)
            ctx.fillStyle='black'
            ctx.fill(new Path2D(copy.querySelector('path').getAttribute('d')))
            ctx.restore()
            copy.remove()
        }
        await paintLabel('https://example.invalid')
        navigator.mediaDevices.getUserMedia=async constraints=>{
            if(constraints.audio!==false) throw Error()
            window.source=frame.captureStream(10)
            const track=source.getVideoTracks()[0]
            // Feed a continuous stream even if a QR changes between two captures.
            const pump=setInterval(()=>{
                if(track.readyState==='ended') clearInterval(pump)
                else {
                    ctx.drawImage(frame,0,0)
                    track.requestFrame()
                }
            },80)
            return source
        }
    }"""
    p.evaluate(fake_camera)
    p.click('#scanCamera')
    p.get_by_text('To nie jest etykieta',exact=False).wait_for(timeout=5000)
    assert p.input_value('#search')==''
    p.evaluate("paintLabel('SP-12')")
    expect(p.locator('#search')).to_have_value('SP-12')
    assert p.locator('#items article').count()==1
    ended="source.getTracks()[0].readyState==='ended' && !document.querySelector('#finder').srcObject"
    assert p.evaluate(ended)
    p.fill('#search','')
    p.evaluate("paintLabel('invalid')")
    for control in ['#scanCamera','#labels summary','#log']:
        p.click('#scanCamera')
        p.wait_for_selector('#finder:visible')
        p.click(control)
        expect(p.locator('#scanCamera')).to_have_attribute('aria-pressed','false')
        assert p.evaluate(ended)
        if control=='#labels summary':
            p.click(control)
    p.click('#stock')
    p.evaluate("""() => {
        const open=navigator.mediaDevices.getUserMedia
        navigator.mediaDevices.getUserMedia=options=>new Promise(resolve=>{
            window.resumeCamera=()=>resolve(open(options))
        })
    }""")
    p.click('#scanCamera')
    p.click('#scanCamera')
    p.evaluate('resumeCamera()')
    assert p.evaluate(ended)
    p.evaluate("() => {navigator.mediaDevices.getUserMedia=async ()=>{throw Error()}}")
    p.click('#scanCamera')
    p.get_by_text('Brak dostępu do aparatu',exact=False).wait_for(timeout=3000)
    assert p.locator('#labelPhoto').is_visible()
    print('Camera scan, stop, delayed consent and denial OK')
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
    p.route('**/app.js',lambda route:route.fulfill(content_type='text/javascript',
            body="import './pairing.js'"))
    p.add_init_script("""window.actions=[]
        window.SpoolPilotMobile={remote(action){
            actions.push(action)
            pairResult('{"paired":false}')
        }}""")
    p.reload()
    p.evaluate(fake_camera)
    p.evaluate("document.querySelector('#preferences').hidden=false")
    p.click('#pairSummary')
    p.evaluate("paintLabel('SP-1')")
    p.click('#pairCamera')
    expect(p.locator('#pairStatus')).to_have_text('Nie znaleziono kodu parowania V2.')
    ticket='spoolpilot://192.168.1.3:1234/'+'a'*64+'/'+'b'*43
    p.evaluate('code=>paintLabel(code)',ticket)
    expect(p.locator('#secret')).to_have_value(ticket)
    assert p.evaluate("source.getTracks()[0].readyState==='ended'")
    assert p.evaluate('actions')==['refresh']
    assert ticket not in p.inner_text('body')
    p.click('#join')
    assert p.evaluate('actions')==['refresh','pair']
    assert not p.input_value('#secret')
    p.evaluate("""() => pairResult(JSON.stringify({
        paired:true,host:'127.0.0.1',notes:true,cached:true,pending:[],reels:[],
        lastSync:{startedMs:1712345678901,total:3,items:[
          {kind:'shelf',outcome:'applied',id:1},{kind:'memo',outcome:'retry',id:1}
        ]},summary:{applied:1,retry:1}
    }))""")
    p.click('#syncReceipt summary')
    assert 'Lokalizacja · zapisano' in p.inner_text('#syncReport')
    assert 'Notatka · brak potwierdzenia' in p.inner_text('#syncReport')
    assert 'Pominięte po przerwaniu połączenia: 1' in p.inner_text('#syncReport')
    p.click('#forget')
    assert p.is_hidden('#syncReceipt')
    assert not p.text_content('#syncReport')
    print('Pairing QR requires explicit confirmation')
    browser.close()
    http.shutdown()
