"""
Pantalla "Enlaces de evaluación": su permiso (generar_enlaces_evaluacion) y su opción en el menú de RH.
No se le da a nadie: los administradores ya la ven y a los demás se les asigna el permiso.
"""
from django.db import migrations

LINK = '/admin/enlaces-evaluacion/'
CODENAME = 'generar_enlaces_evaluacion'
NOMBRE = 'Puede ver la vista: Enlaces de evaluación (entran como el empleado)'


def agregar(apps, schema_editor):
    # El permiso se crea aquí porque Django lo crea hasta el final del migrate y la opción del menú lo necesita
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    Modulo = apps.get_model('core_app', 'ModuloSistema')
    Opcion = apps.get_model('core_app', 'OpcionModulo')
    tipo, _ = ContentType.objects.get_or_create(app_label='rh', model='evaluacion')
    permiso, _ = Permission.objects.get_or_create(content_type=tipo, codename=CODENAME, defaults={'name': NOMBRE})
    modulo = Modulo.objects.filter(slug='rh').first()
    if modulo:
        Opcion.objects.get_or_create(modulo=modulo, link=LINK, defaults={
            'titulo': 'Enlaces de evaluación', 'grupo': 'Evaluaciones de Desempeño', 'icono': 'qr_code_2',
            'orden': 4, 'permiso_requerido': permiso})


def quitar(apps, schema_editor):
    apps.get_model('core_app', 'OpcionModulo').objects.filter(link=LINK).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('rh', '0038_entregas_na_contestada'),
        ('core_app', '0005_accesos_iniciales'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='evaluacion',
            options={
                'managed': True,
                'permissions': [
                    ('ver_panel_evaluacion', 'Puede ver la vista: Mi Panel de Evaluación'),
                    ('ver_consolidado_resultados', 'Puede ver la vista: Consolidado Resultados'),
                    ('ver_asignacion_competencias', 'Puede ver la vista: Asignación de Competencias'),
                    (CODENAME, NOMBRE),
                ],
                'verbose_name': 'Evaluación',
                'verbose_name_plural': 'Evaluaciones',
            },
        ),
        migrations.RunPython(agregar, quitar),
    ]
