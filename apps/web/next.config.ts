import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Servidor autónomo para la imagen de Docker (`.next/standalone`).
  output: "standalone",
  // Caché de respuestas solo en memoria (LRU de 32 MB). Por defecto Next escribe
  // además unos 5 archivos en `.next/server/route-cache` por cada URL pedida
  // bajo `/herramientas/*`, también las inventadas, sin límite. En la imagen el
  // disco es de solo lectura. `isrFlushToDisk` es experimental y no está
  // documentada: se comprobó en el código de Next 16.4 y con el build
  // standalone (ningún archivo escrito tras miles de URL inventadas).
  cacheMaxMemorySize: 32 * 1024 * 1024,
  experimental: {
    isrFlushToDisk: false,
  },
  // Sin optimizador de imágenes: no se usa `next/image`. Así `/_next/image`
  // responde 404 sin pedir nada, en vez de buscar la URL que mande el visitante
  // y escribirla en el registro (con saltos de línea incluidos) si falla.
  images: {
    unoptimized: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
