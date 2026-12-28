# -*- coding: utf-8 -*-
MODULE = 'Inspector 插件的变量（ext-profiler/inspector，非 NCCL 核心）'
INTRO = ('<b>Inspector</b> 是源码树里自带的一个 profiler 插件（<code>ext-profiler/inspector</code>），按通信器、按集合通信记录性能与元数据日志。下面这些变量由它自己用 <code>getenv</code> 读取，<b>只在加载该插件后有意义</b>；插件启动时 rank 0 会打印所有这些变量的当前值（<code>showInspectorEnvVars</code>）。')
E = {}
E['NCCL_INSPECTOR_ENABLE'] = dict(t='整数（0 / 非 0）', d='0（关）', s='是否启用 Inspector 插件。', x='<p><code>inspectorGlobalInit</code>：<code>enable = str ? atoi(str) : 0</code>，为 0 时打印 <code>NCCL Inspector Plugin DISABLED</code> 并返回“已禁用”错误，插件不工作。</p>')
E['NCCL_INSPECTOR_DUMP_THREAD_ENABLE'] = dict(t='整数（0 / 非 0）', d='1（开）', s='是否启用后台“定时落盘”线程。', x='<p>默认开启。注意：线程开启<b>还需要</b>下面的间隔 &gt; 0 才会真正启动（间隔为 0 时只打 INFO 说明，不启动内部线程）。</p>')
E['NCCL_INSPECTOR_DUMP_THREAD_INTERVAL_MICROSECONDS'] = dict(t='整数（微秒）', d='0', s='落盘线程两次写盘之间的间隔。', x='<p><code>strtoull(str, 0, 0)</code> 解析（支持 0x 前缀）。<b>为 0（默认）时，即使 DUMP_THREAD_ENABLE 为 1 也不启动落盘线程</b>：INFO 提示 <code>dump thread enabled but … is 0; not starting internal dump thread</code>。</p>')
E['NCCL_INSPECTOR_DUMP_VERBOSE'] = dict(t='整数（0 / 非 0）', d='0（关）', s='是否输出详细内容（含事件轨迹 event_trace）。', x='<p>插件里的说明文字：Enable/disable verbose dumping (event_trace)。默认关闭。</p>')
E['NCCL_INSPECTOR_DUMP_DIR'] = dict(t='字符串（目录）', d='未设置 ＝ 自动生成目录名', s='日志输出目录。',
  x='<p><code>genDumpDir</code>：设置了就用它；没设置则用 <code>nccl-inspector-&lt;SLURM_JOBID&gt;</code>（见下一条），读不到合法作业号就用 <code>nccl-inspector-unknown-jobid</code>。</p>')
E['SLURM_JOBID'] = dict(t='整数（SLURM 作业号）', d='未设置', s='【SLURM 调度器的变量】Inspector 用它给日志目录起名。',
  x='<p>这不是 NCCL 的变量，而是 SLURM 集群调度器设置的作业号。Inspector 的 <code>genDumpDir</code> 在 NCCL_INSPECTOR_DUMP_DIR 没设置时读取它（<code>strtol</code> 解析），生成目录名 <code>nccl-inspector-&lt;作业号&gt;</code>；解析失败或没有该变量就用 <code>unknown-jobid</code>。</p>')
