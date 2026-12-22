from datetime import date, datetime, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from rh.admin import admin_site
from rh.models import Empleado
from . import avisos, exportar, logica
from .models import SolicitudVacaciones as Solicitud


# ---------------------------------------------------------------------------
# Accesos: los mismos usuarios y permisos del portal
#   Empleado  -> usuario ligado a un registro de rh_empleado
#   Jefe      -> empleado que aparece como id_jefe de otros
#   RH        -> permiso vacaciones.autorizar_rh
# ---------------------------------------------------------------------------
def es_rh(user):
    return user.is_superuser or user.has_perm('vacaciones.autorizar_rh')


def empleado_de(user):
    return Empleado.objects.select_related('id_jefe', 'id_puesto', 'id_departamento').filter(user=user).first()


def empresa_activa(request, empleado=None):
    return (request.session.get('empresa_activa') or request.session.get('empresa_id')
            or (empleado.empresa_id if empleado else None))


def contexto(request, **extra):
    ctx = admin_site.each_context(request)
    ctx.update(extra)
    return ctx


def jefe_que_autoriza(empleado):
    """El jefe inmediato solo da visto bueno si está activo y tiene usuario; si no, la solicitud va directo a RH."""
    jefe = empleado.id_jefe
    if jefe and jefe.estado_empleado == 'A' and jefe.user_id:
        return jefe
    return None


def puede_ver_solicitud(user, yo, solicitud):
    if es_rh(user):
        return True
    if not yo:
        return False
    return solicitud.empleado_id == yo.pk or solicitud.empleado.id_jefe_id == yo.pk

def parse_fecha(valor):
    try:
        return datetime.strptime(valor or '', '%Y-%m-%d').date()
    except ValueError:
        return None


def resumen_saldo(empleado):
    periodos = logica.periodos_derecho(empleado)
    derecho = sum((d for _, d in periodos), Decimal(0))
    consumen = list(logica.solicitudes_que_consumen(empleado).order_by('fecha_creacion', 'pk'))
    usados = sum((s.dias_habiles for s in consumen if s.estatus == Solicitud.APROBADA), Decimal(0))
    pendientes = sum((s.dias_habiles for s in consumen if s.estatus != Solicitud.APROBADA), Decimal(0))

    # Lo que queda de cada periodo después de descontar las solicitudes, del más antiguo al más reciente
    restantes = [[anio, dias] for anio, dias in periodos]
    for tomados in logica.repartir_en_periodos(periodos, [(s.pk, s.dias_habiles) for s in consumen]).values():
        for anio, dias in tomados:
            for fila in restantes:
                if fila[0] == anio:
                    fila[1] -= dias
                    break
    return {
        'anios': logica.anios_servicio(empleado.fechaalta),
        'derecho': derecho,
        'disfrutados': usados,
        'pendientes': pendientes,
        'disponibles': derecho - usados - pendientes,
        'periodos': [{'anio': a, 'dias': d, 'restan': r} for (a, d), (_, r) in zip(periodos, restantes)],
    }


# ---------------------------------------------------------------------------
# Mis vacaciones / detalle de un empleado (RH)
# ---------------------------------------------------------------------------
@login_required
def mis_vacaciones_view(request, empleado_pk=None):
    yo = empleado_de(request.user)
    if empleado_pk:
        if not es_rh(request.user):
            raise PermissionDenied
        empleado = get_object_or_404(Empleado.objects.select_related('id_jefe', 'id_puesto', 'id_departamento'), pk=empleado_pk)
    else:
        if not yo:
            if es_rh(request.user):
                return redirect('vacaciones:personal')
            messages.error(request, "Tu usuario no está vinculado a ningún registro de Empleado.")
            return redirect('dashboard_modulos')
        empleado = yo

    solicitudes = Solicitud.objects.filter(empleado=empleado).select_related('jefe', 'decidido_por')
    if request.GET.get('excel'):
        return exportar.respuesta_excel(exportar.excel_solicitudes(solicitudes, 'Vacaciones'),
                                        f"Vacaciones_{empleado.id_empleado}_{date.today():%Y%m%d}")
    pagina = Paginator(solicitudes, 25).get_page(request.GET.get('page'))

    return render(request, 'vacaciones/mis_vacaciones.html', contexto(
        request,
        empleado=empleado,
        es_propio=empleado == yo,
        saldo=resumen_saldo(empleado),
        pagina=pagina,
        jefe=jefe_que_autoriza(empleado),
        es_rh=es_rh(request.user),
    ))


# ---------------------------------------------------------------------------
# Nueva solicitud
# ---------------------------------------------------------------------------
def empleados_para_captura(request, yo):
    empresa = empresa_activa(request, yo)
    return Empleado.objects.filter(empresa_id=empresa, estado_empleado='A').order_by('nombre_largo')


@login_required
def solicitar_view(request):
    yo = empleado_de(request.user)
    rh = es_rh(request.user)
    if not yo and not rh:
        messages.error(request, "Tu usuario no está vinculado a ningún registro de Empleado.")
        return redirect('dashboard_modulos')

    empleados = empleados_para_captura(request, yo) if rh else None
    datos = {'empleado': (request.GET.get('empleado') if rh else '') or (str(yo.pk) if yo else ''),
             'fecha_inicio': '', 'fecha_fin': '', 'motivo': ''}

    if request.method == 'POST':
        datos = {k: request.POST.get(k, '').strip() for k in datos}
        empleado = yo
        if rh and datos['empleado'] and (not yo or datos['empleado'] != str(yo.pk)):
            empleado = get_object_or_404(empleados, pk=datos['empleado'])
        if empleado is None:
            messages.error(request, "Selecciona a la persona.")
        else:
            try:
                solicitud = crear_solicitud(request.user, yo, empleado, parse_fecha(datos['fecha_inicio']),
                                            parse_fecha(datos['fecha_fin']), datos['motivo'], capturada_por_rh=rh)
            except ValueError as error:
                messages.error(request, str(error))
            else:
                avisos.solicitud_nueva(request, solicitud)
                if solicitud.estatus == Solicitud.APROBADA:
                    messages.success(request, f"Formato {solicitud.folio_texto} generado y autorizado.")
                    return redirect('vacaciones:formato', pk=solicitud.pk)
                if solicitud.autoriza_jefe:
                    destino = f"la autorización de {solicitud.jefe.nombre_largo} (jefe inmediato)"
                elif solicitud.estatus == Solicitud.PENDIENTE_JEFE:
                    destino = "tu jefe inmediato"
                else:
                    destino = "Recursos Humanos"
                messages.success(request, f"Solicitud {solicitud.folio_texto} enviada. Queda pendiente de {destino}.")
                anticipados = logica.anticipados_de_solicitud(solicitud)
                if anticipados:
                    messages.warning(request, f"Incluye {logica.formatear_dias(anticipados)} día{'s' if anticipados != 1 else ''} "
                                              f"anticipado{'s' if anticipados != 1 else ''}: quien autoriza decidirá si los concede.")
                if empleado != yo:
                    return redirect('vacaciones:empleado', empleado_pk=empleado.pk)
                return redirect('vacaciones:mis_vacaciones')

    return render(request, 'vacaciones/solicitar.html', contexto(
        request,
        yo=yo,
        es_rh=rh,
        empleados=empleados,
        datos=datos,
        saldo=resumen_saldo(yo) if yo else None,
        hoy=date.today().isoformat(),
    ))


def crear_solicitud(user, yo, empleado, inicio, fin, motivo, capturada_por_rh=False):
    """Quién autoriza:
    - Empleado: visto bueno del jefe y después autoriza RH (sin jefe con usuario: directo a RH).
    - RH (para otra persona o para sí mismo): autoriza el jefe inmediato y queda aprobada.
      Sin jefe con usuario, o si RH es el jefe de esa persona: queda autorizada al guardarla.
      RH para sí mismo sin jefe: la autoriza otra persona de RH."""
    jefe = jefe_que_autoriza(empleado)
    calendario = logica.Calendario(empleado.empresa_id)
    ahora = timezone.now()
    for _ in range(3):  # reintento por si dos personas toman el mismo folio al mismo tiempo
        try:
            with transaction.atomic():
                dias, extraordinaria = logica.validar_solicitud(empleado, inicio, fin, calendario)
                solicitud = Solicitud(
                    empresa_id=empleado.empresa_id,
                    serie=calendario.politica.serie_folio,
                    folio=logica.siguiente_folio(empleado.empresa_id),
                    empleado=empleado,
                    fecha_inicio=inicio,
                    fecha_fin=fin,
                    dias_habiles=dias,
                    motivo=motivo,
                    extraordinaria=extraordinaria,
                    capturada_por=user,
                    fecha_creacion=ahora,
                )
                rh_es_el_jefe = bool(jefe and yo and jefe.pk == yo.pk)
                if capturada_por_rh and jefe and not rh_es_el_jefe:
                    solicitud.jefe = jefe
                    solicitud.autoriza_jefe = True
                    solicitud.estatus = Solicitud.PENDIENTE_JEFE
                elif capturada_por_rh and (rh_es_el_jefe or empleado != yo):
                    solicitud.estatus = Solicitud.APROBADA
                    solicitud.decidido_por = user
                    solicitud.fecha_decision = ahora
                    if rh_es_el_jefe:
                        solicitud.jefe, solicitud.fecha_visto_jefe = yo, ahora
                        solicitud.nota_decision = "Formato generado por Recursos Humanos, que es también el jefe inmediato."
                    else:
                        solicitud.nota_decision = "Formato generado por Recursos Humanos (la persona no tiene jefe inmediato con usuario)."
                else:
                    solicitud.jefe = jefe
                    solicitud.estatus = Solicitud.PENDIENTE_JEFE if jefe else Solicitud.PENDIENTE_RH
                solicitud.save()
                return solicitud
        except IntegrityError:
            continue
    raise ValueError("No se pudo asignar folio, intenta de nuevo.")


@login_required
def calcular_view(request):
    """Vista previa para el formulario: días hábiles, caso extraordinario y periodos que se descuentan."""
    yo = empleado_de(request.user)
    empleado = yo
    pk = request.GET.get('empleado')
    if pk and (not yo or pk != str(yo.pk)):
        if not es_rh(request.user):
            raise PermissionDenied
        empleado = get_object_or_404(empleados_para_captura(request, yo), pk=pk)
    if not empleado:
        return JsonResponse({'error': 'Selecciona a la persona.'})

    saldo = resumen_saldo(empleado)
    respuesta = {'disponibles': logica.formatear_dias(saldo['disponibles'])}
    inicio, fin = parse_fecha(request.GET.get('inicio')), parse_fecha(request.GET.get('fin'))
    if not inicio or not fin:
        return JsonResponse(respuesta)
    try:
        dias, extraordinaria = logica.validar_solicitud(empleado, inicio, fin)
    except ValueError as error:
        respuesta['error'] = str(error)
        return JsonResponse(respuesta)
    calendario = logica.Calendario(empleado.empresa_id)
    respuesta.update({
        'dias': dias,
        'extraordinaria': extraordinaria,
        'regreso': calendario.siguiente_dia_habil(fin).isoformat(),
        'cargo': [{'anio': a, 'dias': logica.formatear_dias(d)} for a, d in logica.vista_previa_cargo(empleado, dias)],
        'quedan': logica.formatear_dias(saldo['disponibles'] - dias),
        'anticipados': logica.formatear_dias(logica.dias_anticipados(empleado, dias)),
    })
    return JsonResponse(respuesta)


# ---------------------------------------------------------------------------
# Aprobaciones (jefe inmediato -> RH)
# ---------------------------------------------------------------------------
def alcance_aprobaciones(request, yo):
    """Solicitudes que este usuario puede autorizar: las de su equipo y, si es RH, todas las de la empresa."""
    filtro = Q(pk__in=[])
    if yo:
        filtro |= Q(empleado__id_jefe=yo)
    if es_rh(request.user):
        filtro |= Q(empresa_id=empresa_activa(request, yo))
    return Solicitud.objects.filter(filtro).select_related('empleado', 'empleado__id_puesto', 'empleado__id_departamento', 'jefe', 'decidido_por')


@login_required
def aprobaciones_view(request):
    yo = empleado_de(request.user)
    rh = es_rh(request.user)
    alcance = alcance_aprobaciones(request, yo)

    pendientes_filtro = Q(pk__in=[])
    if yo:
        pendientes_filtro |= Q(estatus=Solicitud.PENDIENTE_JEFE, empleado__id_jefe=yo)
    if rh:
        pendientes_filtro |= Q(estatus=Solicitud.PENDIENTE_RH)
    pendientes = alcance.filter(pendientes_filtro).order_by('fecha_inicio')
    # RH ve también lo que sigue esperando al jefe, para dar seguimiento
    en_espera_jefe = alcance.filter(estatus=Solicitud.PENDIENTE_JEFE).exclude(empleado__id_jefe=yo).order_by('fecha_inicio') if rh else []
    resueltas = alcance.exclude(estatus__in=[Solicitud.PENDIENTE_JEFE, Solicitud.PENDIENTE_RH]).filter(liquidada=False)[:30]

    # Días que exceden el saldo de la persona: quien autoriza decide si los concede
    pendientes, en_espera_jefe = list(pendientes), list(en_espera_jefe)
    for s in pendientes + en_espera_jefe:
        s.anticipados = logica.anticipados_de_solicitud(s)

    if request.GET.get('excel'):
        return exportar.respuesta_excel(exportar.excel_aprobaciones([
            ('Esperan tu autorización', pendientes),
            ('En espera del jefe', en_espera_jefe),
            ('Resueltas recientes', resueltas),
        ]), f"Aprobaciones_vacaciones_{date.today():%Y%m%d}")

    return render(request, 'vacaciones/aprobaciones.html', contexto(
        request,
        yo=yo,
        es_rh=rh,
        es_jefe=bool(yo and Empleado.objects.filter(id_jefe=yo, estado_empleado='A').exists()),
        pendientes=pendientes,
        en_espera_jefe=en_espera_jefe,
        resueltas=resueltas,
    ))


@login_required
@require_POST
def accion_view(request, pk):
    yo = empleado_de(request.user)
    rh = es_rh(request.user)
    accion = request.POST.get('accion')
    nota = request.POST.get('nota', '').strip()
    regresar = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(regresar, allowed_hosts={request.get_host()}):
        regresar = 'vacaciones:aprobaciones'

    with transaction.atomic():
        solicitud = get_object_or_404(Solicitud.objects.select_for_update(of=('self',)).select_related('empleado', 'decidido_por'), pk=pk)
        es_su_jefe = bool(yo and solicitud.empleado.id_jefe_id == yo.pk)
        ahora = timezone.now()
        estatus_anterior = solicitud.estatus
        try:
            if accion == 'cancelar':
                propia = bool(yo and solicitud.empleado_id == yo.pk)
                if not (propia or rh):
                    raise ValueError("Solo puedes cancelar tus propias solicitudes.")
                if not solicitud.esta_pendiente:
                    raise ValueError("Solo se pueden cancelar solicitudes pendientes.")
                solicitud.estatus = Solicitud.CANCELADA
                solicitud.decidido_por = request.user
                solicitud.fecha_decision = ahora
                solicitud.nota_decision = "Cancelada por la persona solicitante." if propia else "Cancelada por Recursos Humanos."
                mensaje = f"Solicitud {solicitud.folio_texto} cancelada."

            elif accion == 'cancelar_rh':
                if not rh:
                    raise ValueError("Solo Recursos Humanos puede cancelar vacaciones autorizadas.")
                if not solicitud.cancelable_por_rh:
                    raise ValueError("Solo se pueden cancelar vacaciones autorizadas que todavía no empiezan.")
                if len(nota) < 8:
                    raise ValueError("Al cancelar, indica el motivo (mínimo 8 caracteres).")
                antes = ""
                if solicitud.decidido_por_id:
                    quien = solicitud.decidido_por.get_full_name() or solicitud.decidido_por.username
                    cuando = timezone.localtime(solicitud.fecha_decision).strftime('%d/%m/%Y') if solicitud.fecha_decision else ""
                    antes = f" Había sido autorizada por {quien}{' el ' + cuando if cuando else ''}."
                solicitud.estatus = Solicitud.CANCELADA
                solicitud.decidido_por = request.user
                solicitud.fecha_decision = ahora
                solicitud.nota_decision = f"Cancelada por Recursos Humanos: {nota.rstrip('.')}.{antes}"
                mensaje = f"Vacaciones {solicitud.folio_texto} canceladas; los días regresan al saldo de la persona."

            elif accion == 'rechazar':
                if len(nota) < 8:
                    raise ValueError("Al rechazar, indica el motivo (mínimo 8 caracteres).")
                if not ((es_su_jefe and solicitud.estatus == Solicitud.PENDIENTE_JEFE)
                        or (rh and solicitud.estatus == Solicitud.PENDIENTE_RH)):
                    raise ValueError("No puedes rechazar esta solicitud en esta etapa.")
                solicitud.estatus = Solicitud.RECHAZADA
                solicitud.decidido_por = request.user
                solicitud.fecha_decision = ahora
                solicitud.nota_decision = nota
                mensaje = f"Solicitud {solicitud.folio_texto} rechazada."

            elif accion == 'aprobar' and solicitud.estatus == Solicitud.PENDIENTE_JEFE:
                if not es_su_jefe:
                    raise ValueError("El primer visto bueno corresponde al jefe inmediato.")
                solicitud.jefe = yo
                solicitud.fecha_visto_jefe = ahora
                if solicitud.autoriza_jefe:
                    # La capturó Recursos Humanos: con la autorización del jefe queda aprobada
                    solicitud.estatus = Solicitud.APROBADA
                    solicitud.nota_jefe = nota or "Autorizada por el jefe inmediato."
                    solicitud.decidido_por = request.user
                    solicitud.fecha_decision = ahora
                    solicitud.nota_decision = "Capturada por Recursos Humanos y autorizada por el jefe inmediato."
                    mensaje = f"Vacaciones {solicitud.folio_texto} autorizadas."
                else:
                    solicitud.estatus = Solicitud.PENDIENTE_RH
                    solicitud.nota_jefe = nota or "Visto bueno del jefe inmediato."
                    mensaje = f"Visto bueno registrado. {solicitud.folio_texto} pasa a Recursos Humanos."

            elif accion == 'aprobar' and solicitud.estatus == Solicitud.PENDIENTE_RH:
                if not rh:
                    raise ValueError("El segundo visto bueno corresponde a Recursos Humanos.")
                if yo and solicitud.empleado_id == yo.pk and not request.user.is_superuser:
                    raise ValueError("Tus propias vacaciones las autoriza otra persona de Recursos Humanos.")
                solicitud.estatus = Solicitud.APROBADA
                solicitud.decidido_por = request.user
                solicitud.fecha_decision = ahora
                solicitud.nota_decision = nota or "Aprobada por Recursos Humanos."
                mensaje = f"Solicitud {solicitud.folio_texto} autorizada."

            else:
                raise ValueError("Esta solicitud ya fue resuelta.")
        except ValueError as error:
            messages.error(request, str(error))
            return redirect(regresar)
        solicitud.save()
        if solicitud.estatus == Solicitud.CANCELADA:
            avisos.cancelada(request, solicitud, estatus_anterior)
        elif solicitud.estatus == Solicitud.PENDIENTE_RH:
            avisos.visto_bueno_jefe(request, solicitud)
        else:
            avisos.decision(request, solicitud)

    messages.success(request, mensaje)
    return redirect(regresar)


# ---------------------------------------------------------------------------
# Formato imprimible
# ---------------------------------------------------------------------------
@login_required
def formato_view(request, pk):
    solicitud = get_object_or_404(
        Solicitud.objects.select_related('empleado', 'empleado__id_puesto', 'empleado__id_departamento', 'empleado__id_jefe', 'jefe', 'empresa'),
        pk=pk,
    )
    if not puede_ver_solicitud(request.user, empleado_de(request.user), solicitud):
        raise PermissionDenied

    empleado = solicitud.empleado
    calendario = logica.Calendario(solicitud.empresa_id)
    derecho = logica.dias_derecho(empleado)
    disfrutados = logica.dias_disfrutados(empleado, excluir_id=solicitud.pk)
    disponibles = derecho - disfrutados
    observaciones = " ".join(filter(None, [
        solicitud.motivo,
        f"Jefe: {solicitud.nota_jefe}" if solicitud.nota_jefe else "",
        f"RH: {solicitud.nota_decision}" if solicitud.nota_decision else "",
    ]))
    jefe = solicitud.jefe or empleado.id_jefe

    return render(request, 'vacaciones/formato.html', contexto(
        request,
        s=solicitud,
        empleado=empleado,
        anios=logica.anios_servicio(empleado.fechaalta, solicitud.fecha_inicio),
        derecho=derecho,
        disfrutados=disfrutados,
        disponibles=disponibles,
        actualizados=disponibles - solicitud.dias_habiles,
        cargo=[(a, logica.formatear_dias(d)) for a, d in logica.cargo_de_solicitud(solicitud)] if not solicitud.liquidada else [],
        regreso=calendario.siguiente_dia_habil(solicitud.fecha_fin),
        emision=(solicitud.fecha_decision or solicitud.fecha_creacion),
        observaciones=observaciones,
        nombre_jefe=jefe.nombre_largo if jefe else "Jefe inmediato",
        responsable_rh=calendario.politica.responsable_rh,
    ))


# ---------------------------------------------------------------------------
# RH: saldos y solicitudes de todo el personal
# ---------------------------------------------------------------------------
def requiere_rh(request):
    if not es_rh(request.user):
        raise PermissionDenied


@login_required
def personal_view(request):
    requiere_rh(request)
    empresa = empresa_activa(request, empleado_de(request.user))
    empleados = (Empleado.objects.filter(empresa_id=empresa, estado_empleado='A')
                 .select_related('id_departamento', 'id_puesto', 'saldo_vacaciones').order_by('nombre_largo'))

    # Una sola consulta para lo que consumen todas las solicitudes vigentes
    consumos = {}
    for emp_id, estatus, dias in (Solicitud.objects.filter(empresa_id=empresa, liquidada=False, estatus__in=Solicitud.ESTATUS_CONSUMEN)
                                  .values_list('empleado_id', 'estatus', 'dias_habiles')):
        fila = consumos.setdefault(emp_id, [Decimal(0), Decimal(0)])
        fila[0 if estatus == Solicitud.APROBADA else 1] += dias

    filas = []
    for emp in empleados:
        derecho = logica.dias_derecho(emp)
        disfrutados, pendientes = consumos.get(emp.pk, [Decimal(0), Decimal(0)])
        filas.append({
            'emp': emp,
            'anios': logica.anios_servicio(emp.fechaalta),
            'derecho': derecho,
            'disfrutados': disfrutados,
            'pendientes': pendientes,
            'disponibles': derecho - disfrutados - pendientes,
            'sin_saldo': not hasattr(emp, 'saldo_vacaciones'),
        })

    if request.GET.get('excel'):
        return exportar.respuesta_excel(exportar.excel_saldos(filas), f"Saldos_vacaciones_{empresa}_{date.today():%Y%m%d}")
    return render(request, 'vacaciones/personal.html', contexto(request, filas=filas))


@login_required
def solicitudes_view(request):
    requiere_rh(request)
    empresa = empresa_activa(request, empleado_de(request.user))
    qs = Solicitud.objects.filter(empresa_id=empresa).select_related('empleado', 'empleado__id_departamento')

    filtros = {k: request.GET.get(k, '').strip() for k in ('q', 'estatus', 'anio')}
    if filtros['q']:
        q = filtros['q']
        condicion = Q(empleado__nombre_largo__icontains=q)
        if q.isdigit():
            condicion |= Q(folio=int(q)) | Q(empleado__id_empleado=int(q))
        qs = qs.filter(condicion)
    if filtros['estatus']:
        qs = qs.filter(estatus=filtros['estatus'])
    if filtros['anio'].isdigit():
        qs = qs.filter(fecha_inicio__year=int(filtros['anio']))

    if request.GET.get('excel'):
        return exportar.respuesta_excel(exportar.excel_solicitudes(qs, 'Solicitudes'),
                                        f"Solicitudes_vacaciones_{empresa}_{date.today():%Y%m%d}")

    pagina = Paginator(qs, 50).get_page(request.GET.get('page'))
    parametros = request.GET.copy()
    parametros.pop('page', None)
    parametros.pop('excel', None)
    anios = range(date.today().year + 1, 2016, -1)

    return render(request, 'vacaciones/solicitudes.html', contexto(
        request, es_rh=True, pagina=pagina, filtros=filtros, estatus=Solicitud.ESTATUS, anios=anios,
        parametros=parametros.urlencode(),
    ))


# ---------------------------------------------------------------------------
# RH: cruce con CONTPAQi Nóminas (copia que sube el proceso 7 de sincronización)
# ---------------------------------------------------------------------------
@login_required
def periodo_pago_view(request):
    """Vacaciones de un periodo de pago (o rango de fechas): lo autorizado en el portal contra lo capturado en nómina."""
    from . import nomina
    requiere_rh(request)
    empresa = empresa_activa(request, empleado_de(request.user))
    periodos = nomina.periodos_de_pago(empresa)
    hoy = date.today()

    periodo = None
    if request.GET.get('periodo', '').isdigit():
        periodo = next((p for p in periodos if p.pk == int(request.GET['periodo'])), None)
    desde, hasta = parse_fecha(request.GET.get('desde')), parse_fecha(request.GET.get('hasta'))
    if periodo:
        desde, hasta = periodo.fecha_inicio, periodo.fecha_fin
    elif not (desde and hasta):
        periodo = nomina.periodo_de_fecha(periodos, hoy)
        desde, hasta = (periodo.fecha_inicio, periodo.fecha_fin) if periodo else (hoy - timedelta(days=hoy.weekday()), hoy)
    if hasta < desde:
        desde, hasta = hasta, desde
    if not periodo:
        periodo = next((p for p in periodos if p.fecha_inicio == desde and p.fecha_fin == hasta), None)

    filas = nomina.por_rango(empresa, desde, hasta)
    if request.GET.get('excel'):
        return exportar.respuesta_excel(nomina.excel_por_rango(filas), f"Vacaciones_{empresa}_{desde:%Y%m%d}_{hasta:%Y%m%d}")

    resumen = {clave: sum(1 for f in filas if f['estado'] == clave) for clave in nomina.ESTADOS}
    return render(request, 'vacaciones/periodo_pago.html', contexto(
        request, periodos=periodos, periodo=periodo, desde=desde, hasta=hasta, filas=filas, resumen=resumen,
        estados=nomina.ESTADOS, faltan_total=sum((f['faltan'] for f in filas), Decimal(0)),
        sincronizacion=nomina.ultima_sincronizacion(), parametros=request.GET.urlencode(),
    ))


@login_required
def comparativo_nomina_view(request):
    from . import nomina
    requiere_rh(request)
    empresa = empresa_activa(request, empleado_de(request.user))
    filas = nomina.comparativo(empresa)
    if request.GET.get('excel'):
        return exportar.respuesta_excel(nomina.excel_comparativo(filas), f"Comparativo_vacaciones_{empresa}_{date.today():%Y%m%d}")
    return render(request, 'vacaciones/comparativo_nomina.html', contexto(
        request, filas=filas, sincronizacion=nomina.ultima_sincronizacion(),
        con_diferencia=sum(1 for f in filas if f['dif_hist'] and f['dif_periodo']),
        desde_corte=sum(1 for f in filas if f['desde_corte']),
    ))
