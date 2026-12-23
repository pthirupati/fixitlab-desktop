from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("question_bank", "0031_scenario_guided_mode"),
    ]

    operations = [
        migrations.AddField(
            model_name="scenario",
            name="is_practice",
            field=models.BooleanField(
                db_index=True, default=False, help_text="Unscored practice lab (never awards a pass)"
            ),
        ),
    ]
