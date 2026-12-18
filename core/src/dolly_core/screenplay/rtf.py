"""Spike: Scrivener screenplay RTF <-> Dolly Screenplay elements, with byte offsets for splicing.

Scrivener's built-in Screenplay format marks element types only by paragraph geometry (no named styles), so we map
(left indent, right indent, alignment) signatures to element types, then refine by content (scene headings, shots).
"""
import re

CP1252 = lambda h: bytes([int(h, 16)]).decode("cp1252")
SKIP_DESTS = {"fonttbl", "colortbl", "expandedcolortbl", "stylesheet", "info", "*"}

# (li, ri, alignment) -> element, for Scrivener's built-in "Screenplay" script format
SIGNATURES = {
    (720, -720, "l"): "action",          # also scene headings and shots; refined below
    (3600, -360, "l"): "character",
    (2160, 1440, "l"): "dialogue",
    (2880, 2160, "l"): "parenthetical",
}
HEADING = re.compile(r"^(INT|EXT|INT\./EXT|EXT\./INT|I/E)[\. ]", re.I)
TRANSITION = re.compile(r"(CUT TO|FADE (IN|OUT)|DISSOLVE TO|SMASH CUT|MATCH CUT)[:\.]?$", re.I)


def paragraphs(rtf: str):
    """Yield dicts: text, props, start, end (byte offsets in rtf covering the paragraph's content and its break)."""
    i, n, depth = 0, len(rtf), 0
    skip_depth = None
    props = {"li": 0, "ri": 0, "sb": 0, "align": "l"}
    buf, start, uc, pending_skip = [], None, 1, 0
    out = []

    def flush(end):
        nonlocal buf, start
        text = "".join(buf)
        out.append({"text": text, "props": dict(props), "start": start if start is not None else end, "end": end})
        buf, start = [], None

    while i < n:
        c = rtf[i]
        if c == "{":
            depth += 1
            m = re.match(r"\{\\(\*|[a-z]+)", rtf[i:])
            if skip_depth is None and m and m.group(1) in SKIP_DESTS:
                skip_depth = depth
            i += 1; continue
        if c == "}":
            if skip_depth == depth: skip_depth = None
            depth -= 1; i += 1; continue
        if skip_depth is not None:
            i += 1; continue
        if c == "\\":
            nxt = rtf[i + 1] if i + 1 < n else ""
            if nxt in "\\{}":
                if start is None: start = i
                buf.append(nxt); i += 2; continue
            if nxt == "\n":                      # Cocoa RTF: backslash-newline == \par
                flush(i + 2); i += 2; continue
            if nxt == "'":
                if start is None: start = i
                buf.append(CP1252(rtf[i + 2:i + 4])); i += 4; continue
            m = re.match(r"\\([a-z]+)(-?\d+)? ?", rtf[i:])
            if not m: i += 1; continue
            word, arg = m.group(1), m.group(2)
            i += len(m.group(0))
            if word == "par": flush(i)
            elif word == "pard": props = {"li": 0, "ri": 0, "sb": 0, "align": "l"}
            elif word in ("li", "ri", "sb"): props[word] = int(arg)
            elif word in ("qc", "qr", "ql", "qj"): props["align"] = word[1]
            elif word == "tab":
                if start is None: start = i - len(m.group(0))
                buf.append("\t")
            elif word == "uc": uc = int(arg)
            elif word == "u":
                if start is None: start = i - len(m.group(0))
                buf.append(chr(int(arg) % 65536)); i += uc
            continue
        if c in "\r\n":
            i += 1; continue
        if start is None: start = i
        buf.append(c); i += 1
    if buf: flush(n)
    return out


def elements(rtf: str):
    """Paragraphs -> screenplay elements (Scrivener placeholders like <$ScrKeepWithNext> stripped)."""
    els = []
    for p in paragraphs(rtf):
        keep = "<$ScrKeepWithNext>" in p["text"]
        text = re.sub(r"<\$Scr[A-Za-z]+>", "", p["text"]).strip()
        if not text: continue
        pr = p["props"]
        kind = SIGNATURES.get((pr["li"], pr["ri"], pr["align"]))
        if pr["align"] == "r": kind = "transition"
        if kind == "action" and pr["sb"] >= 480:
            # Screenplay format: scene headings and shots both get 24pt space before; headings keep-with-next
            kind = "scene_heading" if keep else "shot"
        lint = []
        if kind == "shot" and HEADING.match(text): lint.append("reads like a scene heading but is formatted as a shot")
        if kind == "action" and text.isupper() and len(text) < 60: lint.append("all-caps action line; maybe a shot?")
        els.append({"type": kind or f"unknown{pr}", "text": text, "start": p["start"], "end": p["end"], "lint": lint})
    return els


def scenes(els):
    """Group elements into scenes by scene headings. Anything before the first heading is scene 0 ('preamble')."""
    out, cur = [], {"heading": None, "elements": []}
    for e in els:
        if e["type"] == "scene_heading":
            if cur["heading"] or cur["elements"]: out.append(cur)
            cur = {"heading": e["text"], "elements": []}
        cur["elements"].append(e)
    out.append(cur)
    return out


# ---------- writing ----------
PARD = {
    "scene_heading": r"\pard\li720\ri-720\sl-240\sb480\pardirnatural\partightenfactor0",
    "action": r"\pard\li720\ri-720\sl-240\sb240\pardirnatural\partightenfactor0",
    "shot": r"\pard\li720\ri-720\sl-240\sb480\pardirnatural\partightenfactor0",
    "character": r"\pard\li3600\ri-360\sl-240\sb240\pardirnatural\partightenfactor0",
    "dialogue": r"\pard\li2160\ri1440\sl-240\pardirnatural\partightenfactor0",
    "parenthetical": r"\pard\li2880\ri2160\sl-240\pardirnatural\partightenfactor0",
    "transition": r"\pard\qr\li720\ri-720\sl-240\sb240\pardirnatural\partightenfactor0",
}
KEEP_WITH_NEXT = {"scene_heading", "character", "parenthetical"}


def rtf_escape(s: str) -> str:
    out = []
    for ch in s:
        if ch in "\\{}": out.append("\\" + ch)
        elif ch == "\t": out.append("\\tab ")
        elif ord(ch) < 128: out.append(ch)
        else:
            try: out.append("\\'%02x" % ch.encode("cp1252")[0])
            except UnicodeEncodeError: out.append("\\uc0\\u%d " % (ord(ch) if ord(ch) < 32768 else ord(ch) - 65536))
    return "".join(out)


def render(els) -> str:
    """Elements -> RTF paragraphs in Scrivener's Screenplay geometry. Each paragraph is self-contained (own \\pard and
    character formatting), so it can be spliced anywhere in the document."""
    parts = []
    for e in els:
        tag = "<$ScrKeepWithNext>" if e["type"] in KEEP_WITH_NEXT else ""
        parts.append(PARD[e["type"]] + "\n\\f0\\fs24 \\cf0 " + tag + rtf_escape(e["text"]) + "\\\n")
    return "".join(parts)


def splice_scene(rtf: str, scene, new_els) -> str:
    """Replace one scene's paragraphs (from its first element's \\pard to its last element's break) with new_els.
    Everything outside that byte range is left untouched."""
    first, last = scene["elements"][0], scene["elements"][-1]
    a = rtf.rfind("\\pard", 0, first["start"])        # include the paragraph's own \pard if it starts this run
    between = rtf[a:first["start"]] if a != -1 else ""
    a = a if a != -1 and "\\\n" not in between else first["start"]
    return rtf[:a] + render(new_els) + rtf[last["end"]:]


PARD_LINE = re.compile(r"\\pard[^\n]*\n")
KEEP_TAG = "<$ScrKeepWithNext>"


def splice_element(rtf: str, el: dict, new_type: str, new_text: str) -> str:
    """Change one paragraph's element type and/or text, leaving every other byte alone.

    Scrivener's consecutive paragraphs often share one ``\\pard`` (paragraph formatting carries over until the next
    one), so a type change gives this paragraph its own ``\\pard`` and then restores the original one for the
    paragraphs after it. Character formatting is untouched (it isn't re-emitted)."""
    start, end = el["start"], el["end"]
    body = rtf[start:end]
    brk = "\\\n" if body.endswith("\\\n") else ""
    if brk:
        body = body[:-len(brk)]
    keep = (KEEP_TAG in body) if new_type == el["type"] else (new_type in KEEP_WITH_NEXT)
    new_body = (KEEP_TAG if keep else "") + rtf_escape(new_text)
    if new_type == el["type"]:
        return rtf[:start] + new_body + brk + rtf[end:]
    pards = list(PARD_LINE.finditer(rtf, 0, start))
    if not pards:
        raise ValueError("no paragraph formatting before this element")
    m = pards[-1]
    own = "\\\n" not in rtf[m.end():start]                    # this paragraph starts its own \pard run
    head = (rtf[:m.start()] + PARD[new_type] + "\n" + rtf[m.end():start]) if own else (rtf[:start] + PARD[new_type] + "\n")
    rest = rtf[end:]
    restore = "" if rest.lstrip().startswith("\\pard") or not rest.strip(" \n}") else m.group(0)
    return head + new_body + brk + restore + rest
