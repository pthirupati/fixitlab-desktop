"""Registry of interactive lessons.  Modules are imported explicitly so that frozen (PyInstaller) builds include them."""
from __future__ import annotations

from . import (ansible, cloud, datacenter, docker, git, gpu, kubernetes, linux_basics, linux_network, linux_services, netapp,
               networking, projects, security, shell_scripting, terraform)
from .base import Lesson

LESSONS: tuple[Lesson, ...] = (
    *linux_basics.LESSONS,
    *linux_services.LESSONS,
    *linux_network.LESSONS,
    *git.LESSONS,
    *docker.LESSONS,
    *kubernetes.LESSONS,
    *shell_scripting.LESSONS,
    *ansible.LESSONS,
    *terraform.LESSONS,
    *cloud.LESSONS,
    *netapp.LESSONS,
    *networking.LESSONS,
    *security.LESSONS,
    *datacenter.LESSONS,
    *projects.LESSONS,
    *gpu.LESSONS,
)
_BY_SLUG = {lesson.slug: lesson for lesson in LESSONS}


def get_lesson(slug: str) -> Lesson | None:
    return _BY_SLUG.get(slug)
