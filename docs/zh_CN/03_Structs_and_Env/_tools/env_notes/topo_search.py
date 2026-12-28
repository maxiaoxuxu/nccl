# -*- coding: utf-8 -*-
# 由原 data/env-core.js / env-debug.js 转换而来（手写的环境变量说明）
MODULE = '拓扑与路径搜索'
INTRO = ''
E = {}

E['NCCL_CROSS_NIC'] = {'d': '2',
 'e': '<code>export NCCL_CROSS_NIC=0</code>（禁止一条通道跨网卡）',
 'file': 'src/graph/search.cc:15 · NCCL_PARAM(CrossNic, "CROSS_NIC", 2)',
 'rel': ['ncclTopoGraph', 'ncclTopoRanks'],
 's': '一条通道的“进网卡”和“出网卡”<b>能不能是不同的网卡</b>。',
 't': '整数（NCCL_PARAM）',
 'x': '<p>它的值会成为搜索图 <code>ncclTopoGraph.crossNic</code> 的约束（取值含义见结构体页）。源码里能直接看到的规则：</p><ul><li><b>设为 0</b>：<code>ncclParamCrossNic() == 0 &amp;&amp; crossNic '
      '== 1</code> 的候选图直接被拒绝（search.cc:866），也就是不允许一条通道两端用不同的网卡。</li><li><b>默认 2</b>：只对 Ring / 平衡树 / 拆分树等形态生效（search.cc:996 的条件表达式：满足这些形态才取 '
      '<code>ncclParamCrossNic()</code>，否则当作 0）。</li></ul><p><b>通俗理解：</b>多网卡机器上，让不同通道走不同网卡可以把网络带宽用满；但有的网络拓扑（例如各网卡接在互不相通的交换机上）里，数据从 A 网卡出去却从 B 网卡回来会不通，这时要把它设成 '
      '0。</p>'}

E['NCCL_NET_MERGE_LEVEL'] = {'d': '未设置 ＝ PORT',
 'e': '<code>export NCCL_NET_MERGE_LEVEL=LOC</code>（关闭网卡融合）；<code>export NCCL_NET_MERGE_LEVEL=PIX</code>（同一 PCIe 桥下的网卡可以合并）',
 'file': 'src/graph/topo.cc:1399 · ncclTopoGetFusionEnv()',
 'rel': ['ncclTopoNetInfo'],
 's': '网卡融合（NIC fusion）的“距离阈值”：路径类型不超过它的物理网卡，才可以被合并成一个虚拟网卡。',
 't': '字符串：LOC / PORT / PIX / PXB / P2C / PXN / PHB / SYS',
 'x': '<p>读取方式（源码）：<code>kvConvertToInt(env, &amp;mergeLevel, nicPathKvList)</code>，合法取值就是 <code>nicPathKvList</code> 里的 8 '
      '个名字：<code>LOC、PORT、PIX、PXB、P2C、PXN、PHB、SYS</code>（对应 PATH_* 路径类型，距离从近到远）；<b>没设置时取 PATH_PORT</b>（同一块网卡的不同端口）。</p><p>合并时 <code>ncclTopoProcessNet</code> '
      '会挑出“距离不超过 mergeLevel”的物理网卡。源码里一条日志直接提示：<b>设置 <code>NCCL_NET_MERGE_LEVEL=LOC</code> 可以关闭 NIC fusion</b>。</p>'}

E['NCCL_NET_FORCE_MERGE'] = {'d': '未设置',
 'file': 'src/graph/topo.cc:1400 · ncclTopoGetFusionEnv() / ncclTopoForceMerge()',
 'rel': ['ncclTopoNetInfo'],
 's': '直接<b>指定</b>网卡融合方案，而不是让 NCCL 自动挑。',
 't': '字符串（合并方案）',
 'x': '<p>读到的字符串保存在 <code>ncclTopoNetInfo.forceMerge</code>。只要它非空，<code>ncclTopoProcessNet</code> 就走 '
      '<code>ncclTopoForceMerge</code>（topo.cc:1317）按你给的方案合并；为空才走自动合并。字符串的具体格式由 <code>ncclTopoForceMerge</code> 解析（读 topo.cc:1033 起的代码，后续补充）。</p>'}
