"""Servicio de gestión de pacientes: CRUD, búsqueda y borrado lógico.

Los pacientes nunca se borran físicamente: se marca ``activo = 0`` para que
desaparezcan de los listados y búsquedas, conservando su historial de citas.
"""

import logging
import re
import sqlite3
from datetime import date

from database import get_connection

logger = logging.getLogger(__name__)

_CORREO_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TELEFONO_RE = re.compile(r"^[0-9+\-() .]+$")


class PacienteError(ValueError):
    """Error de validación o de negocio en la gestión de pacientes."""


def _escapar_like(texto):
    """Escapa los comodines de LIKE para que se busquen como texto literal."""
    return texto.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _normalizar_datos(datos):
    """Valida y normaliza los datos de un paciente provenientes de un formulario."""
    documento = (datos.get("documento") or "").strip()
    nombres = (datos.get("nombres") or "").strip()
    apellidos = (datos.get("apellidos") or "").strip()
    fecha_nacimiento = (datos.get("fecha_nacimiento") or "").strip()
    telefono = (datos.get("telefono") or "").strip()
    correo = (datos.get("correo") or "").strip()
    direccion = (datos.get("direccion") or "").strip()

    if not documento:
        raise PacienteError("El documento es obligatorio.")
    if len(documento) > 30:
        raise PacienteError("El documento no puede superar los 30 caracteres.")

    if not nombres:
        raise PacienteError("Los nombres son obligatorios.")
    if len(nombres) > 100:
        raise PacienteError("Los nombres no pueden superar los 100 caracteres.")

    if not apellidos:
        raise PacienteError("Los apellidos son obligatorios.")
    if len(apellidos) > 100:
        raise PacienteError("Los apellidos no pueden superar los 100 caracteres.")

    if fecha_nacimiento:
        if not _FECHA_RE.match(fecha_nacimiento):
            raise PacienteError("La fecha de nacimiento debe tener el formato AAAA-MM-DD.")
        try:
            fecha = date.fromisoformat(fecha_nacimiento)
        except ValueError:
            raise PacienteError("La fecha de nacimiento no es una fecha válida.")
        if fecha > date.today():
            raise PacienteError("La fecha de nacimiento no puede ser futura.")
    else:
        fecha_nacimiento = None

    if len(telefono) > 30:
        raise PacienteError("El teléfono no puede superar los 30 caracteres.")
    if telefono and not _TELEFONO_RE.match(telefono):
        raise PacienteError("El teléfono contiene caracteres no válidos.")
    if not telefono:
        telefono = None

    if correo:
        if len(correo) > 120:
            raise PacienteError("El correo no puede superar los 120 caracteres.")
        if not _CORREO_RE.match(correo):
            raise PacienteError("El correo electrónico no tiene un formato válido.")
    else:
        correo = None

    if len(direccion) > 255:
        raise PacienteError("La dirección no puede superar los 255 caracteres.")
    if not direccion:
        direccion = None

    return {
        "documento": documento,
        "nombres": nombres,
        "apellidos": apellidos,
        "fecha_nacimiento": fecha_nacimiento,
        "telefono": telefono,
        "correo": correo,
        "direccion": direccion,
    }


def listar_pacientes(busqueda=None):
    """Devuelve los pacientes activos, opcionalmente filtrados por un término.

    La búsqueda se aplica sobre documento, nombres, apellidos, nombre completo,
    teléfono y correo. Todas las consultas usan parámetros ``?``.
    """
    sql = """
        SELECT id, documento, nombres, apellidos, fecha_nacimiento,
               telefono, correo, direccion, activo, fecha_registro
        FROM pacientes
        WHERE activo = 1
    """
    params = []

    termino = (busqueda or "").strip()
    if termino:
        patron = f"%{_escapar_like(termino)}%"
        sql += """
            AND (
                documento LIKE ? ESCAPE '!'
                OR nombres LIKE ? ESCAPE '!'
                OR apellidos LIKE ? ESCAPE '!'
                OR (nombres || ' ' || apellidos) LIKE ? ESCAPE '!'
                OR telefono LIKE ? ESCAPE '!'
                OR correo LIKE ? ESCAPE '!'
            )
        """
        params.extend([patron] * 6)

    sql += " ORDER BY apellidos COLLATE NOCASE, nombres COLLATE NOCASE"

    conn = get_connection()
    try:
        filas = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    return [dict(fila) for fila in filas]


def obtener_paciente(paciente_id):
    """Devuelve un paciente por id (activo o no) o ``None`` si no existe."""
    conn = get_connection()
    try:
        fila = conn.execute(
            """
            SELECT id, documento, nombres, apellidos, fecha_nacimiento,
                   telefono, correo, direccion, activo, fecha_registro
            FROM pacientes
            WHERE id = ?
            """,
            (paciente_id,),
        ).fetchone()
    finally:
        conn.close()

    return dict(fila) if fila else None


def crear_paciente(datos):
    """Crea un paciente activo y devuelve su id."""
    try:
        datos = _normalizar_datos(datos)
    except PacienteError as error:
        logger.warning("Paciente rechazado: %s", error)
        raise

    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO pacientes
                (documento, nombres, apellidos, fecha_nacimiento, telefono, correo, direccion)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datos["documento"],
                datos["nombres"],
                datos["apellidos"],
                datos["fecha_nacimiento"],
                datos["telefono"],
                datos["correo"],
                datos["direccion"],
            ),
        )
        paciente_id = cursor.lastrowid
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        if "pacientes.documento" in str(error):
            logger.warning(
                "Paciente rechazado: documento duplicado documento=%s",
                datos["documento"],
            )
            raise PacienteError(
                "Ya existe un paciente registrado con ese documento."
            ) from error
        logger.exception(
            "Error de integridad al crear paciente documento=%s",
            datos["documento"],
        )
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Error inesperado al crear paciente documento=%s",
            datos["documento"],
        )
        raise
    finally:
        conn.close()

    logger.info(
        "Paciente creado id=%s documento=%s", paciente_id, datos["documento"]
    )
    return paciente_id


def actualizar_paciente(paciente_id, datos):
    """Actualiza un paciente activo. No permite editar pacientes eliminados."""
    try:
        datos = _normalizar_datos(datos)
    except PacienteError as error:
        logger.warning(
            "Actualización de paciente rechazada id=%s: %s", paciente_id, error
        )
        raise

    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            UPDATE pacientes
            SET documento = ?, nombres = ?, apellidos = ?, fecha_nacimiento = ?,
                telefono = ?, correo = ?, direccion = ?
            WHERE id = ? AND activo = 1
            """,
            (
                datos["documento"],
                datos["nombres"],
                datos["apellidos"],
                datos["fecha_nacimiento"],
                datos["telefono"],
                datos["correo"],
                datos["direccion"],
                paciente_id,
            ),
        )
        if cursor.rowcount == 0:
            conn.rollback()
            logger.warning(
                "Actualización de paciente rechazada id=%s: "
                "no existe o está eliminado",
                paciente_id,
            )
            raise PacienteError("El paciente no existe o está eliminado.")
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        if "pacientes.documento" in str(error):
            logger.warning(
                "Actualización de paciente rechazada id=%s: "
                "documento duplicado documento=%s",
                paciente_id,
                datos["documento"],
            )
            raise PacienteError(
                "Ya existe otro paciente registrado con ese documento."
            ) from error
        logger.exception(
            "Error de integridad al actualizar paciente id=%s documento=%s",
            paciente_id,
            datos["documento"],
        )
        raise
    except PacienteError:
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Error inesperado al actualizar paciente id=%s", paciente_id
        )
        raise
    finally:
        conn.close()

    logger.info(
        "Paciente actualizado id=%s documento=%s",
        paciente_id,
        datos["documento"],
    )


def eliminar_paciente(paciente_id):
    """Borrado lógico: marca el paciente como inactivo sin borrar la fila."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE pacientes SET activo = 0 WHERE id = ? AND activo = 1",
            (paciente_id,),
        )
        if cursor.rowcount == 0:
            conn.rollback()
            logger.warning(
                "Eliminación de paciente rechazada id=%s: "
                "no existe o ya está eliminado",
                paciente_id,
            )
            raise PacienteError("El paciente no existe o ya está eliminado.")
        conn.commit()
    except PacienteError:
        raise
    except Exception:
        conn.rollback()
        logger.exception(
            "Error inesperado al eliminar paciente id=%s", paciente_id
        )
        raise
    finally:
        conn.close()

    logger.info("Paciente eliminado lógicamente id=%s", paciente_id)
