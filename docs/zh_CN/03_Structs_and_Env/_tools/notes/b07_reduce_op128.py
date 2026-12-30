# -*- coding: utf-8 -*-
"""b07_reduce_op128：第 8 章（GPU 128 位访存打包、SIMD 归约算子与 Hopper Multimem 加载，107 个类型、204 个成员键）。
严格对照 NCCL 2.28.9 源码（src/device/op128.h、src/device/reduce_kernel.h）核实编写。"""

CHAPTER_INTRO = {
    'C08': (
        '在第 7 章（C07）中，三大协议搬运引擎 **[[Primitives]]**（Simple / LL / LL128）每一轮最核心的动作都是调用 `reduceCopy()`：'
        '把来自本地显存与多个邻居通道的数据高速读进 GPU 寄存器，逐元素做归约（求和、求积、最值、加权求和、均值），再一次性向量化写回目标缓冲。\n\n'
        '而真正决定这块“搬运 + 计算”能不能跑满 NVLink 与 HBM 极限带宽的底层心脏，就是本章（共 107 个类型，覆盖 `src/device/op128.h` 与 `src/device/reduce_kernel.h`）的 **128 位字节包访存引擎与编译期 SIMD 归约算子体系**！'
        '为了不迷失在大量 C++ 模板特化里，建议按 **5 个层次** 自底向上阅读：\n\n'
        '1. **第一层：统一字节包容器与 128 位 PTX 访存底座（`op128.h`，16 个类型）**\n'
        '   - GPU 访存要想吃满带宽，必须按 128 位（16 字节）指令一次吞吐，而上层算法又要支持从 1 字节 FP8/int8 到 8 字节 double 的各种数据类型。'
        'NCCL 用递归联合体 **[[BytePack]]**（0 / 1 / 2 / 4 / 8 / 16 及任意 2 的幂字节）架起一座桥梁：向下通过 `.native` 对接 `ld/st.global/shared` 与 `multimem.st` 硬件指令，向上通过 `.half[2]` 支持编译期二分拆包，中间配合 **[[BytePackOf]]**、`toPack`/`fromPack` 以及漏斗移位（`__funnelshift_r`）零开销处理任意对齐与尾端数据！\n'
        '2. **第二层：数据类型萃取、四大基础归约仿函数与参数装载（`reduce_kernel.h` 前段，14 个类型）**\n'
        '   - **[[IsFloatingPoint]]** 补齐了标准库不认识 CUDA `half` / `bfloat16` / `fp8` 浮点类型的短板；\n'
        '   - **[[FuncCopy]]**、**[[FuncSum]]**、**[[FuncProd]]**、**[[FuncMinMax]]** 构成最基础的四大归约仿函数（统一约定：暴露 `EltType`、默认构造、支持 64 位 `opArg` 构造），其中 `FuncMinMax` 巧妙利用 `xormask` 按位异或翻转把整数 Min/Max 统一化简为一次无符号小于比较；\n'
        '   - **[[RedOpArg]]** 负责把第 5 章 [[ncclDevRedOpFull]] 里传下来的标量参数（如 MinMax 掩码、PreMulSum 系数、Avg 除数）安全装进 `uint64_t` 寄存器。\n'
        '3. **第三层：编译期二分拆包管线（`Apply_*_MaybeEmpty` / `Apply_Cast` / `Apply_Reduce` / `Apply_PreOp` / `Apply_PostOp`，36 个类型）**\n'
        '   - `Apply_*_MaybeEmpty` 系列先兜住 `BytePack`（0 字节）边界，避免空包展开报错；\n'
        '   - **[[Apply_Cast]]** 负责 FP16 / BF16 / FP8 与 FP32 之间的向量化硬件转换；\n'
        '   - **[[Apply_Reduce]]** 是核心计算引擎：对宽包（如 16 字节）不断通过 `a.half[0]` / `a.half[1]` 编译期二分，直到命中最高效的 SIMD 硬件特化——例如 `half2`/`bf162`/`fp8x2` 双元素指令，或针对 4 个 `uint8_t` 的 **SWAR（寄存器内 SIMD）** 无进位串扰与 `__byte_perm` 黑魔法！\n'
        '   - **[[Apply_PreOp]]** 与 **[[Apply_PostOp]]** 用 `IsIdentity` 编译期开关实现“零开销抽象”：普通求和/求积直接编译期短路消除，绝不白白拆开寄存器！\n'
        '4. **第四层：两大复合归约仿函数——预乘求和 [[FuncPreMulSum]] 与整数均值后除 [[FuncSumPostDiv]]（28 个类型）**\n'
        '   - 浮点 `ncclAvg` 与用户自定义 `ncclRedOpCreatePreMulSum` 走 **[[FuncPreMulSum]]**：在 `Apply_PreOp` 阶段先把输入乘以缩放因子（FP16/BF16/FP8 自动打包成双元素 `scalar`/`scalar2` 跑向量乘法），归约阶段直接复用 `FuncSum`；\n'
        '   - 整数 `ncclAvg` 不能先乘 `1/N`（会截断成 0），因此走 **[[FuncSumPostDiv]]**：先全精度 `FuncSum` 累加，最后在 `Apply_PostOp` 阶段用**乘法倒数近似（`__umulhi`/`__umul64hi` + 至多加 1 修正）**把 GPU 上昂贵的整数除法变成极速乘法！\n'
        '5. **第五层：Hopper / Blackwell NVSwitch 硬件多播归约（[[Apply_LoadMultimem]] 与 [[LoadMultimem_BigPackSize]]，13 个类型）**\n'
        '   - 当启用 NVLS（[[env:NCCL_NVLS_ENABLE]]）且 GPU 为 SM90 及以上架构时，[[LoadMultimem_BigPackSize]] 在编译期告诉 [[Primitives]] 单次最多可发几字节多播归约读（16 字节 / 单元素 / 0 表示不支持）；\n'
        '   - **[[Apply_LoadMultimem]]** 发出 `multimem.ld_reduce.relaxed.sys.global.{add,min,max}` PTX 指令（含 `.v4` 16 字节超宽向量版和 4 字节对齐子字提取版），让 NVSwitch 交换机芯片直接替多张 GPU 算完归约并把结果送回寄存器！\n\n'
        '**建议阅读顺序：** [[BytePack]]（16 字节与通用模板）→ [[BytePackOf]] → [[FuncSum]] / [[FuncMinMax]] / [[RedOpArg]] → [[Apply_Reduce]]（先看主模板再看 `uint8_t` SWAR 特化）→ [[Apply_PreOp]] / [[Apply_PostOp]] → [[FuncPreMulSum]] / [[FuncSumPostDiv]] → [[LoadMultimem_BigPackSize]] / [[Apply_LoadMultimem]]。'
    ),
}

COMMON = {}

N = {}


def _is_fp_spec(tid, expect, ctype, desc):
    N[tid] = dict(
        expect=expect,
        zh=f'浮点类型判定特化（{ctype}）',
        brief=f'[[IsFloatingPoint]] 针对 `{ctype}` 的编译期全特化，继承自 `std::true_type`（`value == true`）。',
        what=(
            f'把 `{ctype}`（{desc}）显式登记为 NCCL 设备端认可的浮点类型。'
            '因为 C++ 标准库的 `std::is_floating_point` 只认识 `float`/`double`/`long double`，不认识 CUDA 扩展的半精度与 FP8 类型，'
            '所以 NCCL 在 `reduce_kernel.h` 顶部统一通过 [[IsFloatingPoint]] 特化打标，供 [[LoadMultimem_BigPackSize]] 等编译期策略分支精准识别浮点路径。'
        ),
        life='纯编译期类型萃取特化，无运行时成员开销，被 [[LoadMultimem_BigPackSize]] 等模板在编译期求值。',
        m={},
    )


def _anon_u64_val(tid, loc, owner_link, val_type, purpose):
    N[tid] = dict(
        expect=f'匿名联合体@{loc}',
        zh='64 位标量参数位重解释联合体',
        brief=f'定义在 {owner_link} 内部的临时匿名联合体，用于在 `uint64_t` 统一参数与 `{val_type}` 原始值之间做零开销按位拷贝。',
        what=(
            f'{purpose}\n\n'
            '在 CUDA 设备代码中，NCCL 把各种不同类型的归约附加参数（整数掩码、缩放系数、FP16/BF16/FP8 位模式）统一装进一个 64 位无符号整数 `opArg` 跨核函数传递。'
            '借助这个局部匿名联合体把 `u64` 与 `val` 叠放在同一段寄存器位上，编译器可以直接生成零指令的寄存器重解释，避免严格别名（strict aliasing）风险与不必要的内存访存。'
        ),
        life=f'作为函数内局部变量存在于 {owner_link} 执行期间，编译后通常完全优化进单个或一对寄存器。',
        m={
            'u64': '64 位无符号整数视图（`uint64_t`），对应跨函数统一传递的归约参数编码 `opArg`（读取前常先清零保证高位干净）。',
            'val': f'目标标量类型视图（`{val_type}`），与 `u64` 共享低位比特，用于按位写入或取出真正的标量数值。',
        },
    )


def _preop_premul(tid, expect, ctype, pack_cnt, vec_desc, detail):
    N[tid] = dict(
        expect=expect,
        zh=f'预乘求和前处理特化（{ctype} × {pack_cnt}）',
        brief=f'[[Apply_PreOp]] 针对 [[FuncPreMulSum]]（`{ctype}`、每包 {pack_cnt} 个元素）的全特化，在归约前对每个元素乘以缩放标量。',
        what=(
            f'把 {vec_desc} 从字节包中解包，执行硬件预乘缩放后再打包返回。{detail}\n\n'
            '因为这里把 `IsIdentity` 设为 `false`，外层递归模板 [[Apply_PreOp]] 就会在编译期自动展开二分拆包，直到恰好切分到本特化的元素宽度并命中高效乘法指令。'
        ),
        life='在 [[Primitives]] 的 `reduceCopy` 读入源数据后、进入 `applyReduce` 之前，由 `applyPreOp()` 在寄存器中内联调用。',
        m={
            'IsIdentity': '静态编译期常量（`static constexpr bool`，值为 `false`），明确告知外层 [[Apply_PreOp]] 该算子不是恒等变换，不能短路跳过，必须真正执行预乘。',
            'sizeof': f'（对应源码静态成员函数 `preOp`，因返回类型含 `BytePack` 与 `sizeof` 表达式而被索引为此键）接收 [[FuncPreMulSum]] 实例与输入字节包，完成 {vec_desc} 的标量预乘并返回结果字节包。',
        },
    )


# ==============================================================================
# 第一部分：128 位访存与统一字节包容器 BytePack（src/device/op128.h，16 个类型）
# ==============================================================================

N[292] = dict(
    expect='匿名联合体@op128.h:40',
    zh='非对齐共享内存 128 位读取拼装联合体',
    brief='`loadShmemMisaligned128()` 内部的局部匿名联合体，把 4 次 32 位或 2 次 64 位共享内存读取无缝拼成 128 位结果（`v0`, `v1`）。',
    what=(
        'GPU 共享内存指令 `ld.shared.v2.u64` 要求地址必须 16 字节对齐，否则会直接触发非法地址异常。'
        '当上层传入的共享内存指针 `ptr` 只满足元素级对齐（例如 1/2/4/8 字节对齐）时，`loadShmemMisaligned128()` 会借助这个匿名联合体分步安全拼装 128 位数据：\n\n'
        '- 若元素宽度小于 4 字节：向下 4 字节对齐读取相邻的 `lo`/`hi` 两个 32 位词，用 `__funnelshift_r` 漏斗移位拼接出每个 `tmp4[e]`；\n'
        '- 若元素宽度等于 4 字节：循环 4 次 `ld.shared.b32` 填入 `tmp4[0..3]`；\n'
        '- 若元素宽度等于 8 字节：循环 2 次 `ld.shared.b64` 填入 `tmp8[0..1]`；\n'
        '最后统一从 `tmp8[0]`、`tmp8[1]` 取出完整的 128 位载荷交给调用方。'
    ),
    life='仅在 `loadShmemMisaligned128()` 执行期间作为局部寄存器变量存在，编译后直接映射为 4 个 32 位 GPU 寄存器。',
    m={
        'tmp4': '4 个 32 位无符号整数视图（`uint32_t[4]`），共 16 字节，用于按 4 字节粒度填入共享内存读取或漏斗移位后的结果。',
        'tmp8': '2 个 64 位无符号整数视图（`uint64_t[2]`），与 `tmp4` 共享同一段 16 字节寄存器，最终直接赋值给输出引用 `v0` 与 `v1`。',
    },
)

N[293] = dict(
    expect='BytePack<0>',
    zh='0 字节空数据包特化',
    brief='[[BytePack]] 的 0 字节空联合体特化，用于编译期表示“没有数据需要搬运或归约”的空载荷边界。',
    what=(
        '在高度模板化的 GPU 归约与搬运流水线里，当某个分支在编译期退化为 0 字节（例如无额外数据、边界展开清零或空通道占位）时，'
        'NCCL 用 `BytePack`（0 字节）作为统一的“空包”类型，配合 `ld_global` / `st_global` / `multimem_st_global` 的 0 字节空实现以及 [[Apply_Reduce_MaybeEmpty]] 等守卫模板，'
        '让整条管线不需要写满 `if` 判断就能在编译期把无效操作彻底优化掉。\n\n'
        '注意：C++ 标准规定空类的 `sizeof` 至少为 1，因此专门搭配了 [[BytePackOf]] 的 0 字节特化把逻辑大小显式纠正回 `0`。'
    ),
    life='编译期零开销占位类型，运行时不占用有效访存或指令。',
    m={},
)

N[294] = dict(
    expect='BytePack<1>',
    zh='1 字节数据包特化',
    brief='[[BytePack]] 的 1 字节特化，承接单字节元素（`int8_t` / `uint8_t` / FP8）的寄存器打包与标量访存。',
    what=(
        '最小非空 [[BytePack]] 单元，内部只含 1 字节数据。'
        '在 `op128.h` 中对接 `ld/st.{global,shared}.b8` 单字节 PTX 指令（通过 `.native` 读写），在 `reduce_kernel.h` 中作为 1 字节数据类型（如 `int8`/`uint8`/`fp8`）递归拆包到单元素后的最底层容器。'
    ),
    life='作为值类型在 GPU 寄存器间传递，广泛用于 `toPack`/`fromPack`、`ld_global`/`st_global` 及 `Apply_Reduce` 标量基准层。',
    m={
        'u8': '长度为 1 的 8 位无符号字节数组视图（`uint8_t[1]`），便于按数组方式统一索引。',
        'native': '1 字节原生标量视图（`uint8_t`），供 `op128.h` 的 PTX 访存宏与 `FuncMinMax` 异或比较直接读写底层整数位。',
    },
)

N[295] = dict(
    expect='BytePack<2>',
    zh='2 字节数据包特化',
    brief='[[BytePack]] 的 2 字节特化，承接 16 位标量（`half` / `bfloat16` / `int16`）或 2 个 1 字节元素的打包与二分拆解。',
    what=(
        '2 字节宽度的 [[BytePack]] 特化，既是 `half` / `__nv_bfloat16` 单元素的字节容器，也是 2 个 `uint8_t` / FP8 元素的向量包。'
        '向下通过 `.native`（`uint16_t`）对接 16 位 PTX 指令（`b16` / `"h"` 寄存器约束），向上通过 `.half[2]` 与 `.b1[2]` 可在编译期无损拆成两个 1 字节子包。'
    ),
    life='作为值类型在 GPU 寄存器内流转，是 FP16/BF16 标量与 2 路 FP8 算子的标准输入输出包。',
    m={
        'half': '二分视图（2 个 1 字节 [[BytePack]]），供 [[Apply_Reduce]] / [[Apply_Cast]] / [[Apply_PreOp]] 编译期二分递归时取左右两半。',
        'b1': '按 1 字节切片的视图（2 个 1 字节 [[BytePack]]），显式表达包内包含 2 个单字节子包。',
        'u8': '原始字节数组视图（`uint8_t[2]`），方便按字节访问底层比特。',
        'u16': '长度为 1 的 16 位整数数组视图（`uint16_t[1]`）。',
        'native': '2 字节原生寄存器视图（`uint16_t`），直接绑定 PTX `b16` 16 位读写指令与异或位操作。',
    },
)

N[296] = dict(
    expect='BytePack<4>',
    zh='4 字节数据包特化',
    brief='[[BytePack]] 的 4 字节（32 位）特化，对应 GPU 单个标准 32 位寄存器，是 `float`/`int32`/`half2`/`bf162`/`uint8x4` 的黄金计算宽度。',
    what=(
        'GPU 的通用标量寄存器恰好是 32 位（4 字节），因此 `BytePack`（4 字节）是整个归约引擎里最核心的 **SIMD 计算黄金单元**：\n'
        '- 装 1 个 `float` / `int32_t` / `uint32_t`；\n'
        '- 装 2 个 `half`（`half2`）或 2 个 `bfloat16`（`__nv_bfloat162`），直通 `__hadd2` / `__hmul2` / `__hmin2` 硬件双路 SIMD；\n'
        '- 装 4 个 `uint8_t` 或 FP8，直通 `uint8_t` 4 路 SWAR 寄存器内并行归约或 Hopper/Blackwell `multimem.ld_reduce` 32 位指令！\n\n'
        '同时提供 `.half[2]` 供递归拆分为两个 2 字节包，以及 `.native`（`uint32_t`）直连 PTX `b32` 访存和 `__byte_perm` / `__funnelshift_r` 指令。'
    ),
    life='直接驻留在单个 32 位 GPU 寄存器中，高频穿梭于 `op128.h` 访存原语与 `reduce_kernel.h` SIMD 归约算子之间。',
    m={
        'half': '二分视图（2 个 2 字节 [[BytePack]]），供递归模板将 4 字节包拆成高低两个 2 字节子包。',
        'b1': '4 个 1 字节 [[BytePack]] 视图。',
        'b2': '2 个 2 字节 [[BytePack]] 视图。',
        'u8': '4 个 `uint8_t` 字节视图。',
        'u16': '2 个 `uint16_t` 视图。',
        'u32': '长度为 1 的 `uint32_t` 数组视图。',
        'native': '4 字节原生 32 位无符号整数视图（`uint32_t`），直接参与 `ld/st.b32`、SWAR 位运算（如 `Apply_Reduce` 的 4 路 `uint8_t` 归约）和 `multimem` 32 位指令。',
    },
)

N[297] = dict(
    expect='BytePack<8>',
    zh='8 字节数据包特化',
    brief='[[BytePack]] 的 8 字节（64 位）特化，承接 `double`/`int64`/`uint64` 或多个小元素，直接对接 64 位 PTX `b64` 访存指令。',
    what=(
        '8 字节（64 位）宽度的 [[BytePack]] 特化，对应一对 32 位 GPU 寄存器（PTX `"l"` 64 位寄存器约束）。'
        '它既用来承载单个 64 位元素（`double` / `int64_t` / `uint64_t`），也是 16 字节包做一次 `.half[2]` 二分后得到的左右两半，'
        '同时对接 `ld/st.{global,shared}.b64` 与 `multimem.{st,ld_reduce}.b64/f64/u64/s64`。'
    ),
    life='作为值类型驻留在 64 位寄存器对中，贯穿 8 字节访存与 16 字节递归拆包中间层。',
    m={
        'half': '二分视图（2 个 4 字节 [[BytePack]]），用于把 8 字节包拆成两个 32 位寄存器宽度交给 SIMD 特化处理。',
        'b1': '8 个 1 字节 [[BytePack]] 视图。',
        'b2': '4 个 2 字节 [[BytePack]] 视图。',
        'b4': '2 个 4 字节 [[BytePack]] 视图。',
        'u8': '8 个 `uint8_t` 字节视图。',
        'u16': '4 个 `uint16_t` 视图。',
        'u32': '2 个 `uint32_t` 视图。',
        'u64': '长度为 1 的 `uint64_t` 数组视图。',
        'native': '8 字节原生 64 位无符号整数视图（`uint64_t`），直连 PTX `b64` 访存指令与 64 位 `FuncMinMax` 异或比较。',
    },
)

N[298] = dict(
    expect='BytePack<16>',
    zh='16 字节（128 位）向量数据包特化',
    key=True,
    brief='带 `alignas(16)` 的 16 字节 [[BytePack]] 特化，是 NCCL 吃满 GPU HBM / NVLink / NVSwitch 128 位极限访存带宽的主力载体。',
    what=(
        'GPU 显存与共享内存单线程单指令的最大向量吞吐宽度就是 **128 位（16 字节）**（PTX `ld/st.v2.b64` 或 `multimem.st.v4.f32` / `multimem.ld_reduce.v4`）。'
        '因此 `BytePack`（16 字节）专门加上了 `alignas(16)` 强制 16 字节对齐，是 C07 [[Primitives]] 的 `reduceCopy` 主循环里每条线程每次搬运的标准数据包！\n\n'
        '一包 16 字节可以一次性装下：2 个 `double`、4 个 `float`、8 个 `half`/`bfloat16`，或 16 个 `int8`/FP8！'
        '搬进寄存器后，[[Apply_Reduce]] 再通过 `.half[2]` 逐级二分拆解，自动落到 `half2`/`bf162`/`uint8x4` 等硬件 SIMD 算子并发计算，算完再整包 128 位写回，实现**访存带宽与算力双打满**。'
    ),
    life='作为每条 worker 线程在 `reduceCopy()` 主循环里的核心寄存器数据包（占 4 个 32 位寄存器），在加载 → 预乘 → 归约 → 后除 → 写回全链路流转。',
    analogy='就像物流集装箱的标准 40 尺大柜：在高速路（HBM/NVLink）上整柜 16 字节装卸最快，到了工厂（ALU 计算单元）再通过 `.half` / `.b4` 瞬间拆箱分给工人并行加工。',
    m={
        'half': '二分视图（2 个 8 字节 [[BytePack]]），供编译期递归拆包的第一层分割。',
        'b1': '16 个 1 字节 [[BytePack]] 视图。',
        'b2': '8 个 2 字节 [[BytePack]] 视图。',
        'b4': '4 个 4 字节 [[BytePack]] 视图（常用于 4 路 32 位向量操作，如 `copyGlobalShared_WarpUnrolled` 拼装或 `.v4` 多播指令）。',
        'b8': '2 个 8 字节 [[BytePack]] 视图。',
        'u8': '16 个 `uint8_t` 字节视图。',
        'u16': '8 个 `uint16_t` 视图。',
        'u32': '4 个 `uint32_t` 视图，`multimem_st_global`（16 字节）直接把这 4 个 32 位词传给 `multimem.st.global.v4.f32`。',
        'u64': '2 个 `uint64_t` 视图，`ld_global`/`st_global`/`ld_shared`/`st_shared`（16 字节）直接绑定它们执行 `v2.b64` 128 位 PTX 访存！',
        'ul2': '长度为 1 的 CUDA `ulong2` 数组视图（16 字节对齐的 2×64 位向量类型）。',
        'native': '16 字节原生向量视图（`ulong2`），使 16 字节包也具备与其他特化一致的 `.native` 字段名。',
    },
)

N[299] = dict(
    expect='BytePack',
    zh='任意 2 的幂字节包主模板',
    key=True,
    brief='NCCL 设备端统一字节包联合体主模板（适用于大于 16 字节的 2 的幂尺寸，如 32/64 字节展开包），提供多粒度切片与 `.half[2]` 递归二分视图。',
    what=(
        '`BytePack` 主模板用于承载超过 16 字节的更大逻辑数据包（例如循环展开批量打包、或把低精度小包转换放大成高精度大包时：如 4 个 `fp8` 占 4 字节，经 [[Apply_Cast]] 转成 4 个 `float` 后占 16 字节；16 个 `half` 转 `float` 后占 64 字节）。\n\n'
        '因为它超过了单条 GPU 硬件访存指令的 16 字节上限，所以主模板**不再定义 `.native` 字段**，而是提供 `.b16[Size/16]` 方便按 16 字节块分段访存，同时继续保留 `.half[2]` 让 [[Apply_Cast]] / [[Apply_Reduce]] / [[Apply_PreOp]] / [[Apply_PostOp]] 无缝递归二分到底！'
    ),
    life='作为纯寄存器聚合容器存在于展开循环或宽转换管线中，编译期会被彻底拆散为若干 32 位/64 位寄存器。',
    m={
        'half': '二分视图（2 个 `Size/2` 字节的 [[BytePack]]），是所有递归模板将大包一分为二的统一入口。',
        'b1': '按 1 字节切分的 [[BytePack]] 数组视图（长度 `Size`）。',
        'b2': '按 2 字节切分的 [[BytePack]] 数组视图（长度 `Size/2`）。',
        'b4': '按 4 字节切分的 [[BytePack]] 数组视图（长度 `Size/4`）。',
        'b8': '按 8 字节切分的 [[BytePack]] 数组视图（长度 `Size/8`）。',
        'b16': '按 16 字节切分的 [[BytePack]] 数组视图（长度 `Size/16`），用于大包拆成多条 128 位硬件访存指令。',
        'u8': '原始字节数组视图（`uint8_t[Size]`）。',
        'u16': '16 位无符号整数数组视图（`uint16_t[Size/2]`）。',
        'u32': '32 位无符号整数数组视图（`uint32_t[Size/4]`）。',
        'u64': '64 位无符号整数数组视图（`uint64_t[Size/8]`）。',
    },
)

N[300] = dict(
    expect='BytePackOf',
    zh='类型到字节包映射萃取器',
    brief='编译期类型萃取模板：给定任意标量或向量类型 `T`，自动计算出对应的字节数 `Size` 与 [[BytePack]] 类型别名 `Pack`。',
    what=(
        '上层调用 `applyReduce(fn, a, b)`、`toPack(val)`、`fromPack(pack)` 时，传入的 `Pack` 既可能是现成的 [[BytePack]]，也可能是原生 `uint64_t`、`float`、`half2` 等类型。'
        '`BytePackOf` 负责在编译期把任意类型 `T` 统一映射到它的字节大小 `Size = sizeof(T)` 与等宽 [[BytePack]] 类型，'
        '进而让 `applyReduce` 自动算出一个包里装了几个元素（`BytePackOf::Size / sizeof(EltType)`）！'
    ),
    life='纯编译期类型萃取，无运行时对象，广泛被 `toPack` / `fromPack` / `applyCast` / `applyReduce` / `applyPreOp` / `applyPostOp` 使用。',
    m={
        'Size': '静态编译期常量（`static constexpr int`），等于 `sizeof(T)`，表示类型 `T` 占用的字节数。',
        'Pack': '类型别名（`using Pack`），指向与 `T` 等宽的 [[BytePack]] 联合体类型。',
    },
)

N[301] = dict(
    expect='BytePackOf<BytePack<0>>',
    zh='空字节包萃取器特化',
    brief='[[BytePackOf]] 针对 0 字节 [[BytePack]] 的全特化，修正 C++ 空结构体 `sizeof == 1` 的语言陷阱，显式返回 `Size = 0`。',
    what=(
        '在 C++ 中，即使是完全空白的 `union BytePack[0] {};`，标准也要求 `sizeof(BytePack[0]) == 1`（为了保证数组里不同元素地址不同）。'
        '如果不加这个特化，`applyReduce` 计算 `BytePackOf::Size / sizeof(T)` 时就会把空包误算成 1 字节甚至触发错误递归！'
        '本特化把 `Size` 显式钉死为 `0`，确保空包精准落入 `Apply_*_MaybeEmpty` 的 0 字节空操作分支。'
    ),
    life='纯编译期边界修正特化，与 0 字节 [[BytePack]] 配套使用。',
    m={
        'Size': '静态编译期常量（`static constexpr int`），固定为 `0`，覆盖默认的 `sizeof(T) == 1`。',
        'Pack': '类型别名（`using Pack`），直接指向 0 字节的 [[BytePack]]。',
    },
)

N[302] = dict(
    expect='匿名联合体@op128.h:171',
    zh='toPack 按位打包联合体',
    brief='`toPack(T value)` 内部的局部匿名联合体，把任意 POD 标量或向量值零开销按位重解释为等宽 [[BytePack]]。',
    what=(
        '当需要把一个强类型数值（如 `float`、`half2`、`float4`）送进统一字节包管线时，`toPack()` 写入 `v = value` 并立即返回同址的 `p`（[[BytePack]]）。'
        '这是 GPU 寄存器内纯位重解释（bit-cast），不产生任何类型转换指令或显存拷贝。'
    ),
    life='作为内联函数 `toPack()` 的局部临时联合体，编译后彻底消失于寄存器分配中。',
    m={
        'p': '目标字节包视图（`typename BytePackOf[T]::Pack`，即等宽 [[BytePack]]），作为 `toPack()` 的返回值输出。',
        'v': '原始强类型数值视图（`T`），接收输入参数 `value` 的原始二进制位。',
    },
)

N[303] = dict(
    expect='匿名联合体@op128.h:181',
    zh='fromPack 按位解包联合体',
    brief='`fromPack(Pack pack)` 内部的局部匿名联合体，与 `toPack` 互为逆操作，把 [[BytePack]] 零开销还原为强类型 `T`。',
    what=(
        '在最底层算子真正要调用 `+`、`*`、`__hadd2`、`__hmul2` 等强类型硬件指令前，`fromPack()` 把收到的 [[BytePack]] 赋给 `p`，再以类型 `T` 从 `v` 读出交给算术单元。'
        '编译后同样是零指令的寄存器别名重解释。'
    ),
    life='作为内联函数 `fromPack()` 的局部临时联合体，高频出现在所有 `Apply_Reduce` / `Apply_Cast` / `Apply_PreOp` / `Apply_PostOp` 基准特化中。',
    m={
        'p': '输入字节包视图（`typename BytePackOf[T]::Pack`，即等宽 [[BytePack]]），承接待解包的原始字节流。',
        'v': '还原出的强类型数值视图（`T`），作为 `fromPack()` 的返回值交给算术或硬件内建函数。',
    },
)

N[304] = dict(
    expect='匿名联合体@op128.h:419',
    zh='loadPack 非对齐漏斗移位拼包联合体',
    brief='`loadPack()` 在小元素多份打包且地址可能未 4 字节对齐时使用的局部联合体，借 32 位词读取 + `__funnelshift_r` 拼出完整 `Pack`。',
    what=(
        '当 `loadPack(ptr, ix, end)` 需要从数组中安全加载一个宽 `Pack`（同时自动忽略超出数组末尾 `end` 的元素防越界），且元素非常小（按 4 字节字读取比逐元素读次数更少）时，走这条优化分支：\n'
        '1. 先将 `ptr` 向下 4 字节对齐得到 `down`，把覆盖有效区间的 32 位字读进 `part[]`，若有错位（`misalign != 0`）再多读一个尾字 `extra`；\n'
        '2. 用硬件指令 `__funnelshift_r` 按 `8 * misalign` 比特右移拼接相邻 32 位字，消除非对齐偏移；\n'
        '3. 直接通过同址的 `ans` 返回拼装好的完整 `Pack`！'
    ),
    life='仅在 `loadPack()` 满足 `(Size+3)/4 + 1` 小于 `Size/sizeof(T)` 分支内存在，优化后留在寄存器中。',
    m={
        'ans': '最终输出的目标数据包视图（模板类型 `Pack`，通常为 [[BytePack]]），与 `part[]` 共享寄存器。',
        'part': '按 4 字节切分的 32 位词数组（`uint32_t[Size/4]`），用于先承接对齐读取的 32 位词，再就地做漏斗移位修正。',
    },
)

N[305] = dict(
    expect='匿名联合体@op128.h:436',
    zh='loadPack 逐元素拼包联合体',
    brief='`loadPack()` 的通用逐元素安全加载联合体：在数组边界 `n = end - ix` 内按元素宽度逐个读入并组装为 `Pack`。',
    what=(
        '当 `ptr` 不满足整包对齐要求、也不适合 32 位漏斗移位合并时，`loadPack()` 退回到这条最稳妥的路径：'
        '循环 `Size / sizeof(T)` 次，只在下标有效（`i == 0` 或 `i` 小于剩余元素数 `n`）时从 `ptr` 按元素字节包读入 `part[i]`，避免越界访问引发 CUDA 非法访存，最后通过 `ans` 返回整个 `Pack`。'
    ),
    life='作为 `loadPack()` 通用分支的局部寄存器联合体使用。',
    m={
        'ans': '组装完成并返回的目标数据包视图（模板类型 `Pack`）。',
        'part': '按单元素宽度切分的字节包数组（`BytePack` 数组，长度为 `Size/sizeof(T)`），逐个接住安全读取出的元素。',
    },
)

N[306] = dict(
    expect='匿名联合体@op128.h:449',
    zh='storePack 逐元素安全写回联合体',
    brief='`storePack()` 内部的局部匿名联合体，把待写入的 `Pack` 拆解为逐元素字节包数组，仅把未越界的前 `n` 个元素写回目标数组。',
    what=(
        '与 `loadPack()` 对应，当数据块末尾不足一个完整 `Pack` 宽度时，绝不能直接整包覆盖写越界显存！'
        '`storePack()` 先把 `val` 放进 `tmp`，再通过同址的 `part[]` 逐元素判断 `i` 是否落在有效范围 `end - ix` 内，只把合法元素写到 `ptr`。'
    ),
    life='作为内联函数 `storePack()` 的局部寄存器联合体使用。',
    m={
        'tmp': '整包输入视图（模板类型 `Pack`），接收调用方传入的待写回数据包 `val`。',
        'part': '按元素宽度切分的字节包数组（长度 `Size/sizeof(T)`），供循环按索引安全写回显存。',
    },
)

N[307] = dict(
    expect='匿名联合体@op128.h:492',
    zh='共享内存到全局显存 16 字节拼装联合体',
    brief='`copyGlobalShared_WarpUnrolled()` 主循环内的局部匿名联合体，把 4 次 4 字节共享内存读取（含非对齐漏斗移位）合成为 1 个 16 字节 [[BytePack]] 写出。',
    what=(
        '在 Warp 级展开的“共享内存 → 全局显存（或 NVLS Multimem）”高速拷贝函数 `copyGlobalShared_WarpUnrolled()` 中：\n'
        '1. 先由头尾少量 lane 处理目标全局地址前后端不足 16 字节对齐的零头（`nFrontBytes` / `nBackBytes`）；\n'
        '2. 中间大块区域保证目标全局地址 `dstAddr` 严格 16 字节对齐，但源共享内存地址 `srcAddr` 仍可能存在 `srcMisalign`（1/2/3 字节）错位；\n'
        '3. 每条 lane 先用 4 次 32 位 `ld_shared` 填满 `b4[0..3]`，若有错位则多读一个 `b4_4` 并用 `__funnelshift_r` 整体移正；\n'
        '4. 最后直接把同址拼好的 16 字节 `b16` 经 `st_global`（16 字节）或 `multimem_st_global`（16 字节）一条 128 位指令高速刷出！'
    ),
    life='在 `copyGlobalShared_WarpUnrolled()` 展开循环的每轮迭代中作为 4 个 32 位寄存器存在。',
    m={
        'b4': '4 个 4 字节 [[BytePack]] 数组，用于先接住 4 次 32 位共享内存读取并原地执行漏斗移位对齐。',
        'b16': '1 个 16 字节 [[BytePack]] 视图，与 `b4[0..3]` 完全重叠，供循环末尾直接发起 128 位全局显存写入或 NVLS 多播写入。',
    },
)


# ==============================================================================
# 第二部分：编译期浮点判定、四大基础归约仿函数与参数装载（reduce_kernel.h:15-80，14 个类型）
# ==============================================================================

N[326] = dict(
    expect='IsFloatingPoint',
    zh='设备端浮点类型编译期判定主模板',
    brief='判断类型 `T` 是否为 NCCL 支持的浮点类型（含标准浮点及 CUDA FP16/BF16/FP8），默认继承 `std::false_type`（非浮点）。',
    what=(
        'C++ 标准库的 `std::is_floating_point` 只覆盖 `float`、`double`、`long double`，面对 AI 训练里最重要的半精度 `half`、`__nv_bfloat16` 以及 Hopper/Blackwell 新增的 `__nv_fp8_e4m3`、`__nv_fp8_e5m2` 会返回 `false`。\n\n'
        '因此 NCCL 自己定义了 `IsFloatingPoint` 萃取器：主模板默认为 `std::false_type`（所有整数类型自然落入此处），再对全部 6 种 GPU 浮点类型做 `std::true_type` 全特化，供 [[LoadMultimem_BigPackSize]] 等编译期决策逻辑精准区分浮点与整数硬件指令。'
    ),
    life='纯编译期类型萃取主模板，无运行时开销。',
    m={},
)

_is_fp_spec(327, 'IsFloatingPoint<half>', 'half', 'IEEE 754 16 位半精度浮点 FP16')
_is_fp_spec(328, 'IsFloatingPoint<__nv_bfloat16>', '__nv_bfloat16', 'Brain Float 16 位浮点 BF16')
_is_fp_spec(329, 'IsFloatingPoint<__nv_fp8_e4m3>', '__nv_fp8_e4m3', '8 位浮点 FP8 E4M3，4 位指数 3 位尾数')
_is_fp_spec(330, 'IsFloatingPoint<__nv_fp8_e5m2>', '__nv_fp8_e5m2', '8 位浮点 FP8 E5M2，5 位指数 2 位尾数')
_is_fp_spec(331, 'IsFloatingPoint<float>', 'float', '32 位单精度浮点 FP32')
_is_fp_spec(332, 'IsFloatingPoint<double>', 'double', '64 位双精度浮点 FP64')

N[333] = dict(
    expect='FuncCopy',
    zh='纯拷贝空归约仿函数',
    brief='不做算术运算、直接透传第一操作数的“拷贝型”归约仿函数，用于 Broadcast / AllGather / SendRecv 等纯搬运集合复用统一 `reduceCopy` 管线。',
    what=(
        'NCCL 的核心设计哲学之一是**搬运与归约共用一套模板代码**：无论是 AllReduce（真归约）还是 Broadcast / AllGather（纯拷贝），底层都走 [[Primitives]] 的 `reduceCopy` 引擎！'
        '当只需拷贝而无需计算时，模板参数 `RedFn` 就传入 `FuncCopy`：它完全遵守归约仿函数三件套契约（`EltType`、默认构造、`opArg` 构造），而在 [[Apply_Reduce]] 中直接 `return a`，让编译器生成纯粹的 128 位高速内存搬运指令。'
    ),
    life='作为空对象（零寄存器开销）在编译期传入 `Primitives` 与 `reduceCopy()` 模板。',
    m={
        'EltType': '公开元素类型别名（`using EltType = T`），供 `applyReduce`、`LoadMultimem_BigPackSize` 等外层模板反查单个元素的类型与大小。',
        'FuncCopy': '设备端内联构造函数（`FuncCopy(uint64_t opArg = 0)`），同时满足无参默认构造与统一接收 `opArg` 构造的契约，函数体为空。',
    },
)

N[334] = dict(
    expect='FuncSum',
    zh='求和归约仿函数',
    key=True,
    brief='对应 `ncclSum` 的核心求和归约仿函数，支撑深度学习最常用的梯度 AllReduce / ReduceScatter / Reduce，同时也是 `FuncPreMulSum` 与 `FuncSumPostDiv` 的底层归约引擎。',
    what=(
        '`FuncSum` 本身是一个无状态的轻量标签结构体（不携带任何运行时字段，零寄存器开销），真正干活的是围绕它特化的两套底层引擎：\n'
        '- **GPU 寄存器内算术**：在 [[Apply_Reduce]] 中，普通类型走 `+`，4 字节 `uint8_t` 走 SWAR 并行无进位加法，FP16/BF16/FP8 走 `__hadd2` 硬件双路 SIMD；\n'
        '- **NVSwitch 硬件多播**：在 [[Apply_LoadMultimem]] 中直接编译成 `multimem.ld_reduce.relaxed.sys.global.add` 指令，把跨卡求和卸载给交换机！\n\n'
        '此外，[[FuncPreMulSum]] 和 [[FuncSumPostDiv]] 在中间归约阶段都会直接转发给 `FuncSum` 执行。'
    ),
    life='作为无状态仿函数类型参数贯穿 C07 `RunWorkColl` → `Primitives` → C08 `applyReduce` / `applyLoadMultimem` 全链路。',
    m={
        'EltType': '公开元素类型别名（`using EltType = T`），供上层计算每个 [[BytePack]] 包含的元素个数。',
        'FuncSum': '设备端内联构造函数（`FuncSum(uint64_t opArg = 0)`），忽略 `opArg`（求和无需附加标量参数）。',
    },
)

N[335] = dict(
    expect='FuncProd',
    zh='求积归约仿函数',
    brief='对应 `ncclProd` 的逐元素乘法归约仿函数，支持整数、浮点及半精度/FP8 向量化累乘。',
    what=(
        '与 [[FuncSum]] 一样是无状态标签仿函数，对应公共 API [[ncclRedOp_t]] 中的 `ncclProd`。'
        '在 [[Apply_Reduce]] 中，通用标量走 `*`，4 字节 `uint8_t` 走 `mad.lo`/`mul.hi`/`mad.hi` + `__byte_perm` 的 4 路寄存器内乘法黑魔法，FP16/BF16/FP8 走 `__hmul2` 双路硬件 SIMD 乘法。\n\n'
        '注意：NVSwitch 硬件 `multimem.ld_reduce` 不支持求积，因此 [[LoadMultimem_BigPackSize]] 对 `FuncProd` 返回 `0`。'
    ),
    life='作为无状态模板参数在 `ncclProd` 集合通信核函数中编译期实例化。',
    m={
        'EltType': '公开元素类型别名（`using EltType = T`）。',
        'FuncProd': '设备端内联构造函数（`FuncProd(uint64_t opArg = 0)`），忽略 `opArg`。',
    },
)

N[336] = dict(
    expect='FuncMinMax',
    zh='最值（Min/Max）统一归约仿函数',
    key=True,
    brief='同时承接 `ncclMin` 与 `ncclMax` 的统一归约仿函数：整数用 `xormask` 异或编码统一转成一次无符号比较，浮点用 `isMinNotMax` 走硬件 `fmin`/`__hmin`。',
    what=(
        '为什么 NCCL 不分别写 `FuncMin` 和 `FuncMax`，而是合并成一个 `FuncMinMax`？因为这样能**把编译生成的 CUDA 核函数模板数量直接砍半**，极大缩短编译时间与二进制体积！\n\n'
        '更绝的是它对**整数 Min/Max 的位运算统一技巧**：\n'
        '- 对有符号整数，把最高位（符号位）异或翻转（`xormask = 1 左移 (bits-1)`），负数就排到正数前面，有符号比较瞬间变成无符号比较；\n'
        '- 要把 Min 变成 Max，只需再把所有比特按位取反（`xormask ^= ~0`），大小顺序彻底颠倒！\n'
        '于是无论有符号还是无符号、求最小还是求最大，Host 在 [[ncclDevRedOpFull]] 里算好一个 `xormask` 塞进 `opArg` 传下来，GPU 里只需一句 `(a ^ xormask) 小于 (b ^ xormask) ? a : b` 就能一招通吃！\n'
        '对于浮点类型（存在 NaN、-0.0 等语义），则直接看 `isMinNotMax` 走硬件 `fminf`/`fmaxf`、`__hmin2`/`__hmax2` 或 `multimem.ld_reduce.{min,max}`。'
    ),
    life='由 `Primitives` 在初始化阶段通过 [[RedOpArg]] 从 [[ncclDevRedOpFull]] 装载 `opArg` 构造，并作为轻量值对象传入每轮 `applyReduce` 与 `applyLoadMultimem`。',
    analogy='就像一场比赛既可以按分数从低到高排（Min），也可以给所有人的分数加个“镜像翻转滤镜”（`xormask`）再用同一台比较器直接挑出最高分（Max），省去买两套设备的成本。',
    m={
        'EltType': '公开元素类型别名（`using EltType = T`）。',
        'xormask': '与元素等宽的异或掩码字节包（[[BytePack]]，仅用于整数路径）。其低位比特由 `opArg` 初始化：按位异或可将有符号数映射为无符号有序数，并可整体取反把 Min 翻转为 Max。',
        'isMinNotMax': '布尔标志（`bool`，仅用于浮点与 `multimem` 路径）：`true` 表示执行 `ncclMin`，`false` 表示执行 `ncclMax`；由 `(opArg & 1) == 0` 解码得出。',
        'FuncMinMax': '设备端内联构造函数（`FuncMinMax(uint64_t opArg = 0)`），把 `opArg` 拆解写入 `xormask.native` 和 `isMinNotMax`。',
    },
)

N[337] = dict(
    expect='RedOpArg',
    zh='归约附加参数装载萃取器主模板',
    brief='定义如何判断一个归约仿函数是否需要运行时附加参数（`ArgUsed`），以及如何从设备内存指针装载 64 位 `opArg`；默认无参数。',
    what=(
        'NCCL 的归约仿函数分为两类：\n'
        '1. **无参数型**（[[FuncCopy]]、[[FuncSum]]、[[FuncProd]]）：走本主模板，`ArgUsed = false`，`loadArg()` 直接返回 `0`，编译器连读取 [[ncclDevRedOpFull.scalarArg]] 的显存指令都直接省掉；\n'
        '2. **带参数型**（[[FuncMinMax]]、[[FuncPreMulSum]]、[[FuncSumPostDiv]]）：各自特化 `RedOpArg`，把 `ArgUsed` 置为 `true` 并按自身格式从 `scalarArg` 指针或立即数读取 64 位 `opArg`。\n\n'
        '这种编译期萃取设计保证无参数归约享受零额外访存开销。'
    ),
    life='被 C07 [[Primitives]] 与 Kernel 初始化代码在构造 `RedFn` 前静态查询和调用。',
    m={
        'ArgUsed': '静态编译期布尔常量（`static constexpr bool`，主模板默认 `false`），指示当前归约仿函数是否需要使用 [[ncclDevRedOpFull]] 中的附加标量参数。',
        'loadArg': '静态设备函数（`uint64_t loadArg(void *ptr)`），默认直接返回 `0`，不解引用 `ptr`。',
    },
)

N[338] = dict(
    expect='RedOpArg<FuncMinMax<T>>',
    zh='MinMax 归约参数装载特化',
    brief='[[RedOpArg]] 针对 [[FuncMinMax]] 的偏特化：声明需要附加参数，并从指针 `ptr` 按元素类型 `T` 读取掩码打包成 `uint64_t`。',
    what=(
        '当用户调用 `ncclMin` 或 `ncclMax` 且标量参数通过指针传递时，本特化告知内核 `ArgUsed = true`，'
        '并在 `loadArg(ptr)` 中通过局部匿名联合体把 `*(T*)ptr` 安全零扩展到 64 位 `uint64_t` 后传给 [[FuncMinMax]] 构造函数。'
    ),
    life='在 `FuncMinMax` 核函数启动时被调用一次，将参数装载到线程寄存器。',
    m={
        'ArgUsed': '静态编译期常量（`true`），表示 [[FuncMinMax]] 必须读取并解码 `opArg`（区分 Min/Max 与符号位翻转）。',
        'loadArg': '静态设备函数（`uint64_t loadArg(void *ptr)`），将 `u64` 清零后按 `T` 解引用 `ptr` 写入低位，返回完整的 64 位参数值。',
    },
)

_anon_u64_val(
    339,
    'reduce_kernel.h:74',
    '[[RedOpArg]]（`FuncMinMax` 特化）',
    'T',
    '在 `RedOpArg` 的 `FuncMinMax` 特化 `loadArg(void *ptr)` 中，把从指针读出的 `T` 类型掩码安全零扩展成 64 位 `uint64_t` 返回值。',
)


# ==============================================================================
# 第三部分：零字节边界守卫 Apply_*_MaybeEmpty（reduce_kernel.h:120-156，10 个类型）
# ==============================================================================

def _maybe_empty_pair(base_tid, empty_tid, name, op_zh, target_link, method_name, method_desc, has_identity=False):
    N[base_tid] = dict(
        expect=f'{name}_MaybeEmpty',
        zh=f'{op_zh}零包守卫包装器（非空路径）',
        brief=f'当元素数或字节数大于 0 时，直接继承并转发给 {target_link} 执行真正的{op_zh}。',
        what=(
            f'在对外公共入口函数（`applyCast`/`applyReduce`/`applyPreOp`/`applyPostOp`/`applyLoadMultimem`）与底层模板 {target_link} 之间插入的一层薄薄的编译期守卫：'
            f'非零大小时完全透明地继承 {target_link}，零额外开销；一旦遇到 0 字节空包则自动匹配旁边的 `0` 特化直接返回空包，避免触发底层模板的除零或非法递归。'
        ),
        life=f'编译期静态分发薄壳，直接把调用透传给 {target_link}。',
        m={},
    )
    m_empty = {}
    if has_identity:
        m_empty['IsIdentity'] = f'静态编译期常量（`true`），声明 0 字节空包的{op_zh}是空操作，无需做任何计算。'
    m_empty[method_name] = method_desc
    N[empty_tid] = dict(
        expect=f'{name}_MaybeEmpty<A, B, 0>' if 'Cast' in name else f'{name}_MaybeEmpty<Fn, 0>',
        zh=f'{op_zh}零包守卫特化（空包短路）',
        brief=f'当输入包为空（0 元素或 0 字节）时的编译期短路特化，直接返回 0 字节 [[BytePack]]，不产生任何硬件指令。',
        what=(
            f'专门拦截 0 字节 [[BytePack]] 输入的边界特化：当模板展开计算出的 `EltPerPack == 0` 或 `BytePerPack == 0` 时，'
            f'本特化截断向 {target_link} 的递归展开，静态返回空对象 `{{}}`，保证调用端无需写运行时 `if` 判空。'
        ),
        life='纯编译期空操作拦截分支，编译后不生成任何机器指令。',
        m=m_empty,
    )


_maybe_empty_pair(
    340, 341, 'Apply_Cast', '类型转换', '[[Apply_Cast]]', 'cast',
    '静态设备常量函数（`constexpr BytePack[0] cast(BytePack[0] a)`），空输入直接返回空字节包。',
)
_maybe_empty_pair(
    342, 343, 'Apply_Reduce', '归约计算', '[[Apply_Reduce]]', 'reduce',
    '静态设备常量函数（`constexpr BytePack[0] reduce(Fn fn, BytePack[0] a, BytePack[0] b)`），空输入直接返回空字节包。',
)
_maybe_empty_pair(
    344, 345, 'Apply_PreOp', '归约前处理', '[[Apply_PreOp]]', 'preOp',
    '静态设备常量函数（`constexpr BytePack[0] preOp(Fn fn, BytePack[0] a)`），空输入直接返回空字节包。',
    has_identity=True,
)
_maybe_empty_pair(
    346, 347, 'Apply_PostOp', '归约后处理', '[[Apply_PostOp]]', 'postOp',
    '静态设备常量函数（`constexpr BytePack[0] postOp(Fn fn, BytePack[0] a)`），空输入直接返回空字节包。',
    has_identity=True,
)
_maybe_empty_pair(
    348, 349, 'Apply_LoadMultimem', 'Multimem 多播加载', '[[Apply_LoadMultimem]]', 'load',
    '静态设备常量函数（`constexpr BytePack[0] load(Fn fn, uintptr_t addr)`），0 字节请求直接返回空包，不会发起任何多播指令。',
)


# ==============================================================================
# 第四部分：向量化类型转换 Apply_Cast 家族（reduce_kernel.h:201-280，10 个类型）
# ==============================================================================

N[350] = dict(
    expect='Apply_Cast',
    zh='字节包二分递归类型转换主模板',
    brief='把装有 `EltPerPack` 个 `A` 类型元素的 [[BytePack]] 批量转换为装有等量 `B` 类型元素的 [[BytePack]]，默认按 `.half[2]` 编译期二分递归。',
    what=(
        '在低精度浮点（FP16 / BF16 / FP8）混合精度累加或转换场景下，NCCL 需要把一整包元素高效转成另一种精度（例如把 4 个 FP8 转成 4 个 FP32）。'
        '`Apply_Cast` 主模板采用与 [[Apply_Reduce]] 一致的**编译期分治思想**：'
        '不断把输入包 `a` 按 `a.half[0]` / `a.half[1]` 一分为二递归调用，直到子包宽度恰好命中某个 SIMD 硬件转换特化（如 2 路 `half2`↔`float2`、4 路 `fp8x4`↔`float4`）或落到单元素基准！'
    ),
    life='由 `applyCast()` 内联入口触发，编译期完全展开为最紧凑的硬件类型转换指令序列。',
    m={
        'sizeof': '（对应源码静态成员函数 `cast`，因返回类型含 `BytePack` 与 `sizeof(B)` 表达式而被索引为此键）将输入包 `a` 拆成 `half[0]` 与 `half[1]` 递归转换后拼装为目标字节包 `b` 返回。',
    },
)

N[351] = dict(
    expect='Apply_Cast<A, B, 1>',
    zh='通用标量类型转换基准特化',
    brief='[[Apply_Cast]] 的单元素基准偏特化（`EltPerPack == 1`），用标准 C++ 显式构造 `B(val)` 完成单元素类型转换。',
    what=(
        '当二分递归拆到最后只剩 1 个元素、且没有更专用的硬件指令特化时，匹配本基准版本：'
        '先用 `fromPack` 把输入包还原成类型 `A`，执行 `B(...)` 标量转型，再用 `toPack` 打包成目标字节包返回。'
    ),
    life='作为 [[Apply_Cast]] 编译期递归的通用兜底终点。',
    m={
        'sizeof': '（对应源码静态成员函数 `cast`）完成单个 `A` 元素到单个 `B` 元素的解包、转型与重新打包。',
    },
)

N[352] = dict(
    expect='Apply_Cast<__half, float, 1>',
    zh='FP16 转 FP32 单元素特化',
    brief='[[Apply_Cast]] 针对单个 `__half` 转 `float` 的特化，直接调用 CUDA 内建指令 `__half2float()`。',
    what='将 2 字节 FP16 数据包通过 `__half2float()` 转为 4 字节 FP32 数据包，确保走 GPU 原生半精度转换指令。',
    life='在单元素 FP16→FP32 转换路径中内联展开。',
    m={
        'sizeof': '（对应源码静态成员函数 `cast`）调用 `__half2float(fromPack(a))` 并返回 4 字节 [[BytePack]]。',
    },
)

N[353] = dict(
    expect='Apply_Cast<float, __half, 1>',
    zh='FP32 转 FP16 单元素特化',
    brief='[[Apply_Cast]] 针对单个 `float` 转 `__half` 的特化，调用向最近偶数舍入的 CUDA 内建指令 `__float2half_rn()`。',
    what='将 4 字节 FP32 数据包按 IEEE 754 最近偶数舍入模式（round-to-nearest-even）转为 2 字节 FP16 数据包。',
    life='在单元素 FP32→FP16 转换路径中内联展开。',
    m={
        'sizeof': '（对应源码静态成员函数 `cast`）调用 `__float2half_rn(fromPack(a))` 并返回 2 字节 [[BytePack]]。',
    },
)

N[354] = dict(
    expect='Apply_Cast<__half, float, 2>',
    zh='FP16×2 转 FP32×2 向量特化',
    brief='[[Apply_Cast]] 针对 2 个 `__half`（4 字节）一次性转成 2 个 `float`（8 字节）的 SIMD 特化，调用 `__half22float2()`。',
    what='把 4 字节包解释为 `__half2`，一条向量转换路径直接产出 `float2`（8 字节包），避免拆成两次单元素转换，显著提升 FP16 混合精度管线效率。',
    life='当 [[Apply_Cast]] 二分递归降到 `EltPerPack == 2` 时自动命中。',
    m={
        'cast': '静态设备函数（`BytePack[8] cast(BytePack[4] a)`），调用 `toPack(__half22float2(fromPack[__half2](a)))` 完成双路半精度升精度。',
    },
)

N[355] = dict(
    expect='Apply_Cast<float, __half, 2>',
    zh='FP32×2 转 FP16×2 向量特化',
    brief='[[Apply_Cast]] 针对 2 个 `float`（8 字节）转成 2 个 `__half`（4 字节）的 SIMD 特化，调用 `__float22half2_rn()`。',
    what='把 8 字节包解释为 `float2`，一次性按最近偶数舍入压缩回 4 字节 `__half2` 字节包，与 `Apply_Cast[__half, float, 2]` 互为逆操作。',
    life='在 FP32→FP16 批量转换递归到 2 元素粒度时自动命中。',
    m={
        'cast': '静态设备函数（`BytePack[4] cast(BytePack[8] a)`），调用 `toPack(__float22half2_rn(fromPack[float2](a)))` 完成双路降精度。',
    },
)

N[356] = dict(
    expect='Apply_Cast<__nv_bfloat16, float, 2>',
    zh='BF16×2 转 FP32×2 向量特化',
    brief='[[Apply_Cast]] 针对 2 个 `__nv_bfloat16`（4 字节）转成 2 个 `float`（8 字节）的 SIMD 特化（Ampere SM80+ / CUDA 12+ 可用）。',
    what='把 4 字节包解包为 `__nv_bfloat162`，调用硬件向量内建 `__bfloat1622float2()` 一次性转为 8 字节 `float2` 包（BF16 与 FP32 指数位相同，本质上只需在尾数低位补零移位，速度极快）。',
    life='在 BF16→FP32 批量转换递归到 2 元素粒度时自动命中。',
    m={
        'cast': '静态设备函数（`BytePack[8] cast(BytePack[4] a)`），调用 `toPack(__bfloat1622float2(fromPack[__nv_bfloat162](a)))`。',
    },
)

N[357] = dict(
    expect='Apply_Cast<float, __nv_bfloat16, 2>',
    zh='FP32×2 转 BF16×2 向量特化',
    brief='[[Apply_Cast]] 针对 2 个 `float`（8 字节）转成 2 个 `__nv_bfloat16`（4 字节）的 SIMD 特化，调用 `__float22bfloat162_rn()`。',
    what='把 8 字节 `float2` 一次性按最近偶数舍入打包成 4 字节 `__nv_bfloat162` 字节包，是 Ampere 及以上架构 BF16 归约后的常用回写转换路径。',
    life='在 FP32→BF16 批量转换递归到 2 元素粒度时自动命中。',
    m={
        'cast': '静态设备函数（`BytePack[4] cast(BytePack[8] a)`），调用 `toPack(__float22bfloat162_rn(fromPack[float2](a)))`。',
    },
)

N[404] = dict(
    expect='Apply_Cast<A, B, EltPerPack>',
    zh='EASY_CAST 宏正向向量转换特化（FP8→FP32）',
    brief='`EASY_CAST` 宏生成的正向向量转换模板，在源码中用于展开 FP8（`e4m3`/`e5m2`）的 2 路与 4 路向量到 `float2`/`float4` 的批量转换。',
    what=(
        '在 `reduce_kernel.h` 第 259–279 行，NCCL 用宏 `EASY_CAST(A, B, EltPerPack, VecA, VecB)` 一次性批量生成了 4 组双向 FP8 向量转换特化：\n'
        '- `__nv_fp8_e5m2` ↔ `float`（2 路 `__nv_fp8x2_e5m2` ↔ `float2`、4 路 `__nv_fp8x4_e5m2` ↔ `float4`）；\n'
        '- `__nv_fp8_e4m3` ↔ `float`（2 路 `__nv_fp8x2_e4m3` ↔ `float2`、4 路 `__nv_fp8x4_e4m3` ↔ `float4`）。\n\n'
        '本条目对应宏定义中的正向（`A` → `B`，即 FP8 向量升精度到 FP32 向量）部分。'
    ),
    life='由预处理器在启用 `__CUDA_FP8_TYPES_EXIST__` 时展开为 4 个具体全特化，供 Hopper/Blackwell FP8 管线调用。',
    m={
        'sizeof': '（对应源码宏内静态函数 `cast`）把输入字节包按 `VecA` 解包，调用 `VecB(...)` 向量构造转换，再打包为目标字节包返回。',
    },
)

N[405] = dict(
    expect='Apply_Cast<B, A, EltPerPack>',
    zh='EASY_CAST 宏反向向量转换特化（FP32→FP8）',
    brief='`EASY_CAST` 宏生成的反向向量转换模板，与 `Apply_Cast[A, B, EltPerPack]` 成对出现，负责 `float2`/`float4` 到 FP8x2/FP8x4 的批量压缩。',
    what=(
        '与上一条目（`N[404]`）出自同一个 `EASY_CAST` 宏定义，专门生成反方向（`B` → `A`，即 `float2`/`float4` 向量降精度回 `__nv_fp8x2/x4_e4m3` 或 `e5m2`）的 4 个向量特化，'
        '让 16 字节 `float4` 一条向量路径就能压成 4 字节 FP8x4。'
    ),
    life='由预处理器在启用 `__CUDA_FP8_TYPES_EXIST__` 时与正向特化同步展开。',
    m={
        'sizeof': '（对应源码宏内静态函数 `cast`）把输入字节包按 `VecB` 解包，调用 `VecA(...)` 向量构造压缩回低精度向量并打包返回。',
    },
)


# ==============================================================================
# 第五部分：核心 SIMD 归约 Apply_Reduce 与前/后处理管线（reduce_kernel.h:285-540，16 个类型）
# ==============================================================================

N[358] = dict(
    expect='Apply_Reduce<Fn, 0>',
    zh='归约计算空包终止特化',
    brief='[[Apply_Reduce]] 在 `EltPerPack == 0` 时的空操作终止偏特化，直接返回 0 字节 [[BytePack]]。',
    what='防止模板实例化意外传入 `EltPerPack == 0` 时陷入无限二分递归（`0 / 2 == 0`），直接静态返回空字节包 `{}`。',
    life='纯编译期递归安全阀，不会生成运行时指令。',
    m={
        'reduce': '静态设备函数（`BytePack[0] reduce(Fn fn, BytePack[0] a, BytePack[0] b)`），直接返回空包。',
    },
)

N[359] = dict(
    expect='Apply_Reduce',
    zh='字节包二分递归归约核心主模板',
    key=True,
    brief='NCCL 设备端所有寄存器内归约的总调度器：对任意宽度字节包不断按 `.half[0]`/`.half[1]` 编译期二分，直到自动命中硬件 SIMD 特化或单元素基准！',
    what=(
        '这是 `reduce_kernel.h` 最精妙的核心发动机！当你从显存一口气读进两个 16 字节的 [[BytePack]]（比如各含 8 个 `half` 或 16 个 `uint8_t`）并调用 `applyReduce(fn, a, b)` 时：\n\n'
        '1. `Apply_Reduce` 主模板先把 16 字节包从中间劈成两个 8 字节的 `half[0]` 和 `half[1]`；\n'
        '2. 若 8 字节还没有直接特化，继续劈成 4 字节（此时 4 个 `uint8_t` 直接命中 **SWAR 4 路特化**，2 个 `half`/`bf16` 直接命中 **`__hadd2`/`__hmul2`/`__hmin2` 硬件 SIMD 特化**！）；\n'
        '3. 对于 `float`/`double`/`int32`/`int64` 等标量指令更快的类型，则一直劈到 `EltPerPack == 1` 命中标量基准；\n'
        '4. 全部递归都在**编译期彻底展开**，没有任何循环或函数调用开销！\n\n'
        '这种设计把“128 位高带宽访存”和“各种类型最佳 SIMD 计算宽度”完全解耦：新增一种架构指令只需加一条特化，整个 16 字节管线立刻自动享受到加速！'
    ),
    life='由 `applyReduce()` 在 C07 [[Primitives]] 的 `reduceCopy` 内层循环中高频内联调用。',
    analogy='就像一套智能切菜机：不管你送进来多大的整块食材（16 字节包），它自动按 2 的幂对半切，直到恰好匹配下面厨师顺手的双刀（`half2` SIMD）或四刀（`uint8x4` SWAR）立刻并行处理！',
    m={
        'reduce': '静态设备模板函数（`BytePack[Size] reduce(Fn fn, BytePack[Size] a, BytePack[Size] b)`），分别对 `a.half[0]`/`b.half[0]` 与 `a.half[1]`/`b.half[1]` 递归归约并写回 `a` 返回。',
    },
)

N[360] = dict(
    expect='Apply_Reduce<FuncCopy<T>, 1>',
    zh='单元素纯拷贝归约基准特化',
    brief='[[Apply_Reduce]] 针对 [[FuncCopy]] 的单元素基准：直接原样返回第一操作数 `a`，零算术指令。',
    what='当上层以 [[FuncCopy]] 驱动 `reduceCopy` 时，归约直接退化为透传 `a`，编译器进而把所有无用的第二操作数与拆包全部消除。',
    life='在 Broadcast / AllGather / SendRecv 等纯搬运场景下作为 `Apply_Reduce` 终点。',
    m={
        'sizeof': '（对应源码静态函数 `reduce`）忽略参数 `fn` 与 `b`，原样返回输入字节包 `a`。',
    },
)

N[361] = dict(
    expect='Apply_Reduce<FuncSum<T>, 1>',
    zh='单元素求和归约基准特化',
    brief='[[Apply_Reduce]] 针对 [[FuncSum]] 的单元素基准：解包为类型 `T`，执行原生加法 `a + b` 后重新打包。',
    what='负责 `int32`/`uint32`/`int64`/`uint64`/`float`/`double` 等原生单元素加法归约（`uint8_t` 4 路、FP16/BF16/FP8 则被更专用的特化优先截走）。',
    life='各类标量求和的编译期递归终点。',
    m={
        'sizeof': '（对应源码静态函数 `reduce`）调用 `toPack(fromPack(a) + fromPack(b))` 完成单元素求和。',
    },
)

N[362] = dict(
    expect='Apply_Reduce<FuncProd<T>, 1>',
    zh='单元素求积归约基准特化',
    brief='[[Apply_Reduce]] 针对 [[FuncProd]] 的单元素基准：解包为类型 `T`，执行原生乘法 `a * b` 后重新打包。',
    what='负责整数（除 4 路 `uint8_t` SWAR 外）与 `float`/`double` 的单元素累乘归约。',
    life='各类标量求积的编译期递归终点。',
    m={
        'sizeof': '（对应源码静态函数 `reduce`）调用 `toPack(fromPack(a) * fromPack(b))` 完成单元素求积。',
    },
)

N[363] = dict(
    expect='Apply_Reduce<FuncMinMax<T>, 1>',
    zh='单元素整数 MinMax 异或比较基准特化',
    brief='[[Apply_Reduce]] 针对 [[FuncMinMax]] 的单元素通用基准：用 `(a ^ xormask)` 与 `(b ^ xormask)` 的无符号比较一招搞定全部有符号/无符号整数的 Min 与 Max！',
    what=(
        '这里正是 [[FuncMinMax]] 异或黑魔法落地的地方：'
        '因为 `a.native` 和 `b.native` 都是无符号整型，与 `fn.xormask.native` 异或之后，无论是 `int8`/`int32`/`int64` 还是 `uint8`/`uint32`/`uint64`，'
        '也无论是求 Min 还是求 Max，都只需要一次无符号小于比较再通过三元表达式选出 `a` 或 `b`（GPU 编译成单条谓词 `SEL` 指令，无分支发散！）。\n\n'
        '浮点类型（`float`/`double`/`half`/`bf16`/`fp8`）则会匹配后面更具体的 `SPECIALIZE_REDUCE` 特化，走硬件 `fmin`/`fmax` 指令，不会落到这里。'
    ),
    life='整数单元素 Min/Max 归约的编译期递归终点。',
    m={
        'sizeof': '（对应源码静态函数 `reduce`）计算 `(a.native ^ fn.xormask.native)` 是否小于 `(b.native ^ fn.xormask.native)`，成立返回 `a`，否则返回 `b`。',
    },
)

N[364] = dict(
    expect='Apply_Reduce<FuncSum<uint8_t>, 4>',
    zh='uint8×4 寄存器内并行（SWAR）求和特化',
    key=True,
    brief='把 4 个 `uint8_t` 打包在单个 32 位寄存器中并行相加的 SWAR 黑魔法：奇偶字节分离相加彻底杜绝进位串扰，再用 `__byte_perm` 一条指令拼回！',
    what=(
        'GPU 没有原生的 4×8 位并行加法指令，如果把 4 个 `uint8_t` 拆成 4 次单字节加法会非常浪费算力；如果直接把两个 32 位整数相加，低字节溢出产生的进位又会污染相邻高字节！\n\n'
        'NCCL 用经典 **SWAR（SIMD Within A Register）** 技巧 3 步完美解决：\n'
        '1. 用偶字节掩码 `even = 0x00ff00ff` 挑出字节 0、2 相加得到 `x`（进位落进空着的字节 1、3，互不干扰！）；\n'
        '2. 用奇字节掩码 `~even = 0xff00ff00` 挑出字节 1、3 相加得到 `y`（进位同样互不干扰！）；\n'
        '3. 一条 GPU 硬件指令 `__byte_perm(x, y, 0x7250)` 精准抽取 `x` 的字节 0、2 与 `y` 的字节 1、3，瞬间拼回完整的 4 路 `uint8_t` 和！'
    ),
    life='处理 `int8`/`uint8` 求和归约时，16 字节包经两次二分降到 4 字节后自动命中本特化，吞吐提升近 4 倍。',
    m={
        'reduce': '静态设备函数（`BytePack[4] reduce(FuncSum[uint8_t] fn, BytePack[4] a, BytePack[4] b)`），通过奇偶分离加法与 `__byte_perm(x, y, 0x7250)` 完成 4 路无符号 8 位并行求和。',
    },
)

N[365] = dict(
    expect='Apply_Reduce<FuncMinMax<uint8_t>, 4>',
    zh='uint8×4 寄存器内并行（SWAR）MinMax 特化',
    brief='在单个 32 位寄存器里同时计算 4 路 `uint8_t` Min/Max 的 SWAR 算法：9 位带借位减法提取 4 路符号位，广播成字节掩码无分支选出极值。',
    what=(
        '与 4 路求和类似，但做 4 路并行大小比较更难——NCCL 用一套极优雅的 9 位位算术完成了全程无分支 4 路 Min/Max：\n'
        '1. **复制异或掩码**：`x = fn.xormask.native * 0x01010101u`，把单字节 `xormask` 瞬间广播到全部 4 个字节，并对 `a`、`b` 按位异或；\n'
        '2. **9 位减法算借位**：将偶字节和奇字节分别拆开，用 `(ax & even) + (~bx & even) + 0x01010101u` 计算 9 位差值 `d0`/`d1`；差值的第 8 位（最高位）恰好就是每路的比较符号位！\n'
        '3. **生成选通掩码**：用 `__byte_perm(d0, d1, 0x7351) & 0x01010101u` 把 4 个符号位归位到各自字节最低位，再乘 `0xffu` 扩成 `0x00` 或 `0xff` 全字节掩码 `s`；\n'
        '4. **按位选择**：`(a & s) | (b & ~s)` 一次性产出 4 个字节的最值结果！'
    ),
    life='处理 8 位整数 Min/Max 归约时在 4 字节粒度自动命中。',
    m={
        'reduce': '静态设备函数（`BytePack[4] reduce(FuncMinMax[uint8_t] fn, BytePack[4] a, BytePack[4] b)`），全程无分支并行计算 4 路 8 位整数极值。',
    },
)

N[366] = dict(
    expect='Apply_Reduce<FuncProd<uint8_t>, 4>',
    zh='uint8×4 寄存器内并行（SWAR）求积特化',
    brief='借 32 位硬件乘法高低半字指令（`mad.lo.u32`、`mul.hi.u32`、`mad.hi.u32`）和 `__byte_perm` 在单个 32 位包里并发算出 4 个 `uint8_t` 乘积。',
    what=(
        '巧妙利用 32 位整数乘法的结果分布把 4 次 8 位乘法塞进 2 个累加器中：\n'
        '- 字节 0 相乘结果落在 `ab0` 的低 16 位（取字节 0），字节 1（左移 8 位）相乘结果落在 `ab0` 的第 16–31 位（取字节 2），通过 `mad.lo.u32` 互不重叠地塞进同一个 `ab0`！\n'
        '- 字节 2（左移 16 位）与字节 3（左移 24 位）相乘的高 32 位分别落在 `ab1` 的字节 0 与字节 2，通过 `mul.hi.u32` 与 `mad.hi.u32` 同样互不重叠地塞进 `ab1`！\n'
        '- 最后一条 `__byte_perm(ab0, ab1, 0x6420)` 把 `ab0` 的字节 0、2 与 `ab1` 的字节 0、2 抽出来，得到完整的 4 路 8 位乘积！'
    ),
    life='处理 8 位整数求积归约时在 4 字节粒度自动命中。',
    m={
        'reduce': '静态设备函数（`BytePack[4] reduce(FuncProd[uint8_t] fn, BytePack[4] apack, BytePack[4] bpack)`），借内联 PTX 乘加指令与 `__byte_perm(ab0, ab1, 0x6420)` 完成 4 路 8 位求积。',
    },
)

N[406] = dict(
    expect='Apply_Reduce<Fn<T>, EltPerPack>',
    zh='SPECIALIZE_REDUCE 硬件浮点/半精度/FP8 归约宏模板',
    key=True,
    brief='`SPECIALIZE_REDUCE` 宏定义的统一归约特化模板，在 `reduce_kernel.h` 中一口气展开出 `float`/`double`/`half`/`half2`/`bf16`/`bf162`/`fp8`/`fp8x2` 共数十个硬件 SIMD 归约特化！',
    what=(
        '为了避免手写几十段长得一模一样的解包 → 调 CUDA 内建 → 重新打包代码，NCCL 定义了 `SPECIALIZE_REDUCE(Fn, T, EltPerPack, Vec, expr)` 宏（第 385–458 行），并据此生成了全部浮点与低精度类型的硬件加速特化：\n\n'
        '- **FP32 / FP64 MinMax**：`fminf`/`fmaxf`、`fmin`/`fmax`；\n'
        '- **FP16（SM53+ 且非 SM61）**：标量 `__hadd`/`__hmul` 及 **2 路向量 `__hadd2`/`__hmul2`**；SM80+ 再补上 `__hmin`/`__hmax` 及 **2 路 `__hmin2`/`__hmax2`**（旧架构自动回退到转 FP32 计算）；\n'
        '- **BF16（SM80+）**：标量及 **2 路 `__nv_bfloat162`** 的 `__hadd2`/`__hmul2`/`__hmin2`/`__hmax2`（SM80 以下转 FP32 回退）；\n'
        '- **FP8 E4M3 / E5M2（SM90+）**：标量及 **2 路 `__nv_fp8x2_*`**，先零开销升到 `__half`/`__half2` 执行 `__hadd2`/`__hmul2`/`__hmin2`/`__hmax2` 再转回 FP8！'
    ),
    life='由预处理器根据目标 GPU 架构 `__CUDA_ARCH__` 展开为具体全特化，供 [[Apply_Reduce]] 编译期二分精准命中。',
    m={
        'sizeof': '（对应宏内静态函数 `reduce`，因返回类型含 `BytePack[sizeof(Vec)]` 而被索引为此键）把 `a`/`b` 解包成向量类型 `Vec`，执行硬件内建归约表达式后重新打包返回。',
    },
)

N[367] = dict(
    expect='Apply_PreOp',
    zh='归约前处理二分递归主模板',
    brief='对输入字节包在进入归约之前逐元素施加前处理（如 [[FuncPreMulSum]] 预乘缩放）；若 `IsIdentity == true` 则在编译期整段短路消除！',
    what=(
        '在梯度加权求和或浮点 `ncclAvg`（预乘 `1/N`）场景中，需要对每个输入元素先乘以一个系数再归约。'
        '`Apply_PreOp` 与 [[Apply_Reduce]] 一样采用 `.half[2]` 编译期二分递归，但额外加了一道非常聪明的 **零开销短路开关 `IsIdentity`**：\n'
        '- 编译期自底向上递归查询 `Apply_PreOp[Fn, EltPerPack/2]::IsIdentity`；\n'
        '- 如果最终落到默认基准（例如普通的 `FuncSum`/`FuncProd`/`FuncMinMax`），`IsIdentity` 全链为 `true`，`if constexpr (!IsIdentity)` 直接把拆包和递归整块砍掉，原封不动返回整个 16 字节寄存器包——连拆寄存器再重拼的额外指令都不会产生！\n'
        '- 只有 [[FuncPreMulSum]] 把 `IsIdentity` 设为 `false`，才会真正触发预乘指令展开。'
    ),
    life='由 `applyPreOp()` 在 `reduceCopy()` 读入本地输入数据后调用。',
    m={
        'IsIdentity': '静态编译期布尔常量（`static constexpr bool`），递归继承自子包 `EltPerPack/2` 的 `IsIdentity`；为 `true` 时编译器直接消除整个前处理路径。',
        'preOp': '静态设备模板函数（`BytePack[Size] preOp(Fn fn, BytePack[Size] a)`），仅当 `!IsIdentity` 时二分递归处理 `a.half[0]` 与 `a.half[1]`，否则原样返回 `a`。',
    },
)

N[368] = dict(
    expect='Apply_PreOp<Fn, 1>',
    zh='归约前处理默认单元素恒等特化',
    brief='[[Apply_PreOp]] 的默认单元素基准（`EltPerPack == 1`）：将 `IsIdentity` 设为 `true`，直接返回原值 `a`。',
    what='代表绝大多数不需要前处理的归约算子（`FuncCopy`/`FuncSum`/`FuncProd`/`FuncMinMax`/`FuncSumPostDiv`），告诉外层递归无需任何前处理操作。',
    life='作为 [[Apply_PreOp]] 的默认编译期终点。',
    m={
        'IsIdentity': '静态编译期常量，固定为 `true`（恒等变换）。',
        'preOp': '静态设备模板函数（`BytePack[Size] preOp(Fn fn, BytePack[Size] a)`），直接返回 `a`。',
    },
)

N[369] = dict(
    expect='Apply_PreOp<Fn, 0>',
    zh='归约前处理空包终止特化',
    brief='[[Apply_PreOp]] 在 `EltPerPack == 0` 时的递归终止边界，声明 `IsIdentity = true` 并返回空字节包。',
    what='防止 0 元素包触发无限二分递归的编译期安全阀。',
    life='纯编译期边界终止条件。',
    m={
        'IsIdentity': '静态编译期常量，固定为 `true`。',
        'preOp': '静态设备函数（`BytePack[0] preOp(Fn fn, BytePack[0] a)`），返回空包 `{}`。',
    },
)

N[370] = dict(
    expect='Apply_PostOp',
    zh='归约后处理二分递归主模板',
    brief='对归约完成、即将写回最终结果的字节包逐元素施加后处理（目前专供整数均值 [[FuncSumPostDiv]] 除以节点数）；默认 `IsIdentity == true` 编译期零开销短路！',
    what=(
        '结构与 [[Apply_PreOp]] 完全对称：通过 `IsIdentity` 编译期常量控制短路优化。'
        '除整数版 `ncclAvg`（[[FuncSumPostDiv]]）将 `IsIdentity` 设为 `false` 并在最后执行快速乘法倒数除法外，所有其他归约算子的后处理都会在编译期被彻底消除，零寄存器撕裂与零指令开销。'
    ),
    life='由 `applyPostOp()` 在 `reduceCopy()` 写回最终输出缓冲前调用。',
    m={
        'IsIdentity': '静态编译期布尔常量，递归继承自子包 `EltPerPack/2` 的 `IsIdentity`；为 `true` 时直接短路返回。',
        'postOp': '静态设备模板函数（`BytePack[Size] postOp(Fn fn, BytePack[Size] a)`），仅当 `!IsIdentity` 时二分递归调用后处理。',
    },
)

N[371] = dict(
    expect='Apply_PostOp<Fn, 1>',
    zh='归约后处理默认单元素恒等特化',
    brief='[[Apply_PostOp]] 的默认单元素基准（`EltPerPack == 1`）：`IsIdentity = true`，直接原样返回 `a`。',
    what='除 [[FuncSumPostDiv]] 外的所有归约仿函数均命中本默认基准，编译期零开销跳过后处理。',
    life='作为 [[Apply_PostOp]] 的默认编译期终点。',
    m={
        'IsIdentity': '静态编译期常量，固定为 `true`。',
        'postOp': '静态设备模板函数（`BytePack[Size] postOp(Fn fn, BytePack[Size] a)`），直接返回 `a`。',
    },
)

N[372] = dict(
    expect='Apply_PostOp<Fn, 0>',
    zh='归约后处理空包终止特化',
    brief='[[Apply_PostOp]] 在 `EltPerPack == 0` 时的递归终止边界，`IsIdentity = true` 并返回空字节包。',
    what='防止 0 元素包触发无限二分递归的编译期安全阀。',
    life='纯编译期边界终止条件。',
    m={
        'IsIdentity': '静态编译期常量，固定为 `true`。',
        'postOp': '静态设备函数（`BytePack[0] postOp(Fn fn, BytePack[0] a)`），返回空包 `{}`。',
    },
)


# ==============================================================================
# 第六部分：复合归约仿函数 FuncPreMulSum 与 FuncSumPostDiv（reduce_kernel.h:544-821，28 个类型）
# ==============================================================================

N[373] = dict(
    expect='RedOpArg<FuncPreMulSum<T>>',
    zh='预乘求和参数装载特化',
    brief='[[RedOpArg]] 针对 [[FuncPreMulSum]] 的偏特化：声明需要标量系数参数，并从设备内存指针按类型 `T` 读取系数打包成 `uint64_t`。',
    what=(
        '当用户通过 `ncclRedOpCreatePreMulSum(..., ncclScalarDevice)` 把缩放系数存放在 GPU 显存指针中时，'
        'GPU 核函数启动时会调用本特化的 `loadArg(ptr)`：先清零 64 位整数，再按元素类型 `T` 解引用 `ptr` 读出系数并原样返回其比特模式，交由 [[FuncPreMulSum]] 构造函数解码。'
    ),
    life='在 `FuncPreMulSum` 核函数初始化阶段（当 `scalarArgIsPtr == 1` 时）被调用。',
    m={
        'ArgUsed': '静态编译期常量（`true`），指示 [[FuncPreMulSum]] 必须加载预乘标量参数。',
        'loadArg': '静态设备函数（`uint64_t loadArg(void *ptr)`），借局部匿名联合体把 `*(T*)ptr` 零扩展为 64 位无符号整数返回。',
    },
)

_anon_u64_val(
    374,
    'reduce_kernel.h:550',
    '[[RedOpArg]]（`FuncPreMulSum` 特化）',
    'T',
    '在 `RedOpArg` 的 `FuncPreMulSum` 特化 `loadArg(void *ptr)` 中，把设备显存里的 `T` 类型缩放系数按位打包成 64 位 `uint64_t` 返回。',
)

N[375] = dict(
    expect='FuncPreMulSum',
    zh='预乘求和归约仿函数主模板',
    key=True,
    brief='先将每个输入元素乘以标量系数 `scalar`，再执行求和归约的复合仿函数——支撑用户自定义加权求和（`ncclRedOpCreatePreMulSum`）以及浮点版 `ncclAvg`（系数取 `1/N`）！',
    what=(
        '在分布式训练中，梯度平均（AllReduce `ncclAvg`）或者带权重的多机聚合非常常见。'
        '如果让用户先单独起一个乘法 Kernel 再起一个 AllReduce Kernel，会白白多读写一遍庞大的显存梯度！\n\n'
        'NCCL 用 `FuncPreMulSum` 把**标量乘法融合进通信归约内核**里（内核融合，Kernel Fusion）：\n'
        '1. **前处理阶段**（[[Apply_PreOp]]，`IsIdentity = false`）：刚把数据从显存读进寄存器，立刻乘以 `scalar`；\n'
        '2. **归约阶段**（[[Apply_Reduce]]）：直接委托给 [[FuncSum]] 求和（浮点型 `ncclAvg` 预先乘 `1/N` 还能防止大梯度直接相加溢出 FP16 上限！）；\n'
        '3. 本主模板服务所有整数类型、`float` 和 `double`；`half`、`bfloat16`、FP8 则有专门的 2 路向量打包特化。'
    ),
    life='由 `Primitives` 在核函数开始时用 [[ncclDevRedOpFull]] 中的 `scalarArg` 构造，并作为轻量值对象贯穿整个 `reduceCopy()` 流程。',
    m={
        'EltType': '公开元素类型别名（`using EltType = T`）。',
        'scalar': '解码后的预乘标量系数（类型 `T`），在 [[Apply_PreOp]] 中与每个输入元素相乘。',
        'FuncPreMulSum': '设备端内联构造函数（`FuncPreMulSum(uint64_t opArg = 0)`），通过局部匿名联合体把 `opArg` 的低位比特还原为类型 `T` 存入 `scalar`。',
    },
)

_anon_u64_val(
    376,
    'reduce_kernel.h:563',
    '[[FuncPreMulSum]] 构造函数',
    'T',
    '在 [[FuncPreMulSum]] 主模板构造函数中，把 64 位 `opArg` 按位还原为 `T` 类型缩放系数写入 `scalar`。',
)

N[377] = dict(
    expect='FuncPreMulSum<half>',
    zh='FP16 预乘求和特化',
    brief='[[FuncPreMulSum]] 针对 `half` 的特化：在 SM53+（非 SM61）架构下把标量复制成 `__half2`（`scalar.x = scalar.y = val`）以直通 `__hmul2` 双路乘法；旧架构则预转为 `float`。',
    what=(
        '为什么不直接存单个 `half`？因为在现代 GPU 上，FP16 向量运算 `__hmul2` 需要两个通道都填好同一个缩放系数！'
        '在构造函数里就提前把 1 个 `half` 复制成一对 `__half2`（低 16 位和高 16 位都是 `val`），'
        '后面每轮 `Apply_PreOp` 跑 2 路预乘时直接拿 `fn.scalar` 喂给 `__hmul2`，零额外指令重组！\n'
        '而在不支持原生 FP16 算术的老架构（SM53 以下或 SM61）下，条件编译分支会自动把 `scalar` 定义成 `float`，提前升精度省去每次循环重复转型。'
    ),
    life='在 FP16 `ncclAvg` 或 FP16 `PreMulSum` 核函数中构造一次并常驻寄存器。',
    m={
        'EltType': '公开元素类型别名（`half`）。',
        'scalar': '缩放系数存储（SM53+ 且非 SM61 为 `__half2`，`x`/`y` 两槽存相同系数供 `__hmul2` 使用；老架构为预转好的 `float`）。',
        'FuncPreMulSum': '设备端内联构造函数（`FuncPreMulSum(uint64_t opArg = 0)`），解码 `opArg` 为 `__half` 后，按架构分支分别填充 `__half2` 双槽或强转为 `float`。',
    },
)

_anon_u64_val(
    378,
    'reduce_kernel.h:578',
    '[[FuncPreMulSum]]（`half` 特化 SM53+ 分支）',
    '__half',
    '在 `FuncPreMulSum[half]` 的原生 FP16 硬件分支构造函数中，把 `opArg` 解码为 `__half`，用于同时填充 `scalar.x` 和 `scalar.y`。',
)

_anon_u64_val(
    379,
    'reduce_kernel.h:586',
    '[[FuncPreMulSum]]（`half` 特化老架构回退分支）',
    '__half',
    '在 `FuncPreMulSum[half]` 的老架构回退分支构造函数中，把 `opArg` 解码为 `__half`，随后强转为 `float` 存入 `scalar`。',
)

N[380] = dict(
    expect='FuncPreMulSum<__nv_bfloat16>',
    zh='BF16 预乘求和特化',
    brief='[[FuncPreMulSum]] 针对 `__nv_bfloat16` 的特化：SM80+ 打包成 `__nv_bfloat162` 供 `__hmul2` 双路预乘，SM80 以下预转为 `float`。',
    what=(
        '设计思路与 `FuncPreMulSum[half]` 完全一致：Ampere（SM80）及以上架构拥有原生 `bf16x2` 算术单元，构造时就把缩放系数复制成 `__nv_bfloat162` 双槽；'
        '老架构则提前转成 `float` 存进 `scalar`，避免热循环内反复类型转换。'
    ),
    life='在 BF16 `ncclAvg` 或 BF16 `PreMulSum` 核函数中构造一次并常驻寄存器。',
    m={
        'EltType': '公开元素类型别名（`__nv_bfloat16`）。',
        'scalar': '缩放系数存储（SM80+ 为 `__nv_bfloat162`，`x`/`y` 两槽相同；SM80 以下为预转好的 `float`）。',
        'FuncPreMulSum': '设备端内联构造函数（`FuncPreMulSum(uint64_t opArg = 0)`），从 `opArg` 解码 `__nv_bfloat16` 并按架构填充 `scalar`。',
    },
)

_anon_u64_val(
    381,
    'reduce_kernel.h:603',
    '[[FuncPreMulSum]]（`__nv_bfloat16` 特化 SM80+ 分支）',
    '__nv_bfloat16',
    '在 `FuncPreMulSum[__nv_bfloat16]` 的 SM80+ 原生 BF16 分支构造函数中，把 `opArg` 解码为 `__nv_bfloat16` 填充双槽 `scalar`。',
)

_anon_u64_val(
    382,
    'reduce_kernel.h:611',
    '[[FuncPreMulSum]]（`__nv_bfloat16` 特化 SM80 以下回退分支）',
    '__nv_bfloat16',
    '在 `FuncPreMulSum[__nv_bfloat16]` 的老架构回退分支构造函数中，把 `opArg` 解码为 `__nv_bfloat16`，再经 `__bfloat162float()` 存入 `scalar`。',
)

N[383] = dict(
    expect='FuncPreMulSum<__nv_fp8_e4m3>',
    zh='FP8 E4M3 预乘求和特化',
    brief='[[FuncPreMulSum]] 针对 `__nv_fp8_e4m3` 的特化（SM90+）：构造时直接把 FP8 系数预转并复制为 `__half2 scalar2`，避免每步循环重复解码 FP8 标量！',
    what=(
        'GPU 上 FP8 的逐元素乘加通常需先升格到 FP16（`__half`/`__half2`）执行。'
        '本特化在构造函数中一次性调用 `__nv_cvt_fp8_to_halfraw(val, __NV_E4M3)` 把缩放系数转成 `__half` 并复制填满 `__half2 scalar2`，'
        '这样在 `Apply_PreOp` 2 路处理 `__nv_fp8x2_e4m3` 时，只需把输入转成 `__half2` 直接与 `fn.scalar2` 做 `__hmul2` 即可！'
    ),
    life='在 Hopper/Blackwell 的 FP8 E4M3 `ncclAvg` 或 `PreMulSum` 核函数中常驻寄存器。',
    m={
        'EltType': '公开元素类型别名（`__nv_fp8_e4m3`）。',
        'scalar2': '预转换好的双槽 FP16 缩放系数（`__half2`），`x` 与 `y` 均保存同一 FP8 E4M3 标量对应的半精度值。',
        'FuncPreMulSum': '设备端内联构造函数（`FuncPreMulSum(uint64_t opArg)`），从 `opArg` 取出 `__nv_fp8_storage_t` 原始字节并按 E4M3 格式转为 `scalar2`。',
    },
)

_anon_u64_val(
    384,
    'reduce_kernel.h:626',
    '[[FuncPreMulSum]]（`__nv_fp8_e4m3` 特化）',
    '__nv_fp8_storage_t',
    '在 `FuncPreMulSum[__nv_fp8_e4m3]` 构造函数中，从 `opArg` 取出 8 位原始存储编码 `__nv_fp8_storage_t` 以供转换为 `__half`。',
)

N[385] = dict(
    expect='FuncPreMulSum<__nv_fp8_e5m2>',
    zh='FP8 E5M2 预乘求和特化',
    brief='[[FuncPreMulSum]] 针对 `__nv_fp8_e5m2` 的特化（SM90+）：构造时将 FP8 E5M2 标量系数预转并复制为 `__half2 scalar2`。',
    what=(
        '与 E4M3 版本完全对称，差异仅在构造时调用 `__nv_cvt_fp8_to_halfraw(val, __NV_E5M2)` 按 E5M2 浮点格式解码缩放系数，'
        '使热循环中的 2 路预乘可直接用 `scalar2` 执行硬件 `__hmul2`。'
    ),
    life='在 Hopper/Blackwell 的 FP8 E5M2 `ncclAvg` 或 `PreMulSum` 核函数中常驻寄存器。',
    m={
        'EltType': '公开元素类型别名（`__nv_fp8_e5m2`）。',
        'scalar2': '预转换好的双槽 FP16 缩放系数（`__half2`），`x` 与 `y` 均保存同一 FP8 E5M2 标量对应的半精度值。',
        'FuncPreMulSum': '设备端内联构造函数（`FuncPreMulSum(uint64_t opArg)`），解码 `opArg` 中的 E5M2 系数并填入 `scalar2`。',
    },
)

_anon_u64_val(
    386,
    'reduce_kernel.h:638',
    '[[FuncPreMulSum]]（`__nv_fp8_e5m2` 特化）',
    '__nv_fp8_storage_t',
    '在 `FuncPreMulSum[__nv_fp8_e5m2]` 构造函数中，从 `opArg` 取出 8 位原始存储编码 `__nv_fp8_storage_t` 以供按 E5M2 格式转换。',
)

N[387] = dict(
    expect='Apply_Reduce<FuncPreMulSum<T>, EltPerPack>',
    zh='预乘求和归约转发特化',
    brief='[[Apply_Reduce]] 针对 [[FuncPreMulSum]] 的偏特化：因为缩放已在前处理完成，归约阶段直接零开销转发给 [[FuncSum]]！',
    what=(
        '把“预乘”和“求和”彻底解耦的关键一环：无论数据类型和包宽度是多少，[[FuncPreMulSum]] 在归约阶段都无需重复写一遍各架构 SIMD 代码，'
        '直接调用 `Apply_Reduce[FuncSum[T], EltPerPack]::reduce(...)`，自动白嫖所有 `FuncSum` 的 SWAR、`half2`/`bf162`/`fp8x2` 极致优化！'
    ),
    life='在 `FuncPreMulSum` 核函数的归约计算阶段被编译期内联转发。',
    m={
        'sizeof': '（对应源码静态函数 `reduce`）把任意 `EltPerPack` 宽度的 `FuncPreMulSum` 归约直接委托给等宽 [[FuncSum]] 执行。',
    },
)

_preop_premul(
    388, 'Apply_PreOp<FuncPreMulSum<T>, 1>', 'T（整数/float/double）', 1,
    '单个标量元素 `T`',
    '通用标量路径，直接计算 `fromPack(a) * fn.scalar`，服务所有整数类型以及 `float`、`double`。',
)
_preop_premul(
    389, 'Apply_PreOp<FuncPreMulSum<half>, 1>', 'half', 1,
    '单个 FP16 元素',
    'SM53+（非 SM61）直接调用 `__hmul(val, fn.scalar.x)`；老架构先转 `float` 与 `fn.scalar` 相乘再转回 `half`。',
)
_preop_premul(
    390, 'Apply_PreOp<FuncPreMulSum<half>, 2>', 'half', 2,
    '一对 FP16 元素（`half2`）',
    '仅在 SM53+ 且非 SM61 启用，一条 `__hmul2(fromPack(a), fn.scalar)` 指令同时完成 2 个 FP16 的预乘，吞吐翻倍！',
)
_preop_premul(
    391, 'Apply_PreOp<FuncPreMulSum<__nv_bfloat16>, 1>', '__nv_bfloat16', 1,
    '单个 BF16 元素',
    'SM80+ 调用原生 `__hmul(val, fn.scalar.x)`；SM80 以下先升到 `float` 相乘再经 `__float2bfloat16` 转回。',
)
_preop_premul(
    392, 'Apply_PreOp<FuncPreMulSum<__nv_bfloat16>, 2>', '__nv_bfloat16', 2,
    '一对 BF16 元素（`__nv_bfloat162`）',
    '仅在 SM80+ 启用，直接调用 `__hmul2(fromPack(a), fn.scalar)` 实现 2 路 BF16 硬件并行预乘。',
)
_preop_premul(
    393, 'Apply_PreOp<FuncPreMulSum<__nv_fp8_e4m3>, 1>', '__nv_fp8_e4m3', 1,
    '单个 FP8 E4M3 元素',
    '仅在 SM90+ 启用，先升格为 `__half` 与预转好的 `fn.scalar2.x` 做 `__hmul`，再转换回 `__nv_fp8_e4m3`。',
)
_preop_premul(
    394, 'Apply_PreOp<FuncPreMulSum<__nv_fp8_e4m3>, 2>', '__nv_fp8_e4m3', 2,
    '一对 FP8 E4M3 元素（`__nv_fp8x2_e4m3`）',
    '仅在 SM90+ 启用，把 2 字节输入直接转为 `__half2` 与 `fn.scalar2` 做一次 `__hmul2`，再压回 `__nv_fp8x2_e4m3`。',
)
_preop_premul(
    395, 'Apply_PreOp<FuncPreMulSum<__nv_fp8_e5m2>, 1>', '__nv_fp8_e5m2', 1,
    '单个 FP8 E5M2 元素',
    '仅在 SM90+ 启用，先升格为 `__half` 与 `fn.scalar2.x` 做 `__hmul`，再转换回 `__nv_fp8_e5m2`。',
)
_preop_premul(
    396, 'Apply_PreOp<FuncPreMulSum<__nv_fp8_e5m2>, 2>', '__nv_fp8_e5m2', 2,
    '一对 FP8 E5M2 元素（`__nv_fp8x2_e5m2`）',
    '仅在 SM90+ 启用，把 2 字节输入转为 `__half2` 与 `fn.scalar2` 做 `__hmul2` 双路乘法后转回 `__nv_fp8x2_e5m2`。',
)

N[397] = dict(
    expect='RedOpArg<FuncSumPostDiv<T>>',
    zh='整数均值后除参数装载特化',
    brief='[[RedOpArg]] 针对 [[FuncSumPostDiv]] 的偏特化：直接把 `ptr` 指向的 64 位整数参数（内含除数与有符号标志）读出。',
    what='与 `FuncPreMulSum` 按元素宽度 `T` 读取不同，`FuncSumPostDiv` 的参数始终是一个统一编码的 64 位整数（低 1 位为 `isSigned`，高 31 位为 `divisor`），因此 `loadArg()` 直接返回 `*(uint64_t*)ptr`。',
    life='在整数 `ncclAvg` 核函数初始化阶段被调用。',
    m={
        'ArgUsed': '静态编译期常量（`true`），指示 [[FuncSumPostDiv]] 必须加载除数与符号标志参数。',
        'loadArg': '静态设备函数（`uint64_t loadArg(void *ptr)`），直接按 `uint64_t*` 解引用 `ptr` 返回编码好的除数参数。',
    },
)

N[398] = dict(
    expect='FuncSumPostDiv',
    zh='整数求和后除（ncclAvg）仿函数',
    key=True,
    brief='专用于整数类型 `ncclAvg` 的复合归约仿函数：先全精度求和，最后通过“乘法倒数近似 + 至多加 1 修正”把昂贵的 GPU 整数除法化为极速高位乘法！',
    what=(
        '初学者常好奇：为什么浮点 `ncclAvg` 用 [[FuncPreMulSum]]（先乘 `1/N` 再求和），而整数 `ncclAvg` 要专门造一个 `FuncSumPostDiv`（先求和再除以 `N`）？\n'
        '答案很直观：整数根本没法表示 `1/N`（例如 8 张卡时整数 `1/8 == 0`，先乘就全变 0 了！）所以整数平均必须先把各卡数值加完，最后在写回输出前统一除以总卡数 `divisor`。\n\n'
        '但 GPU 的整数除法指令极其缓慢（几十个时钟周期）！NCCL 在这里用了经典的 **乘法倒数除法（Barrett / Reciprocal Multiplication）** 优化：\n'
        '1. **构造期一次性求倒数**：`recip = UintType(-1) / divisor`（每条线程只算一次，不在热循环里做除法！）；\n'
        '2. **取绝对值防符号坑**：若 `isSigned` 且最高位为 1，用 `T(-x)` 取绝对值（源码特别注释：必须写 `T(-x)` 先取负再截断回 `T`，绝不能写 `-T(x)`，否则 `uint8_t` 隐式整型提升到 32 位会把 `-0xff` 错算成 `0xffffff01` 而不是 `1`！）；\n'
        '3. **高位乘法求近似商**：调用 `__umulhi(xabs, recip)`（32 位）或 `__umul64hi(xabs, recip)`（64 位）几拍算出商 `q`；\n'
        '4. **精准误差修正**：由于 `recip` 向下取整，`q` 最多偏小 1，用 `if (xabs - q * divisor >= divisor) q += 1` 一步修成 100% 精确整数商，最后按 `xneg` 还原正负号！\n\n'
        '注意：`static_assert(T(0) 小于 T(-1))` 要求模板参数 `T` 始终传入对应的**无符号**整数类型（`uint8_t`/`uint32_t`/`uint64_t`），是否有符号由 `isSigned` 位在运行时控制——这样又能把有符号和无符号的整数 `ncclAvg` 核函数合并成一套代码，省掉一半编译体积！'
    ),
    life='在整数类型 `ncclAvg` 核函数启动时构造一次，于归约最后阶段被 [[Apply_PostOp]] 反复调用 `divide()`。',
    analogy='就像收银员要给 1000 件商品全部除以 7：与其每件都拿计算器苦算除法，不如开头先算一次“倒数倍率”（`recip`），后面每件直接做乘法再检查一下余数够不够补 1，快了整整一个数量级！',
    m={
        'EltType': '公开元素类型别名（`using EltType = T`，始终为无符号整型如 `uint8_t`/`uint32_t`/`uint64_t`）。',
        'UintType': '计算倒数乘法所用的宽无符号整型别名：当 `T` 为 8 字节时取 `uint64_t`，否则统一提升为 `uint32_t`（对应 `__umul64hi` 或 `__umulhi`）。',
        'divisor': '31 位无符号位域（`uint32_t : 31`），保存平均归约的除数（通常即通信域总 Rank 数 `nRanks`），取自 `opArg >> 1`。',
        'isSigned': '1 位无符号位域（`uint32_t : 1`），标记用户原始数据类型是否为有符号整数（`1` 有符号，`0` 无符号），取自 `opArg & 1`。',
        'recip': '预先算好的定点倒数近似值（`UintType(-1) / divisor`），让热循环里的 `divide()` 彻底摆脱慢速硬件整数除法。',
        'FuncSumPostDiv': '设备端内联构造函数（`FuncSumPostDiv(uint64_t opArg = 0)`），解出 `isSigned` 与 `divisor`，并一次性预计算 `recip`。',
        'divide': '设备端内联快速除法函数（`T divide(T x)`），结合 `isSigned` 取绝对值、用 `__umulhi`/`__umul64hi` 乘以 `recip` 求商并做至多加 1 的余数修正，最后还原符号。',
    },
)

N[399] = dict(
    expect='Apply_Reduce<FuncSumPostDiv<T>, EltPerPack>',
    zh='整数均值归约转发特化',
    brief='[[Apply_Reduce]] 针对 [[FuncSumPostDiv]] 的偏特化：继承并直接转发给 [[FuncSum]]，复用全部求和 SIMD 优化。',
    what='与 `FuncPreMulSum` 一样，整数 `ncclAvg` 在中间累加阶段就是纯粹的整数求和，因此直接转发给 [[FuncSum]]（连 4 字节 `uint8_t` SWAR 都能直接复用！），把除法推迟到最后一步 `Apply_PostOp`。',
    life='在整数 `ncclAvg` 归约中间阶段内联转发。',
    m={
        'sizeof': '（对应源码静态函数 `reduce`）委托给 `Apply_Reduce[FuncSum[T], EltPerPack]::reduce(...)` 完成全精度整数求和。',
    },
)

N[400] = dict(
    expect='Apply_PostOp<FuncSumPostDiv<T>, 1>',
    zh='整数均值后除后处理特化',
    brief='[[Apply_PostOp]] 针对 [[FuncSumPostDiv]] 的单元素特化：将 `IsIdentity` 设为 `false`，对每个归约完毕的整数元素调用 `fn.divide()` 完成平均！',
    what=(
        '这是全仓库目前唯一把 [[Apply_PostOp]] 的 `IsIdentity` 打开（设为 `false`）的特化！'
        '外层 [[Apply_PostOp]] 在编译期检测到 `IsIdentity == false` 后，自动将 16 字节结果包逐级二分到单元素，并调用本特化逐个除以 `divisor`，最终写回用户输出显存。'
    ),
    life='在整数 `ncclAvg` 的最终输出写入阶段被 `applyPostOp()` 展开调用。',
    m={
        'IsIdentity': '静态编译期常量（`false`），激活整条 [[Apply_PostOp]] 后处理管线。',
        'sizeof': '（对应源码静态函数 `postOp`）解包为类型 `T`，调用 `fn.divide()` 完成快速倒数除法并重新打包返回。',
    },
)


# ==============================================================================
# 第七部分：Hopper/Blackwell NVSwitch 硬件多播归约 Apply_LoadMultimem（reduce_kernel.h:858-1023，13 个类型）
# ==============================================================================

N[407] = dict(
    expect='Apply_LoadMultimem<FuncSum<T>, PackSize>',
    zh='NVLS 硬件多播求和加载宏模板（标量/原生宽度）',
    brief='`DEFINE_Apply_LoadMultimem_sum` 宏模板，发出单条 `multimem.ld_reduce.relaxed.sys.global.add` PTX 指令，由 NVSwitch 芯片直接完成跨卡求和并返回 4/8 字节结果。',
    what=(
        '在 Hopper（SM90）及以上配合 NVSwitch（NVLS，受 [[env:NCCL_NVLS_ENABLE]] 控制）的机器上，多张 GPU 会把各自的显存映射到同一个多播虚拟地址（Multicast VA）。'
        '当 GPU 线程对这个多播地址 `addr` 执行本特化的 `load()` 时，**NVSwitch 硬件会自动从所有参与 GPU 拉取同一偏移的数据、在交换机芯片里做完加法归约，再把求和结果直接送进当前 GPU 寄存器**！\n\n'
        '本宏模板负责生成 4 字节与 8 字节单槽多播求和特化：`uint32_t`（`u32`）、`int32_t`（`s32`）、`uint64_t`（`u64`）、`int64_t`（`u64`）、`float`（`f32`）、`double`（`f64`）。'
    ),
    life='在 SM90+ 且 CUDA 12.1+ 环境下由宏展开，供 C07 NVLS [[Primitives]] 的 `reduceCopy` 直接发起硬件多播求和读。',
    m={
        'load': '静态设备函数（`BytePack[PackSize] load(FuncSum[T] fn, uintptr_t addr)`），执行内联 PTX `multimem.ld_reduce.relaxed.sys.global.add` 指令并将结果装入 [[BytePack]] 返回。',
    },
)

N[408] = dict(
    expect='Apply_LoadMultimem<FuncMinMax<T>, PackSize>',
    zh='NVLS 硬件多播 MinMax 加载宏模板（标量/原生宽度）',
    brief='`DEFINE_Apply_LoadMultimem_minmax` 宏模板，根据 `fn.isMinNotMax` 发出 `multimem.ld_reduce.*.min` 或 `.max` PTX 指令，由 NVSwitch 完成跨卡最值归约。',
    what=(
        '与求和版对称，负责生成 32 位和 64 位整数（`uint32_t`/`int32_t`/`uint64_t`/`int64_t`）的单槽多播最值加载特化。'
        '注意这里直接使用 [[FuncMinMax.isMinNotMax]] 分支选择 `.min` 或 `.max` 硬件指令，而不使用软件异或掩码（因为交换机硬件直接认识有符号/无符号 `s32`/`u32`/`s64`/`u64`）。'
    ),
    life='在 SM90+ 且 CUDA 12.1+ 环境下由宏展开，支撑 NVLS 路径下的整数 Min/Max 集合通信。',
    m={
        'load': '静态设备函数（`BytePack[PackSize] load(FuncMinMax[T] fn, uintptr_t addr)`），依据 `fn.isMinNotMax` 执行硬件多播 `min` 或 `max` 归约读。',
    },
)

N[409] = dict(
    expect='Apply_LoadMultimem<FuncSum<T>, 4*(VecEltSize)>',
    zh='NVLS 硬件多播求和 `.v4` 16 字节向量宏模板',
    key=True,
    brief='`DEFINE_Apply_LoadMultimem_sum_v4` 宏模板：一条 `.v4` 向量多播指令同时从 NVSwitch 拉回 4 个 32 位向量槽（共 16 字节），跑满 NVLink 4/5 极限带宽！',
    what=(
        '为了把 128 位（16 字节）向量访存的红利延续到 NVSwitch 多播归约上，PTX 提供了 `.v4` 宽向量变体：一条 `multimem.ld_reduce.relaxed.sys.global.add[.acc::f32/.acc::f16].v4.{ptx_ty}` 指令同时返回 4 个 32 位寄存器（16 字节）！\n\n'
        'NCCL 用本宏在 SM90+ 上展开了 4 组最关键的 AI 训练数据类型：\n'
        '- `float`：`v4.f32`（一次 4 个 FP32）；\n'
        '- `half`：`v4.f16x2`（一次 8 个 FP16，CUDA 12.2+ 自动附加 `.acc::f32` 提高累加精度！）；\n'
        '- `__nv_bfloat16`：`v4.bf16x2`（一次 8 个 BF16，同样支持 `.acc::f32`）；\n'
        '- FP8 `e4m3`/`e5m2`（Blackwell SM100/101/120/121 专属）：`v4.e4m3x4` / `v4.e5m2x4`（一次 16 个 FP8，附加 `.acc::f16`）！'
    ),
    life='在 NVLS 16 字节对齐主循环中被 [[Primitives]] 高频调用，是 Hopper/Blackwell 节点内 AllReduce 飙出极限带宽的终极功臣。',
    m={
        'PackSize': '静态编译期常量（`4 * VecEltSize`，固定为 16 字节），标明该 `.v4` 多播向量加载的总字节宽度。',
        'load': '静态设备函数（`BytePack[PackSize] load(FuncSum[T] fn, uintptr_t addr)`），借局部匿名联合体把 `.v4` 返回的 4 个向量槽原址拼成 16 字节 [[BytePack]]。',
    },
)

N[410] = dict(
    expect='匿名联合体@reduce_kernel.h:896',
    zh='Multimem .v4 求和四槽拼包联合体',
    brief='`Apply_LoadMultimem[FuncSum[T], 4*(VecEltSize)]` 的 `load()` 内部匿名联合体，把 `.v4` 指令写出的 4 个独立寄存器槽合并为 16 字节 [[BytePack]]。',
    what='内联汇编 `multimem.ld_reduce.*.add.v4` 需要 4 个独立的输出操作数（`%0,%1,%2,%3`）。本匿名联合体把 `elts[0..3]` 与 16 字节 `ans` 重叠在一起，汇编填完 4 个寄存器后直接 `return ans`，零拷贝开销。',
    life='在 `.v4` 多播求和加载函数中作为局部寄存器别名存在。',
    m={
        'ans': '合并后的整包视图（16 字节 [[BytePack]]），直接作为 `load()` 返回值。',
        'elts': '4 个子向量槽数组（每槽 `VecEltSize` 字节，通常为 4 字节 [[BytePack]]），其 `.native` 分别绑定内联 PTX 的 `%0..%3` 输出寄存器。',
    },
)

N[411] = dict(
    expect='Apply_LoadMultimem<FuncMinMax<T>, 4*(VecEltSize)>',
    zh='NVLS 硬件多播 MinMax `.v4` 16 字节向量宏模板',
    brief='`DEFINE_Apply_LoadMultimem_minmax_v4` 宏模板：一条 `.v4` 多播指令同时从 NVSwitch 拉回 16 字节的半精度/FP8 跨卡最值结果！',
    what=(
        '与 `.v4` 求和版对称，根据 `fn.isMinNotMax` 发出 `multimem.ld_reduce.relaxed.sys.global.{min,max}.v4.{ptx_ty}`，'
        '为 `half`（`f16x2`×4）、`__nv_bfloat16`（`bf16x2`×4）以及 Blackwell 上的 FP8 `e4m3`/`e5m2`（`e4m3x4`/`e5m2x4`×4）提供 16 字节超宽 NVSwitch 硬件最值归约！'
    ),
    life='在 SM90+ NVLS 16 字节对齐主循环执行 FP16/BF16/FP8 Min/Max 时被调用。',
    m={
        'PackSize': '静态编译期常量（`4 * VecEltSize`，固定为 16 字节）。',
        'load': '静态设备函数（`BytePack[PackSize] load(FuncMinMax[T] fn, uintptr_t addr)`），按 `isMinNotMax` 发出 `.v4` 硬件多播 `min` 或 `max` 指令。',
    },
)

N[412] = dict(
    expect='匿名联合体@reduce_kernel.h:911',
    zh='Multimem .v4 MinMax 四槽拼包联合体',
    brief='`Apply_LoadMultimem[FuncMinMax[T], 4*(VecEltSize)]` 的 `load()` 内部匿名联合体，把 `.v4` 最值指令返回的 4 个向量槽无拷贝合并成 16 字节 [[BytePack]]。',
    what='与 `N[410]` 作用完全一致，为 `.v4` `min`/`max` 内联汇编提供 4 个寄存器输出槽 `elts[0..3]` 并以 16 字节 `ans` 整体返回。',
    life='在 `.v4` 多播最值加载函数中作为局部寄存器别名存在。',
    m={
        'ans': '合并后的 16 字节 [[BytePack]] 返回值视图。',
        'elts': '4 个子向量槽数组，其 `.native` 分别绑定 `.v4` `min`/`max` 汇编的 `%0..%3` 输出寄存器。',
    },
)

N[413] = dict(
    expect='Apply_LoadMultimem<FuncSum<T>, sizeof(T)>',
    zh='NVLS 硬件多播求和子字提取宏模板（尾端单元素）',
    brief='`DEFINE_Apply_LoadMultimem_sum_v4_and_xparts` 宏的后半部分：处理 2 字节（FP16/BF16）或 1 字节（FP8）单元素多播求和——向下 4 字节对齐读回整个向量词再抽取目标槽！',
    what=(
        '这里藏着一个非常实用的硬件适配细节：NVSwitch 的 `multimem.ld_reduce` 指令对 FP16/BF16 最小只支持 4 字节的 `f16x2`/`bf16x2`，对 FP8 最小只支持 4 字节的 `e4m3x4`/`e5m2x4`——**硬件根本没有单元素 2 字节或 1 字节的多播求和指令**！\n\n'
        '那数据块头尾零头只剩 1 个 `half` 或 1 个 FP8 怎么办？本特化巧妙化解：\n'
        '1. 把地址 `addr` 按 `addr & -uintptr_t(VecEltSize)` 向下 4 字节对齐；\n'
        '2. 发一条 4 字节 `multimem.ld_reduce.*.add.{f16x2,bf16x2,e4m3x4,e5m2x4}` 把周围的 2 个或 4 个元素一起多播归约进 `tmp`；\n'
        '3. 按原始地址偏移 `(addr / sizeof(T)) % (VecEltSize / sizeof(T))` 从同址数组 `elts[]` 中精准取出目标那 1 个元素返回！'
    ),
    life='在 NVLS 拷贝处理非 16 字节对齐的头尾零头元素时被调用。',
    m={
        'sizeof': '（对应宏内静态函数 `load`，因返回类型含 `BytePack[sizeof(T)]` 而被索引为此键）向下对齐发起 4 字节硬件多播求和读，再抽取并返回单个目标元素字节包。',
    },
)

N[414] = dict(
    expect='匿名联合体@reduce_kernel.h:936',
    zh='Multimem 子字求和槽位抽取联合体',
    brief='`Apply_LoadMultimem[FuncSum[T], sizeof(T)]` 内部匿名联合体，将 4 字节对齐读回的多播结果 `tmp` 切分为若干单元素槽 `elts[]` 以便按偏移提取。',
    what='让单元素求和加载函数能零开销地把 4 字节 `f16x2`/`bf16x2`/`e4m3x4` 寄存器结果切片成 2 个 2 字节或 4 个 1 字节子包并下标取出。',
    life='仅在单元素子字多播求和加载函数执行期间驻留于 1 个 32 位寄存器。',
    m={
        'tmp': '对齐后的硬件向量槽视图（4 字节 [[BytePack]]），直接接收 32 位 `multimem.ld_reduce.add` 指令输出。',
        'elts': '按单个元素宽度切分的 [[BytePack]] 数组（FP16/BF16 为 2 槽，FP8 为 4 槽），供函数按地址余数下标精准取出目标元素。',
    },
)

N[415] = dict(
    expect='Apply_LoadMultimem<FuncMinMax<T>, sizeof(T)>',
    zh='NVLS 硬件多播 MinMax 子字提取宏模板（尾端单元素）',
    brief='`DEFINE_Apply_LoadMultimem_minmax_v4_and_xparts` 宏的后半部分：通过向下 4 字节对齐发起 `f16x2`/`bf16x2`/`e4m3x4` 多播最值读，再抽取单个目标元素。',
    what='与求和子字提取版（`N[413]`）机制完全一致，解决 NVSwitch 硬件没有单元素 FP16/BF16/FP8 `min`/`max` 指令的问题，确保头尾零头元素也能无缝走硬件多播归约。',
    life='在 NVLS 路径处理 FP16/BF16/FP8 头尾零头元素的 Min/Max 时被调用。',
    m={
        'sizeof': '（对应宏内静态函数 `load`）按 `fn.isMinNotMax` 向下 4 字节对齐执行硬件多播 `min` 或 `max` 读，并抽取返回单个目标元素字节包。',
    },
)

N[416] = dict(
    expect='匿名联合体@reduce_kernel.h:948',
    zh='Multimem 子字 MinMax 槽位抽取联合体',
    brief='`Apply_LoadMultimem[FuncMinMax[T], sizeof(T)]` 内部匿名联合体，把 4 字节多播最值结果 `tmp` 切片为单元素数组 `elts[]` 以便按偏移提取。',
    what='与 `N[414]` 完全对称，服务于 FP16/BF16/FP8 单元素多播 `min`/`max` 的寄存器内切片提取。',
    life='仅在单元素子字多播最值加载函数执行期间驻留于 1 个 32 位寄存器。',
    m={
        'tmp': '对齐后的 4 字节硬件向量槽视图，接收 `multimem.ld_reduce.{min,max}` 指令输出。',
        'elts': '单元素粒度的 [[BytePack]] 数组视图，按地址偏移抽出所需的一个元素返回。',
    },
)

N[401] = dict(
    expect='Apply_LoadMultimem',
    zh='Multimem 多播加载默认兜底主模板',
    brief='所有未特化的（不支持硬件多播归约的）`Fn` × `BytePerPack` 组合的兜底主模板：内部直接触发 `__trap()` 中断，防止误用生成静默错误！',
    what=(
        '并不是所有数据类型、归约算子和字节宽度都支持 NVSwitch 硬件多播指令（例如 `FuncProd`、或旧架构 SM80、或非对齐的奇数包宽）。'
        '上层 [[Primitives]] 应当先查 [[LoadMultimem_BigPackSize]]，只在 `BigPackSize != 0` 且宽度合法时才调用 `applyLoadMultimem()`。\n\n'
        '如果不慎走到了未特化的组合，本主模板作为编译期兜底存在，并在运行时主动执行 `__trap()` 立刻让 CUDA 核函数报错中止，绝不悄无声息地返回垃圾全零数据！'
    ),
    life='仅作为编译期合法性兜底模板，在正确逻辑下永远不会被实际执行到。',
    m={
        'load': '静态设备函数（`BytePack[BytePerPack] load(Fn fn, uintptr_t addr)`），调用 `__trap()` 主动触发硬件陷阱并返回空包。',
    },
)

N[402] = dict(
    expect='LoadMultimem_BigPackSize',
    zh='NVLS 多播归约支持能力与最大包宽策略（SM90+）',
    key=True,
    brief='Hopper/Blackwell（SM90+ 且 CUDA 12.1+）下的编译期能力查询表：根据归约算子与数据类型，决定能否走 NVSwitch `multimem.ld_reduce` 以及单次大包宽度（16 字节 / `sizeof(T)` / 0）。',
    what=(
        '在 C07 [[Primitives]] 的 `reduceCopy` 中，NVLS 路径需要知道“当前这个集合通信的 `RedFn` 和数据类型 `T`，硬件交换机到底支不支持直接 `multimem.ld_reduce`？一次最多能拉几字节？”'
        '本结构体在编译期用 4 个条件一次算清（`reduce_kernel.h:971-985`）：\n\n'
        '1. **小于 8 字节的浮点求和**（FP8 / FP16 / BF16 / FP32 的 Sum / PreMulSum / SumPostDiv）→ **`BigPackSize = 16`**（走 `.v4` 16 字节超宽向量多播！）；\n'
        '2. **8 字节浮点求和**（`double`）→ **`BigPackSize = 8`**（单元素 `f64` 多播）；\n'
        '3. **2 字节浮点 MinMax**（FP16 / BF16 的 MinMax）→ **`BigPackSize = 16`**（走 `.v4.f16x2` / `.v4.bf16x2` 16 字节多播！）；\n'
        '4. **4 字节及以上的整数 Sum 或 MinMax**（`int32`/`uint32`/`int64`/`uint64`）→ **`BigPackSize = sizeof(T)`**（4 或 8 字节多播）；\n'
        '5. **其余所有组合**（如 `FuncProd`、`int8`/`uint8`、FP32/FP64 MinMax 等）→ **`BigPackSize = 0`**（不支持多播归约读，回退到常规路径）。\n\n'
        '注意：本卡片对应 `#if __CUDA_ARCH__ >= 900 && CUDART_VERSION >= 12010` 分支；老架构或旧版 CUDA 会命中下一张卡片（`N[403]`），直接返回 `0`。'
    ),
    life='纯编译期策略表，被 C07 [[Primitives]]（`prims_simple.h`）在编译 NVLS `reduceCopy` 路径时静态求值。',
    m={
        'T': '从归约仿函数萃取出的单个元素类型别名（`using T = typename Fn::EltType`）。',
        'IsSum': '静态编译期布尔常量：判断 `Fn` 是否属于求和家族（[[FuncSum]]、[[FuncPreMulSum]] 或 [[FuncSumPostDiv]]）。',
        'IsMinMax': '静态编译期布尔常量：判断 `Fn` 是否为 [[FuncMinMax]]。',
        'IsFloat': '静态编译期布尔常量：通过 [[IsFloatingPoint]] 判断 `T` 是否为浮点类型（含 CUDA FP16/BF16/FP8）。',
        'BigPackSize': '静态编译期整数常量（`16`、`sizeof(T)` 或 `0`）：非 0 表示硬件支持 `multimem.ld_reduce` 且给出大包循环步宽与单元素步宽；为 `0` 表示不支持硬件多播归约。',
    },
)

N[403] = dict(
    expect='LoadMultimem_BigPackSize',
    zh='NVLS 多播归约能力策略（SM90 以下回退版）',
    brief='`LoadMultimem_BigPackSize` 在非 SM90+ 或 CUDA 12.1 以下环境时的编译期回退定义：无条件将 `BigPackSize` 设为 `0`。',
    what=(
        '当目标 GPU 架构低于 Hopper（`__CUDA_ARCH__` 小于 900，如 Volta/Turing/Ampere）或 CUDA Toolkit 低于 12.1 时，硬件和 PTX 均不支持 `multimem.ld_reduce` 指令。'
        '本回退分支直接把 `BigPackSize` 恒定设为 `0`，让 C07 [[Primitives]] 在编译期干净利落地裁掉所有 NVLS 硬件多播归约代码分支，确保在老卡上零报错编译。'
    ),
    life='SM90 以下架构的纯编译期回退开关。',
    m={
        'BigPackSize': '静态编译期整数常量，固定为 `0`，表示当前架构不支持 `multimem.ld_reduce` 硬件多播归约。',
    },
)
