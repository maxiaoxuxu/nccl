# -*- coding: utf-8 -*-
MODULE = '启动引导与 Socket 网络（bootstrap / socket / net）'
INTRO = ('<b>bootstrap（引导）</b>是 NCCL 初始化的第一步：各 rank 先用最普通的 <b>TCP socket</b>互相“认识”、交换信息（此时 GPU 之间的高速通道还没建好）。'
         '所以 <code>NCCL_SOCKET_*</code> / <code>NCCL_COMM_ID</code> 这些变量影响的是<b>初始化阶段用哪块网卡、连谁</b>；'
         'NCCL 自带的 <b>Socket 网络传输</b>（没有 IB 时跨机用它）也复用这套 socket 代码，并有自己的线程/连接数参数。'
         '接口名列表的写法（<code>^</code> 排除、<code>=</code> 精确、默认前缀匹配）与 NCCL_IB_HCA 相同。')
E = {}

E['NCCL_COMM_ID'] = dict(t='字符串：地址:端口', s='手动指定 bootstrap 的“根（root）”地址，代替自动生成的 ncclUniqueId。',
  x='<p>格式（源码报错信息）：<code>&lt;ipv4&gt;:&lt;port&gt;</code> 或 <code>[&lt;ipv6&gt;]:&lt;port&gt;</code> 或 <code>&lt;hostname&gt;:&lt;port&gt;</code>，格式不对就 WARN <code>Invalid NCCL_COMM_ID</code> 并返回 <code>ncclInvalidArgument</code>。</p>'
    '<p><b>两处用途</b>：① <code>ncclGetUniqueId</code>（bootstrap.cc:417）：设置了它，就直接把这个地址当作 handle 的地址（魔数用固定的 NCCL_MAGIC），<b>不再自己创建 root 监听</b>；② 启动时选网卡（bootstrap.cc:97 与 socket.cc:372）：在 NCCL_SOCKET_IFNAME 没设置时，找一块与这个 IP <b>同一子网</b>的网卡作为 bootstrap 网卡。适合不方便分发 ncclUniqueId 的场景。</p>',
  e='<code>export NCCL_COMM_ID=10.0.0.1:12345</code>（所有 rank 都设成同一个值，rank 0 所在机器的地址）', rel=['ncclUniqueId'])

E['NCCL_SOCKET_IFNAME'] = dict(t='字符串（接口名列表）', d='未设置 ＝ 自动挑选（见说明）', s='指定 bootstrap 和 Socket 传输使用哪块网络接口。',
  x='<p>写法同 NCCL_IB_HCA：逗号分隔，<code>^</code> 开头 = 排除，<code>=</code> 开头 = 精确匹配，否则前缀匹配（如 <code>eth</code> 匹配 eth0、eth1）。注意源码里判断是 <code>strlen(env) &gt; 1</code>。</p>'
    '<p><b>没设置时的自动选择顺序</b>（socket.cc:372-388）：① 先找名字以 <code>ib</code> 开头的接口（IPoIB）；② 找不到，再用 NCCL_COMM_ID 里的 IP 找同子网的接口；③ 还找不到，选“除了 <code>docker、lo、virbr</code> 之外”的任意接口。</p>',
  e='<code>export NCCL_SOCKET_IFNAME=eth0</code>；<code>export NCCL_SOCKET_IFNAME=^docker,lo</code>；<code>export NCCL_SOCKET_IFNAME==ens1f0</code>（精确）')

E['NCCL_SOCKET_FAMILY'] = dict(t='字符串：AF_INET / AF_INET6', d='未设置 ＝ 不强制（用先找到的那个）', s='强制 socket 使用 IPv4 或 IPv6。',
  x='<p><code>envSocketFamily</code>：只认 <code>AF_INET</code>（IPv4）和 <code>AF_INET6</code>（IPv6）两个字符串；其它值等于没设置（family = -1，即“不强制，用先找到的第一个”）。选接口时只考虑这个地址族的地址。</p>',
  e='<code>export NCCL_SOCKET_FAMILY=AF_INET</code>')

E['NCCL_OOB_NET_IFNAME'] = dict(t='字符串（接口名列表）', s='bootstrap 用<b>网络插件</b>（OOB net）时使用的设备名。',
  x='<p>只有开启 NCCL_OOB_NET_ENABLE 才有意义。格式同 NCCL_SOCKET_IFNAME（<code>^</code> 排除、<code>=</code> 精确）；<code>parseStringList</code> 解析后，在网络插件的设备里<b>取第一个匹配的</b>作为 OOB 设备（最多 <code>MAX_OOB_DEVS</code> 个候选）。</p>')

E['NCCL_OOB_NET_ENABLE'] = dict(t='整数（0 / 非 0）', s='bootstrap 阶段的通信改走<b>网络插件</b>，而不是 TCP socket。',
  x='<p>OOB = Out-Of-Band（带外），指 bootstrap 这条“不走 GPU 高速通道”的控制通信。默认 0 用 socket；为真时 bootstrap.cc 里的几处分支（665、721、813 行）改为创建网络插件的监听、并通过它建环形连接和 AllGather。（该流程的细节待读 bootstrap 后补充。）</p>')

E['NCCL_RAS_ENABLE'] = dict(t='整数（0 / 1）', s='是否启动 RAS 子系统（可靠性、可用性、可维护性：进程间的健康监测与诊断）。',
  x='<p>bootstrap.cc:745 的 <code>if (ncclParamRasEnable() == 1)</code> 分支里调用 RAS 初始化（源码注释：Initialize RAS），后面还有“添加 rank”（770 行）、结束（825 行）等配合。默认开启。RAS 的结构体和对应的 <code>NCCL_RAS_ADDR</code>、<code>NCCL_RAS_TIMEOUT_FACTOR</code> 属于 src/ras。</p>')

E['NCCL_UID_STAGGER_THRESHOLD'] = dict(t='整数', s='每个 root 负责的 rank 数超过它时，开启“错峰连接”，避免所有 rank 同时冲向 root。',
  x='<p>bootstrap.cc:682：<code>nRankRoot &gt; 本变量</code> 才会延迟。默认 256。源码注释：stagger connection times to avoid an overload of the root（错开连接时间，防止 root 过载）。</p>')
E['NCCL_UID_STAGGER_RATE'] = dict(t='整数（条消息/秒）', s='错峰连接时，root 每秒接收的消息速率。',
  x='<p>代码：<code>msg_rate = 本变量 / 1e6</code>（换算成“每微秒几条”），第 k 个 rank 延迟 <code>k / msg_rate</code> 微秒再连接 root（<code>nanosleep</code>）。默认 7000。所以 rank 越靠后等得越久，大规模作业的 bootstrap 连接被均匀铺开。</p>')

E['NCCL_SOCKET_RCVBUF'] = dict(t='整数（字节）', d='-1（不修改系统默认）', s='设置 socket 的接收缓冲区大小（SO_RCVBUF）。',
  x='<p>socket.cc:477：与 NCCL_SOCKET_SNDBUF 一起读取；源码注释：setsockopt 即使数值太大也不应该失败，用户没设置（= -1）就<b>不改</b>系统默认。</p>')
E['NCCL_SOCKET_SNDBUF'] = dict(t='整数（字节）', d='-1（不修改系统默认）', s='设置 socket 的发送缓冲区大小（SO_SNDBUF）。', x='<p>规则同 NCCL_SOCKET_RCVBUF。</p>')

E['NCCL_SOCKET_RETRY_CNT'] = dict(t='整数', s='socket 连接失败后最多重试多少次。',
  x='<p>socket.cc:580：每次失败 <code>errorRetries++</code>，达到本变量就把 socket 置为错误态，WARN <code>exceeded error retry count after N attempts</code> 并返回 <code>ncclRemoteError</code>。默认 34。（452 行还有另一处：把某些“应当等同于 EAGAIN”的错误也计入重试次数，避免无限循环。）</p>')
E['NCCL_SOCKET_RETRY_SLEEP_MSEC'] = dict(t='整数（毫秒）', s='socket 重连之间的等待时间基数。',
  x='<p>第 n 次重试前睡眠 <code>n × 本变量</code> 毫秒（线性递增，<code>sleepTime = errorRetries × RetryTimeOut</code>），并打 INFO <code>connect to … returned …, retrying (n/N) after sleep for … msec</code>。默认 100。</p>')

E['NCCL_SOCKET_NTHREADS'] = dict(t='整数', d='-2（自动）', s='Socket 网络传输：每个连接使用几个<b>辅助线程</b>。',
  x='<p><code>ncclNetSocketGetNsockNthread</code>：大于 <code>MAX_THREADS = 16</code> 会 WARN 并截到 16。<b>-2（默认）= 自动检测</b>：默认只用主线程（0 个辅助线程，1 个 socket）；再读 <code>/sys/class/net/&lt;网卡&gt;/device/vendor</code> 识别厂商：<b>AWS（0x1d0f）→ 2 个线程、每线程 8 个 socket；GCP（0x1ae0）→ 4 个线程、每线程 1 个 socket</b>；读不到厂商就保持默认。总 socket 数 = 线程数 × 每线程 socket 数，不得超过 <code>MAX_SOCKETS = 64</code>。</p>')
E['NCCL_NSOCKS_PERTHREAD'] = dict(t='整数', d='-2（自动）', s='Socket 网络传输：每个辅助线程使用几个 socket。',
  x='<p>规则见 NCCL_SOCKET_NTHREADS。两个变量只要有一个是 -2 就走自动检测，并只替换为 -2 的那个。总数超过 64 时 WARN 并重新计算每线程 socket 数 = <code>64 / 线程数</code>。</p>')
E['NCCL_SOCKET_INLINE'] = dict(t='整数（字节）', s='Socket 传输里，随控制消息“内联”发送的数据大小。',
  x='<p>每个请求的缓冲大小是 <code>SOCKET_CTRL_SIZE + 本变量</code>（net_socket.cc:415、464、486，<code>inlineData</code>）。小数据直接跟在控制消息后面一起发出，省一次系统调用。默认 <code>1&lt;&lt;7</code> = 128 字节。</p>')
E['NCCL_SOCKET_MIN_TASKSIZE'] = dict(t='整数（字节）', s='Socket 传输里，把一个请求拆给多个 socket 时，每份最小多大。',
  x='<p>net_socket.cc:589：<code>taskSize = max(本变量, ceil(剩余字节数 / nSocks))</code>——一个请求最多拆成 nSocks 份，但每份不会小于这个值，避免把很小的数据拆得太碎。默认 <code>1&lt;&lt;16</code> = 64 KiB。</p>')

E['NCCL_NET_SHARED_BUFFERS'] = dict(t='整数', d='-2（自动）', s='网络连接是否使用“共享缓冲”（多个连接共用一块缓冲，省显存/内存）。',
  x='<p>net.cc:294、336：<code>conn.shared = (graph || connIndex == 0) ? 0 : (本变量 != -2 ? 本变量 : 1)</code>。也就是说：<b>集合通信图里的连接（graph）和 connIndex = 0 的普通连接从不共享</b>；只有 P2P 用的连接（connIndex ≥ 1，见 NCCL_MAX_CONNS）才受它控制——自动时默认共享（1），用户可以设 0 关闭。</p>',
  rel=['ncclConnInfo'])
E['NCCL_NET_SHARED_COMMS'] = dict(t='整数（0 / 1）', s='是否让多个通道共享同一条网络连接（comm）。',
  x='<p>net.cc:830、997、1158：当 <code>maxRecvs &gt; 1</code>（网络插件支持一次接收多个）且本变量为真，走“共享 comm”的建连逻辑（对应结构体 ncclSharedNetComms：每通道一个 sendComm / recvComm 的集合）。默认 1。</p>',
  rel=['ncclSharedNetComms'])
E['NCCL_NET_OPTIONAL_RECV_COMPLETION'] = dict(t='整数（0 / 1）', s='LL / LL128 协议下，接收完成通知是否可以省略。',
  x='<p>net.cc:1478：<code>ignoreCompletion = 本变量 &amp;&amp; (协议 == LL128 || 协议 == LL) &amp;&amp; …</code>（还有被截断的后续条件）。为真时把请求标成 <code>NCCL_NET_OPTIONAL_RECV_COMPLETION</code> 再调用 <code>irecv</code>：因为 LL / LL128 本身带有标志位，GPU 能自己判断数据是否到齐，网络层就不必强制上报每次接收完成，减少开销。默认 1。</p>')

E['NCCL_GDRCOPY_SYNC_ENABLE'] = dict(t='整数（0 / 1）', s='用 GDRCopy 把 Proxy 的“接收 tail”放到 GPU 显存里（需要 GDRCopy 可用）。',
  x='<p>源码注释：GDRCOPY support: TAIL_ENABLE When enabled locates the RX proxy tail in CUDA memory。net.cc / coll_net.cc 里：<code>ncclGdrCopy &amp;&amp; 本变量</code> 时，接收端的 tail 计数器用 GDR 映射的显存（这样 GPU 轮询它更快）。默认 1，但只有开了 NCCL_GDRCOPY_ENABLE 才有 GDRCopy 可用。</p>')
E['NCCL_GDRCOPY_FLUSH_ENABLE'] = dict(t='整数（0 / 1）', s='用一次 PCIe 读来 flush（刷新）GDRDMA 缓冲。',
  x='<p>源码注释：GDRCOPY support: FLUSH_ENABLE When enabled uses a PCI-E read to flush GDRDMA buffers。为真时 <code>resources-&gt;gdcFlush = cpuPtr + 1</code>（net.cc:1094、coll_net.cc:588）：flush 时用 GDRCopy 映射的 CPU 指针做一次读。默认 0。</p>')
