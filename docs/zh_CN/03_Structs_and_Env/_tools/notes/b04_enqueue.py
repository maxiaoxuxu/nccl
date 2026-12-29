# -*- coding: utf-8 -*-
"""b04_enqueue：第 4 章（任务入队、内核计划与调度，29 个类型、224 个成员键）。
严格对照 NCCL 2.28.9 源码（src/enqueue.cc、src/include/comm.h、src/include/info.h、
src/include/ce_coll.h、src/ce_coll.cc、src/include/strongstream.h、src/misc/strongstream.cc、
src/group.cc、src/scheduler/symmetric_sched.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C04': (
        '这一章串起 NCCL **“从用户调 API 到真正把 CUDA Kernel 发射上 GPU”** 的完整调度管线（共 29 个类型），承接前两章的 [[ncclComm]] 与 [[ncclTopoGraph]]，向下无缝衔接第 5 章的设备侧任务结构（[[ncclDevKernelArgs]]、[[ncclDevWorkBatch]]、[[ncclDevWorkColl]]、[[ncclDevWorkP2p]]）。\n\n'
        '整个入队与调度过程分为 **4 个清晰阶段**：\n'
        '1. **阶段一：接单入队（用户 API → 原始任务对象）**\n'
        '   - 每次调用 `ncclAllReduce()`、`ncclSend()` 等公开 API 时，入口函数先将用户参数打包成轻量级传参包 [[ncclInfo]] 送入 `ncclEnqueueCheck()`。\n'
        '   - 集合通信任务封装成 [[ncclTaskColl]]，投入 [[ncclKernelPlanner.collSorter]]（利用 [[ncclTaskCollSorter]] 的 81 个对数桶实现 `O(1)` 近似降序排列，让大消息优先抢占通道）；点对点任务封装成 [[ncclTaskP2p]]，按对端 rank 挂入 [[ncclKernelPlanner::Peer]] 的收发队列；同组涉及的所有用户 CUDA 流记录在 [[ncclCudaStreamList]] 链表中。\n'
        '   - 组提交框架通过 [[ncclGroupTaskType]] 区分“普通集合通信”与“对称内存/CE 注册”两类组任务，通过 [[ncclLaunchMode]] 控制多卡同进程下的并行发射或组同步发射策略。\n'
        '2. **阶段二：合批排班（`ncclKernelPlanner` → `ncclKernelPlan`）**\n'
        '   - 调用 `ncclGroupEnd()` 触发 `ncclLaunchPrepare()` 后，规划总管 [[ncclKernelPlanner]] 利用临时施工台 [[ncclKernelPlanner::WipPlan]]（含 64 个 [[WipPlan::Channel]]），逐个把 `ncclTaskColl` / `ncclTaskP2p` 翻译成第 5 章的设备侧工作单，挂进主机链表 [[ncclWorkList]] 与 [[ncclWorkBatchList]]。\n'
        '   - 打包时靠 [[ncclKernelPlanBudget]] 严控 4 KB kernel 参数区和 Work FIFO 空间上限，并用 `hostToDevRedOp()`（内含局部类型双关匿名联合体）把归约操作编译为 [[ncclDevRedOpFull]]，最终组装出一张或多张可直接发射的 [[ncclKernelPlan]]。\n'
        '3. **阶段三：零 SM 引擎支线 —— CE（Copy Engine）集合通信**\n'
        '   - 在 CUDA Driver ≥ 12.5 且支持对称窗口的场景下，`AllGather` / `AlltoAll` / `Scatter` / `Gather` 可走不占用任何 GPU SM 算力的 **CE Collective** 路线：首次触发时借 [[ncclCeInitTask]] 在组内初始化 [[ncclCeColl]]（分配对称同步窗口与 Ready/Complete 乒乓标志），执行时把 [[ncclCeCollArgs]] 组装成 [[ncclCeBatchOpsParams]] 交给 GPU 异步拷贝引擎批量搬运。\n'
        '4. **阶段四：保序发射、CUDA Graph 捕获与异步回收**\n'
        '   - 为保证 NCCL 内部流在“实时直接发射”与“CUDA Graph 捕获重放”混用时依然严格保序，强流机制用 [[ncclCudaGraph]] 封装捕获图身份，用 [[ncclStrongStream]] 与 [[ncclStrongStreamCapture]] 维护实时流、多张捕获流与串行事件，并用 [[ncclCudaContext]] 配合 [[ncclImplicitOrder]] 维护同上下文跨通信器的隐式发射序。\n'
        '   - 发射后，通过 [[uploadWork_cleanup_t]] 在 Work FIFO 拷贝完毕后异步释放临时主机缓冲，通过 [[KernelFinishCallback]] 在 GPU 执行完毕后前推 [[ncclComm.workFifoConsumed]] 腾出环形空间。\n\n'
        '**建议阅读顺序：** [[ncclInfo]] → [[ncclTaskColl]] / [[ncclTaskP2p]] → [[ncclTaskCollSorter]] → [[ncclKernelPlanner]] / [[ncclKernelPlanner::Peer]] / [[ncclKernelPlanner::WipPlan]] / [[WipPlan::Channel]] → [[ncclKernelPlan]] / [[ncclWorkList]] / [[ncclWorkBatchList]] / [[ncclKernelPlanBudget]] → [[ncclStrongStream]] / [[ncclCudaGraph]] / [[ncclStrongStreamCapture]] / [[ncclCudaContext]] → [[ncclCeColl]] 等 CE 结构体。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：用户 API 入队传参 & 原始任务对象（ncclInfo / ncclTaskColl / ncclTaskP2p）
# ==============================================================================

N[676] = dict(
    expect='ncclInfo',
    zh='API 入队统一参数包',
    key=True,
    brief='公开集合/P2P API 入口把用户传进来的全部实参打包成统一结构，交给 ncclEnqueueCheck() 做校验与入队。',
    what=(
        'NCCL 对外提供了 `ncclAllReduce`、`ncclBroadcast`、`ncclReduceScatter`、`ncclAllGather`、`ncclSend`、`ncclRecv` 等十几个 C API，'
        '每个函数的形参列表略有差异，但后续的参数检查、Profiler 记录、CUDA Graph 捕获检查和任务入队流程高度一致。\n\n'
        '因此每个 API 入口函数（如 `src/collectives.cc`）都会在栈上填好一个 `ncclInfo`（把没有的参数如 `root` 或 `op` 填成默认值），'
        '然后统一调用 `ncclEnqueueCheck(&info)`（`src/enqueue.cc:2618`），再由它分流生成 [[ncclTaskColl]] 或 [[ncclTaskP2p]] 放进 [[ncclKernelPlanner]]！'
    ),
    life='在 `src/collectives.cc` 各公开 API 函数栈上临时创建，传给 `ncclEnqueueCheck()` → `taskAppend()`，任务入队完毕函数返回即销毁。',
    analogy='就像医院分诊台的“统一挂号单”：不管病人来看内科（AllReduce）还是外科（Send/Recv），窗口都先抄到同一张 `ncclInfo` 表格上，方便后台统一核验身份和分诊派单。',
    m={
        'coll': '操作种类枚举（[[ncclFunc_t]]），标明本次调用是 `ncclFuncAllReduce`、`ncclFuncAllGather`、`ncclFuncSend`、`ncclFuncRecv` 等哪一种通信原语。',
        'opName': '操作的可读英文名字符串（`const char*`，如 `"AllReduce"`、`"Send"`），用于报错提示 `WARN("%s: ...")` 和 `TRACE_CALL` 调用追踪日志（`enqueue.cc:2622-2648`）。',
        'sendbuff': '用户提供的发送缓冲区 GPU 显存地址（`const void*`；纯接收操作如 `ncclRecv` 时为 `NULL` 或忽略）。',
        'recvbuff': '用户提供的接收缓冲区 GPU 显存地址（`void*`；纯发送操作如 `ncclSend` 时为 `NULL` 或忽略）。',
        'count': '本次通信的元素个数（`size_t`，注意是**元素数**而非字节数；例如 AllGather 里是每个 rank 发送的元素数，ReduceScatter 里是每个 rank 接收的元素数）。',
        'datatype': '数据元素类型枚举（[[ncclDataType_t]]，如 `ncclFloat32`、`ncclBfloat16`、`ncclInt8` 等）。',
        'op': '归约运算枚举（[[ncclRedOp_t]]，如 `ncclSum`、`ncclAvg` 或用户自定义 `PreMulSum`；非归约操作如 Broadcast/AllGather/P2P 填 `ncclSum` 占位）。',
        'root': '根 rank 编号（`int`）：对于 `Broadcast` / `Reduce` / `Scatter` / `Gather` 表示根节点 rank；对于点对点 `Send` / `Recv` 表示通信对端 `peer` rank 编号（源码注释 `peer for p2p operations`）。',
        'comm': '用户传入的通信器句柄（`ncclComm_t`，即指向 [[ncclComm]] 的指针）。',
        'stream': '用户指定的 CUDA 流（`cudaStream_t`），决定了本次通信在 GPU 上相对用户计算核函数的执行顺序，也决定了是否正处于某个 CUDA Graph 的捕获态。',
        'chunkSteps': '算法参数：处理单个 chunk 所需的流水线 step 数（`int`，由入口按操作类型预填，例如 Ring 常用 `ALLREDUCE_CHUNKSTEPS`）。',
        'sliceSteps': '算法参数：处理单个 slice 所需的流水线 step 数（`int`，配合 `chunkSteps` 决定每个 chunk 切几片发）。',
    },
)

N[521] = dict(
    expect='ncclTaskColl',
    zh='主机侧集合通信任务单',
    key=True,
    brief='一次用户集合通信调用在 Host 调度队列里的完整档案，贯穿“排序 → 选算法协议 → 缓冲注册 → 切分通道 → 翻译成 GPU 工作单”全流程。',
    what=(
        '当用户调用一次 `ncclAllReduce` / `ncclAllGather` 等集合通信（尤其在 `ncclGroupStart()` ~ `ncclGroupEnd()` 之间可能一口气提交几十个集合操作）时，'
        'NCCL 并不会立刻发射 kernel，而是先从 [[ncclComm.memPool_ncclTaskColl]] 对象池里分配一个 `ncclTaskColl` 保存这次操作。\n\n'
        '在 `ncclGroupEnd()` 排班阶段，调度器会逐步给 `ncclTaskColl` 填满决策结果：\n'
        '1. **排序与分类**：先按估算流量 `trafficBytes` 放进 [[ncclTaskCollSorter]] 降序排列，再分流到普通队列（`collTaskQueue`）、对称内存队列（`collSymTaskQueue`）或 CE 零 SM 队列（`collCeTaskQueue`）。\n'
        '2. **选算法与注册**：通过代价模型选定 `algorithm`、`protocol`、`nMaxChannels`、`nWarps`、`devFuncId`，并尝试完成 IPC / NVLS / Network / Symmetric 零拷贝缓冲注册（填入各种 `Mhandle` / `NetHandles` / `RmtAddrs`）。\n'
        '3. **下发设备侧**：最终在 `scheduleCollTasksToPlan()` 里被翻译成一个 [[ncclDevWorkColl]]（或 [[ncclDevWorkCollReg]]）交给 GPU，同时把 `ncclTaskColl` 挂到 [[ncclKernelPlan.collTaskQueue]] 供 Profiler 上报及计划回收时归还对象池！'
    ),
    life='在 `taskAppend()`（`src/enqueue.cc:2465-2540`）中从 `comm->memPool_ncclTaskColl` 分配并填基础字段；经 `prepareTasksAndCollPreconnect()` 填完算法/协议/注册句柄；转移到 `plan->collTaskQueue`；在 `reclaimPlan()`（`src/enqueue.cc:1350-1358`）中释放 `NetHandles` 数组并归还给 `memPool_ncclTaskColl`。',
    analogy='就像快递分拣中心的一张“大宗物流工单”：刚收件时只写了寄件地址和重量（`sendbuff`/`count`），经过调度台逐站盖章后，上面依次多出“走空运还是陆运（`algorithm`/`protocol`）”、“分配几条传送带（`nChannels`）”、“VIP 免检通道号（`regBufType`/句柄）”，最后按工单装车发给 GPU。',
    sections={
        'next': '① 基础通信参数与归约算子',
        'trafficBytes': '② 调度决策结果（流量、算法、协议、通道与核函数）',
        'regBufType': '③ 零拷贝缓冲注册句柄与对称窗口',
        'eActivationMask': '④ Profiler 剖析句柄与最终通道数',
    },
    m={
        'next': '侵入式单向链表指针（[[ncclTaskColl]] 指针），用来把任务依次串进 [[ncclTaskCollSorter]]、[[ncclKernelPlanner.collTaskQueue]] 以及最终的 [[ncclKernelPlan.collTaskQueue]]。',
        'func': '集合通信函数种类（[[ncclFunc_t]]，如 `ncclFuncAllReduce`、`ncclFuncAllGather`、`ncclFuncReduceScatter`、`ncclFuncBroadcast`、`ncclFuncReduce` 等）。',
        'sendbuff': '用户发送显存指针（`void const*`，原样来自 [[ncclInfo.sendbuff]]），最终拷入 [[ncclDevWorkColl.sendbuff]] 或交给 [[RingAlgorithm]]。',
        'recvbuff': '用户接收显存指针（`void*`，原样来自 [[ncclInfo.recvbuff]]），最终拷入 [[ncclDevWorkColl.recvbuff]]。',
        'count': '通信元素个数（`size_t`）。在 `enqueue.cc:394` 进行同类型小任务批量估算（`agg.count`）以及 `calcCollChunking()` 切块时使用。',
        'root': '根 rank 编号（`int`，仅 Broadcast / Reduce / Scatter / Gather 有效），最终拷入 [[ncclDevWorkColl.root]]。',
        'datatype': '数据元素类型（[[ncclDataType_t]]），用于查字节宽度 `ncclTypeSize()`、选择设备核函数 `devFuncId` 以及 NVLS 硬件支持判定。',
        'opHost': 'Host 侧原始归约操作枚举（[[ncclRedOp_t]]），原样保留以便传递给 CollNet/SHARP 网卡插件或 Proxy 线程（`enqueue.cc:1758,2144`）。',
        'opDev': '已通过 `hostToDevRedOp()` 编译好的设备侧完整归约算子（[[ncclDevRedOpFull]]），包含设备枚举 `op` 以及 `Avg`/`PreMulSum`/`MinMax` 所需的标量或掩码参数。',
        'chunkSteps': '每个 chunk 对应的流水线 step 数（`int`），决定设备与 Proxy 步进比例。',
        'sliceSteps': '每个 slice 对应的流水线 step 数（`int`）。',
        'trafficBytes': '调度器估算出的本次集合通信等效字节流量（`size_t`，例如 AllReduce 约等于 `2 * count * elemSize`，LL 协议因携带标志位还会乘 4，`enqueue.cc:419`）。用于 [[ncclTaskCollSorter]] 排序以及多任务合并时按流量权重分配通道。',
        'nMaxChannels': '8 位有符号位段（`int32_t:8`）：代价模型/调优器为这个任务建议使用的**最大通道数上限**（可能被多任务共享缩减，最终实发通道数记在末尾的 `nChannels`）。',
        'nWarps': '8 位有符号位段（`int32_t:8`）：运行此任务选中的 kernel 所需的 CUDA warp 数量（乘 `WARP_SIZE` 即 32 后更新 [[ncclKernelPlan.threadPerBlock]]）。',
        'algorithm': '8 位有符号位段（`int32_t:8`）：最终选定的集合算法编号（如 `NCCL_ALGO_RING`、`NCCL_ALGO_TREE`、`NCCL_ALGO_NVLS`、`NCCL_ALGO_NVLS_TREE`、`NCCL_ALGO_COLLNET_DIRECT`、`NCCL_ALGO_COLLNET_CHAIN`、`NCCL_ALGO_PAT`）。',
        'protocol': '8 位有符号位段（`int32_t:8`）：最终选定的传输协议编号（`NCCL_PROTO_LL`、`NCCL_PROTO_LL128` 或 `NCCL_PROTO_SIMPLE`）。',
        'isCollnet': '1 位标志（`uint32_t:1`）：本任务是否使用 CollNet/SHARP 跨机网络（包括 `COLLNET_DIRECT`/`COLLNET_CHAIN` 以及多机 `NVLS`，`enqueue.cc:407`），用于把任务按 `kind = 2*isCollnet + isNvls` 归桶调度。',
        'isNvls': '1 位标志（`uint32_t:1`）：本任务是否使用 NVLS（NVLink Sharp）硬件多播引擎。',
        'isSymLast': '1 位标志（`uint32_t:1`）：仅在对称内存集合调度器（`src/scheduler/symmetric_sched.cc:73,138`）中使用，标记“当前任务是一组可合并对称任务的最后一个”，指示调度循环在此截断打包。',
        'devFuncId': '29 位无符号位段（`uint32_t:29`）：由 `ncclDevFuncId(func, opDev.op, datatype, algorithm, protocol)` 编码出的设备核函数 ID，用来索引 `ncclDevKernelForFunc[devFuncId]` 找到要发射的 CUDA kernel 符号并填入 [[ncclDevWorkBatch.funcId]]。',
        'regBufType': '本次任务实际生效的缓冲注册类型位掩码（`int`）：可按位组合 `NCCL_IPC_REG_BUFFER`（机内 P2P IPC 零拷贝）、`NCCL_NVLS_REG_BUFFER`（NVLS 多播零拷贝）、`NCCL_NET_REG_BUFFER`（网络 RDMA 零拷贝）。',
        'nCleanupQueueElts': '本任务在缓冲注册期间往 [[ncclKernelPlanner.collCleanupQueue]] 里压入的清理回调个数（`int`，见 `src/register/coll_reg.cc`）。任务真正编入某张 `plan` 时，`enqueue.cc:765` 会精确取出这 `nCleanupQueueElts` 个回调转移给 `plan->cleanupQueue`，保证计划销毁时准确解注册。',
        'sendWin': '若 `sendbuff` 落在已注册的对称内存窗口内，指向对应的设备运行时窗口 [[ncclDevrWindow]]（用于对称 kernel 或 CE 集合通信，`symmetric_sched.cc:26`、`enqueue.cc:1448`）。',
        'recvWin': '若 `recvbuff` 落在已注册的对称内存窗口内，指向对应的 [[ncclDevrWindow]]。',
        'sendMhandle': 'CollNet 模式下 `sendbuff` 的网络注册内存句柄（`void*`，由 `ncclCollnetGraphRegisterBuffer()` 填回，传给 `proxyOp->sendMhandle`）。',
        'recvMhandle': 'CollNet 模式下 `recvbuff` 的网络注册内存句柄（`void*`，传给 `proxyOp->recvMhandle`）。',
        'sendNetHandles': '按通道索引的指针数组（`void**`，长度 `MAXCHANNELS`）：Ring 网络零拷贝模式下 `sendbuff` 在每条通道发送网卡上的 RDMA 注册句柄，构造 [[RingAlgorithm]] 时传入，在 `reclaimPlan()` 中 `free()`。',
        'recvNetHandles': '按通道索引的指针数组（`void**`）：Ring 网络零拷贝模式下 `recvbuff` 在每条通道接收网卡上的 RDMA 注册句柄。',
        'srecvNetHandles': '按通道索引的指针数组（`void**`）：Ring 网络零拷贝模式下 `recvbuff` 在每条通道**发送网卡**上的 RDMA 注册句柄（供 Ring 后续阶段从 `recvbuff` 转发给下一跳，在 `enqueue.cc:1354` 释放）。',
        'sendbuffOffset': 'IPC / NVLS 零拷贝注册命中时，`sendbuff` 相对于注册基址的字节偏移（`uintptr_t`，拷入 [[ncclDevWorkColl.sendbuffOffset]]）。',
        'recvbuffOffset': 'IPC / NVLS 零拷贝注册命中时，`recvbuff` 相对于注册基址的字节偏移（`uintptr_t`，拷入 [[ncclDevWorkColl.recvbuffOffset]]）。',
        'sendbuffRmtAddrs': '指向 GPU 显存中远端对端 `sendbuff` 映射地址表的指针（`uintptr_t*`，按本地 rank 索引，拷入 [[ncclDevWorkColl.sendbuffRmtAddrs]] 供 GPU kernel 直接读写邻居显存）。',
        'recvbuffRmtAddrs': '指向 GPU 显存中远端对端 `recvbuff` 映射地址表的指针（`uintptr_t*`，拷入 [[ncclDevWorkColl.recvbuffRmtAddrs]]）。',
        'eActivationMask': 'Profiler 插件激活事件掩码（`int`），按位决定是否开启 `ncclProfileKernelCh`、`ncclProfileProxyOp` 等各级性能事件采集。',
        'groupApiEventHandle': 'Profiler 插件为外层 `ncclGroupStart/End` API 分配的事件句柄（`void*`，透传给 `plan->groupApiEventHandle` 以建立事件父子关系）。',
        'collApiEventHandle': 'Profiler 插件为本次集合 API 调用（如 `ncclAllReduce`）分配的事件句柄（`void*`）。',
        'eventHandle': 'Profiler 插件为本次集合任务（Task 级别）分配的事件句柄（`void*`，供下游 ProxyOp 挂接父事件，`enqueue.cc:1277`）。',
        'nChannels': '最终实际分配给本任务的通信通道个数（`uint8_t`，在 `enqueue.cc:638` 写回，同时用于 Profiler 上报）。',
    },
)

N[522] = dict(
    expect='ncclTaskP2p',
    zh='主机侧点对点任务单',
    key=True,
    brief='一次 ncclSend 或 ncclRecv 调用在 Host 调度队列里的任务单，按对端 rank 暂存在 ncclKernelPlanner::Peer 中等待配对排班。',
    what=(
        '当用户调用 `ncclSend(sendbuff, count, datatype, peer, comm, stream)` 或 `ncclRecv(...)` 时，'
        'NCCL 会从 [[ncclComm.memPool_ncclTaskP2p]] 对象池分配一个 `ncclTaskP2p`，并按 `peer` 编号挂入 `comm->planner.peers[peer]` 的 `sendQueue` 或 `recvQueue`。\n\n'
        '在 `scheduleP2pTasksToPlan()`（`src/enqueue.cc:1039-1119`）排班时，NCCL 会把同一轮（顺着 [[ncclComm.p2pSchedule]] 排列好的无死锁配对表）的一发一收**合并打包进同一个 [[ncclDevWorkP2p]]**（发往 `sendRank` 同时收自 `recvRank`），从而在同一个 GPU 线程块里双向打满全双工带宽！'
    ),
    life='在 `taskAppend()`（`src/enqueue.cc:2393-2415`）中从 `comm->memPool_ncclTaskP2p` 分配并挂到 `planner->peers[peer]`；排班时移入 `plan->p2pTaskQueue`；在 `reclaimPlan()`（`src/enqueue.cc:1359-1365`）中停止 Profiler 事件并归还对象池。',
    m={
        'next': '侵入式单向链表指针（[[ncclTaskP2p]] 指针），依次串入 [[ncclKernelPlanner::Peer.sendQueue]] / `recvQueue` 与 [[ncclKernelPlan.p2pTaskQueue]]。',
        'func': '底层操作种类（[[ncclFunc_t]]），取值为 `ncclFuncSend` 或 `ncclFuncRecv`。',
        'collAPI': '上层原始 API 种类（[[ncclFunc_t]]，例如用户是通过 `ncclAlltoAll` / `ncclScatter` / `ncclGather` 拆分下来的，还是直接调用的 `ncclSend` / `ncclRecv`），供 Profiler 插件还原上层语义（`enqueue.cc:950,2397`）。',
        'buff': '用户提供的 GPU 显存缓冲区地址（`void*`：发送任务时为 `sendbuff`，接收任务时为 `recvbuff`）。若发往自己且 `send->buff == recv->buff`，`enqueue.cc:1083` 会直接识别为原位空操作跳过拷贝！',
        'count': '本次点对点传输的数据元素个数（`size_t`）。',
        'datatype': '数据元素类型枚举（[[ncclDataType_t]]）。',
        'root': '对端（peer）rank 编号（`int`）：对 `Send` 来说是接收方 rank，对 `Recv` 来说是发送方 rank。',
        'bytes': '预先算好的总传输字节数（`size_t`，等于 `count * ncclTypeSize(datatype)`，`enqueue.cc:2402`），用于计算切块数和 P2P 通道分配。',
        'eActivationMask': 'Profiler 插件事件激活掩码（`int`）。',
        'groupApiEventHandle': '外层 `ncclGroupStart/End` 的 Profiler 事件句柄（`void*`）。',
        'p2pApiEventHandle': '本次 `ncclSend`/`ncclRecv` API 调用的 Profiler 事件句柄（`void*`）。',
        'eventHandle': '本次 P2P Task 级别的 Profiler 事件句柄（`void*`，`plugin/profiler.cc:446` 启动）。',
        'nChannels': '本次 P2P 任务实际分配到的通道个数（`uint8_t`）。',
    },
)

# ==============================================================================
# 第二部分：规划总管、桶排序器、工作台与最终计划（Planner / Sorter / WipPlan / Plan）
# ==============================================================================

N[527] = dict(
    expect='ncclKernelPlanner',
    zh='内核任务规划总管',
    key=True,
    brief='内嵌在 ncclComm.planner 中的核心调度总管，负责“积攒 Group 内任务 → 排序分流 → 按通道打包成 ncclKernelPlan → 依次发射”。',
    what=(
        '在 NCCL 中，几乎所有集合通信与 P2P 通信都要经过 [[ncclComm.planner]]（即 `ncclKernelPlanner`）这个“中央调度室”。\n\n'
        '它用 4 段清晰的分区完整覆盖了一次 `ncclGroupStart()` ~ `ncclGroupEnd()` 期间的全部主机侧调度状态：\n'
        '1. **积攒区（Group 期间）**：`collSorter`（按大小降序收集合任务）、`peers[nRanks]`（按对端收 P2P 任务）、`streams`（收集所有用户 CUDA 流）与 `capturingGraph`（检查是否处于同一张 CUDA Graph 捕获态）。\n'
        '2. **待排班分类队列**：把集合任务按执行引擎分流为常规队列 `collTaskQueue`、零 SM 拷贝引擎队列 `collCeTaskQueue` 和对称内存队列 `collSymTaskQueue`，并暂存准备好的设备工作单 `collWorkQueue` 与注册清理回调 `collCleanupQueue`。\n'
        '3. **施工工作台（`wipPlan`）**：构建当前这一张 [[ncclKernelPlan]] 时，按 64 条通道分别记录正在组装的 batch 和 ProxyOp 队列。\n'
        '4. **待发射成品区**：`planQueue` 存放已装配好的所有 [[ncclKernelPlan]]，`unlaunchedPlansHead` 指向下一张待发射的计划（当一次 Group 里任务太多塞不进单次 kernel 发射时，会拆成多张计划轮番发射）。'
    ),
    life='作为 [[ncclComm.planner]] 的内嵌成员随通信器创建；`peers` 数组在通信器初始化时按 `nRanks` 分配；每次 `ncclGroupEnd()` 执行完毕后，各临时队列清空复原，可反复复用直至通信器销毁。',
    analogy='就像航空货运调度中心：收货口（`collSorter` / `peers`）先把同批寄来的货物按大小和目的地分类，配载台（`wipPlan`）按飞机货舱限重装板，装好的航班计划单放进起飞队列（`planQueue`）依次放行。',
    sections={
        'collSorter': '① Group 积攒区（任务计数、用户流与 CUDA Graph 状态）',
        'collTaskQueue': '② 待排班分类队列（常规 / CE / 对称 / 清理）',
        'wipPlan': '③ 当前计划施工台与成品发射队列',
    },
    m={
        'collSorter': '对数桶近似降序排序器（[[ncclTaskCollSorter]]）。所有普通集合任务入队时先插进这里（`enqueue.cc:2491`），`ncclGroupEnd()` 时一键按 `trafficBytes` 从大到小吐出，让大任务先排、小任务填缝。',
        'peers': '长度为 `comm->nRanks` 的 [[ncclKernelPlanner::Peer]] 动态数组（按对端 rank 下标索引），分别缓冲发往和收自每个对端的 [[ncclTaskP2p]] 链表。',
        'nTasksColl': '当前积攒/尚未排入计划的常规集合任务总数（`int`）。每成功装入计划一个就减 1（`enqueue.cc:771`）。',
        'nTasksP2p': '当前积攒/尚未排入计划的 P2P 任务总数（`int`，等于 `nTasksP2pSend + nTasksP2pRecv`）。',
        'nTasksP2pSend': '当前待排班的 `ncclSend` 任务数（`int`），用于 `scheduleP2pTasksToPlan()` 估算 P2P 通道配额。',
        'nTasksP2pRecv': '当前待排班的 `ncclRecv` 任务数（`int`）。',
        'persistent': '本次 Group 是否处于 **CUDA Graph 捕获持久化模式**（`bool`，等于 `ncclCudaGraphValid(capturingGraph)`）。为 `true` 时，生成的计划在图多次重放期间必须持久存活，不能用临时环形 Work FIFO，而要改用持久显存 `workBufPersistent` 并挂 CUDA Graph 销毁回调来回收！',
        'streams': '记录本组所有任务涉及到的去重用户 CUDA 流链表头指针（[[ncclCudaStreamList]] 指针）。其中**链表首节点 `streams->stream` 被选作本次通信的 `launchStream`**，其余流通过 CUDA Event 汇入它并在结束后再扇出同步（`enqueue.cc:1493-1503`）。',
        'streamRecent': '缓存最近一次入队任务的用户 `cudaStream_t`（快速路径优化：`enqueue.cc:2342` 先和它比对，如果整组任务都用同一条流，就免去了遍历 `streams` 链表去重的开销；`streams == nullptr` 时忽略）。',
        'capturingGraph': '记录当前整组用户流所共同归属的 CUDA Graph 捕获信息（[[ncclCudaGraph]]）。NCCL 要求同一 Group 内的所有流要么都没在捕获、要么正被**同一张** CUDA Graph 捕获，否则无法合批发射。',
        'collTaskQueue': '按算法类别（`isCollnet`/`isNvls`）重排好的常规集合通信任务队列（[[ncclIntruQueue]]，节点为 [[ncclTaskColl]]），供 `scheduleCollTasksToPlan()` 逐个装入计划。',
        'collCeTaskQueue': '已判定走 **CE（Copy Engine 零 SM）** 路径的集合通信任务队列（节点为 [[ncclTaskColl]]），在 `ncclLaunchPrepare()` 中单独生成 `isCeColl = true` 的 [[ncclKernelPlan]]。',
        'collSymTaskQueue': '已判定走 **对称内存（Symmetric Kernel）** 路径的集合通信任务队列（节点为 [[ncclTaskColl]]），由 `ncclSymmetricTaskScheduler()` 独立排班。',
        'collWorkQueue': '预处理阶段已转换好、等待编入 `plan->workQueue` 的设备工作单主机链表（节点为 [[ncclWorkList]]，内含 [[ncclDevWorkColl]] 或 [[ncclDevWorkCollReg]]）。',
        'tmpCollWorkQueue': '预处理阶段（`prepareTasksAndCollPreconnect()`）临时中转工作单的辅助队列（节点为 [[ncclWorkList]]），在分批校验与缓冲注册时暂存节点，结束时断言为空（`enqueue.cc:342`）。',
        'collCleanupQueue': '缓冲注册阶段产生的回调队列（节点为 [[ncclCommCallback]]），存放 IPC/NVLS/CollNet 解注册清理动作；任务编入 `plan` 时按 `task->nCleanupQueueElts` 搬运到 `plan->cleanupQueue`。',
        'wipPlan': '正在组装当前单张 [[ncclKernelPlan]] 时使用的 64 通道临时施工工作台（[[ncclKernelPlanner::WipPlan]]），每开始构建一张新计划前都会 `memset` 清零（`enqueue.cc:1428`）。',
        'planQueue': '本轮 Group 已经构建完毕的全部 [[ncclKernelPlan]] 队列（按发射顺序串成链表）。',
        'unlaunchedPlansHead': '指向 `planQueue` 中**第一张尚未发射**的 [[ncclKernelPlan]] 的游标指针。在 `src/group.cc:297-305` 的多轮跨通信器协调发射循环里，每发射完一张计划就把它推向 `plan->next`，直到变为 `nullptr`。',
    },
)

N[528] = dict(
    expect='ncclKernelPlanner::Peer',
    zh='规划器按对端分类的 P2P 队列',
    brief='ncclKernelPlanner.peers[r] 的元素类型，专门归拢当前 Group 中发往对端 r 和收自对端 r 的所有 P2P 任务。',
    what=(
        '点对点通信里，同一个 Group 内可能同时包含多次发往同一个对端或发往不同对端的 `ncclSend`/`ncclRecv`。'
        '[[ncclKernelPlanner.peers]] 为每个 rank `r` 准备了一个 `Peer` 槽位，把发往 `r` 的都按顺序排进 `sendQueue`，收自 `r` 的都排进 `recvQueue`，'
        '同时用 `sendSeen`/`recvSeen` 记住“之前是否已经触发过对该对端的延迟建连（preconnect）”，避免重复扫描。'
    ),
    life='作为 `comm->planner.peers[0..nRanks-1]` 在通信器初始化时一次性分配，随通信器销毁释放；`sendSeen`/`recvSeen` 跨越通信器生命周期保持，`sendQueue`/`recvQueue` 每次排班清空。',
    m={
        'sendSeen': '布尔标记（`bool`）：本通信器是否曾经对这个对端 `peer` 发起过 `ncclSend`（`enqueue.cc:2417-2419`）。首次为 `false` 时将其置 `true` 并触发 P2P 发送方向的通道预建连（`p2pSendCount`）。',
        'recvSeen': '布尔标记（`bool`）：本通信器是否曾经对这个对端 `peer` 发起过 `ncclRecv`。首次为 `false` 时置 `true` 并触发 P2P 接收方向的通道预建连。',
        'sendQueue': '发往该对端 `peer` 的待排班 [[ncclTaskP2p]] 先进先出队列（[[ncclIntruQueue]]）。',
        'recvQueue': '收自该对端 `peer` 的待排班 [[ncclTaskP2p]] 先进先出队列（[[ncclIntruQueue]]）。',
    },
)

N[529] = dict(
    expect='ncclKernelPlanner::WipPlan',
    zh='在建计划的 64 通道工作台',
    brief='ncclKernelPlanner 组装当前单张 ncclKernelPlan 时的临时工作台（Work-In-Progress Plan），为每条通道维护独立的批次与代理队列。',
    what=(
        '一张 [[ncclKernelPlan]] 会把多个任务拆散塞到最多 `MAXCHANNELS`（64）条并行通道里执行。'
        '在把它们最终压扁成紧贴在 [[ncclDevKernelArgs]] 后面的连续 [[ncclDevWorkBatch]] 数组之前，必须先按通道号分头收集各自的 batch 和 ProxyOp。\n\n'
        '`WipPlan` 就是这块“装盘前的 64 格分拣盘”：每建一张新计划前清零，排班过程中往 `channels[c]` 里塞任务，最后由 `finishPlan()`（`src/enqueue.cc:182`）把 64 格的内容按 `nextJump` 链式压进 `plan->kernelArgs` 和 `plan->proxyOpQueue`。'
    ),
    life='内嵌在 [[ncclKernelPlanner.wipPlan]] 中；每次 `ncclLaunchPrepare()` 循环构建新 [[ncclKernelPlan]] 前清零复用。',
    m={
        'channels': '长度为 `MAXCHANNELS`（64）的 [[WipPlan::Channel]] 数组，下标 `c` 对应第 `c` 条通信通道在当前在建计划中的批次队列与 ProxyOp 队列。',
    },
)

N[530] = dict(
    expect='WipPlan::Channel',
    zh='在建计划单通道暂存槽',
    brief='ncclKernelPlanner::WipPlan.channels[c] 的元素类型，追踪第 c 条通道当前正在合批的 wipBatch、已建批次链与 ProxyOp 队列。',
    what=(
        'GPU 端每个线程块（对应一条通道 `c`）是按 [[ncclDevWorkBatch]] 为单位成批消费工作的：相同 `workType` 和 `funcId`、且在 Work 缓冲区里距离不超过 16 槽位（`offsetBitset` 16 bit）的多个工作单，可以合并到**同一个** `ncclDevWorkBatch` 里，极大减少 GPU kernel 切换开销！\n\n'
        '`WipPlan::Channel` 负责在 Host 侧跟踪第 `c` 条通道的合批规则（`addWorkBatchToPlan()`，`src/enqueue.cc:113-179`）：'
        '记录当前尾部 batch 已经累计了多少字节工作单、装了几个 P2P 轮次（防止同轮 P2P 冲突），装不下或类型不兼容时就自动新开一个 [[ncclWorkBatchList]] 节点。'
    ),
    life='内嵌在 [[ncclKernelPlanner::WipPlan.channels]] 中，每构建完一张计划由 `finishPlan()` 消费清空。',
    m={
        'wipBatch': '匿名子结构体：记录当前挂在 `workBatchQueue` 队尾、尚未封口的那个 `ncclDevWorkBatch` 的实时合并统计信息。',
        'wipBatch.workBytes': '当前尾部 batch 所引用的所有设备工作单字节总和（`int`）。每次准备合并新工作单前检查加上 `workSize` 是否会超过上限 `NCCL_MAX_DEV_WORK_BATCH_BYTES`（`enqueue.cc:129`），超过就必须另起新 batch。',
        'wipBatch.nP2ps': '当前尾部 batch 里已经装入的 P2P 工作单个数（`int`）。达到上限 `NCCL_MAX_DEV_WORK_P2P_PER_BATCH` 时强制新开 batch（`enqueue.cc:132`）。',
        'wipBatch.p2pRounds': '长度为 `NCCL_MAX_DEV_WORK_P2P_PER_BATCH` 的 `int` 数组，记录当前尾部 batch 中已包含的 P2P 调度轮次编号（`p2pRound`）。`enqueue.cc:135-138` 借它保证同一 batch 内不出现重复轮次或跨批轮次冲突，防止 P2P 死锁。',
        'nWorkBatchesP2p': '本通道在当前计划里累计创建的 P2P 类型 batch 个数（`int`），用于为 P2P 的 ProxyOp 生成唯一且与 GPU 对齐的 `opCount`（`enqueue.cc:1015`）。',
        'workBatchQueue': '本通道已生成的 [[ncclWorkBatchList]] 队列（[[ncclIntruQueue]]）。`finishPlan()` 会按通道收集所有 batch 并紧贴 [[ncclDevKernelArgs]] 顺序铺平。',
        'proxyOpQueue': '本通道在当前计划中需要后台 Proxy 线程协同执行的 [[ncclProxyOp]] 队列（按 `enqNext` 串连）。`finishPlan()` 会把各通道的 ProxyOp 汇总进 `plan->proxyOpQueue`。',
    },
)

N[523] = dict(
    expect='ncclKernelPlan',
    zh='单次内核发射执行计划',
    key=True,
    brief='排班产出的最终“可执行航班计划单”：封装单次 CUDA kernel（或 CE 批量拷贝）发射所需的函数指针、参数包、工作队列、ProxyOp 与异步回收回调。',
    what=(
        '如果说 [[ncclTaskColl]] / [[ncclTaskP2p]] 是用户提交的“零散订单”，那么 `ncclKernelPlan` 就是调度器打包好的**“一整车发往 GPU 的装车单”**——**1 张 `ncclKernelPlan` 对应 1 次 `cudaLaunchKernelEx`（或 1 次 CE 集合拷贝）发射**！\n\n'
        '当一个 Group 里任务不多时，几十个小 AllReduce 或 P2P 会被完美合并进**同一张** `ncclKernelPlan`，只需发一次 GPU kernel；如果任务太大超过 [[ncclKernelPlanBudget]] 预算，或者混合了普通集合、对称集合、CE 集合，`ncclLaunchPrepare()` 就会自动切出多张 `ncclKernelPlan` 排进 `planner->planQueue` 依次发射。\n\n'
        '它还有一个极为精妙的生命周期设计：它的**第一个成员就是 `struct ncclCommCallback reclaimer`**！'
        '这意味着 `ncclKernelPlan` 指针可以直接强转成回调对象挂进 `comm->callbackQueue`（非 Graph 模式）或 CUDA Graph 的用户对象销毁回调（Graph 模式），等到 GPU 彻底执行完毕或 CUDA Graph 被销毁时，自动调用 `reclaimPlan()` 释放持久显存、解注册临时缓冲、停止 Profiler 事件并把自己归还回 `comm->memPool_ncclKernelPlan`！'
    ),
    life='在 `ncclLaunchPrepare()`（`src/enqueue.cc:1430`）中从 `comm->memPool_ncclKernelPlan` 分配；经 `finishPlan()` 封口、`uploadWork()` 上传工作单、`launchKernel()` 发射到 GPU；最终由 `reclaimPlan()`（`src/enqueue.cc:1330`）统一清理并归还对象池。',
    analogy='就像一份发给机长（GPU）和地勤（Proxy 线程）的“完整飞行计划书”：封面写着机型（`kernelFn`）、起飞跑道位（`channelMask`）、机组人数（`threadPerBlock`），里面夹着装货清单（`workQueue`）和地勤接应表（`proxyOpQueue`），页眉还自带一张“落地自动归档销毁回执（`reclaimer`）”。',
    sections={
        'reclaimer': '① 计划身份与自回收回调头',
        'persistent': '② 执行引擎模式、核函数符号与参数包',
        'collOpCount': '③ 工作单队列、ProxyOp 与持久缓冲',
        'groupApiEventHandle': '④ Profiler 性能剖析事件句柄',
    },
    m={
        'reclaimer': '自回收回调基座（[[ncclCommCallback]]，**必须位于结构体最开头**，`plan->reclaimer.fn = reclaimPlan`）。非持久化计划发射完直接入 `comm->callbackQueue` 择机回收；CUDA Graph 捕获的持久化计划则绑定到 `cudaUserObject`，等图销毁时才触发回收！',
        'comm': '指向所属通信器 [[ncclComm]] 的指针，方便异步主机流任务 `hostStreamPlanTask()` 和回收回调 `reclaimPlan()` 找回通信器上下文。',
        'next': '侵入式单向链表指针（[[ncclKernelPlan]] 指针），用于把本轮 Group 生成的多张计划串入 [[ncclKernelPlanner.planQueue]]。',
        'persistent': '是否属于 **CUDA Graph 捕获的持久化计划**（`bool`，源码注释 `aka captured in a graph`）。为 `true` 时，工作单放到独立分配的 `workBufPersistent`，且 ProxyOp 必须通过 CUDA Graph Host Node 回调在每次重放图时重新下发给 Proxy 线程。',
        'isHostCbEnq': '标记本计划是否已经通过 CUDA Host 回调节点（`cudaLaunchHostFunc` / Graph Host Node）挂进了 `hostStream` 去唤醒 Proxy 线程（`bool`，`enqueue.cc:1531`）。为 `false` 时，`enqueue.cc:1667` 会直接在 CPU 侧同步调用 `hostStreamPlanTask()` 喂给 Proxy。',
        'isSymColl': '是否为**对称内存集合内核（Symmetric Collective）**计划（`bool`）。为 `true` 时跳过普通 `uploadWork()`，使用 `kernelSymArgs` 和专用对称核函数发射（`enqueue.cc:1152,1631`）。',
        'isCeColl': '是否为 **CE（Copy Engine 零 SM）** 集合通信计划（`bool`）。为 `true` 时不发射 CUDA kernel，而在 `group.cc:306` 走 `ncclLaunchCeColl()` 调用硬件拷贝引擎执行。',
        'workStorageType': '本计划所有设备工作单的存放位置策略（[[ncclDevWorkStorageType]]）：默认按 `persistent` 设为 `Persistent` 或 `Fifo`，若 `finishPlan()` 发现整个工作单能直接塞进 4 KB kernel 参数区，会自动升级为最快的 `ncclDevWorkStorageTypeArgs`（零额外显存拷贝！）。',
        'kernelSpecialized': '当前选中的 `kernelFn` 是否为“专一功能特化版 kernel”（`bool`，来自 `ncclDevKernelForFuncIsSpecialized[devFuncId]`）。若本计划只含单类操作用特化版（寄存器少、启动快），一旦混入第二类不同操作就会切换为全能通用版 `ncclDevKernel_Generic`。',
        'kernelFn': '最终要通过 CUDA 发射的 GPU kernel 函数符号指针（`void*`，如 `ncclDevKernel_AllReduce_Sum_f32_RING_LL` 或通用核函数或对称核函数；CE 计划为 `NULL`）。',
        'kernelArgs': '匿名 union 成员 1（常规集合/P2P 有效）：指向 [[ncclDevKernelArgs]] 参数头及其紧随其后的连续 `ncclDevWorkBatch` 数组（若 `workStorageType == Args`，后面还紧贴着所有 `ncclDevWork*`），分配在 `comm->memScoped` 上。',
        'kernelSymArgs': '匿名 union 成员 2（`isSymColl == true` 有效）：指向对称内存专用 kernel 参数缓冲区的堆指针（`void*`，在 `reclaimPlan()` 中 `free()`）。',
        'ceCollArgs': '匿名 union 成员 3（`isCeColl == true` 有效）：指向 CE 集合通信参数结构体 [[ncclCeCollArgs]] 的指针（分配在 `comm->memScoped` 上）。',
        'kernelArgsSize': '传给 CUDA 发射接口的 `kernelArgs` 总字节长度（`size_t`，16 字节对齐，含 `sizeof(ncclDevKernelArgs)` + `batchBytes` + 可选内联 `workBytes`）。',
        'channelMask': '64 位通道掩码（`uint64_t`）：第 `c` 位为 1 表示本计划用到了第 `c` 条通道。`popcount(channelMask)` 就是本次发射的 CUDA 网格维度 `gridDim.x`（启动的线程块总数）！',
        'hasProxyOps': '本计划中任意通道是否包含需要后台 CPU Proxy 线程处理的网络/SHM/剖析操作（`bool`）。若纯机内 NVLink P2P 无 Proxy 介入则为 `false`，发射时完全省去唤醒 Proxy 的开销！',
        'threadPerBlock': '本次 CUDA kernel 发射的每个线程块线程数 `blockDim.x`（`int`，取计划内所有任务所需 `nWarps * 32` 的最大值且不小于 `NCCL_MIN_NTHREADS`；含 P2P 时直接拉满到 `NCCL_MAX_NTHREADS`）。',
        'collOpCount': '本计划内包含的集合通信操作个数（`int`），用于累加维护全局 `comm->sharedRes->collOpCount` 并为每个集合的 ProxyOp 分配唯一编号。',
        'nWorkBatches': '本计划跨所有通道累计的 [[ncclDevWorkBatch]] 总数（`int`），决定 `kernelArgs` 中 batch 区的大小 `nWorkBatches * sizeof(ncclDevWorkBatch)`。',
        'workBytes': '本计划所有设备工作单（[[ncclDevWorkColl]] / [[ncclDevWorkCollReg]] / [[ncclDevWorkP2p]]）占用的总字节数（`size_t`），用于校验 [[ncclKernelPlanBudget]] 和在 Work FIFO 中申请槽位。',
        'workQueue': '按顺序存放本计划全部主机侧工作单节点的链表（[[ncclIntruQueue]]，节点为 [[ncclWorkList]]）。`uploadWork()` 遍历它把紧跟在每个 `ncclWorkList` 后面的设备结构体拷贝进参数区、Work FIFO 或持久显存。',
        'cleanupQueue': '本计划专属的资源清理回调队列（节点为 [[ncclCommCallback]]），装有本次任务期间临时注册的 IPC / NVLS / Net 缓冲区解注册回调，在 `reclaimPlan()` 销毁本计划时逐一执行。',
        'workBufPersistent': '仅在 `workStorageType == ncclDevWorkStorageTypePersistent`（CUDA Graph 捕获且塞不下 4 KB 参数区）时有效：指向 `cudaMalloc` 出来的持久 GPU 显存工作单缓冲区（`void*`），在 `reclaimPlan()` 中 `cudaFree()`。',
        'p2pTaskQueue': '归属本计划的所有 [[ncclTaskP2p]] 链表，保留至计划回收用于 Profiler 事件上报与对象池归还。',
        'collTaskQueue': '归属本计划的所有 [[ncclTaskColl]] 链表，保留至计划回收用于 Profiler 事件上报、释放 `NetHandles` 与对象池归还。',
        'proxyOpQueue': '归属本计划的全部 [[ncclProxyOp]] 队列（按 `enqNext` 串连）。由 `hostStreamPlanTask()` 批量提交给后台 Proxy 线程执行，并在 `reclaimPlan()` 中释放其中的 [[RingAlgorithm]] 与归还对象池。',
        'groupApiEventHandle': 'Profiler 插件的外层 Group API 事件句柄（`void*`）。',
        'kernelLaunchEventHandle': 'Profiler 插件为本次 CUDA kernel 发射事件分配的句柄（`void*`，`plugin/profiler.cc:337`）。',
        'groupEventHandle': 'Profiler 插件为本计划内 Group 级执行跨度分配的父事件句柄（`void*`，`plugin/profiler.cc:377`）。',
    },
)

N[525] = dict(
    expect='ncclTaskCollSorter',
    zh='集合任务对数桶降序排序器',
    key=True,
    brief='以 O(1) 时间把 Group 内的集合任务按消息字节大小近似降序排列的 81 桶对数排序器（自引用指针，不可 memcpy）。',
    what=(
        '在一次 `ncclGroupStart/End` 中如果用户同时提交了大大小小几十个集合通信任务，**先排大任务、再拿小任务去填满空余通道**能显著提升多通道负载均衡。\n\n'
        '为了避免通用快速排序的 `O(N log N)` 开销和动态数组分配，NCCL 在 `src/include/comm.h:299-359` 设计了这个极客味十足的**对数桶侵入式链表排序器**：\n'
        '- 把 `1 KB` 到 `1 GB`（跨度 20 个 2 的幂）按每 2 的幂细分成 4 个桶（`BitsPerPow2 = 2`），总共只要 `1 + 20 × 4 = 81` 个桶，同一桶内的最大相对误差不超过 25%（`(5/4) - 1`）。\n'
        '- 所有桶里的任务直接串成**一条**单向链表（`head` → `tail`），`bins[b]` 存的是二级指针（指向前一个非空桶尾节点的 `next` 字段，或 `&head`），因此插入只需 `O(1)` 改指针，取全部结果只需 `O(1)` 直接把 `head` 拿走并 `memset` 清零！\n'
        '- ⚠️ 注意源码特别警告：因为 `bins[b]` 可能指向结构体自己的 `&this->head`，它是**自引用结构，绝对不能用 `memcpy` 移动**。'
    ),
    life='内嵌在 [[ncclKernelPlanner.collSorter]] 中；每次集合任务入队调用 `ncclTaskCollSorterInsert()` 插入，排班开始调用 `ncclTaskCollSorterDequeueAll()` 一次性取出有序链表并清零复用。',
    analogy='就像邮局的 81 格“包裹重量分拣架”（从 1GB 巨型箱排到 1KB 小信封），每个格子里都用一根绳子顺次串着包裹——来一个新包裹直接按重量算格子号插进去，发货时从最重那头一把拎起整根绳子就行，连倒腾箱子都省了！',
    sections={
        'UnitLog2': '① 对数桶分箱静态常量（1 KB ~ 1 GB，共 81 桶）',
        'head': '② 单链表头尾与二级指针桶索引',
    },
    m={
        'UnitLog2': '静态常量 `10`：最小分桶粒度对应的 2 的幂指数，代表 `2^10 = 1 KB`（小于 1 KB 的小消息全部落入最轻的 0 号原桶，降序后排在最末尾）。',
        'UnitSize': '静态常量 `1024`（`1 左移 UnitLog2` 字节，即 1 KB）：分桶编码前的基准缩放单位。',
        'MaxLog2': '静态常量 `30`：最大分桶上限对应的 2 的幂指数，代表 `2^30 = 1 GB`（超过 1 GB 的超大消息全部归入最高桶，降序后排在最前面）。',
        'MaxSize': '静态常量 `1 GB`（`1ull 左移 MaxLog2` 字节）：输入流量做 `min(MaxSize, size)` 截断的上限值。',
        'BitsPerPow2': '静态常量 `2`：每个 2 的幂区间内部细分的尾数位数（2 bit → 4 个子桶），使得同桶内最坏乱序误差不超过 25%。',
        'BinsPerPow2': '静态常量 `4`（`1 左移 BitsPerPow2`）：每个 2 的幂区间划分出的子桶数量。',
        'BinCount': '静态常量 `81`（`1 + (30 - 10) × 4`）：排序器总桶数。`ncclTaskCollSorterInsert()` 用 `BinCount - 1 - bin` 翻转下标，使大消息排在低桶号（链表头部）。',
        'head': '整条降序 [[ncclTaskColl]] 单链表的头节点指针（最大流量任务所在处）；空时为 `nullptr`。',
        'tail': '整条单链表的尾节点指针（最小流量任务所在处），用于在更小的新桶出现时把新桶接到 `&tail->next`。',
        'binEdge': '空桶前沿下标（`int`）：满足“从 `binEdge` 到 `BinCount - 1` 的所有桶目前全为空”的最小下标。插入落入 `bin >= binEdge` 时说明它是目前最小的新桶，直接尾插无需向后扫描（`comm.h:330`）。',
        'bins': '长度为 `BinCount`（81）的二级指针数组（`struct ncclTaskColl**`）：`bins[b]` 指向第 `b` 个桶首个节点的入边指针（要么是 `&this->head`，要么是前一个非空桶尾节点的 `&prev->next`）；空桶为 `nullptr`。',
    },
)

N[518] = dict(
    expect='ncclWorkBatchList',
    zh='主机侧工作批次链表节点',
    brief='包装单个设备侧 ncclDevWorkBatch 的主机链表节点，暂存在 WipPlan::Channel.workBatchQueue 中等待封口压平。',
    what=(
        '在构建 [[ncclKernelPlan]] 的过程中，调度器还不知道每条通道最终会有几个 [[ncclDevWorkBatch]]，因此先在临时内存栈 `comm->memScoped` 上分配 `ncclWorkBatchList` 链表节点挂到 [[WipPlan::Channel.workBatchQueue]]。\n\n'
        '等所有任务都排完后，`finishPlan()`（`src/enqueue.cc:219`）再按通道遍历这些链表节点，把里面的 `batch` 连续拷贝到 `plan->kernelArgs` 末尾并填好跨通道跳跃索引 `nextJump`。'
    ),
    life='在 `addWorkBatchToPlan()`（`src/enqueue.cc:151`）中从 `comm->memScoped` 临时栈分配；在 `finishPlan()` 拷贝到 `plan->kernelArgs` 后随 `memScoped` 弹出自动批量释放。',
    m={
        'next': '指向同通道下一个批次节点的侵入式链表指针（[[ncclWorkBatchList]] 指针）。',
        'batch': '内嵌的设备侧工作批次描述符（[[ncclDevWorkBatch]]），包含 `offsetBase`、`offsetBitset`、`funcId`、`workType`、`nextJump` 等 GPU 直接读取的字段。',
    },
)

N[519] = dict(
    expect='ncclWorkList',
    zh='主机侧设备工作单链表头',
    brief='挂在 collWorkQueue / plan->workQueue 里的变长工作单节点头（16 字节对齐），紧贴在它后面的内存就是 ncclDevWorkColl / Reg / P2p 本体。',
    what=(
        '设备侧工作单有三种不同大小的结构体：[[ncclDevWorkColl]]、[[ncclDevWorkCollReg]] 和 [[ncclDevWorkP2p]]。'
        '为了把它们放进同一条主机链表 `plan->workQueue` 里统一管理和上传，`ncclWorkList` 充当了一个 **16 字节对齐的统一变长包头**：\n'
        '- 分配内存时一次性申请 `sizeof(ncclWorkList) + sizeof(具体设备工作单)`；\n'
        '- `workNode + 1`（紧跟在头部后面的 16 字节对齐地址）就是设备工作单本体（`enqueue.cc:331,336`）；\n'
        '- `uploadWork()`（`src/enqueue.cc:1200`）遍历 `plan->workQueue`，按每个节点的 `size` 把 `(void*)(workNode + 1)` 顺序紧贴拷贝到 kernel 参数区、Work FIFO 或持久显存！'
    ),
    life='在 `src/enqueue.cc:326,491,908` 中从 `comm->memScoped` 临时栈分配并写入紧随其后的工作单本体；在 `uploadWork()` 拷贝完毕后随 `memScoped` 弹出自动回收。',
    m={
        'next': '指向下一个主机侧工作单节点的链表指针（[[ncclWorkList]] 指针）。',
        'workType': '紧跟在头部后面的工作单具体种类（[[ncclDevWorkType]]：`ncclDevWorkTypeP2p`、`ncclDevWorkTypeColl` 或 `ncclDevWorkTypeCollReg`），同时写入 [[ncclDevWorkBatch.workType]] 供 GPU 解码。',
        'size': '紧跟在本节点头部后面（即 `workNode + 1` 处）那个设备工作单结构体的精确字节大小（`int`，源码注释 `Size of struct following this node`），用于 `memcpy` 拷贝和推进 `plan->workBytes`。',
    },
)

N[526] = dict(
    expect='ncclCudaStreamList',
    zh='用户 CUDA 流去重链表节点',
    brief='挂在 ncclKernelPlanner.streams 上的轻量链表节点，收集同一次 Group 中所有任务提交到的去重用户 CUDA 流。',
    what=(
        '用户在 `ncclGroupStart()` ~ `ncclGroupEnd()` 之间可以把不同的集合/P2P 操作提交到**多条不同的用户 `cudaStream_t`** 上，但 NCCL 最终会把它们合并成同一个 GPU kernel 一起发射！\n\n'
        '为了保证所有用户流的前置计算都做完后通信才开始、且通信做完后所有用户流的后续计算才继续：'
        '`ncclPlannerSetCapturingGraph()`（`src/enqueue.cc:2340`）用 `ncclCudaStreamList` 把去重后的所有用户流串成链表；'
        '发射前用 `scratchEvent` 让所有从属流汇聚到首流 `streams->stream`（`launchStream`），发射后再用事件通知所有从属流放行！'
    ),
    life='在 `ncclPlannerSetCapturingGraph()`（`src/enqueue.cc:2352`）中从 `comm->memScoped` 临时栈分配并挂入 `planner->streams`，本轮 Group 发射结束后随 `memScoped` 弹出释放。',
    m={
        'next': '指向下一条去重用户流的链表指针（[[ncclCudaStreamList]] 指针）。',
        'stream': '用户传入的 CUDA 流句柄（`cudaStream_t`）。链表头节点的 `stream` 作为本次通信的实际发射流 `launchStream`，其余节点作为同步汇聚/扇出的伴随流。',
    },
)

N[434] = dict(
    expect='ncclKernelPlanBudget',
    zh='单张计划空间预算表',
    brief='记录当前单张 ncclKernelPlan 在 4 KB kernel 参数区和外部 Work FIFO/持久缓冲中的剩余字节预算，决定何时切分出下一张计划。',
    what=(
        'CUDA 发射一次 kernel 允许直接传递的参数包上限有限（通常 `comm->workArgsBytes` ≤ 4 KB，受 [[env:NCCL_WORK_ARGS_BYTES]] 控制），'
        '而 Work FIFO 环形缓冲也不能被单个非持久化 kernel 一次性塞超过一半（否则会产生自己等自己的死锁，上限为 `comm->workFifoBytes / 2`，受 [[env:NCCL_WORK_FIFO_BYTES]] 控制）。\n\n'
        '`ncclKernelPlanBudget` 就是排班时的“装箱尺”：每次准备往当前 `plan` 里多塞一个集合或 P2P 任务前，调度器调用 `testBudget(budget, batchCount, workBytes)`（`src/enqueue.cc:276`），'
        '检查“全部塞进参数区（`batchBytes + workBytes ≤ inArgsBytes`）”或“batch 放参数区、work 放外部 FIFO/持久缓冲（`batchBytes ≤ inArgsBytes && workBytes ≤ outArgsBytes`）”两者至少满足其一；否则立刻封口当前 `plan` 并新开下一张！'
    ),
    life='`ncclLaunchPrepare()`（`src/enqueue.cc:1460`）循环内的栈上局部变量，每构建一张新 [[ncclKernelPlan]] 初始化一次，传给 `scheduleCollTasksToPlan()` 和 `scheduleP2pTasksToPlan()`。',
    m={
        'inArgsBytes': '本次 kernel 参数包内除掉头部 `sizeof(ncclDevKernelArgs)` 后，可用于存放 `ncclDevWorkBatch`（以及内联工作单）的剩余字节上限（`ssize_t`，等于 `comm->workArgsBytes - sizeof(ncclDevKernelArgs)`，`enqueue.cc:1461`）。',
        'outArgsBytes': '参数包外部可用于存放工作单的字节上限（`ssize_t`：`enqueue.cc:1463`）。若是 CUDA Graph 持久化计划（用独立 `cudaMalloc` 的 `workBufPersistent`），预算高达 `1 GB`（`1 左移 30`）；若是普通实时计划，设为 `comm->workFifoBytes / 2`（半个 Work FIFO 大小）以防环形缓冲自锁。',
    },
)

N[520] = dict(
    expect='ncclCollnetHandleList',
    zh='旧版 CollNet 注册句柄链表（历史遗留）',
    brief='定义在 comm.h 中的 CollNet 缓冲注册句柄链表节点结构体；经核实 2.28.9 源码已改由 cleanupQueue 与 ncclCommCallback 统一管理，当前无活跃引用。',
    what=(
        '`ncclCollnetHandleList` 原本用于在旧版 NCCL 中记录某次任务期间向 CollNet（SHARP）代理注册的用户缓冲句柄，以便任务完成后调用 `collnetDeregBuffer` 释放。\n\n'
        '经核实 NCCL 2.28.9 源码（`rg ncclCollnetHandleList src/`），当前版本已把 CollNet / NVLS / IPC / Net 缓冲的异步解注册回调全部统一收编到 [[ncclCommCallback]] 与 [[ncclKernelPlan.cleanupQueue]] 中，`ncclCollnetHandleList` 仅作为头文件里的历史结构保留。'
    ),
    life='仅定义于 `src/include/comm.h:183-189`，在 NCCL 2.28.9 代码中无实例化路径。',
    m={
        'next': '链表下一节点指针（[[ncclCollnetHandleList]] 指针）。',
        'collnetHandle': '向 CollNet 插件注册内存后返回的句柄（`void*`）。',
        'size': '注册的缓冲区字节长度（`size_t`）。',
        'buffer': '被注册的用户缓冲区地址（`const void*`）。',
        'proxyconn': '执行该 CollNet 注册/解注册的代理连接描述符指针（[[ncclProxyConnector]] 指针）。',
    },
)

N[501] = dict(
    expect='cudaLaunchParams',
    zh='旧版 CUDA 发射参数兼容结构',
    brief='仅在 CUDART_VERSION 小于 9000（CUDA 9.0 之前）时启用的回退定义，与 CUDA 9+ 官方 cudaLaunchParams 字段完全一致。',
    what=(
        'CUDA 9.0 引入了协作组发射接口 `cudaLaunchCooperativeKernelMultiDevice` 及其参数结构 `struct cudaLaunchParams`。'
        '为了兼容极早期的 CUDA 8.x 工具链，`src/include/comm.h:25-33` 在 `CUDART_VERSION 小于 9000` 条件下手工补齐了这份同构定义；在现代 CUDA 11/12/13 环境下该段条件编译不会生效，直接使用 CUDA Runtime 头文件自带定义。'
    ),
    life='仅在 `CUDART_VERSION 小于 9000` 的极老环境中参与编译。',
    m={
        'func': '要发射的 CUDA kernel 函数指针（`void*`）。',
        'gridDim': 'CUDA 网格三维尺寸（`dim3`，即线程块数量）。',
        'blockDim': '每个线程块的三维尺寸（`dim3`，即每块线程数）。',
        'args': '指向各个 kernel 实参指针的指针数组（`void**`）。',
        'sharedMem': '每个线程块申请的动态共享内存字节数（`size_t`）。',
        'stream': '承载本次 kernel 发射的目标 CUDA 流（`cudaStream_t`）。',
    },
)

# ==============================================================================
# 第三部分：发射辅助回调、归约编译、组任务与发射模式枚举
# ==============================================================================

N[435] = dict(
    expect='uploadWork_cleanup_t',
    zh='Work FIFO 临时主机缓冲释放回调',
    brief='内嵌 ncclCommEventCallback 的清理结构：当异步 cudaMemcpyAsync 把工作单从临时堆内存拷进 GPU Work FIFO 完成后，自动释放该主机内存。',
    what=(
        '在 `uploadWork()`（`src/enqueue.cc:1237-1250`）中，当 Work FIFO 位于 GPU 显存且不是通过主机直写（GDRCopy/零拷贝锁页内存）上传工作单时，'
        'CPU 会先 `malloc` 一块临时主机内存 `fifoBufHost` 把本计划所有工作单拼好，然后发起异步 `cudaMemcpyAsync` 拷给 GPU 显存。\n\n'
        '因为是异步拷贝，CPU 不能立刻 `free(fifoBufHost)`！于是 NCCL 在同一条流上插一个 `cudaEvent_t memcpyDone`，并构造一个 `uploadWork_cleanup_t` 挂进通信器的事件回调队列；'
        '等到后续轮询发现 `memcpyDone` 已完成时，回调 `uploadWork_cleanup_fn()`（`enqueue.cc:1141`）就会安全执行 `free(me->hostBuf)` 并销毁该事件！'
    ),
    life='在 `uploadWork()`（`src/enqueue.cc:1244`）中动态分配并挂入 `comm->eventCallbackQueue`；在 `memcpyDone` 事件触发后由 `uploadWork_cleanup_fn()` 释放 `hostBuf`、销毁事件并释放自身。',
    m={
        'base': '事件回调基座（[[ncclCommEventCallback]]，位于首位支持类型转换），记录回调函数指针 `fn = uploadWork_cleanup_fn` 和等待的完成事件 `event = memcpyDone`。',
        'hostBuf': '待异步释放的临时主机端工作单拼接缓冲区指针（`void*`，即 `fifoBufHost`，`enqueue.cc:1247`）。',
    },
)

N[437] = dict(
    expect='KernelFinishCallback',
    zh='Work FIFO 消费进度回推回调',
    brief='内嵌 ncclCommEventCallback 的回调结构：在 GPU kernel 执行完毕后，把 comm->workFifoConsumed 推进到本次发射时的游标，腾出环形 FIFO 空间。',
    what=(
        '对于非 CUDA Graph 模式的普通发射，如果工作单存放在环形缓冲区 [[ncclComm.workFifoBuf]] 里，'
        'CPU 往里写工作单时会不断前推 [[ncclComm.workFifoProduced]]，但**什么时候才敢安全覆盖旧槽位呢？只有等读过那段槽位的 GPU kernel 彻底执行完毕之后！**\n\n'
        '`ncclLaunchFinish()`（`src/enqueue.cc:1705-1713`）在每次发射完使用 Work FIFO 的 kernel 后，在流上记录一个 `cudaEvent_t` 并挂上一个 `KernelFinishCallback`，记下当时的 `workFifoProduced`；'
        '一旦事件完成，回调立刻执行 `comm->workFifoConsumed = me->workFifoConsumed`（`enqueue.cc:1684`），通知后续发射“这部分环形缓冲已安全回收，可以覆写啦”！'
    ),
    life='在 `ncclLaunchFinish()`（`src/enqueue.cc:1707`）中分配并挂入 `comm->eventCallbackQueue`；等关联 GPU kernel 的完成事件就绪后，由回调函数前推 `comm->workFifoConsumed`、销毁事件并释放自身。',
    m={
        'base': '事件回调基座（[[ncclCommEventCallback]]），包含回调函数指针与挂在发射流尾部的 kernel 完成 `cudaEvent_t`。',
        'workFifoConsumed': '本批 kernel 全部执行完毕后应写回 [[ncclComm.workFifoConsumed]] 的环形缓冲字节消费游标快照（`uint32_t`，创建时取自当时的 `comm->workFifoProduced`，`enqueue.cc:1709`）。',
    },
)

N[436] = dict(
    expect='ncclImplicitOrder',
    zh='隐式跨流发射保序模式',
    brief='对应环境变量 NCCL_LAUNCH_ORDER_IMPLICIT，控制同一 CUDA 上下文中多个通信器在无显式事件同步时如何保证核函数发射顺序一致。',
    what=(
        '当一个进程里同时用多个通信器在不同 CUDA 流上并发发起集合通信时，如果某两张 GPU 上两个通信器的 kernel 启动顺序相反（GPU 0 先跑 Comm A 再跑 Comm B，GPU 1 先跑 Comm B 再跑 Comm A），'
        '由于 NCCL 通信 kernel 会占满 SM 互等对方，就可能发生经典的**跨通信器互锁死锁**！\n\n'
        '开启 [[env:NCCL_LAUNCH_ORDER_IMPLICIT]] 后，`getImplicitOrder()`（`src/enqueue.cc:1406-1415`）结合 CUDA 驱动版本与是否正处于 CUDA Graph 捕获态，返回 `ncclImplicitOrder` 决定保序机制（利用 [[ncclCudaContext.launchOrder]] 强流或 CUDA 12.3+ 推出的 `cudaLaunchAttributeLaunchCompletionEvent` 特性）。'
    ),
    life='`src/enqueue.cc:1399` 匿名命名空间内枚举，由 `getImplicitOrder()` 在 `ncclLaunchKernelBefore_NoUncapturedCuda()` / `launchKernel()` 期间实时判定使用。',
    m={
        'ncclImplicitOrderNone': '值 `0`：**不启用隐式保序（默认）**，由用户程序自行通过 CUDA Stream / Event 保证多通信器发射顺序不产生死锁。',
        'ncclImplicitOrderSerial': '值 `1`：**全执行串行保序**（驱动版本低于 12.3，或在驱动低于 12.9 的 CUDA Graph 捕获中回退使用）。下一个 kernel 必须等前一个 kernel **彻底执行结束**后才能开始，安全性最高但牺牲了跨流并发重叠。',
        'ncclImplicitOrderLaunch': '值 `2`：**仅发射序保序（CUDA 12.3+，Graph 捕获需 12.9+）**。借助 CUDA 发射完成事件属性，只要前一个 kernel **已经成功排上 GPU 开始执行**，下一个 kernel 就可以立即跟进并发运行，既防死锁又保留最大重叠度！',
    },
)

N[438] = dict(
    expect='匿名联合体@enqueue.cc:2248',
    zh='归约标量类型双关联合体',
    brief='定义在 hostToDevRedOp() 内的局部匿名联合体，把各种数据类型的 1/nRanks 平均值系数无损按位装进 64 位 uint64_t 传给 GPU。',
    what=(
        '在 GPU 端，[[ncclDevRedOpFull.scalarArg]] 是一个通用的 `uint64_t` 寄存器参数，用来向 `ncclDevPreMulSum` / `ncclDevSumPostDiv` 传递标量系数。\n\n'
        '当用户请求 `ncclAvg`（求平均）时，对于浮点类型（`fp8`/`fp16`/`bf16`/`fp32`/`fp64`），NCCL 会把 `Avg` 巧妙转换成 **`PreMulSum`（先乘以 `1.0 / nRanks` 再求和）**！'
        '`hostToDevRedOp()`（`src/enqueue.cc:2248-2325`）先将局部联合体的 `u64 = 0`，再往对应精度字段（如 `f16`、`bf16`、`f32`、`f64`、`f8`）写入 `1.0 / comm->nRanks`，最后统一读出 `u64` 赋值给 `opFull->scalarArg`，实现零 UB、跨所有精度的位级打包！'
    ),
    life='`hostToDevRedOp()`（`src/enqueue.cc:2248`）栈上局部匿名联合体，每次将 Host [[ncclRedOp_t]] 转换为 [[ncclDevRedOpFull]] 时创建并在函数返回时销毁。',
    m={
        'i8': '8 位有符号整数视图（`int8_t`），与 `u64` 共享低 8 位内存。',
        'u8': '8 位无符号整数视图（`uint8_t`）。',
        'i32': '32 位有符号整数视图（`int32_t`）。',
        'u32': '32 位无符号整数视图（`uint32_t`）。',
        'i64': '64 位有符号整数视图（`int64_t`）。',
        'u64': '64 位无符号整数视图（`uint64_t`）：初始化时清零整块 8 字节内存；整数 `ncclAvg` 时写入 `comm->nRanks 左移 1 | datatype_signed` 供 `ncclDevSumPostDiv` 做后除法；函数末尾统一通过 `opFull->scalarArg = u64` 导出全部位模式。',
        'f16': 'IEEE 半精度浮点视图（`__half`）：`ncclFloat16` 求平均时存入 `__float2half(1.0 / comm->nRanks)`。',
        'f32': '单精度浮点视图（`float`）：`ncclFloat32` 求平均时存入 `float(1.0 / comm->nRanks)`。',
        'f64': '双精度浮点视图（`double`）：`ncclFloat64` 求平均时存入 `1.0 / comm->nRanks`。',
        'bf16': 'BFloat16 视图（`__nv_bfloat16`，需编译环境支持 BF16）：`ncclBfloat16` 求平均时存入 `__float2bfloat16(1.0 / comm->nRanks)`。',
        'f8': '8 位浮点存储视图（`__nv_fp8_storage_t`，需支持 FP8）：`ncclFloat8e4m3` / `ncclFloat8e5m2` 求平均时存入饱和转换后的 FP8 `1.0 / comm->nRanks`。',
        'ptr': '通用指针视图（`void*`），与 `u64` 共用 64 位宽度，方便将设备端标量指针按位打包（当标量位于显存时使用）。',
    },
)

N[532] = dict(
    expect='ncclGroupTaskType',
    zh='Group 批处理任务分类枚举',
    brief='区分 ncclGroupStart/End 期间挂入线程局部组链表的两类作业：普通集合/P2P 通信 vs 对称内存与 CE 注册任务。',
    what=(
        '在 NCCL 2.28 中，一个 `ncclGroupStart()` ~ `ncclGroupEnd()` 批处理块里，用户不仅能提交集合/P2P 通信，还可以提交**对称窗口注册（`ncclCommWindowRegister`）**或触发**首次 CE 集合引擎初始化（[[ncclCeInitTask]]）**。\n\n'
        '为了保证“先全部完成窗口/CE 注册，再发射依赖这些窗口的集合通信”，`src/group.cc:22` 按 `ncclGroupTaskType` 维护了两条独立的线程局部通信器链表 `ncclGroupCommHead[ncclGroupTaskTypeNum]`（以及 [[ncclComm.groupNext]]），在 `ncclGroupEnd()` 里先冲刷完 `SymRegister` 队列，再统一调度发射 `Collective` 队列！'
    ),
    life='定义于 `src/include/comm.h:433`，作为数组下标贯穿 `src/group.cc`、`src/enqueue.cc` 与 `src/dev_runtime.cc`。',
    m={
        'ncclGroupTaskTypeCollective': '值 `0`：常规集合通信与点对点通信任务类（对应 `ncclGroupCommHead[0]`），在 `ncclGroupEnd()` 的第二阶段统一执行预建连、排班（`ncclLaunchPrepare`）与发射（`doLaunches`）。',
        'ncclGroupTaskTypeSymRegister': '值 `1`：对称内存窗口注册（`src/dev_runtime.cc:915,994`）以及 CE 集合引擎延迟初始化（`src/enqueue.cc:2511`）任务类（对应 `ncclGroupCommHead[1]`），在 `ncclGroupEnd()` 的第一阶段优先完成！',
        'ncclGroupTaskTypeNum': '值 `2`：哨兵枚举值，表示组任务分类总数，用于声明 `ncclGroupCommHead[ncclGroupTaskTypeNum]` 与 `comm->groupNext[ncclGroupTaskTypeNum]` 数组长度。',
    },
)

N[535] = dict(
    expect='ncclLaunchMode',
    zh='内核发射同步模式枚举',
    brief='对应环境变量 NCCL_LAUNCH_MODE，决定单进程管理多张 GPU（Group 模式）时各卡发射 kernel 前是否需要做主机线程栅栏对齐。',
    what=(
        '由 `src/init.cc:1362` 读取 [[env:NCCL_LAUNCH_MODE]] 初始化到全局变量 `ncclParamLaunchMode`，供 `src/group.cc:263` 在 `doLaunches()` 中决定是否启用 `useBarrier`。\n\n'
        '在单进程多卡（例如一个进程里用 Group 同时驱动 8 张 GPU）场景中，控制发射方式直接影响是否存在 CUDA 驱动锁竞争以及多卡是否同时启动。'
    ),
    life='定义于 `src/include/comm.h:680`，全局静态变量 `ncclParamLaunchMode` 在首次通信器初始化时赋值并全程只读。',
    m={
        'ncclLaunchModeInvalid': '值 `0`：尚未解析环境变量时的初始无效状态（`init.cc:1371` 用它确保环境变量生效日志只打印一次）。',
        'ncclLaunchModeParallel': '值 `1`：**并行发射模式（默认，`NCCL_LAUNCH_MODE=PARALLEL`）**。各卡/各线程独立向各自 CUDA 流异步提交 kernel，不加主机级栅栏同步，吞吐最高、发射延迟最低。',
        'ncclLaunchModeGroup': '值 `2`：**组同步发射模式（`NCCL_LAUNCH_MODE=GROUP`）**。在 `group.cc:263` 开启 `useBarrier = true`，强制同组通信器在发射前后做同步协调（主要在配合旧版协作发射或特定防死锁调试场景下使用）。',
    },
)

# ==============================================================================
# 第四部分：零 SM 拷贝引擎集合通信（CE Collective：ce_coll.h）
# ==============================================================================

N[487] = dict(
    expect='ncclCeColl',
    zh='CE 零 SM 集合通信状态区',
    key=True,
    brief='内嵌在 ncclComm.ceColl 中的拷贝引擎集合通信（CE Collective）状态：保存对称同步窗口、Ready/Complete 乒乓指针与批内同步阈值。',
    what=(
        '传统的 NCCL 集合通信要占用 GPU 上的 SM（流多处理器）跑通信 kernel，在计算与通信重叠训练时会抢占矩阵乘法的算力。'
        '从 NCCL 2.28 + CUDA Driver ≥ 12.5 开始，对于纯数据搬运类集合通信（**`AllGather`、`AlltoAll`、`Scatter`、`Gather`**，不需要归约计算），'
        'NCCL 支持全新的 **CE Collective（Copy Engine 集合通信）**——完全不启动任何 SM 计算核函数，直接用 GPU 硬件 DMA 拷贝引擎（Copy Engine）+ 驱动级流内存操作（`cuStreamBatchMemOp`）完成跨卡同步与搬运，实现 **0% SM 占用**！\n\n'
        '`ncclCeColl` 就是这套机制在通信器里的状态中枢：它在 [[ncclDevrWindow]] 对称显存窗口里划出两段长度均为 `nRanks × 4B` 的同步标志区（`Ready` 与 `Complete`），每次通信通过 `useCompletePtr` 交替乒乓使用，防止前后两次集合通信的同步信号相互踩踏。'
    ),
    life='内嵌在 [[ncclComm.ceColl]] 中；首次用到 CE 集合通信时由 `ncclCeInit()`（`src/ce_coll.cc:23`）延迟分配对称同步窗口并初始化全部字段；通信器销毁时由 `ncclCeFinalize()`（`ce_coll.cc:56`）解注册窗口并释放显存。',
    analogy='就像在仓库里专门装了一套“全自动传送带 + 红绿灯感应器”：不用派工人（GPU SM）去扛箱子，每次搬货前两套红绿灯（Ready/Complete 乒乓区）轮流亮灯放行，传送带（Copy Engine）自动把货精准投递到各卡显存。',
    m={
        'baseUCSymReadyPtr': '本卡对称同步窗口中 **Ready（第一套）同步标志数组** 的设备显存基址（`uint8_t*`，每 rank 占一个 `uint32_t`，共 `nRanks` 项，`ce_coll.cc:42`）。拷贝引擎通过单播（UC）或 NVLS 多播（MC）往这里写序号，确认所有卡都已就绪后再开始搬运。',
        'baseUCSymComplPtr': '本卡对称同步窗口中 **Complete（第二套）同步标志数组** 的设备显存基址（`uint8_t*`，紧接在 Ready 数组 16 字节对齐之后，`ce_coll.cc:43`）。与 `baseUCSymReadyPtr` 组成双缓冲乒乓同步槽。',
        'baseUCSymReadyOffset': '`baseUCSymReadyPtr` 相对于同步窗口 `ceSyncWin->userPtr` 的字节偏移（`size_t`，固定为 `0`），用于查算其他 rank 对应标志区的对称地址。',
        'baseUCSymComplOffset': '`baseUCSymComplPtr` 相对于 `ceSyncWin->userPtr` 的字节偏移（`size_t`，等于 `alignUp(nRanks * sizeof(uint32_t), 16)`，`ce_coll.cc:41`）。',
        'ceSeqNum': '单调递增的 CE 集合通信全局序列号（`uint32_t`，初始 `0`）。每次非图捕获同步时递增并作为写入/等待的目标信号值，确保本轮只响应本轮的同步信号。',
        'useCompletePtr': '乒乓切换开关（`bool`，初始 `false`）。每完成一次 CE 同步就取反（`ce_coll.cc:228`）：`false` 用 Ready 槽、`true` 用 Complete 槽，避免快卡提前进入下一轮覆写慢卡还没读完的信号。',
        'intraBatchSyncFreq': '大消息批量拷贝时的**批内中间同步频率**（`uint32_t`，默认 `CE_COLL_INTRA_BATCH_SYNC_FREQ = 8`，`ce_coll.cc:19,46`）：每连续发起 8 次点对点拷贝就插入一次全卡批内同步，防止海量并发拷贝拥塞 NVLink。',
        'intraBatchSyncMsgThreshold': '触发批内中间同步的总消息字节阈值（`uint64_t`，默认 `512 MB`，`ce_coll.cc:21,47`）。只有当单次 CE 集合总搬运量 ≥ 512 MB 且拷贝次数大于 `intraBatchSyncFreq` 时才开启批内同步（`ce_coll.cc:409,464`）。',
        'ceSyncWin': '承载 Ready/Complete 同步标志数组的对称内存窗口描述符指针（[[ncclDevrWindow]] 指针，带 `NCCL_WIN_COLL_SYMMETRIC` 标志，`ce_coll.cc:35-38`），通过 `ncclDevrGetLsaRankPtr()` / `ncclDevrGetLsaTeamPtrMC()` 换算各对端及多播同步地址。',
    },
)

N[488] = dict(
    expect='ncclCeInitTask',
    zh='CE 引擎延迟初始化任务项',
    brief='挂在 ncclComm.ceInitTaskQueue 里的轻量任务节点，用于在首次触发 CE 集合通信时，在 Group 第一阶段延迟执行 ncclCeInit()。',
    what=(
        '由于 `ncclCeInit()` 需要向所有卡集体分配并注册一块对称同步窗口 [[ncclCeColl.ceSyncWin]]，不能在通信器刚创建时无条件浪费显存，也不能在单个 API 里打断 Group 批处理。\n\n'
        '因此当 `taskAppend()`（`src/enqueue.cc:2507-2511`）第一次发现某次集合操作满足 CE 条件且 `comm->ceColl` 尚未初始化时，'
        '会动态分配一个 `ncclCeInitTask` 入队到 `comm->ceInitTaskQueue` 并把 `comm` 加入 `ncclGroupTaskTypeSymRegister` 组队列；等到 `ncclGroupEnd()` 第一阶段（`src/group.cc:248`）统一执行完 `ncclCeInit(task->comm)` 后，第二阶段就能立刻流畅跑 CE 拷贝！'
    ),
    life='在 `src/enqueue.cc:2507` 首次触发 CE 路径时分配并入 `comm->ceInitTaskQueue`；在 `src/group.cc:248` 出队执行 `ncclCeInit()` 并释放（若未及执行，则在 `ncclCeFinalize()` 清理）。',
    m={
        'next': '侵入式单向链表指针（[[ncclCeInitTask]] 指针），用于挂入 [[ncclComm.ceInitTaskQueue]]。',
        'comm': '指向需要执行 `ncclCeInit()` 初始化的目标通信器 [[ncclComm]] 指针。',
    },
)

N[489] = dict(
    expect='ncclCeCollArgs',
    zh='CE 集合通信发射参数包',
    brief='挂在 ncclKernelPlan.ceCollArgs 上的 16 字节对齐参数包，保存单次 CE（Copy Engine）集合通信操作所需的类型、规模、显存地址与对称窗口。',
    what=(
        '当一条集合任务被判定走 CE（零 SM 拷贝引擎）路线时，`ncclLaunchPrepare()`（`src/enqueue.cc:1438-1454`）会为它建一张 `plan->isCeColl = true` 的 [[ncclKernelPlan]]，'
        '并在临时内存栈 `comm->memScoped` 上填好 `ncclCeCollArgs`。\n\n'
        '随后在 `ncclLaunchCeColl()`（`src/ce_coll.cc:591`）中，根据 `args->func` 分派给 `ncclCeAllGather()`、`ncclCeAlltoAll()`、`ncclCeScatter()` 或 `ncclCeGather()`，'
        '通过 `sendWin`/`recvWin` 查出每个目标 rank 对应显存段的直接映射指针，再交给硬件拷贝引擎执行。'
    ),
    life='在 `ncclLaunchPrepare()`（`src/enqueue.cc:1441`）中从 `comm->memScoped` 分配并挂到 `plan->ceCollArgs`，在 `ncclLaunchCeColl()` 消费完毕后随 `memScoped` 弹出释放。',
    m={
        'func': '具体执行的 CE 集合操作类型（[[ncclFunc_t]]），支持 `ncclFuncAllGather`、`ncclFuncAlltoAll`、`ncclFuncScatter`、`ncclFuncGather` 四种纯搬运操作（`ce_coll.cc:88-93`）。',
        'rootRank': '根节点 rank 编号（`int`，来自 `task->root`，仅 `Scatter` 和 `Gather` 使用，`ce_coll.cc:486,546`）。',
        'nElts': '单份分块的元素个数（`size_t`，来自 `task->count`，与 `eltSize` 相乘得到单份字节数 `chunkBytes`）。',
        'eltSize': '单个数据元素的字节大小（`size_t`，由 `ncclTypeSize(task->datatype)` 得到）。',
        'sendBuff': '本卡发送显存缓冲区起始字节指针（`uint8_t*`）。',
        'recvBuff': '本卡接收显存缓冲区起始字节指针（`uint8_t*`）。',
        'sendWin': '包含 `sendBuff` 的对称内存窗口描述符（[[ncclDevrWindow]] 指针），用于把本卡发送地址换算成对端可见的远端 LSA 指针。',
        'recvWin': '包含 `recvBuff` 的对称内存窗口描述符（[[ncclDevrWindow]] 指针），`ce_coll.cc:401,455` 靠它调用 `ncclDevrGetLsaRankPtr()` 拿到每个目标 rank 接收显存的直接写地址。',
    },
)

N[490] = dict(
    expect='ncclCeBatchOpsParams',
    zh='CE 批量拷贝指令数组包',
    brief='ce_coll.cc 用来收集一次 CE 集合通信所需的全部点对点拷贝三元组（dsts/srcs/sizes），并一次性喂给 CUDA 12.8+ cudaMemcpyBatchAsync 的参数包。',
    what=(
        '在做 8 卡甚至 72 卡（GB200 NVL72）的 CE AllGather / AlltoAll 时，本卡可能需要同时向几十个目标 rank 发起显存拷贝。'
        '如果逐个调用 `cudaMemcpyAsync`，CPU 驱动下发开销会累积；而 CUDA 12.8 引入了 **`cudaMemcpyBatchAsync`**，支持把几十条拷贝合并成**一次**驱动调用！\n\n'
        '`ncclCeBatchOpsParams` 就是给 `ncclCeLaunchBatchOps()`（`src/ce_coll.cc:274`）准备的批量拷贝清单：收集好全部 `numOps` 条 `(dst, src, size)` 及拷贝属性，在 CUDA 12.8+ 下走 `cudaMemcpyBatchAsync`，在 CUDA 12.5~12.7 下则优雅回退为循环调用 `cudaMemcpyAsync`。'
    ),
    life='在 `ncclCeAllGather()`、`ncclCeAlltoAll()`、`ncclCeScatter()`、`ncclCeGather()` 栈上定义，调用 `ncclCeInitBatchOpsParams()` 分配各数组、执行拷贝，并在函数出口调用 `ncclCeFreeBatchOpsParams()` 释放。',
    m={
        'dsts': '长度为 `nRanks` 的目标显存指针数组（`void**`），`dsts[i]` 是第 `i` 条拷贝的目标地址（通常是某个目标 rank 映射后的对称接收显存地址）。',
        'srcs': '长度为 `nRanks` 的源显存指针数组（`void**`），`srcs[i]` 是第 `i` 条拷贝的源地址。',
        'sizes': '长度为 `nRanks` 的字节长度数组（`size_t*`），`sizes[i]` 是第 `i` 条拷贝要搬运的字节数。',
        'numOps': '本次批量拷贝清单中实际填入的有效拷贝操作条数（`size_t`）。',
        'intraBatchSync': '是否在这批拷贝中每隔 `comm->ceColl.intraBatchSyncFreq` 条插入一次批内全卡同步（`bool`，大消息 ≥ 512 MB 且拷贝条数足够多时为 `true`，`ce_coll.cc:409,464`）。',
        'attrs': '（仅 `CUDART_VERSION >= 12080`）CUDA 批量拷贝属性数组（`cudaMemcpyAttributes*`），用于指定拷贝的访问源位置、提示或流语义。',
        'attrIdxs': '（仅 `CUDART_VERSION >= 12080`）属性生效起始下标数组（`size_t*`），指明 `attrs[k]` 从第几条拷贝操作开始生效（`ce_coll.cc:312` 默认 `attrIdxs[0] = 0` 即覆盖全部拷贝）。',
        'numAttrs': '（仅 `CUDART_VERSION >= 12080`）`attrs` 数组中有效属性项的个数（`size_t`，`ce_coll.cc:313` 设为 `1`）。',
    },
)

# ==============================================================================
# 第五部分：CUDA Graph 捕获与强保序流（strongstream.h / strongstream.cc）
# ==============================================================================

N[1059] = dict(
    expect='ncclCudaGraph',
    zh='CUDA Graph 捕获身份句柄',
    key=True,
    brief='封装某条用户 CUDA 流当前的 CUDA Graph 捕获状态（源流、图对象与全局唯一图 ID），统一屏蔽旧版 CUDA 差异。',
    what=(
        'PyTorch 等深度学习框架为了消除 CPU 发射延迟，常常用 **CUDA Graph** 把一整轮前向+反向+NCCL 通信录制成一张计算图，之后每次迭代直接“一键重放”。\n\n'
        '在 CUDA Graph 录制（Capture）期间，NCCL 不能直接做立即执行的 Host 同步或释放资源，必须知道“当前用户流是不是正在录制？如果是，录到哪张图里了？”。'
        '`ncclCudaGraph`（`src/include/strongstream.h:28`）把 `cudaStreamGetCaptureInfo` 查到的 `(origin, graph, graphId)` 打包在一起：'
        '未捕获时 `graphId == ULLONG_MAX`（`ncclCudaGraphValid()` 返回 `false`）；正在捕获时靠 `graphId` 快速比对同一 Group 内多条用户流是否归属同一张图！'
    ),
    life='作为值类型内嵌在 [[ncclKernelPlanner.capturingGraph]] 中，由 `ncclCudaGetCapturingGraph()`（`src/misc/strongstream.cc:82`）在任务入队时查询填充，并在 `ncclStrongStreamAcquire()` / `Release()` 期间按值传递。',
    m={
        'origin': '最初被检测出处于捕获状态的那条用户 `cudaStream_t`（`strongstream.cc:106`；未捕获时为 `nullptr`）。当强流需要把内部捕获流接入当前图时，就通过 `origin` 上的事件建立图内边连接！',
        'graph': '正在录制的底层 CUDA Graph 句柄（`cudaGraph_t`，由 `cudaStreamGetCaptureInfo_v2/v3` 取得；未捕获时为 `nullptr`）。用于挂载 `cudaGraphAddHostNode` 唤醒 Proxy 线程或挂载图销毁回收对象。',
        'graphId': 'CUDA 驱动分配的全局唯一图捕获 ID（`unsigned long long`；**未捕获时约定为哨兵值 `ULLONG_MAX`**，`strongstream.h:48`）。`ncclCudaGraphSame(a, b)` 直接比较 `a.graphId == b.graphId` 判定两流是否同图。',
    },
)

N[1060] = dict(
    expect='ncclStrongStream',
    zh='兼容图捕获的强保序流',
    key=True,
    brief='NCCL 内部使用的“增强版 CUDA 流”：同时管理实时非捕获流与多张 CUDA Graph 捕获流，靠 serialEvent 保证图与非图混用时的严格先后序。',
    what=(
        'NCCL 内部有三条关键的隐藏流：设备任务流 [[ncclSharedResources.deviceStream]]、主机代理回调流 [[ncclSharedResources.hostStream]]，以及同上下文发射保序流 [[ncclCudaContext.launchOrder]]。\n\n'
        '普通的 `cudaStream_t` 有一个致命痛点：**同一条流不可能同时既在跑实时发射，又正在被两张不同的 CUDA Graph 录制！**\n'
        '`ncclStrongStream` 完美解决了这个问题：\n'
        '1. **普通实时发射**：走 `liveStream`；\n'
        '2. **CUDA Graph 录制**：在链表 `captureHead` 里按 `graphId` 为每张正在录制的图动态配一条专属的 `captureStream`（[[ncclStrongStreamCapture]]），用完并结束录制后自动清理复用；\n'
        '3. **图与实时混用保序（[[env:NCCL_GRAPH_MIXING_SUPPORT]]）**：只要这条强流曾经参与过图录制（`everCaptured == true`），之后无论是实时流还是图内节点，在 `Acquire` 时先 `WaitEvent(serialEvent)`、在 `Release` 时再 `RecordEvent(serialEvent)`，用同一把外部事件锁住所有并发重放与实时执行不打架！'
    ),
    life='由 `ncclStrongStreamConstruct()`（`src/misc/strongstream.cc:129`）构造（内嵌在 [[ncclSharedResources]] 和 [[ncclCudaContext]] 中）；每次发射前后配对调用 `ncclStrongStreamAcquire()` 与 `ncclStrongStreamRelease()`；通信器或上下文销毁时由 `ncclStrongStreamDestruct()` 销毁所有流、事件与捕获节点。',
    analogy='就像一条智能单行隧道：平时普通车直接走主车道（`liveStream`）；如果同时有几支剧组要拍延时摄影（多张 CUDA Graph 录制），隧道给每个剧组开一条虚拟影棚车道（`captureStream`），并用入口/出口联动道闸（`serialEvent`）保证将来实车和影片回放绝不会撞车。',
    m={
        'liveStream': '供**非 CUDA Graph 捕获**的普通实时操作使用的非阻塞 CUDA 流（`cudaStream_t`，创建时带 `cudaStreamNonBlocking` 标志，`strongstream.cc:131`）。',
        'liveAcquiredBy': '当前持有 `liveStream` 的主机线程标识指针（`void*`，来自 `localThreadId()`，`strongstream.cc:172,282`）。若开启 [[env:NCCL_LAUNCH_RACE_FATAL]] 且检测到并发多线程竞态占用同一强流，立刻报错拦截。',
        'everCaptured': '历史标志（`bool`，初始 `false`，原子读写）：记录这条强流**是否曾经参与过任何一次 CUDA Graph 捕获**。如果从未被捕获过，实时路径完全跳过 `serialEvent` 同步以获得零开销极速性能！',
        'lock': 'POSIX 互斥锁（`pthread_mutex_t`），当 `Acquire(..., concurrent=true)` 允许多个线程同时操作同一强流的 `captureHead` 链表（例如跨通信器共享的 `launchOrder`）时提供线程安全保护（`strongstream.cc:181`）。',
        'captureHead': '指向当前已分配的 [[ncclStrongStreamCapture]] 单向链表头指针，按 `graphId` 索引每张正在录制的 CUDA Graph 对应的专属 `captureStream`。',
        'serialEvent': '禁用计时的串行同步事件（`cudaEvent_t`，`cudaEventDisableTiming`，`strongstream.cc:136`）。当同时存在实时发射与图重放（`NCCL_GRAPH_MIXING_SUPPORT` 开启且 `everCaptured` 为真）时，`Acquire` 等待它、`Release` 记录它，把所有图内与图外工作严密串行化。',
    },
)

N[1097] = dict(
    expect='ncclStrongStreamCapture',
    zh='强流单张图捕获追踪节点',
    brief='ncclStrongStream.captureHead 链表中的内部节点，把某张正在录制的 CUDA Graph（graphId）绑定到一条专属 captureStream。',
    what=(
        '当某条用户流正在录制一张 CUDA Graph（编号 `graphId`）并请求获取 [[ncclStrongStream]] 时，'
        '`ncclStrongStreamAcquire()`（`src/misc/strongstream.cc:184-220`）会遍历 `ss->captureHead`：\n'
        '- 如果已经找到相同 `graphId` 的节点（同一个图里连续调用了多次 NCCL 通信），直接复用它的 `captureStream`；\n'
        '- 顺便回收链表中那些已经结束录制（`cudaStreamIsCapturing` 不再是 `Active`）的旧节点并销毁其旧流；\n'
        '- 如果没找到，就新建一个 `ncclStrongStreamCapture` 和一条新的非阻塞 `captureStream`，通过事件从 `graph.origin` 分叉进图，挂入链表头部！'
    ),
    life='在 `ncclStrongStreamAcquire()`（`src/misc/strongstream.cc:213`）中由 `malloc` 创建并挂入 `ss->captureHead`；待该图录制结束后的下次 `Acquire` 或 `ncclStrongStreamDestruct()` 时销毁其 `captureStream` 并 `free`。',
    m={
        'next': '链表下一节点指针（[[ncclStrongStreamCapture]] 指针），串在 [[ncclStrongStream.captureHead]] 上。',
        'graph': '所绑定的 CUDA Graph 对象句柄（`cudaGraph_t`）。',
        'graphId': '所绑定的 CUDA Graph 全局唯一捕获 ID（`unsigned long long`），作为在 `captureHead` 链表里查重匹配的键。',
        'captureStream': '专门为这张图分配的非阻塞辅助 CUDA 流（`cudaStream_t`）。强流把本图内的所有 NCCL 内部操作依次发射到这条流上，从而被 CUDA 自动录成图内严格串联的节点链。',
        'acquiredBy': '当前持有该捕获节点的主机线程标识（`void*`，`strongstream.cc:191,217,344`），用于在 [[env:NCCL_LAUNCH_RACE_FATAL]] 下检测并发竞态。',
    },
)

N[1061] = dict(
    expect='ncclCudaContext',
    zh='CUDA 上下文共享保序包装',
    brief='按 CUcontext 全局引用计数管理的包装结构体，持有同上下文内所有通信器共用的 launchOrder 强保序流。',
    what=(
        '同一块 GPU 的同一个 `CUcontext` 上可能创建了多个相互独立的 [[ncclComm]]（例如模型并行通信器 + 数据并行通信器）。'
        '当开启 [[env:NCCL_LAUNCH_ORDER_IMPLICIT]]（参见 [[ncclImplicitOrder]]）要求同一 GPU 上不同通信器的 kernel 也严格按发射先后排序以防互锁死锁时，'
        '它们必须共用**同一条**上下文级的 [[ncclStrongStream]]！\n\n'
        '`src/misc/strongstream.cc:32-72` 维护了一条受互斥锁保护的全局链表 `cxtListHead`：每个 `CUcontext` 只创建唯一一个 `ncclCudaContext`（挂载到 [[ncclComm.context]]），按通信器数量增减 `refCount`，最后一个通信器退出时自动销毁。'
    ),
    life='在通信器初始化期间通过 `ncclCudaContextTrack()`（`src/misc/strongstream.cc:35`）查找或新建并递增 `refCount`；通信器销毁时调用 `ncclCudaContextDrop()`（`strongstream.cc:59`）递减 `refCount`，归零后销毁 `launchOrder` 并释放。',
    m={
        'next': '全局 `CUcontext` 追踪链表 `cxtListHead` 的下一节点指针（[[ncclCudaContext]] 指针）。',
        'hcontext': '该节点所对应的底层 CUDA Driver 上下文句柄（`CUcontext`），用作全局链表按上下文去重查找的键（`strongstream.cc:50`）。',
        'refCount': '引用计数（`int`，新建时为 `1`，每多一个通信器挂载加 1，销毁减 1；归零时从全局链表摘除并释放，`strongstream.cc:43,51,63`）。',
        'launchOrder': '归属该 `CUcontext` 的上下文级强保序流（[[ncclStrongStream]]）。当启用隐式发射序时，该上下文内所有通信器在发射 kernel 前后都通过 `launchOrder` 建立全序依赖。',
    },
)
