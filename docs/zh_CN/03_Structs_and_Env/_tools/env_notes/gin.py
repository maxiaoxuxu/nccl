# -*- coding: utf-8 -*-
MODULE = 'GIN（GPU 发起的网络通信，src/gin）'
INTRO = ('<b>GIN = GPU-Initiated Networking</b>：让 <b>GPU kernel 自己</b>发起网络收发，而不必经过 CPU 上的 Proxy 线程。它有两种实现：<b>Proxy 方式</b>（仍由 CPU 线程代发）和 <b>GDAKI 方式</b>（GPU 直接驱动网卡，基于 DOCA GPUNetIO，见全量清单里的第三方类型）。'
         '这一组变量调节 GIN 的开关、规模和 GDAKI 的参数。名词：<b>signal / counter</b> = GIN 里用来通知“某事已完成”的两类计数槽；<b>context</b> = GIN 通信上下文（每个对应一组网络资源）；<b>QP</b> = IB 的收发队列对。')
E = {}
E['NCCL_GIN_ENABLE'] = dict(t='整数（0 / 1）', s='是否允许使用 GIN。',
  x='<p>gin_host.cc:65：为 0 时 WARN <code>GIN is disabled.</code> 并返回 <code>ncclInternalError</code>。注意先检查的是“有没有 GIN 插件”：<code>ginState-&gt;ncclGin == NULL</code> 时返回 <code>ncclInvalidUsage</code>（“GIN not supported.”）。</p>', rel=['ncclSharedResources'])
E['NCCL_GIN_TYPE'] = dict(t='整数（网络设备类型枚举值）', d='-1（不限制）', s='要求 GIN 设备必须是某一种设备类型。',
  x='<p>gin_host.cc:83：NCCL 先读第 0 号 GIN 设备的属性，把 <code>props.netDeviceType</code> 记为 <code>ginState-&gt;ginType</code>；如果本变量不是 -1 且与它不相等，就 WARN <code>GIN-capable device type mismatch.</code> 并失败。另外 plugin/net.cc:204：<b>本变量为 -1</b> 且插件的 ncclGin 还是占位值（<code>(ncclGin_t *)-1</code>）时，NCCL 会尝试内置的 <code>ncclGinIbGdaki</code>（init → devices &gt; 0 就采用）。</p>')
E['NCCL_GIN_NCONTEXTS'] = dict(t='整数', d='NCCL_GIN_MAX_CONTEXTS（= 4）', s='创建多少个 GIN 通信上下文。',
  x='<p>gin_host.cc:95：<code>ginCommCount = min(NCCL_GIN_MAX_CONTEXTS, 本变量)</code>，上限是 4（<code>NCCL_GIN_MAX_CONTEXTS</code> 定义在 gin_device_host_common.h:14）。每个上下文各自建立一套网络连接资源。</p>')
E['NCCL_GIN_SIGNAL_POOL_SIZE'] = dict(t='整数', d='64 &lt;&lt; 10（65536）', s='GIN 的 signal（信号）槽位总数。',
  x='<p>gin_host.cc:101：赋给 <code>ginState-&gt;signalSpaceSize</code>。取值必须满足 <code>0 ≤ 值 &lt; 1&lt;&lt;30</code>，否则 WARN <code>NCCL_GIN_SIGNAL_POOL_SIZE has invalid value.</code> 并改回 65536。</p>')
E['NCCL_GIN_COUNTER_POOL_SIZE'] = dict(t='整数', d='64 &lt;&lt; 10（65536）', s='GIN 的 counter（计数器）槽位总数。', x='<p>规则与 NCCL_GIN_SIGNAL_POOL_SIZE 相同，赋给 <code>ginState-&gt;counterSpaceSize</code>（gin_host.cc:106）。</p>')
E['NCCL_GIN_PROXY_QUEUE_SIZE'] = dict(t='整数', d='-1（取上限）', s='GIN Proxy 方式的队列深度。',
  x='<p>gin_host_proxy.cc:334：最大允许值 <code>maxRequests = NCCL_NET_MAX_REQUESTS × 设备的 maxRecvs</code>；本变量为 -1 就取这个最大值；超过它则 INFO 提示并改用最大值。</p>')
E['NCCL_GIN_GDAKI_QP_DEPTH'] = dict(t='整数', s='GDAKI 方式下每个 QP 的发送队列（SQ）深度。', x='<p>gin_host_gdaki.cc:617：<code>gdaki_ctx-&gt;qp_sq_size = 本变量</code>。默认 128。</p>')
E['NCCL_GIN_GDAKI_NIC_HANDLER'] = dict(t='整数（0~3）', s='GDAKI 方式下，由谁来“按门铃”驱动网卡。',
  x='<p>gin_host_gdaki.cc:624：转成 DOCA 的枚举 <code>doca_gpu_dev_verbs_nic_handler</code>：<b>0 = AUTO</b>（自动选）、<b>1 = CPU_PROXY</b>（CPU 代理）、<b>2 = GPU_SM_DB</b>（GPU 的 SM 写常规门铃）、<b>3 = GPU_SM_BF</b>（GPU 的 SM 写 BlueFlame）。默认 0。</p>')
E['NCCL_GIN_ERROR_QUERY_SEC'] = dict(t='整数（秒）', s='GDAKI 方式下，查询 QP 错误状态的最小间隔。',
  x='<p>gin_host_gdaki.cc:1038-1044：源码注释说明这类查询“很容易要花 250µs”，所以做了节流——距离上次查询不到本变量秒就直接返回；到时间才逐个对 QP 调用 <code>doca_gpu_verbs_query_last_error</code>。默认 10 秒。</p>')
