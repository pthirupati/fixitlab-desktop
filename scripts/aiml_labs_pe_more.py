"""All the additional pe-* labs (written after the first seven in aiml_labs_pe.py)."""
from __future__ import annotations

import aiml_labs_pe_b
import aiml_labs_pe_b2

LABS: dict[str, dict] = {}
for _m in (aiml_labs_pe_b, aiml_labs_pe_b2):
    LABS.update(_m.LABS)
