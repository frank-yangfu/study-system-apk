package com.studysystem.offline;

import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import androidx.appcompat.app.AppCompatActivity;

import com.chaquo.python.Python;
import com.chaquo.python.PyObject;

public class MainActivity extends AppCompatActivity {

    private WebView webView;
    private static final String SERVER_URL = "http://127.0.0.1:8765";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.webview);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        webView.setWebViewClient(new WebViewClient());

        Python py = Python.getInstance();

        try {
            PyObject module = py.getModule("app_main");
            module.callAttr("start", getFilesDir().getAbsolutePath());
        } catch (Exception e) {
            e.printStackTrace();
        }

        webView.postDelayed(new Runnable() {
            @Override
            public void run() {
                webView.loadUrl(SERVER_URL);
            }
        }, 800);
    }

    @Override
    public void onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
