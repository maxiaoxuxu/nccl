# 复制引擎怎样完成 AllGather：从一个发送地址到四张卡的接收槽位

版本为 NCCL 2.32.6（上游提交 `ad2d192c`）。主例使用四张 GPU，每张卡一个 rank，整个通信器属于同一个可直接访问显存的通信组。调用链按默认 `NCCL_ENQUEUE_REARCH_ENABLE=0` 追踪。以下数字是按源码计算的示例；“一条复制”指 NCCL 提交的一条数据复制描述，硬件可以将它分解成多次传输。

## 1. 先分清通信成员、访问方式和执行硬件

| 名词与源码写法 | 用例子说明它的作用 |
|---|---|
| 通信器（communicator，`comm`）、成员编号（rank） | 通信器记录本次通信有哪些成员。四卡例中成员编号为 0、1、2、3。AllGather 按这个编号排列结果；一个进程也可以管理多个 rank。 |
| 可通过读写指令访问的通信组（Load/Store Accessible team，LSA team） | 组内 GPU 可以通过已建立的地址映射访问其他成员的相应显存。组内编号 `lsaTeamSelf` 用于选槽位；`lsaTeamRankList` 可把组内编号对应到通信器 rank。这个组还定义了域内 CE 同步需要等待哪些成员。 |
| 对称窗口（symmetric window，`recvWin`） | 各 rank 一起为相应内存区域建立登记关系。给定窗口、目标成员和字节偏移，NCCL 可以求出本卡可使用的目标地址。各进程的用户指针数值可以不同。 |
| 复制引擎（Copy Engine，CE） | GPU 上负责搬运数据的硬件。NCCL 在主机侧算地址、长度，向 CUDA 提交异步复制；源码并不填写物理引擎编号。 |
| 流式多处理器（Streaming Multiprocessor，SM）、线程块（Cooperative Thread Array，CTA） | 常规 NCCL 通信 kernel 会在 SM 上运行一批线程块。零线程块策略 `NCCL_CTA_POLICY_ZERO` 让符合条件的操作优先选择无需启动 NCCL 通信线程块的实现，给同时运行的计算 kernel 留出 SM 执行资源。复制仍会使用显存和互连带宽。 |
| CUDA 执行流（stream）、CUDA Graph 捕获（capture） | 执行流承载先后依赖，例如先等待、再复制、最后通知。捕获把这些操作记录成以后可重复执行的图，因此同步标志还要支持多次重放。 |
| 单播（unicast）、组播（multicast） | 单播地址对应一个目标 GPU。组播地址把同一个写入映射到一组 GPU 同一窗口偏移。前者可逐个选目标，后者可将同一份数据写给全组。 |
| 单边远程内存访问（one-sided Remote Memory Access，RMA） | 发起者指定目标 rank、窗口、偏移，主动写入对端。目标可以事先参加窗口注册、事后等待完成；每一次写入都无需配一条接收请求。 |
| 网络代理（RMA proxy）、信号（signal） | 网络代理负责推进跨网络的远端写。信号是描述写入进度的状态，接收方可等到信号再使用该块数据。 |

**NCCL 怎么建 LSA team？** `initLsaDomainData()` 先建立可访问域的成员列表，依据条件使用本节点成员、多节点 NVLink 的互连子组（clique）成员，或同一 fabric 集群标识的成员。`computeLsaTeamSize()` 再求统一的组大小。普通分支按连续 rank 中属于同一 NCCL 节点的区段长度取最大公约数，并纳入 `NCCL_LSA_TEAM_SIZE` 的设置。特殊分支在 `p2pCrossClique` 成立且单一 NVLink 域覆盖整个通信器时直接使用 `comm->nRanks`。最后 `lsaTeamSelf = comm->rank % lsaTeamSize`。例如两个节点分别持有连续的 0～3 和 4～7 号 rank，普通分支取默认配置时组大小为 4，通信器 rank 5 的组内编号为 1。你的“16 台 × 8 卡”需以实际分组为准，物理卡数不能代替这个判断。[域成员与组大小](../../src/dev_runtime.cc#L144-L205) · [组内编号与成员表](../../src/dev_runtime.cc#L219-L249)

**单边写怎样工作？** 假设 rank 1 要给 rank 3 写 4096 字节。应用先登记窗口。随后 rank 1 调用 `ncclPutSignal()`，用 `localbuff` 指定源地址，`peer=3`、`peerWin`、`peerWinOffset` 指定目标；需要通知时选用相应 signal。rank 3 不用为这 4096 字节匹配一次 `ncclRecv()`，可以通过 `ncclWaitSignal()` 安排后续读取。普通单边任务按目标是否在 LSA team 中进入 CE 或代理队列，CE 的带信号写路径先提交数据、后提交信号。下文的域内 AllGather 则要求通信器所有 rank 一起调用，内部直接构造复制和屏障，不会为每一块数据调用公共 `ncclPutSignal()`。[单边接口](../../src/collectives.cc#L425-L505) · [选择后端](../../src/rma/rma.cc#L250-L268) · [数据和信号的先后关系](../../src/rma/rma_ce.cc#L390-L405)

## 2. 为什么选 AllGather 来讲？哪些集合通信适合复制引擎？

上一个例子选 AlltoAll，是因为可以从两个偏移看清数据交换：发送方按目标编号取不同块，目标端按来源编号放块。要讲清复制引擎，AllGather 更有代表性：每个 rank 只有一块源数据，要求所有成员获得它；同一份输入既可逐卡单播，也可一次组播，跨网络还有分层实现。

| 集合通信 | 所有 rank 在一个 LSA team | 跨网络的分层 CE | 适用原因或实现边界 |
|---|---|---|---|
| 全员收集（AllGather） | 支持 | 支持 | 每个 rank 向所有成员贡献相同的一块输入。可演示原地、单播、组播与网络分层。 |
| 全员交换（AlltoAll） | 支持 | 支持 | 每个 rank 给不同目标发送不同数据，域内路径为这些不同源块建立单独的目标地址。 |
| 汇集到根（Gather） | 支持 | 此分支未实现 | 所有 rank 都往同一个根成员写数据，各占不同接收槽。 |
| 从根分发（Scatter） | 支持 | 此分支未实现 | 根成员把不同源块写给不同目标，其余成员参与同步。 |
| 广播（Broadcast） | 此分支未实现 | 此分支未实现 | 语义上可以复制，但 2.32.6 的 CE collective 分派表没有公共 Broadcast 操作。分层 AllGather 内部使用广播步骤是另一回事。 |
| 全员归约（AllReduce）、归约后分发（ReduceScatter）、归约到根（Reduce） | 此分支未实现 | 此分支未实现 | 除搬运外还要对多个输入执行求和、最大值等运算。2.32.6 的 CE collective 没有实现这些操作。 |

如果目标是让通信与计算重叠，优先看工作负载中本来就有的上述四种搬运操作；消息大小、同步开销、互连带宽和计算竞争决定实际收益。不能仅凭“支持 CE”判断哪个最快。[四种域内实现的准入](../../src/ce_coll.cc#L175-L216) · [分层准入](../../src/ce_coll.cc#L888-L941) · [最终分派](../../src/ce_coll.cc#L2542-L2582)

## 3. 图一：四卡 AllGather 最终写到哪些字节？

每个 rank 调用 `ncclAllGather(sendbuff, recvbuff, 1024, ncclFloat32, comm, stream)`。每个元素 4 字节，一份输入为 4096 字节（4 KiB），每张卡都准备 16384 字节的接收空间。下面用橙色追踪 rank 1 的输入，其他三个 rank 同时完成自己那一列。

![四行分别为四张 GPU 的接收缓冲区，四列按来源 rank 排列，第二列的四块均来自 rank 1](figures/ce-allgather-layout.svg)

以 **rank 1 写 rank 3** 为例。假设每个 rank 的接收缓冲区都从对称窗口内偏移 256 字节处开始，窗口足够大。下式每一步都以字节为单位。

| 源码变量 | 在这个例子里的值与作用 |
|---|---|
| `args->nElts`、`args->eltSize`、`chunkBytes` | 应用传入 1024 个 float32。默认入队路径将 AllGather 转为字节计数，所以此处实际是 `4096 × 1 = 4096`，类型为 `ncclInt8`，数据内容保持原样。`chunkBytes` 是一个 rank 的整份贡献。 |
| `myLsaRank`、`mySendBuff`、`myRecvBuff` | 编号为 1，源地址是本卡 `args->sendBuff`。本卡对应的结果槽首地址为 `args->recvBuff + 1 * 4096`。特别注意，此函数的局部变量 `myRecvBuff` 已经指向这个槽。 |
| `offset` | `myRecvBuff - args->recvWin->userPtr = 256 + 4096 = 4352`。相对结果缓冲区是 4096，相对注册窗口是 4352。 |
| `targetRank`、`peerRecvBuff` | 目标为 3。`ncclDevrGetLsaRankPtr()` 用目标 rank 的映射区、该窗口在映射区内的位置和 `offset` 求得目标地址。最终写入 rank 3 的接收缓冲区字节区间 `[4096,8192)`。 |
| `batchOpsParams.srcs[i]`、`dsts[i]`、`sizes[i]` | 同一数组下标组成一次请求：读 `mySendBuff`，写 `peerRecvBuff`，复制 4096 字节。此时 CPU 只填描述，数据还要等提交后才搬运。 |

因此这里的 `chunkBytes` 可以直接画成图中的一个格子。域内 CE AllGather 不调用传统 Ring kernel 的逐跳循环，不需要套用 Ring 的 `loopSize` 去寻找下一格。[入队时转为字节](../../src/enqueue/enqueue.cc#L2991-L3010) · [槽位、窗口偏移、复制描述](../../src/ce_coll.cc#L648-L705) · [如何得到远端可访问地址](../../src/dev_runtime.cc#L2299-L2325)

## 4. 图二：CPU 从公共接口怎样走到具体实现？

```mermaid
flowchart TD
    Api["ncclAllGather 调用 ncclAllGatherConfigImpl"] --> Enter["ncclEnqueueCheck 调用 taskAppend"]
    Enter --> Gate{"显式零线程块策略并满足 CE 条件，或命中域内自动规则？"}
    Gate -->|否| Normal["collTaskAppend 进入常规集合调度"]
    Gate -->|是| Queue["ceCollTaskAppend 保存任务；首次使用安排初始化"]
    Queue --> Plan["组执行时生成 plan 并设置 isCeColl"]
    Plan --> Launch["doLaunches 调用 ncclLaunchCeColl"]
    Launch --> Team{"一个 LSA team 覆盖整个通信器？"}
    Team -->|是| Local["ncclCeAllGather"]
    Team -->|否| Network["ncclHierCeAllGather"]
```

1. **记录参数。** `ncclAllGatherConfigImpl()` 将应用地址、元素数、类型和执行流写入 `ncclInfo`，交给 `ncclEnqueueCheck()`。默认路径在 `taskAppend()` 中丢弃零元素操作，单 rank 另走 `ncclLaunchOneRank()`；四卡例继续查发送、接收地址对应的窗口。[公共入口](../../src/collectives.cc#L131-L159) · [入队入口](../../src/enqueue/enqueue.cc#L3593-L3613) · [默认任务分支](../../src/enqueue/enqueue.cc#L3415-L3468)
2. **判断资格。** 域内路径要求驱动版本至少 12.5、`comm->symmetricSupport` 成立、组覆盖整个通信器，已找到的窗口不能含主机内存段。接收侧须有 `NCCL_WIN_COLL_SYMMETRIC`，发送侧可对称注册也可未对称注册。教学或实测时可以给两侧都注册对称窗口。[注册类型判定](../../src/sym_kernels.cc#L657-L674) · [域内准入](../../src/ce_coll.cc#L175-L216)
3. **选择路径。** 默认入队代码先解析本次调用的有效线程块策略，含 `NCCL_CTA_POLICY_ZERO` 且域内或分层路径可用就入 CE 队列。另有 Blackwell 的大 AllGather 自动分支，要求没有本次显式算法选择、域内 CE 可用、直接 NVLink 拓扑，且原始 `info->count` 严格大于 `symCeAllGatherThreshold(comm)`。此时尚未转为字节。Rubin 及以后架构被这个自动分支排除。[策略与自动选择](../../src/enqueue/enqueue.cc#L3459-L3482) · [Blackwell 分支](../../src/enqueue/enqueue.cc#L3552-L3559) · [阈值计算](../../src/enqueue/enqueue.cc#L35-L54)
4. **初始化、排队、生成计划。** `ceCollTaskAppend()` 把任务放进 `planner->collCeTaskQueue`。首次使用由组处理初始化任务并调用 `ncclCeInit()`，建立内部同步窗口。到 `ncclLaunchPrepare()`，`scheduleCeCollTaskToPlan()` 取出任务，设置 `plan->isCeColl`，把地址、窗口、元素数和元素大小装入 `plan->ceCollArgs`。[保存任务](../../src/enqueue/enqueue.cc#L2954-L3027) · [执行初始化](../../src/group.cc#L390-L405) · [安排计划](../../src/enqueue/enqueue.cc#L1755-L1795) · [填执行参数](../../src/ce_coll.cc#L2593-L2625)
5. **执行计划。** `doLaunches()` 看到 `isCeColl` 就调用 `ncclLaunchCeColl()`。后者取得 planner 记录的执行流，根据是否一个 LSA team 及操作类型分派到图中两个函数。同一分派点的普通计划才调用 `ncclLaunchKernel()`。这解释了为什么结构体名叫 `ncclKernelPlan`，本例仍然可以不启动 NCCL 通信 kernel。[启动分支](../../src/group.cc#L469-L490) · [拓扑分派](../../src/ce_coll.cc#L2542-L2582)

## 5. 图三：ncclCeAllGather 内部，单播和组播怎样执行？

```mermaid
flowchart TD
    Ready["ncclMemOpSync 等待全组就绪"] --> Choose{"ncclCeAllGatherUseMulticast 的结果"}
    Choose -->|单播| Self{"输入已经在本卡结果槽中？"}
    Self -->|否| Copy["加入本卡复制"]
    Self -->|是| Peers["依次求其他成员的目标地址"]
    Copy --> Peers
    Peers --> Ulist["每个远端一条数据复制描述"]
    Choose -->|组播| Multi["取得 mcDstPtr，加入一条覆盖全组的数据复制"]
    Ulist --> Batch["ncclCeLaunchBatchOps 向执行流提交"]
    Multi --> Batch
    Batch --> Done["ncclMemOpSync 等待全组完成"]
```

**方法如何选。** `hasLsaMultimem` 表示具备对组内多个目标进行一次写入所需的多播内存访问能力。缺少它时返回单播。有能力时，若设置非负 `NCCL_CE_COLL_AG_MULTICAST_THRESHOLD`，每个 rank 的字节数小于等于该值就选组播；默认值为 -1，由成本模型结合消息、rank 数、捕获状态、是否原地等因素估算。比较失败回到单播。这个阈值只管**进入 CE 后选哪种复制方式**；前一节的 `NCCL_SYM_CE_THRESHOLD` 管 Blackwell 上是否自动进入 CE。[选择函数](../../src/ce_coll.cc#L82-L103) · [成本模型](../../src/tuning/ce_model.cc#L56-L112)

**本例提交多少条数据描述？** 每一行都只计算 rank 1 的用户数据，不含同步标志复制。原地表示 `args->sendBuff == args->recvBuff + myLsaRank * chunkBytes`。例如 rank 1 的输入在自己结果缓冲区的第二格就已就位。

| 方式 | rank 1 的源地址 | 按源码记录的目标 | 数据描述数 |
|---|---|---|---:|
| 单播，输入和输出分开 | 四条都读同一个 `mySendBuff` | 自己的槽，然后按 `targetRank = (myLsaRank + r) % lsaSize` 取 rank 2、3、0 的对应槽 | 4 |
| 单播，原地 | 三条都读同一个 `mySendBuff` | rank 2、3、0 的槽；自己的那份已在正确位置 | 3 |
| 组播 | `mySendBuff` | `ncclDevrGetLsaTeamPtrMC()` 算出的 `mcDstPtr`；一条 4096 字节的写覆盖四个成员，包括自己 | 1 |

单播的循环顺序是 CPU 构造请求的顺序。使用批量复制接口时，同一批内各条复制的实际执行次序没有保证。组播的“一条”也只说明每个发送 rank 的描述数，不能用它推断互连线上只有一个包。[单播与组播实现](../../src/ce_coll.cc#L664-L709) · [组播地址的组成](../../src/dev_runtime.cc#L2348-L2375) · [批内顺序说明](../../src/ce_coll.cc#L455-L461)

**提交到 CUDA 的接口。** `ncclCeLaunchBatchOps()` 在编译使用的 CUDA Runtime 和实际驱动都至少 12.8、且执行流及捕获状态允许时使用 `cudaMemcpyBatchAsync()`；旧版本或受限分支逐条调用 `cudaMemcpyAsync(..., cudaMemcpyDeviceToDevice, stream)`，表示设备内存到设备内存。传统默认流走逐条分支。图捕获默认也走逐条；要在捕获中批量提交，还需 `NCCL_CE_BATCH_CAPTURE_ENABLE`、足够新的驱动（至少 13.5）及非传统默认流。普通四卡例不触发大批次处理；单播代码对“请求数大于 8 且总量至少 512 MiB”的批次另设 `intraBatchSync`，具体拆分或额外同步依提交分支而定。[门槛和批量提交](../../src/ce_coll.cc#L492-L565) · [单条与批量的后续实现](../../src/ce_coll.cc#L565-L642)

## 6. 为什么复制前、复制后各有一次 ncclMemOpSync？

每个 rank 有两组内部显存槽，`baseUCSymReadyPtr` 和 `baseUCSymComplPtr`，每组为每个组内 rank 保留一个 32 位整数。它们在 `ncclCeInit()` 中建立，和用户的 16 KiB 接收缓冲区独立。以下是普通非捕获、无额外批内屏障的四卡例。[初始化布局](../../src/ce_coll.cc#L105-L136)

| 执行流中的时刻 | rank 1 做什么 | rank 3 能从中得知什么 |
|---|---|---|
| 第一次屏障 | 增加本轮序号 `ceSeqNum`，将它公布到各 peer 标志数组的第 1 槽，同时等待本卡数组中其他来源的槽达到预期值 | 自己数组的第 1 槽达到序号，说明 rank 1 已进入本轮；还要等其余成员都到达才能继续 |
| 复制用户数据 | rank 1 提交写 rank 3 的第二块数据，或提交覆盖全组的组播写 | 仅靠 rank 3 自己的出站复制结束，仍无法知道所有入站数据均已到齐 |
| 第二次屏障 | 复制之后在同一执行流公布完成序号，并等待其他成员的完成标志 | 所有来源的标志都满足后，这条流随后排入的计算可以读取完整 `recvBuff`；其他流要通过事件等方式建立相应依赖 |

同步可以单播发送标志，也可用组播地址一次公布。接收侧等待的是本地槽，NCCL 用 `ncclCuStreamBatchMemOp()` 把“等待 32 位值相等”等操作排入执行流。每次调用后切换 `useCompletePtr`，下次使用另一组槽。图捕获时使用固定标志值并安排清零，使同一张图下次重放还能等待新一轮。**数据选单播时，同步仍可能使用组播**：同步看 `hasLsaMultimem`，数据还会比较成本或阈值。[公布和等待标志](../../src/ce_coll.cc#L219-L307) · [切换两组槽和捕获重放](../../src/ce_coll.cc#L317-L363)

## 7. 两个节点之间，这份数据怎么继续走？

假设节点一有 rank 0、1，节点二有 rank 2、3，节点内各形成一个 LSA team。两个节点中位置相同的 rank 分别配对，即 0 对 2、1 对 3。若通信器满足分层 CE 的条件，默认 Direct 路径下，追踪 rank 1 的同一份输入：

| 数据要到哪里 | 实际路径 | 谁负责 |
|---|---|---|
| 节点一的 rank 0、1 | rank 1 将自己的输入在本地分发，写入对应接收槽 | 节点内复制引擎 |
| 节点二的 rank 3 | rank 1 找到另一个节点上本地编号相同的 `railPeer`，为其相应窗口偏移提交远端写，按块通知 | 网络代理推进跨节点远端内存访问 |
| 节点二的 rank 2 | rank 3 等到来自 rank 1 的这块数据对应的信号，再将已到达的块分发给本地其他成员 | 节点内复制引擎 |

这种配对称为 rail，在这里就是“不同节点中相同本地编号的成员之间的网络通路”。远端块一到就可开始本地分发，最后还要等待本 rank 的出站写完成并进行本地同步。默认调用 `ncclHierCeAllGatherDirect()`；显式设置 `NCCL_HIER_CE_COLL_AG_RAIL_RING_ENABLE > 0` 时转入按环分轮交换的实现。两种分层路径都要求发送和接收为对称窗口、LSA 覆盖本节点成员、具备 host RMA 并配置相应内部 context（代理用来区分一组操作的执行上下文）。在本版中内部 context 的判定检查**通信器**的零线程块策略；同时要读初始化中 `hostRmaSupport` 的实际赋值，其中包括 `comm->config.numRmaCtx > 0`。[分层准入](../../src/ce_coll.cc#L888-L941) · [通信器能力赋值](../../src/init.cc#L2048-L2054) · [内部上下文条件](../../src/rma/rma_proxy.cc#L431-L439) · [同位置 peer 与远端写](../../src/ce_coll.cc#L1429-L1441) · [收到信号后本地分发](../../src/ce_coll.cc#L1569-L1622) · [两种分层实现的选择](../../src/ce_coll.cc#L2212-L2221)

## 8. 怎样判别一次实际调用走了哪条路径？

打开 `NCCL_DEBUG=INFO` 和 `NCCL_DEBUG_SUBSYS=INIT,TUNING`。先找与本次调用、消息大小对应的 rank 0 调优日志，再解释初始化日志。

| 看到的文字 | 可以确定什么 |
|---|---|
| `AllGather [Copy Engine]` | 本次执行计划选中了域内 CE collective。消息字节数可用本例的 4096 对照。 |
| `CE synchronization with NVLS` | 表示同步有基于 NVLink 的组播能力。该行不能单独证明用户数据也走了组播，数据方法还要看 `ncclCeAllGatherUseMulticast()`。 |
| `AllGather [Hierarchical CE]`、`Rail Direct` 或 `Rail Ring` | 表示网络代理与域内 CE 配合，以及采用哪一种跨节点组织方式。 |
| `Init CE` | 通信器初始化过集合通信的 CE 同步资源；这条日志不足以证明某一次调用选了 CE。 |

另一个容易混淆的参数是 `NCCL_P2P_USE_CUDA_MEMCPY`。它控制点对点传输（point-to-point transport）里发送侧代理是否在 SIMPLE 协议下复制先进先出缓冲区中的数据。这里追踪的 AllGather 从 `plan->isCeColl` 直接分派，不靠该参数启用。上面的地址、描述数量和调用链均来自源码；物理引擎编号、实测带宽和与计算实际重叠的时间需要目标硬件上的执行跟踪。[集合通信日志](../../src/ce_coll.cc#L2593-L2625) · [分层日志](../../src/ce_coll.cc#L2212-L2221) · [点对点复制路径](../../src/transport/p2p.cc#L856-L909)
