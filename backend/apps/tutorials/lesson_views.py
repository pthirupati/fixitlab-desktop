"""API of the interactive lessons. Everything that counts as progress is decided here, from the server's own machine."""
from __future__ import annotations

import json

from django.db import transaction
from rest_framework.response import Response
from rest_framework.views import APIView

from . import lesson_runtime as runtime
from .lessons import LESSONS, get_lesson
from .lessons.base import QUIZ, RUN, TASK, Lesson, Step
from .models import LessonEnvironment, LessonStepProgress
from .quiz_grading import grade


def _passed_ids(user, lesson: Lesson) -> list[str]:
    done = set(LessonStepProgress.objects.filter(user=user, lesson_slug=lesson.slug).values_list("step_id", flat=True))
    return [s.id for s in lesson.graded_steps if s.id in done]


def _summary(lesson: Lesson, passed: int) -> dict:
    total = len(lesson.graded_steps)
    return {
        "slug": lesson.slug, "tech": lesson.tech, "title": lesson.title, "level": lesson.level,
        "minutes": lesson.minutes, "summary": lesson.summary, "steps_total": total, "steps_passed": passed,
        "completed": passed >= total,
    }


def _progress(user, lesson: Lesson) -> dict:
    passed = _passed_ids(user, lesson)
    return {"passed_steps": passed, "completed": len(passed) >= len(lesson.graded_steps)}


def _step_payload(lesson: Lesson, step: Step, passed: bool) -> dict:
    out = {"id": step.id, "kind": step.kind, "title": step.title, "say": step.say}
    if step.kind == RUN:
        out.update(commands=list(step.commands), how=step.how, outputs=runtime.reference_outputs(lesson.slug).get(step.id, []))
    elif step.kind == TASK:
        out.update(hints=list(step.hints), how=step.how)
        if passed:  # the solution is shown only once the learner's own machine passed the check
            out["outputs"] = runtime.reference_outputs(lesson.slug).get(step.id, [])
    elif step.kind == QUIZ:
        out.update(question=step.question, options=list(step.options))
        if passed:
            out.update(answer=step.answer, explanation=step.explanation)
    return out


def _terminal(env: runtime.LessonEnv) -> dict:
    return {"prompt": env.prompt, "transcript": env.transcript}


class _LessonView(APIView):
    """Signed-in only (the project default permission); the machine is private to the user."""

    def _lesson(self, slug: str) -> Lesson | None:
        return get_lesson(slug)

    def _missing(self):
        return Response({"error": "Lesson not found"}, status=404)

    def _machine(self, request, lesson: Lesson):
        """(cached machine slot, stored command list) of this learner."""
        row, _ = LessonEnvironment.objects.get_or_create(user=request.user, lesson_slug=lesson.slug)
        return runtime.slot_for((request.user.pk, lesson.slug)), row


class LessonListView(APIView):
    """GET /api/tutorials/lessons/"""

    def get(self, request):
        counts: dict[str, set] = {}
        for slug, step_id in LessonStepProgress.objects.filter(user=request.user).values_list("lesson_slug", "step_id"):
            counts.setdefault(slug, set()).add(step_id)
        return Response({"lessons": [
            _summary(lesson, len(counts.get(lesson.slug, set()) & {s.id for s in lesson.graded_steps})) for lesson in LESSONS
        ]})


class LessonDetailView(_LessonView):
    """GET /api/tutorials/lessons/<slug>/"""

    def get(self, request, slug):
        lesson = self._lesson(slug)
        if lesson is None:
            return self._missing()
        slot, row = self._machine(request, lesson)
        with slot.lock:
            terminal = _terminal(runtime.sync(slot, lesson, list(row.commands)))
        passed = _passed_ids(request.user, lesson)
        return Response({
            **_summary(lesson, len(passed)),
            "plain": {"simple": lesson.simple, "analogy": lesson.analogy, "why": lesson.why,
                      "words": [{"term": t, "meaning": m} for t, m in lesson.words]},
            "diagram": lesson.diagram,
            "parts": [{"name": n, "does": d, "breaks": b} for n, d, b in lesson.parts],
            "failures": [{"symptom": s, "check": c, "fix": f} for s, c, f in lesson.failures],
            "real_world": lesson.real_world,
            "steps": [_step_payload(lesson, s, s.id in passed) for s in lesson.steps],
            "passed_steps": passed,
            "terminal": terminal,
        })


class LessonRunView(_LessonView):
    """POST /api/tutorials/lessons/<slug>/run/ {command}"""

    def post(self, request, slug):
        lesson = self._lesson(slug)
        if lesson is None:
            return self._missing()
        frame = request.data.get("editor")
        if frame is not None:
            return self._edit(request, lesson, frame)
        command = request.data.get("command")
        if not isinstance(command, str) or len(command) > runtime.MAX_COMMAND_LEN or command.startswith(("\x00", "\x01")):
            return Response({"error": f"command must be text of at most {runtime.MAX_COMMAND_LEN} characters"}, status=400)
        command = command.strip()
        slot, row = self._machine(request, lesson)
        with slot.lock, transaction.atomic():
            row = LessonEnvironment.objects.select_for_update().get(pk=row.pk)
            commands = list(row.commands)
            env = runtime.sync(slot, lesson, commands)
            if not command or command.startswith("#"):
                return Response({"output": "", "exit_code": 0, "prompt": env.prompt})
            if len(commands) >= runtime.MAX_HISTORY:
                return Response({"error": "This machine has a long history. Use Reset lesson to start a fresh one; "
                                          "your passed steps are kept."}, status=409)
            output, code = env.run(command)
            slot.applied.append(command)
            row.commands = commands + [command]
            row.save(update_fields=["commands", "updated_at"])
            reply = {"output": output, "exit_code": code, "prompt": env.prompt}
            opened = env.editor_descriptor()
            if opened:
                reply["editor"] = opened
            return Response(reply)

    def _edit(self, request, lesson: Lesson, frame):
        """A write or quit from the editor over the lesson terminal."""
        if not isinstance(frame, dict) or frame.get("action") not in ("write", "finish"):
            return Response({"error": "unknown editor request"}, status=400)
        kept = {k: frame[k] for k in ("action", "content", "force", "path", "choice") if k in frame}
        entry = runtime.EDITOR_PREFIX + json.dumps(kept)
        if len(str(kept.get("content", ""))) > runtime.MAX_EDIT:
            return Response({"ok": False, "message": "E514: write error: the file is too large for this lesson"})
        slot, row = self._machine(request, lesson)
        with slot.lock, transaction.atomic():
            row = LessonEnvironment.objects.select_for_update().get(pk=row.pk)
            commands = list(row.commands)
            env = runtime.sync(slot, lesson, commands)
            if len(commands) >= runtime.MAX_HISTORY:
                return Response({"ok": False, "message": "E514: write error: this machine has a long history; use Reset lesson"})
            env.run(entry)
            slot.applied.append(entry)
            row.commands = commands + [entry]
            row.save(update_fields=["commands", "updated_at"])
            return Response({**env.editor_result, "prompt": env.prompt, "transcript": env.transcript})


class LessonCheckView(_LessonView):
    """POST /api/tutorials/lessons/<slug>/check/ {step_id}"""

    def post(self, request, slug):
        lesson = self._lesson(slug)
        if lesson is None:
            return self._missing()
        step = next((s for s in lesson.steps if s.id == request.data.get("step_id")), None)
        if step is None or step.kind not in (RUN, TASK):
            return Response({"error": "That step is not checked on the machine"}, status=400)
        slot, row = self._machine(request, lesson)
        with slot.lock:
            done, detail = runtime.check_step(runtime.sync(slot, lesson, list(row.commands)), step)
        if done:
            LessonStepProgress.objects.get_or_create(user=request.user, lesson_slug=lesson.slug, step_id=step.id)
        payload = {"passed": done, "detail": detail, **_progress(request.user, lesson)}
        if done:
            payload["step"] = _step_payload(lesson, step, True)
        return Response(payload)


class LessonQuizView(_LessonView):
    """POST /api/tutorials/lessons/<slug>/quiz/ {step_id, choice}"""

    def post(self, request, slug):
        lesson = self._lesson(slug)
        if lesson is None:
            return self._missing()
        step = next((s for s in lesson.steps if s.id == request.data.get("step_id") and s.kind == QUIZ), None)
        if step is None:
            return Response({"error": "No such question"}, status=400)
        result = grade({"question": step.question, "options": list(step.options), "answer": step.answer,
                        "explanation": step.explanation}, [request.data.get("choice")])
        if result["passed"]:
            LessonStepProgress.objects.get_or_create(user=request.user, lesson_slug=lesson.slug, step_id=step.id)
        first = result["results"][0]
        return Response({"passed": result["passed"], **{k: first[k] for k in ("answer", "explanation") if k in first},
                         **_progress(request.user, lesson)})


class LessonResetView(_LessonView):
    """POST /api/tutorials/lessons/<slug>/reset/ - a fresh machine; verified steps stay verified."""

    def post(self, request, slug):
        lesson = self._lesson(slug)
        if lesson is None:
            return self._missing()
        LessonEnvironment.objects.filter(user=request.user, lesson_slug=lesson.slug).update(commands=[])
        runtime.forget((request.user.pk, lesson.slug))
        slot, row = self._machine(request, lesson)
        with slot.lock:
            return Response({"terminal": _terminal(runtime.sync(slot, lesson, []))})
