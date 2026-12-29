# -*- coding: utf-8 -*-
"""b10_net_collnet：第 11 章（跨机网络抽象与 CollNet 在网归约传输，22 个类型、152 个成员键）。
严格对照 NCCL 2.28.9 源码（src/transport/net.cc、src/transport/coll_net.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C11': (
        '前面第 9 章讲了“机内搬运”（P2P 显存直连、SHM 共享内存、NVLS），第 10 章讲了“后台调度车间”（Proxy 三线程引擎）；'
        '而这一章（共 22 个类型）终于揭开**跨机通信（多机多卡）**的两大核心传输层实现：**`netTransport`（`src/transport/net.cc`）** 与 **`collNetTransport`（`src/transport/coll_net.cc`）**！\n\n'
        '它们是连接第 9 章 [[ncclTransportComm]] 虚表、第 10 章 [[ncclProxyConnection]] 进度线程与第 12/18 章底层网卡插件（IB / Socket / 外部插件 / SHARP）之间的**承上启下桥梁**。读懂本章抓住 **3 条主线** 就全通了：\n\n'
        '1. **主线一：跨机点对点网络传输 `net.cc`（支撑 Ring / Tree / P2P / NVLS-Tree 的跨机跳）**\n'
        '   - 主线程 `sendSetup()` / `recvSetup()` 先根据拓扑选网卡、查是否支持 GPUDirect RDMA（[[env:NCCL_NET_GDR_LEVEL]]）和是否需要 Flush，打包请求体（`net.cc` 的 `setupReq`）发给 Proxy 线程；接收端 Proxy 调 `ncclNet->listen()` 把 128 字节网络监听句柄装进 [[ncclConnect]] 经 Bootstrap 交给发送端。\n'
        '   - 随后主线程把 [[netSendConnectArgs]] / [[netRecvConnectArgs]] 发给 Proxy，触发 `sendProxyConnect()` / `recvProxyConnect()` 完成网卡 `connect` / `accept`，并把整条连接的全部运行时家当装进 **[[sendNetResources]]** 与 **[[recvNetResources]]**（挂在 [[ncclProxyConnection.transportResources]] 上）！\n'
        '   - 为了统一管理“独享/共享 × 主机/显存 + GDRCopy”这 **5 种内存库（Bank）**，并把 CPU 视角和 GPU 视角的双地址干净传回主线程，NCCL 发明了一套极其精巧的 **32 位高三位编码位图**（`connectMap` + `connectMapMem`）：支持同进程零拷贝、跨进程 SHM/IPC/cuMem 映射、[[env:NCCL_NET_SHARED_BUFFERS]] 共享缓冲和 [[env:NCCL_GDRCOPY_SYNC_ENABLE]] / [[env:NCCL_GDRCOPY_FLUSH_ENABLE]] 极速门铃与刷盘！\n'
        '   - 运行时，第 10 章进度线程持续回调 `sendProxyProgress` / `recvProxyProgress`，利用 [[sendNetResources]] / [[recvNetResources]] 的控制面指针、RDMA `mhandles` 和 `step` 推进收发；用户显存零拷贝注册（UBR / CUDA Graph 注册）则经 [[netRegInfo]] 与 [[ncclNetCleanupCallback]] 管理 MR 注册与自动解注册。\n'
        '2. **主线二：在网集合归约传输 `coll_net.cc`（SHARP 等智能交换机硬件聚合）**\n'
        '   - 与 `net.cc` 的点对点发收不同，CollNet（由 [[env:NCCL_COLLNET_ENABLE]] 开启）是让各节点的代理卡把数据直接发给支持在网归约的交换机（如 NVIDIA SHARP），由交换机做完归约再直接广播回来！\n'
        '   - 多通道之间共享同一块网卡的 CollNet 监听与通信句柄（保存在 [[sharedResources]] 中并按网卡设备号做引用计数）；建连时由 [[collNetRecvConnectInfo]] 收集全集群监听句柄，再由 [[collNetConnectArgs]] 喂给 `recvProxyConnect()` 和 `sendProxyConnect()`，建立 **[[recvResources]]** 与 **[[sendResources]]**。\n'
        '   - **最精妙的协作机制（乒乓队列 [[reqSlot]]）**：一次硬件 `ireduce` / `iallgather` 同时需要发送缓冲和接收缓冲！因此同卡上先执行的 `recvProxyConnect()` 把自己建好的 `reqFifo` 和接收 `mhandles` 装进 [[collNetSendConnectInfo]] 交给 `sendProxyConnect()`；运行时接收 Proxy 和发送 Proxy 就在 [[reqSlot.turnIsSendNotRecv]] 上像打乒乓球一样接力交接！\n'
        '3. **主线三：子通信器共享与零拷贝注册清理**\n'
        '   - 当 `ncclCommSplit` 拆分出子通信器时，`ncclCollNetSetup()` 用 [[collnetShareInfo]] 通过全集群 `AllGather` 核对子通信器与父通信器的节点 Head 位置是否对齐，以决定能否零开销复用父通信器的 SHARP 资源；\n'
        '   - CollNet 用户显存零拷贝注册则由 [[collnetRegInfo]] 与 [[ncclCollnetCleanupCallback]] 负责在 CUDA Graph 销毁时自动释放 MR。\n\n'
        '**建议阅读顺序：** [[sendNetResources]] / [[recvNetResources]] → [[netSendConnectArgs]] / [[netRecvConnectArgs]] → [[netRegInfo]] / [[ncclNetCleanupCallback]] → [[sendResources]] / [[recvResources]] → [[reqSlot]] / [[sharedResources]] → [[collNetRecvConnectInfo]] / [[collNetSendConnectInfo]] / [[collNetConnectArgs]] → [[collnetShareInfo]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：跨机网络传输 net.cc 核心结构（connectMap / Resources / Args / Reg）
# ==============================================================================

N[1643] = dict(
    expect='connectMapMem',
    zh='网络传输内存库映射描述符（net.cc）',
    brief='net.cc 中单个内存库（Host/Dev/SharedHost/SharedDev/GDC）的双视角地址与跨进程共享句柄描述符。',
    what=(
        '在 `src/transport/net.cc` 中，一条跨机网络连接需要为 GPU 和 Proxy 线程准备多块内存：控制面队列（[[ncclSendMem]] / [[ncclRecvMem]]）、三种协议数据缓冲，以及可选的 GDRCopy 门铃内存。'
        '这 5 类内存（`NCCL_NET_MAP_MEMS = 5`）被统一放进 `connectMap.mems[5]` 中，每个格子就是一个 `connectMapMem`。\n\n'
        '之所以每个内存库都要同时存 `cpuPtr`、`gpuPtr` 以及 `ipcDesc` / `createDesc` / `attachDesc`，是因为在 **单机多进程且网卡跨卡代理（Proxy 在另一个进程）** 的场景下：\n'
        '- Proxy 进程分配了显存或主机共享内存后，把 `ipcDesc`（显存 IPC/cuMem 句柄）或 `createDesc`（主机 SHM 句柄）放进 `connectMapMem` 发回给主线程；\n'
        '- 主线程若与 Proxy 不在同一进程，就依据这些句柄把同一块物理内存映射进自己的地址空间，分别填入本进程可见的 `cpuPtr` 和 `gpuPtr`（并把导入句柄记在 `attachDesc` 供退出时关闭）！'
    ),
    life='内嵌在 `net.cc` 的 [[connectMap.mems]] 数组中（共 5 项），由 `sendProxyConnect` / `recvProxyConnect` 在 Proxy 侧填充 `size` / `cpuPtr` / `gpuPtr` / `ipcDesc` / `createDesc` 并经 `ncclProxyMsgConnect` 传回主线程；跨进程时主线程调用 `netMapShm` / `ncclP2pImportShareableBuffer` 映射并填 `attachDesc`；销毁时由 `sendFree` / `recvFree` 及 `sendProxyFree` / `recvProxyFree` 释放。',
    m={
        'gpuPtr': '该内存库在 **GPU 显存寻址空间（Device 侧）** 的基地址（`char*`）。对于显存库就是显存虚拟地址，对于主机锁页/SHM 内存则是映射到 GPU 页表后的设备可访问地址；主线程据此加上偏移量填进 [[ncclConnInfo.buffs]] / `head` / `tail` 交给 GPU kernel。',
        'cpuPtr': '该内存库在 **CPU 主机寻址空间（Host / Proxy 侧）** 的基地址（`char*`）。Proxy 线程用它读写控制面 `sendMem`/`recvMem` 以及向网卡注册 `regMr`（注：在 GDR 显存模式下，`cpuPtr` 同样存放显存指针供 `ncclNet->regMr(..., NCCL_PTR_CUDA)` 使用）。',
        'size': '该内存库分配的总字节大小（`int`）。由宏 `NCCL_NET_MAP_ADD_POINTER` 在规划各控制面与缓冲偏移时自动累加计算得出，再一次性整块分配以减少分配次数。',
        'ipcDesc': 'GPU 显存跨进程共享描述符（[[ncclIpcDesc]]，封装了传统 `cudaIpcMemHandle_t` 或现代 `cuMem` 共享句柄）。当 Proxy 与 GPU 主线程不在同一进程时，主线程靠它把 Proxy 分配的独享或共享显存映射到本进程。',
        'attachDesc': '客户端（主线程侧）跨进程导入主机共享内存后拿到的映射关闭句柄（`ncclShmIpcDesc_t`，底层见 [[shmIpcDesc]]）。在 `netMapShm()`（`net.cc:366`）由 `ncclShmImportShareableBuffer()` 写出，连接释放时在 `sendFree`/`recvFree`（`net.cc:615`）传给 `ncclShmIpcClose()` 解除映射。',
        'createDesc': '服务端（Proxy 侧）创建可共享主机内存时生成的导出描述符（`ncclShmIpcDesc_t`，底层见 [[shmIpcDesc]]）。在 `ncclShmAllocateShareableBuffer()`（`net.cc:371`）生成，一方面传给主线程作为导入凭据，另一方面在 Proxy 释放（`net.cc:1146`）时用于关闭销毁。',
    },
)

N[1644] = dict(
    expect='connectMap',
    zh='网络传输内存映射总表（net.cc）',
    key=True,
    brief='net.cc 中 Proxy 建连后返回给主线程的内存映射总表，用 5 个内存库 + 32 位高位编码偏移统一表达控制面与三协议缓冲的地址布局。',
    what=(
        '在 `src/transport/net.cc` 中，后台 Proxy 线程负责分配网络通信所需的控制面（[[ncclSendMem]] / [[ncclRecvMem]]）和缓冲区，但主线程需要拿到这些内存的 **GPU 可访问地址** 才能填进 [[ncclConnInfo]] 交给 GPU kernel！\n\n'
        '更棘手的是：每块区域既可能在**主机内存**也可能在**GPU 显存**（是否开启 GDRDMA），既可能是**独享**也可能是**共享**（[[env:NCCL_NET_SHARED_BUFFERS]]），而且 Proxy 和主线程还可能在不同进程！\n\n'
        'NCCL 用 `connectMap` 极其优雅地解决了这个组合爆炸问题：\n'
        '1. **`mems[5]`** 列出 5 个内存库（`0=HOSTMEM`、`1=DEVMEM`、`2=SHARED_HOSTMEM`、`3=SHARED_DEVMEM`、`4=GDCMEM`）；\n'
        '2. **`offsets`** 里每个 `uint32_t` 用**最高 3 个比特**编码“在哪一个库 + 是否有效”，**低 29 个比特**编码“库内字节偏移量”：\n'
        '   - `bit 31`（`0x80000000`）：是否共享库（`SHARED`）；\n'
        '   - `bit 30`（`0x40000000`）：是否显存库（`DEVMEM`）；\n'
        '   - `bit 29`（`0x20000000`）：是否已分配使用（`USED`，为 `0` 代表空指针 `NULL`）；\n'
        '   - `bit 28..0`（`0x1fffffff`）：相对该库基址的字节偏移（最大支持 512 MB 单库）！\n'
        '于是无论在 Proxy 侧求 `cpuPtr` 还是在主线程求 `gpuPtr`，一句宏 `NCCL_NET_MAP_GET_POINTER(map, cpu/gpu, field)` 就能全自动换算出正确指针！'
    ),
    life='作为成员内嵌在 [[sendNetResources.map]] 与 [[recvNetResources.map]] 中，同时在 `sendProxyConnect` / `recvProxyConnect` 末尾作为 `ncclProxyMsgConnect` 的响应体拷贝回主线程的 `send->transportResources` / `recv->transportResources`（本身就是一块 `connectMap`），直到 `sendFree` / `recvFree` 释放。',
    analogy='就像一张“5 栋仓库统一货位编码表”：每件货物（`sendMem`、`recvMem`、3 个协议缓冲）不直接写死绝对地址，而是写一个 32 位货位号——前 3 位标明是“几号楼（主机/显存、独享/共享）”，后 29 位标明“该楼第几号货架”，不同进程各自查表换算成自己视角的门牌号。',
    m={
        'sameProcess': '标志 Proxy 服务端与发起连接的 GPU 主线程是否位于同一进程（`int`，`1` 同进程，`0` 跨进程）。同进程且同卡可直接用原指针；同进程但跨卡（NVB 跨卡代发）需调 `cudaDeviceEnablePeerAccess`；跨进程则需走 `netMapShm` 和 `ipcDesc` 导入映射（`net.cc:449-461`）。',
        'shared': '标志本连接是否启用共享网络缓冲池（`int`，来自 [[env:NCCL_NET_SHARED_BUFFERS]]）。为 `1` 时，数据缓冲区落在 `SHARED_HOSTMEM` 或 `SHARED_DEVMEM` 库中，多条通道复用同一块大缓冲。',
        'cudaDev': '分配显存缓冲的 Proxy 所在 GPU 设备号（`int`）。在 `sendConnect` / `recvConnect`（`net.cc:450`）中，若 `map->cudaDev != comm->cudaDev`（说明借用了同机另一张离网卡更近的 GPU 做网络代理），需开启两张卡之间的 P2P 访问。',
        'mems': '长度为 `NCCL_NET_MAP_MEMS`（5）的 [[connectMapMem]] 数组，依次对应：0=独享主机内存（`HOSTMEM`）、1=独享显存（`DEVMEM`）、2=共享主机内存（`SHARED_HOSTMEM`）、3=共享显存（`SHARED_DEVMEM`）、4=GDRCopy 显存（`GDCMEM`）。',
        'offsets': '匿名结构体，打包保存 `sendMem`、`recvMem` 和三种协议缓冲区 `buffs[3]` 的 32 位编码位置信息（高 3 位标识库号与有效性，低 29 位为库内字节偏移）。',
        'offsets.sendMem': '[[ncclSendMem]] 控制面结构体在对应内存库中的 32 位编码偏移（`uint32_t`），通常位于独享 `HOSTMEM` 库中，供 Proxy 写 `head` 或 GPU 读 `head`。',
        'offsets.recvMem': '[[ncclRecvMem]] 控制面结构体在对应内存库中的 32 位编码偏移（`uint32_t`），通常位于独享 `HOSTMEM` 库中，存放 `tail` 与 8 个 [[ncclConnFifo]] 交接槽。',
        'offsets.buffs': '长度为 `NCCL_NUM_PROTOCOLS`（3，对应 LL / LL128 / Simple）的 32 位编码偏移数组（`uint32_t[3]`）。若某协议未分配（如非 GDR 或未开启 P2P LL），其 `USED` 位为 0，查表自动返回 `NULL`。',
    },
)

N[1646] = dict(
    expect='sendNetResources',
    zh='跨机网络发送端 Proxy 资源体',
    key=True,
    brief='net.cc 发送连接在 Proxy 线程侧的全部运行时家当，挂在 ncclProxyConnection.transportResources 上供 sendProxyProgress 驱动 RDMA/Socket 发送。',
    what=(
        '当某条通道的发送方向（`send`）选中 `netTransport` 时，Proxy 控制线程在 `sendProxySetup()`（`src/transport/net.cc:713`）里分配一个 `sendNetResources`，'
        '挂到 [[ncclProxyConnection.transportResources]] 上，作为整个发送连接在 Proxy 侧的“大管家”！\n\n'
        '它完整串联起建连与发包的全流程：\n'
        '1. **建连阶段（`sendProxySetup` → `sendProxyConnect`）**：记住目标网卡 `netDev`、是否启用 GDRDMA / `dma-buf`、是否共享连接/缓冲；调用 `ncclNet->connect()` 拿到 `netSendComm`（若开启 [[env:NCCL_NET_SHARED_COMMS]] 则复用 [[ncclSharedNetComms.sendComm]]）；按 [[connectMap]] 分配并向网卡注册 `buffers[3]` 得到 `mhandles[3]`，可选通过 GDRCopy 分配 `gdcSync` 低延迟同步位；\n'
        '2. **发包阶段（`sendProxyProgress`，`net.cc:1215`）**：每次 [[ncclProxyArgs]] 推进时，从 `resources->step` 接续计算 `sub->base`，轮询 `recvMem->tail` 和 `connFifo` 等待 GPU 写好数据，调 `ncclNet->isend(netSendComm, buff, size, mhandle, &request)` 提交异步发送，发完后写回 `gdcSync`（或 `sendMem->head`）释放缓冲槽给 GPU！'
    ),
    life='由 `sendProxySetup()`（`src/transport/net.cc:713`）分配并挂载到 `connection->transportResources`；在 `sendProxyConnect()` 完成网卡连接与内存注册；整个通信器运行期由 `sendProxyProgress()` 与 `sendProxyRegBuffer()` 读取和更新 `step`；销毁时由 `sendProxyFree()`（`net.cc:1126`）逐项注销 MR、关闭网卡连接并释放。',
    analogy='就像跨国物流公司里负责“出口报关和装船”的专属发货主管档案：里面装着合作船运公司合同（`netSendComm`）、码头货仓地址和报关单号（`buffers` / `mhandles`）、和工厂车间的对账单（`sendMem` / `recvMem` / `gdcSync`），以及已经发到第几批货的流水号（`step`）。',
    sections={
        'map': '① 内存映射总表、网卡发送句柄与控制面指针',
        'tpRank': '② 拓扑身份、网卡设备号与 GDR / DMA-BUF 硬件能力',
        'gdcSync': '③ GDRCopy 同步与共享通道属性',
        'buffers': '④ 三协议缓冲区、MR 句柄与步数流水号',
        'netDeviceVersion': '⑤ 网卡设备卸载（NetDevice）与单次最大传输上限',
    },
    m={
        'map': '内嵌的 [[connectMap]] 内存映射总表，记录本连接全部 5 个内存库的分配大小、双视角地址、跨进程 IPC/SHM 句柄和偏移编码。',
        'netSendComm': '底层网络插件 `ncclNet->connect()` 返回的不透明发送连接句柄（`void*`，例如 IB 插件里的 `ncclIbSendComm*` 或 Socket 插件的发送上下文），发包 `isend`、注册 `regMr`、关闭 `closeSend` 全靠它。',
        'sendMem': 'Proxy 侧可见的发送控制面 [[ncclSendMem]] 指针。若未启用 `gdcSync`，Proxy 每发完一个 step 就更新 `sendMem->head`，通知 GPU 对应的环形缓冲槽已空出可覆写。',
        'recvMem': 'Proxy 侧可见的接收控制面 [[ncclRecvMem]] 指针。GPU 每把一个 step 的数据填好，就往 `recvMem->connFifo[slot].size` 写字节数并推高 `recvMem->tail`，发送 Proxy 轮询它触发 `isend()`！',
        'tpRank': '本端在顶层父通信器中的全局 rank 编号（`int`，来自 `setupReq.tpRank`），用于日志及共享资源索引。',
        'tpLocalRank': '本端在顶层父通信器中的本机本地 rank 编号（`int`），用于定位本机共享缓冲池 [[ncclProxyProgressState.localPeers]]。',
        'tpRemoteRank': '远端接收方在顶层父通信器中的全局 rank 编号（`int`），在开启 [[env:NCCL_NET_SHARED_COMMS]] 时用来索引 [[ncclProxyProgressState.netComms]] 中对应的共享网卡连接！',
        'netDev': '经拓扑图 `ncclTopoGetNetDev()` 为本连接选定的物理网卡逻辑编号（`int`），传入 `ncclNet->getProperties()` 和 `ncclNet->connect()`。',
        'useGdr': 'GPUDirect RDMA 启用模式枚举（`enum ncclTopoGdrMode`：`Disable` / `Pci` / `C2c` 等，由 `ncclTopoCheckGdr` 结合 [[env:NCCL_NET_GDR_LEVEL]] 与 [[env:NCCL_NET_GDR_READ]] 判定）。非禁用时，LL128/Simple 数据缓冲分配在显存上，网卡直接 DMA 读显存发包！',
        'useDmaBuf': '是否使用 Linux `dma-buf` 机制向网卡注册显存（`int`，需同时满足 `useGdr`、`proxyState->dmaBufSupport` 及网卡支持 `NCCL_PTR_DMABUF`，受 [[env:NCCL_DMABUF_ENABLE]] 控制）。为 `1` 时调 `cuMemGetHandleForAddressRange` + `regMrDmaBuf`，替代传统的 `nv_peermem` 内核模块。',
        'maxRecvs': '底层网卡单次聚合多收上限（`int`，从 `ncclNetProperties.maxRecvs` 拷贝）。在 `sendProxyConnect()`（`net.cc:830`）中，只有当 `maxRecvs > 1` 且开启 [[env:NCCL_NET_SHARED_COMMS]] 时才启用多连接复用同一 `netSendComm`。',
        'gdcSync': 'GDRCopy 映射的 CPU 侧 64 位同步指针（`uint64_t*`，受 [[env:NCCL_GDRCOPY_SYNC_ENABLE]] 控制）。启用后，发送 Proxy 通过 BAR 空间直接把 `head` 写进这块 GPU 显存，让 GPU 读取本地显存而非跨 PCIe 读主机内存，大幅降低延迟！',
        'gdrDesc': 'GDRCopy 分配接口 `ncclGdrCudaCalloc()` 返回的不透明描述符句柄（`void*`），仅在 `sendProxyFree()` 释放时传给 `ncclGdrCudaFree()` 清理映射。',
        'shared': '是否开启共享网络缓冲模式（`int`，`0` 独享，`1` 共享，由 `setupReq.shared` 传入）。共享模式下，Simple 缓冲复用 [[ncclProxySharedP2p]] 大池并通过 `connFifo.offset` 动态切块。',
        'channelId': '本连接所属的 NCCL 通道编号（`int`，`0` 到 `MAXCHANNELS - 1`），用来索引共享连接表 `netComms` 和共享队列 `proxyAppend[channelId]`。',
        'connIndex': '同一对端上的连接槽索引（`int`，例如 `0` 常用于普通 Ring/Tree 主连接，`1` 用于 CollNet/NVLS/P2P 辅助连接）。',
        'buffers': '长度为 `NCCL_NUM_PROTOCOLS`（3，对应 LL / LL128 / Simple）的数据缓冲区基址数组（`char*[3]`），由 `NCCL_NET_MAP_GET_POINTER(map, cpu, buffs[p])` 取出，发包时按步号偏移定位发送源地址。',
        'buffSizes': '长度为 `NCCL_NUM_PROTOCOLS`（3）的缓冲区字节大小数组（`int[3]`），与 `buffers[p]` 一一对应，注册 MR 和计算环形槽步长时使用。',
        'mhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3）的网卡内存区域注册句柄数组（`void*[3]`）。由 `regMr` / `regMrDmaBuf` 生成，同时同步到 [[ncclProxyConnection.mhandles]]，每次调 `isend()` 时原样传给网卡插件。',
        'step': '本连接生命周期内**单调递增的全局步数水位线**（`uint64_t`）。每当新一个 [[ncclProxySubArgs]] 进入 `Ready` 阶段，`sendProxyProgress()` 就把 `ROUNDUP(resources->step, args->chunkSteps)` 赋给 `sub->base`，并立即把 `resources->step` 推进到 `sub->base + sub->nsteps`，保证连续多次集合调用的步号无缝衔接！',
        'llLastCleaning': '历史上用于记录 LL 协议上次清理标志位步数的字段（`uint64_t`）。经核实 NCCL 2.28.9 源码，该字段在 `src/transport/net.cc` 中仅声明而未读写（实际 LL 清理状态由设备端 `device.h` 维护）。',
        'netDeviceVersion': '网卡硬件卸载（Device Offload）接口版本号（`int`，来自 `ncclNetProperties.netDeviceVersion`），传给 `ncclNetGetDeviceHandle()` 以校验与 GPU 端代码版本兼容。',
        'netDeviceType': '网卡硬件卸载类型枚举（[[ncclNetDeviceType]]，如 `NCCL_NET_DEVICE_HOST` 无卸载或 `NCCL_NET_DEVICE_UNPACK` 支持 GPU 直接解包），来自 `props.netDeviceType`。',
        'netDeviceHandle': '指向网卡设备卸载句柄 [[ncclNetDeviceHandle_v7_t|ncclNetDeviceHandle_t]] 的指针。在 `sendProxyConnect` 中由网卡插件填充并挂给 [[ncclProxyConnection.netDeviceHandle]]，最终透传给 GPU 侧 [[ncclConnInfo.netDeviceHandle]]。',
        'maxP2pBytes': '底层网络插件单次 `isend()` 支持的最大字节数上限（`size_t`，来自 `props.maxP2pBytes`，合法范围 `1` 到 `NCCL_MAX_NET_SIZE_BYTES`），零拷贝大块发送按此上限分段切包。',
    },
)

N[1647] = dict(
    expect='recvNetResources',
    zh='跨机网络接收端 Proxy 资源体',
    key=True,
    brief='net.cc 接收连接在 Proxy 线程侧的全部运行时家当，比发送端多出监听句柄 netListenComm、对端代理 rank、GDR Flush 控制与 gdcFlush 指针。',
    what=(
        '与 [[sendNetResources]] 镜像配对，`recvNetResources` 是 `netTransport` 接收连接挂在 [[ncclProxyConnection.transportResources]] 上的核心状态体！\n\n'
        '相比发送端，接收端在网络建连和 GPUDirect RDMA 数据一致性上有 **3 个特有职责**，直接体现在其多出的 4 个字段中：\n'
        '1. **被动监听建连（`netListenComm` + `netRecvComm`）**：`recvProxySetup()` 先调用 `ncclNet->listen()` 创建 `netListenComm` 并生成 128 字节监听句柄发给发送端；等对端连过来后，`recvProxyConnect()` 调 `ncclNet->accept()` 拿到正式接收句柄 `netRecvComm` 并关闭监听句柄。\n'
        '2. **跨卡代理路由（`tpRemoteProxyRank`）**：当对端使用了同机另一张卡的 Proxy 代发时，接收端需要知道远端真正发起连接的 Proxy rank（`tpRemoteProxyRank`），才能在 [[env:NCCL_NET_SHARED_COMMS]] 下准确命中共享网卡表 `netComms[netDev][tpRemoteProxyRank]`！\n'
        '3. **PCIe 接收一致性刷写（`needFlush` + `gdcFlush`）**：在开启 GPUDirect RDMA 接收（网卡直接 DMA 写进本卡显存）时，某些 PCIe 拓扑上网卡刚上报完成，数据可能还停留在 PCIe 桥接写缓冲里未完全对 GPU 可见！接收端必须通过 `ncclNet->iflush()` 或直接对 GDRCopy 映射的 `gdcFlush` 做一次 4 字节读（`mov (%0), %%eax`，`net.cc:1535`）强制把 PCIe 写通道刷干，再推高 `tail` 通知 GPU 收货！'
    ),
    life='由 `recvProxySetup()`（`src/transport/net.cc:751`）分配并创建 `netListenComm`；在 `recvProxyConnect()` 完成 `accept()` 得到 `netRecvComm`、分配映射内存、注册 MR 与 GDRCopy 指针；运行期由 `recvProxyProgress()`（支持 Multi-Receive 聚合多收）和 `recvProxyRegBuffer()` 使用；退出时由 `recvProxyFree()`（`net.cc:1170`）清理释放。',
    sections={
        'map': '① 内存映射总表、监听/接收网卡句柄与控制面指针',
        'tpRank': '② 拓扑身份、对端代理 rank、网卡与 GDR Flush 能力',
        'gdcSync': '③ GDRCopy 同步/刷写指针与共享通道属性',
        'buffers': '④ 三协议缓冲区、MR 句柄与步数流水号',
        'netDeviceVersion': '⑤ 网卡设备卸载（NetDevice）与单次最大传输上限',
    },
    m={
        'map': '内嵌的 [[connectMap]] 内存映射总表，管理接收连接 5 个内存库的分配大小、双视角地址、跨进程 IPC/SHM 句柄及 32 位偏移编码。',
        'netListenComm': '网卡监听句柄（`void*`）。由 `recvProxySetup()` 调 `ncclNet->listen()` 创建，用于等待远端发送方接入；`recvProxyConnect()` 完成 `accept()`（或在错误退出释放）后调用 `closeListen()` 关闭。',
        'netRecvComm': '网卡正式接收连接句柄（`void*`）。由 `ncclNet->accept()` 返回（或在 [[env:NCCL_NET_SHARED_COMMS]] 下从 `progressState.netComms` 复用），后续所有 `irecv()`、`iflush()`、`irecvConsumed()`、`regMr()` 全靠它执行。',
        'sendMem': 'Proxy 侧可见的发送控制面 [[ncclSendMem]] 指针。在接收端，GPU 每消费完一个槽位就把最新进度写进 `sendMem->head`；接收 Proxy 轮询它得知空槽腾出，才能安全下发下一次 `irecv()`！',
        'recvMem': 'Proxy 侧可见的接收控制面 [[ncclRecvMem]] 指针。接收 Proxy 收到网包并完成 Flush 后，把每步收到的实际字节数写入 `recvMem->connFifo[slot].size`（以及共享缓冲偏移 `offset`），再推高 `recvMem->tail`（或写 `gdcSync`）通知 GPU 取货！',
        'tpRank': '本端在顶层父通信器中的全局 rank 编号（`int`）。',
        'tpLocalRank': '本端在顶层父通信器中的本机本地 rank 编号（`int`），用于定位同机共享缓冲池 [[ncclProxyProgressState.localPeers]]。',
        'tpRemoteRank': '远端发送方在顶层父通信器中的全局 rank 编号（`int`）。',
        'tpRemoteProxyRank': '远端真正运行发送 Proxy 的顶层 rank 编号（`int`，经 [[netRecvConnectArgs.proxyRank]] 传入，`net.cc:978`）。当对端跨卡借用另一张 GPU 的 Proxy 发包时，它与 `tpRemoteRank` 不同，接收端用它精确索引 [[ncclProxyProgressState.netComms]] 共享连接表！',
        'netDev': '经拓扑图 `ncclTopoGetNetDev()` 选定的本地接收物理网卡逻辑编号（`int`）。',
        'useGdr': '接收端 GPUDirect RDMA 模式枚举（`enum ncclTopoGdrMode`，由 `ncclTopoCheckGdr` 判定）。开启后网卡可直接把跨机收到的网包 DMA 写入本地 GPU 显存，省去经主机内存二次拷贝。',
        'useDmaBuf': '是否使用 Linux `dma-buf` 注册显存缓冲（`int`，受 [[env:NCCL_DMABUF_ENABLE]] 与内核/驱动支持控制）。',
        'needFlush': 'GDR 接收后是否必须执行显存一致性刷写（`int`，由 `ncclTopoNeedFlush()` 判定，受 [[env:NCCL_GDR_FLUSH_DISABLE]] 与 [[env:NCCL_NET_FORCE_FLUSH]] 影响）。为 `1` 时，每次 `irecv` 完成后必须调 `iflush()` 或读 `gdcFlush` 才能通知 GPU 读显存。',
        'maxRecvs': '底层网络插件单次 `irecv()` 支持合并的最大子接收数（`int`，来自 `props.maxRecvs`）。`recvProxyProgress()` 依据此值把连续多个可合并的 [[ncclProxySubArgs]] 打包成组（写入 [[ncclProxySubArgs.groupSize]]）一次下发！',
        'gdcSync': 'GDRCopy 映射的 CPU 侧 64 位同步指针（`uint64_t*`，指向 `ncclGdrCudaCalloc` 分配的 2 个 `uint64_t` 中的第 1 个）。接收 Proxy 直接经 BAR 把 `tail` 写入 GPU 显存，让 GPU 零 PCIe 开销轮询到货通知！',
        'gdcFlush': 'GDRCopy 映射的 CPU 侧 64 位刷写探测指针（`uint64_t*`，指向上述 2 个 `uint64_t` 中的第 2 个 `cpuPtr + 1`，受 [[env:NCCL_GDRCOPY_FLUSH_ENABLE]] 控制）。启用后，刷写只需执行一条极轻量的 x86/ARM 读指令强制冲刷 PCIe 写队列，比调网卡 `iflush()` 延迟更低！',
        'gdrDesc': 'GDRCopy 分配接口返回的释放句柄（`void*`），退出时传给 `ncclGdrCudaFree()`。',
        'shared': '是否启用共享网络缓冲池（`int`，`0` 独享，`1` 共享，受 [[env:NCCL_NET_SHARED_BUFFERS]] 控制）。',
        'channelId': '本连接所属的 NCCL 通道编号（`int`）。',
        'connIndex': '同一对端上的连接槽索引（`int`）。',
        'buffers': '长度为 `NCCL_NUM_PROTOCOLS`（3，对应 LL / LL128 / Simple）的接收缓冲区基址数组（`char*[3]`）。',
        'buffSizes': '长度为 `NCCL_NUM_PROTOCOLS`（3）的接收缓冲区字节大小数组（`int[3]`）。',
        'mhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3）的接收缓冲网卡 MR 注册句柄数组（`void*[3]`），每次调用 `irecv()` 与 `iflush()` 时传入。',
        'step': '本接收连接生命周期内单调递增的全局步数水位线（`uint64_t`），用于给每个新来的 [[ncclProxySubArgs]] 连续分配 `sub->base` 并推进至 `sub->base + sub->nsteps`。',
        'llLastCleaning': '历史上用于记录 LL 协议上次清理步数的字段（`uint64_t`）。经核实 NCCL 2.28.9 源码，在 `src/transport/net.cc` 中仅声明未读写。',
        'netDeviceVersion': '网卡硬件卸载接口版本号（`int`），来自 `props.netDeviceVersion`。',
        'netDeviceType': '网卡硬件卸载类型枚举（[[ncclNetDeviceType]]），决定是否启用 GPU 端直接解包等卸载路径（如 `NCCL_NET_DEVICE_UNPACK`）。',
        'netDeviceHandle': '指向网卡设备卸载句柄 [[ncclNetDeviceHandle_v7_t|ncclNetDeviceHandle_t]] 的指针，由 `accept()` 填充并透传给 GPU 侧 [[ncclConnInfo.netDeviceHandle]]。',
        'maxP2pBytes': '底层网络插件单次 `irecv()` 支持的最大字节数上限（`size_t`，来自 `props.maxP2pBytes`），零拷贝大块接收按此上限切分。',
    },
)

N[1649] = dict(
    expect='setupReq',
    zh='网络传输 Proxy Setup 请求体（net.cc）',
    brief='net.cc 主线程在 sendSetup / recvSetup 阶段通过 ncclProxyMsgSetup RPC 发给 Proxy 的 9 字段配置参数包。',
    what=(
        '在 `src/transport/net.cc` 中，拓扑搜索和全局通信器配置只存在于**主线程**的 [[ncclComm]] 里，而真正操作网卡的是后台 **Proxy 线程**。'
        '因此主线程在 `sendSetup()`（`net.cc:290`）和 `recvSetup()`（`net.cc:333`）里先做完所有拓扑查询（选哪张网卡 `netDev`、能不能走 GDRDMA、需不需要 Flush、要不要共享缓冲），'
        '把这 9 个结果打包成 `setupReq`，通过 `ncclProxyCallBlocking(..., ncclProxyMsgSetup, &req, ...)` 发给 Proxy 线程的 `sendProxySetup` / `recvProxySetup`，'
        '让 Proxy 据此初始化 [[sendNetResources]] / [[recvNetResources]] 并对接收端启动 `ncclNet->listen()`！'
    ),
    life='在 `sendSetup()` / `recvSetup()` 栈上临时构造，经 TCP 控制面发往 Proxy 线程的 `sendProxySetup()` / `recvProxySetup()` 读取拷贝进资源体后释放。',
    m={
        'tpRank': '本端在顶层父通信器中的全局 rank 编号（`int`，`comm->topParentRanks[myInfo->rank]`）。',
        'tpLocalRank': '本端在顶层父通信器中的本机本地 rank 编号（`int`，`comm->topParentLocalRanks[comm->localRank]`）。',
        'tpRemoteRank': '通信对端在顶层父通信器中的全局 rank 编号（`int`，`comm->topParentRanks[peerInfo->rank]`）。',
        'shared': '是否对本连接启用共享网络缓冲（`int`）。当不是常规拓扑图连线或 `connIndex != 0` 且开启 [[env:NCCL_NET_SHARED_BUFFERS]] 时为 `1`，否则为 `0`（`net.cc:294,336`）。',
        'netDev': '主线程经 `ncclTopoGetNetDev()` 选出的本地物理网卡逻辑编号（`int`）。',
        'useGdr': '主线程经 `ncclTopoCheckGdr()` 判定出的 GPUDirect RDMA 模式（`enum ncclTopoGdrMode`）。',
        'needFlush': '接收端经 `ncclTopoNeedFlush()` 判定出的是否需要 GDR 刷写标志（`int`，仅 `recvSetup` 有效，`sendSetup` 填 `0`）。',
        'channelId': '该连接所属的 NCCL 通道编号（`int`）。',
        'connIndex': '同一对端下的连接槽索引（`int`）。',
    },
)

N[1650] = dict(
    expect='netSendConnectArgs',
    zh='网络发送端 Proxy Connect 参数包',
    brief='net.cc 主线程在 sendConnect 阶段发给 Proxy 的参数包，携带经 Bootstrap 换回的远端网卡监听句柄与当前网络属性。',
    what=(
        '完成 `setup` 并经 Bootstrap 交换了 [[ncclConnect]] 后，发送方主线程手上就拿到了远端接收方 `listen()` 生成的 `ncclNetHandle_t` 监听句柄。'
        '在 `sendConnect()`（`src/transport/net.cc:428`）中，主线程把这个句柄连同由 `populateCommNetAttrs()` 算出的并发连接属性 `netAttr` 打包进 `netSendConnectArgs`，'
        '通过 `ncclProxyMsgConnect` 发给 Proxy 线程的 `sendProxyConnect()`，驱动网卡插件执行 `setNetAttr()` 与 `connect()`！'
    ),
    life='在 `sendConnect()`（`net.cc:428`）栈上构造并经 `ncclProxyCallBlocking()` 发往 `sendProxyConnect()`，建连完成后自动销毁。',
    m={
        'handle': '远端接收方网卡监听句柄（`ncclNetHandle_t`，128 字节不透明字节数组，从 `connectInfo` 拷贝而来），传给 `ncclNet->connect()` 以建立端到端 RDMA QP 或 TCP 连接。',
        'netAttr': '通信器网络并发属性结构（[[ncclNetAttr_v11_t|ncclNetAttr_t]]），向网络插件汇报本次连接的流量类型与并发对端/通道估算值，便于插件动态调优内部 QP 或流控参数。',
    },
)

N[1651] = dict(
    expect='netRecvConnectArgs',
    zh='网络接收端 Proxy Connect 参数包',
    brief='net.cc 主线程在 recvConnect 阶段发给 Proxy 的参数包，携带远端发送方 Proxy 的顶层 rank 与当前网络属性。',
    what=(
        '与 [[netSendConnectArgs]] 对称：接收方早已在 `recvProxySetup()` 时调用了 `listen()`，到了 `recvConnect()`（`src/transport/net.cc:541`）阶段，'
        '它需要把经 Bootstrap 换回来的远端发送方 `proxyRank`（即谁的 Proxy 会来连我）以及 `netAttr` 装进 `netRecvConnectArgs` 发给 `recvProxyConnect()`，'
        '从而让接收 Proxy 在开启 [[env:NCCL_NET_SHARED_COMMS]] 时能够精准定位共享连接槽并调用 `ncclNet->accept()` 完成握手！'
    ),
    life='在 `recvConnect()`（`net.cc:541`）栈上构造并经 `ncclProxyCallBlocking()` 发往 `recvProxyConnect()`，建连完成后销毁。',
    m={
        'proxyRank': '远端发送方实际运行 Proxy 线程的顶层 rank 编号（`int`，从对端发来的 `connectInfo` 解出），写入 [[recvNetResources.tpRemoteProxyRank]]，用于共享网卡连接查表。',
        'netAttr': '通信器网络并发属性结构（[[ncclNetAttr_v11_t|ncclNetAttr_t]]），由 `populateCommNetAttrs()` 填充，用于在 `accept()` 前更新网络插件属性。',
    },
)

N[1648] = dict(
    expect='netRegInfo',
    zh='网络用户显存注册请求体',
    brief='net.cc 中主线程请求 Proxy 线程把一块用户显存直接向网卡注册 RDMA MR 时传递的地址与长度描述体。',
    what=(
        '当用户调用 `ncclCommRegister()` 或在 CUDA Graph 捕获阶段自动触发零拷贝网络注册（[[env:NCCL_GRAPH_REGISTER]]）时，'
        '主线程不能自己直接去操作 Proxy 持有的 `netSendComm`/`netRecvComm`，于是把待注册显存的起始地址和字节数装进这个极简的 `netRegInfo`，'
        '通过 `ncclProxyMsgRegister` RPC 发给 Proxy 的 `sendProxyRegBuffer()`（`net.cc:1777`）或 `recvProxyRegBuffer()`（`net.cc:1810`）。'
        'Proxy 随即调用 `regMrDmaBuf()` 或 `regMr()` 生成网卡 `mhandle` 并回传，使后续 `isend/irecv` 能直接 RDMA 读写用户显存跳过拷贝！'
    ),
    life='在 `netRegisterBuffer()`（`src/transport/net.cc:1697`）栈上临时构造，通过 `ncclProxyCallBlocking(..., ncclProxyMsgRegister, ...)` 传给 Proxy 线程读取后即释放。',
    m={
        'buffer': '待注册用户 GPU 显存缓冲区的起始虚拟地址（`uintptr_t`），Proxy 侧转为 `CUdeviceptr` 或 `void*` 传给 `cuMemGetHandleForAddressRange` / `regMr`。',
        'size': '待注册用户 GPU 显存区域的字节长度（`size_t`），决定本次向网卡登记的内存保护区域（MR）大小。',
    },
)

N[1652] = dict(
    expect='ncclNetCleanupCallback',
    zh='网络零拷贝注册自动清理回调',
    brief='挂载到 CUDA Graph 或通信器资源清理队列上的回调记录体，确保网络用户显存零拷贝注册在图销毁时自动解注册防泄漏。',
    what=(
        '在 CUDA Graph 捕获模式（[[env:NCCL_GRAPH_REGISTER]]）下，NCCL 会自动帮用户把图里用到的显存缓冲向网卡注册为 RDMA MR（登记在 [[ncclReg]] 缓存项中）。'
        '但用户可能以后会销毁这个 CUDA Graph 甚至释放那块显存——如果网卡 MR 没跟着注销，就会发生严重的网卡内存泄漏甚至野指针访存！\n\n'
        '因此 `ncclNetGraphRegisterBuffer()`（`src/transport/net.cc:1748`）在注册成功后，会分配一个 `ncclNetCleanupCallback`（首成员为多态基类 [[ncclCommCallback]]），'
        '把它交给 `ncclCommGraphRegisterCleanup()` 绑定到 CUDA Graph 的用户对象（`cudaUserObject`）销毁钩子上：一旦图被销毁，回调 `ncclNetCleanupCallbackFunc` 自动调用 `ncclCommGraphDeregister(obj->comm, obj->reg)` 优雅注销 MR！'
    ),
    life='由 `ncclNetGraphRegisterBuffer()`（`net.cc:1759`）堆上 `malloc` 分配并挂入通信器/CUDA Graph 清理回调链；在 CUDA Graph 销毁触发 `ncclNetCleanupCallbackFunc()`（`net.cc:1739`）执行 `ncclCommGraphDeregister()` 后 `free` 释放。',
    m={
        'base': '内嵌的通用回调链表基类头（[[ncclCommCallback]]，位于偏移 0，便于 C 风格向下转型），保存链表 `next` 指针与实际清理函数指针 `fn = ncclNetCleanupCallbackFunc`。',
        'comm': '指向所属通信器 [[ncclComm]] 的指针（`struct ncclComm*`），清理回调执行时将其传给 `ncclCommGraphDeregister()`。',
        'reg': '指向第 14 章用户内存注册缓存项 [[ncclReg]] 的指针（`struct ncclReg*`），记录着要注销的缓冲范围与已注册网卡句柄链表 [[ncclRegNetHandles]]。',
    },
)

# ==============================================================================
# 第二部分：在网集合归约传输 coll_net.cc 核心结构（SHARP / CollNet）
# ==============================================================================

N[1156] = dict(
    expect='collNetRecvConnectInfo',
    zh='CollNet 接收建连句柄信封',
    brief='coll_net.cc 在 recvSetup 阶段填入 256 字节 ncclConnect 缓冲区里的监听句柄封装，用于全集群交换 CollNet 监听地址。',
    what=(
        '与普通点对点网络不同，CollNet（如 NVIDIA SHARP 交换机在网归约）是一次**多节点共同建群**的过程：'
        '每个节点的代理卡在 `recvSetup()`（`src/transport/coll_net.cc:187`）里通过 `ncclProxyMsgSetup` 调用 `ncclCollNet->listen()`，'
        '生成一个 128 字节的 `collNetHandle_t` 放进 `collNetRecvConnectInfo`（紧贴 [[ncclConnect]] 大小限制 `CONNECT_SIZE`），'
        '随后所有参与该 CollNet 组的节点通过 Bootstrap `AllGather` 收集齐所有人的句柄，才能一起调用 `ncclCollNet->connect()` 把交换机归约树建起来！'
    ),
    life='作为 `struct ncclConnect` 的强转视图在 `recvSetup()`（`coll_net.cc:198`）写入，经 Bootstrap 全集群汇总后在 `sharedConnect()`（`coll_net.cc:370`）取出所有节点的句柄指针数组传给 `ncclCollNet->connect()`。',
    m={
        'collNetHandle': 'CollNet 插件 `listen()` 生成的本地监听地址句柄（`collNetHandle_t`，128 字节不透明句柄），供全集群所有参与节点汇总后共同建立 SHARP/CollNet 集合通信组。',
    },
)

N[1157] = dict(
    expect='collNetSendConnectInfo',
    zh='CollNet 收发双侧交接信息包',
    brief='coll_net.cc 同卡内部 recvProxyConnect 向 sendProxyConnect 交接接收侧 MR 句柄与乒乓队列 reqFifo 指针的复用信封。',
    what=(
        '这是 `src/transport/coll_net.cc` 里最巧妙的设计之一！'
        '在 SHARP/CollNet 硬件上，一次 `ireduce` / `iallgather` / `ireducescatter` 操作是**由发送 Proxy 统一发起，同时把发送缓冲和接收缓冲两头一起交给交换机硬件**的。\n\n'
        '这就带来一个问题：发送侧 `sendProxyConnect` 怎么拿到接收侧 `recvProxyConnect` 刚注册好的接收缓冲 `mhandles` 和用来同步的乒乓队列 `reqFifo`？\n'
        'NCCL 巧妙利用了 **`recvProxyConnect` 先于 `sendProxyConnect` 执行，且两者在同一进程共用 `args->connectInfos` 数组** 的特性：'
        '`recvProxyConnect()`（`coll_net.cc:619-621`）在 `sharedConnect` 用完 `connectInfos` 后，直接把自己的 `reqFifo` 指针和 `mhandles[3]` 覆写进 `connectInfos[args->rank]`（按 `collNetSendConnectInfo` 解释），'
        '紧接着跑的 `sendProxyConnect()`（`coll_net.cc:472-481`）顺手就从同一个槽位里取了出来！'
    ),
    life='覆写在 `args->connectInfos[args->rank]`（[[ncclConnect]] 槽位）中，由 `recvProxyConnect()` 写入、`sendProxyConnect()` 读取，建连结束后随临时 `connectInfos` 释放。',
    m={
        'mhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3）的接收端 CollNet 内存注册句柄数组（`void*[3]`）。由 `recvProxyConnect()` 注册好接收共享缓冲后填入，`sendProxyConnect()` 拷进 [[sendResources.recvMhandles]]，这样发送 Proxy 调用 `ireduce` 等硬件集合原语时就能同时提供收/发两端的 MR 句柄！',
        'reqFifo': '指向 [[recvResources.reqFifo]] 二维乒乓同步队列首地址的指针（`void*`），由 `recvProxyConnect()` 传给 `sendProxyConnect()` 存入 [[sendResources.reqFifo]]，让收发两侧的 Proxy 进度回调共享同一块零锁同步状态表。',
    },
)

N[1158] = dict(
    expect='connectMapMem',
    zh='CollNet 内存库映射描述符（coll_net.cc）',
    brief='coll_net.cc 版的精简内存库描述符，仅保存单个内存库的 gpuPtr、cpuPtr 和 size（因 CollNet 代理总与主线程同进程，无需跨进程 IPC 描述符）。',
    what=(
        '与 `net.cc` 里带 `ipcDesc`/`attachDesc`/`createDesc` 的 6 字段版本不同，CollNet 的 Proxy 始终运行在发起连接的**同一节点同一进程**（`coll_net.cc:247` 注释明确写着 `We\'re on the same process as the proxy`），'
        '因此 `coll_net.cc` 里的 `connectMapMem` 非常清爽，只需记录一块内存库的 `gpuPtr`、`cpuPtr` 和 `size` 三个字段！'
    ),
    life='内嵌在 `coll_net.cc` 的 [[connectMap.mems]] 数组中（共 5 项），由 `sendProxyConnect()` / `recvProxyConnect()` 填充，主线程拿到指向它的指针后直接取出 `gpuPtr` 填进 [[ncclConnInfo]]，在 `sendProxyFree()` / `recvProxyFree()` 释放底层内存。',
    m={
        'gpuPtr': '该内存库在 GPU 设备侧可访问的基地址（`char*`）。对于主机锁页内存等于 `cpuPtr`，对于共享显存或 GDRCopy 显存则是设备显存地址。',
        'cpuPtr': '该内存库在 CPU 主机（Proxy 线程）侧的基地址（`char*`），用于读写控制面以及向 `ncclCollNet->regMr` 注册缓冲。',
        'size': '该内存库分配的总字节数（`int`），由 `NCCL_NET_MAP_ADD_POINTER` 宏在计算偏移时自动累加统计。',
    },
)

N[1159] = dict(
    expect='connectMap',
    zh='CollNet 内存映射总表（coll_net.cc）',
    brief='coll_net.cc 版内存映射总表，使用与 net.cc 完全相同的高 3 位库编码偏移规则，将 5 个内存库的控制面与共享缓冲地址传回主线程。',
    what=(
        '内嵌在 [[sendResources.map]] 和 [[recvResources.map]] 中，设计思路与 `net.cc` 的 `connectMap` 一脉相承：\n'
        '- `mems[5]` 依次对应 `HOSTMEM(0)`、`DEVMEM(1)`、`SHARED_HOSTMEM(2)`、`SHARED_DEVMEM(3)`、`GDCMEM(4)`；\n'
        '- `offsets` 中每个 `uint32_t` 的高 3 位标识库号（`SHARED` / `DEVMEM` / `USED`），低 29 位标识库内字节偏移。\n\n'
        '因为 CollNet 的主线程与 Proxy 恒在同一进程，建连时 `sendProxyConnect()` / `recvProxyConnect()` 甚至无需把整个结构体按值拷贝回主线程，'
        '而是直接把 **`&resources->map` 的指针（8 字节）** 放进 `respBuff` 传回主线程，主线程瞬间就能通过 `NCCL_NET_MAP_GET_POINTER(map, gpu, ...)` 拿齐全部 GPU 地址！'
    ),
    life='内嵌在 [[sendResources.map]] / [[recvResources.map]] 中，在 `sendProxyConnect()` / `recvProxyConnect()` 初始化布局并把地址返回给 `sendConnect()` / `recvConnect()`，随资源体在 `ProxyFree` 时销毁。',
    m={
        'shared': '共享模式标记（`int`）。CollNet 强制启用共享缓冲与共享队列模式（`connection->shared = 1`，`coll_net.cc:326,443`），所有通道共用 [[ncclCollNetSharedRes]] 里的大缓冲池。',
        'mems': '长度为 `NCCL_NET_MAP_MEMS`（5）的 [[connectMapMem]] 数组，存放主机控制面、共享缓冲（主机或显存）及可选 GDRCopy 内存库的地址与大小。',
        'offsets': '匿名结构体，打包 `sendMem`、`recvMem` 和 `buffs[3]` 的 32 位高三位编码偏移量。',
        'offsets.sendMem': '[[ncclSendMem]] 控制面在 `HOSTMEM` 库中的 32 位编码偏移（`uint32_t`）。',
        'offsets.recvMem': '[[ncclRecvMem]] 控制面在 `HOSTMEM` 库中的 32 位编码偏移（`uint32_t`）。',
        'offsets.buffs': '长度为 `NCCL_NUM_PROTOCOLS`（3）的协议缓冲区 32 位编码偏移数组（`uint32_t[3]`）。CollNet 当前主要使用 Simple 协议（`buffs[NCCL_PROTO_SIMPLE]` 指向共享缓冲池），其余协议位为 `NULL`。',
    },
)

N[1161] = dict(
    expect='reqSlot',
    zh='CollNet 收发乒乓同步槽',
    key=True,
    brief='CollNet 发送 Proxy 与接收 Proxy 之间用来接力同步的轻量级双字段乒乓槽，协调“接收槽就绪 → 发起硬件归约 → 归约完成通知接收”。',
    what=(
        '为什么 `net.cc` 不需要 `reqSlot`，而 `coll_net.cc` 非要发明一个 `reqSlot reqFifo[COLLNET_MAX_GROUPS][NCCL_STEPS]`？\n'
        '答案很直观：**在普通网络里，发（`isend`）和收（`irecv`）是两条互不相干的流；但在 CollNet（SHARP 交换机归约）里，一次硬件调用同时读写本卡的发送缓冲和接收缓冲！**\n\n'
        '因此发送侧 `sendProxyProgress()` 绝对不能在接收缓冲还没腾空时贸然发动硬件归约，接收侧 `recvProxyProgress()` 也必须等硬件归约完把结果写进接收缓冲后才能 Flush 并通知 GPU。'
        '于是两边的 Proxy 在共享的 `reqFifo[group][buffSlot]` 上玩起了超低延迟**乒乓交接**：\n'
        '1. **接收端发球**：`recvProxyProgress()`（`coll_net.cc:1091`）确认 GPU 已把接收槽腾空，就把 **`turnIsSendNotRecv = true`**，意为“球交给你，接收区已就绪！”；\n'
        '2. **发送端接球打归约**：`sendProxyProgress()`（`coll_net.cc:946`）看到 `turnIsSendNotRecv == true` 且 GPU 发送数据已备好，立刻调 `ncclCollNet->ireduce` / `iallgather` / `ireducescatter`，等网卡 `test()` 报完成，把结果字节数写进 **`size`** 并把 **`turnIsSendNotRecv = false`**（`coll_net.cc:999`）把球打回给接收端；\n'
        '3. **接收端收球交货**：`recvProxyProgress()`（`coll_net.cc:1099`）看到 `turnIsSendNotRecv == false`，就知道结果已落入接收缓冲，立刻做 GDR Flush 并推高 `recvMem->tail` 叫 GPU 收货！'
    ),
    life='作为二维数组 `reqFifo[COLLNET_MAX_GROUPS][NCCL_STEPS]` 内嵌在 [[recvResources.reqFifo]] 中，建连时经 [[collNetSendConnectInfo.reqFifo]] 共享给 [[sendResources.reqFifo]]，全程由同一 Proxy 进度线程内的收发两个回调交替读写。',
    analogy='就像银行双人金库的交接托盘：取款柜员把空托盘推过去并翻牌“轮到放钱（`true`）”；押运员往托盘放好清点完的现金（填好 `size`）后翻牌“轮到取钱（`false`）”，双方绝对不会撞手！',
    m={
        'turnIsSendNotRecv': '乒乓接力所有权布尔标志（`bool`）。`true` 表示接收槽已空出，轮到发送侧 `sendProxyProgress()` 发起硬件集合操作；发送侧确认硬件完成后改回 `false`，表示结果已到达，轮到接收侧 `recvProxyProgress()` 执行 Flush 并通知 GPU！',
        'size': '本步 CollNet 集合操作实际产生的有效结果字节数（`int`）。由发送侧在发起/完成硬件归约时写入，接收侧看到 `turnIsSendNotRecv == false` 后据此判断本步是否非空（决定是否需要 GDR Flush，以及通知 GPU 读取多少字节）。',
    },
)

N[1162] = dict(
    expect='sendResources',
    zh='CollNet 发送端 Proxy 资源体',
    key=True,
    brief='coll_net.cc 发送连接挂在 ncclProxyConnection.transportResources 上的核心结构体，持有 collNetComm、双端 MR 句柄与乒乓 reqFifo 指针。',
    what=(
        '在 CollNet 传输层中，`sendResources` 是真正**向交换机硬件发起 `ireduce` / `iallgather` / `ireducescatter` 请求**的主力执行体！\n\n'
        '你会发现它和 `net.cc` 的 [[sendNetResources]] 非常像，但有两个鲜明特色：\n'
        '- 它同时握着 **`sendMhandles`** 和 **`recvMhandles`** 两套网卡内存句柄（后者来自同卡接收端通过 [[collNetSendConnectInfo]] 递过来的），因为一次硬件集合调用同时需要输入源和输出目标；\n'
        '- 它握着指向接收端乒乓队列的指针 **`reqFifo`**，在 `sendProxyProgress()`（`coll_net.cc:877`）中一边看 GPU 的 `recvMem->tail`，一边看 `reqFifo[group][slot].turnIsSendNotRecv`，两边都就绪就发射硬件归约！'
    ),
    life='由 `sendProxySetup()`（`src/transport/coll_net.cc:321`）分配并挂在 `connection->transportResources`；在 `sendProxyConnect()`（`coll_net.cc:466`）从 `collNetSendConnectInfo` 接手 `reqFifo` 与 `recvMhandles`、调用 `sharedConnect()` 拿到 `collNetComm`、映射并注册共享发送缓冲；退出时由 `sendProxyFree()`（`coll_net.cc:634`）注销 MR 并释放。',
    sections={
        'map': '① 内存映射总表、CollNet 通信句柄与控制面指针',
        'rank': '② 网卡设备、GDR / DMA-BUF 硬件能力与 GDRCopy 同步',
        'sendMhandles': '③ 收发双端 MR 句柄、步数、乒乓队列与单次上限',
    },
    m={
        'map': '内嵌的 `coll_net.cc` 版 [[connectMap]] 内存映射总表，记录主机控制面、共享发送缓冲（来自 [[ncclCollNetSharedRes]]）及 GDRCopy 同步内存的地址布局。',
        'collNetComm': '由 `sharedConnect()` 创建或复用的底层 CollNet 插件集合通信句柄（`void*`，例如 SHARP 通信组句柄），传入 `ireduce` / `iallgather` / `ireducescatter` / `regMr` 等插件接口。',
        'sendMem': 'Proxy 侧可见的发送控制面 [[ncclSendMem]] 指针。在共享模式下初始化 `head = -NCCL_STEPS`（不提前放信用），发完每步后更新 `head`（或写 `gdcSync`）向 GPU 发放发送信用！',
        'recvMem': 'Proxy 侧可见的接收控制面 [[ncclRecvMem]] 指针。GPU 把待归约数据填进共享缓冲后，在 `recvMem->connFifo[slot]` 写明大小和偏移并推高 `recvMem->tail`，`sendProxyProgress()` 轮询它触发硬件归约。',
        'rank': '预留的 rank 整型字段（`int`）。经核实 NCCL 2.28.9 源码，`src/transport/coll_net.cc` 中未读写 `resources->rank`（运行时实际使用的 CollNet 节点序号保存在 `collNetRank` 中）。',
        'nranks': '预留的总 rank 数量整型字段（`int`）。经核实 NCCL 2.28.9 源码，节点总数直接经 [[collNetConnectArgs.nranks]] 传入 `sharedConnect()`，`resources->nranks` 未被读写。',
        'netDev': '为本 CollNet 通道选定的物理网卡逻辑编号（`int`，来自 `setupReq.netDev`），用于索引 [[sharedResources]] 中的共享 CollNet 句柄与 Proxy 挂载槽 `proxyAppend + 2 * netDev`。',
        'useGdr': 'GPUDirect RDMA 模式枚举（`enum ncclTopoGdrMode`），决定共享缓冲池是分配在显存（`SHARED_DEVMEM`）还是主机内存（`SHARED_HOSTMEM`）。',
        'useDmaBuf': '是否通过 Linux `dma-buf` 接口向 CollNet 网卡插件注册显存缓冲（`int`，为 `1` 时走 `regMrDmaBuf`，否则走 `regMr`）。',
        'gdcSync': 'GDRCopy 映射的 CPU 侧 64 位同步指针（`uint64_t*`）。若开启 [[env:NCCL_GDRCOPY_SYNC_ENABLE]]，Proxy 直接经 BAR 向此处写入 `sendHead`，免去 GPU 跨 PCIe 读主机内存。',
        'gdrDesc': 'GDRCopy 分配句柄（`void*`），退出时传给 `ncclGdrCudaFree()` 释放。',
        'sendMhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3）的发送侧共享缓冲 MR 注册句柄数组（`void*[3]`），由 `sendProxyConnect()` 注册，退出时在 `sendProxyFree()` 注销。',
        'recvMhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3）的接收侧共享缓冲 MR 注册句柄数组（`void*[3]`），在 `sendProxyConnect()` 从 [[collNetSendConnectInfo.mhandles]] 拷贝而来（释放责任归接收侧 `recvProxyFree`）。',
        'step': '本 CollNet 发送连接的全局单调步数水位线（`uint64_t`），为每个新任务计算 `sub->base = ROUNDUP(resources->step, args->chunkSteps)`。',
        'reqFifo': '指向接收端 `reqFifo[COLLNET_MAX_GROUPS][NCCL_STEPS]` 的行指针（`struct reqSlot (*)[NCCL_STEPS]`），经 [[collNetSendConnectInfo.reqFifo]] 传入，用于与 `recvProxyProgress()` 乒乓同步每个缓冲槽的收发所有权！',
        'collNetRank': '本节点在该 CollNet 通信组内的逻辑序号（`int`，`0` 到节点数减 1，由 `args->rank` 赋值），用于 CollNet Direct 等算法的节点索引与日志打印。',
        'maxCollBytes': '底层 CollNet 插件单次集合硬件调用允许的最大字节数上限（`size_t`，来自 `props.maxCollBytes`，合法范围 `1` 到 `NCCL_MAX_NET_SIZE_BYTES`），零拷贝单卡大消息按此上限拆步（`coll_net.cc:890`）。',
    },
)

N[1163] = dict(
    expect='recvResources',
    zh='CollNet 接收端 Proxy 资源体',
    key=True,
    brief='coll_net.cc 接收连接挂在 ncclProxyConnection.transportResources 上的核心结构体，实际拥有 reqFifo 乒乓数组并负责接收侧 GDR Flush 与交货通知。',
    what=(
        '与 [[sendResources]] 紧密协作，`recvResources` 是 CollNet 接收连接在 Proxy 侧的核心状态体。\n\n'
        '它在整个 CollNet 生命周期里扮演 **“先建连、建乒乓槽、管收尾刷盘”** 的角色：\n'
        '1. **Setup 阶段（`recvProxySetup`）**：通过 `sharedListen()` 在目标网卡上创建（或复用）CollNet 监听句柄，填出 [[collNetRecvConnectInfo.collNetHandle]]；\n'
        '2. **Connect 阶段（`recvProxyConnect`，早于发送侧执行）**：建立/复用 `collNetComm`，分配并注册接收共享缓冲 `mhandles`，再把本结构体内嵌的 `reqFifo` 地址和 `mhandles` 写进 [[collNetSendConnectInfo]] 递给同卡的 `sendProxyConnect()`；\n'
        '3. **Progress 阶段（`recvProxyProgress`，`coll_net.cc:1060`）**：先看 GPU 的 `sendMem->head` 确认接收槽已空，置 `reqFifo[group][slot].turnIsSendNotRecv = true` 放行发送端发动硬件归约；等发送端把标志翻回 `false` 后，若开启 GDR 且 `needFlush != 0`，就执行 `gdcFlush` 或 `ncclCollNet->iflush()` 刷干 PCIe 缓存，再推高 `recvMem->tail`（或写 `gdcSync`）让 GPU 读取归约结果！'
    ),
    life='由 `recvProxySetup()`（`src/transport/coll_net.cc:438`）分配并挂在 `connection->transportResources`；在 `recvProxyConnect()` 完成建连、缓冲注册并向发送侧交接 `reqFifo`/`mhandles`；退出时由 `recvProxyFree()`（`coll_net.cc:658`）注销 MR、归还 `collNetComm` 引用并释放。',
    sections={
        'map': '① 内存映射总表、CollNet 通信句柄与控制面指针',
        'rank': '② 网卡设备、GDR / DMA-BUF / Flush 能力与 GDRCopy 指针',
        'mhandles': '③ 接收 MR 句柄、步数、内嵌乒乓队列与单次上限',
    },
    m={
        'map': '内嵌的 `coll_net.cc` 版 [[connectMap]] 内存映射总表，管理主机控制面、接收共享缓冲以及 GDRCopy 映射区。',
        'collNetComm': '由 `sharedConnect()` 获取的底层 CollNet 插件集合通信句柄（`void*`），用于接收缓冲 MR 注册、`iflush()` 刷写及注销关闭。',
        'sendMem': 'Proxy 侧可见的发送控制面 [[ncclSendMem]] 指针。GPU 每消费完一个接收槽就更新 `sendMem->head`，`recvProxyProgress()` 轮询它得知该槽可重新发球给发送端做下一轮硬件归约！',
        'recvMem': 'Proxy 侧可见的接收控制面 [[ncclRecvMem]] 指针。`recvProxyProgress()` 在归约完成且 Flush 结束后，更新 `recvMem->tail`（或 `gdcSync`）通知 GPU 读取已归约好的结果！',
        'rank': '预留的 rank 整型字段（`int`）。经核实 NCCL 2.28.9 源码，运行时未读写 `resources->rank`（实际节点号存在 `collNetRank` 中）。',
        'nranks': '预留的总节点数整型字段（`int`）。经核实 NCCL 2.28.9 源码，未读写 `resources->nranks`。',
        'netDev': '为本 CollNet 通道选定的物理网卡逻辑编号（`int`），其接收进度挂载槽位为 `proxyAppend + 2 * netDev + 1`（与发送端偶/奇错开）。',
        'useGdr': 'GPUDirect RDMA 模式枚举（`enum ncclTopoGdrMode`），决定交换机归约结果是否直接写入本地 GPU 显存。',
        'useDmaBuf': '是否使用 Linux `dma-buf` 注册显存接收缓冲（`int`）。',
        'needFlush': 'GDR 接收后是否必须执行显存一致性刷写（`int`，由 `ncclTopoNeedFlush()` 判定）。为 `1` 且结果非空或走零拷贝注册时（`coll_net.cc:1105`），必须先 Flush 再通知 GPU！',
        'gdcSync': 'GDRCopy 映射的 CPU 侧 64 位同步指针（`uint64_t*`，取 `ncclGdrCudaCalloc` 2 槽中的第 1 槽），用于经 BAR 快速把 `tail` 写给 GPU。',
        'gdcFlush': 'GDRCopy 映射的 CPU 侧 64 位刷写探测指针（`uint64_t*`，取 2 槽中的第 2 槽 `cpuPtr + 1`，受 [[env:NCCL_GDRCOPY_FLUSH_ENABLE]] 控制），用单条 CPU 读指令极速冲刷 PCIe 写通道。',
        'gdrDesc': 'GDRCopy 分配描述符句柄（`void*`），退出时传给 `ncclGdrCudaFree()`。',
        'mhandles': '长度为 `NCCL_NUM_PROTOCOLS`（3）的接收共享缓冲 MR 注册句柄数组（`void*[3]`）。在 `recvProxyConnect()` 注册后通过 [[collNetSendConnectInfo.mhandles]] 借给发送侧使用，退出时由 `recvProxyFree()` 统一注销。',
        'step': '本接收连接的全局单调步数水位线（`uint64_t`），用来为每个新任务连续分配 `sub->base`。',
        'reqFifo': '内嵌的二维 [[reqSlot]] 乒乓同步队列数组（`struct reqSlot[COLLNET_MAX_GROUPS][NCCL_STEPS]`），第一维按并发组（`COLLNET_MAX_GROUPS = NCCL_PROXY_MAX_SUBS / COLLNET_GROUP_NSUBS`）分桶，第二维按环形步槽（`NCCL_STEPS = 8`）索引，供同卡收发两侧的 Proxy 零锁接力！',
        'collNetRank': '本节点在该 CollNet 通信组内的逻辑序号（`int`，由 `args->rank` 赋值）。',
        'maxCollBytes': '底层 CollNet 插件单次集合硬件调用允许的最大字节数上限（`size_t`，来自 `props.maxCollBytes`）。',
    },
)

N[1164] = dict(
    expect='setupReq',
    zh='CollNet Proxy Setup 请求体（coll_net.cc）',
    brief='coll_net.cc 主线程在 sendSetup / recvSetup 阶段通过 ncclProxyMsgSetup 发给 Proxy 的 4 字段配置包。',
    what=(
        '与 `net.cc` 的 9 字段 `setupReq` 相比，CollNet 始终同进程且按网卡共享资源，所以主线程在 `sendSetup()`（`coll_net.cc:168`）与 `recvSetup()`（`coll_net.cc:187`）里只需把 4 个关键信息打进 `setupReq` 发给 Proxy：\n'
        '用哪张网卡（`netDev`）、开不开 GDRDMA（`useGdr`）、收端要不要 Flush（`needFlush`），以及通信器级的共享资源对象指针（`collNet = comm->collNetSharedRes`）！'
    ),
    life='在 `sendSetup()` / `recvSetup()` 栈上构造并经 `ncclProxyCallBlocking()` 发送，由 `sendProxySetup()` / `recvProxySetup()` 读取后释放。',
    m={
        'netDev': '经拓扑图 `ncclTopoGetNetDev()` 选出的本地 CollNet 物理网卡逻辑编号（`int`）。',
        'useGdr': '经 `ncclTopoCheckGdr()` 判定出的 GPUDirect RDMA 模式（`enum ncclTopoGdrMode`）。',
        'needFlush': '接收端经 `ncclTopoNeedFlush()` 判定出的是否需要 GDR 刷写标志（`int`，发送端固定为 `0`）。',
        'collNet': '指向第 9 章通信器级 [[ncclCollNetSharedRes]] 的指针（`struct ncclCollNetSharedRes*`），Proxy 收到后直接挂进 [[ncclProxyConnection.collNet]]，供后续访问跨通道共享缓冲与 [[sharedResources]]。',
    },
)

N[1165] = dict(
    expect='collNetConnectArgs',
    zh='CollNet Proxy Connect 参数包',
    brief='coll_net.cc 主线程在 sendConnect / recvConnect 阶段发给 Proxy 的参数包，传递本节点在 CollNet 组内的序号、总节点数以及全集群句柄数组指针。',
    what=(
        '因为 CollNet 的主线程与 Proxy 处于同一进程，在 `sendConnect()`（`coll_net.cc:248`）和 `recvConnect()`（`coll_net.cc:283`）中，'
        '主线程不必把所有节点的 `connectInfos` 数组深拷贝塞进 Socket，而是把 `rank`、`nranks` 和指向该数组的裸指针 `connectInfos` 打包成只有 16 字节的 `collNetConnectArgs` 发给 Proxy！\n\n'
        'Proxy 侧 `recvProxyConnect()` 拿到后不仅能遍历全集群的 [[collNetRecvConnectInfo]] 调 `sharedConnect()`，还能直接原地覆写 `connectInfos[rank]` 为 [[collNetSendConnectInfo]] 交接给紧接着执行的 `sendProxyConnect()`！'
    ),
    life='在 `sendConnect()` / `recvConnect()` 栈上构造并经 `ncclProxyCallBlocking(..., ncclProxyMsgConnect, ...)` 发给 Proxy，建连完成后即销毁。',
    m={
        'rank': '本节点在该 CollNet 通信组内的逻辑 rank 编号（`int`，`0` 到 `nranks - 1`），用于定位 `connectInfos[rank]` 以及告知 SHARP 插件“我是组里第几号节点”。',
        'nranks': '参与本次 CollNet 通信组的节点总数（`int`），决定 `connectInfos` 数组的长度以及传入 `ncclCollNet->connect()` 的组规模。',
        'connectInfos': '指向全集群所有节点建连信息数组的指针（[[ncclConnect]]*，长度为 `nranks`）。初始每项是 [[collNetRecvConnectInfo]]（各节点的 `collNetHandle`）；在 `recvProxyConnect` 后，`connectInfos[rank]` 被原地复用为 [[collNetSendConnectInfo]] 传给 `sendProxyConnect`。',
    },
)

N[1166] = dict(
    expect='sharedResources',
    zh='CollNet 按网卡共享的通信句柄池',
    key=True,
    brief='挂在 ncclCollNetSharedRes.resources 上的内部共享句柄池，让同一网卡上的多个通道与收发连接复用同一组 SHARP/CollNet 通信资源。',
    what=(
        '在支持 SHARP 在网归约的交换机上，硬件归约树（CollNet Group）是非常稀缺的硬件资源，不能每条通道、每个方向都重复建一棵归约树！\n\n'
        '于是 `coll_net.cc` 在第 9 章的 [[ncclCollNetSharedRes.resources]] 里挂了一个 `sharedResources` 实例，用 **3 个按 `netDev`（物理网卡编号）索引的数组** 做集中复用和引用计数：\n'
        '- `sharedListen()`（`coll_net.cc:351`）：首次在某网卡 `netDev` 建连时调 `ncclCollNet->listen()` 存入 `collNetListenComms[netDev]`；\n'
        '- `sharedConnect()`（`coll_net.cc:362`）：首次在某网卡连接时调 `ncclCollNet->connect()` 得到 `collNetComms[netDev]` 并顺手关掉监听句柄，此后同一网卡上的其他通道及收/发两侧全都直接复用 `collNetComms[netDev]` 并把 `commRefCount[netDev]++`；\n'
        '- `sharedFree()`（`coll_net.cc:388`）：每次连接销毁就递减 `commRefCount[netDev]`，归零时调 `closeColl()`；全部网卡引用均归零时才释放本 `sharedResources` 对象！'
    ),
    life='在 `sharedListen()` 首次分配并挂在 `collNet->resources`（[[ncclCollNetSharedRes.resources]]），在 `sharedConnect()` 增引用复用，在 `sharedFree()`（`coll_net.cc:388`）引用全部归零后 `free` 释放。',
    m={
        'collNetListenComms': '按网卡编号 `netDev` 索引的 CollNet 监听句柄数组（`void*[MAXCHANNELS]`，源码按 `MAXCHANNELS` 开槽以覆盖最多网卡数）。在 `sharedListen()` 中创建，一旦 `sharedConnect()` 成功建好 `collNetComms[netDev]` 后即关闭并清 `NULL`。',
        'collNetComms': '按网卡编号 `netDev` 索引的正式 CollNet 集合通信句柄数组（`void*[MAXCHANNELS]`）。同一块网卡上的多个通道以及发送/接收两端均共享同一个 `collNetComms[netDev]`，大幅节省交换机 SHARP 硬件组配额！',
        'commRefCount': '长度为 `NCCL_MAX_NETDEVS` 的引用计数数组（`int[NCCL_MAX_NETDEVS]`）。每有一条连接复用 `collNetComms[netDev]` 就加 1，断开时减 1，归零才调用 `ncclCollNet->closeColl()` 关闭，所有网卡均归零时释放整个 `sharedResources`。',
    },
)

N[1167] = dict(
    expect='collnetRegInfo',
    zh='CollNet 用户显存注册请求体',
    brief='coll_net.cc 中主线程请求 Proxy 线程将一块用户显存注册给 CollNet（SHARP）插件时传递的地址与大小描述体。',
    what=(
        '与 `net.cc` 的 [[netRegInfo]] 完全对应：当用户显存缓冲（如 `AllReduce` / `AllGather` / `ReduceScatter` 的输入输出缓冲）支持 CollNet 零拷贝直传时，'
        '主线程在 `collNetRegisterBuffer()` 中把缓冲起始地址和大小填入 `collnetRegInfo`，通过 `ncclProxyMsgRegister` RPC 发给 `sendProxyRegBuffer()`（`coll_net.cc:1303`）或 `recvProxyRegBuffer()`（`coll_net.cc:1338`），'
        '由 Proxy 调用 `ncclCollNet->regMrDmaBuf()` 或 `regMr()` 返回内存句柄，从而跳过内部共享缓冲拷贝，让交换机硬件直接读写用户显存！'
    ),
    life='在 `collNetRegisterBuffer()`（`coll_net.cc:1200`）栈上临时构造，经 `ncclProxyCallBlocking()` 发往 Proxy 线程完成注册后释放。',
    m={
        'buffer': '待注册用户 GPU 显存缓冲区的起始虚拟地址（`uintptr_t`），Proxy 侧据此调 `cuMemGetHandleForAddressRange` 或 `ncclCollNet->regMr()`。',
        'size': '待注册用户 GPU 显存缓冲区的字节长度（`size_t`）。',
    },
)

N[1168] = dict(
    expect='ncclCollnetCleanupCallback',
    zh='CollNet 零拷贝注册自动清理回调',
    brief='挂载到 CUDA Graph 销毁回调上的 CollNet 清理记录体，与 ncclNetCleanupCallback 机制完全一致，防止图销毁后 SHARP MR 句柄泄漏。',
    what=(
        '在 CUDA Graph 捕获阶段自动触发 CollNet 用户显存注册（`ncclCollnetGraphRegisterBuffer()`，`src/transport/coll_net.cc:1261`）后，'
        'NCCL 会分配一个 `ncclCollnetCleanupCallback` 挂载到 CUDA Graph 的用户对象清理钩子上。'
        '当用户销毁该 CUDA Graph 时，系统自动触发 `ncclCollnetCleanupCallbackFunc()`（`coll_net.cc:1253`），调用 `ncclCommGraphDeregister(obj->comm, obj->reg)` 解注册 CollNet MR 并释放回调体！'
    ),
    life='在 `ncclCollnetGraphRegisterBuffer()`（`coll_net.cc:1275`）由 `malloc` 分配并注册进清理回调链表；在 CUDA Graph 销毁触发回调执行 `ncclCommGraphDeregister()` 后 `free` 释放。',
    m={
        'base': '内嵌的通用回调链表基类头（[[ncclCommCallback]]，位于偏移 0），存放链表 `next` 指针与清理函数 `ncclCollnetCleanupCallbackFunc`。',
        'comm': '指向所属通信器 [[ncclComm]] 的指针（`struct ncclComm*`），供清理函数定位通信器并注销 MR。',
        'reg': '指向第 14 章用户显存注册记录 [[ncclReg]] 的指针（`struct ncclReg*`），保存已登记的 CollNet 内存句柄供注销释放。',
    },
)

N[1169] = dict(
    expect='collnetShareInfo',
    zh='子通信器 CollNet 共享校验信息',
    brief='定义在 ncclCollNetSetup() 函数内部的局部结构体，用于在父子通信器拆分时全集群核对各节点 CollNet Head 位置是否对齐以复用 SHARP 资源。',
    what=(
        '当用户通过 `ncclCommSplit()` 从一个已建好 CollNet/SHARP 的父通信器拆出**子通信器**（且节点数不变 `parent->nNodes == comm->nNodes`）时，'
        '如果能直接复用父通信器的 [[ncclCollNetSharedRes]]，就既省下了漫长的 SHARP 建连时间，又省下了宝贵的交换机硬件组名额！\n\n'
        '但复用有一个严格前提：**子通信器在每个节点选出的 CollNet Head（代理卡）必须对应到父通信器里的同一个 Head 序号（`headPosition`）**，否则不同节点连到的不是同一棵父级 SHARP 树！\n'
        '于是 `ncclCollNetSetup()`（`src/transport/coll_net.cc:1484-1555`）定义了局部结构体 `collnetShareInfo`：每张卡填好自己是不是本节点 Head（`isMaster`）以及在父通信器里的 Head 索引（`headPosition`），'
        '经 `bootstrapAllGather()` 全集群比对——只要所有节点 Master 的 `headPosition` 非 `-1` 且彼此完全相等，立刻放行共享 `parent->collNetSharedRes`！'
    ),
    life='定义并仅用于 `ncclCollNetSetup()`（`src/transport/coll_net.cc:1484-1565`）函数内部：为全集群 `comm->nRanks` 个 rank 分配临时 `infos` 数组进行 `bootstrapAllGather` 校验，函数结束前 `free` 释放。',
    m={
        'headPosition': '本卡在**父通信器** `parent->collNetHeads[]` 数组中的下标位置（`int`）。若本卡是子通信器的当前 Head 但不在父通信器的 Head 列表中，则保持 `-1`（导致全集群判定无法共享）；非 Head 卡为 `0`（不被比对）。',
        'isMaster': '标识本卡是否为子通信器当前正在检查的这个 CollNet Head 代理卡（`int`：`1` 表示是本节点 Head，参与全集群 `headPosition` 一致性校验，并在校验通过后共享 `parent->collNetSharedRes`；`0` 表示普通非 Head 卡）。',
    },
)
