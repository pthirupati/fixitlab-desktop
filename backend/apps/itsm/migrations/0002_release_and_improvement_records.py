from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('itsm', '0001_initial')]

    operations = [
        migrations.AlterField(
            model_name='itsmticket',
            name='ticket_type',
            field=models.CharField(choices=[('incident', 'Incident'), ('request', 'Service Request'), ('change', 'Change'), ('problem', 'Problem'), ('release', 'Release'), ('improvement', 'Improvement')], default='incident', max_length=20),
        ),
    ]
