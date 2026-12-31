# -*- coding: utf-8 -*-
"""b16_plugin_net：第 18 章（插件体系上半：通用插件框架、Env 环境变量插件与 Net/CollNet/GIN 多版本 ABI v6–v11，35 个类型、378 个成员键）。
严格对照 NCCL 2.28.9 源码（src/include/plugin/plugin.h、env/env_v1.h、net/net_v6.h ~ net_v11.h、
src/plugin/env.cc、src/plugin/net.cc 等 10 个文件）核实编写。"""

CHAPTER_INTRO = {
    'C18': (
        'NCCL 之所以能在 AWS EFA、GCP gVNIC、HPE Slingshot、InfiniBand、RoCE 乃至各大云厂商自研网卡和集群监控平台上无缝运行，'
        '核心秘密就是本章的 **动态插件体系（Plugin Architecture）**！用户无需重新编译 NCCL 本体，只需提供一个 `.so` 动态库并设置对应环境变量，即可热插拔四大核心子系统：\n\n'
        '1. **网络插件（Network / CollNet / GIN，[[env:NCCL_NET_PLUGIN]]）**：接管跨机点对点传输（`ncclNet`）、在网集合归约（`ncclCollNet`）以及第 16 章的 GPU 发起网络（`ncclGin`）；\n'
        '2. **环境变量插件（Env，[[env:NCCL_ENV_PLUGIN]]）**：在 NCCL 启动最早阶段拦截所有环境变量读取，支持云平台按集群拓扑动态下发调优配置；\n'
        '3. **性能剖析插件（Profiler，[[env:NCCL_PROFILER_PLUGIN]]）**：低开销钩入集合 API、Kernel 启动、Proxy 收发与网卡事件（详见本章下半批次）；\n'
        '4. **算法调优插件（Tuner，[[env:NCCL_TUNER_PLUGIN]]）**：在运行时根据消息大小与拓扑动态覆写 NCCL 选择的算法、协议与通道数（详见本章下半批次）。\n\n'
        '为了保证旧厂商编译好的 `.so` 插件在新版 NCCL 上依然能直接加载运行，NCCL 维护了一套**严格版本化的 C ABI 虚表体系**（`src/plugin/net.cc` 启动时按 **v11 → v10 → v9 → v8 → v7 → v6** 从高到低依次 `dlsym` 探测并通过适配层向上统一为最新 v11 接口！）。\n\n'
        '**一图看懂网络插件 ABI 演进路线（v6 → v11）：**\n'
        '- **v6（经典基线）**：基础点对点 `ncclNet_v6_t` + 仅含 `iallreduce` 的 `ncclCollNet_v6_t`，传输长度用 `int`，无设备卸载；\n'
        '- **v7（设备卸载元年）**：引入 `netDeviceType`/`netDeviceVersion`、`connect`/`accept` 移交 [[ncclNetDeviceHandle_v7_t]]，新增 `getDeviceMr` 与 `irecvConsumed`（支撑 C07 网卡硬件解包）；\n'
        '- **v8（全局 MR 与 CollNet 全集合）**：新增 `regIsGlobal`、`regMr` 升级 `size_t`，新增散聚描述符 `ncclNetSGE_v8_t` 及 `iallgather` / `ireducescatter`；\n'
        '- **v9（虚拟多网卡 vNIC 与大包）**：新增 `ncclNetVDeviceProps_v9_t` + `makeVDevice`（支持多物理网卡合并，见 [[env:NCCL_NET_MERGE_LEVEL]]）、`forceFlush`、`maxP2pBytes`/`maxCollBytes`，全部传输长度升级 `size_t`；\n'
        '- **v10（QoS 与 Profiler 挂钩）**：新增 `ncclNetCommConfig_v10_t`（`trafficClass`），`init` 接入 `profFunction`，`isend`/`irecv` 新增 `phandle` 透传剖析上下文；\n'
        '- **v11（2.28 旗舰版）**：`init` 为每通信器创建独立 `ctx` 并配 `finalize(ctx)`、`maxMultiRequestSize`、新增 `ncclNetAttr_v11_t` + `setNetAttr()` 传递拓扑/算法提示，并**首次推出 `ncclGin_v11_t` 正式支持第 16 章 GPU 发起网络！**\n\n'
        '**建议阅读顺序：** [[ncclPluginType]] → [[ncclEnv_v1_t]] → [[netPluginLib]] / [[ncclNetPluginState]] → 先精读最新旗舰版 **v11**（[[ncclNetProperties_v11_t]] / [[ncclNet_v11_t]] / [[ncclCollNet_v11_t]] / [[ncclGin_v11_t]] / [[ncclNetAttr_v11_t]]），再按需回溯对照 v10 → v6 的兼容演进差异。'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：通用插件类型、环境变量插件与网络插件加载器（5 个类型）
# ==============================================================================

N[935] = dict(
    expect='ncclPluginType',
    zh='NCCL 四大插件类别枚举',
    brief='定义 NCCL 动态插件加载框架（`src/plugin/plugin_open.cc`）统一管理的 4 类外部 `.so` 插件：网络、调优器、性能剖析器与环境变量插件。',
    what=(
        'NCCL 在打开、记录路径（`ncclPluginLibPaths[type]`）和关闭（`ncclClosePluginLib(handle, type)`）动态共享库时，'
        '用本枚举统一区分 4 类插件各自的默认搜索文件名（如 `libnccl-net.so`、`libnccl-tuner.so`、`libnccl-profiler.so`、`libnccl-env.so`）与生命周期管理策略。'
    ),
    life='作为参数传入 `ncclGetNetPluginLib()`、`ncclClosePluginLib()` 并索引全局路径数组 `ncclPluginLibPaths[]`。',
    m={
        'ncclPluginTypeNet': '网络插件类型（涵盖 `ncclNet`、`ncclCollNet` 与 `ncclGin` 三套网络接口，由 [[env:NCCL_NET_PLUGIN]] 指定）。',
        'ncclPluginTypeTuner': '集合算法调优插件类型（动态覆盖算法/协议/通道决策，由 [[env:NCCL_TUNER_PLUGIN]] 指定）。',
        'ncclPluginTypeProfiler': '性能剖析观测插件类型（收集 API/Kernel/Proxy/网络事件，由 [[env:NCCL_PROFILER_PLUGIN]] 指定）。',
        'ncclPluginTypeEnv': '环境变量插件类型（在初始化最早阶段接管环境变量读取，由 [[env:NCCL_ENV_PLUGIN]] 指定）。',
    },
)

N[901] = dict(
    expect='ncclEnv_v1_t',
    zh='环境变量插件 v1 接口虚表',
    key=True,
    brief='NCCL 环境变量插件（`libnccl-env.so`）需导出的 v1 函数表：让外部平台在 NCCL 启动最早阶段接管 `getEnv(name)`，实现集中式参数下发或按机型自动注入配置！',
    what=(
        '在大规模云平台或多租户集群中，仅靠操作系统环境变量传递几十个 `NCCL_*` 调优参数既难维护又难动态更新。'
        '从 NCCL 2.27/2.28 起，用户可以通过 [[env:NCCL_ENV_PLUGIN]] 加载一个导出 `ncclEnv_v1_t` 符号的动态库（若未配置或设为 `"none"` 则回退到内置默认 `ncclIntEnv_v1` 直接调 `getenv()`）：\n'
        '1. `ncclEnvPluginInit()` 先把当前 NCCL 的主/次/补丁版本号与后缀传给 `init()`；\n'
        '2. 随后整个 NCCL 进程里所有的 `ncclGetEnv(name)` 都会转调插件的 `getEnv(name)`；\n'
        '3. 插件必须保证 `getEnv(name)` 返回的字符串指针在下次对同一 `name` 调用 `getEnv` 或进程退出调用 `finalize()` 之前持续有效！'
    ),
    life='在 `ncclEnvPluginInit()` 早期加载并全局常驻，进程退出时经 `atexit(ncclEnvPluginFinalize)` 调用 `finalize()` 并卸载。',
    m={
        'name': '环境变量插件名称字符串（`const char*`），主要用于启动与卸载日志标识。',
        'init': '初始化回调（`ncclResult_t (*)(uint8_t ncclMajor, uint8_t ncclMinor, uint8_t ncclPatch, const char* suffix)`），传入当前 NCCL 精确版本信息供插件按版本适配配置策略。',
        'finalize': '反初始化回调（`ncclResult_t (*)(void)`），在进程退出时释放插件内部缓存的环境字符串与资源。',
        'getEnv': '核心查询回调（`const char* (*)(const char* name)`），按变量名返回配置值字符串（未设置返回 `NULL`），插件须保证返回地址在再次查询同名变量或 `finalize` 前不被破坏。',
    },
)

N[1098] = dict(
    expect='匿名枚举@env.cc:29',
    zh='环境变量插件加载状态三态枚举',
    brief='`src/plugin/env.cc` 内部静态变量 `envPluginStatus` 的取值枚举，用于保证外部 Env 插件只尝试加载一次，失败后自动回退内置默认实现。',
    what='防止多线程或重复初始化路径反复 `dlopen` 同一个环境变量插件库：初始为 `Ready`，成功后切 `Success` 使用外部插件，指定 `"none"` 或打开/符号探测失败则置 `Failed` 永久回退 `ncclIntEnv_v1`。',
    life='仅在 `src/plugin/env.cc` 模块内部维护全局变量 `envPluginStatus`。',
    m={
        'envPluginLoadFailed': '值为 `-1`，未找到外部 Env 插件、显式设为 `"none"` 或加载不支持，回退到内置默认 `ncclIntEnv_v1`。',
        'envPluginLoadReady': '值为 `0`，初始就绪态，尚未执行过外部 Env 插件加载流程。',
        'envPluginLoadSuccess': '值为 `1`，外部 Env 插件加载与 `getNcclEnv_v1` 符号解析成功，后续 `ncclEnvPluginGetEnv()` 将走外部插件。',
    },
)

N[1099] = dict(
    expect='ncclNetPluginState',
    zh='网络插件子接口加载与初始化状态枚举',
    brief='描述单个网络插件库（[[netPluginLib]]）内 `ncclNet`、`ncclCollNet`、`ncclGin` 三套接口各自所处的 5 阶段生命周期状态！',
    what=(
        '同一个外部网络插件 `.so` 可能实现了 `ncclNet` 却没实现 `ncclCollNet` 或 `ncclGin`，也可能加载成功但 `init()` 失败（例如本机没有对应型号网卡）。'
        '因此 [[netPluginLib]] 为 `ncclNet`、`ncclCollNet`、`ncclGin` 分别维护一个 `ncclNetPluginState` 独立推进状态机，互不拖累！'
    ),
    life='作为成员字段存储在 [[netPluginLib]] 中，在 `ncclNetPluginLoad` / `ncclNetInit` / `ncclNetPluginUnload` 期间流转。',
    m={
        'ncclNetPluginStateDisabled': '值为 `-2`，插件库虽加载成功但初始化（`init()`）失败或被禁用，不再选用该接口。',
        'ncclNetPluginStateLoadFailed': '值为 `-1`，`dlopen` 失败或动态库中未导出任何受支持版本的对应符号（例如某网络插件未实现 CollNet 或 GIN）。',
        'ncclNetPluginStateLoadReady': '值为 `0`，初始待加载态（卸载清零后也会回到此状态）。',
        'ncclNetPluginStateInitReady': '值为 `1`，动态库与对应版本符号已成功加载并通过适配层包装，等待首次通信器触发 `init()`。',
        'ncclNetPluginStateEnabled': '值为 `2`，已成功完成加载与初始化，处于可用运行态。',
    },
)

N[1100] = dict(
    expect='netPluginLib',
    zh='单个网络插件库运行时管理档案',
    key=True,
    brief='全局数组 `netPluginLibs[NCCL_NET_MAX_PLUGINS]` 中的单个条目，统一登记外部动态插件（如 AWS OFI）与内置 IB/Socket 插件的 `dlHandle`、三套网络虚表、引用计数与物理/虚拟网卡数！',
    what=(
        'NCCL 支持在同一进程里配置多个候选网络插件（如外部插件 + 内置 IB + 内置 Socket，按优先级逐个尝试）。\n'
        '`ncclNetPluginLoad()` 打开某个 `.so` 后，会在一个 `netPluginLib` 中完成三件大事：\n'
        '1. **自动向下版本探测**：按 `v11 → v10 → v9 → v8 → v7 → v6` 依次探测 `ncclNet` 与 `ncclCollNet` 符号，并探测 `v11` 的 `ncclGin` 符号；旧版本接口会被适配器自动包装成统一的最新 `ncclNet_t`/`ncclCollNet_t` 供 NCCL 上层透明调用！\n'
        '2. **引用计数与热卸载**：配合 [[env:NCCL_NET_PLUGIN_REF_COUNT]] 跟踪当前有多少通信器正在使用该插件，计数归零时调用 `ncclNetPluginUnload()` 关闭 `dlHandle` 并重置设备数；\n'
        '3. **物理/虚拟网卡统计**：分别缓存 `net` 和 `collNet` 探测到的物理网卡数与通过 `makeVDevice` 融合出的虚拟网卡数！'
    ),
    life='静态驻留在 `src/plugin/net.cc` 全局数组 `netPluginLibs[]` 中，受 `netPluginMutex` 保护，跨通信器共享。',
    sections={
        'name': '插件标识与动态库句柄',
        'ncclNet': 'Net / CollNet / GIN 三套虚表与独立状态',
        'ncclNetPluginRefCount': '引用计数与物理/虚拟网卡数量缓存',
    },
    m={
        'name': '插件库名称或路径字符串（`char[255]`，外部插件取自 [[env:NCCL_NET_PLUGIN]]，内置插件对应 IB / Socket）。',
        'dlHandle': '`dlopen()` 打开外部插件 `.so` 返回的不透明动态库句柄（`void*`，内置插件为 `nullptr`）。',
        'ncclNet': '指向点对点网络插件虚表（[[ncclNet_v11_t]]*，即统一后的 `ncclNet_t*`；若插件是 v6–v10 则指向对应的向下兼容适配器虚表）。',
        'ncclNetVer': '探测命中的该插件原生 `ncclNet` ABI 版本号（`int`，取值 `6..11`）。',
        'ncclCollNet': '指向在网集合网络插件虚表（[[ncclCollNet_v11_t]]*，若插件不支持 CollNet 则为 `nullptr`）。',
        'ncclNetPluginState': '点对点网络接口当前状态（[[ncclNetPluginState]]）。',
        'ncclCollNetPluginState': 'CollNet 在网集合接口当前状态（[[ncclNetPluginState]]）。',
        'ncclGin': '指向 GPU 发起网络插件虚表（[[ncclGin_v11_t]]*，衔接第 16 章 [[ncclGinState.ncclGin]]；若插件不支持 GIN 则为 `nullptr`）。',
        'ncclGinPluginState': 'GIN 接口当前状态（[[ncclNetPluginState]]）。',
        'ncclNetPluginRefCount': '当前绑定使用该插件库的活跃通信器引用计数（`int`，归零时若允许卸载则触发 `ncclNetPluginUnload()`）。',
        'netPhysDevs': '`ncclNet->devices()` 返回的物理网卡数量缓存（`int`，未初始化时为 `NCCL_UNDEF_DEV_COUNT`）。',
        'netVirtDevs': '通过 `ncclNet->makeVDevice()` 创建的虚拟合并网卡数量（`int`，参见第 12 章多网卡合并）。',
        'collNetPhysDevs': '`ncclCollNet->devices()` 返回的支持在网归约的物理网卡数量（`int`）。',
        'collNetVirtDevs': '通过 `ncclCollNet->makeVDevice()` 创建的虚拟集合网卡数量（`int`）。',
    },
)


# ==============================================================================
# 辅助构造函数：按版本精准组装 v6–v11 的多版本 ABI 说明（严格隔离各版本差异，绝不串链）
# ==============================================================================

def _vdev_props(tid, ver):
    N[tid] = dict(
        expect=f'ncclNetVDeviceProps_v{ver}_t',
        zh=f'虚拟网卡合并属性（v{ver}）',
        brief=f'v{ver} ABI 的虚拟设备（vNIC）描述结构：列出需要合并为单一逻辑网卡的物理网卡索引列表，传给 `makeVDevice()` 创建合并网卡并内嵌在 `ncclNetProperties_v{ver}_t.vProps` 中。',
        what=(
            f'从 v9 起，NCCL 支持把同一 PCIe 开关或同 NUMA 下的多块物理网卡聚合成一张高带宽虚拟网卡（vNIC，由 [[env:NCCL_NET_MERGE_LEVEL]] / [[env:NCCL_NET_FORCE_MERGE]] 控制）。'
            f'本结构是 v{ver} 版本的虚拟网卡成员清单（v9/v10/v11 布局完全一致）。'
        ),
        life=f'作为输入参数传给 v{ver} 的 `makeVDevice()`，也内嵌在 `ncclNetProperties_v{ver}_t.vProps` 中供拓扑发现读取。',
        m={
            'ndevs': '组成该虚拟网卡的物理网卡个数（`int`，普通物理卡为 `1`，合并多网卡时大于 `1` 且不超过 `NCCL_NET_MAX_DEVS_PER_NIC`）。',
            'devs': '长度为 `NCCL_NET_MAX_DEVS_PER_NIC` 的物理网卡下标数组（`int[]`），前 `ndevs` 项列出参与合并的底层物理设备号。',
        },
    )


def _comm_config(tid, ver, note_extra):
    N[tid] = dict(
        expect=f'ncclNetCommConfig_v{ver}_t',
        zh=f'网络通信器级配置参数（v{ver}）',
        brief=f'v{ver} ABI 向网络插件传递通信器级 QoS 配置（如流量类别 `trafficClass`）的结构体。{note_extra}',
        what=(
            f'不同通信器或业务流在 RoCE/IB/以太网 fabric 上可能需要区分服务质量优先级（DSCP / Traffic Class，未指定时为 `NCCL_NET_TRAFFIC_CLASS_UNDEF == -1`）。'
            f'{note_extra}'
        ),
        life=f'在 v{ver} 网络初始化或建连时由 NCCL 填充并传入插件。',
        m={
            'trafficClass': '插件专属网络流量类别值（`int`，例如 IB/RoCE 的 TC/DSCP 优先级；值为 `-1` 即 `NCCL_NET_TRAFFIC_CLASS_UNDEF` 表示使用插件默认配置）。',
        },
    )


def _sge(tid, ver, size_type):
    N[tid] = dict(
        expect=f'ncclNetSGE_v{ver}_t',
        zh=f'CollNet 散聚内存元素描述符（SGE，v{ver}）',
        brief=f'v{ver} ABI 供 `ncclCollNet_v{ver}_t` 的 `iallgather` / `ireducescatter` 描述多段非连续内存片段的散聚项（Scatter-Gather Element，长度类型为 `{size_type}`）。',
        what=(
            f'在 CollNet 硬件 AllGather / ReduceScatter 中，接收或发送缓冲可能分散在多个不连续的分片里。'
            f'NCCL 传入一个 `ncclNetSGE_v{ver}_t` 数组，让底层 SHARP/CollNet 网卡直接按段散聚搬运，无需额外拼包拷贝！'
            + ('（注意：v8 为 32 位 `uint32_t size`，从 v9 起升级为 64 位 `size_t` 以突破 4GB 单段上限。）' if ver == 8 else f'（v{ver} 采用 64 位 `size_t` 长度，支持超大单段传输。）')
        ),
        life=f'在调用 `ncclCollNet_v{ver}_t::iallgather` / `ireducescatter` 时由第 11 章 `coll_net.cc` 构造传入。',
        m={
            'mhandle': '该内存段经 `regMr`/`regMrDmaBuf` 注册得到的网卡内存区域句柄（`void*`）。',
            'address': '该内存段的起始虚拟地址（`void*`）。',
            'size': f'该内存段的字节长度（`{size_type}`）。',
        },
    )


def _net_props(tid, ver, key=False, extra_what=''):
    m = {
        'name': '网卡设备名称字符串（`char*`，如 `"mlx5_0"`），主要用于日志输出与拓扑 XML 标记。',
        'pciPath': '该网卡在 Linux `/sys` 下的 PCIe 拓扑路径（`char*`），第 3 章拓扑发现据此计算网卡与各 GPU 之间的 PCIe 亲和距离！',
        'guid': '网卡芯片的 64 位全局唯一标识符（`uint64_t`），用于区分单张物理卡上的多个 PCIe 物理/虚拟功能（PF/VF）。',
        'ptrSupport': '支持的内存指针类型位掩码（`int`：`NCCL_PTR_HOST` 主机内存、`NCCL_PTR_CUDA` GPUDirect RDMA 显存、`NCCL_PTR_DMABUF` Linux DMA-BUF）。',
        'speed': '网卡端口链路速率（单位 Mbps，`int`，如 400Gbps 为 `400000`），直接参与拓扑带宽估算。',
        'port': '物理网卡端口号（`int`，通常从 1 开始）。',
        'latency': '单跳基础网络延迟估算值（微秒，`float`），供路径搜索和代价模型使用。',
        'maxComms': '该网卡允许同时创建的通信连接数上限（`int`）。',
        'maxRecvs': '单次 `irecv()` 调用支持的分组多接收槽位上限（`int`，如 `NCCL_NET_MAX_REQUESTS`），支撑多路并发接收融合。',
    }
    if ver >= 8:
        m['regIsGlobal'] = 'v8+ 新增标志（`int`）：非 `0` 表示 `regMr` 注册的 MR 是全局有效、不绑定于单条 `sendComm`/`recvComm` 的，允许 NCCL 启用全局注册缓存与用户显存零拷贝注册（UBR）！'
    if ver >= 9:
        m['forceFlush'] = 'v9+ 新增标志（`int`）：非 `0` 表示接收端显存写入后必须强制执行 `iflush()` 刷盘（配合 [[env:NCCL_NET_FORCE_FLUSH]]），确保 GPU 可见性。'
    if ver >= 7:
        m['netDeviceType'] = 'v7+ 新增字段（[[ncclNetDeviceType]]）：声明该网卡支持的设备端协同卸载模式（`HOST` / `UNPACK` / `GIN_PROXY` / `GIN_GDAKI`）。'
        m['netDeviceVersion'] = 'v7+ 新增字段（`int`）：设备端网络卸载协议版本号，NCCL 会核对其与内建设备核函数版本一致。'
    if ver >= 9:
        m['vProps'] = f'v9+ 新增字段（[[ncclNetVDeviceProps_v{ver}_t]]）：描述该设备背后的物理网卡成员清单（物理单卡 `ndevs=1`，合并 vNIC 则 `ndevs` 大于 1）。'
        m['maxP2pBytes'] = 'v9+ 新增字段（`size_t`）：单次点对点 `isend`/`irecv` 允许的最大传输字节数。'
        m['maxCollBytes'] = 'v9+ 新增字段（`size_t`）：单次 CollNet 集合操作允许的最大传输字节数。'
    if ver >= 11:
        m['maxMultiRequestSize'] = 'v11 新增字段（`int`）：单个多请求（multi-request）批次内允许聚合的最大子请求数量。'

    N[tid] = dict(
        expect=f'ncclNetProperties_v{ver}_t',
        zh=f'网卡设备属性描述符（v{ver}）',
        key=key,
        brief=f'v{ver} ABI 由插件 `getProperties(dev, props)` 填写的网卡能力画像：汇报 PCIe 路径、速率、GPUDirect/DMA-BUF 支持与版本专属扩展能力。',
        what=(
            f'第 3 章拓扑建图（`src/graph/topo.cc`）与第 11 章网络建连（`net.cc` / `coll_net.cc`）在初始化每张网卡时，'
            f'都会通过 `getProperties()` 拿到本结构体，以决定“这张网卡离哪张 GPU 最近、能不能走 GPUDirect RDMA、带宽多高、要不要 Flush、能不能合并成 vNIC”。\n\n{extra_what}'
        ),
        life=f'作为输出参数传给 `ncclNet_v{ver}_t::getProperties`、`ncclCollNet_v{ver}_t::getProperties`' + (' 与 `ncclGin_v11_t::getProperties`' if ver == 11 else '') + '。',
        m=m,
    )


def _net_vtable(tid, ver, key=False, delta_note=''):
    size_reg = 'int' if ver <= 7 else 'size_t'
    size_io = 'int' if ver <= 8 else 'size_t'
    if ver == 11:
        init_sig = '`init(void** ctx, uint64_t commId, ncclNetCommConfig_v11_t* config, ncclDebugLogger_t logFunction, ncclProfilerCallback_t profFunction)`——v11 重大演进：为每个通信器独立创建上下文 `ctx` 并传入 `commId` 与 `config`，支持细粒度多通信器隔离！'
        listen_sig = '`listen(void* ctx, int dev, void* handle, void** listenComm)`——v11 新增首参 `ctx`，在指定网卡建立监听并生成不超过 `NCCL_NET_HANDLE_MAXSIZE`（128 字节）的连接句柄供 Bootstrap 交换。'
        connect_sig = '`connect(void* ctx, int dev, void* handle, void** sendComm, ncclNetDeviceHandle_v11_t** sendDevComm)`——v11 改传 `ctx`（`config` 已前移至 `init`），非阻塞连向对端句柄（未就绪时 `*sendComm = NULL` 并返回 `ncclSuccess` 待轮询），并可选协商设备卸载句柄。'
    elif ver == 10:
        init_sig = '`init(ncclDebugLogger_t logFunction, ncclProfilerCallback_t profFunction)`——v10 新增 `profFunction` 回调，允许网络插件向 NCCL Profiler 上报底层网卡事件。'
        listen_sig = '`listen(int dev, void* handle, void** listenComm)`——在指定网卡建立监听对象并输出 128 字节内连接句柄。'
        connect_sig = '`connect(int dev, ncclNetCommConfig_v10_t* config, void* handle, void** sendComm, ncclNetDeviceHandle_v10_t** sendDevComm)`——v10 新增 `config` 参数传入通信器 `trafficClass`，非阻塞建立发送连接并可选协商设备卸载句柄。'
    elif ver >= 7:
        init_sig = '`init(ncclDebugLogger_t logFunction)`——初始化网络插件并注入 NCCL 日志回调。'
        listen_sig = '`listen(int dev, void* handle, void** listenComm)`——在指定网卡建立监听对象并输出连接句柄供 Bootstrap 交换。'
        connect_sig = f'`connect(int dev, void* handle, void** sendComm, ncclNetDeviceHandle_v{ver}_t** sendDevComm)`——v7+ 新增 `sendDevComm` 出入参支持设备端卸载，非阻塞建立发送连接。'
    else:
        init_sig = '`init(ncclDebugLogger_t logFunction)`——初始化 v6 网络插件并注入 NCCL 日志回调。'
        listen_sig = '`listen(int dev, void* handle, void** listenComm)`——在指定网卡建立监听对象并输出不超过 `NCCL_NET_HANDLE_MAXSIZE` 字节的连接句柄。'
        connect_sig = '`connect(int dev, void* handle, void** sendComm)`——v6 经典非阻塞建连接口（尚无设备卸载句柄参数），未完成时令 `*sendComm = NULL` 等待重复轮询。'

    if ver >= 7:
        accept_sig = f'`accept(void* listenComm, void** recvComm, ncclNetDeviceHandle_v{ver}_t** recvDevComm)`——非阻塞接受对端连接，完成后返回 `recvComm` 并可选填充设备卸载句柄 `recvDevComm`（如 C07 网卡解包）。'
    else:
        accept_sig = '`accept(void* listenComm, void** recvComm)`——v6 经典非阻塞接收建连接口，完成后返回接收通信对象 `recvComm`。'

    if ver >= 10:
        isend_sig = f'`isend(void* sendComm, void* data, {size_io} size, int tag, void* mhandle, void* phandle, void** request)`——异步发送；v10+ 新增 `phandle` 透传 Profiler 事件上下文；无法立即下发时可令 `*request = NULL`。'
        irecv_sig = f'`irecv(void* recvComm, int n, void** data, {size_io}* sizes, int* tags, void** mhandles, void** phandles, void** request)`——支持最多 `n` 路分组异步接收；v10+ 新增 `phandles[]` 透传 Profiler 句柄。'
    else:
        isend_sig = f'`isend(void* sendComm, void* data, {size_io} size, int tag, void* mhandle, void** request)`——非阻塞异步发送接口（v{ver} 长度为 `{size_io}`）；队列满时可返回 `*request = NULL`。'
        irecv_sig = f'`irecv(void* recvComm, int n, void** data, {size_io}* sizes, int* tags, void** mhandles, void** request)`——支持 `n` 路分组非阻塞异步接收（v{ver} 长度为 `{size_io}*`）。'

    m = {
        'name': '网络插件名称字符串（`const char*`，如 `"IB"`、`"Socket"`、`"AWS Libfabric"`），用于日志与筛选。',
        'init': init_sig,
        'devices': '设备枚举回调（`ncclResult_t (*)(int* ndev)`）：返回该插件探测到的可用物理网卡数量。',
        'getProperties': f'属性查询回调（`ncclResult_t (*)(int dev, ncclNetProperties_v{ver}_t* props)`）：填充指定网卡的 [[ncclNetProperties_v{ver}_t]] 能力画像。',
        'listen': listen_sig,
        'connect': connect_sig,
        'accept': accept_sig,
        'regMr': f'内存注册回调（`ncclResult_t (*)(void* comm, void* data, {size_reg} size, int type, void** mhandle)`）：将 `NCCL_PTR_HOST` 或 `NCCL_PTR_CUDA` 缓冲注册为网卡 MR 并返回 `mhandle`。',
        'regMrDmaBuf': 'DMA-BUF 内存注册回调（`regMrDmaBuf(comm, data, size, type, offset, fd, mhandle)`）：基于 Linux DMA-BUF 文件描述符注册显存，绕开传统 `nv_peer_mem` 内核模块！',
        'deregMr': '内存注销回调（`deregMr(comm, mhandle)`）：释放已注册的网卡 MR 资源。',
        'isend': isend_sig,
        'irecv': irecv_sig,
        'iflush': '显存可见性刷盘回调（`iflush(recvComm, n, data, sizes, mhandles, request)`）：确保经 GPUDirect RDMA 写入 GPU 显存的数据对后续 GPU Kernel 全部可见。',
        'test': '异步完成轮询回调（`test(request, int* done, int* sizes)`）：检查 `isend`/`irecv`/`iflush` 请求是否完成；完成时置 `*done = 1` 并可选回填实际收发字节数。',
        'closeSend': '关闭并释放发送连接对象 `sendComm`。',
        'closeRecv': '关闭并释放接收连接对象 `recvComm`。',
        'closeListen': '关闭并释放监听对象 `listenComm`。',
    }
    if ver >= 7:
        m['getDeviceMr'] = 'v7+ 新增设备卸载回调（`getDeviceMr(comm, mhandle, void** dptr_mhandle)`）：将 Host MR 句柄转换为 GPU 核函数可直接使用的设备端句柄格式。'
        m['irecvConsumed'] = 'v7+ 新增设备卸载回调（`irecvConsumed(recvComm, int n, void* request)`）：通知插件 GPU 核函数已消费完本批设备卸载接收的数据，可安全回收网卡解包缓冲！'
    if ver >= 9:
        m['makeVDevice'] = f'v9+ 新增虚拟网卡回调（`makeVDevice(int* d, ncclNetVDeviceProps_v{ver}_t* props)`）：按 `props` 将多张物理网卡合并成新虚拟设备并返回其逻辑索引 `*d`。'
    if ver >= 11:
        m['finalize'] = 'v11 新增反初始化回调（`finalize(void* ctx)`）：按通信器粒度销毁 `init()` 创建的 `ctx` 上下文并释放资源。'
        m['setNetAttr'] = 'v11 新增运行时属性提示回调（`setNetAttr(void* ctx, ncclNetAttr_v11_t* netAttr)`）：向网络插件下发并发对端数、流数及集合算法/协议信息（[[ncclNetAttr_v11_t]]），供插件优化底层流控与路由！'

    sections = {
        'name': '1. 插件身份与设备探测（Init / Devices / Properties）',
        'listen': '2. 跨机建连控制面（Listen / Connect / Accept）',
        'regMr': '3. 内存注册管理（MR / DMA-BUF）',
        'isend': '4. 异步数据面收发与轮询（Send / Recv / Flush / Test）',
        'closeSend': '5. 连接回收与高级扩展（Close / Device卸载 / vNIC / 调优）',
    }

    N[tid] = dict(
        expect=f'ncclNet_v{ver}_t',
        zh=f'点对点网络插件虚表（v{ver}）',
        key=key,
        brief=f'v{ver} ABI 的点对点网络插件完整函数指针表（导出符号 `ncclNetPlugin_v{ver}`）：支撑第 11 章 `net.cc` 的跨机建连、MR 注册、异步收发与 Flush 全生命周期！',
        what=(
            f'无论是内置的 InfiniBand（第 12 章）与 Socket（第 13 章），还是外部动态加载的 AWS OFI / Slingshot 插件，'
            f'都通过实现 `ncclNet_v*_t` 函数表接入第 11 章的 [[sendNetResources]] / [[recvNetResources]]。\n\n{delta_note}'
        ),
        life=f'由外部插件导出 `ncclNetPlugin_v{ver}` 符号，在 `src/plugin/net.cc` 中由 `getNcclNet_v{ver}` 加载并适配挂入 [[netPluginLib.ncclNet]]。',
        sections=sections,
        m=m,
    )


def _collnet_vtable(tid, ver, key=False, delta_note=''):
    size_reg = 'int' if ver <= 7 else 'size_t'
    count_ar = 'int' if ver <= 8 else 'size_t'
    if ver == 11:
        init_sig = '`init(void** ctx, uint64_t commId, ncclDebugLogger_t logFunction)`——v11 升级为按通信器创建独立上下文 `ctx` 并传入 `commId`。'
        listen_sig = '`listen(void* ctx, int dev, void* handle, void** listenComm)`——v11 新增首参 `ctx`，在支持在网归约的网卡上建立监听并生成句柄。'
    else:
        init_sig = '`init(ncclDebugLogger_t logFunction)`——初始化在网集合网络插件并注入日志回调。'
        listen_sig = '`listen(int dev, void* handle, void** listenComm)`——在支持在网归约的网卡上建立监听并生成连接句柄。'

    m = {
        'name': '在网集合网络插件名称字符串（`const char*`，如 `"SHARP"`）。',
        'init': init_sig,
        'devices': '设备枚举回调（`devices(int* ndev)`）：返回支持在网集合卸载的网卡数量（为 `0` 时其余指针可置空）。',
        'getProperties': f'属性查询回调（`getProperties(int dev, ncclNetProperties_v{ver}_t* props)`）：查询对应网卡的 [[ncclNetProperties_v{ver}_t]]。',
        'listen': listen_sig,
        'connect': '集体建连回调（`connect(void* handles[], int nranks, int rank, void* listenComm, void** collComm)`）：汇聚全组 `nranks` 个节点的监听句柄，在交换机上创建硬件集合通信组 `collComm`！',
        'reduceSupport': '算子能力查询回调（`reduceSupport(ncclDataType_t dataType, ncclRedOp_t redOp, int* supported)`）：查询交换机硬件是否支持指定数据类型与归约操作（`1` 支持、`0` 不支持）。',
        'regMr': f'内存注册回调（`regMr(void* collComm, void* data, {size_reg} size, int type, void** mhandle)`）：将主机或 GPU 显存注册给集合网卡。',
        'regMrDmaBuf': 'DMA-BUF 内存注册回调（`regMrDmaBuf(collComm, data, size, type, offset, fd, mhandle)`）：基于 DMA-BUF FD 注册显存。',
        'deregMr': '内存注销回调（`deregMr(collComm, mhandle)`）：释放已注册 MR。',
        'iallreduce': f'异步在网 AllReduce（`iallreduce(collComm, sendData, recvData, {count_ar} count, dataType, redOp, sendMhandle, recvMhandle, request)`）：把跨机归约与广播直接卸载给 SHARP 等智能交换机！',
        'iflush': '显存可见性刷盘回调（`iflush(collComm, data, size, mhandle, request)`）：确保交换机写回 GPU 显存的集合结果对后续核函数可见。',
        'test': '异步完成轮询回调（`test(request, int* done, int* size)`）：轮询集合请求是否完成。',
        'closeColl': '关闭并销毁硬件集合通信组 `collComm`。',
        'closeListen': '关闭并释放集合监听对象 `listenComm`。',
    }
    if ver >= 8:
        m['iallgather'] = f'v8+ 新增异步在网 AllGather（接收端以 `nRecvParts` 个 [[ncclNetSGE_v{ver}_t]] 描述多段目标切片，配合 `bytesPerRank`、`windowOffset`/`windowBytes` 支持窗口分片汇聚）。'
        m['ireducescatter'] = f'v8+ 新增异步在网 ReduceScatter（发送端以 `nSendParts` 个 [[ncclNetSGE_v{ver}_t]] 描述多段源切片，交换机归约后将归属本节点分片写入 `recvData`）。'
    if ver >= 9:
        m['makeVDevice'] = f'v9+ 新增虚拟集合网卡合并回调（`makeVDevice(int* d, ncclNetVDeviceProps_v{ver}_t* props)`）：将多块支持在网集合的物理网卡聚合成虚拟设备。'
    if ver >= 11:
        m['finalize'] = 'v11 新增反初始化回调（`finalize(void* ctx)`）：释放对应通信器的 CollNet 上下文资源。'

    N[tid] = dict(
        expect=f'ncclCollNet_v{ver}_t',
        zh=f'在网集合网络插件虚表（CollNet v{ver}）',
        key=key,
        brief=f'v{ver} ABI 的在网集合通信插件函数指针表（导出符号 `ncclCollNetPlugin_v{ver}`）：支撑第 11 章 `coll_net.cc` 对接 NVIDIA SHARP 等智能交换机硬件聚合！',
        what=(
            f'与点对点 `ncclNet` 不同，CollNet 插件面向整个多节点组建立硬件归约树（`connect` 一次接收全组 `handles[]`），直接提供异步集合卸载原语。'
            f'由第 11 章的 [[sendResources]] / [[recvResources]] 与 [[env:NCCL_COLLNET_ENABLE]] 驱动。\n\n{delta_note}'
        ),
        life=f'由外部插件导出 `ncclCollNetPlugin_v{ver}` 符号，经 `getNcclCollNet_v{ver}` 加载并适配挂入 [[netPluginLib.ncclCollNet]]。',
        m=m,
    )


# ==============================================================================
# 第二部分：最新旗舰版 v11 ABI（src/include/plugin/net/net_v11.h，9 个类型）
# ==============================================================================

_vdev_props(911, 11)
_comm_config(912, 11, '在 v11 中改为在通信器级 `ncclNet_v11_t::init()` 阶段传入（v10 时在 `connect()` 传入）。')
_net_props(
    913, 11, key=True,
    extra_what='**v11 演进要点**：在 v10 全部 16 个字段基础上新增 `maxMultiRequestSize`，宣告插件单次多请求批处理容量上限；同时是 `ncclNet_v11_t`、`ncclCollNet_v11_t` 与 `ncclGin_v11_t` 三套最新虚表共用的属性类型（`ncclNetProperties_t` 默认别名即指向本结构）！',
)

N[914] = dict(
    expect='ncclNetCommAttr_v11_t',
    zh='网络通信器并发流提示属性（v11）',
    brief='内嵌在 [[ncclNetAttr_v11_t]] 中的发送/接收方向并发画像：告知网络插件当前工作负载预计的最小/最大并发对端数与每对端流数！',
    what=(
        '外部高性能网络插件（如多 QP / 动态流控 / 拥塞控制面料）如果提前知道“接下来这个集合只会和 1 个邻居通信（Ring），还是同时和 32 个邻居并发通信（AlltoAll）”，'
        '就能针对性调整 QP 数量、缓存水线和流量分片策略！本结构即为单方向（Send 或 Recv）提供并发规模上下界提示（未定义时填 `NCCL_NET_ATTR_UNDEF == -1`）。'
    ),
    life='内嵌在 [[ncclNetAttr_v11_t]]（`sendCommAttr` 与 `recvCommAttr`）中通过 `ncclNet_v11_t::setNetAttr()` 传给网络插件。',
    m={
        'maxConcurrentPeers': '预计同时活跃通信的最大对端数量上限（`int32_t`，`-1` 表示未指定）。',
        'minConcurrentPeers': '预计同时活跃通信的最小对端数量下限（`int32_t`）。',
        'maxFlowsPerPeer': '与单个对端之间预计并发建立的最大网络流（通道/QP）数量上限（`int32_t`）。',
        'minFlowsPerPeer': '与单个对端之间预计并发建立的最小网络流数量下限（`int32_t`）。',
    },
)

N[915] = dict(
    expect='ncclNetAttr_v11_t',
    zh='网络插件通信特征与算法提示包（v11）',
    brief='通过 `ncclNet_v11_t::setNetAttr()` 传递给外部网络插件的综合调优提示包：组合收发并发画像与当前通信器的集合操作、拓扑算法及传输协议！',
    what=(
        'v11 新增的“跨层协作”通道：NCCL 核心层用 `NCCL_NET_ATTR_INIT` 初始化本结构并填入收发并发对端数、每对端流数以及对应的集合类型 `op`、算法 `algo`、协议 `proto`，'
        '让底层外部网络插件能感知上层集合通信模式，做到端到端协同调优！'
    ),
    life='在运行期由 NCCL 构造并通过 `ncclNet_v11_t::setNetAttr(ctx, &attr)` 下发给网络插件。',
    m={
        'sendCommAttr': '发送方向的并发对端数与每对端流数上下界提示（[[ncclNetCommAttr_v11_t]]）。',
        'recvCommAttr': '接收方向的并发对端数与每对端流数上下界提示（[[ncclNetCommAttr_v11_t]]）。',
        'op': '集合/通信操作类型提示（`uint32_t`，如 AllReduce / SendRecv，未指定为 `NCCL_NET_ATTR_UNDEF`）。',
        'algo': 'NCCL 选定的集合算法提示（`uint32_t`，如 Ring / Tree / NVLS）。',
        'proto': 'NCCL 选定的通信协议提示（`uint32_t`，如 LL / LL128 / Simple）。',
    },
)

_net_vtable(
    916, 11, key=True,
    delta_note='**v11 旗舰版相对 v10 的 4 大突破**：(1) 引入按通信器隔离的 `void* ctx` 与 `finalize(ctx)`，并将 `config` 前移到 `init()`；(2) 新增 `setNetAttr(ctx, netAttr)` 下发并发与算法提示；(3) 属性表新增 `maxMultiRequestSize`；(4) NCCL 2.28 内部统一以此版本为 `ncclNet_t` 标准！',
)
_sge(917, 11, 'size_t')
_collnet_vtable(
    918, 11, key=True,
    delta_note='**v11 旗舰版相对 v10 的演进**：`init()` 升级为按通信器创建独立 `void* ctx`（接收 `commId`），`listen()` 接收 `ctx`，并新增 `finalize(ctx)` 实现通信器粒度干净清理；NCCL 内部统一以本结构为 `ncclCollNet_t`。',
)

N[919] = dict(
    expect='ncclGin_v11_t',
    zh='GPU 发起网络（GIN）插件虚表（v11 首发）',
    key=True,
    brief='v11 全新推出的 GPU-Initiated Networking（GIN）插件函数指针表（导出符号 `ncclGinPlugin_v11`，第 16 章 [[ncclGinState.ncclGin]] 的唯一底层契约），同时兼容 Proxy 协助与 GDAKI 网卡直驱双后端！',
    what=(
        '这是第 16 章（C16）整个 GIN 子系统在插件层的标准 ABI 定义！无论是内置 IB GIN 插件（[[ncclGinIbCollComm]]，提供 Proxy 与 GDAKI 双实现）还是第三方网卡厂商开发的 GIN 插件，都实现这 19 个回调：\n'
        '1. **建连与上下文**：`init` → `devices`/`getProperties` → `listen` + 全组 `connect` 建立 `collComm` → GDAKI 模式下调 `createContext()` 生成直交 GPU 的 `devHandle`（Proxy 模式则由上层 `gin_host_proxy.cc` 封装环形队列）；\n'
        '2. **对称窗口注册**：`regMrSym` / `regMrSymDmaBuf` 一次完成本地 MR 注册与全集群远端密钥同步，同时返回 Host 侧 `mhandle` 和 GPU 侧 `ginHandle`（填入第 15 章 [[ncclWindow_vidmem.ginWins]]）；\n'
        '3. **数据面与运维**：Proxy 模式由后台线程调用 `iput` / `iputSignal` / `test` / `ginProgress` 帮 GPU 发包；纯硬件 GDAKI 模式由 Host 定期调用 `queryLastError` 巡检网卡异步故障！'
    ),
    life='由插件导出 `ncclGinPlugin_v11` 符号，在 `src/plugin/net.cc` 中由 `getNcclGin_v11` 加载挂入 [[netPluginLib.ncclGin]]，再赋给 [[ncclGinState.ncclGin]] 使用。',
    sections={
        'name': '插件初始化与拓扑探测',
        'listen': '全组建连与 GPU 设备上下文创建',
        'regMrSym': '对称内存窗口注册与销毁',
        'iput': '单边 Put/Signal 数据面、推进与错误查询',
    },
    m={
        'name': 'GIN 插件名称字符串（`const char*`，用于日志标识）。',
        'init': '初始化 GIN 插件上下文（`init(void** ctx, uint64_t commId, ncclDebugLogger_t logFunction)`）。',
        'devices': '返回支持 GIN 能力的网卡设备数（`devices(int* ndev)`；为 0 时其余回调可置空）。',
        'getProperties': '查询指定网卡的 [[ncclNetProperties_v11_t]] 属性（包含关键的 `netDeviceType` 区分 `GIN_PROXY` 与 `GIN_GDAKI`）。',
        'listen': '在指定网卡创建 GIN 监听对象并生成 128 字节内连接句柄（`listen(ctx, dev, handle, listenComm)`）。',
        'connect': '汇聚全集群 `nranks` 个监听句柄，建立 GIN 集合通信上下文 `collComm`（`connect(ctx, handles, nranks, rank, listenComm, collComm)`）。',
        'createContext': '创建 GPU 设备侧 GIN 上下文并产出移交核函数的卸载句柄 `devHandle`（`createContext(collComm, nSignals, nCounters, ginCtx, devHandle)`；`GIN_PROXY` 模式下不调用，专供 GDAKI 等设备直驱后端）。',
        'regMrSym': '集体对称内存注册（`regMrSym(collComm, data, size, type, mrFlags, mhandle, ginHandle)`）：同步注册本卡 MR 并向全组交换密钥，输出 Host `mhandle` 与设备窗口句柄 `ginHandle`。',
        'regMrSymDmaBuf': '基于 Linux DMA-BUF FD 的集体对称内存注册回调。',
        'deregMrSym': '集体注销已注册的对称内存窗口（`deregMrSym(collComm, mhandle)`）。',
        'destroyContext': '销毁由 `createContext()` 创建的设备侧 GIN 上下文 `ginCtx`。',
        'closeColl': '关闭并释放 GIN 集合通信对象 `collComm`。',
        'closeListen': '关闭并释放 GIN 监听对象 `listenComm`。',
        'iput': '异步单边跨机 Put（`iput(collComm, srcOff, srcMhandle, size, dstOff, dstMhandle, rank, request)`），由 `GIN_PROXY` 代理线程替 GPU 下发给网卡。',
        'iputSignal': '带远端原子信号的异步单边跨机 Put（`iputSignal(..., signalOff, signalMhandle, signalValue, signalOp, request)`），数据落盘后原子触发目标端 `SignalInc`/`SignalAdd`！',
        'test': '轮询 `iput`/`iputSignal` 异步请求是否完成（`test(collComm, request, int* done)`）。',
        'ginProgress': '插件内置进度推进回调（`ginProgress(collComm)`）：若非空且处于 `GIN_PROXY` 模式或 `devHandle.needsProxyProgress == 1`，由第 16 章后台线程循环驱动。',
        'queryLastError': '查询网卡异步错误回调（`queryLastError(ginCtx, bool* hasError)`）：在无 CPU 数据面推进的 GDAKI 模式下尤为关键，防止网卡硬件报错被静默忽略！',
        'finalize': '反初始化并释放 `init()` 创建的插件上下文 `ctx`。',
    },
)


# ==============================================================================
# 第三部分：向下兼容历史版本 ABI v10 → v9 → v8 → v7 → v6（21 个类型）
# ==============================================================================

# --- v10 (net_v10.h, 6 types) ---
_vdev_props(905, 10)
_comm_config(906, 10, '在 v10 中首次引入并在 `ncclNet_v10_t::connect()` 时传入（v11 前移至 `init()`）。')
_net_props(
    907, 10,
    extra_what='**v10 与 v9/v11 对照**：成员集合与 v9 完全一致（16 个字段），仅 `vProps` 类型升级为 [[ncclNetVDeviceProps_v10_t]]；比最新 v11 少一个 `maxMultiRequestSize`。',
)
_net_vtable(
    908, 10,
    delta_note='**v10 相对 v9 的核心新增**：(1) `init()` 增加 `ncclProfilerCallback_t profFunction`；(2) `connect()` 增加 `ncclNetCommConfig_v10_t* config`；(3) `isend`/`irecv` 增加 `phandle`/`phandles` 透传 Profiler 上下文。尚无 v11 的多实例 `ctx`、`finalize` 和 `setNetAttr`。',
)
_sge(909, 10, 'size_t')
_collnet_vtable(
    910, 10,
    delta_note='**v10 与 v9/v11 对照**：方法集与 v9 完全一致（18 成员），仅属性/SGE 类型升至 v10；尚未引入 v11 的 `ctx` 上下文参数与 `finalize`。',
)

# --- v9 (net_v9.h, 5 types) ---
_vdev_props(930, 9)
_net_props(
    931, 9,
    extra_what='**v9 里程碑新增**：一口气加入了 `forceFlush`（强制刷盘）、`vProps`（虚拟多网卡合并 [[ncclNetVDeviceProps_v9_t]]）、`maxP2pBytes` 与 `maxCollBytes`（单次传输上限），奠定了现代大带宽多轨合并的基础！',
)
_net_vtable(
    932, 9,
    delta_note='**v9 相对 v8 的核心演进**：(1) `isend`/`irecv` 长度从 32 位 `int` 升级为 64 位 `size_t`；(2) 新增 `makeVDevice` 创建合并虚拟网卡（vNIC）。尚无 v10 的 Profiler 回调与 `config`。',
)
_sge(933, 9, 'size_t')
_collnet_vtable(
    934, 9,
    delta_note='**v9 相对 v8 的核心演进**：`iallreduce` 计数与 `ncclNetSGE_v9_t.size` 均升级为 64 位 `size_t`，并新增 `makeVDevice` 支持虚拟集合网卡合并。',
)

# --- v8 (net_v8.h, 4 types) ---
_net_props(
    926, 8,
    extra_what='**v8 核心新增**：在 v7 基础上新增 `regIsGlobal` 字段，允许插件声明 MR 注册不绑定特定连接，为全局显存注册缓存与用户缓冲零拷贝（UBR）铺路。',
)
_net_vtable(
    927, 8,
    delta_note='**v8 相对 v7 的核心演进**：`regMr` 的内存注册长度参数从 `int` 升级为 `size_t`，突破单次注册 2GB 显存限制；`isend`/`irecv` 仍为 `int` 长度，尚无 `makeVDevice`。',
)
_sge(928, 8, 'uint32_t')
_collnet_vtable(
    929, 8,
    delta_note='**v8 相对 v7 的重大扩展**：`regMr` 长度升级为 `size_t`，并首次引入 `iallgather` 与 `ireducescatter`（搭配 32 位长度的 [[ncclNetSGE_v8_t]]），让 CollNet 硬件交换机不再局限于 AllReduce！',
)

# --- v7 (net_v7.h, 3 types) ---
_net_props(
    923, 7,
    extra_what='**v7 核心新增**：在 v6 基础上首次加入 `netDeviceType`（[[ncclNetDeviceType]]）与 `netDeviceVersion`，正式开启网卡与 GPU 核函数协同卸载（如 C07 接收端硬件解包 `UNPACK`）！',
)
_net_vtable(
    924, 7,
    delta_note='**v7 相对 v6 的核心演进**：`connect`/`accept` 新增 [[ncclNetDeviceHandle_v7_t]]`**` 参数协商设备卸载，并新增 `getDeviceMr` 与 `irecvConsumed` 两个设备协同回调；`regMr`/`isend`/`irecv` 长度仍为 `int`。',
)
_collnet_vtable(
    925, 7,
    delta_note='**v7 与 v6 对照**：方法签名与 v6 完全一致（15 成员，仅支持 `iallreduce`，`regMr` 仍为 `int` 长度），仅将 `getProperties` 升级为 [[ncclNetProperties_v7_t]]。',
)

# --- v6 (net_v6.h, 3 types) ---
_net_props(
    920, 6,
    extra_what='**v6 经典基线**：NCCL 2.28.9 向后兼容的最早网络插件属性版本，仅包含 9 个核心基础字段（尚无设备卸载、无 `regIsGlobal`、无 `forceFlush`、无虚拟网卡 `vProps`）。',
)
_net_vtable(
    921, 6,
    delta_note='**v6 经典基线**：最早仍受 2.28.9 适配器兼容的点对点插件虚表（17 成员，`NCCL_NET_MAX_REQUESTS_V6 == 8`）：纯 Host 驱动无设备卸载、`regMr`/`isend`/`irecv` 均采用 `int` 长度。',
)
_collnet_vtable(
    922, 6,
    delta_note='**v6 经典基线**：最早受兼容的在网集合插件虚表（15 成员），仅支持 `iallreduce` 且 `regMr`/`iallreduce` 长度与计数为 `int`。',
)
