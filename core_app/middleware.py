from django.conf import settings
from django.shortcuts import redirect
from rh.admin import admin_site  # Mantenemos el registro del admin_site personalizado
from .models import ModuloSistema, OpcionModulo

# Opciones del menú que no se llaman como su reporte (el tablero usa los datos del Proceso de maquila)
REPORTE_DE_OPCION = {'tablero-maquila': 'proceso-maquila'}


def opcion_permitida_en_empresa(link, empresa):
    """Las opciones '...?open=<reporte>' se muestran solo en las empresas configuradas en ese reporte."""
    import re
    m = re.search(r'[?&]open=([\w-]+)', link or '')
    if not m:
        return True
    from reportes.models import Pivot_Dinamico
    slug = REPORTE_DE_OPCION.get(m.group(1), m.group(1))
    reporte = Pivot_Dinamico.objects.filter(slug=slug).only('empresas').first()
    return reporte is None or reporte.permitido_en(empresa)


class NavegacionDinamicaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path.lower()
        modulo_slug = None

        # Detectar el módulo activo por la URL
        if any(k in path for k in ['/admin/rh/', '/admin/vacaciones/', 'evaluacion', 'empleado', 'puesto', 'departamento', 'competencia', 'resumen', 'panel']):
            modulo_slug = 'rh'
        elif any(k in path for k in ['/inventario/', '/reportes/', 'pivot']):
            modulo_slug = 'reportes'
        elif any(k in path for k in ['/admin/auth/', '/auth/', '/user/', '/group/']):
            modulo_slug = 'seguridad'

        if modulo_slug and request.user.is_authenticated:
            # Consultar las opciones permitidas
            opciones_qs = OpcionModulo.objects.filter(
                modulo__slug=modulo_slug,
                modulo__activo=True
            ).select_related('permiso_requerido', 'permiso_requerido__content_type').order_by('orden')

            # 🌟 AGRUPACIÓN DINÁMICA POR GRUPO DE OPCIONES:
            agrupado = {}
            for op in opciones_qs:
                # 1. Validar restricción de superusuario
                #    (en MODO_PRUEBA las de Vacaciones, aún sin liberar, se muestran para probarlas con usuarios reales)
                if op.solo_superusuario and not request.user.is_superuser:
                    if not (settings.MODO_PRUEBA and '/vacaciones/' in (op.link or '')):
                        continue

                # 2. Validar restricción por Permiso de Django
                if op.permiso_requerido and not request.user.is_superuser:
                    cod_permiso = f"{op.permiso_requerido.content_type.app_label}.{op.permiso_requerido.codename}"
                    if not request.user.has_perm(cod_permiso):
                        continue  # Oculta la opción si no tiene el permiso

                # 2b. Opciones que abren un reporte: solo en las empresas donde se usa ese reporte
                if not opcion_permitida_en_empresa(op.link, getattr(request.user, '_empresa_activa', None)):
                    continue

                # 3. Clasificar dentro del grupo correspondiente
                nombre_grupo = op.grupo if op.grupo else "Navegación del Módulo"
                if nombre_grupo not in agrupado:
                    agrupado[nombre_grupo] = []

                agrupado[nombre_grupo].append({
                    "title": op.titulo,
                    "link": op.link,
                    "icon": op.icono,
                })

            # 🌟 CONSTRUCCIÓN FINAL DE LAESTRUCTURA DE NAVEGACIÓN PARA UNFOLD:
            # Siempre arriba: volver al inicio del módulo (en RH, el tablero de evaluaciones) y a todos los módulos
            inicio = []
            if modulo_slug == 'rh':
                inicio.append({"title": "Inicio", "link": "/admin/rh/dashboard/", "icon": "dashboard"})
            inicio.append({"title": "Todos los módulos", "link": "/admin/dashboard/", "icon": "apps"})
            navigation_structure = [{"title": "Inicio", "separator": False, "items": inicio}]
            for grupo_titulo, items in agrupado.items():
                if items:  # Si el usuario tiene acceso a al menos un ítem del grupo
                    navigation_structure.append({
                        "title": grupo_titulo,
                        "separator": True,  # 🟢 Activa el título estilizado en el sidebar de Unfold
                        "items": items
                    })

            # Asignar la navegación calculada en tiempo real
            settings.UNFOLD["SIDEBAR"]["navigation"] = navigation_structure

        return self.get_response(request)

class EmpresaActivaMiddleware:
    """
    Valida la empresa activa de la sesión contra las empresas permitidas del usuario y la deja en
    `request.user._empresa_activa` para que PermisosPorEmpresaBackend calcule los permisos de esa empresa.
    - Si la de la sesión no le corresponde y solo tiene una, la toma automáticamente.
    - Si tiene varias (o ninguna), lo manda a elegir empresa.
    Va después de AuthenticationMiddleware y antes de los middlewares que consultan permisos.
    """
    RUTAS_EXENTAS = ('/admin/login', '/cerrar-sesion', '/seleccionar-empresa', '/static/', '/media/',
                     '/cambiar-password-obligatorio', '/evaluacion/acceso/', '/favicon')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            from .empresas import empresas_permitidas

            empresa = request.session.get('empresa_activa') or request.session.get('empresa_id')
            permitidas = list(empresas_permitidas(request.user).values_list('pk', flat=True))
            # Quien entró con el enlace de su evaluación puede trabajar en la empresa de su empleado
            # aunque no tenga accesos de empresa configurados
            empresa_token = request.session.get('empresa_token')
            if empresa_token and empresa_token not in permitidas:
                permitidas.append(empresa_token)
            if empresa not in permitidas:
                empresa = permitidas[0] if len(permitidas) == 1 else None
                request.session['empresa_id'] = request.session['empresa_activa'] = empresa
                if empresa is None and not request.path.lower().startswith(self.RUTAS_EXENTAS):
                    return redirect('seleccionar_empresa')
            request.user._empresa_activa = empresa

        return self.get_response(request)
