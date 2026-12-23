"""Pruebas del servicio de citas: anticolisiones, estados y borrado lógico."""

import pytest

import database
from services import cita_service, paciente_service


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    """Base de datos temporal con dos médicos, un admin y dos pacientes."""
    ruta = tmp_path / "dermacare_test.db"
    database.init_db(str(ruta))
    monkeypatch.setattr(database, "DB_PATH", str(ruta))

    conn = database.get_connection()
    try:
        medico_1 = conn.execute(
            """
            INSERT INTO usuarios (nombre_usuario, contrasena_hash, nombre_completo, rol)
            VALUES (?, ?, ?, ?)
            """,
            ("dra.garcia", "hash", "Dra. García", "medico"),
        ).lastrowid
        medico_2 = conn.execute(
            """
            INSERT INTO usuarios (nombre_usuario, contrasena_hash, nombre_completo, rol)
            VALUES (?, ?, ?, ?)
            """,
            ("dr.lopez", "hash", "Dr. López", "medico"),
        ).lastrowid
        admin = conn.execute(
            """
            INSERT INTO usuarios (nombre_usuario, contrasena_hash, nombre_completo, rol)
            VALUES (?, ?, ?, ?)
            """,
            ("admin", "hash", "Administradora", "administrador"),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()

    paciente_1 = paciente_service.crear_paciente(
        {"documento": "1001", "nombres": "Ana", "apellidos": "Pérez"}
    )
    paciente_2 = paciente_service.crear_paciente(
        {"documento": "1002", "nombres": "Luis", "apellidos": "Gómez"}
    )

    return {
        "medico_1": medico_1,
        "medico_2": medico_2,
        "admin": admin,
        "paciente_1": paciente_1,
        "paciente_2": paciente_2,
    }


def _crear(entorno, fecha_hora, duracion=30, medico=None, paciente=None, motivo="Control"):
    return cita_service.crear_cita(
        paciente_id=paciente or entorno["paciente_1"],
        medico_id=medico or entorno["medico_1"],
        fecha_hora=fecha_hora,
        duracion_minutos=duracion,
        motivo=motivo,
    )


def test_crear_cita_programada(entorno):
    cita_id = _crear(entorno, "2027-01-15T09:00")

    cita = cita_service.obtener_cita(cita_id)
    assert cita["estado"] == "Programada"
    assert cita["fecha_hora"] == "2027-01-15 09:00:00"
    assert cita["duracion_minutos"] == 30
    assert cita["paciente_id"] == entorno["paciente_1"]
    assert cita["medico_id"] == entorno["medico_1"]


@pytest.mark.parametrize(
    "inicio_existente, duracion_existente, inicio_nuevo, duracion_nueva",
    [
        ("09:00", 30, "09:00", 30),  # misma hora exacta
        ("09:15", 30, "09:00", 30),  # la nueva empieza antes y pisa el inicio
        ("09:00", 30, "09:15", 30),  # la nueva empieza dentro de la existente
        ("09:15", 30, "09:00", 60),  # la nueva envuelve a la existente
        ("09:00", 60, "09:15", 30),  # la existente contiene a la nueva
        ("09:00", 30, "08:50", 20),  # la nueva termina dentro de la existente
        ("09:00", 30, "09:29", 30),  # un minuto de solapamiento
    ],
)
def test_rechaza_solapamientos(
    entorno, inicio_existente, duracion_existente, inicio_nuevo, duracion_nueva
):
    _crear(entorno, f"2027-01-15 {inicio_existente}", duracion_existente)

    with pytest.raises(cita_service.ConflictoHorarioError):
        _crear(entorno, f"2027-01-15 {inicio_nuevo}", duracion_nueva)

    # El intento fallido no debe dejar ninguna cita nueva.
    assert len(cita_service.listar_citas()) == 1


@pytest.mark.parametrize(
    "inicio_nuevo, duracion_nueva",
    [
        ("09:30", 30),  # justo después, sin tocarse
        ("10:00", 30),  # más tarde
        ("08:30", 30),  # justo antes, termina a las 09:00
    ],
)
def test_permite_citas_que_no_se_solapan(entorno, inicio_nuevo, duracion_nueva):
    _crear(entorno, "2027-01-15 09:00", 30)

    cita_id = _crear(entorno, f"2027-01-15 {inicio_nuevo}", duracion_nueva)

    assert cita_service.obtener_cita(cita_id)["estado"] == "Programada"


def test_permite_mismo_horario_con_otro_medico(entorno):
    _crear(entorno, "2027-01-15 09:00", medico=entorno["medico_1"])

    cita_id = _crear(entorno, "2027-01-15 09:00", medico=entorno["medico_2"])

    assert cita_service.obtener_cita(cita_id)["medico_id"] == entorno["medico_2"]


def test_cita_cancelada_libera_el_horario(entorno):
    primera = _crear(entorno, "2027-01-15 09:00")
    cita_service.cambiar_estado_cita(primera, "Cancelada")

    # Mismo médico y misma hora de inicio que la cita cancelada.
    segunda = _crear(entorno, "2027-01-15 09:00", paciente=entorno["paciente_2"])

    assert cita_service.obtener_cita(primera)["estado"] == "Cancelada"
    assert cita_service.obtener_cita(segunda)["estado"] == "Programada"


def test_cita_cancelada_no_bloquea_solapamiento_parcial(entorno):
    primera = _crear(entorno, "2027-01-15 09:00")
    cita_service.cambiar_estado_cita(primera, "Cancelada")

    segunda = _crear(entorno, "2027-01-15 09:15")

    assert cita_service.obtener_cita(segunda)["estado"] == "Programada"


def test_reprogramar_cita_valida_y_excluye_la_propia_cita(entorno):
    primera = _crear(entorno, "2027-01-15 09:00")
    _crear(entorno, "2027-01-15 10:00")

    # Mover la primera a las 09:30 (termina justo cuando empieza la otra).
    cita_service.actualizar_cita(
        primera,
        paciente_id=entorno["paciente_1"],
        medico_id=entorno["medico_1"],
        fecha_hora="2027-01-15T09:30",
        duracion_minutos=30,
        motivo="Reprogramada",
    )
    assert cita_service.obtener_cita(primera)["fecha_hora"] == "2027-01-15 09:30:00"

    # Guardarla de nuevo en su propio horario no debe chocar consigo misma.
    cita_service.actualizar_cita(
        primera,
        paciente_id=entorno["paciente_1"],
        medico_id=entorno["medico_1"],
        fecha_hora="2027-01-15 09:30",
        duracion_minutos=30,
        motivo="Mismo horario",
    )

    # Moverla a las 09:45 sí se solapa con la cita de las 10:00.
    with pytest.raises(cita_service.ConflictoHorarioError):
        cita_service.actualizar_cita(
            primera,
            paciente_id=entorno["paciente_1"],
            medico_id=entorno["medico_1"],
            fecha_hora="2027-01-15 09:45",
        )


def test_transiciones_de_estado(entorno):
    cita_id = _crear(entorno, "2027-01-15 09:00")

    cita_service.cambiar_estado_cita(cita_id, "Completada")
    assert cita_service.obtener_cita(cita_id)["estado"] == "Completada"

    # Repetir el mismo estado no cambia nada ni lanza error.
    cita_service.cambiar_estado_cita(cita_id, "Completada")

    # Completada es un estado final.
    with pytest.raises(cita_service.CitaError):
        cita_service.cambiar_estado_cita(cita_id, "Cancelada")
    with pytest.raises(cita_service.CitaError):
        cita_service.cambiar_estado_cita(cita_id, "Programada")

    cancelada = _crear(entorno, "2027-01-15 10:00")
    cita_service.cambiar_estado_cita(cancelada, "Cancelada")
    with pytest.raises(cita_service.CitaError):
        cita_service.cambiar_estado_cita(cancelada, "Programada")

    with pytest.raises(cita_service.CitaError):
        cita_service.cambiar_estado_cita(cancelada, "Reprogramada")
    with pytest.raises(cita_service.CitaError):
        cita_service.cambiar_estado_cita(9999, "Cancelada")


def test_no_permite_citas_con_medico_no_valido(entorno):
    with pytest.raises(cita_service.CitaError):
        _crear(entorno, "2027-01-15 09:00", medico=entorno["admin"])
    with pytest.raises(cita_service.CitaError):
        _crear(entorno, "2027-01-15 09:00", medico=9999)


def test_paciente_eliminado_logicamente_no_se_lista_ni_admite_citas(entorno):
    paciente_service.eliminar_paciente(entorno["paciente_1"])

    assert paciente_service.obtener_paciente(entorno["paciente_1"])["activo"] == 0
    assert [p["id"] for p in paciente_service.listar_pacientes()] == [entorno["paciente_2"]]

    with pytest.raises(cita_service.CitaError):
        _crear(entorno, "2027-01-15 09:00", paciente=entorno["paciente_1"])

    with pytest.raises(paciente_service.PacienteError):
        paciente_service.eliminar_paciente(entorno["paciente_1"])
    with pytest.raises(paciente_service.PacienteError):
        paciente_service.actualizar_paciente(
            entorno["paciente_1"],
            {"documento": "1001", "nombres": "Ana", "apellidos": "Pérez"},
        )
