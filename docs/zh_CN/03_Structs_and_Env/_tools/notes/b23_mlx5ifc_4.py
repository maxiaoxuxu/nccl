# -*- coding: utf-8 -*-
"""第 28 批次（b23_mlx5ifc_4，全库收官）：C24 第 4/4 批 —— LAG/RoCE 地址表、流表 FTE、QoS、HCA 生命周期、UAR/EQ/PD/UMEM/WQ/RMP、加密与 NOP（mlx5_ifc.h 第 3991~5691 行）

覆盖范围：
  起点 [tid 1423] mlx5_ifc_lagc_bits (mlx5_ifc.h:3991)
  终点 [tid 1571] mlx5_ifc_nop_out_bits (mlx5_ifc.h:5684)
  单文件 mlx5_ifc.h 末段至文件尾，共 149 个类型（0 个 copyOf）、880 个成员键（其中 415 个 reserved_* 自动 auto，本文件补齐全部 465 个有效成员；CHAPTER_INTRO['C24'] 已在 b23_mlx5ifc_1.py 中完成，此处不重复写）。
"""

N = {}

# =====================================================================
# 第一部分：LAG 聚合、AV-QP 映射、TIS 修改、RoCE 地址表与硬件改写动作（tid 1423~1440）
# =====================================================================

N[1423] = dict(
    expect='mlx5_ifc_lagc_bits',
    zh='双口/多口链路聚合上下文（LAG Context, LAGC）',
    brief='描述 ConnectX 多物理端口链路聚合（Bonding / LAG）的实时运行状态：当前是否处于聚合态 `lag_state` 以及逻辑端口 1/2 实际映射到的物理发包端口亲和性！',
    what='当双口 ConnectX 网卡配置为 Active-Active 或 Active-Backup 聚合模式时，软件通过 `MLX5_CMD_OP_QUERY_LAG`（`0x842`）读回本结构，判断两条物理链路哪条存活、是否发生故障重映射。',
    life='内嵌于 [[mlx5_ifc_query_lag_out_bits.ctx]]。',
    m={
        'lag_state': '3 位状态码：当前 LAG 聚合工作状态（如关闭、Active-Backup 或 Active-Active）。',
        'tx_remap_affinity_2': '4 位物理口映射：逻辑端口 2 的出站流量实际重映射到的物理端口号（故障切换时可指向存活口）。',
        'tx_remap_affinity_1': '4 位物理口映射：逻辑端口 1 的出站流量实际重映射到的物理端口号。',
    },
)

N[1424] = dict(
    expect='mlx5_ifc_query_lag_out_bits',
    zh='查询链路聚合状态命令输出包（`QUERY_LAG_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_LAG`（`0x842`）的响应包，返回命令状态与内嵌的 [[mlx5_ifc_lagc_bits]]。',
    what='与 [[mlx5_ifc_query_lag_in_bits]] 成对使用。',
    life='`QUERY_LAG` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 表示成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'ctx': '内嵌 [[mlx5_ifc_lagc_bits]]，承载固件读回的实时 LAG 聚合状态与端口亲和映射。',
    },
)

N[1425] = dict(
    expect='mlx5_ifc_query_lag_in_bits',
    zh='查询链路聚合状态命令输入包（`QUERY_LAG_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_LAG`（`0x842`）的 16 字节输入包。',
    what='无额外参数，直接查询本物理卡的 LAG 聚合上下文。',
    life='`QUERY_LAG` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_LAG`（`0x842`）。',
        'op_mod': '16 位操作子模式（通常填 `0`）。',
    },
)

N[1426] = dict(
    expect='mlx5_ifc_av_qp_mapping_bits',
    zh='地址向量与 QP 映射对象上下文（AV-QP Mapping）',
    brief='定义经通用对象 `MLX5_OBJ_TYPE_AV_QP_MAPPING` 管理的地址向量与队列号映射关系，将特定 `qpn` 关联到远端 [[mlx5_ifc_ud_av_bits]] 地址向量。',
    what='内嵌于创建与查询 AV-QP 映射通用对象命令中。',
    life='通用 DevX 对象上下文标尺。',
    m={
        'modify_field_select': '64 位修改位掩码。',
        'qpn': '32 位（低 24 位有效）关联的硬件 QP 编号。',
        'remote_address_vector': '内嵌 [[mlx5_ifc_ud_av_bits]]，描述关联的远端地址向量（SL、SGID 索引与 16B GID/IP）。',
    },
)

N[1427] = dict(
    expect='mlx5_ifc_create_av_qp_mapping_in_bits',
    zh='创建 AV-QP 映射通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_AV_QP_MAPPING`）与 [[mlx5_ifc_av_qp_mapping_bits]] 的创建请求包。',
    what='用于向固件建立 AV 到 QP 的硬件映射。',
    life='`CREATE_GENERAL_OBJECT(AV_QP_MAPPING)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'mapping': 'AV-QP 映射配置上下文（[[mlx5_ifc_av_qp_mapping_bits]]）。',
    },
)

N[1428] = dict(
    expect='mlx5_ifc_query_av_qp_mapping_out_bits',
    zh='查询 AV-QP 映射通用对象命令输出包',
    brief='组合通用对象输出头与 [[mlx5_ifc_av_qp_mapping_bits]] 的查询应答包。',
    what='读回已创建的 AV-QP 映射对象内容。',
    life='`QUERY_GENERAL_OBJECT(AV_QP_MAPPING)` 输出缓冲区标尺。',
    m={
        'hdr': '通用对象输出命令头（[[mlx5_ifc_general_obj_out_cmd_hdr_bits]]）。',
        'obj': '固件回填的 AV-QP 映射上下文（[[mlx5_ifc_av_qp_mapping_bits]]）。',
    },
)

N[1429] = dict(
    expect='mlx5_ifc_modify_tis_out_bits',
    zh='修改发送传输接口命令输出包（`MODIFY_TIS_OUT`）',
    brief='`MLX5_CMD_OP_MODIFY_TIS`（`0x913`）的固件应答包，返回状态码与诊断码。',
    what='确认对指定 TIS 的 LAG 亲和口或优先级热更新生效。',
    life='`MODIFY_TIS` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1430] = dict(
    expect='mlx5_ifc_modify_tis_bitmask_bits',
    zh='修改 TIS 可选字段选择位掩码',
    brief='内嵌于 [[mlx5_ifc_modify_tis_in_bits.bitmask]]，用于勾选本次 `MODIFY_TIS` 要更新 [[mlx5_ifc_tisc_bits]] 中的哪几项（LAG 发包口亲和、严格亲和开关或优先级）。',
    what='与 QP 改态的 `opt_param_mask` 同理，防止未勾选字段的零值误覆盖原配置。',
    life='内嵌于 [[mlx5_ifc_modify_tis_in_bits]]。',
    m={
        'lag_tx_port_affinity': '1 位掩码：生效 [[mlx5_ifc_tisc_bits.lag_tx_port_affinity]] 修改。',
        'strict_lag_tx_port_affinity': '1 位掩码：生效 [[mlx5_ifc_tisc_bits.strict_lag_tx_port_affinity]] 修改。',
        'prio': '1 位掩码：生效 [[mlx5_ifc_tisc_bits.prio]] 修改。',
    },
)

N[1431] = dict(
    expect='mlx5_ifc_modify_tis_in_bits',
    zh='修改发送传输接口命令输入包（`MODIFY_TIS_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_MODIFY_TIS`（`0x913`）的输入包，按 `tisn` 动态调整已有 TIS 的 LAG 发包端口亲和性或流量优先级。',
    what='与上一批的 [[mlx5_ifc_tisc_bits]] 和 [[mlx5_ifc_query_tis_in_bits]] 形成完整 TIS 管理闭环。',
    life='`MODIFY_TIS` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_MODIFY_TIS`（`0x913`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'tisn': '24 位目标发送传输接口编号（TISN）。',
        'bitmask': '内嵌 [[mlx5_ifc_modify_tis_bitmask_bits]]，勾选本次修改字段。',
        'ctx': '内嵌 [[mlx5_ifc_tisc_bits]]，携带新配置值。',
    },
)

N[1432] = dict(
    expect='roce_version',
    zh='RoCE 协议版本固件编码枚举',
    brief='对应 [[mlx5_ifc_roce_addr_layout_bits.roce_version]] 的固件编码：区分基于 L2 以太网帧的 **RoCEv1（`0`）** 与基于 IP+UDP 4791 可跨三层路由的 **RoCEv2（`2`）**！',
    what='与 NCCL 环境变量 [[env:NCCL_IB_ROCE_VERSION_NUM]] 及 C12 `net_ib.cc` 选择 RoCEv2 GID 的逻辑直接呼应。',
    life='RoCE GID 地址表项版本枚举。',
    m={
        'MLX5_ROCE_VERSION_1': '数值 `0`：RoCEv1（不可跨三层路由器，仅同二层广播域有效）。',
        'MLX5_ROCE_VERSION_2': '数值 `2`：RoCEv2（封装在 IP/UDP 4791 内，现代大规模 AI 集群标准协议）。',
    },
)

N[1433] = dict(
    expect='mlx5_ifc_roce_addr_layout_bits',
    zh='RoCE GID 地址表项硬件布局（源 IP/MAC/VLAN/版本）',
    brief='ConnectX 芯片内部 RoCE 地址表（GID Table）单条表项的完整硬件格式：记录本端 128 位源 IP/GID、48 位本端源 MAC、VLAN ID 与是否允许无 VLAN、IPv4/IPv6 类型以及 RoCEv1/v2 版本！',
    what=(
        '当我们在 C12/C16/C23 里通过 [[env:NCCL_IB_GID_INDEX]] 指定某个 `sgid_index` 时，网卡芯片正是拿这个下标去查这张表的对应表项，'
        '自动把 `source_mac_*`、`vlan_id`、`source_l3_address` 与 `roce_version` 封装进每一个出站 RoCEv2 数据包的以太网/IP/UDP 头部！'
    ),
    life='作为 [[mlx5_ifc_query_roce_address_out_bits.roce_address]] 数组元素由 `QUERY_ROCE_ADDRESS` 返回。',
    m={
        'source_l3_address': '4 个 32 位双字（共 128 位）：本端 GID / IPv6 地址（IPv4 映射地址位于最低 32 位）。',
        'rx_allow_untagged': '1 位开关：接收侧是否放行不带 VLAN 标签的入站报文匹配此 GID。',
        'vlan_valid': '1 位标志：本表项是否绑定了有效 VLAN 标签。',
        'vlan_id': '12 位 VLAN ID（仅 `vlan_valid=1` 时生效）。',
        'source_mac_47_32': '16 位高段：本端发包源 MAC 地址高 16 位。',
        'source_mac_31_0': '32 位低段：本端发包源 MAC 地址低 32 位。',
        'roce_l3_type': '4 位编码：三层地址类型（IPv4 还是 IPv6）。',
        'roce_version': '8 位版本码：该 GID 条目对应的协议版本（参见 [[roce_version]]：`0`=RoCEv1、`2`=RoCEv2）。',
    },
)

N[1434] = dict(
    expect='mlx5_ifc_query_roce_address_out_bits',
    zh='查询 RoCE 地址表命令输出包（`QUERY_ROCE_ADDRESS_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_ROCE_ADDRESS`（`0x760`）的响应包，返回状态码、返回表项数 `roce_address_num` 及变长 [[mlx5_ifc_roce_addr_layout_bits]] 数组。',
    what='可查询单条或批量查询端口的 RoCE GID 表。',
    life='`QUERY_ROCE_ADDRESS` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'roce_address_num': '16 位数量：尾部 `roce_address[]` 实际包含的表项个数。',
        'roce_address': '变长数组（元素类型 [[mlx5_ifc_roce_addr_layout_bits]]）：固件读回的 RoCE GID 地址表条目。',
    },
)

N[1435] = dict(
    expect='mlx5_ifc_query_roce_address_in_bits',
    zh='查询 RoCE 地址表命令输入包（`QUERY_ROCE_ADDRESS_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_ROCE_ADDRESS`（`0x760`）的输入包，按物理端口 `vhca_port_num` 和表下标 `roce_address_index` 查取对应 RoCE GID 详情。',
    what='与 [[mlx5_ifc_query_roce_address_out_bits]] 成对使用。',
    life='`QUERY_ROCE_ADDRESS` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_ROCE_ADDRESS`（`0x760`）。',
        'op_mod': '16 位操作子模式。',
        'roce_address_index': '16 位下标：要查询的 RoCE GID 表项索引（对应 `sgid_index`）。',
        'vhca_port_num': '4 位物理端口号（从 `1` 开始）。',
    },
)

N[1436] = dict(
    expect='mlx5_ifc_dr_action_hw_set_bits',
    zh='Direct Rules v0 硬件改写微指令：`SET` / `ADD`（64 位）',
    brief='ConnectX-5（v0）SW Steering 写入 Header Modify ICM 内存的 64 位原生硬件微指令：`SET` 与 `ADD` 共用同一二进制格式，仅以 `opcode` 区分！',
    what='对比上一批固件命令版 [[mlx5_ifc_set_action_in_bits]]，本结构是直接写给硬件执行引擎的原生微码格式（v1 版见 [[mlx5_ifc_ste_double_action_set_v1_bits]]）。',
    life='v0 SW Steering 改写指令表元素。',
    m={
        'opcode': '8 位硬件微指令操作码（区分 `HW_SET` 赋值还是 `HW_ADD` 加减）。',
        'destination_field_code': '8 位目标报文字段/寄存器硬件编码。',
        'destination_left_shifter': '6 位目标左移起始比特位。',
        'destination_length': '5 位修改比特宽度（`0` 表示 32 位）。',
        'inline_data': '32 位立即数（`SET` 写入值或 `ADD` 增量值）。',
    },
)

N[1437] = dict(
    expect='mlx5_ifc_dr_action_hw_copy_bits',
    zh='Direct Rules v0 硬件改写微指令：`COPY`（64 位）',
    brief='ConnectX-5（v0）SW Steering 原生 64 位硬件按位拷贝微指令，从 `source_field_code` 移位提取并写入 `destination_field_code`。',
    what='v1 演进版见 [[mlx5_ifc_ste_double_action_copy_v1_bits]]。',
    life='v0 SW Steering 改写指令表元素。',
    m={
        'opcode': '8 位硬件微指令操作码（`HW_COPY`）。',
        'destination_field_code': '8 位目标字段硬件编码。',
        'destination_left_shifter': '6 位目标左移位数。',
        'destination_length': '6 位拷贝比特宽度。',
        'source_field_code': '8 位源字段硬件编码。',
        'source_left_shifter': '6 位源字段移位偏移。',
    },
)

N[1438] = dict(
    expect='mlx5_ifc_host_params_context_bits',
    zh='E-Switch 宿主机 PCIe 与 VF/PF 拓扑参数上下文',
    brief='内嵌于 [[mlx5_ifc_query_esw_functions_out_bits]]，汇报当前网卡所连接宿主机的编号、PF 的 VHCA ID 与使能状态、已启用/总计 SR-IOV VF 数量以及精确 PCIe BDF 地址！',
    what='在 BlueField DPU 或 Multi-Host 架构中，运行在 Arm 核或管理端的 E-Switch 控制器靠本结构掌握宿主机侧的全部虚拟网卡拓扑。',
    life='内嵌于 [[mlx5_ifc_query_esw_functions_out_bits]]。',
    m={
        'host_number': '8 位宿主机序号（Multi-Host 场景下区分不同物理主机）。',
        'host_pf_vhca_id_valid': '1 位标志：`host_pf_vhca_id` 字段是否有效。',
        'host_pf_disabled': '1 位标志：该宿主机 PF 功能是否已被禁用。',
        'host_num_of_vfs': '16 位数量：当前已激活启用的 SR-IOV VF 数量。',
        'host_total_vfs': '16 位上限：该 PF 硬件支持的最大 SR-IOV VF 总数。',
        'host_pci_bus': '16 位 PCIe 总线号（Bus）。',
        'host_pf_vhca_id': '16 位编号：该宿主机 PF 的硬件 VHCA ID。',
        'host_pci_device': '16 位 PCIe 设备号（Device）。',
        'host_pci_function': '16 位 PCIe 功能号（Function）。',
    },
)

N[1439] = dict(
    expect='mlx5_ifc_query_esw_functions_in_bits',
    zh='查询 E-Switch 功能拓扑命令输入包（`QUERY_ESW_FUNCTIONS_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_ESW_FUNCTIONS`（`0x740`）的 16 字节输入包。',
    what='与 [[mlx5_ifc_query_esw_functions_out_bits]] 成对使用。',
    life='`QUERY_ESW_FUNCTIONS` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_ESW_FUNCTIONS`（`0x740`）。',
        'op_mod': '16 位操作子模式。',
    },
)

N[1440] = dict(
    expect='mlx5_ifc_query_esw_functions_out_bits',
    zh='查询 E-Switch 功能拓扑命令输出包（`QUERY_ESW_FUNCTIONS_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_ESW_FUNCTIONS`（`0x740`）的响应包，返回宿主机参数上下文 [[mlx5_ifc_host_params_context_bits]] 及子功能使能位图 `host_sf_enable[]`。',
    what='用于 DPU / E-Switch 管理器发现宿主机侧全部 PF/VF/SF 状态。',
    life='`QUERY_ESW_FUNCTIONS` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'host_params_context': '内嵌 [[mlx5_ifc_host_params_context_bits]]，描述宿主机 PCIe 与 VF 参数。',
        'host_sf_enable': '变长 64 位位图数组：逐位标明哪些子功能（SubFunction, SF）当前处于启用状态。',
    },
)

# =====================================================================
# 第二部分：硬件流组（Flow Group）与流表项（FTE）设置命令（tid 1441~1454）
# =====================================================================

N[1441] = dict(
    expect='mlx5_ifc_create_flow_group_in_bits',
    zh='创建流组命令输入包（`CREATE_FLOW_GROUP_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_FLOW_GROUP`（`0x933`）的输入包，在指定 `table_type`/`table_id` 流表中划分出一个共享匹配掩码的连续流规则区间（Flow Group）。',
    what='固件管理流表（非 SW Steering）中必须先建 Flow Table → 再建 Flow Group → 最后在 Group 内写 FTE 规则。',
    life='`CREATE_FLOW_GROUP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_FLOW_GROUP`（`0x933`）。',
        'other_vport': '1 位开关：是否为其他虚拟端口建流组。',
        'vport_number': '16 位目标虚拟端口编号。',
        'table_type': '8 位流表域类型（`FS_FT_*`）。',
        'table_id': '24 位所属硬件流表 ID。',
    },
)

N[1442] = dict(
    expect='mlx5_ifc_create_flow_group_out_bits',
    zh='创建流组命令输出包（`CREATE_FLOW_GROUP_OUT`）',
    brief='`CREATE_FLOW_GROUP` 的响应包，返回固件分配的 24 位流组编号 `group_id`。',
    what='返回的 `group_id` 填入 [[mlx5_ifc_flow_context_bits.group_id]] 供插入流表项。',
    life='`CREATE_FLOW_GROUP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'group_id': '24 位编号：新流组在流表内的唯一 ID。',
    },
)

N[1443] = dict(
    expect='mlx5_ifc_destroy_flow_group_in_bits',
    zh='销毁流组命令输入包（`DESTROY_FLOW_GROUP_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_FLOW_GROUP`（`0x934`）的输入包，按 `table_type`/`table_id`/`group_id` 删除已清空的流组。',
    what='销毁前需先删除该流组下所有 FTE 规则。',
    life='`DESTROY_FLOW_GROUP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_FLOW_GROUP`（`0x934`）。',
        'other_vport': '1 位开关：是否操作其他虚拟端口。',
        'vport_number': '16 位目标虚拟端口编号。',
        'table_type': '8 位流表域类型。',
        'table_id': '24 位所属硬件流表 ID。',
        'group_id': '32 位（低 24 位有效）要销毁的流组 ID。',
    },
)

N[1444] = dict(
    expect='mlx5_ifc_dest_format_bits',
    zh='流表规则转发目标描述符（基础 8 字节格式）',
    brief='描述一条流表项（FTE）命中后的单个转发目标（类型 `destination_type` + 目标 ID `destination_id`，例如跳往某张下一级流表、某个 vPort 或某个 TIR），并可标记附带报文重封装！',
    what='内嵌于 [[mlx5_ifc_extended_dest_format_bits]] 与 [[mlx5_ifc_dest_format_flow_counter_list_auto_bits]]。',
    life='FTE 转发目标列表元素。',
    m={
        'destination_type': '8 位目标类型（参见 [[dr_devx_flow_dest_type]]：vPort / 下一级流表 / TIR）。',
        'destination_id': '24 位目标对象编号（如 `vport_number` / `table_id` / `tirn`）。',
        'packet_reformat': '1 位标志：转发至本目标时是否同时执行扩展目标里的 `packet_reformat_id` 重封装。',
    },
)

N[1445] = dict(
    expect='mlx5_ifc_extended_dest_format_bits',
    zh='流表规则扩展转发目标描述符（16 字节，含每目标独立重封装 ID）',
    brief='在基础 8 字节 [[mlx5_ifc_dest_format_bits]] 后追加 32 位 `packet_reformat_id`：允许一条多播/扇出流规则对不同目标分别套用不同的隧道封装头！',
    what='当 [[mlx5_ifc_flow_context_bits.extended_destination]] 置 `1` 时，FTE 目标数组改按本 16 字节扩展格式解析。',
    life='FTE 扩展转发目标列表元素。',
    m={
        'destination_entry': '基础转发目标描述符（[[mlx5_ifc_dest_format_bits]]）。',
        'packet_reformat_id': '32 位重封装上下文 ID（来自 [[mlx5_ifc_alloc_packet_reformat_context_out_bits.packet_reformat_id]]）。',
    },
)

N[1446] = dict(
    expect='mlx5_ifc_flow_counter_list_bits',
    zh='流表规则计数器引用项（8 字节）',
    brief='挂在 FTE 目标列表之后的计数器引用项，指定命中该规则时自动递增哪一个 32 位硬件流计数器 `flow_counter_id`。',
    what='内嵌于 [[mlx5_ifc_dest_format_flow_counter_list_auto_bits.flow_counter_list]]。',
    life='FTE 计数器列表元素。',
    m={
        'flow_counter_id': '32 位硬件流统计计数器编号（来自 [[mlx5_ifc_alloc_flow_counter_out_bits.flow_counter_id]]）。',
    },
)

N[1447] = dict(
    expect='mlx5_ifc_dest_format_flow_counter_list_auto_bits',
    zh='FTE 尾部转发目标 / 流计数器联合槽（8 字节）',
    brief='构成 [[mlx5_ifc_flow_context_bits.destination]] 变长数组的联合槽位：前 `destination_list_size` 项按 [[mlx5_ifc_dest_format_bits]] 解析，紧随其后的 `flow_counter_list_size` 项按 [[mlx5_ifc_flow_counter_list_bits]] 解析！',
    what='同一数组里紧凑串联转发目标与统计计数器，减少信箱结构碎片。',
    life='内嵌于 [[mlx5_ifc_flow_context_bits.destination]]。',
    m={
        'dest_format': '转发目标视图（[[mlx5_ifc_dest_format_bits]]）。',
        'flow_counter_list': '流计数器引用视图（[[mlx5_ifc_flow_counter_list_bits]]）。',
    },
)

N[1448] = dict(
    expect='mlx5_ifc_flow_context_bits',
    zh='流表项规则上下文（Flow Table Entry Context）',
    brief='内嵌于 [[mlx5_ifc_set_fte_in_bits.flow_context]] 的规则体：声明该规则归属的 `group_id`、命中后打上的 `flow_tag`、动作位图 `action`（转发/计数等）以及尾部变长目标与计数器列表！',
    what='完整描述一条固件流表规则在命中后要做什么。',
    life='内嵌于 [[mlx5_ifc_set_fte_in_bits]]。',
    m={
        'group_id': '32 位所属流组 ID（来自 [[mlx5_ifc_create_flow_group_out_bits.group_id]]）。',
        'flow_tag': '24 位自定义流标签值。',
        'action': '16 位动作位图（如 `MLX5_FLOW_CONTEXT_ACTION_FWD_DEST | COUNT`，见 `匿名枚举@mlx5_ifc.h:4349`）。',
        'extended_destination': '1 位开关：为 `1` 时尾部转发目标采用 16 字节 [[mlx5_ifc_extended_dest_format_bits]]；为 `0` 采用 8 字节基础格式。',
        'destination_list_size': '24 位数量：尾部转发目标条目总数。',
        'flow_counter_list_size': '24 位数量：紧随目标列表之后的流计数器引用条目总数。',
        'destination': '变长联合数组（元素类型 [[mlx5_ifc_dest_format_flow_counter_list_auto_bits]]），顺序存放全部转发目标与流计数器。',
    },
)

N[1449] = dict(
    expect='mlx5_ifc_set_fte_in_bits',
    zh='写入/更新流表项命令输入包（`SET_FTE_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_SET_FLOW_TABLE_ENTRY`（`0x936`）的输入包，按 `table_type`/`table_id`/`flow_index` 写入或更新一条完整流规则 [[mlx5_ifc_flow_context_bits]]。',
    what='删除同一规则时对应使用后文的 [[mlx5_ifc_delete_fte_in_bits]]。',
    life='`SET_FLOW_TABLE_ENTRY` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_SET_FLOW_TABLE_ENTRY`（`0x936`）。',
        'op_mod': '16 位操作子模式（区分新建规则还是原地修改规则）。',
        'other_vport': '1 位开关：是否操作其他虚拟端口流表。',
        'vport_number': '16 位目标虚拟端口编号。',
        'table_type': '8 位流表域类型。',
        'table_id': '24 位目标硬件流表 ID。',
        'flow_index': '32 位槽位号：规则在流表中的插入下标。',
        'flow_context': '内嵌 [[mlx5_ifc_flow_context_bits]]，携带完整动作与转发目标列表。',
    },
)

N[1450] = dict(
    expect='mlx5_ifc_set_fte_out_bits',
    zh='写入/更新流表项命令输出包（`SET_FTE_OUT`）',
    brief='`SET_FLOW_TABLE_ENTRY`（`0x936`）的固件应答包，返回执行状态与诊断码。',
    what='与 [[mlx5_ifc_set_fte_in_bits]] 成对使用。',
    life='`SET_FLOW_TABLE_ENTRY` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1451] = dict(
    expect='dr_devx_flow_dest_type',
    zh='流表转发目标类型枚举',
    brief='填入 [[mlx5_ifc_dest_format_bits.destination_type]] 的目标种类枚举：支持导向虚拟端口（vPort）、跳转下一级流表（FT）、交付接收接口（TIR）或绑定计数器。',
    what='决定 `destination_id` 的具体对象含义。',
    life='FTE 目标类型常量枚举。',
    m={
        'MLX5_FLOW_DEST_TYPE_VPORT': '`0x0`：转发至指定 E-Switch 虚拟端口（vPort）。',
        'MLX5_FLOW_DEST_TYPE_FT': '`0x1`：跳转至另一张下一级硬件流表（Flow Table）。',
        'MLX5_FLOW_DEST_TYPE_TIR': '`0x2`：交付给指定接收传输接口（TIR，进而进入 RQ/RSS）。',
        'MLX5_FLOW_DEST_TYPE_COUNTER': '`0x100`：关联硬件流统计计数器（软件封装枚举标识）。',
    },
)

N[1452] = dict(
    expect='匿名枚举@mlx5_ifc.h:4349',
    zh='流表项动作位图常量（转发 / 计数）',
    brief='填入 [[mlx5_ifc_flow_context_bits.action]] 的常用动作位掩码：指示命中规则后执行转发到目标列表与/或累加硬件流计数器。',
    what='多个动作可按位或组合。',
    life='FTE 动作位掩码常量。',
    m={
        'MLX5_FLOW_CONTEXT_ACTION_FWD_DEST': '`0x4`：按 `destination` 列表转发命中报文。',
        'MLX5_FLOW_CONTEXT_ACTION_COUNT': '`0x8`：对 `flow_counter_list` 中绑定的流计数器执行累加计数。',
    },
)

N[1453] = dict(
    expect='匿名枚举@mlx5_ifc.h:4354',
    zh='QPC 页偏移最小粒度常量（64 字节）',
    brief='定义 [[mlx5_ifc_qpc_bits.page_offset]] 字段的字节步长单位（`64` 字节）：传统 `pas` 页表模式下 `page_offset` 值乘以 64 才是实际页内起始字节偏移！',
    what='使用 UMEM 建队模式（C23 [[doca_verbs_qp]]）时 `page_offset` 填 `0` 无需此换算。',
    life='QPC 偏移换算常量。',
    m={
        'MLX5_QPC_PAGE_OFFSET_QUANTA': '数值 `64`：`qpc.page_offset` 每个步进单位代表 64 字节。',
    },
)

N[1454] = dict(
    expect='匿名枚举@mlx5_ifc.h:4358',
    zh='单 ASO 硬件对象内置实例容量常量',
    brief='标明一个 ASO 通用对象内部打包的逻辑实例个数：1 个 First-Hit 对象含 **512** 条规则位、1 个 Flow Meter 对象含 **2** 个令牌桶、1 个 CT 对象含 **1** 条连接跟踪记录！',
    what='与第 2 批 [[mlx5_ifc_ste_aso_first_hit_action_v1_bits.line_id]]（9 位 0~511）和 [[mlx5_ifc_ste_aso_flow_meter_action_v1_bits.line_id]]（1 位 0/1）的位宽严丝合缝！',
    life='ASO 批量资源池容量常量。',
    m={
        'MLX5_ASO_FIRST_HIT_NUM_PER_OBJ': '数值 `512`：每个 ASO First-Hit 对象包含 512 个首次命中检测槽位。',
        'MLX5_ASO_FLOW_METER_NUM_PER_OBJ': '数值 `2`：每个 ASO Flow Meter 对象包含 2 个独立三色令牌桶计量器。',
        'MLX5_ASO_CT_NUM_PER_OBJ': '数值 `1`：每个 ASO CT 对象对应 1 条硬件连接跟踪条目。',
    },
)

# =====================================================================
# 第三部分：QoS 调度树元素、SQ 修改、预留 QPN 与 PSV 保护签名（tid 1455~1473）
# =====================================================================

N[1455] = dict(
    expect='mlx5_sched_hierarchy_type',
    zh='QoS 硬件调度层级类型枚举',
    brief='填入 [[mlx5_ifc_sched_elem_bits.scheduling_hierarchy]] 与 [[mlx5_ifc_create_scheduling_element_in_bits]] 的调度树所属层级：`3` 表示 NIC 侧发送队列/QP 调度层。',
    what='区分 NIC 侧流量整形与 E-Switch 侧流量整形。',
    life='QoS 调度层级枚举。',
    m={
        'MLX5_SCHED_HIERARCHY_NIC': '数值 `3`：NIC 发送调度层级（用于 SQ/QP 带宽分配与限速）。',
    },
)

N[1456] = dict(
    expect='mlx5_sched_elem_type',
    zh='QoS 硬件调度树节点类型枚举',
    brief='填入 [[mlx5_ifc_sched_context_bits.element_type]] 的 5 种调度节点类型：从内部仲裁器（`TSAR`）、vPort/TC 节点到直接挂接队列的叶子节点（`QUEUE_GROUP`）！',
    what='配合 `parent_element_id` 搭出树状多级带宽分配与限速体系。',
    life='QoS 调度节点类型枚举。',
    m={
        'MLX5_SCHED_ELEM_TYPE_TSAR': '`0x0`：传输调度仲裁器中间节点（TSAR，下挂多个子节点按权重/轮询仲裁）。',
        'MLX5_SCHED_ELEM_TYPE_VPORT': '`0x1`：虚拟端口（vPort）级调度节点。',
        'MLX5_SCHED_ELEM_TYPE_VPORT_TC': '`0x2`：虚拟端口内单个流量类别（TC）调度节点。',
        'MLX5_SCHED_ELEM_TYPE_PARA_VPORT_TC': '`0x3`：并行虚拟端口 TC 调度节点。',
        'MLX5_SCHED_ELEM_TYPE_QUEUE_GROUP': '`0x4`：队列组叶子节点（直接把 SQ 或 QP 绑定到此节点受控限速）。',
    },
)

N[1457] = dict(
    expect='mlx5_sched_tsar_type',
    zh='QoS 仲裁器（TSAR）调度算法类型枚举',
    brief='填入 [[mlx5_ifc_sched_elem_attr_tsar_bits.tsar_type]] 的 3 种经典硬件仲裁策略：加权赤字轮询（DWRR）、普通轮询（Round Robin）与增强传输选择（ETS）。',
    what='决定挂在同一 TSAR 节点下的多个子队列/租户如何瓜分剩余带宽。',
    life='TSAR 调度算法枚举。',
    m={
        'MLX5_SCHED_TSAR_TYPE_DWRR': '`0x0`：DWRR（Deficit Weighted Round Robin，按 `bw_share` 权重加权公平分配）。',
        'MLX5_SCHED_TSAR_TYPE_ROUND_ROBIN': '`0x1`：严格轮询（Round Robin，所有子节点均等机会发包）。',
        'MLX5_SCHED_TSAR_TYPE_ETS': '`0x2`：IEEE 802.1Qaz ETS（按优先级与保障带宽百分比调度）。',
    },
)

N[1458] = dict(
    expect='mlx5_ifc_sched_elem_attr_tsar_bits',
    zh='TSAR 仲裁器节点专属属性子结构',
    brief='内嵌于 [[mlx5_ifc_sched_elem_attr_bits.tsar]]，仅携带 8 位仲裁算法编码 `tsar_type`（[[mlx5_sched_tsar_type]]）。',
    what='当调度元素为 `MLX5_SCHED_ELEM_TYPE_TSAR` 时生效。',
    life='内嵌于 [[mlx5_ifc_sched_elem_attr_bits]]。',
    m={
        'tsar_type': '8 位仲裁算法类型（参见 [[mlx5_sched_tsar_type]]：DWRR / Round Robin / ETS）。',
    },
)

N[1459] = dict(
    expect='mlx5_ifc_sched_elem_attr_bits',
    zh='QoS 调度节点专属属性联合体',
    brief='内嵌于 [[mlx5_ifc_sched_context_bits.sched_elem_attr]]，目前收录 TSAR 仲裁器属性分支。',
    what='预留供未来不同类型调度节点扩展专属配置。',
    life='内嵌于 [[mlx5_ifc_sched_context_bits]]。',
    m={
        'tsar': 'TSAR 仲裁器属性分支（[[mlx5_ifc_sched_elem_attr_tsar_bits]]）。',
    },
)

N[1460] = dict(
    expect='mlx5_ifc_sched_context_bits',
    zh='QoS 硬件调度节点核心上下文（Scheduling Context）',
    brief='描述单个 QoS 调度节点的完整树拓扑与速率参数：节点类型 `element_type`、父节点 `parent_element_id`、相对带宽权重 `bw_share` 以及绝对限速上限 `max_average_bw`！',
    what='对应 [[mlx5_ifc_qos_cap_bits]] 汇报的 `nic_bw_share` 和 `nic_rate_limit` 硬件能力。',
    life='内嵌于 [[mlx5_ifc_sched_elem_bits.sched_context]]。',
    m={
        'element_type': '8 位节点类型（参见 [[mlx5_sched_elem_type]]）。',
        'sched_elem_attr': '内嵌 [[mlx5_ifc_sched_elem_attr_bits]]（TSAR 节点算法配置）。',
        'parent_element_id': '32 位父节点 ID（挂接到上级 TSAR 仲裁器或根节点）。',
        'bw_share': '32 位相对带宽权重值（用于 DWRR 按比例分配带宽）。',
        'max_average_bw': '32 位最大平均速率硬上限（单位 Mbps，0 表示不限速）。',
    },
)

N[1461] = dict(
    expect='mlx5_ifc_sched_elem_bits',
    zh='QoS 调度元素通用对象完整上下文',
    brief='封装修改位掩码、调度层级 `scheduling_hierarchy` 与核心 [[mlx5_ifc_sched_context_bits]]，供经通用对象通道创建或修改 QoS 调度节点。',
    what='内嵌于 [[mlx5_ifc_create_sched_elem_in_bits]] 和 [[mlx5_ifc_create_modify_elem_in_bits]]。',
    life='通用 DevX QoS 调度对象上下文标尺。',
    m={
        'modify_field_select': '64 位修改位掩码（修改节点速率或权重时勾选）。',
        'scheduling_hierarchy': '8 位所属调度层级（参见 [[mlx5_sched_hierarchy_type]]）。',
        'sched_context': '内嵌 [[mlx5_ifc_sched_context_bits]]，携带父节点、权重与限速上限。',
    },
)

N[1462] = dict(
    expect='mlx5_ifc_create_sched_elem_in_bits',
    zh='创建 QoS 调度元素通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_SCHEDULING_ELEMENT`）与 [[mlx5_ifc_sched_elem_bits]] 的创建请求包。',
    what='在硬件 QoS 调度树中新建一个仲裁器或队列组节点。',
    life='`CREATE_GENERAL_OBJECT(SCHEDULING_ELEMENT)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'sched_elem': '调度元素配置上下文（[[mlx5_ifc_sched_elem_bits]]）。',
    },
)

N[1463] = dict(
    expect='mlx5_ifc_create_modify_elem_in_bits',
    zh='修改 QoS 调度元素通用对象命令输入包',
    brief='组合通用对象输入头（`MODIFY_GENERAL_OBJECT`）与 [[mlx5_ifc_sched_elem_bits]] 的原地更新请求包，用于运行期动态调整限速或带宽权重。',
    what='布局与 [[mlx5_ifc_create_sched_elem_in_bits]] 一致，仅 `hdr.opcode` 填 `MODIFY_GENERAL_OBJECT` 并填好 `hdr.obj_id` 与 `modify_field_select`。',
    life='`MODIFY_GENERAL_OBJECT(SCHEDULING_ELEMENT)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'sched_elem': '调度元素更新上下文（[[mlx5_ifc_sched_elem_bits]]）。',
    },
)

N[1464] = dict(
    expect='匿名枚举@mlx5_ifc.h:4432',
    zh='原生以太网发送队列（SQ）就绪状态常量',
    brief='填入 [[mlx5_ifc_sqc_bits.state]] 或 [[mlx5_ifc_modify_sq_in_bits.sq_state]] 的状态码：`0x1` 表示 SQ 已处于 `RDY`（Ready）就绪发包态。',
    what='用于原生以太网发送队列状态迁移或修改校验。',
    life='SQC 状态枚举常量。',
    m={
        'MLX5_SQC_STATE_RDY': '`0x1`：SQ 就绪发包态（Ready）。',
    },
)

N[1465] = dict(
    expect='mlx5_ifc_sqc_bits',
    zh='原生以太网发送队列上下文精简定义（SQ Context, SQC）',
    brief='内嵌于 [[mlx5_ifc_modify_sq_in_bits.sq_context]] 的发送队列硬件上下文标尺，此处精简保留 `state` 与 `qos_queue_group_id`（用于把原生 SQ 挂接到指定硬件 QoS 限速队列组）。',
    what='对应 `MLX5_CMD_OP_MODIFY_SQ`（`0x905`）动态切换 SQ 所属 QoS 组。',
    life='内嵌于 [[mlx5_ifc_modify_sq_in_bits]]。',
    m={
        'state': '4 位 SQ 目标状态（如 `MLX5_SQC_STATE_RDY = 0x1`）。',
        'qos_queue_group_id': '16 位编号：绑定的硬件 QoS 队列组 ID（来自 [[mlx5_ifc_create_sched_elem_in_bits]] 创建结果）。',
    },
)

N[1466] = dict(
    expect='匿名枚举@mlx5_ifc.h:4449',
    zh='修改 SQ 字段掩码常量（绑定 QoS 队列组）',
    brief='填入 [[mlx5_ifc_modify_sq_in_bits.modify_bitmask]] 的标志位：勾选更新 `sq_context.qos_queue_group_id`。',
    what='保证修改 SQ 时仅更新 QoS 队列组绑定而不影响其他字段。',
    life='`MODIFY_SQ` 修改位掩码常量。',
    m={
        'MLX5_MODIFY_SQ_BITMASK_QOS_QUEUE_GROUP_ID': '第 2 位（`1 左移 2`）：生效 `sq_context.qos_queue_group_id` 的更新。',
    },
)

N[1467] = dict(
    expect='mlx5_ifc_modify_sq_out_bits',
    zh='修改原生 SQ 命令输出包（`MODIFY_SQ_OUT`）',
    brief='`MLX5_CMD_OP_MODIFY_SQ`（`0x905`）的固件应答包，返回状态码与诊断码。',
    what='与 [[mlx5_ifc_modify_sq_in_bits]] 成对使用。',
    life='`MODIFY_SQ` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1468] = dict(
    expect='mlx5_ifc_modify_sq_in_bits',
    zh='修改原生 SQ 命令输入包（`MODIFY_SQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_MODIFY_SQ`（`0x905`）的输入包，按 `sqn` 更新指定原生以太网发送队列的状态或 QoS 限速队列组。',
    what='配合 `modify_bitmask` 与 [[mlx5_ifc_sqc_bits]] 下发。',
    life='`MODIFY_SQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_MODIFY_SQ`（`0x905`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'sq_state': '4 位当前 SQ 状态校验值。',
        'sqn': '24 位要修改的原生发送队列编号（SQN）。',
        'modify_bitmask': '64 位修改字段掩码（参见 `匿名枚举@mlx5_ifc.h:4449`）。',
        'sq_context': '内嵌 [[mlx5_ifc_sqc_bits]]，携带新状态与 QoS 队列组 ID。',
    },
)

N[1469] = dict(
    expect='mlx5_ifc_reserved_qpn_bits',
    zh='预留 QPN 对象上下文占位体（16 字节全保留）',
    brief='经通用对象 `MLX5_OBJ_TYPE_RESERVED_QPN` 预占一批连续硬件 QPN 号段时的 128 位（16 字节）占位上下文体（当前版本全部比特为硬件保留，实际批量数量由通用头 `log_obj_range` 指定）。',
    what='内嵌于 [[mlx5_ifc_create_reserved_qpn_in_bits.rqpns]]。',
    life='通用 DevX 预留 QPN 对象占位标尺。',
    m={},
)

N[1470] = dict(
    expect='mlx5_ifc_create_reserved_qpn_in_bits',
    zh='创建预留 QPN 段通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_RESERVED_QPN`）与 [[mlx5_ifc_reserved_qpn_bits]]，向固件申请一段连续保留 QPN（如供外部软件协议或特殊映射独占使用）。',
    what='分配粒度受 [[mlx5_ifc_cmd_hca_cap_2_bits.log_reserved_qpn_granularity]] 约束。',
    life='`CREATE_GENERAL_OBJECT(RESERVED_QPN)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'rqpns': '预留 QPN 对象占位上下文（[[mlx5_ifc_reserved_qpn_bits]]）。',
    },
)

N[1471] = dict(
    expect='mlx5_ifc_create_psv_out_bits',
    zh='创建保护签名值对象命令输出包（`CREATE_PSV_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_PSV`（`0x600`）的响应包，单次最多返回 4 个新分配的 24 位保护签名值（PSV）对象索引 `psv0..3_index`（用于硬件 T10-DIF/CRC32C 端到端数据完整性校验）。',
    what='常用于存储网络（NVMe-oF / iSER）硬件校验域跟踪。',
    life='`CREATE_PSV` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'psv0_index': '24 位第 0 号新分配 PSV 索引。',
        'psv1_index': '24 位第 1 号新分配 PSV 索引。',
        'psv2_index': '24 位第 2 号新分配 PSV 索引。',
        'psv3_index': '24 位第 3 号新分配 PSV 索引。',
    },
)

N[1472] = dict(
    expect='mlx5_ifc_create_psv_in_bits',
    zh='创建保护签名值对象命令输入包（`CREATE_PSV_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_PSV`（`0x600`）的输入包，在指定保护域 `pd` 下一次申请 `num_psv`（1~4）个硬件签名值对象。',
    what='与 [[mlx5_ifc_create_psv_out_bits]] 成对使用。',
    life='`CREATE_PSV` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_PSV`（`0x600`）。',
        'op_mod': '16 位操作子模式。',
        'num_psv': '4 位数量：本次要批量创建的 PSV 对象个数（1~4）。',
        'pd': '24 位所属硬件保护域编号（PDN）。',
    },
)

N[1473] = dict(
    expect='mlx5_ifc_destroy_psv_in_bits',
    zh='销毁保护签名值对象命令输入包（`DESTROY_PSV_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_PSV`（`0x601`）的输入包，按 24 位 `psvn` 回收不再使用的 PSV 对象。',
    what='销毁前需确保没有 MKey/BSF 仍在引用此 PSV。',
    life='`DESTROY_PSV` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_PSV`（`0x601`）。',
        'psvn': '24 位要销毁的 PSV 对象编号。',
    },
)

# =====================================================================
# 第四部分：HCA 固件生命周期、页面管理、寄存器访问与能力配置信箱（tid 1474~1498）
# =====================================================================

N[1474] = dict(
    expect='mlx5_ifc_mbox_out_bits',
    zh='ConnectX 固件信箱最小通用输出模板（16 字节）',
    brief='所有无额外返回字段的固件命令的通用 16 字节应答信箱模板：仅含 8 位 `status` 与 32 位 `syndrome`。',
    what='类似于文件末尾的 [[mlx5_ifc_nop_out_bits]]，用于统一解析任意简单销毁/配置命令的返回状态。',
    life='通用固件命令输出信箱标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1475] = dict(
    expect='mlx5_ifc_mbox_in_bits',
    zh='ConnectX 固件信箱最小通用输入模板（16 字节）',
    brief='所有仅需 `opcode`、`uid` 和 `op_mod` 的极简固件命令通用 16 字节输入信箱模板。',
    what='用于无额外参数的查询或控制指令。',
    life='通用固件命令输入信箱标尺。',
    m={
        'opcode': '16 位固件命令操作码。',
        'uid': '16 位用户对象隔离域 ID。',
        'op_mod': '16 位操作子模式。',
    },
)

N[1476] = dict(
    expect='mlx5_ifc_enable_hca_in_bits',
    zh='使能 HCA 实例命令输入包（`ENABLE_HCA_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_ENABLE_HCA`（`0x104`）的输入包，启动指定 `function_id` 对应的 HCA/VHCA 功能实例（内核驱动冷启动第一步）。',
    what='与 [[mlx5_ifc_enable_hca_out_bits]] 成对使用。',
    life='`ENABLE_HCA` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_ENABLE_HCA`（`0x104`）。',
        'op_mod': '16 位操作子模式。',
        'function_id': '16 位要使能的硬件功能/VF 编号（自身通常填 `0`）。',
    },
)

N[1477] = dict(
    expect='mlx5_ifc_enable_hca_out_bits',
    zh='使能 HCA 实例命令输出包（`ENABLE_HCA_OUT`）',
    brief='`ENABLE_HCA`（`0x104`）的固件应答包，返回状态码与诊断码。',
    what='确认目标 HCA 实例已就绪接收后续 `QUERY_ISSI` / `QUERY_HCA_CAP` 命令。',
    life='`ENABLE_HCA` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1478] = dict(
    expect='mlx5_ifc_query_issi_out_bits',
    zh='查询初始化序列版本命令输出包（`QUERY_ISSI_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_ISSI`（`0x10a`）的响应包，回报固件当前生效的 ISSI 版本 `current_issi` 及支持的版本位图 `supported_issi_dw0`。',
    what='内核驱动启动时通过 ISSI 协商决定后续初始化步骤兼容版本。',
    life='`QUERY_ISSI` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'current_issi': '16 位版本号：当前生效的 ISSI 协议版本。',
        'supported_issi_dw0': '32 位位图：固件支持的所有 ISSI 版本号集合（第 n 位为 1 表示支持版本 n）。',
    },
)

N[1479] = dict(
    expect='mlx5_ifc_query_issi_in_bits',
    zh='查询初始化序列版本命令输入包（`QUERY_ISSI_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_ISSI`（`0x10a`）的 16 字节输入包。',
    what='与 [[mlx5_ifc_query_issi_out_bits]] 成对使用。',
    life='`QUERY_ISSI` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_ISSI`（`0x10a`）。',
        'op_mod': '16 位操作子模式。',
    },
)

N[1480] = dict(
    expect='mlx5_ifc_set_issi_out_bits',
    zh='设置初始化序列版本命令输出包（`SET_ISSI_OUT`）',
    brief='`MLX5_CMD_OP_SET_ISSI`（`0x10b`）的固件应答包，确认选定的 ISSI 版本生效。',
    what='与 [[mlx5_ifc_set_issi_in_bits]] 成对使用。',
    life='`SET_ISSI` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1481] = dict(
    expect='mlx5_ifc_set_issi_in_bits',
    zh='设置初始化序列版本命令输入包（`SET_ISSI_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_SET_ISSI`（`0x10b`）的输入包，通知芯片采用 `current_issi` 指定的初始化协议版本。',
    what='内核驱动初始化阶段使用。',
    life='`SET_ISSI` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_SET_ISSI`（`0x10b`）。',
        'op_mod': '16 位操作子模式。',
        'current_issi': '16 位版本号：驱动选定激活的 ISSI 协议版本。',
    },
)

N[1482] = dict(
    expect='mlx5_ifc_query_pages_out_bits',
    zh='查询固件所需主机页数命令输出包（`QUERY_PAGES_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_PAGES`（`0x107`）的响应包，告知主机驱动需要为指定 `function_id`（或嵌入式 Arm 核）补充或回收的 4KB 物理内存页数 `num_pages`！',
    what='固件靠向主机借用 RAM 存放海量 QP/CQ/MTT 上下文缓存（ICM），主机驱动按这里的 `num_pages` 分配物理页再经 [[mlx5_ifc_manage_pages_in_bits]] 移交。',
    life='`QUERY_PAGES` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'embedded_cpu_function': '1 位标志：指示该页请求是否面向 DPU 内置嵌入式 Arm CPU 功能。',
        'reserved_bits': '15 位硬件保留填充位，须为 `0`。',
        'function_id': '16 位请求内存页的目标功能/VF 编号。',
        'num_pages': '32 位有符号整数：正数表示固件请求主机新增的 4KB 页数，负数表示固件归还可收回的页数。',
    },
)

N[1483] = dict(
    expect='mlx5_ifc_query_pages_in_bits',
    zh='查询固件所需主机页数命令输入包（`QUERY_PAGES_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_PAGES`（`0x107`）的输入包，查询指定 `function_id` 的启动/常规内存页需求。',
    what='与 [[mlx5_ifc_query_pages_out_bits]] 成对使用。',
    life='`QUERY_PAGES` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_PAGES`（`0x107`）。',
        'op_mod': '16 位操作子模式（区分查询启动页、常规运行页还是回收页）。',
        'function_id': '16 位目标功能/VF 编号。',
    },
)

N[1484] = dict(
    expect='mlx5_ifc_manage_pages_out_bits',
    zh='移交/收回主机内存页命令输出包（`MANAGE_PAGES_OUT`）',
    brief='`MLX5_CMD_OP_MANAGE_PAGES`（`0x108`）的响应包：在收回页（`MLX5_PAGES_TAKE`）操作时，固件把归还给主机的 64 位物理页地址列表填回尾部 `pas[]`！',
    what='主机驱动拿到归还的 `pas[]` 后即可安全 `dma_unmap` 并释放物理页给操作系统。',
    life='`MANAGE_PAGES` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'output_num_entries': '32 位数量：尾部 `pas[]` 实际归还的 4KB 物理页个数。',
        'pas': '变长 64 位物理页地址数组（Physical Address List），存放固件归还的主机页地址。',
    },
)

N[1485] = dict(
    expect='mlx5_ifc_manage_pages_in_bits',
    zh='移交/收回主机内存页命令输入包（`MANAGE_PAGES_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_MANAGE_PAGES`（`0x108`）的输入包：在移交页（`MLX5_PAGES_GIVE`）时通过尾部 `pas[]` 把新分配的 4KB 物理页地址交给固件！',
    what='与第 1 批 `MLX5_PAGES_CANT_GIVE / GIVE / TAKE`（`op_mod`）配合管理固件 ICM 内存池。',
    life='`MANAGE_PAGES` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_MANAGE_PAGES`（`0x108`）。',
        'op_mod': '16 位操作模式（`0`=Cant Give，`1`=Give 移交页，`2`=Take 收回页）。',
        'embedded_cpu_function': '1 位标志：是否面向嵌入式 Arm CPU 功能。',
        'function_id': '16 位目标功能/VF 编号。',
        'input_num_entries': '32 位数量：移交的页数（Give）或希望收回的页数（Take）。',
        'pas': '变长 64 位物理页地址数组（Give 时填入主机 DMA 页地址）。',
    },
)

N[1486] = dict(
    expect='匿名枚举@mlx5_ifc.h:4681',
    zh='拆除 HCA 响应强制失败状态常量',
    brief='对应 [[mlx5_ifc_teardown_hca_out_bits.state]] 的状态码：`0x1` 表示固件在执行快速/强制拆除时未能进入预期干净状态。',
    what='用于内核驱动卸载或复位异常处理。',
    life='`TEARDOWN_HCA` 输出状态常量。',
    m={
        'MLX5_TEARDOWN_HCA_OUT_FORCE_STATE_FAIL': '`0x1`：强制拆除状态检查失败。',
    },
)

N[1487] = dict(
    expect='mlx5_ifc_teardown_hca_out_bits',
    zh='拆除 HCA 实例命令输出包（`TEARDOWN_HCA_OUT`）',
    brief='`MLX5_CMD_OP_TEARDOWN_HCA`（`0x103`）的响应包，返回状态码、诊断码与拆除完成状态位 `state`。',
    what='与 [[mlx5_ifc_teardown_hca_in_bits]] 成对使用。',
    life='`TEARDOWN_HCA` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'state': '1 位拆除结果标志（`0`=成功干净关闭，`1`=`MLX5_TEARDOWN_HCA_OUT_FORCE_STATE_FAIL`）。',
    },
)

N[1488] = dict(
    expect='匿名枚举@mlx5_ifc.h:4696',
    zh='拆除 HCA 模式配置枚举（优雅关闭 vs 快速拆除）',
    brief='填入 [[mlx5_ifc_teardown_hca_in_bits.profile]] 的关闭模式：选择常规逐对象清理优雅关闭（`0x0`）或服务器重启/关机时的极速一键拆除（`0x2`）。',
    what='快速拆除需硬件支持 [[mlx5_ifc_cmd_hca_cap_bits.fast_teardown]]。',
    life='`TEARDOWN_HCA` 模式枚举。',
    m={
        'MLX5_TEARDOWN_HCA_IN_PROFILE_GRACEFUL_CLOSE': '`0x0`：优雅关闭（要求所有硬件资源均已提前正常销毁）。',
        'MLX5_TEARDOWN_HCA_IN_PROFILE_PREPARE_FAST_TEARDOWN': '`0x2`：准备快速拆除（由固件直接一次性停摆全部 DMA 与队列）。',
    },
)

N[1489] = dict(
    expect='mlx5_ifc_teardown_hca_in_bits',
    zh='拆除 HCA 实例命令输入包（`TEARDOWN_HCA_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_TEARDOWN_HCA`（`0x103`）的输入包，按 `profile` 关闭并重置 HCA 实例。',
    what='与 [[mlx5_ifc_init_hca_in_bits]] 形成内核驱动启停闭环。',
    life='`TEARDOWN_HCA` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_TEARDOWN_HCA`（`0x103`）。',
        'op_mod': '16 位操作子模式。',
        'profile': '16 位拆除策略码（参见 `匿名枚举@mlx5_ifc.h:4696`：优雅关闭或快速拆除）。',
    },
)

N[1490] = dict(
    expect='mlx5_ifc_init_hca_out_bits',
    zh='初始化 HCA 实例命令输出包（`INIT_HCA_OUT`）',
    brief='`MLX5_CMD_OP_INIT_HCA`（`0x102`）的固件应答包，返回成功即宣告网卡正式进入可创建队列与收发数据的运行态！',
    what='与 [[mlx5_ifc_init_hca_in_bits]] 成对使用。',
    life='`INIT_HCA` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1491] = dict(
    expect='mlx5_ifc_init_hca_in_bits',
    zh='初始化 HCA 实例命令输入包（`INIT_HCA_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_INIT_HCA`（`0x102`）的 16 字节输入包，在 `SET_HCA_CAP` 协商完能力后激活整个网卡功能。',
    what='内核驱动初始化主流程关键里程碑命令。',
    life='`INIT_HCA` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_INIT_HCA`（`0x102`）。',
        'op_mod': '16 位操作子模式。',
    },
)

N[1492] = dict(
    expect='mlx5_ifc_access_register_out_bits',
    zh='访问网卡管理寄存器命令输出包（`ACCESS_REGISTER_OUT`）',
    brief='`MLX5_CMD_OP_ACCESS_REG`（`0x805`）的响应包，读取寄存器时尾部 `register_data[]` 承载硬件返回的数据块。',
    what='用于读取网卡物理端口速率、光模块 EEPROM、温度传感器或拥塞控制计数器等底层硬件寄存器。',
    life='`ACCESS_REG` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'register_data': '变长 32 位双字数组：固件读回的寄存器内容。',
    },
)

N[1493] = dict(
    expect='mlx5_ifc_access_register_in_bits',
    zh='访问网卡管理寄存器命令输入包（`ACCESS_REGISTER_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_ACCESS_REG`（`0x805`）的输入包，凭 16 位 `register_id`（如第 1 批的 `MLX5_REG_HOST_ENDIANNESS = 0x7004`）和读写模式 `op_mod` 访问芯片内部寄存器。',
    what='`op_mod=0` 通常表示写寄存器，`op_mod=1` 表示读寄存器。',
    life='`ACCESS_REG` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_ACCESS_REG`（`0x805`）。',
        'op_mod': '16 位读写操作模式（`0`=写，`1`=读）。',
        'register_id': '16 位目标硬件寄存器编号。',
        'argument': '32 位附加参数（通常填 `0`）。',
        'register_data': '变长 32 位双字数组：写操作时填入待写内容，读操作时填索引/筛选键。',
    },
)

N[1494] = dict(
    expect='mlx5_ifc_modify_nic_vport_context_out_bits',
    zh='修改 NIC vPort 上下文命令输出包',
    brief='`MLX5_CMD_OP_MODIFY_NIC_VPORT_CONTEXT`（`0x755`）的固件应答包，确认虚拟端口配置修改生效。',
    what='与 [[mlx5_ifc_modify_nic_vport_context_in_bits]] 成对使用。',
    life='`MODIFY_NIC_VPORT_CONTEXT` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1495] = dict(
    expect='mlx5_ifc_modify_nic_vport_field_select_bits',
    zh='修改 NIC vPort 上下文可选字段选择位图',
    brief='内嵌于 [[mlx5_ifc_modify_nic_vport_context_in_bits.field_select]] 的 32 位开关集合：精准勾选要修改虚拟端口的哪几项属性（如 MTU、MAC、混杂模式、GUID、本地环回禁止或 RoCE 开关 `roce_en`）！',
    what='保证单次修改只影响显式勾选的 vPort 配置项。',
    life='内嵌于 [[mlx5_ifc_modify_nic_vport_context_in_bits]]。',
    m={
        'affiliation': '1 位开关：修改该 vPort 的多口附属关系。',
        'disable_uc_local_lb': '1 位开关：修改单播本地环回禁止标志。',
        'disable_mc_local_lb': '1 位开关：修改组播本地环回禁止标志。',
        'node_guid': '1 位开关：修改 InfiniBand Node GUID。',
        'port_guid': '1 位开关：修改 InfiniBand Port GUID。',
        'min_inline': '1 位开关：修改最小内联发包头模式。',
        'mtu': '1 位开关：修改虚拟端口 MTU 上限。',
        'change_event': '1 位开关：修改 vPort 变更异步事件使能位。',
        'promisc': '1 位开关：修改混杂模式（单播/组播/全包接收）设置。',
        'permanent_address': '1 位开关：修改永久 MAC 地址配置。',
        'addresses_list': '1 位开关：更新允许接收的单播/组播 MAC 与 VLAN 过滤列表。',
        'roce_en': '1 位开关：修改该虚拟端口的 RoCE 使能状态（[[mlx5_ifc_nic_vport_context_bits.roce_en]]）。',
    },
)

N[1496] = dict(
    expect='mlx5_ifc_modify_nic_vport_context_in_bits',
    zh='修改 NIC vPort 上下文命令输入包',
    brief='向固件发送 `MLX5_CMD_OP_MODIFY_NIC_VPORT_CONTEXT`（`0x755`）的输入包，通过 `field_select` 勾选并应用新的 [[mlx5_ifc_nic_vport_context_bits]] 配置。',
    what='与上一批 `QUERY_NIC_VPORT_CONTEXT` 配对完成 vPort 配置读写。',
    life='`MODIFY_NIC_VPORT_CONTEXT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_MODIFY_NIC_VPORT_CONTEXT`（`0x755`）。',
        'op_mod': '16 位操作子模式。',
        'other_vport': '1 位开关：是否修改其他虚拟端口。',
        'vport_number': '16 位目标虚拟端口编号。',
        'field_select': '内嵌 [[mlx5_ifc_modify_nic_vport_field_select_bits]]，勾选本次生效的修改字段。',
        'nic_vport_context': '内嵌 [[mlx5_ifc_nic_vport_context_bits]]，携带目标新值。',
    },
)

N[1497] = dict(
    expect='mlx5_ifc_set_hca_cap_out_bits',
    zh='设置 HCA 能力配置命令输出包（`SET_HCA_CAP_OUT`）',
    brief='`MLX5_CMD_OP_SET_HCA_CAP`（`0x109`）的固件应答包，确认内核驱动在 `INIT_HCA` 前写入的能力配置已被芯片接受。',
    what='与 [[mlx5_ifc_set_hca_cap_in_bits]] 成对使用。',
    life='`SET_HCA_CAP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1498] = dict(
    expect='mlx5_ifc_set_hca_cap_in_bits',
    zh='设置 HCA 能力配置命令输入包（`SET_HCA_CAP_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_SET_HCA_CAP`（`0x109`）的输入包，把内核驱动选定的 4KB [[mlx5_ifc_hca_cap_union_bits]] 能力开关写回固件（与第 2 批 [[mlx5_ifc_query_hca_cap_in_bits]] 形成读写对称闭环！）。',
    what='驱动先用 `QUERY_HCA_CAP(GET_MAX)` 查硬件上限、再改好期望开关、最后用本命令提交给芯片生效。',
    life='`SET_HCA_CAP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_SET_HCA_CAP`（`0x109`）。',
        'op_mod': '16 位能力类别选择码（参见 `MLX5_SET_HCA_CAP_OP_MOD_*`）。',
        'other_function': '1 位开关：是否为其他虚拟功能配置能力。',
        'function_id': '16 位目标虚拟功能 ID。',
        'capability': '4KB 能力联合体载荷（[[mlx5_ifc_hca_cap_union_bits]]），填入要激活的能力子表。',
    },
)

# =====================================================================
# 第五部分：核心基础硬件对象 —— UAR / EQ / PD / MTT / UMEM（tid 1499~1517）
#   直接衔接 C21 ibvcore.h 与 C23 doca_verbs_uar / doca_verbs_umem！
# =====================================================================

N[1499] = dict(
    expect='mlx5_ifc_alloc_uar_out_bits',
    zh='分配门铃页命令输出包（`ALLOC_UAR_OUT`）',
    brief='`MLX5_CMD_OP_ALLOC_UAR`（`0x802`）的响应包，返回固件分配的 24 位硬件门铃页号 `uar`（即 C23 [[doca_verbs_uar.m_uar_id]] / [[mlx5dv_devx_uar.page_id]] 的底层来源！）。',
    what='分配得到的 `uar` 号填入 CQ/QP/EQ 上下文的 `uar_page` 字段，把队列与该硬件 MMIO 门铃页绑定。',
    life='`ALLOC_UAR` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'uar': '24 位编号：固件分配的硬件 UAR 门铃页号。',
    },
)

N[1500] = dict(
    expect='mlx5_ifc_alloc_uar_in_bits',
    zh='分配门铃页命令输入包（`ALLOC_UAR_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_ALLOC_UAR`（`0x802`）的 16 字节输入包，向芯片申请一页新的用户访问区（UAR）硬件门铃寄存器。',
    what='用户态调用 `mlx5dv_devx_alloc_uar()`（C23 [[doca_verbs_uar.create]]）时由内核 `mlx5_ib` 驱动代为下发本命令。',
    life='`ALLOC_UAR` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_ALLOC_UAR`（`0x802`）。',
        'op_mod': '16 位操作子模式。',
    },
)

N[1501] = dict(
    expect='mlx5_ifc_dealloc_uar_out_bits',
    zh='释放门铃页命令输出包（`DEALLOC_UAR_OUT`）',
    brief='`MLX5_CMD_OP_DEALLOC_UAR`（`0x803`）的固件应答包，确认门铃页归还成功。',
    what='与 [[mlx5_ifc_dealloc_uar_in_bits]] 成对使用。',
    life='`DEALLOC_UAR` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1502] = dict(
    expect='mlx5_ifc_dealloc_uar_in_bits',
    zh='释放门铃页命令输入包（`DEALLOC_UAR_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_UAR`（`0x803`）的输入包，按 24 位 `uar` 归还硬件门铃页。',
    what='对应 C23 [[doca_verbs_uar.destroy]] 底层资源释放。',
    life='`DEALLOC_UAR` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_UAR`（`0x803`）。',
        'op_mod': '16 位操作子模式。',
        'uar': '24 位要释放的硬件 UAR 页编号。',
    },
)

N[1503] = dict(
    expect='mlx5_ifc_eqc_bits',
    zh='事件队列硬件上下文（Event Queue Context, EQC）',
    key=True,
    brief='描述 ConnectX 网卡事件队列（EQ）的全部硬件参数：状态 `status`/`st`、溢出忽略 `oi`、深度 `log_eq_size`、绑定门铃页 `uar_page`、MSI-X 中断向量号 `intr` 及消费/生产者计数器！',
    what='EQ 是网卡向主机 CPU 发送异步通知（命令完成、CQ 中断、端口断链、页请求）的硬件环形队列，每条 EQ 绑定一个 MSI-X 中断向量 `intr`。',
    life='内嵌于 [[mlx5_ifc_create_eq_in_bits.eq_context_entry]]。',
    m={
        'status': '4 位队列健康状态（`0`=OK、`0xa`=写入出错等）。',
        'ec': '1 位标志（Event Collapsed）：是否开启事件折叠避免重复中断。',
        'oi': '1 位开关（Overrun Ignore）：是否忽略 EQ 溢出继续覆写。',
        'st': '4 位布防状态（`0x9`=Armed 已布防等待触发中断，`0x0`=Fired 已触发待软件重布防）。',
        'page_offset': '6 位首物理页内偏移量。',
        'log_eq_size': '5 位指数：EQ 环形缓冲槽位数对数（`2 的 N 次方` 条 64B EQE）。',
        'uar_page': '24 位关联的 UAR 门铃页号（配合第 1 批 `MLX5_EQ_DOORBEL_OFFSET = 0x40` 敲 EQ 门铃）。',
        'intr': '8 位 MSI-X 硬件中断向量号（对应某个 CPU 核心中断处理程序）。',
        'log_page_size': '5 位指数：EQ 缓冲物理页大小编码。',
        'consumer_counter': '24 位消费者索引：软件已处理完的最新 EQE 编号。',
        'producer_counter': '24 位生产者索引：硬件已写入的最新 EQE 编号。',
    },
)

N[1504] = dict(
    expect='mlx5_ifc_create_eq_out_bits',
    zh='创建事件队列命令输出包（`CREATE_EQ_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_EQ`（`0x301`）的响应包，返回固件分配的 8 位事件队列编号 `eq_number`（后续创建 CQ 时用于把 CQ 通知绑定到该 EQ）。',
    what='与 [[mlx5_ifc_create_eq_in_bits]] 成对使用。',
    life='`CREATE_EQ` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'eq_number': '8 位编号：新创建的事件队列 ID（EQN）。',
    },
)

N[1505] = dict(
    expect='mlx5_ifc_create_eq_in_bits',
    zh='创建事件队列命令输入包（`CREATE_EQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_EQ`（`0x301`）的输入包，携带 [[mlx5_ifc_eqc_bits]]、256 位订阅事件掩码 `event_bitmask`（勾选监听哪些 [[mlx5_event]]）及物理页地址列表 `pas[]`。',
    what='内核驱动初始化时按 CPU 核数批量创建多条 EQ 以分摊中断负载。',
    life='`CREATE_EQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_EQ`（`0x301`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'eq_context_entry': '内嵌 [[mlx5_ifc_eqc_bits]]，配置 EQ 深度、UAR、中断向量与初始计数。',
        'event_bitmask': '4 个 64 位掩码（共 256 位）：逐位勾选本 EQ 要订阅的异步事件类型（如 `MLX5_EVENT_TYPE_CMD` / `PAGE_REQUEST`）。',
        'pas': '变长 64 位物理页地址数组，承载 EQ 环形缓冲区物理页。',
    },
)

N[1506] = dict(
    expect='mlx5_ifc_destroy_eq_out_bits',
    zh='销毁事件队列命令输出包（`DESTROY_EQ_OUT`）',
    brief='`MLX5_CMD_OP_DESTROY_EQ`（`0x302`）的固件应答包。',
    what='与 [[mlx5_ifc_destroy_eq_in_bits]] 成对使用。',
    life='`DESTROY_EQ` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1507] = dict(
    expect='mlx5_ifc_destroy_eq_in_bits',
    zh='销毁事件队列命令输入包（`DESTROY_EQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_EQ`（`0x302`）的输入包，按 8 位 `eq_number` 回收事件队列。',
    what='销毁前需确保没有 CQ 仍绑定到该 EQ。',
    life='`DESTROY_EQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_EQ`（`0x302`）。',
        'op_mod': '16 位操作子模式。',
        'eq_number': '8 位要销毁的事件队列编号。',
    },
)

N[1508] = dict(
    expect='mlx5_ifc_alloc_pd_out_bits',
    zh='分配保护域命令输出包（`ALLOC_PD_OUT`）',
    brief='`MLX5_CMD_OP_ALLOC_PD`（`0x800`）的响应包，返回固件分配的 24 位硬件保护域编号 `pd`（即 C23 [[mlx5dv_pd.pdn]] 与 QPC/MKC 中 `pd` 字段的源头！）。',
    what='对应 C21 `ibv_alloc_pd()` 的底层固件分配结果。',
    life='`ALLOC_PD` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'pd': '24 位编号：固件分配的硬件保护域号（PDN）。',
    },
)

N[1509] = dict(
    expect='mlx5_ifc_alloc_pd_in_bits',
    zh='分配保护域命令输入包（`ALLOC_PD_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_ALLOC_PD`（`0x800`）的 16 字节输入包，申请一个新的内存访问隔离保护域（PD）。',
    what='与 [[mlx5_ifc_alloc_pd_out_bits]] 成对使用。',
    life='`ALLOC_PD` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_ALLOC_PD`（`0x800`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
    },
)

N[1510] = dict(
    expect='mlx5_ifc_dealloc_pd_out_bits',
    zh='释放保护域命令输出包（`DEALLOC_PD_OUT`）',
    brief='`MLX5_CMD_OP_DEALLOC_PD`（`0x801`）的固件应答包。',
    what='与 [[mlx5_ifc_dealloc_pd_in_bits]] 成对使用。',
    life='`DEALLOC_PD` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1511] = dict(
    expect='mlx5_ifc_dealloc_pd_in_bits',
    zh='释放保护域命令输入包（`DEALLOC_PD_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_PD`（`0x801`）的输入包，按 24 位 `pd` 回收保护域。',
    what='对应 C21 `ibv_dealloc_pd()` 底层清理（须先销毁域内所有 QP/MR/SRQ）。',
    life='`DEALLOC_PD` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_PD`（`0x801`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'pd': '24 位要释放的硬件保护域号（PDN）。',
    },
)

N[1512] = dict(
    expect='mlx5_ifc_mtt_bits',
    zh='内存转换表项（Memory Translation Table Entry, MTT —— 8 字节）',
    brief='ConnectX 芯片片上地址翻译页表的单个 64 位表项！高 56 位（`ptag_63_32` + `ptag_31_8`）存放 256B 对齐的物理/DMA 页基址，最低 2 位控制网卡对该页的读/写 DMA 权限（`rd_en` / `wr_en`）！',
    what='无论是普通 RDMA MR（MKey）还是 GDAKI 注册 GPU 显存队列用的 UMEM（[[mlx5_ifc_umem_bits]]），底层物理页映射最终都会翻译成一串这种 8 字节 MTT 表项交给网卡芯片 DMA 引擎查表！',
    life='作为 [[mlx5_ifc_umem_bits.mtt]] 数组元素下发给芯片。',
    m={
        'ptag_63_32': '32 位高段：64 位物理/PCIe DMA 页地址的第 63~32 位。',
        'ptag_31_8': '24 位低段：64 位物理/PCIe DMA 页地址的第 31~8 位（最低 8 位恒为 0）。',
        'wr_en': '1 位写权限：允许网卡硬件向该物理页（或 GPU 显存页）执行 DMA 写入。',
        'rd_en': '1 位读权限：允许网卡硬件从该物理页（或 GPU 显存页）执行 DMA 读取。',
    },
)

N[1513] = dict(
    expect='mlx5_ifc_umem_bits',
    zh='用户内存对象硬件上下文（UMEM —— GPU 显存队列直驱基石）',
    key=True,
    brief='C23 [[doca_verbs_umem]] 注册 GPU 显存队列（SQ/CQ/SRQ/DBR）时内核驱动最终提交给 ConnectX 芯片的硬件页表描述！记录页大小 `log_page_size`、首页偏移 `page_offset`、页数 `num_of_mtt` 及紧跟其后的 [[mlx5_ifc_mtt_bits]] 物理页数组！',
    what='创建成功后由 [[mlx5_ifc_create_umem_out_bits]] 返回 `umem_id`，随后填进 `CREATE_CQ` / `CREATE_QP` / `CREATE_RMP` 的 `wq_umem_id` 与 `dbr_umem_id`，让网卡固件直接读写 GPU 显存里的控制队列！',
    life='内嵌于 [[mlx5_ifc_create_umem_in_bits.umem]]。',
    m={
        'log_page_size': '5 位指数：本 UMEM 使用的物理页大小编码（GPU 显存常为 64KB，主机内存常为 4KB）。',
        'page_offset': '32 位字节偏移：有效内存起点相对于第 0 个 MTT 物理页首地址的偏移量。',
        'num_of_mtt': '64 位数量：尾部 `mtt[]` 数组中包含的物理页表项总个数。',
        'mtt': '变长 [[mlx5_ifc_mtt_bits]] 数组：逐页映射本块 GPU 显存或主机内存的物理 DMA 地址与读写权限。',
    },
)

N[1514] = dict(
    expect='mlx5_ifc_create_umem_in_bits',
    zh='创建用户内存对象命令输入包（`CREATE_UMEM_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_UMEM`（`0xa08`）的输入包，把用户态通过 [[mlx5dv_devx_umem_in]] 提交的内存/DMA-BUF 转换为 [[mlx5_ifc_umem_bits]] 注册到芯片！',
    what='对应 C23 [[doca_verbs_umem.create]] 的底层固件命令。',
    life='`CREATE_UMEM` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_UMEM`（`0xa08`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'umem': '内嵌 [[mlx5_ifc_umem_bits]]，携带页大小、偏移与 MTT 物理页表。',
    },
)

N[1515] = dict(
    expect='mlx5_ifc_create_umem_out_bits',
    zh='创建用户内存对象命令输出包（`CREATE_UMEM_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_UMEM`（`0xa08`）的响应包，返回固件生成的 24 位 `umem_id`（即 C23 [[doca_verbs_umem.m_umem_id]] 与 [[mlx5dv_devx_umem.umem_id]] 的底层来源！）。',
    what='拿回 `umem_id` 后即可在创建 CQ/QP/SRQ 时绑定 GPU 显存队列。',
    life='`CREATE_UMEM` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'umem_id': '24 位编号：固件分配的用户内存对象唯一 ID。',
    },
)

N[1516] = dict(
    expect='mlx5_ifc_destroy_umem_in_bits',
    zh='销毁用户内存对象命令输入包（`DESTROY_UMEM_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_UMEM`（`0xa0a`）的输入包，按 `umem_id` 注销页表映射（对应 C23 [[doca_verbs_umem.destroy]]）。',
    what='销毁前必须先销毁所有引用该 `umem_id` 的 CQ/QP/SRQ。',
    life='`DESTROY_UMEM` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_UMEM`（`0xa0a`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'umem_id': '24 位要注销的用户内存对象 ID。',
    },
)

N[1517] = dict(
    expect='mlx5_ifc_destroy_umem_out_bits',
    zh='销毁用户内存对象命令输出包（`DESTROY_UMEM_OUT`）',
    brief='`MLX5_CMD_OP_DESTROY_UMEM`（`0xa0a`）的固件应答包，确认芯片已回收该 UMEM 的硬件 MTT 页表。',
    what='与 [[mlx5_ifc_destroy_umem_in_bits]] 成对使用。',
    life='`DESTROY_UMEM` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

# =====================================================================
# 第六部分：核心工作队列 WQ、RMP（SRQ 底层）及全套对象建/毁精简信箱（tid 1518~1557）
# =====================================================================

N[1518] = dict(
    expect='mlx5_ifc_delete_fte_in_bits',
    zh='删除流表项命令输入包（`DELETE_FTE_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DELETE_FLOW_TABLE_ENTRY`（`0x938`）的输入包，按 `table_type`/`table_id`/`flow_index` 移除此前由 [[mlx5_ifc_set_fte_in_bits]] 写入的流规则。',
    what='与 `SET_FTE` 形成流表规则完整增删闭环。',
    life='`DELETE_FLOW_TABLE_ENTRY` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DELETE_FLOW_TABLE_ENTRY`（`0x938`）。',
        'other_vport': '1 位开关：是否操作其他虚拟端口。',
        'vport_number': '16 位目标虚拟端口编号。',
        'table_type': '8 位流表域类型。',
        'table_id': '24 位所属流表 ID。',
        'flow_index': '32 位要删除的流规则下标。',
    },
)

N[1519] = dict(
    expect='mlx5_ifc_create_cq_out_bits',
    zh='创建完成队列命令输出包（`CREATE_CQ_OUT` —— 读取 `cqn`）',
    brief='`MLX5_CMD_OP_CREATE_CQ`（`0x400`）的返回信箱：C23 [[doca_verbs_cq.create_cq_obj]] 建队成功后直接用 `m_cqn = DEVX_GET(create_cq_out, create_out, cqn)` 提取 24 位完成队列编号 `cqn`！',
    what='（前 64 位 `status`/`syndrome` 在此精简定义中并入保留区，出错时可借助 [[mlx5_ifc_nop_out_bits]] 统一提取诊断码。）',
    life='`CREATE_CQ` 命令输出缓冲区标尺。',
    m={
        'cqn': '24 位编号：ConnectX 固件分配的硬件完成队列号（CQN），供 QP 绑定 `cqn_snd`/`cqn_rcv`！',
    },
)

N[1520] = dict(
    expect='mlx5_ifc_destroy_cq_in_bits',
    zh='销毁完成队列命令输入包（`DESTROY_CQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_CQ`（`0x401`）的输入包，按 24 位 `cqn` 销毁硬件 CQ 对象（对应 C23 [[doca_verbs_cq.destroy]]）。',
    what='销毁前需先销毁绑定到此 CQ 的所有 QP。',
    life='`DESTROY_CQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_CQ`（`0x401`）。',
        'uid': '16 位用户隔离域 ID。',
        'cqn': '24 位要销毁的完成队列编号（CQN）。',
    },
)

N[1521] = dict(
    expect='mlx5_ifc_alloc_transport_domain_out_bits',
    zh='分配传输域命令输出包（`ALLOC_TRANSPORT_DOMAIN_OUT`）',
    brief='`MLX5_CMD_OP_ALLOC_TRANSPORT_DOMAIN`（`0x816`）的响应包，提取新分配的 24 位以太网传输域编号 `transport_domain`。',
    what='供 TIR/TIS 绑定以隔离不同租户或应用的原生以太网收发流量。',
    life='`ALLOC_TRANSPORT_DOMAIN` 命令输出缓冲区标尺。',
    m={
        'transport_domain': '24 位编号：固件分配的传输域 ID（TDN）。',
    },
)

N[1522] = dict(
    expect='mlx5_ifc_dealloc_transport_domain_in_bits',
    zh='释放传输域命令输入包（`DEALLOC_TRANSPORT_DOMAIN_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_TRANSPORT_DOMAIN`（`0x817`）的输入包，按 24 位 `transport_domain` 归还传输域。',
    what='释放前需先销毁域内所有 TIR/TIS。',
    life='`DEALLOC_TRANSPORT_DOMAIN` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_TRANSPORT_DOMAIN`（`0x817`）。',
        'uid': '16 位用户隔离域 ID。',
        'transport_domain': '24 位要释放的传输域编号。',
    },
)

N[1523] = dict(
    expect='mlx5_ifc_wq_bits',
    zh='通用工作队列硬件上下文（Work Queue Context, WQ —— C23 SRQ/RMP 直驱核心）',
    key=True,
    brief='内嵌在 [[mlx5_ifc_rmpc_bits.wq]]（以及原生 SQ/RQ 上下文）中的 192 字节通用硬件工作队列描述符！C23 [[doca_verbs_srq.create_srq_obj]] 直接用 `DEVX_SET(wq, ...)` 在这里填齐链表/连续类型 `wq_type`、保护域 `pd`、步长/深度 `log_wq_stride`/`log_wq_sz` 以及 GPU 显存 `wq_umem_id`/`dbr_umem_id`！',
    what=(
        '相比 [[mlx5_ifc_qpc_bits]] 专管 RC/UD QP，本 `wq` 结构是 ConnectX 为现代模块化队列（RMP/SRQ、原生以太网 RQ/SQ、Striding RQ）设计的统一队列内核：'
        '同样完整支持 `wq_umem_valid=1` + `wq_umem_id` + `wq_umem_offset` 和 `dbr_umem_valid=1` + `dbr_umem_id` + `dbr_addr`，把共享接收队列的 WQE 环和门铃记录直接安放进 GPU 显存！'
    ),
    life='内嵌于 [[mlx5_ifc_rmpc_bits.wq]]，由 C23 [[doca_verbs_srq.create_srq_obj]] 填充提交。',
    sections={
        'wq_type': '① 队列组织形态（链表/连续）、保护域、UAR 与门铃记录偏移',
        'log_wq_stride': '② 步长、深度、页大小与 GPU 显存 WQ/DBR UMEM 绑定',
    },
    m={
        # ① 基础形态与 PD/UAR
        'wq_type': '4 位队列组织模式：`0`=链表型（每条 WQE 带 16B [[doca_internal_mlx5_wqe_mprq_next_seg]]），`1`=连续环形（对应 C23 [[doca_verbs_srq_type]]）！',
        'wq_signature': '1 位开关：启用 WQE 硬件签名校验。',
        'end_padding_mode': '2 位尾部 Cacheline 对齐填充模式。',
        'cd_slave': '1 位开关：标记本 WQ 作为 Core-Direct 从属队列。',
        'page_offset': '5 位页内偏移（传统 `pas` 模式使用）。',
        'pd': '24 位所属硬件保护域编号（PDN，由 C23 [[doca_verbs_srq]] 经 [[mlx5dv_pd.pdn]] 提取填入）。',
        'uar_page': '24 位绑定的 UAR 门铃页号（RMP 接收池仅用 DBR 时可填 `0`）。',
        'dbr_addr': '64 位门铃记录地址：当 `dbr_umem_valid=1` 时为 DBR 在 `dbr_umem_id` 中的字节偏移量。',
        # ② 几何尺寸与 UMEM
        'log_wq_stride': '4 位编码：单条 WQE 占用字节数的对数（`log2(m_rcv_wqe_size)`）。',
        'log_wq_pg_sz': '5 位编码：页大小对数（UMEM 模式下填 `0` 由固件自动推导）。',
        'log_wq_sz': '5 位指数：队列总 WQE 槽位数对数（`log2(m_srq_size)`）。',
        'dbr_umem_valid': '1 位开关：置 `1` 启用 `dbr_umem_id` 存放门铃记录（C23 [[doca_verbs_srq]] 必置 `1`）。',
        'wq_umem_valid': '1 位开关：置 `1` 启用 `wq_umem_id` 存放接收 WQE 环形缓冲（支持 GPU 显存！）。',
        'dbr_umem_id': '32 位 UMEM ID：存放 DBR 门铃记录的 [[doca_verbs_umem]] 硬件编号。',
        'wq_umem_id': '32 位 UMEM ID：存放 WQ WQE 数组的 [[doca_verbs_umem]] 硬件编号。',
        'wq_umem_offset': '64 位字节偏移：WQE 数组在 `wq_umem_id` 中的起始偏移（对应 [[doca_verbs_srq_init_attr.external_umem_offset]]）。',
        'pas': '变长 64 位物理页地址数组（`wq_umem_valid=0` 时使用）。',
    },
)

N[1524] = dict(
    expect='mlx5_ifc_rmpc_bits',
    zh='接收内存池硬件上下文（Receive Memory Pool Context, RMPC）',
    brief='C23 [[doca_verbs_srq.create_srq_obj]] 创建共享接收队列（SRQ/RMP）时填写的顶层硬件上下文：设置初始态 `state=RDY`、可选循环接收模式 `basic_cyclic_rcv_wqe` 并内嵌核心 [[mlx5_ifc_wq_bits]]！',
    what='在 ConnectX 新世代架构里，RMP（Receive Memory Pool）统一承担共享接收池角色，其编号 `rmpn` 可直接填入 RC QP 的 `qpc.srqn_rmpn_xrqn` 供多条 QP 共享收包！',
    life='内嵌于 [[mlx5_ifc_create_rmp_in_bits.ctx]]。',
    m={
        'state': '4 位 RMP 状态（建队时设 `MLX5_RMPC_STATE_RDY = 1` 立即可用）。',
        'basic_cyclic_rcv_wqe': '1 位开关：启用基础循环接收 WQE 模式（适用于连续型 SRQ）。',
        'wq': '内嵌 [[mlx5_ifc_wq_bits]]，携带 PD、步长、深度、链表/连续类型与 UMEM/DBR 映射。',
    },
)

N[1525] = dict(
    expect='mlx5_ifc_create_rmp_in_bits',
    zh='★ 创建接收内存池命令输入包（`CREATE_RMP_IN` —— C23 SRQ 建队命令）',
    brief='C23 [[doca_verbs_srq.create_srq_obj]] 下发给 ConnectX 固件的建队信箱包（`MLX5_CMD_OP_CREATE_RMP = 0x90c`），携带 [[mlx5_ifc_rmpc_bits]] 创建支持 GPU 显存 UMEM 的共享接收队列！',
    what='配合输出包 [[mlx5_ifc_create_rmp_out_bits]] 拿回硬件编号 `rmpn`（存入 `doca_verbs_srq.m_srq_num`）。',
    life='`CREATE_RMP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_RMP`（`0x90c`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式。',
        'ctx': '内嵌 [[mlx5_ifc_rmpc_bits]]，携带完整 RMP 与 WQ 硬件配置。',
    },
)

N[1526] = dict(
    expect='mlx5_ifc_create_rmp_out_bits',
    zh='创建接收内存池命令输出包（`CREATE_RMP_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_RMP`（`0x90c`）的响应包，C23 [[doca_verbs_srq.create_srq_obj]] 从这里读回 24 位 `rmpn` 作为 `m_srq_num` 供多条 QP 共享绑定！',
    what='与 [[mlx5_ifc_create_rmp_in_bits]] 成对使用。',
    life='`CREATE_RMP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'rmpn': '24 位编号：固件分配的接收内存池/共享接收队列编号（SRQN/RMPN）。',
    },
)

N[1527] = dict(
    expect='mlx5_ifc_create_sq_out_bits',
    zh='创建原生 SQ 命令输出包（`CREATE_SQ_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_SQ`（`0x904`）的精简响应标尺，提取固件分配的 24 位发送队列编号 `sqn`。',
    what='配合 [[mlx5_ifc_destroy_sq_in_bits]] 与 [[mlx5_ifc_modify_sq_in_bits]] 管理原生以太网发送队列。',
    life='`CREATE_SQ` 命令输出缓冲区标尺。',
    m={
        'sqn': '24 位编号：固件分配的原生以太网发送队列号（SQN）。',
    },
)

N[1528] = dict(
    expect='mlx5_ifc_destroy_sq_in_bits',
    zh='销毁原生 SQ 命令输入包（`DESTROY_SQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_SQ`（`0x906`）的输入包，按 24 位 `sqn` 回收原生以太网发送队列。',
    what='与 [[mlx5_ifc_create_sq_out_bits]] 成对使用。',
    life='`DESTROY_SQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_SQ`（`0x906`）。',
        'uid': '16 位用户隔离域 ID。',
        'sqn': '24 位要销毁的原生 SQ 编号。',
    },
)

N[1529] = dict(
    expect='mlx5_ifc_create_rq_out_bits',
    zh='创建原生 RQ 命令输出包（`CREATE_RQ_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_RQ`（`0x908`）的精简响应标尺，提取固件分配的 24 位接收队列编号 `rqn`。',
    what='供绑定到 TIR 或 RSS 间接表 RQT。',
    life='`CREATE_RQ` 命令输出缓冲区标尺。',
    m={
        'rqn': '24 位编号：固件分配的原生以太网接收队列号（RQN）。',
    },
)

N[1530] = dict(
    expect='mlx5_ifc_destroy_rq_in_bits',
    zh='销毁原生 RQ 命令输入包（`DESTROY_RQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_RQ`（`0x90a`）的输入包，按 24 位 `rqn` 回收原生以太网接收队列。',
    what='与 [[mlx5_ifc_create_rq_out_bits]] 成对使用。',
    life='`DESTROY_RQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_RQ`（`0x90a`）。',
        'uid': '16 位用户隔离域 ID。',
        'rqn': '24 位要销毁的原生 RQ 编号。',
    },
)

N[1531] = dict(
    expect='mlx5_ifc_create_rqt_out_bits',
    zh='创建 RSS 接收间接表命令输出包（`CREATE_RQT_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_RQT`（`0x916`）的精简响应标尺，提取新分配的 24 位接收队列间接表编号 `rqtn`。',
    what='RQT 将多个 RQ 编组供 TIR 执行硬件 RSS 哈希负载分担。',
    life='`CREATE_RQT` 命令输出缓冲区标尺。',
    m={
        'rqtn': '24 位编号：固件分配的 RSS 间接表编号（RQTN）。',
    },
)

N[1532] = dict(
    expect='mlx5_ifc_destroy_rqt_in_bits',
    zh='销毁 RSS 接收间接表命令输入包（`DESTROY_RQT_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_RQT`（`0x918`）的输入包，按 24 位 `rqtn` 回收间接表。',
    what='销毁前需先销毁绑定到此 RQT 的 TIR。',
    life='`DESTROY_RQT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_RQT`（`0x918`）。',
        'uid': '16 位用户隔离域 ID。',
        'rqtn': '24 位要销毁的 RQT 编号。',
    },
)

N[1533] = dict(
    expect='mlx5_ifc_create_tis_out_bits',
    zh='创建发送传输接口命令输出包（`CREATE_TIS_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_TIS`（`0x912`）的精简响应标尺，提取新分配的 24 位发送传输接口编号 `tisn`。',
    what='配合 [[mlx5_ifc_query_tis_in_bits]]、[[mlx5_ifc_modify_tis_in_bits]] 与 [[mlx5_ifc_destroy_tis_in_bits]] 形成完整 TIS 生命周期。',
    life='`CREATE_TIS` 命令输出缓冲区标尺。',
    m={
        'tisn': '24 位编号：固件分配的发送传输接口编号（TISN）。',
    },
)

N[1534] = dict(
    expect='mlx5_ifc_destroy_tis_in_bits',
    zh='销毁发送传输接口命令输入包（`DESTROY_TIS_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_TIS`（`0x914`）的输入包，按 24 位 `tisn` 回收 TIS 对象。',
    what='与 [[mlx5_ifc_create_tis_out_bits]] 成对使用。',
    life='`DESTROY_TIS` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_TIS`（`0x914`）。',
        'uid': '16 位用户隔离域 ID。',
        'tisn': '24 位要销毁的 TIS 编号。',
    },
)

N[1535] = dict(
    expect='mlx5_ifc_alloc_q_counter_out_bits',
    zh='分配队列计数器命令输出包（`ALLOC_Q_COUNTER_OUT`）',
    brief='`MLX5_CMD_OP_ALLOC_Q_COUNTER`（`0x771`）的精简响应标尺，提取 8 位队列统计计数器集 ID `counter_set_id`（可填入 [[mlx5_ifc_qpc_bits.counter_set_id]] 统计 QP 丢包/乱序/重传）。',
    what='与 [[mlx5_ifc_dealloc_q_counter_in_bits]] 成对使用。',
    life='`ALLOC_Q_COUNTER` 命令输出缓冲区标尺。',
    m={
        'counter_set_id': '8 位编号：固件分配的队列统计计数器集 ID。',
    },
)

N[1536] = dict(
    expect='mlx5_ifc_dealloc_q_counter_in_bits',
    zh='释放队列计数器命令输入包（`DEALLOC_Q_COUNTER_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_Q_COUNTER`（`0x772`）的输入包，归还 8 位队列计数器集。',
    what='与 [[mlx5_ifc_alloc_q_counter_out_bits]] 成对使用。',
    life='`DEALLOC_Q_COUNTER` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_Q_COUNTER`（`0x772`）。',
        'counter_set_id': '8 位要释放的队列计数器集 ID。',
    },
)

N[1537] = dict(
    expect='mlx5_ifc_alloc_modify_header_context_out_bits',
    zh='分配报文头改写上下文命令输出包',
    brief='`MLX5_CMD_OP_ALLOC_MODIFY_HEADER_CONTEXT`（`0x940`）的精简响应标尺，提取 32 位改写上下文句柄 `modify_header_id`。',
    what='供硬件流表规则引用以执行预编译的 `SET`/`ADD`/`COPY` 报文改写指令列表。',
    life='`ALLOC_MODIFY_HEADER_CONTEXT` 命令输出缓冲区标尺。',
    m={
        'modify_header_id': '32 位句柄 ID：固件分配的报文头改写上下文编号。',
    },
)

N[1538] = dict(
    expect='mlx5_ifc_dealloc_modify_header_context_in_bits',
    zh='释放报文头改写上下文命令输入包',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_MODIFY_HEADER_CONTEXT`（`0x941`）的输入包，按 32 位 `modify_header_id` 回收改写上下文。',
    what='与 [[mlx5_ifc_alloc_modify_header_context_out_bits]] 成对使用。',
    life='`DEALLOC_MODIFY_HEADER_CONTEXT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_MODIFY_HEADER_CONTEXT`（`0x941`）。',
        'modify_header_id': '32 位要释放的报文头改写上下文编号。',
    },
)

N[1539] = dict(
    expect='mlx5_ifc_create_scheduling_element_out_bits',
    zh='创建调度元素命令输出包（专属指令版 `0x782`）',
    brief='传统专属命令 `MLX5_CMD_OP_CREATE_SCHEDULING_ELEMENT`（`0x782`）的精简响应标尺，提取 32 位 `scheduling_element_id`。',
    what='对应前文通用对象版 [[mlx5_ifc_create_sched_elem_in_bits]] 的传统命令对。',
    life='`CREATE_SCHEDULING_ELEMENT` 命令输出缓冲区标尺。',
    m={
        'scheduling_element_id': '32 位编号：固件分配的 QoS 调度元素 ID。',
    },
)

N[1540] = dict(
    expect='mlx5_ifc_create_scheduling_element_in_bits',
    zh='创建调度元素命令输入包（专属指令版 `0x782`）',
    brief='传统专属命令 `MLX5_CMD_OP_CREATE_SCHEDULING_ELEMENT`（`0x782`）的精简输入标尺，指定操作码与调度层级 `scheduling_hierarchy`。',
    what='与 [[mlx5_ifc_create_scheduling_element_out_bits]] 成对使用。',
    life='`CREATE_SCHEDULING_ELEMENT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_SCHEDULING_ELEMENT`（`0x782`）。',
        'scheduling_hierarchy': '8 位调度层级编码（参见 [[mlx5_sched_hierarchy_type]]）。',
    },
)

N[1541] = dict(
    expect='mlx5_ifc_destroy_scheduling_element_in_bits',
    zh='销毁调度元素命令输入包（`DESTROY_SCHEDULING_ELEMENT_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_SCHEDULING_ELEMENT`（`0x783`）的输入包，按层级与 ID 销毁调度节点。',
    what='销毁前需先摘除其下所有子节点与绑定的队列。',
    life='`DESTROY_SCHEDULING_ELEMENT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_SCHEDULING_ELEMENT`（`0x783`）。',
        'scheduling_hierarchy': '8 位所属调度层级。',
        'scheduling_element_id': '32 位要销毁的调度元素 ID。',
    },
)

N[1542] = dict(
    expect='mlx5_ifc_add_vxlan_udp_dport_in_bits',
    zh='注册 VXLAN 目的 UDP 端口命令输入包',
    brief='`MLX5_CMD_OP_ADD_VXLAN_UDP_DPORT`（`0x827`）的精简输入标尺，向网卡硬件解析器登记 VXLAN 隧道目的 UDP 端口号（默认 `4789`）以开启内层校验和/TSO/RSS 卸载。',
    what='与 [[mlx5_ifc_delete_vxlan_udp_dport_in_bits]] 成对使用。',
    life='`ADD_VXLAN_UDP_DPORT` 命令输入缓冲区标尺。',
    m={
        'vxlan_udp_port': '16 位端口号：要注册给硬件识别的 VXLAN 目的 UDP 端口。',
    },
)

N[1543] = dict(
    expect='mlx5_ifc_delete_vxlan_udp_dport_in_bits',
    zh='注销 VXLAN 目的 UDP 端口命令输入包',
    brief='向固件发送 `MLX5_CMD_OP_DELETE_VXLAN_UDP_DPORT`（`0x828`）的输入包，移除此前注册的 VXLAN 目的 UDP 端口。',
    what='与 [[mlx5_ifc_add_vxlan_udp_dport_in_bits]] 成对使用。',
    life='`DELETE_VXLAN_UDP_DPORT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DELETE_VXLAN_UDP_DPORT`（`0x828`）。',
        'vxlan_udp_port': '16 位要注销的 VXLAN 目的 UDP 端口号。',
    },
)

N[1544] = dict(
    expect='mlx5_ifc_set_l2_table_entry_in_bits',
    zh='设置二层转发表项命令输入包（`SET_L2_TABLE_ENTRY_IN`）',
    brief='`MLX5_CMD_OP_SET_L2_TABLE_ENTRY`（`0x829`）的精简输入标尺，指定要写入的片上 L2 表槽位索引 `table_index`。',
    what='与 [[mlx5_ifc_delete_l2_table_entry_in_bits]] 成对维护二层 MAC/VLAN 转发表。',
    life='`SET_L2_TABLE_ENTRY` 命令输入缓冲区标尺。',
    m={
        'table_index': '24 位槽位号：L2 转发表项下标（受 [[mlx5_ifc_cmd_hca_cap_bits.log_max_l2_table]] 限制）。',
    },
)

N[1545] = dict(
    expect='mlx5_ifc_delete_l2_table_entry_in_bits',
    zh='删除二层转发表项命令输入包（`DELETE_L2_TABLE_ENTRY_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DELETE_L2_TABLE_ENTRY`（`0x82b`）的输入包，按 `table_index` 清除 L2 转发表项。',
    what='与 [[mlx5_ifc_set_l2_table_entry_in_bits]] 成对使用。',
    life='`DELETE_L2_TABLE_ENTRY` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DELETE_L2_TABLE_ENTRY`（`0x82b`）。',
        'table_index': '24 位要删除的 L2 表项下标。',
    },
)

N[1546] = dict(
    expect='mlx5_ifc_create_srq_out_bits',
    zh='创建传统 SRQ 命令输出包（`CREATE_SRQ_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_SRQ`（`0x700`）的精简响应标尺，提取固件分配的 24 位共享接收队列编号 `srqn`。',
    what='与 [[mlx5_ifc_destroy_srq_in_bits]] 成对使用（注：C23 [[doca_verbs_srq]] 使用新式 `CREATE_RMP` 获取 `rmpn`）。',
    life='`CREATE_SRQ` 命令输出缓冲区标尺。',
    m={
        'srqn': '24 位编号：固件分配的共享接收队列号（SRQN）。',
    },
)

N[1547] = dict(
    expect='mlx5_ifc_destroy_srq_in_bits',
    zh='销毁传统 SRQ 命令输入包（`DESTROY_SRQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_SRQ`（`0x701`）的输入包，按 24 位 `srqn` 销毁共享接收队列。',
    what='与 [[mlx5_ifc_create_srq_out_bits]] 成对使用。',
    life='`DESTROY_SRQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_SRQ`（`0x701`）。',
        'uid': '16 位用户隔离域 ID。',
        'srqn': '24 位要销毁的 SRQ 编号。',
    },
)

N[1548] = dict(
    expect='mlx5_ifc_create_xrc_srq_out_bits',
    zh='创建 XRC SRQ 命令输出包（`CREATE_XRC_SRQ_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_XRC_SRQ`（`0x705`）的精简响应标尺，提取 24 位扩展可靠连接共享接收队列号 `xrc_srqn`。',
    what='用于大规模多进程共享连接的 XRC 传输模式。',
    life='`CREATE_XRC_SRQ` 命令输出缓冲区标尺。',
    m={
        'xrc_srqn': '24 位编号：固件分配的 XRC SRQ 编号。',
    },
)

N[1549] = dict(
    expect='mlx5_ifc_destroy_xrc_srq_in_bits',
    zh='销毁 XRC SRQ 命令输入包（`DESTROY_XRC_SRQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_XRC_SRQ`（`0x706`）的输入包，按 `xrc_srqn` 销毁 XRC SRQ。',
    what='与 [[mlx5_ifc_create_xrc_srq_out_bits]] 成对使用。',
    life='`DESTROY_XRC_SRQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_XRC_SRQ`（`0x706`）。',
        'uid': '16 位用户隔离域 ID。',
        'xrc_srqn': '24 位要销毁的 XRC SRQ 编号。',
    },
)

N[1550] = dict(
    expect='mlx5_ifc_create_dct_out_bits',
    zh='创建动态连接目标端命令输出包（`CREATE_DCT_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_DCT`（`0x710`）的响应标尺：提取 24 位动态连接目标端号 `dctn` 以及 32 位增强连接建立能力编码 `ece`（对应 C21 `ibv_ece`！）。',
    what='ECE（Enhanced Connection Establishment）用于在建连握手期间向对端通告网卡私有优化能力位图。',
    life='`CREATE_DCT` 命令输出缓冲区标尺。',
    m={
        'dctn': '24 位编号：固件分配的动态连接目标端号（DCTN）。',
        'ece': '32 位增强连接建立能力编码（Enhanced Connection Establishment，对应 C21 [[ibv_ece]]）。',
    },
)

N[1551] = dict(
    expect='mlx5_ifc_destroy_dct_in_bits',
    zh='销毁动态连接目标端命令输入包（`DESTROY_DCT_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_DCT`（`0x711`）的输入包，按 24 位 `dctn` 回收 DCT。',
    what='与 [[mlx5_ifc_create_dct_out_bits]] 成对使用。',
    life='`DESTROY_DCT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_DCT`（`0x711`）。',
        'uid': '16 位用户隔离域 ID。',
        'dctn': '24 位要销毁的 DCT 编号。',
    },
)

N[1552] = dict(
    expect='mlx5_ifc_create_xrq_out_bits',
    zh='创建扩展接收队列命令输出包（`CREATE_XRQ_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_XRQ`（`0x717`）的精简响应标尺，提取 24 位扩展接收队列号 `xrqn`（支持硬件 Tag Matching 标签匹配卸载）。',
    what='与 [[mlx5_ifc_destroy_xrq_in_bits]] 成对使用。',
    life='`CREATE_XRQ` 命令输出缓冲区标尺。',
    m={
        'xrqn': '24 位编号：固件分配的扩展接收队列编号（XRQN）。',
    },
)

N[1553] = dict(
    expect='mlx5_ifc_destroy_xrq_in_bits',
    zh='销毁扩展接收队列命令输入包（`DESTROY_XRQ_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_XRQ`（`0x718`）的输入包，按 24 位 `xrqn` 回收扩展接收队列。',
    what='与 [[mlx5_ifc_create_xrq_out_bits]] 成对使用。',
    life='`DESTROY_XRQ` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_XRQ`（`0x718`）。',
        'uid': '16 位用户隔离域 ID。',
        'xrqn': '24 位要销毁的 XRQ 编号。',
    },
)

N[1554] = dict(
    expect='mlx5_ifc_attach_to_mcg_in_bits',
    zh='挂载 QP 至组播组命令输入包（`ATTACH_TO_MCG_IN`）',
    brief='`MLX5_CMD_OP_ATTACH_TO_MCG`（`0x806`）的精简输入标尺，将指定 `qpn` 加入 16 字节 `multicast_gid` 标识的 InfiniBand 硬件组播组（对应 C21 `ibv_attach_mcast`）。',
    what='与 [[mlx5_ifc_detach_from_mcg_in_bits]] 成对使用。',
    life='`ATTACH_TO_MCG` 命令输入缓冲区标尺。',
    m={
        'qpn': '24 位要加入组播组的硬件 QP 编号。',
        'multicast_gid': '16 字节数组（`[16][0x8]`）：目标 InfiniBand 组播组 128 位 GID（MGID）。',
    },
)

N[1555] = dict(
    expect='mlx5_ifc_detach_from_mcg_in_bits',
    zh='从组播组解绑 QP 命令输入包（`DETACH_FROM_MCG_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DETACH_FROM_MCG`（`0x807`）的输入包，将指定 `qpn` 移出 `multicast_gid` 组播组（对应 C21 `ibv_detach_mcast`）。',
    what='与 [[mlx5_ifc_attach_to_mcg_in_bits]] 成对使用。',
    life='`DETACH_FROM_MCG` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DETACH_FROM_MCG`（`0x807`）。',
        'uid': '16 位用户隔离域 ID。',
        'qpn': '24 位要移出组播组的硬件 QP 编号。',
        'multicast_gid': '16 字节目标组播组 GID（MGID）。',
    },
)

N[1556] = dict(
    expect='mlx5_ifc_alloc_xrcd_out_bits',
    zh='分配 XRC 保护域命令输出包（`ALLOC_XRCD_OUT`）',
    brief='`MLX5_CMD_OP_ALLOC_XRCD`（`0x80e`）的精简响应标尺，提取新分配的 24 位 XRC 域编号 `xrcd`（可填入 [[mlx5_ifc_qpc_bits.xrcd]]）。',
    what='与 [[mlx5_ifc_dealloc_xrcd_in_bits]] 成对使用。',
    life='`ALLOC_XRCD` 命令输出缓冲区标尺。',
    m={
        'xrcd': '24 位编号：固件分配的 XRC 保护域 ID。',
    },
)

N[1557] = dict(
    expect='mlx5_ifc_dealloc_xrcd_in_bits',
    zh='释放 XRC 保护域命令输入包（`DEALLOC_XRCD_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_XRCD`（`0x80f`）的输入包，按 24 位 `xrcd` 归还 XRC 域。',
    what='与 [[mlx5_ifc_alloc_xrcd_out_bits]] 成对使用。',
    life='`DEALLOC_XRCD` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_XRCD`（`0x80f`）。',
        'uid': '16 位用户隔离域 ID。',
        'xrcd': '24 位要释放的 XRC 域编号。',
    },
)

# =====================================================================
# 第七部分：片上硬件加密 —— Crypto Login 会话与 DEK 密钥对象（tid 1558~1569）
# =====================================================================

N[1558] = dict(
    expect='匿名枚举@mlx5_ifc.h:5581',
    zh='硬件加密登录会话状态枚举',
    brief='对应 [[mlx5_ifc_crypto_login_obj_bits.state]] 的 4 位状态值，标明当前片上加密会话凭证是否验证通过有效。',
    what='配套 [[mlx5_ifc_crypto_caps_bits]] 的封装密钥安全导入机制使用。',
    life='加密登录对象状态枚举。',
    m={
        'MLX5_CRYPTO_LOGIN_OBJ_STATE_VALID': '`0x0`：登录会话鉴权有效，允许导入封装 DEK 密钥。',
        'MLX5_CRYPTO_LOGIN_OBJ_STATE_INVALID': '`0x1`：登录会话无效或已失效。',
    },
)

N[1559] = dict(
    expect='mlx5_ifc_crypto_login_obj_bits',
    zh='片上加密引擎安全登录会话对象上下文',
    brief='经通用对象 `MLX5_OBJ_TYPE_CRYPTO_LOGIN` 创建的加密会话上下文：携带凭证槽位指针 `credential_pointer`、会话导入 KEK 指针以及 48 字节加密凭证载荷 `credential[12]`！',
    what='登录鉴权通过后，驱动才被允许经 [[mlx5_ifc_encryption_key_obj_bits]] 向芯片安全灌装加密封装后的业务密钥（DEK）。',
    life='内嵌于 [[mlx5_ifc_create_crypto_login_obj_in_bits]] 与 [[mlx5_ifc_query_crypto_login_obj_out_bits]]。',
    m={
        'modify_field_select': '64 位修改位掩码。',
        'state': '4 位会话状态（参见 `匿名枚举@mlx5_ifc.h:5581`：有效/无效）。',
        'credential_pointer': '24 位索引：指向芯片非易失存储中对应安全凭证槽位的编号。',
        'session_import_kek_ptr': '24 位索引：指向本会话用于解包 DEK 的导入 KEK 槽位编号。',
        'credential': '12 个 32 位双字（48 字节）：登录认证凭证密文/令牌数据。',
    },
)

N[1560] = dict(
    expect='mlx5_ifc_create_crypto_login_obj_in_bits',
    zh='创建加密登录会话通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_CRYPTO_LOGIN`）与 [[mlx5_ifc_crypto_login_obj_bits]] 的创建请求包。',
    what='启动片上密码学加速引擎的安全密钥管理会话。',
    life='`CREATE_GENERAL_OBJECT(CRYPTO_LOGIN)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'login_obj': '加密登录会话配置上下文（[[mlx5_ifc_crypto_login_obj_bits]]）。',
    },
)

N[1561] = dict(
    expect='mlx5_ifc_query_crypto_login_obj_out_bits',
    zh='查询加密登录会话通用对象命令输出包',
    brief='组合通用对象输出头与 [[mlx5_ifc_crypto_login_obj_bits]] 的查询应答包（用于检查会话是否处于 `VALID` 态）。',
    what='与 [[mlx5_ifc_create_crypto_login_obj_in_bits]] 成对使用。',
    life='`QUERY_GENERAL_OBJECT(CRYPTO_LOGIN)` 输出缓冲区标尺。',
    m={
        'hdr': '通用对象输出命令头（[[mlx5_ifc_general_obj_out_cmd_hdr_bits]]）。',
        'obj': '固件回填的加密登录会话上下文（[[mlx5_ifc_crypto_login_obj_bits]]）。',
    },
)

N[1562] = dict(
    expect='匿名枚举@mlx5_ifc.h:5615',
    zh='硬件数据加密密钥（DEK）对象状态枚举',
    brief='对应 [[mlx5_ifc_encryption_key_obj_bits.state]]，标明该 DEK 密钥已就绪可用（`READY`）还是解包/校验出错（`ERROR`）。',
    what='查询 DEK 对象健康状态时使用。',
    life='DEK 对象状态枚举。',
    m={
        'MLX5_ENCRYPTION_KEY_OBJ_STATE_READY': '`0x0`：密钥已解包校验就绪，可绑定给 MKey/队列进行线速加解密。',
        'MLX5_ENCRYPTION_KEY_OBJ_STATE_ERROR': '`0x1`：密钥对象异常或解包失败。',
    },
)

N[1563] = dict(
    expect='匿名枚举@mlx5_ifc.h:5620',
    zh='硬件数据加密密钥（DEK）长度编码枚举（128 位 vs 256 位）',
    brief='填入 [[mlx5_ifc_encryption_key_obj_bits.key_size]]，声明 AES 算法密钥位宽为 128-bit 还是 256-bit（AES-XTS 实际包含双密钥对）。',
    what='决定硬件密码学引擎加载多少字节有效密钥材料。',
    life='DEK 密钥尺寸枚举。',
    m={
        'MLX5_ENCRYPTION_KEY_OBJ_KEY_SIZE_SIZE_128': '`0x0`：128 位密钥尺寸（AES-XTS-128 使用 256 位双密钥）。',
        'MLX5_ENCRYPTION_KEY_OBJ_KEY_SIZE_SIZE_256': '`0x1`：256 位密钥尺寸（AES-XTS-256 使用 512 位双密钥）。',
    },
)

N[1564] = dict(
    expect='匿名枚举@mlx5_ifc.h:5625',
    zh='硬件数据加密密钥（DEK）用途编码枚举（AES-XTS）',
    brief='填入 [[mlx5_ifc_encryption_key_obj_bits.key_purpose]]，指定该 DEK 用于 AES-XTS 块/存储数据加解密。',
    what='对应 [[mlx5_ifc_cmd_hca_cap_bits.aes_xts]] 能力开关。',
    life='DEK 用途枚举。',
    m={
        'MLX5_ENCRYPTION_KEY_OBJ_KEY_PURPOSE_AES_XTS': '`0x3`：密钥专用于 AES-XTS 块加密卸载（如 NVMe-oF 透明加密）。',
    },
)

N[1565] = dict(
    expect='mlx5_ifc_encryption_key_obj_bits',
    zh='硬件数据加密密钥对象上下文（DEK —— Data Encryption Key）',
    brief='经通用对象 `MLX5_OBJ_TYPE_DEK` 创建的片上业务密钥槽位：记录状态、密钥长度、用途（AES-XTS）、所属保护域 `pd`、自定义不透明标签 `opaque` 以及最长 128 字节密钥材料 `key[32]`！',
    what='创建得到的 DEK 对象 ID 绑定到启用了 `crypto_en` 的 [[mlx5_ifc_mkc_bits]] 后，网卡芯片在 DMA 搬运数据时自动完成线速加密或解密，零 CPU 开销！',
    life='内嵌于 [[mlx5_ifc_create_encryption_key_obj_in_bits]] 与 [[mlx5_ifc_query_encryption_key_obj_out_bits]]。',
    m={
        'modify_field_select': '64 位修改位掩码。',
        'state': '8 位状态码（参见 `匿名枚举@mlx5_ifc.h:5615`：READY / ERROR）。',
        'key_size': '4 位密钥长度编码（参见 `匿名枚举@mlx5_ifc.h:5620`：128 位或 256 位）。',
        'has_keytag': '1 位标志：封装密钥载荷末尾是否附带 8 字节 KeyTag 防误用校验标签。',
        'key_purpose': '4 位用途编码（`0x3`=`AES_XTS`，参见 `匿名枚举@mlx5_ifc.h:5625`）。',
        'pd': '24 位所属硬件保护域号（PDN，限制仅同 PD 队列可使用该密钥）。',
        'opaque': '64 位用户自定义不透明标识数据（原样保存供查询识别）。',
        'key': '32 个 32 位双字（128 字节）：明文或经 Import KEK 封装后的业务加密密钥材料。',
    },
)

N[1566] = dict(
    expect='mlx5_ifc_create_encryption_key_obj_in_bits',
    zh='创建 DEK 加密密钥通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_DEK`）与 [[mlx5_ifc_encryption_key_obj_bits]] 的创建请求包。',
    what='向网卡安全灌装一条数据加密密钥（DEK）。',
    life='`CREATE_GENERAL_OBJECT(DEK)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'key_obj': 'DEK 密钥对象配置上下文（[[mlx5_ifc_encryption_key_obj_bits]]）。',
    },
)

N[1567] = dict(
    expect='mlx5_ifc_query_encryption_key_obj_out_bits',
    zh='查询 DEK 加密密钥通用对象命令输出包',
    brief='组合通用对象输出头与 [[mlx5_ifc_encryption_key_obj_bits]] 的查询应答包（返回密钥健康状态与元数据，明文密钥不可回读）。',
    what='与 [[mlx5_ifc_create_encryption_key_obj_in_bits]] 成对使用。',
    life='`QUERY_GENERAL_OBJECT(DEK)` 输出缓冲区标尺。',
    m={
        'hdr': '通用对象输出命令头（[[mlx5_ifc_general_obj_out_cmd_hdr_bits]]）。',
        'obj': '固件回填的 DEK 对象元数据上下文（[[mlx5_ifc_encryption_key_obj_bits]]）。',
    },
)

N[1568] = dict(
    expect='匿名枚举@mlx5_ifc.h:5663',
    zh='硬件加密与数据完整性签名（T10-DIF）先后顺序枚举',
    brief='配置网卡同时开启“数据加密”与“签名校验（BSF/DIF）”或纯加解密时，决定密文出现在网线侧（Wire）还是主机内存侧（Memory），以及签名作用在明文还是密文上！',
    what='供 MKey BSF/Crypto 块签名域描述符使用。',
    life='加密-签名管线顺序枚举。',
    m={
        'MLX5_ENCRYPTION_ORDER_ENCRYPTED_WIRE_SIGNATURE': '`0x0`：网线侧加密且先加签/密文侧签名模式（写网线加密、读内存解密）。',
        'MLX5_ENCRYPTION_ORDER_ENCRYPTED_MEMORY_SIGNATURE': '`0x1`：内存侧加密且结合签名校验模式。',
        'MLX5_ENCRYPTION_ORDER_ENCRYPTED_RAW_WIRE': '`0x2`：纯网线侧加密（不带签名域，出站加密、入站解密）。',
        'MLX5_ENCRYPTION_ORDER_ENCRYPTED_RAW_MEMORY': '`0x3`：纯内存侧加密（不带签名域）。',
    },
)

N[1569] = dict(
    expect='匿名枚举@mlx5_ifc.h:5670',
    zh='硬件加密算法标准枚举（AES-XTS）',
    brief='标识硬件加解密引擎采用的标准密码学算法规范（`0x0` = IEEE 1619 AES-XTS）。',
    what='与 [[mlx5_ifc_encryption_key_obj_bits]] 配合配置 BSF Crypto 描述符。',
    life='加密算法标准枚举。',
    m={
        'MLX5_ENCRYPTION_STANDARD_AES_XTS': '`0x0`：IEEE 1619 AES-XTS 块加密标准。',
    },
)

# =====================================================================
# 第八部分：固件空操作（NOP）与通用错误诊断码提取模板（tid 1570~1571，全书收官！）
# =====================================================================

N[1570] = dict(
    expect='mlx5_ifc_nop_in_bits',
    zh='固件空操作命令输入包（`NOP_IN` —— 心跳探测与通信验证）',
    brief='最轻量的 16 字节 ConnectX 固件空操作（No-Operation）命令输入包：用于测试主机到网卡固件命令信箱链路是否存活通畅，不修改任何硬件状态！',
    what='与 [[mlx5_ifc_nop_out_bits]] 成对构成 ConnectX 固件指令集的最小回环指令。',
    life='`NOP` 固件命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码（固件 NOP 探测指令码）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（填 `0`）。',
    },
)

N[1571] = dict(
    expect='mlx5_ifc_nop_out_bits',
    zh='★ 固件空操作与通用错误诊断码提取模板（`NOP_OUT` —— 全书第 1464 号收官结构体）',
    brief='所有 ConnectX 固件命令应答包都严格遵循相同的首 8 字节公共头部（`status[0x8]` + `syndrome[0x20]`）！因此 C23 [[doca_verbs_qp.create_qp_obj]]、`doca_verbs_cq.cpp`、`doca_verbs_srq.cpp` 在任意 DevX 命令失败时，都会统一调用 `DEVX_GET(nop_out, out, syndrome)` 从输出缓冲区提取 32 位硬件错误诊断码打印排错！',
    what=(
        '至此，整份 `mlx5_ifc.h`（第 24 章 342 个硬件 PRM 结构体）以及整个 **NCCL 2.28.9 源码全量 24 章、1,464 个结构体/联合体/枚举/类** 已全部贯通闭环！'
        '从顶层用户 API `ncclComm`、拓扑路由、Kernel 调度、GPU 归约核函数、Host Proxy、IB/Socket/GIN/GDAKI 传输层，一路到底层 ConnectX 芯片固件位域，每一环都可通过页面跳转自由穿梭。'
    ),
    life='`NOP` 命令输出及全 C23 DevX 错误日志通用 `syndrome` 提取标尺。',
    m={
        'status': '8 位固件命令返回状态码（`0` 表示 `MLX5_CMD_STAT_OK`，非零见第 1 批 `MLX5_CMD_STAT_*`）。',
        'syndrome': '32 位硬件详细错误诊断码（C23 全部 DevX 失败日志中 `syndrome=0x%x` 的直接来源！）。',
    },
)
