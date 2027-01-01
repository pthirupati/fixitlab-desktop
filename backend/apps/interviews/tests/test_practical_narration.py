from django.test import SimpleTestCase

from apps.interviews.services.practical_narration import remark


class RemarkTests(SimpleTestCase):
    def test_remarks_follow_what_was_typed(self):
        self.assertIn("hard to undo", remark("rm -rf /var/tmp/x", 0))
        self.assertIn("changing something", remark("systemctl restart nginx", 0))
        self.assertIn("logs", remark("journalctl -u nginx", None))
        self.assertIn("did not succeed", remark("systemctl restart nginx", 1))
        self.assertEqual(remark("pwd", 0), "")
        self.assertEqual(remark("   ", 0), "")
