package com.githubapphub.app;

import android.annotation.SuppressLint;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.ConnectivityManager;
import android.net.NetworkInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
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
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

/**
 * GitHub App Hub – Android wrapper.
 *
 * Opens the public catalogue (GitHub Pages) inside a WebView with:
 *  - offline cache (last catalogue available without internet)
 *  - pull-to-refresh
 *  - back button navigation inside the site
 *  - external links (GitHub) opened in the browser
 *  - APK/other downloads handled by Android
 */
public class MainActivity extends AppCompatActivity {

    /** Public site. Change this if you host the catalogue under another URL. */
    public static final String HOME_URL = "https://leonardogomessantoslaina.github.io/gh-app-hub/";

    private WebView web;
    private SwipeRefreshLayout refresh;
    private ProgressBar progress;
    private LinearLayout offlineBar;
    private TextView offlineText;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        web = findViewById(R.id.web);
        refresh = findViewById(R.id.refresh);
        progress = findViewById(R.id.progress);
        offlineBar = findViewById(R.id.offline_bar);
        offlineText = findViewById(R.id.offline_text);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        s.setUserAgentString(s.getUserAgentString() + " GitHubAppHub/1.0 Android");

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
                if (path.toLowerCase(java.util.Locale.ROOT).endsWith(".apk")) {
                    downloadApk(uri.toString());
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

        // links like the APK download or "GitHub ↗" that trigger a download
        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                try {
                    DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                    req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    req.setMimeType(mimetype);
                    String file = Uri.parse(url).getLastPathSegment();
                    req.setTitle(file == null || file.isEmpty() ? "App Hub" : file);
                    req.setDescription("Baixando o aplicativo…");
                    DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
                    dm.enqueue(req);
                    toast("APK baixado — abra a notificação para instalar");
                } catch (Exception e) {
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                }
            }
        });

        refresh.setOnRefreshListener(() -> web.reload());

        web.loadUrl(HOME_URL);
    }

    /** Baixa um .apk (do App Hub ou do programa do card) e deixa o Android
     *  abrir o instalador assim que o download terminar. */
    private void downloadApk(String url) {
        try {
            String file = Uri.parse(url).getLastPathSegment();
            String name = (file == null || file.isEmpty()) ? "App Hub" : file;
            DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
            req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            req.setMimeType("application/vnd.android.package-archive");
            req.setTitle(name);
            req.setDescription("Baixando " + name + "…");
            DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
            dm.enqueue(req);
            toast("Download iniciado — instale na notificação");
        } catch (Exception e) {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (Exception ignored) { }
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
        if (web != null) {
            web.destroy();
        }
        super.onDestroy();
    }
}
