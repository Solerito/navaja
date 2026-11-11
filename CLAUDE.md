# Navaja

Caja de herramientas de PDF: web pública, en español y sin cuentas. Se sube un PDF, se elige una herramienta y se descarga el resultado. Proyecto personal y de portfolio, autoalojado, con licencia AGPL-3.0.

El diseño y sus motivos están en `docs/arquitectura.md`; las tareas, en `docs/tareas.md`.

## Arquitectura en corto
- `apps/web`: Next.js + TypeScript. Páginas y herramientas que se ejecutan en el navegador.
- `apps/api`: FastAPI (Python). Herramientas de servidor, cola de trabajos en memoria y temporales en RAM.
- `infra/`: Caddy delante de los dos, `compose.yaml`. En producción solo se entra por el túnel; ningún contenedor publica puertos.
- Cada herramienta es una carpeta que cumple un contrato común y se apunta en un registro. Añadir o quitar una no toca las demás.

## Reglas de trabajo
- Ramas: una por tarea, `tarea/NN-nombre`. El coordinador (la sesión principal de Claude) hace los commits, sube la rama y abre el pull request contra `main`. Los subagentes no hacen commit ni push.
- `main` solo cambia fusionando un pull request, y lo fusiona Unai. Nunca se hace push directo a `main` ni push forzado.
- Cada pull request explica qué se ha hecho, cómo probarlo a mano y qué queda abierto.
- Una dependencia que no esté en el plan no se añade sin preguntarle a Unai.
- Nada que toque el homelab o secretos sin que Unai lo lance o lo apruebe.
- Interfaz solo en español; todos los textos visibles en `apps/web/src/textos/es.ts`.
- Nombres de dominio en español, como en el plan (`herramientas`, `trabajos`, `contrato`, `registro`).
- Pruebas en lo importante: cada herramienta, el contrato, los límites y la privacidad.

## Privacidad (es la promesa del proyecto)
- Lo que se pueda procesar en el navegador no sale del equipo del usuario.
- El servidor no registra nombres de archivo ni contenido. Solo: herramienta, tamaño, páginas, duración y resultado.
- Los temporales viven en la carpeta del trabajo, en memoria, y se borran al descargar, a los 15 minutos y al arrancar.
- La web no carga nada de terceros. El servidor solo llama al proveedor de IA en el modo Preciso y con consentimiento.
- La interfaz dice exactamente lo que hace el código.

## Datos públicos
En el README, la web y cualquier archivo del repo no aparecen datos personales de Unai, ni IPs, puertos o nombres del homelab.

## Skills de la comunidad
Están en `.claude/skills/` y se instalaron tras leer todos sus archivos y consultar las auditorías de skills.sh. Antes de instalar otra, se repite esa revisión completa: fuente y auditorías, lectura de todos los archivos sin ejecutar nada, y descarte ante cualquier señal rara. `skills-lock.json` guarda de dónde viene cada una.

## Subagentes
En `.claude/agents/`: `implementador`, `revisor`, `probador`, `guardian` y `documentador`. Flujo de cada tarea: implementador → revisor y probador en paralelo (y guardián si toca servidor, Docker o datos) → correcciones (dos rondas como máximo) → documentador → comprobación completa, commit, push de la rama y pull request → Unai revisa y fusiona el pull request.

## Comandos
Se rellenan al montar cada parte (tarea 2 en adelante).
