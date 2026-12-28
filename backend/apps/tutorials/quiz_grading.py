"""Server-side quiz grading: the browser never holds the answers before it passes.

Two quiz shapes are supported:
  single: {question, options[], answer, explanation}
  module: {title?, pass_score?, questions: [{question, options[], answer, explanation}]}
"""

from .quiz_bank import quiz_for_tutorial

_HEADINGS = ("assess", "quiz", "checkpoint", "practice question")
_PRIVATE = ("answer", "explanation")


def section_quiz(section) -> dict | None:
    """The full quiz (with answers) for a section, or None."""
    if section.quiz_json:
        return section.quiz_json
    heading = (section.heading or "").lower()
    if not any(k in heading for k in _HEADINGS):
        return None
    # A scored end-of-module quiz built from this lesson's own content; stable per lesson.
    return quiz_for_tutorial(section.tutorial)


def public_quiz(quiz: dict | None) -> dict | None:
    """The quiz as sent to the browser: no answers, no explanations."""
    if not quiz:
        return None
    shown = {k: v for k, v in quiz.items() if k not in _PRIVATE}
    if isinstance(quiz.get("questions"), list):
        shown["questions"] = [
            {k: v for k, v in q.items() if k not in _PRIVATE}
            for q in quiz["questions"]
            if isinstance(q, dict)
        ]
    return shown


def _questions(quiz: dict) -> tuple[list[dict], float]:
    """Askable questions and pass ratio; mirrors normalize() in TutorialQuiz.jsx."""
    def askable(q):
        return (isinstance(q, dict) and q.get("question")
                and isinstance(q.get("options"), list) and len(q["options"]) >= 2)

    if isinstance(quiz.get("questions"), list) and quiz["questions"]:
        score = quiz.get("pass_score")
        score = score if isinstance(score, (int, float)) else 0.6
        return [q for q in quiz["questions"] if askable(q)], float(score)
    return ([quiz] if askable(quiz) else []), 1.0


def grade(quiz: dict, choices: list) -> dict:
    questions, pass_score = _questions(quiz)
    marks = []
    for i, question in enumerate(questions):
        choice = choices[i] if i < len(choices) else None
        try:
            marks.append(type(choice) is int and choice == int(question.get("answer")))
        except (TypeError, ValueError):
            marks.append(False)
    total = len(questions)
    right = sum(marks)
    passed = bool(total) and right / total >= pass_score
    results = []
    for question, mark in zip(questions, marks):
        item = {"correct": mark}
        if passed:
            item["answer"] = question.get("answer")
            item["explanation"] = question.get("explanation", "")
        results.append(item)
    return {"passed": passed, "correct_count": right, "total": total, "results": results}
