from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("briefs", "0004_alter_change_new_status_alter_change_old_status"),
    ]

    operations = [
        migrations.AddField(
            model_name="brief",
            name="analysis_source",
            field=models.CharField(
                choices=[("ai", "AI"), ("basic", "Basic (rules only)")],
                default="ai",
                max_length=10,
            ),
        ),
    ]
