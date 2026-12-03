# NCCL 2.32.6：从 Host 提交到 GPU 数据切分、Proxy 与 RDMA

本章按 [2.12.12 的 Host、GPU 与 Proxy 数据分片图解](https://github.com/maxiaoxuxu/nccl2.12.12.1/blob/codex/nccl-2.12.12-full-source-walkthrough/docs/zh_CN/14_Host代理_GPU数据传输与分片.md) 的阅读顺序重新推导。旧版公式不是新版的源码证据。当前源码定位基线为 [8f35276](https://github.com/maxiaoxuxu/nccl/commit/8f352769840a556b4cbb96e633c4ebd8a36483ee)，版本由 [version.mk](../../makefiles/version.mk#L10-L14) 确认为 2.32.6。

**读法：** 先从一段真实长度的用户数据算出每层地址，再看 Host 如何提交这些参数，最后追踪其中一片怎样进入 NET。其他算法和协议统一进入 [按通信操作、算法与协议分类的数据切分详解](14-data-split-by-algorithm-protocol.md)，逐项覆盖 28 种常规组合及特殊路径。

## 阅读前：源码变量原名与中文解释（图上必须保留变量原名）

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

图上、公式中和数值表中优先使用完整的源码变量名，例如 chunk、chunkSize、chunkCount、loopSize、loopCount、sliceSize、gridOffset；中文仅作解释，不作为变量的替代标签。不使用 C0、ch0 等自造缩写。32 位浮点数每个元素占 4 字节；所有未注明字节的地址区间均按元素下标理解。

## 核心变量对照：先区分 Host 与 Device 的单位

下面的每个值都对应第 1 节的 AllReduce / Ring / Simple 算例（4 ranks、2 channels、float、普通 CBD 路径、无调优插件）。Host 的 calcCollChunking 在普通 CBD 分配完成后，分别对首、中、末通道类别传入 nChannels=1；不能把通信任务的两个实际通道再乘一次。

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

特别注意：上述 Host 与 Device 的单位只对指定函数与路径成立。例如 CollNetDirect 的设备函数也存在 chunkSize 和 loopSize，但二者以元素计，不是 Host 的字节变量。各算法真实变量的对照见[第 14 章](14-data-split-by-algorithm-protocol.md)。

## 1. 同旧版输入：一份数据到底切几次？

固定 4 个通信参与者、每 rank 的输入为 4,197,804 个 32 位浮点数（16,791,216 字节），环形算法（Ring）+ 普通协议（Simple），2 条工作 channel，单个任务从 通信通道 0 开始且无历史负载，普通 CBD 与专用 NET FIFO；协议缓冲 4 MiB（每 MiB 为 1,048,576 字节），无 tuner 修改 chunk，环顺序 0→1→2→3→0。以上为便于版本对照的算例条件，不代表所有机器实际选择。各地址使用半开区间，单位未标注时为 32 位浮点数 元素。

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

### 1.1 Host：先求两个 channel 的连续区间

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

### 1.2 Host：再算每个区间的基准 chunk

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
|chunkCount|GPU 32 位浮点数 元素/chunk|524,288|
|loopCount|GPU 32 位浮点数 元素/满圈/通道|2,097,152|

Host 对 首通道、末通道 分别以 nChannels=1 调用 calcCollChunking；传入的 nBytes 为该段的实际用户字节数（这里不是调度负载）。设备用 ncclCollCbdPart 解码当前通道的区间及基准 chunkCount。

### 1.3 GPU：通信通道 0 有两圈，通信通道 1 只有一圈

[解码 CBD](../../src/include/device.h#L313-L336) · [runRing](../../src/device/all_reduce.h#L14-L81) · [尾圈 16 字节 对齐](../../src/include/coll_sizes.h#L135-L142)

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
|数据块 0|[0,524288)|[2097152,2098176)|[2101248,2625388)|
|数据块 1|[524288,1048576)|[2098176,2099200)|[2625388,3149528)|
|数据块 2|[1048576,1572864)|[2099200,2100224)|[3149528,3673668)|
|数据块 3|[1572864,2097152)|[2100224,2101248)|[3673668,4197804)|

通信通道 1 数据块 3 的步长为 524,140，而实际长度只有 524,136，末端裁掉 4 个元素。通信通道 0 尾圈四块正好 1,024 个元素。尾圈重算的是局部 chunkCount，外层 loopCount 保持最初算出的步幅。若候选块超出剩余范围，原语将负 nelem 钳为 0。

### 1.4 GPU：chunk 内再切 slice

[Simple 原语的模板参数](../../src/device/all_reduce.h#L228-L236) · [genericOp](../../src/device/prims_simple.h#L179-L304)

名义每 step 131,072 个 32 位浮点数，每 slice 跨 2 step。每 chunk 安排 2 slices。实际片长的初值：

```text
sliceSize = max(ceil(nelem / (16 × SlicePerChunk)) × 16,
                (stepSizeElements × StepPerSlice) / 32)
实际长度 = min(sliceSize, nelem − 已处理元素)
```

|选中的 chunk|nelem|sliceSize 初值|数据片 0 有效元素 / B|数据片 1 有效元素 / B|
|---|---:|---:|---|---|
|通信通道 0 首圈 数据块 0|524,288|262,144|262,144 / 1,048,576|262,144 / 1,048,576|
|通信通道 0 尾圈 数据块 3|1,024|8,192|1,024 / 4,096|0 / 0|
|通信通道 1 唯一一圈 数据块 3|524,136|262,080|262,080 / 1,048,320|262,056 / 1,048,224|

每片推进 2 step，空片也保留协议进度。通信通道 1 数据块 3 第二片的用户起点为 3,673,668 + 262,080 = 3,935,748。所有地址是用户数组元素下标，乘 4 才是相对字节偏移。

## 2. Host 怎么提交给 Device：传的是描述符，不是把张量复制给 kernel

![已有 Host 提交、任务队列和执行图](figures/host.svg)

```mermaid
flowchart TD
 A["ncclAllReduce：sendbuff / recvbuff / count / datatype"] --> B["ncclInfo → ncclTaskColl：调优、选算法协议"]
 B --> C["scheduleCollTasksToPlan：算 CBD / chunk"]
 C --> D["ncclDevWorkColl：指针、channelLo、channelHi（首末通道编号）、cbd.count 与 chunkGrains"]
 C --> P["ncclProxyOp：channelId、channelSize、loopOffset、nsteps"]
 D --> E["ncclAddWorkBatchToPlan → finishPlan → uploadWork"]
 E --> F["kernelArgs / workBuf：Args、Fifo 或 Persistent"]
 F --> G["ncclLaunchKernel：grid.x = popcount(channelMask)"]
 G --> H["GPU：blockIdx.x → 实际 channelId"]
 H --> I["loadWorkBatchToShmem → funcId → runRing"]
 I --> J["ncclCollCbdPart：gridOffset / channelCount / chunkCount"]
 J --> K["Primitives：读原用户数据，归约或写出"]
 P --> Q["ncclProxySaveOp / ncclProxyStart：需要代理的连接"]
 K --> R["协议缓冲与连接进度"]
 Q --> R
 R --> S["NET 插件 isend / irecv / test"]
```

[API](../../src/collectives.cc#L192) · [计划构造](../../src/enqueue/enqueue.cc#L658) · [finishPlan](../../src/enqueue/enqueue.cc#L254-L264) · [uploadWork](../../src/enqueue/enqueue.cc#L1403-L1478) · [launch](../../src/enqueue/enqueue.cc#L1947-L1965) · [设备入口](../../src/device/common.h#L430-L495)

|Host 产生的信息|交接对象|Device / Proxy 如何使用|
|---|---|---|
|sendbuff、recvbuff、归约参数|ncclDevWorkColl|GPU 原语直接根据指针和元素 offset 访问用户缓冲|
|channelLo、channelHi（首末通道编号）、countLo、countMid、countHi（首、中间、末通道元素数）|ncclDevWorkColl.cbd|ncclCollCbdPart 解出连续区间|
|chunkSize / grainSize|chunkGrainsLo、chunkGrainsMid、chunkGrainsHi（首、中间、末通道块长编码）|乘 grainSize/sizeof(T) 还原为元素数|
|devFuncId、work offset|ncclDevWorkBatch|loadWorkBatchToShmem 取 work，按 funcId 分派|
|channelMask、threadPerBlock|ncclKernelPlan / ncclDevKernelArgs|CUDA grid 及 block；block 编号对应位图第几个置位|
|每通道字节区间、步骤|ncclProxyOp|仅为需要代理的 transport 安排连接推进|

新版同一份 work 可以被多个 channel 的 batch 引用，存储分三路：参数区能容纳时用 Args；普通 FIFO 路径使用 workFifoBuf/workFifoBufDev；持久计划可用 Persistent 专用设备存储。三者是**工作描述符**的存放路径，不是通信 payload 的连接 FIFO。旧版每通道 workFifo 与 bid 的叙述不能直接迁移。Graph、持久化与释放时序见 [03-execution](03-execution.md) 和 [11-completion](11-completion.md)。

## 3. 从 GPU slice 到 Proxy、IB：追同一块数据

限定 通信通道 0 的普通专用 NET 发送连接，历史 step 从 0 开始且无注册直通或共享缓冲；环位置 0 在每圈第一次发送 数据块 3，首圈本方向推进 24 step。第二圈 数据块 3 的两个 slice 如图 1：step 24 和 26，分别用 缓冲槽 0、2；第一片的数据源为 sendbuff + 2,100,224 个 32 位浮点数。这里不是以用户数组 offset 来选择连接 slot。

|阶段|第一个 slice|第二个 slice|
|---|---|---|
|用户数据|[2,100,224,2,101,248)|空|
|GPU 等可用空间|head + 8 ≥ 26|head + 8 ≥ 28|
|GPU 元数据|connFifo[0].size = 4096|connFifo[2].size = 0|
|专用协议区相对起点|0 × 524,288 字节|2 × 524,288 字节|
|数据处理后发布|tail = 26|tail = 28|
|Proxy 观察|size 与 tail 满足就绪条件，处理实际长度|零数据仍按协议推进；不能把 0 当作未登记|

[waitPeer / postPeer](../../src/device/prims_simple.h#L104-L177) · [GPU 搬运与空片推进](../../src/device/prims_simple.h#L221-L304) · [NET 发送 Proxy](../../src/transport/net.cc#L1327-L1495) · [NET 接收 Proxy](../../src/transport/net.cc#L1496)

发送端 GPU 写入长度并发布数据就绪进度；发送 Proxy 按连接状态提交 isend，test 后推进完成及槽位回收。接收 Proxy 先安排 irecv，等请求完成及必要 flush 后发布 tail；接收 GPU 消费再更新 head。两端各有自己的连接状态。GPU 直接写 peer/用户缓冲、共享 FIFO offset、NET 注册及 GPU 发起网络路径必须分别判断，不能强行套普通专用槽地址。

### 3.1 为什么同一操作两个 Channel 的 Proxy 步数不一样？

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

### 3.2 同一片 4096 字节 如何继续分给 QP？

假设内置 IB 后端在一个物理设备上使用 4 个 QP，且配置使**该请求使用全部 4 QP**，权重相同。不能仅因 NCCL_IB_QPS_PER_CONNECTION=4 就认定一个请求一定被四分。GetNqpsPerRequest 根据 splitDataOnQps 选择 nqps 或 nDataQps。

```text
本次网络请求 4096 字节（不是整段用户张量）
  ├─ 网络队列对 0: [   0,1024)  1024 字节
  ├─ 网络队列对 1: [1024,2048)  1024 字节
  ├─ 网络队列对 2: [2048,3072)  1024 字节
  └─ 网络队列对 3: [3072,4096)  1024 字节

每 QP 长度 = min(剩余字节,
                alignUp(ceil(请求字节 × deviceWeight /
                             (100 × qpsPerDev)),128))
```

这是一次请求内的 SGE payload 字节区间；WR、CQ、控制信息、物理网络包数另有尺度。同一个已注册内存区可以由多个请求、多个 QP 使用，不能据此认为 MR 数随切片或 QP 数线性增加。

[QP 选择](../../src/transport/net_ib/common.h#L450) · [权重、对齐与裁剪](../../src/transport/net_ib/p2p.cc#L179-L194) · [MR 注册与复用](../../src/transport/net_ib/reg.cc#L10)

## 4. 换协议或算法：哪些切分公式保留，哪些变化？

**完整支持矩阵、七种算法逐项的地址公式与具体示例、树形三协议的统一输入计算：** [数据切分分类详解](14-data-split-by-algorithm-protocol.md)。本节保留环形全归约算例作为快速对照。

用同一个 4,197,804 32 位浮点数 输入。以下 Simple/LL/LL128 都限定默认协议缓冲、无 tuner 覆盖、普通 CBD、两个空通道的 Ring AllReduce。LL 的负载权重变成 8，故通道区间也不同。

|量|普通协议（Simple）|低延迟协议（LL）|128 字节行低延迟协议（LL128）|
|---|---:|---:|---:|
|每 cell 32 位浮点数|4096|1024|4096|
|Lo 元素数|2,101,248|2,099,200|2,101,248|
|Hi 元素数|2,096,556|2,098,604|2,096,556|
|名义 chunk 32 位浮点数|524,288|8,192|144,000|
|本通道名义 loop 32 位浮点数|2,097,152|32,768|576,000|
|通信通道 0 / 通信通道 1 圈数|2 / 1|65 / 65|4 / 4|
|通信通道 0 / 通信通道 1 尾圈剩余|4096 / 2096556|2048 / 1452|373248 / 368556|
|通信通道 0 / 通信通道 1 尾圈块步长|1024 / 524140|512 / 364|93312 / 92140|
|通信通道 0 / 通信通道 1 尾圈 数据块 3 有效元素|1024 / 524136|512 / 360|93312 / 92136|
|通信通道 0 / 通信通道 1 每普通代理连接方向 step|48 / 24|390 / 390|24 / 24|

LL 的有效数据只占行的一半；LL128 每个 128 字节 行有 120 字节 数据，实际发送长度还受 warp 装填粒度影响。不能直接把 Simple 的 slice 字节数换个协议名。完整 flag、warp slice 和相同末尾元素的算例见 [08-ring-protocols](08-ring-protocols.md)。

|通信路径（完整分类见第 14 章）|用户数据的切分方法|继续阅读|
|---|---|---|
|树形全归约（Tree AllReduce）|CBD 通道区间内，每次处理一个 chunk；树上父子访问同一用户区间，上行归约下行分发；不再乘 nranks 作为设备循环步幅|[07-tree-allreduce](07-tree-allreduce.md)；[runTreeUpDown/Split](../../src/device/all_reduce.h#L86-L180)|
|环形全收集（Ring AllGather）|一个 rank 的贡献段内按通道、chunk 切分；输出按全局贡献者 rank 编址|[10-ring-addresses](10-ring-addresses.md)；[all_gather.h](../../src/device/all_gather.h)|
|环形归约后分散（Ring ReduceScatter）|一个 rank 的输出段内按通道、chunk 切；输入叠加对应目标 rank 的段偏移|[10-ring-addresses](10-ring-addresses.md)；[reduce_scatter.h](../../src/device/reduce_scatter.h)|
|环形广播与归约到指定参与者|通道区间内循环取块，分别沿 root 相关路径分发/归约|[10-ring-addresses](10-ring-addresses.md)；[broadcast.h](../../src/device/broadcast.h)、[reduce.h](../../src/device/reduce.h)|
|集合网络、NVLink 交换机集合通信、并行聚合树|CollNet 有独立 work 成员；NVLS/PAT 的 head 或 step 描述符改变地址及进度公式，不可把 Ring 的 rank chunk 直接套上|[12-special-algorithms](12-special-algorithms.md)|
|点对点发送和接收、普通全交换|先按 peer 和方向切消息（B），再按 channel part 切（4 KiB 对齐），再按设备 chunkSize 取实际字节；注册大块、对称 kernel 有独立分支|[04-transport](04-transport.md)；[sendrecv.h](../../src/device/sendrecv.h#L17-L85)|

第 14 章新增全部常规算法协议矩阵及树形三协议同输入算例。专项章节各自有明确算例条件，部分使用 4,194,303 而不是本章的 4,197,804 个 32 位浮点数；读数值时先看输入，不应将两个算例的末块混用。本章的统一输入数值表仅覆盖三种 Ring 协议，不声称已经用同一组拓扑重新实测所有特化路径。

## 5. 2.12.12 与 2.32.6 数据切分对照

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

## 6. 检查与限制

本章逐式核对当前分支的 channel.cc、enqueue.cc、device.h、all_reduce.h、coll_sizes.h、prims_simple.h、NET 与 IB 切分源文件；同输入下的三种 Ring 协议的 channel 边界、尾圈和步数经独立整数计算复核。没有在真实 GPU/IB 上运行，没有把理论步数当成实测请求数或带宽。现有离线 reader 与源码注释索引仍用于原章节，本章新增在线 Markdown 与 SVG，不代表离线索引已经重新生成。

已有 CPU 复现入口见 [06-verification](06-verification.md)；本次独立算术复核与既有程序的完整运行是两件事。
