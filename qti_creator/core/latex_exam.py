"""LaTeX ``exam`` class exporter for QTI-Creator.

Converts a parsed :class:`~qti_creator.core.model.Quiz` into a clean,
standard ``\\documentclass[a4paper,11pt,addpoints]{exam}`` document using
built-in ``exam`` environments and local macro redefinitions rather than
custom global macros.
"""

from __future__ import annotations

import hashlib
import random
import re
from typing import Dict, List, Optional, Tuple

from qti_creator.core.markdown import RE_DROPDOWN_GAP, RE_GAP, extract_hottexts
from qti_creator.core.model import (
    AssociationQuestion,
    EssayQuestion,
    FillBlankQuestion,
    HotspotQuestion,
    HottextQuestion,
    InvalidQuestion,
    InlineChoiceQuestion,
    KprimQuestion,
    MultipleChoiceQuestion,
    NumericalQuestion,
    OrderQuestion,
    Question,
    Quiz,
    Section,
    SingleChoiceQuestion,
    TrueFalseQuestion,
)

# Babel language mapping from ISO 639-1 codes used in QuizMD
_BABEL_LANGS: Dict[str, str] = {
    "en": "english",
    "de": "ngerman",
    "fr": "french",
    "it": "italian",
    "es": "spanish",
}

# Listings language mapping for common fenced code block tags
_LISTINGS_LANGS: Dict[str, str] = {
    "py": "Python",
    "python": "Python",
    "java": "Java",
    "c": "C",
    "cpp": "C++",
    "c++": "C++",
    "sh": "bash",
    "bash": "bash",
    "sql": "SQL",
    "xml": "XML",
    "html": "HTML",
    "tex": "TeX",
    "latex": "TeX",
    "r": "R",
    "perl": "Perl",
    "ruby": "Ruby",
    "php": "PHP",
}

_LATEX_ESCAPES: Dict[str, str] = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "%": r"\%",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_RE_LATEX_SPECIAL = re.compile(r"([\\{}$&%#_~^])")

# Regex for fenced code blocks: ```lang\n...\n```
_RE_FENCED_CODE = re.compile(r"```([A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL)

# Regex for display math ($$...$$ or \[...\]) and inline math ($...$ or \(...\))
_RE_MATH = re.compile(
    r"(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|(?<!\\)\$(?!\$)(?:\\.|[^$\\])+?(?<!\\)\$)"
)

# Regex for inline code `...`
_RE_INLINE_CODE = re.compile(r"`([^`]+)`")

# Regex for images ![alt](src) and links [label](url)
_RE_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_RE_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")

# Regex for bold and italic
_RE_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_RE_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)|(?<!_)_(?!_)(.+?)(?<!_)_(?!_)")

# Regex for hottext tokens { ... }
_RE_HOTTEXT_TOKEN = re.compile(r"\{(?:\*\*|\+|\-)?\s+[\s\S]*?\}")


def escape_latex(text: str) -> str:
    """Escape LaTeX special characters in plain text."""
    return _RE_LATEX_SPECIAL.sub(lambda m: _LATEX_ESCAPES[m.group(1)], text)


def _format_points(points: float) -> str:
    """Format point values cleanly for the exam class ``[points]`` argument."""
    if float(points).is_integer():
        return str(int(points))
    return f"{points:g}"


def _convert_inline_markdown(text: str) -> str:
    """Convert inline Markdown (math, code, images, links, bold, italic) to LaTeX."""
    placeholders: List[str] = []

    def _stash(latex_snippet: str) -> str:
        idx = len(placeholders)
        placeholders.append(latex_snippet)
        return f"\x00PH{idx}\x00"

    # 1. Preserve math verbatim
    text = _RE_MATH.sub(lambda m: _stash(m.group(1)), text)

    # 2. Preserve inline code
    text = _RE_INLINE_CODE.sub(
        lambda m: _stash(r"\texttt{" + escape_latex(m.group(1)) + "}"),
        text,
    )

    # 3. Images
    def _img_repl(m: re.Match) -> str:
        src = m.group(2)
        return _stash(r"\includegraphics[width=0.8\linewidth]{" + src + "}")

    text = _RE_IMAGE.sub(_img_repl, text)

    # 4. Links
    def _link_repl(m: re.Match) -> str:
        label = escape_latex(m.group(1))
        url = m.group(2)
        return _stash(r"\href{" + url + "}{" + label + "}")

    text = _RE_LINK.sub(_link_repl, text)

    # 5. Bold and italic (process before escaping so markers are intact,
    #    then escape inner content while restoring nested placeholders)
    def _bold_repl(m: re.Match) -> str:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        return _stash(r"\textbf{" + _escape_preserving_placeholders(inner) + "}")

    text = _RE_BOLD.sub(_bold_repl, text)

    def _italic_repl(m: re.Match) -> str:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        return _stash(r"\emph{" + _escape_preserving_placeholders(inner) + "}")

    text = _RE_ITALIC.sub(_italic_repl, text)

    # 6. Escape remaining plain text
    text = _escape_preserving_placeholders(text)

    # 7. Restore placeholders (iterate in reverse in case of nesting)
    for idx in range(len(placeholders) - 1, -1, -1):
        text = text.replace(f"\x00PH{idx}\x00", placeholders[idx])

    return text


def _escape_preserving_placeholders(text: str) -> str:
    """Escape LaTeX characters while leaving ``\\x00PH<n>\\x00`` tokens intact."""
    parts = re.split(r"(\x00PH\d+\x00)", text)
    out = []
    for part in parts:
        if part.startswith("\x00PH") and part.endswith("\x00"):
            out.append(part)
        else:
            out.append(escape_latex(part))
    return "".join(out)


def _render_markdown_table(lines: List[str]) -> str:
    """Convert a Markdown pipe table into a LaTeX ``booktabs`` tabular."""
    rows: List[List[str]] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        cells = [c.strip() for c in stripped.split("|")]
        rows.append(cells)

    if len(rows) < 2:
        return "\n".join(_convert_inline_markdown(l) for l in lines)

    header = rows[0]
    body = rows[2:] if all(re.match(r"^:?-{2,}:?$", c) for c in rows[1] if c) else rows[1:]
    ncols = len(header)
    col_spec = "l" * ncols

    out = [
        r"\begin{center}",
        r"\begin{tabular}{" + col_spec + "}",
        r"\toprule",
        " & ".join(r"\textbf{" + _convert_inline_markdown(c) + "}" for c in header) + r" \\",
        r"\midrule",
    ]
    for row in body:
        padded = (row + [""] * ncols)[:ncols]
        out.append(" & ".join(_convert_inline_markdown(c) for c in padded) + r" \\")
    out.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])
    return "\n".join(out)


def markdown_to_latex(text: str) -> str:
    """Convert block-level and inline Markdown text to LaTeX."""
    if not text:
        return ""

    # Stash fenced code blocks first so their contents are never touched
    code_blocks: List[str] = []

    def _stash_code(m: re.Match) -> str:
        lang_raw = (m.group(1) or "").strip().lower()
        code = m.group(2).rstrip("\n")
        lang = _LISTINGS_LANGS.get(lang_raw)
        opt = f"[language={lang}]" if lang else ""
        snippet = f"\\begin{{lstlisting}}{opt}\n{code}\n\\end{{lstlisting}}"
        idx = len(code_blocks)
        code_blocks.append(snippet)
        return f"\n\x00CODE{idx}\x00\n"

    text = _RE_FENCED_CODE.sub(_stash_code, text)

    lines = text.splitlines()
    out: List[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Stashed code block
        if stripped.startswith("\x00CODE") and stripped.endswith("\x00"):
            idx = int(stripped[5:-1])
            out.append(code_blocks[idx])
            i += 1
            continue

        # Blank line
        if not stripped:
            out.append("")
            i += 1
            continue

        # Markdown pipe table
        if (
            "|" in stripped
            and i + 1 < n
            and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1])
            and "-" in lines[i + 1]
        ):
            table_lines = [line]
            i += 1
            while i < n and "|" in lines[i] and lines[i].strip():
                table_lines.append(lines[i])
                i += 1
            out.append(_render_markdown_table(table_lines))
            continue

        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            out.append(r"\begin{itemize}")
            while i < n and re.match(r"^\s*[-*]\s+", lines[i]):
                item_text = re.sub(r"^\s*[-*]\s+", "", lines[i])
                out.append(r"  \item " + _convert_inline_markdown(item_text))
                i += 1
            out.append(r"\end{itemize}")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            out.append(r"\begin{enumerate}")
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i])
                out.append(r"  \item " + _convert_inline_markdown(item_text))
                i += 1
            out.append(r"\end{enumerate}")
            continue

        # Heading inside prompt
        m_head = re.match(r"^#{1,6}\s+(.*)$", stripped)
        if m_head:
            out.append(r"\textbf{" + _convert_inline_markdown(m_head.group(1)) + "}")
            i += 1
            continue

        out.append(_convert_inline_markdown(line))
        i += 1

    return "\n".join(out).strip()


def _render_feedback_solution(q: Question, extra_notes: Optional[List[str]] = None) -> str:
    """Render feedback and/or extra grading notes inside a ``solution`` environment."""
    parts: List[str] = []
    if extra_notes:
        parts.extend(extra_notes)
    if q.feedback:
        parts.append(markdown_to_latex(q.feedback))
    if not parts:
        return ""
    body = "\n\n".join(parts)
    return f"\\begin{{solution}}\n{body}\n\\end{{solution}}"


def _render_single_choice(q: SingleChoiceQuestion) -> str:
    lines = [
        markdown_to_latex(q.prompt),
        r"{\checkboxchar{$\bigcirc$}\checkedchar{$\bullet$}%",
        r"\begin{checkboxes}",
    ]
    for c in q.choices:
        cmd = r"\CorrectChoice" if c.is_correct else r"\choice"
        lines.append(f"  {cmd} {_convert_inline_markdown(c.text)}")
    lines.append(r"\end{checkboxes}}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_multiple_choice(q: MultipleChoiceQuestion) -> str:
    lines = [
        markdown_to_latex(q.prompt),
        r"\begin{checkboxes}",
    ]
    for c in q.choices:
        cmd = r"\CorrectChoice" if c.is_correct else r"\choice"
        lines.append(f"  {cmd} {_convert_inline_markdown(c.text)}")
    lines.append(r"\end{checkboxes}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_true_false(q: TrueFalseQuestion) -> str:
    lines = [
        markdown_to_latex(q.prompt),
        "",
        r"{\checkboxchar{$\bigcirc$}\checkedchar{$\bullet$}%",
        r"\begin{oneparcheckboxes}",
    ]
    for c in q.choices:
        cmd = r"\CorrectChoice" if c.is_correct else r"\choice"
        lines.append(f"  {cmd} {_convert_inline_markdown(c.text)}")
    lines.append(r"\end{oneparcheckboxes}}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_kprim(q: KprimQuestion) -> str:
    lines = [
        markdown_to_latex(q.prompt),
        "",
        r"\begin{center}",
        r"\begin{tabular}{p{0.75\linewidth}cc}",
        r"\toprule",
        r"\textbf{Statement} & \textbf{+} & \textbf{$-$} \\",
        r"\midrule",
    ]
    for stmt in q.statements:
        text = _convert_inline_markdown(stmt.text)
        if stmt.is_correct:
            plus_cell = r"\ifprintanswers$\blacksquare$\else$\Box$\fi"
            minus_cell = r"$\Box$"
        else:
            plus_cell = r"$\Box$"
            minus_cell = r"\ifprintanswers$\blacksquare$\else$\Box$\fi"
        lines.append(f"{text} & {plus_cell} & {minus_cell} \\\\")
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_essay(q: EssayQuestion, essay_space: str = "4cm") -> str:
    lines = [markdown_to_latex(q.prompt)]
    body = markdown_to_latex(q.feedback) if q.feedback else ""
    lines.append(f"\\begin{{solutionordottedlines}}[{essay_space}]")
    if body:
        lines.append(body)
    lines.append(r"\end{solutionordottedlines}")
    return "\n".join(lines)


def _render_fill_blank(q: FillBlankQuestion) -> str:
    gap_iter = iter(q.gaps)
    alt_notes: List[str] = []

    # Replace {{...}} with temporary placeholders before markdown_to_latex
    gap_latex: List[str] = []

    def _replace_gap(m: re.Match) -> str:
        gap = next(gap_iter, None)
        if gap is None:
            return m.group(0)
        ans = escape_latex(gap.expected_value)
        width_cm = max(2.0, min(6.0, len(gap.expected_value) * 0.25 + 1.0))
        snippet = f"\\fillin[{ans}][{width_cm:.1f}cm]"
        if gap.alternatives:
            alts = ", ".join(escape_latex(a) for a in gap.alternatives)
            alt_notes.append(f"Alternative accepted answers for ``{ans}'': {alts}")
        idx = len(gap_latex)
        gap_latex.append(snippet)
        return f"GAPPLACEHOLDER{idx}END"

    prompt_with_tokens = RE_GAP.sub(_replace_gap, q.prompt)
    rendered = markdown_to_latex(prompt_with_tokens)
    for idx, snippet in enumerate(gap_latex):
        rendered = rendered.replace(f"GAPPLACEHOLDER{idx}END", snippet)

    lines = [rendered]
    sol = _render_feedback_solution(q, extra_notes=alt_notes or None)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_inline_choice(q: InlineChoiceQuestion) -> str:
    gap_iter = iter(q.gaps)
    gap_latex: List[str] = []

    def _replace_gap(m: re.Match) -> str:
        gap = next(gap_iter, None)
        if gap is None:
            return m.group(0)
        correct = next((c.text for c in gap.choices if c.is_correct), "")
        opts = " / ".join(_convert_inline_markdown(c.text) for c in gap.choices)
        snippet = f"\\fillin[{escape_latex(correct)}] (\\textit{{{opts}}})"
        idx = len(gap_latex)
        gap_latex.append(snippet)
        return f"INLINEPLACEHOLDER{idx}END"

    prompt_with_tokens = RE_DROPDOWN_GAP.sub(_replace_gap, q.prompt)
    rendered = markdown_to_latex(prompt_with_tokens)
    for idx, snippet in enumerate(gap_latex):
        rendered = rendered.replace(f"INLINEPLACEHOLDER{idx}END", snippet)

    lines = [rendered]
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_hottext(q: HottextQuestion) -> str:
    hottext_tokens = extract_hottexts(q.prompt)
    item_map = {
        ht[2]: q.items[idx]
        for idx, ht in enumerate(hottext_tokens)
        if idx < len(q.items)
    }
    ht_latex: List[str] = []

    def _replace_ht(m: re.Match) -> str:
        raw = m.group(0)
        item = item_map.get(raw)
        if item is None:
            return raw
        inner = _convert_inline_markdown(item.text)
        if item.is_correct:
            snippet = f"\\fbox{{\\ifprintanswers\\textbf{{{inner}}}\\else {inner}\\fi}}"
        else:
            snippet = f"\\fbox{{{inner}}}"
        idx = len(ht_latex)
        ht_latex.append(snippet)
        return f"HOTTEXTPLACEHOLDER{idx}END"

    prompt_with_tokens = _RE_HOTTEXT_TOKEN.sub(_replace_ht, q.prompt)
    rendered = markdown_to_latex(prompt_with_tokens)
    for idx, snippet in enumerate(ht_latex):
        rendered = rendered.replace(f"HOTTEXTPLACEHOLDER{idx}END", snippet)

    lines = [rendered]
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_numerical(q: NumericalQuestion) -> str:
    ans_str = f"{q.answer:g}"
    lines = [
        markdown_to_latex(q.prompt),
        "",
        f"Answer: \\fillin[{ans_str}][3cm]",
    ]
    extra = [f"Accepted tolerance: $\\pm {q.tolerance:g}$."] if q.tolerance > 0 else None
    sol = _render_feedback_solution(q, extra_notes=extra)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_order(q: OrderQuestion, shuffle_default: bool = True) -> str:
    indexed = list(enumerate(q.items, start=1))
    should_shuffle = shuffle_default if q.shuffle is None else q.shuffle
    if should_shuffle and len(indexed) > 1:
        seed_bytes = hashlib.sha256(q.identifier.encode("utf-8")).digest()
        rng = random.Random(int.from_bytes(seed_bytes[:8], "big"))
        rng.shuffle(indexed)
        # Ensure it's not accidentally in exact canonical order when possible
        if [rank for rank, _ in indexed] == list(range(1, len(indexed) + 1)):
            indexed[0], indexed[1] = indexed[1], indexed[0]

    lines = [
        markdown_to_latex(q.prompt),
        "",
        r"\begin{itemize}",
    ]
    for rank, item in indexed:
        lines.append(
            f"  \\item[] \\fillin[{rank}][1cm] {_convert_inline_markdown(item.text)}"
        )
    lines.append(r"\end{itemize}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_association(q: AssociationQuestion) -> str:
    ncols = len(q.targets)
    col_spec = "p{0.35\\linewidth}" + "c" * ncols
    header = (
        r"\textbf{Item} & "
        + " & ".join(
            r"\textbf{" + _convert_inline_markdown(t.text) + "}" for t in q.targets
        )
        + r" \\"
    )
    lines = [
        markdown_to_latex(q.prompt),
        "",
        r"\begin{center}",
        r"\begin{tabular}{" + col_spec + "}",
        r"\toprule",
        header,
        r"\midrule",
    ]
    for item in q.items:
        target_set = set(item.target_ids)
        cells = [
            r"\ifprintanswers$\blacksquare$\else$\Box$\fi"
            if t.identifier in target_set
            else r"$\Box$"
            for t in q.targets
        ]
        lines.append(
            f"{_convert_inline_markdown(item.text)} & " + " & ".join(cells) + r" \\"
        )
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_hotspot(q: HotspotQuestion) -> str:
    lines = [
        markdown_to_latex(q.prompt),
        "",
        r"\begin{center}",
        r"\begin{tikzpicture}",
        f"  \\node[anchor=south west,inner sep=0] (img) at (0,0) {{\\includegraphics[width=0.8\\linewidth]{{{q.image_src}}}}};",
        r"  \begin{scope}[x={(img.south east)},y={(img.north west)}]",
    ]
    correct_labels: List[str] = []
    for idx, region in enumerate(q.regions):
        label = region.author_label or chr(ord("A") + (idx % 26))
        if region.correct:
            correct_labels.append(escape_latex(label))
        style_exam = "draw=black, thick"
        style_ans = "draw=red, very thick, fill=red, fill opacity=0.2" if region.correct else "draw=gray, dashed"
        if region.unit == "pct":
            if region.shape == "rect":
                x1, y1, x2, y2 = region.coordinates
                lx1, ly1 = x1 / 100.0, 1.0 - y2 / 100.0
                lx2, ly2 = x2 / 100.0, 1.0 - y1 / 100.0
                cx, cy = (lx1 + lx2) / 2.0, (ly1 + ly2) / 2.0
                lines.append(
                    f"    \\ifprintanswers \\draw[{style_ans}] ({lx1:.3f},{ly1:.3f}) rectangle ({lx2:.3f},{ly2:.3f}); "
                    f"\\else \\draw[{style_exam}] ({lx1:.3f},{ly1:.3f}) rectangle ({lx2:.3f},{ly2:.3f}); \\fi"
                )
                lines.append(
                    f"    \\node[fill=white, inner sep=1pt, font=\\small\\bfseries] at ({cx:.3f},{cy:.3f}) {{{escape_latex(label)}}};"
                )
            elif region.shape == "circle":
                cx_p, cy_p, r_p = region.coordinates
                cx, cy, r = cx_p / 100.0, 1.0 - cy_p / 100.0, r_p / 100.0
                lines.append(
                    f"    \\ifprintanswers \\draw[{style_ans}] ({cx:.3f},{cy:.3f}) circle ({r:.3f}); "
                    f"\\else \\draw[{style_exam}] ({cx:.3f},{cy:.3f}) circle ({r:.3f}); \\fi"
                )
                lines.append(
                    f"    \\node[fill=white, inner sep=1pt, font=\\small\\bfseries] at ({cx:.3f},{cy:.3f}) {{{escape_latex(label)}}};"
                )
        else:
            # Pixel coordinates: note in comment since image pixel dims aren't known without loading image
            lines.append(
                f"    % Region {escape_latex(label)} ({region.shape}, px): {region.coordinates}"
            )
    lines.extend([r"  \end{scope}", r"\end{tikzpicture}", r"\end{center}"])

    extra = [f"Correct region(s): {', '.join(correct_labels)}."] if correct_labels else None
    sol = _render_feedback_solution(q, extra_notes=extra)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_question_body(
    q: Question,
    *,
    essay_space: str = "4cm",
    include_hints: bool = False,
    shuffle_default: bool = True,
) -> str:
    if isinstance(q, SingleChoiceQuestion):
        body = _render_single_choice(q)
    elif isinstance(q, MultipleChoiceQuestion):
        body = _render_multiple_choice(q)
    elif isinstance(q, TrueFalseQuestion):
        body = _render_true_false(q)
    elif isinstance(q, KprimQuestion):
        body = _render_kprim(q)
    elif isinstance(q, EssayQuestion):
        body = _render_essay(q, essay_space=essay_space)
    elif isinstance(q, FillBlankQuestion):
        body = _render_fill_blank(q)
    elif isinstance(q, InlineChoiceQuestion):
        body = _render_inline_choice(q)
    elif isinstance(q, HottextQuestion):
        body = _render_hottext(q)
    elif isinstance(q, NumericalQuestion):
        body = _render_numerical(q)
    elif isinstance(q, OrderQuestion):
        body = _render_order(q, shuffle_default=shuffle_default)
    elif isinstance(q, AssociationQuestion):
        body = _render_association(q)
    elif isinstance(q, HotspotQuestion):
        body = _render_hotspot(q)
    else:
        body = markdown_to_latex(q.prompt)

    if include_hints and q.hint:
        body += f"\n\n\\emph{{Hint:}} {markdown_to_latex(q.hint)}"
    return body


def quiz_to_latex_exam(
    quiz: Quiz,
    *,
    include_answers: bool = False,
    include_hints: bool = False,
    essay_space: str = "4cm",
    preamble_file: Optional[str] = "preamble.tex",
) -> str:
    """Render a :class:`Quiz` to a standalone LaTeX ``exam`` class document."""
    babel_lang = _BABEL_LANGS.get((quiz.language or "en").strip().lower(), "english")
    has_hotspot = any(isinstance(q, HotspotQuestion) for q in quiz.questions)

    preamble: List[str] = [
        r"\documentclass[a4paper,11pt,addpoints]{exam}",
        r"\printanswers" if include_answers else r"% \printanswers  % Uncomment to print solutions",
        "",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage[T1]{fontenc}",
        f"\\usepackage[{babel_lang}]{{babel}}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{graphicx}",
        r"\usepackage{booktabs}",
        r"\usepackage{listings}",
        r"\usepackage[hidelinks]{hyperref}",
    ]
    if has_hotspot:
        preamble.append(r"\usepackage{tikz}")

    preamble.extend(
        [
            "",
            r"\checkboxchar{$\Box$}",
            r"\checkedchar{$\blacksquare$}",
            r"\pointsinrightmargin",
            r"\boxedpoints",
            r"\lstset{basicstyle=\small\ttfamily,columns=flexible,keepspaces=true,breaklines=true}",
            "",
            f"\\title{{{escape_latex(quiz.title)}}}",
            r"\date{}",
            "",
        ]
    )
    if preamble_file:
        preamble.extend(
            [
                f"\\IfFileExists{{{preamble_file}}}{{\\input{{{preamble_file}}}}}{{\\typeout{{Notice: {preamble_file} not found; using default exam layout.}}}}",
                "",
            ]
        )
    preamble.extend(
        [
            r"\begin{document}",
            r"\maketitle",
            "",
        ]
    )

    if quiz.description:
        preamble.append(markdown_to_latex(quiz.description))
        preamble.append("")

    preamble.extend(
        [
            r"\begin{center}",
            r"\gradetable[h][questions]",
            r"\end{center}",
            "",
            r"\begin{questions}",
            "",
        ]
    )

    body_lines: List[str] = []
    valid_sections: List[Section] = [
        s for s in quiz.sections if any(not isinstance(q, InvalidQuestion) for q in s.questions)
    ]
    use_parts = len(valid_sections) > 1

    for section in valid_sections:
        valid_qs = [q for q in section.questions if not isinstance(q, InvalidQuestion)]
        if use_parts:
            sec_title = escape_latex(section.title or "Section")
            body_lines.append(f"\\titledquestion{{{sec_title}}}")
            if section.description:
                body_lines.append(markdown_to_latex(section.description))
            body_lines.append(r"\begin{parts}")
            for q in valid_qs:
                pts = _format_points(q.points)
                body_lines.append(f"\\part[{pts}]")
                body_lines.append(
                    _render_question_body(
                        q,
                        essay_space=essay_space,
                        include_hints=include_hints,
                        shuffle_default=quiz.shuffle,
                    )
                )
                body_lines.append("")
            body_lines.append(r"\end{parts}")
            body_lines.append("")
        else:
            for q in valid_qs:
                pts = _format_points(q.points)
                if q.title and not q.prompt.strip().startswith(q.title.rstrip(".")):
                    body_lines.append(f"\\titledquestion{{{escape_latex(q.title)}}}[{pts}]")
                else:
                    body_lines.append(f"\\question[{pts}]")
                body_lines.append(
                    _render_question_body(
                        q,
                        essay_space=essay_space,
                        include_hints=include_hints,
                        shuffle_default=quiz.shuffle,
                    )
                )
                body_lines.append("")

    footer = [
        r"\end{questions}",
        r"\end{document}",
        "",
    ]
    return "\n".join(preamble + body_lines + footer)
