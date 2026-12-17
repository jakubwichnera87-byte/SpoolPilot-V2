package dev.spoolpilot.v2;

import android.app.*;
import android.content.Intent;
import android.os.IBinder;
import com.chaquo.python.Python;
import org.json.JSONObject;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/** Keep an existing in-memory LAN session visible while the app is in the background. */
public final class PrinterService extends Service {
    private static final String CHANNEL="printer_lan";
    private static final int NOTICE=488;
    private static volatile PrinterService current;
    private final ScheduledExecutorService updates=Executors.newSingleThreadScheduledExecutor();
    private String previous="";

    static boolean active() { return current!=null; }
    @Override public IBinder onBind(Intent intent) { return null; }

    private Notification notice(String status) {
        PendingIntent open=PendingIntent.getActivity(this,4,new Intent(this,MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this,CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setContentTitle("SpoolPilot · Bambu LAN").setContentText(status)
                .setOngoing(true).setOnlyAlertOnce(true).setContentIntent(open)
                .setVisibility(Notification.VISIBILITY_PRIVATE).build();
    }

    @Override public void onCreate() {
        super.onCreate();
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(CHANNEL,"Drukarka LAN",NotificationManager.IMPORTANCE_LOW));
        startForeground(NOTICE,notice("Monitorowanie w tle"));
        current=this;
        updates.scheduleWithFixedDelay(this::refresh,0,10,TimeUnit.SECONDS);
    }

    @Override public int onStartCommand(Intent intent,int flags,int startId) {
        // No stored credentials. A process restart requires an explicit connection.
        return START_NOT_STICKY;
    }

    private void refresh() {
        try {
            JSONObject report=new JSONObject(Python.getInstance().getModule("mobile").callAttr("widget").toString());
            if(current!=this) return;
            if("disabled".equals(report.optString("status"))) {
                stopSelf();
                return;
            }
            String text="Oczekiwanie na aktualny raport";
            if("receiving".equals(report.optString("status"))) {
                JSONObject v=report.getJSONObject("values");
                text=Widgets.phase(v.optString("state"));
                if(!v.isNull("mc_percent")) text+=" · "+v.optInt("mc_percent")+"%";
                if(!v.isNull("layer_num")) text+=" · warstwa "+v.optInt("layer_num");
            }
            synchronized(this) {
                if(current!=this) return;
                if(!text.equals(previous)) {
                    getSystemService(NotificationManager.class).notify(NOTICE,notice(text));
                    previous=text;
                }
                Widgets.fromLan(this,report);
            }
        } catch(Exception error) { stopSelf(); }
    }

    @Override public synchronized void onDestroy() {
        current=null;
        updates.shutdownNow();
        stopForeground(STOP_FOREGROUND_REMOVE);
        Widgets.fromLan(this,null);
        super.onDestroy();
    }
}
