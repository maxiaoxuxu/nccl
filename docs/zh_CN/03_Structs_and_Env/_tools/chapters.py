# -*- coding: utf-8 -*-
"""篇 / 章 的划分（决定结构体页的层次和阅读顺序）。
每章用正则匹配源码文件路径；先匹配到的章节优先。OVERRIDES 可以把个别类型挪到别的章节。"""

PARTS = [
    ('P1', '第一篇 · 入门：用户能直接看到的东西'),
    ('P2', '第二篇 · CPU（Host）侧的核心：通信器、拓扑、任务调度'),
    ('P3', '第三篇 · GPU（Device）侧：kernel 里用到的数据结构'),
    ('P4', '第四篇 · 数据怎么在 GPU 之间流动：传输层、代理线程、网络'),
    ('P5', '第五篇 · 新特性：Device API、对称内存、GIN、RAS'),
    ('P6', '第六篇 · 插件接口与外部示例'),
    ('P7', '第七篇 · 通用工具与第三方代码'),
]

CHAPTERS = [
    dict(id='C01', part='P1', title='公开 API 类型与通用枚举', files=[r'^src/nccl\.h\.in$', r'^src/include/nccl_common\.h$']),
    dict(id='C02', part='P2', title='通信器 ncclComm 与初始化', files=[r'^src/include/comm\.h$', r'^src/init\.cc$', r'^src/include/group\.h$', r'^src/group\.cc$', r'^src/enhcompat\.cc$']),
    dict(id='C03', part='P2', title='拓扑探测与路径 / 图搜索（src/graph）', files=[r'^src/graph/', r'^src/include/graph\.h$']),
    dict(id='C04', part='P2', title='任务入队、内核计划（Plan）与调度', files=[r'^src/include/info\.h$', r'^src/enqueue\.cc$', r'^src/include/ce_coll\.h$', r'^src/include/strongstream\.h$', r'^src/misc/strongstream\.cc$']),
    dict(id='C05', part='P3', title='Host 与 GPU 共享的数据结构（device.h）', files=[r'^src/include/device\.h$']),
    dict(id='C06', part='P3', title='集合通信算法的步骤描述（collectives.h）', files=[r'^src/include/collectives\.h$']),
    dict(id='C07', part='P3', title='GPU kernel 与通信原语（src/device）', files=[r'^src/device/(?!reduce_kernel\.h|op128\.h|symmetric/)']),
    dict(id='C08', part='P3', title='归约算子与 128 位数据搬运（reduce_kernel.h / op128.h）', files=[r'^src/device/reduce_kernel\.h$', r'^src/device/op128\.h$']),
    dict(id='C09', part='P4', title='传输层框架与机内传输（P2P / SHM / NVLS）', files=[r'^src/include/transport\.h$', r'^src/include/p2p\.h$', r'^src/transport\.cc$', r'^src/transport/p2p\.cc$', r'^src/transport/shm\.cc$', r'^src/include/shm\.h$', r'^src/transport/nvls\.cc$', r'^src/transport/generic\.cc$']),
    dict(id='C10', part='P4', title='Proxy 代理线程', files=[r'^src/include/proxy\.h$', r'^src/proxy\.cc$']),
    dict(id='C11', part='P4', title='网络传输 NET 与 CollNet（net.cc / coll_net.cc）', files=[r'^src/transport/net\.cc$', r'^src/transport/coll_net\.cc$']),
    dict(id='C12', part='P4', title='InfiniBand / RoCE 网络实现（net_ib）', files=[r'^src/transport/net_ib', r'^src/include/ibvsymbols\.h$', r'^src/include/ibvwrap\.h$', r'^src/include/mlx5/']),
    dict(id='C13', part='P4', title='Socket 网络、Bootstrap 与进程间通信', files=[r'^src/transport/net_socket\.cc$', r'^src/include/socket\.h$', r'^src/bootstrap\.cc$', r'^src/include/bootstrap\.h$', r'^src/include/ipcsocket\.h$', r'^src/misc/ipcsocket\.cc$', r'^src/include/shmutils\.h$', r'^src/misc/shmutils\.cc$']),
    dict(id='C14', part='P4', title='缓冲区注册与内存分配', files=[r'^src/include/register\.h$', r'^src/include/allocator\.h$', r'^src/allocator\.cc$']),
    dict(id='C15', part='P5', title='Device API（nccl_device）与对称内存内核', files=[r'^src/include/nccl_device/(?!gin)', r'^src/device/symmetric/', r'^src/include/sym_kernels\.h$', r'^src/include/dev_runtime\.h$', r'^src/dev_runtime\.cc$']),
    dict(id='C16', part='P5', title='GIN：GPU 发起的网络通信', files=[r'^src/include/nccl_device/gin', r'^src/gin/', r'^src/include/gin/', r'^src/transport/gdaki/gin_host_gdaki\.cc$']),
    dict(id='C17', part='P5', title='RAS：可靠性与故障诊断子系统', files=[r'^src/ras/', r'^src/include/ras\.h$']),
    dict(id='C18', part='P6', title='插件接口：Net / CollNet / Tuner / Profiler / Env', files=[r'^src/include/plugin/', r'^src/plugin/', r'^src/include/profiler\.h$']),
    dict(id='C19', part='P6', title='外部插件示例与示例程序（ext-* / examples）', files=[r'^ext-', r'^examples/']),
    dict(id='C20', part='P7', title='通用工具：内存池、队列、位运算、NVML / GDRCopy 封装', files=[r'^src/include/utils\.h$', r'^src/include/bitops\.h$', r'^src/include/nvtx\.h$', r'^src/include/nvmlwrap\.h$', r'^src/misc/nvmlwrap\.cc$', r'^src/include/gdrwrap\.h$']),
    dict(id='C21', part='P7', title='第三方：IB Verbs 基础结构镜像（ibvcore.h）', files=[r'^src/include/ibvcore\.h$']),
    dict(id='C22', part='P7', title='第三方：NVTX3 性能标注库', files=[r'nvtx3/']),
    dict(id='C23', part='P7', title='第三方：DOCA GPUNetIO（GIN 的 GDAKI 后端）', files=[r'doca-gpunetio/(?!include/host/mlx5_ifc\.h)']),
    dict(id='C24', part='P7', title='第三方：mlx5 硬件命令格式（mlx5_ifc.h）', files=[r'doca-gpunetio/include/host/mlx5_ifc\.h$']),
]

# 把个别类型挪到更合适的章节（键：类型显示名，或 “文件:显示名”）
OVERRIDES = {
    # comm.h 里属于“任务 / 计划 / 调度”的类型 -> C04
    'ncclWorkBatchList': 'C04', 'ncclWorkList': 'C04', 'ncclCollnetHandleList': 'C04', 'ncclTaskColl': 'C04', 'ncclTaskP2p': 'C04',
    'ncclKernelPlan': 'C04', 'ncclTaskCollSorter': 'C04', 'ncclCudaStreamList': 'C04', 'ncclKernelPlanner': 'C04',
    'ncclKernelPlanner::Peer': 'C04', 'ncclKernelPlanner::WipPlan': 'C04', 'ncclKernelPlanner::WipPlan::Channel': 'C04',
    'WipPlan::Channel': 'C04', 'ncclGroupTaskType': 'C04', 'P2pSchedulePair': 'C04', 'ncclLaunchMode': 'C04', 'cudaLaunchParams': 'C04',
    # comm.h 里的 ncclSendMem / ncclRecvMem 是连接缓冲的头部 -> 传输层
    'ncclSendMem': 'C09', 'ncclRecvMem': 'C09',
    # comm.h 里的通道
    'ncclChannel': 'C05',
}
