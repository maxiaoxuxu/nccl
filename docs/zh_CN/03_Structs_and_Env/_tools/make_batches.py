#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把结构体拆成若干“写作批次”（每批交给一个人/一个 agent 写解释），输出：
  _tools/batches.json   批次 -> 类型 id 列表（dossier.py / check.py 使用）
  _tools/PLAN.md        待分析模块清单（人看的）
用法：python3 _tools/make_batches.py
批次一旦开始写就不要再改划分（否则 notes 文件和批次对不上）。"""
import os, re, sys, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib
from chapters import CHAPTERS, PARTS

M = lib.Model()
CH = {c['id']: c for c in CHAPTERS}


def keys(c):
    return 0 if c.get('copyOf') is not None else len(M.keys_of(c))


def cards(ch, pred=None):
    return [c for c in M.chapter_cards[ch] if pred is None or pred(c)]


def split(lst, n):
    """按源码顺序把卡片切成 n 份，使每份要写的键数量接近"""
    total = sum(keys(c) for c in lst); out = [[] for _ in range(n)]; acc = 0
    for c in lst:
        i = min(n - 1, int(acc * n / max(total, 1)))
        out[i].append(c); acc += keys(c)
    return out


isComm = lambda c: c['qname'] in ('ncclComm', 'ncclComm::P2pSchedulePair')
netPlug = lambda c: re.search(r'plugin/(net/|plugin\.h|env/)|src/plugin/(net|env)\.cc', c['t']['file']) is not None

PLAN = []   # (batch, title, [chapters], [cards], level)
PLAN.append(('b01_api_comm', '公开 API 类型 + 通信器周边（不含 ncclComm 本体）', ['C01', 'C02'], cards('C01') + cards('C02', lambda c: not isComm(c)), '详细'))
PLAN.append(('b02_ncclcomm_reg', 'ncclComm 本体 + 缓冲区注册与内存分配', ['C02', 'C14'], cards('C02', isComm) + cards('C14'), '详细'))
PLAN.append(('b03_graph_algo', '拓扑与图搜索 + 集合算法步骤描述', ['C03', 'C06'], cards('C03') + cards('C06'), '详细'))
PLAN.append(('b04_enqueue', '任务入队、内核计划与调度', ['C04'], cards('C04'), '详细'))
PLAN.append(('b05_device_shared', 'Host 与 GPU 共享的数据结构（device.h）', ['C05'], cards('C05'), '详细'))
PLAN.append(('b06_kernel_prims', 'GPU kernel 与通信原语', ['C07'], cards('C07'), '详细'))
PLAN.append(('b07_reduce_op128', '归约算子与 128 位数据搬运', ['C08'], cards('C08'), '详细'))
PLAN.append(('b08_transport', '传输层框架与机内传输（P2P / SHM / NVLS）', ['C09'], cards('C09'), '详细'))
PLAN.append(('b09_proxy', 'Proxy 代理线程', ['C10'], cards('C10'), '详细'))
PLAN.append(('b10_net_collnet', '网络传输 NET 与 CollNet', ['C11'], cards('C11'), '详细'))
PLAN.append(('b11_ib', 'InfiniBand / RoCE 网络实现', ['C12'], cards('C12'), '详细'))
PLAN.append(('b12_socket_bootstrap', 'Socket 网络、Bootstrap 与进程间通信', ['C13'], cards('C13'), '详细'))
PLAN.append(('b13_device_api', 'Device API 与对称内存内核', ['C15'], cards('C15'), '详细'))
PLAN.append(('b14_gin', 'GIN：GPU 发起的网络通信', ['C16'], cards('C16'), '详细'))
PLAN.append(('b15_ras', 'RAS 可靠性子系统', ['C17'], cards('C17'), '详细'))
PLAN.append(('b16_plugin_net', '插件接口：Net / CollNet / Env', ['C18'], cards('C18', netPlug), '详细'))
PLAN.append(('b17_plugin_prof_tuner', '插件接口：Profiler / Tuner', ['C18'], cards('C18', lambda c: not netPlug(c)), '详细'))
PLAN.append(('b18_ext_examples', '外部插件示例与示例程序', ['C19'], cards('C19'), '详细（副本自动继承）'))
PLAN.append(('b19_utils', '通用工具：内存池、队列、位运算、NVML / GDRCopy 封装', ['C20'], cards('C20'), '详细'))
for i, part in enumerate(split(cards('C21'), 2), 1):
    PLAN.append(('b20_ibvcore_%d' % i, '第三方 ibvcore.h（第 %d/2 部分）' % i, ['C21'], part, '中等（第三方）'))
PLAN.append(('b21_nvtx3', '第三方 NVTX3', ['C22'], cards('C22'), '中等（第三方）'))
for i, part in enumerate(split(cards('C23'), 2), 1):
    PLAN.append(('b22_doca_%d' % i, '第三方 DOCA GPUNetIO（第 %d/2 部分）' % i, ['C23'], part, '中等（第三方）'))
for i, part in enumerate(split(cards('C24'), 4), 1):
    PLAN.append(('b23_mlx5ifc_%d' % i, '第三方 mlx5_ifc.h 硬件命令格式（第 %d/4 部分）' % i, ['C24'], part, '中等（第三方，可用 COMMON 共用解释）'))

# 校验：每张卡片恰好属于一个批次
seen = collections.Counter(c['tid'] for b in PLAN for c in b[3])
assert all(v == 1 for v in seen.values()), [k for k, v in seen.items() if v > 1]
missing = [c['qname'] for c in M.cards if c['tid'] not in seen]
assert not missing, missing

# 每章的“章节导读”由哪个批次写：该章第一个出现的批次
intro_owner = {}
for b in PLAN:
    for ch in b[2]: intro_owner.setdefault(ch, b[0])

out = collections.OrderedDict()
for name, title, chs, cs, level in PLAN:
    out[name] = dict(title=title, chapters=chs, level=level, file='notes/%s.py' % name,
                     intro_for=[ch for ch in chs if intro_owner[ch] == name], tids=[c['tid'] for c in cs])
json.dump(out, open(os.path.join(lib.TOOLS, 'batches.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# ---------- PLAN.md ----------
L = ['# 待分析结构体模块清单（NCCL 2.28.9）', '',
     '由 `_tools/make_batches.py` 自动生成。“键”= 需要写解释的成员数（字段 + 枚举值 + 成员函数 + 静态成员 + 类型别名）；',
     '“副本”= 与另一处定义一模一样的拷贝（如 ext-* 目录里给外部插件用的头文件拷贝），自动继承正本的解释，不用重复写。', '',
     '| 统计 | 数量 |', '|---|---|',
     '| 源码中的类型定义（struct/class/union/enum，含 .cc 内部与函数内部定义） | %d |' % len(M.T),
     '| 其中内联到外层显示的匿名成员类型 | %d |' % (len(M.T) - len(M.cards)),
     '| 卡片（页面上单独一节的类型） | %d |' % len(M.cards),
     '| 其中完全相同的副本（自动继承） | %d |' % sum(1 for c in M.cards if c.get('copyOf') is not None),
     '| 需要写解释的键（不含副本） | %d |' % sum(keys(c) for c in M.cards), '']
L += ['## 一、篇章结构（页面上的层次）', '']
for pid, ptitle in PARTS:
    L.append('- **%s**' % ptitle)
    for ch in CHAPTERS:
        if ch['part'] != pid: continue
        cs = M.chapter_cards[ch['id']]
        L.append('  - `%s` %s —— %d 个类型，%d 个键' % (ch['id'], ch['title'], len(cs), sum(keys(c) for c in cs)))
L += ['', '## 二、写作批次（按这个顺序一轮一轮写）', '',
      '| # | 批次 | 内容 | 章节 | 类型数 | 键数 | 详细程度 |', '|---|---|---|---|---|---|---|']
for i, (name, title, chs, cs, level) in enumerate(PLAN, 1):
    L.append('| %d | `%s` | %s | %s | %d | %d | %s |' % (i, name, title, ' '.join(chs), len(cs), sum(keys(c) for c in cs), level))
L += ['', '## 三、每个批次包含的类型', '']
for i, (name, title, chs, cs, level) in enumerate(PLAN, 1):
    L.append('### %d. `%s` —— %s' % (i, name, title)); L.append('')
    byfile = collections.OrderedDict()
    for c in cs: byfile.setdefault(c['t']['file'], []).append(c)
    for f, lst in byfile.items():
        L.append('- `%s`：' % f + '、'.join('%s`%s`(%d)' % ('〔副本〕' if c.get('copyOf') is not None else '', c['qname'], keys(c)) for c in lst))
    L.append('')
open(os.path.join(lib.TOOLS, 'PLAN.md'), 'w', encoding='utf-8').write('\n'.join(L))
for i, (name, title, chs, cs, level) in enumerate(PLAN, 1):
    print('%2d %-24s %4d 类型 %5d 键  %s' % (i, name, len(cs), sum(keys(c) for c in cs), title))
