# -*- coding: utf-8 -*-
"""第 27 批次（b23_mlx5ifc_3）：C24 第 3/4 批 —— Flex Parser/Definer、改写与通用对象、核心 QPC 与 QP 状态机（mlx5_ifc.h 第 2543~3989 行）

覆盖范围：
  起点 [tid 1335] mlx5_ifc_ste_flex_parser_0_bits (mlx5_ifc.h:2543)
  终点 [tid 1422] mlx5_ifc_query_tis_in_bits (mlx5_ifc.h:3978)
  单文件 mlx5_ifc.h 中后段，共 88 个类型（0 个 copyOf）、879 个成员键（其中 241 个 reserved_at_* / reserved_* 自动 auto，本文件补齐全部 638 个有效成员；CHAPTER_INTRO['C24'] 已在 b23_mlx5ifc_1.py 中完成，此处不重复写）。
"""

N = {}

# =====================================================================
# 第一部分：Flex Parser / 隧道 / 源 GVMI-QP / ICMP 与 v1 内置 Match Definer（tid 1335~1354）
# =====================================================================

N[1335] = dict(
    expect='mlx5_ifc_ste_flex_parser_0_bits',
    zh='STE 匹配器：Flex Parser 可编程解析样本组 0（样本 0~3）',
    brief='承接上一批 [[mlx5_ifc_ste_gre_v1_bits]]，用于匹配网卡 Flex Parser 提取出的前 4 个 32 位自定义协议采样双字（对应 [[mlx5_ifc_dr_match_set_misc4_bits]] 与 [[mlx5_ifc_cmd_hca_cap_bits]] 中的 `flex_parser_id_*`）！',
    what='当报文携带芯片默认固定解析器未覆盖的扩展头（如 Geneve TLV、ICMP/GTP-U 扩展字或自定义私有头）时，硬件 Flex Parser 会把采样到的双字填入 `flex_parser_0..7`，本结构匹配前 4 个（后 4 个见 [[mlx5_ifc_ste_flex_parser_1_bits]]）。',
    life='SW Steering STE 匹配位域模板。',
    m={
        'flex_parser_3': '32 位字段：第 3 号 Flex Parser 可编程采样双字。',
        'flex_parser_2': '32 位字段：第 2 号 Flex Parser 可编程采样双字。',
        'flex_parser_1': '32 位字段：第 1 号 Flex Parser 可编程采样双字。',
        'flex_parser_0': '32 位字段：第 0 号 Flex Parser 可编程采样双字。',
    },
)

N[1336] = dict(
    expect='mlx5_ifc_ste_flex_parser_1_bits',
    zh='STE 匹配器：Flex Parser 可编程解析样本组 1（样本 4~7）',
    brief='接续 [[mlx5_ifc_ste_flex_parser_0_bits]]，匹配网卡 Flex Parser 提取出的后 4 个 32 位自定义协议采样双字（`flex_parser_4..7`）。',
    what='两组 128 位模板合计覆盖全部 8 个 Flex Parser 硬件采样寄存器。',
    life='SW Steering STE 匹配位域模板。',
    m={
        'flex_parser_7': '32 位字段：第 7 号 Flex Parser 可编程采样双字。',
        'flex_parser_6': '32 位字段：第 6 号 Flex Parser 可编程采样双字。',
        'flex_parser_5': '32 位字段：第 5 号 Flex Parser 可编程采样双字。',
        'flex_parser_4': '32 位字段：第 4 号 Flex Parser 可编程采样双字。',
    },
)

N[1337] = dict(
    expect='mlx5_ifc_ste_tunnel_header_bits',
    zh='STE v0 匹配器：通用隧道头前 64 位（ConnectX-5）',
    brief='v0（ConnectX-5）通用隧道报头匹配器，匹配隧道封装头部的前两个 32 位双字（64 位），供非固定模板隧道快速过滤使用（v1 版见 [[mlx5_ifc_ste_tunnel_header_v1_bits]]）。',
    what='对应 [[mlx5_ifc_dr_match_set_misc5_bits]] 中的通用隧道头前两字。',
    life='v0（ConnectX-5）STE 协议匹配位域模板。',
    m={
        'tunnel_header_dw0': '32 位字段：通用隧道报头第 0 个 32 位双字。',
        'tunnel_header_dw1': '32 位字段：通用隧道报头第 1 个 32 位双字。',
    },
)

N[1338] = dict(
    expect='mlx5_ifc_ste_tunnel_header_v1_bits',
    zh='STE v1 匹配器：通用隧道头前 64 位（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_tunnel_header_bits]] 在 ConnectX-6 DX+（v1）世代的对应布局，语义与位宽相同，字段名统一为 `tunnel_header_0`/`1`（与 [[mlx5_ifc_ste_def16_v1_bits]] 等 v1 Definer 保持命名一致）。',
    what='v1 世代通用隧道头匹配模板。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'tunnel_header_0': '32 位字段：通用隧道报头第 0 个 32 位双字。',
        'tunnel_header_1': '32 位字段：通用隧道报头第 1 个 32 位双字。',
    },
)

N[1339] = dict(
    expect='mlx5_ifc_ste_flex_parser_tnl_vxlan_gpe_bits',
    zh='STE Flex Parser 匹配器：VXLAN-GPE 隧道头',
    brief='启用 `MLX5_FLEX_PARSER_VXLAN_GPE_ENABLED` 时，用于匹配 VXLAN-GPE（Generic Protocol Extension）报头的标志位、下一层协议号与 24 位 VNI。',
    what='对应 [[mlx5_ifc_dr_match_set_misc3_bits]] 的 VXLAN-GPE 三项字段。',
    life='SW Steering Flex Parser 隧道匹配位域模板。',
    m={
        'outer_vxlan_gpe_flags': '8 位字段：外层 VXLAN-GPE 报头控制标志字节（含 I/P/B/O 位）。',
        'outer_vxlan_gpe_next_protocol': '8 位字段：外层 VXLAN-GPE 内层载荷协议类型（如 IPv4/IPv6/Ethernet/NSH）。',
        'outer_vxlan_gpe_vni': '24 位字段：外层 VXLAN-GPE 虚拟网络标识符（VNI）。',
    },
)

N[1340] = dict(
    expect='mlx5_ifc_ste_flex_parser_tnl_geneve_bits',
    zh='STE Flex Parser 匹配器：Geneve 隧道头',
    brief='启用 `MLX5_FLEX_PARSER_GENEVE_ENABLED` 时，用于匹配 Geneve（RFC 8926）隧道报头的可变选项长度、OAM 标志、封装协议类型与 24 位 VNI。',
    what='云原生 OVN / Kubernetes 常用 Geneve 隧道替代 VXLAN，本模板使网卡直接按 Geneve 头做硬件流表分发。',
    life='SW Steering Flex Parser 隧道匹配位域模板。',
    m={
        'geneve_opt_len': '6 位字段：Geneve 可变选项部长度（单位 4 字节）。',
        'geneve_oam': '1 位标志：Geneve OAM 运维探测包标志。',
        'geneve_protocol_type': '16 位字段：Geneve 内层载荷 EtherType（如 TEB `0x6558`）。',
        'geneve_vni': '24 位字段：Geneve 虚拟网络标识符（VNI）。',
    },
)

N[1341] = dict(
    expect='mlx5_ifc_ste_flex_parser_tnl_gtpu_bits',
    zh='STE Flex Parser 匹配器：5G GTP-U 隧道头',
    brief='启用 `MLX5_FLEX_PARSER_GTPU_ENABLED` 时，用于匹配 5G/LTE 核心网 GTP-U 报头的标志、消息类型与 32 位隧道端点标识 `gtpu_teid`。',
    what='用于电信 5G UPF 用户面硬件卸载分流。',
    life='SW Steering Flex Parser 隧道匹配位域模板。',
    m={
        'gtpu_msg_flags': '8 位字段：GTP-U 固定报头首字节标志（版本、协议类型与扩展头使能位）。',
        'gtpu_msg_type': '8 位字段：GTP-U 消息类型（如 G-PDU 数据包 `0xff`）。',
        'gtpu_teid': '32 位字段：GTP-U 隧道端点标识符（TEID）。',
    },
)

N[1342] = dict(
    expect='mlx5_ifc_ste_general_purpose_bits',
    zh='STE 匹配器：通用单字查找寄存器（`metadata_reg_a`）',
    brief='仅占用首 32 位的极简 STE 匹配器，专门用于按 32 位通用查找字段（通常绑定 `metadata_reg_a`）进行高速单关键字跳转或表间串联。',
    what='用于多级流表之间传递内部状态值。',
    life='SW Steering STE 通用查找位域模板。',
    m={
        'general_purpose_lookup_field': '32 位通用查找字段（通常对应硬件元数据寄存器 `metadata_reg_a`）。',
    },
)

N[1343] = dict(
    expect='mlx5_ifc_ste_src_gvmi_qp_bits',
    zh='STE v0 匹配器：报文来源虚拟功能（GVMI）与源 QP 号（ConnectX-5）',
    brief='v0（ConnectX-5）专用于发送（TX）/ E-Switch FDB 的来源身份匹配器：按报文出自哪一个虚拟功能 `source_gvmi`、哪一条队列 `source_qp`（SQN/QPN）以及是否环回或发起端来区分租户与流！',
    what='在 RDMA 发送流表或虚拟交换机防欺骗（Anti-Spoofing）场景下，通过本模板精确锁定具体某条 QP 发出的报文（v1 重排版见 [[mlx5_ifc_ste_src_gvmi_qp_v1_bits]]）。',
    life='v0（ConnectX-5）STE 来源身份匹配位域模板。',
    m={
        'loopback_syndrome': '8 位诊断码：片上环回报文携带的环回原因码。',
        'source_gvmi': '16 位标识：发出该报文的虚拟功能全局 ID（PF/VF/SF 的 GVMI）。',
        'force_lb': '1 位标志：强制本地环回标记。',
        'functional_lb': '1 位标志：功能性片上环回标记。',
        'source_is_requestor': '1 位标志：在 RDMA 流量中区分发出方是请求端（Requester，如 Write/Read 发起方）还是响应端（Responder）。',
        'source_qp': '24 位队列号：发出该报文的源 QP 编号或以太网 SQ 编号（SQN）。',
    },
)

N[1344] = dict(
    expect='mlx5_ifc_ste_src_gvmi_qp_v1_bits',
    zh='STE v1 匹配器：报文来源虚拟功能（GVMI）与源 QP 号（ConnectX-6 DX+）',
    brief='[[mlx5_ifc_ste_src_gvmi_qp_bits]] 的 ConnectX-6 DX+（v1）重排版：将 `functional_lb` 挪到首双字，并微调了 `force_lb` 与 `source_is_requestor` 的比特偏移。',
    what='v1 世代 TX / FDB 来源身份与 RDMA 源 QP 匹配模板（字段名简写为 `loopback_synd`）。',
    life='v1（ConnectX-6 DX+）STE 来源身份匹配位域模板。',
    m={
        'loopback_synd': '8 位环回诊断码（对应 v0 的 `loopback_syndrome`）。',
        'functional_lb': '1 位功能性片上环回标记（v1 移至首双字第 15 位）。',
        'source_gvmi': '16 位发出报文的虚拟功能全局 ID（GVMI）。',
        'force_lb': '1 位强制本地环回标记。',
        'source_is_requestor': '1 位标志：区分 RDMA 请求端还是响应端。',
        'source_qp': '24 位源 QP / SQ 编号。',
    },
)

N[1345] = dict(
    expect='mlx5_ifc_ste_icmp_v1_bits',
    zh='STE v1 匹配器：ICMP / ICMPv6 报头与载荷（ConnectX-6 DX+）',
    brief='v1（ConnectX-6 DX+）用于匹配 IPv4 ICMP 与 IPv6 ICMPv6 报文的 128 位模板：涵盖类型 `icmp_type`、代码 `icmp_code`、头部 4 字节数据及前 4 字节载荷。',
    what='常用于硬件防火墙精确放行/拦截 Ping（Echo Request/Reply）或 NDP 邻居发现报文。',
    life='v1（ConnectX-6 DX+）STE 协议匹配位域模板。',
    m={
        'icmp_payload_data': '32 位字段：ICMP 载荷前 4 字节数据。',
        'icmp_header_data': '32 位字段：ICMP 头部紧随校验和后的 4 字节数据（如 Echo Identifier + Sequence）。',
        'icmp_type': '8 位字段：ICMP / ICMPv6 消息类型。',
        'icmp_code': '8 位字段：ICMP / ICMPv6 消息子代码。',
    },
)

N[1346] = dict(
    expect='mlx5_ifc_ste_def0_v1_bits',
    zh='STE v1 硬件内置匹配定义器 0（Definer 0：Metadata C0/C1 + 完整 L2 双 VLAN + TCP/校验位）',
    brief='ConnectX-6 DX+ 引入 256 位宽硬件 **Match Definer**（单条 STE 匹配宽度翻倍！），`def0` 把 `reg_c_0/1`、完整目的+源 MAC、EtherType、双层 VLAN、外/内层校验和合法位与 8 位 TCP 标志打包在一跳完成！',
    what='在 v0 世代需要 2~3 级 STE 才能同时匹配的“元数据 + 双 MAC + 双 VLAN + TCP 标志”，在 v1 里只需选用内置 Definer 0 即可 1 跳命中，极大降低延迟。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 0 布局模板。',
    sections={
        'metadata_reg_c_0': '① 元数据寄存器、目的 MAC、EtherType 与首/次层 VLAN',
        'smac_47_16': '② 源 MAC、外/内层硬件校验通过位与 TCP 控制标志',
    },
    m={
        'metadata_reg_c_0': '32 位硬件元数据寄存器 `C0`。',
        'metadata_reg_c_1': '32 位硬件元数据寄存器 `C1`。',
        'dmac_47_16': '32 位目的 MAC 高 32 位。',
        'dmac_15_0': '16 位目的 MAC 低 16 位。',
        'ethertype': '16 位以太网类型（EtherType）。',
        'sx_sniffer': '1 位发送抓包标记。',
        'functional_loopback': '1 位功能环回标记。',
        'ip_frag': '1 位 IP 分片标志。',
        'qp_type': '2 位 QP 类型编码。',
        'encapsulation_type': '2 位隧道封装类型。',
        'port': '2 位物理端口号。',
        'outer_l3_type': '2 位外层 L3 类型（无/IPv4/IPv6）。',
        'outer_l4_type': '2 位外层 L4 类型（无/TCP/UDP）。',
        'first_vlan_qualifier': '2 位第一层 VLAN 类型（无/C-VLAN/S-VLAN）。',
        'first_priority': '3 位第一层 VLAN 优先级。',
        'first_cfi': '1 位第一层 VLAN CFI 位。',
        'first_vlan_id': '12 位第一层 VLAN ID。',
        'force_loopback': '1 位强制本地环回标记。',
        'second_vlan_qualifier': '2 位第二层 VLAN 类型。',
        'second_priority': '3 位第二层 VLAN 优先级。',
        'second_cfi': '1 位第二层 VLAN CFI 位。',
        'second_vlan_id': '12 位第二层 VLAN ID。',
        'smac_47_16': '32 位源 MAC 高 32 位。',
        'smac_15_0': '16 位源 MAC 低 16 位。',
        'inner_ipv4_checksum_ok': '1 位内层 IPv4 校验和合法位。',
        'inner_l4_checksum_ok': '1 位内层 L4 校验和合法位。',
        'outer_ipv4_checksum_ok': '1 位外层 IPv4 校验和合法位。',
        'outer_l4_checksum_ok': '1 位外层 L4 校验和合法位。',
        'inner_l3_ok': '1 位内层 L3 头部合法位。',
        'inner_l4_ok': '1 位内层 L4 头部合法位。',
        'outer_l3_ok': '1 位外层 L3 头部合法位。',
        'outer_l4_ok': '1 位外层 L4 头部合法位。',
        'tcp_cwr': '1 位 TCP CWR 标志。',
        'tcp_ece': '1 位 TCP ECE 标志。',
        'tcp_urg': '1 位 TCP URG 标志。',
        'tcp_ack': '1 位 TCP ACK 标志。',
        'tcp_psh': '1 位 TCP PSH 标志。',
        'tcp_rst': '1 位 TCP RST 标志。',
        'tcp_syn': '1 位 TCP SYN 标志。',
        'tcp_fin': '1 位 TCP FIN 标志。',
    },
)

N[1347] = dict(
    expect='mlx5_ifc_ste_def2_v1_bits',
    zh='STE v1 硬件内置匹配定义器 2（Definer 2：外层完整 L3/L4 报头详情 + Metadata A）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 2：聚合 `metadata_reg_a`、外层 IPv4/IPv6 全部精细报头（版本/IHL/DSCP/ECN/TTL/协议/分片/校验和/IPv6 流标签/包长）、外层 L4 端口、TCP 9 位标志及校验合法位！',
    what='适用于需要按外层 L3/L4 非地址精细字段（如 DSCP/TTL/分片偏移/包长/端口）一步匹配的高级安全与 QoS 规则。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 2 布局模板。',
    sections={
        'metadata_reg_a': '① 元数据 A 与外层 L3 精细报头（IPv4/IPv6 字段与包长）',
        'outer_l4_sport': '② 外层 L4 端口、TCP 标志与外/内层校验和状态',
    },
    m={
        'metadata_reg_a': '32 位硬件元数据寄存器 `A`。',
        'outer_ip_version': '4 位外层 IP 版本号（4 或 6）。',
        'outer_ip_ihl': '4 位外层 IPv4 头部长度（IHL）。',
        'outer_ip_dscp': '6 位外层 IP DSCP 优先级。',
        'outer_ip_ecn': '2 位外层 IP ECN 拥塞位。',
        'outer_ip_ttl': '8 位外层 IPv4 TTL 或 IPv6 Hop Limit。',
        'outer_ip_protocol': '8 位外层 L4 协议号。',
        'outer_ip_identification': '16 位外层 IPv4 分片标识符。',
        'outer_ip_flags': '3 位外层 IPv4 分片控制标志。',
        'outer_ip_fragment_offset': '13 位外层 IPv4 分片偏移量。',
        'outer_ip_total_length': '16 位外层 IPv4 总字节长度。',
        'outer_ip_checksum': '16 位外层 IPv4 报头校验和。',
        'outer_ip_flow_label': '20 位外层 IPv6 流标签。',
        'outer_eth_packet_length': '16 位外层以太网帧总长度。',
        'outer_ip_payload_length': '16 位外层 IPv6 载荷长度。',
        'outer_l4_sport': '16 位外层 L4 源端口。',
        'outer_l4_dport': '16 位外层 L4 目的端口。',
        'outer_data_offset': '4 位外层 TCP 报头数据偏移（头长）。',
        'outer_ip_frag': '1 位外层 IP 分片标志。',
        'tcp_ns': '1 位 TCP NS 位。',
        'tcp_cwr': '1 位 TCP CWR 位。',
        'tcp_ece': '1 位 TCP ECE 位。',
        'tcp_urg': '1 位 TCP URG 位。',
        'tcp_ack': '1 位 TCP ACK 位。',
        'tcp_psh': '1 位 TCP PSH 位。',
        'tcp_rst': '1 位 TCP RST 位。',
        'tcp_syn': '1 位 TCP SYN 位。',
        'tcp_fin': '1 位 TCP FIN 位。',
        'outer_ip_frag_first': '1 位外层 IP 首个分片标志。',
        'inner_ipv4_checksum_ok': '1 位内层 IPv4 校验和合法位。',
        'inner_l4_checksum_ok': '1 位内层 L4 校验和合法位。',
        'outer_ipv4_checksum_ok': '1 位外层 IPv4 校验和合法位。',
        'outer_l4_checksum_ok': '1 位外层 L4 校验和合法位。',
        'inner_l3_ok': '1 位内层 L3 头部合法位。',
        'inner_l4_ok': '1 位内层 L4 头部合法位。',
        'outer_l3_ok': '1 位外层 L3 头部合法位。',
        'outer_l4_ok': '1 位外层 L4 头部合法位。',
    },
)

N[1348] = dict(
    expect='mlx5_ifc_ste_def6_v1_bits',
    zh='STE v1 硬件内置匹配定义器 6（Definer 6：IPv6 目的地址 + 外层 L4 端口与 TCP 标志）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 6：利用 256 位宽度把完整的 128 位目的 IPv6 地址与外层 L4 源/目的端口、TCP 标志、校验位合并成 1 条 STE！',
    what='极大加速 IPv6 入站服务分发（无需把目的 IPv6 和端口拆成两级流表）。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 6 布局模板。',
    m={
        'dst_ipv6_127_96': '32 位目的 IPv6 地址第 127~96 位。',
        'dst_ipv6_95_64': '32 位目的 IPv6 地址第 95~64 位。',
        'dst_ipv6_63_32': '32 位目的 IPv6 地址第 63~32 位。',
        'dst_ipv6_31_0': '32 位目的 IPv6 地址第 31~0 位。',
        'outer_l4_sport': '16 位外层 L4 源端口。',
        'outer_l4_dport': '16 位外层 L4 目的端口。',
        'l4_ok': '1 位 L4 头部合法位。',
        'l3_ok': '1 位 L3 头部合法位。',
        'ip_frag': '1 位 IP 分片标志。',
        'tcp_ns': '1 位 TCP NS 位。',
        'tcp_cwr': '1 位 TCP CWR 位。',
        'tcp_ece': '1 位 TCP ECE 位。',
        'tcp_urg': '1 位 TCP URG 位。',
        'tcp_ack': '1 位 TCP ACK 位。',
        'tcp_psh': '1 位 TCP PSH 位。',
        'tcp_rst': '1 位 TCP RST 位。',
        'tcp_syn': '1 位 TCP SYN 位。',
        'tcp_fin': '1 位 TCP FIN 位。',
    },
)

N[1349] = dict(
    expect='mlx5_ifc_ste_def16_v1_bits',
    zh='STE v1 硬件内置匹配定义器 16（Definer 16：128 位通用隧道头 + 随机数 + 源 GVMI/SQN）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 16：打包完整 128 位 `tunnel_header_0..3`、硬件伪随机数（用于硬件按比例随机采样）、`metadata_reg_a` 与报文来源 `source_gvmi` / `source_sqn`！',
    what='兼顾自定义隧道过滤、随机流量采样和源队列隔离的一体化模板。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 16 布局模板。',
    m={
        'tunnel_header_0': '32 位通用隧道报头第 0 字。',
        'tunnel_header_1': '32 位通用隧道报头第 1 字。',
        'tunnel_header_2': '32 位通用隧道报头第 2 字。',
        'tunnel_header_3': '32 位通用隧道报头第 3 字。',
        'random_number': '16 位硬件随机数（按掩码匹配实现硬件 1/2^N 随机采样）。',
        'metadata_reg_a': '32 位硬件元数据寄存器 `A`。',
        'outer_l3_type': '2 位外层 L3 协议类型。',
        'outer_l4_type': '2 位外层 L4 协议类型。',
        'outer_first_vlan_type': '2 位外层首层 VLAN 类型。',
        'functional_lb': '1 位功能环回标记。',
        'source_gvmi': '16 位来源虚拟功能全局 ID（GVMI）。',
        'force_lb': '1 位强制环回标记。',
        'outer_ip_frag': '1 位外层 IP 分片标志。',
        'source_is_requester': '1 位标志：RDMA 报文是否出自请求端。',
        'source_sqn': '24 位来源发送队列/QP 编号（Source SQN）。',
    },
)

N[1350] = dict(
    expect='mlx5_ifc_ste_def22_v1_bits',
    zh='STE v1 硬件内置匹配定义器 22（Definer 22：外层完整 L2+L3+L4 五元组 + Metadata C0）',
    brief='ConnectX-6 DX+ 256 位宽全能模板 Definer 22：把外层源/目的 IPv4、L4 源/目的端口、首层 VLAN、`metadata_reg_c_0` 以及完整外层目的/源 MAC 全装进同一条 STE，一跳完成全栈分类！',
    what='面向 OVS 硬件卸载的核心一跳流表模板，同时满足二层 MAC/VLAN、三层 IP 与四层端口精确匹配。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 22 布局模板。',
    m={
        'outer_ip_src_addr': '32 位外层源 IPv4 地址。',
        'outer_ip_dst_addr': '32 位外层目的 IPv4 地址。',
        'outer_l4_sport': '16 位外层 L4 源端口。',
        'outer_l4_dport': '16 位外层 L4 目的端口。',
        'sx_sniffer': '1 位发送抓包标记。',
        'functional_loopback': '1 位功能环回标记。',
        'outer_ip_frag': '1 位外层 IP 分片标志。',
        'qp_type': '2 位 QP 类型编码。',
        'encapsulation_type': '2 位隧道封装类型。',
        'port': '2 位物理端口号。',
        'outer_l3_type': '2 位外层 L3 协议类型。',
        'outer_l4_type': '2 位外层 L4 协议类型。',
        'first_vlan_qualifier': '2 位第一层 VLAN 类型。',
        'first_priority': '3 位第一层 VLAN 优先级。',
        'first_cfi': '1 位第一层 VLAN CFI 位。',
        'first_vlan_id': '12 位第一层 VLAN ID。',
        'metadata_reg_c_0': '32 位硬件元数据寄存器 `C0`。',
        'outer_dmac_47_16': '32 位外层目的 MAC 高 32 位。',
        'outer_smac_47_16': '32 位外层源 MAC 高 32 位。',
        'outer_smac_15_0': '16 位外层源 MAC 低 16 位。',
        'outer_dmac_15_0': '16 位外层目的 MAC 低 16 位。',
    },
)

N[1351] = dict(
    expect='mlx5_ifc_ste_def24_v1_bits',
    zh='STE v1 硬件内置匹配定义器 24（Definer 24：Metadata C0~C3 + 外层五元组 + 外/内层协议类型）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 24：专攻多级状态流表（如 CT 连接跟踪）——同时比对 4 个元数据寄存器 `reg_c_0..3`、外层 IPv4 五元组以及外/内层协议族与分片状态！',
    what='注意末尾有两个 1 位环回标志（`functional_lb` 与副本 `functional_lb_dup`），这是为满足硬件对称拼接约束而生的镜像位。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 24 布局模板。',
    m={
        'metadata_reg_c_2': '32 位硬件元数据寄存器 `C2`。',
        'metadata_reg_c_3': '32 位硬件元数据寄存器 `C3`。',
        'metadata_reg_c_0': '32 位硬件元数据寄存器 `C0`。',
        'metadata_reg_c_1': '32 位硬件元数据寄存器 `C1`。',
        'outer_ip_src_addr': '32 位外层源 IPv4 地址。',
        'outer_ip_dst_addr': '32 位外层目的 IPv4 地址。',
        'outer_l4_sport': '16 位外层 L4 源端口。',
        'outer_l4_dport': '16 位外层 L4 目的端口。',
        'inner_ip_protocol': '8 位内层 IP 协议号。',
        'inner_l3_type': '2 位内层 L3 协议类型。',
        'inner_l4_type': '2 位内层 L4 协议类型。',
        'inner_first_vlan_type': '2 位内层首层 VLAN 类型。',
        'inner_ip_frag': '1 位内层 IP 分片标志。',
        'functional_lb': '1 位功能环回标记。',
        'outer_ip_protocol': '8 位外层 IP 协议号。',
        'outer_l3_type': '2 位外层 L3 协议类型。',
        'outer_l4_type': '2 位外层 L4 协议类型。',
        'outer_first_vlan_type': '2 位外层首层 VLAN 类型。',
        'outer_ip_frag': '1 位外层 IP 分片标志。',
        'functional_lb_dup': '1 位功能环回标记硬件对称副本位。',
    },
)

N[1352] = dict(
    expect='mlx5_ifc_ste_def25_v1_bits',
    zh='STE v1 硬件内置匹配定义器 25（Definer 25：隧道内层 IPv4 五元组 + 隧道头 + 外层端口）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 25：专用于 VXLAN/Geneve/GRE 隧道解封场景，一步同时匹配内层 IPv4 源/目的地址与 L4 端口、64 位隧道头以及外层 UDP 目的端口！',
    what='让云虚拟化网关单跳即可识别特定隧道里的特定内层五元组流。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 25 布局模板。',
    m={
        'inner_ip_src_addr': '32 位内层源 IPv4 地址。',
        'inner_ip_dst_addr': '32 位内层目的 IPv4 地址。',
        'inner_l4_sport': '16 位内层 L4 源端口。',
        'inner_l4_dport': '16 位内层 L4 目的端口。',
        'tunnel_header_0': '32 位隧道报头第 0 字（如 VNI/Key）。',
        'tunnel_header_1': '32 位隧道报头第 1 字。',
        'port_number_dup': '2 位物理端口号对称副本位。',
        'inner_l3_type': '2 位内层 L3 类型。',
        'inner_l4_type': '2 位内层 L4 类型。',
        'inner_first_vlan_type': '2 位内层首层 VLAN 类型。',
        'port_number': '2 位物理端口号。',
        'outer_l3_type': '2 位外层 L3 类型。',
        'outer_l4_type': '2 位外层 L4 类型。',
        'outer_first_vlan_type': '2 位外层首层 VLAN 类型。',
        'outer_l4_dport': '16 位外层 L4 目的端口（如 VXLAN `4789` / Geneve `6081`）。',
    },
)

N[1353] = dict(
    expect='mlx5_ifc_ste_def26_v1_bits',
    zh='STE v1 硬件内置匹配定义器 26（Definer 26：源 IPv6 + 双层 VLAN + 源 MAC + TCP 标志）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 26：将 128 位源 IPv6 地址与 48 位源 MAC、双层 VLAN、L2/L3/L4 校验合法位、协议号及 TCP 控制标志组合在一跳完成（适用于 IPv6 源防欺骗与入向安全组）！',
    what='注意源码中协议号成员存在原始拼写 `ip_porotcol`（`protocol` 的笔误，保留原名以匹配源码）。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 26 布局模板。',
    m={
        'src_ipv6_127_96': '32 位源 IPv6 地址第 127~96 位。',
        'src_ipv6_95_64': '32 位源 IPv6 地址第 95~64 位。',
        'src_ipv6_63_32': '32 位源 IPv6 地址第 63~32 位。',
        'src_ipv6_31_0': '32 位源 IPv6 地址第 31~0 位。',
        'ip_frag': '1 位 IP 分片标志。',
        'l3_type': '2 位 L3 协议类型。',
        'l4_type': '2 位 L4 协议类型。',
        'first_vlan_type': '2 位第一层 VLAN 类型。',
        'first_priority': '3 位第一层 VLAN 优先级。',
        'first_cfi': '1 位第一层 VLAN CFI 位。',
        'first_vlan_id': '12 位第一层 VLAN ID。',
        'l2_ok': '1 位 L2 头部合法位。',
        'l3_ok': '1 位 L3 头部合法位。',
        'l4_ok': '1 位 L4 头部合法位。',
        'second_vlan_type': '2 位第二层 VLAN 类型。',
        'second_priority': '3 位第二层 VLAN 优先级。',
        'second_cfi': '1 位第二层 VLAN CFI 位。',
        'second_vlan_id': '12 位第二层 VLAN ID。',
        'smac_47_16': '32 位源 MAC 高 32 位。',
        'smac_15_0': '16 位源 MAC 低 16 位。',
        'ip_porotcol': '8 位 IP 协议号 / Next Header（源码原拼写为 `ip_porotcol`）。',
        'tcp_cwr': '1 位 TCP CWR 位。',
        'tcp_ece': '1 位 TCP ECE 位。',
        'tcp_urg': '1 位 TCP URG 位。',
        'tcp_ack': '1 位 TCP ACK 位。',
        'tcp_psh': '1 位 TCP PSH 位。',
        'tcp_rst': '1 位 TCP RST 位。',
        'tcp_syn': '1 位 TCP SYN 位。',
        'tcp_fin': '1 位 TCP FIN 位。',
    },
)

N[1354] = dict(
    expect='mlx5_ifc_ste_def28_v1_bits',
    zh='STE v1 硬件内置匹配定义器 28（Definer 28：5G GTP-U TEID + 外/内层双 IPv4 五元组）',
    brief='ConnectX-6 DX+ 256 位宽内置 Definer 28：专为 5G 移动核心网 GTP-U 隧道打造，一跳同时锁定 `flex_gtpu_teid`、外层 IPv4 五元组和内层用户 IPv4 五元组！',
    what='将 5G 基站-核心网双层五元组匹配浓缩到单条 STE。',
    life='v1（ConnectX-6 DX+）256 位硬件 Match Definer 28 布局模板。',
    m={
        'inner_l4_sport': '16 位内层 L4 源端口。',
        'inner_l4_dport': '16 位内层 L4 目的端口。',
        'flex_gtpu_teid': '32 位 GTP-U 隧道端点 ID（由 Flex Parser 提取）。',
        'inner_ip_src_addr': '32 位内层源 IPv4 地址。',
        'inner_ip_dst_addr': '32 位内层目的 IPv4 地址。',
        'outer_ip_src_addr': '32 位外层源 IPv4 地址。',
        'outer_ip_dst_addr': '32 位外层目的 IPv4 地址。',
        'outer_l4_sport': '16 位外层 L4 源端口。',
        'outer_l4_dport': '16 位外层 L4 目的端口（GTP-U 为 `2152`）。',
        'inner_ip_protocol': '8 位内层 IP 协议号。',
        'inner_l3_type': '2 位内层 L3 类型。',
        'inner_l4_type': '2 位内层 L4 类型。',
        'inner_first_vlan_type': '2 位内层首层 VLAN 类型。',
        'inner_ip_frag': '1 位内层 IP 分片标志。',
        'functional_lb': '1 位功能环回标记。',
        'outer_ip_protocol': '8 位外层 IP 协议号。',
        'outer_l3_type': '2 位外层 L3 类型。',
        'outer_l4_type': '2 位外层 L4 类型。',
        'outer_first_vlan_type': '2 位外层首层 VLAN 类型。',
        'outer_ip_frag': '1 位外层 IP 分片标志。',
        'functional_lb_dup': '1 位功能环回标记对称副本位。',
    },
)

# =====================================================================
# 第二部分：报文头改写动作指令、重封装上下文与流计数器命令（tid 1355~1369）
# =====================================================================

N[1355] = dict(
    expect='mlx5_ifc_set_action_in_bits',
    zh='报文头改写固件指令：`SET` 赋值动作（64 位）',
    brief='传给 `MLX5_CMD_OP_ALLOC_MODIFY_HEADER_CONTEXT`（`0x940`）的标准 64 位 `SET` 改写指令：将 `data` 写入由 `field`（见 `MLX5_ACTION_IN_FIELD_OUT_*`）、`offset` 和 `length` 指定的报文头或元数据寄存器比特段！',
    what='与上一批 STE v1 内联版 [[mlx5_ifc_ste_double_action_set_v1_bits]] 对应，本结构是经固件命令分配改写上下文时使用的标准 PRM 输入格式。',
    life='报文头改写动作数组元素。',
    m={
        'action_type': '4 位动作类型，固定填 `MLX5_ACTION_TYPE_SET`（`0x1`）。',
        'field': '12 位目标字段编号（参见 `匿名枚举@mlx5_ifc.h:3032` 的 `MLX5_ACTION_IN_FIELD_OUT_*`）。',
        'offset': '5 位字段内起始比特偏移（0~31）。',
        'length': '5 位修改比特宽度（`0` 表示修改整 32 位）。',
        'data': '32 位要写入的立即数常量值。',
    },
)

N[1356] = dict(
    expect='mlx5_ifc_add_action_in_bits',
    zh='报文头改写固件指令：`ADD` 增量加减动作（64 位）',
    brief='传给 `ALLOC_MODIFY_HEADER_CONTEXT` 的标准 64 位 `ADD` 指令：对 `field` 指定报文字段加上有符号 32 位增量 `data`（如路由转发时对 TTL/Hop Limit 加 `-1`）。',
    what='硬件执行完 `ADD` 后会自动增量重算 IPv4/TCP/UDP 校验和。',
    life='报文头改写动作数组元素。',
    m={
        'action_type': '4 位动作类型，固定填 `MLX5_ACTION_TYPE_ADD`（`0x2`）。',
        'field': '12 位目标字段编号（如 `OUT_IP_TTL` / `OUT_IPV6_HOPLIMIT` / `OUT_TCP_SEQ_NUM`）。',
        'data': '32 位有符号增量值（负数以二进制补码表示）。',
    },
)

N[1357] = dict(
    expect='mlx5_ifc_copy_action_in_bits',
    zh='报文头改写固件指令：`COPY` 字段间按位拷贝动作（64 位）',
    brief='传给 `ALLOC_MODIFY_HEADER_CONTEXT` 的标准 64 位 `COPY` 指令：从 `src_field[src_offset .. +length]` 复制指定比特到 `dst_field[dst_offset .. +length]`，常用于报文头与元数据寄存器互拷！',
    what='支持跨协议字段与 `metadata_reg_c_*` 的任意比特段迁移。',
    life='报文头改写动作数组元素。',
    m={
        'action_type': '4 位动作类型，固定填 `MLX5_ACTION_TYPE_COPY`（`0x3`）。',
        'src_field': '12 位源字段编号。',
        'src_offset': '5 位源字段内起始比特偏移。',
        'length': '5 位拷贝比特宽度（`0` 表示 32 位）。',
        'dst_field': '12 位目标字段编号。',
        'dst_offset': '5 位目标字段内起始比特偏移。',
    },
)

N[1358] = dict(
    expect='匿名枚举@mlx5_ifc.h:3026',
    zh='报文头改写指令动作类型枚举（`MLX5_ACTION_TYPE_*`）',
    brief='定义 `SET`（赋值）、`ADD`（加减）、`COPY`（拷贝）三种基础硬件改写微操作码，填入上述 3 个动作结构的 `action_type` 字段。',
    what='对应 [[mlx5_ifc_header_modify_cap_properties_bits]] 汇报的三类能力。',
    life='改写指令 `action_type` 常量枚举。',
    m={
        'MLX5_ACTION_TYPE_SET': '`0x1`：常量覆写赋值（对应 [[mlx5_ifc_set_action_in_bits]]）。',
        'MLX5_ACTION_TYPE_ADD': '`0x2`：增量加减运算（对应 [[mlx5_ifc_add_action_in_bits]]）。',
        'MLX5_ACTION_TYPE_COPY': '`0x3`：源/目的字段按位拷贝（对应 [[mlx5_ifc_copy_action_in_bits]]）。',
    },
)

N[1359] = dict(
    expect='匿名枚举@mlx5_ifc.h:3032',
    zh='报文头改写可操作字段编号总表（`MLX5_ACTION_IN_FIELD_OUT_*`）',
    brief='列出 35 个可供硬件 `SET`/`ADD`/`COPY` 指令直接改写的外层报文字段与元数据寄存器编号，覆盖 MAC、VLAN、IPv4/IPv6、DSCP/TTL、TCP/UDP 端口与序号、GTP-U TEID 及 `reg_a`/`reg_b`/`reg_c_0..5`！',
    what='填入 [[mlx5_ifc_set_action_in_bits.field]]、[[mlx5_ifc_add_action_in_bits.field]] 及 [[mlx5_ifc_copy_action_in_bits]] 的 `src_field`/`dst_field`。下面按 L2/L3/L4 与元数据分成 3 组。',
    life='硬件报文改写字段 ID 枚举。',
    sections={
        'MLX5_ACTION_IN_FIELD_OUT_SMAC_47_16': '① L2 MAC / EtherType / VLAN 与 L3/L4 基础字段（0x1~0xc）',
        'MLX5_ACTION_IN_FIELD_OUT_SIPV6_127_96': '② IPv6/IPv4 地址、VLAN ID 与 IPv6 Hop Limit（0xd~0x47）',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGA': '③ 硬件元数据寄存器与 TCP 序号/GTP-U（0x49~0x6E）',
    },
    m={
        # ① L2/L3/L4 基础
        'MLX5_ACTION_IN_FIELD_OUT_SMAC_47_16': '`0x1`：外层源 MAC 高 32 位。',
        'MLX5_ACTION_IN_FIELD_OUT_SMAC_15_0': '`0x2`：外层源 MAC 低 16 位。',
        'MLX5_ACTION_IN_FIELD_OUT_ETHERTYPE': '`0x3`：外层 EtherType。',
        'MLX5_ACTION_IN_FIELD_OUT_DMAC_47_16': '`0x4`：外层目的 MAC 高 32 位。',
        'MLX5_ACTION_IN_FIELD_OUT_DMAC_15_0': '`0x5`：外层目的 MAC 低 16 位。',
        'MLX5_ACTION_IN_FIELD_OUT_IP_DSCP': '`0x6`：外层 IP DSCP 服务优先级（可用于动态重标 RoCE 流量优先级）。',
        'MLX5_ACTION_IN_FIELD_OUT_TCP_FLAGS': '`0x7`：外层 TCP 控制标志位。',
        'MLX5_ACTION_IN_FIELD_OUT_TCP_SPORT': '`0x8`：外层 TCP 源端口（SNAT）。',
        'MLX5_ACTION_IN_FIELD_OUT_TCP_DPORT': '`0x9`：外层 TCP 目的端口（DNAT）。',
        'MLX5_ACTION_IN_FIELD_OUT_IP_TTL': '`0xa`：外层 IPv4 TTL（三层路由跳数递减）。',
        'MLX5_ACTION_IN_FIELD_OUT_UDP_SPORT': '`0xb`：外层 UDP 源端口。',
        'MLX5_ACTION_IN_FIELD_OUT_UDP_DPORT': '`0xc`：外层 UDP 目的端口。',
        # ② IP 地址与 VLAN
        'MLX5_ACTION_IN_FIELD_OUT_SIPV6_127_96': '`0xd`：外层源 IPv6 地址第 127~96 位。',
        'MLX5_ACTION_IN_FIELD_OUT_SIPV6_95_64': '`0xe`：外层源 IPv6 地址第 95~64 位。',
        'MLX5_ACTION_IN_FIELD_OUT_SIPV6_63_32': '`0xf`：外层源 IPv6 地址第 63~32 位。',
        'MLX5_ACTION_IN_FIELD_OUT_SIPV6_31_0': '`0x10`：外层源 IPv6 地址第 31~0 位。',
        'MLX5_ACTION_IN_FIELD_OUT_DIPV6_127_96': '`0x11`：外层目的 IPv6 地址第 127~96 位。',
        'MLX5_ACTION_IN_FIELD_OUT_DIPV6_95_64': '`0x12`：外层目的 IPv6 地址第 95~64 位。',
        'MLX5_ACTION_IN_FIELD_OUT_DIPV6_63_32': '`0x13`：外层目的 IPv6 地址第 63~32 位。',
        'MLX5_ACTION_IN_FIELD_OUT_DIPV6_31_0': '`0x14`：外层目的 IPv6 地址第 31~0 位。',
        'MLX5_ACTION_IN_FIELD_OUT_SIPV4': '`0x15`：外层 32 位源 IPv4 地址（SNAT）。',
        'MLX5_ACTION_IN_FIELD_OUT_DIPV4': '`0x16`：外层 32 位目的 IPv4 地址（DNAT）。',
        'MLX5_ACTION_IN_FIELD_OUT_FIRST_VID': '`0x17`：外层第一层 12 位 VLAN ID。',
        'MLX5_ACTION_IN_FIELD_OUT_IPV6_HOPLIMIT': '`0x47`：外层 IPv6 跳数限制（Hop Limit）。',
        # ③ 元数据与扩展
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGA': '`0x49`：硬件元数据寄存器 `reg_a`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGB': '`0x50`：硬件元数据寄存器 `reg_b`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGC_0': '`0x51`：硬件元数据寄存器 `reg_c_0`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGC_1': '`0x52`：硬件元数据寄存器 `reg_c_1`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGC_2': '`0x53`：硬件元数据寄存器 `reg_c_2`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGC_3': '`0x54`：硬件元数据寄存器 `reg_c_3`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGC_4': '`0x55`：硬件元数据寄存器 `reg_c_4`。',
        'MLX5_ACTION_IN_FIELD_OUT_METADATA_REGC_5': '`0x56`：硬件元数据寄存器 `reg_c_5`。',
        'MLX5_ACTION_IN_FIELD_OUT_TCP_SEQ_NUM': '`0x59`：外层 TCP 32 位序列号（用于 TCP 代理/SYN Cookie 偏移调整）。',
        'MLX5_ACTION_IN_FIELD_OUT_TCP_ACK_NUM': '`0x5B`：外层 TCP 32 位确认号。',
        'MLX5_ACTION_IN_FIELD_OUT_GTPU_TEID': '`0x6E`：外层 GTP-U 32 位隧道端点 ID。',
    },
)

N[1360] = dict(
    expect='mlx5_ifc_dctc_bits',
    zh='动态连接目标端上下文精简定义（DCT Context, DCTC）',
    brief='内嵌于 [[mlx5_ifc_query_dct_out_bits.dctc]] 的动态连接目标端（DCT）硬件上下文位域标尺，此处精简突出 `data_in_order`（是否保证接收数据严格按序落盘）标志位。',
    what='在 ConnectX 自适应路由（Adaptive Routing）集群中，查询 DCT 的 `data_in_order` 可判断远端写入是否保证按序到达显存/内存。',
    life='内嵌于 [[mlx5_ifc_query_dct_out_bits]]。',
    m={
        'data_in_order': '1 位标志：指示该 DCT 接收端是否开启严格数据保序落盘模式。',
    },
)

N[1361] = dict(
    expect='mlx5_ifc_packet_reformat_context_in_bits',
    zh='报文重封装/解封装动作上下文输入结构',
    brief='描述一条隧道封装或解封装模板（[[reformat_type]]、封装头总字节数 `reformat_data_size` 及紧随其后的原始封装头字节流），内嵌于 [[mlx5_ifc_alloc_packet_reformat_context_in_bits]] 下发给网卡固件！',
    what='由于 32 位对齐缘故，前 2 字节模板数据放在 `reformat_data[2]`，剩余变长字节接在柔性数组 `more_reformat_data` 中。',
    life='内嵌于 [[mlx5_ifc_alloc_packet_reformat_context_in_bits]]。',
    m={
        'reformat_type': '3 位编码：重封装/解封装转换类型（详见 [[reformat_type]]）。',
        'reformat_data_size': '10 位字节数：随本结构附带的封装报头字节模板总长度。',
        'reformat_data': '前 2 字节固定槽（`[2][0x8]`）：存放封装头模板的第 0、1 字节。',
        'more_reformat_data': '变长柔性字节数组（`[0][0x8]`）：存放封装头模板剩余字节。',
    },
)

N[1362] = dict(
    expect='mlx5_ifc_alloc_packet_reformat_context_in_bits',
    zh='分配报文重封装上下文命令输入包（`ALLOC_PACKET_REFORMAT_CONTEXT_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_ALLOC_PACKET_REFORMAT_CONTEXT`（`0x93d`）的输入信箱，将待封装隧道头模板注册到网卡硬件并换回 `packet_reformat_id`。',
    what='供硬件流表执行 VXLAN/NVGRE/L2/L3 隧道封包前预注册模板。',
    life='`ALLOC_PACKET_REFORMAT_CONTEXT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_ALLOC_PACKET_REFORMAT_CONTEXT`（`0x93d`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'packet_reformat_context': '内嵌 [[mlx5_ifc_packet_reformat_context_in_bits]]，携带重封装类型与完整模板字节流。',
    },
)

N[1363] = dict(
    expect='mlx5_ifc_alloc_packet_reformat_context_out_bits',
    zh='分配报文重封装上下文命令输出包（`ALLOC_PACKET_REFORMAT_CONTEXT_OUT`）',
    brief='`ALLOC_PACKET_REFORMAT_CONTEXT` 的响应包，返回固件分配的 32 位 `packet_reformat_id` 供流表规则引用。',
    what='分配成功返回的 ID 将填入流表规则（FTE/STE）的重封装动作指针字段。',
    life='`ALLOC_PACKET_REFORMAT_CONTEXT` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 表示成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'packet_reformat_id': '32 位句柄 ID：固件分配的报文重封装上下文唯一编号。',
    },
)

N[1364] = dict(
    expect='mlx5_ifc_dealloc_packet_reformat_context_in_bits',
    zh='释放报文重封装上下文命令输入包（`DEALLOC_PACKET_REFORMAT_CONTEXT_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_PACKET_REFORMAT_CONTEXT`（`0x93e`）的输入信箱，按 `packet_reformat_id` 归还重封装模板资源。',
    what='释放前需确保不再有任何硬件流表规则引用此 ID。',
    life='`DEALLOC_PACKET_REFORMAT_CONTEXT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_PACKET_REFORMAT_CONTEXT`（`0x93e`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'packet_reformat_id': '32 位要释放的重封装上下文编号。',
    },
)

N[1365] = dict(
    expect='mlx5_ifc_dealloc_packet_reformat_context_out_bits',
    zh='释放报文重封装上下文命令输出包（`DEALLOC_PACKET_REFORMAT_CONTEXT_OUT`）',
    brief='`DEALLOC_PACKET_REFORMAT_CONTEXT` 的应答包，返回状态码与诊断码。',
    what='确认固件已完成重封装上下文回收。',
    life='`DEALLOC_PACKET_REFORMAT_CONTEXT` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1366] = dict(
    expect='reformat_type',
    zh='报文硬件重封装/解封装转换类型枚举',
    brief='填入 [[mlx5_ifc_packet_reformat_context_in_bits.reformat_type]] 的 5 种隧道封/拆包模式，支持 L2 到 VXLAN/NVGRE/通用 L2 隧道以及 L2 与 L3 隧道之间的双向互转！',
    what='对应 [[mlx5_ifc_flow_table_prop_layout_bits]] 中的 `reformat`、`reformat_l3_tunnel_to_l2`、`reformat_l2_to_l3_tunnel` 能力开关。',
    life='重封装类型常量枚举。',
    m={
        'MLX5_REFORMAT_TYPE_L2_TO_VXLAN': '`0x0`：在原始 L2 帧外层封装 VXLAN 隧道头。',
        'MLX5_REFORMAT_TYPE_L2_TO_NVGRE': '`0x1`：在原始 L2 帧外层封装 NVGRE 隧道头。',
        'MLX5_REFORMAT_TYPE_L2_TO_L2_TUNNEL': '`0x2`：将 L2 帧封装进通用二层隧道（如 Geneve）。',
        'MLX5_REFORMAT_TYPE_L3_TUNNEL_TO_L2': '`0x3`：剥离三层隧道头（如 L3 GRE/GTP-U）并补上二层以太网帧头。',
        'MLX5_REFORMAT_TYPE_L2_TO_L3_TUNNEL': '`0x4`：剥离原二层以太网帧头并封装进三层隧道。',
    },
)

N[1367] = dict(
    expect='mlx5_ifc_alloc_flow_counter_in_bits',
    zh='分配硬件流计数器命令输入包（`ALLOC_FLOW_COUNTER_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_CREATE_FLOW_COUNTER`（`0x939`）的输入包，向网卡申请一个或多个硬件流统计计数器（统计命中该规则的报文数与字节数）。',
    what='可通过 `op_mod` 指定批量分配模式以提高大规模流表建表速度。',
    life='`CREATE_FLOW_COUNTER` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_FLOW_COUNTER`（`0x939`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（单分配或按 `bulk` 批量分配）。',
    },
)

N[1368] = dict(
    expect='mlx5_ifc_alloc_flow_counter_out_bits',
    zh='分配硬件流计数器命令输出包（`ALLOC_FLOW_COUNTER_OUT`）',
    brief='`CREATE_FLOW_COUNTER` 的应答包，返回固件分配的 32 位流计数器编号 `flow_counter_id`（低 24 位写入 STE 的 `counter_id` / `counter_trigger`）。',
    what='分配完成后可绑定到多条流表规则并随时向固件查询实时收发字节数。',
    life='`CREATE_FLOW_COUNTER` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'flow_counter_id': '32 位计数器 ID（批量分配时为首号连续基准 ID）。',
    },
)

N[1369] = dict(
    expect='mlx5_ifc_dealloc_flow_counter_in_bits',
    zh='释放硬件流计数器命令输入包（`DEALLOC_FLOW_COUNTER_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DEALLOC_FLOW_COUNTER`（`0x93a`）的输入包，归还不再使用的硬件流统计计数器。',
    what='释放前需先从流表规则中解绑该计数器。',
    life='`DEALLOC_FLOW_COUNTER` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DEALLOC_FLOW_COUNTER`（`0x93a`）。',
        'flow_counter_id': '32 位要释放的流计数器编号。',
    },
)

# =====================================================================
# 第三部分：通用 DevX 对象框架（General Object）与 vPort 上下文（tid 1370~1386）
# =====================================================================

N[1370] = dict(
    expect='匿名枚举@mlx5_ifc.h:3172',
    zh='通用固件对象类型编号表（`MLX5_OBJ_TYPE_*`）',
    brief='填入 [[mlx5_ifc_general_obj_in_cmd_hdr_bits.obj_type]] 的 11 种通用扩展硬件对象编号：覆盖流计量器、加密密钥 DEK、Match Definer、流采样器、三大 ASO 引擎、QoS 调度器、预留 QPN 与 AV-QP 映射！',
    what='ConnectX 新特性不再为每个对象都新增专属 `opcode`，而是统一复用 `0xa00~0xa03` 四条通用对象增删改查指令，仅凭此处的 `obj_type` 区分具体硬件实体。',
    life='通用 DevX 对象命令的 `obj_type` 常量枚举。',
    m={
        'MLX5_OBJ_TYPE_FLOW_METER': '`0x000a`：传统硬件流计量器对象（对应 [[mlx5_ifc_flow_meter_bits]]）。',
        'MLX5_OBJ_TYPE_DEK': '`0x000C`：硬件数据加密密钥对象（Data Encryption Key，供 AES-XTS/TLS/IPsec 卸载）。',
        'MLX5_OBJ_TYPE_MATCH_DEFINER': '`0x0018`：可编程流表匹配定义器对象（对应 [[mlx5_ifc_definer_bits]]）。',
        'MLX5_OBJ_TYPE_CRYPTO_LOGIN': '`0x001F`：片上加密引擎安全会话登录对象。',
        'MLX5_OBJ_TYPE_FLOW_SAMPLER': '`0x0020`：硬件按比例随机流量采样器对象（对应 [[mlx5_ifc_flow_sampler_bits]]）。',
        'MLX5_OBJ_TYPE_ASO_FLOW_METER': '`0x0024`：新一代 ASO 硬件流计量器对象（供 [[mlx5_ifc_ste_aso_flow_meter_action_v1_bits]] 调用）。',
        'MLX5_OBJ_TYPE_ASO_FIRST_HIT': '`0x0025`：ASO 首次命中位图对象（供 [[mlx5_ifc_ste_aso_first_hit_action_v1_bits]] 调用）。',
        'MLX5_OBJ_TYPE_SCHEDULING_ELEMENT': '`0x0026`：硬件 QoS 流量调度树元素对象。',
        'MLX5_OBJ_TYPE_RESERVED_QPN': '`0x002C`：预留硬件 QPN 编号段对象（粒度受 [[mlx5_ifc_cmd_hca_cap_2_bits.log_reserved_qpn_granularity]] 约束）。',
        'MLX5_OBJ_TYPE_ASO_CT': '`0x0031`：ASO 硬件连接跟踪对象（供 [[mlx5_ifc_ste_aso_ct_action_v1_bits]] 调用）。',
        'MLX5_OBJ_TYPE_AV_QP_MAPPING': '`0x003A`：地址向量（AV）与 QP 映射对象。',
    },
)

N[1371] = dict(
    expect='mlx5_ifc_general_obj_in_cmd_hdr_bits',
    zh='通用固件对象命令统一输入头（16 字节）',
    brief='所有 `CREATE/MODIFY/QUERY/DESTROY_GENERAL_OBJECT`（`0xa00~0xa03`）输入信箱的通用 16 字节头部：指定操作码、对象类型 `obj_type`、对象编号 `obj_id` 及批量创建数量 `log_obj_range`！',
    what='具体对象（如 [[mlx5_ifc_create_flow_meter_in_bits]]、[[mlx5_ifc_create_flow_sampler_in_bits]]、[[mlx5_ifc_create_definer_in_bits]]）只需把本头部与对象专属上下文拼在一起即可构成完整固件命令。',
    life='所有通用 DevX 对象输入命令的公共头部。',
    m={
        'opcode': '16 位操作码（`CREATE=0xa00` / `MODIFY=0xa01` / `QUERY=0xa02` / `DESTROY=0xa03`）。',
        'uid': '16 位用户对象隔离域 ID。',
        'obj_type': '16 位通用对象类型码（见 `匿名枚举@mlx5_ifc.h:3172` 的 `MLX5_OBJ_TYPE_*`）。',
        'obj_id': '32 位对象编号（创建时填 `0`，修改/查询/销毁时填创建返回的 `obj_id`）。',
        'log_obj_range': '5 位指数：批量连续创建同类型对象的数量对数（`2 的 N 次方` 个，`0` 表示创建单个）。',
    },
)

N[1372] = dict(
    expect='mlx5_ifc_general_obj_out_cmd_hdr_bits',
    zh='通用固件对象命令统一输出头（16 字节）',
    brief='所有通用固件对象增删改查命令的统一 16 字节应答头部：包含状态码、诊断码以及新分配或被操作对象的 32 位 `obj_id`。',
    what='与 [[mlx5_ifc_general_obj_in_cmd_hdr_bits]] 成对使用。',
    life='所有通用 DevX 对象输出命令的公共头部。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'obj_id': '32 位对象编号：创建成功时固件返回的新对象唯一 ID（批量创建时为起始首 ID）。',
    },
)

N[1373] = dict(
    expect='mlx5_ifc_flow_meter_bits',
    zh='传统硬件流计量器（Flow Meter）对象上下文',
    brief='定义经通用对象接口创建的硬件限速计量器参数：启停开关 `active`、结果回写寄存器 `return_reg_id`、计量后跳转的目标流表以及 256 位令牌桶速率参数和 SW Steering ICM 入口地址。',
    what='报文跳入该计量器的 ICM 地址后，芯片按 `flow_meter_params` 执行三色令牌桶判色并写入 `return_reg_id`，再跳往 `destination_table_id` 做按色放行或丢弃。',
    life='内嵌于 [[mlx5_ifc_create_flow_meter_in_bits]] 与 [[mlx5_ifc_query_flow_meter_out_bits]]。',
    m={
        'modify_field_select': '64 位修改位掩码：执行 `MODIFY_GENERAL_OBJECT` 时勾选本次要更新的子字段。',
        'active': '1 位开关：`1`=启用计量限速；`0`=旁路直通。',
        'return_reg_id': '4 位寄存器编号：指定将判色结果（红/黄/绿）写回哪一个 `metadata_reg_c_*`。',
        'table_type': '8 位流表域类型（参见 `FS_FT_*`）。',
        'destination_table_id': '24 位表 ID：计量完成后报文跳转的下一级硬件流表编号。',
        'flow_meter_params': '256 位（32 字节）令牌桶速率参数块（CIR/CBS/EIR/EBS 承诺与峰值速率/突发容量配置）。',
        'sw_steering_icm_address_rx': '64 位只读地址：供 RX SW Steering 规则直接跳入本计量器的硬件 ICM 入口地址。',
        'sw_steering_icm_address_tx': '64 位只读地址：供 TX SW Steering 规则直接跳入本计量器的硬件 ICM 入口地址。',
    },
)

N[1374] = dict(
    expect='mlx5_ifc_create_flow_meter_in_bits',
    zh='创建流计量器通用对象命令输入包',
    brief='组合 [[mlx5_ifc_general_obj_in_cmd_hdr_bits]]（`obj_type = MLX5_OBJ_TYPE_FLOW_METER`）与 [[mlx5_ifc_flow_meter_bits]] 的完整创建请求包。',
    what='用于向固件创建硬件限速计量器实例。',
    life='`CREATE_GENERAL_OBJECT(FLOW_METER)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'meter': '流计量器配置上下文（[[mlx5_ifc_flow_meter_bits]]）。',
    },
)

N[1375] = dict(
    expect='mlx5_ifc_query_flow_meter_out_bits',
    zh='查询流计量器通用对象命令输出包',
    brief='组合 [[mlx5_ifc_general_obj_out_cmd_hdr_bits]] 与 [[mlx5_ifc_flow_meter_bits]] 的完整查询应答包（供获取固件分配的 `sw_steering_icm_address_rx/tx`）。',
    what='SW Steering 创建流计量器后需再查一次本结构以拿到硬件 ICM 入口地址。',
    life='`QUERY_GENERAL_OBJECT(FLOW_METER)` 输出缓冲区标尺。',
    m={
        'hdr': '通用对象输出命令头（[[mlx5_ifc_general_obj_out_cmd_hdr_bits]]）。',
        'obj': '固件回填的流计量器完整上下文（[[mlx5_ifc_flow_meter_bits]]）。',
    },
)

N[1376] = dict(
    expect='mlx5_ifc_flow_sampler_bits',
    zh='硬件流量随机采样器（Flow Sampler）对象上下文',
    brief='定义按 `1 / sample_ratio` 概率在硬件层复制/抽样报文的采样器配置：抽中的报文送往 `sample_table_id`（如发给遥测/监控队列），正常主路报文继续走 `default_table_id`！',
    what='实现线速 sFlow / Telemetry 遥测而几乎不影响正常转发吞吐。',
    life='内嵌于 [[mlx5_ifc_create_flow_sampler_in_bits]] 与 [[mlx5_ifc_query_flow_sampler_out_bits]]。',
    m={
        'modify_field_select': '64 位修改位掩码。',
        'table_type': '8 位所属流表域类型（`FS_FT_*`）。',
        'level': '8 位流表层级基准。',
        'ignore_flow_level': '1 位开关：允许忽略常规流表 `level` 递增限制跳转。',
        'sample_ratio': '32 位采样分母 `N`：表示每 `N` 个报文硬件随机抽取 1 个送往采样表（`1` 表示全量镜像）。',
        'sample_table_id': '24 位采样分支流表 ID（被抽中的克隆包进入此表）。',
        'default_table_id': '24 位正常主路流表 ID（原报文继续沿此表转发）。',
        'sw_steering_icm_address_rx': '64 位 RX SW Steering 入口 ICM 地址。',
        'sw_steering_icm_address_tx': '64 位 TX SW Steering 入口 ICM 地址。',
    },
)

N[1377] = dict(
    expect='mlx5_ifc_create_flow_sampler_in_bits',
    zh='创建流量采样器通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_FLOW_SAMPLER`）与 [[mlx5_ifc_flow_sampler_bits]] 的创建请求包。',
    what='向固件创建硬件随机流量采样器。',
    life='`CREATE_GENERAL_OBJECT(FLOW_SAMPLER)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'sampler': '流量采样器配置上下文（[[mlx5_ifc_flow_sampler_bits]]）。',
    },
)

N[1378] = dict(
    expect='mlx5_ifc_query_flow_sampler_out_bits',
    zh='查询流量采样器通用对象命令输出包',
    brief='组合通用对象输出头与 [[mlx5_ifc_flow_sampler_bits]] 的查询应答包（用于读回 SW Steering ICM 入口地址）。',
    what='获取采样器在硬件 ICM 中的跳转目标地址。',
    life='`QUERY_GENERAL_OBJECT(FLOW_SAMPLER)` 输出缓冲区标尺。',
    m={
        'hdr': '通用对象输出命令头（[[mlx5_ifc_general_obj_out_cmd_hdr_bits]]）。',
        'obj': '固件回填的采样器上下文（[[mlx5_ifc_flow_sampler_bits]]）。',
    },
)

N[1379] = dict(
    expect='mlx5_ifc_definer_bits',
    zh='可编程硬件匹配定义器（Match Definer）对象上下文',
    brief='定义经 `MLX5_OBJ_TYPE_MATCH_DEFINER` 动态注册的硬件匹配模板：通过 `format_id` 选定基础布局（如前面的 `def0`~`def28`），并用 `ctrl` 与 352 位 `match_mask_dw_*` 固定整组流表规则共享的提取掩码！',
    what='创建成功后返回的 ID 填入 [[mlx5_ifc_ste_match_bwc_v1_bits.match_definer_ctx_idx]] 或 `hash_definer_ctx_idx`。',
    life='内嵌于 [[mlx5_ifc_create_definer_in_bits]]。',
    m={
        'modify_field_select': '64 位修改位掩码。',
        'format_id': '16 位布局格式号（对应硬件支持的 Definer 模板编号，如 0、2、6、16、22、24、25、26、28）。',
        'ctrl': '160 位控制描述符：配置动态字段选择槽（Dynamic Field Selectors）。',
        'match_mask_dw_11_8': '96 位高段匹配掩码（第 11~8 双字）。',
        'match_mask_dw_7_0': '256 位主段匹配掩码（第 7~0 双字，与 256 位 `ste_def*_v1_bits` 逐位对应）。',
    },
)

N[1380] = dict(
    expect='mlx5_ifc_create_definer_in_bits',
    zh='创建 Match Definer 通用对象命令输入包',
    brief='组合通用对象输入头（`MLX5_OBJ_TYPE_MATCH_DEFINER`）与 [[mlx5_ifc_definer_bits]] 的创建请求包。',
    what='向 ConnectX-6 DX+ 固件注册一条自定义 Match/Hash Definer。',
    life='`CREATE_GENERAL_OBJECT(MATCH_DEFINER)` 输入缓冲区标尺。',
    m={
        'hdr': '通用对象输入命令头（[[mlx5_ifc_general_obj_in_cmd_hdr_bits]]）。',
        'definer': '匹配定义器上下文（[[mlx5_ifc_definer_bits]]）。',
    },
)

N[1381] = dict(
    expect='mlx5_ifc_esw_vport_context_bits',
    zh='E-Switch 虚拟端口上下文（VLAN 策略与 SW Steering 锚点）',
    brief='描述片上 E-Switch 中某个虚拟端口（PF/VF/SF）的硬件 VLAN 自动剥离/强制打标策略（S-VLAN / C-VLAN），以及软件直控流表访问该 vPort 的 RX/TX 硬件 ICM 入口地址！',
    what='通过 `MLX5_CMD_OP_QUERY_ESW_VPORT_CONTEXT`（`0x752`）读回，主要让 SW Steering 知道如何把 FDB 命中报文精准送入某个 VF/SF 虚拟端口。',
    life='内嵌于 [[mlx5_ifc_query_esw_vport_context_out_bits]]。',
    m={
        'vport_svlan_strip': '1 位开关：入站交付给该 vPort 时硬件自动剥离 S-VLAN。',
        'vport_cvlan_strip': '1 位开关：入站交付给该 vPort 时硬件自动剥离 C-VLAN。',
        'vport_svlan_insert': '1 位开关：该 vPort 出站发包时硬件强制压入 S-VLAN。',
        'vport_cvlan_insert': '2 位编码：该 vPort 出站发包时硬件强制压入 C-VLAN 的策略模式。',
        'svlan_cfi': '1 位预设 S-VLAN CFI/DEI 值。',
        'svlan_pcp': '3 位预设 S-VLAN 优先级（PCP）。',
        'svlan_id': '12 位预设 S-VLAN ID。',
        'cvlan_cfi': '1 位预设 C-VLAN CFI/DEI 值。',
        'cvlan_pcp': '3 位预设 C-VLAN 优先级（PCP）。',
        'cvlan_id': '12 位预设 C-VLAN ID。',
        'sw_steering_vport_icm_address_rx': '64 位 RX SW Steering 指向本 vPort 的硬件 ICM 入口地址。',
        'sw_steering_vport_icm_address_tx': '64 位 TX SW Steering 指向本 vPort 的硬件 ICM 入口地址。',
    },
)

N[1382] = dict(
    expect='mlx5_ifc_query_esw_vport_context_out_bits',
    zh='查询 E-Switch vPort 上下文命令输出包',
    brief='`MLX5_CMD_OP_QUERY_ESW_VPORT_CONTEXT`（`0x752`）的响应包，返回状态码与内嵌的 [[mlx5_ifc_esw_vport_context_bits]]。',
    what='供 E-Switch 管理器获取任意 vPort 的 VLAN 与 ICM 地址。',
    life='`QUERY_ESW_VPORT_CONTEXT` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'esw_vport_context': '内嵌 [[mlx5_ifc_esw_vport_context_bits]]。',
    },
)

N[1383] = dict(
    expect='mlx5_ifc_query_esw_vport_context_in_bits',
    zh='查询 E-Switch vPort 上下文命令输入包',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_ESW_VPORT_CONTEXT`（`0x752`）的输入包，可查询自身或由 `vport_number` 指定的其他虚拟端口上下文。',
    what='与 [[mlx5_ifc_query_esw_vport_context_out_bits]] 成对使用。',
    life='`QUERY_ESW_VPORT_CONTEXT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_ESW_VPORT_CONTEXT`（`0x752`）。',
        'op_mod': '16 位操作子模式。',
        'other_vport': '1 位开关：`1` 表示查询 `vport_number` 指定的其他 vPort；`0` 表示自身。',
        'vport_number': '16 位目标虚拟端口编号。',
    },
)

N[1384] = dict(
    expect='mlx5_ifc_nic_vport_context_bits',
    zh='NIC 虚拟端口上下文精简定义（RoCE 使能开关）',
    brief='内嵌于 [[mlx5_ifc_query_nic_vport_context_out_bits]] 的 NIC vPort 上下文标尺，此处精简突出第 31 位 `roce_en`——直接标明当前虚拟端口是否已开启 RoCE（RDMA over Ethernet）功能！',
    what='虚拟化/容器环境下可用本查询确认当前 VF/SF 是否被宿主机放行启用了 RoCE。',
    life='内嵌于 [[mlx5_ifc_query_nic_vport_context_out_bits]]。',
    m={
        'roce_en': '1 位开关：为 `1` 表示当前 NIC 虚拟端口已启用 RoCE RDMA 功能。',
    },
)

N[1385] = dict(
    expect='mlx5_ifc_query_nic_vport_context_out_bits',
    zh='查询 NIC vPort 上下文命令输出包',
    brief='`MLX5_CMD_OP_QUERY_NIC_VPORT_CONTEXT`（`0x754`）的响应包，返回状态码与 [[mlx5_ifc_nic_vport_context_bits]]。',
    what='供用户态 DevX 快速确认本端口 RoCE 使能状态。',
    life='`QUERY_NIC_VPORT_CONTEXT` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'nic_vport_context': '内嵌 [[mlx5_ifc_nic_vport_context_bits]]。',
    },
)

N[1386] = dict(
    expect='mlx5_ifc_query_nic_vport_context_in_bits',
    zh='查询 NIC vPort 上下文命令输入包',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_NIC_VPORT_CONTEXT`（`0x754`）的输入包。',
    what='与 [[mlx5_ifc_query_nic_vport_context_out_bits]] 成对使用。',
    life='`QUERY_NIC_VPORT_CONTEXT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_NIC_VPORT_CONTEXT`（`0x754`）。',
        'op_mod': '16 位操作子模式。',
    },
)

# =====================================================================
# 第四部分：核心重点 —— QP 硬件上下文（ADS / QPC / QPC_EXT）与全套 QP 状态机命令（tid 1387~1417）
#   直接支撑 C23 doca_verbs_qp.cpp 与 C16 GDAKI！
# =====================================================================

N[1387] = dict(
    expect='匿名枚举@mlx5_ifc.h:3368',
    zh='QPC 传输服务类型常量（RC 可靠连接）',
    brief='填入 [[mlx5_ifc_qpc_bits.st]]（Service Type）的常量值：`0x0` 表示 **RC（Reliable Connection，可靠连接）**，C23 [[doca_verbs_qp.create_qp_obj]] 建队时直接写 `DEVX_SET(qpc, qpc, st, MLX5_QPC_ST_RC)`！',
    what='NCCL IB 与 GDAKI 跨机 RDMA Write / Atomic 通信全部建立在 RC 可靠连接之上，确保不丢包、按序确认。',
    life='填入 [[mlx5_ifc_qpc_bits.st]]。',
    m={
        'MLX5_QPC_ST_RC': '`0x0`：可靠连接服务类型（Reliable Connection）。',
    },
)

N[1388] = dict(
    expect='匿名枚举@mlx5_ifc.h:3372',
    zh='QPC 自动路径迁移状态常量（`MIGRATED`）',
    brief='填入 [[mlx5_ifc_qpc_bits.pm_state]]（Path Migration State）的常量值：`0x3` 表示常规单路径/已迁移就绪状态（`MIGRATED`），C23 `doca_verbs_qp.cpp` 在 `INIT2RTR` / `RTR2RTS` 时默认设为该值！',
    what='对应 C21 `ibv_mig_state` 中的 `IBV_MIG_MIGRATED`，表示当前稳定使用主路径 `primary_address_path`，不等待备用路径切换。',
    life='填入 [[mlx5_ifc_qpc_bits.pm_state]]。',
    m={
        'MLX5_QPC_PM_STATE_MIGRATED': '`0x3`：路径已迁移/稳态（使用主路径通信，不触发自动路径切换）。',
    },
)

N[1389] = dict(
    expect='mlx5_ifc_ud_av_bits',
    zh='UD / 无连接硬件地址向量（UD Address Vector）',
    brief='无连接数据报（UD）或 DC 传输使用的硬件地址向量精简位域标尺，记录服务级别/以太网优先级、本端源 GID 索引 `src_addr_index` 与 16 字节远端 GID/IP `rgid_or_rip`。',
    what='面向 RC 连接的主/备路径地址结构则使用下面更完整的 [[mlx5_ifc_ads_bits]]。',
    life='UD/DC 固件命令内嵌地址向量标尺。',
    m={
        'sl_or_eth_prio': '4 位字段：IB 服务级别（SL）或以太网 802.1p 优先级。',
        'src_addr_index': '8 位索引：本端源 GID 表下标（`sgid_index`）。',
        'rgid_or_rip': '16 字节数组（`[16][0x8]`）：远端 128 位 GID 或 RoCEv2 IP 地址。',
    },
)

N[1390] = dict(
    expect='mlx5_ifc_ads_bits',
    zh='QP 地址路径硬件描述符（Address Segment, ADS —— `primary/secondary_address_path`）',
    brief='内嵌在 [[mlx5_ifc_qpc_bits]] 中的 44 字节核心路由结构！C23 [[doca_verbs_qp]] 在 `RST2INIT`、`INIT2RTR`、`RTR2RTS`、`RTS2RTS` 四步改态中反复读写这里的 `vhca_port_num`、`pkey_index`、`rlid`、`grh`、`rgid_rip`、`src_addr_index`、`tclass`/`dscp`、`udp_sport`、`ack_timeout` 以及 RoCE 对端 MAC `rmac_47_32`/`rmac_31_0`！',
    what=(
        '它可以理解为“把 C21 的 [[ibv_ah_attr]] + [[ibv_global_route]] + `port_num` + `pkey_index` + `timeout` + RoCE MAC/UDP 源端口全部融为一体的芯片硬件路由表项”：\n'
        '- **InfiniBand 链路**：固件重点读 `rlid`、`sl`、`pkey_index`、`stat_rate`（跨子网时再开启 `grh` 读 `rgid_rip`）；\n'
        '- **以太网 RoCEv2 链路**：必须置位 `grh=1`，填入对端 16B `rgid_rip`、内核 ARP 解析来的 6B 下一跳以太网 MAC（`rmac_47_32`+`rmac_31_0`）、随机 `udp_sport`（ECMP 打散）以及 `dscp`/`ecn`（无损 PFC/DCQCN）。'
    ),
    life='作为 `primary_address_path` 与 `secondary_address_path` 内嵌于 [[mlx5_ifc_qpc_bits]]。',
    sections={
        'fl': '① 环回、自适应路由、P_Key 与 IB LID/GRH',
        'ack_timeout': '② ACK 超时、源 GID 索引、限速、跳数、流量类别与 16B 远端 GID',
        'f_dscp': '③ RoCEv2 DSCP/ECN/UDP 源端口、物理端口与 48 位对端 MAC',
    },
    m={
        # ① 基础与 IB
        'fl': '1 位标志（Force Loopback）：强制报文在网卡本地环回而不发上物理网线。',
        'free_ar': '1 位标志（Free Adaptive Routing）：允许交换机对本 QP 的报文开启自适应多路径路由。',
        'pkey_index': '16 位分区键表索引（C23 [[doca_verbs_qp_attr.pkey_index]] 写入此处）。',
        'grh': '1 位标志：是否携带全局路由头 GRH（RoCEv2 与跨子网 IB 必须置 `1`）。',
        'mlid': '7 位路径位（IB Source Path Bits / LMC 多 LID 掩码）。',
        'rlid': '16 位远端本地标识符（Remote LID，IB 专用，对应 [[doca_verbs_ah_attr.dlid]]）。',
        # ② 路由与 GID
        'ack_timeout': '5 位局部 ACK 超时指数（`4.096 微秒 * 2 的 N 次方`，`RTR2RTS` 时由 [[doca_verbs_qp_attr.ack_timeout]] 写入）。',
        'src_addr_index': '8 位本端源 GID 表索引（对应 [[doca_verbs_ah_attr.sgid_index]] 与 [[env:NCCL_IB_GID_INDEX]]）。',
        'stat_rate': '4 位静态链路限速等级编码（对应 [[doca_verbs_ah_attr.static_rate]]）。',
        'hop_limit': '8 位三层跳数上限（IP TTL / IPv6 Hop Limit，对应 [[doca_verbs_ah_attr.hop_limit]]）。',
        'tclass': '8 位流量类别（IPv4 TOS / IPv6 Traffic Class，对应 [[doca_verbs_ah_attr.traffic_class]]）。',
        'flow_label': '20 位 IPv6 / GRH 流标签（Flow Label）。',
        'rgid_rip': '16 字节数组（`[16][0x8]`）：远端 128 位 GID（RoCEv2 下编码对端 IPv4/IPv6 地址，由 [[doca_verbs_ah_attr.gid]] 拷贝填入）。',
        # ③ RoCEv2 & MAC
        'f_dscp': '1 位标志（Force DSCP）：强制固件使用本结构下方 `dscp` 覆盖默认 DSCP（C23 `doca_verbs_qp.cpp` 在 RoCE 模式下置 `1`）。',
        'f_ecn': '1 位标志（Force ECN）：强制使用本结构 `ecn` 字段。',
        'f_eth_prio': '1 位标志（Force Eth Prio）：强制使用本结构 `eth_prio` 字段。',
        'ecn': '2 位 RoCEv2 IP 显式拥塞通知（ECN）标记位。',
        'dscp': '6 位 RoCEv2 IP DSCP 优先级（由 `traffic_class 右移 2 位` 写入，可在 `RTS2RTS` 动态热改！）。',
        'udp_sport': '16 位 RoCEv2 UDP 源端口号（C23 [[doca_verbs_qp.init2rtr]] 在 `m_min_udp_sport .. m_max_udp_sport` 内随机选取填入，实现 ECMP 均衡！）。',
        'dei_cfi': '1 位以太网 VLAN DEI/CFI 标志。',
        'eth_prio': '3 位以太网 802.1p 优先级（PCP）。',
        'sl': '4 位服务级别（Service Level，0~15，对应 [[doca_verbs_ah_attr.sl]]）。',
        'vhca_port_num': '8 位本端物理端口号（从 `1` 开始，由 [[doca_verbs_qp_attr.port_num]] 写入）。',
        'rmac_47_32': '16 位高段：RoCE 远端/下一跳 48 位以太网 MAC 地址的高 16 位（由 C23 `resolve_remote_mac()` 经 [[mlx5dv_ah]] 提取填入！）。',
        'rmac_31_0': '32 位低段：RoCE 远端/下一跳 48 位以太网 MAC 地址的低 32 位。',
    },
)

N[1391] = dict(
    expect='匿名枚举@mlx5_ifc.h:3434',
    zh='QPC 硬件时间戳格式枚举（`ts_format`）',
    brief='填入 [[mlx5_ifc_qpc_bits.ts_format]] 的 2 位枚举，决定该 QP 产生完成 CQE 时附带的硬件时间戳采用自由运行计数器、默认格式还是实时 PTP 时钟！',
    what='对应 [[mlx5_ifc_roce_cap_bits.qp_ts_format]] 能力位。',
    life='填入 [[mlx5_ifc_qpc_bits.ts_format]]。',
    m={
        'MLX5_QPC_TIMESTAMP_FORMAT_FREE_RUNNING': '`0x0`：自由运行高频硬件时钟计数（按 `device_frequency_khz` 换算）。',
        'MLX5_QPC_TIMESTAMP_FORMAT_DEFAULT': '`0x1`：沿用网卡默认时间戳格式。',
        'MLX5_QPC_TIMESTAMP_FORMAT_REAL_TIME': '`0x2`：实时 PTP 同步墙钟时间戳（纳秒级跨机对齐）。',
    },
)

N[1392] = dict(
    expect='mlx5_ifc_qpc_bits',
    zh='ConnectX 队列对核心硬件上下文（QP Context, QPC）',
    key=True,
    brief='整本 `mlx5_ifc.h` 中与 NCCL GDAKI / C23 [[doca_verbs_qp]] 联系最紧密的核心硬件结构（228 字节，71 个有效字段 + 33 个保留间隙）！从 `CREATE_QP`、`RST2INIT`、`INIT2RTR`、`RTR2RTS` 到 `QUERY_QP`，网卡固件里每一条 RDMA 连接的全部家当（状态、PD、SQ/RQ 深度、UAR 门铃页、对端 QPN、主/备路由 [[mlx5_ifc_ads_bits]]、PSN 序号、重传策略、远端读写/原子权限、CQ 绑定、DBR 显存 UMEM 及硬件收发计数器）全都在这张表里！',
    what=(
        '初学者读懂这张 QPC 表，就彻底打通了 **C21 标准 Verbs（`ibv_qp_init_attr`/`ibv_qp_attr`）→ C23 `doca_verbs_qp.cpp` → ConnectX 网卡芯片硬件** 的完整脉络：\n'
        '1. **建队阶段（[[mlx5_ifc_create_qp_in_bits]]）**：填 `st=RC`、`pd`、`uar_page`、`user_index`、`log_sq_size`/`log_rq_size`/`rq_type`、`cqn_snd`/`cqn_rcv`、`cd_master`，以及 GPU 显存门铃记录 `dbr_umem_valid=1` + `dbr_umem_id` + `dbr_addr`；\n'
        '2. **握手改态三部曲**：`RST2INIT` 写端口/P_Key 与远端权限 `rre`/`rwe`/`rae`/`atomic_mode`；`INIT2RTR` 写 `remote_qpn`、`mtu`、`next_rcv_psn`、`min_rnr_nak` 与 `primary_address_path`（含 RoCE MAC 与 `udp_sport`）；`RTR2RTS` 写 `next_send_psn`、`retry_count`、`rnr_retry`、`ack_timeout`；\n'
        '3. **运行监控（[[mlx5_ifc_query_qp_out_bits]]）**：C23 `doca_gpu_verbs_query_last_error()` 直接读 `state` 检查是否变为 `ERR` 态，同时固件还暴露实时 `hw_sq_wqebb_counter` / `last_acked_psn` 等珍贵诊断计数！\n\n'
        '下面按功能精心划分为 **7 个可折叠分组**，方便逐层对照阅读。'
    ),
    life='内嵌于 `create_qp_in`、全部 5 个改态命令 `*_qp_in` 以及 `query_qp_out`，直接映射到芯片内部 QPC 上下文表。',
    sections={
        'state': '① 状态机、传输类型、保序与保护域 PD',
        'mtu': '② MTU、队列深度（SQ/RQ）、门铃页 UAR、用户索引与对端 QPN',
        'primary_address_path': '③ 主/备路由地址路径（ADS：GID/LID/MAC/DSCP/UDP 源端口）',
        'log_ack_req_freq': '④ 发送侧可靠性：重传次数、发送 PSN、发送 CQ 与 ACK 进度',
        'log_rra_max': '⑤ 接收侧远端权限（RRE/RWE/RAE/Atomic）、Core-Direct 与接收 CQ',
        'dbr_addr': '⑥ 门铃记录地址（DBR）、SRQ/XRQ 绑定与软硬件实时 WQE 计数器',
        'cgs': '⑦ 拥塞控制、DC 密钥与 DBR 显存 UMEM 绑定（GDAKI 核心）',
    },
    m={
        # ① 状态、类型与 PD
        'state': '4 位当前硬件 QP 状态（`0`=RST、`1`=INIT、`2`=RTR、`3`=RTS、`4`=SQD、`5`=SQERR、`6`=ERR；`query_qp` 据此判断连接是否报错！）。',
        'lag_tx_port_affinity': '4 位 LAG 发送亲和端口编号（双口聚合下指定本 QP 优先走哪一口发包）。',
        'st': '8 位服务类型（Service Type，`0`=`MLX5_QPC_ST_RC` 可靠连接，见 `匿名枚举@mlx5_ifc.h:3368`）。',
        'isolate_vl_tc': '1 位开关：为本 QP 开启严格 VL/TC 缓冲隔离。',
        'pm_state': '2 位路径迁移状态（`3`=`MLX5_QPC_PM_STATE_MIGRATED` 稳态使用主路径）。',
        'req_e2e_credit_mode': '2 位端到端流控信用模式（RC 接收队列信用通告机制）。',
        'offload_type': '4 位卸载类型（如标准 RDMA vs Tag Matching/NVMe-oF）。',
        'end_padding_mode': '2 位尾部 Cacheline 填充模式。',
        'wq_signature': '1 位开关：开启本 QP 的 WQE 硬件签名校验。',
        'block_lb_mc': '1 位开关：禁止本 QP 发出的组播包环回给自己。',
        'atomic_like_write_en': '1 位开关：允许小载荷 RDMA Write 享受与原子操作类似的强保序语义。',
        'latency_sensitive': '1 位提示：告知芯片调度器本 QP 属于延迟敏感型流量（优先调度）。',
        'drain_sigerr': '1 位开关：发生签名校验错误时继续排空后续 WQE。',
        'pd': '24 位所属硬件保护域号（PDN，由 C23 [[doca_verbs_qp.create_qp_obj]] 经 [[mlx5dv_pd.pdn]] 提取写入）。',
        # ② MTU、队列尺寸、UAR 与对端 QPN
        'mtu': '3 位路径 MTU 编码（`1`=256B、`2`=512B、`3`=1024B、`4`=2048B、`5`=4096B，对应 [[doca_verbs_qp_attr.path_mtu]]）。',
        'log_msg_max': '5 位指数：本 QP 单条消息允许的最大字节数对数（默认通常填 `30` 即 1GB）。',
        'log_rq_size': '4 位指数：接收队列（RQ）WQE 总槽位数的对数（`2 的 N 次方`）。',
        'log_rq_stride': '3 位编码：单条接收 WQE 步长编码（`log2(rcv_wqe_size) - 4`，最小 16B）。',
        'no_sq': '1 位标志：置 `1` 表示创建无发送队列（仅收包）QP；正常有 SQ 时填 `0`。',
        'log_sq_size': '4 位指数：发送队列（SQ）按 64B WQEBB 计数的总深度对数（对应 [[doca_verbs_qp.m_sq_size_wqebb]]）。',
        'ts_format': '2 位硬件时间戳格式（见 `匿名枚举@mlx5_ifc.h:3434`）。',
        'data_in_order': '1 位开关：启用本 QP 的严格数据按序落盘保障。',
        'rlky': '1 位开关：允许本 QP 使用受限本地密钥（Reserved LKey）。',
        'ulp_stateless_offload_mode': '4 位上层协议无状态卸载模式（如 IPoIB 校验和/TSO）。',
        'counter_set_id': '8 位编号：绑定到本 QP 的硬件队列统计计数器集 ID。',
        'uar_page': '24 位门铃页号：绑定给本 QP 敲门铃的硬件 UAR 页编号（来自 [[doca_verbs_uar.get_uar_id]] / [[mlx5dv_devx_uar.page_id]]！）。',
        'user_index': '24 位用户自定义索引（对应 [[doca_verbs_qp_init_attr.user_index]]，随收包 CQE 回传）。',
        'log_page_size': '5 位指数：传统 `pas` 页表模式下物理页大小编码（当 `wq_umem_valid=1` 使用 UMEM 时按 PRM 规范填 `0` 由固件从 UMEM 自动推导）。',
        'remote_qpn': '24 位远端对等 QP 编号（`INIT2RTR` 时由 [[doca_verbs_qp_attr.dest_qp_num]] 写入！）。',
        # ③ 主/备路由路径
        'primary_address_path': '主路由地址描述符（[[mlx5_ifc_ads_bits]]）：包含端口、P_Key、LID/GID、RoCE MAC、UDP 源端口、DSCP 与 ACK 超时。',
        'secondary_address_path': '备用路由地址描述符（[[mlx5_ifc_ads_bits]]）：仅启用 InfiniBand 自动路径迁移（APM）时配置备用路径。',
        # ④ 发送侧可靠性与 PSN
        'log_ack_req_freq': '4 位指数：发送端每隔 `2 的 N 次方` 个数据包在 BTH 里置位一次 ACK 请求位（控制确认频率）。',
        'log_sra_max': '3 位指数：本 QP 作为发起方允许同时在途的最大 RDMA Read/Atomic 请求数对数（`2 的 N 次方`，对应 C21 `max_rd_atomic`）。',
        'retry_count': '3 位最大传输错误重传次数（0~7，`RTR2RTS` 时由 [[doca_verbs_qp_attr.retry_cnt]] 写入）。',
        'rnr_retry': '3 位最大 RNR（接收方未就绪）重传次数（0~7，`7` 为无限重试，由 [[doca_verbs_qp_attr.rnr_retry]] 写入）。',
        'fre': '1 位标志（Fast Registration Enable）：允许在发送队列提交快速内存注册/UMR WQE。',
        'cur_rnr_retry': '3 位只读计数：硬件当前剩余的 RNR 重试次数（`query_qp` 诊断用）。',
        'cur_retry_count': '3 位只读计数：硬件当前剩余的普通错误重试次数。',
        'next_send_psn': '24 位发送队列下一个数据包序号（`RTR2RTS` 时写入初始 `sq_psn`，运行中随发包递增）。',
        'cqn_snd': '24 位发送完成队列编号（来自 [[doca_verbs_cq.get_cqn]]，发送 WQE 完成后向此 CQ 写 CQE！）。',
        'deth_sqpn': '24 位 UD 报头自定义源 QPN 覆盖值。',
        'last_acked_psn': '24 位只读序号：硬件已收到对端确认（ACK）的最新发送包序号（排查网络卡死/丢包利器！）。',
        'ssn': '24 位发送消息序列号（Send Sequence Number，硬件内部追踪已发消息进度）。',
        # ⑤ 接收侧远端权限与 Core-Direct
        'log_rra_max': '3 位指数：本 QP 作为响应方支持的最大在途 RDMA Read/Atomic 深度对数（对应 C21 `max_dest_rd_atomic`）。',
        'atomic_mode': '4 位远程原子粒度模式（由 [[doca_verbs_qp_attr.allow_remote_atomic]] 写入，控制 64 位/字节序原子支持）。',
        'rre': '1 位开关（Remote Read Enable）：允许对端向本 QP 发起单边 RDMA Read。',
        'rwe': '1 位开关（Remote Write Enable）：允许对端向本 QP 发起单边 RDMA Write（GDAKI 显存直写必开！）。',
        'rae': '1 位开关（Remote Atomic Enable）：允许对端向本 QP 发起远程原子 FAA/CAS（GDAKI 跨机信号必开！）。',
        'page_offset': '6 位页内起始偏移（传统 `pas` 模式使用，UMEM 模式填 `0`）。',
        'cd_slave_receive': '1 位开关：本 QP 作为 Core-Direct 从属接收队列。',
        'cd_slave_send': '1 位开关：本 QP 作为 Core-Direct 从属发送队列。',
        'cd_master': '1 位开关：本 QP 作为 Core-Direct 主控队列（对应 [[doca_verbs_qp_init_attr.core_direct_master]]）。',
        'min_rnr_nak': '5 位最小 RNR NAK 退避计时器编码（由 [[doca_verbs_qp_attr.min_rnr_timer]] 写入）。',
        'next_rcv_psn': '24 位接收队列期望的下一个数据包序号（`INIT2RTR` 时写入初始 `rq_psn`）。',
        'xrcd': '24 位 XRC 域编号（仅 XRC QP 使用）。',
        'cqn_rcv': '24 位接收完成队列编号（来自 [[doca_verbs_cq.get_cqn]]）。',
        # ⑥ DBR、SRQ 与实时 WQE 计数器
        'dbr_addr': '64 位门铃记录地址：当 `dbr_umem_valid=1` 时为 DBR 在 `dbr_umem_id` 中的相对字节偏移（C23 [[doca_verbs_qp_init_attr.external_umem_dbr_offset]]）；否则为物理 DMA 地址！',
        'q_key': '32 位队列访问密钥（仅 UD QP 收发校验使用）。',
        'rq_type': '3 位接收队列形态：`0`=普通 RQ、`1`=绑定 SRQ/RMP/XRQ、`3`=无接收队列 `ZERO_SIZE_RQ`（GDAKI 纯单边发包模式常用！）。',
        'srqn_rmpn_xrqn': '24 位共享接收队列编号（当 `rq_type=1` 时填入 [[doca_verbs_srq.get_srqn]]）。',
        'rmsn': '24 位响应端最新完成消息序号（Responder Message Sequence Number）。',
        'hw_sq_wqebb_counter': '16 位硬件只读计数：网卡硬件当前已经执行完毕的 SQ WQEBB 计数（与软件计数对比可一眼看出卡死在哪条 WQE）。',
        'sw_sq_wqebb_counter': '16 位软件/门铃计数：软件通过门铃提交给硬件的最新 SQ WQEBB 生产者计数。',
        'hw_rq_counter': '32 位硬件只读计数：网卡硬件已消耗的 RQ 接收 WQE 数量。',
        'sw_rq_counter': '32 位软件门铃计数：软件已投递到 RQ 的接收 WQE 数量。',
        # ⑦ 拥塞、DC 与 DBR UMEM
        'cgs': '1 位开关：启用拥塞控制全局设置。',
        'cs_req': '8 位请求端拥塞控制与校验和选项（C23 源码默认清零禁用）。',
        'cs_res': '8 位响应端拥塞控制与校验和选项。',
        'dc_access_key': '64 位动态连接（DC）访问密钥。',
        'dbr_umem_valid': '1 位关键开关：置 `1` 告诉固件“本 QP 的 8 字节门铃记录（DBR）存放在 `dbr_umem_id` 指定的 UMEM（即 GPU 显存）中”！（C23 [[doca_verbs_qp.create_qp_obj]] 必置 `1`）。',
        'dbr_umem_id': '32 位 UMEM ID：存放 DBR 门铃记录的 [[doca_verbs_umem]] 硬件 ID！',
    },
)

N[1393] = dict(
    expect='mlx5_ifc_qpc_ext_bits',
    zh='QP 扩展硬件上下文（QPC Extension）',
    brief='附着在 `INIT2INIT` / `RTS2RTS` 尾部（当 `qpc_ext=1` 时生效）的新世代 QP 扩展字段：支持开启片上 DMA MMO 搬运能力、配置 DCI 流通道号以及绑定请求/响应双方向的 QoS 队列组！',
    what='因基础 [[mlx5_ifc_qpc_bits]] 空间有限，较新固件通过本扩展结构配合 `opt_param_mask_95_32`（见 [[mlx5_qpc_opt_mask_32]]）传递新增 QP 属性。',
    life='内嵌于 [[mlx5_ifc_init2init_qp_in_bits]] 与 [[mlx5_ifc_rts2rts_qp_in_bits]]。',
    m={
        'mmo': '1 位开关：启用本 QP 的片上 DMA MMO（Memory-to-Memory Operations）硬件拷贝/压缩/加密卸载。',
        'dci_stream_channel_id': '16 位编号：动态连接发起队列（DCI）的多流通道 ID（对应 C23 [[doca_gpunetio_ib_mlx5_wqe_ctrl_seg.dci_stream_channel_id]]）。',
        'qos_queue_group_id_requester': '32 位 QoS 队列组 ID：绑定本 QP 请求端（发包方向）的硬件 QoS 限速/权重调度节点。',
        'qos_queue_group_id_responder': '32 位 QoS 队列组 ID：绑定本 QP 响应端（回包方向）的硬件 QoS 调度节点。',
    },
)

N[1394] = dict(
    expect='mlx5_ifc_create_tir_out_bits',
    zh='创建接收传输接口命令输出包（`CREATE_TIR_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_TIR`（`0x900`）的响应包：返回新分配的 24 位传输接口接收编号 `tirn` 以及拆成三段的 64 位硬件 ICM 地址（供 SW Steering 流表直接把入站包导向此 TIR）。',
    what='结构布局与 [[mlx5_ifc_create_flow_table_out_bits]] 完全对称。',
    life='`CREATE_TIR` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'icm_address_63_40': '24 位片段：新 TIR 硬件 ICM 地址第 63~40 位。',
        'syndrome': '32 位固件错误诊断码。',
        'icm_address_39_32': '8 位片段：新 TIR 硬件 ICM 地址第 39~32 位。',
        'tirn': '24 位编号：固件分配的接收传输接口唯一编号（TIRN）。',
        'icm_address_31_0': '32 位片段：新 TIR 硬件 ICM 地址第 31~0 位。',
    },
)

N[1395] = dict(
    expect='mlx5_ifc_destroy_tir_in_bits',
    zh='销毁接收传输接口命令输入包（`DESTROY_TIR_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_TIR`（`0x902`）的输入包，按 24 位 `tirn` 回收 TIR 对象。',
    what='销毁前须先撤销指向该 TIR 的流表规则。',
    life='`DESTROY_TIR` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_TIR`（`0x902`）。',
        'uid': '16 位用户隔离域 ID。',
        'tirn': '24 位要销毁的 TIR 编号。',
    },
)

N[1396] = dict(
    expect='mlx5_ifc_create_qp_out_bits',
    zh='创建 QP 命令输出信箱（`CREATE_QP_OUT`）',
    brief='`MLX5_CMD_OP_CREATE_QP`（`0x500`）的返回信箱：C23 [[doca_verbs_qp.create_qp_obj]] 建队成功后直接执行 `m_qp_num = DEVX_GET(create_qp_out, create_out, qpn)` 读回硬件分配的 24 位队列对号 `qpn`！',
    what='读回的 `qpn` 会经 NCCL Bootstrap / 带外控制面发给对端 rank，作为对端 `INIT2RTR` 的 `dest_qp_num`。',
    life='`CREATE_QP` 固件命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'qpn': '24 位编号：ConnectX 固件分配的全局唯一硬件 QP 编号（QPN）。',
    },
)

N[1397] = dict(
    expect='mlx5_ifc_create_qp_in_bits',
    zh='创建 QP 命令输入信箱（CREATE_QP_IN —— 绑定 GPU 显存 WQ UMEM）',
    key=True,
    brief='C23 [[doca_verbs_qp.create_qp_obj]] 下发给 ConnectX 固件的核心建队命令包！除内嵌完整的 [[mlx5_ifc_qpc_bits]] 外，最关键的是尾部的 `wq_umem_valid=1` 与 `wq_umem_id`——正是靠这两个字段，才把发送队列 WQE 环形缓冲区直接安放进了 GPU 显存！',
    what=(
        '传统内核驱动创建主机内存 QP 时会把物理页地址列表填进末尾变长数组 `pas[]`；而 DOCA GPUNetIO 在用户态先用 [[doca_verbs_umem]] 把 GPU 显存（via `dma-buf` 或 `nvidia-peermem`）注册成 `wq_umem_id`，再把 `wq_umem_valid` 置 `1` 填进本命令，固件就会直接跨 PCIe 从 GPU 显存里拉取 GPU 核函数写好的 64B WQE！'
    ),
    life='`CREATE_QP` 固件命令输入缓冲区标尺，由 [[doca_verbs_qp.create_qp_obj]] 构造提交。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_CREATE_QP`（`0x500`）。',
        'uid': '16 位用户隔离域 ID（用户态 DevX 由驱动自动填充）。',
        'op_mod': '16 位操作子模式（普通建队填 `0`）。',
        'opt_param_mask': '32 位可选参数掩码（指定 `qpc` 中哪些可选扩展字段在创建时一并生效）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，携带 PD、UAR、SQ/RQ 深度、CQ 编号、DBR UMEM 等全部静态 QP 配置。',
        'wq_umem_id': '32 位 UMEM ID：存放 RQ+SQ WQE 环形数组的 [[doca_verbs_umem]] 硬件 ID（GDAKI 中位于 GPU 显存！）。',
        'wq_umem_valid': '1 位关键开关：置 `1` 启用 `wq_umem_id` 用户内存队列（忽略尾部 `pas`）；置 `0` 则走旧式物理页列表 `pas`。',
        'pas': '变长 64 位物理地址数组（Physical Address List，`wq_umem_valid=0` 时由内核驱动附带主机页地址）。',
    },
)

N[1398] = dict(
    expect='mlx5_ifc_destroy_qp_in_bits',
    zh='销毁 QP 命令输入包（`DESTROY_QP_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_DESTROY_QP`（`0x501`）的输入包，按 24 位 `qpn` 销毁硬件 QP 上下文（释放前应先 `qp2rst` 复位）。',
    what='用户态通过 `mlx5dv_devx_obj_destroy(m_qp_obj)` 间接触发本固件命令。',
    life='`DESTROY_QP` 固件命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_DESTROY_QP`（`0x501`）。',
        'uid': '16 位用户隔离域 ID。',
        'qpn': '24 位要销毁的硬件 QP 编号。',
    },
)

N[1399] = dict(
    expect='mlx5_qpc_opt_mask_32',
    zh='QP 扩展可选参数掩码高段枚举（`opt_param_mask_95_32`）',
    brief='填入 [[mlx5_ifc_init2init_qp_in_bits]] / [[mlx5_ifc_rts2rts_qp_in_bits]] 的 64 位扩展掩码 `opt_param_mask_95_32` 的标志位，用于勾选修改 [[mlx5_ifc_qpc_ext_bits]] 中的 DCI 流通道、QoS 队列组或热改 RoCEv2 UDP 源端口！',
    what='基础 32 位 `opt_param_mask` 用满后，ConnectX 固件用高段 `95_32` 掩码来开启新世代扩展修改项（例如 `RTS2RTS` 动态切换 `udp_sport` 绕开以太网 ECMP 拥塞链！）。',
    life='填入 `opt_param_mask_95_32` 字段。',
    m={
        'MLX5_QPC_OPT_MASK_32_DCI_STREAM_CHANNEL_ID': '第 0 位（`1 左移 0`）：生效 [[mlx5_ifc_qpc_ext_bits.dci_stream_channel_id]]。',
        'MLX5_QPC_OPT_MASK_32_QOS_QUEUE_GROUP_ID': '第 1 位（`1 左移 1`）：生效 [[mlx5_ifc_qpc_ext_bits]] 的请求/响应 QoS 队列组 ID。',
        'MLX5_QPC_OPT_MASK_32_UDP_SPORT': '第 2 位（`1 左移 2`）：允许在 `RTS2RTS` 运行态动态更新 RoCEv2 的 `primary_address_path.udp_sport`！',
    },
)

N[1400] = dict(
    expect='mlx5_qpc_opt_mask',
    zh='QP 基础可选参数掩码扩展枚举（`opt_param_mask`）',
    brief='补充 C23 `doca_verbs_qp.cpp` 中 7 项常用 `opt_param_mask` 之外的 3 个高级改态掩码位：开启 `drain_sigerr`、热改 LAG 发送亲和端口、以及在 `INIT2INIT` 开启片上 DMA MMO！',
    what='按位或写入 `*_qp_in_bits.opt_param_mask`。',
    life='填入 `opt_param_mask` 字段。',
    m={
        'MLX5_QPC_OPT_MASK_INIT2INIT_DRAIN_SIGERR': '第 11 位（`1 左移 11`）：在 `INIT2INIT` 时生效 `qpc.drain_sigerr` 开关。',
        'MLX5_QPC_OPT_MASK_RTS2RTS_LAG_TX_PORT_AFFINITY': '第 15 位（`1 左移 15`）：在 `RTS2RTS` 时热更新 `qpc.lag_tx_port_affinity` 聚合发包口。',
        'MLX5_QPC_OPT_MASK_INIT2INIT_MMO': '第 25 位（`1 左移 25`）：在 `INIT2INIT` 时生效 [[mlx5_ifc_qpc_ext_bits.mmo]] 片上 DMA 引擎开关。',
    },
)

N[1401] = dict(
    expect='mlx5_ifc_init2init_qp_out_bits',
    zh='QP 改态应答包：`INIT -> INIT`（`INIT2INIT_QP_OUT`）',
    brief='`MLX5_CMD_OP_INIT2INIT_QP`（`0x50e`）的固件应答信箱，仅返回状态码与诊断码。',
    what='C23 [[doca_verbs_qp.init2init]] 接收本结构校验改态是否成功。',
    life='`INIT2INIT_QP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1402] = dict(
    expect='mlx5_ifc_init2init_qp_in_bits',
    zh='QP 改态输入包：`INIT -> INIT`（`INIT2INIT_QP_IN`）',
    brief='C23 [[doca_verbs_qp.init2init]] 发送给固件的 `INIT -> INIT` 原地修改命令包：除携带基础 [[mlx5_ifc_qpc_bits]] 外，还支持置位 `qpc_ext=1` 附带 [[mlx5_ifc_qpc_ext_bits]]（如开启 MMO 或绑定 QoS 队列组）！',
    what='允许在建连前（仍处 `INIT` 态）原地更新端口、P_Key、远端权限或扩展属性。',
    life='`INIT2INIT_QP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_INIT2INIT_QP`（`0x50e`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpc_ext': '1 位开关：置 `1` 表示尾部附带的 `opt_param_mask_95_32` 与 `qpc_data_ext` 有效。',
        'qpn': '24 位目标硬件 QP 编号。',
        'opt_param_mask': '32 位基础可选参数掩码（勾选本次修改的 `qpc` 字段）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，填入要更新的基础 QP 上下文参数。',
        'opt_param_mask_95_32': '64 位扩展可选参数掩码（参见 [[mlx5_qpc_opt_mask_32]]）。',
        'qpc_data_ext': '内嵌 [[mlx5_ifc_qpc_ext_bits]]，承载 MMO/DCI/QoS 扩展参数。',
    },
)

N[1403] = dict(
    expect='mlx5_ifc_init2rtr_qp_out_bits',
    zh='QP 改态应答包：`INIT -> RTR`（`INIT2RTR_QP_OUT`）',
    brief='`MLX5_CMD_OP_INIT2RTR_QP`（`0x503`）的固件应答信箱，返回成功即表示 QP 已进入就绪接收态（RTR），可以开始接收对端发来的 RDMA 报文！',
    what='C23 [[doca_verbs_qp.init2rtr]] 接收本结构校验转换结果。',
    life='`INIT2RTR_QP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1404] = dict(
    expect='mlx5_ifc_init2rtr_qp_in_bits',
    zh='★ QP 改态输入包：`INIT -> RTR`（`INIT2RTR_QP_IN` —— 绑定对端 QPN 与路由）',
    brief='C23 [[doca_verbs_qp.init2rtr]] 推进建连握手最关键的一步！把交换来的对端 `remote_qpn`、协商 `mtu`、起始接收序号 `next_rcv_psn`、最小 RNR 退避以及包含 RoCE 对端 MAC 和随机 `udp_sport` 的 `primary_address_path` 写入固件，使 QP 跃迁至 `RTR`！',
    what='对应 C21 标准 `ibv_modify_qp(IBV_QPS_RTR)` 的底层固件二进制命令。',
    life='`INIT2RTR_QP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_INIT2RTR_QP`（`0x503`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpn': '24 位目标硬件 QP 编号。',
        'opt_param_mask': '32 位可选参数掩码（指示本次附带更新的权限/RNR/DSCP 等可选位）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，填入对端 QPN、MTU、`next_rcv_psn` 与完整 `primary_address_path`（[[mlx5_ifc_ads_bits]]）。',
    },
)

N[1405] = dict(
    expect='mlx5_ifc_rtr2rts_qp_out_bits',
    zh='QP 改态应答包：`RTR -> RTS`（`RTR2RTS_QP_OUT`）',
    brief='`MLX5_CMD_OP_RTR2RTS_QP`（`0x504`）的固件应答信箱，返回成功即宣告 RC QP 正式进入可发可收的 `RTS` 运行态，GPU 核函数可以随时敲门铃发包了！',
    what='C23 [[doca_verbs_qp.rtr2rts]] 接收本结构校验转换结果。',
    life='`RTR2RTS_QP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1406] = dict(
    expect='mlx5_ifc_rtr2rts_qp_in_bits',
    zh='★ QP 改态输入包：`RTR -> RTS`（`RTR2RTS_QP_IN` —— 启动发包与重传参数）',
    brief='C23 [[doca_verbs_qp.rtr2rts]] 完成三步握手的最后临门一脚！将起始发送序号 `next_send_psn`、本地 `ack_timeout`、错误重传次数 `retry_count`、RNR 重试 `rnr_retry` 与在途 Read/Atomic 深度 `log_sra_max` 提交固件，把 QP 推入 `RTS`！',
    what='对应 C21 标准 `ibv_modify_qp(IBV_QPS_RTS)` 的底层固件二进制命令。',
    life='`RTR2RTS_QP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_RTR2RTS_QP`（`0x504`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpn': '24 位目标硬件 QP 编号。',
        'opt_param_mask': '32 位可选参数掩码（如同步刷新 `min_rnr_nak` / 权限位）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，填入 `next_send_psn`、`ack_timeout`、`retry_count`、`rnr_retry` 等发送可靠性参数。',
    },
)

N[1407] = dict(
    expect='mlx5_ifc_rst2init_qp_out_bits',
    zh='QP 改态应答包：`RST -> INIT`（`RST2INIT_QP_OUT`）',
    brief='`MLX5_CMD_OP_RST2INIT_QP`（`0x502`）的固件应答信箱，返回成功表示 QP 已完成端口绑定并进入 `INIT` 态（此后可预先向 RQ 投递接收 WQE）。',
    what='C23 [[doca_verbs_qp.rst2init]] 接收本结构校验转换结果。',
    life='`RST2INIT_QP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1408] = dict(
    expect='mlx5_ifc_rst2init_qp_in_bits',
    zh='★ QP 改态输入包：`RST -> INIT`（`RST2INIT_QP_IN` —— 绑定端口、P_Key 与访问权限）',
    brief='C23 [[doca_verbs_qp.rst2init]] 启动 QP 状态机的第一步！将本端物理端口号 `vhca_port_num`、`pkey_index` 以及远端访问开关 `rre`/`rwe`/`rae`/`atomic_mode` 写入固件，把刚建好的 `RST` 态 QP 推进到 `INIT`！',
    what='对应 C21 标准 `ibv_modify_qp(IBV_QPS_INIT)` 的底层固件二进制命令。',
    life='`RST2INIT_QP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_RST2INIT_QP`（`0x502`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpn': '24 位目标硬件 QP 编号。',
        'opt_param_mask': '32 位可选参数掩码（通常填 `0` 或勾选额外权限位）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，填入物理端口、`pkey_index` 及 `rre`/`rwe`/`rae`/`atomic_mode`。',
    },
)

N[1409] = dict(
    expect='mlx5_ifc_rts2rts_qp_out_bits',
    zh='QP 改态应答包：`RTS -> RTS`（`RTS2RTS_QP_OUT`）',
    brief='`MLX5_CMD_OP_RTS2RTS_QP`（`0x505`）的固件应答信箱，确认运行期原地热更新完成。',
    what='C23 [[doca_verbs_qp.rts2rts]] 接收本结构校验结果。',
    life='`RTS2RTS_QP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1410] = dict(
    expect='mlx5_ifc_rts2rts_qp_in_bits',
    zh='QP 改态输入包：`RTS -> RTS`（`RTS2RTS_QP_IN` —— 运行期热调 DSCP / UDP 端口 / 权限）',
    brief='C23 [[doca_verbs_qp.rts2rts]] 使用的运行态原地调整命令包：不断开连接即可热改 RoCEv2 DSCP、UDP 源端口（切 ECMP 路径）、LAG 亲和端口或 QoS 队列组，支持通过 `qpc_ext=1` 附带 [[mlx5_ifc_qpc_ext_bits]]！',
    what='需网卡能力 [[mlx5_ifc_cmd_hca_cap_bits.rts2rts_qp_dscp]] / `rts2rts_qp_udp_sport` 对应位开启方可生效。',
    life='`RTS2RTS_QP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_RTS2RTS_QP`（`0x505`）。',
        'uid': '16 位用户隔离域 ID。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpc_ext': '1 位开关：置 `1` 启用尾部 `opt_param_mask_95_32` 与 `qpc_data_ext`。',
        'qpn': '24 位目标硬件 QP 编号。',
        'opt_param_mask': '32 位基础可选参数掩码（如勾选 `PRIV_DOCA_MLX5_QP_OPT_DSCP`）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，填入要热改的基础参数（如新 `dscp` 或 `udp_sport`）。',
        'opt_param_mask_95_32': '64 位扩展可选参数掩码（参见 [[mlx5_qpc_opt_mask_32]]）。',
        'qpc_data_ext': '内嵌 [[mlx5_ifc_qpc_ext_bits]]，承载 QoS 队列组等扩展热更新参数。',
    },
)

N[1411] = dict(
    expect='mlx5_ifc_qp_2rst_in_bits',
    zh='QP 强制复位输入包：`ANY -> RST`（`QP_2RST_IN`）',
    brief='C23 [[doca_verbs_qp.qp2rst]] 下发的 16 字节精简指令：把处于任意状态的 QP 立即复位回 `RST` 初始态，清空所有在途状态与硬件缓存！',
    what='对应 C21 `ibv_modify_qp(IBV_QPS_RESET)`，常在销毁或重建连接前调用。',
    life='`QP_2RST` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QP_2RST`（`0x50a`）。',
        'uid': '16 位用户隔离域 ID。',
        'vhca_tunnel_id': '16 位跨 VHCA 隧道标识（常规填 `0`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpn': '24 位要复位的硬件 QP 编号。',
    },
)

N[1412] = dict(
    expect='mlx5_ifc_qp_2rst_out_bits',
    zh='QP 强制复位应答包：`ANY -> RST`（`QP_2RST_OUT`）',
    brief='`MLX5_CMD_OP_QP_2RST`（`0x50a`）的固件应答信箱，确认 QP 已安全复位。',
    what='与 [[mlx5_ifc_qp_2rst_in_bits]] 成对使用。',
    life='`QP_2RST` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1413] = dict(
    expect='mlx5_ifc_qp_2err_in_bits',
    zh='QP 强制转错输入包：`ANY -> ERR`（`QP_2ERR_IN`）',
    brief='C23 [[doca_verbs_qp.qp2err]] 下发的 16 字节精简指令：强制把 QP 切入 `ERR` 错误态，迫使网卡将所有尚未完成的 SQ/RQ WQE 逐一以 `WR_FLUSH_ERR` 错误 CQE 排空，便于安全收尾退出！',
    what='对应 C21 `ibv_modify_qp(IBV_QPS_ERR)`，在优雅停止通信并回收队列缓冲前非常常用。',
    life='`QP_2ERR` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QP_2ERR`（`0x507`）。',
        'uid': '16 位用户隔离域 ID。',
        'vhca_tunnel_id': '16 位跨 VHCA 隧道标识（常规填 `0`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpn': '24 位要强制切入 `ERR` 态的硬件 QP 编号。',
    },
)

N[1414] = dict(
    expect='mlx5_ifc_qp_2err_out_bits',
    zh='QP 强制转错应答包：`ANY -> ERR`（`QP_2ERR_OUT`）',
    brief='`MLX5_CMD_OP_QP_2ERR`（`0x507`）的固件应答信箱，确认 QP 已切入 `ERR` 态。',
    what='与 [[mlx5_ifc_qp_2err_in_bits]] 成对使用。',
    life='`QP_2ERR` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
    },
)

N[1415] = dict(
    expect='mlx5_ifc_qpc_extension_and_pas_list_in_bits',
    zh='QP 扩展数据与物理页地址联合尾部块',
    brief='用于在创建带扩展上下文（QPC Extension）的非 UMEM QP 时，把 192 字节扩展数据块（`48 * 32 位`）与变长 64 位物理页地址列表 `pas[]` 顺序拼接在同一尾部区域。',
    what='给 `CREATE_QP` 携带扩展属性时计算尾部布局偏移的辅助位域标尺。',
    life='扩展 `CREATE_QP` 尾部数据布局模板。',
    m={
        'qpc_data_extension': '48 个 32 位双字（192 字节）：承载 [[mlx5_ifc_qpc_ext_bits]] 等扩展 QP 配置数据。',
        'pas': '变长 64 位物理页地址列表（Physical Address List）。',
    },
)

N[1416] = dict(
    expect='mlx5_ifc_query_qp_out_bits',
    zh='★ 查询 QP 状态命令输出信箱（`QUERY_QP_OUT` —— 故障巡检核心）',
    brief='`MLX5_CMD_OP_QUERY_QP`（`0x50b`）的返回信箱：把网卡芯片里实时的 [[mlx5_ifc_qpc_bits]] 完整回传给主机！C23 [[doca_verbs_qp.query_qp]] 与 `doca_gpu_verbs_query_last_error()`（配合 [[env:NCCL_GIN_ERROR_QUERY_SEC]]）正是读这里的 `qpc.state` 来第一时间发现断链/超时的 QP！',
    what='除当前 `state` 外，还可一次性读回 `remote_qpn`、`mtu`、`next_send_psn`、`next_rcv_psn`、`primary_address_path` 以及实时的软硬件 WQE 计数，用于构建完整的 [[doca_verbs_qp_attr]] 快照。',
    life='`QUERY_QP` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码（`0` 为成功）。',
        'syndrome': '32 位固件错误诊断码。',
        'opt_param_mask': '32 位可选参数有效掩码（标明固件回填的 `qpc` 中哪些可选字段有效）。',
        'qpc': '内嵌 [[mlx5_ifc_qpc_bits]]，承载固件实时读出的完整硬件 QP 上下文！',
        'pas': '变长 64 位物理页地址列表（通常不请求返回）。',
    },
)

N[1417] = dict(
    expect='mlx5_ifc_query_qp_in_bits',
    zh='查询 QP 状态命令输入信箱（`QUERY_QP_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_QP`（`0x50b`）的 16 字节输入包，只需填入 24 位 `qpn` 即可向芯片索取实时 [[mlx5_ifc_query_qp_out_bits]]！',
    what='由 C23 [[doca_verbs_qp.query_qp]] 构造并经 `mlx5dv_devx_obj_query()` 下发。',
    life='`QUERY_QP` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_QP`（`0x50b`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'qpn': '24 位要查询的硬件 QP 编号。',
    },
)

# =====================================================================
# 第五部分：DCT 查询与 TIS 发送传输接口上下文/查询（tid 1418~1422）
# =====================================================================

N[1418] = dict(
    expect='mlx5_ifc_query_dct_out_bits',
    zh='查询动态连接目标端命令输出包（`QUERY_DCT_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_DCT`（`0x713`）的响应包，返回状态码与内嵌的 [[mlx5_ifc_dctc_bits]]（读取 `data_in_order` 保序状态）。',
    what='与 [[mlx5_ifc_query_dct_in_bits]] 成对使用。',
    life='`QUERY_DCT` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'dctc': '内嵌 [[mlx5_ifc_dctc_bits]]，承载固件读回的 DCT 上下文。',
    },
)

N[1419] = dict(
    expect='mlx5_ifc_query_dct_in_bits',
    zh='查询动态连接目标端命令输入包（`QUERY_DCT_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_DCT`（`0x713`）的输入包，按 24 位 `dctn` 查询指定 DCT 对象的实时硬件上下文。',
    what='用于核查无状态动态连接目标端（DCT）的属性。',
    life='`QUERY_DCT` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_DCT`（`0x713`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'dctn': '24 位要查询的动态连接目标端编号（DCTN）。',
    },
)

N[1420] = dict(
    expect='mlx5_ifc_tisc_bits',
    zh='发送传输接口上下文（Transport Interface Send Context, TISC）',
    brief='描述以太网原生发送队列（SQ）与物理发送端口/LAG 通道之间的绑定桥梁（TIS）：记录传输域 `transport_domain`、保护域 `pd`、优先级 `prio`、LAG 发送亲和端口、TLS 硬件加密开关及可选底层承载队列 `underlay_qpn`！',
    what='在 ConnectX 原生以太网架构里，SQ 不直接绑定端口，而是把报文交给 TIS，由 TIS 决定优先级、是否启用硬件 kTLS 加密以及在双口 LAG 聚合下走哪个物理口发送。',
    life='内嵌于 [[mlx5_ifc_query_tis_out_bits]]（及下一批创建/修改 TIS 命令）。',
    m={
        'strict_lag_tx_port_affinity': '1 位开关：强制严格遵守 `lag_tx_port_affinity` 指定的物理口（即使该口宕机也不自动切口）。',
        'tls_en': '1 位开关：为该 TIS 开启硬件 TLS（kTLS）出站线速加密卸载。',
        'lag_tx_port_affinity': '4 位亲和端口号：在双口/多口 LAG 聚合下指定本 TIS 优先使用的物理发包口。',
        'prio': '4 位流量类别优先级（Traffic Class / Priority，0~7）。',
        'transport_domain': '24 位所属以太网传输域编号（Transport Domain）。',
        'underlay_qpn': '24 位底层承载 QP 编号（IPoIB 或 RDMA 承载场景下关联的底层 QPN）。',
        'pd': '24 位所属硬件保护域编号（PDN）。',
    },
)

N[1421] = dict(
    expect='mlx5_ifc_query_tis_out_bits',
    zh='查询发送传输接口命令输出包（`QUERY_TIS_OUT`）',
    brief='`MLX5_CMD_OP_QUERY_TIS`（`0x915`）的响应包，返回状态码与内嵌的 [[mlx5_ifc_tisc_bits]] 上下文。',
    what='与 [[mlx5_ifc_query_tis_in_bits]] 成对使用。',
    life='`QUERY_TIS` 命令输出缓冲区标尺。',
    m={
        'status': '8 位命令执行状态码。',
        'syndrome': '32 位固件错误诊断码。',
        'tis_context': '内嵌 [[mlx5_ifc_tisc_bits]]，承载固件读回的 TIS 发送接口配置。',
    },
)

N[1422] = dict(
    expect='mlx5_ifc_query_tis_in_bits',
    zh='查询发送传输接口命令输入包（`QUERY_TIS_IN`）',
    brief='向固件发送 `MLX5_CMD_OP_QUERY_TIS`（`0x915`）的输入包，按 24 位 `tisn` 查询指定 TIS 对象的配置（本批次收尾结构体，下一收官批次 `b23_mlx5ifc_4` 将从 `mlx5_ifc_lagc_bits` 直通文件末尾！）。',
    what='与 [[mlx5_ifc_query_tis_out_bits]] 成对使用。',
    life='`QUERY_TIS` 命令输入缓冲区标尺。',
    m={
        'opcode': '16 位命令操作码，固定填 `MLX5_CMD_OP_QUERY_TIS`（`0x915`）。',
        'op_mod': '16 位操作子模式（通常为 `0`）。',
        'tisn': '24 位要查询的发送传输接口编号（TISN）。',
    },
)
