# -*- coding: utf-8 -*-
"""b13_device_api：第 15 章（设备端通信 API、对称内存运行时 dev_runtime 与对称集合核函数 sym_kernels，70 个类型、295 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/dev_runtime.h、src/dev_runtime.cc、src/include/sym_kernels.h、
src/device/symmetric/primitives.cuh 与 src/include/nccl_device/*.h、impl/*.h 等 19 个文件）核实编写。"""

CHAPTER_INTRO = {
    'C15': (
        '如果说第 7–8 章（C07/C08）是 NCCL 传统的“Host 下单 + Proxy 协助 + 通用环形/树形通道搬运”模式，'
        '那么本章（共 70 个类型、横跨 19 个源码文件）揭开的则是 NCCL 2.28 引入的全新一代架构——'
        '**对称内存（Symmetric Memory）与设备端通信 API（Device API / `nccl_device`）以及构建在其上的对称集合核函数（`sym_kernels`）**！\n\n'
        '传统 NCCL 集合通信需要经过 [[ncclKernelPlanner]]、[[ncclDevChannel]]、中间环形缓冲区拷贝和复杂的连接建链；'
        '而当用户先通过第 14 章的内存注册路径（`ncclCommWindowRegister`，受 [[env:NCCL_WIN_ENABLE]] / [[env:NCCL_WIN_STRIDE]] 控制）把各卡显存注册为**对称窗口（Symmetric Window）**后，'
        '每张 GPU 就能在自己的虚拟地址空间里直接以**固定步长偏移**算出所有同节点/NVLink 域邻居（**LSA Team**，Load-Store Accessible）的显存地址以及 NVSwitch 多播地址（Multimem），'
        '从而让 GPU 核函数直接单边 Load/Store 或多播完成 AllReduce / AllGather / ReduceScatter，**彻底省去中间环形缓冲拷贝、把小中消息延迟压到极限**！\n\n'
        '建议按 **6 个层次** 从 Host 准备一路读到 GPU 对称核函数执行：\n\n'
        '1. **第一层：Host 侧对称内存运行时（`dev_runtime.h` / `dev_runtime.cc`，8 个类型）**\n'
        '   - 挂在 [[ncclComm]] 里的 **[[ncclDevrState]]** 是总管家：负责识别本机可直连的 LSA 邻居集合（`lsaRankList`）、在虚拟地址空间中划出一整块连续的平铺地址区间 `lsaFlatBase`（总长 `lsaSize * bigSize`，每张卡占 `bigSize` 字节），并通过 `cuMemMap` 把所有 LSA 邻居的物理内存句柄（[[ncclDevrMemory]]）按相同 `bigOffset` 映射进去！\n'
        '   - 用户每次注册窗口都会生成一个 **[[ncclDevrWindow]]**（挂在有序表 [[ncclDevrWindowSorted]] 中便于 Host 二分查找）并在显存中写入对应的 **[[ncclWindow_vidmem]]**；组内批量注册与创建设备通信器则由 [[ncclDevrRegTask]] / [[ncclDevrCommCreateTask]] 排队协作完成。\n'
        '2. **第二层：设备端通信器、Team 拓扑与对称指针（`nccl_device/core.h`、`comm__types.h`、`core__types.h`、`ptr.h`，13 个类型）**\n'
        '   - 用 **[[ncclTeam]]**（`nRanks / rank / stride`）优雅统一全部通信子集：World（全局）、LSA（机内 NVLink 直连域）、Rail（跨机同卡号轨道），并配 3 个编译期标签 `ncclTeamTagWorld` / `Lsa` / `Rail`；\n'
        '   - 用户通过 **[[ncclDevCommRequirements]]**（串联 [[ncclDevResourceRequirements]] 与 [[ncclTeamRequirements]]）一次性申请片上多播句柄、栅栏槽、LL-A2A 槽和第 16 章 GIN 网络上下文，换回可按值直接塞进 GPU 常量内存的 **[[ncclDevComm]]**；\n'
        '   - GPU 核函数拿到 **[[ncclWindow_vidmem]]** 与强类型智能指针 **[[ncclSymPtr]]** 后，只需一条 `lsaFlatBase + peer * stride4G * 4GB + offset` 算术指令（无需查表！），瞬间拿到任意邻居显存指针或 [[ncclMultimemHandle]] 多播指针！\n'
        '3. **第三层：GPU 协作线程组与设备端无异常工具库（`coop.h`、`utility.h`，20 个类型）**\n'
        '   - **[[ncclCoopTile]]**（含单线程 `ncclCoopThread`、单 Warp `ncclCoopWarp`）、**[[ncclCoopLanes]]**、**[[ncclCoopWarpSpan]]**、**[[ncclCoopCta]]** 提供轻量版 CUDA Cooperative Groups 抽象，统一 `thread_rank()` / `size()` / `sync()` 与 Warp 内广播；\n'
        '   - `utility.h` 提供了 4GB 高位直加（`add4G`）、按对齐粒度走 `__ldg` 常量缓存读取的 `loadConst()`，以及专为 CUDA 设备端打造的零拷贝延迟构造 **[[Optional]]**（配合 [[IntSeq]] / [[Present]] / [[Absent]]）。\n'
        '4. **第四层：设备端同步栅栏与低延迟全对全引擎（`lsa_barrier.h`、`gin_barrier__types.h`、`barrier.h`、`ll_a2a.h`，14 个类型）**\n'
        '   - **[[ncclLsaBarrierSession]]**：机内 LSA 跨卡栅栏，支持单播逐邻居写 `epoch` 与 Hopper+ NVSwitch `multimem.red.release.sys.add.u32` 一条指令多播到达；\n'
        '   - **[[ncclGinBarrierSession_internal]]** / **[[ncclGinBarrierHandle]]**：跨机 Rail 轨道栅栏（由第 16 章 GIN 信号驱动）；\n'
        '   - **[[ncclBarrierSession]]**：两级层次化全局栅栏——先内层 LSA 汇聚再外层 GIN 跨机同步，大幅减少跨机网络包！\n'
        '   - **[[ncclLLA2ASession]]**：面向对称内存的双缓冲低延迟全对全（Low-Latency All-to-All）引擎，借鉴 C07 LL 协议把 8 字节数据与 32 位 `epoch` 标志打包进 16 字节 `uint4` 原子收发，支持 Multimem 多播广播与 `recvReduce` 边收边归约！\n'
        '5. **第五层：设备端网络卸载统一句柄（`net_device.h`，2 个类型）**\n'
        '   - **[[ncclNetDeviceType]]** 与 **[[ncclNetDeviceHandle_v7_t]]** 统一描述网卡卸载模式——向上承接 C07 网卡硬件解包（`UNPACK`），向下打通第 16 章 GPU 发起网络（`GIN_PROXY` / `GIN_GDAKI`）。\n'
        '6. **第六层：对称集合通信核函数（`sym_kernels.h`、`device/symmetric/primitives.cuh`，13 个类型）**\n'
        '   - **[[ncclSymkKernelId]]**（受 [[env:NCCL_SYM_KERNEL]] 与 [[env:NCCL_SYM_CTAS]] 控制）定义了 12 种极致优化的对称集合核函数（涵盖 `LL` / `LLMC` / `LD` / `ST` / `LDMC` / `STMC` 及跨机 `RSxNet_ARxMC_AGxNet`）；\n'
        '   - Host 把多个融合任务打进 4KB 常量参数包 **[[ncclSymkDevWorkArgs4K]]**（内含 [[ncclSymkDevWorkArgs]]、按 16 位定点分数切分的 [[ncclSymkChannelWorkRange]] 与 [[ncclSymkDevWork]]）按值传进核函数；GPU 侧由 **[[ncclSymkArgsHandler]]** 算出本 CTA 负责的切片，并借 **[[ncclSymkAccumType]]** 将 FP16/BF16/FP8 本地求和自动升格为 FP32 累加，再无缝复用 C08 的 [[BytePack]]、[[Apply_Reduce]] 与 [[Apply_LoadMultimem]] 完成极限吞吐计算！\n\n'
        '**建议阅读顺序：** [[ncclDevrState]] / [[ncclDevrWindow]] / [[ncclDevrMemory]] → [[ncclWindow_vidmem]] / [[ncclDevComm]] / [[ncclTeam]] / [[ncclSymPtr]] → [[ncclDevCommRequirements]] → [[ncclCoopCta]] / [[ncclCoopWarpSpan]] → [[ncclLsaBarrierSession]] / [[ncclBarrierSession]] / [[ncclLLA2ASession]] → [[ncclSymkKernelId]] / [[ncclSymkDevWork]] / [[ncclSymkDevWorkArgs]] / [[ncclSymkArgsHandler]]。'
    ),
}

COMMON = {}

N = {}


def _ll_a2a_union(tid, loc, fn_name, val_key, desc):
    N[tid] = dict(
        expect=f'匿名联合体@{loc}',
        zh=f'LL-A2A {fn_name} 8 字节载荷切分联合体',
        brief=f'`ncclLLA2ASession::{fn_name}()` 内部局部匿名联合体，把任意类型 `T` 按 8 字节（一对 32 位词）切片，以便与 32 位 `epoch` 标志交错打包成 16 字节 `uint4`。',
        what=(
            f'{desc}\n\n'
            '在 [[ncclLLA2ASession]] 的低延迟协议里，每个 16 字节 `uint4` 槽位都采用与 C07 LL 协议相同的“数据-标志交错”布局：`{data_lo, epoch, data_hi, epoch}`。'
            '这样只需一条 128 位 `st.volatile.v4.u32` / `ld.volatile.v4.u32` 就能把 8 字节有效数据连同双份 `epoch` 版本戳原子送达对端，接收端自旋检查 `.y == epoch && .w == epoch` 即可零栅栏确认整包落盘！'
        ),
        life=f'作为 `ncclLLA2ASession::{fn_name}()` 内联函数的局部寄存器联合体存在。',
        m={
            val_key: '原始强类型载荷视图（模板类型 `T`），接收待发送的数据或输出重组还原后的数据。',
            'u32': '二维 32 位无符号整数视图（`uint32_t[divUp(sizeof(T), 8)][2]`），每行对应 8 字节数据拆出的低 32 位（`[u][0]`）与高 32 位（`[u][1]`）。',
        },
    )


def _load_const_union(tid, loc, align_bytes, part_type, part_desc):
    N[tid] = dict(
        expect=f'匿名联合体@{loc}',
        zh=f'loadConst {align_bytes} 字节对齐只读缓存拼包联合体',
        brief=f'`nccl::utility::loadConst()` 在 `alignof(T)` 为 {align_bytes} 字节分支使用的局部联合体，逐个通过 `__ldg()` 纹理/常量只读缓存读取 `{part_type}` 并拼回目标对象 `T`。',
        what=(
            f'GPU 上读取只读元数据（如 [[ncclWindow_vidmem]] 字段、[[ncclDevCommWindowTable]] 表项）时，走只读数据缓存指令 `__ldg()` 比普通全局访存延迟更低且不污染 L1 数据缓存。'
            f'`loadConst()` 在编译期按 `alignof(T)` 选择最大安全对齐宽度——本分支按 {align_bytes} 字节（`{part_type}`，{part_desc}）循环调用 `__ldg()` 填满 `part[]`，再借同址的 `ret` 零拷贝返回完整的 `T`！'
        ),
        life='仅在 `loadConst()` 编译期选中的对齐分支内作为局部寄存器变量存在。',
        m={
            'part': f'按 {align_bytes} 字节对齐切分的只读加载缓冲数组（`{part_type}[...]`），每项由一次 `__ldg()` 填满。',
            'ret': '最终还原的目标对象视图（模板类型 `T`），与 `part` 共享寄存器位，直接返回给调用方。',
        },
    )


def _symk_accum_spec(tid, expect, ctype, desc):
    N[tid] = dict(
        expect=expect,
        zh=f'对称核函数 FP32 累加器升精度特化（{ctype}）',
        brief=f'[[ncclSymkAccumType]] 针对非 NVLS 路径下 `{ctype}` 求和（[[FuncSum]]）的全特化，将寄存器中间累加类型升格为 `float`！',
        what=(
            f'在节点内多卡（如 8 卡）直接 Load 并累加 `{ctype}`（{desc}）时，如果直接用原始低精度类型一路相加，舍入误差与溢出风险会明显累积；'
            '而在对称核函数的本地寄存器累加路径（`nvls == false`）中，把从各卡读进来的低精度数据包先经 C08 [[Apply_Cast]] 转成 `float` 累加，最后写回时再转回原始类型，'
            '既大幅提升数值精度，又几乎不增加显存/NVLink 带宽开销！'
        ),
        life='纯编译期类型萃取特化，在对称 AllReduce / ReduceScatter 核函数模板中静态决定寄存器累加器类型。',
        m={
            'Type': '累加器类型别名（`using Type = float`），指示核函数在本地寄存器归约时采用 32 位单精度浮点累加。',
        },
    )


# ==============================================================================
# 第一部分：Host 侧对称内存运行时（src/include/dev_runtime.h & src/dev_runtime.cc，8 个类型）
# ==============================================================================

N[254] = dict(
    expect='ncclDevrMemory',
    zh='对称运行时物理内存块记录',
    brief='Host 侧描述一块已映射到 LSA 平铺地址空间的底层 CUDA 物理显存分配（`CUmemGenericAllocationHandle`），支持被多个 [[ncclDevrWindow]] 共享并引用计数。',
    what=(
        '当用户把一块通过 `ncclMemAlloc` / `cuMemCreate` 分配的显存注册为对称窗口时，同一个底层物理内存分配句柄（`CUmemGenericAllocationHandle`）可能被用户的多个切片窗口共同引用。\n\n'
        '`ncclDevrMemory` 在 [[ncclDevrState.memHead]] 链表里为每一块底层物理内存建立唯一档案：\n'
        '1. 用 `refCount` 跟踪当前有多少个 [[ncclDevrWindow]] 指向它；\n'
        '2. 记录它在对称大虚拟地址空间（`bigSpace`）里分到的统一偏移 `bigOffset`——**LSA 组内所有 GPU 都按这个相同的 `bigOffset` 把彼此的物理内存映射到自己的 `lsaFlatBase + r * bigSize + bigOffset`**；\n'
        '3. 若启用了跨机 GIN（第 16 章），还顺带保存每个 GIN 上下文注册好的 Host/Device 侧网卡内存窗口 `ginHostWins[]` / `ginDevWins[]`。'
    ),
    life='在 `ncclDevrWindowRegisterInGroup()` 首次遇到某物理 `CUmemGenericAllocationHandle` 时创建并挂入 [[ncclDevrState.memHead]]；引用计数降为 0 时解映射并释放。',
    m={
        'refCount': '引用计数（`int`），记录当前有多少个注册窗口 [[ncclDevrWindow]] 正在使用这块底层物理内存。',
        'next': '链表指针（[[ncclDevrMemory]]*），串入 [[ncclDevrState.memHead]] 单链表。',
        'memHandle': 'CUDA 虚拟内存管理底层物理分配句柄（`CUmemGenericAllocationHandle`），是跨进程/跨卡导出与 `cuMemMap` 的核心凭证。',
        'primaryAddr': '首次映射该物理块时的主虚拟地址提示（`void*`），用于地址比对与管理。',
        'size': '这块物理显存的总字节大小（`size_t`，按 `devrState.granularity` 对齐）。',
        'bigOffset': '在对称大虚拟地址空间 `bigSpace` 内分配到的统一字节偏移（`size_t`）；LSA 域内任意邻居 `r` 的这块内存都映射在 `lsaFlatBase + r * bigSize + bigOffset`！',
        'ginHostWins': '长度为 `NCCL_GIN_MAX_CONTEXTS` 的 Host 侧 GIN 窗口注册句柄数组（`void*`），用于在销毁或解注册时注销网卡 RDMA MR。',
        'ginDevWins': '长度为 `NCCL_GIN_MAX_CONTEXTS` 的设备侧 GIN 窗口句柄数组（`ncclGinWindow_t`），会同步拷贝进 [[ncclWindow_vidmem.ginWins]] 供 GPU 直接发起跨机 RDMA Put/Signal。',
    },
)

N[255] = dict(
    expect='ncclDevrWindowSorted',
    zh='对称窗口有序二分查找项',
    brief='[[ncclDevrState.winSorted]] 有序数组中的单个元素，按用户虚拟地址 `userAddr` 升序排列，用于 Host 侧 O(log N) 快速反查任意用户指针所属的 [[ncclDevrWindow]]。',
    what=(
        '当用户发起一次普通的 `ncclAllReduce(sendbuf, recvbuf, ...)` 时，NCCL 的入队规划器（第 4 章 [[ncclKernelPlanner]]）需要快速判断：`sendbuf` 和 `recvbuf` 是不是已经注册过的对称窗口？'
        '如果是，就能直接切到极速的对称集合核函数（`sym_kernels`）！\n\n'
        '为了避免每次集合通信都线性遍历所有窗口，[[ncclDevrState]] 维护了一个按 `userAddr` 排好序的 `ncclDevrWindowSorted` 数组，'
        '供 `ncclDevrFindWindow()` 用 `listFindSortedLub()` 二分查出落入 `[userAddr, userAddr + size)` 区间的窗口描述符。'
    ),
    life='随窗口注册/注销动态插入或移除自 [[ncclDevrState.winSorted]] 数组，在 `ncclDevrFinalize()` 中释放。',
    m={
        'userAddr': '用户原始显存指针的整型地址值（`uintptr_t`），作为有序数组的排序与二分查找主键。',
        'size': '该对称窗口覆盖的字节长度（`size_t`），配合 `userAddr` 判断任意偏移指针是否落在窗口内。',
        'win': '指向对应完整 Host 侧窗口描述符 [[ncclDevrWindow]] 的指针。',
    },
)

N[256] = dict(
    expect='ncclDevrTeam',
    zh='Host 侧对称 Team 与多播资源节点',
    brief='挂在 [[ncclDevrState.teamHead]] 上的 Team 管理节点，记录某子集 [[ncclTeam]] 及其对应的 NVSwitch 多播对象（`mcHandle` / `mcBasePtr`）。',
    what=(
        '用户可以为不同的 [[ncclTeam]]（例如整个 LSA 域，或 LSA 内的某几个子卡分组）请求开启 NVSwitch 硬件多播（Multimem）。'
        '`ncclDevrTeam` 在 Host 侧缓存每个已建好团队的多播物理句柄 `mcHandle`、映射后的多播虚拟地址基址 `mcBasePtr`（大小覆盖整个 `bigSize`）以及展开的全局 Rank 列表 `worldRankList[]`；'
        '当有新对称内存注册时，运行时会遍历 `teamHead` 把新内存同时绑定（`cuMulticastBindMem`）进每个开启了多播的 Team！'
    ),
    life='在 `ncclDevCommCreate` 处理 [[ncclTeamRequirements]] 或初始化默认 LSA 多播时创建并挂入 [[ncclDevrState.teamHead]]，在 `symTeamDestroyAll()` 中统一解绑并销毁。',
    m={
        'next': '链表指针（[[ncclDevrTeam]]*），串入 [[ncclDevrState.teamHead]]。',
        'team': '该节点对应的逻辑通信组三元组（[[ncclTeam]]：`nRanks / rank / stride`）。',
        'mcHandle': 'CUDA 多播对象句柄（`CUmemGenericAllocationHandle`，由 `cuMulticastCreate` 创建并经跨进程导出导入共享），未启用多播时为 0。',
        'mcBasePtr': '多播虚拟地址空间基指针（`void*`），会直接填入 [[ncclMultimemHandle.mcBasePtr]] 交给 GPU 核函数做 `multimem` 读写。',
        'worldRankList': '柔性数组成员（`int[]`），展开保存该 Team 中每个成员对应的通信域全局 World Rank，便于 Host 侧 Bootstrap 集合建链。',
    },
)

N[257] = dict(
    expect='Message',
    zh='LSA 物理内存句柄交换消息联合体',
    brief='`symMemoryMapLsaTeam()` 内部的局部联合体，用于通过 Bootstrap `AllGather` 在 LSA 邻居间交换共享物理显存的句柄（POSIX FD 模式传本地句柄，Fabric 模式传 64 字节跨机/MNNVL 句柄）。',
    what=(
        '为了让同 LSA 域的每张 GPU 都能把邻居的显存映射进自己的 `lsaFlatBase`，`symMemoryMapLsaTeam()` 先收集各卡的 `Message` 做一次组内 `bootstrapIntraNodeAllGather`：\n'
        '- 当平台走 `CU_MEM_HANDLE_TYPE_POSIX_FILE_DESCRIPTOR` 时，先广播自己的 `memHandle`，随后接收方再经第 10 章 Proxy UDS（`ncclProxyClientGetFdBlocking`）把真正的 Linux 文件描述符传过来导入；\n'
        '- 当平台支持 **NVLink Fabric Handle**（多节点 NVLink / GB200 NVL72 等 MNNVL 场景）时，直接用 `cuMemExportToShareableHandle` 导出 `fabricHandle` 随 Bootstrap 一步到位广播导入！'
    ),
    life='仅在 `symMemoryMapLsaTeam()` 执行期间按 `lsaSize` 个元素临时分配，交换与映射完毕后立即释放。',
    m={
        'memHandle': 'POSIX FD 模式下传递的源端 `CUmemGenericAllocationHandle` 句柄，供对端向源端 Proxy 换取可导入的 FD。',
        'fabricHandle': 'Fabric 句柄模式下直接导出的 `CUmemFabricHandle` 共享凭证，对端可直接调用 `cuMemImportFromShareableHandle` 完成映射。',
    },
)

N[536] = dict(
    expect='ncclDevrWindow',
    zh='Host 侧对称内存窗口描述符',
    key=True,
    brief='记录一次 `ncclCommWindowRegister` 注册的完整 Host 侧信息，把用户显存指针 `userPtr`、底层物理块 [[ncclDevrMemory]]、大 VA 偏移 `bigOffset` 和 GPU 侧句柄 [[ncclWindow_vidmem]] 串成一体。',
    what=(
        '对称窗口（Window）是 NCCL 设备端 API 与对称核函数的入场券！用户在 Host 调用 `ncclCommWindowRegister(comm, ptr, size, &win, flags)` 后：\n'
        '1. 运行时把 `ptr` 对应的物理分配记录为 [[ncclDevrMemory]] 并映射到全 LSA 成员的 `lsaFlatBase`；\n'
        '2. 为本次注册创建 `ncclDevrWindow`，记下 `userPtr`、`size`、在 `bigSpace` 里的精确偏移 `bigOffset`（物理块偏移加上窗口在物理块内的子偏移）以及 `winFlags`；\n'
        '3. 通过影子池（`shadows`）在显存分配并填充对应的 [[ncclWindow_vidmem]]（即返回给用户的 `ncclWindow_t` 句柄），同时登记进 GPU 侧 [[ncclDevCommWindowTable]] 以便设备端反查！'
    ),
    life='由 `ncclDevrWindowRegisterInGroup()` 创建，在用户调用 `ncclCommWindowDeregister()` 或通信器销毁时释放。',
    m={
        'memory': '指向承载本窗口数据的底层物理内存块记录（[[ncclDevrMemory]]*）。',
        'userPtr': '用户传入的原始显存起始虚拟地址（`void*`）。',
        'size': '本对称窗口覆盖的有效字节大小（`size_t`）。',
        'bigOffset': '本窗口起始位置在对称大虚拟地址空间 `bigSpace` 中的字节偏移（`size_t`），所有 LSA 邻居对同一对称窗口拥有完全一致的 `bigOffset`。',
        'winFlags': '窗口注册标志位（`int`，如 `NCCL_WIN_COLL_SYMMETRIC` 等），控制窗口属性与优化策略。',
        'localRegHandle': '若同时进行了常规本地缓冲注册（第 14 章），保存对应的本地注册句柄（`void*`），用于注销时配套清理。',
        'vidmem': '指向显存中对应的设备侧窗口结构（[[ncclWindow_vidmem]]*，对外类型即 `ncclWindow_t`），GPU 核函数通过它直接算邻居与多播指针！',
    },
)

N[537] = dict(
    expect='ncclDevrRegTask',
    zh='组内延迟对称窗口注册任务节点',
    brief='挂在 [[ncclDevrState.regTaskQueue]] 上的任务节点，用于在 `ncclGroupStart` / `ncclGroupEnd` 之间暂存窗口注册请求，待 `ncclGroupEnd` 统一并发执行集体建链！',
    what=(
        '对称窗口注册本身是一个**跨卡集体操作**（所有 Rank 必须交换物理内存句柄并同步映射）。'
        '为了允许用户在单进程多线程或单线程多卡（Group 调用）中安全地连续调用多次 `ncclCommWindowRegister` 而不发生死锁，'
        'NCCL 先把每次调用参数打包成 `ncclDevrRegTask` 入队到 [[ncclDevrState.regTaskQueue]]，等到 `ncclGroupEnd` 时再跨所有本地通信器统一推进！'
    ),
    life='在 `ncclDevrWindowRegisterInGroup()` 入队，在 `ncclGroupEnd` 批处理执行完成或 `ncclDevrFinalize()` 清理时释放。',
    m={
        'next': '侵入式链表指针（[[ncclDevrRegTask]]*），用于挂入 [[ncclDevrState.regTaskQueue]]。',
        'userPtr': '待注册的用户显存起始指针（`void*`）。',
        'userSize': '待注册的用户显存字节长度（`size_t`）。',
        'winFlags': '用户传入的窗口标志位（`int`）。',
        'outWinDev': '回写输出指针（`ncclWindow_t*`，指向用户的窗口句柄变量），注册完成后把新生成的 [[ncclWindow_vidmem]] 地址写回此处。',
    },
)

N[538] = dict(
    expect='ncclDevrCommCreateTask',
    zh='组内延迟设备通信器创建任务节点',
    brief='挂在 [[ncclDevrState.commCreateTaskQueue]] 上的任务节点，用于在 `ncclGroupStart/End` 期间暂存 `ncclDevCommCreate` 请求并统一集体创建 [[ncclDevComm]]。',
    what=(
        '与窗口注册同理，`ncclDevCommCreate` 需要分配并集体映射对称资源缓冲（用于 Barrier/LL-A2A）、创建多播团队以及初始化 GIN 信号池，必须全通信域集体协作。'
        '在 Group 模式下先封装为 `ncclDevrCommCreateTask` 排队，待 `ncclGroupEnd` 时统一执行 `ncclDevrCommCreateInternal()`。'
    ),
    life='在 Group 模式下调用 `ncclDevCommCreate` 时分配入队，执行完成后连同需求拷贝一并释放。',
    m={
        'next': '侵入式链表指针（[[ncclDevrCommCreateTask]]*），用于挂入 [[ncclDevrState.commCreateTaskQueue]]。',
        'reqs': '指向用户提交（或深拷贝）的设备通信器资源需求结构（[[ncclDevCommRequirements]]*）。',
        'outDevComm': '指向调用方提供的输出结构体（[[ncclDevComm]]*），创建完毕后写入完整的设备通信器内容。',
    },
)

N[539] = dict(
    expect='ncclDevrState',
    zh='通信器级对称运行时总状态',
    key=True,
    brief='内嵌在 [[ncclComm]]（`comm->devrState`）中的对称内存与设备 API 运行时总控台，掌管 LSA 域识别、平铺大虚拟地址空间、窗口表、多播团队与影子显存池！',
    what=(
        '这是第 2 章核心通信器 [[ncclComm]] 通往新一代对称通信世界的总入口（按需在首次窗口注册或设备通信器创建时由 `ncclDevrInitOnce()` 惰性初始化）：\n\n'
        '1. **LSA 域（Load-Store Accessible）判定**：计算全集群节点规模的最大公约数，保证每个 LSA 子集拥有相同大小 `lsaSize` 且全局 Rank 连续（否则退化为仅含自身 1 卡），这样 GPU 端才可以用简单加减乘法直接换算邻居 Rank！\n'
        '2. **超级平铺虚拟地址空间（Flat VA）**：先决定每卡逻辑虚拟空间步长 `bigSize`（默认取所有卡中最大显存容量并向上按 4GB 对齐，或由 [[env:NCCL_WIN_STRIDE]] 显式指定），再用 `cuMemAddressReserve` 一次性预留 `lsaSize * bigSize` 连续 VA 记作 `lsaFlatBase`！从此第 `r` 号 LSA 邻居在偏移 `bigOffset` 处的地址永远就是 `lsaFlatBase + r * bigSize + bigOffset`！\n'
        '3. **元数据管理与 GPU 同步**：用 `bigSpace` 分配不重叠的 `bigOffset`，用 `shadows` 影子池实现 Host/Device 双份镜像与异步拷贝，把窗口映射同步到 GPU 侧的 [[ncclDevCommWindowTable]]！'
    ),
    life='内嵌在 [[ncclComm]] 中，首次用到对称特性时由 `ncclDevrInitOnce()` 初始化，在通信器销毁阶段由 `ncclDevrFinalize()` 全部解映射释放。',
    analogy='就像给机内 8 张 GPU 修了一栋 8 层高的标准公寓楼（`lsaFlatBase`）：每层楼（每张卡）格局完全一模一样且层高固定为 `bigSize`（4GB 的整数倍），任何住户想找 3 楼的同号房间，只要把自己的门牌号加 3 倍层高就秒到！',
    sections={
        'lsaSelf': 'LSA 拓扑与底层配置',
        'memHead': '物理内存、窗口与 Team 索引',
        'bigSize': '平铺大虚拟地址空间与影子池',
        'regTaskQueue': 'Group 延迟任务队列',
    },
    m={
        'lsaSelf': '本卡在所属 LSA（可直接 Load/Store 互通）子集内的局部编号（`0 .. lsaSize-1`，等于 `comm->rank % lsaSize`）。',
        'lsaSize': '所属 LSA 域内的 GPU 数量（要求全通信域所有 LSA 子集等大且 Rank 连续）。',
        'lsaRankList': '长度为 `lsaSize` 的数组（`int*`），保存本 LSA 域内各成员对应的全局 World Rank，用于组内 Bootstrap 句柄交换与同步。',
        'granularity': '由 `cuMemGetAllocationGranularity()` 查询得到的本卡物理显存推荐分配对齐粒度（字节，通常为 2MB）。',
        'ginEnabled': '布尔标志（`bool`），记录当前对称运行时是否已激活跨机 GPU 发起网络（GIN，详见第 16 章）。',
        'memHead': '已注册的底层物理内存块链表头（[[ncclDevrMemory]]*）。',
        'winSorted': '按用户虚拟地址升序排列的窗口查找数组（[[ncclDevrWindowSorted]]*），支撑 `ncclDevrFindWindow()` 快速二分查找。',
        'winSortedCapacity': '`winSorted` 数组当前已分配的槽位容量（`int`）。',
        'winSortedCount': '`winSorted` 数组中当前有效窗口数量（`int`）。',
        'teamHead': '已创建的对称 Team 与多播句柄链表头（[[ncclDevrTeam]]*）。',
        'bigSize': '单个 LSA 成员的逻辑虚拟地址跨度（字节，严格 4GB 对齐，默认覆盖全集群最大单卡显存，受 [[env:NCCL_WIN_STRIDE]] 控制）。',
        'bigSpace': '区间分配器（`struct ncclSpace`），负责在 `[0, bigSize)` 内为每块注册物理内存分配互不重叠的 `bigOffset`。',
        'lsaFlatBase': '通过 `cuMemAddressReserve` 预留的整块平铺虚拟地址基址（`void*`，总跨度 `lsaSize * bigSize`），将全 LSA 邻居显存无缝拼成一张平坦数组！',
        'shadows': 'Host/Device 影子内存池（`struct ncclShadowPool`），用来管理显存中的 [[ncclWindow_vidmem]] 与 [[ncclDevCommWindowTable]] 并在 Host 侧保留镜像以便随时更新与回收。',
        'windowTable': '指向 GPU 显存中窗口查找链表表头（[[ncclDevCommWindowTable]]*）的指针，会直接赋给新建的 [[ncclDevComm.windowTable]]。',
        'regTaskQueue': 'Group 模式下暂存对称窗口注册请求的侵入式队列（元素为 [[ncclDevrRegTask]]）。',
        'commCreateTaskQueue': 'Group 模式下暂存设备通信器创建请求的侵入式队列（元素为 [[ncclDevrCommCreateTask]]）。',
    },
)


# ==============================================================================
# 第二部分：设备端核心通信器、Team、需求清单与对称指针（13 个类型）
# ==============================================================================

N[692] = dict(
    expect='ncclTeam',
    zh='设备端等步长通信组描述符',
    key=True,
    brief='仅用 3 个整数（`nRanks`, `rank`, `stride`）优雅刻画通信域内的任意等步长子集——统一表示 World、LSA、Rail 以及多维因子拆分子组！',
    what=(
        '在复杂的分布式多维并行（如机内 NVLink LSA 组 × 跨机同号轨道 Rail 组）中，设备端代码不可能在 GPU 显存里到处维护庞大的 Rank 列表数组！'
        'NCCL 用极简的数学三元组 `ncclTeam` 描述一切规则子集：\n'
        '- **World Team**：`nRanks = comm.nRanks`, `rank = comm.rank`, `stride = 1`；\n'
        '- **LSA Team**（本节点直连域）：`nRanks = comm.lsaSize`, `rank = comm.lsaRank`, `stride = 1`；\n'
        '- **Rail Team**（跨节点同号卡轨道）：`nRanks = comm.nRanks / comm.lsaSize`, `rank = comm.rank / comm.lsaSize`, `stride = comm.lsaSize`；\n\n'
        '于是把任意子组内的局部编号 `peer` 换算成全局 World Rank，只需一行 O(1) 算术：`comm.rank + (peer - team.rank) * team.stride`，完全零访存！'
    ),
    life='作为轻量值类型（12 字节）在 Host 与 GPU 寄存器间自由按值传递，被 [[ncclTeamRequirements]]、[[ncclBarrierSession]]、[[ncclLLA2ASession]] 等广泛使用。',
    m={
        'nRanks': '本 Team 包含的总成员数（`int`）。',
        'rank': '当前 GPU 在本 Team 内的局部编号（`0 .. nRanks-1`）。',
        'stride': '本 Team 相邻成员在全局 World 空间中的 Rank 步长（`int`；World 与 LSA 为 `1`，跨机 Rail 为 `lsaSize`）。',
    },
)

N[693] = dict(
    expect='ncclTeamTagWorld',
    zh='World 团队编译期分发标签',
    brief='空标签结构体，传给 [[ncclBarrierSession]] 等构造函数以在编译期静态选择“全局 World 团队”（自动启用内层 LSA + 外层 Rail GIN 两级层次栅栏）。',
    what='C++ 标签分发（Tag Dispatch）惯用法：作为空类型参数传入 `ncclBarrierSession(coop, ncclTeamTagWorld{}, gin, index)` 时，编译器直接匹配内置 World 便捷构造函数，零运行时开销。',
    life='纯编译期空标签类型（无成员）。',
    m={},
)

N[694] = dict(
    expect='ncclTeamTagLsa',
    zh='LSA 团队编译期分发标签',
    brief='空标签结构体，传给 [[ncclLsaBarrierSession]] 或 [[ncclBarrierSession]] 构造函数以在编译期静态选择“机内直连 LSA 团队”。',
    what='调用 `ncclBarrierSession(coop, ncclTeamTagLsa{}, comm, index)` 时触发只构造内层 LSA 栅栏、跳过外层 GIN 栅栏的零开销特化路径。',
    life='纯编译期空标签类型（无成员）。',
    m={},
)

N[695] = dict(
    expect='ncclTeamTagRail',
    zh='Rail 轨道团队编译期分发标签',
    brief='空标签结构体，传给 [[ncclBarrierSession]] 构造函数以在编译期静态选择“跨机同号轨道 Rail 团队”（仅构造外层 GIN 网络栅栏）。',
    what='调用 `ncclBarrierSession(coop, ncclTeamTagRail{}, gin, index)` 时触发跳过机内 LSA、直接跨机同号轨道同步的便捷路径。',
    life='纯编译期空标签类型（无成员）。',
    m={},
)

N[696] = dict(
    expect='ncclDevCommRequirements',
    zh='设备端通信器资源需求总清单',
    key=True,
    brief='调用 `ncclDevCommCreate()` 时由用户或对称核函数填写的需求清单，一次性向运行时声明本设备通信器需要多少栅栏、LL-A2A 槽位、多播组、自定义资源缓冲与 GIN 信号/计数器。',
    what=(
        'GPU 核函数执行期间不能动态调用 `cudaMalloc` 或集体创建多播/RDMA 资源，所有内部同步槽位与共享缓冲必须在 Host 侧提前一次性配齐！'
        '`ncclDevCommRequirements` 就是这份“开店进货单”：\n'
        '- **快捷字段**：直接声明标准配置——是否开 `lsaMultimem`、需要几个全局/LSA/Rail 栅栏、几个 LL-A2A Block 与槽位、以及 GIN 上下文/信号/计数器数量；\n'
        '- **扩展链表**：若自定义核函数还需要额外的对称临时缓冲或自定义子 Team 多播，可挂接 [[ncclDevResourceRequirements]] 链表和 [[ncclTeamRequirements]] 链表；\n'
        '运行时汇总所有字节需求后一次性分配一大块对称 `resourceWindow` 并把各部分偏移句柄填回给调用方！'
    ),
    life='由调用方在 Host 栈/堆上构造并传给 `ncclDevCommCreate()`（或由 `ncclSymkInitOnce()` 自动构造），建好 [[ncclDevComm]] 后即可释放。',
    sections={
        'resourceRequirementsList': '扩展链表需求',
        'lsaMultimem': 'LSA 多播、栅栏与 LL-A2A 快捷需求',
        'ginForceEnable': '跨机 GIN 网络资源需求（衔接 C16）',
    },
    m={
        'resourceRequirementsList': '自定义设备资源需求链表头（[[ncclDevResourceRequirements]]*），可申请任意对齐的对称缓冲片与独立 GIN 信号/计数器段。',
        'teamRequirementsList': '自定义子 Team 多播需求链表头（[[ncclTeamRequirements]]*），为非默认 LSA 的子团队申请独立 [[ncclMultimemHandle]]。',
        'lsaMultimem': '布尔开关（`bool`），设为 `true` 时为默认 LSA 团队创建 NVSwitch 多播句柄并填入 [[ncclDevComm.lsaMultimem]]。',
        'barrierCount': '需要分配的通用全局两级栅栏数量（`int`，同时会驱动分配对应的 LSA 与 Rail GIN 栅栏资源）。',
        'lsaBarrierCount': '需要分配的机内 LSA 栅栏实例数（`int`，通常等于并发 CTA/Block 数）。',
        'railGinBarrierCount': '需要分配的跨机 Rail 轨道 GIN 栅栏实例数（`int`）。',
        'lsaLLA2ABlockCount': '需要为机内 LL-A2A 引擎预留的并发 Block 数量（`int`）。',
        'lsaLLA2ASlotCount': 'LL-A2A 每个 Block 的单缓冲区 16 字节槽位数（`int`，实际会分配双缓冲 `1 + 2 * nSlots`）。',
        'ginForceEnable': '布尔开关（`bool`），即使单节点也强制激活 GIN 网络基础设施（受 [[env:NCCL_GIN_ENABLE]] 影响）。',
        'ginContextCount': '期望启用的 GIN 并发网络上下文提示数（`int`，实际结果以 [[ncclDevComm.ginContextCount]] 为准）。',
        'ginSignalCount': '申请的 GIN 远端信号槽数量（`int`，保证从 ID 0 开始连续分配）。',
        'ginCounterCount': '申请的 GIN 本地完成计数器槽数量（`int`，保证从 ID 0 开始连续分配）。',
    },
)

N[697] = dict(
    expect='ncclDevResourceRequirements',
    zh='自定义设备端对称资源单项需求',
    brief='挂在 [[ncclDevCommRequirements.resourceRequirementsList]] 中的链表节点，允许单个组件或原语（如 `ncclLsaBarrierCreateRequirement` / `ncclLLA2ACreateRequirement`）按需申请对称缓冲片与 GIN 信号/计数器段。',
    what=(
        'NCCL 把每个设备端原语所需的显存缓冲、GIN 信号和计数器全部**模块化**成 `ncclDevResourceRequirements` 节点：'
        '调用方只要把多个节点串成链表传给 `ncclDevCommCreate()`，运行时就会统一计算对齐打包、一次性从 `resourceWindow` 中切分偏移，并把分配结果分别写回 `outBufferHandle`、`outGinSignalStart`、`outGinCounterStart`！'
    ),
    life='在调用 `ncclDevCommCreate()` 前由各原语的 `*CreateRequirement()` 辅助函数填写，创建完成后由调用方回收。',
    m={
        'next': '链表指针（[[ncclDevResourceRequirements]]*），串接下一条资源需求。',
        'bufferSize': '需要从通信器内置对称 `resourceWindow` 中切分出的字节数（`size_t`）。',
        'bufferAlign': '该缓冲片要求的对齐字节数（`size_t`，内部最终按 128 字节粒度编码为 `ncclDevResourceHandle_t`）。',
        'outBufferHandle': '输出回写指针（`ncclDevResourceHandle_t*`），非空时在 `ncclDevCommCreate` 期间填入分得的 128 字节单位偏移句柄。',
        'ginSignalCount': '本资源节点额外申请的 GIN 信号数量（`int`）。',
        'ginCounterCount': '本资源节点额外申请的 GIN 计数器数量（`int`）。',
        'outGinSignalStart': '输出回写指针（`ncclGinSignal_t*`），非空时填入分得的连续信号起始 ID。',
        'outGinCounterStart': '输出回写指针（`ncclGinCounter_t*`），非空时填入分得的连续计数器起始 ID。',
    },
)

N[698] = dict(
    expect='ncclTeamRequirements',
    zh='自定义 Team 多播资源单项需求',
    brief='挂在 [[ncclDevCommRequirements.teamRequirementsList]] 中的链表节点，用于为指定子集 [[ncclTeam]] 申请 NVSwitch 多播句柄 [[ncclMultimemHandle]]。',
    what='如果用户自定义核函数除了默认 LSA 全组外，还需要在一个更小的子 Team 上使用 NVSwitch 多播（例如只覆盖 4 张卡的张量并行子组），只需填写本节点并串进需求链表，`ncclDevCommCreate()` 就会创建对应 [[ncclDevrTeam]] 并把多播基址写回 `outMultimemHandle`。',
    life='在 `ncclDevCommCreate()` 调用前构造并挂入链表，创建完毕后释放。',
    m={
        'next': '链表指针（[[ncclTeamRequirements]]*），指向下一条 Team 需求。',
        'team': '目标通信子集三元组（[[ncclTeam]]）。',
        'multimem': '布尔开关（`bool`），声明是否为该 Team 创建 NVSwitch 多播对象。',
        'outMultimemHandle': '输出回写指针（[[ncclMultimemHandle]]*），非空时在 `ncclDevCommCreate` 期间填入建好的多播句柄。',
    },
)

N[751] = dict(
    expect='ncclDevCommWindowTable',
    zh='设备端窗口地址反查哈希桶节点',
    brief='挂在 [[ncclDevComm.windowTable]] 上的显存链表节点，每桶固定含 32 个 [[ncclDevCommWindowTable::Entry]]，专门匹配 GPU 一个 32 线程 Warp 并行探测！',
    what=(
        '为什么每个桶不多不少正好放 **32 个** `entries`？看看 `core__funcs.h` 里的 `ncclFindWindow()` 就豁然开朗了：\n'
        '当 GPU 核函数手里只有一个普通显存指针 `void* ptr`、想反查它属于哪个 `ncclWindow_t` 时，整个 Warp 的 32 条线程同时每人领 1 个 `entries[lane]` 用 `__ldg()` 并发比对区间 `[base, base + size)`！'
        '然后一条 `__ballot_sync()` 投票瞬间找出命中的那条 lane，再 `__shfl_sync()` 广播出窗口句柄——32 个窗口一次 Warp 并行周期就查完，未命中再跳 `next` 查下一桶！'
    ),
    life='通过 [[ncclDevrState.shadows]] 影子池在显存中分配维护，随窗口注册动态扩展，在 `ncclDevrFinalize()` 中释放。',
    m={
        'entries': '长度为 32 的窗口地址区间表项数组（[[ncclDevCommWindowTable::Entry]]），恰好与一个 CUDA Warp 的 32 条线程一一对应。',
        'next': '链表指针（[[ncclDevCommWindowTable]]*），当注册窗口超过 32 个时链接到下一个 32 槽位分桶。',
    },
)

N[752] = dict(
    expect='ncclDevCommWindowTable::Entry',
    zh='设备端窗口地址区间查找表项',
    brief='[[ncclDevCommWindowTable]] 中的单条记录，保存某已注册窗口的起始虚拟地址 `base`、字节大小 `size` 及对应设备窗口句柄 `window`。',
    what='供 `ncclFindWindow()` 在 GPU 侧用无符号减法 `(uptr - base) 小于 size` 一步判断给定指针是否落在该对称窗口范围内。',
    life='内嵌在 [[ncclDevCommWindowTable.entries]] 数组中，随窗口注册/注销实时同步更新。',
    m={
        'base': '该窗口本地用户显存起始地址的整型表示（`uintptr_t`），为 0 表示空槽位。',
        'size': '该窗口覆盖的字节长度（`size_t`）。',
        'window': '命中的设备侧窗口句柄（`ncclWindow_t`，即指向 [[ncclWindow_vidmem]] 的显存指针）。',
    },
)

N[753] = dict(
    expect='ncclDevComm',
    zh='GPU 设备端通信器句柄',
    key=True,
    brief='由 `ncclDevCommCreate()` 生成、可直接按值传进 GPU Kernel（常驻 `__grid_constant__` 常量内存）的轻量化设备通信器！承载拓扑倒数、内置对称资源窗口、多播/栅栏句柄以及跨机 GIN 上下文。',
    what=(
        '传统 NCCL 核函数通过庞大的 [[ncclKernelComm]] 与通道表工作；而面向对称内存与用户自定义 GPU 通信内核的 **Device API** 把全部高频信息精炼成了一个干净、定长、可直接按值传给 CUDA Kernel 的 `ncclDevComm`：\n\n'
        '1. **零除法拓扑寻址**：不仅存了 `rank`/`nRanks` 和 `lsaRank`/`lsaSize`，还提前算好了乘法倒数 `nRanks_rcp32` / `lsaSize_rcp32`，让 GPU 用 `idivFast32()` 几拍就算出 `ncclTeamRail` 等派生子组；\n'
        '2. **内联资源窗口（省一次指针追踪！）**：把内置同步缓冲窗口直接内联拷了一份 `resourceWindow_inlined` 塞在 `ncclDevComm` 结构体里！这样 `ncclGetResourceBufferLocalPointer` 连 `resourceWindow` 指针都不用解引用，直接从常量寄存器算地址；\n'
        '3. **全套同步与跨机能力**：集成默认 LSA 多播句柄、LSA/Rail 栅栏句柄，以及多达 4 个跨机 GIN（第 16 章）网络上下文、信号/计数器基址与影子计数数组！'
    ),
    life='由 Host 调用 `ncclDevCommCreate()` 创建，按值传入用户核函数或内嵌在 [[ncclSymkDevComm]] 中，使用完毕后通过 `ncclDevCommDestroy()` 回收其占用的资源窗口与 GIN 槽位。',
    analogy='如果说 Host 侧的 [[ncclComm]] 是一本厚重的通信总档案柜，那么 `ncclDevComm` 就是给每个 GPU 线程块发的“便携工作证 + 钥匙串”：揣在常量寄存器里，开门（访问邻居显存、敲多播、发 GIN 信号）一步直达！',
    sections={
        'rank': '全局与 LSA 拓扑编号及快速除法倒数',
        'windowTable': '对称窗口查找表与内置资源窗口',
        'lsaMultimem': '内建多播与同步栅栏句柄',
        'ginContextCount': '跨机 GIN 网络上下文与信号/计数器（衔接 C16）',
    },
    m={
        'rank': '本 GPU 在通信域中的全局 World Rank（`int`）。',
        'nRanks': '通信域总 GPU 数（`int`）。',
        'nRanks_rcp32': '`nRanks` 的预计算 32 位乘法倒数（`uint32_t`，经 `idivRcp32` 算好），避免 GPU 核函数里出现慢速整数除法。',
        'lsaRank': '本 GPU 在机内可直连 LSA 域中的局部 Rank（`0 .. lsaSize-1`）。',
        'lsaSize': '所属 LSA 域包含的 GPU 数量（`int`）。',
        'lsaSize_rcp32': '`lsaSize` 的预计算 32 位乘法倒数（`uint32_t`），供 `ncclTeamRail()` 在 GPU 上极速计算 `rank / lsaSize`。',
        'windowTable': '指向 GPU 显存中窗口区间查找链表头（[[ncclDevCommWindowTable]]*），供 `ncclFindWindow()` 从任意裸指针反查 `ncclWindow_t`。',
        'resourceWindow': '通信器内置对称资源窗口的显存句柄指针（`ncclWindow_t`，即 [[ncclWindow_vidmem]]*），承载 LSA 栅栏、LL-A2A 和自定义缓冲的底层共享内存。',
        'resourceWindow_inlined': '`resourceWindow` 指向内容的**结构体值内联副本**（[[ncclWindow_vidmem]]），让热路径免去一次全局显存解引用，直接从常量缓存读 `lsaFlatBase` 与 `stride4G`！',
        'lsaMultimem': '默认 LSA 团队的 NVSwitch 多播句柄（[[ncclMultimemHandle]]），未申请时 `mcBasePtr == nullptr`。',
        'lsaBarrier': '内置机内 LSA 栅栏句柄（[[ncclLsaBarrierHandle]]），记录栅栏状态在 `resourceWindow` 中的起始偏移与实例数。',
        'railGinBarrier': '内置跨机 Rail 轨道 GIN 栅栏句柄（[[ncclGinBarrierHandle]]），记录起始 GIN 信号 ID 与状态缓冲偏移。',
        'ginContextCount': '当前设备通信器实际可用的跨机 GIN 网络上下文数量（`uint8_t`，最多 4 个，受 [[env:NCCL_GIN_NCONTEXTS]] 控制）。',
        'ginTypes': '长度为 4 的数组（`uint8_t[4]`），记录每个 GIN 上下文的后端类型（对应 [[ncclNetDeviceType]] 中的 `GIN_PROXY` 或 `GIN_GDAKI`）。',
        'ginHandles': '长度为 4 的设备端句柄指针数组（`void*[4]`），分别指向每个 GIN 上下文的底层设备控制块（详见第 16 章）。',
        'ginSignalBase': '分配给本 `ncclDevComm` 的 GIN 信号池起始 ID（`uint32_t`）。',
        'ginSignalCount': '本设备通信器拥有的 GIN 信号总数（`int`）。',
        'ginCounterBase': '分配给本 `ncclDevComm` 的 GIN 完成计数器池起始 ID（`uint32_t`）。',
        'ginCounterCount': '本设备通信器拥有的 GIN 计数器总数（`int`）。',
        'ginSignalShadows': '指向显存中 GIN 信号影子期望值数组（`uint64_t*`）的指针，用于在跨 Kernel 调用之间持久化维护累计信号阈值。',
    },
)

N[754] = dict(
    expect='ncclWindow_vidmem',
    zh='显存侧对称窗口句柄元数据',
    key=True,
    brief='公开类型 `ncclWindow_t` 的真实底层结构（`typedef struct ncclWindow_vidmem* ncclWindow_t`）！GPU 核函数凭这 8 个字段用纯算术指令算出任意 LSA 邻居、多播与跨机 GIN 地址。',
    what=(
        '这是整个对称内存寻址最令人拍案叫绝的数据结构——没有庞大的 peer 指针数组，只需短短几十字节，就能支撑任意规模的对称寻址：\n\n'
        '- **算 LSA 邻居 `i` 的显存指针**：`add4G(lsaFlatBase, i * stride4G) + offset`——因为每张卡的逻辑虚拟空间跨度 `bigSize` 严格是 **4GB 的整数倍**（`stride4G = bigSize >> 32`），所以给指针加上 `i * stride4G * 4GB` 甚至不需要 64 位乘法，只需把指针的**高 32 位加上 `i * stride4G`**（见 `add4G`）！\n'
        '- **算 NVSwitch 多播指针**：`mm.mcBasePtr + mcOffset4K * 4096 + offset`——因为物理页偏移至少 4KB 对齐，用 32 位 `mcOffset4K` 就能覆盖高达 16TB 的虚拟地址空间！\n'
        '- **跨机 GIN RDMA 写入**：携带 `ginOffset4K` 与每个 GIN 上下文对应的 RDMA 窗口句柄 `ginWins[]`，无缝喂给第 16 章 GIN Put 指令！'
    ),
    life='由 Host 通过 [[ncclDevrState.shadows]] 分配在 GPU 只读显存中，GPU 侧高频通过 `loadConst()`（`__ldg()`）读取；其内部副本也直接内联在 [[ncclDevComm.resourceWindow_inlined]] 中。',
    m={
        'winHost': '指回 Host 侧 [[ncclDevrWindow]] 结构体的指针（`void*`），方便 Host API 从 `ncclWindow_t` 反向找到 Host 管理对象。',
        'lsaFlatBase': '本窗口在 LSA 0 号成员平铺地址空间中的起始字节指针（`char*`，等于 `devrState.lsaFlatBase + win->bigOffset`）。',
        'lsaRank': '当前 GPU 在 LSA 团队中的局部编号（`int`），供 `ncclGetLocalPointer()` / `ncclGetPeerPointer()` 计算相对偏移。',
        'worldRank': '当前 GPU 的全局 World Rank（`int`），供 `ncclGetPeerPointer(w, off, worldPeer)` 把 World Rank 差值换算成 LSA 槽位。',
        'stride4G': 'LSA 相邻两张卡在平铺虚拟地址空间中的跨度（单位 **4GB**，`uint32_t`），配合 `add4G()` 直接修改指针高 32 位极速跳卡！',
        'mcOffset4K': '本窗口在多播虚拟地址空间中的起始偏移（单位 **4KB**，`uint32_t`），供 `ncclGetMultimemPointer()` 计算多播地址。',
        'ginOffset4K': '本窗口在其底层 GIN 注册区域内的起始偏移（单位 **4KB**，`uint32_t`），供第 16 章 GIN 跨机 RDMA 计算精确远端偏移。',
        'ginWins': '长度为 `NCCL_GIN_MAX_CONTEXTS` 的设备侧 GIN 窗口句柄数组（`ncclGinWindow_t`），每个槽位对应一个 GIN 网络上下文的 RDMA 远端访问密钥/句柄。',
    },
)

N[755] = dict(
    expect='ncclMultimemHandle',
    zh='设备端 NVSwitch 多播地址句柄',
    brief='封装某 Team 对应的 NVSwitch 多播虚拟地址基址 `mcBasePtr`，与 [[ncclWindow_vidmem.mcOffset4K]] 配合算出任意对称窗口的多播访问指针。',
    what=(
        '当对一个 Team（如默认 LSA 团队或自定义子 Team）开启多播后，CUDA 会映射出一段覆盖 `bigSize` 的多播虚拟地址。'
        '写入该地址会由 NVSwitch 自动**多播广播（multimem.st）**到全 Team 所有 GPU；从该地址发起 `multimem.ld_reduce`（见 C08 [[Apply_LoadMultimem]]）则由 NVSwitch 自动完成**全 Team 硬件归约**！'
    ),
    life='由 `ncclDevCommCreate()` 填充进 [[ncclDevComm.lsaMultimem]] 或用户指定的 `outMultimemHandle`，作为轻量 8 字节值类型在 GPU 核函数中使用。',
    m={
        'mcBasePtr': '该 Team 的多播虚拟地址空间起始指针（`void*`），`ncclGetMultimemPointer()` 在此基础上加 `w->mcOffset4K * 4096 + offset` 即得目标多播指针。',
    },
)

N[770] = dict(
    expect='ncclSymPtr',
    zh='对称内存强类型智能指针',
    key=True,
    brief='将对称窗口句柄 `window` 与字节偏移 `offset` 打包成类似 C++ 指针的对象：支持 `+=`/`-=`/`+`/`-` 按元素步长移动，并可一键转换成任意邻居显存指针或 NVSwitch 多播指针！',
    what=(
        '在对称集合核函数（如 `src/device/symmetric/`）或用户自定义 GPU 通信内核中，如果到处分别传 `ncclWindow_t win` 和 `size_t off` 会非常繁琐且容易漏乘 `sizeof(T)`。'
        '`ncclSymPtr` 把 `(window, offset)` 封装成极其顺手的强类型模板指针：\n'
        '- 做指针算术 `ptr + k` 时，自动按 `k * sizeof(T)` 移动 `offset`；\n'
        '- 想访问本地显存就调 `ptr.localPtr()`；\n'
        '- 想直接 Load/Store 同机 LSA 邻居 `r` 就调 `ptr.lsaPtr(r)`；\n'
        '- 想走 NVSwitch 硬件多播就调 `ptr.lsaMultimemPtr(comm)` 或 `ptr.multimemPtr(mmHandle)`！'
    ),
    life='作为 16 字节轻量值类型（2 个 64 位寄存器）广泛穿梭于 [[ncclSymkArgsHandler]] 与各对称集合核函数中。',
    sections={
        'ElementType': '1. 底层窗口与偏移字段（16 字节状态）',
        'ncclSymPtr': '2. 构造、类型转换与指针步长算术重载',
        'localPtr': '3. 设备端地址解引用（本地 / LSA 邻居 / 多播）',
    },
    m={
        'ElementType': '公开元素类型别名（`using ElementType = T`），用于指针步长算术与模板萃取。',
        'window': '指向底层对称窗口元数据（[[ncclWindow_vidmem]]*，即 `ncclWindow_t`）的句柄。',
        'offset': '当前指针距离窗口起始位置的**字节偏移量**（`size_t`）。',
        'ncclSymPtr': '主机/设备通用 `constexpr` 构造函数（默认 `window = nullptr, offset = 0`）。',
        'operatorncclSymPtr<U>': '（对应源码转换运算符 `template[typename U] operator ncclSymPtr[U]() const`）允许零开销将 `ncclSymPtr` 转换为指向另一种元素类型 `U` 的对称指针（保持 `window` 与字节 `offset` 不变）。',
        'operator': '（对应源码指针算术复合赋值重载组 `operator+=` 与 `operator-=`，涵盖 6 种有符号/无符号整型步长）按 `d * sizeof(T)` 增减字节偏移 `offset` 并返回自身引用。',
        'localPtr': '设备端成员函数（`T* localPtr() const`），封装 `ncclGetLocalPointer()` 返回本 GPU 显存上的强类型普通指针。',
        'lsaPtr': '设备端成员函数（`T* lsaPtr(int peer) const`），封装 `ncclGetLsaPointer()` 返回 LSA 域内指定邻居 `peer` 对应的显存指针。',
        'peerPtr': '设备端重载成员函数（`T* peerPtr(int peer)` 与 `T* peerPtr(ncclTeam team, int peer)`），按 World Rank 或指定 [[ncclTeam]] 局部编号返回对应 LSA 邻居显存指针。',
        'multimemPtr': '设备端成员函数（`T* multimemPtr(ncclMultimemHandle mmHandle) const`），返回指定多播团队句柄对应的 NVSwitch 多播指针。',
        'lsaMultimemPtr': '设备端成员函数（`T* lsaMultimemPtr(ncclDevComm const&) const`），便捷返回默认 LSA 团队的多播指针。',
    },
)


# ==============================================================================
# 第三部分：GPU 协作线程组抽象 ncclCoop*（src/include/nccl_device/coop.h，6 个类型）
# ==============================================================================

N[686] = dict(
    expect='ncclCoopTile',
    zh='Warp 内 2 的幂对齐线程片协作组',
    brief='轻量化 CUDA Cooperative Groups 替代实现：代表 Warp 内连续且对齐的 `nThreadsPow2`（1/2/4/8/16/32）条线程；其中 `nThreadsPow2=1` 即 `ncclCoopThread`，`32` 即 `ncclCoopWarp`。',
    what=(
        'NCCL 设备端 API 里的所有同步原语（[[ncclLsaBarrierSession]]、[[ncclBarrierSession]]、[[ncclLLA2ASession]]）都模板化接收一个协作组类型 `Coop`，'
        '只要提供 `thread_rank()`、`size()`、`num_threads()`、`sync()` 四个方法就能无缝驱动！\n\n'
        '`ncclCoopTile` 专管 Warp 内的 2 的幂对齐线程子集（空结构体，零寄存器开销）：'
        '单线程（`ncclCoopTile` 为 1）调用 `sync()` 直接编译期消除为空操作；2–32 线程则算出精确的 `laneMask()` 调用 `__syncwarp(laneMask())` 完成 Warp 局部同步！'
    ),
    life='零字节值类型，常作为模板参数与临时实参传给各 Session 构造及同步函数。',
    m={
        'thread_rank': '返回当前线程在本线程片中的局部编号（`lane() % nThreadsPow2`）。',
        'size': '编译期常量函数，返回线程片大小 `nThreadsPow2`。',
        'num_threads': '与 `size()` 等价，兼容标准 CUDA Cooperative Groups 命名。',
        'laneMask': '计算本线程片在 32 线程 Warp 中对应的精确 32 位活跃掩码（`uint32_t`），供 `__syncwarp` 与 `__ballot_sync` 使用。',
        'sync': '组内同步函数：当 `nThreadsPow2` 大于 1 时调用 `__syncwarp(laneMask())`，单线程时为空操作。',
    },
)

N[687] = dict(
    expect='ncclCoopLanes',
    zh='Warp 内任意掩码线程子集协作组',
    brief='用一个 32 位位掩码 `lmask` 表示 Warp 内任意挑选（不必连续、不必 2 的幂）的活跃线程集合，常由 `ncclCoopCoalesced()` 用 `__activemask()` 构造。',
    what=(
        '当 Warp 内发生分支分化、只有部分非连续 lane 参与通信时，`ncclCoopLanes` 通过硬件位计数指令 `__popc()` 零分支算出每个参与线程在子集中的紧凑序号 `thread_rank()` 与总线程数 `size()`，并按 `lmask` 调用 `__syncwarp(lmask)` 同步。'
    ),
    life='4 字节轻量值类型（单个 32 位寄存器），在分支分化或 `ncclFindWindow()` 等 Warp 协同查找中高频使用。',
    m={
        'lmask': '32 位线程参与掩码（`uint32_t`，默认全 1 `-1u` 表示全 Warp 32 线程），第 `k` 位为 1 表示 lane `k` 属于本组。',
        'ncclCoopLanes': '设备端 `constexpr` 构造函数，用给定掩码初始化 `lmask`。',
        'thread_rank': '通过 `__popc(lmask & lanemask_lt())` 计算本 lane 在掩码中的紧凑局部排名。',
        'size': '通过 `__popc(lmask)` 返回本协作组包含的总线程数。',
        'num_threads': '与 `size()` 等价。',
        'sync': '调用 `__syncwarp(lmask)` 同步本掩码内的全部线程。',
    },
)

N[688] = dict(
    expect='ncclCoopWarpSpan',
    zh='跨多 Warp 命名栅栏协作组',
    brief='表示一个 Thread Block 内从 `warp0` 开始连续 `nWarps` 个 Warp 组成的子团队，并绑定硬件命名栅栏编号 `id`（`0..15`），支持多组在同 Block 内独立同步！',
    what=(
        '如果一个 Thread Block 有 16 个 Warp，其中前 8 个 Warp 负责数据归约、后 8 个 Warp 负责后台 GIN 通信，就不能用 `__syncthreads()`（会卡住整块 Block）！'
        '`ncclCoopWarpSpan` 利用 GPU 硬件内置的 16 个命名块内栅栏（PTX `barrier.sync` / `__barrier_sync_count(1 + id, 32 * nWarps)`，0 号留给 `__syncthreads()`），让多个 Warp 子团队在同一个 Block 里各自独立同步、互不阻塞！\n\n'
        '注：使用同一 `id` 的两个不同 WarpSpan 不可并发进入集合同步。'
    ),
    life='4 字节压缩位域值类型，在多角色分工的复杂设备端通信核函数中作为协作组传递。',
    m={
        'warp0': '8 位无符号位域（`uint32_t : 8`），本组起始 Warp 在 Block 内的编号。',
        'nWarps': '8 位无符号位域（`uint32_t : 8`），本组包含的连续 Warp 数量。',
        'id': '8 位无符号位域（`uint32_t : 8`），用户分配的唯一命名栅栏编号（`0..14`，内部加 1 映射到硬件 barrier 1..15，同时用作 `ncclCoopBcast` 共享内存槽索引）。',
        'ncclCoopWarpSpan': '设备端 `constexpr` 构造函数，初始化 `warp0`、`nWarps` 与 `id`。',
        'thread_rank': '返回当前线程在本 Warp 组内的编号（`threadIdx.x - 32 * warp0`）。',
        'size': '返回本组总线程数（`32 * nWarps`）。',
        'num_threads': '与 `size()` 等价。',
        'sync': '调用 `__barrier_sync_count(1 + id, 32 * nWarps)` 执行硬件部分 Block 同步。',
    },
)

N[689] = dict(
    expect='ncclCoopCta',
    zh='整个线程块（CTA）协作组',
    key=True,
    brief='代表整个 CUDA Thread Block（CTA）所有线程的最常用协作组：零字节空类型，直接封装 `threadIdx.x`、`blockDim.x` 与 `__syncthreads()`。',
    what='对称集合核函数（`sym_kernels`）与绝大多数用户核函数中最常用的 `Coop` 类型：整个 Block 的所有线程协同完成一次 LSA 栅栏到达/等待、LL-A2A 槽清零或跨机 GIN 同步。',
    life='零字节值类型，编译期完全内联为原生 CUDA 内建变量与 `__syncthreads()`。',
    m={
        'thread_rank': '返回当前线程在 Block 内的编号（`threadIdx.x`）。',
        'size': '返回整个 Block 的线程总数（`blockDim.x`）。',
        'num_threads': '与 `size()` 等价（`blockDim.x`）。',
        'sync': '调用 `__syncthreads()` 同步整个 CTA 线程块。',
    },
)

N[690] = dict(
    expect='匿名联合体@coop.h:164',
    zh='ncclCoopTile 广播位切分联合体',
    brief='`ncclCoopBcast(ncclCoopTile, ...)` 内部的局部匿名联合体，把任意 POD 值 `v` 切成若干 32 位词 `u[]` 经 `__shfl_sync` 在线程片内广播。',
    what='CUDA 的 Warp Shuffle 指令 `__shfl_sync` 只能按 32 位或 64 位标量传输，不能直接广播任意自定义结构体。本联合体把 `T` 拆成 `ceil(sizeof(T)/4)` 个 `uint32_t` 逐词洗牌广播，再原位拼回 `v`。',
    life='作为 `ncclCoopBcast()`（Tile 重载）的局部寄存器变量存在。',
    m={
        'u': '32 位词数组视图（`uint32_t[(sizeof(T)+3)/4]`），供循环调用 `__shfl_sync(-1u, u[i], root, nThreads)` 广播。',
        'v': '原始强类型对象视图（`T`），入口写入根线程的值，广播后在所有线程返回一致结果。',
    },
)

N[691] = dict(
    expect='匿名联合体@coop.h:175',
    zh='ncclCoopLanes 广播位切分联合体',
    brief='`ncclCoopBcast(ncclCoopLanes, ...)` 内部的局部匿名联合体，把任意值 `v` 拆成 32 位词 `u[]`，结合掩码 `lmask` 与 `__ffs`/`__fns` 定位根 lane 后执行 `__shfl_sync` 广播。',
    what='与 `N[690]` 原理相同，但服务于非连续任意掩码协作组 [[ncclCoopLanes]]：先用 `__ffs`/`__fns` 把逻辑根序号 `root` 翻译成物理 lane 号 `r`，再按活跃掩码 `m` 逐词洗牌广播。',
    life='作为 `ncclCoopBcast()`（Lanes 重载）的局部寄存器变量存在。',
    m={
        'u': '32 位词数组视图（`uint32_t[(sizeof(T)+3)/4]`），用于按活跃掩码 `m` 逐词 `__shfl_sync(m, u[i], r)`。',
        'v': '原始强类型对象视图（`T`），用于输入和返回广播结果。',
    },
)


# ==============================================================================
# 第四部分：设备端同步栅栏与低延迟全对全引擎（14 个类型）
# ==============================================================================

N[764] = dict(
    expect='ncclLsaBarrierHandle',
    zh='机内 LSA 栅栏资源句柄',
    brief='记录一组机内 LSA 同步栅栏在通信器 `resourceWindow` 中的起始偏移句柄 `bufHandle` 与并发栅栏数量 `nBarriers`。',
    what=(
        '由 Host 侧 `ncclLsaBarrierCreateRequirement()` 申请并在 `ncclDevCommCreate()` 中填充（默认实例保存在 [[ncclDevComm.lsaBarrier]]）。'
        '其在对称 `resourceWindow` 里的内存布局分为 4 段 `uint32_t` 数组：\n'
        '1. `[0 .. nBarriers-1]`：各多播栅栏持久保存的 `epoch`；\n'
        '2. `[nBarriers .. 2*nBarriers-1]`：各单播栅栏持久保存的 `epoch`；\n'
        '3. `[2*nBarriers .. 3*nBarriers-1]`：多播模式收件箱（`mcInbox`）；\n'
        '4. `[3*nBarriers .. ]`：单播模式每栅栏每邻居独立收件箱（`ucInbox`，每栅栏 `nRanks` 个槽）。'
    ),
    life='内嵌在 [[ncclDevComm.lsaBarrier]] 或用户自定义结构中，按值传入 [[ncclLsaBarrierSession]]。',
    m={
        'bufHandle': '该组 LSA 栅栏状态缓冲在 `comm.resourceWindow` 中的偏移句柄（`ncclDevResourceHandle_t`，单位 128 字节）。',
        'nBarriers': '本句柄管理的独立栅栏槽位总数（`int`，典型值等于最大并发 CTA 数，调用时通过 `index` 索引）。',
    },
)

N[765] = dict(
    expect='ncclLsaBarrierSession_internal',
    zh='机内 LSA 栅栏会话内部状态基类',
    brief='[[ncclLsaBarrierSession]] 的数据基类，缓存协作组、通信器、Team、栅栏索引、是否开启多播及当前轮次 `epoch`，并提供多播/单播收件箱寻址方法。',
    what=(
        '把数据成员和收件箱地址计算（`mcInbox` / `ucInbox`）下沉到 `*_internal` 基类中，是 `nccl_device` 头文件全系列采用的**接口与实现分离（`foo.h` vs `impl/foo__types.h`）**模式，保持对外头文件极度清爽。'
    ),
    life='作为 [[ncclLsaBarrierSession]] 的唯一基类，生命周期随会话对象驻留在核函数栈/寄存器中。',
    m={
        'coop': '驱动本次栅栏的线程协作组实例（模板类型 `Coop`，如 [[ncclCoopCta]]）。',
        'comm': '所属设备通信器的常量引用（[[ncclDevComm]] const&）。',
        'team': '参与本次机内同步的 LSA 团队描述（[[ncclTeam]]）。',
        'handle': '栅栏资源句柄副本（[[ncclLsaBarrierHandle]]）。',
        'index': '当前使用的栅栏实例编号（`0 .. handle.nBarriers-1`，通常即 `blockIdx.x`）。',
        'multimem': '布尔开关（`bool`），决定走 NVSwitch 多播原子加路径（`true`，需 SM90+ 且 CTK 12.6+）还是单播逐邻居写路径（`false`）。',
        'mmHandle': '多播路径下使用的多播地址句柄（[[ncclMultimemHandle]]）。',
        'epoch': '当前同步轮次计数（`uint32_t`）：构造时从本地 `resourceWindow` 载入，每次 `wait()` 后递增（单播加 1，多播加 `team.nRanks`），析构时写回显存供下一次 Kernel 启动无缝续接！',
        'mcInbox': '设备端寻址函数（`uint32_t* mcInbox(bool multimem)`）：传入 `true` 返回多播写地址（用于 `multimem.red.*.add.u32` 到达广播），传入 `false` 返回本地单播读地址（用于轮询是否攒满 `nRanks` 次到达）。',
        'ucInbox': '设备端寻址函数（`uint32_t* ucInbox(int owner, int peer)`）：返回归属于 `owner` 号卡、专供 `peer` 号邻居写入 `epoch + 1` 的单播收件箱指针。',
    },
)

N[767] = dict(
    expect='ncclLsaBarrierSession',
    zh='机内 LSA 跨卡栅栏 RAII 会话',
    key=True,
    brief='GPU 核函数内用于同步同机 LSA 域所有 GPU（同号 CTA）的 RAII 会话对象：支持分离式 `arrive()`/`wait()` 或一步 `sync()`，自动在单播与 Hopper+ NVSwitch 多播硬件栅栏间切换！',
    what=(
        '在对称内存核函数里，GPU 之间直接读写对方显存前，必须保证“对方已经把数据写完”且“对方不再占用输出缓冲”——这正是 `ncclLsaBarrierSession` 解决的问题！\n\n'
        '它采用极其省心的 **RAII 生命周期** + **双模式实现**：\n'
        '- **构造与析构**：进入核函数构造时自动从本地显存加载上次遗留的 `epoch`；核函数退出析构时由 0 号线程把最新 `epoch` 写回显存并 `coop.sync()`，跨 Kernel 零额外同步初始化！\n'
        '- **单播模式（`multimem == false`）**：`arrive()` 时协作组所有线程并发向除自己外每个邻居的 `ucInbox(peer, myRank)` 写入 `epoch + 1`；`wait()` 时并发自旋等待本地所有邻居槽位达到 `epoch + 1`（用无符号回绕差值安全防溢出）！\n'
        '- **多播模式（`multimem == true`，SM90+）**：`arrive()` 时仅需 0 号线程发**一条** `multimem.red.{release,relaxed}.sys.add.u32 [mcInbox], 1`，NVSwitch 自动给所有 GPU 的本地收件箱加 1；`wait()` 时 0 号线程只需盯住本地一个字达到 `epoch + nRanks` 即可放行，极低延迟！'
    ),
    life='作为栈上局部不可拷贝对象存在于核函数内，或被 [[ncclBarrierSession_internal.innerLsaBar]] 通过 [[Optional]] 持有。',
    m={
        'ncclLsaBarrierSession': '双重载设备端构造函数：支持传入自定义 Team/Handle/Multimem，或直接传入 [[ncclTeamTagLsa]] 一键复用 `comm.lsaBarrier` 与 `comm.lsaMultimem`。',
        '~ncclLsaBarrierSession': '设备端析构函数：由 `thread_rank() == 0` 将最新 `epoch` 写回本地状态槽并同步协作组，保证下次 Kernel 启动继续累加。',
        'arrive': '非阻塞到达通知（`void arrive(Coop, cuda::memory_order)`）：先组内 `coop.sync()`，再按单播或多播模式通知所有 LSA 邻居本卡已到达（携带 Release 内存序确保此前的显存写入对邻居可见）。',
        'wait': '阻塞等待全员到达（`void wait(Coop, cuda::memory_order)`）：自旋轮询直到所有 LSA 邻居均已到达，推进 `epoch` 并 `coop.sync()`（携带 Acquire 内存序确保随后能读到邻居写入的新数据）。',
        'sync': '组合便捷方法（`void sync(Coop, cuda::memory_order)`）：等价于顺序执行 `arrive()` 后立即 `wait()`。',
    },
)

N[756] = dict(
    expect='ncclGinBarrierHandle',
    zh='跨机 GIN 栅栏资源句柄',
    brief='记录一组跨机 GIN（GPU-Initiated Networking）同步栅栏所需的起始信号 ID `signal0` 与本地状态缓冲偏移 `bufHandle`。',
    what='与 [[ncclLsaBarrierHandle]] 类似，但面向跨节点网络同步：每个跨机栅栏实例占用一个 GIN 信号槽（从 `signal0 + index` 起算）及对应的本地状态缓冲，用于驱动第 16 章的 `ncclGinBarrierSession` 完成跨机 Rail 同步。',
    life='内嵌在 [[ncclDevComm.railGinBarrier]] 中，由 `ncclDevCommCreate()` 分配填充。',
    m={
        'signal0': '本组 GIN 栅栏分配到的第一个 GIN 信号槽 ID（`ncclGinSignal_t`，第 `index` 个栅栏使用 `signal0 + index`）。',
        'bufHandle': '本组栅栏持久保存轮次/状态用的对称资源缓冲句柄（`ncclDevResourceHandle_t`）。',
    },
)

N[757] = dict(
    expect='ncclGinBarrierSession_internal',
    zh='跨机 GIN 栅栏会话内部状态基类',
    brief='跨机 `ncclGinBarrierSession` 的内部数据基类，持有协作组、GIN 网络句柄 `net`、跨机 Team、栅栏索引、轮次 `epoch` 与具体信号 ID `signal`。',
    what=(
        '作为第 15 章设备端 API 与第 16 章 GIN（GPU 发起网络）的直接接口桥梁：'
        '跨机同步时无法像机内 LSA 那样直接 Load/Store 远端显存，而是通过 `net`（`ncclGin`）向跨机 Rail 邻居发送 RDMA Signal 通知，并轮询本地 `signal` 计数器达到当前 `epoch`！'
    ),
    life='由 `ncclGinBarrierSession` 继承，并可被 [[ncclBarrierSession_internal.outerGinBar]] 按需通过 [[Optional]] 持有。',
    m={
        'coop': '驱动本次跨机栅栏的协作组实例（模板类型 `Coop`）。',
        'net': '用于发出跨机网络信号与刷新的 GIN 设备端上下文对象（`ncclGin`，详见第 16 章）。',
        'team': '参与跨机同步的团队（通常为跨节点同号卡轨道 `ncclTeamRail`）。',
        'handle': 'GIN 栅栏资源句柄副本（[[ncclGinBarrierHandle]]）。',
        'index': '当前使用的跨机栅栏实例编号（`int`）。',
        'epoch': '当前跨机同步期望到达的信号累计轮次（`uint32_t`）。',
        'signal': '本栅栏实例绑定的具体 GIN 信号 ID（`ncclGinSignal_t`，通常为 `handle.signal0 + index`）。',
    },
)

N[750] = dict(
    expect='ncclBarrierSession_internal',
    zh='统一两级层次栅栏会话内部基类',
    brief='[[ncclBarrierSession]] 的内部存储基类，用 3 个零开销 [[Optional]] 槽位按需存放 `gin`、内层 [[ncclLsaBarrierSession]] 与外层 `ncclGinBarrierSession`。',
    what=(
        '一次栅栏调用可能只同步机内 LSA（不需要 GIN），也可能只同步跨机 Rail（不需要 LSA），还可能同步整个多机多卡 World（两层都需要）。'
        '为了用**同一个 `ncclBarrierSession` 类统一全部 3 种场景**且不浪费无效构造开销，本基类用 [[Optional]] 包装 `gin`、`innerLsaBar` 和 `outerGinBar`：构造时通过 [[Present]] / [[Absent]] 精准决定哪些层被真正实例化！'
    ),
    life='作为 [[ncclBarrierSession]] 的直接基类驻留在核函数栈/寄存器中。',
    m={
        'coop': '协作组实例（模板类型 `Coop`）。',
        'gin': '按需构造的 GIN 上下文包装（[[Optional]] 包装 `ncclGin`），纯 LSA 模式下为 `Absent`。',
        'innerLsaBar': '按需构造的内层机内 LSA 栅栏会话（[[Optional]] 包装 [[ncclLsaBarrierSession]]），纯 Rail 模式下为 `Absent`。',
        'outerGinBar': '按需构造的外层跨机 GIN 栅栏会话（[[Optional]] 包装 `ncclGinBarrierSession`），纯 LSA 模式下为 `Absent`。',
        'ncclBarrierSession_internal': '模板化设备端构造函数，分别用 `ginInit`、`innerInit`、`outerInit`（`Present` 或 `Absent`）就地初始化 3 个 [[Optional]] 成员。',
        'outerInit': '（由构造函数模板参数/形参提取出的索引键）对应传入构造函数用于初始化 `outerGinBar` 的 `Present`/`Absent` 构造参数包。',
    },
)

N[685] = dict(
    expect='ncclBarrierSession',
    zh='统一两级层次全局栅栏会话',
    key=True,
    brief='面向 World / LSA / Rail 的统一设备端跨卡同步入口：在多机多卡 World 模式下采用“先机内 LSA 汇聚 → 再跨机 Rail GIN 同步”两级层次栅栏，大幅压缩跨机通信量！',
    what=(
        '假如集群有 16 个节点 × 每节点 8 卡 = 128 卡，如果要做全局跨卡同步，让每张卡都发 127 个网络包会瞬间打爆网卡！\n\n'
        '`ncclBarrierSession` 用优雅的**两级正交分解（World = LSA × Rail）**解决扩展性问题：\n'
        '1. **第一级（`innerLsaBar`）**：先在每个节点内部 8 张卡之间经 NVLink/NVSwitch 极速完成 LSA 栅栏（带 Release 序）；\n'
        '2. **第二级（`outerGinBar`）**：同号轨道（如各节点的 GPU 0 与 GPU 0）之间经跨机 GIN 网络完成 16 节点同步（带 Acquire 序）；\n'
        '3. 只需一个统一调用 `bar.sync(coop, order, fence)`，根据构造时传入的是 [[ncclTeamTagWorld]]、[[ncclTeamTagLsa]] 还是 [[ncclTeamTagRail]]，自动执行对应层级！'
    ),
    life='作为不可拷贝 RAII 会话对象在 GPU 核函数内局部构造使用，析构时自动把各层最新 `epoch` 持久写回。',
    m={
        'ncclBarrierSession': '4 重载设备端构造函数：1 个全自定义版本（指定内外 Team、Handle 与 Multimem），以及分别接受 [[ncclTeamTagWorld]]、[[ncclTeamTagLsa]]、[[ncclTeamTagRail]] 的 3 个便捷版本。',
        'lsaBarrier': '访问器（`ncclLsaBarrierSession& lsaBarrier()`），直接暴露内层 LSA 栅栏会话引用以供高级用户单独调用 `arrive()`/`wait()`。',
        'ginBarrier': '访问器（`ncclGinBarrierSession& ginBarrier()`），直接暴露外层跨机 GIN 栅栏会话引用。',
        'sync': '统一层次同步接口（`void sync(Coop, cuda::memory_order, ncclGinFenceLevel)`）：先同步内层 LSA（若开启两层则降为 Release 序），再同步外层 GIN（若开启两层则降为 Acquire 序）并按 `fence` 刷新网络可见性。',
    },
)

N[762] = dict(
    expect='ncclLLA2AHandle',
    zh='低延迟全对全（LL-A2A）资源句柄',
    brief='记录机内对称低延迟全对全引擎在 `comm.resourceWindow` 中的缓冲起始偏移 `bufHandle` 与每 Block 单半区 16 字节槽位数 `nSlots`。',
    what=(
        '由 `ncclLLA2ACreateRequirement(nBlocks, nSlots, ...)` 申请并写入 [[ncclSymkDevComm.lsaLLA2A]]（或用户结构）。'
        '每个 Block 在 `resourceWindow` 中独享 `1 + 2 * nSlots` 个 16 字节（`uint4`）行：第 0 行专门持久保存当前 `epoch` 版本号，后面紧跟偶数轮与奇数轮两块大小为 `nSlots` 的乒乓双缓冲！'
    ),
    life='在 `ncclDevCommCreate()` 中填充，按值传给 [[ncclLLA2ASession]]。',
    m={
        'bufHandle': 'LL-A2A 缓冲在 `comm.resourceWindow` 中的起始偏移句柄（`ncclDevResourceHandle_t`，单位 128 字节）。',
        'nSlots': '每个 Block 单半区包含的 16 字节 `uint4` 槽位总数（`uint32_t`）；实际每 Block 占用 `1 + 2 * nSlots` 行以实现双缓冲乒乓复用。',
    },
)

N[763] = dict(
    expect='ncclLLA2ASession_internal',
    zh='LL-A2A 会话内部状态基类',
    brief='[[ncclLLA2ASession]] 的数据基类，维护双缓冲乒乓轮次 `epoch`、当前活跃半区偏移 `slotsOffset`、跨 8 字节切片步距 `pitch` 与多播配置。',
    what=(
        '为了支持任意大小的数据类型 `T`（甚至大于 8 字节的 16 字节 `BytePack`）同时又让多条线程访问连续槽位，'
        '`ncclLLA2ASession_internal` 引入了 `pitch = maxElts`：当 `sizeof(T)` 大于 8 字节时，同一元素的第 `u` 个 8 字节切片存放在 `slotsOffset + elt + u * pitch` 处！\n'
        '同时通过 `calcSlotOffset()` 根据 `epoch & 1` 自动在两块半区之间交替乒乓切换，彻底消除上一轮还没消费完就被下一轮覆盖的竞争！'
    ),
    life='作为 [[ncclLLA2ASession]] 的唯一基类存在于核函数栈/寄存器中。',
    m={
        'coop': '协作组实例（模板类型 `Coop`）。',
        'comm': '所属设备通信器的常量引用（[[ncclDevComm]] const&）。',
        'team': '参与机内 LL-A2A 交换的团队（通常为 LSA 团队 [[ncclTeam]]）。',
        'handle': '资源句柄副本（[[ncclLLA2AHandle]]）。',
        'block': '当前会话绑定的逻辑 Block 索引（`int`，通常即 `blockIdx.x`）。',
        'pitch': '同元素多 8 字节切片之间的槽位跨距（`int`，初始化为 `maxElts`）。',
        'multimem': '布尔开关（`bool`），启用时 `bcast()` 直接向多播地址发一条写指令同时广播给全组！',
        'mmHandle': '多播模式下的多播地址句柄（[[ncclMultimemHandle]]）。',
        'epoch': '当前 32 位轮次标志（`uint32_t`），构造时从第 0 行读出并加 2（跳过全 0 初始值防误判），每调用一次 `endEpoch()` 递增（遇 `-1u` 回绕时跳加 3 并先清零缓冲）。',
        'slotsOffset': '当前轮次活跃半区相对缓冲基址的 `uint4` 行偏移（`uint32_t`），由 `calcSlotOffset()` 实时缓存。',
        'calcSlotOffset': '设备端辅助函数：`block * (1 + 2 * handle.nSlots) + 1 + (epoch & 1) * handle.nSlots`，算出本 Block 当前乒乓半区的起始行号。',
    },
)

N[766] = dict(
    expect='ncclLLA2ASession',
    zh='对称低延迟全对全（LL-A2A）通信会话',
    key=True,
    brief='对称小消息极速集合通信的核心引擎！把 8 字节数据与 32 位 `epoch` 内联打包成 16 字节 `uint4` 原子收发，免去独立栅栏等待，支撑 `AllReduce_AGxLL_R` / `AllGather_LL` / `ReduceScatter_LL`！',
    what=(
        '在小消息（几 KB 到几十 KB）场景下，先写数据、再跑一次完整的 LSA 跨卡栅栏、最后再读数据会多出整整一趟 NVLink 往返延迟！\n\n'
        '`ncclLLA2ASession` 把 C07 LL 协议的精髓彻底搬进了对称内存设备 API：\n'
        '1. **数据即信号**：`send(peer, slot, data)` 直接把每 8 字节数据和两份 `epoch` 拼成 16 字节 `{lo, epoch, hi, epoch}`，通过 `st.volatile.v4.u32` 一次性写进邻居的对称收件箱；如果开了 `multimem`，`bcast()` 更是一条写指令发给全组！\n'
        '2. **零栅栏自旋接收 + 边收边归约**：`recv()` / `recvUnrolled()` 批量发出 `ld.volatile.v4.u32` 自旋检查所有标志位等于 `epoch` 即刻放行；`recvReduce()` 更是边等边把各邻居数据经 `eltToAcc` + `reduce`（如 C08 [[FuncSum]]）在寄存器里直接累加完毕！\n'
        '3. **安全乒乓翻页**：一轮交换结束后调用 `endEpoch(coop)` 切换到另一半缓冲并递增 `epoch`（接近 32 位上限回绕时自动协同清零旧槽防幽灵命中）！'
    ),
    life='在 `AllReduce_AGxLL*`、`AllGather_LL*`、`ReduceScatter_LL` 等对称低延迟核函数入口构造，退出时析构保存 `epoch`。',
    m={
        'ncclLLA2ASession': '设备端构造函数：绑定 `coop`/`comm`/`team`/`handle`/`block`/`maxElts`/`multimem`，从本 Block 首行读取持久化 `epoch` 并计算首轮 `slotsOffset`。',
        '~ncclLLA2ASession': '设备端析构函数：由 `thread_rank() == 0` 把 `epoch - 2` 写回首行持久化，再执行 `coop.sync()`。',
        'send': '单播发送函数（`void send(int peer, int slot, T data)`）：将数据按 8 字节切片加 `epoch` 标志直接 `st.volatile.v4.u32` 写进目标邻居的当前半区。',
        'bcast': '全组广播函数（`void bcast(int slot, T data)`）：若启用 `multimem` 则向多播地址发一条写指令；否则按 8 路循环展开轮询写入全部邻居的对应槽位。',
        'recv': '单元素接收函数（`T recv(int slot)`）：内部调用 `recvUnrolled`（范围 1..1）阻塞自旋直到数据连同 `epoch` 完整到达并返回。',
        'recvUnrolled': '批量展开接收函数（`void recvUnrolled(eltStart, eltCount, eltStride, vals)`）：把多个连续/等跨距槽位的 `ld.volatile.v4.u32` 打包并发轮询，充分利用 NVLink 访存并行度隐藏延迟！',
        'recvReduce': '流式接收并归约函数：按 `Unroll` 批大小调用 `recvUnrolled` 收取邻居数据，立即经 `eltToAcc`（如 FP16→FP32 升精度）和 `reduce` 归约算子在寄存器中累加返回最终结果。',
        'endEpoch': '结束本轮全对全并翻页（`void endEpoch(Coop)`）：检测 `epoch` 是否临近 `0xFFFFFFFF` 回绕（若是则全组协作清零本半区），同步后推进 `epoch` 并切到另一半双缓冲。',
    },
)

_ll_a2a_union(758, 'll_a2a__funcs.h:46', 'send', 'tmp', '在单播 `send()` 中，将待发送值 `data` 按每 8 字节一组拆成 `u32[u][0]` 和 `u32[u][1]`，用于拼入 `st.volatile.v4.u32`。')
_ll_a2a_union(759, 'll_a2a__funcs.h:66', 'bcast（Multimem 多播分支）', 'tmp', '在 `bcast()` 的 NVSwitch 多播分支中，将广播值 `data` 拆成 32 位词对以便发往多播地址 `bufmc`。')
_ll_a2a_union(760, 'll_a2a__funcs.h:78', 'bcast（单播循环分支）', 'tmp', '在 `bcast()` 的逐邻居单播展开分支中，将广播值 `data` 拆成 32 位词对，复用给所有目标邻居发送。')
_ll_a2a_union(761, 'll_a2a__funcs.h:168', 'recvUnrolled', 'val', '在 `recvUnrolled()` 确认所有 `epoch` 标志命中后，把读回的 `tmp[u][v].x` 与 `tmp[u][v].z` 写回 `u32` 并原位还原为强类型 `T` 存入 `elts[u]`。')


# ==============================================================================
# 第五部分：设备端网络卸载统一句柄（src/include/nccl_device/net_device.h，2 个类型）
# ==============================================================================

N[768] = dict(
    expect='ncclNetDeviceType',
    zh='设备端网络卸载类型枚举',
    brief='定义底层网卡插件向 GPU 暴露的 4 种设备端协同卸载模式：纯主机驱动、网卡硬件解包（C07）以及两种 GPU 发起网络后端（C16 GIN Proxy / GDAKI）。',
    what=(
        '当底层网络插件与 GPU 直接联动时，需要通过本枚举明确双方约定的设备端协议类型：\n'
        '- 传统跨机通信走 `HOST`（完全由 Host Proxy 驱动网卡）；\n'
        '- 支持乱序直接落盘的高端网卡走 `UNPACK`（对接第 7 章 `unpackNetDeviceHandle` / `loadMeta`）；\n'
        '- 第 15/16 章新一代 GPU 自主发起跨机 RDMA 则分为 Proxy 协助模式 `GIN_PROXY` 和网卡直接门铃卸载模式 `GIN_GDAKI`！'
    ),
    life='记录在 [[ncclNetDeviceHandle_v7_t.netDeviceType]] 与 [[ncclDevComm.ginTypes]] 中，用于运行时分发设备端网络路径。',
    m={
        'NCCL_NET_DEVICE_HOST': '值为 `0`，无设备端网络卸载，所有网络收发完全由 Host 侧 Proxy 线程完成。',
        'NCCL_NET_DEVICE_UNPACK': '值为 `1`，启用网卡接收端硬件解包卸载（对接 C07 `network/unpack/unpack_defs.h`）。',
        'NCCL_NET_DEVICE_GIN_PROXY': '值为 `2`，GPU 发起网络（GIN）的 Proxy 协助后端：GPU 把描述符写进共享队列，由 Host Proxy 线程转发给常规 Verbs 网卡（详见第 16 章）。',
        'NCCL_NET_DEVICE_GIN_GDAKI': '值为 `3`，GPU 发起网络（GIN）的 GDAKI（GPUDirect Async Kernel-Initiated）纯硬件直驱后端：GPU 核函数直接写网卡 WQE 与按响 Doorbell，全程零 CPU 介入（详见第 16 章与第 23/24 章 DOCA/MLX5）！',
    },
)

N[769] = dict(
    expect='ncclNetDeviceHandle_v7_t',
    zh='设备端网络卸载通用句柄（v7–v11）',
    brief='网卡插件向 NCCL 移交设备侧卸载上下文的统一跨版本接口结构（`v7` 至 `v11` 及 `ncclNetDeviceHandle_t` 均指向本定义）。',
    what=(
        '无论底层是第 7 章的网卡解包插件，还是第 16 章的 GIN Proxy/GDAKI 网卡插件，建连完成后都通过 `ncclNetDeviceHandle_v7_t` 把显存中的设备句柄指针 `handle`、版本号和是否仍需 Proxy 线程推进的标志交给 NCCL 核心层，实现插件版本向后兼容。'
    ),
    life='在网络建连阶段由网络插件填充并返回，传递给 GPU 侧连接或 [[ncclDevComm.ginHandles]]。',
    m={
        'netDeviceType': '卸载模式类型（[[ncclNetDeviceType]]），区分 Host、Unpack、GIN Proxy 或 GIN GDAKI。',
        'netDeviceVersion': '设备卸载协议版本号（`int`，如 `NCCL_NET_DEVICE_UNPACK_VERSION == 0x7`），NCCL 启动时会校验插件与核函数版本是否匹配。',
        'handle': '指向实际设备端卸载上下文结构体的不透明指针（`void*`，如 C07 的 `unpackNetDeviceHandle` 或 C16 的 GIN 设备上下文）。',
        'size': '`handle` 所指向设备端上下文结构体的字节大小（`size_t`）。',
        'needsProxyProgress': '整型标志（`int`）：非 0 表示尽管有设备端交互，仍需保留 Host 侧 Proxy 进度线程参与推进（例如 `GIN_PROXY` 或需要 Proxy 回收完成队列的模式）。',
    },
)


# ==============================================================================
# 第六部分：设备端元编程与无异常 Optional 工具库（src/include/nccl_device/utility.h，14 个类型）
# ==============================================================================

N[771] = dict(
    expect='ValueAsType',
    zh='编译期常量值转类型包装器',
    brief='类似 `std::integral_constant` 的极简 CUDA 友好模板：把任意编译期常量值 `value_` 封装成一个独立类型，用于函数重载分发与模板元编程。',
    what='因为 CUDA 设备端代码尽量避免依赖体积庞大的 `[type_traits]` 标准库头文件，`nccl::utility` 自己用一行代码实现了轻量版的编译期值包装器。',
    life='纯编译期零开销标签类型。',
    m={
        'value': '静态编译期常量（`static constexpr T`），保存传入的模板非类型参数 `value_`。',
    },
)

N[772] = dict(
    expect='匿名联合体@utility.h:102',
    zh='4GB 步长指针高位直加联合体',
    brief='`nccl::utility::add4G(T base, int delta4G)` 内部的局部匿名联合体：直接把 64 位指针的高 32 位 `u32[1]` 加上 `delta4G`，用一条 32 位加法指令完成 `delta4G * 4GB` 地址跳跃！',
    what=(
        '这是对称内存寻址里极其惊艳的微架构小技巧！'
        '因为 `lsaFlatBase` 中相邻两张卡的虚拟空间跨度 `bigSize` 严格是 **4GB（2 的 32 次方字节）的整数倍**，所以 `base + delta4G * 4GB` 根本不会影响 64 位地址的低 32 位，也不会产生任何低位进位！\n\n'
        '通过这个联合体把 64 位指针 `tmp` 看成一对 32 位整数 `u32[2]`，直接执行 `u32[1] += delta4G`，省掉了 64 位移位与 64 位双指令加法，在小端序 GPU 上只需**单条 32 位 `IADD3` 指令**就跳到了邻居卡的显存！'
    ),
    life='作为内联函数 `add4G()` 的局部寄存器联合体，高频出现在 `ncclGetLocalPointer` / `ncclGetLsaPointer` / `ncclGetPeerPointer` 中。',
    m={
        'u32': '64 位地址的上下 32 位视图（`uint32_t[2]`），小端序下 `u32[0]` 为低 32 位，`u32[1]` 为高 32 位（每加 1 恰好代表 4GB 偏移）。',
        'tmp': '原始指针或 64 位整型视图（模板类型 `T`），输入 `base` 并返回加上 `delta4G * 4GB` 后的新地址。',
    },
)

_load_const_union(773, 'utility.h:308', 1, 'uint8_t', '单字节粒度')
_load_const_union(774, 'utility.h:312', 2, 'uint16_t', '2 字节半字粒度')
_load_const_union(775, 'utility.h:316', 4, 'uint32_t', '4 字节单字粒度')
_load_const_union(776, 'utility.h:320', 8, 'uint64_t', '8 字节双字粒度')
_load_const_union(777, 'utility.h:324', 16, 'ulonglong2', '16 字节 128 位超宽向量粒度')

N[778] = dict(
    expect='IntSeq',
    zh='编译期整数序列标签',
    brief='轻量版 `std::integer_sequence`，用于在编译期携带展开下标列表 `0, 1, ..., N-1`，配合 [[Present]] 把打包参数解包传给 [[Optional]] 内部对象的构造函数。',
    what='在 CUDA 设备端替代 C++14 `[utility]` 中的 `std::index_sequence`，完全不依赖标准库即可实现参数包索引展开。',
    life='纯编译期空类型标签，无运行时成员。',
    m={},
)

N[779] = dict(
    expect='IntSeqUpTo',
    zh='编译期整数序列生成器主模板',
    brief='通过递归继承从 `m` 递增到 `n`，在编译期自动拼出 `0, 1, ..., n-1` 对应的 [[IntSeq]] 序列类型。',
    what='每次递归把当前计数 `m` 追加到参数包末尾并继承 `IntSeqUpTo[n, m+1, i..., m]`，直到 `m == n` 命中终止特化导出 `Type`。',
    life='纯编译期递归元函数，无运行时开销。',
    m={},
)

N[780] = dict(
    expect='IntSeqUpTo<n, n, i...>',
    zh='编译期整数序列生成器终止特化',
    brief='[[IntSeqUpTo]] 当递归计数达到 `m == n` 时的终止特化，正式导出生成的 `IntSeq` 类型别名 `Type`。',
    what='结束 [[IntSeqUpTo]] 的编译期递归，供 [[Optional]] 构造函数用 `IntSeqUpTo[sizeof...(Arg), 0]::Type()` 拿到展开索引序列。',
    life='纯编译期终止特化。',
    m={
        'Type': '生成的整数序列类型别名（`using Type = IntSeq[i...]`）。',
    },
)

N[781] = dict(
    expect='Present<>',
    zh='空构造参数包特化',
    brief='[[Present]] 在 0 个构造参数时的空特化，代表“启用 [[Optional]] 并调用目标类型的默认无参构造函数”。',
    what='同时也是递归模板 `Present[H, T...]` 剥离到最后一个参数后的递归终点。',
    life='纯编译期空参数包类型。',
    m={},
)

N[782] = dict(
    expect='Present<H, T...>',
    zh='变长就地构造参数包',
    brief='类似微型 `std::tuple`，把任意个数和类型的构造实参按完美转发引用打包起来，传给 [[Optional]] 实现不可拷贝对象的**就地构造（in-place construction）**！',
    what=(
        '像 [[ncclLsaBarrierSession]] 这种 RAII 会话类为了防止重复析构把拷贝构造函数给 `= delete` 掉了，'
        '因此没法先在外面构造好再传进 `Optional` 拷贝进去！'
        '`nccl::utility::present(args...)` 先把参数引用轻轻打包进 `Present[H, T...]`，交给 [[Optional]] 构造函数后再利用 [[IntSeq]] 逐项按索引 `get()` 取出，直接在 `Optional` 内部的 `union { T thing; }` 里就地构造目标对象，零拷贝零移动！'
    ),
    life='仅在调用 `Optional` 构造函数的表达式期间作为临时转发元组存在，编译期内联后完全消除。',
    m={
        'h': '当前参数包头部的第一个参数（常为右值/左值转发引用，类型 `H`）。',
        't': '剩余参数构成的递归尾包（`Present[T...]`）。',
        'get': '第 0 号参数提取函数（`H get(IntSeq[0])`），通过 `static_cast[H](h)` 完美转发返回头部参数 `h`。',
        'decltype': '（对应源码第 `i` 号递归参数提取函数 `template[int i] decltype(auto) get(IntSeq[i])`）递归调用 `t.get(IntSeq[i-1]{})` 取出第 `i` 个构造参数。',
    },
)

N[783] = dict(
    expect='Absent',
    zh='Optional 空状态标签',
    brief='传给 [[Optional]] 构造函数的空标签类型，显式表示“不构造内部对象（`present = false`）”。',
    what='在 [[ncclBarrierSession]] 的 `Lsa` / `Rail` 单层构造函数中，用 `Absent()` 跳过不需要的另一层栅栏构造。',
    life='纯编译期空标签类型。',
    m={},
)

N[784] = dict(
    expect='Optional',
    zh='CUDA 设备端就地构造可选容器',
    brief='轻量版 `std::optional`，专门针对 CUDA 设备端打造：通过无名 `union { T thing; }` 支持不可拷贝、无默认构造的 RAII 会话对象按需就地构造与析构！',
    what=(
        '标准库的 `std::optional` 在旧版 CUDA/设备代码中可用性受限且难以控制就地构造开销。'
        '`nccl::utility::Optional` 用极简的 `bool present` + `union { T thing; }` 解决了 [[ncclBarrierSession_internal]] 的核心痛点：\n'
        '- 传入 [[Absent]] 时，只设 `present = false`，完全不触碰 `thing` 的构造函数；\n'
        '- 传入 [[Present]] 时，在成员初始化列表里直接原地调用 `thing{args...}` 就地构造（即使 `T` 禁用了拷贝和移动构造也能完美编译！）；\n'
        '- 析构时检查 `if (present) thing.~T();`，精准只析构真正构造过的层！'
    ),
    life='被 [[ncclBarrierSession_internal]] 用来按需持有 `gin`、`innerLsaBar` 和 `outerGinBar`。',
    m={
        'present': '布尔标志（`bool`），标记内部对象 `thing` 是否已经被构造激活。',
        'thing': '嵌套在无名 `union` 内的目标对象存储区（模板类型 `T`），仅当 `present == true` 时有效。',
        'Optional': '多重载构造函数组：无参/`Absent` 构造空状态；接受 [[Present]] 参数包时借助 [[IntSeqUpTo]] 解包并就地构造 `thing`。',
        '~Optional': '析构函数：仅当 `present == true` 时显式调用 `thing.~T()` 触发 RAII 清理（如写回栅栏 `epoch`）。',
    },
)


# ==============================================================================
# 第七部分：对称集合通信核函数调度参数与原语（sym_kernels.h & symmetric/primitives.cuh，13 个类型）
# ==============================================================================

N[1062] = dict(
    expect='ncclSymkKernelId',
    zh='对称集合通信核函数算法标识枚举',
    key=True,
    brief='列出 NCCL 2.28 基于 Device API 实现的全部 12 种对称集合通信核函数变体（覆盖 AllReduce / AllGather / ReduceScatter 的 LL、直连 LD/ST、NVSwitch 多播 LDMC/STMC 与跨机混合路径），可由 [[env:NCCL_SYM_KERNEL]] 强制指定！',
    what=(
        '传统 NCCL 靠“算法（Ring/Tree/NVLS）× 协议（LL/LL128/Simple）”二维矩阵挑核函数；'
        '而对称核函数直接按**底层硬件指令动作**命名了 12 种高度特化的极速核函数，Host 侧 `ncclSymkPickKernel()` 会结合代价模型（带宽 + 延迟 + SM 数量，受 [[env:NCCL_SYM_CTAS]] 控制）自动挑出最快的一个：\n\n'
        '- **命名字母解码指南（初学者秒懂！）**：\n'
        '  - `LL`：走 [[ncclLLA2ASession]] 低延迟内联 Flag 全对全通道（小消息极速）；\n'
        '  - `MC`：启用 Hopper/Blackwell NVSwitch 硬件多播（`LLMC` = 多播 LL 广播，`LDMC` = `multimem.ld_reduce` 交换机硬件归约读，`STMC` = `multimem.st` 交换机硬件多播写！）；\n'
        '  - `LD` / `ST`：通过 [[ncclSymPtr.lsaPtr]] 直接 NVLink 单播 `Load` 拉取邻居数据或 `Store` 推送到邻居显存；\n'
        '  - `RS` / `AG` / `AR` / `R`：分别代表 ReduceScatter、AllGather、AllReduce、Reduce 阶段；\n'
        '  - `Net`：结合跨机网络（GIN/Net）进行多机协同！'
    ),
    life='由 `ncclSymkPickKernel()` 选出，再经 `ncclSymkGetKernelPtr(kernelId, red, ty)` 查表获得对应的 CUDA 核函数指针并提交给 [[ncclKernelPlan]] 启动。',
    sections={
        'ncclSymkKernelId_AllReduce_AGxLL_R': 'AllReduce 对称核函数（5 种）',
        'ncclSymkKernelId_AllGather_LL': 'AllGather 对称核函数（4 种）',
        'ncclSymkKernelId_ReduceScatter_LL': 'ReduceScatter 对称核函数（3 种）',
        'ncclSymkKernelId_Count': '枚举总数哨兵',
    },
    m={
        'ncclSymkKernelId_AllReduce_AGxLL_R': '小消息单播低延迟 AllReduce：先用 [[ncclLLA2ASession]] 把各卡完整数据做 LL AllGather 互发（`AGxLL`），再在每卡本地寄存器归约（`R`），仅需一跳延迟！',
        'ncclSymkKernelId_AllReduce_AGxLLMC_R': '小消息多播低延迟 AllReduce：同上，但广播阶段使用 NVSwitch 多播写（`LLMC`）一次发给所有 LSA 邻居，进一步压低写压力与延迟。',
        'ncclSymkKernelId_AllReduce_RSxLD_AGxST': '中大消息机内直连 AllReduce（无多播）：两阶段——先每卡负责自己那份切片，直接 NVLink `Load` 各邻居数据归约（`RSxLD`），再直接 `Store` 广播回各邻居（`AGxST`），全程零中间环缓冲拷贝！',
        'ncclSymkKernelId_AllReduce_RSxLDMC_AGxSTMC': '中大消息 NVSwitch 多播 AllReduce（Hopper/Blackwell 机内终极王者！）：先一条 `multimem.ld_reduce` 由交换机算完归约（`RSxLDMC`），再一条 `multimem.st` 由交换机广播写回所有卡（`AGxSTMC`）！',
        'ncclSymkKernelId_AllReduce_RSxNet_ARxMC_AGxNet': '多机混合对称 AllReduce：先跨机网络 ReduceScatter（`RSxNet`），再机内 NVSwitch 多播 AllReduce（`ARxMC`），最后跨机网络 AllGather（`AGxNet`）。',
        'ncclSymkKernelId_AllGather_LL': '小消息单播 LL-A2A AllGather：通过 [[ncclLLA2ASession]] 低延迟互发收齐全部切片。',
        'ncclSymkKernelId_AllGather_LLMC': '小消息多播 LL-A2A AllGather：用 NVSwitch 多播方式发送 LL-A2A 槽位，一写多收。',
        'ncclSymkKernelId_AllGather_ST': '中大消息直连单播 AllGather：经 [[ncclSymPtr.lsaPtr]] 直接把本地切片向量化 `Store` 到每个 LSA 邻居的输出窗口对应偏移处。',
        'ncclSymkKernelId_AllGather_STMC': '中大消息多播 AllGather：经 `multimem.st` 一条多播写直接把本地切片同步落盘到所有 LSA 邻居输出窗口。',
        'ncclSymkKernelId_ReduceScatter_LL': '小消息 LL-A2A ReduceScatter：通过 [[ncclLLA2ASession]] 把各自归属分片发给目标卡并流式 `recvReduce` 归约。',
        'ncclSymkKernelId_ReduceScatter_LD': '中大消息直连单播 ReduceScatter：目标卡通过 `lsaPtr` 直接 `Load` 所有邻居对应分片并在本地寄存器归约写回。',
        'ncclSymkKernelId_ReduceScatter_LDMC': '中大消息 NVSwitch 多播 ReduceScatter：目标卡直接对多播地址发起 `multimem.ld_reduce` 由交换机一次性算完自己那份分片的归约结果！',
        'ncclSymkKernelId_Count': '枚举计数哨兵（当前值为 `12`），用于静态数组定长与位掩码校验。',
    },
)

N[1063] = dict(
    expect='ncclSymkDevComm',
    zh='对称核函数专用设备通信器包',
    brief='打包基础 [[ncclDevComm]] 与对称核函数内建的机内低延迟通道句柄 [[ncclLLA2AHandle]]，直接内嵌在每次核函数启动参数 [[ncclSymkDevWorkArgs.kcomm]] 中。',
    what='对称集合核函数是构建在通用 Device API 之上的“官方一等用户”：除了基础的 `ncclDevComm`（含 LSA 栅栏与多播）外，额外只需要一个固定大小的 `lsaLLA2A` 句柄用于全部 `*_LL` / `*_LLMC` 小消息核函数，二者打包即成 `ncclSymkDevComm`。',
    life='由 `ncclSymkInitOnce()` 调用 `ncclDevCommCreate()` 构造并保存在 [[ncclSymkState.kcomm]]，每次发核函数时按值拷入 [[ncclSymkDevWorkArgs.kcomm]]。',
    m={
        'devComm': '底层设备端通信器实例（[[ncclDevComm]]），提供拓扑倒数、多播、LSA/Rail 栅栏与 GIN 能力。',
        'lsaLLA2A': '为对称核函数预分配的机内 LL-A2A 资源句柄（[[ncclLLA2AHandle]]，按 `ncclSymkMaxBlocks` 与 `ncclSymkLLMaxSlots()` 配置）。',
    },
)

N[1064] = dict(
    expect='ncclSymkState',
    zh='通信器级对称核函数子系统状态',
    brief='内嵌在 [[ncclComm]]（`comm->symkState`）中的轻量状态块，记录对称核函数子系统是否已完成惰性初始化，并缓存建好的 [[ncclSymkDevComm]]。',
    what='为了不在普通非对称通信场景下白白分配 LL-A2A 与对称栅栏显存，`ncclSymkState` 直到第一次有任务命中对称窗口路径时才由 `ncclSymkInitOnce()` 触发初始化。',
    life='内嵌在 [[ncclComm]] 中，随首次对称集合调用初始化，在通信器销毁阶段由 `ncclSymkFinalize()` 释放 `kcomm.devComm`。',
    m={
        'initialized': '布尔标志（`bool`），标记 `kcomm` 是否已经完成一次性初始化。',
        'kcomm': '缓存的对称核函数设备通信器包（[[ncclSymkDevComm]]），供所有后续对称核函数启动零开销复用。',
    },
)

N[1065] = dict(
    expect='ncclSymkChannelWorkRange',
    zh='对称核函数单通道工作切片终点描述符',
    brief='仅用 4 字节（`workHi` + 16 位定点比例 `fracHi`）精确描述某一个 CTA（Channel/Block）负责的任务范围终点！前一个 CTA 的终点就是当前 CTA 的起点。',
    what=(
        '当一个对称核函数批量融合了多个集合任务（`nWorks` 个 [[ncclSymkDevWork]]），并由 `nChannels` 个 CTA 并行分摊时，怎么用极少的常量内存字节把负载精准切分给每个 CTA？\n\n'
        'NCCL 用了超紧凑的**累积终点编码**（每个 CTA 只占 4 字节！）：\n'
        '- CTA `b` 只需查 `channelWorkRange[b - 1]` 就知道自己的起始任务号 `workLo` 和起始位置比例 `fracLo`；\n'
        '- 再查 `channelWorkRange[b]` 就知道自己的结束任务号 `workHi` 和结束位置比例 `fracHi`；\n'
        '- 实际元素下标按 `NCCL_SYM_KERNEL_CELL_SIZE`（1024 字节对齐单元）换算：`((frac * nCells) >> 16) * EltPerCell`，既绝对不会出现边界重叠或漏元素，又保证每个切片严格对齐 1024 字节高速访存边界！'
    ),
    life='紧跟在 [[ncclSymkDevWorkArgs]] 结构体之后的 16 字节对齐数组区中，由 Host 规划器填充，被 GPU 侧 [[ncclSymkArgsHandler]] 读取解码。',
    m={
        'workHi': '16 位无符号整数（`uint16_t`），本 CTA 负责的最后一个 [[ncclSymkDevWork]] 的闭区间下标。',
        'fracHi': '16 位定点比例值（`uint16_t`，实际计算时 `+ 1` 映射到 `(0, 65536]` 即 `(0.0, 1.0]`），表示本 CTA 在 `workHi` 任务中的精确结束比例；若为 `0xFFFF` 则恰好覆盖到该任务末尾，下一个 CTA 自动步进到 `workHi + 1` 的开头。',
    },
)

N[1066] = dict(
    expect='ncclSymkDevWork',
    zh='对称集合通信单个任务设备描述符',
    key=True,
    brief='16 字节对齐的单个对称集合任务参数包——地位对应传统路径第 5 章的 [[ncclDevWorkColl]]，但把裸指针换成了对称窗口 `inputWin`/`outputWin` 与精确字节偏移！',
    what=(
        '当第 4 章规划器（[[ncclKernelPlanner]]）把一个或多个集合任务 [[ncclTaskColl]] 判定为适合走对称核函数后，'
        '会调用 `ncclSymkMakeDevWork()` 为每个任务生成一个 `ncclSymkDevWork`，紧跟在 `channelWorkRange[]` 之后一并打进 [[ncclSymkDevWorkArgs4K]] 送进 GPU 常量内存！\n\n'
        '由于输入输出都是对称窗口（[[ncclWindow_vidmem]]*），GPU 核函数不需要任何通道环形缓冲描述，直接用 `ncclSymPtr(inputWin, inputOff)` 就能读写全集群所有邻居的显存！'
    ),
    life='由 Host 侧 `ncclSymkMakeDevWork()` 填充在 [[ncclSymkDevWorkArgs]] 尾部数组中，被 GPU 侧 [[ncclSymkArgsHandler]] 逐个迭代消费。',
    m={
        'redOpArg': '64 位归约附加标量参数（`uint64_t`，如 PreMulSum 系数、MinMax 掩码或 Avg 除数；要求全通信域各卡完全一致）。',
        'nElts': '本集合任务的元素总数（`size_t`；对 AllGather/ReduceScatter 常对应单卡或总切片元素数）。',
        'inputWin': '输入缓冲区所属的设备侧对称窗口句柄（[[ncclWindow_vidmem]]*）。',
        'outputWin': '输出缓冲区所属的设备侧对称窗口句柄（[[ncclWindow_vidmem]]*）。',
        'inputOff': '输入数据相对 `inputWin` 起始地址的字节偏移（`size_t`，等于用户原始偏移加上跨批分片偏移）。',
        'outputOff': '输出数据相对 `outputWin` 起始地址的字节偏移（`size_t`）。',
        'rootRank': '带根集合操作（如 Broadcast / Reduce）的根 Rank 编号（`uint64_t`）。',
        'sChannelId': '16 位位域（`uint64_t : 16`），在融合多任务（Fused）场景下，负责处理本 work 的起始 CTA/Channel 编号。',
        'nChannels': '16 位位域（`uint64_t : 16`），负责分担本 work 的连续 CTA/Channel 数量（配合 `sChannelId` 供 `getWorkRangeFused()` 算出本 CTA 在本任务里的局部编号 `block` 与总数 `nBlocks`）。',
        'padding': '32 位保留填充位域（`uint64_t : 32`），使整个结构体严格对齐 16 字节边界。',
    },
)

N[1067] = dict(
    expect='ncclSymkDevWorkArgs',
    zh='对称核函数紧凑变长启动参数头',
    key=True,
    brief='16 字节对齐的对称核函数参数包头部，后面在同一块连续内存中紧跟 `channelWorkRange[nChannels]` 与 `ncclSymkDevWork[nWorks]`，直接通过 CUDA 常量参数区传给核函数！',
    what=(
        '传统 NCCL 核函数需要先把 [[ncclDevWorkColl]] 拷贝到全局显存 FIFO 再让每个 Block 开机搬进共享内存；'
        '而对称核函数直接把 `kcomm`、`channelWorkRange[]` 和全部 `ncclSymkDevWork[]` 按 16 字节对齐紧致拼成一块不超过 4KB 的内存（见 [[ncclSymkDevWorkArgs4K]]），'
        '通过 CUDA `__grid_constant__` **按值直接塞进 GPU 硬件常量参数内存**，核函数一启动零显存读延迟即可立刻开工！'
    ),
    life='由 Host 规划器按 `calcArgsSize(nChannels, nWorks)` 计算大小并填充到 [[ncclSymkDevWorkArgs4K]] 中，按值传入对称 CUDA 核函数并由 [[ncclSymkArgsHandler]] 解码。',
    m={
        'kcomm': '内嵌的对称核函数设备通信器包（[[ncclSymkDevComm]]），核函数可直接访问 `devComm` 和 `lsaLLA2A`。',
        'nMaxChannels': '本次核函数启动分配的最大通道/CTA 数（`int`），用于定位尾部 `ncclSymkDevWork[]` 数组的起始偏移。',
        'calcArgsSize': 'Host 侧 `constexpr` 静态辅助函数：精确计算“头部（16B 对齐）+ `nChannels` 个 `ncclSymkChannelWorkRange`（16B 对齐）+ `nWorks` 个 `ncclSymkDevWork`”的总字节数。',
        'getWorkRange': 'Host/Device 通用偏移计算函数：返回紧跟在头部之后 16 字节对齐的 [[ncclSymkChannelWorkRange]] 数组首指针（另有配套 `getWorks(nChannels)` 定位任务数组）。',
    },
)

N[1068] = dict(
    expect='ncclSymkDevWorkArgs4K',
    zh='对称核函数 4KB 常量传参联合体',
    brief='把 [[ncclSymkDevWorkArgs]] 及其变长尾部数组装进固定 4096 字节缓冲的联合体，刚好卡在 CUDA 核函数参数空间（4KB/32KB 常量内存）的黄金容量上限内！',
    what=(
        'CUDA 允许把最多 4KB（旧架构标准上限，新架构更高）的核函数参数直接通过驱动常量缓冲按值传递给 GPU，无需额外做一次 `cudaMemcpyAsync`！'
        'Host 侧把 [[ncclSymkDevWorkArgs]] 头部加上紧随其后的 `channelWorkRange[]` 与 `ncclSymkDevWork[]` 填进 `buf4K[4096]` 内，按值传参启动核函数，最大限度压低 Launch 延迟！'
    ),
    life='在 Host 侧构造对称核函数 [[ncclKernelPlan]] 时填充（或作为核函数按值参数容器），提交给 CUDA Driver/Runtime 启动。',
    m={
        'args': '结构化头部视图（[[ncclSymkDevWorkArgs]]），用于直接读写 `kcomm`、`nMaxChannels` 及调用 `getWorkRange()`/`getWorks()`。',
        'buf4K': '4096 字节原始字符数组视图（`char[4096]`），提供固定 4KB 体积以承载头部之后的变长 `channelWorkRange[]` 与 `ncclSymkDevWork[]` 数组。',
    },
)

N[427] = dict(
    expect='ncclSymkArgsHandler',
    zh='对称核函数设备端参数解码与任务分发器',
    key=True,
    brief='运行在每个对称集合核函数最前端的轻量解码器：解析 [[ncclSymkDevWorkArgs]]，按 `blockIdx.x` 计算本 CTA 的元素切片起止索引，并以高阶回调 `forEachWork`/`singleWork` 驱动真正的数据搬运与归约！',
    what=(
        '所有 12 种对称集合核函数（`allreduce.cuh` / `allgather.cuh` / `reducescatter.cuh`）在开头做的第一件事都是一模一样的：构造一个 `ncclSymkArgsHandler handler(args)`！\n\n'
        '它替各具体算法把所有繁琐的索引换算全部包圆：\n'
        '1. **解包定位**：从常量参数 `args` 抽出 `comm`、`lsaLLA2A`、`channelWorkRange` 与 `devWork` 指针；\n'
        '2. **精准切片（`getWorkRange` / `getWorkRangeFused`）**：把 [[ncclSymkChannelWorkRange]] 里的 16 位定点分数还原成按 1024 字节 Cell 对齐的 `[indexLo, indexHi)`；如果多个 CTA 共同融合处理同一个大任务，则算出当前 CTA 在该任务里的局部编号 `block` 与总块数 `nBlocks`；\n'
        '3. **优雅回调（`forEachWork` / `singleWork`）**：自动构造带好偏移的对称输入/输出指针 [[ncclSymPtr]]，逐任务回调算法 Lambda！'
    ),
    life='在每个对称集合通信 CUDA 核函数入口作为栈/寄存器局部变量构造，贯穿整个核函数任务遍历阶段。',
    m={
        'comm': '设备通信器常量引用（[[ncclDevComm]] const&），指向 `args->kcomm.devComm`。',
        'lsaLLA2A': '内建 LL-A2A 句柄常量引用（[[ncclLLA2AHandle]] const&），指向 `args->kcomm.lsaLLA2A`。',
        'channelWorkRange': '指向常量参数区中各通道工作终点数组（[[ncclSymkChannelWorkRange]]*）的指针。',
        'devWork': '指向常量参数区中全部集合任务描述符数组（[[ncclSymkDevWork]]*）的指针。',
        'nRanks_rcp32': '从 `comm.nRanks_rcp32` 缓存到本地寄存器的总 Rank 数 32 位乘法倒数，供内部算法快速整除/取模。',
        'ncclSymkArgsHandler': '设备端构造函数：绑定 `args->kcomm` 引用并调用 `getWorkRange()` / `getWorks()` 初始化数组指针。',
        'getWorkRange': '核心切片解码函数：输入 `block`（即 `blockIdx.x`），结合前驱通道终点与本通道终点，输出本 CTA 的起止任务号 `workLo..workHi` 及按 1024B Cell 对齐的起止元素下标 `indexLo`/`indexHi`。',
        'getWorkRangeFused': '多通道协同（Fused）切片解码函数：当本 CTA 落在 `dw.sChannelId .. dw.sChannelId + dw.nChannels - 1` 区间内时，算出相对块号 `block`、总块数 `nBlocks` 以及本组共同覆盖的总元素区间 `[indexLo, indexHi)`。',
        'forEachWork': '多任务遍历分发模板：按 `blockIdx.x` 遍历 `[workLo .. workHi]` 中全部任务，为每个任务拼好偏移后的输入/输出 [[ncclSymPtr]] 并回调算法函数 `fn(...)`。',
        'singleWork': '单任务极速分发模板：当已知本 CTA 仅处理单个任务时省去循环与融合判断，直接解码一次并回调 `fn(...)`。',
    },
)

N[428] = dict(
    expect='ncclSymkAccumType',
    zh='对称核函数寄存器累加类型萃取主模板',
    brief='根据归约模板 `Red`、元素类型 `T` 及是否走 NVSwitch 硬件多播 `nvls`，在编译期决定对称核函数本地寄存器累加器采用的数据类型；默认保持原类型 `T`。',
    what=(
        '当对称核函数走本地直连 Load + 寄存器累加（`nvls == false`）且归约算子为 [[FuncSum]] 时，低精度浮点（FP16/BF16/FP8）需要升格到 `float` 累加保精度（见下面 4 个特化）；'
        '而当走 NVSwitch 多播（`nvls == true`，交换机硬件自己带 `.acc::f32` / `.acc::f16` 高精度累加），或算子的 `opArg` 依赖原始类型（如整数 MinMax、[[FuncSumPostDiv]]、[[FuncPreMulSum]]）时，则命中本主模板原样保留 `Type = T`！'
    ),
    life='纯编译期类型萃取主模板，在 `src/device/symmetric/` 各核函数中配合 C08 [[Apply_Cast]] 与 [[Apply_Reduce]] 静态选用累加精度。',
    m={
        'Type': '累加器类型别名（`using Type = T`），默认与输入元素类型一致。',
    },
)

_symk_accum_spec(429, 'ncclSymkAccumType<FuncSum, __half, false>', '__half', '16 位半精度浮点 FP16')
_symk_accum_spec(430, 'ncclSymkAccumType<FuncSum, __nv_bfloat16, false>', '__nv_bfloat16', '16 位脑浮点 BF16')
_symk_accum_spec(431, 'ncclSymkAccumType<FuncSum, __nv_fp8_e4m3, false>', '__nv_fp8_e4m3', '8 位浮点 FP8 E4M3')
_symk_accum_spec(432, 'ncclSymkAccumType<FuncSum, __nv_fp8_e5m2, false>', '__nv_fp8_e5m2', '8 位浮点 FP8 E5M2')
