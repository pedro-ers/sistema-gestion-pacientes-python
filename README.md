# DermaCare Manager

Aplicación web de gestión para una clínica dermatológica desarrollada con **Flask**, **SQLite** y **bcrypt**. Permite autenticar usuarios, administrar pacientes, gestionar la agenda de citas con control de solapamientos, exportar la agenda diaria a CSV y registrar las operaciones y fallos en `app.log`.

Repositorio: <https://github.com/pedro-ers/sistema-gestion-pacientes-python>

---

## Capturas de pantalla

> Capturas tomadas con una base de datos de demostración temporal; no contienen datos reales.

| Inicio de sesión | Panel |
| --- | --- |
| ![Inicio de sesión](docs/screenshots/login.png) | ![Panel](docs/screenshots/dashboard.png) |

| Pacientes | Agenda de citas |
| --- | --- |
| ![Pacientes](docs/screenshots/pacientes.png) | ![Agenda de citas](docs/screenshots/citas.png) |

---

## Funcionalidades

### Autenticación y sesiones
- Inicio y cierre de sesión.
- Contraseñas almacenadas con hash **bcrypt**; nunca se guardan en texto plano.
- Sesiones con cookie `HttpOnly` y `SameSite=Lax`.
- Middleware `before_request` que protege todas las rutas salvo `login` y `static`.
- Validación de redirecciones `next` para evitar redirecciones abiertas.
- Comprobación en cada petición de que el usuario de la sesión sigue existiendo y activo.

### Pacientes
- Alta, edición, listado y borrado lógico (`activo = 0`).
- Búsqueda por documento, nombres, apellidos, nombre completo, teléfono o correo.
- Validación de campos obligatorios, longitudes, correo, teléfono y fecha de nacimiento no futura.
- Documento único sin distinguir mayúsculas/minúsculas.
- Los pacientes eliminados desaparecen de los listados y búsquedas, pero conservan su historial de citas.

### Citas
- Creación, listado con filtros (paciente, estado, médico y fecha), reprogramación y cambio de estado.
- Validación de que el paciente y el médico existen y están activos.
- **Control anticolisiones:** antes de crear o reprogramar una cita se busca, dentro de una transacción `BEGIN IMMEDIATE`, cualquier cita no cancelada del mismo médico cuyo intervalo se solape.
- Índice único parcial en SQLite como red de seguridad para evitar dos citas activas del mismo médico con el mismo inicio.
- Estados: `Programada → Completada`, `Programada → Cancelada`. `Completada` y `Cancelada` son estados finales.
- Cancelar una cita libera el horario para una nueva cita.
- Solo se pueden reprogramar citas en estado `Programada`.

### Reportes
- Exportación de la agenda diaria a CSV mediante SQL `JOIN` entre `citas`, `pacientes` y `usuarios`.
- Incluye todos los estados de las citas del día, ordenadas por hora.
- Columnas: `Fecha y hora`, `Duración (min)`, `Estado`, `Documento paciente`, `Paciente`, `Médico`, `Motivo`.
- CSV con BOM UTF-8 para que Excel reconozca los acentos.
- Descarga desde el Panel (agenda de hoy) o desde Citas (fecha seleccionada en el filtro).
- Ruta directa: `GET /reportes/agenda.csv?fecha=AAAA-MM-DD`. Si se omite `fecha`, se exporta el día actual.

### Logging
- Registro centralizado en `app.log`, en la raíz del proyecto, con formato:

```text
fecha_hora | NIVEL | logger | mensaje
```

- Eventos registrados:
  - Inicio de sesión correcto y fallido (`app`).
  - Altas, actualizaciones y borrado lógico de pacientes.
  - Creación, reprogramación y cambios de estado de citas.
  - Conflictos de horario y rechazos de validación.
  - Exportaciones exitosas, fechas inválidas y fallos de base de datos.
  - Errores inesperados con traza completa mediante `logger.exception`.
- `app.log` está ignorado por Git (`*.log`).

---

## Tecnologías

- **Python 3.13** (probado con 3.13.7)
- **Flask 3.1.3**
- **SQLite** mediante el módulo estándar `sqlite3` (motor 3.50.4 en el entorno de desarrollo)
- **bcrypt 5.1.0**
- **pytest 9.2.0**
- **Jinja2**, HTML y CSS para la interfaz

No requiere servidor de base de datos externo ni framework de JavaScript: SQLite está embebido y los datos se guardan en `dermacare.db`.

---

## Estructura del proyecto

```text
DermaCare Manager_Python/
├── app.py                  # Aplicación Flask: rutas, middleware y logging
├── database.py             # Conexión SQLite, esquema DDL e init_db()
├── requirements.txt        # Dependencias fijadas
├── .gitignore
├── services/
│   ├── auth_service.py     # Hash bcrypt y autenticación
│   ├── paciente_service.py # CRUD, búsqueda y borrado lógico de pacientes
│   ├── cita_service.py     # Agenda, estados y validación anticolisiones
│   └── reporte_service.py  # SQL JOIN y generación del CSV diario
├── templates/
│   ├── base.html           # Plantilla base y navegación
│   ├── login.html
│   ├── dashboard.html
│   ├── pacientes.html
│   └── citas.html
├── static/
│   └── styles.css
├── tests/
│   ├── test_citas.py       # Pruebas de pacientes, citas y anticolisiones
│   └── test_reportes.py    # Pruebas de reportes, CSV, HTTP y logging
└── docs/
    └── screenshots/
        ├── login.png
        ├── dashboard.png
        ├── pacientes.png
        └── citas.png
```

Archivos generados localmente y no versionados:

- `venv/`: entorno virtual.
- `dermacare.db`: base de datos SQLite local.
- `app.log`: registro de ejecución.
- `__pycache__/`, `.pytest_cache/`: cachés de Python y pytest.

---

## Arquitectura

El proyecto separa responsabilidades en capas:

```text
Navegador
   │
   ▼
app.py  (rutas, sesión, middleware, respuesta HTTP)
   │
   ▼
services/*  (reglas de negocio, validaciones, transacciones)
   │
   ▼
database.py  (get_connection(), init_db(), esquema SQLite)
   │
   ▼
dermacare.db
```

- `app.py`: capa web. No escribe SQL; llama a los servicios y renderiza plantillas o construye respuestas.
- `services/*`: lógica de negocio y acceso a datos mediante consultas parametrizadas con `?`.
- `database.py`: única capa que abre conexiones y define el esquema.
- `templates/` y `static/`: presentación.
- `tests/`: pruebas aisladas con bases de datos temporales.

---

## Instalación y ejecución

### 1. Clonar el repositorio

```powershell
git clone https://github.com/pedro-ers/sistema-gestion-pacientes-python.git
cd sistema-gestion-pacientes-python
```

### 2. Crear el entorno virtual e instalar dependencias

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Si prefieres activar el entorno:

```powershell
.\venv\Scripts\Activate.ps1
```

### 3. Crear usuarios iniciales

Al arrancar por primera vez se crea `dermacare.db` con las tablas vacías. Como la base de datos no se versiona, hay que crear al menos un usuario para poder iniciar sesión.

Ejecuta este bloque una vez desde la raíz del proyecto en PowerShell:

```powershell
@'
from database import get_connection, init_db
from services.auth_service import hash_password

init_db()
conn = get_connection()
try:
    conn.execute(
        "INSERT INTO usuarios (nombre_usuario, contrasena_hash, nombre_completo, rol) "
        "VALUES (?, ?, ?, ?)",
        ("admin", hash_password("Admin123!"), "Administradora", "administrador"),
    )
    conn.execute(
        "INSERT INTO usuarios (nombre_usuario, contrasena_hash, nombre_completo, rol) "
        "VALUES (?, ?, ?, ?)",
        ("dra.garcia", hash_password("Medico123!"), "Dra. Elena García", "medico"),
    )
    conn.commit()
finally:
    conn.close()
'@ | .\venv\Scripts\python.exe -
```

Credenciales de desarrollo resultantes:

| Usuario | Contraseña | Rol |
| --- | --- | --- |
| `admin` | `Admin123!` | administrador |
| `dra.garcia` | `Medico123!` | medico |

> Cambia estas contraseñas antes de usar la aplicación con datos reales y no publiques credenciales productivas en el repositorio.

### 4. Arrancar la aplicación

```powershell
.\venv\Scripts\python.exe app.py
```

Abre <http://127.0.0.1:5000> en el navegador.

### 5. Ejecutar las pruebas

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

Resultado esperado: **36 passed**.

---

## Uso

1. **Iniciar sesión** con un usuario activo.
2. **Panel:** accesos a Pacientes, Citas y exportación de la agenda de hoy.
3. **Pacientes:**
   - Buscar por documento, nombre, apellido, teléfono o correo.
   - Registrar un paciente con el formulario.
   - Editar o eliminar lógicamente desde el listado.
4. **Citas:**
   - Filtrar por paciente, estado, médico y fecha.
   - Crear una cita indicando paciente, médico, fecha/hora, duración y motivo.
   - Reprogramar o cambiar el estado de citas `Programada`.
   - Exportar a CSV la agenda de la fecha filtrada.
5. **Exportar agenda diaria:**
   - Botón **Exportar agenda de hoy (CSV)** en el Panel.
   - Botón **Exportar agenda (CSV)** en Citas.
   - URL directa: `http://127.0.0.1:5000/reportes/agenda.csv?fecha=2026-12-23`.
6. **Revisar logs:**

```powershell
Get-Content app.log -Tail 20
```

Ejemplo de salida CSV:

```csv
Fecha y hora,Duración (min),Estado,Documento paciente,Paciente,Médico,Motivo
2026-12-23 08:30,30,Completada,1002,Luis Gómez,Dr. Carlos López,Primera consulta
2026-12-23 09:30,45,Programada,1001,Ana Pérez,Dra. Elena García,Revisión de tratamiento
```

---

## Rutas principales

| Método | Ruta | Endpoint | Requiere sesión | Descripción |
| --- | --- | --- | --- | --- |
| `GET` | `/` | `index` | Sí | Redirige al panel. |
| `GET`, `POST` | `/login` | `login` | No | Formulario e inicio de sesión. |
| `POST` | `/logout` | `logout` | Sí | Cierra la sesión. |
| `GET` | `/dashboard` | `dashboard` | Sí | Panel principal. |
| `GET`, `POST` | `/pacientes` | `pacientes` | Sí | Listado/búsqueda y alta de pacientes. |
| `POST` | `/pacientes/<id>/editar` | `editar_paciente` | Sí | Actualiza un paciente activo. |
| `POST` | `/pacientes/<id>/eliminar` | `eliminar_paciente` | Sí | Borrado lógico de un paciente. |
| `GET`, `POST` | `/citas` | `citas` | Sí | Agenda con filtros y alta de citas. |
| `POST` | `/citas/<id>/editar` | `editar_cita` | Sí | Reprograma una cita `Programada`. |
| `POST` | `/citas/<id>/estado` | `cambiar_estado_cita` | Sí | Completa o cancela una cita. |
| `GET` | `/reportes/agenda.csv` | `exportar_agenda` | Sí | Descarga la agenda diaria en CSV. |
| `GET` | `/static/<path>` | `static` | No | Recursos estáticos (CSS). |

---

## Modelo de datos

### Tabla `usuarios`
- `id`: clave primaria.
- `nombre_usuario`: único, sin distinguir mayúsculas/minúsculas.
- `contrasena_hash`: hash bcrypt.
- `nombre_completo`.
- `rol`: `administrador`, `medico` o `recepcionista`.
- `activo`: `1` activo, `0` inactivo.
- `fecha_registro`.

### Tabla `pacientes`
- `id`: clave primaria.
- `documento`: único, sin distinguir mayúsculas/minúsculas.
- `nombres`, `apellidos`.
- `fecha_nacimiento`, `telefono`, `correo`, `direccion`: opcionales.
- `activo`: `1` activo, `0` eliminado lógicamente.
- `fecha_registro`.

### Tabla `citas`
- `id`: clave primaria.
- `paciente_id`: clave foránea a `pacientes(id)`.
- `medico_id`: clave foránea a `usuarios(id)`.
- `fecha_hora`: texto en formato `AAAA-MM-DD HH:MM:SS`.
- `duracion_minutos`: entero positivo; por defecto `30`.
- `motivo`: opcional.
- `estado`: `Programada`, `Completada` o `Cancelada`.
- `fecha_creacion`.

### Índice de unicidad parcial

```sql
CREATE UNIQUE INDEX IF NOT EXISTS idx_citas_medico_fecha_activa
    ON citas (medico_id, fecha_hora)
    WHERE estado <> 'Cancelada';
```

Impide dos citas no canceladas del mismo médico con el mismo inicio, pero permite reutilizar el horario de una cita cancelada. Los solapamientos parciales se validan en `cita_service._buscar_conflicto()`.

### Reglas de negocio importantes

- Las citas se comparan como intervalos semiabiertos `[inicio, fin)`: dos citas seguidas (por ejemplo 09:00–09:30 y 09:30–10:00) no se solapan.
- `BEGIN IMMEDIATE` bloquea la escritura antes de comprobar conflictos, evitando que dos peticiones simultáneas inserten citas solapadas.
- El borrado de pacientes es lógico: no se ejecuta `DELETE`.
- Las citas de un paciente eliminado lógicamente permanecen en el historial, pero no se pueden crear ni reprogramar citas nuevas hacia él.
- Todas las consultas usan parámetros `?`; nunca se concatenan valores del usuario en el SQL.

---

## Pruebas

El proyecto incluye **36 pruebas unitarias y de integración** con pytest:

- `tests/test_citas.py` (18 pruebas):
  - Creación y normalización de citas.
  - Rechazo de solapamientos parciales y exactos.
  - Citas consecutivas y mismo horario con otro médico.
  - Liberación del horario al cancelar.
  - Reprogramación y conflictos al reprogramar.
  - Transiciones de estado y estados finales.
  - Validación de médico y paciente.
  - Borrado lógico de pacientes y su efecto en las citas.
- `tests/test_reportes.py` (18 pruebas):
  - SQL JOIN, orden y filtro por día.
  - Generación de CSV con BOM, cabeceras y campos con comas/acentos.
  - Día sin citas y fechas inválidas.
  - Fecha omitida (usa hoy).
  - Registro de exportaciones, errores de base de datos y fallos inesperados.
  - Ruta HTTP protegida, cabeceras de descarga y redirecciones con `flash`.
  - Presencia de enlaces de exportación en las plantillas.

Las pruebas usan bases de datos temporales y no modifican `dermacare.db`.

---

## Seguridad y limitaciones

### Medidas implementadas
- Consultas SQL parametrizadas con `?`.
- Contraseñas con hash bcrypt; nunca se devuelve el hash en las funciones de autenticación.
- Cookie de sesión `HttpOnly` y `SameSite=Lax`.
- Protección de rutas mediante middleware.
- Validación de redirecciones `next`.
- Validación y normalización de datos en los servicios.
- Transacciones para las operaciones de escritura.

### Limitaciones actuales
- No hay protección CSRF en los formularios.
- No hay control de permisos por rol en las rutas: cualquier usuario autenticado puede gestionar pacientes y citas.
- No hay bloqueo por intentos fallidos de inicio de sesión ni recuperación de contraseña.
- SQLite es una base local/embebida; para despliegues con muchos usuarios concurrentes convendría un servidor de base de datos.
- `app.log` no rota automáticamente; en producción conviene usar `RotatingFileHandler`.
- La exportación CSV no neutraliza fórmulas que empiecen por `=`, `+`, `-` o `@`; si los datos no son confiables, deben sanitizarse antes de abrir el archivo en Excel.
- En producción hay que definir `SECRET_KEY` por variable de entorno, servir por HTTPS y activar `SESSION_COOKIE_SECURE=True`; el servidor de desarrollo de Flask no es apto para producción.
- El tamaño máximo de contraseña es de 72 bytes en UTF-8, debido a la limitación de bcrypt.

---

## Estado del proyecto

Proyecto integrador completo con las siguientes fases implementadas:

1. Configuración inicial y esquema SQLite.
2. Autenticación con bcrypt y control de sesiones.
3. Gestión de pacientes y agenda de citas con validación anticolisiones.
4. Exportación automática de agenda diaria en CSV y logging en `app.log`.
5. Pruebas, documentación y capturas de la interfaz.
