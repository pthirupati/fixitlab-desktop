"""Which labs are command practice: the expected commands change a few recorded settings, with no system behind them.

Product labs declared with the product kit (terminal), the file-checked Terraform tool labs and the Windows product
cmdlet labs. They are graded on state, but a command outside the listed ones does nothing, so the interface says so.
A lab leaves this set when it moves onto a console engine.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def slugs() -> frozenset:
    from apps.labs.provisioner.simulation import linux_labs  # noqa: F401  (registers the tracks)
    from apps.labs.tracks.product_kit import OWN
    from apps.vmware_sim.windows_product import WLABS

    return frozenset(OWN) | frozenset(WLABS)
