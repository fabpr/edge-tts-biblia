from flask import Flask, request, send_file, jsonify
import edge_tts
import hashlib
import os
import asyncio
import tempfile
import subprocess
import imageio_ffmpeg

app = Flask(__name__)

CACHE_DIR = "cache"
os.makedirs(CACHE_DIR, exist_ok=True)

VOICES = {
    "pt-BR": "pt-BR-AntonioNeural",
    "pt": "pt-BR-AntonioNeural",
    "es": "es-ES-AlvaroNeural",
    "es-ES": "es-ES-AlvaroNeural"
}

DEFAULT_VOICE = "pt-BR-AntonioNeural"
DEFAULT_RATE = "-5%"
DEFAULT_PITCH = "+0Hz"
DEFAULT_BITRATE = "48k"


def escolher_voz(lang: str = "", voice: str = "") -> str:
    if voice:
        return voice
    lang = (lang or "").strip()
    return VOICES.get(lang, DEFAULT_VOICE)


async def gerar_edge_tts(texto: str, voz: str, arquivo_temp: str):
    communicate = edge_tts.Communicate(
        texto,
        voz,
        rate=DEFAULT_RATE,
        pitch=DEFAULT_PITCH
    )
    await communicate.save(arquivo_temp)


def comprimir_mp3(entrada: str, saida: str, bitrate: str = DEFAULT_BITRATE):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    cmd = [
        ffmpeg,
        "-y",
        "-i", entrada,
        "-ac", "1",
        "-b:a", bitrate,
        "-ar", "24000",
        saida
    ]

    subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True
    )


@app.route("/", methods=["GET"])
def home():
    return "Edge-TTS Bíblia OK"


@app.route("/tts", methods=["POST"])
def tts():
    texto = request.form.get("text", "").strip()
    versao = request.form.get("versao", "").strip()
    livro = request.form.get("livro", "").strip()
    capitulo = request.form.get("capitulo", "").strip()
    lang = request.form.get("lang", "pt-BR").strip()
    voice = request.form.get("voice", "").strip()
    bitrate = request.form.get("bitrate", DEFAULT_BITRATE).strip()

    if not texto:
        return jsonify({"ok": False, "erro": "Texto vazio"}), 400

    voz = escolher_voz(lang, voice)

    chave = "|".join([
        versao,
        livro,
        capitulo,
        lang,
        voz,
        bitrate,
        texto
    ])

    hash_nome = hashlib.md5(chave.encode("utf-8")).hexdigest()
    arquivo_final = os.path.join(CACHE_DIR, f"{hash_nome}.mp3")

    if os.path.exists(arquivo_final):
        return send_file(
            arquivo_final,
            mimetype="audio/mpeg",
            as_attachment=False,
            download_name=f"{hash_nome}.mp3"
        )

    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        arquivo_temp = tmp.name

    try:
        asyncio.run(gerar_edge_tts(texto, voz, arquivo_temp))
        comprimir_mp3(arquivo_temp, arquivo_final, bitrate)

        return send_file(
            arquivo_final,
            mimetype="audio/mpeg",
            as_attachment=False,
            download_name=f"{hash_nome}.mp3"
        )

    except Exception as e:
        return jsonify({
            "ok": False,
            "erro": str(e)
        }), 500

    finally:
        try:
            if os.path.exists(arquivo_temp):
                os.remove(arquivo_temp)
        except Exception:
            pass


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
