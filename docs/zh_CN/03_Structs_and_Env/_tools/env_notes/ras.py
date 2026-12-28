# -*- coding: utf-8 -*-
MODULE = 'RAS（可靠性 / 可用性 / 可维护性诊断，src/ras）'
INTRO = 'RAS 子系统在 NCCL 进程之间维护一张健康状态网络，并提供一个<b>客户端接口</b>（命令行工具 ncclras）让你从外部查询“哪些 rank 没响应、哪些慢了”。是否启动见 NCCL_RAS_ENABLE。'
E = {}
E['NCCL_RAS_ADDR'] = dict(t='字符串：地址:端口', d='localhost:28028', s='RAS 服务<b>监听</b>客户端连接的地址。',
  x='<p><code>rasClientInitSocket</code>（ras/client_support.cc:165）：创建一个<b>监听 socket</b> 让客户端（ncclras 工具）来连接；默认 <code>localhost:</code> 加 <code>NCCL_RAS_CLIENT_PORT = 28028</code>，设置了本变量就用它。绑定时开启 <code>SO_REUSEADDR</code> 和 <code>SO_REUSEPORT</code>，队列长度 16384。要从别的机器连入，需要把它设成非 localhost 的地址。</p>')
E['NCCL_RAS_TIMEOUT_FACTOR'] = dict(t='整数', s='RAS 各种超时/重试时间的统一倍数。',
  x='<p>ras_internal.h 里这些时间都乘了它：保活消息间隔 <code>RAS_KEEPALIVE_INTERVAL = 1 秒 × 倍数</code>；保活超时告警 <code>RAS_KEEPALIVE_TIMEOUT_WARN = 5 秒 × 倍数</code>；连接失败重试 <code>RAS_CONNECT_RETRY = 1 秒 × 倍数</code>；对端判死 <code>RAS_PEER_DEAD_TIMEOUT = 60 秒 × 倍数</code>。网络很慢或很忙、RAS 误报“对端没响应”时可调大。</p>')
