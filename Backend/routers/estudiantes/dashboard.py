import secrets
from typing import Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, Request, Form, HTTPException, Query, status, Depends, Body
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
import psycopg2
import psycopg2.extras

from config.database import obtener_conexion
from config_templates import templates
from schemas.estudiante import (
    EstudianteActualizar,
    RecuperarRequest,
    ActualizarPasswordRequest,
    MinijuegoRequest,
    RespuestaEstudianteCompletar,
)
from models.estudiantes import (
    consultar_dashboard_estudiante_db,
    actualizar_perfil_estudiante_db,
    obtener_todos_logros_con_estado_db,
    obtener_contexto_base,
    obtener_todos_los_avatares_db,
    actualizar_avatar_estudiante_db,
    obtener_items_desbloqueados_db,
)

router = APIRouter(tags=["Estudiantes"])


@router.get("/inicio-estudiante/{id_usuario}", response_class=HTMLResponse)
def dashboard_estudiante_principal(id_usuario: int, request: Request):
    print(f"🟢 1. Entró a la ruta /inicio-estudiante/ con ID: {id_usuario}")
    contexto_base = obtener_contexto_base(id_usuario)

    datos_usuario = None
    actividades_lista = []

    with obtener_conexion() as conexion:
        with conexion.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
            cursor.execute(
                "SELECT id_usuario, nombre, correo, puntaje_total, nivel, dias_racha FROM usuarios WHERE id_usuario = %s;",
                (id_usuario,),
            )
            datos_usuario = cursor.fetchone()

            if datos_usuario:
                nivel_usuario = datos_usuario.get("nivel", 1)
                cursor.execute(
                    "SELECT id_examen, titulo, descripcion, puntaje_minimo_aprobatorio FROM examenes WHERE nivel = %s;",
                    (nivel_usuario,),
                )
                actividades_raw = cursor.fetchall()

                for act in actividades_raw:
                    actividades_lista.append({
                        "id_examen": act.get("id_examen"),
                        "titulo": act.get("titulo"),
                        "descripcion": act.get("descripcion"),
                        "puntaje_minimo": act.get("puntaje_minimo_aprobatorio"),
                    })

    print(f"🟢 2. Datos directos de usuario obtenidos: {datos_usuario}")

    if not datos_usuario:
        print("❌ 4. El usuario no existe en la BD, redirigiendo...")
        return RedirectResponse(url="/login?error=Usuario+no+encontrado", status_code=303)

    contexto = {
        "request": request,
        "id_usuario": id_usuario,
        **contexto_base,
        "nombre": datos_usuario.get("nombre"),
        "puntos": datos_usuario.get("puntaje_total", 0),
        "nivel": datos_usuario.get("nivel", 1),
        "racha": datos_usuario.get("dias_racha", 0),
        "id_avatar_seleccionado": "",
        "progreso": {},
        "logros": [],
        "elementos": [],
        "actividades": actividades_lista,
        "notificaciones": [],
        "notificaciones_no_leidas": 0,
        "imagenes": {
            "Matemáticas": "",
            "Español": "",
            "Biología": "",
            "Bienestar": "",
        },
    }

    print("🟢 3. Renderizando plantilla final con éxito...")
    return templates.TemplateResponse(request=request, name="inicio_lynko.html", context=contexto)


@router.get("/perfil-estudiante/{id_usuario}", response_class=HTMLResponse)
def vista_perfil(id_usuario: int, request: Request):
    print(f"🟢 Solicitando perfil para usuario ID: {id_usuario}")
    """Muestra datos detallados del perfil del estudiante y sus avatares."""

    resultado = consultar_dashboard_estudiante_db(id_usuario)
    print(f"🔍 [DEBUG] Lo que devolvió la BD es: {resultado} (Tipo: {type(resultado)})")

    if not resultado or not isinstance(resultado, tuple) or len(resultado) != 3:
        print("⚠️ Redirigiendo al login por datos inválidos o None")
        return RedirectResponse(url="/login?error=Error+en+base+de+datos", status_code=303)

    datos_usuario, progreso, logros = resultado

    if not datos_usuario:
        return RedirectResponse(url="/login?error=Usuario+no+encontrado", status_code=303)

    lista_avatares = obtener_todos_los_avatares_db()
    items_desbloqueados = obtener_items_desbloqueados_db(id_usuario)
    contexto_base = obtener_contexto_base(id_usuario)

    contexto = {
        "request": request,
        "id_usuario": id_usuario,
        **contexto_base,
        "nombre": datos_usuario.get("nombre"),
        "correo": datos_usuario.get("correo"),
        "puntos": datos_usuario.get("puntaje_total"),
        "nivel": datos_usuario.get("nivel"),
        "racha": datos_usuario.get("dias_racha"),
        "avatar_perfil": datos_usuario.get("link_avatar_perfil") or datos_usuario.get("link_imagen"),
        "avatar_actual": datos_usuario.get("link_imagen"),
        "lista_avatares": lista_avatares,
        "items_desbloqueados": items_desbloqueados,
        "progreso": progreso,
        "logros": logros,
    }

    return templates.TemplateResponse(
        request=request,
        name="Perfil.html",
        context=contexto,
    )


@router.get("/ajustes-estudiante/{id_usuario}", response_class=HTMLResponse)
def vista_ajustes(id_usuario: int, request: Request):
    datos_user = obtener_contexto_base(id_usuario)
    return templates.TemplateResponse(
        request=request,
        name="Ajustes.html",
        context={"request": request, "id_usuario": id_usuario, **datos_user},
    )


@router.post("/ajustes-estudiante/{id_usuario}/guardar")
async def guardar_ajustes_estudiante(
    id_usuario: int,
    request: Request,
    datos: EstudianteActualizar = Depends(EstudianteActualizar.as_form),
):
    try:
        nueva_pass = datos.contrasena if datos.contrasena and datos.contrasena.strip() != "" else None

        exito = actualizar_perfil_estudiante_db(
            id_usuario=id_usuario,
            nombre=datos.nombre,
            correo=datos.correo,
            contrasena_hash=nueva_pass,
        )

        if exito:
            return RedirectResponse(
                url=f"/perfil-estudiante/{id_usuario}?msg=¡Contraseña+y+datos+actualizados+correctamente!",
                status_code=303,
            )
        return RedirectResponse(
            url=f"/ajustes-estudiante/{id_usuario}?error=No+se+pudo+actualizar",
            status_code=303,
        )

    except Exception as e:
        print(f"⚠️ Error al guardar ajustes: {e}")
        return RedirectResponse(
            url=f"/ajustes-estudiante/{id_usuario}?error=Error+interno",
            status_code=303,
        )


@router.post("/perfil/actualizar-avatar")
async def procesar_cambio_avatar(
    request: Request,
    id_avatar: int = Form(...),
    id_usuario: Optional[int] = Form(None),
):
    if not id_usuario:
        id_usuario = request.session.get("id_usuario")

    if not id_usuario:
        return RedirectResponse(url="/login?error=Sesion+expirada", status_code=303)

    exito = actualizar_avatar_estudiante_db(id_usuario, id_avatar)

    if exito:
        return RedirectResponse(
            url=f"/perfil-estudiante/{id_usuario}?msg=Avatar+actualizado+con+exito",
            status_code=303,
        )
    return RedirectResponse(
        url=f"/perfil-estudiante/{id_usuario}?error=No+se+pudo+actualizar+el+avatar",
        status_code=303,
    )


@router.get("/recompensas-estudiante/{id_usuario}", response_class=HTMLResponse)
def vista_recompensas(id_usuario: int, request: Request):
    """Muestra logros alcanzados y pendientes."""
    contexto_base = obtener_contexto_base(id_usuario)
    todos_logros = obtener_todos_logros_con_estado_db(id_usuario)

    alcanzados = [l for l in todos_logros if l["obtenido"]]
    pendientes = [l for l in todos_logros if not l["obtenido"]]

    return templates.TemplateResponse(
        request=request,
        name="Recompensas.html",
        context={
            "request": request,
            "id_usuario": id_usuario,
            **contexto_base,
            "logros_alcanzados": alcanzados,
            "logros_pendientes": pendientes,
        },
    )