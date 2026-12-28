#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查解释写得全不全、格式对不对。
用法：
  python3 _tools/check.py                 # 所有批次的进度总表
  python3 _tools/check.py b05_device_shared   # 某个批次的详细问题清单（缺哪些键、名字对不上、链接失效…）
退出码：指定批次且有问题时为 1。"""
import os, re, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib
import markup

M = lib.Model()
N, COMMON, BATCH_OF, INTRO = lib.load_notes()
B = lib.load_batches()
R = lib.Resolver(M, N, COMMON, BATCH_OF)
for b, info in B.items():
    for tid in info['tids']: R.batch_of_card.setdefault(tid, b)

CARD_FIELDS = {'expect', 'zh', 'brief', 'what', 'life', 'analogy', 'example', 'key', 'sections', 'm', 'inherit', 'see'}
REQUIRED = ('brief', 'what')


def check_text(where, s, problems):
    if not isinstance(s, str): problems.append('%s：应当是字符串' % where); return
    for tgt in markup.links(s):
        if tgt.startswith('env:'): continue
        name = tgt.split('|')[0].split('.')[0] if '::' not in tgt else tgt.split('|')[0].rsplit('.', 1)[0]
        if not M.by_name.get(name): problems.append('%s：链接 [[%s]] 找不到对应的类型' % (where, tgt))
    if re.search(r'<(?!br>|/?b>|/?code>)', s): problems.append('%s：请不要写 HTML 标签，用 **粗体**、`代码`、[[类型名]]' % where)


def check_batch(name):
    info = B[name]; problems = []; todo = 0; total = 0
    for tid in info['tids']:
        c = M.card_of[tid]
        ks = M.keys_of(c)
        d = N.get(tid)
        if c.get('copyOf') is not None and not d:
            continue                       # 副本自动继承
        if not d:
            problems.append('[%d] %s：还没写' % (tid, c['qname'])); todo += len(ks); total += len(ks); continue
        exp = d.get('expect')
        if exp not in (c['qname'], c['name'], c['t']['name'], c['t'].get('typedefName')):
            problems.append('[%d] expect=%r 与源码名字 %r 不一致（tid 写错了？）' % (tid, exp, c['qname']))
        for k in REQUIRED:
            if not d.get(k): problems.append('[%d] %s：缺少 %s' % (tid, c['qname'], k))
        for k in d:
            if k not in CARD_FIELDS: problems.append('[%d] %s：未知字段 %r' % (tid, c['qname'], k))
        for k in ('brief', 'what', 'life', 'analogy', 'example'):
            if d.get(k): check_text('[%d] %s.%s' % (tid, c['qname'], k), d[k], problems)
        for k in d.get('sections', {}):
            if k not in ks: problems.append('[%d] %s：sections 里的 %r 不是成员键' % (tid, c['qname'], k))
        for k, v in d.get('m', {}).items():
            if k not in ks: problems.append('[%d] %s：m 里多写了 %r（不是这个类型的成员键；可用的键见 dossier.py --keys）' % (tid, c['qname'], k))
            else: check_text('[%d] %s.m[%s]' % (tid, c['qname'], k), v, problems)
        miss = [k for k in ks if not R.note(c, k)[0]]
        total += len(ks); todo += len(miss)
        if miss: problems.append('[%d] %s：还缺 %d 个成员解释：%s' % (tid, c['qname'], len(miss), ', '.join(miss[:30]) + (' …' if len(miss) > 30 else '')))
    for ch in info.get('intro_for', []):
        if ch not in INTRO: problems.append('章节 %s 的导读 CHAPTER_INTRO[%r] 还没写' % (ch, ch))
        else: check_text('CHAPTER_INTRO[%s]' % ch, INTRO[ch], problems)
    return problems, todo, total


if __name__ == '__main__':
    if len(sys.argv) > 1:
        name = sys.argv[1]
        if name not in B: sys.exit('没有这个批次：%s（可选：%s）' % (name, ', '.join(B)))
        problems, todo, total = check_batch(name)
        for p in problems: print(' -', p)
        print('%s：键 %d 个，已解释 %d，缺 %d；问题 %d 条' % (name, total, total - todo, todo, len(problems)))
        sys.exit(1 if problems else 0)
    allk = alld = 0
    print('%-24s %6s %6s %6s  %s' % ('批次', '类型', '键', '已写', '状态'))
    for name, info in B.items():
        problems, todo, total = check_batch(name)
        written = sum(1 for t in info['tids'] if t in N)
        st = '✅ 完成' if not problems else ('⬜ 未开始' if written == 0 else '🟡 进行中（%d 条问题）' % len(problems))
        print('%-24s %6d %6d %6d  %s' % (name, len(info['tids']), total, total - todo, st))
        allk += total; alld += total - todo
    print('合计：键 %d，已解释 %d（%.1f%%）' % (allk, alld, 100.0 * alld / max(allk, 1)))
