# -*- coding: utf-8 -*-
"""b08_transport：第 9 章（传输层框架与机内传输 P2P / SHM / NVLS / Profiler，39 个类型、180 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/comm.h、src/include/transport.h、src/transport.cc、
src/include/p2p.h、src/transport/p2p.cc、src/include/shm.h、src/transport/shm.cc、
src/transport/nvls.cc、src/transport/coll_net.cc、src/transport/generic.cc、
src/transport/profiler.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C09': (
        '这一章把 NCCL 最核心的**“硬件搬运抽象层（Transport Layer）”**和全部**机内/域内高速传输实现**完整展现在你面前（共 39 个类型）。'
        '前面几章里，[[ncclTopoSystem]] 已经帮我们画出了“谁连着谁”，[[ncclChannelPeer]] 里的 [[ncclConnector]] 已经留好了接口插槽——而真正把数据从 A 卡搬到 B 卡的底层引擎，就住在本章！\n\n'
        '读懂本章可以顺着 **4 条主线** 层层深入：\n'
        '1. **主线一：统一的“传输层多态接口 + 共享控制面队列”**\n'
        '   - NCCL 把所有搬运手段统一抽象成 [[ncclTransport]]（全局表 `ncclTransports[]` 依次注册了 **P2P、SHM、NET、CollNet** 四大传输层，外加专门复用 Proxy 轮询 GPU 剖析计数器的 `profilerTransport`），每条连接分发送/接收两半各实现一套 [[ncclTransportComm]] 虚表（`setup` → 经 Bootstrap 互换 256 字节通用握手信封 [[ncclConnect]] → `connect` → `free`，以及可选的 Proxy 侧回调）。\n'
        '   - 建连之前，全集群所有 GPU 先把自己的硬件身份证 [[ncclPeerInfo]]（PCIe Bus ID、主机/进程哈希、SHM 设备号、MNNVL Fabric 信息等）通过 `allGather` 广播出来；然后 `selectTransport()` 按优先级逐个询问 `canConnect()`，能走 P2P 就不走 SHM，能走 SHM 就不走跨机 NET。\n'
        '   - 不管底层是 NVLink、共享内存还是 InfiniBand，GPU kernel 看到的控制面永远是同一对零锁环形队列控制头：**发送端 [[ncclSendMem]]（放消费进度 `head` 与直连指针交换槽）** 和 **接收端 [[ncclRecvMem]]（放生产进度 `tail` 与 8 槽 [[ncclConnFifo]]）**，并填入第 5 章的 [[ncclConnInfo]]！\n'
        '2. **主线二：P2P 显存直连传输（NVLink / PCIe / MNNVL）与 IPC 零拷贝注册**\n'
        '   - 同机或同 MNNVL 域内两块 GPU 若能直接访问对方显存，就走 `p2pTransport`（四种模式见 [[p2pType]]：同进程裸指针 `P2P_DIRECT`、跨进程旧版 `P2P_IPC`、现代 `P2P_CUMEM` 及中间卡中转 `P2P_INTERMEDIATE`）。\n'
        '   - 底层共享句柄统一装在 [[ncclIpcDesc]] / [[ncclCuDesc]]（含旧版 CUDA 兼容的 [[CUmemFabricHandle_st]]）和 [[ncclP2pBuff]] 中，握手通过 [[p2pConnectInfo]] 交换，资源挂在 [[p2pResources]] / [[p2pCuMemProxyInfo]]；若开启 [[env:NCCL_P2P_USE_CUDA_MEMCPY]] 改用 Copy Engine 代拷贝，则启用 [[p2pShm]] / [[p2pShmProxyInfo]] 走 Proxy 线程异步搬运。\n'
        '   - 用户显存的 P2P 零拷贝注册（IPC Register）则通过 [[ncclIpcRegType]]、[[p2pIpcExpInfo]]、[[ncclIpcImpInfo]]、[[ncclIpcRegInfo]] 和 [[ncclIpcCleanupCallback]] 管理句柄导出、对端导入缓存与自动解注册。\n'
        '3. **主线三：SHM 共享内存机内传输（当两卡无法直接 P2P 时）**\n'
        '   - 当两张同机 GPU 跨 NUMA/PCIe 且禁止 P2P 时，退回到经主机共享内存中转的 `shmTransport`：底层支持旧版 `/dev/shm` 文件映射（[[shmLegacyIpc]]）和现代 `cuMem` 可共享主机内存（[[shmCuIpc]]），统一封入 [[shmIpcDesc]]。\n'
        '   - 建连时经 [[shmRequest]]、[[shmBuffInfo]]、[[shmConnectInfo]] 交换主机/设备双视角地址，双端资源记在 [[shmSendResources]] / [[shmRecvResources]]，若开启 [[env:NCCL_SHM_USE_CUDA_MEMCPY]] 则由 [[shmProxyInfo]] 驱动 Copy Engine 流水线拷贝。\n'
        '4. **主线四：NVLS（NVLink Sharp）与 CollNet 共享资源池**\n'
        '   - NVSwitch 硬件多播归约（NVLS）为每组多播通道成对分配“多播地址 + 单播地址”的数据与信用缓冲，集中保存在支持父子通信器共享的 [[ncclNvlsSharedRes]] 中；用户显存的 NVLS 零拷贝注册借助 [[localRegData]]（及旧版 [[graphRegData]]）交换偏移并由 [[ncclNvlsCleanupCallback]] 自动清理。\n'
        '   - CollNet 跨通道共享缓冲与 Proxy 挂载表则统一保存在 [[ncclCollNetSharedRes]] 中。\n\n'
        '**建议阅读顺序：** [[ncclSendMem]] / [[ncclRecvMem]] → [[ncclTransport]] / [[ncclTransportComm]] → [[ncclPeerInfo]] / [[ncclConnect]] → [[p2pType]] / [[p2pResources]] / [[p2pConnectInfo]] / [[ncclIpcDesc]] → [[shmIpcDesc]] / [[shmSendResources]] / [[shmRecvResources]] / [[shmProxyInfo]] → [[ncclNvlsSharedRes]] / [[ncclCollNetSharedRes]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：传输层统一框架与共享控制面（SendMem / RecvMem / Transport / PeerInfo）
# ==============================================================================

N[502] = dict(
    expect='ncclSendMem',
    zh='发送侧控制面共享内存',
    key=True,
    brief='发送端控制面环形队列元数据结构（按 MEM_ALIGN 对齐），核心存放消费进度 head、零拷贝指针交换槽与规约标量交换槽。',
    what=(
        'NCCL 的所有传输层（P2P、SHM、NET、CollNet）在 GPU 端统一采用**单生产者-单消费者（SPSC）零锁环形缓冲队列**（共 `NCCL_STEPS = 8` 个槽位），'
        '控制面拆成两半以顺应 PCIe/NVLink 硬件“写快读慢”的特性：\n'
        '- **`ncclSendMem`** 通常分配在**发送方本地显存（或主机锁页内存）**上，里面最关键的字段是 **`head`**（接收方每消费完一个槽位，就跨 NVLink/PCIe 远程**写**发送方的 `sendMem->head`，这样发送方 GPU 轮询 `head` 时只读自己本地显存，极快且不占总线！）。\n'
        '- 与之配对的 [[ncclRecvMem]] 分配在**接收方本地**，存放 **`tail`**（发送方写完数据后远程**写**接收方的 `recvMem->tail`，接收方只读本地！）。\n\n'
        '在 `P2P Read` 模式下，Simple 协议的数据缓冲区就紧贴在 `ncclSendMem` 后面分配（`(char*)(sendDevMem + 1)`，`p2p.cc:498`）；同时结构体内部严格按 `CACHE_LINE_SIZE` 做了填充，防止高频更新的 `head` 与其他字段发生缓存行伪共享（False Sharing）。'
    ),
    life='由各传输层的 `sendSetup()`（如 `p2pSendSetup`、`shmSendSetup`、`netSendSetup`、`collNetSendSetup`）在显存或锁页主机内存分配，并将字段地址填入 [[ncclConnInfo.head]] / `ptrExchange` / `redOpArgExchange`；连接释放时由对应 `free()` / `proxyFree()` 销毁。',
    analogy='就像邮局寄件窗口旁边的“收件回执计数器（`head`）”：收件人每拆完一个包裹就远程按一下寄件人桌上的计数器加 1，寄件人低头看自己桌上的数字就知道哪个空箱子可以继续装货，不用每次打电话去问收件人。',
    m={
        'head': '消费进度单调递增步数计数器（`uint64_t`，单位为 step）。接收方每消费完一批数据就把新步数写进这里；发送方通过 [[ncclConnInfo.head]] 轮询它，只要 `已发步数 - head 小于 NCCL_STEPS` 就说明环形队列还有空槽可继续写入。',
        'pad1': '缓存行对齐填充数组（`char[CACHE_LINE_SIZE - sizeof(uint64_t)]`），把高频读写的 `head` 单独隔离开放在独立缓存行中，避免与后面的 `ptrExchange` 产生伪共享。',
        'ptrExchange': '机内 P2P Direct（零拷贝用户缓冲直传）模式的**动态指针交换槽**（`void*`，挂给 [[ncclConnInfo.ptrExchange]]，`p2p.cc:516,544`）。在机内零拷贝模式下，接收方或发送方 GPU 把本次用户缓冲地址写进这里，让对端 GPU 直接读写用户显存。',
        'redOpArgExchange': '长度为 2 的 `uint64_t` 交换槽数组（挂给 [[ncclConnInfo.redOpArgExchange]]，`p2p.cc:517,545`），用于在 P2P Direct 等模式下在对端 GPU 之间同步 `PreMulSum` 等归约算子的设备侧标量参数。',
        'pad2': '缓存行对齐填充数组（`char[CACHE_LINE_SIZE - sizeof(void*) - 2*sizeof(uint64_t)]`），保证 `ptrExchange`/`redOpArgExchange` 与后面的 `offsFifo` 位于不同缓存行。',
        'offsFifo': '长度为 `NCCL_STEPS`（8）的旧版偏移量队列数组（`int[8]`）。经核实 NCCL 2.28.9 源码，当前动态偏移传递已统一改用 [[ncclRecvMem.connFifo]] 里的 `offset` 字段，此处仅保留以维持结构体固定布局。',
        'pad3': '外层匿名 `union` 的整体对齐填充（`char[MEM_ALIGN]`），强制把 `sizeof(ncclSendMem)` 向上垫齐到 `MEM_ALIGN`（4096 字节），确保紧随其后分配的数据缓冲区天然满足显存页和向量访存对齐要求。',
    },
)

N[505] = dict(
    expect='ncclRecvMem',
    zh='接收侧控制面共享内存',
    key=True,
    brief='接收端控制面环形队列元数据结构（按 MEM_ALIGN 对齐），存放生产进度 tail 与 8 个步进交接槽 connFifo[NCCL_STEPS]。',
    what=(
        '`ncclRecvMem` 与 [[ncclSendMem]] 是一对黄金搭档，通常分配在**接收方本地显存（或与 Proxy 共享的锁页内存）**上：\n'
        '- 发送方（对端 GPU 或本机 Proxy 线程）每把一个 step 的数据填好，就更新接收方的 `recvMem->tail`；接收方 GPU 只需在本地高速轮询 `tail`，看到 `tail` 前进了就知道新数据已就位。\n'
        '- 紧接着的 `connFifo[NCCL_STEPS]`（8 个 [[ncclConnFifo]] 槽）用于在 GPU 与 Proxy/CE 之间传递每一步的实际字节数 `size`、共享缓冲动态偏移 `offset` 和寻址模式 `mode`。\n'
        '- 在非 Read 模式的 P2P / SHM 传输中，LL / LL128 / Simple 三种协议的数据缓冲区通常紧贴在 `ncclRecvMem` 后面连续分配（`(char*)(recvDevMem + 1)`）。'
    ),
    life='由各传输层的 `recvSetup()`（或 CE Proxy 的 `proxySetup` 分配 `ceRecvMem`）创建，把 `tail` 和 `connFifo` 挂入 [[ncclConnInfo]]；连接关闭时由 `free()` / `proxyFree()` 释放。',
    m={
        'tail': '生产进度单调递增步数计数器（`uint64_t`，单位为 step）。发送方每填完一个缓冲槽就把最新步数写进这里；接收方通过 [[ncclConnInfo.tail]] 轮询它以判断新数据是否到达。',
        'pad1': '缓存行对齐填充数组（`char[CACHE_LINE_SIZE - sizeof(uint64_t)]`），将高频轮询的 `tail` 与后续 `connFifo` 隔开到不同缓存行，消除伪共享。',
        'connFifo': '长度为 `NCCL_STEPS`（8）的 [[ncclConnFifo]] 数组，与 8 个环形数据槽一一对应。用于 GPU 与 Proxy 线程（或 CE 拷贝引擎）交接每步有效字节数 `size` 及共享缓冲偏移 `offset`（挂入 [[ncclConnInfo.connFifo]]）。',
        'flush': '源码注释为 `For GDRCopy-based flush` 的整型占位字段（`int`）。经核实 NCCL 2.28.9 源码，当前 GDR 刷写已改由网络插件 `iflush()` 或直接读数据缓冲首字节完成，此字段在结构体中保留以维持布局兼容。',
        'pad4': '外层匿名 `union` 的整体对齐填充（`char[MEM_ALIGN]`），保证 `sizeof(ncclRecvMem)` 严格为 `MEM_ALIGN`（4096 字节），使紧随其后的数据缓冲区起始地址完全页对齐。',
    },
)

N[1074] = dict(
    expect='ncclTransport',
    zh='传输层多态接口描述体',
    key=True,
    brief='用 C 结构体函数表实现的一套传输层“虚接口”：NCCL 的 P2P、SHM、NET、CollNet 和 Profiler 五大传输层各自实例化一个 ncclTransport。',
    what=(
        'NCCL 支持多种截然不同的底层搬运硬件：同机 NVLink/PCIe 显存直连（`p2pTransport`）、主机共享内存（`shmTransport`）、跨机 InfiniBand/RoCE/Socket 网络（`netTransport`）、交换机在网归约网络（`collNetTransport`），以及一个巧妙复用 Proxy 轮询机制的剖析器伪传输层（`profilerTransport`，`src/transport/profiler.cc:51`）。\n\n'
        '它们全部注册在全局指针数组 `ncclTransports[NTRANSPORTS + 1]`（`src/transport.cc:14-20`）中，对外暴露统一的 `ncclTransport` 接口：'
        '建连时 `selectTransport()`（`src/transport.cc:28-38`）按优先级从 `0` 开始依次调用 `canConnect()`，第一个说“我能连”的传输层胜出，并把它的 `send` 或 `recv` 虚表（[[ncclTransportComm]]）挂载到对应通道对端的 [[ncclConnector.transportComm]] 上！'
    ),
    life='作为 5 个全局静态常量对象（`p2pTransport`、`shmTransport`、`netTransport`、`collNetTransport`、`profilerTransport`）编译在静态数据段，程序全生命周期只读常驻。',
    analogy='就像物流公司给快递员准备的“统一运输方式接口卡”：空运、高铁、同城闪送各自填一张卡片，上面写着“我叫啥（`name`）”、“这两地我能不能送（`canConnect`）”，以及寄件/收件全套操作手册（`send`/`recv`）。',
    m={
        'name': '传输层简短名称字符串（`const char[8]`），如 `"P2P"`、`"SHM"`、`"NET"`、`"CollNet"`、`"Prof"`，用于初始化日志打印。',
        'canConnect': '连通性探测回调函数指针（`ncclResult_t (*)(int*, ncclComm*, ncclTopoGraph*, ncclPeerInfo*, ncclPeerInfo*)`）。输入本地与对端的 [[ncclPeerInfo]] 和拓扑图 [[ncclTopoGraph]]，通过首个出参返回 `1`（可连通）或 `0`（不可用）；`profilerTransport` 不走真实数据传输，此处为 `NULL`。',
        'send': '发送方向的完整操作虚表（[[ncclTransportComm]]），包含发送端的 `setup`、`connect`、`free` 以及 Proxy 侧的全部回调函数指针。',
        'recv': '接收方向的完整操作虚表（[[ncclTransportComm]]），包含接收端的 `setup`、`connect`、`free` 以及 Proxy 侧的全部回调函数指针。',
    },
)

N[1073] = dict(
    expect='ncclTransportComm',
    zh='单向传输通道操作虚表',
    key=True,
    brief='ncclTransport 中单个方向（发送或接收）的 10 个生命周期回调函数指针表，分为主线程 3 个建连释放回调和 Proxy 线程 7 个代理回调。',
    what=(
        '每一条 NCCL 单向连接（[[ncclConnector]]）都通过 `transportComm` 指针绑定到一个 `ncclTransportComm` 虚表。'
        '这 10 个函数指针清晰地分成**主线程侧**和**后台 Proxy 线程侧**两套协作接口：\n'
        '1. **主线程侧（`setup` → `connect` → `free`）**：\n'
        '   - `setup`：准备本地资源，把需要告诉对端的地址/IPC 句柄/网卡句柄写进 256 字节的 [[ncclConnect]]；\n'
        '   - `connect`：拿到经 Bootstrap 交换回来的对端 `ncclConnect` 后，完成映射/握手，填满 [[ncclConnInfo]] 交给 GPU；\n'
        '   - `free`：通信器销毁时释放本端 `transportResources`。\n'
        '2. **后台 Proxy 线程侧（`proxySharedInit` / `proxySetup` / `proxyConnect` / `proxyFree` / `proxyProgress` / `proxyRegister` / `proxyDeregister`）**：\n'
        '   - 当传输需要后台 CPU 线程介入（如跨机收发网卡、P2P/SHM 的 Copy Engine 拷贝、跨进程 UDS 文件描述符传递、网络/IPC 缓冲注册，或 `profilerTransport` 轮询 [[ncclDevProfiler]]）时，由 `src/proxy.cc` 调度这些回调执行！无需 Proxy 的纯直连模式可填 `NULL`。'
    ),
    life='内嵌在各全局静态 [[ncclTransport]] 对象的 `send` 和 `recv` 字段中，由 `selectTransport()` 挂接到 [[ncclConnector.transportComm]] 与 Proxy 连接的 `connection->tcomm`。',
    sections={
        'setup': '① 主线程建连与销毁回调（setup / connect / free）',
        'proxySharedInit': '② 后台 Proxy 线程生命周期、数据推进与缓冲注册回调',
    },
    m={
        'setup': '建连第一阶段回调（`transport.cc:35` 调用）：分配本地 `transportResources`，准备好发给对端的 [[ncclConnect]] 握手信息（例如 IPC 句柄、SHM 文件名或网卡监听句柄）。',
        'connect': '建连第二阶段回调（`transport.cc:212,231` 调用）：接收从对端传回的 [[ncclConnect]]，映射远端显存/共享内存或建立网络连接，把最终的 `buffs`、`head`、`tail`、`connFifo` 写入 `connector->conn`（[[ncclConnInfo]]）。',
        'free': '主线程清理回调（`transport.cc:414,419` 调用）：释放 `connector->transportResources` 持有的显存映射、SHM 描述符与堆内存。',
        'proxySharedInit': 'Proxy 线程共享缓冲初始化回调（`proxy.cc:1496` 调用）：为开启共享网络缓冲池的 NET / CollNet 连接初始化跨通道共享资源（无需共享的传输层为 `NULL`）。',
        'proxySetup': 'Proxy 线程建连准备回调（`proxy.cc:1489` 响应 `ncclProxyMsgSetup`）：在 Proxy 线程上下文中分配显存/锁页内存/监听网卡，并把结果写回 `respBuff` 返回给主线程。',
        'proxyConnect': 'Proxy 线程建连握手回调（`proxy.cc:1492` 响应 `ncclProxyMsgConnect`）：在 Proxy 线程中完成网卡 QP 连接、创建 CE 拷贝流与事件或挂载 `proxyAppendPtr`（`profilerTransport` 仅实现它与 `proxyProgress`）。',
        'proxyFree': 'Proxy 线程资源销毁回调（`proxy.cc:1074,1078` 调用）：通信器退出时释放 Proxy 侧持有的网络通信句柄、CUDA 流/事件与缓冲。',
        'proxyProgress': 'Proxy 线程**核心数据推进循环回调**（`proxy.cc:424` 挂入 `args->progress`）：后台线程高频轮询调用它，驱动 RDMA 收发、SHM/P2P CE 拷贝或 `profilerProxyProgress` 采集 GPU 计时器！',
        'proxyRegister': 'Proxy 线程用户缓冲区零拷贝注册回调（`proxy.cc:1504` 响应 `ncclProxyMsgRegister`）：在远端/本地 Proxy 中完成 IPC 显存导入（`p2pProxyRegister`）或网卡 RDMA 内存注册（`netProxyRegister`）。',
        'proxyDeregister': 'Proxy 线程用户缓冲区解注册回调（`proxy.cc:1507` 响应 `ncclProxyMsgDeregister`）：与 `proxyRegister` 配对，释放远端 IPC 映射或注销网卡 MR 句柄。',
    },
)

N[1069] = dict(
    expect='ncclPeerInfo',
    zh='集群成员硬件身份证',
    key=True,
    brief='通信器初始化时每个 rank 广播给全集群的“硬件名片”，存放在 ncclComm.peerInfo[nRanks] 中，是拓扑建图与传输层选型的核心依据。',
    what=(
        '通信器刚启动时，rank 0 并不知道 rank 1 和自己是不是在同一台物理机、是不是同一个进程、是不是在同一个容器挂载命名空间（`/dev/shm`）、或者是不是在同一个 GB200 NVL72 多机 NVLink（MNNVL）域里。\n\n'
        '因此在 `initTransportsRank()`（`src/init.cc:616-650`）中，每个 rank 先填写自己的 `ncclPeerInfo` 身份证，然后通过 Bootstrap `allGather` 交换给全集群，存进 [[ncclComm.peerInfo]] 数组！'
        '之后的拓扑裁剪、节点划分、P2P/SHM/NET `canConnect()` 判定、MNNVL 域检测和版本一致性检查，全都直接查这张 `peerInfo` 表。'
    ),
    life='作为 [[ncclComm.peerInfo]] 数组（长度 `nRanks + 1`，多 1 格给 CollNet 虚拟对端）在 `initTransportsRank()` 分配，由 `fillInfo()` 填写本卡信息并经 `bootstrapAllGather()` 汇总；通信器销毁时释放。',
    analogy='就像团队集合前每人先递一张“个人档案表”：上面写着你住哪栋楼（`hostHash`）、哪个房间（`pidHash`）、共用哪个电梯间（`shmDev`）、手机号和工位号（`cudaDev`/`busId`），调度员拿到全员档案表就能瞬间安排最快的沟通路线。',
    sections={
        'rank': '① 逻辑身份、设备号与算力硬件属性',
        'hostHash': '② 物理主机、进程与命名空间隔离指纹',
        'fabricInfo': '③ MNNVL 跨域互联与软件兼容性信息',
    },
    m={
        'rank': '该成员在当前通信器中的全局 rank 编号（`int`，`0 .. comm->nRanks - 1`）。',
        'cudaDev': '该成员在其所在主机上的 CUDA 逻辑设备号（`int`，受 `CUDA_VISIBLE_DEVICES` 影响）。',
        'nvmlDev': '该成员在其所在主机上的 NVML 物理设备索引（`int`，`init.cc:447`），用于匹配硬件拓扑图和打印日志里的 `rank[nvmlDev]`。',
        'gdrSupport': '该 GPU 硬件是否支持 GPUDirect RDMA（`int`，由 `ncclGpuGdrSupport()` 检测，`init.cc:636`）。',
        'hostHash': '物理主机 64 位哈希指纹（`uint64_t`，`getHostHash() + commHash`，`init.cc:621`）。比较 `info1->hostHash == info2->hostHash` 是判断两张卡是否在**同一台物理机**的最核心依据！',
        'pidHash': '操作系统进程 64 位哈希指纹（`uint64_t`，`getPidHash() + commHash`，`init.cc:622`）。比较 `pidHash` 相同且 `hostHash` 相同（`P2P_SAME_PID` 宏）即可判定两张 GPU 由**同一个进程**控制，可走最快的 `P2P_DIRECT` 裸指针直访！',
        'shmDev': '`/dev/shm` 挂载点对应的 Linux 文件系统设备号（`dev_t`，取自 `stat("/dev/shm").st_dev`，`init.cc:632`）。即使两进程在同一台物理机，如果跑在不同的 Docker/K8s 容器里且未共享 `/dev/shm`，它们的 `shmDev` 会不同，`shm.cc:91` 借此防止错误地走不可见的 SHM 路径！',
        'busId': '该 GPU 的 64 位编码 PCIe Bus ID（`int64_t`，由 `getBusId()` 生成），用来在全机拓扑中精确定位设备与检测同卡冲突。',
        'comm': '该 rank 所在进程中的 [[ncclComm]] 主机指针（`struct ncclComm*`）。仅在同进程多卡（`P2P_SAME_PID`）场景下有意义，跨进程时不可解引用。',
        'cudaCompCap': '该 GPU 的 CUDA 计算能力代号（`int`，如 A100=`80`、H100=`90`、B200=`100`），用来汇总通信器的 `minCompCap`/`maxCompCap` 以及决定 P2P Read 等架构特性。',
        'totalGlobalMem': '该 GPU 的总显存容量（`size_t`，向上对齐到 4 GB 整数倍，`init.cc:625`），用于 NVLS 内存分配与对称内存窗口规划参考。',
        'fabricInfo': 'NVML 查询到的多机 NVLink Fabric 集群信息（`nvmlGpuFabricInfoV_t`，含 `clusterUuid`、`cliqueId`、`state`，`init.cc:648`）。`ncclTopoCheckMNNVL()` 比对两个不同 `hostHash` 节点是否拥有相同的 `clusterUuid` 与 `cliqueId`，以此判定能否跨物理机直走 **MNNVL P2P**！',
        'cuMemSupport': '该节点是否启用了 CUDA Driver `cuMem` 虚拟内存管理 API（`int`，由 `ncclCuMemEnable()` 判定，受 [[env:NCCL_CUMEM_ENABLE]] 控制）。全集群所有 rank 都为 `1` 时，通信器才开启 `comm->cuMemSupport = 1`（`init.cc:893-902`）。',
        'version': '该节点所加载 NCCL 库的版本号整数（`int`，如 `22809`，来自 `ncclGetVersion()`，`init.cc:620`）。初始化时会校验所有 rank 的 NCCL 版本必须完全一致（`init.cc:895`）。',
    },
)

N[1070] = dict(
    expect='ncclConnect',
    zh='传输层通用建连握手信封',
    key=True,
    brief='固定 256 字节的不透明字节数组信封，供所有传输层在 setup() 与 connect() 之间通过 Bootstrap 网络交换各自私有握手结构。',
    what=(
        '不同传输层在建连时要发给对端的信息天差地别：P2P 要发 [[p2pConnectInfo]]（IPC 句柄、显存地址、是否 P2P Read），SHM 要发 [[shmConnectInfo]]（`/dev/shm` 文件后缀或 `cuMem` 描述符），NET 要发网卡监听句柄（`ncclNetHandle_t`），CollNet 要发 SHARP 建连句柄。\n\n'
        '为了让 `src/transport.cc` 的公共建连框架能统一打包、经 Bootstrap 一次性交换成百上千条连接信息而无需关心具体传输层细节，'
        'NCCL 定义了这个固定 `CONNECT_SIZE = 256` 字节的通用“信封” `ncclConnect`——每个传输层用 `static_assert(sizeof(私有结构) ≤ sizeof(ncclConnect))` 保证塞得下，强转指针读写即可！'
    ),
    life='在 `ncclTransportP2pSetup()`（`src/transport.cc`）与 `ncclTransportCollNetSetup()` 中按需在堆/栈上临时分配数组，经 `bootstrapSend`/`bootstrapRecv` 或 `bootstrapAllGather` 交换完后立即释放。',
    m={
        'data': '固定长度 `CONNECT_SIZE`（256 字节）的原始字节缓冲区（`char[256]`），承载具体传输层的私有建连结构体（如 [[p2pConnectInfo]]、[[shmConnectInfo]]、网络监听句柄等）。',
    },
)

N[1075] = dict(
    expect='匿名枚举@transport.h:139',
    zh='CollNet 连接方向索引枚举',
    brief='定义在 transport.h 中的无名枚举，约定 CollNet 虚拟对端连接数组中的两个固定槽位编号：0 表示接收、1 表示发送。',
    what=(
        '每条通道的 CollNet 虚拟对端（挂在 [[ncclChannel.collnetPeers]]）同时需要建立向交换机“发送（Reduce/Scatter）”和从交换机“接收（Broadcast/Gather）”两个方向的连接。'
        '这两个常量在 `ncclTransportCollNetSetup()`（`src/transport.cc:337`）和 CollNet 缓冲注册（`src/register/coll_reg.cc:72-74`）中用来区分方向并索引 `root->recv[0]` / `root->send[1]`。'
    ),
    life='编译期整型常量，定义于 `src/include/transport.h:139`。',
    m={
        'collNetRecv': '值 `0`：表示 **CollNet 接收方向**（对应 `root->recv[0]` 与 `collNetTransport.recv`），用于从集合网络接收归约/广播回传结果。',
        'collNetSend': '值 `1`：表示 **CollNet 发送方向**（对应 `root->send[1]` 与 `collNetTransport.send`），用于向集合网络发送本地数据参与在网归约。',
    },
)

N[1155] = dict(
    expect='匿名结构体@transport.cc:342',
    zh='CollNet 全集群建连汇总项',
    brief='定义在 ncclTransportCollNetSetup() 内的局部结构体，通过 allGather 收集全集群每个 rank 的 CollNet 握手信封及主控标记。',
    what=(
        '在建立 CollNet（SHARP 集合网络）连接时，每台物理机通常只选出少数几个“主控 rank（master）”对接网卡做跨机 SHARP 集合，其余本机 rank 通过机内通道向主控汇合。'
        '`ncclTransportCollNetSetup()`（`src/transport.cc:342-364`）分配一个长度为 `nRanks` 的该局部结构体数组 `allConnects`，经 `bootstrapAllGather` 汇总所有 rank 的信息，然后只把 `isMaster != 0` 的那些 rank 的 `connect` 抽出来传给 `collNetTransport.connect()` 完成全集群 SHARP 建群！'
    ),
    life='`ncclTransportCollNetSetup()`（`src/transport.cc:342`）函数内动态分配的临时数组 `allConnects`，建连完成后在同一函数末尾 `free`。',
    m={
        'isMaster': '布尔整型标记（`int`）：标记该 rank 在当前 CollNet 通道里是不是负责直接与网卡/SHARP 交换机通信的节点主控 rank（`1` 是主控、`0` 非主控）。',
        'connect': '该 rank 在 `setup()` 阶段产出的 256 字节通用建连握手信封（[[ncclConnect]]），仅当 `isMaster` 为真时被收集进 `masterConnects` 传给 `connect()`。',
    },
)

N[1642] = dict(
    expect='ringConnInfo',
    zh='Ring 建连全局能力汇总项',
    brief='定义在 ncclTransportRingConnect() 内的局部结构体，用于 Ring 建连结束后通过 allGather 同步全集群的 GDR 与 PXN 启用状态。',
    what=(
        '在 `ncclTransportRingConnect()`（`src/transport/generic.cc:11-36`）完成所有 Ring 通道的底层建连之后，不同机器上的网络配置可能略有差异（例如某一台机器不支持 GDR 或某一台机器触发了 PXN 中转）。\n\n'
        '为了保证全集群所有 rank 对 [[ncclComm.useGdr]] 和 [[ncclComm.useNetPXN]] 达成**完全一致的全局视图**（防止一端按 GDR/PXN 切块而另一端不按，导致死锁），'
        '每个 rank 把自己的本地标志填进 `ringConnInfo` 做一次 `bootstrapAllGather`：只要有任意一台不支持 GDR 则全局置 `comm->useGdr = false`，只要有任意一台用到了 PXN 则全局置 `comm->useNetPXN = true`！'
    ),
    life='`ncclTransportRingConnect()`（`src/transport/generic.cc:12`）函数内临时分配的 `ringInfo[nRanks]` 数组，完成全局归并后立刻释放。',
    m={
        'useNetPXN': '本 rank 在 Ring 建连中是否使用到了 PXN（PCIe × NVLink 经同机中间 GPU 转发至远端网卡，`bool`）。汇总采用逻辑或（OR）：任一 rank 为 `true` 则全局 [[ncclComm.useNetPXN]] 为 `true`。',
        'useGdr': '本 rank 在 Ring 建连中是否全部启用了 GPUDirect RDMA（`bool`）。汇总采用逻辑与（AND）：任一 rank 为 `false` 则全局 [[ncclComm.useGdr]] 为 `false`。',
    },
)

# ==============================================================================
# 第二部分：P2P 显存直连传输、句柄封装与 IPC 零拷贝注册（p2p.h / p2p.cc）
# ==============================================================================

N[894] = dict(
    expect='CUmemFabricHandle_st',
    zh='MNNVL Fabric 显存共享句柄（兼容定义）',
    brief='仅在 CUDART_VERSION 小于 12030（CUDA 12.3 之前）时启用的回退结构，封装 64 字节跨机 NVLink 域（MNNVL）显存共享句柄。',
    what=(
        'CUDA 12.3 正式引入了 `CU_MEM_HANDLE_TYPE_FABRIC` 与 `CUmemFabricHandle`（64 字节不透明句柄），让 **GB200 NVL72 等 MNNVL 集群中不同物理机上的 GPU** 也能像同机一样直接导出/导入彼此显存，无需通过 POSIX 文件描述符（UDS fd）传递！\n\n'
        '为了让用旧版 CUDA 12.0~12.2 编译出来的 NCCL 二进制文件依然能在新版驱动上动态加载并使用 Fabric Handle，`src/include/p2p.h:17-26` 在 `CUDART_VERSION 小于 12030` 时手工抄入了这份官方同构定义。'
    ),
    life='仅在 CUDA 12.3 之前的工具链编译时生效，作为 [[ncclCuDesc.handle]] 与 [[shmCuIpc.handle]] 的成员类型使用。',
    m={
        'data': '固定 64 字节（`CU_IPC_HANDLE_SIZE`）的不透明字节数组（`unsigned char[64]`），由驱动 `cuMemExportToShareableHandle(..., CU_MEM_HANDLE_TYPE_FABRIC)` 填充，可直接通过网络发给同一 NVLink Fabric 域内的远端物理机导入映射。',
    },
)

N[895] = dict(
    expect='ncclCuDesc',
    zh='cuMem 可共享内存描述符',
    brief='联合体：封装 CUDA Driver cuMem API 导出的跨进程/跨机显存共享凭据（同机 UDS 走 uint64_t 句柄换 fd，MNNVL 域走 64B Fabric Handle）。',
    what=(
        '现代 NCCL（开启 [[env:NCCL_CUMEM_ENABLE]]）不再用老旧的 `cudaIpcGetMemHandle`，而是用更灵活的 CUDA Driver `cuMem` 虚拟内存 API 分配和共享显存。\n\n'
        '导出给对端时有两种底层机制，正好由 `ncclCuDesc` 联合体二选一承载：\n'
        '- **同机跨进程（`CU_MEM_HANDLE_TYPE_POSIX_FILE_DESCRIPTOR`）**：不能直接把 fd 塞进网络包，因此先将 64 位 `CUmemGenericAllocationHandle` 塞进 `data` 发给对端，对端收到后再通过本机 Unix Domain Socket（`ncclProxyClientGetFdBlocking`，`p2p.cc:273`）找源进程 Proxy 换取真正的跨进程 POSIX 文件描述符 `fd`！\n'
        '- **MNNVL 多机直连（`CU_MEM_HANDLE_TYPE_FABRIC`）**：直接把驱动生成的 64 字节 `CUmemFabricHandle` 装进 `handle` 随网络发走，远端物理机直接 `cuMemImportFromShareableHandle` 导入！'
    ),
    life='内嵌在 [[ncclIpcDesc.cuDesc]] 中，在 P2P 建连（`ncclP2pAllocateShareableBuffer`）与用户显存 IPC 注册期间随建连信息/注册请求传递。',
    m={
        'data': '64 位无符号整数（`uint64_t`，源码注释 `Needs to hold a CUmemGenericAllocationHandle for UDS fd support`）。在 POSIX fd 模式下保存源进程的 `CUmemGenericAllocationHandle`，对端凭它经 UDS 向源 Proxy 请求 `SCM_RIGHTS` 传递文件描述符。',
        'handle': '64 字节的 MNNVL Fabric 显存共享句柄（`CUmemFabricHandle`，旧 CUDA 下见 [[CUmemFabricHandle_st]]），在跨物理机 NVLink 域内直接透传导入，无需 UDS。',
    },
)

N[896] = dict(
    expect='ncclIpcDesc',
    zh='P2P 显存共享通用描述符',
    key=True,
    brief='统一封装“旧版 CUDA IPC 句柄”与“新版 cuMem 描述符 + 分配句柄”的联合体，是 P2P 跨进程/跨机映射显存的核心通行证。',
    what=(
        'NCCL 的 P2P 传输层同时兼容两代 CUDA 显存共享体系，通过 `ncclIpcDesc` 联合体把两者合二为一：\n'
        '- **旧版路径（`devIpc`）**：使用 CUDA Runtime 经典的 `cudaIpcMemHandle_t`（`cudaIpcGetMemHandle` / `cudaIpcOpenMemHandle`），适用于禁用 `cuMem` 或传统 `cudaMalloc` 出来的用户显存。\n'
        '- **现代路径（`cuDesc` + `memHandle`）**：使用 CUDA Driver `cuMemCreate` 体系；跨进程/跨机时对端用 `cuDesc` 导入物理显存，**同进程多卡时对端则直接拿 `memHandle` 调用 `ncclCuMemAllocAddr()` 映射虚拟地址**（`p2p.cc:340`），省去导出的额外开销！'
    ),
    life='内嵌在 [[ncclP2pBuff.ipcDesc]] 和 [[p2pIpcExpInfo.ipcDesc]] 中，在 P2P 建连与 IPC 缓冲注册时构造并传递给对端。',
    m={
        'devIpc': '旧版 CUDA IPC 内存句柄（`cudaIpcMemHandle_t`，64 字节）。由 `cudaIpcGetMemHandle()` 导出、对端进程用 `cudaIpcOpenMemHandle()` 打开映射（`p2p.cc:234,299`）。',
        'cuDesc': '匿名子结构成员 1：`cuMem` 跨进程/跨机共享描述符（[[ncclCuDesc]]），承载 POSIX fd 兑换键或 MNNVL Fabric Handle。',
        'memHandle': '匿名子结构成员 2：源进程本地的物理显存分配句柄（`CUmemGenericAllocationHandle`）。同进程多卡共享时，目标 GPU 无需经 UDS 导出导入，直接把该 `memHandle` 映射到本卡地址空间并 `cuMemRelease()` 减一次引用（`p2p.cc:340-341`）。',
    },
)

N[1703] = dict(
    expect='p2pType',
    zh='P2P 显存直连模式枚举',
    key=True,
    brief='标识一条 P2P 连接实际采用的 4 种底层显存共享方式：同进程裸指针直访、中间卡中转、传统 CUDA IPC 或现代 cuMem/MNNVL。',
    what=(
        '在 `p2pSendSetup()`（`src/transport/p2p.cc:382-409`）与 `p2pRecvSetup()`（`p2p.cc:450-470`）中，NCCL 根据两张卡的进程关系、拓扑路径（是否需要中间 GPU 中转 NVLink）、以及 [[env:NCCL_CUMEM_ENABLE]] / [[env:NCCL_P2P_DIRECT_DISABLE]] 决定具体走哪一种 P2P 路径，记入 [[p2pResources.type]]，用于建连日志打印与资源释放分派。'
    ),
    life='定义于 `src/transport/p2p.cc:17`，保存在 [[p2pResources.type]] 中贯穿连接生命周期。',
    m={
        'P2P_DIRECT': '同进程多卡直接裸指针访问（`P2P_SAME_PID` 为真、未禁用 [[env:NCCL_P2P_DIRECT_DISABLE]] 且未启用 CE 拷贝）：两张卡在同一进程内开启 Peer Access 后直接解引用对方显存指针，开销最低。',
        'P2P_INTERMEDIATE': '中间 GPU 中转模式（`intermediateRank != -1`，对应拓扑路径 `PATH_NVB`）：两张卡之间没有直接 NVLink，但它们都与第三块中间 GPU 有 NVLink，于是把中转缓冲分配在 `intermediateRank` 的显存上借道通行！',
        'P2P_IPC': '传统跨进程 CUDA IPC 模式（`ncclCuMemEnable() == 0`）：使用 `cudaIpcGetMemHandle` / `cudaIpcOpenMemHandle` 跨进程映射显存。',
        'P2P_CUMEM': '现代 CUDA Driver `cuMem` 模式（`ncclCuMemEnable() != 0`）：同机跨进程经 UDS 传递 POSIX fd，多机 MNNVL 域经 `CUmemFabricHandle` 跨域映射显存，是 2.28.9 推荐且默认的主流模式。',
    },
)

N[1704] = dict(
    expect='ncclP2pBuff',
    zh='P2P 可共享显存缓冲描述',
    brief='封装一块由 Proxy 分配好的 P2P 共享显存块（控制面 + 数据缓冲）的裸指针、大小与 IPC/cuMem 描述符。',
    what=(
        '在 P2P 建连时，发送端或接收端会向对应 rank 的 Proxy 线程发送 `ncclProxyMsgSetup`（请求体为 [[ncclP2pRequest]]），'
        'Proxy 调用 `ncclP2pAllocateShareableBuffer()` 分配出包含 [[ncclSendMem]] 或 [[ncclRecvMem]] 以及协议缓冲区的显存块，并把结果装进 `ncclP2pBuff` 返回。\n\n'
        '随后 `ncclP2pBuff` 被嵌入 [[p2pConnectInfo]] 传给对端，`p2pMap()`（`src/transport/p2p.cc:323`）会根据是否同进程、是否 `cuMem` 决定是直接用 `directPtr`、还是用 `ipcDesc.memHandle` 本地映射、还是跨进程导入！'
    ),
    life='内嵌在 [[p2pConnectInfo.p2pBuff]] 和 [[p2pCuMemProxyInfo.p2pBuff]] 中，建连期间由 Proxy 填充、主线程 `p2pMap()` 消费。',
    m={
        'directPtr': '分配者在自身进程中拿到的 GPU 显存直接虚拟地址（`void*`）。若对端与分配者处于同一进程且走 `P2P_DIRECT`，可直接复用该指针无需 IPC 导入；同时也会记入 Proxy 连接的 `transportResources` 以便释放（`p2p.cc:659,681`）。',
        'size': '这块可共享显存的总字节大小（`size_t`，已按 `CUDA_IPC_MIN` 对齐，包含 `ncclSendMem`/`ncclRecvMem` 头部和紧随其后的协议数据缓冲区）。',
        'ipcDesc': '这块显存对应的跨进程/跨机共享描述符（[[ncclIpcDesc]]），承载 `devIpc` 或 `cuDesc` + `memHandle`。',
    },
)

N[1705] = dict(
    expect='ncclP2pRequest',
    zh='P2P 显存分配代理请求',
    brief='主线程发给 Proxy 线程（ncclProxyMsgSetup）的 P2P 显存分配参数：请求分配多少字节以及额外的 cuMem 句柄引用计数。',
    what=(
        '为什么 `p2pSendSetup`/`p2pRecvSetup` 不直接在主线程 `cudaMalloc`，而要发 `ncclP2pRequest` 给 `info->rank` 的 Proxy 线程去分配呢？\n\n'
        '关键在于 **`P2P_INTERMEDIATE`（中间卡中转）和统一资源托管**：当缓冲需要分配在另一块中间 GPU（`intermediateRank`）上时，必须由那个 `intermediateRank` 的 Proxy 线程在它自己的 CUDA 上下文里分配显存！'
        '而 `refcount` 则专门用于 `cuMem` 同进程多卡场景：同进程里每多一个别的 GPU 直接拿 `memHandle` 映射它，就预先把句柄引用计数多加 1，确保 `p2pMap()` 里调用 `cuMemRelease()` 后物理显存不会提前被释放（`p2p.cc:413-415`）！'
    ),
    life='在 `p2pSendSetup()`（`p2p.cc:411`）和 `p2pRecvSetup()`（`p2p.cc:471`）栈上临时构造，通过 `ncclProxyCallBlocking()` 发给 Proxy 的 `p2pSendProxySetup` / `p2pRecvProxySetup` 消费。',
    m={
        'size': '请求 Proxy 分配的共享显存总字节数（`size_t`，发送端含 `sizeof(ncclSendMem)` 及可选的 Read Simple 缓冲，接收端含 `sizeof(ncclRecvMem)` 及 LL/LL128/Simple 缓冲）。',
        'refcount': '需要为 `cuMem` 句柄额外预留的引用计数增量（`int`，取值 `0`、`1` 或 `2`）。每当 `myInfo` 或 `peerInfo` 与实际分配缓冲的 `info->rank` 同进程但不同 GPU 时各加 1（`p2p.cc:414-415`），配合同进程 `cuMemRetainAllocationHandle` / `cuMemRelease` 精确配平生命周期。',
    },
)

N[1706] = dict(
    expect='p2pConnectInfo',
    zh='P2P 建连握手信息包',
    key=True,
    brief='装入 256 字节 ncclConnect 信封中交换的 P2P 私有握手包：携带实际分配者 rank、是否 P2P Read、共享显存描述与 CE 共享内存句柄。',
    what=(
        '在 `p2pSendSetup()` 和 `p2pRecvSetup()` 中，本端把 [[ncclConnect]] 强转成 `p2pConnectInfo*` 填好后交给 Bootstrap 发给对端；'
        '对端在 `p2pSendConnect()` / `p2pRecvConnect()` 收到后，据此把对方（或中间卡）的 `ncclSendMem` / `ncclRecvMem` 与数据缓冲区映射到自己 GPU 的虚拟地址空间，完成双端闭环！'
    ),
    life='直接叠放在 [[ncclConnect.data]] 内存上（编译期由 `static_assert(sizeof(p2pConnectInfo) ≤ CONNECT_SIZE)` 保障），随建连握手过程创建与销毁。',
    m={
        'rank': '实际分配并持有这块 P2P 共享缓冲区的 GPU rank 编号（`int`）。普通直连时等于本端 `myInfo->rank`；走 `P2P_INTERMEDIATE` 中转时则等于第三块中间卡 `intermediateRank`（`p2p.cc:383,405`）。',
        'read': '是否启用 **P2P Read** 模式（`int`，`1` 表示接收方 GPU 主动从发送方显存读数据，适用于 A100 等特定架构并受 [[env:NCCL_P2P_READ_ENABLE]] 控制；`0` 表示常规 P2P Write，由发送方 GPU 主动写接收方显存；CE 拷贝模式下强制为 `0`）。',
        'p2pBuff': '本端（或中间卡）已分配好的显存缓冲区描述（[[ncclP2pBuff]]），供对端映射访问。',
        'desc': '仅在启用 P2P Copy Engine 模式（[[env:NCCL_P2P_USE_CUDA_MEMCPY]]）时有效：共享内存控制面 [[p2pShm]] 的 IPC 描述符（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]，源码注释 `Used by CE memcpy`），让接收方 GPU 与发送方 Proxy 线程通过共享主机内存同步 `head`/`tail`！',
    },
)

N[1708] = dict(
    expect='p2pShm',
    zh='P2P CE 拷贝控制面共享内存',
    brief='启用 NCCL_P2P_USE_CUDA_MEMCPY（P2P Copy Engine 拷贝模式）时，由发送端 Proxy 与接收端 GPU 共享的一对控制头。',
    what=(
        '默认 P2P 由 GPU SM 核函数直接做 `load/store` 跨卡搬运；但如果用户设置了 [[env:NCCL_P2P_USE_CUDA_MEMCPY]]`=1`，NCCL 会改由发送方后台 Proxy 线程调用 `cudaMemcpyAsync(..., cudaMemcpyDeviceToDevice)` 利用 GPU 硬件 Copy Engine 搬运数据！\n\n'
        '此时发送方 GPU 先把数据写到本地 `ceDevBuff`，通知发送方 Proxy；发送方 Proxy 用 Copy Engine 拷到接收方 `recvFifo` 后，再通过这块主机/设备双映射的 `p2pShm` 通知接收方 GPU（更新 `recvMem.tail`），接收方消费完再更新 `sendMem.head` 告知发送方！'
    ),
    life='在 `p2pSendProxySetup()`（`src/transport/p2p.cc:640`）中通过 `ncclShmAllocateShareableBuffer()` 分配，接收端在 `p2pRecvConnect()`（`p2p.cc:533`）中导入，释放时通过 `ncclShmIpcClose()` 关闭。',
    m={
        'sendMem': '接收端 GPU 用来回写消费进度 `head` 的发送控制面结构（[[ncclSendMem]]），同时映射到发送方 GPU 地址空间供其检查空槽（`p2p.cc:509,536`）。',
        'recvMem': '发送方 Proxy 在 Copy Engine 拷贝完成后用来推进 `tail` 的接收控制面结构（[[ncclRecvMem]]），映射给接收端 GPU 轮询数据到达（`p2p.cc:535,792`）。',
    },
)

N[1709] = dict(
    expect='p2pShmProxyInfo',
    zh='P2P CE 拷贝代理状态',
    brief='启用 NCCL_P2P_USE_CUDA_MEMCPY 时，发送端 Proxy 线程用于驱动异步 D2D Copy Engine 拷贝的全套资源与流水线状态。',
    what=(
        '当 P2P 启用 Copy Engine 搬运时，发送路径拆成两段异步流水线：\n'
        '1. **发送 GPU → 本地 `ceDevBuff`**：发送 GPU 写完一片后更新 `ceRecvMem->connFifo[slot].size` 与 `ceRecvMem->tail`；\n'
        '2. **发送 Proxy → 远端 `recvFifo`**：Proxy 线程在 `p2pSendProxyProgress()`（`src/transport/p2p.cc:747-798`）里看到 `ceRecvMem->tail` 前进后，在独立非阻塞流 `stream` 上发 `cudaMemcpyAsync(recvFifo + off, ceDevBuff + off, size, D2D)` 并插 `events[slot]`；事件完成后立刻推进 `shm->recvMem.tail` 唤醒接收 GPU！'
    ),
    life='作为 `p2pResources.proxyInfo` 副本传回主线程，同时在 Proxy 侧 `p2pSendProxySetup()`（`p2p.cc:634`）分配并挂在 `connection->transportResources` 上；在 `p2pSendProxyConnect()` 创建 `stream` 和 `events[8]`；在 `p2pSendProxyFree()` 销毁全部资源。',
    m={
        'shm': '指向 [[p2pShm]] 控制面共享内存的 **CPU 主机地址**（`struct p2pShm*`），发送方 Proxy 在拷贝完成后直接通过 CPU 写 `shm->recvMem.tail`（`p2p.cc:792`）。',
        'devShm': '同一块 [[p2pShm]] 映射出的 **GPU 设备可见地址**（`struct p2pShm*`），交给发送 GPU 轮询 `devShm->sendMem.head`（`p2p.cc:509`）。',
        'desc': '这块 [[p2pShm]] 的共享内存 IPC 描述符（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]），复制到 [[p2pConnectInfo.desc]] 发给接收端导入。',
        'ceRecvMem': '位于锁页主机内存的中间控制面（[[ncclRecvMem]] 指针，`p2p.cc:642`）。发送方 GPU 把数据写进 `ceDevBuff` 后，更新 `ceRecvMem->tail` 与 `ceRecvMem->connFifo[].size` 通知本机 Proxy 线程开始 CE 拷贝！',
        'ceDevBuff': '分配在发送方本地 GPU 显存的 Simple 协议中转缓冲区（`char*`，`p2p.cc:636`）。发送方 GPU 往这里写，Proxy 用 Copy Engine 从这里读并拷向接收端。',
        'recvFifo': '对端（接收方）GPU 显存中的 Simple 协议接收缓冲区地址（`char*`，在 `p2pSendProxyConnect()` 由主线程传入，`p2p.cc:691`），作为 `cudaMemcpyAsync` 的目的地址。',
        'step': 'Proxy 线程维护的 CE 拷贝进度基准步数（`uint64_t`，源码注释 `Used by CE memcpy progress only`），用来给每次新的 `ncclProxySubArgs` 对齐起始步号 `sub->base`（`p2p.cc:756`）。',
        'stream': '专用于执行异步 D2D Copy Engine 拷贝的非阻塞 CUDA 流（`cudaStream_t`，`p2p.cc:693` 创建、`p2p.cc:709` 销毁）。',
        'events': '长度为 `NCCL_STEPS`（8）的 `cudaEvent_t` 数组，与 8 个环形槽位一一对应：每发一条 `cudaMemcpyAsync` 就记录 `events[buffSlot]`，后续用非阻塞 `cudaEventQuery()` 轮询该槽位是否拷贝完成（`p2p.cc:781,787`）。',
    },
)

N[1710] = dict(
    expect='p2pResources',
    zh='P2P 连接主线程资源档案',
    key=True,
    brief='挂载在 ncclConnector.transportResources 上的 P2P 连接主线程资源结构，保存本端/远端显存映射、同进程标志及可选的 CE 代理状态。',
    what=(
        '每建立一条单向 P2P 连接（发送或接收），`p2pSendSetup()` / `p2pRecvSetup()` 都会分配一个 `p2pResources` 挂到 `connector->transportResources` 上。\n\n'
        '它最核心的职责有两件：\n'
        '1. **保存并管理映射生命周期**：记录当前连接的 [[p2pType]]、本地显存指针（`sendDevMem` 或 `recvDevMem`）、以及需要最终释放的 IPC 映射句柄（`sendMemIpc`、`recvMemIpc`）和同进程标志（`sendMemSameProc`、`recvMemSameProc`），因为同进程和跨进程在 `p2pSendFree()` / `p2pRecvFree()` 时调用的解映射 API 完全不同！\n'
        '2. **承载 CE 拷贝模式状态**：若开启 [[env:NCCL_P2P_USE_CUDA_MEMCPY]]，发送端用到 `proxyInfo`，接收端则直接用 `shm` / `devShm` / `desc` 导入共享控制面。'
    ),
    life='在 `p2pSendSetup()`（`p2p.cc:364`）或 `p2pRecvSetup()`（`p2p.cc:434`）中 `ncclCalloc` 分配；在 `p2pSendConnect()` / `p2pRecvConnect()` 补全对端映射；通信器销毁时由 `p2pSendFree()` / `p2pRecvFree()`（`p2p.cc:564-625`）逐项解映射并 `free`。',
    m={
        'type': '本条 P2P 连接采用的底层共享模式（[[p2pType]]：`P2P_DIRECT`、`P2P_INTERMEDIATE`、`P2P_IPC` 或 `P2P_CUMEM`）。',
        'sendDevMem': '匿名 union 成员 1（发送端有效）：指向发送侧控制面 [[ncclSendMem]] 的设备虚拟地址（在 `P2P Read` 模式下，紧跟其后的 `sendDevMem + 1` 还是 Simple 数据缓冲区）。',
        'recvDevMem': '匿名 union 成员 2（接收端有效）：指向接收侧控制面 [[ncclRecvMem]] 的设备虚拟地址（非 Read 模式下，紧跟其后的 `recvDevMem + 1` 即协议数据缓冲区）。',
        'sendMemIpc': '指向发送侧控制面显存的**需清理映射地址**（`void*`，由 `p2pMap()` 填回；非空时在 `Free()` 阶段根据 `cuMem` 与 `sendMemSameProc` 调用 `ncclCuMemFreeAddr` / `cudaIpcCloseMemHandle` 释放，`p2p.cc:568-603`）。',
        'sendMemSameProc': '标记 `sendMemIpc` 所映射的显存是否由**同一进程**分配（`int`，来自 `P2P_SAME_PID` 宏），决定释放时走同进程解映射还是跨进程 IPC 关闭路径。',
        'recvMemIpc': '指向接收侧控制面显存的**需清理映射地址**（`void*`，由 `p2pMap()` 填回，在 `Free()` 阶段对称释放，`p2p.cc:576-612`）。',
        'recvMemSameProc': '标记 `recvMemIpc` 所映射的显存是否由同一进程分配（`int`）。',
        'proxyInfo': '仅发送端开启 CE 拷贝模式（`useMemcpy`）时有效：从发送 Proxy 拷贝回来的 [[p2pShmProxyInfo]] 快照，主线程借它把 `ceRecvMem`、`ceDevBuff` 和 `devShm` 填入发送端 [[ncclConnInfo]]。',
        'shm': '仅接收端开启 CE 拷贝模式时有效：接收端导入的 [[p2pShm]] CPU 主机地址指针。',
        'devShm': '仅接收端开启 CE 拷贝模式时有效：接收端导入的 [[p2pShm]] GPU 设备可见地址，用来把 `devShm->recvMem.tail` 和 `devShm->sendMem.head` 挂给接收 GPU（`p2p.cc:535-536`）。',
        'desc': '仅接收端开启 CE 拷贝模式时有效：接收端保存的共享内存 IPC 描述符（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]），在 `p2pRecvFree()` 时传给 `ncclShmIpcClose()` 关闭（`p2p.cc:618`）。',
    },
)

N[1712] = dict(
    expect='p2pCuMemProxyInfo',
    zh='P2P cuMem 代理端信息包装',
    brief='定义在 p2p.cc 中对 ncclP2pBuff 的薄包装结构体，原本用于在 Proxy 侧封装 cuMem P2P 缓冲描述。',
    what=(
        '定义在 `src/transport/p2p.cc:89-91`，仅内嵌一个 [[ncclP2pBuff]] 字段。经核实 NCCL 2.28.9 源码，`p2pSendProxySetup` / `p2pRecvProxySetup` 已直接使用 `ncclP2pBuff` 作为响应缓冲，此结构体作为轻度封装保留在源码中。'
    ),
    life='仅定义于 `src/transport/p2p.cc:89-91`。',
    m={
        'p2pBuff': '内嵌的 P2P 可共享显存缓冲描述（[[ncclP2pBuff]]）。',
    },
)

N[898] = dict(
    expect='ncclIpcRegType',
    zh='P2P IPC 缓冲注册场景枚举',
    brief='区分用户显存 P2P IPC 零拷贝注册是用于点对点 Send/Recv 还是用于集合通信（如机内 AllGather/AllReduce 零拷贝）。',
    what=(
        '当用户开启本地注册（[[env:NCCL_LOCAL_REGISTER]]）或 CUDA Graph 自动注册（[[env:NCCL_GRAPH_REGISTER]]）并把一块用户显存通过 IPC 共享给同机/同域对端 GPU 时，'
        '`ncclIpcLocalRegisterBuffer()` 和 `ncclIpcGraphRegisterBuffer()` 接收 `ncclIpcRegType` 参数，决定按 P2P 还是 Collective 规则校验对齐和记录日志。'
    ),
    life='定义于 `src/include/p2p.h:43`，作为函数参数在 `src/register/p2p_reg.cc`、`src/register/coll_reg.cc` 与 `src/transport/p2p.cc` 之间传递。',
    m={
        'NCCL_IPC_SENDRECV': '值 `0`：用于**点对点（`ncclSend` / `ncclRecv`）**的 IPC 零拷贝注册（只需在发送/接收单个对端之间建立显存映射）。',
        'NCCL_IPC_COLLECTIVE': '值 `1`：用于**集合通信（Collective）**的 IPC 零拷贝注册（需要把本卡显存映射给同机多个集合对端，并把远端地址表填入 [[ncclTaskColl.sendbuffRmtAddrs]] / `recvbuffRmtAddrs`）。',
    },
)

N[1707] = dict(
    expect='p2pIpcExpInfo',
    zh='IPC 缓冲注册导出请求包',
    brief='本端向对端 Proxy 发起 ncclProxyMsgRegister 时发送的“用户显存导出凭证包”，让对端 Proxy 把本卡用户显存导入并映射成远端地址。',
    what=(
        '机内 IPC 用户显存零拷贝注册的核心步骤是“A 导出、B 的 Proxy 导入”：'
        '在 `ipcRegisterBuffer()`（`src/transport/p2p.cc:840-910`）中，本端 A 把用户显存所在底层分配基址的共享句柄（旧版 `cudaIpcMemHandle_t` 或 `cuMem` 的 `impFd` / Fabric Handle）、总大小和用户缓冲相对基址的 `offset` 全部装进 `p2pIpcExpInfo`，'
        '通过 `ncclProxyCallBlocking(..., ncclProxyMsgRegister)` 发给对端 B 的 Proxy；B 的 `p2pProxyRegister()`（`p2p.cc:1051`）据此导入映射，算出对端可见地址 `regAddr + offset` 传回给 A！'
    ),
    life='在 `ipcRegisterBuffer()`（`src/transport/p2p.cc:842`）栈上临时构造，作为 RPC 请求体发给对端 `p2pProxyRegister()` 消费后即销毁。',
    m={
        'ipcDesc': '待导出用户显存基址的 IPC/cuMem 描述符（[[ncclIpcDesc]]）：旧版 IPC 存 `devIpc`，MNNVL 存 `cuDesc.handle`，同进程 `cuMem` 存 `memHandle`。',
        'legacyIpcCap': '是否走旧版 `cudaIpcOpenMemHandle` 路径（`bool`：`true` 表示该用户显存是用传统 `cudaMalloc` 分配的，只能走 Legacy CUDA IPC；`false` 表示支持现代 `cuMem` 导入，`p2p.cc:852,855,880`）。',
        'impFd': '同机跨进程 `cuMem` POSIX fd 模式下，预先通过 UDS 传递给对端进程后在对端生效的文件描述符编号（`int`，由 `ncclProxyClientQueryFdBlocking()` 换得，`p2p.cc:864`）。对端 `p2pProxyRegister()` 用它调用 `cuMemImportFromShareableHandle()` 后立刻 `close(impFd)`（`p2p.cc:1071-1072`）。',
        'size': '底层整个可共享显存分配块的总字节大小（`size_t`），供对端 `cuMemAddressReserve` 与 `cuMemMap` 映射整块内存。',
        'offset': '用户注册记录起始地址 `regRecord->begAddr` 相对于底层显存分配基址 `baseAddr` 的字节偏移（`uintptr_t`，`p2p.cc:889`）。对端导入基址后加上此 `offset` 才得到精准的 `rmtRegAddr`（`p2p.cc:1063`）。',
    },
)

N[899] = dict(
    expect='ncclIpcImpInfo',
    zh='IPC 缓冲对端导入结果',
    brief='保存在注册缓存中的“对端已导入映射信息”，既用于后续同缓冲零拷贝直接复用，也作为解注册时发给对端 Proxy 的撤销凭据。',
    what=(
        '一旦对端 Proxy 完成了 [[p2pIpcExpInfo]] 的导入并返回远端虚拟地址 `rmtRegAddr`，本端就会把 `(rmtRegAddr, legacyIpcCap, offset)` 记在 `ncclIpcImpInfo` 中（内嵌于 [[ncclIpcRegInfo]] 并挂入 [[ncclReg.ipcInfos]] 缓存）。\n\n'
        '下次通信若再次命中同一块用户显存，直接查出 `impInfo.rmtRegAddr` 零延迟复用；当该缓冲被解注册时，再把整个 `ncclIpcImpInfo` 原样发给对端 Proxy 的 `p2pProxyDeregister()`（`p2p.cc:1040,1111`），对端用 `rmtRegAddr - offset` 还原映射基址并精确释放！'
    ),
    life='内嵌在 [[ncclIpcRegInfo.impInfo]] 中，存活于对应 [[ncclReg]] 注册记录的有效期，直到缓冲解注册时传给 `p2pProxyDeregister()` 并随 `ncclIpcRegInfo` 一起释放。',
    m={
        'rmtRegAddr': '该用户显存在**对端 GPU 虚拟地址空间**里映射出来的对应基址（`void*`，已经加上了 `offset`），GPU kernel 零拷贝时可直接拿它访问对端显存。',
        'legacyIpcCap': '该映射是否由旧版 `cudaIpcOpenMemHandle` 创建（`bool`）。解注册时据此决定调用 `cudaIpcCloseMemHandle()` 还是 `ncclCuMemFreeAddr()`（`p2p.cc:1110-1114`）。',
        'offset': '注册记录起始地址相对于底层显存映射基址的字节偏移（`uintptr_t`）。解注册时必须先用 `rmtRegAddr - offset` 退回到真正的映射起始基址，才能合法调用 `cudaIpcCloseMemHandle` 或 `cuMemUnmap`！',
    },
)

N[900] = dict(
    expect='ncclIpcRegInfo',
    zh='单对端 IPC 注册缓存条目',
    brief='挂在 ncclReg.ipcInfos[peerLocalRank] 里的缓存对象，把本卡一块已注册用户显存与某一个对端的导入地址及 Proxy 连接绑定在一起。',
    what=(
        '通信器缓存表里的每条注册记录 [[ncclReg]] 都包含一个按本地 rank 索引的数组 `ipcInfos[localRanks]`，里面放的就是 `ncclIpcRegInfo*`。\n\n'
        '每当成功向某个 `peerRank` 注册了当前用户显存，`ipcRegisterBuffer()`（`src/transport/p2p.cc:899-907`）就分配一个 `ncclIpcRegInfo`，记住是对哪个对端、通过哪条 `ipcProxyconn` 注册的以及导入结果 [[ncclIpcImpInfo]]，从而支持后续 O(1) 缓存命中和准确解注册。'
    ),
    life='在 `ipcRegisterBuffer()`（`p2p.cc:899`）中 `ncclCalloc` 分配并挂到 `regRecord->ipcInfos[peerLocalRank]`；在 `ncclIpcDeregBuffer()`（`p2p.cc:1038`）通知对端 Proxy 解除映射后释放。',
    m={
        'peerRank': '导入了本块显存的目标对端全局 rank 编号（`int`）。',
        'baseAddr': '本块用户显存在本卡上的底层分配起始地址（`void*`），用于日志追踪与解注册核对（`p2p.cc:901,1041`）。',
        'ipcProxyconn': '指向对端 rank Proxy 连接的描述符指针（[[ncclProxyConnector]] 指针）。解注册时直接通过它向对端 Proxy 发送 `ncclProxyMsgDeregister` 阻塞调用（`p2p.cc:1040`）。',
        'impInfo': '对端成功导入后的映射信息（[[ncclIpcImpInfo]]），包含对端映射地址 `rmtRegAddr`、`legacyIpcCap` 与 `offset`。',
    },
)

N[1713] = dict(
    expect='ncclIpcCleanupCallback',
    zh='CUDA Graph IPC 自动解注册回调',
    brief='内嵌 ncclCommCallback 的清理结构：在 CUDA Graph 捕获期间自动注册的 IPC 用户缓冲，随图销毁时自动触发 ncclCommGraphDeregister()。',
    what=(
        '当开启 [[env:NCCL_GRAPH_REGISTER]] 在 CUDA Graph 录制期间自动做 P2P IPC 零拷贝注册时，这张图可能会被反复重放成千上万次，因此注册必须跟图的生命周期绑定。\n\n'
        '`ncclIpcGraphRegisterBuffer()`（`src/transport/p2p.cc:1014-1020`）分配一个 `ncclIpcCleanupCallback` 并压入计划的 `cleanupQueue`；'
        '等到用户销毁该 CUDA Graph 触发 `reclaimPlan()` 时，回调 `cleanupIpc()`（`p2p.cc:989`）自动调用 `ncclCommGraphDeregister(obj->comm, obj->reg)` 递减引用并清理远端 IPC 映射！'
    ),
    life='在 `ncclIpcGraphRegisterBuffer()` 中分配并挂入 `cleanupQueue`；在计划回收触发 `cleanupIpc()` 执行解注册后释放自身。',
    m={
        'base': '通用通信器回调基座（[[ncclCommCallback]]，位于结构体首位以便强转），`base.fn` 指向 `cleanupIpc`。',
        'comm': '所属通信器指针（[[ncclComm]] 指针），传给 `ncclCommGraphDeregister()`。',
        'reg': '待减少图引用计数并按需清理的缓冲注册记录指针（[[ncclReg]] 指针）。',
    },
)

# ==============================================================================
# 第三部分：SHM 共享内存机内传输（shm.h / shm.cc）
# ==============================================================================

N[1048] = dict(
    expect='shmLegacyIpc',
    zh='传统 /dev/shm 共享内存描述',
    brief='基于 Linux /dev/shm 临时文件 mmap + cudaHostRegister 的传统共享内存 IPC 凭据（文件名后缀、句柄与大小）。',
    what=(
        '在禁用主机 `cuMem`（[[env:NCCL_CUMEM_HOST_ENABLE]]`=0`）或老版本 CUDA 驱动上，NCCL 的共享内存传输采用经典的 Linux POSIX 共享内存文件方式：'
        '发送端/接收端在 `/dev/shm/nccl-XXXXXX` 创建一个 6 位随机后缀的临时文件并 `mmap` + `cudaHostRegister` 映射给 CPU 和 GPU，把 6 字符后缀与大小写进 `shmLegacyIpc` 发给同机对端；对端拼出路径 `/dev/shm/nccl-%s` 打开同一文件即可共享内存（`src/transport/shm.cc:548-558,633-643`）！'
    ),
    life='内嵌在 [[shmIpcDesc.shmli]] 中；在 `ncclShmAllocateShareableBuffer()` 创建、对端 `ncclShmImportShareableBuffer()` 打开，最终在 `ncclShmIpcClose()` 中调用 `ncclShmClose(handle)` 解除映射。',
    m={
        'shmSuffix': '长度为 7 的字符数组（`char[7]`，6 位随机字符 + 结尾 `\\0`），存放 `/dev/shm/nccl-XXXXXX` 文件名的随机后缀部分（`shm.cc:550`）。',
        'handle': 'NCCL 内部 SHM 句柄指针（`ncclShmHandle_t`，指向 `ncclShmHandleInternal`），用于本进程后续调用 `ncclShmClose()` 时解除 `mmap`、`cudaHostUnregister` 并删除临时文件。',
        'shmSize': '这块共享内存文件的字节大小（`size_t`），对端打开并 `mmap` 时必须传入一致的大小。',
    },
)

N[1049] = dict(
    expect='shmCuIpc',
    zh='cuMem 可共享主机内存描述',
    brief='基于 CUDA Driver cuMem Host Allocation（CU_MEM_LOCATION_TYPE_HOST_NUMA）的现代共享主机内存 IPC 凭据。',
    what=(
        '从 CUDA 12.x 开始，CUDA Driver `cuMem` API 不仅支持分配 GPU 显存，还支持分配**NUMA 亲和且可跨进程共享的锁页主机内存**（受 [[env:NCCL_CUMEM_HOST_ENABLE]] 控制）！\n\n'
        '相比传统 `/dev/shm` 文件，它完全不占用 `/dev/shm` 空间（容器里 `/dev/shm` 常常只有 64MB 很容易爆掉！），而且天然绑定在离 GPU 最近的 CPU NUMA 节点上！'
        '`shmCuIpc` 记录导出给对端的 `handle`/`data`（与 [[ncclCuDesc]] 同理：MNNVL 走 `FabricHandle`，同机走 `data` 经 UDS 换 fd）以及本进程的映射地址 `ptr` 和大小 `size`。'
    ),
    life='内嵌在 [[shmIpcDesc.shmci]] 中；由 `ncclShmAllocateShareableBuffer()` / `ncclShmImportShareableBuffer()` 填充，关闭时调用 `ncclCuMemHostFree(desc->shmci.ptr)` 释放（`shm.cc:652`）。',
    m={
        'handle': '匿名 union 成员 1：`CUmemFabricHandle` 共享句柄（`shm.cc:539,593`），在支持 Fabric Handle 时直接导出导入。',
        'data': '匿名 union 成员 2：源进程本地的 `CUmemGenericAllocationHandle`（`shm.cc:537,589`），在 POSIX fd 模式下作为 UDS 兑换文件描述符的凭据。',
        'ptr': '本进程映射出来的共享主机内存基址（`void*`，同时作为释放时传给 `ncclCuMemHostFree()` 的地址，`shm.cc:542,627,652`）。',
        'size': '这块可共享主机内存的总字节大小（`size_t`）。',
    },
)

N[1051] = dict(
    expect='shmIpcDesc',
    zh='共享内存统一 IPC 描述符',
    key=True,
    brief='typedef 别名 ncclShmIpcDesc_t；用 legacy 标志在传统 /dev/shm（shmLegacyIpc）与现代 cuMem 主机内存（shmCuIpc）之间无缝切换。',
    what=(
        'NCCL 里所有需要跨进程共享主机内存的地方——不仅包括 `shmTransport` 自身，还包括 P2P Copy Engine 模式的 [[p2pShm]]——全部统一使用 `shmIpcDesc`（别名 `ncclShmIpcDesc_t`）！'
        '它把“旧 `/dev/shm` 文件映射”和“新 `cuMem` 主机内存”藏在同一个 `union` 里，靠 `legacy` 标志自动分派分配、导入和关闭逻辑（`src/transport/shm.cc:520-660`）。'
    ),
    life='内嵌在 [[shmConnectInfo.desc]]、[[shmSendResources.remDesc]]、[[shmRecvResources.remDesc]]、[[shmProxyInfo.desc]] 以及 [[p2pConnectInfo.desc]] / [[p2pResources.desc]] 中，随连接建立和释放。',
    m={
        'shmli': '匿名 union 成员 1：传统 `/dev/shm` 共享内存描述符（[[shmLegacyIpc]]），当 `legacy == true` 或系统不支持主机 `cuMem` 时有效。',
        'shmci': '匿名 union 成员 2：现代 `cuMem` 主机共享内存描述符（[[shmCuIpc]]），当 `legacy == false` 且驱动支持 `cuMem` 主机分配时有效。',
        'legacy': '是否强制使用传统 `/dev/shm` 路径的布尔标志（`bool`：`true` 走 `shmli`，`false` 优先尝试 `shmci` 失败再回退 `shmli`）。',
    },
)

N[1714] = dict(
    expect='shmBuffInfo',
    zh='SHM 主机-设备双视角指针',
    brief='成对保存同一块锁页共享内存的 CPU 主机地址（hptr）和 GPU 设备可见地址（dptr）。',
    what=(
        '一块经过 `cudaHostRegister`（或 `cuMem` 主机映射）的共享内存，**CPU 线程**和 **GPU kernel** 访问它时可能使用不同的虚拟地址（`hptr` 给 CPU Proxy 读写，`dptr` 给 GPU kernel 读写）。\n\n'
        '在 `shmSendProxySetup()` / `shmRecvProxySetup()`（`src/transport/shm.cc:470,491`）中，Proxy 分配好共享内存后把 `(hptr, dptr)` 塞进 `shmBuffInfo`（嵌入 [[shmConnectInfo.buf]]）一并返回给主线程，主线程随即保存进 `hostMem` 和 `devHostMem`。'
    ),
    life='内嵌在 [[shmConnectInfo.buf]] 中，在 SHM 建连 `proxySetup` → `setup` 期间传递。',
    m={
        'hptr': '共享内存在 **CPU 主机地址空间** 中的指针（`void*`），赋给 `resources->hostMem`，供后台 Proxy 线程直接通过 CPU 读写控制面或作为 `cudaMemcpyAsync` 的主机端地址。',
        'dptr': '同一块共享内存映射给 **GPU 设备** 的零拷贝访问指针（`void*`），赋给 `resources->devHostMem`，填入 [[ncclConnInfo]] 供 GPU kernel 直接读写！',
    },
)

N[1715] = dict(
    expect='shmConnectInfo',
    zh='SHM 建连握手信息包',
    brief='装入 256 字节 ncclConnect 信封的 SHM 私有握手包，用来在同机两张 GPU 之间交换各自的共享内存描述符与地址。',
    what=(
        '在 `shmSendSetup()` / `shmRecvSetup()` 中，本端先请本机 Proxy 分配好己方共享内存（发送端分配 `ncclSendMem` + 可选数据缓冲，接收端分配 `ncclRecvMem` + 可选数据缓冲，数据缓冲放在哪一侧由 [[env:NCCL_SHM_LOCALITY]] 决定），'
        '把本端 `rank`、`desc` 和 `buf` 装进 `shmConnectInfo` 经 Bootstrap 发给同机对端；对端收到后调用 `ncclShmImportShareableBuffer()` 导入这块共享内存即可完成连接！'
    ),
    life='叠放在 [[ncclConnect.data]] 上，在 SHM `setup()` 到 `connect()` 握手期间临时使用。',
    m={
        'rank': '分配这块共享内存的本端 rank 编号（`int`，`shm.cc:124`），对端在 `cuMem` 模式下需要知道它是谁才能经 UDS 向该 rank 的 Proxy 请求文件描述符。',
        'desc': '这块共享内存的统一 IPC 描述符（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]），对端凭它打开 `/dev/shm` 文件或导入 `cuMem` 主机内存。',
        'buf': '本端 Proxy 返回的主机/设备双视角指针（[[shmBuffInfo]]），仅由本端主线程在 `setup()` 中本地读取保存，对端不会直接解引用它而是重新导入自己的地址。',
    },
)

N[1716] = dict(
    expect='shmSendResources',
    zh='SHM 发送端主线程资源',
    brief='挂载在 SHM 发送连接 connector->transportResources 上的资源档案，成对保存本端 sendMem 与导入的对端 recvMem 的 CPU/GPU 双地址。',
    what=(
        '一条 SHM 发送连接需要同时看见两块共享内存：\n'
        '1. **己方分配的 `ncclSendMem`**（`hostMem` / `devHostMem`）：里面有 `head`，若 [[env:NCCL_SHM_LOCALITY]]`=1`（发送侧本地性），数据缓冲区也紧贴在它后面；\n'
        '2. **从对端导入的 `ncclRecvMem`**（`remHostMem` / `devRemHostMem`）：里面有 `tail` 和 `connFifo`，默认（接收侧本地性）数据缓冲区紧贴在它后面！\n\n'
        '如果开启了 [[env:NCCL_SHM_USE_CUDA_MEMCPY]]（由 Copy Engine 帮发送 GPU 把显存拷进共享内存），`shmSendConnect()`（`shm.cc:184`）还会把 `hostMem`/`remHostMem` 打包成 [[shmProxyInfo]] 交给发送 Proxy！'
    ),
    life='在 `shmSendSetup()`（`shm.cc:109`）分配并挂在 `send->transportResources`；在 `shmSendConnect()` 导入对端共享内存；在 `shmSendFree()`（`shm.cc:227`）关闭 `remDesc` 并释放自身。',
    m={
        'remHostMem': '导入的对端接收控制面 [[ncclRecvMem]] 的 **CPU 主机地址**，若开启 SHM CE 拷贝则传给 Proxy 线程用来推进 `recvMem->tail` 和写 `connFifo.size`。',
        'devRemHostMem': '导入的对端 [[ncclRecvMem]] 的 **GPU 设备地址**，默认（未开 CE 拷贝）直接把 `devRemHostMem->tail` 和 `devRemHostMem->connFifo` 填入发送端 [[ncclConnInfo]]。',
        'remDesc': '导入对端共享内存时得到的本进程 IPC 句柄（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]），在 `shmSendFree()` 中传给 `ncclShmIpcClose()` 解除映射（`shm.cc:230`）。',
        'hostMem': '本端分配的发送控制面 [[ncclSendMem]] 的 **CPU 主机地址**。',
        'devHostMem': '本端分配的 [[ncclSendMem]] 的 **GPU 设备地址**，把 `&devHostMem->head` 挂给发送 GPU 轮询消费进度（`shm.cc:177`）。',
    },
)

N[1717] = dict(
    expect='shmRecvResources',
    zh='SHM 接收端主线程资源',
    brief='shmSendResources 的镜像结构，挂载在 SHM 接收连接 connector->transportResources 上，保存本端 recvMem 与导入的对端 sendMem 双地址。',
    what=(
        '与 [[shmSendResources]] 完全对称：接收端本端分配的是 [[ncclRecvMem]]（`hostMem` / `devHostMem`），从发送端导入的是 [[ncclSendMem]]（`remHostMem` / `devRemHostMem`）。'
        '未开 CE 拷贝时，接收 GPU 直接轮询 `devHostMem->tail`、读取共享内存数据并更新 `devRemHostMem->head`；若开启 CE 拷贝（`NCCL_SHM_MEMCPY_MODE` 包含接收端），则由接收 Proxy 用 Copy Engine 从共享内存 `shmFifo` 拷进本地 GPU 显存 `devFifo` 再通知接收 GPU！'
    ),
    life='在 `shmRecvSetup()`（`shm.cc:138`）分配；在 `shmRecvConnect()` 导入发送端共享内存；在 `shmRecvFree()`（`shm.cc:237`）关闭 `remDesc` 并释放自身。',
    m={
        'remHostMem': '导入的对端发送控制面 [[ncclSendMem]] 的 **CPU 主机地址**。',
        'devRemHostMem': '导入的对端 [[ncclSendMem]] 的 **GPU 设备地址**，把 `&devRemHostMem->head` 填入接收端 [[ncclConnInfo.head]] 供接收 GPU 回写消费进度。',
        'remDesc': '导入对端共享内存时得到的 IPC 描述符（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]），在 `shmRecvFree()` 中关闭（`shm.cc:240`）。',
        'hostMem': '本端分配的接收控制面 [[ncclRecvMem]] 的 **CPU 主机地址**，若接收端开启 CE 拷贝则传给接收 Proxy 轮询发送方推进的 `tail`。',
        'devHostMem': '本端分配的 [[ncclRecvMem]] 的 **GPU 设备地址**，默认把 `&devHostMem->tail` 填入接收端 [[ncclConnInfo.tail]]。',
    },
)

N[1718] = dict(
    expect='shmProxyInfo',
    zh='SHM 代理端状态与 CE 拷贝资源',
    key=True,
    brief='挂载在 SHM Proxy 连接上的状态结构，既托管本端共享内存的释放句柄，又在开启 NCCL_SHM_USE_CUDA_MEMCPY 时驱动 D2H / H2D Copy Engine 拷贝。',
    what=(
        '直接让 GPU SM 核函数跨 PCIe 逐字节读写主机共享内存（零拷贝访问），在某些平台上带宽不如 GPU 专用 DMA 拷贝引擎（Copy Engine）。'
        '因此用户可开启 [[env:NCCL_SHM_USE_CUDA_MEMCPY]]（并可用 [[env:NCCL_SHM_MEMCPY_MODE]] 选择发送端、接收端或双端使用 CE）：\n'
        '- **发送端 CE（`shmSendProxyProgress`，`shm.cc:343`）**：发送 GPU 写本地显存 `devFifo` → 更新 `ceRecvMem` → Proxy 用 `cudaMemcpyAsync(..., DeviceToHost)` 拷到主机共享内存 `shmFifo` → 事件完成后更新共享 `recvMem->tail`；\n'
        '- **接收端 CE（`shmRecvProxyProgress`，`shm.cc:402`）**：Proxy 看到共享 `recvMem->tail` 前进 → 用 `cudaMemcpyAsync(..., HostToDevice)` 从 `shmFifo` 拷到接收卡显存 `devFifo` → 事件完成后更新 `ceRecvMem->tail` 唤醒接收 GPU！'
    ),
    life='在 `shmSendProxySetup()` / `shmRecvProxySetup()`（`shm.cc:464,485`）中分配并保存 `desc`；若启用 CE，则在 `shmSendProxyConnect()` / `shmRecvProxyConnect()` 分配 `devFifo`、`ceRecvMem`、`stream`、`events[8]`；在 `shmSendProxyFree()` / `shmRecvProxyFree()`（`shm.cc:304-340`）中彻底销毁。',
    m={
        'ceRecvMem': '分配在锁页主机内存的中间控制面（[[ncclRecvMem]] 指针，`shm.cc:258`）：发送端用它接收本卡 GPU 的完成信号，接收端用它通知本卡 GPU 新数据已拷入 `devFifo`。',
        'devFifo': '分配在本卡 **GPU 显存**中的 Simple 协议中转缓冲区（`char*`，`shm.cc:257`），让 GPU kernel 只访问高速本地显存，把慢速 PCIe 搬运全交给 Proxy 的 Copy Engine。',
        'shmFifo': '主机共享内存中的 Simple 协议数据区指针（`char*`，来自 `shmSendConnect`/`shmRecvConnect`），充当发送端 D2H 拷贝的目的地和接收端 H2D 拷贝的数据源（`shm.cc:373,432`）。',
        'sendMem': '共享内存中的 [[ncclSendMem]] 主机指针，用于接收端 Proxy 回写消费进度 `head` 或发送端 Proxy 检查空槽。',
        'recvMem': '共享内存中的 [[ncclRecvMem]] 主机指针，发送端 Proxy 拷贝完毕后写 `recvMem->connFifo[slot].size` 和 `recvMem->tail` 通知对端，接收端 Proxy 轮询它发现新数据（`shm.cc:375,387`）。',
        'step': 'Proxy 线程维护的当前 SHM CE 拷贝步进游标（`uint64_t`），用来给每次新的 `ncclProxySubArgs` 设定 `sub->base`（`shm.cc:349,408`）。',
        'stream': '专用于执行异步 D2H / H2D 拷贝的非阻塞 CUDA 流（`cudaStream_t`）。',
        'events': '长度为 `NCCL_STEPS`（8）的 `cudaEvent_t` 数组，追踪 8 个环形槽位各自的 `cudaMemcpyAsync` 完成状态。',
        'desc': '本端 Proxy 分配的主机共享内存 IPC 描述符（`ncclShmIpcDesc_t`，即 [[shmIpcDesc]]），在 `ProxyFree()` 中通过 `ncclShmIpcClose()` 关闭并释放共享内存（`shm.cc:317,336`）。',
    },
)

N[1719] = dict(
    expect='shmRequest',
    zh='SHM 共享内存分配代理请求',
    brief='主线程发给本机 Proxy（ncclProxyMsgSetup）的共享内存分配参数：请求的字节大小与是否使用传统 /dev/shm 模式。',
    what=(
        '在 `shmSendSetup()`（`shm.cc:115-122`）和 `shmRecvSetup()`（`shm.cc:146-152`）中，主线程把需要分配的共享内存大小和模式装进 `shmRequest` 发给本机 Proxy，由 Proxy 执行 `ncclShmAllocateShareableBuffer()` 分配并返回 [[shmConnectInfo]]。'
    ),
    life='`shmSendSetup()` / `shmRecvSetup()` 栈上临时变量，随阻塞 Proxy RPC 传递并在返回后销毁。',
    m={
        'size': '请求 Proxy 分配的共享内存总字节数（`size_t`，包含控制面头 `ncclSendMem`/`ncclRecvMem` 以及归属本侧时的协议数据缓冲区）。',
        'legacy': '是否采用传统 `/dev/shm` 文件映射模式（`bool`）：当两个对端处于同一进程或系统关闭了主机 `cuMem`（[[env:NCCL_CUMEM_HOST_ENABLE]]）时为 `true`，否则为 `false` 走 `cuMem` 主机共享内存（`shm.cc:117-120`）。',
    },
)

# ==============================================================================
# 第四部分：NVLS（NVLink Sharp）与 CollNet 共享资源（transport.h / nvls.cc）
# ==============================================================================

N[1071] = dict(
    expect='ncclNvlsSharedRes',
    zh='NVLS 多播共享资源池',
    key=True,
    brief='挂载在 ncclComm.nvlsResources 上的 NVLink Sharp（NVSwitch 硬件多播归约）全套显存资源与父子共享对象（需 CUDA 12.1+）。',
    what=(
        '在配备 **NVSwitch 3.0+（Hopper H100 / Blackwell B200）** 的机器上，**NVLS（NVLink Sharp）** 可以让多块 GPU 把数据写进同一个**多播虚拟地址（Multicast VA）**，由 NVSwitch 交换芯片在硬件内部直接做高速归约并多播写回所有卡，把单卡 NVLink 带宽利用率翻倍！\n\n'
        '为了让 GPU kernel 与 NVSwitch 协同工作，`ncclNvlsSharedRes`（仅 `CUDART_VERSION >= 12010` 编译）统一管理两对成双成对的虚拟内存映射：\n'
        '1. **数据缓冲区（`ucBuff` 单播地址 + `mcBuff` 多播地址）**：物理显存是同一块，映射到 `ucBuff` 时读写只作用于本卡，映射到 `mcBuff` 时一次 `multimem.ld_reduce` / `multimem.st` 指令就能跨所有成员 GPU 同时硬件归约/多播！\n'
        '2. **信用/同步缓冲区（`ucCredit` + `mcCredit`）**：同样用“单播 + 多播”双视角映射存放各通道各 Head 的 [[ncclSendMem]] / [[ncclRecvMem]] 信用信号！\n'
        '3. **父子通信器共享与本机交换区**：通过 `refCount` 允许 `ncclCommSplit` 分裂出的子通信器直接共享父通信器的 NVLS 资源；并用 `nvlsShmem`（共享内存集合缓冲）在零拷贝注册用户显存时于本机各 GPU 之间快速交换 [[localRegData]]。'
    ),
    life='在 `ncclNvlsSetup()`（`src/transport/nvls.cc:390-480`）中创建（或递增父通信器的 `refCount` 共享）并分配信用缓冲 `Credit`；数据缓冲 `Buff` 在首次使用 NVLS 时由 `ncclNvlsBufferSetup()`（`nvls.cc:327`）延迟分配；通信器销毁时 `ncclNvlsFree()` 递减 `refCount`，归零后逐一 `cuMulticastUnbind` / 解映射并释放。',
    analogy='就像给机房里 8 块 GPU 配了一套“广播对讲机系统”：每块卡既有私人收件箱地址（`ucBuff` 单播），又共同绑定到同一个公共频道地址（`mcBuff` 多播）——往公共频道喊一声，NVSwitch 交换机直接把大家的声音合成为一份同时广播回每个人耳边！',
    sections={
        'refCount': '① 共享计数、初始化状态与 CUDA 权限配置',
        'creditUCSize': '② 信用区与数据区的多播（MC）/ 单播（UC）内存映射',
        'nChannels': '③ 通道规格与本机零拷贝注册交换区',
    },
    m={
        'refCount': '原子引用计数（`int`，新建为 `1`，父子通信器共享时递增，`nvls.cc:400,412,520`）。归零时 `ncclNvlsFree()` 才真正解绑并释放所有多播/单播显存与共享内存。',
        'inited': '标志 NVLS 的**数据缓冲区（`ucBuff`/`mcBuff`）是否已经完成延迟分配**（`bool`，初始 `false`，在 `ncclNvlsBufferSetup()` 分配完成后置 `true`，`nvls.cc:329,373`）。',
        'bufProp': '预留的数据多播对象属性结构体（`CUmulticastObjectProp`）。经核实 2.28.9 源码，`nvlsAllocateMem()` 内部已改为在栈上临时构造 `mcprop`，此字段当前保留未使用。',
        'signalProp': '预留的信号/信用多播对象属性结构体（`CUmulticastObjectProp`）。同上，当前在 2.28.9 源码中保留未使用。',
        'accessDesc': 'CUDA 虚拟内存访问权限描述符（`CUmemAccessDesc`，在 `nvls.cc:428-431` 设为本卡 GPU 具备 `PROT_READWRITE` 读写权限），传给 `nvlsAllocateMem()` 映射所有单播/多播显存。',
        'dev': '本卡对应的 CUDA 设备号（`int`，取自 `comm->cudaDev`，`nvls.cc:432`），调用 `cuMulticastAddDevice()` / `cuMulticastUnbind()` 绑定和解绑多播组时使用。',
        'creditUCSize': '信用/同步缓冲区单播侧（Unicast）的物理显存分配字节大小（`size_t`），按多播粒度对齐。',
        'creditMCSize': '信用/同步缓冲区多播侧（Multicast）虚拟地址空间映射字节大小（`size_t`）。',
        'buffUCSize': '数据缓冲区单播侧（Unicast）的物理显存分配字节大小（`size_t`）。',
        'buffMCSize': '数据缓冲区多播侧（Multicast）虚拟地址空间映射字节大小（`size_t`）。',
        'mcBuffHandle': 'NVLS 数据缓冲区对应的 CUDA **多播对象句柄**（`CUmemGenericAllocationHandle`，由 `cuMulticastCreate` 创建或导入）。',
        'mcCreditHandle': 'NVLS 信用/同步缓冲区对应的 CUDA **多播对象句柄**（`CUmemGenericAllocationHandle`）。',
        'mcBuff': 'NVLS 数据缓冲区的**多播虚拟地址基址**（`char*`），按通道和 Head 切片后填入 NVLS 虚拟对端的 `recv[0].conn.buffs` / `send[0].conn.buffs`（`nvls.cc:355,359`）。',
        'mcCredit': 'NVLS 信用/同步缓冲区的**多播虚拟地址基址**（`char*`，`nvls.cc:453,468`），用于多播广播同步信用。',
        'ucBuffHandle': 'NVLS 数据缓冲区本卡物理显存的**单播分配句柄**（`CUmemGenericAllocationHandle`），已绑定到 `mcBuffHandle` 之上。',
        'ucCreditHandle': 'NVLS 信用/同步缓冲区本卡物理显存的**单播分配句柄**（`CUmemGenericAllocationHandle`）。',
        'ucBuff': 'NVLS 数据缓冲区的**本卡单播虚拟地址基址**（`char*`），切片后填入 NVLS 虚拟对端的 `send[1].conn.buffs` / `recv[1].conn.buffs`（`nvls.cc:354,358`）。',
        'ucCredit': 'NVLS 信用/同步缓冲区的**本卡单播虚拟地址基址**（`char*`，`nvls.cc:447,462`）。',
        'nChannels': '这套共享 NVLS 资源所支持的最大 NVLS 通道数（`int`）。子通信器共享父资源时，自身的 `comm->nvlsChannels` 会被截断至不超过 `parent->nvlsResources->nChannels`（`nvls.cc:394,420`）。',
        'nHeads': '本机参与 NVLS+Tree 跨机转发的 Head GPU 个数（`int`，取自 `comm->channels[0].nvls.nHeads`，决定信用区与数据区需要划分多少份 Head 槽位）。',
        'nvlsShmem': '本机跨进程共享内存集合缓冲控制块（[[ncclShmemCollBuff]]，双缓冲乒乓结构），让同机 GPU 在做 NVLS 用户显存零拷贝注册时通过极速共享内存 `ncclShmemAllgather()` 交换 [[localRegData]]，无需走慢速 Bootstrap 网络（`nvls.cc:501-505,593`）！',
        'nvlsShmemHandle': '与 `nvlsShmem` 对应的底层 `/dev/shm` 句柄（`void*`，仅非 MNNVL 本机模式有效，`nvls.cc:488-522`），在 `ncclNvlsFree()` 时关闭释放。',
    },
)

N[1700] = dict(
    expect='graphRegData',
    zh='旧版 NVLS 图注册交换数据（已由 localRegData 统一）',
    brief='定义在 nvls.cc 中的轻量偏移与大小结构体；经核实 2.28.9 源码，本地与 Graph 两种 NVLS 缓冲注册已统一改用信息更全的 localRegData。',
    what=(
        '在进行 NVLS 用户显存零拷贝注册时，所有参与的本地 GPU 必须先互相核对各自用户缓冲的偏移与大小是否满足多播对齐要求。'
        '经核实 NCCL 2.28.9 源码（`src/transport/nvls.cc:20,548,682`），当前版本的 `nvlsRegisterBuffer()` 与 `ncclNvlsGraphRegisterBuffer()` 均已统一使用 [[localRegData]]，`graphRegData` 仅保留在文件顶部未再实例化。'
    ),
    life='仅定义于 `src/transport/nvls.cc:20-23`（条件编译 `CUDART_VERSION >= 12010`）。',
    m={
        'offset': '用户显存指针相对于其底层物理分配基址的字节偏移（`uintptr_t`）。',
        'size': '用户显存缓冲区的字节长度（`size_t`）。',
    },
)

N[1701] = dict(
    expect='localRegData',
    zh='NVLS 零拷贝注册跨卡核对包',
    brief='nvls.cc 在把用户显存绑定进 NVLS 多播对象前，本机/同域各 GPU 通过 Allgather 互相交换的注册记录、偏移与句柄能力核对包。',
    what=(
        '要把所有 GPU 上用户的 `sendbuff` / `recvbuff` 零拷贝绑定到同一个 **NVSwitch 多播对象**（`cuMulticastBindMem`），硬件有一条非常严格的铁律：'
        '**所有 GPU 上该缓冲相对于底层 `cuMem` 分配基址的 `offset` 必须完全一致**，而且每张卡的内存必须支持对应的 `handleTypes` 且都具备 `NVLS_REG_POSSIBLE` 标记！\n\n'
        '因此 `nvlsRegisterBuffer()`（`src/transport/nvls.cc:548-615`）和 `nvlsGroupRegisterBuffer()`（`nvls.cc:682-720`）会先把每张卡的 `localRegData` 经共享内存或 Bootstrap 做一次 `Allgather`，确认全员对齐一致、取所有人 `regUCSize` 的最小值 `minSize` 后，才真正创建多播对象并绑定显存！'
    ),
    life='在 `nvlsRegisterBuffer()` / `nvlsGroupRegisterBuffer()` 中按 `localRanks`（或 `localRanks * 2`）临时分配数组，交换校验完毕即释放。',
    m={
        'reg': '本卡该用户显存对应的注册缓存条目副本（[[ncclReg]]，完整拷贝自 `regRecord`，`nvls.cc:582`），供全员检查 `state & NVLS_REG_POSSIBLE` 并求取所有人公共可绑定长度 `minSize = min(regUCSize)`。',
        'offset': '用户显存地址 `userBuff` 相对于底层注册起点 `regRecord->begAddr` 的字节偏移（`intptr_t`，`nvls.cc:583,691,700`）。核对循环会要求所有卡的 `offset` 必须严格相等（`nvls.cc:600`），否则放弃 NVLS 零拷贝回退普通模式！',
        'handleTypes': '通过 `cuPointerGetAttribute(CU_POINTER_ATTRIBUTE_ALLOWED_HANDLE_TYPES)` 查出的该显存块允许导出的共享句柄类型位掩码（`int`，`nvls.cc:694,703`），用于确认它支持当前所需的 `ncclCuMemHandleType`（POSIX fd 或 Fabric Handle）。',
    },
)

N[1702] = dict(
    expect='ncclNvlsCleanupCallback',
    zh='CUDA Graph NVLS 自动解注册回调',
    brief='内嵌 ncclCommCallback 的清理结构：在 CUDA Graph 捕获期间自动绑定的 NVLS 多播用户缓冲，随图销毁时自动解注册。',
    what=(
        '与 P2P 侧的 [[ncclIpcCleanupCallback]] 完全对称：当 `ncclNvlsGraphRegisterBuffer()`（`src/transport/nvls.cc:881-896`）在 CUDA Graph 捕获期间为 `sendbuff` / `recvbuff` 完成了 NVLS 多播零拷贝注册，'
        '就会把 `ncclNvlsCleanupCallback` 压入 `cleanupQueue`；等图销毁触发 `reclaimPlan()` 时，回调 `cleanupNvls()`（`nvls.cc:837`）自动调用 `ncclCommGraphDeregister(obj->comm, obj->reg)` 解绑多播对象！'
    ),
    life='在 `ncclNvlsGraphRegisterBuffer()`（`nvls.cc:881,890`）中分配并入 `cleanupQueue`；图销毁触发 `cleanupNvls()` 执行完毕后释放自身。',
    m={
        'base': '通用通信器回调基座（[[ncclCommCallback]]，位于首位），`base.fn` 指向 `cleanupNvls`。',
        'reg': '待减少图引用并按需解绑 NVLS 多播对象的缓冲注册记录指针（[[ncclReg]] 指针）。',
        'comm': '所属通信器指针（[[ncclComm]] 指针），传给 `ncclCommGraphDeregister()`。',
    },
)

N[1072] = dict(
    expect='ncclCollNetSharedRes',
    zh='CollNet 跨通道共享资源池',
    key=True,
    brief='挂载在 ncclComm.collNetSharedRes 上的 CollNet（SHARP 集合网络）共享缓冲与 Proxy 挂载表，避免每条通道重复分配显存。',
    what=(
        '在启用 **CollNet / SHARP** 集合卸载网络时，如果 16 条或 32 条通道各自独立向网卡申请发送/接收缓冲，显存占用和网卡注册表开销会成倍膨胀。\n\n'
        '`ncclCollNetSharedRes`（定义于 `src/include/transport.h:94`，操作于 `src/transport/coll_net.cc`）为同一个通信器下的所有 CollNet 通道提供**统一的共享池**：\n'
        '- 按 `2 × nChannels × buffSize` 统一分配一整块 GPU 显存缓冲 `cudaBuff`（支持 GDR 时）或锁页主机缓冲 `hostBuff`（不支持 GDR 时），按通道和 `NCCL_STEPS` 槽位切分复用（`coll_net.cc:402-422`）；\n'
        '- 为每张网卡的收/发方向提供 `proxyAppend[2 * NCCL_MAX_NETDEVS]` 队列挂点，让同一张网卡上的多条通道由 Proxy 线程成组批量推进！'
    ),
    life='在 `src/transport/coll_net.cc:1572` 初始化并挂到 [[ncclComm.collNetSharedRes]]，每建立一条 CollNet Proxy 连接就原子递增 `refCount`；当最后一条连接关闭、`refCount` 归零时由 `coll_net.cc:650,671` 释放。',
    m={
        'refCount': '原子引用计数（`int`，`coll_net.cc:178,202,650,671`），追踪仍在使用此共享池的 CollNet 连接数量，归零时 `free`。',
        'size': '共享缓冲区的总字节大小（`int`，等于 `2 * nChannels * buffSize`，发送区与接收区各占一半，`coll_net.cc:402`）。',
        'cudaBuff': '当开启 GPUDirect RDMA 时统一分配的 **GPU 显存**共享缓冲区基址（`char*`，`coll_net.cc:408`）。前一半给发送方向、后一半给接收方向。',
        'hostBuff': '当未开启 GDR 时统一分配的 **CPU 锁页主机内存**共享缓冲区基址（`char*`，`coll_net.cc:413`），销毁时用 `ncclCudaHostFree()` 释放。',
        'proxyAppend': '长度为 `2 * NCCL_MAX_NETDEVS` 的 [[ncclProxyArgs]] 指针数组：`proxyAppend[2 * netDev]` 挂接第 `netDev` 号网卡的 CollNet 发送代理任务链，`proxyAppend[2 * netDev + 1]` 挂接其接收代理任务链（`coll_net.cc:491,568`）。',
        'resources': '指向 `coll_net.cc` 内部私有 `struct sharedResources` 的不透明指针（`void*`，`coll_net.cc:352-355`），用于跟踪各网卡对应的共享显存/主机 MR 注册句柄与槽位分配表。',
        'nChannels': '共享池按多少条通道来切分槽位（`int`），决定 `size` 与每个全局槽位下标 `(type * NCCL_STEPS + slot) * nChannels + channel`（`coll_net.cc:422`）。',
        'buffSize': '单条通道单个方向的 Simple 协议缓冲大小（`size_t`，取自 `comm->buffSizes[NCCL_PROTO_SIMPLE]`，`coll_net.cc:1575`），除以 `NCCL_STEPS`（8）即单个槽位大小 `slotSize`。',
    },
)
