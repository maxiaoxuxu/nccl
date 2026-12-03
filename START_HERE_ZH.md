# NCCL 2.32.6 中文源码分析

**新版完整数据切分主线（与 2.12.12 同输入对照）：** [Host 提交 → CBD → Device chunk/slice → Proxy → RDMA](docs/zh_CN/13-host-device-data-split.md)。包含逐层数据区间、尾圈、FIFO 和三个 Ring 协议的算例。

**算法和协议完整分类（28 种常规组合）：** [七种算法、三种协议、五种操作的数据切分详解](docs/zh_CN/14-data-split-by-algorithm-protocol.md)。包含中文术语、支持矩阵、逐算法地址公式和特殊路径。

[复制引擎怎样完成四卡 AllGather](docs/zh_CN/15-copy-engine-allgather.md) 从组内成员和单边远端写讲起，沿同一块 4096 字节数据追踪地址、单播、组播和完成通知。

第一次阅读，先看[数据到底切几层](docs/zh_CN/01-data-layout.md)，再看[四个 rank 怎样把同一块归约并传回所有 GPU](docs/zh_CN/02-ring.md)。两章都能从图直接回到本分支源码。

[同一个末块换 LL 或 LL128](docs/zh_CN/08-ring-protocols.md) · [四节点双树与尾块](docs/zh_CN/07-tree-allreduce.md) · [全仓目录与按问题导航](docs/zh_CN/README.md) · [初始化到 kernel](docs/zh_CN/03-execution.md) · [跨机与 QP/MR](docs/zh_CN/04-transport.md) · [文件与符号索引](docs/zh_CN/05-index.md) · [单文件离线阅读器](docs/zh_CN/reader.html) · [Source Insight、VS Code 和核验方法](docs/zh_CN/06-verification.md)

[六个候选怎样选出实际通道](docs/zh_CN/09-tuning.md) · [五种 Ring 的四卡逐跳地址](docs/zh_CN/10-ring-addresses.md) · [Graph、Proxy 和 IB 的完成时序](docs/zh_CN/11-completion.md) · [CollNet、NVLS、PAT 的不同地址公式](docs/zh_CN/12-special-algorithms.md)

GitHub 在线看 Markdown 和 SVG。离线搜索请下载 reader.html，用现代浏览器打开；也可在源码中搜索“中文图解”找到逐项说明。
