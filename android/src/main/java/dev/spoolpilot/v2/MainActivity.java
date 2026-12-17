package dev.spoolpilot.v2;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.*;
import android.widget.Toast;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.*;
import java.util.Collections;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    private static final String HOME = "https://app.spoolpilot.invalid/";
    private WebView view;
    private String pending;
    private ValueCallback<Uri[]> images;
    private final java.util.concurrent.ExecutorService worker =
        java.util.concurrent.Executors.newSingleThreadExecutor();

    public final class Store {
        @JavascriptInterface
        public String request(String action, String body) {
            String db = new File(getFilesDir(),"inventory.sqlite").getAbsolutePath();
            return Python.getInstance().getModule("mobile").callAttr("request",db,action,body).toString();
        }

        @JavascriptInterface
        public void remote(String action, String link) {
            worker.execute(() -> {
                String value = Python.getInstance().getModule("phone").callAttr("remote",
                        getFilesDir().getAbsolutePath(),action,link).toString();
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing()) {
                        view.evaluateJavascript("window.pairResult(" + org.json.JSONObject.quote(value) + ")",null);
                    }
                });
            });
        }

        @JavascriptInterface
        public void saveCsv(String text) {
            saveDocument(text,"text/csv","wydruki.csv");
        }

        @JavascriptInterface
        public void saveBackup(String text) {
            saveDocument(text,"application/json","SpoolPilot-V2.json");
        }

        @JavascriptInterface
        public void saveLabels(String text) {
            saveDocument(text,"text/html","SpoolPilot-etykiety.html");
        }

        private void saveDocument(String text,String mime,String filename) {
            runOnUiThread(() -> {
                if (pending != null) return;
                pending = text;
                startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE).setType(mime)
                        .putExtra(Intent.EXTRA_TITLE,filename), 11);
            });
        }
    }

    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data) {
        super.onActivityResult(requestCode,resultCode,data);
        if (requestCode == 12 && images != null) {
            Uri selected = resultCode == RESULT_OK && data != null ? data.getData() : null;
            images.onReceiveValue(selected != null && "content".equals(selected.getScheme())
                    ? new Uri[]{selected} : null);
            images = null;
            return;
        }
        if (requestCode != 11) return;
        String text = pending;
        pending = null;
        if (resultCode != RESULT_OK || data == null || text == null) return;
        Uri uri = data.getData();
        if (uri == null || !"content".equals(uri.getScheme())) return;
        try (OutputStream out = getContentResolver().openOutputStream(uri,"wt")) {
            if (out == null) throw new IOException();
            out.write(text.getBytes(StandardCharsets.UTF_8));
            Toast.makeText(this,"Zapisano plik",Toast.LENGTH_SHORT).show();
        } catch (IOException | SecurityException ex) {
            Toast.makeText(this,"Błąd zapisu pliku",Toast.LENGTH_LONG).show();
        }
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
        view = new WebView(this);
        view.setOnApplyWindowInsetsListener((v,insets) -> {
            v.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),
                         insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
            return insets;
        });
        setContentView(view);
        WebSettings settings = view.getSettings();
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setJavaScriptEnabled(true);
        view.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView w, ValueCallback<Uri[]> result,
                                                        FileChooserParams params) {
                if (images != null) images.onReceiveValue(null);
                images = result;
                String mime = java.util.Arrays.asList(params.getAcceptTypes()).contains("application/json")
                        ? "application/json" : "image/*";
                startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE).setType(mime),12);
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r) {
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r) {
                String url = r.getUrl().toString();
                if (url.startsWith(HOME)) {
                    String name = url.equals(HOME) ? "index.html" : url.substring(HOME.length());
                    if (name.matches("[a-z]+\\.(html|css|m?js)")) {
                        String mime = name.endsWith(".html") ? "text/html" :
                            name.endsWith(".css") ? "text/css" : "text/javascript";
                        try {
                            return new WebResourceResponse(mime,"UTF-8",200,"OK",
                                Collections.singletonMap("Content-Security-Policy",
                                "default-src 'self'; connect-src 'none'; frame-src 'none'; base-uri 'none'"),
                                getAssets().open(name));
                        } catch (IOException ignored) {}
                    }
                }
                return new WebResourceResponse("text/plain","UTF-8",403,"Denied",
                    Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
            }
        });
        view.addJavascriptInterface(new Store(),"SpoolPilotMobile");
        view.loadUrl(HOME);
    }

    @Override protected void onDestroy() {
        if (images != null) images.onReceiveValue(null);
        worker.shutdownNow();
        view.removeJavascriptInterface("SpoolPilotMobile");
        view.destroy();
        super.onDestroy();
    }
}
