# -*- coding: utf-8 -*-
"""b20_ibvcore_1：第 21 章（InfiniBand Verbs 核心 ABI 上半：src/include/ibvcore.h 第 1–518 行，
共 38 个类型、312 个成员键，覆盖 GID 路由、HCA/端口能力、异步事件与 WC 完成条目、PD/MR/MW、AH/GRH、SRQ 与 QP 类型/容量）。
严格对照 NCCL 2.28.9 源码与 C12 net_ib 实际用法逐项核实编写。"""

CHAPTER_INTRO = {
    'C21': (
        '从本章起进入**第七篇：第三方硬件、驱动与协议接口附录（`C21`–`C24`）**。\n'
        '为什么 NCCL 源码里要自带一份 `src/include/ibvcore.h` 而不是直接引入系统头文件 `infiniband/verbs.h`？答案在 C12（[[ncclIbvSymbols]]）里已经露过面：'
        '为了做到**编译时不强依赖系统是否安装 `libibverbs-dev`、运行时通过 `dlopen("libibverbs.so.1")` 动态绑定符号**，NCCL 把 InfiniBand / RoCE RDMA 协议栈最核心的 80 个基础结构体和枚举内联到了 `ibvcore.h` 中！\n\n'
        '对初学者而言，阅读 RDMA / InfiniBand Verbs 只要抓住“**5 大对象 + 1 条数据流**”就能立刻融会贯通：\n'
        '1. **设备与端口体检（[[ibv_device_attr]] / [[ibv_port_attr]]）**：NCCL 在 C12 初始化网卡列表（[[ncclIbDev]]）时查询每张 HCA 的 GUID、最大 MR/QP 容量、链路层（IB 还是 RoCE 以太网）、激活速率（`active_width`/`active_speed`）和 `active_mtu`；\n'
        '2. **路由与寻址（[[ibv_gid]] / [[ibv_global_route]] / [[ibv_ah_attr]]）**：IB 子网内靠 16 位 `lid` 寻址，跨子网或 RoCE 以太网靠 128 位 `ibv_gid`（由 [[env:NCCL_IB_GID_INDEX]] 选定）和全局路由头（GRH）定位对端；\n'
        '3. **安全隔离与显存注册（[[ibv_pd]] / [[ibv_mr]] / [[ibv_access_flags]]）**：所有缓冲区必须先在保护域（PD）下注册成内存区域（MR）拿到本地钥匙 `lkey` 与远端钥匙 `rkey`，网卡 DMA 才能绕过 CPU 直接读写 GPU 显存（对应 C12 [[ncclIbMrCache]]）；\n'
        '4. **队列对 QP 与工作请求 WR（[[ibv_qp_type]] / [[ibv_qp_cap]] → 下半章 [[ibv_qp]] / [[ibv_send_wr]]）**：NCCL 用可靠连接（`IBV_QPT_RC`）的 QP 发起 `RDMA_WRITE_WITH_IMM`，通过 [[ibv_qp_cap]] 决定发送/接收深度与是否支持小包 Inline 内联发送（[[env:NCCL_IB_USE_INLINE]]）；\n'
        '5. **异步完成与故障监测（[[ibv_wc]] / [[ibv_wc_status]] / [[ibv_async_event]]）**：Proxy 线程不断轮询完成队列（CQ）取出 `ibv_wc` 确认发送/接收完成；遇到 `IBV_WC_RETRY_EXC_ERR` 或网卡端口断开（[[ibv_event_type]]）时据此排查网络故障！'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：GID 路由标识、设备类型与 HCA 硬件能力体检（6 个类型）
# ==============================================================================

N[583] = dict(
    expect='ibv_gid',
    zh='RDMA 128 位全局标识符（GID，类似 IPv6 地址）',
    key=True,
    brief='InfiniBand / RoCE 网络中唯一标识网卡端口的 128 位（16 字节）全局地址联合体，既可按原始字节数组 `raw[16]` 读写，也可拆成“64 位子网前缀 + 64 位接口 ID”访问，是 C12 [[ncclIbGidInfo]] 跨机握手交换的核心地址！',
    what=(
        '在纯 InfiniBand 子网内，数据包靠 16 位局部 ID（`lid`）就能找到对端；但一旦进入 **RoCE（RDMA over Converged Ethernet）以太网** 或 **跨子网路由的 InfiniBand**，就必须使用 128 位 `ibv_gid`。\n'
        '在 RoCEv2（受 [[env:NCCL_IB_ROCE_VERSION_NUM]] 控制）场景下，一张网卡的 GID 表里同时存着 IPv4 映射地址、IPv6 链路本地地址等多个槽位，NCCL 会根据 [[env:NCCL_IB_GID_INDEX]]（或自动选择算法）挑出一个 GID，打包进 [[ncclIbQpInfo]] 经带外交换给对端，最终写入对端 [[ibv_global_route.dgid]]！'
    ),
    life='通过 `ibv_query_gid()` 从网卡 GID 表查询得到，保存在 C12 [[ncclIbGidInfo]] 与 [[ibv_global_route]] / [[ibv_grh]] 中。',
    m={
        'raw': '16 字节原始网络字节序数组（`uint8_t[16]`），便于直接序列化、比较或解析 RoCEv2 内嵌的 IPv4/IPv6 地址。',
        'global': '按 InfiniBand 规范拆分的结构化视图，将 128 位 GID 分为高 64 位子网前缀与低 64 位接口 ID。',
        'global.subnet_prefix': '高 64 位子网前缀（网络字节序，大端存储）：用于跨子网路由识别目标子网（IB 默认常见 `0xfe80000000000000`）。',
        'global.interface_id': '低 64 位接口标识符（网络字节序）：通常由网卡端口的物理 GUID 派生，用于唯一区分同一子网内的具体端口。',
    },
)

N[585] = dict(
    expect='ibv_node_type',
    zh='RDMA 硬件节点类型枚举',
    brief='标识一个 InfiniBand / RDMA 设备的物理角色（主机通道适配器 HCA、交换机、路由器或以太网 RNIC），NCCL 使用的普通服务器网卡几乎全部属于 `IBV_NODE_CA` 或 `IBV_NODE_RNIC`。',
    what=(
        '存放在 `ibv_device.node_type` 中，用于向应用层区分枚举到的 RDMA 设备是服务器里的主网卡（Channel Adapter），还是管理态看到的交换机/路由器芯片。'
    ),
    life='在枚举本地 `ibv_device` 设备列表时只读查看。',
    m={
        'IBV_NODE_UNKNOWN': '`-1`：未知节点类型。',
        'IBV_NODE_CA': '`1`：通道适配器（Channel Adapter，通常即主机端 HCA 网卡，如 Mellanox/NVIDIA ConnectX 系列）。',
        'IBV_NODE_SWITCH': '`2`：InfiniBand 交换机节点。',
        'IBV_NODE_ROUTER': '`3`：InfiniBand 路由器节点。',
        'IBV_NODE_RNIC': '`4`：RDMA 网卡（典型指 iWARP 以太网 RDMA 网卡）。',
        'IBV_EXP_NODE_TYPE_START': '`32`：Mellanox 历史实验性节点类型编号起点（预留空隙以兼容标准新增项）。',
        'IBV_EXP_NODE_MIC': '`32`：历史实验性扩展，标识 Intel MIC（Xeon Phi）协处理器节点。',
    },
)

N[586] = dict(
    expect='ibv_transport_type',
    zh='RDMA 底层传输协议族枚举',
    brief='区分 RDMA 设备所属的底层传输协议族：InfiniBand/RoCE 均归属 `IBV_TRANSPORT_IB`，而基于 TCP 的 iWARP 归属 `IBV_TRANSPORT_IWARP`。',
    what=(
        '初学者常误以为 RoCE 网卡的 `transport_type` 会是 Ethernet——实际上 RoCE 复用 IB 传输层协议，所以 `transport_type` 仍是 `IBV_TRANSPORT_IB`，真正区分 IB 和 RoCE 的是端口属性里的 `link_layer`（`IBV_LINK_LAYER_INFINIBAND` 还是 `IBV_LINK_LAYER_ETHERNET`）！'
    ),
    life='存放在 `ibv_device.transport_type` 字段中，供网卡初始化时区分传输架构。',
    m={
        'IBV_TRANSPORT_UNKNOWN': '`-1`：未知传输类型。',
        'IBV_TRANSPORT_IB': '`0`：InfiniBand 传输协议族（包含原生 InfiniBand 与 RoCEv1/RoCEv2 网卡）。',
        'IBV_TRANSPORT_IWARP': '`1`：iWARP（Internet Wide Area RDMA Protocol，基于 TCP/IP 协议栈实现 RDMA）。',
        'IBV_EXP_TRANSPORT_TYPE_START': '`32`：历史实验性传输类型起始编号。',
        'IBV_EXP_TRANSPORT_SCIF': '`32`：历史实验性扩展，基于 Intel SCIF 总线的传输类型。',
    },
)

N[587] = dict(
    expect='ibv_device_cap_flags',
    zh='HCA 网卡设备级能力位掩码枚举',
    brief='填充在 [[ibv_device_attr.device_cap_flags]] 中的 17 个硬件特性标志位，告诉上层这块 HCA 支持哪些高级功能（如自动路径迁移、动态改 WR 大小、RNR NAK 生成、XRC 或流控引导）。',
    what=(
        '调用 `ibv_query_device()` 后，驱动把这块网卡芯片及固件支持的全部可选特性按位或（OR）进 `device_cap_flags`。\n'
        '上层库可以逐位检测硬件是否支持某项特性（例如 `IBV_DEVICE_RC_RNR_NAK_GEN` 关系到接收队列暂空时对端是否能收到 RNR 重试信号，避免连接直接超时断开）。'
    ),
    life='作为位掩码常量用于解析 [[ibv_device_attr.device_cap_flags]]。',
    m={
        'IBV_DEVICE_RESIZE_MAX_WR': 'bit 0（`0x0001`）：支持通过 `ibv_modify_qp` 动态调整已有 QP 的最大 WR 队列深度。',
        'IBV_DEVICE_BAD_PKEY_CNTR': 'bit 1（`0x0002`）：硬件维护非法分区键（Bad P_Key）错误计数器。',
        'IBV_DEVICE_BAD_QKEY_CNTR': 'bit 2（`0x0004`）：硬件维护非法队列键（Bad Q_Key）错误计数器。',
        'IBV_DEVICE_RAW_MULTI': 'bit 3（`0x0008`）：支持原始包组播（Raw Multicast）。',
        'IBV_DEVICE_AUTO_PATH_MIG': 'bit 4（`0x0010`）：支持自动路径迁移（APM，主路径故障时硬件自动切往备用路径）。',
        'IBV_DEVICE_CHANGE_PHY_PORT': 'bit 5（`0x0020`）：支持在 QP 已创建后修改其绑定的物理端口号。',
        'IBV_DEVICE_UD_AV_PORT_ENFORCE': 'bit 6（`0x0040`）：UD（不可靠数据报）模式下强制校验地址向量（AV）端口号匹配。',
        'IBV_DEVICE_CURR_QP_STATE_MOD': 'bit 7（`0x0080`）：支持在 `modify_qp` 时通过 `cur_qp_state` 显式校验当前 QP 状态。',
        'IBV_DEVICE_SHUTDOWN_PORT': 'bit 8（`0x0100`）：支持软件指令关闭物理端口。',
        'IBV_DEVICE_INIT_TYPE': 'bit 9（`0x0200`）：支持自定义端口初始化类型（InitType）。',
        'IBV_DEVICE_PORT_ACTIVE_EVENT': 'bit 10（`0x0400`）：端口链路恢复激活时会上报 `IBV_EVENT_PORT_ACTIVE` 异步事件。',
        'IBV_DEVICE_SYS_IMAGE_GUID': 'bit 11（`0x0800`）：支持系统镜像 GUID（`sys_image_guid`，标识共享同一机箱/物理卡的多个 HCA）。',
        'IBV_DEVICE_RC_RNR_NAK_GEN': 'bit 12（`0x1000`）：RC 可靠连接在接收缓冲暂缺时能够生成 RNR（Receiver Not Ready）NAK 包通知对端稍后重传。',
        'IBV_DEVICE_SRQ_RESIZE': 'bit 13（`0x2000`）：支持动态调整共享接收队列（SRQ）容量。',
        'IBV_DEVICE_N_NOTIFY_CQ': 'bit 14（`0x4000`）：支持每累积 N 个 CQE 触发一次 CQ 事件通知。',
        'IBV_DEVICE_XRC': 'bit 20（`0x100000`）：支持扩展可靠连接（XRC，减少大规模集群全连接 QP 数量）。',
        'IBV_DEVICE_MANAGED_FLOW_STEERING': 'bit 29（`0x20000000`）：支持硬件受管流引导规则（Flow Steering）。',
    },
)

N[588] = dict(
    expect='ibv_atomic_cap',
    zh='HCA 远程 RDMA 原子操作支持级别枚举',
    brief='指示网卡硬件对 RDMA 远程原子操作（Fetch-and-Add / Compare-and-Swap）的支持范围：不支持、仅同 HCA 内原子，还是跨全主机/PCIe 全局原子（`doca_verbs_ibv_wrapper.h` 副本直接继承本定义）。',
    what=(
        '存放在 [[ibv_device_attr.atomic_cap]] 中。如果硬件支持 `IBV_ATOMIC_GLOB`，意味着远端发起的 RDMA 原子操作不仅在同一块网卡内互斥，而且与本机 CPU 及其他 PCIe 设备的内存访问也是严格全局原子的。'
    ),
    life='由 `ibv_query_device()` 填入 [[ibv_device_attr.atomic_cap]]。',
    m={
        'IBV_ATOMIC_NONE': '`0`：该网卡不支持 RDMA 远程原子操作。',
        'IBV_ATOMIC_HCA': '`1`：原子性仅保证在同一块 HCA 发起的操作之间成立（不保证与本机 CPU/其他网卡并发访问互斥）。',
        'IBV_ATOMIC_GLOB': '`2`：全局原子性保证，远端 RDMA 原子操作与本机 CPU 及所有 PCIe 主设备之间均严格互斥。',
    },
)

N[589] = dict(
    expect='ibv_device_attr',
    zh='HCA 网卡全局硬件属性与资源配额体检表（40 成员）',
    key=True,
    brief='调用 `ibv_query_device()` 返回的网卡完整能力说明书，涵盖固件版本、芯片 GUID、物理端口数以及 QP/CQ/MR/PD/SGE/RDMA 并发深度等全套硬件上限，是 C12 [[ncclIbDev]] 建卡初始化的首要数据源！',
    what=(
        'NCCL 启动时发现本机 IB/RoCE 网卡后，第一步就会对每块网卡调用 `wrap_ibv_query_device()` 拿到 `ibv_device_attr`：\n'
        '- 用 `sys_image_guid` / `node_guid` 识别同一张物理多口网卡的归属关系（用于拓扑建模与 vNIC 合并）；\n'
        '- 用 `phys_port_cnt` 遍历每块卡上的所有物理口（通常 1 或 2 个）；\n'
        '- 用 `max_qp`、`max_qp_wr`、`max_sge`、`max_cqe`、`max_mr`、`max_qp_rd_atom` 限制单卡连接数、QP 深度与并发 RDMA Read/Atomic 上限，防止超过硬件配额导致建连失败！'
    ),
    life='在 `ncclIbInitDevices()` 等初始化阶段于栈上临时填充，提取关键配额与 GUID 后存入 C12 [[ncclIbDev]]。',
    sections={
        'fw_ver': '设备身份、固件与芯片版本',
        'max_qp': '核心队列资源上限（QP / CQ / SGE / MR / PD）',
        'max_qp_rd_atom': 'RDMA Read / Atomic 并发深度与原子能力',
        'max_ee': '扩展通信、组播、AH / FMR / SRQ 与物理端口配额',
    },
    m={
        'fw_ver': '64 字节固件版本号字符串（如 `"28.39.1002"`），常用于日志输出与硬件兼容性排查。',
        'node_guid': '64 位 HCA 节点全局唯一标识符（Node GUID），同一张卡在子网中的身份标识。',
        'sys_image_guid': '64 位系统镜像 GUID：同一张物理多口卡（或同机箱多 HCA）共享相同的 `sys_image_guid`，供 NCCL 拓扑层识别物理同卡。',
        'max_mr_size': '单个内存区域（[[ibv_mr]]）允许注册的最大连续字节数上限。',
        'page_size_cap': '硬件支持的内存页大小位掩码（每一位对应一种 2 的幂页大小，如 4 KiB / 64 KiB / 2 MiB）。',
        'vendor_id': '24 位 IEEE 厂商 ID（OUI，例如 Mellanox/NVIDIA 为 `0x0002c9`）。',
        'vendor_part_id': '厂商自定义的芯片型号 Part ID（可区分 ConnectX-6 / ConnectX-7 / ConnectX-8 等代际）。',
        'hw_ver': '网卡硬件步进/修订版本号。',
        'max_qp': '该 HCA 支持并发创建的最大队列对（QP）总数（直接影响 [[ncclIbDev]] 上报的 `maxComms`）。',
        'max_qp_wr': '单个 QP 的发送队列或接收队列允许挂起的最大工作请求（WR）数量上限。',
        'device_cap_flags': '设备级能力位掩码（按位组合 [[ibv_device_cap_flags]] 各枚举项）。',
        'max_sge': '单个非 RD 类型 WR 允许携带的最大分散-聚集元素（[[ibv_sge]]）个数。',
        'max_sge_rd': 'RD（Reliable Datagram）类型 WR 允许的最大 SGE 个数。',
        'max_cq': '该 HCA 支持同时存在的最大完成队列（CQ）总数。',
        'max_cqe': '单个 CQ 允许容纳的最大完成条目（[[ibv_wc]]）容量上限。',
        'max_mr': '该 HCA 支持同时注册的最大内存区域（[[ibv_mr]]）总数（影响 [[ncclIbMrCache]] 缓存策略）。',
        'max_pd': '该 HCA 支持同时创建的最大保护域（[[ibv_pd]]）总数。',
        'max_qp_rd_atom': '单个 QP 作为**响应端**最多允许同时在途（in-flight）的 RDMA Read 与 Atomic 请求数上限。',
        'max_ee_rd_atom': '单个 EE（End-to-End Context，RD 模式用）作为响应端的最大并发 RDMA Read/Atomic 数。',
        'max_res_rd_atom': '整张 HCA 所有 QP/EE 共享的响应端并发 RDMA Read/Atomic 资源总池上限。',
        'max_qp_init_rd_atom': '单个 QP 作为**发起端**最多允许同时在途的 RDMA Read 与 Atomic 请求数上限。',
        'max_ee_init_rd_atom': '单个 EE 作为发起端的最大并发 RDMA Read/Atomic 数。',
        'atomic_cap': '该 HCA 支持的远程 RDMA 原子操作级别（[[ibv_atomic_cap]]）。',
        'max_ee': '支持的最大 End-to-End 上下文数（RD 协议用，现代 IB/RoCE 罕用）。',
        'max_rdd': '支持的最大可靠数据报域（Reliable Datagram Domain）数量。',
        'max_mw': '支持同时绑定的最大内存窗口（[[ibv_mw]]）总数。',
        'max_raw_ipv6_qp': '支持的最大原始 IPv6 数据报 QP 数量。',
        'max_raw_ethy_qp': '支持的最大原始以太网类型（Raw Ethertype）QP 数量。',
        'max_mcast_grp': '支持加入的最大硬件组播组（Multicast Group）数量。',
        'max_mcast_qp_attach': '单个组播组最多可关联的 QP 数量。',
        'max_total_mcast_qp_attach': '整张 HCA 所有组播组累计可关联的 QP 总数上限。',
        'max_ah': '支持同时创建的最大地址句柄（Address Handle，UD 通信用）总数。',
        'max_fmr': '支持的最大快速内存区域（Fast Memory Region，内核态旧机制）数量。',
        'max_map_per_fmr': '每个 FMR 允许重新映射的最大次数。',
        'max_srq': '支持同时创建的最大共享接收队列（SRQ）数量。',
        'max_srq_wr': '单个 SRQ 允许挂起的最大接收 WR 数量。',
        'max_srq_sge': '单个 SRQ 接收 WR 允许的最大 SGE 个数。',
        'max_pkeys': '该 HCA 每个端口分区键表（P_Key Table）的最大表项数。',
        'local_ca_ack_delay': '本 HCA 收到数据包后回复 ACK 的最大内部处理延迟指数（换算公式为 4.096 微秒乘 2 的该次方，用于估算 [[env:NCCL_IB_TIMEOUT]]）。',
        'phys_port_cnt': '该 HCA 上的物理网络端口数量（编号从 `1` 到 `phys_port_cnt`，NCCL 遍历它们逐口探测活跃链路！）。',
    },
)


# ==============================================================================
# 第二部分：物理端口状态、MTU、链路层与端口属性（5 个类型）
# ==============================================================================

N[590] = dict(
    expect='ibv_mtu',
    zh='RDMA 路径最大传输单元（MTU）编码枚举',
    brief='InfiniBand / RoCE 单个数据包载荷大小编码（256 B 到 4096 B），两端建连修改 QP 状态到 RTR 时，必须取本端与对端 [[ibv_port_attr.active_mtu]] 的较小值写入 `path_mtu`！',
    what=(
        'MTU 越大，同等带宽下需要封装的包头越少、有效载荷占比越高：\n'
        '- 原生 InfiniBand 数据中心通常运行在 `IBV_MTU_4096`（4 KiB）；\n'
        '- RoCEv2 以太网交换机若开启 9000 字节巨型帧（Jumbo Frame）也能跑 `IBV_MTU_4096`，若只开默认 1500 字节帧则只能跑 `IBV_MTU_1024`！\n'
        '在 C12 建连握手时，两张卡各自上报 `active_mtu`，再取最小值保证链路上每个交换机都能无分片转发。'
    ),
    life='保存在 [[ibv_port_attr.max_mtu]] / `active_mtu` 及 [[ibv_qp_attr.path_mtu]] 中。',
    m={
        'IBV_MTU_256': '`1`：单包最大有效载荷 256 字节。',
        'IBV_MTU_512': '`2`：单包最大有效载荷 512 字节。',
        'IBV_MTU_1024': '`3`：单包最大有效载荷 1024 字节（标准 1500B 以太网帧下 RoCE 的常见 MTU）。',
        'IBV_MTU_2048': '`4`：单包最大有效载荷 2048 字节。',
        'IBV_MTU_4096': '`5`：单包最大有效载荷 4096 字节（高性能 IB 与开启巨型帧的 RoCE 集群标配）。',
    },
)

N[591] = dict(
    expect='ibv_port_state',
    zh='RDMA 物理端口逻辑状态机枚举',
    brief='描述网卡物理端口从断开到完全就绪的 6 个逻辑阶段；NCCL 在扫描网卡时只采纳状态严格等于 `IBV_PORT_ACTIVE`（4）的端口！',
    what=(
        '在 InfiniBand 子网中，即使网线插好了（物理层通电），端口也必须等待子网管理器（Subnet Manager，SM）分配完 LID 并完成配置，才会依次走过 `DOWN → INIT → ARMED → ACTIVE`。\n'
        '如果排查集群时发现 NCCL 跳过了某张 IB 网卡，最常见的元凶就是 `ibstat` 里端口停在 `INIT`（没跑 OpenSM）或 `DOWN`（光模块/线缆故障）而非 `ACTIVE`！'
    ),
    life='由 `ibv_query_port()` 写入 [[ibv_port_attr.state]]。',
    m={
        'IBV_PORT_NOP': '`0`：保留占位状态（无操作）。',
        'IBV_PORT_DOWN': '`1`：端口断开，物理链路未连通或被管理员关闭。',
        'IBV_PORT_INIT': '`2`：物理链路已联通，但尚未获得子网管理器（SM）分配的逻辑配置（IB 集群常见于未启动 SM）。',
        'IBV_PORT_ARMED': '`3`：端口已拿到基本配置，等待 SM 下发最后激活指令（可收发管理包，暂不可发用户数据）。',
        'IBV_PORT_ACTIVE': '`4`：端口完全激活就绪，可以正常收发 RDMA 用户数据（NCCL 启用该端口的必要前提！）。',
        'IBV_PORT_ACTIVE_DEFER': '`5`：链路短暂退化挂起态，若在恢复窗口内重连成功可直接回到 ACTIVE，否则跌回 DOWN。',
    },
)

N[592] = dict(
    expect='匿名枚举@ibvcore.h:157',
    zh='RDMA 端口底层链路层协议枚举（IB vs Ethernet/RoCE）',
    brief='`ibvcore.h` 定义的链路层标识常量，填入 [[ibv_port_attr.link_layer]]，是 NCCL 区分当前网卡跑的是**原生 InfiniBand** 还是 **RoCE 以太网** 的黄金判据！',
    what=(
        'C12 `net_ib` 在很多分支上行为完全不同，全靠检查 `portAttr.link_layer`：\n'
        '- 若为 `IBV_LINK_LAYER_INFINIBAND`：走原生 IB 寻址（`lid` 即可，除非跨子网开启路由 FLID / GRH，见 [[env:NCCL_IB_ROUTABLE_FLID_GID_INDEX]]）；\n'
        '- 若为 `IBV_LINK_LAYER_ETHERNET`：走 RoCE 模式，强制开启 `is_global = 1` 使用 GRH + GID 路由，并按 [[env:NCCL_IB_GID_INDEX]]、[[env:NCCL_IB_ROCE_VERSION_NUM]] 和 [[env:NCCL_IB_TC]]（DSCP/ECN 流控）配置 QP！'
    ),
    life='由 `ibv_query_port()` 写入 [[ibv_port_attr.link_layer]]。',
    m={
        'IBV_LINK_LAYER_UNSPECIFIED': '`0`：未指定/老驱动未上报链路层类型（传统上默认按 InfiniBand 处理）。',
        'IBV_LINK_LAYER_INFINIBAND': '`1`：原生 InfiniBand 链路层。',
        'IBV_LINK_LAYER_ETHERNET': '`2`：以太网链路层（即 RoCEv1 / RoCEv2，必须使用 GID 与 GRH 寻址）。',
        'IBV_EXP_LINK_LAYER_START': '`32`：历史实验性链路层类型起点。',
        'IBV_EXP_LINK_LAYER_SCIF': '`32`：历史实验性 SCIF 链路层。',
    },
)

N[593] = dict(
    expect='ibv_port_cap_flags',
    zh='RDMA 端口级能力标志位枚举（19 项）',
    brief='按位组合存放在 [[ibv_port_attr.port_cap_flags]] 中的端口特性掩码，指示该端口是否运行子网管理器、是否支持扩展高速率（HDR/NDR/XDR）、通信管理（CM）及基于 IP 的 GID（RoCEv2）等能力。',
    what=(
        '相比设备级能力 [[ibv_device_cap_flags]]，本枚举刻画的是单个物理端口上由子网架构与固件共同决定的能力集，例如 `IBV_PORT_EXTENDED_SPEEDS_SUP` 和 `IBV_PORT_IP_BASED_GIDS` 分别关系到高速端口速率识别与 RoCEv2 IP-GID 机制。'
    ),
    life='作为位掩码常量用于解析 [[ibv_port_attr.port_cap_flags]]。',
    m={
        'IBV_PORT_SM': 'bit 1（`0x0002`）：本端口当前正运行着子网管理器（Subnet Manager）。',
        'IBV_PORT_NOTICE_SUP': 'bit 2（`0x0004`）：支持发送子网 Notice 通知报文。',
        'IBV_PORT_TRAP_SUP': 'bit 3（`0x0008`）：支持向 SM 上报硬件 Trap 告警。',
        'IBV_PORT_OPT_IPD_SUP': 'bit 4（`0x0010`）：支持可选的包间延迟（Inter-Packet Delay）静态限速控制。',
        'IBV_PORT_AUTO_MIGR_SUP': 'bit 5（`0x0020`）：该端口支持自动路径迁移（APM）。',
        'IBV_PORT_SL_MAP_SUP': 'bit 6（`0x0040`）：支持 SL（Service Level）到 VL（Virtual Lane）的 QoS 映射表。',
        'IBV_PORT_MKEY_NVRAM': 'bit 7（`0x0080`）：管理密钥（M_Key）持久化保存在 NVRAM 中。',
        'IBV_PORT_PKEY_NVRAM': 'bit 8（`0x0100`）：分区键表（P_Key）持久化保存在 NVRAM 中。',
        'IBV_PORT_LED_INFO_SUP': 'bit 9（`0x0200`）：支持软件控制端口物理指示灯（LED）。',
        'IBV_PORT_SYS_IMAGE_GUID_SUP': 'bit 11（`0x0800`）：端口支持上报系统镜像 GUID。',
        'IBV_PORT_PKEY_SW_EXT_PORT_TRAP_SUP': 'bit 12（`0x1000`）：支持交换机外部端口 P_Key 违规 Trap。',
        'IBV_PORT_EXTENDED_SPEEDS_SUP': 'bit 14（`0x4000`）：支持扩展高速链路速率（FDR/EDR/HDR/NDR/XDR 等高速编码）。',
        'IBV_PORT_CM_SUP': 'bit 16（`0x10000`）：支持 InfiniBand 通信管理器（Communication Manager）协议。',
        'IBV_PORT_SNMP_TUNNEL_SUP': 'bit 17（`0x20000`）：支持 SNMP 隧道管理报文。',
        'IBV_PORT_REINIT_SUP': 'bit 18（`0x40000`）：支持端口热重新初始化。',
        'IBV_PORT_DEVICE_MGMT_SUP': 'bit 19（`0x80000`）：支持设备管理代理（Device Management Agent）。',
        'IBV_PORT_VENDOR_CLASS': 'bit 24（`0x1000000`）：支持厂商自定义管理报文类。',
        'IBV_PORT_CLIENT_REG_SUP': 'bit 25（`0x2000000`）：支持客户端重新注册（Client Reregister）事件。',
        'IBV_PORT_IP_BASED_GIDS': 'bit 26（`0x4000000`）：支持基于 IP 地址生成的 GID 表项（RoCEv2 关键特性）。',
    },
)

N[594] = dict(
    expect='ibv_port_attr',
    zh='RDMA 物理端口状态、速率与寻址属性结构（23 成员）',
    key=True,
    brief='调用 `ibv_query_port()` 返回的单端口实时体检表，是 C12 `ncclIbSpeed()` 计算 100/200/400/800 Gbps 带宽、判定 IB vs RoCE 链路层以及读取本地 `lid` / `active_mtu` / `gid_tbl_len` 的直接依据！',
    what=(
        'NCCL 枚举每个物理端口后，紧接着就靠 `ibv_port_attr` 做五大核心判断：\n'
        '1. **是否可用**：检查 `state == IBV_PORT_ACTIVE`；\n'
        '2. **什么网络**：看 `link_layer` 是原生 InfiniBand 还是 RoCE 以太网；\n'
        '3. **多快带宽**：用 `active_width`（通道数 1x/2x/4x/8x/12x）乘以 `active_speed` / `active_speed_ex`（单通道线速 SDR→HDR→NDR→XDR），精确算出 Mbps 上报给 C03 拓扑图引擎！\n'
        '4. **多大包长**：读取 `active_mtu` 并在建连握手时与对端协商；\n'
        '5. **路由参数**：IB 下读取本地 16 位 `lid` 与 `lmc`；RoCE/跨子网下按 `gid_tbl_len` 扫描并缓存 GID 表！'
    ),
    life='由 `wrap_ibv_query_port()` 填充，关键信息随后持久化到 C12 [[ncclIbDev]] 中。',
    sections={
        'state': '端口激活状态、MTU 与链路/消息容量',
        'lid': 'IB 子网局部寻址（LID / SM / VL / 超时）',
        'active_width': '物理带宽速率、链路层与扩展能力标志',
    },
    m={
        'state': '端口当前逻辑状态（[[ibv_port_state]]，必须为 `IBV_PORT_ACTIVE` 才会被 NCCL 纳入可用网卡）。',
        'max_mtu': '该端口硬件理论上支持的最高 MTU 档位（[[ibv_mtu]]）。',
        'active_mtu': '当前协商生效的实际 MTU 档位（[[ibv_mtu]]），C12 建连时直接取它与对端协商 `path_mtu`。',
        'gid_tbl_len': '该端口 GID 表的总槽位数（遍历查询 RoCE/IB GID 时的循环上界，也是校验 [[env:NCCL_IB_GID_INDEX]] 合法性的边界）。',
        'port_cap_flags': '端口能力位掩码（按位组合 [[ibv_port_cap_flags]]）。',
        'max_msg_sz': '单条 RDMA 消息允许传输的最大字节数上限（通常为 1 GiB 或 2 GiB，影响分片策略）。',
        'bad_pkey_cntr': '本端口累计检测到的非法 P_Key 违规数据包计数。',
        'qkey_viol_cntr': '本端口累计检测到的非法 Q_Key 违规数据包计数。',
        'pkey_tbl_len': '本端口分区键（P_Key）表的表项总数（与 [[env:NCCL_IB_PKEY]] 匹配查索引时使用）。',
        'lid': '本端口在 InfiniBand 子网中的 16 位局部标识符（Local ID，相当于 IB 二层地址；RoCE 模式下为 `0`）。',
        'sm_lid': '管理本子网的 Subnet Manager 所在的 16 位 LID。',
        'lmc': 'LID Mask Control（0–7）：表示本端口实际占用了连续 2 的 `lmc` 次方个 LID，可用于静态多路径分流（配合 `src_path_bits`）。',
        'max_vl_num': '端口支持的最大虚拟通道（Virtual Lane）数编码，用于 QoS 与防死锁隔离。',
        'sm_sl': '与子网管理器通信所用的默认服务等级（Service Level）。',
        'subnet_timeout': '子网传播延迟估计值（用于推导子网最大往返时间）。',
        'init_type_reply': 'SM 回复给端口的初始化类型标志。',
        'active_width': '当前物理链路实际激活的通道宽度编码（`1`=1x、`2`=4x、`4`=8x、`8`=12x、`16`=2x），与 `active_speed` 相乘得出总带宽。',
        'active_speed': '当前单通道激活线速编码（`1`=SDR 2.5G、`2`=DDR 5G、`4`=QDR 10G、`8`=FDR10、`16`=FDR 14G、`32`=EDR 25G、`64`=HDR 50G、`128`=NDR 100G）。',
        'phys_state': '物理层链路状态码（如 `5` 表示 LinkUp 物理层已握手成功）。',
        'link_layer': '底层链路层类型（`IBV_LINK_LAYER_INFINIBAND` 或 `IBV_LINK_LAYER_ETHERNET`，决定 IB 与 RoCE 分支）。',
        'flags': '端口附加标志字节（例如指示是否启用扩展标志位）。',
        'port_cap_flags2': '扩展的 16 位端口能力标志（补充 32 位 `port_cap_flags` 用尽后的新特性位）。',
        'active_speed_ex': '扩展单通道速率字段（用于编码高于 NDR 的新一代超高速率，如 XDR 200G/lane 等，与 `active_speed` 互补）。',
    },
)


# ==============================================================================
# 第三部分：异步事件通知与工作完成队列条目 WC（6 个类型）
# ==============================================================================

N[595] = dict(
    expect='ibv_event_type',
    zh='RDMA 异步硬件/队列异常事件类型枚举（22 项）',
    brief='由后台线程通过 `ibv_get_async_event()` 捕获的 22 种异步异常或拓扑变动事件（如端口断开 `PORT_ERR`、QP 致命错误 `QP_FATAL`、设备掉卡 `DEVICE_FATAL`、GID 变更等），直接关联 C12 的异步事件监听线程与 [[env:NCCL_IB_RETURN_ASYNC_EVENTS]]！',
    what=(
        '正常的发包完成通过轮询 CQ（[[ibv_wc]]）感知；而像“光模块突然松了端口断开”、“交换机重启导致 LID/GID 变了”、“CQ 溢出了”这类与单个数据包无关的底层事件，会通过独立的异步事件通道推送到 `ibv_async_event`。\n'
        '在 C12 `net_ib` 中，NCCL 为每块 HCA 启了一条 `ncclIbAsyncThread` 后台线程持续监听这些事件，一旦捕获致命错误（如 `IBV_EVENT_PORT_ERR` / `DEVICE_FATAL` / `QP_FATAL`），立即打印详细告警并在开启 [[env:NCCL_IB_RETURN_ASYNC_EVENTS]] 时将错误向上传导给通信域中止作业！'
    ),
    life='由 `ibv_get_async_event()` 填入 [[ibv_async_event.event_type]]。',
    m={
        'IBV_EVENT_CQ_ERR': '完成队列（CQ）发生溢出或访问错误（通常意味着 CQ 深度不够或轮询卡死）。',
        'IBV_EVENT_QP_FATAL': '某个 QP 遇到不可恢复的硬件/协议错误，已被强制转入 `ERR` 状态。',
        'IBV_EVENT_QP_REQ_ERR': 'QP 检测到非法的工作请求（Invalid Request Error）。',
        'IBV_EVENT_QP_ACCESS_ERR': 'QP 发生内存越界或权限违规访问（Access Violation）。',
        'IBV_EVENT_COMM_EST': '通信已建立（RTR 态的 QP 收到了对端发来的第一个合法数据包）。',
        'IBV_EVENT_SQ_DRAINED': 'QP 发送队列（Send Queue）中的在途请求已全部排空完毕。',
        'IBV_EVENT_PATH_MIG': 'QP 自动路径迁移（APM）成功切换到备用路径。',
        'IBV_EVENT_PATH_MIG_ERR': 'QP 路径迁移失败。',
        'IBV_EVENT_DEVICE_FATAL': '整张 HCA 网卡发生致命硬件故障或 PCIe 掉卡（不可恢复）。',
        'IBV_EVENT_PORT_ACTIVE': '某物理端口恢复为 `IBV_PORT_ACTIVE` 激活态。',
        'IBV_EVENT_PORT_ERR': '某物理端口链路中断（网线/光模块断开或交换机端口宕机，集群排障高频事件！）。',
        'IBV_EVENT_LID_CHANGE': '子网管理器重新分配了端口的 16 位 LID。',
        'IBV_EVENT_PKEY_CHANGE': '端口的分区键表（P_Key）发生变更。',
        'IBV_EVENT_SM_CHANGE': '主子网管理器（Master SM）发生切换。',
        'IBV_EVENT_SRQ_ERR': '共享接收队列（SRQ）发生致命错误。',
        'IBV_EVENT_SRQ_LIMIT_REACHED': 'SRQ 剩余接收缓冲数量跌破预设水位 `srq_limit`，提醒软件及时补发接收 WR。',
        'IBV_EVENT_QP_LAST_WQE_REACHED': '关联 SRQ 的 QP 在转入错误态后已消费完最后一个 WQE。',
        'IBV_EVENT_CLIENT_REREGISTER': 'SM 要求客户端重新注册组播与服务记录。',
        'IBV_EVENT_GID_CHANGE': '端口 GID 表项发生变更（常见于 RoCE 网卡 IP 地址变动或容器网络重建）。',
        'IBV_EXP_EVENT_DCT_KEY_VIOLATION': '`32`（实验扩展）：动态连接目标（DCT）收到非法 DC Key 报文。',
        'IBV_EXP_EVENT_DCT_ACCESS_ERR': '`33`（实验扩展）：DCT 访问权限违规。',
        'IBV_EXP_EVENT_DCT_REQ_ERR': '`34`（实验扩展）：DCT 请求格式非法。',
    },
)

N[596] = dict(
    expect='ibv_async_event',
    zh='RDMA 异步事件通知包',
    brief='`ibv_get_async_event()` 输出的事件载体，包含事件种类 `event_type` 和触发该事件的对象联合体 `element`（指向具体出事的 CQ、QP、SRQ 或物理端口号），处理完必须配对调用 `ibv_ack_async_event()` 确认！',
    what=(
        '因为一条异步事件可能是对象级（某个 `qp`/`cq`/`srq` 出错），也可能是端口级（某个 `port_num` 断开），也可能是设备级（整个 HCA 致命错误），所以本结构体用 `element` 联合体把对应源对象一并带给监听线程，便于精准定位哪条连接或哪个网口出了问题。'
    ),
    life='在 `ncclIbAsyncThread` 循环中于栈上声明，经 `ibv_get_async_event()` 填充、日志/错误处理后，调用 `ibv_ack_async_event()` 释放驱动引用。',
    m={
        'element': '匿名联合体：根据 `event_type` 的类别，存放触发本次异步事件的具体对象指针或端口号。',
        'element.cq': '当 `event_type == IBV_EVENT_CQ_ERR` 时有效，指向出错的完成队列 [[ibv_cq]]。',
        'element.qp': '当为 `IBV_EVENT_QP_*`、`COMM_EST`、`SQ_DRAINED`、`PATH_MIG*` 等 QP 事件时有效，指向目标 [[ibv_qp]]。',
        'element.srq': '当为 `IBV_EVENT_SRQ_*` 事件时有效，指向目标共享接收队列 [[ibv_srq]]。',
        'element.dct': '当为 `IBV_EXP_EVENT_DCT_*` 实验扩展事件时有效，指向动态连接目标句柄 `ibv_exp_dct`。',
        'element.port_num': '当为 `PORT_ACTIVE`/`PORT_ERR`/`LID_CHANGE`/`PKEY_CHANGE`/`GID_CHANGE` 等端口级事件时有效，记录 1-based 物理端口号。',
        'element.xrc_qp_num': '兼容旧版 XRC API 时携带的 XRC QP 编号。',
        'event_type': '异步事件的具体种类（[[ibv_event_type]]），决定如何解读上方 `element` 联合体。',
    },
)

N[598] = dict(
    expect='ibv_wc_status',
    zh='RDMA 工作完成状态码枚举（22 项，集群网络排障字典）',
    key=True,
    brief='存放在 [[ibv_wc.status]] 中的 22 个硬件执行结果码——日常训练日志里最常见的 `GOT completion with error 12`（`IBV_WC_RETRY_EXC_ERR`）或 `error 13`（`IBV_WC_RNR_RETRY_EXC_ERR`）就查这张表！',
    what=(
        '只要 `ibv_poll_cq()` 捞出的 [[ibv_wc]] 中 `status != IBV_WC_SUCCESS`，就意味着对应的 RDMA 传输失败，而且该 QP 会被网卡硬件立刻打入 `ERR` 状态，后续排在它后面的所有 WR 都会级联吐出 `IBV_WC_WR_FLUSH_ERR`（5）。\n'
        'NCCL 排障最常碰到的四大“明星错误码”：\n'
        '- **`IBV_WC_LOC_PROT_ERR`（4）**：本地 `lkey` 无效、缓冲区未注册或内存权限不足；\n'
        '- **`IBV_WC_REM_ACCESS_ERR`（10）**：远端 `rkey` 无效、写越界或未开 `IBV_ACCESS_REMOTE_WRITE`；\n'
        '- **`IBV_WC_RETRY_EXC_ERR`（12）**：发送端重传次数耗尽仍没收到对端 ACK（常见于网络丢包、交换机 PFC/ECN 没配好、MTU 不匹配或对端进程已崩！可调 [[env:NCCL_IB_TIMEOUT]] / [[env:NCCL_IB_RETRY_CNT]]）；\n'
        '- **`IBV_WC_RNR_RETRY_EXC_ERR`（13）**：对端接收队列暂时没有提前投递 `ibv_post_recv`，导致 RNR 重试耗尽！'
    ),
    life='由网卡硬件写入 CQE，驱动解码填入 [[ibv_wc.status]]，可通过 `ibv_wc_status_str()` 转为可读英文名。',
    sections={
        'IBV_WC_SUCCESS': '1. 成功与本地端错误（0–8：长度 / 保护 lkey / 队列冲刷）',
        'IBV_WC_REM_INV_REQ_ERR': '2. 远端错误与高频网络超时（9–13：rkey 越界 / 丢包重传 / RNR）',
        'IBV_WC_LOC_RDD_VIOL_ERR': '3. RD 数据报与严重/通用硬件故障（14–21）',
    },
    m={
        'IBV_WC_SUCCESS': '`0`：工作请求执行成功！',
        'IBV_WC_LOC_LEN_ERR': '`1`：本地长度错误（发送或接收缓冲区的总字节数小于实际到达消息长度，或超出单包限制）。',
        'IBV_WC_LOC_QP_OP_ERR': '`2`：本地 QP 操作错误（例如发包格式、状态或操作码与 QP 类型不匹配）。',
        'IBV_WC_LOC_EEC_OP_ERR': '`3`：本地 EE 上下文操作错误（RD 模式专用）。',
        'IBV_WC_LOC_PROT_ERR': '`4`：本地保护错误（`lkey` 错误、MR 未注册、MR 已注销或不属于当前 QP 的 PD）。',
        'IBV_WC_WR_FLUSH_ERR': '`5`：请求被冲刷中止（并非本 WR 自身出错，而是同一个 QP 上排在前面的某条 WR 出错把 QP 打入 ERR 态后，队列里剩余 WR 被批量吐出的伴随错误！）。',
        'IBV_WC_MW_BIND_ERR': '`6`：内存窗口（[[ibv_mw]]）绑定操作失败。',
        'IBV_WC_BAD_RESP_ERR': '`7`：收到对端发回的异常/无法识别的响应报文。',
        'IBV_WC_LOC_ACCESS_ERR': '`8`：本地内存访问权限违规（如尝试向只读 MR 执行本地写）。',
        'IBV_WC_REM_INV_REQ_ERR': '`9`：对端拒收：远端认为我们发过去的请求非法（如不支持的操作码或非法长度）。',
        'IBV_WC_REM_ACCESS_ERR': '`10`：对端内存保护/权限违规（`rkey` 不匹配、远端地址越界或远端 MR 未开启 `REMOTE_WRITE`/`REMOTE_READ`）。',
        'IBV_WC_REM_OP_ERR': '`11`：远端设备内部执行该请求时发生错误（例如对端硬件故障或响应异常）。',
        'IBV_WC_RETRY_EXC_ERR': '`12`（高频！）：传输层重传次数耗尽仍未收到对端 ACK——多由链路上丢包、对端进程异常退出、路由/RoCE GID/MTU 错配或拥塞超时引起。',
        'IBV_WC_RNR_RETRY_EXC_ERR': '`13`（高频！）：RNR（Receiver Not Ready）重试耗尽——对端接收队列为空没有及时投递 `post_recv` 缓冲。',
        'IBV_WC_LOC_RDD_VIOL_ERR': '`14`：本地可靠数据报域（RDD）不匹配违规。',
        'IBV_WC_REM_INV_RD_REQ_ERR': '`15`：远端拒绝了非法的可靠数据报（RD）请求。',
        'IBV_WC_REM_ABORT_ERR': '`16`：操作被远端主动中止。',
        'IBV_WC_INV_EECN_ERR': '`17`：非法的 EE 上下文编号。',
        'IBV_WC_INV_EEC_STATE_ERR': '`18`：EE 上下文处于非法状态。',
        'IBV_WC_FATAL_ERR': '`19`：发生不可恢复的严重硬件错误。',
        'IBV_WC_RESP_TIMEOUT_ERR': '`20`：等待响应超时。',
        'IBV_WC_GENERAL_ERR': '`21`：未归类的通用驱动/硬件错误。',
    },
)

N[599] = dict(
    expect='ibv_wc_opcode',
    zh='RDMA 工作完成操作码枚举（发送 vs 接收分类）',
    brief='存放在 [[ibv_wc.opcode]] 中的完成事件操作类型：低位 0–5 表示各种发送/RDMA/原子操作完成，巧妙地将 `IBV_WC_RECV` 定在 `0x80`（bit 7）使软件可用 `opcode & IBV_WC_RECV` 一键区分发送完成与接收完成！',
    what=(
        'NCCL 的跨机数据传输（C12 `net_ib`）主力采用 **RDMA Write with Immediate（带立即数的单边写）**：\n'
        '- 发送端发完后在发送 CQ 收到 `IBV_WC_RDMA_WRITE` 完成；\n'
        '- 接收端消耗一条预先投递的空 `post_recv` 并在接收 CQ 收到 `IBV_WC_RECV_RDMA_WITH_IMM`，顺便从 [[ibv_wc.imm_data]] 里取出对端捎带的 32 位立即数（用来编码多消息汇聚或实际长度！），同时完成“数据直落显存 + 通知接收端 Proxy”一举两得！'
    ),
    life='由网卡硬件填入完成条目 [[ibv_wc.opcode]]。',
    m={
        'IBV_WC_SEND': '`0`：一次 `IBV_WR_SEND`（双边发送）请求已完成。',
        'IBV_WC_RDMA_WRITE': '`1`：一次 `IBV_WR_RDMA_WRITE` 或 `RDMA_WRITE_WITH_IMM`（单边写）发送完成（NCCL 跨机发包主力！）。',
        'IBV_WC_RDMA_READ': '`2`：一次 `IBV_WR_RDMA_READ`（单边读，NCCL 常用于 GPUDirect Flush 或 GDR Read）完成。',
        'IBV_WC_COMP_SWAP': '`3`：一次远程原子 Compare-and-Swap 完成。',
        'IBV_WC_FETCH_ADD': '`4`：一次远程原子 Fetch-and-Add 完成。',
        'IBV_WC_BIND_MW': '`5`：一次内存窗口（MW）绑定完成。',
        'IBV_WC_RECV': '`0x80`（bit 7 置 1）：收到一条普通双边 `SEND` 消息（同时兼作判断所有接收类完成的位掩码）。',
        'IBV_WC_RECV_RDMA_WITH_IMM': '`0x81`：收到对端发来的 `RDMA_WRITE_WITH_IMM` 完成通知，且 [[ibv_wc.imm_data]] 携带 32 位立即数（NCCL 接收侧主力完成码！）。',
    },
)

N[600] = dict(
    expect='ibv_wc_flags',
    zh='RDMA 工作完成附加属性位掩码枚举',
    brief='存放在 [[ibv_wc.wc_flags]] 中的位标志，用于判断收到的完成条目是否带有 40 字节全局路由头（GRH）或 32 位立即数（`imm_data`）。',
    what=(
        '当接收端收到 `IBV_WC_RECV_RDMA_WITH_IMM` 或 `IBV_WC_RECV` 时，通过检查 `wc.wc_flags & IBV_WC_WITH_IMM` 即可确认 `wc.imm_data` 有效；UD 接收模式下检查 `IBV_WC_GRH` 可知接收缓冲区前 40 字节包含了 [[ibv_grh]] 路由头。'
    ),
    life='作为位掩码常量用于检测 [[ibv_wc.wc_flags]]。',
    m={
        'IBV_WC_GRH': 'bit 0（`0x01`）：表示接收缓冲区开头前 40 字节包含有效的全局路由头 [[ibv_grh]]（仅 UD 接收有效）。',
        'IBV_WC_WITH_IMM': 'bit 1（`0x02`）：表示 [[ibv_wc.imm_data]] 中携带了有效的 32 位网络字节序立即数。',
    },
)

N[601] = dict(
    expect='ibv_wc',
    zh='RDMA 工作完成队列条目（Work Completion / CQE）',
    key=True,
    brief='Proxy 线程高频调用 `ibv_poll_cq()` 从完成队列捞出的“快递签收单”——每一条 `ibv_wc` 都靠 `wr_id` 精确对应回此前投递的某个请求，并汇报成功与否（`status`）、传输字节数（`byte_len`）和捎带的 32 位 `imm_data`！',
    what=(
        '在 C12 `ncclIbTest()` 中，Proxy 线程每次轮询都会在栈上开一个 `struct ibv_wc wcs[64]` 数组批量 `ibv_poll_cq()`：\n'
        '1. 先检查 `wc.status == IBV_WC_SUCCESS`（出错立刻打印 `vendor_err` 和 `qp_num` 报错）；\n'
        '2. 通过 `wc.wr_id` 找回对应的 `ncclIbRequest`（发送或接收上下文）；\n'
        '3. 接收端根据 `wc.byte_len`（普通写）或 `ntohl(wc.imm_data)`（多消息汇聚时的立即数编码）确认每个子消息收到了多少字节，推进多 QP 拆分计数器（[[env:NCCL_IB_QPS_PER_CONNECTION]]）直至整笔请求完成！'
    ),
    life='由调用方在栈上批量分配数组，每次 `ibv_poll_cq()` 覆盖写入后立即消化处理。',
    m={
        'wr_id': '64 位软件自定义请求 ID：原封不动回传自投递时的 [[ibv_send_wr.wr_id]] / [[ibv_recv_wr.wr_id]]，用于 O(1) 定位上层请求槽位或指针！',
        'status': '硬件执行结果状态码（[[ibv_wc_status]]，`IBV_WC_SUCCESS` 表示成功，其余均为错误码）。',
        'opcode': '已完成的操作类型（[[ibv_wc_opcode]]，区分发送、RDMA 写、RDMA 读与各类接收完成）。',
        'vendor_err': '厂商私有硬件综合症错误码（Syndrome）：当 `status != IBV_WC_SUCCESS` 时供 NVIDIA/Mellanox 硬件团队定位精确底层微码原因。',
        'byte_len': '本次操作实际传输的字节数（对接收完成与 RDMA Write-with-Imm 接收端尤为关键；部分发送完成不保证填充）。',
        'imm_data': '网络字节序（大端）的 32 位立即数（仅当 `wc_flags & IBV_WC_WITH_IMM` 置位时有效，NCCL 接收端用来回传消息大小或元数据）。',
        'qp_num': '产生本条完成记录的本地队列对编号（Local QPN）。',
        'src_qp': '发送该报文的远端源队列对编号（主要在 UD 不可靠数据报接收时用于识别发件人）。',
        'wc_flags': '附加状态位掩码（按位组合 [[ibv_wc_flags]]，如 `IBV_WC_WITH_IMM`、`IBV_WC_GRH`）。',
        'pkey_index': '接收报文命中的分区键表索引（UD 接收有效）。',
        'slid': '发件人所在端口的 16 位源 LID（UD 接收有效）。',
        'sl': '该报文所使用的 4 位服务等级（Service Level，UD 接收有效）。',
        'dlid_path_bits': '目标 LID 的低位路径比特偏移（用于开启 `lmc` 多路径时的子路径识别，UD 接收有效）。',
    },
)


# ==============================================================================
# 第四部分：保护域 PD、XRC 域与内存注册 MR / 内存窗口 MW（9 个类型）
# ==============================================================================

N[602] = dict(
    expect='ibv_access_flags',
    zh='RDMA 内存区域（MR）访问权限位掩码枚举',
    key=True,
    brief='调用 `ibv_reg_mr()` / `ibv_reg_dmabuf_mr()` 注册显存或主机内存时传入的 6 项权限位组合，决定本地与远端网卡能否直接读、写或原子修改这块内存，并包含 PCIe 宽松序（Relaxed Ordering）提速开关！',
    what=(
        '在 C12 `ncclIbRegMrDmaBufInternal()` 注册显存缓冲时，NCCL 默认会组合 `IBV_ACCESS_LOCAL_WRITE | IBV_ACCESS_REMOTE_WRITE | IBV_ACCESS_REMOTE_READ`（以及视情况加上 `IBV_ACCESS_REMOTE_ATOMIC`）；'
        '而当硬件支持且开启 [[env:NCCL_IB_PCI_RELAXED_ORDERING]] 时，还会额外拼上 `IBV_ACCESS_RELAXED_ORDERING`（bit 20），允许 PCIe Root Complex 对发往网卡的 DMA 事务乱序重排，显著突破 PCIe 带宽瓶颈！\n'
        '注意 RDMA 协议有一条硬规矩：只要开了 `REMOTE_WRITE` 或 `REMOTE_ATOMIC`，就**必须**同时带上 `LOCAL_WRITE`，否则注册会直接失败！'
    ),
    life='作为 `access` 权限位掩码传给 `ibv_reg_mr()`、`ibv_reg_dmabuf_mr()`、`ibv_rereg_mr()` 及 `modify_qp(qp_access_flags)`。',
    m={
        'IBV_ACCESS_LOCAL_WRITE': 'bit 0（`0x01`）：允许本地网卡向这块内存写入数据（接收缓冲必备，也是开启远端写/原子的前置条件）。',
        'IBV_ACCESS_REMOTE_WRITE': 'bit 1（`0x02`）：允许远端节点凭 `rkey` 发起 `RDMA_WRITE` 直接改写本块内存（NCCL 跨机接收缓冲必备！）。',
        'IBV_ACCESS_REMOTE_READ': 'bit 2（`0x04`）：允许远端节点凭 `rkey` 发起 `RDMA_READ` 直接读取本块内存（NCCL GDR Flush / 远程 FIFO 读常用）。',
        'IBV_ACCESS_REMOTE_ATOMIC': 'bit 3（`0x08`）：允许远端节点对本块内存执行原子 Fetch-and-Add / Compare-and-Swap。',
        'IBV_ACCESS_MW_BIND': 'bit 4（`0x10`）：允许将内存窗口（[[ibv_mw]]）动态绑定到这块 MR 的子区间上。',
        'IBV_ACCESS_RELAXED_ORDERING': 'bit 20（`0x100000`）：启用 PCIe 宽松排序（Relaxed Ordering，受 [[env:NCCL_IB_PCI_RELAXED_ORDERING]] 控制），在多路 CPU/PCIe 拓扑上可大幅提升 RDMA 吞吐。',
    },
)

N[603] = dict(
    expect='ibv_pd',
    zh='RDMA 保护域对象（Protection Domain）',
    key=True,
    brief='RDMA 安全隔离的“沙箱/安全圈”句柄（`doca_verbs_ibv_wrapper.h` 副本直接继承本定义）：只有归属同一个 `ibv_pd` 的 QP、MR、SRQ 和 AH 才能互相访问，防止跨上下文误读写显存！',
    what=(
        '在 C12 `ncclIbDev` 初始化时，每块物理网卡会调用 `ibv_alloc_pd()` 分配一个全局共享的保护域 `ibv_pd`（存放在 `ncclIbDev.pd`）。\n'
        '此后该网卡上注册的所有显存区域（[[ibv_mr]]）和创建的所有队列对（[[ibv_qp]]）都挂在这同一个 `pd` 名下；只要网卡硬件发现某条 WR 使用的 `lkey` 对应的 MR 不属于本 QP 的 `pd`，就会当场拦截并上报 `IBV_WC_LOC_PROT_ERR`！'
    ),
    life='由 `ibv_alloc_pd(ctx)` 创建并保存在 C12 [[ncclIbDev.pd]] 中，随网卡引用计数归零时经 `ibv_dealloc_pd()` 释放。',
    m={
        'context': '指向该保护域所属的打开网卡设备上下文 [[ibv_context]]。',
        'handle': '内核驱动分配的 32 位保护域唯一标识号（uverbs 对象句柄），下发给硬件用于校验 QP 与 MR 的域归属。',
    },
)

N[604] = dict(
    expect='ibv_xrcd_init_attr_mask',
    zh='XRC 共享域初始化属性有效位掩码枚举',
    brief='填充在 [[ibv_xrcd_init_attr.comp_mask]] 中的位掩码，指示创建 XRC（eXtended Reliable Connected）保护域时 `fd` 与 `oflags` 字段哪些有效。',
    what=(
        'XRC 允许同一台物理机上的多个进程通过共享一个内核文件描述符 `fd` 来共用同一个 XRC 接收域（[[ibv_xrcd]]），从而把全连接集群所需的 QP 数量从进程级平方降到节点级平方；本掩码用于向 `ibv_open_xrcd()` 声明可选字段。'
    ),
    life='按位组合写入 [[ibv_xrcd_init_attr.comp_mask]]。',
    m={
        'IBV_XRCD_INIT_ATTR_FD': 'bit 0（`0x01`）：表示 [[ibv_xrcd_init_attr.fd]] 字段有效（用于跨进程共享同一个 XRC 域的 inode 文件描述符）。',
        'IBV_XRCD_INIT_ATTR_OFLAGS': 'bit 1（`0x02`）：表示 [[ibv_xrcd_init_attr.oflags]] 字段有效（如 `O_CREAT`）。',
        'IBV_XRCD_INIT_ATTR_RESERVED': 'bit 2（`0x04`）：保留位边界，标志后续扩展位起点。',
    },
)

N[605] = dict(
    expect='ibv_xrcd_init_attr',
    zh='XRC 域创建参数结构',
    brief='传给 `ibv_open_xrcd()` 的初始化属性包，通过 `comp_mask`、跨进程共享文件描述符 `fd` 与打开标志 `oflags` 指定如何创建或附着到一个 XRC 域（[[ibv_xrcd]]）。',
    what=(
        '主要用于多进程共享接收队列的 XRC 通信架构（NCCL 默认使用标准 RC 模式，不启用 XRC，本结构为 Verbs 标准 ABI 完整保留）。'
    ),
    life='调用 `ibv_open_xrcd()` 时在栈上临时构造传入。',
    m={
        'comp_mask': '有效字段位掩码（组合 [[ibv_xrcd_init_attr_mask]] 中的 `FD` / `OFLAGS` 位）。',
        'fd': '用于标识共享 XRC 域的普通文件或共享内存文件描述符（不跨进程共享时可填 `-1`）。',
        'oflags': '类似 `open()` 的打开行为标志（例如 `O_CREAT` 表示若该文件尚未关联 XRC 域则新建）。',
    },
)

N[606] = dict(
    expect='ibv_xrcd',
    zh='XRC 扩展可靠连接域句柄',
    brief='由 `ibv_open_xrcd()` 返回的 XRC 域（eXtended Reliable Connected Domain）对象句柄，用于在同节点多进程间共享 XRC SRQ（[[ibv_srq_init_attr_ex.xrcd]]）和 XRC 目标 QP。',
    what=(
        '作为 XRC 模式下接收侧资源共享的根锚点，由 `ibv_close_xrcd()` 销毁。'
    ),
    life='由 `ibv_open_xrcd()` 分配，挂入 [[ibv_srq_init_attr_ex.xrcd]] 或 XRC QP 属性，退出时 `ibv_close_xrcd()` 释放。',
    m={
        'context': '指向该 XRC 域所属的网卡设备上下文 [[ibv_context]]。',
    },
)

N[607] = dict(
    expect='ibv_rereg_mr_flags',
    zh='MR 原地重注册变更选项位掩码枚举',
    brief='传给 `ibv_rereg_mr()` 的控制标志位，允许在不先 `dereg_mr` 再重新 `reg_mr` 的情况下，原地修改已有 [[ibv_mr]] 的地址映射、所属 PD 或访问权限。',
    what=(
        '重注册可在某些场景下复用既有 MKey 槽位减少内核页表重建开销；本枚举指明本次调用要改动 MR 的哪些属性。'
    ),
    life='按位组合作为 `flags` 传入 `ibv_rereg_mr()`。',
    m={
        'IBV_REREG_MR_CHANGE_TRANSLATION': 'bit 0（`0x01`）：更新 MR 映射的虚拟内存起始地址 `addr` 与长度 `length`（重建网卡 IOMMU/MTT 页表）。',
        'IBV_REREG_MR_CHANGE_PD': 'bit 1（`0x02`）：将该 MR 迁移绑定到新的保护域 [[ibv_pd]]。',
        'IBV_REREG_MR_CHANGE_ACCESS': 'bit 2（`0x04`）：更新该 MR 的访问权限位（[[ibv_access_flags]]）。',
        'IBV_REREG_MR_KEEP_VALID': 'bit 3（`0x08`）：内部保留位，指示保持 MR 有效状态（一般不直接由用户设置）。',
    },
)

N[608] = dict(
    expect='ibv_mr',
    zh='RDMA 已注册内存区域句柄（Memory Region，含 lkey / rkey）',
    key=True,
    brief='调用 `ibv_reg_mr()` 或 `ibv_reg_dmabuf_mr()` 把一段显存/内存锁定并写入网卡页表后返回的“通行证”——里面最核心的就是给本端网卡 DMA 用的 **`lkey`** 和发给对端做远程 RDMA 写用的 **`rkey`**！',
    what=(
        '对 RDMA 初学者来说，理解 `ibv_mr` 就抓住了零拷贝通信的灵魂：\n'
        '1. **为什么必须注册？** 网卡 DMA 引擎直接按物理地址读写内存，不经过 CPU 页表；注册 MR 会把虚拟地址钉在物理内存/GPU 显存上（Pin）并在网卡硬件里建好虚拟→物理地址翻译表（MTT）；\n'
        '2. **`lkey`（Local Key）**：本机投递 [[ibv_sge]] 时填进去，告诉本地网卡“用这张翻译表读/写我的显存”；\n'
        '3. **`rkey`（Remote Key）**：C12 接收端把自己的 `(addr, rkey)` 写进远程 FIFO（[[ncclIbRemFifo]]）发给发送端，发送端就能不打扰接收端 CPU，直接发起 `RDMA_WRITE_WITH_IMM` 把数据写进对端 GPU 显存！\n'
        '因为反复注册/注销显存非常耗时，C12 专门维护了 [[ncclIbMrCache]] 缓存已注册的 `ibv_mr`（按页对齐合并复用）。'
    ),
    life='由 `ibv_reg_mr()` / `ibv_reg_dmabuf_mr()` 分配并缓存在 C12 [[ncclIbMrCache]] 或注册句柄中，在注销或销毁通信域时经 `ibv_dereg_mr()` 释放。',
    m={
        'context': '指向注册该内存区域的网卡设备上下文 [[ibv_context]]。',
        'pd': '指向该 MR 所属的保护域 [[ibv_pd]]（只有同 PD 下的 QP 才能使用它的 `lkey`/`rkey`）。',
        'addr': '所注册缓冲区的起始虚拟地址（可以是 Host 内存指针，也可以是启用 GPUDirect RDMA / DMA-BUF 后的 GPU 显存地址）。',
        'length': '所注册内存区域的字节长度。',
        'handle': '内核驱动内部分配的 32 位 MR 对象句柄。',
        'lkey': '本地密钥（Local Key）：填进本地发送/接收分散聚集项 [[ibv_sge.lkey]]，供本端网卡校验权限并查表执行 DMA。',
        'rkey': '远端密钥（Remote Key）：经带外或控制 FIFO 告知对端后，填进对端 [[ibv_send_wr]] 的 `wr.rdma.rkey`，授权对端直接 RDMA 读写本块内存！',
    },
)

N[609] = dict(
    expect='ibv_mw_type',
    zh='RDMA 内存窗口（MW）类型枚举',
    brief='区分 InfiniBand 内存窗口（Memory Window，用于在已注册大 MR 之上动态授予/撤销细粒度远端访问权限）的 Type 1 与 Type 2 两种绑定模型。',
    what=(
        '相比直接注销重建 MR，内存窗口（[[ibv_mw]]）允许在数据面上快速绑定/撤销一个局部 `rkey`：Type 1 归属整个 PD，Type 2 额外强绑定到单条 QP 并支持远端 `Send with Invalidate` 自动作废。'
    ),
    life='调用 `ibv_alloc_mw(pd, type)` 时传入。',
    m={
        'IBV_MW_TYPE_1': '`1`：Type 1 内存窗口，受 PD 保护，可通过 `ibv_bind_mw()` 重新绑定到 MR 的新区间或零长度撤销。',
        'IBV_MW_TYPE_2': '`2`：Type 2 内存窗口，与特定 QP 强绑定，支持通过发送工作请求快速绑定及由远端 `IBV_WR_SEND_WITH_INV` 报文自动失效。',
    },
)

N[610] = dict(
    expect='ibv_mw',
    zh='RDMA 内存窗口句柄（Memory Window）',
    brief='由 `ibv_alloc_mw()` 分配的内存窗口对象，持有独立于底层 [[ibv_mr]] 的可撤销远端密钥 `rkey`，用于细粒度动态授权远端 RDMA 访问。',
    what=(
        'NCCL 主路径直接缓存并复用 [[ibv_mr]] 而非内存窗口，本结构体为标准 Verbs ABI 完整性保留。'
    ),
    life='由 `ibv_alloc_mw()` 创建，通过 `ibv_dealloc_mw()` 销毁。',
    m={
        'context': '指向所属的网卡设备上下文 [[ibv_context]]。',
        'pd': '指向所属的保护域 [[ibv_pd]]。',
        'rkey': '分配给该内存窗口的 32 位远端访问密钥（绑定到某 MR 子区间后可交给对端使用）。',
    },
)


# ==============================================================================
# 第五部分：全局路由 GRH/AH、共享接收队列 SRQ 与 QP 类型/容量（12 个类型）
# ==============================================================================

N[611] = dict(
    expect='ibv_global_route',
    zh='RDMA 全局路由向量参数（GRH 构造输入，RoCEv2 必备）',
    key=True,
    brief='内嵌在 [[ibv_ah_attr.grh]] 中的全局三层路由参数包（`doca_verbs_ibv_wrapper.h` 副本直接继承本定义），在 RoCE 以太网或跨子网 IB 场景下，用来填写对端 `dgid`、本端 `sgid_index`、跳数限制与流量类别 `traffic_class`（DSCP/ECN）！',
    what=(
        '每次 C12 `ncclIbRtrQp()` 把 QP 从 `INIT` 推进到 `RTR`（Ready To Receive）时，只要链路是 RoCE（`link_layer == IBV_LINK_LAYER_ETHERNET`）或跨子网 IB 路由，就必须填满这个结构：\n'
        '- `dgid`：对端在握手阶段发过来的 128 位 [[ibv_gid]]；\n'
        '- `sgid_index`：本端选中的 GID 表索引（受 [[env:NCCL_IB_GID_INDEX]] 控制）；\n'
        '- `traffic_class`：对应 IPv4/IPv6 包头的 DSCP + ECN 字节（受 [[env:NCCL_IB_TC]] 与 [[env:NCCL_IB_FIFO_TC]] 控制），是 RoCEv2 无损网络 PFC 队列映射与 DCQCN 拥塞控制的生命线！'
    ),
    life='内嵌于 [[ibv_ah_attr.grh]]，在 `ibv_modify_qp(..., IBV_QP_AV)` 或 `ibv_create_ah()` 时写入网卡 QP 上下文。',
    m={
        'dgid': '目标端口的 128 位全局地址（[[ibv_gid]]，RoCEv2 下通常内嵌对端 IPv4/IPv6 地址）。',
        'flow_label': '20 位流标签（Flow Label）：供三层路由器/交换机做 ECMP 哈希选路以保证同流保序或跨链路分流。',
        'sgid_index': '本端端口 GID 表中的源 GID 槽位索引（告诉网卡发包时用本卡哪一个源 IP/GID，受 [[env:NCCL_IB_GID_INDEX]] 控制）。',
        'hop_limit': '三层最大转发跳数限制（相当于 IPv4 TTL / IPv6 Hop Limit，NCCL 典型填 `255` 防止跨多跳路由被提前丢弃）。',
        'traffic_class': '8 位流量类别字节（对应 RoCEv2 IP 包头的 TOS / DSCP + ECN 字段，受 [[env:NCCL_IB_TC]] 控制，用于交换机 QoS 优先级与 PFC 无损流控）。',
    },
)

N[612] = dict(
    expect='ibv_grh',
    zh='RDMA 40 字节线速全局路由报文头（Global Route Header）',
    brief='标准 InfiniBand / RoCE 线速报文里的 40 字节全局路由头（格式与 IPv6 基本头完全同构）；UD 接收端在 `IBV_WC_GRH` 置位时，网卡会把该头直接写在接收缓冲区的最前 40 字节。',
    what=(
        '注意区分 [[ibv_global_route]] 和 `ibv_grh`：\n'
        '- [[ibv_global_route]] 是软件**配置**给驱动的输入参数（传索引 `sgid_index`）；\n'
        '- `ibv_grh` 是真实跑在网线上的 **40 字节协议包头**（包含完整的源 `sgid` 与目的 `dgid`），UD 接收缓冲必须额外多预留 `sizeof(struct ibv_grh) == 40` 字节放这个头！'
    ),
    life='出现在 UD 接收缓冲区前 40 字节或底层原始抓包解析中。',
    m={
        'version_tclass_flow': '大端 32 位打包字段：由高到低依次包含 4 位 IP 版本号、8 位 Traffic Class 与 20 位 Flow Label。',
        'paylen': '大端 16 位载荷长度（Payload Length），不含这 40 字节 GRH 头本身。',
        'next_hdr': '8 位下一层协议头类型标识。',
        'hop_limit': '8 位剩余跳数限制（每经过一台路由器减 1）。',
        'sgid': '发送方的 128 位源全局标识符（[[ibv_gid]]）。',
        'dgid': '接收方的 128 位目的全局标识符（[[ibv_gid]]）。',
    },
)

N[613] = dict(
    expect='ibv_rate',
    zh='RDMA 静态限速档位编码枚举（2.5G 到 300G）',
    brief='填入 [[ibv_ah_attr.static_rate]] 的静态速率限制档位枚举；设 `IBV_RATE_MAX = 0` 表示不人为限速、全力跑满链路最大物理带宽（NCCL 默认全速发送）。',
    what=(
        '当高速发送端（例如 200G 口）给低速接收端（例如 100G 口）发包时，可以通过 `static_rate` 让硬件自动插入包间延迟（IPD）做硬件限速防止打爆交换机缓存；注意历史原因导致其枚举整数值并非单调递增（如 10G 为 3、30G 为 4、5G 为 5），必须按枚举名或 `ibv_rate_to_mbps()` 换算！'
    ),
    life='填入 [[ibv_ah_attr.static_rate]]，由 `ibv_modify_qp()` 或 `ibv_create_ah()` 下发给网卡。',
    m={
        'IBV_RATE_MAX': '`0`：不限速，使用当前物理链路允许的最大线速（NCCL 默认值）。',
        'IBV_RATE_2_5_GBPS': '`2`：限速 2.5 Gbps（1x SDR）。',
        'IBV_RATE_5_GBPS': '`5`：限速 5 Gbps（1x DDR）。',
        'IBV_RATE_10_GBPS': '`3`：限速 10 Gbps（4x SDR / 1x QDR）。',
        'IBV_RATE_20_GBPS': '`6`：限速 20 Gbps（4x DDR）。',
        'IBV_RATE_30_GBPS': '`4`：限速 30 Gbps（12x SDR）。',
        'IBV_RATE_40_GBPS': '`7`：限速 40 Gbps（4x QDR）。',
        'IBV_RATE_60_GBPS': '`8`：限速 60 Gbps（12x DDR）。',
        'IBV_RATE_80_GBPS': '`9`：限速 80 Gbps（8x QDR）。',
        'IBV_RATE_120_GBPS': '`10`：限速 120 Gbps（12x QDR）。',
        'IBV_RATE_14_GBPS': '`11`：限速 14 Gbps（1x FDR）。',
        'IBV_RATE_56_GBPS': '`12`：限速 56 Gbps（4x FDR）。',
        'IBV_RATE_112_GBPS': '`13`：限速 112 Gbps（8x FDR）。',
        'IBV_RATE_168_GBPS': '`14`：限速 168 Gbps（12x FDR）。',
        'IBV_RATE_25_GBPS': '`15`：限速 25 Gbps（1x EDR）。',
        'IBV_RATE_100_GBPS': '`16`：限速 100 Gbps（4x EDR）。',
        'IBV_RATE_200_GBPS': '`17`：限速 200 Gbps（8x EDR / 4x HDR）。',
        'IBV_RATE_300_GBPS': '`18`：限速 300 Gbps（12x EDR）。',
    },
)

N[614] = dict(
    expect='ibv_ah_attr',
    zh='RDMA 地址向量属性结构（Address Handle / Path Attributes）',
    key=True,
    brief='描述“从本地哪个网口、按什么服务等级和路由地址把包送到对端”的完整路径说明书（`doca_verbs_ibv_wrapper.h` 副本直接继承本定义），在 C12 `ncclIbRtrQp()` 中作为 [[ibv_qp_attr.ah_attr]] 下发给网卡！',
    what=(
        '不管是 RC 可靠连接把 QP 切到 `RTR` 状态（填进 `qpAttr.ah_attr`），还是 UD 模式创建地址句柄 `ibv_create_ah()`，描述目标路径的都是这同一个 `ibv_ah_attr`：\n'
        '- **原生同子网 InfiniBand**：`is_global = 0`，网卡只看 `port_num`、`dlid`（对端 16 位 LID）和 `sl`（受 [[env:NCCL_IB_SL]] 控制）；\n'
        '- **RoCE 或跨子网 IB**：`is_global = 1`，网卡启用内部 [[ibv_global_route]]（`grh`）里的 `dgid`、`sgid_index`、`traffic_class` 与 `hop_limit` 完成三层寻址与流控！'
    ),
    life='作为 [[ibv_qp_attr.ah_attr]] / `alt_ah_attr` 嵌入，在 QP 建连切换至 `IBV_QPS_RTR` 时配置到硬件。',
    m={
        'grh': '全局路由参数子结构（[[ibv_global_route]]），仅当 `is_global != 0`（RoCE 或跨子网 IB）时被硬件解析使用。',
        'dlid': '目标端口的 16 位局部标识符（Destination LID，原生 InfiniBand 必填；RoCE 模式下为 `0`）。',
        'sl': '4 位服务等级（Service Level，0–15），受 [[env:NCCL_IB_SL]]（及自适应路由 [[env:NCCL_IB_ADAPTIVE_ROUTING]] 策略）控制，决定交换机转发队列与路由算法。',
        'src_path_bits': '源 LID 路径低位偏移（配合端口 `lmc` 实现静态多路径负载均衡，默认为 `0`）。',
        'static_rate': '静态硬件限速档位（[[ibv_rate]]，NCCL 默认填 `IBV_RATE_MAX = 0` 不限速）。',
        'is_global': '全局路由启用标志：`1` 表示携带 GRH 并解析 `grh` 字段（RoCE 必为 `1`），`0` 表示纯 IB 子网内直连（仅用 `dlid`）。',
        'port_num': '发包使用的本机物理端口号（1-based，从 `1` 到 `phys_port_cnt`）。',
    },
)

N[615] = dict(
    expect='ibv_srq_attr_mask',
    zh='共享接收队列（SRQ）动态修改属性位掩码枚举',
    brief='调用 `ibv_modify_srq()` 修改共享接收队列参数时传入的位掩码，指示要修改最大容量 `max_wr` 还是低水位告警阈值 `srq_limit`。',
    what=(
        '当多个 QP 共享一个接收池（SRQ）时，软件可在运行期动态扩容或设置 `IBV_SRQ_LIMIT` 低水位线：一旦 SRQ 剩余空槽低于阈值，硬件自动触发 `IBV_EVENT_SRQ_LIMIT_REACHED` 异步事件提醒补包。'
    ),
    life='作为 `srq_attr_mask` 实参传给 `ibv_modify_srq()`。',
    m={
        'IBV_SRQ_MAX_WR': 'bit 0（`0x01`）：修改 SRQ 最大可挂起接收 WR 数量（需 HCA 支持 `IBV_DEVICE_SRQ_RESIZE`）。',
        'IBV_SRQ_LIMIT': 'bit 1（`0x02`）：设置或更新 SRQ 低水位异步告警阈值（[[ibv_srq_attr.srq_limit]]）。',
    },
)

N[616] = dict(
    expect='ibv_srq_attr',
    zh='共享接收队列（SRQ）容量与水位属性结构',
    brief='描述共享接收队列（Shared Receive Queue）的最大接收请求数 `max_wr`、单请求最大 SGE 数 `max_sge` 及低水位线 `srq_limit`，被 [[ibv_srq_init_attr]] 与 [[ibv_srq_init_attr_ex]] 内嵌复用。',
    what=(
        '在超大规模多连接场景下，如果给每个 QP 各自预投递大量接收缓冲会浪费内存；SRQ 允许多个 QP 共用一个接收缓冲池，由硬件按需动态配给。创建或查询 SRQ 时通过本结构协商实际分配到的容量。'
    ),
    life='内嵌于 [[ibv_srq_init_attr.attr]] 与 [[ibv_srq_init_attr_ex.attr]]，也用于 `ibv_query_srq()` / `ibv_modify_srq()`。',
    m={
        'max_wr': '该 SRQ 允许同时挂起的最大未完成接收工作请求（Receive WR）数量。',
        'max_sge': '该 SRQ 上单个接收 WR 最多可包含的分散-聚集元素（[[ibv_sge]]）数量。',
        'srq_limit': '低水位告警阈值：当 SRQ 剩余可用 WR 数降到此值以下时触发 `IBV_EVENT_SRQ_LIMIT_REACHED` 异步事件（`0` 表示关闭告警）。',
    },
)

N[617] = dict(
    expect='ibv_srq_init_attr',
    zh='基础共享接收队列（SRQ）创建参数结构',
    brief='传给经典 `ibv_create_srq(pd, &init_attr)` 的初始化参数包，仅包含用户自定义上下文指针 `srq_context` 与容量属性 [[ibv_srq_attr]]。',
    what=(
        '用于创建标准基础型 SRQ（不含 XRC 扩展字段）；若需创建 XRC SRQ，请改用扩展版 [[ibv_srq_init_attr_ex]]。'
    ),
    life='在调用 `ibv_create_srq()` 时于栈上构造，调用完成后由驱动回填实际生效的 `attr` 容量。',
    m={
        'srq_context': '用户自定义不透明上下文指针，后续异步事件拿到 `ibv_srq*` 时可通过 `srq->srq_context` 找回上层归属对象。',
        'attr': 'SRQ 容量与水位配置（[[ibv_srq_attr]]），创建返回后会更新为硬件实际授予的值。',
    },
)

N[618] = dict(
    expect='ibv_srq_type',
    zh='共享接收队列（SRQ）工作类型枚举',
    brief='在扩展接口 [[ibv_srq_init_attr_ex.srq_type]] 中区分普通共享接收队列（`IBV_SRQT_BASIC`）与 XRC 跨进程共享接收队列（`IBV_SRQT_XRC`）。',
    what=(
        '普通 SRQ 只能给同一进程/PD 内的 QP 共享；XRC SRQ 则挂在 [[ibv_xrcd]] 下面，并拥有独立的 `srq_num` 供远端 XRC Send QP 直接按编号寻址投递。'
    ),
    life='填入 [[ibv_srq_init_attr_ex.srq_type]]。',
    m={
        'IBV_SRQT_BASIC': '`0`：标准基础型共享接收队列（等价于 `ibv_create_srq` 创建的 SRQ）。',
        'IBV_SRQT_XRC': '`1`：XRC 扩展型共享接收队列（必须同时在 [[ibv_srq_init_attr_ex]] 中提供 `xrcd` 与 `cq`）。',
    },
)

N[619] = dict(
    expect='ibv_srq_init_attr_mask',
    zh='扩展 SRQ 创建参数有效字段位掩码枚举',
    brief='填入 [[ibv_srq_init_attr_ex.comp_mask]] 的向前兼容掩码，向 `ibv_create_srq_ex()` 显式声明哪些扩展字段（`srq_type` / `pd` / `xrcd` / `cq`）已被填充。',
    what=(
        'Verbs 扩展接口（`*_ex`）普遍采用 `comp_mask` 机制，确保旧程序与新版库之间结构体增长时不破坏二进制兼容性。'
    ),
    life='按位组合写入 [[ibv_srq_init_attr_ex.comp_mask]]。',
    m={
        'IBV_SRQ_INIT_ATTR_TYPE': 'bit 0（`0x01`）：表示 `srq_type` 字段有效。',
        'IBV_SRQ_INIT_ATTR_PD': 'bit 1（`0x02`）：表示保护域指针 `pd` 字段有效。',
        'IBV_SRQ_INIT_ATTR_XRCD': 'bit 2（`0x04`）：表示 XRC 域指针 `xrcd` 字段有效（创建 XRC SRQ 必填）。',
        'IBV_SRQ_INIT_ATTR_CQ': 'bit 3（`0x08`）：表示接收完成队列指针 `cq` 字段有效（创建 XRC SRQ 必填）。',
        'IBV_SRQ_INIT_ATTR_RESERVED': 'bit 4（`0x10`）：保留位边界。',
    },
)

N[620] = dict(
    expect='ibv_srq_init_attr_ex',
    zh='扩展共享接收队列（SRQ Ex）创建参数结构',
    brief='传给 `ibv_create_srq_ex()` 的扩展初始化参数包，在 [[ibv_srq_init_attr]] 基础上增加 `comp_mask`、`srq_type`、`pd`、`xrcd` 与 `cq`，支持创建 XRC 共享接收队列。',
    what=(
        '通过 `comp_mask` 控制各扩展成员的可见性：创建普通 SRQ 只需 `TYPE | PD`，创建 XRC SRQ 需同时指定 `TYPE | PD | XRCD | CQ`。'
    ),
    life='调用 `ibv_create_srq_ex()` 时在栈上临时构造传入。',
    m={
        'srq_context': '用户自定义上下文指针。',
        'attr': 'SRQ 容量与水位属性（[[ibv_srq_attr]]）。',
        'comp_mask': '扩展字段有效位掩码（按位组合 [[ibv_srq_init_attr_mask]]）。',
        'srq_type': 'SRQ 类型（[[ibv_srq_type]]：`BASIC` 或 `XRC`）。',
        'pd': '该 SRQ 所属的保护域 [[ibv_pd]]。',
        'xrcd': '仅 XRC SRQ 有效：所属的 XRC 共享域 [[ibv_xrcd]]。',
        'cq': '仅 XRC SRQ 有效：接收完成事件上报的目标完成队列 [[ibv_cq]]。',
    },
)

N[621] = dict(
    expect='ibv_qp_type',
    zh='RDMA 队列对（QP）传输服务类型枚举',
    key=True,
    brief='决定一条 QP 是面向连接可靠传输（`IBV_QPT_RC`）、不可靠连接（`UC`）、不可靠数据报（`UD`）还是 XRC/原始帧/动态连接——**NCCL 全部数据面与控制 FIFO QP 均采用 `IBV_QPT_RC`**！',
    what=(
        '在创建 QP 时填入 [[ibv_qp_init_attr.qp_type]]。对初学者最关键的是分清三种经典类型：\n'
        '- **`IBV_QPT_RC`（Reliable Connected，可靠连接）**：类似 TCP 但由网卡硬件全卸载，保证**不丢包、不乱序**，且同时支持 `Send/Recv`、`RDMA Write/Read` 和 `Atomic`——NCCL C12 的所有跨机数据通道和远程 FIFO 都建在 RC QP 上！\n'
        '- **`IBV_QPT_UC`（Unreliable Connected，不可靠连接）**：面向连接但不做重传确认，支持 `Send` 和 `RDMA Write` 但不支持 `RDMA Read`/`Atomic`；\n'
        '- **`IBV_QPT_UD`（Unreliable Datagram，不可靠数据报）**：类似 UDP，一条 QP 可用不同 [[ibv_ah_attr]] 给任意对端发单包（受单 MTU 限制），支持硬件组播。'
    ),
    life='创建 QP 时写入 [[ibv_qp_init_attr.qp_type]]，并只读保存在已创建 [[ibv_qp.qp_type]] 中。',
    m={
        'IBV_QPT_RC': '`2`：可靠连接（Reliable Connected）——网卡硬件保证可靠有序传输并支持全套 RDMA 单边/双边操作，是 NCCL 绝对主力！',
        'IBV_QPT_UC': '`3`：不可靠连接（Unreliable Connected）——一对一连接但不做硬件 ACK 重传。',
        'IBV_QPT_UD': '`4`：不可靠数据报（Unreliable Datagram）——无连接多对多单包收发，支持组播，不支持 RDMA 单边读写。',
        'IBV_QPT_XRC': '`5`：兼容旧版 Mellanox XRC 的历史 QP 类型编码。',
        'IBV_QPT_RAW_PACKET': '`8`：原始网络帧（Raw Packet）QP，绕过传输层直接收发完整二/三层以太网帧。',
        'IBV_QPT_RAW_ETH': '`8`：`IBV_QPT_RAW_PACKET` 的同义别名（原始以太网帧 QP）。',
        'IBV_QPT_XRC_SEND': '`9`：标准 XRC 发送端（Initiator）QP，可向远端同一 XRC 域内的任意 XRC SRQ 发送数据。',
        'IBV_QPT_XRC_RECV': '`10`：标准 XRC 接收目标端（Target）QP，挂载在 [[ibv_xrcd]] 下承接远端连接。',
        'IBV_EXP_QP_TYPE_START': '`32`：历史实验性 QP 类型起始编号。',
        'IBV_EXP_QPT_DC_INI': '`32`：历史实验性动态连接发起端（Dynamic Connected Initiator，DCI）QP 类型。',
    },
)

N[622] = dict(
    expect='ibv_qp_cap',
    zh='RDMA 队列对（QP）发送/接收队列深度与 Inline 能力配置',
    key=True,
    brief='内嵌在 [[ibv_qp_init_attr.cap]] 中的 5 项 QP 容量配额，决定这条 QP 最多能挂多少在途发送/接收 WR、每条 WR 最多几段 SGE，以及能否把小包直接塞进 WQE 门铃里做零 DMA 延迟的 Inline 内联发送！',
    what=(
        '在 C12 `ncclIbCreateQp()` 创建每条 [[ncclIbQp]] 时，NCCL 会把精心算好的容量写进 `ibv_qp_cap` 交给 `ibv_create_qp()`：\n'
        '- `max_send_wr` / `max_recv_wr`：决定在途发包和预投递接收槽的上限（例如按 `NCCL_NET_MAX_REQUESTS` 与每步拆分数计算，避免队列满导致 `isend` 返回空请求）；\n'
        '- `max_send_sge` / `max_recv_sge`：每条 WR 支持几段不连续缓冲（NCCL 发控制 FIFO 或聚合小块时通常设为 1–2）；\n'
        '- `max_inline_data`：开启 [[env:NCCL_IB_USE_INLINE]] 时设为一个正字节数（如 `sizeof(ncclIbSendFifo)` 或默认门限），让几十字节的小控制包直接随 WQE 一起推送到网卡，省去网卡再回 PCIe 读一次主存的额外延迟！\n'
        '注意：`ibv_create_qp()` 返回时，驱动会把硬件**实际向上取整授予**的容量回填到这个结构里。'
    ),
    life='内嵌于 [[ibv_qp_init_attr.cap]] 与 [[ibv_qp_attr.cap]]，用于创建和查询 QP 硬件队列深度。',
    m={
        'max_send_wr': '发送队列（Send Queue, SQ）允许同时挂起的最大未完成工作请求（[[ibv_send_wr]]）数量。',
        'max_recv_wr': '接收队列（Receive Queue, RQ）允许同时挂起的最大未完成接收请求（[[ibv_recv_wr]]）数量（若 QP 绑定了 SRQ 则本字段可为 0）。',
        'max_send_sge': '单条发送 WR 允许携带的最大分散-聚集段（[[ibv_sge]]）个数。',
        'max_recv_sge': '单条接收 WR 允许携带的最大分散-聚集段（[[ibv_sge]]）个数。',
        'max_inline_data': '允许直接内联（Inline）拷贝进发送 WQE 的最大消息字节数（配合 [[env:NCCL_IB_USE_INLINE]] 与 `IBV_SEND_INLINE` 使用，可大幅降低小消息和远程 FIFO 写入延迟）。',
    },
)
