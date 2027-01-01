# NCCL 2.28.9 复制引擎集合通信源码分析

本文对应 `v2.28.9-1`，源码基线为 [`dbc86fd06e8b`](https://github.com/maxiaoxuxu/nccl/commit/dbc86fd06e8b0c4517b95d8958a09ccacf9520c9)。分析覆盖从公开集合通信接口到 CUDA 复制提交的完整链路，示例数值从源码推导。

下文把证据分为三层：**NCCL 源码**确认分支、参数和提交顺序；**CUDA 与 NVIDIA 文档**说明流的执行语义及复制引擎路径的设计；**主机侧对照**检查原函数生成的地址和调用记录。具体硬件引擎编号、实际传输开始时间和实测链路属于运行时观测。

## 1. 先选集合实现，再选单笔连接

<a id="ce-two-copy-entrypoints"></a>

本文的编号用于对照图和章节。**方式 1 是整次集合通信的实现。方式 2、3 是 GPU 点对点连接的两种搬运方法。跨机 RDMA 属于网络连接分支。**

1. **先看整次调用。** `taskAppend()` 检查集合操作和通信器条件。`AlltoAll` 或 `Scatter` 通过检查时，按方式 1 构造集合复制任务。未通过时，这两种操作拆成 `ncclTaskP2p` 收发任务。
2. **再看拆出来的每笔收发。** `ncclTaskP2p` 记录向哪个 rank 发送或从哪个 rank 接收，以及缓冲区和长度。建连时 `selectTransport()` 才把选中的传输实现写入对应连接的 `connector->transportComm`。本例选 `p2pTransport` 的同机连接，可用方式 2 或方式 3。选 `netTransport` 的跨机连接进入网络后端，本例的 InfiniBand 或 RoCE 后端使用网卡执行远程直接内存访问（RDMA）。

[集合任务与拆分判断](../../src/enqueue.cc#L2573-L2612) · [收发任务记录的字段](../../src/enqueue.cc#L2395-L2408) · [按连接选择传输](../../src/transport.cc#L14-L37)

| 图中名称 | 判断范围和源码入口 | 谁搬数据，搬到哪里 |
| --- | --- | --- |
| **方式 1 · 零线程块集合复制** | 整次集合调用通过准入，`ceCollTaskAppend()` → `ncclLaunchCeColl()`。 | `ncclCeLaunchBatchOps()` 提交 CUDA 复制。复制引擎将应用发送段写入对端应用接收段，这个集合计划使用流操作同步。 |
| **方式 2 · GPU 点对点传输，复制引擎跨卡搬** | 已选 `p2pTransport`，启用点对点复制，采用支持复制的写连接，并使用 `NCCL_PROTO_SIMPLE`。 | 发送内核填本卡 `ceDevBuff`，`p2pSendProxyProgress()` 调 CUDA 复制到对端协议槽 `recvFifo`，接收内核再写应用 `recvbuff`。本例的跨卡链路是 NVLink。 |
| **方式 3 · GPU 点对点传输，GPU 内核跨卡搬** | 已选 `p2pTransport`，复制开关关闭，或本笔选用非 Simple 协议（逐对端路径下的 `NCCL_PROTO_LL`，或常规集合下的 `NCCL_PROTO_LL`/`NCCL_PROTO_LL128`）。 | GPU 内核读写对端显存，本例经 NVLink 搬运。以普通 Simple 写连接为例，发送内核直接写对端协议槽，接收内核再写应用 `recvbuff`。 |
| **网络分支 · 网卡 RDMA** | 已选 `netTransport`，且本例选用内置 InfiniBand 或 RoCE 后端。 | 网络代理走 `sendProxyProgress() → ncclNet->isend() → ncclIbIsend()`，由后端向网卡提交 RDMA 写请求。 |

**`NCCL_P2P_USE_CUDA_MEMCPY=1` 对应方式 2。 `NCCL_CTA_POLICY_ZERO` 是方式 1 的条件之一。** 后者可通过 `config.CTAPolicy = NCCL_CTA_POLICY_ZERO` 或环境变量 `NCCL_CTA_POLICY=2` 设置。两种开关分别在[集合复制的准入](#figure-ce-eligibility)和[点对点复制的条件](#p2p-ce-conditions)中展开。 [配置值](../../src/nccl.h.in#L63-L66) · [环境变量覆盖](../../src/init.cc#L1745-L1750) · [集合分支](../../src/enqueue.cc#L2573-L2589) · [点对点回调开关](../../src/transport/p2p.cc#L1127-L1144)

例如两台机器各自有独立的 NVLink 域，机间靠 InfiniBand 或 RoCE。同一次四卡 `AlltoAll` 拆成收发任务后，**rank 0 到同机 rank 1** 若建成 GPU 点对点连接，走方式 2 或方式 3。**rank 0 到跨机 rank 2** 若选中内置 InfiniBand 或 RoCE 后端，走网络 RDMA。两个发送可以在同一次调用中并存。[两机四卡算例](#mixed-node-p2p-copy-engine)

| 想看什么 | 阅读顺序 |
| --- | --- |
| 一次集合怎么同时包含机内与跨机发送 | [第 1.3 节的两机四卡 `AlltoAll` 和 `Scatter`](#mixed-node-p2p-copy-engine) |
| 方式 1 的条件、窗口注册、实际复制 | [第 2 节 · 零线程块集合复制](#ce-collective-path) |
| 方式 1 与隐式保序、同进程多卡屏障的交互 | [第 2.8 节 · 进阶调度交互](#ce-advanced-launch-interactions) |
| 方式 2 的开关、GPU 内核和 CPU 代理 | [第 3 节 · 点对点复制引擎](#p2p-ce-path) |
| 方式 3 如何用 GPU 内核跨卡搬运 | [第 4 节 · 常规 GPU 点对点传输](#p2p-sm-vs-ce) |
| 跨机 RDMA 由谁提交 | [第 5 节 · `netTransport` 网络分支](#p2p-net-rdma-selection) |

<a id="two-level-ce-selection"></a>

### 1.1 总图 · 集合选择、连接选择和实际搬运

对 `AlltoAll` 和 `Scatter`，左栏是**集合调用**进入 `src/ce_coll.cc` 的分支。右栏从 `p2pTaskAppend()` 生成的**逐对端任务**开始，由 `selectTransport()` 在 `p2pTransport`、`shmTransport`、`netTransport` 等传输实现中按连接选择。图 7 展开本例使用的两种连接：绿色与灰色都是 `p2pTransport`，橙色是 `netTransport`。选到 `p2pTransport` 之后，才用复制开关和协议决定这一笔由复制引擎还是 GPU 内核跨卡搬。 [传输选择及连接赋值](../../src/transport.cc#L14-L37) · [计划识别网络连接](../../src/enqueue.cc#L806-L818)

![图 7。NCCL 2.28.9 从 AlltoAll 或 Scatter 入口出发，先判断集合级复制，再分出点对点连接的复制引擎、GPU 内核及网络分支；左侧继续展示两个集合复制函数如何提交同步、解析远端地址和调用 CUDA 复制接口。](ce-diagrams/07-ce-path-selection.svg)

**图 7 · 集合实现、每笔连接和搬运者。** 蓝色是方式 1。右侧先看连接，再看绿色的方式 2、灰色的方式 3，或橙色的网络 RDMA 分支。图中箭头表示函数调用或阶段交接。绿色分支高亮了 **`NCCL_P2P_USE_CUDA_MEMCPY=1`** 和 **CPU 发送代理调用 `cudaMemcpyAsync()`**。[打开图 7 原图](ce-diagrams/07-ce-path-selection.svg)

图只画两机 NVLink 加网卡场景里关心的 GPU 点对点与网络连接。若点对点建连返回错误，沿建连错误处理；它和「连接成功，消息使用低延迟协议」是两种情况。两个复制入口的条件分别见 [集合入队](../../src/enqueue.cc#L2548-L2612) · [组提交派发](../../src/group.cc#L299-L315) · [连接选择](../../src/transport.cc#L14-L37) · [点对点代理进度](../../src/transport/p2p.cc#L750-L798)。

<a id="ce-task-selection"></a>

### 1.2 集合复制条件未通过时，怎样创建收发任务

**图 7 · 第一关未通过，先看任务类型。** `AlltoAll`、`Gather`、`Scatter` 会展开逐对端收发，后续连接才决定使用 GPU 点对点传输或网络分支。其他集合操作按下表保留其集合任务。

| 进入 `else` 后的操作 | `taskAppend()` 添加的任务 |
| --- | --- |
| `AlltoAll` | 针对每个 rank `r` 添加一项发送和一项接收。发送按目标 `r` 取 `sendbuff` 的一段，接收按来源 `r` 写 `recvbuff` 的一段。两个缓冲区上的段起点偏移都是 `r * count * ncclTypeSize(datatype)`。循环也包含本 rank。 |
| `Gather` | 每个 rank 添加一项发往 `root` 的发送任务。`root` 按来源 rank 添加接收任务。 |
| `Scatter` | `root` 按目标 rank 添加发送任务。每个 rank 添加一项从 `root` 接收的任务。 |
| 其他集合操作，例如 `AllGather`、`Broadcast`、`AllReduce`、`ReduceScatter` | 调用 `collTaskAppend()`，保留原操作种类并存入 `planner->collSorter`。后续在 `ncclPrepareTasks()` 中，若 `comm->symmetricSupport` 为真且缓冲区带 `NCCL_WIN_COLL_SYMMETRIC`，符合条件的操作会先由 `ncclMakeSymmetricTaskList()` 分流至对称 GPU 内核队列 `collSymTaskQueue`；其余任务才进入常规集合调度。 |

**四卡 `AlltoAll` 算例。** 假设每个 rank 的参数都合法，且各 rank 的通信器策略均为 `NCCL_CTA_POLICY_DEFAULT`。第 2580 行的策略等式为假，rank 1 循环到 `r=3` 时，`p2pTaskAppend()` 分别登记「把本地发送槽 `[3]` 交给 rank 3」和「把 rank 3 发来的数据写入本地接收槽 `[3]`」。四卡下每个 rank 共登记四项发送和四项接收。这些 `ncclTaskP2p` 进入 `planner->peers[r]` 的发送或接收队列，后续由 `scheduleP2pTasksToPlan()` 组装计划。应用仍然只调用一次 `ncclAlltoAll()`。其中发给本 rank 的工作属于本卡复制，设备侧的 `isCopy` 分支单独处理。 [本卡复制判定](../../src/device/sendrecv.h#L139-L158) · [策略宏](../../src/nccl.h.in#L62-L67) · [分支条件与任务参数](../../src/enqueue.cc#L2573-L2612) · [点对点任务入队](../../src/enqueue.cc#L2395-L2413) · [计划调度](../../src/enqueue.cc#L1465-L1475)

<a id="mixed-node-p2p-copy-engine"></a>

### 1.3 两机四卡算例 · AlltoAll 与 Scatter

#### AlltoAll：每个 rank 都向各目标发数据

假设机器 A 上是 rank 0、rank 1，机器 B 上是 rank 2、rank 3。两台机器各有独立的 NVLink 域，跨机使用 InfiniBand 或 RoCE。四个 rank 共用一个通信器，`comm->nNodes == 2`。这一节选 rank 0 发出的两笔收发，分别跟到同机 GPU 和跨机网卡。

本例 `comm->nNodes == 2`，按[图 7](#two-level-ce-selection)进入 `p2pTaskAppend()` 路径。两笔发送的连接和应用地址如下。

令 `segmentBytes = count * ncclTypeSize(datatype)`，每个 rank 的应用发送缓冲区按目标 rank 排列，接收缓冲区按来源 rank 排列。

| 同一次 `AlltoAll` 里的发送 | 应用数据的起点与终点 | 选中的连接和执行者 |
| --- | --- | --- |
| **rank 0 → rank 1，同机** | rank 0 的 `sendbuff + 1 * segmentBytes` → rank 1 的 `recvbuff + 0 * segmentBytes` | 本例选 `p2pTransport`，跨 GPU 的链路是 NVLink。默认由 GPU 内核搬，属于方式 3。启用点对点复制并满足下文条件时，由复制引擎搬这段跨卡数据，属于方式 2。 |
| **rank 0 → rank 2，跨机** | rank 0 的 `sendbuff + 2 * segmentBytes` → rank 2 的 `recvbuff + 0 * segmentBytes` | 选 `netTransport`。本例的内置 InfiniBand 或 RoCE 后端用网卡执行 RDMA，对应图 7 的橙色分支。 |

#### 两笔收发怎样选到不同的连接

1. **选连接。** 需要建连时，`ncclP2PPreconnectFunc()` 调用 `ncclTransportP2pSetup()`，后者调用 `selectTransport()`。检查使用本端和对端的 rank 信息。`canConnect()` 成功后写入该通道、该对端、该方向的 `connector->transportComm`。本例无跨机 NVLink，GPU 对等访问和共享内存的主机检查均排除 rank 0 到 rank 2，于是这笔用 `netTransport`；rank 0 到 rank 1 走符合拓扑条件的 `p2pTransport`。 [预建连接](../../src/group.cc#L135-L141) · [连接选择](../../src/transport.cc#L14-L37) · [GPU 对等主机检查](../../src/graph/paths.cc#L282-L295) · [共享内存主机检查](../../src/transport/shm.cc#L75-L95)
2. **按连接创建工作和代理操作。** `scheduleP2pTasksToPlan()` 调用 `addP2pToPlan()`，按对端读取 `connector->transportComm` 并识别网络方向，准备相应的设备收发工作和代理操作。代理通用循环 `progressOps()` 通过 `op->progress` 调用本连接的传输回调。 [调度到计划](../../src/enqueue.cc#L1078-L1099) · [识别网络字段](../../src/enqueue.cc#L806-L818) · [添加代理操作](../../src/enqueue.cc#L1011-L1019) · [代理调用](../../src/proxy.cc#L754-L762)

<a id="scatter-two-level-copy-path"></a>

#### Scatter：根 rank 向各目标发数据

**图 7 · 用 `Scatter` 对照整次集合和每笔连接。** 两个独立 NVLink 域靠网卡互连时，本次通信拆成逐目标发送。同机和跨机两列分别说明搬运者。四张 GPU 在一个受支持的 NVLink 域内且满足全部准入时，整次操作走方式 1。

沿用上面 AlltoAll 的 rank 布局，取 `root=0`，采用非原地缓冲区。`count` 是每个 rank 接收的元素数。设 `chunkBytes = count * ncclTypeSize(datatype)`，根 rank 的应用发送缓冲区按目标 rank 划段，每个接收 rank 都从自己应用的 `recvbuff` 起点写入。与 `AlltoAll` 不同的是发送者只有 root，传输层的连接判断沿用同一套逻辑。 [接口定义](../../src/nccl.h.in#L480-L492) · [公共入口](../../src/collectives.cc#L179-L190)

| 场景 | 整次 `Scatter` 的入队结果 | root → rank 1 | root → rank 2 |
| --- | --- | --- | --- |
| **两台机器，机内已选 `p2pTransport`，点对点复制开关关闭** | `taskAppend() → p2pTaskAppend()`，root 为每个目标登记发送。 | **方式 3**。GPU 内核经 NVLink 搬 `sendbuff + 1 * chunkBytes` 对应的数据段。 | **网络 RDMA**。`netTransport` 把 `sendbuff + 2 * chunkBytes` 对应段交给 InfiniBand 或 RoCE 后端。 |
| **同样跨两台机器，机内点对点写连接已启用复制，本笔采用 `Simple`** | 仍拆成同样的收发任务。 | **方式 2**。GPU 内核填本卡协议槽，复制引擎跨 NVLink，接收内核写应用区。 | **网络 RDMA**。仍用独立的网络连接与后端提交。 |
| **四张 GPU 均在一个受支持的 NVLink 域，满足[方式 1 的全部准入条件](#figure-ce-eligibility)** | **方式 1**。`ceCollTaskAppend() → ncclLaunchCeColl() → ncclCeScatter() → ncclCeLaunchBatchOps()`。 | root 给 rank 1 的应用接收地址生成复制项。 | root 给 rank 2 的应用接收地址生成复制项。非 root 不生成复制项，参与前后同步。 |

[普通 Scatter 的任务生成](../../src/enqueue.cc#L2580-L2585) · [逐目标生成发送与接收](../../src/enqueue.cc#L2600-L2609) · [零线程块 Scatter 派发](../../src/ce_coll.cc#L589-L605) · [根端寻址和同步](../../src/ce_coll.cc#L479-L530)

<a id="ce-collective-path"></a>

## 2. 方式 1 · 零线程块集合复制

这条路径从整个集合调用的准入开始，通过对称窗口计算远端用户地址，由 `ncclCeLaunchBatchOps()` 将应用缓冲区之间的复制提交给 CUDA。

### 2.1 概念 · 窗口、复制清单和数据搬运

假设 rank 1 需要把自己显存里的两个 `int32` 整数 `[130, 131]` 发给 rank 3。`AlltoAll` 规定 rank 1 从自己的发送槽 `[3]` 取数据，rank 3 把数据放进自己的接收槽 `[1]`。两个槽里的数字分别表示目标 rank 和来源 rank。后文一直用这笔复制。

| 概念 | 具体是什么意思 |
| --- | --- |
| 对称内存能力 | 通信器有条件建立一套 GPU 显存地址映射，让 rank 1 能算出 rank 3 接收缓冲区的地址。这个能力由 `comm->symmetricSupport` 表示。实际可用的窗口由每个 rank 注册自己的缓冲区后建立。 |
| 复制清单 | 主机上的三组数组。对第 `i` 笔复制，`srcs[i]` 存从哪读，`dsts[i]` 存往哪写，`sizes[i]` 存搬多少字节。这笔数据在显存里，CPU 填清单时只写地址和字节数。 |
| 数据复制 | NCCL 提交设备到设备复制，指定从 rank 1 的发送槽读 8 字节，写到映射后的 rank 3 接收槽。待 CUDA 执行后，写入的是 `[130, 131]` 的原始字节。 |

复制引擎（Copy Engine，源码简称 `CE`）是 GPU 上执行数据搬运的硬件。`NCCL_CTA_POLICY_ZERO` 是零线程块策略，CTA 指 CUDA 线程块。源码中 `doLaunches()` 对 `isCeColl` 计划调用 `ncclLaunchCeColl()`，数据由 CUDA 复制接口提交。NVIDIA 把这条路径描述为利用专用复制引擎卸载通信内核。看到任意一次 `cudaMemcpyAsync()` 调用，只能据其参数判断所提交的复制类型和地址。 [提交分支](../../src/group.cc#L300-L310) · [NVIDIA 对 NCCL 2.28 复制引擎的说明](https://developer.nvidia.com/blog/fusing-communication-and-compute-with-new-device-api-and-copy-engine-collectives-in-nvidia-nccl-2-28/)

#### 对称内存能力和对称窗口

在 `initTransportsRank()` 末尾，通信器保存下面的判断。

```cpp
comm->symmetricSupport = comm->isAllCudaP2p
                      && ncclParamWinEnable()
                      && ncclCuMemEnable();
```

- `isAllCudaP2p` 表示同一拓扑组的 GPU 之间满足源码检查的 CUDA 对等访问条件。对等访问让一张 GPU 可以直接访问映射到自己 CUDA 地址空间里的另一张卡的显存。
- `ncclParamWinEnable()` 检查是否启用 NCCL 窗口功能。`ncclCuMemEnable()` 检查是否启用 CUDA 虚拟内存功能，NCCL 用它把显存分配映射到自己安排的虚拟地址。
- `symmetricSupport` 是通信器能力。应用随后要用 `ncclCommWindowRegister(..., NCCL_WIN_COLL_SYMMETRIC)` 注册各 rank 对应的缓冲区，`taskAppend()` 才能根据实际传入的指针找到 `sendWin` 和 `recvWin`。

**对称的是窗口布局和用于通信的偏移。** 对应缓冲区在各自窗口中的偏移一致，各 rank 本地的指针值和数据内容可以不同。[图 1](#figure-window-registration) 用 `A + 4096` 和 `B + 4096` 说明怎样找到两个窗口中的同一偏移。可直接读写的 rank 组（Load/Store Accessible team，源码简称 `LSA team`）给这套映射提供组内编号。在 `comm->nNodes == 1` 时，该组覆盖通信器的全部 rank。

源码见 [能力赋值](../../src/init.cc#L1376-L1380)、[CUDA 对等访问检查](../../src/transport.cc#L76-L114)、[窗口成员赋值](../../src/dev_runtime.cc#L463-L496) 和 [可直接读写的 rank 组初始化](../../src/dev_runtime.cc#L57-L80)。对应的注册约定见 [NCCL 2.28.9 对称窗口说明](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#window-registration)。

### 2.2 结构体和变量怎样串起来

上节的窗口、清单和实际复制，在源码里分别对应三个数据层次。`ncclDevrWindow` 描述已经注册的内存，`ncclTaskColl` 和 `ncclCeCollArgs` 带着这次操作的参数前进，`ncclCeBatchOpsParams` 最后保存 CUDA 所需的每笔地址和长度。下表可以对照总图的每次赋值。

| 对象或成员 | 从哪里赋值 | 下一步给谁用 |
| --- | --- | --- |
| `ncclInfo` | `ncclAlltoAll()` 等公开入口填入 `coll`、`sendbuff`、`recvbuff`、`count`、`datatype`、`root`、`comm`、`stream`。 | `ncclEnqueueCheck()` 检查参数，`taskAppend()` 用它决定通信路径。 |
| `ncclDevrWindow` | `symWindowCreate()` 记录注册起始地址 `userPtr`、长度 `size`、注册标志 `winFlags`，并把分配区域的偏移与窗口在该分配内的偏移相加，得到 `bigOffset`。 | `ncclDevrFindWindow()` 根据用户指针找到窗口，`ncclDevrGetLsaRankPtr()` 用窗口偏移和目标 rank 计算远端地址。 |
| `ncclDevrState` 的 `lsaFlatBase`、`bigSize` | `symMemoryMapLsaTeam()` 保留一整段 GPU 虚拟地址空间，起点存入 `lsaFlatBase`。`ncclDevrInitOnce()` 设置每个 rank 的区域步长 `bigSize`。 | 某个 rank 的虚拟区域从 `lsaFlatBase + lsaRank * bigSize` 开始。补上窗口偏移和窗口内偏移，得到目标指针。 |
| `ncclCeInitTask` | `ceCollTaskAppend()` 首次发现同步资源尚未分配时，把包含 `comm` 的任务放入 `ceInitTaskQueue`。 | `ncclCommGroupRegisterSymmetric()` 取出该任务并调用 `ncclCeInit()`。 |
| `ncclTaskColl` 和 `collCeTaskQueue` | `ceCollTaskAppend()` 保存 `ncclInfo` 的字段及窗口查找得到的 `sendWin`、`recvWin`，并调用 `ncclPlannerSetCapturingGraph()` 记录 stream。 | `ncclLaunchPrepare()` 从队列逐项取出。每项生成一个 `ncclKernelPlan`，设置 `isCeColl = true`。 |
| `ncclKernelPlan::ceCollArgs` | `ncclLaunchPrepare()` 填入 `func`、`rootRank`、`nElts`、`eltSize`、`sendBuff`、`recvBuff`、`sendWin`、`recvWin`。 | `ncclLaunchCeColl()` 取 `planner.streams->stream` 并按 `func` 分派。具体实现用 `nElts * eltSize` 算字节数，用 `recvWin` 算远端地址。`sendWin` 参与入口的窗口资格检查，并保留在计划参数里。 |
| `ncclComm::ceColl` | `ncclCeInit()` 设置 `ceSyncWin`、两组同步数组的偏移和指针、初始轮次与批次参数。 | `ncclMemOpSync()` 读取同步窗口和状态。`ncclCeFinalize()` 销毁同步资源。 |
| `ncclCeBatchOpsParams` | 各操作实现填入 `srcs[]`、`dsts[]`、`sizes[]`，每追加一笔就增加 `numOps`。 | `ncclCeLaunchBatchOps()` 提交实际的 `numOps` 笔复制。编译使用 CUDA 12.8 及以上时，结构体还含有批量接口用的 `attrs`、`attrIdxs`、`numAttrs`。 |

`AllGather` 在 `ceCollTaskAppend()` 会先把 `count` 乘上原始元素大小，再把 `datatype` 改成 `ncclInt8`。这一步将任务的计数口径改成字节，因此后续 `nElts * eltSize` 仍是原始的每 rank 数据字节数。

源码入口见 [公开接口](../../src/collectives.cc#L80-L104)、[通信器任务与计划](../../src/include/comm.h#L191-L271)、[复制引擎结构体](../../src/include/ce_coll.h#L14-L56)、[窗口创建](../../src/dev_runtime.cc#L463-L498)、[任务入队](../../src/enqueue.cc#L2497-L2542) 和 [计划生成](../../src/enqueue.cc#L1417-L1454)。

### 2.3 支持的操作和准入条件

**在 NCCL 2.28.9，方式 1 只实现了四种集合操作。四种操作共用 `taskAppend()` 第 2580 行的同一组准入条件。** 判断分两部分：`ncclCeImplemented()` 看操作类型和驱动版本，外层 `if` 再合上通信器与本次缓冲区条件。满足准入后才生成复制引擎任务。

#### 2.3.1 支持清单与不支持的原因

**下表判断方式 1，即整次集合调用能否进入 `ce_coll.cc`。** 表中的八种集合操作，都有可在常规执行中对符合条件的机内发送使用方式 2 的路径。逐项结论、触发条件和不使用的原因见[第 3.1.1 节](#collectives-using-p2p-ce)。

`ncclCeImplemented()` 检查操作是否在支持列表里，`ncclLaunchCeColl()` 列出实际可提交的实现。以下将两处 `switch` 与公开接口、设备侧实现对照。 [支持列表](../../src/ce_coll.cc#L82-L99) · [复制引擎分派](../../src/ce_coll.cc#L589-L609)

| 集合通信 | 复制引擎集合路径 | 实现或不支持的原因 |
| --- | --- | --- |
| `AllGather` 全收集 | 支持 | `ncclCeAllGather()`。 |
| `AlltoAll` 全互换 | 支持 | `ncclCeAlltoAll()`。 |
| `Gather` 收集到根 rank | 支持 | `ncclCeGather()`。 |
| `Scatter` 从根 rank 分发 | 支持 | `ncclCeScatter()`。 |
| `Broadcast` 广播（含旧入口 `ncclBcast()`） | 不支持 | 广播只要求把根 rank 的原始数据复制给其他 rank。2.28.9 的支持列表和提交分派均无 `Broadcast` 分支。`ncclBcast()` 也调用 `ncclBroadcast()`。 [广播接口](../../src/nccl.h.in#L377-L403) · [旧入口转发](../../src/collectives.cc#L120-L137) |
| `AllReduce` 全归约 | 不支持 | 要先按 `op` 合并各 rank 的同位置元素，再让每个 rank 得到完整结果。例如环形实现先用 `directRecvReduceDirectSend()` 做归约，再用 `directRecvCopyDirectSend()` 转发已归约的块。 [接口](../../src/nccl.h.in#L405-L416) · [环形实现](../../src/device/all_reduce.h#L49-L73) |
| `ReduceScatter` 归约分发 | 不支持 | 各 rank 得到的是**归约后的结果块**。例如环形实现用 `recvReduceSend()` 合并并继续发送，用 `recvReduceCopy()` 写入最终块。 [接口](../../src/nccl.h.in#L418-L434) · [环形实现](../../src/device/reduce_scatter.h#L37-L53) |
| `Reduce` 归约到根 rank | 不支持 | 根 rank 需要的是所有输入按 `op` 合并后的结果。例如环形实现的中间 rank 用 `recvReduceSend()`，根 rank 用 `recvReduceCopy()`。 [接口](../../src/nccl.h.in#L363-L375) · [环形实现](../../src/device/reduce.h#L39-L51) |

**为什么复制解决不了归约。** 两张卡分别有 `2` 和 `3`，设置 `op = ncclSum`，对应结果应为 `5`。`ncclCeCollArgs` 没有归约运算字段，`ncclCeBatchOpsParams` 记录源地址、目标地址、字节数和复制属性。[CUDA 复制接口](#figure-cuda-copy-api)按这些参数搬数据，无法将 `2` 和 `3` 按 `ncclSum` 合并。 [复制参数结构](../../src/include/ce_coll.h#L35-L56) · [CUDA 提交](../../src/ce_coll.cc#L274-L364)

**为什么源码里还能看到 `Broadcast`。** `ceCollTaskAppend()` 中的 `AllGather || Broadcast` 只做计数到字节的换算。正常入口先调用 `ncclCeImplemented()`，`Broadcast` 在这里返回 `false`，因此不会进入 `ceCollTaskAppend()`。 [计数换算](../../src/enqueue.cc#L2519-L2530) · [路径选择](../../src/enqueue.cc#L2573-L2584)

`ncclSend()`、`ncclRecv()` 在 `taskAppend()` 入口直接登记点对点任务。其他集合通信的常规任务生成规则见[第 1.2 节](#ce-task-selection)。 [点对点入口](../../src/enqueue.cc#L2548-L2555)

#### 2.3.2 四种操作共用的准入条件

**图 7 · 方式 1 的准入。`NCCL_CTA_POLICY_ZERO` 是方式 1 的条件之一。** 这里是总图第一关的完整条件。

<a id="figure-ce-eligibility"></a>

![图 6。左侧判断支持列表与驱动，右侧判断通信器与窗口，两组汇合后选择复制引擎或常规入队。](ce-diagrams/06-ce-eligibility.svg)

**图 6 · 复制引擎准入判断。** 两组检查是同一个 `if` 的输入，图 2 从该判断继续跟进 `AlltoAll` 的调用流程。选择以后，四种操作按 `args->func` 分派，各自构造复制清单。 [打开图 6 原图](ce-diagrams/06-ce-eligibility.svg)

本次调用的 `ncclInfo` 到达 `taskAppend()` 后，空集合操作提前返回，单 rank 走 `ncclLaunchOneRank()`。对非空、多 rank 的集合操作，`taskAppend()` 按下表判断是否生成复制引擎任务。**「条件未通过」指第 2580 行的 `&&` 表达式为 `false`，表示本次调用在入队时选了另一条实现路径。**

| 条件 | 2.28.9 的具体判断 |
| --- | --- |
| 操作类型和 CUDA 驱动 | `ncclCeImplemented()` 要求驱动版本读取成功、`driverVersion >= 12050`，且操作属于上节的四种。它虽收到 `red` 和 `ty`，函数体没有用它们判断。 |
| 对称窗口能力 | `comm->symmetricSupport` 为真。它的组成条件与含义见第 2.1 节的对称窗口说明。 |
| 拓扑范围 | `comm->nNodes == 1`。`initTransportsRank()` 按每个 rank 的 `topoRanks.ringRecv[0]` 分组计数。多节点 NVLink 下，拓扑融合输入可以来自整个互连组。应以初始化得到的 `comm->nNodes` 为准。官方 2.28.9 文档的支持范围是单一 NVLink 域，包括多节点 NVLink 域。 |
| 两个缓冲区 | `sendWin` 与 `recvWin` 均可按本次调用的指针查到，且两个窗口都带 `NCCL_WIN_COLL_SYMMETRIC`。底层显存需为 `cuMem` 分配（如通过 `ncclMemAlloc()` 分配，普通 `cudaMalloc()` 无法取得 `cuMem` 句柄），且窗口相对该分配基址的偏移需按 `NCCL_WIN_REQUIRED_ALIGNMENT`（4096 字节）对齐，经 `ncclCommWindowRegister()` 注册完成后再发起集合通信。 |
| 通信器策略 | `comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO`。通过 `ncclCommInitRankConfig()` 设置 `config.CTAPolicy`，或设置 `NCCL_CTA_POLICY=2`。初始化会用已设置的环境变量覆盖配置值。注意：若已注册对称窗口但策略非 `NCCL_CTA_POLICY_ZERO`，`AllGather` 等操作进入 `collTaskAppend()` 后可能被 `ncclMakeSymmetricTaskList()` 分流至对称 GPU 内核（`collSymTaskQueue`），而非退回普通环形传输。 |

下面是四种操作共同使用的准入判断。

```cpp
if (comm->symmetricSupport && comm->nNodes == 1 &&
    sendWin && recvWin &&
    (sendWin->winFlags & recvWin->winFlags & NCCL_WIN_COLL_SYMMETRIC) &&
    comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO && ceImplemented) {
  NCCLCHECK(ceCollTaskAppend(comm, info, sendWin, recvWin, opDev));
} else {
  // AlltoAll、Gather、Scatter 分别展开为内部点对点任务。
  // 其余集合操作调用 collTaskAppend(comm, info, opDev)。
}
```

图 6 底部对应入队后的两项选择。[图 5](#figure-cuda-copy-api)比较 CUDA 复制接口，[图 4](#figure-stream-sync-and-copy)说明单播与多播同步。

`Gather` 的非根 rank 在公共接口注释中可以不使用 `recvbuff`，`Scatter` 的非根 rank 可以不使用 `sendbuff`。复制引擎分支却在**各 rank 本地**查找两个窗口，要求两边都命中。空指针无法命中窗口；若开启 `NCCL_CHECK_POINTERS`，还可能在 `ArgsCheck()` 处先被拒绝。`Gather` 的非根 rank 还会读取自身 `args->recvBuff` 相对 `recvWin->userPtr` 的位置，用来计算根 rank 的实际目标地址。所有 rank 都需要一致地进入同一条路径，不能把某个 rank 单独没命中窗口当作安全的整组回退。 [可选指针检查](../../src/misc/argcheck.cc#L10-L25) · [检查调用范围](../../src/misc/argcheck.cc#L71-L83) · [按 rank 选择路径](../../src/enqueue.cc#L2573-L2588) · [Gather 非根端寻址](../../src/ce_coll.cc#L565-L574)

`ncclDevrFindWindow()` 判断传入的指针值是否落在一个已注册区间内，`ncclDevrGetLsaRankPtr()` 检查对端组内编号和 `offset`。这两个检查没有接收本次传输长度，因此窗口命中仅证明起始地址满足各自检查。各 rank 还要满足对称窗口的偏移约定，窗口范围应覆盖本次所访问的完整数据区间。 [本地窗口查找](../../src/dev_runtime.cc#L952-L964) · [远端地址检查](../../src/dev_runtime.cc#L1024-L1044) · [2.28.9 窗口与零线程块约定](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#window-registration)

#### 2.3.3 参数报错、准入失败和逐笔 CUDA 复制

**图 7 · 方式 1 的错误和接口分支。** 参数检查发生在路径选择之前，逐笔复制发生在进了方式 1 之后。

| 发生位置 | 源码结果 |
| --- | --- |
| `ncclEnqueueCheck()` 的 `ArgsCheck()` 返回错误 | 沿错误路径处理，本次调用到不了 `taskAppend()` 的实现选择。 |
| 条件为真后，`ceCollTaskAppend()` 返回错误 | `NCCLCHECK` 传播错误。源码中的 `else` 只由第 2580 行的条件控制。 |
| 已经进入 `ncclCeLaunchBatchOps()`，但批量接口条件不满足 | 仍然走复制引擎集合路径，按照[图 5](#figure-cuda-copy-api)的分支调用逐笔 `cudaMemcpyAsync()`。 |

[参数检查与入队顺序](../../src/enqueue.cc#L2636-L2658)

源码见 [选择与回退](../../src/enqueue.cc#L2545-L2613)、[版本与类型判断](../../src/ce_coll.cc#L82-L99)、[对称窗口能力赋值](../../src/init.cc#L1376-L1380)、[拓扑分组](../../src/init.cc#L1093-L1110)、[多节点 NVLink 拓扑融合](../../src/graph/topo.cc#L1492-L1529)、[环境变量覆盖](../../src/init.cc#L1745-L1750) 和 [公共接口的缓冲区约定](../../src/nccl.h.in#L452-L492)。

<a id="figure-api-to-device-copy"></a>

### 2.4 从 AlltoAll 入口追到应用缓冲区写入

![方式 1 的调用细图：ncclAlltoAll() 进入 ncclCeAlltoAll()，由 ncclCeLaunchBatchOps() 在本算例逐笔提交复制，把 rank 1 的用户数据写进 rank 3 的用户接收槽。](ce-diagrams/00-api-to-device-copy.svg)

**方式 1 总图 · 逐笔复制算例。** 同一 NVLink 域四卡、每个进程管理一个 rank、双缓冲区已注册为对称窗口，且设为 `NCCL_CTA_POLICY_ZERO`。示例使用阻塞式组提交、单用户 stream、无显式外层组、无 CUDA 图捕获，并按默认调度配置（`NCCL_LAUNCH_ORDER_IMPLICIT=0`、`NCCL_LAUNCH_MODE=PARALLEL`）展开；放开这两项默认调度假设后的交互见[第 2.8 节](#ce-advanced-launch-interactions)。`CUDART_VERSION=12060`、`driverVersion=12080` 使这一次调用选逐笔 `cudaMemcpyAsync()`。编译所用 CUDA 运行时和驱动均至少为 12.8 且没有图捕获时，可走 `cudaMemcpyBatchAsync()`。两种接口如何选择见[图 5](#figure-cuda-copy-api)。[打开方式 1 总图原图](ce-diagrams/00-api-to-device-copy.svg)

**每行从左往右，从上往下读执行顺序。** 蓝色「调用」行左边是调用方，右边是被调用函数。「回调」行也表示一次函数调用，途径是任务中的 `job->func(job)`。灰色虚线「返回」表示恢复右侧调用方的执行，橙色虚线「传参」用于指针和值的传递，绿色「写入 8 B」表示 GPU 显存之间的实际搬运。

示例中，`ncclLaunchPrepare()` 返回 `doLaunches()`，再由 `doLaunches()` 调用 `ncclLaunchCeColl()`。同理，逐笔复制调用结束后，完成同步由 `ncclCeAlltoAll()` 提交。 [组调度与提交](../../src/group.cc#L268-L315) · [数据复制与完成同步](../../src/ce_coll.cc#L424-L470)

| 读到哪张图 | 沿这条线跟什么 |
| --- | --- |
| [图 1 · 窗口注册](#figure-window-registration) | 从 `ncclCommWindowRegister()` 追到对端映射，认清本地 `userPtr`、每个 rank 的地址区域与 `bigOffset`。 |
| [图 6 · 哪些操作能走复制引擎](#figure-ce-eligibility) | 先查操作是否实现，再看本次调用共同的准入条件，两组都满足才走复制引擎。 |
| [图 2 · 函数调用流程](#figure-function-call-flow) | 从公开接口进入 `taskAppend()`，沿首次初始化与回退分支，追 `ncclInfo`、`ncclTaskColl` 和 `ceCollArgs`。 |
| [图 3 · 数据与地址放大图](#figure-alltoall-byte-flow) | 从发送槽 `[3]` 追到 `srcs[2]`、`dsts[2]`、`sizes[2]`，再看 GPU 把 8 字节写到哪一格。 |
| [图 5 · CUDA 复制接口选择](#figure-cuda-copy-api) | 接图 3 的复制清单，跟到 `cudaMemcpyAsync()` 或 `cudaMemcpyBatchAsync()` 的实际参数。 |
| [图 4 · stream 同步与执行](#figure-stream-sync-and-copy) | 接图 5 已提交的复制，分别看就绪等待、GPU 写入和完成等待。 |
| [图 10 · 隐式发射保序](#figure-ce-implicit-launch-order) | 接图 2 的 `ncclLaunchPrepare()` → `doLaunches()` → `ncclLaunchFinish()` 骨架，放开 `NCCL_LAUNCH_ORDER_IMPLICIT=1` 后，对比普通内核与纯 CE 计划在 `launchOrder`、`launchEvent` 上的流依赖差异。 |
| [图 11 · 同进程多卡屏障](#figure-ce-group-launch-barrier) | 接图 2 的 `doLaunches()`，放开「单进程单卡 + `PARALLEL`」假设后，追 clique 归组、分阶段归约屏障 `In/Out` 与按轮次对齐发射的状态机。 |

图的画法参考 [2.12.12 分支第 14 章的同一片数据逐层放大图](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/nccl-2.12.12-codex/docs/zh_CN/proxy-data-diagrams/data-slicing-hierarchy.svg)。

### 2.5 注册窗口并把参数交给 `ncclCeAlltoAll()`

第 2.3 节的条件检查使用已注册窗口。本节先回到应用的窗口准备，再顺着已通过检查的复制任务追到 `ncclCeAlltoAll()` 对 `ceCollArgs` 的使用。这是总图的第 1、2 段。

先完成应用缓冲区注册，再发起通信。注册阶段把**显存映射和窗口记录**保存在 `comm` 里，本次通信再用**同一个 `comm` 和本次调用传入的缓冲区指针**查到这份记录，再把它带进复制计划。第 2.6 节再用记录中的 `bigOffset` 去计算本次的远端复制地址。

#### 2.5.1 注册阶段建立远端地址

<a id="figure-window-registration"></a>

![图 1。窗口从登记、句柄交换和映射一路推到 rank 3 的接收窗口，并展示大地址区与窗口内偏移。](ce-diagrams/01-window-registration.svg)

**图 1 · 窗口注册和地址映射流程。** 图中的 `A`、`B` 是 rank 1、rank 3 各自的接收窗口起点。图 1 底部的 `winSorted[]` 条目直接接到图 2 顶部的窗口查找。图 1 建立的显存映射留在通信器里，到了图 3 才用于计算目标地址。[打开图 1 原图](ce-diagrams/01-window-registration.svg)

1. `ncclCommWindowRegister()` 将 `userPtr`、`userSize` 和 `winFlags` 放进 `regTaskQueue`。分组处理到 `ncclCommGroupRegisterSymmetric()` 时，它取出任务并调用 `ncclDevrWindowRegisterInGroup()`。
2. `ncclDevrWindowRegisterInGroup()` 先执行本地注册（若 `comm->symmetricSupport` 为假则直接返回本地注册句柄，不写 `winSorted[]`）；若带 `NCCL_WIN_COLL_SYMMETRIC`，还会调用 `ncclSymkInitOnce()`，在单域且 `comm->nvlsSupport` 为真时提前建立可直接读写组的多播团队（使后续 `ncclPrepMCSync()` 调 `ncclDevrGetLsaTeamPtrMC()` 时直接命中缓存）。随后它查找 `userPtr` 所属的 `cuMem` 显存分配并检查窗口起点相对该分配基址的偏移是否按 `NCCL_WIN_REQUIRED_ALIGNMENT`（4096 字节）对齐，并通过 `cuMemRetainAllocationHandle()` 保留句柄（普通 `cudaMalloc()` 无法取得该句柄）。首次映射该分配时，`symMemoryObtain()` 在虚拟区域内为它确定偏移，再调用 `symMemoryMapLsaTeam()`。
3. `symMemoryMapLsaTeam()` 让组内各 rank 交换分配句柄。在以 `lsaFlatBase` 为起点的虚拟地址区里，每个 rank 分得步长为 `bigSize` 的区域。`cuMemMap()` 将对应的显存分配映射到各 rank 的区域，`cuMemSetAccess()` 设置本 GPU 的读写权限。这里交换的是句柄，实际的用户数据复制在后面的 CUDA stream 上进行。
4. `symWindowCreate()` 创建主机侧 `ncclDevrWindow` 描述，填入 `userPtr`、`size`、`winFlags` 和 `bigOffset`。`bigOffset` 等于显存分配在每个 rank 虚拟区域内的偏移，再加上窗口在这块分配内的偏移。接着以 `winSort.userAddr = userAddr`、`winSort.size = userSize`、`winSort.win = win` 生成查找条目，插入 `comm->devrState.winSorted[]`。
5. `ncclDevrWindowRegisterInGroup()` 等注册用的 CUDA stream 完成，再做组内的引导同步。应用等注册组完成后，才调用 `ncclAlltoAll()`。同一窗口可以供后续多个集合通信调用查找和复用。

##### 用 rank 1 的接收窗口看注册与集合调用的交接

假设 `recvBase` 是 rank 1 申请好的接收窗口起点 `A`，`sendBase` 是已经注册完成的发送缓冲区指针。下面省略状态检查。若把注册调用放进显式 NCCL 分组，需在调用集合通信前结束并完成注册组，因为 `taskAppend()` 在集合通信入队时就查窗口。

```cpp
ncclWindow_t recvWindow;
ncclCommWindowRegister(comm, recvBase, 8192, &recvWindow,
                       NCCL_WIN_COLL_SYMMETRIC);
// 注册已完成后发起通信。
auto* recvbuff = static_cast<uint8_t*>(recvBase) + 4096;
ncclAlltoAll(sendBase, recvbuff, 2, ncclInt32, comm, stream);
```

| 交接点 | 同一组值在两个函数里怎样使用 |
| --- | --- |
| 注册阶段保存的记录 | `winSorted[]` 里有 `userAddr = A`、`size = 8192`、`win = 接收窗口描述`。登记的范围是 `[A, A + 8192)`。 |
| 集合调用传入的参数 | `ncclAlltoAll()` 的 `recvbuff = A + 4096`，该指针保存在 `info.recvbuff`。这个公开接口传的是数据指针和 `comm`。上面注册取得的 `recvWindow` 句柄不作为它的参数。 |
| `taskAppend()` 查回的对象 | `ncclDevrFindWindow(comm, info->recvbuff, &recvWin)` 在 `comm->devrState.winSorted[]` 里找到起点不大于该指针的记录，再检查 `userAddr - 窗口起点 < size`。`4096 < 8192`，所以返回保存的 `win`。发送窗口 `sendWin` 用 `info->sendbuff` 同样查找。 |
| 交给复制计划的内容 | `info.recvbuff` 保留实际数据起点 `A+4096`，`recvWin->userPtr` 保留窗口起点 `A`。这两个值都进入复制任务，后续再加来源槽的 `8 B`，算出目标窗口内的 `4104 B`。 |

`symWindowCreate()` 另有 `cudaMemcpyAsync(..., cudaMemcpyHostToDevice, ...)`，用于复制窗口描述和设备侧窗口表的条目。上面的主机查找读的是 `winSorted[]`。用户数据的显存到显存复制由第 2.6 节的函数提交。 [窗口登记与元数据复制](../../src/dev_runtime.cc#L487-L534) · [注册完成顺序](../../src/dev_runtime.cc#L619-L631) · [窗口查找](../../src/dev_runtime.cc#L952-L964)

源码见 [注册请求入队](../../src/dev_runtime.cc#L890-L921)、[处理注册请求](../../src/group.cc#L223-L235)、[获取显存分配与对齐检查](../../src/dev_runtime.cc#L578-L631)、[多播团队预初始化](../../src/sym_kernels.cc#L217-L238)、[取得分配偏移](../../src/dev_runtime.cc#L360-L398)、[映射对端显存](../../src/dev_runtime.cc#L147-L197) 和 [按指针查窗口](../../src/dev_runtime.cc#L952-L964)。

#### 2.5.2 集合通信阶段将参数交给复制函数

<a id="figure-function-call-flow"></a>

![图 2。从 ncclAlltoAll 到 ncclCeAlltoAll 的函数调用流程，标出资格判定、首次初始化、计划选择和各级任务字段。](ce-diagrams/02-function-call-flow.svg)

**图 2 · 函数调用与参数流。** [图 6](#figure-ce-eligibility)说明是否进入复制引擎分支，图 2 接着看组提交时怎样派发计划。参数赋值见第 2.2 节，条件为假时如何建任务见[第 1.2 节](#ce-task-selection)。[打开图 2 原图](ce-diagrams/02-function-call-flow.svg)

显式 NCCL 组由最外层结束触发组提交。本例没有显式外层组，`ncclEnqueueCheck()` 结束内部组。首次使用时还要先在 `ncclCommGroupRegisterSymmetric()` 中处理 `ceInitTaskQueue`，随后才进入 `doLaunches()` 提交复制计划。

- **同步资源懒初始化。** 首次进入方式 1 时，`ncclCeInit()` 专门为通知标记分配和注册 `ceSyncWin`。它按 `2 * alignUp(comm->nRanks * sizeof(uint32_t), 16)` 请求显存（经 `ncclMemAlloc()` 按 `cuMem` 粒度分配）。4 个 rank 时，每组 16 字节，合计请求 32 字节。每组的第 `r` 项接收来自 rank `r` 的通知。用户数据的 `sendWin` 和 `recvWin` 来自此前的应用缓冲区注册。由于 `ncclCeInit()` 内部会调用 `ncclDevrWindowRegisterInGroup()`（含非捕获流同步与 `bootstrapBarrier()`），建议在进入 CUDA 图捕获前至少完成一次预热调用。
- **计划优先级、收尾与 Profiler 差异。** 当同组包含多类任务时，`ncclLaunchPrepare()` 会**优先**排空 `collCeTaskQueue`（每项 CE 任务独立生成一个 `isCeColl = true`、`hasProxyOps = false` 的 `ncclKernelPlan`），之后再依次处理对称内核队列 `collSymTaskQueue`、常规集合任务和点对点任务。在 `doLaunches()` 中，对 `isCeColl` 计划虽同样经过 `ncclLaunchKernelBefore_NoUncapturedCuda()` 与 `ncclLaunchKernelAfter_NoCuda()`，但前者内部的 `uploadWork()` 遇到 `plan->isCeColl` 会直接返回，后者因 `proxyOpQueue` 为空仅登记 `plan->reclaimer` 回收计划对象。若组内传入多条用户流，`ncclLaunchPrepare()` 会先将其他流同步到 `planner->streams->stream`，再由 `ncclLaunchCeColl()` 在该流提交复制，最后由 `ncclLaunchFinish()` 用 `finishedEvent` 扇出同步回 `deviceStream` 及其他用户流。另需注意，与 `collTaskAppend()` / `ncclLaunchKernel()` 不同，2.28.9 的 `ceCollTaskAppend()` 与 `ncclLaunchCeColl()` 不会发出 NCCL Profiler 插件的集合 API 和内核启动事件（仍保留公开接口处的 NVTX 范围和 CUDA 侧的复制轨迹）。
- **默认调度前提与进阶分支。** 上述主线与图 2 均以「单进程单卡、`NCCL_LAUNCH_ORDER_IMPLICIT=0`、`NCCL_LAUNCH_MODE=PARALLEL`」为基准；放开同 GPU 跨通信器隐式保序（作用于 `ncclLaunchPrepare()` ↔ `ncclLaunchFinish()`）或同进程多卡 `GROUP` 屏障（作用于 `doLaunches()` 轮次主循环）后的具体交互，见[第 2.8 节](#ce-advanced-launch-interactions)（[图 10](#figure-ce-implicit-launch-order)、[图 11](#figure-ce-group-launch-barrier)）。

通信器释放时，`commFree()` 调用 `ncclCeFinalize()` 注销并释放持有的同步窗口。

源码见 [接口封装](../../src/collectives.cc#L94-L105)、[条件选择](../../src/enqueue.cc#L2572-L2588)、[登记 stream](../../src/enqueue.cc#L2340-L2366)、[复制任务入队](../../src/enqueue.cc#L2497-L2542)、[组提交顺序](../../src/group.cc#L539-L605)、[同步窗口初始化](../../src/ce_coll.cc#L23-L48)、[计划赋值与队列顺序](../../src/enqueue.cc#L1438-L1487)、[跳过工作上传](../../src/enqueue.cc#L1151-L1153)、[提交函数选择](../../src/group.cc#L288-L319)、[分派到具体操作](../../src/ce_coll.cc#L589-L609) 和 [同步资源回收](../../src/ce_coll.cc#L56-L79)。

### 2.6 跟着 `ncclCeAlltoAll()` 搬运两个整数

上节从计划交来的 `args` 含有原始缓冲区指针、窗口描述、`nElts`、`eltSize`。接下来看 `ncclCeAlltoAll()` 怎样用这些字段得到 `srcPtr` 和 `peerRecvBuff`，将两者填进清单，然后把清单提交给 CUDA。这是总图的第 3 到第 5 段。

假设四个 rank 都传 `count = 2`、`datatype = ncclInt32`，并且通信使用独立的发送和接收缓冲区。每一对发送方和接收方之间有两个元素，`chunkBytes = args->nElts * args->eltSize = 2 × 4 = 8` 字节。各 rank 的 `recvBuff` 都位于各自接收窗口起点之后 `4096` 字节。

<a id="figure-alltoall-byte-flow"></a>

![图 3。将同一段八字节从发送槽、接收窗口偏移和复制清单放大到最终的 rank 3 接收槽。](ce-diagrams/03-alltoall-byte-flow.svg)

**图 3 · 同一段数据逐层放大。** 橙色高亮跟踪 `[130, 131]` 的发送槽及对应清单项。送给 CUDA 的本地指针从 `sendBuff + 24 B` 取得，远端指针指向 rank 3 的窗口内 `[4104,4112)`。绿色粗箭头表示 GPU 实际写入的 8 字节。图里的清单下标 `2`、发送槽下标 `3`、接收槽下标 `1` 分别对应不同的变量。[打开图 3 原图](ce-diagrams/03-alltoall-byte-flow.svg)

#### 2.6.1 rank 1 如何定位发送槽和接收槽

下面按源码保留地址相关的语句，错误处理及本地复制分支见原函数。

```cpp
int dstRank = (comm->rank + r) % comm->nRanks;
uint8_t* srcPtr = mySendBuff + dstRank * chunkBytes;
uint8_t* dstPtr = myRecvBuff + comm->rank * chunkBytes;

// 远端分支
offset = dstPtr - (uint8_t*)args->recvWin->userPtr;
ncclDevrGetLsaRankPtr(comm, args->recvWin, offset, dstRank, &peerRecvBuff);
```

| 代码里的量 | rank 1 发往 rank 3 时的值 |
| --- | --- |
| `dstRank` | `r = 2` 时得到 `(1 + 2) % 4 = 3`。 |
| `srcPtr` | `mySendBuff + 3 × 8`，即 rank 1 的发送槽 `[3]`，起点偏移 `24` 字节，内容为 `[130, 131]`。 |
| `dstPtr` | `myRecvBuff + 1 × 8`。这里先用 rank 1 的本地接收缓冲区确定来源槽 `[1]` 的位置。 |
| `offset` | `dstPtr - recvWin->userPtr = 4096 + 8 = 4104` 字节。`4096` 来自应用指针在窗口里的偏移，`8` 来自槽号和数据段长度。 |
| `peerRecvBuff` | `lsaFlatBase + 3 × bigSize + recvWin->bigOffset + 4104`。前三项定位到 rank 1 可访问的 rank 3 接收窗口映射，`4104` 再定位到该窗口中 rank 3 的接收槽 `[1]`。 |

指针加法按字节进行，因为 `mySendBuff` 和 `myRecvBuff` 是 `uint8_t*`。`ncclDevrGetLsaRankPtr()` 写入 `peerRecvBuff` 的是对端地址，这个时候 rank 3 的接收槽还没有被本次复制写入。

#### 2.6.2 rank 1 如何填写复制清单

本节的 `srcPtr` 和 `peerRecvBuff` 来自上节的地址计算。填清单的是 `ncclCeAlltoAll()` 的循环变量 `r`，而下一节真正调用 CUDA 时，读清单的是 `ncclCeLaunchBatchOps()` 的循环变量 `i`。本例 `r=2` 添加第 2 项，之后另一个循环在 `i=2` 取出这一项提交。

在远端分支，`ncclCeAlltoAll()` 将上述指针和字节数写进 `batchOpsParams`。

```cpp
batchOpsParams.srcs[batchOpsParams.numOps] = (void*)srcPtr;
batchOpsParams.dsts[batchOpsParams.numOps] = (void*)peerRecvBuff;
batchOpsParams.sizes[batchOpsParams.numOps] = chunkBytes;
batchOpsParams.numOps++;
```

rank 1 构造出的完整清单如下。`[130, 131]` 等数值仅用于展示对应源槽中的数据内容，清单存的是源地址、目标地址和长度。

| 下标 `i` | `srcs[i]` 指向的位置 | `dsts[i]` 指向的位置 | `sizes[i]` |
| --- | --- | --- | --- |
| `0` | rank 1 发送槽 `[1]`，内容 `[110, 111]` | rank 1 接收槽 `[1]` | `8` 字节 |
| `1` | rank 1 发送槽 `[2]`，内容 `[120, 121]` | rank 2 接收槽 `[1]` | `8` 字节 |
| `2` | rank 1 发送槽 `[3]`，内容 `[130, 131]` | rank 3 接收槽 `[1]` | `8` 字节 |
| `3` | rank 1 发送槽 `[0]`，内容 `[100, 101]` | rank 0 接收槽 `[1]` | `8` 字节 |

`ncclCeInitBatchOpsParams()` 以 `nRanks * nRanks` 作为分配容量，同一 rank 的循环只填 `nRanks` 笔。本例容量为 16，`numOps` 最终为 4。这三个数组是主机临时数据，由 `ncclCeLaunchBatchOps()` 读取。批量接口中表格下标定义参数的对应关系，批次内部的物理执行顺序由 CUDA 决定。

#### 2.6.3 复制清单怎样变成 `cudaMemcpyAsync()` 或批量调用

**NCCL 2.28.9 在 `ncclCeLaunchBatchOps()` 用 `cudaMemcpyAsync()` 或 `cudaMemcpyBatchAsync()` 提交用户数据复制。这条路径没有 `cudaMemcpy()` 调用。** 上一步填入的清单由 `ncclCeAlltoAll()` 第 467 行交给 `ncclCeLaunchBatchOps(comm, &batchOpsParams, stream)`。总图的第 4 段走下表的未捕获版本回退。

<a id="figure-cuda-copy-api"></a>

![图 5。复制清单经图捕获和版本分支选择 CUDA 的逐笔或批量接口，两者用同一笔源、目标地址和字节数执行显存复制。](ce-diagrams/05-cuda-copy-api-flow.svg)

**图 5 · CUDA 接口分支。** 输入是图 3 的 `srcs[]`、`dsts[]`、`sizes[]`。图 5 标出怎样选逐笔或批量提交。按 CUDA stream 的执行语义区分提交与运行，接着看图 4。[打开图 5 原图](ce-diagrams/05-cuda-copy-api-flow.svg)

| `ncclCeLaunchBatchOps()` 条件 | 哪个接口 | 四卡例中 rank 1 怎样提交 |
| --- | --- | --- |
| `params->numOps == 0` | 提前返回。 | 本例 `numOps=4`，继续检查。 |
| 正在进行 CUDA 图捕获，`capturing == true` | 在循环内调用 `cudaMemcpyAsync(dst, src, bytes, cudaMemcpyDeviceToDevice, stream)`。 | 四笔复制进入图捕获，实际复制在 CUDA 图执行时发生。 |
| 未捕获，且 `CUDART_VERSION >= 12080 && driverVersion >= 12080` | `cudaMemcpyBatchAsync()`。两项分别检查构建 NCCL 时的 CUDA Runtime 版本和运行时查询的驱动版本。 | `numOps=4` 且没有中间同步，所以一次传入三个数组和 `numOps=4`。第 2 项就是 `[130, 131]`。 |
| 未捕获，但上述批量接口版本条件未同时达到 | 在循环内调用 `cudaMemcpyAsync()`。 | 该次集合通信已通过第 2.3 节的复制引擎资格检查，此处逐笔提交 4 次。 |

总图条件下，第 306 行版本检查失败，进入第 349–357 行的 `else`。这段代码按 `i=0…3` 逐笔提交。本例选择 `i=2`，下面是源码调用形式，省略了返回值检查。

```cpp
cudaMemcpyAsync(params->dsts[i], params->srcs[i], params->sizes[i],
                cudaMemcpyDeviceToDevice, stream);
```

代入第 2.6.2 节的第 2 项，就是 `cudaMemcpyAsync(peerRecvBuff, srcPtr, 8, cudaMemcpyDeviceToDevice, stream)`。这条复制命令已包含源设备地址、目标设备地址、长度和提交用的 stream。`ncclCeAlltoAll()` 提交完成同步的时序见下一节。

批量分支以 CUDA 12.8 的源码形式为例，省略返回值检查。

```cpp
cudaMemcpyBatchAsync(params->dsts, params->srcs, params->sizes, params->numOps,
                     params->attrs, params->attrIdxs, params->numAttrs,
                     nullptr, stream);
```

`dsts`、`srcs` 和 `sizes` 用同一下标配对，批量接口的参数表里没有逐笔接口那个 `cudaMemcpyDeviceToDevice` 参数。NCCL 在 `attrs[0]` 设置 `cudaMemcpySrcAccessOrderStream`，要求读取源数据时遵循 stream 顺序，并用 `cudaMemcpyFlagPreferOverlapWithCompute` 表达复制与计算重叠的偏好。`attrIdxs[0] = 0`、`numAttrs = 1`，表示该属性从第 0 项应用到清单末尾。CUDA 13.0 及以上的编译分支用无 `failIdx` 参数的调用形式。整个批次遵守 stream 顺序，CUDA 的批量接口不保证批次内部各项的执行顺序。 [NCCL 批量接口调用](../../src/ce_coll.cc#L306-L346) · [CUDA 12.8 批量接口参数](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-runtime-api/group__CUDART__MEMORY.html)

`AllGather` 和 `AlltoAll` 会判断是否加中间同步。必须同时满足 `numOps > 8` 和 `chunkBytes * numOps >= 512 MiB`。满足条件后，批量接口每批提交最多 8 项，逐笔接口仍每项提交一次。两条路径都在每处理 8 项且仍有剩余复制时插入一次 `ncclMemOpSync()`。四卡示例只有 4 项，因此只有开始和结束的同步。需要注意两点：`AllGather` 原地时会跳过本地复制使 `numOps` 减 1（从 `nRanks` 变为 `nRanks - 1`），在 `intraBatchSyncFreq = 8` 边界附近（例如 `nRanks = 9`）各 rank 必须一致地使用原地或非原地，否则 `intraBatchSync` 判定和 `ncclMemOpSync()` 次数会不一致导致死锁；`Scatter` 与 `Gather` 不启用 `intraBatchSync`（`Scatter` 非根 rank `numOps = 0` 会提前返回，`Gather` 至多 1 笔）。就绪与完成标记写入 `ceSyncWin`，用户数据写入 `recvWin` 对应的目标缓冲区。


源码见 [版本与接口选择](../../src/ce_coll.cc#L274-L364)、[`AllGather` 阈值判断](../../src/ce_coll.cc#L397-L415)、[`AlltoAll` 阈值判断](../../src/ce_coll.cc#L461-L470) 和 [多播写通知](../../src/ce_coll.cc#L101-L137)。

#### 2.6.4 提交、开始搬运、结果可读

从主机看，`ncclCeAlltoAll()` 在第 438 行先提交就绪同步，第 467 行提交用户数据复制，第 470 行提交完成同步。对 GPU 来说，这些操作还要在 stream 上执行。

| 时刻 | 在本例中实际发生什么 |
| --- | --- |
| **主机提交复制** | `ncclCeLaunchBatchOps()` 调用 `cudaMemcpyAsync(peerRecvBuff, srcPtr, 8, cudaMemcpyDeviceToDevice, stream)`。例如 rank 3 的 stream 还在运行前面的计算，rank 1 的主机可以已经从该复制调用返回，而 rank 1 的 stream 仍在等 rank 3 的就绪标记。 |
| **CUDA 执行设备复制** | rank 1 的 stream 前序工作及就绪等待满足后，这笔复制才可以执行。提交的源是 rank 1 发送槽 `[3]`，目标是映射后的 rank 3 接收槽 `[1]`，长度为 8 字节。CUDA 图捕获时，复制在图执行阶段发生。 |
| **接收方可以读完整结果** | rank 1 自己的复制完成后执行其完成通知。rank 3 的 stream 还要等其他来源 rank 的完成通知，整个接收缓冲区才可以供同一 stream 上排在后面的计算使用。 |

主机 API 返回时间无法说明硬件具体何时开始搬运。应用可以依靠 stream 的先后关系组织依赖。CPU 侧若要等待通信完成，可在通信已提交之后调用 `cudaStreamSynchronize(stream)`。若消费计算在另一条 stream，可以在 rank 3 的通信 stream 尾部记录事件，让消费 stream 等待该事件。NCCL 的 `blocking=1` 用于组提交行为，这个例子中 CPU 上组提交完成后，GPU 上的通信操作仍可继续执行。 [CUDA 异步复制](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-runtime-api/api-sync-behavior.html) · [CUDA stream 和事件接口](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-runtime-api/group__CUDART__STREAM.html) · [NCCL 阻塞与非阻塞组提交](../../src/group.cc#L735-L745)

<a id="figure-stream-sync-and-copy"></a>

![图 4。主机可以在就绪等待还没通过时提交复制，GPU 实际搬运发生在就绪通过之后，接收方在完成同步后读取各个来源的数据。](ce-diagrams/04-stream-sync-and-copy.svg)

**图 4 · 上半部分是主机提交，下半部分是 GPU 执行。** 虚线是同步标记，绿色横箭头才对应从 rank 1 到 rank 3 的 8 字节复制。rank 0、rank 2 同样参与等待。[打开图 4 原图](ce-diagrams/04-stream-sync-and-copy.svg)

##### 复制命令之外，NCCL 还做了什么

- **发布就绪与完成标记。** `comm->nvlsSupport` 为假时，`ncclPrepUCSync()` 构造对端 32 位写，随后在本地用 `CU_STREAM_WAIT_VALUE_EQ` 等各 rank 的标记。为真时，`ncclPrepMCSync()` 用 `cudaMemcpyAsync(..., sizeof(uint32_t), cudaMemcpyHostToDevice, stream)` 写一份 4 字节标记到多播地址，再加本地等待。两个分支都通过 `cuStreamBatchMemOp()` 提交流内存操作（`batchParams` 容量按单播每 rank 3 项、多播每 rank 2 项预留，以容纳图捕获清零操作）。普通执行使用递增的 `ceSeqNum`，图捕获时虽仍递增主机侧 `ceSeqNum`，但写入和等待均使用静态常量 `GRAPH_SYNC_VALUE = 1`（保证多播路径传给 `cudaMemcpyAsync()` 的主机源指针在图重放时依然有效；非图捕获传入栈变量 `currentSeq` 依赖 CUDA 对小块可分页主机到设备复制的同步暂存），并在本地等待后追加 `nRanks` 项写 `0` 清零。`useCompletePtr` 在 `baseUCSymReadyPtr` 与 `baseUCSymComplPtr` 两套数组间交替切换：因为等待采用严格相等 `CU_STREAM_WAIT_VALUE_EQ`，若仅用单数组，先通过第 `k` 次屏障的快 rank 立刻把 `k+1`（或图重放时的下一次 `1`）写进慢 rank 槽位，会覆盖慢 rank 正在等待的 `k`（或与清零操作竞争）造成死锁。
- **处理主机和 stream 的收尾。** `ncclCeFreeBatchOpsParams()` 回收本次的主机复制清单。组尾的 `ncclLaunchFinish()` 可在提交用的 stream 上记录 `finishedEvent`，把完成依赖传给设备工作 stream 以及同组其他用户 stream。通信器级 `ceSyncWin` 要到释放时再销毁。

区分同名 CUDA 调用时看方向、长度和地址。用户复制来自 `ncclCeLaunchBatchOps()`，逐笔接口是设备到设备，本例为 `8 B`。多播通知来自 `ncclPrepMCSync()`，是主机到设备、长度固定为 `4 B`。窗口注册时也有主机到设备的元数据复制，目标是设备窗口描述或表项。NCCL 源码能追到提交的地址和先后关系。复制引擎如何被调度、硬件何时开始传输由 CUDA 驱动管理。

源码见 [同步窗口初始化](../../src/ce_coll.cc#L23-L48)、[流内存操作](../../src/ce_coll.cc#L101-L235)、[同步操作数宏](../../src/include/ce_coll.h#L14-L16)、[分配与回收复制清单](../../src/ce_coll.cc#L237-L272)、[复制提交顺序与清单回收](../../src/ce_coll.cc#L424-L474)、[组尾 stream 事件](../../src/enqueue.cc#L1691-L1730) 和 [窗口元数据更新](../../src/dev_runtime.cc#L487-L519)。

### 2.7 四种已支持操作的复制清单差异

支持列表和派发函数集中在第 2.3.1 节。这里比较**各 rank 登记的复制笔数和地址安排**。`numOps` 是本 rank 的复制清单项数，所有参与 rank 都提交前后同步。

| 操作 | 本 rank 填几笔 | 源地址和目标位置 |
| --- | --- | --- |
| `AllGather` | 通常 `nRanks` 笔；本地源地址等于自己的接收槽地址时，跳过本地一笔。 | 把同一个 `mySendBuff` 写到各接收者按来源 rank 划分的槽。 [`ncclCeAllGather()`](../../src/ce_coll.cc#L373-L415) |
| `AlltoAll` | 每个 rank `nRanks` 笔，包括本地一笔（不做 `srcPtr != dstPtr` 原地跳过；公开接口未定义 `AlltoAll` 原地语义，且各 rank 并发远端写若复用同一缓冲区会产生读写竞争）。 | 第 2.6 节说明了如何按 `dstRank` 选发送槽，再按来源 rank 选接收槽。 [`ncclCeAlltoAll()`](../../src/ce_coll.cc#L424-L470) |
| `Gather` | 非根 rank 各一笔；根 rank 若源已位于本地目标槽则零笔，否则一笔。 | 非根 rank 在本地 `recvBuff` 上按来源 rank 算窗口偏移，再映射到根 rank。 [`ncclCeGather()`](../../src/ce_coll.cc#L539-L580) |
| `Scatter` | 非根 rank 零笔；根 rank 通常 `nRanks` 笔，原地时跳过自己的一笔。 | 根 rank 按目标 rank 取发送段。非原地时写目标接收缓冲区起点；原地偏移见下一小节。 [`ncclCeScatter()`](../../src/ce_coll.cc#L479-L530) |

**非 root 的参数注意点。** 普通 `Scatter` 的公开约定允许非 root 的 `sendbuff` 不参与发送。要让整个操作走集合复制引擎，`taskAppend()` 仍要求每个 rank 的 `sendbuff` 和 `recvbuff` 都命中相应对称窗口。即使非 root 不提交数据复制，传空发送指针也会使该 rank 的窗口检查失败。不能依靠各 rank 各自回退来运行同一次 `Scatter`。下面的小节说明原地偏移。 [每个 rank 的窗口检查](../../src/enqueue.cc#L2573-L2582) · [根端才生成复制项](../../src/ce_coll.cc#L496-L530)

#### 2.7.1 原地 `Scatter` 的目的偏移

`ncclCeScatter()` 的根 rank 若判定 `isInPlace` 为真，会跳过根本地复制。远端分支将 `dstPtr` 计算为 `myRecvBuff + dstRank * chunkBytes` 再取窗口内偏移；普通分支直接用 `myRecvBuff`。 [两个分支的地址计算](../../src/ce_coll.cc#L496-L521)

取 `rootRank=0`、`chunkBytes=8`、各 rank 均通过第 2.3 节的复制引擎准入检查，接收指针都在各自对应窗口的起点，窗口长度至少为 32 字节，且根 rank 按头文件的原地条件令 `recvBuff == sendBuff`。对 rank 3，普通分支提交的目标是对端接收窗口 `+0`，原地分支会提交到窗口 `+24`。公开头文件写的是每个 rank 接收到自己传入的 `recvbuff`（非复制引擎的逐对端分支也确实写入各 rank 的 `recvbuff` 起点）。**在这个输入布局下，2.28.9 原地复制引擎分支计算的目标与接口注释给出的接收起点相差 24 字节。** 若 `rootRank != 0`（例如 `rootRank=1` 且窗口总长恰为 32 字节），根 rank 按头文件原地约定令 `myRecvBuff = mySendBuff + 1 * 8`（窗口内偏移 `+8`），则原地分支为 `dstRank=3` 计算出 `dstPtr = myRecvBuff + 24`（窗口内偏移 `32 >= winHost->size`），会在 `ncclDevrGetLsaRankPtr()` 处直接触发越界检查返回 `ncclInvalidArgument`（若窗口更大则会写到越界位置）。主机侧执行提取后的源码函数体、记录复制地址，得到同一差异。真实 CUDA 环境中的运行结果仍待实机验证。 [Scatter 接收与原地约定](../../src/nccl.h.in#L480-L491) · [远端偏移越界检查](../../src/dev_runtime.cc#L1037-L1040)

<a id="ce-advanced-launch-interactions"></a>

### 2.8 进阶调度交互 · 隐式发射保序与同进程多卡屏障

前文第 2.4–2.6 节以**单进程单卡 + 默认调度配置（`NCCL_LAUNCH_ORDER_IMPLICIT=0`、`NCCL_LAUNCH_MODE=PARALLEL`）**为基准，把一次方式 1 调用从 `ncclAlltoAll()` 追到显存写入；第 2.7 节则在同一前提下横向对比了四种集合操作的复制清单。但在真实多通信器或单进程多卡部署中，方式 1 复用的仍是第 2.5.2 节与[图 2](#figure-function-call-flow) 那套外层组提交骨架（`ncclLaunchPrepare()` → `doLaunches()` → `ncclLaunchFinish()`）。

本节回到这条骨架，**逐一放开上述两个默认调度假设**，从「单卡纵向」与「同进程横向」两个正交维度分析外层框架遇到 `plan->isCeColl == true` 时的实际行为：

- **第 2.8.1 节（单卡纵向 · 跨通信器先后）**：放开 `NCCL_LAUNCH_ORDER_IMPLICIT=1`，看同一张 GPU 上多个独立通信器如何在骨架两端的 **`ncclLaunchPrepare()` ↔ `ncclLaunchFinish()`** 之间通过 `launchOrder` 建边，以及纯 CE 计划绕过 `ncclLaunchKernel()` 后为何在 `launchEvent` 上出现差异（[图 10](#figure-ce-implicit-launch-order)）。
- **第 2.8.2 节（同进程横向 · 多卡齐步）**：放开「单进程单卡 + `NCCL_LAUNCH_MODE=PARALLEL`」，看单进程管理多张 GPU 并启用 `NCCL_LAUNCH_MODE=GROUP` 时，骨架中段的 **`doLaunches()` 轮次主循环**如何用 `intraComm0` 与分阶段归约屏障 `In/Out` 按轮次对齐 `isCeColl` 计划与普通内核计划（[图 11](#figure-ce-group-launch-barrier)）。

<a id="ce-launch-order-implicit"></a>

#### 2.8.1 方式 1 与 `NCCL_LAUNCH_ORDER_IMPLICIT=1` 的交互

**先看这个开关要解决什么问题。** 默认情况下，同一通信器（及共享资源的子通信器）内的多次提交由 `comm->sharedRes->deviceStream` 串行；但如果同一张 GPU（同一个 `CUcontext`）上存在两个**独立通信器** `commA`、`commB` 并在不同 CUDA stream 上并发提交，硬件可能在不同 rank 上以相反顺序启动两者的内核，进而引发资源死锁。`NCCL_LAUNCH_ORDER_IMPLICIT=1`（默认 `0`）在 **`CUcontext` 级别**引入强流 `comm->context->launchOrder`（由 `ncclCudaContextTrack()` 按 `CUcontext` 去重共享），强制同 GPU 上所有通信器的提交按主机程序顺序依次建立流依赖。 [参数定义与模式判定](../../src/enqueue.cc#L1396-L1415) · [按 CUcontext 共享 launchOrder](../../src/misc/strongstream.cc#L33-L59)

<a id="figure-ce-implicit-launch-order"></a>

![图 10。接图 2 的组提交骨架，对比普通内核路径与纯 isCeColl 路径在 NCCL_LAUNCH_ORDER_IMPLICIT=1 下对 launchOrder、launchEvent 和 deviceStream 的操作差异。](ce-diagrams/10-ce-implicit-launch-order.svg)

**图 10 · 隐式发射保序下的流依赖对比。** 接续[图 2](#figure-function-call-flow) 的 `ncclLaunchPrepare()` → `doLaunches()` → `ncclLaunchFinish()` 骨架，聚焦 CUDA 12.3+ 常见的 `ncclImplicitOrderLaunch` 模式：左栏为普通内核的完整闭环，右栏高亮纯 `isCeColl` 计划因跳过 `ncclLaunchKernel()` 而缺少 `launchEvent` 记录的差异，底部汇总四种组合情形。[打开图 10 原图](ce-diagrams/10-ce-implicit-launch-order.svg)

`getImplicitOrder()` 根据开关、图捕获状态和版本返回三种模式：

| `getImplicitOrder()` 返回值 | 触发条件（`NCCL_LAUNCH_ORDER_IMPLICIT != 0`） | 正常内核路径在 `ncclLaunchFinish()` 用来推进 `launchOrder` 的事件 |
| --- | --- | --- |
| `ncclImplicitOrderNone` | 开关为 `0`（默认）。 | 不获取 `launchOrder`。 |
| `ncclImplicitOrderLaunch` | 未图捕获（或图捕获且 `driver >= 12090`），且 `min(CUDART_VERSION, driver) >= 12030`。 | **`comm->sharedRes->launchEvent`**。由 `ncclLaunchKernel()` 在 `cuLaunchKernelEx()` 中通过 `CU_LAUNCH_ATTRIBUTE_LAUNCH_COMPLETION_EVENT` 绑定：仅等前一个内核**启动完成**即可放行下一个通信器，不必等其执行结束。 |
| `ncclImplicitOrderSerial` | 图捕获且 `driver < 12090`，或 `min(CUDART_VERSION, driver) < 12030`。 | **`finishedEvent`**（`scratchEvent`）。在 `ncclLaunchFinish()` 第 1701 行记录于 `launchStream` 尾部，要求前一次通信**彻底执行完成**。 |

**普通内核路径的三步闭环**在 `src/enqueue.cc` 中非常对称：

1. **入向等待（`ncclLaunchPrepare()`）**：获取 `comm->context->launchOrder`，调用 `ncclStreamWaitStream(launchStream, launchOrder, scratchEvent)`，使本次 `launchStream` 等待同 GPU 上前一次提交留下的事件。 [准备阶段等待 launchOrder](../../src/enqueue.cc#L1505-L1517)
2. **记录启动事件（`ncclLaunchKernel()`）**：若为 `ncclImplicitOrderLaunch`，向 `cuLaunchKernelEx()` 传入 `CU_LAUNCH_ATTRIBUTE_LAUNCH_COMPLETION_EVENT`，绑定 `comm->sharedRes->launchEvent`（该事件在 `commAlloc()` 创建）。 [创建 launchEvent](../../src/init.cc#L417-L418) · [绑定启动完成事件](../../src/enqueue.cc#L1622-L1630)
3. **出向发布（`ncclLaunchFinish()`）**：记录 `finishedEvent` 并推进 `deviceStream` 后，再让 `launchOrder` 等待本次事件并释放强流：

```cpp
// src/enqueue.cc:1734-1743
if (implicitOrder != ncclImplicitOrderNone) {
  bool concurrent = capturing;
  NCCLCHECK(ncclStrongStreamAcquiredWorkStream(
      planner->capturingGraph, &comm->context->launchOrder, concurrent, &launchOrder));
  CUDACHECK(cudaStreamWaitEvent(
      launchOrder,
      implicitOrder == ncclImplicitOrderLaunch ? comm->sharedRes->launchEvent : finishedEvent));
  NCCLCHECK(ncclStrongStreamRelease(
      planner->capturingGraph, &comm->context->launchOrder, concurrent));
}
```

**方式 1（纯 `isCeColl` 计划）切入后的关键差异。** 方式 1 的准入前提已包含 `driver >= 12050`，因此在 CUDA 12.3+ 编译环境下，开启 `NCCL_LAUNCH_ORDER_IMPLICIT=1` 时常落入 `ncclImplicitOrderLaunch`。但 `doLaunches()` 对 `plan->isCeColl` 调用的是 `ncclLaunchCeColl()`，**不会经过 `ncclLaunchKernel()`，也就没有任何调用在 `launchStream` 上记录 `comm->sharedRes->launchEvent`**；而 `ncclLaunchFinish()` 第 1740 行没有区分本次组内是否全为 `isCeColl`，仍按 `implicitOrder` 选择事件。由此分出四种具体情形：

| 情形 | 入向（本 CE 等前序提交） | 出向（后续其他通信器等本 CE） | 源码机制与影响 |
| --- | --- | --- | --- |
| **纯 CE 组 + `ncclImplicitOrderLaunch`（非图捕获）** | 成立（`ncclLaunchPrepare()` 仍等 `launchOrder`）。 | **未为本次 CE 建立新事件边。** | 若该 `comm` 从未启动过普通内核，`launchEvent` 处于未记录状态，CUDA 下 `cudaStreamWaitEvent` 立即满足；若此前启动过普通内核，`launchEvent` 指向的是**旧内核**的启动事件，而非本次 CE 进度。同一 `comm` 内部仍由 `deviceStream` + `finishedEvent` 正常串行，不受影响。 |
| **纯 CE 组 + `ncclImplicitOrderLaunch`（图捕获且 `driver >= 12090`）** | 成立（`launchOrder` 使用图内 `captureStream`）。 | **高风险边界。** | 此时 `launchOrder` 处于活跃的 CUDA 图捕获状态，第 1740 行以 `flags=0` 对 `comm->sharedRes->launchEvent` 调用 `cudaStreamWaitEvent()`；但本次捕获中从未记录过 `launchEvent`，按 CUDA 流捕获隔离规则，在捕获流上无 `cudaEventWaitExternal` 地等待未在同一次图捕获中记录的事件可能导致捕获失败（具体错误码取决于驱动行为，待实机验证）。 |
| **纯 CE 组 + `ncclImplicitOrderSerial`（图捕获且 `12050 <= driver < 12090`，或 `CUDART_VERSION < 12030`）** | 成立。 | **成立（完全串行）。** | 第 1740 行改用第 1701 行刚记录在 `launchStream` 尾部的 `finishedEvent`，因此 `launchOrder` 会等待本次 CE 集合（含完成同步）彻底结束后才放行同 GPU 上其他通信器，且在图捕获中事件来源自洽。 |
| **同组混合提交（CE 计划 + 普通内核计划）** | 成立。 | **成立。** | `ncclLaunchPrepare()` 先排空 `collCeTaskQueue`，再排普通内核计划；两者提交在同一 `launchStream` 上，后面的 `ncclLaunchKernel()` 会正常记录 `launchEvent`，且它在流上排在 CE 计划之后，因此 `launchEvent` 触发时前序 CE 计划已完成。 |

[隐式保序准备与收尾](../../src/enqueue.cc#L1505-L1517) · [收尾等待事件](../../src/enqueue.cc#L1731-L1746) · [强流获取与释放](../../src/misc/strongstream.cc#L164-L270)

上文解决的是**单张 GPU 上不同通信器之间的纵向提交次序**（落在 `Prepare` 与 `Finish` 两端）。接下来把视角切到**同一进程内多张 GPU 之间的横向步调协调**，看骨架中段的 `doLaunches()` 在 `NCCL_LAUNCH_MODE=GROUP` 下怎样把每张卡的 `ncclLaunchPrepare()`、`ncclLaunchCeColl()`/`ncclLaunchKernel()` 与 `ncclLaunchFinish()` 编排成一个分轮屏障循环。

<a id="ce-intra-process-barrier"></a>

#### 2.8.2 同进程多卡与 `NCCL_LAUNCH_MODE=GROUP` 的进程内屏障循环

单进程管理多张 GPU（例如 1 进程 4 卡）常见两种线程模型：**单线程**在 `ncclGroupStart()/ncclGroupEnd()` 内依次为 4 个 `comm` 入队；或**同进程 4 线程**各持 1 个 `comm` 并发调用。默认 `NCCL_LAUNCH_MODE=PARALLEL` 下各线程各自发射，不等待同进程兄弟 `comm`；设置 `NCCL_LAUNCH_MODE=GROUP` 后，`doLaunches()` 将 `useBarrier` 置为 `true`，通过**进程内分阶段归约屏障**按轮次对齐所有同进程 rank 的发射。 [读取启动模式](../../src/init.cc#L1360-L1374) · [屏障开关](../../src/group.cc#L263)

<a id="figure-ce-group-launch-barrier"></a>

![图 11。接图 2 与图 10，展示单进程多卡开启 NCCL_LAUNCH_MODE=GROUP 后的 clique 归组、分阶段归约屏障 In/Out、以及 doLaunches() 按轮次对齐 isCeColl 计划、普通内核计划与空轮次的状态机。](ce-diagrams/11-ce-group-launch-barrier.svg)

**图 11 · 同进程多卡与 `NCCL_LAUNCH_MODE=GROUP` 的屏障循环。** 上半部分拆解 `intraComm0` 归组、`commHash` 排序和分阶段归约屏障 `In/Out`（一套原语兼容 1 线程 N 卡与 N 线程 N 卡）；下半部分展开 `doLaunches()` 的第 0 阶段、第 `k` 轮同步发射与最终收尾，并给出混合计划与不对称计划（空轮次）的完整时序。注意：第 0 阶段的 `ncclLaunchPrepare()` 与最终轮的 `ncclLaunchFinish()` 正是图 10 中 `launchOrder` 生效的位置，两条机制在 `doLaunches()` 中自然正交衔接。[打开图 11 原图](ce-diagrams/11-ce-group-launch-barrier.svg)

##### 1. Clique 归组与分阶段归约屏障（Split-Phase Barrier）

- **初始化归组（`initTransportsRank()`）**：按 `hostHash` 与 `pidHash` 找出同一进程、同一逻辑通信器的所有 rank，选其中最小 rank 的 `comm` 作为领头 **`intraComm0`**，记录 `intraRank`（`0..intraRanks-1`）与 `intraRanks`。领头 `intraComm0` 上有两个按 64 字节缓存行填充隔离的 64 位原子字段：`intraBarrierCounter` 与 `intraBarrierGate`。 [同进程 clique 初始化](../../src/init.cc#L920-L970) · [缓存行填充字段](../../src/include/comm.h#L574-L584)
- **入组聚类与防死锁排序（`ncclGroupCommJoin()`）**：把共享同一 `intraComm0` 的兄弟 `comm` **相邻插入** `ncclGroupCommHead[type]` 链表；不同 clique 按 **`commHash` 升序**排列。这样即使同进程两个线程分别以 `(commA, commB)` 和 `(commB, commA)` 的相反顺序入组，`doLaunches()` 仍会按相同的 clique 顺序进入屏障，避免跨通信器死锁。 [聚类与按 commHash 排序](../../src/include/group.h#L97-L112)
- **为什么把屏障拆成 `In(comm, x)` 与 `Out(comm)` 两半？**
  - `ncclCommIntraBarrierIn(comm, x)`：单卡进程（`intraRanks == 1`）直接写本地 `intraBarrierGate`；多卡进程以 `__ATOMIC_RELEASE` 对 `comm0->intraBarrierCounter` 原子加 `(uint64_t(x) << 32) + 1`（低 32 位计到达人数，高 32 位累加各 rank 贡献值 `x`）。当最后一位 rank 使低 32 位等于 `intraRanks` 时，清零 `intraBarrierCounter` 并将 `(sum(x) << 32) | (phase ^ 1)` 写入 `comm0->intraBarrierGate` 放行全体。
  - `ncclCommIntraBarrierOut(comm)`：翻转本地 `intraBarrierPhase ^= 1`，自旋等待 `comm0->intraBarrierGate` 最低位等于 `phase`（前 5 μs 紧自旋，超过 5 μs 后每轮 `sched_yield()`），放行后执行 `__ATOMIC_ACQUIRE` 栅栏并返回高 32 位归约总和 `sum(x)`。
  - **一套代码兼容两种线程模型**：单线程管 4 卡时，循环先对 4 个 `comm` 依次调 `In()`（前 3 次不阻塞，第 4 次凑齐立即开闸），下一循环对 4 个 `comm` 调 `Out()` 直接通过，**不会自我死锁**；4 线程各管 1 卡时，每线程调 1 次 `In()` 后在 `Out()` 处阻塞，直到 4 线程全部到达后同步放行。 [分阶段归约屏障实现](../../src/include/comm.h#L732-L765)

##### 2. `doLaunches()` 如何按轮次协调 `isCeColl` 与普通内核计划

以同进程 4 卡（rank 0..3）开启 `NCCL_LAUNCH_MODE=GROUP` 为例，`doLaunches()` 按 clique 切分链表（`comm->intraComm0 == cliqueHead->intraComm0`），执行如下轮次状态机： [doLaunches 轮次主循环](../../src/group.cc#L267-L326)

| 轮次阶段 | `doLaunches()` 对 clique 内每个 `comm` 执行的操作 | 归约值 `x` 与 `isCeColl` 的行为 |
| --- | --- | --- |
| **第 0 阶段 · 准备与首轮签到**（L270–L286） | 检查图捕获一致性（若同 clique 部分卡捕获、部分未捕获则直接报错，且因已签到未退出屏障会导致通信器不可恢复）→ `cudaSetDevice()` → `ncclLaunchPrepare()` → **`ncclCommIntraBarrierIn(comm, 1)`**。 | 各卡先产出完整 `planQueue`（`collCeTaskQueue` 在前，每个 CE 任务 1 个独立 plan；常规集合/P2P 计划在后），全部强制贡献 `x = 1`，保证至少进入第 1 轮。 |
| **第 `k` 轮 · 同步发射**（L288–L316） | 1. **`moreRounds = (0 != ncclCommIntraBarrierOut(comm))`**。<br>2. 若 `moreRounds` 为真，弹出 `plan = unlaunchedPlansHead`。<br>3. 若 `plan != nullptr`：`cudaSetDevice()` → `ncclLaunchKernelBefore_NoUncapturedCuda()` → 按 `plan->isCeColl` 调 `ncclLaunchCeColl()` 或 `ncclLaunchKernel()`。<br>4. **先签到**：`ncclCommIntraBarrierIn(comm, unlaunchedPlansHead != nullptr ? 1 : 0)`。<br>5. **后主机收尾**：若 `plan != nullptr`，调 `ncclLaunchKernelAfter_NoCuda()`。 | 只要同进程**任意一张卡**还有后续计划（`sum(x) > 0`），所有卡都进入下一轮。对 `isCeColl`：`Before` 内的 `uploadWork()` 直接早退；发射时提交本卡的 `ncclMemOpSync()` + CUDA 复制；先调 `In()` 放行下一轮，再在 `After` 中登记 `plan->reclaimer`。 |
| **最终轮 · 同步收尾**（L317–L323） | 上一轮所有卡均贡献 `x = 0`（`sum(x) == 0`），`moreRounds` 为假 → 依次 `cudaSetDevice()` → `ncclLaunchFinish()` → `break` 退出该 clique。 | 全部 rank 均已发射完各自全部 CE 与普通内核计划后，才统一记录 `finishedEvent`、推进 `deviceStream` 及 `launchOrder`。 |

##### 3. 与方式 1 结合时的两个典型行为

1. **同组混合「CE 集合 + 普通内核」自动分轮对齐**：若 4 卡在同一个组里先调 1 次 `ncclAlltoAll()`（方式 1）再调 1 次 `ncclAllReduce()`（普通内核），每张卡的 `planQueue` 都有 `[plan0(isCeColl=true), plan1(isCeColl=false)]`。在 `NCCL_LAUNCH_MODE=GROUP` 下，第 1 轮 4 卡齐步提交 `ncclLaunchCeColl()`（轮末 `sum(x)=4`），第 2 轮 4 卡齐步提交 `ncclLaunchKernel()`（轮末 `sum(x)=0`），第 3 轮齐步 `ncclLaunchFinish()`。
2. **计划数不对称时的空轮次（`plan == nullptr`）**：若某次混合组里 rank 0 产出 2 个 plan（例如 1 个 CE 计划 + 1 个非对称 P2P 计划），而 rank 1 只有 1 个 CE 计划，第 1 轮后 `sum(x) = 1 != 0`，rank 1 在第 2 轮仍会进入 `moreRounds == true`，弹出 `plan == nullptr`、跳过发射与 `After`、直接贡献 `x = 0` 参与同步，直到第 3 轮与 rank 0 一起进入 `ncclLaunchFinish()`。此外，注意 `ncclLaunchKernelBefore_NoUncapturedCuda()` 的命名约束：非图捕获模式下，它不允许在屏障内部调用额外未捕获 CUDA API（普通内核仅写主机 `workFifoBuf`，方式 1 则直接返回），避免同进程多线程在屏障内争抢 CUDA 驱动全局锁。 [Before 注释与实现](../../src/enqueue.cc#L1151-L1153) · [无未捕获 CUDA 入口](../../src/enqueue.cc#L1552-L1558) · [After 入口](../../src/enqueue.cc#L1666-L1673)

至此，方式 1（零线程块集合复制）从窗口注册、准入判定、地址与同步机制到进阶发射调度的整条链路已全部闭环。如果整次集合调用在[图 7](#two-level-ce-selection) 的第一关未命中方式 1（例如未注册对称窗口、跨节点通信或未开启 `NCCL_CTA_POLICY_ZERO`），集合会拆成逐对端任务或进入常规集合调度；接下来第 3 节切入**方式 2**，看同机 `p2pTransport` 如何在连接层面借助 CPU 发送代理和复制引擎搬运协议槽。

<a id="p2p-ce-path"></a>

## 3. 方式 2 · GPU 点对点传输使用复制引擎

**`NCCL_P2P_USE_CUDA_MEMCPY=1` 启用发送侧的复制代理回调。** 对已选好 GPU 点对点写连接、使用 Simple 协议的一笔发送，**CPU 发送代理的 `p2pSendProxyProgress()` 调用 `cudaMemcpyAsync()`**，把本卡 `ceDevBuff` 的数据搬到对端 `recvFifo`。两端 GPU 内核仍分别填槽、取槽。下面按配置与协议、建连、启动内核、单槽搬运的顺序追这条链。

<a id="p2p-ce-conditions"></a>

### 3.1 开关、写模式与协议

| 方式 2 的检查项 | 满足条件时 | 条件未满足时 |
| --- | --- | --- |
| **本次确实有一笔常规的对端发送** | `AlltoAll`、`Gather`、`Scatter` 拆成 `ncclTaskP2p`，或常规集合算法在某通道安排了向对端发送。收发任务由 `ncclProxySaveOp()` 找到该连接。 | `count=0` 提前结束，单 rank 或发给自身走本地路径，无发送的一端只处理接收。整次集合若选中方式 1，由 `ncclLaunchCeColl()` 提交；若命中对称窗口内核（`collSymTaskQueue`），也不经过该连接的复制代理。 |
| **该发送选中 `p2pTransport`，可直接访问对端 GPU 且同机共享内存可用** | `selectTransport()` 按对端、通道和方向选连接，GPU 点对点拓扑检查成功，且两端能通过同机 POSIX 共享内存交换 `sendMem`/`recvMem`。 | 需要中间 GPU（`intermediateRank != -1`）时，启用复制会使 `p2pCanConnect()` 拒绝该路径。拓扑判定应选网络时也会拒绝。由于 `useMemcpy=1` 在 `p2pSendProxySetup()` 与 `p2pRecvConnect()` 中通过同机 POSIX SHM 共享控制区（`ncclShmAllocateShareableBuffer()` / `ncclShmImportShareableBuffer()`），跨主机的 MNNVL 连接无法导入对端 SHM，因此方式 2 仅适用于同主机 GPU 间。选中 `netTransport` 或共享内存等连接后，执行对应传输，跨机 InfiniBand/RoCE 示例走网卡。 |
| **初始化时设置 `NCCL_P2P_USE_CUDA_MEMCPY=1`，且成功建立 GPU 点对点写连接** | 发送回调为 `p2pSendProxyProgress()`。建连时将对端协议地址保存为 `recvFifo`，把本卡发送协议地址换成 `ceDevBuff`。 | 默认关闭时，GPU 点对点传输由内核搬运。开关开启但建连仍收到读模式时，`p2pSendConnect()` 的读模式检查可以直接报错，见下文的收端连接说明。 |
| **最终协议为 `NCCL_PROTO_SIMPLE`，本笔数据确实使用协议槽** | 逐对端任务通过 `addP2pToPlan()` 选协议。常规集合任务由集合算法调优选协议，`calcCollChunking()` 把它写入代理任务。发送内核把有效数据写进协议槽后，代理可提交设备到设备复制。 | `p2pSendProxyProgress()` 发现 `p != NCCL_PROTO_SIMPLE` 就跳过 CUDA 复制（逐对端路径会跳过 `NCCL_PROTO_LL`，常规集合还会跳过 NVLink 上常见的 `NCCL_PROTO_LL128`）。若所选算法、连接或直接用户缓冲区路径绕开这套协议槽，这笔也不会经该回调完成方式 2。 |

[空任务与单 rank](../../src/enqueue.cc#L2548-L2571) · [集合实现分派](../../src/enqueue.cc#L2573-L2612) · [按对端选择传输](../../src/transport.cc#L14-L37) · [GPU 对等连接检查](../../src/transport/p2p.cc#L122-L141) · [开关与回调](../../src/transport/p2p.cc#L1127-L1144) · [写连接的槽地址与 SHM 导入](../../src/transport/p2p.cc#L485-L537) · [控制区 SHM 分配](../../src/transport/p2p.cc#L636-L643) · [逐对端协议选择](../../src/enqueue.cc#L806-L835) · [集合代理协议](../../src/enqueue.cc#L2127-L2149) · [放入代理队列](../../src/proxy.cc#L565-L581) · [协议检查与复制](../../src/transport/p2p.cc#L762-L792)

**写模式要看接收端返回的连接信息。** `p2pSendSetup()` 在启用复制时强制自己的 `useRead=0`，但 `p2pRecvSetup()` 仍把 `p2pGetInfo()` 的结果写进返回给发送端的 `info->read`，且在 `info->read == 1` 时甚至不会在接收端 `recvDevMem` 中为 `NCCL_PROTO_SIMPLE` 分配协议缓冲区。如果接收端返回 `read=1`，`p2pSendConnect()` 在复制模式没有 `sendDevMem`，会走源码中的错误分支返回 `ncclInternalError`。同计算能力为 8.0 的 GPU 经 NVLink 时，拓扑代码默认可能选读模式。对此应让各进程设置 `NCCL_P2P_READ_ENABLE=0`，使建连双方均选写模式。 [读取设置](../../src/transport/p2p.cc#L308-L321) · [读模式的默认拓扑条件](../../src/graph/paths.cc#L368-L372) · [发送建连参数](../../src/transport/p2p.cc#L360-L423) · [接收端返回信息](../../src/transport/p2p.cc#L429-L479) · [交换信息后调用发送侧连接函数](../../src/transport.cc#L175-L216) · [发送侧读模式检查](../../src/transport/p2p.cc#L485-L512)

**逐对端协议算例。** 以已拆成 `ncclTaskP2p` 的 `Scatter` 为例。跨机场景中，假设该次计划的 `nChannelsMax=4`，每个发送通道均有低延迟缓冲区，并使用默认 `NCCL_P2P_LL_THRESHOLD=16384`。判定阈值是 `4 × 16384 = 65536` 字节。root 发给某个 rank 的数据段为 32 KiB 时选 `NCCL_PROTO_LL`，机内这笔跳过 CUDA 复制；数据段为 256 KiB 时选 `NCCL_PROTO_SIMPLE`，满足机内写连接和开关条件才提交设备到设备复制。比较的是**发给某一个 rank 的数据段大小**，它与 root 发送缓冲区的总长是两个量。这个阈值属于 `addP2pToPlan()`（逐对端仅在 `LL` 与 `Simple` 之间选择）。`ncclCeScatter()` 走集合复制，常规 `AllGather` 走集合算法调优（可在 `LL`、`LL128`、`Simple` 之间选择），两者都不用这条逐对端消息阈值。 [默认值](../../src/enqueue.cc#L779-L780) · [按方向选协议](../../src/enqueue.cc#L806-L838) · [代理跳过非 Simple 协议](../../src/transport/p2p.cc#L762-L782)

<a id="collectives-using-p2p-ce"></a>

#### 3.1.1 八种集合逐项对照 · 方式 2 用在哪些发送上

**结论：下表八种集合都有能用方式 2 的常规实现，但支持范围是一笔合格的 GPU 点对点发送。** `p2pSendProxyProgress()` 按连接回调推进，函数体检查协议、槽位和就绪进度，没有按集合名称筛选。每一行都要满足[第 3.1 节的共同条件](#p2p-ce-conditions)。表中的环形 Simple 是集合内核调用该传输的具体例子。

| 集合通信 | 方式 2 支持结论与适用发送 | 该操作中典型的不用情况 |
| --- | --- | --- |
| `AlltoAll` | **有条件支持。** 常规 `p2pTaskAppend()` 拆出的逐目标发送使用 `connIndex=1`。本机直达对端的 Simple 写连接可用复制引擎。 | 整次调用若选方式 1，则进入集合复制。发送给自己的段走本地复制，发送到跨机网络对端的段走网络分支。 |
| `Gather` | **有条件支持。** 常规路径由非根 rank 向根 rank 发送，合格的本机发送连接使用 `connIndex=1`。 | 整次调用若选方式 1，则走集合复制。根 rank 自己的段属于本地数据，跨机送往根 rank 的段由网络后端处理。 |
| `Scatter` | **有条件支持。** 常规路径由根 rank 向各目标发送，合格的本机发送连接使用 `connIndex=1`。 | 整次调用若选方式 1，则走集合复制。非根 rank 的任务是接收，该发送侧复制由对端的根 rank 推进。根发往自身或网络对端的片段各自走本地或网络路径。 |
| `AllGather` | **有条件支持。** 常规 `collTaskAppend()` 保留集合任务。以环形 Simple 为例，合格的本机后继发送使用 `connIndex=0`，包含本 rank 数据的发送和收到数据后的转发。 | 整次调用若选方式 1，则走集合复制。常规执行若选到 `NCCL_PROTO_LL`/`LL128`，或因注册了对称窗口而被 `ncclMakeSymmetricTaskList()` 分流至对称内核（`collSymTaskQueue`），或选用 NVLS 等未使用此协议槽的路径，则不会在这条回调里提交复制。 |
| `Broadcast` | **有条件支持。** 方式 1 无广播入口。常规环形 Simple 实现按 `ncclPatternPipelineFrom`，根和中间转发 rank 向下一跳的合格本机发送使用 `connIndex=0`。 | 流水末端只接收，`NeedProxy()` 对该 rank 的发送方向返回假；选到 `LL`/`LL128`、对称内核或连接不符合共同条件的发送走各自的路径。 |
| `AllReduce` | **有条件支持。** 以常规环形 Simple 为例，`ncclPatternRingTwice` 中传递归约中间结果及传播已归约数据的本机发送，用 `connIndex=0`。 | 归约由 GPU 集合内核计算。选到 `LL`/`LL128`、对称内核，或选择其他算法（例如通过 NVLink 多播而未走此协议槽）的搬运不进该回调。 |
| `ReduceScatter` | **有条件支持。** 以常规环形 Simple 为例，初始块发送和 `recvReduceSend()` 之后的转发若使用合格本机连接，则走 `connIndex=0`。 | 最后的 `recvReduceCopy()` 在本卡写回归约结果，该阶段没有向下一跳发送。归约过程由 GPU 内核执行；选到 `LL`/`LL128`、对称内核或 NVLS 时也不进该回调。 |
| `Reduce` | **有条件支持。** 以常规环形 Simple 为例，`ncclPatternPipelineTo` 中非根 rank 向下一跳发送或归约后转发，合格本机连接使用 `connIndex=0`。 | 根 rank 做最后的接收归约与写回，流水到根就结束，`NeedProxy()` 在根的发送方向返回假；选到 `LL`/`LL128` 时也不提交复制。 |

[常规任务入队](../../src/enqueue.cc#L2573-L2612) · [对称内核分流](../../src/scheduler/symmetric_sched.cc#L12-L45) · [环形和流水模式](../../src/enqueue.cc#L1985-L2015) · [流水首尾的代理判断](../../src/proxy.cc#L30-L42) · [集合连接槽](../../src/proxy.cc#L587-L602) · [逐对端连接槽](../../src/proxy.cc#L709-L713) · [广播内核](../../src/device/broadcast.h#L34-L69) · [全归约内核](../../src/device/all_reduce.h#L49-L73) · [归约分发内核](../../src/device/reduce_scatter.h#L37-L64) · [归约到根的内核](../../src/device/reduce.h#L27-L62)

**已选方式 2，但当前尚未调用 `cudaMemcpyAsync()`。** 即使连接和协议都通过检查，代理仍要等发送内核发布当前槽。源码要求还有未提交的步骤、在途槽没有占满，并且发送侧 `ceRecvMem->tail > sub->base + sub->transmitted`。没满足时当前轮继续等待，之后进度推进可以提交。这个状态与「协议检查直接跳过复制」不同。 [代理跳过非 Simple、等待进度和提交复制](../../src/transport/p2p.cc#L762-L792)

**常规 `AllGather` 走环形算法和 Simple 协议时，函数这样接起来。**

1. `scheduleCollTasksToPlan()` 既创建集合内核工作，也给各通道登记代理操作。`calcCollChunking()` 将 `ncclPatternRing` 和 `NCCL_PROTO_SIMPLE` 传给代理（环形 Simple 下可设 `chunkSteps = 4`、`sliceSteps = 2`）。GPU 仍运行环形 `AllGather` 的收集和转发内核。 [环形模式](../../src/enqueue.cc#L2000-L2005) · [代理协议与模式](../../src/enqueue.cc#L2127-L2149) · [登记内核工作和代理操作](../../src/enqueue.cc#L704-L727) · [环形内核](../../src/device/all_gather.h#L37-L70)
2. `ncclProxySaveOp()` 对 `ring->next` 调用 `SaveProxy(..., proxySend, ..., 0, ...)`，从这个发送连接取回调。建连选了 `p2pTransport` 且开启复制时，`p2pSendConnect()` 把该连接的 `proxyProgress` 绑定到 `p2pSendProxyProgress()`。 [建立环形连接](../../src/transport/generic.cc#L18-L25) · [查连接回调](../../src/proxy.cc#L565-L602) · [绑定回调](../../src/transport/p2p.cc#L504-L520) · [安装复制回调](../../src/transport/p2p.cc#L1134-L1144)
3. `p2pSendProxyProgress()` 检查 `args->protocol` 和当前槽的就绪进度，随后在 `ceDevBuff` 和 `recvFifo` 之间提交 `cudaMemcpyAsync()`，并按 `args->sliceSteps` 推进步骤。假设两机各两卡，一个通道的环是 `0 → 1 → 2 → 3 → 0`，rank 0、1 同机且 2、3 同机，那么合格的 `0 → 1`、`2 → 3` 可用方式 2，`1 → 2`、`3 → 0` 的跨机发送仍经网络后端。 [代理的协议与槽条件](../../src/transport/p2p.cc#L750-L798) · [网络代理](../../src/transport/net.cc#L1313-L1323)

<a id="p2p-ce-reducecopy-collectives"></a>

##### 其他集合内核也会用 reduceCopy() 吗

**会。这里看的是走协议槽、实际进入 `genericOp()` 搬运分支的 Simple 内核。** `reduceCopy()` 是 GPU 内核内的通用设备函数，处理这一步的源指针、目标指针和运算。不同集合使用不同的设备原语，原语再调用 `genericOp()`，后者按本步的收发角色和用户缓冲区配置 `srcs[]`、`dsts[]`，然后交给 `reduceCopy()`。复制引擎只接手已写入发送槽的字节。 [设备原语封装](../../src/device/prims_simple.h#L857-L937) · [用源、目的指针调用设备复制](../../src/device/prims_simple.h#L266-L285) · [跨卡复制提交](../../src/transport/p2p.cc#L773-L792)

| 本节所举的常规 Simple 实现 | GPU 内核调用的原语 | 此处的 `reduceCopy()` 做什么 |
| --- | --- | --- |
| `AlltoAll`、`Gather`、`Scatter` 拆出的发送与接收 | `directSend()`、`directRecv()` | 单源、单目的。发送时把应用数据写入本卡发送槽；接收时把接收槽读入用户缓冲区。 |
| 环形 `AllGather`、环形 `Broadcast` | 例如 `directRecvCopyDirectSend()` | 转发时可以从一个接收槽读数据，同时写本卡结果和下一跳的发送槽。下一跳若符合方式 2，复制引擎再跨卡搬这个发送槽。 |
| 环形 `AllReduce`、`ReduceScatter`、`Reduce` | 例如 `directRecvReduceDirectSend()`、`recvReduceSend()`、`recvReduceCopy()` | 归约步骤会读取接收的数据和本卡输入，用 `applyReduce()` 合并后再存储。存入发送槽的中间结果可交给复制引擎继续传，最后只写回本卡结果的步骤没有这笔跨卡复制。 |

[逐对端 Simple 收发](../../src/device/sendrecv.h#L15-L46) · [AllGather 的转发](../../src/device/all_gather.h#L48-L70) · [Broadcast 的转发](../../src/device/broadcast.h#L42-L52) · [AllReduce 环形归约与转发](../../src/device/all_reduce.h#L49-L73) · [ReduceScatter 环形归约](../../src/device/reduce_scatter.h#L37-L53) · [Reduce 环形归约](../../src/device/reduce.h#L39-L51) · [设备函数执行归约](../../src/device/common_kernel.h#L100-L124)

### 3.2 建连与排程 · 两组地址分别怎么进 GPU 内核

| 传入 GPU 的信息 | 主机端怎样填值 | GPU 端从哪里取 |
| --- | --- | --- |
| **用户缓冲区的这一个数据段** | `p2pTaskAppend()` 把段起点存入 `ncclTaskP2p::buff`，`scheduleP2pTasksToPlan()` 取出它，`addP2pToPlan()` 填入相应 rank 的 `ncclDevWorkP2p::sendAddr` 或 `recvAddr`。 | `RunWorkBatch::run()` 先按通道用 `partBeg` 缩小到本通道的数据范围。`runSend()` 把 `work->sendAddr` 当输入，`runRecv()` 把 `work->recvAddr` 当输出，交给 `Primitives`。 |
| **发送端 GPU 的协议槽基址** | `p2pSendProxySetup()` 在发送 GPU 分配 `ceDevBuff`。`p2pSendConnect()` 先把对端的 Simple 缓冲区地址交给发送代理保存为 `recvFifo`，再把 `send->conn.buffs[NCCL_PROTO_SIMPLE]` 换成发送 GPU 上的 `ceDevBuff`。 | 连接成功后，`ncclTransportP2pSetup()` 把 `ncclConnInfo` 复制到设备连接表。发送内核里的 `loadSendConn()` 从表中读 `buffs[NCCL_PROTO_SIMPLE]`，存到 `connEltsFifo`。 |
| **接收端 GPU 的协议槽基址** | `p2pRecvConnect()` 把接收 GPU 自己的 Simple 协议缓冲区填入 `recv->conn.buffs[NCCL_PROTO_SIMPLE]`。它和发送代理保存的 `recvFifo` 指向接收 GPU 的同一块协议缓冲区，两端各自使用可访问的地址。 | `loadRecvConn()` 从设备连接表读取本卡的 `buffs[NCCL_PROTO_SIMPLE]`，也存到自己的 `connEltsFifo`。 |

`setDataPtrs()` 把应用指针保存到线程组共享的 `userInput`、`userOutput` 字段。两端的 `connEltsFifo` 来自**另一组信息**，也就是连接表。内核复制时会把应用地址与协议槽地址配成一对。建连阶段的主机到设备 `cudaMemcpyAsync()` 只搬 `ncclConnInfo` 这份连接描述，实际通信的数据复制发生在后面的 GPU 收发工作和设备到设备复制中。[点对点任务与应用地址](../../src/enqueue.cc#L2395-L2408) · [任务取出与排程](../../src/enqueue.cc#L1078-L1098) · [设备工作字段](../../src/enqueue.cc#L907-L935) · [按通道缩小范围](../../src/device/sendrecv.h#L66-L83) · [换接和接收连接](../../src/transport/p2p.cc#L485-L558) · [连接描述传到设备](../../src/transport.cc#L206-L235) · [保存用户指针](../../src/device/prims_simple.h#L737-L742)

<a id="p2p-ce-kernel-launch"></a>

### 3.3 收发内核怎样加载和启动

**方式 2 启动的是正常的 GPU 点对点收发内核。** 复制开关修改传输层连接，组提交仍然通过普通内核分支启动 GPU 线程。以下以独立的纯点对点计划、常规组提交为例。方式 1 在同一个组提交处分派到 `ncclLaunchCeColl()`。 [组提交的两条分支](../../src/group.cc#L291-L315)

![图 9。方式 2 内核由构建脚本生成，初始化查询属性，组提交选择内核，主机获取驱动函数句柄并启动内核，GPU 按通道执行收发。](ce-diagrams/09-p2p-ce-kernel-launch.svg)

**图 9 · 先找到内核，再提交网格。** 图 9 的最后一框接上图 8，说明此时 GPU 已有线程执行两侧本卡缓冲区读写。CPU 代理提交跨卡复制使用自己的 CUDA 流。[打开图 9 原图](ce-diagrams/09-p2p-ce-kernel-launch.svg)

| 阶段 | 谁调用哪个函数 | 到了这一步，NCCL 拿到了什么 |
| --- | --- | --- |
| **构建 NCCL** | `src/device/generate.py` 为 `SendRecv` 生成 `sendrecv.cu` 和主机函数表 `host_table.cc`，由 `nvcc` 编译并进行设备链接。宏 `DEFINE_ncclDevKernel` 展开出 `__global__` 入口 `ncclDevKernel_SendRecv`。 | 内核及它在 `ncclDevKernelForFunc[]` 中的地址随 NCCL 库编入。设备入口使用 `FuncCopy`、`int8_t`，这里以字节推进收发数据。 [函数表生成](../../src/device/generate.py#L292-L312) · [设备入口生成](../../src/device/generate.py#L373-L415) · [内核宏](../../src/device/common.h#L406-L409) · [构建规则](../../src/device/Makefile#L99-L123) |
| **通信器初始化，查询和设置内核属性** | 初始化线程先调用 `cudaSetDevice(cudaDev)`，然后执行 `ncclInitKernelsForDevice()`。它遍历可用内核符号，调用 `cudaFuncGetAttributes(&attr, fn)`，按配置用 `cudaFuncSetAttribute()` 设置动态共享内存上限等属性。 | 拿到该设备上内核的共享内存、局部内存等属性。CUDA 官方还明确说明，`cudaFuncGetAttributes()` 可以触发内核装入设备内存。这一步没有提交 GPU 线程块。 [初始化调用](../../src/init.cc#L1526-L1539) · [属性查询与设置](../../src/enqueue.cc#L28-L79) · [CUDA 内核加载说明](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/lazy-loading.html#forcing-a-module-to-load-eagerly-at-runtime) |
| **组提交，选内核和打包工作** | `ncclEnqueueCheck()` 将 `ncclAlltoAll()` 拆出的任务入队。最外层组结束后，`groupLaunch()` 调到 `doLaunches()`，由它调用 `ncclLaunchPrepare()`。本例 `scheduleP2pTasksToPlan()` 用 `ncclDevFuncId_P2p()` 查表，将地址写进 `plan->kernelFn`。 | 纯收发计划选中 `ncclDevKernel_SendRecv`。`finishPlan()` 打包通道和工作批次，启动前 `uploadWork()` 放好 `ncclDevWorkP2p`，其中有每个 rank 的应用段地址和长度。 [内部组入口](../../src/enqueue.cc#L2632-L2657) · [最外层组结束](../../src/group.cc#L646-L671) · [组调用提交](../../src/group.cc#L595-L605) · [准备计划](../../src/group.cc#L268-L276) · [选内核](../../src/enqueue.cc#L1039-L1049) · [打包批次](../../src/enqueue.cc#L182-L225) · [启动前放好工作](../../src/enqueue.cc#L1552-L1557) |
| **启动前取 CUDA 驱动函数句柄** | `doLaunches()` 切到 `comm->cudaDev` 后调用 `ncclLaunchKernel()`。它使用 `cudaGetFuncBySymbol(&fn, plan->kernelFn)`。 | 把已选中的内核符号取成 `CUfunction fn`，供驱动的启动接口使用。 [选择设备与分派](../../src/group.cc#L299-L310) · [取得句柄](../../src/enqueue.cc#L1565-L1587) · [CUDA Runtime API](https://docs.nvidia.com/cuda/archive/12.1.0/cuda-runtime-api/group__CUDART__DRIVER.html) |
| **CUDA 驱动实际提交线程块** | 当编译用的 `CUDART_VERSION` 和 `driverVersion` 都至少为 `11080` 时，NCCL 调用 **`cuLaunchKernelEx(&launchConfig, fn, nullptr, extra)`**。否则调用 **`cuLaunchKernel(...)`**。 | `grid.x` 是 `plan->channelMask` 中置位的通道数，`block.x` 是 `plan->threadPerBlock`，动态共享内存和运行流也随启动参数传入。 `extra` 里放的是 `plan->kernelArgs` 的指针和大小。GPU 按网格调度线程块。 [网格、线程块、参数和流](../../src/enqueue.cc#L1565-L1594) · [驱动提交分支](../../src/enqueue.cc#L1644-L1658) |
| **GPU 内核选中这一笔收发** | `ncclDevKernel_SendRecv` 进入 `ncclKernelMain()`，根据 `blockIdx.x` 和 `channelMask` 定位通道，把工作批次装入线程块共享内存。随后按工作函数编号进 `RunWorkBatch::run()`，该通道的发送、接收线程再分别进入 `runSend<ProtoSimple<1,1>>()`、`runRecv<ProtoSimple<1,1>>()`。 | GPU 内核取得当前通道的工作描述和设备连接表，开始按图 8 的顺序填、取协议槽。如果混合计划已有其他专用内核，代码会保留该内核，设备侧可通过 `ncclDevFuncTable` 按批次分派收发工作。 [设备装载与分派](../../src/device/common.h#L331-L398) · [已选专用内核判断](../../src/enqueue.cc#L1045-L1049) · [方向与协议分派](../../src/device/sendrecv.h#L139-L170) |

**「加载内核」和「加载本次工作」是两件事。** CUDA 加载的是构建时编入的设备代码，NCCL 初始化会用 `cudaFuncGetAttributes()` 查询它，提交时用 `cudaGetFuncBySymbol()` 获取入口句柄。NCCL 的 `uploadWork()` 传的是本次通信的地址、长度等工作描述，能放下则放在内核参数内，否则放在工作队列缓冲区或持久设备缓冲区。GPU 的 `loadWorkBatchToShmem()` 再把对应批次的描述读进共享内存，读完才开始执行收发。 [准备参数](../../src/enqueue.cc#L182-L200) · [上传工作描述](../../src/enqueue.cc#L1151-L1214) · [持久设备缓冲区](../../src/enqueue.cc#L1221-L1242) · [设备装入批次](../../src/device/common.h#L357-L390)

<a id="p2p-ce-sm-scope"></a>

#### 为什么方式 2 还有收发内核，占用哪些 SM 工作

**方式 1 的「零线程块」针对整个 NCCL 集合通信计划。方式 2 的开关只把 GPU 到 GPU 的一段搬运交给复制引擎。** 这是两个不同位置的选择。前者在 `taskAppend()` 选集合实现，后者在 `p2pTransport` 的发送连接上安装代理回调。方式 2 保留常规的设备收发工作，所以两端都还会运行 NCCL GPU 内核。 [集合入队条件](../../src/enqueue.cc#L2573-L2589) · [点对点代理回调](../../src/transport/p2p.cc#L1134-L1144) · [NVIDIA 零线程块说明](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#zero-cta-optimization)

**从组提交的分支就能看出为什么。** `doLaunches()` 里的实际判断如下。方式 2 的普通收发计划走 `else`，由 `ncclLaunchKernel()` 启动 GPU 线程块。设备内核里的 `runSend()`、`runRecv()` 是收发代码的入口，负责相应方向的工作。

```cpp
if (plan->isCeColl) {
  NCCLCHECKGOTO(ncclLaunchCeColl(comm, plan), result, failure);
} else {
  NCCLCHECKGOTO(ncclLaunchKernel(comm, plan), result, failure);
}
```

[组提交原代码](../../src/group.cc#L299-L312) · [CUDA 驱动启动 API](../../src/enqueue.cc#L1644-L1658) · [设备收发入口](../../src/device/sendrecv.h#L15-L46)

**`reduceCopy()` 在已经启动的内核里执行。** 以独立的点对点收发计划为例，主机的 `ncclLaunchKernel()` 用 `cuLaunchKernelEx()` 或 `cuLaunchKernel()` 启动 `__global__` 入口 `ncclDevKernel_SendRecv`。GPU 上线程块里的发送线程再依次执行 `RunWorkBatch::run() → runSend() → directSend() → genericOp() → reduceCopy()`。`reduceCopy()` 的签名是 `__device__ __forceinline__`，它的读写指令由**同一批已经启动的 GPU 线程**完成。一次 `reduceCopy()` 不会再次调用 `ncclLaunchKernel()`，也不会为当前槽再启动一批线程块。`runSend()` 在内核里循环处理本通道的数据块。

发送端这次调用的源、目的地址也可以在代码里对上。`runSend()` 用 `work->sendAddr` 提供应用段，`genericOp()` 把该段加上本轮偏移后填入 `srcs[0]`。发送连接的 `buffs[NCCL_PROTO_SIMPLE]` 在建连时已换成 `ceDevBuff`，`waitPeer()` 用当前步号算出本地槽地址并填入 `dsts[0]`。当 `reduceCopy()` 用设备线程加载和存储这两个地址时，就是 **GPU 0 的 SM 正在把应用数据写入本卡 `ceDevBuff`**。 [选择收发入口](../../src/enqueue.cc#L1039-L1049) · [声明 GPU 内核入口](../../src/device/common.h#L385-L409) · [发送循环](../../src/device/sendrecv.h#L15-L29) · [设备函数签名](../../src/device/common_kernel.h#L269-L285) · [把地址换成本地槽](../../src/transport/p2p.cc#L504-L512) · [按步号算槽地址](../../src/device/prims_simple.h#L141-L163) · [准备源地址及执行 `reduceCopy()`](../../src/device/prims_simple.h#L228-L294) · [GPU 线程加载](../../src/device/common_kernel.h#L81-L98) · [GPU 线程存储](../../src/device/common_kernel.h#L154-L176)

| 方式 2 里谁执行 | 它做的具体工作 |
| --- | --- |
| **发送侧 GPU 内核，占用发送卡的 SM** | `runSend()` 从本次工作的 `sendAddr` 取应用地址，按 `cursor` 分块。`waitPeer()` 等发送槽可用，线程执行 `reduceCopy()`，把应用数据写入本卡 `ceDevBuff`。写完发布长度和发送侧 `tail`，代理才能读这一槽。 |
| **CPU 发送代理提交，GPU 复制引擎搬运** | `p2pSendProxyProgress()` 等发送侧进度，调用 `cudaMemcpyAsync()`，从发送卡 `ceDevBuff` 复制到接收卡的 `recvFifo`。复制事件完成后，由代理发布接收侧 `tail`。 |
| **接收侧 GPU 内核，占用接收卡的 SM** | `runRecv()` 从本次工作的 `recvAddr` 取应用地址。`waitPeer()` 等接收侧 `tail`，线程再用 `reduceCopy()` 把接收协议槽读入应用 `recvbuff`，并更新 `head` 归还槽位。 |

[设备等待与推进](../../src/device/prims_simple.h#L109-L180) · [设备线程执行复制](../../src/device/prims_simple.h#L228-L294) · [实际设备写指令](../../src/device/common_kernel.h#L154-L176) · [代理复制与完成事件](../../src/transport/p2p.cc#L762-L792)

这也解释了为什么不能直接删掉方式 2 的两个内核：现有代理的源地址是 `ceDevBuff`，由发送内核填好后发布；目的地址是 `recvFifo`，应用指针 `recvAddr` 由接收内核使用。**代理完成时只把数据送到了对端协议槽，接收工作还要写入应用区。** 方式 1 能省掉这两段设备工作，是因为它用对称窗口计算对端应用地址，在 CUDA 流上提交直接复制以及前后同步。 [代理的源和目的地址](../../src/transport/p2p.cc#L773-L792) · [方式 1 的应用地址和同步](../../src/ce_coll.cc#L434-L470)

<a id="p2p-ce-device-buffer-copy"></a>

### 3.4 单槽传输 · 两端内核怎样交给 CPU 代理

**这里仍然调用常规的 GPU 收发内核。** `NCCL_P2P_USE_CUDA_MEMCPY=1` 改的是点对点连接的缓冲区和发送代理回调。**「复制引擎只搬其中一段」指的是同一份数据端到端经过的中间一跳。** 发送 SM 把这一槽的有效数据写入本卡 `ceDevBuff`，复制引擎再把这些字节从 GPU 0 的 `ceDevBuff` 搬到 GPU 1 的 `recvFifo`，最后接收 SM 把同一份数据写入应用 `recvbuff`。对这笔符合条件的发送，每个就绪槽的有效字节都由复制引擎搬过 NVLink。方式 1 的集合计划才走 `ncclLaunchCeColl()`，在注册好的用户缓冲区之间直接复制。下文只追已建成 GPU 点对点写连接、选中 `NCCL_PROTO_SIMPLE`、使用协议槽的 rank 0 → rank 1 发送。

<a id="figure-p2p-ce-device-buffer-copy"></a>

![图 8。发送内核填本卡 ceDevBuff，CPU 代理提交跨卡复制，接收内核从本卡接收槽写到用户 recvbuff。图中还标出两个 tail 与归还槽位的 head。](ce-diagrams/08-p2p-ce-device-buffer-copy.svg)

**图 8 · `NCCL_P2P_USE_CUDA_MEMCPY=1`，CPU 发送代理调用 `cudaMemcpyAsync()`。** GPU 0 和 GPU 1 的收发内核可以同时启动。图从上往下画的是**同一个槽**的数据依赖，连接控制信息单独标在虚线旁。[打开图 8 原图](ce-diagrams/08-p2p-ce-device-buffer-copy.svg)

#### 3.4.1 GPU 0 的发送内核怎样把 `sendbuff` 写进 `ceDevBuff`

1. **取出本通道的发送工作。** 完成[图 9 的内核启动](#p2p-ce-kernel-launch)后，`runSend<ProtoSimple<1,1>>()` 收到本通道的 `ncclDevWorkP2p`。它用 `work->sendAddr` 初始化发送原语，再用 `cursor` 依次处理本通道的数据块。 [按通道调整范围](../../src/device/sendrecv.h#L66-L83) · [发送循环](../../src/device/sendrecv.h#L15-L29)
2. **把本轮源、目的地址写进指针表。** `runSend()` 调用 `directSend(cursor, cursor, n)`，进入 `genericOp<0, 1, 0, 1, Input, -1>()`。这里有一个应用输入、一个发送连接，没有应用输出。线程组的 `tid == 0` 把 `userInput + srcIx + offset` 填入 `srcs[0]`。负责 `RoleWaitSend` 的线程在 `waitPeer()` 读连接的 `head`，等循环协议槽可用，再把 `connEltsFifo + (step % NCCL_STEPS) * connStepSize` 填到 `dsts[0]`。在本路径中 `connEltsFifo` 就是本卡的 `ceDevBuff`。函数名中的 `direct` 允许内核检查直接访问条件，这笔使用协议缓冲区的实际地址由 `waitPeer()` 的槽位分支决定。 [发送内核](../../src/device/sendrecv.h#L15-L29) · [发送包装函数](../../src/device/prims_simple.h#L863-L865) · [发送连接与槽跨度](../../src/device/prims_simple.h#L538-L572) · [等槽位和目标选择](../../src/device/prims_simple.h#L109-L163) · [填写应用地址](../../src/device/prims_simple.h#L228-L237)
3. **GPU 工作线程真正读写字节。** `subBarrier()` 使参与搬运的线程在指针准备好后再使用指针表。然后 `genericOp()` 调用 `reduceCopy()`。在这一笔纯发送中，它拿到一个源和一个目的，执行复制。 `reduceCopyPacks()` 按线程束和线程编号分配数据范围，用 `ld_volatile_global()` 从 `srcs[0]` 读入 `acc[u]`，再用 `st_global()` 写到 `dsts[0]`。**因此实际复制的是 GPU 0 的线程从应用显存读，再向 GPU 0 的中转显存写。** [工作线程和同步](../../src/device/prims_simple.h#L193-L237) · [调用 `reduceCopy()`](../../src/device/prims_simple.h#L266-L294) · [线程分地址](../../src/device/common_kernel.h#L41-L55) · [读数据](../../src/device/common_kernel.h#L81-L98) · [写数据](../../src/device/common_kernel.h#L154-L176)
4. **写好后再通知代理。** 仅在方式 2 下，`p2pSendConnect()` 会把 `send->conn.connFifo` 绑定到发送端锁页主机内存（`ncclCudaHostCalloc()` 分配的 `ceRecvMem->connFifo`），从而在设备端开启 `ConnFifoEnabled`；`waitPeer()` 在搬数据之前先写 `connFifo[step % NCCL_STEPS].size`。整个槽填好后，`barrier()` 汇合线程，`postPeer()` 在发送侧执行系统域内存栅栏 `fence_acq_rel_sys()` 并推进 `ceRecvMem->tail`，确保 `ceDevBuff` 数据与 `connFifo.size` 对 CPU 代理和复制引擎可见后才发布进度。 [记录长度](../../src/device/prims_simple.h#L122-L125) · [搬运后同步](../../src/device/prims_simple.h#L293-L295) · [发布发送进度](../../src/device/prims_simple.h#L172-L180) · [发送进度指针绑定](../../src/transport/p2p.cc#L504-L512)

#### 3.4.2 CPU 代理调用 `cudaMemcpyAsync()`，并通知 GPU 1

`p2pSendProxyProgress()` 看到 `ceRecvMem->tail > sub->base + sub->transmitted` 后，从 `connFifo[buffSlot].size` 取本槽有效字节数。**CPU 发送代理调用 `cudaMemcpyAsync()`**，把本槽从 `ceDevBuff` 复制到 `recvFifo`，然后在同一流记录 `cudaEventRecord()`。

```cpp
cudaMemcpyAsync(resources->recvFifo + buffSlot * stepSize,
                resources->ceDevBuff + buffSlot * stepSize,
                size, cudaMemcpyDeviceToDevice, resources->stream);
```

`buffSlot = (sub->base + sub->transmitted) % NCCL_STEPS`，`stepSize = proxyState->buffSizes[NCCL_PROTO_SIMPLE] / NCCL_STEPS` 是相邻协议槽的字节距离。逐对端点对点路径中 `chunkSteps = sliceSteps = 1`，每次复制对应一个槽；常规环形 Simple 集合中 `sliceSteps` 可大于 `1`（例如 `2`），代理仍以 `buffSlot * stepSize` 为起点搬运 `connFifo[buffSlot].size` 字节，并按 `args->sliceSteps` 推进 `sub->transmitted` 与 `sub->done`。这里交给复制引擎的目的地址是接收 GPU 的**协议槽**。`cudaEventQuery()` 返回成功后，代理才把 `sub->base + sub->done` 写入共享控制区的 `recvMem.tail`。这份进度与发送端的 `ceRecvMem->tail` 分别位于不同的内存域：`ceDevBuff` 与 `recvFifo` 在两端 GPU 显存中，`ceRecvMem` 位于发送进程的锁页主机内存（`ncclCudaHostCalloc()`），而 `shm`/`devShm` 位于跨进程的 POSIX 共享内存（`ncclShmAllocateShareableBuffer()` 并映射至两端 GPU 地址空间），分别传递「发送槽已写好」和「接收槽已填好」以及槽位归还信号。另外，`p2pSendProxyProgress()` 在入口将 `args->idle` 设为 `1` 后，提交复制或完成事件时未再清零；若无其他代理操作将其置 `0`，`ncclProxyProgress()` 在每轮轮询末尾会尝试拉取新任务并调用 `sched_yield()`。 [协议、槽位、复制和事件](../../src/transport/p2p.cc#L750-L798) · [控制区分配](../../src/transport/p2p.cc#L626-L643) · [代理空闲让出](../../src/proxy.cc#L975-L988)

#### 3.4.3 GPU 1 的接收内核怎样把协议槽读进 `recvbuff`

1. **接收内核等自己的 `tail`。** `runRecv<ProtoSimple<1,1>>()` 调用 `directRecv(cursor, n)`，进入 `genericOp<1, 0, 1, 0, -1, Output>()`。负责 `RoleWaitRecv` 的线程从 `recv->conn.tail` 轮询接收侧共享的 `recvMem.tail`，等它达到 `step + StepPerSlice`。这个内核可以比代理提交复制更早启动，读的是代理更新后的进度。 [接收内核](../../src/device/sendrecv.h#L32-L46) · [接收包装函数](../../src/device/prims_simple.h#L873-L875) · [接收进度绑定](../../src/transport/p2p.cc#L525-L536) · [读进度与等待](../../src/device/prims_simple.h#L109-L120) · [接收连接加载](../../src/device/prims_simple.h#L486-L516)
2. **一对地址的方向和发送侧不同。** `waitPeer()` 把本卡接收协议槽填入 `srcs[0]`，线程组的 `tid == 0` 把 `userOutput + dstIx + offset` 填入 `dsts[0]`。`reduceCopy()` 仍用 GPU 线程的加载和存储。它现在从 GPU 1 的接收协议槽读，把字节写进 GPU 1 的用户 `recvbuff`。 [接收槽指针](../../src/device/prims_simple.h#L126-L163) · [填写输出地址并调用复制](../../src/device/prims_simple.h#L228-L285)
3. **用完槽后归还发送方。** 线程汇合后，接收侧 `postPeer()` 推进连接的 `head`。收发连接的 `head` 接到同一份共享 `sendMem.head`。发送侧继续推进时用它确认循环槽是否已经可以覆盖。 [接收侧绑定 `head`](../../src/transport/p2p.cc#L531-L536) · [发送侧绑定同一份 `head`](../../src/transport/p2p.cc#L504-L509) · [接收侧加载 `head`](../../src/device/prims_simple.h#L495-L499) · [完成后更新进度](../../src/device/prims_simple.h#L172-L180)

#### 3.4.4 把应用偏移和协议槽偏移分开读

假设每个 rank 的发送段为 **256 KiB**，rank 0 给 rank 1 的应用段从 `sendbuff + 256 KiB` 起算，rank 1 给来源 rank 0 留的段从 `recvbuff + 0` 起算。再假设所跟踪的通道从段内偏移 0 开始，当前块与分片的偏移也为 0，本槽的有效数据是 **128 KiB**，连接当前 `step=2`。默认 Simple 协议缓冲区是 4 MiB，`NCCL_STEPS=8`，相邻槽相隔 **512 KiB**。这里的槽号 `2 % 8 = 2`，对应偏移 **1 MiB**。

| 执行者 | 源地址 | 目的地址 | 本次字节数 |
| --- | --- | --- | --- |
| GPU 0 的发送内核 | GPU 0 的 `sendbuff + 256 KiB` | GPU 0 的 `ceDevBuff + 1 MiB` | 128 KiB |
| 复制引擎 | GPU 0 的 `ceDevBuff + 1 MiB` | GPU 1 的接收协议区 `recvFifo + 1 MiB` | 128 KiB |
| GPU 1 的接收内核 | GPU 1 的接收协议区基址 `+ 1 MiB` | GPU 1 的 `recvbuff + 0` | 128 KiB |

`256 KiB` 是按目标 rank 定位应用段的偏移，`1 MiB` 是按连接的步号定位协议槽的偏移。两套偏移各自计算。例中的槽跨度虽为 512 KiB，`connFifo[buffSlot].size` 只记录有效的 128 KiB。表里三行跟踪的是**同一份 128 KiB**，不是把 128 KiB 分给 SM 和复制引擎各搬一部分。中间这行的 `cudaMemcpyAsync()` 取 `size = 128 * 1024`，让复制引擎把这 128 KiB **完整搬过 NVLink 一次**。前后两行都在各自的本卡显存内完成，使用已启动的 NCCL GPU 内核，所以整笔发送仍有两端的 SM 开销。 源码能确认内核启动和执行逻辑，实际占用率还取决于通道、并发工作和 GPU 调度。 [应用段偏移](../../src/enqueue.cc#L2583-L2589) · [默认缓冲区与点对点分块](../../src/init.cc#L699-L721) · [槽数量](../../src/include/device.h#L23-L24) · [槽跨度与有效字节数](../../src/transport/p2p.cc#L762-L782)

<a id="p2p-ce-why-staging"></a>

### 3.5 方式 2 卸载了什么，为什么经过中转槽

**方式 2 的发送代理按连接的协议槽推进。** 建连时接收方把自己的**协议缓冲区**映射给发送方，代理保存的是 `recvFifo`。这时它有两个可以长期复用的设备地址 `ceDevBuff`、`recvFifo`。以后每次调用，应用的 `sendbuff`、`recvbuff` 可以变化，新地址由各自 rank 的 `ncclDevWorkP2p` 交给 GPU 内核。跨卡代理在这个分支用的是**连接基址 + 槽偏移**和 `connFifo[buffSlot].size`。替换其中一个指针不能把现有分支变成直接复制，因为接收内核仍在等对应协议槽就绪，然后从槽读数据并归还 `head`。 [代理结构体中的固定地址](../../src/transport/p2p.cc#L51-L67) · [连接交换接收协议地址](../../src/transport/p2p.cc#L485-L512) · [每次调用的应用地址](../../src/enqueue.cc#L916-L935) · [代理只按槽搬运](../../src/transport/p2p.cc#L773-L792) · [接收线程等待与选槽](../../src/device/prims_simple.h#L109-L163)

| 直接写到对端应用区需要什么 | 方式 1 怎样做到 | 方式 2 当前怎样处理 |
| --- | --- | --- |
| **发送端 CUDA 流可访问的对端应用地址** | 每个 rank 的应用缓冲区已注册为对称窗口。`ncclCeAlltoAll()` 用窗口内偏移和目标 rank 调用 `ncclDevrGetLsaRankPtr()`，得到这个直接写入地址。 | 发送代理拿到的是对端协议缓冲区的映射地址。接收 rank 的应用指针保存在它自己的设备工作里，供接收内核写入。 |
| **应用数据就绪及结果可读的约定** | 集合函数在参与 rank 的流中用 `ncclMemOpSync()` 安排就绪和完成，后续应用工作按流依赖消费结果。 | 发送内核通过发送侧 `tail` 发布本槽。代理在 CUDA 复制事件成功后发布接收侧 `tail`。接收内核复制完本地数据、归还槽位后完成本次接收工作。 |
| **缓冲区寿命与重复使用** | 每次集合执行都用本次用户指针和已注册窗口构造复制清单。 | 固定协议槽通过 `step % NCCL_STEPS` 反复使用。接收端归还 `head` 后，发送端才可继续复用相应槽，不用在每笔发送前交换应用显存地址。 |

[方式 1 的地址映射](../../src/dev_runtime.cc#L1024-L1044) · [方式 1 的就绪、提交与完成](../../src/ce_coll.cc#L434-L470) · [方式 2 的共享进度指针](../../src/transport/p2p.cc#L504-L512) · [方式 2 的接收连接](../../src/transport/p2p.cc#L529-L557)

**相对方式 3，方式 2 的好处是把发送 SM 发起的跨卡显存写交给复制引擎。** 发送线程只写本卡，CPU 代理用自己的 CUDA 流搬就绪的槽。源码允许多个已提交的槽在途，只要还有未提交步骤且 `sub->transmitted < sub->done + NCCL_STEPS`。因此，可以在复制引擎搬前一槽时，由 GPU 内核准备后一槽。代价是发送卡多了写入 `ceDevBuff` 和随后从该区读出的本地数据流量，加上代理提交与事件交接。源码确认了跨卡写的执行者和可流水的条件，实际 SM 占用时间、延迟和吞吐仍需测量。 [同一连接的两种地址配置](../../src/transport/p2p.cc#L485-L520) · [在途槽、提交及完成](../../src/transport/p2p.cc#L762-L798)

**如果这笔传输能像方式 1 那样直接搬应用缓冲区，就可以省掉中转。** 关键是两条路径的执行计划不同。方式 1 在整个集合层统一准备对称窗口地址和流同步，因此可以直接提交应用地址。方式 2 在一条已有的收发连接上推进：代理拿到的是固定协议槽的地址，发送内核按步骤发布槽，接收内核会按照接收进度从协议槽读出数据。要加入点对点的直接复制，需要让代理拿到本次的可访问对端应用地址，同时用新的完成顺序衔接两端用户流和缓冲区寿命。对环形 `AllReduce` 等操作，即使将某一跳替换成直接复制，归约和逐轮转发仍由集合算法执行。 [集合级复制条件](../../src/enqueue.cc#L2573-L2589) · [方式 1 的地址和同步](../../src/ce_coll.cc#L434-L470) · [方式 2 的协议槽和控制指针](../../src/transport/p2p.cc#L504-L512) · [环形归约步骤](../../src/device/all_reduce.h#L49-L73)

这个区别在两机四卡算例中尤其明显。对机内合格的发送，方式 2 可以替换跨 GPU 的一跳；同一次集合调用中的跨机发送仍按网络连接推进。某些已注册的点对点连接也可用 GPU 内核的 `DirectRead`、`DirectWrite` 访问对端应用区，那条设备端分支的搬运者仍是 GPU 内核；但启用 `NCCL_P2P_USE_CUDA_MEMCPY=1` 时，`ncclCommRegister()` 与 `ncclCommGraphRegister()` 会主动跳过注册，且 `p2pSendConnect()`、`p2pRecvConnect()` 不会绑定 `ptrExchange`，因此该直接访问路径与方式 2 互斥。 [两机四卡算例](#mixed-node-p2p-copy-engine) · [点对点注册与地址选择](../../src/enqueue.cc#L872-L888) · [设备直接访问与协议槽分支](../../src/device/prims_simple.h#L141-L158) · [跳过注册与未绑定 `ptrExchange`](../../src/transport/p2p.cc#L506-L546)

### 3.6 怎样核对这笔发送是否提交了复制

连接日志中的 `via P2P/CUMEM/CE`、`via P2P/MNNVL/CE` 或 `via P2P/IPC/CE` 反映发送连接已配置复制模式；即使两张 GPU 位于同一进程（`P2P_SAME_PID`），启用复制后也会关闭 `P2P_DIRECT` 分支并输出带 `/CE` 的日志。要确认某笔数据进入 `cudaMemcpyAsync()`，还需核对该笔发送选用的协议是否为 `NCCL_PROTO_SIMPLE`，或查看 CUDA 运行轨迹。该开关也会使此版本的 `ncclCommRegister()`、`ncclCommGraphRegister()` 跳过用户缓冲区注册，需要把这一点纳入性能对比。 [连接日志与关闭 `P2P_DIRECT`](../../src/transport/p2p.cc#L382-L401) · [用户缓冲区注册](../../src/register/register.cc#L116-L135)

<a id="p2p-sm-vs-ce"></a>

## 4. 方式 3 · 常规 GPU 点对点传输

**先看哪一跳上了 NVLink。方式 3 是 GPU 0 的发送内核直接向 GPU 1 写数据；方式 2 的发送内核只写 GPU 0 本卡，随后由复制引擎把数据写到 GPU 1。** 下面只比较同一笔 rank 0 → rank 1 的机内发送，假设使用 Simple 写连接，GPU 1 最终从接收协议槽把这段数据读进应用 `recvbuff`。

| 用同一槽 128 KiB 数据对照 | 方式 3 · GPU 内核跨卡写 | 方式 2 · 复制引擎跨卡写 |
| --- | --- | --- |
| **发送 GPU 上，内核执行的写操作** | 从 GPU 0 的应用 `sendbuff` 读，**直接写到 GPU 1 的接收协议槽**。这条 GPU 存储指令产生跨卡传输。 | 从 GPU 0 的应用 `sendbuff` 读，**先写到 GPU 0 自己的 `ceDevBuff`**。这条 GPU 存储指令只访问本卡。 |
| **谁实际把 128 KiB 搬过 NVLink** | **GPU 0 的发送内核**。上一步的远端写已经把数据送到了 GPU 1。 | **复制引擎**。CPU 发送代理 `p2pSendProxyProgress()` 在槽就绪后调用 `cudaMemcpyAsync()`，从 GPU 0 的 `ceDevBuff` 读，再写入 GPU 1 的 `recvFifo` 槽。 |
| **GPU 1 怎样取到结果** | 发送内核发布进度后，GPU 1 的接收内核从本卡协议槽读入本卡应用 `recvbuff`。 | 代理在复制事件完成后发布接收进度。GPU 1 的接收内核随后同样从本卡协议槽读入本卡应用 `recvbuff`。 |
| **相比方式 3 新增的步骤** | 发送内核一次读写就把数据送进对端协议槽。 | GPU 0 多向本卡 `ceDevBuff` 写 128 KiB，复制引擎再从该槽读 128 KiB。两条路径跨 NVLink 的有效载荷都是这一槽的 128 KiB。 |

**源码里的开关具体改了什么。** 两条路径都可以从 `ncclLaunchKernel()` 启动收发内核，并用同一套设备端的 `loadSendConn()` 和 `reduceCopy()`。要看区别，追下面同一个字段。 [设备读取连接字段](../../src/device/prims_simple.h#L538-L556) · [设备槽位选择](../../src/device/prims_simple.h#L141-L163) · [GPU 的全局存储指令](../../src/device/common_kernel.h#L154-L176)

- **方式 3，复制开关关闭。** `p2pSendConnect()` 将映射过来的 GPU 1 协议缓冲区地址留在 `send->conn.buffs[NCCL_PROTO_SIMPLE]`。所以 `reduceCopy()` 的目的地址属于 GPU 1，写入由 GPU 0 的工作线程发起。发送内核完成后发布的是对端接收进度。 [目标缓冲区和进度指针](../../src/transport/p2p.cc#L485-L518) · [写完后发布进度](../../src/device/prims_simple.h#L172-L180)
- **方式 2，`NCCL_P2P_USE_CUDA_MEMCPY=1` 且满足发送条件。** `p2pSendConnect()` 先把 GPU 1 的地址交给代理保存为 `recvFifo`，再把同一个 `buffs[NCCL_PROTO_SIMPLE]` 改为本卡 `ceDevBuff`。发送内核只推进发送槽的 `ceRecvMem->tail`，随后 CPU 代理才发起跨卡复制，等事件完成后推进接收侧的 `recvMem.tail`。 [连接换址](../../src/transport/p2p.cc#L504-L512) · [保存代理目的地址](../../src/transport/p2p.cc#L687-L695) · [跨卡复制与完成通知](../../src/transport/p2p.cc#L773-L793)

**本表比较方式 2 和方式 3，两者都有 GPU 收发内核。** 方式 3 由发送内核执行跨卡写；方式 2 由发送内核先填本卡槽，再由复制引擎跨卡，接收侧仍由 GPU 内核把槽里的数据写入应用区。因此 **方式 2 仍占用两端的 SM，卸载的是中间的跨卡搬运**。这里的有效字节数来自软件路径，SM 占用率和耗时需实测。要对照方式 1 的零通信线程块入口，以及方式 2 两个内核各自做什么，见[组提交分支与内核职责](#p2p-ce-sm-scope)。

本例限定为 Simple 写连接且使用协议缓冲区。若开启复制开关但这笔选择 `NCCL_PROTO_LL` 或 `NCCL_PROTO_LL128`，代理会在 `p != NCCL_PROTO_SIMPLE` 处跳过 CUDA 复制；由于 `p2pSendConnect()` 只把 `buffs[NCCL_PROTO_SIMPLE]` 换成本卡 `ceDevBuff`，`buffs[NCCL_PROTO_LL]` 与 `buffs[NCCL_PROTO_LL128]` 仍指向对端显存（并通过内联标记与共享 `sendMem.head` 同步），GPU 内核会继续直接经对端协议缓冲区搬运。若选择直接访问已注册的用户缓冲区，实际地址以对应的直接访问分支为准。 [协议判断](../../src/transport/p2p.cc#L762-L772) · [仅替换 Simple 槽地址](../../src/transport/p2p.cc#L494-L512) · [直接访问分支](../../src/device/prims_simple.h#L141-L163)

<a id="p2p-net-rdma-selection"></a>

## 5. 跨机网络分支 · 网卡 RDMA

这个分支继续[两机四卡算例](#mixed-node-p2p-copy-engine)中 rank 0 到 rank 2 的发送。连接类型是 `netTransport`，在图 7 的橙色框里。

在 `netTransport` 的发送端，`src/transport/net.cc` 的 `sendProxyProgress()` 调用 `ncclNet->isend()`。本例使用内置 InfiniBand 或 RoCE 后端，函数表把它绑定为 `ncclIbIsend()`。请求配齐后，`ncclIbMultiSend()` 构造 RDMA 写并调用 `wrap_ibv_post_send()` 提交给网卡。 `netTransport` 是网络传输层入口，实际使用 RDMA 取决于选中的网络后端。 [网络回调](../../src/transport/net.cc#L1313-L1323) · [后端函数表](../../src/transport/net_ib.cc#L2664-L2676) · [组齐请求](../../src/transport/net_ib.cc#L2257-L2271) · [构造和提交 RDMA 写](../../src/transport/net_ib.cc#L2064-L2175)

## 6. 版本对照和源码核查

### 6.1 版本对照

复制引擎（Copy Engine）是 GPU 上执行内存搬运的硬件。流式多处理器（Streaming Multiprocessor）执行 GPU 内核中的加载、存储和归约指令。NVLink 是这些机内数据经过的互连，可以承载复制引擎的传输，也可以承载 GPU 内核发起的访存。

| 正在阅读的源码 | 区别 |
| --- | --- |
| NCCL 2.12.12 | 以多 rank 的环形 `AllReduce` 为例，GPU 内核中的 `recvReduceSend()`、`directRecvReduceCopySend()` 等原语读数据、做归约、写数据。该版的 `p2pTransport` 发送表也没有复制代理回调。旧代码在单 rank 的特殊分支同样可能调用 `cudaMemcpyAsync()`，所以判断路径时要看调用者和数据地址。 |
| NCCL 2.23.4（`v2.23.4-1`） | 已有方式 2。默认关闭的 `NCCL_P2P_USE_CUDA_MEMCPY` 启用后，`p2pSendConnect()` 把发送内核的目的地址换成 `ceDevBuff`。CPU 代理只在 Simple 协议下从 `ceDevBuff` 向 `recvFifo` 提交设备到设备复制，等事件完成后推进接收侧 `tail`。 |
| NCCL 2.27.7（`v2.27.7-1`） | 保留这套连接级复制。与 2.23.4、2.28.9 对照，`p2pSendConnect()`、`initCeOperation()` 和 `p2pSendProxyProgress()` 的函数体逐行一致。 |
| NCCL 2.28.9 | 同时保留连接级实现，并提供 2.28 系列引入的零线程块集合通信实现。后者用对称窗口取得远端用户缓冲区地址，并走 `src/ce_coll.cc`。 |
| NCCL 2.32.7（`v2.32.7-1`） | **方式 2 的数据路径沿用 2.28.9。** 连接级开关默认仍是 `0`，Simple 协议下由 CPU 代理提交设备到设备复制。集合层还支持跨网络的分层零线程块 `AlltoAll` 和 `AllGather`，由机内复制引擎和机间远程内存访问代理配合。 |

[2.12.12 环形归约原语](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/1eb87331326a08d75532f77d7e1c1cd33ab9b885/src/collectives/device/all_reduce.h#L290-L325) · [2.12.12 点对点传输表](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/1eb87331326a08d75532f77d7e1c1cd33ab9b885/src/transport/p2p.cc#L1017-L1022) · [2.12.12 单 rank 分支](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/1eb87331326a08d75532f77d7e1c1cd33ab9b885/src/enqueue.cc#L1914-L1921) · [2.23.4 发送连接配置](https://github.com/NVIDIA/nccl/blob/v2.23.4-1/src/transport/p2p.cc#L488-L524) · [2.23.4 代理进度](https://github.com/NVIDIA/nccl/blob/v2.23.4-1/src/transport/p2p.cc#L753-L808) · [2.27.7 传输开关](https://github.com/NVIDIA/nccl/blob/v2.27.7-1/src/transport/p2p.cc#L114-L117) · [2.27.7 安装代理](https://github.com/NVIDIA/nccl/blob/v2.27.7-1/src/transport/p2p.cc#L1209-L1220) · [2.28.9 官方零线程块条件](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#zero-cta-optimization)

比较范围是点对点复制的核心流程。2.23.4 到 2.28.9 的周边实现有变化，例如拓扑检查参数，以及接收端导入共享内存时传给 `ncclShmImportShareableBuffer()` 的参数。2.28 新增的方式 1 是整次集合的零线程块复制，与 2.23.4 已有的逐连接复制分别从不同的代码入口提交。 [2.23.4 接收端映射](https://github.com/NVIDIA/nccl/blob/v2.23.4-1/src/transport/p2p.cc#L528-L550) · [2.28.9 接收端映射](../../src/transport/p2p.cc#L525-L547)

#### 2.28.9 → 2.32.7 · 方式 2 的收发路径

**`NCCL_P2P_USE_CUDA_MEMCPY=1` 仍启用方式 2。** `initCeOperation()` 安装 `p2pSendProxyConnect()` 和 `p2pSendProxyProgress()`。连接先要选中 GPU 点对点传输，启用复制时发送端建连会选写模式，并排除需要中间 GPU 的点对点路径。`p2pSendConnect()` 先把对端 Simple 缓冲区地址交给代理作为 `recvFifo`，再把发送内核使用的 Simple 缓冲区地址改成发送卡本地 `ceDevBuff`。 [开关默认值与拓扑分支](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L122-L154) · [发送写模式](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L402-L428) · [地址改写](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L573-L590) · [安装回调](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L1512-L1522)

1. 发送 GPU 内核把应用 `sendbuff` 的数据写进本卡 `ceDevBuff`，并发布协议槽就绪。
2. **CPU 代理的 `p2pSendProxyProgress()` 调用 `cudaMemcpyAsync(..., cudaMemcpyDeviceToDevice, ...)`**，把 `ceDevBuff` 的这一槽复制到对端 `recvFifo` 中。只有 `NCCL_PROTO_SIMPLE` 执行这次复制。代理等槽对应的事件完成后推进接收侧 `tail`。
3. 接收 GPU 内核根据 `tail` 读取本卡 `recvFifo`，再写应用 `recvbuff`。两端 GPU 内核仍占用流式多处理器，复制引擎负责步骤 2。 [2.28.9 代理进度](../../src/transport/p2p.cc#L750-L798) · [2.32.7 代理进度](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L855-L911) · [2.32.7 点对点收发内核](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/device/sendrecv.h#L16-L49)

源码中可见两处配套变化。`ceDevBuff` 的申请和释放传入 `proxyState->memManager`。查询槽事件时，`cudaEventQuery()` 的返回码经 `CUDACLEARERROR()` 清理 CUDA 运行时错误状态后原样返回，代理依旧只在查询返回 `cudaSuccess` 时推进 `tail`。 [2.28.9 分配](../../src/transport/p2p.cc#L632-L641) · [2.32.7 分配](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L699-L715) · [2.32.7 释放](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/transport/p2p.cc#L800-L810) · [错误清理定义](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/include/checks.h#L45-L54)

#### 2.32.7 · 两台机器的 `AlltoAll` 怎样分配机内与机间数据

上一节的两机例子假设两台机器各有独立的 NVLink 域。**在分层 `AlltoAll` 中，发给同机 GPU 的数据由 GPU 复制引擎搬运；发给另一台机器 GPU 的数据由 CPU 远程内存访问代理提交给网络后端。选中适用的 InfiniBand 或 RoCE 后端时，跨机数据由网卡执行远程直接内存访问（RDMA）。** `ncclRmaProxyIssuePutSignal()` 调用后端的 `iputSignal()` 提交带信号的远程写。此处的零线程块表示该集合的数据搬运可以不启动 GPU 通信内核。 [代理提交远程写](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/rma/rma_proxy_progress.cc#L20-L34) · [内置远程内存访问插件](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/plugin/rma.cc#L225-L234)

**跨主机 NVLink 是另一种拓扑。** 如果同一个通信器的所有 GPU 都属于一个可跨主机直接寻址的 NVLink 域，NCCL 可以把这些 rank 放进同一个可直接寻址团队。满足集合级复制条件时，`ncclLaunchCeColl()` 选择 `ncclCeAlltoAll()`，后者通过 `ncclDevrGetLsaRankPtr()` 取得对端窗口地址，并用 `ncclCeLaunchBatchOps()` 提交设备复制。此时跨主机 GPU 之间的有效载荷可由复制引擎经 NVLink 搬运。以 16 台机器 × 8 卡为例，若每台机器各有自己的 NVLink 域，机器之间靠 InfiniBand 或 RoCE，即使集群把这 128 张卡称为一个超节点，跨机数据仍走网络。 [可直接寻址团队计算](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/dev_runtime.cc#L179-L205) · [集合复制分派](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L2548-L2574) · [生成跨 rank 复制清单](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L735-L763)

2.30 系列已加入分层零线程块集合实现。2.32.7 中，若本次调用的有效线程块策略含 `NCCL_CTA_POLICY_ZERO`，且 `ncclHierCeAvailable()` 通过，任务由 `ceCollTaskAppend()` 入队，执行时走 `ncclLaunchCeColl()` → `ncclHierCeAlltoAll()`。分层实现支持 `AlltoAll` 和 `AllGather`。选择依据包括 CUDA 驱动版本检查结果至少为 12.5、收发缓冲区均注册对称窗口且窗口无主机内存段、同机所有 rank 都能通过本地可直接寻址团队访问、机间远程内存访问代理可用。`AlltoAll` 还要求 `comm->rmaBaseStride == 1`，即能寻址所有 rank。 [入队条件](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/enqueue/enqueue.cc#L3485-L3509) · [驱动条件](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L175-L190) · [分层准入](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L888-L942) · [执行分派](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L2542-L2564)

| 以 rank 0 为发送方 | 2.32.7 分层 `AlltoAll` 的源码路径 |
| --- | --- |
| 给同机 rank 1 的数据 | `ncclHierCeAlltoAll()` 用 `ncclDevrGetLsaRankPtr()` 取得 rank 1 的应用 `recvbuff` 中对应槽的地址，再调用 `ncclCeLaunchBatchOps()` 提交从 rank 0 应用 `sendbuff` 到该地址的设备复制。 [机内复制](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L2397-L2420) |
| 给另一台机器的 rank 2 的数据 | `ncclHierCeAlltoAll()` 从两个对称窗口计算源、目的偏移，由 `ncclRmaProxyPutBuildOp()` 生成远程写任务，机间代理经网络推进传输。 [跨机远程写](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L2355-L2395) |

同一次集合中，两类目标由 `ncclHierCeAlltoAll()` 分开生成任务。机内复制走集合级复制清单，机间远程写走网络代理，整次操作通过用户流上的内存等待与同步交接。第 3 节的方式 2 则仍由常规收发内核和 `p2pSendProxyProgress()` 共同完成。 [分层执行顺序](https://github.com/NVIDIA/nccl/blob/v2.32.7-1/src/ce_coll.cc#L2223-L2233) · [官方零线程块条件](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2327/user-guide/docs/usage/bufferreg.html#zero-cta-optimization)

### 6.2 源码核查结果

**图 7 · 核查范围。** 下表的主机侧 CUDA 调用验证针对方式 1。第 3～5 节的方式 2、方式 3 和网络 RDMA 分支是基于连接选择、回调和地址来源的源码分析。

| 核查项 | 验证方法与结论 |
| --- | --- |
| 分支源码基线 | 与 `dbc86fd06e8b` 对比，本分析分支的差异位于文档和图示。通信实现以该提交源文件为准。 |
| `AlltoAll` 算例与 CUDA 接口选择 | 提取 `ncclCeAlltoAll()`、`ncclCeLaunchBatchOps()`、`ncclDevrGetLsaRankPtr()` 等函数体，使用主机侧替身记录 CUDA 调用参数与同步提交。构建宏分别取 `12060`、`12080`、`13000`。对照了图捕获、驱动版本回退与批量接口条件，确认源 `+24 B`、目标窗口 `+4104 B`、长度 `8 B`，以及就绪同步、复制、完成同步的提交次序。 |
| 其他边界 | 补明窗口资格检查覆盖的范围、`Gather` 与 `Scatter` 对参数的实际使用，以及上述原地 `Scatter` 偏移差异。 |

主机侧对照只验证源码生成的地址、分支和调用顺序。CUDA 实际传输、复制引擎硬件编号、开始时间和性能属于实机验证。
