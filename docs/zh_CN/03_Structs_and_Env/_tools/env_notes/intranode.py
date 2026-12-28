# -*- coding: utf-8 -*-
MODULE = '节点内通信与路径选择（P2P / SHM / NVLS / GDR）'
INTRO = ('这一组决定<b>同一台机器内</b>的 GPU 怎么通信，以及 GPU 和网卡之间能不能“直通”。'
         '<b>先认识“级别（level）”这个概念</b>：NCCL 把两个设备之间的路径距离分成 LOC（自己）→ NVL（NVLink）→ NVB → C2C → PIX（最多一个 PCIe 桥）→ PXB（多个 PCIe 桥）→ P2C → PXN → PHB（经过 CPU 主桥）→ SYS（跨 NUMA）。'
         '带 <code>_LEVEL</code> 的变量就是“允许用到哪一级距离”：距离<b>不超过</b>这个级别才允许。这些名字（LOC、NVL…）可以直接作为变量的值，也兼容旧的数字写法（见 NCCL_P2P_LEVEL）。')
E = {}

E['NCCL_P2P_DISABLE'] = dict(t='整数（只认 1）', d='未设置', s='禁用 GPU 之间的直接点对点（P2P）通信。',
  x='<p>由 <code>ncclGetLevel</code> 解析（paths.cc:217）：值<b>等于 1</b> 时把 P2P 级别设成 <code>PATH_LOC</code>——即“只允许自己到自己”，等于禁用 P2P，并打 INFO <code>NCCL_P2P_DISABLE set by environment to 1</code>。其它值不起作用。它的优先级<b>高于</b> NCCL_P2P_LEVEL：只要它生效，NCCL_P2P_LEVEL 就不再读取。</p>',
  e='<code>export NCCL_P2P_DISABLE=1</code>')

E['NCCL_P2P_LEVEL'] = dict(t='字符串（级别名）或数字', d='未设置 ＝ 默认 PXB（AMD x86 且 GPU ≤ 2 块时为 SYS）', s='允许使用 P2P 的最大路径距离。',
  x='<p>两个 GPU 的路径类型 <b>≤ 这个级别</b>才允许 P2P（paths.cc 的 <code>if (path-&gt;type &lt;= p2pLevel) *p2p = 1</code>）。<b>默认值</b>（源码注释：By default don\'t use P2P across CPU Host Bridges and further apart）是 <code>PATH_PXB</code>，即不跨 CPU 主桥；只有 AMD x86 CPU 且 GPU 不超过 2 块时放宽到 <code>PATH_SYS</code>。</p>'
    '<p><b>取值</b>：可以写名字（精确匹配 <code>LOC / NVL / NVB / C2C / PIX / PXB / P2C / PXN / PHB / SYS</code>），也兼容<b>旧的数字写法</b>：0→LOC，1→PIX，2→PXB，3→PHB，4→SYS，5→SYS，大于 5 的按 5 处理（<code>levelsOldToNew</code>）。识别不了的值视为“未设置”。</p>',
  e='<code>export NCCL_P2P_LEVEL=NVL</code>（只在 NVLink 直连的 GPU 之间用 P2P）；<code>export NCCL_P2P_LEVEL=SYS</code>（跨 NUMA 也允许）')

E['NCCL_NET_GDR_LEVEL'] = dict(t='字符串（级别名）或数字', d='未设置 ＝ 默认 PXB', s='允许 GPU 与网卡使用 GPUDirect RDMA（GDR）的最大路径距离。',
  x='<p>解析方式与 NCCL_P2P_LEVEL 相同（同一个 <code>ncclGetLevel</code>），但没有对应的 DISABLE 变量。<code>ncclTopoCheckGdr</code> 里：<code>netGdrLevel</code> 默认 <code>PATH_PXB</code>，用户设置了就覆盖；然后看 GPU 到网卡的距离是否“近到值得启用 GDR”（源码注释：Check if we are close enough that it makes sense to enable GDR）。若路径是 PXN，则改用“中间 GPU”到网卡的距离来判断。</p>'
    '<p>GDR 的意思是网卡<b>直接读写 GPU 显存</b>，不经过主机内存中转；前提是 GPU 和网卡都支持（<code>gdrSupport</code>），且离得够近。</p>',
  e='<code>export NCCL_NET_GDR_LEVEL=SYS</code>（放宽，更远也用 GDR）；<code>export NCCL_NET_GDR_LEVEL=LOC</code>（实际上关闭 GDR）')

E['NCCL_NET_GDR_READ'] = dict(t='整数', d='-2（自动）', s='“发送方向”是否使用 GDR 读（网卡直接从 GPU 显存读数据发出去）。',
  x='<p>只影响 <b>read（即发送）</b>方向（<code>ncclTopoCheckGdr</code> 的 <code>if (read)</code> 分支）：</p><ul>'
    '<li><b>0</b>：关闭 GDR 读；</li><li><b>大于 0</b>：强制开启（跳过下面的架构检查）；</li>'
    '<li><b>负数（默认 -2）</b>：自动——计算能力 <b>&lt; 80</b>（Ampere 之前）时，只有 GPU 之间存在 NVLink（或只有一块 GPU）才开启，理由见源码注释：Disable GDR Reads pre-Ampere when we have other PCI flows（没有 NVLink 时 PCI 上还有别的数据流，GDR 读会互相干扰）；Ampere 及以后默认开启。</li></ul>')

E['NCCL_NET_GDR_C2C'] = dict(t='整数（0 / 1）', s='C2C 平台上，是否允许对直连 CPU 的网卡使用 GDR。',
  x='<p>源码注释：On C2C platforms use GDRDMA on NICs which are connected to the CPUs。代码：<code>if (ncclParamNetGdrC2c() &amp;&amp; distance == PATH_P2C)</code>（GPU 到网卡的路径是 P2C，即 GPU→C2C→CPU→PCIe→网卡）时，仍然允许 GDR。默认开启。</p>')

E['NCCL_NET_FORCE_FLUSH'] = dict(t='整数（0 / 非 0）', s='强制在 GDR 接收后做 flush（刷新），不论 GPU 型号。',
  x='<p><code>ncclTopoNeedFlush</code> 的规则：默认 <b>需要 flush</b>；但 GPU 计算能力 <b>≥ 90（Hopper 及以后）不需要</b>（源码注释：Flush is required on Ampere and earlier）；例外：C2C 平台上，如果数据可能走 PCIe 交换机而完成标志走 C2C，仍然强制 flush。<b>本变量非 0（或网络插件上报 <code>forceFlush == 1</code>）时无条件 flush。</b>flush 在数据路径中的位置见 ncclProxySubArgs 的 <code>flushed</code>。</p>',
  rel=['ncclProxySubArgs'])

E['NCCL_NET_DISABLE_INTRA'] = dict(t='整数（只认 1）', s='禁止机内的 GPU 对之间走网络。',
  x='<p><code>ncclTopoCheckNet</code>（源码注释：Check whether going through the network would be faster than going through P2P/SHM）：值等于 1 时直接 <code>*net = 0</code>，也就是不会为同一台机器内的两个 GPU 选择“走网卡”的方案。不等于 1 时才继续比较 GPU 间直连速度与网络速度。</p>')

E['NCCL_NVB_DISABLE'] = dict(t='整数（0 / 非 0）', s='禁止“借道一块中间 GPU”的 NVLink 转发路径（NVB）。',
  x='<p>拓扑 BFS 里（paths.cc:70，源码注释：allow routing through a GPU only as 1 hop）：经过一块 GPU 转发只允许一跳，且必须是 GPU→GPU 的 NVLink。本变量非 0 时，这种经中间 GPU 的路径<b>一律不允许</b>，GPU 之间只能直连。</p>')

E['NCCL_IGNORE_DISABLED_P2P'] = dict(t='整数（0 / 1 / 2）', s='NVML 报告某对 GPU 的 P2P 被禁用时，怎么处理。',
  x='<p>NCCL 判断“可以 P2P”后，还会向 NVML 核对这对 GPU 的读写 P2P 状态。如果 NVML 说被禁用：</p><ul>'
    '<li><b>0（默认）</b>：若路径是 NVLink 直连（≤ PATH_NVB）→ <b>WARN 并返回 ncclUnhandledCudaError</b>（NVLink 相连的 GPU 却被禁用 P2P 不正常）；否则若路径 &lt; SYS → 只打 INFO，提示可用 NCCL_IGNORE_DISABLED_P2P=1 压制；两种情况都把 P2P 置为不可用。</li>'
    '<li><b>1</b>：静默地把 P2P 置为不可用，不报错、不提示。</li>'
    '<li><b>2</b>：<b>完全跳过 NVML 校验</b>（源码注释：used by unit tests that don\'t want to validate against NVML at all since they are pretending to be on other hw）。</li></ul>')

E['NCCL_MIN_P2P_NCHANNELS'] = dict(t='整数', s='点对点（Send/Recv）至少使用的通道数。',
  x='<p>见 <code>ncclTopoComputeP2pChannels</code>：<code>p2pnChannels = min(nChannels, MAX_P2P_NCHANNELS)</code>，再 <code>max(…, MIN_P2P_NCHANNELS)</code>；子通信器（与父通信器共享资源时）还会被限制在父通信器的 <code>tpP2pNChannels</code> 以内。结果就是 ncclComm 的 <code>p2pnChannels</code>。注释还说明：这里<b>已经考虑了</b> minCTAs / maxCTAs。</p>',
  rel=['ncclComm'])

E['NCCL_MAX_P2P_NCHANNELS'] = dict(t='整数', s='点对点（Send/Recv）最多使用的通道数。',
  x='<p>默认等于 <code>MAXCHANNELS</code>（64）；上限的算法见 NCCL_MIN_P2P_NCHANNELS。调小它可以限制 P2P 占用的通道（也就是 GPU 的 SM）数量。</p>', rel=['ncclComm'])

E['NCCL_P2P_PXN_LEVEL'] = dict(t='整数（0 / 1 / 2）', s='点对点通信使用 PXN（借道同机 GPU 访问网卡）的程度。',
  x='<p>源码注释：<b>0</b>：P2P 不使用 PXN；<b>1</b>：需要时使用 PXN；<b>2</b>：尽可能多地使用 PXN 以最大化聚合（默认）。如果 PXN 被整体禁用（<code>ncclPxnDisable(comm) == 1</code>），则一律当作 0。PXN = 当本 GPU 离目标网卡远时，把数据先经 NVLink 交给离网卡近的同机 GPU，由它发网络。</p>')

E['NCCL_P2P_READ_ENABLE'] = dict(t='整数', d='-2（自动）', s='P2P 传输用“读”还是“写”。',
  x='<p>默认由拓扑自动决定（<code>ncclTopoCheckP2p</code>，源码注释：Queries the topology to see if the GPUs are Ampere and connected via NVLink, if so we enable P2P Read by default）：Ampere 且 NVLink 相连时默认用<b>读</b>。本变量不是 -2 时覆盖这个决定：<b>非 0 = 读（接收方从发送方显存取数据），0 = 写（发送方把数据写进对方显存）</b>。</p>')

E['NCCL_P2P_DIRECT_DISABLE'] = dict(t='整数（0 / 非 0）', s='禁用“同进程内 GPU 之间的直接指针访问”。',
  x='<p>P2P 建连时（p2p.cc:384、452），只有同时满足 <code>P2P_SAME_PID</code>（同主机同进程）、<code>本变量 == 0</code>、没有启用 cudaMemcpy 这三个条件，才走“直接用对端缓冲指针”的快路径。设为非 0 就关掉这条快路径，改用其它方式（具体见 p2p.cc 的 else 分支）。</p>')

E['NCCL_P2P_USE_CUDA_MEMCPY'] = dict(t='整数（0 / 非 0）', s='P2P 用 cudaMemcpy（GPU 拷贝引擎，CE）搬数据，而不是用 kernel（SM）。',
  x='<p>源码注释：CE memcpy support。非 0 时 <code>useMemcpy = 1</code>：数据交给 Proxy 线程调用 CUDA 的 memcpy 完成，不占用 GPU 的计算核心（SM）。同时它也会让上面的“直接指针访问”快路径失效（条件里要求 <code>useMemcpy == 0</code>）。</p>')

E['NCCL_LEGACY_CUDA_REGISTER'] = dict(t='整数（0 / 1）', s='cuMem 方式导出缓冲失败时，是否回退到“旧式 CUDA IPC 导出”。',
  x='<p>p2p.cc:850 / 878：新式的 <code>cuMem*</code> 导出失败后，只有<b>非 directMode 且本变量为真</b>才会重试旧式导出（源码注释：if cuMem* export fails, retry legacy export / legacy export）；否则直接失败。</p>')

E['NCCL_SHM_DISABLE'] = dict(t='整数（只认 1）', s='禁用共享内存（SHM）传输。',
  x='<p><code>shmCanConnect</code>：先把结果置 0，然后 <code>if (ncclParamShmDisable() == 1) return ncclSuccess</code>——也就是告诉 NCCL“这两个 rank 之间不能用 SHM”，让它换别的传输。</p>')

E['NCCL_SHM_USE_CUDA_MEMCPY'] = dict(t='整数（0 / 非 0）', s='SHM 传输用 cudaMemcpy（拷贝引擎）搬数据。',
  x='<p><code>initCeOperation</code>：<code>useMemcpySend = 本变量 &amp;&amp; (SHM_MEMCPY_MODE &amp; 1)</code>，<code>useMemcpyRecv = 本变量 &amp;&amp; (SHM_MEMCPY_MODE &amp; 2)</code>。开启哪一侧，那一侧的 Proxy 函数（proxyConnect / proxyProgress）就被换成 memcpy 版本。</p>')

E['NCCL_SHM_MEMCPY_MODE'] = dict(t='整数（1 / 2 / 3）', d='1（SHM_SEND_SIDE，仅发送侧）', s='SHM 的 memcpy 用在哪一侧（仅当 NCCL_SHM_USE_CUDA_MEMCPY 开启时有意义）。',
  x='<p>这是个<b>位掩码</b>（源码注释：1 is sender-side, 2 is receiver-side, 3 is both）：<code>&amp; 1</code> → 发送侧用 memcpy，<code>&amp; 2</code> → 接收侧用 memcpy，3 = 两侧都用。</p>')

E['NCCL_SHM_LOCALITY'] = dict(t='整数（1 / 2）', d='2（SHM_RECV_SIDE，接收侧）', s='共享内存缓冲放在发送方一侧还是接收方一侧。',
  x='<p>1 = 发送侧，2 = 接收侧（默认）。别的值会 WARN <code>Ignoring SHM locality, must be 1 (sender side) or 2 (receiver side, default)</code> 并改回 2。</p>')

E['NCCL_NVLS_ENABLE'] = dict(t='整数（0 / 1 / 2）', s='是否启用 NVLS（NVLink SHARP，利用 NVSwitch 做归约）。',
  x='<p>三个取值（nvls.cc）：</p><ul><li><b>0</b>：不启用（或 GPU 数 &lt; 2 时也直接返回）；</li>'
    '<li><b>2（默认，自动）</b>：只有驱动提供 <code>cuMulticastCreate</code> 且设备属性 <code>CU_DEVICE_ATTRIBUTE_MULTICAST_SUPPORTED</code> 为真才启用（源码注释：NVLS Multicast support requires CUDA12.1 UMD + KMD）；绑定组播内存失败时只打 INFO，<b>继续运行但不用 NVLS</b>；</li>'
    '<li><b>1</b>：强制认为支持；此时绑定组播内存失败会 <b>WARN 并让作业失败</b>（<code>ncclUnhandledCudaError</code>），而不是静默回退。</li></ul>',
  rel=['ncclNvlsSharedRes'])

E['NCCL_NVLS_CHUNKSIZE'] = dict(t='整数（字节）', s='NVLS 一次传输一块（chunk）的大小。',
  x='<p>直接赋给 <code>comm-&gt;nvlsChunkSize</code>（nvls.cc:391）。默认 128 KB（<code>128*1024</code>）。</p>', rel=['ncclComm'])
