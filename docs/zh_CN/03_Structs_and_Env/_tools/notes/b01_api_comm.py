# -*- coding: utf-8 -*-
"""b01_api_comm：第 1 章（公开 API 类型与通用枚举）+ 第 2 章（通信器周边，不含 ncclComm 本体）。
严格对照 NCCL 2.28.9 源码（src/nccl.h.in、src/include/nccl_common.h、src/include/comm.h、
src/include/group.h、src/group.cc、src/init.cc、src/enhcompat.cc）核实编写。"""

CHAPTER_INTRO = {
    'C01': (
        '这一章是**整本手册的起点**：收录所有**用户写代码时直接接触的公开 API 类型**（定义在 `src/nccl.h.in`，编译后生成 `nccl.h`），'
        '以及 NCCL 内部与插件共用的**基础通用枚举**（定义在 `src/include/nccl_common.h`）。\n\n'
        '如果你是第一次读 NCCL 源码，只需要先记住三个最核心的概念：\n'
        '- **rank（进程/GPU 编号）**：参加同一场多卡通信的每块 GPU 在通信组里的编号，从 `0` 到 `nRanks - 1`。\n'
        '- **通信器（Communicator，[[ncclComm]]）**：代表“一场多卡通信的群聊”。用户手里拿到的 `ncclComm_t` 就是指向 `ncclComm` 的指针。\n'
        '- **集合通信（Collective）**：所有 rank 一起参与的数据搬运或计算，例如 `AllReduce`（全部求和再发给所有人）、`AllGather`（每人把自己的那份拼成完整一份给所有人）。\n\n'
        '**这一章里各类型的关系：**\n'
        '- 建群之前：rank 0 先调用 `ncclGetUniqueId()` 拿一张“群号门票”[[ncclUniqueId]]，通过 MPI 或网络分发给所有人；如果想定制行为（非阻塞、限制线程块数、选网卡等），再填一张“配置单”[[ncclConfig_v22800|ncclConfig_t]]。\n'
        '- 调用集合通信时：用户通过 [[ncclDataType_t]] 指定元素类型（如 FP16、BF16、FP8）、通过 [[ncclRedOp_t]] 指定归约运算（求和、求平均、自定义乘法等）；自定义运算的标量放哪由 [[ncclScalarResidence_t]] 说明；NCCL 内部则用 [[ncclFunc_t]] 统一标记本次是哪种通信操作。\n'
        '- 每次调用结束后：所有 API 都返回 [[ncclResult_t]] 表示成功、出错或“仍在后台进行中”。若只想做耗时估算而不真执行，可通过 `ncclGroupSimulateEnd()` 取回 [[ncclSimInfo_v22200|ncclSimInfo_t]]。\n'
        '- 调试与监控：日志的详略程度与模块过滤分别由 [[ncclDebugLogLevel]] 和 [[ncclDebugLogSubSys]] 控制；网络插件向性能剖析器上报事件时使用 `nccl_common.h` 中的网络事件操作枚举。\n\n'
        '**建议阅读顺序：** [[ncclUniqueId]] → [[ncclConfig_v22800|ncclConfig_t]] → [[ncclResult_t]] → [[ncclDataType_t]] / [[ncclRedOp_t]] → [[ncclFunc_t]] → 其余枚举。'
    ),
    'C02': (
        '这一章聚焦 **CPU（Host）侧管理“通信器生命周期”和“Group 批量提交/异步执行”的核心结构体**。\n\n'
        '在 NCCL 里，通信器的主角是庞大的 [[ncclComm]]（下一批 `b02_ncclcomm_reg` 专门精讲）。但在真正读懂 `ncclComm` 之前，必须先认识它身边的“左膀右臂”——也就是本批次覆盖的通信器周边结构：\n'
        '- **资源共享中心** [[ncclSharedResources]]：当你用 `ncclCommSplit` 或 `ncclCommShrink` 从父通信器拆出子通信器并开启资源共享时，父子通信器共用同一份底层通道连接、内部 CUDA 流、Proxy 代理线程和 GIN 状态，大幅节省显存与建连开销。\n'
        '- **Group 与异步任务引擎** [[ncclAsyncJob]] 与 [[ncclGroupJob]]：NCCL 允许在 `ncclGroupStart()` 与 `ncclGroupEnd()` 之间批量提交多个操作（包括单进程管多张卡时的多次 `ncclCommInitRank`、多个通信器的集合通信、对称内存注册等）。NCCL 把需要并发执行或非阻塞执行的工作封装成“异步任务”挂进队列，由后台 pthread 线程推进；[[ncclGroupJobState]] 记录每个任务的运行/完成/回收状态。\n'
        '- **具体异步任务子类**（C 语言风格“首成员放 `base` 实现继承”）：初始化/拆分/收缩通信器用 [[ncclCommInitRankAsyncJob]]，优雅结束/销毁/中止用 [[ncclCommFinalizeAsyncJob]]，撤销通信器用 [[ncclCommRevokeAsyncJob]]，Group 结尾预建连与对称内存注册用 [[ncclPreconnectJob]]、[[ncclPrepareTasksAndCollPreconnectJob]]、[[ncclGroupSymmetricJob]]。\n'
        '- **初始化握手与拓扑归位辅助结构**：[[graphInfo]] 和 [[allGatherInfo]] 仅在 `initTransportsRank()` 内部临时使用，让所有 rank 交换各自的拓扑搜索结果并对齐；[[commSplitInfo]] 用于拆分通信器时交换 `(color, key)`；[[ncclNodeRanks]] 与 [[cliqueInfo]] 分别记录每个物理节点、每个 MNNVL（多节点 NVLink）域内包含哪些 rank。\n'
        '- **资源回收与回调机制**：[[ncclDestructor]] 负责在通信器销毁时按清单逐项释放内存；[[ncclCommCallback]] 与 [[ncclCommEventCallback]] 负责在后台任务或 GPU 事件完成后异步执行清理回调；[[ncclUserRedOp]] 存放用户自定义的归约算子；[[ncclGraphHelperResources]] 与 [[helperThreadState]] 是旧版 CUDA Graph 清理线程遗留在头文件中的定义；[[cudaError_t]]（`enhcompat.cc`）则是静态库兼容旧版 CUDA Runtime 的弱符号补丁。\n\n'
        '**建议阅读顺序：** [[ncclSharedResources]] → [[ncclAsyncJob]] → [[ncclGroupJob]] → [[ncclCommInitRankAsyncJob]] → [[ncclNodeRanks]] / [[cliqueInfo]] → [[ncclDestructor]] / [[ncclCommCallback]] → 其余辅助结构。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# C01: src/include/nccl_common.h & src/nccl.h.in (12 types)
# ==============================================================================

N[681] = dict(
    expect='ncclDebugLogLevel',
    zh='调试日志级别',
    brief='控制 NCCL 打印日志的“详略程度”，决定哪些级别的消息会被输出。',
    what=(
        'NCCL 在源码各处用 `WARN(...)`、`INFO(...)`、`TRACE(...)` 等宏输出运行信息，它们最终都会调用 `ncclDebugLog()`（`src/debug.cc`），'
        '并传入本枚举值来标明这条日志有多重要。\n\n'
        '运行时用户通过环境变量 [[env:NCCL_DEBUG]] 选择全局阈值（例如设为 `INFO` 时，会打印 `VERSION`、`WARN`、`INFO`，但不打印更啰嗦的 `TRACE`）。'
        '同时，它也是外部插件日志回调函数 `ncclDebugLogger_t` 的第一个参数类型，让网络/调优/剖析插件能沿用 NCCL 统一的日志系统。'
    ),
    life='进程首次调用 NCCL 日志初始化 `ncclDebugInit()`（`src/debug.cc`）时，根据 [[env:NCCL_DEBUG]] 解析为全局变量 `ncclDebugLevel`；此后每次打日志都会拿消息级别与全局阈值比对。',
    analogy='就像手机通知的免打扰级别：设为“静默（NONE）”啥也不弹；设为“警告（WARN）”只弹出错提醒；设为“详情（INFO）”能看到建连、选算法等关键步骤；设为“追踪（TRACE）”连每次函数进出都会刷屏。',
    m={
        'NCCL_LOG_NONE': (
            '数值 `0`：**完全关闭日志输出**（默认状态）。只要不设置 [[env:NCCL_DEBUG]]，NCCL 正常运行期间保持静默，连错误警告也不打印到终端。'
        ),
        'NCCL_LOG_VERSION': (
            '数值 `1`：**只打印 NCCL 版本号与 CUDA 驱动/运行时版本信息**。对应 `NCCL_DEBUG=VERSION`，适合只想确认实际加载的是哪份 `libnccl.so`、不想被日志刷屏的场景。'
        ),
        'NCCL_LOG_WARN': (
            '数值 `2`：**打印所有警告和错误信息**（对应源码里的 `WARN(...)` 宏及 `NCCL_DEBUG=WARN`）。注意：在 `src/debug.cc` 中，如果开启了 [[env:NCCL_WARN_ENABLE_DEBUG_INFO]]，触发一次 `WARN` 后还会自动把日志级别提升到 `NCCL_LOG_INFO`，方便事后排障。'
        ),
        'NCCL_LOG_INFO': (
            '数值 `3`：**打印常规运行信息**（对应源码里的 `INFO(...)` 宏及 `NCCL_DEBUG=INFO`）。这是排查通信问题的最常用级别，会结合 [[ncclDebugLogSubSys]] 掩码输出初始化、拓扑、环境变量、建连等关键信息。'
        ),
        'NCCL_LOG_ABORT': (
            '数值 `4`：**致命错误中止级别**（对应 `NCCL_DEBUG=ABORT`）。处于该级别时，一旦发生致命错误，NCCL 会在打印错误信息后直接调用 `abort()` 终止进程并尝试产生 core dump，方便用 gdb 抓现场。'
        ),
        'NCCL_LOG_TRACE': (
            '数值 `5`：**最详细的追踪日志**（对应 `TRACE(...)` / `TRACE_CALL(...)` 宏及 `NCCL_DEBUG=TRACE`）。连每次 API 调用、Proxy 轮询步骤、每次收发包状态都会打印，日志量极大且明显拖慢速度，仅在深度定位死锁或卡顿时开启（需配合编译期开启 `ENABLE_TRACE`）。'
        ),
    },
)

N[682] = dict(
    expect='ncclDebugLogSubSys',
    zh='调试日志子系统掩码',
    brief='用“按位或（bitmask）”挑选要打印哪几个模块的日志，避免无关日志刷屏。',
    what=(
        'NCCL 内部模块众多（初始化、拓扑、网络、代理线程、显存注册等）。如果开了 `INFO` 或 `TRACE` 就把所有模块全打印出来，日志会瞬间淹没屏幕。\n\n'
        '因此本枚举把每个子系统分配成**单独的一个二进制位**（`0x1`、`0x2`、`0x4`……）。源码里写 `INFO(NCCL_NET, ...)` 表示“这条日志属于网络模块”；'
        '用户通过环境变量 [[env:NCCL_DEBUG_SUBSYS]] 填写逗号分隔的模块名（如 `INIT,NET,GRAPH`），`ncclDebugInit()`（`src/debug.cc`）会把它们按位或拼成 64 位掩码 `ncclDebugMask`（未设置时默认 `NCCL_INIT | NCCL_BOOTSTRAP | NCCL_ENV`）。'
        '只有 `(msgFlags & ncclDebugMask) != 0` 的日志才会真正输出。'
    ),
    life='在 `ncclDebugInit()`（`src/debug.cc:48-130`）解析 [[env:NCCL_DEBUG_SUBSYS]] 得到全局位掩码；之后贯穿整个进程生命周期用于过滤每一条 `INFO` / `TRACE` 日志。',
    example='设置 `NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=INIT,ENV,NET` 时，掩码就是 `0x1 | 0x80 | 0x10 = 0x91`，只会看到初始化、生效的环境变量和网络建连日志。',
    sections={
        'NCCL_INIT': '① 核心流程与通信操作',
        'NCCL_P2P': '② 传输方式与底层互联',
        'NCCL_GRAPH': '③ 拓扑、调优与配置',
        'NCCL_ALLOC': '④ 内存、注册、追踪与诊断',
    },
    m={
        'NCCL_INIT': '位掩码 `0x1`：**通信器初始化与销毁**模块（`init.cc`、`channel.cc` 等）。记录每个 rank 的设备号、PCI Bus ID、建环/建树结果以及初始化耗时，是默认开启的三个子系统之一。',
        'NCCL_COLL': '位掩码 `0x2`：**集合通信调度与执行**模块（`enqueue.cc`、`collectives.cc` 等）。记录每次 `AllReduce`/`AllGather` 等选用的算法、协议、通道数和工作批次。',
        'NCCL_P2P': '位掩码 `0x4`：**机内点对点（P2P）传输**模块（`transport/p2p.cc`）。记录 GPU 之间是否走 NVLink/PCIe 直接读写、是否使用 CUDA IPC 或 cuMem 句柄。',
        'NCCL_SHM': '位掩码 `0x8`：**共享内存（Shared Memory）传输**模块（`transport/shm.cc`、`misc/shmutils.cc`）。当同机两块 GPU 无法直连 P2P 时，会借道主机内存 `/dev/shm` 中转，此位输出其建连与缓冲信息。',
        'NCCL_NET': '位掩码 `0x10`：**跨机网络传输**模块（`transport/net.cc`、`net_ib.cc`、`net_socket.cc`、`plugin/net.cc` 等）。记录选了哪个网络插件（IB/RoCE/Socket）、发现哪些网卡（HCA）、GID 索引、QP 建连与 GDRDMA 状态。',
        'NCCL_GRAPH': '位掩码 `0x20`：**硬件拓扑发现与图搜索**模块（`src/graph/`）。记录 PCIe 树探测、NVLink 连接、网卡亲和性，以及搜索 Ring/Tree/CollNet 通道路径的过程。',
        'NCCL_TUNING': '位掩码 `0x40`：**性能模型与算法/协议自动调优**模块（`graph/tuning.cc`、`plugin/tuner.cc`）。记录不同消息大小下各算法（Ring/Tree/NVLS）与协议（LL/LL128/Simple）的估算延迟、带宽及最终选择结果。',
        'NCCL_ENV': '位掩码 `0x80`：**环境变量读取与覆盖**模块（`misc/param.cc`、`init.cc`）。打印哪些 `NCCL_*` 环境变量被读取并生效、哪些非法值被回退到默认，是默认开启的三个子系统之一。',
        'NCCL_ALLOC': '位掩码 `0x100`：**内存与显存分配**模块（`allocator.cc`、`misc/utils.cc` 等）。记录 NCCL 申请/释放主机内存、GPU 显存、cuMem 物理内存块的细节，排查 OOM 时很有用。',
        'NCCL_CALL': '位掩码 `0x200`：**公开 API 调用追踪**模块（配合 `TRACE_CALL(...)` 宏）。在 `NCCL_DEBUG=TRACE` 下打印每次用户调用 `ncclAllReduce`、`ncclGroupStart` 等 API 的参数（指针、元素数、数据类型、stream 等）。',
        'NCCL_PROXY': '位掩码 `0x400`：**Proxy 代理线程**模块（`proxy.cc`）。记录 CPU 后台代理线程收到的 RPC 控制消息、推进网络/SHM 传输的进度与状态，定位跨机通信 hang（卡死）时非常关键。',
        'NCCL_NVLS': '位掩码 `0x800`：**NVLink Sharp（NVLS）**硬件多播/交换机内归约模块（`transport/nvls.cc`）。记录 NVSwitch 多播组（Multicast Object）创建、成员绑定及显存映射情况（Hopper 及以上架构支持）。',
        'NCCL_BOOTSTRAP': '位掩码 `0x1000`：**Bootstrap 引导网络**模块（`bootstrap.cc`）。在真正的高速数据通道建好之前，各 rank 先用 TCP Socket 互相交换地址信息；此位输出引导阶段建连日志，是默认开启的三个子系统之一。',
        'NCCL_REG': '位掩码 `0x2000`：**用户缓冲区注册（Buffer Registration）**模块（`register/`）。记录 `ncclCommRegister` / CUDA Graph 自动注册 / 对称内存窗口注册是否命中缓存、走 IPC 还是网络 MR（Memory Region）注册。',
        'NCCL_PROFILE': '位掩码 `0x4000`：**性能剖析器（Profiler）插件**模块（`plugin/profiler.cc`）。记录 Profiler 插件的加载、版本协商与事件回调状态。',
        'NCCL_RAS': '位掩码 `0x8000`：**RAS（可靠性、可用性与可服务性）子系统**模块（`src/ras/`）。记录集群健康监控线程、故障排查客户端连接与状态汇总日志。',
        'NCCL_ALL': '位掩码 `~0`（所有二进制位全为 1）：**打开全部子系统**。对应 `NCCL_DEBUG_SUBSYS=ALL`，会把上面所有模块的日志全部放行。',
    },
)

N[683] = dict(
    expect='匿名枚举@nccl_common.h:49',
    zh='网络插件剖析事件操作码',
    brief='网络插件回调 NCCL Profiler 时，用来指明“开始 / 停止 / 更新”一个网络事件的操作类型。',
    what=(
        'NCCL 2.23+ 支持外部 Profiler（性能剖析）插件，用来精确绘制每次通信的时间线（类似 Nsight Systems）。'
        '网络传输层（如自带的 `net_ib.cc`、`net_socket.cc` 或第三方网络插件）在底层发送一个 QP（Queue Pair，队列对）或 Socket 数据包时，'
        '并不知道上层 Profiler 插件的实现细节，而是统一调用 NCCL 传入的回调函数 `ncclProfilerCallback_t`（实际指向 `ncclProfilerCallback()`，`src/plugin/profiler.cc:687`），'
        '并通过本枚举作为 `type` 参数告诉 NCCL 要对事件句柄做什么操作。'
    ),
    life='网络插件（如 `src/transport/net_ib.cc:2170,2492`、`src/transport/net_socket.cc:257,263`）在发起或完成底层收发请求时作为实参传入 `ncclProfilerCallback()`，再由 `src/plugin/profiler.cc` 转发给外部 Profiler 插件的 `startEvent` / `recordEventState` / `stopEvent`。',
    m={
        'ncclProfilerNetEventStart': (
            '数值 `0`：**开始记录一个新的网络插件事件**。`ncclProfilerCallback()`（`src/plugin/profiler.cc:689`）收到后会检查 `ncclProfileNetPlugin` 掩码是否激活，若是则组装 `ncclProfilerEventDescr_t`（关联父事件 `stepEventHandle` 与插件扩展数据 `extData`），调用插件的 `startEvent()` 并通过 `eHandle` 返回事件句柄。'
        ),
        'ncclProfilerNetEventStop': (
            '数值 `1`：**结束一个已开始的网络插件事件**。`ncclProfilerCallback()`（`src/plugin/profiler.cc:701`）直接调用插件的 `stopEvent(*eHandle)`，给该网络传输事件打上结束时间戳。例如 IB 收到完成队列（CQE）通知或 Socket 收发完毕时调用。'
        ),
        'ncclProfilerNetEventUpdate': (
            '数值 `2`：**更新进行中事件的状态或附加数据，但不结束事件**。`ncclProfilerCallback()`（`src/plugin/profiler.cc:703`）把 `extData` 填进 `ncclProfilerEventStateArgs_t`，调用插件的 `recordEventState(*eHandle, ncclProfilerNetPluginUpdate, &args)` 记录中间里程碑。'
        ),
        'ncclProfilerNetEventUpdateAndStop': (
            '数值 `3`：**先更新事件的附加数据，紧接着立即结束该事件**。相当于一次调用里连续执行 `recordEventState(..., ncclProfilerNetPluginUpdate, ...)` 和 `stopEvent(*eHandle)`（`src/plugin/profiler.cc:707-711`），减少插件回调次数。'
        ),
    },
)

N[684] = dict(
    expect='ncclFunc_t',
    zh='通信操作类型枚举',
    brief='NCCL 内部用来统一标识“本次要做哪一种集合通信或点对点操作”的编号。',
    key=True,
    what=(
        '用户在外部调用的是一个个不同的 C 函数（`ncclAllReduce()`、`ncclBroadcast()`、`ncclSend()`、`ncclAlltoAll()` 等）。'
        '进入 NCCL 内部后，这些函数都会先打包成统一的 [[ncclInfo]] / [[ncclTaskColl]] / [[ncclTaskP2p]]，其中用 `ncclFunc_t` 来标明“这究竟是哪种操作”。\n\n'
        '注意源码第 58 行有一个容易混淆的宏 `#define NCCL_NUM_FUNCTIONS 5`：前 5 个（`0~4`：Broadcast、Reduce、AllGather、ReduceScatter、AllReduce）是传统的核心集合通信，'
        '很多调优表（如 `comm->latencies[NCCL_NUM_FUNCTIONS][...]`）和 GPU kernel 模板表都按前 5 个建索引；'
        '而 `SendRecv`/`Send`/`Recv` 走点对点路径，`AlltoAll`/`Scatter`/`Gather` 在 `src/enqueue.cc:2585` 中会视情况走对称内存/CE 路径或拆解成一组 P2P 的 `Send`/`Recv` 任务。'
    ),
    life='由 `src/collectives.cc` 中各个公开 API 入口赋值进 `info.coll`，在 `src/enqueue.cc` 入队、调优、生成 [[ncclDevWorkColl]] / [[ncclDevWorkP2p]] 时一路传递到 GPU kernel 和 Profiler/Tuner 插件。',
    sections={
        'ncclFuncBroadcast': '① 五大基础集合通信（0~4，计入 NCCL_NUM_FUNCTIONS）',
        'ncclFuncSendRecv': '② 点对点通信（5~7）',
        'ncclFuncAlltoAll': '③ 扩展集合通信与计数哨兵（8~11）',
    },
    m={
        'ncclFuncBroadcast': (
            '数值 `0`：**广播（Broadcast）**。由指定的 `root` rank 把一份数据原样复制给通信器里的所有其他 rank。常用于训练开始前把 rank 0 的模型初始权重同步给全部 GPU。'
        ),
        'ncclFuncReduce': (
            '数值 `1`：**归约到单点（Reduce）**。把所有 rank 的数据按指定 [[ncclRedOp_t]]（如求和、取最大）合并，但最终结果只存到指定的 `root` rank 上。'
        ),
        'ncclFuncAllGather': (
            '数值 `2`：**全收集（AllGather）**。每个 rank 贡献自己的一小块数据（长度为 `count`），结束后每个 rank 都会拿到按 rank 顺序拼接好的完整大数组（总长度 `nRanks * count`）。在 ZeRO/FSDP 分布式训练中用来在前向传播前拼出完整参数。'
        ),
        'ncclFuncReduceScatter': (
            '数值 `3`：**归约并散射（ReduceScatter）**。先对所有 rank 的整份数据进行归约（如求和），再把结果均分成 `nRanks` 份，rank `i` 只保留第 `i` 份。它和 `AllGather` 恰好互为逆向搭配，两者连起来等价于一次 `AllReduce`。'
        ),
        'ncclFuncAllReduce': (
            '数值 `4`：**全归约（AllReduce）**。分布式训练最常用的操作：把所有 rank 的数据做归约（如梯度求和/求平均），并且让**每一个 rank** 都得到相同的最终结果。'
        ),
        'ncclFuncSendRecv': (
            '数值 `5`：**点对点收发 kernel 类别（SendRecv）**。GPU 侧负责执行点对点通信的统一设备端模板类型（见 `src/device/sendrecv.h` 的 [[RunWorkBatch]] 的 `ncclFuncSendRecv` 特化），Host 侧提交的成组 `Send`/`Recv` 最终由它统一调度执行。'
        ),
        'ncclFuncSend': (
            '数值 `6`：**点对点发送（Send）**。对应 `ncclSend()` API：本 rank 把一段数据发给指定的目标 `peer` rank，需与对端的 `ncclRecv()` 配对使用（通常放在同一组 `ncclGroupStart/End` 中以并发推进并避免死锁）。'
        ),
        'ncclFuncRecv': (
            '数值 `7`：**点对点接收（Recv）**。对应 `ncclRecv()` API：本 rank 从指定的源 `peer` rank 接收一段数据到 `recvbuff`，与对端的 `ncclSend()` 配对。'
        ),
        'ncclFuncAlltoAll': (
            '数值 `8`：**全对全交换（AlltoAll）**。每个 rank 把发送缓冲切成 `nRanks` 块，第 `j` 块发给 rank `j`，同时从每个 rank `i` 收回对方切给自己的那一块。MoE（混合专家模型）中按 token 路由分发到不同专家 GPU 时大量使用。'
        ),
        'ncclFuncScatter': (
            '数值 `9`：**散射（Scatter）**。由 `root` rank 把一大段数据切成 `nRanks` 份，第 `i` 份单独发给 rank `i`（不同于 Broadcast 把同一份发给所有人）。在 `src/enqueue.cc:2600` 中若未走特殊路径，会被展开为 `root` 向各 rank 的 `p2pTaskAppend` 发送及各 rank 的接收。'
        ),
        'ncclFuncGather': (
            '数值 `10`：**收集到单点（Gather）**。`Scatter` 的逆操作：所有 rank 各自把自己的数据发给 `root` rank，由 `root` 按 rank 顺序拼成完整数组（不同于 AllGather 每个人都拿一份完整结果）。'
        ),
        'ncclNumFuncs': (
            '数值 `11`：**通信操作枚举的总个数（哨兵值）**。不是一种真实操作，用来做数组长度边界或合法性校验（判断 `func` 落在 `0` 到 `ncclNumFuncs - 1` 之间）。'
        ),
    },
)

N[1720] = dict(
    expect='ncclUniqueId',
    zh='通信器唯一标识（入场券）',
    brief='一个 128 字节的不透明数据块，用来让不同进程/机器上的 GPU 找到彼此并组建同一个通信器。',
    key=True,
    what=(
        '在分布式程序刚启动时，多台机器上的多个进程互不知道对方的 IP 地址和端口号，也就没法直接建连接。\n\n'
        'NCCL 用 `ncclUniqueId` 解决“第一次怎么碰头”的问题：通常先由 rank 0 调用 `ncclGetUniqueId(&id)` 生成这份 128 字节的数据，'
        '用户代码再通过外部手段（例如 `MPI_Bcast`、PyTorch 的 TCPStore、共享文件等）把它原样发给所有参与的 rank；'
        '随后所有 rank 带着同一份 `id`、各自的 `myrank` 和总人数 `nranks` 调用 `ncclCommInitRank()`，就能连到同一个引导服务器完成握手。\n\n'
        '在源码内部（`src/init.cc:158`、`src/bootstrap.cc`），这 128 字节其实按内存布局存放着一个 [[ncclBootstrapHandle]]（包含随机魔数 `magic` 以及 root 监听线程的 `union ncclSocketAddress addr`），'
        '源码用 `static_assert` 保证 `sizeof(struct ncclBootstrapHandle)` 不超过 `sizeof(ncclUniqueId)`（128 字节），确保一定装得下。'
        '另外，在 `ncclCommInitRankScalable()` 中还可以一次传入多个 `ncclUniqueId` 以支持多 root 并发引导，加速超大规模集群初始化。'
    ),
    life='由用户栈上或堆上定义变量，通过 `ncclGetUniqueId()` 写入内容（该函数同时会在后台启动 bootstrap root 监听线程）；随后传给 `ncclCommInitRank*()`，NCCL 内部会把它拷贝到 [[ncclCommInitRankAsyncJob.commId]]（保证内存对齐并支持异步初始化），并对其做哈希算出 `comm->commHash`。',
    analogy='就像一场线上会议的“加密会议号 + 会议室地址”。主持人先点“创建会议”拿到这串会议号，发到微信群里；所有参会者输入同一个会议号，就能自动连进同一个房间。',
    m={
        'internal': (
            '长度固定为 `NCCL_UNIQUE_ID_BYTES`（`128` 字节）的原始字节数组。对用户来说是**完全不透明的黑盒**：用户只需把它当作 128 字节二进制数据原样广播，不要修改也不要解析里面的内容。'
            '在 NCCL 内部，它既会被强转为 `struct ncclBootstrapHandle` 读取引导地址与魔数，也会在 `src/init.cc:1570` 被 `getHash(job->commId->internal, NCCL_UNIQUE_ID_BYTES)` 算成 64 位哈希值 `comm->commHash` 用来唯一标识通信器。'
        ),
    },
)

N[1721] = dict(
    expect='ncclResult_t',
    zh='API 返回码枚举',
    brief='几乎所有 NCCL 公开函数和内部函数的返回值，0 表示成功，非 0 表示错误或“进行中”。',
    key=True,
    what=(
        'NCCL 是 C 风格接口，不抛 C++ 异常，而是统一返回 `ncclResult_t`。\n\n'
        '在 NCCL 源码里随处可见 `NCCLCHECK(expr)` 和 `NCCLCHECKGOTO(expr, ret, label)` 宏：只要某个内部调用返回的不是 `ncclSuccess`（`0`），就立刻向上层返回错误码。'
        '需要特别留意 `ncclInProgress`（`7`）：当通信器配置为**非阻塞模式**（[[ncclConfig_v22800.blocking]] `= 0`）时，API 返回 `ncclInProgress` 并不是出错，而是“后台正在跑，请稍后轮询 `ncclCommGetAsyncError()`”。'
    ),
    life='每一次 NCCL 公开 API 调用和内部子函数调用都会返回它；异步操作（如后台初始化、非阻塞 Group）的结果也会暂存在 [[ncclAsyncJob.result]] 和 `comm->asyncResult` 中。',
    m={
        'ncclSuccess': '数值 `0`：**执行成功**（或对于异步提交的 GPU kernel，表示已成功提交到 CUDA 流中，没有立刻发现错误）。',
        'ncclUnhandledCudaError': '数值 `1`：**调用底层 CUDA API（Runtime 或 Driver API）失败**。常见原因包括显存不足（OOM）、非法设备号、传入的 CUDA 流无效或 GPU 已经发生硬件异常。',
        'ncclSystemError': '数值 `2`：**调用操作系统级函数失败**。例如 `malloc` 内存不足、`pthread_create` 建线程失败、Socket 建连/读写出错、打开 `/dev/shm` 或拓扑文件失败等。',
        'ncclInternalError': '数值 `3`：**NCCL 内部逻辑或自检失败**。通常意味着遇到了预期之外的内部状态、硬件拓扑无法构建合法通信图、网络插件不可用或 NCCL 自身 Bug。',
        'ncclInvalidArgument': '数值 `4`：**用户传入的参数不合法**。例如空指针、`rank` 超出 `[0, nranks-1]`、未用 `NCCL_CONFIG_INITIALIZER` 初始化 [[ncclConfig_v22800|ncclConfig_t]]、无效的数据类型或归约算子等。',
        'ncclInvalidUsage': '数值 `5`：**API 调用方式或时序不合法**。例如在非法的通信器状态下发起通信、跨进程参数不一致、在同一线程里未正确配对 `ncclGroupStart`/`ncclGroupEnd` 等。',
        'ncclRemoteError': '数值 `6`：**远端对端或网络通信故障**。例如对端进程意外崩溃退出、InfiniBand/RoCE 网卡链路断开、网络传输超时（QP error）等，常配合 `ncclCommAbort()` 做容错恢复。',
        'ncclInProgress': '数值 `7`：**异步操作正在后台进行中（不是错误）**。只有当通信器启用非阻塞模式（[[ncclConfig_v22800.blocking]] `= 0`）时才会返回；用户应继续循环调用 `ncclCommGetAsyncError(comm, &state)` 直到 `state` 不再是 `ncclInProgress`。',
        'ncclNumResults': '数值 `8`：**返回码枚举的总数（哨兵值）**，不是一个真实返回值，仅用于边界检查或数组大小定义。',
    },
)

N[1722] = dict(
    expect='ncclConfig_v22800',
    zh='通信器配置结构体',
    brief='创建或拆分通信器时传入的“配置单”（`ncclConfig_t`），用于按通信器粒度定制行为。',
    key=True,
    what=(
        '以前想调整 NCCL 行为，只能设置全局环境变量（影响整个进程里的所有通信器）。'
        '有了 `ncclConfig_t`（在 NCCL 2.28 中实际类型名为 `ncclConfig_v22800`，带版本号后缀以便 ABI 演进），'
        '用户可以在调用 `ncclCommInitRankConfig()`、`ncclCommSplit()` 或 `ncclCommShrink()` 时，为**单个通信器**单独指定阻塞模式、CTA（线程块）数量上下限、网络插件名、是否共享父资源等。\n\n'
        '**使用铁律与优先级（核实自 `src/init.cc:1630-1945`）：**\n'
        '- 定义变量时**必须**用宏初始化：`ncclConfig_t config = NCCL_CONFIG_INITIALIZER;`，否则 `magic` 校验不过直接返回 [[ncclResult_t]] 的 `ncclInvalidArgument`。\n'
        '- 所有未填的整数项默认是 `NCCL_CONFIG_UNDEF_INT`（`INT_MIN`），指针项默认是 `NCCL_CONFIG_UNDEF_PTR`（`NULL`），表示“交给 NCCL 决定”。\n'
        '- **环境变量优先级高于代码里的 config**：`envConfigOverride()`（`src/init.cc:1630`）会检查对应的 `NCCL_*` 环境变量，只要环境变量设了合法值，就会覆盖 `config` 里的同名字段，并打印一条 `NCCL_ENV` 日志提示 `Comm config X reset to NCCL_X=...`。'
    ),
    life='用户在栈上声明并初始化，传入 `ncclCommInitRankConfig` / `ncclCommSplit` / `ncclCommShrink`。`parseCommConfig()`（`src/init.cc:1804`）按 `size` 和 `version` 做前后版本兼容拷贝与参数校验，再经 `envConfigOverride()` 应用环境变量覆盖，最终保存到 `comm->config`；通信器销毁时释放动态拷贝的 `netName`（`src/init.cc:325`）。',
    analogy='就像去餐厅填的“个性化点餐单”：表头印着防伪码和菜单版本（`size`/`magic`/`version`，顾客不能涂改）；下面每道菜的口味可以留空让厨师决定，也可以自己勾选；但如果店长提前发了全店统一规定（环境变量），就会以店长规定为准。',
    example='常见用法：\n- `ncclConfig_t cfg = NCCL_CONFIG_INITIALIZER;`\n- `cfg.blocking = 0;`（启用非阻塞，避免死锁时永久卡死主线程）\n- `cfg.minCTAs = 4; cfg.maxCTAs = 8;`（限制此通信器占用 4~8 个 GPU 线程块，把其余 SM 留给计算）\n- `cfg.splitShare = 1;`（拆分子通信器时复用父通信器的通道与 Proxy 资源）',
    sections={
        'size': '① 版本与防伪头（用户严禁手动修改，由 NCCL_CONFIG_INITIALIZER 自动填入）',
        'blocking': '② 运行模式、GPU 线程块（CTA）与调度控制',
        'netName': '③ 网络插件、流控与通信器标识',
        'splitShare': '④ 通信器拆分/收缩共享与高级特性',
    },
    m={
        'size': '【禁止用户修改】结构体字节大小，由宏 `NCCL_CONFIG_INITIALIZER` 自动填为 `sizeof(ncclConfig_t)`。`parseCommConfig()`（`src/init.cc:1815`）只按 `min(config->size, sizeof(ncclConfig_t))` 拷贝内存，防止老版本用户程序传入更短的结构体时发生越界读取。',
        'magic': '【禁止用户修改】防伪魔数，固定为 `0xcafebeef`。`parseCommConfig()`（`src/init.cc:1818`）会检查该值，如果用户忘记用 `NCCL_CONFIG_INITIALIZER` 初始化，这里不是 `0xcafebeef`，NCCL 会直接报错并返回 `ncclInvalidArgument`。',
        'version': '【禁止用户修改】编译用户程序时所用 `nccl.h` 的版本号（`NCCL_VERSION(major, minor, patch)`）。`parseCommConfig()`（`src/init.cc:1825-1848`）据此判断哪些新字段在老版本里还不存在（如低于 `2.14` 重置 `blocking`，低于 `2.17` 重置 `cgaClusterSize`/`minCTAs`/`maxCTAs`/`netName`，低于 `2.25` 重置 `trafficClass`，低于 `2.27` 重置 `collnetEnable`/`CTAPolicy`/`shrinkShare`/`nvlsCTAs`，低于 `2.28` 重置 `nChannelsPerNetPeer`/`nvlinkCentricSched`），实现向后 ABI 兼容。',
        'blocking': (
            '控制本通信器的 API 是否为**阻塞式**。合法取值：`1` = 阻塞（默认行为，如 `ncclCommInitRank` 等到握手完成才返回）；`0` = 非阻塞（立刻返回 `ncclInProgress`，后台线程推进，用户需轮询 `ncclCommGetAsyncError()`）。'
            '会被环境变量 [[env:NCCL_COMM_BLOCKING]] 覆盖（`src/init.cc:1645`）。'
        ),
        'cgaClusterSize': (
            'CUDA **CGA（Cooperative Group Array，线程块集群）**的大小，即一次 kernel 启动把几个相邻 CTA 编成一组集群协作。'
            '合法范围 `0`~`8`（上限 `NCCL_MAX_CGA_CLUSTER_SIZE = 8`，`0` 表示不使用集群）。仅在 Hopper 及以上架构（GPU 计算能力 `>= 90`）上生效（`src/enqueue.cc`）；会被环境变量 [[env:NCCL_CGA_CLUSTER_SIZE]] 覆盖。'
        ),
        'minCTAs': (
            'NCCL 执行集合通信 kernel 时**最少使用的 CTA（CUDA 线程块）数量**。在 NCCL 中通常**1 个 CTA 对应 1 条通道（Channel）**，所以这也决定了最少并行通道数。'
            '必须 `> 0`，超过 `MAXCHANNELS`（64）会被截断到 64；若大于 `maxCTAs`，`envConfigOverride()` 会把两者都设为 `maxCTAs`（`src/init.cc:1770`）。会被环境变量 [[env:NCCL_MIN_CTAS]] 覆盖。'
        ),
        'maxCTAs': (
            'NCCL 执行集合通信 kernel 时**最多使用的 CTA（线程块）数量**。当通信与计算（如 GEMM 矩阵乘）并行重叠时，调小 `maxCTAs` 可以限制 NCCL 占用的 GPU SM（流式多处理器）数量，避免抢占太多算力。'
            '必须 `> 0`，上限截断到 `MAXCHANNELS`（64）。会被环境变量 [[env:NCCL_MAX_CTAS]] 覆盖。'
        ),
        'netName': (
            '指定本通信器强制使用的**网络传输插件名称**（C 字符串，例如 `"IB"`、`"Socket"` 或外部网络插件的名字；`NULL` 表示由 NCCL 自动探测选择）。'
            '会被环境变量 [[env:NCCL_NET]] 覆盖。`envConfigOverride()`（`src/init.cc:1705-1715`）会用 `malloc` 拷贝一份副本存进 `comm->config.netName`，通信器释放时再 `free`。'
        ),
        'splitShare': (
            '用 `ncclCommSplit()` 拆分出子通信器时，是否**与父通信器共享底层资源**（见 [[ncclSharedResources]]，包括通道连接、Proxy 线程、内部 CUDA 流等）。'
            '取值：`1` = 共享（省显存、省建连时间，但父子通信器不能同时并发跑冲突操作）；`0` = 独立新建资源（非法值也会被回退为 `0`）。会被环境变量 [[env:NCCL_COMM_SPLIT_SHARE_RESOURCES]] 覆盖。'
        ),
        'trafficClass': (
            '网络流量的**服务类别 / QoS 等级（Traffic Class）**，用于支持多租户网络隔离或优先级调度。'
            '在 `src/plugin/net.cc:177` 中会转交到网络插件的 `ncclNetCommConfig_t.trafficClass`；在自带的 IB/RoCE 后端（`src/transport/net_ib.cc:1514-1515`）里，若未单独设置 [[env:NCCL_IB_SL]] / [[env:NCCL_IB_TC]]，就会用它同时作为 IB Service Level（SL）和 RoCE Traffic Class（TC）。'
            '拆分共享资源时，若子通信器的 `trafficClass` 与父通信器不同，还会影响网络资源复用检查（`src/plugin/net.cc:395`）。'
        ),
        'commName': (
            '用户给本通信器起的**自定义名字**（C 字符串指针，如 `"tp_group_0"`、`"dp_group"`）。'
            '保存在 `comm->config.commName`，并在初始化 Profiler 插件时原样传给 `ncclProfiler->init(..., commName, ...)`（`src/plugin/profiler.cc:192`），方便在性能剖析报告和日志中区分不同的并行通信组。'
        ),
        'collnetEnable': (
            '是否启用 **CollNet（集合网络，如 InfiniBand SHARP 交换机内硬件归约）**。取值 `0`（禁用）或 `1`（启用）。'
            '会被环境变量 [[env:NCCL_COLLNET_ENABLE]] 覆盖——源码特意每次初始化通信器都重新 `ncclGetEnv` 读取它（`src/init.cc:1733`），以便用户动态开关。如果硬件拓扑不支持或节点数不足阈值，NCCL 会自动把它改回 `0`（`src/init.cc:1189,1204`）。'
        ),
        'CTAPolicy': (
            '**CTA（线程块）使用与性能策略**（头文件注释 `NCCL performance policy`），可选三个宏：\n'
            '- `NCCL_CTA_POLICY_DEFAULT`（`0x00`）：默认策略，以最高通信吞吐优先。\n'
            '- `NCCL_CTA_POLICY_EFFICIENCY`（`0x01`）：效率优先，在 `src/enqueue.cc:1950` 中若用户缓冲区已注册且非 MNNVL、操作为 AllGather/ReduceScatter，会优先选用 NVLS 推荐的较少通道数以省下 SM。\n'
            '- `NCCL_CTA_POLICY_ZERO`（`0x02`）：零 CTA 策略，在单机对称内存窗口满足条件时（`src/enqueue.cc:2580`）优先走 Copy Engine（硬件拷贝引擎）而非占 SM 跑 kernel。\n'
            '会被环境变量 [[env:NCCL_CTA_POLICY]] 覆盖，越界值回退为 `DEFAULT`。'
        ),
        'shrinkShare': (
            '用 `ncclCommShrink()`（从已有通信器剔除故障/多余 rank 生成更小的新通信器）时，是否**与父通信器共享底层资源**（[[ncclSharedResources]]）。'
            '合法取值 `0` 或 `1`，逻辑与 `splitShare` 类似；会被环境变量 [[env:NCCL_COMM_SHRINK_SHARE_RESOURCES]] 覆盖（`src/init.cc:1725`）。'
        ),
        'nvlsCTAs': (
            '使用 **NVLS（NVLink Sharp）**算法时指定的 CTA（线程块/通道）数量。'
            '必须大于 `0`；若不大于 `0` 或未设置（`NCCL_CONFIG_UNDEF_INT`），则由 NCCL 按硬件拓扑自动决定默认值（`src/init.cc:1790`）。会被环境变量 [[env:NCCL_NVLS_NCHANNELS]] 覆盖。'
        ),
        'nChannelsPerNetPeer': (
            '点对点（P2P）跨机通信时，**每个远端网络对端（net peer）分配的通道数**。合法范围 `1`~`MAXCHANNELS`（64）。'
            '在 `src/graph/paths.cc:837` 中读取：若未指定（`NCCL_CONFIG_UNDEF_INT`），NCCL 从每网卡 2 通道起步并按规模自动缩放；指定后则直接使用该值，常用于调优大规模 AlltoAll / 流水线并行的跨机带宽与连接数权衡。会被环境变量 [[env:NCCL_NCHANNELS_PER_NET_PEER]] 覆盖。'
        ),
        'nvlinkCentricSched': (
            '是否启用**“以 NVLink 利用率为中心的 GPU 调度”**（NVLink Utilization-Centric Scheduling），取值 `0` 或 `1`。'
            '在 `src/enqueue.cc:1639-1643` 中使用：仅当 CUDA `>= 13.0` 且 GPU 为 Blackwell 及以上架构（计算能力 `>= 100`）时，作为启动属性 `CU_LAUNCH_ATTRIBUTE_NVLINK_UTIL_CENTRIC_SCHEDULING` 传给 `cuLaunchKernelEx()`，引导硬件调度器优先保障 NVLink 链路打满。会被环境变量 [[env:NCCL_NVLINK_UTIL_CENTRIC_SCHED_ENABLE]] 覆盖。'
        ),
    },
)

N[1723] = dict(
    expect='ncclSimInfo_v22200',
    zh='通信耗时模拟结果',
    brief='调用 `ncclGroupSimulateEnd()` 时传入并接收“模拟估算耗时”的结构体（`ncclSimInfo_t`）。',
    what=(
        '有时用户（例如自动并行框架、性能建模工具）想知道“如果我跑这一组集合通信，大概需要多长时间”，但又**不想真的在 GPU 上发起通信或等硬件跑完**。\n\n'
        '这时可以把通信调用包在 `ncclGroupStart()` 与 `ncclGroupSimulateEnd(&simInfo)` 之间：NCCL 会走完任务整理与调优成本模型（`ncclPrepareTasks` → `topoGetAlgoInfo`，`src/enqueue.cc:1862`），'
        '把模型算出的预估耗时填回 `simInfo.estimatedTime`，然后直接跳过真实的建连与 kernel 发射（`src/group.cc:517,604`）。\n\n'
        '与 [[ncclConfig_v22800|ncclConfig_t]] 一样，它也带有 `size`/`magic`/`version` 头，使用前**必须**用宏 `NCCL_SIM_INFO_INITIALIZER` 初始化。'
    ),
    life='用户声明 `ncclSimInfo_t simInfo = NCCL_SIM_INFO_INITIALIZER;` 并传给 `ncclGroupSimulateEnd(&simInfo)`；`ncclGroupEndInternal()`（`src/group.cc:673-680`）校验魔数并在模拟结束后把结果拷回用户变量（`src/group.cc:745`）。',
    m={
        'size': '【禁止用户修改】结构体字节大小，由 `NCCL_SIM_INFO_INITIALIZER` 自动填为 `sizeof(ncclSimInfo_t)`。`ncclGroupEndInternal()`（`src/group.cc:674`）按 `min(simInfo->size, sizeof(ncclSimInfo_t))` 做安全拷贝，保证跨版本二进制兼容。',
        'magic': '【禁止用户修改】防伪魔数，固定为 `0x74685283`。`ncclGroupEndInternal()`（`src/group.cc:677`）校验不匹配时会警告“未通过 `NCCL_SIM_INFO_INITIALIZER` 初始化”并报错返回。',
        'version': '【禁止用户修改】编译时 `nccl.h` 的 NCCL 版本号，由初始化宏自动填入，预留给未来扩展新模拟字段时做版本区分。',
        'estimatedTime': '【输出字段】由 NCCL 性能代价模型估算出的本次通信耗时（`float` 类型，单位通常与内部调优代价表一致，为微秒级估算值；初始值为 `NCCL_UNDEF_FLOAT = -1.0f` 表示尚无结果）。在 `topoGetAlgoInfo()`（`src/enqueue.cc:1862`）算出最优算法/协议的代价 `time` 后写入。',
    },
)

N[1724] = dict(
    expect='ncclRedOp_dummy_t',
    zh='归约枚举占位类型（ABI 兼容）',
    brief='一个仅用于计算字节大小的“占位枚举”，确保 [[ncclRedOp_t]] 不会因新增最大值而变大。',
    what=(
        '在 C/C++ 里，编译器会根据枚举里最大取值决定这个 `enum` 占几个字节（比如取值 `0~5` 通常占 4 字节，但如果放进一个 64 位大数就可能膨胀成 8 字节）。\n\n'
        'NCCL 在后来版本中为 [[ncclRedOp_t]] 增加了自定义归约算子（动态编号 `>= ncclNumOps`）和上限哨兵 `ncclMaxRedOp`，但为了保证老版本编译好的程序还能无缝链接新版 `libnccl.so`（**ABI 二进制兼容**），'
        '`sizeof(ncclRedOp_t)` 必须和老版本保持一模一样。于是源码先定义这个只含 `ncclNumOps_dummy = 5` 的“老版本等价枚举”，再用 `sizeof(ncclRedOp_dummy_t)` 去反推出 `ncclMaxRedOp` 能取的最大有符号整数。'
    ),
    life='纯编译期辅助类型，不会在运行时创建变量，只出现在 `src/nccl.h.in:296` 的 `sizeof(ncclRedOp_dummy_t)` 表达式里。',
    m={
        'ncclNumOps_dummy': '数值 `5`：与老版本 `ncclRedOp_t` 里最大的内置值 `ncclNumOps` 相同，唯一作用是让编译器按老规则给 `ncclRedOp_dummy_t` 分配字节宽度（通常为 4 字节），从而锚定 `ncclMaxRedOp` 的取值范围。',
    },
)

N[1725] = dict(
    expect='ncclRedOp_t',
    zh='归约操作枚举',
    brief='指定 `AllReduce` / `Reduce` / `ReduceScatter` 把多张卡的数据合并时做什么数学运算。',
    key=True,
    what=(
        '在集合通信里，“归约（Reduction）”就是把来自各个 rank 同一位置的元素合成为一个值（例如分布式训练里把 8 张 GPU 各自算出的梯度加起来求平均）。\n\n'
        '本枚举既包含 5 种**内置归约运算**（`0~4`），又预留了从 `ncclNumOps`（`5`）到 `ncclMaxRedOp` 的编号空间，用来存放用户通过 `ncclRedOpCreatePreMulSum()` 动态创建的**自定义归约算子**（内部登记在 [[ncclUserRedOp]] 数组中）。'
        '入队时，`hostToDevRedOp()` 会把用户传入的 `ncclRedOp_t` 翻译成设备端实际执行的 [[ncclDevRedOpFull]]（包含 [[ncclDevRedOp_t]] 与可选标量参数）。'
    ),
    life='由用户在调用 `ncclAllReduce` / `ncclReduce` / `ncclReduceScatter` 时传入；自定义算子则由 `ncclRedOpCreatePreMulSum()` 分配编号，用完后由 `ncclRedOpDestroy()` 归还。',
    m={
        'ncclSum': '数值 `0`：**求和（Sum）**。把所有 rank 对应位置的元素相加（`x0 + x1 + ...`），是最常用的归约运算。',
        'ncclProd': '数值 `1`：**求积（Product）**。把所有 rank 对应位置的元素相乘（`x0 * x1 * ...`）。',
        'ncclMax': '数值 `2`：**取最大值（Max）**。逐元素取所有 rank 中的最大值。',
        'ncclMin': '数值 `3`：**取最小值（Min）**。逐元素取所有 rank 中的最小值。',
        'ncclAvg': (
            '数值 `4`：**求算术平均（Average）**。把所有 rank 的元素求和再除以 `nRanks`。'
            '在设备端内部按数据类型分别优化实现：对**整数**采用“先求和再后除 `nRanks`”（[[ncclDevRedOp_t]] 的 `ncclDevSumPostDiv`），对**浮点数**采用“先乘以 `1/nRanks` 再求和”（`ncclDevPreMulSum`）以防累加溢出。'
        ),
        'ncclNumOps': (
            '数值 `5`：**内置归约操作的数量**，同时也是用户动态创建的自定义算子（如 `ncclRedOpCreatePreMulSum`）的**起始编号**。'
            '内部判断 `op >= ncclNumOps` 即知这是一个自定义算子，需要拿 `op - ncclNumOps` 去 `comm->userRedOps[]`（[[ncclUserRedOp]]）里查表。'
        ),
        'ncclMaxRedOp': (
            '由表达式 `0x7fffffff >> (32 - 8 * sizeof(ncclRedOp_dummy_t))` 计算出的**合法枚举值上限**（在常见 4 字节 enum 平台上就是 `0x7fffffff`，即 32 位有符号整数最大值）。'
            '借助 [[ncclRedOp_dummy_t]] 保证枚举类型不扩容，维护新旧版本 ABI 兼容。'
        ),
    },
)

N[1726] = dict(
    expect='ncclDataType_t',
    zh='通信数据类型枚举',
    brief='标明发送/接收缓冲区里每个元素的数据类型（整数、FP16、BF16、FP8 等），决定字节大小与归约算子。',
    key=True,
    what=(
        'NCCL 在搬运数据和做归约计算时，必须知道缓冲区里装的是什么类型的数：\n'
        '- 计算总字节数时：`总字节数 = count * ncclTypeSize(datatype)`。\n'
        '- 做 `AllReduce`/`Reduce` 时：GPU kernel 必须按正确的浮点/整数格式执行加法、取最值或缩放（例如 FP16、BF16、FP8 的二进制编码完全不同，不能当普通字节直接加）。\n\n'
        '为了照顾 C/C++ 老习惯，有 5 个类型同时提供了“带位宽的现代名”和“传统 C 别名”（数值完全相同）：`ncclChar == ncclInt8`、`ncclInt == ncclInt32`、`ncclHalf == ncclFloat16`、`ncclFloat == ncclFloat32`、`ncclDouble == ncclFloat64`。'
    ),
    life='用户每次调用集合通信、点对点通信或 `ncclRedOpCreatePreMulSum()` 时传入；在 NCCL 内部保存在 [[ncclInfo]]、[[ncclTaskColl]]、[[ncclUserRedOp]] 等结构中，并用于查表选择对应特化的 GPU kernel 函数 ID。',
    sections={
        'ncclInt8': '① 整数类型（0~5）',
        'ncclFloat16': '② 标准浮点类型（6~8）',
        'ncclBfloat16': '③ AI 训练低精度浮点与计数哨兵（9~12）',
    },
    m={
        'ncclInt8': '数值 `0`：**8 位有符号整数**（`int8_t`，占 1 字节，范围 `-128` ~ `127`）。常用于 INT8 量化推理或按字节搬运原始数据。',
        'ncclChar': '数值 `0`：`ncclInt8` 的同义别名（传统 C 风格命名）。',
        'ncclUint8': '数值 `1`：**8 位无符号整数**（`uint8_t`，占 1 字节，范围 `0` ~ `255`）。当上层只想做纯字节拷贝（如 `AllGather`/`Broadcast`/`Send`/`Recv`）时也常用它配合字节数作为 `count`。',
        'ncclInt32': '数值 `2`：**32 位有符号整数**（`int32_t`，占 4 字节）。',
        'ncclInt': '数值 `2`：`ncclInt32` 的同义别名。',
        'ncclUint32': '数值 `3`：**32 位无符号整数**（`uint32_t`，占 4 字节）。',
        'ncclInt64': '数值 `4`：**64 位有符号整数**（`int64_t`，占 8 字节）。',
        'ncclUint64': '数值 `5`：**64 位无符号整数**（`uint64_t`，占 8 字节）。',
        'ncclFloat16': '数值 `6`：**IEEE 754 半精度浮点数（FP16）**（占 2 字节，1 位符号 + 5 位指数 + 10 位尾数）。深度学习混合精度训练的经典格式。',
        'ncclHalf': '数值 `6`：`ncclFloat16` 的同义别名（对应 CUDA 的 `half` 类型）。',
        'ncclFloat32': '数值 `7`：**IEEE 754 单精度浮点数（FP32）**（占 4 字节）。常规数值计算与主权重存储格式。',
        'ncclFloat': '数值 `7`：`ncclFloat32` 的同义别名。',
        'ncclFloat64': '数值 `8`：**IEEE 754 双精度浮点数（FP64）**（占 8 字节）。科学计算与高精度校验常用。',
        'ncclDouble': '数值 `8`：`ncclFloat64` 的同义别名。',
        'ncclBfloat16': '数值 `9`：**Brain Floating Point（BF16，脑浮点）**（占 2 字节，1 位符号 + 8 位指数 + 7 位尾数）。动态范围与 FP32 相同、不易溢出，是大模型训练最主流的格式。',
        'ncclFloat8e4m3': '数值 `10`：**FP8 E4M3 格式**（占 1 字节，1 位符号 + 4 位指数 + 3 位尾数）。精度相对更高、范围较小，常用于 Hopper/Blackwell 架构的前向激活与权重通信。',
        'ncclFloat8e5m2': '数值 `11`：**FP8 E5M2 格式**（占 1 字节，1 位符号 + 5 位指数 + 2 位尾数）。指数位多、动态范围更大，常用于反向传播梯度通信。',
        'ncclNumTypes': '数值 `12`：**数据类型总数（哨兵值）**，不是实际类型。在源码里大量用作二维/三维查找表的维度，例如 kernel 索引计算和 `comm->collNetSupportMatrix[4][ncclNumTypes]`。',
    },
)

N[1727] = dict(
    expect='ncclScalarResidence_t',
    zh='自定义归约标量的存放位置',
    brief='告诉 `ncclRedOpCreatePreMulSum()`：传入的缩放系数（scalar）在 CPU 内存还是 GPU 显存，以及何时读取。',
    what=(
        'NCCL 提供 `ncclRedOpCreatePreMulSum(op, scalar, datatype, residence, comm)`，允许创建一个“先把本地元素乘以标量 `scalar`，再跨卡求和”的融合归约算子（例如自定义权重加权平均）。\n\n'
        'C 语言里 `scalar` 是一个 `void*` 指针，光看指针本身不知道它指向 CPU 内存还是 GPU 显存，也不知道它会不会在算子创建后、实际通信前被 GPU 里的前一个 kernel 改写。'
        '因此需要用本枚举明确约定指针的归属位置与解引用时机，NCCL 内部会据此设置 [[ncclUserRedOp.opFull]] 里的 `scalarArgIsPtr`（`src/enqueue.cc:2695-2698`）。'
    ),
    life='作为参数传给 `ncclRedOpCreatePreMulSum()`（`src/enqueue.cc:2666`），在创建自定义归约算子时一次性判断并转换为 [[ncclDevRedOpFull]] 的标志位。',
    m={
        'ncclScalarDevice': (
            '数值 `0`：**标量存放在 GPU 设备可见显存中，延迟到集合通信 kernel 真正运行时才去读取**。'
            '此时 `ncclRedOpCreatePreMulSum()` 只是把 `scalar` 指针地址存下来（`scalarArgIsPtr = true`），所以前序 GPU 计算可以在通信前动态更新这个系数，且调用者必须保证在用到该算子的通信完成前不要释放这块显存。'
        ),
        'ncclScalarHostImmediate': (
            '数值 `1`：**标量存放在 CPU 主机内存中，在 `ncclRedOpCreatePreMulSum()` 返回之前就会立即把数值拷贝走**。'
            '此时 NCCL 直接 `memcpy` 标量的值存进 `opFull.scalarArg`（`scalarArgIsPtr = false`），函数返回后用户就可以安全释放或改写原来的主机变量，且省去 GPU 侧额外一次显存读取。'
        ),
    },
)

# ==============================================================================
# C02: src/enhcompat.cc, src/group.cc, src/include/comm.h, src/include/group.h, src/init.cc (22 types)
# ==============================================================================

N[433] = dict(
    expect='cudaError_t',
    zh='兼容旧版静态 CUDA 库的最小错误码枚举',
    brief='仅在 `src/enhcompat.cc` 内部定义的极简 `cudaError_t`，用于静态链接旧版 `libcudart_static.a` 时的弱符号兜底。',
    what=(
        '初学者看到 NCCL 源码里自己重新定义了一个只有 1 个值的 `enum cudaError_t` 往往会很困惑——为什么不直接 `#include "cuda_runtime.h"`？\n\n'
        '原因写在 `src/enhcompat.cc:7` 的注释里：这是为了让新版 `libnccl_static.a` 也能和**较老版本的 `libcudart_static.a`** 一起静态链接。'
        'NCCL 里用到了几个较新的 CUDA Runtime 函数（如 `cudaStreamGetCaptureInfo_v2`、`cudaUserObjectCreate`、`cudaGraphRetainUserObject`、`cudaStreamUpdateCaptureDependencies`、`cudaGetDriverEntryPoint`）。'
        '`enhcompat.cc` 用 GCC 的 `__attribute__((weak))` 为这 5 个函数提供了“弱符号兜底实现”：如果链接的是新版 CUDA 库，真实函数会覆盖这些弱符号；如果链接的是旧版 CUDA 库（里面没有这几个符号），就不会报未定义符号错误，而是落入兜底函数返回 `cudaErrorStubLibrary`（`34`），让 NCCL 运行时优雅降级。'
    ),
    life='仅在编译 `src/enhcompat.cc`、构建静态库 `libnccl_static.a` 时生效，不对外暴露，不与正式 CUDA 头文件混用。',
    m={
        'cudaErrorStubLibrary': (
            '数值 `34`：与官方 CUDA Runtime 头文件里 `cudaErrorStubLibrary` 的编号保持一致。当静态链接了缺少新 API 的旧版 `libcudart_static.a` 且运行时误触发这些弱符号兜底函数时，返回 `34` 通知调用方“当前只是占位桩函数，不支持该新特性”。'
        ),
    },
)

N[466] = dict(
    expect='ncclPreconnectJob',
    zh='预建连异步任务',
    brief='Group 结束阶段用来在后台线程里并发建立 P2P 或集合通信底层连接的异步任务对象。',
    what=(
        'NCCL 采用**懒建连（Lazy Connection）**策略：创建通信器时并不会一口气把所有算法（Ring、Tree、NVLS、CollNet、PAT）和所有 P2P 对端的传输缓冲都建好，而是等到第一次真正用到某种算法或某对 P2P 通信时才去建连。\n\n'
        '如果单进程管理多张 GPU，把它们的首次通信放进同一个 `ncclGroupStart/End` 里，串行建连会死锁（因为建连时需要多卡互相握手交换信息）。'
        '因此 `src/group.cc` 用 `ncclPreconnectJob` 把每张卡的建连操作包装成 [[ncclAsyncJob]]，交给 `asyncJobLaunch()` 为每张卡起独立线程并发建连：\n'
        '- P2P 预建连时：`base.func = ncclP2PPreconnectFunc`（`src/group.cc:523`，此时不用 `algoNeedConnect`）；\n'
        '- 集合通信预建连时：`base.func = ncclCollPreconnectFunc`（`src/group.cc:491`，按 `algoNeedConnect` 逐个建连）。'
    ),
    life='在 `groupLaunch()`（`src/group.cc:521`）或 `ncclPrepareTasksAndCollPreconnect()`（`src/group.cc:489`）中用 `ncclCalloc` 分配并入队到 `asyncJobs`；`asyncJobLaunch()` 执行完后通过 `base.destructor = free` 释放，`algoNeedConnect` 在 `ncclCollPreconnectFunc()` 末尾 `free`。',
    m={
        'base': (
            '内嵌的异步任务基类 [[ncclAsyncJob]]，必须放在结构体第一个成员位置（C 语言模拟面向对象继承的惯用法），'
            '这样把 `ncclPreconnectJob*` 强转成 `ncclAsyncJob*` 挂进通用任务队列后，线程入口 `ncclAsyncJobMain()` 再把它转回 `ncclPreconnectJob*` 取出子类字段。'
        ),
        'comm': '指向需要执行预建连的通信器 [[ncclComm]]。线程函数会先调用 `cudaSetDevice(comm->cudaDev)` 切到该通信器对应的 GPU，再为其建立 P2P 或集合算法连接。',
        'algoNeedConnect': (
            '指向长度为 `NCCL_NUM_ALGORITHMS` 的 `bool` 数组（堆上 `ncclCalloc` 分配）。下标对应各算法（如 `NCCL_ALGO_RING`、`NCCL_ALGO_TREE`、`NCCL_ALGO_NVLS` 等），'
            '为 `true` 表示本轮任务需要用到该算法且尚未建连。仅在集合通信预建连（`ncclCollPreconnectFunc`，`src/group.cc:209`）时使用并在结束时 `free`；P2P 预建连时保持 `NULL`。'
        ),
    },
)

N[467] = dict(
    expect='ncclPrepareTasksAndCollPreconnectJob',
    zh='任务准备与集合预建连合并异步任务',
    brief='单进程多卡且开启单进程内存注册时，把“准备任务（调优/规划）”和“集合预建连”合并放到后台线程执行的任务对象。',
    what=(
        '在 `ncclGroupEnd()` 内部，正常情况下主线程会依次为组内每个通信器调用 `ncclPrepareTasks()`（选择算法、决定是否需要建连），再把需要建连的通信器放进 [[ncclPreconnectJob]] 并发建连。\n\n'
        '但当用户开启环境变量 [[env:NCCL_SINGLE_PROC_MEM_REG_ENABLE]]（`src/group.cc:464`）时，在单进程内做缓冲区/对称内存准备可能涉及多卡之间的同步协作，不能在主线程里逐卡串行跑。'
        '于是 `ncclPrepareTasksAndCollPreconnect()`（`src/group.cc:466-481`）会创建本结构体，把 `ncclPrepareTasks()` 和紧随其后的 `ncclCollPreconnect()` 打包成一个 [[ncclAsyncJob]]，'
        '由 `ncclPrepareTasksAndCollPreconnectFunc()` 在各卡各自的线程中并发完成。'
    ),
    life='仅在 `ncclParamSingleProcMemRegEnable()` 为非 0 时由 `ncclPrepareTasksAndCollPreconnect()`（`src/group.cc:468`）分配并入队到 `asyncCollJobs`；`asyncJobLaunch()` 跑完后通过 `base.destructor = free` 释放。',
    m={
        'base': '内嵌的异步任务基类 [[ncclAsyncJob]]（首成员实现 C 风格继承）。固定设置 `func = ncclPrepareTasksAndCollPreconnectFunc`、`destructor = free`，并绑定该通信器的 `abortFlag` / `abortFlagDev`。',
        'comm': '指向当前需要准备任务并检查建连的通信器 [[ncclComm]]。',
        'simInfo': (
            '指向 [[ncclSimInfo_v22200|ncclSimInfo_t]] 的指针（透传给 `ncclPrepareTasks()`，`src/group.cc:197`）。'
            '正常调用 `ncclGroupEnd()` 时为 `NULL`；调用 `ncclGroupSimulateEnd()` 时指向内部模拟信息结构，用来接收估算耗时。'
        ),
    },
)

N[468] = dict(
    expect='ncclGroupSymmetricJob',
    zh='Group 内对称内存注册异步任务',
    brief='在 Group 结束时，为单个通信器并发执行对称内存窗口注册、Device Comm 创建和 CE 初始化的异步任务。',
    what=(
        'NCCL 2.28 引入了**对称内存窗口（Symmetric Memory Window）**和 **Device API（设备端通信器 `ncclDevComm`）**以及 **Copy Engine 集合通信（CE Coll）**。'
        '注册窗口（`ncclCommWindowRegister`）或创建设备通信器（`ncclDevCommCreate`）需要在通信器内所有 rank 之间通过 bootstrap/IPC 交换显存句柄并同步，如果把多张卡的注册放进 `ncclGroupStart/End`，就必须并发推进，否则会互相等待卡死。\n\n'
        '`groupLaunch()`（`src/group.cc:540-565`）会遍历挂在 `ncclGroupTaskTypeSymRegister` 链表上的每个通信器，为每个通信器创建一个 `ncclGroupSymmetricJob`，'
        '后台线程函数 `ncclCommGroupRegisterSymmetric()`（`src/group.cc:223-252`）会依次清空该通信器上积压的三条队列：`devrState.regTaskQueue`、`devrState.commCreateTaskQueue` 和 `ceInitTaskQueue`。'
    ),
    life='由 `groupLaunch()`（`src/group.cc:549`）针对每个待执行对称注册的通信器 `ncclCalloc` 创建，经 `asyncJobLaunch()` 并发执行，结束后通过 `base.destructor = free` 回收。',
    m={
        'base': '内嵌的异步任务基类 [[ncclAsyncJob]]（首成员继承）。绑定入口函数 `ncclCommGroupRegisterSymmetric` 和销毁函数 `free`。',
        'comm': '指向要处理对称注册任务的通信器 [[ncclComm]]。线程会先切换 CUDA 设备到 `comm->cudaDev`，然后依次消费 `comm->devrState` 和 `comm->ceInitTaskQueue` 里的待办任务。',
    },
)

N[508] = dict(
    expect='helperThreadState',
    zh='旧版 Graph 辅助线程状态枚举',
    brief='定义在 `comm.h` 中的旧版辅助线程启停状态枚举（在 NCCL 2.28.9 源码中已无实际引用）。',
    what=(
        '本枚举紧挨着 [[ncclGraphHelperResources]] 定义在 `src/include/comm.h:71`，原本是早期 NCCL 版本用来控制“CUDA Graph 辅助清理线程”处于运行还是停止状态的标志。\n\n'
        '经核实整个 NCCL 2.28.9 源码树，旧版独立辅助线程已被基于 CUDA Graph User Object 和 [[ncclCommCallback]] 队列的新机制取代，本枚举与 [[ncclGraphHelperResources]] 目前只是尚未删干净的历史遗留定义。'
    ),
    life='在 NCCL 2.28.9 中未被任何 `.cc` 文件实例化或读写，仅作为 `ncclGraphHelperResources.threadState` 的字段类型留在头文件里。',
    m={
        'ThreadStart': '数值 `0`（默认从 0 开始）：原意表示 Graph 辅助线程处于“启动/运行”状态。',
        'ThreadStop': '数值 `1`：原意表示通知 Graph 辅助线程“停止并退出”。',
    },
)

N[509] = dict(
    expect='ncclGraphHelperResources',
    zh='旧版 CUDA Graph 辅助线程资源',
    brief='定义在 `comm.h` 中的历史遗留结构体，原本用于后台线程延迟回收 CUDA Graph 捕获期间的 IPC 显存映射（2.28.9 中已不再使用）。',
    what=(
        '早期版本的 NCCL 在支持 CUDA Graph（把一连串 GPU kernel 录制成图反复回放）时，曾专门起过一个后台“Graph Helper 线程”，'
        '通过环形缓冲区 `ipcBases[]` + 互斥锁/条件变量来延迟释放不再使用的 CUDA IPC 显存映射句柄。\n\n'
        '经核实 NCCL 2.28.9 全量源码，此结构体仅在 `src/include/comm.h:75-83` 定义，已没有任何代码创建或访问它（现在改用 [[ncclCommCallback]]、[[ncclCommEventCallback]] 及 `comm->legacyRegCleanupQueue` 实现异步清理）。保留在此处供读旧版资料对照时识别。'
    ),
    life='在 NCCL 2.28.9 中无运行期实例（历史遗留定义）。',
    m={
        'comm': '原意：指向所属的通信器 [[ncclComm]]。',
        'threadLock': '原意：保护辅助线程状态与环形缓冲下标的 POSIX 互斥锁（`pthread_mutex_t`）。',
        'threadCond': '原意：用于在有新 IPC 句柄待清理或需要退出线程时唤醒辅助线程的 POSIX 条件变量（`pthread_cond_t`）。',
        'threadState': '原意：记录辅助线程当前是启动还是停止（[[helperThreadState]]）。',
        'ipcBases': '原意：存放待回收 CUDA IPC 映射基地址（`void*`）的环形队列数组，长度为宏 `NCCL_IPC_POOL_SIZE`（`2 * NCCL_MAX_LOCAL_RANKS * NCCL_MAX_OPS`）。',
        'ipcTail': '原意：环形队列 `ipcBases` 的队尾下标（生产者写入新待回收地址的位置）。',
        'ipcHead': '原意：环形队列 `ipcBases` 的队头下标（辅助线程取出并关闭 IPC 映射的位置）。',
    },
)

N[510] = dict(
    expect='ncclUserRedOp',
    zh='用户自定义归约算子槽位',
    brief='通信器内部用来保存一个用户自定义归约算子（如 `PreMulSum`）的槽位，同时借助下标串成空闲链表。',
    what=(
        '当用户调用 `ncclRedOpCreatePreMulSum()` 创建自定义归约算子时，NCCL 需要把“这个算子对应什么数据类型、具体做什么设备端运算、标量值或标量指针是什么”存进通信器里，并给用户返回一个整数编号 `op`（`>= ncclNumOps`）。\n\n'
        '这些自定义算子全部存在 `comm->userRedOps` 动态数组中，数组里每个元素就是一个 `ncclUserRedOp`。'
        '为了既能按 `ix = op - ncclNumOps` 用 `O(1)` 下标直接定位，又能快速复用被 `ncclRedOpDestroy()` 销毁的空槽位，每个元素自带一个整数下标 `freeNext`，把所有空闲槽位串成一条数组内空闲链表（表头在 `comm->userRedOpFreeHead`）。'
    ),
    life='首次创建自定义算子时在 `ncclRedOpCreatePreMulSum()`（`src/enqueue.cc:2666-2715`）按需扩容分配 `comm->userRedOps` 数组；`ncclRedOpDestroy()`（`src/enqueue.cc:2718-2736`）将其挂回空闲链表；通信器销毁时整体 `free(comm->userRedOps)`（`src/init.cc`）。',
    analogy='就像健身房的前台储物柜登记簿：每个柜子都有固定编号（`ix`），柜子里放着客人的定制参数（`datatype` 和 `opFull`）；空着的柜子会贴张纸条写着“下一个空柜是几号（`freeNext`）”，正在使用中的柜子则标上 `-1`。',
    m={
        'freeNext': (
            '空闲链表指针（存的是数组下标而非内存指针）：\n'
            '- **`-1`**：表示这个槽位**正在被使用（已分配）**。\n'
            '- **非负整数（`>= 0`）**：表示这个槽位目前是空闲的，值是下一个空闲槽位在 `comm->userRedOps[]` 中的下标（若等于 `userRedOpCapacity` 则表示已到空闲链表末尾，再分配时需要扩容）。'
        ),
        'datatype': '创建该自定义算子时绑定的数据类型（[[ncclDataType_t]]）。用户在集合通信中使用此自定义算子时，传入的数据类型必须与这里一致（因为标量字节宽度与运算指令依赖数据类型）。',
        'opFull': (
            '完整描述设备端如何执行该归约操作的结构体（[[ncclDevRedOpFull]]）。'
            '在 `ncclRedOpCreatePreMulSum()`（`src/enqueue.cc:2691-2700`）中，会设 `opFull.op = ncclDevPreMulSum`，并根据 [[ncclScalarResidence_t]] 决定把标量数值直接拷贝进 `opFull.scalarArg`（`scalarArgIsPtr = false`）还是把设备显存指针存进去（`scalarArgIsPtr = true`）。'
        ),
    },
)

N[511] = dict(
    expect='ncclNodeRanks',
    zh='单台物理节点内的 rank 列表',
    brief='记录“某一台物理机器（Node）上有多少个 rank，以及它们各自的全局 rank 号是多少”。',
    key=True,
    what=(
        '在多机多卡训练里，每张 GPU 有两个编号：\n'
        '- **全局 rank（`rank`）**：在整个通信器里的编号，范围 `0 ~ nRanks - 1`。\n'
        '- **节点内本地 rank（`localRank`）**：在自己所在这台服务器里的序号，范围 `0 ~ localRanks - 1`。\n\n'
        '通信器维护了一个长度为 `comm->nNodes` 的数组 `comm->nodeRanks[]`，每个元素就是一个 `ncclNodeRanks`，专门用来回答“第 `n` 台机器上有几张卡、这几张卡在全局分别叫几号？”。'
        '在构造跨节点 P2P 调度顺序（`computeP2pSchedule`，`src/init.cc:773-825`）和确定本机 `comm->localRankToRank` 时都会直接查询它。'
    ),
    life='在 `initTransportsRank()`（`src/init.cc:1131-1155`）做完 AllGather3 确定 `comm->nNodes` 和 `comm->rankToNode[]` 后分配并填充；通信器释放时（`src/init.cc:273`）逐节点释放 `localRankToRank` 再释放 `comm->nodeRanks`。',
    example='假设有 2 台机器，每台 4 张卡，共 8 个 rank：`nodeRanks[0]` 的 `localRanks = 4`、`localRankToRank = {0, 1, 2, 3}`；`nodeRanks[1]` 的 `localRanks = 4`、`localRankToRank = {4, 5, 6, 7}`。即使启动时各机 rank 编号交错不连续，这张表也能准确映射。',
    m={
        'localRanks': '这台物理节点上参与当前通信器的 **rank 总数**（整数）。不同机器上的 `localRanks` 可以不完全相等（非均匀部署），因此 `comm` 还会额外统计 `minLocalRanks` 和 `maxLocalRanks`。',
        'localRankToRank': (
            '指向堆上分配的 `int` 数组（长度为 `localRanks`）：**把“本节点内的局部编号 `0 ~ localRanks-1`”翻译成“通信器全局 rank 号”**。'
            '例如 `comm->nodeRanks[node].localRankToRank[localIdx]` 给出第 `node` 台机器上第 `localIdx` 张卡的全局 rank；本机对应的指针也会被直接缓存到 `comm->localRankToRank`。'
        ),
    },
)

N[512] = dict(
    expect='cliqueInfo',
    zh='MNNVL 多节点 NVLink 域成员表',
    brief='记录当前 rank 所属的 **MNNVL（Multi-Node NVLink）互通域（Clique）**的 ID、规模以及域内所有 rank。',
    what=(
        '传统集群里，NVLink 只能连同一台物理主机里的 8 张 GPU，跨机器必须走 InfiniBand/以太网。'
        '但在 GB200 NVL72 等新型机柜架构上，通过 NVLink Switch 可以把**多台物理服务器上的 GPU（例如 72 张卡）连成同一个高速 NVLink 互通域**，称为 **MNNVL（Multi-Node NVLink）**，图论里把这组能通过 NVLink 彼此直达的 GPU 集合叫做一个 **Clique（团）**。\n\n'
        '对属于同一个 Clique 的 GPU 来说，虽然它们不在同一台物理机上，却可以像机内卡一样通过 NVLink/NVLS 直接通信。`comm->clique` 就保存了本 rank 所在 Clique 的完整名单，供拓扑搜索（`src/graph/topo.cc:1495`）和 NVLS 多播（`src/transport/nvls.cc:185`）判断哪些远端 rank 可以按“本地 NVLink 域”对待。'
    ),
    life='在 `ncclMnnvlCheck()`（`src/mnnvl.cc:32-55`）中根据各 rank 的 `peerInfo[i].fabricInfo`（相同 `clusterUuid` 与 `cliqueId`）分配并填充；通信器释放时在 `src/init.cc:279` `free(comm->clique.ranks)`。',
    example='一个跨 2 个 NVL72 机柜、共 144 张 GPU 的任务里，每个机柜是一个 Clique：`size = 72`，`ranks` 里列出本机柜内那 72 张卡的全局 rank 号，而 `comm->cliqueRank` 记录自己在这 72 张卡里排第几。',
    m={
        'id': '本 MNNVL Clique 的编号（整数），取自 NVML/Fabric Manager 上报的 `comm->peerInfo[comm->rank].fabricInfo.cliqueId`（`src/mnnvl.cc:33`）。同一集群 UUID 下拥有相同 `id` 的 GPU 处于同一个 NVLink 互通域内。',
        'size': '本 Clique 中包含的 **rank 总数**（整数）。在 `src/mnnvl.cc:49` 遍历所有 rank 累加得到；如果 `size` 不大于 `1`，说明本 rank 没有可通过 MNNVL 直连的其他 rank；在 `src/transport/nvls.cc:185` 中通过比较 `comm->clique.size` 是否小于 `comm->nRanks` 来判断是否需要跨 Clique 走网络。',
        'ranks': '指向堆上分配的 `int` 数组（按 `comm->nRanks` 分配，有效前 `size` 项）：按顺序存放**属于本 Clique 的所有全局 rank 编号**。例如在 `src/graph/topo.cc:1497` 中，启用 MNNVL 时会直接把这张表当作“本地 NVLink 域的 rank 列表”来建图。',
    },
)

N[513] = dict(
    expect='ncclDestructor',
    zh='通信器资源销毁清单节点',
    brief='挂在 `comm->destructorHead` 上的单向链表节点，用于在通信器销毁时统一释放各种杂项内存和显存。',
    key=True,
    what=(
        '通信器初始化和运行过程中，会在各处零散地申请很多“活到通信器销毁才释放”的资源：普通 `malloc` 主机内存、GPU 显存（`ncclCudaFree`）、锁页主机内存（`ncclCudaHostFree`）、GDRCopy 映射句柄等。\n\n'
        '如果全靠 `commFree()` 手动记着每个指针去释放，既容易漏掉造成内存泄漏，又让模块之间高度耦合。'
        '于是 NCCL 设计了这条**销毁回调链表**（类似 C++ RAII 或 `atexit`）：谁申请了伴随通信器生命周期的资源，顺手调一次 `ncclCommPushFree` / `ncclCommPushCudaFree` / `ncclCommPushDestructor`（`src/init.cc:185-215`），把释放函数 `fn` 和目标指针 `obj` 封装成一个 `ncclDestructor`（节点本身分配在永久内存栈 `comm->memPermanent` 上）压到链表头；等通信器销毁时，只要沿 `comm->destructorHead` 逐个执行 `dtor->fn(dtor)` 就能全部清理干净。'
    ),
    life='由 `ncclCommPushDestructor()` 及各便捷封装函数在 `comm->memPermanent` 上分配并头插到 `comm->destructorHead`；在 `commFree()`（`src/init.cc`）中从头到尾遍历调用后，连同 `memPermanent` 一起整体释放。',
    analogy='就像住酒店借用各种物品（雨伞、转换插头、充电宝）时，前台把每张借条订成一叠清单；退房时只需按清单一张张核销归还，不怕漏掉任何一件。',
    m={
        'next': '指向链表中下一个 [[ncclDestructor]] 节点的指针（单向链表；采用头插法，因此后登记的资源会先被销毁，符合“后建先拆”的栈序）。',
        'obj': '指向**待释放资源**的通用指针（`void*`）。具体是什么类型由 `fn` 决定：例如 `ncclDestructorFnFree` 时是主机堆指针，`ncclDestructorFnCudaFree` 时是 GPU 显存指针，`ncclDestructorFnCudaGdrFree` 时是 GDRCopy 句柄。',
        'fn': (
            '销毁回调函数指针，签名为 `ncclResult_t (*)(struct ncclDestructor* me)`。'
            '通信器销毁时由 `commFree()` 调用并把当前节点 `me` 传进去，回调函数从 `me->obj` 取出资源执行对应的释放逻辑（如 `ncclDestructorFnFree`、`ncclDestructorFnCudaFree`，`src/init.cc:189-215`）。'
        ),
    },
)

N[514] = dict(
    expect='ncclCommCallback',
    zh='通信器通用异步回调节点',
    brief='挂在通信器回调队列里的轻量级“事后回调”基类节点，用于延迟释放临时缓冲、回收 KernelPlan 等。',
    what=(
        'NCCL 在提交 GPU 工作或清理 CUDA Graph 资源时，很多内存不能当场释放（比如必须在某个后台操作或 CUDA Graph 销毁之后、回到安全上下文再回收）。\n\n'
        '`ncclCommCallback` 就是一条侵入式链表（[[ncclIntruQueue]] / [[ncclIntruQueueMpsc]]）的通用回调基类：'
        '调用方通常会定义一个更大的自定义结构体，把 `struct ncclCommCallback` 作为首成员，后面紧跟自己的上下文数据（例如 [[KernelFinishCallback]]）；'
        '然后把它投递到 `comm->callbackQueue`（多生产者单消费者队列，支持别的线程或 CUDA Graph 析构器安全入队）或 `comm->legacyRegCleanupQueue`。'
        '当主线程轮询 `ncclCommPollCallbacks()`（`src/include/comm.h:692`）时，就会逐个取出并调用 `cb->fn(comm, cb)`。'
    ),
    life='由各子系统（如 `src/enqueue.cc`、`src/transport/p2p.cc`、`src/transport/nvls.cc`）在需要延迟清理时创建并入队；在每次新操作入队、同步或 `commDestroySync()`（`src/init.cc:2231`）时由 `ncclCommPollCallbacks()` 消费执行，回调函数本身通常同时负责回收 `cb` 所在的内存。',
    m={
        'next': '指向队列中下一个 [[ncclCommCallback]] 节点的指针，供侵入式队列 [[ncclIntruQueueMpsc]]（以 `ncclCommCallback::next` 为链接成员）串联节点使用。',
        'fn': (
            '回调函数指针，签名为 `ncclResult_t (*)(struct ncclComm* comm, struct ncclCommCallback* cb)`。'
            '执行时传入所属通信器 `comm` 和节点自身 `cb`（回调内部可把 `cb` 强转为包含上下文的子类结构体）。注意 `comm.h:696-697` 会先缓存 `next` 再调 `cb->fn`，因为 `fn` 内部可能会立刻释放 `cb` 的内存。'
        ),
    },
)

N[515] = dict(
    expect='ncclCommEventCallback',
    zh='绑定 CUDA Event 的异步回调节点',
    brief='带有一个 `cudaEvent_t` 的回调节点：等到该 GPU 事件完成后，再自动执行清理回调。',
    what=(
        'CPU 把一段拷贝任务（比如把 [[ncclDevKernelArgs]] 或 work FIFO 拷贝到 GPU 显存）提交到 CUDA 流后，CPU 会立刻继续往下跑，但此时 GPU 可能还没拷完，CPU 不能立刻释放主机侧的临时源缓冲。\n\n'
        '为此 NCCL 在流上紧跟着插一个 `cudaEvent_t` 标记点，并把“这个事件 + 清理函数”打包成 `ncclCommEventCallback`（常作为首成员嵌入如 [[uploadWork_cleanup_t]]）挂到 `comm->eventCallbackQueue` 上。'
        '后续每次调用 `ncclCommPollEventCallbacks()`（`src/include/comm.h:705-729`）时，NCCL 会按队列顺序检查队头节点的 `event`：\n'
        '- 非阻塞模式（`waitSome = false`）：用 `cudaEventQuery(cb->event)` 探测，若 GPU 还没跑完（`cudaErrorNotReady`）就立刻停止轮询，不卡主线程；\n'
        '- 阻塞等待模式（`waitSome = true`，如销毁通信器时）：用 `cudaEventSynchronize(cb->event)` 等到事件完成，然后出队并调用 `cb->fn(comm, cb)` 回收资源。'
    ),
    life='典型用法见 `src/enqueue.cc:1245`：上传 work 缓冲时创建 `uploadWork_cleanup_t` 并入队到 `comm->eventCallbackQueue`；由 `ncclCommPollEventCallbacks()` 在后续发射或 `commDestroySync()` 时轮询触发并释放（同时销毁 `event`）。',
    m={
        'next': '指向队列中下一个 [[ncclCommEventCallback]] 节点的指针，由 `comm->eventCallbackQueue` 侵入式队列管理（按提交先后 FIFO 排序）。',
        'event': '关联的 CUDA 事件句柄（`cudaEvent_t`），记录在某个 CUDA 流上。只有当 GPU 执行流过这个事件点后，对应的 `fn` 才会被安全触发；回调结束时通常由 `fn` 销毁或复用该事件（如 `src/enqueue.cc:1145`）。',
        'fn': '事件完成后的回调函数指针，签名为 `ncclResult_t (*)(struct ncclComm* comm, struct ncclCommEventCallback* cb)`。收到 `comm` 和自身 `cb` 后释放与本次 GPU 异步操作绑定的临时主机缓冲、事件句柄及 `cb` 自身。',
    },
)

N[516] = dict(
    expect='ncclSharedResources',
    zh='父子通信器共享资源池',
    brief='存放可以在父子通信器之间共用的底层重资产：通道对端数组、操作计数、内部 CUDA 流、Proxy 线程和 GIN 状态。',
    key=True,
    what=(
        '在大模型多维并行（如张量并行 TP、流水线并行 PP、数据并行 DP）中，一个训练任务往往会基于全局通信器用 `ncclCommSplit()` 或 `ncclCommShrink()` 拆出很多子通信器。'
        '如果每个子通信器都重新申请一份通道缓冲、重新建一遍 NVLink/IB 连接、再起一套 Proxy 线程，显存和网卡 QP 资源很快就会耗尽。\n\n'
        '因此 NCCL 把通信器里“最重且可以复用”的那部分底层资源抽离出来，单独装进 `ncclSharedResources`：\n'
        '- 普通新建的通信器会创建一份属于自己的 `ncclSharedResources`（`refCount = 1`，`owner = comm`）。\n'
        '- 当 `ncclCommSplit` / `ncclCommShrink` 开启资源共享（[[ncclConfig_v22800.splitShare]] / `shrinkShare` = 1）时，子通信器直接让 `child->sharedRes = parent->sharedRes` 并把 `refCount` 加 1，'
        '通过 `comm->topParentRanks[]` 把子通信器的新 rank 号翻译成最顶层父通信器（top parent，代码中常缩写为 `tp`）的 rank 号，去索引共享数组 `peers[]`/`devPeers[]`。\n'
        '- 只有当最后一个引用它的通信器销毁、使 `refCount` 降到 `0` 时，这份共享资源才真正被释放。'
    ),
    life='由顶层父通信器在 `commAlloc()`（`src/init.cc:411-419`）中创建并初始化内部流和事件；在 `initTransportsRank()`（`src/init.cc:1236-1246`）补全 `tp*` 规模信息；子通信器共享时递增 `refCount`；在 `commFree()`（`src/init.cc:295-308`）中递减 `refCount`，归零时销毁所有共享流、事件、对端数组与 Proxy 状态。',
    analogy='就像一栋办公楼里的公共设施（电梯、宽带专线、前台保安）：最先租下整层楼的总公司（`owner`）把它们装好；后来拆出来的几个子公司（子通信器）只要拿着工牌号对照表（`topParentRanks`），就可以共用同一批电梯和宽带，直到最后一家公司搬走才统一拆掉。',
    sections={
        'refCount': '① 引用计数与归属',
        'peers': '② 共享通道对端数组与操作序号',
        'tpNRanks': '③ 顶层父通信器（top parent）的原始规模与映射表',
        'deviceStream': '④ 内部 CUDA 流、同步事件与持久图引用',
        'proxyState': '⑤ 共享 Proxy 代理线程与 GIN 状态',
    },
    m={
        'refCount': '引用计数（`int`）：当前有多少个通信器（顶层父通信器 + 共享它的子/孙通信器）正在指向这份 `ncclSharedResources`。每次有新通信器共享它时加 1，销毁时减 1，减到 `0` 时由 `commFree()` 释放整块资源。',
        'owner': '指向**最初创建这份共享资源的那个顶层父通信器**（[[ncclComm]] 指针）。初始化阶段多处用 `comm->sharedRes->owner == comm` 来判断“我是不是创建者，该由我来初始化共享字段，还是去读父通信器已经填好的值”（`src/init.cc:723,1236`）。',
        'peers': (
            '长度 `MAXCHANNELS`（64）的指针数组：第 `c` 项指向第 `c` 条通道的 **CPU 侧对端连接数组**（`struct ncclChannelPeer[tpNRanks]`，见 [[ncclChannelPeer]]）。'
            '在 `src/channel.cc:30-31` 中按顶层父通信器规模 `tpNRanks` 延迟分配；子通信器的 `channel->peers[r]` 会指向 `sharedRes->peers[c][topParentRanks[r]]`，实现底层连接复用。'
        ),
        'devPeers': (
            '长度 `MAXCHANNELS`（64）的指针数组：与 `peers` 一一对应，第 `c` 项指向 **GPU 显存**里的设备侧对端连接数组（`struct ncclDevChannelPeer[tpNRanks]`，见 [[ncclDevChannelPeer]]），供 GPU kernel 直接读取连接信息（`src/channel.cc:41-42`）。'
        ),
        'p2pOpCount': (
            '长度 `MAXCHANNELS`（64）的 64 位无符号整数数组：**每条通道独立的 P2P 操作计数器**。'
            '因为父子通信器共享底层连接，Proxy 代理线程必须用全局单调递增的序号来区分同通道上先后提交的 P2P 请求，防止父子通信器序号撞车（`src/enqueue.cc:1287,1301`）。'
        ),
        'collOpCount': (
            '64 位无符号整数：**共享的集合通信操作计数器**。每次发射包含集合通信的 [[ncclKernelPlan]] 时（`src/enqueue.cc:1266-1270`）递增，用于为共享同一套底层通道与 Proxy 的集合操作分配唯一递增值。'
        ),
        'tpNRanks': '顶层父通信器的总 rank 数（`tp` = top parent）。决定共享数组 `peers[c]`、`devPeers[c]` 和 `tpRankToLocalRank` 的真实长度（`src/init.cc:413`、`src/channel.cc:31`）。',
        'tpNLocalRanks': '顶层父通信器在当前节点上的本地 rank 总数（`src/init.cc:1237`）。',
        'tpNChannels': '顶层父通信器的集合通信通道总数（`src/init.cc:1239`）。子通信器共享资源时通道数不能超过这个上限。',
        'tpP2pNChannels': '顶层父通信器的 P2P 通道总数（`src/init.cc:1240`）。',
        'tpP2pChunkSize': (
            '顶层父通信器的 P2P 传输分块大小（字节）。子通信器初始化时会用 `std::min(comm->p2pChunkSize, sharedRes->tpP2pChunkSize)` 对齐（`src/init.cc:725`），保证共享 P2P 缓冲时不越界。'
        ),
        'magic': '顶层父通信器在初始化时生成的 64 位随机魔数（`src/init.cc:1238`），用于通信器校验与连接标识。',
        'tpRankToLocalRank': (
            '指向堆上 `int` 数组（长度为 `tpNRanks`）：**顶层父通信器的“全局 rank → 本地 localRank”映射表**（`src/init.cc:414,1241`）。'
            '子通信器可以通过 `topParentLocalRanks[i] = sharedRes->tpRankToLocalRank[topParentRanks[i]]`（`src/init.cc:1246`）快速得知自己某个 rank 在顶层父通信器里对应的本地 rank 号。'
        ),
        'deviceStream': (
            'NCCL 内部专用的**设备工作强流**（[[ncclStrongStream]]）。所有不需要绑在用户 CUDA 流上的内部显存初始化（如清零 `devPeers`、拷贝拓扑表）以及需要和用户流同步的内部 GPU 辅助任务都在这条流上执行，且与 CUDA Graph 捕获安全隔离。'
        ),
        'hostStream': (
            'NCCL 内部专用的**主机回调强流**（[[ncclStrongStream]]）。用于挂载 `cuLaunchHostFunc` 等主机侧异步任务（例如在 GPU 流到达某点时触发 Proxy 启动或资源回收），并且父子通信器共享它以保证跨通信器回调的串行安全。'
        ),
        'persistentRefs': (
            '引用计数（`int`）：当前有多少个**持久化的（即被 CUDA Graph 捕获的）[[ncclKernelPlan]]** 正在引用这份共享资源（`src/enqueue.cc:1543,1336`）。'
            '当 `persistentRefs > 0` 时，普通非图发射会额外探测 `hostStream` 事件以保证持久化图与即时通信之间的顺序安全（`src/enqueue.cc:1519`）。'
        ),
        'launchEvent': (
            '内部复用的 `cudaEvent_t`（创建时带 `cudaEventDisableTiming` 标志以降低开销，`src/init.cc:417`）。'
            '用于 Hopper/新驱动的 `CU_LAUNCH_ATTRIBUTE_LAUNCH_COMPLETION_EVENT`（`src/enqueue.cc:1627`），在“发射顺序隐式同步（`ncclImplicitOrderLaunch`）”模式下标记 kernel 已开始发射，让下一批操作无需等上一个 kernel 完全结束就能提前衔接。'
        ),
        'scratchEvent': (
            '内部复用的“草稿/临时同步事件”（`cudaEvent_t`，同样关闭计时，`src/init.cc:418`）。'
            '在 `enqueue.cc`、`transport.cc`、`p2p.cc`、`nvls.cc` 中频繁作为 `ncclStreamWaitStream(streamA, streamB, scratchEvent)` 的中转桥梁：先在 `streamB` 上 record，再让 `streamA` wait，省去每次同步反复创建/销毁 CUDA 事件的开销。'
        ),
        'proxyState': (
            '指向共享的 **Proxy 代理线程全局状态**（[[ncclProxyState]] 指针）。'
            'Proxy 线程负责帮 GPU 推进跨机网络（IB/Socket）和共享内存传输；父子通信器共享同一个 `proxyState` 就能共用后台代理线程与连接池，避免线程数爆炸。'
        ),
        'ginState': (
            '内嵌的 **GIN（GPU-Initiated Networking，GPU 主动发起网络通信）**状态结构体（[[ncclGinState]]）。'
            '保存对称内存 Device API 所需的 GIN 网络上下文、异步错误状态与代理进度信息（`src/init.cc:2714`），同样由父子通信器共享。'
        ),
    },
)

N[580] = dict(
    expect='ncclGroupJobState',
    zh='异步任务生命周期状态',
    brief='标记一个 [[ncclAsyncJob]] 后台线程目前处于“运行中 / 已跑完待回收 / 已回收”三个阶段中的哪一个。',
    what=(
        '在 `asyncJobLaunch()`（`src/group.cc:402-455`）中，NCCL 会把一批 [[ncclAsyncJob]] 分别交给多个 pthread 后台线程并发执行，'
        '同时主线程在循环里轮询它们的完成情况（这样一旦某个任务失败或触发了全局 abort，主线程能立刻把其他任务的 `abortFlag` 置 1 叫停大家，而不是死等在第一个 `pthread_join` 上）。\n\n'
        '本枚举（typedef 为 `ncclGroupJobState_t`）就是后台线程和主线程之间用原子操作（`__ATOMIC_RELEASE` / `__ATOMIC_ACQUIRE`）传递的 3 态状态机。'
    ),
    life='任务创建时初始化为 `ncclGroupJobRunning`；后台线程 `ncclAsyncJobMain()` 跑完 `job->func` 后原子写为 `ncclGroupJobDone`；主线程调用 `pthread_join()` 回收线程后置为 `ncclGroupJobJoined`。',
    m={
        'ncclGroupJobRunning': '数值 `0`：**后台线程正在运行**（初始状态）。主线程轮询看到它时，会标记 `jobsDone = false` 并稍作休眠（`usleep(1)`）继续下一轮检查。',
        'ncclGroupJobDone': '数值 `1`：**任务函数 `job->func` 已执行完毕，线程即将退出，但尚未 `pthread_join`**。主线程看到它后立即执行 `pthread_join(job->thread)` 回收线程资源、检查 `job->result`，再把状态改为 `ncclGroupJobJoined`。',
        'ncclGroupJobJoined': '数值 `2`：**线程已经完成回收（或单任务直接在当前线程同步跑完）**。后续轮询循环看到此状态可直接跳过（`src/group.cc:409,431`）。',
    },
)

N[581] = dict(
    expect='ncclAsyncJob',
    zh='通用后台异步任务基类',
    brief='NCCL 后台线程调度引擎的统一“任务包”基类，通信器初始化、销毁、预建连、非阻塞 Group 都继承自它。',
    key=True,
    what=(
        'NCCL 里有很多耗时且可能互相依赖的操作（例如单进程里同时初始化 8 张 GPU、多个通信器同时预建连、非阻塞模式下把整个 `ncclGroupEnd()` 扔到后台跑）。'
        '这些操作具体干的活各不相同，但“建线程 → 跑函数 → 出错时互相通知中止（abort） → 等待回收 → 失败回滚 → 释放任务内存”这套骨架流程完全一样。\n\n'
        '于是 NCCL 用 C 语言经典的“首成员组合实现继承”技巧设计了 `ncclAsyncJob`：'
        '具体的业务任务结构体——如 [[ncclCommInitRankAsyncJob]]、[[ncclCommFinalizeAsyncJob]]、[[ncclCommRevokeAsyncJob]]、[[ncclPreconnectJob]]、[[ncclPrepareTasksAndCollPreconnectJob]]、[[ncclGroupSymmetricJob]]、[[ncclGroupJob]]——'
        '都把 `struct ncclAsyncJob base` 放在自己的**第一个成员**。这样调度器只需操作 `ncclAsyncJob*` 和一条侵入式队列 `ncclAsyncJobs`，就能统一驱动所有异步任务。'
    ),
    life='由 `ncclAsyncLaunch()`（`src/group.cc:28`）填充回调函数和通信器 abort 指针并入队；在 `ncclGroupEndInternal()` 时转移到 [[ncclGroupJob.asyncJobs]]；由 `asyncJobLaunch()` 决定“单任务直接当前线程跑”还是“多任务并发起 pthread 跑”；最后由 `groupCleanup()` 或 `ncclAsyncJobComplete()` 调用 `undo`（若失败）和 `destructor` 释放。',
    analogy='就像快递公司的统一面单模板：不管是寄电脑（初始化通信器）还是寄书（预建连），外箱都贴着同一张标准面单——写着收件人（`comm`）、怎么处理（`func`）、出错怎么退件（`undo`）、拆箱怎么扔垃圾（`destructor`）和物流进度（`state`）。',
    sections={
        'next': '① 队列链接与线程执行',
        'func': '② 任务回调三件套（执行 / 回滚 / 销毁）',
        'state': '③ 状态与中止标志（Abort）联动',
        'comm': '④ 所属通信器与执行上下文标志',
    },
    m={
        'next': '指向队列中下一个 [[ncclAsyncJob]] 的指针，供侵入式队列 [[ncclIntruQueue]]（以 `ncclAsyncJob::next` 为链接成员）串联多个并发任务。',
        'thread': '执行本任务的 POSIX 后台线程句柄（`pthread_t`）。多任务并发时由 `pthread_create(&job->thread, ..., ncclAsyncJobMain, job)` 创建，完成后用于 `pthread_join` 回收。',
        'result': '任务执行结果（[[ncclResult_t]]）。由后台线程入口 `ncclAsyncJobMain()`（`src/group.cc:74`）保存 `job->func(job)` 的返回值，主线程回收后据此判断成败。',
        'func': '任务主体函数指针，签名为 `ncclResult_t (*)(struct ncclAsyncJob*)`。后台线程起来后核心就是调用 `job->func(job)`，例如 `ncclCommInitRankFunc`、`ncclP2PPreconnectFunc`、`groupLaunchNonBlocking` 等。',
        'undo': '失败回滚函数指针，签名为 `void (*)(struct ncclAsyncJob*)`（可为 `NULL`）。如果整个 Group 中途出错，清理函数 `groupCleanup()`（`src/group.cc:392`）会依次调用各任务的 `undo(job)` 撤销已做的副作用。',
        'destructor': '任务对象自身的释放函数指针，签名为 `void (*)(void*)`（通常为标准库 `free` 或自定义清理函数如 `ncclCommInitJobFree`）。任务彻底结束后负责释放子类任务结构体及其附属堆内存。',
        'state': '原子维护的任务生命周期状态（[[ncclGroupJobState]]：`Running` → `Done` → `Joined`），用于主线程轮询多个并发后台线程。',
        'abortFlag': '指向所属通信器主机侧中止标志（`comm->abortFlag`，`uint32_t*`）的指针。一旦同组其他任务失败或整个 Group 被 abort，`asyncJobLaunch()`（`src/group.cc:441`）会把它原子写为 `1`，让阻塞在网络/引导循环里的本任务及时退出。',
        'abortFlagDev': '指向所属通信器设备可见中止标志（`comm->abortFlagDev`，锁页主机内存 `uint32_t*`）的指针。与 `abortFlag` 同步置 `1`（`src/group.cc:442`），让正在 GPU 上轮询的 kernel 也能立即感知并安全退出。',
        'childAbortFlag': '指向子通信器主机侧中止标志（`comm->childAbortFlag`，`uint32_t*`，可为 `NULL`）的指针。当正在执行 `ncclCommSplit` / `ncclCommShrink` 时，如果父通信器这边发生中止，会连带把正在创建的子通信器也一起叫停（`src/group.cc:443-444`）。',
        'childAbortFlagDev': '指向子通信器设备可见中止标志（`comm->childAbortFlagDev`，`uint32_t*`，可为 `NULL`）的指针，与 `childAbortFlag` 配套通知子通信器设备端中止（`src/group.cc:445`）。',
        'comm': '指向本异步任务关联的通信器句柄（`ncclComm_t`，即 [[ncclComm]] 指针）。非阻塞模式下出错时会通过它调用 `ncclCommSetAsyncError(job->comm, error)` 登记异步错误。',
        'destroyFlag': (
            '整数标志（拷贝自 `comm->destroyFlag`，`src/group.cc:36`）：标记本任务是不是“销毁/中止通信器本身”的操作。'
            '为非 0 时，`groupCleanup()` 和 `asyncJobLaunch()` 不会再往它上面写异步错误或设置 `abortFlag`（避免在销毁过程中画蛇添足或访问已释放内存，`src/group.cc:390,440`）。'
        ),
        'isThreadMain': (
            '布尔标志：标记本任务是不是**直接在调用者主线程中同步执行**（`true`），而不是另起的新 pthread 线程（`false`）。'
            '在 `asyncJobLaunch()`（`src/group.cc:406-407`）中，如果队列里只有 1 个任务，为了省去建线程开销会直接在当前线程跑并把 `isThreadMain` 设为 `true`；任务函数据此决定要不要修改线程的 CPU 亲和性或切换 CUDA 设备（若在主线程跑则不应随意改掉用户线程的 CPU 绑核，`src/group.cc:139,196,207`）。'
        ),
    },
)

N[582] = dict(
    expect='ncclGroupJob',
    zh='Group 批处理总任务包',
    brief='在 `ncclGroupEnd()` 时把当前线程积攒的所有通信器任务和异步任务打包成一个整体，用于阻塞执行或交给后台线程非阻塞执行。',
    key=True,
    what=(
        '在 `ncclGroupStart()` 和 `ncclGroupEnd()` 之间，用户在当前线程里可能连续调用了多个通信器的初始化、P2P、集合通信、对称内存注册等 API。'
        '这些调用并不会立刻执行，而是先暂存在线程局部（`thread_local`）变量 `ncclGroupCommHead[]`、`ncclGroupCommPreconnectHead` 和 `ncclAsyncJobs` 里。\n\n'
        '等到最外层 `ncclGroupEnd()` 被调用时，`ncclGroupEndInternal()`（`src/group.cc:692-755`）会把上述线程局部变量全部**打包转移**进一个堆上分配的 `ncclGroupJob`：\n'
        '- **阻塞 Group（`ncclGroupBlocking == 1`）**：当前线程直接调用 `groupLaunch(&groupJob->base)` 同步跑完并立刻 `free(groupJob)`。\n'
        '- **非阻塞 Group（`ncclGroupBlocking == 0`）**：把 `groupJob` 挂到组内每一个参与通信器的 `comm->groupJob` 上（每挂一个就把 `groupRefCount` 加 1），然后新起一条后台 pthread 线程跑 `groupLaunchNonBlocking()`，主线程立刻返回 `ncclInProgress`。'
        '后续各通信器通过 `ncclCommGetAsyncError()` 发现后台跑完后调用 `ncclGroupJobComplete()`，最后一个通信器把 `groupRefCount` 减到 `0` 时释放 `groupJob`。'
    ),
    life='每次最外层 `ncclGroupEndInternal()`（`src/group.cc:692`）创建。阻塞模式在同函数末尾释放；非阻塞模式存活到所有参与通信器都调用完 `ncclGroupJobComplete()` / `ncclGroupJobAbort()` 且 `groupRefCount` 归零后释放（`src/group.cc:773,786`）。',
    analogy='就像餐厅服务员拿的一张“整桌合单”：顾客点菜（`GroupStart` 到 `GroupEnd`）时全记在服务员的临时便签（`thread_local`）上；点完后抄到正式总单（`ncclGroupJob`）上送去后厨。如果客人要边逛街边等（非阻塞），同桌的每位客人（每个 `comm`）都会拿到这张总单的联单号，等所有人都取完餐（`groupRefCount == 0`）总单才归档销毁。',
    m={
        'base': '内嵌的 [[ncclAsyncJob]] 基类。非阻塞模式下，`groupJob` 本身就是一个由 `pthread_create` 启动的顶级异步任务（`base.func = groupLaunchNonBlocking`，`src/group.cc:735`）。',
        'groupRefCount': '原子引用计数（`int`）：非阻塞模式下，记录当前有**多少个通信器**的 `comm->groupJob` 还指着这个 `ncclGroupJob`（`src/group.cc:714,728`）。每个通信器收尾时原子减 1，降到 `0` 时才安全 `free(groupJob)`。',
        'nonBlockingInit': '布尔标志：标记这个 `ncclGroupJob` 是否已成功以**非阻塞后台线程模式**启动（`src/group.cc:737` 置为 `true`）。`ncclGroupJobComplete()` / `ncclGroupJobAbort()` 会先检查此标志，确保只对真正起过后台线程的 Group 做 `pthread_join`。',
        'joined': '原子布尔标志：保证非阻塞模式下，即使多个通信器同时调用 `ncclGroupJobComplete()` 或 `ncclGroupJobAbort()`，也**只会由第一个抢到 `__atomic_exchange_n(&joined, true)` 的通信器执行一次 `ncclAsyncJobComplete()`（即 `pthread_join`）**，防止重复 join 崩溃（`src/group.cc:770,782`）。',
        'groupCommHead': (
            '长度 `ncclGroupTaskTypeNum`（3）的 [[ncclComm]] 链表头指针数组：从线程局部变量 `ncclGroupCommHead[]` 拷贝而来，'
            '分别按任务类别（见 [[ncclGroupTaskType]]：集合通信 `Collective`、对称内存注册 `SymRegister` 等）串起本 Group 中所有待执行的通信器（通过 `comm->groupNext[type]` 链接）。'
        ),
        'groupCommPreconnectHead': (
            '[[ncclComm]] 链表头指针：从线程局部变量 `ncclGroupCommPreconnectHead` 拷贝而来，串起本 Group 中**需要先做 P2P 预建连**的所有通信器（通过 `comm->preconnectNext` 链接，`src/group.cc:517`）。'
        ),
        'groupError': '记录本 Group 执行过程中遇到的错误码（[[ncclResult_t]]，初始 `ncclSuccess`）。',
        'abortFlag': 'Group 级别的布尔中止标志。当某个参与通信器调用 `ncclGroupJobAbort()`（`src/group.cc:783`）时原子置为 `true`，`asyncJobLaunch()` 轮询看到后会立刻把组内所有子任务的 `abortFlag` / `abortFlagDev` 全部置 `1`。',
        'asyncJobs': (
            '侵入式队列（[[ncclIntruQueue]]，节点类型为 [[ncclAsyncJob]]）：存放从线程局部变量 `ncclAsyncJobs` 转移过来的全部后台异步任务'
            '（如 `ncclCommInitRank`、`ncclCommFinalize`、P2P 预建连任务等，`src/group.cc:701`）。'
        ),
    },
)

N[1086] = dict(
    expect='graphInfo',
    zh='单算法拓扑图摘要信息',
    brief='定义在 `initTransportsRank()` 内部的局部结构体，用来把本机搜出的某一种算法的拓扑参数打包给所有 rank 互相交换对齐。',
    what=(
        '在通信器初始化阶段（`initTransportsRank()`，`src/init.cc:856`），每台机器上的 GPU 先各自根据**本机看到的硬件拓扑**（PCIe、NVLink、网卡）搜出 Ring、Tree、CollNet Direct、CollNet Chain、NVLS 等算法的通信图（[[ncclTopoGraph]]）。\n\n'
        '但在多机异构环境里，可能 A 机器有 4 张网卡能搜出 16 条通道，B 机器只有 2 张网卡只搜出 8 条通道；如果不把大家的图参数统一起来，有的 rank 跑 16 条通道、有的跑 8 条通道就会立刻死锁！'
        '因此每个 rank 把每种算法 [[ncclTopoGraph]] 里最关键的 8 个摘要字段拷进 `graphInfo`，装入 [[allGatherInfo]] 做一次全局 `bootstrapAllGather()`（代码里叫 **AllGather3**），'
        '收齐之后所有 rank 对每个字段分别取全集群最小值或最大值（`src/init.cc:1178-1186`），保证全集群步调完全一致。'
    ),
    life='仅作为局部类型定义在 `initTransportsRank()`（`src/init.cc:856-865`）函数体内，内嵌于 `allGather3Data[rank].graphInfo[]`；该函数返回前随 `allGather3Data` 一起释放。',
    m={
        'pattern': '该算法搜索出的通信图形态编码（拷贝自 [[ncclTopoGraph.pattern]]），例如 `NCCL_TOPO_PATTERN_RING`、`NCCL_TOPO_PATTERN_BALANCED_TREE`、`NCCL_TOPO_PATTERN_TREE`、`NCCL_TOPO_PATTERN_COLLNET_DIRECT` 等。AllGather3 后用它记录各节点的树形态并汇总 `comm->maxTreePattern`（`src/init.cc:1106,1187`）。',
        'nChannels': '本机为该算法搜索出的可用通道数（来自 [[ncclTopoGraph.nChannels]]）。全局汇总时对所有 rank **取最小值 `min`**（`src/init.cc:1179`），按“木桶短板”统一全集群通道数。',
        'sameChannels': '标志本机搜出的各条通道是否走相同的拓扑结构（来自 [[ncclTopoGraph.sameChannels]]）。全局汇总时取 **`min`**（只要有任意一台机器为 0，全集群都视为非同构通道，`src/init.cc:1180`）。',
        'bwIntra': '本机该算法的**机内（Intra-node）单通道估算带宽**（单位 GB/s，来自 [[ncclTopoGraph.bwIntra]]）。全局汇总时取 **`min`**（`src/init.cc:1181`），让后续性能调优模型以全集群最慢节点为准。',
        'bwInter': '本机该算法的**跨机（Inter-node）单通道估算带宽**（单位 GB/s，来自 [[ncclTopoGraph.bwInter]]）。全局汇总时取 **`min`**（`src/init.cc:1182`）。',
        'typeIntra': '机内最慢跳的互联类型编码（来自 [[ncclTopoGraph.typeIntra]]，数值越大表示路径越慢/越远，顺序为 `PATH_NVL` → `PATH_PIX` → `PATH_PHB` → `PATH_SYS`）。全局汇总时取 **`max`**（最差互联类型，`src/init.cc:1183`）。',
        'typeInter': '跨机路径的互联类型编码（来自 [[ncclTopoGraph.typeInter]]，同样数值越大越慢）。全局汇总时取 **`max`**（`src/init.cc:1184`）。',
        'crossNic': '该算法的通道是否需要跨越不同网卡（进出不同 NIC，来自 [[ncclTopoGraph.crossNic]]）。全局汇总时取 **`max`**（只要有机器跨网卡，就按跨网卡模式处理，`src/init.cc:1185`）。',
    },
)

N[1087] = dict(
    expect='allGatherInfo',
    zh='初始化 AllGather3 交换数据包',
    brief='定义在 `initTransportsRank()` 内部的局部结构体，承载每个 rank 在初始化第 3 次全局信息交换（AllGather3）中广播的全部拓扑与主机信息。',
    what=(
        '通信器初始化（`initTransportsRank()`）过程中，各个 rank 需要通过 Bootstrap 引导网络做几次全局 `AllGather` 来拼出整个集群的全貌。'
        '其中 **AllGather3**（`src/init.cc:1074-1215`）是最核心的一次拓扑同步：每个 rank 填好自己的一份 `allGatherInfo`，交换之后每个 rank 手里就拥有了 `allGather3Data[0..nRanks-1]`，由此一次性算出：\n'
        '- 整个集群一共有多少台物理机（`comm->nNodes`）、每个 rank 属于哪台机器（`comm->rankToNode`）以及每台机器有哪些卡（[[ncclNodeRanks]]）；\n'
        '- 集群里是不是混用了不同架构/厂商的 CPU（`cpuArch` / `cpuVendor`，混用时打印提示）；\n'
        '- 把所有机器的各算法图摘要 [[graphInfo]] 对齐到一致，并把所有 rank 的 [[ncclTopoRanks]] 交给 `ncclTopoPostset()` 拼出最终的全局 Ring 和 Tree 路线图。'
    ),
    life='仅作为局部类型定义在 `initTransportsRank()`（`src/init.cc:867-873`）内，按 `nranks` 个元素用 `ncclCalloc(&allGather3Data, nranks)` 分配，完成 `ncclTopoPostset()` 后释放。',
    m={
        'graphInfo': '长度 `NCCL_NUM_ALGORITHMS`（7）的 [[graphInfo]] 数组：按算法枚举下标分别存放本机对 Tree、Ring、CollNet Direct、CollNet Chain、NVLS、NVLS Tree、PAT 搜索出的图摘要参数（`src/init.cc:1076-1085`）。',
        'topoRanks': '内嵌的 [[ncclTopoRanks]] 结构体：由 `ncclTopoPreset()`（`src/init.cc:1091`）填充，记录本机内部在每条通道上的环出入口（`ringRecv`/`ringSend`）、树头尾和机内顺序；AllGather3 汇总后通过 `ringRecv[0]` 还能识别出哪些 rank 在同一台机器上（`src/init.cc:1101`）。',
        'cpuArch': '本机 CPU 指令集架构编号（拷贝自 `comm->cpuArch`，如 `NCCL_TOPO_CPU_ARCH_X86`、`NCCL_TOPO_CPU_ARCH_ARM`、`NCCL_TOPO_CPU_ARCH_POWER`）。AllGather3 后若发现集群内存在不同架构，会把 `comm->cpuArch` 设为 `NCCL_TOPO_CPU_ARCH_MIXED` 并打日志提示（`src/init.cc:1111-1124`）。',
        'cpuVendor': '本机 CPU 厂商编号（拷贝自 `comm->cpuVendor`，如 Intel、AMD、ARM 等）。若集群混用不同厂商 CPU，会把 `comm->cpuVendor` 设为 `NCCL_TOPO_CPU_VENDOR_MIXED`（`src/init.cc:1115-1127`）。',
        'localRanks': '整型字段：预留用于记录本节点内的本地 rank 数。经核实 NCCL 2.28.9 源码（`src/init.cc:872`），该字段在 `initTransportsRank()` 中**实际未被写入也未被读取**——各节点本地 rank 数改为根据 `topoRanks.ringRecv[0]` 划分节点后再统一统计进 `comm->nodeRanks[node].localRanks`（`src/init.cc:1132-1137`）。',
    },
)

N[1088] = dict(
    expect='ncclCommInitRankAsyncJob',
    zh='通信器初始化/拆分/收缩异步任务',
    brief='统一承载 `ncclCommInitRank*`、`ncclCommSplit`、`ncclCommShrink` 后台初始化流程的异步任务参数包。',
    key=True,
    what=(
        '在 NCCL 里，创建通信器有三大入口：\n'
        '1. **从零创建**：`ncclCommInitRank()` / `ncclCommInitRankConfig()` / `ncclCommInitRankScalable()` / `ncclCommInitAll()`；\n'
        '2. **按分组拆分**：`ncclCommSplit()`（从已有 `parent` 通信器按 `color` 分组、`key` 排序拆出子通信器）；\n'
        '3. **剔除成员收缩**：`ncclCommShrink()`（从 `parent` 中剔除 `excludeRanksList` 里的故障/多余 rank 生成新通信器）。\n\n'
        '这三种入口最终都会把各自的参数打包进同一个结构体 `ncclCommInitRankAsyncJob`，交由 `ncclAsyncLaunch()` 调度到统一核心函数 `ncclCommInitRankFunc()`（`src/init.cc:1530-1628`）执行——支持阻塞、非阻塞以及 `ncclGroupStart/End` 单进程多卡并发初始化。'
    ),
    life='由 `ncclCommInitRankDev()`（`src/init.cc:2002`）或 `commSplit()`（`src/init.cc:2607`）用 `ncclCalloc` 分配并入队；`ncclCommInitRankFunc()` 执行完后，由 `ncclCommInitJobFree()` 或 `childCommCleanupJob()` 负责释放 `commId` / `excludeRanksList` 以及本结构体。',
    sections={
        'base': '① 异步任务基类与目标通信器',
        'nranks': '② 从零创建（ncclCommInitRank*）专用参数',
        'parent': '③ 拆分（ncclCommSplit）专用参数',
        'excludeRanksList': '④ 收缩（ncclCommShrink）与日志信息',
    },
    m={
        'base': '内嵌的异步任务基类 [[ncclAsyncJob]]（首成员继承）。绑定主体函数 `ncclCommInitRankFunc` 及对应的清理析构函数。',
        'comm': '指向已经预分配好的新通信器结构体 [[ncclComm]]（在 `ncclCommSplit` 中，如果本 rank 传了 `color == NCCL_SPLIT_NOCOLOR`，则 `comm` 为 `NULL`，表示不参与新通信器）。',
        'newcomm': '指向**用户传入的 `ncclComm_t*` 输出参数地址**（二级指针）。仅在 `commSplit()`/`ncclCommShrink()` 中赋值（`src/init.cc:2610`），初始化成功后在 `src/init.cc:1614` 原子写回 `*job->newcomm = comm` 交付给用户。',
        'cudaDev': '本 rank 绑定的 **CUDA GPU 设备编号**（如 `0`~`7`）。后台线程起来后第一步就会调用 `cudaSetDevice(job->cudaDev)`，保证后续所有显存分配和拓扑探测都在正确的 GPU 上进行。',
        'nranks': '【InitRank 用 / Split&Shrink 反填】新通信器里的总 rank 数。从零创建时由用户直接传入；拆分或收缩时在 `ncclCommInitRankFunc()` 内部通过 `commGetSplitInfo()` 或 `getParentRanks()` 计算后回填到这里（`src/init.cc:1546-1548`）。',
        'myrank': '【InitRank 用 / Split&Shrink 反填】当前进程在新通信器中的 rank 编号（`0 ~ nranks - 1`）。从零创建时由用户传入；拆分或收缩时根据 `(color, key)` 或剔除表计算后回填。',
        'nId': '【InitRank 用】传入的 [[ncclUniqueId]] 个数。普通 `ncclCommInitRank` 固定为 `1`；`ncclCommInitRankScalable` 可大于 `1`，用于多 bootstrap root 并行加速超大规模初始化（注意若设置了 [[env:NCCL_COMM_ID]] 会强制缩为 `1`，`src/init.cc:2022`）。',
        'commId': '【InitRank 用】指向堆上新拷贝的 [[ncclUniqueId]] 数组（长度为 `nId`）。源码注释（`src/init.cc:2009-2013`）特别解释：之所以要专门 `ncclCalloc` 拷贝一份，一是支持异步初始化（用户栈变量可能已离开作用域），二是保证内存对齐满足强转为 [[ncclBootstrapHandle]] 的要求。',
        'parent': '【Split / Shrink 用】指向**父通信器** [[ncclComm]] 的指针。为 `NULL` 表示从零创建；非 `NULL` 表示从父通信器派生（此时不需要 `commId`，直接借用父通信器的 bootstrap 网络完成成员协商）。',
        'color': '【Split 用】分组颜色（`int`）。父通信器里传入相同 `color`（非负整数）的 rank 会被编进同一个子通信器；传入 `NCCL_SPLIT_NOCOLOR`（`-1`）的 rank 仍须参与集体握手，但不会创建子通信器（`src/init.cc:1550`）。',
        'key': '【Split 用】同色组内的排序键（`int`）。同一 `color` 的所有 rank 按 `key` 从小到大排序来决定它们在新子通信器里的 `myrank`；`key` 相等时保持它们在父通信器里的原相对顺序（`src/init.cc:1475`）。',
        'splitCount': '【Split 用】父通信器历史累计的拆分序号（`++comm->splitCount`，`src/init.cc:2621`）。会被喂进哈希函数生成子通信器唯一的 `commHash`（`src/init.cc:1555`），避免对同一个父通信器做两次相同的 split 时算出重复的哈希 ID。',
        'excludeRanksList': '【Shrink 用】指向堆上拷贝的 `int` 数组（长度 `excludeRanksCount`），列出要从父通信器中**剔除的父 rank 编号列表**（需已排序，如宕机故障节点上的 rank）。异步任务结束后在 `childCommCleanupJob()` 中释放（`src/init.cc:2545`）。',
        'excludeRanksCount': '【Shrink 用】`excludeRanksList` 中的元素个数。`ncclCommInitRankFunc()` 通过 `if (job->excludeRanksCount)`（`src/init.cc:1545`）来区分本次派生是 Shrink（收缩）还是 Split（拆分）。',
        'funcName': '长度 `NCCL_COMMINIT_FUNCNAME_LEN`（128）的字符数组：记录调用者 API 的名字（如 `"ncclCommInitRank"`、`"ncclCommSplit"`、`"ncclCommShrink"`），专门用来在 `Init START` / `Init COMPLETE` 日志里准确打印是哪个接口触发的初始化（`src/init.cc:1561,1593`）。',
    },
)

N[1089] = dict(
    expect='ncclCommFinalizeAsyncJob',
    zh='通信器结束/销毁/中止异步任务',
    brief='用于异步执行 `ncclCommFinalize()`、`ncclCommDestroy()`、`ncclCommAbort()` 的轻量任务包。',
    what=(
        '优雅结束通信器（`ncclCommFinalize`：等所有在途通信和内部流完成、停掉 Proxy）以及销毁/中止通信器（`ncclCommDestroy` / `ncclCommAbort`：同步收尾并回收资源）都可能涉及多卡等待或跨线程同步，'
        '并且用户可能在非阻塞通信器或 `ncclGroupStart/End` 里对多个通信器同时调用它们。\n\n'
        '本结构体把目标通信器包装成 [[ncclAsyncJob]]，交给 `ncclAsyncLaunch()` 调度执行 `commDestroySync()`（用于 Finalize）或 `commReclaim()`（用于 Destroy/Abort，负责进程内多卡协调释放）。'
    ),
    life='在 `ncclCommFinalize()`（`src/init.cc:2268`）、`ncclCommDestroy()`（`src/init.cc:2365`）或 `ncclCommAbort()`（`src/init.cc:2523`）中用 `ncclCalloc` 分配（也在 `commReclaim()` 内部临时栈上构造用于补做尚未 finalize 的同进程通信器，`src/init.cc:2330`）；任务完成后由 `destructor = free` 释放。',
    m={
        'base': '内嵌的异步任务基类 [[ncclAsyncJob]]（首成员继承）。根据调用入口绑定 `commDestroySync` 或 `commReclaim` 作为 `func`。',
        'comm': '指向要被 finalize、destroy 或 abort 的通信器句柄（`ncclComm_t`，即 [[ncclComm]] 指针）。',
    },
)

N[1090] = dict(
    expect='commSplitInfo',
    zh='通信器拆分时的 (key, color) 交换项',
    brief='`ncclCommSplit()` 期间每个 rank 通过 Bootstrap 全局交换的一对 `(key, color)` 数据。',
    what=(
        '调用 `ncclCommSplit(parent, color, key, &newcomm, config)` 时，父通信器里的每个 rank 只知道**自己**想进哪个颜色组（`color`）以及自己的排序权重（`key`），并不知道别人填了什么。\n\n'
        '因此 `commGetSplitInfo()`（`src/init.cc:1456-1495`）会分配一个长度为 `parent->nRanks` 的 `commSplitInfo` 数组，每个 rank 把自己的 `(color, key)` 填进 `info[parent->rank]`，'
        '然后调用 `bootstrapAllGather()` 让全员拿到每个人的选择；接着只需本地遍历一遍数组，挑出所有和自己 `color` 相同的 rank 按 `key` 插入排序，就能独立算出新子通信器的总人数 `nRanks`、自己的新编号 `myRank` 以及成员映射表 `parentRanksRet[]`。'
    ),
    life='仅在 `commGetSplitInfo()`（`src/init.cc:1460-1492`）函数内部临时 `ncclCalloc` 分配并在函数退出前 `free`。',
    example='父通信器有 4 个 rank，分别传入 `(color=0, key=10)`、`(color=1, key=0)`、`(color=0, key=5)`、`(color=1, key=0)`。AllGather 交换完 `commSplitInfo[4]` 后：color 0 组按 key 排为 `[rank 2, rank 0]`（rank 2 成为新 0 号、rank 0 成为新 1 号）；color 1 组按原顺序排为 `[rank 1, rank 3]`。',
    m={
        'key': '该 rank 传入的排序键（`int`）。同一 `color` 内的 rank 按 `key` 升序排列决定新 rank 号；`key` 相同则按在父通信器中的原 rank 号先后排列（稳定排序，`src/init.cc:1475`）。',
        'color': '该 rank 传入的分组颜色（`int`）。相同非负 `color` 的 rank 会进入同一个子通信器；`NCCL_SPLIT_NOCOLOR`（`-1`）表示不加入任何新子通信器。',
    },
)

N[1091] = dict(
    expect='ncclCommRevokeAsyncJob',
    zh='通信器撤销异步任务',
    brief='用于异步执行 `ncclCommRevoke()`（撤销通信器以安全停止在途操作并释放代理线程）的任务包。',
    what=(
        '`ncclCommRevoke(comm, revokeFlags)` 是 NCCL 2.28 中配合容错/动态伸缩使用的接口：它会先通知通信器中止当前挂起的工作，'
        '同步清空内部 `hostStream`/`deviceStream` 与回调队列，停掉并回收 Proxy 代理线程，然后把 `abortFlag` 复位为 `0`（`commRevokeAsync()`，`src/init.cc:2411-2445`），使后续安全清理或 `ncclCommShrink` 得以进行。\n\n'
        '本结构体把 `ncclCommRevoke()` 的核心工作 `commRevokeAsync()` 包装成 [[ncclAsyncJob]]，使其同样支持非阻塞通信器与 `ncclGroupStart/End` 批量撤销。'
    ),
    life='由 `ncclCommRevoke()`（`src/init.cc:2450` 附近）在通过参数和状态校验后 `ncclCalloc` 分配并经 `ncclAsyncLaunch()` 启动；完成后由 `destructor` 释放。',
    m={
        'base': '内嵌的异步任务基类 [[ncclAsyncJob]]（首成员继承）。绑定主体函数 `commRevokeAsync`。',
        'comm': '指向待撤销的通信器句柄（`ncclComm_t`，即 [[ncclComm]] 指针）。',
    },
)
