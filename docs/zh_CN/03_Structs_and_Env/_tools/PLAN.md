# 待分析结构体模块清单（NCCL 2.28.9）

由 `_tools/make_batches.py` 自动生成。“键”= 需要写解释的成员数（字段 + 枚举值 + 成员函数 + 静态成员 + 类型别名）；
“副本”= 与另一处定义一模一样的拷贝（如 ext-* 目录里给外部插件用的头文件拷贝），自动继承正本的解释，不用重复写。

| 统计 | 数量 |
|---|---|
| 源码中的类型定义（struct/class/union/enum，含 .cc 内部与函数内部定义） | 1728 |
| 其中内联到外层显示的匿名成员类型 | 264 |
| 卡片（页面上单独一节的类型） | 1464 |
| 其中完全相同的副本（自动继承） | 81 |
| 需要写解释的键（不含副本） | 10415 |

## 一、篇章结构（页面上的层次）

- **第一篇 · 入门：用户能直接看到的东西**
  - `C01` 公开 API 类型与通用枚举 —— 12 个类型，98 个键
- **第二篇 · CPU（Host）侧的核心：通信器、拓扑、任务调度**
  - `C02` 通信器 ncclComm 与初始化 —— 24 个类型，274 个键
  - `C03` 拓扑探测与路径 / 图搜索（src/graph） —— 20 个类型，138 个键
  - `C04` 任务入队、内核计划（Plan）与调度 —— 29 个类型，224 个键
- **第三篇 · GPU（Device）侧：kernel 里用到的数据结构**
  - `C05` Host 与 GPU 共享的数据结构（device.h） —— 25 个类型，183 个键
  - `C06` 集合通信算法的步骤描述（collectives.h） —— 10 个类型，133 个键
  - `C07` GPU kernel 与通信原语（src/device） —— 58 个类型，362 个键
  - `C08` 归约算子与 128 位数据搬运（reduce_kernel.h / op128.h） —— 107 个类型，204 个键
- **第四篇 · 数据怎么在 GPU 之间流动：传输层、代理线程、网络**
  - `C09` 传输层框架与机内传输（P2P / SHM / NVLS） —— 39 个类型，180 个键
  - `C10` Proxy 代理线程 —— 29 个类型，289 个键
  - `C11` 网络传输 NET 与 CollNet（net.cc / coll_net.cc） —— 22 个类型，152 个键
  - `C12` InfiniBand / RoCE 网络实现（net_ib） —— 35 个类型，214 个键
  - `C13` Socket 网络、Bootstrap 与进程间通信 —— 32 个类型，169 个键
  - `C14` 缓冲区注册与内存分配 —— 9 个类型，49 个键
- **第五篇 · 新特性：Device API、对称内存、GIN、RAS**
  - `C15` Device API（nccl_device）与对称内存内核 —— 70 个类型，295 个键
  - `C16` GIN：GPU 发起的网络通信 —— 50 个类型，244 个键
  - `C17` RAS：可靠性与故障诊断子系统 —— 33 个类型，216 个键
- **第六篇 · 插件接口与外部示例**
  - `C18` 插件接口：Net / CollNet / Tuner / Profiler / Env —— 68 个类型，745 个键
  - `C19` 外部插件示例与示例程序（ext-* / examples） —— 132 个类型，590 个键
- **第七篇 · 通用工具与第三方代码**
  - `C20` 通用工具：内存池、队列、位运算、NVML / GDRCopy 封装 —— 51 个类型，185 个键
  - `C21` 第三方：IB Verbs 基础结构镜像（ibvcore.h） —— 80 个类型，616 个键
  - `C22` 第三方：NVTX3 性能标注库 —— 87 个类型，508 个键
  - `C23` 第三方：DOCA GPUNetIO（GIN 的 GDAKI 后端） —— 100 个类型，811 个键
  - `C24` 第三方：mlx5 硬件命令格式（mlx5_ifc.h） —— 342 个类型，3536 个键

## 二、写作批次（按这个顺序一轮一轮写）

| # | 批次 | 内容 | 章节 | 类型数 | 键数 | 详细程度 |
|---|---|---|---|---|---|---|
| 1 | `b01_api_comm` | 公开 API 类型 + 通信器周边（不含 ncclComm 本体） | C01 C02 | 34 | 212 | 详细 |
| 2 | `b02_ncclcomm_reg` | ncclComm 本体 + 缓冲区注册与内存分配 | C02 C14 | 11 | 209 | 详细 |
| 3 | `b03_graph_algo` | 拓扑与图搜索 + 集合算法步骤描述 | C03 C06 | 30 | 271 | 详细 |
| 4 | `b04_enqueue` | 任务入队、内核计划与调度 | C04 | 29 | 224 | 详细 |
| 5 | `b05_device_shared` | Host 与 GPU 共享的数据结构（device.h） | C05 | 25 | 183 | 详细 |
| 6 | `b06_kernel_prims` | GPU kernel 与通信原语 | C07 | 58 | 362 | 详细 |
| 7 | `b07_reduce_op128` | 归约算子与 128 位数据搬运 | C08 | 107 | 204 | 详细 |
| 8 | `b08_transport` | 传输层框架与机内传输（P2P / SHM / NVLS） | C09 | 39 | 180 | 详细 |
| 9 | `b09_proxy` | Proxy 代理线程 | C10 | 29 | 289 | 详细 |
| 10 | `b10_net_collnet` | 网络传输 NET 与 CollNet | C11 | 22 | 152 | 详细 |
| 11 | `b11_ib` | InfiniBand / RoCE 网络实现 | C12 | 35 | 214 | 详细 |
| 12 | `b12_socket_bootstrap` | Socket 网络、Bootstrap 与进程间通信 | C13 | 32 | 169 | 详细 |
| 13 | `b13_device_api` | Device API 与对称内存内核 | C15 | 70 | 295 | 详细 |
| 14 | `b14_gin` | GIN：GPU 发起的网络通信 | C16 | 50 | 244 | 详细 |
| 15 | `b15_ras` | RAS 可靠性子系统 | C17 | 33 | 216 | 详细 |
| 16 | `b16_plugin_net` | 插件接口：Net / CollNet / Env | C18 | 35 | 378 | 详细 |
| 17 | `b17_plugin_prof_tuner` | 插件接口：Profiler / Tuner | C18 | 33 | 367 | 详细 |
| 18 | `b18_ext_examples` | 外部插件示例与示例程序 | C19 | 132 | 590 | 详细（副本自动继承） |
| 19 | `b19_utils` | 通用工具：内存池、队列、位运算、NVML / GDRCopy 封装 | C20 | 51 | 185 | 详细 |
| 20 | `b20_ibvcore_1` | 第三方 ibvcore.h（第 1/2 部分） | C21 | 38 | 312 | 中等（第三方） |
| 21 | `b20_ibvcore_2` | 第三方 ibvcore.h（第 2/2 部分） | C21 | 42 | 304 | 中等（第三方） |
| 22 | `b21_nvtx3` | 第三方 NVTX3 | C22 | 87 | 508 | 中等（第三方） |
| 23 | `b22_doca_1` | 第三方 DOCA GPUNetIO（第 1/2 部分） | C23 | 57 | 406 | 中等（第三方） |
| 24 | `b22_doca_2` | 第三方 DOCA GPUNetIO（第 2/2 部分） | C23 | 43 | 405 | 中等（第三方） |
| 25 | `b23_mlx5ifc_1` | 第三方 mlx5_ifc.h 硬件命令格式（第 1/4 部分） | C24 | 33 | 924 | 中等（第三方，可用 COMMON 共用解释） |
| 26 | `b23_mlx5ifc_2` | 第三方 mlx5_ifc.h 硬件命令格式（第 2/4 部分） | C24 | 72 | 853 | 中等（第三方，可用 COMMON 共用解释） |
| 27 | `b23_mlx5ifc_3` | 第三方 mlx5_ifc.h 硬件命令格式（第 3/4 部分） | C24 | 88 | 879 | 中等（第三方，可用 COMMON 共用解释） |
| 28 | `b23_mlx5ifc_4` | 第三方 mlx5_ifc.h 硬件命令格式（第 4/4 部分） | C24 | 149 | 880 | 中等（第三方，可用 COMMON 共用解释） |

## 三、每个批次包含的类型

### 1. `b01_api_comm` —— 公开 API 类型 + 通信器周边（不含 ncclComm 本体）

- `src/include/nccl_common.h`：`ncclDebugLogLevel`(6)、`ncclDebugLogSubSys`(17)、`匿名枚举@nccl_common.h:49`(4)、`ncclFunc_t`(12)
- `src/nccl.h.in`：`ncclUniqueId`(1)、`ncclResult_t`(9)、`ncclConfig_v22800`(17)、`ncclSimInfo_v22200`(4)、`ncclRedOp_dummy_t`(1)、`ncclRedOp_t`(7)、`ncclDataType_t`(18)、`ncclScalarResidence_t`(2)
- `src/enhcompat.cc`：`cudaError_t`(1)
- `src/group.cc`：`ncclPreconnectJob`(3)、`ncclPrepareTasksAndCollPreconnectJob`(3)、`ncclGroupSymmetricJob`(2)
- `src/include/comm.h`：`helperThreadState`(2)、`ncclGraphHelperResources`(7)、`ncclUserRedOp`(3)、`ncclNodeRanks`(2)、`cliqueInfo`(3)、`ncclDestructor`(3)、`ncclCommCallback`(2)、`ncclCommEventCallback`(3)、`ncclSharedResources`(20)
- `src/include/group.h`：`ncclGroupJobState`(3)、`ncclAsyncJob`(14)、`ncclGroupJob`(9)
- `src/init.cc`：`graphInfo`(8)、`allGatherInfo`(5)、`ncclCommInitRankAsyncJob`(15)、`ncclCommFinalizeAsyncJob`(2)、`commSplitInfo`(2)、`ncclCommRevokeAsyncJob`(2)

### 2. `b02_ncclcomm_reg` —— ncclComm 本体 + 缓冲区注册与内存分配

- `src/include/comm.h`：`ncclComm`(158)、`ncclComm::P2pSchedulePair`(2)
- `src/allocator.cc`：`ncclShadowPage`(4)、`ncclShadowObject`(4)
- `src/include/allocator.h`：`ncclSpace`(3)、`ncclShadowPool`(5)
- `src/include/register.h`：`匿名枚举@register.h:18`(6)、`ncclPeerRegIpcAddr`(2)、`ncclRegNetHandles`(3)、`ncclReg`(18)、`ncclRegCache`(4)

### 3. `b03_graph_algo` —— 拓扑与图搜索 + 集合算法步骤描述

- `src/graph/paths.cc`：`ncclTopoNodeList`(2)
- `src/graph/search.cc`：`ncclGpuScore`(7)
- `src/graph/topo.cc`：`ncclNvLinkDeviceType`(4)、`xmlNodeStack`(6)
- `src/graph/topo.h`：`ncclTopoLink`(3)、`ncclTopoLinkList`(4)、`ncclTopoNode`(29)、`ncclTopoNodeSet`(2)、`ncclTopoSystem`(7)、`ncclTopoNetInfo`(11)
- `src/graph/xml.cc`：`xmlHandler`(2)、`匿名联合体@xml.cc:507`(4)、`匿名联合体@xml.cc:527`(9)
- `src/graph/xml.h`：`ncclXmlNode`(9)、`ncclXml`(3)、`kvDict`(2)
- `src/include/graph.h`：`ncclTopoGdrMode`(4)、`netDevsPolicy`(4)、`ncclTopoGraph`(16)、`ncclTopoRanks`(10)
- `src/include/collectives.h`：`ncclConnFifo`(4)、`RingAlgorithm`(19)、`RingARAlgorithm`(8)、`RingAGAlgorithm`(8)、`RingBCAlgorithm`(7)、`ncclPatStep`(12)、`ncclPatPeer`(9)、`ncclPatShmem`(5)、`PatRSAlgorithm`(30)、`PatAGAlgorithm`(31)

### 4. `b04_enqueue` —— 任务入队、内核计划与调度

- `src/enqueue.cc`：`ncclKernelPlanBudget`(2)、`uploadWork_cleanup_t`(2)、`ncclImplicitOrder`(3)、`KernelFinishCallback`(2)、`匿名联合体@enqueue.cc:2248`(12)
- `src/include/ce_coll.h`：`ncclCeColl`(9)、`ncclCeInitTask`(2)、`ncclCeCollArgs`(8)、`ncclCeBatchOpsParams`(8)
- `src/include/comm.h`：`cudaLaunchParams`(6)、`ncclWorkBatchList`(2)、`ncclWorkList`(3)、`ncclCollnetHandleList`(5)、`ncclTaskColl`(38)、`ncclTaskP2p`(13)、`ncclKernelPlan`(29)、`ncclTaskCollSorter`(11)、`ncclCudaStreamList`(2)、`ncclKernelPlanner`(19)、`ncclKernelPlanner::Peer`(4)、`ncclKernelPlanner::WipPlan`(1)、`WipPlan::Channel`(7)、`ncclGroupTaskType`(3)、`ncclLaunchMode`(3)
- `src/include/info.h`：`ncclInfo`(12)
- `src/include/strongstream.h`：`ncclCudaGraph`(3)、`ncclStrongStream`(6)、`ncclCudaContext`(4)
- `src/misc/strongstream.cc`：`ncclStrongStreamCapture`(5)

### 5. `b05_device_shared` —— Host 与 GPU 共享的数据结构（device.h）

- `src/include/comm.h`：`ncclChannel`(15)
- `src/include/device.h`：`ncclDevRedOp_t`(6)、`ncclDevRedOpFull`(4)、`ncclLLFifoLine`(6)、`ncclConnInfo`(13)、`ncclProxyConnector`(8)、`ncclConnector`(7)、`ncclRing`(4)、`ncclTree`(3)、`ncclDirect`(8)、`ncclNvls`(7)、`ncclChannelPeer`(3)、`ncclDevWorkP2p`(19)、`ncclDevWorkColl`(28)、`ncclDevWorkCollReg`(4)、`ncclDevWorkType`(3)、`ncclDevWorkBatch`(7)、`ncclDevChannelPeer`(2)、`ncclDevChannel`(8)、`ncclDevProfiler`(3)、`ncclKernelComm`(13)、`ncclKernelCommAndChannels`(2)、`ncclDevWorkStorageType`(3)、`ncclDevKernelArgs`(5)、`ncclDevKernelArgsStorage`(2)

### 6. `b06_kernel_prims` —— GPU kernel 与通信原语

- `src/device/all_gather.h`：`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>`(1)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>`(1)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_PAT, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>::Scatterer`(4)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllGather, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>::Scatterer`(4)
- `src/device/all_reduce.h`：`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_TREE, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_NVLS_TREE, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_COLLNET_CHAIN, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_TREE, NCCL_PROTO_LL>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>`(1)、`RunWorkColl<ncclFuncAllReduce, T, RedOp, NCCL_ALGO_TREE, NCCL_PROTO_LL128>`(1)
- `src/device/broadcast.h`：`RunWorkColl<ncclFuncBroadcast, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncBroadcast, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>`(1)、`RunWorkColl<ncclFuncBroadcast, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>`(1)
- `src/device/common.cu`：`RunWorkNop`(1)
- `src/device/common.h`：`ncclShmemGroup`(9)、`ncclShmemData`(19)、`RunWorkColl`(1)、`RunWorkBatch`(1)
- `src/device/network/unpack/unpack_defs.h`：`loadMeta`(4)、`netUnpackMeta`(2)、`unpackNetDeviceHandle`(3)、`unpackShmem`(1)、`unpackGroupShmem`(3)
- `src/device/primitives.h`：`ProtoSimple`(9)、`ProtoLL`(4)、`ProtoLL128`(4)、`FanAsymmetric`(7)、`FanSymmetric`(6)、`PrimitivesWithoutDirect`(9)
- `src/device/prims_ll.h`：`Primitives<T, RedOp, Fan, Direct, ProtoLL, P2p, isNetOffload>`(60)、`匿名联合体@prims_ll.h:134`(4)、`匿名联合体@prims_ll.h:153`(4)、`Primitives<T, RedOp, Fan, Direct, ProtoLL, P2p, isNetOffload>::DataLoader`(6)、`匿名联合体@prims_ll.h:209`(2)
- `src/device/prims_ll128.h`：`Primitives<T, RedOp, Fan, Direct, ProtoLL128, P2p, isNetOffload>`(63)
- `src/device/prims_simple.h`：`primsMode`(3)、`Primitives<T, RedOp, Fan, Direct, ProtoSimple<SlicePerChunk, StepPerSlice, Unroll, MultimemSrcs, MultimemDsts>, P2p, isNetOffload>`(88)
- `src/device/reduce.h`：`RunWorkColl<ncclFuncReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>`(1)、`RunWorkColl<ncclFuncReduce, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>`(1)
- `src/device/reduce_scatter.h`：`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL>`(1)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_LL128>`(1)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_PAT, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_NVLS, NCCL_PROTO_SIMPLE>::Scatterer`(4)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>`(1)、`RunWorkColl<ncclFuncReduceScatter, T, RedOp, NCCL_ALGO_COLLNET_DIRECT, NCCL_PROTO_SIMPLE>::Scatterer`(4)
- `src/device/sendrecv.h`：`RunWorkBatch<ncclFuncSendRecv, T, RedOp, NCCL_ALGO_RING, NCCL_PROTO_SIMPLE>`(3)、`Shared`(2)

### 7. `b07_reduce_op128` —— 归约算子与 128 位数据搬运

- `src/device/op128.h`：`匿名联合体@op128.h:40`(2)、`BytePack<0>`(0)、`BytePack<1>`(2)、`BytePack<2>`(5)、`BytePack<4>`(7)、`BytePack<8>`(9)、`BytePack<16>`(11)、`BytePack`(10)、`BytePackOf`(2)、`BytePackOf<BytePack<0>>`(2)、`匿名联合体@op128.h:171`(2)、`匿名联合体@op128.h:181`(2)、`匿名联合体@op128.h:419`(2)、`匿名联合体@op128.h:436`(2)、`匿名联合体@op128.h:449`(2)、`匿名联合体@op128.h:492`(2)
- `src/device/reduce_kernel.h`：`IsFloatingPoint`(0)、`IsFloatingPoint<half>`(0)、`IsFloatingPoint<__nv_bfloat16>`(0)、`IsFloatingPoint<__nv_fp8_e4m3>`(0)、`IsFloatingPoint<__nv_fp8_e5m2>`(0)、`IsFloatingPoint<float>`(0)、`IsFloatingPoint<double>`(0)、`FuncCopy`(2)、`FuncSum`(2)、`FuncProd`(2)、`FuncMinMax`(4)、`RedOpArg`(2)、`RedOpArg<FuncMinMax<T>>`(2)、`匿名联合体@reduce_kernel.h:74`(2)、`Apply_Cast_MaybeEmpty`(0)、`Apply_Cast_MaybeEmpty<A, B, 0>`(1)、`Apply_Reduce_MaybeEmpty`(0)、`Apply_Reduce_MaybeEmpty<Fn, 0>`(1)、`Apply_PreOp_MaybeEmpty`(0)、`Apply_PreOp_MaybeEmpty<Fn, 0>`(2)、`Apply_PostOp_MaybeEmpty`(0)、`Apply_PostOp_MaybeEmpty<Fn, 0>`(2)、`Apply_LoadMultimem_MaybeEmpty`(0)、`Apply_LoadMultimem_MaybeEmpty<Fn, 0>`(1)、`Apply_Cast`(1)、`Apply_Cast<A, B, 1>`(1)、`Apply_Cast<__half, float, 1>`(1)、`Apply_Cast<float, __half, 1>`(1)、`Apply_Cast<__half, float, 2>`(1)、`Apply_Cast<float, __half, 2>`(1)、`Apply_Cast<__nv_bfloat16, float, 2>`(1)、`Apply_Cast<float, __nv_bfloat16, 2>`(1)、`Apply_Cast<A, B, EltPerPack>`(1)、`Apply_Cast<B, A, EltPerPack>`(1)、`Apply_Reduce<Fn, 0>`(1)、`Apply_Reduce`(1)、`Apply_Reduce<FuncCopy<T>, 1>`(1)、`Apply_Reduce<FuncSum<T>, 1>`(1)、`Apply_Reduce<FuncProd<T>, 1>`(1)、`Apply_Reduce<FuncMinMax<T>, 1>`(1)、`Apply_Reduce<FuncSum<uint8_t>, 4>`(1)、`Apply_Reduce<FuncMinMax<uint8_t>, 4>`(1)、`Apply_Reduce<FuncProd<uint8_t>, 4>`(1)、`Apply_Reduce<Fn<T>, EltPerPack>`(1)、`Apply_PreOp`(2)、`Apply_PreOp<Fn, 1>`(2)、`Apply_PreOp<Fn, 0>`(2)、`Apply_PostOp`(2)、`Apply_PostOp<Fn, 1>`(2)、`Apply_PostOp<Fn, 0>`(2)、`RedOpArg<FuncPreMulSum<T>>`(2)、`匿名联合体@reduce_kernel.h:550`(2)、`FuncPreMulSum`(3)、`匿名联合体@reduce_kernel.h:563`(2)、`FuncPreMulSum<half>`(3)、`匿名联合体@reduce_kernel.h:578`(2)、`匿名联合体@reduce_kernel.h:586`(2)、`FuncPreMulSum<__nv_bfloat16>`(3)、`匿名联合体@reduce_kernel.h:603`(2)、`匿名联合体@reduce_kernel.h:611`(2)、`FuncPreMulSum<__nv_fp8_e4m3>`(3)、`匿名联合体@reduce_kernel.h:626`(2)、`FuncPreMulSum<__nv_fp8_e5m2>`(3)、`匿名联合体@reduce_kernel.h:638`(2)、`Apply_Reduce<FuncPreMulSum<T>, EltPerPack>`(1)、`Apply_PreOp<FuncPreMulSum<T>, 1>`(2)、`Apply_PreOp<FuncPreMulSum<half>, 1>`(2)、`Apply_PreOp<FuncPreMulSum<half>, 2>`(2)、`Apply_PreOp<FuncPreMulSum<__nv_bfloat16>, 1>`(2)、`Apply_PreOp<FuncPreMulSum<__nv_bfloat16>, 2>`(2)、`Apply_PreOp<FuncPreMulSum<__nv_fp8_e4m3>, 1>`(2)、`Apply_PreOp<FuncPreMulSum<__nv_fp8_e4m3>, 2>`(2)、`Apply_PreOp<FuncPreMulSum<__nv_fp8_e5m2>, 1>`(2)、`Apply_PreOp<FuncPreMulSum<__nv_fp8_e5m2>, 2>`(2)、`RedOpArg<FuncSumPostDiv<T>>`(2)、`FuncSumPostDiv`(7)、`Apply_Reduce<FuncSumPostDiv<T>, EltPerPack>`(1)、`Apply_PostOp<FuncSumPostDiv<T>, 1>`(2)、`Apply_LoadMultimem<FuncSum<T>, PackSize>`(1)、`Apply_LoadMultimem<FuncMinMax<T>, PackSize>`(1)、`Apply_LoadMultimem<FuncSum<T>, 4*(VecEltSize)>`(2)、`匿名联合体@reduce_kernel.h:896`(2)、`Apply_LoadMultimem<FuncMinMax<T>, 4*(VecEltSize)>`(2)、`匿名联合体@reduce_kernel.h:911`(2)、`Apply_LoadMultimem<FuncSum<T>, sizeof(T)>`(1)、`匿名联合体@reduce_kernel.h:936`(2)、`Apply_LoadMultimem<FuncMinMax<T>, sizeof(T)>`(1)、`匿名联合体@reduce_kernel.h:948`(2)、`Apply_LoadMultimem`(1)、`LoadMultimem_BigPackSize`(5)、`LoadMultimem_BigPackSize`(1)

### 8. `b08_transport` —— 传输层框架与机内传输（P2P / SHM / NVLS）

- `src/include/comm.h`：`ncclSendMem`(7)、`ncclRecvMem`(5)
- `src/include/p2p.h`：`CUmemFabricHandle_st`(1)、`ncclCuDesc`(2)、`ncclIpcDesc`(3)、`ncclIpcRegType`(2)、`ncclIpcImpInfo`(3)、`ncclIpcRegInfo`(4)
- `src/include/shm.h`：`shmLegacyIpc`(3)、`shmCuIpc`(4)、`shmIpcDesc`(3)
- `src/include/transport.h`：`ncclPeerInfo`(14)、`ncclConnect`(1)、`ncclNvlsSharedRes`(22)、`ncclCollNetSharedRes`(8)、`ncclTransportComm`(10)、`ncclTransport`(4)、`匿名枚举@transport.h:139`(2)
- `src/transport.cc`：`匿名结构体@transport.cc:342`(2)
- `src/transport/generic.cc`：`ringConnInfo`(2)
- `src/transport/nvls.cc`：`graphRegData`(2)、`localRegData`(3)、`ncclNvlsCleanupCallback`(3)
- `src/transport/p2p.cc`：`p2pType`(4)、`ncclP2pBuff`(3)、`ncclP2pRequest`(2)、`p2pConnectInfo`(4)、`p2pIpcExpInfo`(5)、`p2pShm`(2)、`p2pShmProxyInfo`(9)、`p2pResources`(11)、`p2pCuMemProxyInfo`(1)、`ncclIpcCleanupCallback`(3)
- `src/transport/shm.cc`：`shmBuffInfo`(2)、`shmConnectInfo`(3)、`shmSendResources`(5)、`shmRecvResources`(5)、`shmProxyInfo`(9)、`shmRequest`(2)

### 9. `b09_proxy` —— Proxy 代理线程

- `src/include/proxy.h`：`ncclPattern_t`(16)、`ncclProxyOpState`(3)、`ncclProxyOpSpecifics`(4)、`ncclProxyOp`(43)、`ncclProxyEventHandle`(2)、`ncclProxySubArgs`(38)、`ncclProxyArgs`(30)、`ncclProxyOpsPool`(6)、`ncclProxyOps`(6)、`ncclProxySharedP2p`(6)、`ncclProxyPeer`(2)、`ncclSharedNetComms`(6)、`ncclProxyProgressState`(11)、`ncclExpectedProxyResponse`(6)、`ncclProxyAsyncOp`(8)、`ncclProxyLocalPeer`(5)、`ncclProxyRpcResponseHeader`(3)、`ncclIpcHdr`(6)、`ncclProxyState`(35)、`proxyConnectState`(6)、`ncclProxyConnection`(15)、`proxyMode`(3)、`ncclProxyMsgType`(12)
- `src/proxy.cc`：`匿名枚举@proxy.cc:27`(2)、`ncclProxyPool`(2)、`ncclProxyConnectionPool`(3)、`ncclProxyInitReq`(5)、`ncclProxyInitResp`(2)、`匿名枚举@proxy.cc:1593`(3)

### 10. `b10_net_collnet` —— 网络传输 NET 与 CollNet

- `src/transport/coll_net.cc`：`collNetRecvConnectInfo`(1)、`collNetSendConnectInfo`(2)、`connectMapMem`(3)、`connectMap`(6)、`reqSlot`(2)、`sendResources`(17)、`recvResources`(18)、`setupReq`(4)、`collNetConnectArgs`(3)、`sharedResources`(3)、`collnetRegInfo`(2)、`ncclCollnetCleanupCallback`(3)、`collnetShareInfo`(2)
- `src/transport/net.cc`：`connectMapMem`(6)、`connectMap`(8)、`sendNetResources`(25)、`recvNetResources`(29)、`netRegInfo`(2)、`setupReq`(9)、`netSendConnectArgs`(2)、`netRecvConnectArgs`(2)、`ncclNetCleanupCallback`(3)

### 11. `b11_ib` —— InfiniBand / RoCE 网络实现

- `src/include/ibvsymbols.h`：`ncclIbvSymbols`(26)
- `src/include/ibvwrap.h`：`ibv_return_enum`(1)
- `src/include/mlx5/mlx5dvcore.h`：`mlx5dv_reg_dmabuf_access`(1)
- `src/include/mlx5/mlx5dvsymbols.h`：`ncclMlx5dvSymbols`(3)
- `src/include/mlx5/mlx5dvwrap.h`：`mlx5dv_return_enum`(1)
- `src/transport/net_ib.cc`：`ncclIbMr`(4)、`ncclIbMrCache`(3)、`ncclIbMergedDev`(3)、`ncclIbStats`(1)、`ncclIbProvider`(3)、`ncclIbDev`(24)、`ncclIbQpInfo`(4)、`ncclIbDevInfo`(7)、`ncclIbConnectionMetadata`(7)、`ncclIbCommState`(10)、`ncclIbCommStage`(4)、`ncclIbHandle`(3)、`ncclIbGidInfo`(3)、`ncclProfilerInfo`(5)、`ncclIbRequest`(16)、`ncclIbNetCommDevBase`(5)、`ncclIbListenComm`(3)、`ncclIbSendFifo`(7)、`ncclIbQp`(3)、`ncclIbRemSizesFifo`(7)、`ncclIbSendCommDev`(3)、`ncclIbMrHandle`(1)、`ncclIbNetCommBase`(13)、`ncclIbSendComm`(10)、`ncclIbGpuFlush`(3)、`ncclIbRemFifo`(4)、`ncclIbRecvCommDev`(5)、`ncclIbRecvComm`(6)、`ncclIbGinProxyMrHandle`(3)
- `src/transport/net_ib_gin.h`：`ncclGinIbCollComm`(12)

### 12. `b12_socket_bootstrap` —— Socket 网络、Bootstrap 与进程间通信

- `src/bootstrap.cc`：`bootstrapRootArgs`(2)、`bootstrapInterface_t`(2)、`ringConnectInfo`(2)、`extInfo`(6)、`unexConn`(4)、`bootstrapRing_t`(8)、`bootstrapListen_t`(6)、`bootstrapState`(12)、`bootstrapRingData`(4)、`socketAckInfo`(2)
- `src/include/bootstrap.h`：`ncclBootstrapHandle`(2)
- `src/include/ipcsocket.h`：`ncclIpcSocket`(3)
- `src/include/shmutils.h`：`ncclShmemCollBuff`(4)
- `src/include/socket.h`：`ncclSocketAddress`(3)、`ncclSocketState`(12)、`ncclSocketType`(6)、`ncclSocket`(13)、`ncclSocketOp`(5)
- `src/misc/ipcsocket.cc`：`匿名联合体@ipcsocket.cc:108`(2)、`匿名联合体@ipcsocket.cc:166`(2)
- `src/misc/shmutils.cc`：`shmHandleInternal`(7)
- `src/transport/net_socket.cc`：`ncclNetSocketDev`(3)、`ncclNetSocketCommState`(5)、`ncclNetSocketCommStage`(4)、`ncclNetSocketHandle`(5)、`ncclNetSocketTask`(7)、`ncclProfilerInfo`(2)、`ncclNetSocketRequest`(11)、`ncclNetSocketTaskQueue`(3)、`ncclNetSocketThreadResources`(6)、`ncclNetSocketListenComm`(5)、`ncclNetSocketComm`(11)

### 13. `b13_device_api` —— Device API 与对称内存内核

- `src/dev_runtime.cc`：`ncclDevrMemory`(8)、`ncclDevrWindowSorted`(3)、`ncclDevrTeam`(5)、`Message`(2)
- `src/device/symmetric/primitives.cuh`：`ncclSymkArgsHandler`(10)、`ncclSymkAccumType`(1)、`ncclSymkAccumType<FuncSum, __half, false>`(1)、`ncclSymkAccumType<FuncSum, __nv_bfloat16, false>`(1)、`ncclSymkAccumType<FuncSum, __nv_fp8_e4m3, false>`(1)、`ncclSymkAccumType<FuncSum, __nv_fp8_e5m2, false>`(1)
- `src/include/dev_runtime.h`：`ncclDevrWindow`(7)、`ncclDevrRegTask`(5)、`ncclDevrCommCreateTask`(3)、`ncclDevrState`(17)
- `src/include/nccl_device/barrier.h`：`ncclBarrierSession`(4)
- `src/include/nccl_device/coop.h`：`ncclCoopTile`(5)、`ncclCoopLanes`(6)、`ncclCoopWarpSpan`(8)、`ncclCoopCta`(4)、`匿名联合体@coop.h:164`(2)、`匿名联合体@coop.h:175`(2)
- `src/include/nccl_device/core.h`：`ncclTeam`(3)、`ncclTeamTagWorld`(0)、`ncclTeamTagLsa`(0)、`ncclTeamTagRail`(0)、`ncclDevCommRequirements`(12)、`ncclDevResourceRequirements`(8)、`ncclTeamRequirements`(4)
- `src/include/nccl_device/impl/barrier__types.h`：`ncclBarrierSession_internal`(6)
- `src/include/nccl_device/impl/comm__types.h`：`ncclDevCommWindowTable`(2)、`ncclDevCommWindowTable::Entry`(3)、`ncclDevComm`(20)
- `src/include/nccl_device/impl/core__types.h`：`ncclWindow_vidmem`(8)、`ncclMultimemHandle`(1)
- `src/include/nccl_device/impl/gin_barrier__types.h`：`ncclGinBarrierHandle`(2)、`ncclGinBarrierSession_internal`(7)
- `src/include/nccl_device/impl/ll_a2a__funcs.h`：`匿名联合体@ll_a2a__funcs.h:46`(2)、`匿名联合体@ll_a2a__funcs.h:66`(2)、`匿名联合体@ll_a2a__funcs.h:78`(2)、`匿名联合体@ll_a2a__funcs.h:168`(2)
- `src/include/nccl_device/impl/ll_a2a__types.h`：`ncclLLA2AHandle`(2)、`ncclLLA2ASession_internal`(11)
- `src/include/nccl_device/impl/lsa_barrier__types.h`：`ncclLsaBarrierHandle`(2)、`ncclLsaBarrierSession_internal`(10)
- `src/include/nccl_device/ll_a2a.h`：`ncclLLA2ASession`(8)
- `src/include/nccl_device/lsa_barrier.h`：`ncclLsaBarrierSession`(5)
- `src/include/nccl_device/net_device.h`：`ncclNetDeviceType`(4)、`ncclNetDeviceHandle_v7_t`(5)
- `src/include/nccl_device/ptr.h`：`ncclSymPtr`(11)
- `src/include/nccl_device/utility.h`：`ValueAsType`(1)、`匿名联合体@utility.h:102`(2)、`匿名联合体@utility.h:308`(2)、`匿名联合体@utility.h:312`(2)、`匿名联合体@utility.h:316`(2)、`匿名联合体@utility.h:320`(2)、`匿名联合体@utility.h:324`(2)、`IntSeq`(0)、`IntSeqUpTo`(0)、`IntSeqUpTo<n, n, i...>`(1)、`Present<>`(0)、`Present<H, T...>`(4)、`Absent`(0)、`Optional`(4)
- `src/include/sym_kernels.h`：`ncclSymkKernelId`(13)、`ncclSymkDevComm`(2)、`ncclSymkState`(2)、`ncclSymkChannelWorkRange`(2)、`ncclSymkDevWork`(10)、`ncclSymkDevWorkArgs`(4)、`ncclSymkDevWorkArgs4K`(2)

### 14. `b14_gin` —— GIN：GPU 发起的网络通信

- `src/gin/gin_host_proxy.cc`：`ginProxyGfdState`(4)、`ginProxyHostGpuCtx`(10)、`ginProxyCtx`(13)
- `src/include/gin/gin_host.h`：`ncclGinState`(18)
- `src/include/nccl_device/gin.h`：`ncclGin_None`(0)、`ncclGin_SignalAdd`(2)、`ncclGin_SignalInc`(1)、`ncclGin_CounterInc`(1)、`ncclGin_DescriptorSmem`(1)、`ncclGin_BackendMask`(21)
- `src/include/nccl_device/gin/gdaki/gin_gdaki.h`：`ncclGinApi_Put<NCCL_NET_DEVICE_GIN_GDAKI>`(1)、`ncclGinApi_PutValue<NCCL_NET_DEVICE_GIN_GDAKI>`(1)、`ncclGinApi_ResetCounter<NCCL_NET_DEVICE_GIN_GDAKI>`(1)、`ncclGinApi_ResetSignal<NCCL_NET_DEVICE_GIN_GDAKI>`(1)、`ncclGinApi_GetCounterPtr<NCCL_NET_DEVICE_GIN_GDAKI>`(1)、`ncclGinApi_GetSignalPtr<NCCL_NET_DEVICE_GIN_GDAKI>`(1)、`ncclGinApi_Flush<NCCL_NET_DEVICE_GIN_GDAKI>`(1)
- `src/include/nccl_device/gin/gdaki/gin_gdaki_device_host_common.h`：`ncclGinGdakiGlobalGPUBufferTable`(3)、`ncclGinGdakiGPUContext`(5)、`ncclGinGdakiMemHandle`(2)
- `src/include/nccl_device/gin/gin_device_common.h`：`ncclGinCtx`(4)、`ncclGinCtx_M`(0)、`ncclGinDescriptorSmem`(1)、`ncclGinApi_Put`(1)、`ncclGinApi_PutValue`(1)、`ncclGinApi_GetSignalPtr`(1)、`ncclGinApi_GetCounterPtr`(1)、`ncclGinApi_ResetSignal`(1)、`ncclGinApi_ResetCounter`(1)、`ncclGinApi_Flush`(1)
- `src/include/nccl_device/gin/gin_device_host_common.h`：`ncclGinSignalOp_t`(2)
- `src/include/nccl_device/gin/proxy/gin_proxy.h`：`ncclGinApi_GetCounterPtr<NCCL_NET_DEVICE_GIN_PROXY>`(1)、`ncclGinApi_ResetCounter<NCCL_NET_DEVICE_GIN_PROXY>`(1)、`ncclGinApi_GetSignalPtr<NCCL_NET_DEVICE_GIN_PROXY>`(1)、`ncclGinApi_ResetSignal<NCCL_NET_DEVICE_GIN_PROXY>`(1)、`ncclGinApi_Flush<NCCL_NET_DEVICE_GIN_PROXY>`(1)、`ncclGinApi_Put<NCCL_NET_DEVICE_GIN_PROXY>`(1)、`ncclGinApi_PutValue<NCCL_NET_DEVICE_GIN_PROXY>`(1)
- `src/include/nccl_device/gin/proxy/gin_proxy_device_host_common.h`：`ncclGinProxyOp_t`(7)、`ncclGinProxyQword_t`(43)、`ncclGinProxyGfdQwordIdx_t`(11)、`ncclGinProxyGfd_t`(1)、`ncclGinProxyGpuCtx_t`(7)
- `src/include/nccl_device/gin_barrier.h`：`ncclGinFenceLevel`(1)、`ncclGinBarrierSession`(3)
- `src/transport/gdaki/gin_host_gdaki.cc`：`GdakiHostGPUMemHandle`(10)、`GdakiGlobalGPUBufferTable`(17)、`gdaki_mem_handle`(4)、`gdaki_exch_info`(5)、`gdaki_context`(26)

### 15. `b15_ras` —— RAS 可靠性子系统

- `src/include/ras.h`：`rasRankInit`(6)
- `src/ras/client_support.cc`：`rasValCount`(3)、`rasACStatus`(5)、`rasACError`(4)、`rasAuxComm`(9)、`rasAuxPeerInfo`(2)、`rasAuxCommRank`(2)
- `src/ras/collectives.cc`：`rasCollHistoryEntry`(2)
- `src/ras/ras.cc`：`rasNotificationType`(2)、`rasNotification`(4)
- `src/ras/ras_internal.h`：`rasMsgType`(6)、`rasCollectiveType`(4)、`rasCommId`(3)、`rasCollRequest`(10)、`rasCollResponse`(6)、`rasPeerInfo`(6)、`rasMsg`(27)、`rasMsgMeta`(5)、`rasCollective`(17)、`rasCollConns`(7)、`rasCollConns::negativeMin`(3)、`rasCollComms`(2)、`rasCollComms::comm`(5)、`comm::rank`(11)、`rasCollCommsMissingRank`(4)、`rasLinkConn`(4)、`rasLink`(3)、`rasConnection`(17)、`rasSocketStatus`(5)、`rasSocket`(12)、`rasClientStatus`(6)、`rasOutputFormat`(2)、`rasClient`(12)

### 16. `b16_plugin_net` —— 插件接口：Net / CollNet / Env

- `src/include/plugin/env/env_v1.h`：`ncclEnv_v1_t`(4)
- `src/include/plugin/net/net_v10.h`：`ncclNetVDeviceProps_v10_t`(2)、`ncclNetCommConfig_v10_t`(1)、`ncclNetProperties_v10_t`(16)、`ncclNet_v10_t`(20)、`ncclNetSGE_v10_t`(3)、`ncclCollNet_v10_t`(18)
- `src/include/plugin/net/net_v11.h`：`ncclNetVDeviceProps_v11_t`(2)、`ncclNetCommConfig_v11_t`(1)、`ncclNetProperties_v11_t`(17)、`ncclNetCommAttr_v11_t`(4)、`ncclNetAttr_v11_t`(5)、`ncclNet_v11_t`(22)、`ncclNetSGE_v11_t`(3)、`ncclCollNet_v11_t`(19)、`ncclGin_v11_t`(19)
- `src/include/plugin/net/net_v6.h`：`ncclNetProperties_v6_t`(9)、`ncclNet_v6_t`(17)、`ncclCollNet_v6_t`(15)
- `src/include/plugin/net/net_v7.h`：`ncclNetProperties_v7_t`(11)、`ncclNet_v7_t`(19)、`ncclCollNet_v7_t`(15)
- `src/include/plugin/net/net_v8.h`：`ncclNetProperties_v8_t`(12)、`ncclNet_v8_t`(19)、`ncclNetSGE_v8_t`(3)、`ncclCollNet_v8_t`(17)
- `src/include/plugin/net/net_v9.h`：`ncclNetVDeviceProps_v9_t`(2)、`ncclNetProperties_v9_t`(16)、`ncclNet_v9_t`(20)、`ncclNetSGE_v9_t`(3)、`ncclCollNet_v9_t`(18)
- `src/include/plugin/plugin.h`：`ncclPluginType`(4)
- `src/plugin/env.cc`：`匿名枚举@env.cc:29`(3)
- `src/plugin/net.cc`：`ncclNetPluginState`(5)、`netPluginLib`(14)

### 17. `b17_plugin_prof_tuner` —— 插件接口：Profiler / Tuner

- `src/include/plugin/nccl_profiler.h`：`匿名枚举@nccl_profiler.h:10`(12)、`ncclProfilerEventState_t`(25)、`ncclProfilerNetType`(2)
- `src/include/plugin/profiler/net_ib_v1.h`：`匿名枚举@net_ib_v1.h:12`(1)、`ncclProfilerNetIbDescr_v1_t`(7)
- `src/include/plugin/profiler/net_socket_v1.h`：`匿名枚举@net_socket_v1.h:12`(1)、`ncclProfilerNetSockDescr_v1_t`(5)
- `src/include/plugin/profiler/profiler_v1.h`：`ncclProfilerEventDescr_v1_t`(38)、`ncclProfilerEventStateArgs_v1_t`(5)、`ncclProfiler_v1_t`(6)
- `src/include/plugin/profiler/profiler_v2.h`：`ncclProfilerEventDescr_v2_t`(35)、`ncclProfilerEventStateArgs_v2_t`(5)、`ncclProfiler_v2_t`(6)
- `src/include/plugin/profiler/profiler_v3.h`：`ncclProfilerEventDescr_v3_t`(39)、`ncclProfilerEventStateArgs_v3_t`(5)、`ncclProfiler_v3_t`(6)
- `src/include/plugin/profiler/profiler_v4.h`：`ncclProfilerEventDescr_v4_t`(37)、`ncclProfilerEventStateArgs_v4_t`(8)、`ncclProfiler_v4_t`(6)
- `src/include/plugin/profiler/profiler_v5.h`：`ncclProfilerEventDescr_v5_t`(57)、`ncclProfilerEventStateArgs_v5_t`(8)、`ncclProfiler_v5_t`(6)
- `src/include/plugin/tuner/tuner_v2.h`：`ncclTuner_v2_t`(4)
- `src/include/plugin/tuner/tuner_v3.h`：`ncclTuner_v3_t`(4)
- `src/include/plugin/tuner/tuner_v4.h`：`ncclTuner_v4_t`(4)
- `src/include/plugin/tuner/tuner_v5.h`：`ncclNvlDomainInfo_v5_t`(3)、`ncclTunerConstants_v5_t`(7)、`ncclTuner_v5_t`(4)
- `src/include/profiler.h`：`ncclProfilerProxy`(6)、`groupApiState`(3)、`ncclProfilerApiState`(6)
- `src/plugin/profiler.cc`：`匿名枚举@profiler.cc:34`(3)
- `src/plugin/tuner.cc`：`匿名枚举@tuner.cc:27`(3)

### 18. `b18_ext_examples` —— 外部插件示例与示例程序

- `examples/01_communicators/02_one_device_per_pthread/main.cc`：`threadData_t`(4)
- `examples/common/src/utils.cc`：`context_t`(10)
- `ext-net/example/nccl/common.h`：〔副本〕`ncclDebugLogLevel`(0)、`ncclDebugLogSubSys`(15)、`匿名枚举@common.h:17`(4)
- `ext-net/example/nccl/err.h`：`ncclResult_t`(7)
- `ext-net/example/nccl/net_device.h`：`ncclNetDeviceType`(2)、〔副本〕`ncclNetDeviceHandle_v7_t`(0)
- `ext-net/example/nccl/net_v10.h`：〔副本〕`ncclNetVDeviceProps_v10_t`(0)、〔副本〕`ncclNetCommConfig_v10_t`(0)、〔副本〕`ncclNetProperties_v10_t`(0)、〔副本〕`ncclNet_v10_t`(0)
- `ext-net/example/nccl/net_v11.h`：〔副本〕`ncclNetVDeviceProps_v11_t`(0)、〔副本〕`ncclNetCommConfig_v11_t`(0)、〔副本〕`ncclNetProperties_v11_t`(0)、〔副本〕`ncclNetCommAttr_v11_t`(0)、〔副本〕`ncclNetAttr_v11_t`(0)、〔副本〕`ncclNet_v11_t`(0)
- `ext-net/example/nccl/net_v2.h`：`ncclNet_v2_t`(17)
- `ext-net/example/nccl/net_v3.h`：`ncclNet_v3_t`(16)
- `ext-net/example/nccl/net_v4.h`：`ncclNetProperties_v4_t`(7)、`ncclNet_v4_t`(16)
- `ext-net/example/nccl/net_v5.h`：`ncclNet_v5_t`(16)
- `ext-net/example/nccl/net_v6.h`：〔副本〕`ncclNetProperties_v6_t`(0)、〔副本〕`ncclNet_v6_t`(0)
- `ext-net/example/nccl/net_v7.h`：〔副本〕`ncclNetProperties_v7_t`(0)、〔副本〕`ncclNet_v7_t`(0)
- `ext-net/example/nccl/net_v8.h`：〔副本〕`ncclNetProperties_v8_t`(0)、〔副本〕`ncclNet_v8_t`(0)
- `ext-net/example/nccl/net_v9.h`：〔副本〕`ncclNetVDeviceProps_v9_t`(0)、〔副本〕`ncclNetProperties_v9_t`(0)、〔副本〕`ncclNet_v9_t`(0)
- `ext-net/example/nccl/types.h`：`ncclDataType_t`(15)
- `ext-profiler/example/event.h`：`netPlugin`(17)、`kernelCh`(7)、`proxyStep`(10)、`proxyOp`(15)、`proxyCtrl`(6)、`taskEventBase`(8)、`collective`(14)、`p2p`(9)、`group`(9)、`collApi`(16)、`p2pApi`(15)、`kernelLaunch`(7)、`groupApi`(14)、`context`(36)
- `ext-profiler/example/nccl/common.h`：〔副本〕`ncclDebugLogLevel`(0)、〔副本〕`ncclDebugLogSubSys`(0)
- `ext-profiler/example/nccl/err.h`：〔副本〕`ncclResult_t`(0)
- `ext-profiler/example/nccl/net_ib_v1.h`：`匿名枚举@net_ib_v1.h:12`(1)、〔副本〕`ncclProfilerNetIbDescr_v1_t`(0)
- `ext-profiler/example/nccl/net_socket_v1.h`：`匿名枚举@net_socket_v1.h:12`(1)、〔副本〕`ncclProfilerNetSockDescr_v1_t`(0)
- `ext-profiler/example/nccl/profiler.h`：`匿名枚举@profiler.h:15`(12)、`ncclProfilerEventState_t`(25)
- `ext-profiler/example/nccl/profiler_net.h`：〔副本〕`ncclProfilerNetType`(0)
- `ext-profiler/example/nccl/profiler_v1.h`：〔副本〕`ncclProfilerEventDescr_v1_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v1_t`(0)、〔副本〕`ncclProfiler_v1_t`(0)
- `ext-profiler/example/nccl/profiler_v2.h`：〔副本〕`ncclProfilerEventDescr_v2_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v2_t`(0)、〔副本〕`ncclProfiler_v2_t`(0)
- `ext-profiler/example/nccl/profiler_v3.h`：〔副本〕`ncclProfilerEventDescr_v3_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v3_t`(0)、〔副本〕`ncclProfiler_v3_t`(0)
- `ext-profiler/example/nccl/profiler_v4.h`：〔副本〕`ncclProfilerEventDescr_v4_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v4_t`(0)、〔副本〕`ncclProfiler_v4_t`(0)
- `ext-profiler/example/nccl/profiler_v5.h`：`ncclProfilerEventDescr_v5_t`(57)、〔副本〕`ncclProfilerEventStateArgs_v5_t`(0)、〔副本〕`ncclProfiler_v5_t`(0)
- `ext-profiler/example/nccl/types.h`：〔副本〕`ncclDataType_t`(0)
- `ext-profiler/example/queue.h`：`profilerQueue`(2)
- `ext-profiler/inspector/inspector.cc`：`inspectorCommInfoList`(3)、`inspectorState`(2)、`inspectorDumpThread`(12)、`匿名结构体@inspector.cc:899`(4)
- `ext-profiler/inspector/inspector.h`：`ncclFunc_t`(9)、`inspectorResult_t`(16)、`inspectorTimingSource_t`(3)、`inspectorEventTraceInfo`(2)、`inspectorEventTrkColl_t`(3)、`inspectorEventTrkKernel_t`(4)、`inspectorEventTrkKernelInfo`(1)、`inspectorEventTrkCollInfo`(4)、`inspectorCompletedCollInfo`(8)、`匿名枚举@inspector.h:100`(1)、`inspectorCommInfo`(10)、`inspectorKernelChInfo`(8)、`inspectorCollInfo`(14)
- `ext-profiler/inspector/json.cc`：`jsonFileOutput`(5)
- `ext-profiler/inspector/json.h`：`jsonState_t`(6)、`jsonResult_t`(9)
- `ext-profiler/inspector/nccl/common.h`：〔副本〕`ncclDataType_t`(0)、〔副本〕`ncclDebugLogLevel`(0)、〔副本〕`ncclResult_t`(0)、`ncclDebugLogSubSys`(18)
- `ext-profiler/inspector/nccl/profiler.h`：`匿名枚举@profiler.h:15`(12)、〔副本〕`ncclProfilerEventState_t`(0)
- `ext-profiler/inspector/nccl/profiler_net.h`：〔副本〕`ncclProfilerNetType`(0)
- `ext-profiler/inspector/nccl/profiler_v1.h`：〔副本〕`ncclProfilerEventDescr_v1_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v1_t`(0)、〔副本〕`ncclProfiler_v1_t`(0)
- `ext-profiler/inspector/nccl/profiler_v2.h`：〔副本〕`ncclProfilerEventDescr_v2_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v2_t`(0)、〔副本〕`ncclProfiler_v2_t`(0)
- `ext-profiler/inspector/nccl/profiler_v3.h`：〔副本〕`ncclProfilerEventDescr_v3_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v3_t`(0)、〔副本〕`ncclProfiler_v3_t`(0)
- `ext-profiler/inspector/nccl/profiler_v4.h`：〔副本〕`ncclProfilerEventDescr_v4_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v4_t`(0)、〔副本〕`ncclProfiler_v4_t`(0)
- `ext-profiler/inspector/nccl/profiler_v5.h`：〔副本〕`ncclProfilerEventDescr_v5_t`(0)、〔副本〕`ncclProfilerEventStateArgs_v5_t`(0)、〔副本〕`ncclProfiler_v5_t`(0)
- `ext-profiler/inspector/nccl/types.h`：〔副本〕`ncclDataType_t`(0)
- `ext-tuner/basic/nccl/common.h`：〔副本〕`ncclDebugLogLevel`(0)、〔副本〕`ncclDebugLogSubSys`(0)
- `ext-tuner/basic/nccl/err.h`：〔副本〕`ncclResult_t`(0)
- `ext-tuner/basic/nccl/tuner.h`：〔副本〕`ncclFunc_t`(0)、〔副本〕`ncclTuner_v4_t`(0)
- `ext-tuner/example/nccl/common.h`：〔副本〕`ncclDebugLogLevel`(0)、〔副本〕`ncclDebugLogSubSys`(0)
- `ext-tuner/example/nccl/err.h`：〔副本〕`ncclResult_t`(0)
- `ext-tuner/example/nccl/tuner.h`：〔副本〕`ncclFunc_t`(0)、〔副本〕`ncclNvlDomainInfo_v5_t`(0)、`ncclTunerConstants_v5_t`(6)、〔副本〕`ncclTuner_v5_t`(0)
- `ext-tuner/example/plugin.c`：`TuningConfig`(10)、`TunerContext`(7)
- `ext-tuner/example/test/test_plugin.c`：`TestCase`(3)

### 19. `b19_utils` —— 通用工具：内存池、队列、位运算、NVML / GDRCopy 封装

- `src/include/bitops.h`：`匿名联合体@bitops.h:103`(2)、`匿名联合体@bitops.h:111`(2)、`匿名联合体@bitops.h:120`(2)、`ncclToUnsigned<char>`(1)、`ncclToUnsigned<signed char>`(1)、`ncclToUnsigned<unsigned char>`(1)、`ncclToUnsigned<signed short>`(1)、`ncclToUnsigned<unsigned short>`(1)、`ncclToUnsigned<signed int>`(1)、`ncclToUnsigned<unsigned int>`(1)、`ncclToUnsigned<signed long>`(1)、`ncclToUnsigned<unsigned long>`(1)、`ncclToUnsigned<signed long long>`(1)、`ncclToUnsigned<unsigned long long>`(1)、`匿名联合体@bitops.h:385`(2)
- `src/include/gdrwrap.h`：`gdr_mh_s`(1)、`gdr_info`(7)、`gdr_mem_desc`(5)
- `src/include/nvmlwrap.h`：`nvmlEnableState_enum`(2)、`nvmlNvLinkCapability_enum`(7)、`nvmlReturn_enum`(21)、`nvmlPciInfo_st`(10)、`nvmlGpuP2PStatus_enum`(7)、`nvmlGpuP2PCapsIndex_enum`(6)、`nvmlValueType_enum`(6)、`nvmlValue_st`(5)、`nvmlFieldValue_st`(7)、`nvmlGpuFabricInfo_t`(4)、`nvmlGpuFabricInfo_v2_t`(6)、`nvmlPlatformInfo_v2_t`(8)、`nvmlConfComputeSystemState_st`(3)、`nvmlSystemConfComputeSettings_v1_t`(5)、`ncclNvmlDeviceInfo`(3)、`ncclNvmlDevicePairInfo`(2)、`ncclNvmlCCStatus`(3)
- `src/include/nvtx.h`：`nccl_domain`(1)、`payload_schema`(4)、`ncclOptionalNvtxScopedRange`(5)、`ncclOptionalNvtxPayloadRange`(9)
- `src/include/utils.h`：`netIf`(2)、`ncclThreadSignal`(2)、`ncclMemoryStack`(4)、`ncclMemoryStack::Hunk`(2)、`ncclMemoryStack::Unhunk`(2)、`ncclMemoryStack::Frame`(5)、`ncclMemoryPool`(2)、`ncclMemoryPool::Cell`(1)、`ncclIntruQueue`(2)、`ncclIntruQueueMpsc`(3)
- `src/misc/nvmlwrap.cc`：`nvmlCCInfoInternal`(2)、`Symbol`(2)

### 20. `b20_ibvcore_1` —— 第三方 ibvcore.h（第 1/2 部分）

- `src/include/ibvcore.h`：`ibv_gid`(4)、`ibv_node_type`(7)、`ibv_transport_type`(5)、`ibv_device_cap_flags`(17)、`ibv_atomic_cap`(3)、`ibv_device_attr`(40)、`ibv_mtu`(5)、`ibv_port_state`(6)、`匿名枚举@ibvcore.h:157`(5)、`ibv_port_cap_flags`(19)、`ibv_port_attr`(23)、`ibv_event_type`(22)、`ibv_async_event`(8)、`ibv_wc_status`(22)、`ibv_wc_opcode`(8)、`ibv_wc_flags`(2)、`ibv_wc`(13)、`ibv_access_flags`(6)、`ibv_pd`(2)、`ibv_xrcd_init_attr_mask`(3)、`ibv_xrcd_init_attr`(3)、`ibv_xrcd`(1)、`ibv_rereg_mr_flags`(4)、`ibv_mr`(7)、`ibv_mw_type`(2)、`ibv_mw`(3)、`ibv_global_route`(5)、`ibv_grh`(6)、`ibv_rate`(18)、`ibv_ah_attr`(7)、`ibv_srq_attr_mask`(2)、`ibv_srq_attr`(3)、`ibv_srq_init_attr`(2)、`ibv_srq_type`(2)、`ibv_srq_init_attr_mask`(5)、`ibv_srq_init_attr_ex`(7)、`ibv_qp_type`(10)、`ibv_qp_cap`(5)

### 21. `b20_ibvcore_2` —— 第三方 ibvcore.h（第 2/2 部分）

- `src/include/ibvcore.h`：`ibv_qp_init_attr`(8)、`ibv_qp_init_attr_mask`(3)、`ibv_qp_init_attr_ex`(10)、`ibv_qp_open_attr_mask`(5)、`ibv_qp_open_attr`(5)、`ibv_qp_attr_mask`(21)、`ibv_qp_state`(8)、`ibv_mig_state`(3)、`ibv_qp_attr`(25)、`ibv_wr_opcode`(7)、`ibv_send_flags`(4)、`ibv_sge`(3)、`ibv_send_wr`(24)、`ibv_recv_wr`(4)、`ibv_mw_bind`(6)、`ibv_srq`(14)、`ibv_event_flags`(1)、`ibv_qp`(13)、`ibv_comp_channel`(3)、`ibv_cq`(9)、`ibv_ah`(3)、`ibv_flow_flags`(2)、`ibv_flow_attr_type`(3)、`ibv_flow_spec_type`(4)、`ibv_flow_eth_filter`(4)、`ibv_flow_spec_eth`(4)、`ibv_flow_ipv4_filter`(2)、`ibv_flow_spec_ipv4`(4)、`ibv_flow_tcp_udp_filter`(2)、`ibv_flow_spec_tcp_udp`(4)、`ibv_flow_spec`(6)、`ibv_flow_attr`(7)、`ibv_flow`(3)、`ibv_device_ops`(2)、`匿名枚举@ibvcore.h:891`(2)、`ibv_device`(7)、`verbs_device`(5)、`ibv_context_ops`(32)、`ibv_context`(7)、`verbs_context_mask`(5)、`verbs_context`(17)、`ibv_ece`(3)

### 22. `b21_nvtx3` —— 第三方 NVTX3

- `src/include/nvtx3/nvToolsExt.h`：`nvtxColorType_t`(2)、`nvtxMessageType_t`(4)、`nvtxMessageValue_t`(3)、`nvtxPayloadType_t`(7)、`nvtxEventAttributes_v2`(10)、`nvtxEventAttributes_v2::payload_t`(6)、`nvtxResourceGenericType_t`(5)、`nvtxResourceAttributes_v0`(6)、`nvtxResourceAttributes_v0::identifier_t`(2)
- `src/include/nvtx3/nvToolsExtCounters.h`：`nvtxSemanticsCounter_v1`(7)、`nvtxSemanticsCounter_v1::limits_t`(3)、`nvtxCountersAttr_v1`(5)、`nvtxCountersBatch_v1`(5)
- `src/include/nvtx3/nvToolsExtCuda.h`：`nvtxResourceCUDAType_t`(4)
- `src/include/nvtx3/nvToolsExtCudaRt.h`：`nvtxResourceCUDARTType_t`(3)
- `src/include/nvtx3/nvToolsExtMem.h`：`nvtxMemRegionRef_t`(2)、`nvtxMemVirtualRangeDesc_v1`(2)、`nvtxMemHeapDesc_v1`(10)、`nvtxMemRegionsRegisterBatch_v1`(8)、`nvtxMemRegionsResizeBatch_v1`(6)、`nvtxMemRegionsUnregisterBatch_v1`(6)、`nvtxMemRegionNameDesc_v1`(6)、`nvtxMemRegionsNameBatch_v1`(7)、`nvtxMemPermissionsAssignRegionDesc_v1`(3)、`nvtxMemPermissionsAssignBatch_v1`(8)、`NvtxExtMemCallbackId`(17)
- `src/include/nvtx3/nvToolsExtMemCudaRt.h`：`nvtxMemCudaArrayRangeDesc_v1`(6)、`nvtxMemCuArrayRangeDesc_v1`(6)
- `src/include/nvtx3/nvToolsExtOpenCL.h`：`nvtxResourceOpenCLType_t`(7)
- `src/include/nvtx3/nvToolsExtPayload.h`：`nvtxPayloadEntryTypeInfo_v1`(2)、`nvtxPayloadData_v1`(3)、`nvtxSemanticsHeader_v1`(4)、`nvtxPayloadSchemaEntry_v1`(8)、`nvtxPayloadSchemaExtension_v1`(4)、`nvtxPayloadSchemaAttr_v1`(10)、`nvtxPayloadEnum_v1`(3)、`nvtxPayloadEnumAttr_v1`(7)、`nvtxScopeAttr_v1`(4)
- `src/include/nvtx3/nvToolsExtSemanticsCounters.h`：〔副本〕`nvtxSemanticsCounter_v1`(0)、〔副本〕`nvtxSemanticsCounter_v1::limits_t`(0)
- `src/include/nvtx3/nvToolsExtSemanticsScope.h`：`nvtxSemanticsScope_v1`(2)
- `src/include/nvtx3/nvToolsExtSync.h`：`nvtxResourceSyncPosixThreadType_t`(6)、`nvtxResourceSyncWindowsType_t`(5)、`nvtxResourceSyncLinuxType_t`(7)、`nvtxSyncUserAttributes_v0`(4)
- `src/include/nvtx3/nvtx3.hpp`：`always_false`(0)、`has_name`(0)、`has_name<T, decltype((void)T::name, void())>`(0)、`has_id`(0)、`has_id<T, decltype((void)T::id, void())>`(0)、`has_message`(0)、`has_message<T, decltype((void)T::message, void())>`(0)、`is_c_string`(0)、`is_c_string<T, typename std::enable_if<std::is_convertible<T, char const*>::value||std::is_convertible<T, wchar_t const*>::value>::type>`(0)、`domain`(6)、`domain::global`(0)、`rgb`(5)、`argb`(2)、`color`(9)、`category`(6)、`named_category_in`(5)、`registered_string_in`(6)、`message`(7)、`payload`(6)、`event_attributes`(6)、`scoped_range_in`(4)、`optional_scoped_range_in`(6)、`range_handle`(6)、`unique_range_in`(4)、`unique_range_in::end_range_handle`(2)
- `src/include/nvtx3/nvtxDetail/nvtxExtImpl.h`：`nvtxExtGlobals1_t`(1)
- `src/include/nvtx3/nvtxDetail/nvtxExtPayloadHelperInternal.h`：`struct_id`(1)
- `src/include/nvtx3/nvtxDetail/nvtxExtPayloadTypeInfo.h`：`_nvtx__PASTE_type`(2)、`_nvtx__PASTE_tname`(2)
- `src/include/nvtx3/nvtxDetail/nvtxExtTypes.h`：`nvtxExtModuleSegment_t`(3)、`nvtxExtModuleInfo_t`(8)
- `src/include/nvtx3/nvtxDetail/nvtxImpl.h`：`nvtxGlobals_t`(73)
- `src/include/nvtx3/nvtxDetail/nvtxTypes.h`：`NvtxCallbackModule`(9)、`NvtxCallbackIdCore`(18)、`NvtxCallbackIdCore2`(18)、`NvtxCallbackIdCuda`(11)、`NvtxCallbackIdCudaRt`(9)、`NvtxCallbackIdOpenCL`(17)、`NvtxCallbackIdSync`(9)、`NvtxExportTableID`(6)、`NvtxExportTableCallbacks`(2)、`NvtxExportTableVersionInfo`(4)

### 23. `b22_doca_1` —— 第三方 DOCA GPUNetIO（第 1/2 部分）

- `src/transport/gdaki/doca-gpunetio/include/common/doca_gpunetio_verbs_def.h`：`匿名枚举@doca_gpunetio_verbs_def.h:137`(22)、`匿名枚举@doca_gpunetio_verbs_def.h:162`(4)、`匿名枚举@doca_gpunetio_verbs_def.h:169`(6)、`doca_gpu_dev_verbs_wqe_ctrl_flags`(7)、`匿名枚举@doca_gpunetio_verbs_def.h:196`(2)、`doca_gpu_dev_verbs_mem_type`(4)、`doca_gpu_dev_verbs_qp_type`(1)、`doca_gpu_dev_verbs_exec_scope`(2)、`doca_gpu_dev_verbs_sync_scope`(4)、`doca_gpu_dev_verbs_resource_sharing_mode`(4)、`doca_gpu_dev_verbs_nic_handler`(5)、`doca_gpu_dev_verbs_gpu_code_opt`(3)、`doca_gpu_dev_verbs_signal_op`(1)、`匿名枚举@doca_gpunetio_verbs_def.h:278`(4)、`匿名枚举@doca_gpunetio_verbs_def.h:285`(1)、`匿名枚举@doca_gpunetio_verbs_def.h:289`(12)、`doca_gpunetio_ib_mlx5_wqe_data_seg`(3)、`doca_gpunetio_ib_mlx5_wqe_ctrl_seg`(6)、`doca_gpunetio_ib_mlx5_wqe_raddr_seg`(3)、`doca_gpunetio_ib_mlx5_wqe_atomic_seg`(2)、`doca_gpunetio_ib_mlx5_wqe_inl_data_seg`(1)、`doca_gpunetio_ib_mlx5_tm_cqe`(3)、`doca_gpunetio_ib_ibv_tmh`(4)、`doca_gpunetio_ib_mlx5_cqe64`(23)、`doca_gpunetio_ib_mlx5_err_cqe_ex`(11)
- `src/transport/gdaki/doca-gpunetio/include/common/doca_gpunetio_verbs_dev.h`：`doca_gpu_dev_verbs_wqe_ctrl_seg`(7)、`doca_gpu_dev_verbs_wqe_wait_seg`(3)、`doca_gpu_dev_verbs_addr`(2)、`doca_gpu_dev_verbs_wqe`(21)、`doca_gpu_dev_verbs_cq`(9)、`doca_gpu_dev_verbs_qp`(30)
- `src/transport/gdaki/doca-gpunetio/include/host/doca_error.h`：`doca_error`(32)
- `src/transport/gdaki/doca-gpunetio/include/host/doca_gpunetio.h`：`doca_gpu_mem_type`(3)、`doca_gpu_verbs_qp`(10)、`doca_gpu_verbs_qp_error_info`(6)
- `src/transport/gdaki/doca-gpunetio/include/host/doca_gpunetio_high_level.h`：`doca_gpu_verbs_mem_reg_type`(4)、`doca_gpu_verbs_qp_init_attr_hl`(5)、`doca_gpu_verbs_qp_hl`(14)、`doca_gpu_verbs_qp_group_hl`(2)
- `src/transport/gdaki/doca-gpunetio/include/host/doca_verbs.h`：`doca_verbs_qp_state`(5)、`doca_verbs_addr_type`(4)、`doca_verbs_mtu_size`(6)、`doca_verbs_uar_allocation_type`(3)、`doca_verbs_cq_overrun`(2)、`doca_verbs_srq_type`(2)、`doca_verbs_qp_atomic_type`(3)、`doca_verbs_gid`(1)
- `src/transport/gdaki/doca-gpunetio/include/host/mlx5_prm.h`：`匿名枚举@mlx5_prm.h:39`(2)、`匿名枚举@mlx5_prm.h:44`(3)、`匿名枚举@mlx5_prm.h:50`(3)、`匿名枚举@mlx5_prm.h:56`(7)、`匿名枚举@mlx5_prm.h:66`(7)、`匿名枚举@mlx5_prm.h:76`(1)、`匿名枚举@mlx5_prm.h:80`(2)、`mlx5_ifc_cqc_bits`(46)、`mlx5_ifc_create_cq_in_bits`(12)、`mlx5_err_cqe_ex`(11)

### 24. `b22_doca_2` —— 第三方 DOCA GPUNetIO（第 2/2 部分）

- `src/transport/gdaki/doca-gpunetio/src/doca_gpunetio.cpp`：`doca_gpu_mtable`(7)、`doca_gpu`(9)、`doca_gpu_verbs_service`(4)、`pair_ptr_cucontext_hash`(1)
- `src/transport/gdaki/doca-gpunetio/src/doca_gpunetio_gdrcopy.cpp`：〔副本〕`gdr_mh_s`(0)、`doca_gpu_gdrcopy_function_table`(11)
- `src/transport/gdaki/doca-gpunetio/src/doca_internal.hpp`：`doca_internal_mlx5_wqe_data_seg`(3)、`doca_internal_mlx5_wqe_mprq_next_seg`(4)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_cq.hpp`：`doca_verbs_cq_attr`(8)、`doca_verbs_cq`(26)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_cuda_wrapper.h`：`cudaError_enum`(2)、`CUmemRangeHandleType_enum`(2)、`CUpointer_attribute_enum`(1)、`CUdevice_attribute_enum`(1)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_device_attr.hpp`：`doca_verbs_device_attr`(26)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_ibv_wrapper.h`：`ibv_gid`(4)、〔副本〕`ibv_global_route`(0)、〔副本〕`ibv_ah_attr`(0)、〔副本〕`ibv_atomic_cap`(0)、`ibv_device_attr`(40)、〔副本〕`ibv_pd`(0)、`ibv_access_flags`(11)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_mlx5dv_wrapper.h`：`mlx5_ib_uapi_uar_alloc_type`(2)、`mlx5dv_devx_umem_in_mask`(1)、`mlx5dv_devx_umem_in`(6)、`mlx5dv_obj_type`(8)、`mlx5dv_devx_umem`(1)、`mlx5dv_devx_obj`(1)、`doca_gpunetio_ib_mlx5_wqe_av`(15)、`mlx5dv_ah`(2)、`mlx5dv_pd`(2)、`mlx5dv_obj`(24)、`mlx5dv_devx_uar`(5)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_qp.cpp`：`匿名枚举@doca_verbs_qp.cpp:63`(7)、`doca_verbs_qp_state_mod`(5)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_qp.hpp`：`doca_verbs_ah_attr`(9)、`doca_verbs_qp_init_attr`(21)、`doca_verbs_qp_attr`(17)、`doca_verbs_qp`(59)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_srq.hpp`：`doca_verbs_srq_init_attr`(6)、`doca_verbs_srq`(26)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_uar.hpp`：`doca_verbs_uar`(12)
- `src/transport/gdaki/doca-gpunetio/src/doca_verbs_umem.hpp`：`doca_verbs_umem`(16)

### 25. `b23_mlx5ifc_1` —— 第三方 mlx5_ifc.h 硬件命令格式（第 1/4 部分）

- `src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h`：`mlx5_cap_mode`(2)、`匿名枚举@mlx5_ifc.h:61`(96)、`匿名枚举@mlx5_ifc.h:160`(16)、`匿名枚举@mlx5_ifc.h:179`(3)、`匿名枚举@mlx5_ifc.h:185`(1)、`匿名枚举@mlx5_ifc.h:189`(2)、`mlx5_event`(2)、`匿名枚举@mlx5_ifc.h:199`(1)、`mlx5_ifc_atomic_caps_bits`(17)、`mlx5_ifc_roce_cap_bits`(18)、`匿名枚举@mlx5_ifc.h:259`(1)、`mlx5_ifc_flow_table_context_bits`(15)、`mlx5_ifc_create_flow_table_in_bits`(12)、`mlx5_ifc_create_flow_table_out_bits`(6)、`mlx5_ifc_destroy_flow_table_in_bits`(12)、`mlx5_ifc_query_flow_table_in_bits`(10)、`mlx5_ifc_query_flow_table_out_bits`(5)、`mlx5_ifc_sync_steering_in_bits`(5)、`mlx5_ifc_sync_steering_out_bits`(4)、`mlx5_ifc_device_mem_cap_bits`(17)、`mlx5_ifc_flow_table_fields_supported_bits`(87)、`mlx5_ifc_dr_match_spec_bits`(35)、`mlx5_ifc_dr_match_set_misc_bits`(40)、`mlx5_ifc_dr_match_set_misc2_bits`(27)、`mlx5_ifc_dr_match_set_misc3_bits`(24)、`mlx5_ifc_dr_match_set_misc4_bits`(16)、`mlx5_ifc_dr_match_set_misc5_bits`(9)、`mlx5_ifc_dr_match_param_bits`(7)、`mlx5_ifc_flow_table_prop_layout_bits`(42)、`匿名枚举@mlx5_ifc.h:813`(12)、`mlx5_ifc_steering_format_version`(2)、`mlx5_ifc_ste_v1_modify_hdr_offset`(1)、`mlx5_ifc_cmd_hca_cap_bits`(377)

### 26. `b23_mlx5ifc_2` —— 第三方 mlx5_ifc.h 硬件命令格式（第 2/4 部分）

- `src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h`：`mlx5_ifc_header_modify_cap_properties_bits`(6)、`mlx5_ifc_flow_table_fields_supported_2_bits`(11)、`mlx5_ifc_flow_table_nic_cap_bits`(39)、`mlx5_ifc_flow_table_eswitch_cap_bits`(12)、`mlx5_ifc_odp_per_transport_service_cap_bits`(7)、`mlx5_ifc_odp_cap_bits`(10)、`mlx5_ifc_e_switch_cap_bits`(4)、`匿名枚举@mlx5_ifc.h:1430`(2)、`匿名枚举@mlx5_ifc.h:1435`(1)、`mlx5_ifc_qos_cap_bits`(12)、`mlx5_ifc_cmd_hca_cap_2_bits`(5)、`匿名枚举@mlx5_ifc.h:1468`(1)、`mlx5_ifc_crypto_caps_bits`(14)、`mlx5_ifc_hca_cap_union_bits`(12)、`mlx5_ifc_query_hca_cap_out_bits`(5)、`mlx5_ifc_query_hca_cap_in_bits`(8)、`mlx5_cap_type`(5)、`匿名枚举@mlx5_ifc.h:1540`(9)、`匿名枚举@mlx5_ifc.h:1552`(2)、`mlx5_ifc_mkc_bits`(39)、`mlx5_ifc_create_mkey_out_bits`(6)、`mlx5_ifc_create_mkey_in_bits`(13)、`mlx5_ifc_destroy_mkey_out_bits`(4)、`mlx5_ifc_destroy_mkey_in_bits`(7)、`mlx5_ifc_l2_hdr_bits`(7)、`匿名枚举@mlx5_ifc.h:1677`(7)、`mlx5_ifc_ste_general_bits`(14)、`mlx5_ifc_ste_sx_transmit_bits`(34)、`mlx5_ifc_ste_rx_steering_mult_bits`(28)、`mlx5_ifc_ste_modify_packet_bits`(28)、`mlx5_ifc_ste_single_action_flow_tag_v1_bits`(2)、`mlx5_ifc_ste_single_action_modify_list_v1_bits`(3)、`mlx5_ifc_ste_single_action_remove_header_v1_bits`(9)、`mlx5_ifc_ste_single_action_remove_header_size_v1_bits`(8)、`mlx5_ifc_ste_double_action_copy_v1_bits`(11)、`mlx5_ifc_ste_double_action_set_v1_bits`(7)、`mlx5_ifc_ste_double_action_add_v1_bits`(7)、`mlx5_ifc_ste_double_action_insert_with_inline_v1_bits`(6)、`mlx5_ifc_ste_double_action_insert_with_ptr_v1_bits`(7)、`mlx5_ifc_ste_double_action_modify_action_list_v1_bits`(4)、`匿名枚举@mlx5_ifc.h:1924`(4)、`匿名枚举@mlx5_ifc.h:1931`(2)、`mlx5_ifc_ste_aso_first_hit_action_v1_bits`(3)、`mlx5_ifc_ste_aso_flow_meter_action_v1_bits`(4)、`mlx5_ifc_ste_aso_ct_action_v1_bits`(2)、`mlx5_ifc_ste_double_action_aso_v1_bits`(11)、`mlx5_ifc_ste_match_bwc_v1_bits`(22)、`mlx5_ifc_ste_mask_and_match_v1_bits`(18)、`mlx5_ifc_ste_eth_l2_src_bits`(27)、`mlx5_ifc_ste_eth_l2_src_v1_bits`(27)、`mlx5_ifc_ste_eth_l2_dst_bits`(27)、`mlx5_ifc_ste_eth_l2_dst_v1_bits`(27)、`mlx5_ifc_ste_eth_l2_src_dst_bits`(15)、`mlx5_ifc_ste_eth_l2_src_dst_v1_bits`(14)、`mlx5_ifc_ste_eth_l3_ipv4_5_tuple_bits`(21)、`mlx5_ifc_ste_eth_l3_ipv4_5_tuple_v1_bits`(20)、`mlx5_ifc_ste_eth_l3_ipv6_dst_bits`(4)、`mlx5_ifc_ste_eth_l2_tnl_bits`(16)、`mlx5_ifc_ste_eth_l2_tnl_v1_bits`(15)、`mlx5_ifc_ste_eth_l3_ipv6_src_bits`(4)、`mlx5_ifc_ste_eth_l3_ipv4_misc_bits`(11)、`mlx5_ifc_ste_eth_l3_ipv4_misc_v1_bits`(11)、`mlx5_ifc_ste_eth_l4_bits`(25)、`mlx5_ifc_ste_eth_l4_v1_bits`(25)、`mlx5_ifc_ste_eth_l4_misc_bits`(6)、`mlx5_ifc_ste_eth_l4_misc_v1_bits`(6)、`mlx5_ifc_ste_mpls_bits`(17)、`mlx5_ifc_ste_mpls_v1_bits`(18)、`mlx5_ifc_ste_register_0_bits`(4)、`mlx5_ifc_ste_register_1_bits`(4)、`mlx5_ifc_ste_gre_bits`(14)、`mlx5_ifc_ste_gre_v1_bits`(13)

### 27. `b23_mlx5ifc_3` —— 第三方 mlx5_ifc.h 硬件命令格式（第 3/4 部分）

- `src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h`：`mlx5_ifc_ste_flex_parser_0_bits`(4)、`mlx5_ifc_ste_flex_parser_1_bits`(4)、`mlx5_ifc_ste_tunnel_header_bits`(3)、`mlx5_ifc_ste_tunnel_header_v1_bits`(3)、`mlx5_ifc_ste_flex_parser_tnl_vxlan_gpe_bits`(6)、`mlx5_ifc_ste_flex_parser_tnl_geneve_bits`(8)、`mlx5_ifc_ste_flex_parser_tnl_gtpu_bits`(5)、`mlx5_ifc_ste_general_purpose_bits`(4)、`mlx5_ifc_ste_src_gvmi_qp_bits`(10)、`mlx5_ifc_ste_src_gvmi_qp_v1_bits`(11)、`mlx5_ifc_ste_icmp_v1_bits`(6)、`mlx5_ifc_ste_def0_v1_bits`(43)、`mlx5_ifc_ste_def2_v1_bits`(40)、`mlx5_ifc_ste_def6_v1_bits`(21)、`mlx5_ifc_ste_def16_v1_bits`(19)、`mlx5_ifc_ste_def22_v1_bits`(22)、`mlx5_ifc_ste_def24_v1_bits`(20)、`mlx5_ifc_ste_def25_v1_bits`(17)、`mlx5_ifc_ste_def26_v1_bits`(32)、`mlx5_ifc_ste_def28_v1_bits`(21)、`mlx5_ifc_set_action_in_bits`(7)、`mlx5_ifc_add_action_in_bits`(4)、`mlx5_ifc_copy_action_in_bits`(11)、`匿名枚举@mlx5_ifc.h:3026`(3)、`匿名枚举@mlx5_ifc.h:3032`(35)、`mlx5_ifc_dctc_bits`(3)、`mlx5_ifc_packet_reformat_context_in_bits`(7)、`mlx5_ifc_alloc_packet_reformat_context_in_bits`(6)、`mlx5_ifc_alloc_packet_reformat_context_out_bits`(5)、`mlx5_ifc_dealloc_packet_reformat_context_in_bits`(6)、`mlx5_ifc_dealloc_packet_reformat_context_out_bits`(4)、`reformat_type`(5)、`mlx5_ifc_alloc_flow_counter_in_bits`(5)、`mlx5_ifc_alloc_flow_counter_out_bits`(5)、`mlx5_ifc_dealloc_flow_counter_in_bits`(5)、`匿名枚举@mlx5_ifc.h:3172`(11)、`mlx5_ifc_general_obj_in_cmd_hdr_bits`(8)、`mlx5_ifc_general_obj_out_cmd_hdr_bits`(5)、`mlx5_ifc_flow_meter_bits`(13)、`mlx5_ifc_create_flow_meter_in_bits`(2)、`mlx5_ifc_query_flow_meter_out_bits`(2)、`mlx5_ifc_flow_sampler_bits`(12)、`mlx5_ifc_create_flow_sampler_in_bits`(2)、`mlx5_ifc_query_flow_sampler_out_bits`(2)、`mlx5_ifc_definer_bits`(8)、`mlx5_ifc_create_definer_in_bits`(2)、`mlx5_ifc_esw_vport_context_bits`(16)、`mlx5_ifc_query_esw_vport_context_out_bits`(5)、`mlx5_ifc_query_esw_vport_context_in_bits`(8)、`mlx5_ifc_nic_vport_context_bits`(3)、`mlx5_ifc_query_nic_vport_context_out_bits`(5)、`mlx5_ifc_query_nic_vport_context_in_bits`(5)、`匿名枚举@mlx5_ifc.h:3368`(1)、`匿名枚举@mlx5_ifc.h:3372`(1)、`mlx5_ifc_ud_av_bits`(9)、`mlx5_ifc_ads_bits`(32)、`匿名枚举@mlx5_ifc.h:3434`(3)、`mlx5_ifc_qpc_bits`(104)、`mlx5_ifc_qpc_ext_bits`(7)、`mlx5_ifc_create_tir_out_bits`(6)、`mlx5_ifc_destroy_tir_in_bits`(6)、`mlx5_ifc_create_qp_out_bits`(6)、`mlx5_ifc_create_qp_in_bits`(13)、`mlx5_ifc_destroy_qp_in_bits`(6)、`mlx5_qpc_opt_mask_32`(3)、`mlx5_qpc_opt_mask`(3)、`mlx5_ifc_init2init_qp_out_bits`(4)、`mlx5_ifc_init2init_qp_in_bits`(14)、`mlx5_ifc_init2rtr_qp_out_bits`(4)、`mlx5_ifc_init2rtr_qp_in_bits`(11)、`mlx5_ifc_rtr2rts_qp_out_bits`(4)、`mlx5_ifc_rtr2rts_qp_in_bits`(11)、`mlx5_ifc_rst2init_qp_out_bits`(4)、`mlx5_ifc_rst2init_qp_in_bits`(11)、`mlx5_ifc_rts2rts_qp_out_bits`(4)、`mlx5_ifc_rts2rts_qp_in_bits`(14)、`mlx5_ifc_qp_2rst_in_bits`(7)、`mlx5_ifc_qp_2rst_out_bits`(4)、`mlx5_ifc_qp_2err_in_bits`(7)、`mlx5_ifc_qp_2err_out_bits`(4)、`mlx5_ifc_qpc_extension_and_pas_list_in_bits`(2)、`mlx5_ifc_query_qp_out_bits`(9)、`mlx5_ifc_query_qp_in_bits`(7)、`mlx5_ifc_query_dct_out_bits`(5)、`mlx5_ifc_query_dct_in_bits`(7)、`mlx5_ifc_tisc_bits`(15)、`mlx5_ifc_query_tis_out_bits`(5)、`mlx5_ifc_query_tis_in_bits`(7)

### 28. `b23_mlx5ifc_4` —— 第三方 mlx5_ifc.h 硬件命令格式（第 4/4 部分）

- `src/transport/gdaki/doca-gpunetio/include/host/mlx5_ifc.h`：`mlx5_ifc_lagc_bits`(6)、`mlx5_ifc_query_lag_out_bits`(4)、`mlx5_ifc_query_lag_in_bits`(5)、`mlx5_ifc_av_qp_mapping_bits`(4)、`mlx5_ifc_create_av_qp_mapping_in_bits`(2)、`mlx5_ifc_query_av_qp_mapping_out_bits`(2)、`mlx5_ifc_modify_tis_out_bits`(4)、`mlx5_ifc_modify_tis_bitmask_bits`(5)、`mlx5_ifc_modify_tis_in_bits`(10)、`roce_version`(2)、`mlx5_ifc_roce_addr_layout_bits`(11)、`mlx5_ifc_query_roce_address_out_bits`(7)、`mlx5_ifc_query_roce_address_in_bits`(8)、`mlx5_ifc_dr_action_hw_set_bits`(7)、`mlx5_ifc_dr_action_hw_copy_bits`(11)、`mlx5_ifc_host_params_context_bits`(12)、`mlx5_ifc_query_esw_functions_in_bits`(5)、`mlx5_ifc_query_esw_functions_out_bits`(7)、`mlx5_ifc_create_flow_group_in_bits`(12)、`mlx5_ifc_create_flow_group_out_bits`(6)、`mlx5_ifc_destroy_flow_group_in_bits`(13)、`mlx5_ifc_dest_format_bits`(5)、`mlx5_ifc_extended_dest_format_bits`(3)、`mlx5_ifc_flow_counter_list_bits`(2)、`mlx5_ifc_dest_format_flow_counter_list_auto_bits`(3)、`mlx5_ifc_flow_context_bits`(13)、`mlx5_ifc_set_fte_in_bits`(16)、`mlx5_ifc_set_fte_out_bits`(4)、`dr_devx_flow_dest_type`(4)、`匿名枚举@mlx5_ifc.h:4349`(2)、`匿名枚举@mlx5_ifc.h:4354`(1)、`匿名枚举@mlx5_ifc.h:4358`(3)、`mlx5_sched_hierarchy_type`(1)、`mlx5_sched_elem_type`(5)、`mlx5_sched_tsar_type`(3)、`mlx5_ifc_sched_elem_attr_tsar_bits`(3)、`mlx5_ifc_sched_elem_attr_bits`(1)、`mlx5_ifc_sched_context_bits`(8)、`mlx5_ifc_sched_elem_bits`(6)、`mlx5_ifc_create_sched_elem_in_bits`(2)、`mlx5_ifc_create_modify_elem_in_bits`(2)、`匿名枚举@mlx5_ifc.h:4432`(1)、`mlx5_ifc_sqc_bits`(7)、`匿名枚举@mlx5_ifc.h:4449`(1)、`mlx5_ifc_modify_sq_out_bits`(4)、`mlx5_ifc_modify_sq_in_bits`(11)、`mlx5_ifc_reserved_qpn_bits`(1)、`mlx5_ifc_create_reserved_qpn_in_bits`(2)、`mlx5_ifc_create_psv_out_bits`(12)、`mlx5_ifc_create_psv_in_bits`(8)、`mlx5_ifc_destroy_psv_in_bits`(6)、`mlx5_ifc_mbox_out_bits`(4)、`mlx5_ifc_mbox_in_bits`(5)、`mlx5_ifc_enable_hca_in_bits`(7)、`mlx5_ifc_enable_hca_out_bits`(4)、`mlx5_ifc_query_issi_out_bits`(8)、`mlx5_ifc_query_issi_in_bits`(5)、`mlx5_ifc_set_issi_out_bits`(4)、`mlx5_ifc_set_issi_in_bits`(7)、`mlx5_ifc_query_pages_out_bits`(7)、`mlx5_ifc_query_pages_in_bits`(7)、`mlx5_ifc_manage_pages_out_bits`(6)、`mlx5_ifc_manage_pages_in_bits`(9)、`匿名枚举@mlx5_ifc.h:4681`(1)、`mlx5_ifc_teardown_hca_out_bits`(5)、`匿名枚举@mlx5_ifc.h:4696`(2)、`mlx5_ifc_teardown_hca_in_bits`(7)、`mlx5_ifc_init_hca_out_bits`(4)、`mlx5_ifc_init_hca_in_bits`(5)、`mlx5_ifc_access_register_out_bits`(5)、`mlx5_ifc_access_register_in_bits`(8)、`mlx5_ifc_modify_nic_vport_context_out_bits`(4)、`mlx5_ifc_modify_nic_vport_field_select_bits`(15)、`mlx5_ifc_modify_nic_vport_context_in_bits`(10)、`mlx5_ifc_set_hca_cap_out_bits`(4)、`mlx5_ifc_set_hca_cap_in_bits`(9)、`mlx5_ifc_alloc_uar_out_bits`(6)、`mlx5_ifc_alloc_uar_in_bits`(5)、`mlx5_ifc_dealloc_uar_out_bits`(4)、`mlx5_ifc_dealloc_uar_in_bits`(7)、`mlx5_ifc_eqc_bits`(26)、`mlx5_ifc_create_eq_out_bits`(6)、`mlx5_ifc_create_eq_in_bits`(10)、`mlx5_ifc_destroy_eq_out_bits`(4)、`mlx5_ifc_destroy_eq_in_bits`(7)、`mlx5_ifc_alloc_pd_out_bits`(6)、`mlx5_ifc_alloc_pd_in_bits`(5)、`mlx5_ifc_dealloc_pd_out_bits`(4)、`mlx5_ifc_dealloc_pd_in_bits`(7)、`mlx5_ifc_mtt_bits`(5)、`mlx5_ifc_umem_bits`(6)、`mlx5_ifc_create_umem_in_bits`(6)、`mlx5_ifc_create_umem_out_bits`(6)、`mlx5_ifc_destroy_umem_in_bits`(7)、`mlx5_ifc_destroy_umem_out_bits`(4)、`mlx5_ifc_delete_fte_in_bits`(14)、`mlx5_ifc_create_cq_out_bits`(4)、`mlx5_ifc_destroy_cq_in_bits`(6)、`mlx5_ifc_alloc_transport_domain_out_bits`(4)、`mlx5_ifc_dealloc_transport_domain_in_bits`(6)、`mlx5_ifc_wq_bits`(54)、`mlx5_ifc_rmpc_bits`(7)、`mlx5_ifc_create_rmp_in_bits`(6)、`mlx5_ifc_create_rmp_out_bits`(6)、`mlx5_ifc_create_sq_out_bits`(4)、`mlx5_ifc_destroy_sq_in_bits`(6)、`mlx5_ifc_create_rq_out_bits`(4)、`mlx5_ifc_destroy_rq_in_bits`(6)、`mlx5_ifc_create_rqt_out_bits`(4)、`mlx5_ifc_destroy_rqt_in_bits`(6)、`mlx5_ifc_create_tis_out_bits`(4)、`mlx5_ifc_destroy_tis_in_bits`(6)、`mlx5_ifc_alloc_q_counter_out_bits`(4)、`mlx5_ifc_dealloc_q_counter_in_bits`(6)、`mlx5_ifc_alloc_modify_header_context_out_bits`(3)、`mlx5_ifc_dealloc_modify_header_context_in_bits`(5)、`mlx5_ifc_create_scheduling_element_out_bits`(3)、`mlx5_ifc_create_scheduling_element_in_bits`(6)、`mlx5_ifc_destroy_scheduling_element_in_bits`(7)、`mlx5_ifc_add_vxlan_udp_dport_in_bits`(3)、`mlx5_ifc_delete_vxlan_udp_dport_in_bits`(5)、`mlx5_ifc_set_l2_table_entry_in_bits`(4)、`mlx5_ifc_delete_l2_table_entry_in_bits`(6)、`mlx5_ifc_create_srq_out_bits`(4)、`mlx5_ifc_destroy_srq_in_bits`(6)、`mlx5_ifc_create_xrc_srq_out_bits`(4)、`mlx5_ifc_destroy_xrc_srq_in_bits`(6)、`mlx5_ifc_create_dct_out_bits`(4)、`mlx5_ifc_destroy_dct_in_bits`(6)、`mlx5_ifc_create_xrq_out_bits`(4)、`mlx5_ifc_destroy_xrq_in_bits`(6)、`mlx5_ifc_attach_to_mcg_in_bits`(5)、`mlx5_ifc_detach_from_mcg_in_bits`(7)、`mlx5_ifc_alloc_xrcd_out_bits`(4)、`mlx5_ifc_dealloc_xrcd_in_bits`(6)、`匿名枚举@mlx5_ifc.h:5581`(2)、`mlx5_ifc_crypto_login_obj_bits`(10)、`mlx5_ifc_create_crypto_login_obj_in_bits`(2)、`mlx5_ifc_query_crypto_login_obj_out_bits`(2)、`匿名枚举@mlx5_ifc.h:5615`(2)、`匿名枚举@mlx5_ifc.h:5620`(2)、`匿名枚举@mlx5_ifc.h:5625`(1)、`mlx5_ifc_encryption_key_obj_bits`(14)、`mlx5_ifc_create_encryption_key_obj_in_bits`(2)、`mlx5_ifc_query_encryption_key_obj_out_bits`(2)、`匿名枚举@mlx5_ifc.h:5663`(4)、`匿名枚举@mlx5_ifc.h:5670`(1)、`mlx5_ifc_nop_in_bits`(5)、`mlx5_ifc_nop_out_bits`(4)
