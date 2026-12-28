import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("question_bank", "0001_initial"),
        ("jira_integration", "0004_pending_team_reply"),
    ]

    operations = [
        migrations.CreateModel(
            name="JiraTicketRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("issue_key", models.CharField(max_length=50)),
                ("run_number", models.PositiveIntegerField(default=1)),
                ("final_status", models.CharField(blank=True, default="", max_length=50)),
                ("summary", models.CharField(blank=True, default="", max_length=255)),
                ("priority", models.CharField(blank=True, default="Medium", max_length=30)),
                ("solved", models.BooleanField(default=False)),
                ("session_id", models.CharField(blank=True, default="", max_length=64)),
                ("comments", models.JSONField(blank=True, default=list)),
                ("activity", models.JSONField(blank=True, default=list)),
                ("archived_at", models.DateTimeField(auto_now_add=True)),
                (
                    "scenario",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="jira_ticket_runs",
                        to="question_bank.scenario",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="jira_ticket_runs",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-archived_at", "-id"],
            },
        ),
        migrations.AddIndex(
            model_name="jiraticketrun",
            index=models.Index(fields=["user", "issue_key"], name="jira_integ_run_user_key_idx"),
        ),
    ]
