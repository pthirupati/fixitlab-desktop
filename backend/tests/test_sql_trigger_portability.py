"""SQL lab fixtures must load on SQLite 3.45 (Ubuntu 24.04), which rejects schema-qualified DML targets in triggers."""
import re
from pathlib import Path

import yaml
from django.test import SimpleTestCase

SCENARIOS = Path(__file__).resolve().parents[2] / "scenarios"
BODY = re.compile(r"CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TRIGGER\b.*?\bBEGIN\b(.*?)\bEND;", re.S | re.I)
QUALIFIED = re.compile(
    r"(?:\bUPDATE(?:\s+OR\s+\w+)?|\bDELETE\s+FROM|\bINSERT(?:\s+OR\s+\w+)?\s+INTO)\s+\w+\.\w+", re.I)


def _strings(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


class TriggerPortabilityTests(SimpleTestCase):
    def test_no_trigger_writes_to_a_schema_qualified_table(self):
        seen, bad = 0, []
        for path in sorted(SCENARIOS.glob("*/*/scenario.yaml")):
            raw = path.read_text(encoding="utf-8")
            if "TRIGGER" not in raw:
                continue
            for text in _strings(yaml.load(raw, Loader=yaml.CSafeLoader)):
                for body in BODY.findall(text):
                    seen += 1
                    bad += [f"{path.parent.name}: {m}" for m in QUALIFIED.findall(body)]
        self.assertGreater(seen, 50)
        self.assertEqual(bad, [])
