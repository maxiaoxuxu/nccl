# -*- coding: utf-8 -*-
"""b05_device_shared：第 5 章（Host 与 GPU 共享的核心数据结构：comm.h 的 ncclChannel + device.h 全部 24 个类型）。
严格对照 NCCL 2.28.9 源码（src/include/comm.h、src/include/device.h、src/channel.cc、
src/init.cc、src/enqueue.cc、src/graph/connect.cc、src/device/common.h、src/transport/profiler.cc 等）核实编写。"""

CHAPTER_INTRO = {
    'C05': (
        '这一章是整本手册**最关键的“桥梁章节”**：它收录了所有**由 CPU（Host）侧填写、交到 GPU（Device）侧 kernel 消费**的核心数据结构（`src/include/comm.h` 中的 [[ncclChannel]] 和 `src/include/device.h` 的全部 24 个类型）。\n\n'
        '读懂这一章，你就打通了 NCCL 从“用户调 API”到“GPU 上千个线程跑起来”的完整数据流转链路：\n'
        '1. **建连期：从 Host 完整档案“瘦身”下发到 GPU 显存**\n'
        '   - CPU 手里的 [[ncclComm]] 太庞大，GPU kernel 根本不需要里面的内存池、插件表和拓扑树；因此 `devCommSetup()`（`src/init.cc:498`）把它精简成 [[ncclKernelComm]]，并与 64 条设备侧通道 [[ncclDevChannel]] 打包在连续的 [[ncclKernelCommAndChannels]] 里一次性拷到 GPU 显存。\n'
        '   - 同理，每条通道在 Host 侧是 [[ncclChannel]]，对每个对端维护 [[ncclChannelPeer]] → [[ncclConnector]]（含 Proxy 指针、传输层私有资源）；下发到 GPU 显存时剥离掉所有 CPU 专属字段，变成极简的 [[ncclDevChannelPeer]] → [[ncclConnInfo]]（只留 `buffs`、`head`/`tail`、`step`、`connFifo` 等 GPU 收发必需参数）。\n'
        '   - 每条通道里还嵌着各种算法的**邻居路线图**：环 [[ncclRing]]、树 [[ncclTree]]、CollNet 直连 [[ncclDirect]]、NVLink Sharp [[ncclNvls]]——Host 搜图填好后原样抄进 [[ncclDevChannel]]。\n'
        '2. **发射期：CPU 打包工作单 → GPU 每个线程块（CTA）各领各的活**\n'
        '   - 每次调用集合通信或 P2P 时，`src/enqueue.cc` 把 Host 任务翻译成紧凑的设备工作单：集合通信 [[ncclDevWorkColl]]（带 NVLS 零拷贝缓冲表时用扩展版 [[ncclDevWorkCollReg]]）、点对点 [[ncclDevWorkP2p]]，用 [[ncclDevWorkType]] 区分种类；归约运算则由 `hostToDevRedOp()` 翻译成 [[ncclDevRedOpFull]]（内置 [[ncclDevRedOp_t]] + 标量/掩码）。\n'
        '   - 按大小与是否被 CUDA Graph 捕获，工作单存放在三种位置之一（[[ncclDevWorkStorageType]]）：直接内联进 4 KB kernel 参数（`Args`）、放进环形 `workFifoBuf`（`Fifo`）或放进持久化显存池（`Persistent`）。\n'
        '   - 最后，CPU 把所有通道的批次索引 [[ncclDevWorkBatch]] 紧贴着参数头 [[ncclDevKernelArgs]] 装入固定容器 [[ncclDevKernelArgsStorage]]（4 KB），通过 CUDA 发射给 GPU。\n'
        '3. **执行期：GPU 消费工作、协议传输与剖析回传**\n'
        '   - GPU 上每个线程块对应一条通道：通过 `blockIdx.x` 找到自己的 [[ncclDevChannel]] 和首个 [[ncclDevWorkBatch]]，顺着 `nextJump` 和 `offsetBitset` 逐个取出工作单；再通过 [[ncclConnInfo]] 的 `head`/`tail` 与 LL（[[ncclLLFifoLine]]）/LL128/Simple 协议完成零锁流水线收发；若开启 Profiler，GPU 顺手把每步的起止时间戳写进锁页内存里的 [[ncclDevProfiler]]，供 CPU Proxy 线程回读上报。\n\n'
        '**建议阅读顺序：** [[ncclChannel]] / [[ncclDevChannel]] → [[ncclRing]] / [[ncclTree]] / [[ncclDirect]] / [[ncclNvls]] → [[ncclChannelPeer]] / [[ncclConnector]] / [[ncclConnInfo]] → [[ncclKernelComm]] / [[ncclDevKernelArgs]] / [[ncclDevWorkBatch]] → [[ncclDevWorkColl]] / [[ncclDevWorkP2p]] → 其余枚举与辅助结构。'
    ),
}

COMMON = {}

N = {}

# ==============================================================================
# 1. Host 侧通道与路线图（ncclChannel + Ring / Tree / Direct / NVLS）
# ==============================================================================

N[517] = dict(
    expect='ncclChannel',
    zh='Host 侧单条通信通道',
    key=True,
    brief='通信器里一条并行“数据传送带”在 CPU（Host）侧的全部状态：包含对端连接数组和 Ring / Tree / CollNet / NVLS 路线图。',
    what=(
        '为了让多块 GPU 之间的 NVLink、PCIe 和多张网卡带宽全部跑满，NCCL 会把一次大消息通信切成多份，交给多条并行的**通道（Channel）**同时搬运——在 GPU 上，**通常 1 条通道对应 1 个 CUDA 线程块（CTA）**。\n\n'
        '[[ncclComm.channels]] 是一个长度为 `MAXCHANNELS`（64）的 `ncclChannel` 数组。每条通道里装了两类核心信息：\n'
        '1. **对端连接表（`peers` / `devPeers` / `devPeersHostPtr`）**：注意 `src/channel.cc:18` 算出的总槽位数是 **`nPeers = nRanks + 1 + localRanks`**！'
        '前 `nRanks` 格对应真实通信器 rank（指向父子可共享的 [[ncclSharedResources.peers]]）；第 `nRanks` 格（多出来的那 1 格）留给 **CollNet 虚拟对端**（`collnetPeers`）；最后 `localRanks` 格留给 **NVLS 虚拟对端**（`nvlsPeers`）。\n'
        '2. **各算法拓扑路线图**：同一个通道同时存好自己在 Ring（[[ncclRing]]）、Tree（[[ncclTree]]）、CollNet Chain（[[ncclTree]]）、CollNet Direct（[[ncclDirect]]）和 NVLS（[[ncclNvls]]）里的上下游邻居。\n\n'
        '初始化收尾时，`devCommSetup()`（`src/init.cc:578-588`）会把这条通道里 GPU 真正需要的部分（`devPeers` 和各路线图）拷贝到显存里的设备侧精简版 [[ncclDevChannel]]。'
    ),
    life='作为 [[ncclComm.channels]] 的内嵌元素随通信器创建（`id` 初始为 `-1`）；在 `initChannel()`、`initNvlsChannel()`、`initCollnetChannel()`（`src/channel.cc`）中按需分配连接表与设备镜像；通信器销毁时由 `freeChannel()` 递减各对端引用计数并释放。',
    analogy='如果通信器是一座大型物流分拣中心，每条 `ncclChannel` 就是其中一条独立流水线：上面贴着“走环形路线下一站发给谁、走树形路线汇报给谁”的路线牌，还连着通往每家网点的专属装卸口（`peers`）。',
    sections={
        'peers': '① 对端连接指针表（Host 侧与 Device 侧镜像）',
        'ring': '② 五大集合算法的邻居路线图',
        'id': '③ 通道编号与 Work FIFO 记录',
        'collnetPeers': '④ CollNet / NVLS 虚拟对端（支持父子拆分共享）',
    },
    m={
        'peers': (
            '指向 `struct ncclChannelPeer*` 指针数组（位于 `comm->memPermanent` 上，长度 `nRanks + 1 + localRanks`，`src/channel.cc:33`）。'
            '下标 `0 ~ nRanks-1` 指向本通道对各个普通 rank 的 [[ncclChannelPeer]]（实际落在 `sharedRes->peers[id][topParentRanks[r]]` 上以支持父子共享）；下标 `nRanks` 指向 `collnetPeers`；下标 `nRanks+1 ~ nRanks+localRanks` 指向 `nvlsPeers`。'
        ),
        'devPeers': (
            '指向 **GPU 显存**中的 `struct ncclDevChannelPeer*` 二级指针数组（长度同样为 `nRanks + 1 + localRanks`，`src/channel.cc:45`）。'
            'GPU 显存里存放的是每个对端 [[ncclDevChannelPeer]] 的设备地址，供 [[ncclDevChannel.peers]] 直接索引。注意指针数组本身不与父通信器共享（因为子通信器 rank 映射不同），但其指向的每个元素可以共享 `sharedRes->devPeers`。'
        ),
        'devPeersHostPtr': (
            '与 `devPeers` 内容完全相同、但存放在 **CPU 主机堆内存**中的镜像指针数组（`src/channel.cc:47`）。'
            '因为 CPU 不能直接解引用 GPU 显存里的 `devPeers[r]` 来拿到那个设备地址，所以每当主机需要把某个对端的最新 [[ncclConnInfo]] 用 `cudaMemcpyAsync` 同步到显存时，就查 `devPeersHostPtr[r]` 拿到目标 GPU 地址。'
        ),
        'ring': '本通道在 **Ring（环）**算法中的邻居与环序信息（[[ncclRing]]）。注意其中的 `ring.userRanks` 指向 CPU 内存，拷给 GPU 的 [[ncclDevChannel.ring]] 时会被替换成 `devRingUserRanks`（`src/init.cc:581`）。',
        'devRingUserRanks': '指向 **GPU 显存**中的 `int[nRanks]` 数组（`src/channel.cc:55`）：`ring.userRanks` 在设备端的副本，让 GPU kernel 在执行 AllGather / ReduceScatter 等 Ring 算法时直接查出每个环步对应的用户 rank 编号。',
        'tree': '本通道在 **Tree（双二叉树/平衡树）**算法中的深度、父节点与子节点信息（[[ncclTree]]）。',
        'collnetChain': '本通道在 **CollNet Chain（链式集合网络）**算法中的树形上下游连接信息（复用 [[ncclTree]] 结构）。',
        'collnetDirect': '本通道在 **CollNet Direct（直连集合网络）**算法中的 head rank 列表与收发路由信息（[[ncclDirect]]）。',
        'nvls': '本通道在 **NVLS / NVLS Tree（NVLink Sharp）**算法中的多播通道和跨节点树邻居信息（[[ncclNvls]]）。',
        'id': '本通道的编号（`int`，`0` 到 `MAXCHANNELS - 1`；尚未初始化时为 `-1`，`initChannel()` 用 `if (channel->id != -1)` 防止重复初始化，`src/channel.cc:13`）。',
        'workFifoProduced': '源码注释为“最后使用的 work fifo 字节的下一位”（`uint32_t`）。经核实 NCCL 2.28.9 源码，仅在 `initChannel()`（`src/channel.cc:20`）清零为 `0`，当前版本的 Work FIFO 进度追踪已统一迁移至通信器级的 [[ncclComm.workFifoProduced]]。',
        'collnetPeers': '指向本通道的 **CollNet 虚拟对端**（Host 侧 [[ncclChannelPeer]]，共 1 个元素，挂在 `peers[nRanks]` 上，`src/channel.cc:122-141`）。在 `ncclCommSplit` 开启共享时可直接指向父通信器的 `collnetPeers` 并递增 `refCount`。',
        'collnetDevPeers': '`collnetPeers` 在 **GPU 显存**中对应的设备侧副本（[[ncclDevChannelPeer]]，地址填入 `devPeers[nRanks]`）。',
        'nvlsPeers': '指向本通道的 **NVLS 虚拟对端数组**（Host 侧 [[ncclChannelPeer]]，长度 `localRanks`，挂在 `peers[nRanks + 1 + r]` 上，`src/channel.cc:82-102`）。开启共享时可复用父通信器的 `nvlsPeers`。',
        'nvlsDevPeers': '`nvlsPeers` 在 **GPU 显存**中对应的设备侧副本数组（[[ncclDevChannelPeer]]，地址依次填入 `devPeers[nRanks + 1 + r]`）。',
    },
)

N[547] = dict(
    expect='ncclRing',
    zh='Ring（环）路线图',
    key=True,
    brief='描述某条通道上，当前 rank 在 **Ring（环形）集合通信**里的上家、下家以及整圈的 rank 顺序。',
    what=(
        '**Ring 算法**是 NCCL 最经典、在大消息场景下带宽利用率极高的算法：所有 `nRanks` 张卡首尾相连排成一个大环，数据被切成 `nRanks` 份，每张卡只和自己的上家 `prev` 收数据、只向自己的下家 `next` 发数据。\n'
        '- 做 `AllReduce` 时转两圈：第一圈（ReduceScatter）边传边累加，转完一圈每张卡手里凑齐 1 份完整求和结果；第二圈（AllGather）把完整结果沿环传遍所有人。\n\n'
        '为了顺着高速 NVLink 和同机网卡走，NCCL 拓扑搜索排出来的物理环序往往**不是**简单的 `0 -> 1 -> 2 -> 3`，而是被打乱的（比如 `0 -> 3 -> 1 -> 2`）。'
        '但用户期望 `AllGather` 拼出来的输出数组仍按**用户 rank 编号 `0, 1, 2, 3`** 顺序摆放！所以 `ncclRing` 专门带了一张 `userRanks[]` 翻译表。'
    ),
    life='由 `ncclTopoPostset()` / `connectRings()`（`src/graph/connect.cc`）根据拓扑搜索结果填入 `ncclChannel.ring`；`devCommSetup()`（`src/init.cc:580-581`）把结构体抄进 `ncclDevChannel.ring` 并将 `userRanks` 指针换成 GPU 显存上的 `devRingUserRanks`；GPU kernel 在 `src/device/all_reduce.h` 等环算法里直接读取。',
    analogy='8 个人围成一圈传接力棒：每个人只需记住左手边谁递给自己（`prev`）、右手边递给谁（`next`），以及手里拿一张“从我开始顺时针数过去每个人的学号名单”（`userRanks`），这样收完一圈作业就能按学号整齐归档。',
    example='4 张卡排成的物理环是 `0 -> 2 -> 3 -> 1 -> 0`。在 **rank 3** 上：`index = 2`（从环起点 0 数排第 2 位），`userRanks = [3, 1, 0, 2]`（从自己开始沿环走一圈）；于是 `next = userRanks[1] = 1`（发给 1），`prev = userRanks[3] = 2`（从 2 收）。',
    m={
        'prev': '环上我的**上一个邻居（上家）**的全局 rank 编号（`int`，数据从它发给我），等价于 `userRanks[nRanks - 1]` 的快捷字段（单卡时指向自己）。',
        'next': '环上我的**下一个邻居（下家）**的全局 rank 编号（`int`，我把数据发给它），等价于 `userRanks[1]` 的快捷字段。',
        'userRanks': '指向长度为 `nRanks` 的 `int` 数组（Host 侧在 `memPermanent` 上，GPU 侧指向 `devRingUserRanks`）：**从当前 rank 自己出发沿环顺序走一圈，依次经过的全局用户 rank 编号**（`userRanks[0]` 永远是自己，`userRanks[1]` 是 `next`）。GPU kernel 靠它把每个环步对应的数据准确放回用户缓冲的对应 rank 偏移处。',
        'index': '当前 rank 在这条环中从环起点（rank 0 所在位置）算起的**环内序号**（`int`，`0` 到 `nRanks - 1`）。不同通道的环顺序可能不同，因此同一张卡在不同通道上的 `index` 也可能不同。',
    },
)

N[548] = dict(
    expect='ncclTree',
    zh='Tree（树）路线图',
    brief='描述某条通道上，当前 rank 在 **Tree（树形）**或 **CollNet Chain** 算法里的父节点、子节点与所在深度。',
    what=(
        '当集群规模很大（如几百上千张 GPU）且消息较小时，Ring 算法需要绕完一整圈 `nRanks` 跳，延迟随卡数线性增长；'
        '而 **Tree 算法**把所有 GPU 组织成一棵高度只有 `O(log N)` 的双二叉树（Double Binary Tree，两条互补的树同时跑以把带宽跑满）：\n'
        '- **Reduce（上行归约）**：叶子节点把数据发给父节点 `up`，父节点收齐所有孩子 `down[]` 的数据做归约后再继续往上传，直到根节点；\n'
        '- **Broadcast（下行广播）**：根节点把最终结果沿着 `down[]` 自顶向下发回所有子节点。\n\n'
        '此外，**CollNet Chain** 算法（机内排成链、头节点连交换机）在 `ncclChannel.collnetChain` 中也直接复用了这个结构体。'
    ),
    life='由 `src/graph/connect.cc` 建树时填入 `ncclChannel.tree` 和 `ncclChannel.collnetChain`，在 `devCommSetup()` 中拷贝到 [[ncclDevChannel]] 供 `src/device/all_reduce.h` 等 Tree kernel 读取。',
    analogy='就像公司里的层级汇报树：每个员工只需要知道自己汇报给哪位直属上司（`up`）、手下管着哪几位下属（`down[0..2]`），以及自己处于第几级（`depth`）。',
    m={
        'depth': '当前 rank 在这棵树里的**深度/层级**（`int`，根节点为 `0`，往下每层加 1）。',
        'up': '当前 rank 在树中的**父节点 rank 编号**（`int`）。如果自己是根节点（没有父节点），则填 **`-1`**（在 CollNet Chain 里，连向交换机的头节点会指向 `comm->nRanks` 这个 CollNet 虚拟对端）。',
        'down': '长度 `NCCL_MAX_TREE_ARITY`（`3`）的 `int` 数组：存放当前 rank 的**所有子节点 rank 编号**（最多 3 个：跨机二叉树最多 2 个孩子 + 机内链 1 个孩子）。空缺的孩子位置填 **`-1`**。',
    },
)

N[549] = dict(
    expect='ncclDirect',
    zh='CollNet Direct 路线图',
    brief='描述 **CollNet Direct（直连交换机内归约）**算法里，本机各 GPU 与负责连网卡的 head GPU 之间的直连分工关系。',
    what=(
        '**CollNet（如 InfiniBand SHARP）**允许网络交换机硬件直接替我们做跨机归约计算。'
        '在一台 8 卡多网卡服务器上，并不是所有 GPU 都直接和交换机通信，而是选出 `nHeads` 块离网卡最近的 GPU 作为 **head rank（代理头节点）**：\n'
        '- **CollNet Direct** 不在机内串成长链，而是把数据切成 `nHeads` 份，机内每张卡直接经 NVLink 把对应分片发给各个 head（`up[]`），由各 head 并行送进交换机做跨机硬件归约（`out`），再从各 head 直接取回结果（`down[]`）。\n\n'
        '`ncclDirect` 就记录了本通道里“共有几个 head、我自己是不是 head、我该和哪些对端直连收发”的全部信息。'
    ),
    life='由 `connectCollNet()`（`src/graph/connect.cc:190-235`）填充到 `ncclChannel.collnetDirect`，并在 `devCommSetup()` 中拷贝到 [[ncclDevChannel.collnetDirect]] 供 `all_reduce.h` / `all_gather.h` / `reduce_scatter.h` 使用。',
    m={
        'depth': 'CollNet Direct 拓扑深度（`int`）。在 `src/graph/connect.cc:232` 中计算：若 `nUp == 0 && nDown == 0`（单卡直连）则为 `1`，否则为 `2`。',
        'out': '面向**跨机 CollNet 交换机网络侧**的对端索引（`int`）。对 head rank 设为 `comm->nRanks`（对应 `channel->peers[comm->nRanks]` 即 `collnetPeers` 虚拟对端，`src/graph/connect.cc:199`）；非 head rank 设为 `-1`。',
        'nHeads': '本机参与并行 `N ↔ 1 ↔ 网络` 传输的 **head rank 总数**（`int`），同时决定了 `heads[]` 的有效个数以及非 head/head 各自收发路数。',
        'headRank': '如果当前 rank 自己是 head，则表示“我是这 `nHeads` 个 head 里的第几个”（`0` 到 `nHeads - 1`）；如果**不是 head**（没有本地直连网卡），则固定为 **`-1`**。',
        'shift': 'Scatter/Gather 时的**收发错位偏移**（`int`，`src/graph/connect.cc:231` 设为 `(rank % localRanks) % nHeads`）。让同机不同 GPU 错开起始 head 顺序，避免大家同一时刻全挤向第 0 个 head 造成 NVLink 拥塞。',
        'heads': '长度 `NCCL_MAX_DIRECT_ARITY + 1`（`8`）的 `int` 数组：存放本通道所有 head 的 rank 编号。源码注释保证如果是 head，数组按旋转顺序以自己开头排列（`headRank, (headRank+1)%nHeads, ...`）；空位填 `-1`。',
        'up': '长度 `NCCL_MAX_DIRECT_ARITY`（`7`）的 `int` 数组：本 rank **向上**（朝 head / 网络方向）要直连的对端 rank 列表（非 head 填所有 head，head 填其他 head；空位填 `-1`，`src/graph/connect.cc:216`）。',
        'down': '长度 `NCCL_MAX_DIRECT_ARITY`（`7`）的 `int` 数组：本 rank **向下**（head 朝同机所有非 head / 其余本地 peer 方向）直连的对端 rank 列表（空位填 `-1`，`src/graph/connect.cc:204`）。',
    },
)

N[550] = dict(
    expect='ncclNvls',
    zh='NVLS（NVLink SHARP）路线图',
    brief='描述 **NVLS / NVLS Tree** 算法里，本通道连接的 NVSwitch 多播虚拟对端、跨机 CollNet 出口以及跨机树邻居。',
    what=(
        'Hopper 及以上架构的 NVSwitch 芯片内建了 **NVLS（NVLink SHARP）**硬件加速引擎：GPU 可以直接向特殊的“多播地址（Multicast Address）”发一条写或归约指令，NVSwitch 芯片在传输途中自动完成广播或求和，带宽翻倍且大幅省下 SM 算力。\n\n'
        '为了把 NVLS 无缝融入 NCCL 的统一连接抽象，每条通道在 `peers[]` 尾部开辟了 `localRanks` 个虚拟槽位（下标 `nRanks + 1` 起，见 [[ncclChannel.nvlsPeers]]）。'
        '`ncclNvls` 描述了本 rank 在单机 NVLS、**NVLS + CollNet** 以及 **NVLS Tree（机内走 NVLS 多播、机间走双二叉树）**三种模式下的全部连接目标。'
    ),
    life='由 `connectNvls()`（`src/graph/connect.cc:250-315`）填充到 `ncclChannel.nvls`，经 `ncclTransportP2pConnect()` 建立跨节点 `treeUp`/`treeDown` 连接（`src/transport/nvls.cc:211`），再由 `devCommSetup()` 拷进 [[ncclDevChannel.nvls]]。',
    m={
        'out': '面向**跨机 CollNet/SHARP 网络**的出口对端索引（`int`）。当开启 CollNet 且本 rank 是 head（`headRank != -1`）时设为 `comm->nRanks`（指向 `collnetPeers`，`src/graph/connect.cc:261`），否则为 `-1`。',
        'nHeads': '机内并行承担跨机转发（`N ↔ 1 ↔ 网络`）的 **head 数量**（`int`），同时决定 `up[]` 数组里有效的 NVLS 虚拟对端个数。',
        'headRank': '当前 rank 作为 NVLS head 的序号（`0` 到 `nHeads - 1`）；若不是 head 则为 `-1`。',
        'up': '长度 `NCCL_MAX_NVLS_ARITY`（`32`）的 `int` 数组：存放通往各个 NVLS 虚拟对端的索引（`src/graph/connect.cc:255` 设为 `comm->nRanks + 1 + h`，对应 `channel->peers` 中 `nvlsPeers` 的位置；多余槽位填 `-1`）。',
        'down': '当前 rank 对应的下行 NVLS 虚拟对端索引（`int`，`src/graph/connect.cc:257` 设为 `comm->nRanks + 1 + headRank`）。',
        'treeUp': '**NVLS Tree 算法**中本节点在跨节点树里的**父节点 rank**（`int`，根节点或非 NVLS Tree 时为 `-1`，`src/graph/connect.cc:306`）。',
        'treeDown': '长度 `NCCL_MAX_NVLS_TREE_ARITY`（`3`）的 `int` 数组：**NVLS Tree 算法**中的子节点列表（`src/graph/connect.cc:307-310`）：其中 `treeDown[0]` 固定放本机内的 NVLS 聚合入口 `nvls.down`，`treeDown[1]` 和 `treeDown[2]` 放跨节点二叉树里的两个远端孩子 rank（无则填 `-1`）。',
    },
)

# ==============================================================================
# 2. 连接体系（Host 侧 ncclChannelPeer/ncclConnector/ncclProxyConnector -> GPU 侧 ncclDevChannelPeer/ncclConnInfo）
# ==============================================================================

N[544] = dict(
    expect='ncclConnInfo',
    zh='单向连接运行时参数（GPU 直接读取）',
    key=True,
    brief='一条单向连接在**数据收发阶段**真正需要的全部参数（缓冲地址、head/tail 指针、step 计数、Proxy FIFO 等），会原样同步到 GPU 显存。',
    what=(
        '不管底层是同机 NVLink P2P、主机共享内存 SHM、还是跨机 InfiniBand 网络，对运行在 GPU 上的通信 kernel 来说，它们都被抽象成同一个极简模型：**一个被分成 `NCCL_STEPS`（8）格的环形流水线 FIFO 缓冲区**。\n\n'
        '`ncclConnInfo` 就是 GPU 操作这条环形传送带所需的全部“仪表盘和句柄”：\n'
        '- **谁放数据谁推 `tail`，谁取数据谁推 `head`**（无锁生产者-消费者同步）；\n'
        '- 支持 3 种通信协议（`LL` / `LL128` / `SIMPLE`），各有各的 `buffs[proto]`；\n'
        '- 如果走同机零拷贝直连，还带 `ptrExchange` / `redOpArgExchange` 用来交换用户缓冲指针和预乘标量；\n'
        '- 如果走跨机网络或需要 CPU 帮忙搬运，还带 `connFifo` 和 `netDeviceHandle` 和后台 Proxy 线程对话。\n\n'
        '在 Host 侧它嵌在 [[ncclConnector.conn]] 中由各传输层（`p2p.cc`/`shm.cc`/`net.cc`/`nvls.cc`/`coll_net.cc`）填好，随后被拷贝到 GPU 显存的 [[ncclDevChannelPeer]] 里供 kernel 读写。'
    ),
    life='在 `ncclTransportP2pSetup()` 等建连流程中由具体传输层的 `setup`/`connect` 回调填充，并通过 `cudaMemcpyAsync` 拷贝进 GPU 显存的 `channel->devPeersHostPtr[peer]->send[i]` / `recv[i]`；每次 kernel 启动时从显存加载 `step` 等状态并在 kernel 退出时写回显存，保证多次集合通信无缝接续。',
    analogy='想象两个工人隔着一条 8 格循环传送带（`NCCL_STEPS = 8`）传箱子：发货员每装满一格就把 `tail` 计数器加 1；收货员每卸完一格就把 `head` 计数器加 1。发货员只要看到 `tail - head` 小于 8 就知道还有空格可以继续装，全程不用发消息喊话，也不用加锁！',
    example='设 `NCCL_STEPS = 8`，当前 `head = 9`（收货方已消费完第 0~8 步，共 9 步）：\n- 若发送方 `tail = 12`，在途 `12 - 9 = 3` 格，还有 5 格空位，直接把第 12 步数据写到 `buffs[proto]` 的第 `12 % 8 = 4` 格；\n- 若 `tail = 17`，在途 `17 - 9 = 8` 格已满，发送方必须自旋等待接收方把 `head` 推到 10 才能继续写。',
    sections={
        'buffs': '① 数据缓冲区、网卡句柄与无锁 head/tail 指针',
        'flags': '② 传输模式标志、共享属性与直连交换槽',
        'connFifo': '③ GPU-Proxy 协同、进度接续与硬件卸载句柄',
    },
    m={
        'buffs': '长度 `NCCL_NUM_PROTOCOLS`（3）的 `char*` 指针数组，下标分别对应 `NCCL_PROTO_LL (0)`、`NCCL_PROTO_LL128 (1)`、`NCCL_PROTO_SIMPLE (2)`。源码注释“**接收方是本地缓冲，发送方是远端缓冲**”——也就是在 P2P 推送模式下双方指向的其实是**接收方那块缓冲区**（跨机走网络时，发送方指向本机发给 Proxy 的暂存缓冲）。',
        'mhandles': '长度 `NCCL_NUM_PROTOCOLS`（3）的 `void*` 数组：对应 `buffs[]` 三种协议缓冲区的**网络内存注册句柄（MR handle）**，仅网络/CollNet 传输使用。',
        'tail': '指向 64 位“已写入步数计数器”（`uint64_t*`）的地址（通常指向 [[ncclRecvMem.tail]]）。源码注释“接收方是本地，发送方是远端”：**发送方每写完一个 step 就更新它，接收方轮询它发现新数据到达**。',
        'head': '指向 64 位“已消费步数计数器”（`uint64_t*`）的地址（通常指向 [[ncclSendMem.head]]）。源码注释“发送方是本地，接收方是远端”：**接收方每消费完一个 step 就更新它，发送方轮询它判断环形缓冲是否有空位**。',
        'flags': '连接能力位掩码（`int`，宏定义见 `src/include/device.h:115-118`）：`NCCL_P2P_WRITE (0x01)` 允许直接 P2P 写、`NCCL_P2P_READ (0x02)` 允许直接 P2P 读、`NCCL_DIRECT_NIC (0x04)` 支持 GPUDirect RDMA 直连网卡、`NCCL_NVLS_MIN_POLL (0x80)` NVLS 最小轮询优化。',
        'shared': '整型标志（0/1）：指示这块连接缓冲区是不是**多条连接共享同一块大缓冲**（如 P2P 或 NET 的 shared buffer 模式，配合 [[ncclConnFifo.offset]] 错开各步位置，大幅节省大规模通信器的显存占用）。',
        'stepSize': '**SIMPLE 协议**中单个 step 槽位的字节大小（`int`，等于 `buffSizes[NCCL_PROTO_SIMPLE] / NCCL_STEPS`），GPU 侧按 `(step % NCCL_STEPS) * stepSize` 定位每一格缓冲区。',
        'ptrExchange': '指向“指针交换槽”（`void**`，通常位于 [[ncclSendMem.ptrExchange]]）。在同机直连（Direct P2P / CollNet Direct）模式下，通信双方在运行时把各自的用户显存指针写进这个共享槽，让对端 GPU 直接读写用户内存实现零拷贝。',
        'redOpArgExchange': '指向“归约标量交换槽”（`uint64_t*`，通常位于 [[ncclSendMem.redOpArgExchange]]）。在直接拉取（Direct Pull）模式且使用 `PreMulSum` 自定义归约时，用来把预乘系数传给负责拉取并计算的那个 GPU。',
        'connFifo': '指向长度为 `NCCL_STEPS`（8）的 [[ncclConnFifo]] 数组（位于 [[ncclRecvMem.connFifo]]）。**GPU 与 CPU Proxy 线程之间的“传话小纸条”**：走跨机网络或 SHM 时，GPU 把每个 step 实际要发送的字节数（及共享偏移）写进 `connFifo[step % 8]`，Proxy 线程轮询读到后立刻提交网卡发送。',
        'step': '单调递增的 64 位步数游标（`uint64_t`）：记录**这条连接目前已走到第几个 step**（永远递增不归零，实际槽位取 `step % NCCL_STEPS`）。GPU kernel 退出前把它写回显存，下次 kernel 启动继续接着这个数字往下跑。',
        'llLastCleaning': '64 位步数记录（`uint64_t`）：记录 **LL（Low-Latency）协议**上一次对 FIFO 标志位执行清理时的 `step` 值。因为 LL 协议的标志位（见 [[ncclLLFifoLine]]）是 32 位滚动计数，每隔一大轮需要清理一次防止回绕撞号。',
        'netDeviceHandle': '网络硬件卸载设备句柄（[[ncclNetDeviceHandle_v7_t|ncclNetDeviceHandle_t]]），当网络插件支持设备侧解包（`NCCL_NET_DEVICE_UNPACK`）等硬件队列特性时，供 GPU kernel 直接读取设备上下文。',
    },
)

N[545] = dict(
    expect='ncclProxyConnector',
    zh='Proxy 代理线程联系句柄',
    brief='CPU 侧用来和“某个 rank 对应的后台 Proxy 线程”发 RPC 控制消息、登记传输推进函数的联系窗口。',
    what=(
        'GPU 自己不能直接调用 Linux 的 `ibv_post_send()` 发 InfiniBand 网络包，也不能直接调 `sendmsg()` 跨进程传文件描述符，这些活全交给运行在 CPU 上的 **Proxy（代理）后台线程**。\n\n'
        '每当某条连接（[[ncclConnector.proxyConn]]）或通信器全局控制通道（[[ncclComm.gproxyConn]]）需要和某个目标 rank 的 Proxy 线程沟通（比如建连 `ncclProxyMsgConnect`、注册网卡 MR `ncclProxyMsgRegister`、取 cuMem fd `ncclProxyMsgGetFd`）时，'
        '就通过这个 `ncclProxyConnector` 找到目标 Proxy 的 UDS/进程内连接，并决定本连接在数据面是否需要挂载 `proxyProgress` / `proxyGinProgress` 推进函数。'
    ),
    life='内嵌在 [[ncclConnector.proxyConn]] 和 [[ncclComm.gproxyConn]] 中；由 `ncclProxyConnect()`（`src/proxy.cc`）填充初始化；通信器销毁时通过它通知 Proxy 清理对应的 [[ncclProxyConnection]]。',
    m={
        'initialized': '布尔标志：标记这条 Proxy 连接句柄是否已经调用过 `ncclProxyConnect()` 完成初始化（`false` 时首次使用前会先建立连接，如 `src/proxy.cc:1228`）。',
        'rank': '该 Proxy 所属目标 rank 在**当前通信器内**的编号（`int`）。',
        'tpRank': '该 Proxy 所属目标 rank 在**最顶层父通信器（top parent）**里的编号（`int`）。父子通信器共享 Proxy 时，Proxy 线程内部统一按 `tpRank` 识别对端。',
        'tpLocalRank': '该 Proxy 所属目标 rank 在最顶层父通信器里的**机内本地编号**（`int`）。',
        'sameProcess': '整型标志（0/1）：目标 Proxy 线程是否和当前调用线程位于**同一个操作系统进程**内。如果同进程（`1`），控制面 RPC 可以直接走进程内队列而免去 Unix Domain Socket（UDS）通信。',
        'connection': '指向 Proxy 侧实际管理该连接的 [[ncclProxyConnection]] 对象指针（通过 UDS 或进程内建连后由 Proxy 返回给客户端，后续每次发起 Proxy RPC 都带上它让 Proxy 定位状态）。',
        'proxyProgress': '函数指针，签名为 `ncclResult_t (*)(struct ncclProxyState*, struct ncclProxyArgs*)`。指向具体传输层（如 `net.cc`、`shm.cc`、`coll_net.cc`、`p2p.cc`）的**数据面进度推进回调**；如果该传输需要 Proxy 参与搬运数据，Proxy 线程就在主循环里反复调用它推进传输。',
        'proxyGinProgress': '函数指针，签名为 `ncclResult_t (*)(struct ncclProxyState*)`。指向 **GIN（GPU-Initiated Networking）**模式下的 Proxy 推进回调函数，用于需要 CPU 代理协助的 GIN 后端（如 `gin_proxy`）。',
    },
)

N[546] = dict(
    expect='ncclConnector',
    zh='Host 侧单向连接完整档案',
    key=True,
    brief='一条单向连接（仅发送或仅接收）在 Host 侧的完整描述：含连接状态、传输层函数表、私有资源、Proxy 句柄和运行时 [[ncclConnInfo]]。',
    what=(
        '在一条通道里，本 rank 和某个对端 rank 之间会有“发送（send）”和“接收（recv）”两个方向，每个方向最多 2 条独立连接（`connIndex = 0` 给常规集合通信，`connIndex = 1` 常留给 P2P 专用），'
        '每一条这样的单向连接在 Host 侧就对应一个 `ncclConnector`（存放在 [[ncclChannelPeer.send]] / `recv` 里）。\n\n'
        '它把“抽象的传输接口”和“具体的底层实现”粘合在一起：通过 `transportComm` 指向 P2P、SHM、NET、CollNet 或 NVLS 的函数表，用 `transportResources` 挂住该传输自己申请的资源，把 `proxyConn` 连到后台 Proxy，最后把填好的 `conn`（[[ncclConnInfo]]）同步一份到 GPU 显存的 [[ncclDevChannelPeer]]，完成 Host 到 Device 的交接。'
    ),
    life='内嵌于 [[ncclChannelPeer]]；在 `ncclTransportP2pSetup()` / `selectTransport()`（`src/transport.cc`）中选定传输方式、分配 `transportResources` 并完成握手后把 `connected` 置 `1`；销毁时调用 `transportComm->free(transportResources)` 清理。',
    m={
        'connected': '整型标志（0/1）：这条单向连接是否已经完成 `setup` + `connect` 全部握手并处于可用状态。为 `1` 时后续重复建连请求直接跳过。',
        'hasSeen': '整型标志（0/1）：在 P2P 任务入队预检（`src/enqueue.cc:2429-2441`）中用于记录“当前通信器是否已经见过并登记过这条 P2P 连接”。因为父子通信器共享 `ncclChannelPeer`，用它确保每条 P2P 连接只登记一次 `p2pOnly` 和建连请求。',
        'p2pOnly': '整型标志（0/1）：标记这条连接是不是**专供点对点（`ncclSend`/`ncclRecv`）使用**（通常标记在 `connIndex == 1` 的连接上，`src/enqueue.cc:2434,2441`）。在 `src/transport/net.cc:191` 中，网络传输层会据此采取专门面向 P2P 的通道/缓冲配置。',
        'proxyConn': '内嵌的 [[ncclProxyConnector]]：若本连接底层需要 Proxy 线程参与（例如跨机 NET、CollNet、部分 SHM/P2P 跨进程句柄传递），通过它与 Proxy 建立控制面和数据面联系。',
        'transportComm': '指向选中的传输层单向操作函数表（[[ncclTransportComm]] 指针，如 `p2pTransport.send`、`netTransport.recv` 等），提供 `setup`、`connect`、`free`、`proxySharedInit`、`proxySetup`、`proxyConnect`、`proxyFree`、`proxyProgress` 等钩子。',
        'transportResources': '指向本传输层私有资源结构体的不透明指针（`void*`）。具体类型随 `transportComm` 而定：P2P 传输指向 [[p2pResources]]、SHM 传输指向 [[shmSendResources]] / [[shmRecvResources]]、NET 传输指向 `sendResources` / `recvResources`。',
        'conn': '内嵌的运行时核心参数 [[ncclConnInfo]]。建连完成后，CPU 会把这份 `conn` 拷贝到 GPU 显存里对应的 [[ncclDevChannelPeer]] 槽位，GPU kernel 运行时只看它。',
    },
)

N[551] = dict(
    expect='ncclChannelPeer',
    zh='Host 侧单通道对单对端的连接槽',
    brief='某条通道上，本 rank 与“某一个对端（peer）”之间的全部发送和接收连接（各最多 2 条），以及父子共享引用计数。',
    what=(
        '在 Host 侧，[[ncclChannel.peers]] 数组里的每一项都指向一个 `ncclChannelPeer`，代表“在这条通道里，我和某一个对端 rank（或 CollNet/NVLS 虚拟对端）之间的连接总档案”。\n\n'
        '为什么 `send` 和 `recv` 都是长度为 `NCCL_MAX_CONNS`（`2`）的数组？\n'
        '- 下标 `0`（`connIndex = 0`）：默认给**集合通信（Ring/Tree 等）**或常规连接使用；\n'
        '- 下标 `1`（`connIndex = 1`）：常给**点对点 P2P（Send/Recv）**独立使用（见 [[ncclConnector.p2pOnly]]），避免 P2P 与集合通信共用同一套 FIFO 状态互相干扰。\n\n'
        '它在 GPU 显存里的精简镜像是 [[ncclDevChannelPeer]]。'
    ),
    life='实体数组分配在 [[ncclSharedResources.peers]]（普通 rank）、[[ncclChannel.collnetPeers]]（CollNet）或 [[ncclChannel.nvlsPeers]]（NVLS）中；每被一个通信器引用就原子递增 `refCount`（`src/channel.cc:36,89,99,130`）；`freeChannel()` 时原子递减，归零才释放所有 `send`/`recv` 连接资源。',
    m={
        'send': '长度 `NCCL_MAX_CONNS`（`2`）的 [[ncclConnector]] 数组：保存本 rank **发往该对端**方向的最多 2 条独立发送连接（下标 0 为常规连接，下标 1 常为 P2P 专用连接）。',
        'recv': '长度 `NCCL_MAX_CONNS`（`2`）的 [[ncclConnector]] 数组：保存本 rank **从该对端接收**方向的最多 2 条独立接收连接。',
        'refCount': '原子引用计数（`int`）：记录当前有多少个通信器（顶层父通信器及 `splitShare`/`shrinkShare` 子通信器）正在共享这个 `ncclChannelPeer`。减至 `0` 时才能真正调用底层 `transportComm->free()` 释放。',
    },
)

N[562] = dict(
    expect='ncclDevChannelPeer',
    zh='GPU 侧单通道对单对端的连接槽',
    brief='[[ncclChannelPeer]] 在 **GPU 显存**中的精简镜像：去掉了所有 Host 侧管理字段，只保留 kernel 需要的 [[ncclConnInfo]]。',
    what=(
        'GPU 显存宝贵且 kernel 读显存越紧凑越快。Host 侧 [[ncclConnector]] 里的 `transportComm` 函数表、`transportResources`、`proxyConn` 全是 CPU 才用的东西，GPU 根本看不懂也用不着。\n\n'
        '因此 `ncclDevChannelPeer` 把 `ncclChannelPeer` 里的每个 `ncclConnector` 瘦身成只剩里面的 [[ncclConnInfo]]，直接分配在 GPU 显存中（[[ncclSharedResources.devPeers]]、[[ncclChannel.collnetDevPeers]]、[[ncclChannel.nvlsDevPeers]]），由 [[ncclDevChannel.peers]] 索引。'
    ),
    life='在 `initChannel()` / `initNvlsChannel()` / `initCollnetChannel()`（`src/channel.cc`）中用 `ncclCudaCallocAsync` 在 GPU 显存中分配；每次 Host 侧建连更新完 `connector->conn` 后，异步拷贝到 `channel->devPeersHostPtr[peer]->send[i]` / `recv[i]`；随共享资源或通道销毁时 `ncclCudaFree`。',
    m={
        'send': '长度 `NCCL_MAX_CONNS`（`2`）的 [[ncclConnInfo]] 数组：GPU kernel 向该对端发送数据时直接读取的运行时连接参数（缓冲地址、远端 `tail`、本地 `head`、`step` 等）。',
        'recv': '长度 `NCCL_MAX_CONNS`（`2`）的 [[ncclConnInfo]] 数组：GPU kernel 从该对端接收数据时直接读取的运行时连接参数。',
    },
)

N[563] = dict(
    expect='ncclDevChannel',
    zh='GPU 侧单条通信通道',
    brief='[[ncclChannel]] 在 **GPU 显存**中的精简镜像：每个 CUDA 线程块（CTA）启动时把它加载进共享内存 `ncclShmem.channel`，用来查找邻居和连接。',
    what=(
        '当 NCCL 的 GPU kernel 在 `src/device/common.h` 里启动后，每个线程块（对应一条通道 `channelId`）第一件事就是从 `args.comm->channels[channelId]` 把自己对应的 `ncclDevChannel` 拷贝到超高速的片上共享内存（Shared Memory，`ncclShmem.channel`）里。\n\n'
        '之后整个通信过程里，这个线程块查 Ring 上下家、查 Tree 父子节点、查 NVLS 多播口、找对端 [[ncclDevChannelPeer]] 连接参数，全都在这块片上结构里完成。'
    ),
    life='作为 [[ncclKernelCommAndChannels.channels]] 的内嵌元素，在 `devCommSetup()`（`src/init.cc:578-588`）中从 Host 侧 [[ncclChannel]] 拷贝初始化后整体上传至 GPU 显存；每次开启 Profiler 时 kernel 还会在退出时把最新的 `workCounter` 写回显存（`src/device/common.h:326`）。',
    m={
        'peers': '指向 GPU 显存里 `struct ncclDevChannelPeer*` 指针数组的指针（拷贝自 [[ncclChannel.devPeers]]）。GPU kernel 用 `ncclShmem.channel.peers[peerRank]->send[connIdx]` 即可直接拿到与目标 rank 的连接信息。',
        'ring': '本通道的 Ring 算法邻居信息（[[ncclRing]]），其中的 `ring.userRanks` 已指向 GPU 显存中的 `devRingUserRanks`。',
        'tree': '本通道的 Tree 算法父子节点信息（[[ncclTree]]）。',
        'collnetChain': '本通道的 CollNet Chain 算法树形邻居信息（[[ncclTree]]）。',
        'collnetDirect': '本通道的 CollNet Direct 算法 head 列表与直连邻居信息（[[ncclDirect]]）。',
        'nvls': '本通道的 NVLS / NVLS Tree 算法多播与跨节点树邻居信息（[[ncclNvls]]）。',
        'workFifoDone': '源码注释为“完成计数器所在地址，设备写入最后已处理 work 的 index+1”（`uint32_t*`）。经核实 NCCL 2.28.9 源码，Work FIFO 回收已改为 Host 侧 CUDA Event 回调机制（[[ncclComm.workFifoConsumed]]），本字段在 2.28.9 的设备代码中已不再读写。',
        'workCounter': '本通道累计处理的 **GPU 剖析工作计数**（`uint64_t`）。开启 Kernel Profiler 时，GPU kernel 在启动时从显存读入（`src/device/common.h:354`），每完成一个 work 就递增并写入 [[ncclDevProfiler]]，在 kernel 结束（`FINI`）时写回显存供下一次 kernel 接续计数（`src/device/common.h:326`）。',
    },
)

# ==============================================================================
# 3. 归约算子与 LL 协议行格式（ncclDevRedOp_t, ncclDevRedOpFull, ncclLLFifoLine）
# ==============================================================================

N[540] = dict(
    expect='ncclDevRedOp_t',
    zh='GPU 设备侧归约操作枚举',
    brief='GPU kernel 真正执行的 5 种底层归约原语编号，比公开 API 的 [[ncclRedOp_t]] 更精简，大幅减少需要编译的 CUDA kernel 模板数量。',
    what=(
        '在公开 API 中，用户可以看到 `ncclSum`、`ncclProd`、`ncclMax`、`ncclMin`、`ncclAvg` 以及各种自定义 `PreMulSum`（[[ncclRedOp_t]]）。'
        '但对 CUDA 编译器来说，每多一种归约操作，就要和“所有数据类型 × 所有算法 × 所有协议”做笛卡尔积编译出一大堆 GPU kernel，二进制体积和编译时间会暴涨！\n\n'
        '因此 NCCL 在 `hostToDevRedOp()`（`src/enqueue.cc:2255-2320`）里巧妙地把所有公开归约操作**收敛成 5 种设备原语**：\n'
        '- 把 `Min` 和 `Max` 合并成同一个 `ncclDevMinMax`（借助异或掩码切换大小比较）；\n'
        '- 浮点型 `ncclAvg` 直接复用 `ncclDevPreMulSum`（乘以 `1/nRanks` 再求和）；\n'
        '- 整型 `ncclAvg` 单独用 `ncclDevSumPostDiv`（先求和再整除 `nRanks`）。'
    ),
    life='由 `hostToDevRedOp()` 在入队时从用户 [[ncclRedOp_t]] 转换得到，填入 [[ncclDevRedOpFull.op]] 并参与计算设备端 kernel 函数编号 `devFuncId`（`src/enqueue.cc:400`）。',
    m={
        'ncclDevSum': '数值 `0`：**求和原语**（对应公开 API 的 `ncclSum`）。',
        'ncclDevProd': '数值 `1`：**求积原语**（对应公开 API 的 `ncclProd`）。',
        'ncclDevMinMax': '数值 `2`：**取最值合并原语**（同时承担 `ncclMin` 和 `ncclMax`）。通过 [[ncclDevRedOpFull.scalarArg]] 里的异或掩码区分：对有符号整数异或符号位，对 `Max` 异或全部比特位，从而用同一套 kernel 代码实现 Min 和 Max（`src/enqueue.cc:2275-2285`）。',
        'ncclDevPreMulSum': '数值 `3`：**先乘标量再求和原语**。同时服务于用户自定义的 `ncclRedOpCreatePreMulSum()` 以及**所有浮点类型**（FP8/FP16/BF16/FP32/FP64）的 `ncclAvg`（把标量设为 `1.0 / nRanks`，既快又防浮点累加溢出）。',
        'ncclDevSumPostDiv': '数值 `4`：**先求和再后除原语**。专门用于**整数类型**（Int8/Uint8/Int32/Uint32/Int64/Uint64）的 `ncclAvg`，因为整数没法先乘 `1/nRanks` 小数，只能先累加求和，最后再除以 `nRanks`（`scalarArg = (nRanks * 2) | isSigned`）。',
        'ncclNumDevRedOps': '数值 `5`：**设备归约原语的总数（哨兵值）**，用于计算设备函数查找表维度（`src/enqueue.cc:367`）。',
    },
)

N[541] = dict(
    expect='ncclDevRedOpFull',
    zh='设备侧归约操作完整包',
    brief='把“GPU 执行的归约原语 + Proxy/交换机侧归约类型 + 附带的 64 位标量参数/指针”打包成一个完整描述。',
    what=(
        '仅有 [[ncclDevRedOp_t]] 枚举还不够让 GPU 和网络交换机干活：如果是 `ncclDevMinMax` 还得带上异或掩码，如果是 `ncclDevPreMulSum` 还得带上乘数（或乘数所在的 GPU 指针），如果是 `ncclDevSumPostDiv` 还得带上除数 `nRanks` 和有符号标志，而如果走了 CollNet 硬件交换机归约，Proxy 线程还需要知道原始的公开 [[ncclRedOp_t]]。\n\n'
        '`ncclDevRedOpFull` 把这四个信息打包在一起，贯穿 [[ncclUserRedOp]]、[[ncclTaskColl]] 直到拆解填进 [[ncclDevWorkColl]]。'
    ),
    life='在 `hostToDevRedOp()`（`src/enqueue.cc:2255`）或 `ncclRedOpCreatePreMulSum()`（`src/enqueue.cc:2691`）中填充；随后 `scalarArg` 和 `scalarArgIsPtr` 被拷进 [[ncclDevWorkColl.redOpArg]] / `redOpArgIsPtr` 传给 GPU kernel，`proxyOp` 传给 Proxy。',
    m={
        'op': 'GPU 侧实际执行的设备归约原语编号（[[ncclDevRedOp_t]]），决定调用哪一个编译特化后的 CUDA kernel。',
        'proxyOp': '保留给 **Host / Proxy / CollNet 交换机**看的原始公开归约操作编号（[[ncclRedOp_t]]，如 `ncclSum`、`ncclMin`）。因为交换机硬件（SHARP）不认识设备侧的 `ncclDevMinMax` 掩码，需要原始操作码。',
        'scalarArgIsPtr': '布尔标志：指示 `scalarArg` 里存的是**直接数值本身**（`false`），还是一个**指向 GPU 显存中标量值的指针地址**（`true`，对应创建自定义算子时传入了 [[ncclScalarResidence_t]] 的 `ncclScalarDevice`）。',
        'scalarArg': (
            '64 位通用附带参数（`uint64_t`），含义随 `op` 而变（`src/enqueue.cc:2275-2320`）：\n'
            '- `ncclDevPreMulSum`：若 `scalarArgIsPtr == false`，按对应数据类型直接存放乘数值（浮点 Avg 为 `1.0 / nRanks`）；若为 `true`，存放设备端 `void*` 指针；\n'
            '- `ncclDevSumPostDiv`：存放 `(nRanks * 2) | datatype_signed`（高 63 位是除数 `nRanks`，最低位标记有符号/无符号）；\n'
            '- `ncclDevMinMax`：存放区分 Min/Max 与有符号/无符号的异或掩码；\n'
            '- `ncclDevSum` / `ncclDevProd`：不使用，置 `0`。'
        ),
    },
)

N[542] = dict(
    expect='ncclLLFifoLine',
    zh='LL 低延迟协议 16 字节传输行',
    brief='**LL（Low-Latency）协议**在环形缓冲里的基本传输单元（16 字节联合体）：每 4 字节真实数据紧跟 4 字节同步标志，免去额外握手同步。',
    what=(
        '在普通的 Simple 协议里，发送方必须先把一整块数据（如几百 KB）全写完，再执行内存栅栏并更新 `tail` 通知接收方——对几百字节的小消息来说，这一来一回的同步等待太慢了。\n\n'
        '**LL（Low-Latency，低延迟）协议**的做法极其直接：干脆**不要等整块写完，也不要额外发通知信号**，而是把“数据和签收标志（flag）”交错打包在同一个 16 字节的 `ncclLLFifoLine` 里一起发过去！\n'
        '- 发送方按 16 字节把 `(data1, flag1, data2, flag2)` 一条向量指令写出去（`flag1 = flag2 = 当前轮次编号`）；\n'
        '- 接收方死盯 `flag1` 和 `flag2`，一旦两者都变成了期望的当前轮次号，立刻就能直接把 `data1`、`data2` 拿去计算，延迟压到极致！\n'
        '- **代价**：每 16 字节里只有 8 字节是有效载荷，另外 8 字节是标志位，所以 LL 协议的有效带宽上限只有硬件带宽的 **50%**，只适合小消息。'
    ),
    life='LL 协议的通信缓冲区 `connInfo.buffs[NCCL_PROTO_LL]` 就是按 `union ncclLLFifoLine` 数组排布的，由 `src/device/prims_ll.h` 在 GPU 侧直接按 `i4` 或 `v[2]` 读写。',
    analogy='就像寄重要明信片时，在每半句话后面都盖一个当天的邮戳日期（`flag`）。收件人不用等全套书寄齐，每看到一张带今天邮戳的明信片就知道这 8 字节已经完整到货，拆开即用；缺点是一半纸面都拿来盖邮戳了。',
    m={
        'data1': '前 4 字节（`uint32_t`）**有效用户数据**。',
        'flag1': '紧跟在 `data1` 后面的 4 字节（`uint32_t`）**同步标志位**。源码注释特别强调：**flag 必须排在 data 后面**——因为网络按顺序连续写入（Socket）或按 8 字节原子写入（IB/RDMA）时，只有把 flag 放后面，接收方看到新 flag 时才能确保前面的 `data1` 已经完整落盘，不会读到半截脏数据。',
        'data2': '后 4 字节（`uint32_t`）**有效用户数据**。与 `data1` 合计每行携带 8 字节有效数据。',
        'flag2': '紧跟在 `data2` 后面的 4 字节（`uint32_t`）**同步标志位**，保障 `data2` 已完整到达。',
        'v': '联合体视角一：把同一块 16 字节看成两个 64 位整数 `uint64_t[2]`，即 `(data1|flag1)` 和 `(data2|flag2)`，方便用 64 位原子读写或位操作同时处理一对数据与标志。',
        'i4': '联合体视角二：把同一块 16 字节看成 CUDA 内置的 128 位向量类型 `int4`，让 GPU 一条 128 位宽指令（`ld.global.v4.u32` / `st.global.v4.u32`）整行搬运。',
    },
)

# ==============================================================================
# 4. 设备端工作单与批次索引（ncclDevWorkP2p, ncclDevWorkColl, ncclDevWorkCollReg, ncclDevWorkType, ncclDevWorkBatch）
# ==============================================================================

N[552] = dict(
    expect='ncclDevWorkP2p',
    zh='GPU 侧点对点（P2P）工作单',
    brief='下发给 GPU kernel 的一份 P2P 任务描述（16 字节对齐），把“一次发送 + 一次接收”打包成同一张工作单并发执行。',
    what=(
        '当用户在 `ncclGroupStart/End` 里调用了成组的 `ncclSend`/`ncclRecv`（或者 `AlltoAll`/`Scatter`/`Gather` 被展开成 P2P 任务）时，'
        'Host 侧 [[ncclKernelPlanner]] 会按 [[ncclComm.p2pSchedule]] 的轮次把同轮的一个 `send`（发给 `sendRank`）和一个 `recv`（收自 `recvRank`）配对打包进同一张 `ncclDevWorkP2p` 工作单。\n\n'
        '如果数据量较大，单靠 1 条通道搬运不够快，就会分配多条通道并行搬运（`nSendChannels` / `nRecvChannels`）：'
        '每条通道 `c` 用 `ncclP2pChannelToPart(nP2pChannels, channelBase, c) = (c - channelBase) & (nP2pChannels - 1)` 算出自己领的是“第几份（part）”，再按 `ncclP2pPartBounds()` 切出自己负责的精确字节区间，无需为每条通道各存一份工作单！'
    ),
    life='由 `src/enqueue.cc` 中的 `addP2pToPlan()` 从 Host 侧 [[ncclTaskP2p]] 生成，打包进 [[ncclWorkList]] 后写入 kernel 参数区、Work FIFO 或持久缓冲；GPU 侧 `src/device/sendrecv.h` 的 `RunWorkBatch` 负责读取执行。',
    example='设 `nP2pChannels = 4`、`channelBase = 2`：通道 2 负责第 0 份、通道 3 负责第 1 份、通道 0 负责第 2 份、通道 1 负责第 3 份（正因 `nP2pChannels` 是 2 的幂，可以用按位与快速回绕）。若 `sendBytes = 10000`，按 4 KB 对齐每份 4096 字节，四份依次是 `[0,4096)`、`[4096,8192)`、`[8192,10000)` 和空段 `[10000,10000)`。',
    sections={
        'sendAddr': '① 收发地址、字节数与对端 rank',
        'nP2pChannels': '② 多通道分片参数与压缩 chunk 大小',
        'sendProtoLL': '③ 协议、零拷贝注册与剖析位域标志',
    },
    m={
        'sendAddr': '发送方源数据缓冲区地址（`void*`，GPU 显存地址）；若本工作单没有发送任务则忽略。',
        'recvAddr': '接收方目标数据缓冲区地址（`void*`，GPU 显存地址）；若本工作单没有接收任务则忽略。',
        'sendBytes': '本次 P2P 发送的总字节数（`size_t`）。多条通道会按 4 KB 对齐切分这个总长度各自搬运一部分。',
        'recvBytes': '本次 P2P 接收的总字节数（`size_t`）。注意 `sendBytes` 和 `recvBytes` 相互独立，可以不等。',
        'sendRank': '发送目标的全局 rank 编号（`int`）。',
        'recvRank': '接收来源的全局 rank 编号（`int`）。`sendRank` 和 `recvRank` 可以不同（如环移位或 `AlltoAll`）。',
        'nP2pChannels': '本通信器的 P2P 总通道数（`uint8_t`，总是等于 [[ncclComm.p2pnChannels]]，且是 2 的幂）。GPU 用它把通道号换算成分片序号 `part`。',
        'channelBase': '负责搬运**第 0 份（第一段）数据**的起始通道编号（`uint8_t`）。不同轮次的 P2P 任务会轮转 `channelBase`，让小消息也能均匀摊到所有通道上。',
        'nSendChannels': '本次发送实际动用的通道条数（`uint8_t`）。为 **`0`** 表示本工作单在发送方向没有活干（纯接收）。',
        'nRecvChannels': '本次接收实际动用的通道条数（`uint8_t`）。为 **`0`** 表示本工作单在接收方向没有活干（纯发送）。',
        'sendChunkSize_u32fp8': '发送端单次搬运 chunk 字节数的 **8 位微型浮点压缩编码**（`uint8_t`，由 `u32fp8Encode()` 编码、GPU 侧 `u32fp8Decode()` 解码），把原本占 4 字节的 chunk 大小压到 1 字节以缩小工作单体积。',
        'recvChunkSize_u32fp8': '接收端 chunk 字节数的 8 位微型浮点压缩编码（`uint8_t`）。',
        'sendProtoLL': '1 比特标志：发送方向是否使用 **LL 低延迟协议**（`1` = LL，`0` = Simple）。',
        'recvProtoLL': '1 比特标志：接收方向是否使用 **LL 低延迟协议**（`1` = LL，`0` = Simple）。',
        'sendNetReg': '1 比特标志：发送缓冲区是否已完成**网卡零拷贝注册（NET MR）**。',
        'recvNetReg': '1 比特标志：接收缓冲区是否已完成**网卡零拷贝注册（NET MR）**。',
        'sendIpcReg': '1 比特标志：发送缓冲区是否已完成**同机 CUDA IPC 零拷贝注册**。',
        'recvIpcReg': '1 比特标志：接收缓冲区是否已完成**同机 CUDA IPC 零拷贝注册**。',
        'profilerEnabled': '1 比特标志：本次 P2P 工作是否需要 GPU kernel 在 [[ncclDevProfiler]] 中记录开始/完成时间戳供 Profiler 插件采集。',
    },
)

N[553] = dict(
    expect='ncclDevWorkColl',
    zh='GPU 侧集合通信工作单',
    key=True,
    brief='下发给 GPU kernel 的一份集合通信任务描述（16 字节对齐）：包含负责的通道范围、缓冲区地址、数据切分方式和归约参数。',
    what=(
        '当用户调用 `ncclAllReduce`、`ncclAllGather`、`ncclReduceScatter`、`ncclBroadcast`、`ncclReduce` 时，Host 侧的 [[ncclTaskColl]] 经过调优和通道切分后，'
        '最终会被压缩成这张紧凑的 `ncclDevWorkColl`（16 字节对齐以配合 GPU 128 位宽读取）放进 kernel 参数区或 Work FIFO，交由 GPU 执行。\n\n'
        '初学者最容易看晕的是下半部分的匿名 `union`（`cbd` 与 `collnet` 二选一），其实逻辑很清晰：\n'
        '- **普通 Ring / Tree / NVLS / PAT 用 `cbd`（Continuous Byte Distribution，连续字节分布）**：如果一个 Group 里同时有好几个集合通信，NCCL 会像切长蛋糕一样把所有任务的流量首尾相接摊到全部通道上！'
        '因此一个任务占用的连续通道 `[channelLo .. channelHi]` 中，**最头上的 `channelLo` 可能只拿了半条通道的余量，最尾上的 `channelHi` 也可能只占半条通道，中间的通道则各拿满一份**——这就是 `countLo` / `countMid` / `countHi` 三段计数的由来！\n'
        '- **CollNet 用 `collnet`**：所有通道简单均分总元素数 `count`，只需要记一个总 `count` 和每步 `chunkCount`。'
    ),
    life='由 `scheduleCollTasksToPlan()`（`src/enqueue.cc:310-690`）从 [[ncclTaskColl]] 构造并经 `ncclWorkList` 拷贝进 kernel 参数区、Work FIFO 或持久缓冲；GPU 侧 `all_reduce.h`、`all_gather.h`、`reduce_scatter.h`、`broadcast.h`、`reduce.h` 直接读取执行。',
    sections={
        'channelLo': '① 通道范围、Warp 数与运行模式位域',
        'root': '② 根 rank 与本地/远端缓冲区地址',
        'cbd': '③ 匿名 union：数据切分方案（CBD 连续字节分布 / CollNet 均分二选一）',
        'redOpArg': '④ 归约操作附带参数',
    },
    m={
        'channelLo': '8 比特无符号整数：本集合通信任务占用的**起始通道编号**（闭区间左端 `[channelLo .. channelHi]`，总通道数 = `channelHi - channelLo + 1`）。',
        'channelHi': '8 比特无符号整数：本集合通信任务占用的**结束通道编号**（闭区间右端，含 `channelHi`）。',
        'nWarps': '8 比特无符号整数：每个负责该任务的 CUDA 线程块里**实际参与干活的 Warp（32 线程束）数量**。一个 kernel 启动的总线程数可能按同批最大任务定，小任务只需动用其中前 `nWarps` 个 warp。',
        'redOpArgIsPtr': '1 比特标志：拷贝自 [[ncclDevRedOpFull.scalarArgIsPtr]]，表示末尾的 `redOpArg` 是直接数值（`0`）还是设备显存指针（`1`）。',
        'regUsed': '1 比特标志：本次集合通信是否命中了**机内零拷贝注册缓冲**（IPC 或 NVLS 注册，由 `task->regBufType & (NCCL_IPC_REG_BUFFER | NCCL_NVLS_REG_BUFFER)` 设置，`src/enqueue.cc:321`）。',
        'netRegUsed': '1 比特标志：本次集合通信是否命中了**跨机网卡零拷贝注册缓冲**（`NCCL_NET_REG_BUFFER`，`src/enqueue.cc:319`）。',
        'oneNode': '1 比特标志：本通信器是不是**纯单机通信**（`comm->nNodes == 1`，`src/enqueue.cc:315`）。纯单机时部分算法可跳过跨机阶段。',
        'direct': '2 比特直连方向标志：仅在 **`NCCL_ALGO_COLLNET_DIRECT`** 算法下生效（`calcCollChunking()`，`src/enqueue.cc:2085-2090`）：当每通道字节数不大于 4 KB 时设为 `NCCL_P2P_READ (0x02)`（直接拉取），大于 4 KB 时设为 `NCCL_P2P_WRITE (0x01)`（直接推送）；其余算法置 `0`。',
        'isOneRPN': '1 比特标志：拷贝自 [[ncclComm.isOneRPN]]，表示是否每台物理节点只有 1 个 rank。',
        'profilerEnabled': '1 比特标志：是否启用 GPU 侧 Kernel 通道剖析计数（`ncclProfilerPluginLoaded() && (task->eActivationMask & ncclProfileKernelCh)`，`src/enqueue.cc:318`）。',
        'root': '根 rank 编号（`uint32_t`），用于 `Broadcast`（数据源）和 `Reduce`（归约结果汇聚目标），以及某些算法下的参考索引。',
        'recvbuff': '本 rank 的**接收缓冲区 GPU 显存地址**（`void*`）。',
        'sendbuff': '本 rank 的**发送缓冲区 GPU 显存地址**（`void*`）。',
        'sendbuffOffset': '当使用注册缓冲/IPC 零拷贝时，发送缓冲相对于已注册基址的**字节偏移量**（`uintptr_t`）。',
        'recvbuffOffset': '当使用注册缓冲/IPC 零拷贝时，接收缓冲相对于已注册基址的**字节偏移量**（`uintptr_t`）。',
        'sendbuffRmtAddrs': '指向 **GPU 显存**中 `uintptr_t` 数组的指针（来自 [[ncclPeerRegIpcAddr.devPeerRmtAddrs]]）：存放各本地对端发送缓冲的 IPC 远端基地址表，供零拷贝直连 kernel 查表访问。',
        'recvbuffRmtAddrs': '指向 **GPU 显存**中 `uintptr_t` 数组的指针：存放各本地对端接收缓冲的 IPC 远端基地址表。',
        'cbd': '【匿名 union 分支一】**连续字节分布（Continuous Byte Distribution，CBD）调度参数结构体**。用于 Ring、Tree、NVLS、PAT 等算法，支持把一个大任务在首尾通道按非均等余量平滑拼接。',
        'cbd.countLo': '首条通道 `channelLo` 负责处理的**元素个数**（`size_t`）。当本次任务从某条通道的“后半截”开始接续时，`countLo` 会小于中间通道的 `countMid`。',
        'cbd.countMid': '中间每一条完整通道（`channelLo + 1` 到 `channelHi - 1`）各自负责处理的**元素个数**（`size_t`）。',
        'cbd.countHi': '最后一条通道 `channelHi` 负责处理的**元素个数**（`size_t`）。若任务恰好跨整数条完整通道或只有 1 条通道，则可能为 `0`。',
        'cbd.chunkGrainsLo': '21 比特无符号整数：首条通道 `channelLo` 每次搬运的 chunk 大小，单位不是字节而是**协议颗粒数（grain，由 `ncclProtoGrainSize(protocol)` 定义：LL=16 B、Simple=512 B 等）**，GPU 用 `chunkGrainsLo * eltPerGrain` 还原成元素数（`src/include/device.h:333`）。',
        'cbd.chunkGrainsMid': '21 比特无符号整数：中间通道每次搬运的 chunk 颗粒数。',
        'cbd.chunkGrainsHi': '21 比特无符号整数：尾条通道 `channelHi` 每次搬运的 chunk 颗粒数。',
        'collnet': '【匿名 union 分支二】**CollNet 调度参数结构体**。CollNet Direct / Chain 下所有通道均分任务，无需区分首/中/尾三段。',
        'collnet.count': '整次集合通信的**总元素个数**（`size_t`，源码注释特别提醒：**未按通道切分**，由 GPU kernel 自己按通道号均分）。',
        'collnet.chunkCount': 'CollNet 每次搬运的单个 chunk **元素个数**（`uint32_t`，由 `chunkSize / ncclTypeSize(datatype)` 算出，`src/enqueue.cc:582`）。',
        'redOpArg': '拷贝自 [[ncclDevRedOpFull.scalarArg]] 的 64 位归约附带参数（PreMulSum 乘数/指针、SumPostDiv 除数或 MinMax 异或掩码）。',
    },
)

N[557] = dict(
    expect='ncclDevWorkCollReg',
    zh='带零拷贝注册缓冲表的集合工作单',
    brief='[[ncclDevWorkColl]] 的扩展版本（16 字节对齐），在末尾附带多播/直连注册缓冲指针数组，供 NVLS 零拷贝集合通信直接读写用户显存。',
    what=(
        '普通集合通信工作单 [[ncclDevWorkColl]] 已经足够跑大部分任务，但当集合通信命中 **NVLS 零拷贝缓冲注册**（`task->regBufType & NCCL_NVLS_REG_BUFFER`，`src/enqueue.cc:323-332`）时，'
        'GPU kernel 需要直接拿到注册好的多播输入/输出缓冲区地址（而不再通过常规中转缓冲）。\n\n'
        'NCCL 没有给所有普通任务都平白塞进这 3 个大指针数组浪费 4 KB kernel 参数空间，而是采用“按需派生”的设计：只有确实走 NVLS 注册路径时，才把 `workType` 设为 `ncclDevWorkTypeCollReg` 并发送更大的 `ncclDevWorkCollReg`。'
    ),
    life='在 `src/enqueue.cc:324-332` 和 `488-496` 中，当 `task->regBufType & NCCL_NVLS_REG_BUFFER` 时构造并替代 `ncclDevWorkColl` 写入 work 队列；GPU 侧在 `src/device/prims_simple.h:781,844` 中按 `ncclDevWorkCollReg*` 读取 `dnInputs`/`dnOutputs`。',
    m={
        'coll': '内嵌的标准集合通信工作单 [[ncclDevWorkColl]]（首成员实现 C 风格继承，GPU 代码可以把 `ncclDevWorkCollReg*` 直接当 `ncclDevWorkColl*` 访问公共字段）。',
        'dnInputs': '长度 `NCCL_MAX_DIRECT_ARITY + 1`（`8`）的指针数组：存放向下游/多播方向已注册的**输入缓冲区地址**。在 NVLS 零拷贝场景下（`src/enqueue.cc:326,490`），`dnInputs[0]` 填入已注册的多播发送缓冲地址，由 `prims_simple.h:844` 直接读取。',
        'dnOutputs': '长度 `NCCL_MAX_DIRECT_ARITY + 1`（`8`）的指针数组：存放向下游/多播方向已注册的**输出缓冲区地址**。NVLS 零拷贝场景下（`src/enqueue.cc:327,491`），`dnOutputs[0]` 填入已注册的多播接收缓冲地址，由 `prims_simple.h:781` 直接写入。',
        'upOutputs': '长度 `NCCL_MAX_DIRECT_ARITY + 1`（`8`）的指针数组：预留用于向上游方向直连的已注册输出缓冲区地址表（对齐 `dnInputs`/`dnOutputs` 结构）。',
    },
)

N[558] = dict(
    expect='ncclDevWorkType',
    zh='设备端工作单类型枚举',
    brief='1 字节枚举（`uint8_t`），用来告诉 GPU kernel：当前这批 [[ncclDevWorkBatch]] 里装的究竟是哪一种工作单结构体（以及每个工作单占多少字节）。',
    what=(
        'GPU kernel 从参数区或 Work FIFO 里按偏移取出一个工作单时，必须知道这段字节该按 [[ncclDevWorkP2p]]、[[ncclDevWorkColl]] 还是 [[ncclDevWorkCollReg]] 来解读，'
        '而且 [[ncclDevWorkBatch.offsetBitset]] 的每一格步长就是 `ncclDevWorkSize(type)`（`src/include/device.h:357-360`）。'
        '本枚举占 2 比特嵌在 [[ncclDevWorkBatch.workType]] 中。'
    ),
    life='由 `src/enqueue.cc` 构造 [[ncclWorkList]] 和 [[ncclDevWorkBatch]] 时写入，GPU 侧 `src/device/common.h` 拆批读取工作单时据此确定步长与解析类型。',
    m={
        'ncclDevWorkTypeP2p': '数值 `0`：工作单类型是点对点任务 [[ncclDevWorkP2p]]，单个工作单大小为 `sizeof(ncclDevWorkP2p)`。',
        'ncclDevWorkTypeColl': '数值 `1`：工作单类型是常规集合通信任务 [[ncclDevWorkColl]]，单个工作单大小为 `sizeof(ncclDevWorkColl)`。',
        'ncclDevWorkTypeCollReg': '数值 `2`：工作单类型是带 NVLS 注册缓冲指针表的集合通信任务 [[ncclDevWorkCollReg]]，单个工作单大小为 `sizeof(ncclDevWorkCollReg)`。',
    },
)

N[559] = dict(
    expect='ncclDevWorkBatch',
    zh='GPU 单通道工作批次描述符',
    key=True,
    brief='描述“某一条通道上可由同一个设备函数连续执行的一批工作单”的索引头（16 字节），在 kernel 参数区里组成每条通道的批次链表。',
    what=(
        '一次 `ncclGroupStart/End` 可能塞进了几十个不同大小的 `AllReduce`、`AllGather` 和 `Send/Recv`，并且每个任务覆盖的通道范围各不相同。'
        '为了只发射**一次** GPU kernel 就把这几十个任务全干完，NCCL 引入了“批次（Batch）”索引结构：\n\n'
        '在 [[ncclDevKernelArgs]] 后面紧跟着一个 `ncclDevWorkBatch batches[]` 数组：\n'
        '- 假设这次发射启用了 `K` 条通道，那么数组前 `K` 项 `batches[0 .. K-1]` 分别是这 `K` 条通道的**第一批活**（第 `blockIdx.x` 个线程块直接读 `batches[blockIdx.x]`）；\n'
        '- 如果某条通道还有第二批、第三批活，就顺着 `nextJump` 往后跳到 `batches[curIdx + nextJump]`，直到 `nextJump == 0` 结束；\n'
        '- 每一批里通过 `funcId` 指定要调用哪个设备端算法实现，再用 `offsetBase` + 64 位位图 `offsetBitset` 精准圈出 Work 缓冲区里属于**本通道**的那几个工作单——同一批工作单只需存一份，不同通道靠各自的 `offsetBitset` 挑出自己要干的子集，极其省空间！'
    ),
    life='由 `addWorkBatchToPlan()`（`src/enqueue.cc`）在规划阶段组装进 [[ncclWorkBatchList]]，发射前紧凑平铺到 `ncclDevKernelArgs` 末尾；GPU 侧 `src/device/common.h` 的主调度循环逐批读取并分发给对应 `RunWorkBatch` 执行。',
    analogy='就像车间里发给每条流水线（每个线程块）的“派工目录卡”：每张卡写着“用哪套模具（`funcId`）、去仓库几号货架（`offsetBase`）、按这张 64 格勾选单（`offsetBitset`）拿属于你的那几箱料，干完按卡上的跳号（`nextJump`）去看下一张目录卡”。',
    m={
        'nextJump': '14 比特无符号整数：指向本通道**下一批**工作在 `batches[]` 数组中的相对偏移量。`0` 表示这是本通道最后一批活（到此结束）；大于 `0` 表示下一批位于 `batches[当前下标 + nextJump]`。',
        'nextExtends': '1 比特标志：表示下一批（`thisIndex + nextJump`）是否与本批**属于同一个逻辑大集合，应当合并继续处理**（当同一 `funcId` 的工作单跨度超过 64 位 `offsetBitset` 或单批上限 `NCCL_MAX_DEV_WORK_BATCH_BYTES = 1024` 时，拆成连续两批并把前一批的 `nextExtends` 置 `1`）。',
        'workType': '2 比特无符号整数：本批包含的工作单类型（[[ncclDevWorkType]]：`P2p` / `Coll` / `CollReg`），决定每个工作单的字节步长 `workSize`。',
        'funcId': '15 比特无符号整数：**设备端通信函数编号**（对应编译好的 `(func, redOp, datatype, algo, proto)` 模板特化表下标），GPU kernel 据此跳转到对应的 [[RunWorkBatch]] 特化实现。',
        'flags': '匿名 union 视角：把上面的 `nextJump`、`nextExtends`、`workType`、`funcId` 四个位域合看成一个完整的 32 位 `uint32_t`。源码注释解释这样写是为了提示 NVCC 编译器生成最优的单条 32 位 SASS 加载/存储指令。',
        'offsetBase': '32 位滚动起始偏移（`uint32_t`，单位：字节）：本批工作单在 Work 缓冲区（参数内联区、Work FIFO 或持久缓冲）里的起始字节偏移。GPU 访存时会拿它与 [[ncclDevKernelArgs.workMask]] 按位与实现环形 FIFO 自动回绕。',
        'offsetBitset': '64 位位图（`uint64_t`）：精准标记本批中**哪些工作单属于当前通道**。如果第 `i` 位（`0 ~ 63`）为 `1`，就代表在偏移 `offsetBase + i * sizeof(工作单类型)` 处有一个归本通道执行的工作单（`src/device/common.h:217`）。',
    },
)

# ==============================================================================
# 5. GPU 侧总入口与内核参数（ncclDevProfiler, ncclKernelComm, ncclKernelCommAndChannels, ncclDevWorkStorageType, ncclDevKernelArgs, ncclDevKernelArgsStorage）
# ==============================================================================

N[564] = dict(
    expect='ncclDevProfiler',
    zh='GPU 侧通道剖析时间戳环形缓冲',
    brief='分配在锁页主机内存中的 64 格环形记录表：GPU kernel 往里写每个 work 的序号和 GPU 全局时钟戳，CPU Proxy 线程轮询读出上报给 Profiler 插件。',
    what=(
        '外部 Profiler 插件想要精确知道“某条通道上的某次集合通信，在 **GPU 硬件上**究竟是哪一纳秒开始、哪一纳秒结束的”。'
        'GPU 不能直接调用 CPU 上的 Profiler 插件函数，因此 NCCL 在 `devCommSetup()`（`src/init.cc:566-571`）用锁页主机内存为每条通道分配了两个 `ncclDevProfiler`：`workStarted[c]` 和 `workCompleted[c]`。\n\n'
        '运行流转非常直观：\n'
        '1. **GPU 写**（`src/device/common.h:316-323`）：通道开始/完成第 `wc` 个 work 时，往 `data[wc % 64]` 里先后写入 `timestamp = globaltimer()` 和 `counter = wc`；\n'
        '2. **CPU Proxy 读**（`src/transport/profiler.cc:33-42`）：Proxy 线程轮询看到 `counter >= 期望序号` 时，立刻把 `timestamp` 交给 Profiler 插件的 `startEvent`/`stopEvent`！'
    ),
    life='由 `devCommSetup()`（`src/init.cc:566-567`）按 `MAXCHANNELS`（64）个元素通过 `ncclCudaHostCalloc` 分配在锁页主机内存中，地址同时挂在 `comm->profiler.workStarted`/`workCompleted` 和 `ncclKernelComm.workStarted`/`workCompleted` 上；通信器销毁时通过 `ncclCommPushCudaHostFree` 释放。',
    m={
        'data': '长度 `MAX_PROFILER_EVENTS_PER_CHANNEL`（`64`）的匿名结构体环形数组：按 `workCounter % 64` 槽位循环存放每条通道最近 64 个 GPU work 事件的计数与时间戳。',
        'data.counter': '64 位单调递增的 **work 事件序号**（`uint64_t`），来自 [[ncclDevChannel.workCounter]]。GPU 先写 `timestamp` 再写 `counter`；Proxy 线程轮询它达到预期值 `sub->base` 时即确认该槽位的新时间戳已就绪（`src/transport/profiler.cc:35,40`）。',
        'data.timestamp': '64 位 **GPU 硬件全局时钟时间戳**（`uint64_t`，单位：纳秒，由 PTX 指令 `globaltimer()` 读出，`src/device/common.h:316,322`），用于精准标定该通道 kernel 工作步的起止时间。',
    },
)

N[566] = dict(
    expect='ncclKernelComm',
    zh='GPU 侧精简版通信器',
    key=True,
    brief='[[ncclComm]] 在 **GPU 显存**中的“一页速查卡”：只保留 GPU kernel 执行通信时真正需要的 13 个核心字段。',
    what=(
        'Host 侧的 [[ncclComm]] 有 158 个成员，体积庞大且大部分只给 CPU 用；而 GPU 上成千上万个线程每次启动 kernel 时都要快速把通信器基本信息载入片上共享内存 `ncclShmem.comm`。\n\n'
        '因此 NCCL 把 GPU 干活必需的最小子集抽出来做成 `ncclKernelComm`：我的 `rank`/`nRanks`/`node`/`nNodes`、各协议缓冲大小、中止旗地址 `abortFlag`、64 条设备通道数组指针 `channels`、rank 映射表以及剖析器缓冲地址。'
        '在显存里它总是作为 [[ncclKernelCommAndChannels.comm]] 和 64 条通道紧挨着一起分配，地址保存在 [[ncclComm.devComm]]，每次发射 kernel 时放进 [[ncclDevKernelArgs.comm]] 传给 GPU。'
    ),
    life='在 `devCommSetup()`（`src/init.cc:498-595`）中在 CPU 栈上填好 `tmpCommAndChans.comm`，异步拷贝到 GPU 显存上的 `devCommAndChans`；通信器销毁时通过 `ncclCommPushCudaFree` 随 [[ncclKernelCommAndChannels]] 一同释放。',
    analogy='[[ncclComm]] 是 CPU 总指挥手里厚厚的一整套《参会总手册》，`ncclKernelComm` 则是印好塑封、发给前线 GPU 士兵口袋里的一张《单页速查卡》——只印着学号、人数、紧急中止灯在哪、以及 64 条通道入口地图。',
    m={
        'rank': '当前 GPU 在本通信器中的全局 rank 编号（拷贝自 [[ncclComm.rank]]）。',
        'nRanks': '本通信器的总 rank 数（拷贝自 [[ncclComm.nRanks]]）。',
        'node': '当前 GPU 所在的物理节点编号（拷贝自 [[ncclComm.node]]）。',
        'nNodes': '本通信器的总物理节点数（拷贝自 [[ncclComm.nNodes]]）。',
        'buffSizes': '长度 `NCCL_NUM_PROTOCOLS`（3）的 `int` 数组：LL / LL128 / Simple 三种协议每条连接的环形 FIFO 缓冲区总字节数（拷贝自 [[ncclComm.buffSizes]]）。',
        'p2pChunkSize': 'P2P 通信单次搬运分块基准字节数（拷贝自 [[ncclComm.p2pChunkSize]]）。',
        'isAllNvlink': '整型标志（0/1）：通信器机内 GPU 是否全部经由 NVLink 直连（拷贝自 [[ncclComm.isAllNvlink]]）。',
        'collNetDenseToUserRank': '指向 **GPU 显存**中 `int[nRanks]` 数组的指针（在 `src/init.cc:574-576` 从 [[ncclComm.collNetDenseToUserRank]] 拷入显存；未用 CollNet 时为 `NULL`），供 CollNet Direct kernel 把紧凑序号翻译回用户 rank。',
        'abortFlag': '指向锁页主机内存中 `uint32_t` 的 **`volatile` 指针**（即 [[ncclComm.abortFlagDev]]）。GPU kernel 在等待对端数据的轮询循环里会周期性读取它（`volatile` 阻止编译器优化缓存），一旦看到非 `0` 立即跳出终止 kernel，防止死锁把整张卡拖死。',
        'channels': '指向 **GPU 显存**中 64 条设备侧通道数组（`struct ncclDevChannel[MAXCHANNELS]`）的指针，实际指向紧跟在自己后面的 [[ncclKernelCommAndChannels.channels]]。',
        'rankToLocalRank': '指向 **GPU 显存**中 `int[nRanks]` 数组的指针（`src/init.cc:514-516` 从 [[ncclComm.rankToLocalRank]] 拷入显存），让 GPU kernel 能直接把任意全局 rank 翻译成机内本地 rank（常用于索引 IPC 远端地址表）。',
        'workStarted': '指向锁页主机内存中 `struct ncclDevProfiler[MAXCHANNELS]` 数组的指针（`src/init.cc:568`），GPU 每条通道开始执行 work 时往 `workStarted[channelId]` 写入开始时间戳。',
        'workCompleted': '指向锁页主机内存中 `struct ncclDevProfiler[MAXCHANNELS]` 数组的指针（`src/init.cc:569`），GPU 每条通道完成 work 时往 `workCompleted[channelId]` 写入结束时间戳。',
    },
)

N[567] = dict(
    expect='ncclKernelCommAndChannels',
    zh='GPU 侧通信器与 64 通道合并块',
    brief='把 [[ncclKernelComm]] 和 64 条 [[ncclDevChannel]] 合并在同一块连续 GPU 显存里（16 字节对齐），实现一次分配、一次拷贝、一次释放。',
    what=(
        '如果在 GPU 显存里把 `ncclKernelComm` 和 `channels[64]` 分两次 `cudaMalloc` 分配，不仅增加两次驱动调用和两次拷贝，释放时还要分别追踪两个指针。\n\n'
        'NCCL 直接把它们包进同一个结构体 `ncclKernelCommAndChannels`：在 `devCommSetup()`（`src/init.cc:503-590`）里一次 `ncclCudaCallocAsync` 申请整块显存，'
        '让 `comm.channels = &devCommAndChans->channels[0]`，然后一次 `ncclCudaMemcpyAsync` 整块拷进 GPU 显存，并把 `&devCommAndChans->comm` 赋给 [[ncclComm.devComm]]。'
        'GPU 侧 `src/device/common.h:326,354` 也利用这个固定内存布局，直接把 `ncclShmem.args.comm` 强转成 `ncclKernelCommAndChannels*` 访问通道的 `workCounter`。'
    ),
    life='在 `devCommSetup()`（`src/init.cc:503`）中按单实例在 GPU 显存分配并经 `ncclCommPushCudaFree` 登记到通信器销毁清单，通信器销毁时一次性释放。',
    m={
        'comm': '内嵌的 GPU 侧精简版通信器 [[ncclKernelComm]]，位于结构体最开头（因此 `&x->comm` 的地址与 `&x` 完全相同，`comm->devComm` 指向的就是这里）。',
        'channels': '长度 `MAXCHANNELS`（64）的 [[ncclDevChannel]] 内嵌数组，紧挨在 `comm` 后面连续存放全部 64 条设备侧通道；`comm.channels` 就指向这个数组的首元素。',
    },
)

N[568] = dict(
    expect='ncclDevWorkStorageType',
    zh='设备端工作单存放位置枚举',
    brief='1 字节枚举（`uint8_t`），告诉 GPU kernel：本次发射的所有工作单（`ncclDevWork*`）到底存放在 3 种存储位置的哪一种。',
    what=(
        'Host 组装好若干 [[ncclDevWorkColl]] / [[ncclDevWorkP2p]] 工作单后，需要选一个最合适的地方把它们递给 GPU，不同场景各有最优解：\n'
        '1. **小而少（常见非图场景）→ `Args`**：直接紧贴着 [[ncclDevWorkBatch]] 塞进 4 KB 的 kernel 启动参数里，GPU 从常量内存直接读，**零额外显存读写、延迟最低**；\n'
        '2. **大而多（超过 4 KB 参数上限）→ `Fifo`**：写进通信器预分配的环形缓冲 [[ncclComm.workFifoBuf]]（支持 GDRCopy 写合并直写显存），kernel 参数里只传基址和回绕掩码；\n'
        '3. **CUDA Graph 捕获（会被反复回放多次）→ `Persistent`**：绝不能放进会被后续任务覆盖的环形 FIFO，必须放进经由 `comm->memPool` 单独分配的持久化显存块，直到整个 CUDA Graph 销毁才回收。\n\n'
        '本枚举存入 [[ncclDevKernelArgs.workStorageType]]，GPU 在 `src/device/common.h:213` 据此决定去哪里读工作单。'
    ),
    life='由 `scheduleCollTasksToPlan()` / `ncclLaunchPrepare()`（`src/enqueue.cc:192,1435`）根据是否持久化（`plan->persistent`）和总字节数是否装得进 `workArgsBytes` 自动选择，写入 `plan->workStorageType` 和 `plan->kernelArgs->workStorageType`。',
    m={
        'ncclDevWorkStorageTypeArgs': '数值 `0`：**直接内联存放在 kernel 参数区**（[[ncclDevKernelArgsStorage]] 内部，紧跟在 `batches[]` 之后）。最快、无额外显存分配，但受限于 4 KB 参数容量上限（`src/enqueue.cc:192`）。',
        'ncclDevWorkStorageTypeFifo': '数值 `1`：**存放在通信器的环形 Work FIFO 缓冲区**（[[ncclComm.workFifoBufDev]]）中。工作单总大小装不下 4 KB 参数区且不是 CUDA Graph 持久化计划时选用，GPU 读地址时按 [[ncclDevKernelArgs.workMask]] 自动环形回绕。',
        'ncclDevWorkStorageTypePersistent': '数值 `2`：**存放在专为本次持久化计划（CUDA Graph 捕获）分配的独立 GPU 显存块中**（通过 `cudaMallocAsync` 从 [[ncclComm.memPool]] 分配，`src/enqueue.cc:1234,1435`）。保证 CUDA Graph 重复回放成千上万次时工作单内容永远不被覆盖，直到 Graph 销毁才释放。',
    },
)

N[569] = dict(
    expect='ncclDevKernelArgs',
    zh='GPU 内核启动参数头',
    key=True,
    brief='所有传统 NCCL 集合/P2P GPU kernel 的统一入口参数头（16 字节对齐），后面紧跟各通道的 [[ncclDevWorkBatch]] 数组及可选内联工作单。',
    what=(
        '当你启动一个 NCCL GPU kernel 时，CPU 传给 GPU 的**唯一参数块**就是一个装在 [[ncclDevKernelArgsStorage]] 里的 `ncclDevKernelArgs`（外加紧跟在其后的变长负载），内存顺序依次为：\n'
        '- 第一段：`ncclDevKernelArgs` 固定参数头（含通信器指针、通道掩码与工作单位置）；\n'
        '- 第二段：各激活通道的 [[ncclDevWorkBatch]] `batches[]` 批次索引数组；\n'
        '- 第三段（仅 `Args` 模式）：直接内联在尾部的 `ncclDevWork*` 工作单。\n\n'
        'GPU 上第 `blockIdx.x` 个线程块一启动（`src/device/common.h`）：\n'
        '1. 用 `channelMask` 查出自己对应哪一条逻辑通道 `channelId`；\n'
        '2. 沿 `comm` 指针加载 [[ncclKernelComm]] 和自己的 [[ncclDevChannel]] 到片上共享内存；\n'
        '3. 从紧跟在参数头后面的 `batches[blockIdx.x]` 拿到自己的第一批活，根据 `workStorageType`、`workBuf` 和 `workMask` 取出具体的工作单开始搬运数据！'
    ),
    life='每次构建 [[ncclKernelPlan]] 时在 `src/enqueue.cc` 的 `finishPlan()` / `uploadWork()` 中填充（位于 `plan->kernelArgs` 指向的 4 KB 缓冲头部），随 `cuLaunchKernelEx()` / `cudaLaunchKernel()` 传值拷贝进 GPU 常量参数内存。',
    analogy='就像寄给 GPU 整个施工队的一张“总施工令封皮”：封面上写着项目部地址（`comm`）、今天哪几支小队出勤（`channelMask`）、施工图纸放哪（`workStorageType` + `workBuf` + `workMask`），翻开封皮紧跟着就是每支小队的派工目录（`batches[]`）。',
    m={
        'comm': '指向 GPU 显存中设备侧精简通信器 [[ncclKernelComm]] 的指针（即 [[ncclComm.devComm]]）。GPU kernel 通过它访问 rank、通道数组 `channels[]`、中止旗 `abortFlag` 和剖析缓冲。',
        'channelMask': '64 位通道激活位图（`uint64_t`）：第 `c` 位为 `1` 表示本次 kernel 发射中第 `c` 条通道有工作。启动的 CUDA 网格大小 `grid.x` 恰好等于 `channelMask` 里 `1` 的个数；第 `blockIdx.x` 个线程块通过找第 `blockIdx.x` 个置 `1` 的位来确定自己的真实 `channelId`。',
        'workStorageType': '枚举 [[ncclDevWorkStorageType]]：指明本次发射的 `ncclDevWork*` 工作单存放在 `Args`（参数内联）、`Fifo`（环形 Work FIFO）还是 `Persistent`（持久化显存）中。',
        'workMask': '32 位地址回绕掩码（`uint32_t`，由 `src/enqueue.cc:1187` 设为 `fifoMask`）：GPU 读工作单时通过 `((batch.offsetBase + srcWork * workSize + packInWork * 16) & workMask)` 计算实际字节偏移（`src/device/common.h:217`）。在 `Fifo` 模式下它等于 `workFifoBytes - 1` 实现环形缓冲区自动取模回绕；在 `Persistent` / `Args` 模式下为全 1（不回绕）。',
        'workBuf': '指向存放工作单的 **GPU 可见缓冲区基地址**（`void*`）。`Fifo` 模式下指向 [[ncclComm.workFifoBufDev]]；`Persistent` 模式下指向为该 CUDA Graph 计划单独分配的持久显存块；`Args` 模式下工作单直接内联在参数区尾部，不使用此指针。',
    },
)

N[570] = dict(
    expect='ncclDevKernelArgsStorage',
    zh='固定容量 GPU 内核参数容器模板',
    brief='把 [[ncclDevKernelArgs]] 参数头与后续变长负载打包进一块固定大小（`capacity` 字节，16 字节对齐）的统一传值容器模板。',
    what=(
        'CUDA 的 `__global__` 核函数不能直接接收 C 语言的变长柔性数组作为传值参数——编译器必须在编译期确切知道参数结构体的 `sizeof` 大小。\n\n'
        'NCCL 用这个模板类 `ncclDevKernelArgsStorage`（带非类型模板参数 `capacity`）完美绕过了这个限制（目前在 `src/include/device.h:468` 实例化了 4 KB 版本 `ncclDevKernelArgs4K`，容量为 `4096` 字节）：\n'
        '- 通过匿名 `union`，让这块 4096 字节的内存既能按结构体头 `args`（[[ncclDevKernelArgs]]）读取前几个固定字段，又能作为原始 16 字节块数组 `storage[]` 把紧跟在头部后面的 `ncclDevWorkBatch[]` 和内联 `ncclDevWork*` 一次性按值传递给 GPU kernel！'
    ),
    life='作为 NCCL 集合/P2P GPU 核函数 `ncclDevKernel_Generic` 等的形参类型（`ncclDevKernelArgs4K`）；Host 侧只需按实际用到的 `plan->kernelArgsSize` 组装并传给 `cuLaunchKernelEx`，GPU 侧直接读取其前部的 `args` 与后部偏移。',
    m={
        'args': '匿名 union 视角一：把这块容器的开头按 [[ncclDevKernelArgs]] 参数头结构体解析，方便直接读取 `args.comm`、`args.channelMask`、`args.workStorageType` 等字段。',
        'storage': '匿名 union 视角二：把整块容量为 `capacity` 字节（如 4096 字节）的空间按 `ulong2`（每个 16 字节，保证 16 字节对齐与高效向量拷贝）数组看待，用来承载紧跟在 `args` 头部之后的 `batches[]` 批次数组与内联工作单原始字节。',
    },
)
