"""
Enlaces de evaluación: RH entrega por WhatsApp o en un QR impreso el enlace personal de quien no tiene correo propio.

El enlace inicia sesión como la persona, por eso:
- la pantalla pide su propio permiso (rh.generar_enlaces_evaluacion) y no se abre desde una sesión de enlace;
- no se generan enlaces de administradores ni de usuarios con permisos o grupos (entran con su usuario):
  de otro modo, con el enlace se podrían tomar sus accesos;
- el enlace se crea hasta que se pide, se reutiliza el que ya tenía la persona y queda en el historial.
"""
from collections import Counter

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import Empleado, Evaluacion, EvaluacionEntrega, TokenAccesoEvaluacion
from .qr import qr_svg

MAXIMO_POR_PETICION = 100


def evaluacion_abierta(empresa):
    return (Evaluacion.objects.filter(cerrada=False).filter(Q(empresa_id=empresa) | Q(empresa__isnull=True))
            .order_by('-fecha_final').first())


def participantes(empresa):
    """Empleados activos que se evalúan o que tienen equipo que evaluar."""
    jefes = Empleado.objects.filter(empresa_id=empresa, se_evalua=True, estado_empleado='A',
                                    id_jefe__isnull=False).values('id_jefe')
    return (Empleado.objects.filter(empresa_id=empresa, estado_empleado='A')
            .filter(Q(se_evalua=True) | Q(pk__in=jefes))
            .select_related('user', 'id_departamento').order_by('nombre_largo'))


def usuarios_con_accesos(ids):
    """De esos usuarios, los que son administradores o tienen permisos o grupos (generales o por empresa)."""
    from django.contrib.auth.models import User
    return set(User.objects.filter(pk__in=ids).filter(
        Q(is_superuser=True) | Q(user_permissions__isnull=False) | Q(groups__isnull=False)
        | Q(accesos_empresa__permisos__isnull=False) | Q(accesos_empresa__grupos__isnull=False)
    ).values_list('pk', flat=True))


def motivo_sin_enlace(empleado, con_accesos):
    if not empleado.user:
        return 'No tiene usuario del sistema'
    if not empleado.user.is_active:
        return 'Su usuario está inactivo'
    if empleado.user_id in con_accesos:
        return 'Tiene otros accesos: entra con su usuario'
    return ''


def _empresa(request):
    if request.session.get('acceso_por_token'):
        raise PermissionDenied   # con un enlace de evaluación no se pueden sacar los enlaces de otros
    return request.session.get('empresa_activa') or request.session.get('empresa_id')


@never_cache
@login_required
@permission_required('rh.generar_enlaces_evaluacion', raise_exception=True)
def enlaces_evaluacion_view(request):
    from .views import contexto_admin
    empresa = _empresa(request)
    evaluacion = evaluacion_abierta(empresa)
    filas = []
    if evaluacion:
        personas = list(participantes(empresa))
        con_accesos = usuarios_con_accesos([p.user_id for p in personas if p.user_id])
        correos = Counter((c or '').strip().lower() for c in Empleado.objects.filter(
            empresa_id=empresa, estado_empleado='A').values_list('CorreoElectronico', flat=True))
        completas = set(EvaluacionEntrega.objects.filter(id_evaluacion=evaluacion, completa=True)
                        .values_list('id_empleado_id', 'tipo'))
        equipos = {}
        for pk, jefe in Empleado.objects.filter(empresa_id=empresa, se_evalua=True, estado_empleado='A',
                                                id_jefe__isnull=False).values_list('pk', 'id_jefe_id'):
            if pk != jefe:
                equipos.setdefault(jefe, []).append(pk)
        for p in personas:
            correo = (p.CorreoElectronico or '').strip().lower()
            equipo = equipos.get(p.pk, [])
            faltan_equipo = sum(1 for e in equipo if (e, 'J') not in completas)
            falta_auto = p.se_evalua and (p.pk, 'E') not in completas
            filas.append({
                'empleado': p,
                'contacto': 'sin' if not correo else 'compartido' if correos[correo] > 1 else 'propio',
                'comparten': correos[correo] if correo else 0,
                'falta_auto': falta_auto,
                'equipo': len(equipo),
                'equipo_listos': len(equipo) - faltan_equipo,
                'pendiente': bool(falta_auto or faltan_equipo),
                'motivo': motivo_sin_enlace(p, con_accesos),
            })
    return render(request, 'evaluaciones/enlaces_evaluacion.html', contexto_admin(request, {
        'evaluacion': evaluacion,
        'vencida': bool(evaluacion and timezone.localdate() > evaluacion.fecha_final),
        'filas': filas,
    }))


@never_cache
@login_required
@permission_required('rh.generar_enlaces_evaluacion', raise_exception=True)
@require_POST
def generar_enlaces_view(request):
    """Enlace y QR de los empleados pedidos (ids = llaves de Empleado); solo participantes de la empresa activa."""
    empresa = _empresa(request)
    evaluacion = evaluacion_abierta(empresa)
    if not evaluacion or timezone.localdate() > evaluacion.fecha_final:
        return JsonResponse({'error': 'No hay una evaluación vigente: revisa su fecha final.'}, status=400)
    ids = [int(i) for i in request.POST.getlist('ids') if i.isdecimal()]
    if not ids or len(ids) > MAXIMO_POR_PETICION:
        return JsonResponse({'error': f'Elige de 1 a {MAXIMO_POR_PETICION} personas.'}, status=400)
    personas = list(participantes(empresa).filter(pk__in=ids))
    con_accesos = usuarios_con_accesos([p.user_id for p in personas if p.user_id])
    permitidas = [p for p in personas if not motivo_sin_enlace(p, con_accesos)]
    if not permitidas:
        return JsonResponse({'error': 'No se puede generar el enlace de esa persona.'}, status=403)

    tipo = ContentType.objects.get_for_model(Empleado)
    enlaces = []
    for p in permitidas:
        token = (TokenAccesoEvaluacion.objects.filter(empleado=p, utilizado=False).order_by('-creado_en').first()
                 or TokenAccesoEvaluacion.objects.create(empleado=p))
        url = request.build_absolute_uri(reverse('acceso_magico', args=[token.id_token]))
        LogEntry.objects.create(user_id=request.user.pk, content_type=tipo, object_id=str(p.pk),
                                object_repr=str(p)[:200], action_flag=CHANGE,
                                change_message='Se consultó su enlace de evaluación (copiar, WhatsApp o QR).')
        enlaces.append({'id': p.pk, 'nombre': p.nombre_largo, 'departamento': str(p.id_departamento or ''),
                        'url': url, 'qr': qr_svg(url)})
    return JsonResponse({'evaluacion': evaluacion.descripcion, 'vigencia': evaluacion.fecha_final.strftime('%d/%m/%Y'),
                         'enlaces': enlaces})
