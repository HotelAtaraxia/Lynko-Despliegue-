from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from config.database import obtener_conexion
from config_templates import templates

router = APIRouter(tags=["Administración"])


@router.get("/Panel_examenes", response_class=HTMLResponse)
def ver_gestion_examenes(request: Request):
    try:
        with obtener_conexion() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT id_examen, id_materia, titulo, descripcion, duracion_minutos, "
                    "puntaje_minimo_aprobatorio, fecha_creacion FROM examenes ORDER BY id_examen DESC;"
                )
                retos = cursor.fetchall()

        return templates.TemplateResponse("admin_examenes.html", {
            "request": request,
            "retos": retos,
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al obtener exámenes: {e}")


@router.post("/crear_examen")
def crear_examen(
    titulo: str = Form(...),
    descripcion: str = Form(...),
    duracion: int = Form(...),
):
    try:
        ID_MATERIA_DEFECTO = 1
        PUNTAJE_MINIMO_DEFECTO = 60

        with obtener_conexion() as conexion:
            with conexion.cursor() as cursor:
                sql = """
                    INSERT INTO examenes
                    (id_materia, titulo, descripcion, duracion_minutos, puntaje_minimo_aprobatorio)
                    VALUES (%s, %s, %s, %s, %s) RETURNING id_examen;
                """
                valores = (ID_MATERIA_DEFECTO, titulo, descripcion, duracion, PUNTAJE_MINIMO_DEFECTO)

                cursor.execute(sql, valores)
                resultado = cursor.fetchone()
                if resultado:
                    return RedirectResponse(url="/admin/Panel_examenes", status_code=303)
                raise HTTPException(status_code=500, detail="No se pudo obtener el ID del examen creado.")

    except Exception as e:
        if "conexion" in locals() and conexion:
            conexion.rollback()
        raise HTTPException(status_code=500, detail=f"Error al crear examen: {e}")