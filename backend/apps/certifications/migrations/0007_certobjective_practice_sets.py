from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("certifications", "0006_certificate_revocation")]

    operations = [migrations.AddField("certobjective", "practice_sets", models.JSONField(blank=True, default=list))]
