# -*- coding: utf-8 -*-
"""b21_nvtx3：第 22 章（NVTX3 性能剖析头文件库：src/include/nvtx3/ 下 18 个头文件，全章共 87 个类型，
其中 2 个为 copyOf 自动继承，本文件覆盖全部 85 个非副本类型、508 个成员键）。
严格对照 NCCL 2.28.9 源码逐项核实编写，重点衔接 C20 src/include/nvtx.h。"""

CHAPTER_INTRO = {
    'C22': (
        '在第 20 章（C20 `src/include/nvtx.h`）里，我们看到 NCCL 只用了短短 200 行代码就靠 [[nccl_domain]]、[[payload_schema]]、[[ncclOptionalNvtxScopedRange]] 和 [[ncclOptionalNvtxPayloadRange]] 给每个集合通信 API 打上了丰富的 Nsight Systems 性能标记（受 [[env:NCCL_NVTX_DISABLE]] 开关控制）。\n'
        '这一章带你掀开 `src/include/nvtx3/` 的引擎盖，看看 NVIDIA 官方纯头文件剖析库 **NVTX v3（NVIDIA Tools Extension）** 的底层全貌——为什么它不需要链接任何 `.so` 库、平时不挂剖析器时几乎**零开销**、一旦用 `nsys profile` 拉起程序就能瞬间采集出完整的时间轴、二进制结构体参数和显存生命周期！\n\n'
        '全章 18 个头文件按自顶向下的 5 层架构展开：\n'
        '1. **C 核心事件与资源标注（`nvToolsExt.h`）**：一切打点事件的通用属性包 [[nvtxEventAttributes_v2]]（颜色、分类、消息、标量载荷）与资源命名结构 [[nvtxResourceAttributes_v0]]；\n'
        '2. **结构化二进制载荷 Schema（`nvToolsExtPayload.h`）**：NCCL 2.28 深度使用的黑科技——先通过 [[nvtxPayloadSchemaAttr_v1]] / [[nvtxPayloadSchemaEntry_v1]] 注册一次字段偏移表，再把每次调用的原始结构体零格式化打包进 [[nvtxPayloadData_v1]] 交给 Nsight 离线解码；\n'
        '3. **领域扩展套件（Counters / Mem / CUDA / OpenCL / Sync）**：实时硬件/软件计数器批次（[[nvtxCountersBatch_v1]]）、面向 Compute Sanitizer/Nsight 的自定义显存堆与权限追踪（[[nvtxMemHeapDesc_v1]] / [[nvtxMemRegionsRegisterBatch_v1]]）、以及 CUDA/OpenCL/同步锁资源分类枚举；\n'
        '4. **现代 C++ 零开销包装（`nvtx3.hpp`）**：C20 `nvtx.h` 直接调用的 C++ RAII 工具箱——[[domain]]、[[registered_string_in]]、[[event_attributes]]、[[scoped_range_in]]、[[unique_range_in]] 及编译期 SFINAE 特征模板；\n'
        '5. **延迟注入与函数指针导出表（`nvtxDetail/*`）**：NVTX3 最核心的底层架构——进程内所有 NVTX API 默认指向极轻量的空桩/延迟初始化器（[[nvtxGlobals_t]] 的 73 个函数指针槽），只有检测到 `nsys` 等剖析工具通过注入库注册后，才通过 [[NvtxExportTableCallbacks]] / [[nvtxExtModuleInfo_t]] 把真实现热填进槽位！'
    ),
}

COMMON = {}

N = {}


# ==============================================================================
# 第一部分：NVTX3 C 核心事件属性、消息/载荷与通用资源标注（9 个类型，nvToolsExt.h）
# ==============================================================================

N[807] = dict(
    expect='nvtxColorType_t',
    zh='NVTX 事件颜色编码格式枚举',
    brief='填入 [[nvtxEventAttributes_v2.colorType]]，标明事件在 Nsight Systems 时间轴上的着色字段 `color` 是未指定还是 32 位 ARGB 颜色值。',
    what=(
        '给不同集合原语或阶段涂上不同颜色，在 Nsight Systems 时间轴上一眼就能分辨通信与计算。\n'
        '目前 NVTX3 仅支持 `NVTX_COLOR_ARGB`（`0xAARRGGBB` 格式），由 C++ 封装类 [[color]] 自动填充。'
    ),
    life='保存在 [[nvtxEventAttributes_v2.colorType]] 与 C++ [[color._type]] 中。',
    m={
        'NVTX_COLOR_UNKNOWN': '`0`：未指定颜色，由剖析工具自动分配默认配色。',
        'NVTX_COLOR_ARGB': '`1`：使用 32 位 ARGB 色彩编码（高 8 位 Alpha、次高 8 位 Red、次低 8 位 Green、低 8 位 Blue）。',
    },
)

N[808] = dict(
    expect='nvtxMessageType_t',
    zh='NVTX 事件/资源消息文本类型枚举',
    brief='填入 [[nvtxEventAttributes_v2.messageType]]，告诉剖析器下方联合体 [[nvtxMessageValue_t]] 中放的是 ASCII 字符串、宽字符 Unicode，还是预先注册的高性能句柄（`REGISTERED`）！',
    what=(
        '高频打点最忌讳每次都拷贝长字符串：在 C20 `src/include/nvtx.h` 中，NCCL 通过 `static registered_string_in[nccl_domain]` 把 `__func__` 提前注册成一次性的 `nvtxStringHandle_t`，以后每次事件只需填 `NVTX_MESSAGE_TYPE_REGISTERED` 并传一个指针句柄，彻底省去重复字符串拷贝与哈希！'
    ),
    life='填入 [[nvtxEventAttributes_v2.messageType]]、[[nvtxResourceAttributes_v0.messageType]] 及 C++ [[message.type_]]。',
    m={
        'NVTX_MESSAGE_UNKNOWN': '`0`：未附加消息文本。',
        'NVTX_MESSAGE_TYPE_ASCII': '`1`：消息为普通以 NUL 结尾的 ASCII / UTF-8 字符串（对应 [[nvtxMessageValue_t.ascii]]）。',
        'NVTX_MESSAGE_TYPE_UNICODE': '`2`：消息为宽字符 `wchar_t*` 字符串（对应 [[nvtxMessageValue_t.unicode]]）。',
        'NVTX_MESSAGE_TYPE_REGISTERED': '`3`：消息为经 `nvtxDomainRegisterString*` 预先登记的只读句柄（对应 [[nvtxMessageValue_t.registered]]，高频热路径推荐！）。',
    },
)

N[809] = dict(
    expect='nvtxMessageValue_t',
    zh='NVTX 消息文本多态联合体（ASCII / Unicode / 已注册句柄）',
    brief='与 [[nvtxMessageType_t]] 配对的标签联合体，用于在事件属性 [[nvtxEventAttributes_v2]]、资源命名 [[nvtxResourceAttributes_v0]]、同步对象和内存堆描述中统一携带文本标签。',
    what=(
        '根据外部配对的 `messageType` 字段决定读取哪一个分支：普通 C 字符串读 `ascii`，宽字符串读 `unicode`，零拷贝热路径预注册字符串读 `registered`。'
    ),
    life='值内嵌于 [[nvtxEventAttributes_v2.message]]、[[nvtxResourceAttributes_v0.message]]、[[nvtxMemHeapDesc_v1.message]]、[[nvtxMemRegionNameDesc_v1.name]] 与 [[nvtxSyncUserAttributes_v0.message]]。',
    m={
        'ascii': '指向以 `\\0` 结尾的普通多字节/ASCII 字符串（`const char*`）。',
        'unicode': '指向宽字符字符串（`const wchar_t*`）。',
        'registered': '指向本域内预注册字符串的句柄（`nvtxStringHandle_t`，由 `nvtxDomainRegisterStringA/W` 返回）。',
    },
)

N[810] = dict(
    expect='nvtxPayloadType_t',
    zh='NVTX 基础标量载荷类型枚举（64/32 位整型与浮点）',
    brief='填入 [[nvtxEventAttributes_v2.payloadType]]，指明基础版载荷联合体 [[payload_t]] 中携带的是 64 位/32 位有符号/无符号整数还是单/双精度浮点数（扩展二进制载荷则改用特殊宏 `NVTX_PAYLOAD_TYPE_EXT`）。',
    what=(
        '对于简单打点，NVTX 原生允许给每个事件顺带贴一个 8 字节基础数值（如传输字节数或迭代步号）；若要附带包含十几个字段的复杂结构体（如 NCCL 的 AllReduce 参数），则把 `payloadType` 设为扩展常量，并用 `payload.ullValue` 指向 [[nvtxPayloadData_v1]] 数组！'
    ),
    life='写入 [[nvtxEventAttributes_v2.payloadType]] 与 C++ [[payload.type_]]。',
    m={
        'NVTX_PAYLOAD_UNKNOWN': '`0`：未携带基础数值载荷。',
        'NVTX_PAYLOAD_TYPE_UNSIGNED_INT64': '`1`：载荷为 `uint64_t`（读 [[payload_t.ullValue]]）。',
        'NVTX_PAYLOAD_TYPE_INT64': '`2`：载荷为 `int64_t`（读 [[payload_t.llValue]]）。',
        'NVTX_PAYLOAD_TYPE_DOUBLE': '`3`：载荷为 `double`（读 [[payload_t.dValue]]）。',
        'NVTX_PAYLOAD_TYPE_UNSIGNED_INT32': '`4`：载荷为 `uint32_t`（读 [[payload_t.uiValue]]）。',
        'NVTX_PAYLOAD_TYPE_INT32': '`5`：载荷为 `int32_t`（读 [[payload_t.iValue]]）。',
        'NVTX_PAYLOAD_TYPE_FLOAT': '`6`：载荷为 `float`（读 [[payload_t.fValue]]）。',
    },
)

N[811] = dict(
    expect='nvtxEventAttributes_v2',
    zh='NVTX 核心事件完整属性包（Mark / Push / Start 通用载体）',
    key=True,
    brief='NVTX3 所有事件打点 API（`nvtxDomainMarkEx` / `nvtxDomainRangePushEx` / `nvtxDomainRangeStartEx`）的唯一输入结构体，也是 C++ [[event_attributes]] 的底层核心存储，一次性打包分类、颜色、消息和数值/二进制扩展载荷！',
    what=(
        '每当 C20 [[ncclOptionalNvtxScopedRange.push]] 触发一次 Nsight Systems 打点时，最终送进 `nvtxDomainRangePushEx()` 的就是一个 `nvtxEventAttributes_v2` 指针：\n'
        '- 开头 `version`（固定 `NVTX_VERSION`）与 `size`（`NVTX_EVENT_ATTRIB_STRUCT_SIZE`）用于 ABI 版本校验；\n'
        '- `messageType` + `message` 指定时间轴上显示的名字（NCCL 用预注册函数名句柄）；\n'
        '- `payloadType` + `payload` 在 `NVTX3_FUNC_WITH_PARAMS` 宏中用来传递指向 [[nvtxPayloadData_v1]] 的二进制载荷数组指针！'
    ),
    life='由调用方（或 C++ [[event_attributes]]）在栈上或静态区构造并传给 `nvtx*Ex()` 函数，函数返回后即可销毁。',
    m={
        'version': '结构体 ABI 版本号（必须填 `NVTX_VERSION`）。',
        'size': '结构体字节大小（必须填 `NVTX_EVENT_ATTRIB_STRUCT_SIZE`），供工具校验二进制兼容。',
        'category': '所属分类 ID（默认 `0` 表示未分类，可通过 `nvtxDomainNameCategory*` 给非零 ID 命名）。',
        'colorType': '颜色编码格式（[[nvtxColorType_t]]：`UNKNOWN` 或 `ARGB`）。',
        'color': '32 位事件显示颜色值（当 `colorType == NVTX_COLOR_ARGB` 时按 `0xAARRGGBB` 解析）。',
        'payloadType': '载荷类型标识（基础标量见 [[nvtxPayloadType_t]]，扩展二进制载荷时填扩展类型码）。',
        'reserved0': '4 字节对齐保留字段，必须初始化为 `0`。',
        'payload': '8 字节载荷数值联合体（[[payload_t]]；在扩展二进制载荷模式下存放指向 [[nvtxPayloadData_v1]] 数组的地址或元素数）。',
        'messageType': '消息文本编码格式（[[nvtxMessageType_t]]）。',
        'message': '事件显示名称/消息联合体（[[nvtxMessageValue_t]]）。',
    },
)

N[812] = dict(
    expect='payload_t',
    zh='nvtxEventAttributes_v2 内嵌标量载荷联合体',
    brief='[[nvtxEventAttributes_v2.payload]] 的 8 字节多态数值容器，按 [[nvtxPayloadType_t]] 分别以 64/32 位整数或单/双精度浮点解读。',
    what=(
        '同时被 C++ 封装类 [[payload]] 复用为 `value_type`，保证 C 与 C++ 之间零拷贝直传。'
    ),
    life='内嵌于 [[nvtxEventAttributes_v2.payload]] 与 C++ [[payload.value_]] 中。',
    m={
        'ullValue': '无符号 64 位整数分支（`uint64_t`，同时在扩展载荷模式下用来承载指针或计数编码）。',
        'llValue': '有符号 64 位整数分支（`int64_t`）。',
        'dValue': '双精度浮点分支（`double`）。',
        'uiValue': '无符号 32 位整数分支（`uint32_t`）。',
        'iValue': '有符号 32 位整数分支（`int32_t`）。',
        'fValue': '单精度浮点分支（`float`）。',
    },
)

N[813] = dict(
    expect='nvtxResourceGenericType_t',
    zh='NVTX 通用操作系统/句柄资源类型枚举',
    brief='填入 [[nvtxResourceAttributes_v0.identifierType]]，声明要命名的通用资源是内存指针、64 位句柄、操作系统原生线程 ID 还是 POSIX `pthread_t`。',
    what=(
        'NVTX 允许给任意程序资源起人类可读的名字（例如给每条 Proxy 线程或内存池命名），以便在 Nsight Systems 报告里直接显示名称而非冰冷的十六进制地址。本枚举覆盖与具体 GPU API 无关的通用资源分类（CUDA/OpenCL/Sync 另有专属子枚举）。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]] 传给 `nvtxDomainResourceCreate()`。',
    m={
        'NVTX_RESOURCE_TYPE_UNKNOWN': '`0`：未知资源类型。',
        'NVTX_RESOURCE_TYPE_GENERIC_POINTER': '通过 `void*` 内存指针标识的通用对象（对应 [[identifier_t.pValue]]）。',
        'NVTX_RESOURCE_TYPE_GENERIC_HANDLE': '通过 64 位无符号整数句柄标识的通用资源（对应 [[identifier_t.ullValue]]）。',
        'NVTX_RESOURCE_TYPE_GENERIC_THREAD_NATIVE': '操作系统原生线程 ID（Linux 下即 `gettid()` / Windows 线程 ID）。',
        'NVTX_RESOURCE_TYPE_GENERIC_THREAD_POSIX': 'POSIX 线程句柄（`pthread_t`）。',
    },
)

N[814] = dict(
    expect='nvtxResourceAttributes_v0',
    zh='NVTX 域内资源注册与命名属性包',
    brief='传给 `nvtxDomainResourceCreate(domain, &attr)` 的资源登记表，把某个指针/句柄/线程/CUDA 对象（`identifierType` + `identifier`）与可读名称（`message`）绑定起来！',
    what=(
        '相比旧版分散的 `nvtxNameOsThreadA` / `nvtxNameCudaStreamA`，NVTX v3 推出了统一的域内资源管理机制：任何对象都可以通过本结构体在指定域下注册成 `nvtxResourceHandle_t`，销毁对象时配对调用 `nvtxDomainResourceDestroy()`，精准勾勒资源的完整生命周期。'
    ),
    life='调用 `nvtxDomainResourceCreate()` 时在栈上构造传入。',
    m={
        'version': '结构体 ABI 版本号（`NVTX_VERSION`）。',
        'size': '结构体字节大小（`NVTX_RESOURCE_ATTRIB_STRUCT_SIZE`）。',
        'identifierType': '资源标识类别码（可取 [[nvtxResourceGenericType_t]]、[[nvtxResourceCUDAType_t]]、[[nvtxResourceCUDARTType_t]]、[[nvtxResourceOpenCLType_t]] 或 Sync 资源枚举）。',
        'identifier': '资源唯一标识联合体（[[identifier_t]]：指针或 64 位整型句柄）。',
        'messageType': '资源名称文本类型（[[nvtxMessageType_t]]）。',
        'message': '赋予该资源的可读名称（[[nvtxMessageValue_t]]）。',
    },
)

N[815] = dict(
    expect='identifier_t',
    zh='nvtxResourceAttributes_v0 内嵌资源标识联合体',
    brief='[[nvtxResourceAttributes_v0.identifier]] 的双分支联合体，统一承接指针型资源标识（如 `cudaStream_t`、`pthread_mutex_t*`）与 64 位整型句柄标识（如线程 TID、设备序号）。',
    what=(
        '具体读取 `pValue` 还是 `ullValue`，由外层 [[nvtxResourceAttributes_v0.identifierType]] 决定。'
    ),
    life='内嵌于 [[nvtxResourceAttributes_v0.identifier]]。',
    m={
        'pValue': '常量指针分支（`const void*`），用于标识指针型对象（如 CUDA Stream/Event、POSIX 锁指针、内存地址）。',
        'ullValue': '64 位无符号整型分支（`uint64_t`），用于标识整型 ID/句柄（如 GPU 设备号、线程 ID）。',
    },
)


# ==============================================================================
# 第二部分：结构化二进制载荷 Schema、枚举注册与 Scope（10 个类型，nvToolsExtPayload.h 等）
# ==============================================================================

N[836] = dict(
    expect='nvtxPayloadEntryTypeInfo_v1',
    zh='NVTX 预定义二进制载荷基础类型的尺寸与对齐描述',
    brief='`nvToolsExtPayload.h` 定义的 4 字节描述单元 `(size, align)`：NVTX 扩展初始化时会把一张以 `NVTX_PAYLOAD_ENTRY_TYPE_*` 为下标的本结构数组交给剖析工具，解决不同平台/编译器下 `long`/`size_t`/`void*` 字节宽度和对齐规则差异！',
    what=(
        '剖析工具（如 Nsight Systems）在离线或跨架构解码二进制载荷结构体时，必须知道编译目标程序时 `long` 到底占 4 字节还是 8 字节、自然对齐边界是多少。\n'
        'NVTX3 在头文件中通过 `nvtxExtPayloadTypeInfo.h`（配合 [[_nvtx__PASTE_type]] 等宏）在编译期生成这张静态查询表，经 [[nvtxExtModuleInfo_t.extInfo]] 递交给工具，让工具能准确推算每个省略了显式 `offset` 的字段偏移！'
    ),
    life='作为静态常量数组在载荷扩展初始化时经 [[nvtxExtModuleInfo_t.extInfo]] 交给工具。',
    m={
        'size': '该预定义基础数据类型的字节大小（`sizeof(T)`）。',
        'align': '该预定义基础数据类型的内存对齐字节数（`alignof(T)`）。',
    },
)

N[837] = dict(
    expect='nvtxPayloadData_v1',
    zh='NVTX 单块二进制载荷数据描述符（nvtxPayloadData_t）',
    key=True,
    brief='把一段原始内存结构体绑定到其“解码说明书（`schemaId`）”的轻量三元组 `(schemaId, size, payload)`——正是 C20 `NVTX3_FUNC_WITH_PARAMS` 与 [[ncclOptionalNvtxPayloadRange.payloadData]] 提交二进制参数的核心结构！',
    what=(
        '当你调用 `ncclAllReduce(...)` 时，C20 `src/include/nvtx.h` 会在栈上填好一个轻量结构体 `_payload`，再包成一个 `nvtxPayloadData_t { schemaId, sizeof(_payload), &_payload }` 塞进 `event_attributes`：\n'
        '- 不做任何 `sprintf` 文本格式化，只传 24 字节描述符；\n'
        '- Nsight Systems 在采集期仅做一次极速 `memcpy` 抄走原始字节，在展示期再按 `schemaId` 查之前注册的 [[nvtxPayloadSchemaAttr_v1]] 把每个字段漂亮地还原出来！'
    ),
    life='在每次带载荷的 NVTX 打点事件中于栈上（或 [[ncclOptionalNvtxPayloadRange.payloadData]] 内）构造，事件提交完毕即失效。',
    m={
        'schemaId': '解码蓝图 ID：可以是此前用 [[payload_schema]] 注册的静态/动态结构体 Schema ID（如 `NVTX_SID_AllReduce + STATIC_START`），也可以是预定义基础类型或原始字节标识。',
        'size': '二进制数据块的字节长度（填 `SIZE_MAX` 表示交由工具自行推断，如以 NUL 结尾的 C 字符串）。',
        'payload': '指向待记录原始二进制数据首地址的只读指针（`const void*`）。',
    },
)

N[838] = dict(
    expect='nvtxSemanticsHeader_v1',
    zh='NVTX 载荷条目语义扩展链表的公共头部（nvtxSemanticsHeader_t）',
    brief='挂在 [[nvtxPayloadSchemaEntry_v1.semantics]] 上的可扩展单向链表公共头，允许给某个载荷字段叠加“单位/量程计数器语义”（[[nvtxSemanticsCounter_v1]]）或“作用域语义”（[[nvtxSemanticsScope_v1]]）等多种元信息！',
    what=(
        'NVTX3 用经典的 C 风格“公共头 + `next` 指针链”实现开放扩展：任何语义扩展结构体都把 `nvtxSemanticsHeader_v1` 放在首偏移，剖析工具遍历链表，看到认识的 `(semanticId, version)` 就强转解析，不认识的就顺着 `next` 安全跳过，绝不破坏兼容性。'
    ),
    life='作为 [[nvtxSemanticsCounter_v1.header]] 和 [[nvtxSemanticsScope_v1.header]] 的嵌入式头部长期存活。',
    m={
        'structSize': '整个具体语义扩展结构体的总字节大小（含本头部及后续扩展字段）。',
        'semanticId': '语义扩展类别唯一 ID（如计数器语义或作用域语义标识）。',
        'version': '该语义扩展结构的 ABI 版本号。',
        'next': '指向挂在同一载荷条目或计数器组上的下一个语义扩展节点（单向链表尾为 `NULL`）。',
    },
)

N[839] = dict(
    expect='nvtxPayloadSchemaEntry_v1',
    zh='NVTX 二进制载荷 Schema 单个字段描述项（nvtxPayloadSchemaEntry_t）',
    key=True,
    brief='描述待序列化 C 结构体里**某一个成员变量**的元数据蓝图（类型、名称、字节偏移、数组长度/联合体选择器与附加语义），组成数组后交给 C20 [[payload_schema]] 注册给 Nsight Systems！',
    what=(
        '在 NCCL 源码里（如 `src/include/nvtx_payload_schemas.h`），每个集合通信 API 都有一张 `nvtxPayloadSchemaEntry_t` 数组——例如描述 `AllReduce` 的 `comm`、`count`、`datatype`、`redOp`（甚至嵌套指向用 [[nvtxPayloadEnumAttr_v1]] 注册的 `NVTX_PAYLOAD_ENTRY_NCCL_REDOP` 枚举 Schema ID！），只要填好这张静态表，Nsight Systems 就能把原始二进制准确翻译成带字段名和枚举名的明细表格！'
    ),
    life='通常作为静态只读数组传入 [[nvtxPayloadSchemaAttr_v1.entries]] 经 `nvtxPayloadSchemaRegister()` 注册一次即可反复使用。',
    m={
        'flags': '修饰该字段附加特性的位掩码（`NVTX_PAYLOAD_ENTRY_FLAG_*`，如数组模式、深拷贝/指针解引用、隐藏字段等；普通标量填 `0`）。',
        'type': '字段数据类型 ID：可填预定义基础类型（`NVTX_PAYLOAD_ENTRY_TYPE_*`），也可填另一个自定义 Schema/Enum ID 实现**结构体嵌套与枚举翻译**！',
        'name': '可选字段名称字符串（在 Nsight UI 表格中作为列名显示）。',
        'description': '可选字段详细文字说明（供工具悬停提示展示）。',
        'arrayOrUnionDetail': '多用途细节值：对 C 字符串表示最大长度；对定长/变长数组表示元素个数或长度字段索引；对外部选择联合体表示判别字段的条目下标。',
        'offset': '该字段在二进制数据块中的起始字节偏移（推荐显式填 `offsetof(...)`；填 `0` 时由工具按自然对齐规则自动推算）。',
        'semantics': '可选附加语义扩展单向链表头（[[nvtxSemanticsHeader_v1]]，如附带物理单位或作用域）。',
        'reserved': '未来保留指针，必须置为 `NULL`。',
    },
)

N[840] = dict(
    expect='nvtxPayloadSchemaExtension_v1',
    zh='NVTX 载荷 Schema 属性扩展链表公共头',
    brief='挂在 [[nvtxPayloadSchemaAttr_v1.extension]] 上的可扩展链表头结构，结构与 [[nvtxSemanticsHeader_v1]] 对称，用于在未来为整个 Schema 附加额外元数据而不改动 v1 主结构体布局。',
    what=(
        '允许工具按 `(schemaExtId, version)` 遍历识别针对整张 Schema 表的扩展说明，不认识的扩展可直接跳过。'
    ),
    life='可选挂接在 [[nvtxPayloadSchemaAttr_v1.extension]] 上，注册期间有效。',
    m={
        'structSize': '具体 Schema 扩展结构体的总字节大小。',
        'schemaExtId': 'Schema 扩展类别唯一标识。',
        'version': '该扩展结构的版本号。',
        'next': '指向下一条 Schema 扩展节点的单向链表指针。',
    },
)

N[841] = dict(
    expect='nvtxPayloadSchemaAttr_v1',
    zh='NVTX 二进制载荷 Schema 注册属性总包（nvtxPayloadSchemaAttr_t）',
    key=True,
    brief='传给 `nvtxPayloadSchemaRegister(domain, &attr)` 的结构体蓝图注册总包，也是 C20 [[payload_schema.schema_attr]] 唯一持有的底层结构体——一次性把字段表 `entries`、静态大小 `payloadStaticSize` 与自定义 `schemaId` 告知剖析器！',
    what=(
        '对照 C20 [[payload_schema]] 构造函数可以看得清清楚楚：\n'
        'NCCL 在构造 `payload_schema` 时，先在 `fieldMask` 勾选 `TYPE | ENTRIES | NUM_ENTRIES | STATIC_SIZE | SCHEMA_ID`，把 `type` 设为 `NVTX_PAYLOAD_SCHEMA_TYPE_STATIC`，填上 `entries` 数组、`numEntries`、`sizeof(T)` 以及 `NVTX_SID_* + STATIC_START` 静态 ID，然后注册进 `"NCCL"` 域，全生命周期只做一次！'
    ),
    life='内嵌于 C20 [[payload_schema.schema_attr]]，在首次执行对应 API 时初始化并注册。',
    m={
        'fieldMask': '有效字段位掩码（组合 `NVTX_PAYLOAD_SCHEMA_ATTR_*` 宏，告诉工具以下哪些成员已被填充）。',
        'name': '可选的 Schema 名称字符串（NCCL 中设为 `nullptr`）。',
        'type': '必填：Schema 布局类型（如 `NVTX_PAYLOAD_SCHEMA_TYPE_STATIC` 定长结构体、`DYNAMIC` 变长结构或 `UNION` 联合体）。',
        'flags': '可选的 Schema 附加特性位掩码（`NVTX_PAYLOAD_SCHEMA_FLAG_*`）。',
        'entries': '必填：指向组成该结构体的字段描述数组（[[nvtxPayloadSchemaEntry_v1]]）。',
        'numEntries': '必填：`entries` 数组中的有效字段条目数。',
        'payloadStaticSize': '定长静态 Schema 对应的二进制载荷总字节数（即 `sizeof(Struct)`；动态 Schema 忽略此值）。',
        'packAlign': '若源结构体使用了 `#pragma pack(N)` 紧凑对齐，在此填对齐字节数；默认 `0` 表示遵循自然对齐规则。',
        'schemaId': '静态自定义的 Schema ID（必须落在静态区间 `[STATIC_START, DYNAMIC_START)` 内；若未指定则由工具自动分配动态 ID 返回）。',
        'extension': '可选指向 [[nvtxPayloadSchemaExtension_v1]] 扩展链表的指针。',
    },
)

N[842] = dict(
    expect='nvtxPayloadEnum_v1',
    zh='NVTX 载荷枚举单条键值映射项（nvtxPayloadEnum_t）',
    brief='把一个整数枚举值或位掩码常量映射为人类可读名称的三元组 `(name, value, isFlag)`，组成数组供 [[nvtxPayloadEnumAttr_v1]] 注册（例如 NCCL 用它把 `ncclRedOp_t` 的 `0/1/2/3` 翻译成 `Sum`/`Prod`/`Max`/`Min` 显示在 Nsight 中！）。',
    what=(
        '如果没有枚举注册，二进制载荷里的 `redOp` 或 `datatype` 在 Nsight Systems 里只能显示干巴巴的数字 `0`、`4`、`7`。\n'
        '在 `initNvtxRegisteredEnums()` 中，NCCL 把枚举的每个名字和整数值填成 `nvtxPayloadEnum_t` 数组注册出去，从此时间轴界面直接显示可读枚举名，如果 `isFlag != 0` 还能自动拆解位掩码组合！'
    ),
    life='作为静态常量数组元素挂在 [[nvtxPayloadEnumAttr_v1.entries]] 中注册。',
    m={
        'name': '该枚举常量对应的可读名称字符串（如 `"ncclSum"`）。',
        'value': '该枚举常量的 64 位整数值或位掩码值。',
        'isFlag': '非零表示该条目代表一个可按位或（OR）组合的位标志（Bitset Flag），零表示普通互斥枚举值。',
    },
)

N[843] = dict(
    expect='nvtxPayloadEnumAttr_v1',
    zh='NVTX 载荷枚举类型注册属性包（nvtxPayloadEnumAttr_t）',
    brief='传给 `nvtxPayloadEnumRegister(domain, &attr)` 的枚举定义注册包，赋予一组 [[nvtxPayloadEnum_v1]] 映射表一个专属 `schemaId`（如 C20 的 `NVTX_PAYLOAD_ENTRY_NCCL_REDOP`），供结构体字段直接引用！',
    what=(
        '注册完成后，任何 [[nvtxPayloadSchemaEntry_v1.type]] 只要填上这个枚举的 `schemaId`，Nsight Systems 就会自动按 `sizeOfEnum` 读出对应字节的整数，并在 `entries` 表里查出可读枚举名！'
    ),
    life='在初始化阶段（如 NCCL 的 `initNvtxRegisteredEnums()`）栈上构造并注册进 `"NCCL"` 域。',
    m={
        'fieldMask': '有效字段位掩码（组合 `NVTX_PAYLOAD_ENUM_ATTR_*`）。',
        'name': '可选枚举类型名称字符串。',
        'entries': '必填：指向枚举键值映射项数组（[[nvtxPayloadEnum_v1]]）。',
        'numEntries': '必填：`entries` 数组中的映射项个数。',
        'sizeOfEnum': '该枚举类型在二进制载荷中占用的字节宽度（如 `sizeof(ncclRedOp_t)` 通常为 4 字节）。',
        'schemaId': '分配给该枚举类型的静态 Schema ID（如 `NVTX_PAYLOAD_ENTRY_NCCL_REDOP`）。',
        'extension': '可选的扩展属性链表指针。',
    },
)

N[844] = dict(
    expect='nvtxScopeAttr_v1',
    zh='NVTX 分层作用域（Scope）注册属性包',
    brief='用于向剖析器注册一个树形层级作用域路径（如 `"GPU[0]/Channel[3]"`），将事件或性能计数器（[[nvtxCountersAttr_v1.scopeId]]）精准归属到指定的硬件或逻辑层级轨道！',
    what=(
        '当程序同时采集多机、多 GPU、多通道的指标或事件时，靠平铺字符串很难组织展示层级。\n'
        'Scope 机制支持用 `/` 分隔路径和 `name[key]` 数组下标语法构建一棵嵌套作用域树（基于 `parentScope` 逐级派生），并在 [[nvtxSemanticsScope_v1]] 和 [[nvtxCountersAttr_v1]] 中通过 `scopeId` 引用。'
    ),
    life='调用 `nvtxScopeRegister()` 时在栈上构造传入。',
    m={
        'structSize': '本结构体字节大小（`sizeof(nvtxScopeAttr_t)`），用于版本兼容检查。',
        'path': '相对于 `parentScope` 的 `/` 分隔 UTF-8 路径字符串（支持 `name[key]` 兄弟数组节点语法；空串或 `NULL` 等效）。',
        'parentScope': '父作用域 ID（从根作用域或先前注册的 `scopeId` 向下派生子作用域）。',
        'scopeId': '域内唯一的静态作用域 ID（需位于 `[STATIC_START, DYNAMIC_START)` 静态区间内）。',
    },
)

N[847] = dict(
    expect='nvtxSemanticsScope_v1',
    zh='NVTX 载荷作用域语义扩展节点',
    brief='`nvToolsExtSemanticsScope.h` 定义的语义扩展结构：内嵌 [[nvtxSemanticsHeader_v1]] 头部与一个 `scopeId`，挂载到某载荷条目上即可声明“该字段的值归属于哪个硬件/逻辑作用域”！',
    what=(
        '配合 [[nvtxScopeAttr_v1]] 使用：例如某载荷条目记录某个缓冲或通道指标，通过把本结构体链入 [[nvtxPayloadSchemaEntry_v1.semantics]]，就能将它锚定到对应 `scopeId` 轨道。'
    ),
    life='静态构造并链入 [[nvtxPayloadSchemaEntry_v1.semantics]] 语义链表中。',
    m={
        'header': '公共语义扩展链表头（[[nvtxSemanticsHeader_v1]]，包含 `structSize`、`semanticId`、`version` 与 `next`）。',
        'scopeId': '关联的目标作用域 ID（由 `nvtxScopeRegister()` 定义的静态或动态作用域编号）。',
    },
)


# ==============================================================================
# 第三部分：性能计数器、内存/显存追踪与 CUDA/OpenCL/Sync 扩展（24 个非副本类型）
# ==============================================================================

N[816] = dict(
    expect='nvtxSemanticsCounter_v1',
    zh='NVTX 性能计数器物理单位与量程语义扩展',
    brief='`nvToolsExtCounters.h` 定义的计数器语义扩展节点（`nvToolsExtSemanticsCounters.h` 同名副本自动继承本定义），为计数器或载荷字段标注物理单位（如 `"Bytes/s"`）、分数缩放比例及曲线图上下限 `limits`！',
    what=(
        '当程序通过 NVTX Counters 上报自定义时序指标（例如带宽、队列深度、显存占用率）时，Nsight Systems 需要知道纵坐标单位、是否做缩放换算以及图表推荐的最小/最大显示量程。\n'
        '本结构以 [[nvtxSemanticsHeader_v1]] 开头，既可以挂在整组计数器 [[nvtxCountersAttr_v1.semantics]] 上，也可以挂在单个载荷条目 [[nvtxPayloadSchemaEntry_v1.semantics]] 上。'
    ),
    life='作为只读语义节点挂入 [[nvtxCountersAttr_v1.semantics]] 或载荷 Schema 条目中。',
    m={
        'header': '公共语义扩展链表头（[[nvtxSemanticsHeader_v1]]）。',
        'flags': '行为修饰标志位掩码（控制归一化、量程限制或累计/瞬时值语义）。',
        'unit': '计数器物理单位字符串（大小写不敏感，如 `"B"`、`"us"`、`"GB/s"`、`"% "`）。',
        'unitScaleNumerator': '单位换算比例分子（不使用缩放时须设为 `1`）。',
        'unitScaleDenominator': '单位换算比例分母（不使用缩放时须设为 `1`，实际展示值乘 `Numerator / Denominator`）。',
        'limitType': '指示下方 [[limits_t]] 联合体采用哪种数值分支（`NVTX_COUNTERS_LIMIT_*` 常量）。',
        'limits': '推荐软图表上下限二元区间联合体（[[limits_t]]：`[min, max]`）。',
    },
)

N[817] = dict(
    expect='limits_t',
    zh='nvtxSemanticsCounter_v1 内嵌量程上下限联合体',
    brief='[[nvtxSemanticsCounter_v1.limits]] 的三分支联合体（`nvToolsExtSemanticsCounters.h` 副本自动继承本定义），以 `[min, max]` 两元素数组形式分别支持有符号 64 位整数、无符号 64 位整数与双精度浮点量程。',
    what=(
        '供 Nsight Systems 在绘制计数器折线图时自动设定 Y 轴软边界，具体有效分支由 [[nvtxSemanticsCounter_v1.limitType]] 指定。'
    ),
    life='内嵌于 [[nvtxSemanticsCounter_v1.limits]]。',
    m={
        'i64': '有符号 64 位整型区间 `[下限, 上限]`（`int64_t[2]`）。',
        'u64': '无符号 64 位整型区间 `[下限, 上限]`（`uint64_t[2]`）。',
        'd': '双精度浮点区间 `[下限, 上限]`（`double[2]`）。',
    },
)

N[818] = dict(
    expect='nvtxCountersAttr_v1',
    zh='NVTX 性能计数器组注册属性包',
    brief='传给 `nvtxCountersRegister()` 创建一组自定义性能计数器（返回 `nvtxCountersHandle_t`）的登记表，通过复用二进制载荷 `schemaId` 定义单个采样点的数据结构！',
    what=(
        'NVTX Counters 直接复用了 NVTX Payload 的 Schema 体系：一个计数器组既可以是单一标量（`schemaId` 填基础数值类型），也可以是一次上报多个指标的结构体（`schemaId` 填注册过的结构体 Schema），再通过 `scopeId` 挂到特定 GPU/进程轨道上！'
    ),
    life='在初始化注册计数器组时于栈上构造并传入 `nvtxCountersRegister()`。',
    m={
        'structSize': '本结构体字节大小（`sizeof(nvtxCountersAttr_t)`）。',
        'schemaId': '描述该计数器组单条采样点数据布局的 Schema ID 或预定义基础数值类型 ID。',
        'name': '该计数器组在 Nsight 时间轴上的显示名称字符串。',
        'scopeId': '该计数器组所属的层级作用域 ID（来自 [[nvtxScopeAttr_v1]]）。',
        'semantics': '可选附加语义链表（[[nvtxSemanticsHeader_v1]]，如 [[nvtxSemanticsCounter_v1]] 统一设定整组单位与量程）。',
    },
)

N[819] = dict(
    expect='nvtxCountersBatch_v1',
    zh='NVTX 性能计数器批量采样提交包',
    brief='传给 `nvtxCountersSubmitBatch()` 的批量采样数据包，把一整段连续采样值数组 `counters` 和对应时间戳数组 `timestamps` 一次性喂给剖析工具，摊薄高频打点开销！',
    what=(
        '若采样点结构体本身已经内含时间戳字段，`timestamps` 可填 `NULL`；否则通过 `timestamps` 传入独立时间戳数组或“基准时刻 + 增量”对，实现极低开销的批量时序上报。'
    ),
    life='每次批量提交计数器采样数据时在栈上构造传入 `nvtxCountersSubmitBatch()`。',
    m={
        'hCounter': '目标计数器组句柄（`nvtxCountersHandle_t`，由 `nvtxCountersRegister()` 返回）。',
        'counters': '指向连续二进制采样点数组的只读指针（每个元素布局由 `hCounter` 关联的 `schemaId` 决定）。',
        'cntArrSize': '`counters` 缓冲区的总字节大小（非元素个数）。',
        'timestamps': '可选时间戳数组指针（若采样点结构体已内置时间戳则填 `NULL`）。',
        'tsSize': '`timestamps` 缓冲区的总字节大小。',
    },
)

N[820] = dict(
    expect='nvtxResourceCUDAType_t',
    zh='NVTX CUDA Driver API 资源类型枚举',
    brief='`nvToolsExtCuda.h` 定义的 CUDA 驱动层（Driver API：`CUdevice`/`CUcontext`/`CUstream`/`CUevent`）资源分类码，用于 [[nvtxResourceAttributes_v0.identifierType]] 给驱动层对象命名。',
    what=(
        'NCCL 在混合使用 CUDA Driver API（如 cuMem 虚拟显存、CUcontext）与 Runtime API 时，可用本枚举区分 Driver 层句柄，让 Nsight Systems 精准把名称贴到对应的 CUDA 轨道上。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]]。',
    m={
        'NVTX_RESOURCE_TYPE_CUDA_DEVICE': '标识 CUDA Driver API 设备对象（`CUdevice`）。',
        'NVTX_RESOURCE_TYPE_CUDA_CONTEXT': '标识 CUDA Driver API 上下文对象（`CUcontext`）。',
        'NVTX_RESOURCE_TYPE_CUDA_STREAM': '标识 CUDA Driver API 流对象（`CUstream`）。',
        'NVTX_RESOURCE_TYPE_CUDA_EVENT': '标识 CUDA Driver API 事件对象（`CUevent`）。',
    },
)

N[821] = dict(
    expect='nvtxResourceCUDARTType_t',
    zh='NVTX CUDA Runtime API 资源类型枚举',
    brief='`nvToolsExtCudaRt.h` 定义的 CUDA 运行时层（Runtime API：设备号、`cudaStream_t`、`cudaEvent_t`）资源分类码，用于给 NCCL 内部 `cudaStream_t` 与 `cudaEvent_t` 命名。',
    what=(
        'Runtime API 没有显式 `Context` 概念，因此只包含 Device、Stream、Event 三种资源类型。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]]。',
    m={
        'NVTX_RESOURCE_TYPE_CUDART_DEVICE': '标识 CUDA Runtime API 设备序号（`int`）。',
        'NVTX_RESOURCE_TYPE_CUDART_STREAM': '标识 CUDA Runtime API 流句柄（`cudaStream_t`）。',
        'NVTX_RESOURCE_TYPE_CUDART_EVENT': '标识 CUDA Runtime API 事件句柄（`cudaEvent_t`）。',
    },
)

N[822] = dict(
    expect='nvtxMemRegionRef_t',
    zh='NVTX 内存区域双模引用联合体（虚拟地址指针 / 工具句柄）',
    brief='`nvToolsExtMem.h` 定义的内存区域定位联合体：在标准进程虚拟地址堆中可直接用起始指针 `pointer` 指代区域，在非虚拟地址句柄型内存（如 CUDA Array）中则用工具返回的 `handle` 指代。',
    what=(
        'NVTX Memory 扩展专为自定义内存池/显存分配器（如 PyTorch Caching Allocator 或 NCCL 内部内存池）设计，让 Compute Sanitizer 和 Nsight Systems 能看懂子分配器的真实边界与读写权限，抓出池内越界写（buffer overflow）和释放后使用（use-after-free）！'
    ),
    life='内嵌于 [[nvtxMemRegionsUnregisterBatch_v1.refElements]]、[[nvtxMemRegionNameDesc_v1.region]] 与 [[nvtxMemPermissionsAssignRegionDesc_v1.region]]。',
    m={
        'pointer': '虚拟地址指针分支（当 `refType == NVTX_MEM_REGION_REF_TYPE_POINTER` 时有效）。',
        'handle': '工具分配的不透明区域句柄分支（`nvtxMemRegionHandle_t`，当 `refType == NVTX_MEM_REGION_REF_TYPE_HANDLE` 时有效）。',
    },
)

N[823] = dict(
    expect='nvtxMemVirtualRangeDesc_v1',
    zh='NVTX 线性虚拟内存区间描述符（size + ptr）',
    brief='描述一段连续虚拟内存区间 `[ptr, ptr + size)` 的最常用内存描述符，用于 `NVTX_MEM_TYPE_VIRTUAL_ADDRESS` 类型的堆注册与子区域批量注册/调整大小。',
    what=(
        '当 `nvtxMemHeapDesc_v1.type` 或 `nvtxMemRegionsRegisterBatch_v1.regionType` 设为 `NVTX_MEM_TYPE_VIRTUAL_ADDRESS` 时，`typeSpecificDesc` / `regionDescElements` 指向的就是本结构体（或其数组）。'
    ),
    life='作为 [[nvtxMemHeapDesc_v1.typeSpecificDesc]] 或批量区域数组元素临时传入内存扩展 API。',
    m={
        'size': '该线性虚拟内存区间的字节长度。',
        'ptr': '该虚拟内存区间的起始地址只读指针（`void const*`）。',
    },
)

N[824] = dict(
    expect='nvtxMemHeapDesc_v1',
    zh='NVTX 自定义内存堆（Heap）注册描述符',
    key=True,
    brief='传给 `nvtxMemHeapRegister()` 的内存大池（Heap）登记表：告诉 Compute Sanitizer / Nsight “我向 OS/CUDA 申请了这块大池子，接下来会自己往里切分子区域（Region）进行池化分配”！',
    what=(
        '如果不向内存检查工具报备自定义内存池，工具只能看到外层那一次大 `cudaMalloc`，根本抓不到子分配块之间的越界踩踏。\n'
        '通过注册 `nvtxMemHeapDesc_v1` 并标明用途 `usage`（如普通分配池还是二次切分子分配器）、地址类型 `type` 与可读名称 `message`，工具就能精准跟踪整个池子的生老病死！'
    ),
    life='在自定义内存池创建大块底层内存时构造并传给 `nvtxMemHeapRegister()`。',
    m={
        'extCompatID': '扩展模块兼容性 ID，必须设为 `NVTX_EXT_COMPATID_MEM`。',
        'structSize': '本结构体字节大小（`sizeof(nvtxMemHeapDesc_t)`）。',
        'reserved0': '4 字节保留对齐字段，须置 `0`。',
        'usage': '堆用途特征码（`NVTX_MEM_HEAP_USAGE_*` 常量，不可为 `0`），指示该池是否为子分配器等属性。',
        'type': '内存地址空间类型码（`NVTX_MEM_TYPE_*`，如 `NVTX_MEM_TYPE_VIRTUAL_ADDRESS` 或 CUDA Array 类型），决定下方 `typeSpecificDesc` 的真实结构类型。',
        'typeSpecificDescSize': '`typeSpecificDesc` 指向的具体类型描述符字节大小（不可为 `0`）。',
        'typeSpecificDesc': '指向类型专属描述结构的只读指针（如虚拟内存堆指向 [[nvtxMemVirtualRangeDesc_v1]]）。',
        'category': '归属的 NVTX 分类 ID（默认 `0`）。',
        'messageType': '堆名称文本类型（[[nvtxMessageType_t]]）。',
        'message': '赋予该内存堆的可读名称（[[nvtxMessageValue_t]]）。',
    },
)

N[825] = dict(
    expect='nvtxMemRegionsRegisterBatch_v1',
    zh='NVTX 内存堆子区域批量注册请求包',
    brief='传给 `nvtxMemRegionsRegister()` 的批量登记表，一次性向指定 `heap` 内注册 `regionCount` 个切分出来的子内存区域（并可选回收工具生成的句柄数组 `regionHandleElementsOut`）。',
    what=(
        '支持以 `regionDescElementSize` 步长遍历数组，做到向前兼容新版本更大尺寸的描述符；若 `regionType == NVTX_MEM_TYPE_VIRTUAL_ADDRESS`，`regionHandleElementsOut` 可留 `NULL`，后续直接拿虚拟指针引用区域。'
    ),
    life='调用 `nvtxMemRegionsRegister()` 时在栈上构造传入。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'regionType': '子区域描述符类型码（`NVTX_MEM_TYPE_*`，最常用 `NVTX_MEM_TYPE_VIRTUAL_ADDRESS`）。',
        'heap': '所属父级内存堆句柄（来自 `nvtxMemHeapRegister()` 或 `NVTX_MEM_HEAP_HANDLE_PROCESS_WIDE`）。',
        'regionCount': '本次批量注册的子区域个数。',
        'regionDescElementSize': '数组中单个区域描述元素的字节步长（如 `sizeof(nvtxMemVirtualRangeDesc_t)`）。',
        'regionDescElements': '指向包含 `regionCount` 个区域描述符的数组首地址（如 [[nvtxMemVirtualRangeDesc_v1]] 数组）。',
        'regionHandleElementsOut': '可选输出数组指针：工具将各区域的句柄写入此数组（虚拟地址模式下可填 `NULL`）。',
    },
)

N[826] = dict(
    expect='nvtxMemRegionsResizeBatch_v1',
    zh='NVTX 内存子区域批量调整大小请求包',
    brief='传给 `nvtxMemRegionsResize()` 的批量改尺寸请求包，用于自定义分配器就地扩缩容（如 `realloc` / 动态切片）时同步更新剖析器中的区域边界。',
    what=(
        '与批量注册包类似，按 `regionType` 和 `regionDescElementSize` 步进解析 `regionDescElements` 中的新尺寸描述。'
    ),
    life='调用 `nvtxMemRegionsResize()` 时在栈上构造传入。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'regionType': '区域描述符类型码（`NVTX_MEM_TYPE_*`）。',
        'regionDescCount': '本次批量调整大小的区域数量。',
        'regionDescElementSize': '单个区域描述符元素的字节步长。',
        'regionDescElements': '指向新尺寸区域描述符数组的首地址。',
    },
)

N[827] = dict(
    expect='nvtxMemRegionsUnregisterBatch_v1',
    zh='NVTX 内存子区域批量注销请求包',
    brief='传给 `nvtxMemRegionsUnregister()` 的批量释放通知包：当子分配器回收一块区域时通知工具将其标为已释放，此后若还有野指针读写该地址，Compute Sanitizer 就能当场报错！',
    what=(
        '如果整个父级 Heap 已经被 `nvtxMemHeapUnregister()` 销毁或 `Reset`，则无需再逐个注销里面的子区域。'
    ),
    life='调用 `nvtxMemRegionsUnregister()` 时在栈上构造传入。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'refType': '区域引用方式（`NVTX_MEM_REGION_REF_TYPE_POINTER` 或 `HANDLE`）。',
        'refCount': '本次要注销的区域引用数量。',
        'refElementSize': '单个引用元素的字节步长（`sizeof(nvtxMemRegionRef_t)`）。',
        'refElements': '指向待注销区域引用数组（[[nvtxMemRegionRef_t]]）的首地址。',
    },
)

N[828] = dict(
    expect='nvtxMemRegionNameDesc_v1',
    zh='NVTX 单个内存区域命名描述项',
    brief='[[nvtxMemRegionsNameBatch_v1.regionElements]] 的数组元素，用来给指定已注册内存区域贴上可读名字（如张量名 `"grad_bucket_0"`）与分类 ID。',
    what=(
        '支持在运行时反复重命名同一个内存块（例如显存复用给下一个 Tensor 时立刻改名，让 Nsight 内存时间轴一目了然）。'
    ),
    life='作为数组元素传给 `nvtxMemRegionsName()`。',
    m={
        'regionRefType': '区域引用类型（指针或句柄）。',
        'nameType': '名称文本格式（[[nvtxMessageType_t]]）。',
        'region': '目标内存区域引用（[[nvtxMemRegionRef_t]]）。',
        'name': '赋予该区域的新名称（[[nvtxMessageValue_t]]）。',
        'category': '归属的 NVTX 分类 ID。',
        'reserved0': '4 字节保留对齐字段，须置 `0`。',
    },
)

N[829] = dict(
    expect='nvtxMemRegionsNameBatch_v1',
    zh='NVTX 内存区域批量命名请求包',
    brief='传给 `nvtxMemRegionsName()` 的批量重命名描述符，一次为 `regionCount` 个内存区域批量设置可读名称与分类。',
    what=(
        '封装了一组 [[nvtxMemRegionNameDesc_v1]] 条目，通过 `extCompatID` 和 `regionElementSize` 保证版本前向兼容。'
    ),
    life='调用 `nvtxMemRegionsName()` 时在栈上构造传入。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'reserved0': '保留字段 0，须置 `0`。',
        'regionCount': '本次批量命名的区域条数。',
        'regionElementSize': '单个命名条目的字节步长（`sizeof(nvtxMemRegionNameDesc_t)`）。',
        'regionElements': '指向 [[nvtxMemRegionNameDesc_v1]] 数组的首地址。',
        'reserved1': '保留字段 1，须置 `0`。',
    },
)

N[830] = dict(
    expect='nvtxMemPermissionsAssignRegionDesc_v1',
    zh='NVTX 单区域细粒度访问权限条目',
    brief='[[nvtxMemPermissionsAssignBatch_v1.regionElements]] 的数组元素，为某块内存区域指定只读、可写、允许原子操作或重置权限（`READ`/`WRITE`/`ATOMIC`/`RESET`），供内存检查器抓非法访问！',
    what=(
        '配合 `nvtxMemPermissionsCreate`/`Bind` 使用，可以实现细粒度到单个 CUDA Stream 或线程的显存读写隔离检查（例如确保核函数只读输入张量、绝不误写只读权重区）。'
    ),
    life='作为数组元素传给 `nvtxMemPermissionsAssign()`。',
    m={
        'flags': '权限标志位掩码（`NVTX_MEM_PERMISSIONS_REGION_FLAGS_NONE` / `READ` / `WRITE` / `ATOMIC` / `RESET`）。',
        'regionRefType': '区域引用方式（指针或句柄）。',
        'region': '目标内存区域引用（[[nvtxMemRegionRef_t]]）。',
    },
)

N[831] = dict(
    expect='nvtxMemPermissionsAssignBatch_v1',
    zh='NVTX 内存访问权限批量指派请求包',
    brief='传给 `nvtxMemPermissionsAssign()` 的批量权限更新包，将 `regionCount` 条区域权限规则（[[nvtxMemPermissionsAssignRegionDesc_v1]]）写入目标权限集对象 `permissions`。',
    what=(
        '支持在创建并绑定权限对象（如绑定到进程、GPU 设备或某条 CUDA Stream）后，批量修改其中各个区域的读写许可。'
    ),
    life='调用 `nvtxMemPermissionsAssign()` 时在栈上构造传入。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'reserved0': '保留字段 0，须置 `0`。',
        'permissions': '目标权限集句柄（`nvtxMemPermissionsHandle_t`，来自 `nvtxMemPermissionsCreate` 或 CUDA 设备/进程权限查询）。',
        'regionCount': '本次批量配置的区域权限条数。',
        'regionElementSize': '单个权限条目的字节步长（`sizeof(nvtxMemPermissionsAssignRegionDesc_t)`）。',
        'regionElements': '指向 [[nvtxMemPermissionsAssignRegionDesc_v1]] 数组的首地址。',
        'reserved1': '保留字段 1，须置 `0`。',
    },
)

N[832] = dict(
    expect='NvtxExtMemCallbackId',
    zh='NVTX 内存扩展模块 16 项函数槽位 ID 枚举',
    brief='`nvToolsExtMem.h` 定义的内部回调槽位编号枚举（索引 [[nvtxExtModuleSegment_t.functionSlots]]），一一对应 Heap/Region/Permissions 及 CUDA Peer 权限等 16 个内存扩展函数！',
    what=(
        'NVTX 扩展模块不直接写死函数表字段，而是为每个 API 分配一个固定整数槽位号（Callback ID）：工具注入时按本枚举把自己的实现函数指针填入对应槽位，运行时头文件宏就按槽位号直接跳转执行！'
    ),
    life='作为编译期槽位下标常量用于 NVTX 内存扩展延迟注入分发。',
    m={
        'NVTX3EXT_CBID_nvtxMemHeapRegister': '注册内存堆 `nvtxMemHeapRegister` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemHeapUnregister': '注销内存堆 `nvtxMemHeapUnregister` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemHeapReset': '重置内存堆 `nvtxMemHeapReset` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemRegionsRegister': '批量注册子区域 `nvtxMemRegionsRegister` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemRegionsResize': '批量调整区域大小 `nvtxMemRegionsResize` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemRegionsUnregister': '批量注销子区域 `nvtxMemRegionsUnregister` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemRegionsName': '批量命名区域 `nvtxMemRegionsName` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemPermissionsAssign': '批量指派权限 `nvtxMemPermissionsAssign` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemPermissionsCreate': '创建权限对象 `nvtxMemPermissionsCreate` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemPermissionsDestroy': '销毁权限对象 `nvtxMemPermissionsDestroy` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemPermissionsReset': '重置权限对象 `nvtxMemPermissionsReset` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemPermissionsBind': '绑定权限对象到作用域 `nvtxMemPermissionsBind` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemPermissionsUnbind': '解绑权限对象 `nvtxMemPermissionsUnbind` 的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemCudaGetProcessWidePermissions': '获取 CUDA 进程级全局权限对象的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemCudaGetDeviceWidePermissions': '获取 CUDA 单卡设备级权限对象的槽位 ID。',
        'NVTX3EXT_CBID_nvtxMemCudaSetPeerAccess': '配置 CUDA 多卡 P2P 显存访问权限 `nvtxMemCudaSetPeerAccess` 的槽位 ID。',
        'NVTX3EXT_CBID_MEM_FN_NUM': '内存扩展模块函数槽位总数哨兵值（16）。',
    },
)

N[833] = dict(
    expect='nvtxMemCudaArrayRangeDesc_v1',
    zh='NVTX CUDA Runtime 三维纹理数组（cudaArray_t）子区域描述符',
    brief='`nvToolsExtMemCudaRt.h` 定义的 CUDA Runtime 阵列子区域描述符（对应 `NVTX_MEM_TYPE_CUDA_ARRAY`），通过三维起点 `offset[3]` 与三维跨度 `extent[3]` 描述 `cudaArray_t` 中的一块子立方体区域。',
    what=(
        '普通显存是一维线性地址（用 [[nvtxMemVirtualRangeDesc_v1]] 描述），而 `cudaMallocArray`/`cudaMalloc3DArray` 创建的纹理内存是多维不透明句柄，需要借助本结构体向内存工具描述三维子区域。'
    ),
    life='作为区域描述符传入 `nvtxMemRegionsRegister()`。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'reserved0': '4 字节保留对齐字段，须置 `0`。',
        'src': '源 CUDA Runtime 阵列对象句柄（`cudaArray_t`）。',
        'offset': '长度为 3 的三维坐标起始偏移 `[x, y, z]`。',
        'extent': '长度为 3 的三维区域尺寸 `[width, height, depth]`。',
    },
)

N[834] = dict(
    expect='nvtxMemCuArrayRangeDesc_v1',
    zh='NVTX CUDA Driver 三维阵列（CUarray）子区域描述符',
    brief='`nvToolsExtMemCudaRt.h` 定义的 CUDA Driver API 阵列子区域描述符（对应 `NVTX_MEM_TYPE_CU_ARRAY`），是 [[nvtxMemCudaArrayRangeDesc_v1]] 的驱动层镜像，持有 `CUarray` 句柄。',
    what=(
        '面向直接使用 `cuArrayCreate`/`cuArray3DCreate` 的驱动层代码，字段布局与 Runtime 版完全对称。'
    ),
    life='作为区域描述符传入 `nvtxMemRegionsRegister()`。',
    m={
        'extCompatID': '扩展兼容性 ID（`NVTX_EXT_COMPATID_MEM`）。',
        'structSize': '本结构体字节大小。',
        'reserved0': '4 字节保留对齐字段，须置 `0`。',
        'src': '源 CUDA Driver 阵列对象句柄（`CUarray`）。',
        'offset': '长度为 3 的三维起始偏移 `[x, y, z]`。',
        'extent': '长度为 3 的三维区域尺寸 `[width, height, depth]`。',
    },
)

N[835] = dict(
    expect='nvtxResourceOpenCLType_t',
    zh='NVTX OpenCL 资源类型枚举（7 项）',
    brief='`nvToolsExtOpenCL.h` 定义的 OpenCL 对象资源分类枚举（设备、上下文、命令队列、内存对象、采样器、程序与事件），用于 [[nvtxResourceAttributes_v0.identifierType]] 给 OpenCL 资源命名。',
    what=(
        '作为 NVTX3 完整标准头文件套件的一部分随库内联（NCCL 仅使用 CUDA，不调用 OpenCL 分支）。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]]。',
    m={
        'NVTX_RESOURCE_TYPE_OPENCL_DEVICE': 'OpenCL 设备句柄（`cl_device_id`）。',
        'NVTX_RESOURCE_TYPE_OPENCL_CONTEXT': 'OpenCL 上下文句柄（`cl_context`）。',
        'NVTX_RESOURCE_TYPE_OPENCL_COMMANDQUEUE': 'OpenCL 命令队列句柄（`cl_command_queue`）。',
        'NVTX_RESOURCE_TYPE_OPENCL_MEMOBJECT': 'OpenCL 内存对象句柄（`cl_mem`）。',
        'NVTX_RESOURCE_TYPE_OPENCL_SAMPLER': 'OpenCL 采样器句柄（`cl_sampler`）。',
        'NVTX_RESOURCE_TYPE_OPENCL_PROGRAM': 'OpenCL 程序对象句柄（`cl_program`）。',
        'NVTX_RESOURCE_TYPE_OPENCL_EVENT': 'OpenCL 事件句柄（`cl_event`）。',
    },
)

N[848] = dict(
    expect='nvtxResourceSyncPosixThreadType_t',
    zh='NVTX POSIX 线程同步原语资源类型枚举',
    brief='`nvToolsExtSync.h` 定义的 POSIX `pthread` 同步锁分类枚举（互斥锁、条件变量、读写锁、栅栏、自旋锁、Once），用于给锁对象命名以便 Nsight Systems 展示锁竞争分析。',
    what=(
        '传入 [[nvtxResourceAttributes_v0.identifierType]] 给指定 `pthread_*_t*` 指针命名。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]]。',
    m={
        'NVTX_RESOURCE_TYPE_SYNC_PTHREAD_MUTEX': 'POSIX 互斥锁（`pthread_mutex_t*`）。',
        'NVTX_RESOURCE_TYPE_SYNC_PTHREAD_CONDITION': 'POSIX 条件变量（`pthread_cond_t*`）。',
        'NVTX_RESOURCE_TYPE_SYNC_PTHREAD_RWLOCK': 'POSIX 读写锁（`pthread_rwlock_t*`）。',
        'NVTX_RESOURCE_TYPE_SYNC_PTHREAD_BARRIER': 'POSIX 线程栅栏（`pthread_barrier_t*`）。',
        'NVTX_RESOURCE_TYPE_SYNC_PTHREAD_SPINLOCK': 'POSIX 自旋锁（`pthread_spinlock_t*`）。',
        'NVTX_RESOURCE_TYPE_SYNC_PTHREAD_ONCE': 'POSIX 单次初始化控制对象（`pthread_once_t*`）。',
    },
)

N[849] = dict(
    expect='nvtxResourceSyncWindowsType_t',
    zh='NVTX Windows 平台同步原语资源类型枚举',
    brief='`nvToolsExtSync.h` 定义的 Windows 同步原语分类枚举（Mutex、Semaphore、Event、Critical Section、SRWLock），用于跨平台 NVTX 资源命名。',
    what=(
        '对应 Windows 平台五大常用同步句柄类型，供跨平台代码在 Windows 上向剖析器标注锁对象。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]]。',
    m={
        'NVTX_RESOURCE_TYPE_SYNC_WINDOWS_MUTEX': 'Windows 内核 Mutex 句柄。',
        'NVTX_RESOURCE_TYPE_SYNC_WINDOWS_SEMAPHORE': 'Windows 信号量句柄。',
        'NVTX_RESOURCE_TYPE_SYNC_WINDOWS_EVENT': 'Windows 事件对象句柄。',
        'NVTX_RESOURCE_TYPE_SYNC_WINDOWS_CRITICAL_SECTION': 'Windows 用户态临界区（`CRITICAL_SECTION*`）。',
        'NVTX_RESOURCE_TYPE_SYNC_WINDOWS_SRWLOCK': 'Windows 精简读写锁（`SRWLOCK*`）。',
    },
)

N[850] = dict(
    expect='nvtxResourceSyncLinuxType_t',
    zh='NVTX Linux 原生/内核同步原语资源类型枚举',
    brief='`nvToolsExtSync.h` 定义的 Linux 平台同步对象分类枚举（Mutex、Futex、Semaphore、Completion、Spinlock、Seqlock、RCU），用于标识系统级同步对象。',
    what=(
        '除用户态常用的 `FUTEX` 外，还涵盖了 Linux 内核态常见的锁原语分类，统一接入 NVTX 同步剖析视图。'
    ),
    life='写入 [[nvtxResourceAttributes_v0.identifierType]]。',
    m={
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_MUTEX': 'Linux Mutex 互斥锁。',
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_FUTEX': 'Linux 用户态快速互斥锁（Futex 地址）。',
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_SEMAPHORE': 'Linux 信号量。',
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_COMPLETION': 'Linux Completion 完成等待量。',
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_SPINLOCK': 'Linux 自旋锁。',
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_SEQLOCK': 'Linux 顺序锁（Seqlock）。',
        'NVTX_RESOURCE_TYPE_SYNC_LINUX_RCU': 'Linux 读-拷贝-更新（RCU）同步域。',
    },
)

N[851] = dict(
    expect='nvtxSyncUserAttributes_v0',
    zh='NVTX 用户自定义同步原语创建属性包',
    brief='传给 `nvtxDomainSyncUserCreate()` 的用户态自定义锁/栅栏登记表：当程序手写了原子自旋锁或无锁队列等待时，可通过本结构注册一个 `nvtxSyncUser_t` 并在加锁/失败/成功/释放四个节点打点！',
    what=(
        '操作系统和 pthread 锁容易被剖析器自动截获，但像 NCCL 手写的原子等待或自旋锁剖析器根本看不见；通过 `nvtxDomainSyncUserCreate()` + `AcquireStart/Success/Failed/Releasing` 四连回调，就能把自定义同步等待时间也清晰画在 Nsight Systems 里。'
    ),
    life='在自定义同步对象构造时于栈上填好并传入 `nvtxDomainSyncUserCreate()`。',
    m={
        'version': '结构体 ABI 版本号（`NVTX_VERSION`）。',
        'size': '结构体字节大小（`NVTX_SYNCUSER_ATTRIB_STRUCT_SIZE`）。',
        'messageType': '自定义同步对象名称文本类型（[[nvtxMessageType_t]]）。',
        'message': '赋予该自定义同步对象的可读名称（[[nvtxMessageValue_t]]）。',
    },
)


# ==============================================================================
# 第四部分：nvtx3.hpp — 现代 C++ 零开销 RAII 封装与 SFINAE 特征（25 个类型）
# ==============================================================================

_TRAIT_META = [
    (852, 'always_false', '延迟求值恒假编译期断言特征', '模板内 `static_assert` 专用的类型依赖恒假结构体（继承 `std::false_type`），防止编译器在模板未实例化时就提前触发 `static_assert(false)` 报错。'),
    (853, 'has_name', 'SFINAE 特征主模板：检测类型 T 是否含静态成员 name', '主模板默认继承 `std::false_type`，用于在编译期校验传入 `domain::get` 或 `named_category_in::get` 的标签类型（如 C20 [[nccl_domain]]）是否定义了 `name` 成员。'),
    (854, 'has_name<T, decltype((void)T::name, void())>', 'SFINAE 特征偏特化：类型 T 存在 T::name 时命中为真', '当表达式 `(void)T::name` 合法时匹配本偏特化（继承 `std::true_type`），例如 C20 [[nccl_domain]] 拥有 `static constexpr char const* name{"NCCL"}` 即命中此项。'),
    (855, 'has_id', 'SFINAE 特征主模板：检测类型 T 是否含静态成员 id', '主模板默认继承 `std::false_type`，配合 [[named_category_in]] 校验分类标签类型是否定义了整数 `id`。'),
    (856, 'has_id<T, decltype((void)T::id, void())>', 'SFINAE 特征偏特化：类型 T 存在 T::id 时命中为真', '当 `T::id` 合法存在时匹配本偏特化（继承 `std::true_type`），否则在 `named_category_in::get()` 中给出友好的 `static_assert` 报错提示。'),
    (857, 'has_message', 'SFINAE 特征主模板：检测类型 T 是否含静态成员 message', '主模板默认继承 `std::false_type`，配合 [[registered_string_in]] 校验字符串标签类型是否定义了 `message` 静态常量。'),
    (858, 'has_message<T, decltype((void)T::message, void())>', 'SFINAE 特征偏特化：类型 T 存在 T::message 时命中为真', '当 `T::message` 合法存在时匹配本偏特化（继承 `std::true_type`），支持 `registered_string_in::get()` 一次性编译期注册字符串。'),
    (859, 'is_c_string', 'SFINAE 特征主模板：检测类型 T 能否转为 C 字符串', '主模板默认继承 `std::false_type`，用于校验 `T::name` 或 `T::message` 是否为合法的 `char const*` 或 `wchar_t const*` 字符串字面量。'),
    (860, 'is_c_string<T, typename std::enable_if<std::is_convertible<T, char const*>::value||std::is_convertible<T, wchar_t const*>::value>::type>', 'SFINAE 特征偏特化：可转为 char const* / wchar_t const* 时为真', '当类型 `T` 可隐式转换为窄或宽 C 字符串指针时匹配本偏特化（继承 `std::true_type`），放行后续的域/分类/注册字符串构造。'),
]

for _tid, _exp, _zh, _brief in _TRAIT_META:
    N[_tid] = dict(
        expect=_exp,
        zh=f'nvtx3.hpp：{_zh}',
        brief=_brief,
        what=(
            '这是 `nvtx3.hpp` 内部 `detail` 命名空间里的纯编译期元编程小零件（0 个运行时成员，继承自 `std::true_type` 或 `std::false_type`）。\n'
            'NVTX3 C++ 接口大量采用“空标签结构体（Tag Type）”模式（如 C20 的 `struct nccl_domain { static constexpr char const* name{"NCCL"}; };`）；如果用户不小心拼错了成员名或写错了类型，这组 SFINAE 特征就会在编译期拦截并输出通俗易懂的 `static_assert` 提示！'
        ),
        life='纯编译期类型特征，不产生任何运行时对象或内存占用。',
        m={},
    )

N[861] = dict(
    expect='domain',
    zh='nvtx3.hpp：NVTX 剖析域单例封装类（nvtx3::domain）',
    key=True,
    brief='C20 `src/include/nvtx.h` 高频调用的 `nvtx3::domain::get[nccl_domain]()` 就是本类！它用函数内 `static domain` 单例（Construct-On-First-Use）线程安全地创建并缓存一个 `nvtxDomainHandle_t`，把不同库的事件整齐隔离开！',
    what=(
        '在 C20 [[ncclOptionalNvtxScopedRange]] 和 [[payload_schema]] 中，几乎每一处底层调用都写着 `nvtx3::domain::get[nccl_domain]()`：\n'
        '- 首次调用时才触发一次 `nvtxDomainCreateA("NCCL")`；\n'
        '- C++11 保证了局部 `static` 变量初始化的线程安全性，后续每次调用只需读一次静态地址，几乎零开销；\n'
        '- 借助隐式转换运算符 `operator nvtxDomainHandle_t()`，可以直接无缝传给所有 C 语言 `nvtxDomain*()` API！'
    ),
    life='通过 `domain::get[Tag]()` 构造为进程级函数局部静态单例，程序退出时析构调用 `nvtxDomainDestroy()`。',
    m={
        'domain': '构造函数族：支持按 `char const*` / `wchar_t const*` 创建命名域或按 [[global]] 构造全局默认域（`_domain = nullptr`），禁止拷贝与移动。',
        'operator': '已删除的拷贝赋值与移动赋值运算符（保证每个域句柄的唯一所有权）。',
        'get': '核心静态模板工厂 `domain::get[D]()`：返回对应标签类型 `D`（如 C20 [[nccl_domain]] 或 [[global]]）的唯一静态 `domain const&` 单例！',
        'operatornvtxDomainHandle_t': '隐式类型转换运算符 `operator nvtxDomainHandle_t() const noexcept`，让 `domain` 对象可直接作为 C 句柄实参传递。',
        '~domain': '析构函数：对非全局命名域调用 `nvtxDomainDestroy(_domain)` 释放剖析器域资源。',
        '_domain': '底层 NVTX C 域句柄（`nvtxDomainHandle_t`；全局域为 `nullptr`）。',
    },
)

N[862] = dict(
    expect='global',
    zh='nvtx3.hpp：NVTX 全局默认剖析域标签结构体',
    brief='代表“不属于任何自定义命名域”的全局默认 NVTX 域（`nvtxDomainHandle_t == nullptr`）的空标签类型，作为 [[domain]] / [[scoped_range_in]] / [[registered_string_in]] 的默认模板实参使用。',
    what=(
        '当用户不想新建类似 C20 [[nccl_domain]] 的专属轨道时，直接使用 `nvtx3::domain::get[nvtx3::domain::global]()` 或简写别名 `nvtx3::scoped_range` 即可把事件打到全局默认轨道里。'
    ),
    life='纯编译期空标签结构体（0 个成员）。',
    m={},
)

N[863] = dict(
    expect='rgb',
    zh='nvtx3.hpp：24 位 RGB 色彩三元组（不透明）',
    brief='以三个 8 位通道 `(red, green, blue)` 构造不透明（Alpha=255）颜色的轻量 `constexpr` 结构体，可隐式传给 [[color]] 为时间轴事件上色。',
    what=(
        '让 C++ 开发者无需手算十六进制 `0xFFRRGGBB`，直接写 `nvtx3::rgb{127, 255, 0}` 即可在编译期拼出 ARGB 色值。'
    ),
    life='编译期或栈上临时构造，立即转换并存入 [[color]]。',
    m={
        'component_type': '类型别名 `uint8_t`，表示单颜色通道取值范围 0–255。',
        'rgb': '`constexpr` 构造函数：按红、绿、蓝顺序初始化三个色彩通道。',
        'green': '绿色通道分量（0–255）。',
        'red': '红色通道分量（0–255）。',
        'blue': '蓝色通道分量（0–255）。',
    },
)

N[864] = dict(
    expect='argb',
    zh='nvtx3.hpp：32 位 ARGB 色彩四元组（含透明度）',
    brief='继承自 [[rgb]] 并补充 8 位透明度通道 `alpha` 的 `constexpr` 色彩结构体，用于在编译期构造带透明度的 NVTX 事件配色。',
    what=(
        '传给 [[color]] 构造函数后，通过 `from_bytes_msb_to_lsb(alpha, red, green, blue)` 打包成标准 32 位 `uint32_t` ARGB 整数。'
    ),
    life='编译期或栈上临时值，随即打包进 [[color]]。',
    m={
        'argb': '`constexpr` 构造函数：按 `(alpha, red, green, blue)` 顺序初始化基类 [[rgb]] 与本类 `alpha`。',
        'alpha': '不透明度通道分量（`uint8_t`，`0` 为全透明、`255` 为完全不透明）。',
    },
)

N[865] = dict(
    expect='color',
    zh='nvtx3.hpp：事件配色封装类（nvtx3::color）',
    brief='把十六进制 ARGB 码、[[rgb]] 或 [[argb]] 封装为强类型属性对象，可与 [[message]]、[[category]]、[[payload]] 按任意顺序一起传给 [[event_attributes]] 构造函数！',
    what=(
        'NVTX3 C++ 接口用强类型小对象取代易混淆的整数实参：只要把 `nvtx3::color{...}` 丢进 `event_attributes` 的变参列表，编译器就会自动填好 [[nvtxEventAttributes_v2.colorType]] 和 `color`！'
    ),
    life='临时构造或 `constexpr` 常量，供 [[event_attributes]] 消费。',
    m={
        'value_type': '类型别名 `uint32_t`，表示打包后的 32 位 ARGB 色值。',
        'color': '构造函数族：支持直接接收 32 位十六进制码、[[argb]] 或 [[rgb]]（禁止默认构造，允许拷贝/移动）。',
        'get_value': '`constexpr` 访问器：返回打包后的 32 位 ARGB 颜色整数 `_value`。',
        'get_type': '`constexpr` 访问器：返回色彩格式枚举 `_type`（固定为 `NVTX_COLOR_ARGB`）。',
        '~color': '默认析构函数。',
        'operator': '默认拷贝赋值与移动赋值运算符。',
        'from_bytes_msb_to_lsb': '内部静态 `constexpr` 位打包辅助函数：将 4 个单字节 `(byte3, byte2, byte1, byte0)` 按大端顺序拼成 32 位 `uint32_t`。',
        '_value': '保存打包后的 32 位 ARGB 色值。',
        '_type': '颜色格式枚举 [[nvtxColorType_t]]，默认为 `NVTX_COLOR_ARGB`。',
    },
)

N[866] = dict(
    expect='category',
    zh='nvtx3.hpp：事件分类 ID 封装类（nvtx3::category）',
    brief='强类型包装 32 位无符号分类编号（`id_type = uint32_t`），作为 [[named_category_in]] 的基类，也可直接传给 [[event_attributes]] 为事件指定分类号。',
    what=(
        '在 Nsight Systems 中，同一个分类 ID 下的所有事件可以被一键筛选和分组统计；本类确保分类整数不会与颜色或载荷整数误混。'
    ),
    life='可按值传递或作为 [[named_category_in]] 基类静态单例存活。',
    m={
        'id_type': '类型别名 `uint32_t`，分类编号底层类型。',
        'category': '构造函数族：显式接收 `id_type` 构造（禁用默认无参构造，允许拷贝/移动）。',
        'get_id': '`constexpr` 访问器：返回本对象持有的分类编号 `id_`。',
        '~category': '默认析构函数。',
        'operator': '默认拷贝赋值与移动赋值运算符。',
        'id_': '保存的 32 位无符号事件分类 ID（写入 [[nvtxEventAttributes_v2.category]]）。',
    },
)

N[867] = dict(
    expect='named_category_in',
    zh='nvtx3.hpp：域内具名事件分类模板（named_category_in）',
    brief='继承自 [[category]]，通过 `named_category_in[D]::get[C]()` 一次性在指定域 `D` 中把分类编号 `C::id` 与可读名称 `C::name` 绑定并缓存为静态单例！',
    what=(
        '与 [[domain]] 同样的延迟单例设计：构造时只调用一次 `nvtxDomainNameCategoryA/W(domain::get[D](), id, name)` 给编号起好名字，之后每次打点把该单例传给 [[event_attributes]] 即可免费附带具名分类。'
    ),
    life='通常以函数局部 `static` 单例形式通过 `get[C]()` 获取并伴随进程存活。',
    m={
        'decltype': '内部 SFINAE 分派辅助重载（解析器按返回条件提取的模板检查入口）：校验标签类 `C` 的 `C::name` 为 C 字符串且 `C::id` 为 `uint32_t`。',
        'get': '核心静态模板单例入口 `get[C]()`：对任意带 `id`/`name` 的标签类 `C` 首次调用时完成域内分类命名并返回静态常引用。',
        'named_category_in': '构造函数族：支持用 `(id, char const*)` 或 `(id, wchar_t const*)` 构造并立即向指定域注册分类名。',
        'nvtxDomainNameCategoryA': '窄字符构造函数体内调用的 NVTX C API（将 ASCII 分类名注册到域 `D`）。',
        'nvtxDomainNameCategoryW': '宽字符构造函数体内调用的 NVTX C API（将 Unicode 分类名注册到域 `D`）。',
    },
)

N[868] = dict(
    expect='registered_string_in',
    zh='nvtx3.hpp：域内预注册高速字符串封装模板（registered_string_in）',
    key=True,
    brief='C20 `src/include/nvtx.h` 每个宏里写着的 `static ::nvtx3::v1::registered_string_in[nccl_domain] const nvtx3_func_name__{__func__};` 就是它！首次执行时调用 `nvtxDomainRegisterStringA` 换取唯一句柄 `handle_`，以后每次打点只传一个指针实现零拷贝极致加速！',
    what=(
        '高频通信函数（如 `ncclAllReduce` / `ncclSend`）一秒钟可能被调用成千上万次。\n'
        '每次都把 `"ncclAllReduce"` 原始字符串交给剖析器拷贝太浪费了——用函数内 `static registered_string_in[nccl_domain]` 预注册一次后，工具只需保存一个 `nvtxStringHandle_t` 整数/指针，大幅压低 NVTX 采集开销！'
    ),
    life='典型作为函数内 `static const` 变量在首次执行时初始化一次，伴随进程全程只读复用。',
    m={
        'get': '静态模板单例入口 `get[M]()`：对带 `M::message` 的标签类按首次使用原则注册并返回常引用。',
        'registered_string_in': '构造函数族：接收 `char const*` / `std::string` / `wchar_t const*` / `std::wstring`，调用 `nvtxDomainRegisterStringA/W` 获取句柄存入 `handle_`。',
        'get_handle': '访问器：返回已注册的底层 `nvtxStringHandle_t` 句柄，供 [[message]] 自动填入 `NVTX_MESSAGE_TYPE_REGISTERED`。',
        '~registered_string_in': '默认析构函数（字符串句柄生命周期随域由工具管理，无需手动注销）。',
        'operator': '默认拷贝赋值与移动赋值运算符。',
        'handle_': '底层 NVTX 已注册字符串句柄（`nvtxStringHandle_t`）。',
    },
)

N[869] = dict(
    expect='message',
    zh='nvtx3.hpp：事件消息文本强类型封装类（nvtx3::message）',
    brief='把 `char const*`、`std::string`、`wchar_t const*`、`nvtxStringHandle_t` 或 [[registered_string_in]] 统一包装成 `(type_, value_)` 传给 [[event_attributes]]，并特意 `= delete` 禁用右值临时 `std::string&&` 防止悬空指针！',
    what=(
        'NVTX C 结构 [[nvtxMessageValue_t]] 只保存裸指针不拷贝字符串内容——如果不小心把临时拼接的 `std::string("foo") + bar` 传进来，表达式结束临时字符串就析构了，剖析器读到就是野指针！\n'
        '`nvtx3::message` 非常贴心地把 `message(std::string&&)` 和 `message(std::wstring&&)` 显式 `= delete`，在编译期就堵死了悬空指针 Bug！'
    ),
    life='在构造 [[event_attributes]] 时临时构造并按值拷贝进 `nvtxEventAttributes_v2`。',
    m={
        'value_type': '类型别名 [[nvtxMessageValue_t]]。',
        'message': '构造函数族：支持窄/宽 C 字符串、左值 `std::string`/`std::wstring`、[[registered_string_in]] 与裸 `nvtxStringHandle_t`；显式禁用临时右值 `std::string&&`/`std::wstring&&`。',
        'get_handle': '（从 `registered_string_in` 构造时提取其 `get_handle()` 及双参构造函数签名）。',
        'value_': '底层消息多态联合体（[[nvtxMessageValue_t]]：`ascii` / `unicode` / `registered`）。',
        'get_value': '`constexpr` 访问器：返回底层联合体 `value_`。',
        'get_type': '`constexpr` 访问器：返回消息类型枚举 `type_`（[[nvtxMessageType_t]]）。',
        'type_': '底层消息编码枚举（[[nvtxMessageType_t]]）。',
    },
)

N[870] = dict(
    expect='payload',
    zh='nvtx3.hpp：基础 64/32 位标量载荷封装类（nvtx3::payload）',
    brief='根据传入的 `int64_t`/`int32_t`/`uint64_t`/`uint32_t`/`float`/`double` 实参自动匹配对应的 [[nvtxPayloadType_t]] 枚举并写入 [[payload_t]]，供 [[event_attributes]] 零错误填装基础标量载荷。',
    what=(
        '消除了手写 C 代码时把 `payloadType` 填成 `INT64` 却往 `dValue` 写值的低级错误。'
    ),
    life='构造 [[event_attributes]] 时临时构造。',
    m={
        'value_type': '类型别名 `nvtxEventAttributes_v2::payload_t`（[[payload_t]]）。',
        'payload': '构造函数族：为 6 种整型/浮点基础类型提供独立 `explicit` 重载，自动填写对应 `type_` 与 `value_` 分支。',
        'value_': '底层 8 字节多态标量联合体（[[payload_t]]）。',
        'get_value': '`constexpr` 访问器：返回联合体 `value_`。',
        'get_type': '`constexpr` 访问器：返回类型标签 `type_`（[[nvtxPayloadType_t]]）。',
        'type_': '底层载荷类型枚举（[[nvtxPayloadType_t]]）。',
    },
)

N[871] = dict(
    expect='event_attributes',
    zh='nvtx3.hpp：NVTX 事件属性变参建造者类（nvtx3::event_attributes）',
    key=True,
    brief='C20 `src/include/nvtx.h` 中构造所有 NVTX 打点属性的直接入口！它内部包着一个 [[nvtxEventAttributes_v2]]，支持用任意顺序传入 [[message]]、[[color]]、[[category]]、[[payload]] 甚至扩展载荷 [[nvtxPayloadData_v1]] 数组，并在编译期一次性填妥！',
    what=(
        '看看 C20 `NVTX3_FUNC_WITH_PARAMS` 里那句优雅的代码：\n'
        '`event_attributes const nvtx3_func_attr__{nvtx3_func_name__, nvtx3_bpl__};`\n'
        '靠 C++ 可变参数模板递归委托构造，`event_attributes` 自动识别第 1 个参数是预注册字符串（设 `messageType`/`message`）、第 2 个参数是 `nvtxPayloadData_t[]` 数组（设扩展载荷标志与指针），同时自动填好 `version = NVTX_VERSION` 和 `size = NVTX_EVENT_ATTRIB_STRUCT_SIZE`，调用 `get()` 即可直接递给 `nvtxDomainRangePushEx()`！'
    ),
    life='可作为 `static const`（纯静态消息）或栈上临时对象构造并传给 `push()` / `scoped_range_in`。',
    m={
        'value_type': '类型别名 [[nvtxEventAttributes_v2]]。',
        'event_attributes': '可变参数递归构造函数族：自动识别并填充 [[color]]、[[category]]、[[payload]]、[[message]] 以及扩展二进制载荷 `nvtxPayloadData_t const*`。',
        '~event_attributes': '默认析构函数。',
        'operator': '默认拷贝赋值与移动赋值运算符。',
        'get': '`constexpr` 访问器：返回底层 `nvtxEventAttributes_v2 const*` 指针，供底层 C API 直接消费。',
        'attributes_': '内嵌并零初始化的底层 C 事件属性结构体（[[nvtxEventAttributes_v2]]）。',
    },
)

N[872] = dict(
    expect='scoped_range_in',
    zh='nvtx3.hpp：标准同线程 RAII 作用域范围类（scoped_range_in）',
    brief='构造时立刻调用 `nvtxDomainRangePushEx()`、析构时自动调用 `nvtxDomainRangePop()` 的标准 RAII 打点类，通过删除 `operator new` 与拷贝/移动操作强制对象只活在栈上、严格遵循 LIFO 嵌套栈序！',
    what=(
        '注意对比它与 C20 [[ncclOptionalNvtxScopedRange]] 的区别：`scoped_range_in` 构造时无条件压栈，所以适合不带动态开关的普通函数；为了防止有人误 `new` 到堆上破坏“同线程后进先出（Push/Pop）”语义，它特意 `= delete` 了 `operator new`！\n'
        '若需要跨线程或非嵌套生命周期的范围，则应使用下方的 [[unique_range_in]]（基于 Start/End）。'
    ),
    life='严格作为栈上局部变量存在，与所在 C++ 代码块同生共死。',
    m={
        'scoped_range_in': '构造函数族：支持接收 [[event_attributes]] 或直接透传任意属性变参构造并立刻调用 `nvtxDomainRangePushEx()`；禁止拷贝与移动构造。',
        'operatornew': '显式删除（`= delete`）的堆分配运算符 `operator new`，防止把必须遵循栈序的 Push/Pop 范围错误地分配到堆上。',
        'operator': '显式删除的拷贝赋值与移动赋值运算符。',
        '~scoped_range_in': 'RAII 析构函数：自动调用 `nvtxDomainRangePop()` 闭合本作用域时间区间。',
    },
)

N[873] = dict(
    expect='optional_scoped_range_in',
    zh='nvtx3.hpp：支持延迟条件开启的 RAII 作用域范围类',
    brief='与 C20 [[ncclOptionalNvtxScopedRange]] 思路如出一辙的官方可选范围类：默认构造不触发任何 NVTX 调用（`initialized = false`），仅在运行时条件满足后调用 `begin(attr)` 压栈，析构时按 `initialized` 自动决定是否 `Pop`！',
    what=(
        '适合“范围必须在外层作用域声明，但具体要不要开启打点（或属性参数要到稍后几行才凑齐）取决于运行时条件”的场景。'
    ),
    life='严格栈上存活（已禁用 `operator new` 和拷贝/移动）。',
    m={
        'optional_scoped_range_in': '默认构造函数（只置 `initialized = false`，零 NVTX 开销）；禁止拷贝与移动。',
        'begin': '显式开启成员函数：将 `initialized` 置 `true` 并调用 `nvtxDomainRangePushEx()` 压入范围。',
        '~optional_scoped_range_in': 'RAII 析构函数：仅当 `initialized == true` 时调用 `nvtxDomainRangePop()`。',
        'operatornew': '显式删除的 `operator new`，强制栈上分配。',
        'operator': '显式删除的拷贝赋值与移动赋值运算符。',
        'initialized': '私有布尔标志（初始 `false`），记录是否调用过 `begin()`。',
    },
)

N[874] = dict(
    expect='range_handle',
    zh='nvtx3.hpp：跨线程异步范围 ID 句柄包装（range_handle）',
    brief='满足 `NullablePointer` 概念的轻量值包装类，包裹 `nvtxRangeStartEx()` 返回的 64 位 `nvtxRangeId_t` 句柄，专门充当 [[unique_range_in]] 内部 `std::unique_ptr` 的自定义“指针类型”！',
    what=(
        'NVTX 有两套区间 API：同线程严格嵌套的 `Push/Pop`（无返回值），以及支持跨线程、任意交错重叠的 `Start/End`（返回 `nvtxRangeId_t` 整数 ID）。\n'
        '`nvtx3.hpp` 极其优雅地用 `range_handle` + 自定义删除器 [[end_range_handle]] 直接复用标准库 `std::unique_ptr`，零手写样板代码就实现了可安全 `std::move` 跨线程转移所有权的 [[unique_range_in]]！'
    ),
    life='被 [[unique_range_in.handle_]] 托管，在所有权结束时交给 [[end_range_handle]] 调用 `nvtxDomainRangeEnd()`。',
    m={
        'value_type': '类型别名 `nvtxRangeId_t`（底层 64 位无符号范围标识）。',
        'range_handle': '构造函数族：支持由 `nvtxRangeId_t`、默认空值或 `std::nullptr_t` 构造（满足 `std::unique_ptr` 对自定义指针类型的要求）。',
        'operatorbool': '显式布尔转换运算符：当 `_range_id != null_range_id` 时返回 `true`，供 `unique_ptr` 判空。',
        'get_value': '`constexpr` 访问器：取出底层 `nvtxRangeId_t` 整数值。',
        'null_range_id': '静态编译期空句柄哨兵常量（`nvtxRangeId_t{0}`）。',
        '_range_id': '保存底层 `nvtxRangeId_t` 值的私有成员。',
    },
)

N[875] = dict(
    expect='unique_range_in',
    zh='nvtx3.hpp：可移动/跨线程的独占 Start/End 范围类（unique_range_in）',
    brief='基于 `nvtxDomainRangeStartEx()` / `nvtxDomainRangeEnd()` 的独占所有权范围类：允许放进堆对象、放入容器或 `std::move` 交给另一条线程结束（例如主线程 Start、Proxy 回调线程 End！）。',
    what=(
        '相比 [[scoped_range_in]] 只能死守单线程栈帧，`unique_range_in` 内部用 `std::unique_ptr[range_handle, end_range_handle]` 管理范围 ID：不可拷贝、可自由移动、支持任意交错重叠时间区间，是追踪异步 GPU/网络生命周期的利器！'
    ),
    life='构造时 `Start` 拿 ID，可跨函数/跨线程移动转移，最终析构或重置时自动调用 `End`。',
    m={
        'unique_range_in': '构造函数族：支持接收 [[event_attributes]] 或属性变参发起 `nvtxDomainRangeStartEx()`；允许移动构造、禁止拷贝构造。',
        '~unique_range_in': '默认析构函数（委托 `handle_` 的 `std::unique_ptr` 自动触发 [[end_range_handle]]）。',
        'operator': '允许移动赋值（`= default`）转移范围所有权，禁止拷贝赋值（`= delete`）。',
        'handle_': '底层托管句柄 `std::unique_ptr[range_handle, end_range_handle]`，析构或覆盖时自动调用 `nvtxDomainRangeEnd()`。',
    },
)

N[876] = dict(
    expect='end_range_handle',
    zh='nvtx3.hpp：unique_range_in 的 std::unique_ptr 自定义删除器',
    brief='配合 [[range_handle]] 供 [[unique_range_in.handle_]] 使用的函数对象删除器：当 `unique_ptr` 释放非空句柄时，自动调用 `nvtxDomainRangeEnd(domain::get[D](), h.get_value())` 结束该跨线程区间！',
    what=(
        '借助 C++ 标准库 `unique_ptr` 的 `Deleter::pointer` 扩展机制，把整数型 [[range_handle]] 伪装成“指针”，做到零额外内存分配的 RAII 托管。'
    ),
    life='作为 `std::unique_ptr` 的无状态空基类优化（EBO）删除器存在，占 0 字节空间。',
    m={
        'pointer': '类型别名 [[range_handle]]，告知 `std::unique_ptr` 使用 `range_handle` 而非原生指针来存储句柄。',
        'operator': '函数调用运算符 `operator()(range_handle h)`：调用 `nvtxDomainRangeEnd()` 闭合对应范围。',
    },
)


# ==============================================================================
# 第五部分：nvtxDetail/* — NVTX3 延迟注入引擎、扩展模块与导出表（17 个类型）
# ==============================================================================

N[877] = dict(
    expect='nvtxExtGlobals1_t',
    zh='NVTX 扩展模块全局注入入口指针结构',
    brief='`nvtxDetail/nvtxExtImpl.h` 定义的极简全局结构体，保存整个进程内所有 NVTX 扩展模块（Payload / Mem / Counters）共享的延迟注入初始化函数指针 `injectionFnPtr`！',
    what=(
        '为什么 NVTX3 是纯头文件库却能与外部 `nsys` 剖析器对接？秘密全在 `nvtxDetail/`：\n'
        '- 当你没挂任何剖析器直接运行 NCCL 时，`injectionFnPtr` 为空或指向极快空桩，所有 NVTX 宏几乎是空操作；\n'
        '- 当用 `nsys profile` 启动时，工具通过环境变量（`NVTX_INJECTION64_PATH`）把自己的注入动态库塞进进程；首次调用扩展 API 时，核心层通过导出表拿到工具的扩展初始化函数存入 `injectionFnPtr`，再把各扩展模块的 [[nvtxExtModuleInfo_t]] 递给工具填满真函数槽！'
    ),
    life='进程级全局静态变量，在首次触发任意 NVTX 扩展初始化时填充一次。',
    m={
        'injectionFnPtr': '指向外部剖析工具导出的扩展模块初始化回调（`NvtxExtInitializeInjectionFunc_t`），接收 [[nvtxExtModuleInfo_t]] 完成各扩展 API 函数槽位绑定。',
    },
)

N[878] = dict(
    expect='struct_id',
    zh='nvtxExtPayloadHelperInternal.h：宏自动生成载荷结构体模板骨架',
    brief='`nvtxDetail/nvtxExtPayloadHelperInternal.h` 中由辅助宏 `NVTX_DEFINE_STRUCT_WITH_SCHEMA` 使用的宏展开结构体骨架，用于在声明 C 结构体的同时一条语句同步生成对应的 [[nvtxPayloadSchemaEntry_v1]] 数组！',
    what=(
        '手写两遍结构体定义（一遍 C `struct`、一遍 `nvtxPayloadSchemaEntry_t` 偏移表）很容易改漏出错。\n'
        'NVTX3 提供了宏生成器，把字段列表展开两次：一次生成真实的 C `struct struct_id { ... }`，一次生成对应的 Schema 表；静态分析器解析宏定义体时便捕获了这个占位骨架。'
    ),
    life='预处理宏展开骨架，不直接作为运行时类型使用。',
    m={
        'NVTX_EXT_CONCAT': '预处理宏展开调用：按变参个数拼接 `_NVTX_PAYLOAD_STRUCT_N(...)` 逐一展开每个结构体成员变量定义。',
    },
)

N[879] = dict(
    expect='_nvtx__PASTE_type',
    zh='nvtxExtPayloadTypeInfo.h：前 C11/C++11 平台对齐探测辅助结构（单参宏）',
    brief='在不支持原生 `alignof` 关键字的旧 C99/C++98 编译器上，由 `MKTYPEDEF(type)` 宏构造的 `struct { char c; type d; }` 对齐测算结构——`offsetof(struct, d)` 即精确等于 `type` 的自然内存对齐字节数！',
    what=(
        'C/C++ 结构体填充规则保证了放在 1 字节 `char c` 后面的成员 `d` 必然被编译器填充到 `type` 的最小对齐边界，因此 `offsetof(..., d)` 是最经典的可移植 `alignof` 实现，用于填充 [[nvtxPayloadEntryTypeInfo_v1.align]]！'
    ),
    life='仅在编译期用于 `offsetof` 常量求值，零运行时实例。',
    m={
        'c': '1 字节前置填充哨兵成员（`char`，强制编译器在 `c` 与 `d` 之间插入对齐空洞）。',
        'd': '待测算对齐边界的目标类型成员（其字节偏移量即 `alignof(type)`）。',
    },
)

N[880] = dict(
    expect='_nvtx__PASTE_tname',
    zh='nvtxExtPayloadTypeInfo.h：前 C11/C++11 平台对齐探测辅助结构（双参别名宏）',
    brief='与 [[_nvtx__PASTE_type]] 完全对称，由 `MKTYPEDEF2(type, tname)` 宏为含空格的多词 C 类型（如 `unsigned long`、`long double`）生成合法结构体标识符 `_nvtx_##tname` 来测算对齐值。',
    what=(
        '因为 `unsigned long` 含空格不能直接拼进标识符 `_nvtx_unsigned long`，所以宏额外接收一个单标识符别名 `tname`（如 `ulong`、`longlong`），内部布局同样是 `{ char c; type d; }`。'
    ),
    life='仅在编译期用于 `offsetof` 常量求值，零运行时实例。',
    m={
        'c': '1 字节前置填充哨兵成员（`char`）。',
        'd': '待测算对齐边界的多词基础类型成员。',
    },
)

N[881] = dict(
    expect='nvtxExtModuleSegment_t',
    zh='NVTX 扩展模块函数指针槽位分段描述',
    brief='`nvtxDetail/nvtxExtTypes.h` 定义的扩展模块函数槽位段：把一个扩展模块（如 Mem 或 Payload）的若干 API 函数指针打包成一段连续数组 `functionSlots[slotCount]`，交由剖析工具按槽位 ID（如 [[NvtxExtMemCallbackId]]）原位写入真实现！',
    what=(
        '按“段（Segment）”划分槽位的好处在于，同一扩展模块未来新增 API 时只需追加新 Segment，老工具只填自己认识的 `segmentId`，绝不越界写坏内存！'
    ),
    life='作为静态数组挂在 [[nvtxExtModuleInfo_t.segments]] 中，在扩展延迟初始化时传给注入库填充。',
    m={
        'segmentId': '该扩展模块内的分段编号（同一模块可包含多个版本化槽位段）。',
        'slotCount': '本段 `functionSlots` 数组中的函数指针槽位总数。',
        'functionSlots': '指向 `intptr_t` 函数指针槽位数组的可写指针，由外部剖析工具按回调 ID 填入真实处理函数地址。',
    },
)

N[882] = dict(
    expect='nvtxExtModuleInfo_t',
    zh='NVTX 扩展模块向剖析工具握手注册的总信息包',
    key=True,
    brief='`nvtxDetail/nvtxExtTypes.h` 中扩展模块（Payload / Mem / Counters）与外部剖析注入库握手的统一数据包：同时向工具上报本模块 ID、兼容版本、可写的函数槽位段数组 [[nvtxExtModuleSegment_t]] 以及类型对齐表等额外元数据 `extInfo`！',
    what=(
        '当进程首次调用 `nvtxPayloadSchemaRegister()` 或 `nvtxMemHeapRegister()` 等扩展函数时，头文件内置的初始化桩会填好本结构体并传给 [[nvtxExtGlobals1_t.injectionFnPtr]]：\n'
        '1. 工具检查 `nvtxVer`、`moduleId` 和 `compatId` 确认自己支持该扩展；\n'
        '2. 工具遍历 `segments[0..segmentsCount-1]` 把真实函数指针填进 `functionSlots`；\n'
        '3. 工具如需要额外信息（如 Payload 的 [[nvtxPayloadEntryTypeInfo_v1]] 类型尺寸表）则直接从 `extInfo` 读取！'
    ),
    life='在各扩展头文件延迟初始化期间构造并传入工具注入函数 `NvtxExtInitializeInjectionFunc_t`。',
    m={
        'nvtxVer': '本头文件对应的 NVTX 主版本号（v3 为 `3`）。',
        'structSize': '本结构体字节大小（`sizeof(nvtxExtModuleInfo_t)`），用于前向兼容校验。',
        'moduleId': '扩展模块唯一标识符（区分 Payload、Mem、Counters 等不同扩展模块）。',
        'compatId': '扩展模块二进制兼容版本号（如 `NVTX_EXT_COMPATID_MEM`）。',
        'segmentsCount': '`segments` 数组中的分段数量。',
        'segments': '指向 [[nvtxExtModuleSegment_t]] 槽位分段数组，供工具填入各 API 回调实现。',
        'getExportFunction': '回调函数指针（`NvtxExtGetExportFunction_t`），供工具按需反向查询核心 NVTX 导出的辅助函数。',
        'extInfo': '指向扩展专属只读附加信息的指针（例如 Payload 模块在此传入预定义基础类型的 [[nvtxPayloadEntryTypeInfo_v1]] 尺寸对齐表！）。',
    },
)

N[883] = dict(
    expect='nvtxGlobals_t',
    zh='NVTX3 进程级核心全局状态与 6 大模块函数指针派发总表（73 成员）',
    key=True,
    brief='`nvtxDetail/nvtxImpl.h` 中整个纯头文件 NVTX3 运行时的“神经中枢”！它集中保存初始化状态机 `initState`、暴露给剖析工具的两张导出表（[[NvtxExportTableCallbacks]] / [[NvtxExportTableVersionInfo]]）、全部 **64 个核心 C API 函数指针槽** 以及按模块分组的 6 张二级指针跳表！',
    what=(
        '初学者只要看懂 `nvtxGlobals_t`，就彻底明白了 NVTX3 为什么能做到“纯头文件 + 零链接依赖 + 热注入”：\n'
        '1. **启动前（未初始化态）**：所有 `*_impl_fnptr` 默认指向极轻量的 `nvtxInitOnce` 延迟初始化桩；\n'
        '2. **首次调用任意 NVTX 函数**：初始化桩检查环境变量 `NVTX_INJECTION64_PATH`（由 `nsys` 等工具设置）并尝试 `dlopen` 注入库；\n'
        '3. **注入握手**：把本结构体里的 `etblCallbacks` 与 `etblVersionInfo` 交给工具；工具调用 `GetModuleFunctionTable()` 拿到 `functionTable_CORE` / `CORE2` / `CUDA` / `CUDART` / `OPENCL` / `SYNC` 这 6 张二级指针表，直接往对应的 `*_impl_fnptr` 里写入自己的采集实现（如果没挂剖析器，则全部填成 `NULL` 空操作！）；\n'
        '4. **后续每次调用**：头文件里的内联包装只需一次极快的空指针检查与间接调用，未挂工具时退化为单条预测命中的空分支，几乎零开销！'
    ),
    life='通过弱符号/宏在每个编译单元汇聚为进程级全局对象，伴随进程整个生命周期。',
    sections={
        'initState': '初始化状态机与两张核心导出表（3 项）',
        'nvtxMarkEx_impl_fnptr': 'CORE 模块：无域标记、范围与线程/分类命名（15 项）',
        'nvtxNameCuDeviceA_impl_fnptr': 'CUDA Driver / OpenCL / CUDA Runtime 对象命名（28 项）',
        'nvtxDomainMarkEx_impl_fnptr': 'CORE2 与 SYNC 模块：域级事件、资源、注册字符串与同步原语（21 项）',
        'functionTable_CORE': '按模块索引的 6 张二级函数指针导出表（6 项）',
    },
    m={
        'initState': 'NVTX 初始化原子状态标志（未初始化 / 初始化中 / 已完成），确保多线程首次并发打点时只加载一次注入库。',
        'etblCallbacks': '导出表 1（[[NvtxExportTableCallbacks]]）：向注入工具提供 `GetModuleFunctionTable`，以便工具获取下方 6 张函数表写入回调。',
        'etblVersionInfo': '导出表 2（[[NvtxExportTableVersionInfo]]）：向注入工具汇报本应用编译时使用的 NVTX 版本号。',
        'nvtxMarkEx_impl_fnptr': '`nvtxMarkEx`（全局域扩展瞬时标记）实现函数指针槽。',
        'nvtxMarkA_impl_fnptr': '`nvtxMarkA`（全局域 ASCII 瞬时标记）实现函数指针槽。',
        'nvtxMarkW_impl_fnptr': '`nvtxMarkW`（全局域 Unicode 瞬时标记）实现函数指针槽。',
        'nvtxRangeStartEx_impl_fnptr': '`nvtxRangeStartEx`（全局域异步范围启动）实现函数指针槽。',
        'nvtxRangeStartA_impl_fnptr': '`nvtxRangeStartA`（全局域 ASCII 异步范围启动）实现函数指针槽。',
        'nvtxRangeStartW_impl_fnptr': '`nvtxRangeStartW`（全局域 Unicode 异步范围启动）实现函数指针槽。',
        'nvtxRangeEnd_impl_fnptr': '`nvtxRangeEnd`（全局域异步范围结束）实现函数指针槽。',
        'nvtxRangePushEx_impl_fnptr': '`nvtxRangePushEx`（全局域栈式范围压栈）实现函数指针槽。',
        'nvtxRangePushA_impl_fnptr': '`nvtxRangePushA`（全局域 ASCII 栈式范围压栈）实现函数指针槽。',
        'nvtxRangePushW_impl_fnptr': '`nvtxRangePushW`（全局域 Unicode 栈式范围压栈）实现函数指针槽。',
        'nvtxRangePop_impl_fnptr': '`nvtxRangePop`（全局域栈式范围弹栈）实现函数指针槽。',
        'nvtxNameCategoryA_impl_fnptr': '`nvtxNameCategoryA`（全局域 ASCII 分类命名）实现函数指针槽。',
        'nvtxNameCategoryW_impl_fnptr': '`nvtxNameCategoryW`（全局域 Unicode 分类命名）实现函数指针槽。',
        'nvtxNameOsThreadA_impl_fnptr': '`nvtxNameOsThreadA`（ASCII 操作系统线程命名）实现函数指针槽。',
        'nvtxNameOsThreadW_impl_fnptr': '`nvtxNameOsThreadW`（Unicode 操作系统线程命名）实现函数指针槽。',
        'nvtxNameCuDeviceA_impl_fnptr': '`nvtxNameCuDeviceA`（CUDA Driver 设备 ASCII 命名）函数指针槽。',
        'nvtxNameCuDeviceW_impl_fnptr': '`nvtxNameCuDeviceW`（CUDA Driver 设备 Unicode 命名）函数指针槽。',
        'nvtxNameCuContextA_impl_fnptr': '`nvtxNameCuContextA`（CUDA Driver 上下文 ASCII 命名）函数指针槽。',
        'nvtxNameCuContextW_impl_fnptr': '`nvtxNameCuContextW`（CUDA Driver 上下文 Unicode 命名）函数指针槽。',
        'nvtxNameCuStreamA_impl_fnptr': '`nvtxNameCuStreamA`（CUDA Driver 流 ASCII 命名）函数指针槽。',
        'nvtxNameCuStreamW_impl_fnptr': '`nvtxNameCuStreamW`（CUDA Driver 流 Unicode 命名）函数指针槽。',
        'nvtxNameCuEventA_impl_fnptr': '`nvtxNameCuEventA`（CUDA Driver 事件 ASCII 命名）函数指针槽。',
        'nvtxNameCuEventW_impl_fnptr': '`nvtxNameCuEventW`（CUDA Driver 事件 Unicode 命名）函数指针槽。',
        'nvtxNameClDeviceA_impl_fnptr': '`nvtxNameClDeviceA`（OpenCL 设备 ASCII 命名）函数指针槽。',
        'nvtxNameClDeviceW_impl_fnptr': '`nvtxNameClDeviceW`（OpenCL 设备 Unicode 命名）函数指针槽。',
        'nvtxNameClContextA_impl_fnptr': '`nvtxNameClContextA`（OpenCL 上下文 ASCII 命名）函数指针槽。',
        'nvtxNameClContextW_impl_fnptr': '`nvtxNameClContextW`（OpenCL 上下文 Unicode 命名）函数指针槽。',
        'nvtxNameClCommandQueueA_impl_fnptr': '`nvtxNameClCommandQueueA`（OpenCL 命令队列 ASCII 命名）函数指针槽。',
        'nvtxNameClCommandQueueW_impl_fnptr': '`nvtxNameClCommandQueueW`（OpenCL 命令队列 Unicode 命名）函数指针槽。',
        'nvtxNameClMemObjectA_impl_fnptr': '`nvtxNameClMemObjectA`（OpenCL 内存对象 ASCII 命名）函数指针槽。',
        'nvtxNameClMemObjectW_impl_fnptr': '`nvtxNameClMemObjectW`（OpenCL 内存对象 Unicode 命名）函数指针槽。',
        'nvtxNameClSamplerA_impl_fnptr': '`nvtxNameClSamplerA`（OpenCL 采样器 ASCII 命名）函数指针槽。',
        'nvtxNameClSamplerW_impl_fnptr': '`nvtxNameClSamplerW`（OpenCL 采样器 Unicode 命名）函数指针槽。',
        'nvtxNameClProgramA_impl_fnptr': '`nvtxNameClProgramA`（OpenCL 程序对象 ASCII 命名）函数指针槽。',
        'nvtxNameClProgramW_impl_fnptr': '`nvtxNameClProgramW`（OpenCL 程序对象 Unicode 命名）函数指针槽。',
        'nvtxNameClEventA_impl_fnptr': '`nvtxNameClEventA`（OpenCL 事件 ASCII 命名）函数指针槽。',
        'nvtxNameClEventW_impl_fnptr': '`nvtxNameClEventW`（OpenCL 事件 Unicode 命名）函数指针槽。',
        'nvtxNameCudaDeviceA_impl_fnptr': '`nvtxNameCudaDeviceA`（CUDA Runtime 设备 ASCII 命名）函数指针槽。',
        'nvtxNameCudaDeviceW_impl_fnptr': '`nvtxNameCudaDeviceW`（CUDA Runtime 设备 Unicode 命名）函数指针槽。',
        'nvtxNameCudaStreamA_impl_fnptr': '`nvtxNameCudaStreamA`（CUDA Runtime 流 ASCII 命名）函数指针槽。',
        'nvtxNameCudaStreamW_impl_fnptr': '`nvtxNameCudaStreamW`（CUDA Runtime 流 Unicode 命名）函数指针槽。',
        'nvtxNameCudaEventA_impl_fnptr': '`nvtxNameCudaEventA`（CUDA Runtime 事件 ASCII 命名）函数指针槽。',
        'nvtxNameCudaEventW_impl_fnptr': '`nvtxNameCudaEventW`（CUDA Runtime 事件 Unicode 命名）函数指针槽。',
        'nvtxDomainMarkEx_impl_fnptr': '`nvtxDomainMarkEx`（域内瞬时标记）函数指针槽。',
        'nvtxDomainRangeStartEx_impl_fnptr': '`nvtxDomainRangeStartEx`（域内异步范围启动）函数指针槽。',
        'nvtxDomainRangeEnd_impl_fnptr': '`nvtxDomainRangeEnd`（域内异步范围结束）函数指针槽。',
        'nvtxDomainRangePushEx_impl_fnptr': '`nvtxDomainRangePushEx`（域内栈式范围压栈，C20 `ncclOptionalNvtxScopedRange::push` 直调核心！）函数指针槽。',
        'nvtxDomainRangePop_impl_fnptr': '`nvtxDomainRangePop`（域内栈式范围弹栈，C20 析构自动调用！）函数指针槽。',
        'nvtxDomainResourceCreate_impl_fnptr': '`nvtxDomainResourceCreate`（域内资源注册命名）函数指针槽。',
        'nvtxDomainResourceDestroy_impl_fnptr': '`nvtxDomainResourceDestroy`（域内资源注销）函数指针槽。',
        'nvtxDomainNameCategoryA_impl_fnptr': '`nvtxDomainNameCategoryA`（域内 ASCII 分类命名）函数指针槽。',
        'nvtxDomainNameCategoryW_impl_fnptr': '`nvtxDomainNameCategoryW`（域内 Unicode 分类命名）函数指针槽。',
        'nvtxDomainRegisterStringA_impl_fnptr': '`nvtxDomainRegisterStringA`（域内 ASCII 字符串预注册，C20 `registered_string_in` 调用！）函数指针槽。',
        'nvtxDomainRegisterStringW_impl_fnptr': '`nvtxDomainRegisterStringW`（域内 Unicode 字符串预注册）函数指针槽。',
        'nvtxDomainCreateA_impl_fnptr': '`nvtxDomainCreateA`（创建 ASCII 命名域，C20 `domain::get[nccl_domain]()` 调用！）函数指针槽。',
        'nvtxDomainCreateW_impl_fnptr': '`nvtxDomainCreateW`（创建 Unicode 命名域）函数指针槽。',
        'nvtxDomainDestroy_impl_fnptr': '`nvtxDomainDestroy`（销毁命名域）函数指针槽。',
        'nvtxInitialize_impl_fnptr': '`nvtxInitialize`（显式提前触发 NVTX 初始化）函数指针槽。',
        'nvtxDomainSyncUserCreate_impl_fnptr': '`nvtxDomainSyncUserCreate`（创建用户自定义同步对象）函数指针槽。',
        'nvtxDomainSyncUserDestroy_impl_fnptr': '`nvtxDomainSyncUserDestroy`（销毁用户自定义同步对象）函数指针槽。',
        'nvtxDomainSyncUserAcquireStart_impl_fnptr': '`nvtxDomainSyncUserAcquireStart`（记录开始尝试获取锁）函数指针槽。',
        'nvtxDomainSyncUserAcquireFailed_impl_fnptr': '`nvtxDomainSyncUserAcquireFailed`（记录尝试加锁失败）函数指针槽。',
        'nvtxDomainSyncUserAcquireSuccess_impl_fnptr': '`nvtxDomainSyncUserAcquireSuccess`（记录成功持有锁）函数指针槽。',
        'nvtxDomainSyncUserReleasing_impl_fnptr': '`nvtxDomainSyncUserReleasing`（记录正在释放锁）函数指针槽。',
        'functionTable_CORE': '指向 `CORE` 模块全部函数指针槽地址的二级指针数组（按 [[NvtxCallbackIdCore]] 索引）。',
        'functionTable_CUDA': '指向 `CUDA` Driver 命名函数指针槽地址的二级指针数组（按 [[NvtxCallbackIdCuda]] 索引）。',
        'functionTable_OPENCL': '指向 `OPENCL` 命名函数指针槽地址的二级指针数组（按 [[NvtxCallbackIdOpenCL]] 索引）。',
        'functionTable_CUDART': '指向 `CUDART` Runtime 命名函数指针槽地址的二级指针数组（按 [[NvtxCallbackIdCudaRt]] 索引）。',
        'functionTable_CORE2': '指向 `CORE2`（v3 域级核心 API）函数指针槽地址的二级指针数组（按 [[NvtxCallbackIdCore2]] 索引）。',
        'functionTable_SYNC': '指向 `SYNC`（用户态同步原语 API）函数指针槽地址的二级指针数组（按 [[NvtxCallbackIdSync]] 索引）。',
    },
)

N[884] = dict(
    expect='NvtxCallbackModule',
    zh='NVTX 核心回调功能模块 ID 枚举',
    brief='传给 [[NvtxExportTableCallbacks]] 中 `GetModuleFunctionTable(module, ...)` 的模块选择器，用于让注入工具逐一索取 [[nvtxGlobals_t]] 中的 6 张函数指针表！',
    what=(
        '工具在初始化回调里依次传入 `CORE`、`CORE2`、`CUDA`、`CUDART`、`OPENCL`、`SYNC`，拿到对应模块的函数槽位表地址并填上自己关心的挂钩函数。'
    ),
    life='作为参数传给 `GetModuleFunctionTable()`。',
    m={
        'NVTX_CB_MODULE_INVALID': '`0`：无效占位模块 ID。',
        'NVTX_CB_MODULE_CORE': '`1`：基础核心模块（v1/v2 无域 Mark/Range/Thread 命名，对应 `functionTable_CORE`）。',
        'NVTX_CB_MODULE_CUDA': '`2`：CUDA Driver API 命名模块（对应 `functionTable_CUDA`）。',
        'NVTX_CB_MODULE_OPENCL': '`3`：OpenCL API 命名模块（对应 `functionTable_OPENCL`）。',
        'NVTX_CB_MODULE_CUDART': '`4`：CUDA Runtime API 命名模块（对应 `functionTable_CUDART`）。',
        'NVTX_CB_MODULE_CORE2': '`5`：v3 域级核心模块（Domain/Resource/RegisterString 等，对应 `functionTable_CORE2`）。',
        'NVTX_CB_MODULE_SYNC': '`6`：用户自定义同步原语模块（对应 `functionTable_SYNC`）。',
        'NVTX_CB_MODULE_SIZE': '模块总数哨兵值（7）。',
        'NVTX_CB_MODULE_FORCE_INT': '`0x7fffffff`：强制编译器将该枚举按 32 位 `int` 宽度布局以保证跨编译器 ABI 稳定。',
    },
)

N[885] = dict(
    expect='NvtxCallbackIdCore',
    zh='NVTX CORE 模块 15 项回调槽位下标枚举',
    brief='索引 [[nvtxGlobals_t.functionTable_CORE]] 的固定函数槽位编号，一一对应 v1/v2 全局域 Mark、RangeStart/End、RangePush/Pop 及分类/线程命名 API。',
    what=(
        '注入工具通过 `out_table[NVTX_CBID_CORE_*]` 精确定位并覆写对应全局函数指针槽，且新常量只能加在 `SIZE` 之前以维持向后兼容。'
    ),
    life='注入工具挂载 `CORE` 模块回调时的数组下标常量。',
    m={
        'NVTX_CBID_CORE_INVALID': '`0`：无效占位槽位。',
        'NVTX_CBID_CORE_MarkEx': '`nvtxMarkEx` 槽位下标。',
        'NVTX_CBID_CORE_MarkA': '`nvtxMarkA` 槽位下标。',
        'NVTX_CBID_CORE_MarkW': '`nvtxMarkW` 槽位下标。',
        'NVTX_CBID_CORE_RangeStartEx': '`nvtxRangeStartEx` 槽位下标。',
        'NVTX_CBID_CORE_RangeStartA': '`nvtxRangeStartA` 槽位下标。',
        'NVTX_CBID_CORE_RangeStartW': '`nvtxRangeStartW` 槽位下标。',
        'NVTX_CBID_CORE_RangeEnd': '`nvtxRangeEnd` 槽位下标。',
        'NVTX_CBID_CORE_RangePushEx': '`nvtxRangePushEx` 槽位下标。',
        'NVTX_CBID_CORE_RangePushA': '`nvtxRangePushA` 槽位下标。',
        'NVTX_CBID_CORE_RangePushW': '`nvtxRangePushW` 槽位下标。',
        'NVTX_CBID_CORE_RangePop': '`nvtxRangePop` 槽位下标。',
        'NVTX_CBID_CORE_NameCategoryA': '`nvtxNameCategoryA` 槽位下标。',
        'NVTX_CBID_CORE_NameCategoryW': '`nvtxNameCategoryW` 槽位下标。',
        'NVTX_CBID_CORE_NameOsThreadA': '`nvtxNameOsThreadA` 槽位下标。',
        'NVTX_CBID_CORE_NameOsThreadW': '`nvtxNameOsThreadW` 槽位下标。',
        'NVTX_CBID_CORE_SIZE': '`CORE` 模块槽位总数哨兵值。',
        'NVTX_CBID_CORE_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[886] = dict(
    expect='NvtxCallbackIdCore2',
    zh='NVTX CORE2（v3 域级核心）15 项回调槽位下标枚举',
    brief='索引 [[nvtxGlobals_t.functionTable_CORE2]] 的固定函数槽位编号，涵盖 NCCL C20 `src/include/nvtx.h` 实际调用的全部域级 API（`DomainCreateA`、`DomainRegisterStringA`、`DomainRangePushEx`、`DomainRangePop` 等）！',
    what=(
        '相比旧版无域 `CORE`，`CORE2` 是 NVTX v3 的绝对主角：所有支持命名域隔离与高性能预注册字符串的接口都在这张表里绑定。'
    ),
    life='注入工具挂载 `CORE2` 模块回调时的数组下标常量。',
    m={
        'NVTX_CBID_CORE2_INVALID': '`0`：无效占位槽位。',
        'NVTX_CBID_CORE2_DomainMarkEx': '`nvtxDomainMarkEx` 槽位下标。',
        'NVTX_CBID_CORE2_DomainRangeStartEx': '`nvtxDomainRangeStartEx` 槽位下标。',
        'NVTX_CBID_CORE2_DomainRangeEnd': '`nvtxDomainRangeEnd` 槽位下标。',
        'NVTX_CBID_CORE2_DomainRangePushEx': '`nvtxDomainRangePushEx` 槽位下标（NCCL 域内压栈核心入口）。',
        'NVTX_CBID_CORE2_DomainRangePop': '`nvtxDomainRangePop` 槽位下标（NCCL 域内弹栈核心入口）。',
        'NVTX_CBID_CORE2_DomainResourceCreate': '`nvtxDomainResourceCreate` 槽位下标。',
        'NVTX_CBID_CORE2_DomainResourceDestroy': '`nvtxDomainResourceDestroy` 槽位下标。',
        'NVTX_CBID_CORE2_DomainNameCategoryA': '`nvtxDomainNameCategoryA` 槽位下标。',
        'NVTX_CBID_CORE2_DomainNameCategoryW': '`nvtxDomainNameCategoryW` 槽位下标。',
        'NVTX_CBID_CORE2_DomainRegisterStringA': '`nvtxDomainRegisterStringA` 槽位下标。',
        'NVTX_CBID_CORE2_DomainRegisterStringW': '`nvtxDomainRegisterStringW` 槽位下标。',
        'NVTX_CBID_CORE2_DomainCreateA': '`nvtxDomainCreateA` 槽位下标。',
        'NVTX_CBID_CORE2_DomainCreateW': '`nvtxDomainCreateW` 槽位下标。',
        'NVTX_CBID_CORE2_DomainDestroy': '`nvtxDomainDestroy` 槽位下标。',
        'NVTX_CBID_CORE2_Initialize': '`nvtxInitialize` 槽位下标。',
        'NVTX_CBID_CORE2_SIZE': '`CORE2` 模块槽位总数哨兵值。',
        'NVTX_CBID_CORE2_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[887] = dict(
    expect='NvtxCallbackIdCuda',
    zh='NVTX CUDA Driver 模块 8 项回调槽位下标枚举',
    brief='索引 [[nvtxGlobals_t.functionTable_CUDA]] 的固定函数槽位编号，对应 CUDA Driver API 设备/上下文/流/事件的 ASCII 与 Unicode 命名函数。',
    what=(
        '供 Nsight Systems 等工具注入 CUDA Driver 对象命名实现。'
    ),
    life='注入工具挂载 `CUDA` 模块回调时的数组下标常量。',
    m={
        'NVTX_CBID_CUDA_INVALID': '`0`：无效占位槽位。',
        'NVTX_CBID_CUDA_NameCuDeviceA': '`nvtxNameCuDeviceA` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuDeviceW': '`nvtxNameCuDeviceW` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuContextA': '`nvtxNameCuContextA` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuContextW': '`nvtxNameCuContextW` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuStreamA': '`nvtxNameCuStreamA` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuStreamW': '`nvtxNameCuStreamW` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuEventA': '`nvtxNameCuEventA` 槽位下标。',
        'NVTX_CBID_CUDA_NameCuEventW': '`nvtxNameCuEventW` 槽位下标。',
        'NVTX_CBID_CUDA_SIZE': '`CUDA` 模块槽位总数哨兵值。',
        'NVTX_CBID_CUDA_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[888] = dict(
    expect='NvtxCallbackIdCudaRt',
    zh='NVTX CUDA Runtime 模块 6 项回调槽位下标枚举',
    brief='索引 [[nvtxGlobals_t.functionTable_CUDART]] 的固定函数槽位编号，对应 CUDA Runtime 设备/流/事件的 ASCII 与 Unicode 命名函数。',
    what=(
        '供注入工具挂载 `nvtxNameCudaDevice/Stream/Event` 系列函数实现。'
    ),
    life='注入工具挂载 `CUDART` 模块回调时的数组下标常量。',
    m={
        'NVTX_CBID_CUDART_INVALID': '`0`：无效占位槽位。',
        'NVTX_CBID_CUDART_NameCudaDeviceA': '`nvtxNameCudaDeviceA` 槽位下标。',
        'NVTX_CBID_CUDART_NameCudaDeviceW': '`nvtxNameCudaDeviceW` 槽位下标。',
        'NVTX_CBID_CUDART_NameCudaStreamA': '`nvtxNameCudaStreamA` 槽位下标。',
        'NVTX_CBID_CUDART_NameCudaStreamW': '`nvtxNameCudaStreamW` 槽位下标。',
        'NVTX_CBID_CUDART_NameCudaEventA': '`nvtxNameCudaEventA` 槽位下标。',
        'NVTX_CBID_CUDART_NameCudaEventW': '`nvtxNameCudaEventW` 槽位下标。',
        'NVTX_CBID_CUDART_SIZE': '`CUDART` 模块槽位总数哨兵值。',
        'NVTX_CBID_CUDART_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[889] = dict(
    expect='NvtxCallbackIdOpenCL',
    zh='NVTX OpenCL 模块 14 项回调槽位下标枚举',
    brief='索引 [[nvtxGlobals_t.functionTable_OPENCL]] 的固定函数槽位编号，对应 7 类 OpenCL 对象的 ASCII 与 Unicode 命名函数。',
    what=(
        '供注入工具挂载 OpenCL 对象命名回调。'
    ),
    life='注入工具挂载 `OPENCL` 模块回调时的数组下标常量。',
    m={
        'NVTX_CBID_OPENCL_INVALID': '`0`：无效占位槽位。',
        'NVTX_CBID_OPENCL_NameClDeviceA': '`nvtxNameClDeviceA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClDeviceW': '`nvtxNameClDeviceW` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClContextA': '`nvtxNameClContextA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClContextW': '`nvtxNameClContextW` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClCommandQueueA': '`nvtxNameClCommandQueueA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClCommandQueueW': '`nvtxNameClCommandQueueW` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClMemObjectA': '`nvtxNameClMemObjectA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClMemObjectW': '`nvtxNameClMemObjectW` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClSamplerA': '`nvtxNameClSamplerA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClSamplerW': '`nvtxNameClSamplerW` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClProgramA': '`nvtxNameClProgramA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClProgramW': '`nvtxNameClProgramW` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClEventA': '`nvtxNameClEventA` 槽位下标。',
        'NVTX_CBID_OPENCL_NameClEventW': '`nvtxNameClEventW` 槽位下标。',
        'NVTX_CBID_OPENCL_SIZE': '`OPENCL` 模块槽位总数哨兵值。',
        'NVTX_CBID_OPENCL_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[890] = dict(
    expect='NvtxCallbackIdSync',
    zh='NVTX SYNC 模块 6 项回调槽位下标枚举',
    brief='索引 [[nvtxGlobals_t.functionTable_SYNC]] 的固定函数槽位编号，对应用户态自定义同步锁的创建、销毁与加锁/失败/成功/释放 4 态回调。',
    what=(
        '供注入工具挂载 `nvtxDomainSyncUser*` 系列函数实现。'
    ),
    life='注入工具挂载 `SYNC` 模块回调时的数组下标常量。',
    m={
        'NVTX_CBID_SYNC_INVALID': '`0`：无效占位槽位。',
        'NVTX_CBID_SYNC_DomainSyncUserCreate': '`nvtxDomainSyncUserCreate` 槽位下标。',
        'NVTX_CBID_SYNC_DomainSyncUserDestroy': '`nvtxDomainSyncUserDestroy` 槽位下标。',
        'NVTX_CBID_SYNC_DomainSyncUserAcquireStart': '`nvtxDomainSyncUserAcquireStart` 槽位下标。',
        'NVTX_CBID_SYNC_DomainSyncUserAcquireFailed': '`nvtxDomainSyncUserAcquireFailed` 槽位下标。',
        'NVTX_CBID_SYNC_DomainSyncUserAcquireSuccess': '`nvtxDomainSyncUserAcquireSuccess` 槽位下标。',
        'NVTX_CBID_SYNC_DomainSyncUserReleasing': '`nvtxDomainSyncUserReleasing` 槽位下标。',
        'NVTX_CBID_SYNC_SIZE': '`SYNC` 模块槽位总数哨兵值。',
        'NVTX_CBID_SYNC_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[891] = dict(
    expect='NvtxExportTableID',
    zh='NVTX 注入导出表 ID 枚举',
    brief='外部剖析工具的 `InitializeInjectionNvtx2(getExportTable)` 函数通过传入本枚举值向应用索取导出表：`CALLBACKS`（获取函数指针槽表）或 `VERSIONINFO`（获取版本信息表）！',
    what=(
        'NVTX 注入握手采用经典的“按 ID 查导出表”模式（类似 COM QueryInterface），这样以后新增导出表时不会破坏旧工具二进制兼容。'
    ),
    life='在注入库初始化入口 `InitializeInjectionNvtx2()` 调用 `getExportTable(id)` 时传入。',
    m={
        'NVTX_ETID_INVALID': '`0`：无效导出表 ID。',
        'NVTX_ETID_CALLBACKS': '`1`：请求获取 [[NvtxExportTableCallbacks]]（回调挂钩函数表查询接口）。',
        'NVTX_ETID_RESERVED0': '`2`：历史保留导出表槽位。',
        'NVTX_ETID_VERSIONINFO': '`3`：请求获取 [[NvtxExportTableVersionInfo]]（NVTX ABI 版本协商表）。',
        'NVTX_ETID_SIZE': '导出表 ID 总数哨兵值。',
        'NVTX_ETID_FORCE_INT': '`0x7fffffff`：强制 32 位整型 ABI 对齐哨兵。',
    },
)

N[892] = dict(
    expect='NvtxExportTableCallbacks',
    zh='NVTX 回调挂载导出表结构',
    key=True,
    brief='内嵌在 [[nvtxGlobals_t.etblCallbacks]] 中，当剖析工具调用 `getExportTable(NVTX_ETID_CALLBACKS)` 时返回给工具——工具调用里面的 `GetModuleFunctionTable` 即可拿到 6 张函数槽位表并把真实现填进去！',
    what=(
        '这是外部 `nsys` 注入库把采集代码“接管”进目标进程（如 NCCL）的唯一大门。'
    ),
    life='常驻于 [[nvtxGlobals_t.etblCallbacks]]，供注入库在初始化阶段查询调用。',
    m={
        'struct_size': '本导出表结构体字节大小（`sizeof(NvtxExportTableCallbacks)`），供工具校验版本。',
        'int': '函数指针成员 `int (NVTX_API *GetModuleFunctionTable)(NvtxCallbackModule module, NvtxFunctionTable* out_table, unsigned int* out_size)`：按 [[NvtxCallbackModule]] 返回对应模块的函数指针槽位二级数组与槽位数！',
    },
)

N[893] = dict(
    expect='NvtxExportTableVersionInfo',
    zh='NVTX 注入版本信息导出表结构',
    brief='内嵌在 [[nvtxGlobals_t.etblVersionInfo]] 中，当剖析工具调用 `getExportTable(NVTX_ETID_VERSIONINFO)` 时返回，用于向工具通告应用编译链接的 NVTX ABI 版本号并接收工具自身版本回报。',
    what=(
        '允许新旧版本工具与目标应用之间安全握手，避免因结构体或函数表布局差异引发崩溃。'
    ),
    life='常驻于 [[nvtxGlobals_t.etblVersionInfo]]，供注入库初始化时查询。',
    m={
        'struct_size': '本导出表结构体字节大小（`sizeof(NvtxExportTableVersionInfo)`）。',
        'version': '目标应用程序编译头文件对应的 NVTX API 主版本号（v3 为 `3`）。',
        'reserved0': '4 字节对齐保留字段，不可使用。',
        'void': '函数指针成员 `void (NVTX_API *SetInjectionNvtxVersion)(uint32_t version)`：供注入工具反过来向应用声明工具自身的 NVTX 版本号（预留用于紧急规避有缺陷的工具版本）。',
    },
)
