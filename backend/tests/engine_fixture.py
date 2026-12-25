"""Some tests use a lab slug only as a fixture for a terminal-engine feature (boot menu, hot-added disk, subscription
refresh ...).  Once a slug belongs to a lab in the Linux registry the registry builds its world instead, so these tests
set the registry entry aside for their own duration."""

from unittest import mock

from apps.labs.provisioner.simulation import linux_labs


def use_engine_preset(testcase, *slugs):
    patcher = mock.patch.dict(linux_labs.LABS)
    patcher.start()
    testcase.addCleanup(patcher.stop)
    for slug in slugs:
        linux_labs.LABS.pop(slug, None)
