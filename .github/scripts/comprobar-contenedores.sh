#!/usr/bin/env bash
# Comprueba los contenedores de Navaja a través del proxy, con lo que pide
# «Para cerrar la fase 0» en docs/tareas.md. Lo usan los jobs `contenedores` y
# `publicar` de la CI; también sirve en local, en un equipo con Docker.
#
# Antes: `docker compose up --build --wait` desde `infra/` (el modo local, con
# el proxy en http://127.0.0.1:8080).
# Después: `web` y `api` quedan parados; hay que bajar con `docker compose down`.

set -euo pipefail

# Las órdenes de compose se lanzan desde `infra/`, esté donde esté quien llama.
cd "$(dirname "${BASH_SOURCE[0]}")/../../infra"

base=http://127.0.0.1:8080
temporal=$(mktemp -d)
trap 'rm -rf "$temporal"' EXIT
cuerpo="$temporal/cuerpo"
cabeceras="$temporal/cabeceras"

fallo() {
  echo "::error::$1"
  exit 1
}

# comprobar CODIGO ARGUMENTOS_DE_CURL...: falla si el estado no es CODIGO.
comprobar() {
  local esperado=$1
  shift
  local obtenido
  obtenido=$(curl -sS -o "$cuerpo" -D "$cabeceras" -w '%{http_code}' "$@")
  if [ "$obtenido" != "$esperado" ]; then
    fallo "Se esperaba $esperado y llegó $obtenido"
  fi
}

contiene() {
  grep -qF -- "$1" "$cuerpo" || fallo "La respuesta no contiene: $1"
}

vacio() {
  if [ -s "$cuerpo" ]; then
    fallo "La respuesta debía llegar sin cuerpo"
  fi
}

sin_cache() {
  grep -qi '^cache-control: no-store' "$cabeceras" ||
    fallo "Falta Cache-Control: no-store"
}

echo "El Caddyfile es válido"
docker compose run --rm --no-deps proxy caddy validate --config /etc/caddy/Caddyfile

echo "La web carga"
comprobar 200 "$base/"
contiene '<html lang="es"'

echo "La API responde a través del proxy"
comprobar 200 "$base/api/salud"
contiene '"estado":"ok"'

echo "Una ruta de más de 512 caracteres da 414 con la página en español"
comprobar 414 "$base/$(printf 'a%.0s' $(seq 600))"
contiene 'Algo ha fallado'
sin_cache

echo "El optimizador de imágenes de Next no llega a la web"
comprobar 404 "$base/_next/image?url=%2Ffavicon.ico&w=64&q=75"

echo "Web parada: GET, HEAD y POST dan 502 con la página en español"
docker compose stop web
comprobar 502 "$base/"
contiene 'Algo ha fallado'
sin_cache
# Con `--head`, curl escribe las cabeceras como salida: no hay cuerpo que
# mirar, solo el estado (un 405 aquí sería un fallo).
comprobar 502 --head "$base/"
sin_cache
# `--data` ya hace que la petición sea un POST.
comprobar 502 --data 'x=1' "$base/"
contiene 'Algo ha fallado'
sin_cache

echo "API parada: 502 sin página HTML"
docker compose stop api
comprobar 502 "$base/api/salud"
vacio
sin_cache

echo "Todo correcto"
