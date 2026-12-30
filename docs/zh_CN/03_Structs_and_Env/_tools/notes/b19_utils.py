# -*- coding: utf-8 -*-
"""b19_utils：第 20 章（基础工具库与外部系统库动态封装：src/include/bitops.h、gdrwrap.h、
nvmlwrap.h、nvtx.h、utils.h 与 src/misc/nvmlwrap.cc，共 51 个类型、185 个成员键）。
严格对照 NCCL 2.28.9 源码逐项核实编写。"""

CHAPTER_INTRO = {
    'C20': (
        '前面 19 章把 NCCL 从 API、拓扑、调度、核函数、网络传输到插件体系的“业务主干”全部讲透了；'
        '这一章带你看看支撑整座大厦的**底层基础设施与系统库动态适配层**——没有它们，上层的零分配调度、毫秒级拓扑发现、微秒级显存控制面写入和 Nsight 火焰图都将无从谈起。\n\n'
        '全章横跨 6 个核心工具文件，按功能分为五大基石：\n'
        '1. **位操作与 4 GiB 寻址算术（`bitops.h`）**：面向 GPU 核函数与 Host 通用的极速位运算辅助（高 32 位 4 GiB 步进回绕联合体、无标准库依赖的 `ncclToUnsigned` 整型特征模板与位反转联合体）；\n'
        '2. **GDRCopy 低延迟显存直写封装（`gdrwrap.h`）**：通过 `dlopen("libgdrapi.so")` 动态加载 GDRCopy，把 GPU 显存经 PCIe BAR1 映射成 CPU 可直接写合并（Write-Combining）访问的虚拟地址（[[gdr_mh_s]]、[[gdr_info]]、[[gdr_mem_desc]]），避免每次写同步标志或读 Flush 都要发慢吞吞的 CUDA API；\n'
        '3. **NVML 硬件探针、MNNVL 与机密计算封装（`nvmlwrap.h` / `nvmlwrap.cc`）**：通过表驱动 `dlsym`（[[Symbol]]）按需加载 `libnvidia-ml.so.1`，既能兼容老驱动不硬链接崩溃，又能探测 NVLink 拓扑、P2P 矩阵（[[ncclNvmlDevicePairInfo]]）、GB200/MNNVL 跨机织物与机箱信息（[[nvmlGpuFabricInfo_v2_t]]、[[nvmlPlatformInfo_v2_t]]）以及 H100/Blackwell 机密计算模式（[[ncclNvmlCCStatus]]）；\n'
        '4. **NVTX3 零开销剖析范围封装（`nvtx.h`）**：围绕 Nsight Systems 打造的 RAII 作用域打点类（[[ncclOptionalNvtxScopedRange]]、[[ncclOptionalNvtxPayloadRange]]）与二进制结构化载荷模式注册器（[[payload_schema]]），受 [[env:NCCL_NVTX_DISABLE]] 一键开关；\n'
        '5. **高性能内存管理与无锁队列基建（`utils.h`）**：贯穿 [[ncclComm]]、[[ncclKernelPlanner]] 与 Proxy 的四大件——网卡前缀匹配项 [[netIf]]、LIFO 栈帧内存分配器 [[ncclMemoryStack]]、定长对象空闲链池 [[ncclMemoryPool]]、零分配侵入式队列 [[ncclIntruQueue]] 以及支持 10 微秒自旋后自动休眠的多生产者单消费者无锁队列 [[ncclIntruQueueMpsc]] + [[ncclThreadSignal]]！'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：bitops.h — 4GiB 寻址联合体与整型无符号/位反转模板（15 个类型）
# ==============================================================================

N[471] = dict(
    expect='匿名联合体@bitops.h:103',
    zh='bitops.h：add4G() 64 位地址高半字偏移联合体',
    brief='定义在 `add4G(T base, int delta4G)` 内部的匿名联合体，把 64 位指针或整数拆成低/高两个 `uint32_t`，直接对高 32 位加减即可完成 `delta4G * 4 GiB` 偏移，省去 64 位宽乘法与进位！',
    what=(
        'GPU 寄存器天生是 32 位宽的：在 64 位虚拟地址（如多卡对称内存窗口或 4 GiB 对齐的大缓冲）上按 4 GiB（2 的 32 次方字节）为单位移动指针时，低 32 位其实根本不会变，只有高 32 位 `u32[1]` 会加减 `delta4G`。\n'
        '`add4G()` 借这个小巧的类型双关（type-punning）联合体，把一次 64 位加法压缩成单条 32 位整数指令 `u32[1] += delta4G`，在设备核函数里既快又省寄存器。'
    ),
    life='函数 `add4G()` 内的栈/寄存器级临时变量，编译优化后通常直接映射为一对 32 位 GPU 寄存器。',
    m={
        'tmp': '模板类型 `T`（通常为 64 位指针或 `uintptr_t`/`uint64_t`），用于承接输入基准值并返回计算后的新值。',
        'u32': '长度为 2 的 `uint32_t` 数组，与 `tmp` 共享同一块 64 位存储：小端架构下 `u32[0]` 为低 32 位，`u32[1]` 为高 32 位（直接 `+= delta4G` 完成 4 GiB 步进）。',
    },
)

N[472] = dict(
    expect='匿名联合体@bitops.h:111',
    zh='bitops.h：incWrap4G() 4GiB 环形递增回绕联合体',
    brief='定义在 `incWrap4G(T ptr, uint32_t delta4G, uint32_t lo4G, uint32_t hi4G)` 内的匿名联合体，直接在高 32 位执行递增并在达到上界 `hi4G` 时折返回 `[lo4G, hi4G)` 区间！',
    what=(
        '与 `add4G()` 一脉相承，用于环形虚拟地址区间（每段步长为 4 GiB）上的前向步进：先把高 32 位 `u32[1]` 加上 `delta4G`，若越过上界 `hi4G` 就减去区间跨度 `hi4G - lo4G`，全程无需 64 位比较或取模运算。'
    ),
    life='函数 `incWrap4G()` 内的临时变量，编译期完全寄存器化。',
    m={
        'tmp': '模板类型 `T` 的完整 64 位指针或地址值。',
        'u32': '长度为 2 的 `uint32_t` 视图，`u32[1]` 表示高 32 位（以 4 GiB 为单位的段号），用于执行加 `delta4G` 及上界回绕判断。',
    },
)

N[473] = dict(
    expect='匿名联合体@bitops.h:120',
    zh='bitops.h：decWrap4G() 4GiB 环形递减回绕联合体',
    brief='定义在 `decWrap4G(T ptr, uint32_t delta4G, uint32_t lo4G, uint32_t hi4G)` 内的匿名联合体，是 `incWrap4G()` 的反向镜像，用于高 32 位递减并在低于 `lo4G` 时回绕到区间尾部。',
    what=(
        '在 4 GiB 步进的环形虚拟地址区间中反向退格时，直接对高 32 位 `u32[1]` 减去 `delta4G`，若小于下界 `lo4G` 就加上 `hi4G - lo4G`，保持指针始终落在合法映射窗口内。'
    ),
    life='函数 `decWrap4G()` 内的临时变量，编译期完全寄存器化。',
    m={
        'tmp': '模板类型 `T` 的完整 64 位指针或地址值。',
        'u32': '长度为 2 的 `uint32_t` 视图，`u32[1]` 承载高 32 位段号以执行减 `delta4G` 与下界回绕。',
    },
)

_TO_UNSIGNED_CASES = [
    (474, 'char', 'unsigned char', '普通 `char`（平台可能有符号）'),
    (475, 'signed char', 'unsigned char', '有符号 8 位整数 `signed char`'),
    (476, 'unsigned char', 'unsigned char', '无符号 8 位整数 `unsigned char`'),
    (477, 'signed short', 'unsigned short', '有符号 16 位整数 `signed short`'),
    (478, 'unsigned short', 'unsigned short', '无符号 16 位整数 `unsigned short`'),
    (479, 'signed int', 'unsigned int', '有符号 32 位整数 `signed int`'),
    (480, 'unsigned int', 'unsigned int', '无符号 32 位整数 `unsigned int`'),
    (481, 'signed long', 'unsigned long', '有符号长整数 `signed long`'),
    (482, 'unsigned long', 'unsigned long', '无符号长整数 `unsigned long`'),
    (483, 'signed long long', 'unsigned long long', '有符号 64 位整数 `signed long long`'),
    (484, 'unsigned long long', 'unsigned long long', '无符号 64 位整数 `unsigned long long`'),
]

for _tid, _in_t, _out_t, _desc in _TO_UNSIGNED_CASES:
    N[_tid] = dict(
        expect=f'ncclToUnsigned<{_in_t}>',
        zh=f'整型转无符号特征特化（{_in_t} → {_out_t}）',
        brief=f'`bitops.h` 为 {_desc} 提供的编译期类型映射特化，将 `{_in_t}` 映射为 `{_out_t}`，供 `reverseBits()` 在 Host/GPU 双端安全执行无符号逻辑右移而不依赖 C++ 标准库头文件。',
        what=(
            'NCCL 的核心设备头文件既要给 Host 编译器也要给 `nvcc` 设备端编译，有时不希望引入笨重的标准库 `type_traits`。\n'
            '因此 `bitops.h` 手写了 11 个极简的 `ncclToUnsigned` 显式特化（等价于 `std::make_unsigned`）：在 `reverseBits()` 做位反转与逻辑右移时，把任意有符号或无符号整型先统一转成同宽无符号类型 `UInt`，防止有符号数右移时触发算术符号位扩展把高位全填成 1。'
        ),
        life='纯编译期类型特征（Type Trait）结构，零运行时存储开销。',
        m={
            'type': f'类型别名成员（`using type = {_out_t}`）：将输入整型 `{_in_t}` 映射为等宽的无符号目标类型 `{_out_t}`。',
        },
    )

N[485] = dict(
    expect='匿名联合体@bitops.h:385',
    zh='bitops.h：reverseBits() 有符号/无符号位反转转换联合体',
    brief='定义在 `reverseBits(Int x, int nBits)` 内部的匿名联合体，用 `{ UInt ux; Int sx; }` 把输入整数无损重解释为等宽无符号整数，做完 GPU `__brev`/`__brevll` 或 CPU 分治位反转后再按原类型返回。',
    what=(
        'PAT（Parallel Aggregated Trees）算法和双二叉树等拓扑算法经常需要把 Rank 编号的低 `nBits` 位前后翻转（位逆序排列）。\n'
        '`reverseBits()` 先把输入 `x` 写入 `sx`，再通过同址成员 `ux` 在无符号域里调用硬件反转指令（GPU 用 `__brev`/`__brevll`，CPU 用 `reverseSubBits`）并右移对齐低 `nBits` 位，最后读回 `sx` 返回，既保留原类型又杜绝有符号移位未定义行为。'
    ),
    life='函数 `reverseBits()` 内的栈/寄存器临时变量，零运行时额外开销。',
    m={
        'ux': '由 `ncclToUnsigned` 推导出的等宽无符号视图（`UInt`），用于安全执行整字位反转及高位补零的逻辑右移。',
        'sx': '与 `ux` 共享底层比特的原始模板类型视图（`Int`），用于接收函数入参 `x` 并输出最终反转结果。',
    },
)


# ==============================================================================
# 第二部分：gdrwrap.h — GDRCopy 动态加载与 BAR1 显存映射封装（3 个类型）
# ==============================================================================

N[572] = dict(
    expect='gdr_mh_s',
    zh='GDRCopy 显存固定句柄包装（gdr_mh_t）',
    brief='`gdrwrap.h` 从 `gdrapi.h` 提取的 GDRCopy 内存固定句柄（Memory Handle），在调用 `wrap_gdr_pin_buffer()` 把一段 GPU 显存锁定在物理页上后返回，供后续 `map`/`copy`/`unmap`/`unpin` 全程索引。',
    what=(
        '正常情况下，CPU 不能像读写普通内存那样直接指针访问 GPU 显存，每次读写都要走 `cudaMemcpy` 走一遍 CUDA 驱动栈，微秒级延迟太高。\n'
        'GDRCopy（GPUDirect RDMA Copy，受 [[env:NCCL_GDRCOPY_ENABLE]] 控制）通过内核模块 `gdrdrv` 把一小块 64 KiB 对齐的 GPU 显存通过 PCIe BAR1 直接映射进 CPU 进程地址空间，让 CPU 可以用极低延迟（约 1 微秒）直接向 GPU 写控制队列（FIFO，[[env:NCCL_GDRCOPY_FIFO_ENABLE]]）或同步标志（[[env:NCCL_GDRCOPY_SYNC_ENABLE]]）、甚至执行轻量 Flush 读（[[env:NCCL_GDRCOPY_FLUSH_ENABLE]]）！\n'
        '为了让 NCCL 在没装 `libgdrapi.so` 的机器上也能正常启动，`gdrwrap.h` 在默认非 `GDR_DIRECT` 模式下内置了 `gdrapi.h` 的这几个精简结构体并通过 `dlopen` 动态绑定符号。'
    ),
    life='由 `wrap_gdr_pin_buffer()` 产出并保存在 [[gdr_mem_desc.gdrMh]] 中，直至 `ncclGdrCudaFree()` 注销并解除固定。',
    m={
        'h': '内核驱动 `gdrdrv` 分配的不透明句柄整型值（`unsigned long`），唯一标识一段已锁定的 GPU 显存物理页映射。',
    },
)

N[573] = dict(
    expect='gdr_info',
    zh='GDRCopy 显存映射详情查询结构（gdr_info_t）',
    brief='`wrap_gdr_get_info()` 回填的 GDRCopy 映射体检报告，包含实际锁定的 GPU 虚拟地址、映射大小、页粒度及是否启用 Write-Combining（WC）写合并属性，NCCL 靠它核对 `info.va - alignedAddr` 页内偏移！',
    what=(
        '因为 GDRCopy 要求按 64 KiB（`GPU_PAGE_SIZE`）对齐锁定显存，在 `ncclGdrCudaCalloc()` 完成 `pin` 和 `map` 之后，必须调用 `wrap_gdr_get_info()` 查回驱动实际绑定的 `va` 地址，计算 `off = info.va - alignedAddr`，从而给上层返回精确对齐的 CPU 映射指针和 GPU 显存指针。\n'
        '同时 `wc_mapping` 标志说明该映射属于 Write-Combining 内存——这也解释了为什么 `gdrwrap.h` 专门提供了 `wc_store_fence()`（x86 上即 `_mm_sfence()`），确保 CPU 写进显存的同步信号不会滞留在写合并缓冲里！'
    ),
    life='在 `ncclGdrCudaCalloc()` 栈上临时声明并由 `wrap_gdr_get_info()` 填充，提取 `va` 计算偏移后即释放。',
    m={
        'va': '驱动层实际固定的 GPU 虚拟地址起始值（64 位，用于与 `alignedAddr` 求差得到映射起始偏移 `off`）。',
        'mapped_size': '实际映射到 CPU 地址空间的显存字节长度。',
        'page_size': 'GPU 物理页大小（典型值为 64 KiB = `65536` 字节）。',
        'tm_cycles': '驱动记录的时间戳周期计数（调试与性能测量辅助字段）。',
        'cycles_per_ms': '每毫秒对应的计时周期数（用于把 `tm_cycles` 换算成毫秒）。',
        'mapped': '1 位位域标志：`1` 表示该句柄当前已完成到 CPU 虚拟地址空间的 `gdr_map` 映射。',
        'wc_mapping': '1 位位域标志：`1` 表示该 CPU 映射采用 Write-Combining（WC，写合并）缓存属性，写入后需配 `wc_store_fence()` 刷出。',
    },
)

N[574] = dict(
    expect='gdr_mem_desc',
    zh='NCCL 侧 GDRCopy 显存分配描述符（gdr_mem_desc_t）',
    key=True,
    brief='`ncclGdrCudaCalloc()` 分配并作为不透明 `void* gdrHandle` 返回给调用方的完整管理块，把原始显存指针、CPU BAR1 映射指针、对齐偏移、映射尺寸和 GDRCopy 句柄打包保管，支撑一键直写和完整释放！',
    what=(
        '在 `ncclGdrCudaCalloc()` 里，为了满足 GDRCopy 的 64 KiB 地址对齐与长度对齐硬约束，NCCL 会多申请 `GPU_PAGE_SIZE - 1` 字节显存，把对齐后的地址 `pin` 并 `map` 成 CPU 指针 `gdrMap`。\n'
        '后续不管是 `ncclGdrCudaCopy()` 往显存写数据，还是通信域销毁时 `ncclGdrCudaFree()` 按严格顺序执行 `unmap → unpin → ncclCudaFree(gdrDevMem) → free(md)`，都靠这个描述符记住所有关联句柄，绝不泄漏任何一块 BAR1 映射。'
    ),
    life='由 `ncclGdrCudaCalloc()` 通过 `ncclCalloc` 堆分配并以 `void** gdrHandle` 交给调用方（如 Proxy/IB/NVLS 通道控制结构），在 `ncclGdrCudaFree()` 中释放。',
    m={
        'gdrDevMem': '最初通过 `ncclCudaCalloc()` 申请的原始（未手动向上对齐前）GPU 显存基址，释放时传给 `ncclCudaFree()` 防止内存泄漏。',
        'gdrMap': '经 `wrap_gdr_map()` 映射到 CPU 进程地址空间的 BAR1 虚拟基址，CPU 可借此直接读写 GPU 显存。',
        'gdrOffset': '有效可用地址相对于 `gdrDevMem` 的总对齐字节偏移（`off + align`），即 `devPtr = (char*)gdrDevMem + gdrOffset`。',
        'gdrMapSize': '向上按 64 KiB（`GPU_PAGE_SIZE`）对齐后的总映射字节大小，传给 `wrap_gdr_unmap()` 解除映射。',
        'gdrMh': '本次锁定显存对应的 GDRCopy 内核句柄（[[gdr_mh_s]]），用于 `copy_to_mapping`、`unmap` 与 `unpin`。',
    },
)


# ==============================================================================
# 第三部分：nvmlwrap.h & nvmlwrap.cc — NVML 拓扑、MNNVL 与机密计算动态封装（19 个类型）
# ==============================================================================

N[786] = dict(
    expect='nvmlEnableState_enum',
    zh='NVML 特性启停状态枚举（nvmlEnableState_t）',
    brief='`nvmlwrap.h` 提取的 NVML 二值开关枚举，最常用于 `ncclNvmlDeviceGetNvLinkState()` 查询某张 GPU 的第 `link` 条 NVLink 物理链路当前是否处于激活（Enabled）状态。',
    what=(
        '拓扑发现阶段（C03 `topo.cc`）需要逐条扫描每张 GPU 上的 NVLink 通道，确认哪些链路真正连上了对端 GPU 或 NVSwitch 并处于通电激活态，避免把断路或未插线的链路算进可用带宽。'
    ),
    life='作为 `ncclNvmlDeviceGetNvLinkState()` 的输出枚举类型使用。',
    m={
        'NVML_FEATURE_DISABLED': '`0`：该特性或指定 NVLink 链路当前处于禁用/未激活状态。',
        'NVML_FEATURE_ENABLED': '`1`：该特性或指定 NVLink 链路当前处于启用/活跃状态。',
    },
)

N[787] = dict(
    expect='nvmlNvLinkCapability_enum',
    zh='NVML NVLink 硬件能力查询项枚举（nvmlNvLinkCapability_t）',
    brief='`nvmlwrap.h` 提取的 NVLink 能力类别枚举，传给 `ncclNvmlDeviceGetNvLinkCapability()` 查询某条 NVLink 是否支持 GPU 间 P2P、系统内存直访、原子操作或是否有效。',
    what=(
        '并非所有标着 NVLink 的链路能力都一样（例如某些老架构的 NVLink 不支持系统内存原子操作或仅做桥接）。NCCL 通过传入本枚举值向驱动核实该链路的能力位，决定能否在该链路上放行直连 P2P 读写或原子同步。'
    ),
    life='作为 `ncclNvmlDeviceGetNvLinkCapability()` 的输入能力选择参数。',
    m={
        'NVML_NVLINK_CAP_P2P_SUPPORTED': '`0`：查询该 NVLink 链路是否支持 GPU 间点对点（P2P）直接通信。',
        'NVML_NVLINK_CAP_SYSMEM_ACCESS': '`1`：查询该 NVLink 链路是否支持访问主机系统内存（如 Grace-Hopper/Power 架构）。',
        'NVML_NVLINK_CAP_P2P_ATOMICS': '`2`：查询该 NVLink 链路是否支持跨 GPU 硬件原子操作。',
        'NVML_NVLINK_CAP_SYSMEM_ATOMICS': '`3`：查询该 NVLink 链路是否支持面向系统内存的硬件原子操作。',
        'NVML_NVLINK_CAP_SLI_BRIDGE': '`4`：查询该链路是否支持传统 SLI 桥接模式。',
        'NVML_NVLINK_CAP_VALID': '`5`：查询该设备上的此 NVLink 链路槽位是否有效存在。',
        'NVML_NVLINK_CAP_COUNT': '`6`：能力枚举项总数哨兵值（必须位于末尾）。',
    },
)

N[788] = dict(
    expect='nvmlReturn_enum',
    zh='NVML API 返回错误码枚举（nvmlReturn_t，21 项）',
    brief='`nvmlwrap.h` 提取的标准 NVML 返回码枚举，用于判断每一次 `libnvidia-ml.so.1` 动态调用是否成功、驱动是否加载、当前老驱动是否缺少新接口（`NOT_SUPPORTED` / `FUNCTION_NOT_FOUND`）或 GPU 是否掉卡。',
    what=(
        'NCCL 在 `nvmlwrap.cc` 中区分了两种调用宏：`NVMLCHECK`（关键调用失败即报 `WARN` 并返回 `ncclSystemError`）和 `NVMLTRY`（可选探测接口如 MNNVL/C2C/CC 在老显卡或旧驱动上返回 `NVML_ERROR_NOT_SUPPORTED` 时允许静默降级）。\n'
        '理解这些错误码对排查容器内挂载 `libnvidia-ml.so.1` 失败、驱动版本不匹配或掉卡故障（`GPU_IS_LOST`）非常有帮助。'
    ),
    life='作为全部 NVML 函数指针的返回值，也内嵌在 [[nvmlFieldValue_st.nvmlReturn]] 与 [[nvmlGpuFabricInfo_t.status]] 中。',
    m={
        'NVML_SUCCESS': '`0`：NVML API 调用成功。',
        'NVML_ERROR_UNINITIALIZED': '`1`：尚未调用 `nvmlInit()` 初始化 NVML 库。',
        'NVML_ERROR_INVALID_ARGUMENT': '`2`：传入的参数非法（如空指针或越界索引）。',
        'NVML_ERROR_NOT_SUPPORTED': '`3`：目标 GPU 型号或当前环境不支持所请求的查询操作（最常见的合法降级码）。',
        'NVML_ERROR_NO_PERMISSION': '`4`：当前进程权限不足（常见于受限容器或非 root 权限访问特定设备节点）。',
        'NVML_ERROR_ALREADY_INITIALIZED': '`5`（已废弃）：早期版本重复初始化报错码，现代 NVML 改为引用计数允许多次初始化。',
        'NVML_ERROR_NOT_FOUND': '`6`：未能找到请求的设备、链路或对象（例如传入的 PCI Bus ID 不存在）。',
        'NVML_ERROR_INSUFFICIENT_SIZE': '`7`：调用方提供的输出缓冲区长度不够。',
        'NVML_ERROR_INSUFFICIENT_POWER': '`8`：GPU 外部供电线未正确接好导致供电不足。',
        'NVML_ERROR_DRIVER_NOT_LOADED': '`9`：NVIDIA 内核驱动尚未加载。',
        'NVML_ERROR_TIMEOUT': '`10`：操作超过了用户指定的超时时间。',
        'NVML_ERROR_IRQ_ISSUE': '`11`：NVIDIA 内核驱动检测到 GPU 中断异常。',
        'NVML_ERROR_LIBRARY_NOT_FOUND': '`12`：系统中找不到或无法加载 NVML 共享库。',
        'NVML_ERROR_FUNCTION_NOT_FOUND': '`13`：本地安装的旧版 NVML 共享库尚未实现该 API 函数。',
        'NVML_ERROR_CORRUPTED_INFOROM': '`14`：GPU 板载 InfoROM 固件数据损坏。',
        'NVML_ERROR_GPU_IS_LOST': '`15`：GPU 已从 PCIe 总线掉卡或变得不可访问（常见严重硬件故障）。',
        'NVML_ERROR_RESET_REQUIRED': '`16`：GPU 需要先复位才能继续使用。',
        'NVML_ERROR_OPERATING_SYSTEM': '`17`：GPU 控制设备被操作系统或 cgroups 策略拦截。',
        'NVML_ERROR_LIB_RM_VERSION_MISMATCH': '`18`：用户态 `libnvidia-ml.so` 与内核态 NVIDIA RM 驱动版本不一致（容器常见坑！）。',
        'NVML_ERROR_IN_USE': '`19`：目标 GPU 正被占用，无法执行请求的独占操作。',
        'NVML_ERROR_UNKNOWN': '`999`：驱动内部发生未分类的未知错误。',
    },
)

N[789] = dict(
    expect='nvmlPciInfo_st',
    zh='NVML 设备 PCIe 地址与厂商标识结构（nvmlPciInfo_t）',
    brief='`nvmlwrap.h` 提取的 PCIe 位置与身份结构，最常由 `ncclNvmlDeviceGetNvLinkRemotePciInfo()` 返回——用来查明某张 GPU 的 NVLink 另一头连的是哪张同机 GPU，还是连到了 NVSwitch 交换芯片！',
    what=(
        '当 NCCL 扫拓扑时，问 GPU 0“你第 3 条 NVLink 对面是谁？”，NVML 就会填回一个 `nvmlPciInfo_t`。\n'
        'NCCL 把里面的 `busId`（形如 `"0000:1b:00.0"`）拿去和本机已知的 GPU PCI 列表逐一比对：如果命中另一张 GPU，就在拓扑图里连一条 GPU-GPU NVLink 边；如果没命中 GPU 而 `pciDeviceId` 属于 NVSwitch，就说明这台机器是 DGX/HGX NVSwitch 全互联架构！'
    ),
    life='由调用方在栈上分配，传给 `ncclNvmlDeviceGetNvLinkRemotePciInfo()` 填充后用于拓扑建图。',
    m={
        'busId': '长度为 `16` 的规范化 PCIe 地址字符串（`domain:bus:device.function` 加终止符），是跨 CUDA/NVML/sysfs 唯一对齐设备的“身份证号”。',
        'domain': '该设备所在 PCIe 域号（`0` 到 `0xffff`）。',
        'bus': 'PCIe 总线号（`0` 到 `0xff`）。',
        'device': '该总线上的设备号（`0` 到 `31`）。',
        'pciDeviceId': '高 16 位设备 ID（Device ID）与低 16 位厂商 ID（Vendor ID，NVIDIA 为 `0x10de`）拼合而成的 32 位标识。',
        'pciSubSystemId': '32 位 PCIe 子系统设备 ID（NVML 2.285 起新增），可区分不同板卡形态。',
        'reserved0': 'NVIDIA 驱动内部保留字段 0。',
        'reserved1': 'NVIDIA 驱动内部保留字段 1。',
        'reserved2': 'NVIDIA 驱动内部保留字段 2。',
        'reserved3': 'NVIDIA 驱动内部保留字段 3。',
    },
)

N[790] = dict(
    expect='nvmlGpuP2PStatus_enum',
    zh='NVML 双卡 P2P 互通状态枚举（nvmlGpuP2PStatus_t）',
    brief='`nvmlwrap.h` 提取的双 GPU 点对点连通性检测结果枚举，保存在全局缓存表 `ncclNvmlDevicePairs[i][j]`（[[ncclNvmlDevicePairInfo]]）中，告诉 NCCL 哪两张卡之间能直接 P2P 读写以及不能直通的具体原因！',
    what=(
        '在初始化 `ncclNvmlEnsureInitialized()` 时，NCCL 会一次性把本机所有 GPU 两两之间的读/写 P2P 状态查出来缓存在 `ncclNvmlDevicePairs` 里，避免每次建通信域都重复加锁调用 NVML。\n'
        '只有返回 `NVML_P2P_STATUS_OK` 时，才代表芯片组、主板 IOH 拓扑、GPU 硬件和驱动注册表全部放行 P2P。'
    ),
    life='缓存在 [[ncclNvmlDevicePairInfo.p2pStatusRead]] 与 `p2pStatusWrite` 中，供拓扑模块随时读取。',
    m={
        'NVML_P2P_STATUS_OK': '`0`：两张 GPU 之间完全支持所查询的 P2P 能力。',
        'NVML_P2P_STATUS_CHIPSET_NOT_SUPPORED': '`1`（沿用官方原拼写 `SUPPORED`）：主板芯片组不支持 GPU 间 P2P 转发。',
        'NVML_P2P_STATUS_GPU_NOT_SUPPORTED': '`2`：至少有一张目标 GPU 硬件本身不支持 P2P。',
        'NVML_P2P_STATUS_IOH_TOPOLOGY_NOT_SUPPORTED': '`3`：两张 GPU 跨越了不支持 P2P 的 CPU Root Complex / IOH 拓扑边界（例如跨双路 CPU QPI/UPI 且芯片组禁用了 ACS 穿透）。',
        'NVML_P2P_STATUS_DISABLED_BY_REGKEY': '`4`：P2P 功能被驱动注册表参数/内核模块参数显式关闭。',
        'NVML_P2P_STATUS_NOT_SUPPORTED': '`5`：所查询的特定 P2P 能力类型不受支持。',
        'NVML_P2P_STATUS_UNKNOWN': '`6`：由于未知原因无法判定 P2P 状态。',
    },
)

N[791] = dict(
    expect='nvmlGpuP2PCapsIndex_enum',
    zh='NVML 双卡 P2P 能力维度索引枚举（nvmlGpuP2PCapsIndex_t）',
    brief='`nvmlwrap.h` 提取的 P2P 能力分类索引，传给 `ncclNvmlDeviceGetP2PStatus(dev1, dev2, p2pIndex, &status)` 指定要查“P2P 读”、“P2P 写”、“NVLink 直连”还是“原子操作”。',
    what=(
        'GPU 间的 P2P 能力不是单一布尔值：例如某些 PCIe 拓扑允许 P2P Write 却禁用 P2P Read，或者支持普通读写但不支持跨卡 Atomics。\n'
        'NCCL 初始化时专门缓存了 `READ` 和 `WRITE` 两个最常用维度到 `ncclNvmlDevicePairs`，而查询 `NVLINK`/`ATOMICS` 时则穿透调用驱动。'
    ),
    life='作为 `ncclNvmlDeviceGetP2PStatus()` 的入参常量。',
    m={
        'NVML_P2P_CAPS_INDEX_READ': '`0`：查询双卡是否支持 P2P 直接读（`ncclNvmlDevicePairs` 预缓存项）。',
        'NVML_P2P_CAPS_INDEX_WRITE': '`1`：查询双卡是否支持 P2P 直接写（`ncclNvmlDevicePairs` 预缓存项）。',
        'NVML_P2P_CAPS_INDEX_NVLINK': '`2`：查询双卡之间是否存在直接的 NVLink 互联。',
        'NVML_P2P_CAPS_INDEX_ATOMICS': '`3`：查询双卡之间是否支持 P2P 硬件原子操作。',
        'NVML_P2P_CAPS_INDEX_PROP': '`4`：查询专有 P2P 互联属性（如 PCIe/NVLink 私有通道）。',
        'NVML_P2P_CAPS_INDEX_UNKNOWN': '`5`：未知/占位索引。',
    },
)

N[792] = dict(
    expect='nvmlValueType_enum',
    zh='NVML 通用字段值类型标签枚举（nvmlValueType_t）',
    brief='`nvmlwrap.h` 提取的动态类型标签，配合 [[nvmlValue_st]] 联合体和 [[nvmlFieldValue_st]] 使用，指明驱动填回的通用采样值该按 `double`、`uint`、`ulong`、`ull` 还是 `sll` 读取。',
    what=(
        'NVML 的批量字段查询接口 `nvmlDeviceGetFieldValues()` 支持用统一数组一次拉取上百种异构硬件指标（NVLink 速率、NVLink 版本、NVSwitch 连接数、Grace-Hopper C2C 带宽等），每种指标的返回类型不同，就靠 `valueType` 作为联合体 [[nvmlValue_st]] 的判别标签。'
    ),
    life='由 NVML 驱动写入 [[nvmlFieldValue_st.valueType]]。',
    m={
        'NVML_VALUE_TYPE_DOUBLE': '`0`：有效值存放在 [[nvmlValue_st.dVal]]（双精度浮点）。',
        'NVML_VALUE_TYPE_UNSIGNED_INT': '`1`：有效值存放在 [[nvmlValue_st.uiVal]]（无符号 `unsigned int`）。',
        'NVML_VALUE_TYPE_UNSIGNED_LONG': '`2`：有效值存放在 [[nvmlValue_st.ulVal]]（无符号 `unsigned long`）。',
        'NVML_VALUE_TYPE_UNSIGNED_LONG_LONG': '`3`：有效值存放在 [[nvmlValue_st.ullVal]]（无符号 64 位整数）。',
        'NVML_VALUE_TYPE_SIGNED_LONG_LONG': '`4`：有效值存放在 [[nvmlValue_st.sllVal]]（有符号 64 位整数）。',
        'NVML_VALUE_TYPE_COUNT': '`5`：类型枚举总数哨兵值。',
    },
)

N[793] = dict(
    expect='nvmlValue_st',
    zh='NVML 通用指标多态数值联合体（nvmlValue_t）',
    brief='`nvmlwrap.h` 提取的 8 字节多态值容器，作为 [[nvmlFieldValue_st.value]] 承载 NVLink 带宽、版本、链路计数或 C2C 状态等任意标量查询结果。',
    what=(
        '与 [[nvmlValueType_enum]] 组成标准的 C 语言标签联合体（Tagged Union）：读取前必须先检查 `nvmlReturn == NVML_SUCCESS`，再根据 `valueType` 选用对应分支。'
    ),
    life='内嵌于 [[nvmlFieldValue_st.value]] 中，由 `ncclNvmlDeviceGetFieldValues()` 填充。',
    m={
        'dVal': '`double` 分支：承载浮点型指标值（对应 `NVML_VALUE_TYPE_DOUBLE`）。',
        'uiVal': '`unsigned int` 分支：最常用分支，承载链路计数、速率（MB/s）、版本号或状态枚举（对应 `NVML_VALUE_TYPE_UNSIGNED_INT`）。',
        'ulVal': '`unsigned long` 分支：承载平台字长无符号整数（对应 `NVML_VALUE_TYPE_UNSIGNED_LONG`）。',
        'ullVal': '`unsigned long long` 分支：承载 64 位无符号计数或位掩码（对应 `NVML_VALUE_TYPE_UNSIGNED_LONG_LONG`）。',
        'sllVal': '`signed long long` 分支：承载 64 位有符号整数（对应 `NVML_VALUE_TYPE_SIGNED_LONG_LONG`）。',
    },
)

N[794] = dict(
    expect='nvmlFieldValue_st',
    zh='NVML 单项硬件字段查询请求/应答包（nvmlFieldValue_t）',
    key=True,
    brief='`ncclNvmlDeviceGetFieldValues()` 的输入输出载体：调用前填入要查的 `fieldId`（如 NVLink 速率/版本、NVSwitch 连接数、Grace-Hopper C2C 链路带宽）与 `scopeId`（链路号），驱动原位回填结果与状态！',
    what=(
        '现代 GPU（Hopper / Blackwell / Grace-Hopper）的许多关键拓扑参数不再单独开新函数，而是统一通过 `nvmlDeviceGetFieldValues()` 批量查询。\n'
        '在 `nvmlwrap.h` 中专门定义了 NCCL 关心的 9 个 `NVML_FI_DEV_*` 字段 ID：NVLink 公共速率（90）、NVLink 总数（91）、对端链路 ID（146）、连接 NVSwitch 的链路数（147）、单链路速率/状态/版本（164–166），以及 Grace-Hopper CPU-GPU 芯片间 C2C 链路数/状态/最大带宽（170–172，支撑 [[env:NCCL_NET_GDR_C2C]] 拓扑建模）！'
    ),
    life='由拓扑探测代码在栈上构造数组，填好 `fieldId`/`scopeId` 后传入 `ncclNvmlDeviceGetFieldValues()`，读取完毕即销毁。',
    m={
        'fieldId': '输入字段：待查询的 NVML 字段 ID（`NVML_FI_DEV_NVLINK_*` 或 `NVML_FI_DEV_C2C_*` 等常量），调用前必须设置。',
        'scopeId': '输入字段：作用域 ID，随 `fieldId` 语义变化（例如查单条 NVLink 速率/状态/对端 ID 时填具体链路编号 `linkId`）。',
        'timestamp': '输出字段：驱动采样该值时的 CPU 时间戳（自 1970 年以来的微秒数）。',
        'latencyUsec': '输出字段：NVML 驱动内部更新该字段耗费的微秒数（若同次驱动调用合并了多个字段，则为分摊耗时）。',
        'valueType': '输出字段：指示下方 `value` 联合体实际有效的数据类型（[[nvmlValueType_enum]]）。',
        'nvmlReturn': '输出字段：单条字段查询的独立返回码（[[nvmlReturn_enum]]）；读取 `value` 前必须确认其等于 `NVML_SUCCESS`。',
        'value': '输出字段：查询到的实际硬件指标值联合体（[[nvmlValue_st]]），仅在 `nvmlReturn == NVML_SUCCESS` 时有效。',
    },
)

N[795] = dict(
    expect='nvmlGpuFabricInfo_t',
    zh='NVML GPU 织物信息结构 v1（MNNVL 跨机 NVLink 域）',
    brief='`nvmlwrap.h` 提取的初版 GPU Fabric 注册信息结构，记录多节点 NVLink（MNNVL，如 GB200 NVL72 机柜）中本卡归属的 `clusterUuid` 与 `cliqueId`，用于判断不同物理机上的两张 GPU 能否直接走 NVLink 互通！',
    what=(
        '传统 NVLink 只能在同一台服务器的 8 张卡之间连；而 MNNVL（Multi-Node NVLink）通过 NVSwitch 机柜级织物让跨节点的几十张 GPU 像在“同一台大机器”里一样共享显存地址空间。\n'
        '两张不同节点上的 GPU 只要满足 `clusterUuid` 相同且 `cliqueId` 相同、并且 `state == NVML_GPU_FABRIC_STATE_COMPLETED` 且 `status == NVML_SUCCESS`，NCCL 就能把它们纳入同一个 MNNVL 通信域！\n'
        '注意：v2 版 [[nvmlGpuFabricInfo_v2_t]] 在头部新增了 `version`、尾部新增了 `healthMask`，因此 v1 与 v2 并非二进制前后兼容。'
    ),
    life='早期 NVML Fabric 查询接口的数据结构（2.28 实际调用 `ncclNvmlDeviceGetGpuFabricInfoV` 已升级为 v2 版 [[nvmlGpuFabricInfo_v2_t]]）。',
    m={
        'clusterUuid': '16 字节（`NVML_GPU_FABRIC_UUID_LEN`）二进制 UUID，唯一标识该 GPU 所属的 NVLink 织物集群。',
        'status': '织物注册过程的错误状态码（[[nvmlReturn_enum]]），仅当 `state == NVML_GPU_FABRIC_STATE_COMPLETED` 时检查有效。',
        'cliqueId': '该 GPU 所属的织物连通分区（Clique）编号：同一集群内相同 `cliqueId` 的 GPU 彼此之间具备硬件 NVLink 互通能力。',
        'state': 'GPU 向 Fabric Manager 注册的当前进度状态（`0` 不支持、`1` 未开始、`2` 进行中、`3` 已完成）。',
    },
)

N[796] = dict(
    expect='nvmlGpuFabricInfo_v2_t',
    zh='NVML GPU 织物信息结构 v2（带版本与带宽降级健康掩码）',
    key=True,
    brief='`ncclNvmlDeviceGetGpuFabricInfoV()` 实际使用的 v2 版 MNNVL 织物信息结构（别名 `nvmlGpuFabricInfoV_t`），在 v1 基础上新增 `version` 校验头与 `healthMask` 硬件健康掩码，可直接感知 NVLink 织物带宽降级！',
    what=(
        '在 `nvmlwrap.cc` 中，`ncclNvmlDeviceGetGpuFabricInfoV()` 会先自动把 `version` 填成 `nvmlGpuFabricInfo_v2` 再调驱动。\n'
        '除了判断跨节点 GPU 是否同属一个 MNNVL `clusterUuid` + `cliqueId` 外，v2 新增的 `healthMask` 配合 `NVML_GPU_FABRIC_HEALTH_TEST(..., _DEGRADED_BW, _TRUE)` 还能在初始化时及时发现机柜内 NVLink 链路损坏导致的带宽降级。'
    ),
    life='在拓扑与节点信息收集阶段（如 `init.cc` / `topo.cc`）栈上创建，传给 `ncclNvmlDeviceGetGpuFabricInfoV()` 填充后写入 `ncclPeerInfo` / 拓扑系统。',
    m={
        'version': '结构体版本魔数，调用前由 `ncclNvmlDeviceGetGpuFabricInfoV()` 自动设为 `nvmlGpuFabricInfo_v2`（低 24 位为结构体字节大小，高 8 位为版本号 `2`）。',
        'clusterUuid': '16 字节二进制集群 UUID，标识本 GPU 所属的 MNNVL 织物集群。',
        'status': '织物注册结果状态码（[[nvmlReturn_enum]]），`state` 为已完成时有效。',
        'cliqueId': '本 GPU 所属的 NVLink 连通分区（Fabric Clique）ID，同 `clusterUuid` 且同 `cliqueId` 的跨机卡可直连 MNNVL。',
        'state': 'GPU Fabric 注册状态字节（`0` 不支持、`1` 未开始、`2` 进行中、`3` 已完成）。',
        'healthMask': 'v2 新增：GPU 织物健康状态位掩码，可通过 `NVML_GPU_FABRIC_HEALTH_GET`/`TEST` 宏提取是否存在带宽降级（`DEGRADED_BW`）等异常。',
    },
)

N[797] = dict(
    expect='nvmlPlatformInfo_v2_t',
    zh='NVML 机箱与物理槽位平台信息结构 v2（nvmlPlatformInfo_t）',
    brief='`ncclNvmlDeviceGetPlatformInfo()` 查询的物理机柜/托盘定位信息（GB200 / Blackwell 等机柜级平台专用），提供机箱序列号、槽位号、计算托盘索引、节点号与模组 ID，让 NCCL 精准感知物理硬件拓扑！',
    what=(
        '在大规模液冷整机柜（如 GB200 NVL72）中，一个机箱里插着多个计算托盘（Compute Tray）和 NVSwitch 托盘，单个托盘里又可能有多个节点和多颗 GPU 模组。\n'
        '通过 `nvmlPlatformInfo_v2_t`，NCCL 不必瞎猜，就能拿到每张 GPU 在物理机柜中的精确坐标（哪个机箱 `chassisSerialNumber` → 第几个托盘 `trayIndex` → 哪个主机 `hostId` → 第几号 GPU 模组 `moduleId`），以及平台级 `ibGuid` 和是否挂接 NVSwitch（`peerType`）。'
    ),
    life='由 `ncclNvmlDeviceGetPlatformInfo()` 自动填入 `version = nvmlPlatformInfo_v2` 后交由驱动填充，供 MNNVL 拓扑感知与多轨网卡分散策略使用。',
    m={
        'version': '结构体版本魔数，由封装层自动设置为 `nvmlPlatformInfo_v2`。',
        'ibGuid': '16 字节平台报告的 InfiniBand GUID（Blackwell 平台上有效长度为 8 字节，下标 8–15 填零）。',
        'chassisSerialNumber': '16 字节机箱物理序列号（Blackwell 平台上有效长度为 13 字节，下标 13–15 填零），用于识别同机箱的 GPU。',
        'slotNumber': '本 GPU 所在托盘在机箱中的物理槽位号（编号计入 NVSwitch 托盘）。',
        'trayIndex': '本 GPU 所在计算托盘在所有计算槽位中的索引号（不计入 NVSwitch 托盘）。',
        'hostId': '该物理槽位内节点（Host）的编号。',
        'peerType': '平台指示的 NVLink 对等互联形态类型（例如是否存在 NVSwitch 交换芯片）。',
        'moduleId': '本张 GPU 在节点内的物理模组编号。',
    },
)

N[798] = dict(
    expect='nvmlConfComputeSystemState_st',
    zh='NVML 系统级机密计算状态结构（CUDA 12.2 旧接口）',
    brief='`nvmlwrap.h` 提取的早期（CUDA 12.2 / R535）机密计算（Confidential Computing）系统状态结构，供 `nvmlSystemGetConfComputeState()` 探测当前机器是否开启了 GPU 机密计算模式。',
    what=(
        '在启用了 NVIDIA 机密计算（CC，例如 H100 单卡或受保护多卡机密计算）的环境中，GPU 显存与 PCIe 链路均启用硬件加密，部分传统的明文 P2P/GDR 路径需要切换到加密安全通道或关闭特定直通优化。\n'
        'CUDA 12.4 引入了带多卡模式字段的新接口 [[nvmlSystemConfComputeSettings_v1_t]]；为了兼容仍在使用 12.2 驱动的集群，`nvmlwrap.cc` 保留了本结构作为回退查询分支（封装在 [[nvmlCCInfoInternal.settingV12020]] 中）。'
    ),
    life='作为 [[nvmlCCInfoInternal.settingV12020]] 的成员在 `ncclNvmlGetCCStatus()` 栈上临时使用。',
    m={
        'environment': '机密计算运行环境类型标识（例如生产环境、仿真环境等）。',
        'ccFeature': '系统级机密计算特性开关值（`NVML_CC_SYSTEM_FEATURE_DISABLED = 0` 或 `ENABLED = 1`）。',
        'devToolsMode': '机密计算下的开发者调试工具模式开关（开启时允许有限的剖析/调试权限）。',
    },
)

N[799] = dict(
    expect='nvmlSystemConfComputeSettings_v1_t',
    zh='NVML 系统级机密计算设置结构 v1（CUDA 12.4+，含多卡加密模式）',
    brief='`nvmlwrap.h` 提取的 CUDA 12.4+ 机密计算系统配置结构，在 [[nvmlConfComputeSystemState_st]] 的基础上新增了 `version` 与 `multiGpuMode`，可精准区分“受保护 PCIe 多卡”与“NVLink 加密（NVLE）多卡”！',
    what=(
        '当驱动支持 `nvmlSystemGetConfComputeSettings` 时，`ncclNvmlGetCCStatus()` 优先填充本结构（`version = nvmlSystemConfComputeSettings_v1`），读取 `multiGpuMode`：\n'
        '- `NVML_CC_SYSTEM_MULTIGPU_NONE`（0）：未启用多卡机密计算；\n'
        '- `NVML_CC_SYSTEM_MULTIGPU_PROTECTED_PCIE`（1）：多卡通过受保护 PCIe 模式协作；\n'
        '- `NVML_CC_SYSTEM_MULTIGPU_NVLE`（2）：多卡启用硬件 NVLink 链路加密（NVLink Encryption，Blackwell 等平台支持）！'
    ),
    life='作为 [[nvmlCCInfoInternal.settingV12040]] 的成员在 `ncclNvmlGetCCStatus()` 栈上临时使用，随后提炼为简洁的 [[ncclNvmlCCStatus]] 返回。',
    m={
        'version': '结构体版本魔数，调用前由 `ncclNvmlGetCCStatus()` 自动设为 `nvmlSystemConfComputeSettings_v1`。',
        'environment': '机密计算系统运行环境类型标识。',
        'ccFeature': '系统级机密计算启用状态（`0` 禁用、`1` 启用）。',
        'devToolsMode': '开发者工具模式状态。',
        'multiGpuMode': 'v1 新增：多 GPU 机密计算模式码（`0` NONE、`1` PROTECTED_PCIE、`2` NVLE），直接决定 [[ncclNvmlCCStatus]] 中的多卡标志。',
    },
)

N[800] = dict(
    expect='ncclNvmlDeviceInfo',
    zh='NCCL 缓存的单卡 NVML 句柄与算力快照',
    brief='`nvmlwrap.h` 中全局数组 `ncclNvmlDevices[32]` 的元素类型，在 `ncclNvmlEnsureInitialized()` 时一次性缓存每张本地 GPU 的 NVML 句柄和 CUDA 算力主/次版本号，省去后续反复加锁查驱动的开销！',
    what=(
        '注释在 `nvmlwrap.cc` 里明确提到：NVML 历史上曾存在线程安全缺陷，所以所有 NVML 驱动调用都要串行抢同一把全局 `std::mutex lock`。\n'
        '为了减少锁竞争，NCCL 在首次初始化 NVML 时，把本机所有 GPU（最多 `ncclNvmlMaxDevices = 32` 张）的 `nvmlDevice_t` 和算力版本预先扫进 `ncclNvmlDevices[]`，后续线程只要经过 `thread_local` 标志快速放行即可无锁直读！'
    ),
    life='全局静态数组 `ncclNvmlDevices[32]`，在首次调用 `ncclNvmlEnsureInitialized()` 时填充并伴随进程整个生命周期。',
    m={
        'handle': '该 GPU 对应的 NVML 设备句柄（`nvmlDevice_t`），按 NVML 设备序号索引。',
        'computeCapabilityMajor': '该 GPU 的 CUDA 计算能力主版本号（如 Ampere 为 `8`、Hopper 为 `9`、Blackwell 为 `10`）。',
        'computeCapabilityMinor': '该 GPU 的 CUDA 计算能力次版本号（如 H100 为 `0`、A100 为 `0`）。',
    },
)

N[801] = dict(
    expect='ncclNvmlDevicePairInfo',
    zh='NCCL 缓存的双卡 P2P 读写连通性快照',
    brief='`nvmlwrap.h` 中二维全局矩阵 `ncclNvmlDevicePairs[32][32]` 的元素类型，预先缓存本机任意两张 GPU 之间的 P2P 读/写硬件支持状态，供 `ncclNvmlDeviceGetP2PStatus()` 毫秒级无锁命中！',
    what=(
        '单机 8 卡两两组合就有 56 对方向，多进程/多线程同时初始化通信域时若每次都调 NVML 查 P2P 既慢又容易卡锁。\n'
        'NCCL 在 `ncclNvmlEnsureInitialized()` 中把所有设备对的 `READ` 和 `WRITE` 状态提前查好存在这里；此后调用 `ncclNvmlDeviceGetP2PStatus()` 查询读或写能力时直接 O(1) 查表返回，彻底绕开全局互斥锁！'
    ),
    life='全局二维静态数组 `ncclNvmlDevicePairs[32][32]`，初始化一次后只读复用至进程退出。',
    m={
        'p2pStatusRead': '从源 GPU 读取目标 GPU 显存的 P2P 支持状态（[[nvmlGpuP2PStatus_enum]]）。',
        'p2pStatusWrite': '从源 GPU 写入目标 GPU 显存的 P2P 支持状态（[[nvmlGpuP2PStatus_enum]]）。',
    },
)

N[802] = dict(
    expect='ncclNvmlCCStatus',
    zh='NCCL 提炼的机密计算（CC）状态摘要',
    brief='`ncclNvmlGetCCStatus()` 返回给 NCCL 核心层的简洁布尔摘要，屏蔽了底层 CUDA 12.2 与 12.4 两代 NVML 机密计算接口的差异，一眼告知当前是否启用机密计算以及多卡加密模式！',
    what=(
        '不管底层跑的是只支持 `nvmlSystemGetConfComputeState` 的老驱动，还是支持 `nvmlSystemGetConfComputeSettings` 的新驱动，抑或是压根不支持机密计算的普通驱动，`ncclNvmlGetCCStatus()` 都会把结果归一化成这三个布尔标志交给上层决策。'
    ),
    life='由调用方在栈上声明并传给 `ncclNvmlGetCCStatus()` 填充。',
    m={
        'CCEnabled': '布尔标志：`true` 表示系统已开启 NVIDIA 机密计算（Confidential Computing）模式。',
        'multiGpuProtectedPCIE': '布尔标志：`true` 表示当前多 GPU 机密计算运行在受保护 PCIe（Protected PCIe）模式下。',
        'multiGpuNVLE': '布尔标志：`true` 表示当前多 GPU 机密计算启用了 NVLink 链路硬件加密（NVLE）模式。',
    },
)

N[1094] = dict(
    expect='nvmlCCInfoInternal',
    zh='nvmlwrap.cc：跨驱动版本机密计算查询内部联合体',
    brief='`src/misc/nvmlwrap.cc` 匿名命名空间内的私有联合体，把 CUDA 12.2 的 [[nvmlConfComputeSystemState_st]] 和 CUDA 12.4 的 [[nvmlSystemConfComputeSettings_v1_t]] 叠在同一块栈空间里，供 `ncclNvmlGetCCStatus()` 按已加载符号自动择优调用！',
    what=(
        '这是 `nvmlwrap.cc` 做向后兼容的经典手法：`ncclNvmlGetCCStatus()` 先检查 `pfn_nvmlSystemGetConfComputeSettings != NULL`（CUDA 12.4+ 新符号），有则走 `settingV12040` 分支并顺带提取多卡加密模式；没有再退回检查 `pfn_nvmlSystemGetConfComputeState != NULL`（CUDA 12.2 旧符号）走 `settingV12020` 分支；都没有则全置 `false`。'
    ),
    life='仅在 `ncclNvmlGetCCStatus()` 函数栈上临时实例化，函数返回即销毁。',
    m={
        'settingV12020': 'CUDA 12.2 旧版系统机密计算状态分支（[[nvmlConfComputeSystemState_st]]），在缺少 12.4 新符号时作为回退路径。',
        'settingV12040': 'CUDA 12.4+ 新版系统机密计算设置分支（[[nvmlSystemConfComputeSettings_v1_t]]），优先使用并支持识别多卡 Protected PCIe / NVLE 模式。',
    },
)

N[1095] = dict(
    expect='Symbol',
    zh='nvmlwrap.cc：NVML 动态符号表驱动绑定条目',
    brief='`ncclNvmlEnsureInitialized()` 中用于批量 `dlsym` 解析 `libnvidia-ml.so.1` 的极简表驱动结构体，把 19 个静态函数指针变量的地址和对应 C 符号名配成对，一个 `for` 循环全部绑定完毕！',
    what=(
        '相比写 19 段重复又容易写错名字的 `pfn_foo = dlsym(lib, "foo");` 样板代码，`nvmlwrap.cc` 定义了这个 2 字段局部结构体 `Symbol`，用 `std::initializer_list` 列出一张整洁的符号映射表，循环调用 `dlsym(libhandle, sym.name)` 写入 `*sym.ppfn`。\n'
        '注意：对于旧驱动里不存在的可选新符号（如 MNNVL 的 `nvmlDeviceGetPlatformInfo` 或 CC 的 `nvmlSystemGetConfComputeSettings`），`dlsym` 返回 `NULL` 不会中止初始化，留给运行时按需判空降级！'
    ),
    life='仅在 `ncclNvmlEnsureInitialized()` 首次 `dlopen("libnvidia-ml.so.1")` 时作为临时初始化列表元素存在。',
    m={
        'ppfn': '二级指针（`void**`），指向 `nvmlwrap.cc` 匿名命名空间中对应静态函数指针变量（如 `(void**)&pfn_nvmlInit_v2`），用于接收 `dlsym` 查到的函数入口地址。',
        'name': '要在 `libnvidia-ml.so.1` 动态库中查找的精确导出符号名字符串（如 `"nvmlInit_v2"`、`"nvmlDeviceGetGpuFabricInfoV"`）。',
    },
)


# ==============================================================================
# 第四部分：nvtx.h — NVTX3 Nsight Systems 结构化剖析范围封装（4 个类型）
# ==============================================================================

N[803] = dict(
    expect='nccl_domain',
    zh='NVTX3 剖析域身份标签结构体（"NCCL"）',
    brief='`src/include/nvtx.h` 遵循 NVTX3 C++ 头文件库规范定义的域标签类型（Tag Type），用来在 Nsight Systems 时间轴上创建并复用名为 `"NCCL"` 的专属剖析轨道！',
    what=(
        'NVTX3 C++ 封装库要求调用方定义一个带有 `static constexpr char const* name` 的空标签结构体，然后传给 `nvtx3::domain::get[nccl_domain]()`。\n'
        '这样在进程内第一次触发打点时，NVTX3 会线程安全地注册一次名为 `"NCCL"` 的剖析域（Domain）并缓存其句柄，之后所有 `ncclAllReduce`、`ncclCommInitRank` 的范围都会整齐地归类到 Nsight Systems 的 NCCL 专属泳道里，不会和 PyTorch/应用层的默认 NVTX 轨道混成一团！'
    ),
    life='纯编译期类型标签，不实例化对象，仅作为模板实参传给 `nvtx3::domain::get` 与 `nvtx3::v1::registered_string_in`。',
    m={
        'name': '静态编译期字符串常量，固定为 `"NCCL"`，定义 Nsight Systems 中展示的剖析域名称。',
    },
)

N[804] = dict(
    expect='payload_schema',
    zh='NVTX3 静态二进制载荷结构模式注册器',
    key=True,
    brief='`src/include/nvtx.h` 封装的 NVTX 扩展载荷 Schema 注册类：在某个 NCCL API 第一次执行时，借 C++ 函数内 `static const payload_schema` 的只初始化一次特性，向 Nsight Systems 注册该 API 参数结构体的字段布局！',
    what=(
        '传统 NVTX 只能打纯文本字符串（如用 `snprintf` 拼 `"AllReduce count=1024 ..."`），在微秒级高频通信路径上拼字符串开销太大！\n'
        'NVTX3 Extended Payload 彻底改变了玩法：先在首次调用时用 `payload_schema` 向剖析器注册一次“二进制结构说明书”（Schema，说明偏移 0 是 `comm`、偏移 8 是 `count`、偏移 16 是 `redOp`……），以后每次调用只需把结构体原始字节零格式化直接塞给 NVTX，Nsight Systems 离线解析时再按 Schema 还原出可读表格，实现几乎零开销的丰富参数追踪！'
    ),
    life='在 `NVTX3_FUNC_WITH_PARAMS` 和 `NVTX3_RANGE_ADD_PAYLOAD` 宏中以函数局部 `static const` 变量形式存在，每个 API 的 Schema 在进程生命周期内仅注册一次。',
    m={
        'payload_schema': '构造函数族：主构造函数填入 `entries`/`numEntries`/`schemaId`/`size` 并立即调用 `nvtxPayloadSchemaRegister()` 完成注册；默认无参构造已 `= delete`，拷贝与移动构造为 `= default`。',
        '~payload_schema': '默认析构函数（`= default`），注册后的 Schema 生命周期归属 NVTX 域。',
        'operator': '默认生成的拷贝赋值与移动赋值运算符（`operator=(payload_schema const&) = default` 与 `operator=(payload_schema&&) = default`）。',
        'schema_attr': '底层 NVTX3 Schema 属性描述符（[[nvtxPayloadSchemaAttr_t]]），预设了静态大小模式（`NVTX_PAYLOAD_SCHEMA_TYPE_STATIC`）和 5 个有效属性位掩码，构造时填充条目数组与唯一 `schemaId`。',
    },
)

N[805] = dict(
    expect='ncclOptionalNvtxScopedRange',
    zh='NVTX3 可选 RAII 作用域剖析范围',
    key=True,
    brief='`src/include/nvtx.h` 中驱动 `NCCL_NVTX3_FUNC_RANGE` 与 `NVTX3_FUNC_WITH_PARAMS` 宏的 RAII 守卫类：若未设置 [[env:NCCL_NVTX_DISABLE]] 则调用 `push()` 开启 Nsight 区间，离开函数作用域时析构自动 `pop` 闭环！',
    what=(
        '为什么叫“Optional（可选）”？因为标准 `nvtx3::scoped_range` 在构造时就无条件压栈，而 NCCL 需要支持通过 [[env:NCCL_NVTX_DISABLE]] 动态开关 NVTX——不能把 RAII 对象写进 `if (!ncclParamNvtxDisable()) { ... }` 的花括号里，否则出了 `if` 就提前析构 `pop` 掉了！\n'
        '因此 NCCL 设计了这个极简类：在函数入口先以零开销默认构造（`pushed = false`），仅当 NVTX 未禁用时在 `if` 分支里调用 `push(attr)`；无论函数从哪个 `return` 或 `NCCLCHECK` 错误路径提前退出，析构函数都会依据 `pushed` 标志精准配对 `nvtxDomainRangePop()`，绝不会把 Nsight 时间轴栈弄错位！'
    ),
    life='作为函数栈上局部变量存在，与所在 NCCL API 调用的作用域完全同寿。',
    m={
        'push': '成员函数：将 `pushed` 置为 `true` 并调用 `nvtxDomainRangePushEx()` 在 `"NCCL"` 域上压入一个带属性/载荷的新时间区间。',
        '~ncclOptionalNvtxScopedRange': 'RAII 析构函数：若 `pushed == false` 直接零开销返回；否则自动调用 `nvtxDomainRangePop()` 闭合该时间区间。',
        'ncclOptionalNvtxScopedRange': '构造函数族：允许默认无参构造（此时不触发任何 NVTX 调用），显式 `= delete` 禁用了拷贝构造和移动构造以防止区间被重复 `pop`。',
        'operator': '已显式删除（`= delete`）的拷贝赋值与移动赋值运算符，确保每个作用域区间的所有权严格唯一。',
        'pushed': '布尔状态标志（初始 `false`）：记录本对象是否真正执行过 `push()`，避免未开启 NVTX 时误调 `pop`。',
    },
)

N[806] = dict(
    expect='ncclOptionalNvtxPayloadRange',
    zh='NVTX3 延迟填充载荷的 RAII 作用域剖析范围模板',
    key=True,
    brief='`src/include/nvtx.h` 中驱动 `NVTX3_RANGE(T)` + `NVTX3_RANGE_ADD_PAYLOAD` 宏的模板 RAII 类：专为那些“函数入口时还拿不到完整参数，要等到执行中途或快返回时才知道结果（如 `ncclCommInitRank` 创建出的通信域 ID）”的 API 设计！',
    what=(
        '对比 [[ncclOptionalNvtxScopedRange]]（进入函数时所有参数已知，立刻随 `push` 带上载荷）：\n'
        '像 `ncclCommInitRank`、`ncclCommSplit` 这类接口，在刚进入函数时新的通信域还没建好，根本不知道 `commHash`！\n'
        '于是 `ncclOptionalNvtxPayloadRange[PayloadType]` 在入口先用 `push()` 打开时间区间，等函数跑完关键逻辑拿到结果后，通过 `NVTX3_RANGE_ADD_PAYLOAD` 把数据填进内嵌的 `payload` 并调用 `setPayloadData(schemaId)` 绑定；等离开函数析构时，检测到 `payloadData.payload != NULL` 就调用 `nvtxRangePopPayload()`，把这批后补的二进制载荷完美附着到该区间上！'
    ),
    life='作为函数栈上局部模板对象存在，入口 `push`、中途可选补填 `payload`、出口析构自动 `PopPayload` 或普通 `Pop`。',
    m={
        'push': '成员函数：标记 `pushed = true` 并在 `"NCCL"` 域上压入起始区间（此时尚未附带延迟载荷）。',
        '~ncclOptionalNvtxPayloadRange': 'RAII 析构函数：未 `push` 则直接返回；若已通过 `setPayloadData()` 绑定了有效载荷则调用 `nvtxRangePopPayload()` 带载荷弹出，否则调用普通 `nvtxDomainRangePop()`。',
        'setPayloadData': '成员函数：将内部 `payloadData` 指向当前对象自持的 `&payload`，并填入 `schemaId` 与 `sizeof(PayloadType)`，激活退出时的带载荷弹出路径。',
        'ncclOptionalNvtxPayloadRange': '构造函数族：允许默认无参构造，禁用拷贝构造与移动构造（`= delete`）防止析构重入。',
        'operator': '已显式删除（`= delete`）的拷贝赋值与移动赋值运算符。',
        'payload': '公有成员（模板类型 `PayloadType`，默认零初始化）：直接内嵌在对象中的二进制载荷结构体，由 `NVTX3_RANGE_ADD_PAYLOAD` 宏在函数体中按需填充。',
        'isPushed': '只读查询方法：返回 `pushed` 状态，供 `NVTX3_RANGE_ADD_PAYLOAD` 宏在 NVTX 禁用时跳过后续 Schema 与赋值开销。',
        'pushed': '私有布尔标志（初始 `false`）：指示该区间是否已成功压入 NVTX 栈。',
        'payloadData': '底层 NVTX3 载荷描述块（[[nvtxPayloadData_t]]，初始 `payload` 指针为 `NULL`），一旦被 `setPayloadData()` 填实，析构时就会走 `nvtxRangePopPayload()` 提交结构化数据。',
    },
)


# ==============================================================================
# 第五部分：utils.h — 网络接口匹配、栈式内存池与无锁队列基建（10 个类型）
# ==============================================================================

N[1076] = dict(
    expect='netIf',
    zh='网络接口过滤规则项（前缀 + 可选端口号）',
    brief='`src/include/utils.h` 定义的网卡/接口白名单与黑名单条目，供 `parseStringList()` 解析 [[env:NCCL_SOCKET_IFNAME]]、[[env:NCCL_IB_HCA]] 等逗号分隔配置串，并由 `matchIfList()` 执行前缀与端口匹配！',
    what=(
        '配置 NCCL 时经常会写类似 `NCCL_IB_HCA=mlx5_0:1,mlx5_2:1` 或 `NCCL_SOCKET_IFNAME=eth,bond0` 甚至 `^docker0,lo`（反向排除）这样的规则列表。\n'
        '`parseStringList()` 把逗号分隔的每一项拆成 `prefix`（设备名前缀，最长 63 字符）和可选的 `:port` 端口号（不指定则为 `-1` 表示通配所有端口）放进 `netIf` 数组里，统一服务于 Socket、IB、Bootstrap 等全套网络筛选逻辑。'
    ),
    life='通常在初始化网卡枚举或解析环境变量时在栈上分配数组，解析并筛选完接口列表后释放。',
    m={
        'prefix': '长度为 `64` 的字符数组，保存网卡/接口名称或匹配前缀字符串（如 `"mlx5_0"`、`"eth"`、`"enp"`）。',
        'port': '可选的物理端口号（如 `"mlx5_0:1"` 中的 `1`）；若规则未指定冒号端口，通常置为 `-1` 表示匹配任意端口。',
    },
)

N[1077] = dict(
    expect='ncclThreadSignal',
    zh='线程同步信号对（Mutex + CondVar）',
    brief='`src/include/utils.h` 把一对 `pthread_mutex_t` 和 `pthread_cond_t` 打包成的线程唤醒原语，既可按需内嵌构造，也提供开箱即用的线程局部单例 `ncclThreadSignalLocalInstance` 供 [[ncclIntruQueueMpsc]] 休眠等待！',
    what=(
        '在并发队列 [[ncclIntruQueueMpsc]] 中，当消费者线程发现队列空了且自旋 10 微秒仍无新任务到达时，需要找一把条件变量去睡觉，等生产者入队时把自己叫醒。\n'
        '通过把 `ncclThreadSignalLocalInstance` 做成每个消费者线程独享的 `__thread` 变量并把指针挂到 [[ncclIntruQueueMpsc.waiting]] 上，队列本身完全不需要在构造时预先初始化笨重的条件变量，真正需要休眠时才按需借用消费者自己的信号对！'
    ),
    life='支持静态初始化、动态构造/析构，以及作为 `__thread ncclThreadSignalLocalInstance` 伴随线程存活。',
    m={
        'mutex': 'POSIX 互斥锁（`pthread_mutex_t`），配合 `cond` 保护条件检查与入睡/唤醒之间的时序，避免生产者信号丢失（lost wakeup）。',
        'cond': 'POSIX 条件变量（`pthread_cond_t`），消费者在其上 `pthread_cond_wait()` 挂起，生产者入队发现队列处于 `0x1` 等待态时调用 `pthread_cond_broadcast()` 唤醒。',
    },
)

N[1078] = dict(
    expect='ncclMemoryStack',
    zh='NCCL LIFO 帧式内存分配栈（Arena 分配器）',
    key=True,
    brief='`src/include/utils.h` 实现的超高速栈帧式内存池（Arena），支持 O(1) 指针碰撞分配、按“栈帧（Frame）”一键批量回收，以及超大对象自动外溢托管——广泛用作 [[ncclComm.memPermanent]] 与 [[ncclComm.memScoped]] 的底层内存引擎！',
    what=(
        '在一次集合通信入队、拓扑搜索或核函数规划中，NCCL 可能需要临时创建成百上千个小对象，如果逐个调用系统 `malloc`/`free`，既慢又容易造成堆碎片和漏释放。\n'
        '`ncclMemoryStack` 用类似函数调用栈的“栈帧（[[Frame]]）”思路彻底解决了这个问题：\n'
        '1. **快路径极速分配（`allocate`）**：直接把当前帧的 `bumper` 水位线向上对齐推进 `size` 字节，只需几条 CPU 指令即可返回，零系统调用；\n'
        '2. **慢路径扩容或外溢（`allocateSpilled`）**：当前大块（[[Hunk]]）装不下时，要么串联复用/新申请下一块 Hunk，要么对超大对象单独 `malloc` 并登记到当前帧的 [[Unhunk]] 外溢链表；\n'
        '3. **批量帧回收（`Push`/`Pop`）**：进作用域时 `Push` 拍一张 `topFrame` 快照，出作用域时 `Pop` 一键释放本帧的 `unhunks` 并把 `topFrame` 恢复成快照——整帧里分配的几千个小对象瞬间全部清空，而底层的 Hunk 大块内存还会被保留复用给下一轮，零重复向 OS 申请！\n'
        '注：初始状态自带一个不可弹出的“nil 根帧”，放进根帧的对象直到整个 `ncclMemoryStackDestruct` 才释放（这正是 [[ncclComm.memPermanent]] 的工作原理）。'
    ),
    life='内嵌于 [[ncclComm]]（`memPermanent` / `memScoped`）等核心对象中，初始化时 `Construct`，作用域期间可多层 `Push`/`Pop`，销毁时 `Destruct` 统一释放所有 Hunk 与 Unhunk。',
    m={
        'allocateSpilled': '静态慢路径成员函数：当当前 [[Frame]] 剩余空间不足（`o + size` 越过 `end`）时调用，负责申请/切换新的 [[Hunk]] 内存块或将超大对象挂载为 [[Unhunk]]。',
        'allocate': '静态快路径内联成员函数：对齐推进 `topFrame.bumper` 完成 O(1) 无清零指针碰撞分配（若空间不足则转调 `allocateSpilled`）。',
        'stub': '哨兵头块（[[Hunk]]，初始 `above = nullptr, size = 0`），作为整个反向 Hunk 块链表的固定锚点，免去空指针特判。',
        'topFrame': '当前活跃栈顶帧（[[Frame]]），记录正在消费的 Hunk、当前分配指针 `bumper`、块尾界 `end`、本帧外溢链 `unhunks` 以及指向下层快照帧的 `below`。',
    },
)

N[1079] = dict(
    expect='Hunk',
    zh='ncclMemoryStack 内部：连续大块内存节点（Hunk）',
    brief='[[ncclMemoryStack]] 向操作系统批量申请的连续大块内存头部，通过反向指针 `above` 向上串联成一条块链表，块头部紧随其后的连续字节全部用于 O(1) 指针碰撞切割！',
    what=(
        '为什么指针叫 `above`（向上指）而不是 `below`？因为 `ncclMemoryStackPop()` 弹出栈帧把 `topFrame.hunk` 退回较老的块之后，那些已经向系统申请好的较新 Hunk 并没有立刻 `free` 掉，而是继续顺着 `above` 链挂在上方待命——等下一次再次增长需要新块时，顺着 `above` 就能直接拿来零开销复用，直到整个栈析构才沿 `stub.above` 一网打尽全部 `free`！'
    ),
    life='作为每块大内存的头部存在，首次由 `allocateSpilled()` 分配并接入 `above` 链，直到 `ncclMemoryStackDestruct()` 才释放。',
    m={
        'above': '反向链表指针：指向比当前块更新（位于栈更上方）的下一个 [[Hunk]] 内存块，既用于缓存复用也用于析构遍历释放。',
        'size': '本次向系统申请的整块内存总字节数（包含本 `Hunk` 头部自身的大小）。',
    },
)

N[1080] = dict(
    expect='Unhunk',
    zh='ncclMemoryStack 内部：块外超大对象代理节点（Unhunk）',
    brief='[[ncclMemoryStack]] 为“大到塞不进标准 [[Hunk]]”的超大分配对象创建的代理登记头，挂在当前帧的 [[Frame.unhunks]] 链表上，确保 `ncclMemoryStackPop()` 弹帧时自动 `free(un->obj)` 绝不漏内存！',
    what=(
        '如果某次请求分配的对象非常大，硬塞进通用 Hunk 会导致大量尾部碎片且长期驻留缓存不释放。\n'
        '`allocateSpilled()` 对这类超大对象单独调用系统 `malloc`，再在 Hunk 里划一个极小的 `Unhunk` 代理节点记住它的指针并链入当前帧的 `unhunks`；等本帧 `Pop` 时，遍历这条链表逐一 `free(un->obj)` 立刻把大内存归还给操作系统！'
    ),
    life='在 `allocateSpilled()` 处理超大分配时创建并挂入当前 [[Frame.unhunks]]，在对应帧调用 `ncclMemoryStackPop()`（或整个栈析构）时释放所托管对象。',
    m={
        'next': '单向链表指针，指向同一栈帧内登记的下一个 [[Unhunk]] 块外大对象代理节点。',
        'obj': '指向单独向堆申请的块外大对象实际地址，在 `ncclMemoryStackPop()` 中直接传给 `free(obj)` 释放。',
    },
)

N[1081] = dict(
    expect='Frame',
    zh='ncclMemoryStack 内部：栈帧分配快照（Frame）',
    brief='[[ncclMemoryStack]] 实现多层 `Push`/`Pop` 批量回收的核心快照结构体，记录某一作用域水位线处的当前 Hunk、指针碰撞位置 `bumper..end`、本帧外溢链 `unhunks` 及上一层快照 `below`！',
    what=(
        '调用 `ncclMemoryStackPush(me)` 时非常巧妙：先把当前的 `topFrame` 抄到局部变量 `tmp`，再**直接在栈自己里面**分配一块 `sizeof(Frame)` 空间保存这份 `tmp` 快照，然后把 `topFrame.below` 指向这份快照、并清空 `topFrame.unhunks`。\n'
        '调用 `ncclMemoryStackPop(me)` 时，先释放本帧的 `unhunks`，再执行一行 `me->topFrame = *me->topFrame.below;` 结构体拷贝，水位线瞬间倒流回 Push 之前的状态——连刚才那份快照自身占的字节也一并收回了！'
    ),
    life='最顶层常驻于 [[ncclMemoryStack.topFrame]]；每次 `Push` 会在栈内存中保存一份历史快照直到配对 `Pop`。',
    m={
        'hunk': '当前正在切分使用的栈顶非空 [[Hunk]] 块指针。',
        'bumper': '指针碰撞分配游标（`uintptr_t`）：指向当前 `hunk` 中下一个可分配字节的地址，每次分配向前推进。',
        'end': '当前 `hunk` 块的末尾边界地址（`uintptr_t`），分配对齐后若越过 `end` 即触发 `allocateSpilled()`。',
        'unhunks': '本栈帧内通过单独 `malloc` 托管的块外大对象 [[Unhunk]] 单向链表头指针，弹帧时逐一 `free`。',
        'below': '指向外层（上一级 `Push` 时保存的）父级 [[Frame]] 快照指针；最底层的 nil 根帧此字段为 `nullptr`。',
    },
)

N[1082] = dict(
    expect='ncclMemoryPool',
    zh='定长同类对象空闲链表内存池',
    key=True,
    brief='`src/include/utils.h` 实现的极简 O(1) 定长对象复用池，底层内存由一个 [[ncclMemoryStack]] 支撑，广泛用于 [[ncclKernelPlanner]] 中反复创建/归还 [[ncclTaskColl]]、[[ncclTaskP2p]] 与 [[ncclKernelPlan]]！',
    what=(
        '栈式分配器 [[ncclMemoryStack]] 擅长按作用域批量释放，但如果有大量同类型对象需要乱序释放、反复复用（例如每个 `ncclKernelPlan` 执行完后在回调里异步回收），就需要 `ncclMemoryPool`。\n'
        '它把归还的对象直接原地重解释成 [[Cell]] 节点挂进空闲单链表：`Alloc` 时若池非空直接 O(1) 从 `head` 摘一个清零复用，池空时才从后备 `backing`（[[ncclMemoryStack]]）里新切一块；同时维护 `tail` 指针让 `ncclMemoryPoolTakeAll()` 能在 O(1) 时间内把另一个池子的全部空闲对象整条拼接过来！\n'
        '硬约束：同一个池子只能存放相同 `(sizeof(T), alignof(T))` 的对象，且绝不可在后备 `ncclMemoryStack` 释放底层内存后继续使用。'
    ),
    life='通常值内嵌在 [[ncclKernelPlanner]] 等长生命周期对象中，底层内存随配套 [[ncclMemoryStack]] 一并销毁。',
    m={
        'head': '空闲对象单向链表头指针（指向首个 [[Cell]]）；为 `nullptr` 时表示池空，下次分配需向后备 [[ncclMemoryStack]] 申请新内存。',
        'tail': '空闲对象链表尾指针（仅当 `head != nullptr` 时有效），专门用来支持 `ncclMemoryPoolTakeAll()` 在 O(1) 时间内整链合并两个对象池。',
    },
)

N[1083] = dict(
    expect='Cell',
    zh='ncclMemoryPool 内部：原地复用空闲链表节点（Cell）',
    brief='[[ncclMemoryPool]] 借用“已释放对象的头部 8 字节”直接充当链表节点的侵入式空闲单元，实现零额外元数据开销的对象回收！',
    what=(
        '当一个对象被 `ncclMemoryPoolFree(me, obj)` 归还给对象池时，它里面的业务数据已经没用了——池子直接把这块内存 `reinterpret_cast` 成一个 `Cell`（只占一个指针大小），用 `cell->next` 把它串进空闲链表；下次 `ncclMemoryPoolAlloc()` 把它拿出去之前再 `memset(cell, 0, sizeof(T))` 擦干净交还给调用方，一字节多余内存都不浪费！'
    ),
    life='仅在对象处于“已归还空闲池中”的休眠状态时覆盖对象内存首部存在。',
    m={
        'next': '指向空闲链表中的下一个 [[Cell]] 空闲块（尾节点为 `nullptr`）。',
    },
)

N[1084] = dict(
    expect='ncclIntruQueue',
    zh='NCCL 通用零分配侵入式单向 FIFO 队列模板',
    key=True,
    brief='`src/include/utils.h` 定义的侵入式队列模板 `ncclIntruQueue[T, &T::next]`，不额外分配节点外壳，直接用元素自身指定的成员指针串联成 O(1) 首尾队列，是 NCCL 源码中使用频率最高的基础容器！',
    what=(
        '在 NCCL 里几乎每个核心调度结构（[[ncclComm]]、[[ncclKernelPlanner]]、[[ncclKernelPlan]]、[[ncclProxyState]] 等）都在大量使用 `ncclIntruQueue`。\n'
        '为什么不用 `std::queue`？因为 `ncclIntruQueue` 有三大杀手级优势：\n'
        '1. **零堆分配**：节点本身就是业务对象，入队出队只改两个指针，绝不触发 `new`/`delete`；\n'
        '2. **一物多链**：通过第二个非类型模板参数 `T *T::*next` 指定不同链接字段（如 `&Foo::next1`、`&Foo::next2`），同一个对象可以同时挂在多条队列里互不干扰；\n'
        '3. **O(1) 整链迁移**：支持 `Enqueue`（尾插）、`EnqueueFront`（头插）、`Dequeue`/`TryDequeue`（头出）、`Delete`（按指针删）以及 O(1) 的 `Transfer`（整队转移拼接）！'
    ),
    life='直接值内嵌在各模块控制器结构中，通过 `ncclIntruQueueConstruct()` 置空初始化，不拥有元素内存所有权。',
    m={
        'head': '指向队头元素 `T*`（空队列为 `nullptr`），所有出队和顺序遍历从此处开始。',
        'tail': '指向队尾元素 `T*`（空队列为 `nullptr`），所有尾插和整链转移直接接在其 `next` 之后实现 O(1) 操作。',
    },
)

N[1085] = dict(
    expect='ncclIntruQueueMpsc',
    zh='无锁多生产者单消费者侵入式队列模板（支持自旋后休眠）',
    key=True,
    brief='`src/include/utils.h` 实现的高性能无锁 MPSC（Multi-Producer Single-Consumer）队列模板：多个线程可无锁并发 `Enqueue`，单个消费者可批量 `DequeueAll`，空队时先自旋 10 微秒再借 [[ncclThreadSignal]] 休眠，且支持“废弃（Abandon）”状态通知！',
    what=(
        '这是 `utils.h` 中最精妙的并发数据结构，广泛用于跨线程投递异步工作项（如主线程向后台回调/服务线程提交任务）。\n'
        '它的核心巧思在于**复用 `tail` 整数指针的低 3 个非法地址值编码队列状态**（因为真实对象指针至少按字节/字对齐，地址不可能等于 0、1、2）：\n'
        '- `tail == 0x0`：队列为空且无人休眠；\n'
        '- `tail == 0x1`：队列为空且消费者正拿着 `waiting`（[[ncclThreadSignal]]）在 `pthread_cond_wait` 休眠——生产者通过原子 `exchange` 看到 `0x1` 时，立刻加解锁并 `pthread_cond_broadcast` 叫醒消费者；\n'
        '- `tail == 0x2`：队列已被消费者调用 `Abandon()` 废弃——此时生产者依然会把元素安全入队，但函数返回 `false` 提醒调用方“原消费者已经下班了，请你自己另行处理这批任务”！\n'
        '- `tail` 大于 `0x2`：正常的队尾节点指针 `T*`！\n'
        '消费者在 `DequeueAll(waitSome=true)` 时还会先用 `clockNano()` 忙等自旋 **10 微秒**，扛住高频微突发的极低延迟需求；超过 10 微秒还没活干才切入条件变量睡眠省 CPU！'
    ),
    life='内嵌于跨线程通信通道中，由 `ncclIntruQueueMpscConstruct()` 初始化，退出前可调用 `ncclIntruQueueMpscAbandon()` 安全摘空并置废弃态。',
    m={
        'head': '队头元素指针 `T*`（空队时为 `nullptr`），由首个入队的生产者原子写入，由唯一消费者在 `DequeueAll` 时批量摘走并重置为 `nullptr`。',
        'tail': '以 `uintptr_t` 存储的原子队尾指针兼状态机：`0x0` 表示空、`0x1` 表示消费者正在休眠等待、`0x2` 表示队列已废弃（abandoned），其余值即当前队尾对象指针 `T*`。',
        'waiting': '指向当前正在休眠等待的消费者线程信号对（[[ncclThreadSignal]]，通常指向消费者线程局部的 `ncclThreadSignalLocalInstance`）；生产者看到 `tail == 0x1` 后借此安全唤醒消费者。',
    },
)
