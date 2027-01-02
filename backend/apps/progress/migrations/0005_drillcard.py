import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("progress", "0004_learninggoal"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="DrillCard",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("drill_id", models.CharField(max_length=60)),
                ("box", models.PositiveSmallIntegerField(default=0)),
                ("due_at", models.DateTimeField()),
                ("reps", models.PositiveIntegerField(default=0)),
                ("lapses", models.PositiveIntegerField(default=0)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="drill_cards",
                                           to=settings.AUTH_USER_MODEL)),
            ],
            options={"unique_together": {("user", "drill_id")}},
        ),
    ]
