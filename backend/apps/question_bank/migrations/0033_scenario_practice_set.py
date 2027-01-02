from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("question_bank", "0032_scenario_is_practice")]

    operations = [
        migrations.AddField("scenario", "practice_set", models.CharField(blank=True, db_index=True, default="", max_length=100)),
        migrations.AddField("scenario", "set_number", models.PositiveSmallIntegerField(default=0)),
        migrations.AddField("scenario", "set_size", models.PositiveSmallIntegerField(default=0)),
    ]
