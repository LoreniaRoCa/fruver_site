<#
Copia la base real (Supabase, esquema public) a la base local de pruebas.

Uso (desde la carpeta del proyecto):
    powershell -ExecutionPolicy Bypass -File scripts\copiar_base_prueba.ps1

- De Supabase solo LEE (pg_dump). Nunca escribe en ella.
- La base local DB_PRUEBA_NAME se BORRA y se vuelve a crear con los datos actuales.
- Necesita PostgreSQL 17 (o mas nuevo) instalado en esta maquina: usa sus pg_dump, pg_restore y psql.

Lee del .env: DB_NAME, DB_USER, DB_PASSWORD, DB_HOST (origen) y
DB_PRUEBA_NAME, DB_PRUEBA_USER, DB_PRUEBA_PASSWORD, DB_PRUEBA_HOST, DB_PRUEBA_PORT (destino).
Ver core\modo_prueba.py.

-PuertoOrigen: puerto de Supabase para la copia. 5432 (modo sesion del pooler) funciona con pg_dump;
               el 6543 del portal (modo transaccion) no.
-SinConfirmar: no pregunta antes de borrar la base local.
#>
param(
    [int]$PuertoOrigen = 5432,
    [switch]$SinConfirmar
)
$ErrorActionPreference = 'Stop'
$proyecto = Split-Path -Parent $PSScriptRoot

# --- .env ---
$envVars = @{}
foreach ($linea in Get-Content (Join-Path $proyecto '.env') -Encoding UTF8) {
    if ($linea -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$') {
        $valor = $Matches[2]
        if ($valor.Length -ge 2 -and (($valor[0] -eq "'" -and $valor[-1] -eq "'") -or ($valor[0] -eq '"' -and $valor[-1] -eq '"'))) {
            $valor = $valor.Substring(1, $valor.Length - 2)
        }
        $envVars[$Matches[1]] = $valor
    }
}
function Valor($nombre, $omision = '') { if ($envVars[$nombre]) { $envVars[$nombre] } else { $omision } }

$origen = @{ Base = Valor 'DB_NAME'; Usuario = Valor 'DB_USER'; Clave = Valor 'DB_PASSWORD'; Host = Valor 'DB_HOST' }
$destino = @{
    Base = Valor 'DB_PRUEBA_NAME'; Usuario = Valor 'DB_PRUEBA_USER' 'postgres'; Clave = Valor 'DB_PRUEBA_PASSWORD'
    Host = Valor 'DB_PRUEBA_HOST' 'localhost'; Puerto = Valor 'DB_PRUEBA_PORT' '5432'
}

if (-not $origen.Base -or -not $origen.Host) { throw "Faltan DB_NAME / DB_HOST en el .env (la base real a copiar)." }
if (-not $destino.Base) { throw "Falta DB_PRUEBA_NAME en el .env (nombre de la base local, por ejemplo fruver_prueba)." }
if ($destino.Host -match 'supabase' -or $destino.Host -eq $origen.Host) { throw "DB_PRUEBA_HOST apunta a la base real; debe ser la base local." }
if ($destino.Base -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { throw "DB_PRUEBA_NAME solo puede tener letras, numeros y guion bajo." }

# --- herramientas de PostgreSQL ---
function Buscar($exe) {
    $cmd = Get-Command $exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidatos = @(Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\$exe" -ErrorAction SilentlyContinue |
        Sort-Object { [int]('0' + ($_.Directory.Parent.Name -replace '\D', '')) } -Descending)
    if ($candidatos) { return $candidatos[0].FullName }
    throw "No encontre $exe. Instala PostgreSQL 17 (incluye las herramientas de linea de comandos)."
}
$pgDump = Buscar 'pg_dump.exe'
$pgRestore = Buscar 'pg_restore.exe'
$psql = Buscar 'psql.exe'
Write-Host "Herramientas: $(Split-Path $pgDump)"

if (-not $SinConfirmar) {
    $r = Read-Host "Se borrara la base local '$($destino.Base)' en $($destino.Host) y se copiara la real. Continuar? (s/n)"
    if ($r -notmatch '^(s|si)$') { Write-Host "Cancelado."; exit 1 }
}

$archivo = Join-Path $env:TEMP "fruver_copia_$([guid]::NewGuid().ToString('N')).dump"
try {
    # --- 1. Copia de Supabase (solo lectura) ---
    Write-Host "1/3 Copiando la base real (puede tardar unos minutos)..."
    $env:PGPASSWORD = $origen.Clave
    $env:PGSSLMODE = 'require'
    & $pgDump -h $origen.Host -p $PuertoOrigen -U $origen.Usuario -d $origen.Base `
        --schema=public --no-owner --no-privileges --format=custom --file=$archivo
    if ($LASTEXITCODE -ne 0) { throw "pg_dump fallo (codigo $LASTEXITCODE). Revisa la conexion o prueba con -PuertoOrigen 6543." }
    Write-Host ("    {0:N1} MB" -f ((Get-Item $archivo).Length / 1MB))

    # --- 2. Base local nueva ---
    Write-Host "2/3 Creando la base local '$($destino.Base)'..."
    $env:PGPASSWORD = $destino.Clave
    $env:PGSSLMODE = 'prefer'
    $conLocal = @('-h', $destino.Host, '-p', $destino.Puerto, '-U', $destino.Usuario, '-v', 'ON_ERROR_STOP=1', '-q')
    & $psql @conLocal -d postgres -c "DROP DATABASE IF EXISTS $($destino.Base) WITH (FORCE);"
    if ($LASTEXITCODE -ne 0) { throw "No se pudo borrar la base local (revisa DB_PRUEBA_USER / DB_PRUEBA_PASSWORD)." }
    & $psql @conLocal -d postgres -c "CREATE DATABASE $($destino.Base) ENCODING 'UTF8' TEMPLATE template0;"
    if ($LASTEXITCODE -ne 0) { throw "No se pudo crear la base local." }
    # Roles que existen en Supabase y que usan sus politicas de seguridad.
    # Se quita el esquema public vacio porque la copia trae el suyo.
    & $psql @conLocal -d $destino.Base -c @"
DROP SCHEMA public CASCADE;
DO `$`$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
END `$`$;
"@
    if ($LASTEXITCODE -ne 0) { throw "No se pudieron crear los roles de Supabase en la base local." }

    # --- 3. Restaurar ---
    Write-Host "3/3 Cargando los datos en la base local..."
    & $pgRestore -h $destino.Host -p $destino.Puerto -U $destino.Usuario -d $destino.Base `
        --no-owner --no-privileges --jobs=4 $archivo
    $codigo = $LASTEXITCODE

    $tablas = & $psql @conLocal -d $destino.Base -t -A -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public';"
    if ($codigo -ne 0) {
        Write-Warning "pg_restore termino con avisos (codigo $codigo). Revisa los mensajes de arriba; si solo dicen que el esquema public ya existe, no pasa nada."
    }
    Write-Host ""
    Write-Host "Listo: '$($destino.Base)' tiene $tablas tablas y vistas."
    Write-Host "Para usarla pon MODO_PRUEBA=1 en el .env y reinicia el servidor de Django."
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:PGSSLMODE -ErrorAction SilentlyContinue
    if (Test-Path $archivo) { Remove-Item $archivo -Force }   # la copia trae datos personales: no se deja en disco
}
