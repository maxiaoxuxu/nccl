# -*- coding: utf-8 -*-
MODULE = 'CUDA 相关（cuMem / 阻塞发射）'
INTRO = '这一组控制 NCCL 如何使用 CUDA 的新式显存管理 API（<b>cuMem*</b>，NVLS、MNNVL、对称内存等新特性的基础），以及怎么响应 CUDA 自己的调试变量。'
E = {}
E['NCCL_CUMEM_ENABLE'] = dict(t='整数', d='-2（自动检测）', s='是否使用 cuMem* 系列虚拟内存管理 API 分配显存。',
  x='<p><code>ncclCuMemEnable()</code>（cudawrap.cc:45）：值 ≥ 0 就<b>直接采用</b>（0 关 / 非 0 开）；值为 <b>-2（默认）</b>时 = <code>ncclCuMemSupported</code>（自动检测系统是否支持）。注意：开启 cuMem 是 NVLS、MNNVL、对称内存窗口等功能的前提（见 ncclComm 的 <code>cuMemSupport</code>）。</p>',
  rel=['ncclComm'])
E['NCCL_CUMEM_HOST_ENABLE'] = dict(t='整数', d='-1（自动）', s='是否用 cuMem 分配<b>主机</b>内存（pinned host memory）。',
  x='<p><code>ncclCuMemHostEnable()</code>（cudawrap.cc:50 起）：CUDART &lt; 12.2 或驱动 &lt; 12.2 一律关闭；否则本变量 ≠ -1 时采用它，<b>-1（默认）时：驱动 ≥ 12.6 → 开，否则关</b>。开启后还会实际<b>试分配一次主机内存来验证</b>——源码注释特别提到：Docker 默认会禁用 <code>get_mempolicy</code> 导致这类分配失败（给 Docker 加 <code>--cap-add SYS_NICE</code> 可修复），验证失败就回退关闭。</p>')
E['CUDA_LAUNCH_BLOCKING'] = dict(t='字符串（非空且不是 "0" 即为开）', d='未设置', s='<b>CUDA 自己的</b>调试变量（让 kernel 发射变成同步阻塞），NCCL 也会读取并调整行为。',
  x='<p><code>ncclCudaLibraryInit</code>（cudawrap.cc:263）读取：<code>ncclCudaLaunchBlocking = 值非空 &amp;&amp; 不是 "0"</code>。它的<b>唯一使用处</b>在 enqueue.cc:1520：<code>if (persistent || ncclCudaLaunchBlocking || status == cudaErrorNotReady)</code> 时，NCCL 要<b>用 CUDA host task 来把 proxy 工单推给 Proxy 线程</b>。源码注释：只在必要时才这样做，因为 host task 在 CUDA 里性能代价很高。所以打开阻塞发射调试后，NCCL 会走这条较慢的路径。</p>',
  e='<code>export CUDA_LAUNCH_BLOCKING=1</code>（CUDA 的变量，不是 NCCL_ 开头）')
