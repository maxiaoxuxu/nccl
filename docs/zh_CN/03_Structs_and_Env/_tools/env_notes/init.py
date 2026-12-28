# -*- coding: utf-8 -*-
MODULE = '通信器初始化（缓冲 / GDRCopy / MNNVL / 栈大小等，init.cc）'
INTRO = ('这些变量都在创建通信器（<code>ncclCommInitRank</code> 系列）的过程中被读取，影响<b>缓冲大小、数据块大小、是否启用某些硬件能力、线程栈</b>等。'
         '注意：它们对应的结果多数会存进 <b>ncclComm</b> 的成员里（本页每条会写明是哪个成员）。')
E = {}

E['NCCL_CHECK_POINTERS'] = dict(t='整数（只认 1）', s='入队时额外检查用户传入的缓冲指针是否合法。',
  x='<p>值等于 1 时 <code>comm-&gt;checkPointers = true</code>。之后：① <code>ncclEnqueueCheck</code> 先把当前设备切到通信器的 GPU，再做参数检查（misc/argcheck.cc:71）；② <code>CudaPtrCheck</code> 用 <code>cudaPointerGetAttributes</code> 检查指针：无效就 WARN <code>… is not a valid pointer</code> 并返回 <code>ncclInvalidArgument</code>；是设备指针但属于<b>别的 GPU</b>，WARN <code>allocated on device X mismatchs with NCCL device Y</code>；③ <code>ncclCommRegister</code> 注册缓冲时也做同样检查（register.cc:34）。默认关闭，因为多一次 CUDA 调用会拖慢每次 API。</p>',
  e='<code>export NCCL_CHECK_POINTERS=1</code>（排查“传错 GPU 的指针”类问题）', rel=['ncclComm'])

E['NCCL_LAUNCH_MODE'] = dict(t='字符串：PARALLEL / GROUP', d='未设置 ＝ PARALLEL', s='同一进程里多个通信器发射 kernel 的方式。',
  x='<p><code>ncclGetEnv("NCCL_LAUNCH_MODE")</code>（init.cc:1361），用 <code>strcasecmp</code> 比较：等于 <b>GROUP</b>（不区分大小写）→ <code>ncclLaunchModeGroup</code>，其它一切值（包括没设置）→ <code>ncclLaunchModeParallel</code>。结果存进<b>全局变量</b> <code>ncclParamLaunchMode</code>（用原子操作写入，因为用户可能同时初始化多个通信器）。只有第一次设置且值非空时才打 INFO <code>NCCL_LAUNCH_MODE set by environment to …</code>。</p>',
  rel=['ncclLaunchMode'])

E['NCCL_BUFFSIZE'] = dict(t='整数（字节）', d='-2（用内部默认值）', s='Simple 协议每条连接的缓冲大小。',
  x='<p><code>computeBuffSizes</code>：<code>comm-&gt;buffSizes[协议] = 环境变量 != -2 ? 环境变量 : 默认值</code>。<b>Simple 的默认值是 4 MiB</b>（<code>DEFAULT_BUFFSIZE = 1&lt;&lt;22</code>）。这个缓冲就是 FIFO，被切成 NCCL_STEPS=8 格，所以每格 = BUFFSIZE / 8。还有一个联动：P2P 的 chunk 大小不能超过 <code>buffSizes[Simple] / NCCL_STEPS</code>，否则会被压下来。</p>',
  rel=['ncclComm', 'ConstsCore'])
E['NCCL_LL_BUFFSIZE'] = dict(t='整数（字节）', d='-2（用内部默认值）', s='LL 协议每条连接的缓冲大小。',
  x='<p>规则同 NCCL_BUFFSIZE。默认值 <code>DEFAULT_LL_BUFFSIZE = NCCL_LL_LINES_PER_THREAD × NCCL_LL_MAX_NTHREADS × NCCL_STEPS × sizeof(ncclLLFifoLine) = 8 × 512 × 8 × 16 = 524288</code>（512 KiB）。</p>', rel=['ncclComm'])
E['NCCL_LL128_BUFFSIZE'] = dict(t='整数（字节）', d='-2（用内部默认值）', s='LL128 协议每条连接的缓冲大小。',
  x='<p>规则同 NCCL_BUFFSIZE。默认值 <code>DEFAULT_LL128_BUFFSIZE = NCCL_LL128_ELEMS_PER_THREAD × NCCL_LL128_MAX_NTHREADS × NCCL_STEPS × sizeof(uint64_t)</code>（<code>NCCL_LL128_MAX_NTHREADS = 640</code>）。</p>', rel=['ncclComm'])

E['NCCL_P2P_NET_CHUNKSIZE'] = dict(t='整数（字节）', s='点对点通信的 chunk 大小——通信器跨机器（nNodes &gt; 1）时。',
  x='<p><code>computeBuffSizes</code>：多机时 <code>comm-&gt;p2pChunkSize = 本变量</code>。默认 <code>1&lt;&lt;17</code> = 128 KiB。三个 P2P chunk 变量按场景三选一，见 NCCL_P2P_NVL_CHUNKSIZE。</p>', rel=['ncclComm'])
E['NCCL_P2P_NVL_CHUNKSIZE'] = dict(t='整数（字节）', s='点对点通信的 chunk 大小——单机且 GPU 之间全是 NVLink 时。',
  x='<p>选择顺序（init.cc:716-718）：<b>nNodes &gt; 1 → NET 版；否则 isAllNvlink → NVL 版；否则 PCI 版</b>。NVL 默认 <code>1&lt;&lt;19</code> = 512 KiB。选完后再限制：若 <code>p2pChunkSize × NCCL_STEPS &gt; buffSizes[Simple]</code>，就压成 <code>buffSizes[Simple] / NCCL_STEPS</code>。</p>', rel=['ncclComm'])
E['NCCL_P2P_PCI_CHUNKSIZE'] = dict(t='整数（字节）', s='点对点通信的 chunk 大小——单机且不是全 NVLink 时（走 PCIe）。',
  x='<p>默认 <code>1&lt;&lt;17</code> = 128 KiB。选择规则见 NCCL_P2P_NVL_CHUNKSIZE。</p>', rel=['ncclComm'])

E['NCCL_P2P_SCHEDULE_GROUP_SIZE'] = dict(t='整数', d='NCCL_MAX_DEV_WORK_P2P_PER_BATCH（= 8）', s='P2P 调度时，一“轮”同时处理多少个 peer（分组大小）。',
  x='<p><code>ncclP2pSchedule</code>：<b>多机时</b> <code>groupSize = 本变量</code>，单机时取 <code>maxLocalRanks</code>；然后对每个节点，若该节点本地 rank 数不是 groupSize 的倍数（或小于它），就取两者的最大公约数。最终结果存进 <code>comm-&gt;p2pSchedGroupSize</code>。源码注释：MNNVL 系统需要把节点拆成不同的组，才能保证 PXN 的聚合因子正确。作用是让各个 rank 在同一时刻不要都冲向同一个 peer。</p>', rel=['ncclComm'])

E['NCCL_RUNTIME_CONNECT'] = dict(t='整数（0 / 1）', s='是否使用“运行时动态建连”：第一次真正用到某个算法时才建立它的连接。',
  x='<p><code>comm-&gt;runtimeConn = comm-&gt;cuMemSupport &amp;&amp; 本变量</code>（init.cc:1269）：必须系统支持 cuMem，并且本变量为真，才启用。启用后初始化更快、省资源；关闭则在初始化时把所有算法的连接全部建好。</p>', rel=['ncclComm'])

E['NCCL_ALLOC_P2P_NET_LL_BUFFERS'] = dict(t='整数（只认 1）', s='走网络的 P2P 连接是否也分配 LL 协议缓冲。',
  x='<p>值等于 1 时 <code>comm-&gt;allocP2pNetLLBuffers = true</code>（init.cc:1063，源码注释：Initialize num P2P LL buffers for this communicator）。默认不分配，以节省显存。</p>', rel=['ncclComm'])

E['NCCL_COLLNET_NODE_THRESHOLD'] = dict(t='整数', s='通信器至少要有几个节点，才启用 CollNet。',
  x='<p>init.cc:1199：<code>collnetEnable == 1</code> 且 <code>nNodes &lt; 本变量</code> 时，打 INFO <code>Communicator has N nodes which is less than CollNet node threshold M, disabling CollNet</code> 并把 <code>config.collnetEnable</code> 置 0。默认 2，即单机不用 CollNet。</p>', rel=['ncclConfig_v22800'])

E['NCCL_DMABUF_ENABLE'] = dict(t='整数（0 / 1）', s='是否允许使用 DMA-BUF（让网卡直接访问 GPU 显存的 Linux 机制）。',
  x='<p><code>dmaBufSupported</code> 要<b>同时满足</b>才算支持：本变量不为 0；网络插件提供了 <code>regMrDmaBuf</code>；CUDA 驱动库可用；驱动版本 ≥ 11.7（11070）；设备属性 <code>CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED</code> 为真。满足时打 INFO <code>DMA-BUF is available on GPU device N</code>。结果存进 ncclComm 的 <code>dmaBufSupport</code>。GIN 里本变量为 0 时直接返回 <code>ncclInvalidUsage</code>。</p>', rel=['ncclComm'])

E['NCCL_GDRCOPY_ENABLE'] = dict(t='整数（只认 1）', d='0（关）', s='是否启用 GDRCopy（CPU 直接读写 GPU 显存的小数据拷贝库）。',
  x='<p>源码注释：GDRCOPY support: Off by default。值等于 1 时 <code>initGdrCopy()</code> 调用 <code>ncclGdrInit()</code> 得到全局句柄 <code>ncclGdrCopy</code>；否则它保持为 NULL，后面所有依赖 GDRCopy 的功能都不启用。</p>')
E['NCCL_GDRCOPY_FIFO_ENABLE'] = dict(t='整数（0 / 1）', s='GDRCopy 可用时，Work FIFO 放在 GPU 显存里还是主机内存里。',
  x='<p>源码注释：FIFO_ENABLE when enabled locates a workFifo in CUDA memory。init.cc:549：<code>ncclGdrCopy != NULL &amp;&amp; 本变量 == 1</code> → <code>workFifoBuf</code> 放在 GDRCopy 映射的 <b>GPU 显存</b>里（<code>ncclGdrCudaCalloc</code>）；否则放在 <b>CUDA 主机（pinned）内存</b>里。所以要先开 NCCL_GDRCOPY_ENABLE 才有意义。</p>', rel=['ncclComm'])

E['NCCL_WORK_FIFO_BYTES'] = dict(t='整数（字节，必须是 2 的幂）', d='NCCL_WORK_FIFO_BYTES_DEFAULT（= 1&lt;&lt;20，即 1 MiB）', s='Work FIFO（CPU 写任务、GPU 读任务的环形缓冲）的大小。',
  x='<p>init.cc:534-545：机密计算（<code>ccEnable</code>）开启时直接置 0；否则取本变量，<b>不是 2 的幂就 WARN <code>NCCL_WORK_FIFO_BYTES=… is being ignored because it is not a power of 2</code> 并改回默认</b>；最后限制不超过 <code>1&lt;&lt;30</code>（1 GiB）。结果存进 <code>ncclComm.workFifoBytes</code>。</p>', rel=['ncclComm'])
E['NCCL_WORK_ARGS_BYTES'] = dict(t='整数（字节）', d='INT64_MAX（不限制）', s='限制 kernel 参数区里 work 参数的字节数。',
  x='<p>用在两处：<code>ncclMaxNchannels()</code>（connect.cc:346）：<code>maxNchannels = min(maxNchannels, ncclDevMaxChannelsForArgsBytes(本变量))</code>——参数区能装下多少 work，决定了最多能用多少条通道；以及 paths.cc:858 的 P2P 通道数计算。默认不限制，所以通常只受 kernel 参数区本身大小约束。</p>', rel=['ncclKernelPlanBudget'])

E['NCCL_MNNVL_ENABLE'] = dict(t='整数（0 / 1 / 2）', s='是否启用 MNNVL（多节点 NVLink，如 GB200 NVL72）。',
  x='<p>init.cc:914：<code>(nNodes &gt; 1 &amp;&amp; 本变量 != 0 &amp;&amp; P2P 级别 != 0) || 本变量 == 1</code> 时才调用 <code>ncclMnnvlCheck</code> 去检测。所以：<b>0</b> = 完全不检测；<b>1</b> = 强制检测；<b>2（默认）</b> = 多节点且没禁用 P2P 时自动检测。</p>', rel=['cliqueInfo'])
E['NCCL_MNNVL_UUID'] = dict(t='整数', d='-1（不覆盖）', s='用一个整数覆盖 GPU fabric 的集群 UUID（用于测试/模拟）。',
  x='<p>init.cc:652：值不是 -1 时，把<b>同一个值</b>同时写进 <code>fabricInfo.clusterUuid</code> 的前 8 字节和后 8 字节，覆盖 NVML 查到的真实 UUID。同一个集群 UUID 的 GPU 被认为属于同一个 NVLink 域。</p>', rel=['ncclPeerInfo'])
E['NCCL_MNNVL_CLIQUE_ID'] = dict(t='整数', d='-1（用 NVML 的值）', s='指定（或自动划分）NVLink 域里的 clique（小团体）编号。',
  x='<p>init.cc:660-668：<b>-1</b>（默认）：沿用 NVML 返回的 cliqueId；<b>-2</b>：读取平台信息，用<b>机架序列号的哈希</b>当 cliqueId（INFO 会打印 rack serial、slot、tray 等），从而按机架划分 NVLink 域；<b>其它值</b>：直接作为 cliqueId。</p>', rel=['ncclPeerInfo', 'cliqueInfo'])

E['NCCL_NVB_PRECONNECT'] = dict(t='整数（0 / 1）', s='初始化时是否提前连接“需要借道中间 GPU（NVB）”的 peer。',
  x='<p>init.cc:1320（源码注释：Connect p2p when using NVB path）：为真时，用 <code>ncclTopoGetNvbGpus</code> 找出本 rank 经 NVB 路径可达的 GPU，对这些 peer 按 P2P 调度表提前建立连接，避免到真正通信时才临时建连。</p>')

E['NCCL_WIN_ENABLE'] = dict(t='整数（0 / 1）', s='是否启用“对称内存窗口（window）”功能。',
  x='<p><code>comm-&gt;symmetricSupport = isAllCudaP2p &amp;&amp; 本变量 &amp;&amp; ncclCuMemEnable()</code>（init.cc:1376）：所有 GPU 之间按 CUDA 能力都能 P2P，并且 cuMem 可用，本变量才起作用。</p>', rel=['ncclComm'])

E['NCCL_SET_CPU_STACK_SIZE'] = dict(t='整数（0 / 非 0）', s='必要时把新建线程的默认栈调大到 8 MiB。',
  x='<p><code>setCpuStackSize</code>：非 0 时先查询新线程的默认栈大小；<b>小于 8 MiB（<code>SAFE_STACK_SIZE</code>）</b>就用 <code>pthread_setattr_default_np</code> 把它设成 8 MiB，并打 INFO <code>Stack size limit (…) is unsafe; will use 8192KB for newly launched threads</code>。源码注释解释：glibc 通常用 RLIMIT_STACK 作默认栈大小，但如果它是“unlimited”，就会退回到 2MB。</p>')
E['NCCL_SET_STACK_SIZE'] = dict(t='整数（0 / 1）', s='把 CUDA kernel 栈大小限制设为“所有 NCCL kernel 里最大的那个”。',
  x='<p>init.cc:1537，源码注释：Set the maximum kernel stack size of all kernels to avoid a CUDA memory reconfig on load (c.f. NVSHMEM issue)。值等于 1 且最大栈需求 &gt; 0 时调用 <code>cudaDeviceSetLimit(cudaLimitStackSize, …)</code>，避免之后加载 kernel 时 CUDA 重新配置显存。默认不设置。</p>')

E['NCCL_GROUP_CUDA_STREAM'] = dict(t='整数', d='NCCL_GROUP_CUDA_STREAM 宏（CUDA ≥ 9.2 时为 0，老版本为 1）', s='【遗留参数】历史上用来决定是否使用 NCCL 内部的 CUDA 流。',
  x='<p>init.cc:44-46 的宏注释：CUDA 9.2 / 10.x 不需要用内部 CUDA 流，CUDA 9.0 / 9.1 才需要。<b>但在本分支里，除了这个 <code>NCCL_PARAM</code> 定义以外，没有任何代码读取它</b>（我对全部源码 grep <code>ncclParamGroupCudaStream</code>，引用为 0 处），所以设置它不会产生任何效果。</p>')
E['NCCL_GRAPH_HELPER_DISABLE'] = dict(t='整数', s='【遗留参数】看名字用来禁用 CUDA Graph 辅助线程。',
  x='<p>init.cc:344 定义为 <code>NCCL_PARAM(DisableGraphHelper, "GRAPH_HELPER_DISABLE", 0)</code>。<b>本分支里没有任何代码读取它</b>（grep <code>ncclParamDisableGraphHelper</code>，引用为 0 处），所以设置它不会产生任何效果。与之相关的结构体 ncclGraphHelperResources 仍然存在。</p>', rel=['ncclGraphHelperResources'])
