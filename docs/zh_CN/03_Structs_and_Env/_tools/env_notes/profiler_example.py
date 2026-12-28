# -*- coding: utf-8 -*-
MODULE = '示例 Profiler 插件的变量（ext-profiler/example，非 NCCL 核心）'
INTRO = ('下面这些变量<b>不是 NCCL 核心读取的</b>，而是源码树里<b>示例 profiler 插件</b>（<code>ext-profiler/example/plugin.cc</code>，用 <code>getenv</code> 读取）自己定义的。只有你加载了这个示例插件（<code>NCCL_PROFILER_PLUGIN</code>）才有意义。'
         '各类事件各有一个<b>对象池</b>（预先分配固定数量的事件对象），池满了新事件就会被丢弃，所以事件很多时要调大对应的池。')
E = {}
E['NCCL_PROFILE_EVENT_MASK'] = dict(t='整数（位掩码）', d='0（见说明）', s='选择要追踪哪些 NCCL 事件类型。',
  x='<p>每个事件类型占一位（nccl_profiler.h）：<code>1</code> Group、<code>2</code> Coll（集合通信）、<code>4</code> P2p、<code>8</code> ProxyOp、<code>16</code> ProxyStep、<code>32</code> ProxyCtrl、<code>64</code> KernelCh、<code>128</code> NetPlugin、<code>256</code> GroupApi、<code>512</code> CollApi、<code>1024</code> P2pApi、<code>2048</code> KernelLaunch。<b>4095 = 全部事件</b>。</p>'
    '<p>插件把读到的值存为 <code>eActivationMask</code>。示例 README 提示：不设置时默认追踪所有集合通信和 send/recv；并且<b>事件有层级</b>——请求了某一层，它上面的层也会被自动捕获（所以设成 8 就等价于 256 | 2 | 8）。</p>',
  e='<code>export NCCL_PROFILE_EVENT_MASK=4095</code>')
E['NCCL_PROFILE_DUMP_FILE'] = dict(t='字符串（文件名前缀）', s='把追踪结果写到 JSON 文件。',
  x='<p>插件 finalize 时（plugin.cc:180）：设置了就为每个通信器、每个 rank 写一个文件，名字 <code>&lt;前缀&gt;_&lt;commHash&gt;_&lt;rank&gt;.json</code>，内容是一个 JSON 数组。</p>')
for n, d, s in [
  ('GROUP_API', 256, 'group API 事件'), ('COLL_API', 256, '集合通信 API 事件'), ('P2P_API', 256, '点对点 API 事件'),
  ('KERNEL_LAUNCH', 256, 'kernel 发射事件'), ('GROUP', 256, 'group 事件'), ('COLL', 256, '集合通信事件'), ('P2P', 256, '点对点事件'),
  ('PROXY_CTRL', 16, 'Proxy 控制事件'), ('PROXY_DETACH', 256, 'detach 的 Proxy 事件')]:
    E['NCCL_PROFILE_%s_POOL_SIZE' % n] = dict(t='整数', d='%d（示例插件的 default*PoolSize 常量）' % d, s='示例 profiler 里“%s”对象池的大小。' % s,
      x='<p>插件初始化时 <code>%s = getenv ? atoi(getenv) : 默认值</code>。池大小决定同时能追踪多少个这类事件对象。默认 %d。</p>' % (n.lower() + 'PoolSize', d))
