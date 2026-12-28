# -*- coding: utf-8 -*-
MODULE = 'Proxy 代理线程（proxy.cc）'
INTRO = ('<b>Proxy 线程</b>是 CPU 上替 GPU 操作网卡的线程（见结构体页第6层）。这一组变量调节它的<b>行为细节、CPU 绑定和调试手段</b>。'
         '一般不需要改；遇到“多机训练挂住”时，<code>NCCL_PROXY_DUMP_SIGNAL</code> 是很有用的诊断工具。')
E = {}
E['NCCL_PROXY_CPUSET'] = dict(t='字符串（CPU 核列表）', s='指定 Proxy 线程允许运行在哪些 CPU 核上。',
  x='<p><code>proxyCpusetOnceFunc</code>：用 <code>ncclStrListToCpuset</code> 解析（如 <code>0-3,8</code> 这样的核列表）；解析失败打 INFO <code>failed to decode NCCL_PROXY_CPUSET=… Ignoring</code> 并忽略。成功时打 INFO 显示“原亲和性 changed to 新亲和性”。不设置时清空为 0，表示不另外限制。</p>',
  e='<code>export NCCL_PROXY_CPUSET=0-7</code>', rel=['ncclProxyState'])
E['NCCL_PROXY_DUMP_SIGNAL'] = dict(t='整数（信号编号）', d='-1（不安装）', s='收到这个信号时，打印 Proxy 当前状态（调试挂起用）。',
  x='<p>源码注释：Set to SIGUSR1 or SIGUSR2 to help debug proxy state during hangs。Progress 线程启动时，值不是 -1 就 <code>signal(sig, ncclDumpProxyState)</code>。作业卡住时对进程发这个信号（如 <code>kill -USR1 &lt;pid&gt;</code>），就能看到每条活动工单进行到哪一步。</p>',
  e='<code>export NCCL_PROXY_DUMP_SIGNAL=10</code>（SIGUSR1 在 Linux 上是 10），卡住时 <code>kill -10 &lt;pid&gt;</code>', rel=['ncclProxyProgressState'])
E['NCCL_CREATE_THREAD_CONTEXT'] = dict(t='整数（0 / 非 0）', s='给 Proxy 线程单独创建一个 CUDA 上下文。',
  x='<p><code>setProxyThreadContext</code>（需要 CUDART ≥ 11.3）：非 0 时检查驱动是否提供 <code>cuCtxCreate / cuCtxDestroy / cuCtxSetCurrent</code>，缺任何一个就 WARN <code>Unable to create thread context due to old driver, disabling</code> 并关闭；否则用 <code>cuCtxCreate(… CU_CTX_SCHED_SPIN | CU_CTX_MAP_HOST …)</code> 给该设备创建一个上下文，存进 <code>ncclProxyState.cudaCtx</code>，之后 Proxy 线程用 <code>cuCtxSetCurrent</code> 切换到它。默认 0（沿用主上下文）。</p>',
  rel=['ncclProxyState'])
E['NCCL_PROGRESS_APPENDOP_FREQ'] = dict(t='整数', s='Progress 线程每处理多少轮，才去“取新工单”一次。',
  x='<p>源码注释（proxy.cc:955）：<code>proxyOpAppendCounter</code> 每个 progress 轮次加 1，等于本变量时才追加新的 proxy op；这样<b>降低调用 <code>ncclProxyGetPostedOps()</code> 的频率，减少对性能的影响</b>。线程空闲（<code>idle</code>）或没有活动工单时也会立即去取。默认 8。</p>',
  rel=['ncclProxyArgs'])
E['NCCL_PROXY_APPEND_BATCH_SIZE'] = dict(t='整数', s='一次最多取多少批（不同 peer / 不同操作序号）的新工单。',
  x='<p><code>ncclProxyGetPostedOps</code>（proxy.cc:821）遍历主线程投递的工单链：每遇到<b>操作序号变了或换了 peer</b> 就计一批，计到 <code>本变量 + 1</code> 就停止，避免一次取太多而让 Progress 线程忙不过来。默认 16。</p>',
  rel=['ncclProxyOpsPool'])
