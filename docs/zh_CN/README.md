# NCCL 2.32.6 中文源码阅读地图

|建议顺序|要解决的问题|章节|
|---|---|---|
|1. 数据布局|一份输入切几层？`countLo`、`countMid`、`countHi` 如何形成区间？|[数据切分入门，含多通道与空尾块算例](01-data-layout.md)|
|2. 端到端算例|Host 怎样划分通道并提交 work？GPU 如何处理尾圈和 slice？Proxy 如何提交 RDMA 请求？|[数据切分主章，含三协议对照、28 种组合与旧版对照](13-host-device-data-split.md)|
|3. 初始化和选型|通信器怎样建环、建树、放置 work？拓扑和消息大小如何影响算法、协议与通道数？|[初始化到 kernel](03-execution.md) · [通道与调优](09-tuning.md)|
|4. Ring 与 Tree|全局 rank 和环位置怎么影响地址？三协议怎样装填最后一块？Tree 的父子关系怎样决定上下行？|[五种 Ring 的逐跳地址](02-ring.md) · [Ring 三协议](08-ring-protocols.md) · [Tree AllReduce](07-tree-allreduce.md)|
|5. 其他算法与执行路径|注册如何改变 CollNet、NVLS 的寻址？PAT 一步读写哪里？复制引擎如何完成 AllGather？|[CollNet、NVLS 的数据切分](13-host-device-data-split.md#collnet-direct-data-layout) · [PAT 逐步轨迹与 RMA、GIN](12-special-algorithms.md) · [复制引擎 AllGather](15-copy-engine-allgather.md)|
|6. 传输缓冲区与资源回收|P2P、SHM、NET、COL、NVLS 怎样申请中转区，怎样交给 GPU？网络请求和 QP 又如何完成与回收？|[五种传输中转缓冲区图解](16-transport-staging-buffers.md) · [P2P、NET/IB、QP/MR 与完成时序](04-transport.md)|
|随时查阅|按文件、类型、函数、行号搜索，或复核图与算例|[文件与符号索引](05-index.md) · [离线阅读器](reader.html) · [编辑器定位与核验](06-verification.md)|

## 按源码目录阅读

|源码位置|负责的问题|可沿着哪个对象继续追踪|
|---|---|---|
|[src/collectives.cc](../../src/collectives.cc)、[src/enqueue](../../src/enqueue)|API 组装、任务分类、调优、排队、计划|ncclInfo → ncclTaskColl / P2P → ncclDevWorkColl 或 ncclDevWorkP2p|
|[src/init.cc](../../src/init.cc)、[src/bootstrap.cc](../../src/bootstrap.cc)、[src/graph](../../src/graph)|rank 建组、交换信息、发现设备路径、为各算法构图|comm->topo → ncclTopoGraph → channel 的 ring/tree|
|[src/tuning](../../src/tuning)、[src/plugin](../../src/plugin)|协议与算法候选、性能模型和插件接口|tuning input → bestTuning → task.algorithm/protocol/nWarps|
|[src/channel.cc](../../src/channel.cc)、[src/include/device.h](../../src/include/device.h)|通道资源、布局计算与设备 work 描述|cells → countLo/Mid/Hi → partOffset/partCount|
|[src/group.cc](../../src/group.cc)、[src/device](../../src/device)|按计划 launch，CUDA 设备侧解析 batch 并执行原语|channelMask → block → channelId → RunWorkColl → Primitives|
|[src/transport](../../src/transport)、[src/proxy.cc](../../src/proxy.cc)、[src/register](../../src/register)|传输选择、异步推进、网络插件、注册|connector / proxyOp → NET request → QP/WR；注册句柄按内存范围关联|
|[src/devcomm](../../src/devcomm)、[src/nccl_device](../../src/nccl_device)、[src/gin](../../src/gin)、[src/rma](../../src/rma)|设备 communicator、设备通信接口、GPU 发起网络与远端内存操作|从对应 API 或 backend 入手，和普通 Ring CPU Proxy 路径分别查阅|
|[src/ras](../../src/ras)、[src/diagnostics](../../src/diagnostics)、[src/misc](../../src/misc)|运行状态、诊断、通用设施|适用于故障分析与资源回收跟踪|
|[plugins](../../plugins)、[bindings](../../bindings)、[contrib](../../contrib)、[docs/examples](../examples)|外部插件示例、语言绑定、扩展与用法|从示例调用公共 API，再接入上面的核心库路径|

基线为 [ad2d192](https://github.com/maxiaoxuxu/nccl/commit/ad2d192c1f279aefcaf340f67e07880b65a1116b)。沿用 [2.12.12 参考分支](https://github.com/maxiaoxuxu/nccl2.12.12.1/tree/codex/nccl-2.12.12-full-source-walkthrough) 的源码内注释、图解、函数步骤索引、编辑器定位和离线阅读方式。本分支的文件、字段、公式和跳转行号对应 2.32.6。
