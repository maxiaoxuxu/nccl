# -*- coding: utf-8 -*-
MODULE = '其它（连接进度 / 注册 / 对称内核 / 主机标识等）'
INTRO = '不便归入前面各组的变量：建连进度、缓冲注册、对称内存（symmetric）内核与窗口、主机身份、NVTX 等。'
E = {}
E['NCCL_HOSTID'] = dict(t='字符串', s='手工指定“这台主机的身份”，覆盖自动生成的主机哈希。',
  x='<p>NCCL 用主机哈希判断两个 rank <b>是不是在同一台机器</b>（ncclPeerInfo.hostHash）。<code>getHostHashOnce</code>（misc/utils.cc:70）：默认 = <code>hash(主机名 + /proc/sys/kernel/random/boot_id 的内容)</code>——保证裸机和容器里都唯一；设置了 NCCL_HOSTID，就改为 <b>hash(这个字符串本身)</b>。典型用途：容器之间主机名不同、但你希望它们被当作同一台机器（共享内存/P2P）时，给它们设同一个值。</p>',
  rel=['ncclPeerInfo'])
E['NCCL_CONNECT_ROUND_MAX_PEERS'] = dict(t='整数', s='点对点建连时，一轮最多处理多少个 peer。', x='<p><code>ncclTransportP2pSetup</code>（transport.cc:124）：<code>maxPeers = 本变量</code>，限制每一轮并行建连的 peer 数，避免大规模作业一次建太多连接。默认 128。</p>')
E['NCCL_REPORT_CONNECT_PROGRESS'] = dict(t='整数（0 / 非 0）', s='rank 0 在建连时打印进度。', x='<p>transport.cc:245：为真时，rank 0 每隔约 1 秒用 <code>printf</code> 输出 <code>P2p connect: 百分比 Elapsed 分:秒 Remaining 分:秒</code>（剩余时间按已用时间和完成比例估算），用同一行回车刷新。适合超大规模作业初始化很慢时观察进度。</p>')
E['NCCL_GRAPH_MIXING_SUPPORT'] = dict(t='整数（0 / 1）', s='是否支持在同一条 strong stream 上<b>混用</b> CUDA Graph 捕获和普通发射。',
  x='<p>strongstream.cc:169、276：<code>mixing</code> 为真且这条 stream 曾经被捕获过（<code>everCaptured</code>）时，普通发射前会先让 <code>liveStream</code> 等待 <code>serialEvent</code>，以保证与捕获内容的先后顺序；为 0 则不做这一步（也就不支持混用）。默认 1。</p>')
E['NCCL_LOCAL_REGISTER'] = dict(t='整数（0 / 1）', s='是否允许“本地”缓冲注册（用户缓冲注册后可零拷贝通信）。',
  x='<p><b>用户调用 <code>ncclCommRegister</code> 时</b>（register.cc:118）：本变量为 0，<b>或者</b>P2P 正在用 cudaMemcpy 搬数据（<code>ncclP2pUsesMemcpy()</code>，即 NCCL_P2P_USE_CUDA_MEMCPY），就直接 <code>*handle = NULL</code> 跳过注册，并打 INFO <code>Skipping registration for buffer … (LocalRegister=…, P2pUsesMemcpy=…)</code>。此外还有两处判断：dev_runtime.cc:902 的 <code>!(symmetricSupport || 本变量)</code> 和 register/coll_reg.cc:45 的 <code>!(本变量 || (持久 plan &amp;&amp; NCCL_GRAPH_REGISTER))</code>，成立就<b>跳过注册</b>。所以关闭它后，只有 CUDA Graph 持久场景（且 GRAPH_REGISTER 开）或对称内存才会注册。默认 1。</p>')
E['NCCL_NVTX_DISABLE'] = dict(t='整数（0 / 非 0）', s='关闭 NCCL 自己打的 NVTX 标记。', x='<p>nvtx.h:120、134 的标记宏都写成 <code>if (!ncclParamNvtxDisable()) …</code>：为真时 NCCL 不再产生 NVTX range/事件，Nsight Systems 里就看不到 NCCL 的标记。默认 0。</p>')
E['NCCL_SINGLE_PROC_MEM_REG_ENABLE'] = dict(t='整数（0 / 非 0）', s='单进程（一个进程管多块 GPU）场景下启用的缓冲注册相关路径。',
  x='<p>两处：① group.cc:467：为真时在 <code>ncclPrepareTasksAndCollPreconnect</code> 里走创建“整理任务 + 预连接”异步作业的分支；② init.cc:951：<b>非 MNNVL</b> 时把 <code>comm-&gt;nvlsRegSupport</code> 置 1（源码注释：Buffer Registration is not supported with MNNVL，MNNVL 下一律置 0）。默认 0。</p>', rel=['ncclPrepareTasksAndCollPreconnectJob', 'ncclComm'])
E['NCCL_WIN_STRIDE'] = dict(t='整数（字节）', d='-1（自动）', s='对称内存窗口里，每个 rank 所占“逻辑地址空间”的间距。',
  x='<p>dev_runtime.cc:89：<code>devr-&gt;bigSize = 本变量</code>（<code>size_t</code>，无符号）。条件 <code>-bigSize &lt;= 1</code> 对无符号数而言只在值为 <b>0 或 -1</b> 时成立——此时自动取<b>所有 rank 中最大的显存容量</b>（<code>totalGlobalMem</code>）；给正数则直接使用。最后统一<b>向上对齐到 4 GiB（1&lt;&lt;32）的整数倍</b>。结构体里这个成员的注释是“size of our big logical space (128GB?)”。</p>')
E['NCCL_SYM_KERNEL'] = dict(t='字符串（内核名）', d='未设置或 ^ ＝ 所有对称内核都允许', s='强制只使用一个指定的<b>对称内存（symmetric）内核</b>。',
  x='<p>sym_kernels.cc:85：未设置或值为 <code>^</code> → 允许全部；否则用 <code>strcmp</code> 与内核名表<b>精确匹配</b>（源码注释：TODO 以后改成模式匹配），匹配上就只允许这一个，<b>一个也匹配不上则没有任何可用内核</b>（调度器会报 <code>no symmetric kernel available for function …</code>）。合法名字共 12 个：<code>AllReduce_AGxLL_R、AllReduce_AGxLLMC_R、AllReduce_RSxLD_AGxST、AllReduce_RSxLDMC_AGxSTMC、AllReduce_RSxNet_ARxMC_AGxNet、AllGather_LL、AllGather_LLMC、AllGather_ST、AllGather_STMC、ReduceScatter_LL、ReduceScatter_LD、ReduceScatter_LDMC</code>。</p>', rel=['ncclComm'])
E['NCCL_SYM_CTAS'] = dict(t='整数', d='0（不覆盖）', s='强制对称内核使用固定数量的 CTA（线程块）。',
  x='<p>sym_kernels.cc:187：<code>nUserCTAs = min(ncclSymkMaxBlocks, 本变量)</code>，大于 0 时令 <code>最少块数 = 最多块数 = nUserCTAs</code>——即固定用这么多块（受 <code>ncclSymkMaxBlocks</code> 封顶）。为 0 则按通信器配置的 minCTAs / maxCTAs 自动选。</p>', rel=['ncclConfig_v22800'])
E['NCCL_LAUNCH_RACE_FATAL'] = dict(t='整数（0 / 非 0）', s='同一块 GPU 上有多个主机线程“抢着”发射 NCCL 时，是否直接报致命错误。',
  x='<p>strongstream.cc:282。NCCL 的“强流（strong stream）”在<b>普通（非 CUDA Graph 捕获）</b>发射时，Acquire 会记下当前线程（<code>liveAcquiredBy = localThreadId()</code>，用线程局部变量的地址当线程 id）；Release 时如果<b>释放它的线程与获取它的线程不是同一个</b>，并且本变量为真，就 WARN <code>Fatal: host threads racing to launch NCCL on same device.</code> 并返回 <code>ncclInvalidUsage</code>。它在检测一种用法错误：多个线程同时往同一块 GPU 的同一个通信器发 NCCL 调用，会导致发射顺序混乱。默认 1（开启检测）。</p>',
  rel=['ncclStrongStream'])
