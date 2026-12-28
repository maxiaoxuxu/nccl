#!/usr/bin/env python3
"""提取源码里所有读取环境变量的位置 → env_inventory.json
读取方式有四种（脚本全部覆盖）：
  PARAM  : NCCL_PARAM(函数名, "后半段", 默认值)  → 环境变量 NCCL_<后半段>，默认值写在宏的第三个参数
  GETENV : ncclGetEnv("NCCL_xxx") / getenv("xxx") → 直接按名字读取（字符串类）
  DECL   : 其他形式的字符串字面量里出现 NCCL_ 开头的名字（可能是通过别的封装读取，或只是日志/文档里提到）→ 单独列出，逐个人工确认
用法：python3 _tools/extract_env.py（默认分析本仓库源码）"""
import os, sys, re, json, subprocess, collections
BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('NCCL_SRC') or os.path.abspath(os.path.join(BASE, '..', '..', '..', '..'))   # 默认就是本仓库
EXTS = ('.h', '.hpp', '.cc', '.cpp', '.cu', '.cuh', '.c', '.h.in')

def strip_comments(text):
    out = []; i = 0; n = len(text); line_has = True
    res = []
    # 保留换行以保持行号；去掉 /* */ 和 // 注释，但保留字符串
    pat = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|/\*.*?\*/|//[^\n]*', re.S)
    def rep(m):
        s = m.group(0)
        if s.startswith('/*'): return '\n' * s.count('\n')
        if s.startswith('//'): return ''
        return s
    return pat.sub(rep, text)

files = [f for f in subprocess.check_output(['git', '-C', ROOT, 'ls-files'], text=True).split('\n') if f.endswith(EXTS)]
third = ('nvtx3', 'doca-gpunetio')
param = []; getenv = []; mention = collections.defaultdict(list)
P_PARAM = re.compile(r'\bNCCL_PARAM\s*\(\s*(\w+)\s*,\s*"([^"]+)"\s*,\s*([^;]*?)\)\s*;')
P_GET = re.compile(r'\b(ncclGetEnv|getenv|secure_getenv|ncclEnvPluginGetEnv)\s*\(\s*"([^"]+)"')
P_STR = re.compile(r'"(NCCL_[A-Z0-9_]+)"')
for f in files:
    if any(t in f for t in third): continue
    raw = open(os.path.join(ROOT, f), encoding='utf-8', errors='replace').read()
    txt = strip_comments(raw)
    lines_start = [0]
    for m in re.finditer('\n', txt): lines_start.append(m.end())
    def lineno(pos):
        import bisect
        return bisect.bisect_right(lines_start, pos)
    # NCCL_PARAM(函数名, "后半段", 默认值)：用括号配对解析（有的定义末尾没有分号，正则容易把下一行吞进来）
    for m in re.finditer(r'\bNCCL_PARAM\s*\(', txt):
        i = m.end(); depth = 1; j = i; instr = False
        while j < len(txt) and depth > 0:
            ch = txt[j]
            if ch == '"' : instr = not instr
            elif not instr:
                if ch == '(': depth += 1
                elif ch == ')': depth -= 1
            j += 1
        inner = txt[i:j - 1]
        mm = re.match(r'\s*(\w+)\s*,\s*"([^"]+)"\s*,\s*(.*)$', inner, re.S)
        if not mm: continue
        param.append({'env': 'NCCL_' + mm.group(2), 'cname': mm.group(1), 'default': re.sub(r'\s+', ' ', mm.group(3)).strip(), 'file': f, 'line': lineno(m.start())})
    for m in P_GET.finditer(txt):
        getenv.append({'env': m.group(2), 'via': m.group(1), 'file': f, 'line': lineno(m.start())})
    for m in P_STR.finditer(txt):
        mention[m.group(1)].append({'file': f, 'line': lineno(m.start())})

# 合并
envs = {}
def ent(name):
    return envs.setdefault(name, {'name': name, 'kinds': [], 'default': '', 'cname': '', 'sites': [], 'other': False})
for p in param:
    e = ent(p['env']); e['kinds'].append('PARAM'); e['default'] = p['default']; e['cname'] = p['cname']; e['sites'].append('%s:%d' % (p['file'], p['line']))
for g in getenv:
    e = ent(g['env']); e['kinds'].append('GETENV'); e['sites'].append('%s:%d' % (g['file'], g['line']))
    if not g['env'].startswith('NCCL_'): e['other'] = True
# 仅在字符串里出现、却没被上面两种方式捕获的 NCCL_ 名字：先放入 DECL，供人工确认
decl_only = {k: v for k, v in mention.items() if k not in envs}
for k, v in decl_only.items():
    e = ent(k); e['kinds'].append('MENTION'); e['sites'] = ['%s:%d' % (s['file'], s['line']) for s in v[:3]]
for e in envs.values():
    e['kinds'] = sorted(set(e['kinds'])); e['sites'] = e['sites'][:6]
    e['module'] = (e['sites'][0].split(':')[0].replace('src/', '').split('/')[0] if e['sites'] else '')
out = sorted(envs.values(), key=lambda e: e['name'])
json.dump(out, open(os.path.join(BASE, 'env_inventory.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
c = collections.Counter(tuple(e['kinds']) for e in out)
print('环境变量总数:', len(out))
for k, v in c.most_common(): print('  ', v, '/'.join(k))
print('其中非 NCCL_ 前缀（系统/CUDA/其它库的变量）:', sum(1 for e in out if not e['name'].startswith('NCCL_')))
print('NCCL_ 开头:', sum(1 for e in out if e['name'].startswith('NCCL_')))
