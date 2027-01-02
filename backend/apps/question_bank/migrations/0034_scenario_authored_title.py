from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("question_bank", "0033_scenario_practice_set")]
    operations = [
        migrations.AddField("scenario", "authored_title", models.CharField(blank=True, default="", max_length=255)),
    ]
