# -*- coding: utf-8 -*-
"""b18_ext_examples：第 19 章（外部插件参考实现与官方示例：examples/、ext-net/example、
ext-profiler/example、ext-profiler/inspector、ext-tuner/example，全章共 132 个类型，其中 74 个为 copyOf 自动继承，
本文件覆盖全部 58 个非副本类型、590 个成员键）。
严格对照 NCCL 2.28.9 源码（25 个头文件与源码文件）核实编写。"""

CHAPTER_INTRO = {
    'C19': (
        '第 18 章（C18）把 NCCL 开放给第三方生态的“插件合同”（网络/CollNet/GIN、环境变量、Profiler、Tuner 各版 ABI）全部讲清了；'
        '这一章带你走进源码根目录的 `examples/`、`ext-net/`、`ext-profiler/`、`ext-tuner/`，看看 NVIDIA 官方自己是如何**一砖一瓦把这些接口真正落地成可编译、可运行的外部动态库（`.so`）和教学程序**的。\n\n'
        '全章涵盖五大实战样板（其余 74 个从核心头文件逐字拷贝过来的 ABI 定义已通过副本继承自动关联）：\n'
        '1. **入门教学示例（`examples/`）**：单进程多线程（每 pthread 管理一张 GPU）与 MPI/pthread 双后端通用上下文（[[threadData_t]]、[[context_t]]）；\n'
        '2. **网络插件样板与远古兼容史（`ext-net/example/`）**：第三方插件仓库脱离 NCCL 源码树独立编译时自带的精简公共头，以及从最早期 [[ncclNet_v2_t]] 到 [[ncclNet_v5_t]] 的历史 ABI 演进化石（v6–v11 直接继承自 C18）；\n'
        '3. **剖析插件参考实现（`ext-profiler/example/`）**：一个完整的零热路径 `malloc` 剖析器——用每通信域环形对象池（[[context]]）与引用计数事件树（[[groupApi]] → [[collApi]]/[[p2pApi]]/[[kernelLaunch]] → [[collective]]/[[p2p]] → [[proxyOp]]/[[proxyStep]]/[[netPlugin]]/[[kernelCh]]）采集全链路轨迹并导出 Chrome Trace JSON；\n'
        '4. **生产级实时监控插件 Inspector（`ext-profiler/inspector/`）**：通过 Profiler v5 回调实时统计每个通信域的集合耗时、算法带宽与总线带宽（[[inspectorCommInfo]]、[[inspectorCollInfo]]、[[inspectorCompletedCollInfo]]），并由后台线程 [[inspectorDumpThread]] 借助轻量级状态机流式写入器 [[jsonFileOutput]] 定时落盘 NDJSON 日志；\n'
        '5. **CSV 规则调优插件与单测套件（`ext-tuner/example/`）**：读取 [[env:NCCL_TUNER_CONFIG_FILE]] 指定的 CSV 策略表（[[TuningConfig]] / [[TunerContext]]）按消息大小、节点数、流水线与注册缓冲动态覆写算法/协议/通道数，并附带完整的 15 项单元测试注册表（[[TestCase]]）。'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：官方示例程序 examples/ 的线程与运行上下文（2 个类型）
# ==============================================================================

N[0] = dict(
    expect='threadData_t',
    zh='单卡单线程示例的 pthread 参数包',
    brief='`examples/01_communicators/02_one_device_per_pthread/main.cc` 传给每个 `pthread_create` 工作线程的启动参数包，演示“一个进程开多条线程、每条线程绑定一张 GPU 并初始化一个 [[ncclComm]]”的经典编程模型。',
    what=(
        'Linux `pthread_create` 只能接收一个 `void*` 参数，所以多线程 NCCL 程序通常把本线程的编号、总 GPU 数、共享的 [[ncclUniqueId]] 以及存放通信域句柄的数组指针打成一个结构体传进去。\n'
        '每个 `thread_worker` 线程拿到它之后，按顺序做三件事：`cudaSetDevice(thread_id)` 绑定 GPU → `ncclCommInitRank(&comms[thread_id], num_gpus, commId, thread_id)` 加入同一个通信域 → 结束时先销毁通信域再销毁 CUDA Stream。'
    ),
    life='由 `main()` 在栈或堆上按 GPU 数量分配数组，创建线程时传入，等所有线程 `pthread_join` 后释放。',
    m={
        'thread_id': '当前工作线程的逻辑编号（`0` 到 `num_gpus - 1`），在本示例中同时充当绑定的 CUDA 设备号和传给 `ncclCommInitRank` 的 `rank` 号。',
        'num_gpus': '本次通信域的总卡数（即 `nranks`），所有线程拿到相同的值。',
        'commId': '主线程通过 `ncclGetUniqueId` 生成的唯一会话凭证（[[ncclUniqueId]]），按值拷贝给每条线程，让所有线程能互相握手汇合到同一个通信域。',
        'comms': '指向主线程分配的 `ncclComm_t` 句柄数组，本线程把初始化完成的通信域句柄写回 `comms[thread_id]`。',
    },
)

N[1] = dict(
    expect='context_t',
    zh='官方示例统一运行时上下文（MPI / pthread 双模）',
    key=True,
    brief='`examples/common/src/utils.cc` 封装的通用示例运行上下文，把“MPI 多进程模式”和“单机 pthread 多线程模式”抹平成同一套初始化/并发启动接口！',
    what=(
        'NCCL 官方教学示例希望同一份集合通信代码既能直接在本机用多线程跑起来（无需安装 MPI），也能加上 `MPI=1` 编译后跑在多机集群上。\n'
        '`context_t` 就是这份适配层的总控句柄：在 MPI 模式下记录进程的全局 rank、节点内 `local_device` 和广播后的 [[ncclUniqueId]]；在 pthread 模式下额外维护线程句柄数组 `threads` 和各线程 rank 表 `thread_ranks`，由 `thread_wrapper` 把用户示例函数 `func` 分发到每条线程执行。'
    ),
    life='由示例程序的 `main()` 定义并传给 `initialize()` 填充，驱动 `run()` 执行示例体后在 `finalize()` 中释放。',
    m={
        'total_ranks': '整个通信作业的总 Rank 数（MPI 模式下为 `MPI_Comm_size`，pthread 模式下为线程数/GPU 数）。',
        'devices_per_rank': '每个 Rank（进程或线程）负责管理的 GPU 数量（默认常见为 1，多卡单进程示例可大于 1）。',
        'local_device': '本节点内的本地 GPU 设备号（`0` 到单机卡数减 1），MPI 模式下通过按节点拆分通信域计算得出，pthread 模式下等于线程序号。',
        'my_rank': '当前执行单元在全局通信域中的 Rank 编号（传给 `ncclCommInitRank`）。',
        'nccl_id': '本上下文持有的 [[ncclUniqueId]] 实例（MPI 模式下由 rank 0 生成并 `MPI_Bcast` 广播到所有进程）。',
        'comm': '当前 Rank 对应的 NCCL 通信域句柄（`ncclComm_t`，指向内部 [[ncclComm]]）。',
        'nccl_unique_id': '指向共享 [[ncclUniqueId]] 的指针（pthread 模式下指向全局静态 `nccl_unique_id`，方便所有线程读取同一份握手凭证）。',
        'func': '待并发执行的示例回调函数指针（`void*` 泛化保存，由 `thread_wrapper` 强转回具体示例入口签名后调用）。',
        'threads': '仅在未定义 `MPI_SUPPORT`（pthread 模式）时存在：动态分配的 `pthread_t` 线程句柄数组，用于创建并 `pthread_join` 等待所有工作线程。',
        'thread_ranks': '仅在未定义 `MPI_SUPPORT`（pthread 模式）时存在：与 `threads` 一一对应的 Rank 编号数组，便于给每条线程传递专属身份。',
    },
)


# ==============================================================================
# 第二部分：ext-net/example 独立网络插件示例与历史 v2–v5 ABI 头文件（10 个类型）
# ==============================================================================

N[3] = dict(
    expect='ncclDebugLogSubSys',
    zh='外置插件精简版日志子系统位掩码（15 项）',
    brief='`ext-net/example/nccl/common.h` 自带的日志子系统掩码枚举（共 15 项，早于 `NCCL_PROFILE`/`NCCL_RAS` 加入时期），供独立编译的外置网络/调优/示例剖析插件传给 `logFunction` 过滤日志。',
    what=(
        '外部插件通常放在独立仓库里编译，不直接依赖整个 NCCL 源码树，因此会在插件自己的 `nccl/` 目录下附带一份轻量级公共头文件。\n'
        '本枚举与 NCCL 核心版的 [[ncclDebugLogSubSys]] 在前 14 个位完全一致（兼容 [[env:NCCL_DEBUG_SUBSYS]] 过滤），只是省略了较晚才引入的 `NCCL_PROFILE`（`0x4000`）和 `NCCL_RAS`（`0x8000`）；`ext-profiler/example`、`ext-tuner/basic` 和 `ext-tuner/example` 的副本均直接继承本定义。'
    ),
    life='作为 `flags` 实参传给 NCCL 注入的 `ncclDebugLogger_t` 回调，控制该条日志归属哪个子系统。',
    m={
        'NCCL_INIT': '`0x0001`：初始化、插件加载与建连阶段的日志。',
        'NCCL_COLL': '`0x0002`：集合通信调度与执行日志。',
        'NCCL_P2P': '`0x0004`：点对点通信（Send/Recv）日志。',
        'NCCL_SHM': '`0x0008`：节点内共享内存传输日志。',
        'NCCL_NET': '`0x0010`：网络插件（RDMA/Socket/自定义网络）的核心日志分类。',
        'NCCL_GRAPH': '`0x0020`：拓扑发现与环/树路径搜索日志。',
        'NCCL_TUNING': '`0x0040`：算法、协议与通道数调优日志（Tuner 插件最常用）。',
        'NCCL_ENV': '`0x0080`：环境变量读取与配置解析日志。',
        'NCCL_ALLOC': '`0x0100`：内存与缓冲池分配释放日志。',
        'NCCL_CALL': '`0x0200`：公开 API 调用追踪日志。',
        'NCCL_PROXY': '`0x0400`：Proxy 后台网络代理线程日志。',
        'NCCL_NVLS': '`0x0800`：NVLink Sharp（NVSwitch 组播）日志。',
        'NCCL_BOOTSTRAP': '`0x1000`：集群冷启动 Bootstrap 握手日志。',
        'NCCL_REG': '`0x2000`：用户缓冲区注册（Buffer Registration / MR 缓存）日志。',
        'NCCL_ALL': '`~0`（全 1 位掩码）：命中所有子系统，在开启任意子系统日志时都会输出。',
    },
)

N[4] = dict(
    expect='匿名枚举@common.h:17',
    zh='网络插件向 Profiler 上报事件的 4 种动作码',
    brief='`ext-net/example/nccl/common.h` 定义的 4 个动作常量，网络插件通过 `ncclProfilerCallback_t` 回调通知 Profiler “网络层细粒度事件（如一次 IB QP WR 或 Socket 读写）开始/更新/结束”。',
    what=(
        '从网络插件 v10（[[ncclNet_v10_t]]）开始，NCCL 把一个 `ncclProfilerCallback_t` 函数指针通过 `setNetAttr` / `init` 递给网络插件，让底层网卡也能把自己的异步收发事件挂到上层 [[proxyStep]] 下面。\n'
        '调用该回调时，第 2 个参数 `type` 就是本枚举里的 4 个值之一，告诉 Profiler 这次回调是要新建事件句柄、更新负载，还是停止计时。'
    ),
    life='仅在网络插件内部触发 `ncclProfilerCallback_t` 回调时作为动作类型传入。',
    m={
        'ncclProfilerNetEventStart': '`0`：开启一个新的网络插件子事件，Profiler 会分配事件对象并把句柄写回 `*eHandle`。',
        'ncclProfilerNetEventStop': '`1`：结束先前开启的网络插件子事件，记录 `stopTs` 停止时间戳。',
        'ncclProfilerNetEventUpdate': '`2`：事件仍在进行中，但需要更新其附加属性（例如实际发送/接收长度或状态），触发 `recordEventState(ncclProfilerNetPluginUpdate)`。',
        'ncclProfilerNetEventUpdateAndStop': '`3`：在一次回调中原子性地完成“更新最终数据 + 停止事件计时”，减少高频回调开销。',
    },
)

N[5] = dict(
    expect='ncclResult_t',
    zh='外置插件精简版错误码枚举（7 项）',
    brief='`ext-net/example/nccl/err.h` 提供的精简版 `ncclResult_t`（含 0–6 共 7 个经典错误码，不含较新的 `ncclInProgress`），保证独立编译的插件接口返回值与 NCCL 核心二进制兼容。',
    what=(
        '所有 NCCL 网络、剖析、调优插件的接口函数都返回 `ncclResult_t`。\n'
        '该精简头文件保留了从早期版本沿用至今的 7 个基础返回码（与核心版 [[ncclResult_t]] 的 `0`–`6` 数值完全对齐）；`ext-profiler/example`、`ext-tuner/basic` 和 `ext-tuner/example` 的副本均直接继承本定义。'
    ),
    life='贯穿全部外置插件函数指针的返回值约定。',
    m={
        'ncclSuccess': '`0`：操作成功完成。',
        'ncclUnhandledCudaError': '`1`：插件内部调用 CUDA API 时遇到未处理错误。',
        'ncclSystemError': '`2`：操作系统级错误（如内存分配 `malloc` 失败、文件/Socket/IB verbs 系统调用出错）。',
        'ncclInternalError': '`3`：插件内部不变量被破坏或遇到不可恢复的逻辑异常。',
        'ncclInvalidArgument': '`4`：NCCL 传入了非法参数（例如空指针、越界设备号或不支持的枚举值）。',
        'ncclInvalidUsage': '`5`：调用顺序或上下文使用方式非法（例如未初始化就调用收发、重复关闭句柄）。',
        'ncclRemoteError': '`6`：远端对等节点或网络链路发生错误（如对端断连、RDMA QP 进入错误态）。',
    },
)

N[6] = dict(
    expect='ncclNetDeviceType',
    zh='外置网络插件设备卸载类型枚举（v7–v10 精简版）',
    brief='`ext-net/example/nccl/net_device.h` 定义的网卡设备侧卸载能力枚举（仅含 Host 模式与 GPU Unpack 卸载，不含 2.28 核心新增的 GIN 枚举项），用于填充 `ncclNetProperties_v*_t.netDeviceType` 与 [[ncclNetDeviceHandle_v7_t]]。',
    what=(
        '普通网络插件只在 CPU 侧（Proxy 线程）收发数据包；而支持硬件卸载的高级网卡（如支持接收端乱序拆包写入 GPU 显存的网卡）需要把设备侧句柄交给 GPU 核函数。\n'
        '本枚举向 NCCL 声明该网卡属于哪种卸载模式：与核心版 [[ncclNetDeviceType]] 的前两个值完全一致（`0` 与 `1`），但尚未包含 2.28 引入的 GIN 设备端网络枚举。'
    ),
    life='在 `getProperties()` 查询网卡能力及 `connect()`/`accept()` 建立设备句柄时返回给 NCCL 核心。',
    m={
        'NCCL_NET_DEVICE_HOST': '`0`：标准主机模式，所有网络控制与数据进度均在 CPU 侧 Proxy 线程完成，GPU 核函数不直接操作网卡句柄。',
        'NCCL_NET_DEVICE_UNPACK': '`1`：启用 GPU 侧接收拆包卸载（需硬件与插件版本号匹配 `NCCL_NET_DEVICE_UNPACK_VERSION`），网卡把分散的数据包直接落地到显存并由 GPU 核函数消费元数据完成重组。',
    },
)

N[18] = dict(
    expect='ncclNet_v2_t',
    zh='历史网络插件 ABI v2 虚函数表（17 项）',
    brief='`ext-net/example/nccl/net_v2.h` 保留的最早期（NCCL 2.4 时代）网络插件接口表：尚未合并 `getProperties`，仍用独立的 `pciPath`/`ptrSupport` 查询，且 `flush` 为同步阻塞接口、收发不含 `tag` 与批量接收。',
    what=(
        'NCCL 2.28 核心加载器已经只原生加载 v6–v11（见 C18），但 `ext-net/example` 示例插件故意完整保留了从 v2 到 v11 的历史头文件，用来示范一个多版本兼容插件如何演进。\n'
        '对照 v2 → v3 → v4 → v5 → v6，初学者可以一眼看懂 NCCL 网络抽象是如何一步步长大的：\n'
        '- **v2（本结构）**：最原始的 17 个函数，`pciPath`/`ptrSupport` 分开查询，无网卡速率/端口/GUID 信息，无 `tag` 多路复用，`flush` 同步阻塞；\n'
        '- **v3（[[ncclNet_v3_t]]）**：合并 `pciPath`/`ptrSupport` 为 `getProperties`；\n'
        '- **v4（[[ncclNet_v4_t]]）**：把同步 `flush` 改为异步 `iflush`；\n'
        '- **v5（[[ncclNet_v5_t]]）**：引入 `tag` 匹配、多缓冲批量 `irecv(n, ...)` / `iflush(n, ...)`，并要求 `connect`/`accept` 非阻塞轮询。'
    ),
    life='旧版 NCCL（约 2.4）通过 `dlsym("ncclNetPlugin_v2")` 加载的静态常量虚表。',
    m={
        'name': '网络插件名称字符串（仅用于日志显示，如 `"Example"`）。',
        'init': '初始化插件并注入 NCCL 日志函数 `ncclDebugLogger_t`（此时尚未传入 Profiler 回调或配置参数）。',
        'devices': '查询本机可用网络适配器（NIC）数量并写入 `*ndev`。',
        'pciPath': 'v2 专属：返回第 `dev` 块网卡在 `/sys` 下的 PCIe 设备路径字符串（由插件分配、NCCL 调用 `free` 释放）；v3 起并入 `getProperties`。',
        'ptrSupport': 'v2 专属：查询第 `dev` 块网卡支持的内存类型位掩码（`NCCL_PTR_HOST` 或 `NCCL_PTR_HOST | NCCL_PTR_CUDA`）；v3 起并入 `getProperties`。',
        'listen': '在第 `dev` 块网卡上开启监听，输出建连句柄 `handle`（供带外交换）与本地监听对象 `*listenComm`。',
        'connect': '使用对端发来的 `handle` 发起主动建连，返回发送通信对象 `*sendComm`（v2 允许阻塞等待完成）。',
        'accept': '在监听端接受远端 `connect` 请求，返回接收通信对象 `*recvComm`。',
        'regMr': '在发送或接收通信对象上注册内存区域（`size` 当时还是 32 位 `int`！），返回内存句柄 `*mhandle`。',
        'deregMr': '注销先前 `regMr` 注册的内存区域并释放网卡页表资源。',
        'isend': '发起单缓冲区异步发送（无 `tag` 参数）；若当前队列满可返回 `*request == NULL` 让上层稍后重试。',
        'irecv': '发起单缓冲区异步接收（仅 1 个缓冲区、无 `tag` 与批量聚合）；返回异步请求句柄 `*request`。',
        'flush': 'v2/v3 同步刷新：阻塞直到通过 GPUDirect RDMA 收到显存的数据对 GPU 核函数完全可见（v4 起升级为异步 `iflush`）。',
        'test': '轮询异步请求 `request` 是否完成，完成时置 `*done = 1` 并通过 `*size` 返回实际传输字节数。',
        'closeSend': '关闭并释放发送端通信对象 `sendComm`。',
        'closeRecv': '关闭并释放接收端通信对象 `recvComm`。',
        'closeListen': '关闭并释放监听对象 `listenComm`。',
    },
)

N[19] = dict(
    expect='ncclNet_v3_t',
    zh='历史网络插件 ABI v3 虚函数表（16 项）',
    brief='`ext-net/example/nccl/net_v3.h` 定义的 v3 网络插件接口：用统一的 `getProperties`（[[ncclNetProperties_v4_t]] 别名）取代了 v2 分散的 `pciPath` 与 `ptrSupport`，让拓扑引擎能拿到网卡速率、端口与 GUID！',
    what=(
        '相比 [[ncclNet_v2_t]]，v3 把零散的设备属性查询合并为一个 `getProperties(dev, props)` 回调，一次性上报网卡名、PCIe 路径、芯片 GUID、显存直连能力、带宽速率、端口号和最大连接数，使 NCCL 拓扑搜索（C03）能精确建模多网卡带宽与同芯多口关系。\n'
        '注意此版本 `flush` 仍是同步阻塞函数，尚未改为异步 `iflush`。'
    ),
    life='旧版 NCCL（约 2.5）通过 `dlsym("ncclNetPlugin_v3")` 加载的静态常量虚表。',
    m={
        'name': '网络插件名称字符串（主要用于日志标识）。',
        'init': '插件初始化入口，接收 NCCL 日志回调 `logFunction`。',
        'devices': '返回可用网卡总数 `*ndev`。',
        'getProperties': 'v3 新增：填充 `ncclNetProperties_v3_t`（即 [[ncclNetProperties_v4_t]]），替代 v2 的 `pciPath` + `ptrSupport`。',
        'listen': '在指定网卡 `dev` 上建立监听端点并生成待交换的 `handle`。',
        'connect': '根据远端 `handle` 发起连接并输出发送句柄 `*sendComm`。',
        'accept': '在 `listenComm` 上接受连接并输出接收句柄 `*recvComm`。',
        'regMr': '注册 Host 或 CUDA 显存缓冲（`size` 仍为 `int`）并返回 `*mhandle`。',
        'deregMr': '注销 `mhandle` 对应的网卡内存注册。',
        'isend': '发起异步单缓冲发送（无 `tag`），返回异步句柄 `*request`（队列满时可返回 `NULL`）。',
        'irecv': '发起异步单缓冲接收（无 `tag`、不支持批量 `n`），返回 `*request`。',
        'flush': '同步 GPUDirect 刷盘屏障，确保网卡 DMA 写入显存的数据对 GPU 可见。',
        'test': '非阻塞检查异步请求 `request` 是否完成，并返回实际传输字节数 `*size`。',
        'closeSend': '关闭并销毁 `sendComm`。',
        'closeRecv': '关闭并销毁 `recvComm`。',
        'closeListen': '关闭并销毁 `listenComm`。',
    },
)

N[20] = dict(
    expect='ncclNetProperties_v4_t',
    zh='历史网络设备属性结构（v3/v4 共用）',
    brief='`ext-net/example/nccl/net_v4.h` 定义的早期网卡属性描述（共 7 个基础字段），被 v3 和 v4 网络插件共用；尚不含后续 v6 引入的 `latency`、`maxRecvs`、`netDeviceType` 等高级特性。',
    what=(
        '这是 NCCL 拓扑模块（C03 `topo.cc`）最早用来认识外部网卡的一张“硬件体检表”：记录了这块卡叫什么、插在哪条 PCIe 总线上、物理芯片 GUID 是多少（区分同一张双口/SR-IOV 网卡）、支不支持 GPUDirect CUDA 指针、端口线速多少 Mbps、以及最多能建多少条连接。\n'
        '对比 v6 的 [[ncclNetProperties_v6_t]]，可以清楚看到后期新增的多路聚合接收（`maxRecvs`）、网络延迟（`latency`）与设备卸载（`netDeviceType`）都是在这个 7 字段骨架上长出来的。'
    ),
    life='由 NCCL 在初始化阶段调用 `getProperties(dev, &props)` 临时填充，随后写入拓扑节点 `ncclTopoNode`。',
    m={
        'name': '网卡逻辑名称字符串（主要用于日志打印，如 `"mlx5_0"`）。',
        'pciPath': '该网卡在 Linux `/sys/devices/...` 中的 PCIe 路径，用于拓扑引擎判断它与哪张 GPU 共享同一个 PCIe Switch 或 NUMA 节点。',
        'guid': '网卡物理芯片的全局唯一标识符（64 位），用于识别同一张物理网卡上的多个 PCIe 功能（PF/VF）或多端口。',
        'ptrSupport': '支持的内存指针类型位掩码：`NCCL_PTR_HOST` 或 `NCCL_PTR_HOST | NCCL_PTR_CUDA`（启用 GPUDirect RDMA）。',
        'speed': '网卡端口线速，单位为 Mbps（例如 100 Gbps 记为 `100000`，200 Gbps 记为 `200000`）。',
        'port': '物理网卡上的端口号（通常从 1 开始，如双口卡的 Port 1 / Port 2）。',
        'maxComms': '单块网卡允许并发创建的通信对象（QP/连接）上限，供拓扑与通道规划避免超限。',
    },
)

N[21] = dict(
    expect='ncclNet_v4_t',
    zh='历史网络插件 ABI v4 虚函数表（16 项）',
    brief='`ext-net/example/nccl/net_v4.h` 定义的 v4 网络插件接口：关键演进是把同步阻塞的 `flush` 改成了**异步非阻塞的 `iflush`**，让 Proxy 线程在等 GDR 刷盘时不必卡死整条轮询流水线！',
    what=(
        '在 v2/v3 中，`flush()` 必须原地阻塞等 PCIe Read-after-Write 完成，这会拖慢同一个 Proxy 线程里其他通道的进度。\n'
        'v4 将其改为返回异步 `void** request` 的 `iflush()`，可以像 `isend`/`irecv` 一样交由 `test()` 统一轮询；其余接口签名（含 64 字节建连句柄上限 `NCCL_NET_HANDLE_MAXSIZE_V4`、单缓冲无 tag 收发）与 [[ncclNet_v3_t]] 保持一致。'
    ),
    life='旧版 NCCL（约 2.7–2.10）通过 `dlsym("ncclNetPlugin_v4")` 加载的静态常量虚表。',
    m={
        'name': '网络插件名称字符串（日志标识）。',
        'init': '初始化插件并注入日志回调 `logFunction`。',
        'devices': '返回本机可用网卡数量 `*ndev`。',
        'getProperties': '查询第 `dev` 块网卡属性并写入 [[ncclNetProperties_v4_t]]。',
        'listen': '在网卡 `dev` 上开始监听，生成最长 64 字节的建连句柄 `handle` 和监听对象 `*listenComm`。',
        'connect': '连接到远端 `handle` 并返回发送通信对象 `*sendComm`。',
        'accept': '接受对端连接并返回接收通信对象 `*recvComm`。',
        'regMr': '注册 Host 或 CUDA 内存区域并返回 `*mhandle`。',
        'deregMr': '注销 `mhandle` 对应的内存注册。',
        'isend': '异步单缓冲发送（无 `tag`），返回 `*request` 或 `NULL`（暂不可发）。',
        'irecv': '异步单缓冲接收（无 `tag`、单缓冲），返回 `*request`。',
        'iflush': 'v4 核心改进：发起**异步** GDR 刷盘请求并通过 `*request` 返回句柄，后续调用 `test()` 检查是否刷盘完毕（不再阻塞 Proxy 线程）。',
        'test': '轮询 `isend`/`irecv`/`iflush` 请求是否完成，完成时置 `*done = 1` 并写入 `*size`。',
        'closeSend': '关闭并释放 `sendComm`。',
        'closeRecv': '关闭并释放 `recvComm`。',
        'closeListen': '关闭并释放 `listenComm`。',
    },
)

N[22] = dict(
    expect='ncclNet_v5_t',
    zh='历史网络插件 ABI v5 虚函数表（16 项）',
    brief='`ext-net/example/nccl/net_v5.h` 定义的 v5 网络插件接口：三大里程碑升级——① `connect`/`accept` 改为严格非阻塞轮询；② `isend`/`irecv` 引入 `tag` 区分多通道；③ `irecv`/`iflush` 支持一次投递 `n` 个聚合缓冲区！',
    what=(
        'v5 是现代 NCCL 网络插件形态的真正奠基版本（连 `ncclNetProperties_v5_t` 都已经直接复用 [[ncclNetProperties_v6_t]]）：\n'
        '1. **非阻塞建连**：大规模集群启动时，如果某个对端还没就绪，`connect`/`accept` 绝不能卡死，而是返回 `ncclSuccess` 且将输出句柄置为 `NULL`，由 NCCL 反复重试直至建连完成；\n'
        '2. **Tag 与批量接收（Multi-Recv / Grouped Recv）**：为了支持共享连接与多对一聚合（如 AlltoAll / PXN 汇聚），`isend` 带上 `int tag`，`irecv` 和 `iflush` 升级为一次接收 `n` 个 `(data[i], sizes[i], tags[i], mhandles[i])` 数组，`test()` 也同步返回各条接收的长度数组 `sizes`。\n'
        '之后的 v6（[[ncclNet_v6_t]]，详见 C18）在此基础上主要扩展了 `regMrDmaBuf` 和 64 位 `size_t` 的内存注册能力。'
    ),
    life='旧版 NCCL（约 2.12）通过 `dlsym("ncclNetPlugin_v5")` 加载的静态常量虚表。',
    m={
        'name': '网络插件名称字符串（日志标识）。',
        'init': '初始化插件并接收日志回调 `logFunction`。',
        'devices': '返回可用网络适配器数量 `*ndev`。',
        'getProperties': '查询第 `dev` 块网卡属性（`ncclNetProperties_v5_t`，即 [[ncclNetProperties_v6_t]] 别名）。',
        'listen': '在网卡 `dev` 上开启监听并生成连接句柄 `handle`（最长 128 字节 `NCCL_NET_HANDLE_MAXSIZE`）。',
        'connect': 'v5 起要求**严格非阻塞**：尚未建连完成时返回 `ncclSuccess` 且 `*sendComm == NULL`，由上层循环轮询直到非空。',
        'accept': 'v5 起要求**严格非阻塞**：远端尚未连入时返回 `ncclSuccess` 且 `*recvComm == NULL`，由上层循环轮询直到非空。',
        'regMr': '在 `comm` 上注册内存区域并返回 `*mhandle`（仍为 32 位 `int size`，尚未支持 DMA-BUF）。',
        'deregMr': '注销已注册的 `mhandle`。',
        'isend': 'v5 新增 `int tag` 参数的异步发送，用于在共享连接或多路流中精准匹配对端 `irecv`。',
        'irecv': 'v5 升级为批量异步接收：一次提交 `n` 个缓冲区的指针数组 `data`、长度数组 `sizes`、标签数组 `tags` 与内存句柄数组 `mhandles`。',
        'iflush': 'v5 升级为批量异步 GDR 刷盘：一次对 `n` 个显存接收缓冲发起刷盘请求，返回统一 `*request`。',
        'test': '非阻塞检查异步请求完成状态；对批量 `irecv` 而言，`sizes` 指向长度为 `n` 的数组以回填每条消息的实际字节数。',
        'closeSend': '关闭并释放发送连接对象 `sendComm`。',
        'closeRecv': '关闭并释放接收连接对象 `recvComm`。',
        'closeListen': '关闭并释放监听对象 `listenComm`。',
    },
)

N[32] = dict(
    expect='ncclDataType_t',
    zh='外置插件精简版数据类型枚举（不含 FP8）',
    brief='`ext-net/example/nccl/types.h` 定义的精简版 NCCL 数据类型枚举（`ncclInt8` 到 `ncclBfloat16`，共 10 个数值 / 15 个别名枚举项），不含核心版 2.24+ 引入的 `ncclFloat8e4m3`/`ncclFloat8e5m2`。',
    what=(
        '独立编译的外置插件头文件副本保留了 NCCL 最经典的整数与浮点数据类型映射（与核心 [[ncclDataType_t]] 的 `0`–`9` 数值完全一致），用于插件接口签名中描述数据元素类型；`ext-profiler/example` 与 `ext-profiler/inspector` 中的 `nccl/types.h` 副本自动继承本定义。'
    ),
    life='作为参数或字段类型出现在外置网络/剖析插件头文件中（如需解析 FP8 字符串，Inspector 内部在 `inspector/nccl/common.h` 另有完整版枚举）。',
    m={
        'ncclInt8': '`0`：有符号 8 位整数（`int8_t`）。',
        'ncclChar': '`0`：`ncclInt8` 的同义别名。',
        'ncclUint8': '`1`：无符号 8 位整数（`uint8_t`）。',
        'ncclInt32': '`2`：有符号 32 位整数（`int32_t`）。',
        'ncclInt': '`2`：`ncclInt32` 的同义别名。',
        'ncclUint32': '`3`：无符号 32 位整数（`uint32_t`）。',
        'ncclInt64': '`4`：有符号 64 位整数（`int64_t`）。',
        'ncclUint64': '`5`：无符号 64 位整数（`uint64_t`）。',
        'ncclFloat16': '`6`：IEEE 754 半精度 16 位浮点数（FP16）。',
        'ncclHalf': '`6`：`ncclFloat16` 的同义别名。',
        'ncclFloat32': '`7`：IEEE 754 单精度 32 位浮点数（FP32）。',
        'ncclFloat': '`7`：`ncclFloat32` 的同义别名。',
        'ncclFloat64': '`8`：IEEE 754 双精度 64 位浮点数（FP64）。',
        'ncclDouble': '`8`：`ncclFloat64` 的同义别名。',
        'ncclBfloat16': '`9`：Brain Floating Point 16 位浮点数（BF16，大模型训练主力精度）。',
    },
)


# ==============================================================================
# 第三部分：ext-profiler/example 剖析插件参考实现与对象池事件树（20 个类型）
# ==============================================================================

N[33] = dict(
    expect='netPlugin',
    zh='示例剖析器：底层网络插件子事件节点',
    brief='`ext-profiler/example/event.h` 中挂在 [[proxyStep]] 下方的最细粒度网卡事件记录，按 `pluginType` 共用联合体同时承载 IB QP Work Request 与 Socket fd 读写轨迹！',
    what=(
        '当启用 `ncclProfileNetPlugin` 事件掩码且底层网络（内置 IB/Socket 或第三方 v10+ 网络插件）触发 Profiler 回调时，示例插件会在父级 [[proxyStep.net]] 数组里就地分配一个 `netPlugin` 节点（避免热路径 `malloc`）。\n'
        '它先按位拆解 `pluginId` 得到 `pluginType`（IB 或 Socket）和版本号 `pluginVer`，再把 `ncclProfilerNetIbDescr_v1_t`（`qp` 分支）或 `ncclProfilerNetSockDescr_v1_t`（`sock` 分支）里的网卡细节拷贝下来，最后导出到 Chrome Trace JSON 供性能分析。'
    ),
    life='内嵌于父级 [[proxyStep.net]] 静态数组（最多 `MAX_EVENTS_PER_REQ = 8` 个），随 [[proxyStep]] 创建并记录起止时间戳，在 `finalize` 时统一输出。',
    m={
        'type': '事件类型标识，固定填 `ncclProfileNetPlugin`，供 `updateEvent()` / `stopEvent()` 通过首字段 `*(uint64_t*)eHandle` 多态分派类型。',
        'pluginType': '从 `eDescr->netPlugin.id & NCCL_PROFILER_NET_TYPE_MASK` 提取的底层网络插件类别（如 `NCCL_PROFILER_NET_TYPE_IB` 或 `NCCL_PROFILER_NET_TYPE_SOCK`）。',
        'pluginVer': '从 `eDescr->netPlugin.id & NCCL_PROFILER_NET_VER_MASK` 提取的网络剖析描述体版本号（当前示例支持版本 `1`）。',
        'pluginEvent': '该网络插件内部定义的子事件码（IB 侧为 `ncclProfileQp`，Socket 侧为 `ncclProfileSocket`）。',
        'qp': '匿名联合体的 InfiniBand / RoCE QP 事件分支：记录一次 RDMA Work Request 的详细元数据。',
        'qp.device': '发送或接收该 RDMA 请求的 IB 网卡设备序号（`dev`）。',
        'qp.qpNum': '执行本次 RDMA 传输的队列对编号（Queue Pair Number）。',
        'qp.opcode': 'InfiniBand Verbs 操作码（`ibv_wr_opcode`，例如 RDMA Write with Immediate）。',
        'qp.wr_id': 'Work Request ID，用于关联单次发包投递与 CQ 完成事件。',
        'qp.length': '本次 QP Work Request 传输的数据字节数（可能在 `Update` 回调中刷新为实际完成长度）。',
        'sock': '匿名联合体的 TCP Socket 事件分支：记录一次 Socket 读写操作的元数据。',
        'sock.fd': '执行网络收发的 Linux Socket 文件描述符。',
        'sock.op': 'Socket 操作方向/类型编码（发送或接收）。',
        'sock.length': '本次 Socket 操作传输的数据字节数。',
        'startTs': '事件开始时间戳（相对插件启动 `startTime` 的单调时钟微秒数）。',
        'stopTs': '事件结束时间戳（微秒，在 `stopEvent` 回调写入）。',
        'parent': '回指所属的父级代理步进事件 [[proxyStep]]，构成 `NetPlugin → ProxyStep → ProxyOp → Coll/P2p` 树形层级。',
    },
)

N[37] = dict(
    expect='kernelCh',
    zh='示例剖析器：GPU 核函数单通道执行事件节点',
    brief='`ext-profiler/example/event.h` 中挂在 [[collective]] 或 [[p2p]] 下的单个 GPU Channel 核函数执行记录，同时采集 Host 单调时钟与 GPU 硬件 `globaltimer` 纳秒时间戳！',
    what=(
        '一个集合或点对点任务通常会并行占满多个 GPU Channel（如 16 或 32 个 SM 通道）。\n'
        'NCCL 在 Proxy 轮询到某通道 GPU 核函数真正开始跑、以及跑到末尾触发 `ncclProfilerKernelChStop` 时，会分别通过 v4/v5 Profiler 回调送来该通道从 GPU 硬件寄存器 `%%globaltimer` 读出的精确纳秒时刻，示例插件把它们存在 `parent->kernel[channelId]` 里，并用原子引用计数通知父事件何时全部通道收工。'
    ),
    life='内嵌于父级 [[collective.kernel]] 或 [[p2p.kernel]] 数组（按 `channelId` 下标直接定位），在 `KernelChStart` 时给父事件 `refCount++`，`KernelChStop` 时 `refCount--`。',
    m={
        'type': '事件类型标识（注意此处类型为 `uint8_t` 而非 `uint64_t`，需与 `updateEvent` 读取首字节注意区分），填 `ncclProfileKernelCh`。',
        'channelId': '该事件对应的 GPU 通信通道号（`0` 到 `MAX_CHANNELS - 1`）。',
        'parent': '指向所属任务级父事件（[[taskEventBase]]，实际为 [[collective]] 或 [[p2p]] 的基类首部），结束时触发父事件 `refCount--`。',
        'startTs': 'Host 侧观测到该通道核函数启动的相对微秒时间戳。',
        'stopTs': 'Host 侧观测到该通道核函数停止的相对微秒时间戳。',
        'startGpuClk': 'GPU 侧硬件全局时钟（`globaltimer` 寄存器）记录的该通道核函数启动纳秒值（取自 `eDescr->kernelCh.pTimer`）。',
        'stopGpuClk': 'GPU 侧硬件全局时钟记录的该通道核函数结束纳秒值（在 `ncclProfilerKernelChStop` 状态回调中写入），`stopGpuClk - startGpuClk` 即真实 GPU 核函数耗时！',
    },
)

N[38] = dict(
    expect='proxyStep',
    zh='示例剖析器：Proxy 单步 Chunk 传输事件节点',
    brief='`ext-profiler/example/event.h` 中记录 Proxy 线程单个网络切片（Step）全周期等待阶段的事件节点，用 `timestamp[3]` 精准拆分“等 GPU / 等对端 / 等网卡 / 等 Flush”各段耗时！',
    what=(
        '大消息在跨机传输时会被切成一连串定长 Chunk（Step），由 Proxy 线程逐片搬运。\n'
        '每个 `proxyStep` 内嵌在父级 [[proxyOp.step]] 环形槽里，借助 `recordEventState` 记录 3 个关键状态拐点时间戳（发送侧：`GPUWait → PeerWait → SendWait`；接收侧：`RecvWait → RecvFlushWait → RecvGPUWait`），下方还挂着最多 8 个底层 [[netPlugin]] 子事件，是排查“跨机慢到底卡在 GPU 还是网卡”的显微镜。'
    ),
    life='内嵌于父级 [[proxyOp.step]] 数组（按 `stepCount++ % MAX_STEPS` 循环槽位分配），在 `ProxyStepStart` 初始化，随状态迁移填入 `timestamp[]`，在 `ProxyStepStop` 记录 `stopTs`。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileProxyStep`（供首字段多态分派）。',
        'state': '当前步进所处的最新状态索引（`0`–`2`，对应 `PROXY_STEP_SEND_*` 或 `PROXY_STEP_RECV_*` 宏）。',
        'step': '该切片在当前通道流水线中的单调递增步号（来自 `eDescr->proxyStep.step`）。',
        'isSend': '方向标志：`1` 表示发送方向（`timestamp` 对应 GPUWait / PeerWait / SendWait），`0` 表示接收方向（对应 RecvWait / RecvFlushWait / RecvGPUWait）。',
        'timestamp': '长度为 `PROXY_STEP_MAX_STATES`（3）的状态转折点微秒时间戳数组，分别记录该切片进入三个子等待阶段的确切时刻，用于火焰图切片着色。',
        'startTs': '该 Step 启动时的相对微秒时间戳。',
        'stopTs': '该 Step 完成时的相对微秒时间戳。',
        'parent': '回指所属的父级 [[proxyOp]] 代理操作事件。',
        'net': '固定长度数组（`MAX_EVENTS_PER_REQ = 8`），原地存放隶属于本 Step 的底层网卡子事件（[[netPlugin]]），零动态分配。',
        'nNetEvents': '已写入 `net[]` 数组的底层网卡子事件数量（原子递增分配槽位）。',
    },
)

N[39] = dict(
    expect='proxyOp',
    zh='示例剖析器：Proxy 单通道代理操作事件节点',
    brief='`ext-profiler/example/event.h` 中对应一次 [[ncclProxyOp]] 的完整剖析事件，既可挂在同进程的 [[collective]]/[[p2p]] 下，也可在跨进程 PXN 代发场景下独立存放在全局 `detachPool` 中！',
    what=(
        '当集合通信或 P2P 需要经过 Proxy 线程做跨机网络收发时，NCCL 会为每个通道创建一个 `ProxyOp` 事件。\n'
        '示例插件里有一个很巧的细节：如果启用了 PXN（Proxy over NVLink，由同机另一张卡的进程替自己发网卡），回调传来的 `eDescr->proxyOp.pid` 与本进程 `pid` 不同，说明父级 `collective`/`p2p` 对象在另一个进程地址空间里，无法解引用 `parentObj`！此时插件会把该 `proxyOp` 放入由 [[env:NCCL_PROFILE_PROXY_DETACH_POOL_SIZE]] 控制的全局 `detachPool` 独立记录，避免跨进程野指针崩溃。'
    ),
    life='同进程时内嵌在父级 [[collective.op]] 或 [[p2p.op]] 数组中并增加父级 `refCount`；PXN 跨进程时从全局 `detachPool` 环形池分配，在 `ProxyOpStop` 时写 `stopTs` 并推进引用计数或 `detachPoolDone`。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileProxyOp`。',
        'channelId': '该 Proxy 操作归属的通信通道编号。',
        'pid': '发起该任务的原始进程 PID（用于与本进程 `getpid()` 比对，判断是否属于跨进程 PXN 孤立代理操作）。',
        'rank': '发起该代理操作的 NCCL 逻辑 Rank 编号。',
        'peer': '本次网络发送或接收的对端 Rank 编号。',
        'nSteps': '该代理操作总共需要搬运的网络切片（Step）总数。',
        'chunkSize': '单个网络切片（Chunk）的字节大小。',
        'isSend': '方向标识：`1` 为发送操作，`0` 为接收操作。',
        'transSize': '本次代理操作实际累计传输的总字节数（在状态更新/结束回调中由 `eStateArgs->proxyOp.transSize` 填充）。',
        'startTs': 'ProxyOp 开始入队/追踪的相对微秒时间戳。',
        'progrTs': 'ProxyOp 真正进入 `ncclProfilerProxyOpInProgress_v4`（开始由 Proxy 线程实际推进网络收发）的微秒时间戳，与 `startTs` 之差可衡量排队等待时间。',
        'stopTs': 'ProxyOp 全部 Step 完成后的相对微秒时间戳。',
        'stepCount': '已分配/处理过的子步进计数，用 `stepCount++ % MAX_STEPS` 循环索引下方 `step[]` 数组。',
        'step': '长度为 `MAX_STEPS`（1024）的环形槽数组，原地存放该 ProxyOp 下辖的所有 [[proxyStep]] 事件。',
        'parent': '指向同进程父级 [[taskEventBase]]（[[collective]] 或 [[p2p]]）；若是跨进程 PXN 代理操作则置为 `NULL`。',
    },
)

N[40] = dict(
    expect='proxyCtrl',
    zh='示例剖析器：Proxy 后台线程控制面事件节点',
    brief='`ext-profiler/example/event.h` 中追踪 Proxy 后台进度线程自身状态（空闲、活跃、休眠、唤醒、挂载新操作）的事件节点，用来判断 Proxy 线程是忙不过来还是在干等任务。',
    what=(
        '与隶属于某次具体集合任务的 [[proxyOp]] 不同，`proxyCtrl` 追踪的是 Proxy 线程本体的“工作节律”：什么时候因为没活干去休眠（`Sleep`）、什么时候被主线程唤醒（`Wakeup`）、什么时候批量追加新操作（`Append` → `AppendEnd`）以及一次追加了几个操作（`appended`）。\n'
        '它们存放在 [[context.proxyCtrlPool]] 环形池（容量由 [[env:NCCL_PROFILE_PROXY_CTRL_POOL_SIZE]] 控制），在插件退出时单独打印到 JSON 轨迹中。'
    ),
    life='从 [[context.proxyCtrlPool]] 环形池按需槽位分配，记录每次状态区间起止时间，在 `finalize` 时遍历导出并释放。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileProxyCtrl`。',
        'ctx': '指向所属通信域的剖析上下文 [[context]]。',
        'startTs': '本次 Proxy 线程控制面状态区间的起始微秒时间戳。',
        'stopTs': '本次控制面状态区间的结束微秒时间戳。',
        'state': '当前控制面状态码（对应 [[ncclProfilerEventState_t]] 中的 `ncclProfilerProxyCtrlIdle` ~ `ncclProfilerProxyCtrlAppendEnd`）。',
        'appended': '在 `AppendEnd` 状态回调中记录本次批量向 Proxy 线程追加挂载的操作总数（`eStateArgs->proxyCtrl.appendedProxyOps`）。',
    },
)

N[41] = dict(
    expect='taskEventBase',
    zh='示例剖析器：集合与 P2P 任务事件的公共基类头',
    brief='`ext-profiler/example/event.h` 用 C 风格组合实现的任务级事件基类，作为 [[collective]] 与 [[p2p]] 的第一个成员，使两者可以放进同一条侵入式链表并共享引用计数生命周期！',
    what=(
        '在 C/C++ 插件中，一个 [[collApi]]、[[p2pApi]] 或旧版 [[group]] 下可能同时挂着集合任务（[[collective]]）和点对点任务（[[p2p]]）。\n'
        '把 `taskEventBase` 放在 [[collective.base]] 和 [[p2p.base]] 的首偏移位置后，不仅可以用通用的 `taskEventQueueEnqueue`/`Dequeue` 模板把两类事件串在同一条链表里，还能让 `updateEvent()` 和子事件（[[proxyOp]] / [[kernelCh]]）通过统一的 `taskEventBase*` 指针操作 `refCount` 并逐级向上唤醒父事件回收！'
    ),
    life='作为 [[collective]] 与 [[p2p]] 的嵌入式头部存在，从 `collPool`/`p2pPool` 分配并挂入父级事件队列，待所有子 `proxyOp`/`kernelCh` 归零 `refCount` 后才标记真正完成。',
    m={
        'type': '事件类型标识（`ncclProfileColl` 或 `ncclProfileP2p`），位于偏移 0，支持多态分派。',
        'rank': '发起该通信任务的本卡 Rank 编号。',
        'func': '通信原语名称字符串（如 `"AllReduce"`、`"Send"`、`"Recv"`）。',
        'refCount': '原子引用计数：每启动一个子 [[proxyOp]] 或 [[kernelCh]] 时加 1，子事件结束时减 1；归零时说明 GPU 核函数与网络代理已全部收尾，触发向上级 `parent` 级联更新。',
        'parent': '指向父级 API 事件（v5 为 [[collApi]] / [[p2pApi]]，v4 兼容路径为 [[group]]），用 `void*` 兼容多类父节点。',
        'next': '侵入式单向链表指针，用于在父级 `eventHead`/`eventTail` 队列中串联同一组/同一次 API 派生的多个任务事件。',
        'startTs': '任务进入执行追踪时的相对微秒时间戳。',
        'stopTs': '任务完成时间戳：先在 Host 入队结束时写入初步 `stopTs`，待 `refCount` 归零时更新为真实全异步完成时刻。',
    },
)

N[42] = dict(
    expect='collective',
    zh='示例剖析器：集合通信执行任务事件节点',
    brief='`ext-profiler/example/event.h` 中记录单次集合通信执行期（如 AllReduce / AllGather）的完整事件体，内嵌全部通道的 [[proxyOp]] 二维表与 [[kernelCh]] 数组，是整棵追踪树承上启下的核心枢纽！',
    what=(
        '用户调用一次 `ncclAllReduce`（对应上层 [[collApi]]）后，NCCL 内部排程器会生成一个执行级 `Coll` 任务，确定具体的算法（Ring/Tree/NVLS/PAT）、协议（LL/LL128/Simple）、通道数和 Warp 数。\n'
        '`collective` 把这些运行时决策参数完整记录下来，同时在内部直接预留了最多 32 个通道、每通道最多 32 个代理操作（`2 * MAX_OPS`，兼容 PAT 等高扇出算法）的 [[proxyOp]] 槽位和 32 个 [[kernelCh]] 槽位，做到采集过程零堆分配。'
    ),
    life='从 [[context.collPool]] 环形池分配（池大小由 [[env:NCCL_PROFILE_COLL_POOL_SIZE]] 控制），挂载到父级 [[collApi]] 或 [[group]] 队列中，等下属所有通道的核函数与代理完成后收尾。',
    m={
        'base': '嵌入式公共任务基类 [[taskEventBase]]（位于偏移 0，保存 `type = ncclProfileColl`、`rank`、`func`、`refCount`、`parent`、`next` 与 `startTs`/`stopTs`）。',
        'seqNumber': '该集合通信在当前通信域中的单调递增序列号，用于跨 Rank 对齐同一次集合操作！',
        'sendBuff': '发送缓冲区显存地址（仅作地址标识用于日志与轨迹分析，插件不解引用）。',
        'recvBuff': '接收缓冲区显存地址。',
        'count': '本次集合操作处理的数据元素个数。',
        'root': '有根集合（Broadcast / Reduce）的根 Rank 编号；无根集合通常为 `-1` 或 `0`。',
        'datatype': '数据类型名称字符串（如 `"ncclFloat32"`、`"ncclBfloat16"`）。',
        'nChannels': 'NCCL 为本次集合任务实际分配的 GPU 通信通道数。',
        'algo': 'NCCL 实际选用的集合算法名称字符串（如 `"Ring"`、`"Tree"`、`"NVLS"`、`"PAT"`）。',
        'proto': 'NCCL 实际选用的通信协议名称字符串（`"LL"`、`"LL128"` 或 `"Simple"`）。',
        'nWarps': '每个 CTA（线程块）用于执行本次集合核函数的 Warp 数量。',
        'op': '二维内嵌数组 `proxyOp[MAX_CHANNELS][2*MAX_OPS]`：按通道原地存放该集合任务派生的全部 [[proxyOp]] 代理操作（每通道最多 32 个，满足 PAT 等多连接算法需求）。',
        'nProxyOps': '长度为 `MAX_CHANNELS` 的计数器数组，记录每个通道当前已分配到 `op[ch][]` 中的代理操作个数。',
        'kernel': '长度为 `MAX_CHANNELS` 的内嵌数组，按 `channelId` 存放每个通道的 GPU 核函数执行事件 [[kernelCh]]。',
    },
)

N[43] = dict(
    expect='p2p',
    zh='示例剖析器：点对点（Send/Recv）执行任务事件节点',
    brief='`ext-profiler/example/event.h` 中记录单次点对点传输任务（Send 或 Recv）执行期信息的事件节点，结构比 [[collective]] 更紧凑，每通道预留 1 个 [[proxyOp]] 与 1 个 [[kernelCh]]。',
    what=(
        '对应于用户调用 `ncclSend`/`ncclRecv` 后在 NCCL 内部生成的 P2P 执行任务。\n'
        '因为点对点任务只面对单一 `peer` 对端、也没有复杂的 Ring/Tree/PAT 多扇出代理，所以它的 `op` 数组只需一维 `[MAX_CHANNELS]` 即可，同样内嵌 [[taskEventBase]] 作为首成员，实现与 [[collective]] 统一的队列管理和引用计数回收。'
    ),
    life='从 [[context.p2pPool]] 环形池分配（池大小由 [[env:NCCL_PROFILE_P2P_POOL_SIZE]] 控制），挂载到父级 [[p2pApi]] 或 [[group]] 的任务链表上。',
    m={
        'base': '嵌入式公共任务基类 [[taskEventBase]]（位于偏移 0，保存 `type = ncclProfileP2p`、`refCount`、`parent` 与时间区间）。',
        'func': '内部预留的字节型原语标记字段（实际字符串原语名存于 `base.func`）。',
        'buff': '本次 Send 或 Recv 使用的数据缓冲区地址。',
        'count': '传输的数据元素数量。',
        'datatype': '数据类型名称字符串（如 `"ncclFloat16"`）。',
        'peer': '点对点通信的对端 Rank 编号。',
        'nChannels': '本次 P2P 传输切分使用的 GPU 通道数量。',
        'op': '长度为 `MAX_CHANNELS` 的内嵌 [[proxyOp]] 数组，按 `channelId` 原地存储每条通道的跨机代理操作事件。',
        'kernel': '长度为 `MAX_CHANNELS` 的内嵌 [[kernelCh]] 数组，按 `channelId` 原地存储每条通道的 GPU 核函数执行事件。',
    },
)

N[44] = dict(
    expect='group',
    zh='示例剖析器：v4 兼容任务组（Group）事件节点',
    brief='`ext-profiler/example/event.h` 中对应 `ncclProfileGroup` 的逻辑任务组事件，用于向后兼容 Profiler v1–v4 的事件层级（v5 中顶层已升级为 [[groupApi]]）。',
    what=(
        '在 Profiler v5 之前，事件树的最顶层是 `Group` 事件（对应一次 `ncclGroupEnd` 提交的整批通信任务），下面直接挂着 [[collective]] 和 [[p2p]] 任务链表。\n'
        '到了 v5，NCCL 引入了更贴近用户视角的 [[groupApi]] / [[collApi]] / [[p2pApi]] / [[kernelLaunch]] 顶层 API 层；为了兼容旧版本核心，`event.h` 仍保留了 `struct group` 和 [[context.groupPool]]，但在 v5 的 `finalize` 导出路径中改为以 [[groupApi]] 作为根遍历打印。'
    ),
    life='从 [[context.groupPool]] 环形池分配（池大小由 [[env:NCCL_PROFILE_GROUP_POOL_SIZE]] 控制），用 `refCount` 跟踪挂在 `eventHead..eventTail` 下的子任务何时全数完成，归零后推进 `groupPoolBase` 回收槽位。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileGroup`。',
        'ctx': '指向所属通信域上下文 [[context]]，回收时用于推进 `ctx->groupPoolBase`。',
        'groupId': '本组事件的单调递增序号（取自 `groupPoolIndex`）。',
        'refCount': '引用计数：记录当前尚未完成的子事件数量，归零时写最终 `stopTs` 并释放槽位。',
        'eventHead': '下属子任务链表（[[taskEventBase]]，含 [[collective]]/[[p2p]]）的队头指针。',
        'eventTail': '下属子任务链表的队尾指针，支持 O(1) 尾部入队。',
        'startTs': 'Group 事件开始的相对微秒时间戳。',
        'stopTs': 'Group 事件结束的相对微秒时间戳。',
        'next': '预留链表指针，用于将多个 `group` 节点串联成队列。',
    },
)

N[45] = dict(
    expect='collApi',
    zh='示例剖析器：v5 集合 API 调用事件节点',
    brief='`ext-profiler/example/event.h` 中对应 v5 新增 `ncclProfileCollApi` 的事件节点，记录用户调用 `ncclAllReduce`/`ncclAllGather` 等集合 API 的 Host 侧参数与完整耗时，下挂内部派生的 [[collective]] 任务队列！',
    what=(
        '很多时候用户想知道：“我调用了一次 `ncclAllReduce`，从 API 入口到它拆解成的内部任务、核函数和网络包全部做完，整条链路是怎样的？”\n'
        'v5 的 `collApi` 就是夹在 [[groupApi]] 和底层执行任务 [[collective]] 之间的那一层桥梁：它记录了用户传入的 `stream`、是否处于 CUDA Graph 捕获期（`graphCaptured`）以及原始 `func`/`count`/`datatype`/`root`，同时通过 `eventHead`/`eventTail` 串起它触发的所有底层 [[taskEventBase]] 子事件。'
    ),
    life='从 [[context.collApiPool]] 环形池分配（受 [[env:NCCL_PROFILE_COLL_API_POOL_SIZE]] 控制）并入队到父级 [[groupApi.collApiEvents]]；等 `refCount` 归零后写入最终 `stopTs`、推进 `collApiPoolBase` 并向上递归更新父级 [[groupApi]]。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileCollApi`。',
        'parent': '指向所属的顶层 [[groupApi]] 事件（一次独立的集合调用在 NCCL 内部也会隐式包在一个深度为 1 的 GroupApi 里）。',
        'ctx': '指向所属通信域的剖析上下文 [[context]]。',
        'collApiId': '本次 `collApi` 事件在池中的单调递增 ID。',
        'refCount': '引用计数：统计下属尚未完结的 [[collective]] 等子任务，归零时回收槽位并通知 `parent`。',
        'stream': '用户调用该集合 API 时传入的 `cudaStream_t`。',
        'func': '集合 API 名称字符串（如 `"AllReduce"`、`"ReduceScatter"`）。',
        'count': '用户请求的元素个数。',
        'datatype': '数据类型名称字符串。',
        'root': '根 Rank 编号（有根集合有效）。',
        'graphCaptured': '布尔标志：该集合 API 是否是在 CUDA Graph 捕获（`cudaStreamBeginCapture`）期间调用的。',
        'eventHead': '该集合 API 派生出的底层 [[taskEventBase]]（主要是 [[collective]]）子事件队头指针。',
        'eventTail': '底层子事件队尾指针。',
        'startTs': '用户进入集合 API 的相对微秒时间戳。',
        'stopTs': '集合 API 结束/全部子任务完成时的相对微秒时间戳。',
        'next': '侵入式链表指针，供父级 [[groupApi.collApiEvents]]（[[profilerQueue]]）串联同组内多次集合 API 调用。',
    },
)

N[46] = dict(
    expect='p2pApi',
    zh='示例剖析器：v5 点对点 API 调用事件节点',
    brief='`ext-profiler/example/event.h` 中对应 v5 新增 `ncclProfileP2pApi` 的事件节点，记录用户调用 `ncclSend`/`ncclRecv` 的 Host 侧上下文与耗时，并下挂底层 [[p2p]] 执行事件链表。',
    what=(
        '与 [[collApi]] 形成对称设计：每当用户在 Group 内（或单独）调用 `ncclSend`/`ncclRecv` 时，插件从 [[context.p2pApiPool]] 取出一个 `p2pApi` 节点并挂入父级 [[groupApi.p2pApiEvents]] 队列。\n'
        '这样在导出的 Chrome Trace 火焰图里，就能把一次 `ncclGroupStart ... ncclSend/ncclRecv ... ncclGroupEnd` 中成百上千次 P2P 调用清晰地分门别类展示出来。'
    ),
    life='从 [[context.p2pApiPool]] 环形池分配（受 [[env:NCCL_PROFILE_P2P_API_POOL_SIZE]] 控制），随下属 [[p2p]] 事件完成使 `refCount` 归零后回收，并级联更新父级 [[groupApi]]。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileP2pApi`。',
        'parent': '指向所属的父级 [[groupApi]] 事件。',
        'ctx': '指向所属通信域上下文 [[context]]。',
        'p2pApiId': '本次 `p2pApi` 事件在池中的单调递增 ID。',
        'refCount': '引用计数：统计尚未完结的子级 [[p2p]] 任务，归零后回收本槽位并通知 `parent`。',
        'func': '点对点 API 名称字符串（`"Send"` 或 `"Recv"`）。',
        'stream': '用户传入的 `cudaStream_t`。',
        'count': '传输的数据元素数量。',
        'datatype': '数据类型名称字符串。',
        'graphCaptured': '布尔标志：该 P2P API 是否处于 CUDA Graph 捕获状态。',
        'eventHead': '下属底层 [[taskEventBase]]（[[p2p]]）任务队列的头指针。',
        'eventTail': '下属底层任务队列的尾指针。',
        'startTs': '进入 P2P API 时的相对微秒时间戳。',
        'stopTs': 'P2P API 结束/子任务全部完成时的相对微秒时间戳。',
        'next': '侵入式链表指针，供父级 [[groupApi.p2pApiEvents]] 串联同组内所有点对点 API 调用。',
    },
)

N[47] = dict(
    expect='kernelLaunch',
    zh='示例剖析器：v5 CUDA 核函数发射事件节点',
    brief='`ext-profiler/example/event.h` 中对应 v5 新增 `ncclProfileKernelLaunch` 的轻量事件节点，专门度量 Host 侧向指定 `cudaStream_t` 提交 NCCL GPU 核函数的 CPU 发射耗时！',
    what=(
        '在一次 `ncclGroupEnd` 提交阶段，NCCL 会把聚合好的工作计划打包发射成一个或多个 CUDA Kernel（`cudaLaunchKernelExC`）。\n'
        '把核函数发射单独拆成 `kernelLaunch` 事件挂在 [[groupApi.kernelLaunchEvents]] 下面，可以让开发者一眼看出 CPU 侧驱动发射本身是不是瓶颈（例如驱动锁竞争、频繁小 Kernel 发射开销等）。'
    ),
    life='从 [[context.kernelLaunchPool]] 环形池分配（受 [[env:NCCL_PROFILE_KERNEL_LAUNCH_POOL_SIZE]] 控制），挂载到父级 [[groupApi.kernelLaunchEvents]]；发射返回即写入 `stopTs` 并通知父级，在父级 [[groupApi]] 槽位被复用时批量归还。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileKernelLaunch`。',
        'parent': '指向所属的父级 [[groupApi]] 事件。',
        'stream': '本次核函数被发射到的目标 `cudaStream_t`。',
        'kernelLaunchId': '本次核函数发射事件的单调递增 ID。',
        'startTs': '开始调用 CUDA 核函数发射 API 前的相对微秒时间戳。',
        'stopTs': 'CUDA 核函数发射返回后的相对微秒时间戳。',
        'next': '侵入式链表指针，用于挂入父级 [[groupApi.kernelLaunchEvents]] 队列。',
    },
)

N[48] = dict(
    expect='groupApi',
    zh='示例剖析器：v5 顶层分组 API 事件根节点',
    brief='`ext-profiler/example/event.h` 中整个 Profiler v5 事件树的**最顶层根节点**，把一次 `ncclGroupStart` 到 `ncclGroupEnd` 期间产生的所有 [[p2pApi]]、[[collApi]] 和 [[kernelLaunch]] 全部收拢在同一把大伞下！',
    what=(
        '在 Profiler v5 架构下，任何通信 API（哪怕用户没显式写 `ncclGroupStart/End`，NCCL 内部也会自动包一层隐式 Group）都以一个 `groupApi` 作为根节点。\n'
        '它不仅用三条侵入式 [[profilerQueue]] 队列分别挂接组内的 P2P API、集合 API 和核函数发射事件，还通过 `endOfncclGroupStartTs` 和 `startOfncclGroupEndTs` 这两个中间刻度，把整个周期细切为三段：`ncclGroupStart` 耗时 → 用户循环调用各 API 耗时 → `ncclGroupEnd` 规划与发射耗时！'
    ),
    life='从 [[context.groupApiPool]] 环形池分配（受 [[env:NCCL_PROFILE_GROUP_API_POOL_SIZE]] 控制）；当新事件复用旧槽位时，会先把旧节点三条队列里的子事件全部清空并归还对应子池；`finalize` 时遍历整个池导出完整树形 JSON。',
    m={
        'type': '事件类型标识，固定为 `ncclProfileGroupApi`。',
        'ctx': '指向所属通信域的剖析上下文 [[context]]。',
        'groupApiId': '本次 `groupApi` 在池中的单调递增序号。',
        'refCount': '引用计数：追踪组内所有 [[collApi]]、[[p2pApi]]、[[kernelLaunch]] 及其底层异步任务是否全数完结，归零时写最终 `stopTs` 并推进 `groupApiPoolBase`。',
        'graphCaptured': '布尔标志：该 Group API 是否处于 CUDA Graph 捕获状态。',
        'groupDepth': '嵌套 `ncclGroupStart` 的深度计数（最外层提交时归 1/0）。',
        'p2pApiEvents': '侵入式队列（[[profilerQueue]]），按调用顺序串联本组内所有 [[p2pApi]] 子事件。',
        'collApiEvents': '侵入式队列（[[profilerQueue]]），按调用顺序串联本组内所有 [[collApi]] 子事件。',
        'kernelLaunchEvents': '侵入式队列（[[profilerQueue]]），按发射顺序串联本组内所有 [[kernelLaunch]] 子事件。',
        'endOfncclGroupStartTs': '收到 `ncclProfilerEndGroupApiStart` 状态回调时记录的时间戳，标记 `ncclGroupStart()` 刚返回的时刻。',
        'startOfncclGroupEndTs': '收到 `ncclProfilerBeginGroupApiEnd` 状态回调时记录的时间戳，标记用户进入 `ncclGroupEnd()` 的时刻。',
        'startTs': '进入 `ncclGroupStart()` 时的相对微秒时间戳。',
        'stopTs': '结束时间戳（先记录 `ncclGroupEnd()` 返回时刻，待所有异步子事件归零后再刷新为全量完结时刻）。',
        'next': '预留链表指针，供队列化管理 `groupApi` 实例。',
    },
)

N[49] = dict(
    expect='context',
    zh='示例剖析器：每通信域上下文与 8 大环形事件对象池',
    key=True,
    brief='`ext-profiler/example/event.h` 定义的每通信域（per-comm）核心句柄，内含通信域标识和 8 套完全预分配的环形事件对象池，确保高频剖析回调全程零 `malloc`/`free`！',
    what=(
        'NCCL 初始化每个通信域时会调用一次 `exampleProfilerInit()`，插件就为该通信域分配一个 `struct context` 并把指针交还给 NCCL 存在 [[ncclComm]] 里，之后该通信域的所有事件回调都会把这份 `context` 传回来。\n'
        '为了让剖析开销降到极低，插件把 8 类顶层/中层事件（`groupApi`、`collApi`、`p2pApi`、`kernelLaunch`、`group`、`coll`、`p2p`、`proxyCtrl`）全部做成**定长环形缓冲区（Ring Buffer Pool）**：\n'
        '- `*Pool`：启动时 `calloc` 一次性申请的数组；\n'
        '- `*PoolIndex`：原子递增的写入游标（取模定位槽位）；\n'
        '- `*PoolBase`：已回收可复用槽位的基准水位线（当 `Index - Base` 达到池容量时自动静默丢弃新事件以防覆盖未完成事件）；\n'
        '- 池大小分别由 8 个 `NCCL_PROFILE_*_POOL_SIZE` 环境变量配置（如 [[env:NCCL_PROFILE_COLL_POOL_SIZE]] 等），退出 `finalize` 时把最近一圈的事件导出到 [[env:NCCL_PROFILE_DUMP_FILE]] 指定的 `{prefix}_{commHash}_{rank}.json` 文件！'
    ),
    life='在 `exampleProfilerInit()` 分配并初始化，随通信域全程存活，在 `exampleProfilerFinalize()` 导出 JSON 后逐一 `free` 所有对象池及自身。',
    sections={
        'commName': '通信域身份元数据',
        'groupApiPoolSize': 'v5 API 级事件对象池（GroupApi / CollApi / P2pApi / KernelLaunch）',
        'groupPoolSize': '执行任务级与 Proxy 控制面事件对象池（Group / Coll / P2p / ProxyCtrl）',
    },
    m={
        'commName': '通信域可读名称（来自 `init()` 参数，若用户未通过配置命名则可能为空）。',
        'commHash': '通信域的 64 位唯一哈希 ID（`commId`），用于拼接输出文件名 `{dump}_{commHash}_{rank}.json`。',
        'nranks': '该通信域内的总 Rank 数。',
        'rank': '当前通信域实例所属的本地 Rank 编号。',
        'groupApiPoolSize': '预留的 `groupApiPool` 容量字段（对应 [[env:NCCL_PROFILE_GROUP_API_POOL_SIZE]]，默认 256）。',
        'groupApiPoolBase': '`groupApiPool` 的已回收基准下标，每次某个 [[groupApi]] 引用计数归零时原子加 1，腾出可复用槽位。',
        'groupApiPoolIndex': '`groupApiPool` 的单调递增分配游标，通过 `index % groupApiPoolSize` 映射数组槽位。',
        'groupApiPool': '预分配的 [[groupApi]] 环形对象池数组指针。',
        'collApiPoolSize': '预留的 `collApiPool` 容量字段（对应 [[env:NCCL_PROFILE_COLL_API_POOL_SIZE]]，默认 256）。',
        'collApiPoolBase': '`collApiPool` 的已回收基准下标，随 [[collApi]] 完结或父级清理而原子递增。',
        'collApiPoolIndex': '`collApiPool` 的原子递增分配游标。',
        'collApiPool': '预分配的 [[collApi]] 环形对象池数组指针。',
        'p2pApiPoolSize': '预留的 `p2pApiPool` 容量字段（对应 [[env:NCCL_PROFILE_P2P_API_POOL_SIZE]]，默认 256）。',
        'p2pApiPoolBase': '`p2pApiPool` 的已回收基准下标。',
        'p2pApiPoolIndex': '`p2pApiPool` 的原子递增分配游标。',
        'p2pApiPool': '预分配的 [[p2pApi]] 环形对象池数组指针。',
        'kernelLaunchPoolSize': '预留的 `kernelLaunchPool` 容量字段（对应 [[env:NCCL_PROFILE_KERNEL_LAUNCH_POOL_SIZE]]，默认 256）。',
        'kernelLaunchPoolBase': '`kernelLaunchPool` 的已回收基准下标（在父级 [[groupApi]] 槽位被重置复用时归还）。',
        'kernelLaunchPoolIndex': '`kernelLaunchPool` 的原子递增分配游标。',
        'kernelLaunchPool': '预分配的 [[kernelLaunch]] 环形对象池数组指针。',
        'groupPoolSize': '预留的 `groupPool` 容量字段（对应 [[env:NCCL_PROFILE_GROUP_POOL_SIZE]]，默认 256）。',
        'groupPoolBase': '`groupPool` 的已回收基准下标（v4 兼容 [[group]] 事件回收水位）。',
        'groupPoolIndex': '`groupPool` 的原子递增分配游标。',
        'groupPool': '预分配的 [[group]] 环形对象池数组指针。',
        'collPoolSize': '预留的 `collPool` 容量字段（对应 [[env:NCCL_PROFILE_COLL_POOL_SIZE]]，默认 256）。',
        'collPoolBase': '`collPool` 的已回收基准下标。',
        'collPoolIndex': '`collPool` 的原子递增分配游标。',
        'collPool': '预分配的 [[collective]] 环形对象池数组指针。',
        'p2pPoolSize': '预留的 `p2pPool` 容量字段（对应 [[env:NCCL_PROFILE_P2P_POOL_SIZE]]，默认 256）。',
        'p2pPoolBase': '`p2pPool` 的已回收基准下标。',
        'p2pPoolIndex': '`p2pPool` 的原子递增分配游标。',
        'p2pPool': '预分配的 [[p2p]] 环形对象池数组指针。',
        'proxyCtrlPoolSize': '预留的 `proxyCtrlPool` 容量字段（对应 [[env:NCCL_PROFILE_PROXY_CTRL_POOL_SIZE]]，默认 16）。',
        'proxyCtrlPoolBase': '`proxyCtrlPool` 的已回收基准下标。',
        'proxyCtrlPoolIndex': '`proxyCtrlPool` 的原子递增分配游标。',
        'proxyCtrlPool': '预分配的 [[proxyCtrl]] 环形对象池数组指针。',
    },
)

N[53] = dict(
    expect='匿名枚举@net_ib_v1.h:12',
    zh='示例剖析器自带：IB 网卡剖析子事件掩码',
    brief='`ext-profiler/example/nccl/net_ib_v1.h` 自带的 InfiniBand 剖析子事件位掩码（独立头文件副本），定义 `ncclProfileQp` 以识别 [[ncclProfilerNetIbDescr_v1_t]] 中的 QP Work Request 事件。',
    what=(
        '与 NCCL 核心 `src/include/plugin/profiler/net_ib_v1.h` 中的定义完全等价；因为独立编译的外置剖析插件无法直接 `#include` NCCL 内部路径，所以在插件目录下自带了该头文件，供 `exampleProfilerStartEvent` 校验 `descr->type == ncclProfileQp` 后写入 [[netPlugin.qp]]。'
    ),
    life='编译期常量，用于与 `ncclProfilerNetIbDescr_v1_t.type` 比对。',
    m={
        'ncclProfileQp': 'bit 0（`0x01`）：标识底层 IB 网络插件上报的是一条 InfiniBand Queue Pair Work Request 事件。',
    },
)

N[57] = dict(
    expect='匿名枚举@net_socket_v1.h:12',
    zh='示例剖析器自带：Socket 网卡剖析子事件掩码',
    brief='`ext-profiler/example/nccl/net_socket_v1.h` 自带的 Socket 剖析子事件位掩码（独立头文件副本），定义 `ncclProfileSocket` 以识别 [[ncclProfilerNetSockDescr_v1_t]] 中的 Socket 读写事件。',
    what=(
        '与核心 `src/include/plugin/profiler/net_socket_v1.h` 语义一致，供 `ext-profiler/example` 插件在收到 `NCCL_PROFILER_NET_TYPE_SOCK` 事件时校验 `descr->type == ncclProfileSocket` 并填充 [[netPlugin.sock]]。'
    ),
    life='编译期常量，用于与 `ncclProfilerNetSockDescr_v1_t.type` 比对。',
    m={
        'ncclProfileSocket': 'bit 0（`0x01`）：标识底层 Socket 网络插件上报的是一条 TCP Socket 文件描述符读写事件。',
    },
)

N[61] = dict(
    expect='匿名枚举@profiler.h:15',
    zh='示例剖析器自带：Profiler 12 类事件位掩码枚举',
    brief='`ext-profiler/example/nccl/profiler.h` 自带的 12 类 Profiler 事件位掩码（bit 0 到 bit 11），用于按位控制 [[env:NCCL_PROFILE_EVENT_MASK]] 与 `eActivationMask`，决定插件订阅哪几层事件！',
    what=(
        '与 NCCL 核心 `src/include/plugin/nccl_profiler.h` 中的 12 个位完全一一对应：从最顶层的 API 呼叫（`GroupApi`/`CollApi`/`P2pApi`/`KernelLaunch`），到执行任务层（`Group`/`Coll`/`P2p`），再到 GPU 通道、Proxy 与网卡层（`KernelCh`/`ProxyOp`/`ProxyStep`/`ProxyCtrl`/`NetPlugin`）。\n'
        '示例插件在 `exampleProfilerStartEvent` 和 `updateEvent` 中直接用这些常量做分支路由。'
    ),
    life='作为事件激活位掩码写入 `*eActivationMask`，并填入每个事件结构首字段 `type` 及 `eDescr->type`。',
    m={
        'ncclProfileGroup': 'bit 0（`0x001`）：v1–v4 逻辑任务组事件（[[group]]）。',
        'ncclProfileColl': 'bit 1（`0x002`）：集合通信执行任务事件（[[collective]]）。',
        'ncclProfileP2p': 'bit 2（`0x004`）：点对点执行任务事件（[[p2p]]）。',
        'ncclProfileProxyOp': 'bit 3（`0x008`）：单通道 Proxy 代理操作事件（[[proxyOp]]）。',
        'ncclProfileProxyStep': 'bit 4（`0x010`）：Proxy 单步 Chunk 搬运事件（[[proxyStep]]）。',
        'ncclProfileProxyCtrl': 'bit 5（`0x020`）：Proxy 线程控制面事件（[[proxyCtrl]]）。',
        'ncclProfileKernelCh': 'bit 6（`0x040`）：GPU 核函数单通道执行事件（[[kernelCh]]）。',
        'ncclProfileNetPlugin': 'bit 7（`0x080`）：底层网络插件细分事件（[[netPlugin]]）。',
        'ncclProfileGroupApi': 'bit 8（`0x100`）：v5 `ncclGroupStart`/`ncclGroupEnd` API 顶层事件（[[groupApi]]）。',
        'ncclProfileCollApi': 'bit 9（`0x200`）：v5 集合 API 呼叫事件（[[collApi]]）。',
        'ncclProfileP2pApi': 'bit 10（`0x400`）：v5 点对点 API 呼叫事件（[[p2pApi]]）。',
        'ncclProfileKernelLaunch': 'bit 11（`0x800`）：v5 CUDA 核函数发射耗时事件（[[kernelLaunch]]）。',
    },
)

N[62] = dict(
    expect='ncclProfilerEventState_t',
    zh='外置剖析插件版：事件状态转移枚举（含旧命名 GroupApi 态）',
    brief='`ext-profiler/example/nccl/profiler.h` 定义的 25 项事件状态常量（`ext-profiler/inspector` 同名头直接继承本定义）；数值与核心版完全二进制兼容，但末尾两项（23/24）保留了旧名 `ncclProfilerEndGroupApiStart` / `ncclProfilerBeginGroupApiEnd`！',
    what=(
        '这是 `ext-profiler/` 独立头文件与 NCCL 核心 `src/include/plugin/nccl_profiler.h` 之间最典型的一处细微命名差异：\n'
        '- 核心版把 23、24 命名为 `ncclProfilerGroupStartApiStop` 和 `ncclProfilerGroupEndApiStart`；\n'
        '- 本示例插件头文件里仍沿用早期命名 `ncclProfilerEndGroupApiStart`（23）和 `ncclProfilerBeginGroupApiEnd`（24）——**整数值完全一样，所以 ABI 二进制 100% 兼容**，用来分别标记 [[groupApi.endOfncclGroupStartTs]] 与 [[groupApi.startOfncclGroupEndTs]]！\n'
        '其余 ProxyOp（0–7 已废弃、19 为 v4+ 活跃态）、ProxyStep（6 种等待态）、ProxyCtrl（6 种线程态）、NetPluginUpdate（21）和 KernelChStop（22）含义与核心版一致。'
    ),
    life='跨 v1–v5 全部外置剖析插件共用，由 NCCL 核心通过 `recordEventState(eHandle, eState, eStateArgs)` 传入。',
    sections={
        'ncclProfilerProxyOpSendPosted': 'ProxyOp 级状态（0–7 在 v4 废弃；19 为 v4+ 活跃态）',
        'ncclProfilerProxyStepSendGPUWait': 'ProxyStep 单步等待状态（记录到 proxyStep.timestamp[3]）',
        'ncclProfilerProxyCtrlIdle': 'ProxyCtrl 后台线程状态',
        'ncclProfilerNetPluginUpdate': '网卡、GPU 通道与 GroupApi 边界状态',
    },
    m={
        'ncclProfilerProxyOpSendPosted': '`0`（v4 已废弃）：旧版发送 ProxyOp 刚投递就绪态。',
        'ncclProfilerProxyOpSendRemFifoWait': '`1`（v4 已废弃）：旧版发送 ProxyOp 等待对端接收 FIFO 信用态。',
        'ncclProfilerProxyOpSendTransmitted': '`2`（v4 已废弃）：旧版发送 ProxyOp 已提交网卡发送态。',
        'ncclProfilerProxyOpSendDone': '`3`（v4 已废弃）：旧版发送 ProxyOp 完成态。',
        'ncclProfilerProxyOpRecvPosted': '`4`（v4 已废弃）：旧版接收 ProxyOp 投递接收态。',
        'ncclProfilerProxyOpRecvReceived': '`5`（v4 已废弃）：旧版接收 ProxyOp 网卡收到数据态。',
        'ncclProfilerProxyOpRecvTransmitted': '`6`（v4 已废弃）：旧版接收 ProxyOp 完成传输/刷盘态。',
        'ncclProfilerProxyOpRecvDone': '`7`（v4 已废弃）：旧版接收 ProxyOp 全部完成态。',
        'ncclProfilerProxyOpInProgress_v4': '`19`（v4+）：ProxyOp 真正开始在 Proxy 线程上推进网络搬运，示例插件据此记录 [[proxyOp.progrTs]]。',
        'ncclProfilerProxyStepSendGPUWait': '`8`：发送 Step 正在等待本地 GPU 核函数把待发数据写入共享缓冲。',
        'ncclProfilerProxyStepSendPeerWait_v4': '`20`（v4+）：发送 Step 数据已就绪，正在等待远端接收者发回 CTS 信用许可。',
        'ncclProfilerProxyStepSendWait': '`9`：发送 Step 已把数据交给网卡 `isend`，正在等待网卡发送完成。',
        'ncclProfilerProxyStepRecvWait': '`10`：接收 Step 已投递 `irecv`，正在等待远端数据包通过网卡抵达。',
        'ncclProfilerProxyStepRecvFlushWait': '`11`：接收 Step 数据已到，正在等待 GPUDirect `iflush` 刷盘使显存对 GPU 可见。',
        'ncclProfilerProxyStepRecvGPUWait': '`12`：接收 Step 数据已可见，正在等待本地 GPU 核函数把数据消费完并释放槽位。',
        'ncclProfilerProxyCtrlIdle': '`13`：Proxy 线程当前处于无待处理操作的空闲态。',
        'ncclProfilerProxyCtrlActive': '`14`：Proxy 线程进入活跃轮询状态。',
        'ncclProfilerProxyCtrlSleep': '`15`：Proxy 线程因长时间空闲进入阻塞休眠。',
        'ncclProfilerProxyCtrlWakeup': '`16`：Proxy 线程被主线程或新任务唤醒。',
        'ncclProfilerProxyCtrlAppend': '`17`：Proxy 线程开始从队列批量摘取新挂载的代理操作。',
        'ncclProfilerProxyCtrlAppendEnd': '`18`：批量摘取结束，同时在 `eStateArgs` 中上报本次新增操作数到 [[proxyCtrl.appended]]。',
        'ncclProfilerNetPluginUpdate': '`21`：底层网络插件请求更新进行中的 [[netPlugin]] 子事件数据（如实际收发字节数）。',
        'ncclProfilerKernelChStop': '`22`：GPU 核函数某通道执行完毕，并携带硬件 `globaltimer` 结束时间戳写入 [[kernelCh.stopGpuClk]]。',
        'ncclProfilerEndGroupApiStart': '`23`（对应核心版 `ncclProfilerGroupStartApiStop`）：`ncclGroupStart()` 调用结束返回，插件据此记录 [[groupApi.endOfncclGroupStartTs]]。',
        'ncclProfilerBeginGroupApiEnd': '`24`（对应核心版 `ncclProfilerGroupEndApiStart`）：用户开始进入 `ncclGroupEnd()`，插件据此记录 [[groupApi.startOfncclGroupEndTs]]。',
    },
)

N[110] = dict(
    expect='ncclProfilerEventDescr_v5_t',
    zh='示例剖析器版：Profiler v5 事件创建描述符（57 成员）',
    key=True,
    brief='`ext-profiler/example/nccl/profiler_v5.h` 定义的 v5 `startEvent` 统一输入描述符，按 `type` 区分 10 个联合体分支（覆盖 `GroupApi` 到 `NetPlugin` 全部层级），与核心版高度一致但在 `groupApi.graphCaptured`（此处为 `int`）等细节略有历史差异！',
    what=(
        '每当 NCCL 开启一个新剖析事件时，都会在栈上填好一个 `ncclProfilerEventDescr_v5_t` 传给 `exampleProfilerStartEvent()`。\n'
        '示例插件之所以没有直接命中 `copyOf`，是因为本头文件里 `groupApi.graphCaptured` 声明为 `int`（核心版为 `bool`）且 `coll.parentGroup` / `p2p.parentGroup` 显式保留了 v4 兼容父指针；其余 10 个联合体分支与 C18 核心版 [[ncclProfilerEventDescr_v5_t]] 保持一致，是示例插件构造 [[groupApi]]、[[collApi]]、[[p2pApi]]、[[kernelLaunch]]、[[collective]]、[[p2p]]、[[proxyOp]]、[[proxyStep]]、[[kernelCh]]、[[netPlugin]] 十种内存对象的唯一数据源！'
    ),
    life='由 NCCL 核心在调用 `startEvent(ctx, &eHandle, &eDescr)` 时在栈上构造，回调返回后失效，插件必须把所需字段拷贝进自己的事件池节点中。',
    sections={
        'type': '公共头部（事件类型、父句柄与来源 Rank）',
        'groupApi': 'v5 顶层 API 层分支（groupApi / collApi / p2pApi / kernelLaunch）',
        'coll': '任务执行层分支（coll / p2p）',
        'proxyOp': '代理、GPU 通道与底层网卡层分支（proxyOp / proxyStep / kernelCh / netPlugin）',
    },
    m={
        'type': '本次要开启的事件类型位（`ncclProfileGroupApi` ~ `ncclProfileKernelLaunch` 等 12 类之一），决定下方匿名联合体哪个分支有效。',
        'parentObj': '父事件的插件句柄 `void*`（由上层事件 `startEvent` 返回并交由 NCCL 托管传递）；若顶层无父或父事件因池满被丢弃则为 `NULL`。',
        'rank': '发起该事件的本地通信域 Rank 编号。',
        'groupApi': '`type == ncclProfileGroupApi` 有效：`ncclGroupStart`/`ncclGroupEnd` 分组 API 元数据。',
        'groupApi.graphCaptured': '是否处于 CUDA Graph 捕获中（本示例头文件声明为 `int` 非零即真）。',
        'groupApi.groupDepth': '当前 `ncclGroupStart` 的嵌套深度。',
        'collApi': '`type == ncclProfileCollApi` 有效：集合通信 API 入口元数据。',
        'collApi.func': '集合原语名称字符串（如 `"AllReduce"`）。',
        'collApi.count': '集合操作的数据元素个数。',
        'collApi.datatype': '数据类型名称字符串（如 `"ncclFloat32"`）。',
        'collApi.root': '有根集合（Broadcast / Reduce）的根 Rank。',
        'collApi.stream': '用户传入的 CUDA Stream 指针（`void*` 形式传递）。',
        'collApi.graphCaptured': '该集合 API 调用是否处于 CUDA Graph 捕获期。',
        'p2pApi': '`type == ncclProfileP2pApi` 有效：点对点 API 入口元数据。',
        'p2pApi.func': '点对点原语名称字符串（`"Send"` 或 `"Recv"`）。',
        'p2pApi.count': '传输的数据元素个数。',
        'p2pApi.datatype': '数据类型名称字符串。',
        'p2pApi.stream': '用户传入的 CUDA Stream 指针。',
        'p2pApi.graphCaptured': '该 P2P API 调用是否处于 CUDA Graph 捕获期。',
        'kernelLaunch': '`type == ncclProfileKernelLaunch` 有效：核函数发射元数据。',
        'kernelLaunch.stream': '目标核函数发射所绑定的 CUDA Stream 指针。',
        'coll': '`type == ncclProfileColl` 有效：底层集合执行任务元数据。',
        'coll.seqNumber': '该集合操作在当前通信域中的全局顺序号。',
        'coll.func': '集合原语名称字符串。',
        'coll.sendBuff': '发送缓冲区显存指针。',
        'coll.recvBuff': '接收缓冲区显存指针。',
        'coll.count': '数据元素个数。',
        'coll.root': '根 Rank 编号。',
        'coll.datatype': '数据类型名称字符串。',
        'coll.nChannels': '实际分配的 GPU 通信通道数。',
        'coll.nWarps': '每个 CTA 执行该集合核函数所用的 Warp 数。',
        'coll.algo': '最终选定的算法名称字符串（如 `"Ring"` / `"Tree"` / `"NVLS"`）。',
        'coll.proto': '最终选定的协议名称字符串（`"LL"` / `"LL128"` / `"Simple"`）。',
        'coll.parentGroup': 'v4 向后兼容字段：指向旧版 [[group]] 父句柄（v5 主链路用顶层 `parentObj` 指向 [[collApi]]）。',
        'p2p': '`type == ncclProfileP2p` 有效：底层点对点执行任务元数据。',
        'p2p.func': '点对点原语名称字符串。',
        'p2p.buff': '数据缓冲区指针。',
        'p2p.datatype': '数据类型名称字符串。',
        'p2p.count': '数据元素个数。',
        'p2p.peer': '对端 Rank 编号。',
        'p2p.nChannels': '本次 P2P 使用的 GPU 通道数。',
        'p2p.parentGroup': 'v4 向后兼容字段：指向旧版 [[group]] 父句柄。',
        'proxyOp': '`type == ncclProfileProxyOp` 有效：Proxy 单通道代理操作元数据。',
        'proxyOp.pid': '发起该任务的进程 PID（供插件识别是否跨进程 PXN 代理）。',
        'proxyOp.channelId': '所属 GPU 通道编号。',
        'proxyOp.peer': '跨机通信的对端 Rank 编号。',
        'proxyOp.nSteps': '该代理操作需要完成的网络切片（Step）总数。',
        'proxyOp.chunkSize': '单个切片的字节大小。',
        'proxyOp.isSend': '方向标志：`1` 为发送，`0` 为接收。',
        'proxyStep': '`type == ncclProfileProxyStep` 有效：Proxy 单步切片元数据。',
        'proxyStep.step': '当前切片在通道流水线中的递增步号。',
        'kernelCh': '`type == ncclProfileKernelCh` 有效：GPU 核函数单通道启动元数据。',
        'kernelCh.channelId': '执行该核函数的通道编号。',
        'kernelCh.pTimer': 'GPU 硬件寄存器 `globaltimer` 捕获的该通道核函数启动纳秒时间戳。',
        'netPlugin': '`type == ncclProfileNetPlugin` 有效：底层网络插件上报的子事件元数据。',
        'netPlugin.id': '位编码的来源网络插件标识（高位表类型如 IB/Socket，低位表结构版本号）。',
        'netPlugin.data': '指向底层网络插件自定义描述体的指针（如 [[ncclProfilerNetIbDescr_v1_t]] 或 [[ncclProfilerNetSockDescr_v1_t]]）。',
    },
)

N[129] = dict(
    expect='profilerQueue',
    zh='示例剖析器：泛型侵入式单向 FIFO 队列模板',
    brief='`ext-profiler/example/queue.h` 定义的极简 C++ 模板队列 `profilerQueue[T, &T::next]`，不额外分配节点内存，直接复用事件对象内部的 `next` 指针实现 O(1) 入队和出队！',
    what=(
        '因为示例剖析器要求热路径零堆分配，不能使用会内部 `new` 节点的 `std::queue` / `std::list`。\n'
        '因此它仿照 NCCL 核心的 `ncclIntruQueue` 写了一个只有 `head` 和 `tail` 两个指针的侵入式队列模板：成员指针非类型模板参数 `&T::next` 指定链接字段，被 [[groupApi]] 实例化出 `p2pApiEvents`、`collApiEvents` 和 `kernelLaunchEvents` 三条零开销子事件队列。'
    ),
    life='直接值内嵌在 [[groupApi]] 等容器结构中，配合 `profilerQueueEnqueue`/`Dequeue` 内联函数操作。',
    m={
        'head': '指向队头元素 `T*`（空队列时为 `nullptr`），出队从此处摘取。',
        'tail': '指向队尾元素 `T*`（空队列时为 `nullptr`），入队直接追加在其 `next` 之后，保证 O(1) 尾部插入。',
    },
)


# ==============================================================================
# 第四部分：ext-profiler/inspector 实时带宽与延迟监控插件（22 个类型）
# ==============================================================================

N[130] = dict(
    expect='inspectorCommInfoList',
    zh='Inspector 通信域追踪链表容器',
    brief='`ext-profiler/inspector/inspector.cc` 维护的一条带读写锁保护的 [[inspectorCommInfo]] 单向链表，被 [[inspectorState]] 实例化为“活跃通信域表”和“已销毁待落盘表”两份清单。',
    what=(
        '一个训练进程里可能同时存在数据并行（DP）、张量并行（TP）、流水线并行（PP）等多个 NCCL 通信域，而且通信域可能在后台线程正准备打印日志时被主线程销毁。\n'
        '因此 Inspector 用 `inspectorCommInfoList` 统一封装链表头指针、计数器和 POSIX 读写锁 `guard`：后台 [[inspectorDumpThread]] 持读锁遍历打印，主线程在创建/删除通信域时持写锁做链表头插/摘除，避免竞态与释放后使用（use-after-free）。'
    ),
    life='作为 [[inspectorState.liveComms]] 与 [[inspectorState.deletedComms]] 的内嵌成员伴随进程全程存在，在 `inspectorGlobalStateInit()` 初始化，在 `inspectorGlobalFinalize()` 清理。',
    m={
        'comms': '单向链表头指针，指向第一个 [[inspectorCommInfo]] 节点（新节点采用头插法挂入，空表时为 `nullptr`）。',
        'ncomms': '链表中当前挂载的通信域节点数量。',
        'guard': '保护该链表的 POSIX 读写锁（`pthread_rwlock_t`）：遍历落盘时加读锁，增删节点或批量释放时加写锁。',
    },
)

N[131] = dict(
    expect='inspectorState',
    zh='Inspector 全局状态根对象（双链表管理）',
    brief='`ext-profiler/inspector/inspector.cc` 的进程级全局静态单实例 `g_state`，把进程内所有被监控的通信域拆成 `liveComms`（存活中）与 `deletedComms`（已销毁待回收）两条链表！',
    what=(
        '为什么需要“双链表”？因为通信域在 `finalize` 时可能刚刚完成最后一次集合通信、数据还没来得及被后台 [[inspectorDumpThread]] 刷到 JSON 文件里！\n'
        '于是 `inspectorDelComm()` 不直接 `free(commInfo)`，而是把节点从 `liveComms` 摘下并移入 `deletedComms`；等后台线程下次执行 `inspectorStateDump()` 扫完两条链表后，再统一调用 `inspectorCommInfoListFinalize(&g_state.deletedComms)` 安全释放，既不丢数据也不撞锁。'
    ),
    life='进程内静态全局对象 `g_state`，在首次 `inspectorGlobalInit()` 初始化，在插件全局退出时销毁。',
    m={
        'liveComms': '当前仍处于活跃状态的通信域追踪链表（[[inspectorCommInfoList]]），新建通信域通过 `inspectorAddComm()` 插入此处。',
        'deletedComms': '已经离开 NCCL 生命周期、等待后台线程最后一次检查并统一释放内存的已删除通信域链表（[[inspectorCommInfoList]]）。',
    },
)

N[132] = dict(
    expect='inspectorDumpThread',
    zh='Inspector 后台定时 JSON 落盘线程控制体',
    key=True,
    brief='`ext-profiler/inspector/inspector.cc` 实现的后台采集线程类，受 [[env:NCCL_INSPECTOR_DUMP_THREAD_ENABLE]] 与 [[env:NCCL_INSPECTOR_DUMP_THREAD_INTERVAL_MICROSECONDS]] 控制，周期性把各通信域最新集合性能快照写入 NDJSON 日志！',
    what=(
        '为了不阻塞 NCCL 主线程和 GPU 通信热路径，Inspector 采用“前后台解耦”设计：\n'
        '- **前台（Profiler 回调）**：每次集合操作收尾时只做极轻量计算，把结果覆写到 [[inspectorCommInfo.completedCollInfo]] 并置 `dump = true`；\n'
        '- **后台（本类 `dumpMain` 线程）**：每隔 `sampleIntervalUsecs` 微秒醒来一次，调用 `inspectorStateDump()` 遍历 [[inspectorState.liveComms]] 与 `deletedComms`，把 `dump == true` 的通信域通过 [[jsonFileOutput]] 序列化为一行 JSON 写入 `{outputRoot}/{hostname}-pid{pid}.log` 并刷新落盘！'
    ),
    life='在 `inspectorGlobalInit()` 中当启用落盘线程时 `new` 出来并调用 `startThread()`；在 `inspectorGlobalFinalize()` 中调用 `stopThread()` 后 `delete` 析构。',
    sections={
        'run': '线程运行控制与输出目标状态',
        'inspectorDumpThread': '构造、析构与线程启停/落盘成员函数',
    },
    m={
        'run': '线程主循环存活开关（初始 `false`，`startThread()` 置 `true`，`stopThread()` 置 `false` 通知后台循环退出）。',
        'jfo': '指向流式 JSON 输出句柄 [[jsonFileOutput]]，在首次执行 `inspectorStateDump()` 时懒打开 `{outputRoot}/{hostname}-pid{pid}.log` 文件并赋权 `0666`。',
        'outputRoot': '日志输出根目录路径字符串（由 [[env:NCCL_INSPECTOR_DUMP_DIR]] 指定或自动根据作业 ID 生成，析构时 `free`）。',
        'sampleIntervalUsecs': '后台线程两次落盘采样之间的休眠间隔（单位微秒，来自 [[env:NCCL_INSPECTOR_DUMP_THREAD_INTERVAL_MICROSECONDS]]，默认 `0`）。',
        'pthread': 'POSIX 后台工作线程句柄（由 `pthread_create` 填充）。',
        'guard': '保护 `run` 状态与落盘临界区的 POSIX 读写锁（`pthread_rwlock_t`）。',
        'inspectorDumpThread': '构造函数：深拷贝 `outputRoot`、保存采样周期 `sampleIntervalUsecs` 并初始化读写锁 `guard`。',
        '~inspectorDumpThread': '析构函数：关闭并销毁 `jfo`、释放 `outputRoot` 堆内存并销毁 `guard` 读写锁。',
        'startThread': '持写锁将 `run` 置为 `true`，并调用 `pthread_create` 启动后台静态入口 `dumpMain(this)`。',
        'stopThread': '持写锁将 `run` 置为 `false`，并短暂休眠 1ms 等待后台线程退出当前轮次。',
        'inspectorStateDump': '单次全量巡检落盘方法：懒打开 `jfo` 文件，依次导出 `g_state.liveComms` 与 `g_state.deletedComms` 中待写入的快照，随后清理 `deletedComms` 内存。',
        'dumpMain': '静态 `pthread` 线程入口函数：循环检查 `run`、持写锁调用 `inspectorStateDump()`，若遇打开文件失败或插件关闭则提前退出，否则 `nanosleep` 等待下一采样周期。',
    },
)

N[133] = dict(
    expect='匿名结构体@inspector.cc:899',
    zh='Inspector 环境变量自检打印表项',
    brief='`ext-profiler/inspector/inspector.cc` 中 `showInspectorEnvVars()` 函数内的局部匿名结构体数组元素，用来在初始化日志里整洁地列出 5 个 `NCCL_INSPECTOR_*` 环境变量的当前值与默认值。',
    what=(
        '当开启 [[env:NCCL_DEBUG]] 版本/信息日志时，Inspector 会在启动阶段把 [[env:NCCL_INSPECTOR_ENABLE]]、[[env:NCCL_INSPECTOR_DUMP_THREAD_ENABLE]]、[[env:NCCL_INSPECTOR_DUMP_THREAD_INTERVAL_MICROSECONDS]]、[[env:NCCL_INSPECTOR_DUMP_DIR]] 和 [[env:NCCL_INSPECTOR_DUMP_VERBOSE]] 五项配置做成表驱动数组一次性打印出来，方便运维核对线上生效参数。'
    ),
    life='函数 `showInspectorEnvVars()` 栈上局部表项，打印完毕即销毁。',
    m={
        'name': '环境变量名称字符串（如 `"NCCL_INSPECTOR_ENABLE"`）。',
        'value': '通过 `getenv(name)` 读到的当前进程环境变量值指针（未设置时为 `NULL`）。',
        'defaultVal': '当环境变量未设置时展示给用户的默认值说明字符串（如 `"0"`、`"1"`、`"(auto-generated)"`）。',
        'description': '该环境变量的功能简述字符串。',
    },
)

N[134] = dict(
    expect='ncclFunc_t',
    zh='外置插件版：集合与点对点原语类型枚举（9 项）',
    brief='`ext-profiler/inspector/inspector.h` 定义的通信原语枚举（Broadcast 到 Recv 共 8 种原语加总数哨兵 `ncclNumFuncs`），同时被 `ext-tuner/basic` 与 `ext-tuner/example` 的副本直接继承！',
    what=(
        'Profiler 回调传入的集合名通常是字符串（如 `"AllReduce"`），而 Inspector 在计算总线带宽系数（`inspectorComputeCollBw`）以及 Tuner 插件在匹配 CSV 调优规则（[[TuningConfig.collType]]）时，都需要更高效的整数枚举来 `switch`。\n'
        '本枚举覆盖 5 种经典集合操作和 3 种 P2P 操作，末尾 `ncclNumFuncs = 8` 用于数组维度或越界校验。'
    ),
    life='保存在 [[inspectorCompletedCollInfo.func]] 与 [[TuningConfig.collType]] 中，贯穿带宽公式选择与调优策略查表。',
    m={
        'ncclFuncBroadcast': '`0`：一对多广播（Broadcast），总线带宽换算系数为 `1`。',
        'ncclFuncReduce': '`1`：多对一归约（Reduce），总线带宽换算系数为 `1`。',
        'ncclFuncAllGather': '`2`：全收集（AllGather），总通信流量按 `msgSizeBytes * nranks` 计，总线带宽系数为 `(nranks - 1) / nranks`。',
        'ncclFuncReduceScatter': '`3`：归约散射（ReduceScatter），总通信流量按 `msgSizeBytes * nranks` 计，总线带宽系数为 `(nranks - 1) / nranks`。',
        'ncclFuncAllReduce': '`4`：全归约（AllReduce），总线带宽系数为 `2 * (nranks - 1) / nranks`。',
        'ncclFuncSendRecv': '`5`：成组点对点收发（SendRecv），带宽系数为 `1`。',
        'ncclFuncSend': '`6`：单向点对点发送（Send），带宽系数为 `1`。',
        'ncclFuncRecv': '`7`：单向点对点接收（Recv），带宽系数为 `1`。',
        'ncclNumFuncs': '`8`：原语总数哨兵值（不代表真实操作）。',
    },
)

N[135] = dict(
    expect='inspectorResult_t',
    zh='Inspector 内部状态与错误码枚举（16 项）',
    brief='`ext-profiler/inspector/inspector.h` 定义的插件内部细粒度错误码，配合 `INS_CHK_GOTO` 宏和 `inspectorErrorString()` 精准区分未初始化、锁失败、JSON 写入错误、重复通信域等 16 种返回状态。',
    what=(
        'NCCL 插件 ABI 对外只能返回标准的 `ncclResult_t`（7 个粗粒度码），但 Inspector 内部涉及全局初始化、POSIX 读写锁、后台线程、文件权限、JSON 序列化以及通信域哈希去重等诸多环节。\n'
        '因此内部函数统一返回 `inspectorResult_t`，既能在日志里清晰定位根因，又能在边界处安全地向 NCCL 返回成功或降级忽略，确保监控插件故障绝不拖垮主训练任务！'
    ),
    life='作为 Inspector 几乎所有内部 API（`inspectorLock*`、`inspectorAddComm`、`inspectorStateDump` 等）的返回值类型。',
    m={
        'inspectorSuccess': '`0`：内部操作执行成功。',
        'inspectorUninitializedError': 'Inspector 全局状态尚未完成初始化就被调用。',
        'inspectorMemoryError': '堆内存分配（`calloc`/`malloc`）失败。',
        'inspectorFileOpenError': '无法打开或创建目标 JSON 日志文件（如目录不存在或无写权限），会促使后台落盘线程退出。',
        'inspectorDisabledError': '未通过 [[env:NCCL_INSPECTOR_ENABLE]] 开启监控插件，跳过执行。',
        'inspectorLockError': 'POSIX 读写锁（`pthread_rwlock_*`）初始化、加锁、解锁或销毁失败。',
        'inspectorPthreadError': 'POSIX 线程创建或控制相关错误。',
        'inspectorJsonError': '底层 [[jsonFileOutput]] 流式序列化返回非 `jsonSuccess` 错误。',
        'inspectorCudaError': '调用 CUDA 运行时相关操作出错。',
        'inspectorBadHash': '通信域哈希值非法或校验异常。',
        'inspectorDeleteUnknownCommError': '调用 `inspectorDelComm()` 删除一个在 `liveComms` 链表中找不到的通信域。',
        'inspectorAddDuplicateCommError': '调用 `inspectorAddComm()` 添加已存在相同 `(commHash, rank)` 的重复通信域。',
        'inspectorNop': '无操作（No-Op）：当前条件无需执行任何动作，并非致命错误。',
        'inspectorNullTally': '统计累加器/汇总对象指针为空。',
        'inspectorGlobalInitError': '全局单例 `g_state` 重复初始化或初始化失败。',
        'inspectorReturn': '通用控制流提前返回哨兵码。',
    },
)

N[136] = dict(
    expect='inspectorTimingSource_t',
    zh='Inspector 集合耗时三级计时来源枚举',
    key=True,
    brief='`ext-profiler/inspector/inspector.h` 定义的耗时统计数据源标识，精确标注当前计算的 `execTimeUsecs` 与带宽究竟源自 **GPU 硬件时钟**、**CPU 通道时钟** 还是 **CPU 集合总时钟**！',
    what=(
        '算出靠谱的集合带宽（GB/s），最核心的前提是“耗时测得准”。Inspector 在 `calculateMaxKernelExecTimeUsecs()` 中设计了优雅的三级降级策略，并把实际命中的级别记录在 [[inspectorCompletedCollInfo.timingSource]] 中写入 JSON（`coll_timing_source`）：\n'
        '1. **最优级（`inspectorTimingSourceKernelGpu`）**：直接用各通道 GPU 硬件 `globaltimer` 差值 `(stopGpuClk - startGpuClk) / 1000` 取所有通道最大值，完全剔除 CPU 发射排队噪声；\n'
        '2. **次优级（`inspectorTimingSourceKernelCpu`）**：若硬件 GPU 时钟未采集到，退回用各通道 Host 侧观测到的核函数区间 `tsCompletedUsec - tsStartUsec` 的最大值；\n'
        '3. **兜底级（`inspectorTimingSourceCollectiveCpu`）**：若连通道级事件都没有，最后退回整个集合事件自身的 Host 侧耗时 `collInfo->tsCompletedUsec - collInfo->tsStartUsec`。'
    ),
    life='由 `calculateMaxKernelExecTimeUsecs()` 判定输出，保存在 [[inspectorCompletedCollInfo.timingSource]] 中并随 JSON 输出给监控平台。',
    m={
        'inspectorTimingSourceKernelGpu': '`0`（最高精度）：基于 GPU 硬件 `globaltimer` 寄存器测得的跨通道最大核函数执行耗时，导出字符串标识为 GPU 核函数计时。',
        'inspectorTimingSourceKernelCpu': '`1`（中等精度）：GPU 硬件时钟不可用时，回退使用 CPU 侧记录的各 `KernelCh` 起止时间差最大值。',
        'inspectorTimingSourceCollectiveCpu': '`2`（兜底精度）：无有效 `KernelCh` 计时数据时，回退使用整个 `Coll` 事件在 CPU 侧的起止时间差。',
    },
)

N[137] = dict(
    expect='inspectorEventTraceInfo',
    zh='Inspector 细粒度事件轨迹刻度（时间戳 + 序号）',
    brief='`ext-profiler/inspector/inspector.h` 中记录单次生命周期拐点事件（如 Coll Start/Stop、Kernel Start/Stop/Record）的二元组：微秒级发生时刻 `ts` 与单调事件序列号 `sn`。',
    what=(
        '当开启详尽模式 [[env:NCCL_INSPECTOR_DUMP_VERBOSE]] 时，Inspector 不仅输出最终汇总的耗时和带宽，还会把这次集合操作内部每个关键回调到达的精确时间 `ts` 和相对先后顺序号 `sn` 都记录下来，用于诊断“为什么某个通道比其他通道晚启动或晚汇报”。'
    ),
    life='作为元素数组嵌入在 [[inspectorEventTrkKernelInfo.evntTrace]] 与 [[inspectorEventTrkCollInfo.evntTrace]] 中。',
    m={
        'ts': '该轨迹点发生时的系统微秒时间戳（由 `inspectorGetTime()` 获取）。',
        'sn': '该轨迹点在本次集合事件跟踪中的到达次序号（Sequence Number），用于还原并发回调发生的真实先后次序。',
    },
)

N[138] = dict(
    expect='inspectorEventTrkColl_t',
    zh='Inspector 集合级轨迹事件槽位索引枚举',
    brief='`ext-profiler/inspector/inspector.h` 定义的集合级轨迹数组下标（Start / Stop 共 2 个槽位），索引 [[inspectorEventTrkCollInfo.evntTrace]]。',
    what=(
        '配合详尽追踪模式（[[env:NCCL_INSPECTOR_DUMP_VERBOSE]]），把集合级 `startEvent` 与 `stopEvent` 两个关键时刻映射到固定大小的 `evntTrace[2]` 数组里，落盘为 JSON 中的 `coll_start_ts` / `coll_stop_ts` 及对应 `sn`。'
    ),
    life='编译期数组下标常量，用于读写 [[inspectorEventTrkCollInfo.evntTrace]]。',
    m={
        'NCCL_INSP_EVT_TRK_COLL_START': '`0`：集合事件 `startEvent` 回调到达的轨迹槽位。',
        'NCCL_INSP_EVT_TRK_COLL_STOP': '`1`：集合事件 `stopEvent` 回调到达的轨迹槽位。',
        'NCCL_INSP_EVT_TRK_COLL_NEVT': '`2`：集合级轨迹槽位总数，用作数组长度常量。',
    },
)

N[139] = dict(
    expect='inspectorEventTrkKernel_t',
    zh='Inspector 核函数通道级轨迹事件槽位索引枚举',
    brief='`ext-profiler/inspector/inspector.h` 定义的 GPU 通道核函数轨迹数组下标（Start / Stop / Record 共 3 个槽位），索引 [[inspectorEventTrkKernelInfo.evntTrace]]。',
    what=(
        '每个通道的核函数事件在 Profiler ABI 中会经历三次回调：`startEvent`（启动）、`recordEventState(KernelChStop)`（记录 GPU 结束时钟）和 `stopEvent`（彻底结束）。\n'
        '本枚举为这 3 个里程碑分配固定下标，在详尽 JSON 输出中对应 `kernel_start_ts`、`kernel_stop_ts` 和 `kernel_record_ts`。'
    ),
    life='编译期数组下标常量，用于读写 [[inspectorEventTrkKernelInfo.evntTrace]]。',
    m={
        'NCCL_INSP_EVT_TRK_KERNEL_START': '`0`：通道 `KernelCh` 的 `startEvent` 到达槽位。',
        'NCCL_INSP_EVT_TRK_KERNEL_STOP': '`1`：通道 `KernelCh` 的 `stopEvent` 到达槽位。',
        'NCCL_INSP_EVT_TRK_KERNEL_RECORD': '`2`：通道 `KernelCh` 的 `recordEventState(ncclProfilerKernelChStop)` 到达槽位。',
        'NCCL_INSP_EVT_TRK_KERNEL_NEVT': '`3`：通道核函数轨迹槽位总数，用作数组长度常量。',
    },
)

N[140] = dict(
    expect='inspectorEventTrkKernelInfo',
    zh='Inspector 单通道核函数事件轨迹包',
    brief='`ext-profiler/inspector/inspector.h` 中封装单个 GPU Channel 的 3 个核函数轨迹点（Start / Stop / Record）的轻量包装结构。',
    what=(
        '作为 [[inspectorEventTrkCollInfo.kernelCh]] 数组的元素类型，为最多 `MAX_CHANNELS`（64）个通道各自保存一套 `Start`、`Stop`、`Record` 三点时间与序号记录。'
    ),
    life='值内嵌在 [[inspectorEventTrkCollInfo.kernelCh]] 数组中，随集合完成整体拷贝到 [[inspectorCompletedCollInfo]]。',
    m={
        'evntTrace': '长度为 `NCCL_INSP_EVT_TRK_KERNEL_NEVT`（3）的 [[inspectorEventTraceInfo]] 数组，按 [[inspectorEventTrkKernel_t]] 顺序保存本通道的 Start/Stop/Record 时刻与次序号。',
    },
)

N[141] = dict(
    expect='inspectorEventTrkCollInfo',
    zh='Inspector 单次集合通信全通道事件轨迹汇总',
    brief='`ext-profiler/inspector/inspector.h` 中记录一次集合操作及其下属全部通道（最多 64 个）回调到达时间与次序的详尽轨迹表，仅在开启 [[env:NCCL_INSPECTOR_DUMP_VERBOSE]] 时序列化输出到 JSON。',
    what=(
        '每当某次集合通信的 `Coll` 与各个 `KernelCh` 回调触发时，Inspector 会用本结构里的单调序号计数器 `sn` 给每次回调盖戳并记下 `ts`。\n'
        '这样在排查尾部抖动（straggler）或 GPU/CPU 回调乱序问题时，只要打开 `NCCL_INSPECTOR_DUMP_VERBOSE=1`，就能在日志里看到 `event_trace_sn` 和 `event_trace_ts` 两棵完整的通道级时间线！'
    ),
    life='先内嵌于进行中的 [[inspectorCollInfo.collEvtTrk]] 中收集数据，集合完成后按值拷贝到 [[inspectorCompletedCollInfo.collEvtTrk]] 等待后台线程打印。',
    m={
        'sn': '本次集合追踪内部的递增事件序列号发生器，每记录一条 Coll 或 KernelCh 回调轨迹就递增一次，用于标记事件发生的先后次序。',
        'nChannels': '本次集合操作实际用到的通道数量（决定 `kernelCh[0 .. nChannels-1]` 的有效输出范围）。',
        'evntTrace': '长度为 `NCCL_INSP_EVT_TRK_COLL_NEVT`（2）的 [[inspectorEventTraceInfo]] 数组，记录集合级 `START` 与 `STOP` 两个时间点。',
        'kernelCh': '长度为 `MAX_CHANNELS`（64）的 [[inspectorEventTrkKernelInfo]] 数组，按通道号记录每个 GPU 通道的 `START`/`STOP`/`RECORD` 轨迹。',
    },
)

N[142] = dict(
    expect='inspectorCompletedCollInfo',
    zh='Inspector 已完成集合通信性能快照（含算法/总线带宽）',
    key=True,
    brief='`ext-profiler/inspector/inspector.h` 中保存某通信域“最近一次已完成集合操作”的全部核心性能指标（原语、序号、字节数、耗时、计时来源、AlgoBW、BusBW 与详尽轨迹），是写入 NDJSON `coll_perf` 字段的直接数据模板！',
    what=(
        '当一个 [[inspectorCollInfo]] 下属的所有通道全部执行完毕后，`inspectorUpdateCollPerf()` 和 `inspectorComputeCollBw()` 会把零散的通道时间戳折叠成一份精炼的 `inspectorCompletedCollInfo` 写进 [[inspectorCommInfo.completedCollInfo]]：\n'
        '- **算法带宽（`algoBwGbs`）**：有效通信数据量除以耗时（单位 GB/s，按十进制 `1e9` 换算）；\n'
        '- **总线带宽（`busBwGbs`）**：遵循 `nccl-tests` 官方 `PERFORMANCE.md` 标准公式（`algoBwGbs * factor`，如 AllReduce 乘 `2*(N-1)/N`，AllGather/ReduceScatter 乘 `(N-1)/N`），方便直接与硬件理论 NVLink / IB 带宽上限横向对比！'
    ),
    life='内嵌于 [[inspectorCommInfo.completedCollInfo]] 中，被前台完成回调在写锁下刷新，由后台 [[inspectorDumpThread]] 拷贝副本并格式化输出到 JSON。',
    m={
        'func': '本次集合通信的原语类型枚举（[[ncclFunc_t]]，由字符串原语名转换而来，决定总线带宽换算因子）。',
        'sn': '该集合操作在当前通信域中的全局递增序列号（导出为 JSON 的 `coll_sn`）。',
        'msgSizeBytes': '本次集合操作的消息字节总数（`count * ncclTypeSize(datatype)`，导出为 `coll_msg_size_bytes`）。',
        'execTimeUsecs': '最终选定的集合执行耗时，单位微秒（由 `calculateMaxKernelExecTimeUsecs()` 按 GPU→CPU 三级策略算出，导出为 `coll_exec_time_us`）。',
        'timingSource': '本次耗时实际采用的计时来源级别（[[inspectorTimingSource_t]]，导出为 `coll_timing_source`）。',
        'algoBwGbs': '算法带宽（Algorithm Bandwidth，单位 GB/s），导出为 `coll_algobw_gbs`。',
        'busBwGbs': '总线带宽（Bus Bandwidth，单位 GB/s，已乘集合通信拓扑折算系数），导出为 `coll_busbw_gbs`。',
        'collEvtTrk': '详尽事件轨迹快照（[[inspectorEventTrkCollInfo]]），仅当 [[env:NCCL_INSPECTOR_DUMP_VERBOSE]] 开启时一并写入 JSON 的 `event_trace_sn` / `event_trace_ts`。',
    },
)

N[143] = dict(
    expect='匿名枚举@inspector.h:100',
    zh='Inspector 通信域十六进制哈希字符串缓冲区长度常量',
    brief='`ext-profiler/inspector/inspector.h` 定义的长度常量 `NCCL_COMM_HASH_LENGTH = 17`，正好容纳 64 位无符号整数 `commHash` 的 16 位十六进制字符串加 1 字节结尾 `\\0`。',
    what=(
        '用于声明 [[inspectorCommInfo.commHashStr]] 的固定字符数组大小，确保 `snprintf` 格式化 64 位 `commHash`（16 个 hex 字符）不会溢出。'
    ),
    life='编译期常量，用于 [[inspectorCommInfo.commHashStr]] 数组维度定义。',
    m={
        'NCCL_COMM_HASH_LENGTH': '`17`：16 个十六进制字符加 1 个 NUL 终止符。',
    },
)

N[144] = dict(
    expect='inspectorCommInfo',
    zh='Inspector 每通信域监控状态节点',
    key=True,
    brief='`ext-profiler/inspector/inspector.h` 中代表一个被监控 NCCL 通信域的完整上下文节点，既是 Profiler `init()` 返回给 NCCL 的 `context` 句柄，也是 [[inspectorCommInfoList]] 链表中的节点！',
    what=(
        '每个通信域初始化时，`inspectorAddComm()` 都会分配一个 `inspectorCommInfo` 并头插到 `g_state.liveComms`。\n'
        '它把通信域的静态身份（名称、64 位哈希、十六进制哈希串、`rank`/`nranks`/`nnodes`）和动态最新快照（`dump` 脏标志 + `completedCollInfo`）打包在一起，并用独立的细粒度读写锁 `guard` 保护，这样后台线程读取通信域 A 落盘时，完全不会阻塞通信域 B 更新自己的性能指标！'
    ),
    life='在 Profiler `init()` 时由 `inspectorAddComm()` 分配并挂入 `liveComms`；在 Profiler `finalize()` 时由 `inspectorDelComm()` 移入 `deletedComms`；待后台线程清理 `deletedComms` 时释放。',
    m={
        'next': '侵入式单向链表指针，指向 [[inspectorCommInfoList]] 中的下一个通信域节点。',
        'commName': '通信域名称字符串指针（输出到 JSON `header` 区块）。',
        'commHash': '64 位通信域唯一哈希标识（来自 Profiler `init()` 的 `commId`），与 `rank` 联合构成通信域去重主键。',
        'commHashStr': '长度为 `NCCL_COMM_HASH_LENGTH`（17）的字符数组，预先把 `commHash` 格式化为 16 位十六进制字符串，避免每次落盘重复格式化。',
        'rank': '本地在该通信域中的 Rank 编号。',
        'nranks': '该通信域的总 Rank 数量（同时用于 `inspectorComputeCollBw()` 计算总线带宽折算系数！）。',
        'nnodes': '该通信域跨越的物理节点数。',
        'dump': '脏标记（待落盘标志）：集合完成后置 `true`，后台 [[inspectorDumpThread]] 拷贝完 `completedCollInfo` 后立即复位为 `false`，防止重复打印同一条记录。',
        'completedCollInfo': '保存本通信域最近一次完成集合操作的性能与带宽快照（[[inspectorCompletedCollInfo]]）。',
        'guard': '保护本通信域 `dump` 与 `completedCollInfo` 并发读写的 POSIX 读写锁（`pthread_rwlock_t`）。',
    },
)

N[145] = dict(
    expect='inspectorKernelChInfo',
    zh='Inspector 进行中 GPU 通道核函数计时节点',
    brief='`ext-profiler/inspector/inspector.h` 中内嵌在 [[inspectorCollInfo.kernelCh]] 内的单通道计时槽，同时采集 Host 微秒时间戳与 GPU 硬件 `globaltimer` 纳秒时钟！',
    what=(
        'Inspector 只订阅了 `ncclProfileColl` 和 `ncclProfileKernelCh` 两类极低开销事件（不追踪细碎的 ProxyStep/NetPlugin，确保生产环境零明显性能影响）。\n'
        '每个正在跑的集合任务为它的每条 GPU 通道维护一个 `inspectorKernelChInfo`：启动时填 `tsStartUsec` 和 `startGpuClk`（来自 `eDescr->kernelCh.pTimer`），收到 `ncclProfilerKernelChStop` 时填 `stopGpuClk`，结束时填 `tsCompletedUsec`，供最终 `calculateMaxKernelExecTimeUsecs()` 择优算出精准耗时。'
    ),
    life='内嵌于父级 [[inspectorCollInfo.kernelCh]] 数组（最多 64 通道），随父级 [[inspectorCollInfo]] 一起分配和释放。',
    m={
        'type': '事件类型标记（`ncclProfileKernelCh`），位于偏移 0，供 `stopEvent`/`recordEventState` 通过首字段识别句柄类型。',
        'refCount': '预留引用计数（源码注释明确标注 `/*unused*/`，当前由父级 `nKernelChCompleted` 统一计数）。',
        'collInfo': '回指所属的父级集合事件 [[inspectorCollInfo]]。',
        'channelId': '该事件对应的 GPU 通道编号（`0` 到 `MAX_CHANNELS - 1`）。',
        'tsStartUsec': 'CPU 侧收到 `KernelCh` 启动回调时的微秒时间戳。',
        'tsCompletedUsec': 'CPU 侧收到 `KernelCh` 结束回调时的微秒时间戳（GPU 时钟不可用时的第二级回退计时源）。',
        'startGpuClk': 'GPU 硬件 `globaltimer` 寄存器记录的通道核函数启动纳秒值（取自 `eDescr->kernelCh.pTimer`）。',
        'stopGpuClk': 'GPU 硬件 `globaltimer` 寄存器记录的通道核函数结束纳秒值（取自 `KernelChStop` 状态参数），`(stopGpuClk - startGpuClk) / 1000` 即微秒级硬件执行时间。',
    },
)

N[146] = dict(
    expect='inspectorCollInfo',
    zh='Inspector 进行中集合通信追踪对象',
    key=True,
    brief='`ext-profiler/inspector/inspector.h` 中追踪一次“正在执行中”的集合操作的状态机对象，汇总所有通道的 [[inspectorKernelChInfo]] 进度，待全部通道完结后汇总写入 [[inspectorCommInfo.completedCollInfo]]！',
    what=(
        '每次 NCCL 触发 `ncclProfileColl` 的 `startEvent` 时，Inspector 分配一个 `inspectorCollInfo` 作为事件句柄交还给 NCCL。\n'
        '随后该集合任务的各个 GPU 通道会陆续触发 `KernelCh` 的启动、记录与停止回调；`inspectorCollInfo` 用 `nKernelChStarted`、`nKernelChCompleted` 和 `refCount` 在读写锁 `guard` 保护下协调并发通道回调，一旦所有通道和集合本身都收工，立即触发 `inspectorUpdateCollPerf()` + `inspectorComputeCollBw()` 更新所属通信域的已完成快照并释放自己！'
    ),
    life='在 `ncclProfileColl` 的 `startEvent` 时分配，在集合与所有子 `KernelCh` 全部完成（归零）时汇总写入通信域并释放。',
    m={
        'type': '事件类型标识（`ncclProfileColl`），位于首偏移以支持通用事件句柄多态识别。',
        'refCount': '引用计数：追踪当前事件本身及挂载子通道的存活引用，决定何时安全汇总并释放本结构。',
        'commInfo': '回指所属通信域上下文 [[inspectorCommInfo]]，完成时向其写入 `completedCollInfo` 并置 `dump = true`。',
        'func': '集合原语名称字符串（如 `"AllReduce"`，完成时经 `ncclStringToFunc()` 转为 [[ncclFunc_t]]）。',
        'sn': '该集合操作在所属通信域中的顺序号（`eDescr->coll.seqNumber`）。',
        'msgSizeBytes': '根据 `count * ncclTypeSize(datatype)` 预计算出的本次集合操作消息总字节数。',
        'tsStartUsec': 'CPU 侧收到 `Coll` 启动回调时的微秒时间戳。',
        'tsCompletedUsec': 'CPU 侧收到 `Coll` 完结回调时的微秒时间戳（无通道级计时时的第三级兜底计时源）。',
        'nChannels': '本次集合任务分配的 GPU 通信通道总数（上限 `MAX_CHANNELS = 64`）。',
        'nKernelChStarted': '已经触发启动回调的通道计数器。',
        'nKernelChCompleted': '已经完成执行回调的通道计数器，用于判断是否全部通道就绪。',
        'guard': '保护本集合事件及子通道并发更新的 POSIX 读写锁（`pthread_rwlock_t`）。',
        'kernelCh': '长度为 `MAX_CHANNELS`（64）的内嵌 [[inspectorKernelChInfo]] 数组，按 `channelId` 存放各通道独立计时数据。',
        'collEvtTrk': '内嵌详尽事件轨迹收集器（[[inspectorEventTrkCollInfo]]），记录本次集合与各通道的回调到达序号和时间戳。',
    },
)

N[147] = dict(
    expect='jsonFileOutput',
    zh='Inspector 轻量级流式 JSON 文件写入器',
    brief='`ext-profiler/inspector/json.cc` 实现的零第三方依赖流式 JSON 写入句柄，内部用一个动态扩展的 [[jsonState_t]] 状态栈自动处理嵌套对象/数组的花括号、方括号与逗号分隔！',
    what=(
        '为了让 `libnccl-profiler-inspector.so` 不依赖 `nlohmann/json` 或 `rapidjson` 等外部库，NVIDIA 手写了一个不到 500 行的极简流式 JSON 写出引擎。\n'
        '调用者只需按顺序调 `jsonStartObject`、`jsonKey`、`jsonStr`/`jsonDouble`/`jsonUint64`、`jsonFinishObject`，`jsonFileOutput` 通过查看栈顶状态（空对象还是已有元素？空数组还是已有元素？刚写完键名等待值？）自动补上 `,` 或 `:` 并直接 `fprintf` 到文件流 `fp`，同时用 `mutex` 保障多线程安全写出完整一行 NDJSON！'
    ),
    life='由 `jsonInitFileOutput()` 在堆上分配并打开目标文件，保存在 [[inspectorDumpThread.jfo]] 中，在析构时由 `jsonFinalizeFileOutput()` 关闭并释放。',
    m={
        'states': '动态堆分配的 [[jsonState_t]] 嵌套状态栈数组（每进入一层 `{` 或 `[` 压栈，退出时弹栈）。',
        'state_cap': '当前 `states` 栈已分配的容量上限（不足时自动扩容 `realloc`）。',
        'state_n': '当前状态栈中的有效元素深度（即当前 JSON 嵌套层数）。',
        'fp': '底层的标准 C 文件流指针（`FILE*`，指向 `{outputRoot}/{hostname}-pid{pid}.log`）。',
        'mutex': '保护整条 JSON 记录序列化过程不被并发线程交错写乱的 POSIX 互斥锁（配合 `jsonLockOutput`/`jsonUnlockOutput` 使用）。',
    },
)

N[148] = dict(
    expect='jsonState_t',
    zh='流式 JSON 写入器嵌套状态栈枚举（6 种状态）',
    brief='`ext-profiler/inspector/json.h` 定义的 6 种语法栈状态，用来精确判断下一个输出元素之前是否需要补逗号 `,`、当前位置是否合法接收键名或值。',
    what=(
        '手写流式 JSON 最容易出错的就是“第一个元素前不能加逗号，从第二个元素开始前面必须加逗号，且对象里必须先写 Key 再写 Value”。\n'
        '这个 6 态状态机把规则压缩得一清二楚：进入对象时压入 `JSON_OBJECT_EMPTY`，写完第一个 Key 变成 `JSON_KEY`，写完 Value 后弹回并把父态改为 `JSON_OBJECT_SOME`；进入数组同理经历 `JSON_LIST_EMPTY` → `JSON_LIST_SOME`！'
    ),
    life='作为 [[jsonFileOutput.states]] 栈的元素类型在序列化期间高频切换。',
    m={
        'JSON_NONE': '伪状态：表示文档顶层当前为空（尚未进入任何对象或数组）。',
        'JSON_KEY': '刚输出完一个 `"key":` 键名，正在等待紧随其后的单个值（基础类型、子对象或子数组）。',
        'JSON_OBJECT_EMPTY': '刚输出 `{`，对象内尚无任何键值对（下一个 `jsonKey` 前**不**输出逗号）。',
        'JSON_OBJECT_SOME': '对象内已经输出过至少一个键值对（下一个 `jsonKey` 前**必须**先输出逗号 `,`）。',
        'JSON_LIST_EMPTY': '刚输出 `[`，数组内尚无任何元素（下一个值前**不**输出逗号）。',
        'JSON_LIST_SOME': '数组内已经输出过至少一个元素（下一个值前**必须**先输出逗号 `,`）。',
    },
)

N[149] = dict(
    expect='jsonResult_t',
    zh='流式 JSON 写入器错误码枚举（9 项）',
    brief='`ext-profiler/inspector/json.h` 定义的 JSON 序列化返回码，配合 `jsonErrorString()` 与 `JSON_CHK` 宏严格捕获语法状态错乱、非法字符、文件 I/O 失败或锁错误。',
    what=(
        '每个 `json*()` API 都返回 `jsonResult_t`，若调用序列违反 JSON 语法（例如在空栈时关闭对象、在对象外写 Key、字符串超长或含非法控制字符），会立即返回对应错误码而不输出损坏的 JSON 日志。'
    ),
    life='作为 `ext-profiler/inspector/json.h` 全部函数的返回值类型。',
    m={
        'jsonSuccess': '`0`：JSON 写入或控制操作成功。',
        'jsonFileError': '文件打开、写入（`fprintf`）、刷新或关闭等底层 I/O 操作失败。',
        'jsonUnknownStateError': '状态栈顶出现了不在 [[jsonState_t]] 合法范围内的未知状态值。',
        'jsonEmptyStateError': '试图弹栈或读取栈顶状态时状态栈为空（例如多余的 `jsonFinishObject`/`jsonFinishList`）。',
        'jsonExpectedNonNoneStateError': '当前操作要求处于对象或数组内部，但顶层状态为 `JSON_NONE`。',
        'jsonStringOverflowError': '待转义/清洗的字符串超过内部缓冲区最大长度限制。',
        'jsonStringBadChar': '字符串中包含无法合法转义或不允许的控制字符。',
        'jsonMemoryError': '分配 [[jsonFileOutput]] 或扩容 `states` 状态栈时内存不足。',
        'jsonLockError': 'POSIX 互斥锁 `mutex` 初始化、加锁或解锁失败。',
    },
)

N[153] = dict(
    expect='ncclDebugLogSubSys',
    zh='Inspector 扩展版日志子系统位掩码（新增 NCCL_INSPECTOR）',
    brief='`ext-profiler/inspector/nccl/common.h` 定义的 18 项日志子系统掩码：在完整对齐 NCCL 核心 16 个子系统（含 `NCCL_PROFILE` 与 `NCCL_RAS`）的基础上，额外定义了高位专属标志 `NCCL_INSPECTOR = 0x100000`！',
    what=(
        '为什么 `ext-profiler/inspector/nccl/common.h` 没有被判为 `copyOf`？正是因为第 66 行独创性地新增了 `NCCL_INSPECTOR = 0x100000`（源码注释写明“故意挑一个高位大数，避免短期内与 NCCL 核心新增子系统冲突”），让 Inspector 自己的 `INFO(NCCL_INSPECTOR, ...)` 诊断日志可以独立于其他子系统过滤！'
    ),
    life='作为 `flags` 实参传给 Inspector 内部的 `INFO()` / `logFn()` 日志宏。',
    m={
        'NCCL_INIT': '`0x0001`：初始化阶段日志。',
        'NCCL_COLL': '`0x0002`：集合通信日志。',
        'NCCL_P2P': '`0x0004`：点对点通信日志。',
        'NCCL_SHM': '`0x0008`：共享内存传输日志。',
        'NCCL_NET': '`0x0010`：网络插件层日志。',
        'NCCL_GRAPH': '`0x0020`：拓扑图构建与搜索日志。',
        'NCCL_TUNING': '`0x0040`：算法与协议调优日志。',
        'NCCL_ENV': '`0x0080`：环境变量解析日志。',
        'NCCL_ALLOC': '`0x0100`：内存分配日志。',
        'NCCL_CALL': '`0x0200`：API 调用追踪日志。',
        'NCCL_PROXY': '`0x0400`：Proxy 后台线程日志。',
        'NCCL_NVLS': '`0x0800`：NVLink Sharp 日志。',
        'NCCL_BOOTSTRAP': '`0x1000`：Bootstrap 启动握手日志。',
        'NCCL_REG': '`0x2000`：内存注册缓存日志。',
        'NCCL_PROFILE': '`0x4000`：NCCL Profiler 框架日志。',
        'NCCL_RAS': '`0x8000`：RAS 健康监控子系统日志。',
        'NCCL_INSPECTOR': '`0x100000`（Inspector 插件专属高位标志）：专用于 Inspector 自身通信域追踪、落盘线程和错误诊断日志，避开低位保留区防止与核心冲突。',
        'NCCL_ALL': '`~0`：全子系统匹配掩码。',
    },
)

N[154] = dict(
    expect='匿名枚举@profiler.h:15',
    zh='Inspector 自带：Profiler 12 类事件位掩码枚举',
    brief='`ext-profiler/inspector/nccl/profiler.h` 自带的 12 类 Profiler 事件位掩码（bit 0 到 bit 11），Inspector 实际在 `init()` 中主要按位激活 `ncclProfileColl | ncclProfileKernelCh` 以实现低开销实时监控！',
    what=(
        '与 NCCL 核心和 `ext-profiler/example` 中的 12 类事件位掩码数值完全一致；之所以在 `inspector/nccl/profiler.h` 独立存在一份，是为了让 Inspector 插件作为独立工程编译时自包含全部 Profiler v1–v5 ABI 常量。'
    ),
    life='在 Inspector 的 Profiler `init()` 中组合写入 `*eActivationMask`，并在 `startEvent`/`stopEvent` 中分派事件类型。',
    m={
        'ncclProfileGroup': 'bit 0（`0x001`）：逻辑任务组事件。',
        'ncclProfileColl': 'bit 1（`0x002`）：集合通信执行事件（Inspector 核心采集目标之一，对应 [[inspectorCollInfo]]）。',
        'ncclProfileP2p': 'bit 2（`0x004`）：点对点执行事件。',
        'ncclProfileProxyOp': 'bit 3（`0x008`）：Proxy 单通道代理操作事件。',
        'ncclProfileProxyStep': 'bit 4（`0x010`）：Proxy 单步切片事件。',
        'ncclProfileProxyCtrl': 'bit 5（`0x020`）：Proxy 后台线程控制面事件。',
        'ncclProfileKernelCh': 'bit 6（`0x040`）：GPU 核函数单通道事件（Inspector 另一核心采集目标，对应 [[inspectorKernelChInfo]]，提供高精度硬件时钟！）。',
        'ncclProfileNetPlugin': 'bit 7（`0x080`）：底层网络插件细分事件。',
        'ncclProfileGroupApi': 'bit 8（`0x100`）：v5 Group API 呼叫事件。',
        'ncclProfileCollApi': 'bit 9（`0x200`）：v5 集合 API 呼叫事件。',
        'ncclProfileP2pApi': 'bit 10（`0x400`）：v5 点对点 API 呼叫事件。',
        'ncclProfileKernelLaunch': 'bit 11（`0x800`）：v5 CUDA 核函数发射事件。',
    },
)


# ==============================================================================
# 第五部分：ext-tuner/example CSV 策略调优插件与单元测试框架（4 个类型）
# ==============================================================================

N[232] = dict(
    expect='ncclTunerConstants_v5_t',
    zh='示例调优插件版：Tuner v5 性能模型常量表（6 张表）',
    brief='`ext-tuner/example/nccl/tuner.h` 定义的 Tuner v5 常量参数结构（供 `init()` 读写微调 NCCL 内置延迟/带宽代价模型），相比 2.28 核心版少了末尾的 `perChMaxNVLSTreeBws` 一项！',
    what=(
        'Tuner v5（[[ncclTuner_v5_t]]）不仅允许插件在每次集合调用的 `getCollInfo()` 里直接覆写代价表，还允许插件在 `init()` 时直接修改 NCCL 内部用于估算延迟和带宽的 6 张基准常量表（这样即使某些消息大小没写死规则，NCCL 自己算出来的默认选型也会更贴合特定集群硬件）。\n'
        '注意：本示例头文件仅包含 6 个数组成员（比核心 `src/include/plugin/tuner/tuner_v5.h` 的 [[ncclTunerConstants_v5_t]] 少了最新的 `perChMaxNVLSTreeBws`），因此未命中 `copyOf` 需独立对照理解。'
    ),
    life='由 NCCL 核心初始化并填入默认硬件参数，在调用插件 `init(..., constants)` 时作为输入/输出指针传入，允许插件原地调优。',
    m={
        'baseLatencies': '二维表 `[NCCL_NUM_ALGORITHMS][NCCL_NUM_PROTOCOLS]`：各算法与协议组合的基础软件启动延迟（微秒）。',
        'hwLatencies': '三维表 `[NCCL_NUM_HW_LINKS][NCCL_NUM_ALGORITHMS][NCCL_NUM_PROTOCOLS]`：不同物理互连链路（NVLink / PCIe / Net）上各算法协议的硬件单跳延迟（微秒）。',
        'llMaxBws': '二维表 `[NCCL_NUM_COMPCAPS][NCCL_NUM_TUNING_SCALES]`：不同 GPU 架构代际与规模档位下 LL 协议的最大有效带宽上限（GB/s）。',
        'perChMaxRingLL128Bws': '二维表 `[NCCL_NUM_COMPCAPS][NCCL_NUM_TUNING_SCALES]`：Ring 算法配合 LL128 协议时的单通道最大带宽上限（GB/s）。',
        'perChMaxTreeLL128Bws': '二维表 `[NCCL_NUM_COMPCAPS][NCCL_NUM_TUNING_SCALES]`：Tree 算法配合 LL128 协议时的单通道最大带宽上限（GB/s）。',
        'perChMaxTreeBws': '二维表 `[NCCL_NUM_COMPCAPS][NCCL_NUM_TUNING_SCALES]`：Tree 算法（Simple 协议）的单通道最大带宽上限（GB/s）。',
    },
)

N[234] = dict(
    expect='TuningConfig',
    zh='示例调优插件：单条 CSV 调优策略规则',
    key=True,
    brief='`ext-tuner/example/plugin.c` 解析 [[env:NCCL_TUNER_CONFIG_FILE]] 中一行 CSV 规则后生成的内存记录，定义“在什么集合/消息范围/集群规模/流水线/注册缓冲条件下，强制选用哪个算法、协议与通道数”！',
    what=(
        '这套示例调优插件是生产环境中最容易直接拿来改用的参考模板：运维或算法工程师只需写一个纯文本 CSV 文件（格式为 `colltype,minbytes,maxbytes,algorithm,protocol,channels,nNodes,nRanks[,numPipeOps[,regBuff]]`），并用 [[env:NCCL_TUNER_CONFIG_FILE]] 指给插件。\n'
        '每次 NCCL 调用 `getCollInfo()` 时，插件按顺序扫描 [[TunerContext.configs]] 数组，找到匹配当前集合类型、字节区间 `[minBytes, maxBytes]`、节点/卡数（`-1` 表示通配任意）、分组流水操作数 `numPipeOps` 和注册缓冲标志 `regBuff` 的规则，直接把对应的 `collCostTable[algorithm][protocol]` 设为极小值 `0.0` 并覆写 `*nChannels`！'
    ),
    life='在 `loadConfig()` 中按有效 CSV 行数一次性 `malloc` 动态数组挂在 [[TunerContext.configs]] 下，在 `finalize()` 时统一释放。',
    m={
        'collType': '该规则适用的集合通信原语枚举（[[ncclFunc_t]]，如 `broadcast`/`reduce`/`allgather`/`reducescatter`/`allreduce`）。',
        'minBytes': '规则匹配的消息字节数下界（闭区间起点，包含该值）。',
        'maxBytes': '规则匹配的消息字节数上界（闭区间终点，包含该值）。',
        'algorithm': '命中规则后强制推荐的集合算法 ID（`NCCL_ALGO_RING` / `TREE` / `COLLNET_*` / `NVLS*` / `PAT`）。',
        'protocol': '命中规则后强制推荐的通信协议 ID（`NCCL_PROTO_LL` / `LL128` / `SIMPLE`）。',
        'nChannels': '命中规则后建议使用的 GPU 通道数（设为 `-1` 或 `0` 时保持 NCCL 默认通道数不变）。',
        'nNodes': '规则匹配的物理节点数条件（设为 `-1` 表示通配任意节点数）。',
        'nRanks': '规则匹配的通信域总 Rank 数条件（设为 `-1` 表示通配任意 Rank 数）。',
        'numPipeOps': '第 9 列可选字段：匹配同组内并发流水线操作数（`numPipeOps`）；CSV 省略或填 `-1` 表示通配任意值。',
        'regBuff': '第 10 列可选字段：匹配用户缓冲区是否支持零拷贝注册（`0`/`1`）；CSV 省略或填 `-1` 表示通配任意值。',
    },
)

N[235] = dict(
    expect='TunerContext',
    zh='示例调优插件：每通信域上下文句柄',
    key=True,
    brief='`ext-tuner/example/plugin.c` 在 `init()` 中为每个通信域创建的调优插件上下文，持有动态加载的 CSV 规则数组 [[TuningConfig]]、集群规模、NVLink 域拓扑信息 [[ncclNvlDomainInfo_v5_t]] 与日志回调！',
    what=(
        'NCCL 为每个通信域独立初始化一份 Tuner 上下文指针并托管在 [[ncclComm]] 中。\n'
        '示例插件通过“两遍扫描（先 `countConfigLines()` 精确统计有效行数，再精确 `malloc` 数组）”避免固定数组上限，把所有规则读进 `configs`，同时把 `nRanks`、`nNodes` 和 v5 新增的 `nvlDomainInfo`（多机 MNNVL NVLink 域信息）缓存下来，让每次热路径的 `getCollInfo()` 都能在纳秒/微秒级完成规则匹配。'
    ),
    life='在 `pluginInit()` 中分配并加载 CSV 配置，经由 `void** ctx` 返回给 NCCL；每次 `pluginGetCollInfo()` 传入使用；在 `pluginDestroy()` 中释放 `configs` 与自身。',
    m={
        'configs': '指向动态分配的 [[TuningConfig]] 规则数组（若未找到配置文件或文件为空则为 `NULL`）。',
        'numConfigs': '实际成功解析并载入 `configs` 数组的规则条数。',
        'maxConfigs': '为 `configs` 分配的数组容量上限（由第一遍扫描的有效行数确定）。',
        'nRanks': '当前通信域的总 Rank 数量（用于在 `getCollInfo()` 中匹配 [[TuningConfig.nRanks]]）。',
        'nNodes': '当前通信域跨越的物理节点数（用于在 `getCollInfo()` 中匹配 [[TuningConfig.nNodes]]）。',
        'logFunction': 'NCCL 核心注入的调试日志回调函数（`ncclDebugLogger_t`），用于按 `NCCL_TUNING` 子系统输出规则加载与命中信息。',
        'nvlDomainInfo': 'Tuner v5 传入的 NVLink 域拓扑描述（[[ncclNvlDomainInfo_v5_t]]，含 NVLink 域数量及每域最小/最大卡数，支持针对 GB200/MNNVL 拓扑做差异化调优）。',
    },
)

N[236] = dict(
    expect='TestCase',
    zh='示例调优插件单元测试注册表项',
    brief='`ext-tuner/example/test/test_plugin.c` 用于注册和按名调度 15 项 Tuner 插件单元测试的表驱动结构体，覆盖配置解析、边界匹配、压力测试、NVL 域与常量表校验！',
    what=(
        '开发外部 Tuner 插件时，不需要每次都拉起多机多卡 GPU 训练集群才能验证规则解析逻辑！\n'
        '官方在 `ext-tuner/example/test/test_plugin.c` 里提供了一套脱离 GPU 的纯 CPU 单元测试套件：`test_cases[]` 数组用 `TestCase` 登记了 15 个测试用例（以 `{NULL, NULL, NULL}` 哨兵结尾），支持不带参数一键全跑，也支持命令行指定单个测试名（如 `./test_plugin size regbuff`）和 `--help` 打印帮助清单。'
    ),
    life='作为静态全局数组 `test_cases[]` 的元素驻留在测试程序数据段中，由 `main()` / `find_test()` / `show_help()` 遍历驱动。',
    m={
        'name': '测试用例的命令行短名称（如 `"init"`、`"config-valid"`、`"size"`、`"stress-config"`、`"nvl-domain"`、`"constants"`）；末尾哨兵项为 `NULL`。',
        'func': '指向具体单元测试执行函数的函数指针（`TestFunction`，通常返回通过/失败状态码）。',
        'description': '该测试用例的一句话英文说明，运行 `--help` 时直接展示给开发者。',
    },
)
