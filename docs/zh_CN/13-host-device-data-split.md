# NCCL 2.32.6 数据切分：Host 提交、GPU 执行、Proxy 与 RDMA

四个 rank 各输入 4,197,804 个 FP32 元素。先看 Host 怎样划定通道区间并提交 work，再跟随 GPU 按通道切出 loop、chunk 和 slice，最后追到 Proxy 的一次 RDMA 请求。随后用同一份输入比较不同算法和协议。输入沿用 [2.12.12 数据分片图解](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/codex/nccl-2.12.12-full-source-walkthrough/docs/zh_CN/14_Host代理_GPU数据传输与分片.md)，可逐项比较两个版本。[本分支版本定义](../../makefiles/version.mk#L9-L13)

|读到哪里|能查到什么|
|---|---|
|[1. 概念与变量](#terms)|`chunkSize`、`chunkCount`、`loopSize`、`loopCount`、`sliceSize` 在哪个函数出现，用什么单位|
|[2. Ring/Simple 全链路](#ring-simple-walkthrough)|从通道区间和基准 chunk，到 [Host 提交](#host-submit)、[GPU 尾圈与数据片](#device-chunks)、[FIFO、Proxy 请求和 QP](#gpu-proxy-rdma)|
|[3. 算法和协议支持矩阵](#algorithm-protocol-matrix)|五种操作、七种算法、三种协议，共 28 种常规组合|
|[4. 三种协议与七种算法的切分公式](#protocol-layout)|[Simple、LL、LL128](#protocol-capacity) · [Ring](#ring-data-layout) · [Tree](#tree-data-layout) · [CollNetDirect](#collnet-direct-data-layout) · [CollNetChain](#collnet-chain-data-layout) · [NVLS](#nvls-data-layout) · [NVLSTree](#nvls-tree-data-layout) · [PAT](#pat-data-layout)|
|[5. 特殊路径](#other-paths)|批量广播、P2P、AlltoAll、Gather、Scatter、对称内核、复制引擎和单边通信|
|[6. 版本对照与核验](#version-comparison)|2.12.12 和 2.32.6 的差异、例子和验证范围|

<a id="terms"></a>

## 1. 先分清通信操作、算法、协议与单位

- 通信操作（Collective）决定输入和输出的含义。例如 AllReduce 输出每个下标的归约结果，AllGather 将各 rank 的数据拼成完整数组。
- 通信算法（Algorithm）决定数据由谁发送、接收、归约和分发。例如 Ring 按环位置推进，Tree 沿父子关系归约和广播。
- 通信协议（Protocol）决定有效数据如何装进连接缓冲、如何发布就绪状态以及推进多少个 step。例如 Simple、LL 和 LL128 使用不同的缓冲布局。

本章图与公式使用源码变量名。同名的 Host 与 Device 局部变量需结合函数和单位阅读。地址区间采用半开区间 `[起点, 终点)`。FP32 每元素占 4 字节。用 `sizeof(T)` 从元素下标换算字节偏移时，`T` 指实际设备模板类型。

|名称|在本章中的具体含义|
|---|---|
|通信参与者（rank）|通信器中参与操作的逻辑编号；不等于物理 GPU 编号|
|通信通道（channel）|并行执行与连接组织单位；不是网络队列对|
|连续数据区间分配（Continuous Byte Distribution，源码成员 cbd）|主机将用户数据预先分配到各通道的方式|
|分配单元（cell）|主机决定通道区间边界的最小分配单位|
|编码粒度（grain）|主机在设备工作描述符中保存块长度的单位|
|循环（loop）、数据块（chunk）、数据片（slice）|通道内一轮、该轮中的单个用户数据块、原语内部的子片|
|连接进度步（step）、循环缓冲槽（slot）|连接的累计同步计数、缓冲区中的实际循环位置|
|主机端（Host）、设备端（Device）、代理线程（Proxy）|分别负责组织任务、执行 GPU 通信原语、推进需要 CPU 代理的通信连接|
|首通道、中间通道、末通道|countLo、countMid、countHi 分别保存三类通道的元素数；中间通道字段表示每一条中间通道的长度|
|普通网络传输（NET）、先进先出循环缓冲区（FIFO）、远程直接内存访问（RDMA）、网络队列对（QP）|网络传输路径、循环缓冲区、远程内存数据传输机制、网卡的工作队列组合|

### 1.1 Ring/Simple 变量和单位

下面的每个值都对应第 2 节的 AllReduce / Ring / Simple 算例（4 ranks、2 channels、float、普通 CBD 路径、无调优插件）。Host 的 calcCollChunking 在普通 CBD 分配完成后，分别对首、中、末通道类别传入 nChannels=1；不能把通信任务的两个实际通道再乘一次。

|源码真实变量|函数或成员|单位|本例数值 / 作用|
|---|---|---|---|
|task->count|scheduleCollTasksToPlan|元素|4,197,804，用户输入总元素数|
|cellSize|ncclComputeCollChannelLayout|字节|16,384，Host 分配 cell 的大小|
|elementsPerCell|ncclComputeCollChannelLayout|元素|4,096，每 cell 的元素数|
|work->cbd.countLo / work->cbd.countHi|ncclDevWorkColl|元素|2,101,248 / 2,096,556，首末通道长度|
|stepSize|Host: calcCollChunking|字节|524,288，协议缓冲 / NCCL_STEPS|
|chunkSteps / sliceSteps|Host: calcCollChunking|连接进度步|4 / 2，一个 chunk 和一个 slice 分别占的进度步|
|chunkSize|Host: calcCollChunking|字节|2,097,152，名义有效数据块长度|
|grainSize|Host: calcCollChunking|字节|512，块长度编码粒度|
|work->cbd.chunkGrainsLo / work->cbd.chunkGrainsHi|ncclDevWorkColl|grain 个数|4,096 / 4,096，用来传递名义块长|
|loopSize / proxyOp->loopSize|Host: calcCollChunking|字节|8,388,608，单通道 Ring 一满圈的名义用户数据量|
|proxyOp->sliceSize|Host: calcCollChunking|字节|1,048,576，名义片长，不是所有实际发送长度|
|gridOffset|Device: runRing|元素下标|通道 0 为 0；通道 1 为 2,101,248|
|channelCount|Device: runRing|元素|当前通道有效数据总量|
|chunkCount|Device: runRing|元素|初始 524,288；通道 0 尾圈为 1,024|
|loopCount|Device: runRing|元素|初始 nranks × chunkCount = 2,097,152；尾圈不改变|
|elemOffset|Device: runRing|元素下标|通道内相对循环起点，通道 0 取 0、2,097,152|
|remCount|Device: runRing|元素|channelCount − elemOffset；通道 0 尾圈剩 4,096|
|chunk|Device: runRing|块编号|0、1、2、3；通信顺序由 ringIx 和当前原语阶段决定|
|chunkOffset|Device: runRing|元素下标|chunk × chunkCount；尾圈 chunk=3 时为 3,072|
|offset|Device: runRing|元素下标|gridOffset + elemOffset + chunkOffset；尾圈 chunk=3 时为 2,100,224|
|nelem|Device: runRing|元素|min(chunkCount, remCount − chunkOffset)，本次有效长度；尾圈 chunk=3 时为 1,024|
|srcIx / dstIx|Device: genericOp|元素下标|本例 directSend 将 runRing 的 offset 同时传入二者|
|stepSize / connStepSize|Device: Simple 原语|元素|本例普通专用缓冲均为 131,072；特殊连接可以不同|
|SlicePerChunk / StepPerSlice|Device: Simple 原语模板|片数 / 进度步|2 / 2|
|slice|Device: genericOp|片编号|0、1；不是自造代号|
|sliceSize|Device: genericOp|元素|完整 chunk 初值 262,144；尾块初值 8,192，实际第一片裁为 1,024，第二片为 0|
|offset|Device: genericOp|元素下标|chunk 内相对地址，尾块两片分别为 0、1,024；不同于 runRing 的 offset|
|connFifo[step % NCCL_STEPS].size|Device: waitPeer|字节|尾圈第一片 4,096，第二片 0|
|proxyOp->nsteps|Host: calcCollChunking|连接进度步|通道 0 为 48；通道 1 为 24（普通 NET 连接方向预算）|

[Host 公式](../../src/enqueue/enqueue.cc#L2294-L2494) · [设备 work 解码](../../src/include/device.h#L313-L336) · [Ring 设备循环](../../src/device/all_reduce.h#L14-L81) · [Simple 分片](../../src/device/prims_simple.h#L179-L304)。

<a id="ring-simple-walkthrough"></a>

## 2. Ring/Simple 全链路：从用户数组追到一次 RDMA 请求

固定 4 个通信参与者、每 rank 的输入为 4,197,804 个 32 位浮点数（16,791,216 字节），环形算法（Ring）+ 普通协议（Simple），2 条工作 channel，单个任务从 channel 0 开始且无历史负载，普通 CBD 与专用 NET FIFO；协议缓冲 4 MiB（每 MiB 为 1,048,576 字节），无 tuner 修改 chunk，环顺序 0→1→2→3→0。以上为便于版本对照的算例条件，不代表所有机器实际选择。各地址使用半开区间，单位未标注时为 FP32 元素。

![用户数组、CBD 连续区间、channel 内 loop、尾圈 chunk、slice 及连接槽位](figures/data-layout-legacy-count.svg)

|层次|Host 或 GPU 对应变量|本层解决的问题|
|---|---|---|
|用户数据|sendbuff / recvbuff / count / datatype|每 rank 的整段输入及输出；并不是四个 rank 平分一份输入|
|Host 分给 channel|cellSize、elementsPerCell、countLo、countMid、countHi（首、中间、末通道元素数）|决定每个 channel 负责哪段连续用户地址|
|GPU 的本地通道区间|gridOffset、channelCount|当前 channel 的起点及长度|
|channel 内循环|loopCount、elemOffset、remCount|当前通道内部第几轮、还剩多少元素|
|一圈内的 rank chunk|chunkCount、chunk、chunkOffset、offset、nelem|当前环阶段访问哪块、有效元素多少|
|原语内部 slice|SlicePerChunk、StepPerSlice、sliceSize、offset（原语局部变量）|单次原语内部每次读写多少元素|
|连接缓冲与同步|step、connStepSize、connFifo[slot].size、head、tail（消费与生产进度）|何时允许读写，数据所在的循环槽与有效字节数|
|NET 请求和 QP|size、sendOffsets、weights、qpsPerDev|网络插件的本次请求如何再按字节分段|

原始数组加上 channel、loop、chunk、slice 是五层用户数据视角；step 是连接进度，不是独立的等长用户数据分区。cell/grain 分别是 Host 分配与编码单位；网络请求内部还可能继续按 QP 切分。

<a id="host-layout"></a>

### 2.1 Host：先求两个 channel 的连续区间

[负载权重与 cell 分配](../../src/channel.cc#L17-L79) · [scheduleCollTasksToPlan](../../src/enqueue/enqueue.cc#L755-L805)

|计算项|公式及结果|
|---|---|
|每字节负载权重|AllReduce 的 trafficPerByte = 2|
|调度负载|4,197,804 × 4 × 2 = 33,582,432 字节；只是调度预算，不是线速传输字节数|
|每通道预算|alignUp(floor(33,582,432 / 2),16) = 16,791,216 字节|
|cellSize|alignUp(ceil(32,768 / 2),16) = 16,384 字节|
|elementsPerCell|16,384 / 4 = 4,096|
|cells|ceil(4,197,804 / 4,096) = 1,025|
|cellsPerChannel|ceil(16,791,216 / 32,768) = 513|
|最后一个 cell 填充|1,025 × 4,096 − 4,197,804 = 596 元素|
|countLo / countMid / countHi|2,101,248 / 0 / 2,096,556|
|channelLo / channelHi|0 / 1|

这里 通信通道 0 有 513 个 cell，通信通道 1 剩 512 个 cell，再从 通信通道 1 扣除 596 个填充元素。注意不能按 count/2 直接平分，也不能把旧版的 bid 乘以每圈跨度当成新版通道起点。

<a id="host-chunk"></a>

### 2.2 Host：再算每个区间的基准 chunk

[calcCollChunking](../../src/enqueue/enqueue.cc#L2294-L2343) · [容量换算](../../src/include/coll_sizes.h#L103-L133) · [按 grain 对齐及 Proxy 步数](../../src/enqueue/enqueue.cc#L2440-L2494)

|量|单位|本例|
|---|---|---:|
|buffSizes[SIMPLE]|B/连接缓冲|4,194,304|
|NCCL_STEPS|槽数|8|
|stepSize|Host 字节/step|524,288|
|chunkSteps / sliceSteps|step|4 / 2|
|chunkSize|有效数据 B/chunk|2,097,152|
|grainSize|有效数据 B/grain|512|
|chunkGrainsLo、chunkGrainsHi|grain 个数|4,096|

Host 对首末两个通道分别以 `nChannels = 1` 调用 `calcCollChunking`。本例的 `nBytes` 分别是实际用户数据量 8,404,992 B 和 8,386,224 B。得到 `chunkSize` 后，Host 按 `chunkSize / grainSize` 写入 `chunkGrainsLo`、`chunkGrainsHi`，每段都是 4,096 个 grain。

<a id="host-submit"></a>
<a id="25-host-提交给-device-的指针区间和工作描述符"></a>

### 2.3 Host：打包 work 并提交 GPU kernel

![Host 提交的工作描述符与 Proxy 在连接缓冲处会合](figures/data-split-submission.svg)

Host 将用户缓冲区指针和前两节算出的区间写进 work。随后 `finishPlan` 把 batch 排进 `kernelArgs`，`uploadWork` 写入 work 并调整 batch 的 `offsetBase`，`ncclLaunchKernel` 提交 GPU 执行。发送缓冲由设备原语按指针和偏移读取。这里上传的是工作描述符，数据搬运发生在后面的原语阶段。

|交接对象|Host 写入的信息|Device 或 Proxy 从哪里取|
|---|---|---|
|`ncclDevWorkColl`|`sendbuff`、`recvbuff`、归约参数，以及 `channelLo = 0`、`channelHi = 1`|设备原语使用本 rank 的缓冲区指针。首末通道编号限定 work 的执行范围|
|`ncclDevWorkColl.cbd`|`countLo = 2,101,248`、`countMid = 0`、`countHi = 2,096,556`，以及 `chunkGrainsLo = chunkGrainsHi = 4,096`|`ncclCollCbdPart` 按当前 `channelId` 解出元素起点、长度和基准块长|
|`ncclDevWorkBatch`|将 `devFuncId` 写入 `funcId`，以 `offsetBase` 和 `offsetBitset` 定位 work|`loadWorkBatchToShmem` 载入 work，设备按 `funcId` 分派到 Ring/Simple|
|`ncclKernelPlan`、`ncclDevKernelArgs`|`channelMask` 同时用于构造参数与计算 grid，`plan->threadPerBlock` 设置 block 大小|`grid.x` 是位图中置位数，本例为 2。设备把 `blockIdx.x` 对应到第几个置位，得到实际 `channelId`|
|`ncclProxyOp`|`channelId`、`channelSize`、`loopOffset`、`nsteps`|Host 为需要 CPU Proxy 的 transport 保留对应通道的推进信息，具体字节与步数在后面的收发算例核对|

同一份 work 可以被多个 channel 的 batch 引用。参数区能容纳 work 时，`Args` 直接内嵌描述符。普通计划使用 `Fifo` 时，Host 写 `workFifoBuf`，GPU 从 `workFifoBufDev` 读取。持久计划使用 `Persistent` 时，work 写入专用设备存储。后文的连接 FIFO 用于收发数据及记录进度，和这里的 work FIFO 各有独立的地址与计数。

[写入用户指针](../../src/enqueue/enqueue.cc#L600-L608) · [构造 batch](../../src/enqueue/enqueue.cc#L214-L237) · [finishPlan](../../src/enqueue/enqueue.cc#L245-L283) · [uploadWork](../../src/enqueue/enqueue.cc#L1403-L1478) · [上传到启动的调用顺序](../../src/group.cc#L469-L483) · [设备入口](../../src/device/common.h#L430-L495) · [Graph 计划的生命周期](04-transport.md#plan-lifetime)

<a id="device-chunks"></a>
<a id="23-gpu通信通道-0-有两圈通信通道-1-只有一圈"></a>

### 2.4 GPU：解码通道区间，再计算 loop 和 chunk

[解码 CBD](../../src/include/device.h#L313-L336) · [runRing](../../src/device/all_reduce.h#L14-L81) · [尾圈 16 字节 对齐](../../src/include/coll_sizes.h#L135-L142)

GPU 通过 `ncclCollCbdPart` 还原本通道的 `gridOffset`、`channelCount` 和初始 `chunkCount`。本例每个通道的初始 `chunkCount = 4,096 × (512 / 4) = 524,288` 个元素，`loopCount = 4 × 524,288 = 2,097,152` 个元素。两个通道分别在自己的区间内推进。

```text
gridOffset = 当前 channel 在整段用户数组的元素起点
loopCount  = nranks × 初始 chunkCount
elemOffset = 0, loopCount, 2×loopCount, ...（只在自己的 channelCount 内推进）
remCount   = channelCount − elemOffset
若 remCount < loopCount：
    chunkCount = alignUp(ceil(remCount/nranks), 16/sizeof(T))
chunkOffset = chunk × chunkCount
offset      = gridOffset + elemOffset + chunkOffset
nelem       = min(chunkCount, remCount − chunkOffset)
```

|channel / loop|gridOffset|elemOffset|remCount|实际 chunkCount|本圈范围|
|---|---:|---:|---:|---:|---|
|0 / 0|0|0|2,101,248|524,288|[0, 2,097,152)|
|0 / 1|0|2,097,152|4,096|1,024|[2,097,152, 2,101,248)|
|1 / 0|2,101,248|0|2,096,556|524,140|[2,101,248, 4,197,804)|

|块号|通信通道 0 首圈区间|通信通道 0 尾圈区间|通信通道 1 唯一一圈区间|
|---|---|---|---|
|`chunk = 0`|[0,524288)|[2097152,2098176)|[2101248,2625388)|
|`chunk = 1`|[524288,1048576)|[2098176,2099200)|[2625388,3149528)|
|`chunk = 2`|[1048576,1572864)|[2099200,2100224)|[3149528,3673668)|
|`chunk = 3`|[1572864,2097152)|[2100224,2101248)|[3673668,4197804)|

通信通道 1 数据块 3 的步长为 524,140，而实际长度只有 524,136，末端裁掉 4 个元素。通信通道 0 尾圈四块正好 1,024 个元素。尾圈重算的是局部 chunkCount，外层 loopCount 保持最初算出的步幅。若候选块超出剩余范围，原语将负 nelem 钳为 0。

<a id="device-slices"></a>
<a id="24-gpuchunk-内再切-slice"></a>

### 2.5 GPU：在 chunk 内再切 slice

[Simple 原语的模板参数](../../src/device/all_reduce.h#L228-L236) · [genericOp](../../src/device/prims_simple.h#L179-L304)

名义每 step 131,072 个 32 位浮点数，每 slice 跨 2 step。每 chunk 安排 2 slices。实际片长的初值：

```text
sliceSize = max(ceil(nelem / (16 × SlicePerChunk)) × 16,
                (stepSize × StepPerSlice) / 32)
实际长度 = min(sliceSize, nelem − 已处理元素)
```

|选中的 chunk|nelem|sliceSize 初值|数据片 0 有效元素 / B|数据片 1 有效元素 / B|
|---|---:|---:|---|---|
|通信通道 0 首圈 数据块 0|524,288|262,144|262,144 / 1,048,576|262,144 / 1,048,576|
|通信通道 0 尾圈 数据块 3|1,024|8,192|1,024 / 4,096|0 / 0|
|通信通道 1 唯一一圈 数据块 3|524,136|262,080|262,080 / 1,048,320|262,056 / 1,048,224|

每片推进 2 step，空片也保留协议进度。通信通道 1 数据块 3 第二片的用户起点为 3,673,668 + 262,080 = 3,935,748。所有地址是用户数组元素下标，乘 4 才是相对字节偏移。

<a id="gpu-proxy-rdma"></a>

### 2.6 从 GPU slice 到 Proxy、IB：追同一块数据

限定 通信通道 0 的普通专用 NET 发送连接，历史 step 从 0 开始且无注册直通或共享缓冲；环位置 0 在每圈第一次发送 数据块 3，首圈本方向推进 24 step。第二圈 数据块 3 的两个 slice 见本节开头的数据布局图。step 24 和 26，分别用缓冲槽 0、2。第一片的数据源为 sendbuff + 2,100,224 个 32 位浮点数。这里不是以用户数组 offset 来选择连接 slot。

|阶段|第一个 slice|第二个 slice|
|---|---|---|
|用户数据|[2,100,224,2,101,248)|空|
|GPU 等可用空间|head + 8 ≥ 26|head + 8 ≥ 28|
|GPU 元数据|connFifo[0].size = 4096|connFifo[2].size = 0|
|专用协议区相对起点|0 × 524,288 字节|2 × 524,288 字节|
|数据处理后发布|tail = 26|tail = 28|
|Proxy 观察|size 与 tail 满足就绪条件，向 isend 传 4,096 字节|size 为 0 时也进入 isend，未发布槽的标记值是 −1|

[waitPeer / postPeer](../../src/device/prims_simple.h#L104-L177) · [GPU 搬运与空片推进](../../src/device/prims_simple.h#L221-L304) · [NET 发送 Proxy](../../src/transport/net.cc#L1327-L1495) · [NET 接收 Proxy](../../src/transport/net.cc#L1496)

发送端 GPU 写入长度并发布数据就绪进度；发送 Proxy 按连接状态提交 isend，test 后推进完成及槽位回收。接收 Proxy 先安排 irecv，等请求完成及必要 flush 后发布 tail；接收 GPU 消费再更新 head。两端各有自己的连接状态。GPU 直接写 peer/用户缓冲、共享 FIFO offset、NET 注册及 GPU 发起网络路径必须分别判断，不能强行套普通专用槽地址。

#### 两个 channel 的 Proxy 为什么推进不同的步数？

两阶段环形全归约（RingTwice） 的 nstepsPerLoop=2×(nranks−1)=6，nchunksPerLoop=4。Host 为每种 CBD 段分别调用 calcCollChunking，普通路径：

```text
proxyOp.loopSize = 1 × 4 × 2,097,152 = 8,388,608 字节
nLoops = ceil(channelSize / proxyOp.loopSize)
proxyOp.nsteps = 6 × nLoops × 4
```

|字段|通信通道 0|通信通道 1|
|---|---:|---:|
|loopOffset（B）|0|8,404,992|
|channelSize（B）|8,404,992|8,386,224|
|nLoops|2|1|
|nsteps|48|24|

这不是所有连接的合计，而是具有普通 Proxy 的一条相应方向连接的预算。GPU 每圈有 7 次本地原语调用（第一步仅发、最后一步仅收），每方向有 6 次 chunk 推进；不能按 7 计算单方向 nsteps。注册和特化路径可能改写步数。

[Proxy 字段与通道的绑定](../../src/enqueue/enqueue.cc#L825-L848) · [nsteps 计算](../../src/enqueue/enqueue.cc#L2464-L2494)

#### 这一片 4,096 字节怎样分给 QP？

假设内置 IB 后端在一个物理设备上使用 4 个 QP，且配置使**该请求使用全部 4 QP**，权重相同。不能仅因 NCCL_IB_QPS_PER_CONNECTION=4 就认定一个请求一定被四分。GetNqpsPerRequest 根据 splitDataOnQps 选择 nqps 或 nDataQps。

```text
length = min(reqs[r]->send.size - sendOffsets[r],
             DIVUP(DIVUP(reqs[r]->send.size * weights[origDevIndex],
                         100 * qpsPerDev[origDevIndex]),
                   IB_WRITE_CHUNK_ALIGNMENT) * IB_WRITE_CHUNK_ALIGNMENT)
```

|按请求选中的 QP 顺序|SGE 在本次 4,096 字节请求中的范围|有效字节|
|---|---|---:|
|0|[0, 1024)|1,024|
|1|[1024, 2048)|1,024|
|2|[2048, 3072)|1,024|
|3|[3072, 4096)|1,024|

这是一次请求内的 SGE payload 字节区间；WR、CQ、控制信息、物理网络包数另有尺度。同一个已注册内存区可以由多个请求、多个 QP 使用，不能据此认为 MR 数随切片或 QP 数线性增加。

[QP 选择](../../src/transport/net_ib/common.h#L450) · [权重、对齐与裁剪](../../src/transport/net_ib/p2p.cc#L179-L194) · [MR 注册与复用](../../src/transport/net_ib/reg.cc#L10) · [完整收发状态机与 1,000 字节 QP 算例](04-transport.md#net-completion)

<a id="algorithm-protocol-matrix"></a>

## 3. 常规算法和协议支持矩阵

依据 [设备函数生成器](../../src/device/generate.py#L104-L155)、[算法注册表](../../src/config/algorithm_registry.cc#L33-L53)、[常规模型支持表](../../src/tuning/cost_model.cc#L244-L272) 交叉核对。下面仅列常规五种集合通信操作，不包含批量广播或对称内核等独立路径。每格明确写出支持的协议，空缺不是尚未分析，而是这条常规组合没有实现。

|通信操作|环形算法 Ring|树形算法 Tree|集合网络直连 CollNetDirect|集合网络链式 CollNetChain|NVLink 交换机集合通信 NVLS|NVLink 交换机与树形结合 NVLSTree|并行聚合树 PAT|
|---|---|---|---|---|---|---|---|
|全归约 AllReduce|Simple、LL、LL128|Simple、LL、LL128|Simple|Simple|Simple|Simple|不支持|
|全收集 AllGather|Simple、LL、LL128|不支持|Simple|不支持|Simple|不支持|Simple|
|归约后分散 ReduceScatter|Simple、LL、LL128|不支持|Simple|不支持|Simple|不支持|Simple|
|广播 Broadcast|Simple、LL、LL128|不支持|不支持|不支持|不支持|不支持|不支持|
|归约到指定参与者 Reduce|Simple、LL、LL128|不支持|不支持|不支持|不支持|不支持|不支持|

总计 28 种：环形算法 15 种，树形算法 3 种，集合网络直连 3 种，集合网络链式 1 种，NVLink 交换机集合通信 3 种，NVLink 交换机与树形结合 1 种，并行聚合树 2 种。静态存在不代表运行时一定可用：还需满足硬件架构、数据类型、归约操作、拓扑、网络插件和配置。尤其不能因为 Host 的 calcCollChunking 中存在树形广播枚举就认定常规树形广播内核可用。

<a id="protocol-layout"></a>

## 4. 三种协议与七种算法的切分公式

![七种算法的数据地址组织与三种协议的物理缓冲布局](figures/algorithm-protocol-data-layout.svg)

<a id="protocol-capacity"></a>

### 4.1 三种协议的缓冲容量、数据片和进度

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

例如实际发送 481 个 FP32 元素，用户数据为 1,924 字节。Simple 按每片的实际数据登记，本例全部有效字节在第一片。LL 普通发送步登记 241 行 × 16 = 3,856 字节，LL128 登记 2 批 × 2,048 = 4,096 字节。末圈计算、就绪标记及周期清理的区别见 [Ring 三协议的 FIFO 跟踪](08-ring-protocols.md#fifo-lengths)。

<a id="connection-steps"></a>

#### 每种操作的连接进度步数

|通信操作、算法|普通协议：每数据块步数 / 每数据片步数|低延迟协议与128字节行低延迟协议|
|---|---|---|
|环形全归约、环形全收集、环形归约后分散|4 / 2（每块两片）|1 / 1|
|环形广播、环形归约到指定参与者|1 / 1|1 / 1|
|树形全归约|1 / 1|1 / 1|
|其余五种常规算法|1 / 1|不支持|
|普通点对点发送或接收|1 / 1|仅低延迟协议，1 / 1|

环形全收集的网络设备卸载路径还会选择 ProtoSimple<1,1>，不套普通环形全收集的四步公式。点对点设备数据块大小由单独的调度计算。

源码：[默认进度步数](../../src/include/coll_sizes.h#L15-L32)、[协议容量和分片](../../src/include/coll_sizes.h#L103-L142)、[三个协议缓冲初始化](../../src/init.cc#L1008)、[低延迟协议原语](../../src/device/prims_ll.h#L245)、[128 字节行低延迟协议原语](../../src/device/prims_ll128.h#L292)、[网络卸载](../../src/device/all_gather.h#L92-L99)。

<a id="device-variables"></a>

### 4.2 各算法设备函数的真实变量名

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

<a id="ring-data-layout"></a>

### 4.3 Ring：五种操作、15 种组合

普通路径先由主机端按照连续数据区间分配法（Continuous Byte Distribution，源码成员 cbd）计算每通道的区间，再由 GPU 解码。通道内算法不同，不能把全归约的四块一圈公式用于所有操作。

|通信操作|输入与输出布局|通道内一轮处理|数据地址及最终位置|
|---|---|---|---|
|全归约 AllReduce|每参与者输入与输出均为 count 个元素|一轮包含 nranks 个数据块，先归约后分发|gridOffset + elemOffset + chunk × chunkCount；所有参与者相同下标归约|
|全收集 AllGather|每参与者输入 count 个元素；输出 nranks × count|通道内每轮按一个贡献段中的数据块推进，环上转发不同贡献者的数据|段内地址 dataOffset；输出地址 dataOffset + rankDest × count|
|归约后分散 ReduceScatter|输入 nranks × count；输出 count|通道内每轮处理一个目标段中的数据块|输入 dataOffset + rankDest × count；本地最终输出 dataOffset|
|广播 Broadcast|根参与者输入 count；所有参与者输出 count|每轮一个数据块沿环传递|gridOffset + elemOffset；根发出，末端接收而不再转发|
|归约到指定参与者 Reduce|每参与者输入 count；根参与者输出 count|每轮一个数据块沿环归约|gridOffset + elemOffset；根写入最终结果|

变量解释：gridOffset 是当前通道在用户数组中的起点；elemOffset 是当前循环在通道内部的相对起点；chunk 是环内数据块编号；chunkCount 是一个数据块的名义元素数；dataOffset 是一个用户段内的地址；rankDest 是所处理用户段的全局参与者编号，不是环位置编号。全收集和普通广播的内部类型转换为 8 位整数后，内部一个元素就是一个字节，不能将其内部 count 再乘原始类型大小。

<a id="ring-same-input"></a>

#### 同一份 AllReduce 输入使用三种协议

每 rank 仍输入 4,197,804 个 FP32 元素，四个 rank、两个初始空通道，使用默认协议缓冲与普通 CBD。没有 tuner 覆盖 `chunkSize`。LL 的 `trafficPerByte` 从 2 变为 8，Host 分配 `cellSize` 和通道边界时也随之变化。

|源码变量或计算项|Simple|LL|LL128|
|---|---:|---:|---:|
|`elementsPerCell`（元素）|4096|1024|4096|
|`countLo`（元素）|2,101,248|2,099,200|2,101,248|
|`countHi`（元素）|2,096,556|2,098,604|2,096,556|
|`chunkCount` 初值（元素）|524,288|8,192|144,000|
|`loopCount`（元素）|2,097,152|32,768|576,000|
|通道 0 / 1 的 `nLoops`|2 / 1|65 / 65|4 / 4|
|通道 0 / 1 尾圈 `remCount`（元素）|4096 / 2096556|2048 / 1452|373248 / 368556|
|通道 0 / 1 尾圈 `chunkCount`（元素）|1024 / 524140|512 / 364|93312 / 92140|
|通道 0 / 1 尾圈 `chunk = 3` 的 `nelem`（元素）|1024 / 524136|512 / 360|93312 / 92136|
|通道 0 / 1 每普通代理连接方向的 `proxyOp->nsteps`|48 / 24|390 / 390|24 / 24|

全归约尾圈将本通道剩余元素向上均分给所有参与者，再向上对齐到 16 字节。全收集、归约后分散、广播和归约到指定参与者的普通环形循环是每次推进 chunkCount，末块直接裁短，不按参与者数重新均分。

[Ring 五种操作的四卡逐跳地址](02-ring.md#rank-addresses) 使用另一组小数组，适合逐个核对 `rankDest` 与全局 rank 槽位。[三种 Ring 协议的 FIFO 发送长度](08-ring-protocols.md) 使用 4,194,303 个 FP32 元素，给出 flag 和 warp 装填的完整推导。

源码：[AllReduce](../../src/device/all_reduce.h#L14-L81)、[AllGather](../../src/device/all_gather.h#L14-L112)、[ReduceScatter](../../src/device/reduce_scatter.h#L14-L77)、[Broadcast](../../src/device/broadcast.h#L14-L85)、[Reduce](../../src/device/reduce.h#L14-L74)。

<a id="tree-data-layout"></a>

### 4.4 树形算法（Tree）：全归约的三种协议

通道仍先由主机切成连续区间。不同于环形全归约，树形算法每次循环只处理一个数据块，而不是按参与者数排成一组块。所有树节点处理同一地址范围；叶节点向父节点发送，中间节点归约本地与孩子的贡献，根得到最终结果并沿树下发。

设备循环：elemOffset 每次加 chunkCount；offset = gridOffset + elemOffset；nelem = min(chunkCount, channelCount − elemOffset)。chunkCount 是名义块长，channelCount 是本通道有效元素数，nelem 是本次实际元素数。

仍用本章 Ring/Simple 算例的输入；树形 128 字节行低延迟协议额外假设两个服务器，每服务器两个参与者，未使用调优插件：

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

<a id="collnet-direct-data-layout"></a>

### 4.5 集合网络直连算法（CollNetDirect）：三种操作，仅普通协议

全归约使用 work->collnet.count（用户元素数）与 work->collnet.chunkCount（块元素数），不是普通连续区间的三个 count 字段。一个全局循环覆盖：通道数量 × 集合网络头参与者数量 × 名义块元素数。

![两个 channel、三个 head 在普通网络缓冲与注册用户缓冲中的地址布局](figures/special-layout.svg)

下表跟踪 AllReduce 的 reduce 线程组，满足 `hasDn` 且 `direct->out != -1`。取两个通道、三个 head、`chunkSize = 4` 个元素，第一轮 `gridOffset = 0`，共 24 个元素。

|通信通道与头参与者|普通网络缓冲地址范围|已注册网络用户缓冲地址范围|
|---|---|---|
|通信通道 0，头参与者 0|[0,4)|[0,4)|
|通信通道 0，头参与者 1|[4,8)|[8,12)|
|通信通道 0，头参与者 2|[8,12)|[16,20)|
|通信通道 1，头参与者 0|[12,16)|[4,8)|
|通信通道 1，头参与者 1|[16,20)|[12,16)|
|通信通道 1，头参与者 2|[20,24)|[20,24)|

`bid = ncclShmem.channelId - work->channelLo` 是任务内的通道编号，`direct->headRank` 是当前 head 在该组中的编号，`direct->nHeads` 是 head 数。reduce 线程组的 `offset` 公式如下。scatter 组也会按 `work->netRegUsed` 改变 `offsetBase` 和 `peerOffset`，两组要按相同条件对照。下一轮 `gridOffset` 增加 `loopSize`，本例为 24 个元素。末轮用 `size - offset` 裁剪 `nelem`。[线程分组](../../src/device/all_reduce.h#L248) · [Scatter 寻址](../../src/device/all_reduce.h#L278) · [Reduce 寻址](../../src/device/all_reduce.h#L296)

|条件|设备侧 `offset`（元素下标）|
|---|---|
|`work->netRegUsed == 0`|`gridOffset + (bid * direct->nHeads + direct->headRank) * chunkSize`|
|`work->netRegUsed == 1`|`gridOffset + (bid + direct->headRank * nChannels) * chunkSize`|

AllGather 与 ReduceScatter 先在同一网络轨道（rail，一组跨节点对应的 head）内切分，再还原用户缓冲里的全局 rank 段。`railGridOffset` 是本轮轨道内起点，`part` 是相对通道编号，`countPerRank` 是一个 rank 的段长度。经过 `railAllBeg = min(railGridOffset + part * chunkSize, nNodes * countPerRank)` 和 `railAllEnd = min(railAllBeg + chunkSize, nNodes * countPerRank)` 得到轨道内区间。跨节点段时，用 `denseToUserRank[node * nRails + rail]` 得到全局 `rank`，再算 `userOneBeg = rank * countPerRank + railOneOffset`。AllGather 映射到输出，ReduceScatter 从输入读取。

例如两服务器、每服务器两个轨道、每参与者段 4 个元素，固定轨道 1，假设映射顺序为参与者 0、1、2、3。轨道内区间 [3,6) 跨服务器边界：服务器 0 的段内 [3,4) 映射到用户段 1 的 [7,8)，服务器 1 的段内 [0,2) 映射到用户段 3 的 [12,14)。全收集内部可按字节执行；这里的数字只示范等长逻辑段映射。

主机按通信通道数、头参与者数、拓扑深度及消息规模缩小候选数据块，门槛分别涉及 131,072、65,536、32,768 字节，最后按协议编码粒度对齐。实际块大小必须提供具体拓扑参数。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2341-L2356)、[全归约](../../src/device/all_reduce.h#L248-L385)、[全收集](../../src/device/all_gather.h#L502-L673)、[归约后分散](../../src/device/reduce_scatter.h#L444-L601)。

<a id="collnet-chain-data-layout"></a>

### 4.6 集合网络链式算法（CollNetChain）：全归约，仅普通协议

使用集合网络专用工作项中的总元素数和块长。每轮覆盖通道数量 × 块元素数，当前通道的地址 = gridOffset + bid × chunkSize。bid 是相对通道编号。机内通过链的上游、下游连接逐级归约及分发，头参与者与集合网络连接。

例如两个通道、每块 4 元素、总计 19 元素：第一轮通道 0 处理 [0,4)，通道 1 处理 [4,8)；第二轮分别处理 [8,12)、[12,16)；第三轮分别处理 [16,19)、空区间。此处没有额外乘头参与者数。实际 Host 候选块长先限制到 256 KiB，再按链深和消息规模减半。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2356-L2367)、[设备循环](../../src/device/all_reduce.h#L638-L758)。

<a id="nvls-data-layout"></a>

### 4.7 NVLink 交换机集合通信算法（NVLS）：三种操作，仅普通协议

NVLS 使用支持集合通信的 NVLink 交换机及多播内存机制。通信头参与者负责不同数据范围；注册状态会改变 GPU 是否需要显式分发与收集数据。

单节点 AllReduce（`work->oneNode`）先解码连续通道区间，得到 `gridOffset`、`channelCount` 和 `chunkSize`。每轮推进 `loopCount = nvls->nHeads * chunkSize`。reduce 线程组用 `chunkOffset = elemOffset + nvls->headRank * chunkSize`，再算 `offset = gridOffset + chunkOffset`。例如 `gridOffset = 64`、`channelCount = 16`、两个 head、每块 4 个元素，head 1 两轮分别处理 [68,72) 和 [76,80)。尾圈将 `chunkSize` 换成按 16,384 字节对齐算出的 `lastChunkSize`。本地注册时，scatter 和 gather 组把显式搬运的 `nelem` 置为 0，head 的归约组仍按对应地址工作。

多节点 AllReduce 使用 `work->collnet.count` 和 `work->collnet.chunkCount`，每轮处理 `loopSize = nChannels * nvls->nHeads * chunkSize` 个元素。reduce 和 broadcast 线程组按通道再按 head 寻址，即以 `bid * nvls->nHeads + nvls->headRank` 为块编号。当 `work->regUsed && work->netRegUsed` 成立，块编号换成 `nvls->headRank * nChannels + bid`。[单节点线程组和尾块](../../src/device/all_reduce.h#L410-L456) · [多节点注册寻址](../../src/device/all_reduce.h#L486-L519)

全收集与归约后分散：单服务器走连续通道区间及多播原语；多服务器沿网络轨道范围切分，再根据服务器编号与轨道编号还原用户段（参见本节前面的 CollNetDirect 轨道例子）。不能按全归约的头参与者乘块长公式直接计算全部用户地址。

主机候选块受到 nvlsChunkSize、服务器数、带宽模型、并行操作数和注册状态约束。普通分支可能降至 65,536、32,768、16,384 字节；符合 NVLS 缓冲注册的全收集与归约后分散使用普通协议的单步缓冲容量作为候选块长。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2367-L2389)、[全归约](../../src/device/all_reduce.h#L390-L524)、[全收集](../../src/device/all_gather.h#L274-L500)、[归约后分散](../../src/device/reduce_scatter.h#L233-L442)。

<a id="nvls-tree-data-layout"></a>

### 4.8 NVLink 交换机与树形结合算法（NVLSTree）：全归约，仅普通协议

先在通道连续区间内按头参与者分块，服务器之间再按树的父子关系通信。每圈跨度 = nHeads × chunkCount；头参与者块地址 = gridOffset + elemOffset + headRank × chunkCount；尾圈对齐参数为 16 字节，与单服务器 NVLS 的 16,384 字节不同。

例如通道范围 [64,80)，两个头参与者、每块 4 个元素：第一轮头参与者 0 为 [64,68)，头参与者 1 为 [68,72)；第二轮分别是 [72,76)、[76,80)。相同头参与者的数据沿树归约与下发。真正可用的块大小受到 nvlsChunkSize、nvlsTreeMaxChunkSize、消息规模及特定架构条件约束。

源码：[Host 块长](../../src/enqueue/enqueue.cc#L2389-L2400)、[设备线程角色与循环](../../src/device/all_reduce.h#L527-L635)。

<a id="pat-data-layout"></a>

### 4.9 并行聚合树算法（PAT，Parallel Aggregated Trees）：两种操作，仅普通协议

全收集与归约后分散先确定连续通道区间，随后不再用固定环位置决定每一步，而由专门的调度生成器 PatAGAlgorithm（全收集）或 PatRSAlgorithm（归约后分散）生成 ncclPatStep 描述符。recvDim 和 sendDim 是接收与发送方向的通信维度；inpIx 和 outIx 是输入与输出下标；postRecv 和 postSend 指定何时发布进度。

例：四个服务器、每服务器一个参与者，每段 4 个元素，参与者 2 处理段内下标 1。全收集的若干有效接收步骤写到输出下标 13 和 5，分别对应参与者 3 和 1 的贡献；归约后分散的最终短输出下标仍是 1。完整五步轨迹见 [PAT 步骤专题](12-special-algorithms.md#pat-step-trace)。每服务器多个参与者时，跨服务器生成器改用服务器编号，段距为 count × localRanks（每服务器参与者数），并与本地 NVLS 阶段配合。

主机全收集的候选块在 chunkSize × nChannels × 32 > nBytes 且 chunkSize > 65,536 时减半；归约后分散将 32 换为 16。多参与者/服务器分支还会限制到 NVLS 单槽容量。

源码：[Host 调整](../../src/enqueue/enqueue.cc#L2408-L2439)、[全收集](../../src/device/all_gather.h#L117-L272)、[归约后分散](../../src/device/reduce_scatter.h#L82-L231)、[步骤生成器](../../src/include/collectives.h#L372)。

<a id="other-paths"></a>

## 5. 特殊执行路径

|路径|协议与切分方式|源码入口|
|---|---|---|
|批量广播（内部名称 AllGatherV）|满足条件的普通广播转成 `ncclTaskBcast`。环形设备实现支持三个协议，Simple 每块一片一步。按 `ringDepth` 决定哪个 rank 发送、转发或接收，每次取 `delta = min(works[w].bytes, chunkBytes)`，再减少剩余 `bytes`、增加累计 `bytes_done`。|[任务分流](../../src/enqueue/enqueue.cc#L2845-L2883)、[批量设备函数](../../src/device/all_gather_v.h#L24-L104)|
|点对点 Send / Recv|普通协议或低延迟协议，按发送/接收方向分别切消息；按 4096 字节对齐划分通道区间，再按设备块大小循环；同参与者配对可本地复制。|[设备切分](../../src/device/sendrecv.h#L17-L85)、[协议分派](../../src/device/sendrecv.h#L155-L175)|
|全交换 AlltoAll|常规路径先按目标参与者拆成发送与接收任务；每个对端段 count × 类型字节数，再套点对点切分。另有强制对称低延迟全交换内核。|[任务展开](../../src/enqueue/enqueue.cc#L3494-L3525)|
|收集到根 Gather|每个参与者发送本地段，根按参与者编号接收并拼接；再套点对点切分。|[任务展开](../../src/enqueue/enqueue.cc#L3526-L3538)|
|从根分散 Scatter|根按参与者编号切输入段，逐对端发送；各参与者接收本地段，再套点对点切分。|[任务展开](../../src/enqueue/enqueue.cc#L3539-L3551)|
|对称内存通信内核及通用设备内核|算法注册表另列对称全归约 5 个、全收集 7 个、归约后分散 6 个，以及通用环形/树形和对称全交换等候选。它们不是本章 28 种常规组合的简单别名，数据分配与访问路径需要独立分析。|[算法注册表](../../src/config/algorithm_registry.cc#L54-L98)、[模型表](../../src/tuning/cost_model.cc#L272-L312)|
|复制引擎集合通信|满足能力、窗口注册、策略和规模等条件时可进入复制引擎路径。按窗口偏移和目标 rank 槽位写入。[四卡复制引擎 AllGather 与分层传输](15-copy-engine-allgather.md)。|[任务分流](../../src/enqueue/enqueue.cc#L3442-L3469)、[全收集特化](../../src/enqueue/enqueue.cc#L3552-L3563)|
|单边 RMA 与设备侧 GIN|RMA 按窗口内偏移、目标 peer、signal 和 context 描述访问。GIN 从设备侧接口按网络后端、设备通信器及连接上下文推进。|[RMA 与 GIN 源码入口](12-special-algorithms.md#rma-gin-paths)|

逐个追踪对端分段、4 KiB 对齐和 10,000 字节算例见 [P2P 与 AlltoAll](04-transport.md#peer-partition)。

<a id="version-comparison"></a>

## 6. 2.12.12 与 2.32.6 数据切分对照

|比较点|2.12.12（参考章节）|2.32.6（本章普通 CBD 路径）|
|---|---|---|
|切分顺序|每轮全局跨度，按 bid 和 rank chunk 在该轮排地址|Host 先切连续 channel 区间，GPU 在各自区间内循环|
|Ring Simple 名义循环跨度|loopSize=2×4×524288=4,194,304 元素（全操作）|loopCount=4×524288=2,097,152 元素（单 channel）|
|本例尾部|全局第二轮剩 3500 元素，旧线程参数下 realChunkSize=512|通信通道 0 第二圈剩 4096，通信通道 1 唯一一圈剩 2,096,556；尾块按 16 字节 对齐|
|地址公式|gridOffset+(bid×nranks+chunk)×realChunkSize（旧 Simple）|gridOffset+elemOffset+chunk×chunkCount|
|工作描述|ncclWorkElem 的 bid/nChannels 等字段，旧工作 FIFO|ncclDevWorkColl.cbd、ncclDevWorkBatch、kernelArgs 与 channelMask|
|协议槽元数据|sizesFifo / offsFifo（旧版字段）|connFifo[slot].size / offset / mode（新版普通 Simple）|
|每通道普通代理连接方向预算|48 / 48 step|48 / 24 step|
|IB 请求切分|旧版按参与 QP 数等分并对齐|新版考虑设备权重、实际参与请求的 QP 及 128 字节 对齐|

**结论：** 新旧版的 Ring ReduceScatter + AllGather 通信思想仍在；变化最大的是 Host 与 Device 之间对用户数组区间的描述方式、每通道独立循环、尾块对齐以及任务打包。分析新版不能从旧版的全局 gridOffset、bid 或 lastChunkSize 推导地址。

<a id="verification-scope"></a>

### 源码和算例核验范围

28 种常规组合由设备函数生成器、算法注册表及常规模型表交叉核对。统一 4,197,804 元素的算例覆盖 Ring 和 Tree 的三种协议。CollNet、NVLS、NVLSTree 与 PAT 使用各自标明拓扑、注册状态或块长的算例。对称内存只列相关内核入口，复制引擎另有完整的 [AllGather 专题](15-copy-engine-allgather.md)。

符号定义、源文件行号和 CPU 测例入口见 [离线阅读与核验](06-verification.md)。CPU 桩可核对数组区间和调用次序。实际 GPU 内存序、RDMA 可见性和吞吐量需要硬件验证。
