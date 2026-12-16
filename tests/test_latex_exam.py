"""Unit tests for the LaTeX ``exam`` class exporter (qti_creator.core.latex_exam)."""

import unittest

from qti_creator.core.latex_exam import escape_latex, markdown_to_latex, quiz_to_latex_exam
from qti_creator.core.model import (
    AssociationItem,
    AssociationQuestion,
    AssociationTarget,
    Choice,
    EssayQuestion,
    FillBlankQuestion,
    Gap,
    HotspotQuestion,
    HotspotRegion,
    HottextItem,
    HottextQuestion,
    InlineChoice,
    InlineChoiceGap,
    InlineChoiceQuestion,
    KprimQuestion,
    KprimStatement,
    MultipleChoiceQuestion,
    NumericalQuestion,
    OrderItem,
    OrderQuestion,
    Quiz,
    Section,
    SingleChoiceQuestion,
    TrueFalseQuestion,
)
from qti_creator.core.parser import parse_quizmd


class TestMarkdownToLatex(unittest.TestCase):
    def test_escape_latex_specials(self):
        self.assertEqual(escape_latex("100% of A & B_1 #2"), r"100\% of A \& B\_1 \#2")

    def test_preserves_math_verbatim(self):
        md = "Compute $x_1 + y^2$ and $$\\sum_{i=1}^n i$$ for 50% credit."
        tex = markdown_to_latex(md)
        self.assertIn("$x_1 + y^2$", tex)
        self.assertIn(r"$$\sum_{i=1}^n i$$", tex)
        self.assertIn(r"50\%", tex)

    def test_fenced_code_and_inline_code(self):
        md = "Use `x_1` in:\n```python\ndef f(x):\n    return x_1\n```"
        tex = markdown_to_latex(md)
        self.assertIn(r"\texttt{x\_1}", tex)
        self.assertIn(r"\begin{lstlisting}[language=Python]", tex)
        self.assertIn("return x_1", tex)
        self.assertIn(r"\end{lstlisting}", tex)

    def test_bold_italic_lists_and_table(self):
        md = (
            "This is **bold** and *italic*.\n\n"
            "- item one\n"
            "- item two\n\n"
            "| A | B |\n"
            "|---|---|\n"
            "| 1 | 2 |"
        )
        tex = markdown_to_latex(md)
        self.assertIn(r"\textbf{bold}", tex)
        self.assertIn(r"\emph{italic}", tex)
        self.assertIn(r"\begin{itemize}", tex)
        self.assertIn(r"\begin{tabular}{ll}", tex)
        self.assertIn(r"\toprule", tex)


class TestLatexExamQuestionTypes(unittest.TestCase):
    def test_single_choice_uses_local_radio_redefinition(self):
        q = SingleChoiceQuestion(
            prompt="Capital of Switzerland?",
            points=2,
            choices=[
                Choice("Zurich", False),
                Choice("Bern", True),
                Choice("Geneva", False),
            ],
            feedback="Bern is the de facto capital.",
        )
        tex = quiz_to_latex_exam(Quiz(title="Geo", questions=[q]))
        self.assertIn(r"\documentclass[a4paper,11pt,addpoints]{exam}", tex)
        self.assertIn(r"\IfFileExists{preamble.tex}{\input{preamble.tex}}{\typeout{Notice: preamble.tex not found; using default exam layout.}}", tex)
        self.assertIn(r"% \printanswers", tex)
        self.assertIn(r"{\checkboxchar{$\bigcirc$}\checkedchar{$\bullet$}%", tex)
        self.assertIn(r"\begin{checkboxes}", tex)
        self.assertIn(r"\CorrectChoice Bern", tex)
        self.assertIn(r"\choice Zurich", tex)
        self.assertIn(r"\begin{solution}", tex)
        self.assertIn("Bern is the de facto capital.", tex)

    def test_multiple_choice_uses_checkboxes(self):
        q = MultipleChoiceQuestion(
            prompt="Select primes.",
            points=3,
            choices=[Choice("2", True), Choice("3", True), Choice("4", False)],
        )
        tex = quiz_to_latex_exam(Quiz(title="Math", questions=[q]), include_answers=True)
        self.assertIn("\n\\printanswers\n", tex)
        self.assertNotIn(r"\checkboxchar{$\bigcirc$}", tex)
        self.assertIn(r"\begin{checkboxes}", tex)
        self.assertIn(r"\CorrectChoice 2", tex)
        self.assertIn(r"\CorrectChoice 3", tex)
        self.assertIn(r"\choice 4", tex)

    def test_true_false_uses_onepar_radio(self):
        q = TrueFalseQuestion(
            prompt="Python is dynamically typed.",
            choices=[Choice("True", True), Choice("False", False)],
        )
        tex = quiz_to_latex_exam(Quiz(title="TF", questions=[q]))
        self.assertIn(r"\checkboxchar{$\bigcirc$}\checkedchar{$\bullet$}", tex)
        self.assertIn(r"\begin{oneparcheckboxes}", tex)
        self.assertIn(r"\CorrectChoice True", tex)
        self.assertIn(r"\choice False", tex)

    def test_kprim_table(self):
        q = KprimQuestion(
            prompt="Evaluate each statement.",
            statements=[
                KprimStatement("S1", True),
                KprimStatement("S2", False),
                KprimStatement("S3", True),
                KprimStatement("S4", False),
            ],
        )
        tex = quiz_to_latex_exam(Quiz(title="Kprim", questions=[q]))
        self.assertIn(r"\textbf{Statement} & \textbf{+} & \textbf{$-$}", tex)
        self.assertIn(r"S1 & \ifprintanswers$\bullet$\else$\bigcirc$\fi & $\bigcirc$ \\", tex)
        self.assertIn(r"S2 & $\bigcirc$ & \ifprintanswers$\bullet$\else$\bigcirc$\fi \\", tex)

    def test_essay_uses_solutionordottedlines_4cm(self):
        q = EssayQuestion(prompt="Explain recursion.", points=5, feedback="A function calling itself.")
        tex = quiz_to_latex_exam(Quiz(title="Essay", questions=[q]))
        self.assertIn(r"\begin{solutionordottedlines}[4cm]", tex)
        self.assertIn("A function calling itself.", tex)
        self.assertIn(r"\end{solutionordottedlines}", tex)

    def test_fill_blank(self):
        q = FillBlankQuestion(
            prompt="The keyword {{def | define}} starts a function.",
            gaps=[Gap(expected_value="def", alternatives=["define"])],
        )
        tex = quiz_to_latex_exam(Quiz(title="Cloze", questions=[q]))
        self.assertIn(r"\fillin[def]", tex)
        self.assertIn("Alternative accepted answers", tex)
        self.assertIn("define", tex)

    def test_inline_choice(self):
        q = InlineChoiceQuestion(
            prompt="A list is {[**mutable**|immutable]}.",
            gaps=[
                InlineChoiceGap(
                    choices=[
                        InlineChoice("mutable", True),
                        InlineChoice("immutable", False),
                    ]
                )
            ],
        )
        tex = quiz_to_latex_exam(Quiz(title="Dropdown", questions=[q]))
        self.assertIn(r"\fillin[mutable]", tex)
        self.assertIn(r"\mbox{(\textit{\mbox{mutable} /\allowbreak \mbox{immutable}})}", tex)

    def test_hottext(self):
        q = HottextQuestion(
            prompt="Mark the nouns: { **cat** } and { quickly }.",
            items=[HottextItem("cat", True), HottextItem("quickly", False)],
        )
        tex = quiz_to_latex_exam(Quiz(title="HT", questions=[q]))
        self.assertIn(r"\definecolor{hottextbg}{gray}{0.88}", tex)
        self.assertIn(r"\hottextcorrect{cat}", tex)
        self.assertIn(r"\hottext{quickly}", tex)

    def test_numerical(self):
        q = NumericalQuestion(prompt="What is pi?", answer=3.14, tolerance=0.01)
        tex = quiz_to_latex_exam(Quiz(title="Num", questions=[q]))
        self.assertIn(r"\fillin[3.14][3cm]", tex)
        self.assertIn(r"$\pm 0.01$", tex)

    def test_order(self):
        q = OrderQuestion(
            prompt="Order the steps.",
            items=[OrderItem("First"), OrderItem("Second"), OrderItem("Third")],
            shuffle=False,
        )
        tex = quiz_to_latex_exam(Quiz(title="Ord", questions=[q]))
        self.assertIn(r"\fillin[1][1cm] First", tex)
        self.assertIn(r"\fillin[2][1cm] Second", tex)
        self.assertIn(r"\fillin[3][1cm] Third", tex)

    def test_association(self):
        t1 = AssociationTarget("Seq", identifier="t1")
        t2 = AssociationTarget("Map", identifier="t2")
        q = AssociationQuestion(
            prompt="Match types.",
            targets=[t1, t2],
            items=[
                AssociationItem("list", target_ids=["t1"]),
                AssociationItem("dict", target_ids=["t2"]),
            ],
        )
        tex = quiz_to_latex_exam(Quiz(title="Assoc", questions=[q]))
        self.assertIn(r"\textbf{Seq}", tex)
        self.assertIn(r"\textbf{Map}", tex)
        self.assertIn(r"list & \ifprintanswers$\bullet$\else$\bigcirc$\fi & $\bigcirc$ \\", tex)

    def test_hotspot_includes_tikz(self):
        q = HotspotQuestion(
            prompt="Click the target.",
            image_src="img/diagram.png",
            regions=[
                HotspotRegion("rect", (10.0, 20.0, 40.0, 50.0), "pct", True, author_label="A"),
                HotspotRegion("circle", (70.0, 60.0, 10.0), "pct", False, author_label="B"),
            ],
        )
        tex = quiz_to_latex_exam(Quiz(title="HS", questions=[q]))
        self.assertIn(r"\usepackage{tikz}", tex)
        self.assertIn(r"\includegraphics[width=0.8\linewidth,height=0.4\textheight,keepaspectratio]{img/diagram.png}", tex)
        self.assertIn("rectangle", tex)
        self.assertIn("circle", tex)
        self.assertIn(r"\ifprintanswers$\bullet$\else$\bigcirc$\fi", tex)
        self.assertIn("Correct region(s): A.", tex)

    def test_multi_section_uses_numbered_question_and_parts(self):
        s1 = Section(title="Regex", questions=[EssayQuestion(prompt="Q1", points=2)])
        s2 = Section(title="Python", questions=[EssayQuestion(prompt="Q2", points=3)])
        tex = quiz_to_latex_exam(Quiz(title="Exam", sections=[s1, s2], language="de"))
        self.assertIn(r"\usepackage[ngerman]{babel}", tex)
        self.assertIn(r"\question \textbf{\large Regex} (2 Punkte)", tex)
        self.assertIn(r"\begin{parts}", tex)
        self.assertIn(r"\part[2]", tex)
        self.assertIn(r"\question \textbf{\large Python} (3 Punkte)", tex)
        self.assertIn(r"\part[3]", tex)

    def test_end_to_end_from_quizmd(self):
        md = (
            "---\n"
            "title: Sample Exam\n"
            "language: en\n"
            "---\n\n"
            "## 1. Basics [2pt]\n\n"
            "What is $2 + 2$?\n\n"
            "- [ ] 3\n"
            "- [x] 4\n"
        )
        quiz, _ = parse_quizmd(md)
        tex = quiz_to_latex_exam(quiz)
        self.assertIn(r"\title{Sample Exam}", tex)
        self.assertIn(r"$2 + 2$", tex)
        self.assertIn(r"\CorrectChoice 4", tex)

    def test_api_and_cli_export(self):
        import os
        import tempfile
        from pathlib import Path
        from qti_creator import export_latex_exam_api
        from qti_creator.cli import main

        md = (
            "---\n"
            "title: CLI Exam\n"
            "---\n\n"
            "## 1. Q1 [2pt]\n\n"
            "Pick one.\n\n"
            "- [x] A\n"
            "- [ ] B\n"
        )
        tmp_path = export_latex_exam_api(md, include_answers=True)
        try:
            content = Path(tmp_path).read_text(encoding="utf-8")
            self.assertIn(r"\title{CLI Exam}", content)
            self.assertIn("\n\\printanswers\n", content)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        with tempfile.TemporaryDirectory() as td:
            in_md = Path(td) / "quiz.md"
            out_tex = Path(td) / "out.tex"
            in_md.write_text(md, encoding="utf-8")
            rc = main(["exam", str(in_md), "-o", str(out_tex)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_tex.exists())
            self.assertIn(r"\CorrectChoice A", out_tex.read_text(encoding="utf-8"))

    def test_student_and_solution_have_identical_order(self):
        q = OrderQuestion(
            prompt="Order these.",
            items=[OrderItem("A"), OrderItem("B"), OrderItem("C"), OrderItem("D")],
            shuffle=True,
        )
        quiz = Quiz(title="Parity", questions=[q])
        student = quiz_to_latex_exam(quiz, include_answers=False)
        solutions = quiz_to_latex_exam(quiz, include_answers=True)
        # Body after \begin{questions} must be byte-for-byte identical
        self.assertEqual(
            student.split(r"\begin{questions}", 1)[1],
            solutions.split(r"\begin{questions}", 1)[1],
        )

    def test_fractional_points_and_german_localization(self):
        s1 = Section(
            title="Abschnitt 1",
            questions=[
                MultipleChoiceQuestion(
                    prompt="Wählen Sie.",
                    points=1.5,
                    choices=[Choice("A", True), Choice("B", False)],
                ),
                EssayQuestion(prompt="Erklären Sie.", points=2.5),
            ],
        )
        s2 = Section(title="Abschnitt 2", questions=[EssayQuestion(prompt="Zweite Frage.", points=1)])
        tex = quiz_to_latex_exam(Quiz(title="Prüfung", sections=[s1, s2], language="de"))
        self.assertIn(r"\usepackage[ngerman]{babel}", tex)
        self.assertIn(r"\question \textbf{\large Abschnitt 1} (4 Punkte)", tex)
        self.assertIn(r"\part[1.5]", tex)
        self.assertIn(r"\part[2.5]", tex)
        self.assertIn("Minimum 0 Punkte", tex)

    def test_inline_choice_preserves_latex_braces_and_math_in_fillin(self):
        md = (
            "## 1. Retrieval [1pt]\n\n"
            "`rain AND wind` returns {[**$\\{d_2\\}$**|$\\{d_1,d_2,d_3,d_4\\}$|$\\{d_1,d_4\\}$]}.\n"
        )
        quiz, _ = parse_quizmd(md)
        tex = quiz_to_latex_exam(quiz, include_answers=True)
        self.assertIn(r"\fillin[$\{d_2\}$]", tex)
        self.assertIn(r"\mbox{$\{d_2\}$}", tex)
        self.assertIn(r"\mbox{$\{d_1,d_2,d_3,d_4\}$}", tex)
        self.assertIn(r"\mbox{$\{d_1,d_4\}$}", tex)

    def test_markdown_image_with_size_suffix(self):
        md = "See diagram:\n![Spectrograms of vowels](session10-vowel-spectrograms.png =600x)"
        tex = markdown_to_latex(md)
        self.assertIn(
            r"\includegraphics[width=0.8\linewidth,height=0.4\textheight,keepaspectratio]{session10-vowel-spectrograms.png}",
            tex,
        )
        self.assertNotIn("=600x", tex)

    def test_wide_association_uses_letter_legend(self):
        targets = [
            AssociationTarget("question vs. statement", identifier="t1"),
            AssociationTarget("focused information", identifier="t2"),
            AssociationTarget("phrase structure", identifier="t3"),
            AssociationTarget("lexical differences", identifier="t4"),
            AssociationTarget("speaker emotion", identifier="t5"),
        ]
        q = AssociationQuestion(
            prompt="Match each example.",
            targets=targets,
            items=[AssociationItem("Example 1", target_ids=["t1"])],
        )
        tex = quiz_to_latex_exam(Quiz(title="Wide", questions=[q]))
        self.assertIn(r"\textbf{A:}~question vs. statement", tex)
        self.assertIn(r"\textbf{E:}~speaker emotion", tex)
        self.assertIn(r"\textbf{Item} & \textbf{A} & \textbf{B} & \textbf{C} & \textbf{D} & \textbf{E}", tex)

    def test_solution_starting_with_bracket_is_not_optional_argument(self):
        md = (
            "## 1. IPA [1pt]\n\n"
            "The consonant [g] is {[**voiced**|voiceless]}.\n\n"
            "### Feedback\n\n[g] is a voiced velar plosive.\n"
        )
        quiz, _ = parse_quizmd(md)
        tex = quiz_to_latex_exam(quiz, include_answers=True)
        self.assertNotIn("\\begin{solution}\n[", tex)
        self.assertIn("\\begin{solution}\\relax", tex)

    def test_kprim_as_mc(self):
        md = (
            "## 1. Python dicts [3pt]\n\n"
            "Consider the following statements about Python dictionaries:\n\n"
            "- [+] Keys must be hashable.\n"
            "- [-] Lists can be keys.\n"
            "- [+] Strings can be keys.\n"
            "- [-] Sets can be keys.\n"
        )
        quiz, _ = parse_quizmd(md)

        # Default: +/- table
        tex_default = quiz_to_latex_exam(quiz)
        self.assertIn(r"\textbf{Statement} & \textbf{+} & \textbf{$-$}", tex_default)
        self.assertIn("Mark each statement as true (+) or false ($-$).", tex_default)
        self.assertIn("4 correct: full credit; 3 correct: half credit; otherwise: no credit.", tex_default)

        # kprim_as_mc=True: checkboxes with MC response instruction + Kprim scoring instruction
        tex_mc = quiz_to_latex_exam(quiz, kprim_as_mc=True)
        self.assertNotIn(r"\textbf{Statement} & \textbf{+} & \textbf{$-$}", tex_mc)
        self.assertIn(r"\begin{checkboxes}", tex_mc)
        self.assertIn(r"\CorrectChoice Keys must be hashable.", tex_mc)
        self.assertIn(r"\choice Lists can be keys.", tex_mc)
        self.assertIn("Select all correct answers.", tex_mc)
        self.assertIn("4 correct: full credit; 3 correct: half credit; otherwise: no credit.", tex_mc)


if __name__ == "__main__":
    unittest.main()
