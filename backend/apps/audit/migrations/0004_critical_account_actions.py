from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("audit", "0003_add_auditlog_indexes"),
    ]

    operations = [
        migrations.AlterField(
            model_name="auditlog",
            name="action",
            field=models.CharField(
                choices=[
                    ("login", "Login"),
                    ("login_failed", "Login Failed"),
                    ("logout", "Logout"),
                    ("lab_start", "Lab Start"),
                    ("lab_stop", "Lab Stop"),
                    ("lab_reset", "Lab Reset"),
                    ("validate", "Validation"),
                    ("admin_action", "Admin Action"),
                    ("payment_failed", "Payment Failed"),
                    ("security_alert", "Security Alert"),
                    ("error", "Error"),
                    ("session_revoked", "Session Revoked"),
                    ("account_export", "Account Export"),
                    ("account_delete", "Account Delete"),
                    ("password_changed", "Password Changed"),
                    ("entitlement_changed", "Entitlement Changed"),
                    ("refund_applied", "Refund Applied"),
                ],
                max_length=50,
            ),
        ),
    ]
