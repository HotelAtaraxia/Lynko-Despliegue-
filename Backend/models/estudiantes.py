import unicodedata
from datetime import datetime
from typing import Any, Dict, Optional

import psycopg2.extras

from config.database import obtener_conexion
from models.auth import hashear_contrasena

# Consulta reutilizada en varias funciones
SQL_EJERCICIOS_COMPLETAR = """
    SELECT id_completar_espacio, frase, imagen_url, palabra_faltante
    FROM public.completar_espacio_actividad
    WHERE id_actividad = %s
    ORDER BY id_completar_espacio ASC;
"""


def _col(fila, nombre: str, indice: int):
    """Lee una columna sin importar si el cursor devuelve diccionarios o tuplas."""
    return fila[nombre] if isinstance(fila, dict) else fila[indice]


# =========================================
# USUARIO / SESIÓN / RECUPERACIÓN
# =========================================

def buscar_estudiante_por_correo_db(conexion, correo: str):
    """Verifica si el correo existe en la base de datos."""
    with conexion.cursor() as cursor:
        cursor.execute("SELECT id_usuario FROM usuarios WHERE correo = %s;", (correo,))
        return cursor.fetchone()


def buscar_usuario_por_correo_db(conexion, correo: str):
    with conexion.cursor() as cursor:
        cursor.execute(
            "SELECT id_usuario, nombre, correo FROM public.usuarios WHERE correo = %s",
            (correo,),
        )
        return cursor.fetchone()


def guardar_token_recuperacion_db(conexion, id_usuario: int, token: str, expiracion: datetime):
    """Guarda el token de recuperación y su expiración."""
    with conexion.cursor() as cursor:
        cursor.execute("""
            UPDATE usuarios
            SET token_recuperacion = %s, token_expiracion = %s
            WHERE id_usuario = %s;
        """, (token, expiracion, id_usuario))
    conexion.commit()


def validar_y_obtener_por_token_db(conexion, token: str):
    with conexion.cursor() as cursor:
        cursor.execute("""
            SELECT id_usuario FROM usuarios
            WHERE token_recuperacion = %s AND token_expiracion > NOW();
        """, (token,))
        return cursor.fetchone()


def actualizar_contrasena_db(conexion, id_usuario: int, nueva_contrasena: str):
    """Guarda la nueva contraseña cifrada con bcrypt y limpia el token."""
    with conexion.cursor() as cursor:
        cursor.execute("""
            UPDATE public.usuarios
            SET "contraseña" = %s, token_recuperacion = NULL, token_expiracion = NULL
            WHERE id_usuario = %s;
        """, (hashear_contrasena(nueva_contrasena), id_usuario))
    conexion.commit()


def registrar_sesion_db(id_usuario: int, token: str, horas_validez: int = 24):
    """Registra una sesión en la BD."""
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO sesiones (id_usuario, token_sesion, fecha_creacion, fecha_expiracion)
                    VALUES (%s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP + make_interval(hours => %s));
                """, (id_usuario, token, horas_validez))
                conn.commit()
    except Exception as e:
        print(f"⚠️ Error al registrar sesión en BD: {e}")


def actualizar_perfil_estudiante_db(
    id_usuario: int, nombre: str, correo: str, contrasena: Optional[str] = None
) -> bool:
    """
    Actualiza nombre y correo. Si llega una contraseña nueva (texto plano),
    se guarda cifrada; si no, se conserva la actual.
    """
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                if contrasena:
                    cursor.execute("""
                        UPDATE usuarios
                        SET nombre = %s, correo = %s, "contraseña" = %s
                        WHERE id_usuario = %s AND rol = 'estudiante';
                    """, (nombre, correo, hashear_contrasena(contrasena), id_usuario))
                else:
                    cursor.execute("""
                        UPDATE usuarios
                        SET nombre = %s, correo = %s
                        WHERE id_usuario = %s AND rol = 'estudiante';
                    """, (nombre, correo, id_usuario))
                conn.commit()
                return cursor.rowcount > 0
    except Exception as e:
        print(f"⚠️ Error al actualizar perfil en BD: {e}")
        return False


# =========================================
# DASHBOARD / CONTEXTO
# =========================================

def consultar_dashboard_estudiante_db(id_usuario: int):
    """Devuelve (datos_usuario, progreso_por_materia, logros)."""
    try:
        with obtener_conexion() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT u.id_usuario, u.nombre, u.correo, u.puntaje_total, u.nivel, u.dias_racha,
                           a.link_imagen, a.link_avatar_perfil
                    FROM usuarios u
                    LEFT JOIN avatares a ON u.id_avatar_seleccionado = a.id_avatar
                    WHERE u.id_usuario = %s AND u.activo = TRUE;
                """, (id_usuario,))
                datos_usuario = cursor.fetchone()

                if not datos_usuario:
                    return None, {}, []

                # Progreso por materia en una sola consulta
                cursor.execute("""
                    SELECT m.nombre,
                           COUNT(am.id_actividad) AS total,
                           COUNT(ea.id_actividad) AS completadas
                    FROM materias m
                    LEFT JOIN actividades_materia am ON am.id_materia = m.id_materia
                    LEFT JOIN estudiante_actividades ea
                           ON ea.id_actividad = am.id_actividad
                          AND ea.id_usuario = %s
                          AND ea.completado = TRUE
                    GROUP BY m.id_materia, m.nombre;
                """, (id_usuario,))
                progreso = {
                    f["nombre"]: int(f["completadas"] / f["total"] * 100) if f["total"] else 0
                    for f in cursor.fetchall()
                }

                cursor.execute("""
                    SELECT l.id_logro, l.nombre, l.descripcion, l.imagen_medalla, lu.fecha_desbloqueo
                    FROM logros_usuario lu
                    JOIN logros l ON lu.id_logro = l.id_logro
                    WHERE lu.id_usuario = %s;
                """, (id_usuario,))
                logros = cursor.fetchall() or []

                return datos_usuario, progreso, logros

    except Exception as e:
        print(f"⚠️ Error al consultar dashboard de estudiante en BD: {e}")
        return None, {}, []


def _notificaciones_para_contexto(cursor, id_usuario: int) -> list:
    cursor.execute("""
        SELECT id_notificacion, titulo, mensaje, tipo, leida, fecha_creacion
        FROM notificaciones
        WHERE id_usuario = %s
        ORDER BY fecha_creacion DESC
    """, (id_usuario,))

    lista = []
    for f in cursor.fetchall():
        fecha = f.get("fecha_creacion")
        lista.append({
            "id_notificacion": f.get("id_notificacion"),
            "titulo": f.get("titulo"),
            "mensaje": f.get("mensaje"),
            "tipo": f.get("tipo"),
            "leida": f.get("leida"),
            "fecha_creacion": fecha.isoformat() if fecha else "",
        })
    return lista


def obtener_contexto_base(id_usuario: int):
    try:
        with obtener_conexion() as conexion:
            with conexion.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT u.nombre, u.nivel, u.puntaje_total, u.dias_racha, a.link_avatar_perfil
                    FROM usuarios u
                    LEFT JOIN avatares a ON u.id_avatar_seleccionado = a.id_avatar
                    WHERE u.id_usuario = %s;
                """, (id_usuario,))
                usuario = cursor.fetchone()

                notificaciones = _notificaciones_para_contexto(cursor, id_usuario)

                if usuario:
                    return {
                        "nombre": usuario.get("nombre"),
                        "nivel": usuario.get("nivel", 1),
                        "puntos": usuario.get("puntaje_total", 0),
                        "racha": usuario.get("dias_racha", 0),
                        "avatar_perfil": usuario.get("link_avatar_perfil"),
                        "notificaciones": notificaciones,
                        "notificaciones_no_leidas": sum(1 for n in notificaciones if not n["leida"]),
                    }
    except Exception as e:
        print(f"Error en contexto base: {e}")

    return {
        "nombre": "",
        "nivel": 1,
        "puntos": 0,
        "racha": 0,
        "avatar_perfil": None,
        "notificaciones": [],
        "notificaciones_no_leidas": 0,
    }


# =========================================
# LANDING / LOGROS / CATÁLOGOS
# =========================================

def consultar_preguntas_ejemplo_landing_db() -> list:
    """Una pregunta aleatoria por materia para la landing page."""
    try:
        with obtener_conexion() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT DISTINCT ON (p.id_materia)
                        p.id_pregunta, m.nombre AS materia, p.pregunta, p.puntos_recompensa
                    FROM preguntas p
                    JOIN materias m ON p.id_materia = m.id_materia
                    ORDER BY p.id_materia, RANDOM();
                """)
                preguntas = cursor.fetchall()

                for preg in preguntas:
                    cursor.execute("""
                        SELECT opcion, es_correcta
                        FROM opciones
                        WHERE id_pregunta = %s
                        ORDER BY RANDOM();
                    """, (preg["id_pregunta"],))
                    preg["opciones"] = cursor.fetchall()

                return preguntas
    except Exception as e:
        print(f"⚠️ Error al consultar preguntas landing en BD: {e}")
        return []


def obtener_todos_logros_con_estado_db(id_usuario: int) -> list:
    """Todos los logros del sistema; 'obtenido' = True para los del usuario."""
    query = """
        SELECT l.id_logro, l.nombre, l.descripcion, l.imagen_medalla,
               (lu.id_usuario IS NOT NULL) AS obtenido
        FROM logros l
        LEFT JOIN logros_usuario lu ON l.id_logro = lu.id_logro AND lu.id_usuario = %s
        ORDER BY l.id_logro ASC;
    """
    try:
        with obtener_conexion() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(query, (id_usuario,))
                return cursor.fetchall()
    except Exception as e:
        print(f"⚠️ Error al obtener todos los logros en BD: {e}")
        return []


def obtener_catalogo_examenes_estudiante_db() -> list:
    query = """
        SELECT e.id_examen, e.titulo, e.descripcion, m.nombre AS nombre_materia
        FROM examenes e
        JOIN materias m ON e.id_materia = m.id_materia
        ORDER BY e.fecha_creacion DESC;
    """
    try:
        with obtener_conexion() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(query)
                return cursor.fetchall()
    except Exception as e:
        print(f"⚠️ Error al obtener exámenes en BD: {e}")
        return []


# =========================================
# AVATARES E ÍTEMS
# =========================================

def obtener_todos_los_avatares_db() -> list:
    query = "SELECT id_avatar, nombre_avatar, link_imagen, link_avatar_perfil FROM avatares ORDER BY id_avatar ASC;"
    try:
        with obtener_conexion() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(query)
                return [
                    {"id_avatar": r[0], "nombre_avatar": r[1], "link_imagen": r[2]}
                    for r in cursor.fetchall()
                ]
    except Exception as e:
        print(f"⚠️ Error al obtener avatares: {e}")
        return []


def obtener_items_desbloqueados_db(id_usuario: int) -> list:
    """Ítems y avatares exclusivos que el usuario ha desbloqueado."""
    query = """
        SELECT i.id_item, i.nombre, i.tipo, i.imagen_url
        FROM usuario_items_desbloqueables uit
        JOIN items_desbloqueables i ON uit.id_item = i.id_item
        WHERE uit.id_usuario = %s;
    """
    try:
        with obtener_conexion() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(query, (id_usuario,))
                return [
                    {"id_item": r[0], "nombre": r[1], "tipo": r[2], "imagen_url": r[3]}
                    for r in cursor.fetchall()
                ]
    except Exception as e:
        print(f"⚠️ Error al obtener ítems desbloqueados: {e}")
        return []


def actualizar_avatar_estudiante_db(id_usuario: int, id_avatar: int) -> bool:
    query = "UPDATE usuarios SET id_avatar_seleccionado = %s WHERE id_usuario = %s;"
    try:
        with obtener_conexion() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(query, (id_avatar, id_usuario))
                conexion.commit()
                return cursor.rowcount > 0
    except Exception as e:
        print(f"⚠️ Error al actualizar el avatar: {e}")
        return False


# =========================================
# RETOS SEMANALES
# =========================================

def obtener_reto_semanal_activo_db(id_usuario: int):
    """Retorna (reto, preguntas) del reto activo y si el usuario ya lo completó."""
    query_reto = """
        SELECT r.id_reto, r.titulo_general, r.descripcion, r.puntos_recompensa_total, r.link_audio,
               (SELECT completado FROM intentos_reto
                 WHERE id_usuario = %s AND id_reto = r.id_reto LIMIT 1) AS ya_completado
        FROM retos_semanales r
        WHERE CURRENT_TIMESTAMP BETWEEN r.fecha_inicio AND r.fecha_fin
          AND r.es_visible = TRUE
        ORDER BY r.id_reto DESC
        LIMIT 1;
    """
    try:
        with obtener_conexion() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                cursor.execute(query_reto, (id_usuario,))
                reto = cursor.fetchone()

                if not reto:
                    return None, []

                cursor.execute("""
                    SELECT id_pregunta_reto, pregunta, puntos_recompensa
                    FROM preguntas_reto
                    WHERE id_reto = %s;
                """, (reto["id_reto"],))
                preguntas = cursor.fetchall()

                for preg in preguntas:
                    cursor.execute("""
                        SELECT id_opcion_reto, opcion, es_correcta
                        FROM opciones_reto
                        WHERE id_pregunta_reto = %s
                        ORDER BY RANDOM();
                    """, (preg["id_pregunta_reto"],))
                    preg["opciones"] = cursor.fetchall()

                return reto, preguntas

    except Exception as e:
        print(f"⚠️ Error al obtener reto semanal activo en BD: {e}")
        return None, []


def guardar_intento_reto_db(id_usuario: int, id_reto: int) -> int:
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO intentos_reto (id_usuario, id_reto, puntaje_obtenido, completado, fecha_inicio)
                    VALUES (%s, %s, 0, FALSE, CURRENT_TIMESTAMP)
                    RETURNING id_intento_reto;
                """, (id_usuario, id_reto))
                id_intento = cursor.fetchone()[0]
                conn.commit()
                return id_intento
    except Exception as e:
        print(f"⚠️ Error al crear intento de reto en BD: {e}")
        raise


def _otorgar_item_del_reto(cursor, id_usuario: int, id_reto: int):
    """Entrega el avatar/ítem asociado al reto (si existe). Devuelve sus datos o None."""
    cursor.execute("""
        SELECT id_item, nombre, imagen_url
        FROM items_desbloqueables
        WHERE requisito_tipo = 'reto_semanal' AND id_reto_asociado = %s
    """, (id_reto,))
    item = cursor.fetchone()

    if not item:
        return None

    id_item = _col(item, "id_item", 0)
    cursor.execute("""
        INSERT INTO usuario_items_desbloqueables (id_usuario, id_item)
        VALUES (%s, %s)
        ON CONFLICT (id_usuario, id_item) DO NOTHING;
    """, (id_usuario, id_item))

    return {"nombre": _col(item, "nombre", 1), "imagen_url": _col(item, "imagen_url", 2)}


def _obtener_o_crear_intento_reto(cursor, id_usuario: int, id_reto: int):
    """Devuelve el id del intento en curso, o None si el reto ya fue completado."""
    cursor.execute("""
        SELECT id_intento_reto, completado
        FROM intentos_reto
        WHERE id_usuario = %s AND id_reto = %s
        ORDER BY id_intento_reto DESC
        LIMIT 1;
    """, (id_usuario, id_reto))
    intento = cursor.fetchone()

    if intento:
        if _col(intento, "completado", 1):
            return None
        return _col(intento, "id_intento_reto", 0)

    cursor.execute("""
        INSERT INTO intentos_reto (id_usuario, id_reto, completado, fecha_inicio)
        VALUES (%s, %s, FALSE, CURRENT_TIMESTAMP)
        RETURNING id_intento_reto;
    """, (id_usuario, id_reto))
    return _col(cursor.fetchone(), "id_intento_reto", 0)


def calificar_y_guardar_reto_db(id_usuario: int, id_reto: int, respuestas_usuario: dict, conexion_db):
    """
    Evalúa las respuestas del reto semanal, guarda el detalle, suma los puntos
    y entrega el avatar exclusivo asociado al reto. Un reto solo se puede reclamar una vez.
    """
    with conexion_db.cursor() as cursor:
        try:
            cursor.execute(
                "SELECT id_pregunta_reto, puntos_recompensa FROM preguntas_reto WHERE id_reto = %s;",
                (id_reto,),
            )
            preguntas = cursor.fetchall()

            if not preguntas:
                return {"error": "El reto no tiene preguntas registradas."}

            id_intento_reto = _obtener_o_crear_intento_reto(cursor, id_usuario, id_reto)
            if id_intento_reto is None:
                return {"error": "Ya completaste este reto."}

            cursor.execute("""
                SELECT o.id_pregunta_reto, o.id_opcion_reto
                FROM opciones_reto o
                JOIN preguntas_reto p ON p.id_pregunta_reto = o.id_pregunta_reto
                WHERE p.id_reto = %s AND o.es_correcta = TRUE;
            """, (id_reto,))
            correctas = {
                _col(f, "id_pregunta_reto", 0): _col(f, "id_opcion_reto", 1)
                for f in cursor.fetchall()
            }

            puntaje_obtenido = 0
            for fila in preguntas:
                id_preg = _col(fila, "id_pregunta_reto", 0)
                puntos_preg = _col(fila, "puntos_recompensa", 1)

                if id_preg not in respuestas_usuario:
                    continue

                seleccionada = int(respuestas_usuario[id_preg])
                es_correcta = seleccionada == correctas.get(id_preg)
                if es_correcta:
                    puntaje_obtenido += puntos_preg

                cursor.execute("""
                    INSERT INTO respuestas_usuario_reto
                        (id_usuario, id_intento_reto, id_pregunta_reto, id_opcion_reto_seleccionada, es_correcta)
                    VALUES (%s, %s, %s, %s, %s);
                """, (id_usuario, id_intento_reto, id_preg, seleccionada, es_correcta))

            cursor.execute("""
                UPDATE intentos_reto
                SET puntaje_obtenido = %s, completado = TRUE, fecha_fin = CURRENT_TIMESTAMP
                WHERE id_intento_reto = %s;
            """, (puntaje_obtenido, id_intento_reto))

            if puntaje_obtenido > 0:
                cursor.execute("""
                    UPDATE usuarios
                    SET puntaje_total = COALESCE(puntaje_total, 0) + %s
                    WHERE id_usuario = %s;
                """, (puntaje_obtenido, id_usuario))

            avatar_nuevo = _otorgar_item_del_reto(cursor, id_usuario, id_reto)

            conexion_db.commit()
            return {
                "status": "success",
                "puntaje_obtenido": puntaje_obtenido,
                "avatar_desbloqueado_nuevo": avatar_nuevo,
            }

        except Exception:
            conexion_db.rollback()
            raise


def finalizar_intento_reto_db(id_intento: int, puntaje_total: int, id_usuario: int):
    """Marca el intento como completado y suma puntos (solo la primera vez)."""
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    UPDATE intentos_reto
                    SET puntaje_obtenido = %s, completado = TRUE, fecha_fin = CURRENT_TIMESTAMP
                    WHERE id_intento_reto = %s AND id_usuario = %s AND completado = FALSE;
                """, (puntaje_total, id_intento, id_usuario))

                if cursor.rowcount > 0 and puntaje_total > 0:
                    cursor.execute("""
                        UPDATE usuarios
                        SET puntaje_total = COALESCE(puntaje_total, 0) + %s
                        WHERE id_usuario = %s;
                    """, (puntaje_total, id_usuario))
                conn.commit()
    except Exception as e:
        print(f"⚠️ Error al finalizar intento de reto en BD: {e}")
        raise


# =========================================
# DETALLE DE MATERIA
# =========================================

def _cargar_contenido_actividad(cursor, actividad: dict) -> None:
    """Agrega a la actividad su contenido según el tipo."""
    id_act = actividad["id_actividad"]
    tipo = actividad["tipo"]

    if tipo == "completar_espacio":
        cursor.execute(SQL_EJERCICIOS_COMPLETAR, (id_act,))
        actividad["ejercicios"] = cursor.fetchall()

    elif tipo in ("memoria", "minijuego"):
        cursor.execute("""
            SELECT id, titulo_elemento, imagen_url, dato_curioso
            FROM public.contenido_minijuego
            WHERE actividad_id = %s;
        """, (id_act,))
        actividad["elementos_memoria"] = cursor.fetchall()

    elif tipo == "baile":
        cursor.execute("""
            SELECT video_url, instrucciones_movimiento
            FROM public.rutinas_baile
            WHERE id_actividad = %s;
        """, (id_act,))
        actividad["datos_baile"] = cursor.fetchone() or {"video_url": ""}


def _cargar_preguntas_examen(cursor, id_examen: int) -> list:
    cursor.execute("""
        SELECT id_pregunta, pregunta, puntos_recompensa
        FROM public.preguntas_examen
        WHERE id_examen = %s;
    """, (id_examen,))
    preguntas_raw = cursor.fetchall()

    preguntas = []
    for p in preguntas_raw:
        cursor.execute("""
            SELECT id_opcion, opcion
            FROM public.opciones_examen
            WHERE id_pregunta = %s;
        """, (p["id_pregunta"],))
        opciones = [{"id_opcion": o["id_opcion"], "opcion": o["opcion"]} for o in cursor.fetchall()]

        preguntas.append({
            "id_pregunta": p["id_pregunta"],
            "pregunta": p["pregunta"],
            "puntos": p["puntos_recompensa"],
            "opciones": opciones,
        })
    return preguntas


def _cargar_examenes_materia(cursor, id_materia: int) -> list:
    cursor.execute("""
        SELECT id_examen, id_materia, titulo, descripcion, duracion_minutos, puntaje_minimo_aprobatorio
        FROM public.examenes
        WHERE id_materia = %s;
    """, (id_materia,))
    examenes_raw = cursor.fetchall()

    examenes = []
    for ex in examenes_raw:
        examen = dict(ex)
        examen["preguntas"] = _cargar_preguntas_examen(cursor, examen["id_examen"])
        examen["puntaje_minimo"] = examen["puntaje_minimo_aprobatorio"]
        examenes.append(examen)
    return examenes


def _calcular_comparativa(cursor, id_usuario: int, id_materia: int, total: int, porcentaje_actual: int) -> dict:
    cursor.execute("""
        SELECT COUNT(*) AS completadas_pasado
        FROM public.estudiante_actividades e
        JOIN public.actividades_materia a ON e.id_actividad = a.id_actividad
        WHERE e.id_usuario = %s
          AND a.id_materia = %s
          AND e.completado = TRUE
          AND e.fecha_actualizacion < DATE_TRUNC('month', CURRENT_DATE);
    """, (id_usuario, id_materia))
    resultado = cursor.fetchone()
    completadas_pasado = resultado["completadas_pasado"] if resultado else 0

    porcentaje_pasado = int(completadas_pasado / total * 100) if total > 0 else 0
    diferencia = porcentaje_actual - porcentaje_pasado

    if diferencia >= 0:
        texto = f"Has mejorado un {diferencia}% respecto al mes pasado"
    else:
        texto = f"Bajaste un {abs(diferencia)}% respecto al mes pasado"

    return {"porcentaje_anterior": porcentaje_pasado, "diferencia": diferencia, "texto": texto}


def obtener_detalle_materia_completo_db(conexion_db, id_materia: int, id_usuario: int):
    """
    Detalle de una materia: datos generales, actividades con su progreso y contenido,
    exámenes con preguntas/opciones, porcentaje de avance y comparativa mensual.
    """
    cursor = conexion_db.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cursor.execute("""
            SELECT id_materia, nombre, descripcion, icono, link_imagen, imagen_banner
            FROM public.materias
            WHERE id_materia = %s;
        """, (id_materia,))
        materia = cursor.fetchone()

        if not materia:
            return None

        cursor.execute("""
            SELECT a.id_actividad, a.id_materia, a.titulo, a.descripcion, a.tipo, a.puntos_recompensa,
                   COALESCE(e.completado, FALSE) AS completado,
                   COALESCE(e.intentos, 0) AS intentos
            FROM public.actividades_materia a
            LEFT JOIN public.estudiante_actividades e
                   ON a.id_actividad = e.id_actividad AND e.id_usuario = %s
            WHERE a.id_materia = %s
            ORDER BY a.id_actividad ASC;
        """, (id_usuario, id_materia))
        actividades = [dict(a) for a in cursor.fetchall()]

        for actividad in actividades:
            _cargar_contenido_actividad(cursor, actividad)

        examenes = _cargar_examenes_materia(cursor, id_materia)

        total = len(actividades)
        completadas = sum(1 for a in actividades if a["completado"])
        porcentaje_avance = int(completadas / total * 100) if total > 0 else 0

        return {
            "materia": materia,
            "actividades": actividades,
            "examenes": examenes,
            "porcentaje_avance": porcentaje_avance,
            "comparativa": _calcular_comparativa(cursor, id_usuario, id_materia, total, porcentaje_avance),
        }

    except Exception as e:
        print(f"⚠️ Error al consultar el detalle completo de la materia: {e}")
        return None
    finally:
        cursor.close()


# =========================================
# EXÁMENES
# =========================================

def obtener_examen_para_estudiante_db(id_examen, conexion_db):
    """Datos del examen con sus preguntas y opciones (tablas preguntas_examen / opciones_examen)."""
    with conexion_db.cursor() as cursor:
        cursor.execute("""
            SELECT id_examen, titulo, descripcion, duracion_minutos, puntaje_minimo_aprobatorio
            FROM examenes WHERE id_examen = %s;
        """, (id_examen,))
        examen = cursor.fetchone()
        if not examen:
            return None

        cursor.execute("""
            SELECT id_pregunta, pregunta, puntos_recompensa
            FROM preguntas_examen
            WHERE id_examen = %s;
        """, (id_examen,))
        preguntas_raw = cursor.fetchall()

        preguntas_lista = []
        for p in preguntas_raw:
            cursor.execute("""
                SELECT id_opcion, opcion
                FROM opciones_examen
                WHERE id_pregunta = %s;
            """, (p[0],))
            opciones_lista = [{"id_opcion": o[0], "opcion": o[1]} for o in cursor.fetchall()]

            preguntas_lista.append({
                "id_pregunta": p[0],
                "pregunta": p[1],
                "puntos": p[2],
                "opciones": opciones_lista,
            })

        return {
            "id_examen": examen[0],
            "titulo": examen[1],
            "descripcion": examen[2],
            "duracion_minutos": examen[3],
            "puntaje_minimo": examen[4],
            "preguntas": preguntas_lista,
        }


def calificar_y_guardar_examen_db(id_usuario, id_examen, respuestas_usuario, conexion):
    with conexion.cursor() as cursor:
        cursor.execute(
            "SELECT puntaje_minimo_aprobatorio FROM examenes WHERE id_examen = %s;",
            (id_examen,),
        )
        examen_info = cursor.fetchone()
        if not examen_info:
            raise ValueError("Examen no encontrado")
        puntaje_minimo = examen_info[0]

        cursor.execute("""
            SELECT p.id_pregunta, o.id_opcion
            FROM preguntas_examen p
            JOIN opciones_examen o ON p.id_pregunta = o.id_pregunta
            WHERE p.id_examen = %s AND o.es_correcta = TRUE;
        """, (id_examen,))
        correctas = {fila[0]: fila[1] for fila in cursor.fetchall()}

        total_preguntas = len(correctas)
        aciertos = sum(
            1 for id_preg, id_correcta in correctas.items()
            if respuestas_usuario.get(int(id_preg)) == id_correcta
        )

        nota_final = int(aciertos / total_preguntas * 100) if total_preguntas else 0
        aprobado = nota_final >= puntaje_minimo
        puntos_ganados = 50 if aprobado else 0

        cursor.execute("""
            INSERT INTO intentos_examen (id_usuario, id_examen, nota_final, aprobado, fecha_fin)
            VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP);
        """, (id_usuario, id_examen, nota_final, aprobado))

        if aprobado:
            cursor.execute(
                "UPDATE usuarios SET puntaje_total = puntaje_total + %s WHERE id_usuario = %s;",
                (puntos_ganados, id_usuario),
            )

        conexion.commit()
        return {"aprobado": aprobado, "nota_final": nota_final, "puntos_ganados": puntos_ganados}


# =========================================
# ACTIVIDADES Y JUEGOS LÚDICOS
# =========================================

def _actividades_de_materia(cursor, id_usuario: int, id_materia: int) -> list:
    cursor.execute("""
        SELECT id_actividad, titulo, descripcion, tipo, puntos_recompensa
        FROM public.actividades_materia
        WHERE id_materia = %s;
    """, (id_materia,))
    actividades_rows = cursor.fetchall()

    actividades = []
    for act in actividades_rows:
        id_act, titulo, descripcion, tipo_act, puntos = act

        cursor.execute("""
            SELECT completado FROM public.estudiante_actividades
            WHERE id_usuario = %s AND id_actividad = %s;
        """, (id_usuario, id_act))
        progreso = cursor.fetchone()

        ejercicios = []
        if tipo_act == "completar_espacio":
            cursor.execute(SQL_EJERCICIOS_COMPLETAR, (id_act,))
            ejercicios = [
                {
                    "id_completar_espacio": ej[0],
                    "frase": ej[1],
                    "imagen_url": ej[2],
                    "palabra_faltante": ej[3],
                }
                for ej in cursor.fetchall()
            ]

        datos_baile = None
        if tipo_act == "baile":
            cursor.execute("""
                SELECT id_rutina, video_url, instrucciones_movimiento
                FROM public.rutinas_baile
                WHERE id_actividad = %s;
            """, (id_act,))
            rutina = cursor.fetchone()
            if rutina:
                datos_baile = {
                    "id_rutina": rutina[0],
                    "video_url": rutina[1],
                    "instrucciones_movimiento": rutina[2],
                }

        actividades.append({
            "id_actividad": id_act,
            "titulo": titulo,
            "descripcion": descripcion,
            "tipo": tipo_act,
            "puntos_recompensa": puntos,
            "completado": progreso[0] if progreso else False,
            "ejercicios": ejercicios,
            "datos_baile": datos_baile,
        })
    return actividades


def _examenes_resumen_de_materia(cursor, id_materia: int) -> list:
    cursor.execute("""
        SELECT id_examen, titulo, descripcion, duracion_minutos, puntaje_minimo_aprobatorio
        FROM public.examenes
        WHERE id_materia = %s;
    """, (id_materia,))
    return [
        {
            "id_examen": ex[0],
            "titulo": ex[1],
            "descripcion": ex[2],
            "duracion_minutos": ex[3],
            "puntaje_minimo_aprobatorio": ex[4],
        }
        for ex in cursor.fetchall()
    ]


def obtener_materias_con_actividades(id_usuario: int, conexion_db):
    """Materias con sus actividades (y ejercicios/rutinas) y exámenes."""
    cursor = conexion_db.cursor()
    try:
        cursor.execute("SELECT id_materia, nombre, descripcion, link_imagen FROM public.materias;")
        materias_rows = cursor.fetchall()

        materias = []
        for m in materias_rows:
            id_materia = m[0]
            materias.append({
                "id_materia": id_materia,
                "nombre": m[1],
                "descripcion": m[2],
                "link_imagen": m[3],
                "actividades": _actividades_de_materia(cursor, id_usuario, id_materia),
                "examenes": _examenes_resumen_de_materia(cursor, id_materia),
            })
        return materias
    except Exception as e:
        print(f"Error al obtener materias: {e}")
        return []
    finally:
        cursor.close()


def completar_actividad_db(id_usuario: int, id_actividad: int, puntos: int, conexion_db):
    """
    Registra la actividad como completada, suma los puntos de la actividad (los definidos
    en la BD, no los enviados por el cliente) y otorga un logro. Los puntos solo se
    otorgan la primera vez que se completa.
    """
    cursor = conexion_db.cursor()
    try:
        cursor.execute(
            "SELECT puntos_recompensa FROM public.actividades_materia WHERE id_actividad = %s;",
            (id_actividad,),
        )
        actividad = cursor.fetchone()
        if not actividad:
            return False, "La actividad no existe."
        puntos_actividad = actividad[0] or puntos

        cursor.execute("""
            SELECT completado FROM public.estudiante_actividades
            WHERE id_usuario = %s AND id_actividad = %s;
        """, (id_usuario, id_actividad))
        previo = cursor.fetchone()
        ya_completada = bool(previo and previo[0])

        cursor.execute("""
            INSERT INTO public.estudiante_actividades (id_usuario, id_actividad, completado, intentos)
            VALUES (%s, %s, TRUE, 1)
            ON CONFLICT (id_usuario, id_actividad)
            DO UPDATE SET completado = TRUE,
                          intentos = estudiante_actividades.intentos + 1,
                          fecha_actualizacion = CURRENT_TIMESTAMP;
        """, (id_usuario, id_actividad))

        if ya_completada:
            conexion_db.commit()
            return True, "Actividad ya completada antes: no se suman puntos adicionales."

        cursor.execute("""
            UPDATE public.usuarios
            SET puntaje_total = COALESCE(puntaje_total, 0) + %s
            WHERE id_usuario = %s;
        """, (puntos_actividad, id_usuario))

        cursor.execute("""
            INSERT INTO public.logros_usuario (id_usuario, id_logro, fecha_desbloqueo)
            VALUES (%s, 2, CURRENT_TIMESTAMP)
            ON CONFLICT (id_usuario, id_logro) DO NOTHING;
        """, (id_usuario,))

        conexion_db.commit()
        return True, "¡Actividad completada con éxito! Puntos y logro desbloqueados."
    except Exception as e:
        conexion_db.rollback()
        return False, str(e)
    finally:
        cursor.close()


def consultar_elementos_minijuego():
    with obtener_conexion() as conexion:
        with conexion.cursor() as cursor:
            cursor.execute("SELECT id, titulo_elemento, imagen_url, dato_curioso FROM contenido_minijuego")
            return [
                {"id": f[0], "titulo": f[1], "imagen": f[2], "dato_curioso": f[3]}
                for f in cursor.fetchall()
            ]


def normalizar_texto(texto: str) -> str:
    """Convierte el texto a minúsculas, quita espacios y acentos."""
    if not texto:
        return ""
    texto = texto.strip().lower()
    return "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )


def obtener_ejercicios_por_actividad(id_actividad: int, conexion_db):
    """Ejercicios de completar espacio de una actividad."""
    cursor = conexion_db.cursor()
    try:
        cursor.execute(SQL_EJERCICIOS_COMPLETAR, (id_actividad,))
        return [
            {
                "id_completar_espacio": row[0],
                "frase": row[1],
                "imagen_url": row[2],
                "palabra_faltante": row[3],
            }
            for row in cursor.fetchall()
        ]
    except Exception as e:
        print(f"Error al consultar ejercicios: {e}")
        return []
    finally:
        cursor.close()


def _buscar_palabra_correcta(conn, id_completar_espacio: int):
    with conn.cursor() as cursor:
        cursor.execute("""
            SELECT palabra_faltante
            FROM public.completar_espacio_actividad
            WHERE id_completar_espacio = %s;
        """, (id_completar_espacio,))
        return cursor.fetchone()


def _comparar_respuesta(respuesta_usuario: str, palabra_correcta: str) -> Dict[str, Any]:
    respuesta = str(respuesta_usuario).strip().lower()
    esperada = palabra_correcta.lower()

    if respuesta == esperada:
        return {"es_correcta": True, "mensaje": "¡Excelente! La respuesta es correcta."}

    if normalizar_texto(respuesta) == normalizar_texto(esperada):
        return {
            "es_correcta": False,
            "error_ortografia": True,
            "mensaje": f"¡Casi! Revisa la tilde. La palabra correcta es '{palabra_correcta}'.",
        }

    return {
        "es_correcta": False,
        "error_ortografia": False,
        "mensaje": "Respuesta incorrecta. ¡Inténtalo de nuevo!",
    }


def evaluar_respuesta_completar_db(
    id_completar_espacio: int, respuesta_usuario: str, conexion_db=None
) -> Dict[str, Any]:
    """Evalúa la respuesta de un ejercicio de completar espacio."""
    try:
        if conexion_db is not None:
            resultado = _buscar_palabra_correcta(conexion_db, id_completar_espacio)
        else:
            with obtener_conexion() as conn:
                resultado = _buscar_palabra_correcta(conn, id_completar_espacio)

        if not resultado:
            return {"es_correcta": False, "mensaje": "Ejercicio no encontrado."}

        return _comparar_respuesta(respuesta_usuario, str(resultado[0]).strip())
    except Exception as e:
        print(f"⚠️ Error al evaluar respuesta: {e}")
        return {"es_correcta": False, "mensaje": "Ocurrió un error al evaluar."}


# =========================================
# NOTIFICACIONES
# =========================================

def registrar_notificacion_db(conexion_db, id_usuario: int, titulo: str, mensaje: str, tipo: str = "general"):
    """
    Inserta una notificación para un usuario.
    Tipos recomendados: 'racha', 'insignia', 'nivel', 'actividad'.
    """
    with conexion_db.cursor() as cursor:
        cursor.execute("""
            INSERT INTO public.notificaciones (id_usuario, titulo, mensaje, tipo, leida)
            VALUES (%s, %s, %s, %s, FALSE)
            RETURNING id_notificacion;
        """, (id_usuario, titulo, mensaje, tipo))
        resultado = cursor.fetchone()
    conexion_db.commit()
    return resultado[0] if resultado else None


def obtener_notificaciones_usuario_db(conexion_db, id_usuario: int):
    """Historial de notificaciones, de la más reciente a la más antigua."""
    with conexion_db.cursor() as cursor:
        cursor.execute("""
            SELECT id_notificacion, titulo, mensaje, tipo, leida, fecha_creacion
            FROM public.notificaciones
            WHERE id_usuario = %s
            ORDER BY fecha_creacion DESC;
        """, (id_usuario,))
        columnas = [desc[0] for desc in cursor.description]
        return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def marcar_notificacion_como_leida_db(conexion_db, id_notificacion: int, id_usuario: int):
    """Marca una notificación como leída, garantizando que sea del usuario."""
    with conexion_db.cursor() as cursor:
        cursor.execute("""
            UPDATE public.notificaciones
            SET leida = TRUE
            WHERE id_notificacion = %s AND id_usuario = %s;
        """, (id_notificacion, id_usuario))
    conexion_db.commit()


# =========================================
# PUNTOS Y NIVEL
# =========================================

def _nivel_por_puntos(puntos: int, nivel_actual: int) -> int:
    if puntos >= 2000:
        return 3
    if puntos >= 1000:
        return 2
    if puntos >= 500:
        return 1
    return nivel_actual


def actualizar_puntos_y_nivel(id_usuario: int, puntos_ganados: int):
    with obtener_conexion() as conexion:
        with conexion.cursor() as cursor:
            cursor.execute(
                "UPDATE usuarios SET puntaje_total = puntaje_total + %s WHERE id_usuario = %s",
                (puntos_ganados, id_usuario),
            )

            cursor.execute(
                "SELECT puntaje_total, nivel FROM usuarios WHERE id_usuario = %s",
                (id_usuario,),
            )
            puntos_actuales, nivel_actual = cursor.fetchone()

            nuevo_nivel = _nivel_por_puntos(puntos_actuales, nivel_actual)
            if nuevo_nivel != nivel_actual:
                cursor.execute(
                    "UPDATE usuarios SET nivel = %s WHERE id_usuario = %s",
                    (nuevo_nivel, id_usuario),
                )

        conexion.commit()