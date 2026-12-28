# -*- coding: utf-8 -*-
MODULE = '通信器配置（与 ncclConfig_t 一一对应）'
INTRO = ('<b>先记住一条规则（来自 init.cc 的 <code>envConfigOverride()</code>）：环境变量 &gt; 代码里传入的 ncclConfig_t &gt; NCCL 内部默认值。</b>'
         '每个字段只要对应的环境变量已设置（不是“未指定”），就会<b>覆盖</b>代码里的值，并打印一条 INFO 日志 <code>Comm config X reset to NCCL_X=…</code>。'
         '子通信器（split / shrink 出来的）先拷贝父通信器的配置，再<b>重新应用一次</b>环境变量覆盖（<code>copyCommConfig</code>）。字段本身的含义见结构体页的 <b>ncclConfig_v22800</b>。')
E = {}
E['NCCL_COMM_BLOCKING'] = dict(t='整数（0 / 1）', s='强制通信器是阻塞还是非阻塞。',
  x='<p>只有值为 <b>0 或 1</b> 时才覆盖 <code>config.blocking</code>（<code>if (blockingEnv == 0 || blockingEnv == 1)</code>），其它值（包括默认的“未指定”）一律不动。1 = 阻塞，0 = 非阻塞（调用立刻返回 <code>ncclInProgress</code>）。</p>',
  e='<code>export NCCL_COMM_BLOCKING=0</code>', rel=['ncclConfig_v22800'])
E['NCCL_CGA_CLUSTER_SIZE'] = dict(t='整数（0 ~ 8）', s='CUDA 线程块集群（CGA cluster）的大小。',
  x='<p>0~8 之间覆盖 <code>config.cgaClusterSize</code>；<b>大于 8</b> 时打 INFO “value %d is too big. Limiting value to 8” 并截到 8（<code>NCCL_MAX_CGA_CLUSTER_SIZE = 8</code>）。enqueue.cc 里<b>只有 GPU 计算能力 ≥ 90</b>（Hopper 及以上）才真正使用它：<code>clusterSize = (compCap &gt;= 90) ? cgaClusterSize : 0</code>。</p>',
  rel=['ncclConfig_v22800'])
E['NCCL_MIN_CTAS'] = dict(t='整数（&gt; 0）', s='NCCL kernel 最少使用多少个 CTA（线程块）。',
  x='<p><b>一个 CTA 对应一条通道</b>，所以也可以理解为“最少通道数”。必须 &gt; 0 才生效，否则打 INFO “NCCL_MIN_CTAS %d is too low, leaving it set at …”。生效后还要经过校验：超过 <code>MAXCHANNELS = 64</code> 就截到 64；如果比 maxCTAs 还大，两者都设成 maxCTAs。</p>',
  e='<code>export NCCL_MIN_CTAS=16</code>', rel=['ncclConfig_v22800'])
E['NCCL_MAX_CTAS'] = dict(t='整数（&gt; 0）', s='NCCL kernel 最多使用多少个 CTA（线程块）。',
  x='<p>规则与 NCCL_MIN_CTAS 对称：必须 &gt; 0，超过 64 截到 64。把它调小可以限制 NCCL 占用的 SM 数量，给同时运行的计算 kernel 腾出资源。</p>',
  e='<code>export NCCL_MAX_CTAS=8</code>', rel=['ncclConfig_v22800'])
E['NCCL_NCHANNELS_PER_NET_PEER'] = dict(t='整数（&gt; 0）', s='每个网络对端（net peer）使用的通道数。',
  x='<p>必须 &gt; 0 才覆盖 <code>config.nChannelsPerNetPeer</code>，否则打 INFO “is too low, leaving it set at …”。</p>',
  rel=['ncclConfig_v22800'])
E['NCCL_NVLINK_UTIL_CENTRIC_SCHED_ENABLE'] = dict(t='整数（0 / 1）', s='是否启用“以 NVLink 利用率为中心的调度”。',
  x='<p>只接受 0 或 1，其它值打 INFO “is not valid, leaving it set at …”。覆盖 <code>config.nvlinkCentricSched</code>。（这个调度具体改变了什么，待读相关调度代码后补充。）</p>',
  rel=['ncclConfig_v22800'])
E['NCCL_NET'] = dict(t='字符串', s='指定使用哪个网络插件（如 IB、Socket，或外部插件名）。',
  x='<p>用 <code>ncclGetEnv("NCCL_NET")</code> 读取（不是 NCCL_PARAM）。设置了就覆盖 <code>config.netName</code>，并打 INFO “Comm config netName reset to NCCL_NET=…”；NCCL 会 malloc 一份字符串拷贝保存。（它在网络插件选择流程里的其它用途，待读 plugin/net.cc 后补充。）</p>',
  e='<code>export NCCL_NET=Socket</code>', rel=['ncclConfig_v22800'])
E['NCCL_COMM_SPLIT_SHARE_RESOURCES'] = dict(t='整数（0 / 1）', s='<code>ncclCommSplit</code> 时，子通信器是否与父通信器共享资源。',
  x='<p>不是“未指定”就覆盖 <code>config.splitShare</code>；之后校验只接受 0 / 1，别的值被改成 0。共享的内容见结构体 ncclSharedResources（连接、Proxy、CUDA 流等），好处是省连接、省显存。</p>',
  rel=['ncclConfig_v22800', 'ncclSharedResources'])
E['NCCL_COMM_SHRINK_SHARE_RESOURCES'] = dict(t='整数（0 / 1）', s='<code>ncclCommShrink</code> 时，缩小后的通信器是否与父通信器共享资源。',
  x='<p>不是“未指定”就覆盖 <code>config.shrinkShare</code>。校验只接受 0 / 1。</p>', rel=['ncclConfig_v22800'])
E['NCCL_COLLNET_ENABLE'] = dict(t='整数（0 / 1）', s='是否启用 CollNet（交换机内归约，如 SHARP）。',
  x='<p>这个变量在源码里被读了<b>两次</b>：<code>NCCL_PARAM(CollnetEnable, …)</code>（init.cc:59）和 <code>ncclGetEnv("NCCL_COLLNET_ENABLE")</code>（init.cc:1734，用 <code>strtol</code> 解析）。后者的源码注释很关键：<b>“需要在每次创建通信器时重新读取，因为用户可能在运行中途改环境变量来开关 CollNet”</b>。非“未指定”时覆盖 <code>config.collnetEnable</code> 并打 INFO “NCCL_COLLNET_ENABLE set by environment to %d.”。另外：本机检测到不支持 CollNet 时会被强制改成 0。</p>',
  e='<code>export NCCL_COLLNET_ENABLE=1</code>', rel=['ncclConfig_v22800'])
E['NCCL_CTA_POLICY'] = dict(t='整数（0 / 1 / 2）', s='CTA（线程块）使用策略。',
  x='<p>合法值来自 nccl.h：<code>NCCL_CTA_POLICY_DEFAULT = 0x00</code>、<code>NCCL_CTA_POLICY_EFFICIENCY = 0x01</code>、<code>NCCL_CTA_POLICY_ZERO = 0x02</code>（注释：NCCL performance policy）。覆盖 <code>config.CTAPolicy</code>；非法值被改回 DEFAULT。</p>',
  rel=['ncclConfig_v22800'])
E['NCCL_NVLS_NCHANNELS'] = dict(t='整数（&gt; 0）', s='NVLS 算法使用多少个 CTA（通道）。',
  x='<p>覆盖 <code>config.nvlsCTAs</code>。≤ 0 视为非法，会被恢复成“未指定”，由 NCCL 自动决定。</p>', rel=['ncclConfig_v22800'])
