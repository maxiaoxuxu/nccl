# NCCL 2.28.9 复制引擎集合通信源码分析

本文对应 `v2.28.9-1`，源码基线为 [`dbc86fd06e8b`](https://github.com/maxiaoxuxu/nccl/commit/dbc86fd06e8b0c4517b95d8958a09ccacf9520c9)。分析覆盖从公开集合通信接口到 CUDA 复制提交的完整链路，示例数值从源码推导。

## 读图顺序

先看同一张图中**从 `ncclAlltoAll()` 到 `cudaMemcpyAsync()`，再到 rank 3 显存实际写入**的全过程。总图固定走逐笔复制路径，后面的图 1 到图 5 放大总图中的各个阶段。

<a id="figure-api-to-device-copy"></a>

![总图。逐行标出调用方与被调用方、函数返回到谁、复制参数交给谁，以及 rank 1 到 rank 3 的显存写入。](ce-diagrams/00-api-to-device-copy.svg)

**总图算例。** 四卡、每个进程管理一个 rank，用户窗口已完成注册。首次使用复制引擎，阻塞式组提交、没有显式外层组、单用户 stream、没有 CUDA 图捕获。假设 `CUDART_VERSION=12060`、`driverVersion=12080`，便可沿同一条分支读到 `cudaMemcpyAsync()`。整张图只跟踪 rank 1 发给 rank 3 的 `[130, 131]`，共 8 字节。[打开总图原图](ce-diagrams/00-api-to-device-copy.svg)

**每行从左往右，从上往下读执行顺序。** 蓝色「调用」行左边是调用方，右边是被调用函数。「回调」行也表示一次函数调用，途径是任务中的 `job->func(job)`。灰色虚线「返回」表示恢复右侧调用方的执行，橙色虚线「传参」用于指针和值的传递，绿色「写入 8 B」表示 GPU 显存之间的实际搬运。

三个容易读反的地方已经在图中拆成「返回」与「调用」两行。`taskAppend()` 返回 `ncclEnqueueCheck()` 后，由 `ncclEnqueueCheck()` 调用 `ncclGroupEndInternal()`。`ncclLaunchPrepare()` 返回 `doLaunches()` 后，由 `doLaunches()` 调用 `ncclLaunchCeColl()`。`ncclCeLaunchBatchOps()` 返回 `ncclCeAlltoAll()` 后，由 `ncclCeAlltoAll()` 排入完成同步。 [接口内部组结束](../../src/enqueue.cc#L2620-L2658) · [组调度与提交](../../src/group.cc#L268-L315) · [数据复制与完成同步](../../src/ce_coll.cc#L424-L470)

| 读到哪张图 | 沿这条线跟什么 |
| --- | --- |
| [图 1 · 窗口注册](#figure-window-registration) | 从 `ncclCommWindowRegister()` 追到对端映射，认清本地 `userPtr`、每个 rank 的地址区域与 `bigOffset`。 |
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
| 数据复制 | CUDA 收到复制命令后，GPU 复制引擎从 rank 1 的发送槽读取 8 字节，经 GPU 互连写到 rank 3 的接收槽。写进去的 8 字节就是 `[130, 131]` 的原始字节。 |

复制引擎（Copy Engine，源码简称 `CE`）是 GPU 上执行数据搬运的硬件。`NCCL_CTA_POLICY_ZERO` 是零线程块策略，CTA 指 CUDA 线程块。这条路径由主机组织复制操作，数据搬运使用 CUDA 复制接口，省去为这一笔搬运启动 NCCL GPU 通信内核。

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

第 2 节的 `ncclInfo` 到达 `taskAppend()` 后，函数先查窗口，再决定是否创建 `collCeTaskQueue` 里的复制任务。通过下表条件只代表进入复制引擎路径。调用哪一个 CUDA 复制接口，要到拿到清单之后由第 5.3 节的 `ncclCeLaunchBatchOps()` 决定。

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

**图 2 · 函数调用与参数流。** 图顶的 `A+4096` 与 `winSorted[]` 记录来自图 1。先看 `taskAppend()` 如何把数据指针查成 `sendWin`、`recvWin`，再看复制条件如何判断，再沿 `ncclTaskColl` 看到具体参数怎样写进 `plan->ceCollArgs`。图中的虚线明确标出 `ncclLaunchPrepare()` 返回 `doLaunches()`，提交函数由 `doLaunches()` 调用。首次操作从 `ceInitTaskQueue` 绕到 `ncclCeInit()`，后续操作直接沿已初始化的路径进入 `doLaunches()`。图底的 `nElts=2` 和 `eltSize=4 B` 接给图 3 使用。[打开图 2 原图](ce-diagrams/02-function-call-flow.svg)

| 调用点 | 读了什么 | 写到哪里或者调用谁 |
| --- | --- | --- |
| `ncclAlltoAll()` | 用户的 `sendbuff`、`recvbuff`、`count`、`datatype`、`comm`、`stream`。 | 构造 `ncclInfo info`，其中 `info.coll = ncclFuncAlltoAll`，把 `&info` 交给 `ncclEnqueueCheck()`。 |
| `ncclEnqueueCheck()` → `taskAppend()` | 校验通信器与参数。`ncclDevrFindWindow()` 用两个实际数据指针查询第 4.1 节登记的 `winSorted[]`，返回 `sendWin`、`recvWin`。 | 检查窗口标志、拓扑、策略及操作支持后，调用 `ceCollTaskAppend(comm, info, sendWin, recvWin, opDev)`。 |
| `ceCollTaskAppend()` | 读取 `info` 中的指针、元素数量、类型和操作种类，接收两个窗口描述。 | 保存至 `ncclTaskColl` 对象，加入 `comm->planner.collCeTaskQueue`。并通过 `ncclPlannerSetCapturingGraph()` 记录传进来的 stream。首次走复制路径还会向 `ceInitTaskQueue` 加入一个初始化任务。 |
| `ncclGroupEndInternal()` → `groupLaunch()` | 等最外层组结束后才处理已入队的工作。没有显式外层组时，`ncclEnqueueCheck()` 自己结束内部组。 | 首次使用时，`ncclCommGroupRegisterSymmetric()` 先处理 `ncclCeInit()`，随后 `groupLaunch()` 调用 `doLaunches()`。 |
| `doLaunches()` → `ncclLaunchPrepare()` | 从 `collCeTaskQueue` 取出 `ncclTaskColl`。 | 写入 `plan->ceCollArgs`，其中 `nElts = task->count`，`eltSize = ncclTypeSize(task->datatype)`，并复制 `sendBuff`、`recvBuff`、`sendWin`、`recvWin`。计划标记为 `isCeColl = true`，放入 `planQueue`。 |
| `doLaunches()` → `ncclLaunchCeColl()` | 取出当前计划，检查 `isCeColl`。 | 调用 `ncclLaunchCeColl()`。它用 `plan->ceCollArgs->func` 分派到 `ncclCeAlltoAll()`，用 `comm->planner.streams->stream` 取得提交用的 stream。 |

首次初始化时，`ncclCeInit()` 专门为通知标记分配和注册 `ceSyncWin`。它按 `2 * alignUp(comm->nRanks * sizeof(uint32_t), 16)` 请求显存。4 个 rank 时，每组 16 字节，合计请求 32 字节。每组的第 `r` 项接收来自 rank `r` 的通知。用户数据的 `sendWin` 和 `recvWin` 来自此前的应用缓冲区注册。

操作提交后，`ncclCeFreeBatchOpsParams()` 回收主机上的复制清单。通信器释放时，`commFree()` 调用 `ncclCeFinalize()` 注销并释放通信器持有的同步窗口。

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

**图 5 · CUDA 接口分支。** 图 3 产生的 `srcs[]`、`dsts[]`、`sizes[]` 是输入。图下半部分放大第 `2` 项，指出 `peerRecvBuff` 从窗口映射算出，CUDA 从 `srcPtr` 指向的 rank 1 本地显存读出 8 字节，写入该远端映射。图 4 则给这些复制命令安排就绪等待和完成等待。[打开图 5 原图](ce-diagrams/05-cuda-copy-api-flow.svg)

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

代入第 5.2 节保存的值，就是 `cudaMemcpyAsync(peerRecvBuff, srcPtr, 8, cudaMemcpyDeviceToDevice, stream)`。`srcPtr = sendBuff + 24 B`，`peerRecvBuff` 是指向 rank 3 窗口内 `+4104 B` 的映射地址。这个调用在 rank 1 提交给 `stream`，两个参与方的位置已经由两个设备指针确定。四笔提交之后，`ncclCeLaunchBatchOps()` 返回，`ncclCeAlltoAll()` 在第 470 行继续给同一条 stream 提交完成同步。

批量分支以 CUDA 12.8 的源码形式为例，省略返回值检查。

```cpp
cudaMemcpyBatchAsync(params->dsts, params->srcs, params->sizes, params->numOps,
                     params->attrs, params->attrIdxs, params->numAttrs,
                     nullptr, stream);
```

`dsts`、`srcs` 和 `sizes` 用同一下标配对，批量接口的参数表里没有逐笔接口那个 `cudaMemcpyDeviceToDevice` 参数。NCCL 在 `attrs[0]` 设置 `cudaMemcpySrcAccessOrderStream`，要求读取源数据时遵循 stream 顺序，并用 `cudaMemcpyFlagPreferOverlapWithCompute` 表达复制与计算重叠的偏好。`attrIdxs[0] = 0`、`numAttrs = 1`，表示该属性从第 0 项应用到清单末尾。CUDA 13.0 及以上的编译分支用无 `failIdx` 参数的调用形式。整个批次遵守 stream 顺序，CUDA 的批量接口不保证批次内部各项的执行顺序。 [NCCL 批量接口调用](../../src/ce_coll.cc#L306-L346) · [CUDA 12.8 批量接口参数](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-runtime-api/group__CUDART__MEMORY.html)

`AllGather` 和 `AlltoAll` 会判断是否加中间同步。必须同时满足 `numOps > 8` 和 `chunkBytes * numOps >= 512 MiB`。满足条件后，代码按 8 项为一组提交，每组之后还有剩余复制时插入一次 `ncclMemOpSync()`。四卡示例只有 4 项，因此只有开始和结束的同步。就绪与完成标记写入 `ceSyncWin`，用户数据写入 `recvWin` 对应的目标缓冲区。

从这条软件调用链可以追到主机构造的参数、CUDA 提交接口及实际的源和目标设备地址。复制引擎实例和硬件传输命令由 CUDA 驱动管理，NCCL 在这里通过 CUDA 接口提交工作。

源码见 [版本与接口选择](../../src/ce_coll.cc#L274-L364)、[`AllGather` 阈值判断](../../src/ce_coll.cc#L397-L415)、[`AlltoAll` 阈值判断](../../src/ce_coll.cc#L461-L470) 和 [多播写通知](../../src/ce_coll.cc#L101-L137)。

### 5.4 GPU 什么时候搬数据，接收方什么时候能读

第 5.3 节描述主机怎样提交复制，下面回到 GPU stream 上看数据何时写入。`ncclCeAlltoAll()` 在第 438 行先排入就绪同步，第 467 行排入复制，第 470 行再排入完成同步。主机填写清单和提交后续命令时，GPU stream 仍可以在等待其他 rank。

就绪条件满足后，rank 1 的复制命令在其 GPU 上下文执行，从本地发送槽 `[3]` 取出 `[130, 131]` 的 8 字节，经 GPU 互连写入 `peerRecvBuff` 对应的 rank 3 接收槽 `[1]`。rank 3 上排在完成同步之后的工作要等各个来源 rank 的写入都完成，才可以读这一轮的完整接收结果。四卡示例中，rank 3 的接收槽按来源分别是 `[30, 31]`、`[130, 131]`、`[230, 231]`、`[330, 331]`。

<a id="figure-stream-sync-and-copy"></a>

![图 4。主机提交三段命令，rank 1 与 rank 3 的 GPU stream 分别执行就绪写等、数据复制和完成写等。](ce-diagrams/04-stream-sync-and-copy.svg)

**图 4 · 主机提交与 GPU 执行。** 从上半部分的三个主机调用，读到下半部分各自 stream 的等待条件。图中从全新的 `ceSeqNum=0` 开始，就绪写 `1`、完成写 `2`。横向虚线表示两边写入对方的同步标记，绿色横箭头表示 rank 1 写往 rank 3 的用户数据。[打开图 4 原图](ce-diagrams/04-stream-sync-and-copy.svg)

图中展开四卡示例里的两个 rank，rank 0 和 rank 2 仍参与跨 rank 同步。示例假设 `useCompletePtr` 起始为 `false` 且中间没有额外同步。`ncclMemOpSync()` 每调用一次都会切换通知数组，所以插入中间同步后，同步槽仍按调用轮次交替使用。

- **单播通知。** `comm->nvlsSupport` 为假时，`ncclPrepUCSync()` 逐个计算其他 rank 的通知槽地址，生成 32 位写操作，再生成等待本地槽的操作。等待条件是槽里的值等于本轮标记。
- **多播通知。** `comm->nvlsSupport` 为真时，`ncclPrepMCSync()` 获取多播映射，调用 `cudaMemcpyAsync(..., sizeof(uint32_t), cudaMemcpyHostToDevice, stream)` 向该地址写入本 rank 的 4 字节标记，再构造本地等待。多播在这里用于发同步通知，`AlltoAll` 的数据仍按 `dstRank` 逐个计算接收地址。
- **轮次和 CUDA 图。** 普通执行用递增的 `ceSeqNum` 作为标记。图捕获使用固定标记 `1`，并在等待之后在当前数组追加清零操作，使后续重放可以再次等待该标记。两条分支都用 `cuStreamBatchMemOp()` 提交整理好的流内存操作。

源码见 [单播、多播与批量流内存操作](../../src/ce_coll.cc#L101-L235)。另见 [CUDA 流内存操作说明](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-driver-api/group__CUDA__MEMOP.html)。

## 6. 四种集合通信怎样生成复制清单

前面用 `AlltoAll` 走完了一次完整调用。换成其它三个操作，`ncclLaunchCeColl()` 按 `args->func` 换一个构造清单的函数。它们仍调用同一套 `ncclCeLaunchBatchOps()` 和 `ncclMemOpSync()`。对照第 5 节时，重点看下面的**谁填清单、从哪里取数据、写到哪一格**。下表按发送和接收缓冲区分开的调用说明。

| 操作 | 谁发起复制 | 每笔搬运对应的数据位置 |
| --- | --- | --- |
| `AllGather` | 每个 rank。 | 每个 rank 向所有接收者传自己的同一段数据，接收端用来源 rank 编号选择槽位。见 [`ncclCeAllGather()`](../../src/ce_coll.cc#L373-L419)。 |
| `AlltoAll` | 每个 rank。 | 按目标 rank 选择发送段，按来源 rank 选择目标接收槽。见 [`ncclCeAlltoAll()`](../../src/ce_coll.cc#L424-L474)。 |
| `Scatter` | `rootRank`，其他 rank 参与同步。 | `rootRank` 按目标 rank 选择不同发送段，写入各 rank 的接收缓冲区。见 [`ncclCeScatter()`](../../src/ce_coll.cc#L479-L534)。 |
| `Gather` | 每个 rank。 | 每个 rank 将自己的数据写入 `rootRank` 的接收缓冲区，目标槽由来源 rank 编号确定。见 [`ncclCeGather()`](../../src/ce_coll.cc#L539-L584)。 |

本文为对指定提交的静态源码分析。GPU 实际执行及性能未做实机测试。
