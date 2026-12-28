# -*- coding: utf-8 -*-
MODULE = '拓扑文件 / 图搜索 / PXN / 网卡策略（graph）'
INTRO = ('NCCL 启动时会<b>探测机器拓扑</b>并<b>搜索最优路线</b>（见结构体页第7层）。这一组变量让你<b>用文件代替探测、把探测/搜索结果导出来看</b>，或者<b>调整选网卡的策略</b>。'
         '排查“为什么 NCCL 选了这条路线 / 这块网卡”时最有用。拓扑和图都是 XML 格式（结构体 ncclXml）。')
E = {}
E['NCCL_TOPO_FILE'] = dict(t='字符串（文件路径）', d='未设置 ＝ 尝试读取 /var/run/nvidia-topologyd/virtualTopology.xml', s='用一个 XML 文件<b>代替</b>自动探测的机器拓扑。',
  x='<p><code>ncclTopoGetSystem</code>（topo.cc:1421）：设置了就从这个文件读取拓扑（<code>ncclTopoGetXmlFromFile(…, 1)</code>）；没设置则尝试默认位置 <code>/var/run/nvidia-topologyd/virtualTopology.xml</code>（这个文件读不到不报错）。读入后会把每个 CPU 节点的 host_hash 属性重新填成本机的（源码注释：那些属性本来就不打算从 XML 文件里保留）。常用于虚拟机/容器里 NCCL 探测不准的情况，或者在没有目标硬件的机器上复现拓扑问题。</p>',
  rel=['ncclXml', 'ncclTopoSystem'])
E['NCCL_TOPO_DUMP_FILE'] = dict(t='字符串（文件路径）', s='把探测到的拓扑导出成 XML 文件。',
  x='<p>init.cc:976 读取并传给拓扑探测；探测并合并完本机所有 rank 的拓扑后，只有 <code>comm-&gt;rank == NCCL_TOPO_DUMP_FILE_RANK</code> 的那个 rank 会 <code>ncclTopoDumpXmlToFile</code>（topo.cc:1531），打 INFO <code>NCCL_TOPO_DUMP_FILE set by environment to …</code>。导出的文件可以直接作为 NCCL_TOPO_FILE 再读回去。</p>',
  e='<code>export NCCL_TOPO_DUMP_FILE=/tmp/topo.xml</code>', rel=['ncclXml'])
E['NCCL_TOPO_DUMP_FILE_RANK'] = dict(t='整数（rank 号）', s='由哪个 rank 负责导出拓扑文件。', x='<p>默认 0。只有这个 rank 执行 NCCL_TOPO_DUMP_FILE 的导出，避免所有 rank 同时写同一个文件。</p>')
E['NCCL_GRAPH_FILE'] = dict(t='字符串（文件路径）', s='直接从 XML 文件加载<b>搜索好的路线（图）</b>，跳过搜索。',
  x='<p><code>ncclTopoCompute</code>（search.cc:1021）开头：设置了就读文件 → <code>ncclTopoGetGraphFromXml</code> 填入 <code>ncclTopoGraph</code>，打 INFO <code>Search N : K channels loaded from XML graph</code>；<b>只要读到的通道数 &gt; 0 就直接返回，不再搜索</b>。适合复现“某个机器上搜出的路线”，或手工指定路线。</p>',
  rel=['ncclTopoGraph', 'ncclXml'])
E['NCCL_GRAPH_DUMP_FILE'] = dict(t='字符串（文件路径）', s='把搜索出的所有路线（图）导出成 XML 文件。',
  x='<p><code>ncclTopoDumpGraphs</code>（search.cc:1231）：把传入的图（ring、tree、collNetDirect、collNetChain、nvls，共 5 份）转成 XML 写入文件，格式可作为 NCCL_GRAPH_FILE 读回。由 init.cc:1065 在 <code>comm-&gt;rank == NCCL_GRAPH_DUMP_FILE_RANK</code> 时调用。</p>',
  rel=['ncclTopoGraph'])
E['NCCL_GRAPH_DUMP_FILE_RANK'] = dict(t='整数（rank 号）', s='由哪个 rank 负责导出图文件。', x='<p>默认 0，作用同 NCCL_TOPO_DUMP_FILE_RANK。</p>')
E['NCCL_NETDEVS_POLICY'] = dict(t='字符串：AUTO / ALL / MAX:&lt;n&gt;', d='未设置 ＝ AUTO', s='每个 GPU 可以使用多少块网卡。',
  x='<p>解析（topo.cc:1602，不区分大小写）：<code>AUTO</code>；<code>ALL</code>（用全部）；<code>MAX:n</code>（最多 n 块，n 必须 &gt; 0）。别的写法无法识别，打 INFO <code>Unable to recognize NCCL_NETDEVS_POLICY=… using NCCL_NETDEVS_POLICY_AUTO instead</code> 并按 AUTO。对应枚举 <code>netDevsPolicy</code>：<code>NETDEVS_POLICY_AUTO / ALL / MAX</code>，<code>MAX</code> 时 <code>policyNum</code> 带出 n。选网卡时（search.cc 的 <code>ncclTopoSelectNets</code>）据此限制数量。</p>',
  e='<code>export NCCL_NETDEVS_POLICY=MAX:2</code>', rel=['netDevsPolicy'])
E['NCCL_IGNORE_CPU_AFFINITY'] = dict(t='整数（0 / 非 0）', s='决定 GPU 的“最终 CPU 亲和性”时，是否忽略进程已有的 CPU 亲和性。',
  x='<p>topo.cc:1745：默认 0 → <code>finalMask = 进程当前亲和性 ∩ GPU 邻近的 CPU 核</code>（取交集，即“GPU 邻近核中进程允许用的那部分”）；非 0 → <code>finalMask = GPU 邻近的 CPU 核</code>（忽略进程自己的绑定，比如被 taskset/调度器限制了核）。结果还会写进 INFO 日志 <code>Affinity for GPU N is …</code>。</p>',
  rel=['ncclComm'])
E['NCCL_PXN_DISABLE'] = dict(t='整数（0 / 非 0）', s='禁用 PXN（借道同机 GPU 访问网卡）。',
  x='<p>PXN = PCI + NVLink（源码注释）：本 GPU 离网卡远时，经 NVLink 把数据交给离网卡近的同机 GPU，由它发网络。<code>ncclPxnDisable</code>（paths.cc:592）：网络插件是 <b>v4 版</b>时直接禁用（因为 v4 插件的 connect/accept 不是非阻塞的，用远端 Proxy 有死锁风险），否则取本变量。结果被缓存（只算一次）。</p>')
E['NCCL_PXN_C2C'] = dict(t='整数（0 / 1）', s='判断“哪块 GPU 适合当 PXN 中转”时，GPU→网卡的距离门槛用 P2C 还是 PXB。',
  x='<p>paths.cc:728 与 search.cc:1334：<code>pxnType = 本变量 ? PATH_P2C : PATH_PXB</code>。中转 GPU 需同时满足四个条件（源码）：① 它到该网卡的路径类型 ≤ pxnType；② 它与本 GPU 之间是 NVLink（≤ PATH_NVL）；③ 与本 GPU 在同一台主机；④ 它到网卡的带宽更高，或本 GPU 到网卡要经过 CPU（路径类型 &gt; PATH_PXN）。默认 1，让 C2C 平台上经 C2C 直连网卡的 GPU 也能当中转。</p>')
E['NCCL_MNNVL_RAIL_PER_HOST'] = dict(t='整数（0 / 非 0）', s='MNNVL 系统里，跨主机时“轨道（rail）”按主机区分，用 PCI id 识别。',
  x='<p>search.cc:565，仅当 <code>crossNic == 0</code>（一条通道两端必须同一块网卡）时：非 0 且两块网卡属于<b>不同主机</b>时，比较 <code>pciId + port</code>（源码注释：rail are per host and identified with the PCI id）；否则比较 <code>asic + port</code>。默认 0。</p>',
  rel=['ncclTopoNode'])
E['NCCL_MNNVL_SCATTER_NETS_ENABLE'] = dict(t='整数（0 / 1）', s='MNNVL 多主机系统里，选网卡时的排序方式。',
  x='<p><code>ncclTopoSelectNets</code>（search.cc:513）：<code>nHosts &gt; 1 &amp;&amp; 本变量</code> 时，网卡按“<b>先按 GPU、再按通道</b>”排序（<code>ncclTopoPrefNetsGpuFirst</code>，源码注释：For MNNVL systems）；否则按“先按通道、再按 GPU”（<code>ncclTopoPrefNetsChannelFirst</code>）。默认 1。</p>')
