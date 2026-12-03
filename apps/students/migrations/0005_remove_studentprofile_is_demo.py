from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('students', '0004_studentprofile_is_demo'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='studentprofile',
            name='is_demo',
        ),
    ]
