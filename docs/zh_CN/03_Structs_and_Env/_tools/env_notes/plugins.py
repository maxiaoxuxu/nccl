# -*- coding: utf-8 -*-
MODULE = '插件加载（net / tuner / profiler / env）'
INTRO = ('NCCL 支持四类<b>外部插件</b>（动态库）：<b>net</b>（自定义网络）、<b>tuner</b>（自定义算法/协议选择）、<b>profiler</b>（性能分析）、<b>env</b>（自定义环境变量来源）。'
         '插件库的<b>查找规则</b>（plugin_open.cc，四类共用）：① 变量值为空 → 打开 <code>libnccl-&lt;类型&gt;.so</code>（如 libnccl-net.so）；② 否则先把值<b>原样</b>交给 <code>dlopen</code>（可以是路径或库名；写 <code>STATIC_PLUGIN</code> 表示在可执行文件自身里找，用于静态链接）；③ 若失败，且值不含 <code>/</code>、也不是 <code>lib*.so</code> 这样的库名，再试 <code>libnccl-&lt;类型&gt;-&lt;值&gt;.so</code>。所以 <code>NCCL_NET_PLUGIN=foo</code> 会依次尝试 <code>foo</code>、<code>libnccl-net-foo.so</code>。值写 <code>none</code> 表示不加载。')
E = {}
E['NCCL_NET_PLUGIN'] = dict(t='字符串（逗号分隔的插件名列表）', d='未设置 ＝ 加载默认的 libnccl-net.so', s='指定外部网络插件。',
  x='<p><code>ncclNetInit</code>（plugin/net.cc:289）：用 <code>ncclGetEnv</code> 读取；值为 <code>none</code>（不区分大小写）被当作空列表。值按<b>逗号拆成多个插件名</b>依次尝试加载；NCCL 自带 <b>2 个内部插件（IB 和 Socket）</b>，所以外部插件最多 <code>NCCL_NET_MAX_PLUGINS - 内部个数</code> 个，超出的会被忽略（INFO 提示）；名字超过 <code>MAX_STR_LEN</code> 也会被忽略。没设置时只尝试默认库 <code>libnccl-net.so</code>。</p>',
  e='<code>export NCCL_NET_PLUGIN=aws-ofi-nccl</code>（依次尝试 aws-ofi-nccl 与 libnccl-net-aws-ofi-nccl.so）；<code>export NCCL_NET_PLUGIN=none</code>', rel=['ncclComm'])
E['NCCL_NET_PLUGIN_REF_COUNT'] = dict(t='整数', s='外部网络插件库的初始引用计数。',
  x='<p>加载每个网络插件时把它赋给该插件库记录的 <code>ncclNetPluginRefCount</code>（net.cc:307、319）。默认 0。引用计数在卸载插件时起作用，具体影响待读 net.cc 的卸载逻辑后补充。</p>')
E['NCCL_TUNER_PLUGIN'] = dict(t='字符串', d='未设置 ＝ 尝试默认 libnccl-tuner.so，再尝试在网络插件库里找 tuner 符号', s='指定外部调优插件（可以替换 NCCL 默认的算法/协议选择）。',
  x='<p><code>ncclTunerPluginLoad</code>（plugin/tuner.cc:56）：值为 <code>none</code> 直接放弃；否则按上面的规则打开库。<b>打不开时还有一个后备</b>：去<b>网络插件库</b>里找 tuner 符号（<code>ncclGetNetPluginLib(ncclPluginTypeTuner)</code>）——所以一个插件库可以同时提供 net 和 tuner。成功后保存到 <code>comm-&gt;tuner</code>。</p>', rel=['ncclComm'])
E['NCCL_PROFILER_PLUGIN'] = dict(t='字符串', s='指定外部 profiler 插件。',
  x='<p>plugin/profiler.cc:54：值为 <code>none</code> 就不加载；否则按统一规则打开 <code>libnccl-profiler[-值].so</code>。profiler 插件会收到 NCCL 在 group / 集合通信 / P2P / Proxy 各层产生的事件。</p>')
E['NCCL_ENV_PLUGIN'] = dict(t='字符串', s='指定外部<b>环境变量插件</b>（让 NCCL 从别的来源读取配置）。',
  x='<p>plugin/env.cc:40：这里直接用 <code>getenv</code> 读取（而不是 ncclGetEnv——因为 ncclGetEnv 本身就依赖这个插件，会递归）。值为 <code>none</code> 不加载；否则打开 <code>libnccl-env[-值].so</code>，取 <code>getNcclEnv_v1</code> 符号；成功后 <code>ncclGetEnv</code> 会先问这个插件。参见环境变量页开头对 ncclGetEnv 的说明。</p>')
E['NCCL_TUNER_CONFIG_FILE'] = dict(t='字符串（文件路径）', d='nccl_tuner.conf（当前目录）', s='【示例插件的变量】示例调优插件读取的 CSV 配置文件。',
  x='<p>这个变量<b>不在 NCCL 核心里</b>，而在示例调优插件 <code>ext-tuner/example/plugin.c:334</code>（用 <code>getenv</code> 读取，默认文件名 <code>nccl_tuner.conf</code>）。它演示“用配置文件覆盖 NCCL 的算法/协议选择”。只有当你加载这个示例插件时才有意义。</p>')
