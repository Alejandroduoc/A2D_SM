// Estado de la consulta y carga de los últimos procesos al abrir.
import { useEffect, useState } from "react";
// Traduce errores HTTP a mensajes legibles.
import { extraerMensajeError } from "../api/client";
// Consultas de solo lectura: el cálculo y la lista de procesos.
import { consultarRendimiento, listarProcesos } from "../api/procesos";
// Clases comunes de formularios, tablas y mensajes.
import {
  AYUDA,
  BOTON_EDITAR,
  BOTON_PRINCIPAL,
  CAMPO,
  CELDA,
  CELDA_AVISO,
  CONTENEDOR_TABLA,
  ENCABEZADO_TABLA,
  ETIQUETA,
  MENSAJE_ERROR,
  SUBTITULO,
  TARJETA,
} from "../components/catalogo";
// Presentación de cajas y kilos, y lectura de los folios escritos.
import { separarFolios, textoCajas, textoKilos } from "../components/procesamiento";

// Cantidad de procesos de la lista de últimos (pedido de Alejandro, 2026-12-01).
const ULTIMOS_PROCESOS = 10;

// Muestra una fecha YYYY-MM-DD como DD-MM-YYYY, sin pasar por zonas horarias.
function formatearFecha(valor) {
  // Separa las partes del texto.
  const [anio, mes, dia] = String(valor).split("-");
  // Las ordena como se leen en Chile.
  return `${dia}-${mes}-${anio}`;
}

// Etiqueta que distingue un resultado todavía abierto de uno definitivo.
function Situacion({ provisional }) {
  // Ámbar si la tarja sigue pendiente; gris si ya terminó.
  return provisional
    ? <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs text-amber-700">Provisional</span>
    : <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-xs text-slate-500">Definitivo</span>;
}

// Rendimiento y merma de las tarjas asociadas a uno o varios folios (HU19).
export default function Rendimiento() {
  // Folios escritos por el operador.
  const [texto, setTexto] = useState("");
  // Resultado de la última consulta.
  const [resultado, setResultado] = useState(null);
  // Estado de carga y error.
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState("");
  // Últimos procesos vigentes, para calcular sin escribir el folio.
  const [ultimos, setUltimos] = useState([]);
  // La lista se pide al abrir la pantalla.
  const [cargandoUltimos, setCargandoUltimos] = useState(true);
  // Error propio de la lista, para no tapar el del cálculo.
  const [errorUltimos, setErrorUltimos] = useState("");

  // Al abrir la pantalla trae los últimos procesos.
  useEffect(() => {
    // Descarta la respuesta si se cerró la pantalla.
    let vigente = true;
    // Encapsula la consulta asíncrona del efecto.
    async function cargar() {
      try {
        // La API los entrega del más reciente al más antiguo.
        const lista = await listarProcesos();
        // Un proceso anulado no cuenta en el cálculo: se dejan fuera antes de cortar en 10.
        if (vigente) setUltimos(lista.filter((proceso) => !proceso.anulado).slice(0, ULTIMOS_PROCESOS));
      } catch (errorRecibido) {
        // Muestra el error sobre la tabla.
        if (vigente) setErrorUltimos(extraerMensajeError(errorRecibido, "No se pudieron cargar los últimos procesos"));
      } finally {
        // Termina la carga.
        if (vigente) setCargandoUltimos(false);
      }
    }
    // Inicia la consulta.
    cargar();
    // Marca como obsoleta la respuesta anterior.
    return () => { vigente = false; };
  }, []);

  // Pide el cálculo al enviar el formulario.
  function consultar(evento) {
    // Evita la navegación nativa del formulario.
    evento.preventDefault();
    // Calcula con los folios escritos.
    consultarFolios(separarFolios(texto));
  }

  // Calcula con folios de la lista: los deja en el campo y pide el cálculo.
  function calcularDeLista(folios) {
    // El campo muestra qué folios se calcularon.
    setTexto(folios.join(" "));
    // Pide el cálculo.
    consultarFolios(folios);
    // El resultado aparece bajo el formulario: sube para que se vea.
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  // Pide el cálculo de una lista de folios.
  async function consultarFolios(folios) {
    // Sin folios no hay nada que consultar.
    if (folios.length === 0) {
      setError("Ingrese al menos un folio.");
      setResultado(null);
      return;
    }
    // Muestra la carga y limpia el error anterior.
    setCargando(true);
    setError("");
    try {
      // El cálculo se hace en la API, con los procesos vigentes (criterio 5).
      setResultado(await consultarRendimiento(folios));
    } catch (errorRecibido) {
      // Un resultado anterior no debe seguir a la vista junto al error.
      setResultado(null);
      setError(extraerMensajeError(errorRecibido, "No se pudo calcular el rendimiento"));
    } finally {
      // Libera el botón.
      setCargando(false);
    }
  }

  // Renderiza el encabezado, el formulario y el resultado.
  return (
    <div className="space-y-6">
      {/* Encabezado del módulo; el rótulo dorado ya no muestra la épica (2026-11-28). */}
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-[0.2em] text-ambar">Proceso</p>
        <h1 className="text-2xl font-bold text-frigorifico-900">Rendimiento y merma</h1>
        <p className="mt-2 text-sm text-slate-500">Ingrese uno o varios folios de proceso. El sistema busca sus tarjas de recepción y calcula su rendimiento y su merma.</p>
      </div>

      {/* Formulario de la consulta. */}
      <form onSubmit={consultar} className={TARJETA}>
        <label htmlFor="rendimiento-folios" className={ETIQUETA}>Folios de proceso</label>
        <input
          id="rendimiento-folios"
          type="text"
          autoFocus
          value={texto}
          onChange={(evento) => setTexto(evento.target.value)}
          aria-describedby="rendimiento-folios-ayuda"
          className={CAMPO}
        />
        <p id="rendimiento-folios-ayuda" className={AYUDA}>Por ejemplo: P12, P13 o P12 P13. Presione Enter para calcular.</p>
        <button type="submit" disabled={cargando} className={`mt-4 ${BOTON_PRINCIPAL}`}>{cargando ? "Calculando…" : "Calcular"}</button>
      </form>

      {/* Error de la consulta. */}
      {error && <p className={MENSAJE_ERROR} role="alert">{error}</p>}

      {/* Folios que no entran en el cálculo. */}
      {resultado?.folios_no_encontrados.length > 0 && (
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800" role="status">No existen: {resultado.folios_no_encontrados.join(", ")}.</p>
      )}
      {resultado?.folios_anulados.length > 0 && (
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800" role="status">Anulados, no cuentan en el cálculo: {resultado.folios_anulados.join(", ")}.</p>
      )}

      {/* Resultado por tarja de recepción. */}
      {resultado && (
        <div>
          <h2 className={`mb-1 ${SUBTITULO}`}>Tarjas de recepción asociadas</h2>
          <p className="mb-3 text-xs text-slate-500">Cuenta todos los procesos vigentes de cada tarja, también los de folios que no ingresó. Es provisional mientras la tarja tenga kilos pendientes.</p>
          {/* Tabla accesible; si no cabe, hace scroll dentro de su contenedor. */}
          <div role="region" aria-label="Rendimiento por tarja" tabIndex={0} className={CONTENEDOR_TABLA}>
            <table className="w-full text-sm">
              <caption className="sr-only">Kilos de entrada, kilos procesados, merma y rendimiento de cada tarja</caption>
              <thead className={ENCABEZADO_TABLA}>
                <tr>
                  <th scope="col" className={`${CELDA} text-right`}>Tarja</th>
                  <th scope="col" className={CELDA}>Productor</th>
                  <th scope="col" className={CELDA}>Fruta</th>
                  <th scope="col" className={CELDA}>Folios</th>
                  <th scope="col" className={`${CELDA} text-right`}>Entrada (kg)</th>
                  <th scope="col" className={`${CELDA} text-right`}>Procesados (kg)</th>
                  <th scope="col" className={`${CELDA} text-right`}>Merma (kg)</th>
                  <th scope="col" className={`${CELDA} text-right`}>Rendimiento</th>
                  <th scope="col" className={CELDA}>Situación</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {resultado.tarjas.length === 0 ? (
                  <tr><td colSpan={9} className={CELDA_AVISO}>Esos folios no tienen tarjas para calcular.</td></tr>
                ) : (
                  resultado.tarjas.map((tarja) => (
                    <tr key={tarja.tarja_id}>
                      <td className={`${CELDA} text-right font-medium text-slate-700`}>{tarja.numero_tarja}</td>
                      <td className={`${CELDA} text-slate-600`}>{tarja.productor_codigo} · {tarja.productor_razon_social}</td>
                      <td className={`${CELDA} text-slate-600`}>{tarja.especie} / {tarja.variedad} · {tarja.calidad}</td>
                      <td className={`${CELDA} text-slate-600`}>{tarja.folios.join(", ")}</td>
                      <td className={`${CELDA} whitespace-nowrap text-right text-slate-600`}>{textoKilos(tarja.kilos_entrada)}</td>
                      <td className={`${CELDA} whitespace-nowrap text-right text-slate-600`}>{textoKilos(tarja.kilos_procesados)}</td>
                      <td className={`${CELDA} whitespace-nowrap text-right text-slate-600`}>{textoKilos(tarja.merma)}</td>
                      <td className={`${CELDA} whitespace-nowrap text-right text-slate-600`}>{textoKilos(tarja.rendimiento)} %</td>
                      <td className={CELDA}><Situacion provisional={tarja.provisional} /></td>
                    </tr>
                  ))
                )}
              </tbody>
              {/* Total de las tarjas consultadas (criterio 3). */}
              {resultado.tarjas.length > 0 && (
                <tfoot className="border-t border-slate-200 bg-frigorifico-50 text-sm font-semibold text-frigorifico-900">
                  <tr>
                    <td className={CELDA} colSpan={4}>Total de {resultado.tarjas.length} {resultado.tarjas.length === 1 ? "tarja" : "tarjas"}</td>
                    <td className={`${CELDA} whitespace-nowrap text-right`}>{textoKilos(resultado.total.kilos_entrada)}</td>
                    <td className={`${CELDA} whitespace-nowrap text-right`}>{textoKilos(resultado.total.kilos_procesados)}</td>
                    <td className={`${CELDA} whitespace-nowrap text-right`}>{textoKilos(resultado.total.merma)}</td>
                    <td className={`${CELDA} whitespace-nowrap text-right`}>{textoKilos(resultado.total.rendimiento)} %</td>
                    <td className={CELDA}><Situacion provisional={resultado.total.provisional} /></td>
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        </div>
      )}

      {/* Últimos 10 procesos vigentes: desde aquí se calcula sin escribir el folio. */}
      <div>
        <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className={`mb-1 ${SUBTITULO}`}>Últimos 10 procesos</h2>
            <p className="text-xs text-slate-500">Los procesos registrados más recientes, sin los anulados.</p>
          </div>
          {/* Calcula el rendimiento de todas las tarjas de estos procesos; con uno solo basta Ver rendimiento. */}
          {ultimos.length > 1 && (
            <button type="button" onClick={() => calcularDeLista(ultimos.map((proceso) => proceso.folio))} disabled={cargando} className={BOTON_EDITAR}>
              Calcular los {ultimos.length}
            </button>
          )}
        </div>
        {/* Error de la lista. */}
        {errorUltimos && <p className={`mb-3 ${MENSAJE_ERROR}`} role="alert">{errorUltimos}</p>}
        <div role="region" aria-label="Últimos procesos" aria-busy={cargandoUltimos} tabIndex={0} className={CONTENEDOR_TABLA}>
          <table className="w-full text-sm">
            <caption className="sr-only">Últimos procesos vigentes, el más reciente primero</caption>
            <thead className={ENCABEZADO_TABLA}>
              <tr>
                <th scope="col" className={CELDA}>Folio</th>
                <th scope="col" className={CELDA}>Elaboración</th>
                <th scope="col" className={CELDA}>Embalaje</th>
                <th scope="col" className={`${CELDA} text-right`}>Cajas</th>
                <th scope="col" className={`${CELDA} text-right`}>Kilos</th>
                <th scope="col" className={CELDA}><span className="sr-only">Acciones</span></th>
              </tr>
            </thead>
            {/* Cargando y vacío ocupan una fila dentro de la tabla. */}
            <tbody className="divide-y divide-slate-100">
              {cargandoUltimos ? (
                <tr><td colSpan={6} className={CELDA_AVISO}>Cargando…</td></tr>
              ) : ultimos.length === 0 ? (
                <tr><td colSpan={6} className={CELDA_AVISO}>Sin procesos registrados todavía.</td></tr>
              ) : (
                ultimos.map((proceso) => (
                  <tr key={proceso.id} className="hover:bg-slate-50">
                    <td className={`${CELDA} font-medium text-slate-700`}>{proceso.folio}</td>
                    <td className={`whitespace-nowrap ${CELDA} text-slate-600`}>{formatearFecha(proceso.fecha_elaboracion)}</td>
                    <td className={`${CELDA} text-slate-600`}>{proceso.embalaje}</td>
                    <td className={`${CELDA} text-right text-slate-600`}>{textoCajas(proceso.cantidad_cajas)}</td>
                    <td className={`${CELDA} whitespace-nowrap text-right text-slate-600`}>{textoKilos(proceso.kilos_salida)}</td>
                    <td className={`${CELDA} text-right`}>
                      {/* Calcula solo las tarjas de este proceso. */}
                      <button
                        type="button"
                        onClick={() => calcularDeLista([proceso.folio])}
                        disabled={cargando}
                        aria-label={`Ver el rendimiento del proceso ${proceso.folio}`}
                        className={`whitespace-nowrap ${BOTON_EDITAR}`}
                      >
                        Ver rendimiento
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
