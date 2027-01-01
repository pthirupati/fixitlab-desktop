"""Family module of the cyber range: importing it registers every `cybersecurity` lab with the security workbench."""

from __future__ import annotations

from . import secrange_labs_basics, secrange_labs_detect, secrange_labs_identity, secrange_labs_offense, secrange_labs_response  # noqa: F401
from . import secrange_labs_creds, secrange_labs_vm, secrange_labs_web  # noqa: F401
from .secrange_kit import SPECS  # noqa: F401
