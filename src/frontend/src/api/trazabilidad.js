// Reutiliza el cliente autenticado y su renovación automática de sesión.
import client from "./client";

// Lista las últimas 10 tarjas registradas, para elegir cuál consultar.
export async function listarUltimasTarjas() {
  // Sin parámetros: la API fija el tope.
  const respuesta = await client.get("/trazabilidad/tarjas");
  // Devuelve las tarjas, la más reciente primero.
  return respuesta.data;
}

// Obtiene el recorrido completo de una tarja por su número (HU23).
export async function consultarTrazabilidad(numeroTarja) {
  // El número viaja en la ruta.
  const respuesta = await client.get(`/trazabilidad/tarjas/${numeroTarja}`);
  // Devuelve la recepción, sus procesos, sus kilos y su historial.
  return respuesta.data;
}
