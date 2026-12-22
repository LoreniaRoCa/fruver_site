"""
Agrega al grupo "Vacaciones" del menú de RH las pantallas que usan la copia de CONTPAQi:
"Por periodo de pago" y "Comparativo con nómina". Quedan solo para superusuario, como el resto
de Vacaciones mientras no se libera (en MODO_PRUEBA se muestran).
"""
from django.db import migrations
from django.db.models import F

GRUPO = 'Vacaciones'
OPCIONES = [
    (13, 'Por periodo de pago', '/admin/rh/vacaciones/periodo-pago/', 'calendar_month'),
    (14, 'Comparativo con nómina', '/admin/rh/vacaciones/comparativo-nomina/', 'compare_arrows'),
]
DESPLAZAMIENTO = 2


def agregar(apps, schema_editor):
    ModuloSistema = apps.get_model('core_app', 'ModuloSistema')
    OpcionModulo = apps.get_model('core_app', 'OpcionModulo')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')

    modulo = ModuloSistema.objects.filter(slug='rh').first()
    if not modulo or OpcionModulo.objects.filter(modulo=modulo, link=OPCIONES[0][2]).exists():
        return
    ct, _ = ContentType.objects.get_or_create(app_label='vacaciones', model='politicavacaciones')
    permiso, _ = Permission.objects.get_or_create(
        content_type=ct, codename='autorizar_rh',
        defaults={'name': 'Puede dar la autorización de RH y ver las vacaciones del personal'})

    # Deja espacio después de Vacaciones (los Catálogos del Sistema bajan dos lugares)
    OpcionModulo.objects.filter(modulo=modulo, orden__gte=OPCIONES[0][0]).exclude(grupo=GRUPO).update(
        orden=F('orden') + DESPLAZAMIENTO)
    for orden, titulo, link, icono in OPCIONES:
        OpcionModulo.objects.create(modulo=modulo, grupo=GRUPO, orden=orden, titulo=titulo, link=link, icono=icono,
                                    permiso_requerido=permiso, solo_superusuario=True)


def quitar(apps, schema_editor):
    ModuloSistema = apps.get_model('core_app', 'ModuloSistema')
    OpcionModulo = apps.get_model('core_app', 'OpcionModulo')
    modulo = ModuloSistema.objects.filter(slug='rh').first()
    if not modulo:
        return
    borradas, _ = OpcionModulo.objects.filter(modulo=modulo, link__in=[o[2] for o in OPCIONES]).delete()
    if borradas:
        OpcionModulo.objects.filter(modulo=modulo, orden__gte=OPCIONES[0][0] + DESPLAZAMIENTO).exclude(grupo=GRUPO).update(
            orden=F('orden') - DESPLAZAMIENTO)


class Migration(migrations.Migration):

    dependencies = [
        ('vacaciones', '0003_nomina'),
        ('vacaciones', '0002_menu_vacaciones'),
        ('core_app', '0003_opcionmodulo_grupo'),
    ]

    operations = [
        migrations.RunPython(agregar, quitar),
    ]
