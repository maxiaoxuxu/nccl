# -*- coding: utf-8 -*-
"""b22_doca_1：第 23 章（DOCA GPUNetIO 公共与主机接口头上半：src/transport/gdaki/doca-gpunetio/include/
下 7 个头文件，共 57 个类型、406 个成员键，覆盖 GPU 直驱 MLX5 WQE/CQE 段布局、设备侧 QP/CQ 结构体、
DOCA 错误码、高层一键建链包、DOCA Verbs 枚举以及 MLX5 PRM CQ 创建位域）。
严格对照 NCCL 2.28.9 源码与 C16 GIN_GDAKI 后端逐项核实编写。"""

CHAPTER_INTRO = {
    'C23': (
        '在第 16 章（C16 `b14_gin`）中，我们认识了 NCCL 2.28 引入的革命性特性 **GIN（GPU-Initiated Networking）**，其中性能最极限的后端就是 **GDAKI（GPU Direct Async Kernel-Initiated）**：'
        '它彻底绕过 CPU Proxy 线程，让正在跑集合通信的 **GPU SM 核函数自己组装 ConnectX 网卡硬件指令（WQE），直接敲响网卡门铃寄存器（Doorbell / BlueFlame），并在显存里直接轮询完成条目（CQE）**！\n'
        '而实现这一切的底层引擎，正是内嵌在 `src/transport/gdaki/doca-gpunetio/` 里的轻量化 **NVIDIA DOCA GPUNetIO** 库。\n\n'
        '全章分为上下两半（上半 `include/` 7 个公共/主机头，下半 `src/` 13 个内部实现与动态包装文件，其中 5 个与 C20/C21 同构的基础结构通过副本继承自动关联）：\n'
        '1. **GPU 硬件指令字典（`doca_gpunetio_verbs_def.h`）**：定义 ConnectX MLX5 网卡的底层操作码（RDMA Write / Atomic / Core-Direct WAIT）、WQE 控制/远端地址/数据/原子段、64 字节 CQE 与错误 CQE 二进制布局，以及执行范围、内存位置和 NIC 驱动方式（[[env:NCCL_GIN_GDAKI_NIC_HANDLER]]）等枚举；\n'
        '2. **GPU 核函数直操队列（`doca_gpunetio_verbs_dev.h`）**：C16 [[ncclGinGdakiGPUContext]] 在显存里直接握着的核心对象——64 字节通用 [[doca_gpu_dev_verbs_wqe]]、设备侧完成队列 [[doca_gpu_dev_verbs_cq]] 与 30 成员设备侧发送队列 [[doca_gpu_dev_verbs_qp]]；\n'
        '3. **Host 控制面与高层一键建链（`doca_error.h` / `doca_gpunetio.h` / `doca_gpunetio_high_level.h`）**：C16 [[gdaki_context]] 在主机端调用的高层助手，用 [[doca_gpu_verbs_qp_hl]] 与双 QP 组合 [[doca_gpu_verbs_qp_group_hl]] 一键打通 GPU 显存 UMEM（DMA-BUF / PeerMem）、Doorbell Record、UAR 门铃页映射及 CPU 侧异常诊断（[[doca_gpu_verbs_qp_error_info]]）；\n'
        '4. **DOCA Verbs 与 MLX5 PRM 硬件命令层（`doca_verbs.h` / `mlx5_prm.h`）**：绕开标准 `libibverbs` 的限制，借助 `mlx5dv_devx` 直接向 ConnectX 固件下发底层 PRM 命令（如 [[mlx5_ifc_create_cq_in_bits]] / [[mlx5_ifc_cqc_bits]]）把 WQE/CQE 环形缓冲放进 GPU 显存并分配专用 Non-Cache / BlueFlame 门铃页！'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：doca_gpunetio_verbs_def.h — MLX5 硬件操作码、策略枚举与原始段布局（25 个类型）
# ==============================================================================

N[1170] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:137',
    zh='ConnectX MLX5 硬件发送 WQE 操作码枚举（22 项）',
    key=True,
    brief='直接写入硬件 WQE 控制段 [[doca_gpunetio_ib_mlx5_wqe_ctrl_seg.opmod_idx_opcode]] 低 8 位的 ConnectX 网卡原生指令码！GPU 核函数发跨机数据靠 `RDMA_WRITE` / `ATOMIC_FA`，做硬件级队列栅栏同步靠 `WAIT`！',
    what=(
        '普通 CPU 走 `libibverbs` 时只需要传抽象的 [[ibv_wr_opcode]]，由 `libmlx5` 驱动帮着翻译成硬件指令码；而 GDAKI 是由 **GPU 核函数亲手填 64 字节硬件 WQE**，所以必须把 ConnectX 芯片手册（PRM）规定的原始 8 位操作码直接写进控制段！\n'
        '在 NCCL GDAKI 中最核心的四条硬件指令是：`RDMA_WRITE`（`0x08`，写远端数据/信号）、`RDMA_WRITE_IMM`（`0x09`）、`ATOMIC_FA`（`0x12`，远端原子加实现跨机 Signal 计数器！）以及 `WAIT`（`0x0f`，让网卡硬件原地等待伴随 QP 的 CQE 到达，实现 Core-Direct 硬件级同步）。'
    ),
    life='编入 WQE 控制段 `opmod_idx_opcode` 低 8 位，由 ConnectX 网卡发送引擎硬件解码执行。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_NOP': '`0x00`：空操作（No-Op，用于填充环尾空洞或触发纯同步 CQE）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_SEND_INVAL': '`0x01`：带远端 RKey 失效的双边发送（Send with Invalidate）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_RDMA_WRITE': '`0x08`：单边 RDMA 写（GDAKI GPU 直发张量与控制信号的主力指令！）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_RDMA_WRITE_IMM': '`0x09`：带 32 位立即数的单边 RDMA 写。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_SEND': '`0x0a`：双边 Send 发送。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_SEND_IMM': '`0x0b`：带立即数的双边 Send 发送。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_TSO': '`0x0e`：TCP/以太网大包硬件分段卸载（TSO）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_RDMA_READ': '`0x10`：单边 RDMA 读。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_ATOMIC_CS': '`0x11`：远端 64 位原子比较并交换（Compare-and-Swap）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_ATOMIC_FA': '`0x12`：远端 64 位原子加（Fetch-and-Add，GDAKI 跨机信号增量主力指令！）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_ATOMIC_MASKED_CS': '`0x14`：带位掩码的扩展原子 CAS。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_ATOMIC_MASKED_FA': '`0x15`：带位掩码的扩展原子 FAA。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_FMR': '`0x19`：快速内存区域（FMR）映射指令。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_LOCAL_INVAL': '`0x1b`：本地 MKey 失效指令。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_WAIT': '`0x0f`：Core-Direct 硬件等待指令（配合 [[doca_gpu_dev_verbs_wqe_wait_seg]]，阻塞当前 QP 直到指定 CQ 到达目标完成序号）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_CONFIG_CMD': '`0x1f`：硬件配置命令操作码。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_SET_PSV': '`0x20`：设置保护签名值（PSV，T10-DIF 数据完整性用）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_DUMP': '`0x23`：硬件转储/调试 WQE 操作码。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_UMR': '`0x25`：用户态内存注册（UMR，动态拼接非连续 MKey）。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_TAG_MATCHING': '`0x28`：硬件标签匹配（Tag Matching）控制指令。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_FLOW_TBL_ACCESS': '`0x2c`：硬件流表访问指令。',
        'DOCA_GPUNETIO_IB_MLX5_OPCODE_MMO': '`0x2f`：网卡内存搬运/加密/压缩卸载引擎指令（Memory-to-Memory Offload）。',
    },
)

N[1171] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:162',
    zh='MLX5 WQE 控制段完成事件（CE）策略编码',
    brief='编码在 WQE 控制段 `fm_ce_se` 字节 bit[3:2] 中的 2 位完成生成模式：决定网卡执行完本条 WQE 后是“仅出错才写 CQE”还是“始终写 CQE 通知 GPU”！',
    what=(
        'GPU 核函数高频发包时，如果每条小 RDMA Write 都生成一条 64 字节 CQE 会浪费 PCIe 带宽；因此可以只在关键里程碑或批量尾包上设 `CQE_ALWAYS`（`0x2`），其余中间包设 `CQE_ON_CQE_ERROR`（`0x0`，正常静默、出错才报错误 CQE）！'
    ),
    life='左移 2 位组合进 [[doca_gpu_dev_verbs_wqe_ctrl_flags]] 与 `fm_ce_se`。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CE_CQE_ON_CQE_ERROR': '`0x0`：静默模式——正常完成不产生 CQE，仅发生传输错误时才写入错误 CQE。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CE_CQE_ON_FIRST_CQE_ERROR': '`0x1`：仅在遇到首个错误时生成 CQE。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CE_CQE_ALWAYS': '`0x2`：无论成功与否都强制向 CQ 写入一条 CQE（对应 Verbs `IBV_SEND_SIGNALED`）。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CE_CQE_AND_EQE': '`0x3`：既写入 CQE，也触发事件队列条目（EQE）中断通知。',
    },
)

N[1172] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:169',
    zh='MLX5 WQE 控制段内存栅栏（FM）模式编码',
    brief='编码在 WQE 控制段 `fm_ce_se` 字节高 3 位（bit[7:5]）中的硬件保序栅栏模式，确保前序 RDMA Read/Atomic/Wait 完成后网卡才发出下一条指令！',
    what=(
        '网卡内部为了最大化吞吐，可能会乱序并行发出多条 WQE；当 GPU 需要“先读完数据或等完信号，再发下一步写”时，就在下一条 WQE 里打上对应的 Fence Mode（FM）位。'
    ),
    life='左移 5 位组合进 [[doca_gpu_dev_verbs_wqe_ctrl_flags]] 与 `fm_ce_se`。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FM_NO_FENCE': '`0x0`：无栅栏限制，网卡可全速流水线发射。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FM_INITIATOR_SMALL_FENCE': '`0x1`：轻量发起端栅栏，保证本端前序小型发起操作有序落盘。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FM_FENCE': '`0x2`：标准 RDMA 栅栏（等待前序 RDMA Read / Atomic 全部完成）。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FM_STRONG_ORDERING': '`0x3`：强序模式（Strong Ordering），严格序列化此前所有在途操作。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FM_FENCE_AND_INITIATOR_SMALL_FENCE': '`0x4`：同时启用标准 Fence 与发起端小栅栏。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FM_CUSTOM': '`0x100`：软件标记常量，表示跳过预设模式并直接使用调用方自定义栅栏位。',
    },
)

N[1173] = dict(
    expect='doca_gpu_dev_verbs_wqe_ctrl_flags',
    zh='MLX5 WQE 控制段 fm_ce_se 预移位组合标志枚举',
    brief='把 CE（完成事件）、SE（Solicited 事件）与 FM（栅栏模式）预先移位到 `fm_ce_se` 字节精确比特位置的实用掩码集合，GPU 核函数可直接按位或（OR）写入 [[doca_gpu_dev_verbs_wqe_ctrl_seg.fm_ce_se]]！',
    what=(
        'ConnectX 控制段的第 11 字节 `fm_ce_se` 按位布局为：`bit[7:5]` = Fence Mode，`bit[3:2]` = Completion Event，`bit[1]` = Solicited Event。本枚举把移位常量打包好，杜绝设备端手算移位出错。'
    ),
    life='在 GPU 设备侧构造 WQE 控制段时按位组合填入 `fm_ce_se`。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CQ_UPDATE': '`0x08`（`CE_CQE_ALWAYS` 移至 bit[3:2]）：要求完成后务必写入 CQE。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CQ_ERROR_UPDATE': '`0x00`：仅出错时写入 CQE。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_CQ_FIRST_CQE_ERROR': '`0x04`：仅首个错误写入 CQE。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_SOLICITED': '`0x02`（bit 1）：置位 Solicited Event 标记以触发对端中断唤醒。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_FENCE': '`0x80`（`FM_FENCE_AND_INITIATOR_SMALL_FENCE` 移至 bit[7:5]）：启用完整 Fence 栅栏。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_INITIATOR_SMALL_FENCE': '`0x20`：启用发起端小栅栏。',
        'DOCA_GPUNETIO_IB_MLX5_WQE_CTRL_STRONG_ORDERING': '`0x60`：启用强序栅栏。',
    },
)

N[1174] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:196',
    zh='MLX5 QP Doorbell Record（DBR）双槽位下标枚举',
    brief='每个 ConnectX QP 的 Doorbell Record 占连续 8 字节（两个大端 32 位整型 `__be32[2]`）：下标 `0` 存接收队列计数（RCV），下标 `1` 存发送队列计数（SND）！',
    what=(
        'GPU 核函数把新 WQE 写进 SQ 环后，必须先把最新的 `sq_wqe_pi` 写入 `sq_dbrec[DOCA_GPUNETIO_IB_MLX5_SND_DBR]`（内存里的门铃记录，防止门铃寄存器写丢失后硬件重读校正），再敲响 UAR 硬件门铃寄存器 `sq_db`！'
    ),
    life='作为数组下标索引 [[doca_gpu_dev_verbs_qp.sq_dbrec]] / `rq_dbrec`。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_RCV_DBR': '`0`：接收队列（RQ）Doorbell Record 32 位槽位下标。',
        'DOCA_GPUNETIO_IB_MLX5_SND_DBR': '`1`：发送队列（SQ）Doorbell Record 32 位槽位下标。',
    },
)

N[1175] = dict(
    expect='doca_gpu_dev_verbs_mem_type',
    zh='GPUNetIO 队列环形缓冲所在内存位置枚举',
    brief='指示设备侧 WQE 环、CQE 环与 DBR 分配在 GPU 显存还是 Host 内存中（保存在 [[doca_gpu_dev_verbs_cq.mem_type]] 与 [[doca_gpu_dev_verbs_qp.mem_type]]），决定核函数采用哪种内存屏障与访问策略！',
    what=(
        '如果 WQE/CQE 环放在 GPU 显存（`GPU`），GPU 线程读写极快、NIC 通过 GPUDirect PCIe/C2C 拉取；如果放在 Host 内存（`HOST`），在 CPU Proxy 模式或特定 PCIe 拓扑下能免去跨 PCIe 读显存。设 `AUTO` 由库自动择优。'
    ),
    life='保存在 [[doca_gpu_dev_verbs_qp.mem_type]] 与 [[doca_gpu_dev_verbs_cq.mem_type]] 中。',
    m={
        'DOCA_GPUNETIO_VERBS_MEM_TYPE_AUTO': '`0`：由 DOCA GPUNetIO 按硬件拓扑自动选择性能最优的内存位置。',
        'DOCA_GPUNETIO_VERBS_MEM_TYPE_HOST': '`1`：将队列缓冲分配在主机系统内存（Host Pinned Memory）中。',
        'DOCA_GPUNETIO_VERBS_MEM_TYPE_GPU': '`2`：将队列缓冲分配在 GPU 显存中（GDAKI 默认高性能模式）。',
        'DOCA_GPUNETIO_VERBS_MEM_TYPE_MAX': '`INT_MAX`：枚举上限哨兵值。',
    },
)

N[1176] = dict(
    expect='doca_gpu_dev_verbs_qp_type',
    zh='GPUNetIO 设备侧 QP 队列方向枚举',
    brief='标识 GPUNetIO 设备侧直操队列目前支持的子队列类型（当前版本聚焦单边发送队列 SQ）。',
    what=(
        'GDAKI 的核心通信原语（Put / Signal / Atomic）全部是单边操作，只需要向发送队列 SQ 写 WQE 并轮询 `cq_sq`，因此目前仅定义了 `DOCA_GPUNETIO_VERBS_QP_SQ`。'
    ),
    life='作为设备侧辅助函数参数常量。',
    m={
        'DOCA_GPUNETIO_VERBS_QP_SQ': '`0`：使用 QP 的发送队列（Send Queue, SQ）。',
    },
)

N[1177] = dict(
    expect='doca_gpu_dev_verbs_exec_scope',
    zh='GPU 核函数发包协作执行粒度枚举（单线程 vs 整 Warp）',
    brief='在调用 DOCA GPUNetIO 设备侧模板函数时，指定此次提交/轮询操作是由**单个 CUDA 线程独立完成**还是由**整个 32 线程 Warp 协同完成**！',
    what=(
        'GPU 编程里，单线程发包（`THREAD`）灵活适合各线程各自发不同对端；整 Warp 协作（`WARP`）则可让 32 条线程同时用单条 128 位指令分摊构造和拷贝 WQE、或者用 `__shfl` 广播统一敲一次门铃，降低发散开销！'
    ),
    life='作为 C++ 设备端模板非类型参数在编译期特化发包/轮询路径。',
    m={
        'DOCA_GPUNETIO_VERBS_EXEC_SCOPE_THREAD': '`0`：单线程独立执行模式（每条调用线程各自申请槽位与提交）。',
        'DOCA_GPUNETIO_VERBS_EXEC_SCOPE_WARP': '`1`：整 Warp（32 线程）协作执行模式（由 Leader 协调或全 Warp 并行填充）。',
    },
)

N[1178] = dict(
    expect='doca_gpu_dev_verbs_sync_scope',
    zh='GPU 设备侧内存可见性同步域枚举（SYS / GPU / CTA）',
    brief='指定设备侧读写队列索引与门铃时所用的 PTX 内存一致性作用域：跨 PCIe 网卡/CPU 可见（`SYS`）、同 GPU 内所有 SM 可见（`GPU`）还是仅同线程块内可见（`CTA`）！',
    what=(
        'Hopper/Blackwell GPU 的内存模型区分 `cta`、`gpu`、`sys` 三个层次的 Fence/Atomic 作用域：凡是要让网卡硬件（PCIe 设备）立刻看到刚写好的 WQE 和 DBR，必须使用最强的 `SYS` 系统级可见性；若仅协调同 CTA 内多线程争抢同一个 QP 槽位，则可用更轻量的 `CTA` 作用域！'
    ),
    life='作为设备侧原子与同步模板参数控制 PTX 指令作用域修饰符。',
    m={
        'DOCA_GPUNETIO_VERBS_SYNC_SCOPE_SYS': '`0`：系统级作用域（`.sys`，对所有 GPU、CPU 和 PCIe 网卡全部可见，敲门铃前必用）。',
        'DOCA_GPUNETIO_VERBS_SYNC_SCOPE_GPU': '`1`：单 GPU 级作用域（`.gpu`，对同一张 GPU 上所有 SM/CTA 可见）。',
        'DOCA_GPUNETIO_VERBS_SYNC_SCOPE_CTA': '`2`：线程块级作用域（`.cta`，仅对同一个 CTA 内的线程可见，开销最低）。',
        'DOCA_GPUNETIO_VERBS_SYNC_SCOPE_MAX': '`INT_MAX`：枚举上限哨兵值。',
    },
)

N[1179] = dict(
    expect='doca_gpu_dev_verbs_resource_sharing_mode',
    zh='GPU 线程间 QP 资源共享与加锁策略枚举',
    brief='声明一条 [[doca_gpu_dev_verbs_qp]] 是由单个线程独占（无锁零开销）、同 CTA 内共享还是全 GPU 多 CTA 共享（需借助 `sq_lock` 与原子槽位预留保证并发安全）！',
    what=(
        '在 GPU 上对同一条 QP 加自旋锁（`sq_lock`）可能带来竞争开销；因此 GPUNetIO 允许调用方通过模板参数精确声明共享级别：如果能做到每条线程或每个 CTA 独占一条 QP，就可以彻底关闭跨 CTA 锁同步！'
    ),
    life='作为设备侧模板参数决定是否启用 `sq_lock` 锁保护及同步作用域。',
    m={
        'DOCA_GPUNETIO_VERBS_RESOURCE_SHARING_MODE_EXCLUSIVE': '`0`：单 CUDA 线程独占该 QP，全程无锁。',
        'DOCA_GPUNETIO_VERBS_RESOURCE_SHARING_MODE_CTA': '`1`：同一 CTA（线程块）内的线程共享该 QP，使用块级同步。',
        'DOCA_GPUNETIO_VERBS_RESOURCE_SHARING_MODE_GPU': '`2`：同一 GPU 内多个 CTA 并发共享该 QP，需使用 GPU 级原子与锁协调。',
        'DOCA_GPUNETIO_VERBS_RESOURCE_SHARING_MODE_MAX': '`INT_MAX`：枚举上限哨兵值。',
    },
)

N[1180] = dict(
    expect='doca_gpu_dev_verbs_nic_handler',
    zh='GDAKI 网卡门铃驱动处理器模式枚举（GPU 直敲 vs CPU 代理）',
    key=True,
    brief='决定由谁把写好的 WQE 推送并敲响 ConnectX 网卡门铃——直接对应环境变量 [[env:NCCL_GIN_GDAKI_NIC_HANDLER]]：既支持 GPU SM 直接敲标准门铃（`GPU_SM_DB`）或 BlueFlame 写合并门铃（`GPU_SM_BF`），也支持在不支持 GPUDirect 门铃的拓扑上优雅回退到 `CPU_PROXY`！',
    what=(
        '并非所有服务器主板/PCIe 交换机都允许 GPU 直接发 P2P Write 写网卡的 BAR0 UAR 门铃寄存器（例如跨双路 CPU 或特定虚拟化环境）。\n'
        'DOCA GPUNetIO 提供了三种运行模式（选 `AUTO` 时库会自动检测 GPU 到 NIC 的 PCIe 直连能力）：\n'
        '- **`GPU_SM_DB`（2）**：GPU 核函数把 WQE 写入显存环后，直接跨 PCIe 写网卡 Non-Cache 门铃寄存器（推荐稳定高速模式）；\n'
        '- **`GPU_SM_BF`（3）**：GPU 核函数把整条 64 字节 WQE 直接推入网卡的 Write-Combining BlueFlame 缓冲（超低延迟模式）；\n'
        '- **`CPU_PROXY`（1）**：GPU 仍亲手填好 WQE，但只更新一条 CPU 可见标志 [[doca_gpu_verbs_qp.cpu_db]]，由后台极轻量 CPU 代理线程代敲网卡门铃，保证任何机器都能跑通 GDAKI！'
    ),
    life='通过 [[doca_gpu_verbs_qp_init_attr_hl.nic_handler]] 传入建链，保存在 [[doca_gpu_verbs_qp_hl.nic_handler]] 与 [[doca_gpu_dev_verbs_qp.nic_handler]] 中。',
    m={
        'DOCA_GPUNETIO_VERBS_NIC_HANDLER_AUTO': '`0`：自动探测拓扑并择优选用 GPU 直敲或 CPU 代理模式。',
        'DOCA_GPUNETIO_VERBS_NIC_HANDLER_CPU_PROXY': '`1`：CPU 代理敲门铃模式（GPU 填 WQE、CPU 代理线程轮询 `cpu_db` 代敲 UAR 门铃）。',
        'DOCA_GPUNETIO_VERBS_NIC_HANDLER_GPU_SM_DB': '`2`：GPU SM 直接敲网卡常规 Non-Cache 门铃（DB）寄存器模式。',
        'DOCA_GPUNETIO_VERBS_NIC_HANDLER_GPU_SM_BF': '`3`：GPU SM 直接推网卡 BlueFlame（BF）低延迟写合并门铃模式。',
        'DOCA_GPUNETIO_VERBS_NIC_HANDLER_TYPE_MAX': '`4`：枚举上限哨兵值。',
    },
)

N[1181] = dict(
    expect='doca_gpu_dev_verbs_gpu_code_opt',
    zh='GDAKI 设备侧 PTX 代码生成优化位掩码枚举',
    brief='可按位组合的 GPU 核函数底层指令优化开关，例如开启 Hopper+ 架构专属的 `st.async.release` 异步释放写优化以进一步压低 WQE 填装延迟。',
    what=(
        '作为设备侧模板开关，允许针对新架构 GPU 启用实验性或架构限定的 PTX 内存写入指令优化。'
    ),
    life='编译期按位组合传入设备侧模板参数。',
    m={
        'DOCA_GPUNETIO_VERBS_GPU_CODE_OPT_DEFAULT': '`0`：默认通用 PTX 指令路径，兼容所有受支持 GPU 架构。',
        'DOCA_GPUNETIO_VERBS_GPU_CODE_OPT_ASYNC_STORE_RELEASE': 'bit 0（`0x01`）：启用 `store.async.release` 异步释放写指令优化。',
        'DOCA_GPUNETIO_VERBS_GPU_CODE_OPT_MAX': '`INT_MAX`：枚举上限哨兵值。',
    },
)

N[1182] = dict(
    expect='doca_gpu_dev_verbs_signal_op',
    zh='GDAKI 设备侧远程信号操作类型枚举',
    brief='指定 GPU 核函数通过 GDAKI 向远端 GPU 投递同步信号时采用的原子操作类型（当前定义原子累加 `ADD`）。',
    what=(
        '配合 C16 GIN 的 `ncclGinSignal` 机制：发送方完成一批 RDMA Put 后，发出一个远程原子加信号，接收方 GPU 轮询本地信号计数器达到预期值即可开始消费数据。'
    ),
    life='作为设备侧信号投递函数入参。',
    m={
        'DOCA_GPUNETIO_VERBS_SIGNAL_OP_ADD': '`0`：远端信号原子累加操作（底层发 `DOCA_GPUNETIO_IB_MLX5_OPCODE_ATOMIC_FA`）。',
    },
)

N[1183] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:278',
    zh='MLX5 常见 WQE 占用的 16 字节分段数（DS）常量',
    brief='ConnectX 硬件以 **16 字节为一个数据段（Data Segment / DS）** 计量一条 WQE 的长度（写入控制段 `qpn_ds` 低 6 位），本枚举预先算好了内联写、原子操作与 WAIT 指令各自占几个 16B 分段！',
    what=(
        '每条 WQE 槽位（WQEBB）是 64 字节（等于 4 个 16 字节分段）：\n'
        '- `WAIT` 指令 = 1 个控制段 + 1 个 Wait 段 = `2` 段（32 字节）；\n'
        '- `RDMA_WRITE` 内联小包 = 1 个控制段 + 1 个远端地址段 + 1~2 个内联数据段 = `3` 或 `4` 段；\n'
        '- `ATOMIC FA/CAS` = 1 个控制段 + 1 个远端地址段 + 1 个原子段 + 1 个本地回报数据段 = 整好 `4` 段（64 字节）！'
    ),
    life='编译期常量，用于预计算 [[doca_gpu_dev_verbs_qp.sq_num_shift8_be_1ds]] ~ `4ds` 和填充控制段 `qpn_ds`。',
    m={
        'DOCA_GPUNETIO_VERBS_WQE_SEG_CNT_RDMA_WRITE_INL_MIN': '`3`：最短内联 RDMA Write 占 3 个 16B 分段（48 字节，含控制段+远端地址段+12B 内联载荷）。',
        'DOCA_GPUNETIO_VERBS_WQE_SEG_CNT_RDMA_WRITE_INL_MAX': '`4`：最长内联 RDMA Write 占 4 个 16B 分段（64 字节，最多携带 28B 内联载荷 `MAX_INLINE_SIZE`）。',
        'DOCA_GPUNETIO_VERBS_WQE_SEG_CNT_ATOMIC_FA_CAS': '`4`：远程原子 Fetch-and-Add / Compare-and-Swap 固定占 4 个 16B 分段（64 字节）。',
        'DOCA_GPUNETIO_VERBS_WQE_SEG_CNT_WAIT': '`2`：Core-Direct WAIT 硬件等待指令固定占 2 个 16B 分段（32 字节）。',
    },
)

N[1184] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:285',
    zh='MLX5 内联数据段最高位标记常量',
    brief='写入 [[doca_gpunetio_ib_mlx5_wqe_inl_data_seg.byte_count]] 最高位（`0x80000000`）的硬件标志，告诉 ConnectX 网卡“紧随其后的不是 `(lkey, addr)` 指针，而是直接内联在 WQE 里的原始字节数据”！',
    what=(
        '因为普通数据段和内联数据段都放在同一个位置，ConnectX 硬件靠第 31 位（MSB）一键区分：为 `0` 表示普通 `wqe_data_seg`，为 `1` 表示内联 `wqe_inl_data_seg`！'
    ),
    life='与内联字节长度按位或并转大端后写入内联数据段头部。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_INLINE_SEG': '`0x80000000`（bit 31）：内联数据段标志位。',
    },
)

N[1185] = dict(
    expect='匿名枚举@doca_gpunetio_verbs_def.h:289',
    zh='MLX5 硬件 CQE op_own 字段操作码与所有权掩码（12 项）',
    key=True,
    brief='GPU 核函数轮询 64 字节 [[doca_gpunetio_ib_mlx5_cqe64.op_own]] 字节时最核心的判读字典：最低位（`OWNER_MASK = 1`）实现环形队列奇偶轮次反转判新，高 4 位操作码用来一眼辨别正常完成（`REQ = 0`）还是传输错误（`REQ_ERR = 13` / `RESP_ERR = 14`）！',
    what=(
        'ConnectX 完成队列（CQ）之所以不需要网卡写一次就清一次零，全靠 **Owner Bit 奇偶翻转机制**：\n'
        '- 第 0 圈（`cqe_ci / cqe_num` 为偶数）所有新写入的 CQE `op_own & 1 == 0`，第 1 圈翻转为 `1`，如此交替；\n'
        '- 同时硬件把高 4 位 `op_own >> 4` 设为 `CQE_INVALID`（`15`，初始空槽）、`CQE_REQ`（`0`，发起端正常完成）或 `CQE_REQ_ERR`（`13`，发起端出错——此时必须把整条 64B 强转为 [[doca_gpunetio_ib_mlx5_err_cqe_ex]] 读错误码！）。'
    ),
    life='在 GPU 设备侧 `poll_cq` 和 Host 错误诊断中用于解码 `cqe->op_own`。',
    m={
        'DOCA_GPUNETIO_IB_MLX5_CQE_OWNER_MASK': '`0x1`（bit 0）：CQE 硬件/软件所有权翻转掩码，用来判断环形槽中是否为本轮刚到达的新完成条目。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_REQ': '`0`：发起端（Requester，即本端发送/RDMA 写/读/原子）正常完成！',
        'DOCA_GPUNETIO_IB_MLX5_CQE_RESP_WR_IMM': '`1`：响应端收到带立即数的 RDMA Write 完成。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_RESP_SEND': '`2`：响应端收到普通 Send 完成。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_RESP_SEND_IMM': '`3`：响应端收到带立即数的 Send 完成。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_RESP_SEND_INV': '`4`：响应端收到带 RKey 失效的 Send 完成。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_RESIZE_CQ': '`5`：CQ 动态扩容切换完成标记。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_NO_PACKET': '`6`：无网络包虚拟完成事件。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_SIG_ERR': '`12`：数据完整性签名（T10-DIF）校验错误 CQE。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_REQ_ERR': '`13`：发起端传输错误 CQE（须按 [[doca_gpunetio_ib_mlx5_err_cqe_ex]] 解码 `syndrome`！）。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_RESP_ERR': '`14`：响应端接收错误 CQE（须按 [[doca_gpunetio_ib_mlx5_err_cqe_ex]] 解码）。',
        'DOCA_GPUNETIO_IB_MLX5_CQE_INVALID': '`15`（`0xf`）：无效/尚未写入的初始空 CQE 槽位（CQ 刚分配初始化时全填此值）。',
    },
)

N[1186] = dict(
    expect='doca_gpunetio_ib_mlx5_wqe_data_seg',
    zh='MLX5 硬件 16 字节本地数据段（WQE Data Segment）',
    brief='ConnectX 硬件版 [[ibv_sge]]（正好 16 字节，大端字节序）：告诉网卡从本地显存哪块地址（`addr`）、凭哪把本地密钥（`lkey`）读出多少字节（`byte_count`）发出，或把原子返回旧值写回本地哪里！',
    what=(
        '作为 64 字节通用 [[doca_gpu_dev_verbs_wqe]] 的核心积木块之一，直接按硬件规范以大端序（`__be32` / `__be64`）摆放，GPU 核函数可以用单条 128 位 `int4` 写入指令一步填完整个数据段！'
    ),
    life='内嵌于 [[doca_gpu_dev_verbs_wqe]] 的各个分支（`dseg0..3`、`rw_dseg0..1`、`at_dseg`、`snd_dseg0..2`）中。',
    m={
        'byte_count': '大端 32 位本地数据段字节长度（最高位为 `0`，表示非内联普通指针段）。',
        'lkey': '大端 32 位本地内存密钥（已预先做过字节序交换时可直接填入，参见宏 `DOCA_GPUNETIO_VERBS_MKEY_SWAPPED`）。',
        'addr': '大端 64 位本地缓冲区虚拟起始地址。',
    },
)

N[1187] = dict(
    expect='doca_gpunetio_ib_mlx5_wqe_ctrl_seg',
    zh='MLX5 硬件 16 字节标准 WQE 控制段（Control Segment）',
    brief='每条 ConnectX 发送 WQE 的第一个 16 字节“总指令头”：打包了操作码、WQE 环形下标、目标 QPN、段数 DS、栅栏/完成标志 `fm_ce_se` 以及可选 32 位立即数 `imm`！',
    what=(
        'ConnectX 网卡每收到一次门铃敲击，都会先读这条 16 字节控制段，知道“要给哪号 QP 做哪种操作、整条 WQE 一共长几个 16B 分段、需不需要 Fence 和写 CQE”。\n'
        '注：`doca_gpunetio_verbs_dev.h` 中另有面向 GPU 合并 32 位写入优化的同构版 [[doca_gpu_dev_verbs_wqe_ctrl_seg]]。'
    ),
    life='位于每条硬件发送 WQE 的首 16 字节。',
    m={
        'opmod_idx_opcode': '大端 32 位打包字段：高 8 位为 `opmod`、中间 16 位为当前 WQE 生产者索引 `wqe_idx`、低 8 位为 MLX5 硬件操作码（如 `RDMA_WRITE = 0x08`）。',
        'qpn_ds': '大端 32 位打包字段：高 24 位为 24 位发送队列编号 `sq_num`（左移 8 位写入高 24 位）、低 6 位为本 WQE 占用的 16B 分段数 `ds`。',
        'signature': '8 位硬件签名校验字节（未开启签名保护时填 `0`）。',
        'dci_stream_channel_id': '大端 16 位 DCI 流通道 ID（动态连接发起端专用，普通 RC QP 填 `0`）。',
        'fm_ce_se': '8 位控制标志字节：组合栅栏（FM）、完成事件（CE）与 Solicited（SE）标志（[[doca_gpu_dev_verbs_wqe_ctrl_flags]]）。',
        'imm': '大端 32 位立即数（或失效密钥，供 `RDMA_WRITE_IMM` / `SEND_IMM` / `SEND_INVAL` 使用）。',
    },
)

N[1188] = dict(
    expect='doca_gpunetio_ib_mlx5_wqe_raddr_seg',
    zh='MLX5 硬件 16 字节远端地址段（Remote Address Segment）',
    brief='紧跟在控制段之后的 16 字节远端目标定位段（大端序）：为单边 `RDMA_WRITE` / `RDMA_READ` / `ATOMIC` 指定对端显存虚拟地址 `raddr` 和远端密钥 `rkey`！',
    what=(
        '对应标准 Verbs 中 [[ibv_send_wr]] 的 `wr.rdma` / `wr.atomic` 远端目标信息，是 GDAKI 实现零 CPU 介入跨机直写对端 GPU 显存的关键字段。'
    ),
    life='内嵌于 [[doca_gpu_dev_verbs_wqe.rw_rseg]] 与 `at_rseg` 中。',
    m={
        'raddr': '大端 64 位远端目标缓冲区虚拟起始地址。',
        'rkey': '大端 32 位远端内存区域访问密钥（来自对端注册的 [[ncclGinGdakiMemHandle]] / `ibv_mr.rkey`）。',
        'reserved': '4 字节大端保留字段，必须填 `0`。',
    },
)

N[1189] = dict(
    expect='doca_gpunetio_ib_mlx5_wqe_atomic_seg',
    zh='MLX5 硬件 16 字节原子操作数段（Atomic Segment）',
    brief='承载远程原子 Fetch-and-Add（增量 `swap_add`）或 Compare-and-Swap（比较值 `compare` + 替换值 `swap_add`）的 16 字节硬件操作数段，是 GDAKI 跨机信号计数器的核心载荷！',
    what=(
        '当 GPU 核函数发出 `DOCA_GPUNETIO_IB_MLX5_OPCODE_ATOMIC_FA` 给对端 Signal 计数器加 1 时，只需把大端 `1` 填进 `swap_add`、`compare` 置 `0` 即可。'
    ),
    life='内嵌于 [[doca_gpu_dev_verbs_wqe.at_seg]] 中。',
    m={
        'swap_add': '大端 64 位操作数：FAA 操作时表示要加到远端 64 位整数上的增量值；CAS 操作时表示匹配成功后要写入的新值（Swap）。',
        'compare': '大端 64 位比较值：仅 CAS 操作使用（期望的远端旧值）；FAA 操作置 `0`。',
    },
)

N[1190] = dict(
    expect='doca_gpunetio_ib_mlx5_wqe_inl_data_seg',
    zh='MLX5 硬件 4 字节内联数据段头（Inline Data Segment）',
    brief='用于将最多 28 字节（`DOCA_GPUNETIO_VERBS_MAX_INLINE_SIZE`）极小载荷直接塞进 WQE 槽位内部发走的内联头部：最高位置 `DOCA_GPUNETIO_IB_MLX5_INLINE_SEG`（`0x80000000`），低位填实际字节数，紧随其后即原始数据！',
    what=(
        'GDAKI 发 8 字节同步旗标或极小控制数据时，直接内联写进 WQE 比让网卡再去 DMA 读一次 GPU 显存快得多！'
    ),
    life='覆盖在 WQE 数据段开头 4 字节处，后面紧跟最多 28 字节内联载荷。',
    m={
        'byte_count': '大端 32 位字段：`DOCA_GPUNETIO_IB_MLX5_INLINE_SEG | inline_len`，通知硬件直接从本字段后方读取 `inline_len` 字节发出。',
    },
)

N[1191] = dict(
    expect='doca_gpunetio_ib_mlx5_tm_cqe',
    zh='MLX5 硬件标签匹配完成子结构（Tag Matching CQE）',
    brief='内嵌在 64 字节 [[doca_gpunetio_ib_mlx5_cqe64]] 前 18 字节联合体中的标签匹配（Tag Matching）硬件卸载结果子结构，用于 MPI/RDMA 硬件标签匹配完成回报。',
    what=(
        'ConnectX 64 字节 CQE 前半段复用给多种高级卸载特性；普通 GDAKI 写/原子完成不走标签匹配分支，保留本结构以严格对齐 64 字节硬件 CQE 布局。'
    ),
    life='内嵌于 [[doca_gpunetio_ib_mlx5_cqe64.tm_cqe]]。',
    m={
        'success': '大端 32 位标签匹配结果标志。',
        'hw_phase_cnt': '大端 16 位硬件相位计数器（用于同步软件与硬件标签表版本）。',
        'rsvd0': '12 字节硬件保留填充区。',
    },
)

N[1192] = dict(
    expect='doca_gpunetio_ib_ibv_tmh',
    zh='MLX5 硬件标签匹配报文头（Tag Matching Header）',
    brief='与 [[doca_gpunetio_ib_mlx5_tm_cqe]] 共享 [[doca_gpunetio_ib_mlx5_cqe64]] 联合体区域的 16 字节标签匹配头，当硬件匹配命中时将对端报文携带的 `app_ctx` 与 64 位 `tag` 散射回填到 CQE 中。',
    what=(
        '标准 InfiniBand Tag Matching 协议头定义（16 字节），在 `cqe64` 中保持硬件二进制布局一致。'
    ),
    life='内嵌于 [[doca_gpunetio_ib_mlx5_cqe64.tmh]]。',
    m={
        'opcode': '标签匹配操作码（如 Eager / Rendezvous / Unexpected）。',
        'reserved': '3 字节保留字段，须为 `0`。',
        'app_ctx': '大端 32 位应用上下文不透明数据。',
        'tag': '大端 64 位匹配标签值。',
    },
)

N[1193] = dict(
    expect='doca_gpunetio_ib_mlx5_cqe64',
    zh='MLX5 硬件 64 字节标准完成队列条目（CQE64，23 成员）',
    key=True,
    brief='ConnectX 网卡直接 DMA 写入 GPU 显存 [[doca_gpu_dev_verbs_cq.cqe_daddr]] 的 64 字节硬件“完成回执”！GPU 核函数自旋读取末尾字节 `op_own` 的奇偶翻转位与高 4 位操作码，再读 `wqe_counter` 即可确认哪一批发包已全部落地！',
    what=(
        '标准 CPU 走 `ibv_poll_cq()` 时，是 `libmlx5` 帮我们把这块 64 字节硬结构解码成易读的 [[ibv_wc]]；而在 GDAKI 里，**GPU 核函数直接对着显存里的 `doca_gpunetio_ib_mlx5_cqe64` 裸读**！\n'
        '为了保证写入顺序，网卡硬件按约定**最后才写入第 63 字节 `op_own`**——因此 GPU 只需用 `volatile`/原子读盯住 `op_own`：一旦它的最低位（Owner Bit）翻转成当前轮次预期值且高 4 位不是 `CQE_INVALID`（15），就说明整条 64 字节 CQE 已完整写完，可以放心读取 `wqe_counter`（已完成到的 WQE 编号）或 `byte_cnt`；如果高 4 位是 `CQE_REQ_ERR`（13）或 `CQE_RESP_ERR`（14），则转成 [[doca_gpunetio_ib_mlx5_err_cqe_ex]] 查错！'
    ),
    life='作为环形数组常驻于 [[doca_gpu_dev_verbs_cq.cqe_daddr]] 指向的 GPU/Host 内存中，由网卡循环覆写、GPU 核函数实时轮询。',
    sections={
        'rsvd0': '前半段复用区：普通接收/以太网元数据、Tag Matching 联合分支',
        'srqn_uidx': '后半段核心完成区：SRQ/立即数/字节数/时间戳/WQE 计数与 op_own 尾字节',
    },
    m={
        'rsvd0': '字节 0–1 硬件保留区。',
        'wqe_id': '大端 16 位软件 WQE ID（部分增强型 CQ/接收模式使用）。',
        'rsvd4': '字节 4–16 硬件保留区。',
        'ml_path': '多路径/LMC 路径低位比特信息。',
        'rsvd20': '字节 18–21 硬件保留区。',
        'slid': '大端 16 位源端口局部 ID（Source LID，UD 接收有效）。',
        'flags_rqpn': '大端 32 位打包字段：含校验和标志与 24 位远端源 QPN（UD 接收有效）。',
        'hds_ip_ext': '头数据分离（HDS）与 IP 扩展头标志字节。',
        'l4_hdr_type_etc': '四层协议头类型（TCP/UDP）与校验结果标志字节。',
        'vlan_info': '大端 16 位 802.1Q VLAN 标签信息。',
        'tm_cqe': '联合体分支：硬件标签匹配结果子结构（[[doca_gpunetio_ib_mlx5_tm_cqe]]）。',
        'tmh': '联合体分支：标签匹配报文头（[[doca_gpunetio_ib_ibv_tmh]]）。',
        'srqn_uidx': '大端 32 位 SRQ 编号或用户索引（User Index）。',
        'imm_inval_pkey': '大端 32 位立即数、失效 RKey 或 P_Key 索引（按完成操作码区分）。',
        'app': '硬件卸载应用扩展类型字节。',
        'app_op': '硬件卸载应用操作码字节。',
        'app_info': '大端 16 位应用扩展信息。',
        'byte_cnt': '大端 32 位本次操作实际传输完成的字节总数。',
        'timestamp': '大端 64 位网卡硬件时钟戳（记录该完成事件在网卡上发生的精确时刻）。',
        'sop_drop_qpn': '大端 32 位打包字段：低 24 位为产生本 CQE 的本地 QPN，高位含包起止/丢包标记。',
        'wqe_counter': '大端 16 位硬件 WQE 计数器（极其关键！表示网卡已经执行完成的 WQE 环序号，GPU 核函数据此确认之前所有发包均已安全送达！）。',
        'signature': '8 位 CQE 硬件完整性校验签名。',
        'op_own': '第 63 字节（硬件最后写入的原子提交点！）：高 4 位为 CQE 操作码（`0` 正常、`13`/`14` 出错、`15` 无效），最低 bit 0 为环形所有权翻转位（Owner Bit）！',
    },
)

N[1196] = dict(
    expect='doca_gpunetio_ib_mlx5_err_cqe_ex',
    zh='MLX5 硬件 64 字节扩展错误 CQE（设备/公共头视图）',
    brief='当 [[doca_gpunetio_ib_mlx5_cqe64.op_own]] 高 4 位显示 `CQE_REQ_ERR`（13）或 `CQE_RESP_ERR`（14）时，按本 64 字节错误布局重新解析该 CQE，即可提取精确的错误综合症码 `syndrome`、`vendor_err_synd` 与出错 WQE 序号 `wqe_counter`！',
    what=(
        '因为 GDAKI 绕开了 CPU 侧 `ibv_poll_cq()`，一旦网络丢包或权限错配导致传输失败，必须直接从这块 64 字节错误 CQE 里挖出 `syndrome`（如 `0x81` 重传超时、`0x13` 远端权限错等）和 `vendor_err_synd`，填进 [[doca_gpu_verbs_qp_error_info]] 报给 C16 `gdaki_context` 做故障诊断！\n'
        '注：`include/host/mlx5_prm.h` 中的 [[mlx5_err_cqe_ex]] 是面向 Host PRM 代码的同布局镜像结构。'
    ),
    life='与 [[doca_gpunetio_ib_mlx5_cqe64]] 共占同一 64 字节 CQE 槽位，仅在错误完成时强转读取。',
    m={
        'rsvd0': '前 32 字节硬件保留区。',
        'srqn': '大端 32 位关联 SRQ 编号（未使用 SRQ 时为 `0`）。',
        'rsvd1': '字节 36–51 硬件保留区。',
        'hw_err_synd': '硬件底层扩展错误综合症码（Hardware Error Syndrome）。',
        'hw_synd_type': '硬件综合症分类码（指示如何解读 `hw_err_synd`）。',
        'vendor_err_synd': '厂商私有固件微码错误综合症码（供 NVIDIA 网络团队精准定位底层根因）。',
        'syndrome': '标准 MLX5 错误综合症码（核心排障码，对应 Verbs [[ibv_wc_status]] 的硬件原始编码）。',
        's_wqe_opcode_qpn': '大端 32 位打包字段：高 8 位为出错那条 WQE 的硬件操作码，低 24 位为出错本地 QPN。',
        'wqe_counter': '大端 16 位出错那条 WQE 在发送/接收环中的序号。',
        'signature': '8 位 CQE 校验签名。',
        'op_own': '第 63 字节：高 4 位为错误操作码（`13` 发起错 / `14` 响应错），低 1 位为 Owner Bit。',
    },
)


# ==============================================================================
# 第二部分：doca_gpunetio_verbs_dev.h — GPU 核函数直操队列与通用 64B WQE（6 个类型）
# ==============================================================================

N[1197] = dict(
    expect='doca_gpu_dev_verbs_wqe_ctrl_seg',
    zh='GDAKI 设备侧优化版 16 字节 WQE 控制段',
    brief='`doca_gpunetio_verbs_dev.h` 专为 GPU 核函数打造的 8 字节对齐 16B 控制段：将 `signature`、`rsvd[2]` 与 `fm_ce_se` 叠成联合体 `signature_fm_ce_se`，让 GPU 线程用单条 32 位写入指令一次填完四个字节！',
    what=(
        '与 [[doca_gpunetio_ib_mlx5_wqe_ctrl_seg]] 二进制布局完全同构，区别在于增加了 `signature_fm_ce_se` 合并视图以及 `__aligned__(8)` 修饰，方便 GPU 核函数使用 64 位/128 位向量存储指令（`st.v2.u64` / `st.v4.u32`）一次性把整段控制头砸进 SQ 环形缓冲，消除逐字节写开销！'
    ),
    life='内嵌于 64 字节通用 [[doca_gpu_dev_verbs_wqe]] 的 `rw_cseg`、`at_cseg`、`snd_cseg` 与 `wait_cseg` 中。',
    m={
        'opmod_idx_opcode': '大端 32 位打包字段：包含操作修饰符 `opmod`、当前 16 位 WQE 生产者索引 `wqe_idx` 与 8 位硬件操作码。',
        'qpn_ds': '大端 32 位打包字段：高 24 位为 QP 编号（可直接从预计算好的 [[doca_gpu_dev_verbs_qp.sq_num_shift8_be_1ds]] ~ `4ds` 拿来用！），低 6 位为分段数 DS。',
        'signature': '联合体逐字节分支：8 位硬件签名字节。',
        'rsvd': '联合体逐字节分支：2 字节保留区（对齐用，填 `0`）。',
        'fm_ce_se': '联合体逐字节分支：8 位栅栏/完成/Solicited 标志（[[doca_gpu_dev_verbs_wqe_ctrl_flags]]）。',
        'signature_fm_ce_se': '联合体合并分支：将上述 `signature + rsvd[2] + fm_ce_se` 打包成一个大端 32 位整数，供 GPU 单指令写入！',
        'imm': '大端 32 位立即数（未用时填 `0`）。',
    },
)

N[1201] = dict(
    expect='doca_gpu_dev_verbs_wqe_wait_seg',
    zh='GDAKI Core-Direct 硬件等待段（WQE Wait Segment）',
    brief='配合 `DOCA_GPUNETIO_IB_MLX5_OPCODE_WAIT`（`0x0f`）使用的 16 字节硬件等待段：让 ConnectX 网卡在硬件层原地挂起本 QP 的后续发射，直到指定 `qpn_cqn` 完成队列达到 `max_index` 序号！',
    what=(
        '在 C16 GDAKI 的 [[doca_gpu_verbs_qp_group_hl]] 双 QP（`qp_main` + `qp_companion`）模式中，可以利用 Core-Direct 机制让主 QP 直接发一条硬件 `WAIT` 指令等待伴随 QP 的 CQ 完成计数，全程在网卡固件内部完成跨队列依赖编排，连 GPU 线程都不必原地空转等待！'
    ),
    life='内嵌于 [[doca_gpu_dev_verbs_wqe.wait_dseg]]，紧跟在 `wait_cseg` 之后。',
    m={
        'resv': '前 8 字节（`uint32_t[2]`）硬件保留区，填 `0`。',
        'max_index': '大端 32 位目标完成索引：等待目标 CQ 的完成计数达到此值后放行本 QP 后续 WQE。',
        'qpn_cqn': '大端 32 位目标完成队列编号（CQN，决定硬件盯着哪一个 CQ 的进度）。',
    },
)

N[1202] = dict(
    expect='doca_gpu_dev_verbs_addr',
    zh='GDAKI 设备侧内存区域定位对（地址 + MKey）',
    brief='设备核函数调用单边 RDMA Put/Get/Atomic 内联 API 时传入的极简二元组 `(addr, key)`，把 64 位缓冲区地址和 32 位大端内存密钥（`lkey` 或 `rkey`）打包在一起！',
    what=(
        '在 C16 GDAKI 的设备通信函数里，本地源缓冲和远端目标缓冲都用 `doca_gpu_dev_verbs_addr` 传参：本地传 `(src_ptr, lkey_be)`，远端传 `(dst_ptr, rkey_be)`（注意 `key` 已预先转为大端序 `__be32`，节省设备侧每次重复字节序翻转指令！）。'
    ),
    life='在 GPU 核函数寄存器中临时构造并按值传入设备侧 RDMA 发射函数。',
    m={
        'addr': '64 位显存或内存缓冲区的虚拟起始地址。',
        'key': '预先转为网络大端字节序的 32 位内存密钥（本地段对应 `lkey`，远端段对应 `rkey`）。',
    },
)

N[1203] = dict(
    expect='doca_gpu_dev_verbs_wqe',
    zh='GDAKI 通用 64 字节硬件发送队列槽位联合体（WQEBB，21 成员）',
    key=True,
    brief='严格 64 字节（4 个 16B 分段 = 1 个 MLX5 WQEBB）的多态联合体，直接覆盖映射到发送队列显存环 [[doca_gpu_dev_verbs_qp.sq_wqe_daddr]] 的每一个槽位上，分别提供内联写、纯数据段、RDMA 读写、原子操作、双边发送与 Core-Direct Wait 六种视图！',
    what=(
        'ConnectX 网卡的发送队列环形缓冲区是由一个个连续 64 字节基本块（WQEBB）组成的。\n'
        'GPU 核函数申请到一个 `wqe_idx` 后，只需把 `sq_wqe_daddr + (wqe_idx & sq_wqe_mask) * 64` 强转成 `doca_gpu_dev_verbs_wqe*`，就能按操作类型选用对应联合体分支：\n'
        '- **RDMA Read/Write**：`rw_cseg`（控制）+ `rw_rseg`（远端地址）+ `rw_dseg0`/`rw_dseg1`（最多 2 段本地数据）；\n'
        '- **Atomic FA/CAS**：`at_cseg`（控制）+ `at_rseg`（远端地址）+ `at_seg`（操作数）+ `at_dseg`（本地返回旧值缓冲），刚好严丝合缝占满 64 字节！\n'
        '- **Send**：`snd_cseg` + 最多 3 段 `snd_dseg0..2`；\n'
        '- **Wait**：`wait_cseg` + `wait_dseg` + 2 段填充。'
    ),
    life='直接映射到发送队列 UMEM 显存环的每个 64 字节槽位，由 GPU 线程写入、ConnectX 网卡 DMA 读取执行。',
    sections={
        'inl_data': '通用视图：64B 内联原始字节 / 4 个纯数据段',
        'rw_cseg': 'RDMA Read / Write 视图（1 控制 + 1 远端 + 2 数据段）',
        'at_cseg': 'RDMA Atomic 视图（1 控制 + 1 远端 + 1 原子 + 1 数据段）',
        'snd_cseg': '双边 Send 与 Core-Direct Wait 视图',
    },
    m={
        'inl_data': '原始 64 字节数组视图，便于整体拷贝或构造含内联数据头的 WQE。',
        'dseg0': '通用纯数据段视图第 0 段（[[doca_gpunetio_ib_mlx5_wqe_data_seg]]，跨 WQEBB 续接多 SGE 时用）。',
        'dseg1': '通用纯数据段视图第 1 段。',
        'dseg2': '通用纯数据段视图第 2 段。',
        'dseg3': '通用纯数据段视图第 3 段。',
        'rw_cseg': 'RDMA Read/Write 分支第 0 段：16B 控制段（[[doca_gpu_dev_verbs_wqe_ctrl_seg]]）。',
        'rw_rseg': 'RDMA Read/Write 分支第 1 段：16B 远端地址与 RKey 段（[[doca_gpunetio_ib_mlx5_wqe_raddr_seg]]）。',
        'rw_dseg0': 'RDMA Read/Write 分支第 2 段：第 1 个本地数据段（[[doca_gpunetio_ib_mlx5_wqe_data_seg]]）。',
        'rw_dseg1': 'RDMA Read/Write 分支第 3 段：第 2 个可选本地数据段。',
        'at_cseg': 'Atomic 分支第 0 段：16B 控制段（操作码 `ATOMIC_FA` 或 `ATOMIC_CS`）。',
        'at_rseg': 'Atomic 分支第 1 段：16B 远端原子目标地址与 RKey 段。',
        'at_seg': 'Atomic 分支第 2 段：16B 原子操作数段（[[doca_gpunetio_ib_mlx5_wqe_atomic_seg]]）。',
        'at_dseg': 'Atomic 分支第 3 段：16B 本地数据段（用于接收网卡写回的 8 字节原子前旧值）。',
        'snd_cseg': 'Send 分支第 0 段：16B 控制段。',
        'snd_dseg0': 'Send 分支第 1 段：第 1 个本地数据段。',
        'snd_dseg1': 'Send 分支第 2 段：第 2 个本地数据段。',
        'snd_dseg2': 'Send 分支第 3 段：第 3 个本地数据段。',
        'wait_cseg': 'Wait 分支第 0 段：16B 控制段（操作码 `OPCODE_WAIT`）。',
        'wait_dseg': 'Wait 分支第 1 段：16B Core-Direct 等待段（[[doca_gpu_dev_verbs_wqe_wait_seg]]）。',
        'padding0': 'Wait 分支第 2 段：16B 对齐填充占位段。',
        'padding1': 'Wait 分支第 3 段：16B 对齐填充占位段。',
    },
)

N[1211] = dict(
    expect='doca_gpu_dev_verbs_cq',
    zh='GDAKI 设备侧完成队列控制句柄（GPU 核函数直读 CQ）',
    key=True,
    brief='内嵌于 [[doca_gpu_dev_verbs_qp.cq_sq]] / `cq_rq` 中的设备侧 CQ 描述符，GPU 核函数靠它直接定位显存里的 64B CQE 环（`cqe_daddr`）、推进消费者下标 `cqe_ci` 并更新完成门铃记录 `dbrec`！',
    what=(
        '当 GPU 核函数发出若干个单边 RDMA Put 后需要等待它们安全到达（如 `gin.flush()` 或防止 WQE 环写满覆盖），就会拿着这个 `doca_gpu_dev_verbs_cq` 去轮询：\n'
        '用 `cqe_ci & cqe_mask` 定位下一条 64 字节 [[doca_gpunetio_ib_mlx5_cqe64]]，校验 `op_own` 翻转位后递增 `cqe_ci` 并把新下标写回 `*dbrec`（大端 24 位掩码 `0xFFFFFF`），告知网卡“这些 CQE 槽位我已消化，你可以循环覆写”！'
    ),
    life='内嵌于 [[doca_gpu_dev_verbs_qp]]，由 Host 在 `doca_gpu_verbs_export_qp()` 时初始化并拷贝到 GPU 显存。',
    m={
        'cqe_daddr': '指向完成队列 CQE 环形缓冲区首地址的 GPU 可访问指针（每槽 `cqe_size` = 64 字节）。',
        'cq_num': 'ConnectX 网卡固件分配的 24 位硬件完成队列编号（CQN，Core-Direct WAIT 依赖此号）。',
        'cqe_num': '该 CQ 环形缓冲区的总槽位数（2 的幂）。',
        'dbrec': '指向 CQ Doorbell Record 的大端 32 位指针，GPU 消费 CQE 后将最新 `cqe_ci` 写回此处通知硬件释放槽位。',
        'cqe_ci': '64 位单调递增的软件消费者索引（Consumer Index，高位用于计算环形奇偶翻转轮次 Owner Bit）。',
        'cqe_mask': '环形取模掩码（固定等于 `cqe_num - 1`），用位与 `&` 替代取模快速定位槽位。',
        'cqe_size': '单个 CQE 的字节大小（默认 `64` 字节）。',
        'cqe_rsvd': '已轮询确认完成的水位线索引（记录此前所有 CQE 均已被消化）。',
        'mem_type': '该 CQ 环形缓冲区所在的内存位置（[[doca_gpu_dev_verbs_mem_type]]：GPU 显存或 Host 内存）。',
    },
)

N[1212] = dict(
    expect='doca_gpu_dev_verbs_qp',
    zh='GDAKI 设备侧直操队列对心脏结构（GPU 核函数发包全靠它！30 成员）',
    key=True,
    brief='C16 [[ncclGinGdakiGPUContext]] 存放在 GPU 显存里的核心对象！它集成了发送队列槽位并发预留/提交状态机（`sq_rsvd_index` / `sq_ready_index` / `sq_wqe_pi`）、硬件 WQE 显存环指针 `sq_wqe_daddr`、DBR 指针 `sq_dbrec`、网卡 BAR0 门铃寄存器 `sq_db`、4 个预计算大端 QPN+DS 加速常量以及内嵌完成队列 `cq_sq`！',
    what=(
        '如果你想彻底搞懂 GPU 核函数是如何在微秒内不经 CPU 发出一条 RDMA 数据包的，看懂这 30 个字段就够了：\n'
        '1. **多线程并发抢槽**：多个 CUDA 线程并发调用 `atomicAdd(&sq_rsvd_index, n)` 各自领走不冲突的 WQE 槽位区间；\n'
        '2. **高速填装 WQE**：把槽位索引按 `& sq_wqe_mask` 映到 `sq_wqe_daddr`，直接拿预先算好的 `sq_num_shift8_be_1ds..4ds` 填控制段（省掉每次热路径移位和大小端反转！）；\n'
        '3. **有序推进提交**：按序等待 `sq_ready_index` 追平，防止先抢到高序号槽位的线程把还没填完的低序号槽位提前按门铃发出去！\n'
        '4. **落盘 DBR + 敲门铃**：将最新 `sq_wqe_pi` 写入 `sq_dbrec[SND_DBR]`，系统级 Fence 后直接往 `sq_db`（PCIe BAR0 UAR 门铃或 `cpu_db` 代理标志）写一笔 64 位值，ConnectX 网卡瞬间抓包发往远端！\n'
        '注：中间 `rq_*` 字段为与完整版 DOCA GPUNetIO 保持布局兼容保留（GDAKI 单边发送路径不实际启用 RQ）。'
    ),
    life='由 Host 侧 `doca_gpu_verbs_export_qp()` 在 GPU 显存分配并填充（[[doca_gpu_verbs_qp.qp_gpu]]），经 `doca_gpu_verbs_create_qp_hl` / 扁平化拷贝传入 C16 [[ncclGinGdakiGPUContext]] 供核函数全程消费。',
    sections={
        'sq_rsvd_index': '发送队列 SQ 并发索引、预计算 QPN+DS 加速常量与门铃指针（16 项）',
        'rq_num': '接收队列 RQ 兼容字段（与完整版 DOCA GPUNetIO 保持布局对齐，10 项）',
        'cq_sq': '内嵌发送/接收完成队列与硬件处理策略（4 项）',
    },
    m={
        'sq_rsvd_index': '64 位原子预留游标：所有小于此值的发送 WQE 槽位均已被某 CUDA 线程领走正在填装。',
        'sq_ready_index': '64 位就绪水位线：所有小于此值的发送 WQE 槽位均已填装完毕，可以安全提交敲门铃。',
        'sq_wqe_pi': '64 位发送队列生产者索引（Producer Index）：已提交敲响网卡门铃的最新 WQE 计数。',
        'sq_num': 'ConnectX 网卡硬件分配的 24 位发送队列号（QPN）。',
        'sq_num_shift8': '预计算加速常量：`sq_num` 左移 8 位（主机序）。',
        'sq_num_shift8_be': '预计算加速常量：`sq_num` 左移 8 位后的大端序值（直接用于构造控制段 `qpn_ds`）。',
        'sq_num_shift8_be_1ds': '预计算常量：`(sq_num 左移 8) | 1` 的大端值（1 分段 WQE 直接填入 `qpn_ds`，零热路径计算！）。',
        'sq_num_shift8_be_2ds': '预计算常量：`(sq_num 左移 8) | 2` 的大端值（如 2 分段 `WAIT` 指令直接填入）。',
        'sq_num_shift8_be_3ds': '预计算常量：`(sq_num 左移 8) | 3` 的大端值（如 3 分段 `RDMA_WRITE` 直接填入）。',
        'sq_num_shift8_be_4ds': '预计算常量：`(sq_num 左移 8) | 4` 的大端值（如 4 分段 `ATOMIC` / 满载内联写直接填入）。',
        'sq_lock': '设备侧自旋锁整型字，多 CTA 共享本 QP 且需要互斥敲门铃/推进 `sq_ready_index` 时使用。',
        'sq_wqe_num': '发送队列总 WQEBB 槽位数（2 的幂，对应 [[env:NCCL_GIN_GDAKI_QP_DEPTH]]）。',
        'sq_wqe_mask': '发送队列环形掩码（`sq_wqe_num - 1`）。',
        'sq_wqe_daddr': '发送队列 WQE 环形缓冲区的 GPU 显存首地址指针。',
        'sq_dbrec': '指向 QP Doorbell Record（8 字节）的指针，敲门铃前必须把大端 16 位 `sq_wqe_pi` 写入 `sq_dbrec[1]`。',
        'sq_db': '指向网卡 UAR 门铃寄存器（GPU 直敲模式为映射到 GPU 地址空间的 NIC BAR0 寄存器；CPU 代理模式指向共享内存标志）的 64 位指针！',
        'rq_num': '兼容字段：接收队列号（GDAKI 单边模式不使用）。',
        'rq_wqe_pi': '兼容字段：接收队列生产者索引。',
        'rq_wqe_num': '兼容字段：接收队列槽位数。',
        'rq_wqe_mask': '兼容字段：接收队列环形掩码。',
        'rq_wqe_daddr': '兼容字段：接收队列 WQE 环地址。',
        'rq_dbrec': '兼容字段：接收队列 Doorbell Record 指针。',
        'rcv_wqe_size': '兼容字段：单条接收 WQE 字节大小。',
        'rq_rsvd_index': '兼容字段：接收队列预留索引。',
        'rq_ready_index': '兼容字段：接收队列就绪索引。',
        'rq_lock': '兼容字段：接收队列设备锁。',
        'cq_sq': '内嵌的发送完成队列句柄（[[doca_gpu_dev_verbs_cq]]），GPU 核函数轮询此处确认发包完成！',
        'cq_rq': '内嵌的接收完成队列句柄（[[doca_gpu_dev_verbs_cq]]，兼容保留）。',
        'nic_handler': '当前 QP 生效的门铃驱动模式（[[doca_gpu_dev_verbs_nic_handler]]：`GPU_SM_DB` / `GPU_SM_BF` / `CPU_PROXY`）。',
        'mem_type': '本队列缓冲区所属内存类型（[[doca_gpu_dev_verbs_mem_type]]）。',
    },
)


# ==============================================================================
# 第三部分：doca_error.h / doca_gpunetio.h / doca_gpunetio_high_level.h（8 个类型）
# ==============================================================================

N[1213] = dict(
    expect='doca_error',
    zh='DOCA SDK 统一返回状态与错误码枚举（doca_error_t，32 项）',
    brief='`doca_error.h` 定义的 DOCA GPUNetIO / DOCA Verbs 全部主机侧 API 统一返回码（0–31），在 C16 `gdaki.cc` 中经由 `DOCACHECK` 宏转换为 `ncclResult_t` 上报给 NCCL 核心！',
    what=(
        '与 NCCL 的 `ncclResult_t`（7 项）相比，DOCA 错误码划分得更精细（32 项），可以精确区分显存/堆内存耗尽、不支持 DMA-BUF/UAR、连接重置、队列满/空、驱动 devx 失败以及设备致命异常等故障根因。'
    ),
    life='作为 `doca_gpu_*` 与 `doca_verbs_*` 全部主机函数的返回值类型。',
    sections={
        'DOCA_SUCCESS': '1. 常规结果与参数/内存错误（0–8）',
        'DOCA_ERROR_TIME_OUT': '2. 超时、连接状态与并发锁错误（9–15）',
        'DOCA_ERROR_NOT_FOUND': '3. 查无设备、驱动/系统底层与状态异常（16–22）',
        'DOCA_ERROR_ALREADY_EXIST': '4. 队列容量、配置鉴权与致命硬件错误（23–31）',
    },
    m={
        'DOCA_SUCCESS': '`0`：操作成功完成。',
        'DOCA_ERROR_UNKNOWN': '`1`：未知错误。',
        'DOCA_ERROR_NOT_PERMITTED': '`2`：权限不足，不允许执行该操作。',
        'DOCA_ERROR_IN_USE': '`3`：目标资源正被占用。',
        'DOCA_ERROR_NOT_SUPPORTED': '`4`：当前硬件、驱动或固件不支持所请求的特性（例如旧卡不支持某 UAR/DMA-BUF 选项）。',
        'DOCA_ERROR_AGAIN': '`5`：资源暂时不可用，建议稍后重试（对应 POSIX `EAGAIN`）。',
        'DOCA_ERROR_INVALID_VALUE': '`6`：传入了非法参数（空指针、越界尺寸或无效枚举）。',
        'DOCA_ERROR_NO_MEMORY': '`7`：主机内存或 GPU 显存分配失败。',
        'DOCA_ERROR_INITIALIZATION': '`8`：子系统或设备句柄初始化失败。',
        'DOCA_ERROR_TIME_OUT': '`9`：等待资源或硬件响应超时。',
        'DOCA_ERROR_SHUTDOWN': '`10`：目标对象正在关闭或已关闭。',
        'DOCA_ERROR_CONNECTION_RESET': '`11`：连接被远端重置。',
        'DOCA_ERROR_CONNECTION_ABORTED': '`12`：连接被异常中止。',
        'DOCA_ERROR_CONNECTION_INPROGRESS': '`13`：异步连接正在建立过程中。',
        'DOCA_ERROR_NOT_CONNECTED': '`14`：对象尚未建立连接。',
        'DOCA_ERROR_NO_LOCK': '`15`：无法获取所需的内部锁。',
        'DOCA_ERROR_NOT_FOUND': '`16`：未找到目标设备（如给定 PCIe 地址找不到 GPU）或对象。',
        'DOCA_ERROR_IO_FAILED': '`17`：底层 I/O 或硬件读写失败。',
        'DOCA_ERROR_BAD_STATE': '`18`：对象当前所处状态不允许执行该操作（如未建链就发包）。',
        'DOCA_ERROR_UNSUPPORTED_VERSION': '`19`：库、驱动或协议版本不兼容。',
        'DOCA_ERROR_OPERATING_SYSTEM': '`20`：操作系统调用失败。',
        'DOCA_ERROR_DRIVER': '`21`：底层 `mlx5dv`/`devx`/CUDA 驱动调用返回错误。',
        'DOCA_ERROR_UNEXPECTED': '`22`：检测到不符合预期的内部异常情况。',
        'DOCA_ERROR_ALREADY_EXIST': '`23`：尝试创建或注册的对象已存在。',
        'DOCA_ERROR_FULL': '`24`：队列或表已满，无可用空间。',
        'DOCA_ERROR_EMPTY': '`25`：队列为空，无待读取条目。',
        'DOCA_ERROR_IN_PROGRESS': '`26`：异步操作仍在进行中。',
        'DOCA_ERROR_TOO_BIG': '`27`：请求的数据或容量超出硬件允许上限。',
        'DOCA_ERROR_AUTHENTICATION': '`28`：鉴权失败。',
        'DOCA_ERROR_BAD_CONFIG': '`29`：配置参数无效或互相冲突。',
        'DOCA_ERROR_SKIPPED': '`30`：当前结果有效，但部分先前输出数据已被跳过/丢弃。',
        'DOCA_ERROR_DEVICE_FATAL_ERROR': '`31`：网卡或 GPU 设备遭遇不可恢复的致命硬件故障。',
    },
)

N[1214] = dict(
    expect='doca_gpu_mem_type',
    zh='DOCA GPUNetIO 跨 CPU/GPU 内存分配类型枚举',
    brief='传给 `doca_gpu_mem_alloc()` 的三种内存可见性模式：纯 GPU 显存（`GPU`）、CPU 可经 GDRCopy BAR1 直访的 GPU 显存（`GPU_CPU`），以及 GPU 可直访的 Host 锁定内存（`CPU_GPU`）！',
    what=(
        'GDAKI 建链时需要分配多种不同可见性的内存（例如：WQE/CQE 环通常用 `GPU` 或 `GPU_CPU`；CPU Proxy 敲门铃时的共享 `cpu_db` 标志和 DBR 需要 CPU 与 GPU 双方都能零拷贝直接读写，就用 `GPU_CPU` 或 `CPU_GPU`），由下半章 `doca_gpunetio.cpp` 底层自动调用 CUDA 与 GDRCopy 完成映射！'
    ),
    life='作为 `mtype` 实参传给 `doca_gpu_mem_alloc()`。',
    m={
        'DOCA_GPU_MEM_TYPE_GPU': '`0`：纯 GPU 显存（仅输出 `memptr_gpu`，`memptr_cpu` 为 `NULL`，CPU 不可直接解引用）。',
        'DOCA_GPU_MEM_TYPE_GPU_CPU': '`1`：物理位于 GPU 显存，同时通过 GDRCopy BAR1 映射给 CPU 直接低延迟读写（同时输出 `memptr_gpu` 与 `memptr_cpu`）。',
        'DOCA_GPU_MEM_TYPE_CPU_GPU': '`2`：物理位于 Host 锁定系统内存，同时映射进 GPU 页表允许 GPU 核函数直接读写（同时输出 `memptr_gpu` 与 `memptr_cpu`）。',
    },
)

N[1215] = dict(
    expect='doca_gpu_verbs_qp',
    zh='Host 侧持有的 GPUNetIO 导出 QP 管理对象',
    key=True,
    brief='由 `doca_gpu_verbs_export_qp()` 创建并保存在 [[doca_gpu_verbs_qp_hl.qp_gverbs]] 中的 CPU 侧管理桥接体，成对持有 CPU 影子副本 `qp_cpu`、GPU 显存设备体 `qp_gpu` 以及 CPU Proxy 代理敲门铃所需的 `cpu_db`/`sq_db`/`sq_dbrec`！',
    what=(
        '在把底层 [[doca_verbs_qp]] 导出给 GPU 核函数使用之后，Host 侧仍然需要记住所有关联指针：\n'
        '- 当运行在 `CPU_PROXY` 模式（`cpu_proxy == true`）时，Host 侧进度线程持续轮询 `cpu_db` 与 `sq_wqe_pi_last` 的差值，一有新 WQE 就立刻代敲网卡门铃 `sq_db`；\n'
        '- 当 C16 [[gdaki_context]] 定期巡检链路健康时，也通过本对象去检查对应的 CQ 是否出现了错误 CQE 并输出 [[doca_gpu_verbs_qp_error_info]]！'
    ),
    life='由 `doca_gpu_verbs_export_qp()` 分配并托管于 [[doca_gpu_verbs_qp_hl.qp_gverbs]]，销毁时经 `doca_gpu_verbs_unexport_qp()` 释放。',
    m={
        'gpu_dev': '所属的 DOCA GPU 设备句柄（[[doca_gpu]]）。',
        'qp': '底层主机侧 DOCA Verbs QP 实体指针（[[doca_verbs_qp]]）。',
        'cpu_db': 'CPU 代理模式下的共享门铃通知槽指针（GPU 写最新 WQE 索引到此，CPU 代理线程轮询发现变化后代敲网卡）。',
        'sq_wqe_pi_last': 'CPU 代理线程上一次已经代敲过门铃的发送队列生产者索引，用于判断是否需要继续代敲。',
        'sq_db': '主机侧可直接写入的网卡 UAR 硬件发送门铃寄存器指针。',
        'sq_dbrec': '主机侧可访问的发送队列 Doorbell Record 指针。',
        'cpu_proxy': '布尔开关：`true` 表示启用 CPU 代理敲门铃模式（对应 `DOCA_GPUNETIO_VERBS_NIC_HANDLER_CPU_PROXY`）。',
        'sq_num_shift8_be': '预计算的发送队列号左移 8 位大端常量（供 CPU 代理构造门铃写值）。',
        'qp_cpu': '位于主机内存中的设备侧结构体镜像指针（[[doca_gpu_dev_verbs_qp]]），便于 Host 快速初始化与检查。',
        'qp_gpu': '位于 GPU 显存中的真实设备侧结构体指针（[[doca_gpu_dev_verbs_qp]]），直接交给 GPU 核函数使用！',
    },
)

N[1216] = dict(
    expect='doca_gpu_verbs_qp_error_info',
    zh='GDAKI QP 硬件错误 CQE 诊断摘要结构',
    brief='由 `doca_gpu_verbs_query_last_error()` 从错误 CQE（[[doca_gpunetio_ib_mlx5_err_cqe_ex]]）提炼出的主机侧可读故障报告，供 C16 GDAKI 异步错误巡检（受 [[env:NCCL_GIN_ERROR_QUERY_SEC]] 控制）快速上报断链或权限错误！',
    what=(
        'GPU 核函数发包一旦遇到网络断连或 `rkey` 错配，ConnectX 网卡就会往显存 CQ 里写一条错误 CQE。Host 巡检线程调用查询函数把硬件原始大端字段解包到本结构体里，只要 `has_error == true` 就能立即打印出精确的 `syndrome`、`vendor_err_synd` 和出错 `wqe_counter` 并中止故障通信域！'
    ),
    life='在 Host 侧错误轮询函数中于栈上声明并填充读取。',
    m={
        'has_error': '布尔标志：`true` 表示检测到错误 CQE，以下各错误诊断字段有效；`false` 表示队列健康无错。',
        'syndrome': '解码后的 MLX5 标准错误综合症码（与 [[doca_gpunetio_ib_mlx5_err_cqe_ex.syndrome]] 对应）。',
        'vendor_err_synd': '厂商私有固件错误综合症码。',
        'hw_err_synd': '底层硬件扩展错误综合症码。',
        'hw_synd_type': '硬件错误综合症类型编码。',
        'wqe_counter': '触发该错误的那条 WQE 在发送环中的序号。',
    },
)

N[1217] = dict(
    expect='doca_gpu_verbs_mem_reg_type',
    zh='GPUNetIO 队列显存 UMEM 注册方式枚举（DMA-BUF vs PeerMem）',
    brief='填入 [[doca_gpu_verbs_qp_init_attr_hl.mreg_type]]，决定把放在 GPU 显存中的 WQE 环、CQE 环和 DBR 注册给 ConnectX 网卡 UMEM 时，优先走 Linux 内核标准 **CUDA DMA-BUF** 还是传统 **`nvidia-peermem`**！',
    what=(
        '在现代 Linux 5.12+ 内核和 CUDA 11.7+ 上，DMA-BUF（对应 [[env:NCCL_DMABUF_ENABLE]]）无需额外加载专有内核模块 `nvidia-peermem` 即可让网卡直接 DMA 访问 GPU 显存；选 `DEFAULT` 时库会自动先试 DMA-BUF、不支持再优雅回退 PeerMem。'
    ),
    life='填入 [[doca_gpu_verbs_qp_init_attr_hl.mreg_type]] 传给 `doca_gpu_verbs_create_qp_hl()`。',
    m={
        'DOCA_GPUNETIO_VERBS_MEM_REG_TYPE_DEFAULT': '`0`：自动选择最适配当前内核/驱动的显存注册方式。',
        'DOCA_GPUNETIO_VERBS_MEM_REG_TYPE_CUDA_DMABUF': '`1`：强制使用标准 Linux DMA-BUF（`cuMemGetHandleForAddressRange` + `mlx5dv_devx_umem_reg_ex`）注册显存 UMEM。',
        'DOCA_GPUNETIO_VERBS_MEM_REG_TYPE_CUDA_PEERMEM': '`2`：强制使用传统 `nvidia-peermem` 方式注册显存 UMEM。',
        'DOCA_GPUNETIO_VERBS_MEM_REG_TYPE_MAX': '`3`：枚举上限哨兵值。',
    },
)

N[1218] = dict(
    expect='doca_gpu_verbs_qp_init_attr_hl',
    zh='GPUNetIO 高层一键创建 GDAKI QP 的初始化参数包',
    brief='传给 `doca_gpu_verbs_create_qp_hl()` 与 `doca_gpu_verbs_create_qp_group_hl()` 的极简 5 字段配置单，把复杂的显存分配、UMEM 注册、CQ/QP/UAR 创建和 GPU 导出全部隐藏在一次高层调用后面！',
    what=(
        '在 C16 `gdaki.cc` 里初始化每条跨机 GPU 直连通道时，NCCL 只需填好这张 5 字段小卡片：用哪张 GPU（`gpu_dev`）、挂在哪个 IB 保护域（`ibpd`）、发送环深度多少（`sq_nwqe`，来自 [[env:NCCL_GIN_GDAKI_QP_DEPTH]]）、怎么敲门铃（`nic_handler`，来自 [[env:NCCL_GIN_GDAKI_NIC_HANDLER]]）以及如何注册显存 UMEM（`mreg_type`），就能一键拿到完整的 [[doca_gpu_verbs_qp_hl]]！'
    ),
    life='在 C16 `gdaki_context` 建连阶段于栈上构造并传入。',
    m={
        'gpu_dev': '目标 GPU 的 DOCA 设备句柄（[[doca_gpu]]）。',
        'ibpd': '目标 ConnectX 网卡已分配的标准 Verbs 保护域指针（[[ibv_pd]]）。',
        'sq_nwqe': '请求的发送队列 WQE 槽位总数（由 [[env:NCCL_GIN_GDAKI_QP_DEPTH]] 指定）。',
        'nic_handler': '期望采用的网卡门铃处理器模式（[[doca_gpu_dev_verbs_nic_handler]]：`AUTO`/`CPU_PROXY`/`GPU_SM_DB`/`GPU_SM_BF`）。',
        'mreg_type': '队列显存 UMEM 注册机制（[[doca_gpu_verbs_mem_reg_type]]：`DEFAULT`/`DMABUF`/`PEERMEM`）。',
    },
)

N[1219] = dict(
    expect='doca_gpu_verbs_qp_hl',
    zh='GPUNetIO 高层一站式 GDAKI QP 全资源托管包（14 成员）',
    key=True,
    brief='由 `doca_gpu_verbs_create_qp_hl()` 创建并托管一条 GDAKI QP 背后**全部 14 项软硬件资源**的总容器：包括 CQ 显存环 + CQ UMEM + CQ DBR、QP 显存环 + QP UMEM + QP DBR、外部 UAR 门铃页以及最终导出给 GPU 的 `qp_gverbs`！',
    what=(
        '手动从零拼出一条能让 GPU 核函数直驱的 ConnectX QP 需要严格按序创建 10 多个底层对象（先在 GPU 上分配 CQE 环和 CQ DBR 并注册成两个 `doca_verbs_umem` → 创建 `doca_verbs_cq` → 再分配 SQ WQE 环和 QP DBR 注册成两个 UMEM → 分配 `doca_verbs_uar` 门铃页 → 创建 `doca_verbs_qp` → 导出成 `doca_gpu_verbs_qp`），销毁时还得严格逆序释放！\n'
        '`doca_gpu_verbs_qp_hl` 把这套完整资源链打包成一个干净的高层句柄，让 C16 [[gdaki_context]] 一键建、一键拆，彻底杜绝资源泄漏！'
    ),
    life='由 `doca_gpu_verbs_create_qp_hl()` 分配（或作为 [[doca_gpu_verbs_qp_group_hl]] 成员），随 GDAKI 通信域全程存活，退出时由 `doca_gpu_verbs_destroy_qp_hl()` 逆序全量回收。',
    sections={
        'gpu_dev': 'GPU 设备归属',
        'cq_sq': '发送完成队列 CQ 及其显存环 / DBR / UMEM 资源（5 项）',
        'qp': '队列对 QP 及其显存环 / DBR / UMEM / 门铃 UAR 与导出句柄（8 项）',
    },
    m={
        'gpu_dev': '所属的 DOCA GPU 设备句柄（[[doca_gpu]]）。',
        'cq_sq': '底层主机侧 DOCA Verbs 发送完成队列对象（[[doca_verbs_cq]]）。',
        'cq_sq_umem_gpu_ptr': 'CQ CQE 环形缓冲区在 GPU 显存上的起始地址。',
        'cq_sq_umem': '将 `cq_sq_umem_gpu_ptr` 注册给 ConnectX 网卡硬件的 UMEM 句柄（[[doca_verbs_umem]]）。',
        'cq_sq_umem_dbr_gpu_ptr': 'CQ Doorbell Record 在 GPU/共享内存上的地址。',
        'cq_sq_umem_dbr': '将 CQ DBR 注册给网卡硬件的 UMEM 句柄（[[doca_verbs_umem]]）。',
        'qp': '底层主机侧 DOCA Verbs 队列对对象（[[doca_verbs_qp]]）。',
        'qp_umem_gpu_ptr': 'QP 发送 WQE 环形缓冲区在 GPU 显存上的起始地址。',
        'qp_umem': '将 `qp_umem_gpu_ptr` 注册给 ConnectX 网卡硬件的 UMEM 句柄（[[doca_verbs_umem]]）。',
        'qp_umem_dbr_gpu_ptr': 'QP Doorbell Record 在 GPU/共享内存上的地址。',
        'qp_umem_dbr': '将 QP DBR 注册给网卡硬件的 UMEM 句柄（[[doca_verbs_umem]]）。',
        'external_uar': '为该 QP 分配并映射的网卡门铃页对象（[[doca_verbs_uar]]，支持 BlueFlame / Non-Cache 独占门铃）。',
        'nic_handler': '最终协商生效的网卡门铃驱动模式（[[doca_gpu_dev_verbs_nic_handler]]）。',
        'qp_gverbs': '导出给 GPU 核函数与 CPU Proxy 使用的桥接句柄（[[doca_gpu_verbs_qp]]，内含 `qp_gpu` 显存指针）。',
    },
)

N[1220] = dict(
    expect='doca_gpu_verbs_qp_group_hl',
    zh='GPUNetIO 高层主/伴随双 QP 组合包（共享 UAR，支持 Core-Direct）',
    brief='由 `doca_gpu_verbs_create_qp_group_hl()` 一次创建的成对 GDAKI QP（主数据 QP `qp_main` + 伴随控制 QP `qp_companion`），两条 QP 共享同一个硬件 UAR 门铃页，专门支撑网卡硬件级 Core-Direct `WAIT` 编排！',
    what=(
        '某些高级 GPU 直驱通信模式需要把“数据流”和“跨队列硬件 WAIT/同步流”拆到两条共享同一 UAR 门铃页的配对 QP 上执行；本结构体将两者捆绑管理，确保创建、共享 UAR 与销毁生命周期完全同步。'
    ),
    life='由 `doca_gpu_verbs_create_qp_group_hl()` 创建并由 `doca_gpu_verbs_destroy_qp_group_hl()` 销毁。',
    m={
        'qp_main': '主 GDAKI QP 全资源托管包（[[doca_gpu_verbs_qp_hl]]），负责常规数据面 RDMA 发送。',
        'qp_companion': '伴随 GDAKI QP 全资源托管包（[[doca_gpu_verbs_qp_hl]]），与 `qp_main` 共享 UAR，负责 Core-Direct 硬件同步/辅助操作。',
    },
)


# ==============================================================================
# 第四部分：doca_verbs.h — DOCA Verbs 主机侧建链枚举与 GID（8 个类型）
# ==============================================================================

N[1221] = dict(
    expect='doca_verbs_qp_state',
    zh='DOCA Verbs QP 状态机枚举（RST→INIT→RTR→RTS→ERR）',
    brief='`doca_verbs.h` 定义的简化 5 态 QP 状态机枚举，在 `doca_verbs_qp_modify()` 推进 GDAKI RC QP 建链时使用，直接对应底层 PRM 的 `MLX5_QPC_STATE_*` 硬件编码！',
    what=(
        '与标准 Verbs [[ibv_qp_state]] 语义完全一致（`RST → INIT → RTR → RTS`，异常跌入 `ERR`），只是省略了 GDAKI 不使用的 `SQD`/`SQE` 中间态，且枚举值恰好与 ConnectX 固件 QPC 状态码对齐。'
    ),
    life='通过 `doca_verbs_qp_attr_set_next_state()` 传入 `doca_verbs_qp_modify()`。',
    m={
        'DOCA_VERBS_QP_STATE_RST': '`0x0`：复位初始态（Reset）。',
        'DOCA_VERBS_QP_STATE_INIT': '`0x1`：已初始化态（绑定物理口、P_Key 与远程读写权限）。',
        'DOCA_VERBS_QP_STATE_RTR': '`0x2`：接收就绪态（Ready To Receive，已配置对端 QPN、AH 路由与 MTU）。',
        'DOCA_VERBS_QP_STATE_RTS': '`0x3`：发送就绪态（Ready To Send，已配置超时重传与 SQ PSN，全双工激活！）。',
        'DOCA_VERBS_QP_STATE_ERR': '`0x4`：硬件错误态（不可继续发包，须重置或销毁）。',
    },
)

N[1222] = dict(
    expect='doca_verbs_addr_type',
    zh='DOCA Verbs 对端地址类型枚举（IPv4/IPv6 RoCE vs IB）',
    brief='在 `doca_verbs_ah_attr_set_addr_type()` 配置 GDAKI QP 远端路由时，显式区分目标链路属于 RoCE IPv4、RoCE IPv6、跨子网带 GRH 的 InfiniBand 还是同子网无 GRH 的原生 InfiniBand！',
    what=(
        '标准 Verbs 靠 `is_global` 布尔位结合链路层隐式推导路由头类型；DOCA Verbs 把 4 种物理路由模式直接明文化为独立枚举，方便底层构造 `mlx5` QPC 地址段（Primary Address Path）！'
    ),
    life='通过 `doca_verbs_ah_attr_set_addr_type()` 写入地址向量属性，在 `INIT → RTR` 建链时生效。',
    m={
        'DOCA_VERBS_ADDR_TYPE_IPv4': 'RoCEv2 IPv4 路由地址（GID 末尾 4 字节为 IPv4 地址，以太网链路层）。',
        'DOCA_VERBS_ADDR_TYPE_IPv6': 'RoCEv2 IPv6 路由地址（完整 128 位 IPv6 GID，以太网链路层）。',
        'DOCA_VERBS_ADDR_TYPE_IB_GRH': '携带 40 字节全局路由头（GRH）的 InfiniBand 跨子网路由模式。',
        'DOCA_VERBS_ADDR_TYPE_IB_NO_GRH': '纯同子网 InfiniBand 直连模式（仅凭 16 位 LID 路由，不带 GRH）。',
    },
)

N[1223] = dict(
    expect='doca_verbs_mtu_size',
    zh='DOCA Verbs 路径 MTU 尺寸档位枚举',
    brief='配置 GDAKI QP `INIT → RTR` 路径最大传输单元的 6 档编码（256 B 到 4 KiB 及原始以太网），注意其枚举值从 `0` 起步（与标准 [[ibv_mtu]] 从 `1` 起步相差 1，底层写硬件 QPC 时会自动映射为 `MLX5_QPC_MTU_*`）！',
    what=(
        '在 C16 `gdaki.cc` 建连时，需把两端端口协商得到的 `ibv_mtu` 转换为本枚举传入 `doca_verbs_qp_attr_set_path_mtu()`。'
    ),
    life='在 QP 建链阶段传入 `doca_verbs_qp_attr_set_path_mtu()`。',
    m={
        'DOCA_VERBS_MTU_SIZE_256_BYTES': '`0x0`：单包最大有效载荷 256 字节。',
        'DOCA_VERBS_MTU_SIZE_512_BYTES': '`0x1`：单包最大有效载荷 512 字节。',
        'DOCA_VERBS_MTU_SIZE_1K_BYTES': '`0x2`：单包最大有效载荷 1024 字节。',
        'DOCA_VERBS_MTU_SIZE_2K_BYTES': '`0x3`：单包最大有效载荷 2048 字节。',
        'DOCA_VERBS_MTU_SIZE_4K_BYTES': '`0x4`：单包最大有效载荷 4096 字节（高性能 IB 与巨型帧 RoCE 标配）。',
        'DOCA_VERBS_MTU_SIZE_RAW_ETHERNET': '`0x5`：保留项，用于 Raw Ethernet QP。',
    },
)

N[1224] = dict(
    expect='doca_verbs_uar_allocation_type',
    zh='DOCA Verbs 网卡门铃页（UAR）分配模式枚举',
    key=True,
    brief='决定调用 `mlx5dv_devx_alloc_uar()` 向 ConnectX 网卡申请用户访问区域（UAR 门铃 MMIO 页）时的硬件缓存与独占策略——直接支撑 `GPU_SM_BF`（BlueFlame）与 `GPU_SM_DB`（Non-Cache / Dedicated）两种 GPU 敲门铃路径！',
    what=(
        'ConnectX 网卡把每个 UAR 映射成一页 4 KiB PCIe BAR0 MMIO 寄存器空间，专门用于敲发送门铃：\n'
        '- **`BLUEFLAME`（0）**：写合并（Write-Combining）映射，可把 64B WQE 直接推入网卡内部 BlueFlame 缓存以换取超低延迟；\n'
        '- **`NONCACHE`（1）**：非缓存（Uncached）普通门铃映射，多 QP 可共享且写序严格；\n'
        '- **`NONCACHE_DEDICATED`（2）**：独占式非缓存门铃页（对应 `MLX5DV_UAR_ALLOC_TYPE_NC_DEDICATED`），专给单条或单组 GDAKI QP 独享，彻底消除跨 QP 的门铃页锁竞争与总线干扰！'
    ),
    life='传入 `doca_verbs_uar_create()` 分配 [[doca_verbs_uar]]（进而挂入 [[doca_gpu_verbs_qp_hl.external_uar]]）。',
    m={
        'DOCA_VERBS_UAR_ALLOCATION_TYPE_BLUEFLAME': '`0`：BlueFlame 写合并门铃页模式（支撑 `GPU_SM_BF`）。',
        'DOCA_VERBS_UAR_ALLOCATION_TYPE_NONCACHE': '`1`：非缓存常规门铃页模式（支撑 `GPU_SM_DB`）。',
        'DOCA_VERBS_UAR_ALLOCATION_TYPE_NONCACHE_DEDICATED': '`2`：独占非缓存门铃页模式（避免门铃竞争，不支持时自动回退常规 Non-Cache）。',
    },
)

N[1225] = dict(
    expect='doca_verbs_cq_overrun',
    zh='DOCA Verbs 完成队列溢出容忍策略枚举（Ignore Overrun）',
    brief='控制创建底层 MLX5 CQ 时是否置位硬件“忽略溢出（Overrun Ignore, `oi`）”位——开启后，即使 GPU 核函数暂时没消费旧 CQE，新 CQE 也会静默覆盖环槽而不会把 CQ 打入不可恢复的致命错误态！',
    what=(
        '对应 [[mlx5_ifc_cqc_bits.oi]] 位：在纯单边高频发包且只关心最新完成水位（例如周期性刷盘而不是逐条取 CQE）的 GDAKI 场景下，开启 `ENABLE_OVERRUN` 可防止 CQ 意外溢出导致整条链路崩毁！'
    ),
    life='创建 [[doca_verbs_cq]] 时配置，最终写入硬件 [[mlx5_ifc_cqc_bits.oi]]。',
    m={
        'DOCA_VERBS_CQ_DISABLE_OVERRUN': '`0`：默认关闭溢出容忍（CQ 满时触发硬件 `CQ_ERR` 致命异常）。',
        'DOCA_VERBS_CQ_ENABLE_OVERRUN': '`1`：开启溢出容忍（硬件直接循环覆盖旧 CQE 槽位，不报 CQ 溢出错误）。',
    },
)

N[1226] = dict(
    expect='doca_verbs_srq_type',
    zh='DOCA Verbs 共享接收队列（SRQ）底层存储布局枚举',
    brief='指定创建 DOCA Verbs SRQ 时底层硬件 WQE 环采用链表式（Linked List）还是连续环形数组（Contiguous）布局。',
    what=(
        'ConnectX 硬件支持两种 SRQ 存储组织方式，连续环形（Contiguous）便于 GPU 按索引直接寻址，链表式（Linked List）适合传统动态回收。'
    ),
    life='创建 DOCA Verbs SRQ 时作为初始化属性传入。',
    m={
        'DOCA_VERBS_SRQ_TYPE_LINKED_LIST': '`0`：链表式 SRQ 布局（每条接收 WQE 头部带下一槽位索引）。',
        'DOCA_VERBS_SRQ_TYPE_CONTIGUOUS': '`1`：连续环形数组式 SRQ 布局（按顺序下标直接访问）。',
    },
)

N[1227] = dict(
    expect='doca_verbs_qp_atomic_type',
    zh='DOCA Verbs QP 远程原子操作宽度模式枚举',
    brief='在通过 `mlx5dv_devx` 修改硬件 QPC 时配置该 QP 支持的原子操作粒度（禁用、标准 IB 规范还是高达 8 字节原子），使 GDAKI 跨机 `ATOMIC_FA` 信号指令能够被对端网卡硬件正确执行！',
    what=(
        '在 C16 GDAKI 建链时，若需要跨机远程原子加（`ncclGinSignal`），必须把 QP 原子模式开启为 `IB_SPEC` 或 `UP_TO_8BYTES`，否则对端收到原子报文会直接拒收并报错误 CQE。'
    ),
    life='写入 DOCA Verbs QP 修改属性，最终编码进 ConnectX 硬件 QPC 的 `atomic_mode` 位域。',
    m={
        'DOCA_VERBS_QP_ATOMIC_MODE_NONE': '`0x0`：禁用该 QP 的远程 RDMA 原子操作。',
        'DOCA_VERBS_QP_ATOMIC_MODE_IB_SPEC': '`0x1`：按标准 InfiniBand 规范启用 8 字节原子操作（CAS / FAA）。',
        'DOCA_VERBS_QP_ATOMIC_MODE_UP_TO_8BYTES': '`0x3`：显式启用最大 8 字节宽度的硬件原子操作模式。',
    },
)

N[1228] = dict(
    expect='doca_verbs_gid',
    zh='DOCA Verbs 16 字节全局标识符包装结构',
    brief='`doca_verbs.h` 对 128 位 GID 地址的极简包装（仅含 `uint8_t raw[16]`），与标准 Verbs [[ibv_gid.raw]] 字节逐位一致，在 C16 `gdaki.cc` 配置远端地址向量（AH）时直接拷贝填入！',
    what=(
        '用于 `doca_verbs_ah_attr_set_gid()` 设置目标 GID（与 [[env:NCCL_IB_GID_INDEX]] 选出的对端 GID 一一对应）。'
    ),
    life='在 QP 建链配置对端 AH 路由时于栈上临时构造传入。',
    m={
        'raw': '16 字节（`DOCA_VERBS_GID_BYTE_LENGTH`）网络字节序原始 GID 字节数组。',
    },
)


# ==============================================================================
# 第五部分：mlx5_prm.h — ConnectX MLX5 PRM 硬件命令常量、CQC 位域与错误 CQE（10 个类型）
# ==============================================================================

N[1572] = dict(
    expect='匿名枚举@mlx5_prm.h:39',
    zh='MLX5 PRM：CQE 硬件条目尺寸编码（64B / 128B）',
    brief='ConnectX PRM 硬件命令中指定完成队列条目大小的编码常量（常规采用 64 字节 `MLX5_CQE_SIZE_64B`）。',
    what=(
        '与 [[mlx5_ifc_cqc_bits.cqe_sz]] 配合使用，决定每个 CQE 占用 64 字节还是 128 字节（部分大缓存行架构如 Power/ARM 可选 128B 避免伪共享）。'
    ),
    life='构造 `DEVX` 创建 CQ 硬件命令时使用。',
    m={
        'MLX5_CQE_SIZE_64B': '`0x0`：单个 CQE 占 64 字节（对应 [[doca_gpunetio_ib_mlx5_cqe64]]）。',
        'MLX5_CQE_SIZE_128B': '`0x1`：单个 CQE 占 128 字节。',
    },
)

N[1573] = dict(
    expect='匿名枚举@mlx5_prm.h:44',
    zh='MLX5 PRM：QP 接收队列类型编码（常规 / SRQ / 零长度 RQ）',
    brief='向 ConnectX 固件创建 QP 时写入 QPC `rq_type` 位域的编码常量——GDAKI 单边发送 QP 可直接设 `ZERO_SIZE_RQ`（`0x3`）省去整个接收队列显存！',
    what=(
        '标准 `libibverbs` 很难优雅地创建真正“零接收队列”且完全放在 GPU 显存的 QP；通过 `mlx5dv_devx_obj_create` 直接填写 PRM 的 `MLX5_QPC_RQ_TYPE_ZERO_SIZE_RQ`，可以干净地创建纯发送单边 QP！'
    ),
    life='在 `doca_verbs_qp.cpp` 构造 `CREATE_QP` 硬件 PRM 命令时填入 QPC 位域。',
    m={
        'MLX5_QPC_RQ_TYPE_REGULAR': '`0x0`：QP 拥有独立的常规接收队列（RQ）。',
        'MLX5_QPC_RQ_TYPE_SRQ_RMP_XRC_SRQ_XRQ': '`0x1`：QP 绑定到共享接收队列（SRQ / RMP / XRC SRQ）。',
        'MLX5_QPC_RQ_TYPE_ZERO_SIZE_RQ': '`0x3`：零长度接收队列（不分配任何 RQ 内存，专供纯单边发送 QP 使用！）。',
    },
)

N[1574] = dict(
    expect='匿名枚举@mlx5_prm.h:50',
    zh='MLX5 PRM：RoCE 地址表项协议版本编码（v1 / v1.5 / v2）',
    brief='ConnectX 网卡 RoCE 地址布局中的协议版本号硬件编码，用于区分二层 RoCEv1 与三层 UDP 封装的 RoCEv2（对应 [[env:NCCL_IB_ROCE_VERSION_NUM]]）。',
    what=(
        '在查询或配置 RoCE 地址上下文时识别该 GID 槽位跑的是 RoCEv1 还是 RoCEv2（现代以太网 AI 集群几乎全部为 `VERSION_2_0`）。'
    ),
    life='PRM 硬件常量，供底层地址解析与 QPC 建链使用。',
    m={
        'MLX5_ROCE_ADDR_LAYOUT_ROCE_VERSION_VERSION_1_0': '`0x0`：RoCE v1.0（纯二层以太网帧，不可跨三层路由）。',
        'MLX5_ROCE_ADDR_LAYOUT_ROCE_VERSION_VERSION_1_5': '`0x1`：过渡版 RoCE v1.5（基于 IP 协议号封装）。',
        'MLX5_ROCE_ADDR_LAYOUT_ROCE_VERSION_VERSION_2_0': '`0x2`：标准 RoCE v2.0（基于 UDP 4791 端口封装，支持跨三层路由与 DSCP/ECN 流控！）。',
    },
)

N[1575] = dict(
    expect='匿名枚举@mlx5_prm.h:56',
    zh='MLX5 PRM：QPC 路径 MTU 硬件编码（256B 到 8KB / Raw Eth）',
    brief='写入 ConnectX 固件 QPC `mtu` 位域的硬件编码值（1–7），由 [[doca_verbs_mtu_size]] 映射而来。',
    what=(
        '与标准 [[ibv_mtu]] 的 1–5 数值完全对齐，并额外定义了 8 KiB 与 Raw Ethernet 硬件编码。'
    ),
    life='在 `doca_verbs_qp.cpp` 下发 `INIT2RTR_QP` 固件命令时填入 QPC。',
    m={
        'MLX5_QPC_MTU_256_BYTES': '`0x1`：256 字节 MTU。',
        'MLX5_QPC_MTU_512_BYTES': '`0x2`：512 字节 MTU。',
        'MLX5_QPC_MTU_1K_BYTES': '`0x3`：1024 字节 MTU。',
        'MLX5_QPC_MTU_2K_BYTES': '`0x4`：2048 字节 MTU。',
        'MLX5_QPC_MTU_4K_BYTES': '`0x5`：4096 字节 MTU。',
        'MLX5_QPC_MTU_8K_BYTES': '`0x6`：8192 字节 MTU。',
        'MLX5_QPC_MTU_RAW_ETHERNET_QP': '`0x7`：原始以太网 QP 专用 MTU 编码。',
    },
)

N[1576] = dict(
    expect='匿名枚举@mlx5_prm.h:66',
    zh='MLX5 PRM：QPC 硬件状态机编码（RST 到 ERR）',
    brief='ConnectX 固件 QP 上下文（QPC）内部记录的 7 种硬件状态编码，供查询 QP 硬件状态与执行状态机转换命令核对。',
    what=(
        '对应 [[ibv_qp_state]] 与 [[doca_verbs_qp_state]] 在 ConnectX 芯片固件内部的原始数值。'
    ),
    life='在 `QUERY_QP` / `MODIFY_QP` 等 PRM 固件命令交互中使用。',
    m={
        'MLX5_QPC_STATE_RST': '`0x0`：复位态。',
        'MLX5_QPC_STATE_INIT': '`0x1`：初始化态。',
        'MLX5_QPC_STATE_RTR': '`0x2`：接收就绪态。',
        'MLX5_QPC_STATE_RTS': '`0x3`：发送就绪态。',
        'MLX5_QPC_STATE_SQER': '`0x4`：发送队列错误态（SQ Error）。',
        'MLX5_QPC_STATE_SQDRAINED': '`0x5`：发送队列排空态（SQ Drained）。',
        'MLX5_QPC_STATE_ERR': '`0x6`：致命错误态。',
    },
)

N[1577] = dict(
    expect='匿名枚举@mlx5_prm.h:76',
    zh='MLX5 PRM：CQC 64 字节 CQE 尺寸编码常量',
    brief='写入 [[mlx5_ifc_cqc_bits.cqe_sz]] 的 64 字节 CQE 固件编码常量（`0x0`）。',
    what=(
        '供 `doca_verbs_cq.cpp` 填充 [[mlx5_ifc_cqc_bits.cqe_sz]] 时使用。'
    ),
    life='构造 `CREATE_CQ` 固件命令时的编译期常量。',
    m={
        'MLX5_CQC_CQE_SZ_BYTES_64': '`0x0`：指示硬件每个 CQE 按 64 字节布局写入。',
    },
)

N[1578] = dict(
    expect='匿名枚举@mlx5_prm.h:80',
    zh='MLX5 PRM：CQ Doorbell Record 双 32 位槽位下标',
    brief='每个 ConnectX CQ 的 8 字节 Doorbell Record 分为两个大端 32 位整型：下标 `0` 写软件已消费序号（`SET_CI`），下标 `1` 写武装中断门铃（`ARM_DB`）！',
    what=(
        'GPU 核函数或 Host 消费完 CQE 后，把最新 24 位 `cqe_ci` 写入 `dbrec[MLX5_CQ_SET_CI]`，告知网卡可以回收并覆写这些 CQE 槽位。'
    ),
    life='索引 CQ Doorbell Record 数组 `dbrec[]`。',
    m={
        'MLX5_CQ_SET_CI': '`0`：CQ 消费者索引（Consumer Index）写入槽位下标。',
        'MLX5_CQ_ARM_DB': '`1`：CQ 中断武装门铃（Arm Doorbell）写入槽位下标。',
    },
)

N[1579] = dict(
    expect='mlx5_ifc_cqc_bits',
    zh='MLX5 PRM：完成队列硬件上下文位域布局（CQC，46 个位段）',
    key=True,
    brief='ConnectX 网卡固件规范（PRM）中 **CQ Context（完成队列上下文）** 的逐比特位域蓝图（用 `uint8_t field[比特数]` 表达位宽，配合 `DEVX_SET`/`DEVX_GET` 宏读写）！`doca_verbs_cq.cpp` 正是靠它把 GPU 显存上的 `dbr_umem_id`、队列深度 `log_cq_size` 和溢出容忍 `oi` 直接写进网卡芯片！',
    what=(
        '初学者第一次见到 `mlx5_ifc_*_bits` 里全是 `uint8_t foo[0x5]` 会非常困惑——**注意这里的数组长度不是字节数，而是比特（bit）数！**\n'
        '这是 NVIDIA/Mellanox `mlx5` 驱动和 DOCA 经典的 **PRM 位域 DSL 写法**：永远不直接实例化它读写内存，而是只拿 `offsetof`/`sizeof` 在编译期算出精确的比特偏移与宽度，再由 `DEVX_SET(cqc, ptr, log_cq_size, val)` 宏安全地往真实命令缓冲区按大端位偏移打包！\n'
        '在创建 GDAKI 显存 CQ 时最关键的 6 个字段是：`cqe_sz`（64B）、`oi`（溢出容忍）、`log_cq_size`（槽位数对数）、`dbr_umem_valid` + `dbr_umem_id` + `dbr_addr`（把 CQ Doorbell Record 指向 GPU 显存 UMEM！）、`uar_page` 与 `c_eqn`！'
    ),
    life='纯编译期 PRM 位域描述符，作为 [[mlx5_ifc_create_cq_in_bits.cq_context]] 的子结构由 `DEVX_SET` 宏操作。',
    sections={
        'status': '基础状态、CQE 尺寸/压缩、溢出容忍（oi）与 DBR UMEM ID（17 项）',
        'reserved_at_40': '页偏移、时间戳格式、队列大小（log_cq_size）与 UAR 页（9 项）',
        'reserved_at_80': '中断节流（Moderation）、事件队列号（c_eqn）与页大小（8 项）',
        'reserved_at_100': '通知/消费/生产计数器、进程隔离与 DBR 偏移地址（12 项）',
    },
    m={
        'status': '4 bit：CQ 当前硬件运行状态（正常 / 溢出出错等）。',
        'as_notify': '1 bit：是否启用异步完成通知。',
        'initiator_src_dct': '1 bit：发起端源 DCT 标记支持位。',
        'dbr_umem_valid': '1 bit：设为 `1` 表示本 CQ 的 Doorbell Record 位于用户态注册的 UMEM（如 GPU 显存）中并启用下方 `dbr_umem_id`！',
        'reserved_at_7': '1 bit：硬件保留位（偏移 0x7）。',
        'cqe_sz': '3 bit：CQE 条目尺寸编码（`0` 表示 64 字节 `MLX5_CQC_CQE_SZ_BYTES_64`）。',
        'cc': '1 bit：Collapsed CQ（折叠模式，所有完成都覆写到第 0 号 CQE 槽）。',
        'reserved_at_c': '1 bit：硬件保留位（偏移 0xc）。',
        'scqe_break_moderation_en': '1 bit：收到 Solicited CQE 时是否立刻打破中断节流立刻上报。',
        'oi': '1 bit：Overrun Ignore（溢出忽略开关！对应 [[doca_verbs_cq_overrun]]，置 `1` 允许环形覆写旧 CQE 而不报错）。',
        'cq_period_mode': '2 bit：中断合并计时器触发模式（从首包起算或从每个 CQE 起算）。',
        'cqe_comp_en': '1 bit：CQE 硬件压缩（Compression）使能位（把连续相似 CQE 压缩为 Mini-CQE）。',
        'mini_cqe_res_format': '2 bit：启用 CQE 压缩时 Mini-CQE 的内容格式编码。',
        'st': '4 bit：CQ 通知状态机（未武装 / 已武装等）。',
        'reserved_at_18': '1 bit：硬件保留位（偏移 0x18）。',
        'cqe_comp_layout': '7 bit：CQE 压缩扩展布局模式。',
        'dbr_umem_id': '32 bit：承载 CQ Doorbell Record 的硬件 UMEM ID（由 `mlx5dv_devx_umem_reg` 返回，对应 [[doca_gpu_verbs_qp_hl.cq_sq_umem_dbr]]）。',
        'reserved_at_40': '20 bit：硬件保留位（偏移 0x40）。',
        'page_offset': '6 bit：CQ 缓冲区在起始硬件页内的 64 字节对齐页内偏移。',
        'reserved_at_5a': '2 bit：硬件保留位（偏移 0x5a）。',
        'mini_cqe_res_format_ext': '2 bit：Mini-CQE 格式扩展位。',
        'cq_timestamp_format': '2 bit：CQE `timestamp` 字段的时钟格式（免费运行周期计数或实时纳秒时钟）。',
        'reserved_at_60': '3 bit：硬件保留位（偏移 0x60）。',
        'log_cq_size': '5 bit：CQ 容量的以 2 为底对数（即实际槽位数为 2 的 `log_cq_size` 次方）。',
        'uar_page': '24 bit：关联的 UAR 门铃页号（来自 [[doca_verbs_uar]]，用于 CQ Arm 门铃）。',
        'reserved_at_80': '4 bit：硬件保留位（偏移 0x80）。',
        'cq_period': '12 bit：中断合并最大等待微秒数（Moderation Period）。',
        'cq_max_count': '16 bit：中断合并最大累积 CQE 数量阈值。',
        'reserved_at_a0': '24 bit：硬件保留位（偏移 0xa0）。',
        'c_eqn': '8 bit：接收该 CQ 完成中断事件的目标事件队列编号（Completion EQN）。',
        'reserved_at_c0': '3 bit：硬件保留位（偏移 0xc0）。',
        'log_page_size': '5 bit：CQ 底层内存页大小的对数偏移（以 4 KiB 为基准，即页大小 = 4 KiB 乘 2 的 `log_page_size` 次方）。',
        'reserved_at_c8': '24 bit：硬件保留位（偏移 0xc8）。',
        'reserved_at_e0': '32 bit：硬件保留位（偏移 0xe0）。',
        'reserved_at_100': '8 bit：硬件保留位（偏移 0x100）。',
        'last_notified_index': '24 bit：上一次触发事件通知时的 CQE 索引。',
        'reserved_at_120': '8 bit：硬件保留位（偏移 0x120）。',
        'last_solicit_index': '24 bit：上一次触发 Solicited 通知时的 CQE 索引。',
        'reserved_at_140': '8 bit：硬件保留位（偏移 0x140）。',
        'consumer_counter': '24 bit：硬件记录的当前消费者索引（CI）。',
        'reserved_at_160': '8 bit：硬件保留位（偏移 0x160）。',
        'producer_counter': '24 bit：硬件维护的当前生产者索引（PI，每写入一条 CQE 自增 1）。',
        'local_partition_id': '12 bit：本地多租户分区标识。',
        'process_id': '20 bit：进程/地址空间隔离标识。',
        'reserved_at_1A0': '32 bit：硬件保留位（偏移 0x1a0）。',
        'dbr_addr': '64 bit：CQ Doorbell Record 在 `dbr_umem_id` 内的字节偏移（启用 UMEM 时填相对偏移，否则填物理地址）。',
    },
)

N[1580] = dict(
    expect='mlx5_ifc_create_cq_in_bits',
    zh='MLX5 PRM：CREATE_CQ 固件输入命令位域布局（12 个位段）',
    brief='通过 `mlx5dv_devx_obj_create()` 向 ConnectX 固件发送 `MLX5_CMD_OP_CREATE_CQ` 命令的完整输入信箱位域模板，包裹了 [[mlx5_ifc_cqc_bits]] 并把 GPU 显存上的 `cq_umem_id` 直接绑定为 CQ 硬件存储环！',
    what=(
        '正是依靠这条底层 DEVX 固件命令，DOCA Verbs 才能跳过标准 `ibv_create_cq()`（它只能把 CQ 放在 CPU 内存），直接把整个 CQE 环形缓冲区安放在 **GPU 显存的 UMEM**（`cq_umem_valid = 1` + `cq_umem_id`）里，让 GPU 核函数本地零跨 PCIe 极速轮询完成事件！'
    ),
    life='纯编译期 PRM 位域描述符，在 `doca_verbs_cq.cpp` 创建硬件 CQ 时经 `DEVX_SET` 打包提交给固件。',
    m={
        'opcode': '16 bit：固件命令操作码，创建 CQ 时填 `MLX5_CMD_OP_CREATE_CQ`。',
        'uid': '16 bit：用户上下文隔离 ID（User ID）。',
        'reserved_at_20': '16 bit：硬件保留位（偏移 0x20）。',
        'op_mod': '16 bit：命令操作修饰符（默认 `0`）。',
        'reserved_at_40': '64 bit：硬件保留位（偏移 0x40）。',
        'cq_context': '内嵌的完整 CQ 硬件上下文位域结构（[[mlx5_ifc_cqc_bits]]）。',
        'cq_umem_offset': '64 bit：CQE 环形缓冲区在 `cq_umem_id` 内的起始字节偏移（通常为 `0`）。',
        'cq_umem_id': '32 bit：承载 CQE 环形缓冲区的 GPU 显存 UMEM 硬件 ID（对应 [[doca_gpu_verbs_qp_hl.cq_sq_umem]]）。',
        'cq_umem_valid': '1 bit：置 `1` 告知固件从 `cq_umem_id` 映射 CQE 环（而不读取末尾内核物理页列表 `pas[]`）。',
        'reserved_at_2e1': '31 bit：硬件保留位（偏移 0x2e1）。',
        'reserved_at_300': '1408 bit（0x580）：固件命令对齐保留区。',
        'pas': '柔性位数组：非 UMEM 传统模式下存放物理页地址列表（Physical Address List）；启用 `cq_umem_valid = 1` 时为空。',
    },
)

N[1581] = dict(
    expect='mlx5_err_cqe_ex',
    zh='MLX5 PRM：64 字节扩展错误 CQE（Host PRM 头文件镜像）',
    brief='`include/host/mlx5_prm.h` 定义的 64 字节 ConnectX 硬件错误 CQE 结构体，与公共头 [[doca_gpunetio_ib_mlx5_err_cqe_ex]] 布局完全一致，供 Host 侧 `doca-gpunetio` 错误解析代码读取硬件故障综合症码！',
    what=(
        '当 Host 侧检查 GDAKI CQ 发现某条 CQE 为错误完成时，按本结构读取 `syndrome`、`vendor_err_synd`、`hw_err_synd`、`hw_synd_type` 和 `wqe_counter` 并填入 [[doca_gpu_verbs_qp_error_info]] 汇报给上层。'
    ),
    life='指向错误 CQE 64 字节槽位的只读解析视图。',
    m={
        'rsvd0': '前 32 字节硬件保留区。',
        'srqn': '大端 32 位关联 SRQ 编号。',
        'rsvd1': '字节 36–51 硬件保留区。',
        'hw_err_synd': '硬件扩展错误综合症码。',
        'hw_synd_type': '硬件综合症类型编码。',
        'vendor_err_synd': '厂商固件私有错误综合症码。',
        'syndrome': '标准 MLX5 错误综合症码（核心故障原因码）。',
        's_wqe_opcode_qpn': '大端 32 位打包字段：高 8 位出错 WQE 操作码，低 24 位出错 QPN。',
        'wqe_counter': '大端 16 位出错 WQE 的环序号。',
        'signature': '8 位硬件签名校验字节。',
        'op_own': '第 63 字节：高 4 位为错误 CQE 操作码（`13` 发起错 / `14` 响应错），最低位为 Owner Bit。',
    },
)
