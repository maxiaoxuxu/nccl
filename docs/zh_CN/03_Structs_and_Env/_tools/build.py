#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成网页用的数据文件（data/*.js）。
  data/meta.js            篇、章、全部类型的索引（搜索、跨章跳转用）
  data/structs-Cxx.js     每章一份：卡片、成员行、解释（HTML）、引用关系
  data/env.js             环境变量
  data/consts.js          关键常量表
用法：python3 _tools/build.py   （先运行 extract_types.py 生成 .cache/types.json）"""
import os, re, sys, json, glob, html, importlib.util, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib, markup
from chapters import CHAPTERS, PARTS

DATA = os.path.join(lib.SITE, 'data')
os.makedirs(DATA, exist_ok=True)
M = lib.Model()
N, COMMON, BATCH_OF, INTRO = lib.load_notes()
B = lib.load_batches()
R = lib.Resolver(M, N, COMMON, BATCH_OF)
for b, info in B.items():
    for tid in info['tids']: R.batch_of_card.setdefault(tid, b)
ENV_NAMES = set()


def rowid(c, key):
    return c['anchor'] + '--' + re.sub(r'[^0-9A-Za-z_]+', '_', key)


def link_target(tgt, ctx):
    """[[...]] -> HTML"""
    label = None
    if '|' in tgt: tgt, label = tgt.split('|', 1)
    if tgt.startswith('env:'):
        n = tgt[4:]
        return '<a class="eref" href="env.html#%s">%s</a>' % (html.escape(n), html.escape(label or n))
    name, member = tgt, None
    if not M.by_name.get(name) and '.' in tgt: name, member = tgt.rsplit('.', 1)
    c = M.resolve(name, ctx)
    if not c: return '<code>%s</code>' % html.escape(label or tgt)
    href = '#' + (rowid(c, member) if member else c['anchor'])
    return '<a class="tref" href="%s">%s</a>' % (href, html.escape(label or tgt))


def H(s, ctx):
    return markup.to_html(s, lambda t: link_target(t, ctx))


BASIC = {}  # 基础类型的悬停解释由前端负责


def type_html(ty, ctx, rid):
    out = []; pos = 0; refs = []
    for m in re.finditer(r'[A-Za-z_]\w*', ty):
        out.append(html.escape(ty[pos:m.start()]))
        w = m.group(0); c = M.resolve(w, ctx) if w not in ('struct', 'union', 'enum', 'class', 'const', 'volatile', 'unsigned', 'int', 'char') else None
        if c and c is not ctx:
            out.append('<a class="tref" href="#%s" data-from="%s">%s</a>' % (c['anchor'], rid, html.escape(w))); refs.append(c)
        elif c is ctx:
            out.append('<a class="tref self" href="#%s" title="指向自己这种类型（常见于链表的 next 指针）">%s</a>' % (c['anchor'], html.escape(w)))
        else:
            out.append(html.escape(w))
        pos = m.end()
    out.append(html.escape(ty[pos:]))
    return ''.join(out), refs


def card_data(c, refs_by):
    t = c['t']; d = N.get(c['tid'], {})
    src_note = c if c.get('copyOf') is None else M.card_of[c['copyOf']]
    dn = N.get(src_note['tid'], {}) if not d else d
    cond = [x for x in t.get('cond') or [] if not re.match(r'^!defined\(\w+_H_?\w*\)$', x)]
    o = dict(a=c['anchor'], n=c['qname'], k=t['kind'], ch=c['chapter'], file=t['file'], line=t['line'], end=t['endLine'])
    if t.get('typedefName') and t['name']: o['alias'] = t['typedefName']
    if t.get('template'): o['tpl'] = t['template']
    if cond: o['cond'] = ' && '.join(cond)
    if c.get('in_func'): o['fn'] = c['in_func']
    if c.get('copyOf') is not None: o['copyOf'] = M.card_of[c['copyOf']]['anchor']
    if c.get('copies'): o['copies'] = [[M.card_of[x]['anchor'], M.card_of[x]['t']['file']] for x in c['copies']]
    for k in ('zh', 'brief', 'what', 'life', 'analogy', 'example'):
        if dn.get(k):
            if k == 'zh':
                o[k] = dn[k].replace('`', '').strip()
            else:
                o[k] = H(dn[k], c)
    if dn.get('key'): o['key'] = 1
    secs = dn.get('sections', {})
    rows = []; to = collections.OrderedDict(); pending = 0; seen_keys = set()
    for r in c['rows']:
        mk = r['mk']
        if mk == 'group': rows.append({'g': r['show']}); continue
        if mk == 'endgroup': rows.append({'eg': 1}); continue
        if mk == 'nested':
            nc = M.card_of.get(r['nested_tid'])
            rows.append({'nested': nc['anchor'] if nc else '', 'k': r['type'], 'n': r['show']})
            if nc: to[nc['anchor']] = 1
            continue
        key = r['key']
        if key in secs: rows.append({'s': H(secs[key], c)})
        rid = rowid(c, key)
        th, refs = type_html(r.get('type') or '', c, rid)
        for x in refs: to[x['anchor']] = 1; refs_by[x['anchor']].append([c['anchor'], rid, c['qname'] + '.' + key])
        if key in seen_keys and mk == 'method':
            note, srcmark = '重载版本：作用同上一行的同名函数，只是参数不同。', None
        else:
            note, srcmark = R.note(c, key)
        seen_keys.add(key)
        row = {'t': th, 'm': html.escape(r['show']), 'id': rid, 'mk': mk}
        if note:
            row['d'] = H(note, c)
            if srcmark not in (None, 'auto', 'common'): row['from'] = srcmark['anchor']
            if srcmark == 'auto': row['auto'] = 1
        else:
            pending += 1
            if r.get('doc'): row['doc'] = html.escape(r['doc'][:400])
        rows.append(row)
    o['rows'] = rows; o['to'] = list(to); o['pending'] = pending
    o['written'] = 1 if (c['tid'] in N or c.get('copyOf') is not None and src_note['tid'] in N) else 0
    return o


# 每章面向初学者的“先主干、后枝叶 / 按执行流”推荐阅读顺序
CHAPTER_PRIORITY = {
    'C01': ['ncclResult_t', 'ncclUniqueId', 'ncclConfig_v22800', 'ncclDataType_t', 'ncclRedOp_t', 'ncclFunc_t', 'ncclScalarResidence_t', 'ncclSimInfo_v22200'],
    'C02': ['ncclComm', 'ncclSharedResources', 'ncclNodeRanks', 'ncclGroupJob', 'ncclAsyncJob', 'ncclCommInitRankAsyncJob', 'ncclDestructor'],
    'C03': ['ncclTopoSystem', 'ncclTopoGraph', 'ncclTopoNode', 'ncclTopoLink', 'ncclTopoLinkList', 'ncclXml', 'ncclTopoRanks', 'ncclTopoGdrMode'],
    'C04': ['ncclInfo', 'ncclTaskColl', 'ncclTaskP2p', 'ncclKernelPlanner', 'ncclKernelPlan', 'ncclTaskCollSorter', 'ncclStrongStream', 'ncclCudaGraph', 'ncclCeColl'],
    'C05': ['ncclDevKernelArgs', 'ncclKernelComm', 'ncclChannel', 'ncclRing', 'ncclConnector', 'ncclConnInfo', 'ncclDevWorkBatch', 'ncclDevWorkColl'],
    'C06': ['RingAlgorithm', 'ncclConnFifo', 'ncclPatStep', 'ncclPatShmem', 'PatRSAlgorithm', 'PatAGAlgorithm'],
    'C07': ['ncclShmemData', 'ncclShmemGroup', 'RunWorkBatch', 'RunWorkColl', 'ProtoSimple', 'ProtoLL', 'ProtoLL128', 'Primitives<T, RedOp, Fan, Direct, ProtoSimple<SlicePerChunk, StepPerSlice, Unroll, MultimemSrcs, MultimemDsts>, P2p, isNetOffload>', 'Primitives<T, RedOp, Fan, Direct, ProtoLL, P2p, isNetOffload>', 'Primitives<T, RedOp, Fan, Direct, ProtoLL128, P2p, isNetOffload>'],
    'C08': ['BytePack', 'BytePack<16>', 'FuncSum', 'FuncMinMax', 'FuncPreMulSum', 'FuncSumPostDiv', 'Apply_Reduce', 'Apply_Reduce<Fn<T>, EltPerPack>', 'LoadMultimem_BigPackSize'],
    'C09': ['ncclTransport', 'ncclTransportComm', 'ncclPeerInfo', 'ncclConnect', 'ncclSendMem', 'ncclRecvMem', 'p2pType', 'p2pConnectInfo', 'ncclIpcDesc', 'shmIpcDesc', 'ncclNvlsSharedRes', 'ncclCollNetSharedRes'],
    'C10': ['ncclProxyState', 'ncclProxyProgressState', 'ncclProxyConnection', 'ncclProxyOp', 'ncclProxyArgs', 'ncclProxySubArgs', 'ncclProxyOpsPool', 'ncclPattern_t', 'ncclProxyMsgType'],
    'C11': ['sendNetResources', 'recvNetResources', 'connectMap', 'reqSlot', 'sendResources', 'recvResources', 'sharedResources'],
    'C12': ['ncclIbDev', 'ncclIbMergedDev', 'ncclIbNetCommBase', 'ncclIbSendComm', 'ncclIbRecvComm', 'ncclIbRequest', 'ncclIbSendFifo', 'ncclIbHandle', 'ncclIbConnectionMetadata', 'ncclIbCommState', 'ncclGinIbCollComm'],
    'C13': ['ncclBootstrapHandle', 'bootstrapState', 'ncclSocket', 'ncclSocketAddress', 'ncclNetSocketComm', 'ncclNetSocketRequest', 'ncclIpcSocket', 'shmHandleInternal', 'extInfo'],
    'C14': ['ncclRegCache', 'ncclReg', 'ncclShadowPool', 'ncclSpace'],
    'C15': ['ncclDevComm', 'ncclDevCommRequirements', 'ncclWindow_vidmem', 'ncclDevrState', 'ncclDevrWindow', 'ncclSymPtr', 'ncclTeam', 'ncclCoopCta', 'ncclBarrierSession', 'ncclLsaBarrierSession', 'ncclLLA2ASession', 'ncclSymkArgsHandler'],
    'C16': ['ncclGinState', 'ncclGin_BackendMask', 'ncclGinBarrierSession', 'ncclGinProxyGpuCtx_t', 'ncclGinProxyGfd_t', 'ncclGinProxyQword_t', 'ncclGinGdakiGPUContext', 'gdaki_context'],
    'C17': ['rasClient', 'rasConnection', 'rasPeerInfo', 'rasMsg', 'rasCollective', 'rasRankInit', 'comm::rank'],
    'C18': ['ncclNet_v11_t', 'ncclNetProperties_v11_t', 'ncclCollNet_v11_t', 'ncclGin_v11_t', 'ncclProfiler_v5_t', 'ncclProfilerEventDescr_v5_t', 'ncclProfilerEventStateArgs_v5_t', 'ncclProfilerEventState_t', 'ncclTuner_v5_t', 'ncclTunerConstants_v5_t', 'ncclEnv_v1_t'],
    'C19': ['inspectorCommInfo', 'inspectorCollInfo', 'inspectorCompletedCollInfo', 'inspectorDumpThread', 'inspectorTimingSource_t', 'TunerContext', 'TuningConfig', 'context', 'context_t'],
    'C20': ['ncclMemoryPool', 'ncclMemoryStack', 'ncclIntruQueue', 'ncclIntruQueueMpsc', 'gdr_mem_desc', 'nvmlGpuFabricInfo_v2_t', 'nvmlFieldValue_st', 'payload_schema', 'ncclOptionalNvtxScopedRange', 'ncclOptionalNvtxPayloadRange'],
    'C21': ['ibv_device_attr', 'ibv_port_attr', 'ibv_gid', 'ibv_pd', 'ibv_mr', 'ibv_access_flags', 'ibv_qp_type', 'ibv_qp_cap', 'ibv_qp_init_attr', 'ibv_qp_attr', 'ibv_send_wr', 'ibv_recv_wr', 'ibv_sge', 'ibv_wc', 'ibv_wc_status'],
    'C22': ['nvtxEventAttributes_v2', 'domain', 'event_attributes', 'registered_string_in', 'nvtxPayloadData_v1', 'nvtxPayloadSchemaAttr_v1', 'nvtxPayloadSchemaEntry_v1', 'nvtxMemHeapDesc_v1', 'nvtxGlobals_t', 'NvtxExportTableCallbacks'],
    'C23': ['doca_gpu_dev_verbs_qp', 'doca_gpu_dev_verbs_cq', 'doca_gpu_dev_verbs_wqe', 'doca_gpunetio_ib_mlx5_cqe64', 'doca_gpu_verbs_qp', 'doca_gpu_verbs_qp_hl', 'doca_gpu_dev_verbs_nic_handler', 'doca_verbs_uar_allocation_type', 'mlx5_ifc_cqc_bits'],
    'C24': ['mlx5_ifc_cmd_hca_cap_bits', 'mlx5_ifc_query_hca_cap_in_bits', 'mlx5_ifc_qpc_bits', 'mlx5_ifc_create_qp_in_bits', 'mlx5_ifc_wq_bits', 'mlx5_ifc_umem_bits', 'mlx5_ifc_mkc_bits', 'mlx5_ifc_eqc_bits'],
}


def build_structs():
    refs_by = collections.defaultdict(list)
    per_ch = collections.OrderedDict((ch['id'], []) for ch in CHAPTERS)
    for ch in CHAPTERS:
        for c in M.chapter_cards[ch['id']]: per_ch[ch['id']].append(card_data(c, refs_by))
    index = []
    for chid, cards in per_ch.items():
        # 阅读顺序：正本优先于副本 -> 重点优先 -> 初学者逻辑顺序 -> 具名类型优先于匿名 -> 源码文件/行号
        prio_map = {name: i for i, name in enumerate(CHAPTER_PRIORITY.get(chid, []))}
        cards.sort(key=lambda o: (
            1 if o.get('copyOf') else 0,
            0 if o.get('key') else 1,
            prio_map.get(o['n'], 999),
            1 if o['n'].startswith('匿名') else 0,
        ))
        for o in cards:
            o['by'] = refs_by.get(o['a'], [])
            index.append([o['a'], o['n'], o['k'], chid, markup.plain(re.sub(r'<[^>]+>', '', o.get('brief', '')))[:80], o.get('zh', ''), o['pending'], o['file']])
        js = 'NCCL.addChapter(%s, %s);\n' % (json.dumps(chid), json.dumps(cards, ensure_ascii=False, separators=(',', ':')))
        open(os.path.join(DATA, 'structs-%s.js' % chid), 'w', encoding='utf-8').write(js)
    chapters = []
    for ch in CHAPTERS:
        cs = M.chapter_cards[ch['id']]
        chapters.append(dict(id=ch['id'], part=ch['part'], title=ch['title'], intro=H(INTRO.get(ch['id'], ''), None),
                             n=len(cs), files=sorted({c['t']['file'] for c in cs})))
    meta = dict(parts=[dict(id=p, title=t) for p, t in PARTS], chapters=chapters, index=index,
                stats=dict(types=len(M.T), cards=len(M.cards), copies=sum(1 for c in M.cards if c.get('copyOf') is not None)))
    open(os.path.join(DATA, 'meta.js'), 'w', encoding='utf-8').write('NCCL.meta = %s;\n' % json.dumps(meta, ensure_ascii=False, separators=(',', ':')))
    pend = sum(x[6] for x in index)
    print('结构体：%d 张卡片，%d 章；尚未解释的成员 %d 个' % (len(index), len(per_ch), pend))


def build_env():
    inv = {e['name']: e for e in json.load(open(os.path.join(lib.TOOLS, 'env_inventory.json'), encoding='utf-8'))}
    MACRO = {'NCCL_CONFIG_UNDEF_INT': 'NCCL_CONFIG_UNDEF_INT（= INT_MIN，表示“未指定”：此时不覆盖，由 NCCL 自己决定）'}
    ORDER = ['debug', 'conffile', 'config', 'init', 'bootstrap_socket', 'ib', 'intranode', 'topo_search', 'tuning', 'launch', 'topo_files', 'proxy', 'plugins', 'cuda', 'gin', 'ras', 'misc', 'profiler_example', 'inspector', 'examples']
    files = sorted(glob.glob(os.path.join(lib.TOOLS, 'env_notes', '*.py')), key=lambda f: (ORDER.index(os.path.basename(f)[:-3]) if os.path.basename(f)[:-3] in ORDER else 99, f))
    groups = []; seen = set()
    for f in files:
        spec = importlib.util.spec_from_file_location('e', f); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        items = []
        for name, n in mod.E.items():
            e = inv.get(name)
            if not e: sys.exit('源码里找不到这个环境变量: %s（%s）' % (name, f))
            seen.add(name)
            if n.get('d'): dflt = n['d']
            elif 'PARAM' in e['kinds']: dflt = MACRO.get(e['default'], e['default']) + '（NCCL_PARAM 宏第三个参数原文）'
            else: dflt = '未设置（代码中无默认值：读不到就走别的分支，见说明）'
            sites = e['sites']
            items.append(dict(n=name, t=n.get('t', ''), d=dflt, file=n.get('file') or (sites[0] + (' 等 %d 处' % len(sites) if len(sites) > 1 else '')),
                              sites=sites, s=n.get('s', ''), x=n.get('x', ''), e=n.get('e', ''),
                              rel=[[r, (M.resolve(r) or {}).get('anchor', '')] for r in n.get('rel', [])]))
        groups.append(dict(id=os.path.basename(f)[:-3], title=mod.MODULE, intro=getattr(mod, 'INTRO', ''), items=items))
    miss = [n for n in inv if n not in seen]
    open(os.path.join(DATA, 'env.js'), 'w', encoding='utf-8').write('NCCL.env = %s;\n' % json.dumps(groups, ensure_ascii=False, separators=(',', ':')))
    print('环境变量：%d 组，%d 个；源码里有但没解释的：%s' % (len(groups), len(seen), miss or '无'))


def build_consts():
    spec = importlib.util.spec_from_file_location('consts', os.path.join(lib.TOOLS, 'consts.py')); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    # 到源码里复核宏的值
    defs = {}
    for f in glob.glob(os.path.join(lib.REPO, 'src', '**', '*.h'), recursive=True):
        for i, l in enumerate(open(f, encoding='utf-8', errors='replace'), 1):
            m = re.match(r'\s*#\s*define\s+(\w+)\s+(.+?)\s*(//.*|/\*.*)?$', l)
            if m: defs.setdefault(m.group(1), (m.group(2), os.path.relpath(f, lib.REPO) + ':%d' % i))
    rows = []; bad = []
    for r in mod.ROWS:
        if 'g' in r: rows.append(r); continue
        d = defs.get(r['name'])
        rr = dict(r, note=markup.to_html(r['note'], lambda t: link_target(t, None)) if '<' not in r['note'] else r['note'])
        if d:
            rr['src'] = d[1]; rr['raw'] = d[0]
            if re.sub(r'[()\s]', '', d[0]) != re.sub(r'[()\s]', '', r['value']): rr['rawdiff'] = 1
        else:
            # 一行里写了几个宏（如 “A / B / C”）或枚举值：逐个到源码里找，至少找到一个即可
            toks = [w for w in re.findall(r'[A-Za-z_]\w*', r['name']) if w.isupper() or w.startswith('nccl')]
            found = [w for w in toks if w in defs or w in M.by_name or any(w == k for k in defs)]
            if not found and not any(re.search(r'\b%s\b' % re.escape(w), open(os.path.join(lib.REPO, 'src/include/device.h')).read()) for w in toks): bad.append(r['name'])
        rows.append(rr)
    open(os.path.join(DATA, 'consts.js'), 'w', encoding='utf-8').write('NCCL.consts = %s;\n' % json.dumps(dict(brief=mod.BRIEF, analogy=mod.ANALOGY, rows=rows), ensure_ascii=False, separators=(',', ':')))
    print('常量表：%d 个；源码里没找到 #define 的：%s' % (sum(1 for r in rows if 'name' in r), bad or '无'))


if __name__ == '__main__':
    build_structs(); build_env(); build_consts()
