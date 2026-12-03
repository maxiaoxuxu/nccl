# NCCL 2.32.6：按通信操作、算法和协议详细理解数据切分

阅读顺序：[完整数据切分主线](13-host-device-data-split.md) → 本章 → 对应专题。本文不用自定义字母代号表示数据块、通信通道或通信操作。图中直接使用真实源码变量名（包括 chunkSize、chunkCount、loopSize、loopCount、chunkOffset、offset、sliceSize），中文只解释变量的含义，不替代变量名；地址区间 [起点,终点) 不含终点。

## 1. 先分清三个层次

- 通信操作（Collective）：决定输入、输出及归约结果的含义，例如全归约 AllReduce、全收集 AllGather。
- 通信算法（Algorithm）：决定数据通过哪些通信参与者传递，怎样分块、归约和分发，例如环形 Ring、树形 Tree。
- 通信协议（Protocol）：决定一个数据块如何装入通信缓冲区、怎样标记数据就绪、每次推进几个连接进度步，例如普通协议 Simple、低延迟协议 LL、128 字节行低延迟协议 LL128。

通信参与者编号（rank）是通信器中的逻辑编号，不等于物理 GPU 编号。通信通道（channel）是并行执行和连接组织单位，不等于网络队列对（Queue Pair）。数据块（chunk）是算法一次处理的用户数据范围；数据片（slice）是原语处理该数据块时的子范围；连接进度步（step）用于连接同步和循环缓冲复用，不等于一块固定大小的有效用户数据。

![七种算法的数据地址组织与三种协议的物理缓冲布局](figures/algorithm-protocol-data-layout.svg)

## 变量名随算法变化：不能用一套自造名称替代

|设备算法及操作|源码块长度变量（元素，除特别说明）|源码循环跨度变量|当前循环/块地址变量|
|---|---|---|---|
|AllReduce / Ring|chunkCount|loopCount = nranks × chunkCount|gridOffset、elemOffset、chunk、chunkOffset、offset、nelem|
|AllReduce / Tree|chunkCount|无独立 loopCount；elemOffset += chunkCount|gridOffset、elemOffset、offset、nelem|
|AllReduce / CollNetDirect|chunkSize = work->collnet.chunkCount|loopSize = nChannels × direct->nHeads × chunkSize|gridOffset、bid、direct->headRank、offset、nelem；netRegUsed 决定排列|
|AllReduce / CollNetChain|chunkSize = work->collnet.chunkCount|loopSize = nChannels × chunkSize|gridOffset、bid、offset、nelem|
|AllReduce / NVLS，oneNode|chunkSize（ncclCollCbdPart 输出）|loopCount = nvls->nHeads × chunkSize|gridOffset、elemOffset、nvls->headRank、chunkOffset、offset、lastChunkSize、nelem|
|AllReduce / NVLS，多节点|chunkSize = work->collnet.chunkCount|loopSize = nChannels × nvls->nHeads × chunkSize|gridOffset、bid、nvls->headRank、offset、nelem；regUsed / netRegUsed|
|AllReduce / NVLSTree|chunkCount|loopCount = nvls->nHeads × chunkCount|gridOffset、elemOffset、nvls->headRank、chunkOffset、offset、lastChunkCount、nelem|
|AllGather / Ring|chunkCount|elemOffset += chunkCount（常规路径）|partOffset、partCount、elemOffset、dataOffset、rankDest、offset、nelem|
|ReduceScatter / Ring|chunkCount|elemOffset += chunkCount|gridOffset、channelCount、elemOffset、dataOffset、rankDest、offset、nelem|
|Broadcast / Reduce / Ring|chunkCount|elemOffset += chunkCount|gridOffset、channelCount、elemOffset、offset、nelem|
|AllGather / ReduceScatter / PAT|chunkCount|PatAGAlgorithm / PatRSAlgorithm 生成步骤，不套 Ring 的 loopCount|channelOffset、channelCount、recvDim、sendDim、inpIx、outIx|
|AllGather / ReduceScatter / CollNetDirect 或多节点 NVLS|chunkSize 或 chunkCount（按设备函数）|railGridOffset += nChannels × chunkSize 或 chunkCount|railAllBeg、railAllEnd、countPerRank、part、denseToUserRank、userOneBeg|
|Send / Recv|chunkSize（字节）|cursor 按实际处理长度推进|partBeg、partEnd、bytes、cursor、n|
|内部 AllGatherV 批量广播|works[w].chunkSize（字节）|每项按 delta 推进|works[w].bytes、works[w].bytes_done、offset、delta|

这些是设备函数中的实际名称。Host calcCollChunking 中的 chunkSize、loopSize、proxyOp->sliceSize 均以字节计，与同名 Device 局部变量分别阅读。

## 2. 完整常规算法与协议组合表

依据 [设备函数生成器](../../src/device/generate.py#L104-L155)、[算法注册表](../../src/config/algorithm_registry.cc#L33-L53)、[常规模型支持表](../../src/tuning/cost_model.cc#L244-L272) 交叉核对。下面仅列常规五种集合通信操作，不包含批量广播或对称内核等独立路径。每格明确写出支持的协议，空缺不是尚未分析，而是这条常规组合没有实现。

|通信操作|环形算法 Ring|树形算法 Tree|集合网络直连 CollNetDirect|集合网络链式 CollNetChain|NVLink 交换机集合通信 NVLS|NVLink 交换机与树形结合 NVLSTree|并行聚合树 PAT|
|---|---|---|---|---|---|---|---|
|全归约 AllReduce|Simple、LL、LL128|Simple、LL、LL128|Simple|Simple|Simple|Simple|不支持|
|全收集 AllGather|Simple、LL、LL128|不支持|Simple|不支持|Simple|不支持|Simple|
|归约后分散 ReduceScatter|Simple、LL、LL128|不支持|Simple|不支持|Simple|不支持|Simple|
|广播 Broadcast|Simple、LL、LL128|不支持|不支持|不支持|不支持|不支持|不支持|
|归约到指定参与者 Reduce|Simple、LL、LL128|不支持|不支持|不支持|不支持|不支持|不支持|

总计 28 种：环形算法 15 种，树形算法 3 种，集合网络直连 3 种，集合网络链式 1 种，NVLink 交换机集合通信 3 种，NVLink 交换机与树形结合 1 种，并行聚合树 2 种。静态存在不代表运行时一定可用：还需满足硬件架构、数据类型、归约操作、拓扑、网络插件和配置。尤其不能因为 Host 的 calcCollChunking 中存在树形广播枚举就认定常规树形广播内核可用。

## 3. 三种协议怎样影响数据块和数据片

固定本分支常用默认连接缓冲容量、不使用调优插件修改数据块大小。以下为普通未注册缓冲下的名义容量，实际尾块和注册直通路径可能不同。

|比较项|普通协议 Simple|低延迟协议 LL（Low Latency）|128 字节行低延迟协议 LL128|
|---|---:|---:|---:|
|默认协议缓冲总容量（字节）|4,194,304|524,288|4,915,200|
|循环槽数量|8|8|8|
|每个物理连接进度步的槽容量（字节）|524,288|65,536|614,400|
|单个连接进度步的名义有效数据（字节）|524,288|32,768|576,000|
|装填方式|普通数据及独立进度元数据|每 16 字节行含 8 字节数据、8 字节标记|每 128 字节行含 120 字节数据、8 字节标记|
|用户数据编码粒度 grain（字节）|512|16|1,920|
|普通环形全归约每数据块的进度步数|4|1|1|
|普通环形全归约每数据片的进度步数|2|1|1|
|普通环形全归约每数据块的有效字节|2,097,152|32,768|576,000|

低延迟协议的标记让接收线程判断协议行是否已准备好。128 字节行低延迟协议中每个线程束（warp）一次装填 16 个协议行（2,048 字节），其中最多 1,920 字节是有效用户数据。该线程束装填单位不是 Host 定义的连接数据片。

例如实际发送 481 个 32 位浮点数，用户数据为 1,924 字节：普通协议只登记 1,924 字节有效数据（若按多片推进则分开登记）；低延迟协议普通发送步登记 241 行 × 16 = 3,856 字节；128 字节行低延迟协议登记 2 × 2,048 = 4,096 字节。低延迟协议周期清理可能登记整槽，网络物理包数还要看网卡和传输插件。

### 3.1 每种操作的连接进度步数

|通信操作、算法|普通协议：每数据块步数 / 每数据片步数|低延迟协议与128字节行低延迟协议|
|---|---|---|
|环形全归约、环形全收集、环形归约后分散|4 / 2（每块两片）|1 / 1|
|环形广播、环形归约到指定参与者|1 / 1|1 / 1|
|树形全归约|1 / 1|1 / 1|
|其余五种常规算法|1 / 1|不支持|
|普通点对点发送或接收|1 / 1|仅低延迟协议，1 / 1|

环形全收集的网络设备卸载路径还会选择 ProtoSimple<1,1>，不套普通环形全收集的四步公式。点对点设备数据块大小由单独的调度计算。

源码：[默认进度步数](../../src/include/coll_sizes.h#L15-L32)、[协议容量和分片](../../src/include/coll_sizes.h#L103-L142)、[三个协议缓冲初始化](../../src/init.cc#L1008)、[低延迟协议原语](../../src/device/prims_ll.h#L245)、[128 字节行低延迟协议原语](../../src/device/prims_ll128.h#L292)、[网络卸载](../../src/device/all_gather.h#L92-L99)。

## 4. 环形算法（Ring）：15 种组合的地址区别

普通路径先由主机端按照连续数据区间分配法（Continuous Byte Distribution，源码成员 cbd）计算每通道的区间，再由 GPU 解码。通道内算法不同，不能把全归约的四块一圈公式用于所有操作。

|通信操作|输入与输出布局|通道内一轮处理|数据地址及最终位置|
|---|---|---|---|
|全归约 AllReduce|每参与者输入与输出均为 count 个元素|一轮包含 nranks 个数据块，先归约后分发|gridOffset + elemOffset + chunk × chunkCount；所有参与者相同下标归约|
|全收集 AllGather|每参与者输入 count 个元素；输出 nranks × count|通道内每轮按一个贡献段中的数据块推进，环上转发不同贡献者的数据|段内地址 dataOffset；输出地址 dataOffset + rankDest × count|
|归约后分散 ReduceScatter|输入 nranks × count；输出 count|通道内每轮处理一个目标段中的数据块|输入 dataOffset + rankDest × count；本地最终输出 dataOffset|
|广播 Broadcast|根参与者输入 count；所有参与者输出 count|每轮一个数据块沿环传递|gridOffset + elemOffset；根发出，末端接收而不再转发|
|归约到指定参与者 Reduce|每参与者输入 count；根参与者输出 count|每轮一个数据块沿环归约|gridOffset + elemOffset；根写入最终结果|

变量解释：gridOffset 是当前通道在用户数组中的起点；elemOffset 是当前循环在通道内部的相对起点；chunk 是环内数据块编号；chunkCount 是一个数据块的名义元素数；dataOffset 是一个用户段内的地址；rankDest 是所处理用户段的全局参与者编号，不是环位置编号。全收集和普通广播的内部类型转换为 8 位整数后，内部一个元素就是一个字节，不能将其内部 count 再乘原始类型大小。

### 4.1 同一份全归约输入使用三种协议

每参与者输入 4,197,804 个 32 位浮点数、4 个参与者、两个初始空通道。详细区间与发送数据片见[主线](13-host-device-data-split.md)。

|数据切分量|普通协议|低延迟协议|128 字节行低延迟协议|
|---|---:|---:|---:|
|通信通道 0 的有效元素数|2,101,248|2,099,200|2,101,248|
|通信通道 1 的有效元素数|2,096,556|2,098,604|2,096,556|
|chunkCount（初始，元素）|524,288|8,192|144,000|
|loopCount（元素）|2,097,152|32,768|576,000|
|通信通道 0 的循环次数|2|65|4|
|通信通道 1 的循环次数|1|65|4|
|通信通道 0 尾圈的实际数据块步长|1,024|512|93,312|
|通信通道 1 尾圈的实际数据块步长|524,140|364|92,140|

全归约尾圈将本通道剩余元素向上均分给所有参与者，再向上对齐到 16 字节。全收集、归约后分散、广播和归约到指定参与者的普通环形循环是每次推进 chunkCount，末块直接裁短，不按参与者数重新均分。

### 4.2 四种其他环形操作的地址实例

四个参与者，每个段 4 个 32 位浮点元素，观察段内下标 1，环顺序 0→2→1→3→0。全收集时参与者 2 的贡献写入所有输出的下标 2×4+1=9；归约后分散时所有输入的下标 9 归约后写入参与者 2 的输出下标 1。广播与归约到指定参与者均处理下标 1，不额外乘参与者编号。三个协议共享相应操作的设备环形函数，改变的是分块容量与协议装填，而不是这些逻辑地址含义。

源码：[全归约](../../src/device/all_reduce.h#L14-L81)、[全收集](../../src/device/all_gather.h#L14-L112)、[归约后分散](../../src/device/reduce_scatter.h#L14-L77)、[广播](../../src/device/broadcast.h#L14-L85)、[归约](../../src/device/reduce.h#L14-L74)。逐跳图：[五种环形通信的地址](10-ring-addresses.md)。

## 5. 树形算法（Tree）：全归约的三种协议

通道仍先由主机切成连续区间。不同于环形全归约，树形算法每次循环只处理一个数据块，而不是按参与者数排成一组块。所有树节点处理同一地址范围；叶节点向父节点发送，中间节点归约本地与孩子的贡献，根得到最终结果并沿树下发。

设备循环：elemOffset 每次加 chunkCount；offset = gridOffset + elemOffset；nelem = min(chunkCount, channelCount − elemOffset)。chunkCount 是名义块长，channelCount 是本通道有效元素数，nelem 是本次实际元素数。

仍用第 4.1 节输入；树形 128 字节行低延迟协议额外假设两个服务器，每服务器两个参与者，未使用调优插件：

|计算量|普通协议|低延迟协议|128 字节行低延迟协议|
|---|---:|---:|---:|
|Host chunkSize / loopSize（字节，nChannels 参数为 1）|524,288|32,768|71,040|
|Device chunkCount（元素）|131,072|8,192|17,760|
|通信通道 0 循环次数|17|257|119|
|通信通道 1 循环次数|16|257|119|
|通信通道 0 最后数据块的有效元素|4,096|2,048|5,568|
|通信通道 1 最后数据块的有效元素|130,476|1,452|876|

128 字节行低延迟协议的候选块长从 576,000 字节开始。Host 对每个通道传入实际字节数，服务器数为 2，每服务器参与者数为 2；按 calcCollChunking 中的门槛依次减半为 288,000、144,000、72,000 字节，再向下对齐 1,920 字节编码粒度得到 71,040 字节。此版普通树形协议不应直接套用 2.12.12 的树深缩块公式。

源码：[树形设备循环](../../src/device/all_reduce.h#L86-L228)、[块大小调整](../../src/enqueue/enqueue.cc#L2399-L2442)。完整双树和线程分组见[树形全归约专题](07-tree-allreduce.md)。

## 6. 集合网络直连算法（CollNetDirect）：三种操作，仅普通协议

全归约使用 work->collnet.count（用户元素数）与 work->collnet.chunkCount（块元素数），不是普通连续区间的三个 count 字段。一个全局循环覆盖：通道数量 × 集合网络头参与者数量 × 名义块元素数。

以两个通信通道、三个头参与者、每块 4 个元素为例，第一轮共 24 个元素：

|通信通道与头参与者|普通网络缓冲地址范围|已注册网络用户缓冲地址范围|
|---|---|---|
|通信通道 0，头参与者 0|[0,4)|[0,4)|
|通信通道 0，头参与者 1|[4,8)|[8,12)|
|通信通道 0，头参与者 2|[8,12)|[16,20)|
|通信通道 1，头参与者 0|[12,16)|[4,8)|
|通信通道 1，头参与者 1|[16,20)|[12,16)|
|通信通道 1，头参与者 2|[20,24)|[20,24)|

bid 是当前通道相对编号；headRank 是集合网络头参与者编号；nHeads 是头参与者数量；nChannels 是本任务通道数量。普通地址为 gridOffset + (bid × nHeads + headRank) × chunkSize；网络注册分支为 gridOffset + (bid + headRank × nChannels) × chunkSize（限定相应归约线程组）。尾块裁到用户数据边界。

全收集与归约后分散不是这个全归约地址公式：它们先在同一网络轨道（rail，同一组跨节点对应头参与者）内按通道划分连续范围，再把跨越服务器段的区间拆开。railGridOffset 是轨道循环起点，part 是相对通道编号，countPerRank 是单参与者段长度。轨道块起点 = railGridOffset + part × chunkSize，终点裁到 nNodes × countPerRank；随后通过 denseToUserRank[node × nRails + rail] 查全局用户参与者编号，映射为 rank × countPerRank + 段内偏移。全收集映射到输出，归约后分散从输入读取。

例如两服务器、每服务器两个轨道、每参与者段 4 个元素，固定轨道 1，假设映射顺序为参与者 0、1、2、3。轨道内区间 [3,6) 跨服务器边界：服务器 0 的段内 [3,4) 映射到用户段 1 的 [7,8)，服务器 1 的段内 [0,2) 映射到用户段 3 的 [12,14)。全收集内部可按字节执行；这里的数字只示范等长逻辑段映射。

主机按通信通道数、头参与者数、拓扑深度及消息规模缩小候选数据块，门槛分别涉及 131,072、65,536、32,768 字节，最后按协议编码粒度对齐。实际块大小必须提供具体拓扑参数。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2341-L2356)、[全归约](../../src/device/all_reduce.h#L248-L385)、[全收集](../../src/device/all_gather.h#L502-L674)、[归约后分散](../../src/device/reduce_scatter.h#L444-L602)。

## 7. 集合网络链式算法（CollNetChain）：全归约，仅普通协议

使用集合网络专用工作项中的总元素数和块长。每轮覆盖通道数量 × 块元素数，当前通道的地址 = gridOffset + bid × chunkSize。bid 是相对通道编号。机内通过链的上游、下游连接逐级归约及分发，头参与者与集合网络连接。

例如两个通道、每块 4 元素、总计 19 元素：第一轮通道 0 处理 [0,4)，通道 1 处理 [4,8)；第二轮分别处理 [8,12)、[12,16)；第三轮分别处理 [16,19)、空区间。此处没有额外乘头参与者数。实际 Host 候选块长先限制到 256 KiB，再按链深和消息规模减半。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2356-L2367)、[设备循环](../../src/device/all_reduce.h#L638-L758)。

## 8. NVLink 交换机集合通信算法（NVLS）：三种操作，仅普通协议

NVLS 使用支持集合通信的 NVLink 交换机及多播内存机制。通信头参与者负责不同数据范围；注册状态会改变 GPU 是否需要显式分发与收集数据。

单服务器全归约：先解码连续通道区间，然后每轮处理 nHeads × chunkSize 个元素，头参与者的起点 = gridOffset + elemOffset + headRank × chunkSize；尾圈对齐参数为 16,384 字节。多服务器全归约则使用集合网络专用工作项，循环跨度 = nChannels × nHeads × chunkSize；普通布局按通道再按头参与者排列，同时满足本地与网络注册条件时切换为按头参与者再按通道排列。

全收集与归约后分散：单服务器走连续通道区间及多播原语；多服务器沿网络轨道范围切分，再根据服务器编号与轨道编号还原用户段（参见第 6 节轨道例子）。不能按全归约的头参与者乘块长公式直接计算全部用户地址。

主机候选块受到 nvlsChunkSize、服务器数、带宽模型、并行操作数和注册状态约束。普通分支可能降至 65,536、32,768、16,384 字节；符合 NVLS 缓冲注册的全收集与归约后分散使用普通协议的单步缓冲容量作为候选块长。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2367-L2389)、[全归约](../../src/device/all_reduce.h#L390-L524)、[全收集](../../src/device/all_gather.h#L274-L500)、[归约后分散](../../src/device/reduce_scatter.h#L233-L442)。

## 9. NVLink 交换机与树形结合算法（NVLSTree）：全归约，仅普通协议

先在通道连续区间内按头参与者分块，服务器之间再按树的父子关系通信。每圈跨度 = nHeads × chunkCount；头参与者块地址 = gridOffset + elemOffset + headRank × chunkCount；尾圈对齐参数为 16 字节，与单服务器 NVLS 的 16,384 字节不同。

例如通道范围 [64,80)，两个头参与者、每块 4 个元素：第一轮头参与者 0 为 [64,68)，头参与者 1 为 [68,72)；第二轮分别是 [72,76)、[76,80)。相同头参与者的数据沿树归约与下发。真正可用的块大小受到 nvlsChunkSize、nvlsTreeMaxChunkSize、消息规模及特定架构条件约束。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2389-L2400)、[设备线程角色与循环](../../src/device/all_reduce.h#L527-L635)。

## 10. 并行聚合树算法（PAT，Parallel Aggregated Trees）：两种操作，仅普通协议

全收集与归约后分散先确定连续通道区间，随后不再用固定环位置决定每一步，而由专门的调度生成器 PatAGAlgorithm（全收集）或 PatRSAlgorithm（归约后分散）生成 ncclPatStep 描述符。recvDim 和 sendDim 是接收与发送方向的通信维度；inpIx 和 outIx 是输入与输出下标；postRecv 和 postSend 指定何时发布进度。

例：四个服务器、每服务器一个参与者，每段 4 个元素，参与者 2 处理段内下标 1。全收集的若干有效接收步骤写到输出下标 13 和 5，分别对应参与者 3 和 1 的贡献；归约后分散的最终短输出下标仍是 1。完整五步轨迹见[专用算法专题](12-special-algorithms.md#pat相同的四个-rank通过-step-描述符选择不同方向)。每服务器多个参与者时，跨服务器生成器改用服务器编号，段距为 count × localRanks（每服务器参与者数），并与本地 NVLS 阶段配合。

主机全收集的候选块在 chunkSize × nChannels × 32 > nBytes 且 chunkSize > 65,536 时减半；归约后分散将 32 换为 16。多参与者/服务器分支还会限制到 NVLS 单槽容量。

源码：[Host 调整](../../src/enqueue/enqueue.cc#L2408-L2439)、[全收集](../../src/device/all_gather.h#L117-L272)、[归约后分散](../../src/device/reduce_scatter.h#L82-L231)、[步骤生成器](../../src/include/collectives.h#L372)。

## 11. 另外必须单独列出的特殊路径

|路径|协议与切分方式|源码入口|
|---|---|---|
|批量广播（内部名称 AllGatherV）|满足条件的普通广播被转成 ncclTaskBcast；内部按字节保存每项的长度与根参与者。环形设备实现支持三个协议，普通协议每块一片一步。每项的 bytes_done 是已处理字节数，delta = min(剩余 bytes, chunkSize)，完成后更新两者。它不是常规全收集的同长度贡献段算法。|[任务分流](../../src/enqueue/enqueue.cc#L2845-L2883)、[批量设备函数](../../src/device/all_gather_v.h#L24-L104)|
|点对点 Send / Recv|普通协议或低延迟协议，按发送/接收方向分别切消息；按 4096 字节对齐划分通道区间，再按设备块大小循环；同参与者配对可本地复制。|[设备切分](../../src/device/sendrecv.h#L17-L85)、[协议分派](../../src/device/sendrecv.h#L155-L175)|
|全交换 AlltoAll|常规路径先按目标参与者拆成发送与接收任务；每个对端段 count × 类型字节数，再套点对点切分。另有强制对称低延迟全交换内核。|[任务展开](../../src/enqueue/enqueue.cc#L3494-L3525)|
|收集到根 Gather|每个参与者发送本地段，根按参与者编号接收并拼接；再套点对点切分。|[任务展开](../../src/enqueue/enqueue.cc#L3526-L3538)|
|从根分散 Scatter|根按参与者编号切输入段，逐对端发送；各参与者接收本地段，再套点对点切分。|[任务展开](../../src/enqueue/enqueue.cc#L3539-L3551)|
|对称内存通信内核及通用设备内核|算法注册表另列对称全归约 5 个、全收集 7 个、归约后分散 6 个，以及通用环形/树形和对称全交换等候选。它们不是本章 28 种常规组合的简单别名，数据分配与访问路径需要独立分析。|[算法注册表](../../src/config/algorithm_registry.cc#L54-L98)、[模型表](../../src/tuning/cost_model.cc#L272-L312)|
|复制引擎集合通信|满足能力、窗口注册、策略和规模等条件时可进入复制引擎路径。不是普通 GPU 线程块的通信片循环。|[任务分流](../../src/enqueue/enqueue.cc#L3442-L3469)、[全收集特化](../../src/enqueue/enqueue.cc#L3552-L3563)|

例如点对点消息 10,000 字节，指定三个通道分区作为辅助函数演示，每区名义 4,096 字节，实际范围分别 [0,4096)、[4096,8192)、[8192,10000)。最后一段只有 1,808 字节。主机实际选出的通道数仍需按调度逻辑确定。详细见[传输切分专题](04-transport.md)。

## 12. 核对范围

本章覆盖常规五种通信操作的 28 种有效组合，分别说明七种算法的切分范围、关键变量、地址公式和三种协议的容量差别，并列出容易遗漏的特殊路径。环形和树形三协议的统一输入数值已独立算术复核；集合网络与交换机算法使用明确的独立小算例，因为其真实块长还依赖拓扑深度、头参与者、网络能力及注册状态。对称内存内核、复制引擎只列入口与边界，尚未逐内核展开全部内部数据切分。未执行真实 GPU 或 RDMA 测试。
