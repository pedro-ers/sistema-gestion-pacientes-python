"""Pruebas de reportes: agenda diaria en CSV, ruta HTTP y logging."""

import csv
import io
import logging
import sqlite3
from datetime import date

import pytest

import app as app_module
import database
from services import auth_service, cita_service, paciente_service, reporte_service

_HASH_ADMIN = auth_service.hash_password("Admin123!")


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    """Base temporal con usuarios, pacientes y citas en dos fechas."""
    ruta = tmp_path / "dermacare_reportes.db"
    database.init_db(str(ruta))
    monkeypatch.setattr(database, "DB_PATH", str(ruta))

    conn = database.get_connection()
    try:
        admin = conn.execute(
            """
            INSERT INTO usuarios (nombre_usuario, contrasena_hash, nombre_completo, rol)
            VALUES (?, ?, ?, ?)
            """,
            ("admin", _HASH_ADMIN, "Administradora", "administrador"),
        ).lastrowid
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
        conn.commit()
    finally:
        conn.close()

    paciente_1 = paciente_service.crear_paciente(
        {"documento": "1001", "nombres": "Ana", "apellidos": "Pérez"}
    )
    paciente_2 = paciente_service.crear_paciente(
        {"documento": "1002", "nombres": "Luis", "apellidos": "Gómez"}
    )

    cita_tarde = cita_service.crear_cita(
        paciente_id=paciente_1,
        medico_id=medico_1,
        fecha_hora="2027-03-15T09:30",
        duracion_minutos=45,
        motivo="Revisión, control",
    )
    cita_temprano = cita_service.crear_cita(
        paciente_id=paciente_2,
        medico_id=medico_2,
        fecha_hora="2027-03-15T08:00",
        duracion_minutos=30,
        motivo="Primera consulta",
    )
    cita_service.cambiar_estado_cita(cita_tarde, "Completada")
    cita_service.cambiar_estado_cita(cita_temprano, "Cancelada")

    cita_otro_dia = cita_service.crear_cita(
        paciente_id=paciente_1,
        medico_id=medico_1,
        fecha_hora="2027-03-16T10:00",
        duracion_minutos=30,
        motivo="Otro día",
    )

    return {
        "admin": admin,
        "medico_1": medico_1,
        "medico_2": medico_2,
        "paciente_1": paciente_1,
        "paciente_2": paciente_2,
        "cita_tarde": cita_tarde,
        "cita_temprano": cita_temprano,
        "cita_otro_dia": cita_otro_dia,
    }


def _leer_csv(contenido):
    assert contenido.startswith("\ufeff")
    return list(csv.reader(io.StringIO(contenido.lstrip("\ufeff"))))


def _login(client):
    return client.post(
        "/login",
        data={"nombre_usuario": "admin", "contrasena": "Admin123!"},
    )


def test_obtener_agenda_diaria_join_y_orden(entorno):
    filas = reporte_service.obtener_agenda_diaria("2027-03-15")

    assert [fila["fecha_hora"] for fila in filas] == [
        "2027-03-15 08:00:00",
        "2027-03-15 09:30:00",
    ]

    primera, segunda = filas
    assert primera["paciente_documento"] == "1002"
    assert primera["paciente_nombres"] == "Luis"
    assert primera["paciente_apellidos"] == "Gómez"
    assert primera["medico_nombre"] == "Dr. López"
    assert primera["estado"] == "Cancelada"
    assert primera["motivo"] == "Primera consulta"

    assert segunda["paciente_documento"] == "1001"
    assert segunda["medico_nombre"] == "Dra. García"
    assert segunda["duracion_minutos"] == 45
    assert segunda["estado"] == "Completada"
    assert segunda["motivo"] == "Revisión, control"

    # La cita del día siguiente no aparece en el reporte del 15.
    assert all(fila["fecha_hora"].startswith("2027-03-15") for fila in filas)
    assert filas == reporte_service.obtener_agenda_diaria("2027-03-15")


def test_generar_csv_agenda_incluye_encabezado_y_filas(entorno):
    nombre, contenido = reporte_service.generar_csv_agenda("2027-03-15")

    assert nombre == "agenda_2027-03-15.csv"
    filas = _leer_csv(contenido)
    assert filas[0] == reporte_service.COLUMNAS_CSV
    assert filas[1] == [
        "2027-03-15 08:00",
        "30",
        "Cancelada",
        "1002",
        "Luis Gómez",
        "Dr. López",
        "Primera consulta",
    ]
    assert filas[2] == [
        "2027-03-15 09:30",
        "45",
        "Completada",
        "1001",
        "Ana Pérez",
        "Dra. García",
        "Revisión, control",
    ]
    assert len(filas) == 3


def test_generar_csv_dia_sin_citas_solo_encabezado(entorno):
    nombre, contenido = reporte_service.generar_csv_agenda("2027-03-20")

    assert nombre == "agenda_2027-03-20.csv"
    assert _leer_csv(contenido) == [reporte_service.COLUMNAS_CSV]


@pytest.mark.parametrize(
    "fecha",
    [
        "2027-02-30",
        "15/03/2027",
        "2027-3-5",
        "no-es-fecha",
        "2027-03-15T00:00",
    ],
)
def test_fecha_invalida_lanza_error_y_registra_warning(fecha, caplog):
    with caplog.at_level(logging.WARNING, logger="services.reporte_service"):
        with pytest.raises(
            reporte_service.ReporteError,
            match="formato AAAA-MM-DD",
        ):
            reporte_service.generar_csv_agenda(fecha)

    assert any(
        registro.name == "services.reporte_service"
        and registro.levelno == logging.WARNING
        and "Reporte rechazado: fecha no válida" in registro.getMessage()
        for registro in caplog.records
    )


def test_generar_csv_sin_fecha_usa_hoy(entorno):
    hoy = date.today().isoformat()

    nombre, contenido = reporte_service.generar_csv_agenda()

    assert nombre == f"agenda_{hoy}.csv"
    assert _leer_csv(contenido)[0] == reporte_service.COLUMNAS_CSV


def test_exportacion_exitosa_registra_info(entorno, caplog):
    caplog.clear()

    with caplog.at_level(logging.INFO, logger="services.reporte_service"):
        reporte_service.generar_csv_agenda("2027-03-15")

    assert any(
        registro.name == "services.reporte_service"
        and registro.levelno == logging.INFO
        and "Agenda diaria exportada fecha=2027-03-15 filas=2"
        in registro.getMessage()
        for registro in caplog.records
    )


def test_error_de_base_de_datos_registra_excepcion(entorno, monkeypatch, caplog):
    def falla(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(reporte_service, "obtener_agenda_diaria", falla)
    caplog.clear()

    with caplog.at_level(logging.ERROR, logger="services.reporte_service"):
        with pytest.raises(
            reporte_service.ReporteError,
            match="No se pudo consultar la agenda diaria",
        ):
            reporte_service.generar_csv_agenda("2027-03-15")

    errores = [
        registro
        for registro in caplog.records
        if registro.name == "services.reporte_service"
        and registro.levelno == logging.ERROR
    ]
    assert errores
    assert (
        "Error de base de datos al generar la agenda del día 2027-03-15"
        in errores[0].getMessage()
    )
    assert errores[0].exc_info is not None


def test_servicios_registran_transacciones_y_rechazos(entorno, caplog):
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="services.paciente_service"):
        nuevo = paciente_service.crear_paciente(
            {"documento": "1003", "nombres": "Eva", "apellidos": "Ruiz"}
        )
    assert any(
        registro.name == "services.paciente_service"
        and registro.getMessage() == f"Paciente creado id={nuevo} documento=1003"
        for registro in caplog.records
    )

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="services.paciente_service"):
        with pytest.raises(paciente_service.PacienteError):
            paciente_service.crear_paciente(
                {"documento": "1003", "nombres": "Otra", "apellidos": "Persona"}
            )
    assert any(
        registro.name == "services.paciente_service"
        and registro.levelno == logging.WARNING
        and "documento duplicado documento=1003" in registro.getMessage()
        for registro in caplog.records
    )

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="services.cita_service"):
        cita_id = cita_service.crear_cita(
            paciente_id=nuevo,
            medico_id=entorno["medico_1"],
            fecha_hora="2027-03-17T09:00",
            duracion_minutos=30,
            motivo="Seguimiento",
        )
    assert any(
        registro.name == "services.cita_service"
        and registro.levelno == logging.INFO
        and f"Cita creada id={cita_id}" in registro.getMessage()
        for registro in caplog.records
    )

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="services.cita_service"):
        with pytest.raises(cita_service.ConflictoHorarioError):
            cita_service.crear_cita(
                paciente_id=nuevo,
                medico_id=entorno["medico_1"],
                fecha_hora="2027-03-17T09:15",
                duracion_minutos=30,
            )
    assert any(
        registro.name == "services.cita_service"
        and registro.levelno == logging.WARNING
        and "Conflicto de horario al crear cita" in registro.getMessage()
        for registro in caplog.records
    )


def test_exportar_agenda_requiere_sesion(entorno):
    app_module.app.config["TESTING"] = True

    with app_module.app.test_client() as client:
        respuesta = client.get("/reportes/agenda.csv")

    assert respuesta.status_code == 302
    assert "/login" in respuesta.headers["Location"]
    assert "next=" in respuesta.headers["Location"]


def test_exportar_agenda_por_http_devuelve_csv(entorno):
    app_module.app.config["TESTING"] = True

    with app_module.app.test_client() as client:
        assert _login(client).status_code == 302
        respuesta = client.get("/reportes/agenda.csv?fecha=2027-03-15")

    assert respuesta.status_code == 200
    assert respuesta.headers["Content-Type"].lower().startswith("text/csv")
    assert "charset=utf-8" in respuesta.headers["Content-Type"].lower()
    assert (
        respuesta.headers["Content-Disposition"]
        == 'attachment; filename="agenda_2027-03-15.csv"'
    )
    assert respuesta.data.startswith(b"\xef\xbb\xbf")

    filas = list(csv.reader(io.StringIO(respuesta.data.decode("utf-8-sig"))))
    assert filas[0] == reporte_service.COLUMNAS_CSV
    assert len(filas) == 3
    assert filas[1][4] == "Luis Gómez"
    assert filas[2][4] == "Ana Pérez"


def test_exportar_agenda_sin_fecha_usa_hoy_por_http(entorno):
    app_module.app.config["TESTING"] = True

    with app_module.app.test_client() as client:
        assert _login(client).status_code == 302
        respuesta = client.get("/reportes/agenda.csv")

    assert respuesta.status_code == 200
    assert (
        respuesta.headers["Content-Disposition"]
        == f'attachment; filename="agenda_{date.today().isoformat()}.csv"'
    )
    filas = list(csv.reader(io.StringIO(respuesta.data.decode("utf-8-sig"))))
    assert filas[0] == reporte_service.COLUMNAS_CSV


def test_exportar_agenda_fecha_invalida_redirige_a_citas(entorno):
    app_module.app.config["TESTING"] = True

    with app_module.app.test_client() as client:
        assert _login(client).status_code == 302
        respuesta = client.get(
            "/reportes/agenda.csv?fecha=2027-02-30",
            follow_redirects=True,
        )

    assert respuesta.status_code == 200
    assert respuesta.request.path == "/citas"
    html = respuesta.get_data(as_text=True)
    assert "La fecha debe tener el formato AAAA-MM-DD y ser una fecha válida." in html


def test_exportar_agenda_error_inesperado_se_registra_y_redirige(
    entorno, monkeypatch, caplog
):
    def falla(*args, **kwargs):
        raise RuntimeError("fallo simulado")

    monkeypatch.setattr(reporte_service, "generar_csv_agenda", falla)
    caplog.clear()
    app_module.app.config["TESTING"] = True

    with caplog.at_level(logging.ERROR, logger="app"):
        with app_module.app.test_client() as client:
            assert _login(client).status_code == 302
            respuesta = client.get("/reportes/agenda.csv", follow_redirects=True)

    assert respuesta.status_code == 200
    assert respuesta.request.path == "/citas"
    assert "No se pudo generar el reporte de la agenda." in respuesta.get_data(
        as_text=True
    )
    assert any(
        registro.name == "app"
        and registro.levelno == logging.ERROR
        and "Error inesperado al exportar la agenda diaria" in registro.getMessage()
        and registro.exc_info is not None
        for registro in caplog.records
    )


def test_plantillas_muestran_enlaces_de_exportacion(entorno):
    app_module.app.config["TESTING"] = True

    with app_module.app.test_client() as client:
        assert _login(client).status_code == 302

        panel = client.get("/dashboard").get_data(as_text=True)
        assert 'href="/reportes/agenda.csv"' in panel

        citas_con_fecha = client.get("/citas?fecha=2027-03-15").get_data(
            as_text=True
        )
        assert 'href="/reportes/agenda.csv?fecha=2027-03-15"' in citas_con_fecha

        citas_sin_fecha = client.get("/citas").get_data(as_text=True)
        assert 'href="/reportes/agenda.csv"' in citas_sin_fecha
