"""
Avisos por correo del flujo de vacaciones.

- Solicitud nueva          -> jefe inmediato (o RH si va directo a RH)
- Visto bueno del jefe     -> RH
- Autorizada / rechazada   -> la persona que solicitó
- Cancelada                -> quien la tenía pendiente (jefe o RH)

RH = usuarios con el permiso vacaciones.autorizar_rh asignado (global, por grupo o en el acceso
a la empresa de la solicitud). Los superusuarios no reciben avisos solo por ser superusuarios.

Los correos salen después de guardar (on_commit) y un error de envío nunca impide guardar.
"""
import logging

from django.contrib import messages
from django.contrib.auth.models import Permission, User
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.urls import reverse

from . import logica

logger = logging.getLogger(__name__)


def correo_de_empleado(empleado):
    if not empleado:
        return ''
    if empleado.CorreoElectronico:
        return empleado.CorreoElectronico.strip()
    return (empleado.user.email or '').strip() if empleado.user_id else ''


def correos_rh(empresa_id):
    permiso = Permission.objects.filter(content_type__app_label='vacaciones', codename='autorizar_rh').first()
    if not permiso:
        return []
    usuarios = User.objects.filter(is_active=True).filter(
        Q(user_permissions=permiso)
        | Q(groups__permissions=permiso)
        | Q(accesos_empresa__empresa_id=empresa_id, accesos_empresa__activo=True, accesos_empresa__permisos=permiso)
        | Q(accesos_empresa__empresa_id=empresa_id, accesos_empresa__activo=True, accesos_empresa__grupos__permissions=permiso)
    ).distinct()
    correos = []
    for user in usuarios:
        correo = (user.email or '').strip()
        if not correo:
            from rh.models import Empleado
            correo = correo_de_empleado(Empleado.objects.filter(user=user).first())
        if correo and correo.lower() not in (c.lower() for c in correos):
            correos.append(correo)
    return correos


SIN_RH = ("No se envió aviso por correo a Recursos Humanos: nadie tiene asignado el permiso "
          "'Puede dar la autorización de RH' (vacaciones.autorizar_rh) en esta empresa.")


def _enviar(request, destinatarios, asunto, mensaje, sin_destino):
    destinatarios = [d for d in dict.fromkeys(destinatarios) if d]
    if not destinatarios:
        logger.warning("Vacaciones: sin destinatario para '%s'", asunto)
        messages.warning(request, sin_destino)
        return

    def enviar():
        try:
            send_mail(asunto, mensaje, None, destinatarios, fail_silently=False)
        except Exception:
            logger.exception("Vacaciones: no se pudo enviar '%s' a %s", asunto, destinatarios)

    transaction.on_commit(enviar)


def _datos(solicitud):
    regreso = ''
    try:
        regreso = logica.Calendario(solicitud.empresa_id).siguiente_dia_habil(solicitud.fecha_fin).strftime('%d/%m/%Y')
    except Exception:
        pass
    lineas = [
        f"Folio: {solicitud.folio_texto}",
        f"Persona: {solicitud.empleado.nombre_largo}",
        f"Del {solicitud.fecha_inicio:%d/%m/%Y} al {solicitud.fecha_fin:%d/%m/%Y} "
        f"({logica.formatear_dias(solicitud.dias_habiles)} días hábiles)",
    ]
    if regreso:
        lineas.append(f"Regresa el: {regreso}")
    if solicitud.extraordinaria:
        lineas.append("Caso extraordinario: se solicitó con menos anticipación de la requerida.")
    anticipados = logica.anticipados_de_solicitud(solicitud)
    if anticipados:
        plural = "s" if anticipados != 1 else ""
        lineas.append(f"ATENCIÓN: excede su saldo. Incluye {logica.formatear_dias(anticipados)} día{plural} "
                      f"anticipado{plural}; autorizarlos queda a criterio de quien aprueba.")
    if solicitud.motivo:
        lineas.append(f"Motivo: {solicitud.motivo}")
    return "\n".join(lineas)


def _url(request, nombre, **kwargs):
    return request.build_absolute_uri(reverse(nombre, kwargs=kwargs or None))


FIRMA = "\n\nEste es un aviso automático del portal de Fruver."


def solicitud_nueva(request, solicitud):
    from .models import SolicitudVacaciones as S
    if solicitud.estatus == S.PENDIENTE_JEFE and solicitud.autoriza_jefe:
        destinatarios = [correo_de_empleado(solicitud.jefe)]
        quien = ("Recursos Humanos capturó estas vacaciones. Como jefe inmediato, con tu autorización "
                 "quedan aprobadas.")
        sin_destino = f"No se envió aviso por correo a {solicitud.jefe.nombre_largo}: no tiene correo registrado."
    elif solicitud.estatus == S.PENDIENTE_JEFE:
        destinatarios = [correo_de_empleado(solicitud.jefe)]
        quien = "Como jefe inmediato, te corresponde dar el primer visto bueno."
        sin_destino = f"No se envió aviso por correo a {solicitud.jefe.nombre_largo}: no tiene correo registrado."
    elif solicitud.estatus == S.PENDIENTE_RH:
        destinatarios = correos_rh(solicitud.empresa_id)
        quien = "La persona no tiene jefe inmediato que autorice en el portal, por lo que pasa directo a Recursos Humanos."
        sin_destino = SIN_RH
    else:
        return
    _enviar(
        request, destinatarios,
        f"Solicitud de vacaciones {solicitud.folio_texto} - {solicitud.empleado.nombre_largo}",
        f"{solicitud.empleado.nombre_largo} solicitó vacaciones.\n\n{_datos(solicitud)}\n\n{quien}\n"
        f"Puedes autorizarla o rechazarla en:\n{_url(request, 'vacaciones:aprobaciones')}{FIRMA}",
        sin_destino,
    )


def visto_bueno_jefe(request, solicitud):
    jefe = solicitud.jefe.nombre_largo if solicitud.jefe else "El jefe inmediato"
    nota = f"\nComentario del jefe: {solicitud.nota_jefe}" if solicitud.nota_jefe else ""
    _enviar(
        request, correos_rh(solicitud.empresa_id),
        f"Vacaciones {solicitud.folio_texto} con visto bueno del jefe - {solicitud.empleado.nombre_largo}",
        f"{jefe} dio el visto bueno a la solicitud de vacaciones.\n\n{_datos(solicitud)}{nota}\n\n"
        f"Queda pendiente la autorización de Recursos Humanos en:\n{_url(request, 'vacaciones:aprobaciones')}{FIRMA}",
        SIN_RH,
    )


def decision(request, solicitud):
    from .models import SolicitudVacaciones as S
    if solicitud.estatus == S.APROBADA:
        quien = "tu jefe inmediato" if solicitud.autoriza_jefe else "Recursos Humanos"
        asunto = f"Tus vacaciones {solicitud.folio_texto} fueron autorizadas"
        cuerpo = (f"Tu solicitud de vacaciones fue autorizada por {quien}.\n\n{_datos(solicitud)}\n\n"
                  f"Puedes imprimir tu formato en:\n{_url(request, 'vacaciones:formato', pk=solicitud.pk)}")
    elif solicitud.estatus == S.RECHAZADA:
        asunto = f"Tu solicitud de vacaciones {solicitud.folio_texto} fue rechazada"
        cuerpo = (f"Tu solicitud de vacaciones fue rechazada.\n\n{_datos(solicitud)}\n\n"
                  f"Motivo del rechazo: {solicitud.nota_decision}\n\n"
                  f"Puedes consultar tus solicitudes en:\n{_url(request, 'vacaciones:mis_vacaciones')}")
    else:
        return
    _enviar(request, [correo_de_empleado(solicitud.empleado)], asunto, cuerpo + FIRMA,
            f"No se envió aviso por correo a {solicitud.empleado.nombre_largo}: no tiene correo registrado.")
    # Si la capturó Recursos Humanos, también se entera quien la capturó de lo que decidió el jefe
    capturo = solicitud.capturada_por
    if solicitud.autoriza_jefe and capturo and capturo.pk != solicitud.empleado.user_id:
        from rh.models import Empleado
        correo_capturo = correo_de_empleado(Empleado.objects.filter(user=capturo).first()) or capturo.email
        verbo = "autorizó" if solicitud.estatus == S.APROBADA else "rechazó"
        jefe = solicitud.jefe.nombre_largo if solicitud.jefe else "El jefe inmediato"
        _enviar(request, [correo_capturo],
                f"Vacaciones {solicitud.folio_texto} - {jefe} {verbo} - {solicitud.empleado.nombre_largo}",
                f"{jefe} {verbo} las vacaciones que capturaste.\n\n{_datos(solicitud)}"
                + (f"\n\nMotivo: {solicitud.nota_decision}" if solicitud.estatus == S.RECHAZADA else "") + FIRMA,
                f"No se envió aviso por correo a {capturo.get_full_name() or capturo.username}: no tiene correo registrado.")


def cancelada(request, solicitud, estatus_anterior):
    from .models import SolicitudVacaciones as S
    if estatus_anterior == S.APROBADA:
        cancelada_por_rh(request, solicitud)
        return
    if estatus_anterior == S.PENDIENTE_JEFE:
        jefe = solicitud.jefe or solicitud.empleado.id_jefe
        destinatarios = [correo_de_empleado(jefe)]
        sin_destino = f"No se envió aviso por correo a {jefe.nombre_largo if jefe else 'tu jefe'}: no tiene correo registrado."
    elif estatus_anterior == S.PENDIENTE_RH:
        destinatarios = correos_rh(solicitud.empresa_id)
        sin_destino = SIN_RH
    else:
        return
    _enviar(
        request, destinatarios,
        f"Vacaciones {solicitud.folio_texto} canceladas - {solicitud.empleado.nombre_largo}",
        f"{solicitud.empleado.nombre_largo} canceló su solicitud de vacaciones; ya no requiere autorización.\n\n"
        f"{_datos(solicitud)}{FIRMA}",
        sin_destino,
    )


def cancelada_por_rh(request, solicitud):
    """RH canceló vacaciones ya autorizadas: avisar a la persona y al jefe que dio el visto bueno."""
    asunto = f"Vacaciones {solicitud.folio_texto} canceladas por Recursos Humanos - {solicitud.empleado.nombre_largo}"
    cuerpo = (f"Recursos Humanos canceló las vacaciones autorizadas de {solicitud.empleado.nombre_largo}. "
              f"Los días regresan a su saldo.\n\n{_datos(solicitud)}\n\n{solicitud.nota_decision}\n\n"
              f"Puedes consultar las solicitudes en:\n{_url(request, 'vacaciones:mis_vacaciones')}{FIRMA}")
    _enviar(request, [correo_de_empleado(solicitud.empleado)], asunto, cuerpo,
            f"No se envió aviso por correo a {solicitud.empleado.nombre_largo}: no tiene correo registrado.")
    if solicitud.jefe_id and solicitud.fecha_visto_jefe:
        _enviar(request, [correo_de_empleado(solicitud.jefe)], asunto, cuerpo,
                f"No se envió aviso por correo a {solicitud.jefe.nombre_largo}: no tiene correo registrado.")
