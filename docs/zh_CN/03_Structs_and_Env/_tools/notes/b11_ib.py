# -*- coding: utf-8 -*-
"""b11_ib：第 12 章（InfiniBand / RoCE 底层 RDMA 驱动与 IB GIN，35 个类型、214 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/ibvsymbols.h、src/include/ibvwrap.h、
src/include/mlx5/mlx5dvcore.h、src/include/mlx5/mlx5dvsymbols.h、src/include/mlx5/mlx5dvwrap.h、
src/transport/net_ib.cc、src/transport/net_ib_gin.h 等）核实编写。"""

CHAPTER_INTRO = {
    'C12': (
        '如果说第 11 章 `net.cc` 是 NCCL 的“跨机网络通用业务层”，那么这一章（共 35 个类型）就是整个多机大模型训练的**真正硬件动脉——内置 InfiniBand / RoCE RDMA 引擎（`src/transport/net_ib.cc`）**！\n\n'
        '你在第 11 章看到的 [[sendNetResources.netSendComm]] 和 [[recvNetResources.netRecvComm]]，在 InfiniBand/RoCE 集群里指向的实体，正分别是本章的 **[[ncclIbSendComm]]** 和 **[[ncclIbRecvComm]]**！'
        '为了帮初学者一次看透 RDMA 底层黑盒，本章按 **5 层架构** 循序渐进展开：\n\n'
        '1. **第一层：动态加载的 Verbs / MLX5 符号表（零编译依赖）**\n'
        '   - 为了让同一份 `libnccl.so` 既能在没有 IB 卡的普通机器上运行，又能自动利用高版本 `libibverbs` / `libmlx5` 特性（如 `dma-buf`、ECE、Data Direct），NCCL 在启动时用 `dlopen`/`dlsym` 把全部底层函数指针加载到 [[ncclIbvSymbols]] 和 [[ncclMlx5dvSymbols]] 中（配合 [[ibv_return_enum]]、[[mlx5dv_return_enum]] 和 [[mlx5dv_reg_dmabuf_access]]）。\n'
        '2. **第二层：物理网卡发现、页对齐 MR 缓存与多网卡合并（vNIC）**\n'
        '   - 初始化时扫描本机所有活跃 IB/RoCE 端口，生成全局物理网卡表 [[ncclIbDev]]（记录链路速率、PD 引用计数、自适应路由 `ar`、异步致命错误统计 [[ncclIbStats]]、厂商 [[ncclIbProvider]] 及 MLX5 Data Direct 能力），每张网卡维护一棵按页对齐排序的 **[[ncclIbMrCache]] / [[ncclIbMr]] 内存注册缓存**，大幅减少昂贵的 `ibv_reg_mr()` 内核开销。\n'
        '   - 当开启多网卡聚合（[[env:NCCL_IB_MERGE_NICS]] / [[env:NCCL_NET_MERGE_LEVEL]]）时，最多可将 4 张物理网卡捆绑成 1 张高带宽虚拟合并网卡 **[[ncclIbMergedDev]]**，透明把单条逻辑连接的流量条带化分发到多张物理卡上！\n'
        '3. **第三层：非阻塞 TCP 带外握手状态机（建连换 QP/GID/FIFO）**\n'
        '   - RDMA QP 不能凭空连通，双方必须先通过带外 TCP [[ncclSocket]] 互换各自的 QP 号、LID/GID、ECE 参数和远程 FIFO 地址。\n'
        '   - 监听端返回 128 字节 [[ncclIbHandle]]（内嵌 [[ncclIbCommStage]]），监听对象为 [[ncclIbListenComm]]；连接双方沿 10 态异步状态机 [[ncclIbCommState]] 推进，先交换虚拟设备列表再交换全量建连元数据 **[[ncclIbConnectionMetadata]]**（内含 [[ncclIbQpInfo]] 数组与 [[ncclIbDevInfo]] 数组，本端 RoCE/IB 地址存在 [[ncclIbGidInfo]]），绝不阻塞 Proxy 线程！\n'
        '4. **第四层：RDMA Write-with-Imm 双边 FIFO 协议、多 QP 分片与回环 GPU Flush**\n'
        '   - **核心发送与接收引擎**：[[ncclIbNetCommBase]]（基类，含最多 128 条 [[ncclIbQp]] 与 256 个在途请求槽 [[ncclIbRequest]]）派生出发送端 **[[ncclIbSendComm]]**（按物理卡分设 [[ncclIbSendCommDev]]）与接收端 **[[ncclIbRecvComm]]**（按物理卡分设 [[ncclIbRecvCommDev]]），单网卡底层 PD/CQ 封装在 [[ncclIbNetCommDevBase]]，多网卡 MR 句柄打包在 [[ncclIbMrHandle]]。\n'
        '   - **零拷贝 CTS（Clear-To-Send）双向 FIFO**：接收端调 `irecv()` 时，把目标显存地址、长度、`rkeys` 和 `tag` 填进 [[ncclIbRemFifo]] 并通过单边 RDMA Write 写进发送端的 **[[ncclIbSendFifo]]**（告知“我准备好了，往这儿写！”）；发送端匹配成功后，把数据切分到多条 QP 上执行 `IBV_WR_RDMA_WRITE_WITH_IMM`（若一次聚合多收 `nreqs > 1` 或开启自适应路由 [[env:NCCL_IB_ADAPTIVE_ROUTING]]，还会通过 **[[ncclIbRemSizesFifo]]** 顺带把各请求真实字节数写回接收端 `sizesFifo` 并以 0 字节 Write-with-Imm 作为乱序屏障！）。\n'
        '   - **纯网卡自回环 GPU Flush**：当未启用 GDRCopy 且接收端需要刷新 PCIe 写缓冲时，[[ncclIbGpuFlush]] 通过一条**自连回环 QP** 从 GPU 显存执行 1 字节 RDMA Read 到主机 `gpuFlushHostMem`，借 PCIe 读保序规则确保数据对 GPU 100% 可见！\n'
        '5. **第五层：IB GIN（GPU 主动发起网络通信）桥梁**\n'
        '   - 面向 NCCL 2.28 的 GIN（[[env:NCCL_GIN_ENABLE]]）新架构，[[ncclGinIbCollComm]] 在全集群 IB 连接上封装出 `allGather`/`allToAll` 建连原语供 GDAKI 与 Proxy GIN 后端复用，[[ncclIbGinProxyMrHandle]] 则聚合全集群的显存基址 `base_vas` 与 `rkeys`，配合 `putSignalScratchpad` 实现单边 RDMA Put + 远端原子 Signal！\n\n'
        '**建议阅读顺序：** [[ncclIbDev]] / [[ncclIbMergedDev]] / [[ncclIbMrCache]] → [[ncclIbHandle]] / [[ncclIbCommState]] / [[ncclIbConnectionMetadata]] → [[ncclIbNetCommBase]] / [[ncclIbSendComm]] / [[ncclIbRecvComm]] → [[ncclIbSendFifo]] / [[ncclIbRemFifo]] / [[ncclIbRemSizesFifo]] / [[ncclIbRequest]] / [[ncclIbGpuFlush]] → [[ncclGinIbCollComm]] / [[ncclIbGinProxyMrHandle]] → [[ncclIbvSymbols]] / [[ncclMlx5dvSymbols]]。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 第一部分：动态加载的 libibverbs / libmlx5 符号表与基础枚举
# ==============================================================================

N[674] = dict(
    expect='ncclIbvSymbols',
    zh='libibverbs 动态函数指针表',
    brief='NCCL 通过 dlopen/dlsym 动态加载 libibverbs.so 后保存的 26 个 RDMA Verbs 核心函数指针表，实现无 IB 环境零编译/运行依赖。',
    what=(
        'NCCL 的预编译二进制必须既能跑在装满 8 张 InfiniBand HCA 卡的超级集群上，也能跑在只有普通以太网的笔记本或单机容器里。'
        '如果编译期硬链接 `-libverbs`，没有装 `libibverbs.so` 的机器一启动就会报动态库缺失直接崩溃！\n\n'
        '因此 `src/misc/ibvsymbols.cc` 在运行时才调用 `dlopen("libibverbs.so.1")` 把需要的 26 个 Verbs API 逐一填进全局单例 `ncclIbvSymbols`（并由 `src/misc/ibvwrap.cc` 的 `wrap_ibv_*()` 安全封装调用）；'
        '其中较新的特性（如 `ibv_reg_mr_iova2`、`ibv_query_ece`/`ibv_set_ece`、`ibv_reg_dmabuf_mr`）按 ELF 符号版本（`IBVERBS_1.8/1.10/1.12`）可选加载，老驱动上找不到时自动降级而不会报错！'
    ),
    life='作为静态全局结构体存在于 `src/misc/ibvwrap.cc`，在 `buildIbvSymbols()`（`src/misc/ibvsymbols.cc:90`）中一次性 `dlsym` 填充，若任一必选符号缺失则全部清 `NULL` 禁用 IB 传输。',
    sections={
        'ibv_internal_fork_init': '① 设备枚举、上下文打开与异步事件',
        'ibv_internal_alloc_pd': '② 保护域（PD）与内存区域注册（MR / DMA-BUF）',
        'ibv_internal_create_cq': '③ 完成队列（CQ）、队列对（QP）与增强建连（ECE）',
    },
    m={
        'ibv_internal_fork_init': '对应 `ibv_fork_init()`：通知底层 IB 驱动初始化 `fork()` 写时复制保护，防止子进程复制页表破坏已锁定的 RDMA 内存页（可选符号）。',
        'ibv_internal_get_device_list': '对应 `ibv_get_device_list()`：枚举当前主机上所有可用的 InfiniBand/RoCE HCA 设备数组并返回设备数量。',
        'ibv_internal_free_device_list': '对应 `ibv_free_device_list()`：释放 `get_device_list` 分配的设备列表数组。',
        'ibv_internal_get_device_name': '对应 `ibv_get_device_name()`：返回指定 [[ibv_device]] 的系统名称（如 `"mlx5_0"`），用于 [[env:NCCL_IB_HCA]] 匹配与日志打印。',
        'ibv_internal_open_device': '对应 `ibv_open_device()`：打开指定 HCA 设备并创建驱动上下文 [[ibv_context]]，是后续分配 PD/CQ/QP 的前提。',
        'ibv_internal_close_device': '对应 `ibv_close_device()`：关闭之前打开的 [[ibv_context]] 释放设备句柄。',
        'ibv_internal_get_async_event': '对应 `ibv_get_async_event()`：在后台监控线程中阻塞/非阻塞获取网卡异步事件 [[ibv_async_event]]（如端口断链、QP/CQ 致命错误）。',
        'ibv_internal_ack_async_event': '对应 `ibv_ack_async_event()`：向内核驱动确认已消费某条异步事件，避免驱动销毁资源时死等未确认事件。',
        'ibv_internal_query_device': '对应 `ibv_query_device()`：查询设备全局属性（如 `sys_image_guid`、`max_qp`、`max_mr_size` 等）。',
        'ibv_internal_query_port': '对应 `ibv_query_port()`：查询指定物理端口的状态（是否 `ACTIVE`）、链路层（IB 或 Ethernet）、速率、位宽、LID 和有效 MTU（填入 [[ibv_port_attr]]）。',
        'ibv_internal_query_gid': '对应 `ibv_query_gid()`：查询指定端口与 GID 索引对应的 128 位全局标识符 `ibv_gid`（RoCEv2 IP 路由和跨子网 IB 路由必需）。',
        'ibv_internal_query_qp': '对应 `ibv_query_qp()`：查询指定 [[ibv_qp]] 当前的状态与详细参数（如调试排错或检查实际生效的 QP 属性）。',
        'ibv_internal_alloc_pd': '对应 `ibv_alloc_pd()`：在设备上下文上分配保护域 `ibv_pd`（Protection Domain，隔离并绑定可互相访问的 MR 与 QP）。',
        'ibv_internal_dealloc_pd': '对应 `ibv_dealloc_pd()`：释放保护域 `ibv_pd`（当 [[ncclIbDev.pdRefs]] 递减归零时调用）。',
        'ibv_internal_reg_mr': '对应 `ibv_reg_mr()`：将一段主机内存或 GPU 显存（经 `nv_peermem`）锁定并注册给网卡生成 [[ibv_mr]]，获取本地访问键 `lkey` 与远端访问键 `rkey`。',
        'ibv_internal_reg_mr_iova2': '对应 `ibv_reg_mr_iova2()`（`IBVERBS_1.8`）：新版内存注册接口，支持显式指定 `iova` 虚拟地址以及 `IBV_ACCESS_RELAXED_ORDERING`（PCIe 宽松序优化，[[env:NCCL_IB_PCI_RELAXED_ORDERING]]）。',
        'ibv_internal_reg_dmabuf_mr': '对应 `ibv_reg_dmabuf_mr()`（`IBVERBS_1.12`）：通过 Linux `dma-buf` 文件描述符直接向网卡注册 GPU 显存 MR，无需加载传统闭源 `nv_peermem` 内核模块（[[env:NCCL_DMABUF_ENABLE]]）。',
        'ibv_internal_dereg_mr': '对应 `ibv_dereg_mr()`：注销 [[ibv_mr]] 释放网卡页表项（MTT）并解锁物理页。',
        'ibv_internal_create_cq': '对应 `ibv_create_cq()`：创建完成队列 [[ibv_cq]]（Completion Queue），网卡每完成一条发送/接收工作请求就向此队列投递一个 [[ibv_wc]]。',
        'ibv_internal_destroy_cq': '对应 `ibv_destroy_cq()`：销毁完成队列 [[ibv_cq]]。',
        'ibv_internal_create_qp': '对应 `ibv_create_qp()`：创建可靠连接队列对 [[ibv_qp]]（Queue Pair，含发送队列 SQ 和接收队列 RQ），此时处于 `RESET` 态。',
        'ibv_internal_modify_qp': '对应 `ibv_modify_qp()`：推动 [[ibv_qp]] 经历 `RESET → INIT → RTR（就绪接收）→ RTS（就绪发送）` 状态迁移，配置对端 QPN、LID/GID、MTU、SL/TC 和超时重传参数。',
        'ibv_internal_destroy_qp': '对应 `ibv_destroy_qp()`：销毁队列对 [[ibv_qp]]。',
        'ibv_internal_event_type_str': '对应 `ibv_event_type_str()`：将异步事件枚举号转为人类可读的字符串，便于日志打印具体故障类型。',
        'ibv_internal_query_ece': '对应 `ibv_query_ece()`（`IBVERBS_1.10`）：查询本端 QP 支持的增强建连参数 [[ibv_ece]]（Enhanced Connection Establishment，用于协商厂商高级传输特性，受 [[env:NCCL_IB_ECE_ENABLE]] 控制）。',
        'ibv_internal_set_ece': '对应 `ibv_set_ece()`（`IBVERBS_1.10`）：把对端发来的 [[ibv_ece]] 协商参数应用到本端 QP 上（在 `modify_qp` 进入 RTR 前调用）。',
    },
)

N[675] = dict(
    expect='ibv_return_enum',
    zh='ibvwrap 返回成功常量枚举',
    brief='定义在 ibvwrap.h 中的单值枚举（IBV_SUCCESS = 0，typedef 为 ibv_return_t），用于统一标识底层 Verbs 调用成功。',
    what=(
        '在 `src/include/ibvwrap.h` 和 `src/misc/ibvwrap.cc` 中，NCCL 将大量 `libibverbs` 底层调用统一包装成返回 `ncclResult_t` 的 `wrap_ibv_*()` 函数。'
        '这个精简枚举只定义了 `IBV_SUCCESS = 0`，用于与底层 Verbs 函数的整型返回值做语义化比对。'
    ),
    life='头文件编译期常量，供 `src/include/ibvwrap.h` 与 `src/misc/ibvwrap.cc` 使用。',
    m={
        'IBV_SUCCESS': 'Verbs 调用成功的标准返回值常量（值 `0`），非 `0` 时 `wrap_ibv_*` 宏会记录 `errno` 并转为 `ncclSystemError`。',
    },
)

N[678] = dict(
    expect='mlx5dv_reg_dmabuf_access',
    zh='MLX5 Data Direct DMA-BUF 访问标志枚举',
    brief='定义在 mlx5dvcore.h 中的厂商扩展位标志枚举，包含用于开启 NVIDIA ConnectX Data Direct 直通注册的 MLX5DV_REG_DMABUF_ACCESS_DATA_DIRECT。',
    what=(
        '在较新的 NVIDIA GPU + ConnectX-7/8 + PCIe Switch 平台（如 GB200 / Hopper 高阶拓扑）中，网卡可以通过专用的 **Data Direct（数据直通）** 硬件通道以更高带宽、更低延迟直接访问 GPU 显存。\n\n'
        '标准 `libibverbs` 的 `ibv_reg_dmabuf_mr()` 没有专门的 Data Direct 开关参数，因此 NVIDIA `libmlx5` 提供了扩展接口 `mlx5dv_reg_dmabuf_mr()` 并用此枚举作为 `mlx5_access` 标志位参数！'
    ),
    life='编译期标志常量，当 [[ncclIbDev.capsProvider]] 中 `mlx5.dataDirect` 为真且开启 [[env:NCCL_IB_DATA_DIRECT]] 时传入 `wrap_mlx5dv_reg_dmabuf_mr()`。',
    m={
        'MLX5DV_REG_DMABUF_ACCESS_DATA_DIRECT': 'Data Direct 直通访问标志位（值 `1 左移 0`，即 `1`）。传入 `mlx5dv_reg_dmabuf_mr()` 的 `mlx5_access` 参数后，驱动会为该 GPU `dma-buf` 创建走 Data Direct 硬件高速通道的 MR。',
    },
)

N[679] = dict(
    expect='ncclMlx5dvSymbols',
    zh='libmlx5 Direct Verbs 动态函数表',
    brief='NCCL 通过 dlopen 动态加载 libmlx5.so 后保存的 3 个厂商直通（Direct Verbs）函数指针，用于探测和启用 NVIDIA 网卡 Data Direct 特性。',
    what=(
        '与 [[ncclIbvSymbols]] 采用完全相同的运行时动态加载思路，但针对的是 NVIDIA Mellanox ConnectX 专属驱动库 `libmlx5.so`（`src/misc/mlx5dvsymbols.cc`）：\n'
        '1. 先用 `is_supported` 判断某张 HCA 是不是 `mlx5` 驱动管理；\n'
        '2. 再用 `get_data_direct_sysfs_path` 获取该网卡 Data Direct 虚拟设备的 PCIe sysfs 路径（供拓扑检测它离哪张 GPU 最近）；\n'
        '3. 注册显存 MR 时用 `reg_dmabuf_mr` 携带 [[mlx5dv_reg_dmabuf_access.MLX5DV_REG_DMABUF_ACCESS_DATA_DIRECT]] 标志走高速通道！'
    ),
    life='静态全局表，由 `buildMlx5dvSymbols()`（`src/misc/mlx5dvsymbols.cc`）加载填充，通过 `src/misc/mlx5dvwrap.cc` 中的 `wrap_mlx5dv_*()` 包装调用；非 MLX5 机器上安全留空不影响标准 IB 运行。',
    m={
        'mlx5dv_internal_is_supported': '对应 `mlx5dv_is_supported()`：判断指定 [[ibv_device]] 是否为受 `libmlx5` 驱动支持的 NVIDIA ConnectX 设备，用于决定 [[ncclIbDev.ibProvider]] 是否标记为 `IB_PROVIDER_MLX5`。',
        'mlx5dv_internal_get_data_direct_sysfs_path': '对应 `mlx5dv_get_data_direct_sysfs_path()`（符号版本 `MLX5_1.25`）：查询网卡 Data Direct 逻辑端点对应的 PCIe sysfs 路径写入 `buf`，NCCL 拓扑模块会把它作为网卡的 `pciPath` 来更精准地计算 GPU-NIC 拓扑距离（[[env:NCCL_IB_DATA_DIRECT]]）。',
        'mlx5dv_internal_reg_dmabuf_mr': '对应 `mlx5dv_reg_dmabuf_mr()`（符号版本 `MLX5_1.25`）：比标准 `ibv_reg_dmabuf_mr` 多出一个 `mlx5_access` 参数，用于在注册 GPU `dma-buf` 显存时开启 `MLX5DV_REG_DMABUF_ACCESS_DATA_DIRECT` 直通路径。',
    },
)

N[680] = dict(
    expect='mlx5dv_return_enum',
    zh='mlx5dvwrap 返回成功常量枚举',
    brief='定义在 mlx5dvwrap.h 中的单值枚举（MLX5DV_SUCCESS = 0，typedef 为 mlx5dv_return_t），与 ibv_return_enum 对应。',
    what=(
        '与 [[ibv_return_enum]] 一样，用于 `src/misc/mlx5dvwrap.cc` 检查 `libmlx5` 底层接口返回码是否为 `0`（成功）。'
    ),
    life='头文件编译期常量，供 `src/include/mlx5/mlx5dvwrap.h` 和 `src/misc/mlx5dvwrap.cc` 使用。',
    m={
        'MLX5DV_SUCCESS': 'MLX5 Direct Verbs 调用成功的标准返回值常量（值 `0`）。',
    },
)

# ==============================================================================
# 第二部分：网卡设备发现、MR 缓存与多网卡合并（vNIC）
# ==============================================================================

N[1653] = dict(
    expect='ncclIbMr',
    zh='IB 内存注册缓存条目',
    brief='ncclIbMrCache 缓存数组里的单条记录，保存一块按页对齐的显存/内存区域基址、页数、引用计数与底层 ibv_mr 指针。',
    what=(
        '调用一次 `ibv_reg_mr()` 需要陷入操作系统内核锁定物理页并刷写网卡页表（MTT），耗时高达几十微秒甚至毫秒；而且当多个通道、多个通信器或多次 CUDA Graph 注册到同一块大内存区域（或重叠子区间）时，重复注册既慢又容易打爆网卡 MR 表项上限！\n\n'
        '因此 NCCL 为每张物理网卡配了一张按起始地址 `addr` 升序排列的缓存表 [[ncclIbMrCache]]，每个槽位就是一个 `ncclIbMr`：\n'
        '- 注册前先按 `addr` 二分/顺序查找：如果已有一条 `ncclIbMr` 完全覆盖了本次请求 `[addr, addr + pages * pageSize]`，直接 `refs++` 并复用它的 `mr`（0 纳秒内核开销！）；\n'
        '- 解注册时只把 `refs--`，直到 `refs == 0` 才真正调用 `ibv_dereg_mr(mr)` 并把该槽位从有序数组中移除！'
    ),
    life='作为动态数组元素存放在 [[ncclIbMrCache.slots]] 中，受所属 [[ncclIbDev.mutex]] 保护；在 `ncclIbRegMrDmaBufInternal2()`（`net_ib.cc:1938`）插入或增加引用，在 `ncclIbDeregMrInternal()`（`net_ib.cc:2025`）减少引用并在归零时释放。',
    m={
        'addr': '注册区域向下页对齐后的起始虚拟地址（`uintptr_t`）。缓存数组严格按 `addr` 从小到大排序，查找时即可快速定位是否被已有区间包含。',
        'pages': '该注册区域覆盖的内存页数量（`size_t`，页大小通常为 `4KB` 或显存对齐页，判定覆盖条件为 `(reqAddr - slot.addr) / pageSize + reqPages 小于等于 slot.pages`，`net_ib.cc:1982`）。',
        'refs': '引用计数（`int`）。新建条目时置 `1`，每次命中复用时加 `1`，解注册时减 `1`；只有减到 `0` 时才会真正调用 `ibv_dereg_mr` 并回收槽位。',
        'mr': '底层 `libibverbs` 返回的真实内存区域句柄指针（[[ibv_mr]]*），内部包含网卡发收所需的 `lkey` 和供远端 RDMA 读写的 `rkey`。',
    },
)

N[1654] = dict(
    expect='ncclIbMrCache',
    zh='物理网卡级 MR 注册缓存表',
    brief='内嵌在每张物理网卡 ncclIbDev 中的动态有序数组缓存，统一复用该网卡 PD 下的全部 ibv_mr 句柄。',
    what=(
        '因为同一张物理网卡（[[ncclIbDev]]）上的所有连接共用同一个保护域 `pd`（由 `pdRefs` 引用计数管理），'
        '所以一张网卡上某条连接注册过的 [[ibv_mr]] 可以被同一网卡上的**所有其他连接直接共享**！\n\n'
        '`ncclIbMrCache` 就是挂在 [[ncclIbDev.mrCache]] 上的动态扩容有序表（初始容量 `0`，首次扩容到 `32`，随后翻倍增长），'
        '通过 `memmove` 维护按 `addr` 排序的 [[ncclIbMr]] 数组，所有读写均在 `ncclIbDevs[ibDevN].mutex` 锁保护下线程安全执行。'
    ),
    life='随 [[ncclIbDev]] 在 `ncclIbInit()` 零初始化；在首次注册 MR 时由 `ncclRealloc()` 分配 `slots`；当某网卡所有连接都关闭、`pdRefs` 归零时缓存自然清空。',
    m={
        'slots': '指向按起始地址 `addr` 升序排列的 [[ncclIbMr]] 动态数组首指针（`struct ncclIbMr*`）。',
        'capacity': '当前 `slots` 数组已分配的总槽位容量（`int`）。当 `population == capacity` 时按 `capacity 小于 32 ? 32 : 2 * capacity` 自动翻倍扩容（`net_ib.cc:1948`）。',
        'population': '当前缓存中实际有效的 [[ncclIbMr]] 条目数量（`int`，范围 `0` 到 `capacity`）。',
    },
)

N[1655] = dict(
    expect='ncclIbMergedDev',
    zh='虚拟合并网卡描述符（vNIC）',
    key=True,
    brief='把 1 到 4 张物理 IB/RoCE 网卡合并成 1 张高带宽虚拟网卡的描述体，支撑 NCCL_IB_MERGE_NICS 多卡聚合带宽。',
    what=(
        '在现代高端 AI 服务器上，经常出现“1 张超快 GPU 配 2 张双口网卡”或“多个 SR-IOV VF 虚拟网卡共享物理口”的场景。'
        '如果每张物理网卡只作为独立设备暴露给上层，单条 Ring/Tree 通道就只能吃到 1 张网卡的带宽！\n\n'
        '因此 `net_ib.cc` 引入了一层 **虚拟合并网卡（Merged Virtual Device）** 抽象：全局数组 `ncclIbMergedDevs[]` 对外呈现的每个逻辑网卡 `dev` 都是一个 `ncclIbMergedDev`（按 64 字节缓存行对齐）：\n'
        '- 普通未合并网卡就是 `vProps.ndevs == 1` 的特例；\n'
        '- 经 `ncclIbMakeVDeviceInternal()`（受 [[env:NCCL_IB_MERGE_NICS]] / [[env:NCCL_IB_MERGE_VFS]] / [[env:NCCL_NET_MERGE_LEVEL]] 控制）合并后，可把最多 `NCCL_IB_MAX_DEVS_PER_NIC = 4` 张链路层一致的物理 [[ncclIbDev]] 捆成一张虚拟卡，总带宽 `speed` 直接叠加，名字用 `+` 拼接（如 `"mlx5_0+mlx5_1"`）！'
    ),
    life='静态全局数组 `ncclIbMergedDevs[MAX_IB_VDEVS]`，在 `ncclIbInit()` 先为每张物理卡建立 1 对 1 虚拟卡，随后由拓扑模块调用 `ncclIbMakeVDevice()` 按需创建多卡合并项，程序全程只读常驻。',
    analogy='就像把 2 条相邻的单向双车道高速公路（物理网卡）合并管理成一条“超级四车道高速（虚拟合并网卡）”，导航软件（上层 NCCL）只需选这条超级高速，底层收费站会自动把车流均匀拆到 2 条物理路上并行跑！',
    m={
        'vProps': '虚拟设备组成属性结构（[[ncclNetVDeviceProps_v11_t|ncclNetVDeviceProps_t]]），内部包含成员物理卡个数 `ndevs`（`1`～`4`）以及对应的物理 [[ncclIbDev]] 下标数组 `devs[]`。',
        'speed': '合并后虚拟网卡的**聚合总速率**（`int`，单位 Mbps），等于所有成员物理卡 `ncclIbDev.speed` 之和（`net_ib.cc:623`），上报给拓扑模块用于带宽评估。',
        'devName': '合并后的虚拟网卡名称字符串（`char[MAX_MERGED_DEV_NAME]`），单卡时直接是物理卡名（如 `"mlx5_0"`），多卡时以 `+` 拼接（如 `"mlx5_0+mlx5_1"`），用于初始化日志和排错展示。',
    },
)

N[1656] = dict(
    expect='ncclIbStats',
    zh='IB 异步致命错误计数器',
    brief='轻量级原子错误计数器，由后台 IB 异步事件监听线程在捕获到网卡/CQ/QP 致命硬件故障时递增，供连接与数据面快速感知报错。',
    what=(
        '当 InfiniBand 网线被拔掉、交换机端口闪断或 QP/CQ 发生不可恢复硬件故障时，网卡驱动不会只靠 `poll_cq` 通知，而是会发一条异步硬件事件（[[ibv_async_event]]）。'
        'NCCL 为每张网卡启动的后台事件监听线程收到致命事件后，调用 `ncclIbStatsFatalError()` 原子递增 `fatalErrorCount`；'
        '当用户开启 [[env:NCCL_IB_RETURN_ASYNC_EVENTS]] 时，数据面调用 `ncclIbStatsCheckFatalCount()` 一眼就能发现故障并返回错误码，避免作业无限卡死！'
    ),
    life='内嵌在物理网卡 [[ncclIbDev.stats]] 和每条连接 [[ncclIbNetCommBase.stats]] 中；通过 `ncclIbStatsInit()` 清零，故障时原子加 1，热路径原子读取。',
    m={
        'fatalErrorCount': '原子累计数（`int`，使用 `__ATOMIC_RELAXED` 读写，`net_ib.cc:139-146`）。为 `0` 表示健康，大于 `0` 表示该网卡或连接已捕获到硬件级异步致命事件。',
    },
)

N[1657] = dict(
    expect='ncclIbProvider',
    zh='IB 硬件厂商驱动类型枚举',
    brief='标识一张物理 HCA 网卡属于普通标准 Verbs 设备（None）还是支持 NVIDIA Direct Verbs 扩展的 MLX5 设备（Mlx5）。',
    what=(
        '存储在 [[ncclIbDev.ibProvider]] 中，用于区分是否需要走 NVIDIA `libmlx5` 专属优化路径（如查询 Data Direct 路径、使用 `mlx5dv_reg_dmabuf_mr` 或启用 GDAKI GIN 后端）。'
    ),
    life='在 `ncclIbInit()`（`net_ib.cc:767`）调用 `wrap_mlx5dv_is_supported()` 探测并设置，随后只读使用。',
    m={
        'IB_PROVIDER_NONE': '通用标准 Verbs 设备（值 `0`），不启用任何厂商专属 Direct Verbs 扩展，仅调用标准 `libibverbs` 接口。',
        'IB_PROVIDER_MLX5': 'NVIDIA Mellanox ConnectX（`mlx5` 驱动）设备（值 `1`），支持探测 Data Direct 直通注册及 GDAKI GPU 直驱卸载。',
        'IB_PROVIDER_MAX': '枚举数量哨兵值（值 `2`），用于数组边界校验。',
    },
)

N[1658] = dict(
    expect='ncclIbDev',
    zh='物理 IB/RoCE 网卡端口状态体',
    key=True,
    brief='全局数组 ncclIbDevs[] 中的单张物理 HCA 端口核心描述符，保存上下文、共享 PD、MR 缓存、端口属性、自适应路由与 MLX5 扩展能力。',
    what=(
        '进程首次初始化 `ncclNetIb`（`ncclIbInit()`，`src/transport/net_ib.cc:680`）时，NCCL 会枚举本机所有经 [[env:NCCL_IB_HCA]] 过滤后的活跃 InfiniBand / RoCE 物理端口，'
        '每个活跃端口在全局数组 `ncclIbDevs[MAX_IB_DEVS]` 中占有一个 `ncclIbDev` 结构体（按 64 字节对齐避免跨核伪共享）。\n\n'
        '它是整张物理网卡在进程内的**唯一权威档案**：\n'
        '- **硬件身份与拓扑位置**：`device`、`guid`、`portNum`、`link`（IB 或 Ethernet）、`speed`、`pciPath`、`realPort`、`maxQp`、`portAttr`；\n'
        '- **进程内共享核心资源**：`context`、带引用计数 `pdRefs` 的共享保护域 `pd`（全进程该网卡的所有连接共享同一个 PD！）、以及受 `mutex` 保护的 [[ncclIbMrCache]]；\n'
        '- **高级硬件特性开关**：自适应路由 `ar`（[[env:NCCL_IB_ADAPTIVE_ROUTING]]）、`dmaBufSupported`（懒探测结果）、异步故障统计 [[ncclIbStats]]、厂商 [[ncclIbProvider]] 与 MLX5 `capsProvider.mlx5.dataDirect`！'
    ),
    life='静态全局数组 `ncclIbDevs[MAX_IB_DEVS]`，在 `ncclIbInit()` 填充基础硬件与端口属性；`pd` 在首条使用该卡的连接建连时由 `ncclIbInitCommDevBase()` 懒分配，在最后一条连接关闭 `pdRefs` 归零时释放；进程结束时由 `ncclIbFinalize()` 清理。',
    sections={
        'mutex': '① 并发锁与物理端口基础硬件标识',
        'context': '② 共享 Verbs 上下文、PD 保护域与 PCIe 拓扑路径',
        'mrCache': '③ MR 缓存、自适应路由、DMA-BUF 与 MLX5 厂商扩展',
    },
    m={
        'mutex': '网卡级互斥锁（`std::mutex`），保护该物理网卡上并发建连/释放时的 `pd` / `pdRefs` 增减、`dmaBufSupported` 懒探测以及 `mrCache` 的增删查改。',
        'device': '该物理端口在底层 `ibv_get_device_list()` 返回列表中的原始 HCA 设备序号（`int`）。',
        'guid': '该物理网卡的 64 位系统全局唯一硬件标识（`uint64_t`，来自 `devAttr.sys_image_guid`），上报到 `props->guid` 供拓扑模块识别同一张多口物理卡。',
        'portNum': '该物理端口在 HCA 卡上的端口号（`uint8_t`，IB 规范从 `1` 开始计数），创建 QP 和查询 GID 时传入。',
        'link': '链路层类型编码（`uint8_t`，取自 `portAttr.link_layer`：`IBV_LINK_LAYER_INFINIBAND` 表示原生 IB，`IBV_LINK_LAYER_ETHERNET` 表示 RoCE）。多卡合并要求各卡链路层必须一致（`net_ib.cc:641`）。',
        'speed': '单物理端口的有效链路带宽（`int`，单位 Mbps），由 `ncclIbSpeed(active_speed_ex) * ncclIbWidth(active_width)` 计算得出（如 NDR 400Gbps 为 `400000`）。',
        'context': '打开该 HCA 设备得到的 Verbs 上下文指针（[[ibv_context]]*），用于分配 `pd`、创建 `cq`、查询 GID 和监听异步硬件事件。',
        'pdRefs': '共享保护域 `pd` 的连接引用计数（`int`）。首条连接调用 `ncclIbInitCommDevBase()` 从 `0` 增至 `1` 时分配 `pd`；最后一条连接销毁减至 `0` 时调用 `ibv_dealloc_pd` 回收（`net_ib.cc:1226,1242`）。',
        'pd': '该物理网卡在进程内共享的保护域指针（`ibv_pd*`）。因为所有连接共用一个 `pd`，它们才能无缝共享 `mrCache` 里的所有 [[ibv_mr]]！',
        'devName': '物理网卡名称字符串（`char[MAXNAMESIZE]`，如 `"mlx5_0"`），来自 `ibv_get_device_name()`。',
        'pciPath': '该物理网卡对应的 Linux `/sys/devices/...` PCIe 拓扑路径字符串（`char*`）。若启用了 MLX5 Data Direct，则会替换为 Data Direct 端点的专用 sysfs 路径（`net_ib.cc:786`）以便拓扑正确匹配就近 GPU。',
        'virtualPciPath': '预留的虚拟 PCIe 路径指针（`char*`）。经核实 NCCL 2.28.9 源码，此字段仅在 `net_ib.cc:85` 声明而未在 `src/` 中读写。',
        'realPort': '同 PCIe 设备/SR-IOV VF 共享物理端口时的虚拟端口区分增量（`int`，由 `ncclIbGetPciPath()` 统计同路径出现次数算出），上报时与 `portNum` 相加确保拓扑端口唯一（`net_ib.cc:946`）。',
        'maxQp': '该 HCA 硬件支持的最大 QP 数量上限（`int`，来自 `devAttr.max_qp`），作为 `props->maxComms` 上报给上层。',
        'latency': '预留的网卡固有延迟字段（`float`）。经核实 NCCL 2.28.9 源码，该字段未赋值（`net_ib.cc:945` 直接设 `props->latency = 0; // Not set`）。',
        'mrCache': '内嵌的物理网卡级 MR 注册缓存表（[[ncclIbMrCache]]），按页对齐复用该 `pd` 下注册过的所有 [[ibv_mr]]。',
        'ar': '自适应路由（Adaptive Routing）支持标志（`int`，`1` 启用、`0` 关闭）。原生 IB 链路默认 `1`，RoCE 默认 `0`，可被 [[env:NCCL_IB_ADAPTIVE_ROUTING]] 强制覆盖；开启后大包走 `RDMA_WRITE + 0字节 RDMA_WRITE_WITH_IMM` 防乱序。',
        'portAttr': '初始化时通过 `ibv_query_port()` 缓存的完整端口属性结构体（[[ibv_port_attr]]），供后续建连快速读取 `active_mtu`、`lid`、`link_layer` 和 `gid_tbl_len`。',
        'stats': '该物理网卡的异步致命错误统计（[[ncclIbStats]]），由后台异步事件监听线程在发生硬件错误时递增。',
        'dmaBufSupported': '该网卡的 Linux `dma-buf` 显存注册能力懒探测状态（`int`：`0` 尚未探测，`1` 支持，`-1` 不支持，`net_ib.cc:902-905`）。避免每次查属性重复试探驱动。',
        'ibProvider': '网卡厂商驱动类型枚举（[[ncclIbProvider]]：`IB_PROVIDER_NONE` 或 `IB_PROVIDER_MLX5`）。',
        'capsProvider': '厂商专属硬件能力匿名联合体，当前包含 `mlx5` 子结构体。',
        'capsProvider.mlx5': 'NVIDIA Mellanox `mlx5` 驱动专属硬件能力匿名结构体。',
        'capsProvider.mlx5.dataDirect': '是否支持并启用 MLX5 Data Direct 显存直通通道（`int`：`1` 启用，`0` 未启用，受 [[env:NCCL_IB_DATA_DIRECT]] 控制）。启用后 `dma-buf` 注册走 `wrap_mlx5dv_reg_dmabuf_mr()`。',
    },
)

# ==============================================================================
# 第三部分：非阻塞 TCP 带外建连状态机与元数据交换
# ==============================================================================

N[1664] = dict(
    expect='ncclIbCommState',
    zh='IB 非阻塞建连状态机枚举',
    key=True,
    brief='驱动 ncclIbConnect() 与 ncclIbAccept() 跨多次异步调用完成 TCP 建连、虚拟设备表交换、QP 建连与就绪确认的 10 态状态机。',
    what=(
        '第 10 章讲过，Proxy 控制线程里的 `proxyConnect` 必须**绝不阻塞**——每次网络还没收齐字节就立刻返回 `ncclSuccess` 且保持 `*sendComm = NULL` / `*recvComm = NULL`，等下一轮再接着推进！\n\n'
        '因此 `ncclIbConnect()`（主动方）和 `ncclIbAccept()`（被动方）把整个带外 TCP 握手拆成了一条由 `ncclIbCommState` 驱动的精细流水线（保存在 [[ncclIbCommStage.state]] 中）：\n'
        '- **发送方（`ncclIbConnect`）**：`Start(0)` → `Connect(1)`（TCP 连接就绪）→ `SendDevList(9)` → `RecvDevList(10)`（先互换各自合并了几张物理卡以确定 `nqps`）→ 创建本地 QP 并转 `Send(4)`（发己方 [[ncclIbConnectionMetadata]]）→ `Connecting(6)`（收对端元数据并把本地 QP 推到 RTR→RTS）→ `Connected(7)`（发 4 字节 `ready` 通知接收方）→ 回到 `Start` 交付连接！\n'
        '- **接收方（`ncclIbAccept`）**：`Start(0)` → `Accept(3)`（TCP 接入）→ `RecvDevList(10)` → `SendDevList(9)` → `Recv(5)`（收发送方元数据、创建本地 QP 并推到 RTR→RTS）→ `Send(4)`（回发己方元数据）→ `PendingReady(8)`（等发送方 `ready` 确认包到达）→ 回到 `Start` 交付连接！'
    ),
    life='保存在 [[ncclIbCommStage.state]] 中（发送方在 [[ncclIbHandle.stage]]，接收方在 [[ncclIbListenComm.stage]]），由 `ncclIbConnect()` 和 `ncclIbAccept()` 逐步推进直至建连完成重置回 `ncclIbCommStateStart`。',
    m={
        'ncclIbCommStateStart': '初始/空闲态（值 `0`）。首次进入 `connect()` / `accept()` 时从此处起步分配 `comm` 并发起非阻塞 TCP 握手；建连全部完成后重置回此态。',
        'ncclIbCommStateConnect': '发送方等待 TCP 建连就绪态（值 `1`）。反复轮询 `ncclSocketReady(&comm->base.sock)` 直到带外 TCP 三次握手完成。',
        'ncclIbCommStateAccept': '接收方等待 TCP `accept` 就绪态（值 `3`，注：枚举跳过值 `2`）。反复轮询 `ncclSocketAccept()` 直到远端发送方连上监听 Socket。',
        'ncclIbCommStateSend': '发送本端全量建连元数据态（值 `4`）。通过非阻塞 `ncclSocketProgress(SEND)` 把本端 [[ncclIbConnectionMetadata]]（所有 QPN、GID/LID、ECE、FIFO rkey/addr 等）发给对端。',
        'ncclIbCommStateRecv': '接收方接收发送方元数据态（值 `5`）。非阻塞读完发送方的 [[ncclIbConnectionMetadata]] 后，立即在本地创建配对 QP 并执行 `INIT → RTR → RTS`。',
        'ncclIbCommStateConnecting': '发送方接收接收方元数据并完成 QP 状态迁移态（值 `6`）。非阻塞读完接收方的 [[ncclIbConnectionMetadata]]，随即应用对端 ECE、配置 `remSizesFifo`，并将己方所有 QP 推至 `RTR → RTS`。',
        'ncclIbCommStateConnected': '发送方发送最终就绪确认包态（值 `7`）。己方全部 QP 已达 `RTS` 后，经 TCP 发送 4 字节 `ready = 1` 给接收方，发完即正式交付 `sendComm`！',
        'ncclIbCommStatePendingReady': '接收方等待发送方就绪确认包态（值 `8`）。必须等到发送方回传 `ready = 1`（确认发送方也已经 RTR/RTS 就绪）才交付 `recvComm`，防止接收方过早执行 `postFifo` RDMA Write 撞上尚未就绪的发送方 QP 导致 QP 报错！',
        'ncclIbCommStateSendDevList': '发送本端虚拟合并设备列表态（值 `9`）。把本端 [[ncclIbMergedDev.vProps]] 发给对端，使双方提前协商多网卡合并下的总 QP 数量 `nqps`。',
        'ncclIbCommStateRecvDevList': '接收对端虚拟合并设备列表态（值 `10`）。收齐对端 `vProps` 后，结合本端设备数与 [[env:NCCL_IB_QPS_PER_CONNECTION]] 计算出双方一致的 `nqps` 和 `nDataQps`。',
    },
)

N[1665] = dict(
    expect='ncclIbCommStage',
    zh='IB 异步建连阶段现场',
    brief='保存非阻塞建连状态机当前停在哪个阶段、Socket 已收发字节偏移、临时元数据缓冲与在建连接指针的上下文结构。',
    what=(
        '由于 `ncclIbConnect()` 和 `ncclIbAccept()` 可能会因为对端慢半拍而中途返回 `ncclSuccess`（`*comm = NULL`），等几毫秒后被 Proxy 线程再次调起，'
        '必须有一个持久化的小结构体把“上次执行到哪儿了”完整存下来——这就是 `ncclIbCommStage`！\n'
        '- 发送端把它嵌在 [[ncclIbHandle.stage]] 里（因为 `ncclNet->connect` 每次重试都会把同一个 `handle` 指针传进来）；\n'
        '- 接收端把它嵌在 [[ncclIbListenComm.stage]] 里（每次重试 `ncclNet->accept` 都会把同一个 `lComm` 传进来）。'
    ),
    life='内嵌在 [[ncclIbHandle.stage]] 与 [[ncclIbListenComm.stage]] 中；随建连开始零初始化，期间临时堆分配 `buffer` 承载收发中的 `vProps` 或 `ncclIbConnectionMetadata`，建连完成或出错退出时释放 `buffer` 并重置 `state = Start`。',
    m={
        'state': '当前建连所处的状态机阶段（[[ncclIbCommState]]），进入 `connect` / `accept` 开头直接通过 `if (stage->state == ...) goto ...` 恢复断点继续执行！',
        'offset': '当前阶段非阻塞 TCP 收发（`ncclSocketProgress`）已经成功传输的字节偏移量（`int`）。每次重入从 `offset` 继续，直到 `offset == 目标字节数` 才清零并切入下一状态。',
        'buffer': '暂存正在跨多次调用分段收发的临时元数据堆缓冲区指针（`void*`，大小为 `sizeof(ncclIbConnectionMetadata)`），建连结束时统一 `free`。',
        'comm': '正在构建中、尚未交付给上层的 [[ncclIbSendComm]] 或 [[ncclIbRecvComm]] 指针（`void*`）。在 `Start` 阶段分配并暂存于此，全部握手完成后赋给输出参数并清零。',
    },
)

N[1666] = dict(
    expect='ncclIbHandle',
    zh='IB 建连句柄（ncclNetHandle_t 实体）',
    key=True,
    brief='ncclIbListen() 写入 128 字节 ncclNetHandle_t 中、经 Bootstrap 传给发送方的带外连接门票，包含监听 TCP 地址、魔数与发送方本地建连现场。',
    what=(
        '在第 11 章的 [[netSendConnectArgs.handle]] 里，我们看到的是不透明的 128 字节数组 `ncclNetHandle_t`。'
        '在 `net_ib.cc` 中，这块 128 字节缓冲区的真实布局就是 `ncclIbHandle`（编译期 `static_assert` 保证不超过 `NCCL_NET_HANDLE_MAXSIZE`）！\n\n'
        '有趣的是，这个结构体在网络传递前后扮演了**双重角色**：\n'
        '1. **传递前（接收端 `ncclIbListen` 填写）**：填入监听端带外 TCP 的 IP+端口 `connectAddr` 和校验魔数 `magic`（此时 `stage` 全 0）；\n'
        '2. **传递后（发送端 `ncclIbConnect` 复用）**：发送端拿到这份副本后，直接就地借用末尾的 `stage` 字段存放自己的异步建连状态机进度，直到连上接收端！'
    ),
    life='由接收端 `ncclIbListen()`（`net_ib.cc:1336`）填充进上层提供的 128 字节 `handle` 缓冲；经 Bootstrap 传给发送端后，在 `ncclIbConnect()` 反复重试期间作为状态载体直到建连完成。',
    m={
        'connectAddr': '接收端监听带外 TCP Socket 的网络地址与端口（[[ncclSocketAddress]]，由 `ncclSocketGetAddr()` 填入），发送端据此发起 TCP 连接交换 RDMA 参数。',
        'magic': '连接魔数（`uint64_t`，固定填入 `NCCL_SOCKET_MAGIC`），用于在 TCP 建连握手时校验双方协议合法性，防止误连或端口串线。',
        'stage': '内嵌的异步建连现场（[[ncclIbCommStage]]）。接收端发过来时全零，专供发送端在非阻塞 `ncclIbConnect()` 多次重入时保存进度断点。',
    },
)

N[1667] = dict(
    expect='ncclIbGidInfo',
    zh='本端 IB/RoCE GID 地址信息',
    brief='保存在每个通信物理卡基类 ncclIbNetCommDevBase 中的本端链路层、GID 索引与 128 位 GID 地址，用于 QP 建连与 RoCE 排错日志。',
    what=(
        '在 RoCEv2（基于以太网的 RDMA）或跨子网 InfiniBand 路由环境下，仅靠 16 位 LID 无法寻址，网卡必须使用 128 位全局标识符 **GID（Global Identifier，本质类似 IPv6/IPv4-mapped 地址）**。\n\n'
        '每个物理卡在建连初始化时都会调用 `ncclIbGetGidIndex()`（结合 [[env:NCCL_IB_GID_INDEX]]、[[env:NCCL_IB_ROCE_VERSION_NUM]]、[[env:NCCL_IB_ADDR_FAMILY]] 等环境变量选出最佳 GID 索引），'
        '再调 `ibv_query_gid()` 查出具体 128 位 `localGid` 存在 `ncclIbGidInfo` 中：既供 `ncclIbRtrQp()` 配置 GRH 源地址索引，也供报错时打印本端 RoCE IP 地址便于排障！'
    ),
    life='内嵌在 [[ncclIbNetCommDevBase.gidInfo]] 中，在 `ncclIbConnect()` / `ncclIbAccept()` 阶段调用 `ncclIbGetGidIndex()` + `wrap_ibv_query_gid()` 填充，连接存续期只读。',
    m={
        'link_layer': '本端口的链路层类型（`uint8_t`：`IBV_LINK_LAYER_INFINIBAND` 或 `IBV_LINK_LAYER_ETHERNET`），决定 `ncclIbRtrQp()` 是填原生 IB LID 还是必须启用 GRH（Global Routing Header）走 RoCE/跨子网路由。',
        'localGid': '本端口选定索引对应的 128 位全局地址联合体（`union ibv_gid`，含 `global.subnet_prefix` 和 `global.interface_id`），用于判断是否同子网以及发给对端填入 `ncclIbDevInfo.gid`。',
        'localGidIndex': '本端口选中的 GID 表项下标（`int32_t`，可由 [[env:NCCL_IB_GID_INDEX]] 显式指定），配置 `qpAttr.ah_attr.grh.sgid_index` 时必传。',
    },
)

N[1661] = dict(
    expect='ncclIbQpInfo',
    zh='单条 QP 建连元数据',
    brief='ncclIbConnectionMetadata 中描述单条 RDMA QP 的建连参数，包含 QP 号（qpn）、增强建连参数（ece）与所属本地物理卡下标。',
    what=(
        '当一条 IB 连接配置了多 QP（[[env:NCCL_IB_QPS_PER_CONNECTION]]）或多网卡合并（[[ncclIbMergedDev]]）时，单条逻辑连接底下可能同时跑着 2、4、8 甚至最多 128 条底层 [[ibv_qp]]！'
        '在带外 TCP 交换元数据时，每条 QP 都由一个 `ncclIbQpInfo` 向对端自报家门：我的 QP 号是多少、我归属本端第几张合并物理卡，以及我的 ECE 协商参数是什么。'
    ),
    life='作为数组 `qpInfo[NCCL_IB_MAX_QPS]` 内嵌在 [[ncclIbConnectionMetadata]] 中，建连时由一端填好经 TCP 发往另一端用于 `ncclIbRtrQp()` 与 `wrap_ibv_set_ece()`。',
    m={
        'qpn': '本条 [[ibv_qp]] 由网卡驱动分配的 24 位队列对编号（`uint32_t`，取自 `qp->qp_num`），对端将其填入 `qpAttr.dest_qp_num` 以完成点对点 QP 绑定。',
        'ece': '增强建连参数结构体（[[ibv_ece]]，含 `vendor_id`、`options`、`comp_mask`），由 `wrap_ibv_query_ece()` 查得，对端收到后调 `wrap_ibv_set_ece()` 协商高级硬件特性（受 [[env:NCCL_IB_ECE_ENABLE]] 控制）。',
        'ece_supported': '标志该 QP 及其驱动是否支持 ECE（`int`，`1` 支持，`0` 不支持）。若任一端不支持则跳过 `set_ece` 退回传统建连。',
        'devIndex': '该 QP 在本端虚拟合并网卡 `vProps.devs[]` 中的局部物理卡下标（`int`，`0` 到 `ndevs - 1`）。对端收到后据此找到对应的 `remMeta.devs[devIndex]`，并记为己方 QP 的 [[ncclIbQp.remDevIdx]]！',
    },
)

N[1662] = dict(
    expect='ncclIbDevInfo',
    zh='单张物理卡建连元数据',
    brief='ncclIbConnectionMetadata 中描述本端某张成员物理网卡的寻址与 FIFO 远端访问密钥信息（LID、端口、MTU、GID、fifoRkey）。',
    what=(
        '多条 QP 可能共享同一张成员物理网卡，所以把属于“端口/物理卡级”的公共寻址参数单独抽成 `ncclIbDevInfo`（每张合并物理卡 1 份，最多 4 份），'
        '既装在建连报文 [[ncclIbConnectionMetadata.devs]] 中经 TCP 互换，也在建连后长期保存在 [[ncclIbNetCommBase.remDevs]] 里供运行时 `postFifo` 查取对端 `fifoRkey` 和打印排错日志！'
    ),
    life='建连时在 [[ncclIbConnectionMetadata.devs]] 构造并经 TCP 交换；收到对端报文后拷贝保存在 [[ncclIbNetCommBase.remDevs]] 中伴随连接全生命周期。',
    m={
        'lid': 'InfiniBand 子网内本地标识符（`uint32_t`，Local Identifier，来自 `ibDev->portAttr.lid`）。同子网原生 IB 通信直接用 `dlid = info->lid` 寻址（跨子网时改用 FLID）。',
        'ib_port': '该物理网卡对应的 IB 物理端口号（`uint8_t`），配置对端地址句柄 `ah_attr.port_num` 时使用。',
        'mtu': '该端口当前生效的最大传输单元枚举（`enum ibv_mtu`，来自 `portAttr.active_mtu`，如 `IBV_MTU_4096`），建连时双方 QP 需设置一致的 `path_mtu`。',
        'link_layer': '该端口的链路层类型（`uint8_t`：InfiniBand 或 Ethernet/RoCE）。',
        'gid': '该端口的 128 位全局标识符（`union ibv_gid`，供 RoCEv2 和跨子网 IB 路由器使用），建连时填入对端 QP 的 `ah_attr.grh.dgid`。',
        'fifoRkey': '该物理卡 PD 下为控制 FIFO 缓冲区注册的远端访问密钥（`uint32_t`）：**发送方填的是 `comm->fifo` 的 `rkey`**（供接收方发 CTS 写过来），**接收方填的是 `rComm->sizesFifo` 的 `rkey`**（供发送方在 multi-send 时把各请求大小写过去）！',
        'remoteGid': '在接收对端元数据并存入 [[ncclIbNetCommBase.remDevs]] 后，将对端 `gid` 复制一份保存在此（`union ibv_gid`，`net_ib.cc:1557,1776`），专门用于后续错误日志清晰输出远端 RoCE/IB 地址。',
    },
)

N[1663] = dict(
    expect='ncclIbConnectionMetadata',
    zh='IB 全量建连元数据报文',
    key=True,
    brief='ncclIbConnect() 与 ncclIbAccept() 通过带外 TCP 互相发送的完整建连信息包，汇总全部 QP、成员网卡、FIFO 远端基址与 QoS 参数。',
    what=(
        '当发送方和接收方通过 TCP 交换完各自合并网卡数量（`SendDevList`/`RecvDevList`）并建好所有底层 QP 后，'
        '双方各组装一份 `ncclIbConnectionMetadata` 经 TCP 发给对方——只要收齐对方这份报文，双方就能瞬间把所有 QP 从 `INIT` 推到 `RTR → RTS`，正式打通 RDMA 数据高速公路！'
    ),
    life='在 `ncclIbConnect()`（`net_ib.cc:1433`）和 `ncclIbAccept()`（`net_ib.cc:1765`）中临时构造并拷入 `stage->buffer` 经非阻塞 TCP 收发，建连完成即销毁。',
    m={
        'qpInfo': '长度为 `NCCL_IB_MAX_QPS`（128）的 [[ncclIbQpInfo]] 数组，前 `nqps` 项依次保存本端所有 QP 的 QPN、ECE 参数与所属物理卡下标。',
        'devs': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的 [[ncclIbDevInfo]] 数组，前 `ndevs` 项依次保存本端每张成员物理卡的 LID/GID/MTU 和 FIFO `rkey`。',
        'devName': '本端虚拟合并网卡名称（`char[MAX_MERGED_DEV_NAME]`，如 `"mlx5_0+mlx5_1"`），发给对端便于打印双向建连信息与定位故障网卡。',
        'fifoAddr': '本端控制 FIFO 缓冲区的 64 位虚拟基地址（`uint64_t`）：发送方填入 `(uint64_t)comm->fifo` 供接收方写 CTS；接收方填入 `(uint64_t)rComm->sizesFifo` 供发送方写多收字节数表！',
        'ndevs': '本端虚拟合并网卡实际包含的成员物理卡数量（`int`，`1`～`4`），对端据此记录 `nRemDevs` 并确定 `nDataQps = max(localNdevs, nRemDevs)`。',
        'tc': '流量类别（`int`，Traffic Class，用于 RoCEv2 DSCP/ECN 拥塞控制标记），优先取 [[env:NCCL_IB_TC]]（FIFO QP 可单独用 [[env:NCCL_IB_FIFO_TC]]），否则取通信器 `config->trafficClass`。',
        'sl': '服务等级（`int`，Service Level，用于 IB 虚拟通道 VL / RoCE PFC 优先级），优先取 [[env:NCCL_IB_SL]]，写入 `qpAttr.ah_attr.sl`。',
    },
)

N[1675] = dict(
    expect='ncclIbListenComm',
    zh='IB 监听连接上下文',
    brief='ncclIbListen() 返回给第 11 章 recvNetResources.netListenComm 的真实底层对象，持有带外 TCP 监听套接字与异步 accept 现场。',
    what=(
        '当第 11 章 `recvProxySetup()` 调用 `ncclNet->listen()` 时，`ncclIbListen()`（`net_ib.cc:1336`）创建的实体就是 `ncclIbListenComm`。'
        '它并不提前创建 RDMA QP（因为此时还不知道谁会连过来、对方有几张合并网卡），而是只开一个带外 TCP 监听 [[ncclSocket]] 等待发送方敲门，并把自己的地址写进 [[ncclIbHandle]]！'
    ),
    life='在 `ncclIbListen()`（`net_ib.cc:1336`）分配并存入 [[recvNetResources.netListenComm]]；在 `ncclIbAccept()` 期间借用其 `sock` 和 `stage` 接纳连接；建连结束或出错时由 `ncclIbCloseListen()` 关闭 `sock` 并释放。',
    m={
        'dev': '该监听实例绑定的本端虚拟合并网卡索引（`int`，对应全局 `ncclIbMergedDevs[dev]`）。`ncclIbAccept()` 接到请求后按此索引取出合并网卡列表创建 QP。',
        'sock': '带外 TCP 监听套接字（[[ncclSocket]]），绑定在 `ncclIbIfAddr` 上等待远端发送方 `ncclIbConnect()` 发起 TCP 握手。',
        'stage': '接收端异步 `ncclIbAccept()` 使用的建连状态机现场（[[ncclIbCommStage]]），在多次非阻塞重入调用间保持进度。',
    },
)

# ==============================================================================
# 第四部分：RDMA 数据面核心引擎（QP / SendComm / RecvComm / FIFO / Flush / Request）
# ==============================================================================

N[1677] = dict(
    expect='ncclIbQp',
    zh='NCCL 封装的单个 RDMA QP',
    brief='把底层 ibv_qp 指针与“归属本端哪张物理卡、连向对端哪张物理卡”两个映射下标绑定的轻量级结构体。',
    what=(
        '当两端都启用了多网卡合并（例如本端 2 张物理卡、对端 2 张物理卡）时，同一条连接下有多条 QP 交错连在不同物理卡之间。'
        '发包时，拿到一条 `ncclIbQp` 就必须立刻知道：\n'
        '1. 用本端哪张物理卡的 `lkey`（看 `devIndex`）去读本地数据；\n'
        '2. 用对端哪张物理卡的 `rkey`（看 `remDevIdx`）去写对端内存！\n'
        '这个 16 字节的小结构体让多卡条带化发收在热路径上实现 O(1) 无分支寻址！'
    ),
    life='作为数组 `qps[NCCL_IB_MAX_QPS]` 内嵌在 [[ncclIbNetCommBase.qps]] 中，同时单个实例内嵌在 [[ncclIbGpuFlush.qp]] 中；建连时由 `ncclIbCreateQp()` 创建，销毁时由 `wrap_ibv_destroy_qp()` 销毁。',
    m={
        'qp': '底层 `libibverbs` 队列对指针（[[ibv_qp]]*），实际执行 `ibv_post_send()` 和 `ibv_post_recv()` 的硬件通道对象。',
        'devIndex': '该 QP 归属的**本端成员物理卡局部下标**（`int`，`0` 到 `vProps.ndevs - 1`），用于索引 `comm->devs[devIndex]`、`req->send.lkeys[devIndex]` 和对应物理卡的 CQ。',
        'remDevIdx': '该 QP 对端连接的**远端成员物理卡局部下标**（`int`，`0` 到 `nRemDevs - 1`），用于索引接收方发来的 `slots[r].rkeys[qp->remDevIdx]` 或 `remDevs[remDevIdx].fifoRkey`！',
    },
)

N[1674] = dict(
    expect='ncclIbNetCommDevBase',
    zh='连接内单张物理卡基础资源',
    brief='ncclIbSendCommDev 与 ncclIbRecvCommDev 共用的单卡基类，持有物理卡索引、共享 PD、独立 CQ 完成队列与本端 GID 信息。',
    what=(
        '由于一条逻辑连接可能跨越最多 `NCCL_IB_MAX_DEVS_PER_NIC`（4）张合并物理网卡，所以每个连接内部都按物理卡各维护一份 `ncclIbNetCommDevBase`：\n'
        '- `pd` 是从全局 [[ncclIbDev.pd]] 借来共享的（增加 `pdRefs`）；\n'
        '- `cq` 则是为**本连接在这张物理卡上专门创建**的独立完成队列（容量 `2 * MAX_REQUESTS * qpsPerConn`，`net_ib.cc:1233`），以便 `ncclIbTest()` 只轮询属于本连接的完成事件，避免不同连接互相干扰！'
    ),
    life='内嵌在 [[ncclIbSendCommDev.base]] 与 [[ncclIbRecvCommDev.base]] 中，由 `ncclIbInitCommDevBase()`（`net_ib.cc:1221`）初始化（拿 `pd`、建 `cq`），销毁时由 `ncclIbDestroyBase()` 毁 `cq` 并递减 `pdRefs`。',
    m={
        'ibDevN': '该成员网卡在全局物理网卡表 `ncclIbDevs[]` 中的下标（`int`），用于定位全局 `ncclIbDevs[ibDevN]` 的锁、`mrCache` 和 `portAttr`。',
        'pd': '借自全局 [[ncclIbDev.pd]] 的保护域指针（`ibv_pd*`），本连接在该物理卡上的所有 QP 与 MR 均绑定在此 PD 下。',
        'cq': '本连接在该物理卡上专属的完成队列指针（[[ibv_cq]]*）。本卡上的所有 QP 的发送和接收完成事件均汇入此 CQ，由 `ncclIbTest()` 调用 `ibv_poll_cq()` 收割。',
        'pad': '16 字节对齐填充数组（`uint64_t[2]`），用于保持外层结构体对齐与缓存行布局。',
        'gidInfo': '该物理端口选定的链路层与 GID 地址信息（[[ncclIbGidInfo]]），用于 QP 状态迁移与错误日志打印。',
    },
)

N[1680] = dict(
    expect='ncclIbMrHandle',
    zh='多物理卡合并 MR 句柄包装体',
    brief='ncclNetIb.regMr() 返回给上层的真实 mhandle 对象，内部打包了同一块缓冲区在虚拟合并网卡各成员物理卡上分别注册的 ibv_mr* 数组。',
    what=(
        '当上层 `net.cc` 调用 `ncclNet->regMr()` 注册一块缓冲时，它只期望拿到**一个**不透明的 `void* mhandle`。\n'
        '但如果底层是一张由 2 张或 4 张物理网卡合并而成的 [[ncclIbMergedDev]]，因为每张物理卡有自己独立的 `pd`，同一块显存必须在**每一张成员物理卡上分别注册一个 [[ibv_mr]]**！\n'
        '于是 `ncclIbMrHandle` 把最多 4 个 `ibv_mr*` 打包成一个整体返回给上层；运行时某条 QP 落在第 `devIndex` 张物理卡上，就顺手取 `mhandleWrapper->mrs[devIndex]->lkey` / `->rkey`！'
    ),
    life='在 `ncclIbRegMrDmaBufInternal()`（`net_ib.cc:1990`）堆上分配，逐张物理卡调用带缓存的 `ncclIbRegMrDmaBufInternal2()` 填入 `mrs[i]`；解注册时由 `ncclIbDeregMr()` 逐张递减缓存引用并 `free` 释放。',
    m={
        'mrs': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的底层 [[ibv_mr]] 指针数组（`ibv_mr*[4]`），前 `vProps.ndevs` 项依次对应同一块内存在各成员物理网卡 PD 上注册得到的 MR（均经过 [[ncclIbMrCache]] 缓存复用）。',
    },
)

N[1676] = dict(
    expect='ncclIbSendFifo',
    zh='RDMA CTS 发送许可 FIFO 槽',
    key=True,
    brief='接收方通过单边 RDMA Write 写进发送方内存的一条 64 字节“收货许可单（CTS）”，告诉发送方目标显存地址、rkey、容量上限、匹配 tag 与步号 idx。',
    what=(
        '初学者常好奇：**“InfiniBand 支持直接 RDMA Write 写远端显存，为什么 NCCL 不直接写，非要搞一个 FIFO？”**\n'
        '因为发包之前，发送方并不知道接收方这次 `irecv()` 想把数据放到**哪块显存地址**（特别是开启零拷贝用户缓冲注册或共享缓冲动态偏移时，每次地址和 `rkey` 都在变！）也不知道接收方显存槽有没有腾空！\n\n'
        '于是 NCCL 设计了经典的 **CTS（Clear-To-Send）单边 FIFO 协议**：\n'
        '1. 接收方准备好空缓冲调用 `ncclIbIrecv()` 时，把目标地址 `addr`、最大可收长度 `size`、各物理卡 `rkeys[]`、聚合请求数 `nreqs`、匹配 `tag` 和单调递增序号 `idx` 填进一条 64 字节的 `ncclIbSendFifo`；\n'
        '2. 接收方用一条极轻量的单边 `IBV_WR_RDMA_WRITE`（通常开启 [[env:NCCL_IB_USE_INLINE]] 内联发送，极快！）把它直接写进发送方内存里的 `comm->fifo[slot]`；\n'
        '3. 发送方 `ncclIbIsend()` 只需纯本地轮询 `volatile` 内存里的 `slots[0].idx == fifoHead + 1`（零网络开销、零中断！），一旦看到 `idx` 对上了、且 `tag` 匹配，立刻知道接收方已就位，直接照着 `addr` 和 `rkeys` 发动高速 `RDMA_WRITE_WITH_IMM`！'
    ),
    life='成对存在：接收方在 [[ncclIbRemFifo.elems]] 中本地组装，经单边 RDMA Write 写入发送方的 [[ncclIbSendComm.fifo]] 对应槽位，发送方消费完推进 `fifoHead` 后自动覆盖循环复用。',
    analogy='就像网购发货前的“电子收货地址回执单”：买家先填好自家门牌号（`addr`）、门禁密码（`rkeys`）、信箱容积（`size`）和暗号（`tag`），塞进卖家桌上的回执盒（`fifo`）；卖家看到单号（`idx`）到了，立刻按地址把大包裹直接送到买家家门口！',
    m={
        'addr': '接收方目标缓冲区的 64 位虚拟地址（`uint64_t`，指向接收方 GPU 显存或主机中转缓冲），发送方直接写入 `wr.wr.rdma.remote_addr`。',
        'size': '接收方本次准备好的目标缓冲区最大可容纳字节数（`uint64_t`），发送方用它校验实际发送字节数不会越界写爆接收方显存。',
        'rkeys': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的远端内存访问密钥数组（`uint32_t[4]`），存放该接收缓冲在接收方每张成员物理卡上的 `mr->rkey`。发送方某 QP 选定后直接取 `rkeys[qp->remDevIdx]`！',
        'nreqs': '本次接收方聚合多收（Multi-Receive）打包的请求总数（`uint32_t`，`1` 到 `NCCL_NET_IB_MAX_RECVS = 8`）。当 `nreqs > 1` 时，发送方会集齐全部 `nreqs` 个 `isend` 后一次打包批量发完！',
        'tag': '用于区分同一共享网卡连接上不同逻辑通道/子通信器的匹配标签（`uint32_t`），发送方 `ncclIbIsend()` 必须匹配 `slots[r].tag == tag` 才会将本次发送对号入座（`net_ib.cc:2215`）。',
        'idx': '从 `1` 开始单调递增的 FIFO 序列号（`uint64_t`，等于 `fifoTail + 1`）。极其关键：因为 `idx` 放在结构体末尾，RDMA Write 按序落盘时看到 `idx` 更新，就能保证前面的 `addr`、`size`、`rkeys`、`nreqs`、`tag` 已全部完整写入！',
        'padding': '16 字节尾部填充数组（`char[16]`），将 `sizeof(ncclIbSendFifo)` 精确补齐为 64 字节（32 字节的整数倍，匹配 CPU 缓存行并满足 `static_assert` 硬件对齐要求）。',
    },
)

N[1678] = dict(
    expect='ncclIbRemSizesFifo',
    zh='发送端多收尺寸回写 FIFO 代理',
    brief='ncclIbSendComm 用来把聚合多收（nreqs > 1）场景下各请求的真实发送字节数通过 RDMA Write 写回接收方 sizesFifo 的发送控制体。',
    what=(
        '在单请求发送（`nreqs == 1`）时，发送方可以把本次发送的实际字节数直接塞进 `IBV_WR_RDMA_WRITE_WITH_IMM` 的 32 位立即数 `imm_data` 里，零额外开销告诉接收方。\n\n'
        '但当接收方开启了 **Multi-Receive 聚合多收（`nreqs > 1`，最多 8 个请求合发）** 时，单个 32 位 `imm_data` 装不下 8 个请求的字节数！'
        '于是发送方在 `ncclIbMultiSend()`（`net_ib.cc:2092-2110`）里把这 `nreqs` 个真实字节数先填进本结构体的 `elems[slot]`，再在最后一个写工作请求 `lastWr`（`IBV_WR_RDMA_WRITE_WITH_IMM`）上顺带把 `elems[slot]` RDMA Write 到接收方的 [[ncclIbRecvComm.sizesFifo]] 对应槽位！'
    ),
    life='内嵌在 [[ncclIbSendComm.remSizesFifo]] 中；建连阶段保存接收方传来的 `addr` / `rkeys` 并将本地 `elems` 注册为 `mrs[]`；运行时仅当 `nreqs > 1` 时由 `ncclIbMultiSend()` 使用；关闭连接时注销 `mrs[]`。',
    m={
        'elems': '二维整型本地暂存数组（`int[MAX_REQUESTS][NCCL_NET_IB_MAX_RECVS]`），存放待 RDMA Write 回写给接收方的各请求真实发送字节数。',
        'fifoTail': '预留的尾部序号字段（`uint64_t`）。经核实 NCCL 2.28.9 源码，发送方直接复用 [[ncclIbSendComm.fifoHead]] 计算 `slot`，`remSizesFifo.fifoTail` 未在 `src/transport/net_ib.cc` 中读写。',
        'addr': '接收方 [[ncclIbRecvComm.sizesFifo]] 数组的 64 位远端虚拟基址（`uint64_t`，建连时从 `remMeta.fifoAddr` 取得，`net_ib.cc:1562`）。',
        'rkeys': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的远端访问密钥数组（`uint32_t[4]`），存放接收方各成员物理卡为 `sizesFifo` 注册的 `rkey`（来自 `remMeta.devs[i].fifoRkey`）。',
        'flags': '预留的发送标志字段（`uint32_t`）。经核实 NCCL 2.28.9 源码，仅在结构中声明镜像 `ncclIbRemFifo`，未在 `net_ib.cc` 中对 `remSizesFifo.flags` 读写。',
        'mrs': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的本地 MR 数组（`struct ibv_mr*[4]`），将本结构体 `elems` 分别注册到发送方各成员物理卡的 PD 上，供 `sge.lkey` 使用。',
        'sge': '复用的散聚元素描述符（[[ibv_sge]]），每次 `nreqs > 1` 时填入 `addr = (uint64_t)sizes`、`length = nreqs * sizeof(int)` 和当前物理卡 `lkey`，挂给 `lastWr` 一并发出。',
    },
)

N[1679] = dict(
    expect='ncclIbSendCommDev',
    zh='发送连接单物理卡资源体',
    brief='ncclIbSendComm 为每张成员物理网卡维护的专属资源，包含基类（PD/CQ/GID）、CTS FIFO 的 MR 以及 GIN 原子信号暂存区 MR。',
    what=(
        '由于一条 [[ncclIbSendComm]] 可能横跨最多 4 张合并物理网卡，每张卡需要各自注册一套针对共享内存结构的 MR，封装在 `ncclIbSendCommDev` 中：\n'
        '1. `base`：该卡的共享 `pd`、独立 `cq` 和 `gidInfo`；\n'
        '2. `fifoMr`：把 `comm->fifo` 注册给这张物理卡，好把它的 `rkey` 交给对端写 CTS；\n'
        '3. `putSignalScratchpadMr`：把 `comm->putSignalScratchpad` 注册给这张物理卡，供 IB GIN Proxy 发起远端原子 `FETCH_AND_ADD` 信号操作时承接返回旧值！'
    ),
    life='作为数组 `devs[NCCL_IB_MAX_DEVS_PER_NIC]` 内嵌在 [[ncclIbSendComm.devs]] 中，在 `ncclIbConnect()` 初始化并注册 MR，在 `ncclIbCloseSend()`（`net_ib.cc:2613`）逐项注销释放。',
    m={
        'base': '内嵌的单卡连接基类（[[ncclIbNetCommDevBase]]），包含物理卡下标 `ibDevN`、共享 `pd`、连接专属 `cq` 与本端 `gidInfo`。',
        'fifoMr': '将发送方 [[ncclIbSendComm.fifo]] 注册到本卡 PD 得到的 [[ibv_mr]] 指针（具远端写权限），其 `rkey` 在建连时发给接收方以供对方写 CTS 许可单。',
        'putSignalScratchpadMr': '将 [[ncclIbSendComm.putSignalScratchpad]]（8 字节）注册到本卡 PD 得到的 [[ibv_mr]] 指针（`net_ib.cc:1467`），专供 IB GIN Proxy 模式执行 `IBV_WR_ATOMIC_FETCH_AND_ADD` 时提供合法本地 `lkey`（`net_ib.cc:3149`）。',
    },
)

N[1668] = dict(
    expect='ncclProfilerInfo',
    zh='IB 请求级 QP 剖析信息（net_ib.cc）',
    brief='ncclIbRequest 内嵌的网卡剖析追踪结构体，记录单个请求拆发到最多 8 条 QP 上的剖析事件句柄、QP 编号与事件描述体。',
    what=(
        '在启用网络剖析（编译宏 `NCCL_ENABLE_NET_PROFILING`）且用户加载了性能剖析插件时，一条 `ncclIbRequest` 在多 QP 分片发送模式下可能会同时往多条 QP 投递工作请求。\n'
        '`ncclProfilerInfo` 为每个子请求最多追踪 `MAX_QPS_PER_REQ`（8）条 QP 的事件生命周期：在 `post_send` / `post_recv` 时调用 `ncclProfilerFunction(..., ncclProfilerNetEventStart, ...)` 启动事件并把句柄存入 `qpEventHandles[]`，在 `ncclIbTest()` 收割完对应 CQE 后逐一触发 `ncclProfilerNetEventStop`！'
    ),
    life='作为数组 `pInfo[NCCL_NET_IB_MAX_RECVS]` 内嵌在 [[ncclIbRequest.pInfo]] 中，随每次 `isend` / `irecv` 复位 `nEventHandles = 0`、发包时登记、收割完成时结束事件。',
    m={
        'qpEventHandles': '长度为 `MAX_QPS_PER_REQ`（8）的剖析事件句柄数组（`void*[8]`），每条拆发出去的 QP 工作请求对应一个事件句柄，完成时传给 `ncclProfilerNetEventStop`。',
        'qpIndex': '长度为 `MAX_QPS_PER_REQ`（8）的 QP 下标记录数组（`int[8]`），记录每个事件句柄对应的发送/接收 QP 索引，便于剖析数据还原多 QP 负载均衡情况。',
        'nEventHandles': '当前请求在本次发收中实际启动的 QP 剖析事件计数（`int`，`0` 到 `MAX_QPS_PER_REQ`）。',
        'data': 'IB 网卡剖析事件描述结构（[[ncclProfilerNetIbDescr_v1_t]]），向剖析插件传递 `type = ncclProfileQp`、物理卡下标 `device`、`wr_id`、字节数 `length` 和 `qpNum`。',
        'pHandle': '来自上层 Proxy 层的父事件句柄（`void*`，即第 10 章 [[ncclProxyEventHandle]] 传下来的步进事件句柄），用于把底层网卡 QP 耗时挂成上层 ProxyStep 的子节点！',
    },
)

N[1669] = dict(
    expect='ncclIbRequest',
    zh='IB 在途异步请求控制块',
    key=True,
    brief='ncclIbIsend / ncclIbIrecv / ncclIbIflush / ncclGinIbProxyIput 返回给上层的不透明 request 实体，追踪跨多物理卡多 QP 的完成计数与载荷信息。',
    what=(
        '在第 10 章 [[ncclProxySubArgs.requests]] 里存放的每一个 `void* request`，在 IB 传输层下指向的就是 [[ncclIbNetCommBase.reqs]] 池里的一个 `ncclIbRequest`！\n\n'
        '它把 4 种异步网卡操作统一抽象到同一个固定池（`MAX_REQUESTS = 256` 槽，因此每个槽位下标刚好能塞进 1 字节！这也是为什么一条 64 位 `wr_id` 一次就能编码打包最多 8 个子请求下标！`net_ib.cc:973`）：\n'
        '- `NCCL_NET_IB_REQ_SEND (1)`：记录待发数据指针 `send.data`、长度 `send.size`、各物理卡 `send.lkeys[]` 以及跨多 QP 切块进度 `send.offset`；\n'
        '- `NCCL_NET_IB_REQ_RECV (2)`：记录指向 `sizesFifo[slot]` 的 `recv.sizes` 指针，完成时把真实收到字节数回填给上层；\n'
        '- `NCCL_NET_IB_REQ_FLUSH (3)`：记录 1 字节自回环 RDMA Read 刷盘请求；\n'
        '- `NCCL_NET_IB_REQ_GIN_IPUT (4)`：记录 IB GIN 单边 Put/Signal 的目标 `iput.rank`！\n\n'
        '最核心的是 **`events[4]` 完成倒计时数组**：每次往某张物理卡提交 1 条需要确认的 WR，就把 `events[devIndex]++`；`ncclIbTest()` 每从该卡 CQ 捞出 1 个匹配 CQE，就把 `events[devIndex]--`；当所有 4 张卡的 `events[]` 全部归零时，代表本次跨多卡多 QP 的请求彻底完成，释放回池！'
    ),
    life='预分配在 [[ncclIbNetCommBase.reqs]] 固定数组中（共 `MAX_REQUESTS` 槽）；通过 `ncclIbGetRequest()` 找到 `type == UNUSED` 的槽分配，通过 `ncclIbFreeRequest()` 在 `ncclIbTest()` 完成后置回 `UNUSED` 归还。',
    sections={
        'base': '① 所属连接、请求类型与多卡完成事件计数',
        'send': '② 匿名联合体：发送（send）/ 接收（recv）/ GIN 单边写（iput）特有参数',
    },
    m={
        'base': '指向所属连接基类 [[ncclIbNetCommBase]] 的指针，方便 `ncclIbTest()` 仅凭 `void* request` 就能反查连接状态、错误统计和对象池。',
        'type': '当前请求类型及占用状态（`int`：`0=UNUSED` 空闲、`1=SEND` 发送、`2=RECV` 接收、`3=FLUSH` GPU 刷盘、`4=GIN_IPUT` GIN 单边 Put/Signal）。',
        'sock': '指向所属连接带外控制 [[ncclSocket]] 的指针（在各 `isend/irecv/iflush/iput` 赋值为 `&comm->base.sock`），便于发生硬件错误时定位并打印对端 IP 地址日志。',
        'events': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的**待完成硬件事件（CQE）倒计时数组**（`int[4]`）。每在物理卡 `i` 上投递一条 signaled WR 就 `events[i]++`，从卡 `i` 的 CQ 收到完成就 `events[i]--`；4 项全为 `0` 即宣告请求彻底完工！',
        'devBases': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的单卡基础资源指针数组（[[ncclIbNetCommDevBase]]*[4]），记录本次请求实际用到了哪些物理卡的 CQ，`ncclIbTest()` 只去轮询 `events[i] > 0` 的那几张卡的 `devBases[i]->cq`！',
        'pInfo': '长度为 `NCCL_NET_IB_MAX_RECVS`（8）的 [[ncclProfilerInfo]] 数组（受 `NCCL_ENABLE_NET_PROFILING` 宏保护），追踪每个子请求在多条 QP 上的剖析事件句柄。',
        'nreqs': '本次请求关联的聚合子请求数量（`int`，`1` 到 `8`）。发送端表示与几个同伴打包同发，接收端表示这次 `irecv` 一次挂了几个并发接收槽。',
        'send': '匿名联合体的发送分支结构体（`type == NCCL_NET_IB_REQ_SEND` 时有效）。',
        'send.size': '本发送请求的待发送总字节数（`int`）。',
        'send.data': '本发送请求的源缓冲区地址（`void*`，可以是 GPU 显存或主机缓冲）。',
        'send.lkeys': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的本地内存访问密钥数组（`uint32_t[4]`），提前从 [[ncclIbMrHandle.mrs]] 拷出，热路径拆发到不同物理卡 QP 时零间接寻址直接取 `lkeys[devIndex]`！',
        'send.offset': '在开启多 QP 分片发送（[[env:NCCL_IB_SPLIT_DATA_ON_QPS]]）或多网卡条带化时，记录本请求已向前面几条 QP 提交的字节偏移进度（`int`，每次递增 `chunkSize`，`net_ib.cc:2134,2178`）。',
        'recv': '匿名联合体的接收分支结构体（`type == NCCL_NET_IB_REQ_RECV` 时有效）。',
        'recv.sizes': '指向 [[ncclIbRecvComm.sizesFifo]] 对应槽位的整型数组指针（`int*`）。单收时从 CQE `wc->imm_data` 填入 `sizes[0]`，多收时由发送方 RDMA Write 直接填满 `sizes[0..nreqs-1]`，完成时原样返回给上层 `sizes[]`！',
        'iput': '匿名联合体的 IB GIN 单边写分支结构体（`type == NCCL_NET_IB_REQ_GIN_IPUT` 时有效）。',
        'iput.rank': '目标远端 rank 编号（`int`，`net_ib.cc:3046,3101`），供 `ncclGinIbProxyTest()` 定位对应对端的 `fullSendComm[rank]` 并轮询完成。',
    },
)

N[1681] = dict(
    expect='ncclIbNetCommBase',
    zh='IB 收发连接公共基类',
    key=True,
    brief='ncclIbSendComm 与 ncclIbRecvComm 首成员内嵌的公共基类（按 32 字节对齐），统管虚拟设备属性、256 个请求池、最多 128 条 QP 与远端网卡信息。',
    what=(
        '在 C 风格继承下，[[ncclIbSendComm.base]] 和 [[ncclIbRecvComm.base]] 的偏移 `0` 处都是 `ncclIbNetCommBase`！'
        '因此所有收发通用的函数——如 `ncclIbRegMr`、`ncclIbDeregMr`、`ncclIbTest`、`ncclIbGetRequest`、`ncclIbFreeRequest`——都可以直接把 `void* sendComm/recvComm` 强转成 `ncclIbNetCommBase*` 统一操作，并通过 `isSend` 区分具体子类！\n\n'
        '它同时掌管着整个 RDMA 连接的多 QP 调度中枢：`qps[128]` 存放所有物理 QP，`qpIndex` 实现多 QP 轮询负载均衡，`nDataQps` 控制不拆分数据时每步并行用几条 QP 跑满多网卡！'
    ),
    life='内嵌在 [[ncclIbSendComm]] 和 [[ncclIbRecvComm]] 首部，随 `ncclIbConnect()` / `ncclIbAccept()` 分配初始化，随 `ncclIbCloseSend()` / `ncclIbCloseRecv()` 销毁。',
    sections={
        'vProps': '① 虚拟合并网卡属性、方向与固定请求对象池',
        'qps': '② 多 QP 数组与轮询调度游标',
        'sock': '③ 带外套接字、就绪标志、远端设备信息与故障统计',
    },
    m={
        'vProps': '本端虚拟合并网卡属性副本（[[ncclNetVDeviceProps_v11_t|ncclNetVDeviceProps_t]]），记录本连接实际绑定了哪几张物理网卡（`ndevs` 与 `devs[]`）。',
        'isSend': '布尔方向标记（`bool`：`true` 表示外层是 [[ncclIbSendComm]]，`false` 表示外层是 [[ncclIbRecvComm]]），供通用 `regMr`/`deregMr` 函数决定如何定位 `devs[]` 的 `ncclIbNetCommDevBase`。',
        'reqs': '固定长度的异步请求控制块对象池（`struct ncclIbRequest[MAX_REQUESTS]`，共 256 槽）。因为容量不超过 256，每个请求下标 `req - base.reqs` 恰好占 8 比特，方便将最多 8 个子请求下标打包进单个 64 位 `wr_id`！',
        'qps': '长度为 `NCCL_IB_MAX_QPS`（128）的 [[ncclIbQp]] 数组，存放本连接建立的全部底层 RDMA 队列对（实际有效数量为 `nqps`）。',
        'nqps': '本连接实际建立的总 QP 数量（`int`，取本端与对端所需 QP 数的较大值，`net_ib.cc:1423`，由合并网卡数与 [[env:NCCL_IB_QPS_PER_CONNECTION]] 决定）。',
        'qpIndex': '轮询选择下一条 QP 的循环游标（`int`，`0` 到 `nqps - 1`）。每次发包或发 CTS 后按 `(qpIndex + 1) % nqps` 递增，把流量均匀打散到所有 QP 与物理网卡上！',
        'devIndex': '建连或轮询时记录当前设备遍历下标（`int`）。',
        'sock': '本连接专属的带外 TCP 控制套接字（[[ncclSocket]]），用于建连握手交换元数据及 `ready` 确认，并保留供报错日志输出对端地址，在 `CloseSend`/`CloseRecv` 时关闭。',
        'ready': '连接最终就绪标志（`int`，`0` 未就绪，`1` 双方 QP 均已达 RTS）。发送方置 `1` 后发给接收方确认，数据面 `isend()` 会检查 `ready` 防止未就绪误发（`net_ib.cc:2192`）。',
        'nRemDevs': '对端虚拟合并网卡包含的物理卡数量（`int`，`1`～`4`，来自 `remMeta.ndevs`）。',
        'nDataQps': '当关闭按全 QP 切分（[[env:NCCL_IB_SPLIT_DATA_ON_QPS]]=0）时，单次发送并行使用的条带 QP 数量（`int`，等于 `max(vProps.ndevs, nRemDevs)`，`net_ib.cc:1595`），确保即使不把数据拆到所有逻辑 QP，也至少覆盖全部合并物理网卡跑满硬件带宽！',
        'remDevs': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的远端成员网卡元数据副本（[[ncclIbDevInfo]] 数组），保留对端 `fifoRkey`、`gid`、`remoteGid` 供运行时发 CTS 和日志输出。',
        'stats': '连接级异步致命错误计数（[[ncclIbStats]]），建连时将指针作为 `cq_context` 传入 CQ，当后台异步事件线程捕获该 CQ 故障时自动递增！',
    },
)

N[1682] = dict(
    expect='ncclIbSendComm',
    zh='IB 发送端连接完整实体',
    key=True,
    brief='ncclIbConnect() 返回给第 11 章 sendNetResources.netSendComm 的真实底层对象，集成 CTS 接收 FIFO、复用的 SGE/WR 模板、多卡资源与多收尺寸回写代理。',
    what=(
        '这就是你在第 11 章 [[sendNetResources.netSendComm]] 里苦苦追寻的 **InfiniBand 发送端本体**！\n\n'
        '为了把热路径延迟压到极致，`ncclIbSendComm` 做了大量面向 CPU 缓存和硬件对齐的精巧布局（源码 1178–1182 行有多条 `static_assert` 强制 32 字节对齐）：\n'
        '1. **本地接收 CTS 的二维槽 `fifo[256][8]`**：已向网卡注册为 `fifoMr`，接收方直接用单边 RDMA Write 把目标地址写进来，发送方轮询 `fifo[fifoHead % MAX_REQUESTS]` 零拷贝匹配；\n'
        '2. **在途匹配表 `fifoReqs[256][8]`**：当聚合多收 `nreqs > 1` 时，前几个到达的 `ncclIbIsend()` 先登记进 `fifoReqs[slot][r]` 暂存，等最后一个子请求到齐，立刻调 `ncclIbMultiSend()` 用预分配的 `sges[]` 和 `wrs[]` 一把链式 `ibv_post_send()` 全部轰出！\n'
        '3. **自适应路由与多收支持**：`ar` 记录是否全合并网卡都支持自适应路由，`remSizesFifo` 负责把多收字节数表写回接收方，`putSignalScratchpad` 则额外支撑 IB GIN 的原子信号写！'
    ),
    life='由 `ncclIbConnect()`（`src/transport/net_ib.cc:1374`）通过 `ncclIbMalloc`（对齐分配）创建，最终返回给 [[sendNetResources.netSendComm]]（或在共享连接模式下缓存进 [[ncclSharedNetComms.sendComm]]）；连接关闭时由 `ncclIbCloseSend()`（`net_ib.cc:2605`）释放全部 QP/MR/Socket 和自身。',
    sections={
        'base': '① 公共基类与 32 字节对齐的硬件热路径数组（FIFO / SGE / WR）',
        'devs': '② 多物理卡资源、多收匹配表与自适应路由 / GIN 暂存区',
    },
    m={
        'base': '内嵌的公共连接基类（[[ncclIbNetCommBase]]，位于偏移 0，32 字节对齐），包含 `vProps`、`reqs` 池、`qps` 数组、`sock` 和 `remDevs`。',
        'fifo': '二维 CTS 许可接收环（`struct ncclIbSendFifo[MAX_REQUESTS][NCCL_NET_IB_MAX_RECVS]`，32 字节对齐）。接收方每调一次 `irecv`，就通过单边 RDMA Write 往 `fifo[slot][0..nreqs-1]` 写下目标显存地址与 `rkeys`，发送方按 `fifoHead` 顺序消费！',
        'sges': '预分配复用的散聚描述数组（`struct ibv_sge[NCCL_NET_IB_MAX_RECVS]`，共 8 项，32 字节对齐），供 `ncclIbMultiSend()` 填写各子请求的源地址、块长与 `lkey`，免去热路径栈初始化开销。',
        'wrs': '预分配复用的发送工作请求链表模板（`struct ibv_send_wr[NCCL_NET_IB_MAX_RECVS + 1]`，共 **9** 项，32 字节对齐）。为什么多 1 项？前 `nreqs` 项对应真实数据写，第 `nreqs + 1` 项（`lastWr`）专门留给 **多收尺寸回写或自适应路由的 0 字节 `RDMA_WRITE_WITH_IMM` 保序屏障**！',
        'devs': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的 [[ncclIbSendCommDev]] 数组，依次对应本端虚拟合并网卡的每张成员物理卡。',
        'fifoReqs': '二维暂存请求指针表（`struct ncclIbRequest*[MAX_REQUESTS][NCCL_NET_IB_MAX_RECVS]`），在 `nreqs > 1` 聚合多收时，按 `tag` 逐个暂存已到达的 `ncclIbIsend()` 请求指针，集齐全部 `nreqs` 个后一并调用 `ncclIbMultiSend()` 发送并清空。',
        'remSizesFifo': '内嵌的多收尺寸回写代理（[[ncclIbRemSizesFifo]]），当 `nreqs > 1` 时负责把各子请求的真实发送字节数 RDMA Write 到接收方的 `sizesFifo`。',
        'fifoHead': '发送方消费 `fifo` 的单调递增头部序列号（`uint64_t`，从 `0` 开始）。每次查槽用 `slot = fifoHead % MAX_REQUESTS`、`idx = fifoHead + 1`，集齐发完一整槽后 `fifoHead++`！',
        'ar': '本发送连接生效的自适应路由（Adaptive Routing）总开关（`int`）。建连时取所有成员物理卡 `ncclIbDev.ar` 的逻辑与——只有当合并的所有物理卡都启用 AR 时才为 `1`（`net_ib.cc:1426-1431`），触发大包（大于 [[env:NCCL_IB_AR_THRESHOLD]]）追加 0 字节 `RDMA_WRITE_WITH_IMM` 屏障。',
        'putSignalScratchpad': '8 字节本地暂存区（`uint64_t`），已注册为 [[ncclIbSendCommDev.putSignalScratchpadMr]]。IB GIN 执行远端原子加 `IBV_WR_ATOMIC_FETCH_AND_ADD` 时，RDMA 规范要求把远端旧值写回一块本地 MR，此处即充当该无害垃圾桶！',
    },
)

N[1683] = dict(
    expect='ncclIbGpuFlush',
    zh='接收端纯网卡自回环 GPU Flush 控制体',
    brief='ncclIbRecvCommDev 内嵌的 GPU 显存一致性刷写引擎，通过一条自连回环 QP 发起 1 字节 RDMA Read 强迫 PCIe 写缓冲全部落盘。',
    what=(
        '当 GPUDirect RDMA 接收数据落进 GPU 显存后，在部分 PCIe Switch/Root Complex 拓扑上，网卡报告收到数据（CQE）时，最后几个缓存行可能还“飘”在 PCIe 写缓冲里，GPU 立刻去读会读到旧数据！\n\n'
        '如果机器没装 GDRCopy（第 11 章的 `gdcFlush` 不可用），`ncclIbIflush()`（`net_ib.cc:2424`）就祭出这个极其硬核的纯硬件方案——**`ncclIbGpuFlush`**：\n'
        '1. 建连时为每张成员物理卡建一条**自己连自己的回环 QP（`gpuFlush.qp`）**，并把 4 字节主机变量 `rComm->gpuFlushHostMem` 注册为 `hostMr`、填好 1 字节的 `sge`；\n'
        '2. 每次 `ncclIbIflush()` 被调用，就在这条自回环 QP 上发一条 **1 字节 `IBV_WR_RDMA_READ`**，从刚收到数据的 GPU 显存读 1 个字节回到主机 `gpuFlushHostMem`；\n'
        '3. 根据 PCIe 总线硬件保序规则，**后发的 PCIe 读事务绝不能超越先发的 PCIe 写事务**——因此一旦这条 1 字节读返回 CQE，前面整批 GPU 显存数据 100% 已经安全落盘对 GPU 可见！'
    ),
    life='内嵌在 [[ncclIbRecvCommDev.gpuFlush]] 中；当 `rComm->flushEnabled` 为真时在 `ncclIbAccept()`（`net_ib.cc:1839-1855`）注册 `hostMr` 并建立自回环 `qp`；在 `ncclIbCloseRecv()` 中销毁。',
    analogy='就像往一条单行道隧道（PCIe 总线）里放完 100 辆货车（RDMA Write 数据包）后，马上从隧道另一头派一辆快递摩托（1 字节 RDMA Read）逆向去查最后一辆货车的车牌——只要摩托带回了车牌，就说明前面 100 辆货车肯定全部驶出隧道进库了！',
    m={
        'hostMr': '将主机内存 [[ncclIbRecvComm.gpuFlushHostMem]]（`sizeof(int)`）注册到本物理卡 PD 得到的 [[ibv_mr]] 指针，作为 1 字节 RDMA Read 的本地落地目标。',
        'sge': '预先填好的 1 字节散聚描述体（[[ibv_sge]]：`addr = &gpuFlushHostMem`、`length = 1`、`lkey = hostMr->lkey`），每次 `ncclIbIflush()` 直接复用无需重复构造。',
        'qp': '本物理卡上**自己连接自己（Loopback）**的专用刷盘队列对（[[ncclIbQp]]），`ncclIbAccept()` 直接用本卡自身的 `qpn` 和 `devInfo` 将其推到 `RTR → RTS`（`net_ib.cc:1852`）。',
    },
)

N[1684] = dict(
    expect='ncclIbRemFifo',
    zh='接收端 CTS FIFO 发送代理',
    brief='ncclIbRecvComm 用来本地组装 CTS 许可单并通过单边 RDMA Write 推送给发送方 comm->fifo 的发送控制体。',
    what=(
        '与发送方的 [[ncclIbSendComm.fifo]] 一对一镜像配对：每当接收方调用 `ncclIbIrecv()` 准备好 `n` 个接收缓冲（`n = 1..8`）时，'
        '`ncclIbPostFifo()`（`net_ib.cc:2283`）先在本地 `remFifo.elems[slot]` 填好 `n` 条 [[ncclIbSendFifo]]，'
        '再往远端 `remFifo.addr + slot * ...` 发起一条单边 `IBV_WR_RDMA_WRITE`（若开启 [[env:NCCL_IB_USE_INLINE]] 且长度不大则附带 `IBV_SEND_INLINE` 标志，直接把 64 字节载荷塞进网卡门铃免去一次 PCIe DMA 读！），然后把 `fifoTail++`！'
    ),
    life='内嵌在 [[ncclIbRecvComm.remFifo]] 中；在 `ncclIbAccept()`（`net_ib.cc:1833-1836`）填入对端 `addr`、注册各卡 `fifoMr` 并配置 `flags`；每次 `ncclIbIrecv()` 由 `ncclIbPostFifo()` 读写。',
    m={
        'elems': '接收方本地组装 CTS 许可单的二维环形数组（`struct ncclIbSendFifo[MAX_REQUESTS][NCCL_NET_IB_MAX_RECVS]`），在每张物理卡上注册为 [[ncclIbRecvCommDev.fifoMr]]，作为单边 RDMA Write 的源缓冲。',
        'fifoTail': '接收方发往发送方 CTS FIFO 的单调递增尾部序列号（`uint64_t`，从 `0` 开始）。每次取 `slot = fifoTail % MAX_REQUESTS`，写入 `idx = fifoTail + 1`，发完后 `fifoTail++`。',
        'addr': '远端发送方 [[ncclIbSendComm.fifo]] 数组的 64 位虚拟基地址（`uint64_t`，建连时从发送方 `remMeta.fifoAddr` 取得，`net_ib.cc:1833`）。',
        'flags': '发送 CTS RDMA Write 时附加的 Verbs 发送标志（`uint32_t`）。开启 [[env:NCCL_IB_USE_INLINE]]（默认开启）时设为 `IBV_SEND_INLINE`，把小 CTS 直接随门铃下发以大幅降低延迟。',
    },
)

N[1685] = dict(
    expect='ncclIbRecvCommDev',
    zh='接收连接单物理卡资源体',
    brief='ncclIbRecvComm 为每张成员物理网卡维护的专属资源，包含基类（PD/CQ/GID）、自回环 GPU Flush 引擎、CTS 源 MR/SGE 与 sizesFifo MR。',
    what=(
        '与发送端的 [[ncclIbSendCommDev]] 对称，`ncclIbRecvCommDev` 封装了接收连接在单张物理网卡上的 5 项核心对象：\n'
        '- `base`（PD/CQ/GID）；\n'
        '- `gpuFlush`（自回环 1 字节 RDMA Read 刷盘引擎）；\n'
        '- `fifoMr` + `fifoSge`（把本地 `remFifo.elems` 写给发送方的 MR 与 SGE）；\n'
        '- `sizesFifoMr`（把本地 `sizesFifo` 开放给发送方写多收字节数的 MR）。'
    ),
    life='作为数组 `devs[NCCL_IB_MAX_DEVS_PER_NIC]` 内嵌在 [[ncclIbRecvComm.devs]] 中，在 `ncclIbAccept()` 初始化，在 `ncclIbCloseRecv()`（`net_ib.cc:2634`）逐项注销释放。',
    m={
        'base': '内嵌的单卡连接基类（[[ncclIbNetCommDevBase]]），包含 `ibDevN`、共享 `pd`、连接专属 `cq` 与本端 `gidInfo`。',
        'gpuFlush': '内嵌的自回环 GPU Flush 控制体（[[ncclIbGpuFlush]]），仅当 `rComm->flushEnabled != 0` 时初始化并投入 `ncclIbIflush()` 使用。',
        'fifoMr': '将接收方本地 [[ncclIbRemFifo.elems]] 注册到本卡 PD 得到的 [[ibv_mr]] 指针，为非 Inline 模式发 CTS 提供合法 `lkey`。',
        'fifoSge': '预置好 `lkey = fifoMr->lkey` 的散聚描述体（[[ibv_sge]]），每次 `ncclIbPostFifo()` 只需更新 `addr` 和 `length` 即可直接挂给 RDMA Write WR。',
        'sizesFifoMr': '将接收方 [[ncclIbRecvComm.sizesFifo]] 注册到本卡 PD 得到的 [[ibv_mr]] 指针（具远端写权限），其 `rkey` 在建连时发给发送方，供发送方在多收（`nreqs > 1`）时回写各请求真实字节数！',
    },
)

N[1686] = dict(
    expect='ncclIbRecvComm',
    zh='IB 接收端连接完整实体',
    key=True,
    brief='ncclIbAccept() 返回给第 11 章 recvNetResources.netRecvComm 的真实底层对象，集成多卡资源、CTS 发送代理、多收字节数表与自回环 GPU Flush 缓冲。',
    what=(
        '这就是第 11 章 [[recvNetResources.netRecvComm]] 指向的 **InfiniBand 接收端本体**！\n\n'
        '运行时的完整接收闭环都在它里面一气呵成：\n'
        '1. 上层调用 `ncclIbIrecv(rComm, n, data, sizes, ...)`：分配 [[ncclIbRequest]]，把 `req->recv.sizes` 指向 `sizesFifo[slot]`，先向 QP 投递空 `ibv_post_recv()`（只为了捕获发送方最后的 `RDMA_WRITE_WITH_IMM` 完成事件），再通过 `remFifo` 给发送方发一条 CTS 许可单！\n'
        '2. `ncclIbTest()` 轮询各卡 CQ 收割 CQE：若 `n == 1` 直接从 `wc->imm_data` 拿到真实字节数；若 `n > 1` 则发送方已把全部 `n` 个真实字节数 RDMA Write 进了 `sizesFifo[slot]`！\n'
        '3. 若 `flushEnabled == 1` 且上层调用 `ncclIbIflush()`：用对应物理卡的 `devs[i].gpuFlush` 向 `gpuFlushHostMem` 发一条 1 字节自回环 RDMA Read 完成 PCIe 刷盘！'
    ),
    life='由 `ncclIbAccept()`（`src/transport/net_ib.cc:1681`）分配并完成握手，最终返回给 [[recvNetResources.netRecvComm]]（或缓存进 [[ncclSharedNetComms.recvComm]]）；退出时由 `ncclIbCloseRecv()`（`net_ib.cc:2627`）释放全部资源。',
    m={
        'base': '内嵌的公共连接基类（[[ncclIbNetCommBase]]，位于偏移 0），包含 `vProps`、`reqs` 池、`qps`、`sock` 和 `remDevs`。',
        'devs': '长度为 `NCCL_IB_MAX_DEVS_PER_NIC`（4）的 [[ncclIbRecvCommDev]] 数组，对应本端虚拟合并网卡的每张成员物理卡。',
        'remFifo': '内嵌的 CTS FIFO 发送代理（[[ncclIbRemFifo]]），负责把每次 `irecv` 准备好的目标地址与 `rkeys` 推给发送方。',
        'sizesFifo': '二维整型多收尺寸接收表（`int[MAX_REQUESTS][NCCL_NET_IB_MAX_RECVS]`），已注册为各卡 `sizesFifoMr`。发送方在 `nreqs > 1` 聚合多收时，通过最后一个 WR 直接把各请求真实发送字节数 RDMA Write 进这里！',
        'gpuFlushHostMem': '4 字节主机内存目标变量（`int`），已注册为 `gpuFlush.hostMr`。`ncclIbIflush()` 发起的 1 字节自回环 RDMA Read 把读回的 1 字节无害写入此处，只为借 PCIe 读操作把前面的显存写队列全部刷净！',
        'flushEnabled': '是否启用并初始化了纯网卡自回环 GPU Flush（`int`：`1` 启用，`0` 关闭，`net_ib.cc:1825`）。当支持 GDR/DMA-BUF 且未通过 [[env:NCCL_GDR_FLUSH_DISABLE]] 禁用时置 `1`。',
    },
)

# ==============================================================================
# 第五部分：IB GIN（GPU-Initiated Networking）扩展桥接结构
# ==============================================================================

N[1687] = dict(
    expect='ncclIbGinProxyMrHandle',
    zh='IB GIN Proxy 全集群 MR 句柄',
    brief='IB GIN Proxy 后端注册对称显存后返回的句柄，聚合了本地 ibv_mr 包装体以及全集群所有 rank 的虚拟基址数组与 rkey 数组。',
    what=(
        '在 NCCL 2.28 全新引入的 **GIN（GPU-Initiated Networking，GPU 主动发起网络通信，[[env:NCCL_GIN_ENABLE]]）** 对称内存模型中，'
        '每个 rank 都要能够随时向任意远端 `rank` 的指定偏移发起单边 `Put`（`RDMA_WRITE`）和 `Signal`（`RDMA_ATOMIC_FETCH_AND_ADD`），不再走传统双边 CTS FIFO！\n\n'
        '因此 `ncclGinIbProxyRegMrSymDmaBuf()`（`src/transport/net_ib.cc:2987`）在注册一块对称显存时，不仅调用 `ncclIbRegMrDmaBufInternal()` 拿到本卡 `mrHandle`，'
        '还紧接着调用 `cComm->allGather()` 把全集群所有 `nranks` 个 rank 各自的缓冲起始地址收集到 `base_vas[]`、把各自的 `rkey` 收集到 `rkeys[]`！'
        '后续发起单边 `iput(rank, dstOff, ...)` 时，直接 `base_vas[rank] + dstOff` 和 `rkeys[rank]` 秒算出远端目标地址与密钥！'
    ),
    life='由 `ncclGinIbProxyRegMrSymDmaBuf()`（`net_ib.cc:2987`）分配并通过 `allGather` 填充全集群地址/密钥表；在 `ncclGinIbProxyIput()` / `ncclGinIbProxyIputSignal()` 中高频查表使用；解注册时由 `ncclGinIbProxyDeregMrSym()`（`net_ib.cc:3010`）注销 `mrHandle` 并释放数组与自身。',
    m={
        'mrHandle': '指向本地注册得到的 [[ncclIbMrHandle]] 指针，提供本地发送源地址所需的 `mrHandle->mrs[0]->lkey` 以及解注册时传入 `ncclNetIb.deregMr()`。',
        'base_vas': '长度为 `cComm->nranks` 的全集群虚拟基址数组（`uintptr_t*`），经 `cComm->allGather()` 收集，`base_vas[r]` 保存第 `r` 号 rank 上这块对称缓冲的起始虚拟地址。',
        'rkeys': '长度为 `cComm->nranks` 的全集群远端访问密钥数组（`uint32_t*`），经 `cComm->allGather()` 收集，`rkeys[r]` 保存第 `r` 号 rank 该对称缓冲的网卡 `rkey`。',
    },
)

N[1688] = dict(
    expect='ncclGinIbCollComm',
    zh='IB GIN 集合通信与建连桥接体',
    key=True,
    brief='定义在 net_ib_gin.h 中的 IB GIN 集合上下文，封装全互联 IB 连接、环形引导连接以及 allGather / allToAll 建连原语，同时服务 Proxy GIN 与 GDAKI 两大后端。',
    what=(
        'NCCL 2.28 的 InfiniBand GIN（由 [[env:NCCL_GIN_TYPE]] 选择）支持两种后端：\n'
        '1. **Proxy GIN（`ncclGinIbProxy`）**：借助本机全互联的 IB Verbs 连接池（`fullSendComm[]` / `fullRecvComm[]`）由 Proxy 线程代发 `RDMA_WRITE + ATOMIC_FETCH_AND_ADD`；\n'
        '2. **GDAKI（GPUDirect Async Kernel-Initiated，`src/transport/gdaki/gin_host_gdaki.cc`）**：借助 DOCA GPUNetIO 让 GPU kernel **绕过 CPU 直接敲网卡门铃**！\n\n'
        '`ncclGinIbCollComm` 就是架在 `net_ib.cc` 与 `gin_host_gdaki.cc` 之间的**统一桥接结构体**：'
        '`ncclGinIbConnect()`（`net_ib.cc:2803`）先在所有参与 rank 之间建好一条轻量级 IB 环（`sendComm` / `recvComm`）用来实现无 Bootstrap 依赖的 `allGather()` 和 `allToAll()`（并在 Proxy 模式下建立全互联 `fullSendComm[nranks]` / `fullRecvComm[nranks]`），'
        '同时把 `getProperties`、`allGather`、`allToAll`、`getGidIndex` 四个函数指针注入其中——GDAKI 后端只需拿着这一个 `ncclGinIbCollComm` 就能轻松完成全集群 QP 信息交换与 `rkey` 广播！'
    ),
    life='由 `ncclGinIbConnect()`（`src/transport/net_ib.cc:2803`）分配并初始化环形/全互联连接与回调函数表，交由 [[ncclGinState]]（第 16 章）和 GDAKI 后端在创建上下文与注册对称内存期间使用；销毁时由 `ncclGinIbCloseColl()` 关闭全部底层 IB 连接并释放。',
    sections={
        'rank': '① 集群规模、环形引导连接与全互联 IB 连接数组',
        'dev': '② 网卡号、后端上下文与 4 个建连/元数据交换回调',
    },
    m={
        'rank': '本卡在该 GIN 集合通信组内的 rank 编号（`int`，`0` 到 `nranks - 1`）。',
        'nranks': '参与该 GIN 集合通信组的总 rank 数量（`int`），决定 `fullSendComm` / `fullRecvComm` 和全集群 `rkeys` / `base_vas` 数组的长度。',
        'recvComm': '指向环上**前驱 rank** 的底层 [[ncclIbRecvComm]] 指针（`void*`），用于 `ncclGinIbAllGather()` 环形元数据广播的接收方向，也充当 Proxy GIN 注册 MR 时的 PD 载体。',
        'sendComm': '指向环上**后继 rank** 的底层 [[ncclIbSendComm]] 指针（`void*`），与 `recvComm` 配对完成环形 `ncclGinIbAllGather()` 控制面广播。',
        'fullRecvComm': '长度为 `nranks` 的全互联接收连接指针数组（`void**`，每项为 [[ncclIbRecvComm]]*）。在全互联模式下，与任意 `peer` 之间都预建好直连 IB 通道，用于 Proxy GIN 点对点接收与资源清理。',
        'fullSendComm': '长度为 `nranks` 的全互联发送连接指针数组（`void**`，每项为 [[ncclIbSendComm]]*）。在 Proxy GIN 模式下，向目标 `rank` 发单边 `iput` / `iputSignal` 时直接取出 `fullSendComm[rank]` 投递 RDMA WR！',
        'dev': '该 GIN 集合通信绑定的 IB 网卡设备索引（`int`），传给 `getProperties(dev, ...)` 查询设备属性。',
        'ginCtx': '指向具体 GIN 后端上下文的不透明指针（`void*`）：在 GDAKI 后端下指向 `struct gdaki_context*`（`gin_host_gdaki.cc:793`），保存 GPU 直驱 QP、信号/计数器池与 DOCA 设备对象。',
        'getProperties': '查询 IB 网卡属性的回调函数指针（指向 `ncclIbGetProperties`），供 GDAKI 后端在无需直接依赖 `net_ib.cc` 内部全局表的情况下获取网卡属性。',
        'allGather': '基于内部 IB 环实现的全集群 `AllGather` 回调函数指针（指向 `ncclGinIbAllGather`），供 Proxy GIN 和 GDAKI 在注册对称内存时广播全集群 `rkey` 与 `base_va`！',
        'allToAll': '基于 `allGather` 实现的全集群 `AllToAll` 回调函数指针（指向 `ncclGinIbAllToAll`），供 GDAKI 建连时全集群两两交换 `gdaki_exch_info`（每对端独立的 QPN 与握手参数，`gin_host_gdaki.cc:664`）。',
        'getGidIndex': '查询最佳 IB/RoCE GID 索引的回调函数指针（指向 `ncclIbGetGidIndex`），让 GDAKI 后端复用与 `net_ib.cc` 完全一致的 RoCEv2/IB GID 选择策略（`gin_host_gdaki.cc:608`）。',
    },
)
