package dev.spoolpilot.v2;

import android.view.ViewGroup;
import android.webkit.WebView;
import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class StandaloneTest {
    private String evaluate(ActivityScenario<MainActivity> app, String script) throws Exception {
        LinkedBlockingQueue<String> result = new LinkedBlockingQueue<>();
        app.onActivity(activity -> {
            ViewGroup content = activity.findViewById(android.R.id.content);
            ((WebView)content.getChildAt(0)).evaluateJavascript(script,result::offer);
        });
        return result.poll(5,TimeUnit.SECONDS);
    }

    private void waitUntil(ActivityScenario<MainActivity> app,String script) throws Exception {
        for(int i=0;i<100;i++) {
            if ("true".equals(evaluate(app,script))) return;
            Thread.sleep(150);
        }
        fail(script+" failed, visible text: "+evaluate(app,"document.body?.innerText"));
    }

    @Test public void localLayerAnalysis() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"typeof window.modelSelected==='function' && !!document.querySelector('#plan')?.onclick");
            evaluate(app,"document.querySelector('#plan').click();document.querySelector('#slice').open=true;"+
                    "document.querySelector('#printerFiles').open=true;document.querySelector('#listFiles').click()");
            waitUntil(app,"document.querySelector('#fileStatus')?.innerText.includes('skonfiguruj połączenie LAN')");
            evaluate(app,"window.modelSelected()");
            byte[] data=("; filament used [g] = 12.5\n; layer_count = 2\nM83\n"+
                    ";LAYER:0\nG0 X0 Y0\nG1 X40 Y20 E3\n;LAYER:1\nEXCLUDE_OBJECT_START NAME=wheel\nG1 E7\nEXCLUDE_OBJECT_END").getBytes(java.nio.charset.StandardCharsets.UTF_8);
            app.onActivity(activity -> activity.readModel(() -> new java.io.ByteArrayInputStream(data),-1));
            waitUntil(app,"document.querySelector('#report').innerText.includes('12.5 g')");
            evaluate(app,"document.querySelector('.toolpath').open=true");
            waitUntil(app,"document.querySelector('.toolpath').innerText.includes('40 × 20 mm')");
            evaluate(app,"document.querySelector('#report > button:last-child').click()");
            waitUntil(app,"document.querySelector('#sourceName').innerText.includes('Podział według ekstruzji')");
            waitUntil(app,"!document.querySelector('#excludedObjects').hidden && "+
                    "document.querySelector('#skipLayers label')?.textContent.includes('wheel')");
        }
    }

    @Test public void directPrinter() throws Exception {
        String cert=androidx.test.platform.app.InstrumentationRegistry.getArguments().getString("pem");
        String pc=androidx.test.platform.app.InstrumentationRegistry.getArguments().getString("planLink");
        org.junit.Assume.assumeNotNull(cert,pc);
        if(android.os.Build.VERSION.SDK_INT>=33) {
            android.app.Instrumentation inst=androidx.test.platform.app.InstrumentationRegistry.getInstrumentation();
            inst.getUiAutomation().grantRuntimePermission(inst.getTargetContext().getPackageName(),
                    android.Manifest.permission.POST_NOTIFICATIONS);
        }
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#printerForm')?.onsubmit && !!document.querySelector('#settings').onclick");
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#pairing').open=true");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('Brak sparowanego')");
            evaluate(app,"document.querySelector('#secret').value="+org.json.JSONObject.quote(pc)+
                    ";document.querySelector('#join').click()");
            waitUntil(app,"document.querySelector('#remoteItems').innerText.includes('Blue Gray')");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('728,13 g')");
            evaluate(app,"document.querySelector('#pairing').open=false");
            byte[] raw=android.util.Base64.decode(cert,android.util.Base64.DEFAULT);
            byte[] der=java.security.cert.CertificateFactory.getInstance("X.509").generateCertificate(
                new java.io.ByteArrayInputStream(raw)).getEncoded();
            StringBuilder fp=new StringBuilder();
            for(byte part:java.security.MessageDigest.getInstance("SHA-256").digest(der)){
                if(fp.length()!=0) fp.append(":");
                fp.append(String.format(java.util.Locale.ROOT,"%02X",part&255));
            }
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#directLAN').open=true;"+
                "window.oldConfirm=window.confirm;window.confirm=msg=>msg.includes('"+fp+"');"+
                "(()=>{const form=document.querySelector('#printerForm'),f=form.elements;"+
                "f.host.value='127.0.0.1';f.code.value='test-code';f.remember.checked=true;"+
                "f.serial.value='MOBILE1';form.querySelector('button').click()})()");
            waitUntil(app,"document.querySelector('#lanMessage').textContent.includes('Odbieram dane')");
            waitUntil(app,"JSON.parse(SpoolPilotMobile.readings()).saved");
            evaluate(app,"window.confirm=window.oldConfirm");
            com.chaquo.python.Python py=com.chaquo.python.Python.getInstance();
            String path=new java.io.File(androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
                .getTargetContext().getFilesDir(),"inventory.sqlite").getAbsolutePath();
            com.chaquo.python.PyObject stored=py.getModule("printer_profile").callAttr("load",path);
            assertEquals("MOBILE1",stored.callAttr("get","serial").toString());
            py.getModule("printer_profile").callAttr("forget",path);
            assertEquals("true",evaluate(app,"document.querySelector('#printerForm [name=code]').value===''"));
            evaluate(app,"document.querySelector('#stock').click()");
            waitUntil(app,"document.querySelector('#readings').innerText.includes('214 °C')");
            evaluate(app,"document.querySelector('#settings').click();"+
                "if(!document.querySelector('#outcomes').checked)document.querySelector('#outcomes').click();"+
                "document.querySelector('#toggleLAN').click()");
            waitUntil(app,"SpoolPilotMobile.monitoring()");
            app.recreate();
            waitUntil(app,"SpoolPilotMobile.monitoring() && document.querySelector('#readings')?.innerText.includes('214 °C')");
            app.onActivity(activity -> {
                android.app.NotificationManager nm=activity.getSystemService(android.app.NotificationManager.class);
                assertTrue(java.util.Arrays.stream(nm.getActiveNotifications()).anyMatch(item ->
                    "printer_lan".equals(item.getNotification().getChannelId())));
            });
            py.getBuiltins().callAttr("setattr",py.getModule("mobile").get("_files"),"port",19990);
            evaluate(app,"document.querySelector('#plan').click();document.querySelector('#slice').open=true;"+
                    "document.querySelector('#printerFiles').open=true;document.querySelector('#printerFolder').value='/cache';"+
                    "document.querySelector('#listFiles').click()");
            waitUntil(app,"document.querySelector('#printerName').value==='part.3mf' && !document.querySelector('#readFile').disabled");
            evaluate(app,"document.querySelector('#readFile').click()");
            waitUntil(app,"document.querySelector('#plates select')?.options.length===3");
            evaluate(app,"(()=>{const s=document.querySelector('#plates select');s.value='2';s.dispatchEvent(new Event('change'))})()");
            waitUntil(app,"document.querySelector('#report').innerText.includes('24.75 g')");
            evaluate(app,"document.querySelector('#clearFile').click()");
            waitUntil(app,"document.querySelector('#clearFile').hidden && !document.querySelector('#listFiles').disabled");
            android.app.NotificationManager alerts=androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
                    .getTargetContext().getSystemService(android.app.NotificationManager.class);
            assertEquals("true",evaluate(app,"document.querySelector('#outcomes').checked"));
            String expected=String.format(java.util.Locale.getDefault(),"Wydruk zakończony · A2 ok. %.2f g wg planu PC",728.13);
            boolean delivered=false;
            for(int i=0;i<80&&!delivered;i++) {
                delivered=java.util.Arrays.stream(alerts.getActiveNotifications()).anyMatch(item ->
                    "printer_results".equals(item.getNotification().getChannelId()) &&
                    expected.equals(item.getNotification().extras.getCharSequence(android.app.Notification.EXTRA_TEXT)));
                if(!delivered) Thread.sleep(200);
            }
            assertTrue("Missing print result notification with A2 estimate",delivered);
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#pairing').open=true");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('Telefon potwierdził koniec')");
            waitUntil(app,"document.querySelector('#remoteItems').innerText.includes('Po wydruku około 728,13 g')");
            waitUntil(app,"document.querySelector('#remoteItems').innerText.includes('ostatni stan serwera 924 g')");
            evaluate(app,"document.querySelector('#forget').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('Brak sparowanego')");
            evaluate(app,"document.querySelector('#outcomes').click();document.querySelector('#settings').click();document.querySelector('#stopLAN').click()");
            waitUntil(app,"!SpoolPilotMobile.monitoring()");
            waitUntil(app,"document.querySelector('#stopLAN').hidden && document.querySelector('#live').hidden");
        }
    }

    @Test public void cloudHistory() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#cloudLogin')?.onclick && !!document.querySelector('#log').onclick");
            com.chaquo.python.Python py=com.chaquo.python.Python.getInstance();
            com.chaquo.python.PyObject responses=py.getModule("json").callAttr("loads",
                "[{\"accessToken\": \"simulated\"}, {\"devices\": [{\"dev_id\": \"UNIT001\"}]}, {\"hits\": [{\"id\": \"981\", \"status\": 2, \"title\": \"Test online\", \"deviceId\": \"UNIT001\", \"endTime\": \"2026-03-04T11:00:00Z\", \"weight\": 3.5}]}]");
            com.chaquo.python.PyObject patch=py.getModule("unittest.mock").callAttr("patch","bambu.exchange",
                    new com.chaquo.python.Kwarg("side_effect",responses));
            patch.callAttr("start");
            try {
                evaluate(app,"document.querySelector('#log').click();document.querySelector('#cloudImport').open=true;"+
                    "document.querySelector('#cloudUser').value='example';document.querySelector('#cloudPassword').value='demo';"+
                    "document.querySelector('#cloudLogin').click()");
                waitUntil(app,"document.querySelector('#cloudDevice').options.length===2");
                evaluate(app,"document.querySelector('#cloudDevice').value='UNIT001';document.querySelector('#cloudSync').click()");
                waitUntil(app,"!!document.querySelector('#cloudTasks button')");
                evaluate(app,"document.querySelector('#cloudTasks button').click()");
                waitUntil(app,"document.querySelector('#cloudPreview').innerText.includes('3.5 g')");
                evaluate(app,"document.querySelector('#cloudLogout').click()");
                waitUntil(app,"document.querySelector('#cloudPicker').hidden");
            } finally { patch.callAttr("stop"); }
        }
    }

    @Test public void widgetLayouts() throws Exception {
        org.json.JSONObject report=new org.json.JSONObject("{status:'receiving',time:1700000000000,"+
            "etaMs:1700000900000,values:{state:'RUNNING',mc_remaining_time:15,mc_percent:42,active:'B2',nozzle_temper:220,"+
            "slots:{B2:{material:'PLA',remain:67,variant:'Matte',colorName:'Ash Gray',exactColor:true}}}}");
        org.json.JSONObject cooling=new org.json.JSONObject("{status:'receiving',values:{state:'RUNNING',cooling:true,mc_percent:95,mc_remaining_time:6}}");
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            app.onActivity(activity -> {
                android.view.View cold=Widgets.render(activity,Widgets.Printer.class,cooling).apply(activity,new android.widget.FrameLayout(activity));
                assertEquals("Chłodzenie",((android.widget.TextView)cold.findViewById(R.id.headline)).getText().toString());
                assertFalse(((android.widget.TextView)cold.findViewById(R.id.detail)).getText().toString().contains("6 min"));
                assertEquals(8,cold.findViewById(R.id.progress).getVisibility());
                android.appwidget.AppWidgetManager wm=android.appwidget.AppWidgetManager.getInstance(activity);
                for(Class<?> type:new Class<?>[]{Widgets.Printer.class,Widgets.Compact.class,Widgets.Line.class,Widgets.Feeds.class}) {
                    android.content.ComponentName name=new android.content.ComponentName(activity,type);
                    assertTrue(wm.getInstalledProviders().stream().anyMatch(x->x.provider.equals(name)));
                    android.view.View v=Widgets.render(activity,type,report).apply(activity,new android.widget.FrameLayout(activity));
                    String title=((android.widget.TextView)v.findViewById(R.id.headline)).getText().toString();
                    String detail=((android.widget.TextView)v.findViewById(R.id.detail)).getText().toString();
                    if(type==Widgets.Feeds.class) {
                        assertTrue(detail.contains("B2 PLA 67%"));
                        assertTrue(detail.contains("B2 · Matte · Ash Gray"));
                    }
                    else assertTrue(title.contains("42%"));
                    assertEquals(type==Widgets.Line.class?8:0,v.findViewById(R.id.detail).getVisibility());
                    if(type==Widgets.Printer.class) {
                        assertTrue(detail.contains("220"));
                        assertTrue(detail.contains("15 min · ok. "));
                    }
                }
            });
        }
    }

    @Test public void widgetScannerShortcut() throws Exception {
        android.content.Context ctx=androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().getTargetContext();
        android.content.Intent intent=new android.content.Intent(ctx,MainActivity.class).setAction(Widgets.SCAN);
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(intent)) {
            waitUntil(app,"document.querySelector('#labels')?.open && !document.querySelector('#pairing').open");
        }
    }

    @Test public void remoteInventory() throws Exception {
        String link = androidx.test.platform.app.InstrumentationRegistry.getArguments().getString("pairLink");
        org.junit.Assume.assumeNotNull(link);
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#join')?.onclick");
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#pairing').open=true");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('Brak sparowanego')");
            evaluate(app,"document.querySelector('#secret').value="+org.json.JSONObject.quote(link)+
                ";document.querySelector('#join').click()");
            waitUntil(app,"document.querySelector('#remoteItems').innerText.includes('Serwer testowy')");
            assertEquals("false",evaluate(app,"document.querySelector('#items').innerText.includes('Serwer testowy')"));
            evaluate(app,"document.querySelector('#remoteItems input').value='Półka 7';"+
                    "document.querySelector('#remoteItems button').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('W kolejce: 1')");
            waitUntil(app,"!!document.querySelector('#remoteItems input[type=number]')");
            evaluate(app,"window.confirm=()=>true;"+
                    "document.querySelector('#remoteItems input[type=number]').value='397.25';"+
                    "document.querySelector('#remoteItems div > button:last-child').click()");
            waitUntil(app,"document.querySelector('#remoteItems').innerText.includes('brutto 397.25 g')");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('W kolejce: 2')");
            evaluate(app,"document.querySelector('#remoteItems details').open=true;"+
                    "document.querySelector('#remoteItems textarea').value='Żółta próbka';"+
                    "document.querySelector('#remoteItems details button').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('W kolejce: 3')");
            app.recreate();
            waitUntil(app,"!!document.querySelector('#join')?.onclick");
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#pairing').open=true");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('W kolejce: 3')");
            evaluate(app,"document.querySelector('#sync').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('zapisano 3')");
            waitUntil(app,"document.querySelector('#remoteItems').innerText.includes('387.25 g')");
            waitUntil(app,"document.querySelector('#remoteItems textarea')?.value==='Żółta próbka'");
            evaluate(app,"document.querySelector('#syncReceipt').open=true");
            waitUntil(app,"document.querySelector('#syncReport').innerText.includes('Notatka · zapisano')");
            assertEquals("false",evaluate(app,"document.querySelector('#syncReport').innerText.includes('Żółta próbka')"));
            evaluate(app,"document.querySelector('#forget').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('Brak sparowanego')");
        }
    }

    @Test public void cloudPreviewInPackage() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#cloudFile')?.onchange");
            evaluate(app,"document.querySelector('#log').click();"+
                "document.querySelector('#cloudImport').open=true;"+
                "const input=document.querySelector('#cloudFile');"+
                "const transfer=new DataTransfer();"+
                "const data={id:123,deviceId:'DEMO01',title:'Test Cloud',status:2,weight:45,"+
                "endTime:'2026-01-01T14:00:00.500+01:00',amsDetailMapping:[{ams:0,weight:30},{ams:1,weight:15}]};"+
                "transfer.items.add(new File([JSON.stringify(data)],'test.json',{type:'application/json'}));"+
                "input.files=transfer.files;input.dispatchEvent(new Event('change'))");
            waitUntil(app,"document.querySelectorAll('#cloudPreview select').length===2");
            waitUntil(app,"document.querySelector('#cloudPreview').innerText.includes('A2 · 15 g')");
        }
    }

    @Test public void legacyPreviewInPackage() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#legacyFile')?.onchange");
            evaluate(app,"document.querySelector('#settings').click();"+
                "document.querySelector('#legacy').open=true;"+
                "const input=document.querySelector('#legacyFile');"+
                "const transfer=new DataTransfer();"+
                "const data={spools:[{id:12,material:'PLA',is_refill:true,label_weight:750,weight_used:20,last_weighed_at:'2025-03-30 11:10:00'}],"+
                "prints:[{id:2,title:'Próba',filament_grams:2,status:'finished',created_at:'2026-03-29T10:00:00Z'}],"+
                "settings:{dry_days_pla:21,material_reserves_g:{PLA:300,PETG:0}},"+
                "shopping_items:[{source_spool_id:12,qty:5,spool_qty:2,refill_qty:3,label_weight:1000}]};"+
                "transfer.items.add(new File([JSON.stringify(data)],'test.json',{type:'application/json'}));"+
                "input.files=transfer.files;input.dispatchEvent(new Event('change'))");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=weigh_dates]')?.textContent==='1'");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=active]')?.textContent==='1'");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=refills]')?.textContent==='1'");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=reserves]')?.textContent==='2'");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=dry_intervals]')?.textContent==='1'");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=creation_dates]')?.textContent==='1'");
            waitUntil(app,"document.querySelector('#legacyReport [data-metric=shopping]')?.textContent==='1'");
        }
    }

    @Test public void materialPalette() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#swatches button')");
            evaluate(app,"document.querySelector('#add').click();"+
                "document.querySelector('#palette').open=true;"+
                "Array.from(document.querySelectorAll('#swatches button')).find(el=>el.innerText.includes('Bambu Green')).click()");
            waitUntil(app,"document.querySelector('dialog [name=color]').value==='#00ae42' && "+
                "document.querySelector('dialog [name=subtype]').value==='Basic'");
        }
    }

    @Test public void inventorySurvivesRecreation() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#add')?.onclick");
            evaluate(app,"document.querySelector('#add').click();"+
                "document.querySelector('dialog [name=name]').value='Android test';"+
                "document.querySelector('#saveEntry').click()");
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('Android test')");
            evaluate(app,"document.querySelector('#items .shelfLink').click()");
            waitUntil(app,"!document.querySelector('#shelfFilter').hidden");
            evaluate(app,"document.querySelector('#shelfFilter').click();"+
                "document.querySelector('#items [data-action=record-job]').click()");
            waitUntil(app,"document.querySelector('dialog[open] [name=title]')?.disabled===false");
            evaluate(app,"document.querySelector('dialog [name=title]').value='Pierwszy wydruk';"+
                "document.querySelector('#saveEntry').click()");
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('875 g')");
            app.recreate();
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('875 g')");
            String export="JSON.parse(SpoolPilotMobile.request('/backup','{}',window.databaseEpoch)).document";
            String original=evaluate(app,export);
            assertTrue(original.startsWith("\""));
            evaluate(app,"document.querySelector('#batch').click();"+
                "document.querySelector('#reading').value='466.25';"+
                "document.querySelector('#confirmScale').click()");
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('466.25 g')");
            app.recreate();
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('466.25 g')");
            evaluate(app,"document.querySelector('#log').click()");
            waitUntil(app,"document.querySelector('#jobs')?.innerText.includes('Pierwszy wydruk')");
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#recovery').open=true;"+
                "window.loadCopy=(id,text)=>{const t=new DataTransfer();"+
                "t.items.add(new File([text],'test.json',{type:'application/json'}));"+
                "const el=document.querySelector(id);el.files=t.files;el.dispatchEvent(new Event('change'))};"+
                "window.loadCopy('#backupFile',"+original+")");
            waitUntil(app,"document.querySelector('#replacePanel')?.hidden===false");
            evaluate(app,"window.loadCopy('#safetyFile',"+export+")");
            waitUntil(app,"document.querySelector('#safetyStatus')?.innerText.includes('zgodna')");
            evaluate(app,"window.confirm=()=>true;const word=document.querySelector('#replaceConfirm');"+
                "word.value='ZASTĄP';word.dispatchEvent(new Event('input'))");
            waitUntil(app,"document.querySelector('#replaceBackup')?.disabled===false");
            evaluate(app,"document.querySelector('#replaceBackup').click()");
            waitUntil(app,"window.databaseEpoch?.length===32 && document.querySelector('#items')?.innerText.includes('875 g')");
            app.recreate();
            waitUntil(app,"window.databaseEpoch?.length===32 && document.querySelector('#items')?.innerText.includes('875 g')");
            evaluate(app,"document.querySelector('#add').click();"+
                "document.querySelector('dialog [name=name]').value='Duplicate';"+
                "document.querySelector('#saveEntry').click()");
            waitUntil(app,"document.querySelector('#combine')?.hidden===false");
            evaluate(app,"document.querySelector('#combine').open=true;"+
                "document.querySelector('#keepReel').value='1';"+
                "document.querySelector('#otherReel').value='2';"+
                "document.querySelector('#combineGross').value='391';"+
                "document.querySelector('#combineForm button').click()");
            waitUntil(app,"document.querySelector('#combineApply')?.hidden===false");
            evaluate(app,"window.confirm=()=>true;document.querySelector('#combineApply').click()");
            waitUntil(app,"document.querySelector('#batchStatus')?.innerText.includes('Zachowano SP-1')");
            app.recreate();
            waitUntil(app,"document.querySelectorAll('#items article').length===1 && document.querySelector('#items')?.innerText.includes('391 g')");
        }
    }
}
