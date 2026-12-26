from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0001_schema")]
    operations = [
        migrations.RunSQL("""
    CREATE TABLE preferences(id INTEGER PRIMARY KEY, hours INTEGER CHECK(hours BETWEEN 2 AND 720),
    warn INTEGER CHECK(warn>0 AND warn<hours));
    INSERT INTO preferences VALUES(1,48,4);
    """)
    ]
