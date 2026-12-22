"""Piezas del modo prueba que sí usan Django (ver core/modo_prueba.py)."""
import re

from django.core.mail.backends.console import EmailBackend as ConsolaBackend
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend

from . import modo_prueba


class CorreoPruebaBackend(SmtpBackend):
    """Manda todos los correos solo a CORREO_PRUEBA, indicando a quién iban. Sin CORREO_PRUEBA los muestra en la consola."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.destino = modo_prueba.correo_prueba()
        self.consola = None if self.destino else ConsolaBackend(*args, **kwargs)

    def send_messages(self, email_messages):
        if self.consola:
            return self.consola.send_messages(email_messages)
        for mensaje in email_messages:
            originales = ", ".join(mensaje.to + mensaje.cc + mensaje.bcc)
            mensaje.subject = f"[PRUEBA] {mensaje.subject}"
            mensaje.body = f"*** MODO PRUEBA: este correo iba para {originales} ***\n\n{mensaje.body}"
            mensaje.to, mensaje.cc, mensaje.bcc = [self.destino], [], []
        return super().send_messages(email_messages)


FRANJA = (
    '<style>.franja-prueba{position:fixed;top:0;left:50%;transform:translateX(-50%);z-index:2147483647;'
    'background:#dc2626;color:#fff;font:600 12px/1 system-ui,sans-serif;padding:4px 14px;white-space:nowrap;'
    'border-radius:0 0 6px 6px;letter-spacing:.05em;pointer-events:none;box-shadow:0 1px 4px rgba(0,0,0,.3)}'
    # En celular abajo, para no tapar el encabezado ni el botón del menú
    '@media (max-width:1279px){.franja-prueba{top:auto;bottom:0;border-radius:6px 6px 0 0;opacity:.9}}</style>'
    '<div class="franja-prueba">MODO PRUEBA &middot; base local</div>'
)
# La etiqueta <body> de Unfold trae JavaScript con "=>" en sus atributos: respetar lo que va entre comillas
_BODY = re.compile(rb'<body\b(?:"[^"]*"|\'[^\']*\'|[^\'">])*>', re.I)


class FranjaModoPruebaMiddleware:
    """Pone una franja roja de MODO PRUEBA en todas las páginas HTML."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (getattr(response, 'streaming', False)
                or 'text/html' not in response.get('Content-Type', '')
                or response.get('Content-Encoding')):
            return response
        contenido, n = _BODY.subn(lambda m: m.group(0) + FRANJA.encode(), response.content, count=1)
        if n:
            response.content = contenido
            if response.has_header('Content-Length'):
                response['Content-Length'] = str(len(contenido))
        return response
