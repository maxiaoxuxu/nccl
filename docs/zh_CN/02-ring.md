# 五种 Ring 的传输顺序与用户缓冲区地址

设环顺序 `0 → 1 → 2 → 3 → 0`，每个位置同时从 prev 收、向 next 发。实际顺序由每个 channel 的拓扑决定。初始化以 rank 0 为参照计算 `ring->index`，同时生成以本 rank 开头的 `ring->userRanks[]`。例如环为 `0 → 2 → 1 → 3 → 0` 时，全局 rank 2 的环位置是 1，它看到的 userRanks 为 [2,1,3,0]。下图列名均为**环位置**。[环顺序初始化](../../src/init.cc#L989)

![四个位置逐阶段处理的块](figures/ring.svg)

## AllReduce 的七次原语与六轮传输

当前 channel 的一个 loop 有四个连续区间，用设备变量 `chunk = 0, 1, 2, 3` 标识。以位置 0 为例，追踪本 GPU 的输入、接收和输出。

|该位置的原语顺序|块|数据从哪里来、到哪里去|
|---|---|---|
|directSend|`chunk = 3`|取本地输入 `chunk = 3`，发向位置 1|
|directRecvReduceDirectSend|`chunk = 2`|从位置 3 收到其输入，和本地输入 `chunk = 2` 相加，发给 1|
|directRecvReduceDirectSend|`chunk = 1`|收到包含位置 2、3 的部分和，再加本地 `chunk = 1`，发给 1|
|directRecvReduceCopyDirectSend|`chunk = 0`|收到位置 1、2、3 的部分和，加本地 `chunk = 0`；执行 postOp、写本地输出并立即转发|
|directRecvCopyDirectSend|`chunk = 3`|收到完整 `chunk = 3`，写本地输出并转发|
|directRecvCopyDirectSend|`chunk = 2`|收到完整 `chunk = 2`，写本地输出并转发|
|directRecv|`chunk = 1`|收到最后一块 `chunk = 1`，写回本地输出|

同一块 **`chunk = 0`** 的归约路线为 1 发、2 加、3 加、0 加并存，分发路线为 0 发、1 存并发、2 存并发、3 存。图中各行是本地调用次序，邻居前一个调用发出的数据供后一个调用接收。完成归约和首次分发在同一原语融合，所以四个 rank 的本地原语调用为 7 次，单条边发出 6 份 chunk 数据。对一般 `nranks >= 2`，发送次数为 `2 × (nranks − 1)`。源码中的 `modRanks` 只需减一次 `nranks`，因为调用处保证入参范围。环跨多圈时，原语顺序重复而 `elemOffset` 已前移。[runRing](../../src/device/all_reduce.h#L14) · [RingTwice 的代理配置](../../src/enqueue/enqueue.cc#L2467)

以整数求和检验输出：若 rank r 输入的第 i 个值为 `100r+i`，则四个 rank 输出的第 i 项均为 `600+4i`。分块改变的是传输顺序，元素 i 的所有贡献最终仍在同一 i 上归约。

## 同一条环上，五种操作的地址有什么差别

![三类用户缓冲布局](figures/five.svg)

`nranks` 是参与 rank 数，`count` 是 API 的元素个数，`dataOffset` 是 AllGather 和 ReduceScatter 的段内地址。AllGather 与普通 Broadcast 会把任务转换成 int8 并相应扩大内部 `count`，设备地址使用同一单位。

|操作|每 rank 的有效输入 → 输出|块如何经过节点|源码|
|---|---|---|---|
|AllReduce|count → count|每圈按环位置分 nranks 个 chunk。负责位置得到最终归约块后写回并转发，所有输出都有全部块|[all_reduce.h](../../src/device/all_reduce.h#L33)|
|AllGather|count → nranks × count|起点读本地 `dataOffset`。目的槽取全局 `rankDest`，写 `dataOffset + rankDest × count`。原地时本地贡献已在正确槽，只需发；非原地普通路径还复制自己的段|[all_gather.h](../../src/device/all_gather.h#L46)|
|ReduceScatter|nranks × count → count|每一跳从本地长输入的 `dataOffset + rankDest × count` 取对应贡献；最后本 rank 把完整归约写进短输出 `dataOffset`|[reduce_scatter.h](../../src/device/reduce_scatter.h#L34)|
|Broadcast|root count → 全部 rank 各 count|root 从源缓冲开始发，各中间节点复制转发；`nextRank==root` 的节点收下最后一跳|[broadcast.h](../../src/device/broadcast.h#L39)|
|Reduce|各 count → root count|root 之后的节点首先发送，中间节点接收、归约并转发，root 的 recvReduceCopy 结束链条并写结果|[reduce.h](../../src/device/reduce.h#L34)|

例如两个 rank 的 AllGather 输入分别为 [10,11] 和 [20,21]，两个输出都是 [10,11,20,21]。ReduceScatter(sum) 若输入分别为 [1,2,3,4]、[10,20,30,40] 且 recvcount=2，rank 0 得 [11,22]，rank 1 得 [33,44]。全局 rank 槽决定 API 可见的顺序，即使设备上的实际环被重排也是如此。

四卡 Tree 的父子关系及同下标归约过程见[双树专题](07-tree-allreduce.md)。

<a id="rank-addresses"></a>

## 非顺序四卡环的逐跳地址

取单个 channel 的环 **0 → 2 → 1 → 3 → 0**。观察全局 rank 2，它的前驱是 0，后继是 1，本地旋转后的 `ring->userRanks[] = {2,1,3,0}`。AllReduce 所用的 `ring->index` 是相对 rank 0 的环位置，这里为 1。AllGather、ReduceScatter 按全局 rank 编号排用户缓冲区，其他 rank 走不同的本地轮次，最终布局一致。[环索引初始化](../../src/init.cc#L1000) · [AllReduce 取环位置](../../src/device/all_reduce.h#L14) · [AllGather 取全局编号](../../src/device/all_gather.h#L16)

![固定同一条环，AllGather 的输出槽和 ReduceScatter 的输入槽互为方向](figures/collective-addresses.svg)

<a id="ring-address-example"></a>

### 先固定一个可以核对的元素

令每个 rank 的输入为 `S_r[k] = 100*r + k`，选择 SUM，每个 rank 的 API `count = 4`，观察段内元素下标 1。下文地址写作 FP32 下标，例如下标 9 对应指针基址加 36 字节。AllGather、Broadcast 在 host 把任务换成 int8 并换算 count，故下表的 FP32 地址还原到这两种实际设备 work 时须乘 4。观察单个元素不要求运行时把四个元素切成四条消息。[任务归一化](../../src/enqueue/enqueue.cc#L2999)

|操作|rank 2 从哪个用户缓冲区读|它自己的 recvbuff 能读到什么|
|---|---|---|
|Broadcast，root=1|消费上游传来的 root 输入|下标 1 得 101，所有 rank 相同|
|Reduce，root=1|本地 sendbuff[1]=201，和上游部分和相加再发送|最终输出属于 rank 1，其下标 1 得 604|
|AllGather|本地 sendbuff[1]=201，属于全局段 2|下标 1、5、9、13 分别得到 1、101、201、301|
|ReduceScatter|各源 rank 的 sendbuff 都有 16 个元素；rank 2 所属段的段内元素来自各源的下标 9|本 rank 的 recvbuff[1] 得 636|
|AllReduce|每个下标都对四份输入分别归约|各 rank 的 recvbuff[k] 都是 600+4k；例如下标 5 得 620|

<a id="ring-allgather-reduce-scatter"></a>

#### AllGather 与 ReduceScatter 逐跳对照

表中每一行是 rank 2 的一次本地原语。左栏的「段」表示输入来自哪个 rank；右栏的「段」表示最终归哪个 rank。GPU 原语一次实际处理连续的 nelem 个 T。

|rank 2 的调用次序|AllGather，段内下标 1|ReduceScatter，段内下标 1|
|---:|---|---|
|0|本地段 2，读 sendbuff[1]，写 recvbuff[9] 并发往 rank 1；原地输入已经在槽 9 时只发送|目的段 0，读 sendbuff[1]，发往 rank 1|
|1|段 0，从 rank 0 接收，写 recvbuff[1] 并转发|目的段 3，接收部分和，加 sendbuff[13]，转发|
|2|段 3，接收，写 recvbuff[13] 并转发|目的段 1，接收部分和，加 sendbuff[5]，转发|
|3|段 1，接收，写 recvbuff[5]，此段在本 rank 结束|本地段 2，接收部分和，加 sendbuff[9]，写短输出 recvbuff[1]|

例如 ReduceScatter 的段 2 从 rank 1 开始，按 **1 → 3 → 0 → 2** 传输。在下标 9 上，109 发给 rank 3，加 309 得 418；rank 0 加 9 得 427；rank 2 加 209 得 **636**，写出的地址从长输入的下标 9 变成短输出的下标 1。另三个 rank 同时推进其他目的段。[AllGather 的四步](../../src/device/all_gather.h#L49) · [ReduceScatter 的四步](../../src/device/reduce_scatter.h#L38)

<a id="ring-broadcast-reduce-allreduce"></a>

#### Broadcast、Reduce 和 AllReduce 在哪一跳结束？

- **Broadcast，root=1。** 从 1 发给 3，3 和 0 边写边转发，2 发现自己的 nextRank 等于 root，执行末次接收。Root 在 sendbuff 与 recvbuff 分开时也会把自己的结果写进 recvbuff。[root 和末跳分支](../../src/device/broadcast.h#L44)
- **Reduce，root=1。** root 的后继 3 先发送 301，rank 0 加 1，rank 2 加 201，rank 1 收到 503 再加 101，写 recvbuff[1]=604。判定起点用 prevRank==root，判定写最终输出用 rank==root。[三类角色](../../src/device/reduce.h#L34)
- **AllReduce。** 用一圈四个块（`chunk = 0, 1, 2, 3`）、每块 4 个 FP32 举例。rank 2 的环位置是 1，它在七次本地调用中依次发送 `chunk = 0`；归约转发 `chunk = 3`、`chunk = 2`；归约写出并转发 `chunk = 1`；复制转发 `chunk = 0`、`chunk = 3`；最后收 `chunk = 2`。`chunk = 1` 含下标 5，这个元素沿 **1 → 3 → 0 → 2** 归约为 105+305+5+205=620，随后 **2 → 1 → 3 → 0** 分发最终值。每个 rank 有七次本地调用，其中六次带发送，流水中邻居的发送和接收相互配对。[七次调用](../../src/device/all_reduce.h#L40) · [完整末圈](08-ring-protocols.md)

<a id="ring-primitive-buffers"></a>

### 从原语名称读懂缓冲区角色

|实际原语举例|上游输入|本地输入|本地输出|发下一跳|
|---|---|---|---|---|
|send / directSend|—|读|—|是|
|directCopySend|—|读|写|是|
|directRecv|收|—|写|—|
|directRecvCopyDirectSend|收|—|写|是|
|recvReduceSend / directRecvReduceDirectSend|收|参与归约|—|是|
|recvReduceCopy|收|参与归约|写|—|
|directRecvReduceCopyDirectSend|收|参与归约|写|是|

表中「发」和「收」描述数据依赖。Simple 原语用模板参数向 genericOp 指明接收、发送、输入缓冲和输出缓冲；实际读写还受连接的 direct 能力、是否注册、是否原地等影响。LL/LL128 的 FIFO 行与同步语义见下方的 Ring 协议链接。[Simple 原语到 genericOp](../../src/device/prims_simple.h#L940) · [Ring 协议](08-ring-protocols.md)

## 在源码中确认实际执行路径

同一 API 还有选路条件。例如普通 Broadcast 可被批量广播优化收进 AllGatherV 队列，NET 注册且 one-RPN 的 Ring AllGather 可以采用大 chunk 并分工进行本地复制。读性能日志时要先确认实际落到哪条实现。[Broadcast 建任务](../../src/enqueue/enqueue.cc#L2849) · [注册 AllGather 的代理覆盖](../../src/enqueue/enqueue.cc#L2534)

其他算法的支持矩阵和地址公式见 [数据切分主章](13-host-device-data-split.md#algorithm-protocol-matrix)。同一输入换 Simple、LL 或 LL128 的 FIFO 字节数见 [Ring 协议专题](08-ring-protocols.md)。
