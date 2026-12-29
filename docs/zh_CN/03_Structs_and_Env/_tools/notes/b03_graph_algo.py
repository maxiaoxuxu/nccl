# -*- coding: utf-8 -*-
"""b03_graph_algo：第 3 章（拓扑感知与图搜索，20 个类型）+ 第 6 章（集合算法步骤描述，10 个类型），共 30 个类型。
严格对照 NCCL 2.28.9 源码（src/include/graph.h、src/graph/topo.h、src/graph/topo.cc、
src/graph/paths.cc、src/graph/search.cc、src/graph/connect.cc、src/graph/xml.h、src/graph/xml.cc、
src/include/collectives.h、src/enqueue.cc、src/proxy.cc、src/transport/net.cc、
src/device/all_gather.h、src/device/reduce_scatter.h、src/device/prims_simple.h 等）核实编写。"""

CHAPTER_INTRO = {
    'C03': (
        '这一章回答初学者读 NCCL 源码时最经典的一个问题：**“NCCL 怎么知道我的机器里哪几块 GPU 有 NVLink、哪块网卡离哪张卡最近，并自动画出最快的 Ring / Tree / NVLS 通信路线？”**\n\n'
        '整个拓扑感知与搜路流程分为清晰的 **4 个阶段**，本章 20 个类型正好对应这 4 步：\n'
        '1. **阶段一：硬件探测 → XML 树（`xml.h` / `xml.cc`）**\n'
        '   - NCCL 先扫描 Linux `/sys/devices`、NVML、网卡插件以及 x86 CPUID（两个匿名联合体），也可以直接加载用户提供的 [[env:NCCL_TOPO_FILE]]，把本机的 CPU、PCIe 交换芯片、GPU、NVSwitch、网卡全部存进轻量级内存池 [[ncclXml]] 与树节点 [[ncclXmlNode]]。\n'
        '   - 解析 XML 时用分发项 [[xmlHandler]] 递归读取各标签，用 [[kvDict]] 做字符串与枚举整数互转，网卡融合（NIC Fusion）时用 [[xmlNodeStack]] 查找多张物理网卡的最近公共 PCIe 祖先。\n'
        '2. **阶段二：XML 树 → 内存拓扑图与全源最短路（`topo.h` / `topo.cc` / `paths.cc`）**\n'
        '   - `ncclTopoGetSystemFromXml()` 把 XML 转成挂载在 [[ncclComm.topo]] 上的图结构 [[ncclTopoSystem]]：按 6 种硬件类型（`GPU/PCI/NVS/CPU/NIC/NET`）分成 6 个 [[ncclTopoNodeSet]]，每个硬件是一个 [[ncclTopoNode]]，硬件之间的直连线是 [[ncclTopoLink]]。\n'
        '   - 随后 `ncclTopoComputePaths()` 借助 BFS 队列 [[ncclTopoNodeList]] 预算出任意节点到每张 GPU / 网卡的最优路径 [[ncclTopoLinkList]]（带宽、跳数和路径等级 `PATH_NVL/PIX/PXB/PXN/PHB/SYS`），供 GDR 判定（[[ncclTopoGdrMode]]）、每卡选网卡策略（[[netDevsPolicy]]）和网卡融合参数包（[[ncclTopoNetInfo]]）查询。\n'
        '3. **阶段三：回溯图搜索 → 各算法路线图（`search.cc` / `graph.h`）**\n'
        '   - `ncclTopoCompute()` 在 [[ncclTopoSystem]] 上回溯搜寻最优通路：每挑下一张 GPU 时用 [[ncclGpuScore]] 综合跨机网卡带宽、机内带宽与跳数打分排序，把搜出来的通道数、估算带宽、机内 GPU 序列和跨机网卡配对写入 [[ncclTopoGraph]]（存放在 [[ncclComm.graphs]] 数组中，分别对应 Ring、Tree、CollNet、NVLS 等算法）。\n'
        '4. **阶段四：本机摘要广播 → 拼出全集群通道连接（`connect.cc`）**\n'
        '   - `ncclTopoPreset()` 把本机各通道的入口/出口 GPU 和相邻关系摘录进 [[ncclTopoRanks]]，经 Bootstrap `allGather3` 交换给全集群；随后 `ncclTopoPostset()` 把所有节点的本机段首尾相接，最终填进第 5 章看到的 [[ncclChannel]]（[[ncclRing]] / [[ncclTree]] / [[ncclNvls]]）。\n\n'
        '**建议阅读顺序：** [[ncclTopoSystem]] → [[ncclTopoNodeSet]] / [[ncclTopoNode]] → [[ncclTopoLink]] / [[ncclTopoLinkList]] → [[ncclTopoGraph]] → [[ncclTopoRanks]] → [[ncclXml]] / [[ncclXmlNode]] → 其余策略枚举与辅助结构。'
    ),
    'C06': (
        '这一章全部定义在 `src/include/collectives.h`，共 10 个类型，专门负责**把抽象的集合通信算法拆解成每一步（Step）可执行的地址、偏移与收发指令**，分为两大独立模块：\n\n'
        '1. **流水线通信槽与 Ring 网络零拷贝地址步进器**\n'
        '   - [[ncclConnFifo]]：挂在 [[ncclConnInfo.connFifo]] 上、长度为 `NCCL_STEPS`（8）的环形控制槽，充当 GPU kernel 与 CPU Proxy 线程（或拷贝引擎）之间的“每步交接单”，传递每步实际字节数 `size`、共享缓冲偏移 `offset` 和工作模式 `mode`。\n'
        '   - [[RingAlgorithm]] 及其 3 个派生类 [[RingARAlgorithm]]（AllReduce）、[[RingAGAlgorithm]]（AllGather）、[[RingBCAlgorithm]]（Broadcast）：专门用于 **Ring 网络用户缓冲零拷贝（Network Buffer Registration）**。传统模式中网卡总是固定读写 4MB 中间 FIFO 槽；开启零拷贝后网卡要直接读写用户显存，不同步数对应的显存偏移和内存注册句柄（`sendMhandle` / `recvMhandle` / `srecvMhandle`）都在变化。CPU 在入队阶段（`src/enqueue.cc:711-715`）构造对应子类交给 Proxy 线程，Proxy 每推进一步就调用 `getNextSendAddr()` / `getNextRecvAddr()` 精确算出当前步的地址与长度。\n'
        '2. **PAT（Parallel Aggregated Trees，并行聚合树）算法状态机**\n'
        '   - 在数千到上万张 GPU 的超大集群中，传统的 Ring 算法需要 `N-1` 步，中小消息会被延迟拖垮；**PAT** 是 NCCL 引入的 `O(log N)` 步并行的二项树聚合算法，专门加速大规模集群下的 ReduceScatter 与 AllGather。\n'
        '   - 在 GPU 端，每个线程块分出 1 个专门的计算线程（第 512 号线程）运行 [[PatRSAlgorithm]] 或 [[PatAGAlgorithm]] 状态机，把每一步怎么收、怎么算、怎么发写入共享内存 [[ncclPatShmem]] 里的环形队列 [[ncclPatStep]]；其余 512 个 worker 线程按并行度 `parallelFactor` 分组并行消费这些步骤，并借助 [[ncclPatPeer]] 缓存按二进制维度（`2^0, 2^1, ..., 2^31`）排布的收发连接状态。CPU Proxy 线程（`src/proxy.cc:647,681`）也运行同一份状态机以保持步调一致。\n\n'
        '**建议阅读顺序：** [[ncclConnFifo]] → [[RingAlgorithm]] → [[RingARAlgorithm]] / [[RingAGAlgorithm]] / [[RingBCAlgorithm]] → [[ncclPatShmem]] → [[ncclPatStep]] / [[ncclPatPeer]] → [[PatRSAlgorithm]] / [[PatAGAlgorithm]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# C03：第一部分 —— 核心拓扑图模型（ncclTopoSystem / NodeSet / Node / Link）
# ==============================================================================

N[455] = dict(
    expect='ncclTopoSystem',
    zh='硬件拓扑总图',
    key=True,
    brief='整台机器（或 MNNVL 多机直连域）的硬件拓扑总图，挂载在 ncclComm.topo 上，是路径计算与搜路的基础地图。',
    what=(
        'NCCL 在初始化通信器时，必须先摸清“硬件长什么样”：有几块 GPU、几块网卡、它们分别插在哪颗 CPU（NUMA 节点）和哪颗 PCIe 交换芯片下面、哪些 GPU 之间有 NVLink 或 NVSwitch、单条链路带宽有多大。\n\n'
        '`ncclTopoSystem` 就是把 [[ncclXml]] 里的树形硬件描述整理成的一张**内存无向带权图**，挂载在 [[ncclComm.topo]] 上：\n'
        '- 所有硬件节点按 6 种类型（`GPU=0`、`PCI=1`、`NVS=2`、`CPU=3`、`NIC=4`、`NET=5`）分门别类存放在 `nodes[6]` 数组中（每类一个 [[ncclTopoNodeSet]]）。\n'
        '- 每个 [[ncclTopoNode]] 通过 `links[]` 记录直接相连的邻居，并在 `ncclTopoComputePaths()` 后填好 `paths[]` 全源最优路径表。\n'
        '- 在普通集群中，一张 `ncclTopoSystem` 描述**当前单台物理机**；在 GB200 NVL72 等 **MNNVL（多机 NVLink）** 集群中，它还能把同一个 NVLink 域内的多台主机合并到一张图里，靠 `hostHashes` 与 `systemId` 区分各台主机。'
    ),
    life='在 `ncclTopoGetSystem()`（`src/graph/topo.cc`）中从 XML 构造并挂载到 [[ncclComm.topo]]；随后依次经过 `ncclTopoComputePaths()`（算路径）、`ncclTopoTrimSystem()`（裁掉不在当前通信器里的 GPU/无用节点）、`ncclTopoComputePaths()`（重算）与 `ncclTopoSearchInit()`（算 `maxBw`/`totalBw`）；通信器销毁时由 `ncclTopoFree()` 释放。',
    analogy='如果把一次集合通信比作多辆货车在城市里运货，`ncclTopoSystem` 就是整座城市的**高精交通路网地图**：标出了所有仓库（GPU）、立交桥（PCIe Switch/NVSwitch）、高速收费站（网卡 NET）以及每条道路的车道宽度（带宽）。',
    m={
        'systemId': '当前进程所在物理主机在本拓扑图里的编号（`int`，`0` 到 `nHosts-1`，在 `src/graph/topo.cc:698` 按本机 `localHostHash` 查表确定）。普通单机拓扑中恒为 `0`；在多机合并的 MNNVL 拓扑里，用它配合 `NCCL_TOPO_ID_SYSTEM_ID(node.id)` 就能识别哪些 GPU/网卡属于“本机”。',
        'hostHashes': '长度为 `NCCL_TOPO_MAX_NODES`（576）的 `uint64_t` 数组，按顺序记录这张拓扑图所包含的每台物理主机的 64 位哈希指纹（来自 [[ncclPeerInfo.hostHash]]，`src/graph/topo.cc:505-506`）。`hostHashes[systemId]` 即本机哈希。',
        'nHosts': '这张拓扑图中实际包含的物理主机台数（`int`）。普通集群中为 `1`；在 MNNVL 多机 NVLink 域中可大于 `1`（例如 18 台 compute tray 组成 NVL72）。当 `nHosts` 大于 1 时，`search.cc:513` 会据此决定是否启用跨机分散选卡逻辑。',
        'nodes': '长度为 `NCCL_TOPO_NODE_TYPES`（6）的 [[ncclTopoNodeSet]] 数组，按硬件类别分区存放全部图节点：下标 `GPU(0)` 存所有 GPU、`PCI(1)` 存 PCIe 交换芯片/网桥、`NVS(2)` 存 NVSwitch、`CPU(3)` 存 NUMA 域、`NIC(4)` 存物理网卡芯片、`NET(5)` 存网卡逻辑端口（插件暴露的 `netDev`）。',
        'maxBw': '单张 GPU 在当前场景下的**最大单条出边/通路带宽**（`float`，单位 GB/s，由 `ncclTopoSearchInit()` 在 `src/graph/search.cc:39-49` 计算）。若存在跨机通信（`inter != 0`），取所有 GPU 到 `NET` 网卡的最大带宽；若纯机内通信，取 GPU 到 GPU 的最大带宽；单卡时取 `LOC_BW`（5000.0）。它决定了搜索器尝试单通道速度时的上限。',
        'totalBw': '单张 GPU 拥有的**总聚合带宽上限**（`float`，单位 GB/s，在 `src/graph/search.cc:40-50` 由 `getTotalBw()` 计算，等于该卡所有 NVLink 带宽之和或 PCIe 带宽与 C2C 带宽中的较大者）。搜索器用它约束 `单通道速度 × 通道数` 不超过硬件物理总带宽。',
        'inter': '是否需要跨节点（经过网络）通信的标志（`int`，`0` 表示纯本机/同域内通信，`1` 表示存在远端节点需要走 `NET` 网卡）。在 `src/graph/paths.cc:802` 中判定：`system->nodes[GPU].count == comm->nRanks ? 0 : 1`（图里包含全部 rank 就无需跨网）。',
    },
)

N[454] = dict(
    expect='ncclTopoNodeSet',
    zh='同类拓扑节点集合',
    brief='按硬件类别归档的定长节点数组容器，ncclTopoSystem 用 6 个这样的集合分别管理 GPU/PCI/NVS/CPU/NIC/NET。',
    what=(
        '`ncclTopoNodeSet` 是 [[ncclTopoSystem.nodes]] 的元素类型。与其把 GPU、CPU、PCIe 交换机和网卡混在一个数组里每次遍历过滤，'
        'NCCL 选择按 6 种节点类型各放一个 `ncclTopoNodeSet`，这样遍历所有 GPU 只需扫描 `system->nodes[GPU].nodes[0 .. count-1]`，代码简洁且缓存局部性极好。'
    ),
    life='内嵌在 [[ncclTopoSystem.nodes]] 中随拓扑图分配与释放；由 `ncclTopoCreateNode()` 递增 `count` 添加节点，由 `ncclTopoRemoveNode()` 删除无用节点并前移填补。',
    m={
        'count': '当前类别下已填入的有效节点数量（`int`，范围 `0` 到 `NCCL_TOPO_MAX_NODES` 即 576）。例如 8 卡机器上 `system->nodes[GPU].count == 8`。',
        'nodes': '长度为 `NCCL_TOPO_MAX_NODES`（576）的 [[ncclTopoNode]] 数组，连续存放该类别的全部硬件节点；有效元素为 `nodes[0 .. count-1]`。',
    },
)

N[448] = dict(
    expect='ncclTopoNode',
    zh='硬件拓扑图节点',
    key=True,
    brief='拓扑图里的一个具体硬件实体（GPU、网卡端口、CPU/NUMA、PCIe 桥、NVSwitch 或物理 NIC），含专属属性、直连边和预计算路径表。',
    what=(
        '`ncclTopoNode` 是 [[ncclTopoSystem]] 这张硬件地图上的**顶点（Vertex）**。为了用统一的数据结构表示 6 种截然不同的硬件，'
        '它采用经典的“类型标签 + 匿名联合体（Tagged Union）”设计：\n'
        '- 顶部 `type` 与 `id` 标识节点类别和全局唯一编号（高 8 位存主机 `systemId`，低 56 位存本机 `localId` 如 PCIe busId）。\n'
        '- 中间匿名 `union` 根据 `type` 分别激活 `gpu`、`net`、`cpu`、`pci` 四个子结构之一（`NVS` 和 `NIC` 只需公共字段，无额外专属字段）。\n'
        '- 底部保存图论核心信息：直接相连的物理链路 `links[0..nlinks-1]`、预计算好的到全图所有 GPU/NET 的最短路径表 `paths[6]`，以及回溯图搜索时防止重复经过同一张 GPU 的位图标记 `used`。'
    ),
    life='内嵌在 [[ncclTopoNodeSet.nodes]] 中；节点属性在 `ncclTopoGetSystemFromXml()`（`src/graph/topo.cc`）中解析填充；直连边 `links` 由 `ncclTopoConnectNodes()` 写入；路径表 `paths[]` 在 `ncclTopoComputePaths()`（`src/graph/paths.cc`）中用 `ncclCalloc` 分配并在 `ncclTopoFree()` 中逐一释放。',
    analogy='就像地铁线路图上的一个站点档案卡：正面写着站点类型（换乘枢纽/火车站/普通站）和站名编号，背面贴着专属属性（如果是火车站就写月台数和限速），底下还附着“直达邻站列表”和一张提前算好的“到全城各站最快换乘指南”。',
    sections={
        'type': '① 节点公共身份（类别与全局编号）',
        'gpu': '② 硬件专属属性（匿名 union：按 type 四选一）',
        'nlinks': '③ 邻接边、全源路径表与搜索标记',
    },
    m={
        'type': '节点硬件类型编号（`int`，定义在 `src/graph/topo.h:39-44`）：`GPU=0`、`PCI=1`（PCIe 交换芯片/桥）、`NVS=2`（NVSwitch）、`CPU=3`（实际对应一个 NUMA 域）、`NIC=4`（物理网卡芯片）、`NET=5`（网络插件暴露的逻辑网卡设备，可直接收发跨机流量）。',
        'id': '64 位全局节点唯一标识（`int64_t`）。由宏 `NCCL_TOPO_ID(systemid, localid)` 拼成：高 8 位（第 56~63 位）存放主机号 `systemId`，低 56 位存放本机 ID（GPU/PCI/NIC 通常编码自 PCIe Bus ID，CPU 存 NUMA ID，NET 存网卡聚合 ID）。',
        'gpu': '当 `type == GPU` 时有效的匿名子结构体，保存这张 GPU 的物理设备号、通信器 rank、算力架构与 GPUDirect RDMA 支持标志。',
        'gpu.dev': '该 GPU 在本机上的物理设备索引（`int`，来自 NVML / CUDA 设备号，例如 `0..7`）。在 `ncclTopoDevToRank()`（`src/graph/topo.h:251`）中用于本机设备号与 rank 互查。',
        'gpu.rank': '该 GPU 在当前通信器里的全局 rank 编号（`int`，`0..comm->nRanks-1`；不属于本通信器的 GPU 会被 `ncclTopoTrimSystem()` 裁掉）。',
        'gpu.cudaCompCap': '该 GPU 的 CUDA 计算能力代号（`int`，计算方式为 `major * 10 + minor`，如 V100=`70`、A100=`80`、H100=`90`、B200=`100`）。用于查表估算单条 NVLink 带宽（`ncclTopoNVLinkBw()`）及判断是否需要 GDR Flush（`paths.cc:521`，SM90 及以上不需要）或启用 P2P Read。',
        'gpu.gdrSupport': '该 GPU 硬件本身是否具备 GPUDirect RDMA 能力（`int`，`0` 不支持、`1` 支持，来自 XML 的 `gdr` 属性，`topo.cc:415`）。开启 GDR 需要 GPU 与网卡两端 `gdrSupport` 都为 `1`（`paths.cc:429-430`）。',
        'net': '当 `type == NET` 时有效的匿名子结构体，保存网络插件暴露的逻辑网卡（或虚拟融合网卡）设备号、带宽、延迟、GDR/CollNet 能力与就近 GPU 信息。',
        'net.dev': '该网卡在网络插件（[[ncclNet_v11_t|ncclNet_t]] / [[ncclCollNet_v11_t|ncclCollNet_t]]）里的设备编号（`int`，传入 `getProperties(dev)` / `listen(dev)` 使用）。',
        'net.pciId': '该网卡所在 PCIe 路径的 64 位哈希指纹（`uint64_t`，在 `topo.cc:391` 由 PCIe 总线号哈希得到），供搜路阶段在 `crossNic == 0` 时判断两张网卡是否落在同一条 PCIe 总线位置（`search.cc:567`）。',
        'net.asic': '该网卡物理 ASIC 芯片（GUID / 硬件唯一 ID）的 64 位标识（`uint64_t`）。多端口网卡（例如双口 InfiniBand HCA）的两个端口共享相同的 `asic` 但 `port` 不同；搜路时用 `asic + port` 判定两条链路是否复用同一网口（`search.cc:688-689`）。',
        'net.port': '物理网卡上的端口号（`int`，如 InfiniBand HCA 的 Port 1 / Port 2）。配合 `asic` 精确区分双口网卡的各个物理端口。',
        'net.bw': '该网卡的单向可用带宽（`float`，单位 GB/s，例如 100Gb/s 约 `12.0`，400Gb/s 约 `48.0`，来自插件 `props.speed` 换算）。',
        'net.latency': '该网卡上报的基础网络传输延迟（`float`，单位微秒，来自 XML `latency` 属性，`topo.cc:375`；搜路后抄入 [[ncclTopoGraph.latencyInter]] 供代价模型估算通信耗时）。',
        'net.gdrSupport': '该网卡是否支持 GPUDirect RDMA（`int`，`0` 不支持、`1` 支持）。在 `topo.cc:1356` 判定：插件支持 `NCCL_PTR_CUDA`，或系统支持 DMA-BUF 且插件支持 `NCCL_PTR_DMABUF`。',
        'net.collSupport': '该网卡是否支持集合卸载网络 **CollNet / SHARP**（`int`，`0` 不支持、`1` 支持，来自 XML `coll` 属性）。搜索 CollNet 图时（`graph->collNet == 1`），`search.cc:679` 会跳过 `collSupport == 0` 的普通网卡。',
        'net.maxChannels': '该网卡在拓扑层面允许承载的最大通信通道数上限（`int`，来自网卡插件属性 `maxComms` 或 XML `maxconn`，避免单卡建立过多 QP 导致性能退化）。',
        'net.localGpu': '与这张网卡物理距离最近的本机 GPU 在 `nodes[GPU]` 中的下标（`int`，由 `paths.cc:761` 调用 `ncclTopoGetLocalGpu()` 预计算）。搜索跨机通道时，优先从该 `localGpu` 出入这张网卡以减少 PCIe 跨桥和 PXN 转发。',
        'cpu': '当 `type == CPU`（NUMA 域）时有效的匿名子结构体，保存 CPU 架构、厂商、型号与所属核心亲和性掩码。',
        'cpu.arch': 'CPU 指令集架构编码（`int`，定义在 `src/include/graph.h:58-61`）：`NCCL_TOPO_CPU_ARCH_X86(1)`、`POWER(2)`、`ARM(3)`、`MIXED(4)`。不同架构的跨 NUMA 带宽与 PCIe 行为不同。',
        'cpu.vendor': 'CPU 厂商编码（`int`，定义在 `src/include/graph.h:62-65`）：`INTEL(1)`、`AMD(2)`、`ZHAOXIN(3)`、`MIXED(4)`。例如 Intel 平台上的 GPU P2P 流量会考虑 `INTEL_P2P_OVERHEAD`（6/5 开销系数）。',
        'cpu.model': 'CPU 具体微架构型号编码（`int`，定义在 `src/include/graph.h:66-70`），如 Intel `BDW(1)`、`SKL(2)`、`SRP(3)`、`ERP(4)` 或兆芯 `YONGFENG(1)`，用来查表估算跨 Socket 的 QPI/UPI/ZPI 互联带宽（`topo.cc:80-92`）。',
        'cpu.affinity': 'Linux 线程亲和性位图（`cpu_set_t`，来自 XML 的 `affinity` 属性，`topo.cc:522`），标明了这个 NUMA 域包含哪些逻辑 CPU 核。NCCL 用它把 Proxy 代理线程绑定到离对应 GPU/网卡最近的 CPU 核心上，降低跨 NUMA 访存延迟。',
        'pci': '当 `type == PCI`（PCIe 交换芯片或网桥）时有效的匿名子结构体，保存 PCIe 设备 ID。',
        'pci.device': 'PCIe 设备的 Vendor/Device 标识符（`uint64_t`）。在 `topo.cc:203-251` 中用于识别 Broadcom（PLX）PCIe Switch 芯片代际，以便合并多级虚拟桥、修正真实 PCIe 带宽和判断能否直接 P2P。',
        'nlinks': '当前节点直接连接的物理边条数（`int`，有效范围为 `links[0 .. nlinks-1]`）。',
        'links': '长度为 `NCCL_TOPO_MAX_LINKS`（576）的 [[ncclTopoLink]] 邻接表数组，列出从本节点直接连出去的每一条物理链路（指向邻居节点及其链路类型与带宽）。',
        'paths': '长度为 `NCCL_TOPO_NODE_TYPES`（6）的指针数组（元素类型 `struct ncclTopoLinkList*`）。`node->paths[T][j]` 是一个 [[ncclTopoLinkList]]，保存“从当前节点走到第 `T` 类第 `j` 个节点”的预计算最优路径（主要为 `T = GPU`、`NET`、`CPU`、`NVS` 分配）。',
        'used': '图搜索阶段（`src/graph/search.cc`）使用的 64 位占用位图（`uint64_t`）。每一位对应一条正在尝试构建的通道或搜索标记（`gpu->used ^= flag`），用来在回溯深度优先搜索中快速标记“某块 GPU 在当前通道里是否已经被访问过”，搜索完回溯时再异或清零。',
    },
)

N[446] = dict(
    expect='ncclTopoLink',
    zh='硬件拓扑直连边',
    key=True,
    brief='拓扑图中连接两个相邻硬件节点的一条直接物理链路（描述链路类型、剩余/额定带宽和远端节点指针）。',
    what=(
        '在 [[ncclTopoSystem]] 拓扑图中，[[ncclTopoNode]] 是顶点，`ncclTopoLink` 就是**有向边**（每条物理连线会在两端节点的 `links[]` 里各存一条互为反向的 `ncclTopoLink`）。\n\n'
        '它不仅在建图阶段记录物理带宽（如单条 NVLink 20.6 GB/s、PCIe Gen4 x16 24 GB/s），更关键的是在 `search.cc` 回溯搜路时，'
        '**搜索器会直接从沿途每条 `ncclTopoLink.bw` 上动态扣减本次通道占用的带宽**（回溯时再加回去），以此精确防止多条通道挤爆同一条 PCIe 桥或同一张网卡！'
    ),
    life='内嵌在 [[ncclTopoNode.links]] 数组中，由 `ncclTopoConnectNodes()`（`src/graph/topo.cc`）成对创建双向边；在 `search.cc` 搜路期间临时扣减/恢复 `bw`；随 [[ncclTopoSystem]] 一同销毁。',
    m={
        'type': '物理链路类型宏（`int`，定义在 `src/graph/topo.h:48-58`）：`LINK_LOC(0)` 本地、`LINK_NVL(1)` NVLink、`LINK_C2C(3)` Grace-Hopper/Blackwell CPU-GPU Chip-to-Chip 互联、`LINK_PCI(4)` PCIe 总线、`LINK_SYS(9)` 跨 NUMA 的 QPI/UPI/xGMI 互联、`LINK_NET(10)` 网络链路。',
        'bw': '这条直连链路的可用带宽（`float`，单位 GB/s）。建图时设为硬件额定带宽（多条并行 NVLink 合并累加）；在 `search.cc` 搜路时每选中一条通路就会按占用量扣减 `bw`，避免超卖带宽。',
        'remNode': '指向这条链路另一端直连硬件节点的指针（[[ncclTopoNode]] 指针）。沿着 `node->links[l].remNode` 即可在拓扑图上一步步跳转。',
    },
)

N[447] = dict(
    expect='ncclTopoLinkList',
    zh='预计算最优路径',
    key=True,
    brief='存放两个硬件节点之间预先算好的完整最短/最宽路径：依次经过哪些物理链路、共几跳、瓶颈带宽与路径等级。',
    what=(
        '如果在回溯搜路（`search.cc`）每一步都现场跑最短路算法，开销会非常大。因此 NCCL 在建图后先调用 `ncclTopoComputePaths()`（`src/graph/paths.cc`），'
        '把每个节点到每张 GPU、每张网卡（NET）以及 CPU 的最佳路径预先算好，存进 `node->paths[targetType][targetIdx]`，每个槽位就是一个 `ncclTopoLinkList`。\n\n'
        '注意路径方向的一个重要细节：`paths.cc:77` 是从目标节点 `baseNode` 反向 BFS 扩散并记录 `remPath->list[0] = remNode->links + l`，所以 `list[0 .. count-1]` 按**从当前节点出发走向目标节点**的正向顺序排列，搜索器扣减带宽时只需顺着 `list[0 .. count-1]` 遍历即可。'
    ),
    life='在 `ncclTopoComputePaths()`（`src/graph/paths.cc:38,62`）中为 `node->paths[type]` 动态分配并填充；如果启用了 PXN（GPU 代转发网卡流量）或 NVB（中间 GPU 中转 NVLink），`paths.cc` 还会进一步刷新路径；随 `ncclTopoFree()` 释放。',
    example='假设 GPU 0 经过 PCIe Switch A 到达 NIC 0：`count = 2`，`list[0]` 是 GPU 0→PCIe Switch A（24 GB/s），`list[1]` 是 PCIe Switch A→NIC 0（24 GB/s），瓶颈带宽 `bw = 24.0`，路径类型 `type = PATH_PIX`（仅跨单个 PCIe 桥）。',
    m={
        'list': '长度为 `NCCL_TOPO_MAX_HOPS`（`576 × 6`）的 [[ncclTopoLink]] 指针数组，`list[0 .. count-1]` 按顺序指向从起点走向终点所经过的每一跳物理链路。',
        'count': '这条路径包含的跳数（`int`，即 `list` 中有效指针个数）。节点到自身时 `count = 0`；直连为 `1`；经过一个中间交换机为 `2`。在 [[ncclGpuScore.intraNhops]] / [[ncclTopoGraph.nHops]] 中也用跳数作为打破平局的优选指标。',
        'bw': '整条路径的**木桶瓶颈带宽**（`float`，单位 GB/s），等于沿途所有 `list[i]->bw` 中的最小值（`paths.cc:67`）。到自身时为 `LOC_BW`（5000.0）；不可达时为 `0`。',
        'type': '路径亲密等级宏（`int`，定义在 `src/graph/topo.h:62-98`，**数值越小越快、越亲近**）：`PATH_LOC(0)` 本身、`PATH_NVL(1)` NVLink 直连、`PATH_NVB(2)` 经中间 GPU 的 NVLink、`PATH_C2C(3)` C2C 直连、`PATH_PIX(4)` 单 PCIe 桥、`PATH_PXB(5)` 多 PCIe 桥、`PATH_P2C(6)` 经 C2C+PCIe 连网卡、`PATH_PXN(7)` 经同机另一张 GPU 转发至网卡、`PATH_PHB(8)` 经 CPU Host Bridge、`PATH_SYS(9)` 跨 NUMA/QPI、`PATH_NET(10)` 跨机网络、`PATH_DIS(11)` 不连通。',
    },
)

N[442] = dict(
    expect='ncclTopoNodeList',
    zh='路径搜索 BFS 队列',
    brief='paths.cc 在计算全源最短/最宽路径时使用的广度优先搜索（BFS）临时节点队列。',
    what=(
        '在 `ncclTopoSetPaths()`（`src/graph/paths.cc:35-105`）中，为了从某个基准节点 `baseNode` 出发算出全图所有节点到它的最优路径，'
        'NCCL 用栈上的 `ncclTopoNodeList` 充当极简的数组式队列：把 `baseNode` 放入 `list[0]`，然后用下标 `n` 从 `0` 扫到 `nodeList.count-1`，每发现能改善邻居带宽或跳数的边就把邻居追加到队尾。'
    ),
    life='`ncclTopoSetPaths()`（`src/graph/paths.cc:44`）函数内的局部变量，随每次 BFS 调用在栈上创建并在函数返回时自动销毁。',
    m={
        'list': '长度为 `NCCL_TOPO_MAX_NODES`（576）的 [[ncclTopoNode]] 指针数组，按广度优先顺序存放待扩展的拓扑节点指针；初始 `list[0] = baseNode`。',
        'count': '队列中当前已入队的节点总数（`int`，初始为 `1`）。BFS 外层循环持续推进直到处理完所有 `count` 个节点。',
    },
)

# ==============================================================================
# C03：第二部分 —— 图搜索打分、算法路线图与建连摘要
# ==============================================================================

N[578] = dict(
    expect='ncclTopoGraph',
    zh='算法通信路线图',
    key=True,
    brief='某种集合算法（Ring/Tree/CollNet/NVLS 等）的搜路规格与最终结果，保存在 ncclComm.graphs 数组中。',
    what=(
        '如果说 [[ncclTopoSystem]] 是“整座城市的静态路网地图”，那么 `ncclTopoGraph` 就是搜路算法 `ncclTopoCompute()`（`src/graph/search.cc`）为某一种集合通信算法画出来的**“专属配送路线方案”**。\n\n'
        '在 [[ncclComm.graphs]] 里，NCCL 为每种算法各维护一张 `ncclTopoGraph`（Ring、Tree、CollNet Direct、CollNet Chain、NVLS、NVLS Tree 等）。它的成员天然分为上下两半：\n'
        '1. **上半部分（输入约束 Input）**：告诉 `ncclTopoCompute()` 想要什么形态（`pattern`）、要不要跨网卡（`crossNic`）、是不是 CollNet、通道数允许在 `[minChannels, maxChannels]` 什么范围。\n'
        '2. **下半部分（搜索产出 Output）**：搜路完成后填回实际找到了几条通道（`nChannels`）、每条通道的机内/跨机带宽与链路等级、以及最核心的两张路由表——**`intra[]`（每条通道里本机 GPU 的串联顺序）** 和 **`inter[]`（每条通道首尾接入哪两张网卡）**。\n\n'
        '搜路结果还能通过 [[env:NCCL_GRAPH_DUMP_FILE]] 导出成 XML 供排查，或通过 [[env:NCCL_GRAPH_FILE]] 直接跳过搜索加载人工指定的路线图。'
    ),
    life='内嵌在 [[ncclComm.graphs]] 中（`src/init.cc:1016-1055` 设定各算法的输入字段）；由 `ncclTopoCompute()`（`src/graph/search.cc`）或 `ncclTopoGetGraphFromXml()` 填充输出字段；随后交给 `ncclTopoPreset()` / `ncclTopoPostset()`（`src/graph/connect.cc`）生成每条 [[ncclChannel]] 的连接，并交给 `ncclTopoTuneModel()` 构建性能代价表。',
    analogy='就像快递调度系统下发给不同车队的路线任务单：上半张写着“我要开环形车队、至少 4 路、最多 16 路”，算完后下半张填上“最终开了 8 路，每路带宽 25 GB/s，第 0 路按 GPU0→GPU3→GPU2→GPU1 走，首尾走 0 号网卡”。',
    sections={
        'id': '① 搜索输入参数（算法形态与通道数约束）',
        'nChannels': '② 搜索产出指标（通道数、带宽、延迟与链路等级）',
        'intra': '③ 核心路由结果（机内 GPU 序列与跨机网卡配对）',
    },
    m={
        'id': '图的算法编号（`int`，源码注释：`0`=Ring、`1`=Tree、`2`=CollNet Chain、`3`=NVLS、`4`=CollNet Direct）。主要用于 XML 导出/导入与日志打印时标识当前是哪张图。',
        'pattern': '机内通道拓扑形态宏（`int`，定义在 `src/include/graph.h:95-100`）：`NCCL_TOPO_PATTERN_BALANCED_TREE(1)` 平衡双树（把父节点与两子节点网卡流量分摊到 2 张 GPU）、`SPLIT_TREE(2)` 分裂树（父节点在 GPU A、两子节点都在 GPU B）、`TREE(3)` 单头树（跨机流量集中在一张 GPU）、`RING(4)` 环形、`NVLS(5)` NVLink Sharp 多播、`COLLNET_DIRECT(6)` CollNet 直连。',
        'crossNic': '是否允许同一条跨机 Ring/Tree 通道在不同节点上使用不同编号的网卡（`int`，受 [[env:NCCL_CROSS_NIC]] 控制）：`0` 表示严格 Rail-Optimized（同通道在所有节点必须走相同 `pciId`/`asic` 的网卡，避免跨交换机 Spine）；`1` 表示允许跨网卡；`2` 表示奇偶通道配对交换网卡（在 `connect.cc:396` 配合相邻节点反转奇偶通道号，实现双轨均衡且不跨交换机）。',
        'collNet': '是否要求使用支持集合网络卸载（SHARP/CollNet）的网卡（`int`，`0` 普通网络、`1` CollNet 专用，在 `src/init.cc:1034,1041` 为 CollNet Chain/Direct 图设为 `1`）。为 `1` 时搜索器只选用 `net.collSupport != 0` 的网卡。',
        'minChannels': '搜索器允许接受的最少通道数下限（`int`，受 [[env:NCCL_MIN_NCHANNELS]] 与硬件拓扑约束影响）。搜出的通道数若小于 `minChannels`，该候选方案会被丢弃（`search.cc:421`）。',
        'maxChannels': '允许搜索或倍增的最大通道数上限（`int`，受 [[env:NCCL_MAX_NCHANNELS]] 与 `MAXCHANNELS` 限制；NVLS 模式下还受 `NCCL_MAX_NVLS_ARITY` 和 GPU 数限制，`search.cc:1038`）。达到 `maxChannels` 后搜索立刻收敛返回。',
        'nChannels': '搜索最终得到的有效通道数（`int`，`0` 到 `maxChannels`）。若某种算法（如 CollNet 或 NVLS）当前硬件不支持，`nChannels` 会保持 `0`。',
        'bwIntra': '每条通道在**本机 GPU 之间**能够达到的估算单向带宽（`float`，单位 GB/s）。搜索器以 `nChannels × bwIntra` 作为机内吞吐核心优化目标，同时供 `tuning.cc` 估算机内算法时间。',
        'bwInter': '每条通道在**跨机网卡方向**能够达到的估算单向带宽（`float`，单位 GB/s）。在多机场景下，搜索器优先最大化总跨机吞吐 `nChannels × bwInter`（`search.cc:425`）。',
        'latencyInter': '跨机网络链路的附加基础延迟（`float`，单位微秒，从所选网卡的 [[ncclTopoNode.net.latency]] 拷贝而来，`search.cc:685`），供代价模型精确评估小消息延迟。',
        'typeIntra': '本机 GPU 间连接所允许/实际使用的最差路径等级（`int`，取值 `PATH_NVL` ~ `PATH_SYS`）。搜索时从最快的 `PATH_NVL` 开始尝试，搜不到才逐步放宽到 `PATH_PIX`/`PATH_PXB`/`PATH_PHB`/`PATH_SYS`。',
        'typeInter': 'GPU 到跨机网卡（NET）之间使用的路径等级（`int`，如 `PATH_PIX`、`PATH_PXN`、`PATH_PHB`、`PATH_SYS`）。决定每张 GPU 能挑哪些网卡作为跨机出入口。',
        'sameChannels': '是否强制所有通道复用完全相同的本机 GPU 顺序（`int`，`1` 表示复用第 0 条通道的 GPU 走线仅复制带宽，大幅缩小搜索空间；`0` 表示允许不同通道采用不同走线，如多轨异构拓扑）。',
        'nHops': '所有已搜出通道累计经过的物理跳数总和（`int`，每条边按 `path->count` 累加，`search.cc:155`）。当两个候选方案总带宽相同时，优先选择 `nHops` 更小的短路径方案（`search.cc:436`）。',
        'intra': '一维展平存储的二维数组（`int[MAXCHANNELS * NCCL_TOPO_MAX_NODES]`）：第 `c` 条通道的本机 GPU 排列存放在 `intra[c * localRanks .. (c+1) * localRanks - 1]`，每个元素是该 GPU 的 **rank 编号**。例如 4 卡机上第 0 条 Ring 通道可能是 `[0, 1, 3, 2]`，表示本机数据按 `0→1→3→2` 接力。',
        'inter': '长度为 `MAXCHANNELS * 2` 的 `int64_t` 数组，为每条通道记录**一对网卡节点 ID**（[[ncclTopoNode.id]]）：`inter[c*2]` 是第 `c` 条通道的入口网卡（接收上游节点数据给 `intra` 队首 GPU），`inter[c*2 + 1]` 是出口网卡（把 `intra` 队尾 GPU 的数据发给下游节点）。',
    },
)

N[579] = dict(
    expect='ncclTopoRanks',
    zh='跨机建连的本机路由摘要',
    key=True,
    brief='每个 rank 通过 Bootstrap allGather3 广播给全集群的本机通道端点与邻居摘要，用来把各节点的本机段拼成全局 Ring/Tree/NVLS。',
    what=(
        '在多机初始化时，每台物理机都是**独立**在自己的 [[ncclTopoSystem]] 上跑 `ncclTopoCompute()` 算出 [[ncclTopoGraph]] 的——节点 A 并不知道节点 B 内部把哪张 GPU 排在环的开头和结尾！\n\n'
        '`ncclTopoRanks` 就是用来解决“各台机器怎么手拉手拼成全集群大环/大树”的**名片交换结构**：\n'
        '1. 每张卡先调用 `ncclTopoPreset()`（`src/graph/connect.cc:19`），从自己的 [[ncclTopoGraph]] 里把每条通道的“本机环入口 `ringRecv`、本机环出口 `ringSend`、本机内前驱/后继 `ringPrev/ringNext`、树连父/子的端点 `treeToParent/Child0/Child1`、以及 NVLS 跨机头节点 `nvlsHeads`”填进 `ncclTopoRanks`。\n'
        '2. `src/init.cc` 把所有 rank 的 `ncclTopoRanks` 打包进 `allGather3` 交换给全集群。\n'
        '3. 拿到所有人的 `ncclTopoRanks` 后，`ncclTopoPostset()`（`src/graph/connect.cc`）就能把节点 0 的 `ringSend` 接到节点 1 的 `ringRecv`……最终填满每个 [[ncclChannel]] 里的 [[ncclRing]]、[[ncclTree]] 和 [[ncclNvls]]！'
    ),
    life='作为 `allGather3Data`（`src/init.cc:1066` 附近）的成员在通信器初始化期创建；由 `ncclTopoPreset()` 填写本机信息，经 `bootstrapAllGather()` 汇总，供 `ncclTopoPostset()` 拼接全集群拓扑后随 `allGather3Data` 一起释放。',
    example='两台 4 卡机（节点 0 含 rank 0..3，节点 1 含 rank 4..7）组成 Ring：节点 0 通道 0 的 `ringIntra=[0,1,2,3]`，于是节点 0 上报 `ringRecv[0]=0`、`ringSend[0]=3`；节点 1 上报 `ringRecv[0]=4`、`ringSend[0]=7`。拼接时把 `3→4` 和 `7→0` 连起来，就成了 8 卡大环 `0→1→2→3→4→5→6→7→0`。',
    m={
        'crossNicRing': '抄自 Ring 路线图的 [[ncclTopoGraph.crossNic]]（`int`，`connect.cc:24`）。在 `connect.cc:396` 拼接全集群环时，若 `crossNicRing == 2` 且通道数为偶数，所有奇数号节点会把相邻偶/奇通道（`c` 与 `c^1`）的 `ringRecv`/`ringSend`/`ringPrev`/`ringNext` 互换，从而让跨机链路保持同 Rail 直连。',
        'ringRecv': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`ringRecv[c]` 记录第 `c` 条 Ring 通道里，**本机负责从上一台机器接收数据的队首 GPU 的 rank**（即 `ringIntra[0]`，`connect.cc:47`）。',
        'ringSend': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`ringSend[c]` 记录第 `c` 条 Ring 通道里，**本机负责把数据发往下一台机器的队尾 GPU 的 rank**（即 `ringIntra[localRanks-1]`，`connect.cc:48`）。',
        'ringPrev': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`ringPrev[c]` 记录当前 rank 在第 `c` 条 Ring 通道里的**本机内上一跳 GPU rank**；如果自己就是本机队首（`i == 0`），则填 `-1`，提示后续跨机拼接时把它接到上一台机器的 `ringSend[c]`。',
        'ringNext': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`ringNext[c]` 记录当前 rank 在第 `c` 条 Ring 通道里的**本机内下一跳 GPU rank**；如果自己就是本机队尾（`i == localRanks-1`），则填 `-1`，提示后续跨机拼接时把它接到下一台机器的 `ringRecv[c]`。',
        'treeToParent': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`treeToParent[c]` 记录第 `c` 条 Tree 通道里，**本机负责向上连接父节点的 GPU rank**（通常是 `treeIntra[0]`，`connect.cc:57`）。',
        'treeToChild0': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`treeToChild0[c]` 记录第 `c` 条 Tree 通道里，**本机负责向下连接第 0 个子节点的 GPU rank**（在 `PATTERN_TREE` 下为 `treeIntra[0]`，在 `BALANCED_TREE`/`SPLIT_TREE` 下分摊给 `treeIntra[1]`，`connect.cc:54,58`）。',
        'treeToChild1': '长度为 `MAXCHANNELS`（64）的 `int` 数组：`treeToChild1[c]` 记录第 `c` 条 Tree 通道里，**本机负责向下连接第 1 个子节点的 GPU rank**（在 `SPLIT_TREE` 下为 `treeIntra[1]`，其他树形态下为 `treeIntra[0]`，`connect.cc:55,59`）。',
        'nvlsHeads': '长度为 `MAXCHANNELS`（64）的 `int` 数组，存放本机在 NVLS（NVLink Sharp）多播通道中选出来的**去重后的头节点（Head GPU）rank 列表**（`connect.cc:75-87`），它们负责代表本机做 NVLS+Tree 的跨机收发，同时也会拷贝进 [[ncclComm.nvlsHeads]]。',
        'nvlsHeadNum': '`nvlsHeads` 数组中实际去重后的有效头节点个数（`int`，初始为 `0`，不超过 NVLS 通道数和本机 GPU 数）。',
    },
)

N[443] = dict(
    expect='ncclGpuScore',
    zh='搜路候选 GPU 评分卡',
    brief='search.cc 回溯搜索环/树路径时，用于给候选“下一跳 GPU”按多级优先级排序的评分结构。',
    what=(
        '在 8 卡甚至 72 卡（GB200 NVL72）的拓扑图里，找一条穿遍所有 GPU 的最优路径是 NP-Hard 级别的组合搜索，超时前必须**先试最有希望的分支**。\n\n'
        '`ncclTopoSearchNextGpuSort()`（`src/graph/search.cc:181-275`）会把所有尚未访问的候选 GPU 装进 `ncclGpuScore` 数组，'
        '按“跨机网卡带宽 → 跨机 PCIe 带宽 → 跨机跳数 → 机内带宽 → 机内跳数 → 原始编号”的严格优先级从高到低排序（`cmpScore()`，`search.cc:193-201`），'
        '确保搜索器能在极短时间内快速收敛到最优路线。'
    ),
    life='`ncclTopoSearchNextGpuSort()`（`src/graph/search.cc:249`）栈上的临时数组，仅在每步决定下一跳 GPU 尝试顺序时存在，排序完毕即释放。',
    m={
        'g': '候选 GPU 在 `system->nodes[GPU].nodes[]` 中的数组下标（`int`）。排序会把 `ncclGpuScore` 数组元素顺序打乱，靠 `g` 记住每张评分卡对应的到底是哪块 GPU。',
        'startIndex': '该候选 GPU 在本次循环枚举时的原始起始序号（`int`，最低优先级平局打破项，源码注释 `Least important`），确保前 5 项完全相同时顺序确定、可复现。',
        'intraNhops': '从当前 GPU 走到这张候选 GPU 的机内路径跳数（`int`，来自 `paths[g].count`）。越小越优先（跳数少延迟低、占用的中间桥少）。',
        'intraBw': '从当前 GPU 走到这张候选 GPU 的机内路径带宽（`int`，来自 `paths[g].bw`）。越大越优先（优先走 NVLink 而非 PCIe/SYS）。',
        'interNhops': '这张候选 GPU 走到本通道出口网卡的跳数（`int`，来自 `netPaths[g].count`）。越小越优先。',
        'interPciBw': '这张候选 GPU 自身的 PCIe 带宽（`int`，由 `gpuPciBw()` 计算）。越大越优先，在跨机阶段避免挑到挂在慢速 PCIe 槽上的卡做出口。',
        'interBw': '这张候选 GPU 到本通道出口网卡的带宽（`int`，来自 `netPaths[g].bw`，**最高优先级**，源码注释 `Most important`）。只有跨机出口那一步（需要接网卡时）会优先看它，确保先让最适合接网卡的 GPU 处于合适位置。',
    },
)

# ==============================================================================
# C03：第三部分 —— 拓扑策略枚举与网卡融合配置
# ==============================================================================

N[444] = dict(
    expect='ncclNvLinkDeviceType',
    zh='NVLink 远端设备类别',
    brief='枚举一条 NVLink 物理连线的远端对端是什么硬件设备（另一块 GPU、NVSwitch 还是 IBM Power 网桥）。',
    what=(
        'NCCL 通过 NVML 探测每张 GPU 的每一条 NVLink 连向谁时，对端既可能是另一块 GPU（直连拓扑，如 4 卡/8 卡无 NVSwitch 机型），'
        '也可能是 **NVSwitch 交换芯片**（如 DGX A100/H100/GB200），在老款 IBM Power9 机器上还可能是连向 CPU 的 NVLink Bridge。\n\n'
        '`ncclNvLinkDeviceType` 在 `src/graph/topo.cc` 中用来区分这几种对端类型，从而决定在 [[ncclTopoSystem]] 里把这条 NVLink 边连到 `GPU` 节点、`NVS` 节点还是 `CPU` 节点。'
    ),
    life='`src/graph/topo.cc:96` 内部枚举，在解析 XML 中的 `nvlink` 标签属性构建拓扑边时使用。',
    m={
        'ncclNvLinkDeviceUnknown': '未知的 NVLink 对端设备类型（默认值 `0`，例如无法通过 PCIe 设备号或 NVML 识别时）。',
        'ncclNvLinkDeviceGpu': '对端是另一块 **GPU**（点对点 NVLink 直连，会在两张 `GPU` 节点之间直接添加 `LINK_NVL` 边）。',
        'ncclNvLinkDeviceSwitch': '对端是 **NVSwitch 交换芯片**（会在 `GPU` 与 `NVS` 节点之间建立 `LINK_NVL` 边，全互联拓扑的核心标志）。',
        'ncclNvLinkDeviceBridge': '对端是 **IBM/Power NVLink 桥接芯片**（PCI Device ID `0x04ea`，用于 Power9 服务器上 GPU 通过 NVLink 直连 CPU）。',
    },
)

N[576] = dict(
    expect='ncclTopoGdrMode',
    zh='GPUDirect RDMA 模式',
    key=True,
    brief='枚举某张 GPU 与某张网卡之间是否启用 GPUDirect RDMA（GDR），以及映射显存时是否强制走 PCIe 路径。',
    what=(
        '**GPUDirect RDMA（GDR）** 允许 InfiniBand / RoCE 网卡直接读写 GPU 显存，绕开 CPU 内存拷贝，大幅降低延迟并节省主机内存带宽。\n\n'
        '在 `ncclTopoCheckGdr()`（`src/graph/paths.cc:418-484`）中，NCCL 会综合 GPU/网卡硬件能力、两者之间的拓扑路径距离、环境变量 [[env:NCCL_NET_GDR_LEVEL]] / [[env:NCCL_NET_GDR_READ]] / [[env:NCCL_NET_GDR_C2C]]，'
        '返回一个 `ncclTopoGdrMode` 给网络传输层（`src/transport/net.cc` 与 `src/transport/coll_net.cc`）。'
    ),
    life='定义于 `src/include/graph.h:39`，由 `ncclTopoCheckGdr()` 计算输出，保存在网络传输层建连请求结构体（`useGdr`）中指导 DMA-BUF 显存映射和日志输出。',
    m={
        'ncclTopoGdrModeDisable': '值 `0`：**禁用 GPUDirect RDMA**。网络收发必须经过 CPU 锁页主机内存中转（Host Staging Buffer）。',
        'ncclTopoGdrModeDefault': '值 `1`：**默认启用 GPUDirect RDMA**。网卡直接通过常规路径（含 Grace-Hopper 上的 C2C 路径）访问 GPU 显存。',
        'ncclTopoGdrModePci': '值 `2`：**强制 PCIe 映射模式的 GPUDirect RDMA**。在 `paths.cc:480` 触发：当 GPU 通过 C2C 连着 CPU，但 GPU 到网卡的距离本身不是 `PATH_C2C` 时（例如经 PCIe 交换机直连），网络层注册 DMA-BUF 显存时会传 `CU_MEM_RANGE_FLAG_DMA_BUF_MAPPING_TYPE_PCIE`（`src/transport/net.cc:284`），确保走 PCIe 路径而非绕道 C2C。',
        'ncclTopoGdrModeNum': '值 `3`：哨兵枚举值，表示 `ncclTopoGdrMode` 的模式总数，用于定义日志字符串表 `ncclTopoGdrModeStr[ncclTopoGdrModeNum]`（`paths.cc:413`）。',
    },
)

N[577] = dict(
    expect='netDevsPolicy',
    zh='每 GPU 可用网卡分配策略',
    brief='对应环境变量 NCCL_NETDEVS_POLICY，控制单张 GPU 在跨机通信时最多可以轮询使用几张就近网卡。',
    what=(
        '在多网卡服务器（如 8 卡 8 网卡、或 4 卡 8 网卡、或双口 HCA）上，每张 GPU 附近可能有 1 张或多张等距网卡。'
        '`ncclTopoGetLocalNet()`（`src/graph/topo.cc:1635`）和搜路器（`src/graph/search.cc:499`）根据 `netDevsPolicy` 决定每张 GPU 的不同通信通道是只绑 1 张卡、按比例均分，还是把所有就近网卡都用上。'
    ),
    life='定义于 `src/include/graph.h:80`；由 `getNetDevsPolicyOnce()`（`src/graph/topo.cc:1601`）解析 [[env:NCCL_NETDEVS_POLICY]] 并全局缓存，供 `ncclTopoGetNetDevsPolicy()` 读取。',
    m={
        'NETDEVS_POLICY_AUTO': '值 `0x0`：**自动均分策略（默认）**。若某组就近区域有 `localNetCount` 张网卡和 `localGpuCount` 块 GPU，则每张 GPU 分配 `DIVUP(localNetCount, localGpuCount)` 张网卡（`topo.cc:1655`），例如 8 卡 8 网卡时每卡用 1 张、4 卡 8 网卡时每卡用 2 张。',
        'NETDEVS_POLICY_ALL': '值 `0x1`：**全部使用策略**（`NCCL_NETDEVS_POLICY=ALL`）。允许单张 GPU 轮询使用其就近的全部 `localNetCount` 张网卡（`topo.cc:1657`），适合单卡需要吃满多张网卡带宽的场景。',
        'NETDEVS_POLICY_MAX': '值 `0x2`：**上限截断策略**（`NCCL_NETDEVS_POLICY=MAX:N`）。每张 GPU 最多使用 `min(N, localNetCount)` 张就近网卡（`topo.cc:1659`），用于精细控制每卡打开的网卡数与 QP 数量。',
        'NETDEVS_POLICY_UNDEF': '值 `0xffffffff`：内部未初始化/解析失败哨兵值。若未设置环境变量或格式无法识别，最终会自动回退为 `NETDEVS_POLICY_AUTO`（`topo.cc:1620`）。',
    },
)

N[456] = dict(
    expect='ncclTopoNetInfo',
    zh='网卡探测与融合参数包',
    brief='ncclTopoProcessNet() 的输入参数包，封装当前通信器的网络插件函数指针与网卡融合（NIC Fusion）策略。',
    what=(
        'NCCL 里同时存在两套网络插件接口：普通点对点网络 [[ncclNet_v11_t|ncclNet_t]] 和集合卸载网络 [[ncclCollNet_v11_t|ncclCollNet_t]]。它们都要把探测到的物理网卡写入拓扑 XML，并且支持 **NIC Fusion（网卡融合）**——把同一块 PCIe 交换机下或同一物理卡上的多张小网卡虚拟合并成一个高带宽虚拟设备（`makeVDevice`）。\n\n'
        '为了避免把这套复杂的探测与融合逻辑写两遍，`topo.cc:1461-1488` 把普通网络和 CollNet 各自的回调函数与配置统一打包进 `ncclTopoNetInfo`，交给同一个 `ncclTopoProcessNet()` 处理！'
    ),
    life='在 `ncclTopoGetSystem()`（`src/graph/topo.cc:1462,1475`）中作为栈上局部变量分别针对 CollNet 与普通 Net 构造两次，传入 `ncclTopoProcessNet()` 完成 XML 网卡节点填充与融合后即销毁。',
    sections={
        'coll': '① 通信器上下文与能力开关',
        'mergeLevel': '② 网卡融合（NIC Fusion）策略',
        'getDevCount': '③ 插件设备计数与标准网络 API 回调',
    },
    m={
        'coll': '标志当前处理的是否为 CollNet 集合网络插件（`bool`：`true` 表示 CollNet，会在 XML `net` 标签节点上写入 `coll="1"`；`false` 表示普通 `ncclNet`）。',
        'netPluginIndex': '当前通信器所加载网络插件在全局插件表里的下标（`int`，来自 [[ncclComm.netPluginIndex]]），传给 `getDevCount`/`setVirtDevCount` 以更新对应插件的虚拟设备计数。',
        'dmaBufSupport': '当前系统与驱动是否支持 Linux DMA-BUF 显存导出（`bool`，来自 [[ncclComm.dmaBufSupport]]）。用于判断网卡 `gdrSupport`（`topo.cc:1356`）。',
        'mergeLevel': '自动网卡融合允许的最大拓扑距离等级（`int`，由 [[env:NCCL_NET_MERGE_LEVEL]] 解析，如 `LOC`/`PIX`/`PXB`）。距离小于等于 `mergeLevel` 的物理网卡可被自动融合成虚拟网卡（`topo.cc:1124`）。',
        'forceMerge': '用户手工指定的强制网卡融合规则字符串（`const char*`，来自 [[env:NCCL_NET_FORCE_MERGE]]）。非空时调用 `ncclTopoForceMerge()` 按指定分组强行合并物理网卡。',
        'getDevCount': '查询插件当前物理网卡数与虚拟网卡数的函数指针（`ncclResult_t (*)(int, int*, int*)`），分别绑定 `ncclNetGetDevCount` 或 `ncclCollNetGetDevCount`。',
        'setVirtDevCount': '回写融合后生成的虚拟网卡数量的函数指针（`ncclResult_t (*)(int, int)`），分别绑定 `ncclNetSetVirtDevCount` 或 `ncclCollNetSetVirtDevCount`。',
        'name': '当前网络插件的名称字符串（`const char*`，如 `"IB"`、`"Socket"` 或第三方插件名），用于日志输出与调试。',
        'getProperties': '获取第 `dev` 号网卡详细属性（速度、PCI 路径、GDR/DMA-BUF 支持、虚拟设备组成等）的回调函数指针（绑定 `comm->ncclNet->getProperties` 或 `comm->ncclCollNet->getProperties`）。',
        'makeVDevice': '向网络插件请求把多张物理网卡融合成一个虚拟设备的回调函数指针（绑定 `makeVDevice`；为 `NULL` 或导出 XML 时则只使用物理设备，`topo.cc:1374`）。',
        'devices': '获取网络插件暴露的总设备数的回调函数指针（绑定 `comm->ncclNet->devices` 或 `comm->ncclCollNet->devices`）。',
    },
)

# ==============================================================================
# C03：第四部分 —— XML 拓扑树与硬件探测辅助结构
# ==============================================================================

N[464] = dict(
    expect='ncclXml',
    zh='拓扑 XML 内存池',
    key=True,
    brief='存放整棵硬件拓扑 XML 树（或路线图 XML 树）的连续节点数组池，无需逐个 malloc/free。',
    what=(
        'NCCL 没有引入 `libxml2` 等任何第三方 XML 解析库，而是自己在 `src/graph/xml.h` / `xml.cc` 里实现了一套不到 1000 行的极简 XML 引擎，用来表示硬件拓扑（`system` → `cpu` → `pci` → `gpu` → `nvlink` 层级树）以及保存/加载搜路结果（`graphs` → `graph` → `channel` 层级树）。\n\n'
        '`ncclXml` 采用 C 语言经典的**柔性数组池**（Arena）写法：分配一块连续内存，头部放 `maxIndex` 和 `maxNodes`，紧接着放 `maxNodes` 个 [[ncclXmlNode]]。整棵树只需一次 `malloc` 和一次 `free`，既没有内存碎片，也方便用一次 `bootstrapAllGather` 跨机传整份 XML（例如 MNNVL 合并多机拓扑）！'
    ),
    life='由 `xmlAlloc()`（`src/graph/xml.h:71`）一次性分配（常见容量为 `NCCL_TOPO_XML_MAX_NODES=256` 或 `NCCL_GRAPH_XML_MAX_NODES=4096`）；在 `ncclTopoGetSystem()`、加载/导出 [[env:NCCL_TOPO_FILE]] 与 [[env:NCCL_GRAPH_FILE]] 期间读写；使用完毕直接 `free(xml)`。',
    m={
        'maxIndex': '当前已经从节点池中分配出去的 [[ncclXmlNode]] 个数（`int`，也就是下一个空闲槽位的下标，从 `0` 递增到 `maxNodes`）。遍历所有节点时直接扫 `nodes[0 .. maxIndex-1]`。',
        'maxNodes': '本 `ncclXml` 池子在分配时预留的最大节点容量上限（`int`，由 `xmlAlloc()` 写入）。若 `maxIndex == maxNodes` 仍尝试新增节点会触发容量超限告警（`xml.h:343-344`）。',
        'nodes': '柔性数组起始占位（`struct ncclXmlNode nodes[1]`），实际分配的内存大小为 `sizeof(ncclXml) + (maxNodes - 1) * sizeof(ncclXmlNode)`。其中 `nodes[0]` 通常是根节点（如 `system` 或 `graphs` 标签），其余节点通过 `parent`/`subs` 指针彼此连成树。',
    },
)

N[462] = dict(
    expect='ncclXmlNode',
    zh='XML 树单个标签节点',
    brief='NCCL 内置 XML 树里的一个标签元素（如 gpu、cpu、pci 标签），包含标签名、属性键值表与父子指针。',
    what=(
        '`ncclXmlNode` 是 [[ncclXml]] 内存池里的基本单元，对应 XML 文件里的一对嵌套标签（如 `cpu numaid="0"`）或自闭合标签（如 `nvlink target="..." count="4"`）。\n\n'
        '所有字符串都采用定长内联字符数组（`MAX_STR_LEN=255`），虽然比动态字符串略占空间，但彻底消除了小块堆分配，让整个 XML 结构完全自包含在连续内存里。'
    ),
    life='作为 [[ncclXml.nodes]] 的数组元素存在；由 `xmlAddNode()`（`src/graph/xml.h:340`）从池中取出并挂到父节点的 `subs[]` 上；删除节点时 `xmlRemoveNode()` 将其 `type` 置为 `NODE_TYPE_NONE` 并从父节点移除。',
    m={
        'name': 'XML 标签名称（`char[MAX_STR_LEN+1]`，最长 255 字符），例如 `"system"`、`"cpu"`、`"pci"`、`"gpu"`、`"nic"`、`"net"`、`"nvlink"`、`"c2c"`、`"graph"`、`"channel"`。',
        'attrs': '长度为 `MAX_ATTR_COUNT+1` 的匿名属性键值对数组（源码注释特意多留 1 个槽位用于安全吸收超出上限的多余参数），存放该标签上的全部 `key="value"` 属性。',
        'attrs.key': '属性名字符串（`char[MAX_STR_LEN+1]`），例如 `"busid"`、`"dev"`、`"rank"`、`"sm"`、`"gdr"`、`"speed"`、`"link_speed"`。',
        'attrs.value': '属性值的字符串表示（`char[MAX_STR_LEN+1]`），例如 `"0000:1b:00.0"`、`"90"`、`"400000"`；读取时通过 `xmlGetAttrInt()` / `xmlGetAttrFloat()` 按需转成数字。',
        'nAttrs': '当前节点实际拥有的有效属性个数（`int`，有效下标 `attrs[0 .. nAttrs-1]`）。',
        'type': 'XML 标签闭合形态编码（`int`，定义在 `src/graph/xml.h:21-24`）：`NODE_TYPE_NONE(0)` 无效/已删除、`NODE_TYPE_OPEN(1)` 开标签（有子节点）、`NODE_TYPE_CLOSE(2)` 闭标签、`NODE_TYPE_SINGLE(3)` 自闭合空标签。',
        'parent': '指向父标签节点的指针（[[ncclXmlNode]] 指针）；根节点（如 `system` 标签）的 `parent` 为 `NULL`。在向上回溯查找 PCIe 桥或计算多网卡公共祖先（[[xmlNodeStack]]）时高频使用。',
        'subs': '长度为 `MAX_SUBS` 的子标签节点指针数组（`struct ncclXmlNode* subs[MAX_SUBS]`），按添加顺序指向所有直接子标签。',
        'nSubs': '当前节点的直接子标签数量（`int`，有效范围 `subs[0 .. nSubs-1]`）。',
    },
)

N[465] = dict(
    expect='kvDict',
    zh='字符串-整数映射表项',
    brief='XML 解析与拓扑配置中常用的静态“字符串 ↔ 整数枚举”查表项，以 str == NULL 作为数组结束哨兵。',
    what=(
        'NCCL 在读写 XML 属性或解析环境变量时，经常需要把可读字符串（如 `"NVL"`、`"PIX"`、`"PXB"`、`"PHB"`、`"SYS"`、`"x86_64"`、`"GenuineIntel"`）'
        '与内部整数宏（如 `PATH_NVL`、`PATH_PIX`、`NCCL_TOPO_CPU_ARCH_X86`）互相转换。\n\n'
        '`kvDict` 数组配合 `kvConvertToInt()` / `kvConvertToStr()`（`src/graph/xml.h:407-432`）提供了一套轻量级静态字典：数组末尾放一个 `{ NULL, 0 }` 哨兵，就不需要额外传数组长度。'
    ),
    life='在 `src/graph/xml.h`、`topo.cc`、`search.cc`、`paths.cc` 等文件中定义为静态常量表（如 `kvDictLinkType`、`kvDictCpuArch`、`nicPathKvList`），程序整个生命周期只读常驻。',
    m={
        'str': '人类可读的字符串键（`const char*`，例如 `"NVL"`、`"PIX"`、`"x86_64"`）；字典数组最后一项必须设为 `NULL` 作为遍历终止哨兵。',
        'value': '与 `str` 一一对应的内部整数常量值（`int`，例如 `PATH_NVL`、`PATH_PIX`、`NCCL_TOPO_CPU_ARCH_X86`）。',
    },
)

N[457] = dict(
    expect='xmlHandler',
    zh='XML 标签解析分发项',
    brief='src/graph/xml.cc 递归下降解析 XML 文件时，把“允许出现的子标签名”映射到对应解析回调函数的规则项。',
    what=(
        'NCCL 的 XML 解析器采用简洁的**表驱动递归下降**模式：解析某个父标签（例如 `pci` 标签）时，'
        '会声明一个局部 `xmlHandler handlers[]` 表，列出该父标签下面合法的子标签及对应处理函数（如 `"pci"`→`ncclTopoXmlLoadPci`、`"gpu"`→`ncclTopoXmlLoadGpu`、`"nic"`→`ncclTopoXmlLoadNic`），'
        '交给公共函数 `xmlLoadSub()`（`src/graph/xml.cc:188`）循环读取并按名分发。遇到不在表里的未知子标签也能安全跳过。'
    ),
    life='在 `src/graph/xml.cc` 各个 `ncclTopoXmlLoad*` 与 `ncclTopoXmlGraphLoad*` 函数内部作为栈上局部数组定义，仅在该层标签解析期间使用。',
    m={
        'name': '期望匹配的子 XML 标签名（`const char*`，例如 `"system"`、`"cpu"`、`"pci"`、`"gpu"`、`"nvlink"`、`"graph"`、`"channel"`）。',
        'func': '匹配成功后调用的解析回调函数指针（`xmlHandlerFunc_t`，签名 `ncclResult_t (*)(FILE*, struct ncclXml*, struct ncclXmlNode*)`），负责校验属性并继续递归解析该标签的子树。',
    },
)

N[445] = dict(
    expect='xmlNodeStack',
    zh='XML 祖先路径栈',
    brief='topo.cc 做网卡融合（NIC Fusion）时用的定长节点栈，用来寻找多张物理网卡在 XML 树里的最近公共祖先（LCA）。',
    what=(
        '当 NCCL 试图把多张物理网卡融合成一个虚拟网卡时，必须知道它们在 PCIe 树上的**最近公共祖先**是谁，以此判定两张网卡之间隔了几个 PCIe 桥、是否属于同一块双口 HCA 网卡，以及合并后的虚拟 `net` 标签节点该挂在 XML 树的哪一层。\n\n'
        '`ncclTopoGetPath()`（`src/graph/topo.cc:839`）为每张参与融合的网卡配一个 `xmlNodeStack`：从网卡一路顺着 `parent` 往上压栈直到 `system` 根节点，然后所有栈同步从栈顶往下弹——**最后一个完全相同的节点就是最近公共祖先**！'
    ),
    life='在 `ncclTopoGetPath()`（`src/graph/topo.cc:841`）中通过 `ncclCalloc(&parents, nNodes)` 按融合网卡数动态分配，函数结束前 `free(parents)` 释放。',
    m={
        'elems': '长度为 `NCCL_TOPO_XML_DEPTH_MAX`（256）的 [[ncclXmlNode]] 指针数组，按“叶子在底、根在顶”的顺序存放从某个 XML 节点到 `system` 根节点的祖先链。',
        'tail': '栈顶指针/当前栈内元素个数（`int`，`0` 表示空栈，栈顶元素位于 `elems[tail - 1]`）。',
        'top': '成员函数：查看当前栈顶的 [[ncclXmlNode]] 指针但不弹出；空栈时返回 `NULL`。',
        'pop': '成员函数：弹出并返回栈顶的 [[ncclXmlNode]] 指针（`tail--`）；空栈时返回 `NULL`。',
        'push': '成员函数：将一个 [[ncclXmlNode]] 指针压入栈顶；若已达最大深度 256 则静默忽略防越界。',
        'empty': '成员函数：判断栈是否为空（返回 `tail == 0`）。',
    },
)

N[458] = dict(
    expect='匿名联合体@xml.cc:507',
    zh='CPUID(0) 厂商字符串联合体',
    brief='定义在 ncclTopoGetXmlFromCpu() 内的局部联合体（仅 x86_64），把 CPUID 指令 0 号叶返回的 3 个寄存器直接拼成 12 字节 CPU 厂商名。',
    what=(
        '在 Linux x86_64 机器上探测 CPU 拓扑信息时，`ncclTopoGetXmlFromCpu()`（`src/graph/xml.cc:507-522`）执行硬件指令 `__cpuid(0, unused, cpuid0.ebx, cpuid0.ecx, cpuid0.edx)`。\n\n'
        '按照 x86 架构约定，CPUID 0 号叶会把 12 字节的 ASCII 厂商名按 **`EBX → EDX → ECX`** 的顺序拆成 3 个 32 位整数返回（例如 `"GenuineIntel"` 或 `"AuthenticAMD"`）。'
        '这个局部匿名联合体把 `ebx`、`edx`、`ecx` 按该顺序排在内存里，通过同址的 `char vendor[12]` 零拷贝直接读出厂商字符串，再写入 XML `cpu` 标签的 `vendor` 属性。'
    ),
    life='仅在 `defined(__x86_64__)` 下编译，作为 `ncclTopoGetXmlFromCpu()`（`src/graph/xml.cc:507`）栈上临时变量 `cpuid0` 使用，写入 XML 后立即销毁。',
    m={
        'ebx': '接收 CPUID(0) 返回的 `EBX` 寄存器值（`uint32_t`），对应 12 字节厂商名的第 0~3 字节（如 `"Genu"`）。',
        'edx': '接收 CPUID(0) 返回的 `EDX` 寄存器值（`uint32_t`，注意排在 `ecx` 之前），对应第 4~7 字节（如 `"ineI"`）。',
        'ecx': '接收 CPUID(0) 返回的 `ECX` 寄存器值（`uint32_t`），对应第 8~11 字节（如 `"ntel"`）。',
        'vendor': '与 `{ebx, edx, ecx}` 共用同一块 12 字节内存的字符数组（`char[12]`，不含结尾 `\\0`），外层代码拷贝到 `char vendor[13]` 并补 `\\0` 后写入 XML。',
    },
)

N[460] = dict(
    expect='匿名联合体@xml.cc:527',
    zh='CPUID(1) 型号位段联合体',
    brief='定义在 ncclTopoGetXmlFromCpu() 内的局部联合体（仅 x86_64），将 CPUID 指令 1 号叶返回的 EAX 按位段拆出 CPU 家族号与型号。',
    what=(
        '为了区分 Intel Broadwell / Skylake / Sapphire Rapids / Emerald Rapids 等不同代际 CPU（它们的跨 Socket 带宽差异巨大，从 6 GB/s 到 40 GB/s），'
        '`ncclTopoGetXmlFromCpu()`（`src/graph/xml.cc:527-546`）调用 `__cpuid(1, cpuid1.val, ...)` 读取 32 位处理器签名 `EAX`，'
        '再借助这个位段联合体把基础/扩展家族号与型号拆出来，按 `familyId + (extFamilyId 左移 4 位)` 和 `modelId + (extModelId 左移 4 位)` 写入 XML `cpu` 标签的 `familyid` 与 `modelid` 属性。'
    ),
    life='仅在 `defined(__x86_64__)` 下编译，作为 `ncclTopoGetXmlFromCpu()`（`src/graph/xml.cc:527`）栈上临时变量 `cpuid1` 使用，用完即毁。',
    m={
        'steppingId': 'EAX 第 0~3 位（4 bit）：CPU 步进/修订版本号（Stepping ID），NCCL 拓扑计算中暂未使用，仅占位对齐。',
        'modelId': 'EAX 第 4~7 位（4 bit）：基础型号编码（Base Model ID），与 `extModelId` 组合得到完整 `modelid`。',
        'familyId': 'EAX 第 8~11 位（4 bit）：基础家族编码（Base Family ID），与 `extFamilyId` 组合得到完整 `familyid`（Intel 主流 Xeon 为 6）。',
        'processorType': 'EAX 第 12~13 位（2 bit）：处理器类型位（OEM/OverDrive/Dual 等），仅占位对齐。',
        'resv0': 'EAX 第 14~15 位（2 bit）：x86 架构保留位，占位对齐用。',
        'extModelId': 'EAX 第 16~19 位（4 bit）：扩展型号编码（Extended Model ID），左移 4 位与 `modelId` 相加组成最终 `modelid`（`xml.cc:543`）。',
        'extFamilyId': 'EAX 第 20~27 位（8 bit）：扩展家族编码（Extended Family ID），在 `xml.cc:542` 中左移 4 位与 `familyId` 相加组成 `familyid`。',
        'resv1': 'EAX 第 28~31 位（4 bit）：x86 架构高 4 位保留位，凑齐 32 位。',
        'val': '与上面 8 个位段共用同一块 32 位内存的原始无符号整数（`uint32_t`），直接传给 `__cpuid(1, cpuid1.val, ...)` 接收整个 `EAX` 寄存器。',
    },
)

# ==============================================================================
# C06：第一部分 —— 流水线交接槽（ncclConnFifo）与 Ring 零拷贝算法类族
# ==============================================================================

N[491] = dict(
    expect='ncclConnFifo',
    zh='单步流水线交接槽',
    key=True,
    brief='挂在 ncclConnInfo.connFifo 上（共 8 槽）的环形控制项，用于在 GPU kernel 与 CPU Proxy 线程之间传递每一步的数据长度与偏移。',
    what=(
        '在 NCCL 的跨机网络（Net/CollNet）、共享内存（SHM）和部分 CE 拷贝引擎传输中，GPU kernel 和后台 CPU Proxy 线程是**异步流水线**协作的：'
        '每条连接有 `NCCL_STEPS`（8）个环形缓冲槽。光有 `head`/`tail` 步数计数器还不够，因为实际传输的最后一片（slice）往往比槽位上限小，或者多条连接共用同一块大共享缓冲（`NCCL_MODE_OFFSET`）时需要动态告知偏移量。\n\n'
        '`ncclConnFifo` 就是跟 8 个缓冲槽一一对应的 **8 张“每步交接小纸条”**（位于锁页内存或 GPU/CPU 共享内存里的 [[ncclRecvMem.connFifo]]，由 [[ncclConnInfo.connFifo]] 指向）：\n'
        '- 发送方向（GPU → Proxy）：GPU 填完第 `step % 8` 槽数据后，顺手把实际写入的字节数填进 `connFifo[step%8].size`，Proxy 看到后就只让网卡发这么多字节。\n'
        '- 共享缓冲方向（Proxy → GPU）：若 `mode == NCCL_MODE_OFFSET`（如 CollNet 或共享网络缓冲），Proxy 先把动态分配到的槽位偏移量写进 `connFifo[step%8].offset`，GPU 读出偏移后再读写正确地址。'
    ),
    life='作为 `ncclRecvMem.connFifo[NCCL_STEPS]` 在建连阶段（`src/transport/net.cc`、`coll_net.cc`、`shm.cc`、`p2p.cc`）随连接控制面内存一同分配；`mode` 在建连初始化时设定，`size` 和 `offset` 在每次通信的每个 step 里被 GPU 与 Proxy 反复读写；通道销毁时随 `ncclRecvMem` 释放。',
    analogy='就像餐厅出餐口的 8 个传菜托盘，每个托盘边上夹着一张 `ncclConnFifo` 小票：厨师（GPU）放好菜后在小票上写明“这份有几两（`size`）”，服务员（Proxy）拿走时照单端走；如果是拼桌大托盘（`NCCL_MODE_OFFSET`），领班还会先在小票上写好“放到第几号格（`offset`）”。',
    m={
        'mode': '槽位寻址模式宏（`int`，定义在 `src/include/collectives.h:67-69`）：`NCCL_MODE_NORMAL(0)` 常规固定分槽模式（第 `step%8` 步固定用 `buff + (step%8)*stepSize`）；`NCCL_MODE_OFFSET(1)` 动态偏移模式（`src/transport/net.cc:496`、`coll_net.cc:267`，GPU 需读取本槽 `offset` 来定位共享缓冲）；`NCCL_MODE_PTR(2)` 指针模式（保留定义，2.28.9 源码中暂未启用）。',
        'offset': '当 `mode == NCCL_MODE_OFFSET` 时，指示当前这一步数据在共享缓冲池基址上的字节偏移量（`int`，单位字节）。Proxy 在分配共享槽后写入，GPU 在 `prims_simple.h:142,355` 读出并除以 `sizeof(T)` 加到基指针上。',
        'size': '当前这一步（step）实际要发送或已接收的有效数据字节数（`ssize_t`，单位字节；未就绪或占位时可能为 `-1`）。GPU 在 LL / LL128 / Simple 原语中写入（`prims_ll.h:65`、`prims_simple.h:124`），Proxy 读取后作为 RDMA `isend` 的发送长度。',
        'ptr': '预留的直接缓冲地址指针（`void*`，配合 `NCCL_MODE_PTR` 设计）。经核实 NCCL 2.28.9 源码，当前仅作为结构体字段保留，尚无路径读写 `connFifo[].ptr`。',
    },
)

N[492] = dict(
    expect='RingAlgorithm',
    zh='Ring 零拷贝地址步进基类',
    key=True,
    brief='供 Proxy 线程在 Ring 网络零拷贝（Direct RDMA）模式下，按当前 step 动态计算用户显存收发地址与内存句柄的抽象基类。',
    what=(
        '普通网络传输中，GPU 先把用户显存拷到 NCCL 自己的 4MB 中间 FIFO 缓冲，再由网卡发走；但当开启 **Network User Buffer Registration（网络零拷贝）** 时，'
        '网卡直接从用户的 `sendbuff` 读数据发出、直接把收到的数据写进用户的 `recvbuff`，省去一次 GPU 显存拷贝！\n\n'
        '问题来了：Ring 算法每跑一步（`curStep`），要发/收的都是用户大数组里**不同偏移量的一小片（slice）**，甚至在 AllReduce 中第 0 步读 `sendbuff`、后续步读 `recvbuff`！'
        '`RingAlgorithm` 就是专门解决这个问题的 C++ 抽象基类（由 [[RingARAlgorithm]]、[[RingAGAlgorithm]]、[[RingBCAlgorithm]] 分别实现 AllReduce、AllGather、Broadcast）：\n'
        '- CPU 在任务入队阶段（`src/enqueue.cc:711-715`）按算法 `new` 出具体子类对象，挂到 `proxyOp->ringAlgo` 上传给后台 Proxy 线程。\n'
        '- Proxy 发送线程和接收线程会共享同一个 `RingAlgorithm` 对象（各自调 `incRefCount()`），每推进一步就调用虚函数 `getNextSendAddr()` / `getNextRecvAddr()` 算出精确的显存地址、字节数和 RDMA 注册句柄 `mhandle`。\n'
        '- 两端都执行完毕调用 `decRefCount()` 归零后，由最后退出的一方负责 `delete`。'
    ),
    life='在 `src/enqueue.cc:711-715` 针对开启网络零拷贝的 Ring 集合任务由 `new` 分配并 `incRefCount()`；经 `src/proxy.cc:507` 复制给收/发 Proxy 子任务时再次 `incRefCount()`；Proxy 在 `src/transport/net.cc:1356,1624`（及错误清理 `enqueue.cc:1369`）递减引用计数至 `0` 时 `delete`。',
    analogy='就像一台专门给搬家司机（Proxy 网卡）配的“逐箱取货导航仪”：不用先把家具全搬到中转站（中间 FIFO），司机每跑一趟（`curStep`）只需问一下导航仪，它就报出“这趟直接去客厅第 3 号位置（`sendbuff + offset`）搬 512KB，刷 1 号通行证（`mhandle`）”。',
    sections={
        'refCount': '① 生命周期计数与环步进几何参数',
        'sendbuff': '② 用户显存基址与三类 RDMA 内存注册句柄',
        'getNextSendAddr': '③ 虚函数接口与引用计数方法',
    },
    m={
        'refCount': '原子引用计数（`int`，构造函数初始化为 `0`）。因为同一次集合通信里“发往右邻居”和“收自左邻居”两个 Proxy 子任务共用同一个 `RingAlgorithm` 实例，用原子加减保证只有最后完成的线程才会 `delete` 它。',
        'nRanks': '参与本次 Ring 集合通信的总 rank 数量（`int`，来自 [[ncclComm.nRanks]]），用来计算一轮大循环（loop）的步数和按环索引回绕取模。',
        'nStepsPerLoop': '完成一轮完整 Ring 大循环（处理完一个 `loopSize`）需要推进的 step 总数（`int`）：AllReduce 为 `2 * (nRanks - 1) * chunkSteps`，AllGather 为 `(nRanks - 1) * chunkSteps`，Broadcast 为 `chunkSteps`。',
        'chunkSteps': '处理一个逻辑块（chunk）占用的流水线 step 数（`int`，Ring Simple 协议下通常为 `1` 或 `2`）。',
        'sliceSteps': '处理一个切片（slice，网卡单次发包粒度）占用的 step 数（`int`，`chunkSteps / sliceSteps` 即一个 chunk 切成几片发）。',
        'sliceSize': '单个切片的标准字节大小上限（`ssize_t`，单位字节），决定了每次 RDMA 传输的最大块长。',
        'loopSize': '一轮大循环处理的数据总字节数（`ssize_t`，单位字节）：AllReduce 中每轮所有 rank 各处理 1 块，故 `loopSize = nRanks * chunkSize`；AllGather / Broadcast 中每轮推进 1 块，故 `loopSize = chunkSize`。',
        'channelSize': '分配给当前这一条通信通道（channel）负责搬运的数据总字节数（`ssize_t`，单位字节），用于最后一片做边界截断防止越界。',
        'sendbuff': '已经加上当前通道起始偏移 `gridOffset` 后的用户发送显存基址（`uint8_t*`）。以字节指针保存，方便直接按字节偏移做加法。',
        'recvbuff': '已经加上当前通道起始偏移 `gridOffset` 后的用户接收显存基址（`uint8_t*`）。',
        'sendMhandle': '用户 `sendbuff` 在**发送网卡侧**完成 RDMA 注册后得到的内存句柄（`void*`，来自 `task->sendNetHandles[c]`）。第 0 阶段直接从 `sendbuff` 发数据时使用。',
        'recvMhandle': '用户 `recvbuff` 在**接收网卡侧**完成 RDMA 注册后得到的内存句柄（`void*`，来自 `task->recvNetHandles[c]`）。所有从远端收数据直接写进 `recvbuff` 的步骤都用它。',
        'srecvMhandle': '用户 `recvbuff` 在**发送网卡侧**完成 RDMA 注册后得到的内存句柄（`void*`，名字 `srecv` = send from recvbuff，来自 `task->srecvNetHandles[c]`）。关键原因：在 Ring 算法的后续阶段，网卡需要把刚刚收进 `recvbuff` 的中间结果继续**发往下一跳**，若发送网卡和接收网卡不同（或注册域独立），就必须用这个“在发送网卡上为 `recvbuff` 注册的句柄”！',
        'getNextSendAddr': '纯虚函数：输入当前发送步号 `curStep`，由具体算法子类算出本次 RDMA 发送的显存地址 `sendbuffOut`、字节数 `sizeOut` 以及应使用的注册句柄 `mhandleOut`（`src/transport/net.cc:1309` 调用）。',
        'getNextRecvAddr': '纯虚函数：输入当前接收步号 `curStep`，由具体算法子类算出本次 RDMA 接收写入的显存地址 `recvbuffOut`、字节数 `sizeOut`（可为 `NULL`）以及接收注册句柄 `mhandleOut`（`src/transport/net.cc:1457,1553` 调用）。',
        'incRefCount': '成员函数：原子递增 `refCount` 并返回新值（`__ATOMIC_RELAXED`），在入队和分发给 Proxy 子任务时调用。',
        'decRefCount': '成员函数：原子递减 `refCount` 并返回新值（`__ATOMIC_RELEASE`），返回 `0` 时由调用方执行 `delete`。',
        'RingAlgorithm': '默认构造函数：仅把 `refCount` 清零为 `0`，其余几何参数由派生类构造函数填写。',
        '~RingAlgorithm': '虚析构函数：保证通过基类指针 `RingAlgorithm*` 执行 `delete` 时能正确析构派生类对象。',
    },
)

N[493] = dict(
    expect='RingARAlgorithm',
    zh='Ring AllReduce 零拷贝步进器',
    brief='RingAlgorithm 的 AllReduce 派生类，按“先 ReduceScatter、后 AllGather”共 2*(nRanks-1) 阶段精确推算每步零拷贝读写偏移。',
    what=(
        '在 Ring AllReduce 算法中，每个大循环（loop）包含 `2 * (nRanks - 1)` 个阶段：\n'
        '- **第 0 阶段（`curLoopStage == 0`）**：每个 rank 直接从自己的 `sendbuff` 发出初始分块（用 `sendMhandle`）。\n'
        '- **第 1 ~ `2*(nRanks-1)-1` 阶段**：GPU 把收到的邻居数据归约写进 `recvbuff`，然后发送端网卡直接从 `recvbuff` 对应分块读出并转发给下一跳（改用 `srecvMhandle`）！\n\n'
        '`RingARAlgorithm` 完整复刻了 GPU 侧 Ring AllReduce 的分块与对齐公式（包含尾块不足 `loopSize` 时按 16 字节对齐重算 `curChunkSize` 的逻辑），保证 CPU Proxy 算出的每一个地址和 GPU kernel 严丝合缝。'
    ),
    life='在 `src/enqueue.cc:713` 针对开启网络零拷贝的 `ncclFuncAllReduce` 构造；由 Proxy 线程在 `net.cc` 中按步调用并在 `refCount` 归零后销毁。',
    m={
        'ringIndex': '当前 rank 在这条 Ring 通道环序中的位置索引（`int`，来自 [[ncclRing.index]]）。决定每一步 `chunkId = (ringIndex + nRanks - 1 - chunkStage) % nRanks` 应该读写 `nRanks` 份切片中的哪一份。',
        'elemSize': '单个数据元素的字节大小（`int`，例如 `float` 为 4、`half`/`bf16` 为 2、`double` 为 8）。用来在尾块缩放时保证切分点按元素和 16 字节向量边界对齐（`collectives.h:136,143`）。',
        'chunkSize': '非尾部常规大循环中，单个 rank 分块（chunk）的字节大小（`ssize_t`）；`loopSize = nRanks * chunkSize`。',
        'slicePerChunk': '每个 chunk 内部切分的 slice 数量（`int`，等于 `chunkSteps / sliceSteps`），用来计算 `curSliceSize` 与切片偏移。',
        'getNextSendAddr': '成员函数：根据 `curStep` 算出循环号 `curLoop`、阶段号 `curLoopStage` 与分块号 `chunkId`；阶段 0 返回 `sendbuff` 偏移与 `sendMhandle`，其余阶段返回 `recvbuff` 偏移与 `srecvMhandle`，并在越界时安全回落长度为 0。',
        'getNextRecvAddr': '成员函数：根据 `curStep`（接收相位提前 `chunkSteps`）算出目标写入分块在 `recvbuff` 里的偏移量、有效字节数和 `recvMhandle`。',
        'RingARAlgorithm': '构造函数：保存 AllReduce 专属几何参数（`ringIndex`/`elemSize`/`chunkSize`/`slicePerChunk`）及基类 [[RingAlgorithm]] 的全部地址与句柄，设定 `nStepsPerLoop = 2 * (nRanks - 1) * chunkSteps`。',
        '~RingARAlgorithm': '析构函数（空实现，无需额外释放动态成员）。',
    },
)

N[494] = dict(
    expect='RingAGAlgorithm',
    zh='Ring AllGather 零拷贝步进器',
    brief='RingAlgorithm 的 AllGather 派生类，沿环序依次传递各 rank 分块，每轮共 nRanks-1 个阶段。',
    what=(
        '在 Ring AllGather 中，每个 rank 初始只拥有一份长为 `sendSize` 的局部数据，最终所有 rank 的 `recvbuff` 里都要按 rank 编号拼齐全部 `nRanks` 份数据（第 `r` 份位于 `recvbuff + r * sendSize`）。\n\n'
        '因此每轮循环只需 `nRanks - 1` 步：\n'
        '- 发送端第 0 阶段从自己的 `sendbuff` 发出本卡数据（`sendMhandle`）；后续阶段 `chunkStage` 从 `recvbuff + ringRanks[nRanks - chunkStage] * sendSize` 转发刚收到的上游数据（`srecvMhandle`）。\n'
        '- 接收端按 `ringRanks` 查出这一步收到的数据归属哪一号 rank（`rankDest`），直接让网卡 RDMA 写入 `recvbuff + rankDest * sendSize + elemOffset + sliceOffset`！'
    ),
    life='在 `src/enqueue.cc:711` 针对开启网络零拷贝的 `ncclFuncAllGather` 构造；由 Proxy 线程调用并在 `refCount` 归零后销毁。',
    m={
        'ringRanks': '指向当前通道 CPU 侧环序数组 [[ncclRing.userRanks]] 的指针（`int*`）。`ringRanks[0]` 是当前 rank 自己，`ringRanks[k]` 是顺着环数过去第 `k` 跳的 rank 编号，用于确定每步数据应放进 `recvbuff` 的哪一段。',
        'elemSize': '单个数据元素的字节大小（`int`），用于把 `curSliceSize` 按 16 元素和 `sliceSize` 规则对齐（`collectives.h:249,281`）。',
        'sendSize': '单个 rank 原始输入数据的总字节大小（`ssize_t`，等于 `task->count * elementSize`，`enqueue.cc:711`）。因为 `recvbuff` 按 rank 顺序拼接，第 `rankDest` 号 rank 的数据块起始位置就是 `rankDest * sendSize`。',
        'slicePerChunk': '每个 chunk 内切分的 slice 个数（`int`，等于 `chunkSteps / sliceSteps`）。',
        'getNextSendAddr': '成员函数：根据 `curStep` 算出当前发送阶段 `chunkStage`；第 0 阶段返回 `sendbuff` 与 `sendMhandle`，后续阶段查 `ringRanks[nRanks - chunkStage]` 返回 `recvbuff` 中对应 rank 槽位与 `srecvMhandle`。',
        'getNextRecvAddr': '成员函数：根据 `curStep` 查出当前接收的数据归属哪一个 `rankDest`，返回 `recvbuff + elemOffset + rankDest * sendSize + sliceOffset` 及 `recvMhandle`。',
        'RingAGAlgorithm': '构造函数：初始化 AllGather 专属参数与基类字段，设定 `nStepsPerLoop = (nRanks - 1) * chunkSteps`、`loopSize = chunkSize`。',
        '~RingAGAlgorithm': '析构函数（不释放外部借用的 `ringRanks` 指针）。',
    },
)

N[495] = dict(
    expect='RingBCAlgorithm',
    zh='Ring Broadcast 零拷贝步进器',
    brief='RingAlgorithm 的 Broadcast 派生类：root 从 sendbuff 发出，其余 rank 从 recvbuff 接力转发，每轮仅 1 个 chunk 步。',
    what=(
        'Ring Broadcast 是三者中最直观的流水线：数据从 `root` 出发，切成一块块沿环单向流动，一直传到 `root` 在环上的上一跳结束。\n\n'
        '因此在零拷贝模式下，不需要按 rank 号算复杂的多分块偏移：每推进一个循环（`nStepsPerLoop = chunkSteps`），'
        '如果当前 rank 是 `root` 就从 `sendbuff + offset` 发（`sendMhandle`），非 `root` 节点则直接从自己刚收到的 `recvbuff + offset` 转发给下一跳（`srecvMhandle`）；所有非 `root` 接收端则统一写入 `recvbuff + offset`（`recvMhandle`）。'
    ),
    life='在 `src/enqueue.cc:715` 针对开启网络零拷贝的 `ncclFuncBroadcast` 构造；由 Proxy 线程调用并在 `refCount` 归零后销毁。',
    m={
        'root': '本次 Broadcast 的广播源头 rank 编号（`int`，来自 `task->root`）。只有 `rank == root` 的节点从 `sendbuff` 取数据发送。',
        'rank': '当前本地 GPU 的 rank 编号（`int`，来自 [[ncclComm.rank]]），与 `root` 比较以决定发送时读 `sendbuff` 还是 `recvbuff`。',
        'nextRank': '当前 rank 在环上的下一跳 rank 编号（`int`，构造函数取自 `ringRanks[1]`）。经核实 NCCL 2.28.9 源码，当前仅在构造函数赋值保存，未在 `getNextSendAddr`/`getNextRecvAddr` 中直接读取。',
        'getNextSendAddr': '成员函数：按 `elemOffset + sliceOffset` 计算当前切片偏移；`rank == root` 时返回 `sendbuff + offset` 和 `sendMhandle`，否则返回 `recvbuff + offset` 和 `srecvMhandle`。',
        'getNextRecvAddr': '成员函数：按 `elemOffset + sliceOffset` 返回写入目标 `recvbuff + offset`、截断后的有效字节数和 `recvMhandle`。',
        'RingBCAlgorithm': '构造函数：保存 `root`/`rank`/`nextRank` 与基类字段，设定 `nStepsPerLoop = chunkSteps`、`loopSize = chunkSize`。',
        '~RingBCAlgorithm': '析构函数（空实现）。',
    },
)

# ==============================================================================
# C06：第二部分 —— PAT（Parallel Aggregated Trees）并行聚合树状态机与共享内存结构
# ==============================================================================

N[498] = dict(
    expect='ncclPatShmem',
    zh='PAT 算法块内共享内存区',
    key=True,
    brief='PAT 算法在 GPU 线程块共享内存（Shared Memory）里的“调度总控台”，存放 32 步环形任务槽与按 2 的幂次维度索引的收发连接状态。',
    what=(
        '在 GPU 端执行 **PAT（Parallel Aggregated Trees，并行聚合树）** 算法的 ReduceScatter（`src/device/reduce_scatter.h:91`）或 AllGather（`src/device/all_gather.h:122`）时，'
        '一个 CUDA 线程块（CTA）内部采用**“1 个大脑线程 + 512 个干活线程”的生产者-消费者架构**：\n'
        '- 第 512 号线程（`tid == NCCL_PAT_NWORKERS`）专门运行 [[PatRSAlgorithm]] 或 [[PatAGAlgorithm]]，算出每一步指令并写入 `ncclPatShmem.patSteps[step % 32]`。\n'
        '- 0~511 号 worker 线程按 `parallelFactor` 分成若干组，各自轮询 `patSteps[]` 取出待执行的 [[ncclPatStep]]，并通过 `recvDims[ps->recvDim]` 和 `sendDims[ps->sendDim]` 拿到对应二进制步长对端的 [[ncclPatPeer]] 连接状态，完成数据搬运与归约！\n\n'
        '整个 `ncclPatShmem` 直接复用 warp 0 的共享内存暂存区（`ncclScratchForWarp(0)`），零全局显存分配开销。'
    ),
    life='每个 PAT kernel 线程块启动时在共享内存 `ncclScratchForWarp(0)` 上初始化清零（`all_gather.h:122-128`、`reduce_scatter.h:91-97`）；贯穿本次集合任务执行完毕后随线程块退出自动回收。',
    analogy='就像工厂车间里的共享电子白板：车间主任（计算线程）把接下来的 32 道工序逐条写在白板环形区 `patSteps[32]` 上；各个工人班组（`parallelFactor` 组 worker）盯着白板领任务，并照着白板下方贴好的“32 个距离档位对端联络簿”（`sendDims`/`recvDims`）收发货。',
    m={
        'patSteps': '长度为 `NCCL_SHMEM_PAT_STEPS`（32）的 [[ncclPatStep]] 环形队列。计算线程往 `step % 32` 写入新步骤并通过释放语义设置 `flags`；worker 组消费完后把 `flags` 原子清零归还槽位，实现无锁流水线。',
        'parallelFactor': '本次 PAT 任务实际启用的**线程块内并行执行组数**（`int`，2 的幂，由计算线程调用 `patAlgo.getParallelFactor()` 算出后写入，worker 线程先自旋等待它变为非零）。例如 512 个 worker、16 个 warp，`parallelFactor=4` 时分成 4 组每组 4 个 warp 并行执行相邻的 4 个 PAT 步骤。',
        'localAccSize': '用于追踪写入本地最终输出缓冲（或本地读取）的最大累计字节/元素推进位置（`long long int`，初始 `0`），在 `prims_simple.h:1038` 通过 `atomicMax` 更新，供 PAT 聚合模式下判断本地内存访问进度。',
        'sendDims': '长度为 32 的 [[ncclPatPeer]] 数组（源码注释：足以覆盖高达 `2^32` 个 rank）。下标 `d`（`0..31`）对应二项树里发送给**距离为 `2^d` 的对端**的连接状态缓存（避免每次都去慢速全局显存翻找 [[ncclConnInfo]]）。',
        'recvDims': '长度为 32 的 [[ncclPatPeer]] 数组。下标 `d`（`0..31`）对应二项树里接收自**距离为 `2^d` 的对端**的连接状态缓存。',
    },
)

N[496] = dict(
    expect='ncclPatStep',
    zh='PAT 单步执行指令',
    key=True,
    brief='PAT 计算线程产出、worker 线程消费的一条微指令：描述这一步从哪个维度收、往哪个维度发、读写用户缓冲与 FIFO 的偏移及是否提交同步。',
    what=(
        'PAT 算法最巧妙的地方在于**聚合（Aggregation）**：当消息很小而集群很大时，与其每步单独发一个极小的数据包并同步一次 `head`/`tail`，'
        '不如把多个连续小步（最多 `postFreq` 个）拼装进**同一个 `NCCL_STEPS` 槽位的不同子偏移（`sendOffset`/`recvOffset`）**里，等到攒够一整批（`postSend == 1` 或 `postRecv == 1`）才统一推进一次同步信号！\n\n'
        '`ncclPatStep` 就是描述这单个微步的完整指令结构，由 [[PatRSAlgorithm.getNextOp]] 或 [[PatAGAlgorithm.getNextOp]] 填写，由 `prims_simple.h` 里的 `patReduce()` / `patCopy()` 解释执行。'
    ),
    life='作为 [[ncclPatShmem.patSteps]] 的 32 个槽位循环复用：计算线程在确认 `flags == 0` 后覆写该槽，并以 release 内存序写入 `flags` 通知 worker；worker 执行完 `patReduce()`/`patCopy()` 后由组内 0 号线程把 `flags` 置回 `0`。',
    m={
        'recvDim': '本步要从哪一个二进制维度接收数据（`int`，`0..31` 对应 [[ncclPatShmem.recvDims]] 下标，即相距 `2^recvDim` 的邻居；`-1` 表示本步**无需从网络/对端接收**，只需读本地输入缓冲）。',
        'sendDim': '本步要向哪一个二进制维度发送数据（`int`，`0..31` 对应 [[ncclPatShmem.sendDims]] 下标，即相距 `2^sendDim` 的邻居；`-1` 表示本步**无需再向外转发**，直接把结果写进本地最终输出缓冲）。',
        'recvOffset': '本步待读取的数据在当前接收缓冲槽内的元素偏移量（`int`，单位元素个数，等于 `(子步 % postFreq) * nelem`；不接收时为 `-1`）。当多个小步聚合在同一个接收槽时，靠它精准定位到属于自己的那一段。',
        'sendOffset': '本步要写入的数据在当前发送缓冲槽内的元素偏移量（`int`，单位元素个数；不发送时为 `-1`）。多个聚合子步依次填入同一发送槽的不同 `sendOffset`。',
        'stepOffset': '相对于该维度对端当前基准 `step` 的额外步数超前偏移（`int`，见 `prims_simple.h:992` 的 `(step + ps->stepOffset) % NCCL_STEPS`）。当多个并行 worker 组或跨聚合批次并发写入同一个对端槽位时，用它避免写冲突并错开不同槽位。',
        'postRecv': '接收完成确认开关（`int`，`0` 或 `1`）。为 `1` 时表示当前聚合批次的最后一片已接收消费完毕，需要把该接收维度的 `head` 向前推进并通知对端释放缓冲槽。',
        'postSend': '发送提交触发开关（`int`，`0` 或 `1`）。为 `1` 时表示当前聚合批次已攒满（或到本阶段末尾），立即把 `connFifo.size` 与 `tail` 提交出去，触发对端 GPU 或 Proxy 网卡发送这整批聚合数据。',
        'nelem': '本微步处理的元素个数（`int`，不含类型字节数，由 `min(chunkCount, end - offset)` 得到）。',
        'last': '结束标志位（`int`）：`0` 表示后续还有步骤；`1` 表示当前 worker 组拿到的是本组最后一步（做完即可退出循环）；`2` 表示整个 PAT 任务所有步骤全部生成完毕，计算线程与最后一个 worker 均退出（`all_gather.h:141,166`）。',
        'flags': '计算线程与 worker 之间的原子同步与跳过标志位图（`int`）：`0` 表示空闲可写；`PatUsed(0x1)` 表示有效待执行；`PatSkipped(0x2)` 表示因集群规模 `nranks` 不是 2 的幂而需要空跑跳过的占位步（保持并行组步调对齐）。',
        'inpIx': '本步要读取的本地用户**输入缓冲（`sendbuff`）起始元素下标**（`size_t`）。在 ReduceScatter 中对应 `sendDataRank * count + offset`（决定要读取哪份待归约数据）；在 AllGather 中通常为 `offset` 或 `0`。',
        'outIx': '本步要写入的本地用户**输出缓冲（`recvbuff`）起始元素下标**（`size_t`）。在 AllGather 中对应 `recvDataRank * count + offset`（决定收到的数据放到输出数组哪个 rank 区间）；在 ReduceScatter 中为 `offset`（仅最终本地落盘时使用）。',
    },
)

N[497] = dict(
    expect='ncclPatPeer',
    zh='PAT 维度对端连接缓存',
    brief='缓存在共享内存 ncclPatShmem 里的单个二进制维度（2^d 距离）的对端连接快照，省去每次访存全局显存的开销。',
    what=(
        'PAT 算法里每个 rank 需要和最多 `log2(nranks)` 个不同跨度（相距 `1, 2, 4, 8, ...`）的对端打交道。'
        '在 `Primitives` 初始化时（`src/device/prims_simple.h:676-694`），NCCL 把每个维度的 [[ncclConnInfo]] 关键热字段（缓冲地址、head/tail 指针、当前步数、单步容量）一次性拷贝到共享内存的 `ncclPatPeer` 里，'
        '执行期间所有等待/提交都直接读这份高速共享内存缓存，并在本步结束时把最新 `step` 写回全局显存的 `conn->step` 供下一次集合调用续接。'
    ),
    life='内嵌在 [[ncclPatShmem.sendDims]] 和 [[ncclPatShmem.recvDims]] 数组中；在 `Primitives` 构造（`primsModePatRs` / `primsModePatAg`）时填充初始化，执行期间由 `patReduce()` / `patCopy()` 实时更新，任务结束时将 `step` 落回全局 `conn->step`。',
    m={
        'step': '该维度连接当前的单调递增步数（`uint64_t`），用于对 `NCCL_STEPS`（8）取模定位缓冲槽，并在 `postSend`/`postRecv` 时刷写到 `tailPtr`/`headPtr` 以及全局 `conn->step`。',
        'conn': '指回显存中原始设备侧连接描述结构 [[ncclConnInfo]] 的指针，用于在步数推进后把最终 `step` 持久写回 `peer->conn->step`（`prims_simple.h:1030,1034`）。',
        'connFifo': '缓存自 [[ncclConnInfo.connFifo]] 的 [[ncclConnFifo]] 数组指针（长度 8），发送端在 `postSend` 时往 `connFifo[step%8].size` 写入本批聚合后的总字节数供 Proxy 网卡发送。',
        'buff': '缓存自 `conn->buffs[NCCL_PROTO_SIMPLE]` 的 Simple 协议传输缓冲区基址（`void*`），接收端从这里读、发送端往这里写。',
        'headPtr': '缓存自 [[ncclConnInfo.head]] 的指针（`uint64_t*`）。发送端轮询它判断对端是否已腾出空槽；接收端消费完后更新它通知对端释放槽位。',
        'tailPtr': '缓存自 [[ncclConnInfo.tail]] 的指针（`uint64_t*`）。接收端轮询它判断对端新数据是否到达；发送端写完后更新它通知对端来取。',
        'stepCache': '本维度对端进度指针（接收端缓存 `tailPtr`，发送端缓存 `headPtr`）的本地快照值（`uint64_t`）。在 `while (peer->stepCache 小于 目标步)` 循环里只有不够用时才重新发全局访存读取远端指针，显著减少显存/PCIe 轮询风暴。',
        'accSize': '记录发送方向已写入当前聚合缓冲区的最大累计元素位置（`long long int`，初始 `0`，`prims_simple.h:1039` 通过 `atomicMax` 更新），用于多个并行 worker 组并发写同一发送槽时算出最终要交给 `connFifo.size` 的精确总长度。',
        'connStepSize': '单个 `NCCL_STEPS` 缓冲槽能容纳的元素个数（`int`，等于 `conn->stepSize / sizeof(T)`，`prims_simple.h:682,693`）。用来按 `(step % NCCL_STEPS) * connStepSize + offset` 计算具体槽位地址。',
    },
)

N[499] = dict(
    expect='PatRSAlgorithm',
    zh='PAT ReduceScatter 状态机',
    key=True,
    brief='PAT（并行聚合树）ReduceScatter 算法的双端（Host/Device）步进状态机，通过 5 个状态阶段逐一产出 ncclPatStep 指令。',
    what=(
        '`PatRSAlgorithm`（按元素类型 `T` 实例化的模板类）是 PAT **ReduceScatter** 的核心大脑（带 `__device__ __host__` 修饰，意味着 **GPU 线程块的第 512 号计算线程** 与 **CPU Proxy 线程 `src/proxy.cc:647`** 运行的是完全相同的算法代码，从而天然保证 GPU 和网卡的收发步数 100% 对齐！）。\n\n'
        '它的工作原理可以通俗理解为**“二项归约树 + 小包聚合 + 多组并行”**：\n'
        '1. **构造期规划聚合与并行度**：若单通道数据很小、一个 FIFO 槽能装下多个小块，就成倍提高 `aggFactor`（聚合因子）和 `postFreq`（每几步才提交一次同步），同时确定块内最多分几组 worker 并行（`parallelFactor`）。\n'
        '2. **运行期 5 阶段状态机（`phase = 0..4`）**：每调用一次 `getNextOp(ps)`，按当前状态 `(phase, as, a, scale)` 产出一个 [[ncclPatStep]]：\n'
        '   - `phase 0`：起始叶子发射（只读本地输入并向 0 维发送）；\n'
        '   - `phase 1`：树中继归约（从 `recvDim` 收 + 叠加本地输入 → 发往下一个 `sendDim`，采用镜像位反转 `mirrorInvert` 让不同子树交错流水）；\n'
        '   - `phase 2` 与 `phase 3`：多级聚合收尾（`aggFactor > 1` 时，按 `scale` 倍增逐层把聚合块归约合拢）；\n'
        '   - `phase 4`：最终根收尾（接收最后一片并与本 rank 输入归约后落盘到 `recvbuff`，然后 `offset += chunkCount` 进入下一个 chunk，直到 `offset >= end` 设置 `ps->last = 2`）。'
    ),
    life='在 GPU 端 `RunWorkColl` 的 `ncclFuncReduceScatter / NCCL_ALGO_PAT` 特化（`src/device/reduce_scatter.h:100`）由计算线程在寄存器/局部内存构造；在 CPU 端 `src/proxy.cc:647` 由 Proxy 线程构造以推算跨机收发步数；任务结束即销毁。',
    sections={
        'offset': '① 数据切分范围与集群规模',
        'postFreq': '② 聚合因子、并行度与状态机游标',
        'min': '③ 位运算辅助函数与核心状态机接口',
    },
    m={
        'offset': '当前正在处理的通道内起始元素偏移量（`size_t`）。每完成一个完整 chunk 的所有 5 个阶段后递增 `chunkCount`，直到达到 `end`。',
        'end': '当前通道负责处理的结束元素偏移量（`size_t`，等于 `channelOffset + channelCount`）。',
        'count': '每个 rank 最终分得的总元素个数（`size_t`，即 ReduceScatter 的 `recvcount`）。用于把某份数据的归属 rank 换算成输入数组偏移 `rank * count + offset`。',
        'chunkCount': '每次 PAT 循环处理的最大块元素数（`int`，即单步 chunk 上限）。',
        'nelem': '当前这一轮 chunk 实际处理的元素个数（`int`，由 `getNelem()` 算出，等于 `min(chunkCount, end - offset)`，处理尾块时可能小于 `chunkCount`）。',
        'rank': '当前 GPU 的全局 rank 编号（`int`）。',
        'nranks': '通信器中的总 rank 数量（`int`，无需一定是 2 的幂；遇到超出 `nranks` 的虚拟树节点会自动标 `PatSkipped` 跳过）。',
        'nrPow2': '大于等于 `nranks` 的最小 2 的幂（`int`，`1 左移 log2Up(nranks)`），作为二项树满二叉坐标空间的总宽度。',
        'postFreq': '多少个连续微步聚合成一次同步提交（`int`，2 的幂）。构造函数中根据“单个 FIFO 槽 `stepSize` 能塞下几份 `channelSize * sizeof(T)`”决定，用于计算 `sendOffset`/`recvOffset` 与何时置位 `postSend`/`postRecv`。',
        'lastA': '当前聚合步内子步计数器 `a` 的有效上限（`int`）：`phase 0/1` 时等于 `aggFactor`，`phase 2/3` 收尾阶段逐级减半为 `aggFactor / (2 * scale)`，`phase 4` 为 `1`。',
        'parallelFactor': '允许块内 worker 并发执行的组数（`int`，初始取 `maxParallelFactor`，但不超过 `postFreq`，确保同批并行步彼此无数据依赖）。',
        'aggFactor': '总聚合因子（`int`，2 的幂，综合了单槽内聚合 `postFreq` 与跨 `stepDepth` 流水深度的聚合倍数，上限不超过 `nranks/2`）。',
        'as': '当前所处的**大聚合步（Aggregated Step）**倒数索引（`int`，从 `aggDelta - 1` 递减到 `1`，源码注释 `aggregated steps`）。',
        'a': '当前大聚合步 `as` 内部的**子步序号**（`int`，从 `0` 递增到 `max(lastA, parallelFactor) - 1`，源码注释 `step inside aggregated step`）。',
        'sendSkipped': '记录在聚合切换新对端时前面跳过的子步基点（`int`，源码注释 `number of skipped steps during aggregation`），用于用 `a - sendSkipped` 重新归零计算对新对端的 `sendOffset` 和 `stepOffset`。',
        'stepOffset': '当前累积的发送槽位步数超前偏移量（`int`），直接拷入 [[ncclPatStep.stepOffset]]，每当新对端开始时归零，每攒满一个 `postFreq` 批次自增 `1`。',
        'aggDelta': '相邻大聚合步之间的跨度步长（`int`，等于 `nrPow2 / aggFactor`），把总步数空间 `nrPow2` 均分成 `aggFactor` 组并行聚合。',
        'scale': '阶段 2 和阶段 3 收尾归约树时的层级缩放倍数（`int`，初始 `1`，每完成一轮 `phase 3` 翻倍 `scale *= 2`，直到 `scale == aggFactor` 进入 `phase 4`）。',
        'phase': '状态机当前所处阶段编号（`int`，取值 `0..4`）：`0` 叶子发送、`1` 树中继归约、`2` 聚合末层收 0 维发高维、`3` 聚合高层续归约、`4` 最终根收 0 维落盘。',
        'min': '内联辅助函数（`__device__ __host__`）：返回两个 `ssize_t` 中的较小值，避免依赖不兼容设备端的标准库头文件。',
        'getNelem': '内联辅助函数：计算当前 chunk 剩余有效元素数 `min(chunkCount, end - offset)`。',
        'mirrorInvert': '位运算辅助函数：把 `0..max-1` 范围内的整数 `i` 先做二进制位反序再按位取反（`i & mask == 0` 时累加镜像位），让 ReduceScatter 各子树访问顺序均匀交错，提前把高层依赖算出来避免流水线气泡。',
        'firstBitSet': '位运算辅助函数：找出整数 `i` 中最低有效非零位的下标（0-based，GPU 用 `__ffs`、CPU 用 `__builtin_ffs`，`i == 0` 返回 `max`），直接给出二项树这一步对应的收/发维度 `recvDim`/`sendDim`！',
        'resetA': '状态机辅助函数：进入新阶段或新大步 `as` 时重置子步游标 `a = 0`、`sendSkipped = stepOffset = 0`，并按 `phase` 和 `scale` 更新 `lastA`。',
        'reset': '状态机辅助函数：开始处理新一个 chunk 时重置 `nelem`、`phase = 0`、`scale = 1`、`as = aggDelta - 1` 并调用 `resetA()`。',
        'nBitsSet': '位运算辅助函数：计算整数 `i` 二进制中 `1` 的个数（GPU 用 `__popc`、CPU 用 `__builtin_popcount`），供 `newPeer()` 使用。',
        'newPeer': '位运算辅助函数：判断 `i` 的二进制是否只设置了连续的高位（如 `pow2=16` 时的 `8, 12, 14, 15`），用来精确捕捉聚合子步中**切换到了新的发送对端维度**的时刻，从而重置 `sendSkipped` 与 `stepOffset`。',
        'PatRSAlgorithm': '构造函数：输入缓冲槽字节数 `stepSize`、流水深度 `stepDepth`、最大并行度 `maxParallelFactor` 及数据范围与 rank 信息，自动推导出 `nrPow2`、`aggFactor`、`postFreq`、`parallelFactor`、`aggDelta` 并初始化状态机。',
        'getParallelFactor': '成员函数：返回构造期算出的实际块内并行组数 `parallelFactor`，写入 [[ncclPatShmem.parallelFactor]] 通知所有 worker 线程如何分组。',
        'getNextOp': '核心步进函数：根据当前状态填写一条完整的 [[ncclPatStep]] 微指令，推进 `(a, phase, as, scale, offset)` 到下一状态，并在末尾用 block 级 release 原子写设置 `ps->flags` 唤醒等待的 worker 线程。',
    },
)

N[500] = dict(
    expect='PatAGAlgorithm',
    zh='PAT AllGather 状态机',
    key=True,
    brief='PAT（并行聚合树）AllGather 算法的双端（Host/Device）步进状态机，与 PatRSAlgorithm 互为镜像，通过 3 个阶段逐一产出 ncclPatStep 指令。',
    what=(
        '`PatAGAlgorithm`（按元素类型 `T` 实例化的模板类）是 [[PatRSAlgorithm]] 的**数学对偶（反向镜像）**，专门驱动超大规模集群下的 PAT **AllGather**（把每张卡的一小块数据按 `O(log N)` 步高效广播拼接到所有卡的 `recvbuff`）：\n'
        '- **启动顺序相反**：ReduceScatter 是“多路汇总到根”（先跑大步 `phase 0/1`，最后收尾 `phase 2/3/4`）；AllGather 则是“从自己出发不断倍增扩散”（若 `aggFactor > 1` 先从 `phase 2` 逐级拆半 `scale /= 2` 铺开聚合树，再进入 `phase 1` 树中继转发和 `phase 0` 叶子落盘）。\n'
        '- **专用大步生成器（`nextAs()`）**：为了在反向广播时同样保证下游节点收到数据后能立刻继续转发、不产生流水线停顿，内部专门用 `asDim`、`v`、`bitCount[32]`、`bitZeroStep[32]` 维护了一套二进制格雷/递推序列生成器 `nextAs()`。\n\n'
        '同样带 `__device__ __host__` 修饰，供 GPU 计算线程（`src/device/all_gather.h:131`）与 CPU Proxy 线程（`src/proxy.cc:681`）同步运行。'
    ),
    life='在 GPU 端 `RunWorkColl` 的 `ncclFuncAllGather / NCCL_ALGO_PAT` 特化（`src/device/all_gather.h:131`）由计算线程构造；在 CPU 端 `src/proxy.cc:681` 由 Proxy 线程构造；任务结束即销毁。',
    sections={
        'offset': '① 数据切分范围、聚合因子与状态机游标',
        'asDim': '② 大聚合步（AS）二进制递推序列生成器状态',
        'min': '③ 位运算辅助函数与核心状态机接口',
    },
    m={
        'offset': '当前正在处理的通道内起始元素偏移量（`size_t`），每完成一整个 chunk 的全集群扩散后递增 `chunkCount`，直到达到 `end`。',
        'end': '当前通道负责处理的结束元素偏移量（`size_t`，等于 `channelOffset + channelCount`）。',
        'count': '每个 rank 贡献的原始输入元素总数（`size_t`，即 AllGather 的 `sendcount`），用于计算某 rank 数据落盘到输出缓冲的位置 `rank * count + offset`。',
        'chunkCount': '每次 PAT 循环处理的最大块元素数（`int`）。',
        'nelem': '当前这一轮 chunk 实际处理的元素个数（`int`，等于 `min(chunkCount, end - offset)`）。',
        'rank': '当前 GPU 的全局 rank 编号（`int`）。',
        'nranks': '通信器总 rank 数量（`int`）。',
        'nrPow2': '大于等于 `nranks` 的最小 2 的幂（`int`）。',
        'postFreq': '多少个连续微步聚合成一次同步提交（`int`，2 的幂），控制 `sendOffset`/`recvOffset` 与 `postSend`/`postRecv` 触发时机。',
        'lastA': '当前阶段内子步计数器 `a` 的有效上限（`int`）：`phase 0/1` 为 `aggFactor`，`phase 2` 为 `aggFactor / (2 * scale)`。',
        'parallelFactor': '允许块内 worker 并发执行的组数（`int`，不超过 `postFreq`）。',
        'aggFactor': '总聚合因子（`int`，2 的幂，上限不超过 `nranks/2`）。',
        'as': '当前所处的**大聚合步（Aggregated Step）**编码（`int`，由 `nextAs()` 按特殊二项广播顺序生成，源码注释 `aggregated steps`）。',
        'a': '当前大聚合步 `as` 内部的子步序号（`int`，从 `0` 递增，源码注释 `step inside aggregated step`）。',
        'aggDelta': '相邻大聚合步之间的跨度步长（`int`，等于 `nrPow2 / aggFactor`）。',
        'scale': '阶段 2 扩散树展开时的层级缩放倍数（`int`，初始 `aggFactor / 2`，每完成一轮 `phase 2` 减半 `scale /= 2`，降到 `0` 后进入 `phase 1`）。',
        'phase': '状态机当前所处阶段编号（`int`，取值 `0..2`）：`2` 为聚合初期倍增扩散、`1` 为主干树接收并转发到下一维度、`0` 为叶子只从 0 维接收并落盘到 `recvbuff`。',
        'asDim': '大聚合步编号空间 `aggDelta` 的二进制维度位数（`int`，等于 `log2Up(aggDelta)`，源码注释 `AS computation`），决定了 `bitCount`/`bitZeroStep` 的有效长度。',
        'v': '序列生成器 `nextAs()` 内部维护的当前 `as` 位图状态值（`int`，初始为 `0`），每次调用按各个位倒计时翻转对应比特 `v ^= (1 左移 d)`。',
        'bitCount': '长度为 32 的 `int` 倒计时数组：`bitCount[d]` 记录 `v` 的第 `d` 位还剩多少次 `nextAs()` 调用就会触发一次翻转，初始设为 `asDim - d`（高维先启动、低维依次错开）。',
        'bitZeroStep': '长度为 32 的 `int` 计数器数组（初始全为 `1`）：记录第 `d` 位已经回到 `0` 的次数，每次清零时结合 `firstBitSet(bitZeroStep[d], asDim)` 动态调整下次翻转间隔，从而生成最优无气泡的 AllGather 广播序。',
        'min': '内联辅助函数（`__device__ __host__`）：返回两个 `ssize_t` 中的较小值。',
        'getNelem': '内联辅助函数：返回当前 chunk 实际元素数 `min(chunkCount, end - offset)`。',
        'mirror': '位运算辅助函数：把 `0..max-1` 范围内的整数 `i` 做纯二进制位反转（保留原值不取反）。经核实 2.28.9 源码，该辅助函数保留在类内，当前 `getNextOp` 直接使用线性 `a` 与 `nextAs()`。',
        'firstBitSet': '位运算辅助函数：找出整数 `i` 最低有效非零位的下标（0-based），用于确定本步的 `sendDim`/`recvDim` 以及 `nextAs()` 的步进调整。',
        'resetA': '状态机辅助函数：重置子步游标 `a = 0`，并按当前 `phase` 和 `scale` 重新计算 `lastA`。',
        'reset': '状态机辅助函数：开始新一个 chunk 时重置 `nelem`、`scale = aggFactor/2`、`phase`、`v = 0`、`bitCount`/`bitZeroStep`，算出首个 `as = nextAs()` 并调用 `resetA()`。',
        'nextAs': '核心序列生成函数：更新各二进制位倒计时数组 `bitCount[0..asDim-1]` 并翻转 `v` 的对应位，产出下一个无流水线冲突的大聚合步编码 `as`。',
        'PatAGAlgorithm': '构造函数：根据 `stepSize`、`stepDepth`、`maxParallelFactor`、通道区间与 rank 参数推导出 `nrPow2`、`aggFactor`、`postFreq`、`parallelFactor`、`aggDelta` 与 `asDim`，然后调用 `reset()` 启动状态机。',
        'getParallelFactor': '成员函数：返回算出的块内并行组数 `parallelFactor`，供 worker 线程分组消费。',
        'getNextOp': '核心步进函数：按当前状态 `(phase, as, a, scale)` 填写一条 [[ncclPatStep]] 微指令，推进状态机到下一步，并在末尾用 block 级 release 原子写设置 `ps->flags` 通知 worker 线程执行 `patCopy()`。',
    },
)
