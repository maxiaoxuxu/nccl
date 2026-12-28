# -*- coding: utf-8 -*-
"""解释文字用的“迷你 Markdown”，同时能转成网页 HTML 和 GitHub Markdown。

支持的写法（写解释时只用这些）：
  **粗体**            `代码/成员名/宏名`
  [[ncclChannel]]     链接到某个类型的卡片        [[ncclChannel.ring]]  链接到某个成员那一行
  [[ncclChannel|通道]] 自定义显示文字               [[env:NCCL_P2P_LEVEL]] 链接到环境变量
  以 "- " 开头的行     无序列表                      空行                 分段
  单个换行            换行
"""
import re, html

LINK = re.compile(r'\[\[([^\[\]]+?)\]\]')


def links(s):
    return LINK.findall(s or '')


def _inline_html(s, link_fn):
    s = html.escape(s, quote=False)
    s = re.sub(r'`([^`]+)`', lambda m: '<code>%s</code>' % m.group(1), s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
    s = LINK.sub(lambda m: link_fn(html.unescape(m.group(1))), s)
    return s


def to_html(s, link_fn):
    """link_fn(target) -> HTML 片段"""
    if not s: return ''
    out = []
    for para in re.split(r'\n\s*\n', s.strip()):
        lines = para.split('\n')
        buf = []; items = []
        def flush_p():
            if buf: out.append('<p>' + '<br>'.join(_inline_html(x, link_fn) for x in buf) + '</p>'); buf.clear()
        def flush_ul():
            if items: out.append('<ul>' + ''.join('<li>%s</li>' % _inline_html(x, link_fn) for x in items) + '</ul>'); items.clear()
        for ln in lines:
            m = re.match(r'\s*[-•]\s+(.*)', ln)
            if m: flush_p(); items.append(m.group(1))
            else: flush_ul(); buf.append(ln.strip())
        flush_p(); flush_ul()
    if len(out) == 1 and out[0].startswith('<p>'): return out[0][3:-4]
    return ''.join(out)


def to_md(s, link_fn, cell=False):
    """转成 GitHub Markdown；cell=True 时用于表格单元格（不能有换行）"""
    if not s: return ''
    t = LINK.sub(lambda m: link_fn(m.group(1)), s.strip())
    if cell:
        t = re.sub(r'\n\s*\n', '<br><br>', t)
        t = re.sub(r'\n\s*[-•]\s+', '<br>• ', t)
        t = t.replace('\n', '<br>').replace('|', '\\|')
    return t


def plain(s):
    if not s: return ''
    t = LINK.sub(lambda m: m.group(1).split('|')[-1].replace('env:', ''), s)
    return re.sub(r'\*\*|`', '', t)
