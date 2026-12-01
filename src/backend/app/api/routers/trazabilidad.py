"""Ruta de solo lectura de la trazabilidad de una tarja (HU23)."""

# Agrupa rutas, inyecta dependencias y responde errores HTTP.
from fastapi import APIRouter, Depends, HTTPException, status
# Anota la sesión que FastAPI entrega a cada solicitud.
from sqlalchemy.orm import Session

# Id en rango y autorización contra la base por lista exacta de roles.
from app.api.deps import IdRuta, require_roles
# Proporciona una sesión por petición.
from app.core.database import get_db
# Roles permitidos.
from app.models.usuario import RolUsuario
# Contratos de salida: la fila del listado de tarjas y el recorrido.
from app.schemas.tarja import TarjaResumenOut
from app.schemas.trazabilidad import TrazabilidadOut
# Consultas de solo lectura: el listado de tarjas y su tope de últimas.
from app.services.tarja import ULTIMOS_REGISTROS, listar_tarjas
from app.services.trazabilidad import trazabilidad_tarja


# main.py agrega el prefijo general /api/v1.
router = APIRouter(
    prefix="/trazabilidad",  # Ruta base del módulo.
    tags=["Trazabilidad"],  # Sección que muestra /docs.
    dependencies=[
        Depends(
            require_roles(
                RolUsuario.GERENCIA,  # Responde reclamos y consultas de productores (HU23).
                RolUsuario.ADMINISTRADOR,  # Accede a todos los módulos.
            )  # Finaliza la lista de roles.
        )  # Finaliza la dependencia.
    ],  # La dependencia protege la ruta.
)  # Finaliza la declaración del router.


# Últimas 10 tarjas registradas, también las anuladas, para elegir cuál consultar.
# Gerencia no accede a /tarjas (recepción), por eso la lista vive en este router.
@router.get("/tarjas", response_model=list[TarjaResumenOut])
def ultimas(db: Session = Depends(get_db)) -> list[dict]:
    # Reutiliza el listado de HU17, sin filtros y con el tope de últimas.
    return listar_tarjas(db, limite=ULTIMOS_REGISTROS)


# Recorrido de una tarja por su número (HU23). Solo GET: la consulta no modifica datos (criterio 3).
@router.get("/tarjas/{numero_tarja}", response_model=TrazabilidadOut)
def obtener(
    numero_tarja: IdRuta,  # Número en rango; si no, 422.
    db: Session = Depends(get_db),  # Sesión de la petición.
) -> dict:
    # Delega la consulta al servicio.
    recorrido = trazabilidad_tarja(db, numero_tarja)
    # Una tarja inexistente responde 404.
    if recorrido is None:
        # Corta la petición con el mensaje para el usuario.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No existe la tarja N° {numero_tarja}")
    # Devuelve el recorrido.
    return recorrido
