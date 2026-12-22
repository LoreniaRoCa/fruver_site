"""Exportación a Excel de las consultas de vacaciones (mismo formato que las de nómina)."""
from django.http import HttpResponse
from django.utils import timezone

from .nomina import _libro


def respuesta_excel(libro, nombre):
    respuesta = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}.xlsx"'
    libro.save(respuesta)
    return respuesta


def _fecha_hora(valor):
    # Excel no acepta zona horaria: se pasa a la hora local sin zona
    return timezone.localtime(valor).replace(tzinfo=None) if valor else None


def _usuario(u):
    return (u.get_full_name() or u.username) if u else ''


ENCABEZADOS_SOLICITUD = ['Folio', '#', 'Empleado', 'Departamento', 'Inicio', 'Fin', 'Días', 'Estatus',
                         'Extraordinaria', 'Histórico', 'Motivo', 'Jefe', 'Visto bueno del jefe', 'Nota del jefe',
                         'Decidió', 'Fecha de decisión', 'Nota de la decisión', 'Registrada']
ANCHOS_SOLICITUD = [9, 8, 36, 26, 11, 11, 7, 18, 9, 9, 30, 30, 12, 25, 25, 12, 40, 12]


def _fila_solicitud(s):
    e = s.empleado
    return [
        s.folio_texto, e.id_empleado, e.nombre_largo, str(e.id_departamento or ''), s.fecha_inicio, s.fecha_fin,
        s.dias_habiles, s.get_estatus_display(), 'Sí' if s.extraordinaria else '', 'Sí' if s.liquidada else '',
        s.motivo, s.jefe.nombre_largo if s.jefe else '', _fecha_hora(s.fecha_visto_jefe), s.nota_jefe,
        _usuario(s.decidido_por), _fecha_hora(s.fecha_decision), s.nota_decision, _fecha_hora(s.fecha_creacion),
    ]


def _relacionadas(qs):
    return qs.select_related('empleado', 'empleado__id_departamento', 'jefe', 'decidido_por')


def excel_solicitudes(qs, titulo='Solicitudes'):
    return _libro(titulo, ENCABEZADOS_SOLICITUD, [_fila_solicitud(s) for s in _relacionadas(qs).iterator()],
                  ANCHOS_SOLICITUD)


def excel_aprobaciones(secciones):
    """secciones: [(nombre de la sección, solicitudes)]; las pendientes traen .anticipados."""
    filas = []
    for nombre, solicitudes in secciones:
        for s in solicitudes:
            anticipados = getattr(s, 'anticipados', None)
            filas.append([nombre] + _fila_solicitud(s) + [anticipados or ''])
    return _libro('Aprobaciones', ['Sección'] + ENCABEZADOS_SOLICITUD + ['Días anticipados'], filas,
                  [24] + ANCHOS_SOLICITUD + [11])


def excel_saldos(filas):
    datos = [[
        f['emp'].id_empleado, f['emp'].nombre_largo, str(f['emp'].id_departamento or ''), str(f['emp'].id_puesto or ''),
        f['emp'].fechaalta, f['anios'], f['derecho'], f['disfrutados'], f['pendientes'], f['disponibles'],
        'Sin saldo capturado' if f['sin_saldo'] else '',
    ] for f in filas]
    return _libro('Saldos del personal',
                  ['#', 'Empleado', 'Departamento', 'Puesto', 'Ingreso', 'Antigüedad', 'Corresponden', 'Disfrutados',
                   'En trámite', 'Disponibles', 'Observación'],
                  datos, [8, 36, 26, 26, 11, 10, 12, 11, 10, 11, 20])
