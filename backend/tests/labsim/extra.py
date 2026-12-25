"""Reference solutions for labs that had none anywhere in the repository, and the fallback that types a lab's own
``solution.commands_run`` into its terminal. ``solutions(scenarios)`` is merged last by ``providers.collect``."""
from __future__ import annotations

import importlib

import prompt_specs  # scripts/ is on the path: providers adds it before importing this module

from .code_refs import CODE
from .providers import Solution


def prompt_for(success: dict) -> str:
    """A prompt that satisfies one exercise's success criteria (see apps.labs.prompt_eval)."""
    terms = []
    for key in ("require", "any_of"):
        terms += [group[0] for group in success.get(key) or []]
    for group in success.get("must_contain_all") or []:
        terms += list(group)
    limit = int(success.get("max_words") or 0)
    if limit and limit < 60:
        words = ["You are a tutor."] if success.get("require_any_role") else []
        if terms:
            words.append("Explain the " + " and ".join(terms) + " briefly.")
        else:
            words.append("Summarize the report in 3 bullets.")
    else:
        words = ["You are a helpful technical tutor for a developer audience."]
        if terms:
            words.append("This concerns the " + " and the ".join(terms) + " .")
        words.append("Explain the specific task step by step, answer only from the context, and list the result as bullet points "
                     "in under 80 words with a friendly tone for a beginner.")
    if success.get("has_delimiter"):
        words.append("<document>\nLabs stop after 30 minutes of inactivity.\n</document>\nThen summarize the document above.")
    if success.get("requires_json_request"):
        words.append("Respond only with valid JSON.")
    if success.get("mentions_example") or success.get("min_example_pairs"):
        words.append('For example: Input: "great" -> Output: positive.')
        for n in range(1, int(success.get("min_example_pairs") or 1)):
            words.append(f'Input: "awful {n}" -> Output: negative.')
    text = " ".join(words)
    for n in range(int(success.get("min_list_items") or 0)):
        text += f"\n{n + 1}. Review item number {n + 1} from the list."
    while len(text.split()) < int(success.get("min_words") or 0):
        text += " Keep every detail concrete and clearly scoped for this request."
    return text


def solutions(scenarios: dict) -> dict:
    out = {slug: Solution("code", "labsim.code_refs", data={"solution.py": src}) for slug, src in CODE.items()}
    written = importlib.import_module("prompt_practice_content").references()
    for slug, data in scenarios.items():
        spec = data.get("coding_spec") or {}
        if spec.get("kind") == "prompt":
            exercises = (spec.get("prompt_config") or {}).get("exercises") or []
            out[slug] = Solution("prompt", "labsim.extra.prompt_for",
                                 data={e["id"]: prompt_for(e.get("success") or {}) for e in exercises})
            if slug in written:                    # the reference the learner is shown is the one that must pass
                out[slug] = Solution("prompt", "prompt_practice_content", data=written[slug])
            if slug in prompt_specs.LABS:          # task-graded: only the authored reference does the job
                lab = prompt_specs.LABS[slug]
                out[slug] = Solution("prompt", "prompt_specs", data={lab["exercise"]: lab["reference"]})
    return out


def documented_commands(data: dict) -> list[str]:
    """The lab's own written solution, as terminal lines."""
    return [str(c) for c in ((data.get("solution") or {}).get("commands_run") or []) if str(c).strip()]


def service_repair(commands: list[str]) -> list[str]:
    """A written solution that only checks ``systemctl is-active X``: the hints say to restart X, so do that."""
    if len(commands) == 1 and commands[0].startswith("systemctl is-active "):
        service = commands[0].split()[-1]
        return [f"systemctl restart {service}", commands[0]]
    return commands
