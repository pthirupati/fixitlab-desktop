from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("question_bank", "0034_scenario_authored_title")]
    operations = [migrations.AddField("scenario", "is_core", models.BooleanField(db_index=True, default=False))]
