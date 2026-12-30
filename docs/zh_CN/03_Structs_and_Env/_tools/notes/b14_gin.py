# -*- coding: utf-8 -*-
"""b14_gin：第 16 章（GPU 发起网络 GIN：Host 控制面、设备公共 API、跨机栅栏与 Proxy/GDAKI 双后端协议，50 个类型、244 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/gin/gin_host.h、src/gin/gin_host_proxy.cc、
src/transport/gdaki/gin_host_gdaki.cc、src/include/nccl_device/gin.h、gin_barrier.h、
gin/gin_device_common.h、gin/gin_device_host_common.h、gin/proxy/*、gin/gdaki/* 等 11 个文件）核实编写。"""

CHAPTER_INTRO = {
    'C16': (
        '在第 15 章（C15）中，我们看到 GPU 核函数借助对称窗口（[[ncclWindow_vidmem]]）和 [[ncclSymPtr]] 可以在节点内（LSA 域）直接通过 NVLink / NVSwitch 读写邻居显存；'
        '但一旦要**跨越机器边界（多节点集群）**，GPU 线程不能直接用普通指针解引用另一台服务器的显存，传统做法必须回到 Host 侧由 CPU Proxy 线程发包！\n\n'
        '为了彻底打破这堵墙，NCCL 2.28 引入了 **GIN（GPU-Initiated Networking，GPU 发起网络）** 子系统（本章共 50 个类型、覆盖 11 个源码文件，由 [[env:NCCL_GIN_ENABLE]] / [[env:NCCL_GIN_TYPE]] 控制）：'
        '让 **GPU 核函数自己直接向跨机远端显存窗口发起单边 RDMA `put` / `putValue` / `signal`，并轮询本地信号（Signal）与完成计数器（Counter）**，完美对接第 15 章的 [[ncclDevComm]]、[[ncclGinBarrierHandle]] 与 [[ncclBarrierSession]]！\n\n'
        '为了兼容不同硬件环境，GIN 在同一套设备端公共 API 之下巧妙实现了 **Proxy 协助** 与 **GDAKI 网卡直驱** 两大后端。建议按 **4 个层次** 循序渐进阅读：\n\n'
        '1. **第一层：Host 侧 GIN 总控台（`gin_host.h`，1 个类型）**\n'
        '   - 挂在 [[ncclComm]] 中的 **[[ncclGinState]]** 负责加载 GIN 插件、创建最多 4 个并发网络上下文（[[env:NCCL_GIN_NCONTEXTS]]）、按需拉起后台进度线程，并用 `signalSpace` / `counterSpace` 区间池（[[env:NCCL_GIN_SIGNAL_POOL_SIZE]] / [[env:NCCL_GIN_COUNTER_POOL_SIZE]]）向第 15 章 [[ncclDevComm]] 统一分配信号与计数器 ID。\n'
        '2. **第二层：GPU 设备端公共 API、动作标签与跨机栅栏（`gin.h`、`gin_barrier.h`、`gin_device_common.h`、`gin_device_host_common.h`，19 个类型）**\n'
        '   - **[[ncclGin_BackendMask]]**（默认别名 `ncclGin`）是核函数开发者直接操作的句柄：从 [[ncclDevComm]] 载入某个 GIN 上下文到寄存器后，即可调用 `put()`、`putValue()`、`signal()`、`flush()` 与各种回绕安全的 `waitSignal*()` / `waitCounter()`，并搭配 [[ncclGin_SignalAdd]] / [[ncclGin_SignalInc]] / [[ncclGin_CounterInc]] / [[ncclGin_DescriptorSmem]] 零开销组合远端与本地完成动作！\n'
        '   - **[[ncclGinBarrierSession]]**（配合 [[ncclGinFenceLevel]]）接续第 15 章 [[ncclGinBarrierHandle]] 与 [[ncclGinBarrierSession_internal]]，实现跨机 Rail 轨道栅栏，并作为外层组件嵌入第 15 章的两级全局 [[ncclBarrierSession]]！\n'
        '   - 底层通过 **[[ncclGinCtx]]** / **[[ncclGinCtx_M]]** 和 7 个后端接口主模板（[[ncclGinApi_Put]] 等）做编译期位掩码静态分发：若只编译了一个后端，连运行期 `switch` 分支都会被编译器彻底消除！\n'
        '3. **第三层：Proxy 协助后端 `GIN_PROXY`（`gin_proxy*.h`、`gin_host_proxy.cc`，15 个类型）**\n'
        '   - 适用于任意常规 Verbs/网络插件环境：GPU 核函数把每次 `put`/`signal` 请求打成一个固定 **64 字节 GFD（[[ncclGinProxyGfd_t]]，含 8 个 [[ncclGinProxyQword_t]]）**，通过 [[ncclGinProxyGpuCtx_t]] 写通（`__stwt`）投递到按 Rank 划分的环形队列；\n'
        '   - **最精妙的细节**：8 个 64 位 Qword 的**最低位 `flag` 全部置 1**，Host 侧代理线程（[[ginProxyCtx]] / [[ginProxyHostGpuCtx]] / [[ginProxyGfdState]]）轮询直到 8 个 `flag` 全部到位才取走并清零，彻底免疫 PCIe 写乱序，再转发给底层 Verbs 网卡并在完成后更新 GDRCopy 映射的 `counters` 与 `cis`！\n'
        '4. **第四层：GDAKI 网卡直驱后端 `GIN_GDAKI`（`gin_gdaki*.h`、`gin_host_gdaki.cc`，15 个类型）**\n'
        '   - 适用于支持 **GPUDirect Async Kernel-Initiated（DOCA GPUNetIO）** 的 NVIDIA ConnectX/BlueField 网卡：**全程零 CPU 介入！**\n'
        '   - Host 侧 **[[gdaki_context]]** 借助 [[GdakiHostGPUMemHandle]]、[[GdakiGlobalGPUBufferTable]]、[[gdaki_mem_handle]] 与 [[gdaki_exch_info]] 为每个远端 Rank 建好主业务 QP（`gdqp`）与专门回环更新本地计数器的**伴生 QP（`companion_gdqp`）**，并把所有 Rank 的大端 `rkey` 同步到显存封装进 **[[ncclGinGdakiGPUContext]]** 与 **[[ncclGinGdakiMemHandle]]**；\n'
        '   - GPU 核函数在 `ncclGinApi_*` 的 GDAKI 特化里直接写网卡 WQE、按响硬件 Doorbell 发出 RDMA Write + Atomic Signal + Companion Counter，把跨机小消息延迟压到硬件物理极限！\n\n'
        '**建议阅读顺序：** [[ncclGinState]] → [[ncclGin_BackendMask]] / 动作标签 / [[ncclGinBarrierSession]] → [[ncclGinCtx]] / 7 个 `ncclGinApi_*` 接口 → Proxy 后端（[[ncclGinProxyQword_t]] / [[ncclGinProxyGfd_t]] / [[ncclGinProxyGpuCtx_t]] / [[ginProxyCtx]]）→ GDAKI 后端（[[ncclGinGdakiGPUContext]] / [[ncclGinGdakiMemHandle]] / [[gdaki_context]] / [[GdakiGlobalGPUBufferTable]]）。'
    ),
}

COMMON = {}

N = {}


def _gin_api_base(tid, expect, op_zh, brief, what, call_desc):
    N[tid] = dict(
        expect=expect,
        zh=f'GIN 后端接口主模板（{op_zh}）',
        brief=brief,
        what=what,
        life='作为策略模板由 `ncclGinCall()` 依据后端类型分发到 `GIN_PROXY` 或 `GIN_GDAKI` 全特化执行。',
        m={'call': call_desc},
    )


def _gin_api_spec(tid, expect, backend_zh, op_zh, brief, what, call_desc):
    N[tid] = dict(
        expect=expect,
        zh=f'GIN {backend_zh} 后端特化（{op_zh}）',
        brief=brief,
        what=what,
        life=f'在启用 {backend_zh} 后端时由 `ncclGinCall()` 编译期或运行期分发内联执行。',
        m={'call': call_desc},
    )


# ==============================================================================
# 第一部分：Host 侧 GIN 总控台（src/include/gin/gin_host.h，1 个类型）
# ==============================================================================

N[575] = dict(
    expect='ncclGinState',
    zh='通信器级 GIN 跨机网络运行时总状态',
    key=True,
    brief='内嵌在 [[ncclComm]]（`comm->sharedRes->ginState` 或 `comm->ginState`）中的 GIN 宿主总管家，掌管 GIN 插件加载、多上下文建连、后台进度线程以及全局 Signal/Counter ID 区间分配池！',
    what=(
        '当第 15 章的对称运行时（[[ncclDevrState]]）需要跨节点通信时，就会触发 `ncclGinConnectOnce(comm)` 初始化 `ncclGinState`：\n\n'
        '1. **双后端选择与多上下文建连**：根据 [[env:NCCL_GIN_TYPE]] 与网卡硬件能力确定 `ginType`（`NCCL_NET_DEVICE_GIN_PROXY` 或 `NCCL_NET_DEVICE_GIN_GDAKI`），为每条并发网络轨（最多 `NCCL_GIN_MAX_CONTEXTS == 4`，受 [[env:NCCL_GIN_NCONTEXTS]] 控制）创建底层集合通信上下文 `ginComms[i]` / `ginCtx[i]` 和移交给 GPU 的 `ginDevHandles[i]`；\n'
        '2. **按需后台进度线程**：对于 `GIN_PROXY` 后端（`needsProxyProgress != 0`），拉起专属后台线程 `thread` 循环调用 `ncclGinProgress()` 消费 GPU 投递的 GFD 并推进网卡 Verbs 完成队列；对于纯硬件直驱 `GIN_GDAKI` 则不需要 CPU 参与数据面推进（仅定期查错，周期受 [[env:NCCL_GIN_ERROR_QUERY_SEC]] 控制）；\n'
        '3. **信号与计数器 ID 池**：通过 `signalSpace` 与 `counterSpace` 区间分配器管理全通信器共享的 Signal/Counter 池（容量受 [[env:NCCL_GIN_SIGNAL_POOL_SIZE]] / [[env:NCCL_GIN_COUNTER_POOL_SIZE]] 控制），每次 `ncclDevCommCreate()` 调用 `ncclGinAllocSignalsCounters()` 从中切出一段连续 ID 写入 [[ncclDevComm.ginSignalBase]] / [[ncclDevComm.ginCounterBase]]！'
    ),
    life='随首次 GIN 连接请求由 `ncclGinConnectOnce()` 惰性初始化，在通信器销毁时由 `ncclGinFinalize()` 停止进度线程并释放全部上下文与句柄。',
    sections={
        'ncclGin': 'GIN 插件与多上下文句柄',
        'needsProxyProgress': '后台进度线程与异步状态同步',
        'signalSpaceSize': '全局 Signal / Counter ID 分配池',
    },
    m={
        'ncclGin': '指向已加载的 GIN 网络插件虚表（[[ncclGin_v11_t]]*，即 `ncclGin_t*`），提供 `listen`/`connect`/`regMrSym`/`iputSignal`/`test`/`ginProgress` 等接口。',
        'ginInstance': '插件初始化返回的全局实例句柄（`void*`），贯穿整个通信器生命周期传给各插件回调。',
        'connected': '布尔标志（`bool`），标记 GIN 跨机连接是否已完成初始化，避免重复建连。',
        'ginType': '当前生效的 GIN 后端类型编码（`int`，对应 [[ncclNetDeviceType]] 中的 `NCCL_NET_DEVICE_GIN_PROXY` 或 `NCCL_NET_DEVICE_GIN_GDAKI`）。',
        'ginCommCount': '实际建成的并发 GIN 上下文数量（`int`，1 到 `NCCL_GIN_MAX_CONTEXTS` 之间），对应填入 [[ncclDevComm.ginContextCount]]。',
        'ginComms': '长度为 `NCCL_GIN_MAX_CONTEXTS`（4）的底层 GIN 集合通信对象数组（`void*`，如 IB 侧的 [[ncclGinIbCollComm]]）。',
        'ginCtx': '长度为 `NCCL_GIN_MAX_CONTEXTS` 的后端私有上下文数组（`void*`，Proxy 后端指向 [[ginProxyCtx]]，GDAKI 后端指向 [[gdaki_context]]）。',
        'ginDevHandles': '长度为 `NCCL_GIN_MAX_CONTEXTS` 的设备卸载句柄指针数组（[[ncclNetDeviceHandle_v7_t]]*），其内部 `handle` 会拷贝进 [[ncclDevComm.ginHandles]] 交给 GPU 核函数！',
        'needsProxyProgress': '整型标志（`int`）：非 0 表示至少有一个 GIN 上下文需要 Host CPU 后台线程轮询推进（例如 `GIN_PROXY`）。',
        'ginProgress': '整型状态开关（`int`），控制后台 GIN 进度线程是否处于运行态（置 0 后唤醒线程以优雅退出）。',
        'thread': 'GIN 后台进度 POSIX 线程句柄（`pthread_t`），负责持续调用 `ncclGinProgress()` 推进 Proxy GFD 与查询网卡异步错误。',
        'threadLock': '保护 `ginProgress` / `asyncResult` 状态切换与条件等待的互斥锁（`pthread_mutex_t`）。',
        'threadCond': '用于启停或唤醒 GIN 进度线程的条件变量（`pthread_cond_t`）。',
        'asyncResult': '后台进度线程捕获到的异步网络错误码（`ncclResult_t`），供主线程轮询上报。',
        'signalSpaceSize': '全通信器 GIN 信号池总槽位数（`int`，默认受 [[env:NCCL_GIN_SIGNAL_POOL_SIZE]] 控制）。',
        'counterSpaceSize': '全通信器 GIN 本地完成计数器池总槽位数（`int`，默认受 [[env:NCCL_GIN_COUNTER_POOL_SIZE]] 控制）。',
        'signalSpace': '信号 ID 区间分配器（`ncclSpace`），供 `ncclGinAllocSignalsCounters()` / `ncclGinFreeSignalsCounters()` 动态分配与回收连续信号号段。',
        'counterSpace': '计数器 ID 区间分配器（`ncclSpace`），动态管理连续本地完成计数器号段。',
    },
)


# ==============================================================================
# 第二部分：GPU 设备端公共 GIN API、动作标签与跨机栅栏（19 个类型）
# ==============================================================================

N[699] = dict(
    expect='ncclGin_None',
    zh='GIN 空动作/无描述符占位标签',
    brief='空结构体标签，作为 `put()` / `putValue()` / `signal()` 的默认模板实参，表示“不附加远端信号”、“不附加本地计数器”或“不提供共享内存描述符暂存区”。',
    what='C++ 零开销编译期可选参数惯用法：传入 `ncclGin_None{}` 时，底层模板在编译期就能确认 `hasSignal == false` / `hasCounter == false` / `hasDescriptor == false`，直接裁掉所有不用的 RDMA 原子与内存屏障代码！',
    life='纯编译期空标签类型（无运行时成员）。',
    m={},
)

N[700] = dict(
    expect='ncclGin_SignalAdd',
    zh='GIN 远端信号任意值累加动作标签',
    brief='传给 `put()` / `putValue()` / `signal()` 的远端完成动作参数：通知对端在数据落盘后，将指定远端信号槽 `signal` 原子加上 64 位增量 `value`！',
    what=(
        '当一个 `put` 携带 `ncclGin_SignalAdd{sig, val}` 时，硬件保证**只有在本 `put` 以及此前同一 GIN 上下文发往同一 `peer` 的全部载荷都已经对对端可见（settled）之后**，对端信号 `sig` 的加值才会可见！'
        '因此接收方只需 `waitSignal` 等到目标值即可放心消费数据。'
    ),
    life='作为轻量值类型（16 字节）临时构造并传入 [[ncclGin_BackendMask]] 的 `put`/`putValue`/`signal` 方法。',
    m={
        'signal': '目标远端信号槽 ID（`ncclGinSignal_t`，相对于当前 [[ncclDevComm.ginSignalBase]] 的偏移编号）。',
        'value': '要原子累加到远端 64 位信号值上的增量（`uint64_t`）。',
    },
)

N[701] = dict(
    expect='ncclGin_SignalInc',
    zh='GIN 远端信号加 1 动作标签',
    brief='传给 `put()` / `putValue()` / `signal()` 的轻量远端通知动作：语义等价于 `SignalAdd{+1}`，常用于跨机栅栏（[[ncclGinBarrierSession]]）与逐包到达计数！',
    what=(
        '为什么在已有 `SignalAdd` 的情况下还要单独区分 `SignalInc`？因为部分底层网络/IB 协议对单纯加 1（如 RDMA Write-with-Imm 或专用计数通道）可以走更轻量的指令路径！\n'
        '注意源码规范：同一个信号槽在两次 `resetSignal()` 之间，要么全部使用 `SignalInc`，要么全部使用非 `SignalInc`（如 `SignalAdd`），不可混用。'
    ),
    life='作为 4 字节轻量值类型传入 `put()` / `putValue()` / `signal()`。',
    m={
        'signal': '目标远端信号槽 ID（`ncclGinSignal_t`），完成时远端对应信号值加 1。',
    },
)

N[702] = dict(
    expect='ncclGin_CounterInc',
    zh='GIN 本地源缓冲消费完成计数器加 1 标签',
    brief='传给 `put()` 的本地完成动作参数：当本地源显存 `srcWnd` 已被网卡/Proxy 读取完毕、可以安全复用或覆写时，将本地 `counter` 加 1！',
    what=(
        '初学者务必分清 **Signal（远端信号）** 与 **Counter（本地计数器）** 的区别：\n'
        '- **Signal** 通知**对端 GPU**：“你那边的目标显存我已经写好了，可以读了！”\n'
        '- **Counter** 通知**本地发送方 GPU**：“你这边的源显存我已经读走了，你可以安心把下一批数据覆写进源缓冲了！”（但并不保证数据已经到达远端）。\n\n'
        '在双缓冲流水线中，发送方通过 `waitCounter` 确认旧缓冲已发走，即可无需等待整趟 RTT 就立刻复用源缓冲！'
    ),
    life='作为 4 字节轻量值类型传入 `ncclGin_BackendMask::put()` 的 `localAction` 参数。',
    m={
        'counter': '本地完成计数器槽 ID（`ncclGinCounter_t`，相对于 [[ncclDevComm.ginCounterBase]]）。',
    },
)

N[703] = dict(
    expect='ncclGin_DescriptorSmem',
    zh='GIN 共享内存描述符暂存区包装标签',
    brief='可选传入 `put()` / `putValue()` / `signal()` 的辅助参数：向底层后端提供一块 16 字节对齐的 64 字节共享内存（[[ncclGinDescriptorSmem]]*），用于就地拼装 GFD 避免占用宝贵线程局部寄存器栈！',
    what='在 `GIN_PROXY` 后端中，拼装一个 64 字节 [[ncclGinProxyGfd_t]] 默认会在线程本地内存（local memory）开临时变量 `tmpDesc`；如果调用方已经分配了块内共享内存 [[ncclGinDescriptorSmem]] 并用本标签传入，后端就会直接在共享内存里拼包再写出，降低寄存器与局部内存压力！',
    life='作为 8 字节指针包装标签按值传入 `put()` / `putValue()` / `signal()`。',
    m={
        'descriptor': '指向用户提前在 `__shared__` 内存中分配的 64 字节描述符空间（[[ncclGinDescriptorSmem]]*）。',
    },
)

N[704] = dict(
    expect='ncclGin_BackendMask',
    zh='GPU 设备端 GIN 单边通信核心句柄',
    key=True,
    brief='设备端跨机网络通信的唯一主入口（默认别名 `ncclGin = ncclGin_BackendMask[ALL]`，单后端静态别名 `ncclGin_BackendOne`）：封装跨机单边 RDMA `put` / `putValue` / `signal` / `flush` 以及回绕安全的 Counter / Signal 读写与等待原语！',
    what=(
        '拿到第 15 章的 [[ncclDevComm]] 后，GPU 核函数只需一行 `ncclGin gin(comm, contextIndex);` 就把该上下文的后端类型、底层设备句柄和信号影子基址全装进了寄存器，随后直接像调用本地函数一样驱动跨机 RDMA：\n\n'
        '1. **三类单边发送原语**：\n'
        '   - `put()`：把本地对称窗口或 [[ncclSymPtr]] 的任意字节块跨机 RDMA 写入远端 `peer` 窗口，同时原子触发可选 `RemoteAction`（远端 `SignalInc`/`SignalAdd`）与 `LocalAction`（本地 `CounterInc`）；\n'
        '   - `putValue()`：直接把不超过 8 字节的寄存器标量值内联发到远端窗口，无需先把标量写回显存！\n'
        '   - `signal()`：零载荷纯远端信号通知（如 [[ncclGinBarrierSession]] 跨机同步）；\n'
        '2. **本地源复用同步**：`flush(coop)` 等待发往所有对端的在途发送均消费完源缓冲；`readCounter()` / `waitCounter()`（支持最高 56 位回绕比较）用于精细流控；\n'
        '3. **远端到达同步与影子计数（Shadow）**：每个信号配有显存持久化的期望阈值 `shadow`（`_signalShadows`），支持 `readSignal()`、`waitSignal()`、`waitSignalMeetShadow()` 以及自动推进影子的 `waitSignalFollowShadow()`！'
    ),
    life='在 GPU 核函数内作为轻量栈/寄存器对象从 [[ncclDevComm]] 构造，或被第 15 章 [[ncclBarrierSession_internal.gin]] / [[ncclGinBarrierSession_internal.net]] 持有。',
    analogy='如果说 [[ncclSymPtr]] 是机内 NVLink 的“直通遥控器”，那么 `ncclGin` 就是 GPU 自己握在手里的“跨机网卡对讲机”：想给哪台服务器的哪块窗口送数据、顺便按响对方门铃（Signal）、再听自己这边装车完毕提示（Counter），全在 GPU 核函数里一行搞定！',
    sections={
        'comm': '上下文绑定与后端标识',
        'ncclGin_BackendMask': '构造与单边发送原语（put / putValue / signal / flush）',
        'readCounter': '本地完成计数器（Counter）读写与等待',
        'getSignalShadowPtr': '远端信号（Signal）与影子值（Shadow）同步',
        'resetCounter': '重置与内部上下文打包',
    },
    m={
        'comm': '所属设备通信器的常量引用（[[ncclDevComm]] const&），提供全局 Rank、信号/计数器基址及后端句柄表。',
        'nContexts': '8 位无符号位域（`uint32_t : 8`），缓存 `comm.ginContextCount`（当前通信器启用的 GIN 上下文总数）。',
        'contextId': '8 位无符号位域（`uint32_t : 8`），当前对象绑定的 GIN 上下文索引（`0 .. nContexts-1`），每个上下文对每个 peer 拥有独立 QP。',
        '_ginBackend': '8 位无符号位域（`uint32_t : 8`），缓存当前上下文的后端类型（来自 `comm.ginTypes[contextId]`，对应 [[ncclNetDeviceType]]）。',
        'ncclGin_BackendMask': '设备端构造函数：传入 [[ncclDevComm]] 与 `contextIndex`，将对应后端类型、`_ginHandle` 与 `_signalShadows` 一次性加载进寄存器。',
        'RemoteAction': '（对应源码模板发送成员函数族 `put()` 与 `putValue()` 的首个模板参数提取键）提供窗口+偏移版与 [[ncclSymPtr]] 版重载，支持带可选 `RemoteAction`（远端信号）、`LocalAction`（本地计数器）、`Coop` 协作组和 `DescriptorSmem` 发起跨机单边 RDMA 写或内联标量写。',
        'Coop': '（对应源码模板函数 `signal()` 的模板参数提取键）发起不带数据载荷的纯远端信号通知（`ncclGin_SignalInc` 或 `ncclGin_SignalAdd`），常用于跨机栅栏与控制面通知。',
        'flush': '模板化源缓冲冲刷等待（`void flush(Coop, cuda::memory_order)`）：确保协作组内发出的全部 `put` 源缓冲都已安全可复用（不保证数据已落盘远端）。',
        'readCounter': '读取指定本地完成计数器当前值（`uint64_t readCounter(counter, bits=56, ord)`），保留低 `bits` 位（最多 56 位）。',
        'waitCounter': '协作阻塞等待本地计数器按 `bits` 位无符号回绕比较达到或超过 `least`（`rolling_less_equal(least, cur, bits)`）。',
        'getSignalShadowPtr': '返回指定信号对应的显存影子阈值指针（`uint64_t*`），供用户自由读写自定义累计目标值。',
        'increaseSignalShadow': '将指定信号的显存影子期望值原子或直接累加 `delta`（与 `waitSignalMeetShadow` 配套使用）。',
        'readSignal': '读取指定本地信号槽的当前值（`uint64_t readSignal(signal, bits=64, ord)`），将高位清零仅保留低 `bits` 位。',
        'waitSignal': '阻塞等待本地信号值按 `bits` 位回绕比较达到或超过给定阈值 `least`。',
        'waitSignalMeetShadow': '阻塞等待本地信号值追上其对应的 `shadow` 影子期望值。',
        'waitSignalFollowShadow': '等待本地信号超过当前 `shadow` 至少 `leastDelta`（典型为 1），随后自动把 `shadow` 推进到最新值，并通过 `before` 与 `delta` 返回推进前的旧值与本次增量。',
        'resetCounter': '将指定本地完成计数器清零（调用期间不可与在途写计数竞争）。',
        'resetSignal': '将指定本地信号槽及其对应的 `shadow` 影子值同时清零（调用期间不可与远端写信号竞争）。',
        '_ginHandle': '内部缓存的底层后端设备上下文指针（`void*`，取自 `comm.ginHandles[contextId]`；Proxy 模式指向 [[ncclGinProxyGpuCtx_t]]，GDAKI 模式指向 [[ncclGinGdakiGPUContext]]）。',
        '_signalShadows': '内部缓存的信号影子数组基址指针（`uint64_t*`，取自 `comm.ginSignalShadows`）。',
        '_makeCtx': '内部辅助函数：将 `_ginBackend`、`comm.rank`、`comm.nRanks` 与 `_ginHandle` 打包成带编译期掩码的 [[ncclGinCtx_M]] 传给 `ncclGinCall()`。',
    },
)

N[748] = dict(
    expect='ncclGinFenceLevel',
    zh='GIN 栅栏网络刷新强度枚举',
    brief='强类型枚举（`enum class`），用于向 [[ncclGinBarrierSession.sync]] 与第 15 章 [[ncclBarrierSession.sync]] 指定跨机栅栏的网络可见性/刷新级别。',
    what='当前版本提供 `Relaxed` 级别，作为扩展点为未来更强跨机网络内存序与刷盘语义预留统一接口。',
    life='作为值类型参数传入 `ncclGinBarrierSession::sync()` 与 `ncclBarrierSession::sync()`。',
    m={
        'Relaxed': '宽松网络刷新级别：依赖 `sync()` 传入的 `cuda::memory_order` 保证信号发送前的释放序与等待后的获取序，不施加额外全网强刷盘屏障。',
    },
)

N[749] = dict(
    expect='ncclGinBarrierSession',
    zh='跨机 GIN 同步栅栏 RAII 会话',
    key=True,
    brief='承接第 15 章 [[ncclGinBarrierHandle]] 与 [[ncclGinBarrierSession_internal]] 的跨机跨节点同步栅栏：协作组所有线程并行向跨机邻居发 `SignalInc`，0 号线程等齐 `nRanks - 1` 份信号即完成全组同步！',
    what=(
        '与第 15 章机内 [[ncclLsaBarrierSession]] 遥相呼应，专门负责**跨机器（通常是同号卡组成的 Rail 轨道）**的 GPU 自主栅栏同步：\n\n'
        '1. **RAII 持久化轮次**：构造时从 `comm.resourceWindow` 的 `epochs[index * NCCL_GIN_MAX_CONTEXTS + net.contextId]` 载入上次轮次 `epoch`，绑定信号槽 `signal = handle.signal0 + index`；析构时由 0 号线程把最新 `epoch` 写回显存供下次 Kernel 续接；\n'
        '2. **并发通知 + 单线程汇总等待**：调用 `sync(coop, ord, fence)` 时，协作组所有线程按步长 `coop.size()` 分摊循环向除自己外的每个跨机邻居发 `net.signal(..., ncclGin_SignalInc{signal})`，`epoch += team.nRanks - 1`，然后由 `thread_rank() == 0` 调用 `net.waitSignal(..., signal, epoch, 32)` 等到全部跨机邻居的信号到达，最后 `coop.sync()` 放行全组！'
    ),
    life='可独立作为栈上不可拷贝 RAII 会话用于跨机 Rail 同步，也可作为外层组件被第 15 章 [[ncclBarrierSession]] 通过 `Optional` 持有。',
    m={
        'ncclGinBarrierSession': '双重载设备端构造函数：支持传入自定义 `ncclTeam` + [[ncclGinBarrierHandle]]，或直接传入 [[ncclTeamTagRail]] 一键绑定 `comm.railGinBarrier`。',
        '~ncclGinBarrierSession': '设备端析构函数：由 `thread_rank() == 0` 将当前 `epoch` 持久化写回 `resourceWindow` 对应上下文槽位并同步协作组。',
        'sync': '跨机全组栅栏同步（`void sync(Coop, cuda::memory_order, ncclGinFenceLevel)`）：并发向全部跨机邻居发 `SignalInc`，并阻塞等待本地 `signal` 累加到 `epoch + nRanks - 1`。',
    },
)

N[725] = dict(
    expect='ncclGinSignalOp_t',
    zh='GIN 远端信号操作码枚举',
    brief='设备与 Host 共享的远端信号操作类型枚举，区分纯加 1（`ncclGinSignalInc`）与任意 64 位增量累加（`ncclGinSignalAdd`）。',
    what='作为统一协议码在 `ncclGinApi_Put` / `ncclGinApi_PutValue` 后端分发接口中传递，Proxy 后端据此组装 [[ncclGinProxyOp_t]] 位掩码，GDAKI 后端则统一转为 DOCA Verbs `SIGNAL_OP_ADD`（`Inc` 时把增量置 1）。',
    life='作为值类型参数在设备端公共接口与双后端之间传递。',
    m={
        'ncclGinSignalInc': '值为 `0`，表示将远端信号槽原子加 1（对应 [[ncclGin_SignalInc]]）。',
        'ncclGinSignalAdd': '值为 `1`，表示将远端信号槽原子加上指定的 64 位值 `signalOpArg`（对应 [[ncclGin_SignalAdd]]）。',
    },
)

N[715] = dict(
    expect='ncclGinCtx',
    zh='GIN 后端统一调用上下文',
    brief='由 [[ncclGin_BackendMask._makeCtx]] 临时打包的轻量上下文结构，向底层 `ncclGinApi_*` 后端特化传递当前后端类型、本卡 Rank、总 Rank 数及后端私有句柄 `handle`。',
    what='将上层面向用户的 [[ncclGin_BackendMask]]（依赖 `ncclDevComm` 引用）与底层仅需少量字段的双后端实现（`gin_proxy.h` / `gin_gdaki.h`）解耦，使后端代码保持纯粹、极简。',
    life='作为 24 字节轻量寄存器临时对象在每次 `ncclGinCall()` 调度时构造传递。',
    m={
        'backend': '当前上下文绑定的 GIN 后端类型（[[ncclNetDeviceType]]：`GIN_PROXY` 或 `GIN_GDAKI`）。',
        'rank': '当前 GPU 的全局 World Rank（`int`），GDAKI 后端据此索引本卡的 `counters_table.rkeys[rank]`。',
        'nRanks': '通信域总 Rank 数（`int`），双后端的 `Flush` 特化按此遍历所有对端完成冲刷。',
        'handle': '底层后端设备上下文指针（`void*`：Proxy 指向 [[ncclGinProxyGpuCtx_t]]，GDAKI 指向 [[ncclGinGdakiGPUContext]]）。',
    },
)

N[716] = dict(
    expect='ncclGinCtx_M',
    zh='带编译期后端位掩码的 GIN 上下文包装',
    brief='继承自 [[ncclGinCtx]] 的空派生模板结构体，仅在类型签名中额外携带编译期常量 `backendMask`，用于驱动 `ncclGinCall()` 的零开销静态分发！',
    what=(
        '看 `gin_device_common.h` 第 100–117 行就能体会这个零成员包装类的精妙之处：\n'
        '当用户用 `ncclGin_BackendOne[NCCL_NET_DEVICE_GIN_GDAKI]` 时，`backendMask` 只有 1 个比特置位（`singleton == true`），'
        '`ncclGinCall()` 里的 `switch` 条件变成编译期常量，**另一个后端的整套代码与动态分支都会被编译器死代码消除彻底砍掉**！'
        '而当使用通用的 `ncclGin`（`NCCL_GIN_BACKEND_MASK_ALL`）时，则退化为按运行期 `ctx.backend` 分发，兼顾灵活性与极限性能！'
    ),
    life='纯编译期标签增强型临时包装，运行时布局与 [[ncclGinCtx]] 完全一致。',
    m={},
)

N[717] = dict(
    expect='ncclGinDescriptorSmem',
    zh='GIN 共享内存描述符暂存槽',
    brief='16 字节对齐的 64 字节原始共享内存缓冲区（大小恰好等于一个 [[ncclGinProxyGfd_t]]），供用户在 `__shared__` 中分配并通过 [[ncclGin_DescriptorSmem]] 传给后端复用来拼装描述符。',
    what='由于 [[ncclGinProxyGfd_t]] 严格占 64 字节且通过 4 次 16 字节 `uint4` 写通（`__stwt`）发出，本结构体专门加上 `alignas(16)` 并预留 64 字节，确保在共享内存中可以直接安全强转为 `ncclGinProxyGfd_t*` 就地构造描述符。',
    life='由核函数开发者按需在 `__shared__` 内存中声明并贯穿单次 `put`/`putValue`/`signal` 调用。',
    m={
        'space': '16 字节对齐的 64 字节原始字节数组（`alignas(16) char[64]`），充当后端构造网络描述符的共享内存暂存区。',
    },
)

_gin_api_base(
    718, 'ncclGinApi_Put', '跨机单边 Put 与信号',
    'GIN 后端分发接口主模板：定义向远端窗口执行任意字节块单边 RDMA Put（及可选远端信号、本地计数器和纯信号模式）的统一静态调用契约。',
    '由 [[ncclGin_BackendMask]] 的 `put()` 与 `signal()` 经 `ncclGinCall()` 调度，实际实现由 `NCCL_NET_DEVICE_GIN_PROXY`（`N[731]`）与 `NCCL_NET_DEVICE_GIN_GDAKI`（`N[705]`）两个全特化提供。',
    '静态设备模板函数 `call(...)`：接收 [[ncclGinCtx]]、协作组 `coop`、目标 `peer`、源/目的窗口与偏移（`hasWins == false` 时退化为纯发信号）、字节数、可选远端信号/本地计数器、可选 [[ncclGinDescriptorSmem]] 及内存作用域参数。',
)
_gin_api_base(
    719, 'ncclGinApi_PutValue', '内联标量 PutValue',
    'GIN 后端分发接口主模板：定义将不超过 8 字节的寄存器标量值 `srcData` 内联写入远端窗口（并可选附带远端信号）的统一调用契约。',
    '由 [[ncclGin_BackendMask]] 的 `putValue()` 经 `ncclGinCall()` 调度，实际由 Proxy（`N[732]`）和 GDAKI（`N[706]`）特化实现，免去将小标量先落地显存再 RDMA 读出的开销。',
    '静态设备模板函数 `call(...)`：接收 [[ncclGinCtx]]、`coop`、`peer`、目的窗口偏移、标量值 `srcData` 及可选远端信号与描述符。',
)
_gin_api_base(
    720, 'ncclGinApi_GetSignalPtr', '获取本地信号指针',
    'GIN 后端分发接口主模板：返回指定 `signalId` 在本 GPU 可直接原子读取的 `uint64_t*` 指针。',
    '由 `readSignal()` / `waitSignal*()` 经 `ncclGinCall()` 调用，屏蔽 Proxy 与 GDAKI 各自信号表存储布局的差异。',
    '静态设备函数 `uint64_t* call(ncclGinCtx, int peer, ncclGinSignal_t signalId)`：返回本卡对应 64 位信号槽的设备指针。',
)
_gin_api_base(
    721, 'ncclGinApi_GetCounterPtr', '获取本地计数器指针',
    'GIN 后端分发接口主模板：返回指定 `counterId` 在本 GPU 可直接原子读取的 `uint64_t*` 指针。',
    '由 `readCounter()` / `waitCounter()` 经 `ncclGinCall()` 调用，统一双后端的本地完成计数器寻址。',
    '静态设备函数 `uint64_t* call(ncclGinCtx, int peer, ncclGinCounter_t counterId)`：返回本卡对应 64 位计数器槽的设备指针。',
)
_gin_api_base(
    722, 'ncclGinApi_ResetSignal', '重置本地信号',
    'GIN 后端分发接口主模板：将本卡指定 `signalId` 信号槽清零。',
    '由 `resetSignal()` 经 `ncclGinCall()` 调度到对应后端特化执行清零。',
    '静态设备函数 `void call(ncclGinCtx, ncclGinSignal_t signalId)`：将指定信号槽置为 0。',
)
_gin_api_base(
    723, 'ncclGinApi_ResetCounter', '重置本地计数器',
    'GIN 后端分发接口主模板：将本卡指定 `counterId` 完成计数器清零。',
    '由 `resetCounter()` 经 `ncclGinCall()` 调度到对应后端特化执行清零。',
    '静态设备函数 `void call(ncclGinCtx, ncclGinCounter_t counterId)`：将指定完成计数器置为 0。',
)
_gin_api_base(
    724, 'ncclGinApi_Flush', '冲刷源缓冲复用等待',
    'GIN 后端分发接口主模板：等待当前上下文此前发往各对端的在途发送请求全部释放本地源缓冲。',
    '由 `flush()` 经 `ncclGinCall()` 调度：Proxy 后端轮询等待队列 `ci` 追上 `pi`，GDAKI 后端轮询等待各 QP 的硬件完成队列。',
    '静态设备模板函数 `void call(ncclGinCtx, Coop, cuda::memory_order ord)`：按协作组分摊遍历全对端，阻塞直到所有已提交发送不再读取本地源内存。',
)


# ==============================================================================
# 第三部分：GIN Proxy 协助后端（15 个类型）
# ==============================================================================

N[733] = dict(
    expect='ncclGinProxyOp_t',
    zh='GIN Proxy 描述符操作位掩码枚举',
    brief='定义编码在 [[ncclGinProxyQword_t.header.op]]（6 位）中的操作与修饰标志位图，可按位或组合基本 Put、内联值、本地计数器与远端信号动作！',
    what=(
        'GPU 侧 `constructProxyOp()` 会把一次请求的全部意图按位或压缩进一个 6 位操作码 `op`，写入 GFD 头部的 `header.op`；'
        'Host 侧 Proxy 线程取走 GFD 后只需按位与检查这些标志，就能决定是走普通缓冲 `iputSignal` 还是拷贝 `inlines[]` 发送、要不要等完成后加 `counters[counterId]`！'
    ),
    life='由 GPU 侧 `constructProxyOp()` 写入 GFD 头部，由 Host 侧 `proxyGinPollGfd()` 读出并缓存在 [[ginProxyGfdState.op]] 中。',
    m={
        'ncclGinProxyOpPut': 'bit 0（`0x01`），基础操作位：表示执行一次单边 RDMA Put（若无数据载荷仅发信号时 `size == 0`）。',
        'ncclGinProxyOpBaseMask': '基础操作位掩码（等于 `0x01`），用于分离基础操作码与附加修饰标志。',
        'ncclGinProxyOpWithInline': 'bit 1（`0x02`），内联数据标志：表示源数据直接携带在 GFD 的 `inlineLow`/`inlineHigh` 字段中（对应 `putValue()`），而非读取源显存窗口。',
        'ncclGinProxyOpWithCounter': 'bit 2（`0x04`），本地计数器标志：要求 Host Proxy 在网卡确认该 RDMA 请求完成后将 `counters[counterId]` 加 1。',
        'ncclGinProxyOpWithSignalInc': 'bit 3（`0x08`），远端信号加 1 标志：要求在目标端执行 `ncclGinSignalInc`。',
        'ncclGinProxyOpWithSignalAdd': 'bit 4（`0x10`），远端信号加值标志：要求在目标端执行 `ncclGinSignalAdd`（增量从 `completion.signalValLow` 与 `signalVal` 拼出完整 64 位）。',
        'ncclGinProxyOpComplMask': '完成动作修饰位掩码（`~ncclGinProxyOpPut`），用于快速提取除基础 Put 外的所有附加修饰位。',
    },
)

N[734] = dict(
    expect='ncclGinProxyQword_t',
    zh='GIN Proxy 64 位协议字（自带防乱序标志位）联合体',
    key=True,
    brief='构成 64 字节 GFD（[[ncclGinProxyGfd_t]]）的单个 8 字节协议槽！所有 8 个 Qword 的第 0 位一律保留为 `flag = 1`，让 CPU 轮询就能 100% 免疫 PCIe 乱序写！',
    what=(
        '这是 `GIN_PROXY` 协议设计最巧妙的地方：GPU 用 4 条 16 字节写通指令 `__stwt` 把一个 64 字节描述符写进 Host 内存（或 GDRCopy 显存）时，PCIe 总线上这 4 个 16 字节写包**可能乱序到达 CPU**！'
        '如果只在最后一个字里写 valid 标志，前面几个字可能还没落地！\n\n'
        'NCCL 用了极其简洁的 **“每字一哨兵位”协议**：\n'
        '- 每一个 64 位 `ncclGinProxyQword_t` 的**最低位（bit 0）永远是 `flag`**，有效描述符的 8 个字全部把 `flag` 设为 `1`；\n'
        '- 其余 63 位用来紧凑装载头部、偏移、句柄、最多 96 位内联数据或拆分的 64 位信号增量（源码静态断言 64 位指针实际只用不超过 57 位，因此 63 位绰绰有余！）；\n'
        '- Host Proxy 发现 `qword[0].flag.v == 1` 后，循环确认 `qword[1..7].flag.v` 全部变 `1` 才拷贝整包，随后把 8 个 `raw` 全清回 `0` 通知槽位已消费！'
    ),
    life='作为数组元素构成 64 字节 [[ncclGinProxyGfd_t]]，由 GPU 侧 `buildGfd()` 填写，由 Host 侧 `proxyGinPollGfd()` 逐字原子轮询并清零。',
    sections={
        'raw': '原始字与通用到达哨兵视图',
        'header': '槽 0：操作头视图（header）',
        'srcOff': '槽 1–2（普通 Put 模式）：源偏移与源句柄视图',
        'inlineLow': '槽 1–2（内联 PutValue 模式）：最多 96 位内联值视图',
        'dstOff': '槽 3–4：目的偏移与目的句柄视图',
        'completion': '槽 5–6：完成动作与 64 位信号值拆分视图',
    },
    m={
        'raw': '整字 64 位无符号视图（`uint64_t`），用于 Host 侧原子加载整字及消费完毕后一把清零（`raw = 0`）。',
        'flag': '通用哨兵位子结构视图，只关注 bit 0 以判断当前 Qword 是否已从 GPU 完整落地。',
        'flag.v': '1 位到达哨兵标志（`uint64_t : 1`）：`1` 表示 GPU 已写入本字，`0` 表示空槽或已被 Host 消费清零。',
        'flag.resv': '高 63 位占位填充（`uint64_t : 63`）。',
        'header': 'Qword 0（`ncclGinProxyGfdHeader`）的请求头视图，携带操作码与传输字节数。',
        'header.flag': '1 位哨兵标志（固定写 `1`）。',
        'header.op': '6 位操作位图（`uint64_t : 6`），存储 [[ncclGinProxyOp_t]] 组合值。',
        'header.size': '57 位传输字节数（`uint64_t : 57`），表示本次 Put 搬运的有效载荷长度（纯信号时为 0）。',
        'srcOff': 'Qword 1（普通 Put 模式，`ncclGinProxyGfdSrcOff`）的源偏移视图。',
        'srcOff.flag': '1 位哨兵标志（固定写 `1`）。',
        'srcOff.srcOff': '63 位源缓冲区相对源窗口的字节偏移（`uint64_t : 63`）。',
        'srcHandle': 'Qword 2（普通 Put 模式，`ncclGinProxyGfdSrcHandle`）的源窗口句柄视图。',
        'srcHandle.flag': '1 位哨兵标志（固定写 `1`）。',
        'srcHandle.srcHandle': '63 位源窗口句柄编码（`uint64_t : 63`，由 `ncclGinWindow_t` 强转装入）。',
        'inlineLow': 'Qword 1（内联模式，`ncclGinProxyGfdInlineLow`）的低 48 位内联数据视图（与 `srcOff` 复用同一槽位）。',
        'inlineLow.flag': '1 位哨兵标志（固定写 `1`）。',
        'inlineLow.resv': '7 位字节对齐保留填充（`uint8_t : 7`），使后续字段对齐到字节边界免移位。',
        'inlineLow.inlineValLow': '内联标量值的最低 32 位（`uint32_t`，bit 0..31）。',
        'inlineLow.inlineValLow2': '内联标量值的中间 16 位（`uint16_t`，bit 32..47，当 `sizeof(T)` 大于 4 时填充）。',
        'inlineHigh': 'Qword 2（内联模式，`ncclGinProxyGfdInlineHigh`）的高位内联数据视图（与 `srcHandle` 复用同一槽位，最高支持到 96 位/12 字节扩展）。',
        'inlineHigh.flag': '1 位哨兵标志（固定写 `1`）。',
        'inlineHigh.resv': '7 位对齐保留填充（`uint8_t : 7`）。',
        'inlineHigh.inlineValHigh': '内联标量值的高 16 位（`uint16_t`，bit 48..63，当 `sizeof(T)` 大于 6 时填充）。',
        'inlineHigh.resv1': '1 字节预留字段（`uint8_t`）。',
        'inlineHigh.resv2': '4 字节预留字段（`uint32_t`，为未来扩展到 96 位内联载荷预留）。',
        'dstOff': 'Qword 3（`ncclGinProxyGfdDstOff`）的目的偏移视图。',
        'dstOff.flag': '1 位哨兵标志（固定写 `1`）。',
        'dstOff.dstOff': '63 位目的缓冲区相对目的窗口的字节偏移（`uint64_t : 63`）。',
        'dstHandle': 'Qword 4（`ncclGinProxyGfdDstHandle`）的目的窗口句柄视图。',
        'dstHandle.flag': '1 位哨兵标志（固定写 `1`）。',
        'dstHandle.dstHandle': '63 位目的窗口句柄编码（`uint64_t : 63`）。',
        'completion': 'Qword 5（`ncclGinProxyGfdCompletion`）的完成动作与信号低 16 位视图。',
        'completion.flag': '1 位哨兵标志（固定写 `1`）。',
        'completion.resv1': '7 位对齐保留填充（`uint8_t : 7`）。',
        'completion.counterId': '16 位本地完成计数器 ID（`uint16_t`，开启 `ncclGinProxyOpWithCounter` 时有效）。',
        'completion.signalId': '16 位远端信号 ID（`uint16_t`，开启 `SignalInc` 或 `SignalAdd` 时有效）。',
        'completion.signalValLow': '64 位信号增量的最低 16 位（`uint16_t`，bit 0..15；因每个 Qword 被 `flag` 占走 1 字节对齐位，完整 64 位信号值跨 Qword 5 与 Qword 6 拼接）。',
        'completion.resv2': '1 字节尾对齐填充（`uint8_t`）。',
        'signalVal': 'Qword 6（`ncclGinProxyGfdSignalVal`）的信号增量高 48 位视图。',
        'signalVal.flag': '1 位哨兵标志（固定写 `1`）。',
        'signalVal.resv': '7 位对齐保留填充（`uint8_t : 7`）。',
        'signalVal.signalValLow2': '64 位信号增量的中间 16 位（`uint16_t`，bit 16..31）。',
        'signalVal.signalValHigh': '64 位信号增量的最高 32 位（`uint32_t`，bit 32..63）。',
    },
)

N[745] = dict(
    expect='ncclGinProxyGfdQwordIdx_t',
    zh='GIN Proxy 描述符 8 槽位索引枚举',
    brief='定义 64 字节 [[ncclGinProxyGfd_t]] 中 8 个 [[ncclGinProxyQword_t]] 的固定槽位下标（0..7），其中槽 1–2 在普通 Put 模式和内联 PutValue 模式下复用！',
    what='让 GPU 侧 `buildGfd()` 与 Host 侧 `proxyGinPollGfd()` 用语义化名字精准索引 8 个 64 位槽位，同时以 `ncclGinProxyGfdQwords == 8` 保证描述符严格定长 64 字节（恰好匹配一条 CPU Cache Line 和 4 次 16 字节 GPU 写通事务）。',
    life='作为编译期常量下标在 `gin_proxy.h` 与 `gin_host_proxy.cc` 中双向共用。',
    m={
        'ncclGinProxyGfdHeader': '下标 `0`：操作头槽位（`op` + `size`）。',
        'ncclGinProxyGfdInlineLow': '下标 `1`（内联模式）：低 48 位内联标量值槽位（与 `SrcOff` 共用下标 1）。',
        'ncclGinProxyGfdInlineHigh': '下标 `2`（内联模式）：高 16 位内联标量值槽位（与 `SrcHandle` 共用下标 2）。',
        'ncclGinProxyGfdSrcOff': '下标 `1`（普通模式）：源缓冲偏移槽位。',
        'ncclGinProxyGfdSrcHandle': '下标 `2`（普通模式）：源窗口句柄槽位。',
        'ncclGinProxyGfdDstOff': '下标 `3`：目的缓冲偏移槽位。',
        'ncclGinProxyGfdDstHandle': '下标 `4`：目的窗口句柄槽位。',
        'ncclGinProxyGfdCompletion': '下标 `5`：完成动作槽位（`counterId`、`signalId` 与信号低 16 位）。',
        'ncclGinProxyGfdSignalVal': '下标 `6`：信号值高 48 位槽位。',
        'ncclGinProxyGfdReserved': '下标 `7`：保留槽位（同样须将 `flag.v` 置 1 以通过整包完整性检查）。',
        'ncclGinProxyGfdQwords': '总槽位数哨兵（值为 `8`，`8 × 8 = 64` 字节）。',
    },
)

N[746] = dict(
    expect='ncclGinProxyGfd_t',
    zh='GIN Proxy 64 字节完整请求描述符（GFD）',
    key=True,
    brief='GPU 向 Host Proxy 投递一条跨机网络请求的定长 64 字节数据包（GIN Proxy FIFO Descriptor），刚好铺满一条 64 字节 CPU 缓存行并由 4 条 16 字节 `__stwt` 写出！',
    what=(
        '源码用 `static_assert(sizeof(ncclGinProxyGfd_t) == 64)` 严格锁死它的尺寸：'
        'GPU 核函数先在寄存器或 [[ncclGinDescriptorSmem]] 里填完 8 个 `qword`（每个都带 `flag=1`），拿到环形队列槽位后用 4 次 16 字节写通（`__stwt`）一把推进 `queues[pe * queueSize + idx]`，'
        'Host Proxy 线程轮询发现 8 个 `flag` 齐备后即刻转发给底层网卡！'
    ),
    life='作为环形队列 [[ncclGinProxyGpuCtx_t.queues]] 的元素，也是 GPU 投递与 Host 轮询的最小传输单元。',
    m={
        'qword': '长度为 8（`ncclGinProxyGfdQwords`）的 [[ncclGinProxyQword_t]] 紧凑数组，共 64 字节，按 [[ncclGinProxyGfdQwordIdx_t]] 下标分装各字段。',
    },
)

N[747] = dict(
    expect='ncclGinProxyGpuCtx_t',
    zh='GIN Proxy GPU 侧共享队列上下文',
    key=True,
    brief='挂在 [[ncclDevComm.ginHandles]] 下供 GPU 核函数直接读取的 Proxy 后端设备控制块，包含按对端 Rank 划分的 GFD 环形队列、生产者/消费者指针以及本地 Counter/Signal 数组！',
    what=(
        '在 `GIN_PROXY` 模式下，GPU 与 Host Proxy 线程之间靠这套共享环形队列高效握手：\n'
        '1. **GPU 发请求（`postGfd`）**：对 `pis[pe]` 执行系统域 `fetch_add(1)` 抢占槽位，若 `idx - cis[pe] >= queueSize` 则自旋等额度，随后写通 64 字节 GFD；\n'
        '2. **Host 消费与回推（`proxyGinPollGfd` / `proxyGinPollCompletions`）**：Host 看到完整 GFD 后发给网卡，待网卡完成后递增 `counters[counterId]` 并顺序推进 `cis[pe]`（有 GDRCopy 时 `cis`/`counters` 直接放显存让 GPU 零 PCIe 轮询！）；\n'
        '3. **GPU 冲刷与等信号**：`flush` 检查 `rollingLessEq(pis[pe], cis[pe])`，`waitSignal` / `waitCounter` 直接轮询 `signals[]` / `counters[]`！'
    ),
    life='由 Host 在 `ginProxyCreateContext()` 中分配填充并拷贝进显存，经 `devHandle->handle` 传给 GPU 核函数使用，生命周期随 GIN 上下文结束。',
    m={
        'nranks': '通信域总 Rank 数（`int`），决定 `queues`、`pis`、`cis` 的对端维度大小。',
        'queueSize': '每个目标 Rank 独占的 GFD 环形队列深度（`uint32_t`，必须为 2 的幂，由 [[env:NCCL_GIN_PROXY_QUEUE_SIZE]] 控制）。',
        'queues': '二维展平的 GFD 环形队列首地址（[[ncclGinProxyGfd_t]]*，总槽位数 `nranks * queueSize`），位于 Host 锁页内存供 CPU 高速轮询。',
        'pis': '长度为 `nranks` 的生产者索引数组（`uint32_t*`，GPU 侧原子 `fetch_add(1)` 递增以认领发送槽位）。',
        'cis': '长度为 `nranks` 的消费者索引数组（`uint32_t*`，由 Host 在网卡请求完成后递增；启用 GDRCopy 时驻留显存，否则驻留 Host 锁页内存）。',
        'counters': '本地完成计数器数组（`uint64_t*`，Host Proxy 确认网卡消费完源缓冲后递增；有 GDRCopy 时驻留显存供 GPU 极速轮询）。',
        'signals': '本地信号槽数组（`uint64_t*`，驻留显存并已注册为网卡 MR，直接接收远端网卡发来的 RDMA Atomic/Write 信号！）。',
    },
)

_gin_api_spec(
    726, 'ncclGinApi_GetCounterPtr<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '获取计数器指针',
    '[[ncclGinApi_GetCounterPtr]] 的 Proxy 后端特化：通过 `loadConst` 取出 `proxyCtx->counters + counterId`。',
    '直接将 `ctx.handle` 转为 [[ncclGinProxyGpuCtx_t]]*，偏移到指定 `counterId` 返回设备可访问指针。',
    '静态设备函数 `uint64_t* call(ncclGinCtx ctx, ncclGinCounter_t counterId)`：返回 `proxyCtx->counters + counterId`。',
)
_gin_api_spec(
    727, 'ncclGinApi_ResetCounter<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '重置计数器',
    '[[ncclGinApi_ResetCounter]] 的 Proxy 后端特化：将 `proxyCtx->counters[counterId]` 清零。',
    '直接向指定本地完成计数器槽位写入 `0`。',
    '静态设备函数 `void call(ncclGinCtx ctx, ncclGinCounter_t counterId)`：执行 `*counter = 0`。',
)
_gin_api_spec(
    728, 'ncclGinApi_GetSignalPtr<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '获取信号指针',
    '[[ncclGinApi_GetSignalPtr]] 的 Proxy 后端特化：通过 `loadConst` 返回 `proxyCtx->signals + signalId`。',
    '将 `ctx.handle` 转为 [[ncclGinProxyGpuCtx_t]]* 并偏移返回对应的显存信号槽地址。',
    '静态设备函数 `uint64_t* call(ncclGinCtx ctx, ncclGinSignal_t signalId)`：返回 `proxyCtx->signals + signalId`。',
)
_gin_api_spec(
    729, 'ncclGinApi_ResetSignal<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '重置信号',
    '[[ncclGinApi_ResetSignal]] 的 Proxy 后端特化：将 `proxyCtx->signals[signalId]` 清零。',
    '直接向本卡对应信号显存槽写入 `0`。',
    '静态设备函数 `void call(ncclGinCtx ctx, ncclGinSignal_t signalId)`：执行 `*signal = 0`。',
)
_gin_api_spec(
    730, 'ncclGinApi_Flush<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '队列冲刷等待',
    '[[ncclGinApi_Flush]] 的 Proxy 后端特化：协作组所有线程分摊遍历全部 `ctx.nRanks` 个对端，自旋等待每个队列的消费者索引 `cis[pe]` 回绕追上当前生产者索引 `pis[pe]`！',
    '内部调用 `nccl::gin::proxy::flush()`：先松弛读出当前 `pi`，再用 `rollingLessEq(p, ci.load(ord))` 安全等待 Host Proxy 把截至 `p` 的所有在途 GFD 全部发送完成并释放源缓冲！',
    '静态设备模板函数 `void call(ncclGinCtx ctx, Coop coop, cuda::memory_order ord)`：按 `coop.thread_rank()` 跨步轮询全通信域对端队列直至消费追平。',
)
_gin_api_spec(
    731, 'ncclGinApi_Put<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '单边 Put 与信号',
    '[[ncclGinApi_Put]] 的 Proxy 后端特化：按需使用用户共享内存 [[ncclGinDescriptorSmem]] 或栈临时缓冲组装 64 字节 GFD，再由 0 号线程写通投递给 Host Proxy！',
    '先按 `given` 内存域必要时发系统域 Release 屏障确保源显存数据对 CPU/网卡可见，再调用 `constructProxyOp` + `buildGfd` + `postGfd` 投递给 `peer` 对应的环形队列。',
    '静态设备模板函数 `call(...)`：组装普通内存窗口 Put（或纯信号）GFD 并通过 4×16B `__stwt` 提交给 [[ncclGinProxyGpuCtx_t.queues]]。',
)
_gin_api_spec(
    732, 'ncclGinApi_PutValue<NCCL_NET_DEVICE_GIN_PROXY>', 'Proxy', '内联标量 PutValue',
    '[[ncclGinApi_PutValue]] 的 Proxy 后端特化：把标量 `srcVal` 直接编码进 GFD 的 `inlineLow`/`inlineHigh` 槽位（置位 `ncclGinProxyOpWithInline`）并投递给 Host Proxy！',
    '无需源窗口或本地计数器，Host 收到内联 GFD 后把标量拷贝进已注册 MR 的 `hostGpuCtx->inlines[slot]` 暂存槽，再发起小包 RDMA Write 写往远端窗口！',
    '静态设备模板函数 `call(...)`：组装携带内联标量与可选远端信号的 GFD 并写通提交给 Host Proxy。',
)

N[439] = dict(
    expect='ginProxyGfdState',
    zh='Host Proxy 侧单个在途 GFD 状态槽',
    brief='[[ginProxyHostGpuCtx.states]] 数组中的元素，与队列中每个 GFD 槽位一一对应，用于在 Host 侧跟踪已交给底层网卡但尚未完成的异步 RDMA 请求！',
    what=(
        '当 Host Proxy 从环形队列取走一个 GFD 并调用底层插件 `iputSignal()` 后，网卡是异步执行的。'
        'Proxy 把该请求的 `op`、`counterId`、`done = 0` 和网卡返回的异步句柄 `request` 记进 `ginProxyGfdState`；'
        '随后 `proxyGinPollCompletions()` 持续调用 `ginComm->test(collComm, state->request, &state->done)`，一旦完成就立刻累加 `counters[counterId]`，并在队头连续完成时顺序推进 `cis[targetRank]`！'
    ),
    life='随 [[ginProxyHostGpuCtx]] 按 `nRanks * queueSize` 预分配，在每个 GFD 生命周期内循环复用。',
    m={
        'op': '该 GFD 对应的原始操作位图（[[ncclGinProxyOp_t]]），完成时据此检查是否需要递增本地计数器（`ncclGinProxyOpWithCounter`）。',
        'counterId': '待递增的本地完成计数器 ID（`uint16_t`），拷贝自 GFD 的 `completion.counterId`。',
        'done': '网卡异步完成标志（`int`：`0` 在途，`1` 已完成），用于支持乱序完成并在队头空洞填平后成批推进 `cis`。',
        'request': '底层 GIN 网络插件返回的不透明异步请求句柄（`void*`），传给 `ginComm->test()` 轮询完成状态。',
    },
)

N[440] = dict(
    expect='ginProxyHostGpuCtx',
    zh='Host Proxy 侧队列与状态镜像上下文',
    brief='Host 侧与 [[ncclGinProxyGpuCtx_t]] 镜像配对的队列管理结构，维护每 Rank 的已见索引 `sis`、消费索引本地影子 `cisShadow`、在途请求表 `states` 及内联标量 RDMA 暂存池 `inlines`！',
    what=(
        'Proxy 线程要以极高频率轮询 `nRanks` 条队列，有两大性能关键优化都藏在这个结构体里：\n'
        '1. **双指针流水（`cisShadow` vs `sis`）**：`sis[r]`（Seen Index）记录 Host 已经从队列取走并交给网卡的序号，`cisShadow[r]`（Consumed Index Shadow）记录已经完全完成并确认归还给 GPU 的序号；'
        '把 `cisShadow` 放在 CPU 本地内存避免反复跨 PCIe 去读驻留在 GPU 显存上的 `cis[r]`，只在有新完成时单向写通更新 `cis[r]`！\n'
        '2. **内联值 MR 暂存池（`inlines`）**：因为 Verbs 网卡发送需要已注册的 MR，所以提前给每个槽位配好一个 8 字节 `inlines[]` 并整体注册好 `inlinesMhandle`/`inlinesGinHandle`，处理 `putValue` 时直接把 GFD 里的内联值拷进去发包！'
    ),
    life='由 `ginProxyCreateContext()` 分配并挂在 [[ginProxyCtx.hostGpuCtx]] 下，在销毁上下文时注销 `inlines` MR 并释放。',
    m={
        'queueSize': '每对端 Rank 的环形队列槽位数（`size_t`，2 的幂）。',
        'queues': '指向 Host 可访问的 GFD 环形队列数组（[[ncclGinProxyGfd_t]]*，总长 `nRanks * queueSize`）。',
        'cisGdrHandle': '若 `cis` 通过 GDRCopy 分配在 GPU 显存上，保存其 GDRCopy 映射句柄（`void*`）；位于 Host 锁页内存时为 `NULL`。',
        'cis': '消费者索引数组（`uint32_t*`，每 Rank 一个），Host 推进后 GPU 侧通过 [[ncclGinProxyGpuCtx_t.cis]] 即可看到空出新额度。',
        'cisShadow': 'CPU 本地缓存的 `cis` 影子数组（`uint32_t*`），避免 Host 轮询逻辑跨 PCIe 读取位于显存的 `cis`。',
        'sis': '已见/已取走索引数组（`uint32_t*`，Seen Indices，每 Rank 一个），指向下一条待从 `queues` 轮询的新 GFD 槽位。',
        'states': '与 `queues` 等长的在途请求状态数组（[[ginProxyGfdState]]*），记录 `[cisShadow, sis)` 区间内每个在途 RDMA 请求。',
        'inlines': '与 `queues` 等长的 64 位内联数据暂存数组（`uint64_t*`），承接 `putValue` 拆出的内联标量供网卡读取发送。',
        'inlinesMhandle': '将 `inlines` 区域注册给底层网络插件得到的 MR 句柄（`void*`）。',
        'inlinesGinHandle': '对应的 GIN 源窗口句柄（`void*`），用于作为 `iputSignal` 的源窗口传入。',
    },
)

N[441] = dict(
    expect='ginProxyCtx',
    zh='Host Proxy 侧单个 GIN 上下文总控制块',
    brief='挂在 [[ncclGinState.ginCtx]] 中的 Proxy 后端宿主控制块，整合通信器、底层 `collComm`、队列镜像 [[ginProxyHostGpuCtx]] 及本地 Counter/Signal 的 Host/Device 双视角资源！',
    what=(
        '每一个启用的 `GIN_PROXY` 上下文在 Host 侧都对应一个 `ginProxyCtx`：\n'
        '- 保存网卡属性 `props` 与底层集合通信句柄 `collComm`；\n'
        '- 管理两套核心同步数组：**`counters`**（Host 写、GPU 读，优先走 GDRCopy 放显存）与 **`signals`**（用 `cuMem` 分配在显存并注册成网卡 MR `signalsMhandle`/`signalsGinHandle`，让远端网卡直接通过 GPUDirect RDMA 原子改写本地 GPU 信号！）；\n'
        '- 记录异步错误标志 `hasError` 供 `ncclGinQueryLastError()` 上报。'
    ),
    life='由 `ginProxyCreateContext()` 创建并存入 [[ncclGinState.ginCtx]]，由后台进度线程反复传入 `ginProxyProgress()`，通信器销毁时清理释放。',
    m={
        'comm': '所属顶层通信器指针（[[ncclComm]]*）。',
        'collComm': '底层 GIN 网络插件对应的集合通信连接句柄（`void*`，如 [[ncclGinIbCollComm]]）。',
        'devHandle': '移交给 GPU 与上层的统一设备卸载句柄（[[ncclNetDeviceHandle_v7_t]]*，其 `handle` 指向显存中的 [[ncclGinProxyGpuCtx_t]]）。',
        'props': '底层网卡设备属性缓存（`ncclNetProperties_t`，即 [[ncclNetProperties_v11_t]]），用于查询 GDR/DMA-BUF 能力。',
        'hostGpuCtx': '指向 Host 侧队列与状态镜像结构（[[ginProxyHostGpuCtx]]*）。',
        'countersGdrHandle': '`counters` 数组的 GDRCopy 句柄（`void*`；未启用 GDRCopy 时为 `NULL`，表示位于 Host 锁页内存）。',
        'counters': 'CPU 侧写入用的本地完成计数器数组指针（`uint64_t*`），网卡请求完成后由 `proxyGinPollCompletions()` 递增。',
        'countersDev': 'GPU 侧读取用的本地完成计数器设备地址指针（`uint64_t*`），会写入 [[ncclGinProxyGpuCtx_t.counters]]。',
        'signalsCumemhandle': '显存信号池的 CUDA 物理分配句柄（`CUmemGenericAllocationHandle`）。',
        'signalsMhandle': '显存信号池注册给底层网卡插件得到的 MR 句柄（`void*`）。',
        'signalsGinHandle': '显存信号池对应的对称 GIN 窗口句柄（`void*`），供远端对本卡发起信号操作时寻址。',
        'signalsDev': '本地信号池的 GPU 显存首地址（`uint64_t*`），写入 [[ncclGinProxyGpuCtx_t.signals]] 供 GPU 核函数直接轮询。',
        'hasError': '异步错误标志（`int`），当底层 `iputSignal` 或 `test` 返回错误时置位。',
    },
)


# ==============================================================================
# 第四部分：GIN GDAKI 纯硬件直驱后端（15 个类型）
# ==============================================================================

N[712] = dict(
    expect='ncclGinGdakiGlobalGPUBufferTable',
    zh='GDAKI 设备端全局显存表描述符（Counter / Signal）',
    brief='内嵌在 [[ncclGinGdakiGPUContext]] 中的轻量显存描述结构：打包本卡显存基址 `buffer`、全通信域各卡的大端 `rkeys[]` 数组与本卡 `lkey`，让 GPU 直接填进 RDMA WQE！',
    what=(
        '在纯硬件直驱的 `GIN_GDAKI` 后端中，GPU 要自己构造 InfiniBand/RoCE RDMA WQE（工作队列元素）：\n'
        '- 给远端 `peer` 发信号时，目标虚拟偏移是 `signalId * 8`，远端访问密钥直接从 `signals_table.rkeys[peer]` 用 `loadConst` 取出；\n'
        '- 读本地信号或计数器时，直接解引用 `buffer[id]`；\n'
        '- 注意：这里的 `rkeys` 和 `lkey` 都是已经预先转为**网络大端字节序（`__be32`）**的密钥，GPU 热路径零字节序翻转开销！'
    ),
    life='内嵌在 [[ncclGinGdakiGPUContext]]（`counters_table` 与 `signals_table`）中，由 Host 侧 [[GdakiGlobalGPUBufferTable]] 填充后拷贝至显存。',
    m={
        'buffer': '本卡显存中 64 位计数器或信号数组的首地址（`T*`，实例化为 `uint64_t*`）。',
        'rkeys': '长度为 `nRanks` 的显存数组指针（`__be32*`），保存全集群每张卡对应显存表的网络大端 RDMA 远端访问密钥 `rkey`。',
        'lkey': '本卡该显存表的网络大端本地访问密钥（`__be32`）。',
    },
)

N[713] = dict(
    expect='ncclGinGdakiGPUContext',
    zh='GDAKI GPU 侧纯硬件直驱网络上下文',
    key=True,
    brief='挂在 [[ncclDevComm.ginHandles]] 下供 GPU 直接写网卡 WQE 与按 Doorbell 的核心控制块！内含常规业务 QP 数组 `gdqp`、专门更新本地计数器的伴生回环 QP 数组 `companion_gdqp` 以及 Counter/Signal 表！',
    what=(
        '初学者看到 `companion_gdqp`（伴生 QP）和 `sink_buffer_lkey`（黑洞缓冲本地密钥）往往会一头雾水，其实它们背后藏着硬件直驱 RDMA 的两个经典巧思：\n\n'
        '1. **为什么每个 peer 需要两条 QP（`gdqp` + `companion_gdqp`）？**\n'
        '   当 GPU 发出带 `ncclGin_CounterInc` 的 `put` 时，需要等**本地网卡把源缓冲全部读出并提交发送后**，自动把本卡的 `counters_table.buffer[counterId]` 加 1——但常规 `gdqp` 连着远端机器，不能直接改本地显存！'
        '   于是 DOCA GPUNetIO 为每条业务 QP 配了一条回环连向自己的**伴生 QP `companion_gdqp`**：用硬件 Cross-Channel（跨通道等待）让 `companion_gdqp` 等 `gdqp` 的发送完成后，直接由网卡硬件向本卡 `counters_table.rkeys[myRank]` 发一条本地原子加 1，全程零 CPU 介入！\n'
        '2. **为什么需要 `sink_buffer_lkey`？**\n'
        '   InfiniBand 硬件的 RDMA Atomic Fetch-and-Add（用来实现跨机 `SignalAdd` / `CounterInc`）按协议必须提供一个合法的本地 8 字节回写地址（接收原子加之前的旧值）。'
        '   NCCL 并不关心旧值，所以提前在显存里分了一个小小的“垃圾桶”缓冲 `sink_buffer`，把它的 `lkey` 放进 `sink_buffer_lkey` 统一喂给所有硬件原子操作！'
    ),
    life='由 Host 侧 [[gdaki_context]] 经 `gin_gdaki_gpu_ctx_hd_mhandle` 组装并拷入显存，经 `devHandle->handle` 传给 GPU 核函数高频率通过 `loadConst` 读取。',
    m={
        'gdqp': '指向显存中 DOCA 设备端 Verbs QP 数组（[[doca_gpu_dev_verbs_qp]]*，长度 `nRanks`），`gdqp + peer` 即本卡直连目标 `peer` 的硬件发送 QP。',
        'companion_gdqp': '指向伴生回环 QP 数组（[[doca_gpu_dev_verbs_qp]]*，长度 `nRanks`），专用于通过硬件跨通道同步在业务 Put 完成后自动递增本卡 `counters_table`！',
        'counters_table': '本地完成计数器显存表描述符（[[ncclGinGdakiGlobalGPUBufferTable]]，元素为 `uint64_t`），供 GPU 读计数以及伴生 QP 原子递增。',
        'signals_table': '远端/本地信号显存表描述符（[[ncclGinGdakiGlobalGPUBufferTable]]，元素为 `uint64_t`），供业务 QP 跨机原子加信号及本地 GPU 轮询。',
        'sink_buffer_lkey': '本地 8 字节“旧值丢弃槽（sink buffer）”的大端 RDMA 本地密钥（`__be32`），满足 IB Atomic Fetch-and-Add 对合法本地回写缓冲的硬件协议要求。',
    },
)

N[714] = dict(
    expect='ncclGinGdakiMemHandle',
    zh='GDAKI 设备端对称窗口 RDMA 密钥句柄',
    brief='对应第 15 章 [[ncclWindow_vidmem.ginWins]] 中的具体指向结构（GDAKI 模式）：为单个对称内存窗口保存本地 `lkey` 与全集群各卡的大端 `rkeys[]` 数组！',
    what='在 GDAKI 设备代码中，每次 `put(dstWin, dstOff, srcWin, srcOff, bytes)` 把 `dstWin`/`srcWin` 直接强转为 `ncclGinGdakiMemHandle*`，一条 `loadConst(&dstMh->rkeys[peer])` 拿到远端写密钥，一条 `loadConst(&srcMh->lkey)` 拿到本地读密钥，立刻就能填好 WQE 的 `raddr`/`laddr` 敲响网卡门铃！',
    life='由 Host 在 `gdakiRegMrSym()` 注册对称窗口时通过 [[gdaki_mem_handle]] 分配并拷贝到显存，窗口注销时释放。',
    m={
        'rkeys': '指向显存中长度为 `nRanks` 的大端远端密钥数组（`__be32*`），`rkeys[peer]` 为该对称窗口在目标 `peer` 显卡上的 RDMA 远端访问密钥。',
        'lkey': '该对称窗口在本卡 IB PD 下的大端本地访问密钥（`__be32`）。',
    },
)

_gin_api_spec(
    705, 'ncclGinApi_Put<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '硬件直驱 Put / Signal / Counter',
    '[[ncclGinApi_Put]] 的 GDAKI 纯硬件直驱特化：0 号线程直接向 DOCA 设备端 QP 写 WQE 并按网卡门铃，零 CPU 介入完成跨机 RDMA Put、远端原子信号及伴生 QP 本地计数！',
    '先 `coop.sync()` 并由 `thread_rank() == 0` 从 [[ncclGinGdakiGPUContext]] 与 [[ncclGinGdakiMemHandle]] 取出 `qp`/`companion_qp` 及大端 `rkey`/`lkey`；必要时发系统级 Release 屏障，再按 `hasWins`/`hasSignal`/`hasCounter` 组合直接调用 `doca_gpu_dev_verbs_put[_signal][_counter]` 或 `doca_gpu_dev_verbs_signal[_counter]` 发出硬件请求！',
    '静态设备模板函数 `call(...)`：直接驱动 DOCA GPUNetIO 设备原语向网卡投递单边 RDMA Put/Signal/Counter 硬件 WQE。',
)
_gin_api_spec(
    706, 'ncclGinApi_PutValue<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '硬件直驱内联标量 PutValue',
    '[[ncclGinApi_PutValue]] 的 GDAKI 纯硬件直驱特化：直接调用 `doca_gpu_dev_verbs_p` 或 `doca_gpu_dev_verbs_p_signal` 将不超过 8 字节的寄存器标量以内联 WQE 方式跨机写入远端显存！',
    '利用网卡硬件 Inline WQE 特性把标量直接塞进发送描述符本身，免去网卡再回读本地显存的一趟 PCIe 往返，极低延迟！',
    '静态设备模板函数 `call(...)`：由 0 号线程通过 DOCA GPUNetIO 内联写原语把 `srcVal` 与可选远端信号直接发往 `peer`。',
)
_gin_api_spec(
    707, 'ncclGinApi_ResetCounter<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '重置本地计数器',
    '[[ncclGinApi_ResetCounter]] 的 GDAKI 特化：直接向 `gdaki->counters_table.buffer[counterId]` 写入 `0`。',
    '利用 `loadConst` 取出显存计数器表首址并清零指定槽位。',
    '静态设备函数 `void call(ncclGinCtx ctx, ncclGinCounter_t counterId)`：清零显存计数器槽。',
)
_gin_api_spec(
    708, 'ncclGinApi_ResetSignal<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '重置本地信号',
    '[[ncclGinApi_ResetSignal]] 的 GDAKI 特化：直接向 `gdaki->signals_table.buffer[signalId]` 写入 `0`。',
    '利用 `loadConst` 取出显存信号表首址并清零指定槽位。',
    '静态设备函数 `void call(ncclGinCtx ctx, ncclGinSignal_t signalId)`：清零显存信号槽。',
)
_gin_api_spec(
    709, 'ncclGinApi_GetCounterPtr<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '获取计数器指针',
    '[[ncclGinApi_GetCounterPtr]] 的 GDAKI 特化：返回 `gdaki->counters_table.buffer + counterId`。',
    '直接返回显存中对应 64 位本地完成计数器槽位的指针供 GPU 原子轮询。',
    '静态设备函数 `uint64_t* call(ncclGinCtx ctx, ncclGinCounter_t counterId)`：返回显存计数器槽指针。',
)
_gin_api_spec(
    710, 'ncclGinApi_GetSignalPtr<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '获取信号指针',
    '[[ncclGinApi_GetSignalPtr]] 的 GDAKI 特化：返回 `gdaki->signals_table.buffer + signalId`。',
    '直接返回显存中对应 64 位信号槽位的指针供 GPU 原子轮询。',
    '静态设备函数 `uint64_t* call(ncclGinCtx ctx, ncclGinSignal_t signalId)`：返回显存信号槽指针。',
)
_gin_api_spec(
    711, 'ncclGinApi_Flush<NCCL_NET_DEVICE_GIN_GDAKI>', 'GDAKI', '硬件 QP 冲刷等待',
    '[[ncclGinApi_Flush]] 的 GDAKI 特化：协作组所有线程跨步遍历全部 `ctx.nRanks` 个业务 QP，直接调用 `doca_gpu_dev_verbs_wait(qps + peer)` 轮询网卡硬件 CQE 直到全部在途发送完成！',
    '因为每个业务 QP 的硬件完成队列（CQ）直接映射在 GPU 可见空间中，GPU 线程自己轮询硬件 CQE 即可确认所有源缓冲均可安全复用，零 CPU 介入！',
    '静态设备模板函数 `void call(ncclGinCtx ctx, Coop coop, cuda::memory_order ord)`：协作轮询全部 `gdqp[0..nRanks-1]` 直至硬件发送队列清空。',
)

N[1636] = dict(
    expect='GdakiHostGPUMemHandle',
    zh='GDAKI 主机/显存双份镜像 RAII 辅助类',
    brief='`gin_host_gdaki.cc` 内部 RAII 模板类：同时配对分配一块 Host 内存 `host_buf` 与等长 `cuMem` 显存 `gpu_buf`，封装一键 `copy_h_to_d()` / `copy_d_to_h()` 与析构自动释放！',
    what='在 GDAKI 初始化与窗口注册阶段，Host 需要频繁在 CPU 上拼装 `rkeys[]` 数组、[[ncclGinGdakiMemHandle]] 或 [[ncclGinGdakiGPUContext]] 再整体同步到 GPU 显存。本辅助类把双份缓冲分配、拷贝和异常安全释放封装得干干净净。',
    life='作为成员或堆对象被 [[GdakiGlobalGPUBufferTable]]、[[gdaki_mem_handle]] 与 [[gdaki_context]] 持有，析构时自动释放 Host 与 GPU 内存。',
    m={
        'cumemhandle': '私有字段：底层 GPU 显存分配的 `CUmemGenericAllocationHandle` 句柄。',
        'num_elements': '私有字段：当前分配的元素个数（`unsigned int`）。',
        'host_buf': '公开字段：Host 侧零初始化缓冲区指针（`T*`，由 `calloc` 分配）。',
        'gpu_buf': '公开字段：GPU 显存侧等长缓冲区指针（`T*`，由 `ncclCuMemAlloc` 分配）。',
        'allocate': '分配 `num_elements` 个元素的 Host 缓冲与 GPU 显存。',
        'deallocate': '释放 `host_buf` 并调用 `ncclCuMemFree()` 释放 `gpu_buf`。',
        'copy_h_to_d': '调用 `ncclCudaMemcpy` 将 `host_buf` 全量同步拷贝到 `gpu_buf`。',
        'copy_d_to_h': '调用 `ncclCudaMemcpy` 将 `gpu_buf` 内容回拷到 `host_buf`。',
        'GdakiHostGPUMemHandle': '双重载构造函数：默认空构造，或直接带 `num_elements` 构造并自动分配（失败抛出错误码）。',
        '~GdakiHostGPUMemHandle': '析构函数：自动调用 `deallocate()` 防止内存泄漏。',
    },
)

N[1637] = dict(
    expect='GdakiGlobalGPUBufferTable',
    zh='GDAKI 跨卡共享显存表管理类（Counter / Signal 池）',
    brief='Host 侧管理一块全集群对称注册的显存表（用于实例化 `counters_table` 与 `signals_table`）：一站式完成 `cuMem` 显存分配、IB MR 注册、全集群大端 `rkey` AllGather 交换与同步至 GPU！',
    what=(
        '为了让全集群所有 GPU 都能直接用 RDMA Atomic 改写彼此的信号槽和计数器槽，[[gdaki_context]] 在建连时分别为 `counters_table` 和 `signals_table` 各实例化了一个 `GdakiGlobalGPUBufferTable`：\n'
        '1. `allocate()`：在显存分出清零数组 `gpu_ptr` 及装 `num_ranks` 个大端密钥的双端缓冲 `rkeys_hd_mhandle`；\n'
        '2. `register_mr()`：向 IB PD 注册带 `LOCAL_WRITE | REMOTE_WRITE | REMOTE_READ | REMOTE_ATOMIC` 权限的 [[ibv_mr]]；\n'
        '3. `exchange_info()`：把 `htobe32(mr->rkey)` 通过 `cComm->allGather()` 交换成全集群表再 `copy_h_to_d()` 刷进 GPU 显存！'
    ),
    life='由 [[gdaki_context]] 拥有（`counters_table` 与 `signals_table`），销毁上下文时先 `deregister_mr()` 再析构释放显存。',
    m={
        'cumemhandle': '私有字段：显存表对应的 `CUmemGenericAllocationHandle`。',
        'num_elements': '私有字段：显存表总槽位数（`unsigned int`）。',
        'next_unused_idx': '私有字段：简单线性分配游标（`unsigned int`），记录下一个尚未分配出去的槽位下标。',
        'num_ranks': '私有字段：通信域总 Rank 数（`unsigned int`），决定 `rkeys_hd_mhandle` 长度。',
        'rkeys_hd_mhandle': '私有字段：保存全集群各卡大端 `rkey` 的双端镜像句柄（[[GdakiHostGPUMemHandle]]，元素为 `__be32`）。',
        'gpu_ptr': '公开字段：本卡显存表首地址（`T*`，实例化为 `uint64_t*`），同步填入 [[ncclGinGdakiGlobalGPUBufferTable.buffer]]。',
        'mr': '公开字段：该显存表注册得到的 InfiniBand Memory Region 句柄（[[ibv_mr]]*），提供本地 `lkey` 与远端 `rkey`。',
        'allocate': '分配清零显存表与 `rkeys` 镜像缓冲。',
        'deallocate': '调用 `ncclCuMemFree()` 释放 `gpu_ptr`。',
        'register_mr': '在给定 [[ibv_pd]] 上以 `gdakiRegMr()` 注册具备远程读写和远程原子权限的 IB MR（支持可选强序模式）。',
        'deregister_mr': '调用 `wrap_ibv_dereg_mr()` 注销 MR 并置空指针。',
        'exchange_info': '经 [[ncclGinIbCollComm]] 执行全集群 `allGather` 收集每张卡的大端 `rkey` 并拷贝到显存。',
        'allocate_elements': '从表中顺序划出 `num_elements` 个连续槽位并返回起始下标 `*out_start_idx`。',
        'free_elements': '预留释放接口（当前版本暂为空操作，不回收重用）。',
        'get_rkeys_d': '返回显存中大端 `rkey` 数组的首地址（`rkeys_hd_mhandle.gpu_buf`）。',
        'GdakiGlobalGPUBufferTable': '双重载构造函数（默认空构造或带容量参数立即分配）。',
        '~GdakiGlobalGPUBufferTable': '析构函数：自动调用 `deallocate()` 释放显存。',
    },
)

N[1638] = dict(
    expect='gdaki_mem_handle',
    zh='GDAKI Host 侧对称内存注册句柄',
    brief='当用户通过 `ncclGinRegister()` 注册一块对称显存窗口给 GDAKI 后端时返回的 Host 侧管理句柄，持有底层 IB MR 及显存中对应的 [[ncclGinGdakiMemHandle]] 镜像！',
    what='保存在第 15 章 [[ncclDevrMemory.ginHostWins]] 中；其内部 `gdaki_mhandle_hd_mhandle->gpu_buf` 则作为 `ncclGinWindow_t` 写入 [[ncclWindow_vidmem.ginWins]] 供 GPU 核函数直接读取 `lkey`/`rkeys[]`。注销窗口时凭本结构注销 IB MR 并释放两份显存镜像。',
    life='在 GDAKI 侧窗口注册函数创建，在窗口注销时销毁。',
    m={
        'type': '内存类型标识（`int`，区分显存或主机内存等注册类型）。',
        'mr': '本卡该内存窗口对应的 IB Memory Region 指针（[[ibv_mr]]*）。',
        'gdaki_mhandle_hd_mhandle': '指向封装设备侧 [[ncclGinGdakiMemHandle]] 的双端镜像句柄，其 `gpu_buf` 即交给 GPU 的窗口句柄。',
        'rkeys_hd_mhandle': '指向保存全集群各卡该窗口大端 `rkey` 数组的双端镜像句柄（[[GdakiHostGPUMemHandle]]）。',
    },
)

N[1639] = dict(
    expect='gdaki_exch_info',
    zh='GDAKI QP 建链交换信息包',
    brief='GDAKI 建连阶段通过 [[ncclGinIbCollComm]] 在全集群间 `allGather` 交换的单个 QP 寻址信息包，携带 LID、QPN、Verbs GID 与 DOCA Verbs GID！',
    what='在 `gdakiCreateContext()` 建立全互联业务 QP 与伴生 QP 时，每张卡都需要把自己的物理端口 LID、队列对编号 QPN、IB/RoCE GID 广播给所有对端，对端据此把本地 QP 状态机推进到 RTR/RTS（Ready to Receive / Send）！',
    life='仅在 GDAKI 建连握手期间按全集群对端数量临时分配并交换，建连完毕即释放。',
    m={
        'lid': 'InfiniBand 子网本地标识符（`int`，Local ID，IB 链路层路由地址）。',
        'qpn': '本端创建好的硬件队列对编号（`int`，Queue Pair Number）。',
        'gid': '标准 libibverbs 全局标识符联合体（[[ibv_gid]]，RoCEv2 / 跨子网 IB 路由地址）。',
        'vgid': 'DOCA Verbs 层对应的 GID 结构（`struct doca_verbs_gid`），供配置 DOCA 地址句柄 `ah` 使用。',
        'gid_index': '本端网卡端口上所选 GID 在 GID 表中的下标（`int`）。',
    },
)

N[1640] = dict(
    expect='gdaki_context',
    zh='GDAKI Host 侧单个 GIN 上下文总控制块',
    key=True,
    brief='挂在 [[ncclGinState.ginCtx]] 中的 GDAKI 后端核心宿主控制块！把 DOCA GPU 设备、IB Verbs 上下文/PD/端口、全对端主业务 QP 与伴生 QP、Counter/Signal 显存表、`sink_buffer` 与错误轮询时间戳全部统管起来！',
    what=(
        '这是连接第 12 章 IB 通信器（[[ncclGinIbCollComm]]）、第 15/16 章 GPU 设备通信器（[[ncclDevComm]] / [[ncclGinGdakiGPUContext]]）与第 23/24 章 DOCA GPUNetIO / MLX5 网卡硬件驱动的总枢纽：\n\n'
        '1. **网卡与 GPU 绑定**：打开 `doca_gpu`（`gdev`）与 IB Verbs 设备/上下文/保护域（`ib_dev` / `ib_ctx` / `ib_pd`），查询端口属性与 RoCE/IB GID；\n'
        '2. **成对构建 GPU 直驱 QP**：按 [[env:NCCL_GIN_GDAKI_QP_DEPTH]] 与 [[env:NCCL_GIN_GDAKI_NIC_HANDLER]] 为全集群每个 Rank 创建高层次 DOCA QP 组 `gqp_groups`、主业务 QP `gqps` 以及回环更新本地计数器的伴生 QP `companion_gqps`；\n'
        '3. **全套显存元数据上载**：初始化 `counters_table`、`signals_table` 与 8 字节 `sink_buffer`，汇总填进 [[ncclGinGdakiGPUContext]] 并通过 `gin_gdaki_gpu_ctx_hd_mhandle` 刷入显存交给 `devHandle`！'
    ),
    life='由 GDAKI 建连入口创建并存入 [[ncclGinState.ginCtx]]，随通信器生命周期持续提供窗口注册与周期性错误检查，通信器销毁时按序拆毁 QP、MR 与 DOCA/Verbs 资源。',
    sections={
        'cuda_id': 'GPU、DOCA 与 IB Verbs 硬件端口绑定',
        'qp_rq_size': 'GPU 直驱主业务 QP 与伴生 QP 组',
        'counters_table': '显存信号/计数器表、设备上下文镜像与 Sink 缓冲',
        'last_error_query_time': '健康监测、上层集合句柄与设备移交句柄',
    },
    m={
        'cuda_id': '当前上下文绑定的本地 CUDA GPU 设备编号（`int`）。',
        'gdev': 'DOCA GPUNetIO GPU 设备句柄指针（`struct doca_gpu*`），用于把网卡 QP/DB 内存直接映射给该 GPU。',
        'ib_dev': '选定的 InfiniBand/RoCE 网卡设备指针（`struct ibv_device*`）。',
        'ib_ctx': '打开的 IB/DOCA Verbs 上下文指针（[[ibv_context]]*）。',
        'ib_pd': '本地保护域句柄（[[ibv_pd]]*，Protection Domain），所有 QP 与 MR 均归属此保护域。',
        'ah': 'DOCA Verbs 地址句柄属性模板（`struct doca_verbs_ah_attr*`），记录全局路由与流量类别参数。',
        'gid': '本端端口的 DOCA Verbs 格式 GID（`struct doca_verbs_gid`）。',
        'rgid': '本端端口的原始 libibverbs 格式 GID（[[ibv_gid]]）。',
        'port_attr': '查询到的 IB 端口属性缓存（`struct ibv_port_attr`，含 LID、MTU、链路层类型等）。',
        'port_num': '使用的物理网卡端口号（`uint8_t`，从 1 开始）。',
        'gid_index': '选用的 GID 表索引（`int`）。',
        'qp_rq_size': 'QP 接收队列深度（`uint32_t`）。',
        'qp_sq_size': 'QP 发送队列深度（`uint32_t`，受 [[env:NCCL_GIN_GDAKI_QP_DEPTH]] 控制）。',
        'gqp_groups': 'DOCA 高层 QP 组指针数组（`struct doca_gpu_verbs_qp_group_hl**`），统一管理成对的业务 QP 与伴生 QP 生命周期。',
        'gqps': '指向全集群各对端主业务 QP 高层句柄的指针数组（`struct doca_gpu_verbs_qp_hl**`），其设备侧数组映射给 [[ncclGinGdakiGPUContext.gdqp]]。',
        'companion_gqps': '指向各对端伴生回环 QP 高层句柄的指针数组（`struct doca_gpu_verbs_qp_hl**`），其设备侧数组映射给 [[ncclGinGdakiGPUContext.companion_gdqp]]。',
        'counters_table': '本上下文的本地完成计数器显存表管理对象（[[GdakiGlobalGPUBufferTable]]*）。',
        'signals_table': '本上下文的远端/本地信号显存表管理对象（[[GdakiGlobalGPUBufferTable]]*）。',
        'gin_gdaki_gpu_ctx_hd_mhandle': '承载设备侧 [[ncclGinGdakiGPUContext]] 的双端镜像句柄（[[GdakiHostGPUMemHandle]]*），其 `gpu_buf` 直接填给 `devHandle->handle`。',
        'sink_buffer': '匿名内嵌子结构，管理专供 IB RDMA Atomic Fetch-and-Add 回写废弃旧值的本地显存黑洞槽。',
        'sink_buffer.addr': '本地黑洞槽的 GPU 显存地址（`void*`）。',
        'sink_buffer.mr': '黑洞槽注册得到的 IB MR 指针（[[ibv_mr]]*），其大端 `lkey` 写入 [[ncclGinGdakiGPUContext.sink_buffer_lkey]]。',
        'sink_buffer.mhandle': '黑洞槽对应的底层 `CUmemGenericAllocationHandle` 物理分配句柄。',
        'last_error_query_time': '上次向网卡轮询异步错误的时间戳（`struct timespec`），用于按 [[env:NCCL_GIN_ERROR_QUERY_SEC]] 节流健康检查频率。',
        'collComm': '指向第 12 章 IB GIN 建链通信器（[[ncclGinIbCollComm]]*），负责全集群 `allGather` 交换 QP 信息与窗口 `rkey`。',
        'devHandle': '移交给 [[ncclGinState.ginDevHandles]] 与 GPU 侧的统一卸载句柄（[[ncclNetDeviceHandle_v7_t]]*，类型标记为 `NCCL_NET_DEVICE_GIN_GDAKI`）。',
    },
)
