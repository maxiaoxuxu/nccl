# -*- coding: utf-8 -*-
MODULE = 'InfiniBand / RoCE 网络（net_ib）'
INTRO = ('NCCL 自带的网络传输里最常用的就是 <b>IB / RoCE</b>（跨机器用网卡通信）。这一组变量大致分四类：'
         '<b>选哪些网卡</b>（IB_HCA、IB_DISABLE）、<b>RoCE 下选哪个地址</b>（IB_GID_INDEX、IB_ADDR_*、IB_ROCE_VERSION_NUM）、'
         '<b>QP 与链路参数</b>（IB_TIMEOUT、IB_RETRY_CNT、IB_SL、IB_TC、QPS_PER_CONNECTION…）、<b>网卡融合与特性开关</b>（IB_MERGE_*、自适应路由、ECE…）。'
         '名词：<b>HCA</b> = 主机通道适配器（就是 IB 网卡）；<b>QP</b> = Queue Pair，IB 通信的“收发队列对”；<b>GID</b> = 网卡端口上的全局地址（RoCE 里对应 IP 地址）；<b>SL / TC</b> = 服务等级 / 流量类别。')
E = {}

E['NCCL_IB_DISABLE'] = dict(t='整数（0 / 非 0）', s='完全禁用 IB / RoCE 网络传输。',
  x='<p>非 0 时，IB 插件初始化函数直接 <code>return ncclInternalError</code>（net_ib.cc:677），也就是 NCCL 不会使用 IB / RoCE 网卡。常用来排查“是不是 IB 导致的问题”。</p>',
  e='<code>export NCCL_IB_DISABLE=1</code>')

E['NCCL_IB_HCA'] = dict(t='字符串（名字列表）', s='指定使用哪些 IB 网卡（以及端口）。',
  x='<p>用 <code>ncclGetEnv</code> 读取（net_ib.cc:701）。<b>格式</b>（来自 <code>parseStringList</code> / <code>matchIfList</code>）：多个名字用逗号分隔，每项可以带端口 <code>名字:端口</code>，如 <code>mlx5_0:1,mlx5_1:1</code>。两个前缀符号：</p>'
    '<ul><li><code>^</code> 开头：<b>排除</b>列表里的网卡（<code>searchNot</code>）；</li><li><code>=</code> 开头：<b>精确匹配</b>名字（<code>searchExact</code>）；不加 <code>=</code> 时是<b>前缀匹配</b>——写 <code>mlx5</code> 就匹配所有 mlx5_* 网卡。</li></ul>'
    '<p>没设置时列表为空，<code>matchIfList</code> 对空列表直接返回“匹配”，即使用全部网卡。设置了会打一条 INFO：<code>NCCL_IB_HCA set to …</code>（只打一次）。</p>',
  e='<code>export NCCL_IB_HCA=mlx5_0,mlx5_1</code>（只用这两块）；<code>export NCCL_IB_HCA=^mlx5_2</code>（排除 mlx5_2）；<code>export NCCL_IB_HCA==mlx5_0:1</code>（精确指定 mlx5_0 的 1 号端口）')

E['NCCL_IB_GID_INDEX'] = dict(t='整数', s='RoCE 下使用哪个 GID（地址）下标。',
  x='<p><b>只对 RoCE 生效</b>：源码里 InfiniBand 链路层（<code>IBV_LINK_LAYER_INFINIBAND</code>）走另一套 FLID 逻辑，根本不看它（见 NCCL_IB_ROUTABLE_FLID_GID_INDEX）。RoCE 下：值 ≥ 0 就<b>直接用这个下标</b>；默认 -1 表示“自动选”——此时按 <code>NCCL_IB_ADDR_FAMILY</code>、<code>NCCL_IB_ADDR_RANGE</code>、<code>NCCL_IB_ROCE_VERSION_NUM</code> 在 GID 表里从 1 号开始逐个挑，挑不到就用 0。</p>',
  e='<code>export NCCL_IB_GID_INDEX=3</code>')

E['NCCL_IB_ADDR_FAMILY'] = dict(t='字符串：AF_INET / AF_INET6', s='RoCE 自动选 GID 时，偏好 IPv4 还是 IPv6 地址。',
  x='<p>只认两个值 <code>AF_INET</code>（IPv4）和 <code>AF_INET6</code>（IPv6）；未设置、为空或别的值都按 <code>AF_INET</code>。仅在 <code>NCCL_IB_GID_INDEX</code> 为 -1（自动选）的 RoCE 场景起作用。</p>',
  e='<code>export NCCL_IB_ADDR_FAMILY=AF_INET6</code>')

E['NCCL_IB_ADDR_RANGE'] = dict(t='字符串：地址/前缀长度', s='RoCE 自动选 GID 时，只接受落在这个地址范围内的 GID。',
  x='<p>格式必须是 <code>地址/前缀长度</code>，如 <code>192.168.0.0/16</code>。以下情况会被<b>忽略</b>（打一条 INFO 说明）：没有 <code>/</code>；地址不合法（<code>inet_pton</code> 失败）；前缀长度超过上限（IPv4 超过 32，IPv6 超过 128）。生效时作为 <code>prefix / prefixlen</code> 传给 <code>ncclUpdateGidIndex</code>，用来筛 GID。</p>',
  e='<code>export NCCL_IB_ADDR_RANGE=10.0.0.0/8</code>')

E['NCCL_IB_ROCE_VERSION_NUM'] = dict(t='整数', s='RoCE 自动选 GID 时，偏好的 RoCE 版本号（默认 2，即 RoCE v2）。',
  x='<p>读成 <code>userRoceVersion</code>，和地址族、地址范围一起传给 <code>ncclUpdateGidIndex</code> 来判断某个 GID 是否合格。（该函数里怎么比较版本，待读后补充。）</p>')

E['NCCL_IB_ROUTABLE_FLID_GID_INDEX'] = dict(t='整数', s='InfiniBand（非 RoCE）下，找“带 FLID 的可路由 GID”时优先看哪个下标。',
  x='<p>源码注释：for IB, choose GID Index that will have routable FLID if present。逻辑：下标小于 GID 表长度时，查询该下标的 GID，<b>如果其 FLID 不为 0（<code>ncclIbExtractFlid(&amp;gid) != 0</code>）就用它</b>；否则用 0 号 GID。（FLID 是 IB 子网间路由用的标识。）</p>')

E['NCCL_IB_PKEY'] = dict(t='整数', s='IB 分区键（P_Key）的下标。',
  x='<p>直接写入 QP 属性：<code>qpAttr.pkey_index = ncclParamIbPkey()</code>（net_ib.cc:1265）；GIN 的 gdaki 后端也用它（<code>doca_verbs_qp_attr_set_pkey_index</code>）。</p>')

E['NCCL_IB_SL'] = dict(t='整数', s='IB 服务等级（Service Level）。',
  x='<p>优先级（net_ib.cc:1514）：<b>环境变量 ≠ -1 时用它</b>；否则如果通信器配置里指定了 <code>trafficClass</code>（不是 UNDEF），用 <code>config->trafficClass</code>；否则用 <code>NCCL_IB_SL_DEFAULT</code>（= 0）。</p>',
  rel=['ncclConfig_v22800'])

E['NCCL_IB_TC'] = dict(t='整数', s='IB 流量类别（Traffic Class）。',
  x='<p>优先级与 NCCL_IB_SL 完全一样（net_ib.cc:1515）：环境变量 ≠ -1 → 用它；否则用 <code>config->trafficClass</code>（若已指定）；否则 <code>NCCL_IB_TC_DEFAULT</code>（= 0）。网络交换机常按 TC / SL 做 QoS 区分，所以多业务共网时会用到。</p>',
  rel=['ncclConfig_v22800'])

E['NCCL_IB_FIFO_TC'] = dict(t='整数', s='“FIFO 连接”专用的流量类别。',
  x='<p>在 <code>ncclIbRtrQp</code> 里：<code>grh.traffic_class = fifoTc &amp;&amp; ncclParamIbFifoTc() != -1 ? ncclParamIbFifoTc() : tc</code>。也就是只有这条 QP 被标记为 FIFO 用途（<code>fifoTc</code> 参数为真）且本变量不是 -1 时才用它，否则沿用普通的 tc。（FIFO QP 的具体职责，待读 net_ib 的 FIFO 逻辑后补充。）</p>')

E['NCCL_IB_TIMEOUT'] = dict(t='整数', s='QP 的 ACK 超时参数。',
  x='<p>直接写入 <code>qpAttr.timeout</code>（net_ib.cc:1324）。按 IB 规范，这个值是一个<b>指数</b>：超时时间 = 4.096µs × 2<sup>值</sup>，默认 20 约 4.3 秒（这一换算来自 IB 规范，不是 NCCL 源码）。</p>')

E['NCCL_IB_RETRY_CNT'] = dict(t='整数', s='QP 的传输重试次数。',
  x='<p>直接写入 <code>qpAttr.retry_cnt</code>（net_ib.cc:1325）；GIN 的 gdaki 后端也用同一个值。</p>')

E['NCCL_IB_USE_INLINE'] = dict(t='整数（0 / 非 0）', s='小的 FIFO 消息是否“内联”发送。',
  x='<p>非 0 时：创建 QP 时 <code>cap.max_inline_data = sizeof(struct ncclIbSendFifo)</code>（允许内联数据），并且 <code>rComm->remFifo.flags = IBV_SEND_INLINE</code>——即把那条很小的 FIFO 消息直接塞进工作请求里发出，而不是让网卡再去内存里读一次。</p>')

E['NCCL_IB_QPS_PER_CONNECTION'] = dict(t='整数', s='每个连接（每块网卡）使用几个 QP。',
  x='<p>本端 QP 数 <code>localNqps = QpsPerConn × 设备数</code>（源码注释：每个设备至少要有 1 个 QP），对端同理；完成队列 CQ 的大小也按 <code>2 × MAX_REQUESTS × QpsPerConn</code> 配置（注释：一次接收请求会产生 2 个完成事件——一个给 post FIFO，一个给 Recv）。多开 QP 可以让一条连接把数据分散到多个 QP 上并行发送。</p>')

E['NCCL_IB_SPLIT_DATA_ON_QPS'] = dict(t='整数（0 / 非 0）', s='一次发送的数据，是拆给“所有 QP”还是只拆给“数据 QP”。',
  x='<p>代码：<code>nqps = SplitDataOnQps ? comm-&gt;base.nqps : comm-&gt;base.nDataQps</code>——为真时按<b>全部 QP</b> 拆分，否则只按<b>数据 QP</b>（<code>nDataQps</code>）拆分。拆分时每段都按 128 字节对齐（源码注释：Multi-QP: make sure IB writes are multiples of 128B so that LL and LL128 protocols still work），保证 LL / LL128 协议仍然可用。</p>')

E['NCCL_IB_ADAPTIVE_ROUTING'] = dict(t='整数（-2 / 0 / 1）', s='是否启用 IB 自适应路由（Adaptive Routing）。',
  x='<p>默认值 -2 表示“不覆盖”。net_ib.cc:793-799：<b>InfiniBand 链路默认开启（ar = 1），RoCE 默认关闭（ar = 0）</b>；只要本变量 ≠ -2，就用它覆盖。一条连接（可能由多块网卡融合）只有当<b>所有</b>成员设备都开启时才算开启（<code>comm-&gt;ar = comm-&gt;ar &amp;&amp; dev.ar</code>）。</p>')

E['NCCL_IB_AR_THRESHOLD'] = dict(t='整数（字节）', s='启用自适应路由时，超过多大的发送就换一种发送方式。',
  x='<p>条件（net_ib.cc:2100）：<code>nreqs &gt; 1 || (comm-&gt;ar &amp;&amp; 发送大小 &gt; 阈值)</code>。满足时采用源码注释描述的方式：<b>先用 RDMA_WRITE 把大块数据发出去，再发一个 0 字节的 RDMA_WRITE_WITH_IMM 来触发对端的完成事件</b>（因为自适应路由下数据包可能乱序到达，不能靠数据本身的最后一个包来通知完成）。默认 8192 字节。</p>')

E['NCCL_IB_ECE_ENABLE'] = dict(t='整数（0 / 非 0）', s='是否启用 ECE（增强连接建立）能力协商。',
  x='<p>为真时，建 QP 时调用 <code>ibv_query_ece</code> 查询并交换 ECE 能力；为 0 则把 <code>ece_supported</code> 置 0，不协商。双方都支持时才会真正设置。</p>')

E['NCCL_IB_DATA_DIRECT'] = dict(t='整数（0 / 非 0）', s='是否通过 mlx5 的 Data Direct 路径注册 GPU 显存（需 CUDA ≥ 12.8 编译）。',
  x='<p>net_ib.cc 里有 <code>dataDirectDevicePath</code> 等变量用来识别 Data Direct 设备；GIN 里（gin_host_proxy.cc:108，<code>#if CUDA_VERSION &gt;= 12080</code>）：为真且没被 <code>forceNonDataDirect</code> 禁止时，用 <code>cuMemGetHandleForAddressRange(… DMA_BUF_FD, … MAPPING_TYPE_PCIE)</code> 取得 DMA-BUF 描述符来注册内存；失败则回退到别的方式。</p>')

E['NCCL_IB_PCI_RELAXED_ORDERING'] = dict(t='整数（0 / 1 / 2）', s='是否使用 PCIe 宽松排序（Relaxed Ordering）来提高 IB 内存访问性能。',
  x='<p><code>ncclIbRelaxedOrderingCapable</code>：值为 <b>1 或 2</b> 时才去探测 verbs 是否支持 <code>ibv_reg_mr_iova2</code>（<code>IBV_ACCESS_RELAXED_ORDERING</code> 需要 IBVERBS 1.8 API）；支持则开启（INFO 里会出现 <code>[RO]</code>）；其它值（0）关闭。1 与 2 在这段代码里走同样的路径，两者差别在 net_ib.cc 里看不到（待核实）。注册内存时，如果该内存要求强制严格顺序（<code>NCCL_NET_MR_FLAG_FORCE_SO</code>），也不会用宽松排序。</p>')

E['NCCL_IB_RETURN_ASYNC_EVENTS'] = dict(t='整数（0 / 非 0）', s='是否把 IB 的异步致命错误上报给 NCCL。',
  x='<p>为真时，<code>ncclIbStatsCheckFatalCount</code> 发现统计里的致命错误计数 &gt; 0，就打 WARN <code>communicator encountered a fatal error (detected in …)</code> 并返回 <code>ncclSystemError</code>，让 NCCL 能及时失败而不是一直卡住。为 0 则不检查。</p>')

E['NCCL_IB_MERGE_NICS'] = dict(t='整数（0 / 1）', s='是否允许把多块物理网卡融合成一块虚拟网卡（NIC fusion）。',
  x='<p>为 0 且要融合的设备数 &gt; 1 时，<code>ncclIbMakeVDeviceInternal</code> 直接拒绝：打 INFO <code>Skipping makeVDevice, NCCL_IB_MERGE_NICS=0</code>，返回 <code>ncclInvalidUsage</code>。（与拓扑层的 NCCL_NET_MERGE_LEVEL 配合使用。）</p>',
  rel=['ncclTopoNetInfo'])

E['NCCL_IB_MERGE_VFS'] = dict(t='整数（0 / 1）', s='判断“是不是同一块物理网卡”时，是否把虚拟功能（VF）也并进来。',
  x='<p>比较两个设备的 PCI 路径时（<code>ncclIbMatchVfPath</code>）：为真则忽略路径末尾 4 个字符（把同一物理网卡的多个 VF 当成同一个设备），为 0 则只忽略最后 1 个字符（只合并多端口）。获取路径时源码注释写得很清楚：Merge multi-port NICs into the same PCI device / Also merge virtual functions (VF) into the same device。</p>')

E['NCCL_IB_WARN_RAIL_LOCAL'] = dict(t='整数（0 / 非 0）', s='网卡融合后，如果两端“轨道”对不上就打印警告。',
  x='<p>源码注释：In the case that at least one side has a fused NIC but there are no matching physical NICs, we should check if the user wants this。为真且匹配上的物理网卡数少于某一方的最大值时，打印本端和对端的设备列表，提示用户这种不对称融合。</p>')

E['NCCL_GDR_FLUSH_DISABLE'] = dict(t='整数（0 / 非 0）', s='禁用 GDR 场景下接收端的 flush（刷新）。',
  x='<p>接收端 <code>flushEnabled = (系统支持 GDR 或该设备支持 DMA-BUF) &amp;&amp; (本变量 == 0)</code>（net_ib.cc:1826）。也就是说：能力具备时默认开启 flush，设为非 0 则强制关闭。flush 在数据路径中的位置见结构体 ncclProxySubArgs 的 <code>flushed</code> 进度计数器。</p>',
  rel=['ncclProxySubArgs'])

# ---- ibvwrap.cc：ibv_modify_qp 的重试 ----
E['NCCL_IB_MQP_RETRY_CNT'] = dict(t='整数', s='<code>ibv_modify_qp</code> 失败后最多重试几次。',
  x='<p>总尝试次数 = 本变量 + 1（源码注释：number of attempts = number of retry + 1）。修改 QP 状态偶尔会因为瞬时错误失败，NCCL 在 ibvwrap.cc 里对它做了重试。</p>')

E['NCCL_IB_MQP_RETRY_SLEEP_MSEC'] = dict(t='整数（毫秒）', s='<code>ibv_modify_qp</code> 重试之间的等待时间基数。',
  x='<p>第 n 次重试前睡眠 <code>本变量 × n</code> 毫秒（<code>sleepTime = timeOut * attempts</code>，线性递增）。</p>')

E['NCCL_IB_MQP_RETRY_ALL'] = dict(t='整数（0 / 非 0）', s='<code>ibv_modify_qp</code> 遇到<b>任何</b>错误码都重试。',
  x='<p><code>IBV_MQP_RETRY_ERRNO_ALL(e) = RetryAll ? (e != 0) : IBV_MQP_RETRY_ERRNO(e)</code>：为真时只要返回的 errno 非 0 就重试；为 0（默认）时只对宏 <code>IBV_MQP_RETRY_ERRNO</code> 里列出的那几种 errno 重试。</p>')
