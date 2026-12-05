# P2P、NET/IB 数据传输、完成与资源回收

要追踪 `struct ncclTransport` 的缓冲区申请、映射和注册、Host 赋值和 GPU 取槽，先读[五种传输中转缓冲区图解](16-transport-staging-buffers.md)。本章接着讲 P2P 消息分段、NET 完成时序和 IB QP/MR。

<a id="peer-partition"></a>

## Send/Recv 及普通 AlltoAll 的分区

![按 peer 切，再按方向切 part](figures/p2p.svg)

普通 AlltoAll 的 API count 表示**给每个 peer 的元素数**。在 taskAppend 的 P2P 展开分支中，对每个 r 生成一个 send 和一个 recv。源码为第 `r` 个 peer 计算字节起点 `r × info->count × ncclTypeSize(info->datatype)`，分别加到 `sendbuff` 和 `recvbuff` 基址。在 rank a 上发送段 b 对应 rank b 的接收段 a。例如三 rank、每段两个 int32，rank 2 给 rank 1 发送本地字节 [8,16)，目标是 rank 1 接收缓冲中的 [16,24)。这是普通展开路径；强制的对称 AlltoAll kernel 另有可用性检查。[AlltoAll 展开](../../src/enqueue/enqueue.cc#L3494-L3525)

|分区|变量、单位与生产者|消费者及边界|
|---|---|---|
|单向 peer 消息|sendBytes/recvBytes 为字节；peer 可以不同。scheduleP2pTasksToPlan 配对该轮任务，addP2pToPlan 给每个方向安排通道|ncclDevWorkP2p 独立保存 send/recv 地址、长度、目标和通道数。[Host](../../src/enqueue/enqueue.cc#L974) · [设备描述](../../src/include/device.h#L220)|
|消息 → 通道 part|nParts 取对应方向的 nSendChannels 或 nRecvChannels。channelBase 与总 P2P 通道数定义 part 到 channel 的循环映射|part=(channelId−channelBase) & (nP2pChannels−1)；仅 part<nParts 的方向有工作。partBytes=alignUp(ceil(bytes/nParts),4096)，首尾都裁到 bytes。[映射](../../src/include/device.h#L239) · [应用到指针和长度](../../src/device/sendrecv.h#L75)|
|part → 单次收发|以字节 cursor 从 part 起点向后推进，每次取 min(chunkSize,bytes−cursor)|普通路径解码 u32fp8 字段，大块注册路径按条件用 NCCL_MAX_NET_SIZE；读写两个方向各自的设置。[runSend / runRecv](../../src/device/sendrecv.h#L17)|

图中的 10,000 B/3 parts 是给区间辅助函数的示例输入。partBytes=4,096，所以最后一份是 1,808 B。如果分配的 part 比有效页更多，末端可能得到空区间。

## 什么时候进入 CPU Proxy

![GPU 就绪、插件收发和完成回收](figures/transport.svg)

selectTransport 会检查 P2P、SHM、NET 等连接能力。即使两个 rank 运行同一个 Ring，具体边也可能采用不同的 transport。下面跟踪选中 NET、内置 IB 插件、常规 CPU 代理推进的边。

发送 GPU 在 FIFO 发布待发送的有效长度和进度，发送代理通过 NET 插件提交请求。以跨节点 AllReduce、内置 IB 为例，可以分别观察 NIC 请求完成、GPU 消费 FIFO 槽，以及 CUDA stream 上整个集合通信完成。每一阶段有各自的进度和通知。

[发送进度](../../src/transport/net.cc#L1327) · [接收进度](../../src/transport/net.cc#L1496) · [IB 插件接口表](../../src/transport/net_ib/common.cc#L244) · [批发送](../../src/transport/net_ib/p2p.cc#L83) · [CQ 完成事件](../../src/transport/net_ib/p2p.cc#L956)

<a id="net-completion"></a>

![接收槽在网络、可见性和 GPU 消费之间的状态](figures/completion.svg)

## 一份网络请求怎样走完收发两端？

|位置|计数器推进条件|完成这一步以后谁能行动|
|---|---|---|
|发送方 posted|有空槽且不超过 maxDepth，按 sliceSteps 预留下一次工作|GPU 可生产这一段待发数据|
|发送方 transmitted|上游已经生产、协议就绪条件满足；isend 返回有效 request|网络插件推进该次请求，后续调用 test|
|发送方 done|网络 test 报完成，按分支更新发送侧可复用进度|后续步骤可重新使用对应发送资源|
|接收方 posted|准备好地址、大小、tag、MR 句柄，irecv 成功给出请求；支持时多个 sub 可合并|网络可写入本地目的范围|
|接收方 received|test 报接收完成并给出各 sub 的实际字节数|按协议和资源特性检查 GPU 可见性|
|接收方 transmitted|必要的 flush 已完成；发布接收端 tail|GPU 原语可以消费这一段|
|接收方 done|观察本地 GPU 推进的 sendMem->head；若插件提供 irecvConsumed，再通知插件|槽位可回收；sub 达到 nsteps 后退出此操作|

`sub->base` 是连接上本次操作的起点；posted/received/transmitted/done 是相对 step 进度，每次可加 `sliceSteps`。例如 base=8、NCCL_STEPS=8，接收进度从 0 开始，首个数据槽为 (8+0)%8=0；发布 tail 时仍使用绝对进度。环形下标绕回零后，绝对进度能区别两次对同一槽的访问。[发送状态机](../../src/transport/net.cc#L1327) · [提交 isend](../../src/transport/net.cc#L1440) · [接收 irecv](../../src/transport/net.cc#L1622) · [接收 test](../../src/transport/net.cc#L1650) · [发布 tail](../../src/transport/net.cc#L1734) · [消费确认](../../src/transport/net.cc#L1755)

接收侧只有在总字节数大于零、协议为 Simple 且 GDR 资源要求 flush 时才进入相应分支。有 gdcFlush 时执行规定的读回路径；否则调用插件 iflush，异步请求还需 test。内置 IB 的 test 会轮询 CQ。看见 CQE 后，若问题是「GPU 何时读到这个槽」，下一处应看 flush 和 tail；若问题是「槽何时可重用」，再看 GPU 的 head。[flush 条件与实现](../../src/transport/net.cc#L1661) · [IB flush](../../src/transport/net_ib/p2p.cc#L571) · [轮询 CQ](../../src/transport/net_ib/p2p.cc#L926)

## 从一个网络请求再切到多个 QP

![1000 字节请求如何拆成两份 WR 数据](figures/qp.svg)

|量|含义|由谁决定、流向哪里|
|---|---|---|
|nQpsPerDev、vProps.ndevs|每个底层设备期望的 QP 数；逻辑设备包含的物理设备数|连接建立时计算 localNqps、remoteNqps，取较大值写 base.nqps；base.nDataQps 取两端物理设备数较大者。[协商](../../src/transport/net_ib/connect.cc#L966)|
|base.nqps、nDataQps、splitDataOnQps|连接已建的数据 QP 规模、按设备并行的数量、是否用全部 QP 分摊一个请求|GetNqpsPerRequest 在 splitDataOnQps==1 时返回 nqps，否则返回 nDataQps。随后按请求和局部序号选具体 QP。[请求选择](../../src/transport/net_ib/common.h#L450)|
|weights、qpsPerDev、sendOffsets|原设备的带宽权重、该设备分摊的请求 QP 数、当前请求已分派字节数|每 QP 计划长度按权重和数量计算，向上对齐 128 B，再裁到剩余字节。同设备同权且两条 QP 的 1,000 B 请求先发 512 B，再发 488 B。[实际切分](../../src/transport/net_ib/p2p.cc#L179)|
|lkey、rkey、mhandle|本地 SGE 的访问 key、远端目标区间的 key、网络插件的注册句柄|发送选择适用设备的 key。一个已注册区间可以服务多个 slice、多个请求和多条 QP。[WR 设置](../../src/transport/net_ib/p2p.cc#L175)|
|mrCache、addr、pages、refs|按物理设备查找已注册的页区间；命中后增加引用计数|未命中时才调用实际注册 API。fd、设备能力、relaxed ordering 影响所走的注册分支。[注册与复用](../../src/transport/net_ib/reg.cc#L10)|

<a id="qp-request-example"></a>

### 一条连接上的 4 个 QP 怎样分一笔 1,000 字节的请求？

固定一个有方向的 sendComm/recvComm，两端各 1 个物理设备，`NCCL_IB_QPS_PER_CONNECTION=4`，两端协商结果均为 4，不计可选 flush 等附加资源。建立阶段先按本地和远端设备数、QP 配置算 nqps，在两端创建匹配的数据 QP。请求阶段另行读取 splitDataOnQps 选择本请求使用的数量。[建立](../../src/transport/net_ib/connect.cc#L966) · [创建发送端 QP](../../src/transport/net_ib/connect.cc#L733) · [请求选择](../../src/transport/net_ib/common.h#L450)

|条件|给这笔请求的 QP 数|该请求各数据片的字节数|
|---|---:|---|
|splitDataOnQps=0，nDataQps=1|1|1,000。后续请求根据 id 轮换可用 QP。|
|splitDataOnQps=1，nqps=4|4|256、256、256、232。单设备权重为 100%，每片理想值 250 B，向上对齐 128 B，再裁到剩余字节。|

MR 缓存覆盖当前请求的页范围时复用注册。释放句柄会减小引用计数，最后一个引用退出时才注销该条缓存里的 MR。双向连接、多设备、控制缓冲和可选 flush 各有独立的资源来源。

[分片公式](../../src/transport/net_ib/p2p.cc#L179) · [QP 轮换](../../src/transport/net_ib/common.h#L479) · [注册](../../src/transport/net_ib/reg.cc#L10) · [注销](../../src/transport/net_ib/reg.cc#L102)

因此增加 NCCL_IB_QPS_PER_CONNECTION，直接影响的是连接的 QP 配置。相同设备上重复使用已注册缓冲时，MR 缓存仍可命中。完整资源预算另外取决于实际 NET 连接、共享方式、缓冲、设备数以及按需创建的 flush QP。源码能计算单次分段并找到资源的分配点；网线上实际包数还受设备、MTU 和重传等因素影响。[创建数据 QP](../../src/transport/net_ib/connect.cc#L725) · [按需 flush QP](../../src/transport/net_ib/connect.cc#L1382)

<a id="plan-lifetime"></a>

## CUDA Graph 捕获改变了谁持有计划

|时刻|普通提交|CUDA Graph 捕获|
|---|---|---|
|建计划|workStorageType 初选 Fifo。每个 kernel 对 FIFO 的外部 work 预算至多其一半。|plan->persistent 为真，初选 Persistent，外部预算使用捕获路径的上限。|
|装入 work|若参数空间能同时容纳 batch 和 work，则直接嵌入 Args；其余 work 用循环 FIFO，重用前检查空间。|小 work 同样可进 Args；超出参数空间的 work 使用可跨 replay 存活的设备存储。|
|启动前|uploadWork 按实际存储类型设置 workBuf 和偏移。一般 kernel 的 grid.x 是 channelMask 的置位数，block.x 来自 threadPerBlock。|图记录 launch 和必要的 host/proxy 操作；对持久计划加引用并把 destructor 注册到捕获图。|
|何时回收|host 路径把可回收 plan 交给 callbackQueue。FIFO 的生产和消费位置单独维护。|graph 释放相应用户对象时，persistentDestructor 将计划交回 callbackQueue，reclaimPlan 减引用并按存储类型清理；一次 replay 返回后仍可再次执行。|

源码定位：[最初选择](../../src/enqueue/enqueue.cc#L1758) · [预算](../../src/enqueue/enqueue.cc#L1798) · [改用 Args 的条件](../../src/enqueue/enqueue.cc#L245) · [三种上传分支](../../src/enqueue/enqueue.cc#L1400) · [注册析构](../../src/enqueue/enqueue.cc#L1919) · [回收](../../src/enqueue/enqueue.cc#L1624) · [grid](../../src/enqueue/enqueue.cc#L1950)

<a id="communicator-reclaim"></a>

## 谁负责整个 communicator 的收尾？

ncclCommFinalize 检查通信器就绪和重复 finalize，提交 commDestroySync 工作。它切换到该通信器的 GPU、同步内部 stream，并处理相关引用和回调。ncclCommDestroy 提交 commReclaim。共享同一进程内通信器组的 rank 通过计数协调，最后到达的处理该组尚未完成的同步、停止相应服务并清理各通信器。调某个 collective 的数据依赖时要回到用户 CUDA stream 和对应的事件；调 graph 销毁后的资源滞留时看 persistentRefs 和 callbackQueue；调 communicator 整体退出则看 commReclaim。[Finalize](../../src/init.cc#L3323) · [同步](../../src/init.cc#L3239) · [Destroy](../../src/init.cc#L3450) · [组内回收](../../src/init.cc#L3374)
