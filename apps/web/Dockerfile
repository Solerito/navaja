# syntax=docker/dockerfile:1

# Imagen de la web: Next.js en modo `standalone`.
# Se construye con la carpeta `apps/web` como contexto.

# Node 24 sobre Debian trixie slim (glibc): los binarios nativos del build
# (SWC, Tailwind, lightningcss) tienen variante gnu en el package-lock.
FROM node:24.22.3-trixie-slim AS dependencias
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

FROM node:24.22.3-trixie-slim AS ejecucion
WORKDIR /app
# HOSTNAME: Docker pone ahí el nombre del contenedor; Next escucharía solo en
# esa dirección y la comprobación de salud contra 127.0.0.1 fallaría.
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
# Los archivos quedan de root y el proceso corre como `node` (uid 1000, ya
# existe en la imagen): puede leer su código pero no cambiarlo.
COPY --from=construccion /app/.next/standalone ./
COPY --from=construccion /app/.next/static ./.next/static
COPY --from=construccion /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
