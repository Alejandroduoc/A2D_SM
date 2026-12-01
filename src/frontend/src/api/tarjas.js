// Reutiliza el cliente autenticado y su renovación automática de sesión.
import client from "./client";

// Registra una tarja con los datos que el operador ingresó en recepción.
export async function registrarTarja(datos) {
  // El backend asigna número, tara, kilos netos, estado, usuario y fecha UTC.
  const respuesta = await client.post("/tarjas", datos);
  // Devuelve la tarja completa para mostrar su número y kilos confirmados.
  return respuesta.data;
}

// Corrige una tarja recepcionada con el motivo obligatorio de HU20.
export async function editarTarja(id, datos) {
  // El identificador permanece en la ruta y los datos corregibles en el cuerpo.
  const respuesta = await client.put(`/tarjas/${id}`, datos);
  // Devuelve el detalle confirmado por el backend.
  return respuesta.data;
}

// Lista las tarjas según los filtros (HU17); los filtros sin valor no se envían.
export async function listarTarjas(filtros) {
  // Axios omite los parámetros undefined.
  const respuesta = await client.get("/tarjas", { params: filtros });
  // Devuelve las filas del listado.
  return respuesta.data;
}

// Obtiene el detalle completo de una tarja (HU17).
export async function obtenerTarja(id) {
  // El id viaja en la ruta.
  const respuesta = await client.get(`/tarjas/${id}`);
  // Devuelve los datos, los nombres de los catálogos y los kilos.
  return respuesta.data;
}

// Registra una impresión o reimpresión; devuelve la tarja actualizada (HU16).
export async function registrarImpresion(id) {
  // Sin cuerpo: el servidor suma el contador y audita.
  const respuesta = await client.post(`/tarjas/${id}/imprimir`);
  // Devuelve los datos que muestra la hoja.
  return respuesta.data;
}

// Consulta el saldo de bandejas del productor, por tipo de bandeja (HU15).
export async function saldoBandejasProductor(productorId) {
  // El identificador viaja como query param validado por FastAPI.
  const respuesta = await client.get("/tarjas/saldo-bandejas", {
    params: { productor_id: productorId },
  });
  // Devuelve una fila por tipo de bandeja con movimientos.
  return respuesta.data;
}

// Consulta los últimos 10 ingresos de bandejas; con productor, solo los suyos.
export async function ultimosIngresosBandejas(productorId) {
  // Axios omite el parámetro si no hay productor elegido.
  const respuesta = await client.get("/tarjas/ultimos-ingresos-bandejas", {
    params: { productor_id: productorId },
  });
  // Devuelve una fila por ingreso, el más reciente primero.
  return respuesta.data;
}

// Anula una tarja, solo el administrador (HU24); devuelve la tarja actualizada.
export async function anularTarja(id) {
  // Sin cuerpo: no se exige motivo y el servidor audita.
  const respuesta = await client.post(`/tarjas/${id}/anular`);
  // Devuelve la tarja anulada.
  return respuesta.data;
}

// Consulta los acumulados sin procesar del productor seleccionado.
export async function pendientesProductor(productorId) {
  // El identificador viaja como query param validado por FastAPI.
  const respuesta = await client.get("/tarjas/pendientes", {
    params: { productor_id: productorId },
  });
  // Devuelve productor_id, cantidad de tarjas y suma de kilos.
  return respuesta.data;
}
