# -*- coding: utf-8 -*-
"""公共库：把 extract_types.py 提取出的类型（.cache/types.json）整理成“卡片”。

概念：
  卡片(card)  = 一个有名字的类型（struct / class / union / enum），或者没有名字也没有外层类型的匿名类型。
                外层类型里的匿名 struct/union 不单独成卡，而是“内联”到外层卡片里显示。
  行(row)     = 卡片表格的一行，对应一个成员（字段 / 枚举值 / 成员函数 / 静态成员 / 类型别名 / 嵌套类型）。
  键(key)     = 写解释时用的成员名：字段去掉数组下标和位域，匿名 struct 字段里的成员用 “外层字段名.成员名”。
"""
import os, re, json, sys, glob, importlib.util, collections

TOOLS = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(TOOLS)                                   # docs/zh_CN/03_Structs_and_Env
REPO = os.path.abspath(os.path.join(SITE, '..', '..', '..'))   # 仓库根目录
CACHE = os.path.join(TOOLS, '.cache')
TYPES_JSON = os.path.join(CACHE, 'types.json')
NOTES_DIR = os.path.join(TOOLS, 'notes')

sys.path.insert(0, TOOLS)
from chapters import CHAPTERS, PARTS, OVERRIDES  # noqa: E402


def load_types():
    if not os.path.exists(TYPES_JSON):
        sys.exit('缺少 %s，请先运行：python3 _tools/extract_types.py' % TYPES_JSON)
    return json.load(open(TYPES_JSON, encoding='utf-8'))


THIRD = ('nvtx3', 'doca-gpunetio', 'ibvcore.h')

_SRC = {}


def src_lines(f):
    if f not in _SRC:
        _SRC[f] = open(os.path.join(REPO, f), encoding='utf-8', errors='replace').read().split('\n')
    return _SRC[f]


_FUNC_MAP = {}


def enclosing_function(f, line):
    """粗略找出某一行所在的函数名（定义在函数体内部的局部类型用）。按花括号深度扫描。"""
    if f not in _FUNC_MAP:
        text = '\n'.join(src_lines(f))
        text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text, flags=re.S)
        text = re.sub(r'//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', '""', text)
        spans = []  # (startline, endline, header)
        depth = 0; stack = []; ln = 1; hdr_start = 0
        i = 0; n = len(text)
        while i < n:
            ch = text[i]
            if ch == '\n': ln += 1
            elif ch == '{':
                header = text[hdr_start:i]
                stack.append((ln, header))
                hdr_start = i + 1
            elif ch == '}':
                if stack:
                    s, header = stack.pop()
                    spans.append((s, ln, header, len(stack)))
                hdr_start = i + 1
            elif ch == ';':
                hdr_start = i + 1
            i += 1
        _FUNC_MAP[f] = spans
    best = None
    for s, e, header, d in _FUNC_MAP[f]:
        if s < line <= e or (s == line and False):
            h = ' '.join(header.split())
            m = re.search(r'([~\w:]+)\s*\([^()]*(?:\([^()]*\)[^()]*)*\)\s*(const)?\s*(noexcept)?\s*(->[^{]*)?$', h)
            if m and not re.match(r'(if|for|while|switch|catch|sizeof|return)$', m.group(1)):
                if best is None or s > best[0]: best = (s, m.group(1))
    return best[1] if best else None


def is_third_party(f):
    return any(x in f for x in THIRD)


def disp_name(t):
    return t['name'] or t.get('typedefName')


def base_key(nm):
    """字段名 -> 键：去掉数组维度和位域"""
    return re.sub(r'\[.*', '', nm).split(':')[0].strip()


def method_key(text):
    s = re.sub(r'\b(template\s*<[^{;]*?>)', '', text)
    m = re.search(r'(operator\s*[^\s(]+|~?\w+)\s*\(', s)
    return m.group(1).replace(' ', '') if m else text[:20]


def alias_key(text):
    m = re.match(r'\s*using\s+(\w+)\s*=', text)
    if m: return m.group(1)
    m = re.search(r'(\w+)\s*(\[[^\]]*\])?\s*;\s*$', text)
    if m: return m.group(1)
    return text[:20]


class Model:
    def __init__(self):
        self.T = load_types()
        self.BY = {t['id']: t for t in self.T}
        self._build_cards()
        self._assign_chapters()
        self._anchors()
        self._copies()

    # ---------- 卡片 ----------
    def _build_cards(self):
        inlined = set()
        for t in self.T:
            for m in t['members']:
                if m['mk'] == 'field' and m.get('anonTypeRef') is not None: inlined.add(m['anonTypeRef'])
                if m['mk'] == 'nested' and not m.get('name'): inlined.add(m['type_ref'])
        self.cards = []
        self.card_of = {}
        for t in self.T:
            named = bool(disp_name(t))
            if not named and t['id'] in inlined: continue
            c = {'tid': t['id'], 't': t}
            nm = disp_name(t)
            if nm and t['parent'] and t['parent'] not in ('(anonymous)',) and not t['parent'].endswith('()'):
                c['qname'] = t['parent'] + '::' + nm
            elif nm:
                c['qname'] = nm
            else:
                first = next((m['name'] for m in t['members'] if m.get('name')), '')
                c['qname'] = '匿名%s@%s:%d' % ({'struct': '结构体', 'union': '联合体', 'enum': '枚举', 'class': '类'}[t['kind']], os.path.basename(t['file']), t['line'])
                c['anon_first'] = first
            fn = enclosing_function(t['file'], t['line'])
            if fn: c['in_func'] = fn
            c['name'] = nm or c['qname']
            c['rows'] = self.rows_of(t)
            self.cards.append(c)
            self.card_of[t['id']] = c

    def rows_of(self, t, prefix=''):
        """把成员展开成行。每行: dict(mk, type, show, key, line, doc, nested_tid)"""
        rows = []
        for m in t['members']:
            mk = m['mk']
            doc = ' '.join(x for x in [(m.get('doc') or '').strip(), (m.get('trail') or '').strip()] if x)
            if mk in ('field', 'static'):
                nm = m['name']
                key = prefix + base_key(nm)
                show = nm + (':' + m['bits'] if m.get('bits') else '') + (' = ' + m['init'] if m.get('init') else '')
                ty = m['type']
                if m.get('funcptr'): ty = ty + '（函数指针）' if '(' not in ty else ty
                rows.append(dict(mk=mk, type=ty, show=show, key=key, line=m['line'], doc=doc))
                if m.get('anonTypeRef') is not None:
                    nt = self.BY[m['anonTypeRef']]
                    rows.append(dict(mk='group', show='%s 的内部成员（匿名 %s）' % (key, nt['kind']), key=None, line=m['line']))
                    rows += self.rows_of(nt, key + '.')
                    rows.append(dict(mk='endgroup', key=None))
            elif mk == 'nested':
                nt = self.BY[m['type_ref']]
                if m.get('name'):
                    rows.append(dict(mk='nested', type=nt['kind'], show=m['name'], key=None, line=m['line'], doc=doc, nested_tid=nt['id']))
                elif not m.get('declarators'):
                    tip = '；union 的各成员共用同一块内存，同一时刻只有一个有意义' if nt['kind'] == 'union' else ''
                    rows.append(dict(mk='group', show='匿名 %s：下面这些成员直接算作外层的成员%s' % (nt['kind'], tip), key=None, line=m['line']))
                    rows += self.rows_of(nt, prefix)
                    rows.append(dict(mk='endgroup', key=None))
            elif mk == 'enumerator':
                rows.append(dict(mk=mk, type='', show=m['name'] + (' = ' + m['value'] if m.get('value') else ''), key=prefix + m['name'], line=m['line'], doc=doc))
            elif mk == 'method':
                rows.append(dict(mk=mk, type='成员函数', show=m['text'][:160], key=prefix + method_key(m['text']), line=m['line'], doc=doc))
            elif mk == 'alias':
                rows.append(dict(mk=mk, type='类型别名', show=m['text'][:160], key=prefix + alias_key(m['text']), line=m['line'], doc=doc))
        return rows

    def keys_of(self, c):
        seen = []
        for r in c['rows']:
            if r.get('key') and r['key'] not in seen: seen.append(r['key'])
        return seen

    # ---------- 章节 ----------
    def _assign_chapters(self):
        self.chapter_cards = collections.OrderedDict((ch['id'], []) for ch in CHAPTERS)
        for c in self.cards:
            t = c['t']
            chid = OVERRIDES.get(c['qname']) or OVERRIDES.get('%s:%s' % (t['file'], c['qname']))
            if not chid:
                for ch in CHAPTERS:
                    if any(re.search(p, t['file']) for p in ch['files']):
                        chid = ch['id']; break
            if not chid: raise SystemExit('没有章节收留: %s %s' % (t['file'], c['qname']))
            c['chapter'] = chid
            self.chapter_cards[chid].append(c)
        for chid, lst in self.chapter_cards.items():
            lst.sort(key=lambda c: (c['t']['file'], c['t']['line']))

    # ---------- 锚点与名字解析 ----------
    def _anchors(self):
        cnt = collections.Counter(c['qname'] for c in self.cards)
        used = set()
        for c in self.cards:
            base = re.sub(r'[^0-9A-Za-z_]+', '_', c['qname']).strip('_')
            if not re.match(r'^[A-Za-z]', base): base = 'T_' + base
            a = base
            if cnt[c['qname']] > 1 or a in used:
                stem = re.sub(r'[^0-9A-Za-z]+', '_', c['t']['file'].replace('src/include/', '').replace('src/', '').rsplit('.', 1)[0])
                a = base + '__' + stem
                if a in used: a = a + '_' + str(c['tid'])
            used.add(a)
            c['anchor'] = a
        self.by_name = collections.defaultdict(list)
        for c in self.cards:
            nm = c['t']['name']; td = c['t'].get('typedefName')
            for n in {nm, td, c['qname']}:
                if n: self.by_name[n].append(c)
            if nm and '<' in nm: self.by_name[nm.split('<')[0]].append(c)

    def resolve(self, word, ctx=None):
        """把类型名解析为卡片；有重名时优先：同文件 > 同目录 > src/include 非插件 > src/ > 其他；副本排后"""
        lst = self.by_name.get(word)
        if not lst: return None
        if len(lst) == 1: return lst[0]
        f = ctx['t']['file'] if ctx else ''
        d = os.path.dirname(f)
        def score(c):
            cf = c['t']['file']
            return (0 if cf == f else 1 if os.path.dirname(cf) == d else 2 if cf.startswith('src/') else 3,
                    1 if c.get('copyOf') else 0, '<' in (c['t']['name'] or ''), c['tid'])
        return sorted(lst, key=score)[0]

    # ---------- 副本识别 ----------
    def _copies(self):
        def sig(c):
            return tuple((r['mk'], r.get('type'), r.get('show')) for r in c['rows'])
        groups = collections.defaultdict(list)
        for c in self.cards:
            if c['t']['name'] or c['t'].get('typedefName'):
                groups[(c['qname'], sig(c))].append(c)
        def pref(c):
            f = c['t']['file']
            return (0 if f.startswith('src/') else 1, f, c['t']['line'])
        for g in groups.values():
            if len(g) < 2: continue
            g.sort(key=pref)
            for c in g[1:]: c['copyOf'] = g[0]['tid']
            g[0].setdefault('copies', []).extend(x['tid'] for x in g[1:])


# ---------------- 解释文字（notes） ----------------
AUTO_RESERVED = re.compile(r'^(reserved|rsvd|__reserved|pad|padding)(_?at_?[0-9a-fx]+|_?\d+|_[0-9a-fx]+)?(\[.*\])?$', re.I)


def load_notes():
    """读取 notes/*.py，返回 (N: tid->dict, COMMON: batch->dict, BATCH_OF: tid->batch, chapter_intro)"""
    N, COMMON, BATCH_OF, INTRO = {}, {}, {}, {}
    for f in sorted(glob.glob(os.path.join(NOTES_DIR, '*.py'))):
        name = os.path.basename(f)[:-3]
        if name.startswith('_'): continue
        spec = importlib.util.spec_from_file_location('notes_' + name, f)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception as e:
            print('!! 读取 %s 失败: %s' % (f, e)); raise
        for tid, d in getattr(mod, 'N', {}).items():
            if tid in N: print('!! 类型 %s 在 %s 和 %s 中都写了，用后者' % (tid, BATCH_OF[tid], name))
            N[tid] = d; BATCH_OF[tid] = name
        COMMON[name] = getattr(mod, 'COMMON', {})
        for k, v in getattr(mod, 'CHAPTER_INTRO', {}).items(): INTRO[k] = v
    return N, COMMON, BATCH_OF, INTRO


class Resolver:
    """给定 (卡片, 键) 找到解释文字；返回 (文字, 来源说明) 或 (None, None)"""
    def __init__(self, model, N, COMMON, BATCH_OF):
        self.M, self.N, self.COMMON, self.BATCH_OF = model, N, COMMON, BATCH_OF
        self.batch_of_card = dict(BATCH_OF)

    def note(self, c, key, depth=0):
        tid = c['tid']
        d = self.N.get(tid)
        if d:
            m = d.get('m', {})
            if key in m and m[key]: return m[key], None
            for it in d.get('inherit', []):
                c2 = self.M.card_of.get(it)
                if c2 and depth < 4 and key in self.M.keys_of(c2):
                    txt, _ = self.note(c2, key, depth + 1)
                    if txt: return txt, c2
            b = self.BATCH_OF.get(tid)
            if b and key in self.COMMON.get(b, {}): return self.COMMON[b][key], 'common'
        # 副本：用正本的
        if c.get('copyOf') is not None and depth < 4:
            c2 = self.M.card_of[c['copyOf']]
            txt, _ = self.note(c2, key, depth + 1)
            if txt: return txt, c2
        # 未写卡片但所属 batch 有 COMMON（由 batches.json 指定）
        b = self.batch_of_card.get(tid)
        if b and key in self.COMMON.get(b, {}): return self.COMMON[b][key], 'common'
        # 同名类型、同名同类型成员
        if depth == 0:
            myrow = next((r for r in c['rows'] if r.get('key') == key), None)
            for c2 in self.M.by_name.get(c['qname'], []):
                if c2 is c: continue
                r2 = next((r for r in c2['rows'] if r.get('key') == key), None)
                if r2 and myrow and r2.get('type') == myrow.get('type'):
                    txt, _ = self.note(c2, key, depth + 1)
                    if txt: return txt, c2
        # 保留位
        last = key.split('.')[-1]
        if AUTO_RESERVED.match(last) and (is_third_party(c['t']['file']) or last.lower().startswith(('reserved', 'pad'))):
            return '**保留位 / 填充位**：按硬件或二进制接口（ABI）规定占住这几个比特/字节的位置，让后面的字段落在约定的偏移上；软件不读也不写它（通常要求写 0）。名字里的数字一般是它在结构里的起始比特偏移（十六进制）。', 'auto'
        return None, None


def load_batches():
    p = os.path.join(TOOLS, 'batches.json')
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
