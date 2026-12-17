package dev.spoolpilot.v2;

import android.app.*;
import android.content.Intent;
import android.content.Context;
import android.os.IBinder;
import com.chaquo.python.Python;
import org.json.JSONObject;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/** Keep an existing printer session visible while the app is in the background. */
public final class PrinterService extends Service {
    private static final String CHANNEL="printer_lan";
    private static final int NOTICE=488;
    private static final String RESULTS="printer_results";
    private static final int OUTCOME=489;

    static boolean enabled(Context context) {
        return context.getSharedPreferences("alerts",MODE_PRIVATE).getBoolean("outcomes",false);
    }

    static void setEnabled(Context context,boolean on) {
        context.getSharedPreferences("alerts",MODE_PRIVATE).edit().putBoolean("outcomes",on).apply();
        if(current!=null) configure(on);
        if(!on) context.getSystemService(NotificationManager.class).cancel(OUTCOME);
    }

    private static void configure(boolean on) {
        Python.getInstance().getModule("mobile").callAttr("configure_alerts",on);
    }

    private void notifyOutcome(JSONObject report) throws org.json.JSONException {
        JSONObject event=new JSONObject(Python.getInstance().getModule("mobile").callAttr("notification").toString());
        String state=event.optString("state");
        if(!enabled(this)||!("FINISH".equals(state)||"FAILED".equals(state))) return;
        NotificationManager nm=getSystemService(NotificationManager.class);
        if(!nm.areNotificationsEnabled()) return;
        PendingIntent open=PendingIntent.getActivity(this,5,new Intent(this,MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        String result="FINISH".equals(state)?"Wydruk zakończony":"Wydruk przerwany";
        JSONObject f=event.optJSONObject("forecast");
        if("FINISH".equals(state) && f!=null && f.optDouble("after",-1)>=0)
            result+=String.format(java.util.Locale.getDefault()," · %s ok. %.2f g wg planu PC",
                    f.optString("slot"),f.optDouble("after"));
        Notification n=new Notification.Builder(this,RESULTS)
            .setSmallIcon(android.R.drawable.stat_notify_more)
            .setContentTitle(report.optBoolean("cloud")?"SpoolPilot · Bambu Cloud":"SpoolPilot · Bambu LAN")
            .setContentText(result)
            .setAutoCancel(true).setContentIntent(open)
            .setVisibility(Notification.VISIBILITY_PRIVATE).build();
        nm.notify(OUTCOME,n);
    }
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
                .setContentTitle("SpoolPilot · Bambu").setContentText(status)
                .setOngoing(true).setOnlyAlertOnce(true).setContentIntent(open)
                .setVisibility(Notification.VISIBILITY_PRIVATE).build();
    }

    @Override public void onCreate() {
        super.onCreate();
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(CHANNEL,"Drukarka Bambu",NotificationManager.IMPORTANCE_LOW));
        manager.createNotificationChannel(new NotificationChannel(RESULTS,"Zakończenie wydruku",NotificationManager.IMPORTANCE_DEFAULT));
        startForeground(NOTICE,notice("Monitorowanie w tle"));
        configure(enabled(this));
        current=this;
        updates.scheduleWithFixedDelay(this::refresh,0,10,TimeUnit.SECONDS);
    }

    @Override public int onStartCommand(Intent intent,int flags,int startId) {
        // Even with an optional saved profile, reconnect only on request.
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
                boolean cooling=v.optBoolean("cooling");
                text=(report.optBoolean("cloud")?"Cloud · ":"LAN · ")+(cooling?"Chłodzenie":Widgets.phase(v.optString("state")));
                if(!cooling&&!v.isNull("mc_percent")) text+=" · "+v.optInt("mc_percent")+"%";
                if(!v.isNull("layer_num")) text+=" · warstwa "+v.optInt("layer_num");
            }
            synchronized(this) {
                if(current!=this) return;
                if(!text.equals(previous)) {
                    getSystemService(NotificationManager.class).notify(NOTICE,notice(text));
                    previous=text;
                }
                notifyOutcome(report);
                Widgets.fromLan(this,report);
            }
        } catch(Exception error) { stopSelf(); }
    }

    @Override public synchronized void onDestroy() {
        current=null;
        configure(false);
        updates.shutdownNow();
        stopForeground(STOP_FOREGROUND_REMOVE);
        Widgets.fromLan(this,null);
        super.onDestroy();
    }
}
