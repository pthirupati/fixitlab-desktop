"""Further lessons so that every level of the dev tracks has at least three."""
from __future__ import annotations

from . import rest_dev_data, rest_dev_fde, rest_dev_gpu, rest_dev_hosts, rest_dev_html, rest_dev_java, rest_dev_js, rest_dev_node, rest_dev_prompt, rest_dev_psoft, rest_dev_python, rest_dev_react, rest_dev_soc

_MODULES = (rest_dev_python, rest_dev_js, rest_dev_node, rest_dev_react, rest_dev_java, rest_dev_html, rest_dev_prompt, rest_dev_data, rest_dev_fde, rest_dev_soc, rest_dev_psoft, rest_dev_hosts, rest_dev_gpu)

# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Python", "JavaScript", "Node.js", "React", "Java", "HTML", "Prompt engineering", "AI/ML", "Data science",
                   "Forward deployed engineering", "SOC", "Cybersecurity",
                   "PeopleSoft", "Security", "RHEL", "AI infrastructure", "NVIDIA GPU", "AMD GPU")
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = tuple(entry for module in _MODULES for entry in module.ANSWER_ONLY)
LESSONS: tuple = tuple(lesson for module in _MODULES for lesson in module.LESSONS)
