"""The second set of track lessons (delivery, observability, data, programming, security and applications)."""
from __future__ import annotations

from . import tb_code, tb_data, tb_delivery, tb_observe, tb_sec

LESSONS = (*tb_data.LESSONS, *tb_observe.LESSONS, *tb_delivery.LESSONS, *tb_code.LESSONS, *tb_sec.LESSONS)
