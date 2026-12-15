# Imagen de la web: Next.js en modo `standalone`.
# Se construye con la carpeta `apps/web` como contexto.
# Sin directiva `# syntax=`: el frontend que trae BuildKit ya admite
# `RUN --mount`, y así no se descarga otra imagen sin fijar al construir.

# Node 24 sobre Debian trixie slim (glibc): los binarios nativos del build
# (SWC, Tailwind, lightningcss) tienen variante gnu en el package-lock.
# Etiqueta y digest: el digest fija la imagen exacta aunque la etiqueta se
# vuelva a publicar, y Dependabot actualiza los dos. La versión de Node es la
# misma que la de la CI (`.github/workflows/ci.yml`); una prueba lo comprueba.
FROM node:24.22.3-trixie-slim@sha256:4d00acb4bcc42c454c4eb801526f7ad7f772ea3bd4fd168c5cc2e384abcbb9d4 AS dependencias
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
# Incluye las dependencias de desarrollo: `next build` necesita TypeScript y
# Tailwind. Los manifiestos se montan solo para este paso: la capa de `npm ci`
# se reutiliza de la caché mientras no cambien, aunque cambie el código.
RUN --mount=type=bind,source=package.json,target=package.json \
    --mount=type=bind,source=package-lock.json,target=package-lock.json \
    --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund

FROM dependencias AS construccion
COPY . .
# `public/` aún no existe; se crea vacía para poder copiarla siempre abajo.
RUN mkdir -p public && npm run build

FROM node:24.22.3-trixie-slim@sha256:4d00acb4bcc42c454c4eb801526f7ad7f772ea3bd4fd168c5cc2e384abcbb9d4 AS ejecucion
# De dónde sale la imagen y su licencia: GHCR la enlaza con el repositorio.
LABEL org.opencontainers.image.source="https://github.com/Solerito/navaja" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
WORKDIR /app
# HOSTNAME: Docker pone ahí el nombre del contenedor; Next escucharía solo en
# esa dirección y la comprobación de salud contra 127.0.0.1 fallaría.
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
# Los archivos quedan de root y el proceso corre como `node` (uid 1000, ya
# existe en la imagen): puede leer su código pero no cambiarlo.
# La imagen solo arranca `node server.js`: fuera npm, npx, corepack y yarn,
# que no se usan y solo suman código que se podría ejecutar.
RUN rm -rf /usr/local/lib/node_modules /opt/yarn-* \n    && rm -f /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \n       /usr/local/bin/yarn /usr/local/bin/yarnpkg
COPY --from=construccion /app/.next/standalone ./
COPY --from=construccion /app/.next/static ./.next/static
COPY --from=construccion /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
