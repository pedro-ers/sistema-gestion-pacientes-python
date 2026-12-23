"""Capa de configuración y acceso a la base de datos SQLite de DermaCare Manager.

Responsabilidades:
- Centralizar la ruta del archivo de la base de datos.
- Abrir conexiones configuradas (filas accesibles por nombre y claves foráneas activas).
- Definir el esquema DDL de las tablas ``usuarios``, ``pacientes`` y ``citas``.
- Inicializar la base de datos de forma idempotente.
"""

import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "dermacare.db")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre_usuario TEXT NOT NULL COLLATE NOCASE UNIQUE,
    contrasena_hash TEXT NOT NULL,
    nombre_completo TEXT NOT NULL,
    rol TEXT NOT NULL CHECK (rol IN ('administrador', 'medico', 'recepcionista')),
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1)),
    fecha_registro TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS pacientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    documento TEXT NOT NULL COLLATE NOCASE UNIQUE,
    nombres TEXT NOT NULL,
    apellidos TEXT NOT NULL,
    fecha_nacimiento TEXT,
    telefono TEXT,
    correo TEXT,
    direccion TEXT,
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1)),
    fecha_registro TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS citas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paciente_id INTEGER NOT NULL,
    medico_id INTEGER NOT NULL,
    fecha_hora TEXT NOT NULL,
    duracion_minutos INTEGER NOT NULL DEFAULT 30 CHECK (duracion_minutos > 0),
    motivo TEXT,
    estado TEXT NOT NULL DEFAULT 'Programada'
        CHECK (estado IN ('Programada', 'Completada', 'Cancelada')),
    fecha_creacion TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (paciente_id) REFERENCES pacientes (id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (medico_id) REFERENCES usuarios (id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);

-- Una cita cancelada libera el horario: la unicidad solo se exige entre citas
-- no canceladas. El solapamiento parcial lo valida cita_service.
CREATE UNIQUE INDEX IF NOT EXISTS idx_citas_medico_fecha_activa
    ON citas (medico_id, fecha_hora)
    WHERE estado <> 'Cancelada';
"""


def get_connection(db_path=None):
    """Abre y devuelve una conexión configurada a la base de datos SQLite.

    Si no se indica ``db_path``, se usa la base de datos por defecto del proyecto.
    """
    if db_path is None:
        db_path = DB_PATH

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # Las claves foráneas se activan por conexión, no se guardan en el archivo.
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path=None):
    """Crea las tablas definidas en el esquema si todavía no existen.

    Es segura de ejecutar varias veces: ``CREATE TABLE IF NOT EXISTS`` no
    modifica tablas que ya existan.
    """
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Base de datos inicializada en: {DB_PATH}")
