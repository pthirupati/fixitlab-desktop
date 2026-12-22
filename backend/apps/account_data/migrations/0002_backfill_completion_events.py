from django.db import migrations


def backfill(apps, schema_editor):
    """Preserve history: one event per already-verified completed LabSession."""
    LabSession = apps.get_model("labs", "LabSession")
    Event = apps.get_model("account_data", "LabCompletionEvent")
    qs = (
        LabSession.objects.filter(validation_passed=True, status="COMPLETED")
        .select_related("scenario")
        .order_by("started_at")
    )
    batch = []
    for s in qs.iterator(chunk_size=500):
        batch.append(Event(
            user_id=s.user_id, session_id=s.id, scenario_slug=s.scenario.slug,
            score=s.score or 0, hints_used=s.hints_used or 0,
            completed_at=s.ended_at or s.started_at,
        ))
        if len(batch) >= 500:
            Event.objects.bulk_create(batch, ignore_conflicts=True)
            batch = []
    if batch:
        Event.objects.bulk_create(batch, ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [("account_data", "0001_initial"), ("labs", "0012_incidentrun_postmortem_and_more")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
