"""A combined-ticket database lab holds MySQL tickets or PostgreSQL tickets, never both (scripts/practice_topic_authoring.py)."""
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from apps.vmware_sim import practice_composites

sys.path.insert(0, str(Path(settings.BASE_DIR).parent / "scripts"))


class OneDatabasePerLab(SimpleTestCase):
    def test_no_lab_mixes_mysql_and_postgresql(self):
        import practice_topic_authoring as topic

        mixed = {slug: entry["parts"] for slug, entry in practice_composites.table().items()
                 if entry["engine"] == "code" and topic.mixes_databases(entry["parts"])}
        self.assertEqual(mixed, {})

    def test_the_rule_sees_both_kinds_of_part(self):
        import practice_topic_authoring as topic

        self.assertTrue(topic.mixes_databases(["my-replica-seconds-behind-lies", "pg-promote-standby-replay-paused"]))
        self.assertTrue(topic.mixes_databases(["database-pitr-restore-plan-from-catalogue", "pgx-connection-budget-pools"]))
        self.assertTrue(topic.mixes_databases(["topic:innodb-durability@2", "topic:wal-gap@3"]))
        self.assertFalse(topic.mixes_databases(["pg-promote-standby-replay-paused", "topic:vac-horizon@2"]))
