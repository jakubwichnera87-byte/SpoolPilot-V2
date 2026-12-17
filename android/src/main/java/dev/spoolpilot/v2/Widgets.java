package dev.spoolpilot.v2;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.view.View;
import android.widget.RemoteViews;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONObject;

public class Widgets extends AppWidgetProvider {
    public static final class Printer extends Widgets {}
    public static final class Compact extends Widgets {}
    public static final class Line extends Widgets {}
    public static final class Feeds extends Widgets {}
    static final String SCAN="dev.spoolpilot.v2.SCAN";
    private static final String REFRESH="dev.spoolpilot.v2.REFRESH";
    private static final Class<?>[] TYPES={Printer.class,Compact.class,Line.class,Feeds.class};
    private static final AtomicInteger generation=new AtomicInteger();
    private static final int FLAGS=PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT;

    static synchronized void startPython(Context context) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(context.getApplicationContext()));
    }

    static String phase(String value) {
        switch(value) {
            case "RUNNING": return "Drukowanie";
            case "FINISH": return "Ukończono";
            case "FAILED": return "Błąd";
            case "PAUSE": return "Pauza";
            case "PREPARE": return "Przygotowanie";
            case "IDLE": return "Gotowa";
            default: return "SpoolPilot";
        }
    }

    private static String feeds(JSONObject values) {
        String active=values.optString("active","");
        String bank=active.matches("[A-D][1-4]")?active.substring(0,1):"A";
        JSONObject slots=values.optJSONObject("slots");
        StringBuilder text=new StringBuilder();
        for(int i=1;i<=4;i++) {
            String id=bank+i;
            JSONObject item=slots==null?null:slots.optJSONObject(id);
            if(i>1) text.append(i==3?"\n":"    ");
            text.append(id.equals(active)?"● ":"").append(id).append(" ");
            if(item==null) text.append("—");
            else {
                text.append(item.optString("material","—"));
                if(!item.isNull("remain")) text.append(" ").append(item.optInt("remain")).append("%");
            }
        }
        JSONObject selected=slots==null?null:slots.optJSONObject(active);
        if(selected!=null && !selected.isNull("colorName")) {
            text.append("\n").append(active).append(" · ");
            if(!selected.isNull("variant")) text.append(selected.optString("variant")).append(" · ");
            if(!selected.optBoolean("exactColor")) text.append("≈ ");
            text.append(selected.optString("colorName"));
        }
        return text.toString();
    }

    static RemoteViews render(Context c,Class<?> type,JSONObject report) {
        RemoteViews ui=new RemoteViews(c.getPackageName(),R.layout.dashboard);
        boolean printer=type==Printer.class, line=type==Line.class, ams=type==Feeds.class;
        JSONObject v=report==null?null:report.optJSONObject("values");
        boolean ok=v!=null && "receiving".equals(report.optString("status"));
        long time=report==null?0:report.optLong("time",0);
        String stamp=time==0?"":new SimpleDateFormat("dd.MM HH:mm",Locale.getDefault()).format(new Date(time));
        String title=report==null?"Sparuj drukarkę":"Brak odczytu";
        String detail=report==null?"Włącz udostępnianie stanu drukarki na serwerze.":"Sprawdź połączenie z serwerem i drukarką.";
        int percent=ok?v.optInt("mc_percent",-1):-1;
        if(ok) {
            boolean cooling="RUNNING".equals(v.optString("state")) && v.optBoolean("cooling");
            if(cooling) percent=-1;
            String active=v.optString("active","");
            title=ams?"AMS · "+(active.isEmpty()?"Podajniki":active):cooling?"Chłodzenie":phase(v.optString("state"))+
                    (percent<0?"":" · "+percent+"%");
            detail="Warstwa "+v.optString("layer_num","—")+"/"+v.optString("total_layer_num","—");
            if(!cooling && "RUNNING".equals(v.optString("state")) && !v.isNull("mc_remaining_time")) {
                int minutes=v.optInt("mc_remaining_time");
                detail+=" · "+(minutes==0?"<1":minutes)+" min";
                long eta=report.optLong("etaMs",0);
                if(printer && eta>time) detail+=" · ok. "+
                        new SimpleDateFormat("dd.MM HH:mm",Locale.getDefault()).format(new Date(eta));
            }
            if(printer) detail+="\nDysza "+v.optString("nozzle_temper","—")+" °C · Stół "+
                    v.optString("bed_temper","—")+" °C"+(active.isEmpty()?"":" · "+active);
            JSONObject plan=v.optJSONObject("platePlan");
            if(plan==null) plan=v.optJSONObject("cloudPlan");
            JSONObject forecast=v.optJSONObject("forecast");
            if(printer && forecast!=null && !forecast.isNull("after")) {
                double left=forecast.optDouble("after");
                detail+=String.format(Locale.getDefault(),left<0?"\nBrakuje ok. %.2f g":"\nPo wydruku ok. %.2f g",Math.abs(left));
            } else if(printer && plan!=null && plan.optDouble("grams",0)>0)
                detail+=String.format(Locale.getDefault(),"\nPlan płyty · %.2f g",plan.optDouble("grams"));
            if(ams) detail=feeds(v);
        }
        if(report!=null && report.optBoolean("lan")) {
            title="LAN · "+title;
            if(!ok) detail="Sprawdź połączenie z drukarką w aplikacji.";
        }
        if(report!=null && report.optBoolean("cloud")) title="Cloud · "+title;
        ui.setTextViewText(R.id.headline,title);
        ui.setTextViewText(R.id.time,stamp);
        ui.setTextViewText(R.id.detail,detail);
        ui.setViewVisibility(R.id.detail,line?View.GONE:View.VISIBLE);
        ui.setViewVisibility(R.id.scan,printer?View.VISIBLE:View.GONE);
        ui.setViewVisibility(R.id.progress,!line&&!ams&&percent>=0?View.VISIBLE:View.GONE);
        ui.setProgressBar(R.id.progress,100,Math.max(0,percent),false);
        ui.setOnClickPendingIntent(R.id.dashboard,PendingIntent.getActivity(c,0,new Intent(c,MainActivity.class),FLAGS));
        ui.setOnClickPendingIntent(R.id.scan,PendingIntent.getActivity(c,1,new Intent(c,MainActivity.class).setAction(SCAN),FLAGS));
        ui.setOnClickPendingIntent(R.id.reload,PendingIntent.getBroadcast(c,2,new Intent(c,type).setAction(REFRESH),FLAGS));
        return ui;
    }

    private static synchronized void publish(Context context,int ticket,JSONObject data) {
        if(ticket!=generation.get()) return;
        AppWidgetManager manager=AppWidgetManager.getInstance(context);
        for(Class<?> type:TYPES) {
            int[] ids=manager.getAppWidgetIds(new ComponentName(context,type));
            if(ids.length>0) manager.updateAppWidget(ids,render(context,type,data));
        }
    }

    static void fromLan(Context context,JSONObject data) {
        publish(context,generation.incrementAndGet(),data);
    }

    static void fromPhone(Context context,String value) {
        if(PrinterService.active()) return;
        try {
            JSONObject data=new JSONObject(value);
            if(!data.optBoolean("cached")) publish(context,generation.incrementAndGet(),data.optJSONObject("printer"));
        } catch(org.json.JSONException ignored) {}
    }

    @Override public void onReceive(Context context,Intent intent) {
        if(!REFRESH.equals(intent.getAction())&&!AppWidgetManager.ACTION_APPWIDGET_UPDATE.equals(intent.getAction())) {
            super.onReceive(context,intent);
            return;
        }
        PendingResult result=goAsync();
        int ticket=generation.incrementAndGet();
        Context app=context.getApplicationContext();
        new Thread(()->{
            JSONObject report=null;
            try {
                startPython(app);
                String raw=PrinterService.active()?
                        Python.getInstance().getModule("mobile").callAttr("widget").toString():
                        Python.getInstance().getModule("phone").callAttr("widget",
                        app.getFilesDir().getAbsolutePath()).toString();
                if(!"null".equals(raw)) report=new JSONObject(raw);
            } catch(Exception ignored) {
                report=new JSONObject();
            }
            try { publish(app,ticket,report); }
            finally { result.finish(); }
        },"spoolpilot-widget").start();
    }
}
