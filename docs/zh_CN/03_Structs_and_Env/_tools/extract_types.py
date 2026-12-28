#!/usr/bin/env python3
"""Exhaustive extractor of struct/union/enum/class definitions from a C/C++/CUDA source tree.
Independent of the preprocessor: every #if/#else branch is scanned (the active #if conditions are recorded
on each definition).  Output: JSON list of type records with ordered members, comments and line numbers."""
import re, json, os, sys, subprocess
BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(BASE, '..', '..', '..', '..'))   # 本目录位于 <仓库>/docs/zh_CN/03_Structs_and_Env/_tools
ROOT = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('NCCL_SRC', REPO)
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(BASE, '.cache', 'types.json')
os.makedirs(os.path.dirname(OUT), exist_ok=True)
EXTS = ('.h', '.hpp', '.cc', '.cpp', '.cu', '.cuh', '.c')

TOK = re.compile(r'''
   (?P<id>[A-Za-z_]\w*)
 | (?P<num>0[xX][0-9a-fA-F]+[uUlLzZ]*|\d[\w.]*(?:[eE][+-]?\d+)?)
 | (?P<str>"(?:\\.|[^"\\\n])*")
 | (?P<chr>'(?:\\.|[^'\\\n])*')
 | (?P<p2>::|->|<<|&&|\|\||==|!=|<=|>=)
 | (?P<p>[^\sA-Za-z_0-9])
''', re.X)

def lex(text):
    """returns tokens, comments, conds, macros, brace-match dict"""
    toks, comments, conds = [], [], [()]
    macros = []
    bstack = []; match = {}; frames = []; twin = {}
    cond_stack = []           # list of (cond-string, negated-list) frames
    cur_cond = 0
    cond_ids = {(): 0}
    n = len(text); i = 0; line = 1; line_start = True; last_code_line = 0
    def cid():
        key = tuple(c for frame in cond_stack for c in frame)
        if key not in cond_ids:
            cond_ids[key] = len(conds); conds.append(key)
        return cond_ids[key]
    while i < n:
        c = text[i]
        if c == '\n':
            line += 1; i += 1; line_start = True; continue
        if c in ' \t\r':
            i += 1; continue
        if text.startswith('/*', i):
            j = text.find('*/', i + 2); j = n if j < 0 else j + 2
            body = text[i:j]
            comments.append({'s': line, 'e': line + body.count('\n'), 't': body, 'trail': last_code_line == line})
            line += body.count('\n'); i = j; continue
        if text.startswith('//', i):
            j = text.find('\n', i); j = n if j < 0 else j
            comments.append({'s': line, 'e': line, 't': text[i:j], 'trail': last_code_line == line})
            i = j; continue
        if c == '#' and line_start:
            j = i
            while True:                        # logical line with continuations
                k = text.find('\n', j)
                if k < 0: k = n; break
                if text[k - 1] == '\\': j = k + 1; line += 1; continue
                break
            rawdir = text[i + 1:k]
            md = re.match(r'\s*define\s+(\w+)', rawdir)
            if md and re.search(r'\b(struct|union|enum|class)\b[^;]*\{', rawdir):
                macros.append({'name': md.group(1), 'line': line - rawdir.count('\n'), 'text': rawdir[md.end():].replace('\\\n', '\n')})
            d = re.sub(r'\s+', ' ', re.sub(r'/\*.*?\*/|//.*', '', rawdir, flags=re.S)).strip()
            m = re.match(r'(ifdef|ifndef|if|elif|else|endif)\b\s*(.*)', d)
            if m:
                kw, arg = m.groups()
                if kw in ('if', 'ifdef', 'ifndef'): frames.append({'snap': list(bstack), 'ends': []})
                if kw == 'if': cond_stack.append([arg])
                elif kw == 'ifdef': cond_stack.append(['defined(%s)' % arg])
                elif kw == 'ifndef': cond_stack.append(['!defined(%s)' % arg])
                elif kw == 'elif' and cond_stack:
                    cond_stack[-1] = [x if x.startswith('!(') else '!(%s)' % x for x in cond_stack[-1]] + [arg]
                elif kw == 'else' and cond_stack:
                    cond_stack[-1] = ['!(%s)' % x for x in cond_stack[-1]]
                elif kw == 'endif' and cond_stack: cond_stack.pop()
                if kw in ('elif', 'else') and frames:
                    fr = frames[-1]; snap = fr['snap']
                    if bstack[:len(snap)] == snap:                       # previous branch left extra open braces: they close later together with the else-branch ones
                        for r, tk in enumerate(bstack[len(snap):]): twin[len(snap) + r] = tk
                    bstack[:] = list(snap)
                if kw == 'endif':
                    if frames: frames.pop()
                    twin.clear()
            i = k; continue
        line_start = False
        m = TOK.match(text, i)
        if not m: i += 1; continue
        kind = m.lastgroup; tx = m.group()
        if kind == 'p' and tx == '{': bstack.append(len(toks))
        elif kind == 'p' and tx == '}' and bstack:
            pos = len(bstack) - 1; o = bstack.pop(); match[o] = len(toks)
            if pos in twin: match[twin.pop(pos)] = len(toks)
        toks.append((kind, tx, line, cid(), i, m.end()))
        last_code_line = line
        i = m.end()
    return toks, comments, conds, macros, match

KW = ('struct', 'union', 'enum', 'class')
SPEC_SKIP = {'public', 'private', 'protected'}

def match_close(toks, i, o, c):
    d = 0
    for j in range(i, len(toks)):
        t = toks[j][1]
        if t == o and toks[j][0] in ('p', 'p2'): d += 1
        elif t == c and toks[j][0] in ('p', 'p2'):
            d -= 1
            if d == 0: return j
    return len(toks) - 1

def join(toks):
    out = ''
    prev = None
    for tk in toks:
        t = tk[1]
        if prev is not None:
            if (prev[-1].isalnum() or prev[-1] in '_') and (t[0].isalnum() or t[0] in '_'): out += ' '
            elif prev == ',' : out += ' '
            elif prev in ('*', '&') and (t[0].isalnum() or t[0] == '_') : out += ' '
            elif t == '=' or prev == '=': out += ' '
        out += t; prev = t
    return out

class Ctx:
    def __init__(self, path, toks, comments, conds, match=None):
        self.path = path; self.toks = toks; self.conds = conds; self.match = match or {}
        self.by_end = {}
        for c in comments:
            if not c['trail']: self.by_end.setdefault(c['e'], []).append(c)
        self.trail = {}
        for c in comments:
            if c['trail']: self.trail.setdefault(c['s'], []).append(c)
        self.types = []

def clean_comment(t):
    t = t.strip()
    if t.startswith('/*'):
        t = t[2:-2] if t.endswith('*/') else t[2:]
        lines = [re.sub(r'^\s*\*+ ?', '', l).rstrip() for l in t.split('\n')]
        return '\n'.join(l for l in lines).strip()
    return re.sub(r'^//+!?<? ?', '', t).rstrip()

def leading_doc(ctx, line):
    docs = []; cur = line - 1
    while cur in ctx.by_end:
        cs = ctx.by_end[cur]; c = cs[-1]
        if 'Copyright' in c['t'] and 'NVIDIA' in c['t']: break
        docs.insert(0, clean_comment(c['t'])); cur = c['s'] - 1
    return '\n'.join(d for d in docs if d).strip()

def trailing_doc(ctx, line):
    return '\n'.join(clean_comment(c['t']) for c in ctx.trail.get(line, []))

def split_top(toks, sep):
    parts = []; cur = []; d = {'(': 0, '[': 0, '{': 0, '<': 0}
    close = {')': '(', ']': '[', '}': '{', '>': '<'}
    for tk in toks:
        t = tk[1]; k = tk[0]
        if k in ('p', 'p2'):
            if t in d: d[t] += 1
            elif t in close and d[close[t]] > 0: d[close[t]] -= 1
            if t == sep and all(v == 0 for v in d.values()):
                parts.append(cur); cur = []; continue
        cur.append(tk)
    parts.append(cur)
    return parts

def is_def_at(toks, i):
    """toks[i] is a struct/union/enum/class keyword. Return (name, bases/underlying, brace_index) if a definition, else None"""
    j = i + 1; n = len(toks)
    name = None
    if toks[i][1] == 'enum' and j < n and toks[j][1] in ('class', 'struct'): j += 1
    # attributes
    while j < n:
        t = toks[j][1]
        if t in ('alignas', '__align__', '__attribute__', '__declspec') and j + 1 < n and toks[j + 1][1] == '(':
            j = match_close(toks, j + 1, '(', ')') + 1; continue
        break
    if j < n and toks[j][0] == 'id' and toks[j][1] not in ('final',):
        name = toks[j][1]; j += 1
        while j + 1 < n and toks[j][1] == '::' and toks[j + 1][0] == 'id': name += '::' + toks[j + 1][1]; j += 2
        if j < n and toks[j][1] == '<':                       # template specialization name<...>
            k = j; d = 0
            while k < n:
                if toks[k][1] == '<': d += 1
                elif toks[k][1] == '>':
                    d -= 1
                    if d == 0: break
                k += 1
            name += join(toks[j:k + 1]); j = k + 1
    if j < n and toks[j][0] == 'id' and toks[j][1] == 'final': j += 1
    bases = ''
    if j < n and toks[j][1] == ':' :
        k = j + 1
        while k < n and toks[k][1] not in ('{', ';', '(', ')', '='): k += 1
        if k < n and toks[k][1] == '{': bases = join(toks[j + 1:k]); j = k
        else: return None
    if j < n and toks[j][1] == '{': return name, bases, j
    return None

def parse_type(ctx, i, parent, typedef_before, tmpl_start):
    toks = ctx.toks
    kind = toks[i][1]
    name, bases, b = is_def_at(toks, i)
    e = ctx.match.get(b) or match_close(toks, b, '{', '}')
    start_tok = toks[tmpl_start] if tmpl_start is not None else toks[i]
    rec = {'kind': kind, 'name': name, 'file': os.path.relpath(ctx.path, ROOT), 'line': toks[i][2], 'endLine': toks[e][2],
           'parent': parent, 'bases': bases, 'cond': list(ctx.conds[toks[i][3]]), 'members': [],
           'doc': leading_doc(ctx, start_tok[2]) , 'trailDoc': ''}
    if tmpl_start is not None:
        rec['template'] = join(toks[tmpl_start:i])
    # attributes between keyword and name
    att = [t[1] for t in toks[i + 1:b] if t[1] in ('alignas', '__align__', '__attribute__')]
    if att:
        rec['attrs'] = join([t for t in toks[i + 1:b] if True])
    idx = len(ctx.types); ctx.types.append(rec)
    # trailing declarators / typedef name after '}'
    k = e + 1; decl = []
    while k < len(toks) and toks[k][1] != ';':
        if toks[k][1] in ('{', '}') : break
        decl.append(toks[k]); k += 1
    rec['after'] = join(decl)
    if typedef_before:
        rec['typedef'] = True
        tn = [t[1] for t in decl if t[0] == 'id']
        if tn: rec['typedefName'] = tn[-1]
    rec['trailDoc'] = trailing_doc(ctx, toks[e][2])
    if kind == 'enum': parse_enum_body(ctx, rec, b, e)
    else: parse_struct_body(ctx, rec, b, e)
    return idx, k

def parse_enum_body(ctx, rec, b, e):
    toks = ctx.toks
    body = toks[b + 1:e]
    for part in split_top(body, ','):
        if not part: continue
        nm = part[0][1]
        val = join(part[2:]) if len(part) > 2 and part[1][1] == '=' else ''
        rec['members'].append({'mk': 'enumerator', 'name': nm, 'value': val, 'line': part[0][2],
                               'doc': leading_doc(ctx, part[0][2]),
                               'trail': trailing_doc(ctx, part[-1][2]) or trailing_doc(ctx, part[0][2])})
    # trailing comments after the comma belong to the previous enumerator when they are on the same line
    return

def parse_struct_body(ctx, rec, b, e):
    toks = ctx.toks
    i = b + 1
    me = rec['name'] or '(anonymous)'
    while i < e:
        t = toks[i]
        # access specifiers
        if t[0] == 'id' and t[1] in SPEC_SKIP and i + 1 < e and toks[i + 1][1] == ':':
            i += 2; continue
        if t[1] == ';': i += 1; continue
        # statement end
        j = i; depth = {'(': 0, '[': 0, '{': 0}
        stmt_end = None; has_body = None
        k = i
        while k < e:
            tk = toks[k]; x = tk[1]
            if tk[0] in ('p', 'p2'):
                if x == '(': k = match_close(toks, k, '(', ')'); k += 1; continue
                if x == '[': k = match_close(toks, k, '[', ']'); k += 1; continue
                if x == '{':
                    cl = ctx.match.get(k) or match_close(toks, k, '{', '}')
                    # brace belongs to: nested type def / function body / initializer
                    stmt_has_paren = paren_outside_attr(toks[i:k])
                    first_kw = None
                    for tt in toks[i:k]:
                        if tt[1] in KW: first_kw = tt[1]; break
                    if first_kw and not stmt_has_paren_before_kw(toks, i, k):
                        # nested type definition: statement continues with declarators until ';'
                        k = cl + 1
                        while k < e and toks[k][1] != ';': k += 1
                        stmt_end = k; break
                    if stmt_has_paren and toks[k - 1][1] in (')', 'const', 'noexcept', 'override', 'final') or ctor_init(toks, i, k):
                        has_body = (k, cl); stmt_end = cl; break
                    k = cl + 1; continue        # brace initializer, keep scanning until ';'
                if x == ';': stmt_end = k; break
            k += 1
        if stmt_end is None: stmt_end = e - 1 if e > i else i
        stmt = toks[i:stmt_end + 1] if has_body is None else toks[i:has_body[0]]
        parse_member_stmt(ctx, rec, stmt, i, stmt_end, has_body, me)
        i = stmt_end + 1

def paren_outside_attr(lst):
    n = 0
    while n < len(lst):
        t = lst[n]
        if t[1] in ('alignas', '__align__', '__attribute__', '__declspec') and n + 1 < len(lst) and lst[n + 1][1] == '(':
            n = match_close(lst, n + 1, '(', ')') + 1; continue
        if t[1] == '(': return True
        n += 1
    return False

def stmt_has_paren_before_kw(toks, i, k):
    kwpos = next((n for n, tt in enumerate(toks[i:k]) if tt[1] in KW), None)
    if kwpos is None: return paren_outside_attr(toks[i:k])
    return paren_outside_attr(toks[i:i + kwpos])

def ctor_init(toks, i, k):
    # "Foo(...) : a(1), b(2) {"  -> brace belongs to ctor body
    seen_paren = False; seen_colon = False
    for tt in toks[i:k]:
        if tt[1] == '(' : seen_paren = True
        if seen_paren and tt[1] == ':' : seen_colon = True
    return seen_paren and seen_colon

def parse_member_stmt(ctx, rec, stmt, i, stmt_end, has_body, me):
    toks = ctx.toks
    if not stmt: return
    stmt_end = min(stmt_end, len(toks) - 1)
    line = stmt[0][2]; endline = toks[stmt_end][2]
    doc = leading_doc(ctx, line); trail = trailing_doc(ctx, endline) or trailing_doc(ctx, line)
    words = [t[1] for t in stmt]
    # nested type definition
    kwi = next((n for n, t in enumerate(stmt) if t[1] in KW), None)
    if kwi is not None and not paren_outside_attr(stmt[:kwi]):
        gi = i + kwi
        d = is_def_at(toks, gi)
        if d:
            td = words[0] == 'typedef'
            idx, kend = parse_type(ctx, gi, me, td, None)
            nested = ctx.types[idx]
            decl = toks[(ctx.match.get(d[2]) or match_close(toks, d[2], '{', '}')) + 1: stmt_end]
            dcl = []; n = 0
            while n < len(decl):
                if decl[n][1] in ('alignas', '__align__', '__attribute__') and n + 1 < len(decl) and decl[n + 1][1] == '(':
                    n = match_close(decl, n + 1, '(', ')') + 1; continue
                dcl.append(decl[n]); n += 1
            decl = dcl
            declarators = [x for x in split_top(decl, ',') if x]
            rec['members'].append({'mk': 'nested', 'type_ref': idx, 'name': nested['name'], 'line': line, 'doc': doc, 'trail': trail,
                                   'declarators': [join(x) for x in declarators], 'kind': nested['kind']})
            # instance fields declared by the nested definition
            for x in declarators:
                nm = next((t[1] for t in reversed(x) if t[0] == 'id'), None)
                rec['members'].append({'mk': 'field', 'type': (nested['kind'] + ' ' + (nested['name'] or '{anonymous}')) + ('*' * sum(1 for t in x if t[1] == '*')),
                                       'name': join([t for t in x if t[1] not in ('*',)]), 'line': line, 'doc': doc, 'trail': trail,
                                       'anonTypeRef': idx if not nested['name'] else None})
            if not declarators and not nested['name']:
                rec['members'][-1]['anonymousMember'] = True    # anonymous struct/union member: fields are promoted to parent
            return
    first = words[0]
    if first in ('typedef', 'using'):
        rec['members'].append({'mk': 'alias', 'text': join(stmt), 'line': line, 'doc': doc, 'trail': trail}); return
    if first == 'friend':
        rec['members'].append({'mk': 'friend', 'text': join(stmt), 'line': line, 'doc': doc, 'trail': trail}); return
    if first == 'static_assert':
        return
    # function-pointer field?
    txt = join(stmt)
    fp = None
    for n in range(len(stmt) - 2):
        if stmt[n][1] == '(' and stmt[n + 1][1] == '*' and stmt[n + 2][0] == 'id':
            fp = n; break
    top_eq = None
    depth = 0
    for n, t in enumerate(stmt):
        if t[1] in '([{<' and t[0] in ('p', 'p2') and len(t[1]) == 1 and t[1] != '<': depth += 1
        elif t[1] in ')]}' and t[0] in ('p',): depth -= 1
        elif t[1] == '=' and depth == 0: top_eq = n; break
    first_paren = None; bd = 0; ad = 0; n = 0
    while n < len(stmt):
        t = stmt[n]
        if t[1] in ('alignas', '__align__', '__attribute__', '__declspec') and n + 1 < len(stmt) and stmt[n + 1][1] == '(':
            n = match_close(stmt, n + 1, '(', ')') + 1; continue          # attribute groups are not function parens
        if t[1] == '[': bd += 1
        elif t[1] == ']': bd -= 1
        elif t[1] == '<' and n > 0 and stmt[n - 1][0] == 'id' and top_eq is None: ad += 1   # template argument list
        elif t[1] == '>' and ad > 0: ad -= 1
        elif t[1] == '(' and bd == 0 and ad == 0: first_paren = n; break
        n += 1
    if fp is not None and (top_eq is None or fp < top_eq):
        close = match_close(stmt, fp, '(', ')')
        inner = stmt[fp + 1: close]            # "* name [N]"
        nm = inner[1][1]
        dims = join(inner[2:])
        ty = join(stmt[:fp]) + ' (*)' + join(stmt[close + 1:]).replace(';', '')
        rec['members'].append({'mk': 'field', 'type': ty.strip(), 'name': nm + dims, 'line': line, 'doc': doc, 'trail': trail, 'funcptr': True}); return
    if has_body is not None or (first_paren is not None and (top_eq is None or first_paren < top_eq) and not looks_like_init(stmt, first_paren)):
        # method / constructor / macro invocation
        sig = join(stmt)
        rec['members'].append({'mk': 'method', 'text': sig, 'line': line, 'doc': doc, 'trail': trail, 'hasBody': has_body is not None})
        if has_body is not None:
            mname = next((stmt[n - 1][1] for n, t in enumerate(stmt) if t[1] == '(' and n > 0), 'method')
            scan_tokens(ctx, has_body[0] + 1, has_body[1], (rec['name'] or '(anonymous)') + '::' + mname + '()')
        return
    # plain field(s): drop attribute groups such as __attribute__((packed)) / alignas(16) from the token list
    clean = []; n = 0
    while n < len(stmt):
        if stmt[n][1] in ('alignas', '__align__', '__attribute__', '__declspec') and n + 1 < len(stmt) and stmt[n + 1][1] == '(':
            n = match_close(stmt, n + 1, '(', ')') + 1; continue
        clean.append(stmt[n]); n += 1
    stmt = clean
    is_static = 'static' in words[:3]
    body = [t for t in stmt if t[1] != ';']
    segs = split_top(body, ',')
    base_type = ''
    for si, seg in enumerate(segs):
        if not seg: continue
        # strip initializer
        eq = None; dd = 0
        for n, t in enumerate(seg):
            if t[1] in '([{' and t[0] in ('p',): dd += 1
            elif t[1] in ')]}' and t[0] in ('p',): dd -= 1
            elif t[1] == '=' and dd == 0: eq = n; break
        init = join(seg[eq + 1:]) if eq is not None else ''
        decl = seg[:eq] if eq is not None else seg
        # brace init:  int a{3}
        if decl and decl[-1][1] == '}':
            o = len(decl) - 1
            while o >= 0 and decl[o][1] != '{': o -= 1
            if o > 0: init = join(decl[o:]); decl = decl[:o]
        bits = ''
        for n, t in enumerate(decl):
            if t[1] == ':' and n > 0 and decl[n - 1][0] == 'id' or (t[1] == ':' and n > 0 and decl[n-1][1] == ']'):
                bits = join(decl[n + 1:]); decl = decl[:n]; break
        dims = ''
        while decl and decl[-1][1] == ']':
            o = len(decl) - 1; dd = 0
            while o >= 0:
                if decl[o][1] == ']': dd += 1
                elif decl[o][1] == '[':
                    dd -= 1
                    if dd == 0: break
                o -= 1
            dims = join(decl[o:]) + dims; decl = decl[:o]
        if not decl: continue
        nmi = len(decl) - 1
        while nmi >= 0 and decl[nmi][0] != 'id': nmi -= 1
        if nmi < 0: continue
        nm = decl[nmi][1]
        pre = decl[:nmi]
        if si == 0:
            # base type = tokens up to the star/amp run directly before the name
            st = len(pre)
            while st > 0 and pre[st - 1][1] in ('*', '&', '&&'): st -= 1
            if st < len(pre) and st > 0 and pre[st - 1][1] in ('const', 'volatile') and False: pass
            base_type = join(pre[:st]); ptr = join(pre[st:])
        else:
            ptr = join(pre)
        ty = (base_type + ptr).strip() if si == 0 else (base_type + ptr).strip()
        m = {'mk': 'static' if is_static else 'field', 'type': ty, 'name': nm + dims, 'line': seg[0][2] if si else line, 'doc': doc if si == 0 else '', 'trail': trail}
        if bits: m['bits'] = bits
        if init: m['init'] = init
        rec['members'].append(m)

def looks_like_init(stmt, first_paren):
    # "T x(…);" direct-init of a member with a type before name: treat as field if token before '(' is an identifier preceded by a type token
    return False

def scan_tokens(ctx, lo, hi, parent):
    toks = ctx.toks
    i = lo
    while i < hi:
        t = toks[i]
        if t[0] == 'id' and t[1] in KW and is_def_at(toks, i):
            td = i > 0 and toks[i - 1][1] == 'typedef'
            ts = None
            j = i - 1
            if td: j -= 1
            if j >= 0 and toks[j][1] == '>':
                d = 0; k = j
                while k >= 0:
                    if toks[k][1] == '>': d += 1
                    elif toks[k][1] == '<':
                        d -= 1
                        if d == 0: break
                    k -= 1
                if k > 0 and toks[k - 1][1] == 'template': ts = k - 1
            idx, kend = parse_type(ctx, i, parent, td, ts)
            i = kend + 1; continue
        i += 1

def scan_file(path):
    text = open(path, encoding='utf-8', errors='replace').read()
    toks, comments, conds, macros, match = lex(text)
    ctx = Ctx(path, toks, comments, conds, match)
    scan_tokens(ctx, 0, len(toks), None)
    # struct definitions generated inside #define bodies
    for m in macros:
        body = re.sub(r'\s*##\s*', '_PASTE_', m['text'])
        mt, mc, mcond, _, mmatch = lex(body)
        mt = [(a, b, c + m['line'] - 1, d, e, f) for (a, b, c, d, e, f) in mt]
        for c in mc: c['s'] += m['line'] - 1; c['e'] += m['line'] - 1
        sub = Ctx(path, mt, mc, mcond, mmatch)
        scan_tokens(sub, 0, len(mt), None)
        for r in sub.types:
            r['macro'] = m['name']
            if r['name']: r['name'] = r['name'].replace('_PASTE_', '##')
        base = len(ctx.types)
        for r in sub.types:
            for mm in r['members']:
                if 'type_ref' in mm: mm['type_ref'] += base
                if mm.get('anonTypeRef') is not None: mm['anonTypeRef'] += base
        ctx.types.extend(sub.types)
    return ctx.types

ERR = []
def main():
    files = subprocess.check_output(['git', '-C', ROOT, 'ls-files'], text=True).split('\n')
    # 先扫描常规源码文件；再追加 *.h.in（公开 API 头文件模板，如 src/nccl.h.in）。追加在最后，保证已有类型的 id 不变
    files = [f for f in files if f.endswith(EXTS)] + [f for f in files if f.endswith('.h.in')]
    allt = []
    for f in files:
        try:
            ts = scan_file(os.path.join(ROOT, f))
        except Exception as ex:
            print('ERROR', f, repr(ex)); ERR.append(f); continue
        # re-number nested type refs to global ids later
        base = len(allt)
        for r in ts:
            for m in r['members']:
                if 'type_ref' in m: m['type_ref'] += base
                if m.get('anonTypeRef') is not None: m['anonTypeRef'] += base
        allt.extend(ts)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    for i, r in enumerate(allt): r['id'] = i
    json.dump(allt, open(OUT, 'w'), ensure_ascii=False, indent=1)
    print('files scanned:', len(files), 'types:', len(allt), 'errors:', ERR)

if __name__ == '__main__':
    main()
