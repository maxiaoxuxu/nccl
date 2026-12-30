# -*- coding: utf-8 -*-
"""b12_socket_bootstrap：第 13 章（集群冷启动 Bootstrap、通用 Socket / UDS / SHM 工具与 TCP 传输后端，32 个类型、169 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/bootstrap.h、src/bootstrap.cc、src/include/socket.h、
src/misc/socket.cc、src/include/ipcsocket.h、src/misc/ipcsocket.cc、src/include/shmutils.h、
src/misc/shmutils.cc、src/transport/net_socket.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C13': (
        '这一章是第四篇“传输与网络（C09–C13）”的**收官之作（共 32 个类型）**，同时也是整个 NCCL 能够“从零启动”的**地基底座**！'
        '你在前面第 1 章看到的 [[ncclUniqueId]]、第 10 章 Proxy 用的 [[ncclSocket]] / [[ncclIpcSocket]] / [[shmHandleInternal]]，以及第 12 章 IB 带外握手用的 [[ncclSocketAddress]]，它们的真身全都在本章揭晓！\n\n'
        '通读本章按 **4 大基础模块** 展开，逻辑非常清晰：\n\n'
        '1. **模块一：集群冷启动控制网——Bootstrap（`src/bootstrap.cc`）**\n'
        '   - 初学者常问：**“刚启动 `ncclCommInitRank()` 时，大家还互不相识，拓扑图没画、RDMA QP 也没建，各 GPU 之间是怎么交换第一批握手信息的？”** 答案就是 **Bootstrap**！\n'
        '   - 用户在 rank 0 调 `ncclGetUniqueId()`，得到的 128 字节 [[ncclUniqueId]] 里实际装着的就是 **[[ncclBootstrapHandle]]**（监听 IP:端口 + 校验 `magic`），同时后台拉起一条 `bootstrapRoot` 线程（入参 [[bootstrapRootArgs]]）。\n'
        '   - 全集群所有 rank 通过 MPI/PyTorch `TCPStore` 拿到同一个（或多个可扩展的 `nroots`）`UniqueId` 后，各自向 Root 递交 **[[extInfo]]**（含 [[ringConnectInfo]]，支持传统 TCP 环或开启 [[env:NCCL_OOB_NET_ENABLE]] 后的高性能 OOB-NET 环！）。Root 充当“红娘”把每个人的下家地址发回去，全集群瞬间串起一条初始化控制环（状态保存在 **[[bootstrapState]]**、[[bootstrapRing_t]] 和 [[bootstrapListen_t]] 中）！\n'
        '   - 紧接着借助 [[bootstrapRingData]] 一轮 `ringAllInfo` 广播完所有人的 P2P 控制地址、第 10 章 [[ncclProxyState]] 的 Proxy TCP/UDS 地址和 RAS 信息；后续建连时的点对点 `bootstrapSend`/`bootstrapRecv` 则靠 [[socketAckInfo]] 核对 `(rank, tag)`，把早到的乱序连接暂存进 **[[unexConn]]** 链表！\n'
        '2. **模块二：全库统一的 TCP Socket 引擎（`src/include/socket.h` / `src/misc/socket.cc`）**\n'
        '   - NCCL 没有到处散落裸 POSIX `socket/connect/recv` 调用，而是把 IPv4/IPv6 地址统一成 **[[ncclSocketAddress]]**，把带魔数校验、类型核验（[[ncclSocketType]]）、非阻塞 12 态状态机（[[ncclSocketState]]）、重试退避（[[env:NCCL_SOCKET_RETRY_CNT]]）与 `abortFlag` 感知封装成 **[[ncclSocket]]**（以及并发多路操作描述体 [[ncclSocketOp]]）。\n'
        '   - 无论是 Bootstrap、第 10 章 Proxy RPC、第 12 章 IB 带外握手、第 17 章 RAS 监控还是纯 TCP 传输，底层全都复用这一套健壮的 [[ncclSocket]]！\n'
        '3. **模块三：跨进程 UDS 文件描述符通道与共享内存工具（`ipcsocket` / `shmutils`）**\n'
        '   - **[[ncclIpcSocket]]**（配合收发函数内保证对齐的 `cmsghdr` 匿名联合体）支撑第 10 章 [[ncclProxyState.ipcSock]] 和 [[ncclIpcHdr]] 经 Unix Domain Socket `SCM_RIGHTS` 跨进程传递 `cuMem` 显存 POSIX fd。\n'
        '   - **[[shmHandleInternal]]** 是第 10 章 [[ncclProxyOpsPool]] / [[ncclProxyOps]] 打开 `/dev/shm/nccl-XXXXXX` 时底层 `ncclShmHandle_t` 的真实实现；**[[ncclShmemCollBuff]]** 则是第 9 章 [[ncclNvlsSharedRes]] 用来做机内超高速双缓冲 `ncclShmemAllgather()` 的共享内存集合缓冲！\n'
        '4. **模块四：纯 TCP Socket 跨机数据传输后端（`src/transport/net_socket.cc`）**\n'
        '   - 当集群没有 InfiniBand/RoCE 网卡（或禁用 IB）时，第 11 章的 [[sendNetResources.netSendComm]] / [[recvNetResources.netRecvComm]] 会平滑回退到内置的 **`ncclNetSocket`**！\n'
        '   - 为了跑满 100Gbps+ 以太网，每个 **[[ncclNetSocketComm]]**（由 [[ncclNetSocketDev]]、[[ncclNetSocketListenComm]]、[[ncclNetSocketHandle]] 经 5 态 [[ncclNetSocketCommState]] / [[ncclNetSocketCommStage]] 建连）内部维护 1 条控制流 `ctrlSock`（小包走 `inlineData` 零额外往返直发）+ 多条并行数据流 `socks[]` + 多条常驻工作线程 `helperThread[]`（各自通过 **[[ncclNetSocketThreadResources]]** 和 **[[ncclNetSocketTaskQueue]]** 并发处理由 **[[ncclNetSocketRequest]]** 切分出来的 **[[ncclNetSocketTask]]**），并记录 Socket 级剖析信息（见 [[ncclNetSocketRequest.pInfo]]）！\n\n'
        '**建议阅读顺序：** [[ncclBootstrapHandle]] / [[bootstrapState]] / [[extInfo]] / [[bootstrapRing_t]] / [[unexConn]] → [[ncclSocketAddress]] / [[ncclSocket]] / [[ncclSocketState]] / [[ncclSocketType]] → [[ncclIpcSocket]] / [[shmHandleInternal]] / [[ncclShmemCollBuff]] → [[ncclNetSocketComm]] / [[ncclNetSocketRequest]] / [[ncclNetSocketTask]] / [[ncclNetSocketThreadResources]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：集群冷启动 Bootstrap 控制网（bootstrap.h / bootstrap.cc）
# ==============================================================================

N[486] = dict(
    expect='ncclBootstrapHandle',
    zh='Bootstrap 引导门票（UniqueId 真身）',
    key=True,
    brief='封装在用户可见的 128 字节 ncclUniqueId 里的真实结构，仅包含校验魔数 magic 和 Bootstrap Root 监听的 IP+端口地址。',
    what=(
        '在第 1 章里，用户调用 `ncclGetUniqueId(&id)` 拿到的 [[ncclUniqueId]] 表面上只是 `char internal[128]` 的黑盒数组，'
        '而它的真实底层布局就是这个 `ncclBootstrapHandle`（`src/include/bootstrap.h:13`）！\n\n'
        '通信器初始化前，rank 0 通过 `bootstrapGetUniqueId()` 生成它（并启动后台 `bootstrapRoot` 监听线程，或读取 [[env:NCCL_COMM_ID]] 指定的固定地址），'
        '再由用户的启动框架（MPI / PyTorch `torch.distributed`）广播给所有 GPU 进程；所有 rank 凭这张“门票”就能精准连上 Root 报到，开始组建整个集群的控制环！'
    ),
    life='由 `bootstrapGetUniqueId()`（`src/bootstrap.cc:412`）写入 `ncclUniqueId` 缓冲区，经外部广播到全集群所有 rank，在 `bootstrapInit()` 中读取以连接 `bootstrapRoot` 线程。',
    analogy='就像开大型线上会议前主持人发到群里的“会议链接（`addr`）+ 会议密码（`magic`）”：参会者拿着这串信息就能全部进同一个大厅签到点名。',
    m={
        'magic': '64 位随机校验魔数（`uint64_t`）。正常调用 `ncclGetUniqueId()` 时通过 `getRandomData` 生成高熵随机数（使用 [[env:NCCL_COMM_ID]] 时填固定常量 `NCCL_MAGIC`），防止不同 NCCL 作业连错端口发生串台。',
        'addr': 'Bootstrap Root 线程监听的 TCP IP 地址与端口号（[[ncclSocketAddress]]，支持 IPv4 和 IPv6，网卡由 [[env:NCCL_SOCKET_IFNAME]] / [[env:NCCL_SOCKET_FAMILY]] 选择）。',
    },
)

N[239] = dict(
    expect='bootstrapRootArgs',
    zh='Bootstrap Root 线程启动参数',
    brief='bootstrapCreateRoot() 启动后台 bootstrapRoot 线程时传入的参数包，包含已绑定的监听 Socket 与校验魔数。',
    what=(
        '当 rank 0（或在多根扩展模式 `ncclCommInitRankScalable` 下多个根进程）调用 `bootstrapCreateRoot()`（`src/bootstrap.cc:391`）时，'
        '主线程先同步建好并监听 `listenSock`（确保拿到实际端口写回 [[ncclBootstrapHandle.addr]] 后立刻返回给用户去广播），'
        '再把 `listenSock` 和 `magic` 装进堆分配的 `bootstrapRootArgs` 交给后台分离线程 `bootstrapRoot()` 去接待陆续连进来的全集群所有 rank！'
    ),
    life='在 `bootstrapCreateRoot()`（`src/bootstrap.cc:399`）堆上分配，由后台线程 `bootstrapRoot()`（`src/bootstrap.cc:284`）开头取出字段后立刻 `free(args)` 释放。',
    m={
        'listenSock': '指向主线程已创建并进入监听态的 Bootstrap Root TCP 套接字（[[ncclSocket]]*），后台线程循环在其上 `accept` 全集群各 rank 的 [[extInfo]] 报到连接，收齐派发完毕后关闭并释放。',
        'magic': '本通信器会话的 64 位校验魔数（`uint64_t`，来自 [[ncclBootstrapHandle.magic]]），后台线程反连各 rank 派发下家地址（`rootSend`）时附带它以通过安全校验。',
    },
)

N[240] = dict(
    expect='bootstrapInterface_t',
    zh='Bootstrap 网卡选择模式枚举（预留）',
    brief='定义在 bootstrap.cc 中的二值网卡选择枚举（findSubnetIf / dontCareIf），在 NCCL 2.28.9 中已被 socket.cc 通用接口发现取代。',
    what=(
        '早期版本用于指示 Bootstrap 网卡发现流程是按子网匹配还是任意匹配。'
        '经核实 NCCL 2.28.9 完整源码，当前网卡枚举与匹配逻辑已统一收口至 `src/misc/socket.cc` 的 `ncclFindInterfaces()`，'
        '`enum bootstrapInterface_t` 仅保留在 `src/bootstrap.cc:129` 声明而未被引用。'
    ),
    life='文件内静态枚举声明，NCCL 2.28.9 运行时未引用。',
    m={
        'findSubnetIf': '按子网掩码匹配目标网卡的标志值（值 `-1`），2.28.9 中为历史保留项。',
        'dontCareIf': '不限定特定子网、接受任意可用网卡的标志值（值 `-2`），2.28.9 中为历史保留项。',
    },
)

N[241] = dict(
    expect='ringConnectInfo',
    zh='Bootstrap 控制环建连信息联合体',
    brief='extInfo 中描述本 rank 控制环监听地址的联合体：普通模式存 TCP 地址 addr，开启 OOB-NET 时存 128 字节网络监听句柄 handle。',
    what=(
        '传统 NCCL 的 Bootstrap 控制环走普通 TCP Socket（每卡监听一个 IP:端口）。'
        '但在超大规模集群中，如果开启了 **OOB-NET（[[env:NCCL_OOB_NET_ENABLE]]）**，Bootstrap 控制环可以直接走高速 RDMA/插件网络（`comm->ncclNet`）来跑 `AllGather`，让万卡初始化提速数倍！\n\n'
        '为了让同一套 `bootstrapRoot` 撮合协议透明兼容两种底层传输，`ringConnectInfo` 用一个联合体同时容纳 TCP 地址 `addr` 和 128 字节网络句柄 `handle`！'
    ),
    life='内嵌在 [[extInfo.connectInfo]] 中由各 rank 上报给 `bootstrapRoot`，再由 Root 转发给其环上前驱 rank 用于建立控制环连接。',
    m={
        'addr': '传统 TCP Socket 控制环模式下，本 rank 控制环监听套接字的 IP+端口地址（[[ncclSocketAddress]]）。',
        'handle': 'OOB-NET 控制环模式下（[[env:NCCL_OOB_NET_ENABLE]]），本 rank 调用 `state->net->listen()` 生成的 128 字节不透明网络监听句柄（`char[NCCL_NET_HANDLE_MAXSIZE]`）。',
    },
)

N[242] = dict(
    expect='extInfo',
    zh='Bootstrap 报到注册信息包',
    key=True,
    brief='初始化阶段每个 rank 连上 Bootstrap Root 时发送的“签到表”，包含 rank、总卡数、多根分片号、回联地址与控制环监听信息。',
    what=(
        '全集群初始化时，`bootstrapRoot` 线程就像迎新报到处，而每个 GPU 进程连上 Root 后发出的第一份结构化消息就是 **`extInfo`**！\n\n'
        '整个“串糖葫芦（建环）”过程精妙又极快：\n'
        '1. 每个 rank 填好自己的 `rank`、`nranks`、本次连接的是第几个 Root（`iroot` / `nroots`，支持多根并发扩展避免单点瓶颈）、供 Root 回调自己的临时地址 `listenRootAddress`，以及供环上前驱连自己的 `connectInfo`；\n'
        '2. `bootstrapRoot` 收到所有归它管辖的 rank 的 `extInfo` 后，立刻把 `rank + 1` 的 `connectInfo` 通过 `listenRootAddress` 发给 `rank`（让 `rank` 连向 `rank + 1`），于是大家瞬间手拉手连成一个完整的单向控制环！'
    ),
    life='在 `bootstrapInit()`（`src/bootstrap.cc:658`）栈上构造并经 TCP 发往 `bootstrapRoot`；Root 线程在栈上接收并校验一致性后缓存各字段，全员连环完成后丢弃。',
    m={
        'rank': '前来报到的本 GPU 进程全局 rank 编号（`int`，`0` 到 `nranks - 1`）。Root 借它校验是否有重复 rank 签到并计算在环上的前驱/后继。',
        'nranks': '通信器总 rank 数量（`int`）。Root 收到首个报到者后记下 `nranks`，后续若有任何 rank 报上来的 `nranks` 不一致立即报错防止配置错乱（`bootstrap.cc:326`）。',
        'iroot': '当前正在连接的 Bootstrap Root 编号（`int`，`0` 到 `nroots - 1`）。单 UniqueId 时固定为 `0`；在 `ncclCommInitRankScalable()` 多根模式下标识本批次是第几个根。',
        'nroots': '本次通信器初始化使用的 Bootstrap Root 总数（`int`，等于用户传入的 `nHandles`）。多根模式下每个 Root 只负责约 `nranks / nroots` 个 rank 的报到撮合，极大降低万卡级初始化连接风暴！',
        'listenRootAddress': '本 rank 专门为了等待 Root 回联送回“下家地址”而临时开启的 TCP 监听地址（[[ncclSocketAddress]]）。Root 收到下家的 `connectInfo` 后，主动连到这个地址把它送回来。',
        'connectInfo': '本 rank 为组建 Bootstrap 控制环而开启的监听信息（[[ringConnectInfo]]：TCP 地址或 OOB-NET 句柄），Root 会把它转交给本 rank 在环上的前驱节点！',
    },
)

N[243] = dict(
    expect='unexConn',
    zh='Bootstrap 乱序早到连接暂存节点',
    brief='挂在 bootstrapState.unexpectedConnections 上的单向链表节点，用于暂存比本地 bootstrapRecv() 更早连进来的对端控制连接。',
    what=(
        '在初始化期间，NCCL 经常需要不同 rank 之间点对点交换 256 字节建连句柄（`bootstrapSend(peer, tag)` / `bootstrapRecv(peer, tag)`）。'
        '因为全集群进程步调并不完全一致，rank 3 调用 `bootstrapRecv(peer=5, tag=100)` 时，可能 rank 7 发给它的 `(peer=7, tag=200)` 连接早就先敲门了！\n\n'
        '不能把 rank 7 拒之门外——于是 `bootstrapRecv()` 在 `accept` 收到 [[socketAckInfo]] 发现 `(ack.rank, ack.tag)` 不是自己现在要等的那个时，'
        '就把这条已经握好手的 `sock` 打包成一个 `unexConn` 节点存入 [[bootstrapState.unexpectedConnections]] 暂存链表；'
        '等到后面真正调用 `bootstrapRecv(peer=7, tag=200)` 时，先查这个链表（`dequeueUnexpected`），直接原样取出来读数据，零重连、零死锁！'
    ),
    life='由 `unexpectedEnqueue()`（`src/bootstrap.cc:904`）堆上 `ncclCalloc` 分配并尾插到 `state->unexpectedConnections`；匹配命中时由 `unexpectedDequeue()`（`src/bootstrap.cc:920`）摘链拷贝出 `sock` 并 `free` 释放。',
    analogy='就像前台收发室的“待领包裹暂存架”：快递员先送来张三的包裹，但现在是李四来取件，前台就贴上标签（`peer` + `tag`）放上架子，等张三过来直接递给他！',
    m={
        'peer': '发起这条早到连接的对端 rank 编号（`int`，来自对端发来的 [[socketAckInfo.rank]]）。',
        'tag': '这条连接携带的逻辑消息标签（`int`，来自 [[socketAckInfo.tag]]，区分同一对端不同通道/阶段的建连消息）。',
        'sock': '已经完成 TCP `accept` 且读取完握手头的已连接套接字副本（[[ncclSocket]]），命中后直接从中读取真实数据载荷。',
        'next': '链表下一节点指针（`struct unexConn*`），将所有暂存的乱序连接串成单链表。',
    },
)

N[244] = dict(
    expect='bootstrapRing_t',
    zh='Bootstrap 控制环收发连接对',
    brief='bootstrapState 内嵌的环形通信连接对，通过匿名联合体统一封装 OOB-NET 环（net）与传统 TCP Socket 环（socket）。',
    what=(
        '集群冷启动完成“串糖葫芦”后，每个 rank 在 Bootstrap 控制环上都有且仅有两条固定连接：一条从前驱收数据、一条往后继发数据。'
        '所有集群级初始化信息广播（如 `bootstrapAllGather()` 收集全集群 [[ncclPeerInfo]]、拓扑图、P2P/Proxy 地址等）全都在这条环上以流水线跑完！\n\n'
        '`bootstrapRing_t` 通过匿名联合体支持两种底层环实现：\n'
        '- 当开启 [[env:NCCL_OOB_NET_ENABLE]] 时使用 **`net`** 分支（借 `ncclNet_t` 走高速 IB/网络插件）；\n'
        '- 默认情况使用 **`socket`** 分支（直接走轻量级 [[ncclSocket]] TCP 环）。'
    ),
    life='内嵌在 [[bootstrapState.ring]] 中，在 `bootstrapInit()` 或 `bootstrapSplit()` 调用 `netRingConnect()` / `socketRingConnect()` 建立，在 `bootstrapClose()`（`bootstrap.cc:1185`）关闭释放。',
    m={
        'net': 'OOB-NET 控制环分支匿名结构体（当 `state->net != NULL` 时有效），保存通往环上前后邻居的网络插件连接句柄。',
        'net.sendComm': 'OOB-NET 模式下通往环上**后继 rank** 的网络发送连接句柄（`void*`，由 `state->net->connect()` 创建），`netRingAllGather()` 用它向右发数据。',
        'net.recvComm': 'OOB-NET 模式下来自环上**前驱 rank** 的网络接收连接句柄（`void*`，由 `state->net->accept()` 创建），`netRingAllGather()` 用它从左收数据。',
        'net.sendDevHandle': 'OOB-NET 环发送连接的可选网络设备卸载句柄指针（[[ncclNetDeviceHandle_v7_t|ncclNetDeviceHandle_t]]*，满足 `net->connect` 出参要求）。',
        'net.recvDevHandle': 'OOB-NET 环接收连接的可选网络设备卸载句柄指针（[[ncclNetDeviceHandle_v7_t|ncclNetDeviceHandle_t]]*，满足 `net->accept` 出参要求）。',
        'socket': '传统 TCP Socket 控制环分支匿名结构体（默认 `state->net == NULL` 时有效）。',
        'socket.recv': 'TCP 控制环上来自**前驱 rank** 的接收套接字（[[ncclSocket]]），在 `socketRingAllGather()` 中接收左邻发来的分片。',
        'socket.send': 'TCP 控制环上发往**后继 rank** 的发送套接字（[[ncclSocket]]），在 `socketRingAllGather()` 中向右邻转发分片。',
    },
)

N[248] = dict(
    expect='bootstrapListen_t',
    zh='Bootstrap 监听套接字集合',
    brief='bootstrapState 内嵌的监听资源集合，包含供任意对端 P2P 点对点联系的 peerSocket，以及组建控制环所用的 net / socket 监听句柄。',
    what=(
        'Bootstrap 对外需要同时服务两类连接请求：\n'
        '1. **任意对端临时点对点控制连接（`peerSocket`）**：`bootstrapSend()`/`bootstrapRecv()` 在通道建连（交换 256 字节 [[ncclConnect]]）和 `bootstrapBarrier()` 时，任意 rank 都会按 `peerP2pAddresses[peer]` 连到这里的 `peerSocket`；\n'
        '2. **控制环专属监听（匿名联合体 `net` / `socket`）**：专门在初始化建环阶段等待环上前驱连过来（OOB-NET 模式存 `net.dev/comm/handle`，TCP 模式存 `socket`）。'
    ),
    life='内嵌在 [[bootstrapState.listen]] 中，在 `bootstrapInit()` / `bootstrapSplit()` 创建监听，在 `bootstrapClose()`（`bootstrap.cc:1191`）关闭清理。',
    m={
        'peerSocket': '长期监听的点对点控制面 TCP 套接字（[[ncclSocket]]）。它的地址经 `ringAllInfo()` 广播到全集群的 `peerP2pAddresses[]` 后，任何其他 rank 调用 `bootstrapSend()` 都会连到这个套接字上！',
        'net': 'OOB-NET 模式下的控制环监听分支匿名结构体（当 `state->net != NULL` 时有效）。',
        'net.dev': 'OOB-NET 选用的底层网络插件设备索引（`int`，由 `netGetDevice()` 结合 [[env:NCCL_OOB_NET_IFNAME]] 选定）。',
        'net.comm': 'OOB-NET 调用 `state->net->listen()` 返回的底层网络监听句柄（`void*`），传给 `net->accept()` 接纳前驱，退出时 `closeListen`。',
        'net.handle': 'OOB-NET 调用 `state->net->listen()` 生成的 128 字节网络监听句柄缓冲（`char[NCCL_NET_HANDLE_MAXSIZE]`），拷入 `extInfo.connectInfo.handle` 上报 Root。',
        'socket': '传统 TCP 模式下的控制环监听套接字（[[ncclSocket]]），用于在建环阶段 `accept` 前驱节点的控制环连接。',
    },
)

N[251] = dict(
    expect='bootstrapState',
    zh='Bootstrap 通信器级核心状态体',
    key=True,
    brief='挂在 ncclComm.bootstrap 上的完整引导控制网状态对象，持有控制环、监听 Socket、全集群地址簿（P2P/Proxy/UDS）及乱序连接暂存链。',
    what=(
        '在 [[ncclComm.bootstrap]]（`void*`）背后，实际存放的就是这个 **`bootstrapState`**！'
        '它不仅负责通信器出生时的冷启动建环，而且**贯穿通信器的整个初始化与拆分期**：\n'
        '- 提供 `bootstrapAllGather()`（沿 `ring` 做全集群信息收集，用来收集 [[ncclPeerInfo]]、CollNet 句柄等）；\n'
        '- 提供 `bootstrapSend()` / `bootstrapRecv()`（按 `peerP2pAddresses[]` 发起任意两卡点对点控制面交换，用来在传输层建连时互换 [[ncclConnect]]，乱序连接暂存在 `unexpectedConnections`）；\n'
        '- 提供 `bootstrapSplit()`（拆分 `ncclCommSplit` 子通信器时复用已有连接快速拉起新控制环）；\n'
        '- 并在初始化首轮就通过 `ringAllInfo()` 收集齐 `peerProxyAddresses` 和 `peerProxyAddressesUDS`，直接交给第 10 章的 `ncclProxyInit()`（`bootstrap.cc:768`）启动 Proxy 服务！'
    ),
    life='由 `bootstrapInit()`（`src/bootstrap.cc:647`）或 `bootstrapSplit()`（`src/bootstrap.cc:800`）堆分配并挂载到 `comm->bootstrap`；通信器销毁时由 `bootstrapClose()`（`bootstrap.cc:1184`）关闭全部连接并释放。',
    analogy='就像一个跨国项目组的“内部通讯录与对讲机总控台”：不仅连着左右邻居的传话环（`ring`），还存着全组每个人的办公电话（`peerP2pAddresses`）、后台代理分机号（`peerProxyAddresses`）和同楼快递暗号（`peerProxyAddressesUDS`）。',
    sections={
        'ring': '① 控制环、监听套接字与可选 OOB-NET 插件',
        'peerProxyAddressesUDS': '② 全集群地址簿（Proxy / UDS / P2P）与乱序暂存链',
        'cudaDev': '③ 本卡身份、规模、校验魔数与全局中止标志',
    },
    m={
        'ring': '内嵌的 Bootstrap 控制环收发连接对（[[bootstrapRing_t]]），承载全集群 `bootstrapAllGather()` 与 `bootstrapIntraNodeAllGather()` 数据转发。',
        'listen': '内嵌的监听套接字集合（[[bootstrapListen_t]]），包含供点对点控制联系的 `peerSocket` 与建环监听句柄。',
        'net': '可选的 OOB-NET 网络插件虚表指针（[[ncclNet_v11_t|ncclNet_t]]*）。开启 [[env:NCCL_OOB_NET_ENABLE]] 时指向 `comm->ncclNet`；默认走纯 TCP 时为 `NULL`。',
        'peerProxyAddressesUDS': '长度为 `nranks` 的全集群 UDS 唯一标识哈希数组（`uint64_t*`，按 rank 下标索引），由 `ringAllInfo()` 收集并直接转交给第 10 章 [[ncclProxyState.peerAddressesUDS]] 供跨进程 `cuMem` 传 fd 使用！',
        'peerProxyAddresses': '长度为 `nranks` 的全集群 Proxy 控制面 TCP 地址数组（[[ncclSocketAddress]]*），由 `ringAllInfo()` 收集并直接转交给第 10 章 [[ncclProxyState.peerAddresses]]！',
        'peerP2pAddresses': '长度为 `nranks` 的全集群 Bootstrap 点对点监听地址数组（[[ncclSocketAddress]]*，对应各 rank 的 `listen.peerSocket`），每次 `bootstrapSend(peer, ...)` 直接查 `peerP2pAddresses[peer]` 建连发信。',
        'unexpectedConnections': '乱序早到点对点连接的暂存单链表头指针（[[unexConn]]*），解决不同 rank 调用 `bootstrapSend`/`bootstrapRecv` 顺序不一致的问题。',
        'cudaDev': '本 rank 绑定的 CUDA GPU 设备编号（`int`，复制自 `comm->cudaDev`），用于日志记录和设备归属标识。',
        'rank': '本进程在当前通信器中的全局 rank 编号（`int`）。',
        'nranks': '当前通信器的总 rank 数量（`int`）。',
        'magic': '本通信器会话的 64 位校验魔数（`uint64_t`），初始化所有 Bootstrap 套接字时传入用于握手防串线。',
        'abortFlag': '指向通信器全局原子中止标志 `comm->abortFlag` 的指针（`volatile uint32_t*`）。Bootstrap 的每次 `socketWait` 和 `netRing` 轮询都会高频检查它，确保任一卡异常时能立即打断阻塞防止死锁！',
    },
)

N[252] = dict(
    expect='bootstrapRingData',
    zh='Bootstrap 首轮全员地址广播项',
    brief='定义在 ringAllInfo() 函数内部的局部打包结构体，一次 AllGather 同时把全集群的 P2P、Proxy、UDS 地址与 RAS 信息全部收集齐。',
    what=(
        'Bootstrap 控制环刚搭好时，每个 rank 只知道自己左右邻居，还不知道全集群其他人的通信地址。'
        '为了只跑**一趟** `bootstrapAllGather()` 就把建连所需的所有控制地址一网打尽，`ringAllInfo()`（`src/bootstrap.cc:576`）定义了这个临时打包结构体，'
        '每个 rank 填好 `ringData[rank]` 的 4 项信息，一轮 AllGather 跑完后拆包分发给 `state->peerP2pAddresses`、`state->peerProxyAddresses`、`state->peerProxyAddressesUDS` 和 RAS 模块！'
    ),
    life='仅在 `ringAllInfo()`（`src/bootstrap.cc:576-609`）函数内按 `nRanks` 分配数组执行一次全收集，拆包拷贝完成后立刻 `free` 释放。',
    m={
        'peerAddress': '本 rank 的 Bootstrap 点对点监听地址（[[ncclSocketAddress]]），收集后拷入 `state->peerP2pAddresses[]`。',
        'peerProxy': '本 rank 的 Proxy 控制面监听地址（[[ncclSocketAddress]]），收集后拷入 `state->peerProxyAddresses[]` 并移交给 [[ncclProxyState]]。',
        'peerUDS': '本 rank 的 UDS 跨进程套接字哈希地址（`uint64_t`），收集后拷入 `state->peerProxyAddressesUDS[]` 并移交给 [[ncclProxyState]]。',
        'rasRank': '本 rank 的 RAS（可靠性、可用性与可服务性监控，第 17 章）初始化信息结构（[[rasRankInit]]），收集后交由 `ncclRasCommInitPush()` 建立集群健康监控拓扑。',
    },
)

N[253] = dict(
    expect='socketAckInfo',
    zh='Bootstrap 点对点消息标签头',
    brief='bootstrapSend() 建立临时 TCP 连接后最先发出的 8 字节“敲门名片”，携带发送方 rank 与消息 tag 供接收方精确匹配或暂存。',
    what=(
        '当 `bootstrapSend(peer, tag, data, size)` 主动连上目标的 `listen.peerSocket` 后，接收方 `accept` 一条新 TCP 连接时并不知道门外站的是谁、送的是哪条消息！'
        '于是发送方连上后立刻发出这个 8 字节的 `socketAckInfo`（`{rank, tag}`，`bootstrap.cc:879`）；'
        '接收方 `bootstrapRecv(peer, tag, ...)` 读出它后比对：如果正好匹配自己期待的 `(peer, tag)` 就立刻读取后续正文，否则把这条连接装进 [[unexConn]] 暂存链表继续等！'
    ),
    life='在 `bootstrapSend()`（`bootstrap.cc:879`）与 `bootstrapRecv()`（`bootstrap.cc:966`）栈上临时构造和收发，随点对点传输结束销毁。',
    m={
        'rank': '发送方的通信器 rank 编号（`int`），接收方将其与期望的 `peer` 比对。',
        'tag': '本次控制面点对点消息的逻辑标签（`int`），接收方将其与期望的 `tag` 比对以区分不同通道和不同阶段的建连握手包。',
    },
)

# ==============================================================================
# 第二部分：全库统一的 TCP Socket 抽象层（socket.h / socket.cc）
# ==============================================================================

N[1054] = dict(
    expect='ncclSocketAddress',
    zh='IPv4/IPv6 通用套接字地址联合体',
    key=True,
    brief='把 POSIX sockaddr / sockaddr_in (IPv4) / sockaddr_in6 (IPv6) 打包成固定 28 字节联合体，全 NCCL 统一用它保存和传输网络地址。',
    what=(
        'Linux 网络编程中，IPv4 用 16 字节的 `struct sockaddr_in`，IPv6 用 28 字节的 `struct sockaddr_in6`，而 `bind()`/`connect()` 接受的却是通用指针 `struct sockaddr*`。'
        'NCCL 用 `union ncclSocketAddress` 把三者合而为一：既能在数组和网络报文里按固定大小安心拷贝（如 [[ncclBootstrapHandle.addr]]、[[ncclIbHandle.connectAddr]]、[[ncclProxyState.peerAddresses]]），'
        '又能零强转地通过 `.sa` 传给系统调用、通过 `.sa.sa_family` 判断是 `AF_INET` 还是 `AF_INET6` 后分别读 `.sin` 或 `.sin6`！'
    ),
    life='值类型广泛内嵌在 [[ncclSocket]]、[[ncclBootstrapHandle]]、[[ncclIbHandle]]、[[ncclNetSocketHandle]]、[[ncclProxyState]] 等核心结构中。',
    m={
        'sa': 'POSIX 通用套接字地址头视图（`struct sockaddr`），用于读取地址族 `sa.sa_family`（`AF_INET` 或 `AF_INET6`）以及直接取址 `&addr.sa` 传给 `bind()`、`connect()`、`getsockname()`。',
        'sin': 'IPv4 套接字地址视图（`struct sockaddr_in`），当 `sa.sa_family == AF_INET` 时用于访问 32 位 IPv4 地址 `sin.sin_addr` 和网络字节序端口号 `sin.sin_port`。',
        'sin6': 'IPv6 套接字地址视图（`struct sockaddr_in6`），当 `sa.sa_family == AF_INET6` 时用于访问 128 位 IPv6 地址 `sin6.sin6_addr`、端口号 `sin6.sin6_port` 及作用域 ID `sin6.sin6_scope_id`。',
    },
)

N[1055] = dict(
    expect='ncclSocketState',
    zh='ncclSocket 生命周期状态机枚举',
    brief='精确刻画一个 ncclSocket 从初始化、异步建连/接纳、魔数握手、就绪收发到关闭或出错的 12 态生命周期。',
    what=(
        '由于 NCCL 的控制面套接字必须支持**非阻塞异步建连**（例如 Proxy 线程、IB 带外建连、RAS 监控都不能卡在 `connect()` 或 `accept()` 上死等），'
        '`src/misc/socket.cc` 用 `ncclSocketState` 把一条 TCP 连接从诞生到死亡拆成清晰的 12 个状态（存在 [[ncclSocket.state]] 中），'
        '每次调用 `ncclSocketReady()` 就依据当前状态非阻塞往前推进一小步，直到抵达 `ncclSocketStateReady`！'
    ),
    life='保存在 [[ncclSocket.state]] 中，由 `ncclSocketInit` → `ncclSocketListen` / `ncclSocketConnect` / `ncclSocketAccept` → `ncclSocketReady` → `ncclSocketClose` 依次驱动流转。',
    m={
        'ncclSocketStateNone': '未初始化态（值 `0`），结构体刚清零时的默认状态。',
        'ncclSocketStateInitialized': '已初始化态（值 `1`）。`ncclSocketInit()` 已填好 `addr`、`magic`、`type` 和 `asyncFlag`，但尚未打开或绑定底层 `fd`。',
        'ncclSocketStateAccepting': '异步等待对端连入态（值 `2`）。服务端在异步模式下已绑定 `acceptFd`，正反复调用非阻塞 `accept()` 等待客户端敲门。',
        'ncclSocketStateAccepted': 'TCP 已接纳待验魔数态（值 `3`）。`accept()` 已返回新 `fd`，但还需要通过 `socketFinalizeAccept()` 收完并核对客户端发来的 `magic` 和 `type` 才能就绪！',
        'ncclSocketStateConnecting': '发起异步连接态（值 `4`）。客户端正在发起或准备重试 `connect()` 系统调用。',
        'ncclSocketStateConnectPolling': '轮询异步连接完成态（值 `5`）。非阻塞 `connect()` 返回 `EINPROGRESS`，正通过 `poll(POLLOUT)` + `getsockopt(SO_ERROR)` 检查 TCP 三次握手是否成功。',
        'ncclSocketStateConnected': 'TCP 已连上待发魔数态（值 `6`）。客户端三次握手已完成，还需通过 `socketFinalizeConnect()` 发完 `magic` 和 `type` 握手头才能进入就绪态。',
        'ncclSocketStateReady': '完全就绪态（值 `7`）。监听套接字已完成 `listen()`，或数据套接字已完成全部 TCP + 魔数/类型校验，可正式收发数据！',
        'ncclSocketStateTerminating': '正在优雅终止态（值 `8`）。调用 `ncclSocketClose(..., wait=true)` 等待对端收尾期间的过渡态，允许未完成的收尾传输安全退出（`socket.cc:966`）。',
        'ncclSocketStateClosed': '已关闭态（值 `9`）。底层 `fd` 已关闭且置为 `-1`。',
        'ncclSocketStateError': '致命错误态（值 `10`）。重试耗尽或遇到不可恢复网络错误时进入此态，防止继续误用损坏的套接字。',
        'ncclSocketStateNum': '状态总数哨兵值（值 `11`），用于合法范围校验（`state 大于 None 且 小于 Num`，`socket.cc:973`）。',
    },
)

N[1056] = dict(
    expect='ncclSocketType',
    zh='ncclSocket 业务用途分类枚举',
    brief='标识一条 ncclSocket 属于 NCCL 哪一个子系统（Bootstrap / Proxy / NetSocket / NetIb / RAS），握手时双方互验以防跨子系统串线。',
    what=(
        '同一个集群进程里同时跑着 5 套不同的 TCP 服务（Bootstrap、Proxy RPC、TCP 数据传输、IB 带外建连、RAS 监控）。'
        '每条 [[ncclSocket]] 在完成 TCP 三次握手后、传业务数据之前，客户端都会立刻把 8 字节 `magic` 和 4 字节 `type`（本枚举）发给服务端；'
        '服务端在 `socketFinalizeAccept()`（`src/misc/socket.cc:537`）里核对收到的 `type` 是否与己方一致，一旦端口复用冲突导致别的子系统连错了，立刻告警拒绝！'
    ),
    life='在 `ncclSocketInit()` 初始化写入 [[ncclSocket.type]]，在 `socketFinalizeConnect()` 发送、`socketFinalizeAccept()` 核验。',
    m={
        'ncclSocketTypeUnknown': '未知/默认类型（值 `0`），用于未指定特定子系统的通用套接字初始化默认值。',
        'ncclSocketTypeBootstrap': 'Bootstrap 冷启动控制网专用（值 `1`），用于 `bootstrapRoot`、控制环和 `bootstrapSend`/`bootstrapRecv`。',
        'ncclSocketTypeProxy': '第 10 章 Proxy 代理控制面 RPC 专用（值 `2`），用于 [[ncclProxyState.listenSock]] 和 `peerSocks[]`。',
        'ncclSocketTypeNetSocket': '本章 `net_socket.cc` 纯 TCP 跨机数据/控制传输专用（值 `3`）。',
        'ncclSocketTypeNetIb': '第 12 章 `net_ib.cc` InfiniBand 带外建连（交换 QP/GID/FIFO 元数据）专用（值 `4`）。',
        'ncclSocketTypeRasNetwork': '第 17 章 RAS（集群健康监控与诊断网络）节点间通信专用（值 `5`）。',
    },
)

N[1057] = dict(
    expect='ncclSocket',
    zh='NCCL 通用 TCP 套接字对象',
    key=True,
    brief='全 NCCL 共用的健壮 TCP 套接字封装，内置异步状态机、魔数/类型防串线握手、自动重试退避与全局 abortFlag 及时中断。',
    what=(
        '几乎贯穿整个 NCCL 主机侧的“基础设施之王”！它把脆弱的原始 Linux `int fd` 升级成了生产级通信对象：\n'
        '1. **双模式无缝切换**：`asyncFlag = 0` 时对外表现如同步阻塞调用（但底层设非阻塞并周期检查 `abortFlag`，绝不无限死等！）；`asyncFlag = 1` 时完全非阻塞异步推进，完美适配 Proxy 和 IB 建连状态机；\n'
        '2. **内置防串线握手**：连上后自动互换 `magic`（8 字节）和 `type`（4 字节），异步模式下还用 `finalizeCounter` + `finalizeBuffer` 缓存分片到达的握手字节；\n'
        '3. **自动重连抗抖动**：大规模集群同时建连容易遇到 `ECONNREFUSED` / `ETIMEDOUT` 瞬时拥塞，`errorRetries` 按 [[env:NCCL_SOCKET_RETRY_CNT]] 与 [[env:NCCL_SOCKET_RETRY_SLEEP_MSEC]] 自动退避重试（支持 `customRetry` 交由 RAS 等模块自定义重试策略）！'
    ),
    life='通过 `ncclSocketInit()` 初始化、`ncclSocketListen()` / `ncclSocketConnect()` / `ncclSocketAccept()` 建连、`ncclSocketReady()` 推进状态、`ncclSocketSend/Recv/Progress()` 传数据，最后由 `ncclSocketClose()` 关闭。',
    sections={
        'fd': '① 底层文件描述符、重连计数与目标地址',
        'abortFlag': '② 异步状态机、魔数/类型校验与异步握手缓存',
    },
    m={
        'fd': 'Linux 内核 TCP 套接字文件描述符（`int`，未打开或已关闭时为 `-1`），实际传给 `send()`、`recv()`、`setsockopt()`、`poll()` 等系统调用。',
        'acceptFd': '服务端异步接纳新连接时暂存的**父监听套接字描述符**（`int`，正常已连或非接纳态为 `-1`）。`ncclSocketAccept()` 记录 `listenSock->fd` 于此，随后 `socketTryAccept()` 反复对它调 `accept()` 直到拿到新的 `fd`（`socket.cc:444,765`）。',
        'errorRetries': '建连/接纳遇到可重试错误（如 `ECONNREFUSED`）时的累计重试次数（`int`），超过 [[env:NCCL_SOCKET_RETRY_CNT]] 上限则报错转入 `ncclSocketStateError`。',
        'addr': '本套接字绑定或远端连接的 IPv4/IPv6 地址与端口（[[ncclSocketAddress]]），用于 `bind`/`connect` 及错误日志打印 `ncclSocketToString`。',
        'abortFlag': '指向外部原子中止标志（通常为 `comm->abortFlag`）的指针（`volatile uint32_t*`，可为 `NULL`）。一旦非零，正在等待的 `socketWait()` / `socketConnect()` 立即返回 `ncclInternalError` 避免卡死。',
        'asyncFlag': '同步/异步模式标志（`int`：`0` 表示阻塞等待直到完成或中止，`1` 表示完全非阻塞，遇 `EAGAIN` 立刻返回留待下次轮询推进）。',
        'state': '当前套接字所处的 12 态生命周期状态（[[ncclSocketState]]）。',
        'salen': '当前 `addr` 实际有效的结构体字节长度（`int`：IPv4 为 `sizeof(sockaddr_in)`，IPv6 为 `sizeof(sockaddr_in6)`），传给 `bind()`/`connect()`。',
        'magic': '64 位握手校验魔数（`uint64_t`），防止端口复用或外部无关程序误连 NCCL 端口。',
        'type': '本套接字所属的子系统类型标签（[[ncclSocketType]]），握手时双方比对必须一致。',
        'customRetry': '是否由调用方自行处理建连重试（`int`：`0` 使用 NCCL 默认内置重试计数与退避，`1` 将重试控制权交还调用方如 RAS 模块，`socket.cc:579`）。',
        'finalizeCounter': '异步模式下记录 `magic` + `type`（共 12 字节）初始握手已收发字节进度的计数器（`int`，`socket.cc:491-535`），防止 TCP 流式半包把握手头切碎导致校验失败。',
        'finalizeBuffer': '长度为 `sizeof(uint64_t)`（8 字节）的异步握手暂存缓冲区（`char[8]`），在 `socketFinalizeAccept()` 分多次非阻塞读取 `magic` 或 `type` 时拼装完整字段。',
    },
)

N[1058] = dict(
    expect='ncclSocketOp',
    zh='多套接字并发操作描述体',
    brief='传给 ncclSocketMultiOp() 的单个异步收发任务描述符，用于同时在多条 ncclSocket 上双向并发收发避免死锁。',
    what=(
        '在 Bootstrap 环形 `AllGather` 或双环交换（`socketDoubleSendRecv()`，`src/bootstrap.cc:229,1050`）中，'
        '如果所有 rank 都先同步调完 `send()` 再调 `recv()`，当消息大过操作系统 TCP 缓冲区（[[env:NCCL_SOCKET_SNDBUF]]/[[env:NCCL_SOCKET_RCVBUF]]）时全环瞬间死锁！\n\n'
        '因此 `ncclSocketMultiOp(ops, numOps)`（`src/misc/socket.cc:905`）接受一个 `ncclSocketOp` 数组（例如同时挂 2 个发 + 2 个收共 4 项），'
        '循环非阻塞轮询推进每一项的 `socketProgress()` 更新各自的 `offset`，直到全部完成——既彻底杜绝 TCP 死锁，又跑出全双工并发吞吐！'
    ),
    life='在 `bootstrap.cc` 的 `socketDoubleSendRecv()` / `bootstrapAllGather()` 栈上构造数组传入 `ncclSocketMultiOp()`，全部操作完成后自动销毁。',
    m={
        'op': '操作方向常量（`int`：`NCCL_SOCKET_SEND` 表示发送，`NCCL_SOCKET_RECV` 表示接收）。',
        'sock': '本次操作目标套接字指针（[[ncclSocket]]*）。',
        'ptr': '发送源或接收目的数据缓冲区基地址（`void*`）。',
        'size': '本次期望收发的总字节数（`int`）。',
        'offset': '当前已成功收发的累计字节偏移量（`int`）。`ncclSocketMultiOp()` 入口将其归零，每轮推进递增，达到 `offset >= size` 计为单项完成。',
    },
)

# ==============================================================================
# 第三部分：跨进程 UDS（传 fd）与共享内存工具（ipcsocket / shmutils）
# ==============================================================================

N[677] = dict(
    expect='ncclIpcSocket',
    zh='Unix Domain Socket 跨进程传 fd 句柄',
    key=True,
    brief='封装 Linux 抽象命名空间 Unix Domain Socket（DGRAM）的句柄结构，专门支持跨进程传递 cuMem 显存 POSIX 文件描述符（SCM_RIGHTS）。',
    what=(
        '在第 10 章 [[ncclProxyState.ipcSock]] 中我们已经见过它的身影：开启现代 `cuMem` 显存管理（[[env:NCCL_CUMEM_ENABLE]]）且同机多进程运行时，'
        '不同进程间共享显存必须借助 Linux 内核的 **Unix Domain Socket 辅助控制消息（`SCM_RIGHTS`）** 才能把一个进程里的文件描述符（fd）安全复制到另一个进程的 fd 表中！\n\n'
        '`ncclIpcSocket`（`src/misc/ipcsocket.cc`）使用 `AF_UNIX` + `SOCK_DGRAM` 抽象命名套接字（路径形如 `\\0/tmp/nccl-socket-rank-hash`，不占磁盘文件、进程崩掉内核自动回收），'
        '配合 `ncclIpcSocketSendMsg` / `ncclIpcSocketRecvMsg` / `ncclIpcSocketSendFd` / `ncclIpcSocketRecvFd` 支撑第 10 章 `threadUDS` 收发 [[ncclIpcHdr]] 报文与 `cuMem` fd！'
    ),
    life='长期实例内嵌在 [[ncclProxyState.ipcSock]] 中由 `ncclProxyInit()` 调用 `ncclIpcSocketInit()` 创建、在 `ncclProxyServiceUDS()` 退出时 `ncclIpcSocketClose()` 关闭；客户端请求时则在栈上临时初始化发送后即关闭。',
    m={
        'fd': 'Linux `AF_UNIX` 数据报套接字文件描述符（`int`，未打开或已关闭时为 `-1`），支持 `poll()` 监听以及 `sendmsg()`/`recvmsg()` 传递辅助控制消息 `SCM_RIGHTS`。',
        'socketName': '长度为 `NCCL_IPC_SOCKNAME_LEN`（64 字节）的 UDS 绑定路径名（`char[64]`，按 `rank` 和 `hash` 格式化生成）。使用文件系统路径时在 `ncclIpcSocketClose()` 中调用 `unlink(socketName)` 清理残留套接字文件。',
        'abortFlag': '指向通信器全局原子中止标志的指针（`volatile uint32_t*`）。收发等待循环中反复原子检查它，一旦非零立刻退出防卡死（`ipcsocket.cc:136,224`）。',
    },
)

N[1092] = dict(
    expect='匿名联合体@ipcsocket.cc:108',
    zh='UDS 接收辅助控制消息对齐联合体',
    brief='定义在 ncclIpcSocketRecvMsg() 内部的经典 POSIX 对齐联合体，确保接收 SCM_RIGHTS 文件描述符的 control 字节数组严格满足 struct cmsghdr 对齐要求。',
    what=(
        '在 Linux `recvmsg()` 系统调用中，内核通过 `msg.msg_control` 字节缓冲区返回带外控制数据（如跨进程传来的文件描述符 `SCM_RIGHTS`）。'
        'POSIX 规范（`man 3 cmsg`）强制要求这块缓冲区必须按 `struct cmsghdr` 对齐，否则在严格对齐架构上可能触发总线错误！'
        '因此 `ncclIpcSocketRecvMsg()`（`src/misc/ipcsocket.cc:108`）按标准范式定义了这个局部匿名联合体 `control_un`。'
    ),
    life='局部变量建在 `ncclIpcSocketRecvMsg()` 函数栈上，单次 `recvmsg()` 提取出 `recvFd` 后随栈帧销毁。',
    m={
        'cm': '辅助控制消息头结构（`struct cmsghdr`），本身不直接读写，唯一作用是强迫编译器把整个联合体起始地址按 `struct cmsghdr` 的对齐边界对齐！',
        'control': '长度为 `CMSG_SPACE(sizeof(int))` 的原始控制消息字节数组（`char[]`），挂给 `msg.msg_control` 承接内核写入的 1 个整型文件描述符控制头与载荷。',
    },
)

N[1093] = dict(
    expect='匿名联合体@ipcsocket.cc:166',
    zh='UDS 发送辅助控制消息对齐联合体',
    brief='定义在 ncclIpcSocketSendMsg() 内部的经典 POSIX 对齐联合体，与接收端完全对称，用于安全构造携带 SCM_RIGHTS 文件描述符的 sendmsg 控制块。',
    what=(
        '与 `ncclIpcSocketRecvMsg()` 中的对齐联合体完全对称：`ncclIpcSocketSendMsg()`（`src/misc/ipcsocket.cc:166`）在栈上定义该匿名联合体 `control_un`，'
        '用 `CMSG_FIRSTHDR(&msg)` 填入 `SOL_SOCKET` / `SCM_RIGHTS` 和待传递的 `sendFd`，再由 `sendmsg()` 经内核把 fd 跨进程发送给目标 UDS 套接字！'
    ),
    life='局部变量建在 `ncclIpcSocketSendMsg()` 函数栈上，单次 `sendmsg()` 发完即随栈帧销毁。',
    m={
        'cm': '辅助控制消息头结构（`struct cmsghdr`），用于强制整个联合体满足 `struct cmsghdr` 内存对齐要求。',
        'control': '长度为 `CMSG_SPACE(sizeof(int))` 的原始控制消息字节数组（`char[]`），作为 `msg.msg_control` 承载本次要跨进程转交的 1 个文件描述符 `sendFd`。',
    },
)

N[1096] = dict(
    expect='shmHandleInternal',
    zh='POSIX 共享内存映射内部句柄',
    key=True,
    brief='对外不透明类型 ncclShmHandle_t 的真实底层实现，保存 /dev/shm 文件描述符、路径、CPU/GPU 映射指针、总长度与嵌入式引用计数。',
    what=(
        '在第 9 章旧版 SHM 传输（[[shmLegacyIpc]]）和第 10 章跨进程 Proxy 工单池（[[ncclProxyProgressState.handle]] / [[ncclProxyOps.handle]]）中，'
        '所有共享内存文件都通过 `ncclShmOpen()` 打开并返回一个不透明指针 `ncclShmHandle_t`，它的真正结构就是 `shmHandleInternal`（`src/misc/shmutils.cc:20`）！\n\n'
        '它有一个非常贴心的防残留机制：**`realShmSize = shmSize + refSize`**——NCCL 在用户申请的 `shmSize` 后面悄悄多分配了一小块内存专门存放**跨进程共享的引用计数 `*refcount`**！'
        '这样每个打开该 `/dev/shm/nccl-XXXXXX` 文件的进程在 `ncclShmClose()` 时都会原子递减它，或者提前 `unlink` 避免进程异常崩溃后在 `/dev/shm` 里留下海量僵尸垃圾文件占满内存盘！'
    ),
    life='由 `ncclShmOpen()`（`src/misc/shmutils.cc:48`）通过 `shmHandleInit()` 堆分配并完成 `open`/`ftruncate`/`mmap`（及可选 `cudaHostRegister`）；在 `ncclShmUnlink()` 解除文件路径链接；最后由 `ncclShmClose()`（`shmutils.cc:143`）反注册 CUDA、执行 `munmap`、关闭 `fd` 并释放句柄。',
    m={
        'fd': '打开的 `/dev/shm/nccl-XXXXXX` 共享内存文件描述符（`int`），在 `ncclShmClose()` 中调用 `close(fd)` 关闭。',
        'shmPath': '共享内存文件完整路径字符串副本（`char*`，堆上 `malloc` 保存），供 `ncclShmUnlink()` 或 `ncclShmClose()` 调用 `unlink()` 删除 `/dev/shm` 下的文件项，删后释放置 `NULL`。',
        'shmPtr': '通过 `mmap()` 映射到当前进程 **CPU 虚拟地址空间** 的共享内存起始指针（`char*`），释放时传给 `munmap(shmPtr, realShmSize)`。',
        'devShmPtr': '通过 `cudaHostRegister(..., cudaHostRegisterMapped)` + `cudaHostGetDevicePointer()` 拿到的 **GPU 可访问设备指针**（`void*`，不需要 GPU 访问时为 `NULL`）。关闭时若非空须先调 `cudaHostUnregister(shmPtr)`！',
        'shmSize': '调用方实际请求的可用共享内存有效字节数（`size_t`），同时也是隐藏引用计数在映射区中的偏移量。',
        'realShmSize': '实际向 `/dev/shm` 申请并 `mmap` 的总字节数（`size_t`，等于 `shmSize + refSize`），确保尾部能放下 `refcount` 整型并在 `munmap` 时完整释放整段映射。',
        'refcount': '指向共享内存映射区尾部（`(int*)(shmPtr + shmSize)`）的跨进程引用计数指针（`int*`）。多个进程打开同一文件时靠它协作决定何时执行 `unlink`，防止提早删路径或泄漏 `/dev/shm` 文件！',
    },
)

N[1053] = dict(
    expect='ncclShmemCollBuff',
    zh='机内共享内存双缓冲 AllGather 工具',
    brief='挂在 ncclNvlsSharedRes.nvlsShmem 上的极速机内共享内存集合缓冲，用奇偶双缓冲 + 缓存行隔离计数器实现零锁 ncclShmemAllgather()。',
    what=(
        '在机内 NVLS（NVSwitch 硬件多播）零拷贝内存注册等高频初始化/捕获路径上，同机多张 GPU 之间需要极低延迟地交换每张卡的小块元数据（如多播偏移量）。'
        '如果每次都走 TCP Bootstrap `AllGather` 就太慢了！\n\n'
        '于是 `src/misc/shmutils.cc:186` 提供了 **`ncclShmemAllgather()`**，而 `ncclShmemCollBuff` 就是它背后的**双缓冲共享内存竞技场**：\n'
        '- **奇偶双缓冲（`round % 2` → `ptr[0]/ptr[1]`、`cnt[0]/cnt[1]`）**：因为有两套缓冲交替使用，快一步的 rank 开始写下一轮（`round + 1`）时，绝不会覆盖慢一步的 rank 正在读的上一轮数据，彻底省去第二道屏障（Barrier）！\n'
        '- **缓存行隔离计数（`CACHE_LINE_SIZE * localRank`）**：每个本地 rank 原子写 `cnt[curIndex]` 里自己专属的缓存行，然后自旋等待其他所有本地 rank 的计数都追上 `nextRound`，随即把 `ptr[curIndex]` 里所有人的数据拷进 `recvbuff`！'
    ),
    life='内嵌在第 9 章 [[ncclNvlsSharedRes.nvlsShmem]] 中，由 NVLS 初始化分配共享内存并切分出 `ptr[2]` 与 `cnt[2]`；在每次 `ncclShmemAllgather()` 中推进 `round`，随 NVLS 共享资源销毁。',
    analogy='就像实验室里两块并排的白板（`ptr[0]` 和 `ptr[1]`）：第 1 轮大家在左白板各自格子里写数据、写完举手（`cnt[0]`）然后抄走全组答案；第 2 轮直接转去右白板写，完全不怕有人左白板还没抄完就被擦掉！',
    m={
        'cnt': '长度为 2 的双缓冲到达计数区指针数组（`size_t*[2]`，对应奇偶两轮）。每块区域按 `CACHE_LINE_SIZE` 步长为每个本地 rank 隔离出一个原子整数槽，消除多核写同一缓存行的伪共享（`shmutils.cc:201-206`）。',
        'ptr': '长度为 2 的双缓冲数据交换区指针数组（`void*[2]`，对应奇偶两轮）。每个本地 rank `i` 的数据槽位于 `(char*)ptr[curIndex] + i * maxTypeSize`。',
        'round': '当前已完成的集合轮次计数器（`int`，每次调用 `ncclShmemAllgather()` 递增 1），通过 `round % 2` 在 0 号和 1 号两套缓冲区之间无缝交替切换。',
        'maxTypeSize': '单次 `ncclShmemAllgather()` 允许每个 rank 贡献的最大元素字节数（`size_t`），用于校验 `typeSize` 不越界并计算每个 rank 在 `ptr[]` 中的固定槽位步长。',
    },
)

# ==============================================================================
# 第四部分：纯 TCP Socket 跨机传输后端（src/transport/net_socket.cc）
# ==============================================================================

N[1689] = dict(
    expect='ncclNetSocketDev',
    zh='Socket 传输逻辑网卡描述体',
    brief='ncclNetSocket 全局设备数组 ncclNetSocketDevs[] 的元素，保存每张被选中的以太网卡 IP 地址、接口名与 PCIe 拓扑路径。',
    what=(
        '当集群没有 InfiniBand/RoCE 网卡（或禁用 IB）启用内置 `ncclNetSocket`（`src/transport/net_socket.cc`）时，'
        '`ncclNetSocketInit()` 会根据 [[env:NCCL_SOCKET_IFNAME]] 和 [[env:NCCL_SOCKET_FAMILY]] 扫描本机所有可用以太网口，'
        '把每张网口登记为一个 `ncclNetSocketDev`（含其 `/sys/class/net/devName/device` PCIe 路径，让 NCCL 拓扑模块也能为多张万兆/百兆以太网卡就近绑定最近的 GPU！）。'
    ),
    life='静态全局数组 `ncclNetSocketDevs[MAX_IFS]`，在 `ncclNetSocketInit()`（`net_socket.cc:68`）填充，全进程生命周期只读。',
    m={
        'addr': '该以太网口对应的 IPv4/IPv6 地址（[[ncclSocketAddress]]），在 `ncclNetSocketListen()` 绑定监听套接字时传入。',
        'devName': 'Linux 网络接口名称字符串（`char[MAX_IF_NAME_SIZE]`，如 `"eth0"`、`"ens3f0"`），用于读取 sysfs 速率/厂商信息及日志打印。',
        'pciPath': '该以太网卡在 Linux sysfs 中的规范 PCIe 设备路径（`char*`），上报到 `props->pciPath` 供第 3 章拓扑模块计算 GPU-NIC 距离。',
    },
)

N[1690] = dict(
    expect='ncclNetSocketCommState',
    zh='Socket 传输非阻塞建连状态枚举',
    brief='驱动 ncclNetSocketConnect() 和 ncclNetSocketAccept() 异步建立 1 条控制连接 + 多条并行数据连接的 5 态状态机。',
    what=(
        '与第 12 章的 [[ncclIbCommState]] 一样，纯 TCP 传输的 `connect()`/`accept()` 也必须绝不阻塞 Proxy 控制线程！'
        '因为一条 `ncclNetSocketComm` 底下要并行建好 **`nSocks` 条数据 TCP 连接 + 1 条控制 TCP 连接 `ctrlSock`**，'
        '为了防止并发连入顺序错乱（比如第 3 号数据连接比第 1 号先到达服务端），每连上一条就通过 `Send`/`Recv` 顺带互换 1 字节的槽位编号 `i`，全部 `nSocks + 1` 条建齐才交付连接！'
    ),
    life='保存在 [[ncclNetSocketCommStage.state]] 中，由 `ncclNetSocketConnect()` 和 `ncclNetSocketAccept()` 逐条推进直到建完全部 `nSocks + 1` 条套接字。',
    m={
        'ncclNetSocketCommStateStart': '初始态（值 `0`）。首次进入时分配 [[ncclNetSocketComm]] 并从第 `0` 条连接开始循环创建。',
        'ncclNetSocketCommStateConnect': '发送方等待当前第 `iteration` 条 TCP 套接字异步连接就绪态（值 `1`），轮询 `ncclSocketReady()`。',
        'ncclNetSocketCommStateAccept': '接收方等待新 TCP 套接字异步 `accept` 就绪态（值 `3`，注：枚举跳过值 `2`）。',
        'ncclNetSocketCommStateSend': '发送方向接收方发送 1 字节槽位索引 `i`（值 `4`），告知接收方“刚连上的这条是第 `i` 号数据 Socket 还是 `ctrlSock`（`i == nSocks`）”。',
        'ncclNetSocketCommStateRecv': '接收方读取发送方发来的 1 字节槽位索引 `sendSockIdx`（值 `5`），据此把刚接纳的 `sock` 精准放进 `rComm->socks[sendSockIdx]` 或 `rComm->ctrlSock`！',
    },
)

N[1691] = dict(
    expect='ncclNetSocketCommStage',
    zh='Socket 传输异步建连现场',
    brief='保存非阻塞建立多条并行 TCP 连接时的当前状态、已建连接计数器 iteration、临时套接字指针与在建连接体指针。',
    what=(
        '与第 12 章 [[ncclIbCommStage]] 作用完全一致：分别内嵌在发送方的 [[ncclNetSocketHandle.stage]] 和接收方的 [[ncclNetSocketListenComm.stage]] 中，'
        '让多次非阻塞重入的 `ncclNetSocketConnect()` / `ncclNetSocketAccept()` 能够精确记住“目前建到第 `iteration` 条 Socket、停在哪个状态”，绝不阻塞也不重头再来！'
    ),
    life='内嵌在 [[ncclNetSocketHandle.stage]] 与 [[ncclNetSocketListenComm.stage]] 中，在异步建连全程保存断点，全部 `nSocks + 1` 条建齐后重置。',
    m={
        'state': '当前建连所处的 5 态状态机值（[[ncclNetSocketCommState]]）。',
        'iteration': '当前正在建立的连接序号（`uint8_t`，从 `0` 递增到 `nSocks`）：`0 .. nSocks - 1` 对应并行数据通道 `socks[]`，第 `nSocks` 条对应控制通道 `ctrlSock`！',
        'sock': '当前正在异步 `connect` 或 `accept` 中的单个 [[ncclSocket]] 指针（发送方直接指向 `comm->socks + i` / `&comm->ctrlSock`，接收方暂存新分配待归位的临时 `sock`）。',
        'comm': '正在构建中的 [[ncclNetSocketComm]] 指针，全部连接建齐后交付给上层并清零。',
    },
)

N[1692] = dict(
    expect='ncclNetSocketHandle',
    zh='Socket 传输建连句柄（ncclNetHandle_t 实体）',
    brief='ncclNetSocketListen() 写入 128 字节 ncclNetHandle_t 的 TCP 建连门票，除地址和魔数外还携带协商好的并行连接数 nSocks 与线程数 nThreads。',
    what=(
        '在第 11 章 `net.cc` 回退到内置 `ncclNetSocket` 时，经 Bootstrap 交换的 128 字节 `ncclNetHandle_t` 就是这个 `ncclNetSocketHandle`！'
        '接收端在 `ncclNetSocketListen()`（`net_socket.cc:351`）中根据网卡速度和环境变量 [[env:NCCL_SOCKET_NTHREADS]] / [[env:NCCL_NSOCKS_PERTHREAD]] 算好最佳并行度 `nSocks` 和 `nThreads`，'
        '一并写进句柄发给发送端，确保收发两端的并行 TCP 连接总数严格一致！'
    ),
    life='由接收端 `ncclNetSocketListen()` 填入 128 字节缓冲，经 Bootstrap 传给发送端后，在 `ncclNetSocketConnect()` 期间复用其 `stage` 保存建连进度。',
    m={
        'connectAddr': '接收端监听套接字的 IP+端口地址（[[ncclSocketAddress]]），发送端所有 `nSocks + 1` 条连接都向此地址发起握手。',
        'magic': '64 位校验魔数（`uint64_t`，`NCCL_SOCKET_MAGIC`），传入每次 `ncclSocketInit()` 防串线。',
        'nSocks': '协商确定的单条逻辑连接并行使用的**数据 TCP 连接总数**（`int`，等于 `nThreads * nSocksPerThread`，上限 `MAX_SOCKETS = 64`）。',
        'nThreads': '协商确定的后台并发收发工作线程数量（`int`，受 [[env:NCCL_SOCKET_NTHREADS]] 控制，上限 `MAX_THREADS = 16`）。',
        'stage': '内嵌的异步建连现场（[[ncclNetSocketCommStage]]），专供发送方 `ncclNetSocketConnect()` 非阻塞重试期间记录进度。',
    },
)

N[1693] = dict(
    expect='ncclNetSocketTask',
    zh='Socket 后台线程单个分片传输任务',
    brief='由一条 ncclNetSocketRequest 切分出来、分配给某条后台工作线程在指定 TCP Socket 上收发一个数据块的子任务单元。',
    what=(
        '单条 TCP 连接在 Linux 内核协议栈里很容易被单核 CPU 软中断打满（跑不到 100Gbps）。'
        '因此当一条 [[ncclNetSocketRequest]] 的消息大小超过内联阈值时，`ncclNetSocketTest()` 会把它按不小于 [[env:NCCL_SOCKET_MIN_TASKSIZE]]（默认 64 KiB）的粒度切成最多 `nSocks` 个分片，'
        '每个分片封装成一个 `ncclNetSocketTask` 丢进不同后台工作线程的 [[ncclNetSocketTaskQueue]] 里并发走多条 TCP 流狂飙！'
    ),
    life='预分配在每条工作线程的 [[ncclNetSocketTaskQueue.tasks]] 环形数组中；由 `ncclNetSocketGetTask()`（`net_socket.cc:495`）分配填充，由 `persistentSocketThread()`（`net_socket.cc:232`）循环推进 `ncclSocketProgress()` 直到 `offset == size`，由 `ncclNetSocketTest()` 确认完成并置 `used = 0` 回收。',
    m={
        'op': '传输方向（`int`：`NCCL_SOCKET_SEND` 发送 或 `NCCL_SOCKET_RECV` 接收）。',
        'data': '本分片在用户/中转缓冲区中的起始地址指针（`void*`，等于原请求 `r->data + chunkOffset`）。',
        'size': '本分片需要收发的字节长度（`int`）。',
        'sock': '分配给本分片使用的具体数据 TCP 套接字指针（[[ncclSocket]]*，从 `comm->socks[]` 轮询选出）。',
        'offset': '本分片当前已经通过 `ncclSocketProgress()` 成功收发的字节进度（`int`），当 `offset == size` 表示该分片传输完毕。',
        'used': '槽位占用标记（`int`：`0` 空闲可分配，`1` 已提交给工作线程执行中）。工作线程只扫描 `used == 1 且 offset 小于 size` 的槽位。',
        'result': '后台工作线程执行 `ncclSocketProgress()` 写回的执行结果码（[[ncclResult_t]]）。若中途断链出错，主 Proxy 线程在 `ncclNetSocketTest()` 读到此字段并立刻向上报错！',
    },
)

N[1694] = dict(
    expect='ncclProfilerInfo',
    zh='Socket 传输剖析事件句柄（net_socket.cc）',
    brief='net_socket.cc 版的极简剖析器信息结构，保存 Socket 传输自身的剖析事件句柄 eHandle 与上层 ProxyStep 父事件句柄 pHandle。',
    what=(
        '与第 12 章 `net_ib.cc` 里追踪多 QP 的同名结构体相比，`net_socket.cc` 的 `ncclProfilerInfo` 非常简洁（仅 2 个指针）：'
        '记录从第 10 章 [[ncclProxyEventHandle]] 透传下来的父事件句柄 `pHandle`，以及针对控制/数据套接字操作启动的子事件句柄 `eHandle`（事件描述体使用 [[ncclProfilerNetSockDescr_v1_t]]），'
        '让性能剖析器能同样看清纯 TCP 传输每一笔收发的耗时！'
    ),
    life='内嵌在 [[ncclNetSocketRequest.pInfo]] 中（并由 [[ncclNetSocketThreadResources.pInfo]] 指针引用），在每次 `isend`/`irecv` 传入 `pHandle`，首次推进时启动 `eHandle`，传输完成时停止并清 `NULL`。',
    m={
        'eHandle': '本 Socket 传输请求在剖析插件中创建的子事件句柄（`void*`）。在 `ncclNetSocketTest()`（`net_socket.cc:623`）首次发/收控制头时调用 `ncclProfilerFunction(..., ncclProfilerNetEventStart, ...)` 创建，请求完成时触发 `ncclProfilerNetEventStop` 并清 `NULL`。',
        'pHandle': '来自上层 Proxy 层的父事件句柄（`void*`，即第 10 章 [[ncclProxyEventHandle]] 传下来的步进事件句柄），用于把底层 TCP Socket 传输耗时挂载为上层 ProxyStep 的子事件。',
    },
)

N[1695] = dict(
    expect='ncclNetSocketRequest',
    zh='Socket 传输在途异步请求块',
    key=True,
    brief='ncclNetSocketIsend / Irecv 返回给第 11 章上层的不透明 request 实体，协调控制流消息长度/小包内联交换与多路数据子任务汇聚。',
    what=(
        '对应第 12 章的 [[ncclIbRequest]]，这是纯 TCP 传输下第 10 章 [[ncclProxySubArgs.requests]] 指向的真实对象（住在 [[ncclNetSocketComm.requests]] 池里）！\n\n'
        '它采用了一套兼顾**小包低延迟**和**大包高吞吐**的双轨协议（在 `ncclNetSocketTest()`，`net_socket.cc:535-650` 中推进）：\n'
        '1. **第 1 阶段（走 `ctrlSock` 控制流 + `inlineData` 内联优化）**：发送方先把 4 字节真实消息长度 `size` 写进 `inlineData` 头部；如果消息很小（不超过 [[env:NCCL_SOCKET_INLINE]]，默认 128 字节），直接把载荷**紧贴在长度后面一并从 `ctrlSock` 发走**，完全跳过后台多线程和分片！\n'
        '2. **第 2 阶段（大包走多路并行 `tasks[0..nSubs-1]`）**：若消息大于内联阈值，控制头交换完毕后，立刻把大消息切成 `nSubs` 个 [[ncclNetSocketTask]] 派发给后台多线程并发收发，并轮询等待所有 `nSubs` 个子任务全部 `offset == size` 即宣告完成！'
    ),
    life='预分配在 [[ncclNetSocketComm.requests]] 数组（`MAX_REQUESTS` 槽）；在 `ncclNetSocketGetRequest()`（`net_socket.cc:475`）获取，由 `ncclNetSocketTest()` 推进状态直至全部完成后置 `used = 0` 归还。',
    sections={
        'op': '① 请求载荷、控制流内联缓冲与阶段进度',
        'comm': '② 所属连接、切分出的多线程子任务数组与剖析信息',
    },
    m={
        'op': '请求方向（`int`：`NCCL_SOCKET_SEND` 发送 或 `NCCL_SOCKET_RECV` 接收）。',
        'data': '上层传入的源/目的主机缓冲区指针（`void*`，注：TCP Socket 不支持 GPUDirect，始终读写 CPU 主机缓冲）。',
        'size': '发送方为待发送字节数，接收方初始为缓冲区容量上限、收完控制头后更新为发送方通告的真实消息字节数（`int`）。',
        'inlineData': '指向 [[ncclNetSocketComm.inlineData]] 中属于本槽位的小块暂存区（`void*`，大小为 `SOCKET_CTRL_SIZE + NCCL_SOCKET_INLINE`）。前 4 字节存消息长度控制头，后接最多 128 字节小消息内联载荷！',
        'ctrlSock': '指向所属连接的控制套接字 `&comm->ctrlSock`（[[ncclSocket]]*），专门按序收发每笔请求的长度控制头及内联小包。',
        'offset': '当前控制头（含内联载荷）在 `ctrlSock` 上已收发的字节进度（`int`，初始 `-1` 表示尚未发/收完控制头，进度驱动详见 `net_socket.cc:550`）。',
        'used': '请求槽位占用标记（`int`：`0` 空闲，`1` 在途活跃）。',
        'comm': '反向指向所属 [[ncclNetSocketComm]] 的指针，用于在 `ncclNetSocketTest()` 里派发子任务并访问后台线程资源。',
        'tasks': '长度为 `MAX_SOCKETS`（64）的子任务指针数组（[[ncclNetSocketTask]]*[64]），保存本次大消息切分派发出去的全部在途分片任务（有效长度为 `nSubs`）。',
        'nSubs': '本次请求实际切分派发出的并行子任务个数（`int`）。走内联小包或 0 字节消息时为 `0`；大消息时为 `1` 到 `comm->nSocks`。',
        'pInfo': '内嵌的 Socket 级剖析信息结构体（[[ncclProfilerInfo]]），追踪该请求在剖析插件中的起止事件。',
    },
)

N[1696] = dict(
    expect='ncclNetSocketTaskQueue',
    zh='Socket 工作线程环形任务队列',
    brief='每条后台 Socket 工作线程专属的环形任务槽数组，由 Proxy 线程投递 ncclNetSocketTask，由工作线程轮询消费。',
    what=(
        '挂在 [[ncclNetSocketThreadResources.threadTaskQueue]] 中。'
        '为了避免每次发分片都 `malloc` 任务节点，队列在首次投递任务时按 `len = MAX_REQUESTS * DIVUP(nSocks, nThreads)` 一次性 `calloc` 出固定环形数组 `tasks`，'
        'Proxy 线程通过 `next` 游标顺时针填槽并唤醒条件变量，工作线程只需线性扫描本队列中未完成的任务即可全速推进自己名下的全部 TCP Socket！'
    ),
    life='内嵌在 [[ncclNetSocketThreadResources.threadTaskQueue]] 中，`tasks` 数组在首笔任务到达时懒分配（`net_socket.cc:505`），连接关闭时在 `ncclNetSocketClose()` 释放。',
    m={
        'next': '环形任务数组的下一个待分配写入下标（`int`，每次投递按 `(next + 1) % len` 回绕）。工作线程也把上次看到的 `next` 记作 `mark`，用来在条件变量等待条件中判断是否有新任务入队（`net_socket.cc:242,283`）！',
        'len': '环形数组 `tasks` 的总槽位长度（`int`，等于 `MAX_REQUESTS * DIVUP(comm->nSocks, comm->nThreads)`）。',
        'tasks': '指向预分配好的 [[ncclNetSocketTask]] 连续环形数组首地址（`struct ncclNetSocketTask*`）。',
    },
)

N[1697] = dict(
    expect='ncclNetSocketThreadResources',
    zh='Socket 后台工作线程上下文',
    brief='ncclNetSocketComm 为每条常驻收发工作线程（persistentSocketThread）维护的专属控制块，含任务队列、停机标志与唤醒锁。',
    what=(
        '一条 [[ncclNetSocketComm]] 最多可拉起 `MAX_THREADS = 16` 条常驻后台工作线程 `persistentSocketThread()`（`net_socket.cc:232`，按需在首个任务派发时懒启动）。'
        '每条线程独享一个 `ncclNetSocketThreadResources`：\n'
        '- 当队列里有未完成任务时，线程紧密轮询自己负责的那几条 TCP Socket 推进 `ncclSocketProgress()` 榨干带宽；\n'
        '- 一旦所有任务都收发完毕且没有新任务入队（`mark == myQueue->next`），线程立刻在 `threadMutex` + `threadCond` 上安心休眠，零 CPU 空转！'
    ),
    life='作为数组 `threadResources[MAX_THREADS]` 内嵌在 [[ncclNetSocketComm.threadResources]] 中；首笔任务到达时填充并启动对应 `helperThread`；连接关闭时置 `stop = 1` 唤醒并 `pthread_join` 后释放 `threadTaskQueue.tasks`。',
    m={
        'threadTaskQueue': '本工作线程专属的环形分片任务队列（[[ncclNetSocketTaskQueue]]）。',
        'stop': '线程退出通知标志（`int`：`0` 正常运行，`1` 通知停机）。`ncclNetSocketClose()` 加锁置 `1` 并 `notify_one()` 唤醒休眠线程优雅退出。',
        'comm': '反向指向所属 [[ncclNetSocketComm]] 的指针，工作线程据此读取 `nSocks`、`nThreads` 等连接全局参数。',
        'pInfo': '指向当前派发任务所属 [[ncclNetSocketRequest.pInfo]] 的剖析信息指针（[[ncclProfilerInfo]]*），供工作线程在启动/结束单个 Socket 分片剖析事件时取用父事件句柄 `pHandle`。',
        'threadMutex': '保护新任务唤醒判定和停机信号可见性的互斥锁（`std::mutex`），与 `threadCond` 搭配使用。',
        'threadCond': '工作线程空闲休眠与新任务到达即时唤醒用的条件变量（`std::condition_variable`）。',
    },
)

N[1698] = dict(
    expect='ncclNetSocketListenComm',
    zh='Socket 传输监听连接上下文',
    brief='ncclNetSocketListen() 返回给第 11 章 recvNetResources.netListenComm 的底层 TCP 监听对象，保存监听套接字、异步现场与协商并发度。',
    what=(
        '与第 12 章的 [[ncclIbListenComm]] 镜像对应：在纯 TCP 传输模式下，第 11 章 `recvProxySetup()` 调用 `ncclNet->listen()` 得到的对象就是 `ncclNetSocketListenComm`。'
        '它不仅保存着监听 [[ncclSocket]] 和异步接纳现场 `stage`，还记住了提前算好的 `nSocks` 和 `nThreads`，在 `ncclNetSocketAccept()` 接纳完 `nSocks + 1` 条连接后把它们复制给新创建的 [[ncclNetSocketComm]]！'
    ),
    life='由 `ncclNetSocketListen()`（`net_socket.cc:351`）分配并写入 [[recvNetResources.netListenComm]]；在 `ncclNetSocketAccept()` 期间使用；最后由 `ncclNetSocketCloseListen()` 关闭套接字并释放。',
    m={
        'sock': '绑定在指定以太网口地址上的非阻塞 TCP 监听套接字（[[ncclSocket]]）。',
        'stage': '接收方异步 `ncclNetSocketAccept()` 接纳多条并行连接时保存进度的状态机现场（[[ncclNetSocketCommStage]]）。',
        'nSocks': '为每条接入连接预定的并行数据 TCP 连接数量（`int`，由 `ncclNetSocketGetNsockNthread()` 结合网卡速率和环境变量算得）。',
        'nThreads': '为每条接入连接预定的后台并发工作线程数（`int`）。',
        'dev': '该监听对象绑定的逻辑以太网卡编号（`int`，索引全局 `ncclNetSocketDevs[dev]`）。',
    },
)

N[1699] = dict(
    expect='ncclNetSocketComm',
    zh='Socket 传输收发连接完整实体',
    key=True,
    brief='ncclNetSocketConnect / Accept 返回给第 11 章 netSendComm / netRecvComm 的真实底层对象，集成控制流、多路并行数据 Socket 池与多线程引擎。',
    what=(
        '与第 12 章区分 `ncclIbSendComm` / `ncclIbRecvComm` 不同，TCP 是天然全双工对称协议，因此 `net_socket.cc` 的发送连接和接收连接**统一使用同一个结构体 `ncclNetSocketComm`**！\n\n'
        '它就是第 11 章 [[sendNetResources.netSendComm]] 和 [[recvNetResources.netRecvComm]] 在纯以太网环境下的真正实体：\n'
        '- **1 条 `ctrlSock` + 最多 64 条 `socks[]`**：小消息走 `ctrlSock` + `inlineData` 一步直达；大消息经 `nextSock` 轮询切分派发给多条 `socks[]`；\n'
        '- **最多 16 条常驻 `helperThread[]`**：按需懒启动，各自通过 `threadResources[tid]` 并发推进自己名下的 TCP 流，把普通 TCP 网卡带宽榨干到极致！'
    ),
    life='发送端由 `ncclNetSocketConnect()`（`net_socket.cc:379`）创建，接收端由 `ncclNetSocketAccept()`（`net_socket.cc:420`）创建；运行期承载所有 `isend`/`irecv`/`test`；退出时由 `ncclNetSocketClose()`（`net_socket.cc:688`）停止全部工作线程、关闭 `ctrlSock` 与所有 `socks[]` 并释放 `inlineData` 与自身。',
    analogy='就像一家多窗口并行发运的公路物流站：门口 1 个快速信封窗口（`ctrlSock` + `inlineData`）专门发轻小信件和货运总清单，后面停着多辆卡车（`socks[]`）配多位专职司机（`helperThread[]`），遇到大宗货物立刻拆车并行上路！',
    sections={
        'ctrlSock': '① 控制套接字、多路并行数据套接字数组与设备标识',
        'nSocks': '② 并发配置、内联缓冲、请求池与常驻后台工作线程',
    },
    m={
        'ctrlSock': '专属控制流 TCP 套接字（[[ncclSocket]]），负责每笔请求的 4 字节真实消息长度同步以及小于等于 [[env:NCCL_SOCKET_INLINE]] 的小消息内联直传。',
        'socks': '长度为 `MAX_SOCKETS`（64）的并行数据流 TCP 套接字数组（`struct ncclSocket[64]`，有效数量为 `nSocks`），按 `nextSock` 轮询承载大消息切分后的多路并发传输。',
        'dev': '本连接绑定的逻辑以太网卡编号（`int`，索引 `ncclNetSocketDevs[dev]`），同时用于给工作线程命名（`"NCCL SockS..."`）。',
        'cudaDev': '发起本连接的 GPU 设备号（`int`，通过 `cudaGetDevice()` 获取，`net_socket.cc:395`），用于工作线程命名便于 `top`/`htop` 与剖析器区分每张 GPU 的网络线程。',
        'nSocks': '本连接实际开启的并行数据 TCP 连接数量（`int`，受 [[env:NCCL_NSOCKS_PERTHREAD]] × `nThreads` 控制）。',
        'nThreads': '本连接配置的后台并发工作线程总数（`int`，受 [[env:NCCL_SOCKET_NTHREADS]] 控制）。',
        'nextSock': '轮询分配数据套接字的循环游标（`int`，每次分配任务按 `(nextSock + 1) % nSocks` 递增，并通过 `nextSock % nThreads` 均匀映射到对应工作线程！）。',
        'inlineData': '为全部 `MAX_REQUESTS` 个请求槽一次性分配的连续控制/内联缓冲池（`void*`，总大小 `MAX_REQUESTS * (SOCKET_CTRL_SIZE + NCCL_SOCKET_INLINE)`，`net_socket.cc:415`）。',
        'requests': '固定长度的异步请求控制块池（`struct ncclNetSocketRequest[MAX_REQUESTS]`），承载在途的 `ncclNetSocketIsend` / `ncclNetSocketIrecv` 请求。',
        'helperThread': '长度为 `MAX_THREADS`（16）的后台工作线程句柄数组（`pthread_t[16]`），在某线程首次分到任务时才懒调用 `pthread_create` 启动 `persistentSocketThread()`，零任务时零线程开销！',
        'threadResources': '长度为 `MAX_THREADS`（16）的后台工作线程控制块数组（[[ncclNetSocketThreadResources]] 数组），与 `helperThread[]` 一一对应。',
    },
)
