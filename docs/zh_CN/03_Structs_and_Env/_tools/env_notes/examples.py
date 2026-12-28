# -*- coding: utf-8 -*-
MODULE = '示例程序的变量（examples/）'
INTRO = '源码树的 <code>examples/</code> 目录里是 NCCL 官方示例程序，不是库代码。这里的变量由示例程序自己读取。'
E = {}
E['NTHREADS'] = dict(t='整数', d='未设置', s='【示例程序的变量】示例里要启动多少个线程 / rank。',
  x='<p>读取位置：<code>examples/01_communicators/02_one_device_per_pthread/main.cc:138</code>（“每个 pthread 管一块 GPU”的示例，用它覆盖 GPU 数 <code>num_gpus</code>）和 <code>examples/common/src/utils.cc:174</code>（覆盖 <code>ctx-&gt;total_ranks</code>）。NCCL 库本身不读它。</p>')
