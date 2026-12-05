# NCCL 2.32.6 传输中转缓冲区：申请、注册和 GPU 读写

源码对应 `源码分析/NCCL-2.32.6-中文图解` 分支的 `55c96d650712e73f99aa750b184130e824c57177`。先看一条有方向的连接 `rank A → rank B`。两端各有一个 connector，A 的 GPU 从自己的 send connector 找发送地址，B 的 GPU 从自己的 recv connector 找接收地址。P2P 和 SHM 可以让两端访问同一块中转内存。NET 通常给两端各准备一块，网络搬运发生在两块之间。COL 让集合网络插件处理收发区，NVLS 让 GPU 通过多播映射归约和广播。

## 1. 先分清申请、映射和注册

| 动作 | 解决的问题 | 结果保存在哪里 |
|---|---|---|
| 申请内部中转缓冲区 | 给协议数据及进度控制分配存储 | GPU 显存、锁页主机内存、共享主机内存或 NVLS 本地显存 |
| 导出及映射 | 让另一 GPU、进程或多播组能访问该内存 | IPC 描述符、CUDA 内存句柄和当前地址空间的可访问指针 |
| 注册网络内存 | 让网络后端能用这段地址发起收发。对于 InfiniBand verbs 后端，涉及 Memory Region（MR，内存区域） | Proxy 的 `mhandles[]` 等成员 |
| 发布 GPU 连接描述 | 告诉 kernel 该使用哪个协议地址、进度地址和步长 | device 侧 `ncclDevChannelPeer.send[]/recv[]` 中的 `ncclConnInfo` |
| `ncclCommRegister` | 将应用传入的用户 buffer 登记到 communicator 的注册缓存，供符合条件的操作后续选择 | 用户 buffer 的注册记录。具体 IPC 映射、网络注册或 NVLS 绑定由对应路径按条件执行 |

本文以**普通中转数据路径**为主。从源码可以看到，`ncclCommRegister` 的入口调用 `ncclRegister`，内部连接的申请则从 transport 的 setup 或 connect 进入。表中的「协议缓冲」指 `buffs[protocol]` 代表的数据区。「FIFO 槽」指循环复用的数据位置。`connFifo[slot]` 记录字节长度或偏移，属于控制信息。主机用于提交 kernel work 的 Work FIFO 是另一块存储。[连接字段](../../src/include/device.h#L104) · [用户缓冲区注册入口](../../src/register/register.cc#L151) · [Work FIFO](03-execution.md)

| `ncclTransport` 实例 | 怎样接入 | 数据中转位置 |
|---|---|---|
| P2P | 普通连接按拓扑选中 | 通常是 B 的显存。Simple Read 使用 A 的显存。拓扑也可能指定中间 GPU |
| SHM | 普通连接按同主机、共享内存可用性等条件选中 | A 或 B 创建的主机共享段，双方 GPU 访问同一数据区 |
| NET | 普通连接选到网络，实际网络由 Net 插件提供 | 两端各自的显存或锁页主机内存，可能使用共享池 |
| COL | CollNet 专用入口在参与的 head 上接到虚拟 peer `comm->nRanks` | Proxy 共享的 Simple 池，分发送区和接收区 |
| NVLS | 专用入口建立多播组和每个 head 的虚拟 peer | 每个 GPU 本地显存，与多播地址关联 |

`ncclTransport` 由 `name`、`canConnect` 和两张 `ncclTransportComm` 函数表组成，分别处理 send 和 recv。普通 `selectTransport` 依序尝试 P2P、SHM、NET、COL，找到可用实现即设置 `connector->transportComm` 并调用 `setup`。COL 的普通 `canConnect` 恒返回 0，NVLS 的实例在该数组外。[结构体](../../src/include/transport.h#L132) · [选择顺序](../../src/transport.cc#L15) · [COL 判定](../../src/transport/coll_net.cc#L143) · [NVLS 实例](../../src/transport/nvls.cc#L38)

## 2. 公共路径：Host 写字段，GPU 如何找到它们

![Host 如何把连接描述交给 GPU](figures/staging-connector.svg)

1. **建立两张 peer 表。** `initChannel` 组织 Host 的 `channel->peers`，每个条目持有 send/recv 的 `ncclConnector`。GPU 的 `channel->devPeers` 指向 `ncclDevChannelPeer`，这里只保留 send/recv 的 `ncclConnInfo`。Host 另存 `devPeersHostPtr[peer]`，这样它知道应把描述符写到哪个 GPU 地址。[peer 表分配](../../src/channel.cc#L93) · [GPU peer 定义](../../src/include/device.h#L399)
2. **把连接接好。** 普通路径在 `ncclTransportP2pSetup` 调用两端的 transport setup，通过 Bootstrap 交换 `ncclConnect`，随后轮询 connect 到成功。成功后发送项复制到 `&devPeersHostPtr[sendPeer]->send[connIndex]`，接收项复制到 `&devPeersHostPtr[recvPeer]->recv[connIndex]`，源地址都是 `&conn->conn`。这里 H2D 复制的大小恒为 `sizeof(struct ncclConnInfo)`，运行时数据仍在描述符指向的内存。函数末尾让内部 `deviceStream` 等待 `hostStream`，launch 路径再建立所需的 stream 依赖。[连接信息交换](../../src/transport.cc#L140-L220) · [发送和接收 H2D](../../src/transport.cc#L244-L282) · [内部 stream 顺序](../../src/transport.cc#L361) · [kernel launch 依赖](../../src/enqueue/enqueue.cc#L1854-L1866)
3. **让 kernel 找到这张表。** `devCommSetup` 把 `channel->devPeers` 放进 GPU channel 的 `peers` 字段。`plan->kernelArgs->comm = comm->devComm` 让 kernel 找到 GPU communicator。kernel 根据 `channelMask` 算出 `channelId` 并将该 channel 描述读入 `ncclShmem.channel`。算法把 peer 编号和 `connIndexSend/Recv` 交给原语，原语再读该 GPU peer 的 `send[]/recv[]`。[初始化 device communicator](../../src/init.cc#L714-L748) · [填 channel.peers](../../src/init.cc#L832-L847) · [提交 kernelArgs](../../src/enqueue/enqueue.cc#L262) · [GPU 加载 channel](../../src/device/common.h#L424-L469) · [原语取 peer](../../src/device/prims_simple.h#L684-L704)

### Simple 原语如何收到一段数据

- `loadSendConn` 读 `peer->send[connIndex]`。发送等待角色看 `head` 中的可复用额度，发布角色在写完数据后推进 `tail`。`loadRecvConn` 读 `peer->recv[connIndex]`。接收等待角色看 `tail` 是否到达目标 step，发布角色处理完后推进 `head`。普通 P2P/SHM 的计数由两端 GPU 共享。NET/COL 两端各自与本地 Proxy 交换进度。[接收字段](../../src/device/prims_simple.h#L483-L535) · [发送字段](../../src/device/prims_simple.h#L537-L581)
- `waitPeer` 检查 `step + StepPerSlice`，取 `slot = step % NCCL_STEPS`。普通固定槽使用字节地址 `conn.buffs[NCCL_PROTO_SIMPLE] + slot × conn.stepSize`。共享池模式使用 `connFifo[slot].offset` 指定的字节偏移。函数中 `connEltsFifo` 是 `T*`，因此偏移除以 `sizeof(T)` 后再加。发送在有 FIFO 元数据时写入 `size = nelts × sizeof(T)`。[等待、寻址与长度](../../src/device/prims_simple.h#L104-L165)
- 原语将槽地址填进 `ncclShmem.groups[group].srcs/dsts`，随后按当前操作做复制或归约。发送的发布角色在条件满足时执行 system scope fence，再更新进度。循环走到相同槽号时，绝对 step 仍持续递增。[处理 slice](../../src/device/prims_simple.h#L220-L283) · [发布进度](../../src/device/prims_simple.h#L168-L177)

**算例。** 普通 Simple 固定槽，假设默认协议缓冲为 4 MiB，`NCCL_STEPS=8`，则 `conn.stepSize=524288 B`。基址为 `conn.buffs[NCCL_PROTO_SIMPLE]` 时，`step=10` 使用槽 2，起点为基址加 `1048576 B`。例如本次只写 1024 个 FP32，则有效长度是 4096 B。有 `connFifo` 时记录 4096，槽的起点仍按步长或共享池偏移计算。若 `StepPerSlice=2`，这一轮发布到 step 12。[默认容量](../../src/init.cc#L1008-L1030) · [槽数量](../../src/include/device.h#L26) · [Ring Simple slice 配置](../../src/include/coll_sizes.h#L16)

**LL 与 LL128。** LL（Low Latency，低延迟）和 LL128 用各自的 `buffs[p]` 和 `comm.buffSizes[p] / NCCL_STEPS` 计算槽。LL 按 `ncclLLFifoLine` 计步并检查每行的两个 flag，LL128 按 `uint64_t` 计步并检查负责 flag 的线程读到的尾部标志。发送角色写入带进度的 flag，接收角色据此判断数据已到达。下文的数据流图优先用 Simple 展开。[LL 装载及等待](../../src/device/prims_ll.h#L312-L357) · [LL 行检查](../../src/device/prims_ll.h#L102-L117) · [LL128 装载](../../src/device/prims_ll128.h#L335-L383) · [LL128 行检查](../../src/device/prims_ll128.h#L190-L213)

## 3. P2P：让 GPU 访问 GPU 中转区

![P2P Write 和 Simple Read 的缓冲区放置](figures/staging-p2p.svg)

### 申请和映射

1. `p2pSendSetup` 和 `p2pRecvSetup` 调用 `p2pGetInfo`，由拓扑及 `NCCL_P2P_READ_ENABLE` 决定读写选择，图连接的 `connIndex == 1` 强制 Write。Write 时，发送块只需 `sizeof(ncclSendMem)`，接收块为 `sizeof(ncclRecvMem) + Σ buffSizes[p]`。Read 时，从接收块移出 Simple 区，加到发送块末尾。两端按 `CUDA_IPC_MIN` 做对齐。[判定和发送大小](../../src/transport/p2p.cc#L340-L425) · [接收大小](../../src/transport/p2p.cc#L485-L508)
2. 本地连接把申请发给 `info->rank` 的 Proxy。通常该 rank 是本端，拓扑指定 `intermediateRank` 时由中间 rank 持有相应分配。`p2p*ProxySetup` 调 `ncclP2pAllocateShareableBuffer`，返回 `ncclP2pBuff.directPtr/size/ipcDesc`。cuMem 路径申请并导出或保留 CUDA 内存句柄。传统路径用 `ncclCudaCalloc`，需要跨进程共享时导出 CUDA IPC 句柄。设备 P2P 访问使用 CUDA 映射，普通连接的这段申请没有 NIC MR。[Proxy 目标和资源](../../src/transport/p2p.cc#L428-L480) · [实际分配](../../src/transport/p2p.cc#L224-L267) · [Proxy 回包](../../src/transport/p2p.cc#L697-L760)
3. `p2pMap` 按进程和设备关系给调用端一个 GPU 可用的地址。同进程同设备可直接取 `directPtr`。同进程跨 GPU 的传统路径开启 peer access 后使用 `directPtr`，cuMem 路径映射保留的句柄。跨进程通过 `ncclP2pImportShareableBuffer` 导入并保留本地映射地址供释放。[p2pMap](../../src/transport/p2p.cc#L358-L399) · [IPC 导入](../../src/transport/p2p.cc#L273-L335)

### 赋值、传给 GPU、实际读写

下表用未经过中间 GPU 的 A→B 表达。带中间 GPU 时，依然按 `p2pMap` 的结果找实际地址。

| 字段 | A 的 `send->conn` | B 的 `recv->conn` |
|---|---|---|
| Write 或 LL/LL128 的 `buffs[p]` | 映射后的 B 接收块，`(char*)(remDevMem + 1)` 再加协议偏移 | B 本地接收块，`(char*)(resources->recvDevMem + 1)` 再加相同偏移 |
| Read 的 `buffs[NCCL_PROTO_SIMPLE]` | `(char*)(resources->sendDevMem + 1)`，A 本地发送块 | `(char*)(remDevMem + 1)`，B 对 A 发送块的映射 |
| `head`、`tail` | 本地 `sendDevMem->head`、B 接收块的 `tail` | A 发送块的 `head`、本地接收块的 `tail` |
| `ptrExchange`、`redOpArgExchange` | A 的 `ncclSendMem` 中的交换区 | 同一交换区的映射，按 direct 路径所需使用 |

`p2pSendConnect/p2pRecvConnect` 填表并经第 2 节的 H2D 路径发布。普通 GPU 传输阶段由两端 GPU 运行对应协议原语。比如 Write 时，A 的 `connEltsFifo` 已经指向 B 的显存，A 直接写数据并发布进度，B 用自己的别名读同一槽。Read 时，B 用映射从 A 的槽拉取数据。此处的 P2P Read 说明内部 Simple FIFO 的放置。用户缓冲区的 direct read/write 还取决于 work 的 IPC 注册标志及设备原语分支。退出时 connector 释放导入映射，Proxy 释放持有的分配。[send connect](../../src/transport/p2p.cc#L552-L593) · [recv connect](../../src/transport/p2p.cc#L595-L633) · [用户地址选择](../../src/device/prims_simple.h#L827-L923) · [映射与所有者回收](../../src/transport/p2p.cc#L636-L693) · [Proxy 回收](../../src/transport/p2p.cc#L793-L853)

### P2P 的 Copy Engine 分支

![P2P Copy Engine 传输和通知](figures/staging-p2p-ce.svg)

`NCCL_P2P_USE_CUDA_MEMCPY` 启用发送 Proxy 的 connect/progress 回调。发送 Proxy setup 分配 `ceDevBuff`（Simple 显存）、`ceRecvMem`（GPU 可访问的锁页控制区）和共享的 `sendMem/recvMem` 控制段。普通接收 Setup 仍申请 B 的接收区。`p2pSendConnect` 先把 B 的 Simple 地址交给 Proxy，保存为 `proxyInfo->recvFifo`，再把 `send->conn.buffs[NCCL_PROTO_SIMPLE]` 改成 `ceDevBuff`。B 的 `recv->conn.buffs` 仍指向 B 的接收区，`head/tail` 改为共享控制段的映射。发送 Proxy 查 `ceRecvMem->tail` 和当前槽 `size`，提交 device-to-device copy，事件完成后才推进 B 所见的 `tail`。该复制推进只处理 Simple。本分支另有面向集合操作的 [Copy Engine AllGather](15-copy-engine-allgather.md)。[参数与回调](../../src/transport/p2p.cc#L1505-L1522) · [Proxy 分配](../../src/transport/p2p.cc#L697-L719) · [交换两端地址](../../src/transport/p2p.cc#L575-L609) · [保存 recvFifo](../../src/transport/p2p.cc#L763-L775) · [复制与通知](../../src/transport/p2p.cc#L856-L908)

## 4. SHM：两块 GPU 共用同一段主机内存

![两端映射 SHM 数据区并交换进度](figures/staging-shm.svg)

1. **申请。** `shmCanConnect` 检查开关、拓扑的 NET 偏好、`hostHash` 和 `shmDev`。两个 setup 各准备一个控制结构，`NCCL_SHM_LOCALITY=2` 默认把所有协议区接在接收段的 `ncclRecvMem` 后面。设为 1 则接在发送段的 `ncclSendMem` 后面。各自的本地 Proxy 调用 `ncclShmAllocateShareableBuffer`，同时把共享段描述、`hptr` 和 `dptr` 返回给 connector。此处 `hptr` 是 CPU 可用地址，`dptr` 是 GPU 可用地址。[判定和容量](../../src/transport/shm.cc#L53-L149) · [两个 Proxy setup](../../src/transport/shm.cc#L245-L291)
2. **共享与 GPU 映射。** 同进程请求 legacy，cuMem Host 不可用时也走 legacy。Linux legacy 使用 `ncclShmOpen` 创建或附着 `/dev/shm` 共享段，`mmap` 后用 `cudaHostRegister(...Mapped)` 和 `cudaHostGetDevicePointer` 得到 GPU 映射。cuMem Host 路径用 `ncclCuMemHostAlloc`，导出可共享句柄，对端导入并建立本地可访问映射。这两条路径都让 GPU 可访问主机页，SHM transport 的数据通路使用 GPU load/store。[SHM 分配](../../src/transport/shm.cc#L306-L353) · [Linux mmap 与 CUDA 映射](../../src/os/linux.cc#L821-L855) · [导入共享段](../../src/transport/shm.cc#L359-L451)
3. **谁接住地址。** setup 先将本端地址存到 `resources->hostMem/devHostMem`，connect 将对端地址存到 `remHostMem/devRemHostMem`。发送端的 `conn.head` 指向本端发送控制段，`conn.tail` 指向接收段。接收端用相应的本地/远端映射访问同一对计数。双方以 locality 选中的数据段为起点，按 `comm->buffSizes[p]` 依次填 `conn.buffs[p]`。CPU 通过公共 H2D 路径发布 GPU 地址。虚拟地址可因映射而异，底层共享页相同。[发送 connect](../../src/transport/shm.cc#L153-L175) · [接收 connect](../../src/transport/shm.cc#L178-L200)
4. **GPU 怎样接收。** 以默认 locality 为例，A GPU 写 B 创建的主机内存区，B GPU 等共享 `tail`，从同一主机内存区读出，再更新发送控制段的 `head`。Proxy 提供共享段的 setup 和 free，函数表的 `proxyProgress` 为空。connector 关闭对端导入段，Proxy 关闭自己的段。[函数表](../../src/transport/shm.cc#L471-L476) · [映射回收](../../src/transport/shm.cc#L203-L241)

## 5. NET：GPU 和 Proxy 共用本端区，网络连接两端区

![NET 两端中转区与接收通知](figures/staging-net.svg)

### 申请和注册地址

1. `sendSetup/recvSetup` 决定 `req.shared`，有 graph 或 `connIndex == 0` 时用独占分配，其余连接读取 `NCCL_NET_SHARED_BUFFERS`，默认共享。之后选择 net device，查询 GPUDirect RDMA（GDR，网卡直接访问 GPU 内存）能力。发送可能走 PXN，由选中的同机 Proxy rank 代为接入 NIC。接收 Proxy 固定在本 rank。[发送 setup](../../src/transport/net.cc#L296-L353) · [接收 setup](../../src/transport/net.cc#L356-L399)
2. `sendProxySetup/recvProxySetup` 创建资源，接收用网络插件的 `listen` 生成对端连接句柄。`sendProxyConnect/recvProxyConnect` 经过插件 `connect/accept` 后建立 `connectMap`。分配前先用 `NCCL_NET_MAP_ADD_POINTER` 记录每个成员的内存区编号和字节偏移。之后按区分配，`NCCL_NET_MAP_GET_POINTER` 按所需的地址视图取 `base + offset`。`cpuPtr` 在这里表示 Proxy 用来计算地址并传给后端的基址，GDR 数据区的该字段也可保存 GPU 地址。[setup](../../src/transport/net.cc#L753-L834) · [connect/accept](../../src/transport/net.cc#L859-L923) · [接收 accept](../../src/transport/net.cc#L1045-L1112) · [地址编码](../../src/transport/net.cc#L24-L62)
3. 按下表放置数据和控制结构。锁页区用 `ncclCudaHostCalloc`，内部是 `cudaHostAlloc(..., cudaHostAllocMapped)`。发送 Proxy 跨进程时其控制区可走 `netCreateShm`，显存区通过可共享分配和对应导入使调用端 GPU 能访问。每端都有本端的 `sendMem`、`recvMem` 控制结构。GDRCopy 条件满足时，可用独立映射保存发送 `head` 或接收 `tail`。[发送内存区](../../src/transport/net.cc#L934-L1003) · [接收内存区](../../src/transport/net.cc#L1120-L1178) · [CUDA 锁页分配](../../src/include/alloc.h#L146-L168)
4. Proxy 用 `map.cpu` 地址填 `resources->buffers[p]`。对非空协议区，按 `NCCL_PTR_HOST/CUDA` 调插件 `regMr`。具备条件的 CUDA 区也可取 DMA-BUF 文件描述符并用 `regMrDmaBuf`，调用后关闭临时 fd。插件句柄回填至各自的 `resources->mhandles[p]`。内置 IB 按物理设备及覆盖页区间查 MR cache，命中时增加引用，未命中才调用 verbs。内置 Socket 的 `regMr` 只接受 Host 类型并直接返回成功。连接释放时 Proxy 调插件注销并释放独占区或减少共享池引用。[发送注册](../../src/transport/net.cc#L1005-L1042) · [接收注册](../../src/transport/net.cc#L1179-L1216) · [IB MR 缓存](../../src/transport/net_ib/reg.cc#L10-L99) · [Socket 实现](../../src/transport/net_socket.cc#L634-L639) · [回收](../../src/transport/net.cc#L1219-L1325)

| 情况 | 发送端协议缓冲 | 接收端协议缓冲 |
|---|---|---|
| 独占，GDR 可用 | LL 始终选锁页 Host。Simple 和 LL128 可在显存 | 默认各协议选显存。若 `allocP2pNetLLBuffers` 打开，随后用单独 Host 区的偏移覆盖 LL 地址 |
| 独占，GDR 不可用 | 各协议使用锁页 Host | 各协议使用锁页 Host |
| 共享 | Simple 指向该方向的共享池，按 GDR 选择显存或锁页 Host。可按条件另备独占 Host LL | Simple 指向接收方向的共享池。可按条件另备独占 Host LL |

共享池按 Proxy 本地 rank 和方向分别保存，容量为 `nChannels × NCCL_SHARED_STEPS × p2pChunkSize`。`NCCL_SHARED_STEPS=16` 用来组织共享池。连接控制环的 `NCCL_STEPS=8` 用于定位 `connFifo` 项。举例，`channel=2`、Proxy 选中的共享池 `slot=3`、`p2pChunkSize=128 KiB`，则数据偏移为 `(2×16+3)×128 KiB = 4,587,520 B`。Proxy 把这个偏移写入本次操作对应的 `connFifo[buffSlot].offset`。GPU 通过控制项找到实际的共享池位置。[共享池申请和偏移](../../src/transport/net.cc#L666-L713) · [发送侧分配槽](../../src/transport/net.cc#L1356-L1383) · [接收侧分配槽](../../src/transport/net.cc#L1563-L1590)

### 申请结果交给谁

| 从 Proxy 到 connector 的对象 | 填入字段 | 在哪里用 |
|---|---|---|
| `connectMap` 的 GPU 地址视图 | `send/recv->conn.buffs[p]`、`head`、`tail`、`connFifo` | `sendConnect/recvConnect` 轮询回包，发送可能导入远端 Proxy 的映射，再通过第 2 节的 H2D 路径送给 GPU 原语 |
| `resources->buffers[p]` 和 `resources->mhandles[p]` | Proxy sub 使用 staging 地址与注册句柄，调用 `isend/irecv` | CPU Proxy 和插件收发，普通 IB 的 GPU 原语使用上一行的缓冲地址和进度 |
| 插件特有的 GPU 网络句柄 | 有设备句柄及插件支持时，`getDeviceMr` 产生 `connection->mhandles[p]`，同进程 connect 再填 `conn.netDeviceHandle`、`conn.mhandles[p]` | 设备网络插件特化。Simple 接收原语检查 `NCCL_NET_DEVICE_UNPACK` 并准备设备侧 unpack |

[发送 connect 与导入](../../src/transport/net.cc#L451-L557) · [接收 connect](../../src/transport/net.cc#L564-L634) · [插件设备 MR](../../src/transport/net.cc#L1031-L1035) · [GPU unpack](../../src/device/prims_simple.h#L483-L493)

### GPU 怎样接收

用普通 IB、未注册用户区的 Simple 举例。A GPU 把用户输入或归约结果写入 A 发送槽，写 FIFO 有效长度并推进本端 `tail`。A Proxy 根据共享偏移或固定槽定位这段数据，用本端注册句柄提交 `isend`。B Proxy 提前为 `irecv` 提供 B 接收槽和 B 注册句柄。完成后，B Proxy 按需做可见性 flush 并发布 B 的 `tail`。B GPU 等到 `tail` 后读取 B 自己的接收区，将数据复制到用户输出或继续归约，最后推进 B 的 `head`。A 端槽能否重用由其 Proxy 根据发送完成更新的 `head` 决定。[发送提交](../../src/transport/net.cc#L1384-L1486) · [接收提交](../../src/transport/net.cc#L1563-L1630) · [完成与发布进度](../../src/transport/net.cc#L1650-L1765) · [完整网络完成时序](04-transport.md#net-completion)

## 6. COL：CollNet 的发送和接收在同一共享池中分区

![CollNet 发送池、接收池与集合请求](figures/staging-collnet.svg)

1. **接入。** `ncclCollNetSetup` 经 `ncclTransportCollNetSetup` 建进网络的 head 连接，虚拟 peer 索引为 `comm->nRanks`。所有 rank 参与交换 recv 端监听描述，实际 head 调 `collNetTransport` 的 setup/connect。CollNetDirect 或 Chain 的节点内真实 peer 边另经 `ncclTransportP2pSetup`。因此同一个算法可以在节点内用 P2P/SHM，到虚拟 peer 时用 COL。[CollNet 总入口](../../src/transport/coll_net.cc#L1687-L1859) · [虚拟 peer 与建连](../../src/transport.cc#L371-L449) · [节点内 Direct 和 Chain](../../src/transport/coll_net.cc#L1602-L1665)
2. **申请。** `sendProxyConnect/recvProxyConnect` 通过 `sharedConnect` 使用集合网络 communicator。两方向的控制结构分别用 `ncclCudaHostCalloc`。`sharedBuffersInit` 在 `connection->collNet` 的共享资源里按 `2 × nChannels × buffSize` 申请协议区。GDR 条件满足时取 `collNet->cudaBuff`，否则取 `hostBuff`。这块存储放入 `connectMap.buffs[NCCL_PROTO_SIMPLE]`。普通 staging 按 `calcRegionOffset` 将前半用于发送、后半用于接收，方向内再按 step 槽和 sub 定位。[池的物理分配](../../src/transport/coll_net.cc#L416-L442) · [发送布局](../../src/transport/coll_net.cc#L478-L540) · [接收布局](../../src/transport/coll_net.cc#L575-L634) · [偏移公式](../../src/transport/coll_net.cc#L746-L763)
3. **注册，及地址赋给谁。** 两端分别用集合插件的 `regMr` 或 `regMrDmaBuf` 注册自己的映射所对应的数据池。发送句柄写入 `sendResources->sendMhandles[SIMPLE]`，接收句柄写入 `recvResources->mhandles[SIMPLE]`。接收 connect 再把 `reqFifo` 和接收句柄经本地 head 建连信息交给发送 Proxy，落到它的 `reqFifo/recvMhandles`。发送 Proxy 因此可在一次集合请求中同时提供输入和输出地址及句柄。GDR 使用同一池的情况可按 `region + sendBeg` 与 `region + recvBeg` 直接跟踪两者。[发送注册](../../src/transport/coll_net.cc#L541-L572) · [接收注册及回传](../../src/transport/coll_net.cc#L635-L666) · [获取接收侧信息](../../src/transport/coll_net.cc#L485-L509) · [普通 AllReduce 的插件调用](../../src/transport/coll_net.cc#L815-L826)
4. **发布给 GPU。** 因为同进程，Proxy 直接返回 `connectMap*`。`sendConnect/recvConnect` 取 GPU 地址写入各自的 `conn.buffs[SIMPLE]` 和控制指针，并将 `connFifo[slot].mode` 设为 `NCCL_MODE_OFFSET`。`ncclTransportCollNetSetup` 用 `cudaMemcpy` 将描述符写进虚拟 peer 的 `recv[collNetRecv]`、`send[collNetSend]`，即 recv 0 和 send 1。此处数据位置由 FIFO 的字节偏移确定。[发送字段](../../src/transport/coll_net.cc#L253-L282) · [接收字段](../../src/transport/coll_net.cc#L287-L318) · [专用 H2D](../../src/transport.cc#L387-L440)
5. **GPU 接收。** 以 CollNetDirect AllReduce 为例，GPU head 的 `direct->out` 指向上述虚拟 peer，析出的收发角色分别取 send 1 / recv 0。Proxy 给 GPU 分配发送偏移，GPU 写池并推进发送 `tail`。发送 Proxy 提交 `iallreduce`（其他操作对应 `iallgather/ireducescatter`），在请求完成时切换 `reqFifo[].turnIsSendNotRecv`。接收 Proxy 见到状态后，按需 flush，写接收 `connFifo[].offset` 并发布 `tail`。GPU 走 Simple 的 OFFSET 路径，按偏移读取接收区，交给本地广播/收集阶段，随后用 `head` 归还额度。这里的 `reqFifo` 在两个 Proxy 之间传递状态，`connFifo` 在 GPU 与本端 Proxy 之间传递槽信息。释放时由 Proxy 注销插件句柄并回收共享池。[GPU head 的收发](../../src/device/all_reduce.h#L284-L384) · [发送状态及插件提交](../../src/transport/coll_net.cc#L972-L1119) · [接收状态与 flush](../../src/transport/coll_net.cc#L1193-L1297) · [释放](../../src/transport/coll_net.cc#L677-L729)

## 7. NVLS：同一批显存通过单播和多播地址访问

NVLS 是 NVLink SHARP 路径。UC（Unicast，单播）地址定位一个 GPU 的本地物理内存。MC（Multicast，多播）地址关联组中各 GPU 绑定的物理页。以单节点 NVLS AllReduce 为例，GPU 分散写本地 UC 槽，head 从对应 MC 地址做硬件归约读，再通过另一个 MC 地址把结果广播到各 GPU 的 UC 接收槽。

![NVLS 上行归约与下行广播的地址](figures/staging-nvls.svg)

1. **先建立控制区。** `ncclNvlsSetup` 创建 `ncclNvlsSharedRes`，组织 `comm->nRanks + 1 + h` 虚拟 peer，并调用 `ncclMcGroupBuildPartitions` 切出 credit、data、可选用户缓冲区绑定范围及 device runtime 的范围。NVLS 域内首个 rank 用 `cuMulticastCreate` 建 MC 对象并分享句柄，各 rank 导入或使用自身句柄，调用 `cuMulticastAddDevice`，再用 `cuMemMap/cuMemSetAccess` 建 MC 的 GPU 虚拟地址映射。当前只为内部 credit 分区绑定本地物理显存，先填 `conn.head/tail/stepSize`，Simple 数据指针先留空。[分区和控制字段](../../src/transport/nvls.cc#L535-L643) · [MC 对象创建](../../src/transport/multicast.cc#L20-L37) · [组内映射](../../src/transport/multicast.cc#L126-L174)
2. **再绑定内部数据区。** `ncclNvlsBufferSetup` 计算每 rank 的数据申请量 `nHeads × nChannels × 2 × NCCL_STEPS × nvlsChunkSize`，其中 2 对应上行和下行，实际映射还按 CUDA 分配粒度对齐。`nvlsAllocBindUc` 依次通过 `cuMemAddressReserve`、`cuMemCreate`、`cuMemMap`、`cuMemSetAccess` 建立本地 UC，初始化并同步后通过 `ncclMcPartitionBindMem → cuMulticastBindMem` 将本地物理内存绑到 MC 的指定范围。结果保存为 `resources->dataUc`，多播可见的虚拟基址在 `resources->dataPartition.ptr`。这里建立的是 CUDA 多播绑定。初始化或按算法建连时可以触发数据区建立。[容量与绑定调用](../../src/transport/nvls.cc#L352-L394) · [本地 UC 申请](../../src/transport/nvls.cc#L298-L350) · [MC 绑定](../../src/transport/multicast.cc#L204-L229) · [按算法建连](../../src/group.cc#L227-L267) · [初始化入口](../../src/init.cc#L1879-L1891)

| 上下行 | 写入的 connector | 读取的 connector | 两端地址关系 |
|---|---|---|---|
| 上行归约 | `peer->send[1].conn.buffs[SIMPLE] = dataUc.ptr + upOff` | `peer->recv[0].conn.buffs[SIMPLE] = dataPartition.ptr + upOff` | GPU 将贡献写入自己的 UC 槽。head 通过 MC 地址归约读组内各 GPU 对应槽 |
| 下行广播 | `peer->send[0].conn.buffs[SIMPLE] = dataPartition.ptr + downOff` | `peer->recv[1].conn.buffs[SIMPLE] = dataUc.ptr + downOff` | head 通过 MC 写入各 GPU 对应的 UC 槽。各 GPU 读本地 UC 结果 |

3. **发布给 GPU。** `ncclNvlsBufferSetup` 用 `ncclNvlsFifoOffset` 求各方向起点，按表设置 4 个 `conn.buffs[SIMPLE]`，并逐项 H2D 更新当前 channel 的 `devPeersHostPtr[nvlsPeer]`。槽 `k` 的字节位置由方向起点加 `k × conn.stepSize` 得到。`conn.stepSize` 使用 `ncclNvlsFifoSlotStride`，交错布局下可大于单个槽自身容量。函数末尾安排 stream 依赖和域内 barrier。[指针及 H2D](../../src/transport/nvls.cc#L396-L441) · [步距及控制项](../../src/transport/nvls.cc#L535-L541) · [FIFO 布局函数](../../src/transport/nvls.cc#L70-L113)
4. **GPU 读取和处理。** 单节点归约的 scatter/gather 原语使用 `nvls->up` 的 index 1。head 的归约广播原语用 `nvls->down` 的 index 0。两组原语沿着 UC/MC 两种地址走：head 的 `ProtoSimple<...,1,1>` 让归约/广播使用 multimem 语义，数据通路可执行 `multimem.ld_reduce` 与 `multimem.st`。MC 控制项上的 `NCCL_NVLS_MIN_POLL` 使相应等待角色看跨 GPU 的最小进度。NVLSTree 的节点间树边使用普通连接，仍应按实际选中的 transport 查缓冲。资源最后一个引用释放时解除绑定并销毁多播映射。[NVLS AllReduce](../../src/device/all_reduce.h#L390-L458) · [最小进度轮询](../../src/device/prims_simple.h#L87-L96) · [multimem 归约](../../src/device/reduce_kernel.h#L1120-L1144) · [multimem 广播存储](../../src/device/op128.h#L425-L438) · [跨节点树连接](../../src/transport/nvls.cc#L276-L291) · [解绑和回收](../../src/transport/nvls.cc#L698-L722)

## 8. 跟代码时，从 GPU 指针反查它的来源

| 已经看到的变量 | 往哪里追 |
|---|---|
| `conn->buffs[p]` | 先定位 channel、peer、send/recv 和 connIndex，再回查该 transport 的 connect。P2P/SHM 查本地及远端映射，NET/COL 查 `connectMap`，NVLS 查 `dataUc/dataPartition` |
| `conn->head`、`conn->tail` | Simple 的 send 等 head 后发布 tail，recv 等 tail 后发布 head。按所选 transport 找 GPU 对端、Proxy 或 NVLS 多播控制项 |
| `connFifo[slot].offset` | 看到 `NCCL_MODE_OFFSET`，追 NET 的 `sharedBuffersGet` 或 COL 的 `calcRegionOffset` |
| `mhandle` | Core 的普通 NET/COL 句柄在 Proxy resources，实际注册实现在插件。遇到 `getDeviceMr` 再查 GPU 句柄路径 |
| 看到 `regUsed/netRegUsed` 或 `sub->reg` | 顺着 `ncclDevWorkColl`、P2P work 或 Proxy sub 追用户地址。部分操作会用已注册的用户区代替中转数据区，同时继续使用连接的控制信息。[work 标志](../../src/enqueue/enqueue.cc#L375-L396) · [原语直接指针](../../src/device/prims_simple.h#L122-L158) · [网络直达用户区](../../src/transport/net.cc#L1416-L1430) |

继续读 [第 4 章的 NET 完成与 IB QP/MR](04-transport.md) 或 [第 13 章的 Host → GPU 数据切分](13-host-device-data-split.md)。本文的容量和指针关系按版本源码静态核对。实际运行时选择哪条边、哪种协议和是否需要 flush，取决于拓扑、插件、配置及硬件。
