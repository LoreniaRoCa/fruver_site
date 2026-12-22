"""Site Fruver instalable en el celular (PWA): manifiesto y entrada del ícono.

No lleva service worker a propósito: ya no es requisito para instalar y así nunca se ven pantallas viejas guardadas.
"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect
from django.templatetags.static import static


def manifiesto_view(request):
    def icono(nombre, lado, uso):
        return {'src': static(f'img/app/{nombre}.png'), 'sizes': f'{lado}x{lado}', 'type': 'image/png', 'purpose': uso}
    return JsonResponse({
        'id': '/app/',
        'name': 'Site Fruver',
        'short_name': 'Site Fruver',
        'description': 'Portal de Grupo Fruver: vacaciones y evaluaciones.',
        'lang': 'es-MX',
        'start_url': '/app/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#ffffff',
        'theme_color': '#476b32',
        'icons': [
            icono('icono-192', 192, 'any'),
            icono('icono-512', 512, 'any'),
            icono('icono-512-recortable', 512, 'maskable'),
        ],
    }, content_type='application/manifest+json')


@login_required
def entrada_view(request):
    """A dónde abre el ícono del celular: el inicio de RH, que manda a cada quien a lo que le toca.
    Ese inicio exige is_staff; a quien no lo tiene se le decide aquí para no regresarlo al inicio de sesión."""
    if request.user.is_staff:
        return redirect('rh_dashboard')
    from rh.admin import es_administrador_rh, inicio_empleado
    empresa = request.session.get('empresa_activa') or request.session.get('empresa_id')
    destino = None if es_administrador_rh(request.user) else inicio_empleado(request, empresa)
    return redirect(destino or 'dashboard_modulos')
