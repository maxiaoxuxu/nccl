# NCCL 2.32.6 中文源码分析

第一次阅读，从[数据切分的五个层次](docs/zh_CN/01-data-layout.md)开始，再看[用同一份输入从 Host 追到 GPU、Proxy 和 RDMA](docs/zh_CN/13-host-device-data-split.md)。主章按 Host 划分区间、提交 work、GPU 切分和 Proxy 推进的顺序展开，并列出 [28 种常规算法与协议组合](docs/zh_CN/13-host-device-data-split.md#algorithm-protocol-matrix)以及 [2.12.12 与 2.32.6 的公式对照](docs/zh_CN/13-host-device-data-split.md#version-comparison)。

|想弄清的问题|阅读入口|
|---|---|
|通信器怎样建环、建树并提交 GPU 工作？具体算法和通道数怎么选？|[初始化到 kernel](docs/zh_CN/03-execution.md) · [拓扑与调优](docs/zh_CN/09-tuning.md)|
|Ring 怎么按全局 rank 排用户缓冲区？换协议后 FIFO 发多少字节？|[五种 Ring 的逐跳地址](docs/zh_CN/02-ring.md) · [Simple、LL 和 LL128](docs/zh_CN/08-ring-protocols.md)|
|换成 Tree、CollNet、NVLS、PAT 或复制引擎时，地址和执行方式怎样变？|[Tree AllReduce](docs/zh_CN/07-tree-allreduce.md) · [CollNet、NVLS 的数据切分](docs/zh_CN/13-host-device-data-split.md#collnet-direct-data-layout) · [PAT 逐步轨迹](docs/zh_CN/12-special-algorithms.md#pat-step-trace) · [复制引擎 AllGather](docs/zh_CN/15-copy-engine-allgather.md)|
|跨机传输怎么分片？什么时候能复用缓冲、释放计划？|[P2P、NET/IB、QP/MR 与完成时序](docs/zh_CN/04-transport.md)|
|如何按源码目录、函数名或行号查找？|[完整阅读地图](docs/zh_CN/README.md) · [文件与符号索引](docs/zh_CN/05-index.md) · [单文件离线阅读器](docs/zh_CN/reader.html) · [Source Insight、VS Code 和核验方法](docs/zh_CN/06-verification.md)|
