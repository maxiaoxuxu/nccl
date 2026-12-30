# -*- coding: utf-8 -*-
"""b15_ras：第 17 章（集群监控、心跳与卡死诊断子系统 RAS，33 个类型、216 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/ras.h、src/ras/ras_internal.h、src/ras/ras.cc、
src/ras/collectives.cc、src/ras/client_support.cc 等 5 个文件）核实编写。"""

CHAPTER_INTRO = {
    'C17': (
        '当一个几百上千张 GPU 的分布式大模型训练任务突然“卡死（Hang）”在某个 AllReduce 上时，运维和算法工程师最头疼的问题永远是：**到底是哪一台机器的哪张卡慢了一步、出了网卡异步错误，还是进程已经悄悄挂掉了？**\n\n'
        'NCCL 内置的 **RAS（Reliability, Availability, Serviceability，可靠性/可用性/可维护性）子系统**（本章共 33 个类型、覆盖 5 个源码文件，由 [[env:NCCL_RAS_ENABLE]]、[[env:NCCL_RAS_ADDR]] 与 [[env:NCCL_RAS_TIMEOUT_FACTOR]] 控制）就是专门回答这个问题的**集群健康哨兵与分布式诊断网络**！\n\n'
        '每个启用 RAS 的 NCCL 进程在初始化首个 [[ncclComm]] 时，都会默默在后台拉起一条独立的 `NCCL RAS` 守护线程：即使主训练线程已经完全卡死在 GPU Kernel 或集合通信里，这条后台 RAS 线程依然保持清醒，通过一条独立于业务数据面的 TCP 容错环形网互相心跳、同步节点列表，并随时响应外部 `ncclras` 客户端的查询！建议按 **5 个层次** 轻松读通：\n\n'
        '1. **第一层：主线程接入与进程内管道通知（`ras.h`、`ras.cc`，3 个类型）**\n'
        '   - 每次创建通信器时，各 Rank 把自己的 RAS 监听地址、`pid`、`cudaDev`/`nvmlDev` 与主机/进程哈希装进 **[[rasRankInit]]** 随 Bootstrap 收集后，经管道消息 **[[rasNotification]]**（[[rasNotificationType]]）安全投递给本进程的 RAS 线程。\n'
        '2. **第二层：节点档案、容错双向环与连接/Socket 状态机（`ras_internal.h`，6 个类型）**\n'
        '   - 全集群每条 RAS 线程都维护一份完全一致的进程表 **[[rasPeerInfo]]**，并在其上织起前驱/后继双向容错骨干环（**[[rasLink]]** + **[[rasLinkConn]]**，主连接卡顿时自动拉起绕行 Fallback 备用连接）；\n'
        '   - 逻辑连接 **[[rasConnection]]** 负责跨断线重连、`peersHash`/`deadPeersHash` 差量同步与心跳延迟统计，其下挂接负责非阻塞收发与 5 态流转（[[rasSocketStatus]]）的底层 **[[rasSocket]]**。\n'
        '3. **第三层：RAS 网络协议帧与发送队列（`ras_internal.h`，5 个类型）**\n'
        '   - 所有 RAS 节点间通信（握手、心跳 `KEEPALIVE`、节点表同步 `PEERSUPDATE`、集体查询 `COLLREQ`/`COLLRESP`）以及客户端输出都封装在变长协议帧 **[[rasMsg]]**（[[rasMsgType]] / [[rasCollectiveType]]）中，入队发送时由 **[[rasMsgMeta]]** 跟踪部分发送进度，通信器则用三元组 **[[rasCommId]]** 唯一标识。\n'
        '4. **第四层：分布式集体诊断状态机与卡死快照（`ras_internal.h`、`collectives.cc`，9 个类型）**\n'
        '   - 收到诊断命令后，根 RAS 线程发起 **[[rasCollRequest]]** 沿双向环泛洪广播（配 64 槽 LRU **[[rasCollHistoryEntry]]** 防环路重复），各节点创建 **[[rasCollective]]** 汇总本地与下游回传的 **[[rasCollResponse]]**；\n'
        '   - 两类核心快照直击故障根因：**[[rasCollConns]]** 汇报全网心跳延迟与时钟偏移异常；**[[rasCollComms]]** / **[[rasCollComms::comm]]** / **[[comm::rank]]** 直接读取每个本地 [[ncclComm]] 的集合序号（[[ncclComm.seqNumber]]）、初始化状态（[[ncclComm.initState]]）、异步错误（[[ncclComm.asyncResult]] 与第 10 章 [[ncclProxyState.asyncResult]]）及中止/销毁标志，并由存活邻居用 **[[rasCollCommsMissingRank]]** 补报失联 Rank！\n'
        '5. **第五层：外部诊断客户端状态机与离群点报告引擎（`ras_internal.h`、`client_support.cc`，9 个类型）**\n'
        '   - **[[rasClient]]** 监听 [[env:NCCL_RAS_ADDR]]（默认 `localhost:28028`），按 [[rasClientStatus]] 状态机先后跑完连接诊断（`CONNS`）与通信器诊断（`COMMS`），借助 **[[rasAuxComm]]**、**[[rasValCount]]**、**[[rasACStatus]]** / **[[rasACError]]** 自动揪出集合操作计数不一致（`MISMATCH`）、异步报错（`ERROR`）或失联（`INCOMPLETE`）的“害群之马”，按 [[rasOutputFormat]] 输出精炼文本或完整 JSON 报告！\n\n'
        '**建议阅读顺序：** [[rasRankInit]] / [[rasNotification]] → [[rasPeerInfo]] / [[rasLink]] / [[rasConnection]] / [[rasSocket]] → [[rasMsg]] / [[rasMsgMeta]] → [[rasCollective]] / [[rasCollRequest]] / [[rasCollResponse]] / [[rasCollComms]] / [[comm::rank]] → [[rasClient]] / [[rasAuxComm]] / [[rasACError]]。'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：NCCL 主线程接入与进程内管道通知（src/include/ras.h & src/ras/ras.cc，3 个类型）
# ==============================================================================

N[1042] = dict(
    expect='rasRankInit',
    zh='Rank 接入 RAS 初始化名片',
    key=True,
    brief='NCCL 常规通信器初始化阶段用来向 RAS 线程登记各 Rank 身份的名片结构体：先由 `ncclRasCommInit()` 填好本进程 RAS 监听端口，经 Bootstrap 全集群交换后再经 `ncclRasAddRanks()` 注入 RAS 节点表！',
    what=(
        '一个集群里可能同时存在多个互不相干的通信器，也可能一个进程里跑了多张 GPU（多 Rank）。'
        '在 `ncclCommInitRank` 期间：\n'
        '1. 本卡先调用 `ncclRasCommInit(comm, &myRank)`：若是本进程第一次初始化，则创建全局唯一的 RAS 监听 Socket（随机端口）和 `NCCL RAS` 后台线程，并把实际绑定的监听地址写回 `myRank.addr`；\n'
        '2. 所有 Rank 借助 Bootstrap `AllGather` 互相交换各自的 `rasRankInit` 名片；\n'
        '3. 最后调用 `ncclRasAddRanks(ranks, nranks)` 把收齐的全通信域成员名片经进程内管道发给 RAS 线程，后者据此合并更新全局 [[rasPeerInfo]] 表并自动连入 RAS 容错覆盖网！'
    ),
    life='在通信器初始化阶段临时分配并交换，由 `ncclRasAddRanks()` 转交指针给 RAS 线程，RAS 线程消费完毕后释放。',
    m={
        'addr': '该 Rank 所属进程的 RAS 网络监听地址与端口（[[ncclSocketAddress]]），由 `ncclRasCommInit()` 填入随机分配的监听端口，成为 RAS 覆盖网中标识该进程的唯一网络地址。',
        'pid': '该 Rank 所在操作系统的进程号（`pid_t`），便于在诊断报告里精确指明故障进程。',
        'cudaDev': '该 Rank 使用的 CUDA 逻辑设备号（`int`，受 `CUDA_VISIBLE_DEVICES` 影响）。',
        'nvmlDev': '该 Rank 对应的物理 NVML GPU 设备号（`int`，不受 `CUDA_VISIBLE_DEVICES` 屏蔽影响，方便运维直接定位机箱物理卡槽！）。',
        'hostHash': '主机的 64 位哈希指纹（`uint64_t`，取自 [[ncclComm]]，用于跨进程识别哪些进程运行在同一台物理宿主机上）。',
        'pidHash': '进程的 64 位哈希指纹（`uint64_t`，结合 `hostHash` 唯一区分同一宿主机上的不同容器/命名空间进程）。',
    },
)

N[1116] = dict(
    expect='rasNotificationType',
    zh='进程内 RAS 管道通知类型枚举',
    brief='标识常规 NCCL 线程通过进程内 POSIX 管道 `rasNotificationPipe` 发往后台 RAS 线程的两种控制命令：新增 Rank 或优雅终止。',
    what='后台 `NCCL RAS` 线程主循环阻塞在 `poll(rasPfds)` 上，其中第一个监听 fd 就是 `rasNotificationPipe[0]`。常规线程只需往管道写一个极小的 [[rasNotification]]（保证不超过 `PIPE_BUF` 原子写入），就能立刻唤醒 RAS 线程处理事件，无需复杂的锁轮询！',
    life='填充在 [[rasNotification.type]] 中通过管道传递。',
    m={
        'RAS_ADD_RANKS': '值为 `0`，通知 RAS 线程把随消息附带的 `addRanks.ranks` 数组合并进全局 [[rasPeerInfo]] 节点表并触发网络更新。',
        'RAS_TERMINATE': '值为 `1`，在进程退出（`atexit(rasTerminate)`）或最后一个通信器销毁时通知 RAS 线程退出事件循环并释放所有资源。',
    },
)

N[1117] = dict(
    expect='rasNotification',
    zh='进程内管道通知消息体',
    brief='常规 NCCL 线程经 `rasNotificationPipe` 原子写入给后台 RAS 线程的轻量控制消息（编译期 `static_assert` 保证大小不超过 `PIPE_BUF`）。',
    what='用 POSIX 无名管道把多线程并发的 `ncclRasAddRanks()` / `rasTerminate()` 调用安全串行化为单线程事件驱动模型，避免 RAS 内部数据结构与业务线程发生锁竞争。',
    life='在 `ncclRasAddRanks()` 或 `rasTerminate()` 栈上构造并经 `rasLocalNotify()` 写入管道，由 RAS 线程 `rasLocalHandle()` 读出消费。',
    m={
        'type': '通知命令类型（[[rasNotificationType]]：`RAS_ADD_RANKS` 或 `RAS_TERMINATE`）。',
        'addRanks': '当 `type == RAS_ADD_RANKS` 时有效的参数子结构，携带新发现的 Rank 名片数组。',
        'addRanks.ranks': '指向堆分配的 [[rasRankInit]] 数组指针，所有权随消息移交给 RAS 线程负责消费后释放。',
        'addRanks.nranks': '`addRanks.ranks` 数组中包含的 Rank 个数（`int`）。',
    },
)


# ==============================================================================
# 第二部分：节点档案、容错双向环与连接/Socket 状态机（src/ras/ras_internal.h，6 个类型）
# ==============================================================================

N[1129] = dict(
    expect='rasPeerInfo',
    zh='RAS 集群进程节点档案',
    key=True,
    brief='全局有序数组 `rasPeers[]` 中的单条记录，代表集群中的一个 NCCL 进程（而非单张卡）：用 64 位位掩码聚合该进程管理的所有 GPU，并在全网所有 RAS 线程间通过哈希保持最终一致！',
    what=(
        '一个进程可能控制 1 张 GPU（常见 1 GPU/进程），也可能单进程多线程控制 8 张 GPU。'
        'RAS 覆盖网以**进程**为拓扑节点（每进程仅 1 条 RAS 线程与 1 个监听端口 `addr`）：'
        '当同一个进程的多个 Rank 加入时，它们的 `cudaDev`/`nvmlDev` 会按位或合并进同一条 `rasPeerInfo` 的 64 位掩码 `cudaDevs`/`nvmlDevs` 中！\n\n'
        '全集群所有 RAS 线程按 `addr` 排序维护一份一模一样的 `rasPeers[]`，并算出整体校验哈希 `rasPeersHash`；'
        '每次心跳顺便交换 `peersHash`，一旦发现对端哈希不一致就立刻触发 `RAS_MSG_PEERSUPDATE` 同步最新集群视图！'
    ),
    life='由 `peers.cc` 在全局 `rasPeers[]` 数组中动态维护，并随 `RAS_MSG_PEERSUPDATE` 在集群节点间广播同步。',
    m={
        'addr': '该 NCCL 进程的 RAS 监听网络地址与端口（[[ncclSocketAddress]]），是 `rasPeers[]` 排序与全局去重的主键。',
        'pid': '该 NCCL 进程的操作系统 PID（`pid_t`）。',
        'cudaDevs': '64 位无符号位掩码（`uint64_t`），第 `k` 位为 1 表示该进程使用了 CUDA 逻辑设备 `k`（单机本地 GPU 不超过 64 张，64 位足够）。',
        'nvmlDevs': '64 位无符号位掩码（`uint64_t`），记录该进程使用的物理 NVML GPU 编号集合（不受 `CUDA_VISIBLE_DEVICES` 影响）。',
        'hostHash': '去除了特定 `commHash` 影响后的宿主机 64 位哈希（`uint64_t`），使不同通信器里的同一台主机具有相同的 `hostHash`。',
        'pidHash': '去除了特定 `commHash` 影响后的进程 64 位哈希（`uint64_t`），实现跨通信器精确识别同一进程。',
    },
)

N[1147] = dict(
    expect='rasLinkConn',
    zh='RAS 骨干环链路连接槽位',
    brief='挂在 [[rasLink.conns]] 链表上的单个成员项，把逻辑拓扑方向上的一个目标邻居（`peerIdx`）绑定到对应的 [[rasConnection]]，区分主连接、绕行备用连接（Fallback）与外部请求连接！',
    what=(
        '在一个 1D 双向环形 RAS 网络中，正常情况下 `rasNextLink.conns` 里只有 1 个首节点（指向环上的下一个存活邻居 `peerIdx`）。'
        '一旦主邻居心跳超过 5 秒告警（`RAS_KEEPALIVE_TIMEOUT_WARN`）或建连迟缓，RAS 就会在链表后面自动追加**跳过故障节点的绕行备用连接（Fallback）**，'
        '保证即使有机器宕机或网络抖动，诊断命令依然能无缝绕过死点送达全集群！'
    ),
    life='由 `rasnet.cc` 根据 `rasPeers[]` 拓扑变化和连接超时状态动态增删。',
    m={
        'next': '单链表指针（[[rasLinkConn]]*），链表按优先级排列：首个元素为主连接，后续依次为绕行备用连接，未知邻居（`peerIdx == -1`）排在末尾。',
        'peerIdx': '目标对端在全局 `rasPeers[]` 中的下标（`int`）；若是对端先连过来但本地尚未收到 `PEERSUPDATE`，则暂时为 `-1` 待后续更新补全。',
        'conn': '指向底层逻辑连接对象 [[rasConnection]] 的指针；当约定由对端主动发起连接且尚未到达时，可暂时为 `nullptr` 作为占位符。',
        'external': '布尔标志（`bool`）：`true` 表示该条目仅因对端心跳 `keepAlive.linkMask` 要求（通常是故障恢复绕行期间）而被保留，即使本地主连接正常也会继续维持以防对端心跳超时。',
    },
)

N[1148] = dict(
    expect='rasLink',
    zh='RAS 骨干网单向逻辑链路',
    brief='代表 RAS 双向环形覆盖网的一条持久化方向链路（全局共两条：`rasNextLink` 方向 `+1` 与 `rasPrevLink` 方向 `-1`），贯穿 RAS 线程整个生命周期！',
    what=(
        '为什么把“链路（`rasLink`）”和“连接（[[rasConnection]]）”拆成两层？'
        '因为随着节点上下线或故障重连，具体连向哪个 IP/端口的 `rasConnection` 会频繁更替，但“沿着环顺时针（`direction = 1`）发给下一跳”和“逆时针（`direction = -1`）发给上一跳”这两条逻辑骨干方向始终不变！'
        '广播节点更新或发起集体诊断时，直接沿 `rasNextLink` 和 `rasPrevLink` 转发即可。'
    ),
    life='作为全局静态对象 `rasNextLink` / `rasPrevLink` 伴随 RAS 线程整个生命周期。',
    m={
        'direction': '拓扑方向标识（`int`：`+1` 表示顺时针下一跳 `rasNextLink`，`-1` 表示逆时针上一跳 `rasPrevLink`）。',
        'conns': '按优先级排序的 [[rasLinkConn]] 链表头：首项为当前主连接，其余为故障绕行备用连接或外部维护连接。',
        'lastUpdatePeersTime': '上次更新 `rasPeers` 时的纳秒时间戳（`int64_t`），用于检测“按规则应由对端发起连接但对端迟迟未连入”的超时兜底。',
    },
)

N[1149] = dict(
    expect='rasConnection',
    zh='RAS 对端持久化逻辑连接',
    key=True,
    brief='挂在全局双向链表 `rasConnsHead/Tail` 中，代表与某个特定对端地址 `addr` 的持久化逻辑连接——寿命长于易失的底层 [[rasSocket]]，负责断线自动重连、消息队列、哈希同步与延迟统计！',
    what=(
        '底层 TCP Socket 可能因为网络瞬断、对端重启或 20 秒无进展（`RAS_STUCK_TIMEOUT`）而被关闭重建；'
        '但如果每次断线都丢弃发送队列和重试计时，容错状态就会彻底乱套！\n\n'
        '因此 NCCL 设计了三层解耦：**[[rasLink]]（拓扑方向）→ `rasConnection`（逻辑对端与持久状态）→ [[rasSocket]]（单次 TCP 会话）**：\n'
        '1. **跨 Socket 存活**：Socket 断了只需把 `sock` 置空并重连新 Socket，`sendQ` 里没发完的协议消息、60 秒死节点判定计时器（`startRetryTime`，按 [[env:NCCL_RAS_TIMEOUT_FACTOR]] 缩放）全部完整保留！\n'
        '2. **最小化冗余同步**：分别缓存 `lastSent*Hash` 与 `lastRecv*Hash`，只在本地节点表或死节点表真正变化且对端还没同步到时才发送全量 `PEERSUPDATE`；\n'
        '3. **全网链路健康探针**：顺手统计每条心跳从对端发出到本端收到的 `travelTimeMin/Max/Sum/Count`，供 `RAS_COLL_CONNS` 汇报全集群网络延迟与跨机时钟偏移！'
    ),
    life='由 `rasConnCreate()` 创建并挂入 `rasConnsHead/Tail`，在拓扑重构空闲超时（60 秒）或对端确认死亡后断开销毁。',
    sections={
        'next': '链表链接与底层 Socket 绑定',
        'lastSentPeersHash': '节点表与死节点表哈希同步缓存',
        'sendQ': '发送队列与断线重连/延迟超时控制',
        'travelTimeMin': '心跳单向传输耗时统计',
    },
    m={
        'next': '双向链表后继指针（[[rasConnection]]*），串入 `rasConnsHead/Tail`。',
        'prev': '双向链表前驱指针（[[rasConnection]]*）。',
        'addr': '远端 RAS 进程的网络地址与端口（[[ncclSocketAddress]]），是 `rasConnFind()` 查找的唯一键。',
        'sock': '指向当前活跃底层 [[rasSocket]] 的指针（断线等待重连期间为 `nullptr`；重连切换时旧 Socket 在终止前仍可能反向指回本连接）。',
        'lastSentPeersHash': '本端上次通过该连接发送完整 `RAS_MSG_PEERSUPDATE` 时本地的 `rasPeersHash`（`uint64_t`），避免重复发送同一份节点表。',
        'lastRecvPeersHash': '最近一次从对端（经 `CONNINIT` / `KEEPALIVE` / `PEERSUPDATE`）获知的对端 `rasPeersHash`（`uint64_t`）。',
        'lastSentDeadPeersHash': '本端上次向该连接发送完整节点更新时本地的死节点表哈希 `rasDeadPeersHash`（`uint64_t`）。',
        'lastRecvDeadPeersHash': '最近一次从对端获知的死节点表哈希（`uint64_t`）。',
        'sendQ': '待发送协议消息侵入式队列（[[ncclIntruQueue]]，节点类型为 [[rasMsgMeta]]），支持普通尾插与高优握手消息头插。',
        'startRetryTime': '连接建立或故障恢复计时起点（纳秒时间戳，`0` 表示当前健康无重试）；累计达到 `RAS_PEER_DEAD_TIMEOUT`（默认 60 秒）时将宣告该对端死亡并全网广播 `RAS_BC_DEADPEER`！',
        'lastRetryTime': '上次尝试重新发起 TCP 连接的纳秒时间戳（`int64_t`），用于按 `RAS_CONNECT_RETRY`（默认 1 秒）节流重连频率。',
        'experiencingDelays': '布尔标志（`bool`）：当连接触发 5 秒心跳或建连警告超时后置为 `true`，表示已打印告警并拉起了绕行备用连接（Fallback）。',
        'linkFlag': '遍历防重标记（`bool`）：因为同一条 `rasConnection` 在小规模集群（如 2 节点）中可能同时属于 `rasNextLink` 和 `rasPrevLink`，遍历多链路时用此标志避免重复发包。',
        'travelTimeMin': '统计到的心跳单向传输耗时最小值（纳秒，`int64_t`；若节点间 NTP 时钟有偏差可能出现负值并被 `RAS_COLL_CONNS` 专门汇报！）。',
        'travelTimeMax': '统计到的心跳单向传输耗时最大值（纳秒）。',
        'travelTimeSum': '累计心跳单向传输耗时总和（纳秒），除以 `travelTimeCount` 即得平均耗时。',
        'travelTimeCount': '已采样的心跳单向传输次数（`int64_t`）。',
    },
)

N[1150] = dict(
    expect='rasSocketStatus',
    zh='RAS 底层 Socket 生命周期状态枚举',
    brief='描述单条 [[rasSocket]] 从非阻塞发起建连、版本与哈希握手、就绪收发到终止回收的 5 阶段状态机。',
    what='RAS 线程是单线程 `poll()` 事件循环，所有 TCP 建连与收发都是非阻塞异步推进的，靠 `rasSocketStatus` 驱动每条 Socket 在 `rasSockEventLoop()` 中精准执行对应阶段逻辑。',
    life='保存在 [[rasSocket.status]] 中，在建连、握手、收发和出错清理过程中顺序流转。',
    m={
        'RAS_SOCK_CLOSED': '值为 `0`，初始或已关闭状态，等待从链表移除并释放。',
        'RAS_SOCK_CONNECTING': '值为 `1`，主动建连或被动 `accept` 后正在完成非阻塞 TCP 握手（`ncclSocketConnect` / `ncclSocketAccept`）。',
        'RAS_SOCK_HANDSHAKE': '值为 `2`，TCP 已通，正在交换首条 `RAS_MSG_CONNINIT` 与 `RAS_MSG_CONNINITACK` 校验 NCCL 版本号并绑定到对应 [[rasConnection]]。',
        'RAS_SOCK_READY': '值为 `3`，握手成功进入正常全双工收发状态，可自由传输心跳、节点更新与集体诊断消息。',
        'RAS_SOCK_TERMINATING': '值为 `4`，已决定关闭（如收到 NACK 或出错），正在排空或清理待发队列及 `pollfd` 槽位。',
    },
)

N[1151] = dict(
    expect='rasSocket',
    zh='RAS 底层非阻塞 TCP Socket 会话',
    brief='挂在全局 `rasSocketsHead/Tail` 中的单个 TCP 连接实例，封装第 13 章 [[ncclSocket]]、事件循环 `pollfd` 下标、收发心跳时间戳以及非阻塞增量收包状态！',
    what=(
        '由于非阻塞 TCP 一次 `recv()` 可能只读到半条协议帧，`rasSocket` 维护了完整的增量接收状态机：\n'
        '1. 先收满前 4 字节（消息长度 `recvLength`），按长度动态分配 `recvMsg`；\n'
        '2. 持续累加 `recvOffset` 直到收满 `4 + recvLength` 字节，再把完整 [[rasMsg]] 交给 `rasMsgHandle()` 分发；\n'
        '3. 同步记录 `createTime`、`lastSendTime`、`lastRecvTime` 供 `rasSocksHandleTimeouts()` 精准触发 1 秒心跳保活、5 秒延迟告警、20 秒卡死断开与 60 秒空闲回收！'
    ),
    life='在主动建连或 `rasNetAcceptNewSocket()` 时创建并加入 `rasPfds`，在 `rasSocketTerminate()` 中关闭并移除。',
    m={
        'next': '双向链表后继指针（[[rasSocket]]*），串入 `rasSocketsHead/Tail`。',
        'prev': '双向链表前驱指针（[[rasSocket]]*）。',
        'sock': '内嵌的 NCCL 通用非阻塞 Socket 对象（[[ncclSocket]]，复用第 13 章网络工具层）。',
        'status': '当前 Socket 状态机阶段（[[rasSocketStatus]]）。',
        'pfd': '本 Socket 在全局 `rasPfds[]` `pollfd` 数组中的槽位下标（`int`），用于动态开关 `POLLIN` / `POLLOUT` 监听事件。',
        'conn': '指回所属逻辑连接 [[rasConnection]] 的指针（被动 `accept` 刚建立、尚未收到 `RAS_MSG_CONNINIT` 时暂为 `nullptr`）。',
        'createTime': '本 Socket 创建时的纳秒时间戳（`int64_t`），用于建连超时判定。',
        'lastSendTime': '最近一次成功发出字节的纳秒时间戳（`int64_t`），超过 1 秒无发送则触发 `KEEPALIVE` 心跳。',
        'lastRecvTime': '最近一次成功收到字节的纳秒时间戳（`int64_t`），超过 5 秒无回音触发告警与绕行，超过 20 秒则判定卡死断开重连。',
        'recvOffset': '当前正在接收消息的已收字节偏移（`int`，前 4 字节对应消息长度头部，之后对应 `recvMsg` 载荷）。',
        'recvLength': '从消息前 4 字节解码出的当前待收载荷总长度（`int`，不含 4 字节长度头本身）。',
        'recvMsg': '当前正在拼装的协议消息缓冲指针（[[rasMsg]]*），收齐后移交给 `rasMsgHandle()` 处理并置空。',
    },
)


# ==============================================================================
# 第三部分：RAS 协议消息帧与发送队列元信息（src/ras/ras_internal.h，5 个类型）
# ==============================================================================

N[1120] = dict(
    expect='rasMsgType',
    zh='RAS 节点间网络协议消息类型枚举',
    brief='定义 RAS 覆盖网节点之间通过 TCP 交换的 6 种核心消息类型：建连握手（Init/Ack）、心跳保活、节点表更新与分布式集体诊断请求/响应。',
    what='每条 [[rasMsg]] 在线传输前都会先写 4 字节长度头，紧跟由 `rasMsgType` 决定的变长结构体载荷（主机字节序）。',
    life='存储在 [[rasMsg.type]] 字段中，驱动 `rasMsgHandle()` 的顶层分发 `switch`。',
    m={
        'RAS_MSG_CONNINIT': '值为 `1`，主动建连方发出的首条握手消息，携带 NCCL 版本号、己方监听地址与双哈希。',
        'RAS_MSG_CONNINITACK': '值为 `2`，被动接收方对 `CONNINIT` 的握手应答（若版本不匹配等则返回 `nack != 0`）。',
        'RAS_MSG_KEEPALIVE': '值为 `3`，每秒一次的链路心跳消息，顺带交换 `peersHash`、`deadPeersHash`、`linkMask` 和墙钟时间戳。',
        'RAS_MSG_PEERSUPDATE': '值为 `4`，全量同步存活进程表 [[rasPeerInfo]] 与死亡节点地址列表 `deadPeers`。',
        'RAS_MSG_COLLREQ': '值为 `5`，沿骨干环广播的分布式集体操作请求（死节点通告、连接统计或通信器卡死采集）。',
        'RAS_MSG_COLLRESP': '值为 `6`，下游节点向父节点回传的分布式集体聚合响应载荷。',
    },
)

N[1121] = dict(
    expect='rasCollectiveType',
    zh='RAS 分布式集体操作类型枚举',
    brief='定义经 `RAS_MSG_COLLREQ` 在全集群传播的操作种类：以 `1000` 为分界线，1000 以下为无需回包的单向广播（如宣告死节点），1000 以上为需汇总响应的诊断集合查询！',
    what=(
        '源码用 `type >= RAS_COLL_CONNS`（即 1000 分界线）干净区分了两类传播模型：\n'
        '- **单向泛洪广播**（`RAS_BC_DEADPEER`）：某节点确认邻居彻底失联 60 秒后全网广播，收到者直接标记该节点死亡并继续转发，无需创建 [[rasCollective]] 等待回包；\n'
        '- **全网汇聚诊断**（`RAS_COLL_CONNS` / `RAS_COLL_COMMS`）：每个参与节点都要创建 [[rasCollective]]，先本地采集、再转发给下游、收齐所有下游响应合并后再回传给上游父节点！'
    ),
    life='填写在 [[rasCollRequest.type]] 与 [[rasCollective.type]] 中。',
    m={
        'RAS_MSG_NONE': '值为 `0`，空/无效占位值。',
        'RAS_BC_DEADPEER': '值为 `1`（广播类），全网通告某个进程地址已确认死亡失联，通知所有节点将其移入死节点集合并停止无谓重连。',
        'RAS_COLL_CONNS': '值为 `1001`（汇总类），全集群采集所有 RAS 连接的心跳延迟统计与负时钟偏差异常（产出 [[rasCollConns]]）。',
        'RAS_COLL_COMMS': '值为 `1002`（汇总类），全集群采集所有活跃 [[ncclComm]] 的集合计数、初始化/异步错误/中止状态及失联 Rank（产出 [[rasCollComms]]）。',
    },
)

N[1122] = dict(
    expect='rasCommId',
    zh='RAS 全集群通信器唯一标识三元组',
    brief='把 `commHash` 与该通信器 0 号 Rank 的 `hostHash`、`pidHash` 打包成 24 字节联合主键，解决单纯 `commHash` 碰撞风险并用于全网通信器排序与去重归并！',
    what=(
        '单靠 64 位 `commHash` 在大规模长期集群里仍有极小概率撞车，因此 RAS 额外拼上了 0 号 Rank（`comm->peerInfo[0]`）的宿主机哈希与进程哈希构成三元组 `rasCommId`。'
        '在 `RAS_COLL_COMMS` 跨节点归并响应时，不同机器上报的同一通信器切片全靠 `rasCommIdCompare()` 按这 3 个字段精确合并成同一个 [[rasCollComms::comm]]！'
    ),
    life='内嵌在 [[rasCollRequest.comms.skipMissingRanksComms]] 与 [[rasCollComms::comm.commId]] 中。',
    m={
        'commHash': '通信器自身的 64 位哈希值（取自 [[ncclComm.commHash]]）。',
        'hostHash': '该通信器 0 号 Rank 所在宿主机的 64 位哈希指纹。',
        'pidHash': '该通信器 0 号 Rank 所在进程的 64 位哈希指纹。',
    },
)

N[1130] = dict(
    expect='rasMsg',
    zh='RAS 统一变长协议消息帧',
    key=True,
    brief='RAS 网络传输与客户端发送队列共用的核心协议消息结构（变长联合体）：覆盖建连握手、保活心跳、节点列表同步、客户端输出数据块以及分布式集体请求/响应全部载荷！',
    what=(
        '线上每条 RAS 消息都遵循“4 字节消息长度 + `rasMsg` 变长载荷”的简洁二进制格式（采用主机字节序，默认集群节点同架构）：\n'
        '- **建连期**：主动端发 `connInit`（含 `ncclVersion`、监听地址、节点哈希），被动端回 `connInitAck`；\n'
        '- **常驻期**：每 1 秒空载发 `keepAlive`（带 `linkMask`、墙钟 `realTime` 与双哈希），一旦发现双哈希不等即发 `peersUpdate` 全量同步；\n'
        '- **诊断期**：节点间传递 `collReq`（[[rasCollRequest]]）与 `collResp`（[[rasCollResponse]]），而面向 `ncclras` 客户端则用 `clientInit` / `clientDump`！'
    ),
    life='由 `rasMsgAlloc()` 按实际变长字节数分配，发送时包装进 [[rasMsgMeta.msg]]，接收时由 [[rasSocket.recvMsg]] 拼装后交给 `rasMsgHandle()` 消费并 `rasMsgFree()` 释放。',
    sections={
        'type': '消息类型头',
        'connInit': '建连握手与应答（connInit / connInitAck）',
        'keepAlive': '周期心跳与时钟探测（keepAlive）',
        'peersUpdate': '存活/死亡节点表同步（peersUpdate）',
        'clientInit': '外部客户端输出载荷（clientInit / clientDump）',
        'collReq': '分布式集体请求与响应（collReq / collResp）',
    },
    m={
        'type': '协议消息类型（[[rasMsgType]]），决定下方联合体哪个分支有效。',
        'connInit': '主动建连方发送的首条握手子结构（`RAS_MSG_CONNINIT`）。',
        'connInit.ncclVersion': '发送端的 NCCL 版本整数编码（`int`），接收端用于校验版本兼容性，不匹配则返回 `nack`。',
        'connInit.listeningAddr': '发送端自己的 RAS 监听地址（[[ncclSocketAddress]]），被动接收端据此定位或创建对应的 [[rasConnection]]！',
        'connInit.peersHash': '发送端当前存活节点表 `rasPeers[]` 的 64 位哈希。',
        'connInit.deadPeersHash': '发送端当前死亡节点表 `rasDeadPeers[]` 的 64 位哈希。',
        'connInitAck': '被动接收方回复的握手应答子结构（`RAS_MSG_CONNINITACK`）。',
        'connInitAck.nack': '拒绝标志（`int`）：非 `0` 表示拒绝建连（如版本不兼容或重复连接），主动端收到后应停止无休止重连。',
        'keepAlive': '心跳保活子结构（`RAS_MSG_KEEPALIVE`），既检活又顺带同步双哈希与链路拓扑角色。',
        'keepAlive.peersHash': '发送端当前存活节点表哈希，接收端比对不一致时立即触发 `PEERSUPDATE`。',
        'keepAlive.deadPeersHash': '发送端当前死亡节点表哈希。',
        'keepAlive.linkMask': '位掩码（`int`：bit 0 代表对端应将其纳入 `nextLink`，bit 1 代表纳入 `prevLink`），用于指导对端维护绕行备用连接（`external`）。',
        'keepAlive.realTime': '发送端发出心跳瞬间的墙钟时间（`struct timespec`），接收端与之求差统计单向网络耗时（仅作诊断统计，不依赖跨机时钟同步做关键逻辑）。',
        'keepAlive.nack': '异常心跳应答标志（`int`）：非 `0` 表示本消息是对一条非预期心跳的拒绝回复（例如本端已不再把该连接作为活跃链路）。',
        'peersUpdate': '节点表全量同步子结构（`RAS_MSG_PEERSUPDATE`），后接变长存活数组与死亡数组。',
        'peersUpdate.peersHash': '本次发送的存活节点表整体哈希值。',
        'peersUpdate.deadPeersHash': '本次发送的死亡节点表整体哈希值。',
        'peersUpdate.nPeers': '紧跟在 `peers[]` 中的存活进程条目数量（`int`）。',
        'peersUpdate.nDeadPeers': '紧跟在 `peers[nPeers]` 之后的死亡进程地址（`union ncclSocketAddress[]`）数量（`int`）。',
        'peersUpdate.peers': '零长变长数组（[[rasPeerInfo]]`[0]`），携带全部存活进程档案（其后紧接 `nDeadPeers` 个死亡地址）。',
        'clientInit': '面向外部诊断客户端的协议版本初始化子结构。',
        'clientInit.protocol': '服务端与客户端协商的 RAS 客户端协议版本号（`int`，当前为 `NCCL_RAS_CLIENT_PROTOCOL == 2`）。',
        'clientDump': '面向外部客户端分块输出诊断报告的变长数据子结构。',
        'clientDump.nData': '本次输出文本或 JSON 片段的字节数（`int`）。',
        'clientDump.data': '零长变长字符数组（`char[0]`），承载实际发往 `ncclras` 客户端的格式化报告内容。',
        'collReq': '分布式集体操作请求载荷（[[rasCollRequest]]，变长，对应 `RAS_MSG_COLLREQ`）。',
        'collResp': '分布式集体操作响应载荷（[[rasCollResponse]]，变长，对应 `RAS_MSG_COLLRESP`）。',
    },
)

N[1138] = dict(
    expect='rasMsgMeta',
    zh='发送队列消息元数据包装节点',
    brief='挂在 [[rasConnection.sendQ]] 与 [[rasClient.sendQ]] 侵入式队列中的发送任务节点：把变长 [[rasMsg]] 包在末尾，并记录入队时间戳与非阻塞部分发送进度 `offset`！',
    what=(
        '由于非阻塞 TCP `send()` 可能只发出去一半字节（`EAGAIN`），`rasMsgMeta` 用 `offset` 记录已经发了多少字节（包含最前面 4 字节的 `length` 字段本身——利用 `offsetof` 巧用 `length` 字段作为线上 4 字节长度头一起发出去！），'
        '下次 `POLLOUT` 就绪时接着从 `offset` 继续发，直到全部发完才出队释放！'
    ),
    life='由 `rasMsgAlloc()` 在分配 [[rasMsg]] 时向前多留头部空间一并分配（零二次分配！），发完出队后由 `rasMsgFree()` 释放。',
    m={
        'next': '侵入式单链表指针（[[rasMsgMeta]]*），供 [[ncclIntruQueue]] 串联待发送队列。',
        'enqueueTime': '消息入队时刻的纳秒时间戳（`int64_t`），用于判断发送队列是否长时间卡住触发 `RAS_STUCK_TIMEOUT`（20 秒）。',
        'offset': '已成功发送到 Socket 的累计字节数（`int`，计入最先发送的 4 字节 `length` 字段本身）。',
        'length': '紧随其后的 `msg` 有效载荷字节长度（`int`，不含 4 字节 `length` 自身；线上传输时连同本 4 字节字段一并发出）。',
        'msg': '紧接在元数据头之后的变长协议消息体（[[rasMsg]]）。',
    },
)


# ==============================================================================
# 第四部分：分布式集体诊断状态机与响应载荷（src/ras/ras_internal.h & collectives.cc，9 个类型）
# ==============================================================================

N[1115] = dict(
    expect='rasCollHistoryEntry',
    zh='近期集体操作去重历史表项',
    brief='`collectives.cc` 中 64 槽 LRU 数组 `rasCollHistory[]` 的元素，记录近期已完成集体操作的唯一身份 `(rootAddr, rootId)`，彻底杜绝环形多路径网络里的重复广播死循环！',
    what=(
        'RAS 覆盖网是双向环且包含多条故障绕行备用连接（Fallback），同一条 `RAS_MSG_COLLREQ` 必然会沿着顺时针和逆时针两条路先后抵达同一个节点！'
        '节点每次收到请求前，先查正在运行的 `rasCollectivesHead` 和这份 64 槽 LRU 历史表 `rasCollHistory[]`：'
        '如果 `(rootAddr, rootId)` 已经见过，说明这是一条重复到达的泛洪副本，立刻回个空包或直接丢弃，把泛洪网络天然剪枝成一棵无环生成树！'
    ),
    life='保存在 `collectives.cc` 静态数组 `rasCollHistory[64]` 中，按 LRU 策略滚动淘汰。',
    m={
        'rootAddr': '发起该次集体操作的根 RAS 进程网络地址（[[ncclSocketAddress]]）。',
        'rootId': '根进程单调递增分配的 64 位集体操作序号（`uint64_t`），与 `rootAddr` 共同构成全集群唯一 ID。',
    },
)

N[1123] = dict(
    expect='rasCollRequest',
    zh='分布式集体诊断请求载荷',
    brief='内嵌在 [[rasMsg.collReq]] 中的集体请求消息体，携带全局唯一标识 `(rootAddr, rootId)`、超时预算以及按 `type` 区分的具体参数（死节点地址或免报失联列表）。',
    what=(
        '当根 RAS 节点响应客户端命令或宣告死节点时，构造一个 `rasCollRequest` 沿骨干环广播：\n'
        '- `RAS_BC_DEADPEER`：携带失联进程的 `deadPeer.addr`；\n'
        '- `RAS_COLL_CONNS`：空参数结构体，请求全网汇总连接延迟；\n'
        '- `RAS_COLL_COMMS`：携带可选的 `comms.skipMissingRanksComms[]` 列表（若某通信器在本机已经拥有足够多的存活代表，就无需每个节点重复上报同一批缺失 Rank 详情，大幅节省报文体积！）。'
    ),
    life='由 `rasCollReqInit()` 分配 `rootAddr`/`rootId`，装入 `RAS_MSG_COLLREQ` 沿 RAS 环逐跳转发。',
    m={
        'rootAddr': '发起本次集体操作的根节点 RAS 地址（[[ncclSocketAddress]]）。',
        'rootId': '根节点生成的单调递增 64 位操作 ID（`uint64_t`）。',
        'timeout': '本次集体操作允许的单腿等待超时时长（纳秒，`int64_t`，默认 5 秒 × [[env:NCCL_RAS_TIMEOUT_FACTOR]]，可由客户端覆盖）。',
        'type': '集体操作类型（[[rasCollectiveType]]：`DEADPEER` / `CONNS` / `COMMS`）。',
        'deadPeer': '当 `type == RAS_BC_DEADPEER` 时有效的子结构。',
        'deadPeer.addr': '被宣告死亡失联的进程 RAS 地址（[[ncclSocketAddress]]）。',
        'conns': '当 `type == RAS_COLL_CONNS` 时有效的空参数子结构（无需附加过滤条件）。',
        'comms': '当 `type == RAS_COLL_COMMS` 时有效的子结构，用于压缩跨机失联 Rank 上报体积。',
        'comms.nSkipMissingRanksComms': '`skipMissingRanksComms[]` 数组中通信器 ID 的个数（`int`）。',
        'comms.skipMissingRanksComms': '已按 [[rasCommId]] 排序的零长变长数组：列出请求方已知无需重复上报 [[rasCollCommsMissingRank]] 的通信器集合。',
    },
)

N[1128] = dict(
    expect='rasCollResponse',
    zh='分布式集体诊断聚合响应载荷',
    brief='内嵌在 [[rasMsg.collResp]] 中的下游回传包：不仅带回子树聚合好的诊断数据 `data`，还附带参与本次汇总的所有存活节点地址列表 `peers[]` 与超时分支计数 `nLegTimeouts`！',
    what=(
        '沿着请求建好的临时生成树原路回传时，每个节点把自己的本地数据与所有下游子节点发来的 `rasCollResponse` 合并成一个新包向上发：\n'
        '- `peers[]` 记录“这份数据涵盖了哪些进程”（合并后交给根节点的 `client_support.cc` 就能与全局 `rasPeers[]` 比对，一眼看出哪些进程没回音！）；\n'
        '- 紧接在 `peers[nPeers]` 之后（8 字节对齐处）就是具体诊断数据块 `data[nData]`（[[rasCollConns]] 或 [[rasCollComms]]）！'
    ),
    life='由 `rasConnSendCollResp()` 在节点收齐全部下游响应（或超时）后构造发往父连接 `fromConn`。',
    m={
        'rootAddr': '对应原始请求的根节点地址（[[ncclSocketAddress]]），用于上游精准匹配正在进行的 [[rasCollective]]。',
        'rootId': '对应原始请求的 64 位操作 ID（`uint64_t`）。',
        'nLegTimeouts': '该子树内累计发生的下游分支超时次数（`int`）；若大于 `0`，表明返回的数据可能不完整（有节点失联或网络极慢），最终诊断报告会醒目提示！',
        'nPeers': '紧随其后的 `peers[]` 数组中包含的已响应进程数（`int`）。',
        'nData': '紧接在 `peers[]` 对齐之后的诊断载荷 `data` 字节数（`int`）。',
        'peers': '零长变长数组（[[ncclSocketAddress]]`[0]`），列出贡献了本响应数据的所有进程地址（其后 8 字节对齐处即为 `char data[nData]`）。',
    },
)

N[1139] = dict(
    expect='rasCollective',
    zh='进行中的分布式集体操作跟踪状态机',
    key=True,
    brief='每个参与 `RAS_COLL_CONNS` / `RAS_COLL_COMMS` 的 RAS 线程都会在全局 `rasCollectivesHead/Tail` 中创建一个 `rasCollective`，管理转发分支、聚合下游响应与双级超时兜底！',
    what=(
        '在复杂的分布式集群里，怎么保证一次全局诊断既不漏掉任何活节点，又不会因为某台机器死机而把诊断工具永远卡死？`rasCollective` 管住了全过程：\n'
        '1. **建树转发**：记录请求来源父连接 `fromConn`（根节点自身为 `nullptr`），把转发出去的下游连接记在 `fwdConns[0..nFwdSent-1]`，每收到一条下游回包就把对应槽位置 `nullptr` 且 `nFwdRecv++`；\n'
        '2. **逐级归并**：不断将下游回传的 `peers[]` 与 `data`（经 `rasCollConnsMerge` 或 `rasCollCommsMerge`）并入本结构；\n'
        '3. **智能两级超时**：单条下游分支等 5 秒且检测到链路卡顿即放弃该腿（`nLegTimeouts++`），整次操作最多等 `timeout + RAS_COLLECTIVE_EXTRA_TIMEOUT`（默认 10 秒）强制收网，保证客户端永远在有限时间内拿到诊断报告！'
    ),
    life='收到新集体请求时由 `getNewCollEntry()` 分配并挂入 `rasCollectivesHead/Tail`（根节点同时挂在 [[rasClient.coll]] 上），回传或交付客户端完毕后记入 [[rasCollHistoryEntry]] 并释放。',
    sections={
        'next': '链表链接与集体标识',
        'timeout': '双级超时控制与转发分支跟踪',
        'nLegTimeouts': '子树聚合结果缓存',
    },
    m={
        'next': '双向链表后继指针（[[rasCollective]]*），串入 `rasCollectivesHead/Tail`。',
        'prev': '双向链表前驱指针（[[rasCollective]]*）。',
        'rootAddr': '发起本次集体操作的根节点 RAS 地址（[[ncclSocketAddress]]）。',
        'rootId': '根节点生成的 64 位操作 ID（`uint64_t`）。',
        'type': '集体操作类型（[[rasCollectiveType]]：`RAS_COLL_CONNS` 或 `RAS_COLL_COMMS`）。',
        'timeout': '单分支等待超时预算（纳秒，`int64_t`）。',
        'timeoutWarned': '布尔标志（`bool`），标记是否已针对本次操作打印过超时告警日志，避免重复刷屏。',
        'startTime': '本节点创建该集体状态的纳秒时间戳（`int64_t`），作为计算超时的基准起点。',
        'fromConn': '发来该请求的父连接指针（[[rasConnection]]*）；若本节点就是发起请求的根节点则为 `nullptr`。',
        'fwdConns': '动态指针数组（[[rasConnection]]`**`），保存已转发请求的下游连接列表；某下游回包后将其槽位清零，便于超时排查谁没回音。',
        'nFwdSent': '本节点向多少条下游连接转发了该请求（`int`）。',
        'nFwdRecv': '已收到回包（或已判定单腿超时）的下游连接数量（`int`）；当 `nFwdRecv == nFwdSent` 时说明子树汇总完毕！',
        'nLegTimeouts': '累计的下游超时分支总数（含本节点与所有下游上报，`int`）。',
        'peers': '已汇集到的所有参与进程地址数组（[[ncclSocketAddress]]*，无序，供 `comm::rank.peerIdx` 索引）。',
        'nPeers': '`peers[]` 数组当前包含的进程数量（`int`）。',
        'data': '已归并的诊断结果缓冲区指针（`char*`，按 `type` 解释为 [[rasCollConns]] 或 [[rasCollComms]]）。',
        'nData': '`data` 缓冲区当前的有效字节长度（`int`）。',
    },
)

N[1140] = dict(
    expect='rasCollConns',
    zh='全集群 RAS 连接健康与延迟聚合载荷',
    brief='`RAS_COLL_CONNS` 集体诊断的响应数据体：统计全集群所有 RAS 连接的心跳单向耗时极值与均值，并收集因跨机时钟偏差出现的负延迟异常样本！',
    what=(
        '当运维执行 `ncclras` 诊断时，RAS 客户端第一步就会发一轮 `RAS_COLL_CONNS`：'
        '各节点汇总自己名下所有 [[rasConnection]] 的 `travelTimeMin/Max/Sum/Count`，层层向上取最小/最大/求和并合并 `negativeMins[]` 异常列表；'
        '客户端拿到后不仅能看到全网控制面通信是否通畅（延迟几百微秒还是几秒卡顿），还能顺带抓出哪两台服务器之间 NTP 时钟漂移严重！'
    ),
    life='序列化存放在 [[rasCollective.data]] 与 [[rasCollResponse]] 尾部载荷区中，由 `rasCollConnsInit()` / `rasCollConnsMerge()` 构建归并。',
    m={
        'travelTimeMin': '全集群所有已统计 RAS 连接的心跳单向耗时最小值（纳秒，`int64_t`）。',
        'travelTimeMax': '全集群心跳单向耗时最大值（纳秒，`int64_t`）。',
        'travelTimeSum': '全集群心跳单向耗时总和（纳秒，`int64_t`）。',
        'travelTimeCount': '全集群心跳采样总次数（`int64_t`），`travelTimeSum / travelTimeCount` 即全局平均延迟。',
        'nConns': '参与本次统计的活跃 RAS 连接总数（`int`）。',
        'nNegativeMins': '尾部 `negativeMins[]` 数组中记录的负延迟连接样本数量（`int`）。',
        'negativeMins': '零长变长数组（[[rasCollConns::negativeMin]]`[0]`），记录观测到负最小传输时间（跨机墙钟不同步导致）的具体源/目的连接对。',
    },
)

N[1141] = dict(
    expect='rasCollConns::negativeMin',
    zh='跨机负延迟（时钟偏差）样本记录',
    brief='[[rasCollConns.negativeMins]] 数组中的单条异常记录，标出观测到负心跳单向耗时（接收端墙钟落后于发送端墙钟）的源进程与目的进程。',
    what='因为心跳耗时是拿接收端 `clock_gettime(CLOCK_REALTIME)` 减去发送端装在 `keepAlive.realTime` 里的墙钟时间，若两台宿主机时钟没同步好就会算出负数。RAS 单独把这些负样本挑出来汇报，帮助运维排查集群时钟漂移。',
    life='内嵌在 [[rasCollConns]] 变长数组尾部。',
    m={
        'source': '发送心跳的源进程 RAS 地址（[[ncclSocketAddress]]）。',
        'dest': '收到心跳并观测到负耗时的目的进程 RAS 地址（[[ncclSocketAddress]]）。',
        'travelTimeMin': '观测到的最负单向耗时值（纳秒，`int64_t`，负数绝对值反映了两台机器时钟偏差下界）。',
    },
)

N[1142] = dict(
    expect='rasCollComms',
    zh='全集群通信器状态聚合快照根节点',
    brief='`RAS_COLL_COMMS` 集体诊断的响应数据总容器：按 [[rasCommId]] 排序列出集群中所有活跃通信器的详细运行态与卡死排查快照！',
    what=(
        '这是 RAS 诊断最有含金量的载荷结构：内部包含 `nComms` 个变长 [[rasCollComms::comm]] 记录（因为每个通信器的 `nRanks` 和 `nMissingRanks` 不同，所以无法用定长数组下标访问，需按变长步进或通过 [[rasAuxComm]] 建立指针索引）。'
    ),
    life='存放在 [[rasCollective.data]] 与 [[rasCollResponse]] 载荷区中，由 `rasCollCommsInit()` 采集本地 `ncclComms[]` 并经 `rasCollCommsMerge()` 逐级归并，最终交由 `rasClientRunComms()` 诊断输出！',
    m={
        'nComms': '本聚合快照中包含的不同通信器总数（`int`）。',
        'comms': '零长变长通信器记录起始位置（[[rasCollComms::comm]]`[0]`），按 [[rasCommId]] 严格升序排列以便归并排序。',
    },
)

N[1143] = dict(
    expect='rasCollComms::comm',
    zh='单个通信器的聚合状态切片',
    brief='[[rasCollComms]] 中的单个通信器条目，包含通信器唯一 ID、理论总 Rank 数，以及当前已采集到的存活 [[comm::rank]] 数组与失联补报 [[rasCollCommsMissingRank]] 数组！',
    what=(
        '在一个 64 卡通信器中，如果有 63 张卡存活且响应了 RAS，另外 1 张卡进程崩溃失联：\n'
        '- `commNRanks == 64`；\n'
        '- `nRanks == 63`（每张存活卡都上报了自己的 [[comm::rank]] 状态）；\n'
        '- `nMissingRanks == 1`（由存活邻居从自己的 `ncclComm->peerInfo` 里查出那 1 张失联卡的 IP/GPU 并补报进尾部的 [[rasCollCommsMissingRank]] 数组！）。\n'
        '这样即使故障卡已经彻底宕机连不上，诊断报告依然能精准点名“Rank 17（某主机 GPU 3）失联”！'
    ),
    life='作为变长记录紧凑存放在 [[rasCollComms]] 缓冲区内，由 [[rasAuxComm.comm]] 指向便于分析与排序。',
    m={
        'commId': '该通信器的全集群唯一三元组标识（[[rasCommId]]：`commHash` + 首 Rank `hostHash`/`pidHash`）。',
        'commNRanks': '该通信器创建时的总 Rank 规模（`int`，来自 [[ncclComm.nRanks]]，始终大于等于 `nRanks + nMissingRanks`）。',
        'nRanks': '紧跟在下方 `ranks[]` 中已采集到的存活 Rank 条目数（`int`，注意是本切片包含的条数，不一定是全通信器总规模）。',
        'nMissingRanks': '紧接在 `ranks[nRanks]` 之后的失联补报 [[rasCollCommsMissingRank]] 条目数（`int`）。',
        'ranks': '零长变长数组（[[comm::rank]]`[0]`），按 `commRank` 升序排列（其后紧接同样按 `commRank` 升序排列的 `missingRanks[nMissingRanks]`）。',
    },
)

N[1144] = dict(
    expect='comm::rank',
    zh='单个 Rank 的实时健康与集合进度快照',
    key=True,
    brief='[[rasCollComms::comm.ranks]] 的核心元素，直接从本地 [[ncclComm]] 与 [[ncclProxyState]] 读取每个 Rank 的集合操作计数、初始化进度、异步错误码与销毁/中止标志——这就是 RAS 精准定位卡死元凶的“黑匣子”！',
    what=(
        '看 `src/ras/collectives.cc` 第 676–683 行就知道它与第 2 章 [[ncclComm]]、第 10 章 [[ncclProxyState]] 衔接得多紧密：\n'
        '- **`collOpCounts[]` ← [[ncclComm.seqNumber]]**：拷贝了该 Rank 在所有集合类型（Broadcast / Reduce / AllGather / ReduceScatter / AllReduce 等）上累计发起了多少次操作！如果 63 张卡 AllReduce 跑了 1000 次，唯独 1 张卡停在 999 次，瞬间坐实是这张卡在训练循环里慢了或漏调了集合！\n'
        '- **`status.initState` ← [[ncclComm.initState]]**：看出是不是有卡根本没初始化完；\n'
        '- **`status.asyncError` ← [[ncclComm.asyncResult]] / [[ncclProxyState.asyncResult]]**：先原子读主通信器的异步错误，若无错再查后台 Proxy 线程的异步错误（如 IB QP 超时或网络断开！）；\n'
        '- **`finalizeCalled` / `destroyFlag` / `abortFlag`**：一眼识别是否部分 Rank 提前退出、正在销毁或已触发 [[ncclComm.abortFlag]] 中止！'
    ),
    life='在 `rasCollCommsInit()` 持 `ncclCommsMutex` 锁遍历本进程所有 [[ncclComm]] 时现场快照填充，再经 RAS 环汇聚到根客户端分析。',
    m={
        'commRank': '该卡在本通信器内的 Rank 编号（`int`，取自 [[ncclComm.rank]]）。',
        'peerIdx': '该卡所属进程在本次 [[rasCollective.peers]] 数组中的下标（`int`，注意不是全局 `rasPeers[]` 下标，合并子树时会自动重映射）。',
        'collOpCounts': '长度为 `NCCL_NUM_FUNCTIONS` 的 64 位计数器数组（`uint64_t[]`），直接拷贝自 [[ncclComm.seqNumber]]，记录各类集合通信已提交次数，是排查集合不对齐卡死（Mismatch）的核心依据！',
        'status': '紧凑位域子结构（仅占 2 字节），打包该 Rank 的生命周期状态与错误码。',
        'status.initState': '4 位位域（`ncclResult_t : 4`），快照自 [[ncclComm.initState]]（如 `ncclInProgress` 表示仍在初始化、`ncclSuccess` 表示已就绪）。',
        'status.asyncError': '4 位位域（`ncclResult_t : 4`），原子快照自 [[ncclComm.asyncResult]]；若其为 `ncclSuccess` 则回退检查 [[ncclProxyState.asyncResult]]，捕获网络/内核异步错误。',
        'status.finalizeCalled': '1 位布尔位域（`bool : 1`），快照自 [[ncclComm.finalizeCalled]]，标记用户是否已调用 `ncclCommFinalize()`。',
        'status.destroyFlag': '1 位布尔位域（`bool : 1`），快照自 [[ncclComm.destroyFlag]]，标记通信器是否已进入销毁流程。',
        'status.abortFlag': '1 位布尔位域（`bool : 1`），原子快照自 `*ncclComm->abortFlag`（[[ncclComm.abortFlag]]），标记该通信器是否已触发紧急中止。',
        'cudaDev': '该 Rank 的 CUDA 逻辑设备号（`char`）。',
        'nvmlDev': '该 Rank 的 NVML 物理设备号（`char`）。',
    },
)

N[1146] = dict(
    expect='rasCollCommsMissingRank',
    zh='通信器失联 Rank 补报信息',
    brief='紧跟在 [[rasCollComms::comm.ranks]] 之后的变长数组元素（显式 `alignas(struct rasCollComms)` 对齐），由存活节点根据通信器花名册补报那些未响应或已死亡 Rank 的主机地址与 GPU 号！',
    what=(
        '当某个 Rank 所在进程挂掉或网络断联无法亲自回包时，如果什么信息都没有，运维只知道“少了 1 个 Rank”却不知道在哪台机器上！'
        'NCCL 让同通信器里最先发现缺口的存活 Rank 从自己的 `comm->peerInfo` 中查出失联 Rank 的 `addr`、`cudaDev`、`nvmlDev` 填进 `rasCollCommsMissingRank` 一并上报（随后通过 `skipMissingRanksComms` 避免其他 62 个存活节点重复填报同一份名单），'
        '让诊断报告能直接指出“失联的是哪台机、哪个 PID、哪张物理卡”！'
    ),
    life='紧凑存放在 [[rasCollComms::comm]] 的尾部变长区域中，供 `rasClientRunComms()` 区分“已确认死亡（dead）”与“暂未响应（unresponsive）”并输出报告。',
    m={
        'commRank': '失联 Rank 在该通信器中的 Rank 编号（`int`）。',
        'addr': '失联 Rank 所属进程的 RAS 地址（[[ncclSocketAddress]]），客户端借此在全局 `rasPeers[]` / `rasDeadPeers[]` 中反查其 PID 与死活状态。',
        'cudaDev': '失联 Rank 的 CUDA 逻辑设备号（`char`）。',
        'nvmlDev': '失联 Rank 的 NVML 物理设备号（`char`）。',
    },
)


# ==============================================================================
# 第五部分：外部诊断客户端与报告分析引擎（ras_internal.h & client_support.cc，9 个类型）
# ==============================================================================

N[1152] = dict(
    expect='rasClientStatus',
    zh='RAS 诊断客户端连接状态机枚举',
    brief='描述外部诊断客户端（如 `ncclras` CLI）接入 RAS 服务端口后的 6 阶段异步状态流转：建连 → 协商命令 → 采集连接状态 → 采集通信器状态 → 输出完成 → 关闭。',
    what=(
        '客户端发来一行文本命令（如 `STATUS`、`VERBOSE`、`FORMAT JSON`、`TIMEOUT 10`）后，RAS 线程并不会阻塞整个事件循环，'
        '而是把客户端推进到 `RAS_CLIENT_CONNS` 异步发一轮 `RAS_COLL_CONNS`，等回包写进输出缓冲后再自动切到 `RAS_CLIENT_COMMS` 异步发一轮 `RAS_COLL_COMMS`，全部输出完毕进入 `RAS_CLIENT_FINISHED` 关闭连接！'
    ),
    life='保存在 [[rasClient.status]] 中，驱动 `client_support.cc` 的 `rasClientRun()` 状态机推进。',
    m={
        'RAS_CLIENT_CLOSED': '值为 `0`，连接已关闭，等待清理回收。',
        'RAS_CLIENT_CONNECTED': '值为 `1`，刚刚 `accept` 建立 TCP 连接，准备向客户端发送欢迎/协议版本头并接收命令。',
        'RAS_CLIENT_INIT': '值为 `2`，正在解析客户端命令参数（`VERBOSE` / `TIMEOUT` / `FORMAT` 等）并输出基础集群/节点/CUDA 版本头。',
        'RAS_CLIENT_CONNS': '值为 `3`，正在等待该客户端发起的 `RAS_COLL_CONNS` 全网连接健康采集完成并输出延迟报告。',
        'RAS_CLIENT_COMMS': '值为 `4`，正在等待该客户端发起的 `RAS_COLL_COMMS` 全网通信器状态采集完成并输出卡死/错误诊断报告。',
        'RAS_CLIENT_FINISHED': '值为 `99`，所有诊断报告已写入 `sendQ`，等待 Socket 全部发完后优雅断开连接。',
    },
)

N[1153] = dict(
    expect='rasOutputFormat',
    zh='RAS 诊断报告输出格式枚举',
    brief='控制 RAS 服务端向外部诊断客户端输出报告的编码格式：默认人类可读纯文本（`TEXT`）或适合监控平台自动解析的结构化 `JSON`！',
    what='共享于服务端与 `ncclras` 客户端工具之间；当客户端请求 JSON 格式时会自动打开详细输出（始终 verbose），调用 `rasDumpCommsToJSON()` 输出完整机器可读报告。',
    life='保存在 [[rasClient.outputFormat]] 中，默认初始化为 `RAS_OUTPUT_TEXT`。',
    m={
        'RAS_OUTPUT_TEXT': '值为 `0`，默认格式：输出带异常高亮、多数派折叠与离群点摘要的人类可读文本报告。',
        'RAS_OUTPUT_JSON': '值为 `1`，JSON 格式：输出包含 NCCL/CUDA 版本、每个通信器与每个 Rank 完整状态和失联列表的结构化 JSON，便于集群监控系统自动化巡检。',
    },
)

N[1154] = dict(
    expect='rasClient',
    zh='外部 RAS 诊断客户端会话上下文',
    key=True,
    brief='挂在全局 `rasClientsHead/Tail` 中，代表一个连入 [[env:NCCL_RAS_ADDR]]（默认 `localhost:28028`）的外部诊断客户端（如 `ncclras` 工具）的完整非阻塞会话状态！',
    what=(
        '当集群管理员在任意一台计算节点上运行 `ncclras` 工具连上本地 `localhost:28028` 时，`rasClientAcceptNewSocket()` 就会创建一个 `rasClient` 加入主 `poll()` 循环：\n'
        '1. 从非阻塞 `sock` 读入客户端文本指令到 `recvBuffer[1024]`，解析出 `verbose`、`timeout`、`outputFormat`；\n'
        '2. 借助 `coll` 指针依次关联正在执行的 `RAS_COLL_CONNS` 和 `RAS_COLL_COMMS` 分布式采集任务；\n'
        '3. 将生成的文本或 JSON 报告分段入队到 `sendQ` 非阻塞发回客户端！'
    ),
    life='在 `rasClientAcceptNewSocket()` 中分配并挂入 `rasClientsHead/Tail`，在发送完成或客户端断开时由 `rasClientTerminate()` 销毁。',
    m={
        'next': '双向链表后继指针（[[rasClient]]*），串入 `rasClientsHead/Tail`。',
        'prev': '双向链表前驱指针（[[rasClient]]*）。',
        'sock': '已接受的客户端 TCP 套接字文件描述符（`int`，设为 `O_NONBLOCK` 非阻塞模式）。',
        'status': '客户端诊断会话当前所处的状态机阶段（[[rasClientStatus]]）。',
        'pfd': '本客户端在全局 `rasPfds[]` 数组中的 `pollfd` 下标（`int`）。',
        'recvBuffer': '1024 字节文本命令接收缓冲区（`char[1024]`），用于累积读取客户端发来的协议版本与选项行。',
        'recvOffset': '`recvBuffer` 中当前已接收的有效字节偏移（`int`）。',
        'sendQ': '待发往客户端的报告数据块侵入式队列（[[ncclIntruQueue]]，节点类型为 [[rasMsgMeta]]）。',
        'verbose': '详细程度开关（`int`）：非 `0` 时展开更多节点与离群点细节（JSON 模式下始终生效）。',
        'timeout': '客户端指定的单次集体采集超时预算（纳秒，`int64_t`，默认 `RAS_COLLECTIVE_LEG_TIMEOUT` 即 5 秒 × 因子）。',
        'outputFormat': '诊断报告输出格式（[[rasOutputFormat]]：`TEXT` 或 `JSON`）。',
        'coll': '指向当前该客户端正在等待完成的分布式集体诊断对象（[[rasCollective]]*），未在等待集体操作时为 `nullptr`。',
    },
)

N[1109] = dict(
    expect='rasValCount',
    zh='诊断结果频次分布统计项',
    brief='`client_support.cc` 通用的值-频次统计三元组：用来对每节点进程数、每进程 GPU 数、通信器规模或集合操作次数做直方图归类并按频次降序排序，瞬间揪出“少数离群异常卡”！',
    what=(
        '面对 1024 张 GPU 的诊断快照，绝不能把 1024 行数据平铺直叙全打印出来！'
        '`client_support.cc` 把各观测值统计进 `rasValCount[]` 并按 `count` 从大到小排序（`rasValCountsCompareRev`）：'
        '第一项就是绝大多数正常卡的“众数”（例如“1023 ranks at AllReduce=500”），而后面占比低于 `RAS_CLIENT_OUTLIER_FRACTION` 的小众项（如“1 rank at AllReduce=499”）立刻作为离群点高亮暴露！'
    ),
    life='在 `rasClientRunInit()` / `rasClientRunComms()` 生成统计报告期间作为局部临时数组使用。',
    m={
        'value': '观测到的具体 64 位数值（`uint64_t`，如集合操作计数、进程数或状态码）。',
        'count': '该数值在样本中出现的总次数（`int`），用作降序排序主键以识别多数派与少数离群派。',
        'firstIdx': '该数值在原始样本数组中首次出现的下标（`int`），用于回溯打印代表样本或保持稳定排序。',
    },
)

N[1110] = dict(
    expect='rasACStatus',
    zh='通信器汇总生命周期状态位掩码枚举',
    brief='`client_support.cc` 用于汇总一个通信器内所有 Rank 所处生命周期阶段的位掩码（存入 [[rasAuxComm.status]]）：如果同时置了多个位，说明通信器内部各卡步调已经撕裂！',
    what=(
        '正常健康运行中的通信器，所有 Rank 都应当整齐划一处于 `RAS_ACS_RUNNING`（只有这 1 个比特置位）。'
        '如果汇总后发现 `status` 同时包含 `RAS_ACS_INIT | RAS_ACS_RUNNING`（有的卡还没初始化完、有的已经开跑）或包含 `RAS_ACS_ABORT`（有卡触发中止），'
        '客户端就会立刻将故障归因定位到具体状态分歧！'
    ),
    life='以按位或组合形式缓存在 [[rasAuxComm.status]] 中。',
    m={
        'RAS_ACS_NOCOMM': '值为 `1`（bit 0）：有对端节点声明自己并不包含该通信器（例如部分 Rank 已提前销毁或未创建）。',
        'RAS_ACS_INIT': '值为 `2`（bit 1）：存在 Rank 仍处于初始化阶段（`initState == ncclInProgress`）。',
        'RAS_ACS_RUNNING': '值为 `4`（bit 2）：存在 Rank 处于正常初始化完成并运行中的状态。',
        'RAS_ACS_FINALIZE': '值为 `8`（bit 3）：存在 Rank 已调用 `ncclCommFinalize()` 或进入 `destroyFlag` 销毁阶段。',
        'RAS_ACS_ABORT': '值为 `16`（bit 4）：存在 Rank 已触发 `abortFlag` 紧急中止！',
    },
)

N[1111] = dict(
    expect='rasACError',
    zh='通信器诊断异常类别位掩码枚举',
    brief='`client_support.cc` 给每个通信器打上的高层次健康诊断标签（存入 [[rasAuxComm.errors]]），把最常见的三大集群故障一眼分清：集合计数失配、存在错误码、存在失联 Rank！',
    what=(
        '客户端在输出全部通信器前，会先按 `rasACError` 严重程度把**有问题的通信器排到报告最前面**（`rasAuxCommsCompareRev`），'
        '让工程师打开 `ncclras` 第一眼就能看到最紧急的故障通信器，而不必在一堆健康的通信器里大海捞针！'
    ),
    life='以按位或组合形式保存在 [[rasAuxComm.errors]] 中。',
    m={
        'RAS_ACE_OK': '值为 `0`：该通信器全员在线、无异步错误且所有 Rank 的集合操作次数完全一致，处于健康状态。',
        'RAS_ACE_MISMATCH': '值为 `1`（bit 0）：**集合操作进度不一致或状态分歧**（例如各 Rank 的 `collOpCounts[]` 不相等、或部分卡在 `INIT` 部分卡在 `RUNNING`），是排查分布式训练死锁/卡死的最核心信号！',
        'RAS_ACE_ERROR': '值为 `2`（bit 1）：至少有一个 Rank 报告了非 `ncclSuccess` 的初始化错误或异步错误（如 IB 超时、CUDA 异常）。',
        'RAS_ACE_INCOMPLETE': '值为 `4`（bit 2）：响应数据不完整（有 Rank 进程崩溃失联或分支超时未返回快照）。',
    },
)

N[1112] = dict(
    expect='rasAuxComm',
    zh='通信器报告分析辅助摘要结构',
    brief='`client_support.cc` 在解析变长 [[rasCollComms]] 缓冲区时为每个通信器建立的定长索引与统计摘要，支持不破坏原缓冲区直接按异常严重度与规模排序！',
    what=(
        '因为原始 [[rasCollComms]] 缓冲区里每个 [[rasCollComms::comm]] 的字节长度各不相同，无法直接传给 `qsort()`！'
        '`rasClientRunComms()` 先扫描一遍缓冲区建立定长 `rasAuxComm[]` 数组，同时顺手算好每个通信器的节点数、每节点卡数范围、合并状态掩码 `status`、错误分类 `errors` 和基准 `firstCollOpCounts[]`，'
        '然后按异常优先排序，干净利落地输出文本或 JSON 诊断报告！'
    ),
    life='在 `rasClientRunComms()` 分析阶段临时分配，输出报告后即释放。',
    m={
        'comm': '指向原始 [[rasCollComms]] 缓冲区中对应变长 [[rasCollComms::comm]] 条目的指针。',
        'nPeers': '该通信器实际响应的进程总数（`int`）。',
        'nNodes': '该通信器跨越的物理宿主机数量（按不同 `hostHash` 去重计数，`int`）。',
        'ranksPerNodeMin': '单台宿主机上落在该通信器内的最少 Rank 数（`int`，若与 `Max` 不等可提示拓扑不均衡）。',
        'ranksPerNodeMax': '单台宿主机上落在该通信器内的最多 Rank 数（`int`）。',
        'status': '该通信器所有 Rank 生命周期状态的按位或汇总掩码（`unsigned int`，元素为 [[rasACStatus]]）。',
        'errors': '该通信器检出的故障类别汇总位掩码（`unsigned int`，元素为 [[rasACError]]：`OK`/`MISMATCH`/`ERROR`/`INCOMPLETE`）。',
        'firstCollOpCounts': '该通信器首个有效 Rank 的各类集合操作次数快照（`uint64_t[NCCL_NUM_FUNCTIONS]`），用作基准与其他所有 Rank 逐项比对以检测 `RAS_ACE_MISMATCH`！',
        'nIncompleteRanks': '未收到响应的缺失 Rank 数量（`int`，大于 0 时置位 `RAS_ACE_INCOMPLETE`）。',
    },
)

N[1113] = dict(
    expect='rasAuxPeerInfo',
    zh='进程节点分析辅助排序包装',
    brief='`client_support.cc` 用于在不修改全局 `rasPeers[]` 排序的前提下，筛选子集（如所有死亡进程）并附带临时度量值 `value` 进行排序汇总的轻量包装结构。',
    what='例如统计“每台宿主机有多少个进程”或“每个进程挂了多少张 GPU”时，把指针和算出的指标 `value` 放进 `rasAuxPeerInfo[]`，调用 `rasAuxPeersValueCompare()` 即可快速分组输出。',
    life='在 `client_support.cc` 报告生成函数内临时分配使用。',
    m={
        'peer': '指向全局 `rasPeers[]` 数组中对应 [[rasPeerInfo]] 条目的指针。',
        'value': '为排序或统计临时提取出的整型指标值（`int`，如每节点进程数、每进程 GPU 数等）。',
    },
)

N[1114] = dict(
    expect='rasAuxCommRank',
    zh='通信器 Rank 分析辅助排序包装',
    brief='`client_support.cc` 遍历某通信器所有 [[comm::rank]] 时使用的临时索引与度量值包装，方便按状态码或集合计数对 Rank 排序以提取多数派与掉队离群点！',
    what='在排查 `RAS_ACE_MISMATCH` 时，把所有 Rank 及其在某集合函数上的 `collOpCounts[fn]` 装进 `rasAuxCommRank[]` 并经 `rasAuxCommRanksValueCompare()` 排序，配合 [[rasValCount]] 立刻挑出卡在旧步数的具体 Rank 号！',
    life='在 `rasClientRunComms()` 逐通信器分析错误与集合计数时临时分配使用。',
    m={
        'rank': '指向 [[rasCollComms::comm.ranks]] 缓冲区中对应 [[comm::rank]] 条目的指针。',
        'value': '临时提取的 64 位排序/分组键值（`uint64_t`，如某类集合操作计数或编码后的 Rank 状态）。',
    },
)
