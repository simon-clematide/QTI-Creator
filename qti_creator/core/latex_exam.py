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
from typing import Dict, List, Optional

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

# Regex for images ![alt](src), optionally with =WxH size suffix and/or "title"
_RE_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+=[^)\s]+)?(?:\s+\"[^\"]*\")?\)")
_RE_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")

# Regex for bold and italic
_RE_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_RE_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)|(?<!_)_(?!_)(.+?)(?<!_)_(?!_)")

# Regex for hottext tokens { ... }
_RE_HOTTEXT_TOKEN = re.compile(r"\{(?:\*\*|\+|\-)?\s+[\s\S]*?\}")


# Response symbols (sized consistently across choice, Kprim, match, and hotspot)
_SYM_CHECKBOX_EMPTY = r"\raisebox{-0.15ex}{\scalebox{1.35}{$\Box$}}"
_SYM_CHECKBOX_FILLED = r"\raisebox{-0.15ex}{\scalebox{1.35}{$\blacksquare$}}"
_SYM_RADIO_EMPTY = r"$\bigcirc$"
_SYM_RADIO_FILLED = r"$\bullet$"

# Localized UI labels for paper exams
_LABELS: Dict[str, Dict[str, str]] = {
    "en": {
        "point": "point",
        "points": "points",
        "answer": "Answer",
        "hint": "Hint",
        "statement": "Statement",
        "item": "Item",
    },
    "de": {
        "point": "Punkt",
        "points": "Punkte",
        "answer": "Antwort",
        "hint": "Hinweis",
        "statement": "Aussage",
        "item": "Element",
    },
}

# Standardized paper response instructions (localized, disableable)
_RESPONSE_INSTRUCTIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "sc": "Select exactly one answer.",
        "mc": "Select all correct answers.",
        "kprim": "Mark each statement as true (+) or false ($-$).",
        "inline_choice": "Enter one of the given options in each blank.",
        "hottext": "Underline all correct highlighted segments.",
        "order": "Number the items in the correct order, starting with 1.",
        "match_single": "Select exactly one category per row.",
        "match_multiple": "Select all applicable categories per row.",
        "drag_single": "Assign each item to one category.",
        "drag_multiple": "Assign each item to all applicable categories.",
        "hotspot_single": "Select exactly one region.",
        "hotspot_multiple": "Select all correct regions.",
    },
    "de": {
        "sc": "Wählen Sie genau eine Antwort.",
        "mc": "Wählen Sie alle richtigen Antworten.",
        "kprim": "Markieren Sie jede Aussage als richtig (+) oder falsch ($-$).",
        "inline_choice": "Wählen Sie jeweils eine der angegebenen Optionen.",
        "hottext": "Unterstreichen Sie alle richtigen markierten Textabschnitte.",
        "order": "Nummerieren Sie die Elemente in der richtigen Reihenfolge, beginnend mit 1.",
        "match_single": "Wählen Sie pro Zeile genau eine Kategorie.",
        "match_multiple": "Wählen Sie pro Zeile alle zutreffenden Kategorien.",
        "drag_single": "Ordnen Sie jedes Element genau einer Kategorie zu.",
        "drag_multiple": "Ordnen Sie jedes Element allen zutreffenden Kategorien zu.",
        "hotspot_single": "Wählen Sie genau einen Bereich.",
        "hotspot_multiple": "Wählen Sie alle richtigen Bereiche.",
    },
}

_SCORING_INSTRUCTIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "mc_partial": "Partial credit is awarded; incorrect selections reduce the score, but not below zero.",
        "mc_all_correct": "Credit is awarded only if the entire response is correct.",
        "mc_per_answer": "Points are awarded per correct selection.",
        "kprim": "4 correct: full credit; 3 correct: half credit; otherwise: no credit.",
    },
    "de": {
        "mc_partial": "Teilpunkte werden vergeben; falsche Angaben führen zu Punktabzug (Minimum 0 Punkte).",
        "mc_all_correct": "Punkte nur bei vollständig richtiger Antwort.",
        "mc_per_answer": "Punkte werden pro richtiger Auswahl vergeben.",
        "kprim": "Vier richtig: volle Punktzahl; drei: halbe Punktzahl; sonst: null Punkte.",
    },
}


def _get_instruction_line(
    q: Question,
    *,
    lang: str = "en",
    include_response: bool = True,
    include_scoring: bool = True,
    kprim_as_mc: bool = False,
) -> str:
    """Return a compact italic instruction line (response and/or scoring) for ``q``."""
    parts: List[str] = []
    resp = _RESPONSE_INSTRUCTIONS.get(lang, _RESPONSE_INSTRUCTIONS["en"])
    scor = _SCORING_INSTRUCTIONS.get(lang, _SCORING_INSTRUCTIONS["en"])

    if include_response:
        if isinstance(q, SingleChoiceQuestion):
            parts.append(resp["sc"])
        elif isinstance(q, MultipleChoiceQuestion):
            parts.append(resp["mc"])
        elif isinstance(q, KprimQuestion):
            parts.append(resp["mc"] if kprim_as_mc else resp["kprim"])
        elif isinstance(q, InlineChoiceQuestion):
            parts.append(resp["inline_choice"])
        elif isinstance(q, HottextQuestion):
            parts.append(resp["hottext"])
        elif isinstance(q, OrderQuestion):
            parts.append(resp["order"])
        elif isinstance(q, AssociationQuestion):
            if q.interaction == "drag":
                parts.append(resp["drag_multiple"] if q.multiple else resp["drag_single"])
            else:
                parts.append(resp["match_multiple"] if q.multiple else resp["match_single"])
        elif isinstance(q, HotspotQuestion):
            parts.append(resp["hotspot_multiple"] if q.multiple else resp["hotspot_single"])

    if include_scoring:
        if isinstance(q, MultipleChoiceQuestion):
            if q.scoring == "all-correct":
                parts.append(scor["mc_all_correct"])
            elif q.scoring == "per-answer":
                parts.append(scor["mc_per_answer"])
            else:
                parts.append(scor["mc_partial"])
        elif isinstance(q, KprimQuestion):
            parts.append(scor["kprim"])
        elif isinstance(q, HotspotQuestion) and q.multiple:
            if q.scoring == "all-correct":
                parts.append(scor["mc_all_correct"])
            else:
                parts.append(scor["mc_partial"])

    if not parts:
        return ""
    return f"\\par\\nopagebreak{{\\footnotesize\\itshape {' '.join(parts)}}}"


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
        return _stash(
            r"\includegraphics[width=0.8\linewidth,height=0.4\textheight,keepaspectratio]{"
            + src
            + "}"
        )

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
    # \relax stops the exam class from reading a leading "[" in the body as an optional argument
    return f"\\begin{{solution}}\\relax\n{body}\n\\end{{solution}}"


def _render_single_choice(q: SingleChoiceQuestion, instr: str = "") -> str:
    need = min(10, len(q.choices) + 4)
    lines = [f"\\needspace{{{need}\\baselineskip}}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend([
        r"\nopagebreak",
        r"{\checkboxchar{$\bigcirc$}\checkedchar{$\bullet$}%",
        r"\begin{checkboxes}",
    ])
    for c in q.choices:
        cmd = r"\CorrectChoice" if c.is_correct else r"\choice"
        lines.append(f"  {cmd} {_convert_inline_markdown(c.text)}")
    lines.append(r"\end{checkboxes}}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_multiple_choice(q: MultipleChoiceQuestion, instr: str = "") -> str:
    need = min(10, len(q.choices) + 4)
    lines = [f"\\needspace{{{need}\\baselineskip}}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend([r"\nopagebreak", r"\begin{checkboxes}"])
    for c in q.choices:
        cmd = r"\CorrectChoice" if c.is_correct else r"\choice"
        lines.append(f"  {cmd} {_convert_inline_markdown(c.text)}")
    lines.append(r"\end{checkboxes}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_true_false(q: TrueFalseQuestion, instr: str = "") -> str:
    lines = [markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend([
        "",
        r"\nopagebreak",
        r"{\checkboxchar{$\bigcirc$}\checkedchar{$\bullet$}%",
        r"\begin{oneparcheckboxes}",
    ])
    for c in q.choices:
        cmd = r"\CorrectChoice" if c.is_correct else r"\choice"
        lines.append(f"  {cmd} {_convert_inline_markdown(c.text)}")
    lines.append(r"\end{oneparcheckboxes}}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_kprim(q: KprimQuestion, instr: str = "", as_mc: bool = False) -> str:
    if as_mc:
        need = min(10, len(q.statements) + 4)
        lines = [f"\\needspace{{{need}\\baselineskip}}", markdown_to_latex(q.prompt)]
        if instr:
            lines.append(instr)
        lines.extend([r"\nopagebreak", r"\begin{checkboxes}"])
        for stmt in q.statements:
            cmd = r"\CorrectChoice" if stmt.is_correct else r"\choice"
            lines.append(f"  {cmd} {_convert_inline_markdown(stmt.text)}")
        lines.append(r"\end{checkboxes}")
        sol = _render_feedback_solution(q)
        if sol:
            lines.append(sol)
        return "\n".join(lines)

    lines = [r"\needspace{8\baselineskip}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend([
        r"\par\medskip\nopagebreak",
        r"\noindent\begin{tabularx}{\linewidth}{@{}Xcc@{}}",
        r"\toprule",
        r"\textbf{Statement} & \textbf{+} & \textbf{$-$} \\",
        r"\midrule",
    ])
    for stmt in q.statements:
        text = _convert_inline_markdown(stmt.text)
        if stmt.is_correct:
            plus_cell = f"\\ifprintanswers{_SYM_RADIO_FILLED}\\else{_SYM_RADIO_EMPTY}\\fi"
            minus_cell = _SYM_RADIO_EMPTY
        else:
            plus_cell = _SYM_RADIO_EMPTY
            minus_cell = f"\\ifprintanswers{_SYM_RADIO_FILLED}\\else{_SYM_RADIO_EMPTY}\\fi"
        lines.append(f"{text} & {plus_cell} & {minus_cell} \\\\")
    lines.extend([r"\bottomrule", r"\end{tabularx}"])
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_essay(q: EssayQuestion, essay_space: str = "4cm", instr: str = "") -> str:
    lines = [r"\needspace{6\baselineskip}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.append(r"\nopagebreak")
    body = markdown_to_latex(q.feedback) if q.feedback else ""
    lines.append(f"\\begin{{solutionordottedlines}}[{essay_space}]")
    if body:
        lines.append(body)
    lines.append(r"\end{solutionordottedlines}")
    return "\n".join(lines)


def _render_fill_blank(q: FillBlankQuestion, instr: str = "") -> str:
    gap_iter = iter(q.gaps)
    alt_notes: List[str] = []

    # Replace {{...}} with temporary placeholders before markdown_to_latex
    gap_latex: List[str] = []

    def _replace_gap(m: re.Match) -> str:
        gap = next(gap_iter, None)
        if gap is None:
            return m.group(0)
        ans = _convert_inline_markdown(gap.expected_value)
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
    if instr:
        lines.append(instr)
    sol = _render_feedback_solution(q, extra_notes=alt_notes or None)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_inline_choice(q: InlineChoiceQuestion, instr: str = "") -> str:
    gap_iter = iter(q.gaps)
    gap_latex: List[str] = []

    def _replace_gap(m: re.Match) -> str:
        gap = next(gap_iter, None)
        if gap is None:
            return m.group(0)
        correct = next((c.text for c in gap.choices if c.is_correct), "")
        correct_latex = _convert_inline_markdown(correct)
        opts = r" /\allowbreak ".join(
            f"\\mbox{{{_convert_inline_markdown(c.text)}}}" for c in gap.choices
        )
        raw_len = sum(len(c.text) for c in gap.choices) + 3 * max(0, len(gap.choices) - 1)
        if raw_len <= 20:
            snippet = f"\\fillin[{correct_latex}]~\\mbox{{(\\textit{{{opts}}})}}"
        else:
            snippet = f"\\fillin[{correct_latex}] (\\textit{{{opts}}})"
        idx = len(gap_latex)
        gap_latex.append(snippet)
        return f"INLINEPLACEHOLDER{idx}END"

    prompt_with_tokens = RE_DROPDOWN_GAP.sub(_replace_gap, q.prompt)
    rendered = markdown_to_latex(prompt_with_tokens)
    for idx, snippet in enumerate(gap_latex):
        rendered = rendered.replace(f"INLINEPLACEHOLDER{idx}END", snippet)

    lines = [rendered]
    if instr:
        lines.append(instr)
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_hottext(q: HottextQuestion, instr: str = "") -> str:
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
        inner = _convert_inline_markdown(item.text.strip())
        if item.is_correct:
            snippet = f"\\hottextcorrect{{{inner}}}"
        else:
            snippet = f"\\hottext{{{inner}}}"
        idx = len(ht_latex)
        ht_latex.append(snippet)
        return f"HOTTEXTPLACEHOLDER{idx}END"

    prompt_with_tokens = _RE_HOTTEXT_TOKEN.sub(_replace_ht, q.prompt)
    rendered = markdown_to_latex(prompt_with_tokens)
    for idx, snippet in enumerate(ht_latex):
        rendered = rendered.replace(f"HOTTEXTPLACEHOLDER{idx}END", snippet)

    lines = [rendered]
    if instr:
        lines.append(instr)
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_numerical(q: NumericalQuestion, instr: str = "", lang: str = "en") -> str:
    ans_str = f"{q.answer:g}"
    ans_label = _LABELS.get(lang, _LABELS["en"])["answer"]
    lines = [markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend(["", r"\nopagebreak", f"{ans_label}: \\fillin[{ans_str}][3cm]"])
    extra = [f"Accepted tolerance: $\\pm {q.tolerance:g}$."] if q.tolerance > 0 else None
    sol = _render_feedback_solution(q, extra_notes=extra)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_order(q: OrderQuestion, shuffle_default: bool = True, instr: str = "") -> str:
    indexed = list(enumerate(q.items, start=1))
    should_shuffle = shuffle_default if q.shuffle is None else q.shuffle
    if should_shuffle and len(indexed) > 1:
        seed_bytes = hashlib.sha256(q.identifier.encode("utf-8")).digest()
        rng = random.Random(int.from_bytes(seed_bytes[:8], "big"))
        rng.shuffle(indexed)
        # Ensure it's not accidentally in exact canonical order when possible
        if [rank for rank, _ in indexed] == list(range(1, len(indexed) + 1)):
            indexed[0], indexed[1] = indexed[1], indexed[0]

    lines = [r"\needspace{6\baselineskip}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend([r"\nopagebreak", r"\begin{itemize}"])
    for rank, item in indexed:
        lines.append(
            f"  \\item[] \\fillin[{rank}][1cm] {_convert_inline_markdown(item.text)}"
        )
    lines.append(r"\end{itemize}")
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_association(q: AssociationQuestion, instr: str = "") -> str:
    ncols = len(q.targets)
    total_header_len = sum(len(t.text) for t in q.targets)
    use_legend = ncols > 3 or total_header_len > 45

    col_spec = "@{}X" + "c" * ncols + "@{}"
    if use_legend:
        letters = [chr(ord("A") + (i % 26)) for i in range(ncols)]
        legend_items = [
            f"\\textbf{{{letter}:}}~{_convert_inline_markdown(t.text)}"
            for letter, t in zip(letters, q.targets)
        ]
        header = (
            r"\textbf{Item} & "
            + " & ".join(f"\\textbf{{{letter}}}" for letter in letters)
            + r" \\"
        )
    else:
        legend_items = []
        header = (
            r"\textbf{Item} & "
            + " & ".join(
                r"\textbf{" + _convert_inline_markdown(t.text) + "}" for t in q.targets
            )
            + r" \\"
        )

    need_lines = min(14, max(6, len(q.items) + 4))
    lines = [f"\\needspace{{{need_lines}\\baselineskip}}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    if legend_items:
        lines.append(r"\par\smallskip\nopagebreak{\small " + r" \quad ".join(legend_items) + "}")
    lines.extend([
        r"\par\medskip\nopagebreak",
        r"\noindent\begin{tabularx}{\linewidth}{" + col_spec + "}",
        r"\toprule",
        header,
        r"\midrule",
    ])
    empty_sym = _SYM_CHECKBOX_EMPTY if q.multiple else _SYM_RADIO_EMPTY
    filled_sym = _SYM_CHECKBOX_FILLED if q.multiple else _SYM_RADIO_FILLED
    for item in q.items:
        target_set = set(item.target_ids)
        cells = [
            f"\\ifprintanswers{filled_sym}\\else{empty_sym}\\fi"
            if t.identifier in target_set
            else empty_sym
            for t in q.targets
        ]
        lines.append(
            f"{_convert_inline_markdown(item.text)} & " + " & ".join(cells) + r" \\"
        )
    lines.extend([r"\bottomrule", r"\end{tabularx}"])
    sol = _render_feedback_solution(q)
    if sol:
        lines.append(sol)
    return "\n".join(lines)


def _render_hotspot(q: HotspotQuestion, instr: str = "") -> str:
    empty_sym = _SYM_CHECKBOX_EMPTY if q.multiple else _SYM_RADIO_EMPTY
    filled_sym = _SYM_CHECKBOX_FILLED if q.multiple else _SYM_RADIO_FILLED

    lines = [r"\needspace{18\baselineskip}", markdown_to_latex(q.prompt)]
    if instr:
        lines.append(instr)
    lines.extend([
        r"\par\medskip\nopagebreak",
        r"\begin{center}",
        r"\begin{tikzpicture}",
        f"  \\node[anchor=south west,inner sep=0] (img) at (0,0) {{\\includegraphics[width=0.8\\linewidth,height=0.4\\textheight,keepaspectratio]{{{q.image_src}}}}};",
        r"  \begin{scope}[x={(img.south east)},y={(img.north west)}]",
    ])
    correct_labels: List[str] = []
    for idx, region in enumerate(q.regions):
        label = region.author_label or chr(ord("A") + (idx % 26))
        if region.correct:
            correct_labels.append(escape_latex(label))
        ctrl = (
            f"\\ifprintanswers{filled_sym}\\else{empty_sym}\\fi"
            if region.correct
            else empty_sym
        )
        outline = "draw=gray!70, thin"
        if region.unit == "pct":
            if region.shape == "rect":
                x1, y1, x2, y2 = region.coordinates
                lx1, ly1 = x1 / 100.0, 1.0 - y2 / 100.0
                lx2, ly2 = x2 / 100.0, 1.0 - y1 / 100.0
                cx, cy = (lx1 + lx2) / 2.0, (ly1 + ly2) / 2.0
                lines.append(
                    f"    \\draw[{outline}] ({lx1:.3f},{ly1:.3f}) rectangle ({lx2:.3f},{ly2:.3f});"
                )
                lines.append(
                    f"    \\node[fill=white, fill opacity=0.85, text opacity=1, inner sep=1pt, circle] at ({cx:.3f},{cy:.3f}) {{{ctrl}}};"
                )
            elif region.shape == "circle":
                cx_p, cy_p, r_p = region.coordinates
                cx, cy, r = cx_p / 100.0, 1.0 - cy_p / 100.0, r_p / 100.0
                lines.append(
                    f"    \\draw[{outline}] ({cx:.3f},{cy:.3f}) circle ({r:.3f});"
                )
                lines.append(
                    f"    \\node[fill=white, fill opacity=0.85, text opacity=1, inner sep=1pt, circle] at ({cx:.3f},{cy:.3f}) {{{ctrl}}};"
                )
        else:
            lines.append(
                f"    % Region ({region.shape}, px): {region.coordinates}"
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
    include_response_instructions: bool = True,
    include_scoring_instructions: bool = True,
    kprim_as_mc: bool = False,
    lang: str = "en",
    shuffle_default: bool = True,
) -> str:
    instr = _get_instruction_line(
        q,
        lang=lang,
        include_response=include_response_instructions,
        include_scoring=include_scoring_instructions,
        kprim_as_mc=kprim_as_mc,
    )
    if isinstance(q, SingleChoiceQuestion):
        body = _render_single_choice(q, instr=instr)
    elif isinstance(q, MultipleChoiceQuestion):
        body = _render_multiple_choice(q, instr=instr)
    elif isinstance(q, TrueFalseQuestion):
        body = _render_true_false(q, instr=instr)
    elif isinstance(q, KprimQuestion):
        body = _render_kprim(q, instr=instr, as_mc=kprim_as_mc)
    elif isinstance(q, EssayQuestion):
        body = _render_essay(q, essay_space=essay_space, instr=instr)
    elif isinstance(q, FillBlankQuestion):
        body = _render_fill_blank(q, instr=instr)
    elif isinstance(q, InlineChoiceQuestion):
        body = _render_inline_choice(q, instr=instr)
    elif isinstance(q, HottextQuestion):
        body = _render_hottext(q, instr=instr)
    elif isinstance(q, NumericalQuestion):
        body = _render_numerical(q, instr=instr, lang=lang)
    elif isinstance(q, OrderQuestion):
        body = _render_order(q, shuffle_default=shuffle_default, instr=instr)
    elif isinstance(q, AssociationQuestion):
        body = _render_association(q, instr=instr)
    elif isinstance(q, HotspotQuestion):
        body = _render_hotspot(q, instr=instr)
    else:
        body = markdown_to_latex(q.prompt)

    if include_hints and q.hint:
        hint_label = _LABELS.get(lang, _LABELS["en"])["hint"]
        body += f"\n\n\\emph{{{hint_label}:}} {markdown_to_latex(q.hint)}"
    return body


def quiz_to_latex_exam(
    quiz: Quiz,
    *,
    include_answers: bool = False,
    include_hints: bool = False,
    include_response_instructions: bool = True,
    include_scoring_instructions: bool = True,
    kprim_as_mc: bool = False,
    essay_space: str = "4cm",
    preamble_file: Optional[str] = "preamble.tex",
) -> str:
    """Render a :class:`Quiz` to a standalone LaTeX ``exam`` class document.

    Args:
        quiz: Parsed :class:`~qti_creator.core.model.Quiz` instance.
        include_answers: If ``True``, emit ``\\printanswers``; otherwise leave it commented out.
        include_hints: If ``True``, append question hints below each question body.
        include_response_instructions: If ``True``, emit compact italic response instructions
            for question types with non-obvious selection/response rules.
        include_scoring_instructions: If ``True``, emit compact italic scoring rules for
            Multiple Choice, Kprim, and multi-select Hotspot questions.
        kprim_as_mc: If ``True``, render Kprim questions as multiple-choice ``checkboxes``
            instead of a ``+``/``-`` statement table (keeping Kprim scoring instructions).
        essay_space: Vertical height passed to ``\\begin{solutionordottedlines}[...]``.
        preamble_file: Optional filename checked via ``\\IfFileExists`` at the end of the
            preamble so institutional styling can override defaults cleanly. Pass ``None``
            to omit the hook.

    Returns:
        Complete LaTeX source string ready to compile with ``pdflatex``.
    """
    lang_code = (quiz.language or "en").strip().lower()
    labels = _LABELS.get(lang_code, _LABELS["en"])
    babel_lang = _BABEL_LANGS.get(lang_code, "english")
    has_hotspot = any(isinstance(q, HotspotQuestion) for q in quiz.questions)
    has_hottext = any(isinstance(q, HottextQuestion) for q in quiz.questions)

    preamble: List[str] = [
        r"\documentclass[a4paper,11pt,addpoints]{exam}",
        r"\printanswers" if include_answers else r"% \printanswers  % Uncomment to print solutions",
        "",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage[T1]{fontenc}",
        r"\DeclareUnicodeCharacter{2212}{\ensuremath{-}}",
        r"\DeclareUnicodeCharacter{221D}{\ensuremath{\propto}}",
        r"\DeclareUnicodeCharacter{00D7}{\ensuremath{\times}}",
        r"\DeclareUnicodeCharacter{00B1}{\ensuremath{\pm}}",
        r"\DeclareUnicodeCharacter{2264}{\ensuremath{\leq}}",
        r"\DeclareUnicodeCharacter{2265}{\ensuremath{\geq}}",
        r"\DeclareUnicodeCharacter{2260}{\ensuremath{\neq}}",
        r"\DeclareUnicodeCharacter{2248}{\ensuremath{\approx}}",
        r"\DeclareUnicodeCharacter{2192}{\ensuremath{\rightarrow}}",
        r"\DeclareUnicodeCharacter{2190}{\ensuremath{\leftarrow}}",
        r"\DeclareUnicodeCharacter{21D2}{\ensuremath{\Rightarrow}}",
        r"\DeclareUnicodeCharacter{00B7}{\ensuremath{\cdot}}",
        r"\DeclareUnicodeCharacter{2026}{\ldots}",
        r"\DeclareUnicodeCharacter{0261}{g}",
        r"\DeclareUnicodeCharacter{0251}{\textscripta}",
        r"\DeclareUnicodeCharacter{026A}{\textsci}",
        r"\DeclareUnicodeCharacter{0283}{\textesh}",
        r"\DeclareUnicodeCharacter{2717}{\ensuremath{\times}}",
        r"\DeclareUnicodeCharacter{2713}{\ensuremath{\checkmark}}",
        f"\\usepackage[{babel_lang}]{{babel}}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage[safe]{tipa}",
        r"\usepackage{graphicx}",
        r"\usepackage{booktabs}",
        r"\usepackage{tabularx}",
        r"\usepackage{listings}",
        r"\usepackage{needspace}",
        r"\usepackage[hidelinks]{hyperref}",
    ]
    if has_hotspot or has_hottext:
        preamble.append(r"\usepackage{xcolor}")
    if has_hotspot:
        preamble.append(r"\usepackage{tikz}")
    if has_hottext:
        preamble.extend(
            [
                r"\definecolor{hottextbg}{gray}{0.88}",
                r"\newcommand{\hottext}[1]{\begingroup\setlength{\fboxsep}{1.5pt}\colorbox{hottextbg}{\strut#1}\endgroup}",
                r"\newcommand{\hottextcorrect}[1]{\hottext{\ifprintanswers\textbf{\underline{#1}}\else#1\fi}}",
            ]
        )

    preamble.extend(
        [
            "",
            f"\\checkboxchar{{{_SYM_CHECKBOX_EMPTY}}}",
            f"\\checkedchar{{{_SYM_CHECKBOX_FILLED}}}",
            f"\\pointpoints{{{labels['point']}}}{{{labels['points']}}}",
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
            sec_pts = sum(q.points for q in valid_qs)
            pts_word = labels["point"] if sec_pts == 1 else labels["points"]
            body_lines.append(r"\needspace{10\baselineskip}")
            body_lines.append(
                f"\\question \\textbf{{\\large {sec_title}}} ({_format_points(sec_pts)} {pts_word})"
            )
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
                        include_response_instructions=include_response_instructions,
                        include_scoring_instructions=include_scoring_instructions,
                        kprim_as_mc=kprim_as_mc,
                        lang=lang_code,
                        shuffle_default=quiz.shuffle,
                    )
                )
                body_lines.append("")
            body_lines.append(r"\end{parts}")
            body_lines.append("")
        else:
            for q in valid_qs:
                pts = _format_points(q.points)
                body_lines.append(f"\\question[{pts}]")
                body_lines.append(
                    _render_question_body(
                        q,
                        essay_space=essay_space,
                        include_hints=include_hints,
                        include_response_instructions=include_response_instructions,
                        include_scoring_instructions=include_scoring_instructions,
                        kprim_as_mc=kprim_as_mc,
                        lang=lang_code,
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
