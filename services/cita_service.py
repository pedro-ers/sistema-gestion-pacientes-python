"""Servicio de gestión de citas médicas.

Incluye la validación anticolisiones: antes de insertar o reprogramar una cita
se busca, dentro de una transacción ``BEGIN IMMEDIATE``, cualquier cita no
cancelada del mismo médico cuyo intervalo se solape con el nuevo.
"""

import logging
import re
import sqlite3
from datetime import datetime, timedelta

from database import get_connection

logger = logging.getLogger(__name__)

ESTADOS_VALIDOS = ("Programada", "Completada", "Cancelada")
DURACION_POR_DEFECTO = 30
DURACION_MAXIMA_MINUTOS = 480

_FECHA_HORA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$")
_FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class CitaError(ValueError):
    """Error de validación o de negocio en la gestión de citas."""


class ConflictoHorarioError(CitaError):
    """El médico ya tiene una cita que se solapa con el horario solicitado."""


def _escapar_like(texto):
    return texto.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _a_entero_positivo(valor, nombre):
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        raise CitaError(f"{nombre} no es válido.")
    if numero <= 0:
        raise CitaError(f"{nombre} no es válido.")
    return numero


def _normalizar_fecha_hora(valor):
    """Acepta ``AAAA-MM-DD HH:MM[:SS]`` o el formato de ``datetime-local``."""
    if not isinstance(valor, str) or not _FECHA_HORA_RE.match(valor.strip()):
        raise CitaError("La fecha y hora deben tener el formato AAAA-MM-DD HH:MM.")

    texto = valor.strip().replace("T", " ")
    if len(texto) == 16:
        texto += ":00"

    try:
        inicio = datetime.strptime(texto, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise CitaError("La fecha y hora no son válidas.")

    return inicio, inicio.strftime("%Y-%m-%d %H:%M:%S")


def _normalizar_duracion(valor):
    if valor is None or valor == "":
        return DURACION_POR_DEFECTO
    try:
        duracion = int(valor)
    except (TypeError, ValueError):
        raise CitaError("La duración debe ser un número entero de minutos.")
    if duracion <= 0 or duracion > DURACION_MAXIMA_MINUTOS:
        raise CitaError(
            f"La duración debe estar entre 1 y {DURACION_MAXIMA_MINUTOS} minutos."
        )
    return duracion


def _normalizar_motivo(motivo):
    texto = (motivo or "").strip()
    if len(texto) > 255:
        raise CitaError("El motivo no puede superar los 255 caracteres.")
    return texto or None


def _validar_paciente_activo(conn, paciente_id):
    fila = conn.execute(
        "SELECT id FROM pacientes WHERE id = ? AND activo = 1",
        (paciente_id,),
    ).fetchone()
    if fila is None:
        raise CitaError("El paciente seleccionado no existe o está eliminado.")


def _validar_medico_activo(conn, medico_id):
    fila = conn.execute(
        "SELECT id FROM usuarios WHERE id = ? AND rol = 'medico' AND activo = 1",
        (medico_id,),
    ).fetchone()
    if fila is None:
        raise CitaError("El médico seleccionado no existe o no está activo.")


def _buscar_conflicto(conn, medico_id, inicio_iso, fin_iso, excluir_cita_id=None):
    """Devuelve la primera cita no cancelada que se solapa, o ``None``.

    Dos intervalos [inicio, fin) se solapan si:
        inicio_existente < fin_nuevo  Y  fin_existente > inicio_nuevo
    """
    sql = """
        SELECT id, fecha_hora, duracion_minutos
        FROM citas
        WHERE medico_id = ?
          AND estado <> 'Cancelada'
          AND fecha_hora < ?
          AND datetime(fecha_hora, '+' || duracion_minutos || ' minutes') > ?
    """
    params = [medico_id, fin_iso, inicio_iso]

    if excluir_cita_id is not None:
        sql += " AND id <> ?"
        params.append(excluir_cita_id)

    sql += " ORDER BY fecha_hora ASC LIMIT 1"

    fila = conn.execute(sql, params).fetchone()
    return dict(fila) if fila else None


def listar_medicos():
    """Devuelve los usuarios activos con rol ``medico`` para los selectores."""
    conn = get_connection()
    try:
        filas = conn.execute(
            """
            SELECT id, nombre_completo
            FROM usuarios
            WHERE rol = 'medico' AND activo = 1
            ORDER BY nombre_completo COLLATE NOCASE
            """
        ).fetchall()
    finally:
        conn.close()
    return [dict(fila) for fila in filas]


def listar_citas(estado=None, medico_id=None, fecha=None, busqueda=None):
    """Lista citas con datos del paciente y del médico, aplicando filtros."""
    sql = """
        SELECT c.id, c.paciente_id, c.medico_id, c.fecha_hora, c.duracion_minutos,
               c.motivo, c.estado, c.fecha_creacion,
               p.documento AS paciente_documento,
               p.nombres AS paciente_nombres,
               p.apellidos AS paciente_apellidos,
               u.nombre_completo AS medico_nombre
        FROM citas AS c
        JOIN pacientes AS p ON p.id = c.paciente_id
        JOIN usuarios AS u ON u.id = c.medico_id
        WHERE 1 = 1
    """
    params = []

    if estado:
        if estado not in ESTADOS_VALIDOS:
            raise CitaError("El estado indicado no es válido.")
        sql += " AND c.estado = ?"
        params.append(estado)

    if medico_id not in (None, ""):
        sql += " AND c.medico_id = ?"
        params.append(_a_entero_positivo(medico_id, "El médico"))

    if fecha:
        if not isinstance(fecha, str) or not _FECHA_RE.match(fecha):
            raise CitaError("La fecha del filtro no es válida.")
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            raise CitaError("La fecha del filtro no es válida.")
        sql += " AND date(c.fecha_hora) = ?"
        params.append(fecha)

    termino = (busqueda or "").strip()
    if termino:
        patron = f"%{_escapar_like(termino)}%"
        sql += """
            AND (
                p.documento LIKE ? ESCAPE '!'
                OR p.nombres LIKE ? ESCAPE '!'
                OR p.apellidos LIKE ? ESCAPE '!'
                OR (p.nombres || ' ' || p.apellidos) LIKE ? ESCAPE '!'
            )
        """
        params.extend([patron] * 4)

    sql += " ORDER BY c.fecha_hora ASC, c.id ASC"

    conn = get_connection()
    try:
        filas = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    return [dict(fila) for fila in filas]


def obtener_cita(cita_id):
    """Devuelve una cita con datos de paciente y médico, o ``None``."""
    conn = get_connection()
    try:
        fila = conn.execute(
            """
            SELECT c.id, c.paciente_id, c.medico_id, c.fecha_hora, c.duracion_minutos,
                   c.motivo, c.estado, c.fecha_creacion,
                   p.documento AS paciente_documento,
                   p.nombres AS paciente_nombres,
                   p.apellidos AS paciente_apellidos,
                   u.nombre_completo AS medico_nombre
            FROM citas AS c
            JOIN pacientes AS p ON p.id = c.paciente_id
            JOIN usuarios AS u ON u.id = c.medico_id
            WHERE c.id = ?
            """,
            (cita_id,),
        ).fetchone()
    finally:
        conn.close()

    return dict(fila) if fila else None


def crear_cita(
    paciente_id,
    medico_id,
    fecha_hora,
    motivo=None,
    duracion_minutos=DURACION_POR_DEFECTO,
):
    """Crea una cita Programada tras validar paciente, médico y solapamientos.

    Devuelve el id de la cita creada. Lanza ``ConflictoHorarioError`` si el
    médico ya tiene una cita no cancelada que se solapa.
    """
    try:
        paciente_id = _a_entero_positivo(paciente_id, "El paciente")
        medico_id = _a_entero_positivo(medico_id, "El médico")
        inicio, inicio_iso = _normalizar_fecha_hora(fecha_hora)
        duracion = _normalizar_duracion(duracion_minutos)
        fin_iso = (inicio + timedelta(minutes=duracion)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        motivo = _normalizar_motivo(motivo)
    except CitaError as error:
        logger.warning("Cita rechazada: %s", error)
        raise

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        _validar_paciente_activo(conn, paciente_id)
        _validar_medico_activo(conn, medico_id)

        conflicto = _buscar_conflicto(conn, medico_id, inicio_iso, fin_iso)
        if conflicto is not None:
            raise ConflictoHorarioError(
                "El médico ya tiene una cita en ese horario "
                f"({conflicto['fecha_hora'][:16]})."
            )

        cursor = conn.execute(
            """
            INSERT INTO citas (paciente_id, medico_id, fecha_hora, duracion_minutos, motivo)
            VALUES (?, ?, ?, ?, ?)
            """,
            (paciente_id, medico_id, inicio_iso, duracion, motivo),
        )
        cita_id = cursor.lastrowid
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        if "UNIQUE" in str(error):
            logger.warning(
                "Conflicto de horario al crear cita medico_id=%s fecha_hora=%s",
                medico_id,
                inicio_iso,
            )
            raise ConflictoHorarioError(
                "El médico ya tiene una cita en ese horario."
            ) from error
        logger.exception(
            "Error de integridad al crear cita paciente_id=%s medico_id=%s "
            "fecha_hora=%s",
            paciente_id,
            medico_id,
            inicio_iso,
        )
        raise
    except ConflictoHorarioError as error:
        conn.rollback()
        logger.warning(
            "Conflicto de horario al crear cita medico_id=%s fecha_hora=%s: %s",
            medico_id,
            inicio_iso,
            error,
        )
        raise
    except CitaError as error:
        conn.rollback()
        logger.warning("Cita rechazada: %s", error)
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Error inesperado al crear cita paciente_id=%s medico_id=%s "
            "fecha_hora=%s",
            paciente_id,
            medico_id,
            inicio_iso,
        )
        raise
    finally:
        conn.close()

    logger.info(
        "Cita creada id=%s paciente_id=%s medico_id=%s fecha_hora=%s duracion=%s",
        cita_id,
        paciente_id,
        medico_id,
        inicio_iso,
        duracion,
    )
    return cita_id


def actualizar_cita(
    cita_id,
    paciente_id,
    medico_id,
    fecha_hora,
    motivo=None,
    duracion_minutos=DURACION_POR_DEFECTO,
):
    """Reprograma una cita en estado Programada, con la misma validación."""
    try:
        cita_id = _a_entero_positivo(cita_id, "La cita")
        paciente_id = _a_entero_positivo(paciente_id, "El paciente")
        medico_id = _a_entero_positivo(medico_id, "El médico")
        inicio, inicio_iso = _normalizar_fecha_hora(fecha_hora)
        duracion = _normalizar_duracion(duracion_minutos)
        fin_iso = (inicio + timedelta(minutes=duracion)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        motivo = _normalizar_motivo(motivo)
    except CitaError as error:
        logger.warning("Reprogramación rechazada: %s", error)
        raise

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")

        fila = conn.execute(
            "SELECT estado FROM citas WHERE id = ?", (cita_id,)
        ).fetchone()
        if fila is None:
            raise CitaError("La cita no existe.")
        if fila["estado"] != "Programada":
            raise CitaError("Solo se pueden reprogramar citas en estado Programada.")

        _validar_paciente_activo(conn, paciente_id)
        _validar_medico_activo(conn, medico_id)

        conflicto = _buscar_conflicto(
            conn, medico_id, inicio_iso, fin_iso, excluir_cita_id=cita_id
        )
        if conflicto is not None:
            raise ConflictoHorarioError(
                "El médico ya tiene una cita en ese horario "
                f"({conflicto['fecha_hora'][:16]})."
            )

        conn.execute(
            """
            UPDATE citas
            SET paciente_id = ?, medico_id = ?, fecha_hora = ?,
                duracion_minutos = ?, motivo = ?
            WHERE id = ? AND estado = 'Programada'
            """,
            (paciente_id, medico_id, inicio_iso, duracion, motivo, cita_id),
        )
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        if "UNIQUE" in str(error):
            logger.warning(
                "Conflicto de horario al reprogramar cita id=%s medico_id=%s "
                "fecha_hora=%s",
                cita_id,
                medico_id,
                inicio_iso,
            )
            raise ConflictoHorarioError(
                "El médico ya tiene una cita en ese horario."
            ) from error
        logger.exception(
            "Error de integridad al reprogramar cita id=%s paciente_id=%s "
            "medico_id=%s fecha_hora=%s",
            cita_id,
            paciente_id,
            medico_id,
            inicio_iso,
        )
        raise
    except ConflictoHorarioError as error:
        conn.rollback()
        logger.warning(
            "Conflicto de horario al reprogramar cita id=%s medico_id=%s "
            "fecha_hora=%s: %s",
            cita_id,
            medico_id,
            inicio_iso,
            error,
        )
        raise
    except CitaError as error:
        conn.rollback()
        logger.warning("Reprogramación rechazada id=%s: %s", cita_id, error)
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Error inesperado al reprogramar cita id=%s paciente_id=%s "
            "medico_id=%s fecha_hora=%s",
            cita_id,
            paciente_id,
            medico_id,
            inicio_iso,
        )
        raise
    finally:
        conn.close()

    logger.info(
        "Cita reprogramada id=%s paciente_id=%s medico_id=%s fecha_hora=%s "
        "duracion=%s",
        cita_id,
        paciente_id,
        medico_id,
        inicio_iso,
        duracion,
    )


def cambiar_estado_cita(cita_id, nuevo_estado):
    """Cambia el estado de una cita.

    Transiciones permitidas: Programada -> Completada o Cancelada.
    Completada y Cancelada son estados finales. Repetir el mismo estado no
    produce cambios.
    """
    try:
        cita_id = _a_entero_positivo(cita_id, "La cita")
        if nuevo_estado not in ESTADOS_VALIDOS:
            raise CitaError("El estado indicado no es válido.")
    except CitaError as error:
        logger.warning("Cambio de estado rechazado: %s", error)
        raise

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        fila = conn.execute(
            "SELECT estado FROM citas WHERE id = ?", (cita_id,)
        ).fetchone()
        if fila is None:
            raise CitaError("La cita no existe.")

        estado_actual = fila["estado"]
        if estado_actual == nuevo_estado:
            conn.rollback()
            logger.info(
                "Estado de cita sin cambios id=%s estado=%s",
                cita_id,
                nuevo_estado,
            )
            return
        if estado_actual != "Programada":
            raise CitaError(
                f"Una cita en estado {estado_actual} no se puede cambiar a {nuevo_estado}."
            )

        conn.execute(
            "UPDATE citas SET estado = ? WHERE id = ?",
            (nuevo_estado, cita_id),
        )
        conn.commit()
    except CitaError as error:
        conn.rollback()
        logger.warning(
            "Cambio de estado rechazado id=%s estado_solicitado=%s: %s",
            cita_id,
            nuevo_estado,
            error,
        )
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Error inesperado al cambiar estado de cita id=%s "
            "estado_solicitado=%s",
            cita_id,
            nuevo_estado,
        )
        raise
    finally:
        conn.close()

    logger.info(
        "Estado de cita actualizado id=%s: %s -> %s",
        cita_id,
        estado_actual,
        nuevo_estado,
    )
