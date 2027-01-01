# NCCL 2.28.9 源码精读 02 · 从 2.12.12 演进到 `taskAppend()`，彻底读懂 Task 到执行计划

本文以 [v2.28.9-1](https://github.com/maxiaoxuxu/nccl/tree/v2.28.9-1) 为准，所有源码引用均与本分支文件逐行核对一致。旧版对照采用 [maxiaoxuxu/nccl2.12.12.1 的 2.12.12-1 原始提交](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/makefiles/version.mk)（下文仅对比这两个快照，不推定某个函数首次出现的历史版本；源码中 `taskAppend` 首字母为小写 `t`）。

很多初学者在看网上的 NCCL 源码分析文章（大多基于 2.11–2.14 老版本）后，打开 2.28.9 源码会产生强烈割裂感：老文章里无处不在的 `ncclAsyncMode()`、`ncclSetupCollKernel()`、`comm->asyncOps[]` 消失了，熟悉的 `ncclInfo` 突然少了一大半字段，冒出了一堆 `taskAppend()`、`ncclKernelPlanner`、`collSorter`、`ncclKernelPlan`、`ncclDevWorkBatch`、`collCeTaskQueue`、`collSymTaskQueue` 等全新概念。

本文专为 **NCCL 初学者** 重构编写，严格按照 **“先看 2.12.12 → 2.28.9 的宏观演进与新增概念 → 再打牢基础术语、7 个核心对象与三套主机内存 → 再按真实执行时间线逐阶段精读源码”** 的顺序推进，彻底避免前后跳步，把每一个“为什么要这样设计”讲透。

**全篇 9 张源码配图导航**（点击任意图片可查看原图）：
[图 01 架构演进](#task-fig-1) · [图 02 核心对象与内存周期](#task-fig-2) · [图 03 入口 7 步分流](#task-fig-3) · [图 04 collSorter 二级指针与反转](#task-fig-4) · [图 05 AlltoAll 地址偏移](#task-fig-5) · [图 06 P2P 预连接](#task-fig-6) · [图 07 组尾对称分流与选型](#task-fig-7) · [图 08 四级优先级调度](#task-fig-8) · [图 09 WorkBatch 索引与三级存储](#task-fig-9)

| 你现在想搞懂什么 | 直接跳转 |
| --- | --- |
| 2.28.9 相比 2.12.12 到底变了什么、新增了哪些概念及其作用 | [1. 从 2.12.12 到 2.28.9 的演进](#sec-evolution) |
| Channel、CTA、Protocol、Chunk/Slice、Proxy、7 个核心对象与 3 套内存分配器 | [2. 初学者必备概念、数据结构与内存周期](#sec-concepts) |
| 公开 API 如何封装 `ncclInfo`、隐式组深度 `ncclGroupDepth` 与 `taskAppend()` 7 步分流 | [3. 阶段一：从公开 API 到 taskAppend()](#sec-entry) |
| 三条入队路径怎么存任务、Clique 与多流登记、`collSorter` 二级指针、P2P 预连接标记 | [4. 阶段二：三条入队路径怎么“存”任务](#sec-append) |
| 组尾 `groupLaunch()` 如何把 3 条入队入口变成 4 类队列、聚合选型、预算切分与打包 | [5. 阶段三：组尾 groupLaunch() 如何规划任务](#sec-prepare) |
| `finishPlan()`、`WorkBatch` 位图索引、三级存储、GPU 读什么、Proxy 触发与延迟回收 | [6. 阶段四：从 Plan 到 GPU 执行、代理与回收](#sec-launch) |
| 256 KiB AllReduce 全链路手算、混合调用追踪、GDB 断点、2.12.12 逐函数对照表 | [7. 端到端实战、断点与 2.12.12 速查](#sec-practice) |

---

<a id="sec-evolution"></a>
## 1. 从 2.12.12 到 2.28.9：一个集合 API 内部逻辑到底变了什么？

### 1.1 先看全景：同样调用一次 `ncclAllReduce()`，两个版本做了什么不同？

在用户代码视角，调用 `ncclAllReduce(sendbuff, recvbuff, count, datatype, op, comm, stream)` 的签名几乎没有变化。但在 NCCL 内部，从 2.12.12 到 2.28.9 完成了一次彻底的架构重写：**从“分情况各自发射”演进为“统一先入队攒起来，再全局规划、按需合并、最后分派发射”。**

<a id="task-fig-1"></a>

[![图 1　2.12.12 到 2.28.9：一个集合 API 内部逻辑的演进](task-diagrams/01-v212-vs-v228-architecture.svg)](task-diagrams/01-v212-vs-v228-architecture.svg)

看图 01 的左右对比，立刻能抓住 2.12.12 的四个结构性痛点：

1. **单次调用与组调用是两套割裂代码**：在 2.12.12 中，入口 `ncclEnqueueCheck()` 第一件事就是判断外部有没有包 `ncclGroupStart()`（即 `ncclAsyncMode()`）。没有外层组就直接走 `ncclSetupCollKernel()` 当场选算法、填工作并发射；有外层组就整块复制 `ncclInfo` 塞进 `comm->asyncOps[]`，等 `ncclGroupEnd()` 再走另一套 `ncclSetupAsyncKernels()`。而 `ncclSend / ncclRecv` 则自己偷偷包一层 `ncclGroupStart/End`。
2. **`ncclInfo` 职责严重过载**：旧版 `ncclInfo` 既装用户传入的指针和元素数，又塞进调度算出来的 `algorithm`、`protocol`、`nChannels`、`nThreads`、`chunkSize`、`nstepsPerLoop` 等字段。入参和执行计划耦合在同一个结构体里。
3. **同一通信器在组内禁止多条 CUDA 流**：旧版 `checkSetStream()` 只要发现组内两次调用传了不同的 `cudaStream_t`，就直接报 `ncclInvalidUsage`。
4. **无法全局看清整组任务并扩展新执行引擎**：旧版缺少按大小排序聚合、多笔操作合入同一个 GPU 内核（kernel fusion）的通用机制，也难以容纳 2.28.9 新增的**复制引擎零线程块集合（CE Collective）**和**对称内存专用内核（Symmetric Kernel）**。

**2.28.9 用一句话概括它的重构思路**：
> **无论用户写没写 `ncclGroupStart()`，统一在内部开启一层隐式组；`taskAppend()` 只管把请求记成轻量的主机 `Task` 放进 `comm->planner`；等到最外层组结束时，再由统一的规划器把整组任务排序、分类、合并选型，打包成 `ncclKernelPlan`（含共享 `Work` 和每通道 `WorkBatch`）统一发射。**

### 1.2 2.28.9 新增与重构了哪些核心概念？各自起什么作用？

下面这张表专门回答初学者最关心的问题：**“2.28.9 到底多了哪些新概念？为什么非要加它们？”**（旧版对应的具体函数名和 GitHub 源码行号整理在 [第 7.4 节](#sec-v212-table)，此处先聚焦设计意图，不被旧函数名打断。）

| 2.28.9 新增/重构概念 | 2.12.12 原来的做法 | 2.28.9 引入它解决什么问题（核心作用） |
| --- | --- | --- |
| **隐式内部组**<br>（`ncclGroupStartInternal` / `EndInternal`） | 入口先分叉：无组直接发射，有组先暂存；Send/Recv 各自再手动包 Group | **彻底消除两套代码路径**。单独调一次 `ncclAllReduce()` 只是深度 `0→1→0` 的特例，显式组内则是 `1→2→1`，等最外层归零统一发射。 |
| **轻量主机任务 `Task`**<br>（`ncclTaskColl` / `ncclTaskP2p`） | 组内整块复制大胖 `ncclInfo` 到定长数组 `asyncOps[]` | **把“用户提交的逻辑意图”从“底层调度细节”中解耦出来**。`ncclInfo` 留在栈上用完即毁，长期保存在主机内存的是结构清晰、池化复用的 `Task` 链表节点。 |
| **统一规划器 `Planner`**<br>（`comm->planner`） | 集合放 `asyncOps[]`，P2P 散落在 `p2pSend/Recv` 状态里 | **作为组内任务的“总蓄水池”**。统一托管 4 类待办队列、多用户流去重链表、CUDA Graph 捕获状态以及正在拼装的 `wipPlan`。 |
| **81 桶近似排序器 `collSorter`**<br>（`ncclTaskCollSorter`） | 仅线性累加 `asyncTotalSize`，不做按大小排序与分批聚合 | **O(1) 无比较粗排序**。把同一组内大小相近的同类集合聚在一起选型（`4×` 阈值内合批），让小消息聚合后选出更优的算法与协议。 |
| **多流汇合链表 `planner->streams`** | 同通信器组内传不同流直接报 `ncclInvalidUsage` | **允许同一组内混用多条用户流**（只要同为未捕获或同属一张 CUDA Graph）。发射前由首流通过 CUDA Event 汇合所有流，结束后再分发回各流。 |
| **执行计划 `Plan`**<br>（`ncclKernelPlan`） | 发射状态直接挂在通信器/代理上下文上，难以表达一次发射的边界 | **明确封装“一次 GPU 内核启动或一次 CE 集合提交”的完整蓝图**。兼容的多笔普通集合与 P2P 可拼进同一个 `Plan` 共享一次内核启动；组很大时自动拆成多个 `Plan`。 |
| **共享 `Work` + 每通道 `WorkBatch`**<br>（`ncclDevWorkColl/P2p` + `ncclDevWorkBatch`） | 每个通道各自保存一份完整工作描述，多任务合核开销大 | **实现“一笔工作只存一份、多通道按位图各取所需”**。大幅压缩内核参数和 FIFO 占用，让多个操作能安全高效地合并在同一个 GPU 内核里串行/并行推进。 |
| **四级执行路径与双新引擎**<br>（CE 集合 + 对称内存专用核） | 只有普通集合内核与点对点收发内核 | **为新一代硬件能力预留独立快车道**：零 SM 占用的复制引擎集合（`collCeTaskQueue`）与基于对称内存的专用低延迟内核（`collSymTaskQueue`），与传统集合/P2P 统一纳入 `ncclLaunchPrepare()` 优先级调度。 |
| **作用域内存栈 + 对象池**<br>（`memScoped` + `memPool_*`） | 大量零散 `calloc/free` 或固定上限数组 | **零碎片、按生命周期批量回收**。离组即废的临时对象放 `memScoped` 一键弹栈；跨组/异步回调/CUDA Graph 仍需存活的 `Task/Plan/ProxyOp` 走 `memPool` 复用并延迟批量归还。 |

### 1.3 `ncclInfo` 为什么大幅“瘦身”？

把两个版本的 `src/include/info.h` 放在一起，最直观的变化就是 `ncclInfo` 从“大杂烩”瘦身成了纯粹的“API 入参信封”：

- **2.12.12 的 [旧 `ncclInfo`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/include/info.h#L27-L55)**：除了用户参数，还直接塞着 `opFull`、`algorithm`、`protocol`、`nChannels`、`nThreads`、`nBytes`、`nstepsPerLoop`、`nchunksPerLoop`、`chunkSize`、`delta`、`workFuncIndex` 等大量调度输出字段。
- **2.28.9 的 [新 `ncclInfo`](../../src/include/info.h#L15-L31)**：只剩 12 个轻量字段，到 `chunkSteps / sliceSteps` 就结束了：

```cpp
// src/include/info.h (L16-L31) —— 2.28.9 瘦身后的全部内容
struct ncclInfo {
  ncclFunc_t coll;       // 操作枚举，如 ncclFuncAllReduce
  const char* opName;    // 操作名字符串，供日志和报错打印
  const void* sendbuff;  // 发送缓冲区（GPU 显存地址）
  void* recvbuff;        // 接收缓冲区（注：直接 Send/Recv 都放这里）
  size_t count;          // 元素个数（按各 API 语义解释）
  ncclDataType_t datatype;
  ncclRedOp_t op;        // 归约操作，无归约的 API 常填 ncclSum 占位
  int root;              // 有根集合的根 rank，或 P2P 的对端 peer
  ncclComm_t comm;       // 所属通信器
  cudaStream_t stream;   // 用户传入的 CUDA 流
  int chunkSteps;        // 接口建议的 chunk 步数（如 AllReduce=4）
  int sliceSteps;        // 接口建议的 slice 步数（如 AllReduce=2）
};
```

原本堆在旧 `ncclInfo` 里的调度字段，在 2.28.9 被清晰地拆散到 4 个阶段性结构里：
1. **逻辑参数与选型结果** → 写入 [`ncclTaskColl`](../../src/include/comm.h#L191-L232) / [`ncclTaskP2p`](../../src/include/comm.h#L234-L250)；
2. **本次发射全局参数（核函数、通道掩码、线程数）** → 写入 [`ncclKernelPlan`](../../src/include/comm.h#L252-L292)；
3. **GPU 端真正需要读的地址与每通道分片范围** → 写入 [`ncclDevWorkColl`](../../src/include/device.h#L277-L306) / [`ncclDevWorkP2p`](../../src/include/device.h#L234-L251)；
4. **chunkSize、sliceSize、nLoops、nsteps** → 在 [`calcCollChunking()`](../../src/enqueue.cc#L1979-L2155) 现场算完写入 [`ncclProxyOp`](../../src/include/proxy.h#L55-L100) 和设备工作描述。

所以，**在 2.28.9 里不要再去 `ncclInfo` 里找算法和通道数**——它们在 `taskAppend()` 返回时根本还没算出来！

---

<a id="sec-concepts"></a>
## 2. 初学者必备：NCCL 基础术语、7 个核心对象与三套主机内存

在正式逐行读源码之前，先花 3 分钟把后面反复出现的底层术语和数据结构彻底对齐。

### 2.1 读懂源码前先认清 6 个 NCCL 基础概念

| 术语 | 一句话通俗解释 | 为什么在 `taskAppend` 链路里会碰到它 |
| --- | --- | --- |
| **Rank 与 Comm（通信器）** | 参与通信的每个 GPU 逻辑身份叫一个 **rank**（编号 `0 .. nRanks-1`）；把这组 rank 组织在一起的通信域叫 **Communicator（`ncclComm`）**。 | 每个 `ncclComm` 内嵌一个专属的 `planner`、连接表 `channels` 和对象池 `memPool_*`。 |
| **Channel（通道）≈ GPU CTA（线程块）** | 为了跑满 NVLink / 网卡带宽，NCCL 会把一笔大通信切成多份并行搬运，每一条独立的数据流水线就是一个 **Channel**。启动普通 GPU 内核时，**1 个启用的 Channel 对应 1 个 CUDA Thread Block（CTA）**，即 `grid.x = countOneBits(plan->channelMask)`。 | 调度器需要决定把一笔 AllReduce 分给几个通道（`channelLo .. channelHi`），以及每个通道派多少个 Warp（1 Warp = 32 线程，故 `block.x = nWarps × 32`）。 |
| **协议（Simple / LL / LL128）与 8-slot 缓冲** | NCCL 在 GPU 之间传数据有三种协议：**Simple**（高吞吐大块传，用独立标志同步）、**LL**（Low Latency，8 字节里一半数据一半标志，有效载荷减半，超低延迟）、**LL128**（128 字节内嵌标志，兼顾低延迟与带宽）。每个连接默认有 **`NCCL_STEPS = 8`** 个槽位组成环形缓冲（FIFO）供流水线收发。 | 不同协议决定 `stepSize`（单槽大小）、有效载荷折算，以及小消息用 LL 还是大消息用 Simple。在 `ncclPrepareTasks()` 中，选中 LL 还会把任务流量权重 `trafficBytes` 乘 4。 |
| **Chunk / Slice 与 CBD（连续字节分布）** | 一笔数据先按通道切分——普通集合采用 **CBD（Continuous Byte Distribution）**，把数据连续切给首通道（`countLo`）、中间通道（`countMid`）、尾通道（`countHi`）；每个通道内部再以 **Chunk**（占 `chunkSteps` 个槽）为单位循环搬运，并细分成 **Slice**（占 `sliceSteps` 个槽）控制流水线同步粒度。 | 只有区分“整笔输入 → 某通道分到的范围 → 单次循环的 Chunk → 单步同步的 Slice”，才能读懂第 5.5 节和第 7.1 节的数值推演。 |
| **CPU Proxy（主机代理线程）** | GPU 内核能直接读写同机 NVLink 对端显存（无需 CPU 干预），但跨机走 InfiniBand/RoCE 网卡、或走主机共享内存/P2P Copy Engine 时，需要后台 **CPU Proxy 线程**帮忙提交 RDMA / `cudaMemcpyAsync` 请求。 | 调度阶段会询问每条连接是否需要代理；需要时才生成 `ncclProxyOp`，并在提交后唤醒 Proxy 线程推进。 |
| **对称窗口、CE 集合与对称内核** | 用户先把显存注册为所有 rank 布局对称的 **Window**（带 `NCCL_WIN_COLL_SYMMETRIC`）。在 2.28.9 中，对称内存支持两条快车道：① **CE 集合**（`CTAPolicy == ZERO`，用硬件 Copy Engine 搬数据，零 SM 占用）；② **对称 GPU 内核**（`collSymTaskQueue`，用专用轻量化 GPU 内核直接读写对称显存）。 | 理解这两个概念，才能看懂为什么 `taskAppend()` 有 3 条入队分支，而组尾 `ncclLaunchPrepare()` 却有 4 个待办队列。 |

### 2.2 为什么要把接口参数保存成 `Task`？

先看一段最常见的 4-rank 混合通信代码（假设缓冲区均未注册对称窗口，走普通路径）：

```cpp
ncclGroupStart();
ncclAllReduce(arIn, arOut, 65536, ncclFloat32, ncclSum, comm, stream);
ncclAllGather(agIn, agOut, 1024, ncclFloat32, comm, stream);
if (rank == 1) ncclSend(tx, 1024, ncclFloat32, 2, comm, stream);
if (rank == 2) ncclRecv(rx, 1024, ncclFloat32, 1, comm, stream);
ncclGroupEnd();
```

假设我们在 **rank 1** 执行到 `ncclGroupEnd()` 之前停住。此时前面三个通信函数早已返回，它们在栈上创建的三个局部变量 `struct ncclInfo info` 都已经销毁。但 `comm->planner` 里仍然完整保存着三项待办 `Task`：

| rank 1 的调用 | 在主机内存留下的 Task | 存放在 `comm->planner` 的哪里 | 什么要留到 `ncclGroupEnd()` 才决定 |
| --- | --- | --- | --- |
| `ncclAllReduce` | 1 个 `ncclTaskColl`（`arIn → arOut`，65536 个 float32） | `collSorter`（初始流量权重 512 KiB） | 算法、协议、通道区间、线程数、Work/ProxyOp |
| `ncclAllGather` | 1 个 `ncclTaskColl`（本地 4096 字节，`agOut` 共 4 份） | `collSorter`（初始流量权重 16 KiB） | 能否与同类任务合批选型、如何分配通道 |
| `ncclSend` | 1 个 `ncclTaskP2p`（`tx` 发给 rank 2，4096 字节） | `peers[2].sendQueue` | 属于哪一调度轮次、启用几条通道、用 LL 还是 Simple |

此时 rank 1 上 `nTasksColl = 2`、`nTasksP2pSend = 1`、`nTasksP2pRecv = 0`；rank 2 上是 `nTasksColl = 2`、`nTasksP2pRecv = 1`（挂在 `peers[1].recvQueue`）；rank 0 和 rank 3 则只有 2 个集合任务。**同一个组内，不同 rank 的 P2P 任务数完全可以不对称**——请记住这个现象，它是后面第 5.5 节“为什么必须先排完普通集合，再排 P2P”的根本原因！

**把参数存成主机 `Task` 带来三个直接好处：**
1. **延长元数据寿命**：公开接口返回后栈上 `ncclInfo` 立刻消失，但主机对象池里的 `Task` 一直保存到调度与回调结束（注意：应用数据本身仍留在用户 GPU 显存里，Task 只存指针和长度，绝不拷贝张量数据）。
2. **让调度器看到整组全局视图**：组尾能把同类型、大小相近的集合聚合在一起选出更优算法，也能按对端轮次错峰编排 P2P。
3. **跨调用合并执行计划（Kernel Fusion）**：兼容的多个集合甚至集合 + P2P 有机会合进同一个 `ncclKernelPlan`，共用一次 GPU 内核启动；组非常大时也能按预算拆成多个 `Plan`。

### 2.3 7 个核心数据结构全景（特别补齐 `WorkBatch`）

<a id="task-fig-2"></a>

[![图 2　7 个核心数据结构与三套主机内存的生命周期](task-diagrams/02-objects-and-memory-lifecycle.svg)](task-diagrams/02-objects-and-memory-lifecycle.svg)

整条链路涉及 **7 个核心主机侧结构体**。请务必注意：**它们不是同一个结构体反复变形，而是各司其职、并行协作**：

| 阶段 | 名称与源码 | 一句话说明职责 | 调试时重点看哪些字段 |
| --- | --- | --- | --- |
| ① 入口 | [**Info** · `ncclInfo`](../../src/include/info.h#L15-L31) | 公开 API 这次收到了什么原始参数（栈上临时信封） | `coll`、`count`、`datatype`、`stream`、`sendbuff/recvbuff` |
| ② 入队 | [**Task** · `ncclTaskColl` / `ncclTaskP2p`](../../src/include/comm.h#L191-L250) | 当前 rank 待完成的一笔逻辑通信及其显存地址 | 集合：`sendbuff/recvbuff/trafficBytes/algorithm`；P2P：`buff/root/bytes/collAPI` |
| ③ 蓄水池 | [**Planner** · `ncclKernelPlanner`](../../src/include/comm.h#L368-L429) | 内嵌在 `ncclComm` 中，保管本组所有待办队列、流链表与计划队列 | `collSorter`、`peers`、`streams`、`collCeTaskQueue`、`collSymTaskQueue`、`planQueue` |
| ④ 蓝图 | [**Plan** · `ncclKernelPlan`](../../src/include/comm.h#L252-L292) | **一次**内核启动（或一次 CE 提交）的完整发射蓝图 | `isCeColl`、`isSymColl`、`kernelFn`、`channelMask`、`threadPerBlock`、`workQueue` |
| ⑤ 共享工作 | [**Work** · `ncclDevWorkColl`](../../src/include/device.h#L277-L306) / [`ncclDevWorkP2p`](../../src/include/device.h#L234-L251) | **给 GPU 内核读的**共享工作描述符（地址、CBD 分段、对端信息），多通道共用一份 | 集合：`channelLo/Hi`、`cbd.countLo/Mid/Hi`；P2P：`sendAddr/recvAddr`、`nSend/RecvChannels` |
| ⑥ 通道目录 | [**WorkBatch** · `ncclDevWorkBatch`](../../src/include/device.h#L365-L383) | **每个通道专属的“播放列表”**，用 `funcId` + `offsetBase` + 64 位位图指向本通道要执行哪些 `Work` | `workType`、`funcId`、`offsetBase`、`offsetBitset`、`nextJump`、`nextExtends` |
| ⑦ 代理任务 | [**ProxyOp** · `ncclProxyOp`](../../src/include/proxy.h#L55-L105) | 当某条连接需要 CPU 代理（如网卡 RDMA、P2P CE）时，驱动 Proxy 线程推进的描述 | `channelId`、`opCount`、`nsteps`、`chunkSize`、`sliceSize`、`task` 联合体指针 |

> **初学者最关键的解惑：既然已有 `Work`，为什么还要多设计一层 `WorkBatch`？**
> 假设一个 `Plan` 里合并了 3 笔通信：`W0`（AllReduce，用通道 0–3）、`W1`（AllGather，只用通道 0–1）、`W2`（P2P，只用通道 2–3）。如果每个通道都把完整 `Work` 复制一份，参数区很快就会爆掉。
> 2.28.9 的解法是：**`W0`、`W1`、`W2` 各自只存一份**；同时为每个通道生成极其紧凑的 `ncclDevWorkBatch`（每个仅 16 字节！），像“电影排片表”一样告诉 GPU 第 `k` 个线程块（`blockIdx.x == k`）：你先按 `offsetBitset` 加载 `W0` 执行，再按 `nextJump` 跳到下一个批次去加载 `W1`（对 Block 0/1）或 `W2`（对 Block 2/3）。具体内存排布见 [第 6.1 节与图 09](#sec-finish-plan)。

再对照看看两种核心 `Task` 节点在 [`src/include/comm.h`](../../src/include/comm.h#L191-L250) 中的字段布局（按源码顺序节选并加注）：

```cpp
// src/include/comm.h (L191-L232 节选)
struct ncclTaskColl {
  struct ncclTaskColl* next;     // 侵入式链表指针：先后在 collSorter / tasksByFnOpTy / collTaskQueue / plan 中复用
  ncclFunc_t func;               // 集合类型：AllReduce / AllGather / ReduceScatter / Broadcast / Reduce / (CE 4种)
  void const* sendbuff;          // GPU 发送缓冲区基址
  void* recvbuff;                // GPU 接收缓冲区基址
  size_t count;                  // 元素数（注意：AllGather/Broadcast 入队后会转成字节数！）
  int root;                      // 有根集合的根 rank
  ncclDataType_t datatype;       // 数据类型（AllGather/Broadcast 入队后改为 ncclInt8）
  ncclRedOp_t opHost;            // 主机侧归约枚举
  struct ncclDevRedOpFull opDev; // 设备侧归约描述（含 scalarArg 等）
  int chunkSteps, sliceSteps;    // 接口建议步数
  // --- 以下字段在入队或组尾 ncclPrepareTasks() 阶段补齐 ---
  size_t trafficBytes;           // 调度估算流量权重（不是真实用户字节数！）
  int32_t nMaxChannels:8;        // 选型给出的最大可用通道上限
  int32_t nWarps:8;              // 本任务在 GPU 上需要的 Warp 数
  int32_t algorithm:8, protocol:8; // 选出的算法（Ring/Tree/NVLS...）与协议（Simple/LL/LL128）
  uint32_t isCollnet:1, isNvls:1, isSymLast:1;
  uint32_t devFuncId:29;         // 设备端特化函数表索引
  // ... 省略注册句柄(regBufType / sendWin / recvWin / *NetHandles)与 Profiler 字段 ...
  uint8_t nChannels;             // 调度阶段实际分配到的通道数（供 Profiler 上报）
};

// src/include/comm.h (L234-L250 节选)
struct ncclTaskP2p {
  struct ncclTaskP2p* next;      // 先挂在 peers[peer].sendQueue/recvQueue，调度后移入 plan->p2pTaskQueue
  ncclFunc_t func;               // 实际单向方向：只可能是 ncclFuncSend 或 ncclFuncRecv
  ncclFunc_t collAPI;            // 最初调用的公开 API（如 ncclFuncAlltoAll / Gather / Scatter / Send / Recv）
  void* buff;                    // 单向传输对应的这一段 GPU 显存起始地址
  size_t count;                  // 元素个数
  ncclDataType_t datatype;       // 元素类型
  int root;                      // 本笔收发的对端 rank（peer）
  size_t bytes;                  // count * ncclTypeSize(datatype) 有效字节数
  // ... 省略 Profiler 字段 ...
  uint8_t nChannels;             // 实际分到的通道数
};
```

注意两点：
1. `collTaskAppend()` 和 `ceCollTaskAppend()` 共用 `ncclTaskColl` 节点，靠进入 `collSorter` 还是 `collCeTaskQueue` 区分路径（CE 还会填写 `sendWin / recvWin`）。
2. `ncclCeInitTask` 只是首次使用 CE 时的初始化作业，不是第三种数据收发 Task。

### 2.4 主机侧三套内存分配器与生命周期（源码如何证明 Task 住在主机内存？）

初学者看源码时经常迷糊：为什么有的结构体用 `ncclMemoryStackAlloc(&comm->memScoped)`，有的用 `ncclMemoryPoolAlloc(&comm->memPool_*, &comm->memPermanent)`，有的又直接 `ncclCalloc()`？

结合 [图 02 下半部分](#task-fig-2) 与 [`src/include/comm.h`](../../src/include/comm.h#L603-L633)、[`src/include/utils.h`](../../src/include/utils.h#L239-L332)，一句话定生死：**看这个对象在 `ncclGroupEnd()` 返回之后，异步回调或 CUDA Graph 重放还要不要继续读它！**

| 分配器 / 内存源 | 底层怎么申请与释放 | 放哪些对象 | 生命周期与设计动机 |
| --- | --- | --- | --- |
| **① C++ 线程栈** | 函数栈帧自动分配与销毁 | `struct ncclInfo info` | 公开 API 返回即死，零开销。 |
| **② `comm->memScoped`**<br>（作用域栈分配器） | [`ncclMemoryStackPush()`](../../src/include/utils.h#L275-L282) 压帧，[`ncclMemoryStack::allocate()`](../../src/include/utils.h#L239-L249) 移动 `bumper`（不足时 `allocateSpilled()` 调主机 `malloc()`）；[`ncclMemoryStackPop()`](../../src/include/utils.h#L284-L291) 一键恢复帧顶 | `ncclCudaStreamList`、`ncclWorkList`（含 `ncclDevWorkColl/P2p`）、`ncclWorkBatchList`、`plan->kernelArgs`、`plan->ceCollArgs` | **只活在当前组内**：`ncclGroupCommJoin()` 时 Push，`ncclGroupCommLeave()` 时 Pop 整帧清空。`uploadWork()` 和 `cuLaunchKernel` 已在离组前把内容拷走，所以离组即可零成本瞬时回收！ |
| **③ `comm->memPermanent` + `comm->memPool_*`**<br>（通信器级对象池） | [`ncclMemoryPoolAlloc<T>()`](../../src/include/utils.h#L308-L323) 优先从空闲链表头 O(1) 摘节点，池空则从 `memPermanent` 栈切一块并清零；[`ncclMemoryPoolFree()`](../../src/include/utils.h#L325-L332) 挂回空闲链表，通信器销毁时 [`ncclMemoryStackDestruct()`](../../src/misc/utils.cc#L274-L292) 统一 `free` | `ncclTaskColl`、`ncclTaskP2p`、`ncclKernelPlan`、`ncclProxyOp`（对应 4 个独立 `memPool_*`） | **必须跨越离组存活**：`hostStreamPlanCallback()` 在 CUDA 回调线程里还要读 `plan`、`proxyOp` 和 `proxyOp->task`；CUDA Graph 持久计划更要活到 Graph 销毁！靠 [`reclaimPlan()`](../../src/enqueue.cc#L1333-L1384) 归还对象池反复复用。 |
| **④ 堆分配 `ncclCalloc / malloc`** | 标准主机堆分配，各自完成后显式 `free()` | `ncclComm`（[init.cc](../../src/init.cc#L1992-L1996)）、`ncclGroupJob`、`ncclPreconnectJob`、`ncclCeInitTask`、`plan->kernelSymArgs`、`sendNetHandles` 等 | 低频创建或变长对象，按作业完成点或 `reclaimPlan()` 显式释放。 |

**为什么说 Task 100% 存在主机内存中？** 沿着分配链追到底：
1. `comm` 由主机 `ncclCallocDebug()`（底层 `malloc`）分配，内嵌 `planner` 和 4 个 `memPool_*`；
2. `ncclMemoryPoolAlloc<ncclTaskColl>()` 从 `memPermanent` 切块，溢出时 [`allocateSpilled()`](../../src/misc/utils.cc#L197-L267) 调用主机 `malloc()`；
3. 结构体里的 `t->sendbuff / t->recvbuff` 只是存了 8 字节的 **GPU 显存地址值**。哪怕你的张量从 256 KiB 涨到 10 GiB，主机上分配的单个 `ncclTaskColl` 节点大小纹丝不动。

---

<a id="sec-entry"></a>
## 3. 阶段一：从公开 API 到 `taskAppend()`——入口检查、隐式组深度与 7 步分流

从这一节开始，我们**严格按照代码的真实执行时间线**推进：第 3 节讲入口与分流，第 4 节只讲三条入队路径怎么存任务，第 5 节讲组尾规划，第 6 节讲发射、GPU 读取、代理与回收。

### 3.1 公开 API 如何构造 `ncclInfo`（分清“嵌套调用”与“返回后的下一步”）

所有公开集合与收发接口都在 [`src/collectives.cc`](../../src/collectives.cc#L80-L216) 中。它们做的事情极其统一——在栈上拼出轻量 `ncclInfo`，然后调用 [`ncclEnqueueCheck(&info)`](../../src/enqueue.cc#L2620-L2663)：

```cpp
// src/collectives.cc (L109-L118 节选，省去 NVTX3 埋点)
ncclResult_t ncclAllReduce(const void* sendbuff, void* recvbuff, size_t count,
    ncclDataType_t datatype, ncclRedOp_t op, ncclComm* comm, cudaStream_t stream) {
  struct ncclInfo info = { ncclFuncAllReduce, "AllReduce",
    sendbuff, recvbuff, count, datatype, op, 0, comm, stream,
    ALLREDUCE_CHUNKSTEPS, ALLREDUCE_SLICESTEPS };
  return ncclEnqueueCheck(&info);
}
```

几个初学者容易忽略的接口填法细节（见 [collectives.cc](../../src/collectives.cc#L88-L215)、[collectives.h](../../src/include/collectives.h#L16-L32)）：
- `ncclBcast(buff, ...)` 是早期原地接口，内部直接转调 `ncclBroadcast(buff, buff, ...)`；
- `count` 的含义随操作而定：`AllGather` 是每 rank 的 `sendcount`，`ReduceScatter` 是每 rank 的 `recvcount`，`AlltoAll` 是发给**单个对端**的元素数；
- 无归约的接口（`AllGather`、`AlltoAll`、`Broadcast`、`Gather`、`Scatter`、`Send`、`Recv`）会用 `ncclSum` 填在 `info.op` 占位；
- `ncclSend` 和 `ncclRecv` 把 `peer` 填在 `info.root`，把唯一的数据指针**统一填在 `info.recvbuff`**（`sendbuff = NULL`）；
- `chunkSteps / sliceSteps` 由各操作宏给出（如 AllReduce 为 `4 / 2`，AlltoAll 为 `1 / 1`），后续是否沿用还要看最终选出的算法和协议。

按同一 CPU 线程的时间先后顺序，一次正常阻塞通信的调用轨迹如下（特别注意第 ④→⑤ 步：`taskAppend()` 本身**不调用** `groupLaunch()`！）：

| 时刻 | 当前所在函数 | 动作（调用或返回） | 这一步结束后发生了什么 |
| --- | --- | --- | --- |
| ① | `ncclAllReduce()` 等公开 API | 栈上构造 `info`，调用 `ncclEnqueueCheck(&info)` | 进入统一检查入口 |
| ② | `ncclEnqueueCheck()` | 校验通信器 → `ncclGroupStartInternal()` → 检查就绪与参数 | 组深度 `+1`，参数全部合法才继续 |
| ③ | `ncclEnqueueCheck()` | 调用 `taskAppend(info->comm, info)` | 命中 7 步分流之一：入队 Task、单 rank 直发或丢弃空集合 |
| ④ | `taskAppend()` **返回** | 控制权回到 `ncclEnqueueCheck()` 的 `exit` 标签 | 按需恢复原 CUDA 设备、用 `ncclGroupErrCheck(ret)` 记录错误 |
| ⑤ | `ncclEnqueueCheck()` | 调用 `ncclGroupEndInternal()` | 组深度 `-1`。若仍有外层显式组则直接返回，任务留在 `planner` |
| ⑥ | `ncclGroupEndInternal()` | 仅当最外层深度归 0、无错误、且有待办工作时调用 `groupLaunch()` | 真正进入组尾预连接、选型、排计划与发射 |

### 3.2 `ncclEnqueueCheck()` 逐行执行顺序与 `ArgsCheck()`

查看 [`ncclEnqueueCheck()`](../../src/enqueue.cc#L2620-L2663) 的完整步骤：

1. **快速拦截无效或已撤销通信器**：[`CommCheck()`](../../src/enqueue.cc#L2622-L2627) 校验 `comm` 指针，并检查 `comm->revokedFlag`；不通过则记入组错误并提前返回（此时还没增组深度）。
2. **开启隐式内部组**：更新 Profiler 组深度，调用 [`ncclGroupStartInternal()`](../../src/include/group.h#L80-L83) 使 `ncclGroupDepth++`。
3. **确保通信器就绪**：[`ncclCommEnsureReady()`](../../src/enqueue.cc#L2637) 检查非阻塞初始化是否就绪、有无历史异步错误。
4. **参数与显存指针校验**：若启用 `comm->checkPointers`（如 `NCCL_CHECK_POINTERS=1`），先保存当前 CUDA 设备并切到 `comm->cudaDev`，再调用 [`ArgsCheck(info)`](../../src/misc/argcheck.cc#L45-L85)：
   - 校验 `root ∈ [0, nRanks)`、`datatype`、`op`（含自定义归约句柄是否已销毁）；
   - 开启 `checkPointers` 时有精细特例：[`Broadcast` 非根 rank 不查 `sendbuff`](../../src/misc/argcheck.cc#L77)，[`Reduce` 非根 rank 不查 `recvbuff`](../../src/misc/argcheck.cc#L80)，[`Send / Recv` 仅当 `count > 0` 才查 `recvbuff`](../../src/misc/argcheck.cc#L72-L74)。**注意：空集合 `count == 0` 也要先过完 `ArgsCheck()`，到 `taskAppend()` 里才被丢弃。**
5. **打印日志并追加任务**：输出 `NCCL_COLL` 调试日志，调用 `taskAppend(info->comm, info)`。
6. **统一出口 `exit` / `fail`**：恢复 CUDA 设备、记录组错误、调用 `ncclGroupEndInternal()`；若通信器为非阻塞模式（`!comm->config.blocking`），还会查询并同步异步状态。

### 3.3 为什么没写 `ncclGroupStart()` 也走组流程？

[`ncclGroupDepth`](../../src/include/group.h#L74-L94) 是**线程局部变量（`__thread`）**，而 `planner` 属于**通信器对象（`ncclComm`）**。两者配合实现了单次调用与显式组的完全统一：

| 用户程序动作 | `ncclGroupDepth` 变化 | 本次执行了什么 |
| --- | --- | --- |
| 单独调用一次 `ncclAllReduce` | `0 → 1 → 0` | `taskAppend()` 追加任务；紧接着 `ncclGroupEndInternal()` 看到深度归 0，立刻触发 `groupLaunch()` |
| 显式调用 `ncclGroupStart()` | `0 → 1` | 仅仅把深度加 1，尚无任何任务 |
| 组内第 1 次 `ncclAllReduce` | `1 → 2 → 1` | 追加任务 A；退出时深度减到 1（`> 0`），直接返回，保留任务 A |
| 组内第 2 次 `ncclAllReduce` | `1 → 2 → 1` | 追加任务 B；退出时深度仍为 1，与 A 一起留在 `planner` |
| 显式调用 `ncclGroupEnd()` | `1 → 0` | 深度归 0，此时一次性看到 A、B 全局视图，进入 `groupLaunch()` |

关键就在 [`ncclGroupEndInternal()`](../../src/group.cc#L669-L703) 中的两道门：
1. `if ((--ncclGroupDepth) > 0) goto exit;` —— 不是最外层就直接返回；
2. `if (hasCommHead || !ncclIntruQueueEmpty(&groupJob->asyncJobs) || ncclGroupCommPreconnectHead != nullptr)` —— 即使深度归 0，如果整个组里**没有任何通信器调用过 `ncclGroupCommJoin()`**（例如全都是空集合 `count == 0`，或者全都是单 rank 操作），就**完全不会调用 `groupLaunch()`**，也不涉及 `ncclGroupBlocking`！

### 3.4 `taskAppend()` 源码逐行解析与 7 步分流顺序

<a id="task-fig-3"></a>

[![图 3　taskAppend() 如何决定任务类型](task-diagrams/03-task-routing.svg)](task-diagrams/03-task-routing.svg)

下面把 [`taskAppend()`](../../src/enqueue.cc#L2548-L2618) 的核心源码原汁原味贴出来（仅加中文分步标注），对照图 03 可以一目了然：

```cpp
// src/enqueue.cc (L2548-L2618)
static ncclResult_t taskAppend(struct ncclComm* comm, struct ncclInfo* info) {
  ncclFunc_t collAPI = info->coll; // 先保存原始 API 枚举！因为 p2pTaskAppend 会改写 info->coll

  // 【步骤 ①】直接 Send / Recv：最先分流，零字节也保留！
  if (info->coll == ncclFuncSend || info->coll == ncclFuncRecv) {
    NCCLCHECK(p2pTaskAppend(comm, info, info->coll, collAPI,
                            (void*)info->recvbuff, info->count, info->datatype, info->root));
  } else {
    // 【步骤 ②】空集合直接丢弃，不创建任务、不入组
    if (info->count == 0) return ncclSuccess;

    // 【步骤 ③】FP8 归约硬件能力检查：低于 Hopper (sm90) 禁止对 FP8 做归约类操作
    if (info->datatype == ncclFloat8e4m3 || info->datatype == ncclFloat8e5m2) {
      if (comm->minCompCap < 90 && info->coll != ncclFuncAllGather && info->coll != ncclFuncBroadcast
          && info->coll != ncclFuncAlltoAll && info->coll != ncclFuncScatter && info->coll != ncclFuncGather) {
        WARN("FP8 reduction support begins with sm90 capable devices.");
        return ncclInvalidArgument;
      }
    }

    // 【步骤 ④】立刻把主机归约句柄转成设备格式 opDev（原因见 3.5 节）
    struct ncclDevRedOpFull opDev;
    NCCLCHECK(hostToDevRedOp(&opDev, info->op, info->datatype, comm));

    // 【步骤 ⑤】单 rank 通信器：不进 Planner，直接本地拷贝或启动单卡预乘核
    if (comm->nRanks == 1) {
      NCCLCHECK(ncclLaunchOneRank(info->recvbuff, info->sendbuff, info->count, opDev, info->datatype, info->stream));
      return ncclSuccess;
    } else {
      // 【步骤 ⑥】检查是否满足“集合复制引擎（CE 零 CTA）”的全部 6 个条件
      struct ncclDevrWindow *sendWin, *recvWin;
      ncclDevrFindWindow(comm, info->sendbuff, &sendWin);
      ncclDevrFindWindow(comm, info->recvbuff, &recvWin);
      bool ceImplemented = ncclCeImplemented(info->coll, info->op, info->datatype);

      if (comm->symmetricSupport && comm->nNodes == 1 && sendWin && recvWin &&
          (sendWin->winFlags & recvWin->winFlags & NCCL_WIN_COLL_SYMMETRIC) &&
          comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO && ceImplemented) {
        NCCLCHECK(ceCollTaskAppend(comm, info, sendWin, recvWin, opDev));
      } else {
        // 【步骤 ⑦】内核路径：AlltoAll / Gather / Scatter 拆成 P2P；其余走普通集合
        if (info->coll == ncclFuncAlltoAll) {
          for (int r = 0; r < comm->nRanks; r++) {
            NCCLCHECK(p2pTaskAppend(comm, info, ncclFuncSend, collAPI,
                (void*)((char*)info->sendbuff + r*info->count*ncclTypeSize(info->datatype)), info->count, info->datatype, r));
            NCCLCHECK(p2pTaskAppend(comm, info, ncclFuncRecv, collAPI,
                (void*)((char*)info->recvbuff + r*info->count*ncclTypeSize(info->datatype)), info->count, info->datatype, r));
          }
        } else if (info->coll == ncclFuncGather) {
          /* 全员发给 root；仅 root 循环从 0..nRanks-1 接收 */
        } else if (info->coll == ncclFuncScatter) {
          /* 仅 root 循环发给 0..nRanks-1；全员从 root 接收 */
        } else {
          NCCLCHECK(collTaskAppend(comm, info, opDev));
        }
      }
    }
  }
  return ncclSuccess;
}
```

**一次公开 API 调用在当前 rank 上到底产生几个主机 Task？**（设 `N = comm->nRanks > 1`，集合操作 `count > 0`，不计 CE 初始化作业、设备工作和代理操作）：

| 公开操作 | 满足 CE 集合条件（路径 C） | 不满足 CE 条件（路径 A 或 B） | 后者的存放位置 |
| --- | --- | --- | --- |
| `ncclSend / ncclRecv` | 不做 CE 检查 | 每次 **1 个**发送或接收（零字节也保留） | `peers[peer].sendQueue / recvQueue` |
| `AllReduce / Reduce / ReduceScatter / Broadcast` | 不支持 | **1 个** `ncclTaskColl` | `collSorter` |
| `AllGather` | **1 个** `ncclTaskColl` | **1 个** `ncclTaskColl` | `collSorter` |
| `AlltoAll` | **1 个** `ncclTaskColl` | **2N 个** `ncclTaskP2p`（N 发 + N 收，含自身） | 所有 `peers[0..N-1]` 的两条队列 |
| `Gather` | **1 个** `ncclTaskColl` | 根 rank：**1 发 + N 收**；非根：**1 发** | 全员发往根，根按来源接收 |
| `Scatter` | **1 个** `ncclTaskColl` | 根 rank：**N 发 + 1 收**；非根：**1 收** | 根按目标发送，全员从根接收 |

> 特别提醒：`AllGather` 和 `Gather` 虽然名字很像，但普通路径下处理完全不同——`AllGather` 保留为 1 个 `ncclTaskColl`（走 Ring/Tree/NVLS/PAT 等集合算法），而 `Gather` 和 `Scatter` 在入口就被直接拆成了 `ncclTaskP2p`！另外，2.28.9 的 [`ncclCeImplemented()`](../../src/ce_coll.cc#L82-L99) 不包含 `Broadcast`。

### 3.5 初学者最容易卡壳的三个“为什么写在这里”

#### 疑问 1：为什么 `hostToDevRedOp()` 必须在 `taskAppend()` 当场做，不能拖到 `ncclGroupEnd()`？
源码注释（[`enqueue.cc#L2564-L2565`](../../src/enqueue.cc#L2564-L2565)）一针见血地给出了原因：
1. **防止自定义归约句柄被提前销毁**：用户完全可以在 `ncclGroupStart() ... ncclAllReduce(..., userOp, ...) ... ncclRedOpDestroy(userOp, comm) ... ncclGroupEnd()` 之间销毁 `userOp` 句柄！如果在入队时不立刻把 `user->opFull` 拷贝出来，等到组尾再查 `comm->userRedOps[ix]` 就会读到已释放的悬空槽位。
2. **紧接着的单 rank 分支马上要用它**：如果用户对 1 张卡调用了自定义 `PreMulSum` 归约，即使只有 1 个 rank，也必须把数据乘以标量，所以 `ncclLaunchOneRank()` 需要 `opDev`。

[`hostToDevRedOp()`](../../src/enqueue.cc#L2245-L2338) 在主机上纯做描述转换（**不搬运任何 GPU 数据**），转换规则如下：

| 传入主机 `op` | 生成的设备 `opDev.op` 及附带标量 `scalarArg` |
| --- | --- |
| `ncclSum / ncclProd` | `ncclDevSum / ncclDevProd` |
| `ncclMin / ncclMax` | `ncclDevMinMax`，根据数据类型符号位及 min/max 计算异或掩码，让设备端用一套代码同时支持有符号/无符号/最大/最小 |
| 整数的 `ncclAvg` | `ncclDevSumPostDiv`，`scalarArg = (nRanks << 1) \| isSigned`，先精准求和再做除法（避免整数先除丢精度） |
| 浮点的 `ncclAvg` | `ncclDevPreMulSum`，按对应浮点格式存入 `1.0 / nRanks`（如 4 rank 的 float32 存 `0.25f`），先乘再求和（防溢出） |
| 用户自定义归约 | 还原索引 `ncclUserRedOpMangle(comm, op) - ncclNumOps`，校验类型匹配后拷贝 `user->opFull`。注意：若 `scalarArgIsPtr == true`，保存的是指向用户标量的指针，应用在执行完成前不能释放该标量存储 |

`collTaskAppend()` 和 `ceCollTaskAppend()` 会把 `opHost / opDev` 存入 `ncclTaskColl`；展开为 P2P 的操作虽然也经过了这一步，但 `ncclTaskP2p` 没有归约字段（直接 `Send/Recv` 在步骤 ① 就绕开了）。

#### 疑问 2：为什么空集合（`count == 0`）直接丢弃，但零字节 `Send / Recv` 必须保留？
- 集合操作是全体 rank 步调一致的，`count == 0` 意味着所有 rank 都无事可做，直接 `return ncclSuccess` 既省事又安全。
- 点对点 `ncclSend / ncclRecv` 的零字节调用常被用作同步信号或占位配对，而且在组尾 [`scheduleP2pTasksToPlan()`](../../src/enqueue.cc#L1078-L1081) 与 [`addP2pToPlan()`](../../src/enqueue.cc#L891-L892) 中，NCCL 专门用 **`-1` 表示“本轮该方向没有任务（分 0 个通道）”**，用 **`0` 表示“存在零字节任务（仍分配 1 个通道完成握手同步）”**。如果入口把零字节 P2P 丢掉，对端就会永远卡在等待握手上！

#### 疑问 3：为什么单 rank（`comm->nRanks == 1`）完全绕过 `Planner`？
查看 [`src/device/onerank.cu`](../../src/device/onerank.cu#L48-L83)：
- 若 `redOp.op != ncclDevPreMulSum`：如果 `dst == src`（原地调用）直接什么都不做返回；如果地址不同，直接调用 `ncclCudaMemcpyAsync()` 做一次本卡拷贝；
- 若 `redOp.op == ncclDevPreMulSum`（如 `ncclAvg` 浮点或用户自定义预乘求和）：直接选 `oneRankReduce` 并调用 `cudaLaunchKernel()` 提交到用户流。
因此，**单 rank 根本不调用 `ncclGroupCommJoin()`，不分配任何 `Task` / `Plan`，但在 `taskAppend()` 返回前就已经向 CUDA 流提交了真实工作**。

---

<a id="sec-append"></a>
## 4. 阶段二：三条入队路径怎么“存”任务

这一节我们**严格停在 `taskAppend()` 返回的那一刻**，彻底看清三条入队函数（`collTaskAppend`、`p2pTaskAppend`、`ceCollTaskAppend`）把数据写到了主机内存的什么位置、打了哪些标记，不提前混入组尾调度代码。

### 4.1 三条路径共用的两件基础工作：入组与多流登记

无论走哪条入队路径，进入函数后的头两件事都是调用 [`ncclGroupCommJoin()`](../../src/include/group.h#L97-L124) 和 [`ncclPlannerSetCapturingGraph()`](../../src/enqueue.cc#L2340-L2367)。

#### 1. `ncclGroupCommJoin(comm, type)`：Clique 邻接、`commHash` 排序与为何保留 `peers`
先看源码（[`src/include/group.h#L97-L124`](../../src/include/group.h#L97-L124)）：

```cpp
inline void ncclGroupCommJoin(struct ncclComm* comm, int type) {
  // 用哨兵值 0x1 判断该通信器在此 type 列表里是否“尚未入组”（避免同一组内重复初始化）
  if (comm->groupNext[type] == reinterpret_cast<struct ncclComm*>(0x1)) {
    // (1) 先找同属一个 Clique（同 intraComm0，即同进程多卡 / split 兄弟通信器）的相邻位置
    struct ncclComm** pp = &ncclGroupCommHead[type];
    while (*pp != nullptr && comm->intraComm0 != (*pp)->intraComm0)
      pp = &(*pp)->groupNext[type];
    // (2) 没找到兄弟，则按 commHash 升序插入，保证全局跨进程/多通信器加锁和发射顺序一致防死锁！
    if (*pp == nullptr) {
      pp = &ncclGroupCommHead[type];
      while (*pp != nullptr && (*pp)->commHash < comm->commHash)
        pp = &(*pp)->groupNext[type];
    }
    comm->groupNext[type] = *pp;
    *pp = comm;

    // (3) 为本次入组压入一层 memScoped 临时内存帧
    ncclMemoryStackPush(&comm->memScoped);

    // (4) 仅 Collective 类型初始化 planner：清零 planner 自身，但特意保留 peers 指针！
    if (type == ncclGroupTaskTypeCollective) {
      ncclKernelPlanner::Peer* tmp = comm->planner.peers;
      memset(&comm->planner, 0, sizeof(comm->planner));
      comm->planner.peers = tmp;
    }
  }
  ncclGroupBlocking = comm->config.blocking;
}
```

这段不到 30 行的函数藏着四个极易踩坑的设计细节：
1. **为什么把相同 `intraComm0` 的通信器排在一起（Clique）？** 在单进程控制多张 GPU（或 `ncclCommSplit` 共享通信器）时，它们在组尾 [`doLaunches()`](../../src/group.cc#L264-L277) 中必须按 Clique 分组、用进程内屏障同步轮次发射（详见 [第 01 章 · 第 2.8 节](01_Copy_Engine_Collectives.md#ce-advanced-launch-interactions)）；不同 Clique 按 `commHash` 升序排列则避免多通信器交叉建连时发生死锁。
2. **为什么只清零 `planner` 却特意保住 `planner.peers` 不清零？**
   - [`comm->planner.peers`](../../src/init.cc#L1264-L1267) 是在初始化通信器时从 `memPermanent` 一次性分配的长度为 `nRanks` 的独立数组，清零外层结构体当然不能丢掉它的指针。
   - **更深一层原因**：每个 `peers[r]` 里存着 `sendSeen / recvSeen` 标志位，它是**跨组持久的通信器级快速缓存**（标记“历史上是否已为对端 `r` 检查并登记过 P2P 预连接”）。如果每次入组都清空 `peers` 数组，每次新组都要重新遍历 `p2pSchedule`！正常的旧队列节点会在上一组调度时被全部出队，只有**组发生错误走 [`groupCleanup()`](../../src/group.cc#L373-L378) 时，才会 `memset(comm->planner.peers, 0, ...)`** 强制清零重试。
3. **同组第二次追加跳过初始化**：第二次进入时 `groupNext[type] != 0x1`，跳过清零，否则第二笔任务就会把第一笔抹掉。注意直接 `Send/Recv` 加入的也是 `ncclGroupTaskTypeCollective` 这张列表。
4. **`memScoped` 可能被 Push 两次**：首次走 CE 集合路径时，会先以 `ncclGroupTaskTypeSymRegister` 入组（Push 一次），再以 `ncclGroupTaskTypeCollective` 入组（Push 第二次）；组尾退出循环会分别调用两次 `ncclGroupCommLeave()` 精准配对 Pop 两次。

#### 2. `ncclPlannerSetCapturingGraph()`：多用户流去重链表与同图检查
[`ncclPlannerSetCapturingGraph()`](../../src/enqueue.cc#L2340-L2367) 把同组内每笔调用传入的用户流登记到 `planner->streams` 链表中：
- **快速路径**：如果 `info->stream == planner->streamRecent && planner->streams != nullptr`，说明和上一笔是同一条流，直接返回；
- **查重与图捕获一致性检查**：遍历 `planner->streams`，若找到相同流则直接返回；若走到链表尾说明是新流，调用 `ncclCudaGetCapturingGraph(&graph, info->stream)`，要求**组内所有流要么都未被捕获，要么都正被同一张 CUDA Graph 捕获**，冲突直接返回 `ncclInvalidUsage`；
- **头插登记**：从 `comm->memScoped` 分配一个 `ncclCudaStreamList` 节点插到 `planner->streams` **链表头**。

> **举例**：同组先后传入流 `s0`、`s1`、`s0`（均未捕获）。
> 1. 传入 `s0`：`streams = [s0]`，`streamRecent = s0`；
> 2. 传入 `s1`：新流头插，`streams = [s1 -> s0]`，`streamRecent = s1`；
> 3. 再传 `s0`：遍历命中已有节点，只更新 `streamRecent = s0`，**链表头仍是 `s1`**。
> 因此到了组尾，[`ncclLaunchPrepare()`](../../src/enqueue.cc#L1493-L1501) 会选链表头 **`s1`** 作为 `launchStream`，用 CUDA Event 让 `s1` 等待 `s0`，发射完内核后 [`ncclLaunchFinish()`](../../src/enqueue.cc#L1728-L1730) 再让 `s0` 等待 `s1` 完成。正因为有这张流汇合表，单个 `Task` 结构体不需要自己保存 `cudaStream_t`！

此外，`collTaskAppend()` 和 `p2pTaskAppend()` 还会登记 Profiler 的组事件与 API 事件句柄（`eActivationMask`、`groupApiEventHandle`、`collApiEventHandle / p2pApiEventHandle`）；`ceCollTaskAppend()` 则直接原子读取全局 `ncclProfilerEventMask`。这些字段仅供性能分析，不影响传输路径选择。

---

### 4.2 路径 A：`collTaskAppend()`——普通集合如何入队与分桶

#### 1. 用一笔 256 KiB AllReduce 逐字段追踪
设 4 个 rank，每卡调用 `ncclAllReduce(S, R, 65536, ncclFloat32, ncclSum, comm, stream)`（共 `65536 × 4 = 256 KiB`）。[`collTaskAppend()`](../../src/enqueue.cc#L2453-L2495) 执行入组、登记流、Profiler 埋点后，从 `comm->memPool_ncclTaskColl` 取出清零后的节点 `t` 并按序赋值：

| 写入字段 | 本例写入值 | 后续谁来读 |
| --- | --- | --- |
| `t->func / sendbuff / recvbuff` | `ncclFuncAllReduce / S / R` | 组尾分类、注册、生成 `ncclDevWorkColl` |
| `t->count / root / datatype` | `65536 / 0 / ncclFloat32` | 保留元素数与类型（每个 4 字节） |
| `t->trafficBytes` | `65536 × 4 × 2 = 524288`（512 KiB） | 插入 `collSorter` 分桶、组尾 4× 聚合及通道负载估算 |
| `t->opHost / opDev` | `ncclSum / ncclDevSum` | 分类索引、设备函数选择与代理归约描述 |
| `t->chunkSteps / sliceSteps` | `4 / 2` | `calcCollChunking()` 在 Ring+Simple 下沿用 |
| `planner->nTasksColl` | `0 → 1` | 记录尚未调度的普通集合数量 |
| `planner->collSorter` | 插入 `t`（落在 **48 号桶**） | 组尾 `ncclPrepareTasks()` 一次性取出 |

> **关键提醒**：此时 `planner->collTaskQueue` 还是空的！即使你在 GDB 里看到 `t->algorithm == 0`、`t->protocol == 0`，那只是对象池 `memset(..., 0)` 留下的零值，**绝不是最终选型结果**（真正选型在组尾 `ncclPrepareTasks()` 完成）。

#### 2. `count` 何时变成字节数？`trafficBytes` 又是什么？
看 [`collTaskAppend()` 第 2475–2481 行](../../src/enqueue.cc#L2475-L2481)：
- 只要 `func` 是 **`AllGather` 或 `Broadcast`**，NCCL 立刻执行 `t->count *= elementSize; t->datatype = ncclInt8; elementSize = 1;`。因为这两类操作纯搬运字节、不做数值算术归约，统一归一化为 `ncclInt8` 可以大幅减少编译后的设备核函数特化组合数量，也能让不同数据类型（如 fp16 和 fp32）的 AllGather 在组尾合并到同一个 `(func, op, datatype)` 桶里一起选型！
- 归约类操作（`AllReduce`、`Reduce`、`ReduceScatter`）必须保留真实数据类型才能执行浮点/整数加法。

`trafficBytes` 的公式为 `t->count × elementSize × ncclFuncTrafficPerByte(func, N)`（见 [`ncclFuncTrafficPerByte()`](../../src/enqueue.cc#L86-L93)）。假设 4 个 rank，每笔接口传入的 `count = 65536`、`datatype = ncclFloat32`（每份 256 KiB）：

| 操作 | 本 rank 应用数据范围 | 入队后 `t->count / t->datatype` | 流量系数 | 初始 `t->trafficBytes` |
| --- | --- | --- | :---: | ---: |
| `AllReduce` | 读 256 KiB，写 256 KiB | `65536 / ncclFloat32` | `2` | **512 KiB** |
| `AllGather` | 读 256 KiB，写 1 MiB | `262144 / ncclInt8` | `N (4)` | **1 MiB** |
| `ReduceScatter` | 读 1 MiB，写 256 KiB | `65536 / ncclFloat32` | `N (4)` | **1 MiB** |
| `Broadcast` | 根读 256 KiB，全员写 256 KiB | `262144 / ncclInt8` | `1` | **256 KiB** |
| `Reduce` | 全员读 256 KiB，根写 256 KiB | `65536 / ncclFloat32` | `1` | **256 KiB** |

> **不要混淆 `trafficBytes` 和“真实输入字节数”！** AllReduce 系数 `2` 只是反映“先 ReduceScatter 再 AllGather 大约要跑两趟流量”的**调度估算权重**，用于排序、聚合和通道负载均衡；后面选算法时 [`getAlgoInfo()`](../../src/enqueue.cc#L1923) 用的仍是真实最大收发字节数 `elementSize × ncclFuncMaxSendRecvCount(...)`（本例为 256 KiB）。

#### 3. 彻底吃透 `ncclTaskCollSorterInsert()`：二级指针分桶 + 为什么按降序排？

[`ncclTaskCollSorter`](../../src/include/comm.h#L299-L359) 是 2.28.9 里写得最精妙的小数据结构之一。它用 **1 条单链表 + 81 个二级指针桶入口 `bins[81]`** 实现了近似 O(1) 的无比较排序：

```cpp
// src/include/comm.h (L299-L348 精简注释版)
// UnitLog2 = 10 (1 KiB), MaxLog2 = 30 (1 GiB), BitsPerPow2 = 2 (每 2 倍区间分 4 档)
// BinCount = 1 + (30 - 10) * 4 = 81
inline void ncclTaskCollSorterInsert(struct ncclTaskCollSorter* me, struct ncclTaskColl* x, size_t size) {
  int bin = u32fpEncode(std::min(MaxSize, size) >> UnitLog2, BitsPerPow2);
  bin = BinCount - 1 - bin; // 80 - encode：大流量落小桶号，整条链表按大小“降序”排列！

  if (me->bins[bin] == nullptr) { // 该桶首次有节点
    if (me->binEdge <= bin) {     // 情况 A：新桶比当前所有非空桶都靠后（落到链表最尾部）
      me->binEdge = bin + 1;
      me->bins[bin] = me->tail ? &me->tail->next : &me->head;
      me->tail = x;
    } else {                      // 情况 B：新桶插在中间！往后找第一个非空后继桶 succ
      int succ = bin + 1;
      while (me->bins[succ] == nullptr) succ++;
      me->bins[bin] = me->bins[succ]; // 接管后继桶原来的“前驱 next 指针地址”
      me->bins[succ] = &x->next;      // x 是新桶目前唯一的节点（即尾节点），成为 succ 的新前驱！
    }
  }
  // 无论新桶还是已有桶，统一 O(1) 头插进本桶最前面！
  x->next = *me->bins[bin];
  *me->bins[bin] = x;
}
```

**手算桶号公式**（[`u32fpEncode(x, 2)`](../../src/include/bitops.h#L407-L417)：保留最高位 1 下面的 2 位尾数）：
- **512 KiB**：`x = 512 = 2^9` → `log2x = 9`、`exponent = 9 - 1 = 8`、`mantissa = (512 >> 7) & 3 = 0` → `encode = (8 << 2) | 0 = 32` → **`bin = 80 - 32 = 48`**。
- **128 KiB**：`x = 128 = 2^7` → `log2x = 7`、`exponent = 6`、`mantissa = 0` → `encode = 24` → **`bin = 80 - 24 = 56`**。
- **16 KiB**：`x = 16 = 2^4` → `log2x = 4`、`exponent = 3`、`mantissa = 0` → `encode = 12` → **`bin = 80 - 12 = 68`**。
- 超过 1 GiB 时只截断算桶号的输入，**绝不修改任务真实的 `count`**。由于每 2 倍区间只分 4 档且同桶内直接头插不比较，源码注释明确指出：同桶内最坏有 `(5/4) - 1 = 25%` 的相对大小乱序，换来极致的入队速度。

<a id="task-fig-4"></a>

[![图 4　collSorter 二级指针分桶插入，以及组尾为何反转为升序](task-diagrams/04-coll-sorter-insert.svg)](task-diagrams/04-coll-sorter-insert.svg)

结合图 04，两个困扰初学者的谜题瞬间解开：
1. **为什么 `bins[bin]` 要用二级指针 `ncclTaskColl**`？** 因为一个桶的第一个节点前面可能是 `me->head`，也可能是前一个非空桶尾节点的 `prev->next`。二级指针把“修改 `head`”和“修改 `prev->next`”统一成了同一句 `*me->bins[bin] = x`。尤其看**步骤 4**（再往桶 48 头插 `D`）：`D` 插在 `A` 前面，但桶 48 的尾节点**依然是 `A`**，所以后继桶 `bins[56]`（仍指着 `&A->next`）完全不需要任何修正！
2. **为什么 `collSorter` 要费劲按“降序”排，到了组尾又马上反转为“升序”？** 看图 04 下半部：组尾 [`ncclPrepareTasks()`](../../src/enqueue.cc#L365-L375) 要按 `(func, op, datatype)` 把链表拆进几百个分类槽 `tasksByFnOpTy[index]`。对每个槽只维护一个头指针做 **O(1) LIFO 头插**是最轻量的（省去几百个尾指针），而头插会天然把链表顺序翻转一次！所以入口先排**降序**（大→小），组尾头插分类后就**免费得到一条升序链表（小→大）**，刚好直接喂给 `< 4 * aggBeg->trafficBytes` 从小到大贪心聚合！

---

### 4.3 路径 B：`p2pTaskAppend()`——点对点拆分、地址偏移与预连接标记

#### 1. 直接 `ncclSend()` 为什么也从 `info->recvbuff` 取指针？
在 [`src/collectives.cc`](../../src/collectives.cc#L192-L216) 中，`ncclSend()` 和 `ncclRecv()` 都只有一个数据缓冲区指针，源码索性让两者都填 `info.sendbuff = NULL`、把有效指针统一塞进 `info.recvbuff`。因此 `taskAppend()` 第 2552 行可以用同一句代码调用 `p2pTaskAppend()`，真实方向全靠 `info->coll` 区分：

```cpp
// src/enqueue.cc (L2551-L2553)
p2pTaskAppend(comm, info, info->coll, collAPI,
              (void*)info->recvbuff, info->count, info->datatype, info->root);
```

[`p2pTaskAppend()`](../../src/enqueue.cc#L2369-L2451) 内部会执行 `info->coll = coll;`（为了后续 Profiler API 事件记录正确的单向方向）。这就是为什么 `taskAppend()` 开头必须先用局部变量 `ncclFunc_t collAPI = info->coll;` 保存原始 API 枚举——拆解 `AlltoAll / Gather / Scatter` 循环调用 `p2pTaskAppend()` 时，`p2p->func` 记录单向 `Send/Recv`，而 `p2p->collAPI` 依然完整保留 `ncclFuncAlltoAll`！同时，循环直接调用内部函数 `p2pTaskAppend()`，**不会递归调用公开 `ncclSend/Recv`，也不会每拆一笔就增加组深度**。

节点从 `comm->memPool_ncclTaskP2p` 分配并赋值后，按 FIFO **队尾插入** `peers[peer].sendQueue` 或 `recvQueue`（保证同对端同方向的先后顺序严格不变），随后 `nTasksP2p++`，并递增 `nTasksP2pSend` 或 `nTasksP2pRecv`。

#### 2. 例一：4 rank `AlltoAll` 追踪 rank 1 的收发地址
设单机 4 个 rank，`count = 1024`，`datatype = ncclFloat32`，每段大小 `B = 1024 × 4 = 4096` 字节，每个 rank 的收发区各占 `4B = 16 KiB`（基址记为 `S_i`、`R_i`），未走 CE 集合。[`taskAppend()`](../../src/enqueue.cc#L2585-L2589) 对 `r = 0, 1, 2, 3` 依次追加 1 发 1 收，rank 1 上共追加 **4 发 + 4 收 = 8 个 `ncclTaskP2p`**（包含发给自己、从自己收）：

| 循环 `r` | `peers[r].sendQueue` 源地址 | `peers[r].recvQueue` 目标地址 | 追加后累计发 / 收 |
| :---: | --- | --- | :---: |
| `0` | `S_1 + 0` | `R_1 + 0` | 1 / 1 |
| `1` | `S_1 + 4096` | `R_1 + 4096`（含自身） | 2 / 2 |
| `2` | `S_1 + 8192` | `R_1 + 8192` | 3 / 3 |
| `3` | `S_1 + 12288` | `R_1 + 12288` | 4 / 4 |

<a id="task-fig-5"></a>

[![图 5　AlltoAll 收发地址按哪个 rank 计算](task-diagrams/05-alltoall-offsets.svg)](task-diagrams/05-alltoall-offsets.svg)

**记住一句口诀：发送按目标编号选槽，接收按来源编号落槽。** 任意源 rank `i` 发给目标 rank `j`，发送端取 `S_i + j × B`，接收端落 `R_j + i × B`。所以 rank 1 上 `S_1 + 8192`（发往 rank 2，落入 `R_2 + 4096`）和 `R_1 + 8192`（接收来自 rank 2 的 `S_2 + 4096`）属于相反方向的两笔传输。

#### 3. 例二：`Gather` / `Scatter` 与 16 机 × 8 卡规模推演
- **4 rank、`root = 2`、`B = 4096` 的 [`Gather` / `Scatter`](../../src/enqueue.cc#L2590-L2609)**：
  - **`Gather`**：非根 rank（如 rank 1）只追加 **1 笔发**（`S_1 → peer 2`）；根 rank 2 先追加 1 笔发给自己（`S_2 → peer 2`），再循环 `r = 0..3` 追加 4 笔收（`R_2 + r×B ← peer r`），共 **5 笔**；全通信器合计 8 笔。
  - **`Scatter`**：根 rank 2 先循环 `r = 0..3` 追加 4 笔发（`S_2 + r×B → peer r`），再追加 1 笔收自自己（`R_2 ← peer 2`），共 **5 笔**；非根 rank 只追加 **1 笔收**（`R_1 ← peer 2`）；全通信器合计 8 笔。
  - 如果根 rank 恰好是原地布局（如 Gather 中 `S_2 == R_2 + 2×B`），入口循环**仍会**生成这一对自身收发任务，留到组尾调度时再原地消除。
- **扩展到 16 台 × 8 卡（128 rank）**：此时 `comm->nNodes = 16 != 1`，2.28.9 不走 CE 集合。一次普通 `AlltoAll` 在每个 rank 上生成 128 发 + 128 收 = **256 个主机 Task**（自身 2 个、同机其他 7 卡 14 个、跨机 120 卡 240 个），全通信器总计 `128 × 256 = 32768` 个主机 Task。若每对端 4 KiB，单卡发送区 512 KiB，其中跨机有效数据 `120 × 4 KiB = 480 KiB`。

#### 4. 为什么不直接按 `r = 0..N-1` 建连与调度？`p2pSchedule`、`reverseBits` 与预连接标记

初学者看到 [`p2pTaskAppend()` 第 2415–2448 行](../../src/enqueue.cc#L2415-L2448) 往往会纳闷：已经知道 `peer` 了，为什么还要去反查一张 `comm->p2pSchedule[round]` 表，又要对轮次号做 `reverseBits` 位反转？

**核心原因有二：**
1. **避免网络/NVLink 冲突与拥塞（`ncclP2pSchedule`）**：如果所有 rank 都同时在第 0 步发给 rank 0、第 1 步发给 rank 1，所有人就会在同一时刻挤爆同一张目标卡（Incast 拥塞甚至死锁）！[`ncclP2pSchedule()`](../../src/init.cc#L768-L838) 在通信器初始化时就预算出无冲突置换表：
   - **单节点（如 4 rank）**：第 `delta` 轮中，rank `i` 发给 `(i + delta) % 4`，同时从 `(i - delta + 4) % 4` 接收——每一轮每张卡只发 1 人、只收 1 人，完美错开！
   - **多节点**：先按 `p2pSchedGroupSize` 划分调度组（默认 8），组间偏移采用二次序列 `groupDelta = (x² + x)/2 mod N_pow2`（[`init.cc#L808-L828`](../../src/init.cc#L808-L828)），把跨机通信也均匀错峰打散，再经 `localRankToRank` 映射到全局 rank。
2. **打散通道起点，减少通道争用（`reverseBits`）**：[`ncclP2pChannelBaseForRound()`](../../src/include/channel.h#L19-L31) 对轮次基准做位反转 `reverseBits(base, log2Up(p2pnChannels))`，再用 [`ncclP2pChannelForPart()`](../../src/include/device.h#L270-L272) 取 `(base + part) & (p2pnChannels - 1)`。

以 4 rank 单节点、rank 1、`p2pnChannels = 4`、`p2pnChannelsPerPeer = 2` 为例，整张预计算表如下：

| `round` | 发往 `sendRank` | 接自 `recvRank` | 2 位位反转 `base` | 本轮候选通道 | 对应 rank 1 的本地地址 |
| :---: | :---: | :---: | :---: | :---: | --- |
| `0` | `1`（自身） | `1`（自身） | `00₂ → 00₂ = 0` | 自身跳过预连接 | `S_1 + 4096` 与 `R_1 + 4096` |
| `1` | `2` | `0` | `01₂ → 10₂ = 2` | **通道 2、3** | `S_1 + 8192` 与 `R_1 + 0` |
| `2` | `3` | `3` | `10₂ → 01₂ = 1` | **通道 1、2** | `S_1 + 12288` 与 `R_1 + 12288` |
| `3` | `0` | `2` | `11₂ → 11₂ = 3` | **通道 3、0** | `S_1 + 0` 与 `R_1 + 8192` |

> 看 `base` 列：`0, 2, 1, 3` 而不是 `0, 1, 2, 3`！相邻两轮的通道区间（如第 1 轮用 `{2,3}`、第 2 轮用 `{1,2}`、第 3 轮用 `{3,0}`）被最大程度打散，而且**入队时**已知 `peer` 反查 `round` 标记候选通道，**组尾调度时**按 `round` 正查 `sendRank/recvRank` 取出队首，两次查同一张表保证候选连接和调度通道严丝合缝！

<a id="task-fig-6"></a>

[![图 6　从一笔发送任务到通道预连接](task-diagrams/06-p2p-preconnect.svg)](task-diagrams/06-p2p-preconnect.svg)

在 `p2pTaskAppend()` 中（图 06 上半绿色部分），**只打标记、绝不阻塞建连**（以 rank 1 首次向 peer 2 发送为例）：
1. 跳过自身（`comm->rank != peer`）；
2. 检查 `planner->peers[2].sendSeen` 为假，置为真（通信器级持久缓存，避免重复扫描）；
3. 反查 `p2pSchedule[round].sendRank == 2` 得 `round = 1`，候选通道 `2, 3`；
4. 检查 `comm->channels[channelId].peers[2]->send[1].hasSeen`（`[1]` 是 P2P 专用连接槽；之所以还要在连接对象上再判一次 `hasSeen`，是因为 `ncclCommSplit` 共享通信器之间会共用连接，防止重复建连）；
5. 首次命中则置 `hasSeen = 1`、`p2pOnly = 1`，置位 `comm->connectSend[2] |= (1UL << channelId)`：通道 2、3 合并得 `(1<<2)|(1<<3) = 12 = 0xC`（同理，从 peer 2 接收在 `round = 3`、通道 3 和 0，得 `connectRecv[2] = 0x9`）；
6. 调用 [`ncclGroupCommPreconnect(comm)`](../../src/include/group.h#L127-L132) 把 `comm` 挂入线程局部待预连接链表 `ncclGroupCommPreconnectHead`（用哨兵 `0x1` 去重，标记多个通道也只挂一次）。

---

### 4.4 路径 C：`ceCollTaskAppend()`——集合复制引擎如何保留整次集合

#### 1. 全部 6 个准入条件必须同时成立
回到 [`taskAppend()` 第 2573–2582 行](../../src/enqueue.cc#L2573-L2582)，一条集合调用想走零 SM 占用的硬件复制引擎（CE），必须**同时满足全部 6 项条件**：

| # | 源码条件 | 实际含义与出处 |
| :---: | --- | --- |
| 1 | `comm->symmetricSupport` | [初始化赋值](../../src/init.cc#L1376-L1380)：要求机内全 P2P（`isAllCudaP2p`）、`ncclParamWinEnable()`、`ncclCuMemEnable()` 同时成立 |
| 2 | `comm->nNodes == 1` | 2.28.9 仅支持单节点通信器 |
| 3 | `sendWin && recvWin` | [`ncclDevrFindWindow()`](../../src/dev_runtime.cc#L952-L964) 在已注册窗口表中查到两个指针所在的窗口（此函数只查不注册） |
| 4 | `(sendWin->winFlags & recvWin->winFlags & NCCL_WIN_COLL_SYMMETRIC) != 0` | 发送、接收两个窗口都带集合对称标志 |
| 5 | `comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO` | 通信器配置为零线程块策略（相等判断；可通过配置或 `NCCL_CTA_POLICY=2` 启用） |
| 6 | `ncclCeImplemented(...)` | [`src/ce_coll.cc#L82-L99`](../../src/ce_coll.cc#L82-L99)：能读取 CUDA 驱动版本且 `>= 12050`，且操作为 `AllGather / AlltoAll / Gather / Scatter` 之一 |

> **踩坑提醒**：这段判断完全是**各 rank 本地独立执行的，没有跨 rank 协商回退**！以 `Gather` 为例，即使非根 rank 的 `recvbuff` 不接收最终数据，第 2576 行依然会查找它的窗口。如果某个 rank 漏注册了窗口，只有它自己会回退成 P2P 路径，与其他走 CE 的 rank 发生协议失配甚至死锁。

#### 2. 为什么第一次进入会同时挂入两个队列？
看 [`ceCollTaskAppend()`](../../src/enqueue.cc#L2497-L2543)：

| 挂入对象 | 触发条件与存放队列 | 所属组列表类型 | 谁在组尾消费 |
| --- | --- | --- | --- |
| **`ncclCeInitTask`** | 仅首次触发：`comm->ceColl.baseUCSymReadyPtr == NULL` 且 `ceInitTaskQueue` 为空时，用 `ncclCalloc` 创建并入队 `comm->ceInitTaskQueue` | `ncclGroupTaskTypeSymRegister`（单独压一次 `memScoped`） | [`ncclCommGroupRegisterSymmetric()`](../../src/group.cc#L223-L251) 调用 `ncclCeInit()` 分配同步区再 `free` |
| **`ncclTaskColl`** | 每次命中都从 `memPool_ncclTaskColl` 分配，额外写入 `t->sendWin / t->recvWin`，入队 `planner->collCeTaskQueue` | `ncclGroupTaskTypeCollective`（再压一次 `memScoped`） | [`ncclLaunchPrepare()`](../../src/enqueue.cc#L1438-L1454) 拷贝参数到 `plan->ceCollArgs` 后立刻归还对象池 |

这里有两个极容易忽略的细节：
1. **不增加 `nTasksColl`，不进 `collSorter`**：所以单独一次 CE `AlltoAll` 入队后，你可以同时观察到 `planner->nTasksColl == 0`、`planner->nTasksP2p == 0`，但 `planner->collCeTaskQueue` 非空！组尾调度循环专门额外检查了 `collCeTaskQueue`。
2. **`AllGather` 同样执行字节化转换**：[`ceCollTaskAppend()` 第 2526–2530 行](../../src/enqueue.cc#L2526-L2530) 也会把 `AllGather` 的 `t->count *= elementSize` 并改 `t->datatype = ncclInt8`。因此到了组尾填 `ceCollArgs` 时，CE `AllGather` 的 `nElts` 其实是总字节数（`eltSize = 1`），而 CE `AlltoAll / Gather / Scatter` 的 `nElts` 是原始元素数（`eltSize = ncclTypeSize(datatype)`）。

至此，所有 `taskAppend()` 的入队工作全部完毕！对比一下普通 AlltoAll 与 CE AlltoAll 在 `taskAppend()` 返回瞬间的状态：前者在 rank 1 已经拆出了 **8 个 `ncclTaskP2p`** 和全部本地偏移，后者只留了 **1 个 `ncclTaskColl`**（加上首次的 1 个 `ncclCeInitTask`），具体目标地址留待执行期计算。

---

<a id="sec-prepare"></a>
## 5. 阶段三：组尾 `groupLaunch()` 如何预处理并生成执行计划

当最外层的 `ncclGroupEndInternal()` 把 `ncclGroupDepth` 减到 `0`，且确认无错、有待办工作时，就会把本线程收集好的 `ncclGroupCommHead[]`、`ncclGroupCommPreconnectHead` 和 `ncclAsyncJobs` 打包进 `ncclGroupJob`，正式进入 [`groupLaunch()`](../../src/group.cc#L509-L640)！

### 5.1 阻塞与非阻塞模式，以及 `groupLaunch()` 的 6 步总流程

在 [`ncclGroupEndInternal()`](../../src/group.cc#L703-L748) 中：
- **阻塞模式（`ncclGroupBlocking == 1`）**：保存当前 CUDA 设备，直接在调用线程同步跑 `groupLaunch()`，跑完恢复设备并 `free(groupJob)`；
- **非阻塞模式（`ncclGroupBlocking == 0`）**：将相关通信器异步状态设为 `ncclInProgress`，`pthread_create()` 拉起后台线程经 `ncclAsyncJobMain → groupLaunchNonBlocking → groupLaunch` 推进，主线程立刻返回 `ncclInProgress`。

`groupLaunch()` 严格按以下 **6 步** 推进（省略模拟模式 `simInfo` 与错误出口）：

| 步序 | `groupLaunch()` 的调用链 | 干什么活（读什么 → 写什么） |
| :---: | --- | --- |
| **1** | [`asyncJobLaunch()`](../../src/group.cc#L517-L537) → `ncclP2PPreconnectFunc` | 消化 `groupCommPreconnectHead` 与已有 `asyncJobs`，完成所有被标记的 P2P 通道建连 |
| **2** | [`asyncJobLaunch()`](../../src/group.cc#L540-L569) → `ncclCommGroupRegisterSymmetric` | 按 Clique 消化 `ncclGroupTaskTypeSymRegister` 队列（窗口注册、设备通信器创建、**CE 首次初始化 `ncclCeInit()`**） |
| **3** | [`ncclPrepareTasksAndCollPreconnect()`](../../src/group.cc#L572-L593) | 按 Clique 消化普通集合：挑出对称内核任务 → 分类反转 → 4× 聚合选型 → 按需做集合算法运行时建连 |
| **4** | [`ncclTasksRegAndEnqueue()`](../../src/group.cc#L595-L602) | 逐通信器遍历 `collTaskQueue`，注册缓冲区，生成一一对应的设备工作队列 `collWorkQueue` |
| **5** | [`doLaunches()`](../../src/group.cc#L604-L606) | 先按 Clique 调用 `ncclLaunchPrepare()` 打包全部 `ncclKernelPlan`，再轮次提交发射与流同步（第 6 节详述） |
| **6** | [`ncclGroupCommLeave()`](../../src/group.cc#L615-L633) | 定期轮询 `callbackQueue` 批量回收旧计划，恢复各通信器 `groupNext = 0x1`，Pop `memScoped` 临时栈帧 |

> 注意 [`asyncJobLaunch()`](../../src/group.cc#L399-L456) 的一个小优化：**如果队列里只有 1 个作业，它不创建新线程，直接在当前主线程同步调用 `ncclAsyncJobMain(job)`**；只有 2 个及以上作业（比如单进程多卡同组提交）时才会 `pthread_create()` 并发执行并轮询 `pthread_join()`。

### 5.2 第 1–2 步：P2P 预连接落地与 CE 同步区初始化

1. **P2P 预连接真正发生在这里**（对照 [图 06 下半蓝色部分](#task-fig-6)）：
   - `groupLaunch()` 为每个待预连接通信器构造 `ncclPreconnectJob`（函数指针设为 `ncclP2PPreconnectFunc`），交由 `asyncJobLaunch()` 执行；
   - [`ncclP2PPreconnectFunc()`](../../src/group.cc#L135-L142) 切到目标 CUDA 设备，调用 [`ncclTransportP2pSetup(comm, NULL, 1)`](../../src/transport.cc#L117-L173)（槽位 `connIndex = 1`）；
   - 读取 `comm->connectRecv[recvPeer]` 与 `comm->connectSend[sendPeer]` 掩码，逐通道调用 [`selectTransport<0/1>()`](../../src/transport.cc#L22-L42) 按顺序探测 `p2pTransport`（NVLink/PCIe P2P）、`shmTransport`（共享内存）、`netTransport`（RDMA/Socket）并建立连接；
   - 建连收尾时 [清零 `connectSend / connectRecv` 掩码](../../src/transport.cc#L285-L295)——所以调试想看 `0xC / 0x9`，断点要打在 `p2pTaskAppend()` 里，等到组尾看已经归零了！
   - 注意：`ncclTaskP2p` 只表达逻辑上的点对点语义，底层究竟走 NVLink、SHM 还是网卡 RDMA，全由 `selectTransport()` 决定，**不能把 P2P 任务数或通道数直接等同于 RDMA QP 数量**。
2. **CE 同步区首次初始化**：
   - `ncclCommGroupRegisterSymmetric()` 从 `comm->ceInitTaskQueue` 出队并调用 [`ncclCeInit()`](../../src/ce_coll.cc#L23-L54)，申请并注册大小为 `2 × alignUp(N × sizeof(uint32_t), 16)` 的对称内存作为就绪/完成信号槽（4 个 rank 对应 `2 × 16 = 32` 字节，与用户数据缓冲区完全独立），然后 `free(task)`。

### 5.3 第 3 步：`ncclPrepareTasks()`——为什么入口 3 分流，组尾变成 4 队列？

这是整篇源码里最关键的一道枢纽。看 [图 07](#task-fig-7)，[`ncclPrepareTasks()`](../../src/enqueue.cc#L348-L509) 一次性取走 `collSorter` 的全部降序任务，做完五件事：

<a id="task-fig-7"></a>

[![图 7　普通集合任务怎样分组和选型](task-diagrams/07-coll-sorting.svg)](task-diagrams/07-coll-sorting.svg)

1. **为什么入口 3 分流，到这里冒出第 4 条队列 `collSymTaskQueue`？**
   - 当 `comm->symmetricSupport` 为真时，[`ncclMakeSymmetricTaskList()`](../../src/scheduler/symmetric_sched.cc#L12-L107) 先把整条降序链表扫一遍：检查每个任务的 `sendbuff / recvbuff` 是否落在带 `NCCL_WIN_COLL_SYMMETRIC` 的窗口中且 [`ncclSymkAvailable()`](../../src/scheduler/symmetric_sched.cc#L28-L35) 为真。
   - **为什么对称 GPU 内核不在 `taskAppend()` 当场分流？** 因为它需要看到同组里所有同 `(func, op, datatype)` 的对称任务，把它们打包成一整批（在 `comm->workArgsBytes` 容许的 `nWorks` 范围内），再统一交给 [`ncclSymkPickKernel()`](../../src/scheduler/symmetric_sched.cc#L78-L80) 根据总元素数 `countTotal`、最大单笔 `countMax` 和任务数 `nWorks` 挑选最优专用内核！
   - 命中的任务立刻执行 **`planner->nTasksColl--`**，写入 `devFuncId / nMaxChannels / nWarps`，转入第 4 条队列 **`planner->collSymTaskQueue`**；未命中的剩余任务才继续走常规路径。
2. **按 `(func, opDev.op, datatype)` 分类，顺便把降序翻成升序**：
   - 索引公式：`index = (func × ncclNumDevRedOps + opDev.op) × ncclNumTypes + datatype`（[`enqueue.cc#L367`](../../src/enqueue.cc#L367)）。
   - 用 LIFO 头插进 `tasksByFnOpTy[index]`，正如 [图 04](#task-fig-4) 所示，大任务先插沉底、小任务后插浮头，**自然反转为按大小升序的链表**。
3. **按 `< 4×` 阈值贪心聚合选型**：
   - 复制链头 `aggBeg` 到临时副本 `agg`，只要后续节点满足 **`aggEnd->trafficBytes < 4 * aggBeg->trafficBytes`**（始终和本批**第一项**比，**等于 4 倍就停！**），就把它的 `count` 和 `trafficBytes` 累加进 `agg`。
   - **实例**：同类型求和 AllReduce 三笔输入依次为 256 KiB、512 KiB、1024 KiB，初始 `trafficBytes` 为 512、1024、2048 KiB。前两项满足 `1024 < 4 × 512` 合批选型（临时 `agg.count = 65536 + 131072 = 196608`，等效 768 KiB）；第三项 `2048 == 4 × 512` 不小于四倍，另起一批。注意：**合并的只是选型用的计数，三笔任务的 `sendbuff/recvbuff` 依然各自独立，不会拼接显存！**
4. **调 `getAlgoInfo()` 选算法、协议与线程数，写回本批每个原任务**：
   - [`getAlgoInfo()`](../../src/enqueue.cc#L1918-L1975) 用 `nBytes = elementSize × ncclFuncMaxSendRecvCount(...)` 构造代价表，优先询问外部 Tuner 插件，再由 [`topoGetAlgoInfo()`](../../src/enqueue.cc#L1822-L1912) 找耗时最小的 `(algorithm, protocol)` 并裁剪 `nMaxChannels` 和 `nWarps`（若启用 `NCCL_CTA_POLICY_EFFICIENCY` 且缓冲区已注册，AllGather/ReduceScatter 还可能改选 NVLS）。
   - 算完后写回本批每一个原任务节点，**若选中 `NCCL_PROTO_LL`，还会将 `aggBeg->trafficBytes *= 4`**（[`enqueue.cc#L419`](../../src/enqueue.cc#L419)，因为 LL 有效带宽低、负载重，放大权重使调度器给它更多通道份额）。
5. **按 `collBins[isCollnet][isNvls]` 分 4 桶排进 `collTaskQueue`，并准备运行时建连**：
   - 按 `isCollnet`（外层）× `isNvls`（内层）顺序转移进 `planner->collTaskQueue`，把同调度约束的任务聚成连续段落；
   - 后半段（[`enqueue.cc#L445-L506`](../../src/enqueue.cc#L445-L506)）还会为 NVLS/NVLS_TREE 提前做注册、生成设备工作暂存进 `planner->tmpCollWorkQueue`，并标记首次用到某算法时的运行时连接需求 `algoNeedConnect[algo] = true`。
   - 集合预连接有两条调用链：[`ncclParamSingleProcMemRegEnable()` 关闭](../../src/group.cc#L480-L504)时在主线程直接跑 `ncclPrepareTasks()`，若 `cuMemSupport && needConnect` 再入队 `ncclCollPreconnectFunc`；开启时则把两者打包成 `ncclPrepareTasksAndCollPreconnectFunc` 异步作业交由 `asyncJobLaunch()` 并发跑。

### 5.4 第 4 步：`ncclTasksRegAndEnqueue()`——注册缓冲区并生成 `collWorkQueue`

[`ncclTasksRegAndEnqueue()`](../../src/enqueue.cc#L285-L344) 顺序遍历 `planner->collTaskQueue`，为**每一个普通集合任务**在 `comm->memScoped` 上生成一一对应的 `ncclWorkList` 节点并挂入 `planner->collWorkQueue`：
- 若是 `NVLS / NVLS_TREE`，直接从上一步做好的 `tmpCollWorkQueue` 摘现成节点；
- 否则按需调用 `ncclRegisterCollBuffers()` 做 IPC / 网络缓冲区注册，填写 `ncclDevWorkColl`（地址、偏移、远端地址、`nWarps`、`redOpArg`、`regUsed / netRegUsed`、`profilerEnabled`），若命中 `NCCL_NVLS_REG_BUFFER` 则封装为扩展结构 `ncclDevWorkCollReg`；
- 此时设备工作里的 `channelLo / channelHi / cbd` 还是空的，留给下一步填入。

### 5.5 第 5 步前半：`ncclLaunchPrepare()`——四级优先级、预算切分与 `WorkBatch` 打包

进入 `doLaunches()` 后，对每个 Clique 内的所有通信器先调用 [`ncclLaunchPrepare()`](../../src/enqueue.cc#L1417-L1550)。它的核心是一个 `do ... while` 循环：只要 4 类待办里还有任何剩余，就从 `memPool_ncclKernelPlan` 拿一个新 `ncclKernelPlan`，按严格优先级往里装任务！

<a id="task-fig-8"></a>

[![图 8　组尾如何把四类待办工作编入计划](task-diagrams/08-plan-scheduling.svg)](task-diagrams/08-plan-scheduling.svg)

对照图 08，直接读最核心的优先级调度代码（[`src/enqueue.cc#L1438-L1486`](../../src/enqueue.cc#L1438-L1486)）：

```cpp
// src/enqueue.cc (L1438-L1486 精简注释版)
if (!ncclIntruQueueEmpty(&planner->collCeTaskQueue)) {
  // 【优先级 ①】CE 零 CTA 集合：每次单独占 1 个 Plan，拷贝参数到 memScoped 的 ceCollArgs，
  // 立刻把原 ncclTaskColl 归还对象池，直接将 plan 入队（不走 finishPlan）！
  plan->isCeColl = true;
  plan->ceCollArgs = ncclMemoryStackAlloc<struct ncclCeCollArgs>(&comm->memScoped);
  /* 拷贝 rootRank / nElts / eltSize / sendBuff / recvBuff / func / sendWin / recvWin */
  ncclIntruQueueEnqueue(&planner->planQueue, plan);
  ncclIntruQueueDequeue(&planner->collCeTaskQueue);
  ncclMemoryPoolFree(&comm->memPool_ncclTaskColl, task);
} else {
  if (!ncclIntruQueueEmpty(&planner->collSymTaskQueue)) {
    // 【优先级 ②】专用对称 GPU 内核：独占 1 个 Plan（不与普通集合或 P2P 混排）
    NCCLCHECKGOTO(ncclSymmetricTaskScheduler(comm, &planner->collSymTaskQueue, plan), result, failure);
  } else {
    // 【优先级 ③ & ④】常规 GPU 内核 Plan：先算预算，再先排集合、后排 P2P
    struct ncclKernelPlanBudget budget;
    budget.inArgsBytes  = comm->workArgsBytes - sizeof(struct ncclDevKernelArgs);
    budget.outArgsBytes = plan->persistent ? (1 << 30) : comm->workFifoBytes / 2;

    if (planner->nTasksColl != 0)
      NCCLCHECKGOTO(scheduleCollTasksToPlan(comm, plan, &budget), result, failure);
    // 只有普通集合全部排空（nTasksColl == 0），才允许在当前 Plan 剩余空间里塞入 P2P！
    if (planner->nTasksColl == 0 && planner->nTasksP2p != 0)
      NCCLCHECKGOTO(scheduleP2pTasksToPlan(comm, plan, &budget), result, failure);
  }
  finishPlan(comm, plan); // 对称计划内直接 return；常规计划排布 WorkBatch 并归并 ProxyOp
  if (plan->workBytes != 0) { ncclIntruQueueEnqueue(&planner->planQueue, plan); nPlans += 1; }
}
```

这段调度有四个极其重要的工程设计，初学者务必吃透：

#### 1. 为什么常规 Plan 必须“先排完所有普通集合，才允许排 P2P”？
源码注释（[`enqueue.cc#L1465-L1468`](../../src/enqueue.cc#L1465-L1468)）说得非常清楚：还记得第 2.2 节那个 4-rank 例子吗？**不同 rank 上的 P2P 任务数可以不同**（rank 1 有 1 个 Send，rank 0 有 0 个）。如果先排 P2P，rank 1 可能比 rank 0 更早把当前 Plan 的 `budget` 耗尽，导致不同 rank 在不同的位置切开内核 Plan，进而让后面普通集合的“最短通道优先”分配在不同 rank 上算出不一致的通道号，直接死锁！先排完全体一致的普通集合，再把 P2P 塞进尾部剩余预算（或后续独立 Plan），彻底杜绝分歧。

#### 2. 预算函数 [`testBudget()`](../../src/enqueue.cc#L275-L283) 算的是什么？
`testBudget()` 只检查**描述符元数据的字节数**（`nWorkBatches × sizeof(ncclDevWorkBatch)` 与 `workBytes`），与用户张量有多大毫无关系！满足以下两种容纳方式之一即通过：
- 全塞进内核参数：`batchBytes + workBytes <= budget->inArgsBytes`；
- 批次放内核参数、工作放外部存储：`batchBytes <= budget->inArgsBytes && workBytes <= budget->outArgsBytes`（非 Graph 持久计划时，单 Plan 最多只能占环形工作缓冲区的一半 `workFifoBytes / 2`，防止死锁）。
空间不够时立刻返回，未排完的任务留在队列里，下一轮 `do ... while` 自动开一个新 Plan 继续装。

#### 3. 普通集合如何按 CBD 切通道、算 Chunk？
[`scheduleCollTasksToPlan()`](../../src/enqueue.cc#L519-L777) 分两趟：
- 第一趟粗估本 Plan 能装下多少任务 `nPlanColls`，按 4 种 `kind = 2*isCollnet + isNvls` 统计总流量 `trafficBytes[kind]` 与可用通道数 `nChannels[kind]`，算出每通道目标流量 `trafficPerChannel = max(16 KiB, trafficBytes[kind] / nChannels[kind])`；
- 第二趟逐任务切分：
  - 若是 `isCollnet`：所有通道均分，调用一次 `calcCollChunking()`，填 `devWork->collnet`；
  - 若是非 `isCollnet`（最常见的 Ring / Tree / NVLS 等）：计算 16 字节对齐的最小调度单元 `cellSize = alignUp(divUp(16 KiB, trafficPerByte), 16)`，按连续字节分布 **CBD** 算出首通道 `countLo`、中间通道每个 `countMid`、尾通道 `countHi`（保证总和严丝合缝等于 `task->count`），再分别对 Lo/Mid/Hi 调用 [`calcCollChunking()`](../../src/enqueue.cc#L1979-L2155) 计算 `chunkGrainsLo/Mid/Hi` 和每通道的 `proxyOp`（含 `chunkSize`、`sliceSize`、`nLoops`、`nsteps`）。
- 随后在逐通道循环里为每个参与通道调用 `addWorkBatchToPlan()`，再按需调用 `addProxyOpIfNeeded()`，最后把 `task` 和 `workNode` 从 `planner` 同步出队、移入 `plan->collTaskQueue` 和 `plan->workQueue`（第 7.1 节有完整的 256 KiB 手算推演）。

#### 4. P2P 如何按轮次配对、打包成 `WorkBatch`？
[`scheduleP2pTasksToPlan()`](../../src/enqueue.cc#L1039-L1119) 按 `round = 0 .. nRanks-1` 循环读取 `peers[sendRank].sendQueue` 和 `peers[recvRank].recvQueue` 的队首：
- **自身收发特殊处理**：如果 `sendRank == comm->rank`，必须发和收成对出现（缺一方向报 `ncclInvalidUsage`）；若 `send->buff == recv->buff`（原地自发自收，比如 Gather 根已在目标位），直接出队并把两个 `ncclTaskP2p` 归还对象池，`nTasksP2p -= 2`，不产生任何设备工作！地址不同则保留为本卡拷贝工作。
- **非自身轮次**：缺失方向用 `-1` 字节编码，存在的零字节保留 `0`。[`addP2pToPlan()`](../../src/enqueue.cc#L786-L1027) 检查对端连接的 LL 缓冲、消息阈值 `nChannelsMax * P2pLLThreshold`（默认 16 KiB/通道）及网络/IPC 标志，决定每个方向的协议（LL 或 Simple）、网络/IPC 注册、通道数 `nChannels[dir]`（`-1 → 0`，`0 → 1`，正数在 `nChannelsMin .. nChannelsMax` 之间按 `minPartSize/maxPartSize` 自适应），现场生成 1 份 `ncclDevWorkP2p` 放进 `plan->workQueue`，并在每个参与通道调用 `addWorkBatchToPlan()` 与 `addProxyOpIfNeeded()`。
- **关键的 `WorkBatch` 防死锁约束**（[`addWorkBatchToPlan()`](../../src/enqueue.cc#L110-L180)）：
  - 当新 `Work` 与当前批次的 `workType` 或 `funcId` 不同，或单批总工作字节超过 `NCCL_MAX_DEV_WORK_BATCH_BYTES`（1024 B）时，必须新开一个 `WorkBatch`；
  - 对 P2P 额外有三条硬约束：① 单批最多 `NCCL_MAX_DEV_WORK_P2P_PER_BATCH`（8 个）P2P；② **同一批次不能出现同一个 `p2pRound`**（会复用同一连接冲突）；③ **禁止跨 epoch 合批**（`(p2pRound / 8) != (existingRound / 8)`），强制所有 rank 按相同的 8 轮边界切分批次，彻底防止因批次边界不同导致的死锁！
  - 如果新 `Work` 满足合批条件，但相对 `batch->offsetBase` 超过 `63 × workSize`（超出 64 位位图 `offsetBitset` 的表达范围）或未按 `workSize` 对齐，就设置 `prev->nextExtends = 1` 生成**扩展批次**，GPU 加载时会把它们无缝融合成一个逻辑批次。

最后，四类队列全部清空后，`ncclLaunchPrepare()` 还会完成三件事（[`enqueue.cc#L1488-L1546`](../../src/enqueue.cc#L1488-L1546)）：
1. 设置 `planner->unlaunchedPlansHead = planHead`；
2. **多用户流汇合**：选 `launchStream = planner->streams->stream`，让 `launchStream` 等待其余所有用户流、通信器内部 `deviceStream` 以及隐式发射序流 `launchOrder`；
3. **决定是否走 CUDA 主机回调**：如果处于图捕获（`persistent`）、启用了 `ncclCudaLaunchBlocking`，或之前有未完成的持久流事件，就为含 `hasProxyOps` 的 Plan 通过 `cudaLaunchHostFunc()` 在 `hostStream` 上挂载 `hostStreamPlanCallback()`，并让 `launchStream` 等待 `hostStream`；图捕获还会注册 `persistentDestructor()` 以便 Graph 销毁时回收 Plan。

---

<a id="sec-launch"></a>
## 6. 阶段四：从 Plan 到 GPU 执行、主机代理与内存回收

<a id="sec-finish-plan"></a>
### 6.1 `finishPlan()` 与 `uploadWork()`：`WorkBatch` 排布与三级工作存储

<a id="task-fig-9"></a>

[![图 9　Work 与 WorkBatch 如何解耦索引，以及三级工作存储](task-diagrams/09-work-batch-and-storage.svg)](task-diagrams/09-work-batch-and-storage.svg)

结合图 09，看懂每个常规 Plan 在真正发射前经历的两道精细加工：

1. **[`finishPlan()`](../../src/enqueue.cc#L182-L256)**（在 `ncclLaunchPrepare()` 每轮 Plan 末尾调用，对称计划直接 return）：
   - **线程块兜底**：`plan->threadPerBlock = max(plan->threadPerBlock, NCCL_MIN_NTHREADS)`（若合入了 P2P，前面已抬高到 `NCCL_MAX_NTHREADS`）；
   - **决定存储模式**：检查 `sizeof(ncclDevKernelArgs) + batchBytes + workBytes <= comm->workArgsBytes`，放得下就把 `workStorageType` 提升为最快的 **`ncclDevWorkStorageTypeArgs`**，否则维持 `Fifo`（常规）或 `Persistent`（CUDA Graph）；
   - **Round-Robin 排布 `batchZero[]`**：按通道从小到大轮询出队各通道的 `workBatchQueue`，写进紧跟 `plan->kernelArgs` 后的数组 `batchZero[]`。这样做保证了**每个启用通道的第一个 batch 严格落在 `batchZero[blockIdx.x]`**！同一通道后续的 batch 由前一个 batch 的 `nextJump` 字段记录相对数组下标增量（末尾为 0）；
   - **多路归并 `proxyOpQueue`**：把各通道临时 `wipChannels[c].proxyOpQueue` 按 `opCount`（把最低 tag 位移到最高位，确保集合排在 P2P 之前）多路归并到 `plan->proxyOpQueue`。
2. **[`uploadWork()`](../../src/enqueue.cc#L1151-L1263)**（在发射内核前由 `ncclLaunchKernelBefore_NoUncapturedCuda()` 调用，CE 与对称计划直接 return）：
   - 根据 `workStorageType` 把 `plan->workQueue` 里的共享 `Work` 结构体按 16 字节对齐写入目标存储，并把所有 `batchZero[b].offsetBase` 加上真实起始偏移 `fifoCursor`：
     - **`Args` 模式**：直接写进 `plan->kernelArgs` 尾部（`workBuf = nullptr`），随 `cuLaunchKernel` 一次下发，延迟最低；
     - **`Fifo` 模式**：写入环形缓冲 `comm->workFifoBuf`（若缓冲满则 [`waitWorkFifoAvailable()`](../../src/enqueue.cc#L1122-L1133) 轮询事件回调等待旧内核消费推进），更新 `workFifoProduced`，必要时加写合并屏障 `wc_store_fence()`；
     - **`Persistent` 模式**：因 CUDA Graph 会反复重放不能用易覆盖的 FIFO，在 `deviceStream` 上用 `cudaMallocAsync()` 申请专有持久显存并 `cudaMemcpyAsync()` 上传，通过 `eventCallbackQueue` 异步释放主机暂存区。

### 6.2 `doLaunches()` 与 Clique 发射循环

[`doLaunches()`](../../src/group.cc#L259-L329) 才是真正把 Plan 推给 GPU 的总调度手。它按 `intraComm0` 把组内通信器切成若干 Clique：
- 校验同一个 Clique 内要么全在 CUDA Graph 捕获中、要么全未捕获（混用直接报错）；
- 在 `while (true)` 轮次循环里（同进程多卡且 `NCCL_LAUNCH_MODE=GROUP` 时用分阶段屏障 `ncclCommIntraBarrierIn/Out` 同步每轮发射，防止多卡抢占死锁，详见 [第 01 章 · 第 2.8.2 节](01_Copy_Engine_Collectives.md#ce-advanced-launch-interactions)），从 `comm->planner.unlaunchedPlansHead` 逐个弹出 Plan：
  1. `ncclLaunchKernelBefore_NoUncapturedCuda()` → 执行 `uploadWork()`；
  2. 若 **`plan->isCeColl`** → 调用 [`ncclLaunchCeColl()`](../../src/ce_coll.cc#L589-L609) 分派到 `ncclCeAlltoAll / AllGather / Gather / Scatter`；
  3. 否则 → 调用 [`ncclLaunchKernel()`](../../src/enqueue.cc#L1565-L1664)：设置 `grid = {countOneBits(plan->channelMask), 1, 1}`、`block = {plan->threadPerBlock, 1, 1}`，经 `cuLaunchKernelEx()`（支持 sm90+ CGA Cluster、Mem Sync Domain、Launch Completion Event、Programmatic Stream Serialization 等属性）或 `cuLaunchKernel()` 提交（**对称内核 `isSymColl` 也走此分支**，只是用的是 [`ncclSymmetricTaskScheduler()`](../../src/scheduler/symmetric_sched.cc#L109-L237) 填好的 `kernelFn` 和 `kernelSymArgs`）；
  4. `ncclLaunchKernelAfter_NoCuda()` → 若未挂主机回调，直接调用 `hostStreamPlanTask()` 启动代理与登记回收；
- 全部轮次结束后，调用 [`ncclLaunchFinish()`](../../src/enqueue.cc#L1691-L1735)：在 `launchStream` 记录 `finishedEvent`，推进 `workFifoConsumed` 回调（每推进 `workFifoBytes / 8` 挂一次），推进 `deviceStream`，并让**其余所有用户流等待 `finishedEvent`**！

### 6.3 GPU 端 `ncclKernelMain()` 与 CE 执行端最终读到什么？

常规内核入口 [`ncclKernelMain()`](../../src/device/common.h#L331-L416) 上卡后，**GPU 绝不会去翻 CPU 上的 `planner.peers` 链表**，而是极速完成三步：
1. Block `k` 直接拿 `batchZero[blockIdx.x]`，调用 [`loadWorkBatchToShmem()`](../../src/device/common.h#L130-L240) 按 `workStorageType`（`Args` 或 `workBuf`）把 `offsetBitset` 命中的 `Work` 装入高速共享内存（若 `nextExtends == 1` 则连续融合加载）；
2. 根据 `ncclShmem.funcId` 分派到特化模板或设备函数表；
3. 按 `nextBatchIx` 循环执行下一个批次直到 `-1`。

| 执行路径 | 设备端 / 主机执行入口 | 关键字段如何消费 |
| --- | --- | --- |
| **环形 AllReduce** | [`RunWorkBatch::run()`](../../src/device/common.h#L265-L297) → [`runRing()`](../../src/device/all_reduce.h#L13-L82) | 每个集合计算 `subtn = work->nWarps × 32`，仅 `tid < subtn` 的线程参与；[`ncclCollCbdPart()`](../../src/include/device.h#L316-L342) 算出本通道的 `partOffset / partCount / chunkCount`，直接对 `work->sendbuff / recvbuff` 执行发送、归约和转发 |
| **点对点 P2P** | [`sendrecv.h` 分段](../../src/device/sendrecv.h#L49-L87) → [收发执行](../../src/device/sendrecv.h#L139-L172) | 自身且地址不同走 `reduceCopy()` 本卡拷贝；非自身按 `ncclP2pChannelToPart()` 和 `ncclP2pPartBounds()` 算本通道字节区间，按协议调 `runSend() / runRecv()` |
| **集合复制引擎（CE）** | [`ncclLaunchCeColl()`](../../src/ce_coll.cc#L589-L609) → [`ncclCeAlltoAll()`](../../src/ce_coll.cc#L424-L470) 等 | **直到这一步才计算每个目标的远端地址！** 以 4-rank AlltoAll 的 rank 1 为例：此时才算 `chunkBytes = 4096`，按 `dstRank = (1+r)%4` 枚举目标，发往 rank 2 时源为 `S_1 + 8192`，由 `R_1 + 4096` 算窗口偏移再调 `ncclDevrGetLsaRankPtr()` 得远端 `R_2 + 4096`；前后用 `ncclMemOpSync()` 同步，中间由 [`ncclCeLaunchBatchOps()`](../../src/ce_coll.cc#L274-L364) 提交逐笔 `cudaMemcpyAsync` 或 CUDA 12.8+ 批量复制（与 `NCCL_P2P_USE_CUDA_MEMCPY` 属于不同层级，详见 [第 01 章](01_Copy_Engine_Collectives.md#ce-two-copy-entrypoints)） |

### 6.4 主机代理 `ProxyOp` 在哪一步参与？为何 Plan 还要留着原 Task？

- **为什么已经生成了 `ncclDevWorkColl/P2p`，`Plan` 还要留着 `plan->collTaskQueue` 和 `plan->p2pTaskQueue`？**
  看源码：普通集合（[`enqueue.cc#L706`](../../src/enqueue.cc#L706)）把 `proxyOp->task.coll = task`，点对点（[`enqueue.cc#L951`](../../src/enqueue.cc#L951)）把 `op->task.p2p = p2pTasks[dir]`。到了代理真正上传的 [`uploadProxyOps()`](../../src/enqueue.cc#L1265-L1305) 时，仍需要通过 `op->task` 回读 Profiler 的 `eActivationMask` 和 `eventHandle`！这就是 `Task` 节点必须活到 `reclaimPlan()` 才回收的直接证据。
- **何时决定要不要代理？** 调度阶段调用 [`addProxyOpIfNeeded()`](../../src/enqueue.cc#L99-L108) → `ncclProxySaveOp(comm, op, &needed)`，底层 [`SaveProxy()`](../../src/proxy.cc#L565-L590) 检查对应连接是否注册了 `proxyProgress` 回调；只有需要时才从 `memPool_ncclProxyOp` 分配并挂入通道代理队列，`finishPlan()` 再归并进 `plan->proxyOpQueue`。
- **何时真正唤醒 Proxy 线程？** [`hostStreamPlanTask()`](../../src/enqueue.cc#L1307-L1321) 看到 `plan->proxyOpQueue` 非空时调用 `uploadProxyOps()`（把 Plan 内相对 `opCount` 翻译成通信器全局单调递增 `opCount` 并正式 `ncclProxySaveOp(comm, op, nullptr)`）和 `ncclProxyStart(comm)`。触发入口有两条：
  1. 挂了 CUDA 主机回调时（`plan->isHostCbEnq == true`）：由 `hostStream` 上的 `hostStreamPlanCallback()` 触发；
  2. 常规未捕获流（`!plan->isHostCbEnq`）：在 `doLaunches()` 刚发射完内核后，由 `ncclLaunchKernelAfter_NoCuda()` **立刻直接调用**（注意：并非等 GPU 内核跑完才启动代理，GPU 和 Proxy 必须并行握手推进！）。

### 6.5 任务、计划与临时内存何时释放？（含延迟批回收机制）

| 对象 | 正常路径的回收时刻与机制 |
| --- | --- |
| **CE 集合任务 (`ncclTaskColl`)** | [`ncclLaunchPrepare()`](../../src/enqueue.cc#L1453) 把参数拷贝进 `plan->ceCollArgs` 后**立刻**归还 `memPool_ncclTaskColl` |
| **专用对称内核任务 (`ncclTaskColl`)** | [`ncclSymmetricTaskScheduler()`](../../src/scheduler/symmetric_sched.cc#L212) 写完 `ncclSymkDevWork` 后**立刻**归还 `memPool_ncclTaskColl` |
| **自身同地址的 P2P 收发对** | [`scheduleP2pTasksToPlan()`](../../src/enqueue.cc#L1083-L1092) 确认原地可省略时**立刻**归还两个 `ncclTaskP2p` |
| **`memScoped` 临时对象**（流链表、`WorkList`、`BatchList`、`kernelArgs`、`ceCollArgs`） | `groupLaunch()` 末尾 [`ncclGroupCommLeave()`](../../src/include/group.h#L135-L139) 执行 `ncclMemoryStackPop()` 整帧清空 |
| **普通/对称/CE `Plan` 及挂载的 `Task / ProxyOp`** | **非持久计划**：`hostStreamPlanTask()` 将 `&plan->reclaimer` 压入 MPSC 队列 `comm->callbackQueue`（[`enqueue.cc#L1318`](../../src/enqueue.cc#L1318)）；在后续组退出时每经过 **`GROUP_MAX_RECLAIM_STEPS = 10` 次**（[`group.cc#L18, L621-L626`](../../src/group.cc#L621-L626)），主线程调 `ncclCommPollCallbacks()` 批量触发 [`reclaimPlan()`](../../src/enqueue.cc#L1333-L1384)，把 `collTaskQueue / p2pTaskQueue / proxyOpQueue / plan` 分别归还对应对象池（并 `free` 网络句柄、`kernelSymArgs` 等）。<br>**CUDA Graph 持久计划**：Graph 销毁时触发 [`persistentDestructor()`](../../src/enqueue.cc#L1386-L1394) 入队 `callbackQueue`，由 `reclaimPlan()` 顺带 `cudaFree(plan->workBufPersistent)` |
| **发生错误时的异常清理** | [`groupCleanup()`](../../src/group.cc#L340-L397) 负责离组弹栈、清零 `connectSend/Recv` 掩码、归还未持久计划的 `ProxyOp / Plan`，并 **`memset` 彻底清零 `comm->planner.peers` 数组** |

> **切记**：主机 Task 对象被回收，只代表 NCCL 不再需要这张主机“任务单”，**不代表 GPU 通信已经完成**！应用缓冲区的读写安全必须严格遵守 CUDA Stream 顺序（参见 [`src/nccl.h.in#L537-L541`](../../src/nccl.h.in#L537-L541)）。

---

<a id="sec-practice"></a>
## 7. 端到端数值实战、调试断点与 2.12.12 速查

把前 6 节学完后，用两个完整的端到端数值例子把整条流水线彻底打通！

<a id="worked"></a>
### 7.1 演练一：把一笔 256 KiB AllReduce 从 API 追到 4 个 GPU 线程块

**前提假设**：4 个 rank，单笔 `ncclAllReduce(S, R, 65536, ncclFloat32, ncclSum, comm, stream)`，`comm->nChannels = 4`，代价表选中 `NCCL_ALGO_RING` + `NCCL_PROTO_SIMPLE`，初始 `maxThreads = 256`、`threadThreshold = 64`，无插件覆盖，不走对称核与注册特例（rank 数与通道数恰好都是 4，两者相互独立）。

#### 1. 沿时间线追踪关键数值的变化

| 阶段与源码 | 刚刚算出或写入的值 | 为什么是这个值 |
| --- | --- | --- |
| [① `collTaskAppend()`](../../src/enqueue.cc#L2468-L2491) | `count = 65536`，`trafficBytes = 524288`（512 KiB），入 48 号桶 | 输入 256 KiB，AllReduce 排序系数为 2；尚未选型 |
| [② `getAlgoInfo()`](../../src/enqueue.cc#L1918-L1949) | 单笔 `agg` 的 `nBytes = 262144`（256 KiB） | 选型用真实最大收发字节数，不用 512 KiB 排序权重 |
| [③ `topoGetAlgoInfo()`](../../src/enqueue.cc#L1822-L1844) | 选中 Ring、Simple | 代价表中估算耗时最小的有效组合 |
| [④ 通道和线程裁剪](../../src/enqueue.cc#L1865-L1910) | `nMaxChannels = 4`，`nWarps = 9` | `4 × 256 × 64 = 65536 < 262144`，通道与线程都不缩减；Ring + Simple 额外加 1 个同步 Warp（32 线程），`(256 + 32) / 32 = 9` |
| [⑤ `ncclPrepareTasks()`](../../src/enqueue.cc#L414-L425) | 把 `algorithm / protocol / nMaxChannels / nWarps / devFuncId` 写回原任务 | 选型用的是临时副本 `agg`，必须写回原节点 |
| [⑥ `ncclTasksRegAndEnqueue()`](../../src/enqueue.cc#L301-L336) | `devWork.sendbuff = S`、`recvbuff = R`、`nWarps = 9` | 生成共享 `ncclDevWorkColl` 放入 `collWorkQueue` |
| [⑦ `scheduleCollTasksToPlan()`](../../src/enqueue.cc#L598-L649) | `task->nChannels = 4`，`channelLo = 0`，`channelHi = 3` | 按 CBD 切分出每通道 16384 个元素（64 KiB），见下表手算 |
| [⑧ 写计划与发射](../../src/enqueue.cc#L731-L736) / [`ncclLaunchKernel()`](../../src/enqueue.cc#L1565-L1579) | `channelMask = 0xF`，`grid.x = 4`，`block.x = 288` | 4 位掩码启动 4 个 CTA，每个 CTA `9 × 32 = 288` 线程 |

#### 2. 手算 CBD：为什么 4 个通道恰好各分 64 KiB？
1. 目标每通道流量：`trafficPerChannel = max(16 KiB, 512 KiB / 4) = 128 KiB`；
2. 最小调度单元：`MinTrafficPerChannel = 16 KiB`，`trafficPerByte = 2`，故 `cellSize = alignUp(16 KiB / 2, 16) = 8 KiB`，包含 `elementsPerCell = 8192 / 4 = 2048` 个 float32；
3. 总单元数：`cells = 256 KiB / 8 KiB = 32`；每单元权重 `trafficPerCell = 8 KiB × 2 = 16 KiB`，每通道可拿 `cellsPerChannel = 128 KiB / 16 KiB = 8` 个单元；
4. 分配三段：首通道拿 `cellsLo = 8`，剩余 24 个单元刚好分给 3 个完整通道；源码（[`enqueue.cc#L621-L624`](../../src/enqueue.cc#L621-L624)）把最后一个完整通道转为尾通道（`cellsHi = 8`），留出 2 个中间通道（`nMidChannels = 2`）。因此 `countLo = countMid = countHi = 8 × 2048 = 16384`（`countMid` 指**每个**中间通道的元素数）：

| 通道 (`blockIdx.x`) | 角色 | [`ncclCollCbdPart()`](../../src/include/device.h#L316-L342) 元素范围 `[beg, end)` | 相对 `S/R` 字节偏移 | 负责数据量 |
| :---: | --- | --- | ---: | ---: |
| `0` | 首通道 (`channelLo`) | `[0, 16384)` | `0` | 64 KiB |
| `1` | 中间通道 0 | `[16384, 32768)` | `65536` | 64 KiB |
| `2` | 中间通道 1 | `[32768, 49152)` | `131072` | 64 KiB |
| `3` | 尾通道 (`channelHi`) | `[49152, 65536)` | `196608` | 64 KiB |

核对总量：`16384 + 2 × 16384 + 16384 = 65536`。**1 个主机 Task → 1 份共享 `ncclDevWorkColl` → 4 个通道各自的 `WorkBatch` 指向它 → GPU 上 4 个 CTA 各算各的区间！**

#### 3. 进阶手算：通道内 `calcCollChunking()` 怎样算出 `chunkSize`、`sliceSize` 与 `proxyOp->nsteps`？
另设某单个通道分到 **16 MiB** 的 AllReduce（4 个 rank，Ring + Simple，`comm->buffSizes[NCCL_PROTO_SIMPLE] = 4 MiB`，无注册特例）。常规 CBD 路径每次给 [`calcCollChunking()`](../../src/enqueue.cc#L1979-L2155) 传入 `nChannels = 1`：

| 计算项 | 代入公式与结果 | 含义 |
| --- | --- | --- |
| `stepSize` | `4 MiB / 8 = 512 KiB` | 协议环形缓冲单个槽位大小（`NCCL_STEPS = 8`） |
| `chunkSteps / sliceSteps` | `4 / 2` | 仅 Ring + Simple 沿用接口值，其余算法/协议组合此处取 `1 / 1` |
| `chunkSize / sliceSize` | `2 MiB / 1 MiB` | 一个 Chunk 跨 4 槽，每个 Slice 跨 2 槽（`chunkSize / chunkSteps × sliceSteps`） |
| `nstepsPerLoop` | `2 × (4 − 1) = 6` | `ncclPatternRingTwice`：每轮包含 ReduceScatter 3 步 + AllGather 3 步 |
| `nchunksPerLoop` | `4`（`comm->nRanks`） | 每轮按 rank 数并行覆盖 4 个 Chunk |
| `loopSize / nLoops` | `1 × 4 × 2 MiB = 8 MiB`；`16 MiB / 8 MiB = 2` 轮 | 该通道搬完 16 MiB 需要的总轮数 |
| `proxyOp->nsteps` | `6 × 2 × 4 = 48` | 若该通道连接需要 CPU 代理，Proxy 总共推进的步长计数 |

### 7.2 演练二：同一 rank 上观察混合调用全过程

假设 4 个 rank 都执行以下混合组（未注册对称窗口，走普通路径）：

```cpp
ncclGroupStart();
ncclAllReduce(arIn, arOut, 65536, ncclFloat32, ncclSum, comm, stream); // 256 KiB
ncclAlltoAll(a2aIn, a2aOut, 1024, ncclFloat32, comm, stream);          // 每对端 4 KiB
ncclAllGather(agIn, agOut, 1024, ncclFloat32, comm, stream);           // 本地 4 KiB
ncclGroupEnd();
```

| 暂停观测点 | `nTasksColl` | `nTasksP2p` | 此时 `comm->planner` 里能看到什么 |
| --- | ---: | ---: | --- |
| 第 1 次 `taskAppend()` 返回 | `1` | `0` | `collSorter` 里有 AllReduce（`trafficBytes = 512 KiB`，**桶 48**） |
| 第 2 次 `taskAppend()` 返回 | `1` | `8` | AlltoAll 拆成 4 发 4 收挂入 `peers[0..3]`，原集合仍在排序器 |
| 第 3 次 `taskAppend()` 返回 | `2` | `8` | AllGather 转成 4096 个 `ncclInt8` 入队（`trafficBytes = 16 KiB`，**桶 68**） |
| `ncclPrepareTasks()` 结束 | `2` | `8` | `collSorter` 已清空；`collTaskQueue` 有 2 项（操作不同不能合批选型） |
| `ncclTasksRegAndEnqueue()` 返回 | `2` | `8` | `collWorkQueue` 生成 2 份 `ncclDevWorkColl`；P2P 仍在 `peers` 队列 |
| `ncclLaunchPrepare()` 结束 | `0` | `0` | 2 份集合工作 + 4 份 P2P 工作（每轮发收配对）按预算装入 1 个或多个 `Plan`；计数归零仅表示已打包，不代表传输完成 |

本例共 3 次公开调用 → 10 个主机 Task → 6 份设备 Work（2 集合 + 4 P2P），但启动的 GPU 线程块数只取决于 `countOneBits(plan->channelMask)`，**绝不能把主机 Task 数量直接当成内核启动次数或线程块数**。

### 7.3 推荐 GDB 断点速查表

使用带调试符号构建的本分支时，优先在某一个 rank 进程中下断点（其余 rank 需正常协同运行）：

| 建议断点位置 | 重点观察变量 | 可以直接验证的问题 |
| --- | --- | --- |
| [`src/enqueue.cc:2650`](../../src/enqueue.cc#L2650) | `*info`、`ncclGroupDepth` | 这次公开接口传入了什么，外层有没有显式 Group |
| [`src/enqueue.cc:2580`](../../src/enqueue.cc#L2580) | `sendWin`、`recvWin`、`ceImplemented`、`comm->nNodes`、`comm->config.CTAPolicy` | 6 个 CE 集合准入条件哪一项通过、哪一项未过 |
| [`src/enqueue.cc:2491`](../../src/enqueue.cc#L2491) | `*t`、`t->trafficBytes`、`t->datatype` | 普通集合入桶前的字段、AllGather/Broadcast 是否已字节化 |
| [`src/enqueue.cc:2416`](../../src/enqueue.cc#L2416) | `peer`、`*p2p`、`planner->nTasksP2p` | P2P 子任务方向、`collAPI`、字节偏移和累计计数 |
| [`src/enqueue.cc:2435`](../../src/enqueue.cc#L2435) | `round`、`base`、`channelId`、`comm->connectSend[peer]` | 查表与 `reverseBits` 算出的通道号及置位前后的掩码 |
| [`src/enqueue.cc:2540`](../../src/enqueue.cc#L2540) | `t->sendWin`、`t->recvWin`、`planner->collCeTaskQueue` | CE 集合任务入队及是否同时挂入了 `ceInitTaskQueue` |
| [`src/group.cc:669`](../../src/group.cc#L669) | `ncclGroupDepth` | 这次退出是否减到 0 并触发最外层 `groupLaunch()` |
| [`src/enqueue.cc:399`](../../src/enqueue.cc#L399) | `agg`、`aggBeg`、`aggEnd` | 哪些同类集合触发了 `< 4×` 合批选型，单步后看选出的算法协议 |
| [`src/enqueue.cc:1098`](../../src/enqueue.cc#L1098) | `round`、`sendRank`、`recvRank`、`sendBuff`、`recvBuff` | 哪一发和哪一收配对成同一份 `ncclDevWorkP2p` |
| [`src/group.cc:306`](../../src/group.cc#L306) | `plan->isCeColl`、`plan->isSymColl`、`plan->channelMask`、`plan->workStorageType` | 最终走 CE 发射还是内核发射，Work 走了 Args/Fifo 还是 Persistent |

<a id="sec-v212-table"></a>
### 7.4 2.12.12 与 2.28.9 函数级对照速查表

如果你正在对照旧版 2.12.12 教程翻源码，用下表即可一键映射：

| 场景 | NCCL 2.12.12-1 对应函数与源码 | NCCL 2.28.9-1 对应函数与源码 |
| --- | --- | --- |
| 单独调用一次多 rank `ncclAllReduce` | `ncclAsyncMode() == false` → [`ncclSetupCollKernel()`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L699-L717) → `computeColl()` 当场填工作、代理并发射 | `ncclGroupStartInternal()` → [`taskAppend()`](../../src/enqueue.cc#L2548-L2618) → `collTaskAppend()`；`ncclGroupEndInternal()` 深度归 0 后统一走 `groupLaunch()` |
| 显式组内集合暂存 | `ncclAsyncColl()` 登记通信器，[`ncclSaveAsyncColl()`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L847-L897) 整块拷贝 `ncclInfo` 到 `comm->asyncOps[]` | [`ncclGroupCommJoin()`](../../src/include/group.h#L97-L124) 入组，转为轻量 `ncclTaskColl`，按估算流量进 `collSorter`（或进 `collCeTaskQueue`） |
| 直接 `ncclSend / ncclRecv` | [公开函数各自手动包 `ncclGroupStart/End`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/collectives/sendrecv.cc#L11-L39)，`ncclSaveP2p()` 按 peer 暂存 | 直接调用 [`ncclEnqueueCheck()`](../../src/enqueue.cc#L2620-L2663)，由统一隐式组包住 `p2pTaskAppend()` 进入 `peers[peer]` 队列 |
| 同通信器组内多条流 | [`checkSetStream()`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L626-L635) 发现不同流直接报 `ncclInvalidUsage` | [`ncclPlannerSetCapturingGraph()`](../../src/enqueue.cc#L2340-L2367) 去重登记并校验同图，提交前后用 CUDA Event 汇合与分发 |
| 组尾调度与发射 | [`ncclGroupEnd()`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/group.cc#L210-L371) 先排 P2P，再调 [`ncclSetupAsyncKernels()`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L778-L844) 聚合暂存集合并发射 | [`groupLaunch()`](../../src/group.cc#L509-L640) 组织预连接、对称/CE 初始化、聚合选型与注册，[`doLaunches()`](../../src/group.cc#L259-L329) 按 Clique 调 `ncclLaunchPrepare()` 打包四级 Plan 并提交 |
| “异步”语义区分 | [`ncclAsyncMode()`](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/group.cc#L15-L25) 表示“是否处在 Group 内” | `ncclGroupDepth > 0` 表示组嵌套；`comm->config.blocking` 控制主机 API 是否异步后台推进 `groupLaunch()`；GPU 完成则看 CUDA Stream |

### 7.5 源码核验与主机侧验证范围

本文对入队阶段与核心调度算式进行了独立主机侧验证（从本分支提取 `taskAppend`、三个追加函数、`ncclPlannerSetCapturingGraph`、`ncclGroupCommJoin`、`ncclP2pSchedule`、通道映射、排序器、`ncclCeImplemented`，以及第 7.1 节的资源调整、CBD 切分与 `ncclCollCbdPart` 片段，在简化通信器上以 C++17 编译运行并通过断言）：

- 4 rank 普通 AlltoAll（rank 1）：8 个任务，4 组偏移精准匹配，`connectSend[2] = 12 (0xC)`，`connectRecv[2] = 9 (0x9)`；
- 4 rank Gather / Scatter：根 5 笔、非根 1 笔，方向完全符合第 4.3 节；
- 4 种 CE 操作连续入队：`nTasksColl == 0`、`nTasksP2p == 0`，初始化作业去重后仅 1 个；驱动版本降至 12040 后自动回退为 P2P 展开；
- 边界场景：空集合不建任务、零字节 P2P 保留、单 rank 命中 `ncclLaunchOneRank()`、`minCompCap < 90` 的 FP8 归约返回错误、多条未捕获流成功登记而捕获状态冲突返回 `ncclInvalidUsage`；
- 演练一与演练二：256 KiB AllReduce 断言确认 `nWarps = 9`、`threadPerBlock = 288`、`channelMask = 0xF`、共 32 个单元、每通道 8 单元、四段元素范围首尾相接；混合调用计数依次为 `(1,0) → (1,8) → (2,8)`，桶号 48、68，128 rank AlltoAll 单卡为 128 发 128 收。

> 完整代价表选型、缓冲区注册、组尾提交与 GPU 设备端执行均基于本分支源码逐行推导，未运行真实多卡硬件通信，未测量实际链路带宽或运行耗时。

**读完本文后，遇到任何源码定位问题只需记住三扇门：**
- 想知道一次公开 API 到底拆成了几个主机任务、走了哪条入口，看 [`taskAppend()`](../../src/enqueue.cc#L2548-L2618)；
- 想知道普通集合为何被挑去对称核、为何聚在一起选了某个算法和协议，看 [`ncclPrepareTasks()`](../../src/enqueue.cc#L348-L509)；
- 想知道任务怎样切分通道、打包成 `Plan / Work / WorkBatch` 交给 GPU 和 Proxy 推进，看 [`ncclLaunchPrepare()`](../../src/enqueue.cc#L1417-L1550)、[`doLaunches()`](../../src/group.cc#L259-L329) 与设备端 [`ncclKernelMain()`](../../src/device/common.h#L331-L416)。
