"""
Cruce de las vacaciones del portal con la copia de CONTPAQi Nóminas (proceso 7 de sincronizar_sqlserver.py).

- `por_rango`: lo que hay en un periodo de pago (o rango de fechas) en el portal y en nómina, por persona,
  para que RH capture en CONTPAQi lo autorizado.
- `comparativo`: saldo del portal contra el calculado con lo capturado en nómina.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.db.models import F
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from rh.models import Empleado
from . import logica
from .models import NominaPeriodo, NominaVacacion, SolicitudVacaciones as S

CERO = Decimal(0)


def ultima_sincronizacion():
    from reportes.models import BitacoraSincronizacion
    return (BitacoraSincronizacion.objects.filter(proceso=7, estatus=BitacoraSincronizacion.CORRECTO)
            .order_by('-fecha_inicio').first())


# ---------------------------------------------------------------------------
# Periodos de pago
# ---------------------------------------------------------------------------
def periodos_de_pago(empresa, hoy=None):
    """Periodos ordinarios (no los extraordinarios de un día) del último año y los próximos dos meses."""
    hoy = hoy or date.today()
    return list(NominaPeriodo.objects.filter(
        empresa_id=empresa, fecha_fin__gt=F('fecha_inicio'),
        fecha_inicio__gte=hoy - timedelta(days=380), fecha_inicio__lte=hoy + timedelta(days=62),
    ).order_by('-fecha_inicio'))


def periodo_de_fecha(periodos, dia):
    return next((p for p in periodos if p.fecha_inicio <= dia <= p.fecha_fin), None)


# ---------------------------------------------------------------------------
# Vacaciones en un rango de fechas
# ---------------------------------------------------------------------------
ESTADOS = {
    'por_capturar': ('Por capturar en nómina', 'pendiente_rh'),
    'capturado': ('Ya capturado en nómina', 'aprobada'),
    'diferente': ('Nómina tiene más días', 'rechazada'),
    'solo_nomina': ('Solo en nómina (sin solicitud)', 'cancelada'),
    'por_autorizar': ('Aún sin autorizar', 'pendiente_jefe'),
}


def por_rango(empresa, desde, hasta):
    calendario = logica.Calendario(empresa)
    personas = {}

    def persona(numero, empleado=None):
        if numero not in personas:
            personas[numero] = {'numero': numero, 'empleado': empleado, 'solicitudes': [], 'nomina': [],
                                'autorizados': CERO, 'por_autorizar': CERO, 'en_nomina': CERO}
        if empleado and not personas[numero]['empleado']:
            personas[numero]['empleado'] = empleado
        return personas[numero]

    solicitudes = (S.objects.filter(empresa_id=empresa, liquidada=False, estatus__in=S.ESTATUS_CONSUMEN,
                                    fecha_inicio__lte=hasta, fecha_fin__gte=desde)
                   .select_related('empleado', 'empleado__id_departamento', 'empleado__id_puesto').order_by('fecha_inicio'))
    for s in solicitudes:
        ini, fin = max(s.fecha_inicio, desde), min(s.fecha_fin, hasta)
        dias = Decimal(calendario.contar_dias(ini, fin))
        if s.dias_habiles < dias:   # medio día u otro ajuste capturado en la solicitud
            dias = Decimal(s.dias_habiles)
        p = persona(s.empleado.id_empleado, s.empleado)
        p['solicitudes'].append({'s': s, 'desde': ini, 'hasta': fin, 'dias': dias})
        p['autorizados' if s.estatus == S.APROBADA else 'por_autorizar'] += dias

    for v in NominaVacacion.objects.filter(empresa_id=empresa, dias__gt=0, fecha_inicio__lte=hasta,
                                           fecha_fin__gte=desde).order_by('fecha_inicio'):
        if desde <= v.fecha_inicio and v.fecha_fin <= hasta:
            dias = v.dias
        else:   # el registro sale del rango: solo los días hábiles que caen dentro
            dias = min(v.dias, Decimal(calendario.contar_dias(max(v.fecha_inicio, desde), min(v.fecha_fin, hasta))))
        p = persona(v.id_empleado)
        p['nomina'].append({'v': v, 'dias': dias})
        p['en_nomina'] += dias

    faltan = [n for n, p in personas.items() if not p['empleado']]
    if faltan:
        for e in Empleado.objects.filter(empresa_id=empresa, id_empleado__in=faltan).select_related('id_departamento', 'id_puesto'):
            personas[e.id_empleado]['empleado'] = e

    filas = []
    for p in personas.values():
        if p['autorizados']:
            if p['en_nomina'] == p['autorizados']:
                estado = 'capturado'
            elif p['en_nomina'] < p['autorizados']:
                estado = 'por_capturar'
            else:
                estado = 'diferente'
        elif p['en_nomina']:
            estado = 'solo_nomina'
        else:
            estado = 'por_autorizar'
        p['estado'] = estado
        p['estado_texto'], p['estado_clase'] = ESTADOS[estado]
        p['faltan'] = max(p['autorizados'] - p['en_nomina'], CERO)
        p['nombre'] = p['empleado'].nombre_largo if p['empleado'] else f"Empleado {p['numero']} (no está en el portal)"
        filas.append(p)
    orden = list(ESTADOS)
    filas.sort(key=lambda p: (orden.index(p['estado']), p['nombre']))
    return filas


# ---------------------------------------------------------------------------
# Comparativo de saldos
# ---------------------------------------------------------------------------
def comparativo(empresa, hoy=None):
    hoy = hoy or date.today()
    tomas = defaultdict(list)
    for v in NominaVacacion.objects.filter(empresa_id=empresa, dias__gt=0).only('id_empleado', 'fecha_inicio', 'dias'):
        tomas[v.id_empleado].append((v.fecha_inicio, v.dias))

    consumos = defaultdict(lambda: [CERO, CERO])
    for emp_id, estatus, dias in (S.objects.filter(empresa_id=empresa, liquidada=False, estatus__in=S.ESTATUS_CONSUMEN)
                                  .values_list('empleado_id', 'estatus', 'dias_habiles')):
        consumos[emp_id][0 if estatus == S.APROBADA else 1] += dias

    filas = []
    for e in (Empleado.objects.filter(empresa_id=empresa, estado_empleado='A')
              .select_related('id_departamento', 'id_puesto', 'saldo_vacaciones').order_by('nombre_largo')):
        sv = getattr(e, 'saldo_vacaciones', None)   # RelatedObjectDoesNotExist es AttributeError
        corresponden = logica.dias_derecho(e, hoy)
        disfrutados, tramite = consumos[e.pk]
        disponibles = corresponden - disfrutados - tramite

        alta = e.fechaalta
        anios = logica.anios_servicio(alta, hoy)
        mis = [(f, d) for f, d in tomas.get(e.id_empleado, []) if alta and f >= alta]
        derecho = sum((Decimal(logica.dias_por_anio_cumplido(alta, n)) for n in range(1, anios + 1)), CERO) if alta else CERO
        tomados = sum((d for _, d in mis), CERO)
        aniv = alta + relativedelta(years=anios) if alta and anios else None
        dias_periodo = Decimal(logica.dias_por_anio_cumplido(alta, anios)) if aniv else CERO
        tomados_periodo = sum((d for f, d in mis if aniv and f >= aniv), CERO)
        corte = sv.fecha_corte if sv else None
        desde_corte = sum((d for f, d in mis if corte and f >= corte), CERO)
        ajustado = disponibles - desde_corte
        saldo_hist = derecho - tomados
        pend_periodo = dias_periodo - tomados_periodo

        filas.append({
            'emp': e, 'anios': anios, 'sin_corte': sv is None, 'corte': corte,
            'corte_dias': sv.dias_arrastrados if sv else None, 'corte_anios': sv.anios_acumulados if sv else None,
            'corresponden': corresponden, 'disfrutados': disfrutados, 'tramite': tramite, 'disponibles': disponibles,
            'derecho': derecho, 'tomados': tomados, 'saldo_hist': saldo_hist,
            'aniv': aniv, 'dias_periodo': dias_periodo, 'tomados_periodo': tomados_periodo, 'pend_periodo': pend_periodo,
            'desde_corte': desde_corte, 'ajustado': ajustado,
            'dif_hist': ajustado - saldo_hist, 'dif_periodo': ajustado - pend_periodo,
            'ultima_toma': max((f for f, _ in mis), default=None),
            'sin_nomina': e.id_empleado not in tomas and not mis,
        })
    return filas


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------
VERDE = PatternFill('solid', start_color='5B8C3A', end_color='5B8C3A')


def _libro(titulo, encabezados, filas, anchos):
    wb = Workbook()
    ws = wb.active
    ws.title = titulo[:31]
    ws.append(encabezados)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = VERDE
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[1].height = 36
    for fila in filas:
        ws.append([float(v) if isinstance(v, Decimal) else v for v in fila])
        for c in ws[ws.max_row]:
            if isinstance(c.value, date):
                c.number_format = 'dd/mm/yyyy'
            elif isinstance(c.value, float):
                c.number_format = '0.#;-0.#;0'
    for i, w in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'C2'
    ws.auto_filter.ref = ws.dimensions
    return wb


def excel_por_rango(filas):
    datos = []
    for p in filas:
        e = p['empleado']
        datos.append([
            p['numero'], p['nombre'], str(e.id_departamento or '') if e else '',
            p['estado_texto'], p['autorizados'], p['en_nomina'], p['faltan'], p['por_autorizar'],
            ", ".join(f"{x['s'].folio_texto} ({x['desde']:%d/%m}–{x['hasta']:%d/%m}: {logica.formatear_dias(x['dias'])})" for x in p['solicitudes']),
            ", ".join(f"{x['v'].fecha_inicio:%d/%m}–{x['v'].fecha_fin:%d/%m}: {logica.formatear_dias(x['dias'])}" for x in p['nomina']),
        ])
    return _libro('Vacaciones por periodo',
                  ['#', 'Empleado', 'Departamento', 'Estado', 'Días autorizados en el portal', 'Días en nómina',
                   'Faltan por capturar', 'Días sin autorizar', 'Solicitudes del portal', 'Registros en nómina'],
                  datos, [8, 36, 26, 26, 12, 10, 11, 11, 50, 40])


def excel_comparativo(filas):
    datos = [[
        f['emp'].id_empleado, f['emp'].nombre_largo, str(f['emp'].id_departamento or ''), f['emp'].fechaalta, f['anios'],
        f['corte_dias'], f['corte_anios'], f['corte'], f['corresponden'], f['disfrutados'], f['tramite'], f['disponibles'],
        f['derecho'], f['tomados'], f['saldo_hist'], f['aniv'], f['dias_periodo'], f['tomados_periodo'], f['pend_periodo'],
        f['desde_corte'], f['ajustado'], f['dif_hist'], f['dif_periodo'], f['ultima_toma'],
    ] for f in filas]
    return _libro('Comparativo con nómina',
                  ['#', 'Empleado', 'Departamento', 'Ingreso', 'Antigüedad',
                   'Días al corte', 'Años incluidos', 'Fecha de corte', 'Corresponden', 'Disfrutados portal', 'En trámite', 'Disponibles portal',
                   'Nómina: derecho desde ingreso', 'Nómina: tomados desde ingreso', 'Saldo histórico',
                   'Último aniversario', 'Días del periodo', 'Tomados desde aniversario', 'Pendientes del periodo',
                   'Tomados en nómina desde el corte', 'Disponibles portal descontando nómina',
                   'Diferencia vs saldo histórico', 'Diferencia vs periodo actual', 'Última toma en nómina'],
                  datos, [8, 36, 26, 11, 9, 9, 9, 11, 11, 11, 9, 11, 12, 12, 10, 12, 9, 12, 11, 12, 13, 12, 12, 12])
