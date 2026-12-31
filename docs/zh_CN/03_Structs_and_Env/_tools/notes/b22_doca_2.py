# -*- coding: utf-8 -*-
"""第 24 批次（b22_doca_2）：C23 下半 —— DOCA GPUNetIO 内部实现（doca-gpunetio/src/ 下 13 个文件）

覆盖范围：
  起点 [tid 1582] doca_gpu_mtable (src/transport/gdaki/doca-gpunetio/src/doca_gpunetio.cpp:60)
  终点 [tid 1635] doca_verbs_umem (src/transport/gdaki/doca-gpunetio/src/doca_verbs_umem.hpp:43)
  共 43 个类型，其中 5 个为 C20/C21 的完全相同副本（copyOf 自动继承，本文件不重复写）：
    - [tid 1586] gdr_mh_s (copyOf 572 @ C20 gdrwrap.h)
    - [tid 1599] ibv_global_route (copyOf 611 @ C21 ibvcore.h)
    - [tid 1600] ibv_ah_attr (copyOf 614 @ C21 ibvcore.h)
    - [tid 1601] ibv_atomic_cap (copyOf 588 @ C21 ibvcore.h)
    - [tid 1603] ibv_pd (copyOf 603 @ C21 ibvcore.h)
  本文件编写其余 38 个非副本类型（注：CHAPTER_INTRO['C23'] 已在 b22_doca_1.py 中完成，此处不重复定义）。
"""

N = {}

# =====================================================================
# 第一部分：GPU 显存台账、GDRCopy 动态符号表、CPU Proxy 后台线程与内部 WQE 段
#   doca_gpunetio.cpp / doca_gpunetio_gdrcopy.cpp / doca_internal.hpp
# =====================================================================

N[1582] = dict(
    expect='doca_gpu_mtable',
    zh='DOCA GPU 显存分配台账条目',
    brief='记录单次 `doca_gpu_mem_alloc()` 分配出来的 GPU/CPU 对齐内存块元信息：包括原始未对齐地址、对齐后的 GPU/CPU 双视角地址、内存类型以及可选的 GDRCopy 映射句柄，供释放时精准归还！',
    what=(
        'GPU 队列缓冲（SQ/CQ/DBR）和 GDRCopy 映射都要求按 64KB（`GPU_PAGE_SIZE = 1 左移 16`）页对齐，而 `cudaMalloc` 返回的地址未必满足更严苛对齐或需要额外记录原始指针以便 `cudaFree`。\n'
        '因此每次调用 `doca_gpu_mem_alloc()`，DOCA 都会新建一条 `doca_gpu_mtable` 挂到 [[doca_gpu.mtable]] 哈希表里（以对齐后的指针作 key）；'
        '等到调用 `doca_gpu_mem_free()` 时，通过查表就能知道该走 `cudaFree(base_addr)`、`free(base_addr)`，还是先调用 GDRCopy 解除 CPU BAR 映射再释放显存。'
    ),
    life='由 `doca_gpu_mem_alloc()` 在堆上分配并插入 [[doca_gpu.mtable]]，由 `doca_gpu_mem_free()` 查表销毁。',
    m={
        'base_addr': '底层分配器（`cudaMalloc` / `malloc` / `cudaHostAlloc`）返回的原始未对齐起始地址，释放内存时必须把该地址传回释放接口。',
        'size_orig': '实际向底层申请的原始字节数（含为了向上对齐而多申请的 `alignment` 补齐余量）。',
        'align_addr_gpu': '向上对齐后给 GPU 核函数与网卡 DMA 使用的设备侧地址（按 [[doca_gpu_mem_type]] 不同，纯 GPU 或 GPU+CPU 共享内存时为对齐后的显存地址）。',
        'align_addr_cpu': '供 CPU 直接读写的映射地址：当类型为 `DOCA_GPU_MEM_TYPE_GPU_CPU` 时通过 GDRCopy 将显存映射到主机虚拟地址空间；为 `DOCA_GPU_MEM_TYPE_CPU_GPU` 时即主机锁页内存地址；纯 GPU 内存时为 `0`。',
        'size': '调用方请求的逻辑有效字节数（不含对齐补齐部分），也是 GDRCopy 映射/解映射以及 UMEM 注册的尺寸。',
        'mtype': '该内存块的位置与可见性类型（[[doca_gpu_mem_type]]：纯 GPU、GPU 驻留 CPU 可见、CPU 驻留 GPU 可见）。',
        'gdr_mh': '指向 GDRCopy 映射句柄（[[gdr_mh_s]] / `gdr_mh_t`）的指针；仅在 `DOCA_GPU_MEM_TYPE_GPU_CPU` 且系统启用 GDRCopy 时有效，释放时用于 `gdr_unmap` / `gdr_unpin_buffer`。',
    },
)

N[1583] = dict(
    expect='doca_gpu',
    zh='DOCA GPU 设备句柄与硬件能力上下文',
    brief='代表一块被 DOCA GPUNetIO 接管的物理 GPU：在 `doca_gpu_create()` 时通过 PCIe Bus ID 定位 CUDA 设备，一次性探测 DMA-BUF、GDRCopy、GPU 显存放 WQ/CQ/UAR、BlueFlame 与异步 Store-Release 等全部硬件能力，并持有显存台账 [[doca_gpu_mtable]]！',
    what=(
        '在 C16 的 [[gdaki_context]] 初始化阶段，NCCL 会把本地 GPU 的 PCIe 总线号传给 `doca_gpu_create()` 得到一个不透明句柄 `struct doca_gpu *`。\n'
        '后续不管是申请存放 WQE/CQE/DBR 的 GPU 显存（`doca_gpu_mem_alloc`）、决定能否通过 Linux `dma-buf` 把显存直接导出给网卡注册 UMEM（受 [[env:NCCL_DMABUF_ENABLE]] 与硬件支持共同影响），还是判断 GPU 架构是否支持 Blackwell（SM 10+）的异步 Store-Release 优化，都要查这张能力清单。'
    ),
    life='由 `doca_gpu_create()` 分配初始化，贯穿 [[gdaki_context]] 整个通信器生命周期，退出时由 `doca_gpu_destroy()` 释放。',
    m={
        'cuda_dev': 'CUDA Driver API 设备编号（`CUdevice`），由 `cudaDeviceGetByPCIBusId()` 根据传入的 PCIe Bus ID 查询获得。',
        'mtable': '指向 C++ 哈希表 `std::unordered_map`（键为 `uintptr_t`、值为 [[doca_gpu_mtable]] 指针）的堆指针，按对齐地址索引本 GPU 上由 DOCA 分配的全部内存块，销毁前若非空说明存在未释放内存。',
        'support_gdrcopy': '布尔能力标志：通过 `doca_gpu_gdrcopy_is_supported()` 探测当前系统是否已加载 `libgdrapi.so` 且驱动可用，决定 `DOCA_GPU_MEM_TYPE_GPU_CPU` 能否做低延迟 BAR 映射。',
        'support_dmabuf': '布尔能力标志：通过 [[CUdevice_attribute_enum]] 的 `CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED` 查询该 GPU 是否支持导出 Linux `dma-buf` 文件描述符（用于无 `nvidia-peermem` 的 GPUDirect RDMA UMEM 注册）。',
        'support_wq_gpumem': '布尔能力标志：指示是否允许把发送/接收工作队列（WQ / WQE 环形缓冲）直接放在 GPU 显存中由网卡跨 PCIe 读取。',
        'support_cq_gpumem': '布尔能力标志：指示是否允许把完成队列（CQ / CQE 环形缓冲）放在 GPU 显存中，让网卡直接把 64B 完成回执写进显存供 GPU 核函数本地轮询。',
        'support_uar_gpumem': '布尔能力标志：指示是否允许把网卡 UAR 门铃寄存器映射到 GPU 地址空间，实现 GPU 核函数直敲网卡门铃（[[env:NCCL_GIN_GDAKI_NIC_HANDLER]]）。',
        'support_async_store_release': '布尔能力标志：通过查询 GPU Compute Capability 主版本号是否大于等于 `10`（Blackwell 架构）判断硬件是否支持完整异步 Store-Release 内存序优化。',
        'support_bf_uar': '布尔能力标志：指示当前平台是否支持将 BlueFlame（写合并）类型 UAR 导出给 GPU 使用。',
    },
)

N[1584] = dict(
    expect='doca_gpu_verbs_service',
    zh='DOCA GPU Verbs CPU Proxy 后台门铃代敲服务',
    brief='当网卡不支持或配置禁用 GPU 直敲 UAR 门铃（`DOCA_GPUNETIO_VERBS_NIC_HANDLER_CPU_PROXY`，即 [[env:NCCL_GIN_GDAKI_NIC_HANDLER]] 选 CPU 代理模式）时，由本结构拉起一条常驻后台 CPU 线程，循环轮询所有受管 [[doca_gpu_verbs_qp]] 并代为敲响网卡门铃！',
    what=(
        '在部分不支持 GPU MMIO 直写网卡 BAR 寄存器（或 PCIe P2P 跨 Root Complex 受限）的平台上，GPU 核函数依然会把 64B WQE 写好并更新共享的 `cpu_proxy` 游标；'
        '随后本服务内部的 `service_thread`（运行 `priv_service_mainloop`）不断对 `qps` 集合里的每个 QP 调用 `doca_gpu_verbs_cpu_proxy_progress(qp)`，由 CPU 把新的门铃值刷给 ConnectX 网卡，从而在不牺牲 GPU 侧异步填表的前提下兼容任意硬件拓扑。'
    ),
    life='由 `doca_gpu_verbs_create_service()` 创建并启动后台线程，通过 `doca_gpu_verbs_service_monitor_qp()` 注册 QP，销毁时 `doca_gpu_verbs_destroy_service()` 置停并 `pthread_join`。',
    m={
        'service_thread': 'POSIX 后台轮询线程句柄（`pthread_t`），执行 `priv_service_mainloop()` 持续推进所有注册 QP 的 CPU Proxy 门铃。',
        'service_lock': '读写锁（`pthread_rwlock_t`）：后台轮询循环持读锁遍历 `qps`，外部注册新 QP 时持写锁插入，最大限度减少热路径争用。',
        'running': '线程运行控制开关：`true` 时主循环持续每轮空转 1000 次后 `sched_yield()`；销毁时置为 `false` 通知线程退出。',
        'qps': '指向 `std::set` 集合（元素类型为 [[doca_gpu_verbs_qp]] 指针）的堆指针，保存当前归本后台线程巡检代敲门铃的全部高阶 QP。',
    },
)

N[1585] = dict(
    expect='pair_ptr_cucontext_hash',
    zh='`(UAR 指针, CUcontext)` 二元组自定义哈希仿函数',
    brief='供静态全局表 `registered_uar_refcount` 使用的自定义哈希器：把网卡门铃页地址 `void *` 与当前 CUDA 上下文 `CUcontext` 组合成唯一键，对同一 UAR 页在多条 QP 间重复 `cudaHostRegister` 做精准引用计数！',
    what=(
        '多条 [[doca_gpu_verbs_qp]] 可能共享同一个网卡 UAR 门铃页，但 `cudaHostRegister(..., cudaHostRegisterIoMemory)` 只能对同一 `(地址, CUDA 上下文)` 注册一次，且必须在最后一条 QP 销毁时才能 `cudaHostUnregister`。\n'
        'C++ 标准库没有为 `(void *, CUcontext)` 二元组（`std::pair`）提供默认 `std::hash`，因此 `doca_gpunetio.cpp` 专门定义了这个轻量仿函数作为 `std::unordered_map` 的哈希模板参数。'
    ),
    life='作为静态全局引用计数表 `registered_uar_refcount` 的模板参数在 `doca_gpu_verbs_export_uar()` / `unexport_uar()` 中自动调用。',
    m={
        'operator': '函数调用运算符 `operator()`（接收 `(void *, CUcontext)` 只读引用 `p`）：分别对指针 `p.first` 与 CUDA 上下文句柄 `p.second` 计算 `std::hash`，再以 `h1 ^ (h2 左移 1)` 混合输出最终哈希值。',
    },
)

# 注：[tid 1586] struct gdr_mh_s 是 [tid 572] (C20 gdrwrap.h) 的完全相同副本（copyOf=572），自动继承解释，此处不重复定义。

N[1587] = dict(
    expect='doca_gpu_gdrcopy_function_table',
    zh='DOCA 内置 GDRCopy 动态符号函数表',
    brief='封装 `dlopen("libgdrapi.so")` 动态加载得到的全部 GDRCopy C API 函数指针：让 DOCA GPUNetIO 在编译期无需硬链接 GDRCopy 库，运行期有库就开启极速显存 BAR 映射、没库就优雅降级！',
    what=(
        '与 C20 `gdrwrap.h` 思路一致，DOCA GPUNetIO 自带了一份独立的 GDRCopy 包装层（`doca_gpunetio_gdrcopy.cpp`）。\n'
        '初始化时按顺序把 `gdr_open`、`gdr_pin_buffer`、`gdr_map` 等 10 个符号通过 `dlsym` 填进本表；当 [[doca_gpu]] 分配 `DOCA_GPU_MEM_TYPE_GPU_CPU` 内存时，就通过 `pin_buffer` + `map` 把 GPU 显存直接映射成 CPU 可读写的普通指针并记录 [[gdr_mh_s]] 句柄。'
    ),
    life='由 `doca_gpu_gdrcopy_init()` 在首次探测时动态分配并填充，整个进程期间作为全局单例 `doca_gpu_gdrcopy_ftable` 复用。',
    m={
        'handle': '`dlopen("libgdrapi.so")` 返回的动态链接库句柄，用于 `dlsym` 查找符号以及清理时 `dlclose`。',
        'open': '指向 `gdr_open()` 的函数指针：打开 `/dev/gdrdrv` 字符设备，返回全局会话句柄 `gdr_t`。',
        'close': '指向 `gdr_close(gdr_t)` 的函数指针：关闭 GDRCopy 会话。',
        'pin_buffer': '指向 `gdr_pin_buffer()` 的函数指针：将 64KB 对齐的 GPU 显存物理页锁住（Pin）并输出映射句柄 `gdr_mh_t`（[[gdr_mh_s]]）。',
        'unpin_buffer': '指向 `gdr_unpin_buffer()` 的函数指针：解除 GPU 显存页锁定，释放驱动内部页表引用。',
        'map': '指向 `gdr_map()` 的函数指针：把已 Pin 的 GPU 显存通过 PCIe BAR 映射到当前进程的 CPU 虚拟地址空间 `*va`。',
        'unmap': '指向 `gdr_unmap()` 的函数指针：撤销 CPU 虚拟地址映射。',
        'copy_from_mapping': '指向 `gdr_copy_from_mapping()` 的函数指针：使用优化指令从 BAR 映射显存读取数据到主机内存。',
        'copy_to_mapping': '指向 `gdr_copy_to_mapping()` 的函数指针：使用写合并优化指令把主机数据写入 BAR 映射显存。',
        'runtime_get_version': '指向 `gdr_runtime_get_version()` 的函数指针：查询用户态 `libgdrapi.so` 的主/次版本号。',
        'driver_get_version': '指向 `gdr_driver_get_version()` 的函数指针：查询内核态 `gdrdrv` 驱动模块的主/次版本号。',
    },
)

N[1588] = dict(
    expect='doca_internal_mlx5_wqe_data_seg',
    zh='DOCA 内部 MLX5 16 字节数据段布局',
    brief='`doca_internal.hpp` 供主机侧计算 WQE 尺寸与填充接收队列（RQ/SRQ）描述符使用的 16 字节 MLX5 数据段（Scatter-Gather Entry），与设备侧 [[doca_gpunetio_ib_mlx5_wqe_data_seg]] 二进制布局完全一致。',
    what=(
        '在 `doca_verbs_qp.cpp` / `doca_verbs_srq.cpp` 中，主机侧需要按 16 字节数据段精确核算单个 WQE 字节数与对齐步长，本结构为内部 C++ 实现提供不依赖设备头文件的标准 16B 数据段定义。'
    ),
    life='纯硬件布局类型，用于内部 `sizeof()` 计算及主机侧构造 WQE 数据段。',
    m={
        'byte_count': '大端 32 位字段（`__be32`）：本分段指向内存块的字节长度。',
        'lkey': '大端 32 位字段（`__be32`）：本分段所在内存区域（MR）的本地访问密钥 `lkey`。',
        'addr': '大端 64 位字段（`__be64`）：本分段内存缓冲区的虚拟起始地址。',
    },
)

N[1589] = dict(
    expect='doca_internal_mlx5_wqe_mprq_next_seg',
    zh='DOCA 内部 MLX5 链表式接收队列 Next 段（16 字节）',
    brief='当共享接收队列 [[doca_verbs_srq]] 或 Multi-Packet RQ 采用链表模式（`DOCA_VERBS_SRQ_TYPE_LINKED_LIST`）时，置于每条接收 WQE 开头的 16 字节硬件链接控制段，用来指明下一条空闲 WQE 的索引！',
    what=(
        '与普通按环形下标顺序消费的连续型 SRQ 不同，链表型 SRQ 允许软件/硬件按任意乱序回收和重挂接收槽位，因此每条接收 WQE 头部都多出这 16 字节控制段存放 `next_wqe_index`（所以 `doca_verbs_srq::create()` 在计算单条 WQE 长度时会额外加上 `DOCA_VERBS_CONTROL_SEG_SIZE_IN_BYTES = 16`）。'
    ),
    life='纯硬件布局类型，内嵌于链表型 [[doca_verbs_srq]] 每条接收 WQE 槽位的起始 16 字节。',
    m={
        'rsvd0': '前 2 字节硬件保留区，必须清零。',
        'next_wqe_index': '大端 16 位字段（`__be16`）：指向链表中下一条接收 WQE 的槽位索引。',
        'signature': '8 位硬件签名校验字节（未启用签名保护时置 `0`）。',
        'rsvd1': '后 11 字节硬件保留填充区，使整段严格对齐 16 字节。',
    },
)

# =====================================================================
# 第二部分：DOCA Verbs 内部核心对象与属性（CQ / Device Attr / QP / SRQ / UAR / UMEM）
#   doca_verbs_cq.hpp / doca_verbs_device_attr.hpp / doca_verbs_qp.cpp
#   doca_verbs_qp.hpp / doca_verbs_srq.hpp / doca_verbs_uar.hpp / doca_verbs_umem.hpp
# =====================================================================

N[1590] = dict(
    expect='doca_verbs_cq_attr',
    zh='DOCA Verbs 完成队列（CQ）创建属性配置包',
    brief='创建 [[doca_verbs_cq]] 时传入的配置蓝图：指定 CQ 深度（必须为 2 的幂）、是否忽略溢出（[[doca_verbs_cq_overrun]]），以及最关键的——允许把 CQ 环形缓冲和门铃记录（DBR）放在外部 GPU 显存 [[doca_verbs_umem]] 与外部 [[doca_verbs_uar]] 上！',
    what=(
        '传统 `ibv_create_cq()` 只能让驱动在主机内存里分配 CQ 缓冲；而在 GDAKI 中，为了使 GPU 核函数能够零 PCIe 往返地本地轮询 [[doca_gpunetio_ib_mlx5_cqe64]]，上层 `doca_gpunetio_high_level.cpp` 会先在显存分配一块区域并注册成 [[doca_verbs_umem]]，再通过本结构的 `external_umem` / `external_umem_dbr` 喂给 [[doca_verbs_cq]]。\n'
        '如果 `external_umem` 与 `external_umem_dbr` 均为空，则退回由 CQ 内部在主机内存自动分配并注册 UMEM；二者必须同时提供或同时为空，不能只传其一。'
    ),
    life='由调用方通过 `doca_verbs_cq_attr_create()` 分配并逐项 setter 填充，传入 `doca_verbs_cq_create()` 后拷贝保存在 [[doca_verbs_cq.m_cq_attr]] 中。',
    m={
        'cq_size': '完成队列容量（可容纳的 64 字节 CQE 条目数），必须是 2 的幂且不超过 [[doca_verbs_device_attr.m_max_cqe]]。',
        'cq_context': '调用方附带的自定义上下文不透明指针（预留供回调或上层关联标识使用）。',
        'external_umem': '可选的外部 [[doca_verbs_umem]] 指针：指向存放 CQE 环形数组的内存（GDAKI 中通常位于 GPU 显存）；为 `nullptr` 时由 CQ 内部在主机侧自建。',
        'external_umem_dbr': '可选的外部门铃记录（DBR）[[doca_verbs_umem]] 指针：存放 8 字节 CQ 门铃记录（`CI` 与 `ARM`）；必须与 `external_umem` 同时非空或同时为空。',
        'external_umem_offset': 'CQE 环形数组在 `external_umem` 中的起始字节偏移量。',
        'external_umem_dbr_offset': 'CQ 门铃记录在 `external_umem_dbr` 中的 64 位字节偏移量，直接写入 DevX `create_cq` 的 `dbr_addr` 字段。',
        'external_uar': '可选的外部 [[doca_verbs_uar]] 指针：供 CQ 绑定指定网卡 UAR 页；为空时内部按 Non-Cache 优先、BlueFlame 兜底自动申请一个 UAR。',
        'cq_overrun': '溢出处理策略（[[doca_verbs_cq_overrun]]）：选择硬件检测到 CQ 溢出时报错，还是忽略溢出直接覆盖（GDAKI 轮询模式常用 `IGNORE` 避免假性致命错误）。',
    },
)

N[1591] = dict(
    expect='doca_verbs_cq',
    zh='DOCA Verbs 完成队列（CQ）内部实现对象',
    brief='通过 MLX5 DevX 原语直接在网卡固件中创建的完成队列对象：托管底层 [[mlx5dv_devx_obj]]、CQE 环形缓冲（可位于 GPU 显存或主机内存）、DBR 门铃记录指针（`CI`/`ARM`）与硬件队列号 `m_cqn`！',
    what=(
        '当高阶 API 创建一条 [[doca_gpu_verbs_qp]] 时，背后会先创建一条或两条 `doca_verbs_cq`（发送 CQ 与可选接收 CQ）。\n'
        '与标准 libibverbs CQ 不同，本类直接调用 `MLX5_CMD_OP_CREATE_CQ` 下发硬件命令，因此能把 GPU 显存注册来的 `umem_id` 塞进固件上下文，随后再把 `m_cq_buf`、`m_ci_dbr` 等裸指针导出给 GPU 侧 [[doca_gpu_dev_verbs_qp]] 直接轮询。'
    ),
    life='由 `doca_verbs_cq_create()` `new` 构造（构造内立即执行 `create()` 建齐硬件资源，失败自动 `destroy()` 回滚），由 `doca_verbs_cq_destroy()` 析构销毁。',
    sections={
        'doca_verbs_cq': '① 构造、析构与 DevX 对象创建/销毁生命周期',
        'get_cqn': '② 硬件号、环形缓冲与门铃地址访问器（Getters）',
        'm_cq_obj': '③ 私有 DevX 句柄、缓冲指针与配置状态',
        'operator': '④ 拷贝控制（禁用赋值防重复释放）',
    },
    m={
        # ① 生命周期
        'doca_verbs_cq': '构造函数（按传入 [[ibv_context]] 与 [[doca_verbs_cq_attr]] 调用 `create()` 创建 DevX CQ，异常时自动 `destroy()` 清理；同时显式 `= delete` 禁用拷贝构造，防止双重销毁固件句柄）。',
        '~doca_verbs_cq': '析构函数：调用 `destroy()` 按逆序释放设备属性、DevX CQ 对象、内部自建 UMEM/UAR 及主机缓冲。',
        'destroy': '幂等清理函数（`noexcept`）：依次释放 `m_verbs_device_attr`、销毁 `m_cq_obj`、注销自建 `m_umem_obj`、释放 `m_umem_buf` 与自建 `m_uar_obj`。',
        'create': '核心初始化流程：校验 2 的幂深度与设备上限、准备内部或外部 CQE/DBR UMEM 与 UAR、计算 `m_ci_dbr`/`m_arm_dbr` 指针，并调用 `create_cq_obj()` 下发固件建队命令。',
        'create_cq_obj': '组装 `MLX5_CMD_OP_CREATE_CQ` 固件输入块（填入 `uar_id`、`log_nb_cqes`、`db_umem_id/offset`、`wq_umem_id` 与 `cq_overrun`），调用 `mlx5dv_devx_obj_create` 创建硬件 CQ 并读回 `m_cqn`。',
        # ② Getters
        'get_cqn': '返回固件分配的 24 位硬件完成队列编号 `m_cqn`，供 [[doca_verbs_qp.create_qp_obj]] 绑定 `cqn_snd` / `cqn_rcv`。',
        'get_cq_buf': '返回 CQE 环形数组首地址 `m_cq_buf`，供 [[doca_gpu_dev_verbs_qp]] 轮询 64B [[doca_gpunetio_ib_mlx5_cqe64]]。',
        'get_cq_num_entries': '返回完成队列实际条目数 `m_num_cqes`（2 的幂）。',
        'get_cq_uar_db_reg': '返回 CQ 绑定的 UAR 门铃寄存器映射地址 `m_uar_db_reg`。',
        'get_cq_ci_dbr': '返回指向 CQ 消费者索引门铃记录（`MLX5_CQ_SET_CI`）的 `uint32_t *` 指针，软件消费完 CQE 后写大端新索引到此。',
        'get_cq_arm_dbr': '返回指向 CQ 中断布防门铃记录（`MLX5_CQ_ARM_DB`）的 `uint32_t *` 指针。',
        # ③ 私有成员
        'm_cq_obj': '底层 MLX5 DevX CQ 固件对象句柄（[[mlx5dv_devx_obj]]），销毁时经 `mlx5dv_devx_obj_destroy` 回收。',
        'm_umem_obj': '当未提供外部 UMEM 时，本对象内部注册的 [[mlx5dv_devx_umem]] 句柄；使用外部 UMEM 时保持为空（不负责释放）。',
        'm_uar_obj': '当未提供外部 UAR 时，本对象内部向驱动申请的 [[mlx5dv_devx_uar]] 句柄；使用外部 UAR 时保持为空。',
        'm_ibv_ctx': '所属网卡设备的 [[ibv_context]] 上下文指针。',
        'm_umem_buf': '内部自建模式时由 `memalign()` 分配的主机页对齐内存首地址（包含 CQE 环与尾部门铃记录）；外部 UMEM 模式时为 `nullptr`。',
        'm_cq_buf': 'CQE 环形数组有效首地址（指向 `m_umem_buf` 或外部 GPU UMEM 缓冲），每项为 64 字节 [[doca_gpunetio_ib_mlx5_cqe64]]。',
        'm_db_buffer': '指向 8 字节 CQ 门铃记录区（`[0]=CI`, `[1]=ARM`）的指针。',
        'm_uar_db_reg': '指向 UAR 门铃寄存器地址（`uint64_t *`）的指针。',
        'm_num_cqes': '完成队列总槽位数（已校验为 2 的幂）。',
        'm_cqn': '网卡固件分配的硬件 CQ 编号（CQN），供 QP 上下文关联完成回执去向。',
        'm_ci_dbr': '指向 `m_db_buffer[MLX5_CQ_SET_CI]` 的指针（更新已消费的 CQE 索引）。',
        'm_arm_dbr': '指向 `m_db_buffer[MLX5_CQ_ARM_DB]` 的指针（用于请求完成事件通知）。',
        'm_cq_attr': '构造时保存的 [[doca_verbs_cq_attr]] 属性副本。',
        'm_verbs_device_attr': '创建时查询到的网卡能力快照（[[doca_verbs_device_attr]]），用于校验 `m_num_cqes` 不超过硬件 `m_max_cqe`。',
        # ④ 拷贝控制
        'operator': '显式 `= delete` 禁用的拷贝赋值运算符，确保每个 DevX CQ 对象拥有唯一所有权。',
    },
)

N[1596] = dict(
    expect='doca_verbs_device_attr',
    zh='DOCA Verbs 网卡硬件能力快照',
    brief='汇总一张 ConnectX 网卡的全部规模上限与特性开关：通过 `ibv_query_device()` + 两次 DevX `MLX5_CMD_OP_QUERY_HCA_CAP`（通用设备能力与 RoCE 能力）一次性查齐，为 [[doca_verbs_cq]] / [[doca_verbs_qp]] / [[doca_verbs_srq]] 创建和改态提供参数合法性校验依据！',
    what=(
        '标准 [[ibv_device_attr]] 只能查到通用的 QP/CQ/SRQ 数量上限，查不到 ConnectX 固件特有的单条 SQ/RQ WQE 最大字节数、RoCE 源 UDP 端口范围、GID 表大小以及 RTS-to-RTS 动态改 DSCP 等能力。\n'
        '因此 `doca_verbs_device_attr::query_caps()` 把标准 Verbs 查询和两条 MLX5 固件通用命令合并到这一个类里，供所有 Verbs 内部类在建队前做边界检查，避免把非法参数直接丢给固件导致难以排查的 `syndrome` 报错。'
    ),
    life='由 `doca_verbs_query_device()` 动态创建（也在 CQ/QP/SRQ 构造时按需内部创建），使用完后经 `doca_verbs_device_attr_free()` 释放。',
    sections={
        'doca_verbs_device_attr': '① 构造、析构与能力查询方法',
        'm_max_qp': '② 标准 Verbs 规模上限（来自 ibv_query_device）',
        'm_max_sq_desc_size': '③ ConnectX 固件精细能力与 RoCE/端口参数（来自 QUERY_HCA_CAP）',
        'operator': '④ 拷贝控制',
    },
    m={
        # ① 方法
        'doca_verbs_device_attr': '构造函数：立即调用 `query_caps(ibv_ctx)` 从驱动与网卡固件采集全部硬件上限，失败时抛出 `doca_error_t`。',
        '~doca_verbs_device_attr': '默认析构函数（全为值类型成员，无需额外清理）。',
        'query_caps': '执行 3 步探测：① `ibv_query_device` 填充基础配额；② DevX `QUERY_HCA_CAP(GENERAL_DEVICE)` 读取 WQE 尺寸/端口类型/RC 支持；③ DevX `QUERY_HCA_CAP(ROCE)` 读取 RoCE GID 表大小与 UDP 源端口范围。',
        # ② 标准配额
        'm_max_qp': '网卡支持的最大 QP 并发总数（来自 [[ibv_device_attr.max_qp]]）。',
        'm_max_qp_wr': '单条 QP 队列支持的最大未完成工作请求（WR）数量（来自 `max_qp_wr`），用于校验 RQ 深度。',
        'm_max_sge': '单条非 RDMA-Read 工作请求允许携带的最大散射/聚集段（SGE）个数。',
        'm_max_cq': '网卡支持的最大 CQ 总数。',
        'm_max_cqe': '单个 CQ 允许的最大完成条目（CQE）容量，[[doca_verbs_cq.create]] 会据此校验 `cq_size`。',
        'm_max_mr': '网卡支持的最大内存区域（MR）注册总数。',
        'm_max_pd': '网卡支持的最大保护域（PD）总数。',
        'm_max_ah': '网卡支持的最大地址句柄（AH）总数。',
        'm_max_srq': '网卡支持的最大共享接收队列（SRQ）总数。',
        'm_max_srq_wr': '单个 SRQ 支持的最大接收 WR 深度，[[doca_verbs_srq.create]] 据此校验 `srq_wr`。',
        'm_max_srq_sge': '单条 SRQ 接收 WR 允许的最大 SGE 个数。',
        'm_max_pkeys': '端口分区键表（P_Key Table）最大表项数，[[doca_verbs_qp]] 校验 `pkey_index` 时使用。',
        # ③ ConnectX 固件精细能力
        'm_max_sq_desc_size': '单条发送 WQE（SQ 描述符）允许的最大字节数（来自固件 `cmd_hca_cap.max_wqe_sz_sq`），限制最大 SGE 数与内联数据大小。',
        'm_max_rq_desc_size': '单条接收 WQE（RQ 描述符）允许的最大字节数（来自固件 `cmd_hca_cap.max_wqe_sz_rq`）。',
        'm_max_send_wqebb': '单条发送队列允许的最大 WQEBB（64 字节基本构建块）总数（`1 左移 log_max_qp_sz`）。',
        'm_min_udp_sport': 'RoCEv2 封装允许随机选取的最小 UDP 源端口号（来自 `roce_caps.r_roce_min_src_udp_port`），用于 ECMP 流哈希打散。',
        'm_max_udp_sport': 'RoCEv2 封装允许随机选取的最大 UDP 源端口号（来自 `roce_caps.r_roce_max_src_udp_port`）。',
        'm_gid_table_size': 'GID 地址表长度（IB 模式从 `cmd_hca_cap.gid_table_size` 翻译为 8~128；以太网 RoCE 模式取 `roce_caps.roce_address_table_size`），用于校验 [[env:NCCL_IB_GID_INDEX]] / `sgid_index` 合法性。',
        'm_is_qp_rc_supported': '标志位：硬件是否支持可靠连接（RC）类型 QP（来自 `cmd_hca_cap.rc`）。',
        'm_port_type': '物理端口链路协议类型（`MLX5_CAP_PORT_TYPE_IB` 为 InfiniBand，`MLX5_CAP_PORT_TYPE_ETH` 为以太网 RoCE），决定建连时是否需要解析对端 MAC 与填充 RoCE UDP 源端口。',
        'm_is_rts2rts_qp_dscp_supported': '标志位：硬件是否允许 QP 在 `RTS` 运行态下通过 `RTS2RTS` 动态修改 RoCE 报文 DSCP 服务质量字段。',
        'm_phys_port_cnt': '网卡物理端口数量（用于校验 `port_num` 处于 `1 .. m_phys_port_cnt` 之间）。',
        # ④ 拷贝控制
        'operator': '显式 `= delete` 禁用的拷贝赋值运算符。',
    },
)

N[1626] = dict(
    expect='匿名枚举@doca_verbs_qp.cpp:63',
    zh='MLX5 固件 QP 状态迁移可选参数位掩码（`opt_param_mask`）',
    brief='`doca_verbs_qp.cpp` 下发 DevX `RST2INIT` / `INIT2RTR` / `RTR2RTS` / `RTS2RTS` 固件命令时，填入 `opt_param_mask` 字段的硬件位掩码，告诉 ConnectX 固件“本次改态附带了哪些可选参数需要生效”！',
    what=(
        'MLX5 固件修改 QP 上下文（QPC）时，为了避免未填写的零值覆盖已有配置，要求软件在 `opt_param_mask` 中显式勾选本次要修改的可选字段位（例如是否更新远端读/写权限、P_Key、最小 RNR 退避计时器或 RoCE DSCP）。'
    ),
    life='仅在 `doca_verbs_qp.cpp` 内部各状态转换函数中按位或组合后写入固件命令块。',
    m={
        'PRIV_DOCA_MLX5_QP_OPT_PARAM_RRE': '第 1 位（`1 左移 1`）：指示固件应用 `rre`（Remote Read Enable，允许对端 RDMA Read）开关设置。',
        'PRIV_DOCA_MLX5_QP_OPT_PARAM_RWE': '第 3 位（`1 左移 3`）：指示固件应用 `rwe`（Remote Write Enable，允许对端 RDMA Write）开关设置。',
        'PRIV_DOCA_MLX5_QP_OPT_PARAM_PKEY_INDEX': '第 4 位（`1 左移 4`）：指示固件更新 `primary_address_path.pkey_index` 分区键索引。',
        'PRIV_DOCA_MLX5_QP_OPT_PARAM_MIN_RNR_NAK': '第 6 位（`1 左移 6`）：指示固件更新 `min_rnr_nak`（接收端就绪不足时的最小重试等待计时器）。',
        'PRIV_DOCA_MLX5_QP_OPT_PARAM_PORT_NUM': '第 16 位（`1 左移 16`）：指示固件更新主路径物理端口号 `vhca_port_num`。',
        'PRIV_DOCA_MLX5_QP_OPT_DSCP': '第 17 位（`1 左移 17`）：指示固件在以太网 RoCE 模式下更新主路径 `dscp`（IPv4/IPv6 流量优先级标记）。',
        'PRIV_DOCA_MLX5_QP_OPT_SGID_INDEX': '第 23 位（`1 左移 23`）：指示固件更新 `primary_address_path.src_addr_index`（源 GID 索引）。',
    },
)

N[1627] = dict(
    expect='doca_verbs_qp_state_mod',
    zh='DOCA Verbs QP 状态迁移路径分类枚举',
    brief='标识 `doca_verbs_qp_modify()` 内部支持的 5 种标准 RC QP 正向/原地状态转换路径，供属性掩码合法性查表函数快速判定“当前转换允许且必须提供哪些字段”！',
    what=(
        'InfiniBand / RoCE 规范对 QP 从建好到收发的每一步状态跃迁（`RST -> INIT -> RTR -> RTS`）都有严格的必填参数与可选参数集合；本枚举将 5 条转换路径编号，配合 `doca_verbs_qp.cpp` 里的校验函数避免漏填关键建连信息（如 `INIT2RTR` 必须带对端 QPN 与 AH 路由）。'
    ),
    life='`doca_verbs_qp.cpp` 内部状态机校验辅助枚举。',
    m={
        'DOCA_VERBS_QP_RST2INIT': '复位态到初始化态（`RESET -> INIT`）：绑定物理端口号、P_Key 索引和远端访问权限。',
        'DOCA_VERBS_QP_INIT2INIT': '初始化态原地更新（`INIT -> INIT`）：在尚未建立对端路由前调整端口、P_Key 或权限。',
        'DOCA_VERBS_QP_INIT2RTR': '初始化态到就绪接收态（`INIT -> RTR`）：绑定对端 QPN、路由地址句柄（[[doca_verbs_ah_attr]]）、路径 MTU、接收起始包序号 `rq_psn` 及最小 RNR 计时器。',
        'DOCA_VERBS_QP_RTR2RTS': '就绪接收态到就绪发送态（`RTR -> RTS`）：配置发送起始包序号 `sq_psn`、ACK 超时、重传次数与 RNR 重传次数，完成后即可收发数据！',
        'DOCA_VERBS_QP_RTS2RTS': '就绪发送态原地微调（`RTS -> RTS`）：运行中动态调整 DSCP、权限或计时器等少量允许热更新的参数。',
    },
)

N[1628] = dict(
    expect='doca_verbs_ah_attr',
    zh='DOCA Verbs 地址句柄属性（对端路由表项）',
    brief='描述到达远端通信节点所需的全部 L2/L3 寻址与 QoS 参数（对端 16B GID、地址类型、IB DLID、服务级别 SL、源 GID 索引、跳数限制与流量类别），在 `INIT -> RTR` 阶段被翻译进 MLX5 QPC 的 `primary_address_path`！',
    what=(
        '相当于标准 Verbs [[ibv_ah_attr]] 在 DOCA 内部的对象化版本。\n'
        '在以太网 RoCEv2 模式下（`DOCA_VERBS_ADDR_TYPE_IPv4` / `IPv6`），`doca_verbs_qp::init2rtr()` 还会拿本结构里的 `gid`、`sgid_index`、`hop_limit` 临时创建一个标准 `ibv_ah`，再通过 [[mlx5dv_obj]] + [[mlx5dv_ah]] 把内核 ARP/路由表解析出的对端 6 字节以太网 MAC 地址（[[doca_gpunetio_ib_mlx5_wqe_av.rmac]]）提取出来填进 DevX QPC！'
    ),
    life='由 `doca_verbs_ah_attr_create()` 分配，挂在 [[doca_verbs_qp_attr.ah_attr]] 上用于改态或查询，用完由 `doca_verbs_ah_attr_destroy()` 释放。',
    m={
        'gid': '16 字节远端全局标识符（[[doca_verbs_gid]]）：RoCEv2 模式下编码对端 IPv4/IPv6 地址，IB 跨子网模式下表示对端 GID。',
        'addr_type': '网络地址协议族（[[doca_verbs_addr_type]]，默认 `DOCA_VERBS_ADDR_TYPE_IPv4`）：区分 RoCE IPv4/IPv6、IB 无 GRH 还是 IB 带 GRH，决定是否需要解析远端 MAC 与写 GRH 字段。',
        'dlid': '远端本地标识符（Destination LID，IB 专用 16 位地址，存于 `uint32_t`），写入固件 `primary_address_path.rlid`。',
        'sl': '服务级别（Service Level，0~15），决定报文在 IB 交换机虚拟通道（VL）或以太网优先级队列中的调度等级。',
        'sgid_index': '本端源 GID 表索引（对应 [[env:NCCL_IB_GID_INDEX]]），必须小于 [[doca_verbs_device_attr.m_gid_table_size]]，写入固件 `src_addr_index`。',
        'static_rate': '静态链路限速等级编码（`0` 表示不限速按满带宽发送），写入固件 `stat_rate`。',
        'hop_limit': '三层路由跳数上限（相当于 IP TTL / IPv6 Hop Limit），跨路由器通信时防止报文环路。',
        'traffic_class': '8 位流量类别（IPv4 TOS / IPv6 Traffic Class）：高 6 位右移 2 位即为 RoCEv2 DSCP 优先级，低 2 位用于 ECN 拥塞通知。',
        'is_global': '是否启用全局路由头（GRH）标志（创建时默认置 `1`，RoCEv2 必须为 `1`）。',
    },
)

N[1629] = dict(
    expect='doca_verbs_qp_init_attr',
    zh='DOCA Verbs 队列对（QP）初始化属性蓝图',
    brief='构造一条 [[doca_verbs_qp]] 时所需的全部静态资源规格：绑定保护域 `pd`、收发完成队列 `send_cq`/`receive_cq`、可选共享接收队列 `srq`、外部显存 UMEM/DBR/UAR，以及 SQ/RQ 深度、SGE 上限与内联字节数！',
    what=(
        '对应标准 Verbs 的 `ibv_qp_init_attr`，但扩展了对 GPU 显存零拷贝直驱的支持（`external_umem`、`external_umem_dbr`、`external_uar` 与 `core_direct_master`）。\n'
        '在 GDAKI 建连时，[[env:NCCL_GIN_GDAKI_QP_DEPTH]] 最终换算并填进这里的 `sq_wr`，同时把 GPU 显存里的 SQ/DBR 内存块以 `external_umem` 传入，让 [[doca_verbs_qp]] 把发送环形缓冲直接落户在 GPU 显存上。'
    ),
    life='由 `doca_verbs_qp_init_attr_create()` 创建，经 setter 填充后传给 `doca_verbs_qp_create()`，拷贝保存在 [[doca_verbs_qp.m_init_attr]] 中；亦用于 `doca_verbs_qp_query()` 回填查询结果。',
    sections={
        'pd': '① 绑定的 Verbs 保护域、CQ 与 SRQ 对象',
        'external_umem': '② 外部显存/内存 UMEM 与 UAR 门铃资源（GDAKI 核心扩展）',
        'sq_sig_all': '③ 队列容量、SGE 与内联数据规格',
        'user_index': '④ 队列类型、硬件号与 Core-Direct 扩展',
    },
    m={
        # ① 绑定对象
        'pd': '所属保护域指针（[[ibv_pd]]）：建队时经 [[mlx5dv_obj]] 提取底层硬件保护域号 `pdn` 写入 QPC，决定该 QP 可访问哪些 MR 内存。',
        'send_cq': '发送完成队列指针（[[doca_verbs_cq]]）：当发送队列非空（`sq_wr > 0`）时必填，其 `cqn` 写入固件 `cqn_snd`。',
        'receive_cq': '接收完成队列指针（[[doca_verbs_cq]]）：当使用普通 RQ 或 SRQ 时必填，其 `cqn` 写入固件 `cqn_rcv`。',
        'srq': '可选的共享接收队列指针（[[doca_verbs_srq]]）：非空时 QP 不单独建 RQ，而是把 `srqn` 填进 QPC 的 `srqn_rmpn_xrqn` 并以共享模式收包。',
        # ② 外部资源
        'external_umem': '可选的外部工作队列缓冲 [[doca_verbs_umem]]（存放 RQ + SQ 的 WQE 环形数组，GDAKI 中位于 GPU 显存）；必须与 `external_umem_dbr` 成对提供或同时为空。',
        'external_umem_dbr': '可选的外部门铃记录 [[doca_verbs_umem]]（存放 8 字节 RQ/SQ 门铃记录）。',
        'external_uar': '可选的外部 [[doca_verbs_uar]]（提供 GPU 可直敲的 BlueFlame / Non-Cache 网卡门铃页）；为空时内部自动申请。',
        'external_umem_offset': '工作队列环形数组在 `external_umem` 中的起始字节偏移量。',
        'external_umem_dbr_offset': '门铃记录在 `external_umem_dbr` 中的起始字节偏移量，写入固件 `qpc.dbr_addr`。',
        # ③ 队列规格
        'sq_sig_all': '是否默认让每条发送 WQE 都产生 CQE 完成通知（`1`=全部产生，`0`=按 WQE 控制段 `CE` 标志按需选择，GDAKI 通常设为 `0` 仅按需抽样发信号以减负）。',
        'sq_wr': '期望的发送队列工作请求（WR）深度（受 [[env:NCCL_GIN_GDAKI_QP_DEPTH]] 影响），内部按单条 WQE 尺寸换算并向上取整为 2 的幂个 WQEBB。',
        'rq_wr': '期望的接收队列工作请求深度（为 `0` 且无 `srq` 时创建 `ZERO_SIZE_RQ` 仅单边发包的极简 QP，这正是 GDAKI 单边 Write/Atomic 的常见配置）。',
        'send_max_sges': '单条发送 WR 最多携带的数据段（[[doca_gpunetio_ib_mlx5_wqe_data_seg]]）数量，决定单条发送 WQE 占用多少字节。',
        'receive_max_sges': '单条接收 WR 最多携带的数据段数量，内部向上取整为 2 的幂以计算接收 WQE 步长。',
        'max_inline_data': '单条发送 WQE 允许内联携带的最大字节数（加上 [[doca_gpunetio_ib_mlx5_wqe_inl_data_seg]] 头后参与计算最大发送 WQE 尺寸）。',
        # ④ 其他
        'user_index': '24 位用户自定义索引，写入固件 `qpc.user_index` 并会在收包 CQE 中原样回传，便于快速定位所属 QP。',
        'qp_type': 'QP 传输类型（当前 DOCA Verbs 仅支持 `DOCA_VERBS_QP_TYPE_RC` 可靠连接）。',
        'qp_context': '调用方自定义不透明上下文指针。',
        'send_cqn': '发送 CQ 编号缓存字段（查询/扩展预留，建队实际从 `send_cq->get_cqn()` 读取）。',
        'receive_cqn': '接收 CQ 编号缓存字段（查询/扩展预留，建队实际从 `receive_cq->get_cqn()` 读取）。',
        'core_direct_master': '是否启用 ConnectX Core-Direct 主控队列标志（`1` 写入固件 `qpc.cd_master`，用于网卡硬件卸载的跨 QP 触发/等待编排）。',
    },
)

N[1630] = dict(
    expect='doca_verbs_qp_attr',
    zh='DOCA Verbs 队列对（QP）动态运行属性包',
    brief='用于驱动 [[doca_verbs_qp]] 状态机迁移（`RST -> INIT -> RTR -> RTS` / `ERR`）以及 `doca_verbs_qp_query()` 回读硬件状态的动态参数包：承载目标状态、当前状态、对端 QPN、MTU、PSN、远端读写/原子权限、路由 [[doca_verbs_ah_attr]] 与超时重传配置！',
    what=(
        '对应标准 Verbs 的 `ibv_qp_attr`。在建立 GDAKI 跨机连接时，双方先交换各自的 QPN 与 GID/LID，再通过本结构依次调用 `doca_verbs_qp_modify()` 走完 `RST2INIT`、`INIT2RTR`、`RTR2RTS` 三步握手。\n'
        '运行期当 [[env:NCCL_GIN_ERROR_QUERY_SEC]] 定时巡检或 GPU 发现异常时，`doca_gpu_verbs_query_last_error()` 也会调 `doca_verbs_qp_query()` 把硬件状态读回本结构的 `current_state`，判断是否跌入 `DOCA_VERBS_QP_STATE_ERR` 并填报 [[doca_gpu_verbs_qp_error_info]]。'
    ),
    life='由 `doca_verbs_qp_attr_create()` 分配，配合 `attr_mask` 传入 `doca_verbs_qp_modify()` 或作为输出传入 `doca_verbs_qp_query()`。',
    sections={
        'next_state': '① QP 状态机目标态与当前态',
        'path_mtu': '② 对端连接标识、MTU 与包序号（PSN）',
        'allow_remote_write': '③ 远端单边访问权限（Write / Read / Atomic）',
        'ah_attr': '④ 路由句柄、端口与分区键',
        'ack_timeout': '⑤ 可靠传输超时、重传与 Core-Direct 参数',
    },
    m={
        # ① 状态
        'next_state': '期望切换到的目标 QP 状态（[[doca_verbs_qp_state]]，默认 `DOCA_VERBS_QP_STATE_RST`），由 `doca_verbs_qp_modify()` 据此路由到 `rst2init` / `init2rtr` / `rtr2rts` / `qp2err` / `qp2rst`。',
        'current_state': '硬件当前的实际 QP 状态（[[doca_verbs_qp_state]]）：`query_qp()` 从固件读出并写入此字段；若等于 `DOCA_VERBS_QP_STATE_ERR` 说明链路或内存访问发生硬件错误。',
        # ② 标识与 PSN
        'path_mtu': '本连接协商的路径最大传输单元（[[doca_verbs_mtu_size]]，如 1024B/2048B/4096B），在 `INIT2RTR` 时写入固件 QPC。',
        'rq_psn': '24 位接收队列期望起始包序号（Receive Queue Packet Sequence Number，写入 `qpc.next_rcv_psn`），须与对端的 `sq_psn` 一致。',
        'sq_psn': '24 位发送队列起始包序号（Send Queue Packet Sequence Number，写入 `qpc.next_send_psn`），须与对端的 `rq_psn` 一致。',
        'dest_qp_num': '24 位远端对等 QP 编号（Destination QPN，写入 `qpc.remote_qpn`），确立点对点 RC 连接的唯一对端。',
        # ③ 远端权限
        'allow_remote_write': '是否允许对端向本端发起单边 RDMA Write（`1`=开启，设置固件 `qpc.rwe`），GDAKI 显存直写必须开启。',
        'allow_remote_read': '是否允许对端向本端发起单边 RDMA Read（`1`=开启，设置固件 `qpc.rre`）。',
        'allow_remote_atomic': '允许对端发起远程原子操作（FAA/CAS）的粒度模式（[[doca_verbs_qp_atomic_type]]，大于 `NONE` 时开启 `qpc.rae` 并写入 `atomic_mode`），GDAKI 跨机信号计数依赖此权限。',
        # ④ 路由与端口
        'ah_attr': '指向 [[doca_verbs_ah_attr]] 的指针：提供到达对端的 GID/DLID/SL/SGID 索引等主路径路由参数（`INIT2RTR` 必填）。',
        'pkey_index': '本端端口分区键表索引（Partition Key Index，默认通常为 `0`），在 `RST2INIT` 时写入主路径。',
        'port_num': '本端网卡物理端口号（从 `1` 开始，不超过 [[doca_verbs_device_attr.m_phys_port_cnt]]），写入固件 `vhca_port_num`。',
        # ⑤ 超时重传
        'ack_timeout': '本地 ACK 超时时间指数编码（`4.096 微秒 * 2 的 ack_timeout 次方`），超过该时间未收到对端确认则触发重传。',
        'retry_cnt': '3 位普通传输错误最大重传次数（0~7，7 表示无限重试或最大次数），超过后 QP 转入 `ERR` 态并生成错误 CQE（[[mlx5_err_cqe_ex]]）。',
        'rnr_retry': '3 位 RNR（Receiver Not Ready）重传次数（0~7，通常设 `7` 表示收到 RNR NAK 时无限重试直到接收方就绪）。',
        'min_rnr_timer': '5 位最小 RNR NAK 退避计时器编码（写入 `qpc.min_rnr_nak`），告诉发送方收到 RNR 后至少等多久再重发。',
        'core_direct_master': 'Core-Direct 主控属性预留字段（实际建队主要读取 [[doca_verbs_qp_init_attr.core_direct_master]]）。',
    },
)

N[1631] = dict(
    expect='doca_verbs_qp',
    zh='DOCA Verbs 队列对（QP）内部核心实现对象',
    brief='整个 DOCA GPUNetIO 主机侧最核心的硬件队列对象：直接通过 MLX5 DevX 固件命令完成 QP 创建、完整 IB/RoCE 状态机迁移（`RST -> INIT -> RTR -> RTS -> ERR/RST`）、状态查询与参数校验，并把 SQ/RQ 显存地址、DBR 和 UAR 门铃导出给上层 [[doca_gpu_verbs_qp]] 与 GPU 核函数 [[doca_gpu_dev_verbs_qp]]！',
    what=(
        '可以把它看成“专为 GPU 直驱改造过的 `ibv_qp` 完整实现”：\n'
        '1. **内存与门铃解耦**：支持接管外部 GPU 显存注册的 `external_umem`（放 WQE 环）、`external_umem_dbr`（放门铃记录）与 `external_uar`（放网卡 MMIO 门铃页），并在无外部资源时回落到主机侧内部自建；\n'
        '2. **DevX 固件直通**：所有 `CREATE_QP`、`RST2INIT`、`INIT2RTR`、`RTR2RTS`、`2ERR`、`2RST`、`QUERY_QP` 全部自己按 PRM 位域组包经 `mlx5dv_devx_obj_modify/query` 下发给 ConnectX 固件；\n'
        '3. **全套 Getter 导出**：建完后把 `m_qp_num`、`m_sq_buf`、`m_sq_size_wqebb`、`m_db_buffer`、`m_uar_db_reg` 一股脑交给高阶 [[doca_gpu_verbs_qp]]，最终打包进 GPU 设备端的 [[doca_gpu_dev_verbs_qp]]，让 GPU 线程自己发包！'
    ),
    life='由 `doca_verbs_qp_create()` 构造（内部立即调用 `create()`），运行期经 `doca_verbs_qp_modify()` 推进状态机，结束时由 `doca_verbs_qp_destroy()` 析构回收所有自建硬件对象。',
    sections={
        'doca_verbs_qp': '① 构造、析构与创建/销毁生命周期',
        'get_qpn': '② 队列号、缓冲、尺寸与门铃访问器（Getters）',
        'create_qp_obj': '③ DevX 固件命令与 QP 完整状态机方法',
        'is_qp_attr_state_valid': '④ 参数合法性校验辅助方法',
        'm_qp_obj': '⑤ 私有 DevX 句柄、上下文与基础类型状态',
        'm_rcv_wqe_size': '⑥ 私有队列几何尺寸、门铃指针与关联对象',
        'operator': '⑦ 拷贝控制',
    },
    m={
        # ① 生命周期
        'doca_verbs_qp': '构造函数（校验并拷贝 [[doca_verbs_qp_init_attr]]，立即调用 `create()` 分配资源并建好 DevX QP，失败时自动 `destroy()` 回滚；同时显式 `= delete` 禁用拷贝构造，防止硬件资源被重复释放）。',
        '~doca_verbs_qp': '析构函数：调用 `destroy()` 按逆序销毁 DevX QP 对象、释放内部自建 UMEM/UAR 与设备能力对象。',
        'create': '核心建队流程：查询设备能力 → 计算 RQ/SQ 单条 WQE 尺寸、对齐 2 的幂深度与总字节数 → 绑定外部（GPU 显存）或分配内部 UMEM/DBR/UAR → 调 `create_qp_obj()` 创建固件 QP。',
        'destroy': '幂等资源回收（`noexcept`）：销毁 `m_qp_obj`、注销自建 `m_umem_obj`、释放 `m_umem_buf` 与自建 `m_uar_obj`、释放 `m_verbs_device_attr`。',
        # ② Getters
        'get_qpn': '返回固件分配的 24 位硬件队列号 `m_qp_num`（需通过 Bootstrap/带外通道交换给远端作为对端的 `dest_qp_num`）。',
        'get_sq_buf': '返回发送队列（SQ）环形缓冲首地址 `m_sq_buf`（WQEBB 数组，供 GPU 填 64B WQE）。',
        'get_rq_buf': '返回接收队列（RQ）环形缓冲首地址 `m_rq_buf`（无 RQ 时为 `nullptr`）。',
        'get_sq_size_wqebb': '返回发送队列按 64 字节 WQEBB 计算的总槽位数 `m_sq_size_wqebb`（2 的幂，用于环形取模）。',
        'get_rq_size': '返回接收队列总 WQE 槽位数 `m_rq_size`（2 的幂，无 RQ 时为 `0`）。',
        'get_rcv_wqe_size': '返回单条接收 WQE 占用的字节数 `m_rcv_wqe_size`（2 的幂）。',
        'get_dbr_addr': '返回 8 字节门铃记录区 `m_db_buffer` 地址（`[0]`=RQ 门铃记录，`[1]`=SQ 门铃记录）。',
        'get_uar_addr': '返回 UAR 门铃寄存器映射地址 `m_uar_db_reg`（GPU 核函数或 CPU Proxy 往这里写 64 位值即可敲响网卡门铃）。',
        'get_uar_mtype': '返回当前 QP 绑定 UAR 的分配类型（[[doca_verbs_uar_allocation_type]]：BlueFlame 或 Non-Cache）。',
        # ③ DevX 状态机
        'create_qp_obj': '组装 `MLX5_CMD_OP_CREATE_QP` 固件输入块（填入 `pdn`、`uar_id`、SQ/RQ/SRQ 规格、`cqn_snd`/`cqn_rcv`、`dbr_umem_id/offset`、`wq_umem_id` 与 `cd_master`），调用 `mlx5dv_devx_obj_create` 创建硬件 QP 并记录 `m_qp_num`。',
        'rst2init': '下发 `MLX5_CMD_OP_RST2INIT_QP`：将 QP 从 `RST` 推入 `INIT`，设置端口号、`pkey_index` 与远端读/写/原子权限。',
        'init2init': '下发 `MLX5_CMD_OP_INIT2INIT_QP`：在 `INIT` 态下原地更新端口、P_Key 或远端访问权限。',
        'init2rtr': '下发 `MLX5_CMD_OP_INIT2RTR_QP`：将 QP 从 `INIT` 推入 `RTR`，写入对端 QPN、MTU、`rq_psn`、AH 路由（RoCE 模式下自动解析对端 MAC 与随机 UDP 源端口）及 `min_rnr_timer`。',
        'rtr2rts': '下发 `MLX5_CMD_OP_RTR2RTS_QP`：将 QP 从 `RTR` 推入 `RTS`，写入 `sq_psn`、`ack_timeout`、`retry_cnt`、`rnr_retry`，此后 QP 正式就绪收发！',
        'rts2rts': '下发 `MLX5_CMD_OP_RTS2RTS_QP`：在 `RTS` 运行态下按需热更新 DSCP（需硬件支持）或远端权限等参数。',
        'qp2err': '下发 `MLX5_CMD_OP_2ERR_QP`：主动把 QP 强制切入 `ERR` 错误态，促使网卡把尚未完成的 WQE 全部以 Flush Error CQE 排空。',
        'qp2rst': '下发 `MLX5_CMD_OP_2RST_QP`：将 QP 复位回 `RST` 初始态，清空所有在途状态以便销毁或重建。',
        'query_qp': '下发 `MLX5_CMD_OP_QUERY_QP`：直接从网卡固件读回当前 QPC 状态与全部连接参数，反向填充 [[doca_verbs_qp_attr]] 和 [[doca_verbs_qp_init_attr]]（供错误巡检使用）。',
        # ④ 校验方法
        'is_qp_attr_state_valid': '检查状态枚举值是否属于合法的 [[doca_verbs_qp_state]]。',
        'is_qp_attr_path_mtu_valid': '检查 MTU 枚举值是否属于合法的 [[doca_verbs_mtu_size]]（256B~4096B）。',
        'is_qp_attr_queue_psn_valid': '将输入 PSN 截断规范化到 24 位有效范围（与 `0xffffff` 按位与）。',
        'is_qp_attr_ah_add_type_valid': '检查地址类型是否属于合法的 [[doca_verbs_addr_type]]。',
        'is_qp_attr_ah_sgid_index_valid': '检查源 GID 索引是否严格小于网卡的 `m_gid_table_size`。',
        'is_qp_attr_pkey_index_valid': '检查分区键索引是否不超过网卡的 `m_max_pkeys`。',
        'is_qp_attr_port_num_valid': '检查物理端口号是否落在 `1 .. m_phys_port_cnt` 合法区间内。',
        'is_qp_attr_valid': '统一入口校验器：根据 `attr_mask` 逐一调用上述单项校验函数检查 [[doca_verbs_qp_attr]] 是否全部合法。',
        'get_current_state': '返回软件侧缓存的最近一次状态机状态 `m_current_state`（[[doca_verbs_qp_state]]）。',
        # ⑤ 私有 DevX 句柄与状态
        'm_qp_obj': '底层 MLX5 DevX QP 固件对象句柄（[[mlx5dv_devx_obj]]）。',
        'm_umem_obj': '内部自建工作队列缓冲时注册的 [[mlx5dv_devx_umem]] 句柄；使用外部 GPU UMEM 时为 `nullptr`。',
        'm_uar_obj': '内部自建门铃页时申请的 [[mlx5dv_devx_uar]] 句柄；使用外部 UAR 时为 `nullptr`。',
        'm_umem_buf': '内部自建模式时由 `memalign()` 分配的整块主机内存首地址（含 RQ + SQ + DBR）。',
        'm_wq_buf': '工作队列缓冲有效起始地址（指向 `m_umem_buf` 或外部 UMEM 加上 `external_umem_offset` 后的偏移处，RQ 在前、SQ 紧随其后）。',
        'm_ibv_ctx': '所属网卡设备的 [[ibv_context]] 上下文指针。',
        'm_pd': '所属保护域指针（[[ibv_pd]]）。',
        'm_qp_type': 'QP 传输类型（默认 `DOCA_VERBS_QP_TYPE_RC`）。',
        'm_addr_type': '记录 `INIT2RTR` 时配置的地址类型（[[doca_verbs_addr_type]]，供 `RTS2RTS` 等后续操作参考）。',
        'm_current_state': '当前 QP 软件状态缓存（[[doca_verbs_qp_state]]，初始为 `DOCA_VERBS_QP_STATE_RST`）。',
        # ⑥ 队列几何与指针
        'm_rcv_wqe_size': '单条接收 WQE 的对齐后字节数（按 16B 数据段计算并向上取整为 2 的幂）。',
        'm_send_wqe_size': '单条发送 WQE 的最大字节数（取“控制段+远端地址段+SGE 数据段”与“内联数据段”的较大值并按 64B WQEBB 向上对齐）。',
        'm_init_attr': '构造时拷贝保存的 [[doca_verbs_qp_init_attr]] 完整初始化配置。',
        'm_verbs_device_attr': '建队时查询的网卡硬件能力对象（[[doca_verbs_device_attr]]），用于全程边界检查。',
        'm_rcv_max_sges': '经过 2 的幂对齐后单条接收 WQE 实际可容纳的最大 SGE 数。',
        'm_log_rcv_wqe_size': '`log2(m_rcv_wqe_size)`，用于换算固件 `qpc.log_rq_stride`。',
        'm_rq_size': '对齐后的接收队列 WQE 总槽位数（2 的幂）。',
        'm_send_max_sges': '单条发送 WQE 允许的最大 SGE 数。',
        'm_sq_size_wqebb': '发送队列总容量（以 64 字节 WQEBB 为单位，2 的幂，直接用于 `qpc.log_sq_size` 与 GPU 侧环形索引掩码）。',
        'm_sq_size_wr': '按 `m_sq_size_wqebb * 64 / m_send_wqe_size` 反推的实际最大发送 WR 数量。',
        'm_max_inline_data_length': '实际支持的最大内联发送数据字节数。',
        'm_uar_db_reg': '指向网卡 UAR 门铃寄存器（64 位写入口）的指针。',
        'm_sq_buf': '发送队列 WQEBB 环形缓冲首地址（位于 `m_wq_buf` 中紧跟 RQ 之后）。',
        'm_rq_buf': '接收队列 WQE 环形缓冲首地址（位于 `m_wq_buf` 起始处；无 RQ 时为 `nullptr`）。',
        'm_qp_num': '网卡固件分配的 24 位硬件 QP 编号（QPN）。',
        'm_db_buffer': '指向 8 字节 QP 门铃记录区（RQ/SQ 生产者计数持久化内存）的指针。',
        'm_srq': '绑定的共享接收队列指针（[[doca_verbs_srq]]，未绑定 SRQ 时为 `nullptr`）。',
        # ⑦ 拷贝控制
        'operator': '显式 `= delete` 禁用的拷贝赋值运算符。',
    },
)

N[1632] = dict(
    expect='doca_verbs_srq_init_attr',
    zh='DOCA Verbs 共享接收队列（SRQ）初始化属性包',
    brief='创建 [[doca_verbs_srq]] 时的配置参数：指定保护域 `pd`、SRQ 组织形态（链表型或连续型 [[doca_verbs_srq_type]]）、接收 WR 深度、每条 WR 最大 SGE 数以及可选的外部显存 [[doca_verbs_umem]]！',
    what=(
        '当一个节点需要同时连接成百上千条 QP 接收消息时，如果每条 QP 各自维护一张接收队列（RQ），显存开销会随规模平方爆炸；'
        '使用共享接收队列（SRQ）可以让多条 [[doca_verbs_qp]] 共用同一个接收池，本结构即用来定制该接收池的大小、硬件格式与显存落位。'
    ),
    life='由 `doca_verbs_srq_init_attr_create()` 分配，经 setter 配置后传入 `doca_verbs_srq_create()` 并拷贝保存到 [[doca_verbs_srq.m_init_attr]]。',
    m={
        'pd': '所属保护域指针（[[ibv_pd]]，必填），建队时提取其 `pdn` 写入硬件 WQ 上下文。',
        'srq_type': 'SRQ 硬件组织模式（[[doca_verbs_srq_type]]，默认 `DOCA_VERBS_SRQ_TYPE_LINKED_LIST`）：链表模式每条 WQE 头部带 16B [[doca_internal_mlx5_wqe_mprq_next_seg]]；连续模式按顺序环形推进无控制头。',
        'srq_wr': '期望的接收工作请求（WR）总槽位数，必须大于 `0` 且不超过 [[doca_verbs_device_attr.m_max_srq_wr]]。',
        'receive_max_sges': '单条接收 WQE 允许的最大数据段（SGE）个数，不超过 `m_max_srq_sge`。',
        'external_umem': '可选的外部 [[doca_verbs_umem]]（存放 SRQ 缓冲与尾部 DBR）；为 `nullptr` 时由 [[doca_verbs_srq]] 内部在主机内存分配注册。',
        'external_umem_offset': 'SRQ 接收环形缓冲在 `external_umem` 中的起始字节偏移量（DBR 紧接在对齐后的环形缓冲尾部）。',
    },
)

N[1633] = dict(
    expect='doca_verbs_srq',
    zh='DOCA Verbs 共享接收队列（SRQ）内部实现对象',
    brief='通过 MLX5 DevX `CREATE_RMP` / `CREATE_SRQ` 固件命令创建的共享接收队列对象：管理 SRQ 接收缓冲、门铃记录区与硬件编号 `m_srq_num`，供多条 [[doca_verbs_qp]] 共同绑定收包！',
    what=(
        '与 [[doca_verbs_cq]] / [[doca_verbs_qp]] 采用同一套 DevX 直驱架构：先校验设备上限，根据链表型还是连续型算出每条接收 WQE 的 2 的幂对齐尺寸与 Cacheline 对齐的 DBR 偏移，再绑定外部或自建 UMEM 并下发固件建队，产出 `m_srq_num` 供 QP 创建时填入 `qpc.srqn_rmpn_xrqn`。'
    ),
    life='由 `doca_verbs_srq_create()` 构造（失败自动 `destroy()` 回滚），由 `doca_verbs_srq_destroy()` 销毁（需确保所有关联 QP 已先销毁）。',
    sections={
        'doca_verbs_srq': '① 构造、析构与创建/销毁方法',
        'get_srq_buf': '② 缓冲、尺寸、门铃与 SRQN 访问器（Getters）',
        'm_srq_obj': '③ 私有 DevX 句柄、队列几何与关联配置',
        'operator': '④ 拷贝控制',
    },
    m={
        # ① 生命周期
        'doca_verbs_srq': '构造函数（按传入 [[ibv_context]] 与 [[doca_verbs_srq_init_attr]] 调用 `create()` 建齐硬件 SRQ，异常时自动 `destroy()`；同时显式 `= delete` 禁用拷贝构造）。',
        '~doca_verbs_srq': '析构函数：调用 `destroy()` 释放固件 SRQ 对象及内部自建资源。',
        'create_srq_obj': '组装固件创建 SRQ/RMP 输入命令（填入 `pdn`、SRQ 类型、`log_srq_size`、`log_stride`、`wq_umem_id/offset` 与 `dbr_umem_id/offset`），创建 `m_srq_obj` 并读出 `m_srq_num`。',
        'create': '核心初始化流程：校验参数与设备上限 → 计算 `m_rcv_wqe_size`、`m_srq_size` 与 DBR 偏移 → 绑定外部或内部 UMEM → 调 `create_srq_obj()`。',
        'destroy': '幂等释放函数（`noexcept`）：销毁 `m_srq_obj`、注销自建 `m_umem_obj`、释放 `m_umem_buf` 与 `m_verbs_device_attr`。',
        # ② Getters
        'get_srq_buf': '返回 SRQ 接收 WQE 缓冲首地址 `m_srq_buf`。',
        'get_srq_size': '返回对齐后的 SRQ 总槽位数 `m_srq_size`（2 的幂）。',
        'get_rcv_wqe_size': '返回单条接收 WQE 的字节步长 `m_rcv_wqe_size`（2 的幂）。',
        'get_dbr_addr': '返回 SRQ 门铃记录（DBR）地址 `m_db_buffer`。',
        'get_srqn': '返回固件分配的 24 位共享接收队列编号 `m_srq_num`，供 [[doca_verbs_qp.create_qp_obj]] 绑定。',
        # ③ 私有成员
        'm_srq_obj': '底层 MLX5 DevX SRQ 固件对象句柄（[[mlx5dv_devx_obj]]）。',
        'm_umem_obj': '内部自建模式时注册的 [[mlx5dv_devx_umem]] 句柄；外部 UMEM 模式时为 `nullptr`。',
        'm_umem_buf': '内部自建模式时由 `memalign()` 分配的页对齐主机内存首地址。',
        'm_srq_buf': 'SRQ 接收 WQE 数组有效首地址（指向 `m_umem_buf` 或外部 UMEM 偏移后地址）。',
        'm_ctx': '所属网卡设备的 [[ibv_context]] 上下文指针。',
        'm_pd': '所属保护域指针（[[ibv_pd]]）。',
        'm_srq_num': '网卡固件分配的硬件 SRQ 编号（SRQN）。',
        'm_db_buffer': '指向 SRQ 门铃记录（4 字节计数器，位于缓冲尾部的 Cacheline 对齐偏移处）的指针。',
        'm_rcv_wqe_size': '对齐后的单条接收 WQE 字节数（链表型至少 32 字节）。',
        'm_rcv_max_sges': '按对齐后 WQE 尺寸反算出的实际最大 SGE 个数。',
        'm_srq_size': '对齐后的 SRQ 总接收槽位数（2 的幂）。',
        'm_log_rcv_wqe_size': '`log2(m_rcv_wqe_size)`，用于编码硬件接收步长 `log_stride`。',
        'm_srq_type': 'SRQ 硬件组织模式（[[doca_verbs_srq_type]]：链表型或连续型）。',
        'm_init_attr': '构造时保存的 [[doca_verbs_srq_init_attr]] 副本。',
        'm_verbs_device_attr': '建队时查询的网卡硬件能力快照（[[doca_verbs_device_attr]]）。',
        # ④ 拷贝控制
        'operator': '显式 `= delete` 禁用的拷贝赋值运算符。',
    },
)

N[1634] = dict(
    expect='doca_verbs_uar',
    zh='DOCA Verbs 用户访问区（UAR 硬件门铃页）对象',
    brief='封装向 ConnectX 网卡驱动申请的一页硬件 MMIO 门铃寄存器（User Access Region，底层对应 [[mlx5dv_devx_uar]]）：暴露固件页号 `m_uar_id` 给 QP/CQ 建队绑定，暴露 MMIO 写入地址 `m_reg_addr` 供导出成 GPU 可直敲的网卡门铃！',
    what=(
        '在 ConnectX 网卡架构中，软件写好 WQE 后必须往网卡 PCIe BAR 空间里的特定 4KB 页——即 UAR（User Access Region）——写一个 64 位门铃值，硬件才会立刻把 WQE 拉去发送。\n'
        '本类把 `mlx5dv_devx_alloc_uar` 封装成 RAII 对象，支持按 [[doca_verbs_uar_allocation_type]] 选择写合并的 BlueFlame 页（`BF`，适合高频刷门铃/推 64B WQE）或非缓存页（`NC` / 独占 `NC_DEDICATED`，保证严格 PCIe 写序）。'
    ),
    life='由 `doca_verbs_uar_create()` 创建，常作为 `external_uar` 共享给多条 [[doca_verbs_qp]] / [[doca_verbs_cq]]，最后由 `doca_verbs_uar_destroy()` 释放。',
    m={
        'doca_verbs_uar': '构造函数（保存上下文与分配类型并立即调用 `create()` 向驱动申请 UAR，失败时自动 `destroy()`；同时显式 `= delete` 禁用拷贝构造）。',
        '~doca_verbs_uar': '析构函数：调用 `destroy()` 归还底层 `mlx5dv_devx_uar` 门铃页。',
        'destroy': '幂等清理函数（`noexcept`）：若内部 `m_uar_obj` 有效则调 `mlx5dv_devx_free_uar` 释放并置空。',
        'create': '将 [[doca_verbs_uar_allocation_type]] 映射为 [[mlx5_ib_uapi_uar_alloc_type]]，调用 `mlx5dv_devx_alloc_uar` 申请硬件门铃页，提取 `m_uar_id` 和 `m_reg_addr`。',
        'get_uar_id': '返回驱动/固件分配的硬件 UAR 页编号 `m_uar_id`（建 QP/CQ 时填入固件 `uar_page` 字段）。',
        'get_reg_addr': '返回用户态 MMIO 门铃写入地址 `m_reg_addr`（GDAKI 中会再经 `doca_gpu_verbs_export_uar()` 做 `cudaHostRegisterIoMemory` 导出成 GPU 指针）。',
        'get_uar_mtype': '返回本 UAR 页的分配类型 `m_allocation_type`（[[doca_verbs_uar_allocation_type]]）。',
        'm_ibv_ctx': '所属网卡设备的 [[ibv_context]] 上下文指针。',
        'm_allocation_type': '申请该 UAR 时指定的硬件缓存/写入属性类型（默认 `DOCA_VERBS_UAR_ALLOCATION_TYPE_BLUEFLAME`）。',
        'm_uar_id': '底层 [[mlx5dv_devx_uar.page_id]] 硬件页号，用于在固件上下文中把 QP/CQ 与本门铃页绑定。',
        'm_reg_addr': '底层 [[mlx5dv_devx_uar.reg_addr]] 映射地址，向此 64 位寄存器地址写入即可敲响网卡门铃。',
        'operator': '显式 `= delete` 禁用的拷贝赋值运算符。',
    },
)

N[1635] = dict(
    expect='doca_verbs_umem',
    zh='DOCA Verbs 用户内存区域（UMEM）注册对象',
    brief='封装 MLX5 DevX 的用户内存注册（[[mlx5dv_devx_umem]]）：负责把一块 GPU 显存（支持普通指针 `nvidia-peermem` 或 Linux `dma-buf` 文件描述符）或主机内存注册给网卡固件，换回一个 32 位 `m_umem_id`，让 CQ/QP/SRQ 能直接把队列和门铃记录安放在 GPU 显存里！',
    what=(
        '普通 RDMA 数据缓冲区通过 `ibv_reg_mr()` 注册拿到 `lkey/rkey`；而想让网卡固件自己把 **控制队列本身**（WQE 环、CQE 环、DBR 门铃记录）放到用户态分配的 GPU 显存中，就必须走 MLX5 DevX 的 **UMEM（User Memory）** 通道！\n'
        '本类在 `create()` 里构造 [[mlx5dv_devx_umem_in]]：当传入有效 `m_dmabuf_fd` 时，自动勾选 `MLX5DV_UMEM_MASK_DMABUF` 并以 `m_dmabuf_offset` 作为起始偏移走零内核模块的 `dma-buf` 路径；否则按传统虚拟地址注册，最终产出 `m_umem_id` 写入 `CREATE_CQ` / `CREATE_QP` / `CREATE_SRQ` 固件命令。'
    ),
    life='由 `doca_verbs_umem_create()` 构造，在高阶 [[doca_gpu_verbs_qp]] 创建阶段作为 `external_umem` / `external_umem_dbr` 传入 CQ/QP，销毁队列后由 `doca_verbs_umem_destroy()` 解除注册。',
    sections={
        'doca_verbs_umem': '① 构造、析构与 UMEM 注册/注销方法',
        'get_umem_id': '② UMEM ID、尺寸与地址访问器（Getters）',
        'm_umem_obj': '③ 私有 DevX 句柄与内存/DMA-BUF 描述参数',
        'operator': '④ 拷贝控制',
    },
    m={
        # ① 生命周期
        'doca_verbs_umem': '构造函数（保存虚拟地址、尺寸、权限与可选 `dmabuf_fd`/`offset`，立即调用 `create()` 向网卡驱动注册 UMEM，失败自动回滚；同时显式 `= delete` 禁用拷贝构造）。',
        '~doca_verbs_umem': '析构函数：调用 `destroy()` 解除网卡页表映射并释放底层对象。',
        'destroy': '幂等注销函数（`noexcept`）：调用 `mlx5dv_devx_umem_dereg(m_umem_obj)` 释放网卡 IOMMU/MTT 页表映射。',
        'create': '填充 [[mlx5dv_devx_umem_in]]（含可选 `MLX5DV_UMEM_MASK_DMABUF`），调 `mlx5dv_devx_umem_reg_ex()` 注册内存并将返回的 `umem_id` 存入 `m_umem_id`。',
        # ② Getters
        'get_umem_id': '返回网卡固件分配的 32 位 `m_umem_id`，用于写入 CQ/QP/SRQ 创建命令的 `wq_umem_id` 或 `dbr_umem_id`。',
        'get_umem_size': '返回已注册内存区域的字节大小 `m_size`。',
        'get_umem_address': '返回该 UMEM 对应的原始内存首地址 `m_address`（GPU 显存地址或主机地址）。',
        # ③ 私有成员
        'm_umem_obj': '底层 MLX5 DevX UMEM 句柄指针（[[mlx5dv_devx_umem]]）。',
        'm_ibv_ctx': '所属网卡设备的 [[ibv_context]] 上下文指针。',
        'm_address': '被注册内存块的虚拟起始地址（即使走 `dma-buf` 注册也会保存原始 GPU 指针供 `get_umem_address()` 返回给队列）。',
        'm_size': '被注册内存区域的字节长度。',
        'm_access_flags': '内存访问权限位掩码（[[ibv_access_flags]]，如本地写 `IBV_ACCESS_LOCAL_WRITE`）。',
        'm_umem_id': '驱动与固件为本块内存生成的 32 位 UMEM 句柄 ID。',
        'm_dmabuf_fd': '可选的 Linux `dma-buf` 文件描述符（由 `cuMemGetHandleForAddressRange` 导出，对应 [[CUmemRangeHandleType_enum]]）；不使用 `dma-buf` 时为 `DOCA_VERBS_DMABUF_INVALID_FD`（`-1`）。',
        'm_dmabuf_offset': '当使用 `dma-buf` 注册时，目标内存块相对于 `m_dmabuf_fd` 起始位置的字节偏移量。',
        # ④ 拷贝控制
        'operator': '显式 `= delete` 禁用的拷贝赋值运算符。',
    },
)

# =====================================================================
# 第三部分：CUDA Driver 动态符号包装层（无 cuda.h 依赖的极简 ABI 声明）
#   doca_verbs_cuda_wrapper.h
# =====================================================================

N[1592] = dict(
    expect='cudaError_enum',
    zh='CUDA Driver 返回码精简声明（`CUresult`）',
    brief='当开启 `DOCA_VERBS_USE_CUDA_WRAPPER` 通过 `dlopen("libcuda.so.1")` 动态调用 CUDA 驱动 API、避免编译期硬依赖 `cuda.h` 时，内部声明的精简 `CUresult` 返回码枚举。',
    what=(
        'DOCA GPUNetIO 嵌入 NCCL 时采用动态符号包装（Wrapper）策略：只需把实际用到的极少数 CUDA 枚举常量按官方 ABI 数值原样声明出来，就能在不引入完整 CUDA Driver 头文件的情况下安全调用 `cuDeviceGetAttribute`、`cuMemGetHandleForAddressRange`、`cuCtxGetCurrent` 等驱动函数。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_CUDA_WRAPPER)`）ABI 兼容声明，作为 `doca_verbs_wrapper_cu*()` 返回值类型使用。',
    m={
        'CUDA_SUCCESS': '数值 `0`：CUDA Driver API 调用成功。',
        'CUDA_ERROR_NOT_INITIALIZED': '数值 `3`：CUDA 驱动尚未初始化（或动态库未加载/符号初始化失败时的默认错误返回码）。',
    },
)

N[1593] = dict(
    expect='CUmemRangeHandleType_enum',
    zh='CUDA 显存地址段导出句柄类型精简声明（`CUmemRangeHandleType`）',
    brief='供 `doca_verbs_wrapper_cuMemGetHandleForAddressRange()` 使用的句柄类型枚举，用来把一块 GPU 显存地址范围导出为 Linux `dma-buf` 文件描述符，以便无内核模块地注册 [[doca_verbs_umem]]！',
    what=(
        '在支持 Linux `dma-buf` 的现代内核与驱动环境下（[[env:NCCL_DMABUF_ENABLE]]），DOCA 通过传入 `CU_MEM_RANGE_HANDLE_TYPE_DMA_BUF_FD` 向 CUDA 驱动索取显存的 `dmabuf_fd`，随后传给 [[doca_verbs_umem]] 完成 GPUDirect RDMA 映射，无需安装 `nvidia-peermem` 内核模块。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_CUDA_WRAPPER)`）ABI 兼容声明。',
    m={
        'CU_MEM_RANGE_HANDLE_TYPE_DMA_BUF_FD': '数值 `0x1`：请求把指定 GPU 显存区间导出为标准 Linux `dma-buf` 文件描述符（`int fd`）。',
        'CU_MEM_RANGE_HANDLE_TYPE_MAX': '数值 `0x7FFFFFFF`：枚举最大占位哨兵值，保证编译器将本枚举按 32 位有符号整数布局以匹配 CUDA ABI。',
    },
)

N[1594] = dict(
    expect='CUpointer_attribute_enum',
    zh='CUDA 指针属性枚举精简声明（`CUpointer_attribute`）',
    brief='供 `cuPointerSetAttribute()` 使用的指针属性键精简声明：核心只保留 `CU_POINTER_ATTRIBUTE_SYNC_MEMOPS`，用来强制开启 GPU 显存的同步内存序语义，防止网卡 DMA 与 CUDA 显存操作乱序！',
    what=(
        'GPUDirect RDMA 显存区域（如存放 WQE/CQE 或 GDRCopy 映射的缓冲）通常需要把 `CU_POINTER_ATTRIBUTE_SYNC_MEMOPS` 设为 `1`，确保针对该显存区的同步访存操作按严格先后顺序执行、不会因驱动异步优化产生数据竞争。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_CUDA_WRAPPER)`）ABI 兼容声明。',
    m={
        'CU_POINTER_ATTRIBUTE_SYNC_MEMOPS': '数值 `6`：开启后强制同步在此显存区域上发起的所有同步内存操作，是 GDRCopy 与 GPUDirect RDMA 缓冲区的必备属性。',
    },
)

N[1595] = dict(
    expect='CUdevice_attribute_enum',
    zh='CUDA 设备能力属性枚举精简声明（`CUdevice_attribute`）',
    brief='供 `doca_verbs_wrapper_cuDeviceGetAttribute()` 使用的设备属性键精简声明：用于在 `doca_gpu_create()` 中查询当前 GPU 是否支持 Linux `dma-buf` 导出机制并写入 [[doca_gpu.support_dmabuf]]！',
    what=(
        '与 CUDA Driver 官方头文件保持完全相同的数值定义（`124`），用于动态探测 GPU 驱动和硬件是否具备 `dma-buf` 共享显存能力。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_CUDA_WRAPPER)`）ABI 兼容声明。',
    m={
        'CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED': '数值 `124`：查询目标 GPU 是否支持通过 Linux `dma-buf` 机制与第三方 PCIe 设备（如 ConnectX 网卡）共享显存（返回 `1` 表示支持）。',
    },
)

# =====================================================================
# 第四部分：libibverbs 与 mlx5dv DevX 动态符号包装层
#   doca_verbs_ibv_wrapper.h / doca_verbs_mlx5dv_wrapper.h
# =====================================================================

N[1597] = dict(
    expect='ibv_gid',
    zh='IB/RoCE 128 位全局标识符（DOCA IBV 包装层版本）',
    brief='`doca_verbs_ibv_wrapper.h` 在开启 `DOCA_VERBS_USE_IBV_WRAPPER` 时提供的 16 字节 `ibv_gid` ABI 声明（与 C21 `ibvcore.h` 的 `ibv_gid` 内存布局完全等价，此处 `subnet_prefix`/`interface_id` 显式标为大端 `__be64`），用于动态加载 `libibverbs.so` 时传递对端/本端 GID。',
    what=(
        '为了与系统 `libibverbs.so` 零编译期耦合，DOCA 在 `doca_verbs_ibv_wrapper.h` 中按 Linux RDMA Core 正式 ABI 重新声明了所需的最小结构集合；'
        '本联合体既可以按 16 字节原始数组 `raw[16]` 拷贝，也可以拆成高 64 位子网前缀与低 64 位接口 ID 读写，供 [[ibv_global_route]] 与 RoCE 远端 MAC 解析使用。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_IBV_WRAPPER)`）ABI 声明，仅在 `doca-gpunetio/src/` 动态调用 `libibverbs` 符号时使用。',
    m={
        'raw': '16 字节原始大端字节数组视图（`uint8_t[16]`），便于直接 `memcpy` 到 [[doca_verbs_gid]] 或固件 `rgid` 字段。',
        'global': '按 IPv6 / InfiniBand 规范拆分为子网前缀与接口 ID 两段 64 位大端整数的结构视图。',
        'global.subnet_prefix': '高 64 位大端网络子网前缀（`__be64`）：IB 中由子网管理器分配，RoCEv2 IPv4 映射地址中通常全 `0`。',
        'global.interface_id': '低 64 位大端接口标识符（`__be64`）：IB 中通常对应端口 GUID，RoCEv2 IPv4 映射地址中低 32 位承载 IPv4 地址。',
    },
)

# 注：以下 4 个类型在 doca_verbs_ibv_wrapper.h 中与 C21 ibvcore.h 定义完全一致（copyOf 自动继承，本文件不重复定义）：
#   - [tid 1599] struct ibv_global_route (copyOf 611)
#   - [tid 1600] struct ibv_ah_attr      (copyOf 614)
#   - [tid 1601] enum ibv_atomic_cap     (copyOf 588)
#   - [tid 1603] struct ibv_pd           (copyOf 603)

N[1602] = dict(
    expect='ibv_device_attr',
    zh='RDMA 网卡设备属性结构体（DOCA IBV 包装层版本）',
    brief='`doca_verbs_ibv_wrapper.h` 声明的 `libibverbs` 网卡属性 ABI 结构体（与 C21 `ibvcore.h` 布局一致，仅将 GUID 标为 `__be64`、`device_cap_flags` 标为 `unsigned int`）：由 [[doca_verbs_device_attr.query_caps]] 调用 `ibv_query_device()` 填充后提取各项资源上限！',
    what=(
        '当 DOCA 以动态包装模式加载系统 `libibverbs.so` 时，必须提供与 `libibverbs` 二进制字节偏移完全一致的 `struct ibv_device_attr` 才能接收 `ibv_query_device()` 的输出。\n'
        '其中 DOCA 实际读取的重点字段包括 `max_qp`、`max_qp_wr`、`max_sge`、`max_cq`、`max_cqe`、`max_mr`、`max_pd`、`max_ah`、`max_srq`、`max_srq_wr`、`max_srq_sge`、`max_pkeys` 和 `phys_port_cnt`，其余字段为保持二进制 ABI 严格对齐而完整保留。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_IBV_WRAPPER)`）ABI 声明，在 [[doca_verbs_device_attr.query_caps]] 栈上临时分配使用。',
    sections={
        'fw_ver': '① 网卡身份与固件/硬件版本信息',
        'max_qp': '② QP / CQ / MR / PD 核心队列与内存配额',
        'max_qp_rd_atom': '③ 单边 RDMA Read / Atomic 并发深度与能力',
        'max_ee': '④ 扩展队列、组播、AH 与 SRQ 配额',
        'max_pkeys': '⑤ 分区键、本地 ACK 延迟与物理端口数',
    },
    m={
        # ① 身份
        'fw_ver': '以 NUL 结尾的 64 字节网卡固件版本字符串（如 ConnectX-7 固件号）。',
        'node_guid': '大端 64 位（`__be64`）节点全局唯一标识符（Node GUID）。',
        'sys_image_guid': '大端 64 位（`__be64`）系统镜像全局唯一标识符（System Image GUID，同一张双口物理卡常共享此值）。',
        'max_mr_size': '单个内存区域（MR）允许注册的最大连续字节数。',
        'page_size_cap': '网卡硬件支持的物理页大小位图（每一位代表一种 2 的幂页尺寸）。',
        'vendor_id': 'IEEE OUI 厂商 ID（Mellanox / NVIDIA 为 `0x02c9`）。',
        'vendor_part_id': '厂商产品型号编码（对应不同代 ConnectX 网卡型号）。',
        'hw_ver': '网卡芯片硬件修订版本号。',
        # ② 核心配额
        'max_qp': '网卡支持的最大 QP 总数。',
        'max_qp_wr': '单条 QP 队列支持的最大未完成工作请求（WR）数。',
        'device_cap_flags': '无符号 32 位网卡能力位图（`unsigned int`，对应 `IBV_DEVICE_*` 标志位集合）。',
        'max_sge': '单条非 RDMA-Read WR 允许的最大 SGE 段数。',
        'max_sge_rd': '单条 RDMA-Read WR 允许的最大 SGE 段数。',
        'max_cq': '网卡支持的最大完成队列（CQ）总数。',
        'max_cqe': '单个 CQ 允许的最大完成条目（CQE）容量。',
        'max_mr': '网卡支持的最大内存区域（MR）总数。',
        'max_pd': '网卡支持的最大保护域（PD）总数。',
        # ③ Read / Atomic 并发
        'max_qp_rd_atom': '单条 QP 作为响应方支持的最大在途 RDMA Read / Atomic 深度。',
        'max_ee_rd_atom': '单个 EE（End-to-End 上下文，旧 RD 传输）支持的最大响应深度。',
        'max_res_rd_atom': '整张网卡全局共享的最大在途 RDMA Read / Atomic 资源槽位。',
        'max_qp_init_rd_atom': '单条 QP 作为发起方允许同时挂起的最大 RDMA Read / Atomic 请求数。',
        'max_ee_init_rd_atom': '单个 EE 作为发起方的最大挂起 Read / Atomic 请求数。',
        'atomic_cap': '网卡对 64 位远程原子操作的支持范围（[[ibv_atomic_cap]]：无 / 仅卡内原子 / 全局原子）。',
        # ④ 扩展与 SRQ
        'max_ee': '支持的最大 EE 上下文数（传统 IB RD 模式，现代 RC 不使用）。',
        'max_rdd': '支持的最大可靠数据报域（RDD）数。',
        'max_mw': '支持的最大内存窗口（Memory Window）总数。',
        'max_raw_ipv6_qp': '支持的最大 Raw IPv6 QP 数量。',
        'max_raw_ethy_qp': '支持的最大 Raw Ethertype QP 数量。',
        'max_mcast_grp': '支持的最大硬件组播组数。',
        'max_mcast_qp_attach': '单个组播组最多可挂载的 QP 数量。',
        'max_total_mcast_qp_attach': '整卡所有组播组累计可挂载的 QP 总数。',
        'max_ah': '网卡支持的最大地址句柄（AH）总数。',
        'max_fmr': '支持的最大快速内存区域（FMR，旧式内核机制）总数。',
        'max_map_per_fmr': '单个 FMR 在重映射前允许的最大映射次数。',
        'max_srq': '支持的最大共享接收队列（SRQ）总数。',
        'max_srq_wr': '单个 SRQ 支持的最大接收 WR 深度。',
        'max_srq_sge': '单条 SRQ 接收 WR 支持的最大 SGE 段数。',
        # ⑤ 端口与延迟
        'max_pkeys': '端口分区键表（P_Key Table）最大表项数。',
        'local_ca_ack_delay': '网卡本地硬件产生 ACK 的固有延迟指数编码，用于计算合理超时。',
        'phys_port_cnt': '物理端口总数（例如单口卡为 `1`、双口卡为 `2`）。',
    },
)

N[1604] = dict(
    expect='ibv_access_flags',
    zh='RDMA 内存访问权限位标志（DOCA IBV 包装层扩展版本）',
    brief='`doca_verbs_ibv_wrapper.h` 声明的完整 11 项内存注册访问权限位枚举：除传统读写/原子权限外，还包含按需分页（ODP）、大页、持久化刷盘与 PCIe 宽松排序（`RELAXED_ORDERING`），用于 [[doca_verbs_umem]] 注册与 MR 权限传递！',
    what=(
        '相比 C21 精简版 `ibvcore.h` 中的旧式 `ibv_access_flags`，本定义补齐了现代 RDMA Core 新增的高级权限标志（如 `IBV_ACCESS_RELAXED_ORDERING` 可在部分 PCIe 拓扑上大幅提升 DMA 吞吐）。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_IBV_WRAPPER)`）位掩码常量枚举，按位或组合后传给 [[doca_verbs_umem]] / [[mlx5dv_devx_umem_in.access]]。',
    m={
        'IBV_ACCESS_LOCAL_WRITE': '第 0 位（`1`）：允许本地网卡把收到的网络数据写入本块内存。',
        'IBV_ACCESS_REMOTE_WRITE': '第 1 位（`1 左移 1`）：允许远端节点经单边 RDMA Write 直接写入本块内存（须同时开启 `LOCAL_WRITE`）。',
        'IBV_ACCESS_REMOTE_READ': '第 2 位（`1 左移 2`）：允许远端节点经单边 RDMA Read 读取本块内存。',
        'IBV_ACCESS_REMOTE_ATOMIC': '第 3 位（`1 左移 3`）：允许远端节点对本块内存执行 64 位原子 Fetch-and-Add / Compare-and-Swap（须同时开启 `LOCAL_WRITE`）。',
        'IBV_ACCESS_MW_BIND': '第 4 位（`1 左移 4`）：允许在此内存区域上绑定 Memory Window（内存窗口）。',
        'IBV_ACCESS_ZERO_BASED': '第 5 位（`1 左移 5`）：启用零基址寻址（访问地址按相对于 MR 首地址的偏移量 `0` 起算，而非虚拟地址）。',
        'IBV_ACCESS_ON_DEMAND': '第 6 位（`1 左移 6`）：启用按需分页（On-Demand Paging, ODP），无需注册时一次性 Pin 住全部物理页。',
        'IBV_ACCESS_HUGETLB': '第 7 位（`1 左移 7`）：指示内存来自 Linux HugeTLB 大页，驱动可直接使用大页表项减少网卡 TLB 缺失。',
        'IBV_ACCESS_FLUSH_GLOBAL': '第 8 位（`1 左移 8`）：允许远端发起 RDMA Flush 操作以确保数据达到全局可见性域。',
        'IBV_ACCESS_FLUSH_PERSISTENT': '第 9 位（`1 左移 9`）：允许远端发起持久化 RDMA Flush（针对持久内存 PMEM 确保落盘不丢）。',
        'IBV_ACCESS_RELAXED_ORDERING': '第 20 位（`1 左移 20`）：允许 PCIe 事务采用宽松排序（Relaxed Ordering），显著缓解多 Root Complex 下的带宽瓶颈。',
    },
)

N[1605] = dict(
    expect='mlx5_ib_uapi_uar_alloc_type',
    zh='MLX5 内核 UAPI 门铃页（UAR）分配类型枚举',
    brief='传给 `mlx5dv_devx_alloc_uar()` 的硬件门铃页映射模式：选择写合并 BlueFlame（`BF`）或非缓存严格写序（`NC`），被 [[doca_verbs_uar.create]] 用来向 `libmlx5` 申请对应特性的网卡门铃！',
    what=(
        'ConnectX 网卡把每个 UAR 页映射成不同 CPU/GPU 缓存属性：`BF`（BlueFlame）采用 Write-Combining 映射，一次 64 字节写可以把小 WQE 直接推入网卡内部缓冲降低延迟；`NC`（Non-Cacheable）采用严格非缓存映射，不合并写操作，适合高并发门铃同步。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 枚举，由宏 `MLX5DV_UAR_ALLOC_TYPE_BF` / `_NC` 别名引用。',
    m={
        'MLX5_IB_UAPI_UAR_ALLOC_TYPE_BF': '数值 `0x0`：分配 BlueFlame（写合并）类型 UAR 门铃页。',
        'MLX5_IB_UAPI_UAR_ALLOC_TYPE_NC': '数值 `0x1`：分配 Non-Cacheable（非缓存、无写合并）类型 UAR 门铃页。',
    },
)

N[1606] = dict(
    expect='mlx5dv_devx_umem_in_mask',
    zh='MLX5 DevX 扩展 UMEM 注册掩码枚举',
    brief='填入 [[mlx5dv_devx_umem_in.comp_mask]] 的扩展特性位掩码，目前用于声明“本次 UMEM 注册携带了 Linux `dma-buf` 文件描述符”！',
    what=(
        '为了保持 `mlx5dv_devx_umem_reg_ex()` 的前向/后向 ABI 兼容，驱动要求只有把 `comp_mask` 中对应的位拉高，内核才会去读取 `dmabuf_fd` 字段并把 `addr` 按 `dma-buf` 内部偏移解释。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 枚举，由 [[doca_verbs_umem.create]] 设置。',
    m={
        'MLX5DV_UMEM_MASK_DMABUF': '第 0 位（`1 左移 0`）：启用 Linux `dma-buf` 注册模式（读取 [[mlx5dv_devx_umem_in.dmabuf_fd]] 并将 `addr` 解释为偏移量）。',
    },
)

N[1607] = dict(
    expect='mlx5dv_devx_umem_in',
    zh='MLX5 DevX 扩展 UMEM 注册输入参数结构体',
    brief='传给 `mlx5dv_devx_umem_reg_ex()` 的标准输入包：把用户态/GPU 显存地址、长度、访问权限、页大小位图以及可选的 `dmabuf_fd` 打包提交给 `libmlx5` 驱动，换回 [[mlx5dv_devx_umem]] 句柄！',
    what=(
        '[[doca_verbs_umem.create]] 每次注册队列内存（WQE 环、CQE 环或 DBR 显存块）都会在栈上填好本结构。\n'
        '特别留意 `addr` 字段的双重语义：普通注册时它是进程虚拟地址；一旦 `comp_mask` 设为 `MLX5DV_UMEM_MASK_DMABUF`，`addr` 会被驱动解释成 `dmabuf_fd` 内部的起始字节偏移 `m_dmabuf_offset`！'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 结构体，在 [[doca_verbs_umem.create]] 栈上构造并传入驱动。',
    m={
        'addr': '内存起始地址：普通注册时为虚拟地址 `m_address`；当 `comp_mask` 开启 `MLX5DV_UMEM_MASK_DMABUF` 时被强制转换为 `m_dmabuf_offset` 偏移量。',
        'size': '要注册的内存区域字节大小。',
        'access': '访问权限位掩码（[[ibv_access_flags]]）。',
        'pgsz_bitmap': '期望使用的页大小位图（[[doca_verbs_umem.create]] 中填入当前系统页大小 `sysconf(_SC_PAGESIZE)`）。',
        'comp_mask': '扩展字段有效性掩码（[[mlx5dv_devx_umem_in_mask]]，`0` 为普通模式，`MLX5DV_UMEM_MASK_DMABUF` 为 `dma-buf` 模式）。',
        'dmabuf_fd': 'Linux `dma-buf` 文件描述符（仅在 `comp_mask` 勾选 `MLX5DV_UMEM_MASK_DMABUF` 时生效）。',
    },
)

N[1608] = dict(
    expect='mlx5dv_obj_type',
    zh='`mlx5dv_init_obj()` 对象类型选择位掩码',
    brief='调用 `mlx5dv_init_obj(&dv_obj, type)` 时用来告诉 `libmlx5`“我只想解包 [[mlx5dv_obj]] 里的哪几个标准 Verbs 对象（如 PD 或 AH）以获取 ConnectX 底层硬件字段”！',
    what=(
        '因为标准 Verbs 对象（`ibv_pd`、`ibv_ah` 等）屏蔽了网卡厂家的内部编号，DOCA 在 `doca_verbs_qp.cpp` / `doca_verbs_srq.cpp` 里会传 `MLX5DV_OBJ_PD` 提取硬件 `pdn`、传 `MLX5DV_OBJ_AH` 提取已解析好的对端 6 字节以太网 MAC 地址 `rmac`。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 位掩码枚举。',
    m={
        'MLX5DV_OBJ_QP': '第 0 位（`1 左移 0`）：解包 [[mlx5dv_obj.qp]]，获取底层 `mlx5dv_qp` 硬件队列缓冲与门铃信息。',
        'MLX5DV_OBJ_CQ': '第 1 位（`1 左移 1`）：解包 [[mlx5dv_obj.cq]]，获取底层 `mlx5dv_cq` 硬件 CQN 与缓冲信息。',
        'MLX5DV_OBJ_SRQ': '第 2 位（`1 左移 2`）：解包 [[mlx5dv_obj.srq]]，获取底层 `mlx5dv_srq` 硬件信息。',
        'MLX5DV_OBJ_RWQ': '第 3 位（`1 左移 3`）：解包 [[mlx5dv_obj.rwq]]，获取底层接收工作队列（RWQ）硬件信息。',
        'MLX5DV_OBJ_DM': '第 4 位（`1 左移 4`）：解包 [[mlx5dv_obj.dm]]，获取网卡片上内存（Device Memory）硬件信息。',
        'MLX5DV_OBJ_AH': '第 5 位（`1 左移 5`）：解包 [[mlx5dv_obj.ah]]，获取 [[mlx5dv_ah]]（DOCA 用来提取 RoCE 对端 MAC 地址）。',
        'MLX5DV_OBJ_PD': '第 6 位（`1 左移 6`）：解包 [[mlx5dv_obj.pd]]，获取 [[mlx5dv_pd]]（DOCA 用来提取硬件保护域号 `pdn` 填进 DevX QPC/SRQ）。',
        'MLX5DV_OBJ_DEVX': '第 7 位（`1 左移 7`）：解包 [[mlx5dv_obj.devx]]，获取通用 DevX 对象元数据。',
    },
)

N[1609] = dict(
    expect='mlx5dv_devx_umem',
    zh='MLX5 DevX UMEM 已注册句柄结构',
    brief='`mlx5dv_devx_umem_reg()` / `_reg_ex()` 成功注册一块内存后返回的驱动对象句柄：对外仅暴露最关键的 32 位硬件 `umem_id`，供填进 DevX 建队命令的 `wq_umem_id` / `dbr_umem_id`！',
    what=(
        '作为 [[doca_verbs_umem.m_umem_obj]] 以及 CQ/QP/SRQ 内部自建 UMEM 的底层句柄持有，注销时原样传给 `mlx5dv_devx_umem_dereg()`。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 句柄结构，生命周期由驱动注册/注销函数管理。',
    m={
        'umem_id': '驱动与 ConnectX 固件分配的 32 位用户内存对象 ID，供固件 DMA 引擎索引该块内存的硬件页表（MTT）。',
    },
)

N[1610] = dict(
    expect='mlx5dv_devx_obj',
    zh='MLX5 DevX 通用固件对象不透明句柄',
    brief='`mlx5dv_devx_obj_create()` 在网卡固件中成功创建任意硬件对象（CQ、QP、SRQ 等）后返回的不透明句柄包装，是后续所有 `devx_obj_modify` / `query` / `destroy` 调用的唯一凭证！',
    what=(
        '无论是 [[doca_verbs_cq.m_cq_obj]]、[[doca_verbs_qp.m_qp_obj]] 还是 [[doca_verbs_srq.m_srq_obj]]，在驱动眼里都是一个 `struct mlx5dv_devx_obj *`，内部指向内核 uverbs 句柄封装，用户态绝不能直接解引用内部细节。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 不透明句柄结构。',
    m={
        'obj': '不透明内部对象指针（驱动隐藏的具体实现占位字段，用户态仅通过 `struct mlx5dv_devx_obj *` 透传给 `libmlx5` API）。',
    },
)

N[1611] = dict(
    expect='doca_gpunetio_ib_mlx5_wqe_av',
    zh='MLX5 硬件地址向量段（WQE Address Vector，48 字节）',
    brief='ConnectX 网卡硬件格式的地址向量（AV）结构，打包了目标 QPN/DCT、IB DLID、RoCE 目标 6 字节以太网 MAC（`rmac`）、流量类别、跳数与 16B 目标 GID！在 DOCA 中主要通过 [[mlx5dv_ah.av]] 读出内核帮我们 ARP 解析好的 `rmac`！',
    what=(
        '在标准 `libmlx5` 头文件中它叫 `struct mlx5_wqe_av`，DOCA 为避免符号冲突在包装层里命名为 `doca_gpunetio_ib_mlx5_wqe_av`。\n'
        '在 `doca_verbs_qp.cpp` 的 `resolve_remote_mac()` 中，DOCA 临时用标准 `ibv_create_ah()` 触发内核自动走 ARP/邻居表解析远端 IP 对应的下一跳以太网 MAC，然后用 `mlx5dv_init_obj(..., MLX5DV_OBJ_AH)` 取出本结构，把 `rmac[6]` 拷贝出来填进 DevX `INIT2RTR` 的 `primary_address_path.rmac_47_32` / `rmac_31_0`！'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）硬件布局结构，由 [[mlx5dv_ah.av]] 指向。',
    m={
        'key': '8 字节密钥联合体：UD 模式存放 32 位 `qkey`，DC（动态连接）模式存放 64 位 `dc_key`。',
        'key.qkey': 'UD（不可靠数据报）模式密钥子结构。',
        'key.qkey.qkey': '大端 32 位（`__be32`）UD 队列访问校验密钥（Q_Key）。',
        'key.qkey.reserved': '4 字节大端保留字段，置 `0`。',
        'key.dc_key': '大端 64 位（`__be64`）DC（Dynamically Connected）传输访问密钥。',
        'dqp_dct': '大端 32 位字段（`__be32`）：低 24 位为远端目标 QP 号（UD）或目标 DCT 号（DC），高位含标志位。',
        'stat_rate_sl': '8 位打包字段：高 4 位为静态限速等级 `stat_rate`，低 4 位为服务级别 `sl`。',
        'fl_mlid': '8 位打包字段：高 1 位为强制环回（Force Loopback）标志，低 7 位为源路径位 `mlid`。',
        'rlid': '大端 16 位（`__be16`）远端 InfiniBand 本地标识符（Remote LID）。',
        'reserved0': '4 字节硬件保留填充区。',
        'rmac': '6 字节（`ETHERNET_LL_SIZE`）远端或下一跳网关以太网 MAC 地址！这是 `doca_verbs_qp.cpp` 解析 RoCEv2 路由时真正提取的核心字段。',
        'tclass': '8 位流量类别（IPv4 TOS / IPv6 Traffic Class，含 DSCP 与 ECN 位）。',
        'hop_limit': '8 位三层跳数上限（IP TTL / IPv6 Hop Limit）。',
        'grh_gid_fl': '大端 32 位打包字段（`__be32`）：打包 GRH 使能位、源 GID 索引（`sgid_index`）和 20 位 IPv6 流标签（`flow_label`）。',
        'rgid': '16 字节远端全局标识符（Remote GID，RoCEv2 下编码对端 IP 地址）。',
    },
)

N[1614] = dict(
    expect='mlx5dv_ah',
    zh='MLX5 Direct Verbs 地址句柄解包输出结构',
    brief='传给 `mlx5dv_init_obj(&dv_obj, MLX5DV_OBJ_AH)` 的输出接收结构体：用于从标准 `struct ibv_ah *` 中抠出 `libmlx5` 内部填好的硬件地址向量 [[doca_gpunetio_ib_mlx5_wqe_av]]（从而拿到 RoCE 对端 MAC 地址）！',
    what=(
        '在 `doca_verbs_qp.cpp` 的 `resolve_remote_mac()` 中作为栈上临时变量挂到 [[mlx5dv_obj.ah]] 的 `out` 字段，解包成功后立即读取 `dv_ah.av->rmac` 并销毁临时 `ibv_ah`。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 结构，作为 `mlx5dv_init_obj()` 输出缓冲使用。',
    m={
        'av': '指向硬件地址向量 [[doca_gpunetio_ib_mlx5_wqe_av]] 的指针，核心用途是读取其中已解析好的 6 字节 `rmac`。',
        'comp_mask': 'ABI 扩展兼容性掩码（当前置 `0`）。',
    },
)

N[1615] = dict(
    expect='mlx5dv_pd',
    zh='MLX5 Direct Verbs 保护域解包输出结构',
    brief='传给 `mlx5dv_init_obj(&dv_obj, MLX5DV_OBJ_PD)` 的输出接收结构体：用于从标准 [[ibv_pd]] 中提取 ConnectX 硬件保护域号 `pdn`，以便写入 DevX `CREATE_QP` / `CREATE_SRQ` 固件命令！',
    what=(
        '标准 `struct ibv_pd` 只暴露内核 `handle` 而不暴露芯片内部 `pdn`；[[doca_verbs_qp.create_qp_obj]] 与 [[doca_verbs_srq.create_srq_obj]] 每次直接向固件发命令建队前，都必须通过本结构拿回真实 `pdn`。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 结构，作为 `mlx5dv_init_obj()` 输出缓冲使用。',
    m={
        'pdn': 'ConnectX 硬件 24 位保护域编号（Protection Domain Number），直接填入 DevX `qpc.pd` 或 `wq_context.pd`。',
        'comp_mask': 'ABI 扩展兼容性掩码（当前置 `0`）。',
    },
)

N[1616] = dict(
    expect='mlx5dv_obj',
    zh='`mlx5dv_init_obj()` 通用 Verbs-to-MLX5 对象解包请求包',
    brief='`libmlx5` 提供的统一“标准 Verbs 对象 → 厂家硬件底层信息”转换入口结构体：包含 QP、CQ、SRQ、RWQ、DM、AH、PD、DEVX 共 8 组 `{in, out}` 对，配合 [[mlx5dv_obj_type]] 位掩码按需解包任意子集！',
    what=(
        '在 DOCA GPUNetIO 的实际代码中，最常用到其中两组：\n'
        '- `pd` 组（配 `MLX5DV_OBJ_PD`）：输入 [[ibv_pd]]，输出 [[mlx5dv_pd]] 以获取硬件 `pdn`；\n'
        '- `ah` 组（配 `MLX5DV_OBJ_AH`）：输入临时 `ibv_ah`，输出 [[mlx5dv_ah]] 以获取对端 RoCE MAC 地址。\n'
        '其余 6 组为严格匹配系统 `libmlx5.so` 的完整结构体布局而保留。'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 结构，在栈上清零并填写所需槽位后传给 `mlx5dv_init_obj()`。',
    sections={
        'qp': '1. 队列类对象解包（QP / CQ / SRQ / RWQ）',
        'dm': '2. 内存、地址句柄、保护域与 DevX 对象解包（DM / AH / PD / DEVX）',
    },
    m={
        'qp': 'QP 解包输入/输出对（对应 `MLX5DV_OBJ_QP`）。',
        'qp.in': '输入的标准 `struct ibv_qp *` 指针。',
        'qp.out': '输出目标 `struct mlx5dv_qp *` 指针，用于接收底层 QP 硬件字段。',
        'cq': 'CQ 解包输入/输出对（对应 `MLX5DV_OBJ_CQ`）。',
        'cq.in': '输入的标准 `struct ibv_cq *` 指针。',
        'cq.out': '输出目标 `struct mlx5dv_cq *` 指针，用于接收底层 CQ 硬件字段。',
        'srq': 'SRQ 解包输入/输出对（对应 `MLX5DV_OBJ_SRQ`）。',
        'srq.in': '输入的标准 `struct ibv_srq *` 指针。',
        'srq.out': '输出目标 `struct mlx5dv_srq *` 指针，用于接收底层 SRQ 硬件字段。',
        'rwq': 'RWQ（接收工作队列）解包输入/输出对（对应 `MLX5DV_OBJ_RWQ`）。',
        'rwq.in': '输入的标准 `struct ibv_wq *` 指针。',
        'rwq.out': '输出目标 `struct mlx5dv_rwq *` 指针。',
        'dm': 'Device Memory（网卡片上内存）解包输入/输出对（对应 `MLX5DV_OBJ_DM`）。',
        'dm.in': '输入的标准 `struct ibv_dm *` 指针。',
        'dm.out': '输出目标 `struct mlx5dv_dm *` 指针。',
        'ah': 'AH（地址句柄）解包输入/输出对（对应 `MLX5DV_OBJ_AH`，DOCA 用于提取 RoCE 对端 MAC）。',
        'ah.in': '输入的标准 `struct ibv_ah *` 指针（由 `ibv_create_ah` 创建）。',
        'ah.out': '输出目标 [[mlx5dv_ah]] 指针，接收硬件地址向量 [[doca_gpunetio_ib_mlx5_wqe_av]]。',
        'pd': 'PD（保护域）解包输入/输出对（对应 `MLX5DV_OBJ_PD`，DOCA 用于提取硬件 `pdn`）。',
        'pd.in': '输入的标准 [[ibv_pd]] 指针。',
        'pd.out': '输出目标 [[mlx5dv_pd]] 指针，接收硬件保护域号 `pdn`。',
        'devx': '通用 DevX 对象解包输入/输出对（对应 `MLX5DV_OBJ_DEVX`）。',
        'devx.in': '输入的 [[mlx5dv_devx_obj]] 句柄指针。',
        'devx.out': '输出目标 `struct mlx5dv_devx *` 指针。',
    },
)

N[1625] = dict(
    expect='mlx5dv_devx_uar',
    zh='MLX5 DevX 用户访问区（UAR）底层句柄结构体',
    brief='`mlx5dv_devx_alloc_uar()` 成功向网卡申请一页门铃 MMIO 空间后返回的驱动结构体：暴露硬件页号 `page_id` 与用户态门铃寄存器指针 `reg_addr`，直接支撑 [[doca_verbs_uar]]、[[doca_verbs_cq]] 与 [[doca_verbs_qp]] 的门铃敲击！',
    what=(
        '当你在 GPU 核函数里调用 `doca_gpu_dev_verbs_ring_db()` 通知 ConnectX 网卡立刻发包时，GPU 实际写入的目标地址，正是把本结构的 `reg_addr` 经 `doca_gpu_verbs_export_uar()`（`cudaHostRegisterIoMemory`）映射进 GPU 地址空间后得到的设备指针！'
    ),
    life='条件编译（`defined(DOCA_VERBS_USE_MLX5DV_WRAPPER)`）ABI 结构，由 `mlx5dv_devx_alloc_uar()` 分配、`mlx5dv_devx_free_uar()` 释放。',
    m={
        'reg_addr': '指向 UAR 页内真正用于写门铃/BlueFlame 缓冲的寄存器起始虚拟地址（通常等于 `base_addr` 加上硬件偏移，如 BlueFlame 寄存器位于页内 `0x800`）。',
        'base_addr': '该 4KB UAR 页 `mmap()` 到当前进程虚拟地址空间的页基址。',
        'page_id': 'ConnectX 网卡固件分配的硬件 UAR 页编号，创建 QP/CQ 时填入 `uar_page` 以建立门铃绑定关系。',
        'mmap_off': '用于 `mmap()` 该硬件门铃页的设备文件偏移量（可用于高级自定义映射场景）。',
        'comp_mask': 'ABI 扩展兼容性掩码（标识后续扩展字段是否有效）。',
    },
)
