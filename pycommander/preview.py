from __future__ import annotations

import io
import codecs
import threading
import queue
import json
import keyword
import os
import re
import time
import tokenize
import tempfile
import stat as statlib
from contextlib import contextmanager
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk
from urllib.parse import quote
from .tooltip import install_button_tooltips, ToolTip
from .i18n import retranslate_widgets, tr, get_language
from .tabs import color_scheme
from .markdownblocks import markdown_blocks, pixel_grid, property_rows, render_grid
from .mdlinks import markdown_destination, read_linked_markdown
from .mdjobs import MarkdownJobs, limit_markdown_worker_memory
from .mdworkspace import wiki_destination, scan_markdown_workspace
from .mdworkspaceui import MarkdownWorkspaceDialog
from .workflowdata import WorkflowRecords, reading_anchor, resolve_reading_anchor
from .workflows import WorkflowPicker
from .settings import readable_check_style
from .rendercore import RENDER_EXTENSIONS,RENDER_INPUT_LIMIT,structured_preview,structured_search,table_preview,patch_preview
from .renderbrowser import raster_preview
from .renderui import FormatRenderView
from .flowlayout import FlowToolbar, schedule_owned_idle, schedule_owned_after
from .dialogs import release_owned_variables, release_owned_fonts
from .windowplacement import WindowVisibilityGuard


TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".tsv", ".log", ".py", ".ini", ".json", ".xml",
    ".yaml", ".yml", ".html", ".htm", ".css", ".js", ".ps1", ".bat", ".cmd",
    ".sql", ".srt", ".cfg", ".conf", ".reg",
}
TEXT_EXTENSIONS |= RENDER_EXTENSIONS
TEXT_LIMIT = 8 * 1024 * 1024
HEX_LIMIT = 1024 * 1024
SYNTAX_BATCH_SIZE = 600


@contextmanager
def regular_preview_stream(path: Path):
    """Reject devices/streams before opening, then verify the opened descriptor.

    POSIX nonblocking open also closes the regular-file → FIFO replacement
    race. All preview readers share this boundary; linked Markdown additionally
    keeps its existing vault/path-boundary checks.
    """
    if not statlib.S_ISREG(path.stat().st_mode):raise OSError('Preview requires an ordinary file.')
    flags=os.O_RDONLY | (getattr(os,'O_NONBLOCK',0) if os.name!='nt' else 0)
    fd=os.open(path,flags)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not statlib.S_ISREG(info.st_mode):raise OSError('Preview requires an ordinary file.')
        yield stream,info

CODE_EXTENSIONS = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".java": "Java",
    ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++", ".hpp": "C++",
    ".cs": "C#", ".go": "Go", ".rs": "Rust", ".php": "PHP",
    ".sql": "SQL", ".ps1": "PowerShell", ".sh": "Shell",
    ".bat": "Batch", ".cmd": "Batch", ".json": "JSON",
    ".xml": "XML", ".html": "HTML", ".htm": "HTML", ".xhtml": "HTML",
    ".svg": "SVG", ".css": "CSS", ".scss": "SCSS",
    ".yaml": "YAML", ".yml": "YAML", ".ini": "INI",
    ".cfg": "Config", ".conf": "Config", ".md": "Markdown", ".reg": "Registry",
}

REG_SYNTAX_TEXT_LIMIT = 512 * 1024
REG_SYNTAX_SPAN_LIMIT = 20000
_REG_SYNTAX_PATTERN = re.compile(
    r'(?P<header>^[ \t]*(?:Windows Registry Editor Version 5\.00|REGEDIT4)[ \t]*\r?$)'
    r'|(?P<section>^[ \t]*\[[^\]\r\n]*\])'
    r'|(?P<string>"(?:\\[^\r\n]|[^"\\\r\n])*")'
    r'|(?P<comment>;[^\r\n]*)'
    r'|(?P<type>\b(?:dword|hex(?:\([0-9a-f]+\))?):)'
    r'|(?P<default>@(?=[ \t]*=))'
    r'|(?P<delete>-(?=[ \t]*(?:;[^\r\n]*)?\r?$))'
    r'|(?P<number>\b[0-9a-f]+\b)'
    r'|(?P<operator>[=,\\])', re.MULTILINE | re.IGNORECASE)


def registry_syntax_spans(text):
    """Lossless, bounded lexical color only; never parse/execute registry edits.

    Token order protects semicolons and hex-like words inside quoted strings
    and key paths. Unfinished/invalid input remains readable as original text.
    """
    spans=[]
    for match in _REG_SYNTAX_PATTERN.finditer(text, 0, REG_SYNTAX_TEXT_LIMIT):
        kind=match.lastgroup
        if kind=='section':
            tag='syntax_deletion' if match[0].lstrip().startswith('[-') else 'syntax_heading'
        elif kind=='string':
            end=match.end()
            while end<len(text) and text[end] in ' \t':end+=1
            tag='syntax_keyword' if end<len(text) and text[end]=='=' else 'syntax_string'
        else:
            tag={'header':'syntax_heading','comment':'syntax_comment','type':'syntax_keyword',
                 'default':'syntax_keyword','delete':'syntax_deletion','number':'syntax_number',
                 'operator':'syntax_operator'}[kind]
        spans.append((*match.span(),tag))
        if len(spans)>=REG_SYNTAX_SPAN_LIMIT:break
    return spans

COMMON_KEYWORDS = set("""
abstract as async await break case catch class const continue def default delete do
else enum except export extends false finally for from function if import in
interface lambda let match namespace new nil none null package pass private
protected public raise return self static struct super switch this throw true try
type typeof using var void while with yield select range where
""".split())


def _line_offsets(text: str) -> list[int]:
    offsets, total = [0], 0
    for line in text.splitlines(keepends=True):
        total += len(line); offsets.append(total)
    return offsets


def syntax_spans(text: str, suffix: str) -> list[tuple[int, int, str]]:
    """Return lightweight syntax spans without requiring third-party packages."""
    suffix = suffix.casefold()
    if suffix == '.reg':
        return registry_syntax_spans(text)
    if suffix == ".py":
        offsets = _line_offsets(text)
        spans = []
        try:
            for token in tokenize.generate_tokens(io.StringIO(text).readline):
                if token.type not in (tokenize.COMMENT, tokenize.STRING, tokenize.NUMBER,
                                      tokenize.NAME, tokenize.OP):
                    continue
                tag = {
                    tokenize.COMMENT: "syntax_comment", tokenize.STRING: "syntax_string",
                    tokenize.NUMBER: "syntax_number", tokenize.OP: "syntax_operator",
                }.get(token.type)
                if token.type == tokenize.NAME and keyword.iskeyword(token.string):
                    tag = "syntax_keyword"
                if tag and token.start[0] <= len(offsets) and token.end[0] <= len(offsets):
                    start = offsets[token.start[0] - 1] + token.start[1]
                    end = offsets[token.end[0] - 1] + token.end[1]
                    spans.append((start, end, tag))
        except (tokenize.TokenError, IndentationError):
            pass
        return spans

    spans = []
    comment_pattern = (r"(?m)(?://|;|--).*?$|/\*[\s\S]*?\*/|<!--[\s\S]*?-->"
                       if suffix == ".md" else
                       r"(?m)(?://|#|;|--).*?$|/\*[\s\S]*?\*/|<!--[\s\S]*?-->")
    patterns = [
        ("syntax_comment", comment_pattern),
        ("syntax_string", r"""(?s:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""),
        ("syntax_number", r"\b(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b"),
    ]
    if suffix in {".xml", ".html", ".htm", ".xhtml", ".svg"}:
        patterns.append(("syntax_keyword", r"</?[\w:-]+|/?>"))
    elif suffix == ".md":
        patterns.extend([
            ("syntax_heading", r"(?m)^#{1,6}\s+.*$"),
            ("syntax_keyword", r"(?m)^(?:\s*[-*+]\s+|\s*\d+\.\s+|>\s+)|`{1,3}"),
            ("syntax_link", r"\[[^\]]+\]\([^)]+\)"),
        ])
    else:
        words = COMMON_KEYWORDS
        patterns.append(("syntax_keyword", r"\b(?:" + "|".join(sorted(map(re.escape, words))) + r")\b"))
    occupied = [False] * len(text)
    for tag, pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            start, end = match.span()
            if start < end and not any(occupied[start:end]):
                spans.append((start, end, tag))
                occupied[start:end] = [True] * (end - start)
    return spans


def markdown_document(text: str, *, pixel_tables=False):
    """Render a bounded, read-only document model; no filesystem/link lookups."""
    output, spans, length = [], [], 0
    headings, links, tasks, tables = [], [], [0,0], []
    table_budget, table_layout_limited = 24000, False
    callout = None

    def append(value: str, tag: str | None = None) -> None:
        nonlocal length
        start = length; output.append(value); length += len(value)
        if tag and value: spans.append((start, start + len(value), tag))
        if length>2*1024*1024 or len(spans)>20000:
            raise ValueError('Markdown rendering limit reached')

    def inline(value: str) -> None:
        pattern = re.compile(r"(\*\*.+?\*\*|__.+?__|`[^`]+`|\[\[[^\]\n]+\]\]|\[[^\]\n]+\]\([^\n)]+\)|(?<!\*)\*[^*]+\*)")
        cursor = 0
        for match in pattern.finditer(value):
            append(value[cursor:match.start()])
            token = match.group()
            if token.startswith(("**", "__")):
                append(token[2:-2], "markdown_bold")
            elif token.startswith("`"):
                append(token[1:-1], "markdown_code")
            elif token.startswith("["):
                if token.startswith('[['):
                    try: wiki=wiki_destination(token[2:-2])
                    except ValueError:
                        append(token);cursor=match.end();continue
                    label=wiki['label'];url=wiki['href']
                else:
                    label, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", token).groups()
                start=length
                append(label, "markdown_link")
                # Images remain literal text, never embeds or clickable includes.
                if not (match.start()>0 and value[match.start()-1]=='!'):
                    if len(links)>=2000: raise ValueError('Markdown rendering limit reached')
                    links.append({'start':start,'end':length,'href':url,'label':label})
                    if token.startswith('[[') and wiki['name']:
                        links[-1]['wiki']=token[2:-2]
                append(f" ({url})", "markdown_url")
            else:
                append(token[1:-1], "markdown_italic")
            cursor = match.end()
        append(value[cursor:])

    def table(rows, aligns=()):
        nonlocal table_budget, table_layout_limited
        if not pixel_tables:
            append(render_grid(rows, aligns), 'markdown_table')
            return
        # Bound Tk font-measurement work across the entire loaded document.
        # Oversized grids remain selectable text with every cell preserved.
        grid = pixel_grid(rows, table_budget) if len(tables) < 512 else None
        if grid is None:
            table_layout_limited = True
            append(''.join('\t'.join(row)+'\n' for row in rows), 'markdown_table')
            return
        content, ends, used = grid
        table_budget -= used
        start = length
        append(content, 'markdown_table')
        columns = max(map(len, rows))
        tables.append((start, length, [*aligns, *(['left']*(columns-len(aligns)))]))
        for row in range(0, len(ends), 2):
            line = ends[row-1] if row else 0
            tag = 'markdown_table_stripe' if row else 'markdown_table_header'
            while line < ends[row]:
                newline = content.index('\n', line, ends[row])
                # Do not paint the newline: Tk extends its background all
                # the way to the viewport edge, past this table's last rule.
                spans.append((start+line, start+newline, tag))
                line = newline+1

    for kind, raw in markdown_blocks(text):
        if length>2*1024*1024 or len(spans)>20000:
            raise ValueError('Markdown rendering limit reached')
        if kind == 'properties':
            start=length
            append(tr('Properties (read-only)')+'\n', 'markdown_h3')
            body=length
            table([[tr('Property'),tr('Value')]]+property_rows(raw))
            headings.append({'title':tr('Properties (read-only)'),'level':0,'start':start,'body':body,'end':length})
            continue
        if kind == 'table':
            rows, aligns = raw
            # Flatten inline presentation inside a grid, preserving all words,
            # URLs and line breaks. Keep values selectable in the document.
            plain_rows=[]
            for row in rows:
                plain=[]
                for value in row:
                    start, old_length, old_spans, old_links = len(output), length, len(spans),len(links)
                    inline(re.sub(r'<br\s*/?>', '\n', value, flags=re.I))
                    plain.append(''.join(output[start:]))
                    del output[start:]; del spans[old_spans:];del links[old_links:]; length=old_length
                plain_rows.append(plain)
            table(plain_rows, aligns)
            continue
        if kind == 'code':
            callout=None
            append(raw + "\n", "markdown_code")
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", raw)
        if heading:
            callout=None
            start = length; inline(heading.group(2)); append("\n")
            spans.append((start, length - 1,
                          f"markdown_h{min(3, len(heading.group(1)))}"))
            if len(headings)>=2000: raise ValueError('Markdown rendering limit reached')
            headings.append({'title':heading.group(2),'level':len(heading.group(1)),
                             'start':start,'body':length})
        elif re.match(r'^\s*[-*+]\s+\[([ xX])\]\s+',raw):
            callout=None
            match=re.match(r'^(\s*)[-*+]\s+\[([ xX])\]\s+(.*)',raw)
            done=match.group(2).lower()=='x';tasks[0]+=int(done);tasks[1]+=1
            start=length;append(match.group(1)+('☑ ' if done else '☐ '));inline(match.group(3));append('\n')
            spans.append((start,length,'markdown_task_done' if done else 'markdown_task'))
        elif re.match(r"^\s*[-*+]\s+", raw):
            callout=None
            append("• ", "markdown_bullet"); inline(re.sub(r"^\s*[-*+]\s+", "", raw)); append("\n")
        elif raw.startswith(">"):
            value=raw[1:].lstrip();match=re.match(r'^\[!([\w-]+)\][+-]?(?:\s+(.*))?$',value)
            start=length
            if match:
                name=match.group(1).lower();title=match.group(2) or name.title()
                callout='warning' if name in ('warning','danger','error','failure','bug') else 'tip' if name in ('tip','success','done') else 'note'
                append({'warning':'⚠ ','tip':'✓ ','note':'ℹ '}[callout]+name.upper()+' — ')
                inline(title);append('\n')
            else:
                append('│ ');inline(value);append('\n')
            spans.append((start,length,'markdown_callout_'+callout if callout else 'markdown_quote'))
        elif re.match(r"^\s*(?:---+|\*\*\*+)\s*$", raw):
            append("────────────────────────\n", "markdown_rule")
        else:
            callout=None
            inline(raw); append("\n")
    for index,item in enumerate(headings):
        if 'end' not in item:
            item['end']=next((h['start'] for h in headings[index+1:] if h['level']<=item['level']),length)
    if length>2*1024*1024 or len(spans)>20000: raise ValueError('Markdown rendering limit reached')
    content=''.join(output);diagrams=[];cursor=0
    for match in re.finditer(r'(?ms)^ {0,3}(`{3,}|~{3,})[ \t]*mermaid[ \t]*\r?\n(.*?)^ {0,3}\1[ \t]*\r?$',text):
        source='\n'.join(match[2].splitlines());start=content.find(source,cursor)
        if start>=0 and len(diagrams)<20:
            diagrams.append(dict(source=source,start=start,end=start+len(source)));cursor=start+len(source)
    return {'content':content,'spans':spans,'headings':headings,'links':links,'tasks':tasks,'diagrams':diagrams,
            'tables':tables,'table_layout_limited':table_layout_limited}


def render_markdown(text: str) -> tuple[str, list[tuple[int, int, str]]]:
    model=markdown_document(text)
    return model['content'],model['spans']


def markdown_worker_main():
    """Private JSON protocol; invoked in a dedicated, non-GUI subprocess."""
    import sys
    from_locale=globals().get('set_language')
    if from_locale is None:
        from .i18n import set_language as from_locale
    memory_limited=limit_markdown_worker_memory()
    for raw in sys.stdin.buffer:
        request={}
        try:
            request=json.loads(raw);path=Path(request['path'])
            from_locale(request.get('language','en'))
            if request.get('action')=='workspace':
                if not memory_limited: raise ValueError('Memory protection unavailable')
                result=scan_markdown_workspace(request,markdown_document,decode_text)
            elif request.get('action')=='stat':
                if request.get('boundary'):
                    _,signature=read_linked_markdown(path,request['boundary'],-1)
                else:
                    info=path.stat();signature=[info.st_mtime_ns,info.st_size]
                result={'signature':signature}
            else:
                if request.get('boundary'):
                    data,signature=read_linked_markdown(path,request['boundary'],TEXT_LIMIT)
                else:
                    with regular_preview_stream(path) as (stream,info):
                        signature=(info.st_mtime_ns,info.st_size);data=stream.read(TEXT_LIMIT+1)
                truncated=len(data)>TEXT_LIMIT
                source,encoding=decode_text(data[:TEXT_LIMIT], truncated=truncated);notice=''
                rendered=bool(request.get('rendered'))
                if rendered:
                    try:
                        if not memory_limited: raise ValueError('Memory protection unavailable')
                        if len(source)>512*1024: raise ValueError('Markdown rendering limit reached')
                        result=markdown_document(source, pixel_tables=True)
                    except (ValueError,RecursionError,MemoryError):
                        result={'content':source[:512*1024],'spans':[]};rendered=False
                        truncated=truncated or len(source)>512*1024
                        notice='Rendering limit reached; showing source text' if memory_limited else 'Memory protection unavailable; showing source text'
                else:
                    result={'content':source,'spans':syntax_spans(source,'.md')
                            if request.get('highlight') and memory_limited and len(source)<=512*1024 else []}
                result.update(signature=signature,encoding=encoding,truncated=truncated,
                              rendered=rendered,notice=notice,size=signature[1])
            result['id']=request['id']
        except Exception as exc:
            result={'id':request.get('id'),'error':str(exc),'error_type':type(exc).__name__}
        sys.stdout.buffer.write((json.dumps(result,ensure_ascii=True)+'\n').encode('utf-8'))
        sys.stdout.buffer.flush()


def format_worker_main():
    """Bounded parser / disposable browser worker; documents are never executed."""
    import sys
    from_locale=globals().get('set_language')
    if from_locale is None:
        from .i18n import set_language as from_locale
    # Windows: automatically kill all browser children if this worker is cancelled.
    cleanup_protected=os.name!='nt'
    if os.name=='nt':
        try:_preview_worker_job();cleanup_protected=True
        except OSError:pass
    for raw in sys.stdin.buffer:
        request={};source='';encoding='';signature=None;truncated=False
        try:
            request=json.loads(raw);from_locale(request.get('language','en'));path=Path(request['path'])
            with regular_preview_stream(path) as (stream,info):
                suffix=path.suffix.casefold();limit=8*1024*1024 if suffix=='.ipynb' else RENDER_INPUT_LIMIT
                signature=[info.st_mtime_ns,info.st_size];data=stream.read(limit+1)
                after=os.fstat(stream.fileno())
                if request.get('operation')=='structure_search' and signature!=[after.st_mtime_ns,after.st_size]:
                    raise ValueError('File changed; reload preview before searching')
            truncated=len(data)>limit;source,encoding=decode_text(data[:limit], truncated=truncated);partial=''
            if truncated:
                if request.get('rendered') and suffix in {'.jsonl','.ndjson'} and '\n' in source:
                    source=source.rsplit('\n',1)[0]+'\n';partial='Loaded first 2 MiB / complete records only; use Source for remaining data'
                else:raise ValueError('Preview input limited to '+str(limit//(1024*1024))+' MiB; showing loaded Source')
            suffix=path.suffix.casefold()
            if request.get('operation')=='structure_search':
                if signature!=request.get('expected_signature'):raise ValueError('File changed; reload preview before searching')
                if suffix not in {'.json','.jsonl','.ndjson','.yaml','.yml','.toml'}:raise ValueError('Not a structured document')
                result=structured_search(source,suffix,request['needle'],request.get('case',False),request.get('index',0),all_matches=request.get('all_matches',False))
                result['partial']=result['partial'] or truncated
            elif not request.get('rendered'):
                result=dict(kind='document',content=source,spans=syntax_spans(source,suffix) if len(source)<=512*1024 else [],notice='Source · read-only')
            elif suffix in {'.json','.jsonl','.ndjson','.yaml','.yml','.toml'}:result=structured_preview(source,suffix)
            elif suffix in {'.csv','.tsv'}:result=table_preview(source,suffix)
            elif suffix in {'.diff','.patch'}:result=patch_preview(source)
            else:
                if not cleanup_protected:raise ValueError('Browser cleanup protection unavailable; showing Source')
                result=raster_preview(source,suffix,width=request.get('width',1100),font_size=request.get('font_size',16))
            if partial:result['notice']=result.get('notice','')+'; '+partial;result['truncated']=True
            result['source_truncated']=truncated
            result.update(id=request['id'],signature=signature,encoding=encoding,size=info.st_size,rendered=bool(request.get('rendered')))
        except Exception as exc:
            result=dict(id=request.get('id'),kind='document',content=source or ('Cannot preview file:\n'+str(exc)),spans=[],
                        signature=signature,encoding=encoding,rendered=False,notice='Source fallback: '+str(exc),
                        error_type=type(exc).__name__,fallback=True,truncated=truncated)
        sys.stdout.buffer.write((json.dumps(result,ensure_ascii=True)+'\n').encode('utf-8'));sys.stdout.buffer.flush()


def _preview_worker_job():
    """Owned Windows kill-on-close job, not a claim of a general OS sandbox."""
    import ctypes
    from ctypes import wintypes as W
    class Basic(ctypes.Structure):
        _fields_=[('ProcessTime',ctypes.c_int64),('JobTime',ctypes.c_int64),('Flags',W.DWORD),
            ('MinWorking',ctypes.c_size_t),('MaxWorking',ctypes.c_size_t),('Active',W.DWORD),
            ('Affinity',ctypes.c_size_t),('Priority',W.DWORD),('Scheduling',W.DWORD)]
    class Extended(ctypes.Structure):
        _fields_=[('Basic',Basic),('IO',ctypes.c_uint64*6),('ProcessMemory',ctypes.c_size_t),
            ('JobMemory',ctypes.c_size_t),('PeakProcess',ctypes.c_size_t),('PeakJob',ctypes.c_size_t)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateJobObjectW.argtypes=[ctypes.c_void_p,W.LPCWSTR];kernel.CreateJobObjectW.restype=W.HANDLE
    kernel.SetInformationJobObject.argtypes=[W.HANDLE,ctypes.c_int,ctypes.c_void_p,W.DWORD]
    kernel.AssignProcessToJobObject.argtypes=[W.HANDLE,W.HANDLE];kernel.GetCurrentProcess.restype=W.HANDLE
    handle=kernel.CreateJobObjectW(None,None);info=Extended();info.Basic.Flags=0x2000|0x100;info.ProcessMemory=512*1024*1024
    if not handle or not kernel.SetInformationJobObject(handle,9,ctypes.byref(info),ctypes.sizeof(info)) or not kernel.AssignProcessToJobObject(handle,kernel.GetCurrentProcess()):
        raise OSError('Static render worker cleanup protection unavailable')
    # Non-inheritable handle intentionally retained until worker exit.
    return handle


def looks_text(path: Path, sample: bytes) -> bool:
    if path.suffix.casefold() in TEXT_EXTENSIONS:
        return True
    if not sample:
        return True
    if sample.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf",b"\x00\x00\xfe\xff")):
        return True
    return b"\x00" not in sample and sum(byte < 9 or 13 < byte < 32 for byte in sample) / len(sample) < 0.05


def decode_text(data: bytes, *, truncated=False) -> tuple[str, str]:
    def decode(encoding, errors="strict"):
        return codecs.getincrementaldecoder(encoding)(errors).decode(data, final=not truncated)
    if data.startswith((b"\xff\xfe\x00\x00",b"\x00\x00\xfe\xff")):
        return decode("utf-32", errors="replace"), "UTF-32"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return decode("utf-16", errors="replace"), "UTF-16"
    try:
        return decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "Windows-1252"


def render_hex(data: bytes) -> str:
    lines = []
    for offset in range(0, len(data), 16):
        chunk = data[offset:offset + 16]
        hexadecimal = " ".join(f"{byte:02X}" for byte in chunk)
        printable = "".join(chr(byte) if 32 <= byte < 127 else "." for byte in chunk)
        lines.append(f"{offset:08X}  {hexadecimal:<47}  |{printable}|\n")
    return "".join(lines)


def preview_diagnostic(widget, event, *, path=None, exc=None, **metadata):
    log = getattr(widget._root(), 'debug_log', None)
    if log is None: return
    if exc is not None: log.exception(event, exc, severity=metadata.pop('severity','ERROR'))
    elif path is not None: log.file(event, path, **metadata)
    else: log.event(event, **metadata)


class PreviewPage(tk.Frame):
    def __init__(self, master, config, save_config, files, selected,
                 extension_effect: bool = True, *, host, lazy=False) -> None:
        super().__init__(master)
        preview_diagnostic(self, 'preview.page.construct.start', path=selected, lazy=lazy)
        self.host = host
        self._loaded = not lazy
        self.config_data, self.save_config = config, save_config
        self.files = list(files)
        self.index = self.files.index(selected) if selected in self.files else 0
        self.mode_values = {tr("Auto"): "Auto", tr("Text"): "Text", tr("Hex"): "Hex"}
        self.mode_var = tk.StringVar(value=tr("Auto"))
        self.wrap_var = tk.BooleanVar(value=config.getboolean("preview", "wrap", fallback=False))
        self.case_var = tk.BooleanVar(value=False)
        self.search_var = tk.StringVar()
        self.extension_effect = bool(extension_effect)
        self.markdown_values = {tr("Markdown Source"): "source", tr("Rendered"): "rendered"}
        self.markdown_var = tk.StringVar(value=tr("Rendered"))
        self.matches = []
        self.match_index = -1
        self._signature = None
        self._refresh_job = None
        self._span_job = None
        self._pending_spans = []
        self._md_jobs=MarkdownJobs(Path(__file__).absolute(),bool(__package__))
        self._format_jobs=MarkdownJobs(Path(__file__).absolute(),bool(__package__),'format_worker_main')
        self._format_queued=None;self._format_request=None;self._format_poll=None;self._format_active=False
        self._format_find_job=None
        self._format_searching=False;self._structure_search_key=None;self._structure_match_index=-1;self._structure_match_count=0
        self._md_request=None;self._md_queued=None;self._md_insert=None
        self._md_model={};self._md_history=[];self._linked_path=None
        self._plain_truncated=False
        self._folder_task=None;self._folder_view=False
        self._md_boundary=Path(os.path.abspath(selected)).parent
        self._md_folded=set();self._md_poll_job=None;self._md_last_probe=0
        self._md_display_path=None;self._md_signature=None
        self._md_table_font_key=None
        self._md_auto_suspended=False
        self.bind('<Destroy>',lambda e:self._md_jobs.close() if e.widget is self else None,add='+')
        self.bind('<Destroy>',lambda e:self._format_jobs.close() if e.widget is self else None,add='+')
        self.title(tr("PFC Preview"))
        preview_diagnostic(self, 'preview.page.state.ready')

        toolbar = ttk.Frame(self, padding=(6, 5)); toolbar.pack(fill="x")
        self.reading_tools = FlowToolbar(toolbar)
        self.reading_tools.pack(fill='x')
        file_row = ttk.Frame(self.reading_tools)
        self.file_row = file_row
        self.file_previous = ttk.Button(file_row, text=tr("File <<"), width=0, command=self.previous_file)
        self.file_previous.pack(side="left")
        self.file_next = ttk.Button(file_row, text=tr("File >>"), width=0, command=self.next_file)
        self.file_next.pack(side="left", padx=(3, 10))
        ToolTip(self.file_previous, lambda: tr('File <<')+' (Alt+Left)')
        ToolTip(self.file_next, lambda: tr('File >>')+' (Alt+Right)')
        ttk.Label(file_row, text=tr("View:")).pack(side="left", padx=(4, 3))
        self.mode_combo = ttk.Combobox(file_row, width=7, state="readonly", textvariable=self.mode_var,
                                       values=tuple(self.mode_values))
        self.mode_combo.pack(side="left")
        self.mode_combo.bind("<<ComboboxSelected>>", lambda _event: self.load())
        self._check_style = readable_check_style(self, tkfont.nametofont('TkDefaultFont'),
            config.get('view', 'color_scheme', fallback='light') == 'dark', 'Preview')
        self.wrap_check = ttk.Checkbutton(file_row, text=tr("Wrap"), variable=self.wrap_var,
                        style=self._check_style, command=self.set_wrap)
        self.wrap_check.pack(side="left", padx=10)
        self.markdown_frame = ttk.Frame(file_row)
        self.markdown_check = ttk.Checkbutton(self.markdown_frame, text=tr('Rendered'),
            variable=self.markdown_var, onvalue=tr('Rendered'), offvalue=tr('Markdown Source'),
            style=self._check_style, command=self.load)
        self.markdown_check.pack(side='left')
        file_row.bind('<Configure>', self._layout_file_tools)
        self.markdown_frame.bind('<Map>', self._layout_file_tools)
        ToolTip(self.markdown_check, lambda: tr('Rendered')+' / '+tr('Source'))
        find_row = ttk.Frame(self.reading_tools)
        self.find_row = find_row
        ttk.Label(find_row, text=tr("Find:")).pack(side="left", padx=(0, 3))
        self.search = ttk.Entry(find_row, textvariable=self.search_var, width=12)
        self.search.bind("<Return>", lambda _event: self.find_next())
        self.search.bind("<Shift-Return>", lambda _event: self.find_previous())
        find_actions = ttk.Frame(find_row); find_actions.pack(side='right', padx=(6,0))
        self.find_prev_button = ttk.Button(find_actions, text=tr("Find Prev"), width=0, command=self.find_previous)
        self.find_prev_button.pack(side="left")
        self.find_next_button = ttk.Button(find_actions, text=tr("Find Next"), width=0, command=self.find_next)
        self.find_next_button.pack(side="left", padx=(3, 0))
        self.find_all_matched_button=ttk.Button(find_actions,text=tr('Find All Matched'),width=0,command=self.find_all_matched)
        self.case_check = ttk.Checkbutton(find_actions, text=tr("Case sensitive"), variable=self.case_var,
                        style=self._check_style, command=self.find_all)
        self.case_check.pack(side="left", padx=(8, 0))
        ToolTip(self.case_check, lambda: tr('Case sensitive'))
        self.search.pack(side="left", fill="x", expand=True)
        self.reading_tools.add(file_row, minimum=self._file_tools_width)
        self.reading_tools.add(find_row, expand=True, minimum=self._find_tools_width)
        find_row.bind('<Configure>', self._layout_find)
        ToolTip(self.find_prev_button, lambda: tr('Find Prev')+' (Shift+Enter)')
        ToolTip(self.find_next_button, lambda: tr('Find Next')+' (Enter)')
        ToolTip(self.find_all_matched_button,lambda:tr('Find All Matched')+' (Ctrl+Enter)')
        self.search.bind('<Control-Return>',lambda e:self.find_all_matched())
        self.md_tools=ttk.Frame(toolbar)
        self.md_back=ttk.Button(self.md_tools,text='←',width=2,command=self.markdown_back)
        self.md_outline=ttk.Combobox(self.md_tools,width=1,state='readonly')
        self.md_outline.bind('<<ComboboxSelected>>',lambda e:self.markdown_heading())
        self.md_fold=ttk.Button(self.md_tools,text=tr('Fold'),width=5,command=self.markdown_fold)
        self.md_more=ttk.Menubutton(self.md_tools,text=tr('Reading'),width=7)
        self.md_menu=tk.Menu(self.md_more,tearoff=False,font='TkMenuFont')
        self.md_more.configure(menu=self.md_menu)
        self.md_task_label=ttk.Label(self.md_tools)
        self.md_cancel=ttk.Button(self.md_tools,text=tr('Cancel'),width=7,command=self.cancel_markdown)
        self._md_tools_narrow=None
        self.md_tools.columnconfigure(1,weight=1)
        self.md_tools.bind('<Configure>',lambda e:self._layout_markdown_tools())
        self._layout_markdown_tools()
        ToolTip(self.md_back,lambda:tr('Back to the previous Markdown document (Alt+Left)'),delay=700)
        ToolTip(self.md_outline,lambda:tr('Sections in this document only; no folder scan'),delay=700)
        ToolTip(self.md_fold,lambda:tr('Fold or expand the selected section; search and copy include its text'),delay=700)
        ToolTip(self.md_task_label,lambda:tr('Completed / total tasks; read-only'),delay=700)
        ToolTip(self.md_more,self._markdown_boundary_label,delay=700)

        activity = ttk.Frame(self,padding=(7,3)); activity.pack(fill='x')
        self.activity_controls=ttk.Frame(activity);self.activity_controls.pack(side='right')
        self.activity_controls.pack_propagate(False)
        self.activity_progress=ttk.Progressbar(self.activity_controls,mode='indeterminate',length=100)
        self.status=ttk.Label(activity,anchor='w',width=1)
        self.status.pack(side='left',fill='x',expand=True)
        self.format_cancel=ttk.Button(self.activity_controls,text=tr('Cancel'),width=0,command=self._cancel_format_ui)
        ToolTip(self.status,lambda:str(self.path)+'\n'+str(self.status.cget('text')))
        activity.bind('<Configure>',lambda e:self.status.configure(wraplength=max(100,e.width-self.activity_controls.winfo_reqwidth()-20)))
        self._activity_busy=False
        frame = ttk.Frame(self); frame.pack(fill="both", expand=True)
        self.text_frame=frame
        self.text = tk.Text(frame, wrap="word" if self.wrap_var.get() else "none", undo=False,state='disabled',
                            font=tkfont.nametofont("TkFixedFont"), padx=8, pady=6)
        vertical = ttk.Scrollbar(frame, orient="vertical", command=self.text.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        horizontal.pack(side="bottom", fill="x")
        self.text.pack(side="left", fill="both", expand=True); vertical.pack(side="right", fill="y")
        self.text.tag_configure("match", background="#fff0a6")
        self.text.tag_configure("current_match", background="#ffb347")
        self.text.bind('<Control-a>',self._copy_select_all)
        self.text.bind('<<Copy>>',self._copy_preview)
        self.text.bind('<Control-c>',self._copy_preview)
        self.render_view=FormatRenderView(self)
        self.bind('<F5>',lambda e:self.load())
        self._configure_effect_fonts()
        self.apply_color_scheme(getattr(host.master, "palette", color_scheme("light")))
        install_button_tooltips(self)
        if not lazy: self.load()
        self._schedule_refresh()
        self._md_poll_job=self.after(40,self._poll_markdown)
        self._format_poll=self.after(40,self._poll_format)
        preview_diagnostic(self,'preview.page.construct.complete')

    def title(self, value):
        self.page_title = value
        if self.host.active_page is self:
            self.host.title(value)
            self.host.path_label.configure(text=str(self.path))

    def _markdown_mode(self):
        return self.path.suffix.casefold()=='.md' and not self.path.is_dir() and self.mode_values.get(self.mode_var.get(),self.mode_var.get())!='Hex'

    def _format_mode(self):
        return self.path.suffix.casefold() in RENDER_EXTENSIONS and not self.path.is_dir() and self.mode_values.get(self.mode_var.get(),self.mode_var.get())!='Hex'

    def _queue_format(self):
        self._format_jobs.cancel();self._format_active=True
        self._format_searching=False;self._structure_search_key=None
        self.render_view.set_wrap(self.wrap_var.get())
        self.markdown_check.state(['!disabled'] if self.extension_effect else ['disabled'])
        self.md_tools.pack_forget();self.markdown_frame.pack(side='left',padx=(4,0))
        self.text_frame.pack_forget();self.render_view.pack(fill='both',expand=True)
        self.render_view.show(dict(kind='document',content=tr('Loading preview…'),spans=[]))
        self.find_all_matched_button.pack_forget()
        self._format_request=None
        self._format_queued=dict(path=str(self.path),language=get_language(),rendered=self.extension_effect and self.markdown_values.get(self.markdown_var.get())=='rendered',
            width=max(640,min(1600,self.host.winfo_width()-38)),font_size=tkfont.nametofont('TkFixedFont').metrics('linespace'))
        self.title(tr('PFC Preview')+' — '+self.path.name)
        self.status.configure(text=tr('Loading preview…'))
        self._sync_preview_activity()

    def _poll_format(self):
        self._format_poll=None
        try:
            self._format_jobs.reap()
            if self._format_queued and not self._format_jobs.pending and not self._format_jobs.retiring:
                if self._format_jobs.submit(self._format_queued):
                    self._format_request=self._format_queued;self._format_queued=None
            result=self._format_jobs.poll()
            if result is not None and self._format_request is not None:
                request=self._format_request;self._format_request=None
                if self._format_active and str(self.path)==request['path']:
                    self._accept_format_result(request,result)
            if self._format_jobs.pending and time.monotonic()-self._format_jobs.started>30:
                searching=self._format_searching
                if searching:preview_diagnostic(self,'preview.structure.search.timeout',path=self.path,severity='WARNING')
                self._cancel_format()
                if not searching:self._signature=self._path_signature()
                if not searching:self.render_view.show(dict(kind='document',content=tr('Preview timed out; switch to Source or press F5 to retry'),spans=[]))
                self.status.configure(text=tr('Search timed out; narrow the query and retry' if searching else 'Preview timed out; press F5 to retry'))
        except (OSError,ValueError,tk.TclError) as exc:
            preview_diagnostic(self,'preview.format.failed',exc=exc)
            searching=self._format_searching
            self._cancel_format()
            if not searching:self._signature=self._path_signature()
            message=tr('Cannot preview file')+': '+str(exc)
            self.status.configure(text=message)
            try:
                if not searching:self.render_view.show(dict(kind='document',content=message,spans=[]))
            except tk.TclError:pass  # The window may already be closing.
        if self.winfo_exists():
            self._sync_preview_activity();self._format_poll=self.after(40,self._poll_format)

    def _accept_format_result(self,request,result):
        if request.get('operation')=='structure_search':
            if (request['needle'],request['case'])!=(self.search_var.get(),self.case_var.get()):
                self._format_searching=False
                self.status.configure(text=tr('Search text changed; press Enter to search'));return
            if result.get('kind')!='tree_search':
                self._format_searching=False
                self.status.configure(text=tr('Structure search failed; reload preview and retry'))
                preview_diagnostic(self,'preview.structure.search.failed',path=self.path,severity='WARNING',error_type=result.get('error_type','worker-failed'))
                return
            self._structure_search_key=(request['needle'],request['case'])
            self._structure_match_index=result['index'];self._structure_match_count=result['count']
            detail=tr('Match {current} of {total}',current=result['index']+1,total=result['count']) if result['count'] else tr('No matches')
            if request.get('all_matches') and result['count']:
                detail=tr('Expanded {rows} matching rows · {matches} matches',rows=len(result.get('matches',[])),matches=result['count'])
            if result['partial']:
                if not result['count']:detail=tr('No matches in searched structure')
                detail=tr('Search limit reached; results are partial')+' · '+detail
            key=(request['needle'],request['case'])
            def current():return self._format_active and key==(self.search_var.get(),self.case_var.get())
            def complete(limited,rows,error=None):
                self._format_searching=False
                message=detail
                if error:
                    message=tr('Structure search failed; reload preview and retry')
                    preview_diagnostic(self,'preview.structure.search.render.failed',path=self.path,exc=error)
                elif rows<0:message=tr('Search text changed; press Enter to search')
                elif limited:message=tr('Expansion limit reached; narrow the search')+' · '+message
                self.status.configure(text=message);self._sync_preview_activity()
                preview_diagnostic(self,'preview.structure.search.complete',path=self.path,count=result['count'],partial=result['partial'] or limited)
            self.status.configure(text=tr('Expanding matched paths…'))
            self.render_view.apply_tree_search(result,key=key,complete=complete,current=current)
            return
        if 'error' in result:result=dict(kind='document',content=tr('Cannot preview file')+'\n'+str(result['error']),notice=str(result['error']))
        self.render_view.show(result)
        if result['kind']=='tree':self.find_all_matched_button.pack(side='left',padx=(3,0),before=self.case_check)
        else:self.find_all_matched_button.pack_forget()
        self._layout_find()
        self.wrap_check.state(['!disabled'] if result['kind'] in {'document','grid'} else ['disabled'])
        if result.get('wrap_limited'):
            self.wrap_var.set(False);self.wrap_check.state(['disabled'])
            result['notice']=result.get('notice','')+' · '+tr('Long lines: 16K-character window; search and Copy use full loaded source')
        if result.get('fallback') and request.get('rendered'):
            self.markdown_var.set(next(label for label,value in self.markdown_values.items() if value=='source'))
        signature=result.get('signature');self._signature=tuple(signature) if signature else self._path_signature()
        self.status.configure(text=tr(result.get('notice',''))+'   '+str(result.get('size',''))+' bytes   '+str(result.get('encoding','')))
        preview_diagnostic(self,'preview.format.ready',path=self.path,kind=result['kind'],fallback=result.get('fallback',False),severity='WARNING' if result.get('fallback') else 'INFO')

    def _search_structure(self,direction,*,all_matches=False):
        key=(self.search_var.get(),self.case_var.get())
        if not key[0]:self._cancel_format();self.status.configure(text=tr('Enter search text'));return
        index=(self._structure_match_index+direction)%self._structure_match_count if key==self._structure_search_key and self._structure_match_count else (0 if direction>0 else -1)
        if self._format_jobs.pending:self._format_jobs.cancel()
        self.render_view.cancel_tree_reveal()
        self._format_request=None;self._format_searching=True
        self._format_queued=dict(operation='structure_search',path=str(self.path),language=get_language(),rendered=True,
            expected_signature=list(self._signature),needle=key[0],case=key[1],index=0 if all_matches else index,all_matches=all_matches)
        preview_diagnostic(self,'preview.structure.search.queued',path=self.path)
        self.status.configure(text=tr('Searching structure…'));self._sync_preview_activity()

    def _cancel_format(self):
        self.render_view.cancel_tree_reveal()
        if hasattr(self.render_view.tree,'cancel_layout'):self.render_view.tree.cancel_layout()
        if self._format_find_job is not None:
            self.after_cancel(self._format_find_job);self._format_find_job=None
        self._format_jobs.close();self._format_request=None;self._format_queued=None
        self._format_searching=False

    def _cancel_format_ui(self):
        if (self.render_view.model.get('kind')=='document' and self.render_view.text is not None
                and self.render_view._insert_job is not None):
            self.render_view.cancel_document_work()
            self.status.configure(text=tr('Preview canceled; press F5 to retry'))
            self._sync_preview_activity()
            return
        expanding=self.render_view._expand_restore is not None
        reflowing=bool(getattr(self.render_view.tree,'_layout_job',None))
        searching=self._format_searching or self.render_view._tree_revealing or expanding
        self._cancel_format()
        if not searching and not reflowing:
            self._signature=self._path_signature()
            self.render_view.show(dict(kind='document',content=tr('Preview canceled; press F5 to retry'),spans=[]))
        self.status.configure(text=tr('Expansion canceled; previous view retained' if expanding else 'Search canceled' if searching else 'Layout canceled; previous view retained' if reflowing else 'Preview canceled; press F5 to retry'));self._sync_preview_activity()


    def _layout_file_tools(self, _event=None):
        compact = self.file_row.winfo_width() < self._file_tools_width()
        self.file_previous.configure(text='‹' if compact else tr('File <<'))
        self.file_next.configure(text='›' if compact else tr('File >>'))
        self.reading_tools.schedule()

    def _file_tools_width(self):
        font = tkfont.nametofont('TkDefaultFont')
        width = sum(font.measure(tr(s)) for s in ('File <<', 'File >>', 'View:'))+80
        width += self.mode_combo.winfo_reqwidth()+self.wrap_check.winfo_reqwidth()
        if self.markdown_frame.winfo_manager(): width += self.markdown_check.winfo_reqwidth()+8
        return width

    def _find_tools_width(self):
        font = tkfont.nametofont('TkDefaultFont')
        labels = ('Find:', 'Find Prev', 'Find Next', 'Case sensitive')
        width = sum(font.measure(tr(s)) for s in labels)+font.measure('M'*12)+110
        if self.find_all_matched_button.winfo_manager(): width += font.measure(tr('Find All Matched'))+10
        return width

    def _layout_find(self, _event=None):
        font = tkfont.nametofont('TkDefaultFont')
        full = sum(font.measure(tr(s)) for s in ('Find:', 'Find Prev', 'Find Next', 'Case sensitive'))
        if self.find_all_matched_button.winfo_manager():full+=font.measure(tr('Find All Matched'))+10
        compact = self.find_row.winfo_width() < full+font.measure('MMMMMMMMMMMM')+100
        self.find_prev_button.configure(text='↑' if compact else tr('Find Prev'))
        self.find_next_button.configure(text='↓' if compact else tr('Find Next'))
        self.case_check.configure(text='Aa' if compact else tr('Case sensitive'))
        self.find_all_matched_button.configure(text=tr('Find All') if compact else tr('Find All Matched'))
        self.reading_tools.schedule()

    def _layout_markdown_tools(self):
        fixed=(self.md_back,self.md_fold,self.md_more,self.md_task_label,self.md_cancel)
        narrow=self.md_tools.winfo_width()<sum(w.winfo_reqwidth()+6 for w in fixed)+100
        if narrow==self._md_tools_narrow:return
        self._md_tools_narrow=narrow
        self.md_back.grid(row=0,column=0,sticky='w')
        self.md_outline.grid(row=0,column=1,sticky='ew',padx=3)
        self.md_fold.grid(row=0,column=2,sticky='e')
        self.md_more.grid(row=1 if narrow else 0,column=0 if narrow else 3,
                          columnspan=2 if narrow else 1,sticky='w',padx=3)
        self.md_task_label.grid(row=1 if narrow else 0,column=2 if narrow else 4,sticky='w',padx=4)
        self.md_cancel.grid(row=1 if narrow else 0,column=3 if narrow else 5,sticky='e')

    def _archive_markdown(self):
        # Use the archive session already owned by Commander. No target lookup.
        for session in getattr(self.host.master,'_archive_sessions',[]):
            root=getattr(session,'root',None)
            if root is not None:
                try: Path(os.path.abspath(self.path)).relative_to(Path(os.path.abspath(root)));return True
                except ValueError: pass
        return any(part.startswith('pfc-archive-') for part in self.path.parts)

    def _markdown_boundary_label(self):
        if self._archive_markdown():return tr('Archive preview: same-document anchors only')
        return tr('Link boundary: ')+str(self._md_boundary)

    def _queue_markdown(self,path=None,*,navigation=False,fragment='',restore=None,probe=False,guarded=False):
        if self._md_jobs.pending:
            self._md_jobs.cancel()
        self._md_insert=None
        if self._span_job is not None:
            self.after_cancel(self._span_job);self._span_job=None
        path=Path(path or self.path)
        if not probe: preview_diagnostic(self,'preview.markdown.queued',path=path,
            rendered=self.markdown_values.get(self.markdown_var.get())=='rendered')
        request={'path':str(path),'action':'stat' if probe else 'load','language':get_language(),
                 'highlight':self.extension_effect,
                 'rendered':self.extension_effect and self.markdown_values.get(self.markdown_var.get())=='rendered'}
        if navigation or probe or guarded or self._linked_path is not None:
            request['boundary']=str(self._md_boundary)
        context={'request':request,'navigation':navigation,'fragment':fragment,'restore':restore,
                 'probe':probe,'view':self.text.yview()[0]}
        self._md_request=None;self._md_queued=context
        self._md_auto_suspended=False
        self.md_tools.pack(fill='x',pady=(3,0))
        self.markdown_frame.pack(side='left',padx=(4,0))
        self.md_cancel.state(['!disabled'])
        if not probe: self.status.configure(text=tr('Loading Markdown…'))
        self._sync_preview_activity()

    def _sync_preview_activity(self):
        width=self.format_cancel.winfo_reqwidth()+self.activity_progress.winfo_reqwidth()+10
        height=max(self.format_cancel.winfo_reqheight(),self.activity_progress.winfo_reqheight())
        # ttk distance options may be Tcl_Obj (including on older Windows Tk).
        # Never int(cget(...)); keep numeric requested geometry on our side.
        if getattr(self,'_activity_size',None)!=(width,height):
            self.activity_controls.configure(width=width,height=height)
            self._activity_size=(width,height)
        reflow=bool(getattr(self.render_view.tree,'_layout_job',None))
        busy=bool(self._md_insert or (self._md_queued and not self._md_queued['probe'])
                  or (self._md_request and not self._md_request['probe']) or self._format_queued or self._format_request
                  or (self._format_active and (self.render_view._insert_job is not None or reflow)))
        if (self._format_queued or self._format_request or self.render_view._tree_revealing or reflow
                or (self._format_active and self.render_view._insert_job is not None)):self.format_cancel.place(relx=1,rely=.5,anchor='e')
        else:self.format_cancel.place_forget()
        if busy!=self._activity_busy:
            self._activity_busy=busy
            if busy:
                self.activity_progress.place(x=0,rely=.5,anchor='w');self.activity_progress.start(30)
            else:
                self.activity_progress.stop();self.activity_progress.place_forget()

    def cancel_markdown(self,*,quiet=False):
        if self._md_insert:
            self._md_model={};self._md_display_path=None
            self.text.configure(state='normal');self.text.delete('1.0','end');self.text.configure(state='disabled')
            self.md_outline.configure(values=[]);self.md_task_label.configure(text='')
        self._md_jobs.cancel();self._md_request=None;self._md_queued=None;self._md_insert=None
        self.md_cancel.state(['disabled'])
        self.text.configure(state='disabled')
        if not quiet:self.status.configure(text=tr('Preview canceled; press F5 to retry'))
        self._md_last_probe=time.monotonic()
        self._md_auto_suspended=not quiet
        self._sync_preview_activity()

    def _poll_markdown(self):
        self._md_poll_job=None
        try:
            self._md_jobs.reap()
            if self._md_queued and not self._md_jobs.pending and not self._md_jobs.retiring:
                context=self._md_queued
                if self._md_jobs.submit(context['request']):
                    self._md_request=context;self._md_queued=None
                    if not context['probe']: preview_diagnostic(self,'preview.worker.submitted',pid=self._md_jobs.process.pid)
            result=self._md_jobs.poll()
            if result is not None and self._md_request is not None:
                context=self._md_request;self._md_request=None
                if not context['probe']:
                    preview_diagnostic(self,'preview.worker.result',worker_error=bool(result.get('error')),
                        severity='ERROR' if result.get('error') else 'INFO',
                        error_type=result.get('error_type'),characters=len(result.get('content','')),encoding=result.get('encoding'))
                self.md_cancel.state(['disabled'])
                if 'error' in result:
                    self.status.configure(text=(tr('Automatic refresh paused; use F5') if context['probe']
                        else tr('Cannot preview file'))+': '+tr(result['error']))
                    self._md_last_probe=time.monotonic()
                    self._md_auto_suspended=True
                elif context['probe']:
                    if result['signature']!=self._md_signature:
                        self._queue_markdown(restore=self.text.yview()[0],guarded=True)
                else:
                    self._begin_markdown_result(result,context)
            if self._md_jobs.pending and time.monotonic()-self._md_jobs.started>5:
                preview_diagnostic(self,'preview.worker.timeout',severity='WARNING')
                self.cancel_markdown()
                self.status.configure(text=tr('Preview timed out; press F5 to retry'))
            if self._md_insert: self._insert_markdown_chunk()
        except (OSError,ValueError) as exc:
            preview_diagnostic(self,'preview.markdown.failed',exc=exc)
            self.cancel_markdown();self.status.configure(text=str(exc))
        if self.winfo_exists():
            self._sync_preview_activity()
            self._md_poll_job=self.after(40,self._poll_markdown)

    def _begin_markdown_result(self,result,context):
        preview_diagnostic(self,'preview.markdown.insert.start',characters=len(result.get('content','')),
                           spans=len(result.get('spans',[])),headings=len(result.get('headings',[])))
        # Do not replace the old document until the worker has succeeded.
        self._remember_markdown_position()
        if context['navigation']:
            self._md_history.append((str(self.path),context['view'],bool(self._linked_path),str(self._md_boundary)))
            self._md_history=self._md_history[-20:]
            self._linked_path=Path(context['request']['path'])
        elif context.get('back'):
            self._linked_path=Path(context['request']['path']) if context['back'][2] else None
            self._md_history.pop()
        if context.get('bookmark_boundary'):
            self._md_boundary=Path(context['bookmark_boundary'])
        elif context.get('back') and len(context['back']) > 3:
            self._md_boundary=Path(context['back'][3])
        self._md_display_path=Path(context['request']['path'])
        self._md_signature=result['signature'];self._md_model=result;self._md_folded.clear()
        self.text.configure(state='normal');self.text.delete('1.0','end')
        self._clear_markdown_table_layout()
        for tag in self.text.tag_names():
            if tag.startswith(('md_link_','md_fold_','md_diagram_')): self.text.tag_delete(tag)
        self.text.configure(state='disabled')
        self._md_insert={'result':result,'context':context,'offset':0}
        self.md_cancel.state(['!disabled'])
        self.title(tr('PFC Preview')+' — '+self._md_display_path.name)
        self.status.configure(text=tr('Rendering Markdown…'))

    def _insert_markdown_chunk(self):
        job=self._md_insert;result=job['result'];content=result['content'];offset=job['offset']
        self.text.configure(state='normal')
        self.text.insert('end',content[offset:offset+65536])
        self.text.configure(state='disabled');job['offset']+=65536
        if job['offset']<len(content): return
        self._md_insert=None
        preview_diagnostic(self,'preview.markdown.insert.complete',characters=len(content))
        self.md_cancel.state(['disabled'])
        # Text's '+Nc' modifier counts Unicode characters, unlike Tcl string
        # length / Text.count, which can count UTF-16 units. Keep Python offsets.
        self._layout_markdown_tables()
        self._apply_spans(result['spans'])
        for number,item in enumerate(result.get('links',[])):
            tag=f'md_link_{number}'
            self.text.tag_add(tag,f"1.0+{item['start']}c",f"1.0+{item['end']}c")
            self.text.tag_bind(tag,'<Control-ButtonRelease-1>',lambda e,n=number:self.follow_markdown_link(n))
            self.text.tag_bind(tag,'<Enter>',lambda e,v=item:self._describe_markdown_link(v))
        headings=result.get('headings',[])
        self.md_outline.configure(values=[('  '*max(0,h['level']-1))+h['title']+f'  [{i+1}]' for i,h in enumerate(headings)])
        self.md_outline.set(tr('Sections')+(' *' if result.get('truncated') else ''))
        self.md_outline.state(['!disabled'] if headings else ['disabled'])
        self.md_fold.state(['!disabled'] if headings else ['disabled'])
        self.md_back.state(['!disabled'] if self._md_history else ['disabled'])
        self.md_menu.delete(0,'end')
        self.md_menu.add_command(label=tr('Expand all'),command=self.markdown_expand_all)
        self.md_menu.add_command(label=tr('Markdown Source') if result.get('rendered') else tr('Rendered'),
                                 command=self.toggle_markdown_source,state='normal' if self.extension_effect else 'disabled')
        self.md_menu.add_command(label=tr('Refresh')+'  F5',command=self.load)
        self.md_menu.add_command(label=tr('Bookmarks')+'…', command=self.markdown_bookmarks,
                                 state='normal' if result.get('rendered') and not self._archive_markdown() else 'disabled')
        self.md_menu.add_command(label=tr('Forget reading position'), command=self.forget_reading_position)
        workspace_state='normal' if result.get('rendered') and not self._archive_markdown() else 'disabled'
        self.md_menu.add_command(label=tr('Find Markdown files')+'…',command=self.markdown_workspace,state=workspace_state)
        self.md_menu.add_command(label=tr('Backlinks to this document')+'…',command=lambda:self.markdown_workspace('backlinks'),state=workspace_state)
        self.md_menu.add_command(label=self._markdown_boundary_label(),state='disabled')
        for number,diagram in enumerate(result.get('diagrams',[])):
            self.md_menu.add_command(label=tr('Diagram {number} (Mermaid)…',number=number+1),
                command=lambda n=number:self._open_diagram(n))
            tag='md_diagram_'+str(number)
            first_end=result['content'].find('\n',diagram['start'])
            if first_end<0:first_end=diagram['end']
            self.text.tag_add(tag,f"1.0+{diagram['start']}c",f'1.0+{first_end}c')
            self.text.tag_configure(tag,underline=True)
            self.text.tag_bind(tag,'<Control-ButtonRelease-1>',lambda e,n=number:self._open_diagram(n))
            self.text.tag_bind(tag,'<Enter>',lambda e:self.status.configure(text=tr('Ctrl+click to render this Mermaid diagram in a preview tab')))
        self.md_menu.add_separator()
        for number,item in enumerate(result.get('links',[])[:100]):
            self.md_menu.add_command(label=item['label'][:50]+' → '+item['href'][:70],
                                     command=lambda n=number:self.follow_markdown_link(n))
        if len(result.get('links',[]))>100:
            self.md_menu.add_command(label=tr('More links: use Ctrl+click in text'),state='disabled')
        done,total=result.get('tasks',(0,0))
        self.md_task_label.configure(text=f'☑ {done}/{total}'+(' *' if result.get('truncated') else '') if total else '')
        mode=tr('Markdown rendered') if result.get('rendered') else tr('Markdown Source')
        detail=f"{mode}   {result['size']:,} bytes   {result['encoding']}"
        if result.get('truncated'): detail+='   '+tr('Loaded portion only')
        if result.get('notice'): detail+='   '+tr(result['notice'])
        if result.get('table_layout_limited'): detail+='   '+tr('Table layout limit reached; oversized tables shown as text')
        self.status.configure(text=detail)
        self.find_all()
        context=job['context']
        if context['restore'] is not None: self.text.yview_moveto(context['restore'])
        else: self.text.yview_moveto(0)
        if context['fragment']: self._jump_markdown_fragment(context['fragment'])
        elif context.get('bookmark'):
            self._restore_reading_position(context['bookmark'])
        elif context['restore'] is None and result.get('rendered'):
            saved = next((item['data'] for item in WorkflowRecords(self.config_data, 'reading_positions').read()
                          if item['data'].get('path') == str(self._md_display_path)), None)
            if saved: self._restore_reading_position(saved)

    def _clear_markdown_table_layout(self):
        tags = [tag for tag in self.text.tag_names() if tag.startswith('md_table_')]
        if tags:
            self.text.tag_delete(*tags)
        self._md_table_font_key = None

    def _layout_markdown_tables(self):
        tables = self._md_model.get('tables')
        if not tables or self._md_insert:
            return
        font = tkfont.nametofont('TkFixedFont')
        key = (tuple(sorted(font.actual().items())), font.measure('0'), font.metrics('linespace'))
        if key == self._md_table_font_key:
            return
        first_layout = self._md_table_font_key is None
        content = self._md_model['content']
        rule_width = font.measure('│')
        padding = max(3, font.measure(' '))
        measured = {'': 0}
        for number, (start, end, aligns) in enumerate(tables):
            widths = [0]*len(aligns)
            for line in content[start:end].splitlines():
                for column, value in enumerate(line.split('\t')[1::2]):
                    pixels = measured.get(value)
                    if pixels is None:
                        pixels = measured[value] = font.measure(value)
                    widths[column] = max(widths[column], pixels)
            stops, edge = [], 0
            for pixels, align in zip(widths, aligns):
                inside = edge + rule_width + padding
                anchor = pixels if align == 'right' else pixels//2 if align == 'center' else 0
                edge = inside + pixels + padding
                stops.extend((inside + anchor, align, edge, 'left'))
            tag = f'md_table_{number}'
            self.text.tag_configure(tag, tabs=tuple(stops), tabstyle='tabular')
            if first_layout:
                self.text.tag_add(tag, f'1.0+{start}c', f'1.0+{end}c')
        self._md_table_font_key = key

    def _open_diagram(self,number):
        diagrams=self._md_model.get('diagrams',[])
        if 0<=number<len(diagrams):self.host.open_diagram(diagrams[number]['source'],self.path.stem,number+1)

    def _capture_markdown_position(self):
        if (not self._md_model.get('rendered') or self._md_insert or self._archive_markdown()
                or self._md_display_path != self.path):
            raise ValueError(tr('Bookmarks are available for rendered local Markdown documents only.'))
        offset = len(self.text.get('1.0', self.text.index('@0,0')))
        data = reading_anchor(self._md_model, offset, self.text.yview()[0], self._md_signature)
        data.update(path=str(self._md_display_path), boundary=str(self._md_boundary))
        return data

    def _remember_markdown_position(self):
        if not self._md_display_path: return
        try: data = self._capture_markdown_position()
        except ValueError: return
        records = WorkflowRecords(self.config_data, 'reading_positions')
        entries = [r for r in records.read() if r['data'].get('path') != data['path']]
        records.write([{'name': self._md_display_path.name[:80], 'data': data}] + entries)

    def _restore_reading_position(self, data):
        try: kind, value, changed = resolve_reading_anchor(self._md_model, data, self._md_signature)
        except (TypeError, ValueError): return
        if kind == 'offset':
            self._expand_markdown_at(value); self.text.yview(f'1.0+{value}c')
        else: self.text.yview_moveto(value)
        if changed:
            self.status.configure(text=tr('Document changed: restored its section, or the top if the section is missing/ambiguous.'))

    def markdown_bookmarks(self):
        WorkflowPicker(self, 'Bookmarks', WorkflowRecords(self.config_data, 'markdown_bookmarks'),
                        self.save_config, self._capture_markdown_position, self.open_markdown_bookmark,
                        lambda d: str(d.get('path', ''))+'\n'+str(d.get('heading', '')))

    def open_markdown_bookmark(self, data):
        target = Path(data['path']); boundary = Path(data['boundary'])
        if target.suffix.casefold() != '.md': raise ValueError('Only Markdown bookmarks are supported.')
        if target == self._md_display_path and self._md_model.get('rendered'):
            self._restore_reading_position(data); return True
        # Exact explicit target, checked in the bounded worker. No basename
        # search, no synchronous exists/resolve call, no cloud hydration fallback.
        target.relative_to(boundary)
        self._queue_markdown(target, navigation=True, guarded=True)
        self._md_queued['request']['boundary'] = str(boundary)
        self._md_queued['bookmark_boundary'] = str(boundary)
        self._md_queued['bookmark'] = data
        return True

    def forget_reading_position(self):
        records = WorkflowRecords(self.config_data, 'reading_positions')
        records.write([r for r in records.read() if r['data'].get('path') != str(self._md_display_path)])
        self.text.yview_moveto(0); self.save_config()
        self.status.configure(text=tr('Reading position reset to the top'))

    def markdown_heading(self):
        index=self.md_outline.current();headings=self._md_model.get('headings',[])
        if 0<=index<len(headings):
            self._expand_markdown_at(headings[index]['start'])
            self.text.see(f"1.0+{headings[index]['start']}c")

    def toggle_markdown_source(self):
        target='source' if self._md_model.get('rendered') else 'rendered'
        self.markdown_var.set(next(label for label,value in self.markdown_values.items() if value==target))
        self.load()

    def markdown_fold(self):
        index=self.md_outline.current();headings=self._md_model.get('headings',[])
        if not 0<=index<len(headings):
            self.status.configure(text=tr('Choose a section first'));return
        item=headings[index]
        if index in self._md_folded: self._md_folded.remove(index)
        else: self._md_folded.add(index)
        self._update_markdown_folds()
        self.text.see(f"1.0+{item['start']}c")

    def markdown_expand_all(self):
        self._md_folded.clear()
        self._update_markdown_folds()

    def _update_markdown_folds(self):
        self.text.tag_remove('md_fold_hidden','1.0','end')
        for index in self._md_folded:
            item=self._md_model['headings'][index]
            self.text.tag_add('md_fold_hidden',f"1.0+{item['body']}c",f"1.0+{item['end']}c")
        self.text.tag_configure('md_fold_hidden',elide=True)
        self.md_fold.configure(text=tr('Expand') if self.md_outline.current() in self._md_folded else tr('Fold'))

    def _expand_markdown_at(self,offset):
        for index in list(self._md_folded):
            item=self._md_model['headings'][index]
            if item['body']<=offset<item['end']:
                self._md_folded.remove(index)
        self._update_markdown_folds()

    def _jump_markdown_fragment(self,fragment):
        def slug(value): return re.sub(r'[^\w\s-]','',value.casefold()).strip().replace(' ','-')
        matches=[i for i,h in enumerate(self._md_model.get('headings',[]))
                 if h['title']==fragment or slug(h['title'])==fragment.casefold()]
        if len(matches)==1:
            self.md_outline.current(matches[0]);self.markdown_heading()
        elif matches:
            self.status.configure(text=tr('Multiple matching headings; choose a section'))
            self.md_outline.focus_set()
        else: self.status.configure(text=tr('Heading not found in loaded content'))

    def markdown_workspace(self,mode='files',query='',fragment=''):
        if self._archive_markdown() or not self._md_model.get('rendered'):
            return 'break'
        existing=getattr(self,'_workspace_dialog',None)
        if existing is not None and existing.winfo_exists():existing.lift();return 'break'
        if self._md_insert or (self._md_request and not self._md_request.get('probe')):
            return 'break'
        self._workspace_dialog=MarkdownWorkspaceDialog(self,Path(__file__).absolute(),bool(__package__),mode,query,fragment)
        return 'break'

    def follow_markdown_link(self,number):
        loading=(self._md_request and not self._md_request['probe']) or (self._md_queued and not self._md_queued['probe'])
        if (loading or self._md_insert
                or self._md_display_path!=self.path): return 'break'
        item=self._md_model.get('links',[])[number]
        if item.get('wiki'):
            if self._archive_markdown():
                self.status.configure(text=tr('Cross-document links are disabled inside archives'));return 'break'
            wiki=wiki_destination(item['wiki'])
            return self.markdown_workspace('wiki',wiki['name'],wiki['fragment'])
        try: target,fragment=markdown_destination(self.path,self._md_boundary,item['href'])
        except (ValueError,UnicodeError) as exc:
            self.status.configure(text=tr(str(exc)));return 'break'
        if target==self.path:
            if fragment: self._jump_markdown_fragment(fragment)
            else: self.text.yview_moveto(0)
            return 'break'
        if self._archive_markdown():
            self.status.configure(text=tr('Cross-document links are disabled inside archives'));return 'break'
        self._queue_markdown(target,navigation=True,fragment=fragment)
        return 'break'

    def _describe_markdown_link(self,item):
        if item.get('wiki'):
            self.status.configure(text=tr('Ctrl+click: confirm a project folder to resolve this wiki link.'))
            return
        try:
            target,fragment=markdown_destination(self.path,self._md_boundary,item['href'])
            if self._archive_markdown():
                if target!=self.path:
                    self.status.configure(text=tr('Cross-document links are disabled inside archives'));return
                label=target.name
            else:label=str(target)
            label+=('#'+fragment if fragment else '')
            self.status.configure(text=tr('Ctrl+click: ')+label)
        except (ValueError,UnicodeError) as exc:
            self.status.configure(text=tr(str(exc))+': '+item['href'])

    def markdown_back(self):
        if not self._md_history: return 'break'
        entry=self._md_history[-1]
        self._queue_markdown(Path(entry[0]),restore=entry[1])
        self._md_queued['back']=entry
        if len(entry) > 3: self._md_queued['request']['boundary'] = entry[3]
        return 'break'

    def _copy_select_all(self,event=None):
        if self._format_active:
            if self.render_view.text:self.render_view.text.tag_add('sel','1.0','end-1c')
            return 'break'
        self.text.tag_add('sel','1.0','end-1c');return 'break'

    def _copy_preview(self,event=None):
        if self._format_active:return self.render_view.copy()
        try: value=self.text.get('sel.first','sel.last')
        except tk.TclError: return 'break'
        self.clipboard_clear();self.clipboard_append(value);return 'break'

    def apply_language(self, old_language: str, *, reload=True) -> None:
        mode = self.mode_values.get(self.mode_var.get(), self.mode_var.get())
        retranslate_widgets(self, old_language)
        self.mode_values = {tr("Auto"): "Auto", tr("Text"): "Text", tr("Hex"): "Hex"}
        self.mode_combo.configure(values=tuple(self.mode_values))
        self.mode_var.set(next(label for label, value in self.mode_values.items() if value == mode))
        markdown_mode = self.markdown_values.get(self.markdown_var.get(), "rendered")
        self.markdown_values = {tr("Markdown Source"): "source", tr("Rendered"): "rendered"}
        self.markdown_check.configure(onvalue=tr('Rendered'), offvalue=tr('Markdown Source'))
        self.markdown_var.set(next(label for label, value in self.markdown_values.items()
                                   if value == markdown_mode))
        if reload: self.load()

    def _configure_effect_fonts(self) -> None:
        base = tkfont.nametofont("TkFixedFont")
        family, size = base.cget("family"), base.cget("size")
        def heading_size(factor, extra):
            scaled = max(abs(size)+extra, round(abs(size)*factor))
            return -scaled if size < 0 else scaled
        self.effect_fonts = {
            "bold": tkfont.Font(self, family=family, size=size, weight="bold"),
            "italic": tkfont.Font(self, family=family, size=size, slant="italic"),
            "h1": tkfont.Font(self, family=family, size=heading_size(1.55,6), weight="bold"),
            "h2": tkfont.Font(self, family=family, size=heading_size(1.35,4), weight="bold"),
            "h3": tkfont.Font(self, family=family, size=heading_size(1.18,2), weight="bold"),
        }

    def apply_scale(self, _scale: float) -> None:
        self._configure_effect_fonts()
        self.apply_color_scheme(self.palette)
        self._layout_markdown_tables()
        if self._format_active:self.render_view.rescale()
        schedule_owned_idle(self,'markdown-tools',self._layout_markdown_tools)
        schedule_owned_idle(self,'find-tools',self._layout_find)
        schedule_owned_idle(self,'file-tools',self._layout_file_tools)
        if self._format_active and self.render_view.model.get('kind')=='image':
            if self.host.active_page is self:
                schedule_owned_idle(self,'image-reload',lambda:self.load() if self.host.active_page is self else None)
            else:self._loaded=False

    def apply_color_scheme(self, palette) -> None:
        self.palette = palette
        self.configure(background=palette["window"])
        self.text.configure(background=palette["content"], foreground=palette["text"],
                            insertbackground=palette["text"], selectbackground=palette["selection"],
                            selectforeground="#ffffff")
        self.text.tag_configure("match", background=palette["match"], foreground=palette["text"])
        self.text.tag_configure("current_match", background=palette["current_diff"], foreground=palette["text"])
        dark = sum(int(palette["content"][i:i + 2], 16) for i in (1, 3, 5)) < 330
        readable_check_style(self, tkfont.nametofont('TkDefaultFont'), dark, 'Preview')
        colors = {
            "syntax_keyword": "#6cb6ff" if dark else "#005cc5",
            "syntax_string": "#a5d6a7" if dark else "#116329",
            "syntax_comment": "#9aa7b0" if dark else "#66737d",
            "syntax_number": "#f2a65a" if dark else "#b35900",
            "syntax_operator": "#d2a8ff" if dark else "#7a3e9d",
            "syntax_deletion": "#ff9298" if dark else "#b42318",
            "syntax_heading": "#79c0ff" if dark else "#174f86",
            "syntax_link": "#58a6ff" if dark else "#0969da",
        }
        for tag, foreground in colors.items():
            self.text.tag_configure(tag, foreground=foreground)
        self.text.tag_configure("markdown_bold", font=self.effect_fonts["bold"])
        self.text.tag_configure("markdown_italic", font=self.effect_fonts["italic"])
        self.text.tag_configure("markdown_code", background=palette["surface_alt"],
                                foreground=colors["syntax_string"])
        self.text.tag_configure("markdown_link", foreground=colors["syntax_link"], underline=True)
        self.text.tag_configure("markdown_url", foreground=palette["muted"])
        self.text.tag_configure("markdown_quote", foreground=palette["muted"])
        self.text.tag_configure("markdown_bullet", foreground=colors["syntax_keyword"])
        self.text.tag_configure("markdown_rule", foreground=palette["border"])
        self.text.tag_configure('markdown_task',foreground=palette['text'])
        self.text.tag_configure('markdown_task_done',foreground=palette['muted'])
        for kind,light,dark_color in (('note','#e6f1fc','#243d54'),('tip','#e5f4e8','#213e30'),('warning','#fff0d5','#544025')):
            self.text.tag_configure('markdown_callout_'+kind,background=dark_color if dark else light,
                                    foreground=palette['text'],lmargin1=8,lmargin2=8,spacing1=3,spacing3=3)
        self.text.tag_configure('markdown_table', font=tkfont.nametofont('TkFixedFont'),
                                wrap='none', spacing1=0, spacing3=0)
        self.text.tag_configure('markdown_table_header', background=palette['header'], foreground=palette['header_text'])
        self.text.tag_configure('markdown_table_stripe', background=palette['surface_alt'])
        for tag in ('match', 'current_match', 'sel'):
            self.text.tag_raise(tag)
        for level in (1, 2, 3):
            self.text.tag_configure(f"markdown_h{level}", font=self.effect_fonts[f"h{level}"],
                                    foreground=colors["syntax_heading"], spacing1=8, spacing3=4)

    @property
    def path(self) -> Path:
        return self._linked_path if self._linked_path is not None else self.files[self.index]

    def set_extension_effect(self, enabled: bool) -> None:
        self.extension_effect = bool(enabled)
        self.load()

    def _apply_spans(self, spans: list[tuple[int, int, str]]) -> None:
        self._pending_spans = list(spans)
        self._apply_span_batch()

    def _apply_span_batch(self) -> None:
        self._span_job = None
        batch, self._pending_spans = (
            self._pending_spans[:SYNTAX_BATCH_SIZE],
            self._pending_spans[SYNTAX_BATCH_SIZE:])
        grouped: dict[str, list[str]] = {}
        for start, end, tag in batch:
            grouped.setdefault(tag, []).extend((f"1.0+{start}c", f"1.0+{end}c"))
        for tag, ranges in grouped.items():
            self.text.tag_add(tag, *ranges)
        if self._pending_spans and self.winfo_exists():
            self._span_job = self.after(8, self._apply_span_batch)

    def activate(self) -> None:
        self.host.activate(); self.text.focus_set()

    def _stop_folder(self):
        if self._folder_task is not None:
            self._folder_task.set()
            self._folder_task = None

    def _read_folder(self, probe=False):
        if self._folder_task is not None: return
        path = self.path
        cancel = self._folder_task = threading.Event()
        result = queue.SimpleQueue()
        if not probe:
            self.status.configure(text=tr('Scanning…  Esc cancels'))
        def worker():
            rows = []
            try:
                with os.scandir(path) as entries:
                    for entry in entries:
                        if cancel.is_set(): return
                        try: info = entry.stat(follow_symlinks=False)
                        except FileNotFoundError: continue
                        rows.append((not statlib.S_ISDIR(info.st_mode), entry.name,
                                     info.st_mtime_ns, info.st_size))
                rows.sort(key=lambda row:(row[0],row[1].casefold()))
                result.put((rows,None))
            except OSError as exc:
                result.put((None,exc))
        def poll():
            if self._folder_task is not cancel: return
            try: rows,error=result.get_nowait()
            except queue.Empty:
                schedule_owned_after(self,'folder-read',40,poll)
                return
            self._folder_task=None
            if error:
                preview_diagnostic(self,'preview.read.failed',exc=error)
                self.status.configure(text=tr('Cannot preview file')+' — '+path.name)
                return
            if probe and rows==self._signature: return
            self._signature=rows
            content = f"{tr('Folder')}: {path}\n\n" + "\n".join(
                ("       " if file else "[DIR]  ") + name for file,name,*_ in rows)
            self.text.configure(state='normal')
            self.text.delete('1.0','end');self.text.insert('1.0',content)
            self.text.configure(state='disabled')
            self.status.configure(text=tr('Folder view')+f' · {len(rows):,}')
            self.find_all()
        threading.Thread(target=worker,daemon=True,name='PFC-Folder-Preview').start()
        poll()

    def _path_signature(self):
        try:
            path = self.path
            stat = path.stat(); return stat.st_mtime_ns, stat.st_size
        except OSError:
            return None

    def _schedule_refresh(self) -> None:
        self._refresh_job = self.after(2000, self._auto_refresh)

    def _auto_refresh(self) -> None:
        self._refresh_job = None
        if self.host.active_page is not self:
            self._schedule_refresh(); return
        if self._format_jobs.pending or self._format_queued or (self._format_active and self.render_view._insert_job is not None):
            self._schedule_refresh();return
        if self._markdown_mode():
            if (not self._md_auto_suspended and not self._md_jobs.pending and not self._md_queued
                    and not self._md_insert and self._md_display_path==self.path
                    and time.monotonic()-self._md_last_probe>5 and self.focus_displayof() is not None
                    and self.focus_displayof().winfo_toplevel() is self.host
                    and not self.text.tag_ranges('sel')):
                self._md_last_probe=time.monotonic();self._queue_markdown(probe=True)
            if self.winfo_exists(): self._schedule_refresh()
            return
        if self._folder_view:
            self._read_folder(probe=True)
            self._schedule_refresh(); return
        signature = self._path_signature()
        if signature != self._signature:
            self.load()
        if self.winfo_exists(): self._schedule_refresh()

    def load(self) -> None:
        self._stop_folder()
        self._folder_view = self._plain_truncated = False
        path = self.path
        preview_diagnostic(self,'preview.load.start',path=path,mode=self.mode_values.get(self.mode_var.get(),'Auto'),
                           markdown=self.markdown_values.get(self.markdown_var.get(),'rendered'))
        if self._format_mode():
            if self._md_jobs.pending or self._md_queued:self.cancel_markdown()
            self._md_model={};self._queue_format();return
        self._cancel_format();self._format_active=False;self.render_view.pack_forget()
        self.wrap_check.state(['!disabled'])
        self.text_frame.pack(fill='both',expand=True)
        if self._markdown_mode():
            self._queue_markdown();return
        self._remember_markdown_position()
        if self._md_jobs.pending or self._md_queued: self.cancel_markdown()
        self._md_model={};self._md_insert=None;self.md_tools.pack_forget()
        self._clear_markdown_table_layout()
        for tag in self.text.tag_names():
            if tag.startswith(('md_fold_','md_link_')): self.text.tag_delete(tag)
        if self._span_job is not None:
            self.after_cancel(self._span_job); self._span_job = None
        self._pending_spans = []
        self.title(f"{tr('PFC Preview')} — {path.name}")
        self.text.configure(state="normal"); self.text.delete("1.0", "end")
        mode = self.mode_values.get(self.mode_var.get(), self.mode_var.get())
        encoding, truncated, spans = "", False, []
        try:
            if path.is_dir():
                self._folder_view = True
                self.text.configure(state="disabled")
                self.markdown_frame.pack_forget()
                self._read_folder()
                return
            else:
                with regular_preview_stream(path) as (stream,info):
                    size=info.st_size
                    sample = stream.read(4096); stream.seek(0)
                    chosen = "Text" if mode == "Text" or (mode == "Auto" and looks_text(path, sample)) else "Hex"
                    limit = TEXT_LIMIT if chosen == "Text" else HEX_LIMIT
                    data = stream.read(limit + 1)
                truncated = len(data) > limit; data = data[:limit]
                if chosen == "Text":
                    content, encoding = decode_text(data, truncated=truncated); shown_mode = tr("Text")
                    suffix = path.suffix.casefold()
                    markdown_mode = self.markdown_values.get(self.markdown_var.get(), "rendered")
                    if self.extension_effect and suffix == ".md" and markdown_mode == "rendered":
                        content, spans = render_markdown(content)
                        shown_mode = tr("Markdown rendered")
                    elif (self.extension_effect and suffix in CODE_EXTENSIONS
                          and (suffix!='.reg' or markdown_mode=='rendered')):
                        spans = syntax_spans(content, suffix)
                        shown_mode = tr("{language} syntax", language=CODE_EXTENSIONS[suffix])
                        if suffix=='.reg' and (len(content)>REG_SYNTAX_TEXT_LIMIT or len(spans)>=REG_SYNTAX_SPAN_LIMIT):
                            shown_mode += ' · '+tr('Syntax highlighting limited; text and search remain available')
                else:
                    content = render_hex(data); shown_mode = tr("Hex")
                self._plain_truncated = truncated
            self.text.insert("1.0", content)
            preview_diagnostic(self,'preview.text.insert.complete',characters=len(content),encoding=encoding,truncated=truncated)
            self._apply_spans(spans)
            show_markdown = (path.is_file() and path.suffix.casefold() in {".md", ".reg"}
                             and chosen == "Text" and self.extension_effect)
            if show_markdown:
                self.markdown_frame.pack(side="left", padx=(4, 0))
            else:
                self.markdown_frame.pack_forget()
            self._signature = (info.st_mtime_ns, size)
            detail = f"{shown_mode}   {size:,} bytes"
            if encoding: detail += f"   {encoding}"
            if truncated: detail += "   Preview truncated"
            self.status.configure(text=detail)
        except OSError as exc:
            preview_diagnostic(self,'preview.read.failed',exc=exc)
            self.text.insert("1.0", f"{tr('Cannot preview file')}:\n{exc}")
            self.status.configure(text=tr('Cannot preview file')+' — '+path.name)
        self.text.configure(state="disabled")
        self.text.tag_raise("match"); self.text.tag_raise("current_match")
        self.find_all()

    def set_wrap(self) -> None:
        self.text.configure(wrap="word" if self.wrap_var.get() else "none")
        self.render_view.set_wrap(self.wrap_var.get())

    def focus_search(self) -> str:
        self.search.focus_set(); self.search.selection_range(0, "end"); return "break"

    def find_all(self) -> None:
        if self._format_active:return
        self.text.tag_remove("match", "1.0", "end"); self.text.tag_remove("current_match", "1.0", "end")
        self.matches, self.match_index = [], -1
        needle = self.search_var.get()
        if not needle: return
        # Tk 8.6 Text.search can crash on folded text containing astral Unicode.
        # Search the complete visible document model (including folded content)
        # in Python, then use Text's Unicode-character index modifiers.
        content=self.text.get('1.0','end-1c')
        from bisect import bisect_right
        lines=_line_offsets(content)
        def text_index(offset):
            line=bisect_right(lines,offset)-1
            return self.text.index(f'{line+1}.0+{offset-lines[line]}c')
        flags=0 if self.case_var.get() else re.IGNORECASE
        for match in re.finditer(re.escape(needle),content,flags):
            a,b=match.span()
            found,end=text_index(a),text_index(b)
            self.matches.append((found,end));self.text.tag_add('match',found,end)
            if len(self.matches)>=5000:
                self.status.configure(text=tr('Showing the first 5,000 search matches'));break

    def _find(self, direction: int) -> str:
        if self._format_active:
            model=self.render_view.model
            if not self._format_searching and (self._format_queued or self._format_jobs.pending):
                self.status.configure(text=tr('Loading preview…'));return 'break'
            if model.get('kind')=='tree':
                self._search_structure(direction);return 'break'
            if self.render_view.text and self.render_view._insert_job is not None:
                # A match may be beyond the first insertion chunk. Do not clamp
                # its Text indices to the current end and report a false hit.
                if self._format_find_job is not None:self.after_cancel(self._format_find_job)
                generation=self.render_view._generation
                query=(self.search_var.get(),self.case_var.get())
                def resume():
                    self._format_find_job=None
                    if (self._format_active and self.render_view._generation==generation
                            and query==(self.search_var.get(),self.case_var.get())):self._find(direction)
                self._format_find_job=self.after(20,resume)
                self.status.configure(text=tr('Searching loaded Source…'));return 'break'
            detail=self.render_view.find(self.search_var.get(),self.case_var.get(),direction)
            if self.render_view.model.get('truncated') and detail==tr('No matches'):
                detail=tr('Not found in loaded portion; the rest of the file was not searched')
            if self.render_view.model.get('wrap_limited'):
                detail=tr('Long lines: 16K-character window; search and Copy use full loaded source')+' · '+detail
            if self.render_view.model.get('search_scope_notice'):
                detail=tr(self.render_view.model['search_scope_notice'])+' · '+detail
            if self.render_view.model.get('truncated'):detail+=' · '+tr('Loaded portion only')
            self.status.configure(text=detail);return 'break'
        query = (self.search_var.get(),self.case_var.get())
        previous_index = self.match_index if getattr(self,'_last_query',None)==query else -1
        self._last_query = query
        if previous_index == -1 and direction < 0: previous_index = 0
        partial = self._plain_truncated or self._md_model.get('truncated')
        self.find_all()
        if not self.matches:
            detail=tr('Not found in loaded portion; the rest of the file was not searched') if partial else f"{tr('No matches')}   {self.path}"
            self.status.configure(text=detail); return "break"
        self.match_index = (previous_index + direction) % len(self.matches)
        start, end = self.matches[self.match_index]
        offset=len(self.text.get('1.0',start))
        self._expand_markdown_at(offset)
        self.text.tag_remove("current_match", "1.0", "end")
        self.text.tag_add("current_match", start, end); self.text.see(start)
        self.status.configure(text=f"{tr('Match {current} of {total}', current=self.match_index + 1, total=len(self.matches))}   {self.path}")
        if len(self.matches)>=5000 or partial:
            notices=[]
            if len(self.matches)>=5000:notices.append(tr('Showing the first 5,000 search matches'))
            if partial:notices.append(tr('Loaded portion only'))
            self.status.configure(text='; '.join(notices)+' · '+self.status.cget('text'))
        return "break"

    def find_next(self) -> str: return self._find(1)
    def find_previous(self) -> str: return self._find(-1)
    def find_all_matched(self):
        if self._format_active and self.render_view.model.get('kind')=='tree':self._search_structure(1,all_matches=True)
        return 'break'

    def previous_file(self) -> None:
        if self.files:
            self.host.show(self.files, self.files[(self.index-1) % len(self.files)])

    def next_file(self) -> None:
        if self.files:
            self.host.show(self.files, self.files[(self.index+1) % len(self.files)])

    def close(self) -> None:
        self._remember_markdown_position()
        self.destroy()

    def destroy(self):
        # Also runs when construction aborts or the parent is destroyed directly.
        # ttk's Tcl autoincrement timer is not a Python after callback, and must
        # stop before its widget/interpreter disappears.
        if self.__dict__.get('_folder_task') is not None:self._stop_folder()
        progress=self.__dict__.get('activity_progress')
        if progress is not None:
            try:progress.stop()
            except tk.TclError:pass
        for name in ('_md_jobs','_format_jobs'):
            worker=self.__dict__.get(name)
            if worker is not None:worker.close()
        for name in ('_format_find_job','_format_poll','_md_poll_job','_refresh_job','_span_job'):
            job=self.__dict__.get(name)
            if job is not None:
                try:self.after_cancel(job)
                except tk.TclError:pass
                setattr(self,name,None)
        super().destroy()
        release_owned_variables(self,'mode_var','wrap_var','case_var','search_var','markdown_var')
        release_owned_fonts(self,'effect_fonts')


class PreviewWindow(tk.Toplevel):
    """One window, independent read-only documents; inactive tabs never read files."""
    MAX_TABS = 32

    def __init__(self, master, config, save_config, files, selected, extension_effect=True):
        super().__init__(master)
        self.config_data, self.save_config = config, save_config
        self.extension_effect = extension_effect
        self.pages = {}
        self.active_page = None
        self._diagram_directory=None
        # Install before any document work: a failed/slow page must not prevent
        # periodic recovery or leave its window unreachable after undocking.
        self.geometry(config.get('preview', 'geometry', fallback='1100x720'))
        self.minsize(min(640,self.winfo_screenwidth()), min(400,self.winfo_screenheight()))
        self._window_visibility=WindowVisibilityGuard(self,fit_to_monitor=True,role='F3 Preview')
        self.protocol('WM_DELETE_WINDOW', self.close)
        bar = ttk.Frame(self); bar.pack(fill='x', padx=6, pady=(4,0))
        self.document_menu = ttk.Menubutton(bar, text=tr('Open documents'))
        self.document_menu.pack(side='left')
        self.documents = tk.Menu(self.document_menu, tearoff=False, postcommand=self._document_list)
        self.document_menu.configure(menu=self.documents)
        self.path_label = ttk.Label(bar, anchor='w', width=1)
        self.path_label.pack(side='left', fill='x', expand=True, padx=8)
        ToolTip(self.path_label, lambda: str(self.active_page.path) if self.active_page else '')
        close_button = ttk.Button(bar, text=tr('Close tab'), command=self.close_tab)
        close_button.pack(side='right')
        ToolTip(close_button, lambda: tr('Close tab')+' (Ctrl+W)')
        ToolTip(self.document_menu, lambda: tr('Open documents')+' (Ctrl+Tab / Ctrl+Shift+Tab)')
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill='both', expand=True)
        self.notebook.bind('<<NotebookTabChanged>>', self._tab_changed)
        self.notebook.bind('<Button-2>', self._middle_close)
        for sequence, action in (
                ('<Escape>', self._escape), ('<Control-w>', self.close_tab),
                ('<Control-f>', lambda: self.active_page.focus_search()),
                ('<F5>', lambda: self.active_page.load()),
                ('<F3>', lambda: self.active_page.find_next()),
                ('<Shift-F3>', lambda: self.active_page.find_previous()),
                ('<Alt-Left>', lambda: self.active_page.markdown_back() if self.active_page._md_history else self.active_page.previous_file()),
                ('<Alt-Right>', lambda: self.active_page.next_file()),
                ('<Control-Tab>', lambda: self.cycle(1)),
                ('<Control-Shift-Tab>', lambda: self.cycle(-1))):
            self.bind(sequence, lambda e, fn=action: (fn(), 'break')[1])
        try:
            # X11 emits this keysym for Shift+Tab; Windows Tk may reject it.
            # An optional platform alias must never prevent document loading.
            try:
                if self.tk.call('tk', 'windowingsystem') == 'x11':
                    self.bind('<Control-ISO_Left_Tab>', lambda e: (self.cycle(-1), 'break')[1])
            except tk.TclError as exc:
                preview_diagnostic(self, 'preview.binding.unsupported', exc=exc,
                                   severity='WARNING',
                                   sequence='Control-ISO_Left_Tab')
            self.show(files, selected)
        except Exception as exc:
            preview_diagnostic(self,'preview.window.construct.failed',exc=exc)
            self.destroy()
            raise

    def __getattr__(self, name):
        # Preserve Preview's active-document interface for callers and tools.
        page = self.__dict__.get('active_page')
        if page is not None and hasattr(page, name): return getattr(page, name)
        raise AttributeError(name)

    def _document_list(self):
        self.documents.delete(0, 'end')
        for page in self.pages.values():
            self.documents.add_command(label=str(page.path), command=lambda p=page:self.notebook.select(p))

    def show(self, files, selected):
        self.open_paths(files, [selected], selected)

    def open_diagram(self,source,stem,number):
        if self._diagram_directory is None:self._diagram_directory=tempfile.TemporaryDirectory(prefix='pfc-diagrams-',ignore_cleanup_errors=True)
        safe=re.sub(r'[^\w.-]','_',stem)[:60]
        target=Path(self._diagram_directory.name)/(safe+'-diagram-'+str(number)+'.mmd')
        target.write_text(source,encoding='utf-8')
        self.open_paths([target],[target],target)

    def _escape(self):
        page = self.active_page
        if page and page._folder_task is not None:
            page._stop_folder();page._folder_view=False
            page._signature=page._path_signature()
            page.status.configure(text=tr('Preview canceled; press F5 to retry'))
        elif page and (page._md_insert or page._md_queued or page._md_request):
            page.cancel_markdown()
        elif page and page._format_active and (page._activity_busy or page.render_view._tree_revealing
                or page.render_view._expand_restore is not None or page._format_jobs.pending):
            page._cancel_format_ui()
        else:
            self.close()

    def open_paths(self, files, selected_paths, selected=None):
        from tkinter import messagebox
        selected_paths = list(selected_paths)
        if not selected_paths: return
        selected = selected or selected_paths[0]
        chosen = None
        for path in selected_paths:
            path = Path(path)
            key = os.path.normcase(os.path.abspath(path))
            page = self.pages.get(key)
            if page is None:
                if len(self.pages) >= self.MAX_TABS:
                    messagebox.showinfo(tr('PFC Preview'), tr('Close a preview tab before opening more (limit: 32).'), parent=self)
                    break
                navigation = list(files)
                if path not in navigation: navigation.append(path)
                before = set(self.notebook.winfo_children())
                try:
                    page = PreviewPage(self.notebook, self.config_data, self.save_config,
                                       navigation, path, self.extension_effect, host=self, lazy=True)
                except Exception as exc:
                    preview_diagnostic(self,'preview.page.construct.failed',exc=exc)
                    for child in set(self.notebook.winfo_children())-before: child.destroy()
                    raise
                self.pages[key] = page
                label = path.name or str(path)
                if len(label)>38: label=label[:24]+'…'+label[-10:]
                self.notebook.add(page, text=label)
                preview_diagnostic(self,'preview.tab.added',path=path,tabs=len(self.pages))
            else:
                if page._linked_path is not None or (page._md_request or {}).get('navigation') or (page._md_queued or {}).get('navigation'):
                    page.cancel_markdown(quiet=True)
                    page._linked_path=None;page._md_history.clear()
                    page._md_boundary=Path(os.path.abspath(path)).parent
                    page._loaded=False
                page.files = list(files)
                if path not in page.files: page.files.append(path)
                page.index = page.files.index(path)
            if path == selected: chosen = page
        if chosen is not None: self.notebook.select(chosen)
        self._tab_changed()
        self.activate()

    def _tab_changed(self, _event=None):
        tab = self.notebook.select()
        if not tab: return
        page = self.nametowidget(tab)
        if self.active_page is not page:
            previous = self.active_page
            if previous is not None:
                previous._remember_markdown_position()
                if previous._md_jobs.pending or previous._md_queued or previous._md_insert:
                    contexts=[c for c in (previous._md_request,previous._md_queued) if c is not None]
                    probe_only=bool(contexts) and not previous._md_insert and all(c.get('probe') for c in contexts)
                    # A background stat probe never replaced the displayed
                    # model. Cancel it without reloading/resetting folds later.
                    previous.cancel_markdown(quiet=probe_only)
                    if not probe_only:previous._loaded=False
                previous._md_jobs.close()
                if previous._format_jobs.pending or previous._format_queued or previous.render_view._tree_revealing:
                    previous._cancel_format();previous._loaded=False
                previous._format_jobs.close()
            self.active_page = page
        if not page._loaded:
            page._loaded = True
            try: page.load()
            except Exception as exc:
                preview_diagnostic(self,'preview.page.load.failed',exc=exc)
                page._loaded = False
                page.status.configure(text=tr('Cannot preview file')+' — '+tr('Diagnostics were recorded automatically. Save them from Help > Error / Warning log.'))
                raise
        self.title(getattr(page, 'page_title', tr('PFC Preview')))
        self.path_label.configure(text=str(page.path))

    def activate(self):
        self.deiconify(); self.lift(); self.focus_force()
        schedule_owned_idle(self,'preview-recover',self._window_visibility.recover)
        if self.active_page:
            page=self.active_page
            widget=(page.render_view.tree or page.render_view.text or page.render_view.canvas) if page._format_active else page.text
            if widget:widget.focus_set()

    def cycle(self, direction):
        tabs = self.notebook.tabs()
        if tabs: self.notebook.select(tabs[(tabs.index(self.notebook.select())+direction) % len(tabs)])

    def _middle_close(self, event):
        try: self.close_tab(self.nametowidget(self.notebook.tabs()[self.notebook.index(f'@{event.x},{event.y}')]))
        except tk.TclError: pass

    def close_tab(self, page=None):
        page = page or self.active_page
        if page is None: return
        if len(self.pages) == 1: self.close(); return
        self.notebook.forget(page)
        self.pages = {key:value for key,value in self.pages.items() if value is not page}
        if self.active_page is page: self.active_page = None
        page.close(); self._tab_changed()

    def apply_scale(self, scale):
        for page in self.pages.values(): page.apply_scale(scale)
        schedule_owned_idle(self,'preview-recover',self._window_visibility.recover)

    def apply_color_scheme(self, palette):
        self.configure(background=palette['window'])
        for page in self.pages.values(): page.apply_color_scheme(palette)

    def apply_language(self, old_language):
        for page in self.pages.values():
            page.apply_language(old_language, reload=page is self.active_page)
        retranslate_widgets(self, old_language)

    def set_extension_effect(self, enabled):
        self.extension_effect = enabled
        for page in self.pages.values():
            page.extension_effect = enabled
            if page is self.active_page: page.load()
            else: page._loaded = False

    def close(self):
        if not self.config_data.has_section('preview'): self.config_data.add_section('preview')
        self.config_data.set('preview', 'geometry', self.geometry())
        if self.active_page:
            self.config_data.set('preview', 'wrap', str(self.active_page.wrap_var.get()).lower())
        for page in list(self.pages.values()): page.close()
        self.pages.clear(); self.active_page = None
        if self._diagram_directory is not None:self._diagram_directory.cleanup();self._diagram_directory=None
        self.save_config(); self.destroy()
