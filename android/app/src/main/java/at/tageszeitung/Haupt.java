package at.tageszeitung;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import java.io.File;
import java.io.FileInputStream;

public class Haupt extends Activity {
    static final String HOST = "zeitung.local";
    static final long ALT = 30 * 60 * 1000L;   // älter als 30 Minuten: beim Öffnen aktualisieren
    private WebView web;
    private File datei;
    private LinearLayout schleier;
    private TextView schleierText;
    private boolean baut = false, weggetippt = false;
    private long geladen = 0;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        datei = Bauer.datei(this);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Bruecke(), "App");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (HOST.equals(u.getHost()) && "/index.html".equals(u.getPath()) && datei.exists()) {
                    try { return new WebResourceResponse("text/html", "utf-8", new FileInputStream(datei)); }
                    catch (Exception e) { return null; }
                }
                return null;
            }
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (HOST.equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { }
                return true;   // fremde Links (Original, Kommentare) im Browser öffnen
            }
        });
        FrameLayout wurzel = new FrameLayout(this);
        wurzel.addView(web);
        wurzel.addView(schleierBauen());
        setContentView(wurzel);
        if (datei.exists()) laden();
    }

    /** Hinweis „Aktualisiere Artikel …“ über der Zeitung. */
    private View schleierBauen() {
        float dp = getResources().getDisplayMetrics().density;
        schleier = new LinearLayout(this);
        schleier.setGravity(Gravity.CENTER);
        schleier.setBackgroundColor(0x88000000);
        LinearLayout karte = new LinearLayout(this);
        karte.setOrientation(LinearLayout.VERTICAL);
        karte.setGravity(Gravity.CENTER_HORIZONTAL);
        int p = (int) (24 * dp);
        karte.setPadding(p, p, p, p);
        GradientDrawable g = new GradientDrawable();
        g.setColor(Color.WHITE); g.setCornerRadius(12 * dp);
        karte.setBackground(g);
        karte.addView(new ProgressBar(this));
        schleierText = new TextView(this);
        schleierText.setTextColor(0xFF1B1B1B); schleierText.setTextSize(20); schleierText.setGravity(Gravity.CENTER);
        schleierText.setPadding(0, (int) (12 * dp), 0, 0);
        karte.addView(schleierText);
        TextView klein = new TextView(this);
        klein.setText("Antippen, um solange die bisherige Ausgabe zu lesen");
        klein.setTextColor(0xFF666666); klein.setTextSize(14); klein.setGravity(Gravity.CENTER);
        klein.setPadding(0, (int) (8 * dp), 0, 0);
        karte.addView(klein);
        schleier.addView(karte, new LinearLayout.LayoutParams((int) (360 * dp), LinearLayout.LayoutParams.WRAP_CONTENT));
        schleier.setVisibility(View.GONE);
        schleier.setOnClickListener(v -> { if (datei.exists()) { weggetippt = true; schleier.setVisibility(View.GONE); } });
        return schleier;
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (baut) return;
        if (!datei.exists() || System.currentTimeMillis() - datei.lastModified() > ALT) bauen();
        else if (datei.lastModified() > geladen) laden();
    }

    private void laden() {
        geladen = datei.lastModified();
        web.loadUrl("https://" + HOST + "/index.html");
    }

    private void meldung(String titel, String text) {
        String html = "<html><head><meta name=viewport content='width=device-width'><style>body{font:20px system-ui;padding:24px;line-height:1.6}"
                + "@media(prefers-color-scheme:dark){body{background:#15171a;color:#eee}}button{font:inherit;padding:10px 20px}</style></head><body><h2>"
                + TextUtils.htmlEncode(titel) + "</h2><pre style='white-space:pre-wrap;font:inherit'>" + TextUtils.htmlEncode(text) + "</pre>"
                + "<button onclick='App.aktualisieren()'>Nochmal versuchen</button></body></html>";
        web.loadDataWithBaseURL("https://" + HOST + "/meldung", html, "text/html", "utf-8", null);
    }

    void bauen() {
        if (baut || !Bauer.starten()) return;
        baut = true; weggetippt = false;
        schleierText.setText(datei.exists() ? "Aktualisiere Artikel …"
                : "Die Zeitung wird zum ersten Mal zusammengestellt.\nDas dauert 1–3 Minuten …");
        schleier.setVisibility(View.VISIBLE);
        new Thread(() -> {
            String ergebnis = Bauer.bauen(this);
            runOnUiThread(() -> {
                baut = false;
                schleier.setVisibility(View.GONE);
                if ("OK".equals(ergebnis)) {
                    if (weggetippt) Toast.makeText(this, "Neue Ausgabe ist da – zum Anzeigen ↻ tippen", Toast.LENGTH_LONG).show();
                    else laden();
                } else if (datei.exists()) {
                    Toast.makeText(this, "Aktualisieren hat nicht geklappt – die bisherige Ausgabe bleibt", Toast.LENGTH_LONG).show();
                    if (!weggetippt) laden();
                } else meldung("Das hat nicht geklappt", ergebnis);
            });
        }).start();
    }

    class Bruecke {
        @JavascriptInterface
        public void aktualisieren() {
            runOnUiThread(() -> {
                if (datei.exists() && datei.lastModified() > geladen) laden();   // schon gebaut, nur noch anzeigen
                else bauen();
            });
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}
