// Estado y efectos de la consulta.
import { useEffect, useState } from "react";
// Traduce errores HTTP a mensajes legibles.
import { extraerMensajeError } from "../api/client";
// Saldo de bandejas del productor y últimos ingresos.
import { saldoBandejasProductor, ultimosIngresosBandejas } from "../api/tarjas";
// Buscador compartido de productores (HU11).
import SelectorProductor from "../components/SelectorProductor";
// Clases comunes de formularios, tablas y mensajes.
import {
  AYUDA,
  CELDA,
  CELDA_AVISO,
  CONTENEDOR_TABLA,
  ENCABEZADO_TABLA,
  MENSAJE_ERROR,
  SUBTITULO,
  TARJETA,
} from "../components/catalogo";
// Semáforo del saldo, igual que el del legado.
import { situacionBandejas } from "../components/saldoBandejas";

// Muestra una fecha YYYY-MM-DD como DD-MM-YYYY, sin pasar por zonas horarias.
function formatearFecha(valor) {
  // Separa las partes del texto.
  const [anio, mes, dia] = String(valor).split("-");
  // Las ordena como se leen en Chile.
  return `${dia}-${mes}-${anio}`;
}

// Consulta del saldo de bandejas de un productor, por tipo de bandeja (HU15 criterio 3).
export default function Bandejas() {
  // Productor elegido.
  const [productor, setProductor] = useState(null);
  // Filas del saldo.
  const [saldos, setSaldos] = useState([]);
  // Estado de carga y error.
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState("");
  // Últimos 10 ingresos de bandejas (pedido de Alejandro, 2026-12-01).
  const [ingresos, setIngresos] = useState([]);
  // La lista se pide al abrir la pantalla.
  const [cargandoIngresos, setCargandoIngresos] = useState(true);
  // Error propio de la lista, para no tapar el del saldo.
  const [errorIngresos, setErrorIngresos] = useState("");

  // Consulta el saldo cada vez que cambia el productor.
  useEffect(() => {
    // Sin productor no hay nada que mostrar.
    if (!productor) {
      setSaldos([]);
      setError("");
      return undefined;
    }
    // Descarta la respuesta si el productor cambió mientras llegaba.
    let vigente = true;
    // Encapsula la consulta asíncrona del efecto.
    async function cargar() {
      // Muestra la fila de carga.
      setCargando(true);
      setError("");
      try {
        // Pide el saldo por tipo de bandeja.
        const lista = await saldoBandejasProductor(productor.id);
        // Guarda el resultado si sigue vigente.
        if (vigente) setSaldos(lista);
      } catch (errorRecibido) {
        // Muestra el error y deja la tabla vacía.
        if (vigente) {
          setSaldos([]);
          setError(extraerMensajeError(errorRecibido, "No se pudo consultar el saldo de bandejas"));
        }
      } finally {
        // Termina la carga.
        if (vigente) setCargando(false);
      }
    }
    // Inicia la consulta.
    cargar();
    // Marca como obsoleta la respuesta anterior.
    return () => { vigente = false; };
  }, [productor]);

  // Consulta los últimos ingresos al abrir y cada vez que cambia el productor.
  useEffect(() => {
    // Descarta la respuesta si el productor cambió mientras llegaba.
    let vigente = true;
    // Encapsula la consulta asíncrona del efecto.
    async function cargar() {
      // Muestra la fila de carga.
      setCargandoIngresos(true);
      setErrorIngresos("");
      try {
        // Sin productor trae los de todos; con productor, solo los suyos.
        const lista = await ultimosIngresosBandejas(productor?.id);
        // Guarda el resultado si sigue vigente.
        if (vigente) setIngresos(lista);
      } catch (errorRecibido) {
        // Muestra el error y deja la tabla vacía.
        if (vigente) {
          setIngresos([]);
          setErrorIngresos(extraerMensajeError(errorRecibido, "No se pudieron consultar los últimos ingresos"));
        }
      } finally {
        // Termina la carga.
        if (vigente) setCargandoIngresos(false);
      }
    }
    // Inicia la consulta.
    cargar();
    // Marca como obsoleta la respuesta anterior.
    return () => { vigente = false; };
  }, [productor]);

  // Renderiza el encabezado, el buscador, el saldo y los últimos ingresos.
  return (
    <div className="space-y-6">
      {/* Encabezado del módulo; el rótulo dorado ya no muestra la épica (2026-11-28). */}
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-[0.2em] text-ambar">Recepción</p>
        <h1 className="text-2xl font-bold text-frigorifico-900">Bandejas</h1>
        <p className="mt-2 text-sm text-slate-500">Consulte cuántas bandejas tiene cada productor, por tipo de bandeja.</p>
      </div>

      {/* Productor, por código, RUT o razón social; Enter elige el primero. */}
      <div className={TARJETA}>
        <SelectorProductor id="bandejas-productor" valor={productor} onChange={setProductor} elegirPrimeroConEnter />
      </div>

      {/* Error de la consulta. */}
      {error && <p className={MENSAJE_ERROR} role="alert">{error}</p>}

      {/* El saldo se muestra al elegir un productor. */}
      {productor && (
        <div>
          <h2 className={`mb-3 ${SUBTITULO}`}>Saldo por tipo de bandeja</h2>
          {/* Tabla accesible; si no cabe, hace scroll dentro de su contenedor. */}
          <div role="region" aria-label="Saldo de bandejas" aria-busy={cargando} tabIndex={0} className={CONTENEDOR_TABLA}>
            <table className="w-full text-sm">
              <caption className="sr-only">Saldo de bandejas del productor elegido</caption>
              {/* Encabezados. */}
              <thead className={ENCABEZADO_TABLA}>
                <tr>
                  <th scope="col" className={CELDA}>Tipo de bandeja</th>
                  <th scope="col" className={`${CELDA} text-right`}>Entradas</th>
                  <th scope="col" className={`${CELDA} text-right`}>Salidas</th>
                  <th scope="col" className={`${CELDA} text-right`}>Saldo</th>
                  <th scope="col" className={CELDA}>Situación</th>
                </tr>
              </thead>
              {/* Cargando y vacío ocupan una fila dentro de la tabla. */}
              <tbody className="divide-y divide-slate-100">
                {cargando ? (
                  <tr><td colSpan={5} className={CELDA_AVISO}>Cargando…</td></tr>
                ) : saldos.length === 0 ? (
                  <tr><td colSpan={5} className={CELDA_AVISO}>Este productor no tiene movimientos de bandejas.</td></tr>
                ) : (
                  saldos.map((fila) => {
                    // Texto y color del semáforo.
                    const situacion = situacionBandejas(fila.saldo);
                    return (
                      <tr key={fila.tipo_bandeja_id} className="hover:bg-slate-50">
                        <td className={`${CELDA} text-slate-600`}>{fila.tipo_bandeja}</td>
                        <td className={`${CELDA} text-right text-slate-600`}>{fila.entradas}</td>
                        <td className={`${CELDA} text-right text-slate-600`}>{fila.salidas}</td>
                        <td className={`${CELDA} text-right font-medium text-slate-700`}>{fila.saldo}</td>
                        <td className={CELDA}><span className={`whitespace-nowrap ${situacion.clase}`}>{situacion.texto}</span></td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
          {/* Aclara por qué las salidas están en cero (HU15 criterio 4). */}
          <p className={AYUDA}>Por ahora solo se registran entradas: las devoluciones al productor llegarán con la guía. Las tarjas anuladas no suman.</p>
        </div>
      )}

      {/* Últimos 10 ingresos: de todos al abrir, o del productor elegido. */}
      <div>
        <h2 className={`mb-1 ${SUBTITULO}`}>{productor ? "Últimos 10 ingresos del productor" : "Últimos 10 ingresos"}</h2>
        <p className="mb-3 text-xs text-slate-500">Cada tarja recibida suma una entrada de bandejas. Las tarjas anuladas no aparecen.</p>
        {/* Error de la lista. */}
        {errorIngresos && <p className={`mb-3 ${MENSAJE_ERROR}`} role="alert">{errorIngresos}</p>}
        {/* Tabla accesible; si no cabe, hace scroll dentro de su contenedor. */}
        <div role="region" aria-label="Últimos ingresos de bandejas" aria-busy={cargandoIngresos} tabIndex={0} className={CONTENEDOR_TABLA}>
          <table className="w-full text-sm">
            <caption className="sr-only">Últimas entradas de bandejas, la más reciente primero</caption>
            {/* Encabezados. */}
            <thead className={ENCABEZADO_TABLA}>
              <tr>
                <th scope="col" className={`${CELDA} text-right`}>Tarja</th>
                <th scope="col" className={CELDA}>Recepción</th>
                <th scope="col" className={CELDA}>Productor</th>
                <th scope="col" className={CELDA}>Tipo de bandeja</th>
                <th scope="col" className={`${CELDA} text-right`}>Bandejas</th>
              </tr>
            </thead>
            {/* Cargando y vacío ocupan una fila dentro de la tabla. */}
            <tbody className="divide-y divide-slate-100">
              {cargandoIngresos ? (
                <tr><td colSpan={5} className={CELDA_AVISO}>Cargando…</td></tr>
              ) : ingresos.length === 0 ? (
                <tr><td colSpan={5} className={CELDA_AVISO}>Sin ingresos de bandejas todavía.</td></tr>
              ) : (
                ingresos.map((ingreso) => (
                  <tr key={ingreso.id} className="hover:bg-slate-50">
                    <td className={`${CELDA} text-right font-medium text-slate-700`}>{ingreso.numero_tarja}</td>
                    <td className={`whitespace-nowrap ${CELDA} text-slate-600`}>{formatearFecha(ingreso.fecha_recepcion)}</td>
                    <td className={`${CELDA} text-slate-600`}>{ingreso.productor_codigo} · {ingreso.productor_razon_social}</td>
                    <td className={`${CELDA} text-slate-600`}>{ingreso.tipo_bandeja}</td>
                    <td className={`${CELDA} text-right text-slate-600`}>{ingreso.cantidad}</td>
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
