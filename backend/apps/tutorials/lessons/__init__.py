"""Registry of interactive lessons.  Modules are imported explicitly so that frozen (PyInstaller) builds include them."""
from __future__ import annotations

from . import (ansible, cloud, databases, datacenter, development, docker, enterprise, git, gpu, hardware, kubernetes,
               linux_basics, linux_network, linux_services, netapp, networking, observability, operations, projects, security,
               shell_scripting, terraform, tracks_b)
from . import engine_depth, gpu_depth, linux_depth, tracks_cloud, tracks_gpu_ai, tracks_infra, tracks_net, tracks_platform
from . import capstones, security_practicals
from . import ansible_depth, aws_depth, git_depth, net_depth, tf_depth
from . import rest_delivery, rest_dev, rest_infra, rest_storage
from .base import Lesson
from .tracks import in_track_order

LESSONS: tuple[Lesson, ...] = in_track_order((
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
    *capstones.LESSONS,
    *gpu.LESSONS,
    *hardware.LESSONS,
    *databases.LESSONS,
    *development.LESSONS,
    *observability.LESSONS,
    *enterprise.LESSONS,
    *operations.LESSONS,
    *tracks_b.LESSONS,
    *tracks_platform.LESSONS,
    *tracks_net.LESSONS,
    *tracks_infra.LESSONS,
    *tracks_cloud.LESSONS,
    *tracks_gpu_ai.LESSONS,
    *gpu_depth.LESSONS,
    *engine_depth.LESSONS,
    *linux_depth.LESSONS,
    *security_practicals.LESSONS,
    *net_depth.LESSONS,
    *tf_depth.LESSONS,
    *git_depth.LESSONS,
    *ansible_depth.LESSONS,
    *aws_depth.LESSONS,
    *rest_infra.LESSONS,
    *rest_storage.LESSONS,
    *rest_delivery.LESSONS,
    *rest_dev.LESSONS,
))
_BY_SLUG = {lesson.slug: lesson for lesson in LESSONS}


def get_lesson(slug: str) -> Lesson | None:
    return _BY_SLUG.get(slug)
