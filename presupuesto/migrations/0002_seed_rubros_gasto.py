from django.db import migrations

RUBROS = [
    (1, 'Honorarios: Profesores visitantes / jurado de tesis'),
    (2, 'Inscripciones a eventos'),
    (3, 'Tiquete asistencia a congreso'),
    (4, 'Tiquete + ayuda de estancia'),
    (5, 'Elementos para laboratorio'),
    (6, 'Publicación de artículo'),
    (7, 'Otro'),
]


def seed_rubros(apps, schema_editor):
    RubroGasto = apps.get_model('presupuesto', 'RubroGasto')
    for orden, nombre in RUBROS:
        RubroGasto.objects.update_or_create(orden=orden, defaults={'nombre': nombre})


def unseed_rubros(apps, schema_editor):
    RubroGasto = apps.get_model('presupuesto', 'RubroGasto')
    RubroGasto.objects.filter(orden__in=[orden for orden, _ in RUBROS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('presupuesto', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_rubros, unseed_rubros),
    ]
