"""Programmatic API endpoints for QTI-Creator.

Exposes headless validation, JQTI+ engine checks, and QTI 2.1 package generation
for external CI pipelines, LLM agent workflows, and programmatic callers.
"""

from __future__ import annotations

import io
import os
import tempfile
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    import gradio as gr

from qti_creator.core.difficulty import quiz_difficulty
from qti_creator.core.jqti_validator import is_java_available, is_javac_available, validate_qti_zip_bytes
from qti_creator.core.model import InvalidQuestion
from qti_creator.core.packager import create_qti_package
from qti_creator.core.parser import parse_quizmd
from qti_creator.core.validation import Severity


def _check_quiz_full(quiz_markdown: str) -> Dict[str, Any]:
    """Internal verbose quiz check — always returns diagnostics and question list.

    Used by :func:`validate_jqti_api` and other internal callers that need the
    full payload regardless of validity.  External API callers should use
    :func:`check_quiz_api` instead, which returns a minimal response on success.

    Args:
        quiz_markdown: Raw QuizMD markdown string.

    Returns:
        Structured dictionary containing:
            - valid (bool): True if there are zero fatal errors and at least one valid question.
            - total_questions (int): Number of parsed questions.
            - total_points (float): Sum of points across all questions.
            - quiz_title (str): Parsed or default quiz title.
            - sections_count (int): Number of sections.
            - diagnostics (list[dict]): All diagnostic objects (may be empty).
            - questions (list[dict]): Per-question summaries (may be empty).
    """
    if not quiz_markdown or not quiz_markdown.strip():
        return {
            "valid": False,
            "total_questions": 0,
            "total_points": 0.0,
            "quiz_title": "",
            "sections_count": 0,
            "diagnostics": [
                {
                    "severity": "error",
                    "message": "Quiz content is empty.",
                    "line_number": 1,
                    "question_index": None,
                }
            ],
            "questions": [],
        }

    quiz, diagnostics = parse_quizmd(quiz_markdown)

    fatal_errors = [d for d in diagnostics if d.severity == Severity.ERROR]
    invalid_questions = [q for q in quiz.questions if isinstance(q, InvalidQuestion)]

    is_valid = len(fatal_errors) == 0 and len(invalid_questions) == 0 and len(quiz.questions) > 0

    diag_list: List[Dict[str, Any]] = [
        {
            "severity": d.severity.value,
            "message": d.message,
            "line_number": d.line_number,
            "question_index": d.question_index,
        }
        for d in diagnostics
    ]

    question_list: List[Dict[str, Any]] = [
        {
            "index": idx + 1,
            "title": q.title,
            "type": q.__class__.__name__,
            "points": getattr(q, "points", 0.0),
            "is_valid": not isinstance(q, InvalidQuestion),
        }
        for idx, q in enumerate(quiz.questions)
    ]

    total_pts = sum(getattr(q, "points", 0.0) for q in quiz.questions)

    diff = quiz_difficulty(quiz)

    return {
        "valid": is_valid,
        "total_questions": len(quiz.questions),
        "total_points": round(total_pts, 2),
        "quiz_title": quiz.title,
        "sections_count": len(quiz.sections),
        "difficulty": {
            "random_score": diff.random_score,
            "shortest_bias": diff.shortest_bias,
            "longest_bias": diff.longest_bias,
            "scorable_questions": diff.scorable_questions,
            "skipped_questions": diff.skipped_questions,
            "bias_warnings": diff.bias_warnings,
        },
        "diagnostics": diag_list,
        "questions": question_list,
        "_difficulty_report": diff,  # internal use only (UI); not serialised to JSON
    }


def check_quiz_api(quiz_markdown: str) -> Dict[str, Any]:
    """Validate QuizMD markdown syntax, structure, and question invariants.

    This is the public ``/check_quiz`` API endpoint.  On success the response
    is intentionally minimal — ``diagnostics`` and ``questions`` are omitted
    when the quiz is valid so that callers are not flooded with per-question
    detail they do not need.  When ``valid`` is ``false`` the full diagnostic
    list is always included so callers can pinpoint the problem.

    Args:
        quiz_markdown: Raw QuizMD markdown string.

    Returns:
        On success (``valid: true``):
            - valid (bool): ``true``
            - total_questions (int): Number of parsed questions.
            - total_points (float): Sum of points across all questions.
            - quiz_title (str): Parsed or default quiz title.
            - sections_count (int): Number of sections.
            - difficulty (dict): Heuristic difficulty scores with keys
              ``random_score``, ``shortest_bias``, ``longest_bias``,
              ``scorable_questions``, ``skipped_questions`` (all floats/ints,
              scores in [0, 1]).

        On failure (``valid: false``), the above fields plus:
            - diagnostics (list[dict]): Diagnostic objects with severity,
              message, line_number, and question_index.
            - questions (list[dict]): Per-question summaries (useful when
              some questions are individually invalid).
    """
    full = _check_quiz_full(quiz_markdown)
    if full["valid"]:
        return {
            "valid": True,
            "total_questions": full["total_questions"],
            "total_points": full["total_points"],
            "quiz_title": full["quiz_title"],
            "sections_count": full["sections_count"],
            "difficulty": full["difficulty"],
        }
    # On failure also include difficulty so callers can see scores even for partial quizzes
    result = {k: v for k, v in full.items() if k != "_difficulty_report"}
    return result


def validate_jqti_api(quiz_markdown: str) -> Dict[str, Any]:
    """Compile quiz to QTI 2.1 and validate with OpenOLAT's native JQTI+ engine.

    Args:
        quiz_markdown: Raw QuizMD markdown string.

    Returns:
        Structured dictionary containing:
            - valid (bool): Overall validity.
            - package_built (bool): Whether the QTI 2.1 ZIP archive was successfully generated.
            - jqti_available (bool): Whether Java/javac is available to run JQTI+.
            - jqti_valid (bool): JQTI+ engine verdict.
            - errors (list[str]): JQTI+ error messages.
            - diagnostics (list[dict]): Parser/linter diagnostics.
    """
    check_result = _check_quiz_full(quiz_markdown)
    if not check_result["valid"]:
        return {
            "valid": False,
            "package_built": False,
            "jqti_available": is_java_available() and is_javac_available(),
            "jqti_valid": False,
            "errors": [d["message"] for d in check_result["diagnostics"] if d["severity"] == "error"],
            "diagnostics": check_result["diagnostics"],
        }

    quiz, _ = parse_quizmd(quiz_markdown)
    buf = io.BytesIO()
    try:
        create_qti_package(quiz, buf)
        zip_bytes = buf.getvalue()
    except Exception as e:
        return {
            "valid": False,
            "package_built": False,
            "jqti_available": is_java_available() and is_javac_available(),
            "jqti_valid": False,
            "errors": [f"Package build failed: {e}"],
            "diagnostics": check_result["diagnostics"],
        }

    java_ready = is_java_available() and is_javac_available()
    if not java_ready:
        return {
            "valid": True,
            "package_built": True,
            "jqti_available": False,
            "jqti_valid": None,
            "message": "QTI package is structurally valid. Java runtime not available on server for JQTI+ simulation.",
            "errors": [],
            "diagnostics": check_result["diagnostics"],
        }

    try:
        is_jqti_valid, jqti_errors = validate_qti_zip_bytes(zip_bytes)
        return {
            "valid": is_jqti_valid,
            "package_built": True,
            "jqti_available": True,
            "jqti_valid": is_jqti_valid,
            "errors": jqti_errors,
            "diagnostics": check_result["diagnostics"],
        }
    except Exception as e:
        return {
            "valid": False,
            "package_built": True,
            "jqti_available": True,
            "jqti_valid": False,
            "errors": [f"JQTI+ execution error: {e}"],
            "diagnostics": check_result["diagnostics"],
        }


def _raise_api_error(message: str, cause: Optional[BaseException] = None) -> None:
    """Raise ``gr.Error`` when Gradio is available, otherwise ``ValueError``."""
    try:
        import gradio as gr

        err: BaseException = gr.Error(message)
    except ImportError:
        err = ValueError(message)
    if cause is not None:
        raise err from cause
    raise err


def export_qti_api(quiz_markdown: str) -> Optional[str]:
    """Compile QuizMD markdown and generate a downloadable QTI 2.1 ZIP package.

    Args:
        quiz_markdown: Raw QuizMD markdown string.

    Returns:
        Absolute filepath to the generated temporary .zip file, or raises gr.Error / ValueError on failure.
    """
    if not quiz_markdown or not quiz_markdown.strip():
        _raise_api_error("Cannot export empty quiz markdown.")

    quiz, diagnostics = parse_quizmd(quiz_markdown)
    fatal_errors = [d for d in diagnostics if d.severity == Severity.ERROR]
    if fatal_errors:
        err_msg = "; ".join(d.message for d in fatal_errors[:3])
        if len(fatal_errors) > 3:
            err_msg += f" (+{len(fatal_errors) - 3} more)"
        _raise_api_error(f"Validation failed: {err_msg}")

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False, prefix="quiz_qti21_") as tf:
        tmp_path = tf.name

    try:
        create_qti_package(quiz, tmp_path)
        return tmp_path
    except Exception as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        _raise_api_error(f"Failed to create QTI package: {e}", cause=e)


def export_anki_api(quiz_markdown: str, deck_name: str = "", separate_gaps: bool = True,
                    media_zip: Optional[str] = None) -> str:
    """Export an Anki .apkg; optional ZIP supplies locally referenced images."""
    from qti_creator.anki_export import build_anki_export
    try:
        path, _ = build_anki_export(quiz_markdown, deck_name, separate_gaps, media_zip)
        return path
    except ValueError as exc:
        _raise_api_error(str(exc), cause=exc)


def export_latex_exam_api(
    quiz_markdown: str,
    include_answers: bool = False,
    include_hints: bool = False,
    include_response_instructions: bool = True,
    include_scoring_instructions: bool = True,
    essay_space: str = "4cm",
    preamble_file: Optional[str] = "preamble.tex",
    kprim_as_mc: bool = False,
) -> str:
    """Export a standalone LaTeX ``exam`` class ``.tex`` file."""
    from qti_creator.core.latex_exam import quiz_to_latex_exam

    if not quiz_markdown or not quiz_markdown.strip():
        _raise_api_error("Cannot export empty quiz markdown.")

    quiz, diagnostics = parse_quizmd(quiz_markdown)
    fatal_errors = [d for d in diagnostics if d.severity == Severity.ERROR]
    if fatal_errors:
        err_msg = "; ".join(d.message for d in fatal_errors[:3])
        if len(fatal_errors) > 3:
            err_msg += f" (+{len(fatal_errors) - 3} more)"
        _raise_api_error(f"Validation failed: {err_msg}")

    tex = quiz_to_latex_exam(
        quiz,
        include_answers=include_answers,
        include_hints=include_hints,
        include_response_instructions=include_response_instructions,
        include_scoring_instructions=include_scoring_instructions,
        kprim_as_mc=kprim_as_mc,
        essay_space=essay_space,
        preamble_file=preamble_file or None,
    )
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".tex", delete=False, prefix="quiz_exam_"
    ) as tf:
        tf.write(tex)
        return tf.name


def register_api_endpoints(demo: "gr.Blocks") -> None:
    """Register headless API endpoints on the Gradio Blocks application."""
    import gradio as gr

    with demo:
        with gr.Column(visible=False):
            # Endpoint 1: check_quiz
            api_inp_check = gr.Textbox(label="Quiz Markdown", visible=False)
            api_out_check = gr.JSON(label="Check Result", visible=False)
            api_btn_check = gr.Button("Check Quiz", visible=False)
            api_btn_check.click(
                fn=check_quiz_api,
                inputs=[api_inp_check],
                outputs=[api_out_check],
                api_name="check_quiz",
            )

            # Endpoint 2: validate_jqti
            api_inp_jqti = gr.Textbox(label="Quiz Markdown", visible=False)
            api_out_jqti = gr.JSON(label="JQTI Result", visible=False)
            api_btn_jqti = gr.Button("Validate JQTI", visible=False)
            api_btn_jqti.click(
                fn=validate_jqti_api,
                inputs=[api_inp_jqti],
                outputs=[api_out_jqti],
                api_name="validate_jqti",
            )

            # Endpoint 3: export_qti
            api_inp_export = gr.Textbox(label="Quiz Markdown", visible=False)
            api_out_export = gr.File(label="QTI Package", visible=False)
            api_btn_export = gr.Button("Export QTI", visible=False)
            api_btn_export.click(
                fn=export_qti_api,
                inputs=[api_inp_export],
                outputs=[api_out_export],
                api_name="export_qti",
            )

            api_inp_anki = gr.Textbox(label="Quiz Markdown", visible=False)
            api_deck_anki = gr.Textbox(label="Deck name (blank uses quiz title)", visible=False)
            api_gaps_anki = gr.Checkbox(value=True, label="One card per gap", visible=False)
            api_media_anki = gr.File(label="Media ZIP", type="filepath", visible=False)
            api_out_anki = gr.File(label="Anki Deck", visible=False)
            api_btn_anki = gr.Button("Export Anki", visible=False)
            api_btn_anki.click(
                fn=export_anki_api,
                inputs=[api_inp_anki, api_deck_anki, api_gaps_anki, api_media_anki],
                outputs=[api_out_anki], api_name="export_anki",
            )

            # Endpoint 5: export_latex_exam
            api_inp_exam = gr.Textbox(label="Quiz Markdown", visible=False)
            api_ans_exam = gr.Checkbox(value=False, label="Include answers", visible=False)
            api_hints_exam = gr.Checkbox(value=False, label="Include hints", visible=False)
            api_resp_exam = gr.Checkbox(value=True, label="Include response instructions", visible=False)
            api_scor_exam = gr.Checkbox(value=True, label="Include scoring instructions", visible=False)
            api_space_exam = gr.Textbox(value="4cm", label="Essay space", visible=False)
            api_pre_exam = gr.Textbox(value="preamble.tex", label="Preamble file", visible=False)
            api_kprim_mc_exam = gr.Checkbox(value=False, label="Render Kprim as multiple choice", visible=False)
            api_out_exam = gr.File(label="LaTeX Exam (.tex)", visible=False)
            api_btn_exam = gr.Button("Export LaTeX Exam", visible=False)
            api_btn_exam.click(
                fn=export_latex_exam_api,
                inputs=[api_inp_exam, api_ans_exam, api_hints_exam, api_resp_exam, api_scor_exam, api_space_exam, api_pre_exam, api_kprim_mc_exam],
                outputs=[api_out_exam],
                api_name="export_latex_exam",
            )
