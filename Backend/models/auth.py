import os
import re
import secrets
import smtplib
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from passlib.context import CryptContext

from config.database import obtener_conexion

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Credenciales y URL tomadas del entorno (archivo .env local / variables en Render)
GMAIL_USER = os.getenv("GMAIL_USER")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")
APP_BASE_URL = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000")

MAX_INTENTOS_FALLIDOS = 5
HORAS_VALIDEZ_SESION = 2


# ===========================================================================
# CONTRASEÑAS
# ===========================================================================

def hashear_contrasena(plana: str) -> str:
    return pwd_context.hash(plana)


def verificar_contrasena(plana: str, guardada: str) -> bool:
    """Acepta hash bcrypt y, de forma temporal, contraseñas antiguas en texto plano."""
    if guardada and guardada.startswith("$2"):
        return pwd_context.verify(plana, guardada)
    return secrets.compare_digest(plana, guardada or "")


# ===========================================================================
# CORREO DE RECUPERACIÓN
# ===========================================================================

def _construir_html_recuperacion(enlace: str) -> str:
    return f"""
    <html>
      <body style="font-family: Arial, sans-serif; background-color: #FFF5EE; margin: 0; padding: 0; color: #4A3B32;">

        <table border="0" cellpadding="0" cellspacing="0" width="100%" style="background-color: #FFF5EE; padding: 40px 0;">
          <tr>
            <td align="center">

              <table border="0" cellpadding="0" cellspacing="0" width="560" style="background-color: #FFFFFF; border: 3px solid #FFA07A; border-radius: 16px; overflow: hidden; box-shadow: 0 4px 15px rgba(255, 160, 122, 0.2);">

                <tr>
                  <td style="background-color: #FFE5D0; padding: 12px 20px; border-bottom: 2px solid #FFDAB9;">
                    <table border="0" cellpadding="0" cellspacing="0" width="100%">
                      <tr>
                        <td align="left" style="width: 60px;">
                          <span style="height: 10px; width: 10px; background-color: #FF7F50; display: inline-block; border-radius: 50%; margin-right: 4px;"></span>
                          <span style="height: 10px; width: 10px; background-color: #FFB347; display: inline-block; border-radius: 50%; margin-right: 4px;"></span>
                          <span style="height: 10px; width: 10px; background-color: #98FB98; display: inline-block; border-radius: 50%;"></span>
                        </td>
                        <td align="right">
                          <span style="font-size: 12px; font-weight: bold; color: #D2691E; background-color: #FFFFFF; padding: 4px 12px; border-radius: 10px; border: 1px solid #FFDAB9;">
                            lynko.app/recuperar-password 🦊
                          </span>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>

                <tr>
                  <td align="center" style="padding: 35px 30px 15px 30px;">
                    <h2 style="color: #FF6B35; font-size: 26px; margin: 0 0 10px 0; font-weight: bold;">
                      ¡Hola desde Lynko! 🐾
                    </h2>
                    <span style="display: inline-block; background-color: #FFEBE5; color: #E85D04; font-size: 11px; padding: 5px 14px; border-radius: 12px; font-weight: bold; border: 1px dashed #FFA07A; text-transform: uppercase; letter-spacing: 1px;">
                      ✦ recuperación de cuenta ✦
                    </span>
                  </td>
                </tr>

                <tr>
                  <td align="center" style="padding: 10px 40px 25px 40px;">
                    <p style="font-size: 15px; line-height: 1.6; color: #5C4033; margin: 0 0 25px 0;">
                      Hemos recibido una solicitud para restablecer la contraseña de tu cuenta. No te preocupes, ¡a todos nos pasa! Haz clic en el botoncito de abajo para continuar:
                    </p>

                    <table border="0" cellspacing="0" cellpadding="0">
                      <tr>
                        <td align="center" bgcolor="#FF6B35" style="border-radius: 25px; border: 2px solid #FFDAB9;">
                          <a href="{enlace}" target="_blank" style="font-size: 15px; font-weight: bold; color: #ffffff; text-decoration: none; padding: 14px 30px; border-radius: 25px; border: 1px solid #FF6B35; display: inline-block;">
                            ✨ Restablecer Contraseña
                          </a>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>

                <tr>
                  <td align="center" style="background-color: #FFF9F5; padding: 20px 30px; border-top: 2px dashed #FFE5D0;">
                    <p style="font-size: 12px; color: #A07855; margin: 0 0 6px 0;">
                      Si no solicitaste este cambio, puedes ignorar este mensaje con tranquilidad.
                    </p>
                    <p style="font-size: 12px; color: #E85D04; font-weight: bold; margin: 0;">
                      ⏰ Este enlace expirará en 15 minutos.
                    </p>
                  </td>
                </tr>

              </table>

              <table border="0" cellpadding="0" cellspacing="0" width="560">
                <tr>
                  <td align="center" style="padding-top: 15px;">
                    <p style="font-size: 11px; color: #B08D79; margin: 0;">
                      ( Hecho con amor y mucha ternura por el equipo de Lynko 🦊 )
                    </p>
                  </td>
                </tr>
              </table>

            </td>
          </tr>
        </table>

      </body>
    </html>
"""


def enviar_correo_recuperacion(correo_destino: str, token: str) -> bool:
    if not GMAIL_USER or not GMAIL_APP_PASSWORD:
        print("❌ Faltan GMAIL_USER / GMAIL_APP_PASSWORD en las variables de entorno")
        return False

    enlace = f"{APP_BASE_URL}/login?token={token}"

    mensaje = MIMEMultipart("alternative")
    mensaje["Subject"] = "Recuperación de contraseña - Lynko"
    mensaje["From"] = GMAIL_USER
    mensaje["To"] = correo_destino
    mensaje.attach(MIMEText(_construir_html_recuperacion(enlace), "html"))

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as servidor:
            servidor.starttls()
            servidor.login(GMAIL_USER, GMAIL_APP_PASSWORD)
            servidor.sendmail(GMAIL_USER, correo_destino, mensaje.as_string())
        print(f"✅ Correo de recuperación enviado con éxito a {correo_destino}")
        return True
    except smtplib.SMTPException as e:
        print(f"❌ Error al enviar el correo: {e}")
        return False


# ===========================================================================
# LOGIN
# ===========================================================================

def _calcular_racha(dias_racha: int, ultima_conexion):
    """Devuelve (nueva_racha, aumento_racha) según la última conexión."""
    if ultima_conexion is None:
        return 1, True

    if isinstance(ultima_conexion, datetime):
        ultima_conexion = ultima_conexion.date()

    diferencia = (datetime.now().date() - ultima_conexion).days

    if diferencia == 1:
        return dias_racha + 1, True
    if diferencia > 1:
        return 1, False
    return dias_racha, False


def _registrar_intento_fallido(cursor, conn, correo: str) -> None:
    cursor.execute("""
        UPDATE public.usuarios
        SET intentos_fallidos = intentos_fallidos + 1
        WHERE correo = %s
        RETURNING intentos_fallidos;
    """, (correo,))
    intentos = cursor.fetchone()[0]

    if intentos >= MAX_INTENTOS_FALLIDOS:
        cursor.execute("UPDATE public.usuarios SET activo = FALSE WHERE correo = %s;", (correo,))
        print(f"🚫 La cuenta {correo} ha sido bloqueada por exceder los intentos fallidos.")

    conn.commit()


def _procesar_login_exitoso(cursor, conn, id_usuario: int, dias_racha: int, ultima_conexion) -> str:
    """Reinicia intentos, actualiza la racha y crea la sesión. Devuelve el token."""
    dias_racha, aumento_racha = _calcular_racha(dias_racha, ultima_conexion)

    cursor.execute("""
        UPDATE public.usuarios
        SET intentos_fallidos = 0,
            dias_racha = %s,
            ultima_conexion = %s
        WHERE id_usuario = %s;
    """, (dias_racha, datetime.now(), id_usuario))

    if aumento_racha and dias_racha > 1:
        cursor.execute("""
            INSERT INTO public.notificaciones (id_usuario, titulo, mensaje, tipo, leida)
            VALUES (%s, %s, %s, %s, FALSE)
        """, (
            id_usuario,
            "¡Racha Activa! 🔥",
            f"¡Increíble! Has alcanzado una racha de {dias_racha} días consecutivos estudiando.",
            "racha",
        ))

    token_sesion = secrets.token_hex(32)
    fecha_expiracion = datetime.now() + timedelta(hours=HORAS_VALIDEZ_SESION)

    cursor.execute("""
        INSERT INTO public.sesiones (id_usuario, token_sesion, fecha_expiracion)
        VALUES (%s, %s, %s);
    """, (id_usuario, token_sesion, fecha_expiracion))

    conn.commit()
    return token_sesion


def login_usuario(correo: str, contrasena: str):
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    SELECT id_usuario, correo, rol, activo, intentos_fallidos,
                           "contraseña", dias_racha, ultima_conexion
                    FROM public.usuarios
                    WHERE correo = %s;
                """, (correo,))
                user = cursor.fetchone()

                if not user:
                    print(f"❌ Login fallido: el correo '{correo}' no existe.")
                    return None

                (id_usuario, db_correo, db_rol, activo, intentos_fallidos,
                 db_contrasena, dias_racha, ultima_conexion) = user

                if intentos_fallidos >= MAX_INTENTOS_FALLIDOS or not activo:
                    print(f"⚠️ Cuenta bloqueada o inactiva para el correo: {correo}")
                    return None

                if not verificar_contrasena(contrasena, db_contrasena):
                    _registrar_intento_fallido(cursor, conn, correo)
                    print(f"❌ Contraseña incorrecta para el usuario: {correo}")
                    return None

                token_sesion = _procesar_login_exitoso(
                    cursor, conn, id_usuario, dias_racha or 0, ultima_conexion
                )
                rol_limpio = str(db_rol).strip().lower()
                return (id_usuario, db_correo, rol_limpio, token_sesion)

    except Exception as e:
        print(f"⚠️ Error crítico en la función login_usuario: {e}")
        return None


# ===========================================================================
# REGISTRO
# ===========================================================================

def _contrasena_es_segura(contrasena: str) -> bool:
    return (
        len(contrasena) >= 8
        and re.search(r"[a-zA-Z]", contrasena) is not None
        and re.search(r"[0-9]", contrasena) is not None
        and len(set(contrasena)) >= 4
    )


def registrar_nuevo_estudiante(nombre: str, correo: str, contrasena: str):
    if not _contrasena_es_segura(contrasena):
        return False, "Contraseña insegura. Debe tener mínimo 8 caracteres con letras y números."

    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO usuarios (nombre, correo, "contraseña", rol, puntaje_total, activo)
                    VALUES (%s, %s, %s, 'estudiante', 0, TRUE) RETURNING id_usuario;
                """, (nombre, correo, hashear_contrasena(contrasena)))
                nuevo_id = cursor.fetchone()[0]

                # Medalla "Primeros Pasos" (id_logro = 1)
                cursor.execute(
                    "INSERT INTO logros_usuario (id_usuario, id_logro) VALUES (%s, 1);",
                    (nuevo_id,),
                )

                cursor.execute("""
                    INSERT INTO public.notificaciones (id_usuario, titulo, mensaje, tipo, leida)
                    VALUES (%s, %s, %s, %s, FALSE)
                """, (
                    nuevo_id,
                    "¡Bienvenido a Lynko! 🎉",
                    "Has recibido tu medalla 'Primeros pasos'. ¡Puedes verla en la sección de recompensas!",
                    "insignia",
                ))

                conn.commit()
                return True, nuevo_id
    except Exception as e:
        print(f"⚠️ Error al registrar modelo: {e}")
        return False, "El correo ya está registrado o hubo un problema en el servidor."


# ===========================================================================
# SESIONES
# ===========================================================================

def verificar_token_en_bd(token: str) -> bool:
    """Verifica que el token exista en la BD y no haya expirado."""
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT 1 FROM public.sesiones "
                    "WHERE token_sesion = %s AND fecha_expiracion > CURRENT_TIMESTAMP;",
                    (token,),
                )
                return cursor.fetchone() is not None
    except Exception as e:
        print(f"Error al verificar token: {e}")
        return False


def eliminar_sesion_en_bd(token: str) -> None:
    """Elimina el token de la tabla sesiones al cerrar sesión."""
    try:
        with obtener_conexion() as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM public.sesiones WHERE token_sesion = %s;", (token,))
    except Exception as e:
        print(f"Error al eliminar sesión: {e}")