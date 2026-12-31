/* NCCL 2.28.9 源码分析（初学者版）前端核心脚本
 * 兼容 file:// 本地双击离线打开 与 http:// 静态服务器，零第三方依赖。
 * 职责：
 *  - 首页（index.html）：实时统计进度、学习路线图、7 篇 24 章导航
 *  - 结构体页（structs.html）：按需加载 data/structs-Cxx.js、ConstsCore 常量表视图、
 *    三栏成员表、分节折叠/展开、双向跳转 + 多层返回栈、结构树、全局实时搜索
 *  - 环境变量页（env.html）：207 个变量检索、模块筛选、关联结构体/ConstsCore 跳转
 */
(function () {
  'use strict';

  var N = window.NCCL = window.NCCL || {};
  N.chapters = N.chapters || {};
  var pendingLoads = {};
  var loadResolvers = {};

  N.addChapter = function (chId, cards) {
    N.chapters[chId] = cards;
    if (loadResolvers[chId]) {
      var cbs = loadResolvers[chId];
      delete loadResolvers[chId];
      delete pendingLoads[chId];
      cbs.forEach(function (fn) { fn(cards); });
    }
  };

  function loadChapter(chId) {
    if (N.chapters[chId]) return Promise.resolve(N.chapters[chId]);
    if (pendingLoads[chId]) return pendingLoads[chId];
    pendingLoads[chId] = new Promise(function (resolve, reject) {
      loadResolvers[chId] = loadResolvers[chId] || [];
      loadResolvers[chId].push(resolve);
      var s = document.createElement('script');
      s.src = 'data/structs-' + chId + '.js';
      s.async = true;
      s.onerror = function () {
        delete pendingLoads[chId];
        delete loadResolvers[chId];
        reject(new Error('无法加载章节数据：data/structs-' + chId + '.js'));
      };
      document.head.appendChild(s);
    });
    return pendingLoads[chId];
  }

  /* ==================== 工具函数 ==================== */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function stripHtml(s) {
    return String(s == null ? '' : s).replace(/<[^>]+>/g, '').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/&#x27;/g, "'");
  }
  function $(id) { return document.getElementById(id); }

  /* 常见 C / CUDA / Linux 基础类型悬停提示 */
  var BASIC = {
    uint8_t: '8 位无符号整数（0~255）',
    uint16_t: '16 位无符号整数',
    uint32_t: '32 位无符号整数',
    uint64_t: '64 位无符号整数',
    int8_t: '8 位有符号整数',
    int16_t: '16 位有符号整数',
    int32_t: '32 位有符号整数',
    int64_t: '64 位有符号整数',
    size_t: '无符号大小类型（字节数或元素个数）',
    ssize_t: '有符号大小类型（可返回负值表示错误）',
    uintptr_t: '足够存下内存地址的无符号整数类型',
    cudaStream_t: 'CUDA 流：GPU 任务的顺序执行队列',
    cudaEvent_t: 'CUDA 事件：插在流中的标记点，用于同步或计时',
    cudaMemPool_t: 'CUDA 异步内存池（支持 cudaMallocAsync 流有序分配）',
    CUcontext: 'CUDA Driver API 上下文（进程在某块 GPU 上的执行环境）',
    CUdeviceptr: 'CUDA Driver API 的 GPU 显存虚拟地址（64 位无符号整数）',
    CUmemGenericAllocationHandle: 'CUDA cuMem 虚拟内存管理 API 的物理显存/多播分配句柄',
    pthread_t: 'POSIX 后台线程句柄',
    pthread_mutex_t: 'POSIX 线程互斥锁',
    pthread_cond_t: 'POSIX 线程条件变量（等待/唤醒）',
    cpu_set_t: 'Linux CPU 核心亲和性位图（指定线程可运行在哪些 CPU 核上）',
    int4: 'CUDA 内置 128 位向量类型（4 个 32 位 int，便于单指令宽访存）',
    ulong2: 'CUDA 内置 128 位向量类型（2 个 64 位无符号长整型，16 字节对齐）',
    volatile: '提醒编译器：该内存可能随时被别的线程或 GPU 改写，每次必须真实访存，不能缓存到寄存器',
    ncclComm_t: '指向 ncclComm 的指针别名（用户手里的通信器句柄）',
    ncclWindow_t: '指向 ncclWindow_vidmem 的指针别名（对称内存窗口句柄）'
  };

  function enhanceTypeHtml(tHtml) {
    if (!tHtml) return '';
    return tHtml.split(/(<[^>]+>)/).map(function (part) {
      if (part.charAt(0) === '<') return part;
      return part.replace(/\b[A-Za-z_]\w*\b/g, function (w) {
        if (BASIC[w]) return '<span class="basic-ty" title="' + esc(BASIC[w]) + '">' + w + '</span>';
        return w;
      });
    }).join('');
  }

  /* ==================== 主题切换 & 移动端侧栏 ==================== */
  function initChrome() {
    var saved = '';
    try { saved = localStorage.getItem('nccl_doc_theme') || ''; } catch (e) {}
    if (saved === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
    var themeBtn = $('theme-btn');
    function syncThemeBtn() {
      if (!themeBtn) return;
      var dark = document.documentElement.getAttribute('data-theme') === 'dark';
      themeBtn.textContent = dark ? '☀️ 浅色' : '🌙 深色';
      themeBtn.title = dark ? '切换到浅色阅读主题' : '切换到深色阅读主题';
    }
    syncThemeBtn();
    if (themeBtn) {
      themeBtn.addEventListener('click', function () {
        var dark = document.documentElement.getAttribute('data-theme') === 'dark';
        if (dark) document.documentElement.removeAttribute('data-theme');
        else document.documentElement.setAttribute('data-theme', 'dark');
        try { localStorage.setItem('nccl_doc_theme', dark ? 'light' : 'dark'); } catch (e) {}
        syncThemeBtn();
      });
    }
    var menuBtn = $('menu-btn');
    var side = document.querySelector('.side');
    if (menuBtn && side) {
      menuBtn.addEventListener('click', function () { side.classList.toggle('open'); });
      document.addEventListener('click', function (ev) {
        if (side.classList.contains('open') && !side.contains(ev.target) && !menuBtn.contains(ev.target)) {
          side.classList.remove('open');
        }
      });
    }
    var topBtn = $('top-btn');
    if (topBtn) {
      var syncTop = function () { topBtn.hidden = window.scrollY < 450; };
      window.addEventListener('scroll', syncTop, { passive: true });
      syncTop();
      topBtn.addEventListener('click', function () { window.scrollTo({ top: 0, behavior: 'smooth' }); });
    }
  }

  /* ==================== 多层跳转返回栈 ==================== */
  var STACK_KEY = 'nccl_jump_stack_v1';
  var jumpStack = [];

  function loadStack() {
    try {
      var raw = sessionStorage.getItem(STACK_KEY);
      jumpStack = raw ? JSON.parse(raw) : [];
      if (!Array.isArray(jumpStack)) jumpStack = [];
    } catch (e) { jumpStack = []; }
  }
  function saveStack() {
    try { sessionStorage.setItem(STACK_KEY, JSON.stringify(jumpStack.slice(-30))); } catch (e) {}
  }
  function pushJump(frame) {
    if (!frame || !frame.hash) return;
    var top = jumpStack[jumpStack.length - 1];
    if (top && top.page === frame.page && top.hash === frame.hash) return;
    jumpStack.push(frame);
    if (jumpStack.length > 30) jumpStack.shift();
    saveStack();
  }

  function createBackDock(currentPage, onSamePageReturn) {
    var backDock = $('back-dock');
    var backBtn = $('back-btn');
    var trailBtn = $('trail-btn');
    var clearBackBtn = $('clear-back-btn');
    var trailBox = $('back-trail');
    var trailOpen = false;

    function render() {
      if (!backDock) return;
      if (!jumpStack.length) {
        backDock.hidden = true;
        trailOpen = false;
        if (trailBox) trailBox.hidden = true;
        return;
      }
      backDock.hidden = false;
      var top = jumpStack[jumpStack.length - 1];
      backBtn.innerHTML = '↩ 返回 ' + esc(top.label) + (jumpStack.length > 1 ? ' <span class="depth-badge">第 ' + jumpStack.length + ' 层</span>' : '');
      if (trailBtn) trailBtn.hidden = jumpStack.length <= 1;
      if (trailBox) {
        trailBox.hidden = !trailOpen || jumpStack.length <= 1;
        if (!trailBox.hidden) {
          var th = '<div style="font-weight:700;color:var(--text-3);margin-bottom:4px;font-size:.75rem">跳转足迹（点击直接回到该层）</div>';
          for (var i = jumpStack.length - 1; i >= 0; i--) {
            var it = jumpStack[i];
            th += '<div class="back-trail-item" data-idx="' + i + '"><span>' + (i + 1) + '. ' + esc(it.label) + '</span><span style="color:var(--text-3);font-size:.72rem">' + esc(it.ch || it.page) + '</span></div>';
          }
          trailBox.innerHTML = th;
        }
      }
    }

    function popAndReturn(targetIdx) {
      if (!jumpStack.length) return;
      var idx = (typeof targetIdx === 'number') ? targetIdx : jumpStack.length - 1;
      var frame = jumpStack[idx];
      jumpStack = jumpStack.slice(0, idx);
      saveStack();
      trailOpen = false;
      render();
      if (!frame) return;
      if (frame.page && frame.page !== currentPage) {
        window.location.href = frame.page + frame.hash;
        return;
      }
      if (onSamePageReturn) onSamePageReturn(frame.hash);
    }

    if (backBtn) backBtn.addEventListener('click', function () { popAndReturn(); });
    if (trailBtn) trailBtn.addEventListener('click', function () { trailOpen = !trailOpen; render(); });
    if (clearBackBtn) clearBackBtn.addEventListener('click', function () { jumpStack = []; saveStack(); trailOpen = false; render(); });
    if (trailBox) {
      trailBox.addEventListener('click', function (ev) {
        var it = ev.target.closest('.back-trail-item');
        if (it) popAndReturn(parseInt(it.dataset.idx, 10));
      });
    }
    window.addEventListener('keydown', function (ev) {
      if (ev.altKey && ev.key === 'ArrowLeft' && jumpStack.length) {
        ev.preventDefault();
        popAndReturn();
      }
    });

    return { render: render, pop: popAndReturn };
  }

  /* ==================== 索引构建（来自 meta.js） ==================== */
  var indexByAnchor = {};
  var chById = {};
  var partById = {};
  var chStats = {}; // chId -> { total, done, todo }
  var chPreview = {}; // chId -> top 3 struct names

  function buildMetaMaps() {
    if (!N.meta) return;
    (N.meta.parts || []).forEach(function (p) { partById[p.id] = p; });
    (N.meta.chapters || []).forEach(function (ch) {
      chById[ch.id] = ch;
      chStats[ch.id] = { total: 0, done: 0, todo: 0 };
      chPreview[ch.id] = [];
    });
    (N.meta.index || []).forEach(function (item) {
      // [anchor, name, kind, chId, briefPlain, zh, pending, file]
      var rec = { a: item[0], n: item[1], k: item[2], ch: item[3], brief: item[4], zh: item[5], pending: item[6], file: item[7] };
      indexByAnchor[rec.a] = rec;
      var st = chStats[rec.ch];
      if (st) {
        st.total++;
        if (rec.pending === 0 && (rec.brief || rec.zh)) st.done++;
        else st.todo++;
      }
      if (chPreview[rec.ch] && chPreview[rec.ch].length < 3) {
        chPreview[rec.ch].push(rec.n);
      }
    });
  }

  function chapterBadgeHtml(chId) {
    var st = chStats[chId] || { total: 0, done: 0 };
    if (st.total > 0 && st.done === st.total) return '<span class="badge badge-info">' + st.total + ' 项</span>';
    if (st.done > 0) return '<span class="badge badge-part">已讲 ' + st.done + '/' + st.total + '</span>';
    return '<span class="badge badge-todo">待编写 · ' + st.total + '</span>';
  }

  function scrollAndFlash(el) {
    if (!el) return;
    // 若目标卡片处于收起状态，先自动展开
    var hostCard = el.closest ? el.closest('section.card') : null;
    if (hostCard && hostCard.classList.contains('is-folded')) {
      hostCard.classList.remove('is-folded');
      var fb = hostCard.querySelector('button.card-fold-btn');
      if (fb) fb.textContent = '收起';
    }
    // 若在折叠的分节内，先自动展开该分节
    if (el.classList.contains('sec-hidden') && el.dataset.sec) {
      var tbl = el.closest('table');
      if (tbl) {
        var sec = el.dataset.sec;
        var hdr = tbl.querySelector('tr.sec-row[data-sec="' + sec + '"]');
        if (hdr) hdr.classList.remove('collapsed');
        tbl.querySelectorAll('tr[data-sec="' + sec + '"]').forEach(function (r) { r.classList.remove('sec-hidden'); });
        var card = tbl.closest('section.card');
        var tog = card && card.querySelector('button.toggle-all-secs');
        if (tog) tog.textContent = '折叠全部分组';
      }
    }
    var isCard = el.matches && el.matches('section.card, article.env-card');
    el.scrollIntoView({ behavior: 'smooth', block: isCard ? 'start' : 'center' });
    el.classList.remove('flash-target');
    void el.offsetWidth;
    el.classList.add('flash-target');
  }

  /* ==================== 首页（index.html） ==================== */
  function initHome() {
    var root = $('home-root');
    if (!root || !N.meta) return;
    var totalTypes = N.meta.stats.types;
    var totalCards = N.meta.stats.cards;
    var envCount = (N.env || []).reduce(function (acc, g) { return acc + g.items.length; }, 0);
    var constCount = (N.consts && N.consts.rows) ? N.consts.rows.filter(function (r) { return r.name; }).length : 0;

    var coreParts = { P1: 1, P2: 1, P3: 1, P4: 1 };
    var advParts = { P5: 1, P6: 1 };
    var coreCnt = 0, advCnt = 0, refCnt = 0;
    (N.meta.chapters || []).forEach(function (ch) {
      var n = (chStats[ch.id] && chStats[ch.id].total) || 0;
      if (coreParts[ch.part]) coreCnt += n;
      else if (advParts[ch.part]) advCnt += n;
      else refCnt += n;
    });

    var statsEl = $('home-stats');
    if (statsEl) {
      statsEl.innerHTML =
        '<div class="stat-card"><div class="num">' + totalCards + '</div><div class="lbl">结构体 / 枚举 / 联合体卡片（源码 ' + totalTypes + ' 处）</div>' +
        '<div class="sub">核心主线 <b>' + coreCnt + '</b> · 进阶专题 <b>' + advCnt + '</b> · 查阅附录 <b>' + refCnt + '</b></div></div>' +
        '<div class="stat-card"><div class="num">' + envCount + '</div><div class="lbl">环境变量（20 个模块全覆盖）</div>' +
        '<div class="sub">含源码宏默认值、排障用法与关联结构体跳转</div></div>' +
        '<div class="stat-card"><div class="num">' + constCount + '</div><div class="lbl">基本盘核心常量（ConstsCore）</div>' +
        '<div class="sub">MAXCHANNELS=64、NCCL_STEPS=8 等上限值字典</div></div>' +
        '<div class="stat-card"><div class="num">7 篇 · 24 章</div><div class="lbl">由外到内分层 · 100% 精讲闭环</div>' +
        '<div class="sub">大章默认聚焦重点，支持跨章双向跳转与原路返回</div></div>';
    }

    var tiers = [
      { cls: '', title: '🟢 第一阶段 · 核心主线（第 1–4 篇，共 14 章）', desc: '建议初学者按顺序精读：覆盖对外 API、通信器总控、拓扑建图、入队调度、GPU 核函数与网络传输', parts: ['P1', 'P2', 'P3', 'P4'] },
      { cls: 'tier-adv', title: '🔵 第二阶段 · 进阶与扩展（第 5–6 篇，共 5 章）', desc: '按需选读：NCCL 2.28 新特性 Device API / 对称内存、GPU 发起网络 GIN、RAS 可靠性与插件 ABI', parts: ['P5', 'P6'] },
      { cls: 'tier-ref', title: '📚 第三阶段 · 工具与硬件字典（第 7 篇，共 5 章）', desc: '当工具书按需查阅，不用从头背诵：通用工具、IB Verbs、NVTX3、DOCA GPUNetIO 与 mlx5 硬件位域手册', parts: ['P7'], isRef: true }
    ];

    var mapEl = $('chapter-map');
    if (mapEl) {
      var html = '';
      tiers.forEach(function (tier) {
        html += '<div class="tier-group"><div class="tier-banner ' + tier.cls + '"><b>' + esc(tier.title) + '</b><span>' + esc(tier.desc) + '</span></div>';
        tier.parts.forEach(function (pid) {
          var part = partById[pid];
          if (!part) return;
          var chs = N.meta.chapters.filter(function (c) { return c.part === pid; });
          var pTotal = chs.reduce(function (s, c) { return s + ((chStats[c.id] && chStats[c.id].total) || 0); }, 0);
          html += '<section class="part-block' + (tier.isRef ? ' part-ref' : '') + '"><h3><span>' + esc(part.title) + '</span><span class="part-sub">' + chs.length + ' 章 · 共 ' + pTotal + ' 个类型</span></h3><div class="ch-grid">';
          chs.forEach(function (ch) {
            var st = chStats[ch.id] || { total: 0 };
            var prev = (chPreview[ch.id] || []).join(' · ');
            html += '<a class="ch-tile" href="structs.html#ch=' + ch.id + '">' +
              '<div class="ch-top"><span class="ch-id">' + ch.id + '</span>' + chapterBadgeHtml(ch.id) + '</div>' +
              '<div class="ch-name">' + esc(ch.title) + '</div>' +
              (prev ? '<div class="ch-preview" title="本章主角预览：' + esc(prev) + '">主角：' + esc(prev) + '</div>' : '') +
              '<div class="ch-meta"><span>' + ch.files.length + ' 个源码文件' + (st.total > 45 ? ' · 默认聚焦重点' : '') + '</span><span>进入 →</span></div>' +
              '</a>';
          });
          html += '</div></section>';
        });
        html += '</div>';
      });
      mapEl.innerHTML = html;
    }
  }

  /* ==================== 结构体页（structs.html） ==================== */
  function initStructs() {
    var root = $('struct-root');
    if (!root || !N.meta) return;

    loadStack();
    var currentView = 'C01'; // 'C01'..'C24' or 'ConstsCore'
    var onlyKey = false;
    var hideCopies = true;
    var allFolded = false;
    var warmStarted = false;
    var warmDone = false;
    var spyObserver = null;

    var navStructs = $('nav-structs');
    var navConsts = $('nav-consts');
    function syncTopNav() {
      if (navStructs) navStructs.classList.toggle('on', currentView !== 'ConstsCore');
      if (navConsts) navConsts.classList.toggle('on', currentView === 'ConstsCore');
    }
    if (navStructs) {
      navStructs.addEventListener('click', function (ev) {
        if (currentView === 'ConstsCore') {
          ev.preventDefault();
          navigateTo('#ch=C01', true);
        }
      });
    }

    /* ---- 左侧 7 篇 24 章导航树 ---- */
    var sideList = $('side-list');
    function renderSidebar() {
      syncTopNav();
      var html = '<div class="side-part"><div class="side-part-title">基础必备</div>' +
        '<button type="button" class="side-ch' + (currentView === 'ConstsCore' ? ' on' : '') + '" data-ch="ConstsCore">' +
        '<span><span class="ch-code">宏</span>关键常量表（ConstsCore）</span><span class="ch-cnt">43</span></button></div>';

      N.meta.parts.forEach(function (part) {
        var chs = N.meta.chapters.filter(function (c) { return c.part === part.id; });
        html += '<div class="side-part"><div class="side-part-title">' + esc(part.title) + '</div>';
        chs.forEach(function (ch) {
          var st = chStats[ch.id] || { total: 0, done: 0 };
          var isOn = currentView === ch.id;
          html += '<button type="button" class="side-ch' + (isOn ? ' on' : '') + '" data-ch="' + ch.id + '">' +
            '<span><span class="ch-code">' + ch.id + '</span>' + esc(ch.title) + '</span>' +
            '<span class="ch-cnt">' + st.total + '</span></button>';
          if (isOn && N.chapters[ch.id]) {
            var list = N.chapters[ch.id];
            var keyCards = list.filter(function (c) { return c.key && !c.copyOf; });
            var otherCards = list.filter(function (c) { return !(c.key && !c.copyOf) && (!hideCopies || !c.copyOf); });
            html += '<div class="side-subcards">';
            if (keyCards.length) {
              html += '<div class="side-sub-label">★ 本章重点（' + keyCards.length + '）</div>';
              keyCards.forEach(function (c) {
                var subTip = c.n + (c.zh ? ' — ' + c.zh : '');
                html += '<a href="#' + esc(c.a) + '" class="key-item" data-subjump="' + esc(c.a) + '" title="' + esc(subTip) + '">' +
                  '<span>★ ' + esc(c.n) + '</span>' +
                  (c.zh ? '<span class="sub-zh">' + esc(c.zh) + '</span>' : '') +
                  '</a>';
              });
            }
            if (otherCards.length) {
              if (keyCards.length) html += '<div class="side-sub-label">辅助 / 内部类型（' + otherCards.length + '）</div>';
              otherCards.forEach(function (c) {
                var subTip = c.n + (c.zh ? ' — ' + c.zh : '');
                html += '<a href="#' + esc(c.a) + '" data-subjump="' + esc(c.a) + '" title="' + esc(subTip) + '">' +
                  '<span>' + esc(c.n) + '</span>' +
                  (c.zh ? '<span class="sub-zh">' + esc(c.zh) + '</span>' : '') +
                  '</a>';
              });
            }
            html += '</div>';
          }
        });
        html += '</div>';
      });
      sideList.innerHTML = html;
    }

    function setupScrollSpy() {
      if (spyObserver) { spyObserver.disconnect(); spyObserver = null; }
      if (typeof IntersectionObserver === 'undefined') return;
      var cards = root.querySelectorAll('section.card[id]');
      if (!cards.length) return;
      spyObserver = new IntersectionObserver(function (entries) {
        for (var i = 0; i < entries.length; i++) {
          if (entries[i].isIntersecting) {
            var id = entries[i].target.id;
            sideList.querySelectorAll('.side-subcards a.active').forEach(function (a) { a.classList.remove('active'); });
            var active = sideList.querySelector('.side-subcards a[data-subjump="' + id + '"]');
            if (active) active.classList.add('active');
            break;
          }
        }
      }, { rootMargin: '-18% 0px -70% 0px', threshold: 0 });
      cards.forEach(function (el) { spyObserver.observe(el); });
    }

    sideList.addEventListener('click', function (ev) {
      var btn = ev.target.closest('button.side-ch');
      if (btn) {
        var ch = btn.dataset.ch;
        var sideEl = document.querySelector('.side');
        if (sideEl) sideEl.classList.remove('open');
        if (ch === 'ConstsCore') navigateTo('#ConstsCore', true);
        else navigateTo('#ch=' + ch, true);
        return;
      }
      var a = ev.target.closest('a[data-subjump]');
      if (a) {
        ev.preventDefault();
        var sideEl2 = document.querySelector('.side');
        if (sideEl2) sideEl2.classList.remove('open');
        navigateTo('#' + a.dataset.subjump, true);
      }
    });

    /* ---- 浮动多层返回栏 ---- */
    var backDockCtrl = createBackDock('structs.html', function (hash) {
      navigateTo(hash, 'replace');
    });
    function renderBackDock() { backDockCtrl.render(); }

    /* ---- 渲染 ConstsCore 常量表视图 ---- */
    function renderConstsView() {
      currentView = 'ConstsCore';
      if (spyObserver) { spyObserver.disconnect(); spyObserver = null; }
      renderSidebar();
      var C = N.consts || { brief: '', analogy: '', rows: [] };
      var h = '<div class="ch-header">' +
        '<div class="crumb">基础必备 · 关键宏常量</div>' +
        '<h1><span class="kind k-const">macro</span> 关键常量表（ConstsCore） <span class="badge badge-info">43 项已核对源码</span></h1>' +
        '<div class="ch-intro"><p>' + esc(C.brief) + '</p>' +
        (C.analogy ? '<div class="note ana"><span class="ntitle">🧠 通俗类比</span>' + esc(C.analogy) + '</div>' : '') +
        '</div></div>';

      h += '<section class="card is-key" id="ConstsCore"><div class="card-head"><span class="kind k-const">macro</span><h2>ConstsCore</h2><span class="zh-name">决定数组大小与流水线步数的基本盘常量</span></div>' +
        '<div class="card-body"><div class="tbl-wrap"><table class="mtbl"><thead><tr><th>常量名</th><th>源码值 / 定义位置</th><th>作用含义</th></tr></thead><tbody>';
      var secIdx = 0;
      C.rows.forEach(function (r) {
        if (r.g) {
          secIdx++;
          h += '<tr class="sec-row" data-sec="' + secIdx + '"><td colspan="3"><span class="sec-arrow">▾</span> ' + esc(r.g) + '</td></tr>';
          return;
        }
        var rid = 'ConstsCore--' + r.name.replace(/[^0-9A-Za-z_]+/g, '_');
        h += '<tr class="mrow" id="' + esc(rid) + '" data-sec="' + secIdx + '">' +
          '<td class="col-m">' + esc(r.name) + '</td>' +
          '<td class="col-t"><code>' + esc(r.value) + '</code>' + (r.src ? '<div class="src-doc">' + esc(r.src) + '</div>' : '') + '</td>' +
          '<td class="col-d">' + r.note + '</td></tr>';
      });
      h += '</tbody></table></div></div></section>';
      root.innerHTML = h;
    }

    /* ---- 渲染单张结构体卡片 ---- */
    function renderCard(c) {
      var isCopy = !!c.copyOf;
      var statusBadge = (c.written && c.pending === 0)
        ? ''
        : (c.written ? '<span class="badge badge-part">缺 ' + c.pending + ' 项</span>' : '<span class="badge badge-todo">待精讲</span>');
      var h = '<section class="card' + (c.key && !isCopy ? ' is-key' : '') + (allFolded ? ' is-folded' : '') + '" id="' + esc(c.a) + '">';
      h += '<div class="card-head">' +
        '<span class="kind k-' + esc(c.k) + '">' + esc(c.k) + '</span>' +
        '<h2>' + esc(c.n) + '</h2>' +
        (c.zh ? '<span class="zh-name">' + esc(c.zh) + '</span>' : '') +
        (c.alias ? '<span class="alias">typedef ' + esc(c.alias) + '</span>' : '') +
        (c.key && !isCopy ? '<span class="badge badge-key">★ 本章重点</span>' : '') +
        (isCopy ? '<span class="badge badge-copy">📋 副本</span>' : '') +
        statusBadge +
        '<span class="card-head-right">' +
          '<a class="perma" href="#' + esc(c.a) + '" title="复制/定位此卡片锚点">#</a>' +
          '<span class="file-loc">' + esc(c.file) + ':' + c.line + '-' + c.end + '</span>' +
          '<button type="button" class="card-fold-btn" title="收起或展开此卡片">' + (allFolded ? '展开' : '收起') + '</button>' +
        '</span>' +
        '</div>';

      // 额外元信息条（模板、条件编译、函数内局部定义、副本关系）
      var metas = [];
      if (c.tpl) metas.push('模板：<code>' + esc(c.tpl) + '</code>');
      if (c.fn) metas.push('定义在函数内部：<code>' + esc(c.fn) + '()</code>');
      if (c.cond) metas.push('条件编译：<code>' + esc(c.cond) + '</code>');
      if (c.copyOf) {
        var orig = indexByAnchor[c.copyOf];
        metas.push('与正本 <a class="tref" href="#' + esc(c.copyOf) + '" data-from="' + esc(c.a) + '">' + esc(orig ? orig.n + ' (' + orig.file + ')' : c.copyOf) + '</a> 定义完全一致，自动沿用正本解释');
      }
      if (c.copies && c.copies.length) {
        metas.push('另有 ' + c.copies.length + ' 处完全相同的拷贝：' + c.copies.slice(0, 4).map(function (cp) {
          return '<a class="tref" href="#' + esc(cp[0]) + '" data-from="' + esc(c.a) + '">' + esc(cp[1]) + '</a>';
        }).join('、') + (c.copies.length > 4 ? ' 等' : ''));
      }
      if (metas.length) h += '<div class="card-meta-bar">' + metas.map(function (m) { return '<span>' + m + '</span>'; }).join('') + '</div>';

      h += '<div class="card-body">';
      if (c.brief) h += '<div class="brief">' + c.brief + '</div>';
      if (c.what) h += '<div class="note"><span class="ntitle">📖 详细说明</span>' + c.what + '</div>';
      if (c.analogy) h += '<div class="note ana"><span class="ntitle">🧠 通俗类比</span>' + c.analogy + '</div>';
      if (c.life) h += '<div class="note life"><span class="ntitle">⏱ 生命周期（谁创建 / 谁读写 / 何时释放）</span>' + c.life + '</div>';
      if (c.example) h += '<div class="note ex"><span class="ntitle">🔢 具体例子</span>' + c.example + '</div>';

      // 双向引用芯片
      var toList = c.to || [];
      var byList = c.by || [];
      if (toList.length || byList.length) {
        h += '<div class="rel-box">';
        if (toList.length) {
          h += '<div class="chips"><span class="lab">📦 内部包含/引用（' + toList.length + '）：</span>' +
            toList.map(function (ta) {
              var rec = indexByAnchor[ta];
              var lbl = rec ? rec.n : ta;
              var title = rec ? (rec.ch + (rec.zh ? ' · ' + rec.zh : '')) : '';
              return '<a class="chip-link tref" href="#' + esc(ta) + '" data-from="' + esc(c.a) + '" title="' + esc(title) + '">' + esc(lbl) + '</a>';
            }).join('') + '</div>';
        }
        if (byList.length) {
          var initBy = 8;
          h += '<div class="chips"><span class="lab">📌 被这些结构体引用（' + byList.length + ' 处）：</span>' +
            byList.slice(0, initBy).map(function (b) {
              return '<a class="chip-link by tref" href="#' + esc(b[1]) + '" data-from="' + esc(c.a) + '" title="跳到引用处 ' + esc(b[2]) + '">' + esc(b[2]) + '</a>';
            }).join('');
          if (byList.length > initBy) {
            h += '<span class="by-extra" hidden>' +
              byList.slice(initBy).map(function (b) {
                return '<a class="chip-link by tref" href="#' + esc(b[1]) + '" data-from="' + esc(c.a) + '" title="跳到引用处 ' + esc(b[2]) + '">' + esc(b[2]) + '</a>';
              }).join('') +
              '</span><button type="button" class="by-more-btn" data-more="' + (byList.length - initBy) + '">+ 展开其余 ' + (byList.length - initBy) + ' 处</button>';
          }
          h += '</div>';
        }
        h += '</div>';
      }

      // 可展开结构树
      if (toList.length) {
        h += '<details class="tree-details" data-root="' + esc(c.a) + '"><summary>🌳 结构树：展开查看 <code>' + esc(c.n) + '</code> 的多层嵌套组成</summary><div class="tree-body">点击展开加载…</div></details>';
      }

      // 统计分节数量与每个分节的成员行数
      var secCounts = {};
      var curS = 0;
      var memberCount = 0;
      (c.rows || []).forEach(function (r) {
        if (r.s) { curS++; secCounts[curS] = 0; }
        else if (!r.g && !r.eg) { memberCount++; if (curS) secCounts[curS]++; }
      });
      var totalSecs = curS;

      if (memberCount > 0) {
        h += '<div class="tbl-bar"><span>共 <b>' + memberCount + '</b> 个成员' + (totalSecs ? ' · ' + totalSecs + ' 个功能分组（点击分组行可折叠）' : '') + '</span>' +
          (totalSecs >= 2 ? '<button type="button" class="pill-btn toggle-all-secs">折叠全部分组</button>' : '') +
          '</div>';
        var isEnum = c.k === 'enum';
        h += '<div class="tbl-wrap"><table class="mtbl"><thead><tr>' +
          '<th>' + (isEnum ? '枚举类型' : '类型') + '</th><th>' + (isEnum ? '枚举值' : '成员') + '</th><th>作用含义</th>' +
          '</tr></thead><tbody>';

        var sec = 0;
        var grpDepth = 0;
        c.rows.forEach(function (r) {
          if (r.s) {
            sec++;
            h += '<tr class="sec-row" data-sec="' + sec + '"><td colspan="3"><span class="sec-arrow">▾</span> ' + r.s +
              '<span class="sec-cnt">' + (secCounts[sec] || 0) + ' 项</span></td></tr>';
            return;
          }
          if (r.g) {
            grpDepth++;
            h += '<tr class="grp-row"' + (sec ? ' data-sec="' + sec + '"' : '') + '><td colspan="3">↳ ' + esc(r.g) + '</td></tr>';
            return;
          }
          if (r.eg) {
            grpDepth = Math.max(0, grpDepth - 1);
            return;
          }
          if (r.nested) {
            h += '<tr class="nested-row"' + (sec ? ' data-sec="' + sec + '"' : '') + '>' +
              '<td class="col-t">' + esc(r.k) + '</td>' +
              '<td class="col-m">' + esc(r.n) + '</td>' +
              '<td class="col-d">具名嵌套类型，已单独成卡 → <a class="tref" href="#' + esc(r.nested) + '" data-from="' + esc(c.a) + '">' + esc(r.n) + '</a></td></tr>';
            return;
          }
          var tCell = isEnum ? '<span class="basic-ty">' + esc(c.n) + '</span>' : enhanceTypeHtml(r.t || '');
          var dCell = '';
          if (r.d) {
            dCell = r.d;
            if (r.from) {
              var frec = indexByAnchor[r.from];
              dCell += ' <span class="from-tag">（继承自 <a class="tref" href="#' + esc(r.from) + '" data-from="' + esc(r.id) + '">' + esc(frec ? frec.n : r.from) + '</a>）</span>';
            }
          } else {
            dCell = '<span class="pend-tag">待补充详细解释</span>';
            if (r.doc) dCell += '<div class="src-doc">源码注释：' + r.doc + '</div>';
          }
          h += '<tr class="mrow' + (grpDepth > 0 ? ' in-grp' : '') + '" id="' + esc(r.id) + '"' + (sec ? ' data-sec="' + sec + '"' : '') + '>' +
            '<td class="col-t">' + tCell + '</td>' +
            '<td class="col-m">' + r.m + '</td>' +
            '<td class="col-d">' + dCell + '</td></tr>';
        });
        h += '</tbody></table></div>';
      } else {
        h += '<div style="color:var(--text-3);font-size:.86rem">（空结构体 / 占位声明，无成员变量）</div>';
      }

      h += '</div></section>';
      return h;
    }

    /* ---- 渲染整章 ---- */
    function renderChapter(chId) {
      currentView = chId;
      var ch = chById[chId];
      var cards = N.chapters[chId] || [];
      var keyCnt = cards.filter(function (c) { return c.key && !c.copyOf; }).length;
      var copyCnt = cards.filter(function (c) { return !!c.copyOf; }).length;
      if (keyCnt === 0) onlyKey = false;
      renderSidebar();
      var part = partById[ch.part];

      var visible = cards.filter(function (c) {
        if (hideCopies && c.copyOf) return false;
        if (onlyKey && !(c.key && !c.copyOf)) return false;
        return true;
      });
      var chIdx = N.meta.chapters.findIndex(function (x) { return x.id === chId; });
      var prevCh = chIdx > 0 ? N.meta.chapters[chIdx - 1] : null;
      var nextCh = chIdx < N.meta.chapters.length - 1 ? N.meta.chapters[chIdx + 1] : null;

      var h = '<div class="ch-header">' +
        '<div class="crumb">' + esc(part ? part.title : '') + ' · ' + esc(chId) + '</div>' +
        '<h1><span>' + esc(ch.title) + '</span>' + chapterBadgeHtml(chId) + '</h1>' +
        (ch.intro ? '<div class="ch-intro">' + ch.intro + '</div>' : '') +
        '<div class="ch-toolbar">' +
          '<div class="left">' +
            '<span style="font-size:.82rem;color:var(--text-3)">显示 <b>' + visible.length + '</b> / ' + cards.length + ' 张卡片</span>' +
            (keyCnt > 0 && keyCnt < cards.length ? '<button type="button" class="pill-btn' + (onlyKey ? ' on' : '') + '" id="filter-key">★ 只看本章重点（' + keyCnt + '）</button>' : '') +
            (copyCnt > 0 ? '<button type="button" class="pill-btn' + (hideCopies ? ' on' : '') + '" id="filter-copies">' + (hideCopies ? '已隐藏重复副本（' + copyCnt + '）' : '显示重复副本（' + copyCnt + '）') + '</button>' : '') +
            (visible.length >= 2 ? '<button type="button" class="pill-btn" id="fold-all-cards">' + (allFolded ? '展开全部卡片' : '收起全部卡片') + '</button>' : '') +
          '</div>' +
          '<div class="right">' +
            (prevCh ? '<button type="button" class="pill-btn" data-navch="' + prevCh.id + '">← ' + prevCh.id + '</button>' : '') +
            (nextCh ? '<button type="button" class="pill-btn" data-navch="' + nextCh.id + '">' + nextCh.id + ' →</button>' : '') +
          '</div>' +
        '</div></div>';

      if (!visible.length) {
        h += '<div class="empty-state">当前筛选条件下没有卡片。<button type="button" class="pill-btn" id="reset-filter">显示本章全部卡片</button></div>';
      } else {
        visible.forEach(function (c) { h += renderCard(c); });
      }

      var hiddenCnt = cards.length - visible.length;
      if (hiddenCnt > 0) {
        h += '<div class="ch-more-banner">' +
          '<div class="msg">当前优先展示本章 <b>' + visible.length + '</b> 张核心卡片，已折叠其余 <b>' + hiddenCnt + '</b> 张辅助/底层' + (copyCnt && hideCopies ? '或副本' : '') + '卡片（也可在左侧目录或按 <kbd>/</kbd> 直接搜索任意类型）。</div>' +
          '<button type="button" class="btn-secondary" id="expand-all-ch">展开本章全部 ' + cards.length + ' 张卡片</button>' +
          '</div>';
      }

      h += '<div class="ch-footer-nav">' +
        (prevCh ? '<button type="button" class="btn-secondary" data-navch="' + prevCh.id + '">← 上一章：' + prevCh.id + ' ' + esc(prevCh.title) + '</button>' : '<span></span>') +
        (nextCh ? '<button type="button" class="btn-primary" data-navch="' + nextCh.id + '">下一章：' + nextCh.id + ' ' + esc(nextCh.title) + ' →</button>' : '<a class="btn-secondary" href="env.html">去查阅 207 个环境变量 →</a>') +
        '</div>';

      root.innerHTML = h;
      setupScrollSpy();

      var fk = $('filter-key');
      if (fk) fk.addEventListener('click', function () { onlyKey = !onlyKey; renderChapter(chId); });
      var fc = $('filter-copies');
      if (fc) fc.addEventListener('click', function () { hideCopies = !hideCopies; renderChapter(chId); });
      var fa = $('fold-all-cards');
      if (fa) fa.addEventListener('click', function () { allFolded = !allFolded; renderChapter(chId); });
      var ea = $('expand-all-ch');
      if (ea) ea.addEventListener('click', function () { onlyKey = false; hideCopies = false; renderChapter(chId); });
      var rf = $('reset-filter');
      if (rf) rf.addEventListener('click', function () { onlyKey = false; hideCopies = false; renderChapter(chId); });
      root.querySelectorAll('button[data-navch]').forEach(function (b) {
        b.addEventListener('click', function () { navigateTo('#ch=' + b.dataset.navch, true); });
      });
    }

    /* ---- 结构树按需展开 ---- */
    function renderTreeChildren(anchor, ancestors, depth) {
      var rec = indexByAnchor[anchor];
      var chId = rec && rec.ch;
      if (!chId) return Promise.resolve('<div style="color:var(--text-3)">（无子类型）</div>');
      return loadChapter(chId).then(function (cards) {
        var card = cards.find(function (x) { return x.a === anchor; });
        if (!card || !card.to || !card.to.length) return '<div style="color:var(--text-3)">（叶子类型：不包含其他结构体）</div>';
        return card.to.map(function (ta) {
          var child = indexByAnchor[ta];
          var lbl = child ? child.n : ta;
          var zh = child && child.zh ? '<span class="tree-zh">' + esc(child.zh) + '</span>' : '';
          var cyclic = ancestors.indexOf(ta) >= 0;
          var expBtn = cyclic
            ? '<span style="color:var(--text-3);margin-right:4px" title="循环引用">↺</span>'
            : (depth < 5 ? '<button type="button" class="tree-exp" data-exp="' + esc(ta) + '" data-anc="' + esc(ancestors.concat([ta]).join(',')) + '" data-depth="' + (depth + 1) + '">+</button>' : '');
          return '<div class="tree-node">' + expBtn +
            '<span class="kind k-' + esc(child ? child.k : 'struct') + '" style="font-size:.68rem;padding:1px 5px">' + esc(child ? child.k : '') + '</span> ' +
            '<a class="tref" href="#' + esc(ta) + '" data-from="' + esc(anchor) + '">' + esc(lbl) + '</a>' + zh +
            '<div class="tree-children" hidden></div></div>';
        }).join('');
      });
    }

    function resolveOriginFrame(el) {
      var fromId = (el && el.dataset && el.dataset.from) || '';
      if (!fromId && el) {
        var tr = el.closest('tr[id]');
        var secCard = el.closest('section.card[id]');
        fromId = tr ? tr.id : (secCard ? secCard.id : ('ch=' + currentView));
      }
      var label = fromId;
      if (fromId.indexOf('--') > 0) {
        var parts = fromId.split('--');
        var srec = indexByAnchor[parts[0]];
        label = (srec ? srec.n : parts[0]) + '.' + parts[1];
      } else if (indexByAnchor[fromId]) {
        label = indexByAnchor[fromId].n;
      } else if (fromId.indexOf('ch=') === 0) {
        label = fromId.slice(3);
      }
      return { page: 'structs.html', hash: '#' + fromId, ch: currentView, label: label };
    }

    /* ---- 主内容区事件委托（折叠、反向引用展开、双向跳转、结构树） ---- */
    root.addEventListener('click', function (ev) {
      // 0) 折叠/展开单张卡片
      var foldBtn = ev.target.closest('button.card-fold-btn');
      if (foldBtn) {
        var cardEl = foldBtn.closest('section.card');
        if (cardEl) {
          var folded = cardEl.classList.toggle('is-folded');
          foldBtn.textContent = folded ? '展开' : '收起';
        }
        return;
      }

      // 0.5) 展开/收起更多反向引用芯片
      var byMore = ev.target.closest('button.by-more-btn');
      if (byMore) {
        var extra = byMore.previousElementSibling;
        if (extra && extra.classList.contains('by-extra')) {
          var opening = extra.hidden;
          extra.hidden = !opening;
          byMore.textContent = opening ? '收起' : '+ 展开其余 ' + byMore.dataset.more + ' 处';
        }
        return;
      }

      // 1) 折叠单个分节
      var secRow = ev.target.closest('tr.sec-row');
      if (secRow) {
        var sec = secRow.dataset.sec;
        var tbl = secRow.closest('table');
        var collapsing = !secRow.classList.contains('collapsed');
        secRow.classList.toggle('collapsed', collapsing);
        tbl.querySelectorAll('tr[data-sec="' + sec + '"]:not(.sec-row)').forEach(function (r) {
          r.classList.toggle('sec-hidden', collapsing);
        });
        return;
      }

      // 2) 折叠/展开卡片全部分组
      var togAll = ev.target.closest('button.toggle-all-secs');
      if (togAll) {
        var card = togAll.closest('section.card');
        var secs = card.querySelectorAll('tr.sec-row');
        var anyOpen = Array.prototype.some.call(secs, function (s) { return !s.classList.contains('collapsed'); });
        secs.forEach(function (s) { s.classList.toggle('collapsed', anyOpen); });
        card.querySelectorAll('tr[data-sec]:not(.sec-row)').forEach(function (r) { r.classList.toggle('sec-hidden', anyOpen); });
        togAll.textContent = anyOpen ? '展开全部分组' : '折叠全部分组';
        return;
      }

      // 3) 结构树子节点 +/- 展开
      var expBtn = ev.target.closest('button.tree-exp');
      if (expBtn) {
        var node = expBtn.closest('.tree-node');
        var box = node.querySelector('.tree-children');
        if (!box.hidden) {
          box.hidden = true;
          expBtn.textContent = '+';
          return;
        }
        if (box.dataset.loaded) {
          box.hidden = false;
          expBtn.textContent = '−';
          return;
        }
        expBtn.textContent = '…';
        var anc = (expBtn.dataset.anc || '').split(',').filter(Boolean);
        renderTreeChildren(expBtn.dataset.exp, anc, parseInt(expBtn.dataset.depth, 10) || 1).then(function (html) {
          box.innerHTML = html;
          box.dataset.loaded = '1';
          box.hidden = false;
          expBtn.textContent = '−';
        });
        return;
      }

      // 4) 结构体/成员双向跳转
      var link = ev.target.closest('a.tref');
      if (link) {
        var href = link.getAttribute('href') || '';
        if (href.charAt(0) !== '#') return;
        ev.preventDefault();
        pushJump(resolveOriginFrame(link));
        renderBackDock();
        navigateTo(href, true);
        return;
      }

      // 5) 点击环境变量链接（a.eref）跳去 env.html 前压入跨页返回栈
      var elink = ev.target.closest('a.eref');
      if (elink) {
        pushJump(resolveOriginFrame(elink));
      }
    });

    root.addEventListener('toggle', function (ev) {
      var det = ev.target;
      if (!det || !det.classList || !det.classList.contains('tree-details') || !det.open) return;
      if (det.dataset.loaded) return;
      var rootA = det.dataset.root;
      var body = det.querySelector('.tree-body');
      renderTreeChildren(rootA, [rootA], 1).then(function (html) {
        body.innerHTML = html;
        det.dataset.loaded = '1';
      });
    }, true);

    /* ---- 路由导航（支持跨章自动加载与大章智能聚焦） ---- */
    var navSeq = 0;
    function navigateTo(rawHash, updateUrl) {
      var seq = ++navSeq;
      var hash = (rawHash || '').replace(/^#/, '');
      if (updateUrl !== false) {
        try {
          if (window.location.hash !== '#' + hash) {
            if (updateUrl === 'replace') history.replaceState(null, '', '#' + hash);
            else history.pushState(null, '', '#' + hash);
          }
        } catch (e) { window.location.hash = '#' + hash; }
      }
      if (!hash) hash = 'ch=C01';

      if (hash === 'ConstsCore' || hash.indexOf('ConstsCore--') === 0) {
        if (currentView !== 'ConstsCore') renderConstsView();
        if (hash === 'ConstsCore') window.scrollTo({ top: 0, behavior: 'smooth' });
        else scrollAndFlash($(hash));
        return;
      }

      if (hash.indexOf('ch=') === 0) {
        var chId = hash.slice(3);
        if (!chById[chId]) chId = 'C01';
        loadChapter(chId).then(function (cards) {
          if (seq !== navSeq) return;
          var hasKeys = cards.some(function (c) { return c.key && !c.copyOf; });
          var hasCopies = cards.some(function (c) { return !!c.copyOf; });
          // 大章节（>45 张）默认先聚焦本章重点，避免刷屏压迫；小章节默认展开全部
          onlyKey = cards.length > 45 && hasKeys;
          hideCopies = hasCopies;
          allFolded = false;
          renderChapter(chId);
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }).catch(function (err) {
          root.innerHTML = '<div class="empty-state">' + esc(err.message) + '</div>';
        });
        return;
      }

      // 定位到具体卡片或成员行
      var cardAnchor = hash.indexOf('--') > 0 ? hash.split('--')[0] : hash;
      var rec = indexByAnchor[cardAnchor];
      if (!rec) {
        var found = (N.meta.index || []).find(function (x) { return x[1] === cardAnchor; });
        if (found) {
          rec = indexByAnchor[found[0]];
          hash = hash.indexOf('--') > 0 ? (found[0] + '--' + hash.split('--')[1]) : found[0];
        }
      }
      if (!rec) {
        loadChapter('C01').then(function () { onlyKey = false; renderChapter('C01'); });
        return;
      }

      loadChapter(rec.ch).then(function (cards) {
        if (seq !== navSeq) return;
        var targetCard = cards.find(function (c) { return c.a === rec.a; });
        var needRerender = (currentView !== rec.ch);
        if (currentView !== rec.ch) {
          var hasKeys = cards.some(function (c) { return c.key && !c.copyOf; });
          onlyKey = cards.length > 45 && hasKeys;
          hideCopies = cards.some(function (c) { return !!c.copyOf; });
          allFolded = false;
        }
        // 若直接跳到非重点或副本卡片，自动放开对应筛选，确保 100% 能跳到目标
        if (targetCard) {
          if (onlyKey && !(targetCard.key && !targetCard.copyOf)) { onlyKey = false; needRerender = true; }
          if (hideCopies && targetCard.copyOf) { hideCopies = false; needRerender = true; }
        }
        if (needRerender) renderChapter(rec.ch);
        var el = $(hash) || $(rec.a);
        scrollAndFlash(el);
      }).catch(function (err) {
        root.innerHTML = '<div class="empty-state">' + esc(err.message) + '</div>';
      });
    }

    window.addEventListener('hashchange', function () { navigateTo(window.location.hash, false); });

    /* ---- 全局实时搜索（结构体名 / 中文短名 / 成员名 / 文件路径 / 常量） ---- */
    var qInput = $('q');
    var qClear = $('q-clear');
    var qCount = $('q-count');
    var qRes = $('q-res');

    function warmAllChapters() {
      if (warmStarted) return;
      warmStarted = true;
      // 优先加载已编写的章节，再逐个加载剩余章节以支持全量成员名检索
      var chIds = N.meta.chapters.map(function (c) { return c.id; });
      chIds.sort(function (a, b) { return (chStats[b].done || 0) - (chStats[a].done || 0); });
      var i = 0;
      function nextBatch() {
        if (i >= chIds.length) {
          warmDone = true;
          if (qInput && qInput.value.trim()) runSearch();
          return;
        }
        var slice = chIds.slice(i, i + 4);
        i += 4;
        Promise.all(slice.map(function (cid) { return loadChapter(cid).catch(function () { return null; }); }))
          .then(function () {
            if (qInput && qInput.value.trim()) runSearch();
            setTimeout(nextBatch, 20);
          });
      }
      nextBatch();
    }

    function runSearch() {
      var raw = (qInput.value || '').trim();
      if (qClear) qClear.hidden = !raw;
      if (!raw) {
        qRes.hidden = true;
        sideList.hidden = false;
        qCount.textContent = '共 ' + N.meta.stats.cards + ' 个类型 · 按 / 快速搜索';
        return;
      }
      warmAllChapters();
      var kw = raw.toLowerCase();
      var typeHits = [];
      var memberHits = [];
      var constHits = [];

      // 1) 常量匹配
      if (N.consts && N.consts.rows) {
        N.consts.rows.forEach(function (r) {
          if (!r.name) return;
          var hay = (r.name + ' ' + r.value + ' ' + stripHtml(r.note)).toLowerCase();
          if (hay.indexOf(kw) >= 0) constHits.push(r);
        });
      }

      // 2) 全量 1464 个类型匹配（名字、中文短名、简介、文件路径）
      (N.meta.index || []).forEach(function (x) {
        var nameL = x[1].toLowerCase();
        var zhL = (x[5] || '').toLowerCase();
        var briefL = (x[4] || '').toLowerCase();
        var fileL = (x[7] || '').toLowerCase();
        var score = 0;
        if (nameL === kw) score = 100;
        else if (nameL.indexOf(kw) === 0) score = 80;
        else if (nameL.indexOf(kw) >= 0) score = 60;
        else if (zhL.indexOf(kw) >= 0) score = 50;
        else if (fileL.indexOf(kw) >= 0) score = 30;
        else if (briefL.indexOf(kw) >= 0) score = 20;
        if (score > 0) {
          if (x[6] === 0 && x[4]) score += 5; // 已精讲卡片略微靠前
          typeHits.push({ s: score, x: x });
        }
      });
      typeHits.sort(function (a, b) { return b.s - a.s || a.x[1].localeCompare(b.x[1]); });

      // 3) 已加载章节的成员名与含义匹配
      Object.keys(N.chapters).forEach(function (cid) {
        var cards = N.chapters[cid];
        for (var i = 0; i < cards.length; i++) {
          var c = cards[i];
          for (var j = 0; j < c.rows.length; j++) {
            var r = c.rows[j];
            if (!r.id) continue;
            var mPlain = stripHtml(r.m).toLowerCase();
            var dPlain = r.d ? stripHtml(r.d).toLowerCase() : '';
            var mScore = 0;
            if (mPlain === kw || mPlain.indexOf(kw + '[') === 0 || mPlain.indexOf(kw + ':') === 0) mScore = 90;
            else if (mPlain.indexOf(kw) === 0) mScore = 70;
            else if (mPlain.indexOf(kw) >= 0) mScore = 50;
            else if (dPlain && dPlain.indexOf(kw) >= 0) mScore = 20;
            if (mScore > 0) {
              memberHits.push({ s: mScore + (c.written ? 5 : 0), c: c, r: r });
              if (memberHits.length >= 200) break;
            }
          }
          if (memberHits.length >= 200) break;
        }
      });
      memberHits.sort(function (a, b) { return b.s - a.s; });

      var total = typeHits.length + memberHits.length + constHits.length;
      var loadedCnt = Object.keys(N.chapters).length;
      qCount.textContent = '命中 ' + typeHits.length + ' 类型 · ' + memberHits.length + ' 成员' +
        (constHits.length ? ' · ' + constHits.length + ' 常量' : '') +
        (warmDone ? '' : '（成员索引 ' + loadedCnt + '/24 章…）');

      var html = '';
      if (constHits.length) {
        html += '<div class="qres-group">关键常量（' + constHits.length + '）</div>';
        constHits.slice(0, 12).forEach(function (r) {
          var rid = 'ConstsCore--' + r.name.replace(/[^0-9A-Za-z_]+/g, '_');
          html += '<a class="qres-item" href="#' + esc(rid) + '"><div class="q-top"><span class="kind k-const">macro</span><span class="q-name">' + esc(r.name) + '</span><span class="q-zh">= ' + esc(r.value) + '</span></div></a>';
        });
      }
      if (typeHits.length) {
        html += '<div class="qres-group">结构体 / 枚举 / 联合体（' + typeHits.length + (typeHits.length > 40 ? '，显示前 40' : '') + '）</div>';
        typeHits.slice(0, 40).forEach(function (it) {
          var x = it.x;
          html += '<a class="qres-item" href="#' + esc(x[0]) + '">' +
            '<div class="q-top"><span class="kind k-' + esc(x[2]) + '">' + esc(x[2]) + '</span><span class="q-name">' + esc(x[1]) + '</span>' +
            (x[5] ? '<span class="q-zh">' + esc(x[5]) + '</span>' : '') + '</div>' +
            '<div class="q-sub">' + esc(x[3]) + ' · ' + esc(x[7]) + (x[4] ? ' — ' + esc(x[4]) : '') + '</div></a>';
        });
      }
      if (memberHits.length) {
        html += '<div class="qres-group">成员变量（' + memberHits.length + (memberHits.length > 50 ? '，显示前 50' : '') + '）</div>';
        memberHits.slice(0, 50).forEach(function (it) {
          html += '<a class="qres-item" href="#' + esc(it.r.id) + '">' +
            '<div class="q-top"><span class="q-name">' + esc(it.c.n) + '.' + stripHtml(it.r.m) + '</span></div>' +
            '<div class="q-sub">' + esc(it.c.ch) + ' · ' + esc(it.r.d ? stripHtml(it.r.d).slice(0, 70) : it.c.file) + '</div></a>';
        });
      }
      if (!total) {
        html = '<div style="padding:18px 8px;color:var(--text-3);font-size:.86rem;text-align:center">未找到匹配“' + esc(raw) + '”的内容</div>';
      }
      qRes.innerHTML = html;
      qRes.hidden = false;
      sideList.hidden = true;
    }

    if (qInput) {
      var timer = null;
      qInput.addEventListener('input', function () {
        clearTimeout(timer);
        timer = setTimeout(runSearch, 90);
      });
      qInput.addEventListener('focus', warmAllChapters);
      qInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          var first = qRes.querySelector('a.qres-item');
          if (first) {
            ev.preventDefault();
            var sideEl = document.querySelector('.side');
            if (sideEl) sideEl.classList.remove('open');
            navigateTo(first.getAttribute('href'), true);
          }
        } else if (ev.key === 'Escape') {
          qInput.value = '';
          runSearch();
          qInput.blur();
        }
      });
    }
    if (qClear) {
      qClear.addEventListener('click', function () { qInput.value = ''; runSearch(); qInput.focus(); });
    }
    if (qRes) {
      qRes.addEventListener('click', function (ev) {
        var a = ev.target.closest('a.qres-item');
        if (!a) return;
        ev.preventDefault();
        var sideEl = document.querySelector('.side');
        if (sideEl) sideEl.classList.remove('open');
        navigateTo(a.getAttribute('href'), true);
      });
    }

    // 全局 / 快捷键聚焦搜索
    document.addEventListener('keydown', function (ev) {
      if (ev.key === '/' && document.activeElement !== qInput && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        var tag = (document.activeElement && document.activeElement.tagName || '').toLowerCase();
        if (tag !== 'input' && tag !== 'textarea') {
          ev.preventDefault();
          if (qInput) { qInput.focus(); qInput.select(); }
        }
      }
    });

    renderBackDock();
    qCount.textContent = '共 ' + N.meta.stats.cards + ' 个类型 · 按 / 快速搜索';
    navigateTo(window.location.hash || '#ch=C01', false);
  }

  /* ==================== 环境变量页（env.html） ==================== */
  function initEnv() {
    var root = $('env-root');
    if (!root || !N.env) return;

    loadStack();
    var sideList = $('env-side');
    var qInput = $('q');
    var qClear = $('q-clear');
    var qCount = $('q-count');
    var activeMod = 'ALL';
    var totalVars = N.env.reduce(function (acc, g) { return acc + g.items.length; }, 0);

    function focusHashEnv(rawHash) {
      var h = (rawHash != null ? rawHash : (window.location.hash || '')).replace(/^#/, '');
      if (!h) return;
      if (activeMod !== 'ALL') { activeMod = 'ALL'; renderEnvSide(); renderEnvList(); }
      var el = $(h);
      if (el) scrollAndFlash(el);
    }

    var envBackDock = createBackDock('env.html', function (hash) {
      try { history.replaceState(null, '', hash); } catch (e) { window.location.hash = hash; }
      focusHashEnv(hash);
    });

    function renderEnvSide() {
      var html = '<div class="side-part"><div class="side-part-title">按功能模块筛选（共 ' + totalVars + ' 个）</div>' +
        '<button type="button" class="side-ch' + (activeMod === 'ALL' ? ' on' : '') + '" data-mod="ALL"><span>全部环境变量</span><span class="ch-cnt">' + totalVars + '</span></button>';
      N.env.forEach(function (g) {
        html += '<button type="button" class="side-ch' + (activeMod === g.id ? ' on' : '') + '" data-mod="' + esc(g.id) + '">' +
          '<span>' + esc(g.title) + '</span><span class="ch-cnt">' + g.items.length + '</span></button>';
      });
      html += '</div>';
      sideList.innerHTML = html;
    }

    function renderEnvRel(rel, envName) {
      if (!rel || !rel.length) return '';
      var chips = rel.map(function (pair) {
        var name = pair[0], anc = pair[1];
        if (name === 'ConstsCore') {
          return '<a class="chip-link env-to-struct" href="structs.html#ConstsCore" data-env="' + esc(envName) + '">ConstsCore（关键常量表）</a>';
        }
        if (anc) {
          return '<a class="chip-link env-to-struct" href="structs.html#' + esc(anc) + '" data-env="' + esc(envName) + '">' + esc(name) + '</a>';
        }
        return '<span class="chip-link" style="opacity:.7;cursor:default">' + esc(name) + '</span>';
      }).join('');
      return '<div class="env-rel"><span class="lab">🔗 相关结构体 / 常量：</span>' + chips + '</div>';
    }

    function renderEnvList() {
      var kw = (qInput && qInput.value || '').trim().toLowerCase();
      if (qClear) qClear.hidden = !kw;
      var shown = 0;
      var html = '';

      N.env.forEach(function (g) {
        if (!kw && activeMod !== 'ALL' && activeMod !== g.id) return;
        var items = g.items.filter(function (it) {
          if (!kw) return true;
          var hay = (it.n + ' ' + it.d + ' ' + it.file + ' ' + stripHtml(it.s) + ' ' + stripHtml(it.x) + ' ' + g.title).toLowerCase();
          return hay.indexOf(kw) >= 0;
        });
        if (!items.length) return;
        html += '<div class="env-mod-hdr" id="mod-' + esc(g.id) + '"><h2>' + esc(g.title) + ' <span class="badge badge-done">' + items.length + ' 个</span></h2>' +
          (g.intro ? '<div class="env-mod-intro">' + g.intro + '</div>' : '') + '</div>';
        items.forEach(function (it) {
          shown++;
          html += '<article class="env-card" id="' + esc(it.n) + '">' +
            '<div class="env-head"><h3>' + esc(it.n) + '</h3>' +
            (it.t ? '<span class="badge badge-todo">' + esc(it.t) + '</span>' : '') +
            '<a class="perma" href="#' + esc(it.n) + '" title="定位到此环境变量">#</a></div>' +
            '<div class="env-kv">' +
              '<div><b>默认值：</b><code>' + esc(it.d) + '</code></div>' +
              '<div><b>源码位置：</b><code>' + esc(it.file) + '</code></div>' +
            '</div>' +
            '<div class="env-summary">' + it.s + '</div>' +
            (it.x ? '<div class="env-detail">' + it.x + '</div>' : '') +
            (it.e ? '<div class="env-ex"><b>用法示例：</b>' + it.e + '</div>' : '') +
            renderEnvRel(it.rel, it.n) +
            '</article>';
        });
      });

      if (!shown) {
        html = '<div class="empty-state">未找到匹配“' + esc(qInput.value) + '”的环境变量。</div>';
      }
      root.innerHTML = html;
      if (qCount) qCount.textContent = '显示 ' + shown + ' / ' + totalVars + ' 个 · 按 / 搜索';
    }

    sideList.addEventListener('click', function (ev) {
      var btn = ev.target.closest('button.side-ch');
      if (!btn) return;
      activeMod = btn.dataset.mod;
      if (qInput && qInput.value) qInput.value = '';
      renderEnvSide();
      renderEnvList();
      window.scrollTo({ top: 0, behavior: 'smooth' });
      var sideEl = document.querySelector('.side');
      if (sideEl) sideEl.classList.remove('open');
    });

    // 从环境变量跳去结构体页时，把当前环境变量压入跨页返回栈
    root.addEventListener('click', function (ev) {
      var a = ev.target.closest('a.env-to-struct');
      if (!a) return;
      loadStack();
      pushJump({ page: 'env.html', hash: '#' + a.dataset.env, ch: '环境变量', label: a.dataset.env });
    });

    if (qInput) {
      var timer = null;
      qInput.addEventListener('input', function () {
        clearTimeout(timer);
        timer = setTimeout(renderEnvList, 80);
      });
      qInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape') { qInput.value = ''; renderEnvList(); qInput.blur(); }
      });
    }
    if (qClear) qClear.addEventListener('click', function () { qInput.value = ''; renderEnvList(); qInput.focus(); });

    document.addEventListener('keydown', function (ev) {
      if (ev.key === '/' && document.activeElement !== qInput && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        var tag = (document.activeElement && document.activeElement.tagName || '').toLowerCase();
        if (tag !== 'input' && tag !== 'textarea') {
          ev.preventDefault();
          if (qInput) { qInput.focus(); qInput.select(); }
        }
      }
    });

    envBackDock.render();
    renderEnvSide();
    renderEnvList();
    window.addEventListener('hashchange', function () { focusHashEnv(); });
    focusHashEnv();
  }

  /* ==================== 启动入口 ==================== */
  document.addEventListener('DOMContentLoaded', function () {
    initChrome();
    buildMetaMaps();
    var page = document.body.dataset.page;
    if (page === 'home') initHome();
    else if (page === 'structs') initStructs();
    else if (page === 'env') initEnv();
  });
})();
