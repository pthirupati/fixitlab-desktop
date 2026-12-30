"""Round blueprints (one module per round kind).  Each module exposes ``AGENDA`` (spoken agenda clause) and
``build(ctx) -> {"warmup": [Question], "core": [entry, ...]}``; ``plan.py`` owns stages, timing and memory-aware selection."""

from . import (  # noqa: F401
    bar_raiser,
    behavioural,
    customer_discovery,
    decomposition,
    hiring_manager,
    recruiter_screen,
    system_design,
    technical_deep_dive,
)

BLUEPRINTS = {
    "recruiter_screen": recruiter_screen,
    "hiring_manager": hiring_manager,
    "technical_deep_dive": technical_deep_dive,
    "system_design": system_design,
    "behavioural": behavioural,
    "bar_raiser": bar_raiser,
    "customer_discovery": customer_discovery,
    "decomposition": decomposition,
}
