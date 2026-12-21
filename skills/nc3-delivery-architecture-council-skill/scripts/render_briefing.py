#!/usr/bin/env python3
"""render_briefing.py - the shared page shell for council briefings (skill v0-2).

Turns a round's Markdown files into one self-contained HTML page: no network
requests, every word of the Markdown kept, LF line endings, same bytes for the
same input. `council_gate.py render` calls build_page(); there is no command
line here.

Markdown that the converter does not recognise falls through as paragraph
text, so nothing is dropped. HTML written inside the Markdown is shown as text.
"""
from __future__ import annotations

import html
import re

GENERATOR = "council-render v0-2"
EXTERNAL = ' target="_blank" rel="noopener noreferrer"'


def esc(text):
    return html.escape(text, quote=False)


def att(text):
    return html.escape(text, quote=True)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def number(value):
    return format(value, ",")


# ---------------------------------------------------------------- Markdown: inline

SAFE_LINK = re.compile(r"^(https?://|mailto:|#)", re.I)


def anchor(url, label_html):
    outside = "" if url.startswith("#") else EXTERNAL
    return '<a href="%s"%s>%s</a>' % (att(url), outside, label_html)


def _inline(text, stash):
    def keep(piece):
        stash.append(piece)
        return "\x00%d\x00" % (len(stash) - 1)

    def code(match):
        body = match.group(2)
        return keep("<code>%s</code>" % esc(body.strip() if len(match.group(1)) > 1 else body))

    def link(match):
        url = match.group(2).strip().split(' "')[0].strip("<>")
        if not SAFE_LINK.match(url):
            return match.group(0)
        return keep(anchor(url, _inline(match.group(1), stash)))

    def bare(match):
        url, tail = match.group(1), ""
        while url and url[-1] in ".,;:!?'":
            tail = url[-1] + tail
            url = url[:-1]
        return keep('<a href="%s"%s>%s</a>' % (url.replace('"', "%22"), EXTERNAL, url)) + tail

    text = re.sub(r"(`+)(.+?)\1", code, text)
    text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|~>])", lambda m: keep(esc(m.group(1))), text)
    text = re.sub(r"!?\[([^\]\n]+)\]\(([^)\n]+)\)", link, text)
    text = re.sub(r"<(https?://[^>\s]+)>", lambda m: keep(anchor(m.group(1), esc(m.group(1)))), text)
    text = esc(text)
    text = re.sub(r"(https?://[^\s<)\"`\x00]+)", bare, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"(?<![\w_])_(?!\s)([^_\n]+?)(?<!\s)_(?![\w_])", r"<em>\1</em>", text)
    text = re.sub(r"~~(.+?)~~", r"<del>\1</del>", text)
    return text


def inline(text):
    stash = []
    out = _inline(text, stash)
    while "\x00" in out:
        out = re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], out)
    return out


def plain_text(text):
    text = re.sub(r"!?\[([^\]\n]+)\]\([^)\n]+\)", r"\1", text)
    return re.sub(r"[`*_]", "", text).strip()


# ---------------------------------------------------------------- Markdown: blocks

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*(.*)$")
HEAD = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
RULE = re.compile(r"^ {0,3}([-*_])(\s*\1){2,}\s*$")
ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
QUOTE = re.compile(r"^ {0,3}>\s?(.*)$")
SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


def split_row(line):
    """Cells of one pipe-table row. A pipe inside a code span, or written as \\|, does not split."""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells, cell, in_code, i = [], [], False, 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and line[i + 1:i + 2] == "|":
            cell.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(ch)
        i += 1
    cells.append("".join(cell).strip())
    return cells


def render_list(items):
    out, stack = [], []
    for indent, ordered, text, start in items:
        tag = "ol" if ordered else "ul"
        opener = '<ol start="%d">' % start if ordered and start != 1 else "<%s>" % tag
        while stack and indent < stack[-1][0]:
            out.append("</li></%s>" % stack.pop()[1])
        if stack and indent == stack[-1][0]:
            if stack[-1][1] != tag:
                out.append("</li></%s>" % stack.pop()[1])
                out.append(opener)
                stack.append((indent, tag))
            else:
                out.append("</li>")
        else:
            out.append(opener)
            stack.append((indent, tag))
        out.append("<li>" + inline(text))
    while stack:
        out.append("</li></%s>" % stack.pop()[1])
    return "".join(out)


def convert(markdown, prefix):
    """Markdown -> (HTML, [(heading id, heading text)] for the ## headings)."""
    lines = markdown.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, toc, used = [], [], set()
    i, n = 0, len(lines)

    def table_starts(k):
        return k + 1 < n and "|" in lines[k] and "|" in lines[k + 1] and bool(SEPARATOR.match(lines[k + 1]))

    def is_item(k):
        return bool(ITEM.match(lines[k])) and not RULE.match(lines[k])

    def block_starts(k):
        line = lines[k]
        return (not line.strip() or FENCE.match(line) or HEAD.match(line) or RULE.match(line)
                or is_item(k) or QUOTE.match(line) or table_starts(k))

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        match = FENCE.match(line)
        if match:
            mark, language = match.group(1), slug(match.group(2).split(" ")[0])
            closing = re.compile(r"^ {0,3}%s{%d,}\s*$" % (re.escape(mark[0]), len(mark)))
            body = []
            i += 1
            while i < n and not closing.match(lines[i]):
                body.append(lines[i])
                i += 1
            i += 1
            cls = ' class="lang-%s"' % language if language else ""
            out.append("<pre><code%s>%s</code></pre>" % (cls, esc("\n".join(body))))
            continue

        match = HEAD.match(line)
        if match:
            level, text = len(match.group(1)), match.group(2)
            base = "%s-%s" % (prefix, slug(plain_text(text)) or "section")
            hid, k = base, 2
            while hid in used:
                hid, k = "%s-%d" % (base, k), k + 1
            used.add(hid)
            tag = "h%d" % min(level + 1, 5)
            if level == 2:
                toc.append((hid, plain_text(text)))
            out.append('<%s id="%s">%s</%s>' % (tag, hid, inline(text), tag))
            i += 1
            continue

        if RULE.match(line):
            out.append("<hr>")
            i += 1
            continue

        if table_starts(i):
            head = split_row(line)
            aligns = ["c" if c.startswith(":") and c.endswith(":") else "r" if c.endswith(":") else ""
                      for c in split_row(lines[i + 1])]
            rows = []
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(split_row(lines[i]))
                i += 1
            width = max([len(head)] + [len(r) for r in rows])

            def cells(tag, row):
                row = row + [""] * (width - len(row))
                return "".join(
                    "<%s%s>%s</%s>" % (tag, ' class="cb-%s"' % aligns[k] if k < len(aligns) and aligns[k] else "",
                                       inline(cell), tag)
                    for k, cell in enumerate(row))

            out.append(
                '<div class="cb-tbl" data-cols="%d" tabindex="0" role="region" aria-label="Table">'
                "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>"
                % (width, cells("th", head), "".join("<tr>%s</tr>" % cells("td", r) for r in rows)))
            continue

        if QUOTE.match(line):
            body = []
            while i < n and QUOTE.match(lines[i]):
                body.append(QUOTE.match(lines[i]).group(1))
                i += 1
            inner, _ = convert("\n".join(body), "%s-q%d" % (prefix, len(out)))
            out.append("<blockquote>%s</blockquote>" % inner)
            continue

        if is_item(i):
            items = []
            while i < n:
                if is_item(i):
                    found = ITEM.match(lines[i])
                    mark = found.group(2)
                    ordered = mark[0].isdigit()
                    items.append([len(found.group(1)), ordered, found.group(3), int(mark[:-1]) if ordered else 1])
                    i += 1
                elif (lines[i].strip() and lines[i][:1] in " \t" and not FENCE.match(lines[i])
                      and not table_starts(i)):
                    items[-1][2] += " " + lines[i].strip()
                    i += 1
                elif not lines[i].strip() and i + 1 < n and is_item(i + 1):
                    i += 1
                else:
                    break
            out.append(render_list(items))
            continue

        pieces = [line]
        i += 1
        while i < n and not block_starts(i):
            pieces.append(lines[i])
            i += 1
        last = len(pieces) - 1
        out.append("<p>%s</p>" % " ".join(
            inline(piece.strip()) + ("<br>" if piece.endswith("  ") and k < last else "")
            for k, piece in enumerate(pieces)))

    return "\n".join(out), toc


# ---------------------------------------------------------------- the page

CSS = """
:root{color-scheme:light;--cb-plane:#eceff2;--cb-surface:#fafbfc;--cb-surface2:#f0f3f5;--cb-ink:#17202b;--cb-ink2:#4a5868;--cb-line:#cfd6dd;--cb-accent:#0e6a5b;--cb-on-accent:#f3faf8;--cb-note-bg:#fbf3d9;--cb-note-line:#b9891a;--cb-head:"Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;--cb-body:"Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;--cb-mono:"Cascadia Mono",Consolas,"SF Mono",Menlo,monospace}
[data-theme=dark]{color-scheme:dark;--cb-plane:#0f151a;--cb-surface:#161e25;--cb-surface2:#1d2731;--cb-ink:#e2e8ee;--cb-ink2:#a4b1bd;--cb-line:#2f3c48;--cb-accent:#5cc4b0;--cb-on-accent:#08221d;--cb-note-bg:#2b2511;--cb-note-line:#b08a22}
*{box-sizing:border-box}
html{font-size:19px;scroll-padding-top:4.6rem;-webkit-text-size-adjust:100%}
body{margin:0;background:var(--cb-plane);color:var(--cb-ink);font-family:var(--cb-body);line-height:1.6}
a{color:var(--cb-accent);text-underline-offset:.15em}
a:focus-visible,button:focus-visible,summary:focus-visible,[tabindex]:focus-visible{outline:3px solid var(--cb-accent);outline-offset:2px}
.cb-wrap{max-width:68rem;margin:0 auto;padding:0 1.2rem}
.cb-band{background:var(--cb-ink);color:var(--cb-plane)}
.cb-band .cb-wrap{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem 1.6rem;padding-top:.6rem;padding-bottom:.6rem}
.cb-stamp{display:flex;flex-wrap:wrap;gap:.2rem 1.6rem;margin:0}
.cb-stamp strong{font-weight:650}
.cb-theme{margin-left:auto;font:inherit;color:inherit;background:transparent;border:1px solid currentColor;border-radius:4px;padding:.15rem .7rem;cursor:pointer}
.cb-head{padding-top:2.2rem;padding-bottom:1.5rem}
.cb-head h1{font-family:var(--cb-head);font-weight:600;font-size:2.1rem;line-height:1.15;letter-spacing:-.01em;margin:0 0 .6rem}
.cb-lede{max-width:64ch;margin:0;color:var(--cb-ink2)}
.cb-note{max-width:72ch;margin:1.1rem 0 0;padding:.7rem 1rem;background:var(--cb-note-bg);border-left:5px solid var(--cb-note-line)}
.cb-tabs{position:sticky;top:0;z-index:5;background:var(--cb-plane);border-bottom:2px solid var(--cb-ink)}
.cb-tabs .cb-wrap{display:flex;gap:.2rem;overflow-x:auto;padding-top:.5rem}
.cb-tabs a{flex:none;padding:.5rem .95rem;color:var(--cb-ink2);font-weight:600;text-decoration:none;border-radius:6px 6px 0 0}
.cb-tabs a:hover{color:var(--cb-ink)}
.cb-tabs a[aria-selected=true]{color:var(--cb-on-accent);background:var(--cb-accent)}
.cb-panel{padding:1.6rem 0 3rem}
.cb-js .cb-panel{display:none}
.cb-js .cb-panel.cb-on{display:block}
.cb-filebar{display:flex;flex-wrap:wrap;gap:.2rem 1.6rem;padding:.55rem .9rem;background:var(--cb-surface2);border:1px solid var(--cb-line);border-radius:6px;color:var(--cb-ink2)}
.cb-filebar code{color:var(--cb-ink);background:none;padding:0}
.cb-toc{margin:1rem 0 0;padding:.5rem .9rem;background:var(--cb-surface);border:1px solid var(--cb-line);border-radius:6px}
.cb-toc summary{cursor:pointer;font-weight:600}
.cb-toc ol{margin:.5rem 0 .3rem;padding-left:1.4rem;columns:2 22rem;column-gap:2.4rem}
.cb-toc li{break-inside:avoid;margin:.15rem 0}
.cb-doc{margin-top:1.2rem;padding:1.5rem 1.6rem 1.8rem;background:var(--cb-surface);border:1px solid var(--cb-line);border-radius:8px}
.cb-doc h2,.cb-doc h3,.cb-doc h4,.cb-doc h5{font-family:var(--cb-head);font-weight:600;line-height:1.25;margin:2rem 0 .6rem}
.cb-doc h2{font-size:1.75rem;margin-top:0;padding-bottom:.4rem;border-bottom:2px solid var(--cb-ink)}
.cb-doc h3{font-size:1.38rem;padding-top:1.1rem;border-top:1px solid var(--cb-line)}
.cb-doc h2+h3,.cb-doc>h3:first-child{border-top:0;padding-top:0;margin-top:1.2rem}
.cb-doc>h3:first-child{margin-top:0}
.cb-doc h4{font-size:1.15rem}
.cb-doc h5{font-family:var(--cb-body);font-size:1rem;font-weight:700}
.cb-doc p,.cb-doc ul,.cb-doc ol,.cb-doc blockquote{max-width:72ch}
.cb-doc p{margin:.7rem 0}
.cb-doc ul,.cb-doc ol{margin:.7rem 0;padding-left:1.5rem}
.cb-doc li{margin:.25rem 0}
.cb-doc li>ul,.cb-doc li>ol{margin:.25rem 0}
.cb-doc blockquote{margin:1rem 0;padding:.1rem 1rem;border-left:4px solid var(--cb-accent);color:var(--cb-ink2)}
.cb-doc hr{border:0;border-top:1px solid var(--cb-line);margin:1.8rem 0}
code{font-family:var(--cb-mono);font-size:.95rem;background:var(--cb-surface2);border-radius:3px;padding:.05rem .3rem;overflow-wrap:anywhere}
pre{margin:1rem 0;padding:.9rem 1rem;background:var(--cb-surface2);border:1px solid var(--cb-line);border-radius:6px;overflow-x:auto;line-height:1.45}
pre code{background:none;padding:0;overflow-wrap:normal;white-space:pre}
.cb-tbl{margin:1rem 0;overflow-x:auto;border:1px solid var(--cb-line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:.95rem;line-height:1.45}
th,td{padding:.5rem .7rem;text-align:left;vertical-align:top;border-bottom:1px solid var(--cb-line)}
th{background:var(--cb-surface2);font-weight:650}
tbody tr:last-child td{border-bottom:0}
th.cb-r,td.cb-r{text-align:right}
th.cb-c,td.cb-c{text-align:center}
.cb-tbl[data-cols="4"] table{min-width:38rem}
.cb-tbl[data-cols="5"] table{min-width:46rem}
.cb-tbl[data-cols="6"] table,.cb-tbl[data-cols="7"] table,.cb-tbl[data-cols="8"] table{min-width:56rem}
.cb-ledger td:last-child{color:var(--cb-ink2)}
.cb-foot{border-top:2px solid var(--cb-ink);padding-top:1.1rem;padding-bottom:2.5rem;color:var(--cb-ink2)}
.cb-foot p{margin:.2rem 0;max-width:72ch}
@media (max-width:40rem){.cb-doc{padding:1rem .9rem 1.2rem}.cb-head h1{font-size:1.7rem}.cb-theme{margin-left:0}}
@media print{.cb-tabs,.cb-theme{display:none}.cb-js .cb-panel{display:block}body{background:none}.cb-doc{border:0;padding:0}}
""".strip()

THEME_BOOT = ("(function(){try{var t=localStorage.getItem('council-briefing-theme');"
              "if(!t&&window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches){t='dark'}"
              "if(t==='dark'||t==='light'){document.documentElement.setAttribute('data-theme',t)}}catch(e){}})();")

JS = """
(function(){
var d=document,root=d.documentElement;root.classList.add('cb-js');
var btn=d.getElementById('cb-theme'),KEY='council-briefing-theme';
function setTheme(t,save){root.setAttribute('data-theme',t);btn.textContent=t==='dark'?'Switch to light':'Switch to dark';btn.setAttribute('aria-pressed',t==='dark'?'true':'false');if(save){try{localStorage.setItem(KEY,t)}catch(e){}}}
setTheme(root.getAttribute('data-theme')==='dark'?'dark':'light',false);
btn.addEventListener('click',function(){setTheme(root.getAttribute('data-theme')==='dark'?'light':'dark',true)});
var bar=d.querySelector('.cb-tabs .cb-wrap'),strip=d.querySelector('.cb-tabs'),main=d.querySelector('main');
var tabs=[].slice.call(bar.querySelectorAll('[role=tab]')),panels=[].slice.call(d.querySelectorAll('.cb-panel'));
function show(id){
 tabs.forEach(function(t){var on=t.getAttribute('data-p')===id;t.setAttribute('aria-selected',on?'true':'false');t.tabIndex=on?0:-1;if(on&&bar.scrollWidth>bar.clientWidth){bar.scrollLeft=Math.max(0,t.offsetLeft-40)}});
 panels.forEach(function(p){if(p.id===id){p.classList.add('cb-on')}else{p.classList.remove('cb-on')}});
}
function toTop(){var y=main.offsetTop-strip.offsetHeight;if(window.pageYOffset>y){window.scrollTo(0,y)}}
function route(user){
 var h='';try{h=decodeURIComponent(location.hash.slice(1))}catch(e){}
 var el=h?d.getElementById(h):null,p=el&&el.closest?el.closest('.cb-panel'):null;
 if(!p){show(panels[0].id);return}
 show(p.id);
 if(el===p){if(user){toTop()}}else{el.scrollIntoView()}
}
tabs.forEach(function(t,i){
 t.addEventListener('click',function(e){e.preventDefault();var id=t.getAttribute('data-p');if(location.hash==='#'+id){route(true)}else{location.hash=id}});
 t.addEventListener('keydown',function(e){var k=e.key,j=-1;if(k==='ArrowRight'){j=(i+1)%tabs.length}else if(k==='ArrowLeft'){j=(i-1+tabs.length)%tabs.length}else if(k==='Home'){j=0}else if(k==='End'){j=tabs.length-1}if(j<0){return}e.preventDefault();tabs[j].focus();tabs[j].click()});
});
window.addEventListener('hashchange',function(){route(true)});
route(false);
})();
""".strip()


def build_page(*, title, heading, lede, provider, model, facts, docs, overview, files_heading, notice=""):
    """Assemble the page.

    docs: [{"id", "tab", "file", "text", "bytes", "words", "sha256", "note"}] in tab order.
    overview: HTML for the top of the first tab (a challenger's fragment, or converted Markdown).
    facts: short strings shown after the author in the stamp.
    """
    tabs = ['<a role="tab" id="cb-tab-overview" href="#overview" data-p="overview" '
            'aria-controls="overview">Overview</a>']
    panels, ledger = [], []
    for doc in docs:
        body, toc = convert(doc["text"], doc["id"])
        tabs.append('<a role="tab" id="cb-tab-%s" href="#%s" data-p="%s" aria-controls="%s">%s</a>'
                    % (doc["id"], doc["id"], doc["id"], doc["id"], esc(doc["tab"])))
        contents = ""
        if toc:
            contents = ('<details class="cb-toc" open><summary>Sections in this file</summary><ol>%s</ol></details>'
                        % "".join('<li><a href="#%s">%s</a></li>' % (hid, esc(text)) for hid, text in toc))
        panels.append(
            '<section class="cb-panel" id="%s" role="tabpanel" aria-labelledby="cb-tab-%s">\n'
            '<div class="cb-filebar"><code>%s</code><span>%s bytes</span><span>%s words</span><span>%s</span></div>\n'
            "%s\n"
            '<article class="cb-doc">\n%s\n</article>\n'
            "</section>"
            % (doc["id"], doc["id"], esc(doc["file"]), number(doc["bytes"]), number(doc["words"]),
               esc(doc["note"]), contents, body))
        ledger.append(
            '<tr><td><a href="#%s">%s</a></td><td class="cb-r">%s</td><td class="cb-r">%s</td>'
            "<td><code>%s</code></td><td>%s</td></tr>"
            % (doc["id"], esc(doc["file"]), number(doc["bytes"]), number(doc["words"]), doc["sha256"],
               esc(doc["note"])))
    ledger_html = (
        '<h3 id="overview-files">%s</h3>\n'
        '<div class="cb-tbl cb-ledger" data-cols="5" tabindex="0" role="region" aria-label="Files">'
        '<table><thead><tr><th>File</th><th class="cb-r">Bytes</th><th class="cb-r">Words</th>'
        "<th>SHA-256</th><th>State</th></tr></thead><tbody>%s</tbody></table></div>"
        % (esc(files_heading), "".join(ledger)))
    overview_panel = (
        '<section class="cb-panel" id="overview" role="tabpanel" aria-labelledby="cb-tab-overview">\n'
        '<article class="cb-doc">\n%s\n%s\n</article>\n</section>' % (overview, ledger_html))
    stamp = "".join("<span>%s</span>" % esc(fact) for fact in facts)
    note = '<p class="cb-note">%s</p>\n' % esc(notice) if notice else ""
    parts = [
        "<!doctype html>",
        '<html lang="en" data-theme="light">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="generator" content="%s">' % GENERATOR,
        "<title>%s</title>" % esc(title),
        "<script>%s</script>" % THEME_BOOT,
        "<style>\n%s\n</style>" % CSS,
        "</head>",
        "<body>",
        '<div class="cb-band"><div class="cb-wrap">',
        '<p class="cb-stamp" id="council-author-stamp"><span>Authored by: <strong>%s, %s</strong></span>%s</p>'
        % (esc(provider), esc(model), stamp),
        '<button type="button" class="cb-theme" id="cb-theme" aria-pressed="false">Switch to dark</button>',
        "</div></div>",
        '<header class="cb-head cb-wrap">',
        "<h1>%s</h1>" % esc(heading),
        '<p class="cb-lede">%s</p>' % esc(lede),
        note + "</header>",
        '<nav class="cb-tabs" aria-label="Documents"><div class="cb-wrap" role="tablist">',
        "\n".join(tabs),
        "</div></nav>",
        '<main class="cb-wrap">',
        overview_panel,
        "\n".join(panels),
        "</main>",
        '<footer class="cb-foot cb-wrap">',
        "<p>This page is one file. It loads nothing from the network, and it carries every word of the "
        "Markdown files listed on the Overview tab.</p>",
        "<p>Page shell: %s.</p>" % GENERATOR,
        "</footer>",
        "<script>\n%s\n</script>" % JS,
        "</body>",
        "</html>",
        "",
    ]
    return "\n".join(parts).replace("\r\n", "\n").replace("\r", "\n")
