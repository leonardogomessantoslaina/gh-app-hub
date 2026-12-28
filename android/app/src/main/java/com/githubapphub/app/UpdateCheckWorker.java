package com.githubapphub.app;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;

import androidx.annotation.NonNull;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;
import androidx.work.Constraints;
import androidx.work.Data;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.ExistingWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.OneTimeWorkRequest;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;
import androidx.work.Worker;
import androidx.work.WorkerParameters;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Set;
import java.util.concurrent.TimeUnit;

/**
 * Verificação periódica em segundo plano de novos aplicativos com APK e novos releases
 * dos aplicativos salvos na Biblioteca ou baixados pelo usuário.
 */
public class UpdateCheckWorker extends Worker {

    public static final String PREFS_NAME = "hub_notify_prefs";
    public static final String KEY_ENABLED = "enabled";
    public static final String KEY_INTERVAL_MIN = "interval_min";
    public static final String KEY_ETAG = "etag";
    public static final String KEY_SEEDED = "seeded";
    public static final String KEY_KNOWN_APKS = "known_apk_fns";
    public static final String KEY_KNOWN_VERSIONS = "known_versions";
    public static final String KEY_FAVORITES = "favorites_json";
    public static final String KEY_DOWNLOADED = "downloaded_repos";
    public static final String KEY_LAST_CHECK = "last_check_at";
    public static final String KEY_LAST_RESULT = "last_result";
    public static final String KEY_PERM_ASKED = "notif_perm_asked";
    public static final String KEY_NOTIFIED_APP_CODE = "notified_app_code";

    public static final String CHANNEL_RELEASES = "hub_releases";
    public static final String CHANNEL_NEW_APPS = "hub_new_apps";

    public static final String WORK_NAME = "hub_update_check";
    public static final String INPUT_FORCE = "force";
    public static final int DEFAULT_INTERVAL_MIN = 60;

    private static final int NOTIF_ID_RELEASES = 1001;
    private static final int NOTIF_ID_NEW_APPS = 1002;
    private static final int NOTIF_ID_SELF_UPDATE = 1003;
    private static final int MAX_FEED_BYTES = 2 * 1024 * 1024;
    private static final String FEED_URL = MainActivity.HOME_URL + "data/feed.json";

    public UpdateCheckWorker(@NonNull Context context, @NonNull WorkerParameters params) {
        super(context, params);
    }

    public static SharedPreferences prefs(Context ctx) {
        return ctx.getApplicationContext().getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    public static boolean hasNotificationPermission(Context ctx) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            return true;
        }
        return ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS)
                == PackageManager.PERMISSION_GRANTED;
    }

    public static void ensureChannels(Context ctx) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;

        NotificationChannel releases = new NotificationChannel(
                CHANNEL_RELEASES,
                "Novos releases",
                NotificationManager.IMPORTANCE_DEFAULT
        );
        releases.setDescription("Avisos quando apps da sua Biblioteca ou já baixados recebem nova versão.");
        nm.createNotificationChannel(releases);

        NotificationChannel newApps = new NotificationChannel(
                CHANNEL_NEW_APPS,
                "Novos aplicativos",
                NotificationManager.IMPORTANCE_DEFAULT
        );
        newApps.setDescription("Avisos quando novos aplicativos com instalador APK chegam ao catálogo.");
        nm.createNotificationChannel(newApps);
    }

    public static void schedule(Context ctx, boolean replaceExisting) {
        SharedPreferences sp = prefs(ctx);
        boolean enabled = sp.getBoolean(KEY_ENABLED, true);
        int interval = clampInterval(sp.getInt(KEY_INTERVAL_MIN, DEFAULT_INTERVAL_MIN));
        WorkManager wm = WorkManager.getInstance(ctx.getApplicationContext());
        if (!enabled) {
            wm.cancelUniqueWork(WORK_NAME);
            return;
        }
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
        PeriodicWorkRequest req = new PeriodicWorkRequest.Builder(
                UpdateCheckWorker.class,
                interval,
                TimeUnit.MINUTES
        )
                .setConstraints(constraints)
                .build();
        wm.enqueueUniquePeriodicWork(
                WORK_NAME,
                replaceExisting ? ExistingPeriodicWorkPolicy.UPDATE : ExistingPeriodicWorkPolicy.KEEP,
                req
        );
    }

    public static void checkNow(Context ctx) {
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
        Data input = new Data.Builder().putBoolean(INPUT_FORCE, true).build();
        OneTimeWorkRequest req = new OneTimeWorkRequest.Builder(UpdateCheckWorker.class)
                .setConstraints(constraints)
                .setInputData(input)
                .build();
        WorkManager.getInstance(ctx.getApplicationContext()).enqueueUniqueWork(
                WORK_NAME + "_now",
                ExistingWorkPolicy.REPLACE,
                req
        );
    }

    public static int clampInterval(int minutes) {
        if (minutes < 15) return 15;
        if (minutes > 1440) return 1440;
        return minutes;
    }

    @NonNull
    @Override
    public Result doWork() {
        Context ctx = getApplicationContext();
        SharedPreferences sp = prefs(ctx);
        boolean force = getInputData().getBoolean(INPUT_FORCE, false);
        if (!force && !sp.getBoolean(KEY_ENABLED, true)) {
            return Result.success();
        }

        ensureChannels(ctx);

        HttpURLConnection conn = null;
        try {
            URL url = new URL(FEED_URL);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(15000);
            conn.setReadTimeout(20000);
            conn.setRequestProperty("User-Agent", "GitHubAppHub/1.4 Android");
            conn.setRequestProperty("Accept", "application/json");
            String prevEtag = sp.getString(KEY_ETAG, "");
            if (!force && prevEtag != null && !prevEtag.isEmpty()) {
                conn.setRequestProperty("If-None-Match", prevEtag);
            }

            int code = conn.getResponseCode();
            if (code == HttpURLConnection.HTTP_NOT_MODIFIED) {
                sp.edit()
                        .putLong(KEY_LAST_CHECK, System.currentTimeMillis())
                        .putString(KEY_LAST_RESULT, "Sem novas alterações no catálogo")
                        .apply();
                return Result.success();
            }
            if (code < 200 || code >= 300) {
                return Result.retry();
            }

            String newEtag = conn.getHeaderField("ETag");
            String body = readStream(conn.getInputStream());
            JSONObject feed = new JSONObject(body);

            checkSelfUpdate(ctx, sp, feed.optJSONObject("app_hub"));

            JSONArray apkApps = feed.optJSONArray("apk_apps");
            if (apkApps == null) apkApps = new JSONArray();
            JSONObject versions = feed.optJSONObject("versions");
            if (versions == null) versions = new JSONObject();
            Set<String> aiOnly = jsonArrayToSet(feed.optJSONArray("ai_only"));

            boolean seeded = sp.getBoolean(KEY_SEEDED, false);
            if (!seeded) {
                Set<String> seedApks = new HashSet<>();
                for (int i = 0; i < apkApps.length(); i++) {
                    JSONObject item = apkApps.optJSONObject(i);
                    if (item != null) {
                        String fn = item.optString("fn", "");
                        if (!fn.isEmpty()) seedApks.add(fn);
                    }
                }
                SharedPreferences.Editor ed = sp.edit();
                ed.putBoolean(KEY_SEEDED, true);
                ed.putString(KEY_KNOWN_APKS, setToJsonArray(seedApks).toString());
                ed.putString(KEY_KNOWN_VERSIONS, versions.toString());
                if (newEtag != null && !newEtag.isEmpty()) ed.putString(KEY_ETAG, newEtag);
                ed.putLong(KEY_LAST_CHECK, System.currentTimeMillis());
                ed.putString(KEY_LAST_RESULT, "Monitoramento ativo");
                ed.apply();
                return Result.success();
            }

            Set<String> knownApks = parseStringSet(sp.getString(KEY_KNOWN_APKS, "[]"));
            JSONObject knownVersions = parseJsonObject(sp.getString(KEY_KNOWN_VERSIONS, "{}"));
            Set<String> tracked = new HashSet<>();
            tracked.addAll(parseStringSet(sp.getString(KEY_FAVORITES, "[]")));
            tracked.addAll(parseStringSet(sp.getString(KEY_DOWNLOADED, "[]")));

            // 1) Novos releases de apps salvos na Biblioteca ou baixados
            List<UpdateItem> updatedList = new ArrayList<>();
            for (String fn : tracked) {
                String latestVer = versions.optString(fn, "").trim();
                String prevVer = knownVersions.optString(fn, "").trim();
                if (!latestVer.isEmpty() && !prevVer.isEmpty() && !latestVer.equals(prevVer)) {
                    String shortName = fn.contains("/") ? fn.substring(fn.lastIndexOf('/') + 1) : fn;
                    updatedList.add(new UpdateItem(fn, shortName, latestVer, aiOnly.contains(fn)));
                }
            }

            // 2) Novos apps com APK adicionados ao catálogo
            List<UpdateItem> newApkList = new ArrayList<>();
            for (int i = 0; i < apkApps.length(); i++) {
                JSONObject item = apkApps.optJSONObject(i);
                if (item == null) continue;
                String fn = item.optString("fn", "").trim();
                if (fn.isEmpty()) continue;
                if (!knownApks.contains(fn)) {
                    String name = item.optString("n", fn.contains("/") ? fn.substring(fn.lastIndexOf('/') + 1) : fn);
                    String ver = item.optString("v", "").trim();
                    newApkList.add(new UpdateItem(fn, name, ver, false));
                    knownApks.add(fn);
                }
            }

            // Mescla versões conhecidas para não notificar repetidamente
            Iterator<String> it = versions.keys();
            while (it.hasNext()) {
                String k = it.next();
                String v = versions.optString(k, "").trim();
                if (!v.isEmpty()) {
                    knownVersions.put(k, v);
                }
            }

            String summary;
            if (updatedList.isEmpty() && newApkList.isEmpty()) {
                summary = "Tudo em dia — nenhuma novidade agora";
            } else {
                List<String> parts = new ArrayList<>();
                if (!updatedList.isEmpty()) {
                    parts.add(updatedList.size() + (updatedList.size() == 1 ? " atualização" : " atualizações"));
                }
                if (!newApkList.isEmpty()) {
                    parts.add(newApkList.size() + (newApkList.size() == 1 ? " novo APK" : " novos APKs"));
                }
                summary = joinStrings(parts, " · ");
            }

            SharedPreferences.Editor ed = sp.edit();
            ed.putString(KEY_KNOWN_APKS, setToJsonArray(knownApks).toString());
            ed.putString(KEY_KNOWN_VERSIONS, knownVersions.toString());
            if (newEtag != null && !newEtag.isEmpty()) ed.putString(KEY_ETAG, newEtag);
            ed.putLong(KEY_LAST_CHECK, System.currentTimeMillis());
            ed.putString(KEY_LAST_RESULT, summary);
            ed.apply();

            if (hasNotificationPermission(ctx)) {
                if (!updatedList.isEmpty()) {
                    notifyReleases(ctx, updatedList);
                }
                if (!newApkList.isEmpty()) {
                    notifyNewApps(ctx, newApkList);
                }
            }
            return Result.success();
        } catch (Exception e) {
            return Result.retry();
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void checkSelfUpdate(Context ctx, SharedPreferences sp, JSONObject appHub) {
        if (appHub == null) return;
        int remoteCode = appHub.optInt("code", 0);
        if (remoteCode <= 0) return;
        long localCode = 0L;
        try {
            PackageInfo pi = ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0);
            localCode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P
                    ? pi.getLongVersionCode()
                    : pi.versionCode;
        } catch (Exception ignored) { }
        int notifiedCode = sp.getInt(KEY_NOTIFIED_APP_CODE, 0);
        if (localCode > 0 && remoteCode > localCode && remoteCode > notifiedCode) {
            sp.edit().putInt(KEY_NOTIFIED_APP_CODE, remoteCode).apply();
            if (hasNotificationPermission(ctx)) {
                String remoteVer = appHub.optString("version", "").trim();
                String title = remoteVer.isEmpty()
                        ? "Nova versão do GitHub App Hub disponível"
                        : "Atualização do App Hub disponível (v" + remoteVer + ")";
                String text = "Toque para abrir o App Hub e instalar a nova versão com 1 toque.";
                postNotification(ctx, CHANNEL_RELEASES, NOTIF_ID_SELF_UPDATE,
                        title, text, MainActivity.HOME_URL + "?update_app=1");
            }
        }
    }

    private void notifyReleases(Context ctx, List<UpdateItem> items) {
        String title;
        String text;
        String targetUrl;
        if (items.size() == 1) {
            UpdateItem one = items.get(0);
            title = "Nova versão de " + one.name;
            text = "Release " + one.version + " disponível — toque para ver e baixar";
            targetUrl = MainActivity.HOME_URL + (one.isAi ? "ia/app/" : "app/") + one.fullName + "/index.html";
        } else {
            title = items.size() + " apps atualizados na sua Biblioteca";
            List<String> names = new ArrayList<>();
            for (int i = 0; i < Math.min(3, items.size()); i++) {
                names.add(items.get(i).name + " (" + items.get(i).version + ")");
            }
            text = joinStrings(names, ", ") + (items.size() > 3 ? " e mais…" : "");
            targetUrl = MainActivity.HOME_URL + "?tab=library";
        }
        postNotification(ctx, CHANNEL_RELEASES, NOTIF_ID_RELEASES, title, text, targetUrl);
    }

    private void notifyNewApps(Context ctx, List<UpdateItem> items) {
        String title;
        String text;
        String targetUrl;
        if (items.size() == 1) {
            UpdateItem one = items.get(0);
            title = "Novo app com APK: " + one.name;
            text = one.version.isEmpty()
                    ? "Recém-chegado ao App Hub — toque para instalar"
                    : "Versão " + one.version + " pronta para baixar no Android";
            targetUrl = MainActivity.HOME_URL + "app/" + one.fullName + "/index.html";
        } else {
            title = items.size() + " novos apps com APK no catálogo";
            List<String> names = new ArrayList<>();
            for (int i = 0; i < Math.min(3, items.size()); i++) {
                names.add(items.get(i).name);
            }
            text = "Novidades: " + joinStrings(names, ", ") + (items.size() > 3 ? " e mais…" : "");
            targetUrl = MainActivity.HOME_URL + "?modo=apk&sort=new";
        }
        postNotification(ctx, CHANNEL_NEW_APPS, NOTIF_ID_NEW_APPS, title, text, targetUrl);
    }

    private void postNotification(Context ctx, String channelId, int notifId,
                                  String title, String text, String url) {
        Intent intent = new Intent(ctx, MainActivity.class);
        intent.setAction(Intent.ACTION_VIEW);
        intent.setData(Uri.parse(url));
        intent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);

        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            flags |= PendingIntent.FLAG_IMMUTABLE;
        }
        PendingIntent pi = PendingIntent.getActivity(ctx, notifId, intent, flags);

        NotificationCompat.Builder builder = new NotificationCompat.Builder(ctx, channelId)
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(text))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setAutoCancel(true)
                .setContentIntent(pi);

        try {
            NotificationManagerCompat.from(ctx).notify(notifId, builder.build());
        } catch (SecurityException ignored) { }
    }

    private static String readStream(InputStream in) throws Exception {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int total = 0;
        int n;
        while ((n = in.read(buf)) != -1) {
            total += n;
            if (total > MAX_FEED_BYTES) break;
            bos.write(buf, 0, n);
        }
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    private static Set<String> parseStringSet(String json) {
        Set<String> out = new HashSet<>();
        if (json == null || json.isEmpty()) return out;
        try {
            return jsonArrayToSet(new JSONArray(json));
        } catch (Exception ignored) {
            return out;
        }
    }

    private static Set<String> jsonArrayToSet(JSONArray arr) {
        Set<String> out = new HashSet<>();
        if (arr == null) return out;
        for (int i = 0; i < arr.length(); i++) {
            String s = arr.optString(i, "").trim();
            if (!s.isEmpty()) out.add(s);
        }
        return out;
    }

    private static JSONArray setToJsonArray(Set<String> set) {
        JSONArray arr = new JSONArray();
        for (String s : set) {
            arr.put(s);
        }
        return arr;
    }

    private static JSONObject parseJsonObject(String json) {
        if (json == null || json.isEmpty()) return new JSONObject();
        try {
            return new JSONObject(json);
        } catch (Exception ignored) {
            return new JSONObject();
        }
    }

    private static String joinStrings(List<String> list, String sep) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < list.size(); i++) {
            if (i > 0) sb.append(sep);
            sb.append(list.get(i));
        }
        return sb.toString();
    }

    private static final class UpdateItem {
        final String fullName;
        final String name;
        final String version;
        final boolean isAi;

        UpdateItem(String fullName, String name, String version, boolean isAi) {
            this.fullName = fullName;
            this.name = name;
            this.version = version;
            this.isAi = isAi;
        }
    }
}
