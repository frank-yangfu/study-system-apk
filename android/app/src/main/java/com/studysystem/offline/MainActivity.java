package com.studysystem.offline;

import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import androidx.appcompat.app.AppCompatActivity;

import com.chaquo.python.Python;
import com.chaquo.python.android.PyIntent;

/**
 * 学习系统离线版主界面。
 *
 * 启动流程：
 * 1. 初始化 Chaquopy Python 运行时；
 * 2. 调用 assets/app_main.py 的 start()，在后台线程启动 HTTP 服务；
 * 3. WebView 加载本地服务地址 http://127.0.0.1:8765。
 *
 * 服务就绪后，WebView 即可访问全部学习功能，完全离线运行。
 */
public class MainActivity extends AppCompatActivity {

    private WebView webView;
    private static final String SERVER_URL = "http://127.0.0.1:8765";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.webview);

        // ---- WebView 配置：启用 JS / DOM 存储（前端需要 localStorage）----
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        webView.setWebViewClient(new WebViewClient());

        // ---- 初始化 Chaquopy Python 运行时 ----
        Python.start(this);
        Python py = Python.get(this);

        // ---- 启动学习系统服务（后台线程，非阻塞）----
        try {
            PyIntent intent = new PyIntent();
            intent.put("files_dir", getFilesDir().getAbsolutePath());
            py.getModule("app_main").callAttr("start", intent.getPythonArg());
        } catch (Exception e) {
            e.printStackTrace();
        }

        // ---- 加载页面（服务可能需要短暂启动时间，做简单重试）----
        webView.postDelayed(new Runnable() {
            @Override
            public void run() {
                webView.loadUrl(SERVER_URL);
            }
        }, 800);
    }

    /** 返回键优先返回 WebView 历史，无历史再退出。 */
    @Override
    public void onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
