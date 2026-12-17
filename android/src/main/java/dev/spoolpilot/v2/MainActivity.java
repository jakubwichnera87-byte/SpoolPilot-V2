package dev.spoolpilot.v2;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.*;
import android.widget.Toast;
import com.chaquo.python.Python;
import java.io.*;
import java.util.Collections;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    private static final String HOME = "https://app.spoolpilot.invalid/";
    private WebView view;
    private PermissionRequest pendingCamera;
    private boolean askingCamera;

    private void resolveCamera(boolean allowed) {
        PermissionRequest request = pendingCamera;
        pendingCamera = null;
        if(request == null) return;
        if(allowed && !isFinishing() && HOME.equals(view.getUrl()))
            request.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
        else request.deny();
    }

    private String pending;
    private Uri model;
    private int generation;
    private boolean openedScanner;
    private final java.util.concurrent.ExecutorService parser =
        java.util.concurrent.Executors.newSingleThreadExecutor();
    private ValueCallback<Uri[]> images;
    private final java.util.concurrent.ExecutorService worker =
        java.util.concurrent.Executors.newSingleThreadExecutor();

    public final class Store {
        @JavascriptInterface
        public void chooseModel() {
            runOnUiThread(() -> startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"),13));
        }

        @JavascriptInterface
        public void inspectPlate(int plate,int layer) {
            runOnUiThread(() -> {
                Uri selected = model;
                if (selected == null || plate < -1 || plate > 999999) return;
                readModel(() -> getContentResolver().openInputStream(selected),plate,layer);
            });
        }

        @JavascriptInterface
        public String request(String action, String body, String epoch) {
            String db = new File(getFilesDir(),"inventory.sqlite").getAbsolutePath();
            return Python.getInstance().getModule("mobile").callAttr("request",db,action,body,epoch).toString();
        }

        @JavascriptInterface
        public String recover(String body,String epoch,String ticket) {
            String db = new File(getFilesDir(),"inventory.sqlite").getAbsolutePath();
            return Python.getInstance().getModule("mobile").callAttr("request",db,"/recover",body,epoch,ticket).toString();
        }

        @JavascriptInterface
        public String readings() {
            return Python.getInstance().getModule("mobile").callAttr("readings",new File(getFilesDir(),"inventory.sqlite").getAbsolutePath()).toString();
        }

        @JavascriptInterface
        public boolean monitoring() { return PrinterService.active(); }

        @JavascriptInterface
        public boolean outcomeSetting() { return PrinterService.enabled(MainActivity.this); }

        @JavascriptInterface
        public void outcomes(boolean enable) {
            runOnUiThread(() -> PrinterService.setEnabled(MainActivity.this,enable));
        }

        @JavascriptInterface
        public void background(boolean enable) {
            runOnUiThread(() -> {
                if(!enable) stopService(new Intent(MainActivity.this,PrinterService.class));
                else if(android.os.Build.VERSION.SDK_INT>=33 &&
                    checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=android.content.pm.PackageManager.PERMISSION_GRANTED)
                    requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},14);
                else startMonitoring();
            });
        }

        @JavascriptInterface
        public void printer(String body) {
            worker.execute(() -> {
                String db = new File(getFilesDir(),"inventory.sqlite").getAbsolutePath();
                String message;
                try {
                    message = Python.getInstance().getModule("mobile").callAttr("printer",db,body).toString();
                } catch (RuntimeException e) {
                    message = "Nie udało się uruchomić połączenia LAN.";
                }
                if(body.isEmpty()) stopService(new Intent(MainActivity.this,PrinterService.class));
                final String result = org.json.JSONObject.quote(message);
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing())
                        view.evaluateJavascript("window.printerResult("+result+")",null);
                });
            });
        }

        @JavascriptInterface
        public void files(String body) {
            parser.execute(() -> {
                String result = Python.getInstance().getModule("mobile").callAttr("files",body).toString();
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing())
                        view.evaluateJavascript("window.filesResult("+org.json.JSONObject.quote(result)+")",null);
                });
            });
        }

        @JavascriptInterface
        public void cloud(String body) {
            worker.execute(() -> {
                String value;
                try {
                    value = Python.getInstance().getModule("bambu").callAttr("request",body).toString();
                } catch (RuntimeException error) {
                    value = "{\"error\":\"Błąd modułu Bambu Cloud.\"}";
                }
                final String result = value;
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing())
                        view.evaluateJavascript("window.cloudResult("+org.json.JSONObject.quote(result)+")",null);
                });
            });
        }

        @JavascriptInterface
        public void remote(String action, String link) {
            worker.execute(() -> {
                String value = Python.getInstance().getModule("phone").callAttr("remote",
                        getFilesDir().getAbsolutePath(),action,link).toString();
                Widgets.fromPhone(getApplicationContext(),value);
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

    interface ModelInput {
        InputStream open() throws IOException;
    }

    void readModel(ModelInput source, int plate) { readModel(source,plate,1); }

    void readModel(ModelInput source, int plate,int layer) {
        final int request = ++generation;
        parser.execute(() -> {
            File temp = null;
            String answer;
            try {
                temp = File.createTempFile("plate-", ".tmp", getCacheDir());
                try (InputStream in = source.open(); OutputStream out = new FileOutputStream(temp)) {
                    if (in == null) throw new IOException();
                    byte[] buffer = new byte[65536];
                    int size = 0, n;
                    while ((n = in.read(buffer)) != -1) {
                        size += n;
                        if (size > 64*1024*1024 || Thread.currentThread().isInterrupted())
                            throw new IOException();
                        out.write(buffer,0,n);
                    }
                }
                answer = Python.getInstance().getModule("mobile").callAttr("read_model",
                        temp.getAbsolutePath(),plate,layer).toString();
            } catch (IOException | RuntimeException error) {
                answer = "{\"error\":\"Sprawdź plik i limit 64 MiB.\"}";
            } finally {
                if (temp != null) temp.delete();
            }
            final String result = answer;
            runOnUiThread(() -> {
                if (!isDestroyed() && !isFinishing() && generation == request)
                    view.evaluateJavascript("window.modelResult("+org.json.JSONObject.quote(result)+")",null);
            });
        });
    }

    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data) {
        super.onActivityResult(requestCode,resultCode,data);
        if (requestCode == 13) {
            Uri selected = resultCode == RESULT_OK && data != null ? data.getData() : null;
            if (selected != null && "content".equals(selected.getScheme())) {
                model = selected;
                view.evaluateJavascript("window.modelSelected()",null);
            }
            return;
        }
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

    private void startMonitoring() {
        try { startForegroundService(new Intent(this,PrinterService.class)); }
        catch(IllegalStateException | SecurityException ex) {
            Toast.makeText(this,"Nie można uruchomić monitorowania w tle.",Toast.LENGTH_LONG).show();
        }
    }

    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results) {
        super.onRequestPermissionsResult(code,permissions,results);
        if(code==15) {
            askingCamera=false;
            resolveCamera(results.length>0 && results[0]==android.content.pm.PackageManager.PERMISSION_GRANTED);
            return;
        }
        if(code!=14) return;
        if(results.length>0 && results[0]==android.content.pm.PackageManager.PERMISSION_GRANTED) startMonitoring();
        else Toast.makeText(this,"Włącz powiadomienia, aby korzystać z monitorowania w tle.",Toast.LENGTH_LONG).show();
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Widgets.startPython(this);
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
            @Override public void onPermissionRequest(PermissionRequest request) {
                String[] resources=request.getResources();
                if(askingCamera || !HOME.equals(request.getOrigin().toString()) ||
                        !HOME.equals(view.getUrl()) || resources.length!=1 ||
                        !PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resources[0])) {
                    request.deny();
                    return;
                }
                pendingCamera=request;
                if(checkSelfPermission(android.Manifest.permission.CAMERA)==android.content.pm.PackageManager.PERMISSION_GRANTED)
                    resolveCamera(true);
                else {
                    askingCamera=true;
                    requestPermissions(new String[]{android.Manifest.permission.CAMERA},15);
                }
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest request) {
                if(pendingCamera==request) pendingCamera=null;
            }
            @Override public boolean onShowFileChooser(WebView w, ValueCallback<Uri[]> result,
                                                        FileChooserParams params) {
                if (images != null) images.onReceiveValue(null);
                images = result;
                String mime = java.util.Arrays.asList(params.getAcceptTypes()).contains("application/json")
                        ? "application/json" : "image/*";
                if (java.util.Arrays.asList(params.getAcceptTypes()).contains("application/x-pem-file"))
                    mime="*/*";
                startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE).setType(mime),12);
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView w,String url) {
                if (!openedScanner && HOME.equals(url) && Widgets.SCAN.equals(getIntent().getAction())) {
                    openedScanner=true;
                    w.evaluateJavascript("document.querySelector('#stock').click();"+
                        "document.querySelector('#labels').open=true;"+
                        "document.querySelector('#labelPhoto').scrollIntoView();"+
                        "document.querySelector('#labelPhoto').focus()",null);
                }
            }
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r) {
                // Permit reload after a local restore, keeping external navigation blocked.
                return !r.isForMainFrame() || !HOME.equals(r.getUrl().toString());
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
        resolveCamera(false);
        worker.shutdownNow();
        parser.shutdownNow();
        view.removeJavascriptInterface("SpoolPilotMobile");
        view.destroy();
        super.onDestroy();
    }
}
