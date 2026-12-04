# PAT 的步骤与 RMA、GIN 的源码入口

沿用 [Ring 逐跳章](02-ring.md#rank-addresses) 中的段内下标 1，逐步看 PAT 怎样执行 AllGather 和 ReduceScatter。

<a id="collnet-direct-layout"></a>

原地址算例见 [CollNetDirect 的普通与注册布局](13-host-device-data-split.md#collnet-direct-data-layout)、[单节点与多节点 NVLS](13-host-device-data-split.md#nvls-data-layout)、[NVLSTree 的尾圈与树上通信](13-host-device-data-split.md#nvls-tree-data-layout)。

<a id="pat-step-trace"></a>

## PAT：相同的四个 rank，通过 step 描述符选择不同方向

默认 PAT_ENABLE=2 时，至少需要 SM60；多 rank/节点要求多节点和可用 NVLS，默认还要求 host 类型的网络设备。one-RPN 指每节点一个 rank。该情况下，专用线程算出一条 ncclPatStep，工作线程按描述符执行 patCopy 或 patReduce，再释放共享槽。描述符里的 recvDim/sendDim 是维度，负值表示这个方向没有网络 peer；inpIx/outIx 是输入/输出元素下标，具体是否读写取决于角色。postRecv/postSend 决定何时向 peer 发布进度；last=2 表示生成器结束。[启用条件](../../src/tuning/pat.cc#L15) · [描述符](../../src/include/collectives.h#L372) · [生成与执行](../../src/device/all_gather.h#L146) · [接收、发送角色](../../src/device/prims_simple.h#L1302)

沿用 [Ring 逐跳算例](02-ring.md#rank-addresses) 的全局 rank 2、每段 4 个 FP32、段内下标 1。这里改为四节点、每节点一 rank，给调度生成器通道区间 [1,2)、chunkCount=1、stepSize=4 B、stepDepth=8。下表是直接运行本版 PatAGAlgorithm 和 PatRSAlgorithm 的 host 函数所得到的有效步骤，维度和下标按生成顺序列出。表中 — 表示维度为 -1。

|次序|AG 收维度 → 发维度|AG inpIx / outIx|RS 收维度 → 发维度|RS inpIx / outIx|
|---:|---|---|---|---|
|0|— → 1|1 / 9|— → 0|5 / 0|
|1|— → 0|1 / 9|— → 0|13 / 0|
|2|1 → 0|1 / 1|0 → 1|1 / 1|
|3|0 → —|0 / 13|1 → —|9 / 1|
|4|0 → —|0 / 5|0 → —|9 / 1|

例如 AG 的次序 3、4 都只有接收维度，此时 outIx=13、5 对应全局段 3 和 1；两个操作的 inpIx 字段为 0 不意味着要从用户输入的第 0 个元素发送。RS 最后的 outIx=1 仍是短输出中的位置。检查程序覆盖 2–8 ranks、所有 rank、两种区间，共 140 条生成器轨迹，包含非 2 的幂和尾块。[AG 生成](../../src/include/collectives.h#L796) · [RS 生成](../../src/include/collectives.h#L522) · [RS 工作线程](../../src/device/reduce_scatter.h#L111)

每节点多个 rank 时，PAT 调度器接收的身份改成 node/nNodes，段距改为 `patCount=count*localRanks`；例如两节点、每节点四 rank、count=4，则此处段距为 16。AllGather 同时有本地 NVLS gather 工作组，ReduceScatter 则先通过本地 NVLS 归约组供给跨节点 PAT 工作者。按单 rank/节点的 peer 表推算这一分支会漏掉本地阶段。[AG 多 rank/节点](../../src/device/all_gather.h#L189) · [RS 多 rank/节点](../../src/device/reduce_scatter.h#L154)

<a id="rma-gin-paths"></a>

## RMA 与 GIN 从哪些入口开始？

|从用户侧看到的入口|下一步读哪里|需要跟踪的数据|
|---|---|---|
|ncclPutSignal / ncclSignal|API 构造请求，进入 host RMA 的窗口、初始化和 peer 参数检查，再按后端排队。[PutSignal](../../src/collectives.cc#L425) · [校验](../../src/enqueue/enqueue.cc#L3036) · [代理描述符](../../src/rma/rma_proxy_launch.cc#L29)|窗口内偏移、目的 peer、signal、ctx|
|设备侧 GIN|从通信器建立后端连接，按 backend 管理监听、连接与进度。[连接](../../src/gin/gin_host.cc#L93) · [进度线程](../../src/gin/gin_host.cc#L57)|GIN backend、device communicator、连接上下文|

对称内核与复制引擎见[特殊执行路径](13-host-device-data-split.md#other-paths)。[对称内核预处理](../../src/enqueue/enqueue.cc#L485)会考虑窗口、策略和任务信息。[复制引擎 AllGather](15-copy-engine-allgather.md)有独立的分流和寻址算例。
