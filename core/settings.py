"""
Django settings for sistema_evaluacion project.
"""
from pathlib import Path
from django.urls import reverse_lazy

import os
import unfold
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Cargar el archivo .env ubicado junto a manage.py
load_dotenv(os.path.join(BASE_DIR, '.env'), override=True)

# Modo prueba (MODO_PRUEBA=1 en el .env): base local, correos redirigidos y franja roja. Ver core/modo_prueba.py
from core import modo_prueba
MODO_PRUEBA = modo_prueba.activo()
# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get('SECRET_KEY')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DEBUG', 'False') == 'True'

ALLOWED_HOSTS = ['*']

# Forzar seguridad de CSRF y Cookies en producción detrás de Apache Proxy
CSRF_TRUSTED_ORIGINS = [
    'https://rh.fruver.com.mx',
    'http://rh.fruver.com.mx',
    'https://site.fruver.com.mx',
]

# Indicar a Django que considere segura la conexión del proxy de DreamHost
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True
USE_X_FORWARDED_PORT = True

# Si el proxy no envía X-Forwarded-Proto, forzamos CSRF a usar HTTPS
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True

# ==========================================
# CONFIGURACIÓN SMTP DIRECTA PARA DREAMHOST
# ==========================================
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.environ.get('EMAIL_HOST')        # O mail.fruver.com.mx
EMAIL_PORT = os.environ.get('EMAIL_PORT')
EMAIL_USE_TLS = True
EMAIL_USE_SSL = False

EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = EMAIL_HOST_USER
EMAIL_TIMEOUT = 10
if MODO_PRUEBA:
    EMAIL_BACKEND = 'core.prueba_web.CorreoPruebaBackend'

INSTALLED_APPS = [
    'unfold',  # Primero la estructura base de Unfold
    'unfold.contrib.filters',
    
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    'rh.apps.RhConfig',
    'reportes.apps.ReportesConfig',
    'vacaciones.apps.VacacionesConfig',
    'core_app.apps.CoreAppConfig',  # 🟢 Opción 1 (Recomendada)
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware', 
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware', # Garantiza la traducción del Admin
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # Empresa activa de la sesión (debe ir antes de lo que consulta permisos)
    'core_app.middleware.EmpresaActivaMiddleware',
    # 🟢 Tu nuevo middleware de restricción de menú:
    'core_app.middleware.NavegacionDinamicaMiddleware',    
    #'rh.middleware.RestringirAccesoAdminMiddleware',
    'rh.middleware.ForzarCambioPasswordMiddleware',
]
if MODO_PRUEBA:
    MIDDLEWARE.append('core.prueba_web.FranjaModoPruebaMiddleware')

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
                    BASE_DIR / 'templates',
                    BASE_DIR / 'rh' / 'templates',
                    BASE_DIR / 'reportes' / 'templates',  # <-- AGREGAR ESTA LÍNEA
                    BASE_DIR / 'reportes' / 'templates',  # 🌟 Permite cargar plantillas como 'reportes/inventario_pivot.html'
                ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.i18n',
                'rh.context_processors.empresa_activa',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

_db = modo_prueba.conexion()  # Supabase, o la copia local si MODO_PRUEBA

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': _db['dbname'],
        'USER': _db['user'],
        'PASSWORD': _db['password'],
        'HOST': _db['host'],
        'PORT': _db['port'],
        'OPTIONS': {
            'options': '-c search_path=public'
        },
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# =========================================================================
# CONFIGURACIÓN DE IDIOMA Y REGIÓN (CORREGIDO PARA ACTIVAR TRADUCCIONES)
# =========================================================================

LANGUAGE_CODE = 'es' # Usamos 'es' estándar para que Unfold active sus traducciones Gettext
TIME_ZONE = 'America/Mexico_City'

USE_I18N = True
USE_TZ = True
USE_L10N = True # Activado para que traduzca componentes de interfaz de paquetes externos

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'

STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')

STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
# 🔴 Comentamos esta línea para eliminar el WARNING W004:
# STATICFILES_DIRS = [ BASE_DIR / 'static' ]

# 🟢 CONFIGURACIÓN CORRECTA DE DIRECTORIOS ESTÁTICOS
STATICFILES_DIRS = [
    BASE_DIR / 'static',  # 👈 Permite encontrar static/img/logo_frusa.png, logo.png, etc.
    os.path.join(os.path.dirname(unfold.__file__), 'static'),
]

STATICFILES_FINDERS = [
    'django.contrib.staticfiles.finders.FileSystemFinder',
    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
]

LOGIN_URL = '/admin/login/'

# ModelBackend autentica y da los permisos globales; PermisosPorEmpresaBackend suma los de la empresa activa
AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'core_app.empresas.PermisosPorEmpresaBackend',
]

# Redirecciones tras autenticación
#LOGIN_REDIRECT_URL = '/admin/'  # O la ruta principal de tu sistema
LOGIN_REDIRECT_URL = 'redireccionar_login'
LOGOUT_REDIRECT_URL = '/admin/login/'

# En un archivo como utils.py o navigation.py

from django.urls import reverse_lazy

def get_tablas_dinamicas_sidebar(request):
    """
    Obtiene dinámicamente las consultas de la BD 
    y construye los ítems del menú lateral de Unfold.
    """
    from reportes.models import Reporte  # Reemplaza por tu modelo real
    
    items = []
    reportes = Reporte.objects.filter(activo=True)  # Ajusta tus filtros
    
    for rep in reportes:
        items.append({
            "title": rep.nombre,
            "icon": rep.icono if rep.icono else "bar_chart",
            "link": reverse_lazy("reportes:reporte_pivot_dinamico", kwargs={"slug": rep.slug}),
        })
        
    return [
        {
            "title": "Tablas Dinámicas",
            "separator": True,
            "items": items,
        }
    ]


# Configuración de Proxies (Requerido para DreamHost, Render, Heroku, etc.)
# En local no afecta en absoluto.
# =========================================================================
# CONFIGURACIÓN DE DJANGO UNFOLD (DASHBOARD ACTIVADO Y PISTACHE THEME)
# =========================================================================
# =========================================================================
# CONFIGURACIÓN DE DJANGO UNFOLD (DASHBOARD ACTIVADO + TRADUCCIÓN COMPLETA)
# =========================================================================

NAV_RECURSOS_HUMANOS = [
    {
        "title": "Evaluaciones de Desempeño",
        "separator": True,
        "items": [
            {
                "title": "Mi Panel de Evaluación",
                "link": "/admin/panel-evaluacion/", 
                "icon": "badge",
                # 🟢 Visible para TODOS los usuarios que inicien sesión
                #"permission": lambda request: request.user.is_authenticated,
            },
            {
                "title": "Consolidado Resultados",
                "link": "/admin/resumen-evaluaciones/", 
                "icon": "analytics",
                # 🔴 Solo para Administradores
                #"permission": lambda request: request.user.is_superuser,
            },
            {
                "title": "Asignación de Competencias",
                "link": reverse_lazy("asignacion_competencias"),
                "icon": "assignment",
                # 🔴 Solo para Administradores
                #"permission": lambda request: request.user.is_superuser,
            },
        ]
    },
   
    {
        "title": "Catálogos del Sistema",
        "separator": True,
        # 🔴 Solo para Administradores (Oculto para empleados normales)
        #"permission": lambda request: request.user.is_superuser,
        "items": [
            {
                "title": "Empleados",
                "link": reverse_lazy("custom_admin:rh_empleado_changelist"),
                "icon": "people",
            },
            {
                "title": "Puestos",
                "link": reverse_lazy("custom_admin:rh_puesto_changelist"),
                "icon": "work",
            },
            {
                "title": "Departamentos",
                "link": reverse_lazy("custom_admin:rh_departamento_changelist"),
                "icon": "domain",
            },
            {
                "title": "Competencias",
                "link": reverse_lazy("custom_admin:rh_competencia_changelist"),
                "icon": "star",
            },
            {
                "title": "Clasificación de Competencias",
                "link": reverse_lazy("custom_admin:rh_competenciaclasificacion_changelist"),
                "icon": "layers",
            },
            {
                "title": "Configurar Evaluaciones",
                "icon": "event_note",
                "link": reverse_lazy("custom_admin:rh_evaluacion_changelist"), 
            },                    
        ],
    },
  
]

# 2. Menú exclusivo de Tablas Dinámicas / Reportes
NAV_TABLAS_DINAMICAS =[
    {
        "navigation": "path.to.navigation.get_tablas_dinamicas_sidebar", # Ruta de importación a la función
    },
]

# 3. Menú exclusivo de Seguridad (Superusuarios)
NAV_SEGURIDAD = [
    {
        "items": [
            {
                "title": "Usuarios",
                "icon": "person",
                "link": reverse_lazy("admin:auth_user_changelist"),
            },
            {
                "title": "Grupos y Permisos",
                "icon": "group",
                "link": reverse_lazy("admin:auth_group_changelist"),
            },
        ],
    },
]

UNFOLD = {
    "SITE_TITLE": "Portal Empresarial",
    "SITE_HEADER": "Portal Empresarial",
    "SIDEBAR_CHANGED": False, 
    "SEARCH_PLACEHOLDER": "Buscar...",
    "DASHBOARD_CALLBACK": None, 
    
    "COLORS": {
        "primary": {
            "50": "#f4f9f1",   
            "100": "#e6f3df",
            "200": "#cfe7c2",
            "300": "#b1d79c",  
            "400": "#93c375",
            "500": "#72a651",  # Verde Pistache Central
            "600": "#5b893f",  
            "700": "#476b32",  
            "800": "#3a562b",
            "900": "#314925",
            "950": "#1a2912",
        },
    },
    
    "SIDEBAR": {
        "show_search": False,
        "show_all_applications": False,
        "navigation": [],  # 🌟 SE DEJA VACÍO. El Middleware asignará el menú según el módulo activo.
    },
}
X_FRAME_OPTIONS = 'SAMEORIGIN'