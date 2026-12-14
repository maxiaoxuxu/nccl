# NCCL 2.28.9 复制引擎集合通信源码分析

本文对应 `v2.28.9-1`，源码基线为 [`dbc86fd06e8b`](https://github.com/maxiaoxuxu/nccl/commit/dbc86fd06e8b0c4517b95d8958a09ccacf9520c9)。分析覆盖从公开集合通信接口到 CUDA 复制提交的完整链路，示例数值从源码推导。

## 1. 复制引擎负责什么

在这条路径上，**NCCL 的主机代码决定数据放到哪里，GPU 复制引擎负责把数据搬过去**。以 `ncclAlltoAll()` 为例，源 rank 先算出本地发送段和目标 rank 的接收槽，再通过 CUDA 提交一次设备到设备的复制。

| 概念 | 含义和作用 |
| --- | --- |
| 复制引擎（Copy Engine，源码简称 `CE`） | GPU 上执行数据复制的硬件。主机把复制操作提交到 CUDA stream。 |
| 零线程块策略（`NCCL_CTA_POLICY_ZERO`） | CTA 指 CUDA 线程块。走该复制路径时，NCCL 通过 CUDA 复制接口搬运数据，省去为这笔通信启动 NCCL 搬运内核。计算内核可以继续使用流式多处理器，通信和计算仍可能共享显存与互连带宽。 |
| 通信器、rank 和根 rank | `comm` 是这次通信的参与者集合。`comm->rank` 是本参与者的编号，`comm->nRanks` 是组内总数。`Gather` 和 `Scatter` 还用 `rootRank` 指定汇总方或分发方。 |
| 对称内存窗口 | 各 rank 在通信器内注册相应的 GPU 内存。实际通信时，给各 rank 的对应指针要位于各自窗口的相同字节偏移。这样可以拿已知的本地偏移去计算对端地址。 |
| 可直接读写的 rank 组（Load/Store Accessible team，源码简称 `LSA team`） | 组内 rank 的显存可通过 CUDA 对等访问映射。`ncclTeamLsa()` 给出组大小和本 rank 的组内编号。当复制路径通过 `comm->nNodes == 1` 的检查时，这个组覆盖整个通信器。 |

例如，rank 1 的接收窗口从地址 `A` 开始，rank 3 的对应窗口从地址 `B` 开始。应用可以分别传 `A + 4096` 和 `B + 4096` 作为接收地址。NCCL 用相同的 `4096` 字节偏移，在 rank 1 所见的对端映射里找到 rank 3 的对应位置。

参考 [NCCL 2.28.9 对称窗口与零线程块说明](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#zero-cta-optimization)、[对等访问与设备通信术语](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/deviceapi.html)、[`ncclDevrInitOnce()`](../../src/dev_runtime.cc#L57-L80) 和 [`ncclTeamLsa()`](../../src/nccl_device/core.cc#L20-L31)。

## 2. 结构体和变量怎样串起来

| 对象或成员 | 从哪里赋值 | 下一步给谁用 |
| --- | --- | --- |
| `ncclInfo` | `ncclAlltoAll()` 等公开入口填入 `coll`、`sendbuff`、`recvbuff`、`count`、`datatype`、`root`、`comm`、`stream`。 | `ncclEnqueueCheck()` 检查参数，`taskAppend()` 用它决定通信路径。 |
| `ncclDevrWindow` | `symWindowCreate()` 记录注册起始地址 `userPtr`、长度 `size`、注册标志 `winFlags`，并把分配区域的偏移与窗口在该分配内的偏移相加，得到 `bigOffset`。 | `ncclDevrFindWindow()` 根据用户指针找到窗口，`ncclDevrGetLsaRankPtr()` 用窗口偏移和目标 rank 计算远端地址。 |
| `ncclDevrState` 的 `lsaFlatBase`、`bigSize` | `symMemoryMapLsaTeam()` 保留一整段 GPU 虚拟地址空间，起点存入 `lsaFlatBase`。`ncclDevrInitOnce()` 设置每个 rank 的区域步长 `bigSize`。 | 某个 rank 的虚拟区域从 `lsaFlatBase + lsaRank * bigSize` 开始。补上窗口偏移和窗口内偏移，得到目标指针。 |
| `ncclCeInitTask` | `ceCollTaskAppend()` 首次发现同步资源尚未分配时，把包含 `comm` 的任务放入 `ceInitTaskQueue`。 | `ncclCommGroupRegisterSymmetric()` 取出该任务并调用 `ncclCeInit()`。 |
| `ncclTaskColl` 和 `collCeTaskQueue` | `ceCollTaskAppend()` 将 `ncclInfo` 的主要字段及窗口查找得到的 `sendWin`、`recvWin` 写入任务。 | `ncclLaunchPrepare()` 从队列逐项取出。每项生成一个 `ncclKernelPlan`，设置 `isCeColl = true`。 |
| `ncclKernelPlan::ceCollArgs` | `ncclLaunchPrepare()` 填入 `func`、`rootRank`、`nElts`、`eltSize`、`sendBuff`、`recvBuff`、`sendWin`、`recvWin`。 | `ncclLaunchCeColl()` 按 `func` 分派。具体实现用 `nElts * eltSize` 计算字节数，用 `recvWin` 计算远端目标地址。`sendWin` 参与入口的窗口资格检查，并保留在计划参数里。 |
| `ncclComm::ceColl` | `ncclCeInit()` 设置 `ceSyncWin`、两组同步数组的偏移和指针、初始轮次与批次参数。 | `ncclMemOpSync()` 读取同步窗口和状态。`ncclCeFinalize()` 销毁同步资源。 |
| `ncclCeBatchOpsParams` | 各操作实现填入 `srcs[]`、`dsts[]`、`sizes[]`，每追加一笔就增加 `numOps`。 | `ncclCeLaunchBatchOps()` 提交实际的 `numOps` 笔复制。编译使用 CUDA 12.8 及以上时，结构体还含有批量接口用的 `attrs`、`attrIdxs`、`numAttrs`。 |

`AllGather` 在 `ceCollTaskAppend()` 会先把 `count` 乘上原始元素大小，再把 `datatype` 改成 `ncclInt8`。这一步将任务的计数口径改成字节，因此后续 `nElts * eltSize` 仍是原始的每 rank 数据字节数。

源码入口见 [公开接口](../../src/collectives.cc#L80-L104)、[通信器任务与计划](../../src/include/comm.h#L191-L271)、[复制引擎结构体](../../src/include/ce_coll.h#L14-L56)、[窗口创建](../../src/dev_runtime.cc#L463-L498)、[任务入队](../../src/enqueue.cc#L2497-L2542) 和 [计划生成](../../src/enqueue.cc#L1417-L1454)。

## 3. 什么时候会走复制引擎

`taskAppend()` 在构造常规集合通信计划前检查以下条件。

| 条件 | 2.28.9 的具体判断 |
| --- | --- |
| 参与规模 | `count > 0`，`comm->nRanks > 1`。空操作提前返回，单 rank 经过 `ncclLaunchOneRank()`。 |
| 操作类型 | `ncclCeImplemented()` 放行 `AllGather`、`AlltoAll`、`Gather`、`Scatter`。例如 `AllReduce` 需要归约运算，此处没有相应的复制引擎实现。 |
| CUDA 驱动 | `driverVersion >= 12050`，表示驱动报告 CUDA 12.5 或更高版本。批量复制接口另有 CUDA 12.8 的条件，见第 5 节。 |
| 对称窗口能力 | `comm->symmetricSupport` 为真。初始化表达式为 `comm->isAllCudaP2p && ncclParamWinEnable() && ncclCuMemEnable()`，对应本拓扑组所有 rank 对的 CUDA 对等访问、启用窗口和启用虚拟内存功能。 |
| 拓扑范围 | `comm->nNodes == 1`。这是 NCCL 根据拓扑分组计算的值。使用多节点 NVLink 时，同一个互连组的物理服务器拓扑会融合，被 NCCL 算成一个域时可满足该条件。跨多个域的通信器无法通过这一检查。 |
| 两个缓冲区 | `sendWin` 与 `recvWin` 均可按本次调用的指针查到，且两个窗口都带 `NCCL_WIN_COLL_SYMMETRIC`。可通过 `ncclMemAlloc()` 分配、`ncclCommWindowRegister()` 注册，待窗口注册完成后发起集合通信。 |
| 通信器策略 | `comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO`。通过 `ncclCommInitRankConfig()` 设置 `config.CTAPolicy`，或设置 `NCCL_CTA_POLICY=2`。初始化会用已设置的环境变量覆盖配置值。 |

`Gather` 的非根 rank 在公共接口上可以不使用 `recvbuff`，`Scatter` 的非根 rank 可以不使用 `sendbuff`。复制引擎入口仍在每个 rank 上查找两侧窗口。若非根 rank 传入空指针，就无法通过该 rank 的窗口检查。打算走复制引擎时，各 rank 应使用一致的策略和对称窗口布局。

未进入复制引擎路径时，`AlltoAll`、`Gather`、`Scatter` 由 `p2pTaskAppend()` 展开成点对点收发任务。`AllGather` 进入 `collTaskAppend()`，由常规集合通信调度继续处理。

源码见 [选择与回退](../../src/enqueue.cc#L2545-L2613)、[版本与类型判断](../../src/ce_coll.cc#L82-L99)、[对称窗口能力赋值](../../src/init.cc#L1376-L1380)、[拓扑分组](../../src/init.cc#L1093-L1110)、[多节点 NVLink 拓扑融合](../../src/graph/topo.cc#L1492-L1529)、[环境变量覆盖](../../src/init.cc#L1745-L1750) 和 [公共接口的缓冲区约定](../../src/nccl.h.in#L452-L492)。

## 4. 从接口到提交的函数链

```mermaid
flowchart TD
    A["ncclAlltoAll → ncclEnqueueCheck"] --> B{"taskAppend 检查通过？"}
    B -->|否| C["创建常规通信任务"]
    B -->|是| D["ceCollTaskAppend 加入 collCeTaskQueue"]
    D --> E{"需要首次初始化？"}
    E -->|是| F["登记 ceInitTaskQueue 任务"]
    F --> G["组提交时调用 ncclCeInit"]
    E -->|否| H["ncclLaunchPrepare 生成计划"]
    G --> H
    H --> I["doLaunches 调用 ncclLaunchCeColl"]
    I --> J["ncclCeAlltoAll 构造复制清单"]
    J --> K["同步就绪 → 提交复制 → 同步完成"]
```

1. **注册应用缓冲区。** `ncclCommWindowRegister()` 把用户注册请求放进对称注册队列。`ncclDevrWindowRegisterInGroup()` 获取 CUDA 分配句柄，`symMemoryMapLsaTeam()` 交换各 rank 的句柄，并通过 `cuMemMap()` 和 `cuMemSetAccess()` 将这些显存映射进每个 rank 可访问的地址空间。之后，同一个窗口在不同 rank 的区域内可以按相同的 `bigOffset` 寻址。 [窗口注册](../../src/dev_runtime.cc#L578-L631) · [对端映射](../../src/dev_runtime.cc#L147-L197)
2. **登记复制任务和首次初始化任务。** `ncclEnqueueCheck()` 校验调用参数，`taskAppend()` 选择路径。首次走复制路径时，`ceCollTaskAppend()` 将初始化任务登记到 `ceInitTaskQueue`，将通信任务登记到 `collCeTaskQueue`。`groupLaunch()` 先运行 `ncclCommGroupRegisterSymmetric()`，后者调用 `ncclCeInit()`。没有外层显式分组时，公开接口内部的 `ncclGroupEndInternal()` 触发组提交。 [入队入口](../../src/enqueue.cc#L2497-L2542) · [组提交触发点](../../src/enqueue.cc#L2620-L2658) · [初始化任务消费](../../src/group.cc#L223-L251) · [组提交顺序](../../src/group.cc#L539-L605)
3. **为同步通知分配内存。** `ncclCeInit()` 按 `2 * alignUp(comm->nRanks * sizeof(uint32_t), 16)` 请求显存并注册 `ceSyncWin`。`baseUCSymReadyOffset = 0`，`baseUCSymComplOffset` 是按 16 字节向上对齐后的第一组大小。四个 rank 时每组占 16 字节，请求总大小为 32 字节。每组的第 `r` 项接收来自 rank `r` 的同步通知。 [同步窗口初始化](../../src/ce_coll.cc#L23-L48)
4. **生成计划并选择提交函数。** `doLaunches()` 先调用 `ncclLaunchPrepare()`，把队列中每项复制任务变成一个 `isCeColl` 计划。`uploadWork()` 对该计划提前返回。随后 `doLaunches()` 调用 `ncclLaunchCeColl()`，后者按操作种类分派，并用 `comm->planner.streams->stream` 提交同步与复制操作。 [计划生成](../../src/enqueue.cc#L1417-L1503) · [工作描述上传](../../src/enqueue.cc#L1151-L1155) · [提交函数选择](../../src/group.cc#L259-L319) · [操作分派](../../src/ce_coll.cc#L589-L609)
5. **回收资源。** 每次操作提交后，具体集合通信函数调用 `ncclCeFreeBatchOpsParams()` 释放主机侧复制清单。通信器释放时，`commFree()` 调用 `ncclCeFinalize()`，注销和释放通信器持有的同步窗口。 [复制清单回收](../../src/ce_coll.cc#L264-L272) · [通信器释放](../../src/init.cc#L237-L248) · [同步窗口释放](../../src/ce_coll.cc#L56-L79)

## 5. 跟着 `AlltoAll` 算一次远端地址

假设有 4 张卡，每个 rank 给每个目标发送 `count = 1024` 个 `ncclBfloat16` 元素。`chunkBytes = nElts * eltSize = 1024 × 2 = 2048` 字节。下面只看 rank 1 发给 rank 3 的一笔复制，并设 `recvBuff` 指向接收窗口起始地址。

| 源码逻辑 | 算出的值及含义 |
| --- | --- |
| `dstRank = (comm->rank + r) % comm->nRanks` | rank 1 依次处理 `1`、`2`、`3`、`0`。本笔的 `dstRank` 为 `3`。 |
| `srcPtr = mySendBuff + dstRank * chunkBytes` | 从 rank 1 的发送缓冲区偏移 `6144` 字节处取数。发送缓冲区按**目标 rank** 排列。 |
| `dstPtr = myRecvBuff + comm->rank * chunkBytes` | 在本地接收窗口里定位偏移 `2048` 字节的槽。接收缓冲区按**来源 rank** 排列，因此发给哪个目标都使用来源 rank 1 的槽位编号。 |
| `offset = dstPtr - recvWin->userPtr` | 本例为 `2048`。若 `recvBuff` 自身已位于窗口中段，这里也计入它到窗口起始地址的距离。 |
| `ncclDevrGetLsaRankPtr(..., offset, dstRank, &peerRecvBuff)` | 计算 `lsaFlatBase + dstRank * bigSize + recvWin->bigOffset + offset`，指向 rank 3 的接收槽 `[1]`。 |
| `srcs[numOps]`、`dsts[numOps]`、`sizes[numOps]` | 依次存入 `srcPtr`、`peerRecvBuff`、`2048`，再增加 `numOps`。 |

所以每个 rank 实际提交 4 笔复制，包括 1 笔本地复制和 3 笔远端复制。`ncclCeAlltoAll()` 分配清单时预留 `nRanks * nRanks` 项，循环仍只追加本 rank 的 `nRanks` 项。这里的 `chunkBytes` 代表一对源和目标之间的数据段长度。

源码见 [`ncclCeAlltoAll()`](../../src/ce_coll.cc#L424-L474) 和 [远端指针公式](../../src/dev_runtime.cc#L1024-L1044)。

### 5.1 数据复制前后怎样同步

四种实现都在实际复制前后调用 `ncclMemOpSync()`。复制前要等所有 rank 的 stream 到达就绪点，复制后要等所有 rank 的相关写入结束，再允许后续 stream 操作消费接收缓冲区。

```mermaid
sequenceDiagram
    participant R1 as rank 1 的通信 stream
    participant R3 as rank 3 的通信 stream
    R1->>R3: 写入 rank 3 就绪槽中的第 1 项
    R3->>R1: 写入 rank 1 就绪槽中的第 3 项
    Note over R1,R3: 各 rank 在本地等待所有其他 rank 就绪
    R1->>R3: 将发送段 3 写到接收槽 1
    R3->>R1: 将发送段 1 写到接收槽 3
    R1->>R3: 写入 rank 3 完成槽中的第 1 项
    R3->>R1: 写入 rank 1 完成槽中的第 3 项
    Note over R1,R3: 等待所有其他 rank 完成后继续执行
```

图以两张卡说明四卡示例中的两方交互，假设 `useCompletePtr` 起始为 `false` 且中间没有额外同步。`ncclMemOpSync()` 每调用一次都会切换通知数组，所以插入中间同步后，同步槽仍按调用轮次交替使用。

- **单播通知。** `comm->nvlsSupport` 为假时，`ncclPrepUCSync()` 逐个计算其他 rank 的通知槽地址，生成 32 位写操作，再生成等待本地槽的操作。等待条件是槽里的值等于本轮标记。
- **多播通知。** `comm->nvlsSupport` 为真时，`ncclPrepMCSync()` 获取多播映射，调用 `cudaMemcpyAsync()` 向该地址写入本 rank 的标记，再构造本地等待。多播在这里用于发同步通知，`AlltoAll` 的数据仍按 `dstRank` 逐个计算接收地址。
- **轮次和 CUDA 图。** 普通执行用递增的 `ceSeqNum` 作为标记。图捕获使用固定标记 `1`，并在等待之后在当前数组追加清零操作，使后续重放可以再次等待该标记。两条分支都用 `cuStreamBatchMemOp()` 提交整理好的流内存操作。

源码见 [单播、多播与批量流内存操作](../../src/ce_coll.cc#L101-L235)。另见 [CUDA 流内存操作说明](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-driver-api/group__CUDA__MEMOP.html)。

### 5.2 CUDA 怎样提交复制清单

| 执行条件 | `ncclCeLaunchBatchOps()` 的提交方式 |
| --- | --- |
| 正在进行 CUDA 图捕获 | 对每一项调用设备到设备的 `cudaMemcpyAsync()`。 |
| 未捕获，编译使用的 CUDA Runtime 与运行时驱动都达到 CUDA 12.8 | 调用 `cudaMemcpyBatchAsync()`，提交整份清单或按间隔分批提交。批量属性包括 `cudaMemcpySrcAccessOrderStream` 和 `cudaMemcpyFlagPreferOverlapWithCompute`。 |
| 未捕获，批量接口的版本条件未达到 | 对每一项调用设备到设备的 `cudaMemcpyAsync()`。 |

`AllGather` 和 `AlltoAll` 会判断是否加中间同步。必须同时满足 `numOps > 8` 和 `chunkBytes * numOps >= 512 MiB`，之后每 8 笔且还有剩余复制时插入一次 `ncclMemOpSync()`。这里的 `8` 是本 rank 的复制笔数，`512 MiB` 是本 rank 复制清单的总字节数。四卡示例中 `numOps = 4`，因此只有开始和结束的同步。

源码见 [批量策略常数](../../src/ce_coll.cc#L14-L21)、[CUDA 复制接口选择](../../src/ce_coll.cc#L274-L364)、[`AllGather` 阈值判断](../../src/ce_coll.cc#L397-L415) 和 [`AlltoAll` 阈值判断](../../src/ce_coll.cc#L461-L470)。

## 6. 四种集合通信怎样生成复制清单

下表按发送和接收缓冲区分开的调用说明。

| 操作 | 谁发起复制 | 每笔搬运对应的数据位置 |
| --- | --- | --- |
| `AllGather` | 每个 rank。 | 每个 rank 向所有接收者传自己的同一段数据，接收端用来源 rank 编号选择槽位。见 [`ncclCeAllGather()`](../../src/ce_coll.cc#L373-L419)。 |
| `AlltoAll` | 每个 rank。 | 按目标 rank 选择发送段，按来源 rank 选择目标接收槽。见 [`ncclCeAlltoAll()`](../../src/ce_coll.cc#L424-L474)。 |
| `Scatter` | `rootRank`，其他 rank 参与同步。 | `rootRank` 按目标 rank 选择不同发送段，写入各 rank 的接收缓冲区。见 [`ncclCeScatter()`](../../src/ce_coll.cc#L479-L534)。 |
| `Gather` | 每个 rank。 | 每个 rank 将自己的数据写入 `rootRank` 的接收缓冲区，目标槽由来源 rank 编号确定。见 [`ncclCeGather()`](../../src/ce_coll.cc#L539-L584)。 |

本文为对指定提交的静态源码分析。GPU 实际执行及性能未做实机测试。
