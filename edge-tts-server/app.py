from flask import Flask, request, send_file
import edge_tts
import hashlib
import os
import asyncio

app = Flask(__name__)

CACHE_DIR = "cache"

os.makedirs(CACHE_DIR, exist_ok=True)

VOICE = "pt-BR-FranciscaNeural"

async def gerar_audio(texto, arquivo):

    communicate = edge_tts.Communicate(
        texto,
        VOICE
    )

    await communicate.save(arquivo)

@app.route("/tts", methods=["POST"])

def tts():

    texto = request.form.get("text", "")

    if not texto:
        return "Texto vazio", 400

    hash_nome = hashlib.md5(texto.encode()).hexdigest()

    arquivo = f"{CACHE_DIR}/{hash_nome}.mp3"

    if not os.path.exists(arquivo):

        asyncio.run(
            gerar_audio(texto, arquivo)
        )

    return send_file(
        arquivo,
        mimetype="audio/mpeg"
    )

@app.route("/")

def home():
    return "Edge-TTS Bíblia OK"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
    