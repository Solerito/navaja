"use client";

import { Suspense, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  type Aviso,
  type Contexto,
  ErrorHerramienta,
  type EtapaServidor,
  ejecutarHerramienta,
  esDeNavegador,
  type Herramienta,
  type IdHerramienta,
  mensajeDeError,
  type Resultado,
  validarArchivo,
} from "@/herramientas/contrato";
import { avisarPorMemoria, leerEquipo } from "@/herramientas/memoria";
import { obtenerHerramienta } from "@/herramientas/registro";
import { formatearTamano } from "@/lib/formato";
import { textos } from "@/textos/es";
import { type ArchivoElegido, ListaArchivos } from "./lista-archivos";
import { Progreso } from "./progreso";
import { ZonaSubida } from "./zona-subida";

type Estado =
  | { readonly fase: "eligiendo" }
  | {
      readonly fase: "procesando";
      readonly progreso: number | null;
      /** Solo en las de servidor: en qué punto va el trabajo. */
      readonly etapa: EtapaServidor | null;
    }
  | {
      readonly fase: "listo";
      readonly nombre: string;
      readonly tamano: number;
      readonly url: string;
      readonly aviso: Aviso | null;
      /**
       * El resultado, para la vista de la herramienta (si tiene). Se suelta al
       * volver a otra fase: el `Blob` deja de estar referenciado.
       */
      readonly resultado: Resultado;
    }
  | { readonly fase: "error"; readonly mensaje: string };

/**
 * Un texto para las regiones vivas con un número que cambia en cada aviso: el
 * nodo se vuelve a crear y el lector de pantalla lo lee aunque repita texto.
 */
interface Anuncio<T> {
  readonly contenido: T;
  readonly numero: number;
}

const SIN_AVISO: Anuncio<string> = { contenido: "", numero: 0 };
const SIN_RECHAZOS: Anuncio<readonly string[]> = { contenido: [], numero: 0 };
const ELIGIENDO: Estado = { fase: "eligiendo" };

/**
 * Busca la herramienta en el registro del navegador: el objeto lleva funciones
 * y no puede viajar desde el componente de servidor, así que solo pasa el id.
 */
export function FlujoHerramienta({ id }: { id: IdHerramienta }) {
  const herramienta = obtenerHerramienta(id);
  return herramienta === undefined ? null : <Flujo herramienta={herramienta} />;
}

/** Elegir archivos → procesar → descargar, o error con opción de empezar de nuevo. */
export function Flujo({ herramienta }: { herramienta: Herramienta }) {
  const { ficha } = herramienta;
  const { minimoArchivos, maximoArchivos } = ficha.entrada;
  const tamanoMaximo = formatearTamano(ficha.limites.tamanoMaximoBytes);
  const { tamanoTotalMaximoBytes } = ficha.limites;
  const tamanoTotalMaximo =
    tamanoTotalMaximoBytes === undefined
      ? undefined
      : formatearTamano(tamanoTotalMaximoBytes);
  const ListaPropia = esDeNavegador(herramienta)
    ? herramienta.listaArchivos
    : undefined;
  const ControlesOpciones = herramienta.Opciones;
  const VistaResultado = herramienta.VistaResultado;

  const [archivos, setArchivos] = useState<readonly ArchivoElegido[]>([]);
  const [opciones, setOpciones] = useState<unknown>(
    herramienta.opcionesPorDefecto,
  );
  const [rechazos, setRechazos] = useState(SIN_RECHAZOS);
  const [aviso, setAviso] = useState(SIN_AVISO);
  const [estado, setEstado] = useState<Estado>(ELIGIENDO);

  /**
   * La lista de verdad. `anadir` termina después de un `await` y el estado que
   * vio al empezar puede ser viejo: siempre se lee y se escribe aquí.
   */
  const archivosActuales = useRef<readonly ArchivoElegido[]>([]);
  /**
   * Sube al procesar, al empezar de nuevo y al ocultar la página. Una validación
   * que termina en otra época llega tarde y se descarta.
   */
  const epoca = useRef(0);
  const siguienteId = useRef(0);
  const controlador = useRef<AbortController | null>(null);
  /** Fase a cuya llegada hay que mover el foco; solo la fijan las acciones del usuario. */
  const focoPendiente = useRef<Estado["fase"] | null>(null);
  const campo = useRef<HTMLInputElement>(null);
  const textoProcesando = useRef<HTMLParagraphElement>(null);
  const tituloResultado = useRef<HTMLHeadingElement>(null);
  const botonTrasError = useRef<HTMLButtonElement>(null);

  function fijarArchivos(lista: readonly ArchivoElegido[]) {
    archivosActuales.current = lista;
    setArchivos(lista);
  }

  function anunciar(contenido: string) {
    setAviso((previo) => ({ contenido, numero: previo.numero + 1 }));
  }

  function avisarRechazos(contenido: readonly string[]) {
    setRechazos((previo) => ({ contenido, numero: previo.numero + 1 }));
  }

  /** Aviso (no bloqueo) si los archivos pueden no caber en la memoria del equipo. */
  function avisoDeMemoria(lista: readonly ArchivoElegido[]): string | null {
    const elegidos = lista.map(({ archivo }) => archivo);
    if (!avisarPorMemoria(ficha, elegidos, leerEquipo())) {
      return null;
    }
    const total = elegidos.reduce((suma, archivo) => suma + archivo.size, 0);
    return textos.subida.avisoMemoria(formatearTamano(total), elegidos.length);
  }

  // El botón pulsado desaparece al cambiar de fase: se lleva el foco a lo nuevo.
  const fase = estado.fase;
  useEffect(() => {
    if (focoPendiente.current !== fase) {
      return;
    }
    focoPendiente.current = null;
    if (fase === "eligiendo") {
      campo.current?.focus();
    } else if (fase === "procesando") {
      textoProcesando.current?.focus();
    } else if (fase === "listo") {
      tituloResultado.current?.focus();
    } else {
      // El error ya lo lee la región de alerta: el foco va a la salida.
      botonTrasError.current?.focus();
    }
  }, [fase]);

  // La URL del resultado ocupa memoria hasta que se libera.
  const urlResultado = estado.fase === "listo" ? estado.url : null;
  useEffect(() => {
    if (urlResultado === null) {
      return;
    }
    return () => URL.revokeObjectURL(urlResultado);
  }, [urlResultado]);

  /*
   * Con `cacheComponents`, Next guarda la página oculta dentro de `<Activity>`
   * al navegar en vez de desmontarla: las limpiezas se ejecutan, pero el estado
   * se queda. Al ocultarla (o desmontarla) se corta lo que esté en marcha y se
   * olvida todo, para que al volver no haya archivos, nombres ni una descarga
   * con la URL ya liberada.
   */
  useLayoutEffect(
    () => () => {
      controlador.current?.abort();
      controlador.current = null;
      epoca.current += 1;
      focoPendiente.current = null;
      archivosActuales.current = [];
      setArchivos([]);
      setOpciones(herramienta.opcionesPorDefecto);
      setRechazos(SIN_RECHAZOS);
      setAviso(SIN_AVISO);
      setEstado(ELIGIENDO);
    },
    [herramienta],
  );

  async function anadir(nuevos: readonly File[]) {
    const epocaInicial = epoca.current;
    const mensajes: string[] = [];
    const validos: File[] = [];
    for (const archivo of nuevos) {
      try {
        await validarArchivo(ficha, archivo);
        validos.push(archivo);
      } catch (error) {
        mensajes.push(mensajeDeRechazo(error, archivo.name, tamanoMaximo));
      }
    }
    if (epoca.current !== epocaInicial) {
      return;
    }
    // Con un solo archivo permitido, elegir otro válido sustituye al anterior.
    const actuales = archivosActuales.current;
    const base = maximoArchivos === 1 && validos.length > 0 ? [] : actuales;
    const caben = validos.slice(0, Math.max(maximoArchivos - base.length, 0));
    if (caben.length < validos.length) {
      mensajes.push(textos.subida.rechazos.demasiados(maximoArchivos));
    }
    // Con tope para el total, entra cada archivo que todavía quepa.
    let total = base.reduce((suma, { archivo }) => suma + archivo.size, 0);
    const entran = caben.filter((archivo) => {
      if (
        tamanoTotalMaximoBytes !== undefined &&
        tamanoTotalMaximo !== undefined &&
        total + archivo.size > tamanoTotalMaximoBytes
      ) {
        mensajes.push(
          textos.subida.rechazos.totalDemasiadoGrande(
            archivo.name,
            tamanoTotalMaximo,
          ),
        );
        return false;
      }
      total += archivo.size;
      return true;
    });
    const elegidos = entran.map((archivo) => ({
      id: siguienteId.current++,
      archivo,
    }));
    const lista = [...base, ...elegidos];
    fijarArchivos(lista);
    // Dos archivos con el mismo nombre y el mismo fallo dan un solo aviso.
    avisarRechazos([...new Set(mensajes)]);
    // El aviso de memoria se lee al aparecer, junto con lo añadido.
    const avisoNuevo =
      avisoDeMemoria(actuales) === null ? avisoDeMemoria(lista) : null;
    anunciar(
      [
        elegidos.length > 0 ? textos.subida.anadidos(elegidos.length) : "",
        avisoNuevo ?? "",
      ]
        .filter((texto) => texto !== "")
        .join(" "),
    );
  }

  function quitar(id: number) {
    const actuales = archivosActuales.current;
    const quitado = actuales.find((elegido) => elegido.id === id);
    fijarArchivos(actuales.filter((elegido) => elegido.id !== id));
    avisarRechazos([]);
    if (quitado !== undefined) {
      anunciar(textos.subida.quitado(quitado.archivo.name));
    }
    // El botón «Quitar» desaparece con su fila.
    campo.current?.focus();
  }

  /** Lleva un archivo a otra posición (desde 0). Lo usan las listas que ordenan. */
  function mover(id: number, posicion: number) {
    const actuales = archivosActuales.current;
    const desde = actuales.findIndex((elegido) => elegido.id === id);
    const movido = actuales[desde];
    if (movido === undefined) {
      return;
    }
    const hasta = Math.min(Math.max(posicion, 0), actuales.length - 1);
    const nombre = movido.archivo.name;
    if (hasta === desde) {
      anunciar(textos.subida.sinMover(nombre, desde + 1, actuales.length));
      return;
    }
    const lista = actuales.filter((elegido) => elegido.id !== id);
    lista.splice(hasta, 0, movido);
    fijarArchivos(lista);
    anunciar(textos.subida.movido(nombre, hasta + 1, lista.length));
  }

  async function procesar() {
    epoca.current += 1;
    controlador.current?.abort();
    const actual = new AbortController();
    controlador.current = actual;
    focoPendiente.current = "procesando";
    avisarRechazos([]);
    anunciar("");
    setEstado({ fase: "procesando", progreso: null, etapa: null });
    // El error puede señalar un archivo por su posición en esta lista.
    const elegidos = archivosActuales.current.map(({ archivo }) => archivo);
    const contexto: Contexto = {
      senal: actual.signal,
      avisarProgreso: (fraccion) => {
        setEstado((previo) =>
          previo.fase === "procesando"
            ? { ...previo, progreso: fraccion }
            : previo,
        );
      },
      // Solo la usan las de servidor.
      avisarEtapa: (etapa) => {
        setEstado((previo) =>
          previo.fase === "procesando" ? { ...previo, etapa } : previo,
        );
      },
    };
    try {
      const resultado = await ejecutarHerramienta(
        herramienta,
        elegidos,
        opciones,
        contexto,
      );
      if (actual.signal.aborted) {
        return;
      }
      focoPendiente.current = "listo";
      setEstado({
        fase: "listo",
        nombre: resultado.nombre,
        tamano: resultado.datos.size,
        url: URL.createObjectURL(resultado.datos),
        aviso: resultado.aviso ?? null,
        resultado,
      });
    } catch (error) {
      if (actual.signal.aborted) {
        return;
      }
      focoPendiente.current = "error";
      setEstado({
        fase: "error",
        mensaje: mensajeDeError(
          error,
          elegidos.map(({ name }) => name),
        ),
      });
    }
  }

  /** Para lo que esté en marcha (en el servidor, también lo borra) y vuelve a la elección con los mismos archivos. */
  function cancelar() {
    controlador.current?.abort();
    controlador.current = null;
    focoPendiente.current = "eligiendo";
    anunciar(textos.flujo.cancelado);
    setEstado(ELIGIENDO);
  }

  function empezarDeNuevo() {
    epoca.current += 1;
    controlador.current?.abort();
    controlador.current = null;
    focoPendiente.current = "eligiendo";
    fijarArchivos([]);
    avisarRechazos([]);
    anunciar("");
    setEstado(ELIGIENDO);
  }

  /*
   * «Procesando…» no va aquí: lo lee el lector de pantalla al recibir el foco.
   * Mientras se procesa, se anuncia cada cambio de etapa («En cola…»); al
   * terminar, el resultado y su aviso, si lo hay.
   */
  const estadoAnunciado =
    estado.fase === "procesando"
      ? estado.etapa === null
        ? ""
        : textos.flujo.etapas[estado.etapa]
      : estado.fase === "listo"
        ? estado.aviso === null
          ? textos.flujo.resultadoListo
          : `${textos.flujo.resultadoListo} ${textos.avisos[estado.aviso]}`
        : aviso.contenido;
  const claveEstado =
    estado.fase === "procesando"
      ? `etapa-${estado.etapa ?? "ninguna"}`
      : estado.fase === "listo"
        ? estado.fase
        : `aviso-${aviso.numero}`;
  const avisoMemoria =
    estado.fase === "eligiendo" && archivos.length > 0
      ? avisoDeMemoria(archivos)
      : null;

  return (
    <div>
      {/* Siempre montadas, para que el lector de pantalla anuncie los cambios. */}
      <p aria-live="polite" className="sr-only" role="status">
        <span key={claveEstado}>{estadoAnunciado}</span>
      </p>
      {/* Sin contenido no ocupa sitio, pero sigue en el árbol de accesibilidad. */}
      <div className="flex flex-col gap-4 not-empty:mb-6" role="alert">
        {rechazos.contenido.length > 0 ? (
          <div
            className="rounded-lg border border-error/40 bg-error-fondo p-4 text-error"
            key={`rechazos-${rechazos.numero}`}
          >
            <p className="font-semibold">{textos.subida.tituloRechazos}</p>
            <ul className="mt-1 list-disc ps-5">
              {rechazos.contenido.map((mensaje) => (
                <li className="break-words" key={mensaje}>
                  {mensaje}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {estado.fase === "error" ? (
          <div className="flex flex-col gap-1 rounded-lg border border-error/40 bg-error-fondo p-4 text-error">
            <h2 className="font-semibold text-lg">
              {textos.flujo.tituloError}
            </h2>
            <p className="break-words">{estado.mensaje}</p>
          </div>
        ) : null}
      </div>

      <div className="flex flex-col gap-6">
        {estado.fase === "eligiendo" ? (
          <>
            <ZonaSubida
              descripcion={textos.subida.limites(
                minimoArchivos,
                maximoArchivos,
                tamanoMaximo,
                ficha.limites.paginasMaximas,
                tamanoTotalMaximo,
              )}
              onArchivos={anadir}
              ref={campo}
              varios={maximoArchivos > 1}
            />
            {archivos.length === 0 ? null : ListaPropia === undefined ? (
              <ListaArchivos archivos={archivos} onQuitar={quitar} />
            ) : (
              // Mientras llega la lista propia (se carga aparte), la genérica.
              <Suspense
                fallback={
                  <ListaArchivos archivos={archivos} onQuitar={quitar} />
                }
              >
                <ListaPropia
                  archivos={archivos}
                  onMover={mover}
                  onQuitar={quitar}
                />
              </Suspense>
            )}
            {ControlesOpciones === undefined ? null : (
              <ControlesOpciones onCambio={setOpciones} valor={opciones} />
            )}
            {avisoMemoria === null ? null : (
              <p className="rounded-lg border border-aviso/40 bg-aviso-fondo p-4 text-aviso">
                {avisoMemoria}
              </p>
            )}
            <div>
              <button
                className="boton boton-principal w-full sm:w-auto"
                disabled={archivos.length < minimoArchivos}
                onClick={procesar}
                type="button"
              >
                {textos.flujo.procesar}
              </button>
            </div>
          </>
        ) : null}

        {estado.fase === "procesando" ? (
          <>
            <Progreso
              detalle={
                estado.etapa === null
                  ? undefined
                  : textos.flujo.etapas[estado.etapa]
              }
              fraccion={estado.progreso}
              ref={textoProcesando}
            />
            <div>
              <button
                className="boton boton-secundario w-full sm:w-auto"
                onClick={cancelar}
                type="button"
              >
                {textos.flujo.cancelar}
              </button>
            </div>
          </>
        ) : null}

        {estado.fase === "listo" ? (
          <section className="flex flex-col gap-4 rounded-lg border border-linea bg-superficie p-4 sm:p-5">
            <div className="flex flex-col gap-1">
              <h2
                className="font-semibold text-xl focus-visible:outline-none"
                ref={tituloResultado}
                tabIndex={-1}
              >
                {textos.flujo.tituloResultado}
              </h2>
              <p>{textos.flujo.resultadoListo}</p>
            </div>
            {estado.aviso === null ? null : (
              <p className="rounded-lg border border-linea bg-fondo p-3">
                {textos.avisos[estado.aviso]}
              </p>
            )}
            <p className="min-w-0">
              <span className="block break-words font-medium">
                {estado.nombre}
              </span>
              <span className="block text-acero text-sm tabular-nums">
                {formatearTamano(estado.tamano)}
              </span>
            </p>
            <div className="flex flex-col gap-3 sm:flex-row">
              <a
                className="boton boton-principal"
                download={estado.nombre}
                href={estado.url}
              >
                {textos.flujo.descargar}
              </a>
              <button
                className="boton boton-secundario"
                onClick={empezarDeNuevo}
                type="button"
              >
                {textos.flujo.empezarDeNuevo}
              </button>
            </div>
            {VistaResultado === undefined ? null : (
              // Se carga aparte; mientras llega, solo la descarga.
              <Suspense fallback={null}>
                <VistaResultado resultado={estado.resultado} />
              </Suspense>
            )}
          </section>
        ) : null}

        {estado.fase === "error" ? (
          <div>
            <button
              className="boton boton-secundario w-full sm:w-auto"
              onClick={empezarDeNuevo}
              ref={botonTrasError}
              type="button"
            >
              {textos.flujo.empezarDeNuevo}
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function mensajeDeRechazo(
  error: unknown,
  nombre: string,
  tamanoMaximo: string,
): string {
  if (error instanceof ErrorHerramienta) {
    if (error.codigo === "demasiado-grande") {
      return textos.subida.rechazos.demasiadoGrande(nombre, tamanoMaximo);
    }
    if (error.codigo === "no-es-pdf") {
      return textos.subida.rechazos.noEsPdf(nombre);
    }
  }
  return textos.subida.rechazos.ilegible(nombre);
}
