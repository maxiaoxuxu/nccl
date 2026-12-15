# NCCL 2.28.9 复制引擎集合通信源码分析

本文对应 `v2.28.9-1`，源码基线为 [`dbc86fd06e8b`](https://github.com/maxiaoxuxu/nccl/commit/dbc86fd06e8b0c4517b95d8958a09ccacf9520c9)。分析覆盖从公开集合通信接口到 CUDA 复制提交的完整链路，示例数值从源码推导。

**源码能确认 `ncclCeLaunchBatchOps()` 向 CUDA 提交了哪一笔复制，以及它在 stream 上的顺序。** `cudaMemcpyAsync()` 之后何时开始设备读写，由 CUDA 调度。接收 rank 的后续工作在完成同步之后读取整轮结果。要比较这三个时刻，看[图 4](#figure-stream-sync-and-copy)。

下文把证据分为三层：**NCCL 源码**确认分支、参数和提交顺序；**CUDA 与 NVIDIA 文档**说明流的执行语义及复制引擎路径的设计；**主机侧对照**检查原函数生成的地址和调用记录。具体硬件引擎编号、实际传输开始时间和实测链路属于运行时观测。

## 读图顺序

先看同一张图中**从 `ncclAlltoAll()` 到 `cudaMemcpyAsync()`，再到 rank 3 显存实际写入**的全过程。总图固定走逐笔复制路径，后面的图 1 到图 5 放大总图中的各个阶段。

<a id="figure-api-to-device-copy"></a>

![总图。逐行标出调用方与被调用方、函数返回到谁、复制参数交给谁，以及 rank 1 到 rank 3 的显存写入。](ce-diagrams/00-api-to-device-copy.svg)

**总图算例。** 四卡、每个进程管理一个 rank，用户窗口已完成注册。首次使用复制引擎，阻塞式组提交、没有显式外层组、单用户 stream、没有 CUDA 图捕获。假设 `CUDART_VERSION=12060`、`driverVersion=12080`，便可沿同一条分支读到 `cudaMemcpyAsync()`。整张图只跟踪 rank 1 发给 rank 3 的 `[130, 131]`，共 8 字节。[打开总图原图](ce-diagrams/00-api-to-device-copy.svg)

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

图的画法参考 [2.12.12 分支第 14 章的同一片数据逐层放大图](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/nccl-2.12.12-codex/docs/zh_CN/proxy-data-diagrams/data-slicing-hierarchy.svg)。

## 1. 先看一笔复制涉及的三件事

假设 rank 1 需要把自己显存里的两个 `int32` 整数 `[130, 131]` 发给 rank 3。`AlltoAll` 规定 rank 1 从自己的发送槽 `[3]` 取数据，rank 3 把数据放进自己的接收槽 `[1]`。两个槽里的数字分别表示目标 rank 和来源 rank。后文一直用这笔复制。

| 概念 | 具体是什么意思 |
| --- | --- |
| 对称内存能力 | 通信器有条件建立一套 GPU 显存地址映射，让 rank 1 能算出 rank 3 接收缓冲区的地址。这个能力由 `comm->symmetricSupport` 表示。实际可用的窗口由每个 rank 注册自己的缓冲区后建立。 |
| 复制清单 | 主机上的三组数组。对第 `i` 笔复制，`srcs[i]` 存从哪读，`dsts[i]` 存往哪写，`sizes[i]` 存搬多少字节。这笔数据在显存里，CPU 填清单时只写地址和字节数。 |
| 数据复制 | NCCL 提交设备到设备复制，指定从 rank 1 的发送槽读 8 字节，写到映射后的 rank 3 接收槽。待 CUDA 执行后，写入的是 `[130, 131]` 的原始字节。 |

复制引擎（Copy Engine，源码简称 `CE`）是 GPU 上执行数据搬运的硬件。`NCCL_CTA_POLICY_ZERO` 是零线程块策略，CTA 指 CUDA 线程块。源码中 `doLaunches()` 对 `isCeColl` 计划调用 `ncclLaunchCeColl()`，数据由 CUDA 复制接口提交。NVIDIA 把这条路径描述为利用专用复制引擎卸载通信内核。看到任意一次 `cudaMemcpyAsync()` 调用，只能据其参数判断所提交的复制类型和地址。 [提交分支](../../src/group.cc#L300-L310) · [NVIDIA 对 NCCL 2.28 复制引擎的说明](https://developer.nvidia.com/blog/fusing-communication-and-compute-with-new-device-api-and-copy-engine-collectives-in-nvidia-nccl-2-28/)

### 1.1 对称内存能力和对称窗口

在 `initTransportsRank()` 末尾，通信器保存下面的判断。

```cpp
comm->symmetricSupport = comm->isAllCudaP2p
                      && ncclParamWinEnable()
                      && ncclCuMemEnable();
```

- `isAllCudaP2p` 表示同一拓扑组的 GPU 之间满足源码检查的 CUDA 对等访问条件。对等访问让一张 GPU 可以直接访问映射到自己 CUDA 地址空间里的另一张卡的显存。
- `ncclParamWinEnable()` 检查是否启用 NCCL 窗口功能。`ncclCuMemEnable()` 检查是否启用 CUDA 虚拟内存功能，NCCL 用它把显存分配映射到自己安排的虚拟地址。
- `symmetricSupport` 是通信器能力。应用随后要用 `ncclCommWindowRegister(..., NCCL_WIN_COLL_SYMMETRIC)` 注册各 rank 对应的缓冲区，`taskAppend()` 才能根据实际传入的指针找到 `sendWin` 和 `recvWin`。

**对称的是窗口布局和用来寻址的偏移。** 假设 rank 1 的接收窗口从本地指针 `A` 开始，rank 3 的接收窗口从本地指针 `B` 开始。两者各自调用 `ncclAlltoAll()` 时，接收缓冲区可以分别从 `A + 4096`、`B + 4096` 开始，这里的窗口内偏移都为 4096 字节。各 rank 的本地指针值和显存中的数据可以不同。发送缓冲区按同样的规则维护自己的窗口内偏移。

注册带来两层地址关系。应用使用本地指针 `B` 访问 rank 3 的接收窗口，rank 1 则使用自己地址空间里映射到同一段 rank 3 显存的地址。接收窗口的 `userPtr` 记录本地窗口起点，`bigOffset` 记录该窗口在每个 rank 的虚拟地址区域中的共同位置。可直接读写的 rank 组（Load/Store Accessible team，源码简称 `LSA team`）给这套映射提供组内编号。在复制引擎的 `comm->nNodes == 1` 条件下，该组覆盖通信器的全部 rank。

源码见 [能力赋值](../../src/init.cc#L1376-L1380)、[CUDA 对等访问检查](../../src/transport.cc#L76-L114)、[窗口成员赋值](../../src/dev_runtime.cc#L463-L496) 和 [可直接读写的 rank 组初始化](../../src/dev_runtime.cc#L57-L80)。对应的注册约定见 [NCCL 2.28.9 对称窗口说明](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#window-registration)。

## 2. 结构体和变量怎样串起来

第 1 节的窗口、清单和实际复制，在源码里分别对应三个数据层次。`ncclDevrWindow` 描述已经注册的内存，`ncclTaskColl` 和 `ncclCeCollArgs` 带着这次操作的参数前进，`ncclCeBatchOpsParams` 最后保存 CUDA 所需的每笔地址和长度。下表可以对照总图的每次赋值。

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

**在 NCCL 2.28.9，只有四种集合通信实现了复制引擎路径。四种操作共用 `taskAppend()` 第 2580 行的同一组准入条件。** 判断分两部分：`ncclCeImplemented()` 看操作类型和驱动版本，外层 `if` 再合上通信器与本次缓冲区条件。满足准入后才生成复制引擎任务。

### 3.1 支持和不支持的集合通信

表中的「支持」指源码提供了该操作的复制引擎实现。本次调用能否选中，还要看第 3.2 节列出的条件。

| 集合通信 | 2.28.9 的复制引擎集合路径 | `ncclLaunchCeColl()` 或常规入口 |
| --- | --- | --- |
| `AllGather` 全收集 | 支持 | `ncclCeAllGather()` |
| `AlltoAll` 全互换 | 支持 | `ncclCeAlltoAll()` |
| `Gather` 收集到根 rank | 支持 | `ncclCeGather()` |
| `Scatter` 从根 rank 分发 | 支持 | `ncclCeScatter()` |
| `Broadcast` 广播，含旧入口 `ncclBcast()` | 不支持 | `ncclBcast()` 调用 `ncclBroadcast()`；常规集合入口调用 `collTaskAppend()`。 |
| `AllReduce` 全归约 | 不支持 | 由 `collTaskAppend()` 保留归约操作供后续调度。 |
| `ReduceScatter` 归约分发 | 不支持 | 由 `collTaskAppend()` 保留归约操作供后续调度。 |
| `Reduce` 归约到根 rank | 不支持 | 由 `collTaskAppend()` 保留归约操作供后续调度。 |

`ncclSend()`、`ncclRecv()` 是点对点操作，在 `taskAppend()` 开头直接调用 `p2pTaskAppend()`。表中的常规入口按非空、多 rank、参数校验有效的集合调用说明。 [`ncclCeImplemented()` 支持列表](../../src/ce_coll.cc#L82-L99) · [`ncclLaunchCeColl()` 分派](../../src/ce_coll.cc#L589-L609) · [广播入口](../../src/collectives.cc#L120-L137) · [点对点分支与常规入口](../../src/enqueue.cc#L2548-L2612)

### 3.2 四种操作共用的准入条件

<a id="figure-ce-eligibility"></a>

![图 6。左侧判断支持列表与驱动，右侧判断通信器与窗口，两组汇合后选择复制引擎或常规入队。](ce-diagrams/06-ce-eligibility.svg)

**图 6 · 复制引擎准入判断。** 两组检查是同一个 `if` 的输入，图 2 从该判断继续跟进 `AlltoAll` 的调用流程。选择以后，四种操作按 `args->func` 分派，各自构造复制清单。 [打开图 6 原图](ce-diagrams/06-ce-eligibility.svg)

第 2 节的 `ncclInfo` 到达 `taskAppend()` 后，空集合操作提前返回，单 rank 走 `ncclLaunchOneRank()`。对非空、多 rank 的集合操作，`taskAppend()` 按下表判断是否生成复制引擎任务。**「条件未通过」指第 2580 行的 `&&` 表达式为 `false`，表示本次调用在入队时选了另一条实现路径。**

| 条件 | 2.28.9 的具体判断 |
| --- | --- |
| 操作类型和 CUDA 驱动 | `ncclCeImplemented()` 要求驱动版本读取成功、`driverVersion >= 12050`，且操作属于第 3.1 节的四种。它虽收到 `red` 和 `ty`，函数体没有用它们判断。 |
| 对称窗口能力 | `comm->symmetricSupport` 为真。初始化表达式为 `comm->isAllCudaP2p && ncclParamWinEnable() && ncclCuMemEnable()`，对应本拓扑组所有 rank 对的 CUDA 对等访问、启用窗口和启用虚拟内存功能。 |
| 拓扑范围 | `comm->nNodes == 1`。`initTransportsRank()` 按每个 rank 的 `topoRanks.ringRecv[0]` 分组计数。多节点 NVLink 下，拓扑融合输入可以来自整个互连组。应以初始化得到的 `comm->nNodes` 为准。官方 2.28.9 文档的支持范围是单一 NVLink 域，包括多节点 NVLink 域。 |
| 两个缓冲区 | `sendWin` 与 `recvWin` 均可按本次调用的指针查到，且两个窗口都带 `NCCL_WIN_COLL_SYMMETRIC`。可通过 `ncclMemAlloc()` 分配、`ncclCommWindowRegister()` 注册，待窗口注册完成后发起集合通信。 |
| 通信器策略 | `comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO`。通过 `ncclCommInitRankConfig()` 设置 `config.CTAPolicy`，或设置 `NCCL_CTA_POLICY=2`。初始化会用已设置的环境变量覆盖配置值。 |

`nvlsSupport` 用于已经入队后的同步方式选择。图捕获状态以及 CUDA 12.8 的构建与驱动版本条件，用于已经进入 `ncclCeLaunchBatchOps()` 后的逐笔或批量选择。两处都在第 2580 行的准入分支之后。 [同步分支](../../src/ce_coll.cc#L191-L225) · [复制接口分支](../../src/ce_coll.cc#L274-L364)

`Gather` 的非根 rank 在公共接口注释中可以不使用 `recvbuff`，`Scatter` 的非根 rank 可以不使用 `sendbuff`。复制引擎分支却在**各 rank 本地**查找两个窗口，要求两边都命中。空指针无法命中窗口；若开启 `NCCL_CHECK_POINTERS`，还可能在 `ArgsCheck()` 处先被拒绝。`Gather` 的非根 rank 还会读取自身 `args->recvBuff` 相对 `recvWin->userPtr` 的位置，用来计算根 rank 的实际目标地址。所有 rank 都需要一致地进入同一条路径，不能把某个 rank 单独没命中窗口当作安全的整组回退。 [可选指针检查](../../src/misc/argcheck.cc#L10-L25) · [检查调用范围](../../src/misc/argcheck.cc#L71-L83) · [按 rank 选择路径](../../src/enqueue.cc#L2573-L2588) · [Gather 非根端寻址](../../src/ce_coll.cc#L565-L574)

`ncclDevrFindWindow()` 判断传入的指针值是否落在一个已注册区间内，`ncclDevrGetLsaRankPtr()` 检查对端组内编号和 `offset`。这两个检查没有接收本次传输长度，因此窗口命中仅证明起始地址满足各自检查。各 rank 还要满足对称窗口的偏移约定，窗口范围应覆盖本次所访问的完整数据区间。 [本地窗口查找](../../src/dev_runtime.cc#L952-L964) · [远端地址检查](../../src/dev_runtime.cc#L1024-L1044) · [2.28.9 窗口与零线程块约定](https://docs.nvidia.com/deeplearning/nccl/archives/nccl_2289/user-guide/docs/usage/bufferreg.html#window-registration)

<a id="ce-task-selection"></a>

### 3.3 条件为假时，源码怎样创建通信任务

以下保留 `taskAppend()` 的准入条件与两条分支。发送和接收任务的完整参数见源码。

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

| 进入 `else` 后的操作 | `taskAppend()` 添加的任务 |
| --- | --- |
| `AlltoAll` | 针对每个 rank `r` 添加一项发送和一项接收。发送按目标 `r` 取 `sendbuff` 的一段，接收按来源 `r` 写 `recvbuff` 的一段。两个缓冲区上的段起点偏移都是 `r * count * ncclTypeSize(datatype)`。循环也包含本 rank。 |
| `Gather` | 每个 rank 添加一项发往 `root` 的发送任务。`root` 按来源 rank 添加接收任务。 |
| `Scatter` | `root` 按目标 rank 添加发送任务。每个 rank 添加一项从 `root` 接收的任务。 |
| 其他集合操作，例如 `AllGather`、`Broadcast`、`AllReduce`、`ReduceScatter` | 调用 `collTaskAppend()`，保留原操作种类并存入 `planner->collSorter`，由后续的集合通信调度处理。 |

**四卡 `AlltoAll` 算例。** 假设每个 rank 的参数都合法，且各 rank 的通信器策略均为 `NCCL_CTA_POLICY_DEFAULT`。第 2580 行的策略等式为假，rank 1 循环到 `r=3` 时，`p2pTaskAppend()` 分别登记「把本地发送槽 `[3]` 交给 rank 3」和「把 rank 3 发来的数据写入本地接收槽 `[3]`」。四卡下每个 rank 共登记四项发送和四项接收。这些 `ncclTaskP2p` 进入 `planner->peers[r]` 的发送或接收队列，后续由 `scheduleP2pTasksToPlan()` 组装计划。应用仍然只调用一次 `ncclAlltoAll()`。 [策略宏](../../src/nccl.h.in#L62-L67) · [分支条件与任务参数](../../src/enqueue.cc#L2573-L2612) · [点对点任务入队](../../src/enqueue.cc#L2395-L2413) · [计划调度](../../src/enqueue.cc#L1465-L1475)

### 3.4 与参数报错、逐笔 CUDA 复制的区别

| 发生位置 | 源码结果 |
| --- | --- |
| `ncclEnqueueCheck()` 的 `ArgsCheck()` 返回错误 | 沿错误路径处理，本次调用到不了 `taskAppend()` 的实现选择。 |
| `taskAppend()` 第 2580 行条件为假 | 合法调用在这里选择非复制引擎的任务构造分支。 |
| 条件为真后，`ceCollTaskAppend()` 返回错误 | `NCCLCHECK` 传播错误。源码中的 `else` 只由第 2580 行的条件控制。 |
| 已经进入 `ncclCeLaunchBatchOps()`，但批量接口条件不满足 | 仍然走复制引擎集合路径，按照第 5.3 节调用逐笔 `cudaMemcpyAsync()`。 |

`Broadcast` 的 `ceImplemented` 为 `false`，正常入口走 `collTaskAppend()`。`ceCollTaskAppend()` 内部的 `AllGather || Broadcast` 只负责字节计数换算，`Broadcast` 在正常入口的准入判断处就已转走。 [字节计数换算](../../src/enqueue.cc#L2519-L2530) · [支持列表](../../src/ce_coll.cc#L82-L99) · [常规集合任务入队](../../src/enqueue.cc#L2468-L2491) · [参数检查与入队顺序](../../src/enqueue.cc#L2636-L2658)

源码见 [选择与回退](../../src/enqueue.cc#L2545-L2613)、[版本与类型判断](../../src/ce_coll.cc#L82-L99)、[对称窗口能力赋值](../../src/init.cc#L1376-L1380)、[拓扑分组](../../src/init.cc#L1093-L1110)、[多节点 NVLink 拓扑融合](../../src/graph/topo.cc#L1492-L1529)、[环境变量覆盖](../../src/init.cc#L1745-L1750) 和 [公共接口的缓冲区约定](../../src/nccl.h.in#L452-L492)。

## 4. 一次调用如何走到 `ncclCeAlltoAll()`

第 3 节的条件检查使用已注册窗口。本节先回到应用的窗口准备，再顺着已通过检查的复制任务追到 `ncclCeAlltoAll()` 对 `ceCollArgs` 的使用。这是总图的第 1、2 段。

先完成应用缓冲区注册，再发起通信。第 4.1 节把**显存映射和窗口记录**保存在 `comm` 里，第 4.2 节用**同一个 `comm` 和本次调用传入的缓冲区指针**查到这份记录，再把它带进复制计划。第 5 节才用记录中的 `bigOffset` 去计算本次的远端复制地址。

### 4.1 注册阶段建立远端地址

<a id="figure-window-registration"></a>

![图 1。窗口从登记、句柄交换和映射一路推到 rank 3 的接收窗口，并展示大地址区与窗口内偏移。](ce-diagrams/01-window-registration.svg)

**图 1 · 窗口注册和地址映射流程。** 图中的 `A`、`B` 是 rank 1、rank 3 各自的接收窗口起点。图 1 底部的 `winSorted[]` 条目直接接到图 2 顶部的窗口查找。图 1 建立的显存映射留在通信器里，到了图 3 才用于计算目标地址。[打开图 1 原图](ce-diagrams/01-window-registration.svg)

1. `ncclCommWindowRegister()` 将 `userPtr`、`userSize` 和 `winFlags` 放进 `regTaskQueue`。分组处理到 `ncclCommGroupRegisterSymmetric()` 时，它取出任务并调用 `ncclDevrWindowRegisterInGroup()`。
2. `ncclDevrWindowRegisterInGroup()` 找到 `userPtr` 属于哪块 CUDA 分配，保留该分配的句柄。首次映射该分配时，`symMemoryObtain()` 在虚拟区域内为它确定偏移，再调用 `symMemoryMapLsaTeam()`。
3. `symMemoryMapLsaTeam()` 让组内各 rank 交换分配句柄。在以 `lsaFlatBase` 为起点的虚拟地址区里，每个 rank 分得步长为 `bigSize` 的区域。`cuMemMap()` 将对应的显存分配映射到各 rank 的区域，`cuMemSetAccess()` 设置本 GPU 的读写权限。这里交换的是句柄，实际的用户数据复制在后面的 CUDA stream 上进行。
4. `symWindowCreate()` 创建主机侧 `ncclDevrWindow` 描述，填入 `userPtr`、`size`、`winFlags` 和 `bigOffset`。`bigOffset` 等于显存分配在每个 rank 虚拟区域内的偏移，再加上窗口在这块分配内的偏移。接着以 `winSort.userAddr = userAddr`、`winSort.size = userSize`、`winSort.win = win` 生成查找条目，插入 `comm->devrState.winSorted[]`。
5. `ncclDevrWindowRegisterInGroup()` 等注册用的 CUDA stream 完成，再做组内的引导同步。应用等注册组完成后，才调用 `ncclAlltoAll()`。同一窗口可以供后续多个集合通信调用查找和复用。

#### 4.1 到 4.2 的交接 · 用 rank 1 的接收窗口走一遍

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
| 第 4.1 节保存的记录 | `winSorted[]` 里有 `userAddr = A`、`size = 8192`、`win = 接收窗口描述`。登记的范围是 `[A, A + 8192)`。 |
| 第 4.2 节传入的参数 | `ncclAlltoAll()` 的 `recvbuff = A + 4096`，该指针保存在 `info.recvbuff`。这个公开接口传的是数据指针和 `comm`。上面注册取得的 `recvWindow` 句柄不作为它的参数。 |
| `taskAppend()` 查回的对象 | `ncclDevrFindWindow(comm, info->recvbuff, &recvWin)` 在 `comm->devrState.winSorted[]` 里找到起点不大于该指针的记录，再检查 `userAddr - 窗口起点 < size`。`4096 < 8192`，所以返回保存的 `win`。发送窗口 `sendWin` 用 `info->sendbuff` 同样查找。 |
| 交给复制计划的内容 | `info.recvbuff` 保留实际数据起点 `A+4096`，`recvWin->userPtr` 保留窗口起点 `A`。这两个值都进入复制任务，后续再加来源槽的 `8 B`，算出目标窗口内的 `4104 B`。 |

`symWindowCreate()` 另有 `cudaMemcpyAsync(..., cudaMemcpyHostToDevice, ...)`，用于复制窗口描述和设备侧窗口表的条目。上面的主机查找读的是 `winSorted[]`。用户数据的显存到显存复制由第 5 节的函数提交。 [窗口登记与元数据复制](../../src/dev_runtime.cc#L487-L534) · [注册完成顺序](../../src/dev_runtime.cc#L619-L631) · [窗口查找](../../src/dev_runtime.cc#L952-L964)

源码见 [注册请求入队](../../src/dev_runtime.cc#L890-L921)、[处理注册请求](../../src/group.cc#L223-L235)、[获取显存分配](../../src/dev_runtime.cc#L578-L631)、[取得分配偏移](../../src/dev_runtime.cc#L360-L398)、[映射对端显存](../../src/dev_runtime.cc#L147-L197) 和 [按指针查窗口](../../src/dev_runtime.cc#L952-L964)。

### 4.2 集合通信阶段将参数交给复制函数

<a id="figure-function-call-flow"></a>

![图 2。从 ncclAlltoAll 到 ncclCeAlltoAll 的函数调用流程，标出资格判定、首次初始化、计划选择和各级任务字段。](ce-diagrams/02-function-call-flow.svg)

**图 2 · 函数调用与参数流。** 总图给出实际调用和返回关系。准入检查展开在[图 6](#figure-ce-eligibility)。红色「条件未全部满足」标出本算例 `AlltoAll` 的点对点分支，操作对照见[第 3.3 节](#ce-task-selection)。下表说明 `count`、指针和 stream 如何传到复制引擎的提交计划。[打开图 2 原图](ce-diagrams/02-function-call-flow.svg)

| 参数经过的对象 | 写入的值 | 后续怎样用 |
| --- | --- | --- |
| `ncclInfo` → `ncclTaskColl` | `ceCollTaskAppend()` 从 `info` 复制元素数、类型和原始数据指针，补上 `taskAppend()` 查到的 `sendWin`、`recvWin`，将任务放进 `collCeTaskQueue`。 | `ncclLaunchPrepare()` 在组提交时从队列取任务。调用方的 stream 通过 `ncclPlannerSetCapturingGraph()` 记录到 `planner`。 |
| `ncclTaskColl` → `ncclKernelPlan::ceCollArgs` | `ncclLaunchPrepare()` 写入 `nElts = task->count`、`eltSize = ncclTypeSize(task->datatype)` 和发送、接收指针及窗口，设置 `plan->isCeColl = true`。 | `doLaunches()` 读 `isCeColl` 选择 `ncclLaunchCeColl()`。该函数读 `ceCollArgs->func`，选 `ncclCeAlltoAll()`，并从 `planner.streams->stream` 取提交用的 stream。 |

显式 NCCL 组由最外层结束触发组提交。本例没有显式外层组，`ncclEnqueueCheck()` 结束内部组。首次使用时还要先处理 `ceInitTaskQueue`，随后才提交复制计划。

首次初始化时，`ncclCeInit()` 专门为通知标记分配和注册 `ceSyncWin`。它按 `2 * alignUp(comm->nRanks * sizeof(uint32_t), 16)` 请求显存。4 个 rank 时，每组 16 字节，合计请求 32 字节。每组的第 `r` 项接收来自 rank `r` 的通知。用户数据的 `sendWin` 和 `recvWin` 来自此前的应用缓冲区注册。

通信器释放时，`commFree()` 调用 `ncclCeFinalize()` 注销并释放持有的同步窗口。

源码见 [接口封装](../../src/collectives.cc#L94-L105)、[条件选择](../../src/enqueue.cc#L2572-L2588)、[登记 stream](../../src/enqueue.cc#L2340-L2366)、[复制任务入队](../../src/enqueue.cc#L2497-L2542)、[组提交顺序](../../src/group.cc#L539-L605)、[同步窗口初始化](../../src/ce_coll.cc#L23-L48)、[计划赋值](../../src/enqueue.cc#L1438-L1454)、[提交函数选择](../../src/group.cc#L288-L319)、[分派到具体操作](../../src/ce_coll.cc#L589-L609) 和 [同步资源回收](../../src/ce_coll.cc#L56-L79)。

## 5. 跟着 `ncclCeAlltoAll()` 搬运两个整数

第 4.2 节从计划交来的 `args` 含有原始缓冲区指针、窗口描述、`nElts`、`eltSize`。接下来看 `ncclCeAlltoAll()` 怎样用这些字段得到 `srcPtr` 和 `peerRecvBuff`，将两者填进清单，然后把清单提交给 CUDA。这是总图的第 3 到第 5 段。

假设四个 rank 都传 `count = 2`、`datatype = ncclInt32`，并且通信使用独立的发送和接收缓冲区。每一对发送方和接收方之间有两个元素，`chunkBytes = args->nElts * args->eltSize = 2 × 4 = 8` 字节。各 rank 的 `recvBuff` 都位于各自接收窗口起点之后 `4096` 字节。

<a id="figure-alltoall-byte-flow"></a>

![图 3。将同一段八字节从发送槽、接收窗口偏移和复制清单放大到最终的 rank 3 接收槽。](ce-diagrams/03-alltoall-byte-flow.svg)

**图 3 · 同一段数据逐层放大。** 橙色高亮跟踪 `[130, 131]` 的发送槽及对应清单项。送给 CUDA 的本地指针从 `sendBuff + 24 B` 取得，远端指针指向 rank 3 的窗口内 `[4104,4112)`。绿色粗箭头表示 GPU 实际写入的 8 字节。图里的清单下标 `2`、发送槽下标 `3`、接收槽下标 `1` 分别对应不同的变量。[打开图 3 原图](ce-diagrams/03-alltoall-byte-flow.svg)

### 5.1 rank 1 如何定位发送槽和接收槽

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

### 5.2 rank 1 如何填写复制清单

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

### 5.3 复制清单怎样变成 `cudaMemcpyAsync()` 或批量调用

**NCCL 2.28.9 在 `ncclCeLaunchBatchOps()` 用 `cudaMemcpyAsync()` 或 `cudaMemcpyBatchAsync()` 提交用户数据复制。这条路径没有 `cudaMemcpy()` 调用。** 上一步填入的清单由 `ncclCeAlltoAll()` 第 467 行交给 `ncclCeLaunchBatchOps(comm, &batchOpsParams, stream)`。总图的第 4 段走下表的未捕获版本回退。

<a id="figure-cuda-copy-api"></a>

![图 5。复制清单经图捕获和版本分支选择 CUDA 的逐笔或批量接口，两者用同一笔源、目标地址和字节数执行显存复制。](ce-diagrams/05-cuda-copy-api-flow.svg)

**图 5 · CUDA 接口分支。** 输入是图 3 的 `srcs[]`、`dsts[]`、`sizes[]`。图 5 标出怎样选逐笔或批量提交。按 CUDA stream 的执行语义区分提交与运行，接着看图 4。[打开图 5 原图](ce-diagrams/05-cuda-copy-api-flow.svg)

| `ncclCeLaunchBatchOps()` 条件 | 哪个接口 | 四卡例中 rank 1 怎样提交 |
| --- | --- | --- |
| `params->numOps == 0` | 提前返回。 | 本例 `numOps=4`，继续检查。 |
| 正在进行 CUDA 图捕获，`capturing == true` | 在循环内调用 `cudaMemcpyAsync(dst, src, bytes, cudaMemcpyDeviceToDevice, stream)`。 | 四笔复制进入图捕获，实际复制在 CUDA 图执行时发生。 |
| 未捕获，且 `CUDART_VERSION >= 12080 && driverVersion >= 12080` | `cudaMemcpyBatchAsync()`。两项分别检查构建 NCCL 时的 CUDA Runtime 版本和运行时查询的驱动版本。 | `numOps=4` 且没有中间同步，所以一次传入三个数组和 `numOps=4`。第 2 项就是 `[130, 131]`。 |
| 未捕获，但上述批量接口版本条件未同时达到 | 在循环内调用 `cudaMemcpyAsync()`。 | 该次集合通信已通过第 3 节复制引擎资格检查，此处逐笔提交 4 次。 |

总图条件下，第 306 行版本检查失败，进入第 349–357 行的 `else`。这段代码按 `i=0…3` 逐笔提交。本例选择 `i=2`，下面是源码调用形式，省略了返回值检查。

```cpp
cudaMemcpyAsync(params->dsts[i], params->srcs[i], params->sizes[i],
                cudaMemcpyDeviceToDevice, stream);
```

代入第 5.2 节的第 2 项，就是 `cudaMemcpyAsync(peerRecvBuff, srcPtr, 8, cudaMemcpyDeviceToDevice, stream)`。这条复制命令已包含源设备地址、目标设备地址、长度和提交用的 stream。`ncclCeAlltoAll()` 提交完成同步的时序见下一节。

批量分支以 CUDA 12.8 的源码形式为例，省略返回值检查。

```cpp
cudaMemcpyBatchAsync(params->dsts, params->srcs, params->sizes, params->numOps,
                     params->attrs, params->attrIdxs, params->numAttrs,
                     nullptr, stream);
```

`dsts`、`srcs` 和 `sizes` 用同一下标配对，批量接口的参数表里没有逐笔接口那个 `cudaMemcpyDeviceToDevice` 参数。NCCL 在 `attrs[0]` 设置 `cudaMemcpySrcAccessOrderStream`，要求读取源数据时遵循 stream 顺序，并用 `cudaMemcpyFlagPreferOverlapWithCompute` 表达复制与计算重叠的偏好。`attrIdxs[0] = 0`、`numAttrs = 1`，表示该属性从第 0 项应用到清单末尾。CUDA 13.0 及以上的编译分支用无 `failIdx` 参数的调用形式。整个批次遵守 stream 顺序，CUDA 的批量接口不保证批次内部各项的执行顺序。 [NCCL 批量接口调用](../../src/ce_coll.cc#L306-L346) · [CUDA 12.8 批量接口参数](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-runtime-api/group__CUDART__MEMORY.html)

`AllGather` 和 `AlltoAll` 会判断是否加中间同步。必须同时满足 `numOps > 8` 和 `chunkBytes * numOps >= 512 MiB`。满足条件后，批量接口每批提交最多 8 项，逐笔接口仍每项提交一次。两条路径都在每处理 8 项且仍有剩余复制时插入一次 `ncclMemOpSync()`。四卡示例只有 4 项，因此只有开始和结束的同步。就绪与完成标记写入 `ceSyncWin`，用户数据写入 `recvWin` 对应的目标缓冲区。


源码见 [版本与接口选择](../../src/ce_coll.cc#L274-L364)、[`AllGather` 阈值判断](../../src/ce_coll.cc#L397-L415)、[`AlltoAll` 阈值判断](../../src/ce_coll.cc#L461-L470) 和 [多播写通知](../../src/ce_coll.cc#L101-L137)。

### 5.4 提交、开始搬运、结果可读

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

#### 复制命令之外，NCCL 还做了什么

- **准备资源。** 用户提前注册 `sendWin`、`recvWin`，第一次进入复制路径时 `ncclCeInit()` 单独分配 `ceSyncWin`。就绪和完成通知都用同步窗口里的 `uint32_t` 槽位。注册工作详见第 4.1 节。
- **发布就绪与完成标记。** `comm->nvlsSupport` 为假时，`ncclPrepUCSync()` 构造对端 32 位写，随后在本地用 `CU_STREAM_WAIT_VALUE_EQ` 等各 rank 的标记。为真时，`ncclPrepMCSync()` 用 `cudaMemcpyAsync(..., sizeof(uint32_t), cudaMemcpyHostToDevice, stream)` 写一份 4 字节标记到多播地址，再加本地等待。两个分支都通过 `cuStreamBatchMemOp()` 提交流内存操作。普通执行递增 `ceSeqNum`，图捕获用固定值 `1` 并在等待后追加清零。`useCompletePtr` 切换标记所在的数组。
- **处理主机和 stream 的收尾。** `ncclCeFreeBatchOpsParams()` 回收本次的主机复制清单。组尾的 `ncclLaunchFinish()` 可在提交用的 stream 上记录 `finishedEvent`，把完成依赖传给设备工作 stream 以及同组其他用户 stream。通信器级 `ceSyncWin` 要到释放时再销毁。

区分同名 CUDA 调用时看方向、长度和地址。用户复制来自 `ncclCeLaunchBatchOps()`，逐笔接口是设备到设备，本例为 `8 B`。多播通知来自 `ncclPrepMCSync()`，是主机到设备、长度固定为 `4 B`。窗口注册时也有主机到设备的元数据复制，目标是设备窗口描述或表项。NCCL 源码能追到提交的地址和先后关系。复制引擎如何被调度、硬件何时开始传输由 CUDA 驱动管理。

源码见 [同步窗口初始化](../../src/ce_coll.cc#L23-L48)、[流内存操作](../../src/ce_coll.cc#L101-L235)、[分配与回收复制清单](../../src/ce_coll.cc#L237-L272)、[复制提交顺序与清单回收](../../src/ce_coll.cc#L424-L474)、[组尾 stream 事件](../../src/enqueue.cc#L1691-L1730) 和 [窗口元数据更新](../../src/dev_runtime.cc#L487-L519)。

## 6. 四种集合通信怎样生成复制清单

前面用 `AlltoAll` 走完了一次完整调用。换成其它三个操作，`ncclLaunchCeColl()` 按 `args->func` 换一个构造清单的函数。它们仍调用同一套 `ncclCeLaunchBatchOps()` 和 `ncclMemOpSync()`。对照第 5 节时，重点看下面的**谁填清单、从哪里取数据、写到哪一格**。下表按发送和接收缓冲区分开的调用说明。

| 操作 | 谁发起复制 | 每笔搬运对应的数据位置 |
| --- | --- | --- |
| `AllGather` | 每个 rank。 | 每个 rank 向所有接收者传自己的同一段数据，接收端用来源 rank 编号选择槽位。见 [`ncclCeAllGather()`](../../src/ce_coll.cc#L373-L419)。 |
| `AlltoAll` | 每个 rank。 | 按目标 rank 选择发送段，按来源 rank 选择目标接收槽。见 [`ncclCeAlltoAll()`](../../src/ce_coll.cc#L424-L474)。 |
| `Scatter` | `rootRank`，其他 rank 参与同步。 | `rootRank` 按目标 rank 选择不同发送段，写入各 rank 的接收缓冲区。见 [`ncclCeScatter()`](../../src/ce_coll.cc#L479-L534)。 |
| `Gather` | 每个 rank。 | 每个 rank 将自己的数据写入 `rootRank` 的接收缓冲区，目标槽由来源 rank 编号确定。见 [`ncclCeGather()`](../../src/ce_coll.cc#L539-L584)。 |

### 6.1 原地 `Scatter` 的目的偏移需要单独看

`ncclCeScatter()` 的根 rank 若判定 `isInPlace` 为真，会跳过根本地复制。远端分支将 `dstPtr` 计算为 `myRecvBuff + dstRank * chunkBytes` 再取窗口内偏移；普通分支直接用 `myRecvBuff`。因此，上表的非原地寻址规则只适用于 `isInPlace == false`。 [两个分支的地址计算](../../src/ce_coll.cc#L496-L521)

取 `rootRank=0`、`chunkBytes=8`、各 rank 均通过第 3 节的复制引擎准入检查，接收指针都在各自对应窗口的起点，窗口长度至少为 32 字节，且根 rank 按头文件的原地条件令 `recvBuff == sendBuff`。对 rank 3，普通分支提交的目标是对端接收窗口 `+0`，原地分支会提交到窗口 `+24`。公开头文件写的是每个 rank 接收到自己传入的 `recvbuff`。**在这个输入布局下，2.28.9 原地复制引擎分支计算的目标与接口注释给出的接收起点相差 24 字节。** 主机侧执行提取后的源码函数体、记录复制地址，得到同一差异。真实 CUDA 环境中的运行结果仍待实机验证。 [Scatter 接收与原地约定](../../src/nccl.h.in#L480-L491)

## 7. 本次源码核查结果

| 核查项 | 验证方法与结论 |
| --- | --- |
| 分支源码基线 | 与 `dbc86fd06e8b` 对比，本分析分支的差异位于文档和图示。通信实现以该提交源文件为准。 |
| `AlltoAll` 算例与 CUDA 接口选择 | 提取 `ncclCeAlltoAll()`、`ncclCeLaunchBatchOps()`、`ncclDevrGetLsaRankPtr()` 等函数体，使用主机侧替身记录 CUDA 调用参数与同步提交。构建宏分别取 `12060`、`12080`、`13000`。对照了图捕获、驱动版本回退与批量接口条件，确认源 `+24 B`、目标窗口 `+4104 B`、长度 `8 B`，以及就绪同步、复制、完成同步的提交次序。 |
| 其他边界 | 补明窗口资格检查覆盖的范围、`Gather` 与 `Scatter` 对参数的实际使用，以及上述原地 `Scatter` 偏移差异。 |

主机侧对照只验证源码生成的地址、分支和调用顺序。CUDA 实际传输、复制引擎硬件编号、开始时间和性能属于实机验证。
