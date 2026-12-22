"""Servicio de autenticación: hashing de contraseñas y verificación de credenciales.

Este módulo no conoce Flask ni las sesiones: solo trabaja con la tabla
``usuarios``. La capa web (``app.py``) es la que decide qué hacer con el
resultado de ``authenticate``.
"""

import bcrypt
    
from database import get_connection

# bcrypt solo considera los primeros 72 bytes de la contraseña. En lugar de
# truncar en silencio, rechazamos contraseñas más largas.
MAX_PASSWORD_BYTES = 72


def hash_password(password):
    """Devuelve el hash bcrypt de ``password`` como texto.

    Lanza ``ValueError`` si la contraseña está vacía o supera los 72 bytes.
    """
    if not isinstance(password, str) or not password:
        raise ValueError("La contraseña no puede estar vacía.")

    password_bytes = password.encode("utf-8")
    if len(password_bytes) > MAX_PASSWORD_BYTES:
        raise ValueError("La contraseña no puede superar los 72 bytes en UTF-8.")

    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password, password_hash):
    """Comprueba si ``password`` corresponde a ``password_hash``.

    Devuelve ``False`` ante un hash inválido o un tipo incorrecto, en lugar de
    propagar una excepción.
    """
    if not isinstance(password, str) or not isinstance(password_hash, str):
        return False

    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def authenticate(nombre_usuario, password):
    """Verifica las credenciales y devuelve los datos públicos del usuario.

    Devuelve un diccionario con ``id``, ``nombre_usuario``, ``nombre_completo``
    y ``rol`` si las credenciales son correctas y la cuenta está activa.
    Devuelve ``None`` en cualquier otro caso.

    El hash de la contraseña nunca sale de esta función.
    """
    if not isinstance(nombre_usuario, str) or not isinstance(password, str):
        return None

    nombre_usuario = nombre_usuario.strip()
    if not nombre_usuario or not password:
        return None

    conn = get_connection()
    try:
        fila = conn.execute(
            """
            SELECT id, nombre_usuario, nombre_completo, rol, contrasena_hash, activo
            FROM usuarios
            WHERE nombre_usuario = ?
            """,
            (nombre_usuario,),
        ).fetchone()
    finally:
        conn.close()

    if fila is None or not fila["activo"]:
        return None

    if not verify_password(password, fila["contrasena_hash"]):
        return None

    return {
        "id": fila["id"],
        "nombre_usuario": fila["nombre_usuario"],
        "nombre_completo": fila["nombre_completo"],
        "rol": fila["rol"],
    }


def get_user_by_id(usuario_id):
    """Devuelve los datos públicos de un usuario activo o ``None``.

    Se usa en cada petición para comprobar que la cuenta de la sesión sigue
    existiendo y activa.
    """
    conn = get_connection()
    try:
        fila = conn.execute(
            """
            SELECT id, nombre_usuario, nombre_completo, rol, activo
            FROM usuarios
            WHERE id = ?
            """,
            (usuario_id,),
        ).fetchone()
    finally:
        conn.close()

    if fila is None or not fila["activo"]:
        return None

    return {
        "id": fila["id"],
        "nombre_usuario": fila["nombre_usuario"],
        "nombre_completo": fila["nombre_completo"],
        "rol": fila["rol"],
    }
