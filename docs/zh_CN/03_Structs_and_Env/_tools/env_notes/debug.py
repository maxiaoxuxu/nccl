# -*- coding: utf-8 -*-
# 由原 data/env-core.js / env-debug.js 转换而来（手写的环境变量说明）
MODULE = '日志与调试'
INTRO = ''
E = {}

E['NCCL_DEBUG'] = {'d': '未设置 ＝ NONE（什么都不打印）',
 'e': '<code>export NCCL_DEBUG=INFO</code>（看初始化信息）；<code>export NCCL_DEBUG=WARN</code>（只看出错）。',
 'file': 'src/debug.cc · ncclDebugInit()',
 's': '控制 NCCL 打印<b>多详细</b>的日志。排查问题时最常用的第一个变量。',
 't': '字符串（不区分大小写）',
 'x': '<p>NCCL 的日志分 6 个级别，数字越大越啰嗦。你设置的级别 = 允许打印的"最高级别"，比它小的也会打印：</p><table '
      'class="plain"><tr><th>可设置的值</th><th>内部级别</th><th>会打印什么</th></tr><tr><td><code>VERSION</code></td><td>1</td><td>只打印 NCCL '
      '版本号一行。</td></tr><tr><td><code>WARN</code></td><td>2</td><td>版本号 + <b>警告/错误</b>（出问题时一定要看的那种，带 <code>NCCL WARN</code> '
      '字样）。</td></tr><tr><td><code>INFO</code></td><td>3</td><td>以上 + '
      '初始化过程的详细信息（用了哪些网卡、建了几条通道、选了什么算法……）。<b>最常用</b>。</td></tr><tr><td><code>ABORT</code></td><td>4</td><td>源码里只定义了这个级别名（<code>NCCL_LOG_ABORT</code>），比 INFO '
      '更严格一档；具体哪些日志用它，后续读到再补充（待核实）。</td></tr><tr><td><code>TRACE</code></td><td>5</td><td>最啰嗦，逐调用跟踪（含 <code>NCCL CALL</code> '
      '行）。</td></tr></table><p><b>源码里的细节：</b>① 没设置时内部取 <code>NCCL_LOG_NONE</code>，所以<b>默认连 WARN 都不显示</b>；② 值写错（比如拼成 <code>INFOO</code>）不会报错，也不会输出任何日志，等于没生效；③ '
      '日志每行形如 <code>主机名:进程号:线程号 [GPU序号] NCCL INFO …</code>，由 <code>ncclDebugLog()</code> 拼装。</p><p><b>通俗理解：</b>它就是日志的"音量旋钮"。要看更多细节，调大音量。</p>'}

E['NCCL_DEBUG_SUBSYS'] = {'d': 'INIT, BOOTSTRAP, ENV（三个子系统）',
 'e': '<code>NCCL_DEBUG=INFO '
      'NCCL_DEBUG_SUBSYS=INIT,NET</code>（只看初始化和网络）；<code>NCCL_DEBUG_SUBSYS=ALL</code>（全看，量很大）；<code>NCCL_DEBUG_SUBSYS=^COLL</code>（除集合通信外都看）。',
 'file': 'src/debug.cc · ncclDebugInit()',
 's': '决定日志来自<b>哪些模块</b>。NCCL_DEBUG 管"多详细"，它管"看哪几个部门的"。',
 't': '逗号分隔的名字列表；以 ^ 开头表示"取反"',
 'x': '<p>NCCL 把日志按"子系统"分类，每个子系统是一个二进制位（定义在 <code>nccl_common.h</code>）。可用名字（不区分大小写）：</p><p><code>INIT</code>(0x1) 初始化 · <code>COLL</code>(0x2) 集合通信 · '
      '<code>P2P</code>(0x4) 点对点 · <code>SHM</code>(0x8) 共享内存 · <code>NET</code>(0x10) 网络 · <code>GRAPH</code>(0x20) 拓扑图 · <code>TUNING</code>(0x40) 调优 · '
      '<code>ENV</code>(0x80) 环境变量 · <code>ALLOC</code>(0x100) 内存分配 · <code>CALL</code>(0x200) API 调用 · <code>PROXY</code>(0x400) 代理线程 · '
      '<code>NVLS</code>(0x800) · <code>BOOTSTRAP</code>(0x1000) · <code>REG</code>(0x2000) 缓冲注册 · <code>PROFILE</code>(0x4000) · <code>RAS</code>(0x8000) · '
      '<code>ALL</code> 全部。</p><p><b>规则（来自源码）：</b>① <b>不设置</b>时默认只开 <code>INIT | BOOTSTRAP | ENV</code>；② <b>一旦设置，就完全替换默认值</b>——不是"在默认基础上追加"。比如设成 '
      '<code>NET</code>，那 INIT 的日志也看不到了；③ 开头加 <code>^</code> 表示<b>反选</b>：先打开全部，再把列出的关掉，如 <code>^NET</code> = "除了网络之外都要"；④ 不认识的名字被默默忽略。</p>'}

E['NCCL_DEBUG_FILE'] = {'d': '未设置 ＝ 输出到标准输出 stdout',
 'e': '<code>export NCCL_DEBUG=INFO NCCL_DEBUG_FILE=/tmp/nccl.%h.%p.log</code>',
 'file': 'src/debug.cc · ncclDebugInit()',
 's': '把日志写到文件里，而不是屏幕上。',
 't': '文件路径（支持 %h、%p、%% 占位符）',
 'x': '<p>多卡多进程时，所有进程的日志混在屏幕上很难看。用这个变量让每个进程写自己的文件：路径里的 <code>%h</code> 会被替换成<b>主机名</b>，<code>%p</code> 被替换成<b>进程号</b>，<code>%%</code> 表示字面的百分号，其它 '
      '<code>%x</code> 原样保留。</p><p><b>源码里的细节：</b>① 只有当 <code>NCCL_DEBUG</code> 的级别<b>高于 VERSION</b>（即 WARN 及以上）时才会创建文件；② 用 <code>fopen(…, "w")</code> '
      '打开，<b>会覆盖同名旧文件</b>；③ 设为行缓冲，写一行就落盘一行；④ 文件打不开时<b>不报错</b>，悄悄退回 stdout。</p>'}

E['NCCL_DEBUG_TIMESTAMP_LEVELS'] = {'d': '只有 WARN 级别带时间戳',
 'e': '<code>NCCL_DEBUG_TIMESTAMP_LEVELS=ALL</code>（所有日志都加时间戳，方便分析各阶段耗时）',
 'file': 'src/debug.cc · ncclDebugInit()',
 's': '决定<b>哪些级别</b>的日志行前面要加时间戳。',
 't': '逗号分隔的级别名；以 ^ 开头表示取反',
 'x': '<p>可用名字：<code>ALL</code>、<code>VERSION</code>、<code>WARN</code>、<code>INFO</code>、<code>ABORT</code>、<code>TRACE</code>。不设置时源码取 '
      '<code>(1&lt;&lt;NCCL_LOG_WARN)</code>——也就是只有 WARN 行带时间戳，INFO 行不带。内部用位图保存，所以可以组合；<code>^</code> 取反的写法与 NCCL_DEBUG_SUBSYS 一致。写了不认识的名字会被静默忽略。</p>'}

E['NCCL_DEBUG_TIMESTAMP_FORMAT'] = {'d': '"[%F %T] "（形如 [2026-12-11 10:20:30] ）',
 'e': '<code>NCCL_DEBUG_TIMESTAMP_FORMAT="[%F_%T.%3f]_"</code>',
 'file': 'src/debug.cc · ncclDebugInit()',
 's': '时间戳的显示格式。',
 't': 'strftime 格式字符串',
 'x': '<p>用 C 的 <code>strftime</code> 格式（<code>%F</code>=年-月-日，<code>%T</code>=时:分:秒）。NCCL 额外支持 <code>%Nf</code>（N 为 1~9）表示<b>小数秒</b>，N 就是位数，例如 '
      '<code>%3f</code> = 毫秒。因为命令行里不好写空格，<b>下划线 _ 会被替换成空格</b>。格式串太长放不下时，会悄悄退回默认格式。</p>'}

E['NCCL_WARN_ENABLE_DEBUG_INFO'] = {'d': '0（关）',
 'e': '<code>NCCL_DEBUG=WARN NCCL_WARN_ENABLE_DEBUG_INFO=1</code>',
 'file': 'src/debug.cc · ncclDebugInit() / ncclDebugLog()',
 's': '"出了第一个 WARN 之后，自动把日志级别提到 INFO"。',
 't': '整数（0 / 非 0）',
 'x': '<p>设为非 0 后，每当打印一条 <code>WARN</code>，NCCL 就把全局级别升到 <code>INFO</code>。效果：平时保持安静（只设 WARN），一旦出问题，后面的详细信息自动冒出来，帮你捕捉出错现场，而不用一开始就产生海量日志。解析用 '
      '<code>strtoll</code>，值无效则保持默认 0。</p>'}

E['NCCL_SET_THREAD_NAME'] = {'d': '0（关）',
 'e': '<code>export NCCL_SET_THREAD_NAME=1</code>',
 'file': 'src/debug.cc · NCCL_PARAM(SetThreadName)',
 's': '给 NCCL 内部创建的线程起名字，方便调试。',
 't': '整数（只有 1 才生效）',
 'x': '<p>这是用 <code>NCCL_PARAM</code> 宏定义的参数。<code>ncclSetThreadName()</code> 里的判断是 <code>if (ncclParamSetThreadName() != 1) return;</code>——<b>必须恰好等于 1</b> '
      '才会调用 <code>pthread_setname_np</code> 改线程名（设成 2 之类的也不生效）。开启后，在 <code>top -H</code>、<code>gdb</code>、<code>nsys</code> 里能一眼分辨出哪个是 NCCL 的 Proxy 线程等。</p>'}
