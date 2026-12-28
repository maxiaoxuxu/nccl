# -*- coding: utf-8 -*-
MODULE = '算法 / 协议 / 线程 / 通道数调优'
INTRO = ('NCCL 每次集合通信都要在 <b>算法</b>（Tree、Ring、CollNetDirect、CollNetChain、NVLS、NVLSTree、PAT）和 <b>协议</b>（LL、LL128、Simple）的组合里挑一个最快的，再决定用几条通道、每条几个线程。'
         '这一组变量就是用来<b>干预这些选择</b>的。排查性能问题时最常用，但<b>改之前要明白：NCCL 默认的选择通常已经是最优的</b>。'
         '名词：<b>LL</b> = 低延迟协议（小消息快，带宽利用率约一半）；<b>LL128</b> = 折中；<b>Simple</b> = 大消息带宽最高。通道、线程的含义见结构体页的 ncclChannel、ConstsCore。')
E = {}

_FMT = ('<p><b>格式</b>（源码 tuning.cc 的注释，<code>parseList</code> 实现，名字用 <code>strcasecmp</code> 比较，<b>不区分大小写</b>）：元素之间用逗号；可以在元素列表前加“函数名:”前缀，只对该集合通信生效；不同前缀的映射之间用分号隔开；<b>只有第一段可以省略前缀</b>（表示对所有函数生效）；元素前加 <code>^</code> 表示“除了它们以外”。</p>')

E['NCCL_ALGO'] = dict(t='字符串', d='未设置 ＝ 所有算法都允许，由 NCCL 自己挑最快的', s='限定可以使用哪些算法（Tree / Ring / CollNetDirect / CollNetChain / NVLS / NVLSTree / PAT）。',
  x=_FMT + '<p><b>源码里的示例</b>：</p><ul>'
     '<li><code>NCCL_ALGO="ring,collnetdirect;allreduce:tree,collnetdirect;broadcast:ring"</code>：对所有函数启用 ring 和 collnetdirect；然后 allreduce 改为 tree 和 collnetdirect，broadcast 改为 ring。</li></ul>'
     '<p><b>要点</b>：① 它只是“允许列表”，最终还要受拓扑/硬件条件限制（例如单机时 NVLSTree 会被禁用，没有 NVSwitch 时 CollNetDirect 会被禁用）；② 设置后 rank 0 会在 INFO（ENV 子系统）里打印一张“Enabled NCCL Func/Proto/Algo Matrix”表，直观显示每个函数启用了哪些；③ 如果最后没有任何可用算法，报错信息里会带上 <code>NCCL_ALGO was set to …</code>（enqueue.cc:1851）；④ 设置了 NCCL_ALGO 或 NCCL_PROTO 后，<code>NCCL_CTA_POLICY_EFFICIENCY</code> 的自动调整不再生效（enqueue.cc:1950）。</p>',
  e='<code>export NCCL_ALGO=Ring</code>（只用 Ring）；<code>export NCCL_ALGO=^Tree</code>（除了 Tree）；<code>export NCCL_ALGO="allreduce:ring;allgather:ring"</code>')

E['NCCL_PROTO'] = dict(t='字符串', d='未设置 ＝ LL、Simple 允许；LL128 为“自动”（见说明）', s='限定可以使用哪些协议（LL / LL128 / Simple）。',
  x=_FMT + '<p><b>源码里的示例</b>：</p><ul><li><code>NCCL_PROTO="LL,Simple;allreduce:^LL"</code>：对所有函数启用 LL 和 Simple，但 allreduce 用“除了 LL 以外的”。</li>'
     '<li><code>NCCL_PROTO="^LL128;allreduce:LL128"</code>：启用除 LL128 以外的全部，但 allreduce 只用 LL128。</li></ul>'
     '<p><b>LL128 的“自动”规则</b>：默认情况下 LL、Simple 的允许值是 1，<b>LL128 是 2（自动）</b>。自动时 LL128 只在满足条件时才打开（tuning.cc:480）：Hopper/Blackwell（计算能力 ≥ 90）且 NCCL_LL128_C2C 为 1 时，跨网路径类型要 ≤ PXN；否则只允许到 PXB；并且机内路径类型 ≤ NVB、所有 GPU 计算能力一致。</p>')

E['NCCL_LL128_C2C'] = dict(t='整数（0 / 1）', s='Hopper/Blackwell 上，LL128 默认能不能跨 C2C 链路使用。',
  x='<p>只影响 LL128 的“自动”判断（见 NCCL_PROTO）。为 1（默认）且最小计算能力 ≥ 90：LL128 默认可用于所有距离 ≤ <code>PATH_PXN</code> 的连接；否则只到 <code>PATH_PXB</code>。设为 0 且计算能力 ≥ 90 时会打 INFO：<code>Disabling LL128 over all PxN connections (PXB and C2C). This ensures that no C2C link will be used by LL128.</code></p>')

E['NCCL_NTHREADS'] = dict(t='整数（32 的倍数）', d='-2（使用内部默认值）', s='每个 CTA（线程块）使用多少个线程（Simple 与 LL 协议）。',
  x='<p>由 <code>getNthreads</code> 校验：<b>&gt; 0 时</b>必须是 <code>WARP_SIZE = 32</code> 的倍数，否则 INFO <code>Invalid … (must be a multiple of 32)</code> 并改成上限；超过上限改成上限；低于下限改成下限。≤ 0（默认 -2）则用内部默认值。取值范围：下限 <code>2×WARP_SIZE = 64</code>；上限 Simple 为 <code>NCCL_SIMPLE_MAX_NTHREADS = 512</code>、LL 为 <code>NCCL_LL_MAX_NTHREADS = 512</code>。Simple 协议的默认线程数：Ring 的“机内带宽 × 通道数”不超过 PCI 带宽时取 256，否则取 512。</p>')

E['NCCL_LL128_NTHREADS'] = dict(t='整数（32 的倍数）', d='-2（使用内部默认值）', s='LL128 协议每个 CTA 使用多少线程。',
  x='<p>校验规则同 NCCL_NTHREADS；范围：下限 <code>NCCL_LL128_MAX_NTHREADS/4 = 160</code>，上限与默认都是 <code>NCCL_LL128_MAX_NTHREADS = 640</code>。</p>')

E['NCCL_THREAD_THRESHOLDS'] = dict(t='字符串：6 个整数，空格分隔', d='未设置 ＝ 内部默认（见说明）', s='覆盖 Tree 和 Ring 两种算法、三种协议的“线程数阈值”。',
  x='<p>格式（<code>sscanf("%ld %ld %ld %ld %ld %ld")</code>）：前 3 个是 <b>Tree</b> 的 LL / LL128 / Simple，后 3 个是 <b>Ring</b> 的 LL / LL128 / Simple；<b>负数表示“不覆盖”</b>，只有 ≥ 0 的值才生效。结果写入 ncclComm 的 <code>threadThresholds[算法][协议]</code>。</p>'
     '<p><b>这个阈值用来干什么</b>（enqueue.cc:1867 起）：决定一次集合通信<b>用几条通道</b>——数据量小时就少用通道。例如 CollNet Direct 分支：只要 <code>nBytes &lt; 通道数 × 每通道线程数 × 阈值</code> 就把通道数减 1（nc--）。默认阈值来自 <code>NCCL_LL_THREAD_THRESHOLD = 8</code>、<code>NCCL_LL128_THREAD_THRESHOLD = 8</code>、<code>NCCL_SIMPLE_THREAD_THRESHOLD = 64</code>；Ring+LL 还要乘以 nRanks；CollNet Direct / Chain 的 Simple 固定为 512。INFO 日志 “threadThresholds …” 会打印最终值。</p>',
  rel=['ncclComm'])

E['NCCL_PAT_ENABLE'] = dict(t='整数（0 / 1 / 2）', s='是否启用 PAT 算法（并行聚合树，只用于 AllGather / ReduceScatter）。',
  x='<p><code>ncclPatEnable</code> 的逻辑：计算能力 &lt; 60 一律返回 0（PAT 需要 SM60 以上的 CUDA 原子操作）；值不是 2 时直接使用该值（0 禁用 / 1 启用）；<b>2（默认，自动）</b>：只有“每个节点只有 1 个 GPU”（<code>nNodes == nRanks</code>）且网络设备类型是普通主机类型（不是卸载/解包设备）时才启用。另外 tuning.cc 里 PAT 只会被用于 AllGather 和 ReduceScatter，AllReduce 直接跳过。</p>')

E['NCCL_NET_OVERHEAD'] = dict(t='整数（纳秒）', d='-2（按 CPU 型号取默认）', s='调优模型里“发起一次网络发送的软件开销”。',
  x='<p>源码注释：Network post overhead in ns (1000 = 1 us)。值不是 -2 时 <code>× 0.001</code> 换算成微秒使用；默认：Intel x86 为 1.0 µs，AMD x86 为 2.0 µs，其它 1.0 µs。Simple 协议里这项开销会乘以 3。它只影响<b>调优模型对延迟的估计</b>，从而影响选哪种算法，不影响实际网络。</p>')

E['NCCL_CHUNK_SIZE'] = dict(t='整数（字节）', s='覆盖点对点（Send/Recv）的 chunk 大小。',
  x='<p>在 P2P 参数计算处（enqueue.cc:822、840）：值非 0 时直接令每个方向的 <code>chunkSize[dir] = 本变量</code>；为 0（默认）则由 NCCL 按协议和数据量计算。</p>')

E['NCCL_P2P_LL_THRESHOLD'] = dict(t='整数（字节）', s='点对点（Send/Recv）使用 LL 协议的数据量上限（按每通道计）。',
  x='<p>代码：<code>thresholdLL = 通道数上限 × 本变量</code>，<code>protoLL[dir] &amp;= bytes[dir] &lt;= thresholdLL</code>——也就是该方向要传的字节数不超过 <code>thresholdLL</code> 才允许用 LL。默认 16384（16KB）。</p>')

E['NCCL_NVLSTREE_MAX_CHUNKSIZE'] = dict(t='整数（字节）', d='-2（自动）', s='NVLS Tree 算法的 chunk 大小上限。',
  x='<p>enqueue.cc:2062：值为 -2 时自动取：<b>节点数 ≥ 4 用 65536，否则用 <code>nvlsChunkSize</code></b>（见 NCCL_NVLS_CHUNKSIZE）；然后 <code>chunkSize = min(chunkSize, 上限)</code>。之后还会按数据量逐级缩小（数据量相对并发操作数偏小时依次降到 262144 / 131072 / 65536 / 32768）。</p>')

E['NCCL_L1_SHARED_MEMORY_CARVEOUT'] = dict(t='整数（百分比）', s='为 NCCL 的 kernel 设置 L1 缓存与共享内存的划分偏好。',
  x='<p>非 0 时，初始化 kernel 时对每个 kernel 调用 <code>cudaFuncSetAttribute(…, cudaFuncAttributePreferredSharedMemoryCarveout, carveout)</code>（enqueue.cc:60-62）。这是 CUDA 的属性：共享内存占“L1 + 共享内存”总容量的偏好百分比。为 0（默认）则不设置。</p>')

E['NCCL_MEM_SYNC_DOMAIN'] = dict(t='整数（CUDA 枚举 cudaLaunchMemSyncDomain）', d='cudaLaunchMemSyncDomainRemote', s='NCCL kernel 使用的“内存同步域”。',
  x='<p>源码注释：NCCL uses the “Remote” Mem Sync domain by default。只有<b>计算能力 ≥ 90 且驱动 ≥ 12000</b> 时才作为启动属性 <code>CU_LAUNCH_ATTRIBUTE_MEM_SYNC_DOMAIN</code> 设置（enqueue.cc:1615-1619，CUDART ≥ 12000 编译）。取值是 CUDA 的 <code>cudaLaunchMemSyncDomain</code> 枚举（Default 或 Remote）。</p>')

E['NCCL_GRAPH_REGISTER'] = dict(t='整数（0 / 1）', s='CUDA Graph 捕获期间，是否把用户缓冲当作“已注册”（用于零拷贝）。',
  x='<p>入队时判断 <code>regBuff</code>（enqueue.cc:1941、1957）：缓冲本身已注册且有效，<b>或者</b>“正在捕获 CUDA Graph 且本变量非 0”，都算已注册。默认 1。这个 regBuff 会传给调优插件的 <code>getCollInfo</code>，影响选择。</p>')

E['NCCL_MIN_NCHANNELS'] = dict(t='整数', d='-2（不覆盖）', s='至少使用多少条通道（新名字）。',
  x='<p><code>ncclMinNchannels()</code>：先看旧名字 NCCL_MIN_NRINGS，再看本变量（<b>本变量优先</b>）；&gt; <code>MAXCHANNELS = 64</code> 就截到 64（INFO 提示）；&lt; 0 当作 0。connect.cc 里注释：允许先用 MAX 限制只用前面的通道，再用 MIN 把它们<b>复制</b>到更多通道（<code>copyChannels</code>）。</p>')
E['NCCL_MIN_NRINGS'] = dict(t='整数', d='-2（不覆盖）', s='至少使用多少条通道（旧名字，被 NCCL_MIN_NCHANNELS 覆盖）。',
  x='<p>早期把通道叫 “ring”，所以有 NRINGS 这个旧名字。逻辑同 NCCL_MIN_NCHANNELS，只是当两者都设置时以 NCCL_MIN_NCHANNELS 为准。</p>')
E['NCCL_MAX_NCHANNELS'] = dict(t='整数', d='-2（不覆盖）', s='最多使用多少条通道（新名字）。',
  x='<p><code>ncclMaxNchannels()</code>：初值 <code>MAXCHANNELS</code>（64）；先看旧名字 NCCL_MAX_NRINGS，再看本变量（<b>本变量优先</b>）；然后再取 <code>min(…, ncclDevMaxChannelsForArgsBytes(WORK_ARGS_BYTES))</code>——kernel 参数区能装下的 work 决定了通道数上限；超过 64 截到 64；<b>小于 1 时 INFO 提示并设为 1</b>。</p>')
E['NCCL_MAX_NRINGS'] = dict(t='整数', d='-2（不覆盖）', s='最多使用多少条通道（旧名字，被 NCCL_MAX_NCHANNELS 覆盖）。',
  x='<p>逻辑同 NCCL_MAX_NCHANNELS，两者都设置时以 NCCL_MAX_NCHANNELS 为准。</p>')

E['NCCL_UNPACK_DOUBLE_NCHANNELS'] = dict(t='整数（0 / 1）', s='使用“解包（unpack）网络设备”做多机通信时，是否把通道数翻倍。',
  x='<p>connect.cc:479：当网络设备类型是 <code>NCCL_NET_DEVICE_UNPACK</code>、节点数 &gt; 1、通道数 &lt; 16 且本变量为真时，把通道数翻倍（<code>copyChannels(…, 2*nChannels, …)</code>）。源码注释：自动翻倍不会超过 16 条，用户想要 32 条可以自己指定。</p>')
