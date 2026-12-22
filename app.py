"""Aplicación web de DermaCare Manager.

Contiene la configuración de Flask, las rutas de autenticación, el middleware
de protección y el arranque de la aplicación.
"""

import os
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
from services import auth_service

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


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
