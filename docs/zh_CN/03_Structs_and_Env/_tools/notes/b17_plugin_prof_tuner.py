# -*- coding: utf-8 -*-
"""b17_plugin_prof_tuner：第 18 章（插件体系下半：Profiler 剖析插件 v1–v5、IB/Socket 网卡剖析与 Tuner 调优插件 v2–v5，33 个类型、367 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/plugin/nccl_profiler.h、src/include/profiler.h、
src/include/plugin/profiler/net_ib_v1.h、net_socket_v1.h、profiler_v1.h ~ profiler_v5.h、
src/include/plugin/tuner/tuner_v2.h ~ tuner_v5.h、src/plugin/profiler.cc、src/plugin/tuner.cc 等 15 个文件）核实编写。"""

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：Profiler 核心事件掩码、状态枚举、运行时状态与加载器（7 个类型）
# ==============================================================================

N[902] = dict(
    expect='匿名枚举@nccl_profiler.h:10',
    zh='Profiler 12 类事件类型位掩码枚举',
    key=True,
    brief='定义 NCCL Profiler 插件可按位订阅的 12 类层级事件位掩码（受 [[env:NCCL_PROFILE_EVENT_MASK]] 与插件 `init()` 返回的 `eActivationMask` 共同控制），覆盖从上层 API 到 GPU 通道与底层网卡的全链路！',
    what=(
        '为了让性能剖析做到“只采集你想看的那一层、其余层零开销”，NCCL 把整条通信生命周期切成了 12 种可独立开关的事件类型，构成清晰的父子层级树：\n'
        '- **最顶层 API 呼叫（v5 新增）**：`GroupApi`（`ncclGroupStart/End`）→ `CollApi` / `P2pApi` + `KernelLaunch`（CUDA 核函数发射）；\n'
        '- **任务执行层**：`Group` → `Coll`（集合任务） / `P2p`（点对点任务）；\n'
        '- **设备与代理执行层**：`KernelCh`（GPU 各 Channel 核函数起止时间戳）+ `ProxyOp`（Proxy 代理操作）→ `ProxyStep`（单步 Chunk 搬运）与 `ProxyCtrl`（Proxy 线程睡眠/唤醒/入队）；\n'
        '- **底层网卡层**：`NetPlugin`（IB QP 或 Socket fd 级收发，由 v10+ 网络插件回调上报）！'
    ),
    life='作为位掩码组合保存在 `eActivationMask`、[[ncclProfilerApiState.eActivationMask]] 与各版 `ncclProfilerEventDescr_v*_t.type` 中。',
    m={
        'ncclProfileGroup': 'bit 0（`0x001`）：一次 `ncclGroupEnd` 提交执行的逻辑任务组事件（`Coll`/`P2p` 的传统父节点）。',
        'ncclProfileColl': 'bit 1（`0x002`）：集合通信任务事件（如 AllReduce / AllGather / ReduceScatter 的执行期对象）。',
        'ncclProfileP2p': 'bit 2（`0x004`）：点对点通信任务事件（Send / Recv 执行期对象）。',
        'ncclProfileProxyOp': 'bit 3（`0x008`）：Proxy 线程上的单通道代理操作事件（对应一个 [[ncclProxyOp]]）。',
        'ncclProfileProxyStep': 'bit 4（`0x010`）：Proxy 操作内的单个数据切片步进（Step）事件，最细粒度定位“等 GPU 还是等网卡”。',
        'ncclProfileProxyCtrl': 'bit 5（`0x020`）：Proxy 后台线程自身控制面活动事件（空闲、休眠、唤醒、挂载新操作）。',
        'ncclProfileKernelCh': 'bit 6（`0x040`，v3+ 新增）：GPU 核函数内单个 Channel 的实际执行区间事件（v4+ 携带硬件 `globaltimer` 时间戳）。',
        'ncclProfileNetPlugin': 'bit 7（`0x080`，v3+ 新增）：底层网络插件自定义的细分事件（如 IB QP Work Request 或 Socket 读写）。',
        'ncclProfileGroupApi': 'bit 8（`0x100`，v5 新增）：用户调用 `ncclGroupStart` / `ncclGroupEnd` 的 Host 侧 API 耗时事件。',
        'ncclProfileCollApi': 'bit 9（`0x200`，v5 新增）：用户调用集合 API（如 `ncclAllReduce`）的 Host 侧调用事件。',
        'ncclProfileP2pApi': 'bit 10（`0x400`，v5 新增）：用户调用点对点 API（`ncclSend`/`ncclRecv`）的 Host 侧调用事件。',
        'ncclProfileKernelLaunch': 'bit 11（`0x800`，v5 新增）：Host 向 CUDA Stream 发起核函数启动（`cudaLaunchKernelExC`）的发射耗时事件。',
    },
)

N[903] = dict(
    expect='ncclProfilerEventState_t',
    zh='Profiler 事件状态转移枚举（全版本共用）',
    key=True,
    brief='传给 `recordEventState(eHandle, eState, eStateArgs)` 的 25 个状态转移常量，精准标注 Proxy 发送/接收卡在哪个环节、Proxy 线程何时休眠以及 GPU 通道何时结束！',
    what=(
        '一个事件的生命周期不只是 `startEvent` 和 `stopEvent` 两个端点——在漫长的跨机搬运中，到底时间花在了“等 GPU 把数据写进缓冲”（`GPUWait`）、“等对端给出 CTS 信用额度”（`PeerWait`）、“等网卡发完”（`SendWait`）还是“等 GDR Flush 刷盘”（`RecvFlushWait`）？\n'
        'NCCL 在每个关键节点调用 `recordEventState()` 推送这些状态常量，让外部 Profiler（如 Nsight Systems / 自研追踪工具）能画出毫秒/微秒级的全栈火焰图！\n\n'
        '注意版本演进：前 8 个 `ProxyOpSend/Recv*` 在 v4 已废弃，由更清晰的 `ProxyOpInProgress_v4` 与 `ProxyStepSendPeerWait_v4` 取代。'
    ),
    life='跨 v1–v5 全部 Profiler ABI 共用（`ncclProfilerEventState_v1_t` ~ `v5_t` 均为本枚举别名）。',
    sections={
        'ncclProfilerProxyOpSendPosted': 'ProxyOp 级状态（0–7 在 v4 废弃；19 为 v4+ 活跃态）',
        'ncclProfilerProxyStepSendGPUWait': 'ProxyStep 步进等待状态（定位 GPU / 对端 / 网卡 / Flush 瓶颈）',
        'ncclProfilerProxyCtrlIdle': 'ProxyCtrl 后台线程调度状态',
        'ncclProfilerNetPluginUpdate': '网卡插件、GPU 通道与 GroupApi 扩展状态',
    },
    m={
        'ncclProfilerProxyOpSendPosted': '值为 `0`（v4 起废弃）：Proxy 发送操作已向网卡下发。',
        'ncclProfilerProxyOpSendRemFifoWait': '值为 `1`（v4 起废弃）：Proxy 发送操作正在等待对端远程 FIFO 信用（CTS）。',
        'ncclProfilerProxyOpSendTransmitted': '值为 `2`（v4 起废弃）：Proxy 发送操作已进入网络传输阶段。',
        'ncclProfilerProxyOpSendDone': '值为 `3`（v4 起废弃）：Proxy 发送操作已完成。',
        'ncclProfilerProxyOpRecvPosted': '值为 `4`（v4 起废弃）：Proxy 接收操作已下发 `irecv`。',
        'ncclProfilerProxyOpRecvReceived': '值为 `5`（v4 起废弃）：Proxy 接收操作已从网卡收到数据。',
        'ncclProfilerProxyOpRecvTransmitted': '值为 `6`（v4 起废弃）：Proxy 接收操作数据已交付或刷盘完成。',
        'ncclProfilerProxyOpRecvDone': '值为 `7`（v4 起废弃）：Proxy 接收操作全部完成。',
        'ncclProfilerProxyOpInProgress_v4': '值为 `19`（v4+ 启用）：标志该 `ProxyOp` 正式进入 Proxy 进度线程活跃推进阶段（替代旧版 8 个粗粒度态，细粒度追踪下沉到 `ProxyStep`）。',
        'ncclProfilerProxyStepSendGPUWait': '值为 `8`：发送步正在等待本地 GPU Kernel 将当前切片数据写入共享缓冲并更新 `tail`。',
        'ncclProfilerProxyStepSendPeerWait_v4': '值为 `20`（v4+ 新增）：发送步正在等待远端接收方回报 FIFO 信用额度（CTS），常用于发现对端慢卡！',
        'ncclProfilerProxyStepSendWait': '值为 `9`：发送步已调用 `isend`，正在等待底层网卡完成发送（`test` 返回 `done`）。',
        'ncclProfilerProxyStepRecvWait': '值为 `10`：接收步已调用 `irecv`，正在等待对端数据经网卡抵达。',
        'ncclProfilerProxyStepRecvFlushWait': '值为 `11`：接收步已收到网络包，正在等待 `iflush` 刷盘使数据对 GPU 可见。',
        'ncclProfilerProxyStepRecvGPUWait': '值为 `12`：接收步已完成网卡收包与刷盘，正在等待本地 GPU 消费并推进 `head`！',
        'ncclProfilerProxyCtrlIdle': '值为 `13`：Proxy 进度线程一轮扫描无事可做，进入空闲态。',
        'ncclProfilerProxyCtrlActive': '值为 `14`：Proxy 进度线程正在活跃推进至少一个代理操作。',
        'ncclProfilerProxyCtrlSleep': '值为 `15`：Proxy 进度线程长期空闲，调用条件变量进入休眠让出 CPU。',
        'ncclProfilerProxyCtrlWakeup': '值为 `16`：Proxy 进度线程被新任务唤醒恢复工作。',
        'ncclProfilerProxyCtrlAppend': '值为 `17`：Proxy 线程开始从队列批量挂载新的 [[ncclProxyOp]] 到活跃链表。',
        'ncclProfilerProxyCtrlAppendEnd': '值为 `18`：Proxy 线程本轮批量挂载结束（配套 `proxyCtrl.appendedProxyOps` 上报数量）。',
        'ncclProfilerNetPluginUpdate': '值为 `21`（v4+）：底层网络插件主动更新已有网卡剖析事件的属性（配套 `netPlugin.data`）。',
        'ncclProfilerKernelChStop': '值为 `22`（v4+）：记录 GPU 核函数单个 Channel 结束时刻的硬件 `globaltimer` 时间戳（配套 `kernelCh.pTimer`）。',
        'ncclProfilerGroupStartApiStop': '值为 `23`（v5 新增）：最外层 `ncclGroupStart()` 返回时刻（区分 GroupStart 开销与用户中间逻辑）。',
        'ncclProfilerGroupEndApiStart': '值为 `24`（v5 新增）：最外层 `ncclGroupEnd()` 进入时刻（区分用户中间逻辑与真正提交/发射开销）。',
    },
)

N[904] = dict(
    expect='ncclProfilerNetType',
    zh='网络插件剖析事件源标识枚举',
    brief='编码在 `netPlugin.id` 高 16 位中的内置网络插件类型标识（低 16 位存描述符结构体版本号），让外部 Profiler 插件知道如何解析 `netPlugin.data` 指针！',
    what=(
        '由于 `netPlugin.data` 是 `void*` 通用指针，Profiler 插件收到 `ncclProfileNetPlugin` 事件时，'
        '先用 `id & NCCL_PROFILER_NET_TYPE_MASK`（高 16 位）判断数据来自 IB 还是 Socket 插件，再用 `id & NCCL_PROFILER_NET_VER_MASK`（低 16 位）判断版本号（当前均为 1），'
        '从而安全强转为 [[ncclProfilerNetIbDescr_v1_t]]* 或 [[ncclProfilerNetSockDescr_v1_t]]*！'
    ),
    life='与结构体版本号按位或后作为 `pluginId` 传入 `ncclProfilerCallback()` 并写入 `netPlugin.id`。',
    m={
        'NCCL_PROFILER_NET_TYPE_IB': '高 16 位值为 `1`（`1U 左移 16`），标识该网络剖析事件来自内置 InfiniBand/RoCE 插件（数据格式见 [[ncclProfilerNetIbDescr_v1_t]]）。',
        'NCCL_PROFILER_NET_TYPE_SOCK': '高 16 位值为 `2`（`2U 左移 16`），标识该网络剖析事件来自内置 Socket 插件（数据格式见 [[ncclProfilerNetSockDescr_v1_t]]）。',
    },
)

N[1014] = dict(
    expect='ncclProfilerProxy',
    zh='GPU 核函数通道剖析代理桥接结构',
    brief='挂在 [[ncclComm]] 中用于采集 `ncclProfileKernelCh` 事件的桥接结构：把 GPU 核函数写入显存的 [[ncclDevProfiler]] 起止时间戳环缓冲与 Host 侧 Proxy 连接配对起来！',
    what=(
        'GPU 核函数跑在显卡上，无法直接调用运行在 CPU 上的外部 Profiler 插件 `startEvent`/`stopEvent`！\n'
        'NCCL 的解决方案极为巧妙（衔接第 5 章 [[ncclDevProfiler]] 与第 9 章 `profilerTransport`）：\n'
        '每个 Channel 在 GPU 核函数开始/结束时把 64 位硬件 `globaltimer` 写进 `workStarted[ch]` / `workCompleted[ch]`，'
        'Host 侧 Proxy 线程经专门的 `sendProxyConn`/`recvProxyConn` 轮询这两块缓冲区，看到新时间戳就替 GPU 调用 `ncclProfilerStartKernelChEvent` / `StopKernelChEvent` 上报给外部 Profiler 插件！'
    ),
    life='在启用 `ncclProfileKernelCh` 时由 `ncclProfilerPluginInit()` / `profilerTransport` 初始化，随通信器生命周期存在。',
    m={
        'initialized': '布尔标志（`bool`），标记该通信器的核函数通道剖析桥接资源是否已建连就绪。',
        'workStarted': '指向按通道索引的设备端剖析缓冲数组（[[ncclDevProfiler]]*），记录每个 Channel 核函数工作开始时的 GPU 硬件时间戳。',
        'workCompleted': '指向按通道索引的设备端剖析缓冲数组（[[ncclDevProfiler]]*），记录每个 Channel 核函数工作完成时的 GPU 硬件时间戳。',
        'workCounter': '长度为 `MAXCHANNELS` 的 Host 侧单调工作计数器数组（`uint64_t[]`），跟踪每个 Channel 已提交的剖析任务序号。',
        'sendProxyConn': '长度为 `MAXCHANNELS` 的发送侧代理连接数组（[[ncclProxyConnector]]），用于把剖析 ProxyOp 派发给后台 Proxy 线程。',
        'recvProxyConn': '长度为 `MAXCHANNELS` 的接收侧代理连接数组（[[ncclProxyConnector]]），与发送侧配对驱动通道级时间戳采集。',
    },
)

N[1015] = dict(
    expect='groupApiState',
    zh='Group API 剖析嵌套状态机枚举',
    brief='保存在每线程 [[ncclProfilerApiState.state]] 中的三态枚举，精确追踪当前线程的 `ncclGroupStart` / `ncclGroupEnd` 调用是否已创建顶层 `GroupApi` 剖析事件。',
    what='因为 `ncclGroupStart()` 支持多层嵌套调用，且单次非 Group 的 `ncclAllReduce()` 也可能内部隐式进出 Group，本状态机确保每次最外层 Group 只配对生成一对完整的 `GroupApi` 事件，避免重复开闭！',
    life='作为成员保存在每线程变量 `ncclProfilerApiState.state` 中。',
    m={
        'ncclProfilerGroupApiStartStateReset': '值为 `0`，重置/空闲态，当前线程不在任何活跃 `GroupApi` 剖析区间内。',
        'ncclProfilerGroupApiStartStateStarted': '值为 `1`，已开启 `GroupApi` 事件（处于 `ncclGroupStart()` 内部或刚完成外层 `GroupStart`）。',
        'ncclProfilerGroupApiStartStateStopped': '值为 `2`，已记录 `GroupStartApiStop`，正处于用户 Group 业务代码体或等待最外层 `ncclGroupEnd()` 收尾阶段。',
    },
)

N[1016] = dict(
    expect='ncclProfilerApiState',
    zh='每线程 Profiler API 事件跟踪状态',
    brief='以 `__thread` 线程局部变量声明（`ncclProfilerApiState`），在 Host 调用线程上维护 `GroupApi` / `CollApi` / `P2pApi` 的父子句柄链接，供 v5 Profiler 串起完整调用树！',
    what=(
        '当用户在某个 CPU 线程上执行：\n'
        '`ncclGroupStart()` → `ncclAllReduce()` → `ncclSend()` → `ncclGroupEnd()` 时，\n'
        '各 API 入口函数不需要额外改动函数签名传递父事件指针——直接从本线程的 `ncclProfilerApiState` 读取 `groupApiEventHandle` 作为 `CollApi`/`P2pApi` 的 `parentObj`，'
        '再在 `ncclGroupEnd()` 真正组装 [[ncclKernelPlan]] 时把 `collApiEventHandle`/`p2pApiEventHandle` 绑定为底层执行事件的父节点！'
    ),
    life='声明为线程局部存储（`__thread`），伴随调用 NCCL API 的每个用户线程存在。',
    m={
        'profilerGroupDepth': '当前线程的 Profiler Group 嵌套深度计数器（`int`，对照全局 `ncclGroupDepth` 确保嵌套配对）。',
        'eActivationMask': '当前线程缓存的 Profiler 激活事件位掩码（`int`），在热路径快速判断是否需要记录 API 事件。',
        'state': '当前线程 `GroupApi` 剖析状态机取值（[[groupApiState]]）。',
        'groupApiEventHandle': '当前最外层 `ncclProfileGroupApi` 事件的不透明句柄（`void*`），作为组内所有 `CollApi`/`P2pApi`/`KernelLaunch` 的父对象。',
        'p2pApiEventHandle': '最近一次开启的 `ncclProfileP2pApi` 事件句柄（`void*`），供随后创建的底层 `P2p` 执行事件挂接父指针。',
        'collApiEventHandle': '最近一次开启的 `ncclProfileCollApi` 事件句柄（`void*`），供随后创建的底层 `Coll` 执行事件挂接父指针。',
    },
)

N[1101] = dict(
    expect='匿名枚举@profiler.cc:34',
    zh='Profiler 插件加载状态三态枚举',
    brief='`src/plugin/profiler.cc` 内部静态变量 `profilerPluginStatus` 的取值枚举，保证外部 Profiler `.so` 只探测一次（按 v5→v4→v3→v2→v1 向下兼容），失败后不再重复尝试。',
    what=(
        '加载顺序遵循两级回退：先尝试按 [[env:NCCL_PROFILER_PLUGIN]] 打开独立 Profiler 插件库；'
        '若未找到独立库，还会通过 `ncclGetNetPluginLib(ncclPluginTypeProfiler)` 检查已加载的网络插件 `.so` 是否一并导出了 Profiler 符号（允许厂商把 Net + Profiler 打包进同一个 `.so`）！'
    ),
    life='仅在 `src/plugin/profiler.cc` 内部驱动单例加载与引用计数管理。',
    m={
        'profilerPluginLoadFailed': '值为 `-1`，显式设为 `"none"` 或未找到支持的外部 Profiler 插件，后续通信器直接跳过加载。',
        'profilerPluginLoadReady': '值为 `0`，初始未加载态（引用计数归零卸载后也会复位为此状态）。',
        'profilerPluginLoadSuccess': '值为 `1`，已成功加载并适配到统一 `ncclProfiler_t`（v5）虚表，后续通信器只需递增引用计数复用。',
    },
)


# ==============================================================================
# 第二部分：IB 与 Socket 网卡剖析事件描述符（4 个类型）
# ==============================================================================

N[936] = dict(
    expect='匿名枚举@net_ib_v1.h:12',
    zh='IB 网卡剖析子事件类型掩码枚举',
    brief='`net_ib_v1.h` 中由内置 InfiniBand 插件定义的子事件类型掩码，当前包含 QP 级 Work Request 剖析事件 `ncclProfileQp`。',
    what='写入 [[ncclProfilerNetIbDescr_v1_t.type]]，使外部 Profiler 插件能识别具体是哪类 IB 硬件事件（当前 v1 对应 QP 级别收发请求）。',
    life='编译期常量，供第 12 章 IB 插件与外部 Profiler 插件双向约定。',
    m={
        'ncclProfileQp': 'bit 0（`0x01`），标识一条 InfiniBand/RoCE Queue Pair 工作请求（WR）级剖析事件。',
    },
)

N[937] = dict(
    expect='ncclProfilerNetIbDescr_v1_t',
    zh='IB 网卡 QP 级剖析事件描述符（v1）',
    brief='当 `netPlugin.id` 标识为 `NCCL_PROFILER_NET_TYPE_IB | 1` 时，`netPlugin.data` 指向的实际结构体：向 Profiler 暴露底层 IB 网卡号、QP 号、WR ID、Verbs 操作码与传输字节数！',
    what=(
        '通过 v10/v11 网络插件接口的 `profFunction` 回调（见 [[ncclNet_v11_t.init]]），第 12 章 IB 插件每次向硬件 QP 投递 `ibv_post_send` / `ibv_post_recv` 时，'
        '都可以把本结构经 `ncclProfilerCallback()` 上报给外部 Profiler 插件，从而把上层 AllReduce 一直下钻追踪到**具体哪张 HCA 网卡的哪条 QP 发了哪个 WR**！'
    ),
    life='在 IB 插件投递/完成 WR 时临时构造并作为 `extData` 同步传入 `ncclProfilerCallback()`（仅回调期间有效，插件如需持久化须拷贝字段）。',
    m={
        'type': 'IB 插件自定义事件类型码（`uint8_t`，v1 取 `ncclProfileQp`）。',
        'qp': 'QP 工作请求详情子结构，封装一次 IB 硬件收发请求的全部关键标识。',
        'qp.device': '发送/接收所用的逻辑或物理 IB 网卡设备编号（`int`）。',
        'qp.wr_id': '提交给 Verbs 驱动的 64 位工作请求 ID（`uint64_t`，Work Request ID），用于关联硬件 CQE 完成事件。',
        'qp.opcode': 'InfiniBand Verbs 操作码（`int`，如 `IBV_WR_RDMA_WRITE_WITH_IMM`、`IBV_WR_RDMA_READ` 等）。',
        'qp.qpNum': '硬件队列对编号（`int`，QP Number），便于在多 QP 场景下分析各条硬件流是否负载均衡。',
        'qp.length': '该工作请求实际传输的数据字节数（`size_t`）。',
    },
)

N[940] = dict(
    expect='匿名枚举@net_socket_v1.h:12',
    zh='Socket 网卡剖析子事件类型掩码枚举',
    brief='`net_socket_v1.h` 中由内置 TCP Socket 插件定义的子事件类型掩码，当前包含单条 Socket 收发事件 `ncclProfileSocket`。',
    what='写入 [[ncclProfilerNetSockDescr_v1_t.type]]，标识底层 TCP Socket 插件上报的剖析事件类别。',
    life='编译期常量，供第 13 章 Socket 插件与外部 Profiler 插件双向约定。',
    m={
        'ncclProfileSocket': 'bit 0（`0x01`），标识一条 TCP Socket 收发操作剖析事件。',
    },
)

N[941] = dict(
    expect='ncclProfilerNetSockDescr_v1_t',
    zh='Socket 网卡剖析事件描述符（v1）',
    brief='当 `netPlugin.id` 标识为 `NCCL_PROFILER_NET_TYPE_SOCK | 1` 时，`netPlugin.data` 指向的实际结构体：向 Profiler 暴露底层 TCP 套接字 `fd`、读写方向 `op` 与传输长度！',
    what='与 IB 版 [[ncclProfilerNetIbDescr_v1_t]] 对称，让使用内置 TCP Socket 跨机通信的场景也能下钻到每条 TCP 连接文件描述符粒度的收发耗时剖析。',
    life='在 Socket 网络插件推进收发任务时临时构造并通过 `ncclProfilerCallback()` 同步回调给 Profiler 插件。',
    m={
        'type': 'Socket 插件自定义事件类型码（`uint8_t`，v1 取 `ncclProfileSocket`）。',
        'sock': 'TCP 套接字收发详情子结构。',
        'sock.fd': '执行本次收发的 Linux 套接字文件描述符（`int`）。',
        'sock.op': '操作类型编码（`int`，区分发送或接收方向）。',
        'sock.length': '本次 Socket 传输的有效字节长度（`size_t`）。',
    },
)


# ==============================================================================
# 第三部分：Profiler 插件多版本 ABI（v5 旗舰版 → v4 → v3 → v2 → v1，15 个类型）
# ==============================================================================

def _prof_vtable(tid, ver, key=False, init_desc='', delta=''):
    N[tid] = dict(
        expect=f'ncclProfiler_v{ver}_t',
        zh=f'Profiler 性能剖析插件虚表（v{ver}）',
        key=key,
        brief=f'v{ver} ABI 的性能剖析插件导出函数表（导出符号 `ncclProfiler_v{ver}`）：仅需实现 5 个回调（`init`/`startEvent`/`stopEvent`/`recordEventState`/`finalize`）即可无侵入观测全栈通信！',
        what=(
            f'外部性能剖析插件（如 Nsight、PyTorch Kineto 桥接或云厂商监控代理）通过导出本结构体接入 NCCL。'
            f'每个 [[ncclComm]] 初始化时调用 `init()` 拿到隔离的 `context` 与激活掩码 `eActivationMask`，运行期由 NCCL 在各关键路径同步触发事件起止与状态变迁。\n\n{delta}'
        ),
        life=f'由 `src/plugin/profiler.cc` 按 v5→v4→v3→v2→v1 依次 `dlsym` 探测并经适配层统一包装为 `ncclProfiler_t`。',
        m={
            'name': 'Profiler 插件名称字符串（`const char*`），用于日志标识。',
            'init': init_desc,
            'startEvent': f'事件启动回调（`startEvent(void* context, void** eHandle, ncclProfilerEventDescr_v{ver}_t* eDescr)`）：根据 [[ncclProfilerEventDescr_v{ver}_t]] 创建事件对象并返回不透明句柄 `*eHandle`（返回 `NULL` 表示插件选择忽略该事件）。',
            'stopEvent': '事件结束回调（`stopEvent(void* eHandle)`）：标记由 `startEvent` 创建的事件结束并记录终点时间戳（注意：`eHandle` 可能被插件延迟归档或释放）。',
            'recordEventState': f'事件状态转移回调（`recordEventState(void* eHandle, ncclProfilerEventState_v{ver}_t eState, ncclProfilerEventStateArgs_v{ver}_t* eStateArgs)`）：记录运行中途的状态切换（[[ncclProfilerEventState_t]]）及可选属性更新（[[ncclProfilerEventStateArgs_v{ver}_t]]）。',
            'finalize': '反初始化回调（`finalize(void* context)`）：在对应通信器销毁时冲刷剩余日志并释放插件上下文 `context`。',
        },
    )


def _prof_state_args(tid, ver, key=False):
    if ver >= 4:
        m = {
            'proxyStep': 'v4+ 新增 `ProxyStep` 状态更新子结构，替代了旧版 `proxyOp` 状态参数。',
            'proxyStep.transSize': '当前 Proxy Step 实际传输完成的字节数（`size_t`），在步进状态切换时回填以计算真实网络吞吐。',
            'proxyCtrl': '`ProxyCtrl` 线程控制状态更新子结构。',
            'proxyCtrl.appendedProxyOps': '在 `ncclProfilerProxyCtrlAppendEnd` 状态上报本次批量挂载到 Proxy 活跃链表的操作数量（`int`）。',
            'netPlugin': 'v4+ 新增网络插件自定义事件更新子结构（配合 `ncclProfilerNetPluginUpdate`）。',
            'netPlugin.data': '指向网络插件私有更新数据的不透明指针（`void*`）。',
            'kernelCh': 'v4+ 新增 GPU 核函数通道状态更新子结构（配合 `ncclProfilerKernelChStop`）。',
            'kernelCh.pTimer': 'GPU 硬件 64 位 `globaltimer` 结束时间戳（`uint64_t`，纳秒级，与启动时的 `kernelCh.pTimer` 求差即得精准 GPU 通道真实耗时！）。',
        }
        what = (
            f'v{ver} 版本的 `recordEventState()` 附加属性联合体（v4 与 v5 布局完全一致）：'
            '相比 v1–v3 移除了已废弃的 `proxyOp` 成员，新增 `proxyStep.transSize`、`netPlugin.data` 与 `kernelCh.pTimer`，让状态转换携带更精准的字节量与 GPU 硬件时间戳！'
        )
    else:
        m = {
            'proxyOp': 'v1–v3 经典 `ProxyOp` 状态更新子结构（v4 起移除并由 `proxyStep` 替代）。',
            'proxyOp.transSize': '截至本次状态变迁时该 `ProxyOp` 累计传输的字节数（`size_t`）。',
            'proxyOp.steps': '截至本次状态变迁时该 `ProxyOp` 已推进到的步数（`int`）。',
            'proxyCtrl': '`ProxyCtrl` 线程控制状态更新子结构。',
            'proxyCtrl.appendedProxyOps': '在 `ncclProfilerProxyCtrlAppendEnd` 时上报本轮挂载的代理操作个数（`int`）。',
        }
        what = f'v{ver} 版本的 `recordEventState()` 附加属性联合体（v1/v2/v3 布局完全一致），仅支持 `proxyOp` 与 `proxyCtrl` 两类状态附带属性。'

    N[tid] = dict(
        expect=f'ncclProfilerEventStateArgs_v{ver}_t',
        zh=f'Profiler 状态转移附加参数联合体（v{ver}）',
        key=key,
        brief=f'传给 `ncclProfiler_v{ver}_t::recordEventState()` 的可选附加属性联合体，用于在事件状态切换时同步上报传输字节数、挂载数或 GPU 硬件时钟。',
        what=what,
        life=f'在调用 `recordEventState()` 时于栈上临时构造并按指针传入，仅回调期间有效。',
        m=m,
    )


def _prof_descr(tid, ver, key=False, extra_what=''):
    m = {
        'type': f'事件类型掩码（`{"uint64_t" if ver == 5 else "uint8_t"}`，取自 `nccl_profiler.h` 匿名枚举，决定下方联合体激活哪个分支' + ('；v5 扩宽为 64 位以容纳 12 类及未来更多事件！' if ver == 5 else '；v1–v4 为 8 位仅覆盖前 8 类事件') + '）。',
        'parentObj': '指向父级 Profiler 事件句柄的不透明指针（`void*`，例如 `Coll` 指向 `Group`/`CollApi`，`ProxyStep` 指向 `ProxyOp`，用于拼出完整调用树！）。',
        'rank': '触发该事件的通信器内 Rank 编号（`int`）。',
    }
    if ver == 5:
        m.update({
            'groupApi': 'v5 新增：`ncclProfileGroupApi` 事件子结构（`ncclGroupStart`/`End` 外层 API 调用）。',
            'groupApi.graphCaptured': '布尔标志（`bool`）：该 Group API 调用是否发生在 CUDA Graph 捕获期间。',
            'groupApi.groupDepth': '当前 Group 嵌套深度（`int`）。',
            'collApi': 'v5 新增：`ncclProfileCollApi` 事件子结构（用户调用集合通信 API）。',
            'collApi.func': '集合 API 名称字符串（`const char*`，如 `"AllReduce"`）。',
            'collApi.count': '用户传入的元素总数（`size_t`）。',
            'collApi.datatype': '数据类型名称字符串（`const char*`，如 `"ncclFloat32"`）。',
            'collApi.root': '带根集合的根 Rank 编号（`int`）。',
            'collApi.stream': '用户提交该集合的 CUDA Stream 句柄（`void*`）。',
            'collApi.graphCaptured': '布尔标志（`bool`）：本次集合 API 是否正被 CUDA Graph 捕获。',
            'p2pApi': 'v5 新增：`ncclProfileP2pApi` 事件子结构（用户调用 `ncclSend`/`ncclRecv`）。',
            'p2pApi.func': '点对点 API 名称字符串（`const char*`，`"Send"` 或 `"Recv"`）。',
            'p2pApi.count': '传输元素数量（`size_t`）。',
            'p2pApi.datatype': '数据类型名称字符串（`const char*`）。',
            'p2pApi.stream': '目标 CUDA Stream 句柄（`void*`）。',
            'p2pApi.graphCaptured': '布尔标志（`bool`）：是否处于 CUDA Graph 捕获中。',
            'kernelLaunch': 'v5 新增：`ncclProfileKernelLaunch` 事件子结构（Host 向 GPU 发射核函数）。',
            'kernelLaunch.stream': '承载本次核函数发射的 CUDA Stream 句柄（`void*`）。',
        })

    # coll sub-struct
    m['coll'] = '`ncclProfileColl` 集合执行任务描述子结构，记录集合参数与实际选定的算法/协议/通道数。'
    if ver <= 3:
        m['coll.name'] = 'v1–v3 字段（v4 起移至 `init()`）：用户设置的通信器名称字符串（`const char*`）。'
        m['coll.commHash'] = 'v1–v3 字段（v4 起移至 `init()`）：所属通信器的 64 位哈希 ID（`uint64_t`）。'
    m['coll.seqNumber'] = '本通信器在该类集合上的单调递增序号（`uint64_t`，对应 [[ncclComm.seqNumber]]，便于跨 Rank 对齐同一次集合！）。'
    m['coll.func'] = '集合类型编码（`uint8_t` 整数枚举，v2 起升级为可读字符串 `const char*`）。' if ver == 1 else '集合名称字符串（`const char*`，如 `"AllReduce"`）。'
    m['coll.sendBuff'] = '用户输入发送缓冲区显存指针（`void const*`）。'
    m['coll.recvBuff'] = '用户输出接收缓冲区显存指针（`void*`）。'
    m['coll.count'] = '集合通信处理的元素个数（`size_t`）。'
    m['coll.root'] = '有根集合（Broadcast / Reduce）的根 Rank 编号（`int`）。'
    m['coll.datatype'] = '数据类型编码（`uint8_t` 枚举，v2 起升级为字符串 `const char*`）。' if ver == 1 else '数据类型名称字符串（`const char*`）。'
    if ver == 1:
        m['coll.op'] = 'v1 专属字段（v2 起移除）：归约操作编码（`uint32_t`）。'
    if ver <= 2:
        m['coll.trafficBytes'] = 'v1–v2 字段（v3 起移除）：估算的集合总线/网络流量字节数（`size_t`）。'
    if ver <= 3:
        m['coll.nMaxChannels'] = 'v1–v3 字段（v4 起更名为更精确的 `nChannels`）：本次集合最多使用的通道数（`uint8_t`）。'
    else:
        m['coll.nChannels'] = 'v4+ 字段：本次集合实际启用的并发通道（CTA）数量（`uint8_t`）。'
    m['coll.nWarps'] = '每个 CUDA Thread Block（Channel）启动的 Warp 数量（`uint8_t`）。'
    m['coll.algo'] = '选定算法编码（`uint8_t`，v2 起改为字符串）。' if ver == 1 else '选定集合算法名称字符串（`const char*`，如 `"RING"` / `"TREE"` / `"NVLS"`）。'
    m['coll.proto'] = '选定协议编码（`uint8_t`，v2 起改为字符串）。' if ver == 1 else '选定通信协议名称字符串（`const char*`，如 `"SIMPLE"` / `"LL"` / `"LL128"`）。'
    if ver == 1:
        m['coll.isCollnet'] = 'v1 专属标志（`int`，v2 起并入 `algo` 字符串）：是否走 CollNet 在网归约。'
        m['coll.isNvls'] = 'v1 专属标志（`int`，v2 起并入 `algo` 字符串）：是否走 NVLS 多播。'
    if ver == 5:
        m['coll.parentGroup'] = 'v5 新增向后兼容指针（`void*`）：当 `parentObj` 指向新 `CollApi` 时，额外保留所属 `Group` 句柄以兼容 v4 层级视图！'

    # p2p sub-struct
    m['p2p'] = '`ncclProfileP2p` 点对点执行任务描述子结构。'
    if ver <= 3:
        m['p2p.name'] = 'v1–v3 字段（v4 起移至 `init()`）：所属通信器名称字符串（`const char*`）。'
        m['p2p.commHash'] = 'v1–v3 字段（v4 起移至 `init()`）：所属通信器 64 位哈希（`uint64_t`）。'
    m['p2p.func'] = '点对点操作类型编码（`uint8_t`，v2 起升级为字符串）。' if ver == 1 else '点对点操作名称字符串（`const char*`，`"Send"` 或 `"Recv"`）。'
    m['p2p.buff'] = '点对点收发缓冲区显存地址（`void*`）。'
    m['p2p.datatype'] = '数据类型编码（`uint8_t`，v2 起升级为字符串）。' if ver == 1 else '数据类型名称字符串（`const char*`）。'
    m['p2p.count'] = '点对点传输的元素总数（`size_t`）。'
    m['p2p.peer'] = '通信对端 Rank 编号（`int`）。'
    if ver >= 4:
        m['p2p.nChannels'] = 'v4+ 新增：本次点对点传输切分使用的通道数量（`uint8_t`）。'
    if ver == 5:
        m['p2p.parentGroup'] = 'v5 新增向后兼容指针（`void*`）：保留所属 `Group` 句柄以兼容 v4 层级视图。'

    # proxyOp & proxyStep
    m.update({
        'proxyOp': '`ncclProfileProxyOp` 代理操作描述子结构，对应后台 Proxy 线程上的一个通道收发任务。',
        'proxyOp.pid': '发起该操作的进程 PID（`pid_t`）：因为 Proxy 线程可能运行在独立的 `ncclProxyService` 外部进程中，插件据此判断 `parentObj` 指针是否在同一地址空间！',
        'proxyOp.channelId': '该代理操作所属的通信通道号（`uint8_t`）。',
        'proxyOp.peer': '代理通信对端 Rank 编号（`int`）。',
        'proxyOp.nSteps': '本次代理操作拆分的总步数（`int`，每步对应一个 Chunk 切片）。',
        'proxyOp.chunkSize': '单步传输的最大切片字节大小（`int`）。',
        'proxyOp.isSend': '方向标志（`int`：`1` 表示发送 Proxy， `0` 表示接收 Proxy）。',
        'proxyStep': '`ncclProfileProxyStep` 单步搬运事件描述子结构。',
        'proxyStep.step': '当前步进在所属 `ProxyOp` 中的步序号（`int`）。',
    })

    if ver >= 3:
        m['kernelCh'] = 'v3+ 新增：`ncclProfileKernelCh` GPU 核函数单通道剖析子结构。'
        m['kernelCh.channelId'] = '正在执行的 GPU Channel 编号（`uint8_t`）。'
        if ver >= 4:
            m['kernelCh.pTimer'] = 'v4+ 新增：该 Channel 核函数在 GPU 上开始执行瞬间的 64 位硬件 `globaltimer` 时间戳（`uint64_t`，采集自第 5 章 [[ncclDevProfiler]]）。'
        m['netPlugin'] = 'v3+ 新增：`ncclProfileNetPlugin` 底层网卡插件剖析子结构。'
        m['netPlugin.id'] = '64 位插件与版本复合标识（`int64_t`：高 16 位对应 [[ncclProfilerNetType]]，低 16 位为描述符版本号）。'
        m['netPlugin.data'] = '指向底层网卡插件具体事件描述符的指针（`void*`，如 [[ncclProfilerNetIbDescr_v1_t]]* 或 [[ncclProfilerNetSockDescr_v1_t]]*）。'

    sections = {'type': '1. 事件公共头（类型 / 父事件 / Rank）'}
    if ver == 5:
        sections['groupApi'] = '2. Host 侧 API 与核函数发射事件（v5 新增：GroupApi / CollApi / P2pApi / KernelLaunch）'
    sections['coll'] = '3. 集合与点对点通信任务事件（Coll / P2p）' if ver == 5 else '2. 集合与点对点通信任务事件（Coll / P2p）'
    sections['proxyOp'] = '4. Proxy 后台代理线程事件（ProxyOp / ProxyStep）' if ver == 5 else '3. Proxy 后台代理线程事件（ProxyOp / ProxyStep）'
    if ver >= 3:
        sections['kernelCh'] = '5. GPU 通道与底层网卡插件事件（KernelCh / NetPlugin）' if ver == 5 else '4. GPU 通道与底层网卡插件事件（KernelCh / NetPlugin）'

    N[tid] = dict(
        expect=f'ncclProfilerEventDescr_v{ver}_t',
        zh=f'Profiler 事件启动描述符（v{ver}）',
        key=key,
        brief=f'传给 `ncclProfiler_v{ver}_t::startEvent()` 的变体事件描述结构体：统一承载该版本支持的全部层级事件元数据！',
        what=(
            f'每次 NCCL 进入一个需要剖析的区间时，都在栈上填好 `ncclProfilerEventDescr_v{ver}_t`（设好 `type`、`parentObj`、`rank` 和对应联合体分支）传给插件的 `startEvent()`。\n\n{extra_what}'
        ),
        life=f'在 `src/plugin/profiler.cc` 各 `ncclProfilerStart*Event()` 包装函数中临时构造并按指针传给 `startEvent()`。',
        sections=sections,
        m=m,
    )


# --- Profiler v5 (latest) ---
_prof_descr(
    990, 5, key=True,
    extra_what='**v5 旗舰版（2.28 默认 `ncclProfilerEventDescr_t`）**：`type` 扩宽至 `uint64_t`，首次完整覆盖 `groupApi` / `collApi` / `p2pApi` / `kernelLaunch` 四大 Host 侧 API 与发射层事件（含 CUDA Graph 捕获状态与 Stream 句柄），并为 `coll`/`p2p` 保留 `parentGroup` 兼容 v4 视图！',
)
_prof_state_args(1002, 5, key=True)
_prof_vtable(
    1007, 5, key=True,
    init_desc='v5 初始化回调（`init(void** context, uint64_t commId, int* eActivationMask, const char* commName, int nNodes, int nranks, int rank, ncclDebugLogger_t logfn)`）：传入通信器 `commId`/`commName`/拓扑规模与日志函数，插件输出专属 `context` 与期望订阅的 `*eActivationMask`（受 [[env:NCCL_PROFILE_EVENT_MASK]] 影响）。',
    delta='**v5 旗舰版相对 v4 的演进**：`init()` 将 `commId` 参数前移至第二位；事件描述符 `eDescr` 扩宽 `type` 为 64 位并新增 4 类上层 API/Launch 事件；支持完整全栈剖析！',
)

# --- Profiler v4 ---
_prof_descr(
    976, 4,
    extra_what='**v4 里程碑版**：去掉 `coll`/`p2p` 冗余的 `name`/`commHash`（已上移至 `init`），将 `nMaxChannels` 更名为 `nChannels` 并补入 `p2p.nChannels`，同时为 `kernelCh` 新增硬件时钟 `pTimer`！',
)
_prof_state_args(984, 4)
_prof_vtable(
    989, 4,
    init_desc='v4 初始化回调（`init(void** context, int* eActivationMask, const char* commName, uint64_t commHash, int nNodes, int nranks, int rank, ncclDebugLogger_t logfn)`）：首次在初始化阶段向插件传入完整通信器元信息与日志函数。',
    delta='**v4 相对 v3 的重大改进**：`init()` 传入通信器元信息；`kernelCh` 新增硬件 `pTimer`；状态参数从 `proxyOp` 全面转向 `proxyStep` / `netPlugin` / `kernelCh`。',
)

# --- Profiler v3 ---
_prof_descr(
    964, 3,
    extra_what='**v3 演进要点**：首次新增 `kernelCh`（尚无 `pTimer`）与 `netPlugin`（对接 IB/Socket 网卡剖析），并删除了 `coll.trafficBytes`。',
)
_prof_state_args(972, 3)
_prof_vtable(
    975, 3,
    init_desc='v3 初始化回调（`init(void** context, int* eActivationMask)`）：轻量初始化签名，创建上下文并返回事件激活位掩码。',
    delta='**v3 相对 v2 的演进**：事件描述符新增 `kernelCh` 与 `netPlugin` 两类底层事件，但 `init()` 与 `StateArgs` 仍沿用 v2 布局。',
)

# --- Profiler v2 ---
_prof_descr(
    954, 2,
    extra_what='**v2 演进要点**：将 `coll`/`p2p` 中的 `func`、`datatype`、`algo`、`proto` 从易变整数枚举全面改为可读稳定的 `const char*` 字符串，并移除 `coll.op`、`isCollnet`、`isNvls`。',
)
_prof_state_args(960, 2)
_prof_vtable(
    963, 2,
    init_desc='v2 初始化回调（`init(void** context, int* eActivationMask)`）：返回通信器隔离上下文与事件激活位掩码。',
    delta='**v2 相对 v1 的演进**：事件字段字符串化，解耦外部插件对 NCCL 内部枚举值编号的强依赖。',
)

# --- Profiler v1 ---
_prof_descr(
    944, 1,
    extra_what='**v1 初始基线版**：最早受兼容的 Profiler 事件描述符，`func`/`datatype`/`algo`/`proto` 采用 `uint8_t` 整数编码，并包含 `coll.op`、`trafficBytes`、`isCollnet`、`isNvls`；尚无 `kernelCh`、`netPlugin` 和 API 层事件。',
)
_prof_state_args(950, 1)
_prof_vtable(
    953, 1,
    init_desc='v1 初始化回调（`init(void** context, int* eActivationMask)`）：创建上下文并返回需要激活的事件位掩码。',
    delta='**v1 初始基线**：确立了 `init` → `startEvent` → `recordEventState` → `stopEvent` → `finalize` 的经典五回调架构。',
)


# ==============================================================================
# 第四部分：Tuner 集合算法调优插件多版本 ABI（v5 → v4 → v3 → v2）与加载器（7 个类型）
# ==============================================================================

N[1011] = dict(
    expect='ncclNvlDomainInfo_v5_t',
    zh='多节点 NVLink 域拓扑信息（Tuner v5）',
    brief='Tuner v5 新增的只读拓扑画像，在 `ncclTuner_v5_t::init()` 时传入，告知外部调优插件当前通信域跨了几个 NVLink 域（MNNVL）以及每域包含的 Rank 数上下界！',
    what=(
        '在 GB200 NVL72 等多节点 NVLink（MNNVL）超级集群里，“一个物理节点（Node）”和“一个 NVLink 高速直连域（NVL Domain）”不再等价！'
        '仅靠旧版 `init(nRanks, nNodes)`，Tuner 根本分不清 72 张卡是在同一个 NVLink 域里还是分成 9 台普通 8 卡机！'
        '因此 v5 专门新增了 `ncclNvlDomainInfo_v5_t`，让调优插件精准感知 NVLink 域规模以选出最优 NVLS/Tree/Ring 策略！'
    ),
    life='由 NCCL 在初始化 Tuner v5 时填充并按指针传入 `ncclTuner_v5_t::init()`。',
    m={
        'nNvlDomains': '当前通信器跨越的独立 NVLink 高速互联域总数（`int`）。',
        'minRanksPerNvlDomain': '所有 NVLink 域中单个域包含的最少 Rank 数（`int`）。',
        'maxRanksPerNvlDomain': '所有 NVLink 域中单个域包含的最多 Rank 数（`int`；若等于 `minRanksPerNvlDomain` 则说明各域对称均衡）。',
    },
)

N[1012] = dict(
    expect='ncclTunerConstants_v5_t',
    zh='NCCL 内部代价模型带宽/延迟常量表（Tuner v5）',
    key=True,
    brief='Tuner v5 新增的输入/输出调优表：把 NCCL 内置集合代价模型依赖的 7 张延迟与带宽经验数组直接暴露给外部 Tuner 插件，在 `init()` 时可按自家集群实测数据就地改写！',
    what=(
        '以前外部 Tuner 只能在每次集合入队时通过 `getCollInfo()` 逐条覆写决策；'
        '而很多时候集群只是某类硬件链路延迟或某代 GPU 的单通道带宽与 NCCL 默认假设不同。'
        'v5 把 NCCL 内部调优模型（`src/graph/tuning.cc`）的 7 张核心经验表打包进 `ncclTunerConstants_v5_t` 交给插件 `init()`：插件只需按实测值校准表项，后续所有消息大小、所有集合自动全局受益！'
    ),
    life='在 `ncclTuner_v5_t::init()` 中作为 InOut 参数传入，由插件可选修改后写回 NCCL 通信器调优模型。',
    m={
        'baseLatencies': '二维数组（`double[7][3]`，`[算法][协议]`），各集合算法 × 协议（Simple/LL/LL128）的基础软件启动延迟（微秒）。',
        'hwLatencies': '三维数组（`double[3][7][3]`，`[硬件链路][算法][协议]`），不同物理互联（NVLink / PCIe / NET）叠加在算法 × 协议上的硬件跳延迟。',
        'llMaxBws': '二维数组（`double[4][3]`，`[计算能力代际][集群规模档位]`），LL 低延迟协议的峰值带宽上限经验表。',
        'perChMaxRingLL128Bws': '二维数组（`double[4][3]`），Ring + LL128 组合的单通道最大带宽经验表。',
        'perChMaxTreeLL128Bws': '二维数组（`double[4][3]`），Tree + LL128 组合的单通道最大带宽经验表。',
        'perChMaxTreeBws': '二维数组（`double[4][3]`），Tree + Simple 组合的单通道最大带宽经验表。',
        'perChMaxNVLSTreeBws': '二维数组（`double[4][3]`），NVLS-Tree 混合多播树算法的单通道最大带宽经验表。',
    },
)

N[1013] = dict(
    expect='ncclTuner_v5_t',
    zh='集合算法调优插件虚表（Tuner v5 旗舰版）',
    key=True,
    brief='NCCL 2.28 最新 Tuner 插件导出函数表（导出符号 `ncclTunerPlugin_v5`，由 [[env:NCCL_TUNER_PLUGIN]] 加载）：既可在 `init` 直接校准代价模型常量表，又可在每次集合规划时通过 `collCostTable` 精细调控算法、协议与通道数！',
    what=(
        '当第 4 章规划器（`src/enqueue.cc`）为每个集合任务计算完“算法 × 协议”二维预测耗时表 `collCostTable` 后，就会调用 `comm->tuner->getCollInfo()`：\n'
        '- 插件可以直接把期望选中的 `(algo, proto)` 耗时改成极小值（或把不想选的设为 `-1.0`，即 `NCCL_ALGO_PROTO_IGNORE`），并可同时覆写推荐通道数 `*nChannels`；\n'
        '- 若回调返回非 `ncclSuccess`，NCCL 自动优雅回退默认内置调优模型，绝不影响正确性！\n\n'
        '**v5 旗舰版相对 v4 的核心升级**：`init()` 新增 `commId`、[[ncclNvlDomainInfo_v5_t]] 与可读写 [[ncclTunerConstants_v5_t]]，且析构回调由 `destroy` 统一更名为 `finalize`。'
    ),
    life='由 `src/plugin/tuner.cc` 按 v5→v4→v3→v2 探测加载并挂到 [[ncclComm]] 上，每个通信器独立调用 `init()` 和 `finalize()`。',
    m={
        'name': 'Tuner 插件名称字符串（`const char*`），用于日志与调优追踪。',
        'init': '通信器级初始化回调（`init(void** ctx, uint64_t commId, size_t nRanks, size_t nNodes, ncclDebugLogger_t logFunction, ncclNvlDomainInfo_v5_t* nvlDomainInfo, ncclTunerConstants_v5_t* constants)`）：接收通信器拓扑与 NVLink 域信息，输出私有 `ctx` 并可就地校准 `constants` 模型表。',
        'getCollInfo': '集合调优核心回调（`getCollInfo(context, collType, nBytes, numPipeOps, float** collCostTable, numAlgo, numProto, regBuff, int* nChannels)`）：输入集合类型、字节数、组内并发操作数及是否启用缓冲注册 `regBuff`，就地调整二维耗时表 `collCostTable` 并可选指定通道数 `*nChannels`。',
        'finalize': 'v5 反初始化回调（`finalize(void* context)`，替代旧版 `destroy`）：释放该通信器对应的 Tuner 上下文与配置表（如 [[env:NCCL_TUNER_CONFIG_FILE]] 解析缓存）。',
    },
)

N[1010] = dict(
    expect='ncclTuner_v4_t',
    zh='集合算法调优插件虚表（Tuner v4）',
    brief='v4 ABI 的 Tuner 插件函数表：在 v3 代价表接口基础上为 `getCollInfo()` 新增 `regBuff` 参数，让插件感知用户缓冲是否已零拷贝注册！',
    what=(
        '**v4 相对 v3 的演进**：`getCollInfo()` 增加了 `int regBuff` 输入标志（反映该集合是否命中第 14 章用户显存零拷贝注册 UBR，因为零拷贝下 NVLS/CollNet 的性价比曲线与常规路径显著不同）；'
        '尚无 v5 的 `commId`、`nvlDomainInfo`、`constants` 模型表，销毁函数仍叫 `destroy`。'
    ),
    life='由 `getNcclTuner_v4()` 加载并通过适配层包装为统一的 `ncclTuner_t`（v5）。',
    m={
        'name': 'Tuner 插件名称字符串（`const char*`）。',
        'init': 'v4 初始化回调（`init(size_t nRanks, size_t nNodes, ncclDebugLogger_t logFunction, void** context)`）：仅接收总 Rank 数、节点数与日志函数。',
        'getCollInfo': 'v4 调优回调（`getCollInfo(context, collType, nBytes, numPipeOps, collCostTable, numAlgo, numProto, regBuff, nChannels)`）：支持就地修改二维 `collCostTable` 并依据 `regBuff`（是否用户注册缓冲）与通道数调优。',
        'destroy': 'v4 销毁回调（`destroy(void* context)`），释放插件为本通信器分配的上下文。',
    },
)

N[1009] = dict(
    expect='ncclTuner_v3_t',
    zh='集合算法调优插件虚表（Tuner v3）',
    brief='v3 ABI 的 Tuner 插件函数表：首次放弃 v2 的硬编码单输出参数，革命性引入 `float** collCostTable` 二维代价表接口！',
    what=(
        '**v3 相对 v2 的里程碑变革**：不再要求插件脱离 NCCL 盲目输出单个 `(algorithm, protocol)`，'
        '而是由 NCCL 先算出所有合法 `(algo, proto)` 组合的预测耗时矩阵 `collCostTable`（不可用项标为 `-1.0`）交给插件就地覆写或微调，显著提升多算法共存下的安全性与可扩展性！'
        '与 v4 的唯一差别是尚无 `regBuff` 参数。'
    ),
    life='由 `getNcclTuner_v3()` 加载并适配为统一 `ncclTuner_t`。',
    m={
        'name': 'Tuner 插件名称字符串（`const char*`）。',
        'init': 'v3 初始化回调（`init(size_t nRanks, size_t nNodes, ncclDebugLogger_t logFunction, void** context)`）。',
        'getCollInfo': 'v3 调优回调（`getCollInfo(context, collType, nBytes, numPipeOps, collCostTable, numAlgo, numProto, nChannels)`）：通过修改 `collCostTable` 与 `*nChannels` 影响集合决策。',
        'destroy': 'v3 销毁回调（`destroy(void* context)`），清理上下文资源。',
    },
)

N[1008] = dict(
    expect='ncclTuner_v2_t',
    zh='集合算法调优插件虚表（Tuner v2 经典基线）',
    brief='NCCL 2.28.9 仍向下兼容的最早 Tuner ABI：由插件根据 `collNetSupport` / `nvlsSupport` 直接输出选定的 `*algorithm`、`*protocol` 与 `*nChannels`。',
    what=(
        '**v2 经典基线特点**：尚无二维 `collCostTable` 代价表；`getCollInfo()` 直接接收 `collNetSupport` 和 `nvlsSupport` 两个布尔支持标志，'
        '插件通过指针直接写出 `algorithm` 与 `protocol`（规则要求二者要么同时设置、要么同时留空由 NCCL 自动选择），由适配层翻译成 v5 的代价表语义。'
    ),
    life='由 `getNcclTuner_v2()` 加载并适配为统一 `ncclTuner_t`。',
    m={
        'name': 'Tuner 插件名称字符串（`const char*`）。',
        'init': 'v2 初始化回调（`init(size_t nRanks, size_t nNodes, ncclDebugLogger_t logFunction, void** context)`）。',
        'getCollInfo': 'v2 调优回调（`getCollInfo(context, collType, nBytes, collNetSupport, nvlsSupport, numPipeOps, int* algorithm, int* protocol, int* nChannels)`）：直接覆写算法、协议与通道数。',
        'destroy': 'v2 销毁回调（`destroy(void* context)`），释放插件上下文。',
    },
)

N[1102] = dict(
    expect='匿名枚举@tuner.cc:27',
    zh='Tuner 插件加载状态三态枚举',
    brief='`src/plugin/tuner.cc` 内部静态变量 `status` 的取值枚举，控制外部 Tuner `.so`（由 [[env:NCCL_TUNER_PLUGIN]] 指定）只探测加载一次并支持回退复用网络插件库中的 Tuner 符号！',
    what='与 `profiler.cc` 完全对称：按 v5→v4→v3→v2 依次探测，若未单独指定或打开独立 Tuner 库，则尝试调用 `ncclGetNetPluginLib(ncclPluginTypeTuner)` 从已加载的网络插件 `.so` 中寻找打包在一起的 Tuner 符号！',
    life='仅在 `src/plugin/tuner.cc` 内部维护单例加载状态与引用计数。',
    m={
        'tunerPluginLoadFailed': '值为 `-1`，显式设为 `"none"` 或未发现受支持的 Tuner 插件，后续通信器直接使用 NCCL 内置调优器。',
        'tunerPluginLoadReady': '值为 `0`，初始待加载态（所有通信器释放后重新回到此态）。',
        'tunerPluginLoadSuccess': '值为 `1`，已成功加载并缓存 `tunerSymbol`，后续通信器直接绑定并递增 `tunerPluginRefCount`。',
    },
)
