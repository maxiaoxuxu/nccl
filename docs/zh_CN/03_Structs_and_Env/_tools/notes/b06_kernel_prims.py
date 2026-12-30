# -*- coding: utf-8 -*-
"""b06_kernel_prims：第 7 章（GPU 集合通信 Kernel 模板与 Primitives 搬运引擎，58 个类型、362 个成员键）。
严格对照 NCCL 2.28.9 源码（src/device/common.h、common.cu、all_gather.h、all_reduce.h、
broadcast.h、reduce.h、reduce_scatter.h、sendrecv.h、primitives.h、prims_simple.h、
prims_ll.h、prims_ll128.h、network/unpack/unpack_defs.h 等）核实编写。"""

CHAPTER_INTRO = {
    'C07': (
        '如果说第 5 章（C05）是 Host 往 GPU 递进去的“任务图纸和参数表”（[[ncclDevKernelArgs]]、[[ncclDevWorkColl]]、[[ncclDevWorkP2p]]、[[ncclDevChannel]]），'
        '那么这一章（共 58 个类型、覆盖 `src/device/` 下 13 个核心头文件）就是真正跑在 GPU 每一个 CUDA Thread Block 里的**超级施工队——集合通信 Kernel 模板与三大协议搬运引擎 `Primitives`**！\n\n'
        '初学者第一次打开 `src/device/` 往往会被满屏的 C++ 模板偏特化吓到，但只要按 **5 层自顶向下** 去读，整套 GPU 侧架构清晰得像乐高积木：\n\n'
        '1. **第一层：Thread Block 片上共享内存总控台（`common.h` / `common.cu`）**\n'
        '   - NCCL 为每个通道（Channel）启动一个 CUDA Thread Block，每个 Block 都在高速片上 `__shared__` 内存里放一份 **[[ncclShmemData]]**（全局名 `ncclShmem`）：开机先把第 5 章的 [[ncclDevKernelArgs]]、[[ncclKernelComm]]、[[ncclDevChannel]] 和当前批次的 [[ncclDevWorkColl]] / [[ncclDevWorkP2p]] 从显存拷到共享内存里，避免几百个线程反复去读慢速全局显存！\n'
        '   - 当一个 Block 内不同 Warp 组并行跑不同方向（如 Tree 上行/下行、NVLS 收/发）时，每组独享一个 **[[ncclShmemGroup]]** 保存各自的连接、用户缓冲和本步收发指针。\n'
        '   - 统一入口模板 **[[RunWorkBatch]]** 负责遍历同批次里的多个 work，并分发给对应的 **[[RunWorkColl]]**（或空操作占位 **[[RunWorkNop]]**）。\n'
        '2. **第二层：六大集合与点对点算法特化（`all_gather.h` / `all_reduce.h` / `broadcast.h` / `reduce.h` / `reduce_scatter.h` / `sendrecv.h`）**\n'
        '   - 本章收录了全部 33 个 `RunWorkColl` 偏特化与 1 个 `RunWorkBatch`（SendRecv）偏特化：它们按**集合类型 × 拓扑算法（Ring / Tree / CollNetDirect / CollNetChain / NVLS / NVLS-Tree / PAT）× 通信协议（Simple / LL / LL128）**精准组合，把数据按 chunk/slice 切分，驱动硬件流水线；其中 NVLS 和 CollNet Direct 的 AllGather / ReduceScatter 通过嵌套 **`Scatterer`** 仿函数配合多轨（multi-rail）发散与汇聚，而 `sendrecv.h` 则借块内 **[[Shared]]** 位掩码在一个 Block 里把多个 Warp 并发切分给多条 Send/Recv 点对点流！\n'
        '   - **最关键的设计思想（解耦）**：算法层只管算“这一步从哪块偏移发、往哪块偏移收、要不要顺带做归约”，具体怎么写 NVLink、怎么等 `head`/`tail`、怎么编解码 LL 标志位，全都委托给下一层的 **`Primitives`**！\n'
        '3. **第三层：协议与扇入/扇出策略标签（`primitives.h`）**\n'
        '   - 用编译期策略类 **[[ProtoSimple]]**、**[[ProtoLL]]**、**[[ProtoLL128]]** 向 `Primitives` 传递协议常量和步长计算方法；\n'
        '   - 用 **[[FanSymmetric]]**（收发邻居数相等，如 Ring 的 1 进 1 出，省寄存器）和 **[[FanAsymmetric]]**（收发数不同，如 Tree / NVLS / P2P）描述扇入扇出；\n'
        '   - 用 CRTP 辅助基类 **[[PrimitivesWithoutDirect]]** 给不支持零拷贝 P2P Direct 的 LL / LL128 提供统一的 `direct*` 转发接口，让上层算法一套代码通吃三种协议！\n'
        '4. **第四层：三大协议搬运引擎 `Primitives`（`prims_simple.h` / `prims_ll.h` / `prims_ll128.h`）**\n'
        '   - **Simple 协议引擎（`prims_simple.h`，搭配 [[primsMode]]）**：大消息高带宽王者！通过 `RoleWaitRecv/Send` / `RolePostSend/Recv` 让极少数线程管同步（显式读写 [[ncclConnInfo.head]] / [[ncclConnInfo.tail]] 和 [[ncclConnFifo]]），其余全部 `nworkers` 线程全速向量化 `reduceCopy`；还支持 P2P Direct 零拷贝、NVLS `multimem` 硬件多播归约、PAT 对数树（`patReduce` / `patCopy`）以及网卡硬件解包！\n'
        '   - **LL 协议引擎（`prims_ll.h`，搭配 `DataLoader` 与内联类型双关联合体）**：小消息超低延迟王者！把 8 字节数据和 8 字节内联标志位（`flag`）捆成 16 字节 `ncclLLFifoLine`，接收线程直接自旋读数据线本身，省去单独同步访存与 `threadfence`，并定期按掩码清理防止 flag 回绕！\n'
        '   - **LL128 协议引擎（`prims_ll128.h`）**：兼顾低延迟与 NVLink 高带宽！以 128 字节（16 个 8 字节词）为一条原子线，只有最后一个 `flagThread` 写 8 字节 flag，有效载荷占比高达 **93.75%**（120/128），并通过 `loadRegsBegin/Finish` 与 `storeRegs` 处理非对齐缓冲！\n'
        '5. **第五层：网卡硬件解包卸载（`network/unpack/unpack_defs.h`）**\n'
        '   - 针对支持接收乱序散落解包（`NCCL_NET_DEVICE_UNPACK`）的高端网卡，Proxy 与网卡把每页落地信息写成 16 字节 **[[loadMeta]]** 放进全局 **[[netUnpackMeta]]**，经 **[[unpackNetDeviceHandle]]** 交给 GPU，并缓存进片上共享内存 **[[unpackShmem]]** / **[[unpackGroupShmem]]**，让 GPU 线程直接在显存里完成高速汇聚解包！\n\n'
        '**建议阅读顺序：** [[ncclShmemData]] / [[ncclShmemGroup]] → [[RunWorkBatch]] / [[RunWorkColl]] → [[ProtoSimple]] / [[ProtoLL]] / [[ProtoLL128]] / [[FanSymmetric]] / [[FanAsymmetric]] → 三大 `Primitives` 引擎（Simple → LL → LL128）→ 各集合 `RunWorkColl` 特化与 [[Shared]] → [[unpackNetDeviceHandle]] / [[loadMeta]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：GPU 块内共享内存指挥台与通用任务分发（common.h / common.cu）
# ==============================================================================

N[280] = dict(
    expect='ncclShmemGroup',
    zh='线程组片上共享内存上下文',
    key=True,
    brief='ncclShmemData.groups[] 中的单个元素，为 Block 内并发运行的不同 Warp 组保存各自独立的连接、用户缓冲与本步收发指针表。',
    what=(
        '在 NCCL GPU Kernel 里，一个 CUDA Thread Block 往往会被切成多个独立的 **Warp 组（Group）** 并行干活！'
        '比如在 Tree AllReduce 中，前一半 Warp（group 0）专管“向上规约”，后一半 Warp（group 1）专管“向下广播”；在 NVLS 或 CollNet Direct 中，不同组分别对接 NVSwitch 多播通道和跨机网络通道。\n\n'
        '为了让每个组互不干扰地在片上共享内存里快速取用连接指针和当前步的 `srcs`/`dsts` 数组，[[ncclShmemData.groups]] 开了 `NCCL_MAX_GROUPS` 个 `ncclShmemGroup` 槽位：'
        '每步开始由负责同步的少数线程（`RoleWaitRecv/Send`）把算好的连接缓冲指针填进 `srcs[]`/`dsts[]`，然后 `barrier()` 一声令下，全组几百个 worker 线程同时从共享内存里读出指针开足马力搬运与归约！'
    ),
    life='内嵌在每个 Thread Block 的片上共享内存 [[ncclShmemData.groups]] 中，在 `Primitives` 构造函数、`setDataPtrs()` 和每步 `waitPeer()` 中写入，被全组计算线程高频读取。',
    m={
        'recvConns': '长度为 `NCCL_MAX_ARITY` 的接收连接指针数组（[[ncclConnInfo]]*），缓存本组当前所有接收方向邻居的设备侧连接元数据指针。',
        'sendConns': '长度为 `NCCL_MAX_ARITY` 的发送连接指针数组（[[ncclConnInfo]]*），缓存本组当前所有发送方向邻居的设备侧连接元数据指针。',
        'userInput': '本组当前处理的用户输入显存基地址缓存（`void*`），由 `Primitives::setDataPtrs()` 写入，供所有线程统一读取避免重复计算偏移。',
        'userOutput': '本组当前处理的用户输出显存基地址缓存（`void*`），同样由 `setDataPtrs()` 写入共享内存。',
        'srcs': '长度为 `NCCL_MAX_ARITY + 1` 的本步**源数据指针数组**（`void*`）。Simple 协议中，`srcs[0]` 常放本地用户输入（若开启 `Src`），后面依次放各接收邻居本步环形缓冲槽（或 P2P Direct 对端显存）地址，直接传给 `reduceCopy()` 向量化读取！',
        'dsts': '长度为 `NCCL_MAX_ARITY + 1` 的本步**目的数据指针数组**（`void*`）。`dsts[0]` 常放本地用户输出（若开启 `Dst`），后面依次放各发送邻居本步环形缓冲槽（或 Direct 对端显存）地址，直接传给 `reduceCopy()` 写入！',
        'devicePlugin': '面向设备端网络插件卸载的匿名联合体，当前包含网卡解包卸载子结构 `unpack`。',
        'devicePlugin.unpack': '本组专属的网卡硬件解包共享内存状态（[[unpackGroupShmem]]），记录该组哪些接收邻居启用了网卡解包及其队头 `head` 与全局元数据指针 `g_meta`。',
        'dstSizes': '长度为 `NCCL_MAX_ARITY + 1` 的 32 位整型数组（`int32_t`），在 `ScatterGatherOp`（AllGather / ReduceScatter 的 NVLS 与 CollNetDirect 路径）中由 `Scatterer` 填入每个发送目标本步实际写入的字节数，随后 `postPeer()` 把它写进 [[ncclConnFifo.size]] 告知 Proxy 发多大的包！',
    },
)

N[282] = dict(
    expect='ncclShmemData',
    zh='Thread Block 片上共享内存总控台',
    key=True,
    brief='每个 NCCL GPU Thread Block 独享的 __shared__ 全局变量 ncclShmem 的结构定义，缓存通信器、通道、当前批次工作项与各线程组状态。',
    what=(
        '打开任何一份 `src/device/*.h` 源码，你出现频率最高的变量就是 **`ncclShmem`**——它正是 `extern __shared__ ncclShmemData ncclShmem;`！\n\n'
        'GPU 访问片上共享内存（Shared Memory）的延迟只有全局显存（HBM）的 **1/10 到 1/20**。'
        '因此每个 NCCL Kernel 刚启动进 `ncclKernelMain`（`src/device/common.h`）时，第一件事就是用全部线程并行把第 5 章 Host 传下来的核心只读上下文搬进 `ncclShmem`：\n'
        '1. **通信器与通道快照**：拷贝 [[ncclDevKernelArgs]]、`channelId`、[[ncclKernelComm]] 和本 Block 专属的 [[ncclDevChannel]]；\n'
        '2. **批次工作项缓存（`workStorage[1024]`）**：把当前批次 [[ncclDevWorkBatch]] 里的最多 16 个 [[ncclDevWorkColl]] 或 [[ncclDevWorkP2p]] 一次性拷进片上 1KB 区域，随后由 [[RunWorkBatch]] 极速遍历执行；\n'
        '3. **多组协作与剖析状态**：内嵌 `groups[NCCL_MAX_GROUPS]`（[[ncclShmemGroup]]）、归约算子标量参数 `redOpArgs[]`、中止标志 `aborted`、剖析计数 `workCounter` / `profilerEnabled` 以及网卡解包共享缓存 `devicePlugin.unpack`！'
    ),
    life='由 CUDA 运行时在每次启动 NCCL 集合/P2P Kernel 时按 Block 动态分配在 SM 片上共享内存中；Kernel 入口 `ncclKernelMain` 初始化，随所有批次执行完毕退出自动回收。',
    analogy='就像车间班组进场前把厚厚一摞工艺图纸（显存里的 `comm`/`channel`/`work`）全部抄到工位正前方的大白板（`ncclShmem`）上，全班几百个工人抬头一秒就能看到参数，不用每次跑回档案室翻文件！',
    sections={
        'args': '① 内核入参、通道标识与通信器/通道快照',
        'batchIx': '② 当前工作批次调度元数据与剖析器状态',
        'groups': '③ 线程组共享状态、归约参数、工作项缓存与设备插件区',
    },
    m={
        'args': '第 5 章由 Host 经内核参数传入的 [[ncclDevKernelArgs]] 副本，包含 `comm` 指针、`channelMask`、工作批次队列偏移和 Work FIFO 掩码。',
        'channelId': '当前 CUDA Thread Block 负责执行的 NCCL 通道逻辑编号（`int`，根据 `blockIdx.x` 从 `args.channelMask` 的置位比特解出）。',
        'aborted': '块内缓存的全局中止标志（`int`）。当任意线程在 `checkAbort()` 自旋 10000 次查到 `*comm.abortFlag != 0` 时写入此处，快速通知同 Block 内所有线程安全跳出死循环！',
        'comm': '按 16 字节对齐缓存的设备侧通信器结构体副本（[[ncclKernelComm]]），内含 `rank`、`nRanks`、`nNodes`、`buffSizes[3]`、`abortFlag` 等全块高频只读字段。',
        'channel': '按 16 字节对齐缓存的本 Block 专属通道拓扑副本（[[ncclDevChannel]]），内含 [[ncclRing]]、[[ncclTree]]、[[ncclDirect]]、[[ncclNvls]] 与 `peers` 指针表。',
        'batchIx': '当前正在执行的 [[ncclDevWorkBatch]] 在工作批次数组中的下标（`int`）。',
        'nextBatchIx': '下一个待加载批次的下标（`int`，当当前批次 `nextJump == 0` 表示已到末尾时停止循环）。',
        'workType': '当前批次内工作项的统一类型枚举（[[ncclDevWorkType]]：`Coll`、`CollReg` 或 `P2p`）。',
        'directMode': '当前批次是否启用直连/零拷贝模式标志（`uint8_t`）。',
        'funcId': '当前批次对应的设备函数派发表 `ncclDevFuncTable[]` 下标（`uint16_t`），Kernel 通过 `ncclDevFuncTable[ncclShmem.funcId]()` 间接跳转到具体的算法×协议×数据类型模板实例！',
        'nWorks': '当前批次打包在一起连续执行的工作项数量（`int`，普通集合批最多 16 项）。',
        'workSize': '当前批次单个工作项的字节大小（`int`，例如 `sizeof(ncclDevWorkColl)` 或 `sizeof(ncclDevWorkP2p)`），用来在 `workStorage` 里按 `w * workSize` 步进取项。',
        'workCounter': '本通道当前工作的剖析器单调递增序号（`uint64_t`），写入第 5 章 [[ncclDevProfiler]] 环形槽，与第 10 章 Proxy 侧的 `workCounter` 精准配对！',
        'profilerEnabled': '当前批次是否开启 GPU 侧性能剖析时间戳记录的布尔标志（`bool`，来自 [[env:NCCL_PROFILER_PLUGIN]] 激活掩码）。',
        'groups': '长度为 `NCCL_MAX_GROUPS` 的 [[ncclShmemGroup]] 数组，为块内最多 16 个并行 Warp 组提供各自独立的连接与收发指针表。',
        'redOpArgs': '长度为 `NCCL_MAX_NVLS_ARITY + 1` 的 64 位归约算子标量参数数组（`uint64_t`），存放 `PreMulSum` 等自定义归约所需的设备侧标量因子。',
        'workStorage': '按 16 字节对齐的 1024 字节片上原始缓冲区（`char[1024]`），用来整块拷入当前批次的全部 [[ncclDevWorkColl]] / [[ncclDevWorkP2p]] 结构体，实现零全局访存的工作项读取！',
        'devicePlugin': '按 16 字节对齐的块级设备插件匿名联合体，当前包含 `unpack` 成员。',
        'devicePlugin.unpack': '块级网卡硬件解包共享内存结构（[[unpackShmem]]），缓存解包中转 `bounce_buf` 基地址。',
    },
)

N[284] = dict(
    expect='RunWorkColl',
    zh='集合任务执行主模板',
    key=True,
    brief='定义在 common.h 中的通用集合工作项执行主模板（按 Func / T / RedOp / Algo / Proto 偏特化），所有具体集合算法核函数都特化自它。',
    what=(
        '在 `src/device/common.h:250`，NCCL 定义了集合执行主模板 `RunWorkColl`（模板参数 `Fn, T, RedOp, Algo, Proto`）：\n'
        '- 主模板本身只是一个空壳（`run()` 什么都不做），用来承接那些“不合法或未实现的算法×协议组合”（例如 Broadcast 没有 NVLS 路径）；\n'
        '- 而在 `all_gather.h`、`all_reduce.h`、`broadcast.h`、`reduce.h`、`reduce_scatter.h` 中，NCCL 为每一个合法组合都写了对应的**偏特化版本**（本章其余 33 个 `RunWorkColl` 卡片），从而在编译期实现零虚函数开销的静态多态分发！'
    ),
    life='编译期模板声明，由 [[RunWorkBatch.run]] 按当前批次的 `Fn / T / RedOp / Algo / Proto` 实例化并内联调用。',
    m={
        'run': '主模板兜底设备成员函数（`__device__ void run(int tid, int nthreads, struct ncclDevWorkColl* work)`）。主模板为空实现，各合法集合×算法×协议偏特化会重写它去真正执行单条 [[ncclDevWorkColl]]！',
    },
)

N[285] = dict(
    expect='RunWorkBatch',
    zh='集合工作批次循环执行主模板',
    key=True,
    brief='定义在 common.h 中的工作批次执行入口模板：从 ncclShmem.workStorage 依次取出本批次的 1 到多个 ncclDevWorkColl 并调度 RunWorkColl 执行。',
    what=(
        '为了减少频繁发射小 CUDA Kernel 的 Host 启动开销，第 4 章 [[ncclKernelPlanner]] 会把同算法、同协议、同类型的多个小集合任务打包进同一个批次（[[ncclDevWorkBatch]]）一并拷入 [[ncclShmemData.workStorage]]。\n\n'
        '`RunWorkBatch`（`src/device/common.h:265`）就是 `ncclDevFuncTable[]` 跳转进来的**第一站**：\n'
        '1. 遍历 `w = 0 .. ncclShmem.nWorks - 1`，取出第 `w` 个 [[ncclDevWorkColl]]；\n'
        '2. 若相邻两个 work 使用的 `nWarps` 不同，自动插入 `__syncthreads()` 确保安全切换活跃线程数；\n'
        '3. 让前 `subtn = work->nWarps * WARP_SIZE` 个线程调用对应偏特化的 `RunWorkColl().run(tid, subtn, work)` 执行！\n'
        '（注：点对点 `SendRecv` 因为要在一个 Block 里同时并发跑多条不同流，在 `sendrecv.h` 里单独偏特化了 `RunWorkBatch`！）'
    ),
    life='编译期模板结构体，由 `ncclDevFuncTable[]` 指向的入口包装函数在每个工作批次开始时实例化执行。',
    m={
        'run': '批次执行入口设备成员函数（`__device__ __forceinline__ void run()`）。循环遍历片上 `ncclShmem.workStorage` 中的全部 `ncclShmem.nWorks` 个集合工作项，按各工作项的 `nWarps` 调度 [[RunWorkColl.run]]。',
    },
)

N[279] = dict(
    expect='RunWorkNop',
    zh='空操作 Kernel 占位结构',
    brief='定义在 common.cu 中的空工作执行体，用于生成无实际集合通信动作的空核函数（例如纯测试、同步屏障或无效函数表兜底槽）。',
    what=(
        '在 `src/device/common.cu:16`，`RunWorkNop` 实现了一个什么都不做的 `run()` 方法，配合通用核函数包装器生成 `ncclDevKernel_Generic` 等基础入口或空操作路径。'
    ),
    life='编译期静态辅助结构体，在 `src/device/common.cu` 中实例化。',
    m={
        'run': '空操作设备成员函数（`__device__ void run()`），函数体为空，执行后直接返回。',
    },
)

# ==============================================================================
# 第二部分：网卡硬件解包卸载结构（src/device/network/unpack/unpack_defs.h）
# ==============================================================================

N[286] = dict(
    expect='loadMeta',
    zh='网卡硬件解包单页描述符',
    brief='16 字节对齐的联合体，描述网卡接收卸载（NetDevice Unpack）写入中转 bounce buffer 的单个内存片段：源偏移、长度与目标显存偏移。',
    what=(
        '在某些支持高级硬件接收卸载（`NCCL_NET_DEVICE_UNPACK`，如 AWS EFA / 智能 RDMA 网卡）的平台上，跨机收到的网包可能乱序散落在一段公共接收中转缓冲 `bounce_buf` 里。\n\n'
        '与其让 CPU 把碎片拼好再拷给 GPU，不如让网卡/Proxy 直接把每个到达片段的“在哪（`src_off`）、多长（`len`）、该搬到最终显存的哪（`dst_off`）”写成一条 16 字节的 `loadMeta`，'
        '让 GPU 用单条 128 位向量指令（`ld.v2.u64` 一次读完 `r64[2]`！）极速捞出来并行搬运拼装！'
    ),
    life='作为二维数组元素存放在全局 [[netUnpackMeta.mem]] 中，由网卡/Proxy 写入，由 GPU 侧 `Primitives` 的 unpack 路径（`src/device/network/unpack/unpack.h`）按 16 字节向量读取消费。',
    m={
        'r64': '长度为 2 的 64 位整型视图（`uint64_t[2]`，共 16 字节），用于 GPU 线程用单条 128 位加载指令原子/向量化地一次性读出整条 `loadMeta`，避免拆成多次小访存。',
        'src_off': '该片段在网卡接收中转缓冲区 `bounce_buf` 中的 32 位起始字节偏移（`uint32_t`）。',
        'len': '该片段的有效数据字节长度（`uint32_t`）。',
        'dst_off': '该片段应当解包落盘到最终目标显存缓冲区的 64 位字节偏移（`uint64_t`）。',
    },
)

N[288] = dict(
    expect='netUnpackMeta',
    zh='网卡解包全局元数据环形队列',
    brief='驻留在显存/映射内存中的网卡解包元数据队列，包含 16 个在途接收槽的 loadMeta 片段表与各槽实际片段数 cnt。',
    what=(
        '对应单次 `irecv()`（最大支持 `NET_UNPACK_MAX_SLICE_SIZE = 4MB`，按 4KB 页切分并留 2 倍冗余共 2048 条 [[loadMeta]]），'
        '队列深度为 `NCCL_NET_DEVICE_UNPACK_MAX_QUEUE_DEPTH = 16`（与网卡最大在途请求数对齐）。'
        'Proxy/网卡每收完一帧就把所有片段的 `loadMeta` 填进 `mem[head % 16]` 并把实际片数写入 `cnt[head % 16]`，GPU 侧随即按 `cnt` 并行把整帧解包！'
    ),
    life='由支持 `NCCL_NET_DEVICE_UNPACK` 的网络插件在建连时分配并映射到 GPU，指针通过 [[unpackNetDeviceHandle.meta]] 传递给 GPU，随连接销毁释放。',
    m={
        'mem': '二维 [[loadMeta]] 片段指令数组（`loadMeta[16][2048]`），第一维按 `head % 16` 索引在途接收槽，第二维存放该次 `irecv` 拆出的所有待解包内存页片段。',
        'cnt': '长度为 16 的 64 位计数数组（`uint64_t[16]`），`cnt[slot]` 记录该槽 `mem[slot][]` 中实际有效的 `loadMeta` 片段总数，供 GPU 确定并行解包循环边界。',
    },
)

N[289] = dict(
    expect='unpackNetDeviceHandle',
    zh='网卡解包设备侧卸载句柄',
    brief='通过第 5 章 ncclConnInfo.netDeviceHandle 透传给 GPU 的解包卸载具体句柄，持有元数据队列指针、中转缓冲基址与消费队头 head。',
    what=(
        '在第 11 章 [[recvNetResources.netDeviceHandle]] 和第 5 章 [[ncclConnInfo.netDeviceHandle]] 中，我们见到的是通用的 `ncclNetDeviceHandle_t`。'
        '当 `netDeviceType == NCCL_NET_DEVICE_UNPACK` 时，其 `handle` 指针指向的真实结构体就是这个 `unpackNetDeviceHandle`！\n'
        'GPU 侧 `prims_simple.h:490` 在加载接收连接时把它取出，把 `bounce_buf`、`meta` 和 `head` 缓存进片上共享内存 [[unpackShmem]] / [[unpackGroupShmem]]，并在退出 `Primitives` 析构时把最新 `head` 写回！'
    ),
    life='由支持解包卸载的网卡插件在 Proxy 建连阶段分配并透传给 [[ncclConnInfo.netDeviceHandle]]，GPU 核函数运行期读写 `head`，连接关闭时由网卡插件释放。',
    m={
        'meta': '指向全局/映射的解包元数据环形队列 [[netUnpackMeta]] 的指针（`struct netUnpackMeta*`），GPU 从中读取每帧的 `loadMeta` 与片段数 `cnt`。',
        'bounce_buf': '网卡硬件接收散落数据包所写入的中转缓冲区基址（`void*`），配合 `loadMeta.src_off` 算出每个片段的源地址。',
        'head': 'GPU 侧单调递增的解包消费队头游标（`uint64_t`），用来索引 `meta->mem[head % 16]`，跨多次 Kernel 调用持久化保存在此句柄中。',
    },
)

N[290] = dict(
    expect='unpackShmem',
    zh='块级网卡解包共享内存缓存',
    brief='内嵌在 ncclShmemData.devicePlugin.unpack 中的块级共享内存缓存，保存当前通道共享的解包中转缓冲 bounce_buf 基址。',
    what=(
        '为了避免 Block 内几百个线程在解包循环里反复去读全局显存里的 [[unpackNetDeviceHandle.bounce_buf]]，'
        'NCCL 在 [[ncclShmemData.devicePlugin]] 中留了这个极简结构体，只把 `bounce_buf` 基址缓存到片上共享内存中供全块零延迟读取！'
    ),
    life='内嵌在 [[ncclShmemData.devicePlugin]] 中，随线程块启动在 `ncclNetDeviceUnpackSetup()` 填充，随 Kernel 退出自动回收。',
    m={
        'bounce_buf': '缓存自 [[unpackNetDeviceHandle.bounce_buf]] 的网卡接收中转缓冲区基地址（`void*`）。',
    },
)

N[291] = dict(
    expect='unpackGroupShmem',
    zh='线程组级网卡解包共享内存状态',
    brief='内嵌在 ncclShmemGroup.devicePlugin.unpack 中的组级解包状态，记录启用解包的邻居掩码、各邻居解包队头 head 与元数据指针 g_meta。',
    what=(
        '一个线程组内最多有 `NET_UNPACK_MAX_NPEERS = 2` 个网络接收对端（如 Tree 节点或双环）。'
        '`unpackGroupShmem` 把每个网络对端在全局显存里的 [[netUnpackMeta]] 指针 `g_meta[]` 和当前队头 `head[]` 缓存进片上共享内存，并用位掩码 `unpackNetDeviceIndexMask` 标记具体哪个接收下标开启了网卡解包，实现极速分支判定！'
    ),
    life='内嵌在 [[ncclShmemGroup.devicePlugin]] 中，在 `Primitives` 初始化加载接收连接时填充，在每步解包推进 `head[]`，析构时写回全局 [[unpackNetDeviceHandle.head]]。',
    m={
        'unpackNetDeviceIndexMask': '位掩码（`int`），第 `i` 位为 `1` 表示本组第 `i` 个接收连接启用了 `NCCL_NET_DEVICE_UNPACK` 网卡硬件解包。',
        'head': '长度为 `NET_UNPACK_MAX_NPEERS`（2）的解包队头缓存数组（`uint64_t[2]`），每完成一帧解包递增 1，避免高频读写全局内存中的 `unpackNetDeviceHandle.head`。',
        'g_meta': '长度为 `NET_UNPACK_MAX_NPEERS`（2）的全局元数据队列指针数组（[[netUnpackMeta]]*[2]），缓存各网络接收对端的 `unpackNetDeviceHandle.meta`。',
    },
)

# ==============================================================================
# 第三部分：协议策略、扇入扇出策略与 CRTP 辅助基类（primitives.h）
# ==============================================================================

N[308] = dict(
    expect='ProtoSimple',
    zh='Simple 高带宽协议编译期策略类',
    key=True,
    brief='传递给 Primitives 的 Simple 协议模板参数标签，封装了每块切片数、每片步数、展开因子、NVLS 多播源/目的数及步长计算静态方法。',
    what=(
        '在 NCCL 中，为什么不用普通整数枚举 `NCCL_PROTO_SIMPLE` 而要专门定义一个模板类 `ProtoSimple` 传给 `Primitives`？\n'
        '因为 Simple 协议在不同集合算法下有不同的**编译期流水线调优参数**（如 `SlicePerChunk` 决定一块切几片发、`StepPerSlice` 决定一片占几个步槽、`Unroll` 决定循环展开度、`MultimemSrcs/Dsts` 决定是否启用 Hopper NVLS 硬件多播指令）！'
        '把它们做成模板常量，CUDA 编译器 `nvcc` 就能在编译期完全常量折叠、彻底展开内循环，压榨出极限带宽！'
    ),
    life='纯编译期空策略类型（无运行时实例数据），作为模板实参传给 `Primitives`（Simple 协议特化）和各 `runRing` / `runTree` 模板函数。',
    m={
        'Id': '编译期协议编号常量（`static constexpr int = NCCL_PROTO_SIMPLE` 即 `2`），供算法层统一识别当前协议类型。',
        'SlicePerChunk': '每个 chunk（数据块）切分成的 slice（流水线交接切片）数量（`static constexpr int`）。切片越细，流水线启动延迟越低（如 AllReduce Ring Simple 默认 `ALLREDUCE_SLICESTEPS` 与 `CHUNKSTEPS` 之比）。',
        'StepPerSlice': '每个 slice 占用的环形缓冲步槽数（`static constexpr int`），决定每次 `waitPeer` / `postPeer` 推进多少 `step`（例如 `1` 或 `2`）。',
        'Unroll': '主数据搬运/归约内循环的寄存器展开系数（`static constexpr int`，默认 `COLL_UNROLL`），直接传入 `reduceCopy` 模板提升指令级并行度（ILP）。',
        'MultimemSrcs': '启用 NVIDIA Hopper+ NVSwitch 硬件多播源读取（`multimem.ld_reduce`）的源数量（`static constexpr int`，普通路径为 `0`，NVLS 多播归约读取为 `1`）。',
        'MultimemDsts': '启用 NVIDIA Hopper+ NVSwitch 硬件多播目的写入（`multimem.st`）的目的数量（`static constexpr int`，普通路径为 `0`，NVLS 多播广播写入为 `1`）。',
        'calcBytePerStep': '静态设备函数（`__device__ static int calcBytePerStep()`）：返回 Simple 协议单个步槽的有效数据字节数，即 `ncclShmem.comm.buffSizes[NCCL_PROTO_SIMPLE] / NCCL_STEPS`。',
        'calcBytePerGrain': '静态设备函数（`__device__ static int calcBytePerGrain()`）：返回单线程最小搬运粒度字节数（Simple 协议返回 `sizeof(uint64_t)` = 8 字节，与 LL/LL128 保持接口一致）。',
        'MaxGroupWidth': '每个 Simple 协议子通道最多占用的连续 `group` 槽位宽度（`static constexpr int = 2`），因为 Simple 协议在区分 `barrier()` 与 `subBarrier()` 时可能占用相邻的 2 个硬件屏障槽（`15 - group` 与 `15 - group - 1`）！',
    },
)

N[309] = dict(
    expect='ProtoLL',
    zh='LL 低延迟协议编译期策略类',
    key=True,
    brief='传递给 Primitives 的 LL（Low-Latency）协议策略标签，提供 LL 单步有效数据容量（缓冲一半）与 8 字节线粒度计算。',
    what=(
        '**LL（Low-Latency）协议**专门为了极致压缩小消息延迟而生：它不走单独的 `tail` 写和 `__threadfence()`，而是把每 **8 字节有效数据** 和 **8 字节内联同步标志（2 个 4 字节 `flag`）** 打包成一条 16 字节的 `ncclLLFifoLine`！\n'
        '正因为每 16 字节只有一半（8 字节）存真实数据，所以 `ProtoLL::calcBytePerStep()` 明确除以 `2`！'
    ),
    life='纯编译期空策略类型，作为模板参数传给 `Primitives`（LL 协议特化）和各算法 `runRing`/`runTree` 模板。',
    m={
        'Id': '编译期协议编号常量（`static constexpr int = NCCL_PROTO_LL` 即 `0`）。',
        'calcBytePerStep': '静态设备函数：返回 LL 协议单个步槽的有效数据字节数，即 `ncclShmem.comm.buffSizes[NCCL_PROTO_LL] / NCCL_STEPS / 2`（另一半空间被内联 `flag` 占用）。',
        'calcBytePerGrain': '静态设备函数：返回 LL 单线程每次读写一条 `ncclLLFifoLine` 携带的有效数据字节数（`sizeof(uint64_t)` = 8 字节）。',
        'MaxGroupWidth': 'LL 协议每个子通道占用的 `group` 屏障宽度（`static constexpr int = 1`，只使用单个硬件屏障 `15 - group`）。',
    },
)

N[310] = dict(
    expect='ProtoLL128',
    zh='LL128 低延迟高带宽协议策略类',
    key=True,
    brief='传递给 Primitives 的 LL128 协议策略标签，以 128 字节原子线为单元（120 字节数据 + 8 字节 flag），兼顾低延迟与 NVLink 高带宽。',
    what=(
        'LL 协议虽然延迟极低，但一半带宽浪费在了 `flag` 上。'
        '在支持 128 字节原子硬件事务的 NVLink / PCIe 上，**LL128 协议**把同步单位放大到 **128 字节（16 个 `uint64_t`）**：前 15 个词（120 字节）全放数据，只有最后一个词（8 字节）放 `flag`！\n'
        '这样既保留了“接收方直接轮询数据线本身、零额外同步往返”的低延迟优势，又把有效带宽利用率从 50% 一举拉升到 **93.75%（15/16）**！'
    ),
    life='纯编译期空策略类型，作为模板参数传给 `Primitives`（LL128 协议特化）和各算法模板。',
    m={
        'Id': '编译期协议编号常量（`static constexpr int = NCCL_PROTO_LL128` 即 `1`）。',
        'calcBytePerStep': '静态设备函数：返回 LL128 单步有效数据字节数，即 `(buffSizes[NCCL_PROTO_LL128] / NCCL_STEPS) * NCCL_LL128_DATAELEMS / NCCL_LL128_LINEELEMS`（约占总缓冲的 15/16）。',
        'calcBytePerGrain': '静态设备函数：返回 LL128 单个线程每轮处理的有效数据字节粒度（由 `NCCL_LL128_SHMEM_ELEMS_PER_THREAD` 与 `DATAELEMS/LINEELEMS` 算得）。',
        'MaxGroupWidth': 'LL128 协议每个子通道占用的 `group` 屏障宽度（`static constexpr int = 1`）。',
    },
)

N[311] = dict(
    expect='FanAsymmetric',
    zh='非对称扇入/扇出连接数描述符',
    brief='Primitives 的 Fan 策略类之一，用于接收邻居数（nr）与发送邻居数（ns）可以互不相等的拓扑（如 Tree、NVLS、CollNet、P2P）。',
    what=(
        '在 Tree 算法里，一个节点可能“收 2 个子节点、发 1 个父节点”（`nr=2, ns=1`）；在 P2P 点对点发送里，只需要“收 0 个、发 1 个”（`nr=0, ns=1`）。'
        '`FanAsymmetric` 用编译期静态上限 `MaxRecv` / `MaxSend` 决定 `Primitives` 内部数组大小，并用运行期 `nr` / `ns` 记录本次实际活跃邻居数（当 `MaxRecv == 0` 时 `nrecv()` 直接在编译期折叠为常量 `0`，让编译器彻底删掉整段接收死代码！）。'
    ),
    life='作为值类型成员 `fan` 内嵌在 `Primitives` 对象栈/寄存器中，随 `Primitives` 构造初始化、析构销毁。',
    m={
        'MaxRecv': '编译期允许的最大接收邻居数量静态常量（`static constexpr int`），决定 `Primitives` 内接收数组长度。',
        'MaxSend': '编译期允许的最大发送邻居数量静态常量（`static constexpr int`），决定 `Primitives` 内发送数组长度。',
        'nr': '运行期实际有效的接收邻居数量（`int`，`0` 到 `MaxRecv`）。',
        'ns': '运行期实际有效的发送邻居数量（`int`，`0` 到 `MaxSend`）。',
        'FanAsymmetric': '构造函数（含默认构造 `FanAsymmetric() = default` 及双参设备构造 `FanAsymmetric(int nrecv, int nsend)`，用传入的实际收发邻居数初始化 `nr` 和 `ns`）。',
        'nrecv': '设备查询方法（`__device__ int nrecv() const`）：若 `MaxRecv` 为 0 直接返回编译期常量 `0`，否则返回 `nr`。',
        'nsend': '设备查询方法（`__device__ int nsend() const`）：若 `MaxSend` 为 0 直接返回编译期常量 `0`，否则返回 `ns`。',
    },
)

N[312] = dict(
    expect='FanSymmetric',
    zh='对称扇入/扇出连接数描述符',
    brief='Primitives 的 Fan 策略类之一，用于静态保证接收邻居数恒等于发送邻居数的对称拓扑（如 Ring 的 1 进 1 出），省 1 个寄存器与谓词判断。',
    what=(
        '在 Ring 算法中，每个 rank 固定从 1 个前驱收、往 1 个后继发（`nrecv == nsend == 1`）。'
        '`FanSymmetric` 把“收发数量相等”变成**编译期静态保证**，运行期只需存 1 个 `int n`——如源码注释所说，这不仅省下 1 个 32 位 GPU 寄存器，更重要的是在循环展开时能省下大量谓词（predicate）寄存器！'
    ),
    life='作为值类型成员 `fan` 内嵌在 `Primitives` 对象中，随 `Primitives` 生命周期创建销毁。',
    m={
        'MaxRecv': '编译期最大接收邻居数常量（`static constexpr int = MaxArity`）。',
        'MaxSend': '编译期最大发送邻居数常量（`static constexpr int = MaxArity`），与 `MaxRecv` 相等。',
        'n': '运行期实际收发邻居数量（`int`，收发共用同一个值，保证 `nrecv() == nsend() == n`）。',
        'FanSymmetric': '构造函数（含默认构造及双参设备构造 `FanSymmetric(int nrecv, int nsend)`，将 `n` 初始化为 `nrecv`）。',
        'nrecv': '设备查询方法（`__device__ int nrecv() const`）：直接返回 `n`。',
        'nsend': '设备查询方法（`__device__ int nsend() const`）：直接返回 `n`。',
    },
)

N[313] = dict(
    expect='PrimitivesWithoutDirect',
    zh='LL / LL128 零拷贝 Direct 接口兜底基类',
    brief='通过 CRTP 奇异递归模板被 LL 和 LL128 协议的 Primitives 继承，把上层统一的 direct* 零拷贝调用透明转发回普通缓冲收发接口。',
    what=(
        '只有 **Simple 协议** 才支持 P2P Direct（直接读写对端 GPU 的用户显存跳过中间缓冲区）；LL 和 LL128 协议因为必须在数据线上嵌入 `flag`，无法直接把带 `flag` 的格式写进用户显存！\n\n'
        '为了让 `all_reduce.h`、`all_gather.h`、`broadcast.h`、`reduce.h`、`reduce_scatter.h` 里的通用 `runRing()` 模板函数只写一套调用 `prims.directRecvCopyDirectSend(...)` 的代码就能同时实例化出 Simple、LL、LL128 三个版本，'
        'NCCL 设计了这个零开销的 CRTP 基类 `PrimitivesWithoutDirect`：LL 和 LL128 继承它后，所有 `direct*` 方法在编译期直接内联退化转发给各自的普通 `send`/`recv`/`recvCopySend`/`recvReduceCopySend`！'
    ),
    life='纯编译期 CRTP 基类（无成员变量、零内存占用），被 `Primitives` 的 `ProtoLL` 和 `ProtoLL128` 偏特化公有继承。',
    m={
        'directSend': '转发接口：忽略 `outIx`，直接调用派生类的 `send(inpIx, eltN)`。',
        'directSendFromOutput': '转发接口：直接调用派生类的 `sendFromOutput(outIx, eltN)`。',
        'directRecv': '转发接口：直接调用派生类的 `recv(outIx, eltN, false)`。',
        'directCopySend': '转发接口：直接调用派生类的 `copySend(inpIx, outIx, eltN, postOp)`。',
        'directRecvCopyDirectSend': '转发接口：直接调用派生类的 `recvCopySend(outIx, eltN, false)`。',
        'directRecvDirectSend': '空操作兜底接口（直接 `return`）：因为 LL/LL128 不会走无需本地拷贝的纯直连中转。',
        'recvReduceCopyDirectSend': '转发接口：直接调用派生类的 `recvReduceCopySend(inpIx, outIx, eltN, postOp)`。',
        'directRecvReduceDirectSend': '转发接口：直接调用派生类的 `recvReduceSend(inpIx, eltN)`。',
        'directRecvReduceCopyDirectSend': '转发接口：直接调用派生类的 `recvReduceCopySend(inpIx, outIx, eltN, postOp)`。',
    },
)

# ==============================================================================
# 第四部分：三大协议搬运引擎（prims_simple.h / prims_ll.h / prims_ll128.h）
# ==============================================================================

N[321] = dict(
    expect='primsMode',
    zh='Simple 协议原语工作模式枚举',
    brief='构造 Simple 协议 Primitives 时传入的模式标签，区分常规集合/P2P 模式与 PAT 并行聚合树的 ReduceScatter / AllGather 专属模式。',
    what=(
        '在 `src/device/prims_simple.h:10`，绝大多数算法使用 `primsModeDefault`；'
        '而 NCCL 2.28 的 **PAT（Parallel Aggregated Trees，大规模对数树 AllGather / ReduceScatter）** 因为每一步通信的邻居 `peer` 都在动态变化、无法提前固定绑定某条连接，'
        '所以通过 `primsModePatRs` 和 `primsModePatAg` 告知 `Primitives` 打开 `PatMode` 标志位并改用专属的 `patReduce()` / `patCopy()` 与统一 `patBarrier()`！'
    ),
    life='编译期枚举常量，在 `all_gather.h`、`reduce_scatter.h` 等构造 Simple `Primitives` 时作为 `mode` 参数传入。',
    m={
        'primsModeDefault': '默认常规模式（值 `0`）：用于 Ring、Tree、CollNet、NVLS、SendRecv 等全部传统路径，构造时按 `Fan` 静态绑定固定收发邻居连接。',
        'primsModePatRs': 'PAT ReduceScatter 专属模式（值 `1`）：启用 `PatMode` 标志，配合第 6 章 [[PatRSAlgorithm]] 动态按步选择上下游邻居并执行 `patReduce()`。',
        'primsModePatAg': 'PAT AllGather 专属模式（值 `2`）：启用 `PatMode` 标志，配合第 6 章 [[PatAGAlgorithm]] 动态按步选择上下游邻居并执行 `patCopy()`。',
    },
)

N[322] = dict(
    expect='Primitives<T, RedOp, Fan, Direct, ProtoSimple<SlicePerChunk, StepPerSlice, Unroll, MultimemSrcs, MultimemDsts>, P2p, isNetOffload>',
    zh='Simple 协议核心搬运引擎',
    key=True,
    brief='NCCL 最强大、带宽最高、功能最全的 GPU 侧数据搬运与归约引擎（88 个成员），支撑大消息、P2P Direct 零拷贝、NVLS 多播、PAT 与网卡解包。',
    what=(
        '这是整个 NCCL GPU 侧代码里**最核心的一块肌肉（`src/device/prims_simple.h`，1146 行）**！\n\n'
        '它之所以能跑出接近硬件理论极限的 NVLink / IB 带宽，秘诀在于一套极致的 **“线程角色分工 + 无锁环形流水线”**：\n'
        '1. **极简角色分工（`flags` 位掩码）**：全组有 `nthreads` 个线程，但只有极少数几个线程承担同步角色（`RoleWaitRecv` 等上游 `tail`、`RoleWaitSend` 等下游 `head`、`RolePostSend` 更新下游 `tail`、`RolePostRecv` 更新上游 `head`），并且只有在全组线程都干活时才留最后一个 Warp 做纯同步或全部 `nworkers` 一齐上阵；\n'
        '2. **三段式零锁主循环（`genericOp`）**：\n'
        '   - `waitPeer()`：仅角色线程轮询 `connStepPtr`（NVLS 下更是直接用 Hopper `multimem.ld_reduce.min.u64` 单指令硬件同时查完所有卡的最小进度！），就绪后把每步的 `srcs[]` / `dsts[]` 填进片上 [[ncclShmemGroup]]；\n'
        '   - `reduceCopy()`：全组 `nworkers` 个线程用 128 位向量加载/存储（见第 8 章 `op128.h` / `reduce_kernel.h`）以 `Unroll` 展开全速完成“读 → 归约 → 写”；\n'
        '   - `postPeer()`：发 `__threadfence()` 保序后，仅角色线程写 `connStepPtr` 释放空槽或通知下游收货！\n'
        '3. **全能扩展**：一套架构同时原生支持 P2P Direct 零拷贝直写/直读（`DirectWrite` / `DirectRead`）、NVLS / CollNetDirect 的多轨 `ScatterGatherOp`、PAT 对数树的 `patReduce`/`patCopy`，以及 `NetDeviceUnpack` 硬件解包！'
    ),
    life='作为栈/寄存器局部变量在各集合/P2P 核函数 `run()` 中构造（加载连接到 `ncclShmem.groups[group]` 并读取持久 `conn->step`），执行完整次通信的所有步，析构 `~Primitives()` 时把最新 `step` 写回全局 [[ncclConnInfo.step]] 供下次 Kernel 接续！',
    analogy='就像一条全自动重型集装箱码头流水线：绝大多数工人（`nworkers`）只需埋头疯狂吊装集装箱（`reduceCopy`），只有 2～4 位调度员（`RoleWait*`/`RolePost*` 线程）专门盯着红绿灯（`head`/`tail`）并拉响放行哨（`barrier`）！',
    sections={
        'MaxRecv': '① 编译期常量与线程角色/模式标志位（flags 位掩码）',
        'tid': '② 运行时线程身份、连接状态、步数缓存与卸载句柄',
        'barrier': '③ 块内同步屏障与 NVLS 硬件步数加载',
        'waitPeer': '④ 核心流水线内部引擎（waitPeer / postPeer / genericOp / ScatterGatherOp）',
        'loadRecvConn': '⑤ 连接初始化、构造/析构与用户缓冲指针管理',
        'send': '⑥ 对外暴露的全套集合/直连/散聚/PAT 高层原语接口',
    },
    m={
        'MaxRecv': '编译期最大接收邻居数（`Fan::MaxRecv`）。',
        'MaxSend': '编译期最大发送邻居数（`Fan::MaxSend`）。',
        'Input': '用户缓冲数组下标常量 `0`（代表用户输入缓冲）。',
        'Output': '用户缓冲数组下标常量 `1`（代表用户输出缓冲）。',
        'RoleInput': '角色位 `0x01`：标记承担本步用户输入地址准备的线程（`tid == 0`）。',
        'RoleOutput': '角色位 `0x02`：标记承担本步用户输出地址准备的线程（`tid == 0`）。',
        'RoleWaitRecv': '角色位 `0x04`：标记负责等待第 `index` 号接收邻居数据就绪（轮询 `tail`）并把接收缓冲地址填入 `ncclShmem.groups[group].srcs[]` 的同步线程。',
        'RoleWaitSend': '角色位 `0x08`：标记负责等待第 `index` 号发送邻居空槽就绪（轮询 `head`）并把发送缓冲地址填入 `ncclShmem.groups[group].dsts[]` 的同步线程。',
        'RolePostSend': '角色位 `0x10`：标记负责在搬运完成后更新发送邻居 `tail`（通知对端或 Proxy 有新数据到达）的同步线程。',
        'RolePostRecv': '角色位 `0x20`：标记负责在搬运完成后更新接收邻居 `head`（通知对端或 Proxy 空槽已腾出）的同步线程。',
        'Aborted': '状态位 `0x40`：本地缓存的通信器中止位，由 `checkAbort()` 置位以迅速退出所有等待自旋。',
        'NetRegMode': '模式位 `0x80`：指示该网络发送/接收连接处于用户缓冲零拷贝注册模式（UBR），Proxy 直接 RDMA 读写用户显存而非拷贝中转缓冲。',
        'ConnFifoEnabled': '模式位 `0x100`：指示该连接挂载了 [[ncclConnFifo]]（如经 Proxy 的 NET/CollNet/CE 路径），`waitPeer` / `postPeer` 需读写每步字节数 `size` 或共享缓冲动态 `offset`。',
        'DirectWrite': '模式位 `0x200`：指示本发送连接支持 P2P Direct 零拷贝直写——GPU 可直接把结果写进对端 GPU 的用户显存 `directBuff`！',
        'DirectRead': '模式位 `0x400`：指示本接收连接支持 P2P Direct 零拷贝直读——GPU 可直接从对端 GPU 的用户显存 `directBuff` 读取输入！',
        'PatMode': '模式位 `0x800`：指示当前处于 PAT 对数树模式（由 `primsModePatRs` / `primsModePatAg` 激活）。',
        'NvlsMinPolling': '模式位 `0x1000`：指示在 Hopper+ NVLS 多播连接上启用硬件指令 `multimem.ld_reduce.acquire.sys.global.min.u64` 单指令原子读取所有参与卡的最小进度步数！',
        'NetDeviceUnpack': '模式位 `0x2000`：指示本线程负责的这条接收连接启用了 `NCCL_NET_DEVICE_UNPACK` 网卡硬件解包。',
        'AnyNetDeviceUnpack': '模式位 `0x4000`：组级广播标志，指示本线程组内**任意**一条接收连接启用了网卡硬件解包，全组 worker 需走解包加载路径。',
        'tid': '当前线程在本 `Primitives` 线程组内的局部编号（`const int`，`0` 到 `nthreads - 1`）。',
        'tidInBlock': '当前线程在整个 CUDA Thread Block 内的全局编号（`const int`，即 `threadIdx.x`）。',
        'nthreads': '本 `Primitives` 线程组的总线程数（`const int`）。',
        'nworkers': '本组内实际参与 `reduceCopy` 数据搬运与归约计算的 worker 线程数（`int`，通常等于 `nthreads`，在需要专用同步 Warp 时比 `nthreads` 少 1 个 Warp）。',
        'stepSize': 'Simple 协议单个步槽的元素个数（`const int`，单位为 `T` 的个数，由 `ProtoSimple::calcBytePerStep() / sizeof(T)` 算得）。',
        'fan': '扇入/扇出策略对象（[[FanSymmetric]] 或 [[FanAsymmetric]]），保存实际接收/发送邻居数。',
        'index': '当前角色线程所负责对接的邻居下标（`int`，例如 `RoleWaitRecv` 线程的 `index` 表示它专盯第 `index` 个接收邻居）。',
        'flags': '当前线程的角色与连接特性位掩码（`int`，按位或组合 `Role*`、`Direct*`、`ConnFifoEnabled`、`NvlsMinPolling` 等常量）。',
        'group': '本 `Primitives` 实例占用的片上共享内存组槽号（`int`，索引 `ncclShmem.groups[group]` 与硬件命名屏障 `15 - group`）。',
        'step': '当前角色线程维护的单调递增连接步数（`uint64_t`），构造时从 [[ncclConnInfo.step]] 加载，每步递增 `StepPerSlice`，析构时写回持久化！',
        'conn': '当前角色线程所绑定连接的 [[ncclConnInfo]] 指针（非角色线程为 `NULL`）。',
        'connFifo': '指向该连接 8 槽交接队列 [[ncclConnFifo]] 的指针（仅 `ConnFifoEnabled` 时非空）。',
        'connEltsFifo': '指向该连接 Simple 协议环形数据缓冲区的强类型基址（`T*`，来自 `conn->buffs[NCCL_PROTO_SIMPLE]`）。',
        'directBuff': 'P2P Direct 零拷贝模式下，经 [[ncclConnInfo.ptrExchange]] 或 IPC 注册拿到的对端用户显存基地址（`T*`）。',
        'connStepPtr': '指向对端或本地控制面步数计数器的指针（`uint64_t*`）：`RoleWaitRecv`/`RolePostSend` 指向 `conn->tail`，`RoleWaitSend`/`RolePostRecv` 指向 `conn->head`！',
        'connStepCache': '角色线程本地寄存器中缓存的上次读到的 `*connStepPtr` 值（`uint64_t`），只要缓存里信用还够就直接放行，避免每步都去读慢速全局内存！',
        'connStepSize': '该连接的单步字节步长（`int`，来自 `conn->stepSize`，支持不同连接定制 P2P/Net 块大小）。',
        'netDeviceHandle': '网卡设备卸载句柄指针（`void*`，来自 `conn->netDeviceHandle.handle`，解包模式下指向 [[unpackNetDeviceHandle]]）。',
        'accSize': '累计步进辅助大小计数器（`uint64_t`，在变长切片或累积统计中记录已搬运字节数）。',
        'barrier': '全组线程同步屏障（`__device__ void barrier()`）：若 `nthreads == 32` 用轻量级 `__syncwarp()`，否则用 PTX 命名屏障 `barrier_sync(15 - group, nthreads)`，互不干扰同 Block 其他线程组！',
        'subBarrier': '仅针对 `nworkers` 个计算线程的子屏障（`__device__ void subBarrier()`）：当 `nworkers != nthreads` 时使用相邻的 `15 - group - 1` 屏障槽。',
        'patBarrier': 'PAT 模式专用全局计算线程屏障（`__device__ void patBarrier()`）：使用 15 号屏障同步 `NCCL_PAT_NWORKERS` 个线程。',
        'barrierAny': '带布尔规约（逻辑或）的全组屏障（`__device__ bool barrierAny(int vote)`）：用 `barrier_red_or` 判断全组是否有任意线程投票为真（如检测异常或跳过条件）。',
        'subBarrierAny': '带布尔规约的计算线程子屏障（`__device__ bool subBarrierAny(int vote)`），在 `nworkers` 范围内执行逻辑或归约。',
        'loadStepValue': '读取步数计数器的内联设备函数（`__device__ uint64_t loadStepValue(uint64_t* ptr)`）：开启 `NvlsMinPolling` 时用 Hopper `multimem.ld_reduce.acquire.sys.global.min.u64` 硬件多播取最小值，否则用 `ld_volatile_global` 绕过 L1 缓存直读最新值！',
        'waitPeer': '核心流水线第一步（等待对端就绪）：角色线程自旋等待 `connStepCache` 满足接收有货或发送有空槽，必要时写 `connFifo.size` 或启动网卡解包，然后把本步源/目的指针填入 `ncclShmem.groups[group].srcs/dsts`！',
        'postPeer': '核心流水线第三步（通知对端完成）：若需发数据或已收完，执行内存栅栏后把最新 `step` 写入 `connStepPtr`（推高下游 `tail` 或上游 `head`），唤醒下游 GPU 或后台 Proxy 线程！',
        'genericOp': 'Simple 协议最核心的万能三段式执行引擎：把一个 chunk 切成 `SlicePerChunk` 个 slice，每片依次调用 `waitPeer()` → `barrier()` → 向量化 `reduceCopy()` → `barrier()` → `postPeer()`！',
        'sendPeerNotify': '发送方同步通知辅助方法，在特定同步/控制路径下更新发送端步进与信用状态。',
        'recvPeerNotify': '接收方同步通知辅助方法，在特定同步/控制路径下更新接收端步进与信用状态。',
        'process': '数据搬运与归约核心派发方法，根据模板参数（是否启用 Multimem、是否解包等）调用底层 `reduceCopy` 执行批量元素处理。',
        'ScatterGatherOp': '多轨散聚操作模板引擎（专供 NVLS 与 CollNetDirect 的 AllGather / ReduceScatter 使用）：在 `waitPeer()` 与 `postPeer()` 之间调用算法层传入的 `Scatterer` 回调仿函数执行多轨跨节点切块搬运！',
        'loadRecvConn': '连接初始化方法：为 `RoleWaitRecv` / `RolePostRecv` 角色线程加载指定接收邻居的 [[ncclConnInfo]]、设置 `connStepPtr`、`connFifo`、Direct 指针及 `NetDeviceUnpack` 句柄。',
        'loadSendConn': '连接初始化方法：为 `RoleWaitSend` / `RolePostSend` 角色线程加载指定发送邻居的 [[ncclConnInfo]]、设置 `connStepPtr`、`connFifo` 与 Direct 指针。',
        'Primitives': '构造函数：根据 `tid` 分配各线程的 `Role*` 掩码、`index` 和 `nworkers`，调用 `loadRecvConn` / `loadSendConn` 初始化连接并设置用户缓冲指针。',
        '~Primitives': '析构函数：将角色线程寄存器里推进后的最新 `step` 写回全局 [[ncclConnInfo.step]]（并同步写回解包 `head`），保证下一个工作项或下一个 Kernel 无缝衔接步号！',
        'setDataPtrs': '更新当前处理的用户输入/输出显存基址（并可选设置 P2P Direct 注册偏移或 `redOpArg`），存入 `ncclShmem.groups[group]`。',
        'moveDataPtrs': '按元素偏移 `delta` 原地平移当前用户输入/输出指针，减少循环步进开销。',
        'send': '基础发送原语：从用户输入缓冲 `inpIx` 偏移处读取 `eltN` 个元素，写入所有发送邻居的缓冲槽。',
        'sendFromOutput': '从输出缓冲发送原语：从用户输出缓冲 `outIx` 处读取 `eltN` 个元素发送给下游（常用于 Ring AllReduce 第二圈 AllGather）。',
        'directSend': '零拷贝直连发送：若下游支持 `DirectWrite`，直接把用户输入 `inpIx` 写进对端用户显存 `outIx`；否则退回普通缓冲发送。',
        'directSendFromOutput': '从输出缓冲零拷贝直连发送：把本卡用户输出 `outIx` 直接写进对端用户显存。',
        'recv': '基础接收原语：从所有接收邻居的缓冲槽读取 `eltN` 个元素，写入本地用户输出缓冲 `outIx`（可选执行 `postOp` 规约后处理）。',
        'directRecv': '零拷贝直连接收：若上游已直写进本卡用户显存则仅做同步等待；若支持 `DirectRead` 则直接从对端用户显存读取。',
        'directRecvCopy': '零拷贝直连接收并拷贝：从对端直连缓冲读取并拷贝到本地目标位置。',
        'copySend': '边本地拷贝边发送原语：从用户输入 `inpIx` 读取一次，同时写入本地用户输出 `outIx` 和发送给下游邻居（用于 Broadcast 根节点或 AllGather 首步）。',
        'directCopySend': '零拷贝版边拷边发：结合 `DirectWrite` 同时落本地输出并直写对端显存。',
        'recvSend': '纯中转转发原语：从上游接收数据直接转发给下游，不写本地用户内存（用于非根/中间转发节点）。',
        'recvCopySend': '接收、落本地输出并转发下游三合一原语（Broadcast 非根节点、AllGather 环上流转的核心原语！）。',
        'directRecvCopyDirectSend': '双端直连版接收+拷贝+发送：上下游均支持 Direct 时直接完成零拷贝流水线接力。',
        'directRecvDirectSend': '双端直连版纯转发原语。',
        'recvDirectSend': '普通接收 + 直连发送组合原语。',
        'directRecvSend': '直连接收 + 普通发送组合原语。',
        'recvCopyDirectSend': '普通接收 + 落本地输出 + 直连发送组合原语。',
        'recvReduceCopy': '接收 + 与本地输入归约 + 写入本地输出三合一原语（Reduce 根节点、ReduceScatter 终步与 AllReduce 规约落盘核心原语！）。',
        'directRecvReduceCopy': '直连接收版接收+归约+写本地输出原语。',
        'recvReduceSend': '接收 + 与本地输入归约 + 发送下游三合一原语（Reduce 中间节点、AllReduce/ReduceScatter Ring 规约阶段核心原语！）。',
        'directRecvReduceSend': '直连接收版接收+归约+发送原语。',
        'recvReduceDirectSend': '普通接收 + 归约 + 直连发送原语。',
        'directRecvReduceDirectSend': '双端直连版接收+归约+发送原语。',
        'recvReduceCopySend': '接收 + 与本地输入归约 + 同时写本地输出和发给下游四合一全能原语（AllReduce Ring 跨越点、Tree 根节点与 NVLS 核心原语！）。',
        'recvReduceCopyDirectSend': '发送端直连版四合一归约拷发原语。',
        'directRecvReduceCopyDirectSend': '双端直连版四合一归约拷发原语。',
        'scatter': '普通多轨发散原语：内部调用 `ScatterGatherOp` 驱动 `Scatterer` 把本地输入按轨道切分发送给多个目标。',
        'directScatter': '零拷贝直连版多轨发散原语（NVLS / CollNetDirect ReduceScatter 与 AllGather 核心调用）。',
        'gather': '普通多轨汇聚原语：内部调用 `ScatterGatherOp` 驱动 `Scatterer` 从多个轨道接收数据并归约/拼装回本地输出。',
        'directGather': '零拷贝直连版多轨汇聚原语。',
        'patReduce': 'PAT ReduceScatter 专属单步执行原语：按 [[PatRSAlgorithm]] 产出的单步描述 `ncclPatStep`，动态连接本步收/发邻居，完成本地归约与转发！',
        'patCopy': 'PAT AllGather 专属单步执行原语：按 [[PatAGAlgorithm]] 产出的单步描述 `ncclPatStep`，动态从本步来源拷贝数据到本地并广播给下游！',
    },
)

N[314] = dict(
    expect='Primitives<T, RedOp, Fan, Direct, ProtoLL, P2p, isNetOffload>',
    zh='LL 低延迟协议搬运引擎',
    key=True,
    brief='专为小消息极致低延迟打造的 GPU 搬运引擎（60 个成员），把 8 字节数据与 8 字节内联 flag 打包进 16 字节线实现零额外同步往返。',
    what=(
        '在几 KB 到几十 KB 的小消息通信中，Simple 协议那种“写完数据 → 全块屏障 → `__threadfence` → 写 `tail` → 对端读 `tail` → 读数据”的同步往返耗时甚至超过了搬运数据本身！\n\n'
        '**LL（Low-Latency）协议引擎（`src/device/prims_ll.h`）**彻底颠覆了同步方式：\n'
        '1. **数据与标志合一（16 字节 `ncclLLFifoLine`）**：每 4 字节数据紧跟 1 个 4 字节单调递增 `flag`（`{data1, flag1, data2, flag2}` 共 16 字节）；\n'
        '2. **无 Fence 极速轮询（`readLL` / `storeLL`）**：发送线程用 128 位非缓存写把 8 字节数据和当前步的 `sendFlag` 一起写入对端缓冲；接收线程直接对数据线本身自旋读（`ld.volatile.global.v4.u32`），只要看到 `flag1 == recvFlag && flag2 == recvFlag` 就瞬间确定这 8 字节已经完整到达，连 `__threadfence()` 和单独读 `tail` 都省了！\n'
        '3. **防回绕定期清理（`NCCL_LL_CLEAN_MASK`）**：因为 `flag` 是 32 位，每隔一定步数在 `incSend()` 中把剩余未写到的槽位补填当前 `flag`，避免老旧残留 `flag` 在步号回绕后造成误判！'
    ),
    life='作为栈/寄存器局部变量在所有 `NCCL_PROTO_LL` 算法核函数中构造使用，析构时把最新 `recvStep`/`sendStep` 写回全局 [[ncclConnInfo.step]]。',
    analogy='就像拍电报时每发 8 个字就在字尾盖一个“第 N 批”的防伪印章：收报员直接盯着电报纸看，只要印章编号对上就立刻抄走，不用等发报员发完一整页再另外打电话通知！',
    sections={
        'MaxRecv': '① 编译期常量、线程身份与连接同步缓存',
        'recvStep': '② LL 环形缓冲区步号、地址与内联 Flag 计算',
        'barrier': '③ 块内屏障、收发步进与 LL 16 字节线底层读写原语',
        'EltPerLine': '④ 非对齐元素加载/存储工具与核心 LLGenericOp 引擎',
        'loadRecvConn': '⑤ 连接加载、构造/析构与对外高层原语接口',
    },
    m={
        'MaxRecv': '编译期最大接收邻居数常量（至少为 `1`，保证纯发送场景下局部接收数组长度合法）。',
        'MaxSend': '编译期最大发送邻居数常量（`Fan::MaxSend`）。',
        'Input': '用户缓冲数组下标常量 `0`（用户输入）。',
        'Output': '用户缓冲数组下标常量 `1`（用户输出）。',
        'redOp': '归约算子仿函数实例（`RedOp`，如 `FuncSum`、`FuncMax`），在 `LLGenericOp` 中对 8 字节打包元素直接执行 SIMD 向量归约！',
        'tid': '本线程在 `Primitives` 组内的局部编号（`const int`）。',
        'nthreads': '本 `Primitives` 组的总线程数（`const int`）。',
        'wid': '本线程在所属 Warp 内的通道编号（`const int`，`tid % WARP_SIZE`），用于只有前几个 lane 执行连接级同步更新。',
        'group': '本实例占用的片上共享内存与硬件屏障组号（`const int`）。',
        'stepLines': 'LL 协议单个步槽包含的 16 字节 `ncclLLFifoLine` 条数（`const int`，由单步字节数除以 16 算得）。',
        'fan': '扇入/扇出策略对象（[[FanSymmetric]] 或 [[FanAsymmetric]]）。',
        'userBufs': '长度为 2 的用户显存指针数组（`T*[2]`，`userBufs[Input]` 为输入，`userBufs[Output]` 为输出）。',
        'recvConn': '本线程（当 `tid 小于 fan.nrecv()`）负责维护的接收连接 [[ncclConnInfo]] 指针。',
        'recvConnHeadPtr': '指向接收连接对端 `head` 控制槽的指针（`volatile uint64_t*`），`postRecv()` 递增并写回以释放上游空槽。',
        'recvConnHead': '寄存器缓存的接收连接已消费步数 `head`（`uint64_t`）。',
        'sendConn': '本线程（当 `tid 小于 fan.nsend()`）负责维护的发送连接 [[ncclConnInfo]] 指针。',
        'sendConnFifo': '指向发送连接 [[ncclConnFifo]] 的指针（跨机走 Proxy 时用来告诉 Proxy 本步要发多少字节的 LL 线！）。',
        'sendConnHeadPtr': '指向发送连接 `head` 控制槽的指针（`volatile uint64_t*`），`waitSend()` 轮询它确认下游有空槽。',
        'sendConnHead': '寄存器缓存的发送连接当前步数 `head`（`uint64_t`）。',
        'sendConnHeadCache': '寄存器缓存的上次读到的下游消费进度 `*sendConnHeadPtr`（`uint64_t`）。',
        'recvStep': '长度为 `MaxRecv` 的各接收邻居当前步数数组（`uint64_t`），用来算槽位偏移和期望 `recvFlag`。',
        'sendStep': '长度为 `MaxSend` 的各发送邻居当前步数数组（`uint64_t`），用来算槽位偏移和待写 `sendFlag`。',
        'recvBuff': '长度为 `MaxRecv` 的各接收邻居 LL 环形缓冲基址数组（`union ncclLLFifoLine*`）。',
        'sendBuff': '长度为 `MaxSend` 的各发送邻居 LL 环形缓冲基址数组（`union ncclLLFifoLine*`）。',
        'recvOffset': '内联方法：返回第 `i` 个接收邻居当前步槽在 `recvBuff[i]` 中的行偏移 `(recvStep[i] % NCCL_STEPS) * stepLines`。',
        'sendOffset': '内联方法：返回第 `i` 个发送邻居当前步槽在 `sendBuff[i]` 中的行偏移 `(sendStep[i] % NCCL_STEPS) * stepLines`。',
        'recvPtr': '内联方法：返回第 `i` 个接收邻居当前步槽的起始行指针 `recvBuff[i] + recvOffset(i)`（发送端对称由内联辅助方法 `sendPtr(i)` 计算 `sendBuff[i] + sendOffset(i)`）。',
        'recvFlag': '内联方法：计算第 `i` 个接收邻居当前步期待匹配的内联 32 位标志 `NCCL_LL_FLAG(recvStep[i] + 1)`。',
        'sendFlag': '内联方法：计算第 `i` 个发送邻居当前步需要随数据一起写入的内联 32 位标志 `NCCL_LL_FLAG(sendStep[i] + 1)`。',
        'barrier': '全组同步屏障：32 线程用 `__syncwarp()`，否则用命名硬件屏障 `barrier_sync(15 - group, nthreads)`。',
        'abort': '本地缓存的中止标志整型变量（`int`，初值 `0`），配合 `checkAbort()` 在死等时及时跳出。',
        'waitSend': '等待所有发送邻居有空槽并向 Proxy 报告本步发送字节数（若命中 `NCCL_LL_CLEAN_MASK` 清理步则把整个步槽大小全报给 Proxy 以一并清理远端！），最后 `barrier()`。',
        'incRecv': '将第 `i` 个接收邻居的 `recvStep[i]` 加 1。',
        'postRecv': '先 `barrier()` 确保全组已读完本步数据，再由角色线程把 `recvConnHead + 1` 写回 `*recvConnHeadPtr` 通知上游释放槽位。',
        'incSend': '将第 `i` 个发送邻居的 `sendStep[i]` 加 1；若恰逢 `NCCL_LL_CLEAN_MASK` 清理步，顺手把本步槽尾部未写到的行全部写入 `0 + sendFlag` 彻底清除历史脏 flag！',
        'readLL': '阻塞轮询读取单条 16 字节 `ncclLLFifoLine`：循环执行 128 位 `volatile` 读直到 `flag1 == flag && flag2 == flag`，返回拼装好的 8 字节有效数据 `uint64_t`！',
        'readLLBeginAll': '流水线预取读第一阶段：一次对所有 `MaxRecv` 个接收邻居发出 128 位加载请求，把结果先装入局部 `line[]` 隐藏访存延迟。',
        'readLLFinish': '流水线预取读第二阶段：检查第 `i` 个邻居预取的 `line[i]` 标志位是否已就绪，未就绪则继续自旋轮询直至双 flag 均匹配并返回 8 字节数据。',
        'storeLL': '写入单条 16 字节 `ncclLLFifoLine`：用单条 PTX 128 位指令 `st.volatile.global.v4.u32` 把 `(lo32, flag, hi32, flag)` 原子级一次性发往目标缓冲！',
        'EltPerLine': '编译期常量（`sizeof(uint64_t) / sizeof(T)`），表示每条 LL 线（8 字节有效数据）能打包几个 `T` 类型元素（如 `float` 为 2 个，`half/bf16` 为 4 个，`int8` 为 8 个）。',
        'load': '通用易失加载模板方法：按类型 `U` 的大小（1/2/4/8 字节）生成 `ld.volatile.global.b8/b16/b32/b64` PTX 指令，保证绕过 L1 读取最新显存数据。',
        'store': '通用易失存储模板方法：按类型 `U` 的大小生成 `st.volatile.global.b8/b16/b32/b64` PTX 指令。',
        'storeData': '把一个 8 字节打包值 `uint64_t val` 拆回最多 `EltPerLine` 个 `T` 元素并按边界 `eltN` 安全写回用户显存 `dst`（正确处理尾部不足 8 字节的非整除边界！）。',
        'LLGenericOp': 'LL 协议核心执行引擎：按 `tid` 步幅遍历本步所有 16 字节线，在一个紧凑循环内完成“读用户输入（`DataLoader`）+ 读上游 `readLL` + SIMD 归约 + 写本地输出 `storeData` + 写下游 `storeLL`”，全部线程零停顿流式推进！',
        'loadRecvConn': '加载第 `i` 个接收连接的 LL 缓冲基址 `buffs[NCCL_PROTO_LL]`、步号及 `head` 指针。',
        'loadRecvSync': '保存当前线程负责的接收同步元数据指针（`recvConnHeadPtr` / `recvConnHead`）。',
        'loadSendConn': '加载第 `i` 个发送连接的 LL 缓冲基址、步号及 `head`/`connFifo` 指针。',
        'loadSendSync': '保存当前线程负责的发送同步元数据指针（`sendConnHeadPtr` / `sendConnFifo`）。',
        'Primitives': '构造函数：初始化线程编号、`stepLines`、`redOp`，加载所有收发连接和用户缓冲指针。',
        '~Primitives': '析构函数：将推进后的最新 `recvStep`/`sendStep` 写回全局 [[ncclConnInfo.step]]。',
        'setDataPtrs': '设置 `userBufs[Input]` 与 `userBufs[Output]` 基址。',
        'moveDataPtrs': '按元素偏移 `delta` 平移 `userBufs[Input]` 和 `userBufs[Output]`。',
        'send': 'LL 发送原语：读取用户输入 `inpIx` 打包写入下游 LL 缓冲区。',
        'sendFromOutput': 'LL 从输出缓冲发送原语：读取用户输出 `outIx` 发送给下游。',
        'recv': 'LL 接收原语：轮询上游 LL 线并解包写入本地用户输出 `outIx`。',
        'recvReduceSend': 'LL 接收+与本地输入归约+发送下游三合一原语。',
        'recvReduceCopy': 'LL 接收+与本地输入归约+写本地输出三合一原语。',
        'copySend': 'LL 读输入同时落本地输出并发送下游原语。',
        'recvCopySend': 'LL 接收+落本地输出+转发下游三合一原语。',
        'recvReduceCopySend': 'LL 接收+与本地输入归约+同时落本地输出并发送下游四合一原语。',
    },
)

N[315] = dict(
    expect='匿名联合体@prims_ll.h:134',
    zh='LL 易失加载类型双关联合体',
    brief='定义在 Primitives（LL）::load() 内部的局部匿名联合体，用于在模板类型 U 与 PTX 汇编寄存器类型（u2/u4/u8）之间零开销安全转换。',
    what=(
        '在 `prims_ll.h:133` 的模板函数 `load(U *src)` 中，PTX 内联汇编只能把加载结果写进 `uint16_t` / `uint32_t` / `uint64_t` 寄存器，'
        '而调用方要的返回值可能是 `half`、`__nv_bfloat16`、`float` 或 `int8_t`。'
        '通过这个局部匿名联合体按 `sizeof(U)` 选中对应宽度的整型写回，再直接 `return elt`，既避免违反 C++ 严格别名规则，又生成 0 条多余转换指令！'
    ),
    life='局部变量建在 `Primitives（LL）::load()` 寄存器中，编译期完全消除。',
    m={
        'elt': '模板元素类型视图（`U`），作为函数最终返回值交回调用方。',
        'u2': '16 位无符号整型视图（`uint16_t`），当 `sizeof(U) == 2`（如 `half` / `bfloat16`）时承接 `ld.volatile.global.b16` 结果。',
        'u4': '32 位无符号整型视图（`uint32_t`），当 `sizeof(U) == 1` 或 `4` 时承接 `b8`/`b32` 加载结果。',
        'u8': '64 位无符号整型视图（`uint64_t`），当 `sizeof(U) == 8`（如 `double` / `int64_t`）时承接 `ld.volatile.global.b64` 结果。',
    },
)

N[316] = dict(
    expect='匿名联合体@prims_ll.h:153',
    zh='LL 易失存储类型双关联合体',
    brief='定义在 Primitives（LL）::store() 内部的局部匿名联合体，与 load() 内部联合体对称，将任意类型 val 转为 PTX 存储指令所需的整型寄存器。',
    what=(
        '与 `prims_ll.h:134` 处的加载联合体完全镜像：在模板函数 `store(U *dst, U val)` 中先把 `val` 写入 `elt`，'
        '再按 `sizeof(U)` 读取 `u2`/`u4`/`u8` 喂给 `st.volatile.global.b8/b16/b32/b64` PTX 汇编指令！'
    ),
    life='局部变量建在 `Primitives（LL）::store()` 寄存器中，编译期完全消除。',
    m={
        'elt': '模板元素类型视图（`U`），接收待写入的值 `val`。',
        'u2': '16 位整型视图（`uint16_t`），供 `st.volatile.global.b16` 使用。',
        'u4': '32 位整型视图（`uint32_t`），供 `st.volatile.global.b8` 和 `b32` 使用。',
        'u8': '64 位整型视图（`uint64_t`），供 `st.volatile.global.b64` 使用。',
    },
)

N[317] = dict(
    expect='Primitives<T, RedOp, Fan, Direct, ProtoLL, P2p, isNetOffload>::DataLoader',
    zh='LL 协议非对齐 8 字节数据加载器',
    brief='内嵌在 LL Primitives 中的轻量级流水线加载器，把任意地址对齐（含 1/2 字节非对齐）的用户输入元素高效拼装成 8 字节 uint64_t。',
    what=(
        'LL 协议每条线一次吞吐 8 字节（`uint64_t`），但用户传给 `ncclAllReduce` 的 `fp16` / `bf16` / `int8` 显存指针可能不是 4 字节或 8 字节对齐的，或者末尾只剩 3 个元素！'
        '如果逐字节去读会慢得惨不忍睹。\n\n'
        '`DataLoader` 巧妙把加载拆成两步以隐藏显存延迟：\n'
        '1. **`loadBegin(src, eltN)`**：在等上游 `readLL` 之前先把最多 3 个对齐的 32 位词（`u4[0..2]`）发出去预取加载；\n'
        '2. **`loadFinish()`**：等上游数据到达后，用 GPU 硬件移位指令 `__funnelshift_r` 按 `misalign` 偏移瞬间把 3 个 32 位词拼成严丝合缝的 64 位 `u8` 返回！'
    ),
    life='作为局部寄存器对象建在 `LLGenericOp()` 循环体内，配合 `readLLBeginAll` / `readLLFinish` 重叠隐藏访存延迟。',
    m={
        'misalign': '输入指针 `src` 相对 4 字节边界的错位字节数（`int`，`0`～`3`，仅 `sizeof(T) 小于等于 2` 时使用），供 `loadFinish()` 传给 `__funnelshift_r(..., 8 * misalign)` 纠偏。',
        'u4': '内嵌匿名联合体中的 32 位词数组（`uint32_t[3]` 或 `[2]`），预取加载跨越目标 8 字节区间的 2～3 个 4 字节对齐字。',
        'u8': '内嵌匿名联合体中的 64 位拼装结果（`uint64_t`），纠偏完成后直接作为 1 条 LL 线的 8 字节载荷返回给归约和 `storeLL`！',
        'elt': '内嵌匿名联合体中的元素数组视图（`T[EltPerLine]`），当 `sizeof(T) 大于 2`（如 `float`/`double` 天然至少 4 字节对齐）时直接按元素加载到 `elt[i]` 即可拼成 `u8`。',
        'loadBegin': '预取启动方法（`__device__ void loadBegin(T *src, int eltN)`）：在等待网络/对端之前提前发出对齐的易失显存加载请求。',
        'loadFinish': '纠偏收尾方法（`__device__ uint64_t loadFinish()`）：对小元素类型用硬件 `__funnelshift_r` 移位拼齐并返回最终 8 字节 `u8`。',
    },
)

N[319] = dict(
    expect='匿名联合体@prims_ll.h:209',
    zh='LL 8 字节拆包存储联合体',
    brief='定义在 Primitives（LL）::storeData() 内部的局部匿名联合体，把 8 字节打包值 u8 拆成 EltPerLine 个 T 元素按边界写回用户显存。',
    what=(
        '与 `DataLoader` 逆向配对：LL 协议算出的结果始终是打包好的 8 字节 `uint64_t val`。'
        '`storeData()`（`prims_ll.h:208`）把 `val` 塞进这个局部联合体的 `u8`，再循环从 `elt[0..eltN-1]` 逐个安全写回用户输出缓冲区 `dst`，防止尾部越界写坏相邻显存！'
    ),
    life='局部变量建在 `Primitives（LL）::storeData()` 寄存器中，单次存储完即销毁。',
    m={
        'u8': '64 位打包数据入口（`uint64_t`），接收待解包写入的 8 字节载荷 `val`。',
        'elt': '长度为 `EltPerLine` 的目标元素数组视图（`T[]`），循环调用 `store(dst + i, elt[i])` 安全落盘。',
    },
)

N[320] = dict(
    expect='Primitives<T, RedOp, Fan, Direct, ProtoLL128, P2p, isNetOffload>',
    zh='LL128 低延迟高带宽搬运引擎',
    key=True,
    brief='以 128 字节原子线（120 字节数据 + 8 字节 flag）为核心的 GPU 搬运引擎（63 个成员），在 NVLink 上同时实现超低延迟与 93.75% 有效带宽。',
    what=(
        '如果说 LL 是“纯小包闪电侠”，Simple 是“纯大包重型卡车”，那么 **LL128（`src/device/prims_ll128.h`）就是 NVLink 时代的全能超跑**！\n\n'
        '它的核心工作原理非常精巧：\n'
        '1. **Warp 级 128 字节线协同**：1 个 Warp（32 线程）里的线程按固定步幅协作读写 128 字节对齐的 16 个 `uint64_t`；其中只有编号满足 `flagThread`（第 15 号词位置）的线程负责写入/校验 64 位单调递增 `flag`，其余全部线程满载真实数据！\n'
        '2. **寄存器 + 片上共享内存对齐搬运（`loadRegsBegin` / `loadRegsFinish` / `storeRegs`）**：若用户缓冲 16 字节对齐，直接用 128 位向量加载进线程寄存器 `regs[]`；若未对齐，则借用 Warp 专属共享内存暂存区中转纠偏，确保发上 NVLink 的永远是完美 128 字节对齐事务！\n'
        '3. **全流水线融合（`recvReduceSendCopy`）**：在单次内循环里把“从上游收 128B 线自旋等 flag → 寄存器内向量归约 → 写下游 128B 线带新 flag → 落盘本地输出”一气呵成！'
    ),
    life='作为栈/寄存器局部变量在所有 `NCCL_PROTO_LL128` 核函数中构造使用，析构时把 `recvStep` / `sendStep` 写回全局 [[ncclConnInfo.step]]。',
    sections={
        'MaxRecv': '① 编译期常量、Warp 线程拓扑身份与同步连接指针',
        'recvStep': '② 128 字节环形缓冲步号、地址与 Flag 计算',
        'barrier': '③ 块内屏障与收发同步控制（waitSend / postRecv / postSend）',
        'loadRegsBegin': '④ 16 字节对齐寄存器搬运与核心 recvReduceSendCopy / GenericOp 引擎',
        'loadRecvConn': '⑤ 连接加载、构造/析构与对外高层原语接口',
    },
    m={
        'MaxRecv': '编译期最大接收邻居数（`Fan::MaxRecv`）。',
        'MaxSend': '编译期最大发送邻居数（`Fan::MaxSend`）。',
        'Input': '用户缓冲数组下标常量 `0`（用户输入）。',
        'Output': '用户缓冲数组下标常量 `1`（用户输出）。',
        'redOp': '归约算子仿函数实例（`RedOp`），直接在寄存器里对 64 位打包元素执行向量归约。',
        'tid': '本线程在 `Primitives` 组内的局部编号（`const int`）。',
        'nthreads': '本 `Primitives` 组的总线程数（`const int`）。',
        'wid': '本线程在所属 Warp 内的通道编号（`const int`，`tid % WARP_SIZE`），决定该线程是不是 `flagThread` 以及负责 128 字节线里的哪几个 `uint64_t`。',
        'stepSize': 'LL128 协议单个步槽包含的 `uint64_t` 词总数（`const int`，含数据词与 flag 词）。',
        'warp': '本线程所属 Warp 在当前 `Primitives` 组内的序号（`const int`，`tid / WARP_SIZE`）。',
        'warpInBlock': '本线程所属 Warp 在整个 CUDA Thread Block 内的全局序号（`const int`，`threadIdx.x / WARP_SIZE`），用于定位该 Warp 独享的片上共享内存对齐中转区 `ncclScratchForWarp(warpInBlock)`！',
        'flagThread': '布尔常量（`const bool`），标记本线程在 128 字节原子线中是否承担 **Flag 线程**职责（`(wid % NCCL_LL128_LINEELEMS) == NCCL_LL128_FLAGTHREAD`）：只有 `flagThread` 读写 64 位 `flag` 而不承载用户数据！',
        'group': '本实例占用的片上共享内存与硬件屏障组号（`const int`）。',
        'fan': '扇入/扇出策略对象（[[FanSymmetric]] 或 [[FanAsymmetric]]）。',
        'userBufs': '长度为 2 的用户显存指针数组（`T*[2]`）。',
        'recvConn': '本线程负责的接收连接 [[ncclConnInfo]] 指针。',
        'recvConnHeadPtr': '指向接收连接 `head` 控制槽的指针（`volatile uint64_t*`）。',
        'recvConnHead': '寄存器缓存的接收连接已消费步数 `head`（`uint64_t`）。',
        'sendConn': '本线程负责的发送连接 [[ncclConnInfo]] 指针。',
        'sendConnFifo': '指向发送连接 [[ncclConnFifo]] 的指针（经网卡 Proxy 发 LL128 时告知每步字节数）。',
        'sendConnTailPtr': '指向发送连接 `tail` 控制槽的指针（`volatile uint64_t*`，LL128 经跨机网络或需要 Proxy 通知时由 `postSend()` 更新）。',
        'sendConnTail': '寄存器缓存的发送连接已生产步数 `tail`（`uint64_t`）。',
        'sendConnHeadPtr': '指向发送连接 `head` 控制槽的指针（`volatile uint64_t*`，`waitSend()` 轮询它确认空槽）。',
        'sendConnHead': '寄存器缓存的发送连接推进步数 `head`（`uint64_t`）。',
        'sendConnHeadCache': '寄存器缓存的上次读到的下游消费进度 `*sendConnHeadPtr`（`uint64_t`）。',
        'recvStep': '长度为 `MaxRecv` 的各接收邻居当前步数数组（`uint64_t`）。',
        'sendStep': '长度为 `MaxSend` 的各发送邻居当前步数数组（`uint64_t`）。',
        'recvBuff': '长度为 `MaxRecv` 的各接收邻居 LL128 缓冲基址数组（`uint64_t*`）。',
        'sendBuff': '长度为 `MaxSend` 的各发送邻居 LL128 缓冲基址数组（`uint64_t*`）。',
        'recvOffset': '内联方法：返回第 `i` 个接收邻居当前步槽在 `recvBuff[i]` 中的 `uint64_t` 词偏移 `(recvStep[i] % NCCL_STEPS) * stepSize`。',
        'sendOffset': '内联方法：返回第 `i` 个发送邻居当前步槽在 `sendBuff[i]` 中的 `uint64_t` 词偏移 `(sendStep[i] % NCCL_STEPS) * stepSize`。',
        'recvPtr': '内联方法：返回第 `i` 个接收邻居当前步槽的起始指针 `recvBuff[i] + recvOffset(i)`。',
        'sendPtr': '内联方法：返回第 `i` 个发送邻居当前步槽的起始指针 `sendBuff[i] + sendOffset(i)`。',
        'recvFlag': '内联方法：返回第 `i` 个接收邻居当前步期待匹配的 64 位单调递增标志 `recvStep[i] + 1`（64 位几乎永不回绕，无需像 LL 那样定期清理！）。',
        'sendFlag': '内联方法：返回第 `i` 个发送邻居当前步由 `flagThread` 写入的 64 位标志 `sendStep[i] + 1`。',
        'barrier': '全组同步屏障（`barrier_sync(15 - group, nthreads)`）。',
        'abort': '本地中止标志缓存（`int`），供自旋等待时配合 `checkAbort()` 及时退出。',
        'waitSend': '等待发送目标空槽就绪，若存在 `sendConnFifo` 则写入本步字节数 `nbytes`。',
        'postRecv': '将 `recvConnHead + 1` 写回 `*recvConnHeadPtr` 释放上游槽位。',
        'postSend': '若存在 `sendConnTailPtr`（如跨机 Proxy 路径），执行内存栅栏（Hopper+ 用 `__threadfence_system()`，旧卡用 `__threadfence()`）并写回 `sendConnTail + 1` 通知 Proxy 发射！',
        'loadRegsBegin': '第一阶段寄存器加载：若用户源地址 16 字节对齐，直接 128 位向量加载进 `regs[]`；若未对齐，先搬进 Warp 共享内存暂存区。',
        'loadRegsFinish': '第二阶段寄存器加载：对齐路径无操作；非对齐路径从 Warp 共享内存读回对齐好的 `regs[]` 数据。',
        'storeRegs': '寄存器写回用户显存：对齐时直接 128 位向量写回 `dst`；非对齐或尾部不足整块时经 Warp 共享内存中转安全写回。',
        'recvReduceSendCopy': 'LL128 最核心的单批融合执行引擎：在寄存器数组 `v[]` 中直接完成“从上游 128B 线按 `flagThread` 校验接收 + SIMD 归约 + 写入下游 128B 线（含新 `flag`）”，最大化利用 NVLink 128 字节原子事务！',
        'WireWordPerSlice': '编译期常量/计算辅助，表示每个 LL128 切片在线路上实际传输的总 64 位词数（含数据词和 flag 词）。',
        'DataEltPerSlice': '编译期常量/计算辅助，表示每个 LL128 切片承载的有效 `T` 元素个数（去掉 flag 词占用）。',
        'GenericOp': 'LL128 通用高层调度方法：按线程步幅循环切分 `nelem`，串联 `waitSend` → `loadRegsBegin/Finish` → `recvReduceSendCopy` → `storeRegs` → `postRecv/postSend`！',
        'loadRecvConn': '加载第 `i` 个接收连接的 LL128 缓冲基址 `buffs[NCCL_PROTO_LL128]` 与持久步数。',
        'loadRecvSync': '保存接收同步 `head` 指针与缓存步数。',
        'loadSendConn': '加载第 `i` 个发送连接的 LL128 缓冲基址、持久步数与 `head`/`tail`/`connFifo`。',
        'loadSendSync': '保存发送同步指针与缓存步数。',
        'Primitives': '构造函数：初始化线程/Warp 拓扑、`flagThread` 标记、`stepSize`、加载全部连接与用户缓冲指针。',
        '~Primitives': '析构函数：将推进后的最新 `recvStep` / `sendStep` 写回全局 [[ncclConnInfo.step]]。',
        'setDataPtrs': '更新 `userBufs[Input]` 和 `userBufs[Output]` 基址。',
        'moveDataPtrs': '按元素偏移 `delta` 原地平移输入/输出缓冲指针。',
        'send': 'LL128 发送原语：从用户输入 `inpIx` 发送 `eltN` 个元素到下游。',
        'sendFromOutput': 'LL128 从输出缓冲发送原语：从用户输出 `outIx` 发送 `eltN` 个元素到下游。',
        'recv': 'LL128 接收原语：从上游 128B 线接收 `eltN` 个元素写入本地用户输出 `outIx`。',
        'recvReduceSend': 'LL128 接收+与本地输入归约+发送下游三合一原语。',
        'recvReduceCopy': 'LL128 接收+与本地输入归约+写本地输出三合一原语。',
        'copySend': 'LL128 读输入同时落本地输出并发送下游原语。',
        'recvCopySend': 'LL128 接收+落本地输出+转发下游三合一原语。',
        'recvReduceCopySend': 'LL128 接收+与本地输入归约+同时落本地输出并发送下游四合一原语。',
    },
)

# ==============================================================================
# 第五部分：六大集合通信与点对点 Kernel 特化（AllGather / AllReduce / Broadcast / Reduce / ReduceScatter / SendRecv）
# ==============================================================================

# --- 5.1 AllGather (src/device/all_gather.h) ---

N[258] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>',
    zh='AllGather 核函数（Ring · Simple）',
    brief='AllGather 环形 Simple 协议特化：各卡先 copySend 自己的分片，再经 nRanks - 1 步 recvCopySend 绕环集齐全部数据。',
    what=(
        '实现 `AllGather` 的经典环形大带宽路径（`src/device/all_gather.h:87`）：'
        '将每个 rank 的输入按通道切分后，调用 `runRing` 实例化 Simple 协议的 `Primitives`（支持 `DirectWrite` 零拷贝与 `NCCL_NET_DEVICE_UNPACK` 网卡解包）：'
        '第 0 步把自己的本地分片 `directCopySend` 给下家并落盘本地输出；随后 `nRanks - 2` 步持续 `directRecvCopyDirectSend` 边收边传；最后一步 `directRecv` 收尾！'
    ),
    life='由 [[RunWorkBatch.run]] 按 `ncclDevFuncTable[]` 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：根据 `work->netDeviceType` 判断是否启用网卡解包卸载模板分支，调用 `runRing` 以 [[ProtoSimple]] 完成环形 AllGather。'},
)

N[259] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>',
    zh='AllGather 核函数（Ring · LL）',
    brief='AllGather 环形 LL 低延迟协议特化：面向小消息场景，复用 runRing 算法逻辑并绑定 ProtoLL 搬运引擎。',
    what='在 `src/device/all_gather.h:98` 中，直接将 `runRing` 模板实例化为 [[ProtoLL]] 协议，适合几十 KB 以下小张量的极低延迟 AllGather。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL]] 低延迟协议执行环形 AllGather。'},
)

N[260] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>',
    zh='AllGather 核函数（Ring · LL128）',
    brief='AllGather 环形 LL128 协议特化：兼顾 NVLink 低延迟与高带宽，复用 runRing 绑定 ProtoLL128 搬运引擎。',
    what='在 `src/device/all_gather.h:105` 中，将 `runRing` 模板实例化为 [[ProtoLL128]] 协议，适合 NVLink 机内/中等消息 AllGather。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL128]] 协议执行环形 AllGather。'},
)

N[261] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_PAT, NCCL_PROTO_SIMPLE>',
    zh='AllGather 核函数（PAT · Simple）',
    brief='AllGather 并行聚合树（PAT）特化：针对超大规模集群把 Ring 的 O(N) 延迟降至 O(log N)，配合 PatAGAlgorithm 按步拷贝广播。',
    what=(
        '当集群扩展到数千张 GPU 时，传统 Ring AllGather 需要绕 `nRanks - 1` 跳，小中消息延迟线性爆炸！'
        '开启 [[env:NCCL_PAT_ENABLE]] 后，本特化（`src/device/all_gather.h:112`）使用第 6 章的 [[PatAGAlgorithm]] 计算对数树步进序列，'
        '在片上共享内存里流水线生产 `ncclPatStep`，再由工作线程调用 Simple `Primitives` 的 `patCopy()`（`primsModePatAg`）并行完成对数跳 AllGather！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：初始化 [[PatAGAlgorithm]]，由控制 Warp 异步预计算每步 `ncclPatStep` 放入共享环，工作线程通过 `prims.patCopy()` 并行完成对数树 AllGather。'},
)

N[262] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>',
    zh='AllGather 核函数（NVLS · Simple）',
    brief='AllGather NVSwitch 硬件多播（NVLS）特化：节点内用 NVSwitch 硬件多播一次广播给全机 GPU，节点间由多轨道网卡并行收集。',
    what=(
        '在配备 NVSwitch（Hopper / Blackwell）的多机系统上（[[env:NCCL_NVLS_ENABLE]]），本特化（`src/device/all_gather.h:175`）把一个 Block 里的 Warp 拆成多个并发角色组：\n'
        '- **跨机网络组（Head 卡负责）**：通过 `directSend` / `directRecv` 经多轨网卡在节点间收集各节点数据；\n'
        '- **机内 NVLS 多播组**：借助内嵌 `Scatterer` 回调与 `MultimemDsts = 1` 的 Simple `Primitives`，把每个节点的切片通过 NVSwitch 硬件多播地址（`multimem.st`）**一次写操作同时送达本机全部 GPU 显存**！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：划分机内 NVLS 多播 Warp 组与跨机网络 Warp 组，配合内嵌 `Scatterer` 驱动 `prims.directScatter` / `directGather` 完成高带宽 NVLS AllGather。'},
)

N[263] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>::Scatterer',
    zh='AllGather（NVLS）多轨散聚回调仿函数',
    brief='传给 Simple Primitives::ScatterGatherOp 的 NVLS AllGather 专属回调，按多轨道（nRails）与节点边界切分数据并执行多播搬运。',
    what=(
        '在 NVLS AllGather 中，本机每张 Head GPU 负责一条独立网卡轨道（rail），需要把不同节点的数据按全局输出布局精准拼装到多播地址或从输入缓冲提取。'
        '这个局部模板仿函数 `Scatterer`（按 `BcastSendNotRecv` 区分“读输入发多播”还是“收多播落输出”）被传入 `prims.directScatter` / `directGather`，'
        '内部按 `railGridOffset` 和 `chunkSize` 计算跨节点分段并调用 `reduceCopy` 搬运，同时向 `dstSizes[]` 写回每轨实际字节数！'
    ),
    life='作为局部栈对象在 AllGather（NVLS）`run()` 的分块主循环内构造并传入 `Primitives::ScatterGatherOp`。',
    m={
        'work': '指向当前 [[ncclDevWorkColl]] 的指针，提供 `sendbuff`、`recvbuff`、`collnet.count`、`channelLo` 和 `regUsed` 零拷贝标志。',
        'chunkSize': '本通道每次外循环处理的单轨道字节块上限（`ssize_t`）。',
        'railGridOffset': '当前大循环轮次在多轨全局数据网格中的起始字节偏移（`ssize_t`）。',
        'operator': '函数调用运算符 `operator()`：作为 `ScatterGatherOp` 的核心回调，遍历涉及的节点边界切分拷贝片段，填充 `dstSizes[]` 并调用 `reduceCopy` 完成实际多播写或本地落盘。',
    },
)

N[264] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>',
    zh='AllGather 核函数（CollNetDirect · Simple）',
    brief='AllGather CollNet 直连特化：多张同机 GPU 通过多轨并行把数据交给 CollNet/SHARP 网卡，再借机内 P2P 全互联分散给同机各卡。',
    what=(
        '在启用 CollNet（[[env:NCCL_COLLNET_ENABLE]]）但无 NVLS 多播的平台上，本特化（`src/device/all_gather.h:398`）利用第 5 章的 [[ncclDirect]] 拓扑，'
        '把同机 GPU 按轨道分组：发送端把本卡数据交给本机网卡 Head 经 CollNet 交换机做跨机 AllGather，接收端再通过嵌套 `Scatterer` 经机内 NVLink P2P 高速发散到同机其他所有 GPU 的输出缓冲！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按 [[ncclDirect]] 划分跨机网卡与机内发散 Warp 组，配合内嵌 `Scatterer` 驱动 `prims.directScatter` / `directGather` 完成 CollNet Direct AllGather。'},
)

N[265] = dict(
    expect='RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>::Scatterer',
    zh='AllGather（CollNetDirect）多轨散聚仿函数',
    brief='传给 Simple Primitives::ScatterGatherOp 的 CollNetDirect AllGather 回调，负责把跨机 AllGather 轨道数据与机内各卡缓冲按偏移精准拷贝。',
    what=(
        '与 NVLS 版 `Scatterer` 思路类似，但读取的是 `ncclShmem.channel.collnetDirect`（[[ncclDirect]]）的多轨头信息 `nHeads`/`headRank`，'
        '在 `BcastSendNotRecv` 为真时将本轨道跨机收集结果发散到机内其他 GPU，为假时则把本地及他轨数据按节点偏移落盘到输出缓冲！'
    ),
    life='作为局部栈对象在 AllGather（CollNetDirect）`run()` 中构造并传入 `ScatterGatherOp`。',
    m={
        'work': '指向当前 [[ncclDevWorkColl]] 的指针，提供用户收发缓冲与每卡元素数 `collnet.count`。',
        'chunkSize': '本通道单轮处理的字节块大小上限（`ssize_t`）。',
        'railGridOffset': '当前轮次在多轨全局数据网格中的起始字节偏移（`ssize_t`）。',
        'operator': '函数调用运算符 `operator()`：按 `collnetDirect` 轨道拓扑切分节点片段、填写 `dstSizes[]` 并调用 `reduceCopy` 执行搬运。',
    },
)

# --- 5.2 AllReduce (src/device/all_reduce.h) ---

N[266] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>',
    zh='AllReduce 核函数（Ring · Simple）',
    brief='AllReduce 最经典的双圈环形 Simple 协议特化：第一圈 Reduce-Scatter 归约分片，第二圈 AllGather 广播全量结果，带宽利用率逼近硬件极限。',
    what=(
        '这是大模型训练中出镜率最高的核心核函数之一（`src/device/all_reduce.h:233`）！'
        '在 `runRing` 中，每一大块数据走完 **2 圈（`2 * nRanks - 2` 步）**：\n'
        '1. **Reduce-Scatter 阶段**：先 `send` 自己分片，再经 `nRanks - 2` 步 `recvReduceSend` 边收边加边传，第 `nRanks - 1` 步 `recvReduceCopySend` 算出完整归约分片并落盘本地输出；\n'
        '2. **AllGather 阶段**：再经 `nRanks - 2` 步 `recvCopySend` 把完整归约分片绕环广播，最后一步 `recv` 收尾！支持 Simple 协议及网卡解包卸载分支。'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按是否启用 `NCCL_NET_DEVICE_UNPACK` 选择对应 `runRing` 实例，以 [[ProtoSimple]] 完成双圈环形 AllReduce。'},
)

N[267] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_TREE, NCCL_PROTO_SIMPLE>',
    zh='AllReduce 核函数（Tree · Simple）',
    brief='AllReduce 树形 Simple 协议特化：按数据规模自动选择纯上下行树或 Split（一半 Warp 专管上行归约、一半专管下行广播）流水线树。',
    what=(
        '在多机中大规模场景下，Ring 的 `2N` 跳延迟偏高；Tree 算法借助第 5 章的双二叉树 [[ncclTree]] 把延迟压到 **O(log N)**！'
        '本特化（`src/device/all_reduce.h:241`）在 `runTreeUpDown`（小/中块先全块上行归约再全块下行广播）与 `runTreeSplit`（把 Block 内 Warp 拆成两个并发 [[ncclShmemGroup]] 同时做上行规约和下行广播，彻底打满双向链路！）之间智能切换。'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：根据块大小与工作参数，以 [[ProtoSimple]] 调度 `runTreeUpDown` 或双向并发的 `runTreeSplit` 完成树形 AllReduce。'},
)

N[268] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>',
    zh='AllReduce 核函数（CollNetDirect · Simple）',
    brief='AllReduce CollNet 直连特化：同机 GPU 先经 P2P 汇聚到多条网卡 Head，再由交换机 SHARP 硬件完成跨机归约并回传广播。',
    what=(
        '面向支持 SHARP 在网归约的多网卡服务器（`src/device/all_reduce.h:252`）：'
        '将 Block 内线程组拆成 **4 类角色** 流水线协同——机内接收归约送网卡（`DirectRecvReduceSend`）、网卡上行发交换机、交换机下行收结果，以及把归约结果经机内 P2P 广播回同机所有 GPU！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按 [[ncclDirect]] 拓扑划分机内归约、跨机 CollNet 收发与机内广播线程组，驱动 Simple `Primitives` 完成硬件在网归约 AllReduce。'},
)

N[269] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>',
    zh='AllReduce 核函数（NVLS · Simple）',
    brief='AllReduce NVSwitch 硬件多播（NVLS）特化：单机直接靠 Hopper multimem 一条指令完成全机归约+广播；多机则叠加 CollNet SHARP 跨机归约！',
    what=(
        'Hopper / Blackwell NVSwitch 系统的终极杀器（`src/device/all_reduce.h:388`）：\n'
        '- **单机模式（`nNodes == 1`）**：每个 GPU 只负责 `1/nHeads` 的数据切片，调用 `MultimemSrcs=1, MultimemDsts=1` 的 Simple `Primitives`，通过 `multimem.ld_reduce` 直接让 NVSwitch 硬件算完所有卡的和，再用 `multimem.st` 一次性广播回所有卡显存——**一步到位，零中转拷贝**！\n'
        '- **多机模式（`nNodes > 1`）**：增加跨机 CollNet 线程组，把 NVSwitch 算出的节点内局部和直接发往 SHARP 交换机做全集群归约，收回后再多播回本机全部 GPU！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按单机/多机模式配置 NVLS 多播归约线程组与可选 CollNet 跨机组，利用 `Multimem` 硬件指令极速完成 AllReduce。'},
)

N[270] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_NVLS_TREE, NCCL_PROTO_SIMPLE>',
    zh='AllReduce 核函数（NVLS-Tree · Simple）',
    brief='AllReduce NVLS + 跨机 Tree 混合特化：节点内用 NVSwitch 硬件多播归约/广播，节点间用传统网卡按双二叉树（Tree）互联，无需 SHARP 交换机！',
    what=(
        '如果集群有 NVSwitch（支持 NVLS）但跨机交换机不支持 SHARP CollNet，本特化（`src/device/all_reduce.h:521`）就是最佳方案！'
        'Block 内拆成 **3 个并发 Warp 组**：第 1 组负责 NVLS 硬件多播取机内归约和并广播最终结果；第 2 组负责节点间 Tree 上行接收并继续上送；第 3 组负责节点间 Tree 下行接收并向下广播，把 NVSwitch 与跨机 IB 带宽双双打满！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：并行调度机内 NVLS 多播组与跨机 `nvls.treeUp/treeDown` 树形上下行组，完成无 SHARP 依赖的多机 NVLS-Tree AllReduce。'},
)

N[271] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_COLLNET_CHAIN, NCCL_PROTO_SIMPLE>',
    zh='AllReduce 核函数（CollNetChain · Simple）',
    brief='AllReduce CollNet 链式聚合特化：机内 GPU 沿链条逐跳归约到顶卡后上送 SHARP 交换机，再沿链条逐跳广播回本机各卡。',
    what=(
        '在机内并非全互联（如双链/环形 PCIe 或老一代 NVLink 拓扑）但跨机支持 CollNet/SHARP 时，本特化（`src/device/all_reduce.h:629`）沿 `ncclShmem.channel.collnetChain` 链条划分上下行两个并发 Warp 组：'
        '上行组把整机数据一路累加到链表顶端的代理卡发往交换机；下行组从交换机收回全局结果沿链条传回每一张卡！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：沿 `collnetChain` 链表划分上行归约组与下行广播组，驱动 Simple `Primitives` 完成链式 CollNet AllReduce。'},
)

N[272] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>',
    zh='AllReduce 核函数（Ring · LL）',
    brief='AllReduce 环形 LL 低延迟协议特化：面向极小消息，复用双圈 runRing 并绑定 ProtoLL 搬运引擎。',
    what='在 `src/device/all_reduce.h:755` 中，以 [[ProtoLL]] 协议实例化 `runRing`，用于小消息低延迟环形 AllReduce。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL]] 执行环形 AllReduce。'},
)

N[273] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_TREE, NCCL_PROTO_LL>',
    zh='AllReduce 核函数（Tree · LL）',
    brief='AllReduce 树形 LL 低延迟协议特化：多机小消息延迟冠军组合（O(log N) 树跳数 × LL 内联 flag 零同步往返）。',
    what='在 `src/device/all_reduce.h:762` 中，以 [[ProtoLL]] 实例化 `runTreeSplit`，是大集群极小消息（如几 KB 梯度/标量同步）延迟最低的 AllReduce 路径！',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runTreeSplit` 以 [[ProtoLL]] 执行双向并发树形 AllReduce。'},
)

N[274] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>',
    zh='AllReduce 核函数（Ring · LL128）',
    brief='AllReduce 环形 LL128 协议特化：在 NVLink 环境下以 93.75% 有效带宽兼顾低延迟执行双圈环形 AllReduce。',
    what='在 `src/device/all_reduce.h:769` 中，以 [[ProtoLL128]] 实例化 `runRing`，广泛用于机内 NVLink 中等尺寸张量的 AllReduce。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL128]] 执行环形 AllReduce。'},
)

N[275] = dict(
    expect='RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_TREE, NCCL_PROTO_LL128>',
    zh='AllReduce 核函数（Tree · LL128）',
    brief='AllReduce 树形 LL128 协议特化：结合 O(log N) 双二叉树与 128 字节原子线的高效中消息多机 AllReduce。',
    what='在 `src/device/all_reduce.h:776` 中，以 [[ProtoLL128]] 实例化 `runTreeSplit`，适用于支持 LL128 的多机中等尺寸 AllReduce。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runTreeSplit` 以 [[ProtoLL128]] 执行双向并发树形 AllReduce。'},
)

# --- 5.3 Broadcast (src/device/broadcast.h) ---

N[276] = dict(
    expect='RunWorkColl<ncclFuncBroadcast, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>',
    zh='Broadcast 核函数（Ring · Simple）',
    brief='Broadcast 环形流水线 Simple 协议特化：根节点作为源头 copySend 发出，中间节点 recvCopySend 边落盘边接力，末节点 recv 收尾。',
    what=(
        '实现大消息 `Broadcast` 的环形流水线路径（`src/device/broadcast.h:65`）：'
        '把整块数据切成许多小 chunk 沿 [[ncclRing]] 顺序接力——根节点（`rank == root`）发完第 1 块立刻发第 2 块，同时下家正把第 1 块传给下下家，形成满载流水线！支持 `NCCL_NET_DEVICE_UNPACK` 网卡解包分支。'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：根据是否启用网卡解包选择对应 `runRing` 实例，以 [[ProtoSimple]] 完成环形流水线 Broadcast。'},
)

N[277] = dict(
    expect='RunWorkColl<ncclFuncBroadcast, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>',
    zh='Broadcast 核函数（Ring · LL）',
    brief='Broadcast 环形流水线 LL 低延迟协议特化，适合小消息广播。',
    what='在 `src/device/broadcast.h:73` 中，以 [[ProtoLL]] 实例化 `runRing`，用于小尺寸张量的极速广播。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL]] 执行环形 Broadcast。'},
)

N[278] = dict(
    expect='RunWorkColl<ncclFuncBroadcast, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>',
    zh='Broadcast 核函数（Ring · LL128）',
    brief='Broadcast 环形流水线 LL128 协议特化，兼顾 NVLink 低延迟与高带宽广播。',
    what='在 `src/device/broadcast.h:80` 中，以 [[ProtoLL128]] 实例化 `runRing`，用于中等尺寸张量的高效广播。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL128]] 执行环形 Broadcast。'},
)

# --- 5.4 Reduce (src/device/reduce.h) ---

N[323] = dict(
    expect='RunWorkColl<ncclFuncReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>',
    zh='Reduce 核函数（Ring · Simple）',
    brief='Reduce 环形流水线 Simple 协议特化：起点（root 下家）send 发出，中间节点 recvReduceSend 沿途累加，根节点 recvReduceCopy 最终落盘。',
    what=(
        '与 Broadcast 正好方向相反（`src/device/reduce.h:57`）：沿 [[ncclRing]] 从 `root` 的下一跳开始 `send` 原始数据，'
        '沿途每个中间节点通过 `recvReduceSend` 把上游传来的部分和与自己本地输入相加再传给下家，最后到达 `root` 节点调用 `recvReduceCopy` 加上自己的输入并落盘到用户输出！支持网卡解包卸载分支。'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按是否启用网卡解包选择对应 `runRing` 实例，以 [[ProtoSimple]] 完成环形流水线 Reduce。'},
)

N[324] = dict(
    expect='RunWorkColl<ncclFuncReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>',
    zh='Reduce 核函数（Ring · LL）',
    brief='Reduce 环形流水线 LL 低延迟协议特化，面向小消息归约到单根。',
    what='在 `src/device/reduce.h:65` 中，以 [[ProtoLL]] 实例化 `runRing`，用于小消息极低延迟 Reduce。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL]] 执行环形 Reduce。'},
)

N[325] = dict(
    expect='RunWorkColl<ncclFuncReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>',
    zh='Reduce 核函数（Ring · LL128）',
    brief='Reduce 环形流水线 LL128 协议特化，兼顾低延迟与 NVLink 高带宽归约。',
    what='在 `src/device/reduce.h:72` 中，以 [[ProtoLL128]] 实例化 `runRing`，用于中等消息高效 Reduce。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL128]] 执行环形 Reduce。'},
)

# --- 5.5 ReduceScatter (src/device/reduce_scatter.h) ---

N[417] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>',
    zh='ReduceScatter 核函数（Ring · Simple）',
    brief='ReduceScatter 环形 Simple 协议特化：相当于 AllReduce Ring 的前半圈，各卡绕环累加后各自只保留属于自己的 1/N 完整归约分片。',
    what=(
        '在 ZeRO / FSDP / 张量并行大模型训练中高频使用的核心原语（`src/device/reduce_scatter.h:59`）：'
        '每个 chunk 只需绕环 **1 圈（`nRanks - 1` 步）**——第 0 步 `send`，中间 `nRanks - 2` 步 `recvReduceSend` 边收边加边传，最后一步 `recvReduceCopy` 恰好把归属本卡的那份完整规约结果写入输出！支持网卡解包卸载分支。'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按是否启用网卡解包选择对应 `runRing` 实例，以 [[ProtoSimple]] 完成环形 ReduceScatter。'},
)

N[418] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>',
    zh='ReduceScatter 核函数（Ring · LL）',
    brief='ReduceScatter 环形 LL 低延迟协议特化，面向小消息归约分片。',
    what='在 `src/device/reduce_scatter.h:67` 中，以 [[ProtoLL]] 实例化 `runRing`，用于小尺寸 ReduceScatter。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL]] 执行环形 ReduceScatter。'},
)

N[419] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>',
    zh='ReduceScatter 核函数（Ring · LL128）',
    brief='ReduceScatter 环形 LL128 协议特化，面向 NVLink 中等尺寸高效归约分片。',
    what='在 `src/device/reduce_scatter.h:74` 中，以 [[ProtoLL128]] 实例化 `runRing`，用于中等尺寸 ReduceScatter。',
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：调用 `runRing` 以 [[ProtoLL128]] 执行环形 ReduceScatter。'},
)

N[420] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_PAT, NCCL_PROTO_SIMPLE>',
    zh='ReduceScatter 核函数（PAT · Simple）',
    brief='ReduceScatter 并行聚合树（PAT）特化：将大规模集群 ReduceScatter 延迟从 O(N) 降至 O(log N)，配合 PatRSAlgorithm 按步执行 patReduce。',
    what=(
        '与 AllGather PAT 镜像配对（`src/device/reduce_scatter.h:81`）：开启 [[env:NCCL_PAT_ENABLE]] 后，'
        '使用第 6 章的 [[PatRSAlgorithm]] 异步计算对数树规约步骤 `ncclPatStep` 放入片上共享环，工作线程通过 Simple `Primitives` 的 `patReduce()`（`primsModePatRs`）在 O(log N) 步内完成全集群归约分片！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：初始化 [[PatRSAlgorithm]] 并由控制 Warp 异步填充 `ncclPatStep`，工作线程调用 `prims.patReduce()` 完成对数树 ReduceScatter。'},
)

N[421] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>',
    zh='ReduceScatter 核函数（NVLS · Simple）',
    brief='ReduceScatter NVSwitch 硬件多播（NVLS）特化：机内由 NVSwitch multimem 硬件一次完成归约读取，多机再经多轨网卡聚合分片。',
    what=(
        '在 NVSwitch 系统上执行高速 `ReduceScatter`（`src/device/reduce_scatter.h:144`）：'
        '借助 `MultimemSrcs = 1` 的 Simple `Primitives` 与内嵌 `Scatterer` 回调，先通过 NVSwitch 硬件多播归约指令一次性算出本机所有 GPU 对应切片的局部和，再视单机/多机直接落盘或通过多轨跨机网络汇入目标节点输出！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：划分机内 NVLS 多播归约组与跨机网络组，配合内嵌 `Scatterer` 驱动 `prims.directScatter` / `directGather` 完成 NVLS ReduceScatter。'},
)

N[422] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>::Scatterer',
    zh='ReduceScatter（NVLS）多轨散聚回调仿函数',
    brief='传给 Simple Primitives::ScatterGatherOp 的 NVLS ReduceScatter 回调，按轨道与元素个数 chunkCount 切分并执行多播归约汇聚。',
    what=(
        '按模板参数 `ReduceSendNotRecv` 区分两个方向：'
        '发送方向把本地/多播归约切片送到对应轨道的目标节点；接收方向则把各轨道收到的局部和与本地做最终归约写入用户输出缓冲！'
    ),
    life='作为局部栈对象在 ReduceScatter（NVLS）`run()` 循环中构造并传入 `ScatterGatherOp`。',
    m={
        'work': '指向当前 [[ncclDevWorkColl]] 的指针，提供输入输出缓冲、`collnet.count` 与 `regUsed` 零拷贝标志。',
        'chunkCount': '本通道单轮处理的单轨道元素个数上限（`int`，注意此处按元素个数而非字节数计数）。',
        'railGridOffset': '当前大循环轮次在多轨元素网格中的起始元素偏移（`ssize_t`）。',
        'operator': '函数调用运算符 `operator()`：按 `nvls` 轨道边界切分片段、填写 `dstSizes[]` 并调用 `reduceCopy` 执行多播归约读取或落盘。',
    },
)

N[423] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>',
    zh='ReduceScatter 核函数（CollNetDirect · Simple）',
    brief='ReduceScatter CollNet 直连特化：同机 GPU 先经机内 P2P 按多轨归约到各网卡 Head，再经 CollNet 交换机跨机归约分片落盘。',
    what=(
        '在支持 CollNet Direct（[[ncclDirect]]）的多机平台上（`src/device/reduce_scatter.h:351`），'
        '各卡先通过内嵌 `Scatterer` 把不同轨道切片归约到对应本机 Head 卡，再由各 Head 卡并行经 CollNet 交换机完成跨机 ReduceScatter！'
    ),
    life='由 [[RunWorkBatch.run]] 派发执行单个 [[ncclDevWorkColl]]。',
    m={'run': '设备执行入口：按 [[ncclDirect]] 划分机内归约发送与跨机 CollNet 接收线程组，配合内嵌 `Scatterer` 完成 CollNet Direct ReduceScatter。'},
)

N[424] = dict(
    expect='RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>::Scatterer',
    zh='ReduceScatter（CollNetDirect）多轨散聚回调仿函数',
    brief='传给 Simple Primitives::ScatterGatherOp 的 CollNetDirect ReduceScatter 回调，按轨道切分机内归约发送与跨机落盘片段。',
    what=(
        '按 `ReduceSendNotRecv` 区分机内多轨归约发往 Head 还是跨机归约后回写目标卡，读取 `ncclShmem.channel.collnetDirect` 轨道配置并驱动 `reduceCopy` 完成实际计算与搬运！'
    ),
    life='作为局部栈对象在 ReduceScatter（CollNetDirect）`run()` 中构造并传入 `ScatterGatherOp`。',
    m={
        'work': '指向当前 [[ncclDevWorkColl]] 的指针。',
        'chunkSize': '本通道单轮处理的单轨道元素块大小上限（`int`）。',
        'railGridOffset': '当前轮次在多轨全局网格中的起始偏移（`ssize_t`）。',
        'operator': '函数调用运算符 `operator()`：按 `collnetDirect` 轨道拓扑切分节点片段、填写 `dstSizes[]` 并调用 `reduceCopy` 执行归约搬运。',
    },
)

# --- 5.6 SendRecv 点对点批处理 (src/device/sendrecv.h) ---

N[425] = dict(
    expect='RunWorkBatch<ncclFuncSendRecv, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>',
    zh='SendRecv 点对点并发批处理核函数',
    key=True,
    brief='RunWorkBatch 针对点对点通信（ncclSend / ncclRecv / AlltoAll）的专属特化：把一个 Thread Block 里的多个 Warp 动态拆给同一批次内并发的多条收发流！',
    what=(
        '用户用 `ncclGroupStart() ... ncclSend/ncclRecv ... ncclGroupEnd()` 一次提交几十条并发点对点通信（比如 MoE 大模型的 `AlltoAll`）时，'
        '第 4 章 [[ncclKernelPlanner]] 会把同一通道上最多 16 组收发对打包成一批 [[ncclDevWorkP2p]] 塞进 [[ncclShmemData.workStorage]]。\n\n'
        '不同于集合通信“全 Block 一起干 1 个 work”，`RunWorkBatch` 的 SendRecv 特化（`src/device/sendrecv.h:12`）非常聪明：\n'
        '1. **0 号 Warp 快速分活**：先由 Warp 0 的 32 个线程并行算出本通道在每条 `work[0..15]` 上该干哪一段字节偏移，并把“哪些 work 有 Send、哪些有 Recv”用 `__ballot_sync` 压成两个 16 位掩码存入 [[Shared]]；\n'
        '2. **按流动态切分 Warp**：根据当前活跃的总 Send 流数 + Recv 流数，把整个 Block 的 Warp 均匀分配给每一条并发 Send（调 `runSend`）和 Recv（调 `runRecv`），每条流可以各自独立选择 `Simple` 或 `LL` 协议（小消息自动走 [[env:NCCL_P2P_LL_THRESHOLD]] 低延迟路径！），实现单 Block 内极高并发吞吐！'
    ),
    life='由 `ncclDevFuncTable[]` 针对 `ncclFuncSendRecv` 批次直接调度执行。',
    analogy='就像邮局综合大厅同时来了 8 个寄件窗口和 8 个取件窗口的活：大堂经理（Warp 0）先快速点名统计出哪些窗口有业务写上小黑板（[[Shared]]），然后把大厅里 16 个营业员（Warp）均匀派驻到有业务的窗口同时并行办理！',
    m={
        'runSend': '单条点对点发送执行模板（按 `Proto` 实例化为 `ProtoSimple` 或 `ProtoLL`，支持 `runSend` 单向发送给目标 `peer`；特殊情况下若 `peer == myRank` 则直接做本卡显存 `reduceCopy` 自拷贝！）。',
        'runRecv': '单条点对点接收执行模板（按 `Proto` 实例化为 `ProtoSimple` 或 `ProtoLL`，支持普通接收、P2P Direct 零拷贝接收及 `NCCL_NET_DEVICE_UNPACK` 网卡硬件解包！）。',
        'run': '批次总调度入口：由 Warp 0 并行计算各 [[ncclDevWorkP2p]] 的通道分片并写入 [[Shared]] 掩码，再按活跃收发流总数把 Block 内所有 Warp 均分给对应的 `runSend` 和 `runRecv` 并发执行！',
    },
)

N[426] = dict(
    expect='Shared',
    zh='SendRecv 块内活跃流位掩码',
    brief='定义在 SendRecv RunWorkBatch::run() 内部的片上共享内存小结构，用两个 32 位位掩码记录本通道在当前批次中哪些 P2P 工作项有待发/待收任务。',
    what=(
        '在 `src/device/sendrecv.h:56`，为了避免整个 Block 里所有 Warp 重复执行昂贵的 64 位整数除法去算“本通道负责每条 [[ncclDevWorkP2p]] 的哪一段”，'
        'NCCL 只让 **0 号 Warp** 的前 16 个 lane 算所有 `work[0..15]` 的 Recv 分片、后 16 个 lane 算所有 Send 分片，'
        '再用一条 `__ballot_sync(~0u, hasWork)` 指令把 32 个布尔结果瞬间压成 1 个 32 位整数，高 16 位存进 `workSendMask`，低 16 位存进 `workRecvMask` 放进 Warp 0 的共享暂存区，'
        '其余全部 Warp 同步后用 `__popc`（数 1 的个数）和位扫描一纳秒就能领到属于自己的那条 Send 或 Recv 任务！'
    ),
    life='映射在 `ncclScratchForWarp(0)` 片上共享内存暂存区中，仅在 `SendRecv` 单批次 `run()` 执行期间有效。',
    m={
        'workSendMask': '发送活跃位掩码（`uint32_t`，实际使用低 16 位，`mask 右移 16` 得出）：第 `w` 位为 `1` 表示当前通道在 `works[w]` 上有非空的 Send 发送分片需要分配 Warp 执行。',
        'workRecvMask': '接收活跃位掩码（`uint32_t`，实际使用低 16 位，`mask & 0xffff` 得出）：第 `w` 位为 `1` 表示当前通道在 `works[w]` 上有非空的 Recv 接收分片需要分配 Warp 执行。',
    },
)
