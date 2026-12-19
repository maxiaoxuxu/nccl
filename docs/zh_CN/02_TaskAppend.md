# NCCL 2.28.9 源码精读 02 · taskAppend() 怎样把一次通信变成待执行任务

本文以 [v2.28.9-1](https://github.com/maxiaoxuxu/nccl/tree/v2.28.9-1) 为准，已将本文引用的本分支 23 个源码文件逐一与该标签比对，内容一致。旧版采用 [maxiaoxuxu/nccl2.12.12.1 的 2.12.12-1 原始提交](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/makefiles/version.mk)。下文比较这两个快照，不推定 `taskAppend` 首次出现的版本。源码中的首字母是小写 `t`。

**先看一个现象。** 4 个 rank 调用一次 `ncclAlltoAll()`。暂停在 rank 1 的 `taskAppend()` 刚返回的位置，可能看到 4 个发送任务和 4 个接收任务，也可能只看到一个复制引擎集合任务。两者传输的数据相同。差别在于前者在入队时已按对端拆开，后者把计算各对端地址的工作留给了 `ncclCeAlltoAll()`。

**抓住一条主线。** 公开接口在主机栈上构造 `ncclInfo`。`taskAppend()` 读取本次参数，把之后仍要用的地址、数量和操作信息写进当前通信器的 `comm->planner`。最外层组结束时，NCCL 根据组内任务生成执行计划，再向 CUDA 流提交。普通多 rank 路径在追加时只记录应用缓冲区地址，不复制其中的数据。单 rank 集合有单独的执行捷径。

| 想看什么 | 直接阅读 |
| --- | --- |
| 旧版的哪个函数承担了这部分工作 | [1. 旧版对照](#old) |
| 谁调用谁、为什么没有显式分组也会走组结束 | [2. 接口和组深度](#entry) |
| 每种操作生成几个任务 | [3. 入口判断与任务数量](#dispatch) |
| 任务内存、队列和用户流归谁管 | [4. 公共准备](#planner) |
| AllReduce 的字节数、排序、算法和协议何时确定 | [5. 集合任务](#coll) |
| AlltoAll 的地址、收发轮次和通道掩码怎样计算 | [6. 点对点任务](#p2p) |
| 为什么两个计数都是 0 仍会启动 | [7. 复制引擎集合任务](#ce) |
| 谁读队列、生成设备工作、启动代理、释放任务 | [8. 从组结束到提交](#launch) |
| 如何检查推导 | [9. 混合组、断点和验证](#verify) |

<a id="old"></a>
## 1. 2.12.12 已经会保存任务，2.28.9 统一了入口和规划方式

先在两个版本中都打开 `src/enqueue.cc`，找到 `ncclEnqueueCheck()`。旧版优先判断当前有没有外层组，新版在内部建立一层组，再把操作交给 `taskAppend()`。

| 场景 | 2.12.12-1 | 2.28.9-1 |
| --- | --- | --- |
| 单独调用一次多 rank `ncclAllReduce` | `ncclAsyncMode() == false`。直接调用 `ncclSetupCollKernel()`，内部由 `computeColl()` 填工作和代理描述，再做主机准备、发射和记录事件 | 内部组开始，`taskAppend → collTaskAppend`。内部组结束时深度归零，开始准备任务 |
| 显式组内的集合操作 | `ncclAsyncColl()` 登记通信器，`ncclSaveAsyncColl()` 把整个 `ncclInfo` 复制到 `comm->asyncOps[asyncOpCount]` 并累加 `asyncTotalSize` | `ncclGroupCommJoin()` 登记通信器。普通集合转成 `ncclTaskColl`，按估算流量进入 `collSorter` |
| 直接 `ncclSend / ncclRecv` | 两个公开函数各自调用 `ncclGroupStart/End`。`ncclSaveP2p()` 按 peer 记录指针、字节数和预连接需求 | 两个公开函数都直接调用 `ncclEnqueueCheck()`，由内部组包住 `p2pTaskAppend()`，分别进入 `sendQueue / recvQueue` |
| 组尾消费 | `ncclGroupEnd()` 处理点对点调度，再调用 `ncclSetupAsyncKernels()` 处理暂存集合，随后准备和启动 | `groupLaunch()` 组织预连接、任务准备与注册，`doLaunches()` 组织计划并提交 |
| 同一通信器在组内使用多条用户流 | `checkSetStream()` 发现不同流会返回 `ncclInvalidUsage` | `ncclPlannerSetCapturingGraph()` 对用户流去重并检查图捕获，提交前后用事件汇合与分发 |

旧版源码可按 [Send/Recv 包装](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/collectives/sendrecv.cc#L11-L39) → [统一检查和分支](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L1324-L1388) → [保存两类操作](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L847-L897) → [组尾收发调度](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/group.cc#L210-L310) → [组尾集合和启动](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/group.cc#L332-L371) 阅读。另见 [流检查](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L626-L635)、[单次集合准备](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L699-L717) 和 [旧版组内聚合](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/enqueue.cc#L778-L844)。

再对比 [旧 ncclInfo](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/include/info.h#L27-L55) 和 [新 ncclInfo](../../src/include/info.h#L15-L31)。旧结构体中有 `opFull`、`algorithm`、`protocol`、`nChannels`、`nThreads`、`nstepsPerLoop`、`chunkSize` 等字段。新版 `ncclInfo` 到 `chunkSteps / sliceSteps` 就结束了。后续信息分散到 [任务和计划](../../src/include/comm.h#L191-L286)、[设备工作](../../src/enqueue.cc#L285-L343) 和 [切分时的局部变量及代理描述](../../src/enqueue.cc#L2021-L2136)。这解释了移植旧版阅读方法时为什么在 `info` 中找不到算法和分片结果。

注意旧版的 `isAsync` 在这里取自 [ncclAsyncMode()](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/04832308d0885226169b9376c1ba4f17b0cb6484/src/group.cc#L15-L25)，描述是否处在组内。新版 `comm->config.blocking` 控制主机如何推进组作业。CUDA 流上的数据何时完成又是另一件事。

<a id="entry"></a>
## 2. 从公开接口追到 taskAppend()

### 2.1 先区分直接函数调用和返回后的下一步

图中实线表示函数调用或条件分支，虚线表示前一个调用返回后，调用者执行下一步。以默认阻塞通信器、普通多 rank 操作为例。

```mermaid
flowchart TD
  A["ncclAllReduce 或 ncclAlltoAll"] --> B["ncclEnqueueCheck 读取 ncclInfo"]
  B --> C["ncclGroupStartInternal 增加组深度"]
  C -.-> D["检查通信器就绪状态和参数"]
  D -.-> E["taskAppend 分类并追加任务"]
  E -.-> F["回到 ncclEnqueueCheck 的 exit 路径"]
  F --> G["ncclGroupEndInternal 减少组深度"]
  G --> H{"深度为零且有工作并通过错误检查？"}
  H -->|是| I["groupLaunch 准备并提交"]
  H -->|仍在外层组内| J["返回调用方，保留已追加的任务"]
  H -->|空组或出错| K["无工作则返回，出错则清理"]
```

[公开接口](../../src/collectives.cc#L80-L216) → [ncclEnqueueCheck](../../src/enqueue.cc#L2620-L2663) → [taskAppend](../../src/enqueue.cc#L2548-L2618)。返回后由 [ncclGroupEndInternal](../../src/group.cc#L646-L746) 判断是否启动。`taskAppend()` 本身没有调用 `groupLaunch()`。

以一次调用为例，下段保留源码字段顺序，省去性能分析代码。

```cpp
// src/collectives.cc 中 ncclAllReduce() 的核心语句
struct ncclInfo info = { ncclFuncAllReduce, "AllReduce",
  sendbuff, recvbuff, count, datatype, op, 0, comm, stream,
  ALLREDUCE_CHUNKSTEPS, ALLREDUCE_SLICESTEPS };
return ncclEnqueueCheck(&info);
```

| `ncclInfo` 字段 | 值的来源及后续用途 |
| --- | --- |
| `coll / opName` | 枚举控制分支，字符串用于日志。`ncclBcast(buff, ...)` 先转调 `ncclBroadcast(buff, buff, ...)` |
| `sendbuff / recvbuff` | 应用传入的指针。直接收发有特殊约定，见第 6 节 |
| `count / datatype` | 数量按接口解释。AllGather 取每个 rank 的 `sendcount`，ReduceScatter 取 `recvcount`，AlltoAll 取每个对端的元素数 |
| `op / root` | 归约操作和根 rank。无根集合通常填 0，直接收发把 peer 放在 `root`，无归约的复制类接口常填 `ncclSum` 占位 |
| `comm / stream` | 决定把任务交给哪个通信器、登记哪条用户流 |
| `chunkSteps / sliceSteps` | 接口给出的步数参数。AllReduce 为 4 和 2，AlltoAll 为 1 和 1。最终采用的值还取决于算法和协议 |

来源见 [接口参数封装](../../src/collectives.cc#L88-L215)、[各操作步数宏](../../src/include/collectives.h#L16-L32) 和 [NCCL_STEPS = 8](../../src/include/device.h#L24)。

### 2.2 ncclEnqueueCheck() 按什么顺序执行

1. `CommCheck()` 校验通信器，已撤销的通信器也会提前返回。通过后执行 `ncclGroupStartInternal()`。
2. `ncclCommEnsureReady()` 检查是否可以通信。开启 `checkPointers` 时保存原设备，切换到 `comm->cudaDev`。
3. [ArgsCheck()](../../src/misc/argcheck.cc#L45-L85) 检查 `root`、类型和归约操作句柄，按配置检查设备指针。零元素集合在这一步之后才有机会提前返回。
4. 打印调用信息，执行 `taskAppend(info->comm, info)`。函数只在当前调用内使用局部 `info` 的地址。
5. 走 `exit`，按需恢复设备，用 `ncclGroupErrCheck(ret)` 记录错误并调用 `ncclGroupEndInternal()`。非阻塞模式还会查询异步状态。中途 `fail` 也跳到这个出口，组尾检查到错误会走清理路径。

### 2.3 为什么没有写 ncclGroupStart() 也能追加任务

`ncclGroupDepth` 是[线程局部变量](../../src/include/group.h#L74-L94)，`planner` 属于通信器。二者的作用范围不同。以下为成功路径，且每次调用都确实产生任务。

| 程序动作 | 组深度变化 | 本次追加和提交 |
| --- | --- | --- |
| 单独调用一次 AllReduce | 0 → 1 → 0 | 追加后内部组结束，随即推进本组 |
| 显式 `ncclGroupStart()` | 0 → 1 | 暂无任务 |
| 组内第一个 AllReduce | 1 → 2 → 1 | 追加任务 A，保留 |
| 组内第二个 AllReduce | 1 → 2 → 1 | 追加任务 B，与 A 一起保留 |
| 显式 `ncclGroupEnd()` | 1 → 0 | 可以看到 A、B 的类型和大小，再统一调度 |

关键语句是 [`if ((--ncclGroupDepth) > 0) goto exit;`](../../src/group.cc#L656-L671)。只有最外层退出才继续检查组错误和工作列表。若没有任何待办工作，就不会为了空组启动计划。

<a id="dispatch"></a>
## 3. taskAppend() 逐个分支判断

### 3.1 看源码时先固定判断顺序

以下图示为 [src/enqueue.cc 第 2548–2618 行](../../src/enqueue.cc#L2548-L2618) 的控制流。每条分支都在当前 rank 本地执行。

```mermaid
flowchart TD
  A["保存原始操作 collAPI"] --> B{"直接 Send 或 Recv？"}
  B -->|是| P["p2pTaskAppend 按对端和方向入队"]
  B -->|否| C{"count 为零？"}
  C -->|是| Z["成功返回，不建集合任务"]
  C -->|否| D["检查浮点 8 位归约能力，转换归约操作"]
  D -->|失败| X["返回错误"]
  D -->|成功| E{"只有一个 rank？"}
  E -->|是| F["ncclLaunchOneRank 处理本地操作"]
  E -->|否| G["查两个窗口和复制引擎支持列表"]
  G --> H{"全部复制引擎条件成立？"}
  H -->|是| I["ceCollTaskAppend 追加一个集合复制任务"]
  H -->|否| J{"AlltoAll、Gather 或 Scatter？"}
  J -->|是| K["按操作和根角色展开收发"]
  K --> P
  J -->|否| L["collTaskAppend 追加一个集合任务"]
```

| 源码位置 | 判断及原因 |
| --- | --- |
| [2549–2555](../../src/enqueue.cc#L2549-L2555) | 先存 `collAPI = info->coll`。直接 Send/Recv 先分流，故 `count == 0` 只丢弃空集合。零字节收发仍是需要匹配的任务 |
| [2557–2562](../../src/enqueue.cc#L2557-L2562) | `ncclFloat8e4m3 / ncclFloat8e5m2` 且 `minCompCap < 90` 时，AllGather、Broadcast、AlltoAll、Scatter、Gather 可继续，归约类返回 `ncclInvalidArgument` |
| [2564–2567](../../src/enqueue.cc#L2564-L2567) | `hostToDevRedOp()` 在当前调用时取得归约操作状态。用户在外层组结束前可能销毁操作句柄 |
| [2569–2571](../../src/enqueue.cc#L2569-L2571) | 单 rank 集合直接调用 `ncclLaunchOneRank()`，跳过后续三个追加函数 |
| [2573–2582](../../src/enqueue.cc#L2573-L2582) | 多 rank 非空集合先查窗口并判断整次集合能否走复制引擎 |
| [2583–2612](../../src/enqueue.cc#L2583-L2612) | 条件未通过，三个指定集合展开为收发，其余集合进入排序器 |

### 3.2 一次公开调用到底会产生多少个任务

设 `N = comm->nRanks > 1`。表中统计**一次调用在当前 rank 上、追加完成后、调度开始前**的通信任务，集合操作假设 `count > 0`。不计初始化作业、设备工作和代理操作。

| 公开操作 | 满足复制引擎集合条件 | 其他情况 | 后者的存放位置 |
| --- | --- | --- | --- |
| Send / Recv | 不做该检查 | 每次 1 个发送或接收 | `peers[peer]` 对应方向 |
| AllReduce、Reduce、ReduceScatter、Broadcast | 不支持 | 1 个 `ncclTaskColl` | `collSorter` |
| AllGather | 1 个 `ncclTaskColl` | 1 个 `ncclTaskColl` | `collSorter` |
| AlltoAll | 1 个 `ncclTaskColl` | 每个 rank 有 N 发和 N 收，共 2N | 每个 peer 两条队列，包括自身 |
| Gather | 1 个 `ncclTaskColl` | 根有 1 发和 N 收，其他 rank 各 1 发 | 所有人发给根，根逐个接收 |
| Scatter | 1 个 `ncclTaskColl` | 根有 N 发和 1 收，其他 rank 各 1 收 | 根逐个发送，所有人从根接收 |

复制引擎列中的任务统一进 `collCeTaskQueue`。特别注意 `AllGather` 与 `Gather`。前者在常规路径保留集合语义，后者在入口就拆成收发。`Broadcast` 在此版本的 [ncclCeImplemented()](../../src/ce_coll.cc#L82-L99) 支持列表之外。

### 3.3 hostToDevRedOp() 复制了什么

[转换函数](../../src/enqueue.cc#L2245-L2338) 在主机上生成 `ncclDevRedOpFull opDev`。名称中的 `Dev` 表示按设备端可用的格式描述操作。这一步并没有把应用数据传到 GPU。

| 传入值 | 生成的设备操作及附带信息 |
| --- | --- |
| `ncclSum / ncclProd` | `ncclDevSum / ncclDevProd` |
| `ncclMin / ncclMax` | `ncclDevMinMax`，结合数据类型符号位及最大、最小操作计算异或掩码 |
| 整数 `ncclAvg` | `ncclDevSumPostDiv`，保存 rank 数和符号信息，求和后做除法 |
| `ncclFloat32` 的 `ncclAvg` | `ncclDevPreMulSum`，4 个 rank 时标量为 `0.25f`，先乘再求和 |
| 用户创建的归约 | 还原操作索引、验证类型，复制 `user->opFull`。若 `scalarArgIsPtr` 为真，记录的是标量指针，不能据此提前释放标量存储 |

`collTaskAppend()` 和 `ceCollTaskAppend()` 将 `opHost / opDev` 写入任务。展开为收发的操作也经过了这一步，但 `ncclTaskP2p` 没有归约字段。直接 Send/Recv 在转换前已经分流。

单 rank 要继续读 [src/device/onerank.cu](../../src/device/onerank.cu#L48-L82)。当 `redOp.op != ncclDevPreMulSum`，源和目标不同才调用 `ncclCudaMemcpyAsync()`，地址相同直接返回。预乘求和分支会选择 `oneRankReduce` 并调用 `cudaLaunchKernel()`。因此即使没有追加任何任务，单 rank 也可能已经向用户流提交工作。

<a id="planner"></a>
## 4. 三个追加函数共用的通信器、内存和流

### 4.1 先看对象归属，再看入队

| 对象 | 谁创建或持有 | 解决的问题 |
| --- | --- | --- |
| `ncclInfo` | 公开接口的栈变量 | 描述本次调用。接口返回后不能继续引用它 |
| `ncclKernelPlanner` | [ncclComm::planner](../../src/include/comm.h#L603-L618) | 保存该通信器当前组的任务、流列表、中间工作和计划 |
| `ncclTaskColl / ncclTaskP2p` | 通信器的两类对象池 | 使任务描述跨越公开接口返回点。保存用户地址和元数据 |
| `ncclKernelPlan` | `ncclLaunchPrepare()` 从计划池取出 | 组织一次提交所需的内核或复制参数、通道、设备工作、代理队列及清理信息 |
| `ncclDevWorkColl / ncclDevWorkP2p` | 准备及调度期间生成 | 提供设备内核所需的地址、分片、协议等信息 |
| `ncclProxyOp` | 调度阶段按连接需要准备 | 描述主机代理要推进的工作。有些连接无需代理 |

[planner 的队列定义](../../src/include/comm.h#L368-L423) 和 [plan 的队列定义](../../src/include/comm.h#L252-L286) 都有 `collTaskQueue`。前者是待调度的集合任务，后者保存已编入特定计划的任务。调试时要看清指针前缀。

### 4.2 第一次加入组，为什么要先保留 peers

1. [初始化通信器时](../../src/init.cc#L1264-L1267)，在 `memPermanent` 中为 `p2pSchedule` 和 `planner.peers` 各分配 `nRanks` 项，随后 `ncclP2pSchedule()` 生成收发轮次表。
2. [ncclGroupCommJoin(comm, type)](../../src/include/group.h#L97-L124) 用 `groupNext[type] == reinterpret_cast<ncclComm*>(0x1)` 判断该类型是否尚未入组。第一次加入时将通信器挂到当前线程的对应列表，保持同一进程内相关通信器相邻，并执行 `ncclMemoryStackPush(&comm->memScoped)`。
3. 若类型是 `ncclGroupTaskTypeCollective`，先暂存 `planner.peers`，清零 `planner` 自身，再恢复指针。`peers` 指向独立数组。清零指针所在结构不会逐项清空外部数组，也不能把 `sendSeen / recvSeen` 理解成每组自动归零。正常调度会取走旧队列节点。
4. 同组同类型后续追加跳过这段初始化。否则第二笔调用会抹掉第一笔任务。直接 Send/Recv 也加入 `Collective` 这张组列表，具体任务仍进各 peer 的收发队列。
5. [ncclGroupCommLeave()](../../src/include/group.h#L134-L138) 恢复哨兵值，弹出临时内存作用域。任务本身有独立的对象池回收路径。

[对象池分配实现](../../src/include/utils.h#L309-L331) 先从空闲链表取对象，池空才向后备内存栈申请空间，然后清零对象。两个追加函数实际传入 `&comm->memPermanent` 作为后备，`memScoped` 则用于流节点、工作节点、复制计划参数等临时对象。**例如追加 256 KiB 的 AllReduce，池中取出的是一个固定结构大小的任务对象。应用早已分配的 256 KiB 仍由原指针指向。**

### 4.3 一组中每笔操作的 stream 保存到哪里

[ncclPlannerSetCapturingGraph()](../../src/enqueue.cc#L2340-L2366) 先看 `streamRecent`，命中最近流且已有列表时直接跳过。否则遍历 `planner->streams`，只对新流调用 `ncclCudaGetCapturingGraph()`。已有流时要求新流与之前的流都未捕获，或都由同一张 CUDA 图捕获。冲突返回 `ncclInvalidUsage`。新节点插到链表头。

例如先后传入 `s0、s1、s0`，两条流均未捕获。列表头为 `s1`，其后是 `s0`。第三次命中已有节点，只更新 `streamRecent`，不会移动节点。后续 [ncclLaunchPrepare()](../../src/enqueue.cc#L1493-L1503) 选链表头 `s1` 为 `launchStream` 并等待 `s0` 上的先前工作。[ncclLaunchFinish()](../../src/enqueue.cc#L1691-L1729) 在 `s1` 记录结束事件，`s0` 等待该事件。这样，任务结构无需逐条保存用户流。

普通集合和点对点追加还会登记性能分析事件，记录 `eActivationMask`、组及操作事件句柄。复制引擎追加在这里直接读取事件掩码。性能分析字段不决定该任务使用哪种传输。


<a id="coll"></a>
## 5. collTaskAppend() 怎样保存普通集合

### 5.1 用 256 KiB AllReduce 追踪字段

假设有 4 个 rank，每个 rank 调用 `ncclAllReduce(S, R, 65536, ncclFloat32, ncclSum, comm, stream)`。这一节假设后续也没有被对称内核选中。

[collTaskAppend()](../../src/enqueue.cc#L2453-L2495) 先入组、登记流和性能事件，再用 `ncclMemoryPoolAlloc<ncclTaskColl>()` 取出节点 `t`。下表按赋值顺序展示本次结果。

| 写入位置 | 示例值 | 之后谁使用 |
| --- | --- | --- |
| `t->func / sendbuff / recvbuff` | `ncclFuncAllReduce / S / R` | 操作分类、注册和设备工作生成 |
| `t->count / root / datatype` | `65536 / 0 / ncclFloat32` | 保留元素数和归约类型，每个元素 4 字节 |
| `t->trafficBytes` | `65536 × 4 × 2 = 524288`，即 512 KiB | 当前排序、后续聚合及通道负载估算 |
| `t->opHost / opDev.op` | `ncclSum / ncclDevSum` | 主机操作、设备操作分类及设备函数选择 |
| `t->chunkSteps / sliceSteps` | `4 / 2` | `calcCollChunking()` 在适用条件下使用 |
| `planner->nTasksColl` | 从 0 加到 1 | 跟踪还没调度的普通集合任务 |
| `planner->collSorter` | 插入 `t`，本例落在 48 号桶 | `ncclPrepareTasks()` 批量取出 |

此时 `planner->collTaskQueue` 仍可为空。即便调试器显示 `t->algorithm = 0`，也不能把对象池的清零值当成最终算法。选型结果在组尾写回。

### 5.2 count 何时变成字节数，trafficBytes 又是什么

只要 `func` 为 AllGather 或 Broadcast，任务执行 `t->count *= elementSize`、`t->datatype = ncclInt8`、`elementSize = 1`。这两类操作可以按字节搬运，原缓冲区内容不会发生数值类型转换。归约类要保留元素类型，才能正确执行加法等运算。

源码采用 `trafficBytes = t->count × elementSize × ncclFuncTrafficPerByte(func, N)`。下表令每次接口传入的数量都为 65536，类型为 `ncclFloat32`，`N = 4`。

| 操作 | 本 rank 接口数据范围 | 入队后 `count / datatype` | [流量系数](../../src/enqueue.cc#L86-L93) | 初始 `trafficBytes` |
| --- | --- | --- | --- | --- |
| AllReduce | 发、收各 256 KiB | 65536 / ncclFloat32 | 2 | 512 KiB |
| AllGather | 发 256 KiB，收 1 MiB | 262144 / ncclInt8 | N | 1 MiB |
| ReduceScatter | 发 1 MiB，收 256 KiB | 65536 / ncclFloat32 | N | 1 MiB |
| Broadcast | 根提供 256 KiB，各 rank 接收 256 KiB | 262144 / ncclInt8 | 1 | 256 KiB |
| Reduce | 各 rank 提供 256 KiB，根接收 256 KiB | 65536 / ncclFloat32 | 1 | 256 KiB |

AllReduce 的系数 2 是函数直接返回的估算值。它没有代入节点数、链路或环形算法的实际传输公式。应用的输入长度仍是 256 KiB。[getAlgoInfo()](../../src/enqueue.cc#L1918-L1949) 对单独这一笔使用 `elementSize × ncclFuncMaxSendRecvCount(...)`，即 256 KiB。[按通道计算分块](../../src/enqueue.cc#L650-L669) 也明确区分了全局字节数与估算流量。另外，选中低延迟协议 `NCCL_PROTO_LL` 后，[准备阶段还会把任务的 trafficBytes 乘 4](../../src/enqueue.cc#L414-L425)。

### 5.3 ncclTaskCollSorterInsert() 怎样找到 48 号桶

[排序器定义和插入](../../src/include/comm.h#L299-L358) 使用一个链表和 81 个桶的入口指针。[u32fpEncode()](../../src/include/bitops.h#L407-L417) 对大小进行近似编码，避免逐项比较。每个二次幂区间划分 4 档，桶内头插，整体按大小档位降序。它不保证每个字节大小都严格排序。

```cpp
// 对应 comm.h 的常量和计算，省略命名空间
BinCount = 1 + (30 - 10) * 4;                // 81
sizeKiB = min(1 GiB, trafficBytes) >> 10;    // 以 KiB 为单位，伪代码
bin = 80 - u32fpEncode(sizeKiB, 2);
```

对 512 KiB，`sizeKiB = 512 = 2^9`。编码函数取 `log2x = 9`、`exponent = 9 - (2 - 1) = 8`、`mantissa = (512 >> 7) & 3 = 0`，得到 `(8 << 2) | 0 = 32`。故桶号 `80 - 32 = 48`。超过 1 GiB 时只截断计算桶号的输入，不改任务的真实 `count`。

`bins[bin]` 保存指向该桶首节点的指针位置，可能是 `&head`，也可能是前一个节点的 `&next`。新桶若位于尾部就更新 `tail`，若插在中间就找到下一个非空桶并调整入口。最后两句 `x->next = *me->bins[bin]`、`*me->bins[bin] = x` 把新节点放在本桶最前面。这里源码中的 `x` 指任务节点。

### 5.4 为何要等到组结束再选算法

[`ncclPrepareTasks()`](../../src/enqueue.cc#L348-L438) 可以同时看到多次调用。下图的箭头表示任务流向。

```mermaid
flowchart TD
  A["collSorter 暂存集合任务"] --> B["ncclTaskCollSorterDequeueAll 取链表并重置排序器"]
  B --> C{"支持对称内存且该任务符合对称内核条件？"}
  C -->|是| D["选对称内核，进入 collSymTaskQueue"]
  C -->|否| E["按 func、opDev.op、datatype 分组"]
  E --> F["组内按相近大小构造临时 agg"]
  F --> G["getAlgoInfo 选算法、协议和资源上限"]
  G --> H["将结果写回每个原任务，按约束分桶"]
  H --> I["合并到 planner.collTaskQueue"]
```

1. 如果 `comm->symmetricSupport` 为真，先调用 [ncclMakeSymmetricTaskList()](../../src/scheduler/symmetric_sched.cc#L12-L107)。它另查两个窗口、对称标志和 `ncclSymkAvailable()`。选中的任务使 `nTasksColl--`，由 `ncclSymkPickKernel()` 确定内核，进入 `collSymTaskQueue`。这条路径仍运行 GPU 内核。
2. 剩余任务按 `(func, opDev.op, datatype)` 分类。索引为 `(func × ncclNumDevRedOps + opDev.op) × ncclNumTypes + datatype`。取出的链表大档在前，同类任务头插后小档在前。
3. 临时对象 `agg = *aggBeg` 累加相邻同类任务的 `count` 和 `trafficBytes`，精确条件为 `aggEnd->trafficBytes < 4 * aggBeg->trafficBytes`。比较基准始终是本批第一项，等于四倍就停止。
4. `getAlgoInfo()` 初始化并更新算法和协议的代价表，按需调用调优插件，再通过 `topoGetAlgoInfo()` 等逻辑决定配置。`ncclDevFuncId()` 生成函数索引。把 `algorithm / protocol / nMaxChannels / nWarps / devFuncId` 写回原任务。
5. 按 `isCollnet` 和 `isNvls` 进入 `collBins[2][2]`，依次合到 `planner->collTaskQueue`。这两个维度反映集合网络与 NVLink SHARP 卸载相关的调度约束。

**组内实例。** 三笔同类型求和 AllReduce 的输入依次为 256、512、1024 KiB。初始估算流量为 512、1024、2048 KiB。前两项合在一起选型，第三项正好等于 `4 × 512 KiB`，另起一批。第一批 `agg.count = 65536 + 131072 = 196608`，用于选型的输入为 768 KiB。最终仍有三个任务、三对独立地址。临时聚合没有拼接应用缓冲区。

### 5.5 chunk、slice 和代理步数在哪一步出现

在 [scheduleCollTasksToPlan()](../../src/enqueue.cc#L519-L558) 中，常规路径按计划空间和各类通道上限估计可容纳的任务，计算首、中、尾通道分到的 `countLo / countMid / countHi`，再按需要调用 [calcCollChunking()](../../src/enqueue.cc#L1979-L2028)。`nMaxChannels` 是上限，`task->nChannels` 才是该任务实际分配的通道数。

为说明算式，另设某个通道分到 16 MiB 的 AllReduce，有 4 个 rank，选择环形算法和 Simple 协议，`comm->buffSizes[NCCL_PROTO_SIMPLE] = 4 MiB`，无注册特例。常规首、中、尾分支给 `calcCollChunking()` 传入 `nChannels = 1`，表示这一次计算覆盖一个通道的数据。

| 计算项 | 代入结果 | 含义 |
| --- | --- | --- |
| `stepSize` | 4 MiB ÷ 8 = 512 KiB | 协议缓冲区一个步长 |
| `chunkSteps / sliceSteps` | 4 / 2 | 环形加 Simple 才沿用本例接口值，其余组合此处先取 1 / 1 |
| `chunkSize / sliceSize` | 2 MiB / 1 MiB | 一个块跨 4 个步长，每个切片跨 2 个步长 |
| `nstepsPerLoop` | `2 × (4 − 1) = 6` | `ncclPatternRingTwice` 每轮含归约分发 3 步及全收集 3 步 |
| `nchunksPerLoop` | 4 | 每轮按 rank 数覆盖 4 个块 |
| `loopSize / nLoops` | `1 × 4 × 2 MiB = 8 MiB`，共 2 轮 | 该通道覆盖 16 MiB 所需轮数 |
| `proxyOp->nsteps` | `6 × 2 × 4 = 48` | 代理描述所用的步长计数。是否真的提交代理操作还要检查连接 |

[模式与步数公式](../../src/enqueue.cc#L2092-L2136) 中，`ncclPatternRing` 用 `N−1`，`ncclPatternRingTwice` 才用 `2×(N−1)`。树、流水等分支有其他取值。低延迟协议与 128 字节低延迟协议还会调整有效载荷，[注册场景](../../src/enqueue.cc#L2156-L2187) 也可能覆盖部分参数。这里算出的 48 由一笔任务在调度时产生，追加时仍只有一个集合任务。


<a id="p2p"></a>
## 6. p2pTaskAppend() 怎样按对端拆分，再按轮次组合

### 6.1 直接 ncclSend() 为什么会读 recvbuff

先看 [ncclSend 与 ncclRecv 的实际封装](../../src/collectives.cc#L192-L216)。两者各自只有一个有效数据指针。`ncclSend()` 将 `info.sendbuff` 填为 `NULL`，将 `(void*)sendbuff` 填入 `info.recvbuff`。`ncclRecv()` 也把唯一的指针放进 `info.recvbuff`。所以 [第 2552 行](../../src/enqueue.cc#L2551-L2553) 可以统一读取 `info->recvbuff`，真实方向取决于 `info->coll`。

```cpp
// 保留参数顺序，以下是直接 Send / Recv 的调用
p2pTaskAppend(comm, info, info->coll, collAPI,
              (void*)info->recvbuff, info->count, info->datatype, info->root);
```

[函数体](../../src/enqueue.cc#L2369-L2451) 先算 `nBytes = count × ncclTypeSize(datatype)` 和 `isSendNotRecv = (coll == ncclFuncSend)`。加入组，设置 `info->coll = coll`，登记流和事件，再分配 `ncclTaskP2p`。

| 参数或字段 | 含义 | 一笔来自 AlltoAll 的发送 |
| --- | --- | --- |
| `coll → p2p->func` | 这一个子任务的实际方向 | `ncclFuncSend` |
| `collAPI → p2p->collAPI` | 最初是哪一个公开操作 | `ncclFuncAlltoAll` |
| `buff → p2p->buff` | 本 rank 这一段的起始地址 | `S + peer × B`，地址按字节计算 |
| `count / datatype / bytes` | 元素个数、元素类型和字节数 | 1024、ncclFloat32、4096 |
| `peer → p2p->root` | 本任务的对端 rank | 例如 2 |
| `p2p->next` | 队列内部下一节点 | 同一 peer 同一方向的下一笔任务 |

`info->coll` 会被子函数改写。因此入口先用局部变量 `collAPI` 保存最初的枚举，后续循环显式传入 Send 或 Recv。同一个 AlltoAll 的后续任务仍能保留原始操作名。拆分过程直接调用内部函数，不会递归调用公开 `ncclSend()` 或 `ncclRecv()`，也不会每拆一笔就增加一层组深度。

[队尾插入](../../src/include/utils.h#L345-L390) 后，`nTasksP2p` 加一，同时增加 `nTasksP2pSend` 或 `nTasksP2pRecv`。若先后向 peer 2 发送 A、B，`peers[2].sendQueue` 的头为 A、尾为 B。接收使用另一条队列。重复发送只可能省略预连接检查，两笔任务都保留。

### 6.2 例一 · 4 个 rank 的 AlltoAll，追踪 rank 1

设单机 4 个 rank，本地编号与全局编号相同，`count = 1024`，类型为 `ncclFloat32`，收发缓冲区分离，未走集合复制引擎。定义 `S_i`、`R_i` 为 rank i 的发送和接收缓冲区字节基址，`B = 1024 × 4 = 4096` 字节。每个 rank 的两个缓冲区各需 `4B = 16 KiB`。

[展开循环](../../src/enqueue.cc#L2585-L2589) 对每个 `r` 先追加发送、再追加接收。`(char*)` 使地址加法按字节计。以下记录的是 rank 1 自己的指针。

| 循环 `r` | 发给 r 的 `sendQueue` | 从 r 收的 `recvQueue` | 追加后累计发 / 收 |
| --- | --- | --- | --- |
| 0 | `S_1 + 0` | `R_1 + 0` | 1 / 1 |
| 1 | `S_1 + 4096` | `R_1 + 4096` | 2 / 2，包含自己 |
| 2 | `S_1 + 8192` | `R_1 + 8192` | 3 / 3 |
| 3 | `S_1 + 12288` | `R_1 + 12288` | 4 / 4 |

**发送按目标编号取段，接收按来源编号落段。** 例如 rank 1 发给 rank 2 的数据取自 `S_1 + 8192`。在 rank 2，来源为 1，接收地址是 `R_2 + 4096`。同一行的 `R_1 + 8192` 存的是反方向 rank 2 发给 rank 1 的数据。

```mermaid
flowchart TD
  A["rank 1 发送槽 2，偏移 8192"] -->|"向 rank 2 发送 4096 字节"| B["rank 2 接收槽 1，偏移 4096"]
  C["rank 2 发送槽 1，偏移 4096"] -->|"向 rank 1 发送 4096 字节"| D["rank 1 接收槽 2，偏移 8192"]
```

### 6.3 入队顺序与调度轮次为什么不同

[初始化的 ncclP2pSchedule()](../../src/init.cc#L768-L838) 先确定调度组大小，生成 `p2pSchedule[round]`。本例只有一个节点和一个调度组，`groupSize = 4`，`local = 1`。第 `delta` 轮发送给 `(1 + delta) % 4`，从 `(1 - delta + 4) % 4` 接收。多节点时还要先计算 `sendGroup / recvGroup`，再经 `localRankToRank` 转成全局编号，不能直接套用单节点式子。

另设 `p2pnChannels = 4`，`p2pnChannelsPerPeer = 2`。本例 [ncclP2pChannelBaseForRound()](../../src/include/channel.h#L19-L31) 反转轮次低两位得到 `base`，[ncclP2pChannelForPart()](../../src/include/device.h#L266-L274) 取 `(base + part) & (4 - 1)`。`part` 取 0、1。以下为候选通道，最终启用几个还要看消息长度。

| `round` | 发往 `sendRank` | 接自 `recvRank` | `base` | 本轮候选通道 | 轮次配对的本地地址 |
| --- | --- | --- | --- | --- | --- |
| 0 | 1 | 1 | 0 | 自身跳过预连接 | `S_1 + 4096` 和 `R_1 + 4096` |
| 1 | 2 | 0 | 2 | 2、3 | `S_1 + 8192` 和 `R_1 + 0` |
| 2 | 3 | 3 | 1 | 1、2 | `S_1 + 12288` 和 `R_1 + 12288` |
| 3 | 0 | 2 | 3 | 3、0 | `S_1 + 0` 和 `R_1 + 8192` |

这张表在两个时刻使用。**入队时**已知 peer 和方向，反查所属轮次，标记候选连接。**调度时**已知轮次，正查发送和接收的 peer，分别取两条队列的队首。两次使用同一张表，因而候选通道与实际调度能对应起来。

### 6.4 谁标记连接，谁真正建连

[第 2415–2448 行](../../src/enqueue.cc#L2415-L2448) 只为非自身对端处理预连接。以 rank 1 向 peer 2 发送为例，假设之前未标记任何连接。

1. `planner->peers[2].sendSeen` 为假，将它设为真。此标志属于通信器、对端和方向。接收方向另有 `recvSeen`。
2. 查找 `p2pSchedule[round].sendRank == 2` 得到第 1 轮，候选通道 2、3。
3. 分别检查 `comm->channels[channelId].peers[2]->send[1].hasSeen`。`[1]` 为点对点连接槽编号。多个拆分通信器可能共用连接，连接自身也需要去重。
4. 首次遇到时设置 `hasSeen = 1`、`p2pOnly = 1`，执行 `connectSend[2] |= 1UL << channelId`。两位合起来为 `(1 << 2) | (1 << 3) = 12`，十六进制 `0xC`。从 peer 2 接收在第 3 轮，故 `connectRecv[2] = 0x9`。自身的两个掩码保持为 0。
5. [ncclGroupCommPreconnect()](../../src/include/group.h#L126-L132) 将本通信器加入当前线程的待预连接列表。即便标记了多个通道，也只挂入一次。

```mermaid
flowchart TD
  A["p2pTaskAppend 写连接掩码"] --> B["ncclGroupCommPreconnect 登记通信器"]
  B -.-> C["最外层组结束，groupLaunch 构造预连接作业"]
  C --> D["asyncJobLaunch 执行作业"]
  D --> E["ncclP2PPreconnectFunc 选择设备"]
  E --> F["ncclTransportP2pSetup 读取掩码，连接槽为 1"]
  F --> G["selectTransport 按通道、方向和对端选择传输"]
```

见 [组尾创建作业](../../src/group.cc#L509-L537)、[预连接回调](../../src/group.cc#L135-L141)、[读取掩码和选择传输](../../src/transport.cc#L117-L173) 与 [清除掩码](../../src/transport.cc#L285-L295)。有些连接在[初始化时](../../src/init.cc#L1320-L1345)已做预连接。调试掩码应停在组尾处理之前。

`ncclTaskP2p` 描述点对点通信语义。实际连接可经 GPU 直接访问、共享内存或网络。是否经远程直接内存访问网络，要看 [selectTransport()](../../src/transport.cc#L14-L37) 及网络后端。任务数、通道掩码置位数都不能直接当作网卡队列对或内存注册数量。

### 6.5 谁从 sendQueue / recvQueue 取任务

[`scheduleP2pTasksToPlan()`](../../src/enqueue.cc#L1039-L1119) 在 `ncclLaunchPrepare()` 内运行。它逐轮读取收发队首，两个方向都空则跳过。队列中还有更多任务时可以再次遍历轮次。

- 自身收发必须配对，只出现一个方向就返回 `ncclInvalidUsage`。两端地址相同则直接出队并归还两个对象，`nTasksP2p -= 2`。地址不同则保留本地复制工作。
- 对非自身的某一轮，缺失方向用 `-1` 字节表示。存在的零字节任务保留 `0`。在 [通道分配](../../src/enqueue.cc#L891-L904) 中两者分别分到 0 和 1 个通道。
- `testBudget()` 检查计划是否还有空间。空间不足则保留未取走的节点，由后续计划继续。
- [addP2pToPlan()](../../src/enqueue.cc#L786-L935) 检查连接的协议缓冲区、消息阈值和网络属性，选择低延迟或 Simple 协议，按条件处理网络或进程间缓冲区注册，计算各方向的通道数，写入一份 `ncclDevWorkP2p`。
- 成功后，两个存在的节点从 peer 的队列移到 `plan->p2pTaskQueue`，相应计数递减。上例每轮两方向均存在，且自身地址不同，4 轮合计生成 4 份设备工作。8 个主机任务不要求启动 8 个内核。

### 6.6 例二 · Gather 和 Scatter 只有根 rank 循环

取 `N = 4`、`root = 2`、`B = 4096` 字节，走 [普通展开路径](../../src/enqueue.cc#L2590-L2609)。

| 操作 | rank 2 的行为 | rank 1 的行为 | 跨全部 rank 的任务总数 |
| --- | --- | --- | --- |
| Gather | 先将自己的 `S_2` 发给根 2，再按来源 r 接收到 `R_2 + r×B` | 从 `S_1` 发给 2，仅一笔 | 根 5 笔，加其他 3 笔，共 8 笔 |
| Scatter | 先按目标 r 从 `S_2 + r×B` 发出，再从自身接收到 `R_2` | 从 2 接收到 `R_1`，仅一笔 | 根 5 笔，加其他 3 笔，共 8 笔 |

若 Gather 的根输入已在 `R_2 + 2×B`，或 Scatter 的根接收地址正是 `S_2 + 2×B`，则调度阶段可以消掉对应的自身收发对。入口循环仍会生成这一对任务。

**扩展到 16 台 × 8 卡。** 若通信器含 128 个 rank，每卡一个 rank，NCCL 识别为 16 个节点，在 2.28.9 中 `nNodes == 1` 不成立。一次普通 AlltoAll 在每个 rank 追加 128 发、128 收，共 256 个任务。其中本地自身 2 个，同机其他 7 张卡合计 14 个，跨机 120 张卡合计 240 个。全通信器共 `128 × 256 = 32768` 个主机任务，发送和接收都被统计。若每个对端 4 KiB，本 rank 的发送缓冲区为 512 KiB，其中发往其他机器的有效数据为 `120 × 4 KiB = 480 KiB`。以上只描述应用层目标和任务数，具体链路及代理转发要继续看传输选择。


<a id="ce"></a>
## 7. ceCollTaskAppend() 怎样保留整次集合

### 7.1 所有条件必须同时成立

[入口判断](../../src/enqueue.cc#L2573-L2582) 先用 `ncclDevrFindWindow()` 检查发送、接收指针，再调用 `ncclCeImplemented()`。这里的 CE 指复制引擎（Copy Engine），CTA 指 CUDA 线程块（Cooperative Thread Array）。

| 条件 | 实际含义 |
| --- | --- |
| `comm->symmetricSupport` | [初始化赋值](../../src/init.cc#L1376-L1380) 要求 `isAllCudaP2p`、`ncclParamWinEnable()` 和 `ncclCuMemEnable()` 同时成立 |
| `comm->nNodes == 1` | 只检查该通信器在本版本中识别的节点数 |
| `sendWin && recvWin` | [查询已登记的窗口](../../src/dev_runtime.cc#L952-L964)，分别按指针所在地址范围查找。此函数不注册新窗口 |
| `sendWin->winFlags & recvWin->winFlags & NCCL_WIN_COLL_SYMMETRIC` 非零 | 两个窗口都具备集合对称标志 |
| `comm->config.CTAPolicy == NCCL_CTA_POLICY_ZERO` | 本次通信器使用零线程块策略，源码使用相等判断 |
| `ceImplemented` | [版本和操作检查](../../src/ce_coll.cc#L82-L99) 要求能读取 CUDA 驱动版本、版本值至少 12050，且操作为 AllGather、AlltoAll、Gather、Scatter 之一 |

所有 rank 都要以一致条件使用该路径。以 Gather 为例，非根 rank 的接收指针虽然不承接最终结果，此处仍查找它的窗口。在某个 rank 上缺少窗口只会影响该 rank 的本地判断，这段代码没有跨 rank 协商统一回退。还要区分准入失败和执行失败。选中后如果 `ceCollTaskAppend()` 返回错误，`NCCLCHECK` 会将错误向上传递。

### 7.2 为什么第一次进入可能看见两个队列

[ceCollTaskAppend()](../../src/enqueue.cc#L2497-L2543) 同时处理同步资源和本次数据操作。

| 对象 | 何时追加、存到哪里 | 谁消费 |
| --- | --- | --- |
| `ncclCeInitTask` | `baseUCSymReadyPtr == NULL` 且 `ceInitTaskQueue` 为空时，用 `ncclCalloc` 建一个节点，写入 `comm`，挂在 `comm->ceInitTaskQueue`，加入 `ncclGroupTaskTypeSymRegister` | [ncclCommGroupRegisterSymmetric()](../../src/group.cc#L223-L251) 出队、调用 `ncclCeInit()` 再释放 |
| `ncclTaskColl` | 每次选中都加入 `ncclGroupTaskTypeCollective`，登记流，从集合对象池取任务，额外保存 `sendWin / recvWin`，挂到 `planner->collCeTaskQueue` | [ncclLaunchPrepare()](../../src/enqueue.cc#L1438-L1454) 逐个转成复制计划 |

[`ncclCeInit()`](../../src/ce_coll.cc#L23-L47) 为就绪与完成信号申请并注册对称内存，请求大小为 `2 × alignUp(N × sizeof(uint32_t), 16)`。4 个 rank 对应 32 字节的同步区请求，和用户 16 KiB 的 AlltoAll 发送区用途不同。连续追加多笔时，待初始化队列判空能避免重复登记。

**这个函数没有增加 `nTasksColl`，也没有调用 `ncclTaskCollSorterInsert()`。** 所以单独一次复制引擎 AlltoAll 可以同时满足 `nTasksColl == 0`、`nTasksP2p == 0`、`collCeTaskQueue` 非空。[计划循环](../../src/enqueue.cc#L1424-L1427) 会单独检查该队列。

### 7.3 同一笔 AlltoAll，地址计算推迟到哪里

继续用第 6 节 rank 1 的例子，设所有复制引擎条件满足。

1. `ceCollTaskAppend()` 保留原来的 `count = 1024`、`datatype = ncclFloat32`、两块缓冲区基址和窗口。此时尚未生成各目标的单笔地址。
2. `ncclLaunchPrepare()` 设置 `plan->isCeColl = true`，将 `rootRank / nElts / eltSize / sendBuff / recvBuff / func / sendWin / recvWin` 写入 `plan->ceCollArgs`，计划入队，原任务出队并归还对象池。
3. `doLaunches()` 取得计划，再调用 [ncclLaunchCeColl()](../../src/ce_coll.cc#L589-L609)，根据 `func` 分派给 [ncclCeAlltoAll()](../../src/ce_coll.cc#L424-L470)。
4. 此时才计算 `chunkBytes = 1024 × 4 = 4096`。`dstRank = (1 + r) % 4`，目标按 1、2、3、0 枚举。发往 2 时源为 `S_1 + 8192`，先由 `R_1 + 4096` 算出窗口内偏移，再通过 `ncclDevrGetLsaRankPtr()` 得到 rank 2 上对应的目标地址。在对称布局下即 `R_2 + 4096`。
5. 前后调用 `ncclMemOpSync()` 组织同步，中间由 [ncclCeLaunchBatchOps()](../../src/ce_coll.cc#L274-L364) 提交复制。图捕获时逐笔使用 `cudaMemcpyAsync()`。非捕获且编译时运行库版本和驱动版本都至少为 12080 时走批量接口分支，其他情况走逐笔分支。

| rank 1 上的观察点 | 普通展开 | 集合复制引擎 |
| --- | --- | --- |
| `taskAppend()` 返回 | 8 个 `ncclTaskP2p` | 1 个 `ncclTaskColl`，首次可能另有初始化作业 |
| 计算目标粒度的时刻 | 入口按 r 算本地收发地址，计划阶段按轮次配对 | 执行 `ncclCeAlltoAll()` 时为各目标算出可访问地址 |
| 本例提交内容 | 4 份点对点设备工作，按计划启动内核 | 1 个复制计划，包含 4 个逻辑复制项 |
| rank 1 发给 rank 2 | `S_1 + 8192` 到 `R_2 + 4096` | 同样的数据范围 |

集合级选择与 `NCCL_P2P_USE_CUDA_MEMCPY` 控制的连接搬运属于不同层级。后一种情况下入口仍可能生成 8 个收发任务。对照阅读 [第 01 章 · 复制引擎集合通信](01_Copy_Engine_Collectives.md#ce-two-copy-entrypoints)。

<a id="launch"></a>
## 8. 组结束后，谁把任务变成设备工作和执行计划

### 8.1 按调用者展开 groupLaunch()

[`ncclGroupEndInternal()`](../../src/group.cc#L692-L746) 把线程局部的通信器列表、预连接列表和异步作业交给 `groupJob`。阻塞模式在调用线程执行 `groupLaunch()`。非阻塞模式设置 `ncclInProgress`，创建线程，由 `ncclAsyncJobMain → groupLaunchNonBlocking → groupLaunch` 推进。以下按实际执行的正常路径说明，省略模拟模式和错误出口。

| 顺序 | 调用者及调用对象 | 读什么、写什么 |
| --- | --- | --- |
| 1 | `groupLaunch → asyncJobLaunch`，执行 `ncclP2PPreconnectFunc` | [处理点对点预连接](../../src/group.cc#L517-L537)，读取此前标记的通信器和掩码 |
| 2 | `groupLaunch → asyncJobLaunch`，执行 `ncclCommGroupRegisterSymmetric` | [处理对称注册类作业](../../src/group.cc#L539-L569)，包括第一次复制引擎初始化 |
| 3 | `groupLaunch → ncclPrepareTasksAndCollPreconnect` | [逐组处理相关通信器](../../src/group.cc#L572-L593)，准备集合任务并按算法需求建连 |
| 4 | `groupLaunch → ncclTasksRegAndEnqueue` | [逐通信器处理](../../src/group.cc#L595-L602)，为普通集合准备与任务顺序匹配的 `collWorkQueue` |
| 5 | `groupLaunch → doLaunches` | [非模拟模式才提交](../../src/group.cc#L604-L606)。先调用 `ncclLaunchPrepare`，再逐计划选择启动函数 |
| 6 | `groupLaunch → ncclGroupCommLeave` | [离开当前组](../../src/group.cc#L609-L633)，恢复组成员状态和临时内存作用域 |

第 3 步有两条调用链，调试时可能在不同线程停住。

- [`ncclParamSingleProcMemRegEnable()` 关闭](../../src/group.cc#L466-L506)时，直接调用 `ncclPrepareTasks()`，若 `cuMemSupport && needConnect` 则安排 `ncclCollPreconnectFunc`。
- 开启时先创建作业，[ncclPrepareTasksAndCollPreconnectFunc()](../../src/group.cc#L189-L200) 里调用 `ncclPrepareTasks()`，并按条件调用 `ncclCollPreconnect()`。[asyncJobLaunch()](../../src/group.cc#L399-L428) 对单个作业可直接执行，多个作业才会创建相应线程。

### 8.2 先匹配任务和工作，再组合计划

```mermaid
flowchart TD
  A["ncclLaunchPrepare 反复取待办任务"] --> B{"collCeTaskQueue 非空？"}
  B -->|是| C["复制一个任务的参数，生成一个复制计划"]
  B -->|否| D{"collSymTaskQueue 非空？"}
  D -->|是| E["ncclSymmetricTaskScheduler 组织对称内核计划"]
  D -->|否| F["有普通集合时先调用 scheduleCollTasksToPlan"]
  F --> G{"普通集合已取完且还有收发？"}
  G -->|是| H["scheduleP2pTasksToPlan 按轮次取队首"]
  G -->|否| I["finishPlan 整理内核参数和批次"]
  H --> I
  E --> I
  I -->|有工作| J["加入 planQueue"]
  C --> J
  J --> K{"仍有待办任务？"}
  K -->|有| A
  K -->|无| L["返回 doLaunches 逐计划提交"]
```

[`ncclTasksRegAndEnqueue()`](../../src/enqueue.cc#L285-L343) 读 `collTaskQueue`，并不负责把所有任务再次放入 `planner`。普通集合按需调用 `ncclRegisterCollBuffers()`，填写 `sendbuff / recvbuff / root / nWarps / redOpArg` 等字段，封装为 `ncclDevWorkColl` 或带注册信息的 `ncclDevWorkCollReg`。NVLink SHARP 相关算法的工作节点已在 [ncclPrepareTasks() 后半段](../../src/enqueue.cc#L440-L505) 创建，此处从 `tmpCollWorkQueue` 取出。最终每个普通任务在 `collWorkQueue` 都有对应工作节点。

进入 [ncclLaunchPrepare()](../../src/enqueue.cc#L1417-L1491) 后按上图优先级构造计划。普通集合与收发可以共用一个计划，但要先取完普通集合。源码说明，不同 rank 的收发量可能不同，先放收发会让各 rank 在不同位置用完计划空间，进而使集合通道分配出现分歧。

[`testBudget()`](../../src/enqueue.cc#L275-L283) 检查两种容纳方式。一种是批次和工作描述都能放入内核参数，另一种是批次能放入参数且工作描述能放入外部存储。普通非持久计划的外部预算为 `workFifoBytes / 2`。这里的预算只计算**描述符大小**，用户张量占用的显存另算。空间不足就结束本计划，下一轮接着取。

[`scheduleCollTasksToPlan()` 末尾](../../src/enqueue.cc#L765-L775) 同时弹出任务和设备工作两个队首，把它们转移到 `plan->collTaskQueue`、`plan->workQueue`。点对点则在 `addP2pToPlan()` 中现场生成设备工作。两条路径在计划中都保留主机任务和设备工作各自的用途。

### 8.3 从 plan 到设备端，GPU 最终读到什么

[`finishPlan()`](../../src/enqueue.cc#L182-L257) 为普通计划安排每个通道的工作批次，尽量把工作描述放进内核参数，必要时用先进先出工作缓冲区或图捕获用的持久存储。最后设置 `planner->unlaunchedPlansHead` 指向计划链表头。

[`doLaunches()`](../../src/group.cc#L259-L321) 才是下面几次调用的共同调用者。

1. `ncclLaunchKernelBefore_NoUncapturedCuda() → uploadWork()`。[uploadWork()](../../src/enqueue.cc#L1151-L1187) 对复制引擎计划和专用对称内核计划直接返回，常规计划则按存储类型写入工作描述。
2. 若 `plan->isCeColl`，调用 `ncclLaunchCeColl()`。否则调用 [ncclLaunchKernel()](../../src/enqueue.cc#L1565-L1664)，通过 `cuLaunchKernelEx()` 或 `cuLaunchKernel()` 提交。专用对称内核设置的是 [isSymColl、kernelFn 和线程数](../../src/scheduler/symmetric_sched.cc#L109-L139)，仍走内核提交。
3. `ncclLaunchKernelAfter_NoCuda()` 处理未通过主机回调提交的计划工作。全部计划完成提交后，`ncclLaunchFinish()` 组织流间依赖。

常规设备端入口见 [ncclKernelMain()](../../src/device/common.h#L331-L416)。它调用 [loadWorkBatchToShmem()](../../src/device/common.h#L130-L240)，按工作存储方式从内核参数或 `workBuf` 装入共享内存，根据函数编号运行特化实现或查设备函数表。GPU 不沿 CPU 上的 `planner.peers` 链表查找应用指针。

| 路径 | 设备端继续读哪里 | 字段怎样被使用 |
| --- | --- | --- |
| 环形 AllReduce | [RunWorkBatch](../../src/device/common.h#L265-L296) → [runRing](../../src/device/all_reduce.h#L13-L82) | `ncclCollCbdPart()` 取本通道偏移与数量，`work->sendbuff / recvbuff` 传给通信原语，再执行发送、归约和转发 |
| 点对点收发 | [按通道计算分段](../../src/device/sendrecv.h#L49-L87) → [实际收发](../../src/device/sendrecv.h#L139-L172) | 自身且地址不同走 `reduceCopy()`，其他方向按协议调用 `runSend()` 或 `runRecv()` |
| 集合复制引擎 | [主机分派](../../src/ce_coll.cc#L589-L609) | 使用 `ceCollArgs` 提交复制与同步，不经过上面两类常规设备工作 |

### 8.4 主机代理在哪一步参与

普通调度时 [addProxyOpIfNeeded()](../../src/enqueue.cc#L99-L108) 用 `ncclProxySaveOp(comm, op, &needed)` 询问是否需要代理。[SaveProxy()](../../src/proxy.cc#L565-L590) 检查连接的 `proxyProgress`，需要时才把描述保存到临时通道代理队列。`finishPlan()` 再合入 `plan->proxyOpQueue`。性能分析插件也可产生额外代理操作。

[hostStreamPlanTask()](../../src/enqueue.cc#L1307-L1330) 看到非空代理队列才调用 `uploadProxyOps()` 和 `ncclProxyStart()`。此时 [ncclProxySaveOp(comm, op, nullptr)](../../src/enqueue.cc#L1265-L1305) 进入实际保存路径。该主机任务有两种触发方式。

- 需要回调时，[ncclLaunchPrepare()](../../src/enqueue.cc#L1519-L1539) 通过 `cudaLaunchHostFunc()` 安排 `hostStreamPlanCallback()`，调用流等待相关主机流工作。
- 否则，[ncclLaunchKernelAfter_NoCuda()](../../src/enqueue.cc#L1666-L1672) 直接调用 `hostStreamPlanTask()`。

因此不能把所有代理工作都画成在 GPU 内核执行完之后才启动。也不要把 `taskAppend()` 中的 `ncclTaskP2p` 与代理提交阶段的 `ncclProxyOp` 视为同一个节点。

### 8.5 什么时候释放任务

| 对象 | 正常路径的回收时刻 |
| --- | --- |
| 复制引擎集合任务 | [复制完计划参数后](../../src/enqueue.cc#L1438-L1454)立即归还集合任务池 |
| 专用对称内核任务 | [对称调度器](../../src/scheduler/symmetric_sched.cc#L157-L212) 将参数写入专用工作后归还 |
| 自身同地址的收发对 | [取队首并确认可省略时](../../src/enqueue.cc#L1083-L1092)归还两个点对点任务 |
| 普通计划保留的集合、点对点任务和代理描述 | [reclaimPlan()](../../src/enqueue.cc#L1333-L1383) 分别归还对应池。非持久计划通过回调队列发起回收，图捕获计划另有 [persistentDestructor()](../../src/enqueue.cc#L1386-L1403) |
| 组内临时作用域 | `ncclGroupCommLeave()` 弹栈。发生错误时另看 [groupCleanup()](../../src/group.cc#L340-L383)，它还会清除掩码并重置外部 peer 数组 |

任务对象回收只表示 NCCL 不再需要该主机描述。应用缓冲区必须遵守用户流的完成顺序。[公开接口注释](../../src/nccl.h.in#L537-L541) 明确区分已入流和已完成。


<a id="verify"></a>
## 9. 跟一组混合调用，检查自己的理解

### 9.1 在同一个 rank 上观察三次追加

假设 4 个 rank 都执行下面的片段，使用同一通信器，每个 rank 的三对应用缓冲区彼此独立，按各接口大小预先分配。使用未注册对称窗口的普通缓冲区，排除复制引擎集合和专用对称内核。示例省略错误处理。

```cpp
ncclGroupStart();
ncclAllReduce(arIn, arOut, 65536, ncclFloat32, ncclSum, comm, stream);
ncclAlltoAll(a2aIn, a2aOut, 1024, ncclFloat32, comm, stream);
ncclAllGather(agIn, agOut, 1024, ncclFloat32, comm, stream);
ncclGroupEnd();
```

| 在哪里暂停 | `nTasksColl` | `nTasksP2p` | 此时能观察到什么 |
| --- | ---: | ---: | --- |
| 第一次 `taskAppend` 返回 | 1 | 0 | `collSorter` 中有估算流量 512 KiB 的 AllReduce，桶号 48 |
| 第二次返回 | 1 | 8 | AlltoAll 已拆成 4 发 4 收，原普通集合任务仍在 |
| 第三次返回 | 2 | 8 | AllGather 按 4096 个字节入队，估算流量 16 KiB，桶号 68 |
| `ncclPrepareTasks` 取完排序器并处理完常规任务 | 2 | 8 | 排序器已空，`planner.collTaskQueue` 有两项，两种操作不能合成同一个选型批次 |
| `ncclTasksRegAndEnqueue` 返回 | 2 | 8 | `collWorkQueue` 有两份对应工作，收发任务还在 peer 队列 |
| `ncclLaunchPrepare` 正常取完任务 | 0 | 0 | 观察 `planQueue` 及各计划的 `workQueue`。计数归零说明已取走，无法证明传输完成 |

本例总计 3 次公开通信调用、10 个主机通信任务。按第 6 节非原地收发配对后有 2 份集合工作、4 份点对点工作。究竟启动几个内核，要检查计划空间、调度约束和实际生成的 `planQueue`。对普通内核，[启动时](../../src/enqueue.cc#L1565-L1579) `grid.x = countOneBits(plan->channelMask)`，`block.x = plan->threadPerBlock`。故 10 个主机任务也不能直接换算成 10 个线程块。

### 9.2 建议断点

使用带调试符号的本分支构建时，可按下表逐项核对。内联或优化可能影响可停位置。优先在一个 rank 的进程中观察，其他参与者仍需执行匹配调用。

| 断点 | 查看字段 | 可以回答的问题 |
| --- | --- | --- |
| [enqueue.cc:2650](../../src/enqueue.cc#L2650) | `*info`、`ncclGroupDepth` | 本次接口传了什么，有无显式外层组 |
| [enqueue.cc:2580](../../src/enqueue.cc#L2580) | `sendWin`、`recvWin`、`ceImplemented`、`comm->nNodes`、`comm->config.CTAPolicy` | 是否选择集合复制引擎 |
| [enqueue.cc:2491](../../src/enqueue.cc#L2491) | `*t`、`t->trafficBytes` | 正要插入哪一个普通集合任务 |
| [enqueue.cc:2416](../../src/enqueue.cc#L2416) | `peer`、`*p2p`、`planner->nTasksP2p` | 子任务实际方向、原始操作、地址和累计数 |
| [enqueue.cc:2435](../../src/enqueue.cc#L2435) | `round`、`base`、`channelId`、`comm->connectSend[peer]` | 本次将置位哪个通道，单步后再看掩码 |
| [enqueue.cc:2540](../../src/enqueue.cc#L2540) | `t->sendWin`、`t->recvWin`、`planner->collCeTaskQueue` | 复制引擎任务准备进哪个队列 |
| [group.cc:669](../../src/group.cc#L669) | `ncclGroupDepth` | 这次退出是否会触发最外层提交 |
| [enqueue.cc:399](../../src/enqueue.cc#L399) | `agg`、`aggBeg`、`aggEnd` | 普通集合哪些任务一起选型，单步后看算法和协议 |
| [enqueue.cc:1098](../../src/enqueue.cc#L1098) | `round`、`sendRank`、`recvRank`、`sendBuff`、`recvBuff` | 哪一发和哪一收合成一份设备工作 |
| [group.cc:306](../../src/group.cc#L306) | `plan->isCeColl`、`plan->isSymColl`、`plan->channelMask`、`plan->workBytes` | 最终执行哪个分支 |

### 9.3 验证范围

入队阶段做了独立主机侧验证。从本分支提取 `taskAppend`、三个追加函数、`ncclPlannerSetCapturingGraph`、`ncclGroupCommJoin`、`ncclP2pSchedule`、通道映射、排序器、队列插入以及 `ncclCeImplemented` 等原函数，在简化通信器上用 C++17 编译运行。CUDA 驱动版本、窗口查询、图捕获状态、内存分配、归约转换、性能分析及单 rank 执行由测试替身提供。以下断言通过。

| 测试输入 | 观察结果 |
| --- | --- |
| 4 rank 普通 AlltoAll，查看 rank 1 | 8 个任务，4 组地址偏移正确。对端 2 的发送掩码为 12，接收掩码为 9 |
| 4 rank 的 Gather / Scatter，分别取根和非根 | 根 5 笔、非根 1 笔，方向符合第 6 节 |
| 4 种受支持操作连续走复制引擎 | 两个普通计数均为 0，初始化作业只有 1 个。模拟驱动值降为 12040 后，AlltoAll 按收发展开 |
| 空集合、零字节发送、单 rank 集合、低于 90 的 8 位浮点归约 | 分别观察到无任务、保留收发任务、命中本地调用、参数错误 |
| 添加两条未捕获流，再引入捕获状态冲突的流 | 前两条被登记，冲突返回 `ncclInvalidUsage` |
| 本节混合追加顺序 | 两个计数依次为 `(1,0) → (1,8) → (2,8)`，排序桶号 48、68，取链后排序器清空 |
| 16 节点共 128 rank 的普通 AlltoAll | 模拟一个 rank 得到 128 发、128 收 |

以上测试止于主机任务追加和排序器取链。组尾选型、注册、设备工作数量和分片案例依据对应源码与所列假设推导。未运行真实多卡通信，未测量硬件链路、内核数量或性能。

**读完后可以用三个问题定位代码。** 想知道一笔调用拆成什么，先看 `taskAppend()`。想知道普通集合为什么选了某个算法，跟到 `ncclPrepareTasks()`。想知道实际提交多少计划、哪些通道参与以及 GPU 从哪里取数据，继续看 `ncclLaunchPrepare()`、`doLaunches()` 和设备端 `ncclKernelMain()`。

