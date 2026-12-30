# -*- coding: utf-8 -*-
"""b20_ibvcore_2：第 21 章（InfiniBand Verbs 核心 ABI 下半：src/include/ibvcore.h 第 520–1091 行，
共 42 个类型、304 个成员键，覆盖 QP 初始化与状态机属性、WR/SGE 数据面发收、SRQ/QP/CQ/AH 实体句柄、
硬件流控引导 Flow Steering、ibv_device/ibv_context 虚函数表及增强连接建立 ibv_ece）。
严格对照 NCCL 2.28.9 源码与 C12 net_ib 实际用法逐项核实编写。"""

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：QP 初始化、状态机（RESET→INIT→RTR→RTS→SQD→ERR）与完整属性（9 个类型）
# ==============================================================================

N[623] = dict(
    expect='ibv_qp_init_attr',
    zh='RDMA 队列对（QP）基础创建参数结构',
    key=True,
    brief='调用 `ibv_create_qp(pd, &init_attr)` 创建一条新 [[ibv_qp]] 时传入的“出生配置单”，负责把发送/接收完成队列（[[ibv_cq]]）、队列深度与 Inline 上限（[[ibv_qp_cap]]）、传输类型（[[ibv_qp_type]]）和完成信号策略（`sq_sig_all`）一次性绑定好！',
    what=(
        '在 C12 `ncclIbCreateQp()` 中，NCCL 为每条数据通道和远程 FIFO 创建 RC 队列对时都会填好本结构：\n'
        '- 将 `send_cq` 和 `recv_cq` 指向该网卡/通信域对应的完成队列 [[ibv_cq]]（Proxy 线程靠轮询它们推进传输）；\n'
        '- 将 `qp_type` 设为 `IBV_QPT_RC`（可靠连接）；\n'
        '- 将 `sq_sig_all` 设为 `0`（仅对显式打了 `IBV_SEND_SIGNALED` 的发包生成 CQE，减少 CQ 轮询压力，支持批量静默发送后再汇总确认！）。'
    ),
    life='在 `ncclIbCreateQp()` 栈上构造并传入 `ibv_create_qp()`；创建成功后驱动会把实际授予的容量回填进 `cap` 字段。',
    m={
        'qp_context': '用户自定义上下文指针（会存入新创建的 [[ibv_qp.qp_context]]，便于异步事件发生时反向找到所属的 C12 [[ncclIbQp]]）。',
        'send_cq': '指向接收该 QP 发送完成条目（[[ibv_wc]]）的发送完成队列 [[ibv_cq]]。',
        'recv_cq': '指向接收该 QP 接收完成条目的接收完成队列 [[ibv_cq]]（可与 `send_cq` 共用同一个 CQ）。',
        'srq': '可选的共享接收队列 [[ibv_srq]] 指针；若不使用 SRQ（NCCL 默认独享 RQ），填 `NULL`。',
        'cap': 'QP 发送/接收队列深度、最大 SGE 数与 Inline 内联字节上限配置（[[ibv_qp_cap]]）。',
        'qp_type': 'QP 传输服务类型（[[ibv_qp_type]]，NCCL 全部填 `IBV_QPT_RC`）。',
        'sq_sig_all': '发送队列全局完成通知开关：`1` 表示每条 `post_send` 无论标志如何都会在 CQ 生成一条 CQE；`0` 表示只有 `send_flags` 带 `IBV_SEND_SIGNALED` 的 WR 才生成 CQE（NCCL 用 `0` 以降低 CQ 压力）。',
        'xrc_domain': '历史向后兼容字段：指向旧版 XRC 域（`ibv_xrc_domain*`），现代接口已由 [[ibv_qp_init_attr_ex.xrcd]] 取代。',
    },
)

N[624] = dict(
    expect='ibv_qp_init_attr_mask',
    zh='扩展 QP 创建参数有效字段位掩码枚举',
    brief='填入 [[ibv_qp_init_attr_ex.comp_mask]] 的扩展掩码，向 `ibv_create_qp_ex()` 声明保护域 `pd` 或 XRC 域 `xrcd` 字段是否已填充。',
    what=(
        '因为 `ibv_create_qp_ex(context, &attr_ex)` 不再单独把 `pd` 当作形参，而是放进了结构体内部，所以必须通过 `comp_mask` 指明此次创建的是绑定 `PD` 的普通 QP 还是绑定 `XRCD` 的 XRC 接收目标 QP。'
    ),
    life='按位组合写入 [[ibv_qp_init_attr_ex.comp_mask]]。',
    m={
        'IBV_QP_INIT_ATTR_PD': 'bit 0（`0x01`）：表示 [[ibv_qp_init_attr_ex.pd]] 保护域指针有效（创建 RC/UC/UD/XRC_SEND QP 必填）。',
        'IBV_QP_INIT_ATTR_XRCD': 'bit 1（`0x02`）：表示 [[ibv_qp_init_attr_ex.xrcd]] XRC 域指针有效（创建 `IBV_QPT_XRC_RECV` 目标 QP 必填）。',
        'IBV_QP_INIT_ATTR_RESERVED': 'bit 2（`0x04`）：保留位边界，标记后续扩展起始位。',
    },
)

N[625] = dict(
    expect='ibv_qp_init_attr_ex',
    zh='扩展队列对（QP Ex）创建参数结构',
    brief='传给 [[verbs_context.create_qp_ex]] 的扩展版 QP 初始化参数包，前 7 个字段与 [[ibv_qp_init_attr]] 完全兼容，末尾追加 `comp_mask`、`pd` 与 `xrcd` 以支持 XRC 及未来扩展特性。',
    what=(
        '用于 `ibv_create_qp_ex()` 统一创建所有传统与扩展类型 QP。'
    ),
    life='调用 `ibv_create_qp_ex()` 时在栈上临时构造传入。',
    m={
        'qp_context': '用户自定义上下文指针。',
        'send_cq': '绑定的发送完成队列 [[ibv_cq]]。',
        'recv_cq': '绑定的接收完成队列 [[ibv_cq]]。',
        'srq': '可选共享接收队列 [[ibv_srq]]。',
        'cap': 'QP 队列深度与 Inline 能力配额（[[ibv_qp_cap]]）。',
        'qp_type': 'QP 传输服务类型（[[ibv_qp_type]]）。',
        'sq_sig_all': '发送队列全量完成信号开关（`1` 全上报，`0` 按 WR 的 `IBV_SEND_SIGNALED` 决定）。',
        'comp_mask': '扩展字段有效位掩码（组合 [[ibv_qp_init_attr_mask]]）。',
        'pd': '该 QP 所属的保护域 [[ibv_pd]]（`IBV_QP_INIT_ATTR_PD` 置位时有效）。',
        'xrcd': '该 QP 所属的 XRC 域 [[ibv_xrcd]]（`IBV_QP_INIT_ATTR_XRCD` 置位时有效）。',
    },
)

N[626] = dict(
    expect='ibv_qp_open_attr_mask',
    zh='打开共享 XRC QP 参数有效字段位掩码枚举',
    brief='填入 [[ibv_qp_open_attr.comp_mask]] 的位掩码，指示调用 `ibv_open_qp()` 跨进程附着到一条已存在 XRC 目标 QP 时哪些字段有效。',
    what=(
        '在 XRC 模式下，一个进程创建了 `IBV_QPT_XRC_RECV` QP 后，同节点其他共享该 `xrcd` 的进程可以用 `ibv_open_qp()` 按 `qp_num` 打开它的本地句柄；本掩码标明传入了哪些参数。'
    ),
    life='按位组合写入 [[ibv_qp_open_attr.comp_mask]]。',
    m={
        'IBV_QP_OPEN_ATTR_NUM': 'bit 0（`0x01`）：`qp_num` 字段有效。',
        'IBV_QP_OPEN_ATTR_XRCD': 'bit 1（`0x02`）：`xrcd` 字段有效。',
        'IBV_QP_OPEN_ATTR_CONTEXT': 'bit 2（`0x04`）：`qp_context` 字段有效。',
        'IBV_QP_OPEN_ATTR_TYPE': 'bit 3（`0x08`）：`qp_type` 字段有效。',
        'IBV_QP_OPEN_ATTR_RESERVED': 'bit 4（`0x10`）：保留位边界。',
    },
)

N[627] = dict(
    expect='ibv_qp_open_attr',
    zh='打开共享 XRC 目标 QP 的参数结构',
    brief='传给 [[verbs_context.open_qp]] 的属性包，通过目标 `qp_num` 与共享的 [[ibv_xrcd]] 句柄获取已有 XRC 接收 QP 的本地访问引用。',
    what=(
        '用于 XRC 多进程共享目标 QP 场景，NCCL 主链路采用 RC QP 不使用此接口。'
    ),
    life='调用 `ibv_open_qp()` 时在栈上临时构造。',
    m={
        'comp_mask': '有效字段位掩码（组合 [[ibv_qp_open_attr_mask]]）。',
        'qp_num': '要附着打开的既有 XRC 目标 QP 编号。',
        'xrcd': '该目标 QP 所属的共享 XRC 域 [[ibv_xrcd]]。',
        'qp_context': '为本进程句柄关联的用户自定义上下文指针。',
        'qp_type': '目标 QP 的类型（通常为 `IBV_QPT_XRC_RECV`）。',
    },
)

N[628] = dict(
    expect='ibv_qp_attr_mask',
    zh='修改 QP 状态与属性的选择位掩码枚举（21 项）',
    key=True,
    brief='调用 `ibv_modify_qp(qp, &attr, attr_mask)` 时传入的“菜单勾选项”——QP 每推进一个状态机台阶（`RESET→INIT`、`INIT→RTR`、`RTR→RTS`），规范都严格规定了必须勾选哪几项掩码！',
    what=(
        '对初学者来说，背住 **C12 `net_ib` 建连三步曲** 就彻底掌握了这张 21 项掩码表：\n'
        '1. **`RESET → INIT`（`ncclIbCreateQp`）**：勾选 `STATE | PKEY_INDEX | PORT | ACCESS_FLAGS`（绑定物理口、P_Key 与远程读写权限）；\n'
        '2. **`INIT → RTR`（`ncclIbRtrQp`，准备收包）**：勾选 `STATE | AV | PATH_MTU | DEST_QPN | RQ_PSN | MAX_DEST_RD_ATOMIC | MIN_RNR_TIMER`（填对端地址向量、MTU、对端 QPN 与起始包序号）；\n'
        '3. **`RTR → RTS`（`ncclIbRtsQp`，准备发包）**：勾选 `STATE | TIMEOUT | RETRY_CNT | RNR_RETRY | SQ_PSN | MAX_QP_RD_ATOMIC`（填超时重传参数与发送起始包序号），至此双向 RDMA 通道彻底打通！'
    ),
    life='按位组合作为 `attr_mask` 实参传给 `ibv_modify_qp()` 或 `ibv_query_qp()`。',
    m={
        'IBV_QP_STATE': 'bit 0（`0x000001`）：修改 QP 目标状态 [[ibv_qp_attr.qp_state]]（每次状态跃迁必选）。',
        'IBV_QP_CUR_STATE': 'bit 1（`0x000002`）：显式校验当前状态 [[ibv_qp_attr.cur_qp_state]] 后再执行修改。',
        'IBV_QP_EN_SQD_ASYNC_NOTIFY': 'bit 2（`0x000004`）：切入 `SQD` 排空态时设置 [[ibv_qp_attr.en_sqd_async_notify]]，要求排空完毕发送异步事件通知。',
        'IBV_QP_ACCESS_FLAGS': 'bit 3（`0x000008`）：设置允许远端访问本 QP 关联内存的权限位 [[ibv_qp_attr.qp_access_flags]]（`RESET→INIT` 必填）。',
        'IBV_QP_PKEY_INDEX': 'bit 4（`0x000010`）：设置分区键表索引 [[ibv_qp_attr.pkey_index]]（`RESET→INIT` 必填，受 [[env:NCCL_IB_PKEY]] 控制）。',
        'IBV_QP_PORT': 'bit 5（`0x000020`）：绑定本机物理端口号 [[ibv_qp_attr.port_num]]（`RESET→INIT` 必填）。',
        'IBV_QP_QKEY': 'bit 6（`0x000040`）：设置 UD 队列密钥 [[ibv_qp_attr.qkey]]（仅 UD 模式有效）。',
        'IBV_QP_AV': 'bit 7（`0x000080`）：配置主路径地址向量 [[ibv_qp_attr.ah_attr]]（`INIT→RTR` 必填，含 LID/GID/SL/TC）。',
        'IBV_QP_PATH_MTU': 'bit 8（`0x000100`）：设置协商后的路径 MTU [[ibv_qp_attr.path_mtu]]（`INIT→RTR` 必填）。',
        'IBV_QP_TIMEOUT': 'bit 9（`0x000200`）：设置本地等待对端 ACK 的重传超时指数 [[ibv_qp_attr.timeout]]（`RTR→RTS` 必填，对应 [[env:NCCL_IB_TIMEOUT]]）。',
        'IBV_QP_RETRY_CNT': 'bit 10（`0x000400`）：设置传输超时最大重传次数 [[ibv_qp_attr.retry_cnt]]（`RTR→RTS` 必填，对应 [[env:NCCL_IB_RETRY_CNT]]）。',
        'IBV_QP_RNR_RETRY': 'bit 11（`0x000800`）：设置收到对端 RNR NAK 后的最大重试次数 [[ibv_qp_attr.rnr_retry]]（`RTR→RTS` 必填，`7` 表示无限重试）。',
        'IBV_QP_RQ_PSN': 'bit 12（`0x001000`）：设置接收队列期望的首包序列号 [[ibv_qp_attr.rq_psn]]（`INIT→RTR` 必填，须与对端 `sq_psn` 一致）。',
        'IBV_QP_MAX_QP_RD_ATOMIC': 'bit 13（`0x002000`）：设置本端作为发起方允许的并发 RDMA Read/Atomic 深度 [[ibv_qp_attr.max_rd_atomic]]（`RTR→RTS` 必填）。',
        'IBV_QP_ALT_PATH': 'bit 14（`0x004000`）：加载备用路径属性（`alt_ah_attr`、`alt_pkey_index`、`alt_port_num`、`alt_timeout`，APM 自动路径迁移用）。',
        'IBV_QP_MIN_RNR_TIMER': 'bit 15（`0x008000`）：设置本端发送 RNR NAK 时要求对端等待的最小退避时间 [[ibv_qp_attr.min_rnr_timer]]（`INIT→RTR` 必填）。',
        'IBV_QP_SQ_PSN': 'bit 16（`0x010000`）：设置发送队列首包序列号 [[ibv_qp_attr.sq_psn]]（`RTR→RTS` 必填，须与对端 `rq_psn` 一致）。',
        'IBV_QP_MAX_DEST_RD_ATOMIC': 'bit 17（`0x020000`）：设置本端作为响应方允许对端发来的并发 RDMA Read/Atomic 深度 [[ibv_qp_attr.max_dest_rd_atomic]]（`INIT→RTR` 必填）。',
        'IBV_QP_PATH_MIG_STATE': 'bit 18（`0x040000`）：修改自动路径迁移状态 [[ibv_qp_attr.path_mig_state]]。',
        'IBV_QP_CAP': 'bit 19（`0x080000`）：动态调整 QP 队列容量 [[ibv_qp_attr.cap]]（需硬件支持 `IBV_DEVICE_RESIZE_MAX_WR`）。',
        'IBV_QP_DEST_QPN': 'bit 20（`0x100000`）：设置对端目标 QP 编号 [[ibv_qp_attr.dest_qp_num]]（`INIT→RTR` 必填）。',
    },
)

N[629] = dict(
    expect='ibv_qp_state',
    zh='RDMA 队列对（QP）生命周期状态机枚举',
    key=True,
    brief='定义一条 QP 从诞生到可收发再到出错/复位的 8 个标准状态——标准建连严格按 `RESET → INIT → RTR → RTS` 单向推进，任何严重传输错误都会令网卡硬件自动将其打入 `ERR` 态！',
    what=(
        '把 QP 想象成一条高速双轨铁路，开通前必须走完 4 步安检：\n'
        '1. **`IBV_QPS_RESET`（刚创建）**：空壳状态，不能投递任何 WR；\n'
        '2. **`IBV_QPS_INIT`（已绑端口）**：此时可以预先 `ibv_post_recv` 塞入接收缓冲，但还不能发包，也不会收进网络包；\n'
        '3. **`IBV_QPS_RTR`（Ready To Receive）**：已经知道对端是谁（QPN/LID/GID/MTU），现在可以接收对端数据并回复 ACK，但自己还不能发；\n'
        '4. **`IBV_QPS_RTS`（Ready To Send）**：已配好重传超时和发送序号，**全双工收发正式就绪**！\n'
        '另外还有 `SQD`（优雅排空发送队列，用于在线改参）、`SQE`（发送错误态，仅 UC/UD 可恢复）和 `ERR`（不可恢复错误态，必须重置或销毁重建）。'
    ),
    life='保存在 [[ibv_qp.state]] 中，并在 `ibv_modify_qp()` / `ibv_query_qp()` 时经由 [[ibv_qp_attr.qp_state]] 读写。',
    m={
        'IBV_QPS_RESET': '`0`：复位初始态（新创建或手动重置后的状态，丢弃一切队列请求）。',
        'IBV_QPS_INIT': '`1`：已初始化态（已绑定物理口、P_Key 与远程权限，允许开始投递 `post_recv` 缓冲）。',
        'IBV_QPS_RTR': '`2`：接收就绪态（Ready To Receive，已配置对端地址与 QPN，可接收数据包与响应 RDMA 读写）。',
        'IBV_QPS_RTS': '`3`：发送就绪态（Ready To Send，完全激活，可自由执行 `post_send` 和 `post_recv` 全双工通信！）。',
        'IBV_QPS_SQD': '`4`：发送队列排空态（Send Queue Drained，暂停发送新 WR 并等待在途发送全部完成，便于安全修改 QP 属性）。',
        'IBV_QPS_SQE': '`5`：发送队列错误态（Send Queue Error，仅 UC/UD QP 发送出错时进入，可修改恢复回 RTS）。',
        'IBV_QPS_ERR': '`6`：致命错误态（任何 RC 传输失败或严重违规后进入，所有未完成 WR 均以 `IBV_WC_WR_FLUSH_ERR` 吐出）。',
        'IBV_QPS_UNKNOWN': '`7`：未知状态占位值。',
    },
)

N[630] = dict(
    expect='ibv_mig_state',
    zh='QP 自动路径迁移（APM）状态枚举',
    brief='控制硬件双路径高可用冗余（Automatic Path Migration）的三态机：已就绪监控（`ARMED`）→ 主路径故障触发切换（`MIGRATED`）→ 加载新备路重新布防（`REARM`）。',
    what=(
        '配置在 [[ibv_qp_attr.path_mig_state]] 中，供具备双物理网口冗余的高可靠 IB 连接使用；NCCL 依托多通道与多 QP 并发（[[env:NCCL_IB_QPS_PER_CONNECTION]]）而非硬件 APM。'
    ),
    life='经 `ibv_modify_qp(..., IBV_QP_PATH_MIG_STATE)` 配置并可通过 `ibv_query_qp()` 查回。',
    m={
        'IBV_MIG_MIGRATED': '`0`：已迁移态（当前未布防备用路径，或刚刚触发切换完成，备用路径已转正为主路径）。',
        'IBV_MIG_REARM': '`1`：重新布防请求态（已装载新的 `alt_ah_attr`，请求硬件与对端同步以进入 `ARMED` 态）。',
        'IBV_MIG_ARMED': '`2`：已布防待命态（主路径一旦出现不可恢复故障，硬件将自动无缝切往备用路径并上报 `IBV_EVENT_PATH_MIG`）。',
    },
)

N[631] = dict(
    expect='ibv_qp_attr',
    zh='RDMA 队列对（QP）完整状态与传输参数配置单（25 成员）',
    key=True,
    brief='传给 `ibv_modify_qp()` 修改 QP 状态、建连路由、超时重传与并发深度的总配置包（也可由 `ibv_query_qp()` 回读），是 C12 `ncclIbCreateQp` / `ncclIbRtrQp` / `ncclIbRtsQp` 建链全流程的核心载体！',
    what=(
        '几乎所有影响 RDMA 连接行为的关键环境变量，最终都会落到这张 25 成员的配置单里：\n'
        '- **身份与路由**：`port_num`、`pkey_index`（[[env:NCCL_IB_PKEY]]）、`dest_qp_num`、`ah_attr`（含 [[env:NCCL_IB_SL]] / [[env:NCCL_IB_TC]] / [[env:NCCL_IB_GID_INDEX]]）与 `path_mtu`；\n'
        '- **可靠传输心跳与重传**：`timeout`（[[env:NCCL_IB_TIMEOUT]]）、`retry_cnt`（[[env:NCCL_IB_RETRY_CNT]]）、`rnr_retry`、`min_rnr_timer`；\n'
        '- **包序与并发窗口**：`rq_psn`/`sq_psn`（NCCL 通常统一从 `0` 起步）以及 `max_rd_atomic`/`max_dest_rd_atomic`（支持并发 RDMA Read Flush）！'
    ),
    life='在每次 `ibv_modify_qp()` 或 `ibv_query_qp()` 时于栈上清零构造并配合 [[ibv_qp_attr_mask]] 传入。',
    sections={
        'qp_state': '状态机切换、MTU、包序列号与对端 QPN',
        'qp_access_flags': '权限、队列容量与主/备路径地址向量',
        'en_sqd_async_notify': '排空控制、RDMA Read 并发深度与超时重传参数',
    },
    m={
        'qp_state': '目标要切换到的 QP 状态（[[ibv_qp_state]]：`INIT`/`RTR`/`RTS`/`SQD`/`RESET`/`ERR`）。',
        'cur_qp_state': '可选的预期当前状态（仅当勾选 `IBV_QP_CUR_STATE` 时由驱动校验匹配）。',
        'path_mtu': '该连接协商确定的单包最大有效载荷（[[ibv_mtu]]，取两端端口 `active_mtu` 的较小值）。',
        'path_mig_state': '自动路径迁移（APM）状态（[[ibv_mig_state]]）。',
        'qkey': 'UD 模式的 32 位队列访问密钥（Q_Key，RC 模式不使用）。',
        'rq_psn': '24 位接收队列初始包序列号（Receive Queue Packet Sequence Number，必须严格等于对端 `sq_psn`）。',
        'sq_psn': '24 位发送队列初始包序列号（Send Queue Packet Sequence Number，必须严格等于对端 `rq_psn`）。',
        'dest_qp_num': '对端目标 QP 的 24 位编号（Destination QPN，经带外握手交换后在 `INIT→RTR` 填入）。',
        'qp_access_flags': '本 QP 允许远端执行的内存操作权限位掩码（按位组合 [[ibv_access_flags]]，如 `REMOTE_WRITE | REMOTE_READ | REMOTE_ATOMIC`）。',
        'cap': 'QP 容量配置（[[ibv_qp_cap]]，仅查询或动态调整容量时有效）。',
        'ah_attr': '主传输路径地址向量（[[ibv_ah_attr]]，包含物理端口、LID/GID、SL、TC 与限速，在 `INIT→RTR` 填入）。',
        'alt_ah_attr': '备用传输路径地址向量（[[ibv_ah_attr]]，APM 启用时有效）。',
        'pkey_index': '主路径在端口分区键表中的索引号（由 [[env:NCCL_IB_PKEY]] 匹配查得，默认 `0`）。',
        'alt_pkey_index': '备用路径的分区键表索引号。',
        'en_sqd_async_notify': '进入 `SQD` 状态时设为非零，指示发送队列排空完毕后上报 `IBV_EVENT_SQ_DRAINED` 异步事件。',
        'sq_draining': '只读查询输出标志（`ibv_query_qp` 回填）：非零表示发送队列仍在排空在途请求，尚未彻底静止。',
        'max_rd_atomic': '本端作为发起者允许同时在途的 RDMA Read / Atomic 请求数上限（`RTR→RTS` 填入，不能超过对端 `max_dest_rd_atomic`）。',
        'max_dest_rd_atomic': '本端作为响应者可同时承接对端发来的 RDMA Read / Atomic 请求数上限（`INIT→RTR` 填入）。',
        'min_rnr_timer': '5 位编码的 RNR 最小退避时间（本端接收队列暂空回复 RNR NAK 时，告知对端至少等待多久再重试；NCCL 典型设为 `12`）。',
        'port_num': '主路径绑定的本机 1-based 物理端口号（`RESET→INIT` 填入）。',
        'timeout': '5 位本地 ACK 等待超时指数（换算为 4.096 微秒乘 2 的 `timeout` 次方，`0` 表示无限等待；由 [[env:NCCL_IB_TIMEOUT]] 控制，默认约 `18`–`20`）。',
        'retry_cnt': '3 位（0–7）传输超时最大重传次数（超过即报 `IBV_WC_RETRY_EXC_ERR`，由 [[env:NCCL_IB_RETRY_CNT]] 控制，默认 `7`）。',
        'rnr_retry': '3 位（0–7）收到 RNR NAK 后的最大重试次数（`7` 为特殊值表示**无限重试**，避免对端短暂未补 `post_recv` 就断连！）。',
        'alt_port_num': '备用路径绑定的物理端口号。',
        'alt_timeout': '备用路径的本地 ACK 超时指数。',
    },
)


# ==============================================================================
# 第二部分：数据面工作请求 WR、分散聚集项 SGE 与内存窗口绑定（6 个类型）
# ==============================================================================

N[632] = dict(
    expect='ibv_wr_opcode',
    zh='RDMA 发送工作请求操作码枚举（单边写 / 双边发 / 单边读 / 原子）',
    key=True,
    brief='填入 [[ibv_send_wr.opcode]] 的 7 种发包动作指令——在 C12 `net_ib` 中，跨机搬运张量数据主打 **`IBV_WR_RDMA_WRITE_WITH_IMM`**，发送远程控制 FIFO 元数据主打 **`IBV_WR_RDMA_WRITE`**，GPUDirect 刷盘则主打 **`IBV_WR_RDMA_READ`**！',
    what=(
        '初学者常被 RDMA 的双边和单边操作绕晕，用这 7 个操作码一对比就彻底清楚：\n'
        '- **双边操作（`SEND` / `SEND_WITH_IMM`）**：发件人不知道收件人内存地址，收件人必须提前用 `post_recv` 准备好足够大的数据缓冲区，网卡收到后按顺序填入；\n'
        '- **单边写（`RDMA_WRITE`）**：发件人直接指定对端 `(remote_addr, rkey)` 把数据硬写进对端显存，**完全不消耗对端接收队列也不通知对端 CPU**（NCCL 用来往对端 [[ncclIbRemFifo]] 写控制槽）；\n'
        '- **带立即数单边写（`RDMA_WRITE_WITH_IMM`）**：兼具两者之长——数据直接零拷贝落入对端 GPU 显存，同时消耗对端一个 0 字节 `post_recv` 并触发一条带 32 位 `imm_data` 的 `IBV_WC_RECV_RDMA_WITH_IMM` 完成通知，完美驱动 NCCL 跨机流水线！\n'
        '- **单边读（`RDMA_READ`）**：主动把对端内存拉回来（NCCL 用来在接收端通过回环 QP 读 4 字节显存触发 PCIe Read-after-Write Flush）；\n'
        '- **单边原子（`CMP_AND_SWP` / `FETCH_AND_ADD`）**：对远端 64 位内存执行硬件原子改写并返回旧值。'
    ),
    life='每次构建 [[ibv_send_wr]] 投递 `ibv_post_send()` 时填入 `wr.opcode`。',
    m={
        'IBV_WR_RDMA_WRITE': '`0`：单边 RDMA 写（静默直写远端内存，不消耗对端 RQ 也不产生对端 CQE）。',
        'IBV_WR_RDMA_WRITE_WITH_IMM': '`1`：带 32 位立即数的单边 RDMA 写（数据直落远端显存，且在对端 RQ 触发 `IBV_WC_RECV_RDMA_WITH_IMM` 通知——NCCL 跨机数据面绝对主力！）。',
        'IBV_WR_SEND': '`2`：双边发送（消耗对端一条 `post_recv` 缓冲写入数据）。',
        'IBV_WR_SEND_WITH_IMM': '`3`：带 32 位立即数的双边发送。',
        'IBV_WR_RDMA_READ': '`4`：单边 RDMA 读（由本地网卡主动从远端 `(remote_addr, rkey)` 拉取数据写入本地 `sg_list`）。',
        'IBV_WR_ATOMIC_CMP_AND_SWP': '`5`：远端 64 位原子比较并交换（CAS）。',
        'IBV_WR_ATOMIC_FETCH_AND_ADD': '`6`：远端 64 位原子加并返回原值（FAA）。',
    },
)

N[633] = dict(
    expect='ibv_send_flags',
    zh='RDMA 发送工作请求附加控制标志枚举',
    key=True,
    brief='按位组合填入 [[ibv_send_wr.send_flags]] 的 4 个性能优化与同步开关：决定本条发包是否生成 CQE（`SIGNALED`）、是否直接把小数据塞进门铃内联发送（`INLINE`）或等待前置读完成（`FENCE`）！',
    what=(
        '在高频发包场景下，合理组合这 4 个标志能显著压低延迟与 CPU 开销：\n'
        '- 当创建 QP 时 `sq_sig_all = 0`，只有勾选了 `IBV_SEND_SIGNALED` 的发包才会在 CQ 产生 [[ibv_wc]]（避免每条小包都去轮询 CQ）；\n'
        '- 对于几十字节的控制信息（如 C12 更新远程 FIFO 的写操作），若消息长度不超过 `max_inline_data` 且启用 [[env:NCCL_IB_USE_INLINE]]，勾上 `IBV_SEND_INLINE` 后 CPU 直接把数据拷进 WQE，网卡一收到门铃立刻发走，省掉一次 PCIe DMA 读主存的往返！'
    ),
    life='按位组合写入 [[ibv_send_wr.send_flags]] 或 [[ibv_mw_bind.send_flags]]。',
    m={
        'IBV_SEND_FENCE': 'bit 0（`0x01`）：栅栏标志，强制硬件等待同 QP 上之前所有 `RDMA_READ` 和 `ATOMIC` 请求全部完成后，再开始执行本条 WR。',
        'IBV_SEND_SIGNALED': 'bit 1（`0x02`）：要求硬件在本条 WR 完成后向发送 CQ 投递一条 [[ibv_wc]]（`sq_sig_all = 0` 时用来精准控制哪些请求需要签收）。',
        'IBV_SEND_SOLICITED': 'bit 2（`0x04`）：在报文头置位 Solicited Event 标志，用于触发对端 `req_notify_cq(solicited_only=1)` 模式的事件唤醒。',
        'IBV_SEND_INLINE': 'bit 3（`0x08`）：内联发送（配合 [[env:NCCL_IB_USE_INLINE]]）：直接把 `sg_list` 指向的小数据原地拷贝进 WQE 门铃中（此时不需要有效的 `lkey`，且 `post_send` 返回后源缓冲即可立刻复用！）。',
    },
)

N[634] = dict(
    expect='ibv_sge',
    zh='RDMA 分散-聚集内存段描述符（Scatter-Gather Element）',
    key=True,
    brief='描述本地一段连续缓冲区的经典三元组 `(addr, length, lkey)`——一条发送或接收 WR 可以通过 `sg_list` 数组挂载多个 `ibv_sge`，让网卡硬件一次性自动拼装或拆分多段不连续内存！',
    what=(
        '在 C12 `ncclIbMultiSend()` 发包、或 `ncclIbPostFifo()` 写远程 FIFO、或 `ncclIbIflush()` 发起 4 字节 Flush 读时，都会先填好一个或多个 `ibv_sge`：\n'
        '- `addr`：本地显存或主机内存起始地址（转成 64 位整型）；\n'
        '- `length`：本段要传输的字节数；\n'
        '- `lkey`：对应 [[ibv_mr.lkey]]（向网卡证明“我对这段地址有合法注册权限”）。'
    ),
    life='通常作为栈上数组或内嵌成员（如 `ncclIbSendComm` / `ncclIbRecvComm` 里的 `sge`）被 [[ibv_send_wr.sg_list]] 与 [[ibv_recv_wr.sg_list]] 引用。',
    m={
        'addr': '本地数据缓冲区的 64 位虚拟起始地址（由 `uint64_t(ptr)` 转换而来）。',
        'length': '本段缓冲区的字节长度（32 位，单段最长约 2 GiB/4 GiB，受端口 `max_msg_sz` 约束）。',
        'lkey': '保护该缓冲区的本地内存区域密钥（[[ibv_mr.lkey]]）；若发送时启用了 `IBV_SEND_INLINE` 则硬件忽略此字段。',
    },
)

N[635] = dict(
    expect='ibv_send_wr',
    zh='RDMA 发送工作请求链表节点（Send Work Request，24 成员）',
    key=True,
    brief='传给 `ibv_post_send(qp, &wr, &bad_wr)` 的核心发包任务单，支持用 `next` 串成链表一次按门铃批量提交多条请求，并通过 `wr` 联合体分别承载 RDMA 单边读写、原子操作、UD 数据报及 XRC 目标参数！',
    what=(
        '每当 Proxy 线程要把一个 Chunk 从本机 GPU 送到远端机器时，C12 就会组装一个（或多 QP 拆分下的多个）`ibv_send_wr` 递给 `ibv_post_send()`：\n'
        '1. **公共调度头**：`wr_id`（完成时原样回传到 [[ibv_wc.wr_id]]）、`next`（批量链表指针）、`sg_list`/`num_sge`（本地数据源）、`opcode`（`IBV_WR_RDMA_WRITE_WITH_IMM` 等）、`send_flags`（`SIGNALED`/`INLINE`）和网络字节序 `imm_data`；\n'
        '2. **协议专属负载（`wr` 联合体）**：NCCL 几乎全部走 `wr.rdma` 分支，填入对端 FIFO 传来的 `remote_addr` 和 `rkey`；原子操作走 `wr.atomic`；UD 不可靠数据报走 `wr.ud`；\n'
        '3. **XRC 扩展尾**：发送给 XRC SRQ 时填写 `qp_type.xrc.remote_srqn`（或历史兼容别名 `xrc_remote_srq_num`）。'
    ),
    life='在 `ncclIbMultiSend()` / `ncclIbIflush()` 等发送路径构造并传入 `ibv_post_send()`；驱动将描述写入硬件 WQE 环后，本结构体在函数返回后即可立即释放或复用（注意数据缓冲区本身必须等到收到 [[ibv_wc]] 完成通知后才能复用，除非用了 `INLINE`）。',
    sections={
        'wr_id': '公共任务头（ID / 链表 / 本地 SGE / 操作码与立即数）',
        'wr': '按操作类型区分的目标参数联合体（RDMA / Atomic / UD）',
        'qp_type': 'XRC 扩展目标 SRQ 编号',
    },
    m={
        'wr_id': '64 位软件自定义请求标识（如 C12 请求槽位索引或指针），网卡完成后原样填回 [[ibv_wc.wr_id]]。',
        'next': '指向下一条待批量提交的 [[ibv_send_wr]] 指针（单条发送或链尾填 `NULL`），支持一次 `post_send` 敲一次门铃发送多条 WR。',
        'sg_list': '指向本地分散-聚集内存段数组（[[ibv_sge]]），指明待发数据位于本地哪些内存块（0 字节写可为 `NULL`）。',
        'num_sge': '`sg_list` 数组中的有效元素个数（必须不超过 `cap.max_send_sge`）。',
        'opcode': '本次发送请求的操作类型（[[ibv_wr_opcode]]，如 `IBV_WR_RDMA_WRITE_WITH_IMM` / `RDMA_WRITE` / `RDMA_READ`）。',
        'send_flags': '发送控制标志位掩码（按位组合 [[ibv_send_flags]]：`FENCE`/`SIGNALED`/`SOLICITED`/`INLINE`）。',
        'imm_data': '网络字节序（大端，`htonl` 转换）的 32 位立即数，在 `*_WITH_IMM` 操作中随报文直达对端 [[ibv_wc.imm_data]]。',
        'wr': '按操作码区分的匿名协议目标参数联合体（包含 `rdma`、`atomic`、`ud` 三个互斥分支）。',
        'wr.rdma': '`RDMA_WRITE` / `RDMA_WRITE_WITH_IMM` / `RDMA_READ` 分支：指定远端目标内存位置与密钥。',
        'wr.rdma.remote_addr': '远端目标缓冲区的 64 位虚拟起始地址（由对端经 FIFO 或带外告知）。',
        'wr.rdma.rkey': '远端目标内存区域的 32 位远端访问密钥（来自对端 [[ibv_mr.rkey]]）。',
        'wr.atomic': '`ATOMIC_CMP_AND_SWP` / `ATOMIC_FETCH_AND_ADD` 分支：指定远端原子操作地址与操作数。',
        'wr.atomic.remote_addr': '远端 64 位对齐目标地址（必须 8 字节对齐）。',
        'wr.atomic.compare_add': 'CAS 操作时作为待比较的期望旧值（Compare Value）；FAA 操作时作为累加增量（Add Value）。',
        'wr.atomic.swap': '仅 CAS 操作有效：当远端旧值等于 `compare_add` 时写入的新值（Swap Value）。',
        'wr.atomic.rkey': '保护该远端地址的 32 位远端访问密钥（对应 MR 必须开启 `IBV_ACCESS_REMOTE_ATOMIC`）。',
        'wr.ud': 'UD（不可靠数据报）QP 发送分支：指定本次发包的目标地址句柄与远端队列标识。',
        'wr.ud.ah': '指向已创建的地址句柄 [[ibv_ah]]，决定目标路由路径。',
        'wr.ud.remote_qpn': '目标接收端的 24 位 UD QP 编号。',
        'wr.ud.remote_qkey': '目标 UD QP 的 32 位队列密钥（Q_Key）。',
        'qp_type': 'XRC 扩展目标联合体容器（仅 `IBV_QPT_XRC_SEND` QP 使用）。',
        'qp_type.xrc': 'XRC 发送目标参数子结构。',
        'qp_type.xrc.remote_srqn': '远端目标 XRC 共享接收队列编号（SRQ Number）。',
        'xrc_remote_srq_num': '与 `qp_type.xrc.remote_srqn` 共享同一存储的旧版源码兼容别名。',
    },
)

N[643] = dict(
    expect='ibv_recv_wr',
    zh='RDMA 接收工作请求链表节点（Receive Work Request）',
    key=True,
    brief='传给 `ibv_post_recv(qp, &wr, &bad_wr)` 预先投递进接收队列的“空收件槽”：在 NCCL 的 `RDMA_WRITE_WITH_IMM` 模式下，因为数据已由发送端直接写进显存，这里的 `num_sge` 可以直接填 **`0`**，只用来承接完成通知与 32 位 `imm_data`！',
    what=(
        '初学者读 C12 `ncclIbIrecv()` 时常常惊讶：“为什么 `recvWr.num_sge = 0`、`sg_list = NULL` 也能收几十 MB 的数据？”\n'
        '答案就在 RDMA 协议设计里：\n'
        '- 普通双边 `SEND` 时，`ibv_recv_wr` 必须用 `sg_list` 提供足够大的本地缓冲区来接数据；\n'
        '- 而在 `RDMA_WRITE_WITH_IMM` 时，发送端已经靠接收端提前写进远程 FIFO 的 `(addr, rkey)` 把数据直接写进目标 GPU 显存了！所以接收端投递的 `ibv_recv_wr` 只需要占一个零负载的 RQ 槽位，专门负责接住报文末尾那个“我写完了 + 立即数”的硬件敲门声并生成 [[ibv_wc]]！'
    ),
    life='在 `ncclIbIrecv()` 等接收路径构造并投递进 QP 接收队列，待对端发包消费后经由 `ibv_poll_cq()` 返回匹配 `wr_id` 的完成条目。',
    m={
        'wr_id': '64 位软件自定义接收请求 ID，在对应报文到达后原样回传到 [[ibv_wc.wr_id]]。',
        'next': '指向下一条批量投递的 [[ibv_recv_wr]] 链表指针（单条或链尾填 `NULL`）。',
        'sg_list': '指向本地接收缓冲区的 [[ibv_sge]] 数组（双边 `SEND` 时用来存放收到的载荷；`RDMA_WRITE_WITH_IMM` 模式下可为 `NULL`）。',
        'num_sge': '`sg_list` 数组中的有效段数（`RDMA_WRITE_WITH_IMM` 下通常为 `0`）。',
    },
)

N[644] = dict(
    expect='ibv_mw_bind',
    zh='RDMA Type 1 内存窗口（MW）绑定参数结构',
    brief='传给 [[ibv_context_ops.bind_mw]] 的绑定描述符，将一个 [[ibv_mw]] 动态绑定到某个已注册 [[ibv_mr]] 内的指定子地址区间 `[addr, addr + length)` 并授予新的远端访问权限。',
    what=(
        '用于旧版 Type 1 内存窗口的异步绑定操作（会向 QP 发送队列提交一个绑定工作请求，完成后经 `wr_id` 在发送 CQ 通知）。'
    ),
    life='调用 `ibv_bind_mw()` 时在栈上临时构造传入。',
    m={
        'wr_id': '64 位工作请求 ID，绑定完成后回传到发送 CQ 的 [[ibv_wc.wr_id]]。',
        'mr': '目标底层已注册内存区域 [[ibv_mr]] 的指针（`length == 0` 撤销绑定时可为空）。',
        'addr': '内存窗口授权覆盖的起始虚拟地址（必须落在 `mr` 区间内）。',
        'length': '窗口授权的字节长度（设为 `0` 即撤销该内存窗口的远端访问权限）。',
        'send_flags': '发送控制标志位（[[ibv_send_flags]]，如 `IBV_SEND_SIGNALED`）。',
        'mw_access_flags': '授予该内存窗口的远端访问权限位掩码（[[ibv_access_flags]] 中的 `REMOTE_WRITE` / `REMOTE_READ` / `REMOTE_ATOMIC`）。',
    },
)


# ==============================================================================
# 第三部分：核心运行期对象句柄（SRQ / QP / CompChannel / CQ / AH）（6 个类型）
# ==============================================================================

N[645] = dict(
    expect='ibv_srq',
    zh='RDMA 共享接收队列运行时句柄（Shared Receive Queue）',
    brief='由 `ibv_create_srq()` / `ibv_create_srq_ex()` 返回的共享接收队列对象句柄，同时承载内核句柄、异步事件同步锁/计数以及兼容早期 XRC 二进制布局的填充字段。',
    what=(
        '用户代码一般只把它当作不透明句柄传给 `ibv_post_srq_recv()` 和 `ibv_destroy_srq()`；结构体后半段看似奇怪的 `*_bin_compat_padding` 与 `xrc_*` 字段，是 `libibverbs` 为保持早期 OFED XRC 老程序 ABI 偏移兼容留下的历史印记。'
    ),
    life='由 `ibv_create_srq*()` 分配，随共享接收通道存活，由 `ibv_destroy_srq()` 等待未确认事件归零后销毁。',
    m={
        'context': '所属网卡设备上下文 [[ibv_context]]。',
        'srq_context': '创建时传入的用户自定义上下文指针。',
        'pd': '所属保护域 [[ibv_pd]]。',
        'handle': '内核 uverbs 分配的 32 位 SRQ 对象句柄。',
        'mutex': '保护 `events_completed` 异步事件确认计数的 POSIX 互斥锁（销毁对象前等待所有异步事件被 `ack`）。',
        'cond': '配合 `mutex` 在销毁期间等待未确认异步事件清零的 POSIX 条件变量。',
        'events_completed': '已由用户 `ibv_ack_async_event()` 确认的本 SRQ 异步事件计数。',
        'xrc_srq_num_bin_compat_padding': '二进制兼容填充字段：与旧版 `ibv_srq_legacy` 中 `xrc_srq_num` 偏移对齐。',
        'xrc_domain_bin_compat_padding': '二进制兼容填充字段：与旧版 `ibv_srq_legacy` 中 `xrc_domain` 偏移对齐。',
        'xrc_cq_bin_compat_padding': '二进制兼容填充字段：与旧版 `ibv_srq_legacy` 中 `xrc_cq` 偏移对齐。',
        'ibv_srq_padding': '结构对齐兼容填充指针。',
        'xrc_srq_num': '旧版 XRC 源码兼容字段：XRC SRQ 编号（新版改用 `ibv_get_srq_num()` 获取）。',
        'xrc_domain': '旧版 XRC 源码兼容字段：指向传统 `ibv_xrc_domain`。',
        'xrc_cq': '旧版 XRC 源码兼容字段：指向关联的完成队列 [[ibv_cq]]。',
    },
)

N[646] = dict(
    expect='ibv_event_flags',
    zh='旧版 XRC QP 异步事件标志枚举（源码兼容层）',
    brief='`ibvcore.h` 为保持老版 XRC 源码编译兼容保留的单值标志枚举（现代 Verbs API 已不再使用），用于标记异步事件来自 XRC QP。',
    what=(
        '源码注释明确注明 `Not in use in new API, needed for compilation as part of source compat layer`：早期 XRC 会在 `event_type` 最高位（bit 31）打上 `IBV_XRC_QP_EVENT_FLAG` 以提示去读 `element.xrc_qp_num`。'
    ),
    life='历史源码兼容常量。',
    m={
        'IBV_XRC_QP_EVENT_FLAG': '`0x80000000`（bit 31）：历史 XRC QP 异步事件高位标记。',
    },
)

N[647] = dict(
    expect='ibv_qp',
    zh='RDMA 队列对运行时实体句柄（Queue Pair，RDMA 连接本体）',
    key=True,
    brief='RDMA 通信的“双向收发引擎”本体，也是 C12 [[ncclIbQp.qp]] 持有的底层对象——包含独一无二的 24 位硬件队列号 **`qp_num`**、关联的 `send_cq`/`recv_cq`/`pd` 以及当前状态机 `state`！',
    what=(
        '可以把一条 `ibv_qp` 类比为 TCP 的一个 `socket` 连接，但它彻底绕过了操作系统内核协议栈：\n'
        '- 刚由 `ibv_create_qp()` 创建出来时，网卡驱动会给它分配一个本卡唯一的 **`qp_num`（QPN）**，NCCL 把这个 `qp_num` 塞进 [[ncclIbQpInfo]] 发给远端；\n'
        '- 远端把我们的 `qp_num` 填进它自己的 `dest_qp_num`，我们把远端的 `qp_num` 填进自己的 `dest_qp_num`，两边的 RC QP 就一对一锁死配对成功；\n'
        '- 发包时内联函数 `ibv_post_send(qp, wr, bad_wr)` 直接通过 `qp->context->ops.post_send` 敲响网卡用户态门铃寄存器，零内核态切换！'
    ),
    life='由 `ibv_create_qp()` 创建并保存在 C12 [[ncclIbQp.qp]] 中，贯穿整条跨机通道生命周期，销毁连接时由 `ibv_destroy_qp()` 释放。',
    m={
        'context': '所属网卡设备上下文 [[ibv_context]]（数据面 `ibv_post_send` 直接经 `qp->context->ops` 派发驱动函数！）。',
        'qp_context': '用户自定义上下文指针（来自 `ibv_qp_init_attr.qp_context`）。',
        'pd': '所属保护域 [[ibv_pd]]（限定该 QP 只能访问同 PD 下注册的 MR）。',
        'send_cq': '绑定的发送完成队列 [[ibv_cq]]。',
        'recv_cq': '绑定的接收完成队列 [[ibv_cq]]。',
        'srq': '绑定的共享接收队列 [[ibv_srq]]（NCCL 未使用时为 `NULL`）。',
        'handle': '内核 uverbs 分配的 32 位控制面对象句柄（供 `modify_qp`/`destroy_qp` 核对）。',
        'qp_num': '网卡硬件分配的 24 位队列对编号（QPN）：全网卡唯一，是跨机握手交换并填入对端 `dest_qp_num` 的核心通信地址！',
        'state': '软件侧缓存的当前 QP 状态（[[ibv_qp_state]]）。',
        'qp_type': '该 QP 的传输服务类型（[[ibv_qp_type]]，如 `IBV_QPT_RC`）。',
        'mutex': '保护 `events_completed` 异步事件计数的 POSIX 互斥锁。',
        'cond': '销毁 QP 时等待所有已投递异步事件完成确认的条件变量。',
        'events_completed': '已确认完成的该 QP 异步事件数量。',
    },
)

N[648] = dict(
    expect='ibv_comp_channel',
    zh='RDMA 完成事件中断通知通道（Completion Event Channel）',
    brief='由 `ibv_create_comp_channel()` 创建的 Linux 文件描述符通道，允许事件驱动型程序在 `fd` 上阻塞等待（`epoll`/`poll`/`ibv_get_cq_event`）CQ 中断唤醒而不空转 CPU。',
    what=(
        'Verbs 支持两种感知完成的方式：**忙等轮询（Polling）** 和 **中断事件通知（Completion Channel）**。\n'
        '为了追求极致微秒级低延迟，NCCL Proxy 线程在活跃期直接轮询 `ibv_poll_cq()`，通常创建 CQ 时把 `channel` 传 `NULL`；但在需要低 CPU 占用的控制面或事件驱动场景下，可以把一个或多个 [[ibv_cq]] 绑定到本通道上按中断唤醒。'
    ),
    life='由 `ibv_create_comp_channel(ctx)` 创建，当所有绑定的 CQ 销毁使 `refcnt` 归零后由 `ibv_destroy_comp_channel()` 释放。',
    m={
        'context': '所属网卡设备上下文 [[ibv_context]]。',
        'fd': '内核分配的 Linux 文件描述符，可供 `poll()`/`epoll()` 或 `ibv_get_cq_event()` 监听完成中断事件。',
        'refcnt': '当前绑定到本通道上的 [[ibv_cq]] 引用计数（非零时不可销毁通道）。',
    },
)

N[649] = dict(
    expect='ibv_cq',
    zh='RDMA 完成队列运行时句柄（Completion Queue）',
    key=True,
    brief='存放网卡硬件写回的完成签收单（[[ibv_wc]]）的环形队列句柄——在 C12 [[ncclIbNetCommDevBase.cq]] 中，每块网卡上的通信连接创建一个 `ibv_cq`，Proxy 线程在每次 `ncclIbTest()` 中通过 `ibv_poll_cq()` 直接用户态轮询它！',
    what=(
        '你可以把 `ibv_cq` 看作快递公司的“回执收件箱”：可以同时让多条 [[ibv_qp]]（例如开启 [[env:NCCL_IB_QPS_PER_CONNECTION]] 后的 2/4/8 条 QP）把它们的发送完成和接收完成全部投进同一个 `ibv_cq` 里，这样 Proxy 线程只需一次 `ibv_poll_cq(cq, MAX_WC, wcs)` 就能批量捞出所有 QP 的完成结果，省时又高效！'
    ),
    life='由 `ibv_create_cq()` 创建并保存在 C12 [[ncclIbNetCommDevBase.cq]] 中，在关闭连接销毁完所有关联 QP 后由 `ibv_destroy_cq()` 释放。',
    m={
        'context': '所属网卡设备上下文 [[ibv_context]]（`ibv_poll_cq` 直接经 `cq->context->ops.poll_cq` 进入用户态驱动快路径）。',
        'channel': '可选绑定的中断通知通道 [[ibv_comp_channel]]（纯轮询模式下为 `NULL`）。',
        'cq_context': '用户自定义上下文指针。',
        'handle': '内核 uverbs 分配的 32 位 CQ 控制句柄。',
        'cqe': '该完成队列实际分配的最小容量（最多可同时容纳多少条尚未取走的 [[ibv_wc]]，溢出将引发致命 `IBV_EVENT_CQ_ERR`！）。',
        'mutex': '保护完成/异步事件确认计数的 POSIX 互斥锁。',
        'cond': '销毁 CQ 时等待所有在途事件确认完毕的 POSIX 条件变量。',
        'comp_events_completed': '已由 `ibv_ack_cq_events()` 确认的完成通知事件总数。',
        'async_events_completed': '已由 `ibv_ack_async_event()` 确认的异步异常事件总数。',
    },
)

N[650] = dict(
    expect='ibv_ah',
    zh='RDMA 地址句柄对象（Address Handle，UD 发包路由卡片）',
    brief='由 `ibv_create_ah(pd, &ah_attr)` 根据 [[ibv_ah_attr]] 生成的硬件路由句柄，专门供 UD（不可靠数据报）QP 在每次 `post_send` 时填入 [[ibv_send_wr]] 的 `wr.ud.ah` 指明收件地址。',
    what=(
        'RC 可靠连接是一对一固定绑定的，所以地址直接固化在 QP 自身属性里，不需要单独的 `ibv_ah`；而 UD 一条 QP 可以给成百上千个对端发包，因此每次发包都需要附上对应的 `ibv_ah` 路由句柄。'
    ),
    life='由 `ibv_create_ah()` 创建，用完后经 `ibv_destroy_ah()` 销毁。',
    m={
        'context': '所属网卡设备上下文 [[ibv_context]]。',
        'pd': '所属保护域 [[ibv_pd]]（仅同 PD 下的 UD QP 可使用此地址句柄）。',
        'handle': '驱动分配的 32 位地址句柄标识。',
    },
)


# ==============================================================================
# 第四部分：硬件流控引导规则（Flow Steering：L2/L3/L4 过滤器与流句柄，12 个类型）
# ==============================================================================

N[651] = dict(
    expect='ibv_flow_flags',
    zh='硬件流引导（Flow Steering）行为控制位枚举',
    brief='填入 [[ibv_flow_attr.flags]] 的行为标志位，控制网卡硬件流表规则是否允许捕获本卡自发自收的环回流量，以及是否阻断报文继续上送内核协议栈（Don’t Trap）。',
    what=(
        '现代 Mellanox/NVIDIA 网卡支持硬件级 Flow Steering（流引导），可以把匹配特定 MAC/IP/UDP/TCP 五元组的原始以太网帧直接导流给用户态 Raw Packet QP（绕过 Linux 内核网络栈）。本组 12 个类型为 `libibverbs` Flow Steering 标准 ABI 完整内联定义。'
    ),
    life='按位组合写入 [[ibv_flow_attr.flags]]。',
    m={
        'IBV_FLOW_ATTR_FLAGS_ALLOW_LOOP_BACK': 'bit 0（`0x01`）：允许本条流规则匹配并接收同一物理端口上的本地环回（Loopback）流量。',
        'IBV_FLOW_ATTR_FLAGS_DONT_TRAP': 'bit 1（`0x02`）：不将命中流量截获到常规陷阱路径（允许按规则透明透传或避免触发默认 trap）。',
    },
)

N[652] = dict(
    expect='ibv_flow_attr_type',
    zh='硬件流引导规则类型枚举',
    brief='填入 [[ibv_flow_attr.type]] 的规则模式分类，决定本条流表项是按 L2/L3/L4 条件精确匹配（`NORMAL`），还是作为兜底捕获所有未匹配单播/组播帧的默认规则。',
    what=(
        '网卡流表优先匹配精准的 `NORMAL` 规则；如果某个以太网帧没有命中任何精准 QP 规则，就会落入 `ALL_DEFAULT` 或 `MC_DEFAULT` 兜底规则。'
    ),
    life='写入 [[ibv_flow_attr.type]] 传给 `ibv_create_flow()`。',
    m={
        'IBV_FLOW_ATTR_NORMAL': '`0x0`：常规精准流规则，严格依据紧跟在 [[ibv_flow_attr]] 后面的各层 [[ibv_flow_spec]] 过滤条件把包导向目标 QP。',
        'IBV_FLOW_ATTR_ALL_DEFAULT': '`0x1`：默认全流量兜底规则，接收所有未被其他规则导流到任何 QP 的单播和组播以太网流量。',
        'IBV_FLOW_ATTR_MC_DEFAULT': '`0x2`：默认组播兜底规则，接收所有未被其他规则导流的以太网组播流量。',
    },
)

N[653] = dict(
    expect='ibv_flow_spec_type',
    zh='流引导各协议层匹配器类型标签枚举',
    brief='填入每段 [[ibv_flow_spec]] 头部 `type` 字段的协议层标识，声明紧随其后的 `val`/`mask` 过滤条件匹配的是二层以太网、三层 IPv4 还是四层 TCP/UDP！',
    what=(
        '硬件流规则采用类似 TLV（Type-Length-Value）的可变长串联结构：在一个 [[ibv_flow_attr]] 后面依次拼接 L2（`ETH`）、L3（`IPV4`）、L4（`TCP`/`UDP`）共 `num_of_specs` 个匹配段，每段靠本枚举标明自己的协议层。'
    ),
    life='填入 [[ibv_flow_spec_eth.type]]、[[ibv_flow_spec_ipv4.type]] 与 [[ibv_flow_spec_tcp_udp.type]]。',
    m={
        'IBV_FLOW_SPEC_ETH': '`0x20`：二层以太网帧头匹配段（对应 [[ibv_flow_spec_eth]]）。',
        'IBV_FLOW_SPEC_IPV4': '`0x30`：三层 IPv4 包头匹配段（对应 [[ibv_flow_spec_ipv4]]）。',
        'IBV_FLOW_SPEC_TCP': '`0x40`：四层 TCP 端口匹配段（对应 [[ibv_flow_spec_tcp_udp]]）。',
        'IBV_FLOW_SPEC_UDP': '`0x41`：四层 UDP 端口匹配段（对应 [[ibv_flow_spec_tcp_udp]]）。',
    },
)

N[654] = dict(
    expect='ibv_flow_eth_filter',
    zh='流引导 L2 以太网帧头过滤条件（MAC / EtherType / VLAN）',
    brief='成对作为 [[ibv_flow_spec_eth]] 的 `val`（目标值）和 `mask`（按位掩码）使用，用于在网卡硬件里按目的/源 MAC 地址、以太网类型和 802.1Q VLAN 标签筛选数据包。',
    what=(
        '硬件流表匹配逻辑非常简单：对报文的对应字段执行 `(packet_field & mask) == (val & mask)`；因此把 `mask` 中某字段全置 `0` 即表示“不关心该字段（通配）”，全置 `0xff` 表示精确匹配。'
    ),
    life='内嵌于 [[ibv_flow_spec_eth.val]] 与 [[ibv_flow_spec_eth.mask]] 中。',
    m={
        'dst_mac': '6 字节目的 MAC 地址（网络字节序）。',
        'src_mac': '6 字节源 MAC 地址（网络字节序）。',
        'ether_type': '大端 16 位以太网帧类型字段（例如 IPv4 为 `0x0800`，RoCEv1 为 `0x8915`）。',
        'vlan_tag': '大端 16 位 IEEE 802.1Q VLAN TCI 字段（高 3 位 PCP 优先级 + 1 位 CFI/DEI + 低 12 位 VLAN ID）。',
    },
)

N[655] = dict(
    expect='ibv_flow_spec_eth',
    zh='流引导 L2 以太网匹配段（TLV）',
    brief='封装 `type = IBV_FLOW_SPEC_ETH`、段字节长度 `size` 与一对 [[ibv_flow_eth_filter]]（`val` + `mask`）的二层流过滤描述符。',
    what=(
        '作为 [[ibv_flow_spec]] 联合体的 `eth` 分支，紧跟在 [[ibv_flow_attr]] 后面传递给 `ibv_create_flow()`。'
    ),
    life='作为变长流规则缓冲区的组成部分传给 `ibv_create_flow()`。',
    m={
        'type': '固定填 `IBV_FLOW_SPEC_ETH`（[[ibv_flow_spec_type]]）。',
        'size': '本匹配段的字节长度（`sizeof(struct ibv_flow_spec_eth)`），供驱动按 TLV 步进解析下一段。',
        'val': '期望匹配的二层以太网目标值（[[ibv_flow_eth_filter]]）。',
        'mask': '与 `val` 对应的按位掩码（[[ibv_flow_eth_filter]]，置 1 的比特参与精确比对）。',
    },
)

N[656] = dict(
    expect='ibv_flow_ipv4_filter',
    zh='流引导 L3 IPv4 地址过滤条件',
    brief='成对作为 [[ibv_flow_spec_ipv4]] 的 `val` 和 `mask`，用于在网卡硬件流表中按源 IPv4 地址与目的 IPv4 地址（或网段掩码）筛选流量。',
    what=(
        '在 `mask` 中填 `0xffffffff` 即精确匹配单台主机 IP，填子网掩码即可匹配整个 CIDR 网段。'
    ),
    life='内嵌于 [[ibv_flow_spec_ipv4.val]] 与 [[ibv_flow_spec_ipv4.mask]] 中。',
    m={
        'src_ip': '网络字节序（大端）32 位源 IPv4 地址。',
        'dst_ip': '网络字节序（大端）32 位目的 IPv4 地址。',
    },
)

N[657] = dict(
    expect='ibv_flow_spec_ipv4',
    zh='流引导 L3 IPv4 匹配段（TLV）',
    brief='封装 `type = IBV_FLOW_SPEC_IPV4`、段字节长度 `size` 与一对 [[ibv_flow_ipv4_filter]]（`val` + `mask`）的三层流过滤描述符。',
    what=(
        '作为 [[ibv_flow_spec]] 联合体的 `ipv4` 分支使用。'
    ),
    life='作为变长流规则缓冲区的组成部分传给 `ibv_create_flow()`。',
    m={
        'type': '固定填 `IBV_FLOW_SPEC_IPV4`（[[ibv_flow_spec_type]]）。',
        'size': '本匹配段字节长度（`sizeof(struct ibv_flow_spec_ipv4)`）。',
        'val': '期望匹配的 IPv4 源/目的地址目标值（[[ibv_flow_ipv4_filter]]）。',
        'mask': '与 `val` 对应的按位掩码（[[ibv_flow_ipv4_filter]]）。',
    },
)

N[658] = dict(
    expect='ibv_flow_tcp_udp_filter',
    zh='流引导 L4 TCP/UDP 端口号过滤条件',
    brief='成对作为 [[ibv_flow_spec_tcp_udp]] 的 `val` 和 `mask`，用于在网卡硬件流表中按四层目的端口与源端口筛选 TCP 或 UDP 报文。',
    what=(
        '注意字段顺序为 `dst_port` 在前、`src_port` 在后，均为网络字节序（需 `htons()` 转换）。'
    ),
    life='内嵌于 [[ibv_flow_spec_tcp_udp.val]] 与 [[ibv_flow_spec_tcp_udp.mask]] 中。',
    m={
        'dst_port': '网络字节序 16 位目的端口号。',
        'src_port': '网络字节序 16 位源端口号。',
    },
)

N[659] = dict(
    expect='ibv_flow_spec_tcp_udp',
    zh='流引导 L4 TCP/UDP 匹配段（TLV）',
    brief='封装 `type = IBV_FLOW_SPEC_TCP` 或 `IBV_FLOW_SPEC_UDP`、段长 `size` 与一对 [[ibv_flow_tcp_udp_filter]] 的四层流过滤描述符。',
    what=(
        '作为 [[ibv_flow_spec]] 联合体的 `tcp_udp` 分支使用，通过 `type` 区分匹配 TCP 还是 UDP。'
    ),
    life='作为变长流规则缓冲区的组成部分传给 `ibv_create_flow()`。',
    m={
        'type': '填 `IBV_FLOW_SPEC_TCP` 或 `IBV_FLOW_SPEC_UDP`（[[ibv_flow_spec_type]]）。',
        'size': '本匹配段字节长度（`sizeof(struct ibv_flow_spec_tcp_udp)`）。',
        'val': '期望匹配的源/目的端口号（[[ibv_flow_tcp_udp_filter]]）。',
        'mask': '与 `val` 对应的端口号按位掩码（[[ibv_flow_tcp_udp_filter]]）。',
    },
)

N[660] = dict(
    expect='ibv_flow_spec',
    zh='流引导通用 TLV 匹配段联合体容器',
    brief='把公共 TLV 头部 `hdr(type, size)` 与 L2（[[ibv_flow_spec_eth]]）、L3（[[ibv_flow_spec_ipv4]]）、L4（[[ibv_flow_spec_tcp_udp]]）三种匹配段叠在同一联合体里的通用流规则单元。',
    what=(
        '驱动在遍历一条流规则里的多个匹配段时，先读 `spec->hdr.type` 判断类型，再根据 `spec->hdr.size` 把字节指针向前推进到下一段。'
    ),
    life='拼接在 [[ibv_flow_attr]] 之后的连续内存缓冲区中，在调用 `ibv_create_flow()` 时一次性提交给驱动。',
    m={
        'hdr': '公共 TLV 头部子结构，与下方各协议分支的前两个字段严格重叠。',
        'hdr.type': '当前匹配段的协议类型标签（[[ibv_flow_spec_type]]）。',
        'hdr.size': '当前匹配段占用的总字节数，用于顺序步进到下一段。',
        'eth': '二层以太网帧过滤分支（[[ibv_flow_spec_eth]]）。',
        'ipv4': '三层 IPv4 过滤分支（[[ibv_flow_spec_ipv4]]）。',
        'tcp_udp': '四层 TCP/UDP 端口过滤分支（[[ibv_flow_spec_tcp_udp]]）。',
    },
)

N[663] = dict(
    expect='ibv_flow_attr',
    zh='硬件流引导规则总头部结构',
    brief='传给 [[verbs_context.ibv_create_flow]] 的可变长流规则总头：声明规则类型、优先级、端口号和后接的 [[ibv_flow_spec]] 段数 `num_of_specs`，实际各协议层匹配段紧贴本结构体尾部连续摆放！',
    what=(
        '调用 `ibv_create_flow(qp, flow_attr)` 时，用户通常会定义一个复合结构体把 `ibv_flow_attr` 放在开头，后面紧跟所需的 `ibv_flow_spec_eth` / `ipv4` / `tcp_udp`，并把总字节数写进 `size` 字段。'
    ),
    life='在调用 `ibv_create_flow()` 时临时构造并传入。',
    m={
        'comp_mask': '向前兼容扩展位掩码（标准用法填 `0`）。',
        'type': '流规则类型（[[ibv_flow_attr_type]]：`NORMAL` / `ALL_DEFAULT` / `MC_DEFAULT`）。',
        'size': '整条规则的总字节大小（包含本头部以及尾随全部 `num_of_specs` 个匹配段的总和）。',
        'priority': '硬件流表匹配优先级（数值越小通常优先级越高）。',
        'num_of_specs': '紧随本结构体之后连续摆放的 [[ibv_flow_spec]] 过滤段数量。',
        'port': '规则生效的本机 1-based 物理端口号。',
        'flags': '流行为标志位掩码（组合 [[ibv_flow_flags]]）。',
    },
)

N[664] = dict(
    expect='ibv_flow',
    zh='已生效硬件流引导规则句柄',
    brief='由 [[verbs_context.ibv_create_flow]] 成功向网卡硬件下发一条 Flow Steering 规则后返回的句柄，持有它即可在不再需要时调用 `ibv_destroy_flow()` 撤销该硬件流表项。',
    what=(
        '代表网卡内部已安装的一条活跃流引导规则，销毁所属 QP 前需先销毁挂载在其上的 `ibv_flow`。'
    ),
    life='由 `ibv_create_flow()` 分配，直至调用 `ibv_destroy_flow()` 销毁释放。',
    m={
        'comp_mask': '兼容性扩展位掩码。',
        'context': '所属网卡设备上下文 [[ibv_context]]。',
        'handle': '内核 uverbs 分配的 32 位流表项对象句柄。',
    },
)


# ==============================================================================
# 第五部分：设备对象、上下文虚函数表（向上生长 ABI 技巧）与增强连接建立 ECE（9 个类型）
# ==============================================================================

N[665] = dict(
    expect='ibv_device_ops',
    zh='RDMA 设备级旧版上下文分配回调表',
    brief='内嵌于 [[ibv_device.ops]] 中的传统（非扩展）厂商驱动回调函数表，包含 `alloc_context` 和 `free_context`；在扩展版 [[verbs_device]] 架构中 `alloc_context` 会置空作为版本识别标志！',
    what=(
        '观察 `ibvcore.h:1049` 的 `verbs_get_device()` 内联函数可以看到一个小巧的 ABI 判别技巧：\n'
        '若 `dev->ops.alloc_context != NULL`，说明是传统单层 `ibv_device`；若为 `NULL`，则说明该设备其实被包裹在扩展版 [[verbs_device]] 里，改走 `init_context`/`uninit_context`！'
    ),
    life='作为 [[ibv_device.ops]] 内嵌成员由底层厂商驱动（如 `mlx5`）初始化。',
    m={
        'alloc_context': '旧版驱动分配并打开设备上下文的函数指针（新扩展驱动置 `NULL`，改用 [[verbs_device.init_context]]）。',
        'free_context': '旧版驱动销毁释放设备上下文的函数指针。',
    },
)

N[666] = dict(
    expect='匿名枚举@ibvcore.h:891',
    zh='RDMA sysfs 设备名称与路径最大长度常量',
    brief='定义 [[ibv_device]] 中设备名缓冲（`64` 字节）与 `/sys` 路径缓冲（`256` 字节）的固定数组长度常量。',
    what=(
        '分别用于限定 `ibv_device.name`/`dev_name` 与 `dev_path`/`ibdev_path` 四个字符数组的大小，保持与 `libibverbs` 二进制布局严格一致。'
    ),
    life='编译期常量，用于 [[ibv_device]] 字段数组维度。',
    m={
        'IBV_SYSFS_NAME_MAX': '`64`：内核设备名与 uverbs 名称字符数组最大长度。',
        'IBV_SYSFS_PATH_MAX': '`256`：Linux sysfs 路径字符数组最大长度。',
    },
)

N[667] = dict(
    expect='ibv_device',
    zh='RDMA 网卡硬件设备描述节点（枚举列表项）',
    key=True,
    brief='调用 `ibv_get_device_list()` 返回的本机每一块 RDMA 网卡描述符，包含网卡名（如 `"mlx5_0"`）、uverbs 节点名和 `/sys/class/infiniband/...` 路径，是 C12 `ncclIbInitDevices()` 筛选 [[env:NCCL_IB_HCA]] 与计算 PCIe 拓扑路径的起点！',
    what=(
        'NCCL 初始化 IB 传输层时，先调 `wrap_ibv_get_device_list(&num)` 拿到所有 `ibv_device*` 指针数组：\n'
        '1. 用 `dev->name`（如 `"mlx5_0"`）与 [[env:NCCL_IB_HCA]] 规则列表做匹配过滤；\n'
        '2. 顺着 `dev->ibdev_path`（`/sys/class/infiniband/mlx5_0`）解析出真实 PCIe 路径，交给 C03 拓扑图定位这张网卡离哪颗 GPU 最近；\n'
        '3. 确认命中后调用 `ibv_open_device(dev)` 打开它，获得可操作的 [[ibv_context]]！'
    ),
    life='由 `ibv_get_device_list()` 批量分配，在 `ibv_free_device_list()` 释放列表（已打开的 [[ibv_context.device]] 保持有效直至关闭上下文）。',
    m={
        'ops': '设备级上下文生命周期回调（[[ibv_device_ops]]）。',
        'node_type': '硬件节点类型（[[ibv_node_type]]，通常为 `IBV_NODE_CA`）。',
        'transport_type': '底层传输协议族（[[ibv_transport_type]]，IB 与 RoCE 均为 `IBV_TRANSPORT_IB`）。',
        'name': '长度为 `64` 的内核 IB 设备名（如 `"mlx5_0"`，也是 [[env:NCCL_IB_HCA]] 过滤与日志打印的主名称）。',
        'dev_name': '长度为 `64` 的 uverbs 字符设备名（如 `"uverbs0"`，对应 `/dev/infiniband/uverbs0`）。',
        'dev_path': '长度为 `256` 的 sysfs `infiniband_verbs` 类设备路径。',
        'ibdev_path': '长度为 `256` 的 sysfs `infiniband` 类设备路径（如 `"/sys/class/infiniband/mlx5_0"`，NCCL 借此读取 PCIe 路径、速率与 GID 信息）。',
    },
)

N[668] = dict(
    expect='verbs_device',
    zh='RDMA 扩展设备对象包装（向下生长扩展 ABI）',
    brief='把经典 [[ibv_device]] 放在偏移 0 的扩展设备结构体，支持新一代厂商驱动自定义上下文大小 `size_of_context` 与 `init_context`/`uninit_context` 初始化钩子。',
    what=(
        '因为 `device` 位于结构体首偏移，且把 `device.ops.alloc_context` 置 `NULL` 作为识别标志，老代码仍可安全地把它当成 `struct ibv_device*` 传递，新代码则用 `verbs_get_device()` 借助 `container_of` 还原出完整的 `verbs_device*`！'
    ),
    life='由 `libibverbs` 底层 provider 驱动内部维护。',
    m={
        'device': '内嵌的标准 [[ibv_device]]（必须位于首偏移，供向下兼容强制类型转换）。',
        'sz': '本 `verbs_device` 实际结构体字节大小，用于向后兼容字段探测。',
        'size_of_context': '驱动为该设备分配扩展上下文（含 [[verbs_context]] 及驱动私有区）所需的字节大小。',
        'init_context': '新版厂商驱动初始化已分配 `ibv_context` 内存的函数指针。',
        'uninit_context': '新版厂商驱动反初始化 `ibv_context` 的函数指针。',
    },
)

N[669] = dict(
    expect='ibv_context_ops',
    zh='RDMA 设备上下文核心虚函数表（32 项，用户态零切换快路径核心！）',
    key=True,
    brief='内嵌在 [[ibv_context.ops]] 中的 32 个 Verbs 核心操作函数指针表——其中 `post_send`、`post_recv`、`poll_cq` 等热路径函数直接指向网卡厂商用户态驱动（如 `libmlx5`），实现绕过 Linux 内核的纳秒级门铃发包与轮询！',
    what=(
        '理解 `ibv_context_ops` 就能看透 RDMA “Kernel Bypass（内核旁路）”的本质：\n'
        '- **控制面函数（`alloc_pd` / `reg_mr` / `create_qp` / `modify_qp` 等）**：内部会通过 [[ibv_context.cmd_fd]] 陷入内核 `ib_uverbs` 做权限校验、锁页与硬件资源分配；\n'
        '- **数据面热路径函数（`post_send` / `post_recv` / `poll_cq`）**：就像 `ibvcore.h:1055` 的内联 `ibv_post_send()` 一样，直接调 `qp->context->ops.post_send(...)` 跳进 `mlx5` 用户态库，往映射好的 BlueFlame/Doorbell 寄存器写一笔就完成发包，**全程零系统调用**！'
    ),
    life='在 `ibv_open_device()` 打开网卡时由底层厂商 provider 驱动填满，随 [[ibv_context]] 全程只读调用。',
    sections={
        'query_device': '设备查询、保护域 PD 与内存注册 MR/MW（10 项）',
        'create_cq': '完成队列 CQ 与共享接收队列 SRQ 操作（11 项）',
        'create_qp': '队列对 QP 建链、热路径收发、AH、组播与异步事件（11 项）',
    },
    m={
        'query_device': '查询网卡硬件属性 [[ibv_device_attr]]。',
        'query_port': '查询指定物理端口属性 [[ibv_port_attr]]。',
        'alloc_pd': '分配新的保护域 [[ibv_pd]]。',
        'dealloc_pd': '销毁释放保护域 [[ibv_pd]]。',
        'reg_mr': '向网卡注册内存区域并返回 [[ibv_mr]]（生成 `lkey`/`rkey`）。',
        'rereg_mr': '原地重注册修改既有 [[ibv_mr]] 的地址、PD 或权限。',
        'dereg_mr': '注销 [[ibv_mr]] 并解除物理内存锁定。',
        'alloc_mw': '分配内存窗口 [[ibv_mw]]。',
        'bind_mw': '将 Type 1 内存窗口绑定到指定 MR 区间（[[ibv_mw_bind]]）。',
        'dealloc_mw': '销毁内存窗口 [[ibv_mw]]。',
        'create_cq': '创建完成队列 [[ibv_cq]]（指定容量 `cqe` 与可选中断通道/向量）。',
        'poll_cq': '数据面热路径：用户态无系统调用轮询 CQ 批量捞取 [[ibv_wc]] 完成签收单！',
        'req_notify_cq': '为中断模式武装（Arm）CQ 完成事件通知（`solicited_only` 控制是否仅响应 Solicited 包）。',
        'cq_event': '底层驱动在收到 CQ 中断事件后的内部回调钩子。',
        'resize_cq': '动态调整已有 CQ 的最大容量 `cqe`。',
        'destroy_cq': '销毁完成队列 [[ibv_cq]]。',
        'create_srq': '创建共享接收队列 [[ibv_srq]]。',
        'modify_srq': '动态修改 SRQ 容量或低水位阈值。',
        'query_srq': '查询 SRQ 当前属性 [[ibv_srq_attr]]。',
        'destroy_srq': '销毁共享接收队列 [[ibv_srq]]。',
        'post_srq_recv': '数据面热路径：向共享接收队列批量投递 [[ibv_recv_wr]]。',
        'create_qp': '创建队列对 [[ibv_qp]]（传入 [[ibv_qp_init_attr]]）。',
        'query_qp': '回读 QP 当前状态与完整属性 [[ibv_qp_attr]]。',
        'modify_qp': '推进 QP 状态机（`INIT→RTR→RTS`）与修改传输参数（[[ibv_qp_attr]]）。',
        'destroy_qp': '销毁队列对 [[ibv_qp]]。',
        'post_send': '数据面热路径：用户态零系统调用批量投递 [[ibv_send_wr]] 并敲响网卡门铃发包！',
        'post_recv': '数据面热路径：用户态零系统调用向 QP 接收队列批量投递 [[ibv_recv_wr]]！',
        'create_ah': '创建 UD 地址句柄 [[ibv_ah]]。',
        'destroy_ah': '销毁地址句柄 [[ibv_ah]]。',
        'attach_mcast': '将 UD QP 加入指定硬件组播组（`gid` + `lid`）。',
        'detach_mcast': '将 UD QP 移出指定组播组。',
        'async_event': '驱动层收到异步事件 [[ibv_async_event]] 时的内部处理钩子。',
    },
)

N[670] = dict(
    expect='ibv_context',
    zh='RDMA 已打开网卡设备上下文句柄（所有 Verbs 资源的根）',
    key=True,
    brief='调用 `ibv_open_device(dev)` 后返回的打开网卡句柄，保存在 C12 [[ncclIbDev.context]] 中——它是创建 PD、CQ、QP、注册 MR 和监听异步事件的总入口，并借 `abi_compat` 魔数支持向上回溯到扩展版 [[verbs_context]]！',
    what=(
        '一个进程打开每块物理 HCA 网卡后就会持有一个 `ibv_context`：\n'
        '- 控制面通过 `cmd_fd` 与内核 `/dev/infiniband/uverbsX` 对话；\n'
        '- 异常监控通过 `async_fd` 供 C12 `ncclIbAsyncThread` 阻塞监听端口断开与 QP 致命错误；\n'
        '- 热路径通过内嵌的 `ops`（[[ibv_context_ops]]）直接调用用户态网卡驱动；\n'
        '- 当 `abi_compat == __VERBS_ABI_IS_EXTENDED`（即 `(void*)-1`）时，`verbs_get_ctx()` 会把指针**向低地址回退**，取出紧贴在它前面的扩展虚函数表 [[verbs_context]]！'
    ),
    life='在 `ncclIbInitDevices()` 中由 `ibv_open_device()` 创建并长期保存在 C12 [[ncclIbDev.context]] 中，直到进程退出或设备引用归零经 `ibv_close_device()` 关闭。',
    m={
        'device': '回指创建本上下文的网卡设备描述 [[ibv_device]]。',
        'ops': '内嵌的 32 项核心 Verbs 虚函数表（[[ibv_context_ops]]）。',
        'cmd_fd': '打开 `/dev/infiniband/uverbsX` 获得的内核控制命令文件描述符（承载所有控制面 `write`/`ioctl` 请求）。',
        'async_fd': '用于读取异步硬件/队列事件（[[ibv_async_event]]）的文件描述符，可供 `poll()`/`ibv_get_async_event()` 监听。',
        'num_comp_vectors': '该 HCA 支持的 MSI-X 完成中断向量数（供 `create_cq` 绑定不同 CPU 核心的中断亲和性）。',
        'mutex': '保护上下文内部共享状态的 POSIX 互斥锁。',
        'abi_compat': 'ABI 扩展识别哨兵指针：若等于 `__VERBS_ABI_IS_EXTENDED`（`(uint8_t*)NULL - 1`），说明本 `ibv_context` 其实是 [[verbs_context]] 的末尾成员，可安全向上回溯调用扩展虚函数！',
    },
)

N[671] = dict(
    expect='verbs_context_mask',
    zh='扩展上下文支持特性位掩码枚举',
    brief='标识扩展版 [[verbs_context]] 支持的各大子系统特性位（XRC 域、扩展 SRQ、扩展 QP 及实验特性位）。',
    what=(
        '配合 [[verbs_context]] 使用的特性标记枚举，用于快速标识当前 provider 驱动实现了哪几组扩展 Verbs 能力。'
    ),
    life='作为 `libibverbs` 扩展上下文能力位常量使用。',
    m={
        'VERBS_CONTEXT_XRCD': 'bit 0（`0x01`）：支持 XRC 扩展可靠连接域操作。',
        'VERBS_CONTEXT_SRQ': 'bit 1（`0x02`）：支持扩展 SRQ 操作（`create_srq_ex` / `get_srq_num`）。',
        'VERBS_CONTEXT_QP': 'bit 2（`0x04`）：支持扩展 QP 操作（`create_qp_ex` / `open_qp`）。',
        'VERBS_CONTEXT_RESERVED': 'bit 3（`0x08`）：保留位起点。',
        'VERBS_CONTEXT_EXP': 'bit 62（`0x4000000000000000`）：标识支持 Mellanox 实验扩展接口（Experimental Verbs）。',
    },
)

N[672] = dict(
    expect='verbs_context',
    zh='RDMA 扩展上下文虚函数表（巧妙的“向上生长”向后兼容 ABI！）',
    key=True,
    brief='`libibverbs` 最著名的二进制兼容设计——把标准 [[ibv_context]] 固定放在结构体**最后一个字段**，所有新加的扩展函数指针（如 `query_port`、`query_device_ex`、`create_qp_ex`、`ibv_create_flow`）都往**低地址方向“向上生长”**！',
    what=(
        '为什么不把新函数加在 `ibv_context` 后面，而是奇怪地加在它**前面**？\n'
        '因为很多外部厂商驱动（以及历史老程序）已经把 `struct ibv_context` 作为基类嵌在了自己私有结构体的末尾或按固定偏移使用！如果直接加长 `ibv_context` 尾部就会撞坏驱动私有字段。\n'
        '于是 `libibverbs` 发明了“**向上生长（grows up）**”技巧：\n'
        '- `context` 永远排在最后，`sz` 紧贴在它前面记录整个 `verbs_context` 的实际字节数；\n'
        '- 每次 `libibverbs` 新增扩展回调（比如支持扩展速率的 `query_port`，供末尾 `ibv_query_port_ex()` 调用！），就往结构体最顶部继续加字段；\n'
        '- 运行时通过 `verbs_get_ctx_op(ctx, op)` 检查 `ctx->abi_compat == __VERBS_ABI_IS_EXTENDED` 且 `vctx->sz` 够大，就能在不破坏任何老二进制的前提下安全调用新版扩展接口！'
    ),
    life='由支持扩展 Verbs 的厂商驱动在 `ibv_open_device()` 时与 `ibv_context` 一体分配，通过 `verbs_get_ctx()` 按需访问。',
    m={
        'query_port': '扩展版端口查询函数指针（带 `port_attr_len` 参数，被 `ibv_query_port_ex()` 调用以安全回填含 `active_speed_ex` 的新版 [[ibv_port_attr]]！）。',
        '_reserved': '25 个预留函数指针槽位数组，确保字段偏移与上游 `rdma-core` 头文件二进制布局严格对齐。',
        'priv': '指向 `libibverbs` 内部私有扩展数据（`verbs_ex_private*`）。',
        'query_device_ex': '扩展版设备能力查询函数指针（支持查询时间戳、ODP、PCI 原子等扩展设备属性）。',
        'ibv_destroy_flow': '销毁硬件流引导规则 [[ibv_flow]] 的函数指针。',
        'ABI_placeholder2': '历史 ABI 占位函数指针 2（不可调用，仅为保持旧版 `rdma-core` 二进制偏移兼容保留）。',
        'ibv_create_flow': '向 QP 下发硬件流引导规则（[[ibv_flow_attr]]）并返回 [[ibv_flow]] 的函数指针。',
        'ABI_placeholder1': '历史 ABI 占位函数指针 1（仅为保持旧版二进制偏移兼容保留）。',
        'open_qp': '跨进程打开共享 XRC 目标 QP（[[ibv_qp_open_attr]]）的函数指针。',
        'create_qp_ex': '创建扩展 QP（[[ibv_qp_init_attr_ex]]）的函数指针。',
        'get_srq_num': '查询 XRC SRQ 硬件编号（`srq_num`）的函数指针。',
        'create_srq_ex': '创建扩展 SRQ（[[ibv_srq_init_attr_ex]]）的函数指针。',
        'open_xrcd': '打开或创建 XRC 共享域（[[ibv_xrcd_init_attr]]）的函数指针。',
        'close_xrcd': '关闭并释放 XRC 共享域 [[ibv_xrcd]] 的函数指针。',
        '_ABI_placeholder3': '64 位历史 ABI 填充字段，保证后续 `sz` 与 `context` 偏移与上游 `libibverbs` 完全一致。',
        'sz': '整个 `verbs_context` 实际分配的字节大小（必须紧贴在 `context` 之前！供 `verbs_get_ctx_op` 校验某顶层新字段是否存在）。',
        'context': '内嵌的标准 [[ibv_context]]（必须位于结构体**最末尾**，其 `abi_compat` 置为 `__VERBS_ABI_IS_EXTENDED`）。',
    },
)

N[673] = dict(
    expect='ibv_ece',
    zh='RDMA 增强连接建立协商描述符（Enhanced Connection Establishment）',
    key=True,
    brief='C12 `net_ib` 在开启 [[env:NCCL_IB_ECE_ENABLE]] 时用来在两张网卡之间“自动协商厂商私有加速特性”的轻量结构：本端通过 `ibv_query_qp_data_in_order` / `ibv_set_ece` / `ibv_query_ece` 与对端交换 `vendor_id` 和能力位图 `options`，双方共同支持才启用高级硬件优化！',
    what=(
        '现代高速网卡（如 NVIDIA ConnectX-7 / BlueField-3）不断推出新硬件特性，但如果集群里混插了不同代际甚至不同厂商的网卡，硬开新特性会导致建连失败。\n'
        'ECE（Enhanced Connection Establishment）就是为解决这个问题而生的握手机制：\n'
        '1. 建连前，发送端先调 `ibv_query_ece(qp, &ece)` 问本卡“你支持哪些私有加速选项？”，把拿到的 `ibv_ece` 塞进 C12 [[ncclIbQpInfo]] 发给接收端；\n'
        '2. 接收端调 `ibv_set_ece(qp, &remote_ece)` 让本地驱动取双方能力交集并回写实际生效的 `ece`，再把回执发回发送端；\n'
        '3. 发送端再调一次 `ibv_set_ece(qp, &reply_ece)` 锁死最终协商结果，彻底实现异构集群零风险自动启用硬件加速！'
    ),
    life='内嵌于 C12 [[ncclIbQpInfo]]（在 QP 建连握手消息中往返交换），受 [[env:NCCL_IB_ECE_ENABLE]] 控制开关。',
    m={
        'vendor_id': '网卡厂商的 24 位 IEEE OUI 唯一标识（用于在异构网络中确认两端是否为同厂商网卡，不同厂商时安全回退关闭私有特性）。',
        'options': '厂商私有 32 位特性位图：查询时表示本卡支持或请求启用的加速选项，设置后回填双方交集下实际生效的选项。',
        'comp_mask': '向前兼容扩展位掩码（当前标准用法置 `0`）。',
    },
)
