# -*- coding: utf-8 -*-
"""第 26 批次（b23_mlx5ifc_2）：C24 第 2/4 批 —— 能力查询信箱、MKey 上下文与 STE v0/v1 流表规则（mlx5_ifc.h 第 1270~2542 行）

覆盖范围：
  起点 [tid 1262] mlx5_ifc_header_modify_cap_properties_bits (mlx5_ifc.h:1270)
  终点 [tid 1334] mlx5_ifc_ste_gre_v1_bits (mlx5_ifc.h:2524)
  单文件 mlx5_ifc.h 中前段，共 72 个类型（0 个 copyOf）、853 个成员键（其中 162 个 reserved_at_* 自动 auto，本文件补齐全部 691 个有效成员；CHAPTER_INTRO['C24'] 已在 b23_mlx5ifc_1.py 中完成，此处不重复写）。
"""

N = {}

# =====================================================================
# 第一部分：扩展 HCA 能力子表与 QUERY_HCA_CAP 统一信箱（tid 1262~1279）
# =====================================================================

N[1262] = dict(
    expect='mlx5_ifc_header_modify_cap_properties_bits',
    zh='硬件报文头改写（Header Modify）支持字段能力表',
    brief='汇报网卡硬件流表在执行 `SET`（覆写）、`ADD`（加减）与 `COPY`（拷贝）三类报文头改写动作时，具体允许修改哪些协议字段（如改 MAC、改 IP/NAT、减 TTL、改 DSCP 或写入元数据寄存器）！',
    what=(
        '内嵌在 [[mlx5_ifc_flow_table_nic_cap_bits]] 的接收侧（`header_modify_nic_receive`）与发送侧（`header_modify_nic_transmit`）中：'
        '其中 `set` 和 `add` 复用第一批的 87 项位图 [[mlx5_ifc_flow_table_fields_supported_bits]]，而 `copy` 则用 256 位数组标注支持跨字段拷贝的源/目的组合。'
    ),
    life='由 `QUERY_HCA_CAP`（NIC Flow Table 能力）只读返回。',
    m={
        'set_action_field_support': '内嵌 [[mlx5_ifc_flow_table_fields_supported_bits]]：逐位标明哪些报文字段支持硬件 `SET` 直接赋值改写。',
        'add_action_field_support': '内嵌 [[mlx5_ifc_flow_table_fields_supported_bits]]：逐位标明哪些报文字段支持硬件 `ADD` 增量加减（例如 IPv4 TTL 减 1、序列号偏移调整）。',
        'copy_action_field_support': '8 组 32 位位图（共 256 位）：标明硬件 `COPY` 动作支持在哪些报文字段与元数据寄存器之间做直接拷贝。',
    },
)

N[1263] = dict(
    expect='mlx5_ifc_flow_table_fields_supported_2_bits',
    zh='硬件流表第二扩展匹配字段位图（校验和与 PSP 状态位）',
    brief='对第一批 [[mlx5_ifc_flow_table_fields_supported_bits]] 的补充位图：专门声明流表是否支持按网卡硬件解析结果（外/内层 L3/L4 头部合法、IPv4/L4 校验和正确）以及 PSP 安全协议头进行匹配！',
    what=(
        '与主字段位图一样，在 [[mlx5_ifc_flow_table_nic_cap_bits]] 中每个流表域成对出现两次（`ft_field_support_2_*` 表示精确匹配支持，`ft_field_bitmask_support_2_*` 表示掩码匹配支持）。'
    ),
    life='内嵌于 [[mlx5_ifc_flow_table_nic_cap_bits]]，由 `QUERY_HCA_CAP` 只读返回。',
    m={
        'inner_l3_ok': '1 位开关：支持匹配隧道内层 L3 头部硬件解析合法标志。',
        'inner_l4_ok': '1 位开关：支持匹配隧道内层 L4 头部硬件解析合法标志。',
        'outer_l3_ok': '1 位开关：支持匹配外层 L3 头部硬件解析合法标志。',
        'outer_l4_ok': '1 位开关：支持匹配外层 L4 头部硬件解析合法标志。',
        'psp_header': '1 位开关：支持匹配 PSP（Google/数据中心 L4 加密隧道协议）报头字段。',
        'inner_ipv4_checksum_ok': '1 位开关：支持匹配内层 IPv4 头部校验和验证通过标志。',
        'inner_l4_checksum_ok': '1 位开关：支持匹配内层 TCP/UDP 校验和验证通过标志。',
        'outer_ipv4_checksum_ok': '1 位开关：支持匹配外层 IPv4 头部校验和验证通过标志。',
        'outer_l4_checksum_ok': '1 位开关：支持匹配外层 TCP/UDP 校验和验证通过标志。',
    },
)

N[1264] = dict(
    expect='mlx5_ifc_flow_table_nic_cap_bits',
    zh='NIC 侧硬件流表总能力表（`MLX5_SET_HCA_CAP_OP_MOD_NIC_FLOW_TABLE`）',
    brief='汇总网卡 NIC 侧全部 6 个流表域（普通收/发、RDMA 收/发、抓包 Sniffer 收/发）的能力配额、字段支持位图、报文头改写属性以及软件直控流表（SW Steering）的默认丢弃/放行 ICM 终点地址！',
    what=(
        '当通过 [[mlx5_ifc_query_hca_cap_in_bits]] 查询 NIC 流表能力时，固件会把结果填进 [[mlx5_ifc_hca_cap_union_bits.flow_table_nic_cap]]。\n'
        '注意这里把 **普通以太网流量（`nic_receive`/`nic_transmit`）**、**RDMA/RoCE 流量（`*_rdma`）** 和 **镜像抓包流量（`*_sniffer`）** 拆成 6 个独立域分别汇报，同时给出软件流表末尾必须跳转的 3 个内置 ICM 锚点（RX Drop / TX Drop / TX Allow）。'
    ),
    life='作为 [[mlx5_ifc_hca_cap_union_bits.flow_table_nic_cap]] 由 `QUERY_HCA_CAP` 返回。',
    sections={
        'nic_rx_multi_path_tirs': '① 全局多路径、重封装与查表深度上限',
        'flow_table_properties_nic_receive': '② 六大流表域基础属性与配额（RX/TX × 普通/RDMA/Sniffer）',
        'header_modify_nic_receive': '③ 接收/发送报文头改写能力与第二扩展字段支持位图',
        'sw_steering_nic_rx_action_drop_icm_address': '④ SW Steering 内置默认动作 ICM 硬件地址',
    },
    m={
        # ① 全局上限
        'nic_rx_multi_path_tirs': '1 位开关：允许在 NIC RX 域构建多路径 TIR 转发目标。',
        'nic_rx_multi_path_tirs_fts': '1 位开关：允许在 NIC RX 域串联多路径流表与多路径 TIR。',
        'allow_sniffer_and_nic_rx_shared_tir': '1 位开关：允许镜像抓包（Sniffer）与普通 NIC RX 共享同一个 TIR 接收目标。',
        'nic_rx_flow_tag_multipath_en': '1 位开关：多路径流表命中时支持保留并透传 `flow_tag` 标签。',
        'nic_receive_max_steering_depth': '8 位深度：入站报文最多允许连续经过的硬件流表跳转次数上限。',
        'encap_general_header': '1 位开关：支持通用自定义隧道头封装（不仅限于固定 VXLAN/GRE 模板）。',
        'log_max_packet_reformat_context': '5 位指数：最多可分配的报文重封装上下文（Packet Reformat Context）总数对数。',
        'max_encap_header_size': '10 位字节数：单次硬件封装允许添加的最大隧道头字节长度。',
        # ② 六大流表域
        'flow_table_properties_nic_receive': 'NIC 普通接收域（`FS_FT_NIC_RX`）流表能力布局（[[mlx5_ifc_flow_table_prop_layout_bits]]）。',
        'flow_table_properties_nic_receive_rdma': 'RDMA 接收域流表能力布局（可按 RoCE BTH `dest_qp` 等字段拦截/导流 RDMA 入站包）。',
        'flow_table_properties_nic_receive_sniffer': '接收方向抓包镜像域（`FS_FT_SNIFFER_RX`）流表能力布局。',
        'flow_table_properties_nic_transmit': 'NIC 普通发送域（`FS_FT_NIC_TX`）流表能力布局。',
        'flow_table_properties_nic_transmit_rdma': 'RDMA 发送域流表能力布局（用于出站 RDMA 报文统计或策略控制）。',
        'flow_table_properties_nic_transmit_sniffer': '发送方向抓包镜像域（`FS_FT_SNIFFER_TX`）流表能力布局。',
        # ③ 改写与扩展字段
        'header_modify_nic_receive': 'NIC 接收侧报文头改写支持表（[[mlx5_ifc_header_modify_cap_properties_bits]]）。',
        'ft_field_support_2_nic_receive': 'NIC 普通接收域第二扩展字段精确匹配支持位图（[[mlx5_ifc_flow_table_fields_supported_2_bits]]）。',
        'ft_field_bitmask_support_2_nic_receive': 'NIC 普通接收域第二扩展字段掩码匹配支持位图。',
        'ft_field_support_2_nic_receive_rdma': 'RDMA 接收域第二扩展字段精确匹配支持位图。',
        'ft_field_bitmask_support_2_nic_receive_rdma': 'RDMA 接收域第二扩展字段掩码匹配支持位图。',
        'ft_field_support_2_nic_receive_sniffer': '接收抓包域第二扩展字段精确匹配支持位图。',
        'ft_field_bitmask_support_2_nic_receive_sniffer': '接收抓包域第二扩展字段掩码匹配支持位图。',
        'ft_field_support_2_nic_transmit': 'NIC 普通发送域第二扩展字段精确匹配支持位图。',
        'ft_field_bitmask_support_2_nic_transmit': 'NIC 普通发送域第二扩展字段掩码匹配支持位图。',
        'ft_field_support_2_nic_transmit_rdma': 'RDMA 发送域第二扩展字段精确匹配支持位图。',
        'ft_field_bitmask_support_2_nic_transmit_rdma': 'RDMA 发送域第二扩展字段掩码匹配支持位图。',
        'ft_field_support_2_nic_transmit_sniffer': '发送抓包域第二扩展字段精确匹配支持位图。',
        'ft_field_bitmask_support_2_nic_transmit_sniffer': '发送抓包域第二扩展字段掩码匹配支持位图。',
        'header_modify_nic_transmit': 'NIC 发送侧报文头改写支持表（[[mlx5_ifc_header_modify_cap_properties_bits]]）。',
        # ④ SW Steering 内置地址
        'sw_steering_nic_rx_action_drop_icm_address': '64 位硬件 ICM 地址：SW Steering 接收流表中实现“丢弃报文（DROP）”动作的固定跳转目标地址。',
        'sw_steering_nic_tx_action_drop_icm_address': '64 位硬件 ICM 地址：SW Steering 发送流表中实现“丢弃报文（DROP）”动作的固定跳转目标地址。',
        'sw_steering_nic_tx_action_allow_icm_address': '64 位硬件 ICM 地址：SW Steering 发送流表中实现“放行发往网口（ALLOW）”动作的固定跳转目标地址。',
    },
)

N[1265] = dict(
    expect='mlx5_ifc_flow_table_eswitch_cap_bits',
    zh='E-Switch 虚拟交换机流表总能力表',
    brief='汇报片上 E-Switch（用于 SR-IOV VF / 子功能 SF 间硬件交换）的 FDB 转发表、入向/出向 ACL 流表能力，以及 SW Steering FDB 丢弃和上行物理口（Uplink）的内置 ICM 地址。',
    what='主要面向云虚拟化与 DPU（BlueField）OVS 硬件卸载场景，让交换机流表直接在网卡硬件芯片内完成 VF/SF/物理口之间的线速转发。',
    life='作为 [[mlx5_ifc_hca_cap_union_bits.flow_table_eswitch_cap]] 由 `QUERY_HCA_CAP` 返回。',
    m={
        'fdb_multi_path_to_table': '1 位开关：允许 E-Switch FDB（转发表）规则使用多路径跳往后续流表。',
        'flow_table_properties_nic_esw_fdb': 'E-Switch FDB 转发域（`FS_FT_FDB`）流表能力布局（[[mlx5_ifc_flow_table_prop_layout_bits]]）。',
        'flow_table_properties_esw_acl_ingress': 'E-Switch vPort 入向 ACL 域（`FS_FT_ESW_INGRESS_ACL`）流表能力布局。',
        'flow_table_properties_esw_acl_egress': 'E-Switch vPort 出向 ACL 域（`FS_FT_ESW_EGRESS_ACL`）流表能力布局。',
        'sw_steering_fdb_action_drop_icm_address_rx': '64 位硬件 ICM 地址：FDB 接收侧流表执行丢包（DROP）的固定跳转地址。',
        'sw_steering_fdb_action_drop_icm_address_tx': '64 位硬件 ICM 地址：FDB 发送侧流表执行丢包（DROP）的固定跳转地址。',
        'sw_steering_uplink_icm_address_rx': '64 位硬件 ICM 地址：FDB 接收侧指向物理上行口（Uplink）的默认 ICM 锚点地址。',
        'sw_steering_uplink_icm_address_tx': '64 位硬件 ICM 地址：FDB 发送侧指向物理上行口（Uplink）的默认 ICM 锚点地址。',
    },
)

N[1266] = dict(
    expect='mlx5_ifc_odp_per_transport_service_cap_bits',
    zh='单传输类型按需分页（ODP）操作支持位图',
    brief='对某一种传输服务（RC / UC / UD / XRC / DC），逐项指明哪些 RDMA 原语允许访问未提前锁页的 ODP（On-Demand Paging）内存区域！',
    what='开启 ODP 后网卡遇到未映射的虚拟页会通过缺页中断通知主机按需补页，不再需要注册 MR 时把海量物理内存一次性 Pin 死。本结构作为子块重复内嵌在 [[mlx5_ifc_odp_cap_bits]] 中。',
    life='内嵌于 [[mlx5_ifc_odp_cap_bits]]。',
    m={
        'send': '1 位开关：该传输类型支持在 `RDMA SEND` 发送操作中使用 ODP 内存。',
        'receive': '1 位开关：该传输类型支持在普通接收队列（RQ）接收操作中使用 ODP 内存。',
        'write': '1 位开关：该传输类型支持在单边 `RDMA WRITE` 操作中使用 ODP 内存。',
        'read': '1 位开关：该传输类型支持在单边 `RDMA READ` 操作中使用 ODP 内存。',
        'atomic': '1 位开关：该传输类型支持在远程原子（FAA/CAS）操作中使用 ODP 内存。',
        'srq_receive': '1 位开关：该传输类型支持在共享接收队列（SRQ）接收操作中使用 ODP 内存。',
    },
)

N[1267] = dict(
    expect='mlx5_ifc_odp_cap_bits',
    zh='ConnectX 按需分页（ODP）总能力表（`MLX5_CAP_ODP`）',
    brief='汇总网卡在 RC、UC、UD、XRC、DC 五大传输服务以及签名校验（`sig`）上的按需分页（ODP）硬件支持矩阵，对应 [[ibv_access_flags]] 的 `IBV_ACCESS_ON_DEMAND`。',
    what='传统 GPUDirect RDMA / GDAKI 均使用常驻 Pin 内存（或 `dma-buf`）以追求极致稳定低延迟；ODP 主要用于主机大内存注册或隐式全地址空间注册场景。',
    life='作为 [[mlx5_ifc_hca_cap_union_bits.odp_cap]] 由 `QUERY_HCA_CAP(ODP)` 返回。',
    m={
        'sig': '1 位开关：支持在硬件数据完整性签名（T10-DIF/CRC）场景下结合 ODP 使用。',
        'rc_odp_caps': '可靠连接（RC）传输的 ODP 操作支持位图（[[mlx5_ifc_odp_per_transport_service_cap_bits]]）。',
        'uc_odp_caps': '不可靠连接（UC）传输的 ODP 操作支持位图。',
        'ud_odp_caps': '不可靠数据报（UD）传输的 ODP 操作支持位图。',
        'xrc_odp_caps': '扩展可靠连接（XRC）传输的 ODP 操作支持位图。',
        'dc_odp_caps': '动态连接（DC）传输的 ODP 操作支持位图。',
    },
)

N[1268] = dict(
    expect='mlx5_ifc_e_switch_cap_bits',
    zh='E-Switch 子功能（SubFunction）配额能力表',
    brief='汇报片上 E-Switch 允许挂载的可扩展子功能（SF）最大数量与起始编号基址，与 [[mlx5_ifc_cmd_hca_cap_bits.sf]] 配套使用。',
    what='SubFunction（SF）是比 SR-IOV VF 更灵活的虚拟网卡切分技术，可在同一 PCIe 功能上按需动态创建成百上千个独立网络/RDMA 实例。',
    life='作为 [[mlx5_ifc_hca_cap_union_bits.e_switch_cap]] 由 `QUERY_HCA_CAP` 返回。',
    m={
        'log_max_esw_sf': '5 位指数：E-Switch 最多可支持的 SubFunction（SF）实例数量对数（`2 的 N 次方`）。',
        'esw_sf_base_id': '16 位基址：本 E-Switch 分配给下属 SF 的起始 vPort 编号基准。',
    },
)

N[1269] = dict(
    expect='匿名枚举@mlx5_ifc.h:1430',
    zh='QoS 硬件调度元素类型能力掩码',
    brief='对应 [[mlx5_ifc_qos_cap_bits.nic_element_type]] 的位掩码常量，指示硬件 QoS 调度树支持创建哪些类型的调度节点（仲裁器 TSAR 或队列组）。',
    what='配合 `MLX5_CMD_OP_CREATE_SCHEDULING_ELEMENT` 构建多层带宽分配/限速调度树。',
    life='QoS 能力查询解析常量。',
    m={
        'ELEMENT_TYPE_CAP_MASK_TASR': '第 0 位（`1 左移 0`）：支持创建传输调度仲裁器节点（TSAR，源码拼作 `TASR`）。',
        'ELEMENT_TYPE_CAP_MASK_QUEUE_GROUP': '第 4 位（`1 左移 4`）：支持创建队列组（Queue Group）叶子调度节点。',
    },
)

N[1270] = dict(
    expect='匿名枚举@mlx5_ifc.h:1435',
    zh='QoS 仲裁器（TSAR）调度算法能力掩码',
    brief='对应 [[mlx5_ifc_qos_cap_bits.nic_tsar_type]] 的位掩码常量，声明仲裁器节点是否支持加权赤字轮询（DWRR）调度算法。',
    what='DWRR（Deficit Weighted Round Robin）允许按权重在不同发送队列或租户之间公平分配出站带宽。',
    life='QoS 能力查询解析常量。',
    m={
        'TSAR_TYPE_CAP_MASK_DWRR': '第 0 位（`1 左移 0`）：支持 DWRR（Deficit Weighted Round Robin）加权公平调度。',
    },
)

N[1271] = dict(
    expect='mlx5_ifc_qos_cap_bits',
    zh='ConnectX 硬件 QoS 流量调度与限速能力表',
    brief='汇报网卡对发送队列（SQ）和 QP 粒度的硬件调度、按权重共享带宽（`nic_bw_share`）以及绝对速率整形（`nic_rate_limit`）支持情况。',
    what='多租户 AI 集群中常借助硬件 QoS 给不同任务/租户的 QP 设定带宽上限或权重，防止单条大流打爆链路干扰其他训练任务。',
    life='作为 [[mlx5_ifc_hca_cap_union_bits.qos_caps]] 由 `QUERY_HCA_CAP(QOS)` 返回。',
    m={
        'nic_sq_scheduling': '1 位开关：支持把原生以太网发送队列（SQ）接入硬件 QoS 调度树。',
        'nic_bw_share': '1 位开关：支持按相对权重比例分配出站带宽。',
        'nic_rate_limit': '1 位开关：支持为队列/节点配置最大发送速率硬上限（Rate Limiting）。',
        'nic_qp_scheduling': '1 位开关：支持把 RDMA QP 直接接入硬件 QoS 调度树进行限速或权重隔离。',
        'nic_element_type': '16 位位图：支持的调度树节点类型集合（详见 `匿名枚举@mlx5_ifc.h:1430`）。',
        'nic_tsar_type': '16 位位图：支持的 TSAR 仲裁器调度算法集合（详见 `匿名枚举@mlx5_ifc.h:1435`）。',
    },
)

N[1272] = dict(
    expect='mlx5_ifc_cmd_hca_cap_2_bits',
    zh='ConnectX 第二扩展通用能力表（`GENERAL_DEVICE_CAP_2`）',
    brief='当主能力表 [[mlx5_ifc_cmd_hca_cap_bits.hca_cap_2]] 为 `1` 时可用：用于承载较新世代 ConnectX 芯片新增的通用扩展能力（当前头文件收录保留 QPN 分配粒度 `log_reserved_qpn_granularity`）。',
    what='由于初代 `cmd_hca_cap` 位域空间（256 字节）已趋近填满，NVIDIA 推出了 `HCA_CAP_2` 作为第二张扩展能力表，此处按需保留了预留 QPN 分配粒度的位偏移定义。',
    life='作为 [[mlx5_ifc_hca_cap_union_bits.cmd_hca_cap_2]] 由 `QUERY_HCA_CAP` 返回。',
    m={
        'log_reserved_qpn_granularity': '5 位指数：批量预留硬件 QPN 编号段时的最小分配粒度对数（`2 的 N 次方` 个连续 QPN）。',
    },
)

N[1273] = dict(
    expect='匿名枚举@mlx5_ifc.h:1468',
    zh='硬件加密密钥封装导入方式常量',
    brief='对应 [[mlx5_ifc_crypto_caps_bits.wrapped_import_method]] 的常量值：`0x4` 表示支持采用 AES Key Wrap 加密封装方式安全导入数据加密密钥（DEK）。',
    what='用于网卡片上密码学加速引擎的安全密钥灌装协议协商。',
    life='加密能力查询解析常量。',
    m={
        'MLX5_CRYPTO_CAPS_WRAPPED_IMPORT_METHOD_AES': '`0x4`：支持 AES Key Wrap 加密封装导入方法。',
    },
)

N[1274] = dict(
    expect='mlx5_ifc_crypto_caps_bits',
    zh='ConnectX 片上硬件密码学引擎能力表（`MLX5_CAP_CRYPTO`）',
    brief='当 [[mlx5_ifc_cmd_hca_cap_bits.crypto]] 为 `1` 时可用：汇报片上密码学模块的运行状态、密钥封装导入方式、DEK/KEK/凭证最大容量以及开机自检结果。',
    what='支撑 ConnectX-6 DX / ConnectX-7 线速 AES-XTS 磁盘加密、TLS/IPsec/MACsec 硬件卸载时的密钥槽位管理。',
    life='作为 [[mlx5_ifc_hca_cap_union_bits.crypto_caps]] 由 `QUERY_HCA_CAP(CRYPTO)` 返回。',
    m={
        'wrapped_crypto_operational': '1 位标志：加密模块已处于正式运行态（Operational，支持加密封装密钥导入）。',
        'wrapped_crypto_going_to_commissioning': '1 位标志：加密模块正处于过渡到初始化调试（Commissioning）的状态。',
        'wrapped_import_method': '8 位位图：支持的密钥封装导入算法集合（参见 `匿名枚举@mlx5_ifc.h:1468`）。',
        'log_max_num_deks': '5 位指数：芯片最多可同时托管的数据加密密钥（DEK）数量对数。',
        'log_max_num_import_keks': '5 位指数：芯片最多可保存的导入密钥加密密钥（Import KEK）数量对数。',
        'log_max_num_creds': '5 位指数：芯片最多可保存的安全凭证（Credential）数量对数。',
        'failed_selftests': '16 位位图：芯片密码学引擎上电自检（FIPS Self-Test）失败项掩码（全 `0` 表示全部通过）。',
        'num_nv_import_keks': '8 位数量：非易失存储中已持久化的 Import KEK 数量。',
        'num_nv_credentials': '8 位数量：非易失存储中已持久化的安全凭证数量。',
    },
)

N[1275] = dict(
    expect='mlx5_ifc_hca_cap_union_bits',
    zh='`QUERY_HCA_CAP` 11 路硬件能力联合体（统一 4KB 载荷槽）',
    brief='内嵌在 [[mlx5_ifc_query_hca_cap_out_bits.capability]] 中的总联合体：根据请求 `op_mod` 指定的类别，同一块 4096 字节（`0x8000` 比特）返回载荷会被解释成通用能力 `cmd_hca_cap`、RoCE 能力 `roce_caps`、原子能力 `atomic_caps` 等 11 种具体能力表之一！',
    what=(
        '在 C23 [[doca_verbs_device_attr.query_caps]] 里，你会看到两条经典调用：\n'
        '- `DEVX_GET(query_hca_cap_out, out, capability.cmd_hca_cap.max_wqe_sz_sq)`\n'
        '- `DEVX_GET(query_hca_cap_out, out, capability.roce_caps.r_roce_min_src_udp_port)`\n'
        '它们能无缝复用同一个 `query_hca_cap_out` 模板，全靠这个联合体把 11 张能力表叠放在同一个起始偏移上！'
    ),
    life='内嵌于 [[mlx5_ifc_query_hca_cap_out_bits.capability]]。',
    m={
        'atomic_caps': '原子操作能力分支（[[mlx5_ifc_atomic_caps_bits]]）。',
        'cmd_hca_cap': '通用设备核心能力总表分支（[[mlx5_ifc_cmd_hca_cap_bits]]，C23 必读）。',
        'flow_table_nic_cap': 'NIC 侧硬件流表总能力分支（[[mlx5_ifc_flow_table_nic_cap_bits]]）。',
        'flow_table_eswitch_cap': 'E-Switch 流表能力分支（[[mlx5_ifc_flow_table_eswitch_cap_bits]]）。',
        'e_switch_cap': 'E-Switch 子功能（SF）能力分支（[[mlx5_ifc_e_switch_cap_bits]]）。',
        'device_mem_cap': '片上内存 MEMIC 与 SW ICM 能力分支（[[mlx5_ifc_device_mem_cap_bits]]）。',
        'odp_cap': '按需分页（ODP）能力分支（[[mlx5_ifc_odp_cap_bits]]）。',
        'roce_caps': 'RoCE 协议能力分支（[[mlx5_ifc_roce_cap_bits]]，C23 必读）。',
        'qos_caps': '硬件 QoS 流量调度能力分支（[[mlx5_ifc_qos_cap_bits]]）。',
        'cmd_hca_cap_2': '第二扩展通用能力分支（[[mlx5_ifc_cmd_hca_cap_2_bits]]）。',
        'crypto_caps': '片上密码学加速能力分支（[[mlx5_ifc_crypto_caps_bits]]）。',
    },
)

N[1276] = dict(
    expect='mlx5_ifc_query_hca_cap_out_bits',
    zh='查询 HCA 能力命令输出信箱（`QUERY_HCA_CAP_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_HCA_CAP`（`0x100`）的标准返回信箱：前 16 字节为状态码与诊断码，紧随其后的 4KB 联合体 `capability` 即固件填好的网卡硬件能力表！',
    what='C23 [[doca_verbs_device_attr.query_caps]] 在栈上分配 `uint32_t out[MLX5_ST_SZ_DW(query_hca_cap_out)]` 传给 `mlx5dv_devx_general_cmd()`，命令成功返回后直接按 `capability.cmd_hca_cap.*` 或 `capability.roce_caps.*` 读取芯片参数！',
    life='作为 `QUERY_HCA_CAP` 固件命令的输出缓冲区标尺。',
    m={
        'status': '8 位固件命令返回状态码（`0` 表示 `MLX5_CMD_STAT_OK`）。',
        'syndrome': '32 位固件错误诊断码（仅当 `status != 0` 时有效）。',
        'capability': '4KB 能力联合体载荷（[[mlx5_ifc_hca_cap_union_bits]]），具体有效分支取决于请求 `op_mod` 中选定的能力类别。',
    },
)

N[1277] = dict(
    expect='mlx5_ifc_query_hca_cap_in_bits',
    zh='查询 HCA 能力命令输入信箱（QUERY_HCA_CAP_IN）',
    key=True,
    brief='向 ConnectX 固件发送 `MLX5_CMD_OP_QUERY_HCA_CAP`（`0x100`）时的 16 字节输入请求包：通过 `op_mod` 组合“能力类别 + 最大/当前模式（[[mlx5_cap_mode]]）”来点菜查询所需的能力表！',
    what=(
        '在 C23 [[doca_verbs_device_attr.query_caps]] 中，每次查询都按这三步填表：\n'
        '1. `opcode` 填 `MLX5_CMD_OP_QUERY_HCA_CAP`（`0x100`）；\n'
        '2. `op_mod` 填 `GET_CUR | MLX5_SET_HCA_CAP_OP_MOD_GENERAL_DEVICE`（或 `_ROCE`）；\n'
        '3. 提交给 `mlx5dv_devx_general_cmd()`，由固件将结果写回 [[mlx5_ifc_query_hca_cap_out_bits]]！'
    ),
    life='作为 `QUERY_HCA_CAP` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位固件命令操作码，固定填 `MLX5_CMD_OP_QUERY_HCA_CAP`（`0x100`）。',
        'op_mod': '16 位操作子模式：第 0 位为 [[mlx5_cap_mode]]（`0`=最大上限，`1`=当前生效），高 15 位（左移 1 位）为能力类别号（详见 `匿名枚举@mlx5_ifc.h:1540`）。',
        'other_function': '1 位开关：为 `1` 时表示管理功能代查 `function_id` 指定的其他 VF/SF 能力；普通进程自查填 `0`。',
        'function_id': '16 位目标虚拟功能 ID（仅 `other_function=1` 时生效）。',
    },
)

N[1278] = dict(
    expect='mlx5_cap_type',
    zh='HCA 能力类别索引枚举（未移位编号）',
    brief='给主要硬件能力表分配的顺序枚举编号（通用 `0`、ODP `2`、原子 `3`、RoCE `4`），左移 1 位后即对应 `op_mod` 中的类别位！',
    what='内核驱动常以本枚举作数组下标缓存多张 HCA 能力表；构造 `QUERY_HCA_CAP` 的 `op_mod` 时通常直接使用下面已预移位好的 `MLX5_SET_HCA_CAP_OP_MOD_*` 常量。',
    life='能力类别索引常量枚举。',
    m={
        'MLX5_CAP_GENERAL': '数值 `0`：通用设备核心能力（对应 [[mlx5_ifc_cmd_hca_cap_bits]]）。',
        'MLX5_CAP_ODP': '数值 `2`：按需分页 ODP 能力（对应 [[mlx5_ifc_odp_cap_bits]]）。',
        'MLX5_CAP_ATOMIC': '数值 `3`：原子操作能力（对应 [[mlx5_ifc_atomic_caps_bits]]）。',
        'MLX5_CAP_ROCE': '数值 `4`：RoCE 协议能力（对应 [[mlx5_ifc_roce_cap_bits]]）。',
        'MLX5_CAP_NUM': '数值 `5`：上述常用基础能力表的计数哨兵值。',
    },
)

N[1279] = dict(
    expect='匿名枚举@mlx5_ifc.h:1540',
    zh='`QUERY_HCA_CAP` / `SET_HCA_CAP` 的 `op_mod` 能力类别掩码',
    brief='已经左移 1 位对齐好的 9 个 `op_mod` 能力类别编码！直接与 [[mlx5_cap_mode]]（`GET_MAX=0` 或 `GET_CUR=1`）按位或后填入 [[mlx5_ifc_query_hca_cap_in_bits.op_mod]] 即可精准选中目标能力表！',
    what='C23 [[doca_verbs_device_attr.query_caps]] 直接引用了这里的 `MLX5_SET_HCA_CAP_OP_MOD_GENERAL_DEVICE` 和 `MLX5_SET_HCA_CAP_OP_MOD_ROCE`。',
    life='构造 `QUERY_HCA_CAP` / `SET_HCA_CAP` 命令 `op_mod` 的位掩码常量。',
    m={
        'MLX5_SET_HCA_CAP_OP_MOD_GENERAL_DEVICE': '`0x0 左移 1`（`0x0`）：通用设备核心能力表 [[mlx5_ifc_cmd_hca_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_ROCE': '`0x4 左移 1`（`0x8`）：RoCE 协议能力表 [[mlx5_ifc_roce_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_NIC_FLOW_TABLE': '`0x7 左移 1`（`0xe`）：NIC 侧硬件流表能力表 [[mlx5_ifc_flow_table_nic_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_ESW_FLOW_TABLE': '`0x8 左移 1`（`0x10`）：E-Switch 流表能力表 [[mlx5_ifc_flow_table_eswitch_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_QOS': '`0xc 左移 1`（`0x18`）：硬件 QoS 流量调度能力表 [[mlx5_ifc_qos_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_ESW': '`0x9 左移 1`（`0x12`）：E-Switch 子功能能力表 [[mlx5_ifc_e_switch_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_DEVICE_MEMORY': '`0xf 左移 1`（`0x1e`）：片上内存 MEMIC 与 SW ICM 能力表 [[mlx5_ifc_device_mem_cap_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_CRYPTO': '`0x1a 左移 1`（`0x34`）：片上密码学加速能力表 [[mlx5_ifc_crypto_caps_bits]]。',
        'MLX5_SET_HCA_CAP_OP_MOD_GENERAL_DEVICE_CAP_2': '`0x20 左移 1`（`0x40`）：第二扩展通用能力表 [[mlx5_ifc_cmd_hca_cap_2_bits]]。',
    },
)

# =====================================================================
# 第二部分：内存密钥（MKey / MR）硬件上下文与创建/销毁命令（tid 1280~1285）
# =====================================================================

N[1280] = dict(
    expect='匿名枚举@mlx5_ifc.h:1552',
    zh='MKey 硬件地址转换访问模式常量',
    brief='填入 [[mlx5_ifc_mkc_bits]]（`access_mode_1_0`）的地址翻译模式：区分常规物理页表映射（`MTT`，普通 MR/显存注册）还是非连续密钥列表拼接（`KLMS`，用于 UMR 间接内存视图）。',
    what='MTT（Memory Translation Table）直接把连续虚拟地址按页查表翻译成物理/DMA 地址；KLMS（Key-Length-Memory）则把多块零散已有 MKey 拼成一个虚拟连续的逻辑 MKey。',
    life='填入 [[mlx5_ifc_mkc_bits.access_mode_1_0]]。',
    m={
        'MLX5_MKC_ACCESS_MODE_MTT': '`0x1`：MTT 页表直译模式（常规 `ibv_reg_mr` 内存/显存注册默认模式）。',
        'MLX5_MKC_ACCESS_MODE_KLMS': '`0x2`：KLMS 间接列表模式（把多个子 MKey 段聚合成一个逻辑大缓冲区，用于 UMR 零拷贝拼包）。',
    },
)

N[1281] = dict(
    expect='mlx5_ifc_mkc_bits',
    zh='ConnectX 内存密钥硬件上下文（Memory Key Context, MKC）',
    key=True,
    brief='RDMA 中每一个 `lkey` / `rkey`（内存区域 MR / 内存窗口 MW）在 ConnectX 芯片内部的真实硬件数据结构！精确记录该内存块的起止虚拟地址 `start_addr`/`len`、所属保护域 `pd`、本地/远端读写与原子权限（`lr/lw/rr/rw/a`）、PCIe 宽松排序、页大小以及页表规模！',
    what=(
        '当你在 C12 `net_ib.cc` 或 C16 GDAKI（[[ncclGinGdakiMemHandle]]）里注册一块 GPU 显存并拿到 `lkey` / `rkey` 时，网卡芯片正是拿着这 32 位 Key 的高 24 位（`mkey_index`）去片上表项里查出这份 **MKC**，'
        '逐项核对：① 发起操作的 QP 是否属于同一个 `pd`；② 低 8 位校验码 `mkey_7_0` 是否匹配；③ 偏移地址是否落在 `[start_addr, start_addr + len)` 内；④ 权限位 `a/rw/rr/lw/lr` 是否放行；最后查 MTT 页表算出 GPU 显存的 PCIe 物理地址完成零 CPU DMA！'
    ),
    life='内嵌于 [[mlx5_ifc_create_mkey_in_bits.memory_key_mkey_entry]]，在创建 MKey 时下发写入芯片硬件表。',
    sections={
        'free': '① 状态、地址转换模式、UMR 与五项核心读写/原子权限',
        'qpn': '② 关联 QP、校验后缀、保护域 PD 与起止虚拟地址/长度',
        'bsf_octword_size': '③ 页表/签名尺寸、宽松排序读、页大小与硬件加密',
    },
    m={
        # ① 权限与模式
        'free': '1 位标志：`1` 表示该 MKey 处于空闲/未激活状态（等待后续 UMR 填充映射后激活）；`0` 表示立即可用于 DMA 访问。',
        'access_mode_4_2': '3 位字段：5 位 `access_mode` 的高 3 比特（扩展访问模式如 KSM/PA）。',
        'relaxed_ordering_write': '1 位开关：允许网卡向本块内存执行 PCIe 写事务时启用宽松排序（对应 [[ibv_access_flags]] 的 `IBV_ACCESS_RELAXED_ORDERING`，显著提升跨 Root Complex 写入带宽！）。',
        'small_fence_on_rdma_read_response': '1 位开关：RDMA Read 响应返回数据时插入轻量栅栏，减少严格保序开销。',
        'umr_en': '1 位开关：允许在数据面通过发送 UMR WQE 动态修改本 MKey 的页表、长度或权限。',
        'a': '1 位权限（Remote Atomic）：允许远端节点对本 MKey 内存发起 64 位原子 FAA/CAS 操作。',
        'rw': '1 位权限（Remote Write）：允许远端节点经单边 RDMA Write 写入本 MKey 内存。',
        'rr': '1 位权限（Remote Read）：允许远端节点经单边 RDMA Read 读取本 MKey 内存。',
        'lw': '1 位权限（Local Write）：允许本地网卡把收到的报文数据写入本 MKey 内存。',
        'lr': '1 位权限（Local Read）：允许本地网卡读取本 MKey 内存数据发出（几乎所有有效 MR 必开）。',
        'access_mode_1_0': '2 位字段：5 位 `access_mode` 的低 2 比特（见 `匿名枚举@mlx5_ifc.h:1552`：`1`=MTT、`2`=KLMS）。',
        # ② 标识、PD 与地址区间
        'qpn': '24 位队列号：当 MKey 绑定到特定 QP 时记录该 QPN；普通全 PD 共享 MR 填 `0xffffff`。',
        'mkey_7_0': '8 位标签：32 位 `lkey`/`rkey` 的最低 8 位软件校验标签（与高 24 位 `mkey_index` 拼成完整 32 位 Key，每次重用可递增以防野指针误访）。',
        'length64': '1 位标志：为 `1` 时表示该 MKey 覆盖完整的 2 的 64 次方全地址空间（`len` 填 `0` 表达最大跨度，用于全地址物理/ODP Key）。',
        'bsf_en': '1 位开关：本 MKey 启用块签名格式（BSF，如 T10-DIF 数据完整性保护）。',
        'sync_umr': '1 位开关：UMR 更新本 MKey 时采用同步生效语义。',
        'expected_sigerr_count': '1 位计数：用于检测签名校验错误计数是否发生翻转。',
        'en_rinval': '1 位开关：允许远端节点通过 `SEND_WITH_INV` 报文远程使本 MKey 失效（Remote Invalidate）。',
        'pd': '24 位硬件保护域编号（PDN，对应 [[mlx5dv_pd.pdn]]），只有同 PD 的 QP 才能使用本 MKey。',
        'start_addr': '64 位虚拟起始地址：本 MR/MKey 允许访问的起始虚拟地址（零基址模式下为 `0`）。',
        'len': '64 位字节长度：本 MR/MKey 允许访问的合法字节跨度（越界访问会立刻触发硬件内存保护错误并使 QP 转入 `ERR` 态！）。',
        # ③ 页表与加密
        'bsf_octword_size': '32 位长度：BSF 签名元数据占用的 16 字节（Octword）数。',
        'translations_octword_size': '32 位长度：本 MKey 对应的 MTT 页表或 KLM 列表占用的 16 字节（Octword）数。',
        'relaxed_ordering_read': '1 位开关：允许网卡从本块内存执行 PCIe 读事务时启用宽松排序。',
        'log_page_size': '5 位指数：MTT 页表中每个页表项对应的物理页大小对数（如 `12` 为 4KB，`16` 为 GPU 64KB 页，`21` 为 2MB 大页）。',
        'crypto_en': '2 位编码：硬件加解密使能模式（如开启 AES-XTS 内存/存储加解密卸载）。',
    },
)

N[1282] = dict(
    expect='mlx5_ifc_create_mkey_out_bits',
    zh='创建内存密钥命令输出包（`CREATE_MKEY_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_MKEY`（`0x200`）的返回信箱：成功时返回固件分配的 24 位 `mkey_index`，左移 8 位再拼上 `mkey_7_0` 即构成 RDMA 收发 WQE 用的 32 位 `lkey` / `rkey`！',
    what='所有 DevX 方式自定义创建的 MKey（例如间接 KLM MKey、UMEM 关联 MKey）都通过本结构取回硬件密钥编号。',
    life='作为 `CREATE_MKEY` 固件命令的输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 表示成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'mkey_index': '24 位编号：固件分配的 MKey 表项索引（完整 32 位 `lkey/rkey = (mkey_index 左移 8) | mkey_7_0`）。',
    },
)

N[1283] = dict(
    expect='mlx5_ifc_create_mkey_in_bits',
    zh='创建内存密钥命令输入包（`CREATE_MKEY_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_MKEY`（`0x200`）的输入信箱：携带核心 [[mlx5_ifc_mkc_bits]] 上下文、UMEM 关联开关以及尾部变长的物理页/KLM 地址转换表 `klm_pas_mtt`！',
    what='支持两种提供物理页映射的方式：传统方式把页表项直接附在尾部柔性数组 `klm_pas_mtt` 里随命令下发；现代 DevX 方式则先通过 [[doca_verbs_umem]] 注册 UMEM，再把 `mkey_umem_valid` 置 `1` 直接引用 UMEM。',
    life='作为 `CREATE_MKEY` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_MKEY`（`0x200`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'pg_access': '1 位开关：为 `1` 表示此 MKey 启用按需分页（ODP）缺页访问。',
        'mkey_umem_valid': '1 位开关：为 `1` 表示本 MKey 的底层内存映射来自已注册的 DevX UMEM 对象（而非尾部内联物理地址列表）。',
        'memory_key_mkey_entry': '内嵌 [[mlx5_ifc_mkc_bits]]，描述 MKey 的 PD、地址范围、读写/原子权限与页大小。',
        'translations_octword_actual_size': '32 位长度：本次随命令尾部实际附带的 `klm_pas_mtt` 转换项占用的 16 字节（Octword）数。',
        'klm_pas_mtt': '变长柔性数组（每项 32 位）：存放物理页地址列表（PAS/MTT）或 KLM 间接段条目。',
    },
)

N[1284] = dict(
    expect='mlx5_ifc_destroy_mkey_out_bits',
    zh='销毁内存密钥命令输出包（`DESTROY_MKEY_OUT`）',
    brief='`MLX5_CMD_OP_DESTROY_MKEY`（`0x202`）的应答信箱，仅包含执行状态码与诊断码。',
    what='对应 `ibv_dereg_mr()` 底层撤销硬件内存密钥后的固件确认。',
    life='作为 `DESTROY_MKEY` 固件命令的输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 表示成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1285] = dict(
    expect='mlx5_ifc_destroy_mkey_in_bits',
    zh='销毁内存密钥命令输入包（`DESTROY_MKEY_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_MKEY`（`0x202`）的输入信箱，凭 24 位 `mkey_index` 撤销对应 MKey 并立即失效其硬件 DMA 访问权限。',
    what='撤销 MKey 后，芯片会刷新 MTT/MKey 缓存，防止远端再访问已释放的 GPU 显存或主机内存。',
    life='作为 `DESTROY_MKEY` 固件命令的输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_MKEY`（`0x202`）。',
        'uid': '16 位用户对象隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'mkey_index': '24 位编号：要销毁的 MKey 表项索引（来自 [[mlx5_ifc_create_mkey_out_bits.mkey_index]]）。',
    },
)

# =====================================================================
# 第三部分：L2 报头、流表域枚举与 ConnectX-5（v0）STE 规则骨架（tid 1286~1291）
# =====================================================================

N[1286] = dict(
    expect='mlx5_ifc_l2_hdr_bits',
    zh='标准以太网二层报头位域模板（含单层 VLAN）',
    brief='按网络字节序定义的 18 字节标准 L2 以太网帧头位域标尺（目的 MAC + 源 MAC + EtherType + VLAN TPID/TCI），供硬件封装/L2 表项构造使用。',
    what='在硬件重封装（Packet Reformat）或组装 L2 匹配/改写模板时按精确比特偏移填充目的与源 MAC 及 VLAN。',
    life='纯协议报头位域标尺。',
    m={
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'smac_47_32': '16 位字段：源 MAC 地址高 16 比特。',
        'smac_31_0': '32 位字段：源 MAC 地址低 32 比特。',
        'ethertype': '16 位字段：上层协议类型（EtherType，如 IPv4 `0x0800`）。',
        'vlan_type': '16 位字段：VLAN 标签协议标识（TPID，如 `0x8100` 或 `0x88A8`）。',
        'vlan': '16 位字段：VLAN TCI 字段（3 位 PCP + 1 位 DEI + 12 位 VID）。',
    },
)

N[1287] = dict(
    expect='匿名枚举@mlx5_ifc.h:1677',
    zh='硬件流表所属域类型枚举（`FS_FT_*`）',
    brief='填入 [[mlx5_ifc_create_flow_table_in_bits.table_type]] 等流表命令的 7 个标准流表域编号，区分流表挂在 NIC 收/发、E-Switch ACL/FDB 还是镜像抓包管线上！',
    what='每个域有各自独立的流表命名空间与能力集（对应 [[mlx5_ifc_flow_table_nic_cap_bits]] 与 [[mlx5_ifc_flow_table_eswitch_cap_bits]]）。',
    life='流表创建/查询/销毁命令的 `table_type` 参数枚举。',
    m={
        'FS_FT_NIC_RX': '`0x0`：NIC 接收侧流表域（入站报文分发至 RQ/TIR/QP）。',
        'FS_FT_NIC_TX': '`0x1`：NIC 发送侧流表域（出站报文策略过滤/计数/改写）。',
        'FS_FT_ESW_EGRESS_ACL': '`0x2`：E-Switch vPort 出向访问控制列表（ACL）域。',
        'FS_FT_ESW_INGRESS_ACL': '`0x3`：E-Switch vPort 入向访问控制列表（ACL）域。',
        'FS_FT_FDB': '`0x4`：E-Switch 全局转发表（Forwarding Database）域（VF/SF/物理口间跨端口交换）。',
        'FS_FT_SNIFFER_RX': '`0x5`：接收方向硬件抓包镜像（Sniffer RX）域。',
        'FS_FT_SNIFFER_TX': '`0x6`：发送方向硬件抓包镜像（Sniffer TX）域。',
    },
)

N[1288] = dict(
    expect='mlx5_ifc_ste_general_bits',
    zh='ConnectX-5（v0）硬件流表规则项通用头部骨架（STE General）',
    brief='SW Steering（Direct Rules）在片上 ICM 内存中写入的每条 64 字节硬件规则项（Steering Entry, STE，v0 世代）的公共头部与尾部的匹配值/掩码槽位！',
    what=(
        'ConnectX-5 硬件流表是一张由 64 字节 STE 构成的哈希链表：报文进来后硬件按 `next_lu_type` 查表器取出对应协议字段，拿 `bit_mask` 掩码后和 `tag_value` 比较；命中则跳往 `next_table_base_*`（或执行动作），未命中则沿冲突链 `miss_address_*` 继续查下一条 STE！\n'
        '注意：v0 世代（ConnectX-5）区分了本结构及下面 3 个专用动作骨架；到了 ConnectX-6 DX+（v1 世代），全部统一演进为 [[mlx5_ifc_ste_match_bwc_v1_bits]] 和 [[mlx5_ifc_ste_mask_and_match_v1_bits]]。'
    ),
    life='v0（ConnectX-5）SW Steering 硬件 STE 内存布局通用视图。',
    m={
        'entry_type': '4 位类型：STE 条目大类（如发射 `SX_TRANSMIT`、接收多播 `RX_STEERING_MULT`、改包 `MODIFY_PACKET` 等）。',
        'entry_sub_type': '8 位子类型：指定 `tag_value`/`bit_mask` 采用哪一种协议查表器（Lookup Type，如 L2/IPv4/L4/MPLS/GRE）。',
        'byte_mask': '16 位字节掩码：粗粒度标明 16 字节标签中哪些字节参与匹配与哈希计算。',
        'next_table_base_63_48': '16 位高段：命中后要跳转的下一级硬件哈希表 ICM 基地址第 63~48 比特。',
        'next_lu_type': '8 位查找器：指示下一级哈希表使用哪一种协议字段提取器（Lookup Type）。',
        'next_table_base_39_32_size': '8 位字段：下一级表 ICM 地址第 39~32 比特（与表大小编码复用）。',
        'next_table_base_31_5_size': '27 位字段：下一级表 ICM 地址第 31~5 比特及哈希桶规模编码。',
        'linear_hash_enable': '1 位开关：下一级表是否启用线性哈希（而非标准 CRC 哈希）。',
        'next_table_rank': '2 位层级秩：防硬件查表环路的单调递减/递增秩计数。',
        'tag_value': '96 位（12 字节）或扩展标签期望值区：由具体的 `mlx5_ifc_ste_eth_*_bits` 协议匹配器填充。',
        'bit_mask': '96 位（12 字节）细粒度比特掩码区：对应位为 `1` 表示必须精确匹配 `tag_value` 对应位。',
    },
)

N[1289] = dict(
    expect='mlx5_ifc_ste_sx_transmit_bits',
    zh='ConnectX-5（v0）STE 发送/出站转发规则项（SX Transmit）',
    brief='v0 世代中用于发送（TX）与 FDB 出向转发的 64 字节 STE 硬件布局：决定命中报文是发往物理网线（`sx_wire`）、片上环回（`sx_func_lb`）还是抓包镜像（`sx_sniffer`），并携带封装指针、统计计数器 ID 与未命中链地址！',
    what='与 [[mlx5_ifc_ste_general_bits]] 共享前 12 字节头部，中间填入出站转发目标 GVMI、封装/VLAN 数据和计数器触发器，尾部则是哈希冲突时的 `miss_address_*` 指针。',
    life='v0（ConnectX-5）TX / FDB 硬件 STE 规则内存布局。',
    sections={
        'entry_type': '① STE 公共头与下一级表指针',
        'sx_wire': '② 出站转发开关（Wire/环回/Sniffer）、动作、目标 GVMI 与封装',
        'miss_address_63_48': '③ 哈希冲突未命中链（Miss Chain）与极性控制',
    },
    m={
        # ① 公共头
        'entry_type': '4 位条目大类（填 SX Transmit 类型码）。',
        'entry_sub_type': '8 位查表器子类型（Lookup Type）。',
        'byte_mask': '16 位字节匹配掩码。',
        'next_table_base_63_48': '16 位下一级流表 ICM 基址高段（bit 63..48）。',
        'next_lu_type': '8 位下一级查表器类型。',
        'next_table_base_39_32_size': '8 位下一级表地址中段（bit 39..32）与大小。',
        'next_table_base_31_5_size': '27 位下一级表地址低段（bit 31..5）与大小。',
        'linear_hash_enable': '1 位下一级表线性哈希开关。',
        'next_table_rank': '2 位下一级表防环路秩。',
        # ② 出站动作
        'sx_wire': '1 位目标：命中报文发往外部物理网线/光口。',
        'sx_func_lb': '1 位目标：命中报文走片上功能环回（Loopback 给同卡其他 VF/SF）。',
        'sx_sniffer': '1 位目标：命中报文镜像复制给抓包队列。',
        'sx_wire_enable': '1 位掩码：是否应用 `sx_wire` 的修改。',
        'sx_func_lb_enable': '1 位掩码：是否应用 `sx_func_lb` 的修改。',
        'sx_sniffer_enable': '1 位掩码：是否应用 `sx_sniffer` 的修改。',
        'action_type': '3 位动作码：指定隧道封装、压入/弹出 VLAN 等发送动作类型。',
        'action_description': '6 位动作细化描述（如封装模式或 VLAN 动作变体）。',
        'gvmi': '16 位目标虚拟功能全局标识（Global Virtual Machine ID，用于跨 VF/PF 转发）。',
        'encap_pointer_vlan_data': '32 位复用字段：执行隧道封装时为重封装上下文 ICM 指针；执行推入 VLAN 时为 32 位 VLAN 标签数据。',
        'loopback_syndome_en': '8 位环回诊断掩码：启用按特定环回 syndrome 过滤（源码拼作 `syndome`）。',
        'loopback_syndome': '8 位环回诊断期望值。',
        'counter_trigger': '16 位低段：命中时自增的硬件流统计计数器 ID 低 16 位（与 `counter_trigger_23_16` 拼成 24 位 ID）。',
        # ③ 未命中链
        'miss_address_63_48': '16 位高段：匹配未命中时跳转的下一条冲突链 STE 的 ICM 地址高 16 位。',
        'counter_trigger_23_16': '8 位高段：24 位硬件流统计计数器 ID 的高 8 位。',
        'miss_address_39_32': '8 位中段：未命中链 STE 地址的第 39~32 位。',
        'miss_address_31_6': '26 位低段：未命中链 STE 地址的第 31~6 位（64 字节对齐，低 6 位恒为 0）。',
        'learning_point': '1 位标志：标记本 STE 为硬件自动学习触发点。',
        'go_back': '1 位标志：允许执行完动作后跳回上一层继续匹配。',
        'match_polarity': '1 位极性：`0`=正向命中生效，`1`=反向（不匹配时生效）。',
        'mask_mode': '1 位掩码模式：区分标准掩码与扩展掩码解释方式。',
        'miss_rank': '2 位秩：未命中链防环路层级秩。',
    },
)

N[1290] = dict(
    expect='mlx5_ifc_ste_rx_steering_mult_bits',
    zh='ConnectX-5（v0）STE 接收分流/多播转发规则项（RX Steering Mult）',
    brief='v0 世代接收（RX）方向的核心 64 字节 STE 布局：命中后可把入站报文分发给 `qp_list_pointer` 指向的一个或多个目标 QP / TIR（实现单播交付、组播复制或解封装后转发）！',
    what='在 ConnectX-5 接收管线里，报文命中本规则后会依据 `member_count` 和 `qp_list_pointer` 交付给目标接收队列列表，同时支持顺带执行隧道解封装（`tunneling_action`）与流计数（`counter_trigger_*`）。',
    life='v0（ConnectX-5）RX 硬件 STE 规则内存布局。',
    sections={
        'entry_type': '① STE 公共头与下一级表指针',
        'member_count': '② 接收目标列表（QP/TIR）、解封装动作与计数器',
        'miss_address_63_48': '③ 未命中链（Miss Chain）与错误处理控制',
    },
    m={
        # ① 公共头
        'entry_type': '4 位条目大类（RX Steering Mult 类型码）。',
        'entry_sub_type': '8 位查表器子类型。',
        'byte_mask': '16 位字节匹配掩码。',
        'next_table_base_63_48': '16 位下一级流表 ICM 基址高段。',
        'next_lu_type': '8 位下一级查表器类型。',
        'next_table_base_39_32_size': '8 位下一级表地址中段与大小。',
        'next_table_base_31_5_size': '27 位下一级表地址低段与大小。',
        'linear_hash_enable': '1 位线性哈希开关。',
        'next_table_rank': '2 位下一级表防环路秩。',
        # ② 接收目标
        'member_count': '16 位数量：`qp_list_pointer` 指向的目标列表中包含的 QP/TIR 成员总数（1 为单播，大于 1 为硬件复制多播）。',
        'gvmi': '16 位目标虚拟功能全局标识（GVMI）。',
        'qp_list_pointer': '32 位指针：指向目标接收 QP / TIR 编号列表的硬件 ICM 偏移地址。',
        'tunneling_action': '3 位动作码：指定隧道解封装/剥离 VLAN 等入站隧道动作。',
        'action_description': '4 位动作细化描述参数。',
        'counter_trigger_15_0': '16 位低段：命中时递增的流统计计数器 ID 低 16 位。',
        # ③ 未命中链
        'miss_address_63_48': '16 位高段：未命中链下一条 STE 的 ICM 地址高 16 位。',
        'counter_trigger_23_16': '8 位高段：流统计计数器 ID 高 8 位。',
        'miss_address_39_32': '8 位中段：未命中链地址第 39~32 位。',
        'miss_address_31_6': '26 位低段：未命中链地址第 31~6 位（64B 对齐）。',
        'learning_point': '1 位硬件学习点标志。',
        'fail_on_error': '1 位标志：遇到队列异常或解封装错误时是否立即中止转发并丢包。',
        'match_polarity': '1 位匹配极性（正向/反向）。',
        'mask_mode': '1 位掩码模式。',
        'miss_rank': '2 位未命中链防环路秩。',
    },
)

N[1291] = dict(
    expect='mlx5_ifc_ste_modify_packet_bits',
    zh='ConnectX-5（v0）STE 报文头改写规则项（Modify Packet）',
    brief='v0 世代中专门用于线速改写报文头的 64 字节 STE 布局：命中后按 `header_re_write_actions_pointer` 连续执行 `number_of_re_write_actions` 条改写指令（如改 MAC/IP/端口、减 TTL、写元数据寄存器），再继续跳往下一级流表！',
    what='与 [[mlx5_ifc_ste_rx_steering_mult_bits]] 骨架几乎完全对称，只是把“目标 QP 列表”换成了“报文头改写指令序列指针与条数”。',
    life='v0（ConnectX-5）报文改写硬件 STE 内存布局。',
    sections={
        'entry_type': '① STE 公共头与下一级表指针',
        'number_of_re_write_actions': '② 报文头改写指令表指针、隧道动作与计数器',
        'miss_address_63_48': '③ 未命中链（Miss Chain）与控制标志',
    },
    m={
        # ① 公共头
        'entry_type': '4 位条目大类（Modify Packet 类型码）。',
        'entry_sub_type': '8 位查表器子类型。',
        'byte_mask': '16 位字节匹配掩码。',
        'next_table_base_63_48': '16 位下一级流表 ICM 基址高段。',
        'next_lu_type': '8 位下一级查表器类型。',
        'next_table_base_39_32_size': '8 位下一级表地址中段与大小。',
        'next_table_base_31_5_size': '27 位下一级表地址低段与大小。',
        'linear_hash_enable': '1 位线性哈希开关。',
        'next_table_rank': '2 位下一级表防环路秩。',
        # ② 改写指令
        'number_of_re_write_actions': '16 位数量：要按顺序执行的报文头改写原子指令条数。',
        'gvmi': '16 位所属虚拟功能全局标识（GVMI）。',
        'header_re_write_actions_pointer': '32 位指针：指向 SW ICM 中改写动作指令列表的硬件地址偏移。',
        'tunneling_action': '3 位隧道解封装/重封装动作码。',
        'action_description': '4 位动作细化描述参数。',
        'counter_trigger_15_0': '16 位低段：流统计计数器 ID 低 16 位。',
        # ③ 未命中链
        'miss_address_63_48': '16 位高段：未命中链下一条 STE 的 ICM 地址高 16 位。',
        'counter_trigger_23_16': '8 位高段：流统计计数器 ID 高 8 位。',
        'miss_address_39_32': '8 位中段：未命中链地址第 39~32 位。',
        'miss_address_31_6': '26 位低段：未命中链地址第 31~6 位。',
        'learning_point': '1 位硬件学习点标志。',
        'fail_on_error': '1 位遇错中止标志。',
        'match_polarity': '1 位匹配极性。',
        'mask_mode': '1 位掩码模式。',
        'miss_rank': '2 位未命中链防环路秩。',
    },
)

# =====================================================================
# 第四部分：ConnectX-6 DX+（v1）STE 灵活内联动作、ASO 状态机与顶层容器（tid 1292~1310）
# =====================================================================

N[1292] = dict(
    expect='mlx5_ifc_ste_single_action_flow_tag_v1_bits',
    zh='STE v1 单字动作：打流标签（Flow Tag，32 位）',
    brief='ConnectX-6 DX+（v1）新一代 STE 允许在规则条目尾部的 `action` 槽里直接塞入多条 32 位（单字）或 64 位（双字）微指令！本条单字指令给命中报文打上 24 位 `flow_tag`，随收包 CQE 传给软件实现零解析快速分类！',
    what='相比 v0 世代一种动作占一条完整 STE，v1 的积木式单/双字动作允许一条 STE 同时打标签、删头、改字段并跳转，大幅降低流表深度。',
    life='内联填入 [[mlx5_ifc_ste_match_bwc_v1_bits.action]] 或 [[mlx5_ifc_ste_mask_and_match_v1_bits.action]]。',
    m={
        'action_id': '8 位微指令操作码（标识本 32 位动作是“设置 Flow Tag”）。',
        'flow_tag': '24 位自定义流标签值，将回填到接收 CQE 的 `flow_tag` 字段供软件直接索引连接上下文。',
    },
)

N[1293] = dict(
    expect='mlx5_ifc_ste_single_action_modify_list_v1_bits',
    zh='STE v1 单字动作：执行报文头改写列表（32 位）',
    brief='v1 单字（32 位）动作微指令：触发执行由 16 位短指针 `modify_actions_ptr` 指向的连续 `num_of_modify_actions` 条报文头改写指令。',
    what='当改写指令表位于短地址范围内时，用本 32 位指令即可省下一半 STE 动作槽位空间（需更大 24 位模式+参数指针时改用双字版 [[mlx5_ifc_ste_double_action_modify_action_list_v1_bits]]）。',
    life='内联填入 STE v1 的 `action` 动作区。',
    m={
        'action_id': '8 位微指令操作码（调用改写指令列表）。',
        'num_of_modify_actions': '8 位数量：列表中的改写指令条数。',
        'modify_actions_ptr': '16 位短索引指针：指向改写指令列表在 Header Modify ICM 中的偏移。',
    },
)

N[1294] = dict(
    expect='mlx5_ifc_ste_single_action_remove_header_v1_bits',
    zh='STE v1 单字动作：按协议锚点剥离报头（32 位）',
    brief='v1 单字微指令：直接告诉硬件“从协议锚点 `start_anchor`（如外层以太网头）到 `end_anchor`（如内层以太网头）之间一整段隧道头全部削掉”！常用于 VXLAN/GRE/VLAN 线速解封装！',
    what='按语义锚点（Anchor）剥头无需软件手算变长 IP 选项或隧道长度，还可选择把剥下来的 VXLAN VNI 透传进收包 CQE（`vni_to_cqe`）。',
    life='内联填入 STE v1 的 `action` 动作区。',
    m={
        'action_id': '8 位微指令操作码（按锚点删报头）。',
        'start_anchor': '6 位起始协议锚点编号（指定从哪一层头部开始删，如 MAC/VLAN/IP/Tunnel）。',
        'end_anchor': '6 位结束协议锚点编号（删到哪一层头部之前停止）。',
        'decap': '1 位标志：标记本次删头为隧道解封装（触发硬件重新解析内层报头）。',
        'vni_to_cqe': '1 位标志：解封装后是否把原隧道 24 位 VNI 保存并上报到接收 CQE。',
        'qos_profile': '2 位编码：解封装时外层到内层的 QoS/ECN/DSCP 继承策略档位。',
    },
)

N[1295] = dict(
    expect='mlx5_ifc_ste_single_action_remove_header_size_v1_bits',
    zh='STE v1 单字动作：按定长字节剥离报头（32 位）',
    brief='v1 单字微指令：从指定协议锚点 `start_anchor` 向后跳过 `start_offset`，精确剥离 `remove_size` 个字（2 字节单位）的固定长度头部，适合自定义非标隧道头脱壳！',
    what='与按双锚点删头的 [[mlx5_ifc_ste_single_action_remove_header_v1_bits]] 互补，适用于芯片内置解析器不认识长度边界的自定义协议剥离。',
    life='内联填入 STE v1 的 `action` 动作区。',
    m={
        'action_id': '8 位微指令操作码（按固定长度删报头）。',
        'start_anchor': '6 位起始协议锚点编号。',
        'outer_l4_remove': '1 位标志：本次删除范围是否包含外层 L4 传输头（如剥除 UDP 隧道头）。',
        'start_offset': '7 位偏移：相对于 `start_anchor` 的起始字节偏移量。',
        'remove_size': '6 位长度：要删除的报头长度（按 2 字节字计数）。',
    },
)

N[1296] = dict(
    expect='mlx5_ifc_ste_double_action_copy_v1_bits',
    zh='STE v1 双字动作：报文字段/寄存器按位拷贝（64 位）',
    brief='v1 双字（64 位）微指令：把源字段/元数据寄存器从 `source_dw_offset` 右移 `source_right_shifter` 位后，截取 `destination_length` 比特并左移写入目标字段/寄存器！',
    what='堪称网卡硬件里的“比特级 `memcpy`”：例如把入站报文的 VNI、VLAN ID 或 DSCP 拷贝进 `metadata_reg_c_*` 供后级流表判断，或把寄存器值写回报文头。',
    life='内联填入 STE v1 的 `action` 动作区或改写动作列表。',
    m={
        'action_id': '8 位微指令操作码（`COPY` 拷贝）。',
        'destination_dw_offset': '8 位目标字段 ID/双字偏移（指定写入哪个报文头字段或元数据寄存器）。',
        'destination_left_shifter': '6 位目标左移位数（指定写进目标 32 位字内的起始比特位置）。',
        'destination_length': '6 位比特宽度（拷贝的有效比特数，0 表示 32 比特）。',
        'source_dw_offset': '8 位源字段 ID/双字偏移（指定从哪个报文头字段或寄存器读取）。',
        'source_right_shifter': '6 位源右移位数（指定从源 32 位字内的哪一比特开始截取）。',
    },
)

N[1297] = dict(
    expect='mlx5_ifc_ste_double_action_set_v1_bits',
    zh='STE v1 双字动作：报文字段/寄存器常量赋值（64 位）',
    brief='v1 双字（64 位）微指令：把 32 位立即数 `inline_data` 按位宽与移位直接写入目标报文字段或元数据寄存器（例如改写目的 IP/端口做 NAT，或给 `metadata_reg_c_0` 贴标签）！',
    what='这是硬件 NAT、改 DSCP、写流表跨表标签最常用的原子改写指令。',
    life='内联填入 STE v1 动作区或改写动作列表。',
    m={
        'action_id': '8 位微指令操作码（`SET` 常量赋值）。',
        'destination_dw_offset': '8 位目标字段 ID/双字偏移。',
        'destination_left_shifter': '6 位目标字内左移起始位。',
        'destination_length': '6 位写入比特宽度（0 表示写满 32 位）。',
        'inline_data': '32 位立即数常量：要写入目标字段的数值。',
    },
)

N[1298] = dict(
    expect='mlx5_ifc_ste_double_action_add_v1_bits',
    zh='STE v1 双字动作：报文字段/寄存器原子加减（64 位）',
    brief='v1 双字（64 位）微指令：对目标报文字段或元数据寄存器加上一个 32 位有符号增量 `add_value`（如三层路由转发时给 IPv4 TTL / IPv6 Hop Limit 减 1，硬件同步自动重算校验和）！',
    what='与 `SET` 布局完全对称，仅把立即数操作从“覆盖”变为“累加”，负数用补码表示即可实现减法。',
    life='内联填入 STE v1 动作区或改写动作列表。',
    m={
        'action_id': '8 位微指令操作码（`ADD` 累加）。',
        'destination_dw_offset': '8 位目标字段 ID/双字偏移。',
        'destination_left_shifter': '6 位目标字内左移起始位。',
        'destination_length': '6 位运算比特宽度。',
        'add_value': '32 位有符号增量值（正数相加，补码负数相减）。',
    },
)

N[1299] = dict(
    expect='mlx5_ifc_ste_double_action_insert_with_inline_v1_bits',
    zh='STE v1 双字动作：内联插入 4 字节短报头（64 位）',
    brief='v1 双字微指令：无需额外 ICM 内存，直接把 32 位 `inline_data`（例如一个 4 字节 802.1Q VLAN 标签或 4 字节 MPLS 标签）插入报文指定锚点与偏移处！',
    what='非常适合 Push VLAN / Push MPLS 这类恰好 4 字节的短头部插入，省去一次额外的指针间接访存。',
    life='内联填入 STE v1 动作区。',
    m={
        'action_id': '8 位微指令操作码（内联插入报头）。',
        'start_anchor': '6 位插入基准协议锚点（如外层 MAC 之后）。',
        'start_offset': '7 位相对于锚点的字节偏移量。',
        'inline_data': '32 位直接待插入的 4 字节报头数据（如 VLAN TPID+TCI 或 MPLS 标签）。',
    },
)

N[1300] = dict(
    expect='mlx5_ifc_ste_double_action_insert_with_ptr_v1_bits',
    zh='STE v1 双字动作：按指针插入变长隧道报头（64 位）',
    brief='v1 双字微指令：当要插入的隧道头（如完整 L2 + IPv4/v6 + UDP + VXLAN 头）超过 4 字节时，通过 32 位 ICM `pointer` 与长度 `size` 把预存的整段封装模板插入报文！',
    what='实现云网络硬件隧道封装（Encapsulation）的核心 v1 微指令。',
    life='内联填入 STE v1 动作区。',
    m={
        'action_id': '8 位微指令操作码（按指针插入报头）。',
        'start_anchor': '6 位插入基准协议锚点。',
        'start_offset': '7 位相对于锚点的字节偏移量。',
        'size': '6 位待插入报头模板的长度（按 2 字节字或双字单位编码）。',
        'attributes': '3 位插入属性（如封装后是否更新长度/校验和、是否为 L2/L3 封装）。',
        'pointer': '32 位 ICM 指针：指向预分配好的封装报头字节模板地址。',
    },
)

N[1301] = dict(
    expect='mlx5_ifc_ste_double_action_modify_action_list_v1_bits',
    zh='STE v1 双字动作：模板-参数分离式批量改写（64 位）',
    brief='v1 双字高级微指令：将“改写动作指令模板（`pattern_pointer`）”与“每条流各自不同的改写数值（`argument_pointer`）”彻底解耦！百万条 NAT 流可共用同一份指令模板，极大节省片上 ICM 显存！',
    what='例如 10 万条 NAT 规则都需要“改源 IP + 改源端口 + 减 TTL”，只需存 1 份模板，每条流仅占极小的参数区即可。',
    life='内联填入 STE v1 动作区。',
    m={
        'action_id': '8 位微指令操作码（模板-参数分离改写列表）。',
        'modify_actions_pattern_pointer': '24 位指针：指向共享改写指令模板（Pattern）的 ICM 地址。',
        'number_of_modify_actions': '8 位数量：模板中包含的改写指令条数。',
        'modify_actions_argument_pointer': '24 位指针：指向当前流专属改写参数值（Argument）的 ICM 地址。',
    },
)

N[1302] = dict(
    expect='匿名枚举@mlx5_ifc.h:1924',
    zh='ASO 硬件流计量器（Flow Meter）三色初始标记枚举',
    brief='用于 [[mlx5_ifc_ste_aso_flow_meter_action_v1_bits.initial_color]] 的 RFC 2697/2698 三色令牌桶初始颜色编码（红/黄/绿/未定义）。',
    what='ConnectX-6 DX+ 引入了片上 **ASO（Advanced Steering Operations）** 有状态硬件引擎，可在网卡线速执行令牌桶限速计量（Flow Meter），绿包放行、黄包降级、红包丢弃。',
    life='填入 [[mlx5_ifc_ste_aso_flow_meter_action_v1_bits.initial_color]]。',
    m={
        'MLX5_IFC_ASO_FLOW_METER_INITIAL_COLOR_RED': '`0x0`：初始标记为红色（超限/待丢弃）。',
        'MLX5_IFC_ASO_FLOW_METER_INITIAL_COLOR_YELLOW': '`0x1`：初始标记为黄色（超出承诺速率 CIR 但未超峰值 PIR）。',
        'MLX5_IFC_ASO_FLOW_METER_INITIAL_COLOR_GREEN': '`0x2`：初始标记为绿色（符合承诺速率，正常放行）。',
        'MLX5_IFC_ASO_FLOW_METER_INITIAL_COLOR_UNDEFINED': '`0x3`：未预着色（完全由本级计量器令牌桶判定颜色）。',
    },
)

N[1303] = dict(
    expect='匿名枚举@mlx5_ifc.h:1931',
    zh='ASO 硬件连接跟踪（CT）报文方向枚举',
    brief='用于 [[mlx5_ifc_ste_aso_ct_action_v1_bits.direction]] 的 1 位方向标记，区分当前包属于一条 TCP/UDP 连接的发起方（Initiator）还是应答方（Responder）。',
    what='硬件连接跟踪（Connection Tracking, CT）需分别记录正反两个方向的序列号窗口与状态机，本枚举告知 ASO 引擎更新哪一侧状态。',
    life='填入 [[mlx5_ifc_ste_aso_ct_action_v1_bits.direction]]。',
    m={
        'MLX5_IFC_ASO_CT_DIRECTION_INITIATOR': '`0x0`：原始发起方向（客户端 → 服务端）。',
        'MLX5_IFC_ASO_CT_DIRECTION_RESPONDER': '`0x1`：应答返回方向（服务端 → 客户端）。',
    },
)

N[1304] = dict(
    expect='mlx5_ifc_ste_aso_first_hit_action_v1_bits',
    zh='ASO 首次命中（First Hit）状态查询/置位子参数（16 位）',
    brief='内嵌于 [[mlx5_ifc_ste_double_action_aso_v1_bits.first_hit]] 的 16 位微参数：用硬件 1 比特原子记录“某条流表规则是不是第一次被报文命中”（用于流老化检测与按需首包上送）！',
    what='一个 ASO First-Hit 上下文对象可打包 512 条规则的命中位（`line_id` 为 9 位 0~511），硬件每次命中原子置位并把旧值写回元数据寄存器。',
    life='内嵌于 [[mlx5_ifc_ste_double_action_aso_v1_bits]] 匿名联合体。',
    m={
        'set': '1 位开关：`1` 表示访问时将该规则对应的硬件命中位原子置 `1`；`0` 表示仅读取不修改。',
        'line_id': '9 位索引（0~511）：选中当前 ASO 对象中的第几号规则比特位。',
    },
)

N[1305] = dict(
    expect='mlx5_ifc_ste_aso_flow_meter_action_v1_bits',
    zh='ASO 硬件流计量器（Flow Meter）动作子参数（16 位）',
    brief='内嵌于 [[mlx5_ifc_ste_double_action_aso_v1_bits.flow_meter]] 的 16 位微参数：选中限速计量器实例并传入初始颜色，硬件扣除令牌后把最终红/黄/绿结果写入目标元数据寄存器！',
    what='支持颜色感知/色盲模式限速，后级流表直接匹配元数据寄存器中的颜色值决定放行还是丢包。',
    life='内嵌于 [[mlx5_ifc_ste_double_action_aso_v1_bits]] 匿名联合体。',
    m={
        'action': '1 位开关：`1` 表示执行令牌桶计量扣减并输出新颜色；`0` 表示旁路/直通。',
        'initial_color': '2 位初始颜色（参见 `匿名枚举@mlx5_ifc.h:1924`：红/黄/绿/未定义）。',
        'line_id': '1 位索引：选中单个 ASO 计量器对象内的第 0 号还是第 1 号令牌桶实例。',
    },
)

N[1306] = dict(
    expect='mlx5_ifc_ste_aso_ct_action_v1_bits',
    zh='ASO 硬件连接跟踪（CT）动作子参数（16 位）',
    brief='内嵌于 [[mlx5_ifc_ste_double_action_aso_v1_bits.ct]] 的 16 位微参数：指定当前报文方向（发起/应答），触发硬件状态防火墙校验 TCP 状态与序号窗口并回写连接状态！',
    what='将 Linux `conntrack` 状态防火墙卸载到 ConnectX 网卡芯片内以百 Gbps 线速执行。',
    life='内嵌于 [[mlx5_ifc_ste_double_action_aso_v1_bits]] 匿名联合体。',
    m={
        'direction': '1 位方向标志（参见 `匿名枚举@mlx5_ifc.h:1931`：`0`=发起方，`1`=应答方）。',
    },
)

N[1307] = dict(
    expect='mlx5_ifc_ste_double_action_aso_v1_bits',
    zh='STE v1 双字动作：调用 ASO 有状态硬件加速引擎（64 位）',
    brief='v1 双字（64 位）微指令：触发 ConnectX-6 DX+ 片上 **ASO（Advanced Steering Operations）** 有状态引擎，一次线速查找即可完成首包标记（`first_hit`）、令牌桶限速（`flow_meter`）或连接跟踪（`ct`），并把结果写回 `dest_reg_id` 指定的元数据寄存器！',
    what='前 32 位定位 ASO 硬件对象号，后 32 位选定引擎类型、保序选项、结果写回的寄存器，并在最低 16 位用匿名联合体携带对应引擎的专属子参数。',
    life='内联填入 STE v1 动作区。',
    m={
        'action_id': '8 位微指令操作码（触发 ASO 有状态操作）。',
        'aso_context_number': '24 位对象编号：目标 ASO 硬件上下文对象的 ID。',
        'dest_reg_id': '2 位寄存器选择：指定把 ASO 执行结果写回哪个目标元数据寄存器（如 `reg_c_0..3`）。',
        'change_ordering_tag': '1 位标志：是否变更本报文的硬件保序标签。',
        'aso_check_ordering': '1 位标志：访问 ASO 对象前是否强制等待同流前序 ASO 操作完成以保证严格状态顺序。',
        'aso_context_type': '4 位类型码：标明目标 ASO 对象的引擎种类（First-Hit / Flow-Meter / CT / IPsec 等）。',
        'aso_fields': '16 位原始视图：与下述 3 个专用子结构共享同一段 16 位联合体空间，便于通用读写。',
        'first_hit': '首包命中检测引擎子参数视图（[[mlx5_ifc_ste_aso_first_hit_action_v1_bits]]）。',
        'flow_meter': '令牌桶流计量引擎子参数视图（[[mlx5_ifc_ste_aso_flow_meter_action_v1_bits]]）。',
        'ct': '连接跟踪状态防火墙引擎子参数视图（[[mlx5_ifc_ste_aso_ct_action_v1_bits]]）。',
    },
)

N[1309] = dict(
    expect='mlx5_ifc_ste_match_bwc_v1_bits',
    zh='ConnectX-6 DX+（v1）兼容模式 STE 规则项（Match BWC v1）',
    brief='v1（ConnectX-6 DX+）世代的两大核心 STE 顶层容器之一（BWC = Backward Compatible 紧凑兼容格式）：支持灵活引用 `match_definer_ctx_idx` 匹配定义器与 `hash_definer_ctx_idx` 哈希定义器，并在尾部内联最多 64 位（2 条单字或 1 条双字）v1 动作微指令！',
    what=(
        '与 v0 世代把发送/接收/改包写死成 3 种不同结构不同，v1 用 [[mlx5_ifc_ste_match_bwc_v1_bits]]（带 `byte_mask`/`gvmi` 与 64 位 `action`）和 [[mlx5_ifc_ste_mask_and_match_v1_bits]]（不带 `byte_mask`/`gvmi`，腾出更大 96 位 `action` 空间）统一了一切规则条目！'
    ),
    life='v1（ConnectX-6 DX+）SW Steering 硬件 STE 内存布局。',
    m={
        'entry_format': '8 位条目格式码：指明本 STE 采用 BWC v1 格式及查表类型。',
        'counter_id': '24 位编号：命中时自动递增的硬件流统计计数器 ID。',
        'miss_address_63_48': '16 位高段：匹配未命中时跳转的下一条冲突链 STE 的 ICM 地址高 16 位。',
        'match_definer_ctx_idx': '8 位索引：指定当前条目使用哪一个硬件 Match Definer（定义从报文提取哪些字段做匹配）。',
        'miss_address_39_32': '8 位中段：未命中链地址第 39~32 位。',
        'miss_address_31_6': '26 位低段：未命中链地址第 31~6 位（64B 对齐）。',
        'match_polarity': '1 位极性：`0`=匹配命中生效，`1`=反相生效。',
        'reparse': '1 位开关：执行完内联修改/删头动作后强制硬件重新解析报文各层协议头！',
        'next_table_base_63_48': '16 位高段：命中后跳转的下一级哈希表 ICM 基地址高 16 位。',
        'hash_definer_ctx_idx': '8 位索引：指定下一级表使用哪一个硬件 Hash Definer 计算查表哈希键。',
        'next_table_base_39_32_size': '8 位下一级表地址中段与表大小编码。',
        'next_table_base_31_5_size': '27 位下一级表地址低段与表大小编码。',
        'hash_type': '2 位哈希算法类型（如标准 CRC、XOR 或线性哈希）。',
        'hash_after_actions': '1 位开关：`1` 表示先执行完尾部 `action` 改写后再按新报文头算下一级表哈希！',
        'byte_mask': '16 位字节掩码：筛选参与本条 STE 匹配的字节位置。',
        'next_entry_format': '1 位标志：下一级表条目的格式选择。',
        'mask_mode': '1 位掩码模式选择。',
        'gvmi': '14 位虚拟功能全局标识（GVMI）。',
        'action': '64 位（8 字节）内联微指令槽：可直接填入 2 条 32 位单字动作或 1 条 64 位双字动作（如 `set`/`add`/`copy`/`aso`）。',
    },
)

N[1310] = dict(
    expect='mlx5_ifc_ste_mask_and_match_v1_bits',
    zh='ConnectX-6 DX+（v1）扩展动作 STE 规则项（Mask-and-Match v1）',
    brief='v1 世代的第二种核心 STE 顶层容器：省去 BWC 中的 `byte_mask`/`gvmi` 32 位头部开销，把尾部 `action` 动作槽从 64 位扩充到 **96 位（12 字节）**，单条 STE 即可一次性塞入“1 条双字动作 + 1 条单字动作”或“3 条单字动作”！',
    what='适合无需单独指定 GVMI 但需要复合改写/标签/ASO 动作的高性能流表规则，进一步压缩流水线级数。',
    life='v1（ConnectX-6 DX+）SW Steering 硬件 STE 内存布局。',
    m={
        'entry_format': '8 位条目格式码（Mask-and-Match v1 格式）。',
        'counter_id': '24 位硬件流统计计数器 ID。',
        'miss_address_63_48': '16 位未命中链 STE 的 ICM 地址高段。',
        'match_definer_ctx_idx': '8 位硬件 Match Definer 索引。',
        'miss_address_39_32': '8 位未命中链地址中段。',
        'miss_address_31_6': '26 位未命中链地址低段（64B 对齐）。',
        'match_polarity': '1 位匹配极性。',
        'reparse': '1 位动作后强制重新解析报文头开关。',
        'next_table_base_63_48': '16 位下一级流表 ICM 基址高段。',
        'hash_definer_ctx_idx': '8 位下一级表硬件 Hash Definer 索引。',
        'next_table_base_39_32_size': '8 位下一级表地址中段与大小编码。',
        'next_table_base_31_5_size': '27 位下一级表地址低段与大小编码。',
        'hash_type': '2 位下一级表哈希算法类型。',
        'hash_after_actions': '1 位“先改包再算下一级哈希”开关。',
        'action': '96 位（12 字节）大尺寸内联微指令槽：可一次打包最多 3 条 32 位单字动作，或 1 条 64 位双字动作 + 1 条 32 位单字动作！',
    },
)

# =====================================================================
# 第五部分：v0（ConnectX-5）与 v1（ConnectX-6 DX+）成对协议匹配器（tid 1311~1334）
#   注：以下均为 128 位（16 字节）硬件 STE 标签匹配模板，v0 与 v1 在比特排布与新增状态位上严格区分
# =====================================================================

N[1311] = dict(
    expect='mlx5_ifc_ste_eth_l2_src_bits',
    zh='STE v0 匹配器：以太网 L2 源 MAC 与双层 VLAN（ConnectX-5）',
    brief='v0（ConnectX-5）世代的 128 位 L2 源地址匹配模板：打包源 MAC（48 位）、EtherType、双层 VLAN（PCP/CFI/Qualifier/VID）、L3/L4 协议类型、QP 类型、隧道封装与环回/抓包标志。',
    what='填充到 v0 STE 规则的匹配标签/掩码区，用于按源 MAC、VLAN 与基础 L2/L3 属性过滤入站或出站以太网帧（ConnectX-6 DX+ 对应重排增强版见 [[mlx5_ifc_ste_eth_l2_src_v1_bits]]）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'smac_47_16': '32 位字段：源 MAC 地址高 32 比特。',
        'smac_15_0': '16 位字段：源 MAC 地址低 16 比特。',
        'l3_ethertype': '16 位字段：紧跟 VLAN 之后的 L3 以太网类型（EtherType）。',
        'qp_type': '2 位编码：报文关联的 QP 类型（如 Raw Eth / RC / UD）。',
        'ethertype_filter': '1 位标志：EtherType 过滤使能位。',
        'sx_sniffer': '1 位标志：发送方向抓包镜像报文标记。',
        'force_lb': '1 位标志：强制本地环回（Force Loopback）标记。',
        'functional_lb': '1 位标志：功能性片上环回（Functional Loopback）标记。',
        'port': '1 位端口号：v0 世代仅用 1 位区分双口物理端口（0/1）。',
        'first_priority': '3 位字段：第一层 VLAN 优先级（PCP）。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型（0=无 VLAN、1=C-VLAN、2=S-VLAN）。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
        'ip_fragmented': '1 位标志：IP 分片包标志。',
        'tcp_syn': '1 位标志：TCP SYN 建连首包标志。',
        'encp_type': '2 位编码：隧道封装类型（无封装/GRE/VXLAN/Geneve）。',
        'l3_type': '2 位编码：L3 协议族（无/IPv4/IPv6）。',
        'l4_type': '2 位编码：L4 协议族（无/TCP/UDP）。',
        'second_priority': '3 位字段：第二层（QinQ）VLAN 优先级。',
        'second_cfi': '1 位字段：第二层 VLAN CFI/DEI 位。',
        'second_vlan_qualifier': '2 位编码：第二层 VLAN 类型（无/C-VLAN/S-VLAN）。',
        'second_vlan_id': '12 位字段：第二层 VLAN ID。',
    },
)

N[1312] = dict(
    expect='mlx5_ifc_ste_eth_l2_src_v1_bits',
    zh='STE v1 匹配器：以太网 L2 源 MAC 与双层 VLAN（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l2_src_bits]] 在 ConnectX-6 DX+（v1）世代的演进版本：重新排布 128 位字段以对齐硬件管线，把 `port` 扩宽为 2 位（支持四口卡），并新增硬件解析健康位 `l2_ok` / `l3_ok` / `l4_ok`！',
    what='对比 v0 版本，v1 将第一层 VLAN 与标志位提前到首 32 位，源 MAC 放中间，尾部空位塞入了 L2/L3/L4 校验合法标志。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'sx_sniffer': '1 位标志：发送方向抓包镜像标记。',
        'functional_loopback': '1 位标志：功能性片上环回标记（对应 v0 的 `functional_lb`）。',
        'ip_fragmented': '1 位标志：IP 分片包标志。',
        'qp_type': '2 位编码：报文关联 QP 类型。',
        'encapsulation_type': '2 位编码：隧道封装类型（对应 v0 的 `encp_type`）。',
        'port': '2 位端口号：v1 扩展为 2 位，可区分最多 4 个物理端口。',
        'l3_type': '2 位编码：L3 协议类型（无/IPv4/IPv6）。',
        'l4_type': '2 位编码：L4 协议类型（无/TCP/UDP）。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型（无/C-VLAN/S-VLAN）。',
        'first_priority': '3 位字段：第一层 VLAN 优先级（PCP）。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
        'smac_47_16': '32 位字段：源 MAC 地址高 32 比特。',
        'smac_15_0': '16 位字段：源 MAC 地址低 16 比特。',
        'l3_ethertype': '16 位字段：L3 以太网类型（EtherType）。',
        'tcp_syn': '1 位标志：TCP SYN 标志。',
        'force_loopback': '1 位标志：强制本地环回标记（对应 v0 的 `force_lb`）。',
        'l2_ok': '1 位标志（v1 新增）：硬件确认 L2 帧头合法无误。',
        'l3_ok': '1 位标志（v1 新增）：硬件确认 L3 报头合法无误。',
        'l4_ok': '1 位标志（v1 新增）：硬件确认 L4 报头合法无误。',
        'second_vlan_qualifier': '2 位编码：第二层 VLAN 类型。',
        'second_priority': '3 位字段：第二层 VLAN 优先级。',
        'second_cfi': '1 位字段：第二层 VLAN CFI/DEI 位。',
        'second_vlan_id': '12 位字段：第二层 VLAN ID。',
    },
)

N[1313] = dict(
    expect='mlx5_ifc_ste_eth_l2_dst_bits',
    zh='STE v0 匹配器：以太网 L2 目的 MAC 与双层 VLAN（ConnectX-5）',
    brief='v0（ConnectX-5）世代的 128 位 L2 目的地址匹配模板：布局与 [[mlx5_ifc_ste_eth_l2_src_bits]] 镜像对称，将前 48 位换为目的 MAC（`dmac`），广泛用于入站单播/组播/广播帧按目的 MAC 分流。',
    what='ConnectX-6 DX+ 对应增强版见 [[mlx5_ifc_ste_eth_l2_dst_v1_bits]]。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'l3_ethertype': '16 位字段：L3 以太网类型（EtherType）。',
        'qp_type': '2 位编码：报文关联 QP 类型。',
        'ethertype_filter': '1 位标志：EtherType 过滤使能位。',
        'sx_sniffer': '1 位标志：发送方向抓包镜像标记。',
        'force_lb': '1 位标志：强制本地环回标记。',
        'functional_lb': '1 位标志：功能性片上环回标记。',
        'port': '1 位物理端口号（v0）。',
        'first_priority': '3 位字段：第一层 VLAN 优先级。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
        'ip_fragmented': '1 位标志：IP 分片包标志。',
        'tcp_syn': '1 位标志：TCP SYN 标志。',
        'encp_type': '2 位编码：隧道封装类型。',
        'l3_type': '2 位编码：L3 协议类型。',
        'l4_type': '2 位编码：L4 协议类型。',
        'second_priority': '3 位字段：第二层 VLAN 优先级。',
        'second_cfi': '1 位字段：第二层 VLAN CFI/DEI 位。',
        'second_vlan_qualifier': '2 位编码：第二层 VLAN 类型。',
        'second_vlan_id': '12 位字段：第二层 VLAN ID。',
    },
)

N[1314] = dict(
    expect='mlx5_ifc_ste_eth_l2_dst_v1_bits',
    zh='STE v1 匹配器：以太网 L2 目的 MAC 与双层 VLAN（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l2_dst_bits]] 的 ConnectX-6 DX+（v1）演进版：布局与 [[mlx5_ifc_ste_eth_l2_src_v1_bits]] 镜像对称，匹配目的 MAC 并具备 2 位 `port` 与 `l2_ok`/`l3_ok`/`l4_ok` 校验位。',
    what='注意源码中此处环回字段名保留短写 `functional_lb` / `force_lb`（与 `l2_src_v1` 的全拼略有命名差异，语义完全一致）。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'sx_sniffer': '1 位标志：发送方向抓包镜像标记。',
        'functional_lb': '1 位标志：功能性片上环回标记。',
        'ip_fragmented': '1 位标志：IP 分片包标志。',
        'qp_type': '2 位编码：报文关联 QP 类型。',
        'encapsulation_type': '2 位编码：隧道封装类型。',
        'port': '2 位物理端口号（支持多口卡）。',
        'l3_type': '2 位编码：L3 协议类型。',
        'l4_type': '2 位编码：L4 协议类型。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型。',
        'first_priority': '3 位字段：第一层 VLAN 优先级。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'l3_ethertype': '16 位字段：L3 以太网类型（EtherType）。',
        'tcp_syn': '1 位标志：TCP SYN 标志。',
        'force_lb': '1 位标志：强制本地环回标记。',
        'l2_ok': '1 位标志（v1 新增）：硬件确认 L2 帧头合法。',
        'l3_ok': '1 位标志（v1 新增）：硬件确认 L3 报头合法。',
        'l4_ok': '1 位标志（v1 新增）：硬件确认 L4 报头合法。',
        'second_vlan_qualifier': '2 位编码：第二层 VLAN 类型。',
        'second_priority': '3 位字段：第二层 VLAN 优先级。',
        'second_cfi': '1 位字段：第二层 VLAN CFI/DEI 位。',
        'second_vlan_id': '12 位字段：第二层 VLAN ID。',
    },
)

N[1315] = dict(
    expect='mlx5_ifc_ste_eth_l2_src_dst_bits',
    zh='STE v0 匹配器：同时匹配源+目的双 MAC 与首层 VLAN（ConnectX-5）',
    brief='v0（ConnectX-5）128 位紧凑组合匹配器：在单条 STE 里一次性同时比对 48 位目的 MAC、48 位源 MAC 与首层 VLAN，避免拆成两级流表查两次！',
    what='由于源+目的 MAC 已占 96 位，剩余 32 位只保留首层 VLAN、端口、L3 类型与环回标志（v1 重排版见 [[mlx5_ifc_ste_eth_l2_src_dst_v1_bits]]）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'smac_47_32': '16 位字段：源 MAC 地址高 16 比特（v0 按 16+32 拆）。',
        'smac_31_0': '32 位字段：源 MAC 地址低 32 比特。',
        'sx_sniffer': '1 位标志：发送方向抓包镜像标记。',
        'force_lb': '1 位标志：强制本地环回标记。',
        'functional_lb': '1 位标志：功能性片上环回标记。',
        'port': '1 位物理端口号（v0）。',
        'l3_type': '2 位编码：L3 协议类型。',
        'first_priority': '3 位字段：第一层 VLAN 优先级。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
    },
)

N[1316] = dict(
    expect='mlx5_ifc_ste_eth_l2_src_dst_v1_bits',
    zh='STE v1 匹配器：同时匹配源+目的双 MAC 与首层 VLAN（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l2_src_dst_bits]] 的 ConnectX-6 DX+（v1）重排版：把 `smac` 改成与 `dmac` 统一的 `47_16` + `15_0` 拆法以简化硬件提取，并将 `port` 扩为 2 位！',
    what='单条 STE 同时完成源 MAC、目的 MAC 与首层 VLAN 的精确匹配。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'smac_47_16': '32 位字段：源 MAC 地址高 32 比特（v1 改为 32+16 拆法）。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'functional_lb': '1 位标志：功能性片上环回标记。',
        'port': '2 位物理端口号（v1 扩展）。',
        'l3_type': '2 位编码：L3 协议类型。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型。',
        'first_priority': '3 位字段：第一层 VLAN 优先级。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
        'smac_15_0': '16 位字段：源 MAC 地址低 16 比特。',
    },
)

N[1317] = dict(
    expect='mlx5_ifc_ste_eth_l3_ipv4_5_tuple_bits',
    zh='STE v0 匹配器：IPv4 经典五元组 + TCP 标志/DSCP/ECN（ConnectX-5）',
    brief='v0（ConnectX-5）最高频的 128 位单表匹配器：单条 STE 直接打包目的 IP、源 IP、源端口、目的端口、IP 协议号（五元组），顺带覆盖全部 9 个 TCP 控制位、DSCP、ECN 与分片标志！',
    what='用于防火墙 ACL、NAT、负载均衡与 RoCEv2（UDP 目的端口 4791 + DSCP/ECN）的一跳快速匹配（v1 演进版见 [[mlx5_ifc_ste_eth_l3_ipv4_5_tuple_v1_bits]]，注意 v0 目的 IP 在前、源 IP 在后，v1 调换了顺序）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'destination_address': '32 位目的 IPv4 地址（v0 排在第 0 双字）。',
        'source_address': '32 位源 IPv4 地址（v0 排在第 1 双字）。',
        'source_port': '16 位 L4 源端口号（TCP/UDP）。',
        'destination_port': '16 位 L4 目的端口号（TCP/UDP，RoCEv2 为 `4791`）。',
        'fragmented': '1 位标志：是否为 IPv4 分片包。',
        'first_fragment': '1 位标志：是否为首个分片（偏移量为 0 的分片）。',
        'ecn': '2 位字段：IPv4 ECN 拥塞通知位。',
        'tcp_ns': '1 位标志：TCP NS（Nonce Sum）拥塞保护位。',
        'tcp_cwr': '1 位标志：TCP CWR（拥塞窗口缩减）位。',
        'tcp_ece': '1 位标志：TCP ECE（ECN-Echo）位。',
        'tcp_urg': '1 位标志：TCP URG（紧急指针有效）位。',
        'tcp_ack': '1 位标志：TCP ACK（确认号有效）位。',
        'tcp_psh': '1 位标志：TCP PSH（立即推送）位。',
        'tcp_rst': '1 位标志：TCP RST（重置连接）位。',
        'tcp_syn': '1 位标志：TCP SYN（同步建连）位。',
        'tcp_fin': '1 位标志：TCP FIN（结束连接）位。',
        'dscp': '6 位字段：IPv4 DSCP 服务优先级（RoCEv2 PFC 关键字段）。',
        'protocol': '8 位字段：IPv4 协议号（TCP=6, UDP=17）。',
    },
)

N[1318] = dict(
    expect='mlx5_ifc_ste_eth_l3_ipv4_5_tuple_v1_bits',
    zh='STE v1 匹配器：IPv4 经典五元组 + L3/L4 校验位（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l3_ipv4_5_tuple_bits]] 的 ConnectX-6 DX+（v1）演进版：把 `source_address` 调到前面、`destination_address` 放后面（贴近网络报头自然顺序），将 `dscp`/`ecn` 相邻拼成完整 TOS 字节，并新增 `l3_ok` / `l4_ok` 校验位！',
    what='v1 世代 IPv4 五元组一步匹配主力模板。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'source_address': '32 位源 IPv4 地址（v1 排在第 0 双字）。',
        'destination_address': '32 位目的 IPv4 地址（v1 排在第 1 双字）。',
        'source_port': '16 位 L4 源端口号。',
        'destination_port': '16 位 L4 目的端口号。',
        'l4_ok': '1 位标志（v1 新增）：硬件确认 L4 报头合法。',
        'l3_ok': '1 位标志（v1 新增）：硬件确认 L3 报头合法。',
        'fragmented': '1 位标志：IPv4 分片标志。',
        'tcp_ns': '1 位 TCP NS 位。',
        'tcp_cwr': '1 位 TCP CWR 位。',
        'tcp_ece': '1 位 TCP ECE 位。',
        'tcp_urg': '1 位 TCP URG 位。',
        'tcp_ack': '1 位 TCP ACK 位。',
        'tcp_psh': '1 位 TCP PSH 位。',
        'tcp_rst': '1 位 TCP RST 位。',
        'tcp_syn': '1 位 TCP SYN 位。',
        'tcp_fin': '1 位 TCP FIN 位。',
        'dscp': '6 位 IPv4 DSCP 优先级。',
        'ecn': '2 位 IPv4 ECN 拥塞通知位（紧邻 `dscp` 构成完整 8 位 TOS）。',
        'protocol': '8 位 IPv4 协议号。',
    },
)

N[1319] = dict(
    expect='mlx5_ifc_ste_eth_l3_ipv6_dst_bits',
    zh='STE 匹配器：IPv6 128 位目的地址（v0/v1 通用）',
    brief='专门匹配单个 128 位 IPv6 目的地址（占满整条 STE 全部 128 位匹配槽），v0 与 v1 世代格式完全一致；如需同时匹配源+目的 IPv6 及端口，则串联 `ipv6_src` → `ipv6_dst` → `l4` 三级 STE。',
    what='IPv6 单个地址就占 128 位，因此无法像 IPv4 那样把五元组塞进一条 STE，而是独立成一个专用查找器。',
    life='v0/v1 通用 STE 协议匹配位域模板。',
    m={
        'dst_ip_127_96': '32 位字段：目的 IPv6 地址最高 32 位（bit 127..96）。',
        'dst_ip_95_64': '32 位字段：目的 IPv6 地址次高 32 位（bit 95..64）。',
        'dst_ip_63_32': '32 位字段：目的 IPv6 地址次低 32 位（bit 63..32）。',
        'dst_ip_31_0': '32 位字段：目的 IPv6 地址最低 32 位（bit 31..0）。',
    },
)

N[1320] = dict(
    expect='mlx5_ifc_ste_eth_l2_tnl_bits',
    zh='STE v0 匹配器：L2 隧道网络标识（VNI/GRE Key）与内层目的 MAC（ConnectX-5）',
    brief='v0（ConnectX-5）专用于多租户 Overlay 隧道（VXLAN/Geneve/NVGRE）的 128 位匹配器：把 32 位隧道租户 ID（`l2_tunneling_network_id`）与内层目的 MAC、VLAN 和封装类型打包在同一条 STE 里一步定位租户虚机！',
    what='在云数据中心中，用 VNI + 内层 DMAC 一跳定位目标 VF/容器是最经典的加速套路（v1 重排版见 [[mlx5_ifc_ste_eth_l2_tnl_v1_bits]]）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'l3_ethertype': '16 位字段：L3 以太网类型。',
        'l2_tunneling_network_id': '32 位隧道标识：VXLAN/Geneve 24 位 VNI（高 24 位）或 GRE 32 位 Key。',
        'ip_fragmented': '1 位标志：IP 分片标志。',
        'tcp_syn': '1 位标志：TCP SYN 标志。',
        'encp_type': '2 位编码：隧道封装类型（VXLAN/GRE/Geneve）。',
        'l3_type': '2 位编码：L3 协议类型。',
        'l4_type': '2 位编码：L4 协议类型。',
        'first_priority': '3 位字段：第一层 VLAN 优先级。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'gre_key_flag': '1 位标志：GRE 报头是否携带 Key 字段。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
    },
)

N[1321] = dict(
    expect='mlx5_ifc_ste_eth_l2_tnl_v1_bits',
    zh='STE v1 匹配器：L2 隧道网络标识与目的 MAC（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l2_tnl_bits]] 的 ConnectX-6 DX+（v1）重排版：将 32 位 `l2_tunneling_network_id` 提到第 0 双字、紧跟目的 MAC 与第一层 VLAN。',
    what='v1 世代云虚拟化 VXLAN/Geneve/GRE 租户分流核心模板。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'l2_tunneling_network_id': '32 位隧道网络 ID（VNI 或 GRE Key，v1 提到首双字）。',
        'dmac_47_16': '32 位字段：目的 MAC 地址高 32 比特。',
        'dmac_15_0': '16 位字段：目的 MAC 地址低 16 比特。',
        'l3_ethertype': '16 位字段：L3 以太网类型。',
        'ip_fragmented': '1 位标志：IP 分片标志。',
        'encp_type': '2 位编码：隧道封装类型。',
        'l3_type': '2 位编码：L3 协议类型。',
        'l4_type': '2 位编码：L4 协议类型。',
        'first_vlan_qualifier': '2 位编码：第一层 VLAN 类型。',
        'first_priority': '3 位字段：第一层 VLAN 优先级。',
        'first_cfi': '1 位字段：第一层 VLAN CFI/DEI 位。',
        'first_vlan_id': '12 位字段：第一层 VLAN ID。',
    },
)

N[1322] = dict(
    expect='mlx5_ifc_ste_eth_l3_ipv6_src_bits',
    zh='STE 匹配器：IPv6 128 位源地址（v0/v1 通用）',
    brief='专门匹配单个 128 位 IPv6 源地址（与 [[mlx5_ifc_ste_eth_l3_ipv6_dst_bits]] 成对使用），v0 与 v1 世代格式完全一致。',
    what='IPv6 源地址匹配专用 128 位查找器。',
    life='v0/v1 通用 STE 协议匹配位域模板。',
    m={
        'src_ip_127_96': '32 位字段：源 IPv6 地址最高 32 位（bit 127..96）。',
        'src_ip_95_64': '32 位字段：源 IPv6 地址次高 32 位（bit 95..64）。',
        'src_ip_63_32': '32 位字段：源 IPv6 地址次低 32 位（bit 63..32）。',
        'src_ip_31_0': '32 位字段：源 IPv6 地址最低 32 位（bit 31..0）。',
    },
)

N[1323] = dict(
    expect='mlx5_ifc_ste_eth_l3_ipv4_misc_bits',
    zh='STE v0 匹配器：IPv4 杂项报头字段（TTL/IHL/ID/分片偏移/校验和，ConnectX-5）',
    brief='v0（ConnectX-5）对 [[mlx5_ifc_ste_eth_l3_ipv4_5_tuple_bits]] 的补充匹配器：当规则需要精细过滤 IPv4 版本、头长 `ihl`、总长度、分片 ID/偏移、`time_to_live` 或校验和时使用！',
    what='ConnectX-6 DX+ 对应重排并扩展 `voq_internal_prio` 的版本见 [[mlx5_ifc_ste_eth_l3_ipv4_misc_v1_bits]]。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'version': '4 位字段：IPv4 版本号（恒为 `4`）。',
        'ihl': '4 位字段：IPv4 报头长度（单位 32 位字，无选项时为 `5`）。',
        'total_length': '16 位字段：IPv4 报文总字节长度。',
        'identification': '16 位字段：IPv4 分片重组标识符（ID）。',
        'flags': '3 位字段：IPv4 分片控制标志（Reserved/DF/MF）。',
        'fragment_offset': '13 位字段：IPv4 分片偏移量（单位 8 字节）。',
        'time_to_live': '8 位字段：IPv4 生存时间（TTL）。',
        'checksum': '16 位字段：IPv4 报头校验和。',
    },
)

N[1324] = dict(
    expect='mlx5_ifc_ste_eth_l3_ipv4_misc_v1_bits',
    zh='STE v1 匹配器：IPv4 杂项报头字段 + 内部 VOQ 优先级（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l3_ipv4_misc_bits]] 的 ConnectX-6 DX+（v1）演进版：重排了 IPv4 字段顺序，并在末尾新增 4 位片上虚拟输出队列优先级 `voq_internal_prio`！',
    what='常用于深度包检测、TTL=0/1 异常拦截或片上 QoS 队列优先级匹配。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'identification': '16 位 IPv4 分片标识符（ID）。',
        'flags': '3 位 IPv4 分片标志（DF/MF）。',
        'fragment_offset': '13 位 IPv4 分片偏移量。',
        'total_length': '16 位 IPv4 报文总长度。',
        'checksum': '16 位 IPv4 报头校验和。',
        'version': '4 位 IPv4 版本号。',
        'ihl': '4 位 IPv4 头部长度。',
        'time_to_live': '8 位 IPv4 TTL 生存时间。',
        'voq_internal_prio': '4 位字段（v1 新增）：网卡内部虚拟输出队列（VOQ）调度优先级。',
    },
)

N[1325] = dict(
    expect='mlx5_ifc_ste_eth_l4_bits',
    zh='STE v0 匹配器：L4 端口/TCP 标志与 IPv6 报头扩展字段（ConnectX-5）',
    brief='v0（ConnectX-5）专用于 L4（TCP/UDP）及 IPv6 公共属性的 128 位匹配器：涵盖源/目的端口、全部 9 位 TCP 标志、TCP 头部长度，同时顺带承载 IPv6 的 `hop_limit`、`payload_length`、`flow_label` 与 `dscp`/`ecn`！',
    what='因为 IPv6 源/目的地址已各自占满一条 STE，IPv6 报头里剩下的非地址字段就统一搭车放在本 L4 匹配器里（v1 增强版见 [[mlx5_ifc_ste_eth_l4_v1_bits]]）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'fragmented': '1 位标志：IP 分片标志。',
        'first_fragment': '1 位标志：首个 IP 分片标志。',
        'protocol': '8 位字段：L4 协议号（IPv4 Protocol / IPv6 Next Header）。',
        'dst_port': '16 位字段：L4 目的端口号（TCP/UDP）。',
        'ipv6_version': '4 位字段：IPv6 版本号（`6`）。',
        'ecn': '2 位字段：IP ECN 拥塞通知位。',
        'tcp_ns': '1 位 TCP NS 位。',
        'tcp_cwr': '1 位 TCP CWR 位。',
        'tcp_ece': '1 位 TCP ECE 位。',
        'tcp_urg': '1 位 TCP URG 位。',
        'tcp_ack': '1 位 TCP ACK 位。',
        'tcp_psh': '1 位 TCP PSH 位。',
        'tcp_rst': '1 位 TCP RST 位。',
        'tcp_syn': '1 位 TCP SYN 位。',
        'tcp_fin': '1 位 TCP FIN 位。',
        'src_port': '16 位字段：L4 源端口号（TCP/UDP）。',
        'ipv6_payload_length': '16 位字段：IPv6 报头载荷字节长度。',
        'ipv6_hop_limit': '8 位字段：IPv6 跳数限制（Hop Limit）。',
        'dscp': '6 位字段：IP DSCP 优先级。',
        'tcp_data_offset': '4 位字段：TCP 头部长度（Data Offset，单位 32 位字）。',
        'flow_label': '20 位字段：IPv6 流标签（Flow Label）。',
    },
)

N[1326] = dict(
    expect='mlx5_ifc_ste_eth_l4_v1_bits',
    zh='STE v1 匹配器：L4 端口/TCP 标志与 IPv6 报头字段（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l4_bits]] 的 ConnectX-6 DX+（v1）演进版：把 `src_port`/`dst_port` 并排整合在同一双字，拼齐 `dscp`/`ecn`，并新增 `l3_ok` / `l4_ok` 校验合法标志！',
    what='v1 世代 IPv6 完整五元组匹配管线的收尾匹配器（注意字段名缩写为 `ipv6_paylen`）。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'ipv6_version': '4 位 IPv6 版本号。',
        'dscp': '6 位 IP DSCP 优先级。',
        'ecn': '2 位 IP ECN 拥塞通知位。',
        'ipv6_hop_limit': '8 位 IPv6 跳数限制。',
        'protocol': '8 位 L4 协议号。',
        'src_port': '16 位 L4 源端口号。',
        'dst_port': '16 位 L4 目的端口号。',
        'first_fragment': '1 位首分片标志。',
        'flow_label': '20 位 IPv6 流标签。',
        'tcp_data_offset': '4 位 TCP 头部长度（Data Offset）。',
        'l4_ok': '1 位标志（v1 新增）：硬件确认 L4 报头合法。',
        'l3_ok': '1 位标志（v1 新增）：硬件确认 L3 报头合法。',
        'fragmented': '1 位 IP 分片标志。',
        'tcp_ns': '1 位 TCP NS 位。',
        'tcp_cwr': '1 位 TCP CWR 位。',
        'tcp_ece': '1 位 TCP ECE 位。',
        'tcp_urg': '1 位 TCP URG 位。',
        'tcp_ack': '1 位 TCP ACK 位。',
        'tcp_psh': '1 位 TCP PSH 位。',
        'tcp_rst': '1 位 TCP RST 位。',
        'tcp_syn': '1 位 TCP SYN 位。',
        'tcp_fin': '1 位 TCP FIN 位。',
        'ipv6_paylen': '16 位 IPv6 载荷长度（对应 v0 的 `ipv6_payload_length`）。',
    },
)

N[1327] = dict(
    expect='mlx5_ifc_ste_eth_l4_misc_bits',
    zh='STE v0 匹配器：L4 杂项字段（TCP 序号/确认号/窗口与 UDP 长度，ConnectX-5）',
    brief='v0（ConnectX-5）128 位 L4 深度字段匹配器：完整涵盖校验和、UDP 长度、TCP 32 位序列号、32 位确认号、紧急指针与接收窗口大小。',
    what='常用于硬件状态防火墙精细校验 TCP 序号窗口（v1 倒序重排版见 [[mlx5_ifc_ste_eth_l4_misc_v1_bits]]）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'checksum': '16 位字段：TCP 或 UDP 校验和。',
        'length': '16 位字段：UDP 报头长度字段。',
        'seq_num': '32 位字段：TCP 序列号（Sequence Number）。',
        'ack_num': '32 位字段：TCP 确认号（Acknowledgment Number）。',
        'urgent_pointer': '16 位字段：TCP 紧急指针（Urgent Pointer）。',
        'window_size': '16 位字段：TCP 接收窗口大小（Window Size）。',
    },
)

N[1328] = dict(
    expect='mlx5_ifc_ste_eth_l4_misc_v1_bits',
    zh='STE v1 匹配器：L4 杂项字段（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_eth_l4_misc_bits]] 的 ConnectX-6 DX+（v1）版本：包含完全相同的 6 个 L4 字段，但按硬件解析器管线需求将 4 个 32 位双字的排布顺序整体反转（窗口/紧急指针在前，长度/校验和在后）。',
    what='体现 v0 与 v1 硬件位域排布差异的典型范例，驱动必须根据 [[mlx5_ifc_steering_format_version]] 严格隔离使用。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'window_size': '16 位 TCP 接收窗口大小（v1 移至首双字高 16 位）。',
        'urgent_pointer': '16 位 TCP 紧急指针。',
        'ack_num': '32 位 TCP 确认号。',
        'seq_num': '32 位 TCP 序列号。',
        'length': '16 位 UDP 报文长度。',
        'checksum': '16 位 TCP/UDP 校验和。',
    },
)

N[1329] = dict(
    expect='mlx5_ifc_ste_mpls_bits',
    zh='STE v0 匹配器：MPLS 多层标签栈（ConnectX-5）',
    brief='v0（ConnectX-5）128 位 MPLS 匹配器：精细拆解第 0 层标签（Label/EXP/BoS/TTL），以 32 位完整槽匹配第 1、2 层标签，并用尾部 10 位标明多达 5 层标签栈（MPLS 0~4）的存在性与栈底位！',
    what='面向电信骨干网与 MPLS VPN 硬件转发卸载（v1 演进版见 [[mlx5_ifc_ste_mpls_v1_bits]]）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'mpls0_label': '20 位字段：最外层（第 0 层）MPLS 标签值。',
        'mpls0_exp': '3 位字段：第 0 层 MPLS EXP/TC 优先级。',
        'mpls0_s_bos': '1 位标志：第 0 层 MPLS 栈底标志（S/BoS）。',
        'mpls0_ttl': '8 位字段：第 0 层 MPLS TTL。',
        'mpls1_label': '32 位完整槽：第 1 层 MPLS 32 位完整标签条目（含 Label+EXP+S+TTL）。',
        'mpls2_label': '32 位完整槽：第 2 层 MPLS 32 位完整标签条目。',
        'mpls4_s_bit': '1 位标志：第 4 层 MPLS 标签栈底位。',
        'mpls4_qualifier': '1 位标志：报文存在第 4 层 MPLS 标签。',
        'mpls3_s_bit': '1 位标志：第 3 层 MPLS 标签栈底位。',
        'mpls3_qualifier': '1 位标志：报文存在第 3 层 MPLS 标签。',
        'mpls2_s_bit': '1 位标志：第 2 层 MPLS 标签栈底位。',
        'mpls2_qualifier': '1 位标志：报文存在第 2 层 MPLS 标签。',
        'mpls1_s_bit': '1 位标志：第 1 层 MPLS 标签栈底位。',
        'mpls1_qualifier': '1 位标志：报文存在第 1 层 MPLS 标签。',
        'mpls0_s_bit': '1 位标志：第 0 层 MPLS 标签栈底位副本。',
        'mpls0_qualifier': '1 位标志：报文存在第 0 层 MPLS 标签。',
    },
)

N[1330] = dict(
    expect='mlx5_ifc_ste_mpls_v1_bits',
    zh='STE v1 匹配器：MPLS 多层标签栈 + `mpls_ok`（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_mpls_bits]] 的 ConnectX-6 DX+（v1）演进版：将 5 层标签存在/栈底标志提到首双字，并新增 1 位硬件解析有效标志 `mpls_ok`！',
    what='v1 世代 MPLS-over-Eth / MPLS-over-GRE / MPLS-over-UDP 标签栈匹配模板。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'mpls_ok': '1 位标志（v1 新增）：硬件确认 MPLS 标签栈解析合法无误。',
        'mpls4_s_bit': '1 位第 4 层 MPLS 栈底位。',
        'mpls4_qualifier': '1 位第 4 层 MPLS 存在标志。',
        'mpls3_s_bit': '1 位第 3 层 MPLS 栈底位。',
        'mpls3_qualifier': '1 位第 3 层 MPLS 存在标志。',
        'mpls2_s_bit': '1 位第 2 层 MPLS 栈底位。',
        'mpls2_qualifier': '1 位第 2 层 MPLS 存在标志。',
        'mpls1_s_bit': '1 位第 1 层 MPLS 栈底位。',
        'mpls1_qualifier': '1 位第 1 层 MPLS 存在标志。',
        'mpls0_s_bit': '1 位第 0 层 MPLS 栈底位。',
        'mpls0_qualifier': '1 位第 0 层 MPLS 存在标志。',
        'mpls0_label': '20 位第 0 层 MPLS 标签值。',
        'mpls0_exp': '3 位第 0 层 MPLS EXP/TC 优先级。',
        'mpls0_s_bos': '1 位第 0 层 MPLS 栈底标志。',
        'mpls0_ttl': '8 位第 0 层 MPLS TTL。',
        'mpls1_label': '32 位第 1 层 MPLS 完整标签条目。',
        'mpls2_label': '32 位第 2 层 MPLS 完整标签条目。',
    },
)

N[1331] = dict(
    expect='mlx5_ifc_ste_register_0_bits',
    zh='STE 匹配器：硬件元数据寄存器组 0（`reg_c_0..3`，v0/v1 通用）',
    brief='专门匹配网卡转发管线内部前 4 个 32 位元数据寄存器（对应 [[mlx5_ifc_dr_match_set_misc2_bits]] 的 `metadata_reg_c_0..3`），用于多级流表间传递连接跟踪区号、vPort ID、ASO 限速颜色等内部状态！',
    what='硬件内部把每两个 32 位 `reg_c` 寄存器合称为一个 64 位 `register_N`（高 32 位 `_h` + 低 32 位 `_l`），本结构匹配前 2 对（共 4 个 32 位寄存器），后 2 对见 [[mlx5_ifc_ste_register_1_bits]]。',
    life='v0/v1 通用 STE 元数据寄存器匹配位域模板。',
    m={
        'register_0_h': '32 位字段：硬件元数据寄存器 `reg_c_0`（常承载源 vPort 与 Zone 标识）。',
        'register_0_l': '32 位字段：硬件元数据寄存器 `reg_c_1`。',
        'register_1_h': '32 位字段：硬件元数据寄存器 `reg_c_2`。',
        'register_1_l': '32 位字段：硬件元数据寄存器 `reg_c_3`。',
    },
)

N[1332] = dict(
    expect='mlx5_ifc_ste_register_1_bits',
    zh='STE 匹配器：硬件元数据寄存器组 1（`reg_c_4..7`，v0/v1 通用）',
    brief='接续 [[mlx5_ifc_ste_register_0_bits]]，匹配网卡内部后 4 个 32 位元数据寄存器（对应 `metadata_reg_c_4..7`）。',
    what='常用于多表串联传递自定义状态、隧道元信息或 ASO 引擎返回结果。',
    life='v0/v1 通用 STE 元数据寄存器匹配位域模板。',
    m={
        'register_2_h': '32 位字段：硬件元数据寄存器 `reg_c_4`。',
        'register_2_l': '32 位字段：硬件元数据寄存器 `reg_c_5`。',
        'register_3_h': '32 位字段：硬件元数据寄存器 `reg_c_6`。',
        'register_3_l': '32 位字段：硬件元数据寄存器 `reg_c_7`。',
    },
)

N[1333] = dict(
    expect='mlx5_ifc_ste_gre_bits',
    zh='STE v0 匹配器：GRE 隧道报头完整字段（ConnectX-5）',
    brief='v0（ConnectX-5）128 位 GRE（RFC 2784/2890）隧道头匹配器：完整覆盖 C/K/S 存在标志、路由递归、版本号、载荷协议、校验和/偏移、32 位 GRE Key 与 32 位序列号！',
    what='ConnectX-6 DX+ 对应精简版见 [[mlx5_ifc_ste_gre_v1_bits]]（v1 去掉了校验和/偏移与序列号字段以简化硬件比较器）。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'gre_c_present': '1 位标志：GRE Checksum Present（C）位。',
        'gre_k_present': '1 位标志：GRE Key Present（K）位。',
        'gre_s_present': '1 位标志：GRE Sequence Number Present（S）位。',
        'strict_src_route': '1 位标志：GRE 严格源路由位（旧 RFC 1701）。',
        'recur': '3 位字段：GRE 递归封装深度控制字段。',
        'flags': '5 位字段：GRE 扩展标志保留位。',
        'version': '3 位字段：GRE 版本号（标准 GRE 为 `0`，PPTP GRE 为 `1`）。',
        'gre_protocol': '16 位字段：GRE 封装的内层协议 EtherType（如 IPv4 `0x0800` / TEB `0x6558`）。',
        'checksum': '16 位字段：GRE 可选校验和（`C=1` 时有效）。',
        'offset': '16 位字段：GRE 可选路由偏移量。',
        'gre_key_h': '24 位字段：32 位 GRE Key 的高 24 比特（`K=1` 时有效）。',
        'gre_key_l': '8 位字段：32 位 GRE Key 的低 8 比特。',
        'seq_num': '32 位字段：GRE 可选序列号（`S=1` 时有效）。',
    },
)

N[1334] = dict(
    expect='mlx5_ifc_ste_gre_v1_bits',
    zh='STE v1 匹配器：GRE 隧道报头精简字段（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_gre_bits]] 的 ConnectX-6 DX+（v1）版本：保留 GRE 首双字全部控制位/协议号及第 2 双字的 32 位 GRE Key，将极少用于硬件匹配的 `checksum`/`offset`（第 1 双字）和 `seq_num`（第 3 双字）改回硬件保留区！',
    what='作为本批次 `b23_mlx5ifc_2` 的最后一个结构体，下批次 `b23_mlx5ifc_3` 将从 `mlx5_ifc_ste_flex_parser_0_bits` 继续展开后续 STE 匹配器与核心 QP 上下文 `mlx5_ifc_qpc_bits`！',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'gre_c_present': '1 位标志：GRE Checksum Present（C）位。',
        'gre_k_present': '1 位标志：GRE Key Present（K）位。',
        'gre_s_present': '1 位标志：GRE Sequence Number Present（S）位。',
        'strict_src_route': '1 位标志：GRE 严格源路由位。',
        'recur': '3 位字段：GRE 递归封装深度控制。',
        'flags': '5 位字段：GRE 标志位。',
        'version': '3 位字段：GRE 版本号。',
        'gre_protocol': '16 位字段：GRE 封装载荷协议类型（EtherType）。',
        'gre_key_h': '24 位字段：32 位 GRE Key 的高 24 比特。',
        'gre_key_l': '8 位字段：32 位 GRE Key 的低 8 比特。',
    },
)
