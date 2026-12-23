"""Aplicación web de DermaCare Manager.

Contiene la configuración de Flask, las rutas de autenticación, el middleware
de protección y el arranque de la aplicación.
"""

import os
from datetime import datetime
from urllib.parse import urlparse

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from database import init_db
from services import auth_service, cita_service, paciente_service

app = Flask(__name__)

# En producción, SECRET_KEY debe venir de una variable de entorno y ser larga
# y aleatoria. El valor de respaldo solo sirve para desarrollo local.
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "dev-solo-para-desarrollo-cambiar-en-produccion"
)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,  # Cambiar a True cuando se sirva por HTTPS.
)

# Rutas accesibles sin sesión. ``static`` lo usa Flask para CSS, JS, etc.
PUBLIC_ENDPOINTS = {"login", "static"}


@app.before_request
def proteger_rutas():
    """Middleware de autenticación.

    Flask ejecuta esta función antes de cada petición. Si la ruta no es
    pública y no hay una sesión válida, redirige al login.
    """
    if request.endpoint is None or request.endpoint in PUBLIC_ENDPOINTS:
        return None

    usuario_id = session.get("usuario_id")
    if usuario_id is None:
        return redirect(url_for("login", next=request.path))

    usuario = auth_service.get_user_by_id(usuario_id)
    if usuario is None:
        # La cuenta se borró o se desactivó después de iniciar sesión.
        session.clear()
        flash("Tu sesión ha expirado. Inicia sesión de nuevo.", "error")
        return redirect(url_for("login"))

    g.usuario = usuario
    return None


def _destino_seguro(destino):
    """Evita redirecciones abiertas hacia otros dominios."""
    if not destino or not destino.startswith("/"):
        return False
    if "\\" in destino:
        return False
    partes = urlparse(destino)
    return not partes.scheme and not partes.netloc


@app.route("/")
def index():
    return redirect(url_for("dashboard"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("usuario_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        nombre_usuario = request.form.get("nombre_usuario", "").strip()
        password = request.form.get("contrasena", "")

        usuario = auth_service.authenticate(nombre_usuario, password)
        if usuario is None:
            # Mensaje genérico: no revelamos si el usuario existe o no.
            app.logger.warning(
                "Inicio de sesión fallido para usuario=%r", nombre_usuario
            )
            flash("Usuario o contraseña incorrectos.", "error")
            return render_template("login.html", nombre_usuario=nombre_usuario), 401

        # Evita fijación de sesión: se descarta cualquier sesión anterior.
        session.clear()
        session["usuario_id"] = usuario["id"]
        session.permanent = False

        app.logger.info(
            "Inicio de sesión correcto para usuario=%r", usuario["nombre_usuario"]
        )

        destino = request.form.get("next") or request.args.get("next")
        if not _destino_seguro(destino):
            destino = url_for("dashboard")
        return redirect(destino)

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Sesión cerrada correctamente.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html", usuario=g.usuario)


# ---------------------------------------------------------------------------
# Pacientes
# ---------------------------------------------------------------------------

def _datos_paciente_form():
    return {
        "documento": request.form.get("documento", ""),
        "nombres": request.form.get("nombres", ""),
        "apellidos": request.form.get("apellidos", ""),
        "fecha_nacimiento": request.form.get("fecha_nacimiento", ""),
        "telefono": request.form.get("telefono", ""),
        "correo": request.form.get("correo", ""),
        "direccion": request.form.get("direccion", ""),
    }


def _render_pacientes(form_data=None, editar_id=None, status=200):
    q = request.args.get("q", "").strip()

    paciente_editar = None
    if editar_id is not None:
        paciente = paciente_service.obtener_paciente(editar_id)
        if paciente and paciente["activo"]:
            paciente_editar = paciente

    valores = {
        "documento": "",
        "nombres": "",
        "apellidos": "",
        "fecha_nacimiento": "",
        "telefono": "",
        "correo": "",
        "direccion": "",
    }
    if paciente_editar:
        for campo in valores:
            valores[campo] = paciente_editar.get(campo) or ""
    if form_data:
        for campo in valores:
            valores[campo] = form_data.get(campo, "") or ""

    return render_template(
        "pacientes.html",
        pacientes=paciente_service.listar_pacientes(q),
        q=q,
        paciente_editar=paciente_editar,
        valores=valores,
    ), status


@app.route("/pacientes", methods=["GET", "POST"])
def pacientes():
    if request.method == "POST":
        datos = _datos_paciente_form()
        try:
            paciente_service.crear_paciente(datos)
        except paciente_service.PacienteError as error:
            flash(str(error), "error")
            return _render_pacientes(form_data=datos, status=400)
        flash("Paciente registrado correctamente.", "success")
        return redirect(url_for("pacientes"))

    editar = request.args.get("editar", "").strip()
    editar_id = int(editar) if editar.isdigit() else None
    if editar_id is not None:
        paciente = paciente_service.obtener_paciente(editar_id)
        if paciente is None or not paciente["activo"]:
            flash("El paciente que intentas editar no existe o está eliminado.", "error")
            editar_id = None
    return _render_pacientes(editar_id=editar_id)


@app.route("/pacientes/<int:paciente_id>/editar", methods=["POST"])
def editar_paciente(paciente_id):
    datos = _datos_paciente_form()
    try:
        paciente_service.actualizar_paciente(paciente_id, datos)
    except paciente_service.PacienteError as error:
        flash(str(error), "error")
        paciente = paciente_service.obtener_paciente(paciente_id)
        if paciente is None or not paciente["activo"]:
            return redirect(url_for("pacientes"))
        return _render_pacientes(form_data=datos, editar_id=paciente_id, status=400)
    flash("Paciente actualizado correctamente.", "success")
    return redirect(url_for("pacientes", q=request.args.get("q", "").strip() or None))


@app.route("/pacientes/<int:paciente_id>/eliminar", methods=["POST"])
def eliminar_paciente(paciente_id):
    try:
        paciente_service.eliminar_paciente(paciente_id)
    except paciente_service.PacienteError as error:
        flash(str(error), "error")
    else:
        flash("Paciente eliminado correctamente.", "success")
    return redirect(url_for("pacientes", q=request.args.get("q", "").strip() or None))


# ---------------------------------------------------------------------------
# Citas
# ---------------------------------------------------------------------------

def _datos_cita_form():
    return {
        "paciente_id": request.form.get("paciente_id", "").strip(),
        "medico_id": request.form.get("medico_id", "").strip(),
        "fecha_hora": request.form.get("fecha_hora", "").strip(),
        "duracion_minutos": request.form.get("duracion_minutos", "30").strip(),
        "motivo": request.form.get("motivo", "").strip(),
    }


def _filtros_citas():
    estado = request.args.get("estado", "").strip()
    if estado not in cita_service.ESTADOS_VALIDOS:
        estado = ""

    medico_id = request.args.get("medico_id", "").strip()
    if not medico_id.isdigit():
        medico_id = ""

    fecha = request.args.get("fecha", "").strip()
    if fecha:
        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            fecha = ""

    return {
        "estado": estado,
        "medico_id": medico_id,
        "fecha": fecha,
        "q": request.args.get("q", "").strip(),
    }


def _render_citas(form_data=None, editar_id=None, status=200):
    filtros = _filtros_citas()
    citas = cita_service.listar_citas(
        estado=filtros["estado"] or None,
        medico_id=filtros["medico_id"] or None,
        fecha=filtros["fecha"] or None,
        busqueda=filtros["q"] or None,
    )
    medicos = cita_service.listar_medicos()
    pacientes = paciente_service.listar_pacientes()

    cita_editar = None
    if editar_id is not None:
        cita_editar = cita_service.obtener_cita(editar_id)

    valores = {
        "paciente_id": "",
        "medico_id": "",
        "fecha_hora": "",
        "duracion_minutos": str(cita_service.DURACION_POR_DEFECTO),
        "motivo": "",
    }
    if cita_editar:
        valores["paciente_id"] = str(cita_editar["paciente_id"])
        valores["medico_id"] = str(cita_editar["medico_id"])
        valores["fecha_hora"] = cita_editar["fecha_hora"][:16].replace(" ", "T")
        valores["duracion_minutos"] = str(cita_editar["duracion_minutos"])
        valores["motivo"] = cita_editar["motivo"] or ""
    if form_data:
        for campo in valores:
            valores[campo] = form_data.get(campo, "") or ""

    return render_template(
        "citas.html",
        citas=citas,
        medicos=medicos,
        pacientes=pacientes,
        filtros=filtros,
        cita_editar=cita_editar,
        valores=valores,
    ), status


@app.route("/citas", methods=["GET", "POST"])
def citas():
    if request.method == "POST":
        datos = _datos_cita_form()
        try:
            cita_service.crear_cita(**datos)
        except cita_service.CitaError as error:
            flash(str(error), "error")
            return _render_citas(form_data=datos, status=400)
        flash("Cita registrada correctamente.", "success")
        return redirect(url_for("citas"))

    editar = request.args.get("editar", "").strip()
    editar_id = int(editar) if editar.isdigit() else None
    if editar_id is not None and cita_service.obtener_cita(editar_id) is None:
        flash("La cita que intentas editar no existe.", "error")
        editar_id = None
    return _render_citas(editar_id=editar_id)


@app.route("/citas/<int:cita_id>/editar", methods=["POST"])
def editar_cita(cita_id):
    datos = _datos_cita_form()
    try:
        cita_service.actualizar_cita(cita_id, **datos)
    except cita_service.CitaError as error:
        flash(str(error), "error")
        if cita_service.obtener_cita(cita_id) is None:
            return redirect(url_for("citas"))
        return _render_citas(form_data=datos, editar_id=cita_id, status=400)
    flash("Cita actualizada correctamente.", "success")
    return redirect(url_for("citas"))


@app.route("/citas/<int:cita_id>/estado", methods=["POST"])
def cambiar_estado_cita(cita_id):
    nuevo_estado = request.form.get("estado", "").strip()
    try:
        cita_service.cambiar_estado_cita(cita_id, nuevo_estado)
    except cita_service.CitaError as error:
        flash(str(error), "error")
    else:
        flash(f"Estado de la cita actualizado a {nuevo_estado}.", "success")
    return redirect(url_for("citas"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
