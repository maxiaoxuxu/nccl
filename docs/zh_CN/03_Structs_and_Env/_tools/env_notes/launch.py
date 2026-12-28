# -*- coding: utf-8 -*-
# 由原 data/env-core.js / env-debug.js 转换而来（手写的环境变量说明）
MODULE = '调度与 kernel 发射'
INTRO = ''
E = {}

E['NCCL_LAUNCH_ORDER_IMPLICIT'] = {'d': '0（关）',
 'e': '<code>export NCCL_LAUNCH_ORDER_IMPLICIT=1</code>',
 'file': 'src/enqueue.cc:1396 · NCCL_PARAM(LaunchOrderImplicit, "LAUNCH_ORDER_IMPLICIT", 0)',
 'rel': ['ncclImplicitOrder'],
 's': '是否让同一块 GPU 上<b>不同通信器</b>的 NCCL kernel 按确定的顺序发射。',
 't': '整数（NCCL_PARAM，0 / 非 0）',
 'x': '<p>读取位置：<code>getImplicitOrder()</code>。规则（源码）：</p><ul><li><b>为 0</b>（默认）→ 模式 <code>ncclImplicitOrderNone</code>，不做隐式排序；</li><li><b>非 0</b>：如果正在捕获 CUDA '
      'Graph 且驱动版本 &lt; 12090，或 min(CUDART_VERSION, 驱动版本) &lt; 12030 → <code>ncclImplicitOrderSerial</code>；否则 → '
      '<code>ncclImplicitOrderLaunch</code>。</li></ul><p>启用后，发射流会先等待“每设备（context）的 launchOrder 流”；<b>Launch</b> 模式还会给 kernel 加 '
      '<code>CU_LAUNCH_ATTRIBUTE_LAUNCH_COMPLETION_EVENT</code> 属性（见结构体页 ncclImplicitOrder）。</p>'}
