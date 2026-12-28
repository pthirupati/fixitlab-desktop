"""Registry of interactive lessons.  Modules are imported explicitly so that frozen (PyInstaller) builds include them."""
from __future__ import annotations

from . import docker, git, gpu, kubernetes, linux_basics, linux_network, linux_services
from .base import Lesson

LESSONS: tuple[Lesson, ...] = (
    *linux_basics.LESSONS,
    *linux_services.LESSONS,
    *linux_network.LESSONS,
    *git.LESSONS,
    *docker.LESSONS,
    *kubernetes.LESSONS,
    *gpu.LESSONS,
)
_BY_SLUG = {lesson.slug: lesson for lesson in LESSONS}


def get_lesson(slug: str) -> Lesson | None:
    return _BY_SLUG.get(slug)
