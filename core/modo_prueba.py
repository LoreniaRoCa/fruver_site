"""
Modo prueba: trabajar contra una copia local de la base sin tocar Supabase.

En el .env de la máquina de pruebas:
    MODO_PRUEBA=1
    DB_PRUEBA_NAME=fruver_prueba
    DB_PRUEBA_USER=postgres
    DB_PRUEBA_PASSWORD=...
    DB_PRUEBA_HOST=localhost        (opcional, por omisión localhost)
    DB_PRUEBA_PORT=5432             (opcional, por omisión 5432)
    CORREO_PRUEBA=tu@correo         (opcional: todos los correos van solo aquí; sin él se muestran en la consola)

Sin MODO_PRUEBA (o con MODO_PRUEBA=0) todo sigue usando DB_NAME, DB_USER, ... como siempre.
La copia de la base se hace con scripts/copiar_base_prueba.ps1.

No importa nada de Django: lo usan settings.py y sincronizar_sqlserver.py.
"""
import os


def activo():
    return os.getenv('MODO_PRUEBA', '').strip().lower() in ('1', 'true', 'si', 'sí', 'yes')


def conexion():
    """Parámetros de conexión a Postgres según el modo (nombres de psycopg2)."""
    if not activo():
        puerto = os.getenv('DB_PORT') or ''
        return {
            'dbname': os.getenv('DB_NAME'),
            'user': os.getenv('DB_USER'),
            'password': os.getenv('DB_PASSWORD'),
            'host': os.getenv('DB_HOST'),
            'port': int(puerto) if puerto.isdigit() else 6543,
        }

    nombre = os.getenv('DB_PRUEBA_NAME')
    host = os.getenv('DB_PRUEBA_HOST') or 'localhost'
    if not nombre:
        raise RuntimeError("MODO_PRUEBA está activo pero falta DB_PRUEBA_NAME en el .env "
                           "(no se usa la base real para no afectarla).")
    if 'supabase' in host.lower() or host == os.getenv('DB_HOST'):
        raise RuntimeError("MODO_PRUEBA está activo pero DB_PRUEBA_HOST apunta a la base real.")
    puerto = os.getenv('DB_PRUEBA_PORT') or ''
    return {
        'dbname': nombre,
        'user': os.getenv('DB_PRUEBA_USER') or 'postgres',
        'password': os.getenv('DB_PRUEBA_PASSWORD') or '',
        'host': host,
        'port': int(puerto) if puerto.isdigit() else 5432,
    }


def correo_prueba():
    return (os.getenv('CORREO_PRUEBA') or '').strip()
