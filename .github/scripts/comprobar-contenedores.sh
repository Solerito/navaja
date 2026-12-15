#!/usr/bin/env bash
# Comprueba los contenedores de Navaja a través del proxy, con lo que pide
# «Para cerrar la fase 0» en docs/tareas.md, un trabajo de punta a punta con la
# herramienta de ejemplo (publicada solo en local, por compose.override.yaml) y
# otro con cada herramienta de servidor (comprimir y pdf-a-markdown).
# Lo usan los jobs `contenedores` y `publicar` de la CI; también sirve en local,
# en un equipo con Docker.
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

# Para saber con qué Ghostscript (el de Debian) sale la imagen.
echo "Versión de Ghostscript en la imagen de la API"
docker compose exec -T api gs --version

echo "La web carga, con la CSP parcial del proxy"
comprobar 200 "$base/"
contiene '<html lang="es"'
grep -qiF "content-security-policy: img-src 'self' blob:; connect-src 'self';" "$cabeceras" ||
  fallo "La web no lleva la CSP del proxy"
comprobar 200 "$base/herramientas/pdf-a-markdown"
grep -qi '^content-security-policy: ' "$cabeceras" ||
  fallo "La página de una herramienta no lleva la CSP del proxy"

echo "La API responde a través del proxy"
comprobar 200 "$base/api/salud"
contiene '"estado":"ok"'

# PDF de una página, bien formados (la validación los abre con pikepdf). El
# primero lleva un comentario con una marca para buscarla después en los
# registros; el segundo es tan pequeño que comprimirlo no lo reduce.
pdf="$temporal/minimo.pdf"
pdf_comprimir="$temporal/una-pagina.pdf"
python3 - "$pdf" "$pdf_comprimir" <<'PYTHON'
import sys

objetos = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
]


def una_pagina(comentario):
    pdf = bytearray(b"%PDF-1.4\n" + comentario)
    offsets = []
    for numero, objeto in enumerate(objetos, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (numero, objeto)
    inicio = len(pdf)
    pdf += b"xref\n0 4\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % inicio
    return bytes(pdf)


open(sys.argv[1], "wb").write(una_pagina(b"%comprobacion-de-navaja\n"))
open(sys.argv[2], "wb").write(una_pagina(b""))
PYTHON

echo "Un trabajo de punta a punta: subir un PDF, esperar y descargarlo"
# `--data-binary` ya hace que la petición sea un POST, con el archivo tal cual.
comprobar 202 --data-binary "@$pdf" -H 'Content-Type: application/pdf' \
  "$base/api/trabajos?herramienta=ejemplo-servidor"
sin_cache
id=$(sed -n 's/.*"id":"\([A-Za-z0-9_-]\{43\}\)".*/\1/p' "$cuerpo")
[ -n "$id" ] || fallo "La respuesta no trae el id del trabajo"
for _ in $(seq 60); do
  comprobar 200 "$base/api/trabajos/$id"
  if grep -qF '"estado":"terminado"' "$cuerpo"; then
    break
  fi
  if grep -qF '"estado":"error"' "$cuerpo"; then
    fallo "El trabajo ha acabado en error"
  fi
  sleep 0.5
done
contiene '"estado":"terminado"'
comprobar 200 "$base/api/trabajos/$id/resultado"
cmp -s "$cuerpo" "$pdf" || fallo "El resultado no coincide con el PDF subido"
grep -qi '^content-disposition: attachment' "$cabeceras" ||
  fallo "Falta Content-Disposition: attachment"
grep -qi '^x-content-type-options: nosniff' "$cabeceras" ||
  fallo "Falta X-Content-Type-Options: nosniff"
echo "Tras descargarlo, el trabajo ya no existe"
comprobar 404 "$base/api/trabajos/$id/resultado"
contiene '"codigo":"trabajo-no-encontrado"'

echo "Un PDF sin páginas ni estructura se rechaza al validarlo con pikepdf"
vacio="$temporal/vacio.pdf"
printf '%%PDF-1.4\n%%%%EOF\n' >"$vacio"
comprobar 202 --data-binary "@$vacio" -H 'Content-Type: application/pdf' \
  "$base/api/trabajos?herramienta=ejemplo-servidor"
id_vacio=$(sed -n 's/.*"id":"\([A-Za-z0-9_-]\{43\}\)".*/\1/p' "$cuerpo")
[ -n "$id_vacio" ] || fallo "La respuesta no trae el id del trabajo sin páginas"
for _ in $(seq 60); do
  comprobar 200 "$base/api/trabajos/$id_vacio"
  if grep -qE '"estado":"(error|terminado)"' "$cuerpo"; then
    break
  fi
  sleep 0.5
done
contiene '"estado":"error"'
contiene '"codigo":"pdf-danado"'

echo "Comprimir de punta a punta: Ghostscript dentro del proceso aislado del trabajo"
# Con un PDF tan pequeño vuelve el original con el aviso. Así se prueba
# Ghostscript con Landlock y seccomp dentro del contenedor sin depender de
# cuánto comprima.
comprobar 202 --data-binary "@$pdf_comprimir" -H 'Content-Type: application/pdf' \
  -H 'X-Navaja-Opciones: {"nivel":"media"}' \
  "$base/api/trabajos?herramienta=comprimir"
id_comprimir=$(sed -n 's/.*"id":"\([A-Za-z0-9_-]\{43\}\)".*/\1/p' "$cuerpo")
[ -n "$id_comprimir" ] || fallo "La respuesta no trae el id del trabajo de comprimir"
for _ in $(seq 120); do
  comprobar 200 "$base/api/trabajos/$id_comprimir"
  if grep -qF '"estado":"terminado"' "$cuerpo"; then
    break
  fi
  if grep -qF '"estado":"error"' "$cuerpo"; then
    fallo "Comprimir ha acabado en error: $(cat "$cuerpo")"
  fi
  sleep 0.5
done
contiene '"estado":"terminado"'
contiene '"aviso":"original-devuelto"'
comprobar 200 "$base/api/trabajos/$id_comprimir/resultado"
cmp -s "$cuerpo" "$pdf_comprimir" || fallo "No ha vuelto el PDF original"
grep -qi '^content-disposition: attachment; filename="original.pdf"' "$cabeceras" ||
  fallo "El original no se descarga como original.pdf"

echo "PDF a Markdown de punta a punta: PyMuPDF4LLM y onnxruntime dentro del proceso aislado"
# Una página con texto y una imagen: sale documento.zip con el .md y la imagen.
pdf_markdown="$temporal/texto-e-imagen.pdf"
python3 - "$pdf_markdown" <<'PYTHON'
import sys
import zlib

ancho, alto = 240, 180
# Rayas rojas y azules: una imagen de un solo color no se extrae.
fila = b"".join(
    (b"\xc8\x1e\x1e" if (x // 12) % 2 == 0 else b"\x1e\x1e\xc8") for x in range(ancho)
)
imagen = zlib.compress(fila * alto)
contenido = (
    b"BT /F1 20 Tf 60 780 Td (Informe de comprobacion) Tj ET "
    b"BT /F1 12 Tf 60 740 Td (marca-pdf-a-markdown en el cuerpo del documento.) Tj "
    b"0 -16 Td (Segunda linea del cuerpo del documento de prueba.) Tj ET "
    b"q 300 0 0 225 100 300 cm /Im1 Do Q"
)
objetos = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
    b" /Resources << /Font << /F1 5 0 R >> /XObject << /Im1 6 0 R >> >> >>",
    b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB"
    b" /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n"
    % (ancho, alto, len(imagen))
    + imagen
    + b"\nendstream",
]
pdf = bytearray(b"%PDF-1.4\n")
offsets = []
for numero, objeto in enumerate(objetos, start=1):
    offsets.append(len(pdf))
    pdf += b"%d 0 obj\n" % numero + objeto + b"\nendobj\n"
inicio = len(pdf)
pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
    len(objetos) + 1,
    inicio,
)
open(sys.argv[1], "wb").write(bytes(pdf))
PYTHON
comprobar 202 --data-binary "@$pdf_markdown" -H 'Content-Type: application/pdf' \
  -H 'X-Navaja-Opciones: {"enlaces":"obsidian","imagenes":"incluir"}' \
  "$base/api/trabajos?herramienta=pdf-a-markdown"
id_markdown=$(sed -n 's/.*"id":"\([A-Za-z0-9_-]\{43\}\)".*/\1/p' "$cuerpo")
[ -n "$id_markdown" ] || fallo "La respuesta no trae el id del trabajo de pdf-a-markdown"
# Hasta 4 minutos: es su tiempo máximo (el primer trabajo carga el modelo).
for _ in $(seq 480); do
  comprobar 200 "$base/api/trabajos/$id_markdown"
  if grep -qF '"estado":"terminado"' "$cuerpo"; then
    break
  fi
  if grep -qF '"estado":"error"' "$cuerpo"; then
    fallo "PDF a Markdown ha acabado en error: $(cat "$cuerpo")"
  fi
  sleep 0.5
done
contiene '"estado":"terminado"'
comprobar 200 "$base/api/trabajos/$id_markdown/resultado"
grep -qi '^content-disposition: attachment; filename="documento.zip"' "$cabeceras" ||
  fallo "El resultado de PDF a Markdown no se descarga como documento.zip"
grep -qi '^content-type: application/zip' "$cabeceras" ||
  fallo "El resultado de PDF a Markdown no es application/zip"
# Escribe el nombre de la carpeta de las imágenes, que tampoco puede salir en los registros.
carpeta_markdown=$(
  python3 - "$cuerpo" <<'PYTHON'
import re
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as archivo:
    nombres = sorted(archivo.namelist())
    assert len(nombres) == 2 and nombres[0] == "documento.md", nombres
    # La carpeta lleva un id al azar, nuevo en cada conversión y elegido en el proceso aislado.
    imagen = nombres[1]
    assert re.fullmatch(r"imagenes-[a-z0-9]{6}/imagen-001\.png", imagen), imagen
    texto = archivo.read("documento.md").decode("utf-8")
    assert "marca-pdf-a-markdown" in texto
    # Con `enlaces: obsidian`, el enlace de Obsidian y ninguno estándar.
    assert f"![[{imagen}]]" in texto.splitlines()
    assert "![](" not in texto
    assert archivo.read(imagen).startswith(b"\x89PNG\r\n\x1a\n")
print(imagen.split("/")[0])
PYTHON
) || fallo "El .zip de PDF a Markdown no es el esperado"
[ -n "$carpeta_markdown" ] || fallo "No se ha leído la carpeta de las imágenes de PDF a Markdown"

echo "Los registros de la API y del proxy no llevan el id, el nombre ni el contenido"
registros="$temporal/registros"
docker compose logs --no-color api proxy >"$registros" 2>&1
# Que se han leído de verdad: la línea del trabajo (solo herramienta, tamaño...).
grep -qF 'herramienta=ejemplo-servidor' "$registros" ||
  fallo "No se encuentra la línea del trabajo en los registros de la API"
# Sin repetir el valor en el mensaje: el id es la llave del resultado.
for secreto in "$id" "$(basename "$pdf")" 'comprobacion-de-navaja'; do
  if grep -qF -- "$secreto" "$registros"; then
    fallo "Los registros contienen el id, el nombre o el contenido del trabajo"
  fi
done
grep -qF 'herramienta=comprimir' "$registros" ||
  fallo "No se encuentra la línea del trabajo de comprimir en los registros de la API"
for secreto in "$id_comprimir" "$(basename "$pdf_comprimir")"; do
  if grep -qF -- "$secreto" "$registros"; then
    fallo "Los registros contienen el id o el nombre del trabajo de comprimir"
  fi
done
grep -qF 'herramienta=pdf-a-markdown' "$registros" ||
  fallo "No se encuentra la línea del trabajo de pdf-a-markdown en los registros de la API"
# Ni las opciones (`obsidian`) ni la carpeta al azar del resultado.
for secreto in "$id_markdown" "$(basename "$pdf_markdown")" 'marca-pdf-a-markdown' \
  "$carpeta_markdown" 'obsidian'; do
  if grep -qF -- "$secreto" "$registros"; then
    fallo "Los registros contienen el id, el nombre o el contenido del trabajo de pdf-a-markdown"
  fi
done
# Ni avisos de Ghostscript ni trazas: su salida va a /dev/null.
if grep -qiE 'ghostscript|traceback' "$registros"; then
  fallo "Los registros de la API llevan salida de Ghostscript o una traza"
fi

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
