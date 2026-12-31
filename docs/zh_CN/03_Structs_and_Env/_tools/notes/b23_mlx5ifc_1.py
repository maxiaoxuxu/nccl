# -*- coding: utf-8 -*-
"""第 25 批次（b23_mlx5ifc_1）：C24 第 1/4 批 —— ConnectX 网卡硬件固件 PRM 接口定义（mlx5_ifc.h 第 1~1268 行）

覆盖范围：
  起点 [tid 1229] mlx5_cap_mode (src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h:56)
  终点 [tid 1261] mlx5_ifc_cmd_hca_cap_bits (src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h:837)
  单文件 mlx5_ifc.h 前段，共 33 个类型（0 个 copyOf）、924 个成员键（其中 162 个 reserved_at_* 硬件位域填充由工具自动识别为 auto，本文件完整解释全部 762 个有效成员与非自动保留字段，并编写 CHAPTER_INTRO['C24']）。
"""

CHAPTER_INTRO = {
    'C24': (
        '这一章是全书的**最终附录（第 24 章，共 342 个类型）**，全部来自同一个头文件：`src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h`——即 NVIDIA ConnectX（MLX5）系列网卡的 **PRM（Programmer\'s Reference Manual，程序员参考手册）固件命令接口位域定义**。\n\n'
        '### 初学者必读：为什么每个成员都是 `u8 xxx[0x...]`？\n'
        '第一次打开 `mlx5_ifc.h` 的同学几乎都会懵：“为什么一个 1 比特开关写成 `u8 rc[0x1]`，一个 64 比特保留区写成 `u8 reserved_at_0[0x40]`？这不是浪费 8 倍内存吗？”\n'
        '其实这些 `struct mlx5_ifc_*_bits` **从来不会被真正实例化分配内存**！它们是 Linux `mlx5_core` 驱动发明的经典 C 语言**位偏移量标尺**：\n'
        '- **1 字节代表 1 比特**：数组长度 `[0x1]` 表示该字段在固件命令包里占 **1 bit**，`[0x10]` 表示 **16 bits（2 字节）**，`[0x20]` 表示 **32 bits（4 字节）**，`[0x40]` 表示 **64 bits（8 字节）**；\n'
        '- **编译器自动算位偏移**：`offsetof(struct mlx5_ifc_xxx_bits, fld)` 直接算出字段在固件大端命令信箱里的精确比特偏移，`sizeof(...) / 32`（宏 `MLX5_ST_SZ_DW`）算出实际命令缓冲区的 `uint32_t` 字数；\n'
        '- **跨平台零端序 Bug**：第 23 章的 [[doca_verbs_device_attr]]、[[doca_verbs_cq]]、[[doca_verbs_qp]]、[[doca_verbs_srq]] 在栈上申请 `uint32_t in[MLX5_ST_SZ_DW(...)]` 后，用 `DEVX_SET(typ, buf, fld, val)` 和 `DEVX_GET(typ, buf, fld)` 读写字段，底层宏会自动按这些标尺把整数大端打包/解包到精确的比特位，彻底规避不同编译器 C 位域（bitfield）对齐不一致的坑！\n\n'
        '### 本章与前面章节（C12 / C16 / C21 / C23）的关系\n'
        '- **C12（`net_ib.cc`）与 C21（`ibvcore.h`）**走的是标准 `libibverbs` 抽象层，由内核驱动帮你翻译成固件命令；\n'
        '- **C16（GDAKI）与 C23（DOCA GPUNetIO）**为了把发送队列（SQ）、完成队列（CQ）和门铃记录（DBR）直接放到 **GPU 显存** 里让 GPU 核函数零 CPU 介入直驱网卡，必须绕开标准 `ibv_create_qp/cq`，通过 `mlx5dv_devx_general_cmd` / `mlx5dv_devx_obj_create` **直接把本章定义的固件二进制命令包发给 ConnectX 芯片固件**！\n\n'
        '### 本章 4 个批次阅读地图\n'
        '1. **第 1 批（指令码、流表匹配与 HCA 通用能力总表）**：固件操作码、错误码、原子能力 [[mlx5_ifc_atomic_caps_bits]]、RoCE 能力 [[mlx5_ifc_roce_cap_bits]]、片上内存 [[mlx5_ifc_device_mem_cap_bits]]、流表匹配规格以及核心总表 [[mlx5_ifc_cmd_hca_cap_bits]]（被 C23 [[doca_verbs_device_attr.query_caps]] 直接读取）；\n'
        '2. **第 2 批（能力查询信箱与流表规则项 STE）**：[[mlx5_ifc_query_hca_cap_in_bits]] / [[mlx5_ifc_query_hca_cap_out_bits]] 及各协议硬件匹配项；\n'
        '3. **第 3 批（QP 上下文 QPC 与建连状态机命令）**：[[mlx5_ifc_qpc_bits]]、[[mlx5_ifc_create_qp_in_bits]] 及 `RST2INIT`/`INIT2RTR`/`RTR2RTS` 命令包（支撑 C23 [[doca_verbs_qp]]）；\n'
        '4. **第 4 批（LAG、SRQ/RMP、UMEM、通用对象与 NOP）**：聚合链路、共享接收队列与通用 DevX 命令尾段。\n\n'
        '**建议阅读方式**：本章属于“硬件字典型参考附录”，初学者无需逐条背诵流表或保留位域，建议先看懂 [[mlx5_cap_mode]]、固件操作码表、[[mlx5_ifc_roce_cap_bits]] 与 [[mlx5_ifc_cmd_hca_cap_bits]] 的核心能力分组，遇到 C23 代码里的 `DEVX_SET`/`DEVX_GET` 再按名点击跳转回来查具体位宽和含义即可！'
    ),
}

N = {}

# =====================================================================
# 第一部分：固件命令模式、操作码、返回码与基础硬件常量（tid 1229~1236）
# =====================================================================

N[1229] = dict(
    expect='mlx5_cap_mode',
    zh='HCA 能力查询模式枚举（最大值 vs 当前生效值）',
    brief='向 ConnectX 固件发送 `MLX5_CMD_OP_QUERY_HCA_CAP` 时填入 `op_mod` 低位的模式位：区分查询芯片“硬件支持的最大上限（`GET_MAX`）”还是“当前正在运行生效的配置值（`GET_CUR`）”！',
    what=(
        '在 C23 的 [[doca_verbs_device_attr.query_caps]] 中，DOCA 将 `HCA_CAP_OPMOD_GET_CUR`（`1`）与能力分类号（通用设备能力或 RoCE 能力）按位或后写入 [[mlx5_ifc_query_hca_cap_in_bits]]，从而精准读出网卡当前允许的最大 WQE 尺寸、QP 深度、GID 表大小与 RoCE UDP 源端口区间。'
    ),
    life='与能力类别号组合填入 `QUERY_HCA_CAP` 命令的 `op_mod` 字段。',
    m={
        'HCA_CAP_OPMOD_GET_MAX': '数值 `0`：查询硬件能力最大值（固件/芯片理论上可配置开启的最高上限，供驱动初始化 `SET_HCA_CAP` 协商时参考）。',
        'HCA_CAP_OPMOD_GET_CUR': '数值 `1`：查询当前实际生效的运行能力（DOCA GPUNetIO 在用户态 DevX 中只读查询全部使用此模式）。',
    },
)

N[1230] = dict(
    expect='匿名枚举@mlx5_ifc.h:61',
    zh='ConnectX 固件命令操作码总表（`MLX5_CMD_OP_*`）',
    brief='列出 ConnectX 网卡固件信箱接口的 96 个 16 位十六进制命令编号（`opcode`）：从 `0x100` 查能力、`0x400` 建 CQ、`0x500~0x50e` 建 QP 与推状态机、`0x700` 建 SRQ、`0xa08` 注册 UMEM 到 `0x930~0xb00` 硬件流表操控，是用户态 DevX 与网卡芯片对话的“指令集”！',
    what=(
        '每一条通过 `mlx5dv_devx_obj_create` / `modify` / `query` / `general_cmd` 下发给网卡的二进制命令包，开头的 16 位都是这里的 `MLX5_CMD_OP_*` 操作码。\n'
        '其中与 NCCL GDAKI / C23 最直接相关的指令集中在 **① HCA 能力与资源管理**（`QUERY_HCA_CAP`）、**② CQ/QP/SRQ 队列与状态机**（`CREATE_CQ`、`CREATE_QP`、`RST2INIT/INIT2RTR/RTR2RTS/2ERR/2RST/QUERY_QP`、`CREATE_SRQ/RMP`）以及 **⑥ 通用对象与 UMEM**（`CREATE_UMEM`）。为了方便查阅，下面按功能分成了 6 组。'
    ),
    life='常量操作码枚举，通过 `DEVX_SET(..., opcode, MLX5_CMD_OP_*)` 写入所有 DevX 输入命令包首 16 位。',
    sections={
        'MLX5_CMD_OP_QUERY_HCA_CAP': '① HCA 网卡初始化、能力查询与内存页/MKey/EQ（0x100~0x302）',
        'MLX5_CMD_OP_CREATE_CQ': '② CQ / QP / PSV 队列创建与状态机迁移（0x400~0x601）',
        'MLX5_CMD_OP_CREATE_SRQ': '③ SRQ / DCT / XRQ 与虚拟端口/RoCE/调度器（0x700~0x783）',
        'MLX5_CMD_OP_ALLOC_PD': '④ PD / UAR / 寄存器 / 组播 / L2 表与 LAG（0x800~0x842）',
        'MLX5_CMD_OP_CREATE_TIR': '⑤ 以太网 TIR/TIS/SQ/RQ/RMP 与硬件流表 Steering（0x900~0x941）',
        'MLX5_CMD_OP_CREATE_GENERAL_OBJECT': '⑥ 通用 DevX 对象、UMEM 与流表同步（0xa00~0xb00）',
    },
    m={
        # ① HCA & MKey & EQ
        'MLX5_CMD_OP_QUERY_HCA_CAP': '`0x100`：查询 HCA 网卡能力表（配合 [[mlx5_cap_mode]] 读取 [[mlx5_ifc_cmd_hca_cap_bits]]、[[mlx5_ifc_roce_cap_bits]]、[[mlx5_ifc_atomic_caps_bits]] 等，C23 [[doca_verbs_device_attr.query_caps]] 核心命令）。',
        'MLX5_CMD_OP_INIT_HCA': '`0x102`：初始化 HCA 实例（内核驱动加载时激活固件内部状态）。',
        'MLX5_CMD_OP_TEARDOWN_HCA': '`0x103`：拆除 HCA 实例（驱动卸载或复位时回收全部芯片资源）。',
        'MLX5_CMD_OP_ENABLE_HCA': '`0x104`：使能指定虚拟 HCA（VHCA）功能实例。',
        'MLX5_CMD_OP_QUERY_PAGES': '`0x107`：向固件查询当前需要分配或回收的主机 4KB 内存页数量。',
        'MLX5_CMD_OP_MANAGE_PAGES': '`0x108`：向固件移交（Give）或收回（Take）主机物理内存页以支撑芯片内部页表与上下文缓存。',
        'MLX5_CMD_OP_SET_HCA_CAP': '`0x109`：在 `INIT_HCA` 前下发选定的能力配置（把期望开关写入固件）。',
        'MLX5_CMD_OP_QUERY_ISSI': '`0x10a`：查询固件支持的初始化序列版本（Initial Software Sequence Interface）。',
        'MLX5_CMD_OP_SET_ISSI': '`0x10b`：向固件选定使用的 ISSI 初始化协议版本。',
        'MLX5_CMD_OP_CREATE_MKEY': '`0x200`：创建硬件内存密钥对象（MKey / MR，对应 RDMA `lkey`/`rkey` 与显存 DMA 映射）。',
        'MLX5_CMD_OP_DESTROY_MKEY': '`0x202`：销毁硬件内存密钥对象 MKey。',
        'MLX5_CMD_OP_CREATE_EQ': '`0x301`：创建事件队列（Event Queue，用于接收中断、异步错误与页请求事件）。',
        'MLX5_CMD_OP_DESTROY_EQ': '`0x302`：销毁事件队列 EQ。',
        # ② CQ & QP & PSV
        'MLX5_CMD_OP_CREATE_CQ': '`0x400`：创建硬件完成队列 CQ（C23 [[doca_verbs_cq.create_cq_obj]] 用于把 CQ 缓冲与 DBR 直接建在 GPU 显存中）。',
        'MLX5_CMD_OP_DESTROY_CQ': '`0x401`：销毁硬件完成队列 CQ。',
        'MLX5_CMD_OP_CREATE_QP': '`0x500`：创建硬件队列对 QP（C23 [[doca_verbs_qp.create_qp_obj]] 用于创建 GPU 直驱 RC QP，初始态为 `RST`）。',
        'MLX5_CMD_OP_DESTROY_QP': '`0x501`：销毁硬件队列对 QP。',
        'MLX5_CMD_OP_RST2INIT_QP': '`0x502`：将 QP 从 `RESET` 切入 `INIT` 态（绑定端口、P_Key 与远端权限，对应 [[doca_verbs_qp.rst2init]]）。',
        'MLX5_CMD_OP_INIT2RTR_QP': '`0x503`：将 QP 从 `INIT` 切入 `RTR` 态（绑定对端 QPN、MTU、路由与 MAC，对应 [[doca_verbs_qp.init2rtr]]）。',
        'MLX5_CMD_OP_RTR2RTS_QP': '`0x504`：将 QP 从 `RTR` 切入 `RTS` 就绪发包态（配置 `sq_psn` 与超时重传，对应 [[doca_verbs_qp.rtr2rts]]）。',
        'MLX5_CMD_OP_RTS2RTS_QP': '`0x505`：在 `RTS` 态原地微调参数（如动态改 RoCE DSCP，对应 [[doca_verbs_qp.rts2rts]]）。',
        'MLX5_CMD_OP_QP_2ERR': '`0x507`：强制将 QP 转入 `ERR` 错误态以触发在途 WQE 排空（对应 [[doca_verbs_qp.qp2err]]）。',
        'MLX5_CMD_OP_QP_2RST': '`0x50a`：将 QP 复位回 `RST` 初始态（对应 [[doca_verbs_qp.qp2rst]]）。',
        'MLX5_CMD_OP_QUERY_QP': '`0x50b`：从固件读取 QP 当前实时上下文与状态（用于错误巡检判断是否跌入 `ERR`，对应 [[doca_verbs_qp.query_qp]]）。',
        'MLX5_CMD_OP_INIT2INIT_QP': '`0x50e`：在 `INIT` 态原地更新端口/P_Key/权限（对应 [[doca_verbs_qp.init2init]]）。',
        'MLX5_CMD_OP_CREATE_PSV': '`0x600`：创建保护签名值对象（Protection Signature Value，用于 T10-DIF/CRC 硬件数据完整性校验）。',
        'MLX5_CMD_OP_DESTROY_PSV': '`0x601`：销毁保护签名值对象 PSV。',
        # ③ SRQ / DCT / XRQ / VPort / RoCE
        'MLX5_CMD_OP_CREATE_SRQ': '`0x700`：创建共享接收队列 SRQ（多条 QP 共享同一个接收缓冲池）。',
        'MLX5_CMD_OP_DESTROY_SRQ': '`0x701`：销毁共享接收队列 SRQ。',
        'MLX5_CMD_OP_CREATE_XRC_SRQ': '`0x705`：创建扩展可靠连接共享接收队列（XRC SRQ）。',
        'MLX5_CMD_OP_DESTROY_XRC_SRQ': '`0x706`：销毁 XRC SRQ。',
        'MLX5_CMD_OP_CREATE_DCT': '`0x710`：创建动态连接目标端（Dynamically Connected Target，无状态多对一高速传输目标）。',
        'MLX5_CMD_OP_DESTROY_DCT': '`0x711`：销毁 DCT 对象。',
        'MLX5_CMD_OP_QUERY_DCT': '`0x713`：查询 DCT 当前状态与属性。',
        'MLX5_CMD_OP_CREATE_XRQ': '`0x717`：创建扩展接收队列（XRQ，支持硬件 Tag Matching 标签匹配卸载）。',
        'MLX5_CMD_OP_DESTROY_XRQ': '`0x718`：销毁扩展接收队列 XRQ。',
        'MLX5_CMD_OP_QUERY_ESW_FUNCTIONS': '`0x740`：查询片上 E-Switch 虚拟交换机下挂的 PF/VF 功能拓扑。',
        'MLX5_CMD_OP_QUERY_ESW_VPORT_CONTEXT': '`0x752`：查询 E-Switch 虚拟端口（vPort）配置上下文。',
        'MLX5_CMD_OP_QUERY_NIC_VPORT_CONTEXT': '`0x754`：查询 NIC 侧 vPort 上下文（MAC、MTU、混杂模式、VLAN 列表等）。',
        'MLX5_CMD_OP_MODIFY_NIC_VPORT_CONTEXT': '`0x755`：修改 NIC 侧 vPort 上下文配置。',
        'MLX5_CMD_OP_QUERY_ROCE_ADDRESS': '`0x760`：查询 RoCE GID 地址表条目（获取本端 IP/GID、VLAN 与 RoCE 版本）。',
        'MLX5_CMD_OP_ALLOC_Q_COUNTER': '`0x771`：分配队列硬件统计计数器集（用于统计收发字节、丢包、乱序与 RNR 重传）。',
        'MLX5_CMD_OP_DEALLOC_Q_COUNTER': '`0x772`：释放队列统计计数器集。',
        'MLX5_CMD_OP_CREATE_SCHEDULING_ELEMENT': '`0x782`：创建硬件 QoS 流量调度树节点（用于多队列带宽限速与优先级权重调度）。',
        'MLX5_CMD_OP_DESTROY_SCHEDULING_ELEMENT': '`0x783`：销毁硬件 QoS 调度树节点。',
        # ④ PD / UAR / Reg / MCG / L2 / LAG
        'MLX5_CMD_OP_ALLOC_PD': '`0x800`：分配硬件保护域编号（PDN，隔离不同通信域的内存访问权限）。',
        'MLX5_CMD_OP_DEALLOC_PD': '`0x801`：释放保护域 PDN。',
        'MLX5_CMD_OP_ALLOC_UAR': '`0x802`：分配用户访问区门铃页（UAR，对应 [[doca_verbs_uar]] 底层资源）。',
        'MLX5_CMD_OP_DEALLOC_UAR': '`0x803`：释放 UAR 门铃页。',
        'MLX5_CMD_OP_ACCESS_REG': '`0x805`：读写网卡内部硬件管理寄存器（如端口状态、温度、主机字节序寄存器 `MLX5_REG_HOST_ENDIANNESS`）。',
        'MLX5_CMD_OP_ATTACH_TO_MCG': '`0x806`：将指定 QP 挂载到 InfiniBand 硬件组播组（MCG）。',
        'MLX5_CMD_OP_DETACH_FROM_MCG': '`0x807`：将指定 QP 从硬件组播组解绑。',
        'MLX5_CMD_OP_ALLOC_XRCD': '`0x80e`：分配 XRC 保护域（XRC Domain）。',
        'MLX5_CMD_OP_DEALLOC_XRCD': '`0x80f`：释放 XRC 保护域。',
        'MLX5_CMD_OP_ALLOC_TRANSPORT_DOMAIN': '`0x816`：分配以太网传输域（Transport Domain，供 TIR/TIS 绑定隔离流量）。',
        'MLX5_CMD_OP_DEALLOC_TRANSPORT_DOMAIN': '`0x817`：释放传输域。',
        'MLX5_CMD_OP_ADD_VXLAN_UDP_DPORT': '`0x827`：向网卡注册 VXLAN 隧道目的 UDP 端口号以开启硬件解封装卸载。',
        'MLX5_CMD_OP_DELETE_VXLAN_UDP_DPORT': '`0x828`：注销 VXLAN 目的 UDP 端口。',
        'MLX5_CMD_OP_SET_L2_TABLE_ENTRY': '`0x829`：在网卡二层转发表（L2 Table）写入一条 MAC/VLAN 转发项。',
        'MLX5_CMD_OP_DELETE_L2_TABLE_ENTRY': '`0x82b`：删除二层转发表项。',
        'MLX5_CMD_OP_QUERY_LAG': '`0x842`：查询双口/多口链路聚合（LAG / Bonding）当前端口亲和与状态。',
        # ⑤ TIR/TIS/SQ/RQ/RMP & Flow Steering
        'MLX5_CMD_OP_CREATE_TIR': '`0x900`：创建传输接口接收对象（Transport Interface Receive，将流表命中的包分发给 RQ 或 RSS 表 RQT）。',
        'MLX5_CMD_OP_DESTROY_TIR': '`0x902`：销毁 TIR 对象。',
        'MLX5_CMD_OP_CREATE_SQ': '`0x904`：创建原生以太网发送队列（Raw Eth SQ）。',
        'MLX5_CMD_OP_MODIFY_SQ': '`0x905`：修改原生以太网 SQ 状态或属性。',
        'MLX5_CMD_OP_DESTROY_SQ': '`0x906`：销毁原生以太网 SQ。',
        'MLX5_CMD_OP_CREATE_RQ': '`0x908`：创建原生以太网接收队列（Raw Eth RQ）。',
        'MLX5_CMD_OP_DESTROY_RQ': '`0x90a`：销毁原生以太网 RQ。',
        'MLX5_CMD_OP_CREATE_RMP': '`0x90c`：创建接收内存池（Receive Memory Pool，C23 [[doca_verbs_srq.create_srq_obj]] 用于创建共享接收队列）。',
        'MLX5_CMD_OP_DESTROY_RMP': '`0x90e`：销毁接收内存池 RMP。',
        'MLX5_CMD_OP_CREATE_TIS': '`0x912`：创建传输接口发送对象（Transport Interface Send，把 SQ 绑定到指定发送端口/LAG 通道与优先级）。',
        'MLX5_CMD_OP_MODIFY_TIS': '`0x913`：修改 TIS 属性（如切换 LAG 发送亲和端口）。',
        'MLX5_CMD_OP_DESTROY_TIS': '`0x914`：销毁 TIS 对象。',
        'MLX5_CMD_OP_QUERY_TIS': '`0x915`：查询 TIS 当前配置。',
        'MLX5_CMD_OP_CREATE_RQT': '`0x916`：创建接收队列间接表（Receive Queue Table，供 RSS 哈希把入站包打散到多个 RQ）。',
        'MLX5_CMD_OP_DESTROY_RQT': '`0x918`：销毁 RQT 间接表。',
        'MLX5_CMD_OP_CREATE_FLOW_TABLE': '`0x930`：创建硬件流表（配合 [[mlx5_ifc_create_flow_table_in_bits]]）。',
        'MLX5_CMD_OP_DESTROY_FLOW_TABLE': '`0x931`：销毁硬件流表（配合 [[mlx5_ifc_destroy_flow_table_in_bits]]）。',
        'MLX5_CMD_OP_QUERY_FLOW_TABLE': '`0x932`：查询硬件流表上下文（配合 [[mlx5_ifc_query_flow_table_in_bits]]）。',
        'MLX5_CMD_OP_CREATE_FLOW_GROUP': '`0x933`：在流表中创建一组共享相同匹配掩码的流组（Flow Group）。',
        'MLX5_CMD_OP_DESTROY_FLOW_GROUP': '`0x934`：销毁流组。',
        'MLX5_CMD_OP_SET_FLOW_TABLE_ENTRY': '`0x936`：向流表写入或更新一条硬件流表规则（FTE）。',
        'MLX5_CMD_OP_DELETE_FLOW_TABLE_ENTRY': '`0x938`：删除流表规则 FTE。',
        'MLX5_CMD_OP_CREATE_FLOW_COUNTER': '`0x939`：分配硬件流统计计数器（按匹配规则计数报文与字节数）。',
        'MLX5_CMD_OP_DEALLOC_FLOW_COUNTER': '`0x93a`：释放流统计计数器。',
        'MLX5_CMD_OP_ALLOC_PACKET_REFORMAT_CONTEXT': '`0x93d`：分配硬件报文重封装/解封装动作上下文（如 VXLAN/GRE 封包或拆包）。',
        'MLX5_CMD_OP_DEALLOC_PACKET_REFORMAT_CONTEXT': '`0x93e`：释放报文重封装上下文。',
        'MLX5_CMD_OP_ALLOC_MODIFY_HEADER_CONTEXT': '`0x940`：分配硬件报文头改写动作上下文（NAT、改 MAC/IP/TTL/端口等）。',
        'MLX5_CMD_OP_DEALLOC_MODIFY_HEADER_CONTEXT': '`0x941`：释放报文头改写上下文。',
        # ⑥ General Obj / UMEM / Steering Sync
        'MLX5_CMD_OP_CREATE_GENERAL_OBJECT': '`0xa00`：创建通用可扩展固件对象（新版 ConnectX 特性如 Crypto、Flex Parser、SW ICM 均走此统一通道）。',
        'MLX5_CMD_OP_MODIFY_GENERAL_OBJECT': '`0xa01`：修改通用固件对象。',
        'MLX5_CMD_OP_QUERY_GENERAL_OBJECT': '`0xa02`：查询通用固件对象。',
        'MLX5_CMD_OP_DESTROY_GENERAL_OBJECT': '`0xa03`：销毁通用固件对象。',
        'MLX5_CMD_OP_CREATE_UMEM': '`0xa08`：注册用户内存对象 UMEM（把 GPU 显存或主机内存注册给固件供 CQ/QP/SRQ 使用，对应 [[doca_verbs_umem]]）。',
        'MLX5_CMD_OP_DESTROY_UMEM': '`0xa0a`：注销 UMEM 对象。',
        'MLX5_CMD_OP_SYNC_STEERING': '`0xb00`：同步硬件流表缓存，确保软件写入的 Direct Rules 规则已对网卡转发引擎生效（配合 [[mlx5_ifc_sync_steering_in_bits]]）。',
    },
)

N[1231] = dict(
    expect='匿名枚举@mlx5_ifc.h:160',
    zh='ConnectX 固件命令返回状态码（`MLX5_CMD_STAT_*`）',
    brief='每条固件命令输出包（`*_out_bits`）首字节 `status[0x8]` 的标准返回码：成功为 `0x0`，非零时再配合后续 32 位 `syndrome` 诊断码精确定位失败原因（如参数非法、QP 状态不对、芯片配额用尽）！',
    what=(
        '当 C23 [[doca_verbs_qp.create_qp_obj]] 或改态命令失败并在日志里打印 `DevX error, syndrome=0x...` 时，底层正是驱动检查了这里的状态码非 `MLX5_CMD_STAT_OK` 后上报的错误。'
    ),
    life='固件命令执行完毕后填入所有 `mlx5_ifc_*_out_bits.status` 字段。',
    m={
        'MLX5_CMD_STAT_OK': '`0x0`：命令执行成功。',
        'MLX5_CMD_STAT_INT_ERR': '`0x1`：固件内部错误（通常需结合 `syndrome` 与固件日志排查）。',
        'MLX5_CMD_STAT_BAD_OP_ERR': '`0x2`：不支持或非法的命令操作码 `opcode` / `op_mod`。',
        'MLX5_CMD_STAT_BAD_PARAM_ERR': '`0x3`：输入命令包中的某个参数值非法或互相冲突（最常见于对齐、范围或必填位漏填）。',
        'MLX5_CMD_STAT_BAD_SYS_STATE_ERR': '`0x4`：网卡当前系统状态不允许执行该命令（如 HCA 尚未 `INIT`）。',
        'MLX5_CMD_STAT_BAD_RES_ERR': '`0x5`：引用的对象句柄或资源号（如 `qpn`/`cqn`/`pdn`/`umem_id`）不存在或无效。',
        'MLX5_CMD_STAT_RES_BUSY': '`0x6`：目标资源正被其他对象占用（例如销毁仍绑定着 QP 的 CQ/SRQ/UMEM）。',
        'MLX5_CMD_STAT_LIM_ERR': '`0x8`：请求规格超出硬件支持上限（例如超过 [[mlx5_ifc_cmd_hca_cap_bits]] 声明的最大队列深度）。',
        'MLX5_CMD_STAT_BAD_RES_STATE_ERR': '`0x9`：目标对象当前状态不支持该操作。',
        'MLX5_CMD_STAT_IX_ERR': '`0xa`：表索引越界（如非法 `gid_index` / `pkey_index` / 流表索引）。',
        'MLX5_CMD_STAT_NO_RES_ERR': '`0xf`：芯片对应硬件资源池已耗尽（如 QP/CQ/MKey/ICM 内存不足）。',
        'MLX5_CMD_STAT_BAD_INP_LEN_ERR': '`0x50`：提交的输入命令缓冲区字节长度与固件期望不符。',
        'MLX5_CMD_STAT_BAD_OUTP_LEN_ERR': '`0x51`：提交的输出命令缓冲区字节长度与固件期望不符。',
        'MLX5_CMD_STAT_BAD_QP_STATE_ERR': '`0x10`：QP 状态迁移非法（例如未经过 `INIT`/`RTR` 就直接调 `RTR2RTS`）。',
        'MLX5_CMD_STAT_BAD_PKT_ERR': '`0x30`：报文格式或封装参数非法。',
        'MLX5_CMD_STAT_BAD_SIZE_OUTS_CQES_ERR': '`0x40`：调整 CQ 大小时新容量小于当前尚未消费的 CQE 数量。',
    },
)

N[1232] = dict(
    expect='匿名枚举@mlx5_ifc.h:179',
    zh='固件内存页管理操作码（`MANAGE_PAGES`）',
    brief='用于内核驱动响应网卡固件 `MLX5_CMD_OP_MANAGE_PAGES` 命令的操作类型：表示向固件“分配主机页（Give）”、“收回主机页（Take）”或“无法提供（Cant Give）”。',
    what=(
        'ConnectX 网卡固件会借用一部分主机 RAM 来存放海量 QP/CQ/MTT 上下文缓存（ICM），主机驱动按固件请求通过这 3 个操作码归还或补充 4KB 页。'
    ),
    life='填入 `MANAGE_PAGES` 命令的 `op_mod` 字段（内核驱动内部使用）。',
    m={
        'MLX5_PAGES_CANT_GIVE': '`0`：告知固件主机当前内存紧张，无法满足本次要页请求。',
        'MLX5_PAGES_GIVE': '`1`：向固件移交一批新分配的主机 4KB 物理页。',
        'MLX5_PAGES_TAKE': '`2`：从固件收回一批已不再使用的主机 4KB 物理页。',
    },
)

N[1233] = dict(
    expect='匿名枚举@mlx5_ifc.h:185',
    zh='网卡主机字节序配置寄存器编号',
    brief='供 `MLX5_CMD_OP_ACCESS_REG` 访问的寄存器 ID：`0x7004` 用于告知网卡固件当前宿主机 CPU 是大端还是小端字节序。',
    what='内核驱动初始化网卡时访问此寄存器与硬件同步字节序设置；用户态 DOCA GPUNetIO 不直接修改此寄存器。',
    life='`ACCESS_REG` 命令寄存器编号常量。',
    m={
        'MLX5_REG_HOST_ENDIANNESS': '`0x7004`：主机字节序（Host Endianness）硬件管理寄存器 ID。',
    },
)

N[1234] = dict(
    expect='匿名枚举@mlx5_ifc.h:189',
    zh='网卡物理端口链路协议类型（IB vs 以太网 RoCE）',
    brief='对应 [[mlx5_ifc_cmd_hca_cap_bits.port_type]] 的 2 位枚举值，用来区分当前 ConnectX 端口跑的是原生 **InfiniBand（`0`）** 还是 **以太网 / RoCE（`1`）**！',
    what=(
        '在 C23 的 [[doca_verbs_device_attr.query_caps]] 和 [[doca_verbs_qp.init2rtr]] 中直接用这两个常量判断端口形态：\n'
        '- 若等于 `MLX5_CAP_PORT_TYPE_IB`，直接用 DLID + IB GID 建连；\n'
        '- 若等于 `MLX5_CAP_PORT_TYPE_ETH`，则必须走 RoCEv2 逻辑：解析对端以太网 MAC、随机挑选 `udp_sport` 并支持配置 DSCP！'
    ),
    life='写入 [[doca_verbs_device_attr.m_port_type]] 并贯穿整个 QP 建连与改态逻辑。',
    m={
        'MLX5_CAP_PORT_TYPE_IB': '`0x0`：InfiniBand 链路模式（对应 [[ncclIbDev]] 的 IB 集群部署）。',
        'MLX5_CAP_PORT_TYPE_ETH': '`0x1`：Ethernet 以太网模式（RoCEv2 集群部署，配合 [[env:NCCL_IB_GID_INDEX]] 与 [[env:NCCL_IB_ROCE_VERSION_NUM]]）。',
    },
)

N[1235] = dict(
    expect='mlx5_event',
    zh='ConnectX 固件异步事件类型枚举',
    brief='定义事件队列（EQ）中上报给驱动的两类核心系统事件编号：命令完成事件（`CMD`）与固件页请求事件（`PAGE_REQUEST`）。',
    what='内核驱动通过 EQ 中断接收固件异步通知时据此分派处理；用户态 DevX 通过内核 uverbs 代理接收命令完成。',
    life='硬件写入 EQE（Event Queue Entry）的 `event_type` 字段。',
    m={
        'MLX5_EVENT_TYPE_CMD': '`0x0a`：固件管理命令执行完毕通知事件。',
        'MLX5_EVENT_TYPE_PAGE_REQUEST': '`0xb`：固件请求主机分配或回收 ICM 内存页的事件。',
    },
)

N[1236] = dict(
    expect='匿名枚举@mlx5_ifc.h:199',
    zh='事件队列（EQ）门铃页内偏移量',
    brief='标识 EQ 消费者索引更新门铃寄存器在 UAR 门铃页中的字节偏移（`0x40`），驱动消费完 EQE 后向此偏移写入新索引以重新布防中断。',
    what='ConnectX UAR 门铃页内不同偏移对应不同队列的硬件门铃（如 EQ 门铃在 `0x40`，CQ 门铃在 `0x20`，BlueFlame 在 `0x800`）。',
    life='内核驱动操作 EQ 门铃时的固定硬件偏移常量。',
    m={
        'MLX5_EQ_DOORBEL_OFFSET': '`0x40`：EQ 门铃寄存器相对于 UAR 页基址的字节偏移（64 字节）。',
    },
)

# =====================================================================
# 第二部分：原子能力、RoCE 能力与片上内存能力位域（tid 1237, 1238, 1248）
# =====================================================================

N[1237] = dict(
    expect='mlx5_ifc_atomic_caps_bits',
    zh='ConnectX 原子操作硬件能力位域表（`MLX5_CAP_ATOMIC`）',
    brief='通过 `QUERY_HCA_CAP`（原子能力类别）读出的硬件原子操作能力清单：描述网卡对网络侧 RDMA 远程原子（Fetch-and-Add / Compare-and-Swap）及 PCIe 总线原子的字节序模式、支持操作集与最大位宽（如 8B/16B/32B）！',
    what=(
        '在 C16 GDAKI（[[gdaki_context]]）中，GPU 核函数跨机累加对端 Signal 信号计数器直接依赖 ConnectX 的 64 位（8 字节）远程原子操作（`ATOMIC_FA`）。\n'
        '本结构不仅区分 RC QP 与 DC 传输各自的原子尺寸位图，还给出 PCIe 根复合体/显存总线上的原子支持情况，并规定 8 字节原子请求的大端/主机序转换行为。'
    ),
    life='作为 [[mlx5_ifc_query_hca_cap_out_bits]] 能力联合体的原子分支，由 `DEVX_GET` 按位偏移读取。',
    m={
        'atomic_req_8B_endianness_mode': '2 位字段：当前生效的 8 字节原子请求字节序模式（`0`=大端网络序，`1`=小端/主机原生序，用于避免跨端序做额外字节翻转）。',
        'supported_atomic_req_8B_endianness_mode_1': '1 位能力开关：硬件是否支持将 8 字节原子请求切换为模式 `1`（主机字节序模式）。',
        'atomic_operations': '16 位位图：声明芯片支持的远程原子操作种类（如 Compare-and-Swap、Fetch-and-Add、Masked CAS、Masked FAA 等）。',
        'atomic_size_qp': '16 位位图：普通 QP（RC/XRC）支持的原子操作数宽度位图（第 n 位为 1 表示支持 `2 的 n 次方` 字节，例如 bit 3 代表标准 8 字节原子）。',
        'atomic_size_dc': '16 位位图：动态连接（DC）传输支持的原子操作数宽度位图。',
        'fetch_add_pci_atomic': '16 位位图：网卡通过 PCIe 总线发起 PCIe Fetch-and-Add 原子事务时支持的数据宽度位图（用于直接原子更新主机内存/GPU 显存）。',
        'swap_pci_atomic': '16 位位图：网卡通过 PCIe 总线发起 PCIe Unconditional Swap 原子事务支持的数据宽度位图。',
        'compare_swap_pci_atomic': '16 位位图：网卡通过 PCIe 总线发起 PCIe Compare-and-Swap 原子事务支持的数据宽度位图。',
    },
)

N[1238] = dict(
    expect='mlx5_ifc_roce_cap_bits',
    zh='ConnectX RoCE 协议硬件能力位域表（`MLX5_CAP_ROCE`）',
    brief='C23 [[doca_verbs_device_attr.query_caps]] 直接查询的关键硬件表！包含 RoCE 版本支持（v1/v2）、L3 IPv4/IPv6 支持、目的 UDP 端口（4791）、源 UDP 端口随机范围（`r_roce_min/max_src_udp_port`）以及 RoCE GID 地址表总容量（`roce_address_table_size`）！',
    what=(
        '当 NCCL 运行在以太网 RoCEv2 集群（`port_type == MLX5_CAP_PORT_TYPE_ETH`）时，[[doca_verbs_device_attr.query_caps]] 会发一条 `QUERY_HCA_CAP(ROCE)` 命令，直接用 `DEVX_GET` 读出本结构的三个核心字段：\n'
        '1. `roce_address_table_size` → 存入 [[doca_verbs_device_attr.m_gid_table_size]]，校验 [[env:NCCL_IB_GID_INDEX]] 是否越界；\n'
        '2. `r_roce_min_src_udp_port` / `r_roce_max_src_udp_port` → 存入 `m_min_udp_sport` / `m_max_udp_sport`，供 [[doca_verbs_qp.init2rtr]] 为每条 QP 随机挑选 UDP 源端口，让多条流在以太网交换机 ECMP 哈希中均匀分散！'
    ),
    life='作为 [[mlx5_ifc_query_hca_cap_out_bits]] 能力联合体的 `roce_caps` 分支，在 `doca_verbs_device_attr.cpp` 中直接读取。',
    m={
        'sw_r_roce_src_udp_port': '1 位开关：硬件是否允许软件在 QPC 中手动指定 RoCEv2 报文的源 UDP 端口号（用于 ECMP 路径选择与流打散）。',
        'fl_rc_qp_when_roce_disabled': '1 位开关：RoCE 功能禁用时是否支持 RC QP 的强制本地环回（Force Loopback）。',
        'fl_rc_qp_when_roce_enabled': '1 位开关：RoCE 功能启用时是否支持 RC QP 的强制本地环回。',
        'qp_ts_format': '2 位编码：RoCE QP 硬件时间戳格式（自由运行计数器 vs 实时 PTP 时钟格式）。',
        'l3_type': '4 位位图：支持的网络三层协议类型（位 0=IPv4、位 1=IPv6）。',
        'roce_version': '8 位位图：支持的 RoCE 协议版本集合（如 RoCEv1、RoCEv1.5、RoCEv2，对应 [[env:NCCL_IB_ROCE_VERSION_NUM]]）。',
        'r_roce_dest_udp_port': '16 位端口号：RoCEv2 标准 UDP 目的端口号（IANA 固定为 `4791`）。',
        'r_roce_max_src_udp_port': '16 位端口号：硬件允许软件为 RoCEv2 报文设置的最大 UDP 源端口号（被 C23 [[doca_verbs_device_attr.m_max_udp_sport]] 直接读取）。',
        'r_roce_min_src_udp_port': '16 位端口号：硬件允许软件为 RoCEv2 报文设置的最小 UDP 源端口号（被 C23 [[doca_verbs_device_attr.m_min_udp_sport]] 直接读取）。',
        'roce_address_table_size': '16 位容量：以太网 RoCE GID 地址表的总表项数（被 C23 [[doca_verbs_device_attr.m_gid_table_size]] 直接读取）。',
    },
)

N[1248] = dict(
    expect='mlx5_ifc_device_mem_cap_bits',
    zh='网卡片上内存（MEMIC）与软件流表 ICM 能力位域表',
    brief='描述 ConnectX 网卡芯片内部高速 SRAM（Device Memory / MEMIC）的可用容量、PCIe BAR 起始地址与最小分配对齐粒度，以及软件直控流表（SW Steering）可用的片上 ICM 空间范围。',
    what=(
        'ConnectX-5 及以上网卡芯片内部自带一小块极低延迟 SRAM（称为 MEMIC，Memory-In-Chip），可被映射到 PCIe BAR 给用户态存放热数据或小队列；同时现代硬件流表（SW Steering）也借用片上/固件 ICM 存放流规则（STE）与改包头动作表。本结构就是向驱动汇报这两块特殊地址空间的尺寸和起点。'
    ),
    life='作为 `QUERY_HCA_CAP`（Device Memory 能力类别）的输出位域标尺。',
    m={
        'memic': '1 位总开关：网卡芯片是否具备可供用户态分配使用的片上内存（MEMIC / `ibv_alloc_dm`）。',
        'log_min_memic_alloc_size': '5 位指数：单次分配 MEMIC 的最小粒度（`2 的 N 次方` 字节）。',
        'log_max_memic_addr_alignment': '8 位指数：MEMIC 分配时可支持的最大地址对齐要求（`2 的 N 次方` 字节）。',
        'memic_bar_start_addr': '64 位偏移地址：MEMIC 区域在网卡 PCIe BAR 空间中的起始偏移。',
        'memic_bar_size': '32 位字节数：PCIe BAR 窗口映射出的 MEMIC 总大小。',
        'max_memic_size': '32 位字节数：芯片允许分配的 MEMIC 物理容量上限。',
        'steering_sw_icm_start_address': '64 位起始地址：软件直控流表（Direct Rules / SW Steering）规则存储区（ICM）的硬件起始地址。',
        'log_header_modify_sw_icm_size': '8 位指数：报文头修改动作表（Header Modify）软件 ICM 区的总大小（`2 的 N 次方` 字节）。',
        'log_sw_icm_alloc_granularity': '6 位指数：向固件申请 SW ICM 内存块的最小分配粒度（`2 的 N 次方` 字节）。',
        'log_steering_sw_icm_size': '8 位指数：软件流表规则存储区（Steering SW ICM）的总容量（`2 的 N 次方` 字节）。',
        'header_modify_sw_icm_start_address': '64 位起始地址：报文头修改动作软件 ICM 区的硬件起始地址。',
    },
)

# =====================================================================
# 第三部分：硬件流表（Flow Table）上下文与创建/销毁/查询/同步命令（tid 1239~1247）
# =====================================================================

N[1239] = dict(
    expect='匿名枚举@mlx5_ifc.h:259',
    zh='多路径流表最大层级常量',
    brief='定义多路径转发流表（Multi-Path Flow Table）允许的最大级联深度上限（64 级）。',
    what='ConnectX 网卡硬件流表支持按 `level` 逐级串联查表，本常量给出多路径场景下的层级上限。',
    life='流表配置常量。',
    m={
        'MLX5_MULTI_PATH_FT_MAX_LEVEL': '数值 `64`：多路径硬件流表的最大层级数。',
    },
)

N[1240] = dict(
    expect='mlx5_ifc_flow_table_context_bits',
    zh='硬件流表上下文位域结构（Flow Table Context）',
    brief='定义一张 ConnectX 硬件流表（Flow Table）的全部运行属性：表层级 `level`、容量 `log_size`、未命中时的跳转动作（`table_miss_action` / `table_miss_id`）、是否启用报文改写/解封装，以及软件直控模式（`sw_owner`）的 ICM 根节点地址！',
    what=(
        'ConnectX 网卡内置了一套类似硬件交换机 ACL/OpenFlow 流水线的流表引擎（Flow Steering），可将入站/出站报文按 L2~L4 或 RoCE BTH 字段精确导向指定 QP/TIR/丢弃/修改包头。\n'
        '本结构内嵌在 [[mlx5_ifc_create_flow_table_in_bits]] 和 [[mlx5_ifc_query_flow_table_out_bits]] 中，完整描述一张流表在流水线里的位置和行为。'
    ),
    life='作为创建/查询流表固件命令的内嵌上下文子结构。',
    m={
        'reformat_en': '1 位开关：允许本流表规则执行报文重封装（Packet Reformat，如加/脱隧道头）。',
        'decap_en': '1 位开关：允许本流表规则执行隧道解封装（Decapsulation）。',
        'sw_owner': '1 位开关：该流表是否由软件直接接管维护 ICM 规则树（Direct Rules / SW Steering 模式，大幅提升规则插入速率）。',
        'termination_table': '1 位开关：标记本表是否为终结表（命中后不再继续向后级流表传递）。',
        'table_miss_action': '4 位动作码：当报文在本表未命中任何规则时的默认动作（如 `0`=交给默认下一级、`1`=跳往 `table_miss_id` 指定表）。',
        'level': '8 位层级号：本流表在流水线中的先后顺序编号（报文只能从低 `level` 跳向高 `level`，防止查表死循环）。',
        'log_size': '8 位指数：本流表哈希桶/规则槽位数量的对数（表容量为 `2 的 log_size 次方`）。',
        'table_miss_id': '24 位表 ID：当 `table_miss_action` 指定跳转时，未命中报文要进入的下一张流表编号。',
        'lag_master_next_table_id': '24 位表 ID：在双口 LAG 聚合模式下，主端口未命中时跳转的目标流表编号。',
        'sw_owner_icm_root_1': '64 位硬件地址：`sw_owner` 软件直控模式下接收/发送第二方向（如 RX/TX 或锚点 1）的 ICM 根节点物理地址。',
        'sw_owner_icm_root_0': '64 位硬件地址：`sw_owner` 软件直控模式下主方向（锚点 0）的 ICM 根节点物理地址。',
    },
)

N[1241] = dict(
    expect='mlx5_ifc_create_flow_table_in_bits',
    zh='创建硬件流表命令输入包（`CREATE_FLOW_TABLE_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_FLOW_TABLE`（`0x930`）时的输入信箱格式：指定目标虚拟端口、流表类型（NIC RX/TX 或 FDB 转发库）以及内嵌的 [[mlx5_ifc_flow_table_context_bits]] 上下文。',
    what='驱动或用户态 Direct Rules 引擎构建流表流水线时，通过本结构向固件申请一张新流表，固件成功创建后通过 [[mlx5_ifc_create_flow_table_out_bits]] 返回 `table_id`。',
    life='作为 `CREATE_FLOW_TABLE` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位固件命令操作码，固定填 `MLX5_CMD_OP_CREATE_FLOW_TABLE`（`0x930`）。',
        'uid': '16 位用户对象隔离 ID（DevX 安全隔离域标识，普通场景填 `0`）。',
        'op_mod': '16 位操作子模式（保留扩展，通常填 `0`）。',
        'other_vport': '1 位开关：为 `1` 时表示替 `vport_number` 指定的其他虚拟端口建表；为 `0` 表示当前自身端口。',
        'vport_number': '16 位目标虚拟端口编号（仅当 `other_vport=1` 时有效）。',
        'table_type': '8 位流表所属域类型（如 NIC RX 接收域、NIC TX 发送域、E-Switch FDB 交换域、RDMA RX/TX 域）。',
        'flow_table_context': '内嵌的 [[mlx5_ifc_flow_table_context_bits]]，携带新流表的层级、容量、未命中动作与 SW ICM 根地址。',
    },
)

N[1242] = dict(
    expect='mlx5_ifc_create_flow_table_out_bits',
    zh='创建硬件流表命令输出包（`CREATE_FLOW_TABLE_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_FLOW_TABLE` 执行完毕后固件回写的响应包：返回状态码 `status`、诊断码 `syndrome`、新分配的 24 位流表编号 `table_id`，以及拆成三段存放的 64 位硬件 ICM 地址！',
    what='为对齐 32 位边界，固件把 64 位 `icm_address` 拆成了高 24 位（`63_40`）、中 8 位（`39_32`）和低 32 位（`31_0`）三个字段返回，软件拼接后即可得到该流表的硬件元数据地址。',
    life='作为 `CREATE_FLOW_TABLE` 固件命令的输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 表示 `MLX5_CMD_STAT_OK`）。',
        'icm_address_63_40': '24 位片段：新流表硬件 ICM 地址的第 63~40 比特（最高 24 位）。',
        'syndrome': '32 位固件错误诊断码（当 `status != 0` 时用于定位具体出错原因）。',
        'icm_address_39_32': '8 位片段：新流表硬件 ICM 地址的第 39~32 比特（中间 8 位）。',
        'table_id': '24 位编号：固件为该新流表分配的唯一硬件 ID（后续添加规则、查询或销毁均凭此 ID）。',
        'icm_address_31_0': '32 位片段：新流表硬件 ICM 地址的第 31~0 比特（低 32 位）。',
    },
)

N[1243] = dict(
    expect='mlx5_ifc_destroy_flow_table_in_bits',
    zh='销毁硬件流表命令输入包（`DESTROY_FLOW_TABLE_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_FLOW_TABLE`（`0x931`）的输入包，按 `table_type` 与 `table_id` 精确定位并回收已创建的硬件流表。',
    what='销毁流表前必须先清空其中的流组与流表规则，否则固件会返回 `MLX5_CMD_STAT_RES_BUSY`。',
    life='作为 `DESTROY_FLOW_TABLE` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_FLOW_TABLE`（`0x931`）。',
        'other_vport': '1 位开关：是否为其他虚拟端口执行销毁。',
        'vport_number': '16 位目标虚拟端口号（`other_vport=1` 时有效）。',
        'table_type': '8 位目标流表所属域类型（须与创建时一致）。',
        'table_id': '24 位要销毁的硬件流表 ID（来自 [[mlx5_ifc_create_flow_table_out_bits.table_id]]）。',
    },
)

N[1244] = dict(
    expect='mlx5_ifc_query_flow_table_in_bits',
    zh='查询硬件流表命令输入包（`QUERY_FLOW_TABLE_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_FLOW_TABLE`（`0x932`）的输入包，按 `table_type` 和 `table_id` 读取现有流表的实时硬件上下文。',
    what='配合输出包 [[mlx5_ifc_query_flow_table_out_bits]] 回读流表层级、容量与未命中跳转目标。',
    life='作为 `QUERY_FLOW_TABLE` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_FLOW_TABLE`（`0x932`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'table_type': '8 位要查询的流表所属域类型。',
        'table_id': '24 位要查询的硬件流表 ID。',
    },
)

N[1245] = dict(
    expect='mlx5_ifc_query_flow_table_out_bits',
    zh='查询硬件流表命令输出包（`QUERY_FLOW_TABLE_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_FLOW_TABLE` 的响应输出包：返回执行状态与该流表完整的 [[mlx5_ifc_flow_table_context_bits]] 上下文。',
    what='供软件核对流表在芯片中的当前配置状态。',
    life='作为 `QUERY_FLOW_TABLE` 固件命令的输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'flow_table_context': '内嵌的 [[mlx5_ifc_flow_table_context_bits]]，承载固件读回的流表全部运行配置。',
    },
)

N[1246] = dict(
    expect='mlx5_ifc_sync_steering_in_bits',
    zh='同步硬件流表引擎命令输入包（`SYNC_STEERING_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_SYNC_STEERING`（`0xb00`）的输入包：强制刷新网卡硬件流表查找缓存，确保软件直写 ICM 的 Direct Rules 规则立即对线上报文生效！',
    what='在 SW Steering 模式下，软件绕开固件直接把匹配规则写进 ICM 内存，硬件侧可能还缓存着旧查表结果；下发一条 `SYNC_STEERING` 就像给网卡转发管线加了一道内存屏障。',
    life='作为 `SYNC_STEERING` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_SYNC_STEERING`（`0xb00`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
    },
)

N[1247] = dict(
    expect='mlx5_ifc_sync_steering_out_bits',
    zh='同步硬件流表引擎命令输出包（`SYNC_STEERING_OUT`）',
    brief='`MLX5_CMD_OP_SYNC_STEERING` 执行结束后的应答包，仅返回状态码与诊断码，返回成功即保证此前所有流表改动已刷入硬件。',
    what='同步阻塞等待固件完成流表硬件缓存失效与刷新。',
    life='作为 `SYNC_STEERING` 固件命令的输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

# =====================================================================
# 第四部分：硬件数据包匹配字段、能力位图与流表属性（tid 1249~1260）
# =====================================================================

N[1249] = dict(
    expect='mlx5_ifc_flow_table_fields_supported_bits',
    zh='硬件流表支持匹配的网络报文头字段位图（87 项开关）',
    brief='内嵌在 [[mlx5_ifc_flow_table_prop_layout_bits]] 中的 128 位能力位图：每一个 1-bit 开关对应一个网络协议字段，告诉软件“这块网卡的硬件流表能否按外层/内层 MAC、VLAN、IP、TCP/UDP、VXLAN/GRE/Geneve、MPLS、IPsec ESP 或 RoCE `bth_dst_qp` 进行匹配或掩码过滤”！',
    what=(
        '该结构在 [[mlx5_ifc_flow_table_prop_layout_bits]] 中会被实例化两次：\n'
        '- `ft_field_support`：表示硬件是否支持对该字段做精确匹配；\n'
        '- `ft_field_bitmask_support`：表示硬件是否支持对该字段做任意掩码（前缀/局部比特）匹配。\n'
        '其中与 RDMA/RoCE 最密切相关的是 `bth_dst_qp`（按 InfiniBand/RoCE 报文 BTH 头的目标 QP 号分流）与 `source_sqn`（按发包队列号分流）。下面按外层头、内层头、MPLS 与扩展字段分成 3 组。'
    ),
    life='内嵌于 [[mlx5_ifc_flow_table_prop_layout_bits]]，由 `QUERY_HCA_CAP`（Flow Table 能力）只读返回。',
    sections={
        'outer_dmac': '① 外层（Outer）L2/L3/L4 与隧道协议匹配支持（32 项）',
        'inner_dmac': '② 内层（Inner，隧道解封后）L2/L3/L4 与元数据寄存器支持（25 项）',
        'outer_first_mpls_over_udp_ttl': '③ MPLS、IPsec ESP、RoCE BTH 目标 QP 与 SVLAN/SQN 支持（27 项）',
    },
    m={
        # ① Outer
        'outer_dmac': '1 位开关：支持匹配外层目的 MAC 地址。',
        'outer_smac': '1 位开关：支持匹配外层源 MAC 地址。',
        'outer_ether_type': '1 位开关：支持匹配外层以太网类型（EtherType，如 IPv4 `0x0800` / IPv6 `0x86DD` / RoCEv1 `0x8915`）。',
        'outer_ip_version': '1 位开关：支持匹配外层 IP 版本号（IPv4 或 IPv6）。',
        'outer_first_prio': '1 位开关：支持匹配外层第一层 VLAN 标签的 3 位优先级（PCP）。',
        'outer_first_cfi': '1 位开关：支持匹配外层第一层 VLAN 标签的 CFI/DEI 丢弃资格位。',
        'outer_first_vid': '1 位开关：支持匹配外层第一层 VLAN ID（12 位）。',
        'outer_ipv4_ttl': '1 位开关：支持匹配外层 IPv4 生存时间（TTL）。',
        'outer_second_prio': '1 位开关：支持匹配外层第二层（QinQ）VLAN 优先级。',
        'outer_second_cfi': '1 位开关：支持匹配外层第二层 VLAN CFI/DEI 位。',
        'outer_second_vid': '1 位开关：支持匹配外层第二层 VLAN ID。',
        'outer_ipv6_flow_label': '1 位开关：支持匹配外层 IPv6 20 位流标签（Flow Label）。',
        'outer_sip': '1 位开关：支持匹配外层源 IP 地址（IPv4/IPv6）。',
        'outer_dip': '1 位开关：支持匹配外层目的 IP 地址（IPv4/IPv6）。',
        'outer_frag': '1 位开关：支持匹配外层 IP 分片标志。',
        'outer_ip_protocol': '1 位开关：支持匹配外层 IP 协议号 / Next Header（如 TCP=6、UDP=17）。',
        'outer_ip_ecn': '1 位开关：支持匹配外层 IP ECN（显式拥塞通知）2 位标志（RoCEv2 DCQCN 拥塞控制关键字段）。',
        'outer_ip_dscp': '1 位开关：支持匹配外层 IP DSCP（6 位差分服务优先级，RoCEv2 PFC 无损队列关键字段）。',
        'outer_udp_sport': '1 位开关：支持匹配外层 UDP 源端口。',
        'outer_udp_dport': '1 位开关：支持匹配外层 UDP 目的端口（例如 RoCEv2 的 `4791`）。',
        'outer_tcp_sport': '1 位开关：支持匹配外层 TCP 源端口。',
        'outer_tcp_dport': '1 位开关：支持匹配外层 TCP 目的端口。',
        'outer_tcp_flags': '1 位开关：支持匹配外层 TCP 控制标志位（SYN/ACK/FIN/RST 等）。',
        'outer_gre_protocol': '1 位开关：支持匹配外层 GRE 隧道协议类型字段。',
        'outer_gre_key': '1 位开关：支持匹配外层 GRE 隧道 32 位 Key。',
        'outer_vxlan_vni': '1 位开关：支持匹配外层 VXLAN 24 位虚拟网络标识（VNI）。',
        'outer_geneve_vni': '1 位开关：支持匹配外层 Geneve 24 位隧道 VNI。',
        'outer_geneve_oam': '1 位开关：支持匹配外层 Geneve OAM 控制报文标志。',
        'outer_geneve_protocol_type': '1 位开关：支持匹配外层 Geneve 封装协议类型。',
        'outer_geneve_opt_len': '1 位开关：支持匹配外层 Geneve 可变选项长度。',
        'source_vhca_port': '1 位开关：支持匹配报文来源的物理/虚拟 HCA 端口号。',
        'source_eswitch_port': '1 位开关：支持匹配报文来源的 E-Switch 虚拟交换机端口（vPort）。',
        # ② Inner
        'inner_dmac': '1 位开关：支持匹配隧道内层目的 MAC 地址。',
        'inner_smac': '1 位开关：支持匹配隧道内层源 MAC 地址。',
        'inner_ether_type': '1 位开关：支持匹配内层 EtherType。',
        'inner_ip_version': '1 位开关：支持匹配内层 IP 版本号。',
        'inner_first_prio': '1 位开关：支持匹配内层第一层 VLAN 优先级。',
        'inner_first_cfi': '1 位开关：支持匹配内层第一层 VLAN CFI 位。',
        'inner_first_vid': '1 位开关：支持匹配内层第一层 VLAN ID。',
        'inner_ipv4_ttl': '1 位开关：支持匹配内层 IPv4 TTL。',
        'inner_second_prio': '1 位开关：支持匹配内层第二层 VLAN 优先级。',
        'inner_second_cfi': '1 位开关：支持匹配内层第二层 VLAN CFI 位。',
        'inner_second_vid': '1 位开关：支持匹配内层第二层 VLAN ID。',
        'inner_ipv6_flow_label': '1 位开关：支持匹配内层 IPv6 流标签。',
        'inner_sip': '1 位开关：支持匹配内层源 IP 地址。',
        'inner_dip': '1 位开关：支持匹配内层目的 IP 地址。',
        'inner_frag': '1 位开关：支持匹配内层 IP 分片标志。',
        'inner_ip_protocol': '1 位开关：支持匹配内层 IP 协议号。',
        'inner_ip_ecn': '1 位开关：支持匹配内层 IP ECN 位。',
        'inner_ip_dscp': '1 位开关：支持匹配内层 IP DSCP 优先级。',
        'inner_udp_sport': '1 位开关：支持匹配内层 UDP 源端口。',
        'inner_udp_dport': '1 位开关：支持匹配内层 UDP 目的端口。',
        'inner_tcp_sport': '1 位开关：支持匹配内层 TCP 源端口。',
        'inner_tcp_dport': '1 位开关：支持匹配内层 TCP 目的端口。',
        'inner_tcp_flags': '1 位开关：支持匹配内层 TCP 控制标志位。',
        'metadata_reg_b': '1 位开关：支持匹配网卡流表流水线内部通用元数据寄存器 `reg_b`（跨表传标签）。',
        'metadata_reg_a': '1 位开关：支持匹配网卡流表流水线内部通用元数据寄存器 `reg_a`。',
        # ③ MPLS / ESP / BTH / SVLAN
        'outer_first_mpls_over_udp_ttl': '1 位开关：支持匹配 MPLS-over-UDP 外层首个 MPLS 标签的 TTL。',
        'outer_first_mpls_over_udp_s_bos': '1 位开关：支持匹配 MPLS-over-UDP 外层首个 MPLS 标签的栈底位（Bottom of Stack）。',
        'outer_first_mpls_over_udp_exp': '1 位开关：支持匹配 MPLS-over-UDP 外层首个 MPLS 标签的 3 位 EXP/TC 服务等级。',
        'outer_first_mpls_over_udp_label': '1 位开关：支持匹配 MPLS-over-UDP 外层首个 20 位 MPLS 标签值。',
        'outer_first_mpls_over_gre_ttl': '1 位开关：支持匹配 MPLS-over-GRE 外层首个 MPLS 标签的 TTL。',
        'outer_first_mpls_over_gre_s_bos': '1 位开关：支持匹配 MPLS-over-GRE 外层首个 MPLS 栈底位。',
        'outer_first_mpls_over_gre_exp': '1 位开关：支持匹配 MPLS-over-GRE 外层首个 MPLS EXP 位。',
        'outer_first_mpls_over_gre_label': '1 位开关：支持匹配 MPLS-over-GRE 外层首个 20 位 MPLS 标签值。',
        'inner_first_mpls_ttl': '1 位开关：支持匹配内层首个 MPLS 标签的 TTL。',
        'inner_first_mpls_s_bos': '1 位开关：支持匹配内层首个 MPLS 栈底位。',
        'inner_first_mpls_exp': '1 位开关：支持匹配内层首个 MPLS EXP 位。',
        'inner_first_mpls_label': '1 位开关：支持匹配内层首个 20 位 MPLS 标签值。',
        'outer_first_mpls_ttl': '1 位开关：支持匹配外层首个 MPLS 标签的 TTL。',
        'outer_first_mpls_s_bos': '1 位开关：支持匹配外层首个 MPLS 栈底位。',
        'outer_first_mpls_exp': '1 位开关：支持匹配外层首个 MPLS EXP 位。',
        'outer_first_mpls_label': '1 位开关：支持匹配外层首个 20 位 MPLS 标签值。',
        'outer_emd_tag': '1 位开关：支持匹配外层 EMD（Ethernet Metadata）扩展标签。',
        'inner_esp_spi': '1 位开关：支持匹配内层 IPsec ESP 安全参数索引（SPI）。',
        'outer_esp_spi': '1 位开关：支持匹配外层 IPsec ESP 安全参数索引（SPI）。',
        'inner_ipv6_hop_limit': '1 位开关：支持匹配内层 IPv6 跳数限制（Hop Limit）。',
        'outer_ipv6_hop_limit': '1 位开关：支持匹配外层 IPv6 跳数限制。',
        'bth_dst_qp': '1 位开关：支持匹配 InfiniBand / RoCE 传输头（BTH）中的 24 位目标队列对号（`dest_qp`），可用于对特定 RDMA 流做硬件导流或隔离！',
        'inner_first_svlan': '1 位开关：支持匹配内层第一层 S-VLAN（802.1ad 运营商标签）。',
        'inner_second_svlan': '1 位开关：支持匹配内层第二层 S-VLAN。',
        'outer_first_svlan': '1 位开关：支持匹配外层第一层 S-VLAN。',
        'outer_second_svlan': '1 位开关：支持匹配外层第二层 S-VLAN。',
        'source_sqn': '1 位开关：支持匹配报文来源的发送队列编号（Source SQN）。',
    },
)

N[1250] = dict(
    expect='mlx5_ifc_dr_match_spec_bits',
    zh='Direct Rules 核心五元组与 L2/L3/L4 匹配规格（Outer/Inner 共用）',
    brief='构成 [[mlx5_ifc_dr_match_param_bits]] 的 `outer`（外层）和 `inner`（内层）匹配块：精确打包源/目的 MAC、EtherType、首层 VLAN、IP 版本/协议/DSCP/ECN/TTL、TCP/UDP 端口与 128 位源/目的 IP 地址！',
    what=(
        '当在硬件流表里写一条规则时，既可以用本结构装填“希望匹配的期望值（match_value）”，也可以用完全相同的布局装填“哪些比特参与比较（match_mask）”。\n'
        '注意 48 位 MAC 地址被拆成高 32 位（`47_16`）与低 16 位（`15_0`），128 位 IPv6/IPv4 地址被拆成 4 段 32 位字段（IPv4 填在最低段 `*_31_0`）。'
    ),
    life='作为 [[mlx5_ifc_dr_match_param_bits.outer]] 与 `inner` 内嵌在流表规则匹配参数中。',
    sections={
        'smac_47_16': '① L2 以太网 MAC、EtherType 与首层 VLAN 字段',
        'ip_protocol': '② L3/L4 协议头、校验和状态与 TCP/UDP 端口',
        'src_ip_127_96': '③ 128 位源/目的 IP 地址分段（兼容 IPv6 与 IPv4）',
    },
    m={
        # ① L2
        'smac_47_16': '32 位字段：源 MAC 地址的高 32 比特（bit 47..16）。',
        'smac_15_0': '16 位字段：源 MAC 地址的低 16 比特（bit 15..0）。',
        'ethertype': '16 位字段：以太网帧类型（EtherType）。',
        'dmac_47_16': '32 位字段：目的 MAC 地址的高 32 比特（bit 47..16）。',
        'dmac_15_0': '16 位字段：目的 MAC 地址的低 16 比特（bit 15..0）。',
        'first_prio': '3 位字段：第一层 VLAN 的优先级（PCP，0~7）。',
        'first_cfi': '1 位字段：第一层 VLAN 的 CFI/DEI 标志位。',
        'first_vid': '12 位字段：第一层 VLAN ID（0~4095）。',
        # ② L3/L4
        'ip_protocol': '8 位字段：IPv4 Protocol 或 IPv6 Next Header 协议号（TCP=6, UDP=17）。',
        'ip_dscp': '6 位字段：IP 差分服务代码点（DSCP），决定 RoCEv2 无损优先级队列映射。',
        'ip_ecn': '2 位字段：IP 显式拥塞通知（ECN）标记位。',
        'cvlan_tag': '1 位标志：报文是否携带 C-VLAN（802.1Q，TPID `0x8100`）标签。',
        'svlan_tag': '1 位标志：报文是否携带 S-VLAN（802.1ad，TPID `0x88A8`）标签。',
        'frag': '1 位标志：该报文是否为 IP 分片包。',
        'ip_version': '4 位字段：IP 版本号（`4`=IPv4，`6`=IPv6）。',
        'tcp_flags': '9 位字段：TCP 报文头控制标志集合（NS/CWR/ECE/URG/ACK/PSH/RST/SYN/FIN）。',
        'tcp_sport': '16 位字段：TCP 源端口号。',
        'tcp_dport': '16 位字段：TCP 目的端口号。',
        'ipv4_ihl': '4 位字段：IPv4 头部长度（Internet Header Length，单位 32 位字）。',
        'l3_ok': '1 位标志：网卡硬件解析确认 L3 头部合法无误。',
        'l4_ok': '1 位标志：网卡硬件解析确认 L4 头部合法无误。',
        'ipv4_checksum_ok': '1 位标志：网卡硬件验证 IPv4 头部校验和通过。',
        'l4_checksum_ok': '1 位标志：网卡硬件验证 TCP/UDP L4 校验和通过。',
        'ip_ttl_hoplimit': '8 位字段：IPv4 TTL 或 IPv6 Hop Limit 跳数限制。',
        'udp_sport': '16 位字段：UDP 源端口号。',
        'udp_dport': '16 位字段：UDP 目的端口号（RoCEv2 固定 `4791`）。',
        # ③ IP
        'src_ip_127_96': '32 位字段：源 IPv6 地址第 127~96 比特（IPv4 时填 `0`）。',
        'src_ip_95_64': '32 位字段：源 IPv6 地址第 95~64 比特（IPv4 时填 `0`）。',
        'src_ip_63_32': '32 位字段：源 IPv6 地址第 63~32 比特（IPv4 时填 `0`）。',
        'src_ip_31_0': '32 位字段：源 IPv6 地址最低 32 比特，或完整的 32 位源 IPv4 地址。',
        'dst_ip_127_96': '32 位字段：目的 IPv6 地址第 127~96 比特（IPv4 时填 `0`）。',
        'dst_ip_95_64': '32 位字段：目的 IPv6 地址第 95~64 比特（IPv4 时填 `0`）。',
        'dst_ip_63_32': '32 位字段：目的 IPv6 地址第 63~32 比特（IPv4 时填 `0`）。',
        'dst_ip_31_0': '32 位字段：目的 IPv6 地址最低 32 比特，或完整的 32 位目的 IPv4 地址。',
    },
)

N[1251] = dict(
    expect='mlx5_ifc_dr_match_set_misc_bits',
    zh='Direct Rules 杂项匹配集 1（端口、双层 VLAN、GRE/VXLAN/Geneve、RoCE BTH 与 IPsec）',
    brief='构成 [[mlx5_ifc_dr_match_param_bits.misc]] 的 512 位扩展匹配块：收录基础五元组之外的高频硬件匹配项，包括报文来源端口/SQN、第二层 VLAN、GRE/VXLAN/Geneve 隧道头、IPv6 流标签、RoCE `bth_dst_qp` 以及 IPsec ESP SPI！',
    what='如果说 [[mlx5_ifc_dr_match_spec_bits]] 覆盖常规 L2/L3/L4 字段，那么 `misc` 就是把云网络虚拟化隧道、多租户双层 VLAN 以及 RDMA/IPsec 特征收拢在一起的第一扩展块。',
    life='内嵌于 [[mlx5_ifc_dr_match_param_bits.misc]]。',
    sections={
        'gre_c_present': '① GRE 标志与报文来源端口/队列号',
        'outer_second_prio': '② 外/内层第二层 VLAN（QinQ）标签',
        'gre_protocol': '③ GRE / VXLAN / Geneve 隧道与 IPv6 流标签',
        'bth_dst_qp': '④ RoCE/IB 目标 QP 号与 IPsec ESP SPI',
    },
    m={
        # ① 来源与 GRE 标志
        'gre_c_present': '1 位标志：GRE 报头中 Checksum Present（C）位是否置位。',
        'reserved_auto1': '1 位硬件保留填充位（与 GRE 报头保留位对应，须填 `0`）。',
        'gre_k_present': '1 位标志：GRE 报头中 Key Present（K）位是否置位。',
        'gre_s_present': '1 位标志：GRE 报头中 Sequence Number Present（S）位是否置位。',
        'source_vhca_port': '4 位字段：报文来源的 VHCA 物理/逻辑端口号。',
        'source_sqn': '24 位字段：发包来源的硬件发送队列号（SQN）。',
        'source_eswitch_owner_vhca_id': '16 位字段：来源端口所属 E-Switch 控制器的 VHCA ID。',
        'source_port': '16 位字段：报文进入 E-Switch 的源虚拟端口（vPort）编号。',
        # ② 双层 VLAN
        'outer_second_prio': '3 位字段：外层第二层 VLAN 优先级（PCP）。',
        'outer_second_cfi': '1 位字段：外层第二层 VLAN CFI/DEI 位。',
        'outer_second_vid': '12 位字段：外层第二层 VLAN ID。',
        'inner_second_prio': '3 位字段：内层第二层 VLAN 优先级。',
        'inner_second_cfi': '1 位字段：内层第二层 VLAN CFI/DEI 位。',
        'inner_second_vid': '12 位字段：内层第二层 VLAN ID。',
        'outer_second_cvlan_tag': '1 位标志：外层第二层是否为 C-VLAN（`0x8100`）。',
        'inner_second_cvlan_tag': '1 位标志：内层第二层是否为 C-VLAN。',
        'outer_second_svlan_tag': '1 位标志：外层第二层是否为 S-VLAN（`0x88A8`）。',
        'inner_second_svlan_tag': '1 位标志：内层第二层是否为 S-VLAN。',
        'outer_emd_tag': '1 位标志：外层是否携带 EMD（Ethernet Metadata）标签。',
        # ③ 隧道与 IPv6 Flow Label
        'gre_protocol': '16 位字段：GRE 封装载荷协议类型。',
        'gre_key_h': '24 位字段：32 位 GRE Key 的高 24 比特。',
        'gre_key_l': '8 位字段：32 位 GRE Key 的低 8 比特。',
        'vxlan_vni': '24 位字段：VXLAN 隧道虚拟网络标识符（VNI）。',
        'geneve_vni': '24 位字段：Geneve 隧道虚拟网络标识符（VNI）。',
        'geneve_oam': '1 位标志：Geneve 报头 OAM 运维控制包标记。',
        'outer_ipv6_flow_label': '20 位字段：外层 IPv6 报头流标签。',
        'inner_ipv6_flow_label': '20 位字段：内层 IPv6 报头流标签。',
        'geneve_opt_len': '6 位字段：Geneve 可变长度选项部长度（单位 4 字节）。',
        'geneve_protocol_type': '16 位字段：Geneve 封装载荷协议类型。',
        # ④ BTH & ESP
        'bth_dst_qp': '24 位字段：InfiniBand / RoCE 传输头（BTH）中的目标 QP 编号，用于按 QP 粒度做硬件流控与导流。',
        'inner_esp_spi': '32 位字段：内层 IPsec ESP 安全参数索引（SPI）。',
        'outer_esp_spi': '32 位字段：外层 IPsec ESP 安全参数索引（SPI）。',
    },
)

N[1252] = dict(
    expect='mlx5_ifc_dr_match_set_misc2_bits',
    zh='Direct Rules 杂项匹配集 2（MPLS 标签栈与 10 个硬件元数据寄存器）',
    brief='构成 [[mlx5_ifc_dr_match_param_bits.misc2]] 的扩展匹配块：上半段覆盖 4 种封装形态的 MPLS 标签（外层/内层/MPLS-over-GRE/MPLS-over-UDP），下半段承载网卡转发管线内部可编程的 10 个 32 位元数据寄存器（`reg_c_0..7`、`reg_a`、`reg_b`）！',
    what='硬件流表之间经常通过前级流表写 `metadata_reg_c_*`（类似“给数据包贴便签”），后级流表再匹配该寄存器值来串联复杂的多级分类与连接跟踪（Connection Tracking）逻辑。',
    life='内嵌于 [[mlx5_ifc_dr_match_param_bits.misc2]]。',
    m={
        'outer_first_mpls_label': '20 位字段：外层首个 MPLS 栈项的 20 位标签值。',
        'outer_first_mpls_exp': '3 位字段：外层首个 MPLS 栈项的 EXP/TC 优先级。',
        'outer_first_mpls_s_bos': '1 位标志：外层首个 MPLS 栈项的栈底标志（S/BoS）。',
        'outer_first_mpls_ttl': '8 位字段：外层首个 MPLS 栈项的 TTL 跳数。',
        'inner_first_mpls_label': '20 位字段：内层首个 MPLS 标签值。',
        'inner_first_mpls_exp': '3 位字段：内层首个 MPLS EXP/TC 优先级。',
        'inner_first_mpls_s_bos': '1 位标志：内层首个 MPLS 栈底标志。',
        'inner_first_mpls_ttl': '8 位字段：内层首个 MPLS TTL。',
        'outer_first_mpls_over_gre_label': '20 位字段：MPLS-over-GRE 隧道外层首个 MPLS 标签值。',
        'outer_first_mpls_over_gre_exp': '3 位字段：MPLS-over-GRE 外层首个 MPLS EXP 位。',
        'outer_first_mpls_over_gre_s_bos': '1 位标志：MPLS-over-GRE 外层首个 MPLS 栈底标志。',
        'outer_first_mpls_over_gre_ttl': '8 位字段：MPLS-over-GRE 外层首个 MPLS TTL。',
        'outer_first_mpls_over_udp_label': '20 位字段：MPLS-over-UDP 隧道外层首个 MPLS 标签值。',
        'outer_first_mpls_over_udp_exp': '3 位字段：MPLS-over-UDP 外层首个 MPLS EXP 位。',
        'outer_first_mpls_over_udp_s_bos': '1 位标志：MPLS-over-UDP 外层首个 MPLS 栈底标志。',
        'outer_first_mpls_over_udp_ttl': '8 位字段：MPLS-over-UDP 外层首个 MPLS TTL。',
        'metadata_reg_c_7': '32 位硬件元数据寄存器 `C7`（跨流表与软件间传递自定义状态标记）。',
        'metadata_reg_c_6': '32 位硬件元数据寄存器 `C6`。',
        'metadata_reg_c_5': '32 位硬件元数据寄存器 `C5`。',
        'metadata_reg_c_4': '32 位硬件元数据寄存器 `C4`。',
        'metadata_reg_c_3': '32 位硬件元数据寄存器 `C3`。',
        'metadata_reg_c_2': '32 位硬件元数据寄存器 `C2`。',
        'metadata_reg_c_1': '32 位硬件元数据寄存器 `C1`。',
        'metadata_reg_c_0': '32 位硬件元数据寄存器 `C0`（常用于传递源 vPort 标识与连接跟踪区号）。',
        'metadata_reg_a': '32 位硬件元数据寄存器 `A`（供单次查表内流表与动作间传值）。',
        'metadata_reg_b': '32 位硬件元数据寄存器 `B`（供流表与报文头改写动作传值）。',
    },
)

N[1253] = dict(
    expect='mlx5_ifc_dr_match_set_misc3_bits',
    zh='Direct Rules 杂项匹配集 3（TCP 序号、VXLAN-GPE、ICMP、Geneve TLV 与 5G GTP-U）',
    brief='构成 [[mlx5_ifc_dr_match_param_bits.misc3]] 的扩展匹配块：支持按 TCP 序列号/确认号、VXLAN-GPE 隧道、ICMP/ICMPv6 报文头、Geneve 首个 TLV 选项及 5G 蜂窝网 GTP-U 隧道头进行硬件过滤。',
    what='主要面向电信/云网关硬件卸载场景，配合 Flex Parser 灵活解析器（见 `匿名枚举@mlx5_ifc.h:813`）提取额外协议字段。',
    life='内嵌于 [[mlx5_ifc_dr_match_param_bits.misc3]]。',
    m={
        'inner_tcp_seq_num': '32 位字段：内层 TCP 报文序列号（Sequence Number）。',
        'outer_tcp_seq_num': '32 位字段：外层 TCP 报文序列号。',
        'inner_tcp_ack_num': '32 位字段：内层 TCP 确认号（Acknowledgment Number）。',
        'outer_tcp_ack_num': '32 位字段：外层 TCP 确认号。',
        'outer_vxlan_gpe_vni': '24 位字段：外层 VXLAN-GPE（通用协议扩展）隧道 VNI。',
        'outer_vxlan_gpe_next_protocol': '8 位字段：外层 VXLAN-GPE 下一层载荷协议类型。',
        'outer_vxlan_gpe_flags': '8 位字段：外层 VXLAN-GPE 报头标志字节。',
        'icmp_header_data': '32 位字段：IPv4 ICMP 报头后 4 字节数据（如 Echo ID + Sequence）。',
        'icmpv6_header_data': '32 位字段：IPv6 ICMPv6 报头后 4 字节数据。',
        'icmp_type': '8 位字段：IPv4 ICMP 报文类型。',
        'icmp_code': '8 位字段：IPv4 ICMP 报文代码。',
        'icmpv6_type': '8 位字段：ICMPv6 报文类型。',
        'icmpv6_code': '8 位字段：ICMPv6 报文代码。',
        'geneve_tlv_option_0_data': '32 位字段：通过 Flex Parser 解析出的 Geneve 第 0 号自定义 TLV 选项数据。',
        'gtpu_teid': '32 位字段：5G/LTE GTP-U 隧道端点标识符（Tunnel Endpoint ID）。',
        'gtpu_msg_type': '8 位字段：GTP-U 消息类型。',
        'gtpu_msg_flags': '8 位字段：GTP-U 消息头标志字节。',
        'gtpu_dw_2': '32 位字段：GTP-U 可选扩展头的第 2 个 32 位双字（含序列号与下一扩展头类型）。',
        'gtpu_first_ext_dw_0': '32 位字段：GTP-U 首个扩展头的第 0 个 32 位双字（如 PDU Session Container）。',
        'gtpu_dw_0': '32 位字段：GTP-U 固定报头的第 0 个 32 位双字。',
    },
)

N[1254] = dict(
    expect='mlx5_ifc_dr_match_set_misc4_bits',
    zh='Direct Rules 杂项匹配集 4（8 组可编程自定义协议采样槽位）',
    brief='构成 [[mlx5_ifc_dr_match_param_bits.misc4]] 的 512 位可编程解析匹配块：提供 8 对 `(prog_sample_field_id_i, prog_sample_field_value_i)`，让用户态通过 Flex Parser 动态定义网卡芯片原本不认识的新协议字段并进行线速匹配！',
    what='每组 64 位中，32 位 `id` 指定绑定到哪个可编程采样器编号，32 位 `value` 存放要匹配的期望值或掩码。',
    life='内嵌于 [[mlx5_ifc_dr_match_param_bits.misc4]]。',
    m={
        'prog_sample_field_value_0': '32 位字段：第 0 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_0': '32 位字段：第 0 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_1': '32 位字段：第 1 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_1': '32 位字段：第 1 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_2': '32 位字段：第 2 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_2': '32 位字段：第 2 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_3': '32 位字段：第 3 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_3': '32 位字段：第 3 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_4': '32 位字段：第 4 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_4': '32 位字段：第 4 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_5': '32 位字段：第 5 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_5': '32 位字段：第 5 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_6': '32 位字段：第 6 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_6': '32 位字段：第 6 号可编程采样槽位绑定的采样器字段 ID。',
        'prog_sample_field_value_7': '32 位字段：第 7 号可编程采样槽位的匹配值/掩码。',
        'prog_sample_field_id_7': '32 位字段：第 7 号可编程采样槽位绑定的采样器字段 ID。',
    },
)

N[1255] = dict(
    expect='mlx5_ifc_dr_match_set_misc5_bits',
    zh='Direct Rules 杂项匹配集 5（MACsec 加密标签与通用隧道头）',
    brief='构成 [[mlx5_ifc_dr_match_param_bits.misc5]] 的扩展匹配块：支持匹配 IEEE 802.1AE MACsec 链路层加密安全标签（128 位）以及通用自定义隧道头（128 位）。',
    what='供 ConnectX-6 DX / ConnectX-7 等支持硬件 MACsec 线速加解密与通用隧道解析的网卡使用。',
    life='内嵌于 [[mlx5_ifc_dr_match_param_bits.misc5]]。',
    m={
        'macsec_tag_0': '32 位字段：MACsec SecTAG 报头的第 0 个 32 位双字。',
        'macsec_tag_1': '32 位字段：MACsec SecTAG 报头的第 1 个 32 位双字。',
        'macsec_tag_2': '32 位字段：MACsec SecTAG 报头的第 2 个 32 位双字。',
        'macsec_tag_3': '32 位字段：MACsec SecTAG 报头的第 3 个 32 位双字。',
        'tunnel_header_0': '32 位字段：通用隧道报头匹配数据的第 0 个 32 位双字。',
        'tunnel_header_1': '32 位字段：通用隧道报头匹配数据的第 1 个 32 位双字。',
        'tunnel_header_2': '32 位字段：通用隧道报头匹配数据的第 2 个 32 位双字。',
        'tunnel_header_3': '32 位字段：通用隧道报头匹配数据的第 3 个 32 位双字。',
    },
)

N[1256] = dict(
    expect='mlx5_ifc_dr_match_param_bits',
    zh='Direct Rules 完整流表规则匹配参数总包',
    brief='把 `outer`、`misc`、`inner`、`misc2`、`misc3`、`misc4`、`misc5` 共 7 个 512 位匹配块拼接成一张总览表单，作为硬件流表规则（FTE/STE）的统一匹配条件与掩码容器！',
    what='每当软件创建流组（指定掩码）或下发流表项（指定期望值）时，全部字段都按这 7 块固定顺序排列，覆盖从二层 MAC/VLAN、三层 IP、四层端口、隧道协议到 RoCE BTH、MPLS、MACsec 和可编程采样器的全栈报文特征。',
    life='流表规则构建与查询的顶层匹配参数位域结构。',
    m={
        'outer': '外层报文头核心 L2/L3/L4 匹配块（[[mlx5_ifc_dr_match_spec_bits]]）。',
        'misc': '第一组杂项扩展匹配块（[[mlx5_ifc_dr_match_set_misc_bits]]：端口、双层 VLAN、VXLAN/GRE/Geneve、RoCE BTH、ESP）。',
        'inner': '隧道解封后的内层报文头核心 L2/L3/L4 匹配块（[[mlx5_ifc_dr_match_spec_bits]]）。',
        'misc2': '第二组杂项扩展匹配块（[[mlx5_ifc_dr_match_set_misc2_bits]]：MPLS 与 10 个元数据寄存器）。',
        'misc3': '第三组杂项扩展匹配块（[[mlx5_ifc_dr_match_set_misc3_bits]]：TCP 序号、VXLAN-GPE、ICMP、GTP-U）。',
        'misc4': '第四组杂项扩展匹配块（[[mlx5_ifc_dr_match_set_misc4_bits]]：8 组可编程自定义采样槽位）。',
        'misc5': '第五组杂项扩展匹配块（[[mlx5_ifc_dr_match_set_misc5_bits]]：MACsec 与通用隧道头）。',
    },
)

N[1257] = dict(
    expect='mlx5_ifc_flow_table_prop_layout_bits',
    zh='单域硬件流表能力与配额布局表',
    brief='由 `QUERY_HCA_CAP`（Flow Table 能力）按域（NIC RX、NIC TX、E-Switch FDB、RDMA RX/TX 等）分别汇报的能力说明书：列出该域是否支持建流表、改包头、增删 VLAN、软件直控（`sw_owner`），以及最大表数量/层级/动作数和内嵌的两张 87 项字段支持位图！',
    what='不同流表域（如接收 RX 与发送 TX）的硬件能力并不完全对称，因此 ConnectX 固件对每个域都复用这一份标准布局表分别汇报能力上限与字段掩码支持。',
    life='内嵌于 `mlx5_ifc_flow_table_nic_cap_bits` 等流表能力查询输出结构中。',
    sections={
        'ft_support': '① 流表动作与软件直控特性开关（22 项）',
        'log_max_ft_size': '② 表容量、层级、计数器与元数据位宽配额（10 项）',
        'ft_field_support': '③ 支持精确匹配与掩码匹配的报文头字段位图（2 项）',
    },
    m={
        # ① 特性开关
        'ft_support': '1 位开关：当前域是否支持创建硬件流表。',
        'flow_tag': '1 位开关：支持在命中流表时给报文打上 24 位 `flow_tag` 标签并随收包 CQE 传给软件。',
        'flow_counter': '1 位开关：支持为流表规则绑定硬件统计计数器。',
        'flow_modify_en': '1 位开关：支持在不删除规则的情况下原地修改已有流表项（FTE）。',
        'modify_root': '1 位开关：支持将新建流表直接挂载为该域的根流表（Root Flow Table）。',
        'identified_miss_table': '1 位开关：支持通过 `table_miss_id` 指定未命中时的显式跳转流表。',
        'flow_table_modify': '1 位开关：支持动态修改流表上下文属性。',
        'reformat': '1 位开关：支持报文重封装动作（如封装 VXLAN/GRE 头）。',
        'decap': '1 位开关：支持隧道解封装动作。',
        'reset_root_to_default': '1 位开关：支持将根流表一键恢复为固件默认表。',
        'pop_vlan': '1 位开关：支持硬件弹出（剥离）一层 VLAN 标签。',
        'push_vlan': '1 位开关：支持硬件压入（插入）一层 VLAN 标签。',
        'fpga_vendor_acceleration': '1 位开关：支持将命中流量导向片上/联卡 FPGA 加速管线。',
        'pop_vlan_2': '1 位开关：支持硬件连续弹出两层 VLAN（QinQ）。',
        'push_vlan_2': '1 位开关：支持硬件连续压入两层 VLAN（QinQ）。',
        'reformat_and_vlan_action': '1 位开关：支持在同一条流规则里同时组合重封装与 VLAN 动作。',
        'modify_and_vlan_action': '1 位开关：支持在同一条流规则里同时组合报文头改写与 VLAN 动作。',
        'sw_owner': '1 位开关：支持 v1 软件直控流表（Direct Rules / SW Steering）。',
        'reformat_l3_tunnel_to_l2': '1 位开关：支持将三层隧道报文重封装为二层以太网帧。',
        'reformat_l2_to_l3_tunnel': '1 位开关：支持将二层以太网帧重封装进三层隧道（如 L3 GRE）。',
        'reformat_and_modify_action': '1 位开关：支持同时执行重封装与报文头改写动作。',
        'sw_owner_v2': '1 位开关：支持新一代 v2 软件直控流表（更高吞吐与更灵活的匹配定义器）。',
        # ② 配额上限
        'log_max_ft_size': '6 位指数：单张流表允许的最大条目数（`2 的 N 次方`）。',
        'log_max_modify_header_context': '8 位指数：最多可分配的报文头改写上下文数量（`2 的 N 次方`）。',
        'max_modify_header_actions': '8 位数量：单个改写上下文内最多串联的原子改写指令条数。',
        'max_ft_level': '8 位深度：流表级联允许的最大层级数。',
        'metadata_reg_b_width': '8 位位宽：本域内 `metadata_reg_b` 可用有效比特数。',
        'metadata_reg_a_width': '8 位位宽：本域内 `metadata_reg_a` 可用有效比特数。',
        'log_max_ft_num': '8 位指数：本域最多可创建的流表总数（`2 的 N 次方`）。',
        'log_max_flow_counter': '8 位指数：最多可分配的流统计计数器数量（`2 的 N 次方`）。',
        'log_max_destination': '8 位指数：单条流规则最多可扇出复制的目标数量（`2 的 N 次方`）。',
        'log_max_flow': '8 位指数：本域所有流表累计可容纳的最大流规则总数（`2 的 N 次方`）。',
        # ③ 字段位图
        'ft_field_support': '内嵌 [[mlx5_ifc_flow_table_fields_supported_bits]]：指示各协议字段是否支持精确匹配。',
        'ft_field_bitmask_support': '内嵌 [[mlx5_ifc_flow_table_fields_supported_bits]]：指示各协议字段是否支持任意比特掩码匹配。',
    },
)

N[1258] = dict(
    expect='匿名枚举@mlx5_ifc.h:813',
    zh='Flex Parser 可编程协议解析器使能位图',
    brief='对应 [[mlx5_ifc_cmd_hca_cap_bits.flex_parser_protocols]] 的 32 位位掩码常量：逐位标识网卡硬件 Flex Parser 当前已启用的扩展隧道与协议解析能力（Geneve、MPLS over GRE/UDP、VXLAN-GPE、ICMPv4/v6、GTP-U）。',
    what='软件读出 `cmd_hca_cap.flex_parser_protocols` 后与本枚举按位与，即可判断芯片能否在硬件层提取这些非标/扩展协议字段供流表匹配。',
    life='与 [[mlx5_ifc_cmd_hca_cap_bits.flex_parser_protocols]] 配套使用的位掩码常量。',
    m={
        'MLX5_FLEX_PARSER_GENEVE_ENABLED': '第 3 位（`1 左移 3`）：硬件已开启 Geneve 隧道协议解析。',
        'MLX5_FLEX_PARSER_MPLS_OVER_GRE_ENABLED': '第 4 位（`1 左移 4`）：硬件已开启 MPLS-over-GRE 协议解析。',
        'mlx5_FLEX_PARSER_MPLS_OVER_UDP_ENABLED': '第 5 位（`1 左移 5`）：硬件已开启 MPLS-over-UDP 协议解析（源码前缀小写 `mlx5_`）。',
        'MLX5_FLEX_PARSER_VXLAN_GPE_ENABLED': '第 7 位（`1 左移 7`）：硬件已开启 VXLAN-GPE 协议解析。',
        'MLX5_FLEX_PARSER_ICMP_V4_ENABLED': '第 8 位（`1 左移 8`）：硬件已开启 IPv4 ICMP 协议解析。',
        'MLX5_FLEX_PARSER_ICMP_V6_ENABLED': '第 9 位（`1 左移 9`）：硬件已开启 IPv6 ICMPv6 协议解析。',
        'MLX5_FLEX_PARSER_GENEVE_OPT_0_ENABLED': '第 10 位（`1 左移 10`）：硬件已开启 Geneve 第 0 号自定义 TLV 选项解析。',
        'MLX5_FLEX_PARSER_GTPU_ENABLED': '第 11 位（`1 左移 11`）：硬件已开启 GTP-U 隧道协议解析。',
        'MLX5_FLEX_PARSER_GTPU_DW_2_ENABLED': '第 16 位（`1 左移 16`）：硬件已开启 GTP-U 可选双字 2 字段提取。',
        'MLX5_FLEX_PARSER_GTPU_FIRST_EXT_DW_0_ENABLED': '第 17 位（`1 左移 17`）：硬件已开启 GTP-U 首个扩展头双字 0 提取。',
        'MLX5_FLEX_PARSER_GTPU_DW_0_ENABLED': '第 18 位（`1 左移 18`）：硬件已开启 GTP-U 固定头双字 0 提取。',
        'MLX5_FLEX_PARSER_GTPU_TEID_ENABLED': '第 19 位（`1 左移 19`）：硬件已开启 GTP-U TEID 隧道 ID 提取。',
    },
)

N[1259] = dict(
    expect='mlx5_ifc_steering_format_version',
    zh='硬件流表规则项（STE）格式代际枚举',
    brief='对应 [[mlx5_ifc_cmd_hca_cap_bits.steering_format_version]] 的代际标识：区分芯片采用 ConnectX-5 世代（v0）还是 ConnectX-6 DX 及更新世代（v1）的 STE 硬件二进制格式！',
    what='两代芯片的流表规则项（Steering Entry, STE）在比特位排布与报文改写指令编码上有明显差异，软件直控流表引擎须先查此字段再选对应的 STE 编码器。',
    life='由 [[mlx5_ifc_cmd_hca_cap_bits.steering_format_version]] 返回。',
    m={
        'MLX5_HW_CONNECTX_5': '`0x0`：ConnectX-5 / ConnectX-6（初代）STE v0 硬件格式。',
        'MLX5_HW_CONNECTX_6DX': '`0x1`：ConnectX-6 DX / ConnectX-7 及更新世代 STE v1 硬件格式。',
    },
)

N[1260] = dict(
    expect='mlx5_ifc_ste_v1_modify_hdr_offset',
    zh='STE v1 报文头改写动作的 64 位字偏移常量',
    brief='定义在 STE v1（ConnectX-6 DX+）硬件格式中，内联报文头改写指令相对于动作表起始位置的 64 位字（QW）偏移基准（`0x20`）。',
    what='仅用于 STE v1 软件流表规则构造报文头改写指针计算。',
    life='STE v1 硬件编码偏移常量。',
    m={
        'MLX5_MODIFY_HEADER_V1_QW_OFFSET': '`0x20`：STE v1 改写头动作区的 64 位四字（QWord）基准偏移。',
    },
)

# =====================================================================
# 第五部分：ConnectX 网卡核心通用能力总表（tid 1261，377 项，分 10 组清晰折叠）
# =====================================================================

N[1261] = dict(
    expect='mlx5_ifc_cmd_hca_cap_bits',
    zh='ConnectX 网卡通用硬件能力总表（GENERAL_DEVICE HCA Capabilities）',
    key=True,
    brief='整本 `mlx5_ifc.h` 中最重要的一张“网卡体检总报告”（377 项位域，292 个有效能力字段 + 85 个硬件保留间隙）！C23 [[doca_verbs_device_attr.query_caps]] 直接发送 `QUERY_HCA_CAP(GENERAL_DEVICE)` 读取此表，涵盖 QP/CQ/SRQ/MKey 规模上限、WQE/CQE 尺寸、UAR 门铃页与 BlueFlame、RC/RoCE/Atomic 传输开关、PCIe 宽松排序、设备时钟以及流表/加密/虚拟化等全芯片能力！',
    what=(
        '可以把它类比为网卡界的 `cudaGetDeviceProperties()` + `CPUID` 大全。在 NCCL GDAKI（C16 + C23）的真实代码路径中，`doca_verbs_device_attr.cpp` 直接用 `DEVX_GET` 从这里抽取了 **7 个决定生死的硬件指标**：\n'
        '1. `port_type`（IB 还是以太网 RoCE）与 `gid_table_size`（GID 表长度）；\n'
        '2. `rc`（是否支持可靠连接 RC QP）与 `rts2rts_qp_dscp`（运行中能否热改 RoCE DSCP）；\n'
        '3. `max_wqe_sz_sq` / `max_wqe_sz_rq`（单条收发 WQE 最大字节数）与 `log_max_qp_sz`（单条发送队列最大 WQEBB 槽位数 `1 左移 log_max_qp_sz`）。\n\n'
        '为了避免 377 行位域变成流水账，下面按功能精心划分为 **10 个可折叠分组**，初学者可以先重点看第 ②、③、④、⑤、⑥ 组（与 RDMA/GDAKI 直接相关），其余虚拟化/流表/存储扩展组按需展开查阅！'
    ),
    life='作为 [[mlx5_ifc_query_hca_cap_out_bits]] 能力联合体的 `cmd_hca_cap` 分支，由 `MLX5_CMD_OP_QUERY_HCA_CAP` 返回。',
    sections={
        'access_other_hca_roce': '① 虚拟实例身份（VHCA）、数据保序与 DMA MMO 能力',
        'log_max_srq_sz': '② 核心队列与内存对象规模上限（QP / SRQ / CQ / EQ / MKey / UMR / RDMA Read-Atomic）',
        'end_pad': '③ 缓存行、GID/P_Key 表、端口数量、链路类型与计数/电源事件',
        'stat_rate_support': '④ CQE 版本、UMR/校验签名、RoCE/Atomic/Eth 卸载与 DC 特性',
        'cq_oi': '⑤ CQ 高级特性、Core-Direct、传输类型开关（RC/UC/UD/XRC/DCv2）',
        'uar_4k': '⑥ UAR 门铃页、BlueFlame 写合并、LAG 聚合与 WQE/组播/PD/XRCD 规模',
        'nic_receive_steering_discard': '⑦ 以太网原生队列（RQ/SQ/TIR/TIS/RMP/RQT）、Striding WQ 与 Hairpin 转发',
        'general_obj_types': '⑧ 通用 DevX 对象、流表代际、硬件加密（AES-XTS）、时钟频率与 CAPI/NVMe-oF',
        'num_of_uars_per_page': '⑨ Flex Parser 协议解析、原子尺寸、CQE 压缩与 Tag Matching 硬件卸载',
        'affiliate_nic_vport_criteria': '⑩ 虚拟端口归属、子功能（SF）、Flex Parser 字段 ID 与匹配定义器',
    },
    m={
        # ① VHCA 与保序
        'access_other_hca_roce': '1 位开关：允许本 VHCA 跨功能访问同物理卡上其他 VHCA 的 RoCE 资源。',
        'vhca_resource_manager': '1 位开关：本功能实例是否为整卡 VHCA 资源管理者（如 DPU/物理主功能 PF）。',
        'hca_cap_2': '1 位开关：网卡是否支持第二扩展能力表（`HCA_CAP_2`，用于较新世代 ConnectX-7/8 新增特性）。',
        'vhca_id': '16 位标识：当前虚拟 HCA 实例在物理芯片内的唯一编号。',
        'qp_data_in_order': '1 位开关：硬件是否支持保证 QP 接收/写入数据严格按序落盘（对于无需额外内存屏障检测数据到达尾标志的优化非常关键）。',
        'log_dma_mmo_max_size': '5 位指数：网卡片上 DMA 内存拷贝引擎（MMO）单次操作最大字节数（`2 的 N 次方`）。',

        # ② 核心队列与 MKey / UMR / RA 规模
        'log_max_srq_sz': '8 位指数：单个共享接收队列（SRQ）允许的最大 WQE 槽位数（`2 的 N 次方`）。',
        'log_max_qp_sz': '8 位指数：单条 QP 发送队列允许的最大 WQEBB 数量对数（C23 [[doca_verbs_device_attr.m_max_send_wqebb]] 直接用 `1 左移 log_max_qp_sz` 计算上限！）。',
        'isolate_vl_tc_new': '1 位开关：支持新版按虚拟通道（VL）/ 流量类别（TC）严格隔离流控缓冲区，防止不同优先级间队头阻塞。',
        'prio_tag_required': '1 位开关：要求出站以太网报文必须携带 802.1p 优先级 VLAN 标签（常见于 RoCEv2 无损 PFC 网络）。',
        'log_max_qp': '5 位指数：整张网卡支持的最大并发 QP 数量对数（`2 的 N 次方`）。',
        'log_max_srq': '5 位指数：整张网卡支持的最大 SRQ 数量对数。',
        'log_max_cq_sz': '8 位指数：单个完成队列（CQ）允许的最大 CQE 条目数对数。',
        'log_max_cq': '5 位指数：整张网卡支持的最大 CQ 数量对数。',
        'log_max_eq_sz': '8 位指数：单个事件队列（EQ）允许的最大 EQE 条目数对数。',
        'relaxed_ordering_write': '1 位开关：硬件是否支持 PCIe 写事务宽松排序（Relaxed Ordering Write），开启后可大幅提升跨 NUMA / 多 Root Complex 的 GPUDirect RDMA 吞吐（对应 [[ibv_access_flags]] 的 `IBV_ACCESS_RELAXED_ORDERING`）。',
        'log_max_mkey': '6 位指数：整张网卡支持的最大内存密钥（MKey / MR）总数对数。',
        'tunneled_atomic': '1 位开关：支持隧道封装场景下的远程原子操作。',
        'as_notify': '1 位开关：支持异步地址空间通知机制。',
        'm_pci_port': '1 位开关：支持多 PCIe 主机端口（Multi-Host / Socket Direct 双 PCIe 槽直连双路 CPU 或双 GPU 根桥）。',
        'm_vhca_mk': '1 位开关：支持跨 VHCA 共享内存密钥（Cross-VHCA MKey），供多主机/DPU 零拷贝访问。',
        'cmd_on_behalf': '1 位开关：允许管理功能代其他 VHCA 下发固件命令。',
        'device_emulation_manager': '1 位开关：芯片支持设备仿真管理（DPU 模拟 NVMe/Virtio 设备）。',
        'terminate_scatter_list_mkey': '1 位开关：支持在非连续散射列表 MKey（KLM）中使用特殊终止 MKey 提前截断。',
        'repeated_mkey': '1 位开关：支持重复模式 MKey（用少量元数据表达大块步长/周期性显存布局，如张量切片）。',
        'dump_fill_mkey': '1 位开关：支持丢弃写/全零读的哑 MKey（可用于跳过不需要的数据段而不占实际内存）。',
        'log_max_eq': '4 位指数：最大事件队列数对数（旧 4 位字段；更多 EQ 时看后文 16 位 `max_num_eqs`）。',
        'max_indirection': '8 位上限：间接 MKey（UMR）嵌套寻址的最大间接层数。',
        'fixed_buffer_size': '1 位开关：支持固定缓冲尺寸的简化 MKey 注册模式。',
        'log_max_mrw_sz': '7 位指数：单个 MR/MW 允许覆盖的最大连续地址跨度（`2 的 N 次方` 字节）。',
        'force_teardown': '1 位开关：支持强制快速拆除 HCA（紧急故障恢复用）。',
        'fast_teardown': '1 位开关：支持固件一键快速回收全部资源而无需逐个销毁对象。',
        'log_max_bsf_list_size': '6 位指数：单次 UMR 块签名格式（BSF）列表最大长度对数。',
        'umr_extended_translation_offset': '1 位开关：UMR 内存重映射支持扩展地址偏移量。',
        'null_mkey': '1 位开关：支持空 MKey（`0` 密钥占位符）。',
        'log_max_klm_list_size': '6 位指数：单次 UMR 构造非连续内存映射（KLM）列表的最大条目数对数。',
        'qpc_extension': '1 位开关：支持扩展型 QP 上下文（用于新世代扩展字段）。',
        'log_max_ra_req_dc': '6 位指数：DC 发起端支持的最大在途 RDMA Read/Atomic 深度对数。',
        'log_max_ra_res_dc': '6 位指数：DC 响应端支持的最大在途 RDMA Read/Atomic 深度对数。',
        'sig_crc64_xp10': '1 位开关：支持硬件线速 CRC64-XP10 数据完整性签名校验。',
        'sig_crc32c': '1 位开关：支持硬件线速 CRC32C 签名校验。',
        'log_max_ra_req_qp': '6 位指数：单条 RC QP 作为发起方允许同时在途的最大 RDMA Read/Atomic 请求数对数。',
        'rts2rts_qp_udp_sport': '1 位开关：允许 QP 在 `RTS` 运行态下动态修改 RoCEv2 UDP 源端口（不中断连接即可切换 ECMP 路径绕开拥塞！）。',
        'rts2rts_lag_tx_port_affinity': '1 位开关：允许 QP 在 `RTS` 运行态下动态切换双口 LAG 的发送亲和端口。',
        'dma_mmo_sq': '1 位开关：支持通过专用发送队列发起片上 DMA MMO 内存搬运任务。',
        'log_max_ra_res_qp': '6 位指数：单条 RC QP 作为响应方支持的最大在途 RDMA Read/Atomic 深度对数。',

        # ③ 缓存行、GID/P_Key、端口与计数
        'end_pad': '1 位开关：允许在接收/发送数据尾部自动填充对齐至 Cacheline 边界以减少 PCIe 局部写开销。',
        'cc_query_allowed': '1 位开关：允许查询硬件拥塞控制（Congestion Control，如 DCQCN/ECN）参数。',
        'cc_modify_allowed': '1 位开关：允许修改硬件拥塞控制参数。',
        'start_pad': '1 位开关：支持在收包头部添加偏移填充使载荷自然对齐。',
        'cache_line_128byte': '1 位开关：支持 128 字节 Cacheline 尺寸（面向 ARM/POWER 或 128B CQE 平台）。',
        'gid_table_size_ro': '1 位标志：`gid_table_size` 字段是否为只读（不可在 `SET_HCA_CAP` 时修改）。',
        'pkey_table_size_ro': '1 位标志：`pkey_table_size` 字段是否为只读。',
        'rnr_nak_q_counters': '1 位开关：队列计数器支持单独统计 RNR NAK 次数。',
        'rts2rts_qp_counters_set_id': '1 位开关：允许在 `RTS` 态动态换绑 QP 的统计计数器集。',
        'rts2rts_qp_dscp': '1 位开关：允许 QP 在 `RTS` 态动态改写 RoCEv2 DSCP 优先级（被 C23 [[doca_verbs_device_attr.m_is_rts2rts_qp_dscp_supported]] 直接读取！）。',
        'qcam_reg': '1 位开关：支持 QoS 能力访问矩阵寄存器（QCAM）。',
        'gid_table_size': '16 位编码：InfiniBand 模式下的 GID 表长度编码（C23 [[doca_verbs_device_attr.query_caps]] 在 IB 模式下翻译为 8~128 项；RoCE 模式则读 [[mlx5_ifc_roce_cap_bits.roce_address_table_size]]）。',
        'out_of_seq_cnt': '1 位开关：队列计数器支持统计乱序报文（Out-of-Sequence）数量。',
        'vport_counters': '1 位开关：支持按虚拟端口统计收发报文与字节数。',
        'retransmission_q_counters': '1 位开关：队列计数器支持统计重传报文数。',
        'debug': '1 位开关：芯片启用内部调试特性。',
        'modify_rq_counters_set_id': '1 位开关：允许动态修改接收队列（RQ）绑定的计数器集。',
        'rq_delay_drop': '1 位开关：当 RQ 暂时无空闲接收缓冲时支持短暂延迟丢包而非立刻丢弃。',
        'max_qp_cnt': '10 位上限：最多可同时分配的队列计数器集（Q Counter Set）数量。',
        'pkey_table_size': '16 位编码：端口分区键（P_Key）表容量编码。',
        'vport_group_manager': '1 位开关：本实例为 vPort 组管理员。',
        'vhca_group_manager': '1 位开关：本实例为 VHCA 组管理员。',
        'ib_virt': '1 位开关：支持 InfiniBand SR-IOV 虚拟化。',
        'eth_virt': '1 位开关：支持以太网 SR-IOV 虚拟化。',
        'vnic_env_queue_counters': '1 位开关：支持虚拟网卡环境诊断计数器（如 PCIe 拥塞/背压统计）。',
        'ets': '1 位开关：支持增强传输选择（IEEE 802.1Qaz ETS 带宽分层保障）。',
        'nic_flow_table': '1 位开关：支持 NIC 侧硬件流表（Flow Table）。',
        'eswitch_manager': '1 位开关：本实例是片上 E-Switch 虚拟交换机管理者。',
        'device_memory': '1 位开关：芯片支持片上内存 MEMIC（详情再查 [[mlx5_ifc_device_mem_cap_bits]]）。',
        'mcam_reg': '1 位开关：支持管理能力访问矩阵寄存器（MCAM）。',
        'pcam_reg': '1 位开关：支持端口能力访问矩阵寄存器（PCAM）。',
        'local_ca_ack_delay': '5 位编码：本网卡芯片生成 ACK 的固有内部延迟指数（对应 [[ibv_device_attr.local_ca_ack_delay]]）。',
        'port_module_event': '1 位开关：支持光模块插拔/故障异步上报事件。',
        'enhanced_retransmission_q_counters': '1 位开关：支持细分原因的增强型重传队列统计。',
        'port_checks': '1 位开关：支持扩展端口健康自检寄存器。',
        'pulse_gen_control': '1 位开关：支持 PPS 秒脉冲硬件信号发生器控制（精密时钟同步）。',
        'disable_link_up_by_init_hca': '1 位开关：允许在 `INIT_HCA` 时暂不自动拉起物理链路。',
        'beacon_led': '1 位开关：支持机房定位指示灯闪烁控制。',
        'port_type': '2 位端口链路类型（`0`=`MLX5_CAP_PORT_TYPE_IB`，`1`=`MLX5_CAP_PORT_TYPE_ETH`，被 C23 [[doca_verbs_device_attr.m_port_type]] 直接读取！）。',
        'num_ports': '8 位数量：本物理 HCA 上的网络端口个数（单口卡为 `1`，双口卡为 `2`）。',

        # ④ 速率、多路径、CQE 版本、UMR 与 RoCE/Atomic
        'pps': '1 位开关：支持 1PPS（Pulse Per Second）精密时间同步输入/输出。',
        'pps_modify': '1 位开关：允许动态修改 1PPS 脉冲参数。',
        'log_max_msg': '5 位指数：单条 RDMA 消息允许的最大载荷字节数对数（如 `30` 表示单条消息最大 1GB，超过该上限的巨型张量通信须在传输层切片发送）。',
        'multi_path_xrc_rdma': '1 位开关：支持 XRC RDMA 多路径传输。',
        'multi_path_dc_rdma': '1 位开关：支持 DC RDMA 多路径传输。',
        'multi_path_rc_rdma': '1 位开关：支持 RC RDMA 多路径传输（Adaptive Routing / 多路径分散）。',
        'traffic_fast_control': '1 位开关：支持硬件快速流量暂停/恢复控制。',
        'max_tc': '4 位上限：端口支持的最大流量类别（Traffic Class）数量。',
        'temp_warn_event': '1 位开关：支持芯片过温告警异步事件。',
        'dcbx': '1 位开关：支持数据中心桥接能力交换协议（DCBX，自动协商 PFC/ETS）。',
        'general_notification_event': '1 位开关：支持通用硬件通知事件通道。',
        'multi_prio_sq': '1 位开关：支持多优先级发送队列调度。',
        'afu_owner': '1 位开关：本实例拥有联卡 FPGA 加速功能单元（AFU）控制权。',
        'fpga': '1 位开关：网卡集成片上/联卡 FPGA（如 Innova 系列）。',
        'rol_s': '1 位开关：支持在系统睡眠状态通过特定报文远程唤醒（RoL-S）。',
        'rol_g': '1 位开关：支持全局远程唤醒（RoL-G）。',
        'ib_port_sniffer': '1 位开关：支持 InfiniBand 端口硬件抓包镜像（Sniffer）。',
        'wol_s': '1 位开关：支持 Wake-on-LAN 安全密码包唤醒。',
        'wol_g': '1 位开关：支持 Wake-on-LAN Magic Packet 魔术包唤醒。',
        'wol_a': '1 位开关：支持 Wake-on-LAN ARP 包唤醒。',
        'wol_b': '1 位开关：支持 Wake-on-LAN 广播包唤醒。',
        'wol_m': '1 位开关：支持 Wake-on-LAN 组播包唤醒。',
        'wol_u': '1 位开关：支持 Wake-on-LAN 单播包唤醒。',
        'wol_p': '1 位开关：支持 Wake-on-LAN 物理链路变化唤醒。',
        'stat_rate_support': '16 位位图：支持的静态链路限速等级集合（对应 [[doca_verbs_ah_attr.static_rate]]）。',
        'sig_block_4048': '1 位开关：数据完整性签名校验支持 4048 字节块尺寸。',
        'cqe_version': '4 位版本号：硬件生成的 CQE 完成回执格式版本（`1` 表示 ConnectX-4 及以后的新版 64B [[doca_gpunetio_ib_mlx5_cqe64]] 格式）。',
        'compact_address_vector': '1 位开关：支持紧凑型地址向量格式（减少 UD/DC WQE 占用字节）。',
        'eth_striding_wq': '1 位开关：以太网接收队列支持多包步进缓冲（Striding RQ / Multi-Packet RQ，一个 WQE 接收多个小包极大降低 PCIe 描述符开销）。',
        'ipoib_enhanced_offloads': '1 位开关：支持增强型 IPoIB 硬件校验和/TSO/LRO 卸载。',
        'ipoib_basic_offloads': '1 位开关：支持基础 IPoIB 卸载。',
        'ib_striding_wq': '1 位开关：InfiniBand 接收队列支持 Striding RQ。',
        'repeated_block_disabled': '1 位标志：若为 `1` 表示禁用重复块模式 MKey。',
        'umr_modify_entity_size_disabled': '1 位标志：若为 `1` 表示禁止通过 UMR 修改实体块大小。',
        'umr_modify_atomic_disabled': '1 位标志：若为 `1` 表示禁止通过 UMR 动态修改 MKey 原子访问权限。',
        'umr_indirect_mkey_disabled': '1 位标志：若为 `1` 表示禁用 UMR 间接内存密钥构造。',
        'umr_fence': '2 位编码：UMR 操作与普通 RDMA WQE 之间支持的硬件栅栏强度级别。',
        'dc_req_sctr_data_cqe': '1 位开关：支持 DC 发起端将小响应载荷直接散射进 CQE（Scatter-to-CQE）省一次 DMA 写。',
        'dc_connect_qp': '1 位开关：支持 DC 发起队列（DCI）半连接模式。',
        'dc_cnak_trace': '1 位开关：支持追踪 DC 连接拒绝（CNAK）事件。',
        'drain_sigerr': '1 位开关：发生签名校验错误时支持自动排空后续 WQE。',
        'cmdif_checksum': '2 位编码：固件命令信箱校验和保护模式。',
        'sigerr_cqe': '1 位开关：签名校验失败时生成专用 SigErr CQE。',
        'wq_signature': '1 位开关：支持工作队列 WQE 签名校验（对应 [[doca_gpunetio_ib_mlx5_wqe_ctrl_seg]] 的 `signature` 字段）。',
        'sctr_data_cqe': '1 位开关：支持普通 QP 将极小接收载荷直接内联写进 64B/128B CQE 降低接收延迟！',
        'sho': '1 位开关：支持内核/虚拟化共享硬件对象特性。',
        'tph': '1 位开关：支持 PCIe TLP Processing Hints（定向缓存注入，提示 CPU LLC 预取热点数据）。',
        'rf': '1 位开关：支持接收侧流控（Receive Flow）扩展特性。',
        'dct': '1 位开关：支持动态连接目标端（DCT，详见 `MLX5_CMD_OP_CREATE_DCT`）。',
        'qos': '1 位开关：支持硬件 QoS 流量整形与调度树。',
        'eth_net_offloads': '1 位开关：支持标准以太网网络卸载（校验和、TSO、RSS 等）。',
        'roce': '1 位开关：芯片支持 RoCE（RDMA over Converged Ethernet，详见 [[mlx5_ifc_roce_cap_bits]]）。',
        'atomic': '1 位开关：芯片支持远程 RDMA 原子操作（详见 [[mlx5_ifc_atomic_caps_bits]]，GDAKI 跨机信号依赖此能力）。',
        'extended_retry_count': '1 位开关：支持更宽范围的传输重传计数。',

        # ⑤ CQ 高级特性、Core-Direct 与传输类型开关
        'cq_oi': '1 位开关：支持 CQ 溢出忽略模式（CQ Overrun Ignore —— 这正是 C23 [[doca_verbs_cq_attr.cq_overrun]] 设为 `IGNORE` 的硬件基础！）。',
        'cq_resize': '1 位开关：支持在运行期动态调整 CQ 容量大小。',
        'cq_moderation': '1 位开关：支持 CQ 中断合并节流（按包数与微秒周期批量触发中断）。',
        'cq_period_mode_modify': '1 位开关：支持动态切换 CQ 中断节流计时器的启动模式。',
        'cq_invalidate': '1 位开关：支持快速清空/失效 CQ。',
        'cq_eq_remap': '1 位开关：支持动态将 CQ 重新映射到不同的事件队列（EQ）与 CPU 核心。',
        'pg': '1 位开关：支持按需分页（On-Demand Paging / ODP）缺页中断处理。',
        'block_lb_mc': '1 位开关：支持阻止组播报文环回给发送者自身。',
        'exponential_backoff': '1 位开关：重传超时支持指数退避算法。',
        'scqe_break_moderation': '1 位开关：收到带 Solicited Event（SE）标记的报文时立刻打破中断节流、马上上报中断。',
        'cq_period_start_from_cqe': '1 位开关：CQ 中断节流周期支持从首条新 CQE 到达时刻开始计时。',
        'cd': '1 位开关：支持 ConnectX Core-Direct 硬件卸载（跨 QP 依赖编排与硬件集合通信，对应 [[doca_verbs_qp_init_attr.core_direct_master]]）。',
        'atm': '1 位开关：支持地址转换缓存管理（Address Translation Management）。',
        'apm': '1 位开关：支持 InfiniBand 自动路径迁移（Automatic Path Migration，主路径断链自动切备用路径）。',
        'vector_calc': '1 位开关：支持网卡硬件向量归约计算（SHARP / 在网归约卸载前身）。',
        'umr_ptr_rlkey': '1 位开关：允许 UMR 引用受限本地密钥（Reserved LKey）。',
        'imaicl': '1 位开关：支持基于立即数的访问控制检查。',
        'qp_packet_based': '1 位开关：支持按报文粒度（Packet-Based）推进的特殊 QP 模式。',
        'ipoib_enhanced_pkey_change': '1 位开关：支持 IPoIB 增强模式热变更 P_Key。',
        'initiator_src_dct_in_cqe': '1 位开关：在接收 CQE 中回填发起方源 DCT/QP 信息。',
        'qkv': '1 位开关：支持队列密钥校验（QKey Violation）统计。',
        'pkv': '1 位开关：支持分区密钥校验（PKey Violation）统计。',
        'set_deth_sqpn': '1 位开关：允许软件在 UD 报头（DETH）中显式覆盖源 QPN。',
        'rts2rts_primary_sl': '1 位开关：允许 QP 在 `RTS` 态动态修改主路径服务级别（SL）。',
        'initiator_src_dct': '1 位开关：支持在发起端配置源 DCT 参数。',
        'dc_v2': '1 位开关：支持第二代动态连接（DCv2）协议。',
        'xrc': '1 位开关：支持扩展可靠连接（XRC）传输类型。',
        'ud': '1 位开关：支持不可靠数据报（UD）传输类型。',
        'uc': '1 位开关：支持不可靠连接（UC）传输类型。',
        'rc': '1 位开关：支持可靠连接（RC）传输类型（被 C23 [[doca_verbs_device_attr.m_is_qp_rc_supported]] 直接读取，NCCL IB 与 GDAKI 均基于 RC QP！）。',

        # ⑥ UAR / BlueFlame / LAG / WQE 尺寸 / PD
        'uar_4k': '1 位开关：网卡支持 4KB 粒度的 UAR 门铃页映射（与标准 Linux 页大小匹配）。',
        'uar_sz': '6 位指数：总 UAR 空间大小编码（供驱动计算可分配的门铃页数量）。',
        'umem_uid_0': '1 位开关：允许全局默认隔离域（`uid=0`）创建和使用 UMEM 对象（C23 [[doca_verbs_umem]] 关键前提）。',
        'log_max_dc_cnak_qps': '5 位指数：支持 DC CNAK 跟踪的最大 QP 数对数。',
        'log_pg_sz': '8 位指数：网卡硬件支持的最小系统内存页大小对数（通常 `12` 即 4KB）。',
        'bf': '1 位开关：支持 BlueFlame（写合并快速推包/敲门铃，对应 [[doca_verbs_uar]] 的 `BLUEFLAME` 模式与 [[doca_gpu.support_bf_uar]]）。',
        'driver_version': '1 位开关：支持驱动向固件上报自身版本字符串。',
        'pad_tx_eth_packet': '1 位开关：以太网发包小于 60 字节时由硬件自动补零填充到最小帧长。',
        'query_driver_version': '1 位开关：支持从固件反查已登记的驱动版本。',
        'max_qp_retry_freq': '1 位开关：支持限制 QP 重传频率上限，避免拥塞雪崩。',
        'qp_by_name': '1 位开关：支持按命名机制跨进程/跨上下文查找共享 QP。',
        'mkey_by_name': '1 位开关：支持按命名机制跨进程共享 MKey。',
        'suspend_qp_uc': '1 位开关：支持暂停/恢复 UC QP（用于虚拟机热迁移）。',
        'suspend_qp_ud': '1 位开关：支持暂停/恢复 UD QP。',
        'suspend_qp_rc': '1 位开关：支持暂停/恢复 RC QP（热迁移冻结队列）。',
        'log_bf_reg_size': '5 位指数：单个 BlueFlame 门铃写合并寄存器的字节数对数（通常 `8` 或 `9`，即 256B/512B）。',
        'lag_dct': '2 位编码：双口链路聚合（LAG）下 DCT 的端口映射支持模式。',
        'lag_tx_port_affinity': '1 位开关：支持为单条 QP/SQ 显式指定 LAG 聚合组内的主发包物理端口。',
        'lag_master': '1 位开关：本功能实例可担任双口 LAG 聚合的主控端口。',
        'num_lag_ports': '4 位数量：单个 LAG 聚合组最多可捆绑的物理端口数（通常 2~4 个）。',
        'num_of_diagnostic_counters': '16 位数量：芯片提供的硬件诊断计数器总数。',
        'max_wqe_sz_sq': '16 位字节数：单条发送 WQE（SQ 描述符）允许的最大字节数（被 C23 [[doca_verbs_device_attr.m_max_sq_desc_size]] 直接读取，决定最大 SGE 数与内联载荷上限！）。',
        'max_wqe_sz_rq': '16 位字节数：单条接收 WQE（RQ 描述符）允许的最大字节数（被 C23 [[doca_verbs_device_attr.m_max_rq_desc_size]] 直接读取！）。',
        'max_flow_counter_31_16': '16 位高半部：芯片支持的最大硬件流计数器总数的高 16 比特（与后文 `max_flow_counter_15_0` 拼接成 32 位上限）。',
        'max_wqe_sz_sq_dc': '16 位字节数：DC 发起队列（DCI）单条发送 WQE 的最大字节数。',
        'max_qp_mcg': '25 位上限：单个组播组最多允许挂载的 QP 数量。',
        'mlnx_tag_ethertype': '16 位字段：Mellanox/NVIDIA 私有带内标签使用的以太网类型号。',
        'log_max_mcg': '8 位指数：整张网卡支持的最大硬件组播组总数对数。',
        'log_max_transport_domain': '5 位指数：最大传输域（Transport Domain）数量对数。',
        'log_max_pd': '5 位指数：最大保护域（PD）数量对数。',
        'log_max_xrcd': '5 位指数：最大 XRC 域（XRCD）数量对数。',

        # ⑦ 原生以太网队列与 Hairpin
        'nic_receive_steering_discard': '1 位开关：支持统计流表未命中或丢弃动作产生的丢包计数。',
        'receive_discard_vport_down': '1 位开关：支持统计因 vPort 关闭而丢弃的入站报文。',
        'transmit_discard_vport_down': '1 位开关：支持统计因 vPort 关闭而丢弃的出站报文。',
        'eq_overrun_count': '1 位开关：支持统计事件队列（EQ）溢出次数。',
        'nic_receive_steering_depth': '1 位开关：支持汇报流表查表深度统计。',
        'invalid_command_count': '1 位开关：支持统计发往固件的非法命令次数。',
        'quota_exceeded_count': '1 位开关：支持统计超过资源配额的失败次数。',
        'log_max_flow_counter_bulk': '8 位指数：单次批量分配硬件流计数器的最大批大小对数。',
        'max_flow_counter_15_0': '16 位低半部：硬件流计数器总上限的低 16 比特（与 `max_flow_counter_31_16` 拼接）。',
        'modify_tis': '1 位开关：支持动态修改 TIS 发送接口上下文。',
        'log_max_rq': '5 位指数：最大原生以太网接收队列（RQ）数量对数。',
        'log_max_sq': '5 位指数：最大原生以太网发送队列（SQ）数量对数。',
        'log_max_tir': '5 位指数：最大接收传输接口（TIR）数量对数。',
        'log_max_tis': '5 位指数：最大发送传输接口（TIS）数量对数。',
        'basic_cyclic_rcv_wqe': '1 位开关：支持基础循环接收 WQE（Cyclic RQ，无需软件反复重填固定缓冲的接收 WQE）。',
        'log_max_rmp': '5 位指数：最大接收内存池（RMP，即 [[doca_verbs_srq]] 底层对象）数量对数。',
        'log_max_rqt': '5 位指数：最大 RSS 间接表（RQT）数量对数。',
        'log_max_rqt_size': '5 位指数：单张 RQT 间接表的最大槽位数对数。',
        'log_max_tis_per_sq': '5 位指数：单个以太网 SQ 最多可绑定的 TIS 数量对数。',
        'ext_stride_num_range': '1 位开关：Striding WQ 支持扩展步进数范围（允许单个 WQE 包含更多步进块）。',
        'log_max_stride_sz_rq': '5 位指数：Striding RQ 单个步进块最大字节数对数。',
        'log_min_stride_sz_rq': '5 位指数：Striding RQ 单个步进块最小字节数对数。',
        'log_max_stride_sz_sq': '5 位指数：Striding SQ 单个步进块最大字节数对数。',
        'log_min_stride_sz_sq': '5 位指数：Striding SQ 单个步进块最小字节数对数。',
        'hairpin': '1 位开关：支持网卡芯片内部 Hairpin 零 PCIe 环回直转（入站包不经主机内存直接从片上缓冲发回出站队列）。',
        'log_max_hairpin_queues': '5 位指数：最大 Hairpin 内部直转队列数对数。',
        'log_max_hairpin_wq_data_sz': '5 位指数：单个 Hairpin 队列片上数据缓冲最大字节数对数。',
        'log_max_hairpin_num_packets': '5 位指数：单个 Hairpin 队列最大缓存报文数对数。',
        'log_max_wq_sz': '5 位指数：原生工作队列（WQ）最大深度对数。',
        'nic_vport_change_event': '1 位开关：支持 vPort 配置变更通知事件。',
        'disable_local_lb_uc': '1 位开关：支持关闭单播流量的片上本地环回。',
        'disable_local_lb_mc': '1 位开关：支持关闭组播流量的片上本地环回。',
        'log_min_hairpin_wq_data_sz': '5 位指数：单个 Hairpin 队列片上数据缓冲最小字节数对数。',
        'log_max_vlan_list': '5 位指数：单个 vPort 最多可配置的 VLAN 过滤表项数对数。',
        'log_max_current_mc_list': '5 位指数：单个 vPort 最多可配置的组播 MAC 过滤表项数对数。',
        'log_max_current_uc_list': '5 位指数：单个 vPort 最多可配置的单播 MAC 过滤表项数对数。',

        # ⑧ 通用对象、加密、时钟与 CAPI
        'general_obj_types': '64 位位图：声明芯片支持经 `MLX5_CMD_OP_CREATE_GENERAL_OBJECT`（`0xa00`）创建的通用扩展对象类型集合（如 Encryption Key、Parse Graph、Virtio 等）。',
        'steering_format_version': '4 位代际号：硬件流表 STE 格式版本（对应 [[mlx5_ifc_steering_format_version]]：`0`=CX-5，`1`=CX-6 DX+）。',
        'create_qp_start_hint': '24 位提示：创建 QP 时固件建议的起始队列号提示值。',
        'aes_xts': '1 位开关：网卡支持线速硬件 AES-XTS 存储/内存块加密卸载。',
        'crypto': '1 位开关：网卡具备片上通用密码学加速引擎（TLS / IPsec / MACsec 等）。',
        'max_num_eqs': '16 位数量：扩展版最大事件队列总数（突破旧 4 位 `log_max_eq` 的 16 个上限，供多核大服务器使用）。',
        'sigerr_domain_and_sig_type': '1 位开关：签名错误 CQE 支持细分错误域（Wire/Memory）与签名算法类型。',
        'log_max_l2_table': '5 位指数：片上 L2 MAC 转发表最大表项数对数。',
        'log_uar_page_sz': '16 位指数：单个 UAR 门铃页的字节大小对数（如 `12` 表示 4KB）。',
        'device_frequency_mhz': '32 位频率：网卡内部硬件时间戳自由运行计时器的时钟频率（单位 MHz）。',
        'device_frequency_khz': '32 位频率：网卡内部硬件时间戳时钟的更高精度频率（单位 kHz），用于把 CQE 硬件时间戳换算为纳秒！',
        'capi': '1 位开关：支持 Coherent Accelerator Processor Interface（IBM POWER 一致性互联接口）。',
        'create_pec': '1 位开关：支持创建 CAPI 进程元素上下文（PEC）。',
        'nvmf_target_offload': '1 位开关：支持 NVMe-oF（NVMe over Fabrics）目标端硬件零 CPU 卸载。',
        'capi_invalidate': '1 位开关：支持 CAPI 地址转换失效指令。',
        'log_max_pasid': '5 位指数：支持 PCIe 进程地址空间 ID（PASID / SVA 共享虚拟内存）的最大数量对数。',

        # ⑨ Flex Parser / 原子尺寸 / CQE 压缩 / Tag Matching
        'num_of_uars_per_page': '32 位数量：每个系统物理内存页内打包容纳的 UAR 逻辑实例个数（在 64KB 页系统上，一页可切出多个 4KB UAR）。',
        'flex_parser_protocols': '32 位位图：已启用的 Flex Parser 可编程解析协议掩码（详见 `匿名枚举@mlx5_ifc.h:813`）。',
        'flex_parser_header_modify': '1 位开关：允许报文头改写引擎直接修改 Flex Parser 解析出的自定义字段。',
        'log_max_guaranteed_connections': '5 位指数：硬件保障并发连接数对数。',
        'log_max_dct_connections': '5 位指数：单个网卡支持的并发动态连接（DCT）上限对数。',
        'log_max_atomic_size_qp': '8 位指数：普通 QP（RC/XRC）单次原子操作支持的最大字节数对数（如 `3` 表示 8 字节）。',
        'log_max_atomic_size_dc': '8 位指数：DC 传输单次原子操作支持的最大字节数对数。',
        'mini_cqe_resp_stride_index': '1 位开关：压缩型 Mini-CQE 响应端支持携带 Striding RQ 步进索引。',
        'cqe_128_always': '1 位开关：芯片总是强制使用 128 字节 CQE（而非默认 64 字节 [[doca_gpunetio_ib_mlx5_cqe64]]）。',
        'cqe_compression_128b': '1 位开关：支持 128 字节格式下的 CQE 压缩（把多条相邻完成回执压缩进一条以节省 PCIe 带宽）。',
        'cqe_compression': '1 位开关：支持 64 字节格式下的 CQE 压缩。',
        'cqe_compression_timeout': '16 位周期：CQE 压缩汇聚的最长等待超时值（避免低吞吐时延迟飙升）。',
        'cqe_compression_max_num': '16 位上限：单次压缩会话最多可合并的 Mini-CQE 条目数。',
        'flex_parser_id_gtpu_dw_0': '4 位 ID：Flex Parser 分配给 `gtpu_dw_0` 字段的硬件采样器编号。',
        'log_max_tm_offloaded_op_size': '4 位指数：硬件标签匹配（Tag Matching）卸载支持的单次操作最大字节数对数。',
        'tag_matching': '1 位开关：支持 MPI/RDMA 硬件标签匹配卸载（对应 C23 [[doca_gpunetio_ib_mlx5_tm_cqe]] / [[doca_gpunetio_ib_ibv_tmh]]）。',
        'rndv_offload_rc': '1 位开关：支持 RC 模式下的大消息 Rendezvous 硬件卸载（网卡自动发起 RDMA Read 拉数据无需主机介入）。',
        'rndv_offload_dc': '1 位开关：支持 DC 模式下的 Rendezvous 硬件卸载。',
        'log_tag_matching_list_sz': '5 位指数：硬件标签匹配队列（TM List）允许挂起的最大匹配项数对数。',
        'log_max_xrq': '5 位指数：最大扩展接收队列（XRQ）数量对数。',

        # ⑩ vPort 归属、SF、Flex Parser ID 与 Match Definer
        'affiliate_nic_vport_criteria': '8 位编码：多口/双主机环境下绑定附属 NIC vPort 的选择准则。',
        'native_port_num': '8 位端口号：本功能实例对应的原生芯片物理端口号。',
        'num_vhca_ports': '8 位数量：分配给本 VHCA 的逻辑端口总数。',
        'flex_parser_id_gtpu_teid': '4 位 ID：Flex Parser 分配给 GTP-U TEID 的采样器编号。',
        'trusted_vnic_vhca': '1 位开关：标识本 VHCA 是否被 E-Switch 授予受信任虚拟网卡权限（可调整混杂/流表等特权）。',
        'sw_owner_id': '1 位开关：支持软件自定义 `sw_owner_id` 标识不同流表所有者。',
        'reserve_not_to_use': '1 位硬件废弃保留位（ConnectX PRM 明确标注禁止软件使用）。',
        'sf': '1 位开关：芯片支持可扩展子功能（SubFunction, SF —— 比传统 SR-IOV VF 更轻量的动态虚拟网卡切片，常用于云原生容器/DPU）。',
        'flex_parser_id_geneve_opt_0': '4 位 ID：Flex Parser 分配给 Geneve 选项 0 的采样器编号。',
        'flex_parser_id_icmp_dw1': '4 位 ID：Flex Parser 分配给 IPv4 ICMP 双字 1 的采样器编号。',
        'flex_parser_id_icmp_dw0': '4 位 ID：Flex Parser 分配给 IPv4 ICMP 双字 0 的采样器编号。',
        'flex_parser_id_icmpv6_dw1': '4 位 ID：Flex Parser 分配给 ICMPv6 双字 1 的采样器编号。',
        'flex_parser_id_icmpv6_dw0': '4 位 ID：Flex Parser 分配给 ICMPv6 双字 0 的采样器编号。',
        'flex_parser_id_outer_first_mpls_over_gre': '4 位 ID：Flex Parser 分配给 MPLS-over-GRE 外层首标签的采样器编号。',
        'flex_parser_id_outer_first_mpls_over_udp_label': '4 位 ID：Flex Parser 分配给 MPLS-over-UDP 外层首标签的采样器编号。',
        'flex_parser_id_gtpu_dw_2': '4 位 ID：Flex Parser 分配给 GTP-U 双字 2 的采样器编号。',
        'flex_parser_id_gtpu_first_ext_dw_0': '4 位 ID：Flex Parser 分配给 GTP-U 首个扩展头双字 0 的采样器编号。',
        'dma_mmo_qp': '1 位开关：支持通过普通 QP（而不仅是专用 SQ）提交片上 DMA MMO 内存拷贝/搬运任务。',
        'match_definer_format_supported': '64 位位图：声明芯片支持的可编程硬件匹配定义器（Match Definer）格式版本集合，用于新一代超高速硬件流表。',
    },
)
