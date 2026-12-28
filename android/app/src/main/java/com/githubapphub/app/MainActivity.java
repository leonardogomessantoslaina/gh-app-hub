package com.githubapphub.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.DownloadManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.net.ConnectivityManager;
import android.net.NetworkInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * GitHub App Hub – Android wrapper.
 *
 * Opens the public catalogue (GitHub Pages) inside a WebView with:
 *  - responsive viewport & automatic WindowInsets adaptation (phones, tablets, cutouts, rotation)
 *  - offline cache (last catalogue available without internet)
 *  - pull-to-refresh & back navigation
 *  - deep link support for leonardogomessantoslaina.github.io/gh-app-hub
 *  - in-app APK download bar with progress, cancel, and automatic Android installer launch
 *  - periodic background notifications for new releases and new APK apps (WorkManager)
 *  - native Android share, notifications & APK install bridge (window.AndroidHub)
 */
public class MainActivity extends AppCompatActivity {

    /** Public site. Change this if you host the catalogue under another URL. */
    public static final String HOME_URL = "https://leonardogomessantoslaina.github.io/gh-app-hub/";
    private static final int REQ_NOTIFICATIONS = 2001;
    private static final Pattern CD_FILENAME = Pattern.compile("filename\\*?=(?:UTF-8''|\"?)([^\";\\r\\n]+)", Pattern.CASE_INSENSITIVE);
    private static final Pattern GITHUB_REPO_URL = Pattern.compile("^https?://github\\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?:/|$)", Pattern.CASE_INSENSITIVE);

    private WebView web;
    private SwipeRefreshLayout refresh;
    private ProgressBar progress;
    private LinearLayout offlineBar;
    private TextView offlineText;

    private LinearLayout downloadBar;
    private TextView downloadText;
    private TextView downloadCancel;
    private ProgressBar downloadProgress;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private long activeDownloadId = -1L;
    private File activeDownloadFile = null;
    private String activeDownloadName = "";
    private File pendingInstallFile = null;
    private boolean receiverRegistered = false;

    private final Runnable progressPoller = new Runnable() {
        @Override
        public void run() {
            if (activeDownloadId == -1L) return;
            updateDownloadProgress();
            if (activeDownloadId != -1L) {
                handler.postDelayed(this, 400L);
            }
        }
    };

    private final BroadcastReceiver downloadReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            long id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L);
            if (id != -1L && id == activeDownloadId) {
                finishActiveDownload(id);
            }
        }
    };

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        View root = findViewById(R.id.root);
        if (root != null) {
            ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
                Insets bars = insets.getInsets(
                        WindowInsetsCompat.Type.systemBars()
                                | WindowInsetsCompat.Type.displayCutout()
                                | WindowInsetsCompat.Type.ime()
                );
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }

        web = findViewById(R.id.web);
        refresh = findViewById(R.id.refresh);
        progress = findViewById(R.id.progress);
        offlineBar = findViewById(R.id.offline_bar);
        offlineText = findViewById(R.id.offline_text);

        downloadBar = findViewById(R.id.download_bar);
        downloadText = findViewById(R.id.download_text);
        downloadCancel = findViewById(R.id.download_cancel);
        downloadProgress = findViewById(R.id.download_progress);

        downloadCancel.setOnClickListener(v -> cancelActiveDownload());

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setLayoutAlgorithm(WebSettings.LayoutAlgorithm.TEXT_AUTOSIZING);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        s.setUserAgentString(s.getUserAgentString() + " GitHubAppHub/1.4 Android");

        web.addJavascriptInterface(new HubBridge(), "AndroidHub");

        CookieManager.getInstance().setAcceptCookie(true);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        }

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String host = uri.getHost() == null ? "" : uri.getHost();
                String path = uri.getPath() == null ? "" : uri.getPath();
                // qualquer .apk (do App Hub ou do programa na página de detalhes): baixa e abre o instalador
                if (path.toLowerCase(Locale.ROOT).endsWith(".apk")) {
                    downloadApk(uri.toString(), uri.getLastPathSegment());
                    return true;
                }
                // keep the hub (and its subpaths) inside the app; everything else -> browser
                if (host.endsWith("github.io") || host.endsWith("leonardogomessantoslaina.github.io")
                        || host.endsWith("trycloudflare.com")) {
                    return false;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (Exception ignored) { }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                progress.setVisibility(View.VISIBLE);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progress.setVisibility(View.GONE);
                refresh.setRefreshing(false);
                updateOfflineBar();
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    updateOfflineBar();
                }
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                progress.setProgress(newProgress);
            }
        });

        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                if (isApkDownload(url, contentDisposition, mimetype)) {
                    downloadApk(url, extractFilename(url, contentDisposition));
                    return;
                }
                try {
                    DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                    req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    if (mimetype != null && !mimetype.isEmpty()) {
                        req.setMimeType(mimetype);
                    }
                    String file = extractFilename(url, contentDisposition);
                    req.setTitle(file == null || file.isEmpty() ? "Download" : file);
                    req.setDescription("Baixando arquivo…");
                    DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
                    dm.enqueue(req);
                    toast("Download iniciado — acompanhe na notificação");
                } catch (Exception e) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                    } catch (Exception ignored) { }
                }
            }
        });

        refresh.setOnRefreshListener(() -> web.reload());

        ContextCompat.registerReceiver(
                this,
                downloadReceiver,
                new IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE),
                ContextCompat.RECEIVER_EXPORTED
        );
        receiverRegistered = true;

        UpdateCheckWorker.ensureChannels(this);
        UpdateCheckWorker.schedule(this, false);
        maybeRequestNotificationPermission(false);

        String initialUrl = resolveStartUrl(getIntent());
        web.loadUrl(initialUrl);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        String url = resolveStartUrl(intent);
        if (web != null && url != null && !url.isEmpty()) {
            web.loadUrl(url);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (pendingInstallFile != null && pendingInstallFile.exists()) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O
                    || getPackageManager().canRequestPackageInstalls()) {
                File f = pendingInstallFile;
                pendingInstallFile = null;
                launchApkInstaller(f);
            }
        }
    }

    private String resolveStartUrl(Intent intent) {
        if (intent != null && Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData() != null) {
            Uri data = intent.getData();
            String host = data.getHost() == null ? "" : data.getHost();
            if (host.endsWith("leonardogomessantoslaina.github.io")) {
                return data.toString();
            }
        }
        return HOME_URL;
    }

    private boolean isApkDownload(String url, String contentDisposition, String mimetype) {
        if ("application/vnd.android.package-archive".equalsIgnoreCase(mimetype)) {
            return true;
        }
        if (contentDisposition != null && contentDisposition.toLowerCase(Locale.ROOT).contains(".apk")) {
            return true;
        }
        if (url != null) {
            try {
                String path = Uri.parse(url).getPath();
                if (path != null && path.toLowerCase(Locale.ROOT).endsWith(".apk")) {
                    return true;
                }
            } catch (Exception ignored) { }
            if (url.toLowerCase(Locale.ROOT).contains(".apk?")) {
                return true;
            }
        }
        return false;
    }

    private String extractFilename(String url, String contentDisposition) {
        if (contentDisposition != null) {
            Matcher m = CD_FILENAME.matcher(contentDisposition);
            if (m.find()) {
                String found = m.group(1);
                if (found != null && !found.trim().isEmpty()) {
                    return Uri.decode(found.trim().replace("\"", ""));
                }
            }
        }
        if (url != null) {
            try {
                String seg = Uri.parse(url).getLastPathSegment();
                if (seg != null && !seg.trim().isEmpty()) {
                    return seg.trim();
                }
            } catch (Exception ignored) { }
        }
        return "app-hub.apk";
    }

    /** Baixa um .apk em armazenamento privado do app, exibe progresso e abre o instalador ao concluir. */
    private void downloadApk(String url, String suggestedName) {
        try {
            cancelActiveDownload();
            recordDownloadedRepo(url);
            String raw = (suggestedName != null && !suggestedName.trim().isEmpty())
                    ? suggestedName
                    : Uri.parse(url).getLastPathSegment();
            String safeName = sanitizeFilename(raw);
            File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            if (dir == null) {
                throw new IllegalStateException("External downloads dir unavailable");
            }
            if (!dir.exists()) {
                dir.mkdirs();
            }
            File target = new File(dir, safeName);
            if (target.exists()) {
                target.delete();
            }

            DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
            req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            req.setMimeType("application/vnd.android.package-archive");
            req.setTitle(safeName);
            req.setDescription("Baixando " + safeName + "…");
            req.setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, safeName);

            DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
            long id = dm.enqueue(req);
            activeDownloadId = id;
            activeDownloadFile = target;
            activeDownloadName = safeName;

            downloadBar.setVisibility(View.VISIBLE);
            downloadText.setText("Baixando " + safeName + "…");
            downloadProgress.setIndeterminate(true);
            handler.removeCallbacks(progressPoller);
            handler.postDelayed(progressPoller, 350L);
            toast("Download iniciado — o instalador abrirá automaticamente ao concluir");
        } catch (Exception e) {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (Exception ignored) { }
        }
    }

    private void recordDownloadedRepo(String url) {
        if (url == null) return;
        Matcher m = GITHUB_REPO_URL.matcher(url.trim());
        if (!m.find()) return;
        String fullName = m.group(1);
        if (fullName == null || fullName.isEmpty()) return;
        try {
            SharedPreferences sp = UpdateCheckWorker.prefs(this);
            JSONArray cur = new JSONArray(sp.getString(UpdateCheckWorker.KEY_DOWNLOADED, "[]"));
            Set<String> set = new HashSet<>();
            for (int i = 0; i < cur.length(); i++) {
                String s = cur.optString(i, "").trim();
                if (!s.isEmpty()) set.add(s);
            }
            if (set.add(fullName)) {
                JSONArray next = new JSONArray();
                for (String s : set) next.put(s);
                sp.edit().putString(UpdateCheckWorker.KEY_DOWNLOADED, next.toString()).apply();
            }
        } catch (Exception ignored) { }
    }

    private void maybeRequestNotificationPermission(boolean userTriggered) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return;
        if (UpdateCheckWorker.hasNotificationPermission(this)) return;
        SharedPreferences sp = UpdateCheckWorker.prefs(this);
        if (!userTriggered) {
            if (!sp.getBoolean(UpdateCheckWorker.KEY_ENABLED, true)) return;
            if (sp.getBoolean(UpdateCheckWorker.KEY_PERM_ASKED, false)) return;
            sp.edit().putBoolean(UpdateCheckWorker.KEY_PERM_ASKED, true).apply();
            ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
            return;
        }
        boolean askedBefore = sp.getBoolean(UpdateCheckWorker.KEY_PERM_ASKED, false);
        if (askedBefore && !ActivityCompat.shouldShowRequestPermissionRationale(this, Manifest.permission.POST_NOTIFICATIONS)) {
            try {
                Intent intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                intent.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
                startActivity(intent);
                return;
            } catch (Exception ignored) { }
        }
        sp.edit().putBoolean(UpdateCheckWorker.KEY_PERM_ASKED, true).apply();
        ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
    }

    private String buildNotifySettingsJson() {
        try {
            SharedPreferences sp = UpdateCheckWorker.prefs(this);
            Set<String> tracked = new HashSet<>();
            try {
                JSONArray favs = new JSONArray(sp.getString(UpdateCheckWorker.KEY_FAVORITES, "[]"));
                for (int i = 0; i < favs.length(); i++) {
                    String s = favs.optString(i, "").trim();
                    if (!s.isEmpty()) tracked.add(s);
                }
            } catch (Exception ignored) { }
            try {
                JSONArray dls = new JSONArray(sp.getString(UpdateCheckWorker.KEY_DOWNLOADED, "[]"));
                for (int i = 0; i < dls.length(); i++) {
                    String s = dls.optString(i, "").trim();
                    if (!s.isEmpty()) tracked.add(s);
                }
            } catch (Exception ignored) { }

            JSONObject obj = new JSONObject();
            obj.put("enabled", sp.getBoolean(UpdateCheckWorker.KEY_ENABLED, true));
            obj.put("intervalMin", sp.getInt(UpdateCheckWorker.KEY_INTERVAL_MIN, UpdateCheckWorker.DEFAULT_INTERVAL_MIN));
            obj.put("permissionGranted", UpdateCheckWorker.hasNotificationPermission(this));
            obj.put("lastCheckAt", sp.getLong(UpdateCheckWorker.KEY_LAST_CHECK, 0L));
            obj.put("lastResult", sp.getString(UpdateCheckWorker.KEY_LAST_RESULT, ""));
            obj.put("trackedCount", tracked.size());
            return obj.toString();
        } catch (Exception e) {
            return "{\"enabled\":true,\"intervalMin\":60,\"permissionGranted\":true,\"lastCheckAt\":0,\"lastResult\":\"\",\"trackedCount\":0}";
        }
    }

    private String sanitizeFilename(String raw) {
        String name = (raw == null || raw.trim().isEmpty()) ? "app-hub.apk" : raw.trim();
        name = name.replaceAll("[^A-Za-z0-9._-]", "_");
        if (!name.toLowerCase(Locale.ROOT).endsWith(".apk")) {
            name = name + ".apk";
        }
        return name;
    }

    private void updateDownloadProgress() {
        long id = activeDownloadId;
        if (id == -1L) return;
        DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
        if (dm == null) return;
        try (Cursor c = dm.query(new DownloadManager.Query().setFilterById(id))) {
            if (c == null || !c.moveToFirst()) return;
            int status = c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
            if (status == DownloadManager.STATUS_SUCCESSFUL || status == DownloadManager.STATUS_FAILED) {
                finishActiveDownload(id);
                return;
            }
            long downloaded = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR));
            long total = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_TOTAL_SIZE_BYTES));
            if (total > 0) {
                int pct = (int) Math.min(100L, (downloaded * 100L) / total);
                downloadProgress.setIndeterminate(false);
                downloadProgress.setProgress(pct);
                downloadText.setText("Baixando " + activeDownloadName + " (" + pct + "%)");
            } else {
                downloadProgress.setIndeterminate(true);
            }
        } catch (Exception ignored) { }
    }

    private void finishActiveDownload(long id) {
        handler.removeCallbacks(progressPoller);
        File downloadedFile = activeDownloadFile;
        String fileName = activeDownloadName;
        activeDownloadId = -1L;
        activeDownloadFile = null;
        downloadBar.setVisibility(View.GONE);

        DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
        int status = DownloadManager.STATUS_FAILED;
        if (dm != null) {
            try (Cursor c = dm.query(new DownloadManager.Query().setFilterById(id))) {
                if (c != null && c.moveToFirst()) {
                    status = c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
                }
            } catch (Exception ignored) { }
        }

        if (status != DownloadManager.STATUS_SUCCESSFUL || downloadedFile == null || !downloadedFile.exists()) {
            toast("Não foi possível concluir o download de " + fileName);
            return;
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !getPackageManager().canRequestPackageInstalls()) {
            pendingInstallFile = downloadedFile;
            toast("Ative 'Permitir desta fonte' e volte para instalar " + fileName);
            try {
                Intent perm = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + getPackageName()));
                startActivity(perm);
                return;
            } catch (Exception ignored) { }
        }
        launchApkInstaller(downloadedFile);
    }

    private void launchApkInstaller(File apkFile) {
        try {
            Uri contentUri = FileProvider.getUriForFile(
                    this,
                    getPackageName() + ".fileprovider",
                    apkFile
            );
            Intent install = new Intent(Intent.ACTION_VIEW);
            install.setDataAndType(contentUri, "application/vnd.android.package-archive");
            install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(install);
        } catch (Exception e) {
            toast("APK baixado — abra na notificação para instalar");
        }
    }

    private void cancelActiveDownload() {
        handler.removeCallbacks(progressPoller);
        if (activeDownloadId != -1L) {
            try {
                DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
                if (dm != null) dm.remove(activeDownloadId);
            } catch (Exception ignored) { }
            activeDownloadId = -1L;
            activeDownloadFile = null;
            downloadBar.setVisibility(View.GONE);
            toast("Download cancelado");
        }
    }

    /** Ponte JS para compartilhamento, notificações e instalação nativa de APKs no Android (window.AndroidHub). */
    public class HubBridge {
        @JavascriptInterface
        public void installApk(final String url, final String filename) {
            if (url == null || !(url.startsWith("https://") || url.startsWith("http://"))) {
                return;
            }
            runOnUiThread(() -> downloadApk(url, filename));
        }

        @JavascriptInterface
        public void share(final String title, final String text, final String url) {
            runOnUiThread(() -> {
                try {
                    StringBuilder body = new StringBuilder();
                    if (text != null && !text.trim().isEmpty()) {
                        body.append(text.trim()).append("\n");
                    }
                    if (url != null && (url.startsWith("https://") || url.startsWith("http://"))) {
                        body.append(url);
                    }
                    Intent send = new Intent(Intent.ACTION_SEND);
                    send.setType("text/plain");
                    if (title != null && !title.trim().isEmpty()) {
                        send.putExtra(Intent.EXTRA_SUBJECT, title.trim());
                    }
                    send.putExtra(Intent.EXTRA_TEXT, body.toString().trim());
                    startActivity(Intent.createChooser(send, "Compartilhar aplicativo"));
                } catch (Exception ignored) { }
            });
        }

        @JavascriptInterface
        public void syncFavorites(final String jsonArray) {
            if (jsonArray == null) return;
            try {
                JSONArray raw = new JSONArray(jsonArray);
                JSONArray clean = new JSONArray();
                for (int i = 0; i < raw.length(); i++) {
                    String fn = raw.optString(i, "").trim();
                    if (!fn.isEmpty() && fn.contains("/") && fn.length() <= 160) {
                        clean.put(fn);
                    }
                }
                UpdateCheckWorker.prefs(MainActivity.this)
                        .edit()
                        .putString(UpdateCheckWorker.KEY_FAVORITES, clean.toString())
                        .apply();
            } catch (Exception ignored) { }
        }

        @JavascriptInterface
        public String getNotifySettings() {
            return buildNotifySettingsJson();
        }

        @JavascriptInterface
        public String setNotifySettings(final boolean enabled, final int intervalMin) {
            int clamped = UpdateCheckWorker.clampInterval(intervalMin);
            UpdateCheckWorker.prefs(MainActivity.this)
                    .edit()
                    .putBoolean(UpdateCheckWorker.KEY_ENABLED, enabled)
                    .putInt(UpdateCheckWorker.KEY_INTERVAL_MIN, clamped)
                    .apply();
            UpdateCheckWorker.schedule(MainActivity.this, true);
            if (enabled) {
                runOnUiThread(() -> maybeRequestNotificationPermission(true));
            }
            return buildNotifySettingsJson();
        }

        @JavascriptInterface
        public void checkUpdatesNow() {
            UpdateCheckWorker.checkNow(MainActivity.this);
            runOnUiThread(() -> toast("Verificando novidades em segundo plano…"));
        }

        @JavascriptInterface
        public void requestNotificationPermission() {
            runOnUiThread(() -> maybeRequestNotificationPermission(true));
        }

        @JavascriptInterface
        public String getAppVersionInfo() {
            try {
                PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
                long code = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P
                        ? pi.getLongVersionCode()
                        : pi.versionCode;
                JSONObject obj = new JSONObject();
                obj.put("version", pi.versionName == null ? "" : pi.versionName);
                obj.put("code", code);
                return obj.toString();
            } catch (Exception e) {
                return "{\"version\":\"\",\"code\":0}";
            }
        }
    }

    private void toast(String msg) {
        try {
            Toast.makeText(this, msg, Toast.LENGTH_LONG).show();
        } catch (Exception ignored) { }
    }

    private boolean isOnline() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            NetworkInfo ni = cm.getActiveNetworkInfo();
            return ni != null && ni.isConnected();
        } catch (Exception e) {
            return true;
        }
    }

    private void updateOfflineBar() {
        boolean online = isOnline();
        offlineBar.setVisibility(online ? View.GONE : View.VISIBLE);
        offlineText.setText(online ? "" : "Sem conexão — mostrando o último catálogo em cache");
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null && web.canGoBack()) {
            web.goBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(progressPoller);
        if (receiverRegistered) {
            try {
                unregisterReceiver(downloadReceiver);
            } catch (Exception ignored) { }
            receiverRegistered = false;
        }
        if (web != null) {
            web.destroy();
        }
        super.onDestroy();
    }
}
