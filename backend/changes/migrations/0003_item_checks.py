from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('changes', '0002_motion_previews'),
    ]

    operations = [
        migrations.AddField(
            model_name='changesetitem',
            name='checks',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
