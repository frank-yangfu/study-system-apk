/* 全学段 AI 语音学习系统 · 前端（原生 JS，无构建、无 CDN） */
(function () {
  "use strict";

  /* ---------------- 基础工具 ---------------- */
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };
  var STATUS_CN = { mastered: "已掌握", consolidating: "待巩固", weak: "薄弱", untested: "未测" };
  var STATUS_DOT = { mastered: "🟢", consolidating: "🟡", weak: "🔴", untested: "⚪" };
  var ERR_CN = {
    concept_confusion: "概念混淆", calculation_slip: "计算失误", careless_reading: "审题遗漏",
    strategy_error: "策略错误", knowledge_gap: "知识缺口",
  };
  var ATTR_CN = {
    main_not_mastered: "主知识点未掌握", prerequisite_broken: "先修知识点断裂",
    secondary_interference: "副知识点干扰",
  };
  var PHASE_CN = {
    opening: "开场", probe: "提问", hint: "提示", step: "分步讲解",
    prereq_recall: "先修回溯", summary: "总结", done: "结束",
  };

  var FOCUS_PIN = "2468";   // 家长 PIN：专注模式退出用（首版固定，可改这里）

  var state = {
    view: "overview",
    overview: null,
    graph: null,
    graphLayout: "chapter",
    kpId: null,
    kpCache: {},
    kps: [],
    paper: null,
    paperIndex: 0,
    paperAnswers: {},
    paperResult: null,
    tutor: null,
    voiceOn: true,
    mistakesOpen: {},
  };

  function toast(msg, kind) {
    var t = $("#toast");
    t.textContent = msg;
    t.className = "toast show" + (kind ? " " + kind : "");
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.className = "toast"; }, 2600);
  }

  async function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", headers: {} };
    var token = localStorage.getItem("study_token");
    if (token) init.headers["Authorization"] = "Bearer " + token;
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    var res = await fetch(path, init);
    if (res.status === 401 && path.indexOf("/api/auth/") !== 0) {
      localStorage.removeItem("study_token");
      try { showAuthOverlay(); } catch (e) {}
      throw new Error("登录已过期，请重新登录");
    }
    var data;
    try { data = await res.json(); } catch (e) {
      throw new Error("服务返回了非 JSON 内容（HTTP " + res.status + "）");
    }
    if (!res.ok || data.ok === false) {
      var m = (data && data.error && data.error.message) || ("请求失败 HTTP " + res.status);
      throw new Error(m);
    }
    return data;
  }

  /* 浏览器语音挑选：只认大陆普通话。
     必须在 lang 和 name 上同时排除粤语（zh-HK / yue / 粤 / Hong Kong）、
     台湾（zh-TW）、英文，否则 Windows 上会挑到 "Chinese (Hong Kong)" 的粤语音。 */
  var NON_MANDARIN = /yue|cantonese|粤|粵|hong\s*kong|zh[-_]?(hk|tw|mo)|chinese\s*\(?(hong|taiwan)/i;
  function pickBrowserVoice() {
    if (!("speechSynthesis" in window)) return null;
    var all = window.speechSynthesis.getVoices() || [];
    var ok = all.filter(function (v) {
      var tag = (v.lang + " " + v.name);
      if (NON_MANDARIN.test(tag)) return false;
      if (/English|en[-_]/i.test(tag)) return false;
      return /zh[-_]?CN|zh[-_]?Hans|普通话|Mandarin|Chinese\s*\(?(Simplified|PRC|China)/i.test(tag)
        || /Chinese/i.test(v.name);
    });
    if (!ok.length) return null;
    // 优先：非 SAPI 拼接音 > 大陆 zh-CN > 其余
    var score = function (v) {
      var s = 0;
      if (!SAPI_VOICE_HINT.test(v.name)) s += 10;
      if (/^zh[-_]CN/i.test(v.lang)) s += 5;
      if (/Xiaoxiao|Yunxi|Yunyang|Neural/i.test(v.name)) s += 8;
      if (/Huihui|Yaoyao|Kangkang/.test(v.name)) s += 2;
      return s;
    };
    ok.sort(function (a, b) { return score(b) - score(a); });
    return ok[0];
  }

  /* ---------------- 语音（分步朗读） ----------------
     优先走服务端神经语音（/api/tts 返回 mp3，用 <audio> 播），
     服务端不可用时自动回落到浏览器 Web Speech，功能不中断。 */
  var SAPI_VOICE_HINT = /Huihui|Kangkang|Yaoyao|Desktop/i;   // 系统拼接音，音质生硬
  var Voice = {
    supported: typeof window !== "undefined" && "speechSynthesis" in window,
    queue: [], idx: -1, playing: false, paused: false, rate: 0.95,
    neural: null,          // null=未探测 / true=可用 / false=回落浏览器
    voice: localStorage.getItem("tts_voice") || "zh-CN-XiaoxiaoNeural",
    speechRate: localStorage.getItem("tts_rate") || "-8%",
    audio: null,
    _gen: 0,               // 播放代际：pause/stop/切句都会 ++，异步回调据此丢弃过期结果
    setQueue: function (sentences, doneCb) {
      this.stop();
      this.queue = (sentences || []).filter(Boolean);
      this.idx = -1;
      this.doneCb = doneCb || null;
      $("#voiceBar").classList.remove("hidden");
      this.render();
      if (this.neural !== false && this.queue.length) this.warm(this.queue);
    },

    /* 后台预合成整段，避免逐句播放时的等待 */
    warm: function (texts) {
      try {
        var _tk2 = localStorage.getItem("study_token") || "";
        fetch("/api/tts/warm", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + _tk2 },
          body: JSON.stringify({ texts: texts.slice(0, 40), voice: this.voice, rate: this.speechRate }),
        }).catch(function () { /* 预合成失败不影响播放 */ });
      } catch (e) { /* ignore */ }
    },
    render: function () {
      var t = this.queue[this.idx] || this.queue[0] || "";
      $("#voiceText").textContent = t ? t : "（没有可朗读内容）";
      $("#voicePlay").textContent = this.paused ? "▶ 继续" : (this.playing ? "⏸ 暂停" : "▶ 朗读");
    },
    speakCurrent: function () {
      var self = this;
      if (this.idx < 0) this.idx = 0;
      if (this.idx >= this.queue.length) return this.finish();
      var text = this.queue[this.idx];
      var gen = ++this._gen;          // 本次播放的代际
      this.playing = true; this.paused = false;
      this.render();
      // 先试神经语音；这一句失败只回落这一句，不永久关掉神经语音
      // （播放失败可能只是自动播放策略拦截，不代表服务端不可用）
      if (this.neural === false) return this.speakWithBrowser(text, gen);
      this.playNeural(text, function (ok) {
        if (ok) return;
        // 用户已经暂停/停止/切句：丢弃这次过期回退，别把状态"复活"
        if (gen !== self._gen || self.paused) return;
        self.neuralFails = (self.neuralFails || 0) + 1;
        if (self.neuralFails >= 3 && self.audioErrors === self.neuralFails) self.neural = false;
        self.speakWithBrowser(text, gen);
      });
    },

    /* 服务端神经语音：拿 mp3 用 Audio 播，音质接近真人 */
    playNeural: function (text, done) {
      var self = this;
      var _tk = localStorage.getItem("study_token") || "";
      var url = "/api/tts?text=" + encodeURIComponent(text) +
        "&token=" + encodeURIComponent(_tk) +
        "&voice=" + encodeURIComponent(this.voice) +
        "&rate=" + encodeURIComponent(this.speechRate);
      var audio = new Audio();
      this.audio = audio;
      var settled = false;
      var finishOnce = function (ok) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        done(ok);
      };
      // 服务端合成约 1–3 秒，超时未开始播放则回落
      var timer = setTimeout(function () { if (audio.readyState < 2) { try { audio.pause(); } catch (e) {} finishOnce(false); } }, 9000);
      audio.oncanplay = function () { clearTimeout(timer); };
      audio.onerror = function () {
        // 服务端明确说不可用（返回 JSON 而非音频）时，才认定为引擎不可用
        fetch(url, { method: "HEAD" }).then(function (r) {
          var ct = r.headers.get("Content-Type") || "";
          if (ct.indexOf("json") >= 0) self.neural = false;
        }).catch(function () { /* 网络问题，不下结论 */ });
        finishOnce(false);
      };
      audio.onended = function () {
        if (!self.playing || self.paused) return;
        self.idx += 1;
        if (self.idx >= self.queue.length) { self.finish(); return; }
        self.render();
        self.speakCurrent();
      };
      audio.onloadedmetadata = function () { finishOnce(true); };
      audio.src = url;
      var p = audio.play();
      if (p && p.catch) {
        p.catch(function () { finishOnce(false); });
      }
    },

    speakWithBrowser: function (text, gen) {
      var self = this;
      // 过期调用直接丢弃（用户已暂停/停止）
      if (gen != null && (gen !== this._gen || this.paused)) return;
      // 优先用 Android 原生 TTS（WebView 内 speechSynthesis 可能不可用）
      if (window.AndroidTTS && window.AndroidTTS.isAvailable && window.AndroidTTS.isAvailable()) {
        try {
          window.AndroidTTS.speak(text, 0.95);
          this.playing = true; this.paused = false;
          this.render();
          return;
        } catch (e) { /* 失败则继续用浏览器语音 */ }
      }
      if (!this.supported) {
        toast("语音不可用：设备不支持语音合成", "err");
        this.playing = false; this.render();
        return;
      }
      var u = new SpeechSynthesisUtterance(text);
      u.lang = "zh-CN";
      u.rate = 0.95;
      u.pitch = 1.0;
      var chosen = pickBrowserVoice();
      if (chosen) u.voice = chosen;
      u.onend = function () {
        if (!self.playing) return;
        self.idx += 1;
        if (self.idx >= self.queue.length) { self.finish(); return; }
        self.render();
        self.speakCurrent();
      };
      u.onerror = function () { self.playing = false; self.render(); };
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(u);
      this.playing = true; this.paused = false;
      this.render();
    },
    pause: function () {
      if (this.paused) { this.paused = false; this.speakCurrent(); return; }
      this.paused = true; this.playing = false;
      this._gen += 1;                      // 让在途的异步合成/回退失效
      if (this.audio) { try { this.audio.pause(); } catch (e) {} }
      if (this.supported) window.speechSynthesis.cancel();
      if (window.AndroidTTS && window.AndroidTTS.stop) { try { window.AndroidTTS.stop(); } catch (e) {} }
      this.render();
    },
    next: function () { this.idx = Math.min(this.idx + 1, this.queue.length - 1); this.paused = false; this.speakCurrent(); },
    prev: function () { this.idx = Math.max(this.idx - 1, 0); this.paused = false; this.speakCurrent(); },
    stop: function () {
      this.playing = false; this.paused = false; this.idx = -1;
      this._gen += 1;                      // 让在途的异步合成失效
      this.queue = [];
      if (this.audio) { try { this.audio.pause(); this.audio.currentTime = 0; } catch (e) {} this.audio = null; }
      if (this.supported) window.speechSynthesis.cancel();
      if (window.AndroidTTS && window.AndroidTTS.stop) { try { window.AndroidTTS.stop(); } catch (e) {} }
      $("#voiceBar").classList.add("hidden");
      clearTimeout(this.hideTimer);
    },
    finish: function () {
      this.playing = false; this.paused = false;
      this.render();
      var self = this;
      clearTimeout(this.hideTimer);
      this.hideTimer = setTimeout(function () { if (!self.playing) self.hideBar(); }, 2200);
      if (this.doneCb) { var f = this.doneCb; this.doneCb = null; f(); }
    },
    hideBar: function () {
      if (this.playing) return;
      $("#voiceBar").classList.add("hidden");
    },
  };

  // Android 原生 TTS 完成/错误回调（由 Java 端 evaluateJavascript 触发）
  window.__ttsDone = function () {
    if (!Voice.playing) return;
    Voice.idx += 1;
    if (Voice.idx >= Voice.queue.length) { Voice.finish(); return; }
    Voice.render();
    Voice.speakCurrent();
  };
  window.__ttsError = function () {
    if (Voice.playing) { Voice.playing = false; Voice.render(); }
  };

  function speak(text) {
    if (!state.voiceOn) return;
    var hasAndroidTts = window.AndroidTTS && window.AndroidTTS.isAvailable && window.AndroidTTS.isAvailable();
    if (!Voice.supported && !hasAndroidTts) { toast("该设备不支持语音合成", "err"); return; }
    Voice.setQueue([text]);
    Voice.speakCurrent();
  }

  /* ---------------- 视图切换 ---------------- */
  function switchView(name) {
    // 切页时收起草稿板，避免遮挡
    try { closeAllScratch(); } catch (e) {}
    document.body.dataset.view = name;
    state.view = name;
    $$(".view").forEach(function (v) { v.classList.remove("active"); });
    var el = $("#view-" + name);
    if (el) el.classList.add("active");
    $$(".nav-item").forEach(function (b) { b.classList.toggle("active", b.dataset.view === name); });
    $("#main").scrollTop = 0;
    var loaders = {
      overview: loadOverview, graph: loadGraph, card: loadKpSelectors,
      practice: loadPracticeSetup, tutor: loadKpSelectors, al: loadAlSetup,
      mistakes: loadMistakes, plan: loadPlan, export: loadExports,
    };
    if (loaders[name]) loaders[name]();
    // 学科全景卡片由 loadOverview 异步渲染；这里兜底立即渲染一次，
    // 避免 boot 早退分支里 loadOverview 尚未跑完时网格是空的。
    if (name === "overview") {
      renderSubjectGrid();
      // loadOverview 是 async 的，等它完成后再渲染一次，确保卡片出现
      Promise.resolve(loadOverview()).then(function () { renderSubjectGrid(); });
    }
  }

  /* ---------------- 总览 ---------------- */
  function renderSubjectGrid() {
    var grid = $("#subjectGrid");
    if (!grid) return;
    // subjects 还没加载：先加载再渲染（boot 早期切换视图时会走到这里）
    if (!scope.subjects.length) {
      loadSubjects().then(function () { renderSubjectGrid(); }).catch(function () { /* 忽略 */ });
      return;
    }
    var icons = { "数学": "📐", "语文": "📖", "英语": "🔤", "物理": "⚛️", "化学": "🧪",
                  "生物": "🧬", "历史": "🏛️", "地理": "🌏", "道德与法治": "⚖️" };
    grid.innerHTML = scope.subjects.map(function (s) {
      var active = s.subject === scope.subject ? " active" : "";
      var stages = s.stages.map(function (st) { return st.stage + " " + st.books.length + " 册"; }).join(" · ");
      return '<div class="subject-card' + active + '" data-subject="' + esc(s.subject) + '">' +
        '<div class="sc-icon">' + (icons[s.subject] || "📚") + "</div>" +
        '<div class="sc-body"><div class="sc-name">' + esc(s.subject) + "</div>" +
        '<div class="sc-meta">' + (s.kp_total ? s.kp_total + " 个知识点 · " + stages : "即将上线") + "</div></div></div>";
    }).join("");
    $$(".subject-card", grid).forEach(function (c) {
      c.addEventListener("click", function () {
        var subj = c.dataset.subject;
        if (subj === scope.subject) return;
        if (!c.classList.contains("active")) {
          var found = scope.subjects.filter(function (x) { return x.subject === subj; })[0];
          if (found && found.kp_total === 0) return toast(subj + " 的内容还在生成中，稍后再来");
        }
        scope.subject = subj;
        scope.stage = null;
        scope.book = null;
        renderScopeSelectors();
        applyScope();
      });
    });
  }

  async function loadOverview() {
    try {
      var d = await api("/api/overview");
      state.overview = d;
      var s = d.stats || {};
      var stats = [
        { k: "知识点", v: s.kp_total, u: "个" },
        { k: "已掌握", v: s.mastered, u: "个", c: "var(--green)" },
        { k: "待巩固", v: s.consolidating, u: "个", c: "var(--yellow)" },
        { k: "薄弱", v: s.weak, u: "个", c: "var(--red)" },
        { k: "累计作答", v: s.attempts, u: "题" },
        { k: "总正确率", v: Math.round((s.accuracy || 0) * 100), u: "%", c: "var(--accent)" },
      ];
      $("#statRow").innerHTML = stats.map(function (x) {
        return '<div class="stat"><div class="k">' + x.k + '</div><div class="v" style="' +
          (x.c ? "color:" + x.c : "") + '">' + (x.v == null ? "—" : x.v) + '<small>' + (x.u || "") + "</small></div></div>";
      }).join("");

      var weak = d.weak_top || [];
      $("#weakTop").innerHTML = weak.length ? weak.map(function (w, i) {
        return '<div class="row" data-kp="' + esc(w.kp_id) + '">' +
          '<span class="rank r' + (i + 1) + '">' + (i + 1) + "</span>" +
          '<div class="grow"><div class="t">' + esc(w.name) + "</div>" +
          '<div class="s">' + STATUS_DOT[w.status] + " 掌握度 " + Math.round(w.mastery * 100) + "% · " +
          (w.recommend === "fix_prerequisite" ? "先补地基" : "直接补当前") + " · " + esc(w.reason || "") + "</div></div>" +
          '<button class="btn mini">去学</button></div>';
      }).join("") : '<div class="empty">还没有薄弱点记录，先做一次练习吧。</div>';

      var chs = d.by_chapter || [];
      $("#chapterBars").innerHTML = chs.map(function (c) {
        // 未测知识点在掌握度里是 0.35 占位，直接平均会失真：优先展示「只算已测」的平均分
        var testedVal = (c.avg_tested_mastery == null) ? null : c.avg_tested_mastery;
        var pct = Math.round((testedVal == null ? (c.avg_mastery || 0) : testedVal) * 100);
        var cls = pct >= 80 ? "good" : pct >= 55 ? "warn" : "bad";
        var tip = testedVal == null
          ? "本章尚未测试（" + c.kp_total + " 个知识点），先做一轮章测"
          : "已测 " + (c.tested || 0) + " / " + c.kp_total + " 个";
        var width = testedVal == null ? 0 : pct;   // 未测章不画进度条，避免误读成 35%
        return '<div class="bar-row" title="' + esc(tip) + '"><span class="muted">' + esc(c.chapter) + "</span>" +
          '<div class="bar"><i class="' + cls + '" style="width:' + width + '%"></i></div>' +
          "<span>" + (testedVal == null ? '<span class="tiny">未测</span>' : pct + "%") + "</span></div>";
      }).join("") || '<div class="empty">暂无数据</div>';

      var today = (d.today && d.today.actions) || [];
      $("#todayActions").innerHTML = today.length ? today.map(function (a, i) {
        return '<div class="row" data-kp="' + esc(a.kp_id) + '"><span class="rank">' + (i + 1) + "</span>" +
          '<div class="grow"><div class="t">' + esc(a.title) + "</div><div class=\"s\">" + esc(a.kind_cn || "") + "</div></div>" +
          '<button class="btn mini primary">开始</button></div>';
      }).join("") : '<div class="empty">今天还没有任务，点右上角「开始今日学习」。</div>';

      var recent = d.recent || [];
      $("#recentList").innerHTML = recent.length ? recent.map(function (r) {
        return '<div class="row" data-kp="' + esc(r.kp_id) + '"><span>' + (r.correct ? "✅" : "❌") + "</span>" +
          '<div class="grow"><div class="t">' + esc(r.name) + '</div><div class="s">' + fmtTime(r.at) + "</div></div></div>";
      }).join("") : '<div class="empty">还没有作答记录。</div>';

      $("#footStats").textContent = s.kp_total + " 知识点 · 正确率 " + Math.round((s.accuracy || 0) * 100) + "%";
      if (!scope.subjects.length) await loadSubjects();
      renderSubjectGrid();
    } catch (e) { toast("总览加载失败：" + e.message, "err"); }
  }

  function fmtTime(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    var p = function (n) { return n < 10 ? "0" + n : "" + n; };
    return (d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  /* ---------------- 知识图谱 ---------------- */
  async function loadGraph() {
    try {
      var d = await api("/api/graph");
      state.graph = d;
      renderGraph();
    } catch (e) { toast("图谱加载失败：" + e.message, "err"); }
  }

  function renderGraph() {
    var svg = $("#graphSvg");
    var box = svg.getBoundingClientRect();
    var W = Math.max(box.width, 600), H = Math.max(box.height, 420);
    var nodes = (state.graph.nodes || []).slice();
    var edges = (state.graph.edges || []).slice();
    if (!nodes.length) { svg.innerHTML = ""; return; }

    var pos = {};
    if (state.graphLayout === "chapter") {
      var byCh = {};
      nodes.forEach(function (n) { (byCh[n.chapter_no] = byCh[n.chapter_no] || []).push(n); });
      var chs = Object.keys(byCh).sort(function (a, b) { return a - b; });
      var colW = (W - 80) / chs.length;
      chs.forEach(function (ch, ci) {
        var arr = byCh[ch];
        arr.forEach(function (n, i) {
          pos[n.id] = {
            x: 40 + colW * ci + colW / 2,
            y: 70 + (H - 130) * (arr.length === 1 ? 0.5 : i / (arr.length - 1)),
          };
        });
      });
    } else {
      var depth = {}, indeg = {};
      nodes.forEach(function (n) { indeg[n.id] = 0; depth[n.id] = 0; });
      edges.forEach(function (e) { if (indeg[e.to] != null) indeg[e.to] += 1; });
      var layers = {};
      var visited = {};
      function walk(id, d) {
        if (visited[id] && visited[id] >= d) return;
        visited[id] = d;
        depth[id] = Math.max(depth[id] || 0, d);
        edges.filter(function (e) { return e.from === id; }).forEach(function (e) { walk(e.to, d + 1); });
      }
      nodes.forEach(function (n) { if (!indeg[n.id]) walk(n.id, 0); });
      nodes.forEach(function (n) { if (visited[n.id] == null) walk(n.id, 0); });
      var maxD = 0;
      Object.keys(depth).forEach(function (k) { maxD = Math.max(maxD, depth[k]); });
      Object.keys(depth).forEach(function (k) { (layers[depth[k]] = layers[depth[k]] || []).push(k); });
      var idxBy = {};
      Object.keys(layers).forEach(function (lv) {
        layers[lv].forEach(function (id, i) { idxBy[id] = i; });
      });
      var rowH = (H - 120) / Math.max(maxD + 1, 1);
      Object.keys(layers).forEach(function (lv) {
        var arr = layers[lv];
        var colH = (H - 120) / Math.max(arr.length, 1);
        arr.forEach(function (id, i) {
          pos[id] = { x: 70 + ((W - 140) / Math.max(maxD, 1)) * Number(lv), y: 60 + colH * (i + 0.5) };
        });
      });
    }

    var colors = { mastered: "#35c98a", consolidating: "#f5b843", weak: "#f2607a", untested: "#5b6b86" };
    var html = "";
    edges.forEach(function (e) {
      var a = pos[e.from], b = pos[e.to];
      if (!a || !b) return;
      var mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 - 18;
      html += '<path class="gedge ' + (e.type === "hard" ? "hard" : "soft") + '" d="M' + a.x + "," + a.y +
        " Q" + mx + "," + my + " " + b.x + "," + b.y + '"/>';
    });
    nodes.forEach(function (n) {
      var p = pos[n.id];
      if (!p) return;
      var r = n.exam === "high" ? 17 : 14;
      html += '<g class="gnode" data-kp="' + esc(n.id) + '">' +
        '<circle cx="' + p.x + '" cy="' + p.y + '" r="' + r + '" fill="' + (colors[n.status] || colors.untested) + '" fill-opacity="0.85"/>' +
        '<text x="' + p.x + '" y="' + (p.y + r + 13) + '">' + esc(n.name) + "</text></g>";
    });
    // 章节标题
    if (state.graphLayout === "chapter") {
      var chMap = {};
      nodes.forEach(function (n) { chMap[n.chapter_no] = n.chapter; });
      var chs2 = Object.keys(chMap).sort(function (a, b) { return a - b; });
      var colW2 = (W - 80) / chs2.length;
      chs2.forEach(function (ch, ci) {
        html = '<text x="' + (40 + colW2 * ci + colW2 / 2) + '" y="34" fill="#7286a3" font-size="12.5" text-anchor="middle">' +
          esc(chMap[ch]) + "</text>" + html;
      });
    }
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.innerHTML = html;
  }

  /* ---------------- 知识点下拉 ---------------- */
  async function loadKpSelectors() {
    try {
      if (!state.kps.length) {
        var d = await api("/api/graph");
        state.graph = d;
        state.kps = d.nodes.slice();
      }
      var opts = state.kps.map(function (k) {
        return '<option value="' + esc(k.id) + '">' + esc(k.chapter) + " · " + esc(k.name) + "</option>";
      }).join("");
      ["#kpSelect", "#tutorKpSelect", "#alKpSelect"].forEach(function (sel) {
        var el = $(sel);
        if (!el) return;
        var cur = state.kpId || (state.kps[0] && state.kps[0].id);
        el.innerHTML = opts;
        if (cur) el.value = cur;
      });
      if (state.kpId && $("#kpSelect")) $("#kpSelect").value = state.kpId;
      if (state.kpId) loadKp(state.kpId);
    } catch (e) { toast("知识点列表加载失败：" + e.message, "err"); }
  }

  /* ---------------- 知识点卡 ---------------- */
  async function loadKp(kpId) {
    if (!kpId) return;
    state.kpId = kpId;
    var body = $("#cardBody");
    body.dataset.loaded = "1";
    try {
      var d = await api("/api/kp/" + encodeURIComponent(kpId));
      state.kpCache[kpId] = d;
      renderKp(d);
    } catch (e) {
      body.innerHTML = '<div class="empty">加载失败：' + esc(e.message) + "</div>";
    }
  }

  function renderKp(d) {
    var kp = d.kp || {};
    var st = kp.status || "untested";
    // 考情文案按学段区分：高中是高考、初中是中考、小学是小学考情
    var examWord = kp.stage === "高中" ? "高考" : (kp.stage === "小学" ? "小学" : "中考");
    var examCn = {
      high: "西宁" + examWord + "高频",
      mid: examWord + "中频考点",
      low: examWord + "低频考点",
    };
    var prereq = kp.prerequisites || [];
    var succ = kp.successors || [];
    var html = '<div class="card">';
    html += "<h2>" + esc(kp.name) + " " + STATUS_DOT[st] + "</h2>";
    // 语音讲解工具条
    html += '<div class="lecture-bar">' +
      '<button class="btn primary" id="btnLecturePlay" data-kp="' + esc(kp.id || "") + '">▶ 语音讲解</button>' +
      '<button class="btn" id="btnLecturePause" disabled>⏸ 暂停</button>' +
      '<button class="btn ghost" id="btnLectureStop" disabled>⏹ 停止</button>' +
      '<span class="lecture-progress muted small" id="lectureProgress"></span>' +
      "</div>";
    html += '<div class="card-meta">' +
      (kp.subject ? '<span class="tag">' + esc(kp.subject) + "</span>" : "") +
      (kp.grade ? '<span class="tag">' + esc(kp.grade) + "</span>" : "") +
      '<span class="tag">' + esc(kp.chapter || "") + "</span>" +
      '<span class="tag">' + esc(kp.section || "") + "</span>" +
      '<span class="tag ' + (kp.xining_exam_frequency || "low") + '">' + (examCn[kp.xining_exam_frequency] || "考点") + "</span>" +
      (kp.xining_tag ? '<span class="tag">' + esc(kp.xining_tag) + "</span>" : "") +
      '<span class="tag">' + (st === "untested"
        ? "掌握度 未测（先做一轮诊断）"
        : "掌握度 " + Math.round((kp.mastery || 0) * 100) + "%（" + STATUS_CN[st] + "）") + "</span>" +
      '<span class="tag">作答 ' + (kp.attempts || 0) + " 次 / 正确 " + (kp.correct || 0) + " 次</span>" +
      "</div>";

    var secs = [
      ["必须掌握（核心）", kp.must_know, "🎯", "must_know"],
      ["易混点（诊断重点）", kp.confusions, "⚠️", "confusions"],
      ["典型题型", kp.typical_types, "🧩", "typical_types"],
      ["掌握标志（可验证）", kp.mastery_signs, "✅", "mastery_signs"],
    ];
    secs.forEach(function (s) {
      if (!s[1] || !s[1].length) return;
      html += '<div class="card-sec">' + s[2] + " " + s[0] +
        '<button class="speak-btn sec-speak" data-sec="' + s[3] + '" title="朗读本节">🔊 朗读本节</button></div><ul>' +
        s[1].map(function (x, i) {
          return '<li><span class="li-text">' + esc(x) + "</span>" +
            '<button class="speak-btn li-speak" data-say="' + esc(x) + '" title="朗读这一条">🔊</button></li>';
        }).join("") + "</ul>";
    });

    html += '<div class="card-sec">⬅️ 先修知识点（先补地基）</div>';
    html += prereq.length ? '<div class="links">' + prereq.map(function (p) {
      return '<span class="chip" data-kp="' + esc(p.id) + '">' + esc(p.name) +
        ' <span class="m">' + (p.type === "hard" ? "必备" : "相关") + " · " + Math.round((p.mastery || 0) * 100) + "%</span></span>";
    }).join("") + "</div>" : '<div class="muted small">无（本册起点）</div>';

    html += '<div class="card-sec">➡️ 后继知识点</div>';
    html += succ.length ? '<div class="links">' + succ.map(function (p) {
      return '<span class="chip" data-kp="' + esc(p.id) + '">' + esc(p.name) +
        ' <span class="m">' + (p.type === "hard" ? "必备" : "相关") + "</span></span>";
    }).join("") + "</div>" : '<div class="muted small">无</div>';

    var qs = d.questions || [];
    html += '<div class="card-sec">📝 题目（' + qs.length + " 道）</div>";
    html += '<div class="list">' + qs.map(function (q) {
      return '<div class="row" data-q="' + esc(q.id) + '"><div class="grow"><div class="t">' + esc(q.stem) + "</div>" +
        '<div class="s">' + (q.type === "single" ? "单选" : q.type === "judge" ? "判断" : "填空") +
        " · 难度 " + q.difficulty + (q.is_diagnostic ? ' · <span class="tag diag">诊断题</span>' : "") + "</div></div>" +
        '<button class="btn mini primary" data-practice-q="' + esc(q.id) + '">做这题</button>' +
        '<button class="btn mini" data-tutor-q="' + esc(q.id) + '">讲这题</button></div>';
    }).join("") + "</div>";

    var ms = (d.mistakes && d.mistakes[0] && d.mistakes[0].items) || [];
    if (ms.length) {
      html += '<div class="card-sec">🔁 本知识点错题（' + ms.length + " 道）</div>";
      html += '<div class="list small">' + ms.slice(0, 5).map(function (m) {
        return '<div class="row"><div class="grow"><div class="t">' + esc(m.stem) + "</div>" +
          '<div class="s">你的答案 ' + esc((m.your_answer || []).join(" / ")) + " · " +
          esc(ERR_CN[m.error_type] || m.error_type || "") + "</div></div></div>";
      }).join("") + "</div>";
    }
    html += "</div>";
    $("#cardBody").innerHTML = html;
    // 注意：不要用 dataset.kp（会生成 data-kp 属性），否则全局点击委托会把
    // 卡片内任何点击（包括「讲这题」按钮）都当成「跳转知识点卡」，页面被拉回顶部。
    $("#cardBody").setAttribute("data-current-kp", kp.id || "");
    // 语音讲解交互
    var lec = d.lecture || {};
    state.lecture = lec;
    bindLectureControls(lec);
    $$("#cardBody .sec-speak").forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var sec = (lec.sections || []).filter(function (s) { return s.key === b.dataset.sec; })[0];
        if (!sec) return toast("这一节没有可朗读的内容");
        Voice.setQueue(sec.sentences);
        Voice.speakCurrent();
      });
    });
    $$("#cardBody .li-speak").forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation();
        speak(b.dataset.say);
      });
    });
    $$('#cardBody [data-tutor-q]').forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        startTutorByQuestion(b.dataset.tutorQ);
      });
    });
    $$('#cardBody [data-practice-q]').forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        startPracticeWithQuestion(b.dataset.practiceQ);
      });
    });
  }

  function openKp(kpId, view) {
    state.kpId = kpId;
    var sel = $("#kpSelect");
    if (sel) sel.value = kpId;
    switchView(view || "card");
    loadKp(kpId);
  }

  /* ---------------- 练习 ---------------- */
  async function loadPracticeSetup() {
    await loadKpSelectors();
    refreshPracticeTargets();
  }

  function refreshPracticeTargets() {
    var mode = $("#practiceMode").value;
    var el = $("#practiceTarget");
    if (mode === "kp") {
      el.innerHTML = state.kps.map(function (k) {
        return '<option value="' + esc(k.id) + '">' + esc(k.chapter) + " · " + esc(k.name) + "</option>";
      }).join("");
      if (state.kpId) el.value = state.kpId;
    } else if (mode === "chapter") {
      var seen = {};
      var opts = "";
      state.kps.forEach(function (k) {
        if (seen[k.chapter_no]) return;
        seen[k.chapter_no] = 1;
        opts += '<option value="' + k.chapter_no + '">' + esc(k.chapter) + "</option>";
      });
      el.innerHTML = opts;
      var top = (state.overview && state.overview.weak_top && state.overview.weak_top[0]) || null;
      if (top) {
        var kp = state.kps.filter(function (x) { return x.id === top.kp_id; })[0];
        if (kp) el.value = kp.chapter_no;
      }
    } else {
      // 没有可枚举的章节时，用当前册次本身作为「全书」选项（原来硬编码 7a，切学科后会导出错册）
      var cur = currentBook();
      el.innerHTML = '<option value="' + esc(scope.book || "") + '">' +
        esc(cur ? cur.name : (scope.book || "当前册次")) + "（全书）</option>";
    }
  }

  async function startPractice() {
    var mode = $("#practiceMode").value;
    var target = $("#practiceTarget").value;
    var q = { mode: mode };
    if (mode === "kp") q.kp_id = target;
    if (mode === "chapter") q.chapter_no = target;
    if (mode === "book" || mode === "diagnose") q.book_id = target;
    // 带上当前学科，避免同名章节跨学科串题
    if (scope.subject) q.subject = scope.subject;
    q.count = mode === "kp" ? 5 : 0;
    var qs = Object.keys(q).map(function (k) { return k + "=" + encodeURIComponent(q[k]); }).join("&");
    try {
      var d = await api("/api/practice?" + qs);
      state.paper = d;
      state.paperIndex = 0;
      state.paperAnswers = {};
      state.paperResult = null;
      renderQuestion();
    } catch (e) { toast("组卷失败：" + e.message, "err"); }
  }

  function renderQuestion() {
    var p = state.paper;
    if (!p) return;
    var list = p.questions || [];
    var i = state.paperIndex;
    if (i >= list.length) return renderPaperDone();
    var q = list[i];
    var pct = Math.round((i / list.length) * 100);
    var html = '<div class="qbar"><span>' + esc(p.title || "练习") + " · 第 " + (i + 1) + " / " + list.length + " 题</span>" +
      '<span>' + (q.kp_name ? esc(q.kp_name) + " · " : "") +
      (q.type === "single" ? "单选" : q.type === "judge" ? "判断" : "填空") +
      " · 难度 " + q.difficulty + (q.is_diagnostic ? ' · <span class="tag diag">诊断题</span>' : "") + "</span></div>";
    html += '<div class="progress-line"><i style="width:' + pct + '%"></i></div>';
    html += '<div class="q-stem">' + esc(q.stem) + "</div>";

    if (q.type === "fill") {
      html += '<input class="fill-input" id="fillInput" placeholder="在这里输入答案（可写分数或小数）" autocomplete="off"/>';
    } else {
      html += '<div class="options" id="optionList">' + (q.options || []).map(function (o, oi) {
        var key = q.type === "judge" ? o : "ABCD"[oi];
        return '<div class="opt" data-opt="' + esc(o) + '"><span class="k">' + esc(key) + "</span><span>" + esc(o) + "</span></div>";
      }).join("") + "</div>";
    }
    html += '<div style="display:flex;gap:10px;align-items:center;margin-top:8px">' +
      '<button class="btn primary" id="btnSubmit">提交答案</button>' +
      '<button class="btn ghost" id="btnSkip">跳过</button>' +
      '<button class="btn ghost" id="btnSpeakQ">🔊 读题</button></div>';
    html += '<div id="feedback"></div>';
    $("#practiceBody").innerHTML = html;

    $$("#optionList .opt").forEach(function (el) {
      el.addEventListener("click", function () {
        if (state.paperResult) return;
        $$("#optionList .opt").forEach(function (x) { x.classList.remove("sel"); });
        el.classList.add("sel");
      });
    });
    $("#btnSubmit").addEventListener("click", submitAnswer);
    $("#btnSkip").addEventListener("click", function () { state.paperIndex += 1; state.paperResult = null; renderQuestion(); });
    $("#btnSpeakQ").addEventListener("click", function () { speak(q.stem); });
    var fi = $("#fillInput");
    if (fi) fi.addEventListener("keydown", function (ev) { if (ev.key === "Enter") submitAnswer(); });
  }

  async function submitAnswer() {
    var p = state.paper;
    var q = p.questions[state.paperIndex];
    var ans = [];
    if (q.type === "fill") {
      var v = ($("#fillInput") || {}).value || "";
      if (!v.trim()) return toast("先写出你的答案");
      ans = [v.trim()];
    } else {
      var sel = $("#optionList .opt.sel");
      if (!sel) return toast("先选一个答案");
      ans = [sel.dataset.opt];
    }
    var started = Date.now();
    try {
      var r = await api("/api/attempt", {
        method: "POST",
        body: {
          question_id: q.id, answer: ans,
          seconds: Math.max(1, Math.round((Date.now() - started) / 1000)),
          paper_id: p.paper_id,
          scratch_png: scratchDataUrl("scratchCanvasPractice"),
        },
      });
      state.paperResult = r;
      renderFeedback(q, r, ans);
      state.paperAnswers[q.id] = { answer: ans, correct: r.correct };
    } catch (e) { toast("提交失败：" + e.message, "err"); }
  }

  function renderFeedback(q, r, ans) {
    if (q.type !== "fill") {
      $$("#optionList .opt").forEach(function (el) {
        el.classList.remove("sel");
        if (el.dataset.opt === r.expected[0]) el.classList.add("right");
        else if (ans.indexOf(el.dataset.opt) >= 0 && !r.correct) el.classList.add("wrong");
      });
    } else {
      var fi = $("#fillInput");
      if (fi) fi.disabled = true;
    }
    var kp = r.kp || {};
    var html = '<div class="verdict ' + (r.correct ? "ok" : "no") + '">' +
      '<span class="vi">' + (r.correct ? "✅" : "❌") + "</span><div class=\"vt\">" +
      "<strong>" + (r.correct ? "答对了" : "答错了，正确答案：" + esc((r.expected || []).join(" / "))) + "</strong>" +
      (r.correct ? "" :
        '<div class="small muted">错因：' + esc(ERR_CN[r.error_type] || "—") +
        " · 归因：" + esc(ATTR_CN[r.attribution] || "—") + "</div>") +
      '<div class="small" style="margin-top:6px">【' + esc(kp.name || "") + "】掌握度 " +
      Math.round((kp.mastery_before || 0) * 100) + "% → <b>" + Math.round((kp.mastery_after || 0) * 100) + "%</b>（" +
      (STATUS_CN[kp.status] || "") + "）</div></div></div>";

    if (r.suggestion && r.suggestion.text) {
      html += '<div class="small" style="margin:10px 0;padding:10px 12px;border-radius:10px;background:var(--panel2);color:var(--txt2)">💡 ' +
        esc(r.suggestion.text) + "</div>";
    }
    if (r.prereq_check && r.prereq_check.length) {
      html += '<div class="small muted" style="margin:8px 0">疑似前置断裂：<b>' +
        r.prereq_check.map(function (p) { return esc(p.name) + "（" + Math.round(p.mastery * 100) + "%）"; }).join("、") +
        '</b>，建议先补这些知识点。</div>';
    }
    var steps = (r.explanation || []).map(function (s, i) {
      return '<li><span class="n">' + (i + 1) + "</span><span>" + esc(s) + "</span>" +
        '<button class="speak-btn" data-say="' + esc(s) + '">🔊</button></li>';
    }).join("");
    html += '<div class="card-sec">解析（分步朗读）</div><ul class="steps">' + steps + "</ul>";
    html += '<div style="display:flex;gap:10px;margin-top:14px">' +
      '<button class="btn primary" id="btnNextQ">' + (state.paperIndex + 1 >= state.paper.questions.length ? "查看结果" : "下一题") + "</button>" +
      '<button class="btn" id="btnGoTutor">看不懂，让 AI 讲这题</button>' +
      '<button class="btn ghost" id="btnReadAll">🔊 朗读解析</button></div>';
    $("#feedback").innerHTML = html;
    bindSpeakButtons($("#feedback"));
    $("#btnNextQ").addEventListener("click", function () {
      state.paperIndex += 1;
      state.paperResult = null;
      renderQuestion();
    });
    $("#btnGoTutor").addEventListener("click", function () { startTutorByQuestion(q.id); });
    $("#btnReadAll").addEventListener("click", function () { Voice.setQueue(r.explanation || []); Voice.speakCurrent(); });
    if (state.voiceOn && !r.correct) speak(r.suggestion && r.suggestion.text ? r.suggestion.text : "答错了，看解析。");
  }

  function bindSpeakButtons(root) {
    $$(".speak-btn", root || document).forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation();
        speak(b.dataset.say);
      });
    });
  }

  function renderPaperDone() {
    var p = state.paper;
    var answered = Object.keys(state.paperAnswers).map(function (k) { return state.paperAnswers[k]; });
    var right = answered.filter(function (a) { return a.correct; }).length;
    var acc = answered.length ? Math.round((right / answered.length) * 100) : 0;
    var html = '<div class="empty" style="padding:12px 0">' +
      "<div style=\"font-size:34px;margin-bottom:10px\">" + (acc >= 80 ? "🎉" : acc >= 50 ? "💪" : "🌱") + "</div>" +
      "<div style=\"font-size:18px;color:var(--txt);margin-bottom:8px\">本轮完成：" + right + " / " + answered.length + " 题正确（" + acc + "%）</div>" +
      '<div class="small muted">掌握度与错题本已更新，去「学习计划」看看下一步。</div></div>';
    html += '<div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:16px">' +
      '<button class="btn primary" id="btnAgain">再练一轮</button>' +
      '<button class="btn" id="btnToPlan">看学习计划</button>' +
      '<button class="btn" id="btnToMistakes">看错题本</button></div>';
    $("#practiceBody").innerHTML = html;
    $("#btnAgain").addEventListener("click", startPractice);
    $("#btnToPlan").addEventListener("click", function () { switchView("plan"); });
    $("#btnToMistakes").addEventListener("click", function () { switchView("mistakes"); });
    if (acc < 60) speak("这一轮正确率百分之" + acc + "，先补先修知识点，再回来刷题会更省力。");
  }

  /* 单题练习：用指定题目开一轮（1 题），提交后给判分与解析 */
  async function startPracticeWithQuestion(qid) {
    switchView("practice");
    try {
      var d = await api("/api/practice?mode=single&question_id=" + encodeURIComponent(qid));
      state.paper = d;
      state.paperIndex = 0;
      state.paperAnswers = {};
      state.paperResult = null;
      renderQuestion();
    } catch (e) { toast("加载题目失败：" + e.message, "err"); }
  }

  /* ---------------- 引导讲题 ---------------- */
  function startTutorByQuestion(qid) {
    switchView("tutor");
    startTutor({ question_id: qid });
  }

  async function startTutor(payload) {
    var body = payload || {};
    // 下拉框为空时会传空字符串，必须兜底到当前知识点，否则后端拿不到 kp_id
    if (!body.kp_id) body.kp_id = $("#tutorKpSelect").value || state.kpId;
    if (!body.kp_id) return toast("先选一个知识点再开始讲题");
    try {
      var d = await api("/api/tutor/start", { method: "POST", body: body });
      state.tutor = d;
      renderTutor(d, true);
    } catch (e) { toast("讲题启动失败：" + e.message, "err"); }
  }

  /* 讲题中的答题卡：先答题、再讲题 */
  function renderAnswerCard(step, stage) {
    var q = step.question || {};
    var wrap = document.createElement("div");
    wrap.className = "panel answer-card";
    wrap.id = "tutorAnswerCard";
    var html = '<div class="qbar"><span>先做一遍这道题</span>';
    html += "<span>" + (q.type === "single" ? "单选" : q.type === "judge" ? "判断" : "填空") +
      " · 难度 " + (q.difficulty || 2) + "</span></div>";
    html += '<div class="q-stem">' + esc(q.stem || "") + "</div>";
    if (q.type === "fill") {
      html += '<input class="fill-input" id="tutorFill" placeholder="写出你的答案（分数可直接写，如 -7/4）" autocomplete="off"/>';
    } else {
      html += '<div class="options" id="tutorOptions">' + (q.options || []).map(function (o, i) {
        var key = q.type === "judge" ? o : "ABCD"[i];
        return '<div class="opt" data-opt="' + esc(o) + '"><span class="k">' + esc(key) + "</span><span>" + esc(o) + "</span></div>";
      }).join("") + "</div>";
    }
    html += '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:8px">' +
      '<button class="btn primary" id="tutorSubmit">提交答案</button>' +
      '<button class="btn" id="tutorRevealFirst">先看解析，不听讲</button>' +
      '<button class="btn ghost" id="tutorReadStem">🔊 读题</button></div>';
    html += '<div id="tutorGrade"></div>';
    wrap.innerHTML = html;
    stage.appendChild(wrap);

    $$("#tutorOptions .opt", wrap).forEach(function (el) {
      el.addEventListener("click", function () {
        $$("#tutorOptions .opt", wrap).forEach(function (x) { x.classList.remove("sel"); });
        el.classList.add("sel");
      });
    });
    var fi = $("#tutorFill", wrap);
    if (fi) fi.addEventListener("keydown", function (ev) { if (ev.key === "Enter") submitTutorAnswer(); });
    $("#tutorSubmit", wrap).addEventListener("click", submitTutorAnswer);
    $("#tutorRevealFirst", wrap).addEventListener("click", function () { tutorReply({ action: "reveal" }); });
    $("#tutorReadStem", wrap).addEventListener("click", function () { speak(q.stem || ""); });
  }

  async function submitTutorAnswer() {
    if (!state.tutor) return;
    var card = $("#tutorAnswerCard");
    if (!card) return;
    var q = (state.tutor.step && state.tutor.step.question) || {};
    var ans = [];
    if (q.type === "fill") {
      var v = ($("#tutorFill") || {}).value || "";
      if (!v.trim()) return toast("先写出你的答案");
      ans = [v.trim()];
    } else {
      var sel = $("#tutorOptions .opt.sel");
      if (!sel) return toast("先选一个答案");
      ans = [sel.dataset.opt];
    }
    try {
      var d = await api("/api/tutor/answer", {
        method: "POST",
        body: { session_id: state.tutor.session_id, answer: ans },
      });
      state.tutor = d;
      renderGrade(d.graded || {}, card, q);
      // 隐藏答题按钮，避免重复提交
      var sb = $("#tutorSubmit", card);
      if (sb) sb.disabled = true;
      var rb = $("#tutorRevealFirst", card);
      if (rb) rb.disabled = true;
      // 把 AI 的开场回应接上
      var stage = $("#tutorStage");
      var mine = document.createElement("div");
      mine.className = "mine";
      mine.textContent = "我的答案：" + ans.join(" / ");
      stage.appendChild(mine);
      renderTutor(d, false);
      loadOverview();
    } catch (e) {
      toast("提交失败：" + e.message, "err");
    }
  }

  function renderGrade(g, card, q) {
    var box = $("#tutorGrade", card);
    if (!box) return;
    var correct = !!g.correct;
    var html = '<div class="verdict ' + (correct ? "ok" : "no") + '">' +
      '<span class="vi">' + (correct ? "✅" : "❌") + "</span><div class=\"vt\">" +
      "<strong>" + (correct ? "答对了" : "答错了，正确答案：") + (correct ? "" : esc((g.expected || []).join(" / "))) + "</strong>" +
      (correct ? "" : '<div class="small muted">错因：' + esc(g.error_type_cn || "—") + "</div>") +
      "</div></div>";
    box.innerHTML = html;
    if (q.type !== "fill") {
      $$("#tutorOptions .opt", card).forEach(function (el) {
        el.classList.remove("sel");
        if ((g.expected || []).indexOf(el.dataset.opt) >= 0) el.classList.add("right");
        else if ((g.your_answer || []).indexOf(el.dataset.opt) >= 0) el.classList.add("wrong");
      });
    } else {
      var fi = $("#tutorFill", card);
      if (fi) fi.disabled = true;
    }
  }

  function renderTutor(d, reset) {
    var body = $("#tutorBody");
    if (reset) body.innerHTML = '<div class="tutor-stage" id="tutorStage"></div>';
    var stage = $("#tutorStage");
    if (!stage) { body.innerHTML = '<div class="tutor-stage" id="tutorStage"></div>'; stage = $("#tutorStage"); }
    var step = d.step || {};
    // answer 阶段：先渲染答题卡，不显示对话气泡的四个选项
    if (step.phase === "answer") {
      if (!$("#tutorAnswerCard")) renderAnswerCard(step, stage);
      if (state.voiceOn && step.say) { Voice.setQueue(splitSentences(step.say)); Voice.speakCurrent(); }
      return;
    }
    var prog = d.progress || {};
    var el = document.createElement("div");
    el.className = "bubble";
    el.innerHTML = '<span class="avatar">🧑‍🏫</span><div class="body">' +
      '<div class="phase">' + esc(PHASE_CN[step.phase] || step.phase || "") +
      (prog.total ? " · 第 " + prog.index + " / " + prog.total + " 步" : "") + "</div>" +
      '<div class="say">' + esc(step.say || "") + "</div>" +
      (step.show ? '<div class="small muted" style="margin-top:8px;font-size:15px">' + esc(step.show) + "</div>" : "") +
      '<div class="choices" id="tutorChoices"></div></div>';
    stage.appendChild(el);
    var ch = $("#tutorChoices", el);
    (step.choices || []).forEach(function (c) {
      var b = document.createElement("button");
      b.className = "choice" + (c.key === "thought" ? " primary" : "");
      b.textContent = c.label;
      b.addEventListener("click", function () { tutorReply({ choice: c.key }); });
      ch.appendChild(b);
    });
    if (step.can_reveal) {
      var rb = document.createElement("button");
      rb.className = "choice";
      rb.textContent = "看完整解析";
      rb.addEventListener("click", function () { tutorReply({ action: "reveal" }); });
      ch.appendChild(rb);
    }
    if (step.phase === "summary" || step.phase === "done") {
      var fb = document.createElement("button");
      fb.className = "choice primary";
      fb.textContent = "结束讲题，记录错因";
      fb.addEventListener("click", finishTutor);
      ch.appendChild(fb);
    }
    stage.appendChild(buildTutorFoot(prog));
    if (step.phase !== "summary" && step.phase !== "done") {
      var mb = document.createElement("button");
      mb.className = "choice ghost";
      mb.id = "btnVoiceAnswer";
      mb.textContent = "🎤 语音回答";
      mb.addEventListener("click", startVoiceAnswer);
      $("#tutorChoices", el).appendChild(mb);
    }
    if (state.voiceOn && step.say) {
      Voice.setQueue(splitSentences(step.say));
      Voice.speakCurrent();
      // 顺手把「下一步可能的回应」也预合成，点按钮后立刻出声
      if (step.phase === "opening" || step.phase === "probe") {
        var pre = ["第一问，你先想清楚这一步要做什么。", "我给你一个提示。", "这就是这道题的关键一步。"];
        Voice.warm(pre);
      }
    }
  }

  /* 语音回答：用浏览器语音识别（Edge/Chrome 支持），识别后映射成四类回应。
     不支持时明确提示，不静默失败。 */
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  function startVoiceAnswer() {
    if (!SR) {
      toast("当前浏览器不支持语音识别，请点按钮回答（Edge / Chrome 可用）", "err");
      return;
    }
    var btn = $("#btnVoiceAnswer");
    var rec = new SR();
    rec.lang = "zh-CN";
    rec.interimResults = false;
    rec.maxAlternatives = 3;
    if (btn) btn.textContent = "🎤 正在听…";
    Voice.stop();
    rec.onresult = function (ev) {
      var texts = [];
      for (var i = 0; i < ev.results.length; i++) {
        for (var j = 0; j < ev.results[i].length; j++) texts.push(ev.results[i][j].transcript || "");
      }
      var said = texts.join(" ");
      toast("听到：" + said);
      var key = mapVoiceToChoice(said);
      tutorReply({ choice: key, text: said });
    };
    rec.onerror = function () {
      toast("语音识别失败，请直接用按钮回答", "err");
      if (btn) btn.textContent = "🎤 语音回答";
    };
    rec.onend = function () { if (btn) btn.textContent = "🎤 语音回答"; };
    try { rec.start(); } catch (e) { toast("无法启动语音识别：" + e.message, "err"); }
  }

  function mapVoiceToChoice(text) {
    var t = String(text || "");
    if (/不知道|不会|没思路|不懂/.test(t)) return "unknown";
    if (/卡住|卡了|想不|难/.test(t)) return "stuck";
    if (/错|不对|算错/.test(t)) return "wrong";
    return "thought";
  }

  function buildTutorFoot(prog) {
    var f = document.createElement("div");
    f.className = "tutor-foot";
    f.innerHTML = "<span>进度 " + (prog.index || 1) + " / " + (prog.total || "?") + "</span>" +
      '<span><button type="button" class="btn mini ghost btn-replay">🔊 重听这一步</button></span>';
    // 直接绑在刚创建的按钮上，用事件对象定位，不依赖 :last-child
    var btn = f.querySelector(".btn-replay");
    if (btn) {
      btn.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        replayStep(btn, f);
      });
    }
    return f;
  }

  /* 重听当前这一步：从被点击的底栏往前找最近的说话气泡 */
  function replayStep(btn, foot) {
    var bubble = null;
    var node = foot ? foot.previousElementSibling : null;
    while (node) {
      if (node.classList && node.classList.contains("bubble")) { bubble = node; break; }
      node = node.previousElementSibling;
    }
    if (!bubble) {
      var all = $$("#tutorStage .bubble");
      bubble = all.length ? all[all.length - 1] : null;
    }
    var sayEl = bubble ? bubble.querySelector(".say") : null;
    var text = sayEl ? sayEl.textContent : "";
    if (!text.trim()) {
      toast("这一步没有可朗读的内容", "err");
      return;
    }
    if (!state.voiceOn) {
      state.voiceOn = true;
      $("#btnVoice").textContent = "🔊 朗读：开";
    }
    Voice.setQueue(splitSentences(text));
    Voice.speakCurrent();
    if (btn) {
      var old = btn.textContent;
      btn.textContent = "⏳ 正在朗读…";
      setTimeout(function () { btn.textContent = old; }, 1200);
    }
  }

  function splitSentences(text) {
    return String(text || "").split(/(?<=[。！？；])/).map(function (s) { return s.trim(); }).filter(Boolean);
  }

  async function tutorReply(payload) {
    if (!state.tutor) return;
    try {
      var d = await api("/api/tutor/reply", {
        method: "POST",
        body: Object.assign({ session_id: state.tutor.session_id }, payload),
      });
      var stage = $("#tutorStage");
      var mine = document.createElement("div");
      mine.className = "mine";
      mine.textContent = payload.choice ? ({ thought: "我想到了", stuck: "我卡住了", unknown: "我不知道", wrong: "我答错了" }[payload.choice] || payload.choice) : "看完整解析";
      stage.appendChild(mine);
      var steps = (d.revealed || []).map(function (s, i) {
        return '<li><span class="n">' + (i + 1) + "</span><span>" + esc(s) + "</span>" +
          '<button class="speak-btn" data-say="' + esc(s) + '">🔊</button></li>';
      }).join("");
      if (steps) {
        var rv = document.createElement("ul");
        rv.className = "steps";
        rv.innerHTML = steps;
        stage.appendChild(rv);
        bindSpeakButtons(rv);
      }
      state.tutor = d;
      renderTutor(d, false);
      if (d.finished) toast("讲题结束，已记录学习数据", "ok");
    } catch (e) { toast("推进失败：" + e.message, "err"); }
  }

  async function finishTutor() {
    if (!state.tutor) return;
    try {
      var d = await api("/api/tutor/finish", { method: "POST", body: { session_id: state.tutor.session_id } });
      toast(d.summary || "已结束", "ok");
      state.tutor = null;
      $("#tutorBody").innerHTML = '<div class="empty"><div style="font-size:30px;margin-bottom:10px">✅</div>' +
        esc(d.summary || "讲题结束") + '</div><div style="text-align:center;margin-top:12px">' +
        '<button class="btn primary" id="btnTutorAgain">再讲一题</button></div>';
      $("#btnTutorAgain").addEventListener("click", function () { startTutor(); });
      loadOverview();
    } catch (e) { toast("结束失败：" + e.message, "err"); }
  }

  async function loadAlSetup() {
    await loadKpSelectors();
    var sel = $("#alKpSelect");
    if (sel && !sel.options.length) {
      sel.innerHTML = state.kps.map(function (k) {
        return '<option value="' + esc(k.id) + '">' + esc(k.chapter) + " · " + esc(k.name) + "</option>";
      }).join("");
      if (state.kpId) sel.value = state.kpId;
    }
    if (!alState.session) {
      $("#alChat").innerHTML = '<div class="empty">点右上角「开始对话」，AL 会问你今天想聊哪道题。<br/><br/>' +
        "你可以问：<b>这题怎么做</b> · <b>给我提示</b> · <b>讲讲为什么</b> · <b>换一题</b>，<br/>" +
        "也可以直接把算出来的答案说给它听，它会帮你判对错。</div>";
    }
  }

  /* ---------------- 错题本 ---------------- */
  async function loadMistakes() {
    try {
      var d = await api("/api/mistakes");
      var groups = d.groups || [];
      if (!groups.length) {
        $("#mistakesBody").innerHTML = '<div class="panel"><div class="empty">还没有错题。去做几道练习吧。</div></div>';
        return;
      }
      $("#mistakesBody").innerHTML = groups.map(function (g) {
        var open = state.mistakesOpen[g.kp_id] ? " open" : "";
        return '<div class="mgroup' + open + '" data-g="' + esc(g.kp_id) + '">' +
          '<div class="mgroup-head" data-toggle="' + esc(g.kp_id) + '">' +
          "<span>" + STATUS_DOT[statusOf(g.mastery)] + "</span>" +
          '<div class="grow"><div class="t">' + esc(g.kp_name) + "</div>" +
          '<div class="s muted small">错题 ' + g.items.length + " 道 · 掌握度 " + Math.round((g.mastery || 0) * 100) + "%（" +
            (STATUS_CN[g.status] || statusOf(g.mastery)) + "）</div></div>" +
          '<span class="muted">' + (open ? "▾" : "▸") + "</span></div>" +
          '<div class="mgroup-body"' + (open ? "" : ' style="display:none"') + ">" +
          g.items.map(function (m) {
            return '<div class="mitem"><div class="stem">' + esc(m.stem) + "</div>" +
              '<div class="ans"><span class="mine-a">你的答案：' + esc((m.your_answer || []).join(" / ")) + "</span>" +
              '<span class="right-a">正确答案：' + esc((m.expected || []).join(" / ")) + "</span></div>" +
              '<div class="meta"><span class="tag">' + esc(ERR_CN[m.error_type] || m.error_type || "") + "</span>" +
              '<span class="tag">' + esc(ATTR_CN[m.attribution] || m.attribution || "") + "</span>" +
              (m.is_diagnostic ? '<span class="tag diag">诊断题</span>' : "") +
              '<span class="tag">' + fmtTime(m.at) + "</span></div>" +
              '<ul class="steps">' + (m.explanation || []).map(function (s, i) {
                return '<li><span class="n">' + (i + 1) + "</span><span>" + esc(s) + "</span>" +
                  '<button class="speak-btn" data-say="' + esc(s) + '">🔊</button></li>';
              }).join("") + "</ul>" +
              ((m.prereq && m.prereq.length) ? '<div class="small muted" style="margin-top:8px">关联先修：' +
                m.prereq.map(function (p) { return esc(p.name) + "（" + Math.round(p.mastery * 100) + "%）"; }).join("、") + "</div>" : "") +
              '<div style="margin-top:8px;display:flex;gap:8px"><button class="btn mini" data-redo="' + esc(g.kp_id) + '">重做这个知识点</button>' +
              '<button class="btn mini ghost" data-tutor-q="' + esc(m.question_id) + '">AI 讲这题</button></div></div>';
          }).join("") + "</div></div>";
      }).join("");
      bindSpeakButtons($("#mistakesBody"));
      $$("#mistakesBody [data-toggle]").forEach(function (h) {
        h.addEventListener("click", function () {
          var id = h.dataset.toggle;
          state.mistakesOpen[id] = !state.mistakesOpen[id];
          loadMistakes();
        });
      });
      $$("#mistakesBody [data-redo]").forEach(function (b) {
        b.addEventListener("click", function (ev) {
          ev.stopPropagation();
          state.kpId = b.dataset.redo;
          switchView("practice");
          $("#practiceMode").value = "kp";
          refreshPracticeTargets();
          $("#practiceTarget").value = b.dataset.redo;
          startPractice();
        });
      });
      $$("#mistakesBody [data-tutor-q]").forEach(function (b) {
        b.addEventListener("click", function (ev) { ev.stopPropagation(); startTutorByQuestion(b.dataset.tutorQ); });
      });
    } catch (e) { toast("错题本加载失败：" + e.message, "err"); }
  }

  function statusOf(m) {
    if (m == null) return "untested";
    if (m >= 0.8) return "mastered";
    if (m >= 0.55) return "consolidating";
    return "weak";
  }

  /* ---------------- 学习计划 ---------------- */
  async function loadPlan() {
    try {
      var d = await api("/api/plan");
      var html = "";
      var today = d.today || [];
      html += '<div class="panel"><h3>今日（' + esc(d.date || "") + "）· 预计 " +
        today.reduce(function (s, x) { return s + (x.minutes || 0); }, 0) + " 分钟</h3>";
      html += today.length ? today.map(function (a) {
        return '<div class="plan-card"><h3><span class="rank r' + (a.order <= 3 ? a.order : "") + '">' + a.order + "</span> " +
          esc(a.kp_name) + ' <span class="tag">' + (a.kind === "fix_prerequisite" ? "先补地基" : "攻当前") + "</span></h3>" +
          '<div class="small muted">' + esc(a.reason || "") + "</div>" +
          '<ul class="plan-actions">' + (a.actions || []).map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" +
          '<div class="metrics"><span>目标正确率 <b>' + Math.round((a.target_accuracy || 0) * 100) + "%</b></span>" +
          "<span>预期掌握度 <b>" + Math.round((a.expected_mastery || 0) * 100) + "%</b></span>" +
          "<span>预计用时 <b>" + (a.minutes || 0) + " 分钟</b></span></div>" +
          '<div style="margin-top:10px;display:flex;gap:8px">' +
          '<button class="btn mini primary" data-learn="' + esc(a.kp_id) + '">看知识点卡</button>' +
          '<button class="btn mini" data-practice="' + esc(a.kp_id) + '">开始练习</button>' +
          '<button class="btn mini ghost" data-tutor="' + esc(a.kp_id) + '">AI 讲题</button></div></div>';
      }).join("") : '<div class="empty">暂无任务，先做一次练习或章测。</div>';
      html += "</div>";

      var week = d.week || [];
      html += '<div class="panel"><h3>本周安排 <span class="muted small">每天 1 个主线 + 必要时 1 个先修补位</span></h3><div class="week-grid">' +
        week.map(function (w) {
          var kindCn = { learn: "初学", fix_prerequisite: "补先修", fix_current: "攻当前", review: "复盘" }[w.kind] || "学习";
          return '<div class="wday" title="' + esc(w.date || "") + '"><b>' + esc(w.day) + ' <span class="tag" style="font-size:10px">' +
            kindCn + "</span></b>" + esc(w.focus || "—") +
            (w.kp_names || []).map(function (n, i) {
              return "<span>· " + esc(n) + "</span>";
            }).join("") + "</div>";
        }).join("") + "</div></div>";
      if (d.note) html += '<div class="small muted" style="text-align:center">' + esc(d.note) + "</div>";
      $("#planBody").innerHTML = html;
      $$("#planBody [data-learn]").forEach(function (b) {
        b.addEventListener("click", function () { openKp(b.dataset.learn, "card"); });
      });
      $$("#planBody [data-practice]").forEach(function (b) {
        b.addEventListener("click", function () {
          state.kpId = b.dataset.practice;
          switchView("practice");
          $("#practiceMode").value = "kp";
          refreshPracticeTargets();
          $("#practiceTarget").value = b.dataset.practice;
          startPractice();
        });
      });
      $$("#planBody [data-tutor]").forEach(function (b) {
        b.addEventListener("click", function () { switchView("tutor"); startTutor({ kp_id: b.dataset.tutor }); });
      });
    } catch (e) { toast("计划加载失败：" + e.message, "err"); }
  }

  /* ---------------- 导出 ---------------- */
  async function loadExports() {
    try {
      var d = await api("/api/exports");
      var list = d.exports || [];
      $("#exportsList").innerHTML = list.length ? list.map(function (x) {
        return '<div class="row" data-dir="' + esc(x.dir) + '"><div class="grow"><div class="t">' + esc(x.dir) + "</div>" +
          '<div class="s">' + (x.files || []).length + " 个文件 · " + fmtTime(x.created_at) + "</div></div>" +
          '<button class="btn mini">打开</button></div>';
      }).join("") : '<div class="empty">还没有导出记录。</div>';
      $$("#exportsList .row").forEach(function (r) {
        r.addEventListener("click", function () { showExportDir(r.dataset.dir, list); });
      });
    } catch (e) { toast("导出记录加载失败：" + e.message, "err"); }
  }

  function showExportDir(dir, list) {
    var item = (list || []).filter(function (x) { return x.dir === dir; })[0];
    if (!item) return;
    var html = (item.files || []).map(function (f) {
      return '<div class="row" data-file="' + esc(f.path) + '"><div class="grow"><div class="t">' + esc(f.path) + "</div>" +
        '<div class="s">' + (f.size || 0) + " 字节</div></div></div>";
    }).join("");
    openModal(dir, html, true);
    $$("#modalBody .row[data-file]").forEach(function (r) {
      r.addEventListener("click", async function () {
        try {
          var d = await api("/api/export/file?path=" + encodeURIComponent(r.dataset.file));
          openModal(r.dataset.file, d.content);
        } catch (e) { toast("读取失败：" + e.message, "err"); }
      });
    });
  }

  async function doExport() {
    var types = $$("#exportTypes input:checked").map(function (i) { return i.value; });
    if (!types.length) return toast("至少选一项");
    var btn = $("#btnExport");
    btn.disabled = true; btn.textContent = "导出中…";
    try {
      var d = await api("/api/export", { method: "POST", body: { types: types, book_id: scope.book, subject: scope.subject } });
      toast("已导出 " + (d.files || []).length + " 个文件到 " + d.dir, "ok");
      var html = (d.files || []).map(function (f) {
        return '<div class="row" data-file="' + esc(f.path) + '"><div class="grow"><div class="t">' + esc(f.path) + "</div>" +
          '<div class="s">' + (f.size || 0) + " 字节</div></div><button class=\"btn mini\">预览</button></div>";
      }).join("");
      openModal("导出完成：" + d.dir, html, true);
      $$("#modalBody .row[data-file]").forEach(function (r) {
        r.addEventListener("click", async function () {
          try {
            var f = await api("/api/export/file?path=" + encodeURIComponent(r.dataset.file));
            openModal(r.dataset.file, f.content);
          } catch (e) { toast("读取失败：" + e.message, "err"); }
        });
      });
      loadExports();
    } catch (e) { toast("导出失败：" + e.message, "err"); }
    btn.disabled = false; btn.textContent = "立即导出";
  }

  /* ---------------- 学科 / 学段 / 册次 选择器 ---------------- */
  var scope = { subjects: [], subject: null, stage: null, book: null };

  async function loadSubjects() {
    try {
      var d = await api("/api/subjects");
      scope.subjects = d.subjects || [];
      if (!scope.subjects.length) return;
      // 默认选有知识点最多的学科，避免一片空白
      var best = scope.subjects.slice().sort(function (a, b) { return (b.kp_total || 0) - (a.kp_total || 0); })[0];
      scope.subject = scope.subject || best.subject;
      renderScopeSelectors();
      return d;
    } catch (e) {
      toast("学科目录加载失败：" + e.message, "err");
      return null;
    }
  }

  function currentSubject() {
    return scope.subjects.filter(function (s) { return s.subject === scope.subject; })[0] || null;
  }

  function currentStage() {
    var subj = currentSubject();
    if (!subj) return null;
    return subj.stages.filter(function (s) { return s.stage === scope.stage; })[0] || subj.stages[0] || null;
  }

  function currentBook() {
    var st = currentStage();
    if (!st) return null;
    return st.books.filter(function (b) { return b.id === scope.book; })[0] || st.books[0] || null;
  }

  function renderScopeSelectors() {
    var subj = currentSubject();
    if (!subj) return;
    // 学段
    if (!subj.stages.some(function (s) { return s.stage === scope.stage; })) {
      scope.stage = (subj.stages[0] || {}).stage;
    }
    var st = currentStage();
    if (!st) return;
    if (!st.books.some(function (b) { return b.id === scope.book; })) {
      scope.book = (st.books[0] || {}).id;
    }
    var selS = $("#selSubject"), selG = $("#selStage"), selB = $("#selBook");
    selS.innerHTML = scope.subjects.map(function (s) {
      return '<option value="' + esc(s.subject) + '"' + (s.subject === scope.subject ? " selected" : "") + ">" +
        esc(s.subject) + "（" + s.kp_total + " 点）</option>";
    }).join("");
    selG.innerHTML = subj.stages.map(function (s) {
      return '<option value="' + esc(s.stage) + '"' + (s.stage === scope.stage ? " selected" : "") + ">" +
        esc(s.stage) + "（" + s.books.length + " 册）</option>";
    }).join("");
    selB.innerHTML = st.books.map(function (b) {
      return '<option value="' + esc(b.id) + '"' + (b.id === scope.book ? " selected" : "") + ">" +
        esc(b.name) + " · " + b.kp_count + " 点</option>";
    }).join("");
    updateBrandSub();
  }

  function updateBrandSub() {
    var subj = currentSubject(), st = currentStage(), bk = currentBook();
    var parts = [];
    if (subj) parts.push(subj.subject);
    if (st) parts.push(st.stage);
    if (bk) parts.push(bk.name);
    $("#brandSub").textContent = parts.join(" · ");
  }

  /* 切换到某册：重载知识点列表、刷新当前视图 */
  async function applyScope() {
    updateBrandSub();
    stopAllVoice();
    state.kps = [];
    state.kpId = null;
    state.kpCache = {};
    state.graph = null;
    try {
      var d = await api("/api/graph?book_id=" + encodeURIComponent(scope.book) +
                        "&subject=" + encodeURIComponent(scope.subject));
      state.graph = d;
      state.kps = d.nodes || [];
      if (state.kps.length) {
        state.kpId = state.kps[0].id;
      } else {
        toast("这一册的内容还在生成中，换个册次看看", "err");
      }
    } catch (e) {
      toast("这一册暂时没有内容：" + e.message, "err");
    }
    await loadKpSelectors();
    if (state.kpId) await loadKp(state.kpId);
    renderSubjectGrid();          // 学科全景高亮要跟着变
    var rerender = {
      overview: loadOverview, graph: function () { if (state.graph) renderGraph(); },
      practice: loadPracticeSetup, tutor: loadKpSelectors, al: loadAlSetup,
      card: function () {}, mistakes: loadMistakes, plan: loadPlan, export: loadExports,
    }[state.view];
    if (rerender) rerender();
  }

  function stopAllVoice() {
    try { Voice.stop(); } catch (e) {}
  }

  function bindScopeEvents() {
    $("#selSubject").addEventListener("change", function () {
      scope.subject = this.value;
      scope.stage = null;
      scope.book = null;
      renderScopeSelectors();
      applyScope();
    });
    $("#selStage").addEventListener("change", function () {
      scope.stage = this.value;
      scope.book = null;
      renderScopeSelectors();
      applyScope();
    });
    $("#selBook").addEventListener("change", function () {
      scope.book = this.value;
      applyScope();
    });
  }

  /* ---------------- AL 语音对话 ---------------- */
  var AL_SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  var alState = { session: null, listening: false, rec: null };

  async function alStart(payload) {
    try {
      var body = payload || { kp_id: ($("#alKpSelect") || {}).value || state.kpId };
      var d = await api("/api/al/start", { method: "POST", body: body });
      alState.session = d;
      renderAlTopic(d);
      $("#alChat").innerHTML = "";
      renderAlMessages(d);
      renderAlQuick(d.quick_actions || []);
      var last = (d.messages || [])[d.messages.length - 1];
      if (last && state.voiceOn) { Voice.setQueue(splitSentences(last.text)); Voice.speakCurrent(); }
      $("#alHint").textContent = "提示：可以问我「这题怎么做」「给我提示」，也可以直接把答案说给我听。";
    } catch (e) { toast("AL 启动失败：" + e.message, "err"); }
  }

  function renderAlGeo(d) {
    // 几何示意图渲染到草稿板底层（可在图上直接画辅助线）
    var box = $("#scratchGeoAl");
    if (!box) return;
    var svg = d && d.geo_svg;
    if (!svg) { box.classList.add("hidden"); box.innerHTML = ""; return; }
    box.classList.remove("hidden");
    box.innerHTML = String(svg).replace(/<script[\s\S]*?<\/script>/gi, "");
  }

  function renderAlSimilar(d) {
    var box = $("#alSimilar");
    if (!box) return;
    var items = d.similar || [];
    if (!items.length) { box.classList.add("hidden"); box.innerHTML = ""; return; }
    box.classList.remove("hidden");
    var typeCn = { single: "单选", fill: "填空", judge: "判断", short: "简答" };
    box.innerHTML = '<div class="similar-title">📚 再练 2 道同类题：</div>' +
      items.map(function (x) {
        return '<div class="similar-item" data-similar-kp="' + esc(x.kp_id || "") + '" data-similar-q="' + esc(x.id || "") + '">' +
          '<span class="tag">' + esc(typeCn[x.type] || "题") + " · 难度" + esc(x.difficulty || 2) + "</span>" +
          '<span class="txt">' + esc(x.stem || "") + "</span>" +
          '<span style="color:var(--accent);flex:0 0 auto">练它 ›</span>' +
          "</div>";
      }).join("");
    // 点击：精确定位到该题（带 question_id）
    $$("#alSimilar .similar-item").forEach(function (el) {
      el.addEventListener("click", function () {
        var kp = el.dataset.similarKp;
        var qid = el.dataset.similarQ;
        if (!kp) return;
        alStart({ kp_id: kp, question_id: qid || undefined });
      });
    });
  }

  function renderAlTopic(d) {
    setTimeout(function () {
      if (typeof updateAlProgress === "function") updateAlProgress(d);
      if (typeof renderAlGeo === "function") renderAlGeo(d);
    }, 0);
    var q = d.question || {};
    if (!q.id) { $("#alTopic").innerHTML = ""; return; }
    var typeCn = q.type === "single" ? "单选" : q.type === "judge" ? "判断" : "填空";
    $("#alTopic").innerHTML =
      '<div class="al-topic-head"><span class="tag">' + esc(d.kp_name || "") + "</span>" +
      '<span class="tag">' + typeCn + " · 难度 " + (q.difficulty || 2) + "</span>" +
      '<span class="tag">掌握度 ' + Math.round((d.mastery || 0) * 100) + "%（" + esc(d.status_cn || "") + "）</span>" +
      '<button class="btn mini ghost" id="btnAlReadStem">🔊 读题</button></div>' +
      '<div class="al-stem">' + esc(q.stem || "") + "</div>" +
      ((q.options || []).length ? '<div class="al-opts">' + q.options.map(function (o, i) {
        return '<span class="al-opt">' + esc(q.type === "judge" ? o : "ABCD"[i]) + ". " + esc(o) + "</span>";
      }).join("") + "</div>" : "");
    var rb = $("#btnAlReadStem");
    if (rb) rb.addEventListener("click", function () { speak(q.stem || ""); });
  }

  function renderAlMessages(d) {
    var box = $("#alChat");
    if (!box) return;
    box.innerHTML = "";
    (d.messages || []).forEach(function (m) {
      var el = document.createElement("div");
      el.className = "al-msg " + (m.role === "student" ? "mine" : "al");
      if (m.role === "student") {
        el.innerHTML = '<div class="al-bubble">' + esc(m.text) + "</div>";
      } else {
        el.innerHTML = '<span class="avatar">AL</span><div class="al-bubble">' + esc(m.text) +
          '<button class="speak-btn" data-say="' + esc(m.text) + '">🔊</button></div>';
      }
      box.appendChild(el);
    });
    box.scrollTop = box.scrollHeight;
    bindSpeakButtons(box);
    // 语音预合成：让下一句回复来得更快
    var lastAl = (d.messages || []).slice(-1)[0];
    if (lastAl && lastAl.role === "al") Voice.warm(splitSentences(lastAl.text));
  }

  function renderAlQuick(actions) {
    var box = $("#alQuick");
    if (!box) return;
    box.innerHTML = (actions || []).map(function (a) {
      return '<button class="chip al-quick-btn" data-intent="' + esc(a.intent) + '">' + esc(a.label) + "</button>";
    }).join("");
    $$(".al-quick-btn", box).forEach(function (b) {
      b.addEventListener("click", function () {
        alSay({ choice: b.dataset.intent === "ask_hint" ? "hint"
          : b.dataset.intent === "ask_explain" ? "explain"
          : b.dataset.intent === "express_stuck" ? "stuck"
          : b.dataset.intent === "ask_answer" ? "answer" : "next" });
      });
    });
  }

  async function alSay(payload) {
    if (!alState.session) return toast("先点「开始对话」");
    var body = Object.assign({ session_id: alState.session.session_id }, payload);
    if (payload && payload.text) {
      $("#alInput").value = "";
      appendAlBubble("student", payload.text, null);
    }
    // 思考中提示
    var thinking = document.createElement("div");
    thinking.className = "al-msg al";
    thinking.id = "alThinking";
    thinking.innerHTML = '<span class="avatar">AL</span><div class="al-bubble thinking">AL 正在想…</div>';
    $("#alChat").appendChild(thinking);
    $("#alChat").scrollTop = $("#alChat").scrollHeight;
    try {
      var d = await api("/api/al/say", { method: "POST", body: body });
      var t = $("#alThinking");
      if (t) t.remove();
      alState.session = d;
      appendAlBubble("al", d.reply, d.intent);
      if (d.question && d.question.id) renderAlTopic(d);
      renderAlGeo(d);
      renderAlSimilar(d);
      if (state.voiceOn && d.reply) { Voice.setQueue(splitSentences(d.reply)); Voice.speakCurrent(); }
      if (d.graded) loadOverview();
    } catch (e) {
      var t2 = $("#alThinking");
      if (t2) t2.remove();
      toast("AL 回复失败：" + e.message, "err");
    }
  }

  function appendAlBubble(role, text, intent) {
    var box = $("#alChat");
    var el = document.createElement("div");
    el.className = "al-msg " + (role === "student" ? "mine" : "al");
    if (role === "student") {
      el.innerHTML = '<div class="al-bubble">' + esc(text) + "</div>";
    } else {
      el.innerHTML = '<span class="avatar">AL</span><div class="al-bubble">' + esc(text) +
        '<button class="speak-btn" data-say="' + esc(text) + '">🔊</button></div>';
    }
    box.appendChild(el);
    box.scrollTop = box.scrollHeight;
    bindSpeakButtons(el);
  }

  /* 语音输入：把学生说的话作为一句话发给 AL */
  function startAlMic() {
    var btn = $("#btnAlMic");
    var hint = $("#alHint");
    var DEFAULT_HINT = "提示：可以问我「这题怎么做」「给我提示」，也可以直接把答案说给我听。";

    // ===== 优先：Android 原生语音识别（华为等无 Google 服务的设备）=====
    if (window.AndroidASR && window.AndroidASR.isAvailable && window.AndroidASR.isAvailable()) {
      if (alState.nativeListening) {
        window.AndroidASR.stop();
        return;
      }
      Voice.stop();
      alState.nativeListening = true;
      btn.classList.add("listening");
      btn.textContent = "🔴";
      if (hint) hint.textContent = "🎤 正在听你说…";

      var nTimer = null;
      window.__asrOnReady = function () {
        if (hint) hint.textContent = "🎤 正在听你说…";
      };
      window.__asrOnPartial = function (text) {
        $("#alInput").value = text;
        if (hint) hint.textContent = "🎤 听到：" + String(text).slice(-24);
        if (nTimer) clearTimeout(nTimer);
        nTimer = setTimeout(function () { window.AndroidASR.stop(); }, 2400);
      };
      window.__asrOnResult = function (text) {
        alState.nativeListening = false;
        btn.classList.remove("listening");
        btn.textContent = "🎤";
        if (nTimer) clearTimeout(nTimer);
        var t = String(text || "").trim();
        if (hint) hint.textContent = DEFAULT_HINT;
        if (t) {
          $("#alInput").value = t;
          alSay({ text: t });
        } else {
          toast("没有识别到内容，请再说一次", "err");
        }
      };
      window.__asrOnError = function (code, msg) {
        alState.nativeListening = false;
        btn.classList.remove("listening");
        btn.textContent = "🎤";
        if (nTimer) clearTimeout(nTimer);
        if (hint) hint.textContent = DEFAULT_HINT;
        toast(msg || ("语音识别失败（" + code + "）"), "err");
        console.warn("[原生ASR]", code, msg);
      };
      window.__asrOnEnd = function () {
        // 结束语止后等待结果
      };
      try {
        window.AndroidASR.start();
      } catch (e) {
        alState.nativeListening = false;
        btn.classList.remove("listening");
        btn.textContent = "🎤";
        toast("无法启动原生语音识别：" + e.message, "err");
      }
      return;
    }

    // ===== 后备：浏览器 Web Speech API =====
    if (!AL_SR) {
      toast("当前环境不支持语音识别。建议用输入法的「语音输入」键", "err");
      return;
    }
    if (alState.listening) { try { alState.rec && alState.rec.stop(); } catch (e) {} return; }

    var finalText = "";
    var silenceTimer = null;
    var rec = null;

    function resetBtn() {
      alState.listening = false;
      btn.classList.remove("listening");
      btn.textContent = "🎤";
      if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
      if (hint) hint.textContent = DEFAULT_HINT;
    }

    function begin() {
      try { rec = new AL_SR(); } catch (e) { resetBtn(); return; }
      alState.rec = rec;
      rec.lang = "zh-CN";
      rec.interimResults = true;
      rec.continuous = false;
      rec.maxAlternatives = 1;
      try { Voice.stop(); } catch (e) {}
      btn.classList.add("listening");
      btn.textContent = "🔴";
      if (hint) hint.textContent = "🎤 正在听你说…";

      rec.onresult = function (ev) {
        var interim = "";
        for (var i = ev.resultIndex; i < ev.results.length; i++) {
          var r = ev.results[i];
          if (r.isFinal) finalText += r[0].transcript;
          else interim += r[0].transcript;
        }
        var shown = (finalText + interim).trim();
        $("#alInput").value = shown;
        if (hint) hint.textContent = "🎤 听到：" + shown.slice(-24);
        if (silenceTimer) clearTimeout(silenceTimer);
        silenceTimer = setTimeout(function () { try { rec.stop(); } catch (e) {} }, 2200);
      };
      rec.onerror = function (ev) {
        var err = (ev && ev.error) || "unknown";
        resetBtn();
        var msgs = {
          "not-allowed": "麦克风权限被拒绝，请到系统设置允许",
          "service-not-allowed": "手机缺少语音识别服务，请用输入法语音输入",
          "no-speech": "没有听到声音",
          "network": "需要网络连接",
          "aborted": "语音识别被系统中断，请再点一次"
        };
        toast(msgs[err] || ("语音识别失败（" + err + "）"), "err");
      };
      rec.onend = function () {
        var txt = (finalText || $("#alInput").value || "").trim();
        resetBtn();
        if (txt) alSay({ text: txt });
      };
      alState.listening = true;
      try { rec.start(); } catch (e) { resetBtn(); }
    }

    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      navigator.mediaDevices.getUserMedia({ audio: true })
        .then(function (stream) {
          try { stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
          setTimeout(begin, 120);
        })
        .catch(function (err) {
          toast("无法访问麦克风：" + ((err && err.name) || "未知"), "err");
        });
    } else {
      begin();
    }
  }

  function bindAlEvents() {
    $("#btnAlStart").addEventListener("click", function () { alStart(); });

  // 悬浮草稿板按钮：可拖动 + 点击唤起
  (function () {
    var fab = document.getElementById("scratchFab");
    if (!fab) return;
    var KEY = "study_fab_pos";
    var drag = { on: false, moved: false, sx: 0, sy: 0, ox: 0, oy: 0 };

    // 恢复上次位置
    try {
      var saved = JSON.parse(localStorage.getItem(KEY) || "null");
      if (saved && typeof saved.x === "number") {
        fab.style.left = saved.x + "px";
        fab.style.top = saved.y + "px";
        fab.style.right = "auto";
        fab.style.bottom = "auto";
      }
    } catch (e) {}

    function clamp(x, y) {
      var w = fab.offsetWidth || 54, h = fab.offsetHeight || 54;
      var maxX = window.innerWidth - w - 6;
      var maxY = window.innerHeight - h - 6;
      return { x: Math.max(6, Math.min(x, maxX)), y: Math.max(6, Math.min(y, maxY)) };
    }

    fab.addEventListener("pointerdown", function (ev) {
      drag.on = true;
      drag.moved = false;
      drag.sx = ev.clientX;
      drag.sy = ev.clientY;
      var r = fab.getBoundingClientRect();
      drag.ox = r.left;
      drag.oy = r.top;
      fab.classList.add("dragging");
      try { fab.setPointerCapture(ev.pointerId); } catch (e) {}
      ev.preventDefault();
    });

    fab.addEventListener("pointermove", function (ev) {
      if (!drag.on) return;
      var dx = ev.clientX - drag.sx;
      var dy = ev.clientY - drag.sy;
      if (Math.abs(dx) > 4 || Math.abs(dy) > 4) drag.moved = true;
      if (!drag.moved) return;
      var p = clamp(drag.ox + dx, drag.oy + dy);
      fab.style.left = p.x + "px";
      fab.style.top = p.y + "px";
      fab.style.right = "auto";
      fab.style.bottom = "auto";
      ev.preventDefault();
    });

    function endDrag(ev) {
      if (!drag.on) return;
      drag.on = false;
      fab.classList.remove("dragging");
      try { fab.releasePointerCapture(ev.pointerId); } catch (e) {}
      if (drag.moved) {
        // 记住位置
        try {
          var r = fab.getBoundingClientRect();
          localStorage.setItem(KEY, JSON.stringify({ x: Math.round(r.left), y: Math.round(r.top) }));
        } catch (e) {}
      }
    }
    fab.addEventListener("pointerup", endDrag);
    fab.addEventListener("pointercancel", endDrag);

    // 点击（未拖动时）→ 打开草稿板
    fab.addEventListener("click", function (ev) {
      if (drag.moved) { drag.moved = false; return; }   // 拖动结束不触发
      var map = { al: "#scratchAl", practice: "#scratchPractice", tutor: "#scratchTutor", card: "#scratchCard" };
      var sel = map[document.body.dataset.view] || "#scratchAl";
      var panel = document.querySelector(sel);
      if (!panel) return;
      setScratchExpanded(panel, true);
    });

    // 窗口变化时修正位置，防止跑到屏幕外
    window.addEventListener("resize", function () {
      if (!fab.style.left) return;
      var r = fab.getBoundingClientRect();
      var p = clamp(r.left, r.top);
      fab.style.left = p.x + "px";
      fab.style.top = p.y + "px";
    });
  })();
  var alNextBtn = $("#btnAlNext");
  if (alNextBtn) alNextBtn.addEventListener("click", async function () {
    if (!alState.session || !alState.session.session_id) { toast("请先开始 AL 对话", "err"); return; }
    try {
      alNextBtn.disabled = true;
      var d = await api("/api/al/next", { method: "POST", body: { session_id: alState.session.session_id } });
      alState.session = d;
      renderAlTopic(d);
      renderAlMessages(d);
      renderAlQuick(d.quick_actions || []);
      updateAlProgress(d);
      if (state.voiceOn && d.reply) { Voice.setQueue(splitSentences(d.reply)); Voice.speakCurrent(); }
    } catch (e) { toast("切题失败：" + e.message, "err"); }
    finally { alNextBtn.disabled = false; }
  });

  function updateAlProgress(d) {
    var el = $("#alProgress");
    if (!el) return;
    var ids = d.question_ids || [];
    if (!ids.length) { el.textContent = ""; return; }
    el.textContent = "第 " + ((d.q_index || 0) + 1) + " / " + ids.length + " 题（共 " + ids.length + " 道，覆盖全部题型）";
  }
    $("#btnAlReset").addEventListener("click", async function () {
      if (!alState.session) return toast("还没有对话");
      try {
        var d = await api("/api/al/reset", { method: "POST", body: { session_id: alState.session.session_id } });
        alState.session = d;
        $("#alChat").innerHTML = "";
        renderAlMessages(d);
        renderAlQuick(d.quick_actions || []);
        toast("对话已重来");
      } catch (e) { toast("重置失败：" + e.message, "err"); }
    });
    $("#btnAlSend").addEventListener("click", function () {
      var t = ($("#alInput").value || "").trim();
      if (!t) return toast("说点什么吧");
      alSay({ text: t });
    });
    $("#alInput").addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        var t = ($("#alInput").value || "").trim();
        if (t) alSay({ text: t });
      }
    });
    $("#btnAlMic").addEventListener("click", startAlMic);
  }

  /* ---------------- 知识点语音讲解 ---------------- */
  function bindLectureControls(lec) {
    var play = $("#btnLecturePlay");
    var pause = $("#btnLecturePause");
    var stop = $("#btnLectureStop");
    var prog = $("#lectureProgress");
    if (!play) return;

    var total = (lec.sentences_count || (lec.sections || []).reduce(function (s, x) {
      return s + (x.sentences || []).length;
    }, 0)) || 0;
    prog.textContent = total ? total + " 句 · 约 " + Math.max(1, Math.round(total * 4 / 60)) + " 分钟" : "";
    if (!total) {
      play.disabled = true;
      play.textContent = "暂无讲解稿";
      return;
    }

    play.addEventListener("click", function () {
      var all = [];
      (lec.sections || []).forEach(function (s) { all = all.concat(s.sentences || []); });
      if (!all.length) return toast("没有可朗读内容");
      if (!state.voiceOn) {
        state.voiceOn = true;
        $("#btnVoice").textContent = "🔊 朗读：开";
      }
      Voice.setQueue(all, function () { setLectureBtns(false); });
      Voice.speakCurrent();
      setLectureBtns(true);
      toast("开始语音讲解（点「暂停」可停下来思考）");
    });

    pause.addEventListener("click", function () {
      Voice.pause();
      this.textContent = Voice.paused ? "▶ 继续" : "⏸ 暂停";
      if (Voice.paused) toast("已暂停，想继续再点一次「继续」");
    });

    stop.addEventListener("click", function () {
      Voice.stop();
      setLectureBtns(false);
      pause.textContent = "⏸ 暂停";
    });

    function setLectureBtns(running) {
      if (play) play.disabled = running;
      if (pause) pause.disabled = !running;
      if (stop) stop.disabled = !running;
      if (pause) pause.textContent = "⏸ 暂停";
    }
  }

  /* ---------------- 语音设置 ---------------- */
  function openVoiceSet() {
    var box = $("#voiceOptions");
    var voices = (state.ttsVoices || []);
    if (!voices.length) {
      voices = [{ id: "zh-CN-XiaoxiaoNeural", name: "晓晓（女声·自然）", desc: "默认" }];
    }
    box.innerHTML = voices.map(function (v) {
      return '<span class="chip' + (v.id === Voice.voice ? " sel" : "") + '" data-voice="' + esc(v.id) + '">' +
        esc(v.name) + (v.desc ? ' <span class="m">' + esc(v.desc) + "</span>" : "") + "</span>";
    }).join("");
    $$("#voiceOptions .chip").forEach(function (c) {
      c.addEventListener("click", function () {
        Voice.voice = c.dataset.voice;
        localStorage.setItem("tts_voice", Voice.voice);
        $$("#voiceOptions .chip").forEach(function (x) { x.classList.toggle("sel", x === c); });
        toast("已切换到：" + c.textContent.split(" ")[0]);
      });
    });
    var rateVal = parseInt(String(Voice.speechRate).replace("%", ""), 10) || -8;
    $("#rateRange").value = rateVal;
    $("#rateLabel").textContent = (rateVal >= 0 ? "+" : "") + rateVal + "%";
    $("#voiceDiag").innerHTML = Voice.neural === false
      ? "⚠️ 服务端神经语音不可用，当前使用浏览器语音（音质较差）。<br/>请在项目目录执行 <code>python -m pip install edge-tts</code> 后刷新页面。"
      : "✅ 使用服务端神经语音（edge-tts），音质接近真人。首次播放某句需合成 1–3 秒，之后走缓存。";
    $("#voiceSetModal").classList.remove("hidden");
  }

  /* ---------------- 弹窗 ---------------- */
  function openModal(title, content, isHtml) {
    Voice.stop();
    $("#modalTitle").textContent = title;
    if (isHtml) $("#modalBody").innerHTML = content;
    else $("#modalBody").textContent = content;
    $("#modal").classList.remove("hidden");
  }
  function closeModal() { $("#modal").classList.add("hidden"); }

  /* ---------------- 手写草稿板 ---------------- */
  var scratch = {};

  function initScratch(canvasId) {
    var c = document.getElementById(canvasId);
    if (!c || scratch[canvasId]) { resizeScratch(canvasId); return; }
    var ctx = c.getContext("2d");
    scratch[canvasId] = { drawing: false, mode: "pen", ctx: ctx, c: c, pages: [null], pageIndex: 0 };
    var pos = function (ev) {
      var r = c.getBoundingClientRect();
      var x = (ev.clientX != null ? ev.clientX : (ev.touches && ev.touches[0].clientX)) - r.left;
      var y = (ev.clientY != null ? ev.clientY : (ev.touches && ev.touches[0].clientY)) - r.top;
      // ctx 已按 devicePixelRatio scale，这里必须返回 CSS 坐标，否则会双重放大导致笔迹偏移
      return { x: x, y: y };
    };
    var down = function (ev) {
      ev.preventDefault();
      scratch[canvasId].drawing = true;
      var p = pos(ev);
      ctx.beginPath(); ctx.moveTo(p.x, p.y);
    };
    var move = function (ev) {
      var s = scratch[canvasId];
      if (!s.drawing) return;
      ev.preventDefault();
      var p = pos(ev);
      ctx.lineWidth = s.mode === "erase" ? 26 : 2.6;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.strokeStyle = s.mode === "erase" ? "rgba(0,0,0,1)" : "#8fb6ff";
      ctx.globalCompositeOperation = s.mode === "erase" ? "destination-out" : "source-over";
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    };
    var up = function () { scratch[canvasId].drawing = false; ctx.beginPath(); };
    c.addEventListener("pointerdown", down);
    c.addEventListener("pointermove", move);
    c.addEventListener("pointerup", up);
    c.addEventListener("pointerleave", up);
    resizeScratch(canvasId);
  }

  function resizeScratch(canvasId) {
    var c = document.getElementById(canvasId);
    if (!c) return;
    var r = c.getBoundingClientRect();
    if (r.width < 10) return;
    var s = scratch[canvasId];
    // 先保存当前页内容
    var data = null;
    try { data = c.toDataURL(); } catch (e) { data = null; }
    if (s && data && data.length > 2000) s.pages[s.pageIndex] = data;
    // 按设备像素比放大画布，保证高清且坐标一致
    var dpr = window.devicePixelRatio || 1;
    c.width = Math.round(r.width * dpr);
    c.height = Math.round(r.height * dpr);
    var ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (s) {
      s.ctx = ctx;
      // 从当前页恢复内容
      var pageData = s.pages[s.pageIndex];
      if (pageData) {
        var img = new Image();
        img.onload = function () {
          ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.drawImage(img, 0, 0, c.width, c.height);
          ctx.restore();
        };
        img.src = pageData;
      }
    }
  }

  function scratchDataUrl(canvasId) {
    var c = document.getElementById(canvasId);
    if (!c) return null;
    try {
      var blank = document.createElement("canvas");
      blank.width = c.width; blank.height = c.height;
      // 简单判断是否空白：抽样像素
      var ctx = c.getContext("2d");
      var d = ctx.getImageData(0, 0, c.width, c.height).data;
      var painted = 0;
      for (var i = 3; i < d.length; i += 4 * 97) { if (d[i] > 8) { painted++; if (painted > 30) break; } }
      if (painted <= 30) return null;
      return c.toDataURL("image/png");
    } catch (e) { return null; }
  }

  /* ---- 草稿板：多页 + 折叠 ---- */
  function saveCurrentPage(canvasId) {
    var s = scratch[canvasId];
    if (!s) return;
    try { s.pages[s.pageIndex] = s.c.toDataURL("image/png"); } catch (e) {}
  }

  function clearCanvas(canvasId) {
    var s = scratch[canvasId];
    if (!s) return;
    var ctx = s.ctx, c = s.c;
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.restore();
  }

  function loadPage(canvasId) {
    var s = scratch[canvasId];
    if (!s) return;
    clearCanvas(canvasId);
    var data = s.pages[s.pageIndex];
    if (!data) return;
    var img = new Image();
    img.onload = function () {
      var ctx = s.ctx, c = s.c;
      ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      ctx.restore();
    };
    img.src = data;
  }

  function updatePageInfo(scopeSel) {
    var canvas = $(scopeSel + " .scratch-canvas");
    if (!canvas) return;
    var s = scratch[canvas.id];
    if (!s) return;
    var txt = (s.pageIndex + 1) + " / " + s.pages.length;
    $$(scopeSel + " .scratch-page-info").forEach(function (el) { el.textContent = txt; });
    $$(scopeSel + " [data-scratch-act='prev']").forEach(function (b) { b.disabled = s.pageIndex <= 0; });
    $$(scopeSel + " [data-scratch-act='next']").forEach(function (b) { b.disabled = s.pageIndex >= s.pages.length - 1; });
  }

  function setScratchExpanded(panel, expanded) {
    if (!panel) return;
    var wasExpanded = panel.classList.contains("expanded");
    panel.classList.toggle("expanded", expanded);
    document.body.classList.toggle("scratch-open", $$(".scratch-panel.expanded").length > 0);
    var canvas = panel.querySelector(".scratch-canvas");
    if (!canvas) return;
    var cid = canvas.id;
    if (expanded !== wasExpanded) {
      saveCurrentPage(cid);
      setTimeout(function () {
        resizeScratch(cid);
        loadPage(cid);
        updatePageInfo("#" + panel.id);
      }, 130);
    }
  }

  function closeAllScratch() {
    $$(".scratch-panel.expanded").forEach(function (p) { setScratchExpanded(p, false); });
  }

  function bindScratchControls(scopeSel) {
    var panel = $(scopeSel);
    if (!panel) return;
    $$(scopeSel + " [data-scratch-act]").forEach(function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var act = b.dataset.scratchAct;
        var canvas = $(scopeSel + " .scratch-canvas");
        if (!canvas) return;
        var cid = canvas.id;
        var s = scratch[cid];

        if (act === "toggle") {
          setScratchExpanded(panel, !panel.classList.contains("expanded"));
          return;
        }
        if (!s) return;

        if (act === "clear") {
          clearCanvas(cid);
          s.pages[s.pageIndex] = null;
        } else if (act === "prev") {
          saveCurrentPage(cid);
          if (s.pageIndex > 0) { s.pageIndex -= 1; loadPage(cid); }
        } else if (act === "next") {
          saveCurrentPage(cid);
          if (s.pageIndex < s.pages.length - 1) { s.pageIndex += 1; loadPage(cid); }
        } else if (act === "add") {
          saveCurrentPage(cid);
          s.pages.push(null);
          s.pageIndex = s.pages.length - 1;
          loadPage(cid);
        } else {
          s.mode = act === "erase" ? "erase" : "pen";
        }
        updatePageInfo(scopeSel);
      });
    });
    // 点标题栏也能展开/收起
    var head = panel.querySelector(".scratch-head");
    if (head) {
      head.addEventListener("click", function (ev) {
        if (ev.target.closest("[data-scratch-act]")) return;
        setScratchExpanded(panel, !panel.classList.contains("expanded"));
      });
    }
    updatePageInfo(scopeSel);
  }

  /* ---------------- 事件绑定 ---------------- */
    var Focus = {
      active: false,
      startedAt: 0,
      minMinutes: 0,
      hasPin: false,
      KEY: "study_focus_state",

      load: function () {
        try {
          var raw = localStorage.getItem(this.KEY);
          if (!raw) return;
          var st = JSON.parse(raw);
          if (st && st.active) {
            this.active = true;
            this.startedAt = st.startedAt || Date.now();
            this.minMinutes = st.minMinutes || 0;
            this.apply();
          }
        } catch (e) { /* ignore */ }
      },

      save: function () {
        try {
          localStorage.setItem(this.KEY, JSON.stringify({
            active: this.active, startedAt: this.startedAt, minMinutes: this.minMinutes
          }));
        } catch (e) { /* ignore */ }
      },

      elapsedMin: function () { return (Date.now() - this.startedAt) / 60000; },

      apply: function () {
        document.body.classList.toggle("focus", this.active);
        var bar = $("#focusBar");
        if (bar) {
          bar.classList.toggle("hidden", !this.active);
          if (this.active) this.tick();
        }
        var btn = $("#btnFocus");
        if (btn) btn.textContent = this.active ? "🔒 专注中" : "🎯 专注";
      },

      tick: function () {
        var self = this;
        if (!self.active) return;
        var el = $("#focusTimer");
        if (el) {
          var m = Math.floor(self.elapsedMin());
          el.textContent = "专注 " + m + " 分钟" + (self.minMinutes ? " / 需 " + self.minMinutes + " 分钟" : "");
        }
        clearTimeout(self._timer);
        self._timer = setTimeout(function () { self.tick(); }, 1000);
      },

      enter: function (minMinutes) {
        var self = this;
        self.active = true;
        self.startedAt = Date.now();
        self.minMinutes = minMinutes || 0;
        self.save();
        self.apply();
        // 尝试真全屏（用户手势内调用才有效）
        try {
          var el = document.documentElement;
          if (el.requestFullscreen) el.requestFullscreen();
          else if (el.webkitRequestFullscreen) el.webkitRequestFullscreen();
        } catch (e) { /* ignore */ }
        toast(self.minMinutes ? "已进入专注模式，至少学习 " + self.minMinutes + " 分钟" : "已进入专注模式，退出需要家长 PIN");
      },

      exit: function () {
        var self = this;
        if (self.minMinutes) {
          var need = self.minMinutes - Math.floor(self.elapsedMin());
          if (need > 0) {
            toast("还需专注 " + need + " 分钟才能退出", "err");
            return;
          }
        }
        // 校验 PIN
        self.promptPin(function (ok) {
          if (!ok) { toast("PIN 不正确，仍保持在专注模式", "err"); return; }
          self.active = false;
          self.save();
          self.apply();
          try { if (document.exitFullscreen) document.exitFullscreen(); } catch (e) {}
          toast("已退出专注模式");
        });
      },

      promptPin: function (cb) {
        var self = this;
        if (!self.hasPin) { cb(true); return; }
        var overlay = document.createElement("div");
        overlay.className = "modal show";
        overlay.innerHTML = [
          '<div class="modal-card" style="max-width:360px">',
          '<h3 style="margin:0 0 12px">家长验证</h3>',
          '<p class="muted" style="margin:0 0 12px">请输入家长 PIN 以退出专注模式</p>',
          '<input id="focusPinInput" type="password" inputmode="numeric" maxlength="6" />',
          '<div id="focusPinError" class="auth-error" style="margin-top:8px"></div>',
          '<div style="display:flex;gap:8px;margin-top:12px">',
          '<button class="btn" style="flex:1" id="focusPinCancel">取消</button>',
          '<button class="btn primary" style="flex:1" id="focusPinOk">确定</button>',
          '</div></div>'
        ].join('');
        document.body.appendChild(overlay);
        var input = $("#focusPinInput", overlay);
        var err = $("#focusPinError", overlay);
        setTimeout(function () { try { input.focus(); } catch (e) {} }, 50);
        $("#focusPinCancel", overlay).addEventListener("click", function () { overlay.remove(); });
        $("#focusPinOk", overlay).addEventListener("click", function () {
          var pin = input.value.trim();
          api("/api/focus/check-pin", { method: "POST", body: { pin: pin } })
            .then(function (d) {
              if (d.valid) { overlay.remove(); cb(true); }
              else { err.textContent = "PIN 不正确"; input.value = ""; try { input.focus(); } catch (e) {} }
            })
            .catch(function (e) { err.textContent = e.message; });
        });
        input.addEventListener("keydown", function (ev) {
          if (ev.key === "Enter") { ev.preventDefault(); $("#focusPinOk", overlay).click(); }
        });
      },

      loadSettings: function () {
        var self = this;
        return api("/api/focus/settings").then(function (d) {
          self.hasPin = !!d.has_pin;
          self.minMinutes = d.focus_minutes || 0;
          return d;
        }).catch(function () { return null; });
      },

      openSettings: function () {
        var self = this;
        self.loadSettings().then(function (d) {
          var overlay = document.createElement("div");
          overlay.className = "modal show";
          overlay.innerHTML = [
            '<div class="modal-card" style="max-width:400px">',
            '<h3 style="margin:0 0 14px">专注模式设置</h3>',
            '<label class="muted" style="display:block;margin-bottom:6px;font-size:12.5px">家长 PIN（4-6 位数字，留空则不校验）</label>',
            '<input id="focusSetPin" type="text" inputmode="numeric" maxlength="6" placeholder="未设置" />',
            '<label class="muted" style="display:block;margin:14px 0 6px;font-size:12.5px">最短专注时长（分钟，0 = 不限制）</label>',
            '<input id="focusSetMin" type="number" min="0" max="240" step="5" value="' + (d ? d.focus_minutes : 0) + '" />',
            '<div id="focusSetError" class="auth-error" style="margin-top:8px"></div>',
            '<div style="display:flex;gap:8px;margin-top:12px">',
            '<button class="btn" style="flex:1" id="focusSetCancel">取消</button>',
            '<button class="btn primary" style="flex:1" id="focusSetSave">保存</button>',
            '</div></div>'
          ].join('');
          document.body.appendChild(overlay);
          $("#focusSetCancel", overlay).addEventListener("click", function () { overlay.remove(); });
          $("#focusSetSave", overlay).addEventListener("click", function () {
            var pin = $("#focusSetPin", overlay).value.trim();
            var min = parseInt($("#focusSetMin", overlay).value || "0", 10);
            api("/api/focus/set-pin", { method: "POST", body: { pin: pin } })
              .then(function () { return api("/api/focus/set-minutes", { method: "POST", body: { minutes: min } }); })
              .then(function () {
                overlay.remove();
                self.hasPin = !!pin;
                self.minMinutes = min;
                toast("专注模式设置已保存", "ok");
              })
              .catch(function (e) { $("#focusSetError", overlay).textContent = e.message; });
          });
        });
      }
    };

  function bindEvents() {
    var logoutBtn = $("#btnLogout");
    if (logoutBtn) logoutBtn.addEventListener("click", function () { logoutUser(); });
    $$(".nav-item").forEach(function (b) {
      b.addEventListener("click", function () { switchView(b.dataset.view); });
    });

    $("#btnVoice").addEventListener("click", function () {
      state.voiceOn = !state.voiceOn;
      this.textContent = state.voiceOn ? "🔊 朗读：开" : "🔇 朗读：关";
      if (!state.voiceOn) Voice.stop();
      toast(state.voiceOn ? "语音朗读已开启" : "语音朗读已关闭");
    });

    $("#btnVoiceSet").addEventListener("click", function () { openVoiceSet(); });
    var settingsBtn = $("#btnSettings");
    if (settingsBtn) settingsBtn.addEventListener("click", function () { openSettingsPanel(); });
    $("#voiceSetClose").addEventListener("click", function () { $("#voiceSetModal").classList.add("hidden"); });
    $("#voiceSetModal").addEventListener("click", function (ev) {
      if (ev.target.id === "voiceSetModal") $("#voiceSetModal").classList.add("hidden");
    });
    $("#btnVoiceTest").addEventListener("click", function () {
      Voice.stop();
      var sample = "这道题考的是【有理数的加法】。先判断符号，再算绝对值。";
      Voice.setQueue([sample]);
      Voice.speakCurrent();
    });
    $("#btnVoiceReset").addEventListener("click", function () {
      Voice.voice = "zh-CN-XiaoxiaoNeural";
      Voice.speechRate = "-8%";
      localStorage.setItem("tts_voice", Voice.voice);
      localStorage.setItem("tts_rate", Voice.speechRate);
      openVoiceSet();
      toast("已恢复默认音色与语速");
    });
    $("#btnVoiceClearCache").addEventListener("click", async function () {
      try {
        var d = await api("/api/tts/clear");
        toast("已清空语音缓存（" + (d.removed || 0) + " 个文件）", "ok");
        openVoiceSet();
      } catch (e) { toast("清空失败：" + e.message, "err"); }
    });
    $("#rateRange").addEventListener("input", function () {
      var v = this.value;
      $("#rateLabel").textContent = (v >= 0 ? "+" : "") + v + "%";
      Voice.speechRate = (v >= 0 ? "+" : "") + v + "%";
      localStorage.setItem("tts_rate", Voice.speechRate);
    });

    // ===== 专注模式（加强版）=====
    // 真正全屏 + 隐藏导航 + PIN 后端校验 + 时长锁定 + 状态持久化

    $("#btnFocus").addEventListener("click", function () {
      if (Focus.active) Focus.exit();
      else Focus.enter(Focus.minMinutes);
    });

    // 专注条上的退出按钮（顶栏按钮被隐藏时的备用入口）
    var focusExitBtn = $("#focusExit");
    if (focusExitBtn) {
      focusExitBtn.addEventListener("click", function () { Focus.exit(); });
    }

    // 长按 / 右键 → 设置
    var focusBtn = $("#btnFocus");
    if (focusBtn) {
      focusBtn.addEventListener("contextmenu", function (ev) {
        ev.preventDefault();
        Focus.openSettings();
      });
      focusBtn.title = "点击进入/退出专注模式；右键打开设置（家长 PIN、最短时长）";
    }

    // 退出全屏时保持专注状态（不自动退出专注模式）
    document.addEventListener("fullscreenchange", function () {
      if (!document.fullscreenElement && Focus.active) {
        // 用户按 ESC 退出全屏：专注仍保持，但提示一下
      }
    });

    $("#kpSelect").addEventListener("change", function () { loadKp(this.value); });
    $("#btnCardPractice").addEventListener("click", function () {
      if (!state.kpId) return toast("先选一个知识点");
      state.kpId = $("#kpSelect").value || state.kpId;
      switchView("practice");
      $("#practiceMode").value = "kp";
      refreshPracticeTargets();
      $("#practiceTarget").value = state.kpId;
      startPractice();
    });
    $("#btnCardTutor").addEventListener("click", function () {
      switchView("tutor");
      startTutor({ kp_id: $("#kpSelect").value || state.kpId });
    });

    $("#practiceMode").addEventListener("change", refreshPracticeTargets);
    $("#btnStartPractice").addEventListener("click", startPractice);
    $("#btnTutorStart").addEventListener("click", function () { startTutor(); });
    $("#btnPlanRefresh").addEventListener("click", loadPlan);
    $("#btnExport").addEventListener("click", doExport);
    $("#btnMistakeRedo").addEventListener("click", function () {
      switchView("practice");
      $("#practiceMode").value = "diagnose";
      refreshPracticeTargets();
      startPractice();
    });
    $("#btnTodayLearn").addEventListener("click", function () {
      var o = state.overview;
      var top = (o && o.today && o.today.actions && o.today.actions[0]) || (o && o.weak_top && o.weak_top[0]);
      if (!top) return toast("先做一次练习，系统才知道从哪开始");
      openKp(top.kp_id, "card");
    });
    $("#btnGraphMode").addEventListener("click", function () {
      state.graphLayout = state.graphLayout === "chapter" ? "prereq" : "chapter";
      if (state.graph) renderGraph();
    });

    $("#modalClose").addEventListener("click", closeModal);
    $("#modal").addEventListener("click", function (ev) { if (ev.target.id === "modal") closeModal(); });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { closeModal(); Voice.stop(); } });

    $("#voicePlay").addEventListener("click", function () { Voice.pause(); });
    $("#voiceNext").addEventListener("click", function () { Voice.next(); });
    $("#voicePrev").addEventListener("click", function () { Voice.prev(); });
    $("#voiceStop").addEventListener("click", function () { Voice.stop(); });

    // 事件委托：知识点跳转 / 题目讲题
    // 规则：先判「题目」，再判「知识点」；并且只匹配真正可点的行/胶囊，
    // 避免父级容器带 data-kp 时把内部按钮的点击吞掉。
    document.addEventListener("click", (function () {
      var handled = false;
      return function (ev) {
        if (ev.target.closest("#modal, #voiceSetModal, #voiceBar")) return;   // 弹窗/语音条内不触发跳转
        var q = ev.target.closest("[data-q]");
        if (q && q.dataset.q) {
          ev.preventDefault();
          ev.stopPropagation();
          startTutorByQuestion(q.dataset.q);
          return;
        }
        var t = ev.target.closest("[data-kp]");
        // 只有知识点胶囊/行本身（不是整个面板容器）才响应跳转
        if (t && t.dataset.kp && t.matches(".chip, .row, .gnode")) {
          ev.preventDefault();
          openKp(t.dataset.kp, "card");
        }
      };
    })());

    window.addEventListener("resize", function () {
      if (state.view === "graph" && state.graph) renderGraph();
      ["scratchCanvasCard", "scratchCanvasPractice", "scratchCanvasTutor", "scratchCanvasAl"].forEach(resizeScratch);
    });

    bindAlEvents();
    ["scratchCanvasCard", "scratchCanvasPractice", "scratchCanvasTutor", "scratchCanvasAl"].forEach(initScratch);
    bindScratchControls("#scratchCard");
    bindScratchControls("#scratchPractice");
    bindScratchControls("#scratchTutor");
    bindScratchControls("#scratchAl");
    bindSpeakButtons(document);
  }

  /* ---------------- 启动 ---------------- */
  async function probeTts() {
    try {
      var d = await api("/api/tts/status");
      Voice.neural = !!d.available;
      state.ttsVoices = d.voices || [];
      if (d.voices && d.voices.length && !d.voices.some(function (v) { return v.id === Voice.voice; })) {
        Voice.voice = d.default_voice || d.voices[0].id;
      }
      var pill = $("#ttsPill");
      if (pill) {
        pill.textContent = Voice.neural ? "🔊 神经语音" : "🔊 系统语音";
        pill.className = "pill " + (Voice.neural ? "ok" : "");
        pill.title = Voice.neural ? "服务端 neural TTS（自然）" : "服务端不可用，已回落浏览器语音";
      }
      return d;
    } catch (e) {
      Voice.neural = false;
      return null;
    }
  }

  /* ---------------- 登录 / 账号 ---------------- */
  var authMode = "login";

  function showAuthOverlay() {
    var el = $("#authOverlay");
    if (el) el.classList.add("show");
  }

  function hideAuthOverlay() {
    var el = $("#authOverlay");
    if (el) el.classList.remove("show");
  }

  function bindAuthEvents() {
    var form = $("#authForm");
    if (!form || form._bound) return;
    form._bound = true;
    $$("#authOverlay [data-auth-tab]").forEach(function (b) {
      b.addEventListener("click", function () {
        authMode = b.dataset.authTab;
        $$("#authOverlay [data-auth-tab]").forEach(function (x) { x.classList.toggle("active", x === b); });
        var submit = $("#authSubmit");
        if (submit) submit.textContent = authMode === "login" ? "登录" : "注册并登录";
        var err = $("#authError");
        if (err) err.textContent = "";
      });
    });
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      var username = (($("#authUsername") || {}).value || "").trim();
      var password = ($("#authPassword") || {}).value || "";
      var errEl = $("#authError");
      var submit = $("#authSubmit");
      if (errEl) errEl.textContent = "";
      if (!username || !password) {
        if (errEl) errEl.textContent = "请输入用户名和密码";
        return;
      }
      if (submit) { submit.disabled = true; submit.textContent = "请稍候…"; }
      try {
        var data = await api("/api/auth/" + authMode, { method: "POST", body: { username: username, password: password } });
        localStorage.setItem("study_token", data.token);
        localStorage.setItem("study_username", data.user.username);
        hideAuthOverlay();
        toast("欢迎，" + data.user.username, "ok");
        await initData();
      } catch (e) {
        if (errEl) errEl.textContent = e.message;
      } finally {
        if (submit) { submit.disabled = false; submit.textContent = authMode === "login" ? "登录" : "注册并登录"; }
      }
    });
  }

  async function logoutUser() {
    try { await api("/api/auth/logout", { method: "POST", body: {} }); } catch (e) {}
    localStorage.removeItem("study_token");
    localStorage.removeItem("study_username");
    location.reload();
  }

  async function boot() {
    bindEvents();
    bindScopeEvents();
    probeTts();
    bindAuthEvents();
    var token = localStorage.getItem("study_token");
    var userTag = $("#currentUser");
    var name = localStorage.getItem("study_username") || "";
    if (userTag) userTag.textContent = name;
    if (!token) { showAuthOverlay(); return; }
    try {
      var me = await api("/api/auth/me");
      localStorage.setItem("study_username", me.user.username);
      if (userTag) userTag.textContent = me.user.username;
    } catch (e) {
      localStorage.removeItem("study_token");
      showAuthOverlay();
      return;
    }
    hideAuthOverlay();
    await initData();
    // 专注模式：恢复状态 + 读取家长设置
    try { Focus.load(); Focus.loadSettings(); } catch (e) { /* ignore */ }
  }

  async function initData() {
    try {
      var h = await api("/api/health");
      var pill = $("#healthPill");
      pill.textContent = "已连接 · " + h.kp_count + " 知识点 / " + h.question_count + " 题";
      pill.className = "pill ok";
      if (h.data_issues && h.data_issues.length) {
        pill.textContent += " · 数据警告 " + h.data_issues.length;
        pill.className = "pill bad";
      }
    } catch (e) {
      var pill2 = $("#healthPill");
      pill2.textContent = "连接失败";
      pill2.className = "pill bad";
      toast("后端未连接：" + e.message, "err");
    }
    // 先加载学科目录，再按当前册拉图谱
    await loadSubjects();
    if (scope.book) {
      try {
        var gb = await api("/api/graph?book_id=" + encodeURIComponent(scope.book) +
                           "&subject=" + encodeURIComponent(scope.subject));
        state.graph = gb;
        state.kps = gb.nodes || [];
        if (state.kps.length) {
          state.kpId = state.kps[0].id;
          await loadKpSelectors();
          await loadKp(state.kpId);
        }
        switchView("overview");
        return;
      } catch (e) { /* 回落老逻辑 */ }
    }
    // 首次加载：拉一次图谱填充下拉
    try {
      var g = await api("/api/graph");
      state.graph = g;
      state.kps = g.nodes || [];
      if (state.kps.length) {
        state.kpId = state.kps[0].id;
        await loadKpSelectors();
      }
    } catch (e) { /* 已在 health 里提示 */ }
    switchView("overview");
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();

  // 便于自测

  /* ================= 统一设置面板 ================= */
  var SettingsPanel = {
    tab: "account",
    data: null,
    _bound: false,

    open: function () {
      var m = $("#settingsModal");
      if (!m) return;
      m.classList.remove("hidden");
      this.bind();
      this.load();
    },

    close: function () {
      var m = $("#settingsModal");
      if (m) m.classList.add("hidden");
    },

    switchTab: function (name) {
      this.tab = name;
      $$("#settingsModal .settings-tab").forEach(function (t) {
        t.classList.toggle("active", t.dataset.st === name);
      });
      $$("#settingsModal .settings-pane").forEach(function (p) {
        p.classList.toggle("active", p.id === "stpane-" + name);
      });
      if (name === "audit") this.loadAudit();
    },

    load: function () {
      var self = this;
      return api("/api/settings").then(function (d) {
        self.data = d;
        // 账号
        var nm = $("#setAccountName");
        if (nm) nm.textContent = (d.account && d.account.username) || "—";
        // 大模型
        var prov = $("#setLlmProvider");
        if (prov && !prov.options.length) {
          (d.llm.providers || []).forEach(function (p) {
            var o = document.createElement("option");
            o.value = p.id;
            o.textContent = p.label + (p.hint ? "（" + p.hint + "）" : "");
            prov.appendChild(o);
          });
        }
        if (prov) prov.value = d.llm.provider || "";
        var bu = $("#setLlmBaseUrl"); if (bu) bu.value = d.llm.base_url || "";
        var md = $("#setLlmModel"); if (md) md.value = d.llm.model || "";
        var ky = $("#setLlmKey");
        if (ky) ky.value = "";
        if (ky) ky.placeholder = d.llm.has_key ? ("已保存：" + d.llm.masked_key + "（留空不修改）") : "请输入 API Key";
        self.updateLlmStatus(d.llm || {});
        // 专注
        var focus = d.focus || {};
        var fp = $("#setFocusPin");
        if (fp) fp.value = "";
        if (fp) fp.placeholder = focus.has_pin ? "已设置（留空表示不修改）" : "4-6 位数字，留空则不校验";
        var fm = $("#setFocusMinutes"); if (fm) fm.value = focus.focus_minutes || 0;
        var fs2 = $("#setFocusStatus");
        if (fs2) fs2.textContent = (focus.has_pin ? "已设置 PIN" : "未设置 PIN") + " · 最短 " + (focus.focus_minutes || 0) + " 分钟";
        // 语音
        var ve = $("#setVoiceEngine");
        if (ve) {
          ve.textContent = d.voice.tts_status && d.voice.tts_status.available
            ? "服务端神经语音（" + d.voice.tts_status.engine + "）"
            : "系统语音（服务端神经语音不可用）";
        }
        var vp = $("#setVoicePick");
        if (vp) {
          vp.innerHTML = "";
          var voices = ((d.voice || {}).tts_status || {}).voices || [];
          voices.forEach(function (v) {
            var o = document.createElement("option");
            o.value = v.id;
            o.textContent = v.name;
            vp.appendChild(o);
          });
          vp.value = Voice.voice;
        }
        var vr = $("#setVoiceRate");
        if (vr) {
          var pct = Math.round((parseFloat(Voice.speechRate || "-8%") || -8) + 100) / 100;
          vr.value = 0.95;
          var lbl = $("#setVoiceRateVal");
          if (lbl) lbl.textContent = "0.95×";
        }
      }).catch(function (e) {
        toast("读取设置失败：" + e.message, "err");
      });
    },

    updateLlmStatus: function (llm) {
      var el = $("#setLlmStatus");
      if (!el) return;
      if (llm.available) {
        el.textContent = "✓ 已接入：" + (llm.model || llm.provider);
        el.style.color = "var(--green,#35c98a)";
      } else if (llm.last_error) {
        el.textContent = "✗ " + llm.last_error;
        el.style.color = "var(--red,#f2607a)";
      } else {
        el.textContent = "未接入（使用内置规则引擎）";
        el.style.color = "";
      }
    },

    bind: function () {
      if (this._bound) return;
      this._bound = true;
      var self = this;

      $("#settingsClose").addEventListener("click", function () { self.close(); });
      $$("#settingsModal .settings-tab").forEach(function (t) {
        t.addEventListener("click", function () { self.switchTab(t.dataset.st); });
      });

      // 服务商切换 → 自动补全 base_url / model
      var prov = $("#setLlmProvider");
      if (prov) {
        prov.addEventListener("change", function () {
          var d = self.data;
          if (!d) return;
          var p = (d.llm.providers || []).filter(function (x) { return x.id === prov.value; })[0];
          if (p && p.base_url) {
            var bu = $("#setLlmBaseUrl"); if (bu && !bu.value) bu.value = p.base_url;
            var md = $("#setLlmModel"); if (md && !md.value) md.value = p.model;
          }
        });
      }

      // 保存 LLM
      var saveLlm = $("#setLlmSave");
      if (saveLlm) {
        saveLlm.addEventListener("click", function () {
          var key = ($("#setLlmKey") || {}).value || "";
          var body = {
            provider: ($("#setLlmProvider") || {}).value || "",
            base_url: ($("#setLlmBaseUrl") || {}).value || "",
            model: ($("#setLlmModel") || {}).value || "",
            api_key: key ? key : "__KEEP__",
            enabled: true,
          };
          saveLlm.disabled = true;
          api("/api/settings/llm", { method: "POST", body: body })
            .then(function () { toast("大模型已保存并启用", "ok"); return self.load(); })
            .catch(function (e) { toast("保存失败：" + e.message, "err"); })
            .finally(function () { saveLlm.disabled = false; });
        });
      }

      // 停用 LLM
      var disLlm = $("#setLlmDisable");
      if (disLlm) {
        disLlm.addEventListener("click", function () {
          api("/api/settings/llm", { method: "POST", body: { enabled: false } })
            .then(function () { toast("已停用大模型", "ok"); return self.load(); })
            .catch(function (e) { toast("停用失败：" + e.message, "err"); });
        });
      }

      // 测试连接
      var testLlm = $("#setLlmTest");
      if (testLlm) {
        testLlm.addEventListener("click", function () {
          testLlm.disabled = true;
          testLlm.textContent = "测试中…";
          api("/api/settings/llm/test", { method: "POST", body: {} })
            .then(function (d) { toast("连接成功：" + (d.reply || "").substring(0, 40), "ok"); })
            .catch(function (e) { toast("测试失败：" + e.message, "err"); })
            .finally(function () { testLlm.disabled = false; testLlm.textContent = "🧪 测试连接"; });
        });
      }

      // 语音保存
      var saveVoice = $("#setVoiceSave");
      if (saveVoice) {
        saveVoice.addEventListener("click", function () {
          var v = ($("#setVoicePick") || {}).value || Voice.voice;
          var r = parseFloat(($("#setVoiceRate") || {}).value || "0.95");
          Voice.voice = v;
          Voice.speechRate = ((r - 1) * 100).toFixed(0) + "%";
          localStorage.setItem("tts_voice", Voice.voice);
          localStorage.setItem("tts_rate", Voice.speechRate);
          toast("语音设置已保存", "ok");
        });
      }

      // 语音试听
      var testVoice = $("#setVoiceTest");
      if (testVoice) {
        testVoice.addEventListener("click", function () {
          var v = ($("#setVoicePick") || {}).value || Voice.voice;
          var old = Voice.voice;
          Voice.voice = v;
          Voice.setQueue(["你好，这是学习系统的语音试听效果。当前语速和音色已生效。"]);
          Voice.speakCurrent();
          Voice.voice = old;
        });
      }

      // 专注保存
      var saveFocus = $("#setFocusSave");
      if (saveFocus) {
        saveFocus.addEventListener("click", function () {
          var pin = ($("#setFocusPin") || {}).value || "";
          var min = parseInt(($("#setFocusMinutes") || {}).value || "0", 10) || 0;
          api("/api/focus/set-pin", { method: "POST", body: { pin: pin } })
            .then(function () { return api("/api/focus/set-minutes", { method: "POST", body: { minutes: min } }); })
            .then(function () { toast("专注设置已保存", "ok"); return self.load(); })
            .catch(function (e) { toast("保存失败：" + e.message, "err"); });
        });
      }

      // 审计
      var refreshAudit = $("#setAuditRefresh");
      if (refreshAudit) refreshAudit.addEventListener("click", function () { self.loadAudit(); });
      var scopeSel = $("#setAuditScope");
      if (scopeSel) scopeSel.addEventListener("change", function () { self.loadAudit(); });
      var clearAudit = $("#setAuditClear");
      if (clearAudit) {
        clearAudit.addEventListener("click", function () {
          var scope = (scopeSel || {}).value || "own";
          api("/api/audit/clear", { method: "POST", body: { scope: scope } })
            .then(function () { toast("审计日志已清空", "ok"); return self.loadAudit(); })
            .catch(function (e) { toast("清空失败：" + e.message, "err"); });
        });
      }

      // 退出登录
      var logout = $("#setLogout");
      if (logout) logout.addEventListener("click", function () { self.close(); logoutUser(); });
    },

    loadAudit: function () {
      var scope = ($("#setAuditScope") || {}).value || "own";
      var box = $("#setAuditList");
      if (!box) return;
      api("/api/audit/list?scope=" + encodeURIComponent(scope)).then(function (d) {
        var items = d.items || [];
        if (!items.length) {
          box.innerHTML = '<div class="audit-empty">暂无记录</div>';
          return;
        }
        var actCn = {
          login_ok: "登录成功", login_failed: "登录失败", logout: "退出登录",
          llm_saved: "修改大模型配置", llm_disabled: "停用大模型",
          focus_pin_set: "修改家长PIN", focus_minutes_set: "修改专注时长",
          reset_progress: "清空学习进度",
        };
        box.innerHTML = items.map(function (it) {
          var t = (it.created_at || "").replace("T", " ").replace("Z", "");
          var a = actCn[it.action] || it.action;
          var u = (scope === "all" && it.username) ? ('<span class="audit-user">[' + esc(it.username) + ']</span> ') : "";
          return '<div class="audit-item">' +
            '<span class="audit-time">' + esc(t) + '</span>' +
            '<span class="audit-act">' + esc(a) + '</span>' +
            u +
            '<span class="audit-detail">' + esc(it.detail || "") + '</span>' +
            '</div>';
        }).join("");
      }).catch(function (e) {
        box.innerHTML = '<div class="audit-empty">读取失败：' + esc(e.message) + '</div>';
      });
    }
  };

  function openSettingsPanel() { SettingsPanel.open(); }

  window.__study = { state: state, api: api, switchView: switchView, Voice: Voice, Focus: Focus };
  window.__studyAl = alState;   // 供自动化测试读取会话状态
})();
