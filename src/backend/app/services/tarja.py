"""Reglas de negocio de las tarjas de recepción (HU12, HU13 y HU14)."""

# Filtros por fecha de recepción y momento de cada impresión.
from datetime import date, datetime, timezone
# Pesos exactos y redondeo bancario.
from decimal import ROUND_HALF_EVEN, Decimal

# Consultas agregadas, sumas condicionales y acceso directo a la secuencia de SQL Server.
from sqlalchemy import BigInteger, case, cast, func, select, text
# Sesión compartida por la tarja, el movimiento y sus auditorías.
from sqlalchemy.orm import Session

# Acción que se registra en la auditoría.
from app.models.auditoria import AccionAuditoria
# Catálogos y entidades que deben existir y estar activos al registrar.
from app.models.calidad import Calidad
from app.models.especie import Especie
from app.models.movimiento_bandeja import MovimientoBandeja, TipoMovimientoBandeja
# Procesos de E4: de ellos salen los kilos ya usados de cada tarja.
from app.models.proceso import Proceso, ProcesoTarja
from app.models.productor import Productor
from app.models.sistema_productivo import SistemaProductivo
from app.models.tarja import EstadoTarja, Tarja
from app.models.tipo_bandeja import TipoBandeja
from app.models.usuario import Usuario
from app.models.variedad import Variedad
# Entrada ya validada por Pydantic y zona horaria de la planta.
from app.schemas.tarja import ZONA_CHILE, TarjaCreate, TarjaUpdate
# Captura estados y prepara eventos dentro de la misma transacción.
from app.services.auditoria import instantanea, registrar_auditoria


# Tope de filas del listado: una búsqueda sin filtros no devuelve toda la tabla.
MAXIMO_TARJAS_LISTADO = 200
# Filas de las listas de "últimos" de Bandejas y Trazabilidad (pedido de Alejandro, 2026-12-01).
ULTIMOS_REGISTROS = 10


# El router traduce este error a HTTP 400.
class CatalogoNoValidoError(Exception):
    """El productor o un catálogo elegido no existe o está inactivo."""


# El router traduce este error a HTTP 400.
class KilosNetosNoValidosError(Exception):
    """Los kilos netos calculados son cero o negativos (HU14 criterio 2)."""


# El router traduce este error a HTTP 404.
class TarjaNoEncontradaError(Exception):
    """La tarja pedida no existe."""


# El router traduce este error a HTTP 409.
class TarjaAnuladaError(Exception):
    """Una tarja anulada no se imprime: no debe identificar fruta en la planta."""


# El router traduce este error a HTTP 409.
class TarjaNoAnulableError(Exception):
    """La tarja ya está anulada o tiene kilos en procesos (HU24 criterio 2)."""


# El router traduce este error a HTTP 409.
class TarjaNoEditableError(Exception):
    """La tarja está anulada o ya tiene kilos comprometidos en procesos."""


# El router traduce este error a HTTP 400 (HU20 criterio 7).
class SinCambiosError(Exception):
    """La corrección no cambia ningún dato de la tarja."""


# El router traduce este error a HTTP 400.
class FechaRecepcionNoValidaError(Exception):
    """La fecha de recepción corregida queda después del día en que se registró la tarja."""


# Calcula los kilos netos de una tarja (HU14 criterio 1).
def calcular_kilos_netos(kilos_brutos: Decimal, cantidad: int, tara: Decimal, pallet: Decimal) -> int:
    """Neto = brutos − bandejas × tara − pallet, redondeado a entero.

    El redondeo es bancario (ROUND_HALF_EVEN), igual que CInt en Form4.vb del
    legado: 2,5 queda en 2 y 3,5 sube a 4. Es una función pura: no valida que
    el resultado sea positivo; eso lo decide registrar_tarja.
    """
    # Todo en Decimal para no perder precisión con float.
    neto = kilos_brutos - cantidad * tara - pallet
    # Redondea a entero con el criterio del legado y lo entrega como int.
    return int(neto.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


# Exige que una entidad exista y permanezca habilitada para recepción.
def _obtener_activo(db: Session, modelo: type, identidad: int, nombre: str):
    # get usa la clave primaria y evita consultas adicionales si ya está cargada.
    entidad = db.get(modelo, identidad)
    # La API no confía en que el frontend ofrezca solamente opciones activas.
    if entidad is None or not entidad.activo:
        # El mensaje nombra el dato para que el operador sepa cuál corregir.
        raise CatalogoNoValidoError(f"{nombre} no existe o está inactivo")
    # Entrega la entidad para que el llamador pueda leer sus datos.
    return entidad


# Registra tarja, entrada de bandejas y dos auditorías como una sola operación.
def registrar_tarja(db: Session, datos: TarjaCreate, usuario: Usuario) -> Tarja:
    # Protege toda la escritura hasta el único commit.
    try:
        # Valida nuevamente las referencias recibidas, incluida su vigencia.
        _obtener_activo(db, Productor, datos.productor_id, "El productor")
        _obtener_activo(db, SistemaProductivo, datos.sistema_productivo_id, "El sistema productivo")
        _obtener_activo(db, Variedad, datos.variedad_id, "La variedad")
        _obtener_activo(db, Calidad, datos.calidad_id, "La calidad")
        # La bandeja se conserva porque de ella sale la tara.
        bandeja = _obtener_activo(db, TipoBandeja, datos.tipo_bandeja_id, "El tipo de bandeja")

        # Copia la tara vigente para conservar el cálculo histórico de la tarja.
        tara = bandeja.peso_tara_kg
        # Calcula los kilos netos con los datos validados.
        kilos_netos = calcular_kilos_netos(
            datos.kilos_brutos,  # Peso de balanza.
            datos.cantidad_bandejas,  # Cantidad de bandejas.
            tara,  # Tara copiada del catálogo.
            datos.peso_pallet_kg,  # Peso del pallet.
        )  # Finaliza el cálculo.
        # HU14 criterio 2: el neto no puede ser negativo ni cero.
        if kilos_netos <= 0:
            # Avisa antes de consumir un número de la secuencia.
            raise KilosNetosNoValidosError(
                "Los kilos netos deben ser mayores que cero; revise la balanza, "
                "las bandejas y el pallet"
            )  # Finaliza el error.

        # La secuencia entrega números únicos aun entre transacciones concurrentes.
        numero_tarja = db.scalar(text("SELECT NEXT VALUE FOR seq_numero_tarja"))
        # Prepara la tarja con los datos del operador y los que pone el sistema.
        nueva = Tarja(
            numero_tarja=numero_tarja,  # Número asignado por la secuencia.
            productor_id=datos.productor_id,  # Productor elegido.
            usuario_id=usuario.id,  # Usuario autenticado, nunca del JSON.
            sistema_productivo_id=datos.sistema_productivo_id,  # Sistema productivo elegido.
            variedad_id=datos.variedad_id,  # Variedad elegida.
            calidad_id=datos.calidad_id,  # Calidad elegida.
            tipo_bandeja_id=datos.tipo_bandeja_id,  # Tipo de bandeja elegido.
            cantidad_bandejas=datos.cantidad_bandejas,  # Cantidad de bandejas.
            tara_kg=tara,  # Copia de la tara (HU14 criterio 4).
            peso_pallet_kg=datos.peso_pallet_kg,  # Peso del pallet.
            kilos_brutos=datos.kilos_brutos,  # Peso de balanza.
            kilos_netos=kilos_netos,  # Resultado del cálculo.
            porcentaje_calidad=datos.porcentaje_calidad,  # Calidad visual (decisión B).
            fecha_recepcion=datos.fecha_recepcion,  # Día de llegada (decisión C).
            estado=EstadoTarja.RECEPCIONADA,  # Toda tarja nueva parte recepcionada.
        )  # Finaliza la tarja.
        # Agrega la tarja a la transacción.
        db.add(nueva)
        # Materializa la identidad antes de vincular el movimiento.
        db.flush()

        # Prepara la entrada de bandejas que genera la tarja.
        movimiento = MovimientoBandeja(
            productor_id=datos.productor_id,  # Productor cuyo saldo aumenta.
            tipo_bandeja_id=datos.tipo_bandeja_id,  # Tipo de bandeja recibido.
            tarja_id=nueva.id,  # Tarja de origen.
            tipo=TipoMovimientoBandeja.ENTRADA,  # En el PMV solo hay entradas.
            cantidad=datos.cantidad_bandejas,  # Misma cantidad de la tarja.
        )  # Finaliza el movimiento.
        # Agrega el movimiento a la misma transacción.
        db.add(movimiento)
        # Materializa su identidad antes de auditarlo.
        db.flush()

        # Audita la tarja dentro de la transacción de las filas de negocio.
        registrar_auditoria(
            db,  # Comparte la sesión que contiene la tarja.
            usuario.id,  # Responsable autenticado.
            "tarjas",  # Tabla afectada.
            nueva.id,  # Registro afectado.
            AccionAuditoria.INSERT,  # Alta de la tarja.
            despues=instantanea(nueva),  # Estado completo registrado.
        )  # Finaliza el evento de la tarja.
        # Audita el movimiento en la misma transacción.
        registrar_auditoria(
            db,  # Comparte la sesión que contiene el movimiento.
            usuario.id,  # Responsable autenticado.
            "movimientos_bandeja",  # Tabla afectada.
            movimiento.id,  # Registro afectado.
            AccionAuditoria.INSERT,  # Alta del movimiento.
            despues=instantanea(movimiento),  # Estado completo registrado.
        )  # Finaliza el evento del movimiento.
        # Confirma tarja, movimiento y auditorías una sola vez.
        db.commit()
    # Cualquier validación o fallo de escritura termina aquí.
    except Exception:
        # Revierte la operación completa: no queda nada a medias (HU12 criterio 2).
        db.rollback()
        # Deja que el router decida la respuesta.
        raise

    # Recarga después del commit los valores confirmados.
    db.refresh(nueva)
    # Entrega la tarja al router.
    return nueva


# Resume las tarjas que todavía no terminan su procesamiento.
def pendientes_productor(db: Session, productor_id: int) -> tuple[int, Decimal]:
    # Cuenta las tarjas y suma sus kilos netos; sin tarjas, la suma es 0 y no NULL.
    consulta = select(
        func.count(Tarja.id),  # Cantidad de tarjas.
        func.coalesce(func.sum(cast(Tarja.kilos_netos, BigInteger)), 0),  # Suma en BIGINT para no desbordar INT.
    ).where(
        Tarja.productor_id == productor_id,  # Solo el productor elegido.
        Tarja.estado.in_((EstadoTarja.RECEPCIONADA, EstadoTarja.PARCIAL)),  # Sin terminar ni anular.
    )  # Finaliza la consulta.
    # Una consulta agregada siempre devuelve una fila.
    cantidad, kilos = db.execute(consulta).one()
    # Suma lo que ya salió de esas mismas tarjas, en procesos no anulados.
    procesados = db.scalar(
        select(func.coalesce(func.sum(ProcesoTarja.kilos_procesados), 0))  # Sin procesos, 0.
        .join(Proceso, ProcesoTarja.proceso_id == Proceso.id)  # Une con la cabecera.
        .join(Tarja, ProcesoTarja.tarja_id == Tarja.id)  # Une con la tarja.
        .where(
            Tarja.productor_id == productor_id,  # Solo el productor elegido.
            Tarja.estado.in_((EstadoTarja.RECEPCIONADA, EstadoTarja.PARCIAL)),  # Las mismas tarjas.
            Proceso.anulado == False,  # noqa: E712  Un proceso anulado deja de contar.
        )  # Finaliza los filtros.
    )  # Finaliza la suma.
    # Entrega la cantidad y lo que falta procesar, con dos decimales.
    return int(cantidad), (Decimal(kilos) - Decimal(procesados)).quantize(Decimal("0.01"))


# Calcula el saldo de bandejas de un productor, por tipo de bandeja (HU15 criterio 3).
def saldo_bandejas_productor(db: Session, productor_id: int) -> list[dict]:
    # No se guarda: se calcula con los movimientos, igual que el legado (Form4.vb).
    entradas = func.sum(cast(case((MovimientoBandeja.tipo == TipoMovimientoBandeja.ENTRADA, MovimientoBandeja.cantidad), else_=0), BigInteger))
    # Las salidas llegan con la guía; se restan para que la regla no cambie entonces (criterio 5).
    salidas = func.sum(cast(case((MovimientoBandeja.tipo == TipoMovimientoBandeja.SALIDA, MovimientoBandeja.cantidad), else_=0), BigInteger))
    # Una fila por tipo de bandeja con movimientos.
    consulta = (
        select(
            MovimientoBandeja.tipo_bandeja_id,  # Tipo de bandeja.
            TipoBandeja.nombre.label("tipo_bandeja"),  # Se muestra aunque el tipo esté desactivado.
            entradas.label("entradas"),  # Bandejas recibidas.
            salidas.label("salidas"),  # Bandejas devueltas.
        )  # Finaliza las columnas.
        .join(TipoBandeja, MovimientoBandeja.tipo_bandeja_id == TipoBandeja.id)  # Trae el nombre.
        .where(
            MovimientoBandeja.productor_id == productor_id,  # Solo el productor pedido.
            MovimientoBandeja.anulado == False,  # noqa: E712  Una tarja anulada deja de sumar (criterio 1).
        )  # Finaliza los filtros.
        .group_by(MovimientoBandeja.tipo_bandeja_id, TipoBandeja.nombre)  # Agrupa por tipo.
        .order_by(TipoBandeja.nombre)  # Orden alfabético para la tabla.
    )  # Finaliza la consulta.
    # El saldo no se limita: puede quedar negativo cuando exista la guía (criterio 5).
    return [
        {
            "tipo_bandeja_id": fila.tipo_bandeja_id,  # Tipo de bandeja.
            "tipo_bandeja": fila.tipo_bandeja,  # Nombre.
            "entradas": int(fila.entradas),  # Bandejas recibidas.
            "salidas": int(fila.salidas),  # Bandejas devueltas.
            "saldo": int(fila.entradas) - int(fila.salidas),  # Diferencia.
        }  # Finaliza la fila.
        for fila in db.execute(consulta).all()
    ]


# Últimos ingresos de bandejas, de todos los productores o de uno (pedido de Alejandro, 2026-12-01).
def ultimos_ingresos_bandejas(db: Session, productor_id: int | None = None) -> list[dict]:
    # Cada ingreso es la entrada de bandejas de una tarja, con los datos que la identifican.
    consulta = (
        select(
            MovimientoBandeja.id,  # Identifica la fila.
            MovimientoBandeja.cantidad,  # Bandejas que entraron.
            MovimientoBandeja.fecha_hora,  # Momento del registro, en UTC.
            Tarja.numero_tarja,  # Tarja que trajo las bandejas.
            Tarja.fecha_recepcion,  # Día en que llegó la fruta.
            Productor.codigo.label("productor_codigo"),  # Código del productor.
            Productor.razon_social.label("productor_razon_social"),  # Nombre del productor.
            TipoBandeja.nombre.label("tipo_bandeja"),  # Se muestra aunque el tipo esté desactivado.
        )  # Finaliza las columnas.
        .join(Tarja, MovimientoBandeja.tarja_id == Tarja.id)  # Toda entrada viene de una tarja.
        .join(Productor, MovimientoBandeja.productor_id == Productor.id)  # Dueño de las bandejas.
        .join(TipoBandeja, MovimientoBandeja.tipo_bandeja_id == TipoBandeja.id)  # Nombre del tipo.
        .where(
            MovimientoBandeja.tipo == TipoMovimientoBandeja.ENTRADA,  # Solo ingresos.
            MovimientoBandeja.anulado == False,  # noqa: E712  Igual que el saldo: lo anulado no cuenta.
        )  # Finaliza los filtros.
    )  # Finaliza la consulta.
    # Con productor elegido, solo sus ingresos.
    if productor_id is not None:
        consulta = consulta.where(MovimientoBandeja.productor_id == productor_id)
    # Los más recientes primero: el id sigue el orden de registro.
    consulta = consulta.order_by(MovimientoBandeja.id.desc()).limit(ULTIMOS_REGISTROS)
    # Devuelve cada fila lista para el schema.
    return [dict(fila._mapping) for fila in db.execute(consulta).all()]


# Consulta común del listado y del detalle: la tarja con los nombres de sus catálogos.
def consulta_con_nombres():
    # Las etiquetas coinciden con los campos de los schemas de salida.
    return (
        select(
            Tarja,  # Todas las columnas de la tarja.
            Productor.codigo.label("productor_codigo"),  # Código del productor.
            Productor.rut.label("productor_rut"),  # RUT del productor.
            Productor.razon_social.label("productor_razon_social"),  # Nombre del productor.
            SistemaProductivo.nombre.label("sistema_productivo"),  # Nombre del sistema productivo.
            Variedad.especie_id.label("especie_id"),  # Id de la especie, aunque esté inactiva (HU20).
            Especie.nombre.label("especie"),  # Nombre de la especie.
            Variedad.nombre.label("variedad"),  # Nombre de la variedad.
            Calidad.nombre.label("calidad"),  # Nombre de la calidad.
            TipoBandeja.nombre.label("tipo_bandeja"),  # Nombre del tipo de bandeja.
            Usuario.nombre_completo.label("registrada_por"),  # Solo el nombre: nunca credenciales.
        )  # Finaliza las columnas.
        .join(Productor, Tarja.productor_id == Productor.id)  # Toda tarja tiene productor.
        .join(SistemaProductivo, Tarja.sistema_productivo_id == SistemaProductivo.id)  # Y sistema productivo.
        .join(Variedad, Tarja.variedad_id == Variedad.id)  # Y variedad.
        .join(Especie, Variedad.especie_id == Especie.id)  # La especie se obtiene de la variedad.
        .join(Calidad, Tarja.calidad_id == Calidad.id)  # Y calidad.
        .join(TipoBandeja, Tarja.tipo_bandeja_id == TipoBandeja.id)  # Y tipo de bandeja.
        .join(Usuario, Tarja.usuario_id == Usuario.id)  # Y usuario que la registró.
    )  # Un catálogo desactivado se sigue mostrando: los joins no filtran por activo.


# Convierte una fila de la consulta en los datos que esperan los schemas.
def datos_de_fila(fila) -> dict:
    # Separa la tarja de los nombres.
    datos = dict(fila._mapping)
    tarja = datos.pop("Tarja")
    # Une las columnas de la tarja con los nombres; el estado viaja como texto.
    return {**instantanea(tarja), **datos, "estado": tarja.estado.value}


# Suma los kilos de una tarja en sus procesos no anulados (HU18 criterio 4).
def kilos_procesados_de_tarja(db: Session, tarja_id: int) -> Decimal:
    # Sin procesos la suma es NULL: coalesce la deja en 0.
    suma = db.scalar(
        select(func.coalesce(func.sum(ProcesoTarja.kilos_procesados), 0))  # Suma de sus kilos.
        .join(Proceso, ProcesoTarja.proceso_id == Proceso.id)  # Une con la cabecera.
        .where(
            ProcesoTarja.tarja_id == tarja_id,  # Solo esta tarja.
            Proceso.anulado == False,  # noqa: E712  Un proceso anulado deja de contar.
        )  # Finaliza los filtros.
    )  # Finaliza la suma.
    # Siempre con dos decimales.
    return Decimal(suma).quantize(Decimal("0.01"))


# Calcula los kilos procesados y pendientes de una tarja (HU17 criterio 2).
def kilos_de_tarja(db: Session, tarja: Tarja) -> tuple[Decimal, Decimal]:
    # Suma sus procesos no anulados.
    procesados = kilos_procesados_de_tarja(db, tarja.id)
    # Una tarja anulada o terminada ya no tiene kilos por procesar.
    if tarja.estado in (EstadoTarja.ANULADA, EstadoTarja.PROCESADA):
        return procesados, Decimal("0")
    # Los demás estados conservan la diferencia.
    return procesados, Decimal(tarja.kilos_netos) - procesados


# Lista las tarjas que cumplen todos los filtros recibidos (HU17 criterio 1).
def listar_tarjas(
    db: Session,  # Sesión de la petición.
    numero_tarja: int | None = None,  # Número exacto.
    productor_id: int | None = None,  # Productor elegido.
    desde: date | None = None,  # Primer día de recepción, incluido.
    hasta: date | None = None,  # Último día de recepción, incluido.
    estado: EstadoTarja | None = None,  # Estado de la tarja.
    limite: int = MAXIMO_TARJAS_LISTADO,  # Máximo de filas; Trazabilidad pide solo las últimas.
) -> list[dict]:
    # Parte de la consulta con los nombres de los catálogos.
    consulta = consulta_con_nombres()
    # Cada filtro se agrega solo si llegó.
    if numero_tarja is not None:
        consulta = consulta.where(Tarja.numero_tarja == numero_tarja)
    if productor_id is not None:
        consulta = consulta.where(Tarja.productor_id == productor_id)
    if desde is not None:
        consulta = consulta.where(Tarja.fecha_recepcion >= desde)
    if hasta is not None:
        consulta = consulta.where(Tarja.fecha_recepcion <= hasta)
    if estado is not None:
        consulta = consulta.where(Tarja.estado == estado)
    # Las más recientes primero, con un máximo de filas.
    consulta = consulta.order_by(Tarja.numero_tarja.desc()).limit(min(limite, MAXIMO_TARJAS_LISTADO))
    # Devuelve cada fila lista para el schema.
    return [datos_de_fila(fila) for fila in db.execute(consulta).all()]


# Obtiene el detalle completo de una tarja sin modificarla (HU17 criterio 2).
def obtener_tarja(db: Session, tarja_id: int) -> dict | None:
    # Busca la tarja con los nombres de sus catálogos.
    fila = db.execute(consulta_con_nombres().where(Tarja.id == tarja_id)).first()
    # Devuelve None si no existe; el router resuelve el 404.
    if fila is None:
        return None
    # Calcula los kilos a partir de la tarja.
    procesados, pendientes = kilos_de_tarja(db, fila.Tarja)
    # Agrega los kilos a los demás datos.
    return {**datos_de_fila(fila), "kilos_procesados": procesados, "kilos_pendientes": pendientes}


# Corrige una tarja sin modificar su número, su fecha de registro ni su responsable original (HU20).
# La tara se conserva si el tipo de bandeja no cambia; si cambia, se copia la del tipo nuevo.
def editar_tarja(db: Session, tarja_id: int, datos: TarjaUpdate, usuario: Usuario) -> dict:
    # Protege tarja, saldo de bandejas y auditorías hasta el único commit.
    try:
        # Bloquea la tarja para no mezclar una corrección con una operación concurrente.
        tarja = db.execute(
            select(Tarja)
            .where(Tarja.id == tarja_id)
            .with_hint(Tarja, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql")
            .execution_options(populate_existing=True)
        ).scalars().first()
        # Una identidad inexistente no puede corregirse.
        if tarja is None:
            raise TarjaNoEncontradaError("Tarja no encontrada")
        # Una anulación es histórica y nunca se edita.
        if tarja.estado == EstadoTarja.ANULADA:
            raise TarjaNoEditableError("No se puede corregir una tarja anulada")
        # La recepción solo es corregible antes de que sus kilos entren a procesamiento.
        if tarja.estado != EstadoTarja.RECEPCIONADA or kilos_procesados_de_tarja(db, tarja.id) > 0:
            raise TarjaNoEditableError("No se puede corregir una tarja con kilos en procesos")
        # Una merma rebajada también consume sus kilos aunque conserve otro estado por error previo.
        if tarja.merma_rebajada:
            raise TarjaNoEditableError("No se puede corregir una tarja con merma rebajada")

        # Exige que esté activo solo lo que cambia: lo que la tarja ya tenía existe por clave foránea.
        # Así, un catálogo desactivado después del registro no impide corregir otro dato (B3).
        if datos.productor_id != tarja.productor_id:
            # Un productor nuevo debe existir y estar activo.
            _obtener_activo(db, Productor, datos.productor_id, "El productor")
        # Mismo criterio para el sistema productivo.
        if datos.sistema_productivo_id != tarja.sistema_productivo_id:
            # Un sistema nuevo debe existir y estar activo.
            _obtener_activo(db, SistemaProductivo, datos.sistema_productivo_id, "El sistema productivo")
        # Mismo criterio para la variedad.
        if datos.variedad_id != tarja.variedad_id:
            # Una variedad nueva debe existir y estar activa.
            _obtener_activo(db, Variedad, datos.variedad_id, "La variedad")
        # Mismo criterio para la calidad.
        if datos.calidad_id != tarja.calidad_id:
            # Una calidad nueva debe existir y estar activa.
            _obtener_activo(db, Calidad, datos.calidad_id, "La calidad")
        # Criterio 4 (precisado el 2026-11-07): la tara sigue al tipo de bandeja, como en Form4.vb.
        if datos.tipo_bandeja_id != tarja.tipo_bandeja_id:
            # El tipo nuevo debe estar activo, porque de él sale la tara.
            bandeja = _obtener_activo(db, TipoBandeja, datos.tipo_bandeja_id, "El tipo de bandeja")
            # Copia la tara vigente del tipo nuevo, igual que al registrar.
            tara = bandeja.peso_tara_kg
        # Si el tipo no cambia, se conserva la tara de la tarja.
        else:
            # Un cambio posterior del catálogo no reescribe la tara con que se pesó.
            tara = tarja.tara_kg

        # fecha_hora se guarda en UTC sin zona; se le indica la zona antes de convertirla.
        registro_utc = tarja.fecha_hora if tarja.fecha_hora.tzinfo else tarja.fecha_hora.replace(tzinfo=timezone.utc)
        # Día del registro en la planta, no en UTC (después de las 21:00 serían días distintos).
        dia_registro = registro_utc.astimezone(ZONA_CHILE).date()
        # La fruta no puede haberse recibido después de registrar su tarja (B2).
        if datos.fecha_recepcion > dia_registro:
            # El mismo día del registro y los anteriores sí se aceptan.
            raise FechaRecepcionNoValidaError(
                f"La fecha de recepción no puede ser posterior al registro de la tarja ({dia_registro:%d-%m-%Y})"
            )

        # Recalcula con la tara que corresponde según el tipo de bandeja.
        kilos_netos = calcular_kilos_netos(
            datos.kilos_brutos,  # Peso de balanza corregido.
            datos.cantidad_bandejas,  # Cantidad de bandejas corregida.
            tara,  # Tara de la tarja o del tipo nuevo.
            datos.peso_pallet_kg,  # Peso del pallet corregido.
        )  # Finaliza el cálculo.
        # Mantiene la misma regla de neto positivo de la creación.
        if kilos_netos <= 0:
            raise KilosNetosNoValidosError(
                "Los kilos netos deben ser mayores que cero; revise la balanza, las bandejas y el pallet"
            )

        # Conserva el antes de modificar la tarja para la trazabilidad exigida.
        antes_tarja = instantanea(tarja)
        # Busca y bloquea la entrada de bandejas vigente que originó esta tarja.
        movimiento = db.execute(
            select(MovimientoBandeja)
            .where(
                MovimientoBandeja.tarja_id == tarja.id,
                MovimientoBandeja.tipo == TipoMovimientoBandeja.ENTRADA,
                MovimientoBandeja.anulado == False,  # noqa: E712  Solo la entrada que aporta al saldo.
            )
            .with_hint(MovimientoBandeja, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql")
            .execution_options(populate_existing=True)
        ).scalars().first()
        # Toda tarja activa creada por HU12 posee exactamente una entrada vigente.
        if movimiento is None:
            raise TarjaNoEditableError("La tarja no tiene una entrada de bandejas vigente para corregir")
        # Conserva el antes del saldo cuando la corrección lo afecte.
        antes_movimiento = instantanea(movimiento)

        # Actualiza solamente los datos digitados que la historia permite corregir.
        tarja.productor_id = datos.productor_id
        tarja.sistema_productivo_id = datos.sistema_productivo_id
        tarja.variedad_id = datos.variedad_id
        tarja.calidad_id = datos.calidad_id
        tarja.tipo_bandeja_id = datos.tipo_bandeja_id
        tarja.cantidad_bandejas = datos.cantidad_bandejas
        # La tara cambia solo si cambió el tipo; la auditoría muestra el antes y el después.
        tarja.tara_kg = tara
        tarja.peso_pallet_kg = datos.peso_pallet_kg
        tarja.kilos_brutos = datos.kilos_brutos
        tarja.kilos_netos = kilos_netos
        tarja.porcentaje_calidad = datos.porcentaje_calidad
        tarja.fecha_recepcion = datos.fecha_recepcion
        # Criterio 7: una corrección que no cambia ningún dato no deja un evento vacío en la auditoría.
        # Los Decimal se comparan por valor: "1000" y "1000.00" son iguales y no cuentan como cambio.
        if instantanea(tarja) == antes_tarja:
            # El except revierte la sesión y el router responde 400.
            raise SinCambiosError("No hay cambios que guardar")
        # Mantiene el saldo consistente con productor, tipo y cantidad de la tarja corregida.
        movimiento.productor_id = datos.productor_id
        movimiento.tipo_bandeja_id = datos.tipo_bandeja_id
        movimiento.cantidad = datos.cantidad_bandejas
        # Solo un cambio real del saldo merece un evento UPDATE de movimiento.
        movimiento_cambio = instantanea(movimiento) != antes_movimiento
        # Fuerza las restricciones de base antes de crear eventos de auditoría.
        db.flush()

        # Guarda la corrección con su antes, su después y su motivo (criterio 5).
        registrar_auditoria(
            db,
            usuario.id,
            "tarjas",
            tarja.id,
            AccionAuditoria.UPDATE,
            antes=antes_tarja,
            despues=instantanea(tarja),
            motivo=datos.motivo,
        )
        # Audita el movimiento únicamente si la corrección cambió el saldo asociado.
        if movimiento_cambio:
            registrar_auditoria(
                db,
                usuario.id,
                "movimientos_bandeja",
                movimiento.id,
                AccionAuditoria.UPDATE,
                antes=antes_movimiento,
                despues=instantanea(movimiento),
                motivo=datos.motivo,
            )
        # Confirma todos los cambios o ninguno.
        db.commit()
    # Una falla deja tarja, saldo y auditoría como estaban.
    except Exception:
        # Revierte la transacción completa.
        db.rollback()
        # El router decide la respuesta HTTP.
        raise
    # Devuelve el detalle ya confirmado con sus nombres y kilos recalculados.
    return obtener_tarja(db, tarja_id)


# Registra una impresión o reimpresión de la tarja (HU16 criterio 3).
def registrar_impresion(db: Session, tarja_id: int, usuario: Usuario) -> dict:
    # Protege toda la escritura hasta el único commit.
    try:
        # Bloquea la fila: dos impresiones a la vez no pueden perder una en el contador.
        tarja = db.execute(
            select(Tarja)  # Relee la tarja completa.
            .where(Tarja.id == tarja_id)  # Solo la fila pedida.
            .with_hint(Tarja, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql")  # Bloqueo de actualización.
            .execution_options(populate_existing=True)  # Reemplaza los valores antiguos en memoria.
        ).scalars().first()  # Devuelve la tarja o None.
        # Una tarja inexistente responde 404.
        if tarja is None:
            raise TarjaNoEncontradaError("Tarja no encontrada")
        # Una tarja anulada no se imprime.
        if tarja.estado == EstadoTarja.ANULADA:
            raise TarjaAnuladaError("No se puede imprimir una tarja anulada")
        # Captura el estado antes de modificarlo.
        antes = instantanea(tarja)
        # Suma la impresión.
        tarja.veces_impresa += 1
        # Guarda el momento en UTC.
        tarja.impresa_en = datetime.now(timezone.utc)
        # Comprueba las restricciones antes de auditar.
        db.flush()
        # Audita en la misma transacción; el motivo distingue la primera impresión de las copias.
        registrar_auditoria(
            db,  # Comparte la sesión que contiene el cambio.
            usuario.id,  # Responsable autenticado.
            "tarjas",  # Tabla afectada.
            tarja.id,  # Registro afectado.
            AccionAuditoria.UPDATE,  # La tarja cambia su contador.
            antes=antes,  # Estado anterior.
            despues=instantanea(tarja),  # Estado posterior.
            motivo="Reimpresión" if tarja.veces_impresa > 1 else "Impresión",  # Queda registrada (criterio 3).
        )  # Finaliza el evento.
        # Confirma el contador y su auditoría.
        db.commit()
    # Cualquier error revierte la operación completa.
    except Exception:
        # No queda un contador sin auditoría.
        db.rollback()
        # Deja que el router decida la respuesta.
        raise
    # Devuelve la tarja actualizada, con los nombres que necesita la hoja.
    return obtener_tarja(db, tarja_id)


# Anula una tarja de recepción y su entrada de bandejas, sin borrar nada (HU24).
def anular_tarja(db: Session, tarja_id: int, usuario: Usuario) -> dict:
    # Protege toda la escritura hasta el único commit (criterio 6).
    try:
        # Bloquea la fila: dos anulaciones a la vez no pueden auditarse dos veces.
        tarja = db.execute(
            select(Tarja)  # Relee la tarja completa.
            .where(Tarja.id == tarja_id)  # Solo la fila pedida.
            .with_hint(Tarja, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql")  # Bloqueo de actualización.
            .execution_options(populate_existing=True)  # Reemplaza los valores antiguos en memoria.
        ).scalars().first()  # Devuelve la tarja o None.
        # Una tarja inexistente responde 404.
        if tarja is None:
            raise TarjaNoEncontradaError("Tarja no encontrada")
        # Anularla dos veces no tiene sentido y dejaría un evento falso.
        if tarja.estado == EstadoTarja.ANULADA:
            raise TarjaNoAnulableError("La tarja ya está anulada")
        # Una tarja rebajada como merma se reabre antes de anularla.
        if tarja.merma_rebajada:
            raise TarjaNoAnulableError("La tarja tiene una merma rebajada: primero se debe reabrir desde Procesamiento")
        # Criterio 2: con kilos procesados, primero se anulan sus procesos (HU25).
        if tarja.estado != EstadoTarja.RECEPCIONADA:
            raise TarjaNoAnulableError("La tarja tiene kilos en procesos: primero se deben anular esos procesos")
        # Captura el estado antes de modificarlo.
        antes = instantanea(tarja)
        # Queda anulada y no se borra; su número no se reutiliza (criterio 3).
        tarja.estado = EstadoTarja.ANULADA
        # Busca las entradas de bandejas que generó la tarja.
        movimientos = list(db.scalars(select(MovimientoBandeja).where(
            MovimientoBandeja.tarja_id == tarja.id,  # Solo los de esta tarja.
            MovimientoBandeja.anulado == False,  # noqa: E712  Solo los vigentes.
        )))  # Finaliza la consulta.
        # Captura cada movimiento y lo saca del saldo del productor (criterio 4).
        cambios = []
        for movimiento in movimientos:
            cambios.append((movimiento, instantanea(movimiento)))
            movimiento.anulado = True
        # Comprueba las restricciones antes de auditar.
        db.flush()
        # Audita la tarja: quién y cuándo, sin motivo (criterio 1).
        registrar_auditoria(
            db,  # Comparte la sesión que contiene el cambio.
            usuario.id,  # Administrador autenticado.
            "tarjas",  # Tabla afectada.
            tarja.id,  # Registro afectado.
            AccionAuditoria.UPDATE,  # No se borra: cambia su estado.
            antes=antes,  # Estado anterior.
            despues=instantanea(tarja),  # Estado posterior.
        )  # Finaliza el evento de la tarja.
        # Audita cada movimiento en la misma transacción.
        for movimiento, antes_movimiento in cambios:
            registrar_auditoria(
                db,  # Comparte la sesión.
                usuario.id,  # Administrador autenticado.
                "movimientos_bandeja",  # Tabla afectada.
                movimiento.id,  # Registro afectado.
                AccionAuditoria.UPDATE,  # No se borra: se marca anulado.
                antes=antes_movimiento,  # Estado anterior.
                despues=instantanea(movimiento),  # Estado posterior.
            )  # Finaliza el evento del movimiento.
        # Confirma la tarja, las bandejas y la auditoría juntas (criterio 6).
        db.commit()
    # Cualquier error revierte la operación completa.
    except Exception:
        # No queda una tarja anulada con sus bandejas sumando.
        db.rollback()
        # Deja que el router decida la respuesta.
        raise
    # Devuelve la tarja actualizada, con los nombres que muestra la pantalla.
    return obtener_tarja(db, tarja_id)
