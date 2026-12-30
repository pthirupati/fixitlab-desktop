"""A piped firewall rule selects its own filter, as in PowerShell."""
from django.test import SimpleTestCase

from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import get_lesson


class PipedFirewallFilterTests(SimpleTestCase):
    def test_address_and_port_filters_accept_a_piped_rule(self):
        env = runtime.LessonEnv(get_lesson("windows-firewall-scoped-rule"))
        for filter_name in ("Address", "Port"):
            output, code = env.run(f"Get-NetFirewallRule -DisplayName 'Legacy app (any source)' | Get-NetFirewall{filter_name}Filter")
            self.assertEqual(code, 0, output)
