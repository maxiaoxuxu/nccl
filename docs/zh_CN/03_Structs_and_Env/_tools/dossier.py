#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""写解释时的取证工具：打印类型的源码原文、需要解释的键、成员在源码中的使用位置。
用法：
  python3 _tools/dossier.py --batch b05_device        # 打印某个批次的全部卡片
  python3 _tools/dossier.py 547 548                   # 按类型 id 打印
  python3 _tools/dossier.py --name ncclRing           # 按名字打印
  加 --no-usage 不打印使用位置；加 --keys 只打印需要解释的键
"""
import os, re, sys, subprocess, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib

M = lib.Model()
N, COMMON, BATCH_OF, _ = lib.load_notes()
R = lib.Resolver(M, N, COMMON, BATCH_OF)
B = lib.load_batches()
for b, info in B.items():
    for tid in info['tids']: R.batch_of_card.setdefault(tid, b)

_files = None
def code_files():
    global _files
    if _files is None:
        out = subprocess.check_output(['git', '-C', lib.REPO, 'ls-files'], text=True).split('\n')
        _files = [f for f in out if f.endswith(('.h', '.hpp', '.cc', '.cpp', '.cu', '.cuh', '.c', '.h.in')) and not f.startswith('docs/')]
    return _files

_words = None
def word_index():
    global _words
    if _words is None:
        _words = collections.defaultdict(set)
        for f in code_files():
            for w in set(re.findall(r'[A-Za-z_]\w*', '\n'.join(lib.src_lines(f)))): _words[w].add(f)
    return _words

def usage(c, key, limit=4):
    nm = key.split('.')[-1]
    if len(nm) < 2: return []
    pat = re.compile(r'(?:\.|->)\s*' + re.escape(nm) + r'\b')
    own = c['t']['file']
    idx = word_index()
    names = [n for n in {c['t']['name'], c['t'].get('typedefName')} if n]
    cand = set()
    for n in names: cand |= idx.get(n.split('<')[0], set())
    cand &= idx.get(nm, set())
    cand = sorted(cand, key=lambda f: (f != own, f))
    out = []
    for f in cand:
        for i, l in enumerate(lib.src_lines(f), 1):
            s = l.strip()
            if pat.search(l) and not s.startswith(('//', '*', '/*')):
                out.append('%s:%d: %s' % (f, i, re.sub(r'\s+', ' ', s)[:130]))
                if len(out) >= limit: return out
    return out

def show(c, with_usage=True, keys_only=False):
    t = c['t']
    o = []
    o.append('=' * 100)
    o.append('[tid %d] %s %s   （章节 %s，锚点 #%s）' % (c['tid'], t['kind'], c['qname'], c['chapter'], c['anchor']))
    extra = []
    if t.get('typedefName') and t['name']: extra.append('typedef 别名 ' + t['typedefName'])
    if t.get('template'): extra.append('模板 ' + t['template'])
    if c.get('in_func'): extra.append('定义在函数 %s() 内部' % c['in_func'])
    cond = [x for x in t.get('cond') or [] if not re.match(r'^!defined\(\w+_H_?\w*\)$', x)]
    if cond: extra.append('条件编译 ' + ' && '.join(cond))
    if c.get('copyOf') is not None: extra.append('是 tid %d 的完全相同副本（自动继承解释，不用写）' % c['copyOf'])
    o.append('定义：%s:%d-%d   %s' % (t['file'], t['line'], t['endLine'], '；'.join(extra)))
    if not keys_only:
        lines = lib.src_lines(t['file'])
        s = max(1, t['line'] - 6); e = min(len(lines), t['endLine'])
        cut = e - s > 260
        rng = list(range(s, e + 1)) if not cut else list(range(s, s + 200)) + list(range(e - 40, e + 1))
        o.append('---- 源码原文 ----')
        prev = None
        for i in rng:
            if prev and i != prev + 1: o.append('      ...（中间省略，自己打开文件看）')
            o.append('%5d| %s' % (i, lines[i - 1]))
            prev = i
    o.append('---- 需要解释的键（写在 N[%d][\'m\'] 里）----' % c['tid'])
    for r in c['rows']:
        if r['mk'] == 'group': o.append('   〔分组〕' + r['show']); continue
        if r['mk'] == 'endgroup': continue
        if r['mk'] == 'nested': o.append('   〔嵌套类型 %s %s → 另有自己的卡片 tid %d，不用在这里写〕' % (r['type'], r['show'], r['nested_tid'])); continue
        txt, src = R.note(c, r['key'])
        st = '' if not txt else ('  ✓已写' if src is None else '  ✓自动继承' if src not in ('auto', 'common') else '  ✓' + src)
        o.append('   %-28s | %-34s | %s%s' % (r['key'], (r.get('type') or '')[:34], r['show'][:70], st))
        if r.get('doc') and not keys_only: o.append('        源码注释: ' + r['doc'][:300].replace('\n', ' '))
        if with_usage and not keys_only and r['mk'] in ('field', 'static') and not txt:
            for u in usage(c, r['key']): o.append('        ↳ ' + u)
    return '\n'.join(o)

if __name__ == '__main__':
    args = sys.argv[1:]
    wu = '--no-usage' not in args; ko = '--keys' in args
    cards = []
    if '--batch' in args:
        b = args[args.index('--batch') + 1]
        cards = [M.card_of[t] for t in B[b]['tids']]
    elif '--name' in args:
        n = args[args.index('--name') + 1]
        cards = M.by_name.get(n, [])
    else:
        cards = [M.card_of[int(a)] for a in args if a.isdigit()]
    for c in cards: print(show(c, wu, ko)); print()
