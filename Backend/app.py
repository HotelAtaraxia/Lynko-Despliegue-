import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from config.database import obtener_conexion
from config_templates import templates
from models.auth import (
    eliminar_sesion_en_bd,
    enviar_correo_recuperacion,
    hashear_contrasena,
    login_usuario,
    registrar_nuevo_estudiante,
    verificar_token_en_bd,
)
from routers.admin import router as admin_router
from routers.estudiantes import router as estudiantes_router
from schemas.estudiante import ActualizarPasswordRequest, RecuperarRequest

COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://127.0.0.1:8000").split(",")
COOKIE_SESION = "usuario_session"

# 1. PRIMERO inicializamos la aplicación de FastAPI
app = FastAPI(title="Lynko API - Ecosistema Backend", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Definición de rutas base de directorios
BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "Frontend"
STATIC_DIR = FRONTEND_DIR / "static"
STORAGE_PHYSICAL_DIR = BASE_DIR / "storage"

# Archivos estáticos y almacenamiento (audios de los retos)
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
else:
    print(f"⚠️ Advertencia: No se encontró la carpeta static en: {STATIC_DIR}")

STORAGE_PHYSICAL_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/storage", StaticFiles(directory=str(STORAGE_PHYSICAL_DIR)), name="storage")

# 2. ROUTERS
app.include_router(admin_router)
app.include_router(estudiantes_router)


# ===========================================================================
# UTILIDADES
# ===========================================================================

def aplicar_anticache(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def contrasena_valida(contrasena: str) -> bool:
    return (
        len(contrasena) >= 8
        and re.search(r"[a-zA-Z]", contrasena) is not None
        and re.search(r"[0-9]", contrasena) is not None
    )


def actualizar_contrasena_con_token(token: str, nueva_contrasena: str) -> bool:
    """Valida el token de recuperación, guarda el hash y lo marca como usado."""
    with obtener_conexion() as conn:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT id_usuario FROM public.recuperacion_contrasena
                WHERE token_recuperacion = %s
                  AND fecha_expiracion > CURRENT_TIMESTAMP
                  AND utilizado = FALSE;
            """, (token,))
            res = cursor.fetchone()

            if not res:
                return False

            cursor.execute("""
                UPDATE public.usuarios
                SET "contraseña" = %s
                WHERE id_usuario = %s;
            """, (hashear_contrasena(nueva_contrasena), res[0]))

            cursor.execute("""
                UPDATE public.recuperacion_contrasena
                SET utilizado = TRUE
                WHERE token_recuperacion = %s;
            """, (token,))

            conn.commit()
            return True


# ===========================================================================
# 3. MIDDLEWARE DE AUTENTICACIÓN
# ===========================================================================

RUTAS_PUBLICAS = {"/login", "/logout", "/registro", "/", "/favicon.ico"}
PREFIJOS_PUBLICOS = ("/static", "/api/auth/", "/api/preguntas-landing")


@app.middleware("http")
async def middleware_autenticacion_global(request: Request, call_next):
    path = request.url.path

    if path in RUTAS_PUBLICAS or path.startswith(PREFIJOS_PUBLICOS):
        return await call_next(request)

    session_cookie = request.cookies.get(COOKIE_SESION)

    if not session_cookie:
        response = RedirectResponse(url="/login?error=Debes+iniciar+sesion", status_code=303)
        return aplicar_anticache(response)

    try:
        _, rol, token = session_cookie.split(":")
    except ValueError:
        response = RedirectResponse(url="/login?error=Sesion+invalida", status_code=303)
        response.delete_cookie(COOKIE_SESION)
        return aplicar_anticache(response)

    # Validamos en la tabla 'sesiones' si el token sigue activo
    if not verificar_token_en_bd(token):
        response = RedirectResponse(url="/login?error=Sesion+expirada+o+cerrada", status_code=303)
        response.delete_cookie(COOKIE_SESION)
        return aplicar_anticache(response)

    if path.startswith("/admin") and rol != "admin":
        response = RedirectResponse(url="/login?error=Acceso+denegado", status_code=303)
        return aplicar_anticache(response)

    response = await call_next(request)
    return aplicar_anticache(response)


# ===========================================================================
# 4. MANEJO DE ERRORES GLOBALES
# ===========================================================================

async def error_404_personalizado(request: Request, exc: Exception):
    # Si el navegador busca el favicon y no está, devolvemos 204 (sin contenido)
    if request.url.path == "/favicon.ico":
        return HTMLResponse(status_code=204)

    return HTMLResponse(
        content="""
        <div style="font-family: Arial, sans-serif; text-align: center; margin-top: 50px;">
            <h2>⚠️ Error 404: La página solicitada no existe</h2>
            <p>La ruta solicitada no fue encontrada en el servidor.</p>
            <a href="/" style="color: blue; text-decoration: underline;">Volver al inicio</a>
        </div>
        """,
        status_code=404,
    )


async def error_500_personalizado(request: Request, exc: Exception):
    print(f"🔥 Error Crítico 500: {exc}")
    return HTMLResponse(
        content="<h2>⚠️ Error Interno en Lynko</h2><p>Inténtalo más tarde o contacta al soporte.</p>",
        status_code=500,
    )


app.add_exception_handler(404, error_404_personalizado)
app.add_exception_handler(500, error_500_personalizado)


# ===========================================================================
# RUTAS PÚBLICAS (Frontend Views)
# ===========================================================================

@app.get("/", response_class=HTMLResponse)
def index_landing(request: Request):
    return templates.TemplateResponse(request=request, name="landing.html")


@app.get("/login", response_class=HTMLResponse)
def vista_login(request: Request, error: Optional[str] = None, msg: Optional[str] = None):
    return templates.TemplateResponse(
        request=request, name="login.html",
        context={"request": request, "error": error, "msg": msg},
    )


@app.get("/olvide-contrasena", response_class=HTMLResponse)
def vista_olvide_contrasena(request: Request, msg: Optional[str] = None, error: Optional[str] = None):
    return templates.TemplateResponse(
        request=request, name="olvide_contrasena.html",
        context={"request": request, "msg": msg, "error": error},
    )


@app.get("/registro", response_class=HTMLResponse)
def vista_registro(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse(
        request=request, name="registro.html",
        context={"request": request, "error": error},
    )


# ===========================================================================
# ENDPOINTS DE AUTENTICACIÓN (Procesamiento)
# ===========================================================================

@app.post("/login")
def procesar_login(correo: str = Form(...), contrasena: str = Form(...)):
    resultado_login = login_usuario(correo, contrasena)

    if not resultado_login:
        return RedirectResponse(
            url="/login?error=Credenciales+incorrectas+o+cuenta+inactiva", status_code=303
        )

    id_u, _, rol_limpio, token_sesion = resultado_login
    url_redirect = "/admin" if rol_limpio == "admin" else f"/inicio-estudiante/{id_u}"

    response = RedirectResponse(url=url_redirect, status_code=303)
    # Cookie con id, rol y token de sesión único
    response.set_cookie(
        key=COOKIE_SESION,
        value=f"{id_u}:{rol_limpio}:{token_sesion}",
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,  # en Render: COOKIE_SECURE=true
    )
    return response


@app.post("/registro")
def procesar_registro(nombre: str = Form(...), correo: str = Form(...), contrasena: str = Form(...)):
    exito, resultado = registrar_nuevo_estudiante(nombre, correo, contrasena)

    if exito:
        return RedirectResponse(url=f"/inicio-estudiante/{resultado}", status_code=303)

    return RedirectResponse(url=f"/registro?error={quote_plus(str(resultado))}", status_code=303)


@app.post("/api/auth/solicitar-recuperacion")
async def solicitar_recuperacion(datos: RecuperarRequest):
    mensaje_generico = "Si el correo está registrado, se le ha enviado un mensaje."
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT id_usuario FROM public.usuarios WHERE correo = %s;", (datos.correo,))
                user = cursor.fetchone()

                # Respuesta genérica para no revelar qué correos existen
                if not user:
                    return {"mensaje": mensaje_generico}

                token_recu = secrets.token_hex(32)
                expiracion = datetime.now() + timedelta(minutes=15)

                cursor.execute("""
                    INSERT INTO public.recuperacion_contrasena (id_usuario, token_recuperacion, fecha_expiracion)
                    VALUES (%s, %s, %s);
                """, (user[0], token_recu, expiracion))
                conn.commit()

        enviar_correo_recuperacion(datos.correo, token_recu)
        return {"mensaje": mensaje_generico}

    except Exception as e:
        print(f"Error en solicitud de recuperación: {e}")
        raise HTTPException(status_code=400, detail="No se pudo procesar la solicitud.") from e


@app.post("/cambiar-contrasena")
def procesar_cambiar_contrasena(token: str = Form(...), nueva_contrasena: str = Form(...)):
    if not contrasena_valida(nueva_contrasena):
        return RedirectResponse(
            url="/login?error=La+contrasena+debe+tener+8+caracteres+con+letras+y+numeros",
            status_code=303,
        )

    if not actualizar_contrasena_con_token(token, nueva_contrasena):
        return RedirectResponse(url="/login?error=Token+expirado+o+invalido", status_code=303)

    return RedirectResponse(url="/login?msg=Contrasena+actualizada+con+exito", status_code=303)


@app.post("/api/auth/actualizar-password")
async def actualizar_password(datos: ActualizarPasswordRequest):
    if not contrasena_valida(datos.nueva_contrasena):
        raise HTTPException(
            status_code=400,
            detail="La contraseña debe tener mínimo 8 caracteres con letras y números.",
        )

    try:
        actualizada = actualizar_contrasena_con_token(datos.token, datos.nueva_contrasena)
    except Exception as e:
        print(f"Error al actualizar contraseña: {e}")
        raise HTTPException(status_code=400, detail="No se pudo actualizar la contraseña.") from e

    if not actualizada:
        raise HTTPException(status_code=400, detail="El token es inválido o ha expirado.")

    return {"mensaje": "Contraseña actualizada con éxito"}


@app.get("/logout")
@app.post("/logout")
def cerrar_sesion(request: Request):
    session_cookie = request.cookies.get(COOKIE_SESION)

    if session_cookie:
        partes = session_cookie.split(":")
        if len(partes) == 3:
            # Borramos el token de la tabla 'sesiones' en PostgreSQL
            eliminar_sesion_en_bd(partes[2])

    response = RedirectResponse(url="/login?error=Has+cerrado+sesion+correctamente", status_code=303)
    response.delete_cookie(COOKIE_SESION)
    return aplicar_anticache(response)