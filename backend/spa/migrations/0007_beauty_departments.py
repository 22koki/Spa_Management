from django.db import migrations, models

import spa.models


DEPARTMENTS = [('spa', 'Spa'), ('barber', 'Barber Shop'), ('nails', 'Nail Parlour'), ('salon', 'Hair Salon')]


class Migration(migrations.Migration):
    dependencies = [('spa', '0006_businesssettings_reminder_attempts_and_more')]

    operations = [
        migrations.AddField('service', 'department', models.CharField(choices=DEPARTMENTS, default='spa', max_length=12)),
        migrations.AddField('room', 'department', models.CharField(choices=DEPARTMENTS, default='spa', max_length=12)),
        migrations.AddField('service', 'image_url', models.URLField(blank=True)),
        migrations.AddField('service', 'is_active', models.BooleanField(default=True)),
        migrations.AddField('staffprofile', 'departments', models.JSONField(default=spa.models.default_staff_departments)),
    ]
