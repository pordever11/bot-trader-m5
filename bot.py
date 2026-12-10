import os
import io
import json
from PIL import Image, ImageDraw
from pydantic import BaseModel, Field
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from google import genai
from google.genai import types

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

client = genai.Client(api_key=GEMINI_API_KEY)

class VelaProyectada(BaseModel):
    numero_vela: int = Field(description="1, 2 o 3")
    direccion: str = Field(description="'ALCISTA' o 'BAJISTA'")
    y_mecha_alta: int = Field(description="Coordenada Y en píxeles del punto más alto de la mecha")
    y_apertura: int = Field(description="Coordenada Y en píxeles donde abre el cuerpo")
    y_cierre: int = Field(description="Coordenada Y en píxeles donde cierra el cuerpo")
    y_mecha_baja: int = Field(description="Coordenada Y en píxeles del punto más bajo de la mecha")

class AnalisisYProyeccion(BaseModel):
    tendencia_actual: str
    zona_clave_texto: str
    y_nivel_clave: int = Field(description="Coordenada Y en píxeles del soporte o resistencia más importante cerca del precio actual")
    lectura_precio: str
    escenario_principal: str
    invalidacion: str
    x_ultima_vela: int = Field(description="Coordenada X en píxeles del centro de la última vela actual")
    ancho_vela_px: int = Field(description="Ancho promedio en píxeles de las velas del gráfico")
    espacio_entre_velas_px: int = Field(description="Distancia en píxeles entre centros de velas consecutivas")
    velas_proyectadas: list[VelaProyectada]

SYSTEM_PROMPT = """
Eres un trader senior experto en Price Action en temporalidad de 5 minutos (M5) en Pocket Option.
Analiza la captura de pantalla enviada por el usuario y devuelve el análisis técnico + las coordenadas exactas en píxeles para dibujar las próximas 3 velas (V1, V2, V3).

REGLAS ESTRICTAS DE COORDENADAS:
- Y=0 es el borde superior de la imagen. Precios más altos tienen menor Y; precios más bajos tienen mayor Y.
- La Vela 1 (V1) debe abrir al mismo nivel Y donde cierra la última vela visible en la captura.
- V2 abre donde cierra V1, y V3 abre donde cierra V2.
- Mantén proporciones realistas iguales al tamaño de las velas recientes de la captura.
- Indica también 'y_nivel_clave' para trazar una línea horizontal en el soporte o resistencia más relevante.
"""

def dibujar_proyeccion_avanzada(imagen: Image.Image, datos: AnalisisYProyeccion) -> io.BytesIO:
    img_base = imagen.convert("RGBA")
    ancho_orig, alto_orig = img_base.size

    ancho_cuerpo = max(8, int(datos.ancho_vela_px * 0.75))
    paso_x = max(ancho_cuerpo + 5, datos.espacio_entre_velas_px)
    espacio_necesario = datos.x_ultima_vela + (paso_x * 4) + 30

    if espacio_necesario > ancho_orig:
        extra_px = espacio_necesario - ancho_orig
        color_fondo = img_base.getpixel((15, 15))
        nuevo_lienzo = Image.new("RGBA", (ancho_orig + extra_px, alto_orig), color_fondo)
        nuevo_lienzo.paste(img_base, (0, 0))
        img_base = nuevo_lienzo

    ancho_final, alto_final = img_base.size
    overlay = Image.new("RGBA", (ancho_final, alto_final), (255, 255, 255, 0))
    draw = ImageDraw.Draw(overlay)

    COLOR_ALCISTA = (0, 230, 255, 230)
    COLOR_BAJISTA = (255, 200, 0, 230)
    COLOR_SEPARADOR = (255, 255, 255, 130)
    COLOR_NIVEL = (255, 80, 220, 180)

    if 10 < datos.y_nivel_clave < alto_final - 10:
        for x in range(max(20, datos.x_ultima_vela - (paso_x * 12)), min(ancho_final - 10, datos.x_ultima_vela + (paso_x * 4)), 14):
            draw.line([(x, datos.y_nivel_clave), (x + 7, datos.y_nivel_clave)], fill=COLOR_NIVEL, width=2)

    x_sep = datos.x_ultima_vela + int(paso_x * 0.5)
    for y in range(20, alto_final - 20, 16):
        draw.line([(x_sep, y), (x_sep, y + 8)], fill=COLOR_SEPARADOR, width=2)

    for i, vela in enumerate(datos.velas_proyectadas):
        cx = datos.x_ultima_vela + (paso_x * (i + 1))
        color = COLOR_ALCISTA if vela.direccion.upper() == "ALCISTA" else COLOR_BAJISTA

        y_top_m = max(8, min(vela.y_mecha_alta, vela.y_apertura, vela.y_cierre))
        y_bot_m = min(alto_final - 8, max(vela.y_mecha_baja, vela.y_apertura, vela.y_cierre))
        draw.line([(cx, y_top_m), (cx, y_bot_m)], fill=color, width=2)

        y_top_c = min(vela.y_apertura, vela.y_cierre)
        y_bot_c = max(vela.y_apertura, vela.y_cierre)
        if y_bot_c - y_top_c < 4:
            y_bot_c = y_top_c + 4

        x1 = cx - (ancho_cuerpo // 2)
        x2 = cx + (ancho_cuerpo // 2)
        draw.rectangle([x1, y_top_c, x2, y_bot_c], fill=color, outline=(255, 255, 255, 255), width=1)
        draw.text((cx - 8, max(5, y_top_m - 16)), f"V{vela.numero_vela}", fill=(255, 255, 255, 255))

    resultado = Image.alpha_composite(img_base, overlay).convert("RGB")
    buffer = io.BytesIO()
    resultado.save(buffer, format="JPEG", quality=95)
    buffer.seek(0)
    return buffer

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📲 *Asistente Visual M5 Activo*\n\n"
        "Mándame una captura de tu gráfico de Pocket Option desde el teléfono.\n\n"
        "Te devolveré la imagen con 3 velas proyectadas (V1, V2, V3):\n"
        "🔵 *Cian:* Vela Alcista\n"
        "🟡 *Amarillo:* Vela Bajista\n"
        "🟣 *Línea Magenta:* Nivel S/R clave\n\n"
        "💡 *Tu plan:* Deja pasar V1 como confirmación y evalúa entrada en V2 o V3.",
        parse_mode="Markdown"
    )

async def manejar_imagen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("🔍 Analizando gráfico y dibujando proyección V1 - V3...")
    try:
        foto = update.message.photo[-1]
        archivo = await context.bot.get_file(foto.file_id)
        bytes_img = await archivo.download_as_bytearray()
        imagen = Image.open(io.BytesIO(bytes_img))
        ancho, alto = imagen.size

        prompt = f"Imagen de {ancho}x{alto} px. {update.message.caption or 'Analiza y proyecta 3 velas en M5.'}"

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[imagen, prompt],
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=AnalisisYProyeccion,
                temperature=0.2
            )
        )

        datos = AnalisisYProyeccion(**json.loads(response.text))
        img_final = dibujar_proyeccion_avanzada(imagen, datos)

        texto = (
            f"📊 *PROYECCIÓN M5 (V1 → V3)*\n\n"
            f"• *Tendencia:* {datos.tendencia_actual}\n"
            f"• *Nivel Clave (🟣):* {datos.zona_clave_texto}\n"
            f"• *Lectura:* {datos.lectura_precio}\n"
            f"• *Escenario:* {datos.escenario_principal}\n"
            f"• *Invalidación:* {datos.invalidacion}"
        )

        await msg.delete()
        await update.message.reply_photo(photo=img_final, caption=texto, parse_mode="Markdown")

    except Exception as e:
        await msg.edit_text(f"⚠️ Error al analizar: {str(e)}")

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, manejar_imagen))
    app.run_polling()

if __name__ == "__main__":
    main()
      
