"""Servicio de reportes: exportación de la agenda diaria a CSV.

Obtiene las citas de un día con un SQL JOIN entre ``citas``, ``pacientes`` y
``usuarios`` (médico) y las serializa con el módulo estándar ``csv``.
"""

import csv
import io
import logging
import re
import sqlite3
from datetime import date

from database import get_connection

logger = logging.getLogger(__name__)

_FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

COLUMNAS_CSV = [
    "Fecha y hora",
    "Duración (min)",
    "Estado",
    "Documento paciente",
    "Paciente",
    "Médico",
    "Motivo",
]


class ReporteError(ValueError):
    """Error de validación al generar un reporte."""


def _resolver_fecha(fecha):
    """Devuelve un objeto ``date`` válido; si ``fecha`` es None usa hoy."""
    if isinstance(fecha, date):
        return fecha
    if fecha in (None, ""):
        return date.today()

    if isinstance(fecha, str):
        texto = fecha.strip()
        if _FECHA_RE.match(texto):
            try:
                return date.fromisoformat(texto)
            except ValueError:
                pass

    logger.warning("Reporte rechazado: fecha no válida (%r)", fecha)
    raise ReporteError(
        "La fecha debe tener el formato AAAA-MM-DD y ser una fecha válida."
    )


def obtener_agenda_diaria(fecha=None):
    """Devuelve las citas del día con datos del paciente y del médico.

    Incluye todos los estados (Programada, Completada y Cancelada) para que el
    reporte refleje la agenda completa del día.
    """
    dia = _resolver_fecha(fecha)
    fecha_iso = dia.isoformat()

    conn = get_connection()
    try:
        filas = conn.execute(
            """
            SELECT c.fecha_hora, c.duracion_minutos, c.estado, c.motivo,
                   p.documento AS paciente_documento,
                   p.nombres AS paciente_nombres,
                   p.apellidos AS paciente_apellidos,
                   u.nombre_completo AS medico_nombre
            FROM citas AS c
            JOIN pacientes AS p ON p.id = c.paciente_id
            JOIN usuarios AS u ON u.id = c.medico_id
            WHERE date(c.fecha_hora) = ?
            ORDER BY c.fecha_hora ASC, c.id ASC
            """,
            (fecha_iso,),
        ).fetchall()
    finally:
        conn.close()

    return [dict(fila) for fila in filas]


def generar_csv_agenda(fecha=None):
    """Genera el CSV de la agenda diaria.

    Devuelve ``(nombre_archivo, contenido_csv)``. El contenido incluye BOM
    UTF-8 para que Excel reconozca los acentos correctamente.
    """
    dia = _resolver_fecha(fecha)
    fecha_iso = dia.isoformat()

    try:
        filas = obtener_agenda_diaria(dia)
    except sqlite3.Error:
        logger.exception("Error de base de datos al generar la agenda del día %s", fecha_iso)
        raise ReporteError("No se pudo consultar la agenda diaria.") from None

    salida = io.StringIO(newline="")
    escritor = csv.writer(salida)
    escritor.writerow(COLUMNAS_CSV)
    for fila in filas:
        escritor.writerow(
            [
                fila["fecha_hora"][:16],
                fila["duracion_minutos"],
                fila["estado"],
                fila["paciente_documento"],
                f"{fila['paciente_nombres']} {fila['paciente_apellidos']}",
                fila["medico_nombre"],
                fila["motivo"] or "",
            ]
        )

    contenido = "\ufeff" + salida.getvalue()
    nombre_archivo = f"agenda_{fecha_iso}.csv"
    logger.info("Agenda diaria exportada fecha=%s filas=%s", fecha_iso, len(filas))
    return nombre_archivo, contenido
