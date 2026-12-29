# -*- coding: utf-8 -*-
"""b09_proxy：第 10 章（后台 Proxy 代理线程与 UDS 服务，29 个类型、289 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/proxy.h、src/proxy.cc、src/enqueue.cc、
src/transport/net.cc、src/transport/coll_net.cc、src/transport/p2p.cc、
src/transport/shm.cc、src/transport/profiler.cc、src/plugin/profiler.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C10': (
        '如果说第 5 章（GPU 侧）和第 9 章（传输层）分别是“车间里的工人”和“不同型号的卡车”，'
        '那么这一章的 **Proxy（后台代理线程子系统，共 29 个类型）** 就是站在 GPU 身后的**全自动后台物流调度中心**！\n\n'
        '初学者常问：**“既然 GPU kernel 自己在高速跑，为什么还需要 CPU 后台线程帮忙？”** 答案非常直白：'
        'GPU 擅长算术和直接读写显存/NVLink，但 **GPU 不能自己调用操作系统的 RDMA/InfiniBand 驱动发网包、不能自己给另一进程传递 Linux 文件描述符（fd），也无法在需要 Copy Engine 异步拷贝时替主机调 `cudaMemcpyAsync`**。'
        '于是 NCCL 为每张 GPU（或其共享代理域）配了一个由 [[ncclProxyState]] 统领的 **3 线程后台引擎**，与第 9 章 [[ncclTransportComm]] 中的 7 个 `proxy*` 回调无缝对接：\n\n'
        '1. **主线一：控制面服务线程（`ncclProxyService`）与异步 RPC 状态机**\n'
        '   - 主线程建连或注册用户内存时，并不是直接调网卡驱动，而是把请求通过本机 TCP Socket 发给 [[ncclProxyState.listenSock]]。\n'
        '   - 服务端用 [[ncclProxyConnectionPool]] 批量管理 [[ncclProxyConnection]]（经历 [[proxyConnectState]] 5 个连接状态），用 [[ncclProxyLocalPeer]] 跟踪每个来访的本机 rank，并把每条请求封装成 [[ncclProxyAsyncOp]]，按 [[ncclProxyMsgType]] 分发去调用第 9 章的 `proxySetup` / `proxyConnect` / `proxySharedInit` / `proxyRegister` / `proxyDeregister`。\n'
        '   - 请求完成后，Proxy 回发 [[ncclProxyRpcResponseHeader]]（带 `opId` 与返回码），调用端从 [[ncclExpectedProxyResponse]] 等待链表中精准匹配认领；退出时则通过匿名退出状态枚举（`PROXY_RUNNING` / `PROXY_STOP` / `PROXY_ABORT`）确保所有对端安全断开再释放资源。\n'
        '2. **主线二：UDS 文件描述符传递线程（`ncclProxyServiceUDS`）**\n'
        '   - 当启用现代 `cuMem` 显存共享（[[env:NCCL_CUMEM_ENABLE]]）且两张 GPU 位于同机不同进程时，仅靠普通 TCP Socket 无法跨进程传递操作系统级的文件描述符（fd）。\n'
        '   - 于是 Proxy 专门启动 `threadUDS`，监听 Unix Domain Socket（[[ncclProxyState.ipcSock]]），使用 [[ncclIpcHdr]] 报文处理 `ncclProxyMsgGetFd` 与 `ncclProxyMsgQueryFd`，通过内核 `SCM_RIGHTS` 把可共享显存 fd 安全转交给对端进程。\n'
        '3. **主线三：数据面进度推进线程（`ncclProxyProgress`）与共享内存无锁/低锁投递管道**\n'
        '   - 第 4 章的 [[ncclKernelPlanner]] / [[ncclKernelPlan]] 在把任务发射到 GPU 的同时，也会把需要网卡/CE/Profiler 协作的步骤打成一张张 **“代理工单” [[ncclProxyOp]]**（标明 [[ncclPattern_t]] 通信模式、步数 `nsteps`、零拷贝注册句柄和 [[ncclProxyOpSpecifics]]），按 [[ncclProxyOps]] 批量写入 `/dev/shm/nccl-XXXXXX` 共享内存环形池 [[ncclProxyOpsPool]]。\n'
        '   - 进度线程（状态集中在 [[ncclProxyProgressState]]）醒来后，从池里取出 [[ncclProxyOp]]，按连接聚合转换成运行时结构 **[[ncclProxyArgs]]**（从块状池 [[ncclProxyPool]] 分配）及其子任务槽 **[[ncclProxySubArgs]]**（附带剖析器句柄 [[ncclProxyEventHandle]]），挂入 `active` 活跃链表。\n'
        '   - 主循环持续轮询调用每个活跃任务的 `args->progress(proxyState, args)`（即第 9 章 `tcomm->proxyProgress`），推动 [[ncclProxyOpState]] 从 `Ready` 进入 `Progress` 直到全部 `nsubs` 完成归 `None`；同时维护多进程/多通道共享的 [[ncclProxyPeer]] / [[ncclProxySharedP2p]] 与共享网卡通信 [[ncclSharedNetComms]]。\n\n'
        '**建议阅读顺序：** [[ncclProxyState]] → [[ncclProxyProgressState]] → [[ncclProxyConnection]] / [[proxyConnectState]] → [[ncclProxyOp]] / [[ncclPattern_t]] → [[ncclProxyArgs]] / [[ncclProxySubArgs]] / [[ncclProxyOpState]] → [[ncclProxyOpsPool]] / [[ncclProxyOps]] → [[ncclProxyMsgType]] / [[ncclProxyAsyncOp]] / [[ncclExpectedProxyResponse]] / [[ncclIpcHdr]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：Proxy 总控状态与三线程引擎（ncclProxyState / ncclProxyProgressState）
# ==============================================================================

N[1037] = dict(
    expect='ncclProxyState',
    zh='Proxy 代理总控状态',
    key=True,
    brief='每张 GPU（及共享同一顶层通信器的子通信器）唯一的 Proxy 代理总控结构体，统管控制线程、UDS 线程、进度线程与插件句柄。',
    what=(
        '`ncclProxyState` 是整个第 10 章的“总司令部”，挂在 [[ncclComm.proxyState]] 和共享资源 `comm->sharedRes->proxyState` 上。'
        '当用户调用 `ncclCommSplit()` 拆分出子通信器时，子通信器并不会另起一堆后台线程，而是通过 **`refCount` 引用计数** 共享父通信器的同一个 `ncclProxyState`，直到最后一个通信器销毁才真正回收线程与资源。\n\n'
        '它把 Proxy 所需的全部上下文集中到一起，分为 6 大块：\n'
        '1. **身份与硬件规模**：顶层 rank/localRank、绑定的 `cudaDev`、通道数与缓冲大小；\n'
        '2. **底层插件句柄**：网络插件 [[ncclNet_v11_t|ncclNet_t]]、在网归约插件 [[ncclCollNet_v11_t|ncclCollNet_t]]、GIN 状态 [[ncclGinState]] 及各自插件上下文；\n'
        '3. **两大服务线程**：监听本机 TCP 控制 RPC 的 `thread`（`ncclProxyService`）与监听 Unix Domain Socket 传 fd 的 `threadUDS`（`ncclProxyServiceUDS`）；\n'
        '4. **客户端侧连接与投递缓存**：主线程向同机其他 rank 的 Proxy 发控制请求用的 `peerSocks` / `peerAddresses`，以及向各 Proxy 投递数据工单用的 `proxyOps`（[[ncclProxyOps]] 数组）与 `expectedResponses` 等待队列；\n'
        '5. **数据面进度子系统**：内嵌完整的 [[ncclProxyProgressState]]（拥有第 3 条线程 `progressState.thread`）。'
    ),
    life='由 `ncclProxyInit()`（`src/proxy.cc:1838`）首次分配并置 `refCount = 1`；在 `ncclProxyCreate()`（`src/proxy.cc:1853`）填充通信器参数并拉起 `thread` 和 `threadUDS`；子通信器在 `init.cc:1256` 递增 `refCount` 复用；销毁时由 `ncclProxyStop()` → `ncclProxyDestroy()` 与 `commFree()`（`src/init.cc:254`）依次等待线程退出并在引用归零后释放。',
    analogy='就像一座物流园区的“园区总指挥楼”：楼里同时运转着三个部门——前台接单大厅（`thread`）、跨公司证件特批窗口（`threadUDS`）和 24 小时流水线装卸车间（`progressState.thread`），同一集团开的分公司（子通信器）都共享这座指挥楼。',
    sections={
        'refCount': '① 共享引用计数与本卡硬件配置',
        'ncclNet': '② 网络 / CollNet / GIN 插件句柄与退出标志',
        'thread': '③ 控制服务线程与 UDS 服务线程',
        'peerAddresses': '④ 客户端侧：连接本机其他 Proxy 与共享内存投递表',
        'progressState': '⑤ 数据面进度状态与外部插件上下文',
    },
    m={
        'refCount': '原子引用计数（`int`）。首次在 `ncclProxyInit()` 设为 `1`，每次 `ncclCommSplit` 共享该 `ncclProxyState` 时通过 `ncclAtomicRefCountIncrement` 加 1；`commFree()` 递减至 `0` 时才真正执行 `pthread_join` 和内存释放。',
        'tpRank': '顶层父通信器（top-parent）视角下本 GPU 的全局 rank 编号（`int`），在 `ncclProxyCreate()` 从 `comm->rank` 复制而来。之所以用顶层编号，是因为父子通信器共用同一个 Proxy。',
        'tpnRanks': '顶层父通信器的总 rank 数量（`int`，`comm->nRanks`），用于分配与全集群 rank 相关的表（如 `progressState.netComms`）。',
        'tpLocalnRanks': '顶层父通信器中位于**本物理节点**上的 GPU rank 总数（`int`，`comm->localRanks`），决定 `peerSocks`、`proxyOps`、`sharedDevMems` 和 `progressState.localPeers` 等同机数组的长度。',
        'cudaDev': '该 Proxy 绑定的本地 CUDA GPU 设备编号（`int`，`comm->cudaDev`）。三条 Proxy 线程启动后都会据此调用 `cudaSetDevice(cudaDev)` 或创建专属 CUDA 上下文。',
        'p2pnChannels': '用于点对点（Send/Recv）通信的通道数（`int`，复制自 `comm->p2pnChannels`），供 `net.cc` 在共享缓冲/P2P 建连时做通道索引计算。',
        'p2pChunkSize': '点对点传输的单步块大小（`int`，单位字节，复制自 `comm->p2pChunkSize`，受 [[env:NCCL_P2P_NET_CHUNKSIZE]] 等影响），决定 P2P 经网络发送时的缓冲切片大小。',
        'nChannels': '集合通信使用的通道数（`int`，复制自 `comm->nChannels`），在共享缓冲和通道级资源分配时使用。',
        'buffSizes': '长度为 `NCCL_NUM_PROTOCOLS`（3，对应 LL / LL128 / Simple 三种协议）的缓冲区字节数数组（`int[3]`），复制自 [[ncclComm.buffSizes]]，供 `net.cc`、`coll_net.cc`、`p2p.cc`、`shm.cc` 的 Proxy 侧分配收发缓冲。',
        'allocP2pNetLLBuffers': '布尔开关（`bool`，来自 [[env:NCCL_ALLOC_P2P_NET_LL_BUFFERS]]）。为 `true` 时，即便 P2P 走跨机网络也会为其分配低延迟 LL 协议缓冲区，以优化小消息点对点延迟。',
        'dmaBufSupport': '布尔标志（`bool`，来自 `comm->dmaBufSupport`，受 [[env:NCCL_DMABUF_ENABLE]] 控制），指示当前内核、驱动与网卡是否支持 Linux `dma-buf` 零拷贝 GPUDirect RDMA 内存注册。',
        'ncclNet': '指向当前选中的网络插件操作表（[[ncclNet_v11_t|ncclNet_t]]*，如 IB、Socket 或外部插件）。Proxy 的 `net.cc` 回调全程通过它调用 `listen`、`connect`、`accept`、`regMr`、`isend`、`irecv`、`test`、`iflush`。',
        'ncclCollNet': '指向当前选中的在网归约插件操作表（[[ncclCollNet_v11_t|ncclCollNet_t]]*，如 SHARP，由 [[env:NCCL_COLLNET_ENABLE]] 启用）。若未启用 CollNet 则为 `NULL`。',
        'ginState': '指向共享的 GIN（GPU-Initiated Networking，GPU 主动发起网络通信）状态结构 [[ncclGinState]] 的指针（`struct ncclGinState*`），供支持设备端直接发起 RDMA 的新路径在 Proxy 侧协作。',
        'abortFlag': '指向通信器全局原子中止标志 `comm->abortFlag` 的指针（`uint32_t*`）。Proxy 的控制线程、UDS 线程和进度线程都会高频原子读取它，一旦非零立刻转入安全中止流程防止死锁。',
        'directMode': '布尔标志（`bool`，复制自 `comm->directMode`），标记是否启用多进程/单进程直连优化模式。在 `ncclProxyService` 中止清理（`proxy.cc:1684`）时用来决定是否立即断开对端连接。',
        'thread': '控制面服务线程的 POSIX 线程句柄（`pthread_t`），运行 `ncclProxyService()`（`src/proxy.cc:1599`），循环 `poll()` 监听 `listenSock` 并处理本机各 rank 发来的建连、注册等控制 RPC。',
        'threadUDS': 'UDS（Unix Domain Socket）服务线程的 POSIX 线程句柄（`pthread_t`），运行 `ncclProxyServiceUDS()`（`src/proxy.cc:1792`），专门处理跨进程 `cuMem` 显存句柄的 POSIX fd 传递。',
        'listenSock': '控制面服务线程监听用的本机 TCP 监听 Socket（[[ncclSocket]]*），在 `ncclProxyInit()` 接收并保存；其他同机 rank 通过 `peerAddresses` 里的地址连到这个 Socket。',
        'ipcSock': 'UDS 服务线程监听用的 Unix Domain Socket（[[ncclIpcSocket]]），在 `ncclProxyInit()`（`proxy.cc:1849`）用 `peerAddressesUDS[comm->rank]` 绑定初始化，接收 [[ncclIpcHdr]] 报文。',
        'stop': 'Proxy 服务停止标志（`int`，原子读写）。由 `ncclProxyStop()` 置为 `1`，通知 `threadUDS` 退出 `poll` 循环并在异常中止时协助 `thread` 及时收尾。',
        'cudaCtx': '可选的独立 CUDA 上下文句柄（`CUcontext`）。当开启 [[env:NCCL_CREATE_THREAD_CONTEXT]] 时，Proxy 线程会创建独立绿色/普通 CUDA 上下文保存在此，避免争抢主线程默认上下文锁。',
        'asyncResult': 'Proxy 后台线程捕获到的首个异步错误码（[[ncclResult_t]]）。进度线程或网络插件报错时会写入此字段并同步上报到通信器的异步错误状态。',
        'peerAddresses': '指向本机所有顶层 rank 控制面 TCP 地址数组的指针（[[ncclSocketAddress]]*，下标为顶层 `tpRank`）。主线程初次向某同机 rank 的 Proxy 发 RPC 时，从此表查地址发起 `ncclSocketConnect`。',
        'peerSocks': '主线程（客户端侧）缓存的到本机各 rank Proxy 的已连控制 Socket 数组（[[ncclSocket]]*，长度为 `tpLocalnRanks`，下标为目标 `tpLocalRank`），首次通信时在 `ncclProxyConnect()` 按需懒分配并复用。',
        'proxyOps': '主线程（客户端侧）维护的到本机各 rank Proxy 进度池的连接表（[[ncclProxyOps]]*，长度为 `tpLocalnRanks`）。每项映射着对应 Proxy 在 `/dev/shm` 里建好的 [[ncclProxyOpsPool]]，用于高速投递 [[ncclProxyOp]]。',
        'sharedDevMems': '长度为 `tpLocalnRanks` 的 `void**` 指针数组（`proxy.cc:1129`），客户端侧缓存的经 IPC 映射的共享设备内存指针表；在 `ncclProxyStop()` 退出时统一调用 `cudaIpcCloseMemHandle` 清理。',
        'peerIpcSock': '客户端侧的 UDS 套接字结构（[[ncclIpcSocket]]）。经核实 NCCL 2.28.9 源码，此字段仅在 `proxy.h:344` 声明而未实际使用——当前每次 UDS 请求（`ncclProxyCallBlockingUDS`）均在栈上临时创建局部 `ncclIpcSocket` 收发后即关闭。',
        'peerAddressesUDS': '全集群顶层 rank 的 UDS 唯一地址哈希表（`uint64_t*`，下标为 `tpRank`，通常由进程 PID 哈希等生成），供 `ncclProxyCallBlockingUDS` 寻址目标进程的 UDS 监听路径。',
        'progressState': '内嵌的数据面进度推进状态结构体（[[ncclProxyProgressState]]），封装了共享内存工单池 `opsPool`、数据面进度线程 `thread`、活跃任务链表 `active` 以及共享 P2P/网卡资源池。',
        'netContext': '网络插件初始化（`ncclNet->init()`）返回的插件私有上下文指针（`void*`，复制自 `comm->netContext`），调任何 `ncclNet` 建连或属性接口时都需传入它。',
        'netAttr': '网络属性配置结构（[[ncclNetAttr_v11_t|ncclNetAttr_t]]），在 `ncclProxyInit()` 用 `NCCL_NET_ATTR_INIT` 初始化，用于向网络插件传递最大并发连接数、流量类别等运行属性。',
        'collNetContext': 'CollNet 插件初始化返回的私有上下文指针（`void*`，复制自 `comm->collNetContext`），在 `coll_net.cc` 调用 `ncclCollNet->listen/connect` 时传入。',
        'profilerContext': '剖析器插件（[[env:NCCL_PROFILER_PLUGIN]]）的通信器级上下文句柄（`void*`，复制自 `comm->profilerContext`），供 Proxy 侧在事件触发时上报性能打点。',
        'expectedResponses': '主线程（客户端侧）等待异步 RPC 响应的链表头指针（[[ncclExpectedProxyResponse]]*）。发起非阻塞控制 RPC（`ncclProxyCallAsync`）时往此链表挂一个“取件凭证”，轮询 `ncclPollProxyResponse` 收到回包后摘除。',
    },
)

N[1031] = dict(
    expect='ncclProxyProgressState',
    zh='数据面进度线程状态',
    key=True,
    brief='内嵌在 ncclProxyState 中的数据面引擎状态，掌管进度线程、共享内存工单池、活跃任务链表与多通道共享资源。',
    what=(
        '如果说 [[ncclProxyState]] 是整个园区指挥楼，那么 `ncclProxyProgressState` 就是楼里最繁忙的 **24 小时装卸车间**！\n\n'
        '注意：**进度线程并不是一开始就启动的**。只有当至少有一条连接需要 Proxy 推进数据（即 `connection->tcomm->proxyProgress != NULL`，比如跨机 NET、CollNet、P2P/SHM Copy Engine 或 Profiler）时，'
        '`proxyConnInit()`（`src/proxy.cc:1432`）才会懒初始化调用 `proxyProgressInit()`：\n'
        '1. 在 `/dev/shm/nccl-XXXXXX` 建一块跨进程共享内存作为 [[ncclProxyOpsPool]]（把 6 位随机后缀存入 `opsPoolShmSuffix` 返回给客户端）；\n'
        '2. 拉起数据面进度线程 `thread`（运行 `ncclProxyProgress()`）；\n'
        '3. 进度线程陷入高效事件循环：先通过 `addProxyOpIfNeeded()` 从 `opsPool` 批量取出主线程塞进来的 [[ncclProxyOp]]，用 `ProxyAppend()` 组装成 [[ncclProxyArgs]]（内存从 `pool`/`pools` 批量池分配）并挂入 `active` 活跃链表；随后在 `progressOps()` 里轮番调用每个活跃项的 `args->progress()` 推进网卡/CE 异步 IO，直到任务完成归还对象池！'
    ),
    life='随 [[ncclProxyState]] 零初始化；在首条需进度推进的连接建立时由 `proxyProgressInit()`（`src/proxy.cc:1360`）创建共享内存池并启动 `thread`；在 `ncclProxyService()` 退出末尾由 `ncclProxyProgressDestroy()`（`src/proxy.cc:1752`）置 `stop = 1`、等待线程结束并释放 `pools` 与共享资源，最后 `proxyOpsFree()` 关闭 `/dev/shm` 映射。',
    analogy='就像快递分拣中心的传送带主控台：`opsPool` 是门口的来件卸货区，`active` 是正在传送带上流转的包裹队列，`pool/pools` 是反复循环使用的塑料周转箱，`localPeers` 和 `netComms` 则是全车间共用的货车与仓库。',
    sections={
        'opsPool': '① 跨进程共享内存工单池（主线程 → 进度线程投递通道）',
        'thread': '② 进度线程控制与共享 P2P / 网卡资源池',
        'active': '③ 运行时活跃任务链表与 ncclProxyArgs 对象池',
    },
    m={
        'opsPool': '指向本 Proxy 在 `/dev/shm` 创建的共享内存工单池（[[ncclProxyOpsPool]]*）。不仅本进程主线程能往里塞 [[ncclProxyOp]]，同机其他进程也能通过 `opsPoolShmSuffix` 打开同一块共享内存实现超低延迟跨进程投递！',
        'handle': '上述 `opsPool` 对应的 NCCL 共享内存句柄（`ncclShmHandle_t`，底层实现见 [[shmHandleInternal]]），在 `ncclProxyShmUnlink()` 解除文件链接和 `proxyOpsFree()` 取消映射时使用。',
        'opsPoolShmSuffix': '6 字节随机文件名后缀（`char[6]`，不含末尾空字符），对应 `/dev/shm/nccl-XXXXXX` 中的 `XXXXXX`。建连初始化时通过 [[ncclProxyInitResp.devShmPath]] 发给客户端，客户端据此拼出路径打开同一块共享内存。',
        'thread': '数据面进度线程的 POSIX 线程句柄（`pthread_t`），入口函数为 `ncclProxyProgress()`（`src/proxy.cc:880`），负责所有活跃网卡/CE/Profiler 任务的非阻塞推进循环。',
        'stop': '进度线程退出信号（`int`，`0` 为运行，`1` 为停止，`2` 等扩展状态见 `ncclProxyProgressDestroy`）。当 `stop` 置位且 `active` 活跃链表清空（或触发 `abortFlag`）时，进度线程跳出循环退出。',
        'localPeers': '指向同机各顶层 rank 的共享 P2P 缓冲资源表指针数组（[[ncclProxyPeer]]**，下标为 `tpLocalRank`）。当开启 [[env:NCCL_NET_SHARED_BUFFERS]] 时，同机多条通道复用同一个 P2P/Net 中转共享缓冲池，省下大量显存！',
        'netComms': '长度为 `MAXCHANNELS` 的二级指针数组（[[ncclSharedNetComms]]*[MAXCHANNELS]，第二维下标为目标 `tpRank`）。开启 [[env:NCCL_NET_SHARED_COMMS]] 后，同通道下不同子通信器或连接可复用同一条底层网卡 QP/Socket 连接，防止 QP 爆炸。',
        'active': '当前所有**正在执行中**的 [[ncclProxyArgs]] 单向链表头指针（通过 `args->next` 串联）。`progressOps()` 每轮遍历此链表逐个推进，某节点完成后摘链归还给 `pool`（若该节点后面还有排队的 `nextPeer`，则把 `nextPeer` 顶替上来继续跑）。',
        'pool': '空闲 [[ncclProxyArgs]] 对象的复用链表头指针（`struct ncclProxyArgs*`，复用 `args->next` 串联）。`allocateArgs()` 优先从这里 O(1) 拿空闲对象，避免数据面热路径频繁 `malloc/free`。',
        'pools': '已分配的块状内存池 [[ncclProxyPool]] 链表头指针。每当 `pool` 空闲链表耗尽时，一次性分配一整块（`NCCL_PROXY_POOL_SIZE` 个 [[ncclProxyArgs]]）挂到 `pools` 头上，退出时统一遍历 `pools` 整块释放。',
        'nextOps': '进度线程私有暂存指针（`struct ncclProxyArgs*`）。经核实 NCCL 2.28.9 源码，数据面入队已直接经 `opsPool->nextOps` 驱动 `ProxyAppend()` 插入 `active`，该字段当前未在 `src/proxy.cc` 中读写。',
    },
)

# ==============================================================================
# 第二部分：数据面任务抽象与推进状态机（ncclProxyOp / Args / SubArgs / Enum）
# ==============================================================================

N[1017] = dict(
    expect='ncclPattern_t',
    zh='Proxy 通信模式枚举',
    key=True,
    brief='告诉 Proxy 某次任务属于哪种集合/点对点拓扑模式（Ring、Tree、CollNet、NVLS、PAT、Send/Recv 或 Profiler），决定要为哪些邻居投递代理工单。',
    what=(
        '在把集合任务转化为后台 Proxy 工单时，[[ncclProxyOp.pattern]] 和 [[ncclProxyArgs.pattern]] 用 `ncclPattern_t` 精准描述**数据在拓扑上怎么流转**。'
        '在 `SaveProxy()` / `ncclProxySaveColl()`（`src/proxy.cc:592-660`）中，NCCL 根据 `pattern` 决定：\n'
        '- 要不要给环的前驱 `ring->prev` 发工单、要不要给后继 `ring->next` 发工单（如 `Ring` 走一圈 vs `RingTwice` 走两圈 vs `PipelineFrom/To` 区分起点/终点）；\n'
        '- 要不要给树的父节点 `tree->up` 和多个子节点 `tree->down[i]` 分别建接收/发送工单；\n'
        '- 还是对接 CollNet、NVLS、PAT（Parallel Aggregated Trees，大规模 AllGather/ReduceScatter 对数树算法）、点对点 `Send/Recv` 或纯 GPU 剖析任务 `Profiler`！'
    ),
    life='由 `src/enqueue.cc` 中的 `computeColl()` / `addP2pToPlan()` / `addProfilerToPlan()` 在构造 [[ncclProxyOp]] 时设定，随后经 `ncclProxyOpToArgs()` 拷入 [[ncclProxyArgs.pattern]]，供 `src/proxy.cc` 与各传输层 `proxyProgress` 判断行为。',
    sections={
        'ncclPatternRing': '① 环形（Ring）与流水线模式',
        'ncclPatternTreeUp': '② 树形（Tree）模式',
        'ncclPatternCollnetChain': '③ CollNet 与 NVLS 硬件聚合模式',
        'ncclPatternPatUp': '④ PAT 算法、点对点与剖析器模式',
    },
    m={
        'ncclPatternRing': '单圈环形模式（用于 `AllGather` 与 `ReduceScatter`）。每个 rank 既从环上上游接收（`proxyRecv`），又向环上下游发送（`proxySend`），每步绕环推进一圈。',
        'ncclPatternRingTwice': '双圈环形模式（用于 `AllReduce` Ring 算法）。每个 rank 需要完整走两圈：第一圈做 Reduce-Scatter 把规约结果分摊到各卡，第二圈做 AllGather 把完整结果广播回各卡。',
        'ncclPatternPipelineFrom': '以 `root` 为起点的环形流水线模式（用于 `Broadcast`）。`NeedProxy()` 会跳过 `root` 节点的接收（它自己就有源数据）和 `root` 前驱节点的发送（避免多绕一圈回到 `root`）。',
        'ncclPatternPipelineTo': '以 `root` 为终点的环形流水线模式（用于 `Reduce`）。`NeedProxy()` 会跳过 `root` 下一跳节点的接收（起点只发不收）和 `root` 节点的发送（终点只收不发）。',
        'ncclPatternTreeUp': '树形上行汇聚模式（从叶子向树根规约，用于 `Reduce` Tree 算法或双树上行半程）。每个节点需要从所有子节点 `tree->down[i]` 接收，再向上发送给父节点 `tree->up`。',
        'ncclPatternTreeDown': '树形下行广播模式（从树根向叶子分发，用于 `Broadcast` Tree 算法或双树下行半程）。每个节点从父节点 `tree->up` 接收，再向下广播给所有子节点 `tree->down[i]`。',
        'ncclPatternTreeUpDown': '树形先上行再下行完整模式（用于 `AllReduce` Tree 算法）。每个节点同时拥有上行汇聚和下行分发双向 Proxy 工单：先从 `down` 收、往 `up` 发，再从 `up` 收、往 `down` 发。',
        'ncclPatternCollnetChain': 'CollNet 链式聚合模式（节点内先经 NVLink 链汇到代理卡，再由代理卡经 SHARP/CollNet 网卡上交换机归约后下发）。工单挂在 `channel->collnetChain.up` 的连接槽 1（`connIndex = 1`）上。',
        'ncclPatternCollnetDirect': 'CollNet 直连模式（多张同机 GPU 直接并行把各自分片交给网卡/CollNet 交换机聚合，常用于 AllGather / ReduceScatter / AllReduce Direct 路径），配合 [[ncclProxyOpSpecifics.collnetDirect]] 参数使用。',
        'ncclPatternNvls': '纯机内/MNNVL 域内 NVLS（NVLink Sharp）多播归约模式（用于 NVSwitch 硬件多播 + 跨机网卡根发收时，Proxy 负责 `channel->nvls.out` 上的跨机网口收发）。',
        'ncclPatternNvlsTree': 'NVLS + 跨机 Tree 混合模式（节点内用 NVSwitch NVLS 聚合，节点间按树拓扑转发）。Proxy 需要为 `channel->nvls.treeDown[]` 和 `treeUp` 双向建立代理工单。',
        'ncclPatternPatUp': 'PAT（Parallel Aggregated Trees，并行聚合树）上行模式（用于大规模集群 `ReduceScatter` PAT 算法）。Proxy 按动态多 peer 跳距把数据汇聚到网络。',
        'ncclPatternPatDown': 'PAT 下行模式（用于大规模集群 `AllGather` PAT 算法）。Proxy 按动态多 peer 跳距把数据分发到网络。',
        'ncclPatternSend': '点对点发送模式（`ncclSend`）。只需在目标 `peer` 的发送连接（`proxySend`）上投递代理工单。',
        'ncclPatternRecv': '点对点接收模式（`ncclRecv`）。只需在来源 `peer` 的接收连接（`proxyRecv`）上投递代理工单。',
        'ncclPatternProfiler': '剖析器专用伪传输模式（`src/transport/profiler.cc`）。不搬运任何用户数据，而是复用 Proxy 进度线程周期性轮询 GPU 写入的 [[ncclDevProfiler]] 时间戳环，把 kernel 耗时上报给剖析插件！',
    },
)

N[1018] = dict(
    expect='ncclProxyOpState',
    zh='Proxy 任务推进状态枚举',
    brief='标识一个 ncclProxyArgs 在进度线程中的 3 阶段生命周期状态：未启用/已完成（None）、待首次初始化（Ready）、持续轮询推进中（Progress）。',
    what=(
        '数据面进度线程 `ncclProxyProgress` 是**完全非阻塞**的：它不能在一个耗时网络发送上死等，而是像状态机一样每轮碰一下每个活跃任务。'
        '[[ncclProxyArgs.state]] 就用这个极简 3 态枚举把“一次性准备工作”和“循环轮询收发”干净切分：\n'
        '1. `ncclProxyOpToArgs()` 刚组装好任务时，把 `args->state` 设为 **`ncclProxyOpReady`**；\n'
        '2. `tcomm->proxyProgress()` 第一次被调到时，看到 `Ready` 就做初始化（如记录初始 `base = head/tail`、分组 `groupSize`、归零各步数游标），立刻切到 **`ncclProxyOpProgress`**；\n'
        '3. 此后每轮循环看到 `Progress` 就做实际的 `isend`/`irecv`/`test`/`iflush` 轮询；全部 `args->nsubs` 都跑完 `nsteps` 后，把 `args->state` 置回 **`ncclProxyOpNone`**，外层 `progressOps()` 看到 `None` 就把它摘链释放！'
    ),
    life='由 `ncclProxyOpToArgs()`（`src/proxy.cc:423`）初始化为 `ncclProxyOpReady`，在各传输层的 `proxyProgress()`（`net.cc`、`coll_net.cc`、`p2p.cc`、`shm.cc`、`profiler.cc`）中流转至 `ncclProxyOpProgress` → `ncclProxyOpNone`，由 `progressOps()`（`src/proxy.cc:764`）检查并回收。',
    m={
        'ncclProxyOpNone': '空闲或已完成状态（值 `0`）。刚分配清零时或 `proxyProgress()` 把全部子任务推进完毕后置为此值；`progressOps()` 检测到 `op->state == ncclProxyOpNone` 就会把该 [[ncclProxyArgs]] 从活跃链表摘除并归还对象池。',
        'ncclProxyOpReady': '就绪待启动状态（值 `1`）。`ncclProxyOpToArgs()` 刚把工单装入 [[ncclProxyArgs]] 时设为此值；只要处于 `Ready`，同批次共享连接还能继续往 `subs[]` 追加子任务（`proxy.cc:401`）；首次进入 `proxyProgress()` 完成基线初始化后立即升为 `ncclProxyOpProgress`。',
        'ncclProxyOpProgress': '运行推进中状态（值 `2`）。表示任务已经启动且正在非阻塞轮询底层 RDMA/Socket/CE/Profiler 进度，此时不允许再向该 `args` 追加新的 `sub`；所有子任务完成后回到 `ncclProxyOpNone`。',
    },
)

N[1019] = dict(
    expect='ncclProxyOpSpecifics',
    zh='Proxy 特定算法附加参数联合体',
    brief='附挂在 ncclProxyOp 和 ncclProxyArgs 中的匿名/联合扩展区，目前专门存放 CollNet Direct 算法所需的节点分片信息。',
    what=(
        '绝大多数通信模式（Ring、Tree、P2P）只需要 [[ncclProxyOp]] 里的通用字段（`nbytes`、`nsteps`、`chunkSize` 等）就够了，'
        '但像 **CollNet Direct（直连交换机在网归约/聚合）** 这种需要知道“集群有多少台机器、本机是第几台、每张卡管多少字节”的特殊算法，就需要额外参数。'
        '为了不把通用结构体塞满冷门字段，NCCL 定义了这个可扩展的 `union ncclProxyOpSpecifics`，在 `enqueue.cc` 填好后随 `ncclProxyOp` 拷入 [[ncclProxyArgs.specifics]] 供 `src/transport/coll_net.cc` 读取。'
    ),
    life='在 `src/enqueue.cc` 的 `computeColl()` 为 CollNet Direct 填充 [[ncclProxyOp.specifics]]，经 `ncclProxyOpToArgs()`（`src/proxy.cc:422`）整体拷贝到 [[ncclProxyArgs.specifics]]，由 `coll_net.cc` 的 `sendProxyProgress` / `recvProxyProgress` 读取。',
    m={
        'collnetDirect': '面向 CollNet Direct 算法的匿名结构体成员，打包了 `sizePerRank`、`nNodes` 和 `node` 三个字段，用于在跨节点直连 AllGather/ReduceScatter 时按节点切分和拼装数据。',
        'collnetDirect.sizePerRank': '在 CollNet Direct 模式下，**单个 rank 负责的数据切片字节数**（`size_t`），用来计算每次发往或收自交换机的有效数据边界。',
        'collnetDirect.nNodes': '参与本次 CollNet Direct 集合通信的**物理节点总数**（`int`），决定交换机聚合/广播覆盖多少台机器。',
        'collnetDirect.node': '本 rank 所在**物理节点的编号**（`int`，范围 `0` 到 `nNodes - 1`），用于定位本节点数据在全局输出缓冲区中的偏移位置。',
    },
)

N[1021] = dict(
    expect='ncclProxyOp',
    zh='Proxy 代理工单描述体',
    key=True,
    brief='主线程在入队阶段生成、投递给 Proxy 进度线程的一张完整“代理工单”，描述单条连接上一次通信所需的全部步数、缓冲、注册句柄与剖析上下文。',
    what=(
        '在第 4 章 [[ncclKernelPlanner]] 把用户的集合/点对点任务编排成 GPU 可执行的 [[ncclKernelPlan]] 时，'
        '如果某条通道用到了跨机网卡、CollNet、Copy Engine 或 Profiler，单靠启动 GPU kernel 根本跑不完——必须同时在主机端给 Proxy 进度线程派发一张**完全对齐步数和块大小的“配对工单”**，这就是 `ncclProxyOp`！\n\n'
        '一张 `ncclProxyOp` 的旅程串联了整条调度链路：\n'
        '1. **规划阶段（`src/enqueue.cc`）**：`addCollToPlan` / `addP2pToPlan` / `addProfilerToPlan` 填好 `ncclProxyOp`，通过入侵式指针 `enqNext` 挂进 [[ncclKernelPlan.proxyOpQueue]]；\n'
        '2. **投递阶段（`src/proxy.cc`）**：CUDA launch 前（或 CUDA Graph 回调中），`ncclProxySaveOp()` 调 `ncclLocalOpAppend()` 从共享内存池 [[ncclProxyOpsPool.ops]] 拿一个槽位拷贝进去，再用 `next` 下标串联批量 `ncclProxyPost()` 提交；\n'
        '3. **消费阶段（`src/proxy.cc`）**：进度线程醒来后把 `ncclProxyOp` 交给 `ncclProxyOpToArgs()` 转化为运行态的 [[ncclProxySubArgs]] + [[ncclProxyArgs]]，随即把槽位归还给 `freeOps` 复用！'
    ),
    life='临时对象在 `enqueue.cc` 的内存栈或栈上创建并挂入 [[ncclKernelPlan.proxyOpQueue]]；发射时拷贝进共享内存池 [[ncclProxyOpsPool.ops]]；进度线程消费转成 [[ncclProxyArgs]] 后立刻回收槽位。',
    analogy='就像餐厅前台开给后厨的“点菜单”：上面写明几号桌（`connection` / `channelId`）、做什么菜（`coll` / `pattern`）、分几盘上（`nsteps` / `chunkSize`）、要不要自带餐盒（`reg` / `sendMhandle`），传菜员放进传菜口（`opsPool`），厨师照单抄到炒菜看板（`ncclProxyArgs`）后把纸单扔掉。',
    sections={
        'connection': '① 目标连接、总量与共享内存池链下标',
        'nsteps': '② 步数、分片与环偏移几何参数',
        'channelId': '③ 算法、协议、数据类型与通信模式标签',
        'reg': '④ 用户内存零拷贝注册（UBR）与 Ring 算法插件',
        'specifics': '⑤ 扩展参数、并发规模与原任务指针',
        'incWorkCounter': '⑥ 剖析器（Profiler）上下文与计划入队链表',
    },
    m={
        'connection': '指向 Proxy 服务端对应单向连接的指针（[[ncclProxyConnection]]*），直接告诉进度线程“这张工单属于哪条传输通道、该调哪个 `tcomm->proxyProgress` 回调”。',
        'nbytes': '本工单涉及的单个步/块或点对点总传输字节数（`size_t`）。在 P2P 模式下是本次 `Send/Recv` 的总字节数；在集合通信或零拷贝注册路径下供传输层计算实际发包长度。',
        'opCount': '通信器单调递增的操作序号（`uint64_t`，来自 [[ncclComm.opCount]]）。极其重要：`ProxyAppend()`（`src/proxy.cc:437`）靠比对 `args->opCount == op->opCount` 来判断多条共享连接上的工单是否属于**同一次集合/组调用**，从而合并进同一个 [[ncclProxyArgs]] 的 `subs[]` 中批量发收！',
        'root': '集合通信的根节点 rank 编号（`int`，仅 `Broadcast` / `Reduce` 等有根操作有效），`NeedProxy()` 据此判断本卡是否需要跳过环上的首尾代理步骤。',
        'next': '共享内存池 [[ncclProxyOpsPool.ops]] 中的**数组下标链表指针**（`int`，`-1` 表示链表尾）。因为跨进程共享内存映射到不同进程的虚拟地址不同，不能存裸指针，所以用整型下标串起空闲链 `freeOps` 和待投递链 `nextOps`！',
        'nsteps': 'Proxy 需要推进的总步数（`int`，每步对应环形缓冲区的一个 step）。必须与 GPU kernel 的步数严格一致，否则会出现 GPU 死等 Proxy 或 Proxy 提前退出的挂死！',
        'chunkSize': '单个 chunk（数据块）的字节数（`size_t`），即每次向网卡提交或从共享内存搬运的基本块上限。',
        'sliceSize': '单个 slice（切片）的字节数（`size_t`），等于 `chunkSize` 按 `sliceSteps / chunkSteps` 细分后的单次 GPU-Proxy 交接粒度。',
        'loopSize': '集合通信一轮完整循环（覆盖所有参与通道）处理的数据字节数（`size_t`），用于 Ring 零拷贝注册（`RingAlgorithm`）时在多轮循环之间步进用户缓冲偏移。',
        'loopOffset': '当前通道在每一轮循环中的起始字节偏移量（`size_t`，`enqueue.cc:693-701` 计算），决定该通道从用户缓冲区的哪一块开始读/写。',
        'channelSize': '当前通道负责处理的数据字节数（`size_t`，区分首通道 `countLo`、中间通道 `countMid` 和尾通道 `countHi`），配合 `loopOffset` 构造 [[RingAlgorithm]]。',
        'sliceSteps': '每个 slice 占用的控制面步数（`int`，通常 Simple/LL 为 `1`，部分场景如 Tree/Ring 切片为 `1` 或 `2`），决定每次交接推进多少 `head`/`tail` 步数。',
        'chunkSteps': '每个 chunk 占用的控制面步数（`int`，通常等于 `sliceSteps` 或其整数倍），用于校验同组 `subs` 一致性（`proxy.cc:393`）及驱动步进计算。',
        'channelId': '该工单所属的 NCCL 通道编号（`uint8_t`，`0` 到 `MAXCHANNELS - 1`）。',
        'dtype': '本次集合通信元素的数据类型枚举值（`uint8_t`，存 [[ncclDataType_t]]，如 `ncclFloat32`、`ncclBfloat16`），在 CollNet 等需要网卡/交换机参与归约的场景中必用。',
        'redOp': '本次规约操作的设备侧规约类型编码（`uint8_t`，存 [[ncclDevRedOp_t]]，如 `Sum`、`Max`），供 CollNet 交换机配置在网归约算子。',
        'coll': '底层执行的集合通信原语编号（`uint8_t`，存 [[ncclFunc_t]]，例如 `ncclFuncAllReduce`、`ncclFuncSendRecv`）。',
        'collAPI': '用户实际调用的高层 API 编号（`uint8_t`，存 [[ncclFunc_t]]）。有时高层 API（如 `AlltoAll` 或 `Gather`）会被拆解成底层 `SendRecv` 执行，`collAPI` 保留原始 API 身份供剖析器与统计展示。',
        'pattern': '通信拓扑模式编号（`uint8_t`，存 [[ncclPattern_t]]），决定 `ncclProxySaveColl()` 向哪些方向邻居派发工单。',
        'protocol': '本次使用的传输协议编号（`uint8_t`：`NCCL_PROTO_LL = 0`、`NCCL_PROTO_LL128 = 1`、`NCCL_PROTO_SIMPLE = 2`），影响网卡包大小和缓冲布局。',
        'algorithm': '本次使用的集合算法编号（`uint8_t`：`NCCL_ALGO_TREE`、`NCCL_ALGO_RING`、`NCCL_ALGO_COLLNET_*`、`NCCL_ALGO_NVLS*`、`NCCL_ALGO_PAT` 等）。',
        'reg': '用户缓冲零拷贝网络注册标志（`int`，`0` 表示走内部中转缓冲，`1` 表示用户显存已直接向网卡注册过 MR，网卡可直接 RDMA 读写用户显存跳过拷贝！）。',
        'sendMhandle': '发送方向已注册用户缓冲区的网卡内存区域句柄（`void*`，即 RDMA `mhandle`），仅当 `reg != 0` 时有效，直接传给 `ncclNet->isend()`。',
        'recvMhandle': '接收方向已注册用户缓冲区的网卡内存区域句柄（`void*`），仅当 `reg != 0` 时有效，直接传给 `ncclNet->irecv()`。',
        'sendbuff': '用户发送缓冲区的设备显存基地址（`uint8_t*`），仅在 `reg != 0`（零拷贝网络直发）时由 Proxy 配合偏移量直接交给网卡读取。',
        'recvbuff': '用户接收缓冲区的设备显存基地址（`uint8_t*`），仅在 `reg != 0`（零拷贝网络直收）时由 Proxy 配合偏移量直接交给网卡写入。',
        'isOneRPN': '单机单卡标志（`bool`，1 Rank Per Node，复制自 `comm->isOneRPN`）。在 CollNet Direct 等路径下，每节点只有 1 张 GPU 时可走简化偏移计算。',
        'ringAlgo': '指向 C++ 环算法步进计算器 [[RingAlgorithm]] 的指针（如 `RingAGAlgorithm` / `RingARAlgorithm` / `RingBCAlgorithm`，`enqueue.cc:711-717`）。在 Ring 零拷贝网络直传模式下，用于按当前 `step` 精确算出源/目的显存偏移与字节数；任务结束由 Proxy `delete`。',
        'specifics': '特定算法的附加参数联合体（[[ncclProxyOpSpecifics]]），目前存放 CollNet Direct 的节点分片参数。',
        'nChannels': '本次通信在当前连接上并发使用的通道数（`int`），供网络插件在多通道/多 QP 场景做负载均衡提示（合并多 `sub` 时取最小值，`proxy.cc:390`）。',
        'nPeers': '本次操作并发对接的对端数量（`int`），例如单跳 Ring 为 `1`，Tree 按扇出估算，P2P 组调用按并发对端数填写，辅助网络插件调优并发度。',
        'task': '匿名联合体，保存指向原始高层规划任务对象的指针（仅在规划/剖析回调阶段短暂有效）。',
        'task.coll': '当本工单源于集合通信时，指向对应的 [[ncclTaskColl]] 任务描述体。',
        'task.p2p': '当本工单源于点对点通信时，指向对应的 [[ncclTaskP2p]] 任务描述体。',
        'incWorkCounter': '布尔标志（`bool`），指示本工单是否需要递增该通道的剖析器工作计数器 `comm->profiler.workCounter[channelId]`（`proxy.cc:547`），避免同一次集合任务的多个方向工单重复计数。',
        'eActivationMask': '剖析器事件激活位掩码（`uint64_t`，复制自任务的 `eActivationMask`），用比特位控制需要向剖析插件上报哪些级别的事件（如 ProxyOp、ProxyStep、KernelCh）。',
        'taskEventHandle': '剖析插件为上层集合/P2P 任务分配的父事件句柄（`void*`），Proxy 启动子事件时把它作为 `parentObj` 串联成完整的性能火焰图父子树。',
        'rank': '发起本工单的本卡通信器 rank 编号（`int`），供剖析插件标注事件归属。',
        'peer': '本工单通信对端的 rank 编号（`int`），同时用于日志打印、剖析事件标注及部分网络回调定位对端。',
        'pid': '发起本工单的操作系统进程 ID（`pid_t`），便于剖析插件区分跨进程任务。',
        'profilerContext': '剖析插件的通信器级上下文句柄（`void*`），经 `ncclProxyOpToArgs` 传给 [[ncclProxySubArgs.profilerContext]]，在进度线程内安全触发剖析回调。',
        'workCounter': '该通道上单调递增的剖析器工作序号（`uint64_t`，在 `proxy.cc:547` 赋值）。GPU 侧写入 [[ncclDevProfiler]] 的计数与这里严格对齐，从而把 GPU 耗时与主机 Proxy 耗时精确配对！',
        'enqNext': '入侵式单链表下一节点指针（`struct ncclProxyOp*`），专门供 [[ncclKernelPlan.proxyOpQueue]]（[[ncclIntruQueue]]）把一次 kernel 启动所需的所有 Proxy 工单串成队列。',
    },
)

N[1023] = dict(
    expect='ncclProxyEventHandle',
    zh='Proxy 步进剖析事件句柄',
    brief='把单步（step）的剖析器插件事件句柄与所属 ncclProxySubArgs 绑定在一起的小结构，供网络插件回调反向找到对应子任务。',
    what=(
        '当用户加载了性能剖析插件（[[env:NCCL_PROFILER_PLUGIN]]）时，Proxy 不仅会追踪整个操作，还会追踪**每一个步（step）**从 `SendWait` → `SendPosted` → `SendTransmitted` → `SendDone` 的精确纳秒级时间戳。\n\n'
        '每个 [[ncclProxySubArgs]] 内部都有一个长度为 `NCCL_STEPS`（8）的 `pHandles[8]` 数组，每项就是一个 `ncclProxyEventHandle`：'
        '它既保存插件返回的 `stepEventHandle`，又反向存着 `subArgPtr` 指向自己所属的 [[ncclProxySubArgs]]，方便在插件状态更新回调（如 `src/plugin/profiler.cc`）里拿到完整的通道、rank 和字节数上下文。'
    ),
    life='内嵌在 [[ncclProxySubArgs.pHandles]] 数组中随 `ncclProxyArgs` 分配；在 `ncclProfilerStartSendProxyStepEvent()` / `ncclProfilerStartRecvProxyStepEvent()`（`src/plugin/profiler.cc:522,541`）中填充，该步完成后停止事件并清空。',
    m={
        'stepEventHandle': '剖析器插件通过 `ncclProfiler->startEvent()` 返回的**单步事件不透明句柄**（`void*`），后续调 `recordEventState()` 和 `stopEvent()` 更新该步生命周期状态时传入。',
        'subArgPtr': '反向指向所属 [[ncclProxySubArgs]] 的指针（`struct ncclProxySubArgs*`），在 `profiler.cc:525,544` 设置，方便仅持有事件句柄封装的回调函数快速回溯所属子任务参数。',
    },
)

N[1024] = dict(
    expect='ncclProxySubArgs',
    zh='Proxy 单个子任务运行时状态',
    key=True,
    brief='ncclProxyArgs.subs[] 数组里的单个元素，记录一条独立通道/连接上的全套动态进度游标、在途网卡请求数组与剖析句柄。',
    what=(
        '一个 [[ncclProxyArgs]] 可以把同一次操作（相同 `opCount`）中多个共享通道/对端的工单打包在一起统一推进，其中**每一条具体的通道/连接状态**就存放在一个 `ncclProxySubArgs` 里！\n\n'
        '初学者读懂 `src/transport/net.cc` 的秘诀，就是看懂本结构体中间那 **6 个单调递增的流水线步数游标**（单位都是 step，从 `base` 一直跑到 `base + nsteps`）：\n'
        '- **发送端流水线（`sendProxyProgress`）**：GPU 往共享队列写数据（推高 `tail`） → Proxy 看到有货就调 `isend()` 推进 **`posted`** → `test()` 确认网卡发完推进 **`transmitted`** → 更新 `head` 释放槽位推进 **`done`**！\n'
        '- **接收端流水线（`recvProxyProgress`）**：GPU 消费完释放空槽（推高 `head`） → Proxy 调 `irecv()` 预挂接收缓冲推进 **`posted`** → `test()` 确认网包到达推进 **`received`** → 若需 GDR Flush 则调 `iflush()` 并确认刷盘完成推进 **`flushed`** → 更新 `tail` 通知 GPU 收货推进 **`transmitted` / `done`**！\n\n'
        '同时它还支持**批量接收分组（`groupSize` + `recvRequestsCache`）**，把多条共享同一 `netRecvComm` 的 `sub` 合并成一次 `irecv()` 系统调用，极大降低 CPU 开销！'
    ),
    life='内嵌在 [[ncclProxyArgs.subs]] 数组中（共 `NCCL_PROXY_MAX_SUBS` 槽）；由 `ncclProxyOpToArgs()`（`src/proxy.cc:359`）从 [[ncclProxyOp]] 拷贝静态参数；进入 `proxyProgress()` 后由各传输层初始化 `base` 并持续更新各步数游标与 `requests[]`，任务完成后随 `ncclProxyArgs` 回收。',
    analogy='就像一条多车道的跨海大桥收费站：`ncclProxyArgs` 是整个收费站班组，而每个 `ncclProxySubArgs` 就是其中一条车道的值班日志本，详细记录着本车道一共要过几辆车（`nsteps`）、已放行几辆（`posted`）、已过桥几辆（`received/transmitted`）、已核销几辆（`done`）。',
    sections={
        'connection': '① 目标连接与用户零拷贝注册（UBR）参数',
        'channelId': '② 通道步数、块大小与多轮环算法参数',
        'base': '③ 核心流水线步数游标与在途异步请求槽',
        'eActivationMask': '④ 剖析器（Profiler）事件句柄与批量接收缓存',
    },
    m={
        'connection': '指向本子任务所属 Proxy 连接的指针（[[ncclProxyConnection]]*），`proxyProgress()` 通过它的 `transportResources` 拿到网卡 `netSendComm`/`netRecvComm`、控制面 `sendMem`/`recvMem` 和数据缓冲区。',
        'reg': '用户缓冲零拷贝网络注册标志（`int`，来自 [[ncclProxyOp.reg]]）。非零表示网卡直接读写用户显存 `sendbuff`/`recvbuff` 而无需走 NCCL 内部中转缓冲。',
        'sendMhandle': '发送方向已注册用户缓冲区的网卡内存句柄（`void*`），`reg != 0` 时直接传给 `ncclNet->isend()`。',
        'recvMhandle': '接收方向已注册用户缓冲区的网卡内存句柄（`void*`），`reg != 0` 时直接传给 `ncclNet->irecv()`。',
        'sendbuff': '零拷贝发送时用户显存起始指针（`uint8_t*`），配合 `offset` 或 `ringAlgo` 算出每一步发往网卡的源地址。',
        'recvbuff': '零拷贝接收时用户显存起始指针（`uint8_t*`），配合 `offset` 或 `ringAlgo` 算出每一步交给网卡的落地地址。',
        'offset': '当前已传输的累计字节偏移（`size_t`），在 `ncclProxyOpToArgs()` 归零（`proxy.cc:371`），在点对点/零拷贝多步发收时每步递增 `chunkSize`。',
        'loopSize': '一轮完整循环覆盖所有通道的总字节数（`size_t`，来自 [[ncclProxyOp.loopSize]]），供多轮零拷贝偏移计算使用。',
        'loopOffset': '本通道在每轮循环中的起始字节偏移（`size_t`，来自 [[ncclProxyOp.loopOffset]]）。',
        'channelId': '本子任务对应的通道号（`int`，`0` 到 `MAXCHANNELS - 1`）。',
        'nsteps': '本子任务需要完成的**总步数**（`int`）。当 `sub->done == sub->nsteps` 时，代表本子任务全部搬运完毕，`args->done++`。',
        'nbytes': '本子任务的总字节数或单步目标字节数（`size_t`，来自 [[ncclProxyOp.nbytes]]）。',
        'chunkSize': '单次切块大小（`size_t`，单位字节），决定单步传输最大载荷。',
        'peer': '通信对端 rank 编号（`int`），用于日志、剖析以及区分目标 peer。',
        'isOneRPN': '是否单机单卡模式（`bool`，1 Rank Per Node），供 CollNet Direct 等回调判断是否启用简化地址映射。',
        'ringAlgo': '指向 [[RingAlgorithm]] C++ 算法对象的指针（可为 `NULL`）。在 Ring 零拷贝网络直传时，调用其虚方法按步计算每步发收地址和大小，子任务结束时释放。',
        'groupSize': '网络接收端 **Multi-Receive（聚合多收）分组大小**（`int`，`src/transport/net.cc:1377-1419`）。当 `args->subs[]` 中连续多个子任务可合并进单次 `ncclNet->irecv(recvComm, groupSize, ...)` 调用时（上限 `maxRecvs`），同组各 `sub` 均记下组大小，外层循环按 `s += args->subs[s].groupSize` 成组推进！',
        'base': '本子任务启动时捕获的**起始基准步数**（`uint64_t`）。在 `Ready` 阶段从控制面 `head`/`tail`（或 Profiler 模式的 `workCounter`）读取一次作为原点，此后所有游标（`posted` 等）均为相对 `base` 的偏移，环形槽下标就是 `(base + step) % NCCL_STEPS`。',
        'posted': '已向底层传输提交异步请求（如 `isend` / `irecv` / `cudaMemcpyAsync`）的相对步数（`uint64_t`，范围 `0` 到 `nsteps`）。',
        'received': '接收端已确认网络数据到达（`ncclNet->test()` 返回完成）的相对步数（`uint64_t`）。在发送端通常不单独使用。',
        'flushed': '接收端已完成 GPUDirect RDMA 显存一致性刷写（`ncclNet->iflush()` 完成，确保 GPU 读到的不是 PCIe 乱序旧缓存）的相对步数（`uint64_t`）。无需 Flush 时直接追平 `received`。',
        'transmitted': '发送端已确认网卡发送完成（`test()` 成功），或接收端已更新 `recvMem->tail` 通知 GPU 收货的相对步数（`uint64_t`）。',
        'done': '已彻底完结（包括释放缓冲槽、更新 `head` 或通知 `irecvConsumed`、结束剖析事件）的相对步数（`uint64_t`）。当 `done == nsteps` 时本子任务结束！',
        'end': '预留的结束步数游标（`uint64_t`）。经核实 NCCL 2.28.9 源码，各传输层均直接用 `sub->nsteps` 判定终点，`sub->end` 未在 `src/` 中读写。',
        'regBufferReady': '接收端零拷贝用户缓冲就绪标志（`int`，`src/transport/net.cc:1407,1442`）。当 `reg != 0` 时，Proxy 需先等到 GPU 在 `connFifo` 里写下“用户目标显存已就绪”信号后才置 `1` 并下发 `irecv`，避免远端网卡在上一轮使用未完时提前覆写用户显存！',
        'requests': '长度为 `NCCL_STEPS`（8）的在途异步请求句柄数组（`void*[8]`）。第 `step` 步调用 `isend` / `irecv` / `iflush` 返回的网卡请求指针存在 `requests[(base + step) % NCCL_STEPS]` 中，随后每轮传给 `ncclNet->test()` 轮询完成状态。',
        'eActivationMask': '剖析器事件激活位掩码（`uint64_t`），决定本子任务要触发哪些级别的剖析器回调。',
        'rank': '本卡通信器 rank 编号（`int`），供剖析事件和调试日志使用。',
        'pid': '发起进程 PID（`pid_t`），供剖析插件标注进程归属。',
        'profilerContext': '剖析插件通信器级上下文句柄（`void*`），传递给 `ncclProfiler->startEvent()`。',
        'taskEventHandle': '上层集合/P2P 任务的父剖析事件句柄（`void*`），作为本子任务 `opEventHandle` 的父节点。',
        'opEventHandle': '本子任务对应的 ProxyOp 级剖析事件句柄（`void*`），在 `ncclProxyOpToArgs()` 末尾调用 `ncclProfilerStartProxyOpEvent()` 创建，子任务结束时关闭。',
        'kernelEventHandle': 'Profiler 伪传输层（`src/transport/profiler.cc`）为 GPU kernel 通道剖析创建的事件句柄（`void*`，`src/plugin/profiler.cc:599`），用于上报 [[ncclDevProfiler]] 采回的 GPU 侧执行时间戳。',
        'pHandles': '长度为 `NCCL_STEPS`（8）的 [[ncclProxyEventHandle]] 数组，与 8 个环形步槽一一对应，保存每个在途步的 ProxyStep 级剖析事件句柄。',
        'transSize': '当前这一步实际传输的字节数（`size_t`，在 `net.cc:1325,1520` 记录），用于精确上报给剖析器插件的 `proxyStep.transSize`（`src/plugin/profiler.cc:636`）。',
        'workCounter': '该通道上的 GPU/Proxy 剖析对齐工作序号（`uint64_t`）。在 `src/transport/profiler.cc:25` 中直接赋给 `sub->base`，作为轮询 [[ncclDevProfiler]] 环形槽的起始序号。',
        'recvRequestsCache': '长度为 `NCCL_STEPS`（8）的接收请求缓存数组（`void*[8]`，`src/transport/net.cc:1484,1612`）。配合 [[env:NCCL_NET_OPTIONAL_RECV_COMPLETION]] 或延迟回收机制，保存已收包但需等 GPU 真正消费完毕后才调用 `ncclNet->irecvConsumed()` 归还网卡的请求指针！',
        'recvRequestsSubCount': '与 `recvRequestsCache` 配套的子请求个数（`int`，`src/transport/net.cc:1485,1615`），记录当年那次聚合 `irecv` 实际包含多少个 `sub`，在调用 `ncclNet->irecvConsumed()` 归还时原样传回给网络插件。',
    },
)

N[1025] = dict(
    expect='ncclProxyArgs',
    zh='Proxy 聚合运行时任务包',
    key=True,
    brief='进度线程活跃链表中的基本调度单元，把同一次操作（opCount）下多个共享连接的 ncclProxySubArgs 打包在一起交给 proxyProgress 统一推进。',
    what=(
        '在数据面进度线程 `ncclProxyProgress` 里，**真正挂在 [[ncclProxyProgressState.active]] 链表上被反复轮询的对象就是 `ncclProxyArgs`**。\n\n'
        '为什么要在 [[ncclProxySubArgs]] 外面再包一层 `ncclProxyArgs`？答案是 **“批量合并（Batching）+ 顺序排队（Pipelining）”**：\n'
        '1. **横向合并（`subs[NCCL_PROXY_MAX_SUBS]`）**：当启用共享缓冲或跨多通道执行同一次集合调用（相同 `opCount`）时，`ProxyAppend()`（`src/proxy.cc:437`）会把多条工单装进**同一个 `ncclProxyArgs`** 的 `subs[0..nsubs-1]` 中，让 `net.cc` 的 `recvProxyProgress` 能合并发一次 Multi-Receive `irecv()`，大幅减少网卡门铃与 CPU 轮询开销！\n'
        '2. **纵向排队（`nextPeer` 与 `proxyAppendPtr`）**：同一条连接上如果连续来了两次不同的操作（`opCount` 不同），绝对不能乱序抢跑！`ProxyAppend()` 会把后来的任务挂在前一个任务的 **`nextPeer`** 后面排队，等前一个彻底完成（`state == ncclProxyOpNone`），`removeOp()` 才把 `nextPeer` 顶上活跃链表！\n'
        '3. **横向并行（`next`）**：不同连接之间互不阻塞，通过 `next` 串在 `state->active` 链表上，由 `progressOps()` 公平轮询。'
    ),
    life='由 `allocateArgs()`（`src/proxy.cc:202`）从空闲链表 [[ncclProxyProgressState.pool]]（背后是块状池 [[ncclProxyPool]]）取出并清零，经 `ncclProxyOpToArgs()` 填充后由 `ProxyAppend()` 挂入 `active` 或 `nextPeer` 队列；全部 `nsubs` 完成后由 `removeOp()`（`src/proxy.cc:686`）摘链并插回 `state->pool` 复用。',
    analogy='就像一条装配流水线上的“整批生产工单夹”：同一批订单（相同 `opCount`）的几张零件单（`subs[]`）夹在同一个文件夹里一起加工；同一台机器的下一批订单（`nextPeer`）排队放在文件夹底下，等这批做完再抽出来做；不同机器的文件夹（`next`）则并排摊在调度员桌上轮流盯进度。',
    sections={
        'subs': '① 子任务数组、推进函数与完成计数',
        'opCount': '② 共享操作标识、步数与块大小（含预留字段）',
        'dtype': '③ 集合通信语义标签与状态机状态',
        'sharedBuff': '④ 历史共享缓冲槽、并发度、活跃链表与算法扩展',
    },
    m={
        'subs': '长度为 `NCCL_PROXY_MAX_SUBS`（当前为 `MAXCHANNELS = 64`）的 [[ncclProxySubArgs]] 数组，存放合并在本任务包内的全部子任务运行时状态，有效长度为 `nsubs`。',
        'progress': '本任务包绑定的非阻塞推进回调函数指针（`proxyProgressFunc_t`，来自 `op->connection->tcomm->proxyProgress`，`proxy.cc:424`），例如 `sendProxyProgress`、`recvProxyProgress`、`p2pSendProxyProgress`、`profilerProxyProgress`。',
        'nsubs': '当前 `subs[]` 数组中已填充的有效子任务个数（`int`，`1` 到 `NCCL_PROXY_MAX_SUBS`）。',
        'done': '已经跑完所有 `nsteps` 的子任务个数（`int`）。每完成一个 `sub` 就 `args->done++`，当 `args->done == args->nsubs` 时整个任务包宣告完工并置 `state = ncclProxyOpNone`。',
        'onePPN': '历史上用于标识单机单卡（1 Process Per Node）的整型标志（`int`）。经核实 NCCL 2.28.9 源码，该语义已由 [[ncclProxySubArgs.isOneRPN]] 承担，`args->onePPN` 仅在 `proxy.h:169` 声明未读写。',
        'opCount': '操作批次序号（`uint64_t`，来自 [[ncclProxyOp.opCount]]）。`ProxyAppend()` 靠它判断新工单能否合并进已有 `args` 的 `subs[]`，还是必须作为新节点排在 `nextPeer` 之后。',
        'sliceSteps': '每个 slice 占用的控制面步数（`int`），同任务包内所有 `sub` 必须一致（`proxy.cc:392` 校验）。',
        'chunkSteps': '每个 chunk 占用的控制面步数（`int`），同任务包内所有 `sub` 必须一致（`proxy.cc:393` 校验）。',
        'chunkSize': '任务包级别的基准 chunk 字节数（`size_t`，从首个 `op->chunkSize` 拷贝）。',
        'totalSendSize': '预留/历史总发送字节数字段（`size_t`）。经核实 NCCL 2.28.9 源码，仅在 `proxy.h:174` 声明，未在 `src/` 中读写。',
        'totalRecvSize': '预留/历史总接收字节数字段（`size_t`）。经核实 NCCL 2.28.9 源码，仅在 `proxy.h:175` 声明，未在 `src/` 中读写。',
        'sendSizePerRound': '预留/历史每轮发送字节数字段（`size_t`）。经核实 NCCL 2.28.9 源码，仅在 `proxy.h:176` 声明，未在 `src/` 中读写。',
        'recvSizePerRound': '预留/历史每轮接收字节数字段（`size_t`）。经核实 NCCL 2.28.9 源码，仅在 `proxy.h:177` 声明，未在 `src/` 中读写。',
        'dtype': '元素数据类型编码（`uint8_t`，存 [[ncclDataType_t]]），同包各 `sub` 必须一致，供 CollNet 等回调使用。',
        'redOp': '设备侧规约算子编码（`uint8_t`，存 [[ncclDevRedOp_t]]），同包各 `sub` 必须一致，供 CollNet 在网归约使用。',
        'pattern': '通信拓扑模式编码（`uint8_t`，存 [[ncclPattern_t]]），如 `ncclPatternRing`、`ncclPatternProfiler` 等。',
        'coll': '底层集合/点对点操作原语编码（`uint8_t`，存 [[ncclFunc_t]]），同包各 `sub` 必须一致。',
        'collAPI': '用户调用的高层集合 API 编码（`uint8_t`，存 [[ncclFunc_t]]），供剖析器事件上报原始 API 类型。',
        'protocol': '传输协议编码（`uint8_t`：LL / LL128 / Simple），同包各 `sub` 必须一致，决定缓冲协议和包长上限。',
        'algorithm': '集合算法编码（`uint8_t`：Ring / Tree / CollNet / NVLS / PAT），供剖析与算法特化分支读取。',
        'state': '当前推进状态机值（`int`，取值见 [[ncclProxyOpState]]：`ncclProxyOpReady` → `ncclProxyOpProgress` → `ncclProxyOpNone`）。',
        'sharedBuff': '长度为 `NCCL_STEPS`（8）的历史共享缓冲指针数组（`char*[8]`）。经核实 NCCL 2.28.9 源码，共享缓冲地址已改由连接资源与 `connFifo.offset` 动态管理，此数组仅在 `proxy.h:186` 保留。',
        'sharedSize': '长度为 `NCCL_STEPS`（8）的历史共享缓冲大小数组（`int[8]`）。经核实 NCCL 2.28.9 源码，仅在 `proxy.h:187` 保留，实际每步大小通过 [[ncclConnFifo.size]] 交接。',
        'nChannels': '本次操作并发使用的通道数（`int`，多 `sub` 合并时取各 `op->nChannels` 的最小值，`proxy.cc:390`），供网卡调优并发策略。',
        'nPeers': '本次操作并发通信的对端数量（`int`，多 `sub` 合并时取最小值，`proxy.cc:391`）。',
        'idle': '本轮轮询空闲标记（`int`）。每次 `proxyProgress()` 开始先置 `1`，只要本轮真正推进了任何一步（发包、收包、Flush、更新 `head/tail`）就清 `0`；若 `active` 里所有任务都 `idle == 1`，进度线程会适度让出 CPU 或阻塞等待新工单以节省空转功耗！',
        'next': '双重用途的单链表指针（`struct ncclProxyArgs*`）：活跃时串联在 [[ncclProxyProgressState.active]] 活跃链表中；释放后串联在 [[ncclProxyProgressState.pool]] 空闲对象链表中。',
        'nextPeer': '同一条连接（或同一共享通道队列）的**串行后继任务指针**（`struct ncclProxyArgs*`）。当前任务还没跑完时，新来的不同 `opCount` 任务就挂在 `nextPeer` 后面排队，防止乱序破坏同一队列的 `head`/`tail` 步数顺序！',
        'proxyAppendPtr': '指向连接上尾指针槽的二级指针（`struct ncclProxyArgs**`，来自 [[ncclProxyConnection.proxyAppendPtr]]）。`ProxyAppend()` 借它 O(1) 找到该连接当前最后一个排队的 `args`；当最后一个任务完成后，`removeOp()` 把 `*proxyAppendPtr` 清回 `NULL`。',
        'specifics': '特定算法的扩展参数联合体（[[ncclProxyOpSpecifics]]），目前用于向 CollNet Direct 回调传递节点分片信息。',
    },
)

N[1104] = dict(
    expect='ncclProxyPool',
    zh='ncclProxyArgs 块状内存池节点',
    brief='定义在 proxy.cc 内部的块状对象池节点，每次一次性批量分配一批 ncclProxyArgs 供进度线程零开销循环复用。',
    what=(
        '数据面进度线程每秒钟可能创建和销毁成千上万个 [[ncclProxyArgs]]，而且每个 `ncclProxyArgs` 含 64 个 [[ncclProxySubArgs]]，体积不小。'
        '为了杜绝热路径上的 `malloc/free` 碎片和锁竞争，`src/proxy.cc:45` 设计了这个极简块状池：\n'
        '每当空闲链表 [[ncclProxyProgressState.pool]] 空了，`allocateArgs()` 就一口气 `calloc` 一个 `ncclProxyPool`（头节点）加上一整批 `NCCL_PROXY_POOL_SIZE` 个连续的 `ncclProxyArgs`（`elems`），把它们串进空闲链表，并把该池块头插到 [[ncclProxyProgressState.pools]] 方便退出时整块回收！'
    ),
    life='在 `allocateArgs()`（`src/proxy.cc:202-222`）按需扩容分配并挂入 `state->pools`；在 `ncclProxyProgressDestroy()`（`src/proxy.cc:980`）遍历链表逐块释放 `elems` 和池节点本身。',
    m={
        'next': '指向下一个已分配的块状内存池节点（`struct ncclProxyPool*`），将所有历史扩容出来的内存块串成单链表，确保销毁时无内存泄漏。',
        'elems': '指向本池块一次性批量分配的 [[ncclProxyArgs]] 连续数组首地址（`struct ncclProxyArgs*`，共 `NCCL_PROXY_POOL_SIZE` 个元素）。空闲时各元素用自身的 `next` 挂进 `state->pool`。',
    },
)

# ==============================================================================
# 第三部分：跨进程共享内存工单投递管道（ncclProxyOpsPool / ncclProxyOps）
# ==============================================================================

N[1026] = dict(
    expect='ncclProxyOpsPool',
    zh='跨进程共享内存工单池',
    key=True,
    brief='映射在 /dev/shm/nccl-XXXXXX 里的生产者-消费者共享内存队列，承载同机所有进程主线程向某张 GPU 进度线程高速投递的 ncclProxyOp 工单。',
    what=(
        'NCCL 支持 **单机多进程（每进程管 1 张 GPU）** 也支持 **单进程多线程（每线程管 1 张 GPU）**，而且有时 rank A 还需要向同机另一进程 rank B 的 Proxy 投递数据工单！'
        '如果每次发包都走 TCP Socket，延迟太高了。因此每个 Proxy 进度线程都在 `/dev/shm/nccl-XXXXXX` 建一块跨进程共享内存，布局就是 `ncclProxyOpsPool`：\n\n'
        '- **固定数组槽位 `ops[MAX_OPS_PER_PEER * MAX_LOCAL_RANKS]`**：每张同机 rank 独占一段预分配好的 [[ncclProxyOp]] 槽位，避免跨进程互相踩踏；\n'
        '- **无锁回收栈 `freeOps[MAX_LOCAL_RANKS]`**：进度线程消费完某 rank 的工单后，用原子 CAS 把下标插回对应 `freeOps[tpLocalRank]`；主线程槽位用完时，用一次原子 `__atomic_exchange_n(..., -1)` 一把抢回全部已回收槽位！\n'
        '- **跨进程互斥锁 + 条件变量 `mutex` / `cond`**：初始化了 `PTHREAD_PROCESS_SHARED` 属性，主线程攒好一批工单后调用 `ncclProxyPost()`（`proxy.cc:468`）极短暂加锁，把批次尾接到 `nextOps`/`nextOpsEnd`，如果队列原为空就发 `cond` 唤醒休眠中的进度线程！'
    ),
    life='由服务端 `proxyProgressInit()`（`src/proxy.cc:1360-1394`）通过 `ncclShmOpen()` 创建并初始化跨进程锁与空闲链；同机客户端在 `ncclProxyConnect()`（`src/proxy.cc:1160`）打开同一路径映射到本地；退出时由服务端 `ncclProxyShmUnlink()` + `proxyOpsFree()` 及客户端 `ncclShmClose()` 销毁。',
    analogy='就像写字楼大堂的“跨公司智能快递柜”：每家公司（每个 `tpLocalRank`）有自己固定的一排空柜子编号（`freeOps[i]`）；寄件人装好包裹（`ops[idx]`）后在登记簿（`nextOps`/`nextOpsEnd`）上刷一下卡按门铃（`cond`），快递员一次全取走，空出柜子再原子返还编号！',
    m={
        'ops': '存放全部 [[ncclProxyOp]] 工单的固定大小二维展平数组（`struct ncclProxyOp[MAX_OPS_PER_PEER * MAX_LOCAL_RANKS]`）。因为映射在不同进程虚拟地址不同，节点间统一用整型数组下标（`op->next`）而不是指针来链接。',
        'nextOps': '当前待进度线程消费的**待处理工单链表头下标**（`int`，`-1` 表示队列为空）。`ncclProxyPost()` 在锁保护下写入，进度线程醒来后一次性摘走整条链表去处理。',
        'nextOpsEnd': '待处理工单链表的**尾节点下标**（`int`）。有了尾下标，主线程多次并发 `ncclProxyPost()` 追加新批次时可以 O(1) 直接接到队尾而不用遍历链表。',
        'freeOps': '长度为 `MAX_LOCAL_RANKS` 的**按发起者分桶的空闲槽位链表头下标数组**（`int[MAX_LOCAL_RANKS]`，`-1` 表示暂无归还）。进度线程用完某 rank 的工单后原子归还到 `freeOps[tpLocalRank]`，发起者无需加互斥锁即可批量领回复用。',
        'mutex': '设置了 `PTHREAD_PROCESS_SHARED` 属性的**跨进程互斥锁**（`pthread_mutex_t`），保护 `nextOps` 和 `nextOpsEnd` 的入队与出队操作，并与 `cond` 配合使用。',
        'cond': '设置了 `PTHREAD_PROCESS_SHARED` 属性的**跨进程条件变量**（`pthread_cond_t`）。当进度线程没有活跃任务进入休眠时，主线程在 `ncclProxyPost()` 把空队列变非空后调用 `pthread_cond_signal(&pool->cond)` 立即唤醒进度线程！',
    },
)

N[1027] = dict(
    expect='ncclProxyOps',
    zh='客户端侧工单投递句柄',
    brief='主线程（客户端侧）持有的指向某目标 Proxy 共享内存工单池的本地批处理句柄，用于攒批提交 ncclProxyOp 并减少跨进程锁竞争。',
    what=(
        '在 [[ncclProxyState.proxyOps]] 数组里，每个本机 rank（`tpLocalRank`）都对应一个 `ncclProxyOps` 句柄。'
        '为什么主线程不每次生成一个 [[ncclProxyOp]] 就直接去锁 [[ncclProxyOpsPool.mutex]] 投递呢？因为一次集合调用（多通道、多方向）往往一口气产出几十上百张工单！\n\n'
        '于是 `ncclProxyOps` 在主线程本地做了一层**两级缓存 + 攒批提交（Batching）**：\n'
        '1. **本地空闲池 `freeOp`**：一次性从共享内存的 `pool->freeOps[me]` 抢回一批空闲下标放进 `freeOp`，后续分配完全无锁无原子操作！\n'
        '2. **本地待发批次 `nextOps` / `nextOpsEnd` + `count`**：`ncclLocalOpAppend()`（`src/proxy.cc:481`）先在本地把工单串起来并累加 `count`，攒满 [[env:NCCL_PROXY_APPEND_BATCH_SIZE]]（或所有工单填完后调用 `ncclProxyStart()`）时，才调一次 `ncclProxyPost()` 整批锁一次全塞进共享内存池！'
    ),
    life='数组由 `ncclProxyConnect()`（`src/proxy.cc:1132`）首次为 `sharedProxyState->proxyOps` 按 `tpLocalnRanks` 分配；每项在首次连上目标 rank 的需要进度线程的 Proxy 时通过 `ncclShmOpen()` 映射共享内存并初始化 `freeOp`；在 `ncclProxyStop()`（`src/proxy.cc:1908`）调用 `ncclShmClose()` 释放。',
    m={
        'pool': '映射到本地进程虚拟地址空间的共享内存工单池指针（[[ncclProxyOpsPool]]*），指向目标 Proxy 在 `/dev/shm` 创建的共享队列。',
        'handle': '本地打开该共享内存池得到的 NCCL 共享内存句柄（`ncclShmHandle_t`，底层为 [[shmHandleInternal]]），退出时传入 `ncclShmClose()` 解除映射。',
        'count': '当前已在本地 `nextOps`～`nextOpsEnd` 队列中攒下、尚未提交给 Proxy 进度线程的工单计数（`int`）。达到批量阈值（[[env:NCCL_PROXY_APPEND_BATCH_SIZE]]）或在 `ncclProxyStart()` 时触发一次 `ncclProxyPost()` 并清零。',
        'freeOp': '客户端本地独占缓存的空闲槽位链表头下标（`int`，`-1` 表示本地缓存已空）。只要不为 `-1`，直接 O(1) 取槽完全无需任何原子指令；为 `-1` 时才原子交换读取 `pool->freeOps[tpLocalRank]` 补货。',
        'nextOps': '当前正在本地攒批、尚未提交给共享池的工单链表头下标（`int`，`-1` 表示空批）。',
        'nextOpsEnd': '当前本地攒批工单链表的尾下标（`int`），用于新工单 O(1) 尾插以及整批提交给 `ncclProxyPost()`。',
    },
)

# ==============================================================================
# 第四部分：多通道/多进程共享 P2P 缓冲与共享网卡连接
# ==============================================================================

N[1028] = dict(
    expect='ncclProxySharedP2p',
    zh='Proxy 共享 P2P 缓冲描述符',
    brief='当开启 NCCL_NET_SHARED_BUFFERS 时，保存跨通道复用的单块大显存/主机中转缓冲池、IPC 句柄与共享挂载链表头。',
    what=(
        '在大规模多卡/多通道集群中，如果每一条通道、每一个对端连接都单独分配 4MB～8MB 的网络/P2P 中转缓冲区，显存很快就会被 NCCL 自己吃掉好几个 GB！'
        '为了“省显存”，NCCL 支持 **共享缓冲模式**（[[env:NCCL_NET_SHARED_BUFFERS]]）：把原本分散在多条通道上的独立缓冲合并成**一整块共享大缓冲池**，各通道在运行时通过 [[ncclConnFifo.offset]] 动态切块复用！\n\n'
        '`ncclProxySharedP2p` 就是服务端（挂在 [[ncclProxyPeer]] 中）管理这块共享缓冲池的元数据：记录它的显存/主机地址、总大小、引用计数、跨进程共享所需的 [[ncclIpcDesc]]，以及按通道分开的 `proxyAppend[MAXCHANNELS]` 队列尾指针。'
    ),
    life='内嵌在 [[ncclProxyPeer.send]] / `recv` 中，由 `net.cc` 的 `sendProxySharedInit()` / `recvProxySharedInit()`（通过 `ncclProxyMsgSharedInit` RPC）按需分配并递增 `refcount`；所有共享连接断开后引用计数归零时释放显存/主机缓冲。',
    m={
        'refcount': '当前正在共享这块缓冲池的连接引用计数（`int`）。每次有新连接接入该共享池加 1，连接释放时减 1，归零后才真正释放 `cudaBuff` / `hostBuff`。',
        'size': '共享缓冲池的总字节大小（`size_t`），通常由所有共享通道所需的协议缓冲上限计算得出。',
        'cudaBuff': '共享缓冲池在 **GPU 显存** 上的基地址（`char*`）。在 GPUDirect RDMA（网卡直通显存）模式下，所有共享通道直接从此显存池按动态偏移收发数据。',
        'hostBuff': '共享缓冲池在 **CPU 锁页主机内存** 上的基地址（`char*`）。在不支持 GDR（数据需经主机内存中转）的模式下使用。',
        'ipcDesc': '该共享缓冲区的跨进程 IPC 共享描述符（[[ncclIpcDesc]]，支持 legacy `cudaIpcMemHandle_t` 和现代 `cuMem` 句柄），用于同机不同进程间共享这块显存或主机缓冲。',
        'proxyAppend': '长度为 `MAXCHANNELS` 的 [[ncclProxyArgs]] 尾指针数组（`struct ncclProxyArgs*[MAXCHANNELS]`）。开启共享缓冲后，同一通道上共用该缓冲池的多条连接把自己的 [[ncclProxyConnection.proxyAppendPtr]] 都指向这里的 `proxyAppend[channelId]`，从而自动在进度线程中合并成批推进！',
    },
)

N[1029] = dict(
    expect='ncclProxyPeer',
    zh='同机对端共享 P2P 缓冲对',
    brief='按同机 rank（tpLocalRank）索引的一对共享缓冲描述符，分别管理发送方向和接收方向的 ncclProxySharedP2p。',
    what=(
        '挂在 [[ncclProxyProgressState.localPeers]] 数组下（按同机 `tpLocalRank` 索引）。'
        '因为发送方向和接收方向的缓冲池生命周期、显存/主机位置以及 `proxyAppend` 合并队列都是完全独立的，'
        '所以 `ncclProxyPeer` 非常清爽地把两者分成对称的 `send` 和 `recv` 两个 [[ncclProxySharedP2p]] 字段。'
    ),
    life='在 `net.cc` 的 `sendProxySharedInit` / `recvProxySharedInit` 首次针对某 `tpLocalRank` 初始化共享缓冲时按需 `ncclCalloc` 分配并挂到 `progressState.localPeers[tpLocalRank]`，退出时随共享缓冲销毁。',
    m={
        'send': '发送方向的共享缓冲描述符（[[ncclProxySharedP2p]]），供所有发往外部网络且共享本 rank 缓冲池的发送连接复用。',
        'recv': '接收方向的共享缓冲描述符（[[ncclProxySharedP2p]]），供所有从外部网络接收且共享本 rank 缓冲池的接收连接复用。',
    },
)

N[1030] = dict(
    expect='ncclSharedNetComms',
    zh='共享底层网卡连接缓存',
    brief='当开启 NCCL_NET_SHARED_COMMS 时，按（通道, 目标 rank）缓存可复用的底层网卡 sendComm / recvComm，避免大规模集群下 RDMA QP 数量爆炸。',
    what=(
        '在万卡集群或大量使用 `ncclCommSplit` 切分子通信器的场景下，如果每个子通信器的每条连接都单独向 InfiniBand 网卡建一条新的 QP（Queue Pair），网卡片上缓存很快就会爆掉，导致严重的性能断崖！\n\n'
        '开启 [[env:NCCL_NET_SHARED_COMMS]] 后，[[ncclProxyProgressState.netComms]] 维护一张二维表 `netComms[channelId][tpRank]`，每个格子就是一个 `ncclSharedNetComms`：'
        '第一条到目标 `(channelId, tpRank)` 的连接建立好底层网卡 `sendComm` / `recvComm` 后把它存进这里并加引用计数；后续同通道到同一对端的其他连接直接复用现成网卡连接，不再新建 QP！\n\n'
        '为了防止两条连接**同时**在异步非阻塞 `connect`/`accept` 握手期间互相踩踏，它还专门用 `activeConnect` 和 `activeAccept` 做了轻量级“握手占用锁”。'
    ),
    life='按需在 `src/transport/net.cc`（`sendProxyConnect` / `recvProxyConnect`）分配并挂入 `proxyState->progressState.netComms[channelId]`，随 `sendRefCount` / `recvRefCount` 增减管理底层网卡句柄，引用归零时关闭网卡连接。',
    m={
        'activeConnect': '长度为 `MAXCHANNELS` 的发送建连占位数组（`int[MAXCHANNELS]`，`src/transport/net.cc:837-840`）。存入 `(tpLocalRank + 1)` 表示该通道当前正有某个本机 rank 在执行异步 `ncclNet->connect()`，其他同时到来的共享请求必须返回 `ncclInProgress` 排队等它建好再直接复用！',
        'activeAccept': '长度为 `MAXCHANNELS` 的接收建连占位数组（`int[MAXCHANNELS]`，`src/transport/net.cc:1004-1008`）。存入 `(tpLocalRank + 1)` 表示该通道当前正有某个本机 rank 在执行异步 `ncclNet->accept()`，避免重复 accept 同一监听连接。',
        'sendComm': '长度为 `MAXCHANNELS` 的底层网卡发送句柄数组（`void*[MAXCHANNELS]`），存放由 `ncclNet->connect()` 创建、可供多条连接复用的 `netSendComm`。',
        'recvComm': '长度为 `MAXCHANNELS` 的底层网卡接收句柄数组（`void*[MAXCHANNELS]`），存放由 `ncclNet->accept()` 创建、可供多条连接复用的 `netRecvComm`。',
        'sendRefCount': '长度为 `MAXCHANNELS` 的发送网卡句柄引用计数数组（`int[MAXCHANNELS]`）。每多一条连接复用 `sendComm[c]` 就加 1，断开时减 1，归零后调 `ncclNet->closeSend()` 真正关闭。',
        'recvRefCount': '长度为 `MAXCHANNELS` 的接收网卡句柄引用计数数组（`int[MAXCHANNELS]`）。每多一条连接复用 `recvComm[c]` 就加 1，断开时减 1，归零后调 `ncclNet->closeRecv()` 真正关闭。',
    },
)

# ==============================================================================
# 第五部分：Proxy 连接对象、连接状态机与连接池
# ==============================================================================

N[1038] = dict(
    expect='proxyConnectState',
    zh='Proxy 连接建连状态枚举',
    brief='追踪一条 ncclProxyConnection 从未初始化到完成网卡/传输握手的 5 阶段状态机，支撑非阻塞建连与预建连（Preconnect）复用。',
    what=(
        '一条 Proxy 连接并不是一步就建好的，而是沿着一系列控制面 RPC 逐步推进：'
        '`ncclProxyMsgInit` →（可选）`ncclProxyMsgSharedInit` → `ncclProxyMsgSetup` → `ncclProxyMsgConnect`。\n\n'
        '[[ncclProxyConnection.state]] 用这个枚举配合原子 `RELEASE/ACQUIRE` 存储记录当前进展：'
        '一方面在 `ncclProxyFreeConnections()`（`src/proxy.cc:1089`）销毁时判断哪些连接真正初始化过需要调用 `proxyFree`；'
        '另一方面在 `net.cc:1131,1176` 的 NVB 预建连（Preconnect）路径中，区分当前连接是刚做完共享初始化（`connSharedInitialized`）还是已经完全连通（`connConnected`），避免重复释放或误用未就绪资源。'
    ),
    life='初值为 `connUninitialized`，在 `proxyConnInit()`（`proxy.cc:1438`）和 `proxyProgressAsync()`（`proxy.cc:1497,1513,1515`）中随各阶段 RPC 完成逐级原子推进。',
    m={
        'connUninitialized': '未初始化状态（值 `0`）。刚从 [[ncclProxyConnectionPool]] 分配清零时的初始值；销毁扫描时若仍处于此状态则直接跳过不调 `proxyFree`。',
        'connInitialized': '基础初始化完成（值 `1`）。收到 `ncclProxyMsgInit` 后，已绑好 `transport`、`send` 方向、`tcomm` 虚表及（如需）进度线程，但尚未分配共享缓冲或传输资源。',
        'connSharedInitialized': '共享资源初始化完成（值 `2`）。执行完 `ncclProxyMsgSharedInit`（`tcomm->proxySharedInit`）后进入此态，常用于 NVB 预建连及共享缓冲准备完毕的标记（`net.cc:1131,1176`）。',
        'connSetupDone': '本地 Setup 阶段完成（值 `3`）。执行完 `ncclProxyMsgSetup`（`tcomm->proxySetup`，如网卡 `listen` 并生成本地握手句柄）后进入此态，正等待主线程通过 Bootstrap 交换回对端信息。',
        'connConnected': '完全建连就绪状态（值 `4`）。执行完 `ncclProxyMsgConnect`（`tcomm->proxyConnect`，如完成 RDMA `connect`/`accept` 与缓冲映射）后进入此态，可正式投入数据收发和内存注册！',
        'numConnStates': '连接状态总数哨兵值（值 `5`），用于数组界限或状态合法性校验。',
    },
)

N[1039] = dict(
    expect='ncclProxyConnection',
    zh='Proxy 服务端单向连接对象',
    key=True,
    brief='Proxy 后台线程持有的单向传输连接实体，串联起传输层虚表 tcomm、传输私有资源 transportResources、控制 Socket 与进度队列挂载点。',
    what=(
        '前面第 5 章和第 9 章里，主线程一侧持有的是 [[ncclConnector]]（内含 [[ncclProxyConnector]]）；'
        '而站在后台 Proxy 线程这一侧，与之遥相呼应的实体就是 **`ncclProxyConnection`**！\n\n'
        '当主线程通过 `ncclProxyConnect()` 发来 `ncclProxyMsgInit` 时，Proxy 服务端在 [[ncclProxyConnectionPool]] 里分配一个 `ncclProxyConnection`，把指针通过 [[ncclProxyInitResp.connection]] 返回给主线程存进 `proxyConn.connection`。'
        '此后无论主线程发控制 RPC（Setup/Connect/Register）还是往共享内存池塞数据工单（[[ncclProxyOp.connection]]），全凭这个指针精准定位到 Proxy 端的这条连接，直达 `tcomm` 虚表回调和底层 `transportResources`（如 `sendNetResources` / `p2pShmProxyInfo` / `shmProxyInfo`）！'
    ),
    life='由 `proxyConnInit()`（`src/proxy.cc:1415`）从服务线程栈上的 [[ncclProxyConnectionPool]] 分配并初始化；在整个通信器存续期驻留内存；服务线程退出时由 `ncclProxyFreeConnections()`（`src/proxy.cc:1080`）逐一调用 `tcomm->proxyFree()` 清理并整池释放。',
    analogy='就像银行柜台后为每位 VIP 客户建立的“专属业务档案袋”：袋子外面标着存款还是取款（`send`）、走哪条结算渠道（`transport` / `tcomm`）、开户进度到哪步了（`state`），里面装着具体的网银凭证和保险箱钥匙（`transportResources` / `mhandles`）。',
    sections={
        'send': '① 方向、传输层标识与本地拓扑属性',
        'sock': '② 控制面通信 Socket 与传输层回调虚表',
        'proxyAppend': '③ 数据面进度队列挂载点与传输层私有资源',
        'state': '④ 连接状态机、CollNet 共享池与进度需求标志',
    },
    m={
        'send': '传输方向标志（`int`：`1` 表示发送连接 `proxySend`，`0` 表示接收连接 `proxyRecv`），决定绑定 `ncclTransports[transport]->send` 还是 `->recv` 虚表。',
        'transport': '所属传输层在全局 `ncclTransports[]` 表中的索引编号（`int`：`TRANSPORT_P2P`、`TRANSPORT_SHM`、`TRANSPORT_NET`、`TRANSPORT_COLLNET` 或 `TRANSPORT_PROFILER`）。',
        'shared': '是否启用共享缓冲/共享队列模式（`int`，`0` 独享，`1` 共享）。为 `1` 时，`ProxyAppend()`（`src/proxy.cc:437`）允许把同一次 `opCount` 的多个通道工单合并进同一个 [[ncclProxyArgs]] 的 `subs[]` 中批量处理。',
        'tpLocalRank': '发起该连接的客户端在本物理节点上的顶层本地 rank 编号（`int`），用于索引 `progressState.localPeers[tpLocalRank]` 以及写日志。',
        'sameProcess': '客户端与本 Proxy 服务端是否位于**同一个操作系统进程**中（`int`，`1` 同进程，`0` 跨进程）。同进程下许多缓冲区可直接解引用指针，跨进程则需走 IPC / `cuMem` 映射。',
        'sock': '指向发起该连接的本机客户端 [[ncclProxyLocalPeer.sock]] 的控制面 TCP Socket 指针（[[ncclSocket]]*），`proxyProgressAsync()` 完成异步控制操作后直接往这个 Socket 回发 [[ncclProxyRpcResponseHeader]]。',
        'tcomm': '指向第 9 章单向传输操作虚表 [[ncclTransportComm]] 的指针（在 `proxyConnInit()` 根据 `transport` 与 `send` 绑定），提供 `proxySharedInit`、`proxySetup`、`proxyConnect`、`proxyFree`、`proxyProgress`、`proxyRegister`、`proxyDeregister` 全部 7 个代理回调！',
        'proxyAppend': '独享模式下的进度队列尾指针槽（`struct ncclProxyArgs*`）。当本连接不与其他连接共享队列时（如 `p2p.cc:697`、`profiler.cc:12` 或非共享 `net.cc`），`proxyAppendPtr` 就直接指向这里的 `&connection->proxyAppend`。',
        'proxyAppendPtr': '指向当前生效的进度队列尾指针槽的二级指针（`struct ncclProxyArgs**`）。独享时指自己内部的 `&proxyAppend`，共享缓冲时指向 [[ncclProxySharedP2p.proxyAppend]] 对应通道槽，实现一套代码同时兼容独享排队与共享合批！',
        'transportResources': '指向具体传输层私有资源结构体的不透明指针（`void*`），例如 `net.cc` 的 `sendNetResources`/`recvNetResources`、`p2p.cc` 的 `p2pShmProxyInfo`、`shm.cc` 的 `shmProxyInfo`、`coll_net.cc` 的 `collNetSendResources` 等，由 `proxySetup` 分配、`proxyFree` 释放。',
        'netDeviceHandle': '指向网络设备卸载句柄（[[ncclNetDeviceHandle_v7_t|ncclNetDeviceHandle_t]]*）的指针，供支持 GPU 直接解包（如 `NCCL_NET_DEVICE_UNPACK`）等硬件卸载特性的网卡插件在建连时填回并透传给 GPU。',
        'mhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3，对应 LL / LL128 / Simple）的网卡内存注册句柄数组（`void*[3]`），缓存本连接三种协议内部缓冲区的 RDMA MR 句柄，避免每次发收重复查表。',
        'state': '当前连接的建连状态机值（[[proxyConnectState]]，从 `connUninitialized` 逐级推进到 `connConnected`），全程原子读写以确保多线程可见性。',
        'collNet': '指向第 9 章 [[ncclCollNetSharedRes]] 的指针（`struct ncclCollNetSharedRes*`），仅 CollNet 连接使用，用来访问跨通道共享的在网归约缓冲池和元数据。',
        'needsProxyProgress': '整型标志（`int`），指示这条连接在数据面是否真正需要 Proxy 进度线程参与推进（例如某些支持完全 GPU 直驱卸载的网络或非 CE 机内连接可置 `0` 以省去主线程投递开销，`net.cc:510,587`）。',
    },
)

N[1105] = dict(
    expect='ncclProxyConnectionPool',
    zh='Proxy 连接分块对象池',
    brief='定义在 proxy.cc 内部的分块连接分配器，按固定块大小（banks）批量分配 ncclProxyConnection，并在服务线程退出时统一遍历清理。',
    what=(
        '一个多通道、多对端的大规模通信器里，单个 Proxy 服务线程可能需要同时管理成百上千条 [[ncclProxyConnection]]。'
        '`ncclProxyConnectionPool` 住在 `ncclProxyService()`（`src/proxy.cc:1614`）的栈上，采用“二级数组分块池”策略：\n'
        '每次当前块用满（`offset == NCCL_PROXY_CONN_POOL_SIZE`），`ncclProxyNewConnection()` 就扩容 `pools` 指针数组（`banks++`），新分配一整块 `NCCL_PROXY_CONN_POOL_SIZE` 个连续的 `ncclProxyConnection` 并把 `offset` 归零。'
        '这样既保证已有连接的指针地址**永远不会因为 `realloc` 而失效**（极其关键，因为客户端已把裸指针存进了 `proxyConn.connection`！），又能在服务退出时用两层简单 `for` 循环把所有连接全部安全 `proxyFree`！'
    ),
    life='作为局部变量建在 `ncclProxyService()`（`src/proxy.cc:1614`）栈上；在建连过程中由 `ncclProxyNewConnection()`（`src/proxy.cc:1051`）按需扩容；服务线程退出末尾由 `ncclProxyFreeConnections()`（`src/proxy.cc:1080`）释放全部连接和池内存。',
    m={
        'pools': '二级指针数组（`struct ncclProxyConnection**`，长度为 `banks`），每一项 `pools[b]` 指向一整块连续分配的 `NCCL_PROXY_CONN_POOL_SIZE` 个 [[ncclProxyConnection]] 数组。',
        'banks': '当前已分配的连接内存块总数（`int`）。每次当前块耗尽就加 1 并新 `calloc` 一块，连接逻辑编号 `id` 与位置满足 `bank = id / 块大小`、`idx = id % 块大小`。',
        'offset': '当前最新那一块（`pools[banks - 1]`）中下一个待分配的槽位偏移下标（`int`）。初始设为 `NCCL_PROXY_CONN_POOL_SIZE` 以触发首次分配，每分配一条连接自增 1。',
    },
)

# ==============================================================================
# 第六部分：控制面异步 RPC 协议与 UDS 报文结构
# ==============================================================================

N[1041] = dict(
    expect='ncclProxyMsgType',
    zh='Proxy 控制面 RPC 消息类型枚举',
    key=True,
    brief='定义主线程与 Proxy 控制线程/UDS 线程之间的 12 种控制面指令编号，涵盖连接初始化、建连握手、内存注册、UDS 传 fd 及优雅停机。',
    what=(
        '主线程通过本机 TCP Socket（`ncclProxyCallAsync` / `ncclProxyCallBlocking`）或 UDS（`ncclProxyCallBlockingUDS`）向后台 Proxy 发号施令时，'
        '报文的第一个整型字段就是 `ncclProxyMsgType`！\n\n'
        '这 12 个指令清晰划分为 4 组：\n'
        '1. **建连四部曲（1～4）**：`Init`（建连接对象与进度线程）→ `SharedInit`（建共享缓冲）→ `Setup`（本地准备）→ `Connect`（对端握手）；\n'
        '2. **内存零拷贝注册（11～12）**：`Register`（向网卡/IPC 注册用户显存）与 `Deregister`（解注册）；\n'
        '3. **跨进程 `cuMem` UDS 通道（9～10）**：`GetFd`（由句柄导出并回传 POSIX fd）与 `QueryFd`（查询对端 fd 映射）；\n'
        '4. **生命周期停机（6, 8）与预留值（5, 7）**：`Close`（关闭单个客户端连接）和 `Stop`（通知本卡 Proxy 服务退出）；`Start` 和 `Abort` 在 2.28.9 中为预留枚举值。'
    ),
    life='由主线程在发起 `ncclProxyCallAsync()`、`ncclProxyCallBlocking()`、`ncclProxyCallBlockingUDS()` 或 `ncclProxyStop()` 时写入报文头；服务端在 `ncclProxyService()` / `proxyProgressAsync()` / `proxyUDSRecvReq()` 中分支派发。',
    sections={
        'ncclProxyMsgInit': '① 连接建立四阶段 RPC（TCP 控制面）',
        'ncclProxyMsgStart': '② 连接关闭、服务停机与预留指令',
        'ncclProxyMsgGetFd': '③ 跨进程 cuMem fd 传递（UDS 线程）与用户内存注册',
    },
    m={
        'ncclProxyMsgInit': '初始化代理连接（值 `1`）。请求体为 [[ncclProxyInitReq]]，触发服务端 `proxyConnInit()` 分配 [[ncclProxyConnection]]，按需创建共享内存池和进度线程，并通过 [[ncclProxyInitResp]] 返回连接指针与 `/dev/shm` 后缀。',
        'ncclProxyMsgSharedInit': '初始化跨通道共享资源（值 `2`）。请求体携带通道数 `nChannels`，触发 `tcomm->proxySharedInit()` 分配共享缓冲池（[[ncclProxySharedP2p]]）并将连接状态推进至 `connSharedInitialized`。',
        'ncclProxyMsgSetup': '执行传输层 Proxy 侧 Setup（值 `3`）。触发 `tcomm->proxySetup()`（如网卡 `listen`、CE 缓冲分配等），把本地连接信息填入 `respBuff` 返回给主线程，完成后推进至 `connSetupDone`。',
        'ncclProxyMsgConnect': '执行传输层 Proxy 侧 Connect（值 `4`）。主线程把经 Bootstrap 换来的对端信息装入 `reqBuff` 发给 Proxy，触发 `tcomm->proxyConnect()` 完成底层握手（支持异步重试返回 `done = 0`），完成后推进至 `connConnected`。',
        'ncclProxyMsgStart': '历史/预留启动指令（值 `5`）。经核实 NCCL 2.28.9 源码，数据面启动已改由共享内存池 `ncclProxyPost()` 的条件变量直接唤醒，此枚举值仅在 `proxy.h:406` 保留，未在 `src/` 中收发。',
        'ncclProxyMsgClose': '关闭客户端控制连接（值 `6`）。在 `ncclProxyStop()`（`proxy.cc:1919`）销毁时，主线程向同机其他 rank 的 Proxy 发送此消息，通知对方 `ncclProxyService` 安全关闭对应的 `peers[s].sock` 并递减 `npeers`。',
        'ncclProxyMsgAbort': '历史/预留中止指令（值 `7`）。经核实 NCCL 2.28.9 源码，异常中止已改由共享原子变量 `proxyState->abortFlag` 直接广播，此枚举值仅在 `proxy.h:408` 保留，未在 `src/` 中收发。',
        'ncclProxyMsgStop': '停止本卡 Proxy 服务线程（值 `8`）。在 `ncclProxyStop()`（`proxy.cc:1897`）中由本卡主线程发给自己监听的 `listenSock`，使 `ncclProxyService` 把 `stop` 切为 `PROXY_STOP`（并在 `npeers` 归零后退出）。',
        'ncclProxyMsgGetFd': '通过 UDS 请求导出并回传 `cuMem` POSIX 文件描述符（值 `9`）。用于同机跨进程 `cuMem` 显存/主机内存共享：服务端 `proxyGetFd()` 对请求中的 `CUmemGenericAllocationHandle` 调 `cuMemExportToShareableHandle`，再经 UDS `SCM_RIGHTS` 把 fd 送回请求进程。',
        'ncclProxyMsgQueryFd': '通过 UDS 查询跨进程注册内存的远端 fd（值 `10`）。远端主线程带一个 fd 发给本卡 UDS 线程，内核自动把该 fd 翻译成本进程里的有效 fd 号（`rmtFd`），`proxyQueryFd()` 再把这个整数编号回传，供后续向本卡 Proxy 注册用户内存时使用！',
        'ncclProxyMsgRegister': '向 Proxy 请求注册用户显存/缓冲区（值 `11`）。触发 `tcomm->proxyRegister()`（如向 RDMA 网卡注册用户显存 MR，或完成 P2P IPC/cuMem 句柄导入），把注册句柄或映射地址经 `respBuff` 返回。',
        'ncclProxyMsgDeregister': '向 Proxy 请求解注册用户显存/缓冲区（值 `12`）。触发 `tcomm->proxyDeregister()` 释放对应的网卡 MR 或跨进程显存映射，防止内存泄漏。',
    },
)

N[1033] = dict(
    expect='ncclProxyAsyncOp',
    zh='服务端异步控制操作节点',
    brief='Proxy 控制服务线程把每条收到的控制 RPC 请求封装成的异步执行节点，挂在对应客户端的 asyncOps 链表上反复推进直到完成。',
    what=(
        '为什么 Proxy 控制线程处理建连请求也必须是**异步非阻塞**的？想象一个经典死锁场景：'
        'rank 0 的 Proxy 正在阻塞等 rank 1 的网卡 `accept()`，而 rank 1 的 Proxy 同时卡在等 rank 0 的另一个控制请求——一旦同步阻塞，全集群瞬间死锁！\n\n'
        '因此 `proxyServiceInitOp()`（`src/proxy.cc:1545`）收到任何一条控制 RPC 后，都会立刻把它装进一个 `ncclProxyAsyncOp` 挂到该客户端 [[ncclProxyLocalPeer.asyncOps]] 链表上；'
        '`ncclProxyService` 主循环在每次 `poll()` 醒来后遍历推进 `proxyProgressAsync()`：\n'
        '- 如果底层 `proxySetup` / `proxyConnect` 还没完成（把 `done` 设为 `0`），就立刻返回继续推进其他客户端；\n'
        '- 一旦 `done == 1`，马上通过 Socket 回发 [[ncclProxyRpcResponseHeader]] 和 `respBuff`，释放缓冲并把该 `ncclProxyAsyncOp` 从链表摘除销毁！'
    ),
    life='由 `proxyServiceInitOp()`（`src/proxy.cc:1545`）收到控制消息时分配并经 `asyncProxyOpEnqueue()` 挂入 `peer->asyncOps`；每轮由 `proxyProgressAsync()`（`src/proxy.cc:1484`）推进；完成回包后（或连接异常关闭时）经 `asyncProxyOpDequeue()` 摘链并释放 `reqBuff`/`respBuff` 及自身。',
    m={
        'type': '本条异步控制操作的消息类型编号（`int`，取值见 [[ncclProxyMsgType]]，如 `ncclProxyMsgInit`、`ncclProxyMsgSetup`、`ncclProxyMsgConnect`、`ncclProxyMsgRegister` 等）。',
        'connection': '指向本操作所作用的 [[ncclProxyConnection]] 指针（执行 `ncclProxyMsgInit` 时初始为 `NULL`，在 `proxyConnInit()` 创建后回填）。',
        'reqSize': '请求载荷 `reqBuff` 的字节长度（`int`），由服务端从客户端控制 Socket 报文头读出。',
        'respSize': '期望返回给客户端的响应载荷 `respBuff` 字节长度（`int`），服务端提前按此大小分配 `respBuff` 供传输回调填写。',
        'reqBuff': '存放请求参数的堆缓冲区指针（`char*`，大小为 `reqSize`），存放如 [[ncclProxyInitReq]]、[[ncclConnect]] 或内存注册描述信息；操作结束后释放。',
        'respBuff': '存放响应结果的堆缓冲区指针（`char*`，大小为 `respSize`），由 `proxySetup`/`proxyConnect`/`proxyRegister` 填写，回发给客户端后释放。',
        'opId': '客户端生成的本次 RPC 唯一标识令牌（`void*`，通常是客户端某对象或栈变量地址）。服务端不解引用它，只在完成后原封不动塞进 [[ncclProxyRpcResponseHeader.opId]] 回传，让客户端认领对应回包！',
        'next': '链表下一节点指针（`struct ncclProxyAsyncOp*`），串联同一个 [[ncclProxyLocalPeer]] 正在并行推进的多条异步控制操作。',
    },
)

N[1032] = dict(
    expect='ncclExpectedProxyResponse',
    zh='客户端等待异步响应凭证',
    brief='主线程发起异步控制 RPC 时挂在 ncclProxyState.expectedResponses 上的“取件凭证”，用来把乱序返回的 RPC 响应准确交回对应调用者。',
    what=(
        '同一个主线程可能会连续发出多条非阻塞控制 RPC（调用 `ncclProxyCallAsync()`，比如同时向多条通道发起 `ncclProxyMsgConnect`），而服务端各条异步操作的完成顺序是不确定的！'
        '为了支持**多路复用乱序回包**，主线程每发一条请求就建一张 `ncclExpectedProxyResponse`（记住 `opId` 和用户接收缓冲区 `respBuff`）挂在 [[ncclProxyState.expectedResponses]] 链表上。\n\n'
        '当某调用者调 `ncclPollProxyResponse()` 轮询自己的 `opId` 时：如果 Socket 上先到达了**别人**的回包，它不会丢弃，而是根据回包里的 `opId` 找到链表里对应的“凭证”，把载荷拷贝进对方的 `respBuff` 并把对方的 `done` 标成 `1`！等轮到对方查询时，直接秒取结果！'
    ),
    life='由 `expectedProxyResponseEnqueue()`（`src/proxy.cc:72`）在 `ncclProxyCallAsync()` 时分配并挂入 `state->expectedResponses`；回包到达时由 `expectedProxyResponseStore()` 填入结果并置 `done = 1`；调用方取走后由 `expectedProxyResponseDequeue()` 摘链释放。',
    analogy='就像在奶茶店点单后拿到的叫号小票（`opId`）：柜台按做好的顺序随机叫号，谁先去取餐台看到别人的单做好了就顺手放到对应取餐格并打个勾（`done = 1`），轮到那个人来领时直接拿走就行。',
    m={
        'opId': '本次异步 RPC 的唯一匹配标识（`void*`），与发送请求时传给服务端的 `opId` 一致，收到 [[ncclProxyRpcResponseHeader]] 时靠比对 `opId` 精准路由。',
        'respSize': '预期响应载荷的字节数（`int`），用于校验服务端返回的 `hdr.respSize` 是否与期望相符，防止缓冲区越界。',
        'done': '响应是否已收到并落盘的布尔标记（`bool`）。初始为 `false`；当 `expectedProxyResponseStore()` 收到匹配回包并拷完数据后置为 `true`。',
        'respBuff': '由调用方（或在内部拷贝暂存）提供的响应数据缓冲区指针（`void*`），存放服务端回发的实际响应内容（如 [[ncclProxyInitResp]] 或 [[ncclConnect]]）。',
        'res': '服务端执行该控制操作后返回的 NCCL 结果码（[[ncclResult_t]]，来自 [[ncclProxyRpcResponseHeader.res]]），让调用方得知远端操作是 `ncclSuccess` 还是出错了。',
        'next': '链表下一节点指针（`struct ncclExpectedProxyResponse*`），串联在 [[ncclProxyState.expectedResponses]] 待认领链表中。',
    },
)

N[1034] = dict(
    expect='ncclProxyLocalPeer',
    zh='服务端本机客户端连接上下文',
    brief='ncclProxyService 服务线程为每一个接入控制 Socket 的本机客户端 rank 维护的会话结构体，保存其 Socket、身份编号与在途异步请求链表。',
    what=(
        '在 `ncclProxyService()`（`src/proxy.cc:1620`）的栈上，开了一个固定数组 `peers[NCCL_MAX_PROXY_CONNECTIONS]`，与 `pollfds[]` 数组按相同下标 `s` 一一对应。'
        '每当本机另一个 rank（或本 rank 自己的主线程）向 `listenSock` 发起 TCP 连接并被 `ncclSocketAccept()` 接纳后，就会占用一个空闲槽位 `peers[s]`，'
        '用这个 `ncclProxyLocalPeer` 跟踪它的连接套接字、顶层 rank 编号以及当前正在服务端并发推进的全部 [[ncclProxyAsyncOp]]！'
    ),
    life='作为栈数组元素在 `ncclProxyService()`（`src/proxy.cc:1620`）初始化；收到新连接时由 `ncclSocketAccept()` 激活并由 `proxyConnInit()` 填入 rank 身份；收到 `ncclProxyMsgClose` / `ncclProxyMsgStop` 或对端断开时关闭 `sock` 并清理残留 `asyncOps`。',
    m={
        'sock': '服务端 `accept()` 得到的与该本机客户端通信的控制面 TCP 套接字（[[ncclSocket]]），用于非阻塞接收控制指令和回发 [[ncclProxyRpcResponseHeader]]。',
        'tpRank': '该客户端在顶层父通信器中的全局 rank 编号（`int`），在收到首条 `ncclProxyMsgInit` 时由 `proxyConnInit()` 从 [[ncclProxyInitReq.tpRank]] 填入，用于报错与调试日志。',
        'tpLocalRank': '该客户端在本物理节点上的顶层本地 rank 编号（`int`，初始设为 `-1`），同样在 `proxyConnInit()` 填入，用于日志标识与本地 peer 关联。',
        'asyncOps': '该客户端当前正在服务端并发执行的所有异步控制操作链表头（[[ncclProxyAsyncOp]]*）。`ncclProxyService` 每轮循环都会遍历此链表逐个推进 `proxyProgressAsync()`。',
        'asyncOpCounter': '预留的异步操作计数整型字段（`int`）。经核实 NCCL 2.28.9 源码，当前全局活跃异步操作总数由 `ncclProxyService()` 栈上的局部变量 `asyncOpCount` 统计，此结构体成员仅在 `proxy.h:291` 声明未读写。',
    },
)

N[1035] = dict(
    expect='ncclProxyRpcResponseHeader',
    zh='控制面 RPC 响应报文头',
    brief='Proxy 控制服务线程完成一条异步操作后，通过 TCP Socket 回发给客户端的固定长度响应头，携带 opId、执行状态码与载荷字节数。',
    what=(
        '在 `proxyProgressAsync()`（`src/proxy.cc:1521-1528`）把一条 [[ncclProxyAsyncOp]] 推进完成后，服务端先发一个定长的 `ncclProxyRpcResponseHeader`，'
        '如果 `respSize > 0` 再紧跟着发 `respSize` 字节的 `respBuff` 载荷。'
        '客户端的 `ncclPollProxyResponse()` 先定长读出这个头部，凭 `opId` 在 [[ncclProxyState.expectedResponses]] 里找到对应的等待凭证，再按 `respSize` 精确读完后续载荷！'
    ),
    life='在 `proxyProgressAsync()`（`src/proxy.cc:1521`）栈上临时构造并经 `ncclSocketSend()` 发往客户端，客户端栈上 `ncclSocketRecv()` 读取解析后即丢弃。',
    m={
        'opId': '原样回传的请求标识令牌（`void*`，来自 [[ncclProxyAsyncOp.opId]]），供客户端从 [[ncclProxyState.expectedResponses]] 链表中精确匹配到对应的发起者。',
        'res': '服务端执行本次控制操作的结果码（[[ncclResult_t]]，如 `ncclSuccess` 或错误码），透传给客户端触发错误处理。',
        'respSize': '紧跟在此报文头之后发送的响应载荷字节长度（`int`）。若为 `0` 则说明本次 RPC 只有状态码没有附带数据体。',
    },
)

N[1036] = dict(
    expect='ncclIpcHdr',
    zh='UDS 跨进程 IPC 请求报文头',
    brief='通过 Unix Domain Socket（threadUDS）收发的固定尺寸 IPC 控制报文，用于跨进程请求或查询 cuMem 显存的 POSIX 文件描述符。',
    what=(
        '在开启 `cuMem` 显存管理（[[env:NCCL_CUMEM_ENABLE]]）且同机多进程运行时，普通 TCP Socket 只能传字节，传不了 Linux 内核的文件描述符（fd）。'
        '因此 NCCL 的 `ncclProxyCallBlockingUDS()`（`src/proxy.cc:1174`）和后台 UDS 线程 `ncclProxyServiceUDS()`（`src/proxy.cc:1767`）之间，通过 [[ncclIpcSocket]] 收发 `ncclIpcHdr` 报文（同时可借助辅助控制消息 `SCM_RIGHTS` 顺带捎带一个真实 fd）：\n'
        '- 当 `type == ncclProxyMsgGetFd` 时，请求方把 8 字节 `CUmemGenericAllocationHandle` 装进 `data[]`，服务端据此导出共享 fd 再经 UDS 送回；\n'
        '- 当 `type == ncclProxyMsgQueryFd` 时，请求方随报文捎带自己的 fd，服务端读取内核翻译后的本进程 `rmtFd` 整数值并回传！'
    ),
    life='请求端在 `ncclProxyCallBlockingUDS()` 栈上构造并通过 `ncclIpcSocketSendMsg()` 发送；服务端在 `proxyUDSRecvReq()`（`src/proxy.cc:1768`）栈上通过 `ncclIpcSocketRecvMsg()` 接收并解析。',
    m={
        'type': 'UDS 消息类型（`int`，取值见 [[ncclProxyMsgType]]，目前支持 `ncclProxyMsgGetFd` 和 `ncclProxyMsgQueryFd`）。',
        'rank': '发起请求的客户端顶层 rank 编号（`int`），服务端回发 fd 或查询结果时据此拼出目标 UDS 套接字地址。',
        'reqSize': '嵌入在 `data[]` 中的有效请求载荷字节数（`int`，不能超过 `NCCL_IPC_MAX_DATA_SIZE = 16` 字节，如 `GetFd` 时为 `sizeof(uint64_t) = 8`）。',
        'respSize': '调用方期望收到的响应字节数（`int`），用于校验回包长度。',
        'opId': '本次 UDS 请求的唯一哈希标识（`void*`，实际存入随机/哈希 `uint64_t`），服务端把 `hash ^ 1` 和 `hash` 作为临时回复通道的 UDS 命名后缀，确保多线程并发发 UDS 请求绝不串台！',
        'data': '长度为 `NCCL_IPC_MAX_DATA_SIZE`（16 字节）的内联小载荷缓冲区（`uint8_t[16]`），直接内嵌存放诸如 64 位 `cuMem` 句柄等轻量参数，免去二次收包。',
    },
)

N[1106] = dict(
    expect='ncclProxyInitReq',
    zh='Proxy 连接初始化请求体',
    brief='定义在 proxy.cc 内部的 ncclProxyMsgInit 请求载荷，向服务端声明新连接的传输层类型、收发方向、客户端 rank 与是否同进程。',
    what=(
        '客户端首次为某条通道建立 Proxy 连接时，调用 `ncclProxyConnect()`（`src/proxy.cc:1114`）填好这个 5 字段小结构体，'
        '作为 `ncclProxyMsgInit` RPC 的请求载荷发给服务端 `proxyConnInit()`（`src/proxy.cc:1415`）。'
        '服务端靠这 5 个字段就能在连接池里把对应的 [[ncclProxyConnection]] 骨架完整搭好！'
    ),
    life='在 `ncclProxyConnect()`（`src/proxy.cc:1145`）栈上构造并经 `ncclProxyCallBlocking()` 发送；服务端在 `proxyProgressAsync()` 转交给 `proxyConnInit()` 读取，随即释放 `reqBuff`。',
    m={
        'transport': '要建立的传输层索引编号（`int`，如 `TRANSPORT_NET`、`TRANSPORT_P2P`、`TRANSPORT_SHM`、`TRANSPORT_COLLNET`、`TRANSPORT_PROFILER`）。',
        'send': '连接方向标志（`int`：`1` 表示发送方向 `proxySend`，`0` 表示接收方向 `proxyRecv`）。',
        'tpLocalRank': '客户端在本物理节点上的顶层本地 rank 编号（`int`），用于服务端定位同机共享资源与记录日志。',
        'tpRank': '客户端在顶层父通信器中的全局 rank 编号（`int`），写入服务端 [[ncclProxyLocalPeer.tpRank]]。',
        'sameProcess': '客户端与目标 Proxy 服务端是否同属一个进程（`int`，通过比对 `peerAddressesUDS` 进程哈希判定），存入 [[ncclProxyConnection.sameProcess]]。',
    },
)

N[1107] = dict(
    expect='ncclProxyInitResp',
    zh='Proxy 连接初始化响应体',
    brief='定义在 proxy.cc 内部的 ncclProxyMsgInit 响应载荷，向客户端返回服务端新分配的 ncclProxyConnection 指针以及共享内存池后缀名。',
    what=(
        '服务端 `proxyConnInit()`（`src/proxy.cc:1415`）建好连接后，把这两个极其关键的“接头暗号”装进 `ncclProxyInitResp` 回传给客户端：\n'
        '1. **`connection`**：服务端连接池里的裸指针地址，客户端存入 [[ncclProxyConnector.connection]]，后续每次发控制 RPC 或数据工单都带着它精准点名；\n'
        '2. **`devShmPath`**：如果这条连接需要数据面进度线程，服务端已经创建好了 `/dev/shm/nccl-XXXXXX` 共享内存工单池，把 6 位后缀 `XXXXXX` 填在这里，客户端立刻拼出完整路径 `ncclShmOpen()` 挂接进来！'
    ),
    life='由服务端 `proxyConnInit()`（`src/proxy.cc:1428,1435`）写入 `op->respBuff` 并经 Socket 回传，客户端在 `ncclProxyConnect()`（`src/proxy.cc:1153-1166`）栈上接收解析。',
    m={
        'connection': '服务端新分配的 [[ncclProxyConnection]] 内存地址（`struct ncclProxyConnection*`）。客户端不会去直接解引用它（跨进程时也不属于本进程地址空间），而是当作不透明句柄原样回传给服务端识别连接。',
        'devShmPath': '6 字节 `/dev/shm/nccl-XXXXXX` 共享内存工单池文件名随机后缀（`char[6]`，来自 [[ncclProxyProgressState.opsPoolShmSuffix]]）。仅当该连接需要 `proxyProgress` 线程时才有效填充。',
    },
)

# ==============================================================================
# 第七部分：辅助与内部枚举（proxyMode / proxy.cc 匿名方向与停机状态枚举）
# ==============================================================================

N[1040] = dict(
    expect='proxyMode',
    zh='历史 Proxy 模式枚举（预留）',
    brief='定义在 proxy.h 中的 3 值枚举（proxyRing / proxyFrom / proxyTo），在 NCCL 2.28.9 源码中已被更细粒度的 ncclPattern_t 取代。',
    what=(
        '早期版本的 NCCL 曾打算用简单的三值枚举区分环形、发起点和收终点三种代理模式。'
        '经核实 NCCL 2.28.9 完整源码，当前所有代理拓扑判断已全面升级为 16 值的 [[ncclPattern_t]]，'
        '`enum proxyMode` 及其三个枚举值仅保留在 `src/include/proxy.h:388-392` 的头文件声明中，未在任何 `.cc` 源文件中使用。'
    ),
    life='头文件静态枚举声明，NCCL 2.28.9 运行时未引用。',
    m={
        'proxyRing': '环形双向代理模式（值 `0`），历史保留枚举值，2.28.9 中对应语义已由 [[ncclPattern_t.ncclPatternRing]] 替代。',
        'proxyFrom': '从指定源发起的流水线代理模式（值 `1`），历史保留枚举值，2.28.9 中对应语义已由 [[ncclPattern_t.ncclPatternPipelineFrom]] 替代。',
        'proxyTo': '汇向指定终点的流水线代理模式（值 `2`），历史保留枚举值，2.28.9 中对应语义已由 [[ncclPattern_t.ncclPatternPipelineTo]] 替代。',
    },
)

N[1103] = dict(
    expect='匿名枚举@proxy.cc:27',
    zh='Proxy 收发方向内部枚举',
    brief='定义在 proxy.cc 顶部的内部二值匿名枚举（proxyRecv = 0、proxySend = 1），用来清晰区分工单针对接收侧还是发送侧连接。',
    what=(
        '在 `src/proxy.cc` 内部，像 `NeedProxy()`、`SaveProxy()`、`ncclProxySaveColl()` 等辅助函数频繁需要区分“当前是在处理接收方向（`peerComm->recv`）还是发送方向（`peerComm->send`）”。'
        '直接写魔数 `0` 和 `1` 极易看混，因此文件顶部第 27 行定义了这个匿名枚举 `proxyRecv = 0`、`proxySend = 1`，使源码可读性一目了然。'
    ),
    life='编译期常量，仅在 `src/proxy.cc` 翻译单元内部使用（行 27–660）。',
    m={
        'proxyRecv': '接收方向常量（值 `0`）。传入 `SaveProxy()` 时表示选取 `peerComm->recv[connIndex]`（接收连接）来投递 [[ncclProxyOp]] 工单。',
        'proxySend': '发送方向常量（值 `1`）。传入 `SaveProxy()` 时表示选取 `peerComm->send[connIndex]`（发送连接）来投递 [[ncclProxyOp]] 工单。',
    },
)

N[1108] = dict(
    expect='匿名枚举@proxy.cc:1593',
    zh='Proxy 服务线程运行/退出状态枚举',
    brief='定义在 ncclProxyService() 正上方的 3 态匿名枚举，区分控制服务线程的正常运行、优雅停机和异常中止三种退出策略。',
    what=(
        '在 `ncclProxyService()`（`src/proxy.cc:1599-1749`）的主事件循环 `while (stop == PROXY_RUNNING || npeers > 0)` 中，'
        '局部变量 `stop` 用这 3 个状态值精细控制“什么时候才能安全退出线程”：\n'
        '- 正常情况下处于 `PROXY_RUNNING`；\n'
        '- 收到本卡主线程发来的 `ncclProxyMsgStop` 后切到 `PROXY_STOP`，但**不会立刻强退**，而是继续等到所有连过来的同机客户端（`npeers`）都发来 `ncclProxyMsgClose` 断开后才清理退场，防止别的进程访问悬空资源崩掉；\n'
        '- 若监测到全局 `abortFlag` 非零则切到 `PROXY_ABORT`，在特定 `cuMem` 模式下允许主动断开对端以防死锁！'
    ),
    life='编译期常量，仅在 `ncclProxyService()`（`src/proxy.cc:1593-1749`）主循环状态判断中使用。',
    m={
        'PROXY_RUNNING': '正常运行态（值 `0`）。服务线程持续监听 `listenSock` 接纳新客户端，并推进所有已连客户端的异步控制请求。',
        'PROXY_STOP': '优雅停机态（值 `1`）。收到本卡发来的 `ncclProxyMsgStop` 指令后进入此态，等待剩余 `npeers` 客户端陆续关闭连接归零后，再有序停止进度线程并释放全部连接池。',
        'PROXY_ABORT': '异常中止态（值 `2`）。检测到 `proxyState->abortFlag` 非零时进入此态；除等待对端一并中止外，在开启 `cuMem` 主机共享且非直连模式且 `proxyState->stop` 置位时会主动断开连接（`proxy.cc:1684`），确保进程能够脱身退出。',
    },
)
