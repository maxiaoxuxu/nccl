# -*- coding: utf-8 -*-
"""b02_ncclcomm_reg：ncclComm 本体（C02）+ 缓冲区注册与内存分配（C14）。
严格对照 NCCL 2.28.9 源码（src/include/comm.h、src/init.cc、src/enqueue.cc、src/group.cc、
src/allocator.cc、src/include/allocator.h、src/include/register.h、src/register/register.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C14': (
        '这一章聚焦 NCCL 中两套专门管“内存和缓冲区”的核心基础设施：**用户缓冲区注册缓存（Buffer Registration）**与**特殊用途分配器（`ncclSpace` / `ncclShadowPool`）**。\n\n'
        '为什么 NCCL 需要这两套东西？对初学者来说，抓住这两个痛点就能一眼看懂：\n'
        '1. **痛点一：传统通信要先拷贝进中转缓冲（耗带宽、增延迟）**。'
        '普通调用 `ncclAllReduce(sendbuff, recvbuff, ...)` 时，GPU kernel 通常要先把用户显存里的数据拷到 NCCL 自己的中间 FIFO 缓冲，再由 NVLink/网卡发出去。'
        '如果用户能提前调用 `ncclCommRegister()`（或开启 CUDA Graph 自动注册）告诉 NCCL“这块显存我会反复拿来通信”，NCCL 就可以提前把它向 **网卡（NET MR）**、**NVLS 多播组**、**CollNet 交换机** 或 **同机 CUDA IPC** 做好备案，'
        '后续通信直接对用户显存做**零拷贝（Zero-Copy）**读写。整套备案记录就保存在 [[ncclRegCache]] 和每条记录 [[ncclReg]] 里（配合 [[ncclRegNetHandles]]、[[ncclPeerRegIpcAddr]] 与注册状态位掩码）。\n'
        '2. **痛点二：对称内存与设备侧对象不好用普通 `malloc` 管理**。\n'
        '   - **[[ncclSpace]]**：在对称内存运行时（[[ncclDevrState]]）里，所有 rank 会预留一大片统一的虚拟地址偏移空间（如 128 GB），里面还没映射物理显存，不能像普通内存分配器那样把链表头写进空闲块里。[[ncclSpace]] 把元数据完全放在 CPU 侧的 `cuts[]` 切点数组里，实现“带外（out-of-band）”连续区间分配。\n'
        '   - **[[ncclShadowPool]]**：对称内存和 Device API 里经常需要同时存在一份 **GPU 显存对象**和一份 **CPU 侧“影子（shadow）”副本**，并且能随时根据 GPU 指针反查出对应的 CPU 副本指针。[[ncclShadowPool]] 用哈希表 + 小对象页池（[[ncclShadowPage]] + [[ncclShadowObject]]）把这两件事打包解决。\n\n'
        '**建议阅读顺序：** [[ncclRegCache]] → [[ncclReg]] → 缓冲注册状态位枚举（`register.h:18`） / [[ncclRegNetHandles]] / [[ncclPeerRegIpcAddr]] → [[ncclSpace]] → [[ncclShadowPool]] → [[ncclShadowPage]] / [[ncclShadowObject]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# C02: ncclComm 本体 + ncclComm::P2pSchedulePair (2 types, 160 keys)
# ==============================================================================

N[533] = dict(
    expect='ncclComm',
    zh='通信器总控结构体',
    key=True,
    brief='NCCL 中最大、最核心的结构体：代表“某一块 GPU 在某个通信组里的全套状态与总指挥室”（用户手里的 `ncclComm_t` 就是指向它的指针）。',
    what=(
        '在 NCCL 里，每块参与通信的 GPU 都会拥有一个独立的 `ncclComm` 对象（用户拿到的句柄 `ncclComm_t` 其实就是 `struct ncclComm*`）。'
        '它把一个 rank 在整个生命周期里需要知道和操控的一切都收纳在一起，大致可以分为五大块：\n'
        '- **身份与拓扑地图**：我是几号 `rank`、共几人 `nRanks`、在哪台机器 `node`、GPU 算力 `compCap`、全集群硬件拓扑 [[ncclTopoSystem]]、每个 rank 的名片 [[ncclPeerInfo]] 以及各种算法（Ring/Tree/NVLS/CollNet）的路线图 [[ncclTopoGraph]]。\n'
        '- **通道与连接资源**：最多 64 条并行通道 [[ncclChannel]]、可与父子通信器共用的 [[ncclSharedResources]]、后台代理线程 [[ncclProxyState]]、网络插件函数表（[[ncclNet_v11_t|ncclNet_t]] / [[ncclCollNet_v11_t|ncclCollNet_t]]）以及 Bootstrap 引导句柄。\n'
        '- **调度、规划与 GPU 交互**：任务规划器 [[ncclKernelPlanner]]、四大高频对象池（[[ncclMemoryPool]]）、发往 GPU 的精简版通信器 [[ncclKernelComm]]、CPU 写/GPU 读的 Work FIFO 环形缓冲、中止旗 `abortFlag` / `abortFlagDev`。\n'
        '- **性能调优与缓冲注册**：按“函数 × 算法 × 协议”建好的延迟/带宽代价表、外部调优插件 [[ncclTuner_v5_t|ncclTuner_t]]、剖析器 [[ncclProfilerProxy]]、零拷贝缓冲注册缓存 [[ncclRegCache]]。\n'
        '- **新特性扩展**：Copy Engine 集合通信 [[ncclCeColl]]、对称内存运行时 [[ncclDevrState]] 和对称内核状态 [[ncclSymkState]]。\n\n'
        '为了避免 158 个成员看起来像流水账，下面按源码声明顺序划分了 **17 个功能分组**，初学者可以顺着分组标题先看大框架，再按需点开各成员关联的子结构体。'
    ),
    life=(
        '由 `ncclCommInitRank*` / `ncclCommInitAll` / `ncclCommSplit` / `ncclCommShrink` 在 `src/init.cc` 中分配并在 `commAlloc()` → `initTransportsRank()` → `devCommSetup()` 几个阶段逐步填满；'
        '运行期间每次集合通信或 P2P 调用都会读写其中的 `planner`、`workFifo*`、`channels`、`regCache` 等；'
        '最后由 `ncclCommFinalize()` → `ncclCommDestroy()` 或 `ncclCommAbort()` 调用 `commFree()` 释放。'
    ),
    analogy=(
        '想象 8 块 GPU 要协同开一场高并发“线上研讨会”。每块 GPU 手里都发了一本厚厚的《参会总手册》——这就是它的 `ncclComm`：'
        '封面和封底印着防伪码（`startMagic`/`endMagic`）；第 1 章写着“我是几号发言人、坐哪排、哪台电脑”；第 2 章是会场布线图和 64 条高速传话通道（`topo`/`channels`）；'
        '第 3 章是发言计价表和调度排班表（`latencies`/`bandwidths`/`planner`）；附录里还有紧急散会按钮（`abortFlag`）和退房清理清单（`destructorHead`）。8 块 GPU 各持一本，内容严丝合缝地互相配套。'
    ),
    sections={
        'startMagic': '① 内存校验魔数与通信器级内存管理',
        'context': '② CUDA 上下文、父子共享资源与核心通道/拓扑表',
        'ncclNet': '③ 网络插件、CollNet 插件与 Bootstrap 引导通道',
        'connectSend': '④ 连接位图、拓扑图与动态建连/显存能力开关',
        'rank': '⑤ 本 rank 身份与 GPU/CPU 硬件属性',
        'node': '⑥ 物理节点、本地 rank 映射与 MNNVL / NVLink 域',
        'checkPointers': '⑦ 指针检查、DMA-BUF 与操作序号计数',
        'nChannels': '⑧ 通道数量与缓冲分块大小',
        'tunerConstants': '⑨ 性能调优代价表与线程配置',
        'asyncResult': '⑩ 异步错误状态与中止/销毁/撤销标志',
        'devComm': '⑪ GPU 侧精简副本与 Work FIFO 任务环形缓冲',
        'intraComm0': '⑫ 同进程多通信器链表与无锁栅栏同步（intra）',
        'proxyState': '⑬ Proxy 代理线程、CollNet 与 NVLS 硬件归约',
        'memPool_ncclTaskColl': '⑭ 高频对象内存池、Group 调度与 Kernel 规划器',
        'userRedOpCapacity': '⑮ 自定义归约算子、主线程异步回调与生命周期状态',
        'tunerPluginLoaded': '⑯ 外部插件（Tuner / Profiler）与 Copy Engine 集合通信',
        'regCache': '⑰ 缓冲区注册缓存、高速互联能力、对称内存运行时与尾部魔数',
    },
    m={
        # ① 内存校验魔数与通信器级内存管理
        'startMagic': '结构体头部防伪魔数（`uint64_t`），初始化时固定写入 `NCCL_MAGIC`（`src/init.cc:1996`），与最后一个成员 `endMagic` 前后夹击。必须是第一个成员（由 `static_assert` 保证）；如果运行中发现它被改写，说明发生了内存越界踩踏或传入了未初始化/已释放的野指针。',
        'memPermanent': '“永久”栈式内存分配器（[[ncclMemoryStack]]）。从这里分配的对象（如四大对象池的底层内存页、销毁节点 [[ncclDestructor]]、`p2pSchedule` 等）存活到整个通信器销毁才一次性整体释放，分配极快且没有内存碎片。',
        'memScoped': '“Group 作用域”栈式内存分配器（[[ncclMemoryStack]]）。通信器加入一次 `ncclGroupStart/End` 时执行 `ncclMemoryStackPush` 压入一帧（`group.h:115`），本次 Group 期间产生的临时数组、辅助结构都从这一帧分配；离开 Group 时只需一次 `ncclMemoryStackPop`（`group.h:137`）整帧回收，免去逐个 `free`。',
        'destructorHead': '资源销毁清单的单向链表头指针（指向 [[ncclDestructor]]）。初始化或运行中每申请一份伴随通信器生命周期的堆内存、显存或 GDR 句柄，就调用 `ncclCommPushFree` / `ncclCommPushCudaFree` 登记到链表头；`commFree()` 时沿链表逐个销毁，防止泄漏。',

        # ② CUDA 上下文、父子共享资源与核心通道/拓扑表
        'context': '指向本通信器绑定的 CUDA 上下文封装（[[ncclCudaContext]]），用于管理驱动层 `CUcontext` 与强流（[[ncclStrongStream]]）之间的关联。',
        'sharedRes': '指向可与父/子通信器共享的底层资源包（[[ncclSharedResources]]）。独立创建的通信器独占一份（`refCount = 1`）；经 `ncclCommSplit` / `ncclCommShrink` 且开启共享时，父子通信器指向同一份以复用通道连接、内部流和 Proxy 线程。',
        'topParentRanks': '指向堆上 `int` 数组（长度 `nRanks`）：**把“本通信器内的 rank 号”翻译成“最顶层父通信器里的 rank 号”**。拆分子通信器后新 rank 从 0 重新编号，但共享的底层通道和 Proxy 连接仍按顶层父通信器编号索引，因此离不开这张翻译表（独立通信器则为恒等映射 `i -> i`）。',
        'topParentLocalRanks': '指向堆上 `int` 数组（长度 `nRanks`）：把本通信器内的 rank 号翻译成**最顶层父通信器里的节点内本地 rank 号**（通过 `sharedRes->tpRankToLocalRank[topParentRanks[i]]` 计算，`src/init.cc:1246`）。',
        'channels': '长度固定为 `MAXCHANNELS`（64）的**通信通道数组**（元素类型 [[ncclChannel]]）。每条通道相当于一条独立并行的“数据传送带”（通常由 GPU 上 1 个 CTA 线程块驱动），内部存着该通道上的 Ring/Tree/CollNet/NVLS 邻居路线图和发送/接收连接指针。实际启用的有效条数由 `nChannels`、`nvlsChannels`、`p2pnChannels` 等决定。',
        'peerInfo': '指向堆上 [[ncclPeerInfo]] 数组（长度 `nRanks + 1`，多留 1 槽用于 CollNet 虚拟对端）：存放通信器里**每一个 rank 的硬件“名片”**（主机哈希、进程哈希、PCI Bus ID、CUDA 设备号、NVML/MNNVL Fabric 信息、NCCL 版本等）。初始化时通过 Bootstrap AllGather 互换得到，用来判断任意两个 rank 之间该走 P2P、SHM 还是 NET。',
        'topo': '指向本机硬件拓扑图对象（[[ncclTopoSystem]]），由 `ncclTopoGetSystem()`（`src/graph/topo.cc`）扫描 `/sys` 与 NVML 构建，记录 CPU、PCIe 交换机、GPU、NVLink、NIC 网卡及它们之间的链路带宽与距离，是搜索最优 Ring/Tree 路径和挑选亲和网卡的总依据。',
        'gproxyConn': '指向长度为 `nRanks` 的**全局 Proxy 连接数组**（元素类型 [[ncclProxyConnector]]，`src/init.cc:1261`）。它不隶属于某一条具体通道的收发连接，而是专门用来向目标 `proxyRank` 所在进程的 Proxy 线程发送通用 RPC 控制消息（例如 `ncclProxyMsgGetFd` 跨进程取 cuMem 文件描述符、`src/proxy.cc:1231`，以及 IPC 缓冲注册 `src/transport/p2p.cc:840`）。',
        'legacyRegCleanupQueue': '传统缓冲注册（非 CUDA Graph 场景下的旧式 IPC/显存注册）的延迟清理回调队列（[[ncclIntruQueue]]，节点类型为 [[ncclCommCallback]]）。通信器在 `commDestroySync()`（`src/init.cc:2235`）时会清空并逐一执行其中的清理回调。',
        'peerInfoValid': '原子布尔标志：指示 `peerInfo` 数组是否已经完成全局 AllGather 填充（`src/init.cc:891` 用 `__ATOMIC_RELEASE` 置 `true`）。其他线程（如 RAS 诊断线程）访问 `comm->peerInfo` 前必须先检查它，避免读到未初始化的数据。',

        # ③ 网络插件、CollNet 插件与 Bootstrap 引导通道
        'ncclNet': '指向当前选中的**网络传输插件函数表**（[[ncclNet_v11_t|ncclNet_t]] 指针）。可能是内置的 IB/RoCE 实现、Socket 实现，也可能是外部动态加载的第三方网络插件；跨机建连、异步收发（`isend`/`irecv`/`test`）、网卡内存注册（`regMr`）全靠这张函数表分发。',
        'netContext': '网络插件初始化时返回的不透明上下文指针（`void*`），保存该通信器在网络插件内部的私有状态，每次调用 `ncclNet` 接口时原样传回给插件。',
        'ginContext': 'GIN（GPU-Initiated Networking，GPU 主动发起网络通信）后端的网络上下文指针（`void*`），在 `src/gin/gin_host.cc:120` 传给 `ginState->ncclGin->connect()` 等接口。',
        'netPluginIndex': '当前通信器所选用网络插件在全局插件表 `netPluginLibs[]` 中的下标（`src/plugin/net.cc:241`）。拓扑搜索（`src/graph/topo.cc:1464`）与子通信器共享资源时会用它识别正在使用哪个网络插件。',
        'ncclNetVer': '当前网络插件实现的接口版本号（整数，如 `4`、`6`~`11`，`src/plugin/net.cc:240`）。不同版本插件在能力（如是否支持多接收、DMA-BUF、融合网卡）上略有差异，源码据此做版本兼容分支（如 `src/graph/paths.cc:599`）。',
        'netDeviceType': '网络设备的硬件卸载类型（[[ncclNetDeviceType]]），区分普通主机端驱动模式还是带设备端解包/硬件队列能力（如 `NCCL_NET_DEVICE_UNPACK`）的网络设备；影响缓冲区注册路径（`src/register/coll_reg.cc:335`、`sendrecv_reg.cc:14`）。',
        'ncclCollNet': '指向 **CollNet（集合网络/交换机内硬件归约，如 InfiniBand SHARP）**插件的函数表（[[ncclCollNet_v11_t|ncclCollNet_t]] 指针）；若环境不支持或未启用 CollNet，则为 `NULL`。',
        'collNetContext': 'CollNet 插件初始化时返回的不透明上下文指针（`void*`），供后续所有 `ncclCollNet` 回调传入。',
        'bootstrap': '指向 **Bootstrap 引导网络状态**（[[bootstrapState]]）的 `void*` 指针。在 GPU 间的高速数据通道还没建立之前，以及后续 `ncclCommSplit`、懒建连交换句柄时，各 rank 都是靠这条基于 TCP Socket 的带外控制通道做 `bootstrapAllGather`、`bootstrapSend`/`Recv` 传递元数据。',

        # ④ 连接位图、拓扑图与动态建连/显存能力开关
        'connectSend': '指向堆上 `uint64_t` 数组（长度 `nRanks`）：**发送方向的待建连通道位图**。`connectSend[peer]` 的第 `c` 位为 `1`，表示本 rank 在第 `c` 条通道上需要向 `peer` 建立发送连接（`ncclTransportP2pSetup()` 读取并建连后清零）。',
        'connectRecv': '指向堆上 `uint64_t` 数组（长度 `nRanks`）：**接收方向的待建连通道位图**。`connectRecv[peer]` 的第 `c` 位为 `1`，表示本 rank 在第 `c` 条通道上需要从 `peer` 建立接收连接。',
        'graphs': '长度 `NCCL_NUM_ALGORITHMS`（7）的**拓扑搜索结果数组**（元素类型 [[ncclTopoGraph]]），按算法下标依次保存 Tree、Ring、CollNet Direct、CollNet Chain、NVLS、NVLS Tree、PAT 搜索出来的通道数、每条通道的 GPU/NIC 走线、机内/跨机估算带宽与互联类型。',
        'maxTreePattern': '全集群所有节点在 Tree 算法中出现的最大树形态编码（`src/init.cc:1187` 汇总自 AllGather3 的 [[graphInfo.pattern]]），用于在多机异构拓扑下统一 Tree 的跨节点建连方式。',
        'initAlgoChannels': '长度 `NCCL_NUM_ALGORITHMS`（7）的布尔数组：记录每种集合通信算法的通道连接是否已经完成初始化。当开启动态懒建连（`runtimeConn == true`）时，第一次调用某算法会检查 `initAlgoChannels[algo] == false`（`src/enqueue.cc:453`）并触发 `ncclCollPreconnect()` 现场建连。',
        'runtimeConn': '布尔开关：是否启用**运行时动态建连（Lazy/Runtime Connect）**。在 `src/init.cc:1269` 由 `comm->cuMemSupport && ncclParamRuntimeConnect()` 决定（对应环境变量 [[env:NCCL_RUNTIME_CONNECT]]）：开启后初始化时跳过未用算法的建连，显著加快超大集群通信器创建速度。',
        'directMode': '布尔标志：标记通信器中是否处于**单进程多卡模式**（即存在某个操作系统进程同时管理多个本地 rank，例如 `ncclCommInitAll` 或多线程多卡，`src/init.cc:1253` 由 `ncclTransportCheckP2pType()` 探测）。该模式下同进程内 GPU 可以直接传显存指针而无需走跨进程 IPC，同时传统跨进程 IPC 注册会被禁用（`src/transport/p2p.cc:850`）。',
        'cuMemSupport': '整型标志（0/1）：当前环境是否启用了 CUDA Driver **cuMem 虚拟内存管理 API**（`cuMemCreate`/`cuMemMap` 等，由 `ncclCuMemEnable()` 判定）。支持 cuMem 是使用 NVLS、MNNVL、对称内存以及动态建连的前提条件。',
        'magic': '全通信器所有 rank 共享的 64 位随机魔数（暗号）。源码注释强调“它不是加密密钥，只用于发现连接错配”：底层网络和 Proxy 握手时都会校验双方 `magic` 是否一致，防止不同通信器串台。',
        'commHash': '通信器的 64 位唯一哈希指纹。从零创建时由 [[ncclUniqueId.internal]] 哈希得到（`src/init.cc:1570`），拆分/收缩时结合父 `commHash` 与 `splitCount` 等混合哈希生成，广泛用于日志、Profiler、RAS 和调试工具区分不同通信器。',

        # ⑤ 本 rank 身份与 GPU/CPU 硬件属性
        'rank': '当前 GPU 在本通信器中的**全局编号**（`0` 到 `nRanks - 1`）。整个通信逻辑（谁是环上的邻居、负责哪段数据切片）几乎都围绕它展开。',
        'nRanks': '本通信器包含的 **rank 总数**（通常等于参与通信的 GPU 总卡数）。',
        'cudaDev': '本 rank 绑定的 **CUDA Runtime 设备序号**（即传给 `cudaSetDevice(comm->cudaDev)` 的编号，受 `CUDA_VISIBLE_DEVICES` 影响）。',
        'nvmlDev': '本 rank 对应的 **NVML（NVIDIA Management Library）设备序号**。由于 `CUDA_VISIBLE_DEVICES` 重排或 MIG 分区，NVML 设备号可能与 `cudaDev` 不同；查询 NVLink 状态、Fabric 信息、PCIe 属性时需要使用 `nvmlDev`。',
        'compCap': '本块 GPU 的 **Compute Capability（计算能力）**整数编码，格式为 `major * 10 + minor`（例如 Volta = 70、Ampere A100 = 80、Hopper H100 = 90、Blackwell B200 = 100）。用于判断是否支持 CGA、NVLS、FP8、Hopper 调度特性等。',
        'minCompCap': '整个通信器所有 GPU 中**最低**的计算能力（经 AllGather 汇总）。异构集群混用不同代 GPU 时，某些高版本架构专属特性（如对称内存内核或特定优化）必须看 `minCompCap` 以迁就最老的卡。',
        'maxCompCap': '整个通信器所有 GPU 中**最高**的计算能力，与 `minCompCap` 配对判断是否异构。',
        'busId': '本块 GPU 的 **PCIe 总线地址**（经 `busIdToInt64()` 压缩后的 64 位整数格式，对应如 `0000:17:00.0`）。用于在 [[ncclTopoSystem]] 拓扑图中精确定位自己所插的物理 PCIe 槽位。',
        'cpuAffinity': '离本块 GPU 最近的 **CPU 核心亲和性位图**（Linux `cpu_set_t`，来自 `ncclTopoGetCpuAffinity()`，`src/init.cc:999`）。初始化期间会临时把当前线程绑到这些 CPU 核上（结束后恢复）；在 `src/group.cc:139,196,208` 启动后台预建连线程（`!isThreadMain`）时也会用它绑核，减少跨 NUMA 访存延迟。',
        'cudaArch': '设备端编译架构编号（整数，对应 CUDA 宏 `__CUDA_ARCH__`，等于 `compCap * 10`，例如 Hopper 为 `900`、Blackwell 为 `1000`，`src/init.cc:1580`）。用于查询动态共享内存大小 `ncclShmemDynamicSize(comm->cudaArch)`、最大 kernel 参数大小 `ncclMaxKernelArgsSize(comm->cudaArch)` 以及对称内核分块参数（`src/sym_kernels.cc:130`）。',
        'cpuArch': '主机 CPU 指令集架构编号（常量见 `src/include/graph.h`，如 `NCCL_TOPO_CPU_ARCH_X86`、`ARM`、`POWER`；若集群混用多种 CPU 架构则在 AllGather3 后被置为 `NCCL_TOPO_CPU_ARCH_MIXED`，`src/init.cc:1113`）。',
        'cpuVendor': '主机 CPU 厂商编号（如 Intel、AMD、ARM、兆芯等；异构混用时置为 `NCCL_TOPO_CPU_VENDOR_MIXED`，`src/init.cc:1117`）。',

        # ⑥ 物理节点、本地 rank 映射与 MNNVL / NVLink 域
        'node': '当前 rank 所在的**物理节点（机器）编号**（`0` 到 `nNodes - 1`），等于 `rankToNode[rank]`。',
        'nNodes': '本通信器一共跨越了多少台**物理节点（机器）**。`nNodes == 1` 表示纯单机通信（无需走跨机网卡）。',
        'localRank': '当前 rank 在自己这台物理机器上的**机内本地编号**（`0` 到 `localRanks - 1`），等于 `rankToLocalRank[rank]`。',
        'localRanks': '当前这台物理机器上参与本通信器的 **rank 总数**（例如单机 8 卡训练时为 `8`）。',
        'maxLocalRanks': '所有物理节点中，单机 rank 数的**最大值**（`src/init.cc:1144`）。例如当 `maxLocalRanks == 1` 时说明每台机器只有 1 张卡（`isOneRPN = true`）。',
        'minLocalRanks': '所有物理节点中，单机 rank 数的**最小值**（`src/init.cc:1145`）。与 `maxLocalRanks` 一起判断是否每个节点的卡数完全均匀，并填入 `nvlDomainInfo`。',
        'rankToNode': '指向堆上 `int` 数组（长度 `nRanks`）：**全局 rank → 物理节点编号**的查询表。判断任意两张卡是不是在同一台机器上只需看 `rankToNode[a] == rankToNode[b]`。',
        'rankToLocalRank': '指向堆上 `int` 数组（长度 `nRanks`）：**全局 rank → 其所在节点内的本地编号**的查询表。',
        'localRankToRank': '指向本机对应的 `int` 数组（实际直接指向 `nodeRanks[node].localRankToRank`，`src/init.cc:1153`）：**本机本地编号 `0 ~ localRanks-1` → 全局 rank 号**的反向查询表。',
        'nodeRanks': '指向堆上 [[ncclNodeRanks]] 数组（长度 `nNodes`）：完整保存**每一台物理机器**上的卡数 `localRanks` 及 `localRankToRank[]` 列表，方便查询任意远程节点上有哪些 rank。',
        'MNNVL': '整型标志（0/1）：当前通信器是否启用了 **MNNVL（Multi-Node NVLink，多节点 NVLink 互通）**。在 GB200 NVL72 等机柜系统上，跨物理主机的 GPU 通过 NVSwitch 直接互连时此值为 `1`。',
        'clique': '本 rank 所属的 **MNNVL NVLink 互通域（Clique）信息**（内嵌结构体 [[cliqueInfo]]），保存该域的 `id`、成员数 `size` 及所有成员的全局 rank 列表 `ranks`。',
        'cliqueRank': '当前 rank 在所属 MNNVL Clique 里的**域内序号**（`0` 到 `clique.size - 1`，在 `src/mnnvl.cc:47` 计算）。',
        'nvlDomainInfo': 'NVLink 域规模摘要结构体（[[ncclNvlDomainInfo_v5_t]]），记录 NVLink 域数量（`nNvlDomains`）及每个域内最少/最多 rank 数（`src/init.cc:756-758`），在初始化外部调优插件时传给 `comm->tuner->init()`（`src/init.cc:1354`）。',

        # ⑦ 指针检查、DMA-BUF 与操作序号计数
        'checkPointers': '布尔开关：是否在每次入队通信（`ncclEnqueueCheck`）和缓冲注册（`ncclRegister`）时调用 `cudaPointerGetAttributes()` 校验用户传入的显存指针是否合法且属于当前 GPU。由环境变量 [[env:NCCL_CHECK_POINTERS]] `= 1` 开启（`src/init.cc:452`），排查非法指针有用但会增加每次调用的 CPU 开销。',
        'dmaBufSupport': '布尔标志：当前 GPU、驱动和 Linux 内核是否支持 **DMA-BUF**（内核标准的显存导出机制，让 RDMA 网卡无需依赖旧版 `nvidia-peermem` 内核模块就能直接 GPUDirect 访问 GPU 显存，`src/init.cc:367` 探测）。',
        'opCount': '64 位操作计数器：追踪本通信器累计发射的 CUDA/Proxy 操作序号（包含 P2P 和集合通信，`src/proxy.cc:1005` 递增），在 `NCCL_COLL` 调试日志中打印（`src/enqueue.cc:2646`）方便对齐各个 rank 跑到了第几次操作。',
        'collOpCount': '64 位集合通信专用计数器：本通信器累计提交的集合通信次数（每次发射 [[ncclKernelPlan]] 时加上 `plan->collOpCount`，`src/enqueue.cc:1271`）。注意与父子共享的 [[ncclSharedResources.collOpCount]] 区分：前者只计本通信器自己，后者计共享同一套连接的所有通信器。',

        # ⑧ 通道数量与缓冲分块大小
        'nChannels': '集合通信**建连使用的通道数**（Ring 与 Tree 拓扑搜索结果的较小值，随后可能按 `minCTAs`/`maxCTAs` 调整）。决定了 `channels[]` 数组里有多少条通道实际建立了集合通信连接。',
        'collChannels': '集合通信**入队参考的通道数**（`src/graph/connect.cc:494,504` 中初始化为 `comm->nChannels`，并与拓扑连接结果取最小值）。',
        'nvlsChannels': '**NVLS（NVLink SHARP）算法可用的通道数**（`src/transport/nvls.cc:199` 按硬件能力与 `config.minCTAs`/`maxCTAs`/`nvlsCTAs` 裁定；不支持 NVLS 时为 `0`）。入队选择 NVLS 时据此限制最大 CTA 数量（`src/enqueue.cc:527,1882`）。',
        'nvlsHeads': '长度 `MAXCHANNELS`（64）的 `int` 数组：记录各条通道上负责 NVLS 跨节点代理转发的 **head rank 列表**（在 `src/graph/connect.cc:89` 从 `topoRanks->nvlsHeads` 拷贝）。既用于检查 `ncclCommSplit` 时能否安全 `splitShare`，也用于在 `src/transport/coll_net.cc:1511` 复用给 `collNetHeads`。',
        'p2pnChannels': '**P2P（`ncclSend`/`ncclRecv`）可用的通道总数**（通常是 2 的幂，上限 `MAXCHANNELS`）。决定点对点任务可以分散到多少条通道上并发执行。',
        'p2pnChannelsPerPeer': 'P2P 通信时，**每个通信对端（peer）分配使用的通道数**（例如 1、2、4，受机内 NVLink 带宽或 [[ncclConfig_v22800.nChannelsPerNetPeer]] 影响）。向同一个 peer 发大块数据时，会拆条并行走这么多条通道以打满带宽。',
        'p2pSchedGroupSize': '构建 `p2pSchedule` 调度表时采用的**每组本地 rank 大小**（由 `computeP2pSchedule()` 在 `src/init.cc:776` 取各节点 `localRanks` 的最大公约数并向下取 2 的幂算出）。在 `src/include/channel.h:22` 中用于计算 P2P 通道轮转偏移，避免多卡同时争抢同一条链路。',
        'allocP2pNetLLBuffers': '布尔开关：跨机网络的 P2P 连接是否需要额外分配 **LL（Low-Latency，低延迟）协议缓冲**。由环境变量 [[env:NCCL_ALLOC_P2P_NET_LL_BUFFERS]] 控制（`src/init.cc:1063`），同步传递给 [[ncclProxyState]]（`src/proxy.cc:1867`）。开启后小消息 P2P 延迟更低但更占显存。',
        'buffSizes': '长度 `NCCL_NUM_PROTOCOLS`（3）的 `int` 数组：分别保存 **LL（0）、LL128（1）、Simple（2）**三种协议每条连接的环形 FIFO 缓冲区总大小（单位：字节，默认如 Simple 4 MB、LL128 约 1 MB 等，可用 [[env:NCCL_BUFFSIZE]] 覆盖）。每个 FIFO 会再均分为 `NCCL_STEPS`（8）格流水线搬运。',
        'p2pChunkSize': 'P2P 通信每次搬运一个数据块（chunk）的基准大小（单位：字节）。子通信器共享资源时会与 [[ncclSharedResources.tpP2pChunkSize]] 取最小值对齐（`src/init.cc:725`）。',
        'nvlsChunkSize': 'NVLS 通信每次搬运一个数据块（chunk）的大小（单位：字节），在 `src/enqueue.cc:2045,2061` 决定 NVLS 任务的单步分块上限。',

        # ⑨ 性能调优代价表与线程配置
        'tunerConstants': '调优模型基础常量表（[[ncclTunerConstants_v5_t|ncclTunerConstants_t]]），包含不同硬件、算法、协议的基准延迟、基础带宽、NVLS/Tree 系数等；初始化外部调优插件时传给插件，允许插件按需修改其中的系数（`src/init.cc:1354`）。',
        'threadThresholds': '二维数组 `[NCCL_NUM_ALGORITHMS][NCCL_NUM_PROTOCOLS]`（`ssize_t`）：**每线程最小字节数阈值**。入队计算需要起几条通道时，如果 `数据总字节数` 小于 `通道数 * 每通道线程数 * threadThresholds[algo][proto]`，就会主动缩减通道数以减少小消息启动浪费（`src/enqueue.cc:1867`）。默认来自 `NCCL_LL/LL128/SIMPLE_THREAD_THRESHOLD`，可用 [[env:NCCL_THREAD_THRESHOLDS]] 覆盖。',
        'latencies': '三维浮点数组 `[NCCL_NUM_FUNCTIONS][NCCL_NUM_ALGORITHMS][NCCL_NUM_PROTOCOLS]`：**基础固定延迟表（单位：微秒 us）**。由 `ncclTopoTuneModel()`（`src/graph/tuning.cc`）根据拓扑、硬件和规模预先算好；每次集合通信入队时，代价模型用 `耗时 ≈ latency + nBytes / bandwidth` 遍历选出最快的算法与协议组合。',
        'bandwidths': '三维浮点数组 `[NCCL_NUM_FUNCTIONS][NCCL_NUM_ALGORITHMS][NCCL_NUM_PROTOCOLS]`：**有效算法带宽表（单位：GB/s）**。与 `latencies` 配套构成 NCCL 内置性能预测模型。',
        'maxThreads': '二维 `int` 数组 `[NCCL_NUM_ALGORITHMS][NCCL_NUM_PROTOCOLS]`：每种“算法 × 协议”组合下**单个 CTA 线程块允许使用的最大 CUDA 线程数**（通常是 32 的倍数，如 256、512、640；除以 `WARP_SIZE=32` 即得到最大 warp 数）。',

        # ⑩ 异步错误状态与中止/销毁/撤销标志
        'asyncResult': '通信器当前的**异步状态 / 异步错误码**（[[ncclResult_t]]）。非阻塞模式下，后台线程或 Proxy 线程发现出错（如远端断连、超时）后会通过 `ncclCommSetAsyncError()` 原子写入此处；用户调用 `ncclCommGetAsyncError()` 读到的就是它。',
        'abortFlag': '指向主机内存 `uint32_t` 的**中止标志指针**（“紧急刹车旗”）。正常为 `0`；一旦调用 `ncclCommAbort()`、发生致命异步错误或 Group 失败，它被原子置为 `1`，所有正在等待网络、Bootstrap 或 Proxy 的 CPU 线程循环都会立即感知并跳出，避免永久死锁。',
        'abortFlagDev': '指向**锁页零拷贝主机内存（Pinned Host Memory）**中 `uint32_t` 的设备可见中止标志指针（与 `abortFlag` 同步置 `1`）。GPU kernel 内部每隔若干次轮询会直接通过 PCIe/NVLink 读这个地址（经由 [[ncclKernelComm.abortFlag]]），看到非 0 就立即终止 kernel 防止 GPU 挂死。',
        'abortFlagRefCount': '指向堆上 `int` 的**中止标志引用计数**（`src/init.cc:1995,2586,320`）。当父子通信器共享资源时，子通信器会复用父通信器的 `abortFlag` / `abortFlagDev` 并递增此计数；只有减到 `0` 时 `commFree()` 才释放这两块内存。',
        'childAbortFlag': '指向正在拆分/收缩中的**子通信器主机侧 `abortFlag`** 的指针（可为 `NULL`）。在 `ncclCommSplit` / `ncclCommShrink` 尚未完成前，如果父通信器被中止，会通过它顺带叫停子通信器（`src/init.cc:1591`、`src/group.cc:443`）。',
        'childAbortFlagDev': '指向正在拆分/收缩中的**子通信器设备侧 `abortFlagDev`** 的指针（`src/init.cc:2595`），与 `childAbortFlag` 配套使用。',
        'destroyFlag': '整型标志（`0` / `1`）：标记当前通信器是否已经进入**销毁/中止流程**（如 `ncclCommAbort()` 在 `src/init.cc:2516` 将其置 `1`）。用于防止重复释放，并阻止 `ncclCommRevoke()` 或后台回调在销毁期间再写入错误状态。',
        'revokedFlag': '整型标志（`0` / `1`）：标记当前通信器是否已被 `ncclCommRevoke()` **撤销**（`src/init.cc:2469` 置 `1`）。一旦置 `1`，禁止继续入队新通信操作（`src/enqueue.cc:2624`），且后续 `ncclCommShrink` 不允许再与该已撤销父通信器共享资源（`src/init.cc:2582`）。',

        # ⑪ GPU 侧精简副本与 Work FIFO 任务环形缓冲
        'devComm': '指向 **GPU 显存**中设备侧精简通信器 [[ncclKernelComm]] 的指针。注释特别说明它实际指向 [[ncclKernelCommAndChannels]] 的 `.comm` 成员（后面紧挨着全部 `channels[]`），在 `devCommSetup()`（`src/init.cc:517`）中分配并拷贝到显存，每次启动 NCCL kernel 时作为参数传给 GPU。',
        'workArgsBytes': '单次 GPU kernel 启动参数区能容纳的最大字节数（`uint32_t`，在 `src/init.cc:530` 取 [[env:NCCL_WORK_ARGS_BYTES]] 与硬件上限 `ncclMaxKernelArgsSize(cudaArch)` 的较小值，如老架构 4 KB、Hopper+ 可达 32 KB）。如果一次计划的任务描述足够小，直接塞进 kernel 参数区传给 GPU，连 Work FIFO 显存都不用读，延迟最低。',
        'workFifoBytes': '**Work FIFO 环形缓冲区的总字节数**（`uint32_t`，必须是 **2 的幂**以便用 `& (workFifoBytes - 1)` 快速回绕取模，上限 1 GB；由 [[env:NCCL_WORK_FIFO_BYTES]] 决定，`src/init.cc:537-542`）。',
        'workFifoBuf': '**Work FIFO 在 CPU 主机侧的写入地址**（`void*`）。当一批任务塞不下 kernel 参数区时，CPU 把 [[ncclDevWorkBatch]] 和 [[ncclDevWorkColl]]/[[ncclDevWorkP2p]] 写进这块环形缓冲里，再让 GPU kernel 按偏移来读。在支持 GDRCopy 时它是映射的 GPU 显存写合并地址，否则是锁页主机内存（`src/init.cc:551-557`）。',
        'workFifoBufDev': '**同一块 Work FIFO 在 GPU 设备侧的读取地址**（`void*`）。若通过 GDRCopy 分配在 GPU 显存中，则它是显存地址；若分配在锁页主机内存中，则等于 `workFifoBuf`（`src/init.cc:558`）。每次发射时会赋给 `plan->kernelArgs->workBuf`（`src/enqueue.cc:1171`）。',
        'workFifoBufGdrHandle': '当 Work FIFO 借助 **GDRCopy** 分配在 GPU 显存里时保存的 GDRCopy 映射句柄（`void*`，`src/init.cc:551`）；未用 GDRCopy 时为 `NULL`。写入完成后若它非空，CPU 会执行 `wc_store_fence()` 冲刷写合并缓冲保证 GPU 看到最新数据（`src/enqueue.cc:1219`）。',
        'workFifoProduced': 'CPU 累计写入 Work FIFO 的单调递增字节数（`uint32_t`，按 `2^32` 自然回绕）。无符号减法 `workFifoProduced - workFifoConsumed` 就是 FIFO 中尚未被 GPU 消费完的在途字节数，写入前必须等待它不超过 `workFifoBytes`（`src/enqueue.cc:1123`）防止覆盖未读数据。',
        'workFifoProducedLastRecorded': '上一次在 CUDA 流上插入消费回收事件时的 `workFifoProduced` 快照值（`uint32_t`）。在 `src/enqueue.cc:1703` 中，每当新写入量超过 `workFifoBytes / 8` 才记录一次 CUDA 事件来推进 `workFifoConsumed`，避免每次极小发射都插事件的开销。',
        'workFifoConsumed': '已知 GPU 已经消费完毕的 Work FIFO 字节数（`uint32_t`）。当 `eventCallbackQueue` 里的回收事件完成时，回调函数把对应快照值更新到这里（`src/enqueue.cc:1684`），腾出环形缓冲空间供后续写入。',

        # ⑫ 同进程多通信器链表与无锁栅栏同步（intra）
        'intraComm0': '指向**同一个操作系统进程内**属于同一通信组的所有 `ncclComm` 的“组长”（头节点，可能是自己）。单进程管理多张 GPU（如多线程或 `ncclCommInitAll`）时，它们共享进程内存，可通过 `intraComm0` 直接做无锁内存栅栏同步和协调释放（`src/init.cc:2309`）。',
        'intraNext': '指向同进程内下一个 `ncclComm` 的单向链表指针，以 `intraComm0` 为表头串联起同进程里所有同组 rank。',
        'intraRank': '本通信器在同进程链表里的序号（`0` 到 `intraRanks - 1`）。',
        'intraRanks': '当前操作系统进程中，属于本通信组的 `ncclComm` 总个数（典型一进程一卡模式下为 `1`；单进程 8 卡模式下为 `8`）。',
        'intraBarrierPhase': '同进程无锁栅栏（`ncclCommIntraBarrierIn/Out`，`src/include/comm.h:731`）的**本地相位计数**（每过一次栅栏递增，用来与组长的 `intraBarrierGate` 比对判断本轮是否已全员到齐）。',
        'intraPad1': '长度 `64 - sizeof(uint64_t)`（56 字节）的缓存行填充字节数组，把 `intraBarrierCounter` 隔开到独立的 64 字节 CPU 缓存行，避免多线程频繁原子递增计数器时与其他字段发生“伪共享（False Sharing）”。',
        'intraBarrierCounter': '同进程无锁栅栏的**到达计数器**（仅 `intraComm0` 组长上的该字段有效）。每个同进程通信器进入栅栏时对其原子加 1，当所有 `intraRanks` 个都到齐后，组长翻转 `intraBarrierGate` 放行大家。',
        'intraPad2': '长度 `64 - sizeof(uint64_t)`（56 字节）的缓存行填充字节数组，把 `intraBarrierCounter` 和 `intraBarrierGate` 隔离在不同缓存行中。',
        'intraBarrierGate': '同进程无锁栅栏的**放行闸门**（仅 `intraComm0` 组长上的有效）。组长在全员到达栅栏后原子更新它，其余正在自旋等待的同进程线程看到闸门值变化后立即同时通过。',

        # ⑬ Proxy 代理线程、CollNet 与 NVLS 硬件归约
        'proxyState': '指向本通信器使用的 **Proxy 代理线程全局状态**（[[ncclProxyState]] 指针，通常与 `sharedRes->proxyState` 相同）。负责跨机网络收发、SHM 拷贝和 UDS 控制面通信。',
        'proxyRefCountOld': '记录停止 Proxy 时对共享 `proxyState->refCount` 执行原子减 1 之后的剩余值（`src/proxy.cc:1893`）。如果等于 `0`，说明自己是最后一个使用该 Proxy 线程的通信器，因此由自己负责 `pthread_join` 回收后台代理线程（`src/init.cc:254,2428`）。',
        'isOneRPN': '布尔标志：**是否每台物理节点只有 1 个 rank**（One Rank Per Node，由 `comm->maxLocalRanks == 1` 判定，`src/init.cc:1209`）。在 CollNet 等场景下，每机 1 卡时不需要机内先归约再上交换机，可以走更简洁的路径。',
        'collNetSupportMatrix': '二维字节表 `[4][ncclNumTypes]`（行下标对应 `sum`/`prod`/`max`/`min` 4 种基础归约操作，列下标对应 [[ncclDataType_t]] 12 种数据类型）：记录底层 CollNet 交换机（如 SHARP）是否支持每一种“归约操作 × 数据类型”组合（1 = 支持，0 = 不支持）。',
        'collNetHeads': '指向堆上 `int` 数组（长度 `collNetHeadsNum`）：保存本机负责与 CollNet 交换机直接对接的 **head rank（代理头节点 GPU）编号列表**（`src/transport/coll_net.cc:1494,1508`）。在单机多卡开启 CollNet 时，通常先机内汇聚到 head rank，再由 head rank 上交换机做跨机硬件归约。',
        'collNetHeadsNum': '`collNetHeads` 数组里的有效 head rank 个数（`src/transport/coll_net.cc:1502,1509`），调优模型也会参考它（`src/graph/tuning.cc:331`）。',
        'collNetDenseToUserRank': '指向 `int` 数组（长度 `nRanks`）：**CollNet 紧凑编号 → 用户全局 rank** 的映射表（`src/transport/coll_net.cc:1473`）。因为 CollNet Direct 算法要求每台机器的 head rank 排在最前面连续编号，所以需要把用户 rank 重排成“紧凑（dense）”序号；本表也会同步拷贝到 GPU 显存的 [[ncclKernelComm.collNetDenseToUserRank]]（`src/init.cc:576`）。',
        'collNetUserToDenseRank': '指向 `int` 数组（长度 `nRanks`，分配在 `memPermanent` 上，`src/transport/coll_net.cc:1459`）：`collNetDenseToUserRank` 的反向映射表，**用户全局 rank → CollNet 紧凑编号**。',
        'collNetSharedRes': '指向可与父子通信器共享的 **CollNet 代理与缓冲区资源**（[[ncclCollNetSharedRes]]）。',
        'nvlsSupport': '整型标志（0/1）：当前通信器是否支持 **NVLS（NVLink SHARP）**——利用 Hopper/Blackwell 架构 NVSwitch 芯片内建的硬件多播（Multicast）与交换机内归约能力来极大加速 AllReduce / AllGather / ReduceScatter。',
        'nvlsRegSupport': '整型标志（0/1）：是否支持将**用户缓冲区直接注册给 NVLS 多播组**（零拷贝 NVLS，`src/init.cc:922,950`）。注意在 MNNVL 模式下会被置为 `0`，在 `src/register/coll_reg.cc:48,128` 决定集合通信能否走 NVLS 零拷贝注册路径。',
        'nvlsResources': '指向可共享的 **NVLS 多播资源对象**（[[ncclNvlsSharedRes]]），存放 NVLS 多播句柄、共享信用缓冲与信用计数等。',

        # ⑭ 高频对象内存池、Group 调度与 Kernel 规划器
        'memPool_ncclTaskColl': '[[ncclTaskColl]] 对象的专属回收内存池（[[ncclMemoryPool]]，底层页从 `memPermanent` 切出）。每次调用集合通信都要新建任务对象，用对象池回收复用可以彻底避免高频 `malloc`/`free` 抖动。',
        'memPool_ncclTaskP2p': '[[ncclTaskP2p]] 对象的专属回收内存池（[[ncclMemoryPool]]），用于高频 `ncclSend`/`ncclRecv`/`AlltoAll` 任务复用。',
        'memPool_ncclProxyOp': '[[ncclProxyOp]] 对象的专属回收内存池（[[ncclMemoryPool]]），用于回收提交给 Proxy 线程的网络/SHM 工单描述对象。',
        'memPool_ncclKernelPlan': '[[ncclKernelPlan]] 对象的专属回收内存池（[[ncclMemoryPool]]），用于回收每次 Group 发射组装出的内核执行计划。',
        'groupNext': '长度 `ncclGroupTaskTypeNum`（2）的 [[ncclComm]] 指针数组：把当前线程一次 `ncclGroupStart/End` 里涉及的所有通信器按任务类型（`Collective`、`SymRegister`，见 [[ncclGroupTaskType]]）串成单向链表。**特殊哨兵值 `0x1`** 表示“当前通信器还没加入此类型的 Group 链表”，防止同一个通信器被重复入链。',
        'preconnectNext': '与 `groupNext` 类似，串起本次 Group 里**需要先执行 P2P 预建连**的通信器子集链表；值为 **`0x1`** 表示目前不需要预建连。',
        'localPersistentRefs': '引用计数（`int`）：当前有多少个**持久化的（被 CUDA Graph 捕获的）执行计划列表**正在引用本通信器（`src/enqueue.cc:1544,1337`）。在 `commDestroySync()`（`src/init.cc:2232`）销毁前必须循环轮询回调直到它降为 `0`，确保所有引用本通信器的 CUDA Graph 都已释放完毕。',
        'p2pSchedule': '指向长度为 `nRanks` 的 **P2P 轮次调度表**（元素类型为嵌套结构体 [[ncclComm::P2pSchedulePair]]，分配在 `memPermanent` 上，`src/init.cc:1265`）。第 `round` 项写着“第 `round` 轮我应该向哪个 `sendRank` 发、同时从哪个 `recvRank` 收”，采用二次排列算法错开各节点的收发目标（`src/init.cc:809-825`），防止全员 `AlltoAll` 时所有卡同时撞向同一张网卡引发拥塞。',
        'planner': '内嵌的 **Host 侧任务规划器**（[[ncclKernelPlanner]]）。用户调用的集合通信和 P2P 任务会先按算法/大小/对端分类暂存在这里；到 `ncclGroupEnd()` 时由规划器统一排序、合并、切成一块块可发射的 [[ncclKernelPlan]]。',
        'memPool': '本通信器专属的 **CUDA 异步内存池**（`cudaMemPool_t`，`src/init.cc:491` 创建并把释放阈值设为 `UINT64_MAX` 以常驻缓存）。主要用于在 CUDA Graph 捕获或持久化计划中用 `cudaMallocAsync()` 为设备侧 work 缓冲做流有序（stream-ordered）分配（`src/enqueue.cc:1234`）。',
        'eventCallbackQueue': '绑定了 CUDA 事件的异步清理回调队列（[[ncclIntruQueue]]，节点类型 [[ncclCommEventCallback]]）。源码注释说明：用 `cudaEventQuery` 轮询替代 CUDA Host Callback，是因为 Host Callback 会阻塞该流上后续所有 GPU kernel 启动，而事件轮询完全不卡 GPU 流水线。',

        # ⑮ 自定义归约算子、主线程异步回调与生命周期状态
        'userRedOpCapacity': '`userRedOps` 动态数组当前已分配的槽位总容量（`int`）。槽位用满时自动扩容（`src/enqueue.cc:2673`）。',
        'userRedOpFreeHead': '`userRedOps` 数组中**空闲槽位链表的表头下标**（`int`）。创建新自定义算子时直接从这里弹出一格；销毁时压回表头（见 [[ncclUserRedOp.freeNext]]）。',
        'userRedOps': '指向堆上 [[ncclUserRedOp]] 动态数组的指针，存放用户通过 `ncclRedOpCreatePreMulSum()` 创建的所有自定义归约算子（按 `op - ncclNumOps` 下标寻址）。',
        'reclaimSteps': '清理轮询节流计数器（`int`）。在 `groupLaunch()` 末尾（`src/group.cc:621`）每发射一次加 1，攒够 `GROUP_MAX_RECLAIM_STEPS`（`10` 次）才调用一次 `ncclCommPollCallbacks(comm, false)` 批量回收跨线程回调与对象池内存，然后归零，以此摊薄高频小任务的 CPU 轮询开销。',
        'callbackQueue': '多生产者-单消费者（MPSC）跨线程回调队列（[[ncclIntruQueueMpsc]]，节点类型 [[ncclCommCallback]]）。别的线程（如 Proxy 线程或 CUDA Graph User Object 销毁回调）可以线程安全地把“请主线程帮忙释放某某资源”的任务塞进来，主线程在 `ncclCommPollCallbacks()` 时统一消费。',
        'config': '内嵌的**生效配置单**（[[ncclConfig_v22800|ncclConfig_t]]），保存经过版本兼容解析、合法性校验以及环境变量覆盖（`envConfigOverride`）之后的最终通信器配置。',
        'initState': '记录通信器**初始化阶段的当前状态**（[[ncclResult_t]]，初始化中途为 `ncclInProgress` 或 `ncclInternalError`，完全成功后置为 `ncclSuccess`）。销毁清理时据此判断哪些资源已经建好需要同步清理（`src/init.cc:2221`）。',
        'finalizeCalled': '布尔标志：标记用户是否已经调用过 `ncclCommFinalize()`。用于防止重复 finalize（`src/init.cc:2276`），并在 `commReclaim()` 里判断销毁前是否需要代为补做同步收尾（`src/init.cc:2329`）。',
        'finalizeRankCnt': '同进程内通信器协同销毁计数（`int`，仅 `intraComm0` 组长上的有效，`src/init.cc:2314-2317`）。每个同进程 rank 进入 `commReclaim()` 时原子加 1，只有最后一个到达者（计数等于 `intraRanks`）才负责统一收尾并释放同进程共享的本地资源。',
        'groupJob': '指向当前关联的非阻塞 Group 总任务包（[[ncclGroupJob]] 指针，阻塞模式或空闲时为 `NULL`）。用于非阻塞 Group 的进度查询、收尾回收（`ncclGroupJobComplete`）以及多线程容错中止（`ncclGroupJobAbort`）。',
        'shareResources': '布尔标志：指示本通信器是否与父通信器或子通信器**共享了底层资源**（[[ncclSharedResources]]）。在 `src/init.cc:2582` 中结合 `revokedFlag`、`splitShare` / `shrinkShare` 计算；若为 `true`，初始化末尾不会过早 unlink 共享内存文件，以防后续子通信器无法复用（`src/init.cc:1399`）。',

        # ⑯ 外部插件（Tuner / Profiler）与 Copy Engine 集合通信
        'tunerPluginLoaded': '整型标志（0/1）：本通信器是否实际加载并持有了一个外部 **Tuner（调优）插件**引用（`src/plugin/tuner.cc:91,104`），销毁时据此决定是否递减全局插件引用计数并卸载动态库。',
        'tuner': '指向外部**调优插件函数表**（[[ncclTuner_v5_t|ncclTuner_t]] 指针；未加载插件时为 `NULL`）。如果加载了插件，每次集合通信调优时 NCCL 会询问 `tuner->getCollInfo()`，允许外部策略覆盖默认的算法、协议和通道数。',
        'tunerContext': '调优插件在 `tuner->init()` 时返回的不透明上下文指针（`void*`），每次查询调优结果和销毁插件时传回。',
        'profilerContext': '外部 **Profiler（性能剖析）插件**在 `ncclProfiler->init()` 时返回的不透明上下文指针（`void*`），用于标识本通信器的剖析会话。',
        'seqNumber': '长度 `NCCL_NUM_FUNCTIONS`（5）的 `uint64_t` 数组：分别记录五大核心集合通信（Broadcast、Reduce、AllGather、ReduceScatter、AllReduce）各自累计执行了第几次。供 Profiler 插件给事件编号，也供 RAS 诊断系统比对各 rank 的执行进度是否卡在某一次集合通信上（`src/ras/collectives.cc:676`）。',
        'profiler': '内嵌的 Proxy 侧性能剖析状态结构体（[[ncclProfilerProxy]]），用于在 Proxy 代理线程与主线程之间传递和记录网络/工作步剖析事件。',
        'ceColl': '内嵌的 **Copy Engine（CE，硬件 DMA 拷贝引擎）集合通信状态**（[[ncclCeColl]]）。在单机对称内存且开启 `NCCL_CTA_POLICY_ZERO` 等条件下，可以用 GPU 独立的拷贝引擎直接搬运数据而完全不占计算 SM。',
        'ceInitTaskQueue': '待执行的 CE 初始化任务队列（[[ncclIntruQueue]]，节点类型 [[ncclCeInitTask]]）。在 Group 结束时由 [[ncclGroupSymmetricJob]] 的后台线程消费并调用 `ncclCeInit()` 完成初始化（`src/group.cc:245`）。',

        # ⑰ 缓冲区注册缓存、高速互联能力、对称内存运行时与尾部魔数
        'regCache': '内嵌的**用户缓冲区注册缓存**（[[ncclRegCache]]），以按起始地址升序排列的槽位数组保存所有通过 `ncclCommRegister()` 或 CUDA Graph 备案过的显存区域（[[ncclReg]]），实现零拷贝通信并避免重复注册。',
        'isAllNvlink': '整型标志（0/1）：由 `ncclTopoPathAllNVLink()`（`src/init.cc:1208`）探测，标记本通信器内机内 GPU 之间是否**全部经由 NVLink 直连**（没有降级走 PCIe/CPU 的慢链路）。',
        'isAllDirectP2p': '布尔标志：在**考虑环境变量 [[env:NCCL_P2P_LEVEL]] 限制的前提下**，本机所有本地 rank 之间是否都能走直接 P2P 访问（`src/init.cc:1253`）。在 `src/register/coll_reg.cc:201,321,378` 中用来判断能否启用基于直接 P2P 的集合缓冲注册优化。',
        'isAllCudaP2p': '布尔标志：仅按**CUDA 原生硬件能力**（不受 `NCCL_P2P_LEVEL` 限制）判断，本机所有本地 rank 之间是否彼此支持 CUDA P2P 访问（`src/init.cc:1253`）。是判定能否开启 `symmetricSupport` 的必要条件之一（`src/init.cc:1376`）。',
        'symmetricSupport': '整型标志（0/1）：本通信器是否支持**对称内存（Symmetric Memory）与 Device API 窗口**。在 `src/init.cc:1376` 由 `comm->isAllCudaP2p && ncclParamWinEnable() && ncclCuMemEnable()` 共同决定。',
        'useNetPXN': '布尔标志：跨机网络传输是否启用了 **PXN（PCIe × NVLink）转发**——当本 GPU 离目标网卡较远（跨 CPU 槽位），先通过高速 NVLink 把数据转给同机离该网卡最近的“代理 GPU”，再由它发网卡（`src/transport/net.cc:304` 发现 `proxyRank != myInfo->rank` 时置 `true`）。注意启用 PXN 后部分直连网络注册优化会关闭（`src/register/coll_reg.cc:335`）。',
        'useGdr': '布尔标志：本通信器的跨机网络传输是否全部启用了 **GPUDirect RDMA（GDR，网卡直接读写 GPU 显存，绕过主机内存）**。只要任意一条主网络通道无法走 GDR 就会在 `src/transport/net.cc:303,346` 将其置 `0`；集合通信零拷贝网络注册要求 `useGdr == true`（`src/register/coll_reg.cc:335`）。',
        'splitCount': '整型计数器：记录本通信器迄今为止已经执行过多少次 `ncclCommSplit()`（`src/init.cc:2621` 每次拆分先 `++comm->splitCount` 传入 [[ncclCommInitRankAsyncJob.splitCount]]），用来参与哈希计算，保证每次拆出的子通信器拥有独一无二的 `commHash`。',
        'devrState': '内嵌的**设备端对称内存运行时状态**（[[ncclDevrState]]），管理对称窗口的大虚拟地址空间（`bigSpace`）、本地对称团队（LSA team）、窗口查找表、[[ncclShadowPool]] 以及待处理的注册队列。',
        'symkState': '内嵌的**对称内核（Symmetric Kernels）状态**（[[ncclSymkState]]），建立在 `devrState` 之上，管理对称内存集合通信（如 LSA/Multimem AllReduce、AllGather）的设备侧通信句柄与运行状态。',
        'endMagic': '结构体尾部防伪魔数（`uint64_t`），初始化时固定写入 `NCCL_MAGIC`（`src/init.cc:1996`），必须是 `ncclComm` 最后一个成员。与 `startMagic` 首尾呼应，用来快速揪出结构体溢出踩内存的问题。',
    },
)

N[534] = dict(
    expect='ncclComm::P2pSchedulePair',
    zh='P2P 轮次收发配对项',
    brief='定义在 `ncclComm` 内部的轻量结构体：`comm->p2pSchedule[round]` 的每一项，写明“第 `round` 轮我发给谁、同时从谁收”。',
    what=(
        '在做全对全 P2P 通信（例如 `AlltoAll` 或成组的 `ncclSend`/`ncclRecv`）时，如果 64 张卡全都按 `0, 1, 2, ...` 的自然顺序发数据，'
        '第一轮大家会同时朝 rank 0 狂发，造成严重的网络 Incast（多打一拥塞）甚至死锁。\n\n'
        '因此在通信器初始化时，`computeP2pSchedule()`（`src/init.cc:765-830`）会为每个 rank 预先算好一张长度为 `nRanks` 的调度表 `comm->p2pSchedule[]`，'
        '采用“节点分组 + 二次排列公式 `(x*x + x)/2 mod N`”为每一轮 `round` 分配一对互不冲突的发送目标 `sendRank` 和接收来源 `recvRank`：\n'
        '- 当 rank A 在第 `round` 轮的 `sendRank == B` 时，rank B 在同一轮的 `recvRank` 恰好等于 `A`；\n'
        '- 每一轮里，每张卡最多只向 1 个目标发、只从 1 个来源收，把跨节点流量均匀铺开。\n\n'
        '在任务入队（`src/enqueue.cc:2421`）和生成 P2P 内核计划（`src/enqueue.cc:1062`）时，NCCL 都按这张表的 `round` 顺序遍历 `sendRank` 和 `recvRank`。'
    ),
    life='作为 `ncclComm` 内部的嵌套类型定义在 `src/include/comm.h:615`；数组 `comm->p2pSchedule` 在 `initTransportsRank()`（`src/init.cc:1265`）从 `comm->memPermanent` 分配并由 `computeP2pSchedule()` 填满，随通信器销毁一起释放。',
    example='4 张卡（0~3）组成的简单环式配对里，rank 1 的 `p2pSchedule` 可能是：第 0 轮 `(sendRank=1, recvRank=1)`（发给自己），第 1 轮 `(sendRank=2, recvRank=0)`，第 2 轮 `(sendRank=3, recvRank=3)`，第 3 轮 `(sendRank=0, recvRank=2)`。',
    m={
        'sendRank': '本 rank 在当前调度轮次（`round`）中**应当发送数据的目标全局 rank 编号**（`int`，`0 ~ nRanks - 1`）。在 `src/init.cc:821` 由 `nodeRanks[sendNode].localRankToRank[sendLocal]` 算出。',
        'recvRank': '本 rank 在当前调度轮次（`round`）中**应当接收数据的源全局 rank 编号**（`int`，`0 ~ nRanks - 1`）。在 `src/init.cc:822` 由 `nodeRanks[recvNode].localRankToRank[recvLocal]` 算出，与对端的 `sendRank` 严格对称配对。',
    },
)

# ==============================================================================
# C14: src/include/allocator.h, src/allocator.cc, src/include/register.h (9 types, 49 keys)
# ==============================================================================

N[469] = dict(
    expect='ncclSpace',
    zh='带外连续区间分配器',
    key=True,
    brief='专门用来在一片“非负整数偏移区间 `[0, limit)`”里按对齐要求分配/释放连续子段的轻量分配器。',
    what=(
        '普通内存分配器（如 `malloc`）通常会把“这块内存多大、下一块空闲区在哪”的管理元数据直接塞在空闲内存块头部。'
        '但 NCCL 在管理**对称内存的大虚拟地址空间**（[[ncclDevrState.bigSpace]]，例如 128 GB 的逻辑虚拟偏移）时，这些虚拟地址背后还没有绑定物理显存，根本不能往里面写管理数据！\n\n'
        '于是 `src/allocator.cc:141-249` 实现了这个极其精巧的**带外（out-of-band）区间分配器** `ncclSpace`：'
        '它只在 CPU 堆上维护一个严格升序的“切点（boundary cut）”数组 `cuts[0..count-1]`，每个切点代表区间在“已占（full）”和“空闲（empty）”之间切换的位置。\n\n'
        '**看懂 `cuts[]` 的核心秘诀：** 最后一个切点 `cuts[count-1]` 之后一直到 `limit` 永远是空闲的；因此只需看 **`count` 的奇偶性**就能知道区间交替规律：\n'
        '- `count` 为**偶数**（0, 2, 4...）：`[0, cuts[0])` 空、`[cuts[0], cuts[1])` 占、`[cuts[1], cuts[2])` 空……\n'
        '- `count` 为**奇数**（1, 3, 5...）：`[0, cuts[0])` 占、`[cuts[0], cuts[1])` 空、`[cuts[1], cuts[2])` 占……\n\n'
        '分配时 `ncclSpaceAlloc()` 找第一段放得下（且满足 `align` 对齐）的空闲段切一块；释放时 `ncclSpaceFree()` 插入反向切点，相邻重复切点自动成对抵消合并（`insertSegment()`，`src/allocator.cc:166-192`），天然零外部碎片！'
    ),
    life='通过 `ncclSpaceConstruct()` 清零初始化，每次注册/注销对称窗口时调用 `ncclSpaceAlloc()` / `ncclSpaceFree()`，销毁时通过 `ncclSpaceDestruct()` 释放 `cuts` 数组（典型宿主为 [[ncclDevrState.bigSpace]]）。',
    analogy='就像在一条长长的空白停车带（`0 ~ 128G`）外面的本子上记车位：不在地上画线，只在本子上按顺序记下“几米处有车头、几米处有车尾”（`cuts[]`）。两辆车紧挨着停一起时，中间重合的刻度自动擦掉合成一整段；中间开走一辆车就多记两个新刻度。',
    example=(
        '初始为空：`count = 0, cuts = []`。\n'
        '- 分配 `[0, 100)`：`count = 1, cuts = [100]`（奇数 → `[0, 100)` 占，`[100, limit)` 空）。\n'
        '- 再分配 `[100, 250)`：紧挨着直接扩尾 → `count = 1, cuts = [250]`。\n'
        '- 释放中间 `[50, 150)`：插入 `(50, 150)` → `count = 3, cuts = [50, 150, 250]`（`[0, 50)` 占、`[50, 150)` 空、`[150, 250)` 占）。\n'
        '- 再释放 `[0, 50)`：前导 `0` 和成对的 `50` 自动消掉 → `count = 2, cuts = [150, 250]`（偶数 → `[0, 150)` 空、`[150, 250)` 占）。'
    ),
    m={
        'count': '当前 `cuts` 数组中有效切点的个数（`int`）。除了表示长度，它的**奇偶性（`count % 2`）还决定第一个区段 `[0, cuts[0])` 是“已占（奇数）”还是“空闲（偶数）”**（`src/allocator.cc:201,229`）。空空间时 `count == 0`。',
        'capacity': '`cuts` 动态数组当前已分配的元素容量（`int`）。首次插入切点时初始化为 `16`，后续放不下（`count + 2 > capacity`）时成倍扩容（`src/allocator.cc:151-154`）。',
        'cuts': '指向堆上分配的严格升序 `int64_t` 切点数组（单位由调用方决定，在对称内存窗口管理中是字节偏移）。任意相邻两个切点界定一段连续的“已占”或“空闲”区间；`ncclSpaceDestruct()` 时 `free(cuts)`。',
    },
)

N[470] = dict(
    expect='ncclShadowPool',
    zh='GPU/CPU 影子对象内存池',
    key=True,
    brief='同时在 GPU 显存和 CPU 内存里成对分配对象，并用哈希表维护“GPU 地址 → CPU 影子地址”快速反查的内存池。',
    what=(
        '在对称内存运行时（[[ncclDevrState]]）中，很多控制对象（比如设备窗口描述 `ncclWindow_vidmem`、设备通信器表）需要放在 **GPU 显存**里让 kernel 直接读，'
        '同时 CPU 侧在运行期间也经常需要读取或修改它们的内容——如果每次 CPU 都要 `cudaMemcpy` 回拷显存不仅极慢，在 CUDA Graph 捕获或异步流里还不安全。\n\n'
        '`ncclShadowPool`（实现在 `src/allocator.cc:267-466`）优雅地解决了这个问题：\n'
        '- 调用 `ncclShadowPoolAlloc(pool, size, &devObj, &hostObj, stream)` 时，它一次性为你分配好 GPU 显存里的 `devObj`（经由内置 `cudaMemPool_t` 流有序分配并异步清零）和 CPU 内存里的影子副本 `hostObj`（紧贴在 [[ncclShadowObject]] 结构体后面）；\n'
        '- 对于小对象（`64 KB / size >= 3`，即不超过约 21 KB），按大小向上取整归类，通过 [[ncclShadowPage]] 页池（每页最多 64 个对象、最大 64 KB）切槽分配，避免频繁调用 `cudaMallocFromPoolAsync`；大对象则直接向 `memPool` 申请；\n'
        '- 所有活跃对象都挂在开放链地址哈希表 `table[]` 里，之后只要拿着 GPU 指针 `devObj` 调 `ncclShadowPoolToHost()`，就能在 `O(1)` 平均时间内查出它的 CPU 影子 `hostObj`。'
    ),
    life='由 `ncclShadowPoolConstruct()` 初始化（如 [[ncclDevrState.shadows]]）；首次 `ncclShadowPoolAlloc()` 时才懒创建 `cudaMemPool_t` 和初始 16 桶哈希表；通过 `ncclShadowPoolFree()` 归还单个对象；最后由 `ncclShadowPoolDestruct()` 异步释放所有未归还的显存页/大对象并销毁 `memPool`。',
    analogy='就像公司给每位外出驻场员工（GPU 上的 `devObj`）都在总部建了一份同步档案（CPU 上的 `hostObj`），并在前台放了一本按工号检索的索引簿（哈希表 `table`）。小额工位整层打包租用（[[ncclShadowPage]]），超大办公室单独签租约（直接走 `memPool`）。',
    m={
        'count': '当前内存池中**尚未释放的活跃影子对象总数**（`int`）。每次 `Alloc` 加 1、`Free` 减 1；当 `count + 1` 超过 `2 * (2^hbits)`（平均每桶超过 2 个元素）时触发哈希表翻倍扩容（`src/allocator.cc:353`）。',
        'hbits': '哈希表桶数量的对数位数（`int`，桶数等于 `2^hbits`）。初始未启用时为 `0`（作为是否已懒初始化 `memPool` 和 `table` 的标志，`src/allocator.cc:275,339`）；首次分配时设为 `4`（16 个桶），随后每次扩容加 1。',
        'table': '指向哈希表桶数组的指针（`struct ncclShadowObject**`，长度 `2^hbits`）。每个桶是一条 [[ncclShadowObject]] 单向链表，按 `hashBucket(hbits, devObj)`（黄金比例乘法散列，`src/allocator.cc:315-320`）把 GPU 地址映射到对应的元数据节点。',
        'memPool': '本影子池独占的 **CUDA 异步内存池**（`cudaMemPool_t`，位于当前 GPU 设备上，属性为 `cudaMemAllocationTypePinned`、`src/allocator.cc:340-345`）。所有小对象页的 GPU 显存块以及大对象的显存都从这里经 `cudaMallocFromPoolAsync` 分配。',
        'pages': '指向**还有空闲槽位的小对象页（[[ncclShadowPage]]）链表表头**。注意：一旦某页 64 个槽位全部分配完（`freeMask == 0`），它会被暂时从 `pages` 链表里摘下以加速查找（`src/allocator.cc:393`）；等以后该页上有对象被释放时再重新插回链表头（`src/allocator.cc:434-436`）。',
    },
)

N[237] = dict(
    expect='ncclShadowPage',
    zh='影子池小对象显存页',
    brief='定义在 `src/allocator.cc` 内部的页描述符：一块连续的 GPU 显存块，切成最多 64 个等长小槽位供 [[ncclShadowPool]] 复用。',
    what=(
        '直接为每个几十字节的设备端小结构体调用一次 `cudaMallocFromPoolAsync()` 会产生较大的驱动开销和显存对齐浪费。\n\n'
        '`ncclShadowPage` 是典型的 **Slab（对象页）分配器**设计：当请求的对象大小满足 `64 KB / size >= 3` 时，'
        '`ncclShadowPoolAlloc()`（`src/allocator.cc:373-397`）会先把 `size` 向上对齐成若干档标准尺寸 `pageObjSize`，'
        '一次性从 `pool->memPool` 申请一块 `pageSize = min(64 KB, 64 * pageObjSize)` 的连续 GPU 显存（`devObjs`），'
        '并用一个 64 位无符号整数位图 `freeMask` 追踪每个槽位的空闲状态——分配只需 `popFirstOneBit(&freeMask)` 找第一个为 1 的位，释放只需把对应位或回 `1`，全部在 CPU 上几条指令完成。'
    ),
    life='仅在 `src/allocator.cc` 内部使用：当 `pool->pages` 链表里找不到同尺寸且有空位的页时 `malloc` 新建；满页后临时脱离链表，有槽位释放时重新挂回；最终在 `ncclShadowPoolDestruct()`（`src/allocator.cc:301-306`）中统一 `cudaFreeAsync(page->devObjs)` 并 `free(page)`。',
    m={
        'next': '指向 [[ncclShadowPool.pages]] 链表中下一个有空位的 [[ncclShadowPage]] 的指针（满页时不在该链表中）。',
        'objSize': '本页中**每个槽位对象的对齐字节大小**（`int`，由 `size` 按最高位精度分档向上取整得到，`src/allocator.cc:374-375`）。第 `slot` 个对象的 GPU 显存地址就是 `(char*)devObjs + slot * objSize`。',
        'freeMask': '64 位空闲槽位位图（`uint64_t`）：**第 `k` 位为 `1` 表示第 `k` 个槽位空闲，`0` 表示已分配**。新建页时低 `pageSize / pageObjSize` 位全置 `1`；分配时用 `popFirstOneBit()` 取出最低的 `1` 位并清零；全为 `0` 表示整页已满。',
        'devObjs': '指向本页在 **GPU 显存**中一次性申请的连续内存块基地址（`void*`，从 `pool->memPool` 经 `cudaMallocFromPoolAsync` 分配并清零，`src/allocator.cc:386-387`）。',
    },
)

N[238] = dict(
    expect='ncclShadowObject',
    zh='影子对象映射节点',
    brief='定义在 `src/allocator.cc` 内部的哈希表节点，把一个 GPU 对象地址、其 CPU 影子内存以及所属显存页绑定在一起。',
    what=(
        '每通过 `ncclShadowPoolAlloc()` 分配一个对象，CPU 堆上就会创建一个 `ncclShadowObject` 作为它在 [[ncclShadowPool.table]] 哈希表中的登记节点。\n\n'
        '源码里用了一个很省内存的**柔性尾随布局**技巧（`src/allocator.cc:404-409`）：'
        '`malloc(sizeof(ncclShadowObject) + alignof(max_align_t) - 1 + size)` 一次性把节点头和 CPU 影子对象本身申请在同一块连续堆内存里，`hostObj` 就指向紧跟在 `ncclShadowObject` 之后按最大对齐调整好的地址。'
        '因此释放时只需一次 `free(obj)` 就能同时释放哈希节点和 CPU 影子数据！'
    ),
    life='在 `ncclShadowPoolAlloc()`（`src/allocator.cc:404`）中 `malloc` 创建并插入 `pool->table` 对应桶；在 `ncclShadowPoolFree()`（`src/allocator.cc:443`）或 `ncclShadowPoolDestruct()`（`src/allocator.cc:294`）中从哈希表摘除并 `free`。',
    m={
        'next': '指向同一哈希桶冲突链表中下一个 [[ncclShadowObject]] 节点的指针。',
        'devObj': '该对象在 **GPU 显存中的地址**（`void*`），同时也是哈希表 `pool->table` 的查找键（Key）。`ncclShadowPoolToHost()` 和 `ncclShadowPoolFree()` 都拿它比对定位节点。',
        'hostObj': '该对象在 **CPU 主机内存中的影子副本地址**（`void*`），实际指向紧跟在本 `ncclShadowObject` 结构体末尾按 `alignof(max_align_t)` 对齐后的内联缓冲（`src/allocator.cc:409`），新建时已清零。',
        'page': '指向分配该 GPU 对象的所属小对象页 [[ncclShadowPage]]；如果该对象太大、没有走页池而是直接向 `pool->memPool` 单独申请的，则此指针为 **`NULL`**（释放时据此决定是把位图归还给 `page->freeMask`，还是直接调 `cudaFreeAsync(devObj)`，`src/allocator.cc:433-442`）。',
    },
)

N[1043] = dict(
    expect='匿名枚举@register.h:18',
    zh='缓冲注册状态位掩码',
    brief='保存在 [[ncclReg.state]] 中的按位标志，记录一块用户显存已经完成了哪些传输后端（NET / NVLS / CollNet / IPC）的零拷贝注册。',
    what=(
        '一块用户显存调用 `ncclCommRegister()` 时，并不会立刻向所有硬件做真实注册（因为此时还不知道这块显存以后会用来跑机内 NVLS、跨机 IB 还是 P2P），'
        '而是先在 [[ncclRegCache]] 里登记一条 [[ncclReg]] 记录（此时 `state = 0`）。\n\n'
        '等到这块缓冲真正参与某次通信时，对应的传输模块才会按需把它注册给网卡、NVLS 多播组、CollNet 或 CUDA IPC，并把本枚举里相应的二进制位**按位或**进 `reg->state`。\n'
        '以后再次通信看到对应位已经亮起就直接复用零拷贝句柄；等到 `ncclCommDeregister()` 或通信器销毁调用 `regCleanup()`（`src/register/register.cc:66-102`）时，再逐位检查 `reg->state`，哪位亮着就调用对应的注销函数清理干净。'
    ),
    life='各标志位分别在 `src/transport/net.cc`、`nvls.cc`、`coll_net.cc`、`p2p.cc` 注册缓冲时按位或写入 `reg->state`，在 `regCleanup()`（`src/register/register.cc:67-100`）注销时逐位读取。',
    m={
        'NET_REG_COMPLETE': '位掩码 `0x01`：**网络（NET）后端注册已完成**。表示已经通过网卡插件的 `regMr` / `regMrDmaBuf` 注册了内存区域（MR），对应句柄挂在 [[ncclReg.netHandleHead]] 链表上，注销时需逐个调用 `ncclNetDeregBuffer()`。',
        'NVLS_REG_COMPLETE': '位掩码 `0x02`：**NVLS（NVLink SHARP 多播）注册已完成**。表示这块显存已经绑定到 NVSwitch 多播地址空间（见 [[ncclReg.regAddr]]、`mcHandle`），注销时需调用 `ncclNvlsDeregBuffer()` 解绑。',
        'NVLS_REG_POSSIBLE': '位掩码 `0x04`：**经检测，这块显存满足 NVLS 多播注册条件**（例如通过 cuMem 分配且支持多播绑定，在 `src/transport/nvls.cc` 探测后置位），后续可以尝试完成 `NVLS_REG_COMPLETE`。',
        'NVLS_REG_NO_SUPPORT': '位掩码 `0x08`：**经检测，这块显存不支持 NVLS 注册**（例如普通 `cudaMalloc` 显存或未开启多播属性，没有 `NVLS_REG_POSSIBLE` 时置位），下次通信看到此位就直接跳过 NVLS 注册尝试，免得重复做无用探测。',
        'COLLNET_REG_COMPLETE': '位掩码 `0x10`：**CollNet（交换机内归约网络）注册已完成**。句柄保存在 [[ncclReg.collnetHandle]]，注销时需通过 [[ncclReg.collnetProxyconn]] 调用 `ncclCollnetDeregBuffer()`。',
        'IPC_REG_COMPLETE': '位掩码 `0x20`：**机内 CUDA IPC（或 cuMem 跨进程共享）注册已完成**。表示同机其他 rank 已把这块显存映射到了各自的地址空间，远端地址表存在 [[ncclReg.regIpcAddrs]] 和 [[ncclReg.ipcInfos]] 中，注销时需逐个对端解映射。',
    },
)

N[1044] = dict(
    expect='ncclPeerRegIpcAddr',
    zh='IPC 注册对端远端地址表',
    brief='保存一块用户显存完成机内 IPC 注册后，各个本地对端 GPU 能直接访问它的远端地址数组（同时存 CPU 和 GPU 两份拷贝）。',
    what=(
        '同机多张 GPU 之间做零拷贝 P2P 或集合通信时，rank A 把自己的一块用户显存通过 CUDA IPC / cuMem 句柄共享给同机的 rank B、C、D 后，'
        '在 rank A 眼里，这张表记录了对应每个本地对端显存映射出来的远端地址（Rmt = Remote），这样 GPU kernel 就能直接按对端索引拿到目标地址做跨卡读写，省去中间 FIFO 拷贝。\n\n'
        '由于 CPU 侧建计划时需要读这张表，GPU kernel 运行时也要直接读这张表，因此结构体成对保存了主机内存副本 `hostPeerRmtAddrs` 和设备显存副本 `devPeerRmtAddrs`。'
    ),
    life='内嵌于 [[ncclReg.regIpcAddrs]]。在 `src/transport/p2p.cc` 执行机内 IPC 缓冲注册时分配并填充；在 `regCleanup()`（`src/register/register.cc:98-99`）中分别用 `free(hostPeerRmtAddrs)` 和 `ncclCudaFree(devPeerRmtAddrs)` 释放。',
    m={
        'devPeerRmtAddrs': '指向 **GPU 显存**中 `uintptr_t` 地址数组的指针（`Rmt` = remote 远端）。供运行在 GPU 上的通信 kernel 直接读取各本地对端对应的 IPC 远端缓冲基地址，实现零拷贝跨卡读写。',
        'hostPeerRmtAddrs': '同一张远端地址表在 **CPU 主机内存**中的副本指针（`uintptr_t*`）。用于主机侧管理、更新以及同步拷贝到 `devPeerRmtAddrs`。',
    },
)

N[1045] = dict(
    expect='ncclRegNetHandles',
    zh='网络缓冲注册句柄链表节点',
    brief='记录“这块用户显存向某一条 Proxy 网络连接注册后拿到的网络内存句柄（MR handle）”，多条连接串成单向链表。',
    what=(
        '一台服务器往往插有多张 InfiniBand/RoCE 网卡（或走不同 Proxy 连接），同一块用户显存可能需要分别向不同的网卡/Proxy 连接各注册一次内存区域（Memory Region，MR），每次注册都会拿回一个不同的插件句柄 `handle`。\n\n'
        '因此 [[ncclReg.netHandleHead]] 不只存单个指针，而是用 `ncclRegNetHandles` 把所有已注册过的 `(proxyConn, handle)` 对串成一条单向链表：'
        '发送数据时按 `proxyConn` 查出对应句柄交给网卡；注销缓冲时 `regCleanup()`（`src/register/register.cc:68-77`）沿链表把每个句柄逐个通知对应 Proxy 注销并释放节点。'
    ),
    life='在 `src/transport/net.cc` 完成一次网络缓冲注册（`ncclNetRegBuffer`）后 `ncclCalloc` 创建并挂到 `reg->netHandleHead`；在 `regCleanup()`（`src/register/register.cc:70-77`）中遍历注销后 `free`。',
    m={
        'handle': '网络插件（如 IB `ibv_mr*` 封装）返回的**内存注册句柄**（`void*`）。发起跨机零拷贝 RDMA 收发时把它传给网络插件，网卡硬件就能直接按该句柄读写这块 GPU 显存。',
        'proxyConn': '指向完成本次注册的那条 **Proxy 连接**（[[ncclProxyConnector]] 指针）。因为实际调用网卡 `regMr`/`deregMr` 的是对应 Proxy 线程，注销时必须原路通过同一条 `proxyConn` 发送注销 RPC（`ncclNetDeregBuffer(comm, netHandle->proxyConn, netHandle->handle)`，`src/register/register.cc:71`）。',
        'next': '指向链表中下一个 [[ncclRegNetHandles]] 节点的指针（一块显存注册到多个不同网卡/Proxy 连接时会有多个节点）。',
    },
)

N[1046] = dict(
    expect='ncclReg',
    zh='单块已注册用户缓冲区记录',
    key=True,
    brief='保存一块经过 `ncclCommRegister()` 或 CUDA Graph 备案的用户显存区间及其在 NET / NVLS / CollNet / IPC 各后端的零拷贝注册句柄。',
    what=(
        '当你调用 `ncclCommRegister(comm, buff, size, &handle)` 时，返回的那个不透明 `handle` 其实就是指向一个 `ncclReg` 的指针（`src/register/register.cc:51`）。\n\n'
        '它记录了一块按系统页对齐的地址区间 `[begAddr, endAddr)` 的完整档案：\n'
        '- **公共区**：页对齐起止地址、用户手动注册和 CUDA Graph 自动注册两套独立引用计数（两者都归零才真正注销）、当前已完成的后端注册位图 `state`。\n'
        '- **多后端专属区**：同一块显存可以同时服务于不同算法和传输方式，因此结构体按后端分成 5 组字段——**NET 网卡**（`netHandleHead`）、**NVLS 多播**（`regAddr`/`regUCSize`/`regMCSize`/`dev`/`mcHandle`/`caddrs`）、**CollNet**（`collnetHandle`/`collnetProxyconn`）、**GIN 预留**（`ginMhandles`/`ginHandles`）和 **机内 IPC**（`regIpcAddrs`/`ipcInfos`）。'
    ),
    life='由 `ncclRegister()`（`src/register/register.cc:44`）在首次登记该显存区间时 `ncclCalloc` 创建并按 `begAddr` 升序插入 `comm->regCache.slots`；若重复注册被完全包含的子区间则仅递增 `localRefs` 或 `graphRefs`；当 `commDeregister()` 把两个引用计数都减到 `0` 或通信器销毁调 `ncclRegCleanup()` 时，经 `regCleanup()` 逐后端注销并 `free`。',
    analogy='就像物流仓库里给大客户常备货架办的“多通道免检通行证”：证件正面写着货架位置（`begAddr`~`endAddr`）和几份合同在用（`localRefs`/`graphRefs`）；背面盖着不同快递通道的备案章（`state`）以及各自专属的条形码（网卡 MR、NVLS 多播句柄、IPC 远端地址表）。货架不再使用时，凭这张证把盖过的所有章逐一销户。',
    sections={
        'begAddr': '① 公共属性（页对齐地址区间、引用计数与状态位）',
        'netHandleHead': '② 跨机网络（NET）注册句柄',
        'regAddr': '③ NVLS（NVLink SHARP 多播）注册信息',
        'collnetHandle': '④ CollNet 与 GIN 注册信息',
        'regIpcAddrs': '⑤ 机内 CUDA IPC 远端共享信息',
    },
    m={
        'begAddr': '缓冲区的**起始虚拟地址**（`uintptr_t`），在 `ncclRegister()`（`src/register/register.cc:31`）中按系统页大小向下对齐：`data & -pageSize`。也是 `ncclRegCache.slots[]` 排序的键值。',
        'endAddr': '缓冲区的**结束虚拟地址**（开区间右边界，`uintptr_t`），按系统页大小向上对齐：`((uintptr_t)data + size + pageSize - 1) & -pageSize`（`src/register/register.cc:32`）。查找时只要请求区间被 `[begAddr, endAddr)` 完全包含即可命中复用。',
        'localRefs': '通过用户显式调用 `ncclCommRegister()` 累加的**本地引用计数**（`int`）。每次 `ncclCommRegister` 加 1、`ncclCommDeregister` 减 1；`ncclRegLocalIsValid()`（`src/register/register.cc:19`）靠它判断该缓冲是否属于用户主动注册的有效缓冲。',
        'graphRefs': '通过 **CUDA Graph 捕获期自动注册**（`ncclCommGraphRegister()`）累加的引用计数（`int`）。与 `localRefs` 分开计数，保证 Graph 销毁释放 `graphRefs` 时不会误伤用户手动注册的缓冲；只有 `localRefs == 0 && graphRefs == 0` 才会真正注销（`src/register/register.cc:154`）。',
        'state': '32 位无符号位掩码（取值见本文件 `register.h:18` 的缓冲注册状态位匿名枚举：`NET_REG_COMPLETE`、`NVLS_REG_COMPLETE`、`COLLNET_REG_COMPLETE`、`IPC_REG_COMPLETE` 等）：按位记录这块显存当前已完成哪些传输后端的注册或探测结果。',
        'netHandleHead': '【NET 注册】指向 [[ncclRegNetHandles]] 单向链表头：保存本缓冲区向各个网卡/Proxy 连接注册得到的全部网络 MR 句柄。',
        'regAddr': '【NVLS 注册】绑定到 NVLS 多播地址空间后的**映射基地址**（CUDA Driver API 的 `CUdeviceptr`）；注销后在 `src/register/register.cc:83` 重置为 `NULL`。',
        'regUCSize': '【NVLS 注册】所映射显存的**单播（Unicast，UC）区域字节大小**（`size_t`），注销时传给 `ncclNvlsDeregBuffer()`（`src/register/register.cc:80`）。',
        'regMCSize': '【NVLS 注册】所绑定**多播（Multicast，MC）对象区域的字节大小**（`size_t`），通常按多播粒度对齐，注销时传给 `ncclNvlsDeregBuffer()`。',
        'dev': '【NVLS 注册】该缓冲所在的 **CUDA 设备号**（`int`），注销 NVLS 绑定时传给 `ncclNvlsDeregBuffer()`。',
        'mcHandle': '【NVLS 注册】CUDA Driver API 创建的**多播内存对象句柄**（`CUmemGenericAllocationHandle`），代表 NVSwitch 上的硬件多播组映射，注销时需据此解绑并释放。',
        'caddrs': '【NVLS 注册】长度 `NCCL_MAX_LOCAL_RANKS`（72）的 `uintptr_t` 数组：保存**本机各个本地 rank 参与此次 NVLS 集合注册时的缓冲区基地址**。源码注释说明它用于校验机内所有 rank 传入的 NVLS 注册缓冲是否匹配一致（避免某次集合调用里有的 rank 换了缓冲地址却误复用旧多播映射）。',
        'collnetHandle': '【CollNet 注册】CollNet 网络插件注册该用户缓冲后返回的句柄（`void*`），注销时传给 `ncclCollnetDeregBuffer()`（`src/register/register.cc:86`）。',
        'ginMhandles': '【GIN 预留】声明在 `src/include/register.h:55` 的 GIN 内存句柄二级指针（`void**`）。经核实 NCCL 2.28.9 源码，GIN 窗口内存注册实际走 [[ncclDevrMemory]] / [[ncclDevrWindow]] 路径（`src/dev_runtime.cc`），此字段在 2.28.9 中尚未被引用。',
        'ginHandles': '【GIN 预留】声明在 `src/include/register.h:56` 的 GIN 句柄二级指针（`void**`）。同 `ginMhandles`，在 NCCL 2.28.9 源码中尚未被引用。',
        'collnetProxyconn': '【CollNet 注册】指向执行 CollNet 缓冲注册所用的 Proxy 连接（[[ncclProxyConnector]] 指针），注销时通过它发 RPC 给 Proxy 释放 `collnetHandle`（`src/register/register.cc:86`）。',
        'regIpcAddrs': '【IPC 注册】内嵌的 [[ncclPeerRegIpcAddr]] 结构体，保存同机各本地对端看到的本缓冲远端地址表（CPU 和 GPU 各一份）。',
        'ipcInfos': '【IPC 注册】长度 `NCCL_MAX_LOCAL_RANKS`（72）的指针数组（元素类型 [[ncclIpcRegInfo]]）：下标对应本机本地 rank，记录与该对端建立的 CUDA IPC / cuMem 导入句柄与基地址；注销时在 `src/register/register.cc:91-97` 逐项调用 `ncclIpcDeregBuffer()` 并 `free`。',
    },
)

N[1047] = dict(
    expect='ncclRegCache',
    zh='用户缓冲区注册缓存表',
    key=True,
    brief='挂在 `comm->regCache` 上的有序指针数组，集中管理一个通信器里所有已注册的用户显存（[[ncclReg]]），避免重复注册。',
    what=(
        '同一个大模型训练循环里，权重和梯度张量往往成千上万次反复传入 `ncclAllReduce` / `ncclAllGather`。'
        '每次都重新向网卡做 RDMA MR 注册或做 CUDA IPC 映射会非常慢；`ncclRegCache` 就是通信器自带的“已注册缓冲登记簿”。\n\n'
        '它内部用一根动态数组 `slots[]` 按 `begAddr` **严格升序**存放所有活跃的 [[ncclReg]] 指针：\n'
        '- **注册时**（`ncclRegister()`，`src/register/register.cc:37-60`）：先把 `[data, data+size)` 按 `pageSize` 对齐成 `[begAddr, endAddr)`，再顺序扫描 `slots[]`：'
        '如果遇到某条现有记录**完全包含**这个新区间（`slot->begAddr ≤ begAddr` 且 `slot->endAddr ≥ endAddr`），直接给它的引用计数加 1 并返回复用；'
        '否则在第一个 `begAddr` 更大的位置用 `memmove` 挪出空位插入新 [[ncclReg]]（注意不做部分重叠的合并）。\n'
        '- **查找时**（`ncclRegFind()`）：利用有序性快速定位包含某用户指针的已注册条目。\n'
        '- **销毁时**（`ncclRegCleanup()`，`src/register/register.cc:104-114`）：逐条注销所有残留缓冲并释放 `slots`。'
    ),
    life='内嵌于 [[ncclComm.regCache]]。在 `commAlloc()`（`src/init.cc:483`）中把 `pageSize` 初始化为系统页大小 `sysconf(_SC_PAGESIZE)`（其余清零）；首次调用 `ncclCommRegister()` 或 `ncclCommGraphRegister()` 时分配 32 槽起步的 `slots` 数组；在 `commFree()` 调用 `ncclRegCleanup()` 时释放。',
    m={
        'slots': '指向堆上 `struct ncclReg*` 指针数组的指针：按每条记录的 [[ncclReg.begAddr]] 升序排列，存放本通信器当前所有活跃的注册缓冲区记录。',
        'capacity': '`slots` 数组当前已分配的总容量（`int`）。初次扩容时分配 `32` 个槽位，之后每次装满（`population == capacity`）按 2 倍翻番（`src/register/register.cc:40`）。',
        'population': '`slots` 数组中**当前实际存放的有效 [[ncclReg]] 条目数**（`int`）。插入新记录时加 1，某条记录引用计数归零被注销移除时减 1（`src/register/register.cc:50,158`）。',
        'pageSize': '操作系统内存页大小（`uintptr_t`，单位：字节，常见如 `4096` 或 `65536`），在 `src/init.cc:483` 通过 `sysconf(_SC_PAGESIZE)` 获取。用于把所有用户传入的缓冲地址区间对齐到整页边界。',
    },
)
