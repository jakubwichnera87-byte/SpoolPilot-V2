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
                    "window.modelSelected()");
            byte[] data=("; filament used [g] = 12.5\n; layer_count = 2\nM83\n"+
                    ";LAYER:0\nG1 E3\n;LAYER:1\nG1 E7").getBytes(java.nio.charset.StandardCharsets.UTF_8);
            app.onActivity(activity -> activity.readModel(() -> new java.io.ByteArrayInputStream(data),-1));
            waitUntil(app,"document.querySelector('#report').innerText.includes('12.5 g')");
            evaluate(app,"document.querySelector('#report button:last-child').click()");
            waitUntil(app,"document.querySelector('#sourceName').innerText.includes('Podział według ekstruzji')");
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
            app.recreate();
            waitUntil(app,"!!document.querySelector('#join')?.onclick");
            evaluate(app,"document.querySelector('#settings').click();document.querySelector('#pairing').open=true");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('W kolejce: 1')");
            evaluate(app,"document.querySelector('#sync').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('zapisano 1')");
            evaluate(app,"document.querySelector('#forget').click()");
            waitUntil(app,"document.querySelector('#pairStatus').innerText.includes('Brak sparowanego')");
        }
    }

    @Test public void legacyPreviewInPackage() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#legacyFile')?.onchange");
            evaluate(app,"document.querySelector('#settings').click();"+
                "document.querySelector('#legacy').open=true;"+
                "const input=document.querySelector('#legacyFile');"+
                "const transfer=new DataTransfer();"+
                "const data={spools:[{id:12,material:'PLA',label_weight:750,weight_used:20}]};"+
                "transfer.items.add(new File([JSON.stringify(data)],'test.json',{type:'application/json'}));"+
                "input.files=transfer.files;input.dispatchEvent(new Event('change'))");
            waitUntil(app,"document.querySelector('#legacyReport b')?.textContent==='1'");
        }
    }

    @Test public void inventorySurvivesRecreation() throws Exception {
        try(ActivityScenario<MainActivity> app=ActivityScenario.launch(MainActivity.class)) {
            waitUntil(app,"!!document.querySelector('#add')?.onclick");
            evaluate(app,"document.querySelector('#add').click();"+
                "document.querySelector('dialog [name=name]').value='Android test';"+
                "document.querySelector('form .accent').click()");
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('Android test')");
            evaluate(app,"document.querySelector('#items button').click();"+
                "document.querySelector('dialog [name=title]').value='Pierwszy wydruk';"+
                "document.querySelector('form .accent').click()");
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('875 g')");
            app.recreate();
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('875 g')");
            evaluate(app,"document.querySelector('#batch').click();"+
                "document.querySelector('#reading').value='466.25';"+
                "document.querySelector('#confirmScale').click()");
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('466.25 g')");
            app.recreate();
            waitUntil(app,"document.querySelector('#items')?.innerText.includes('466.25 g')");
            evaluate(app,"document.querySelector('#log').click()");
            waitUntil(app,"document.querySelector('#jobs')?.innerText.includes('Pierwszy wydruk')");
        }
    }
}
