from flask import Flask, request, send_file, jsonify
import edge_tts
import hashlib
import os
import asyncio

app = Flask(__name__)

CACHE_DIR = "cache"
os.makedirs(CACHE_DIR, exist_ok=True)

DEFAULT_VOICE = "pt-BR-AntonioNeural"
DEFAULT_RATE = "-8%"

ALLOWED_VOICES = {
    "pt-BR-AntonioNeural",
    "pt-BR-FranciscaNeural",
    "pt-BR-BrendaNeural",
    "pt-BR-DonatoNeural",
    "pt-BR-ElzaNeural",
    "pt-BR-FabioNeural",
    "pt-BR-GiovannaNeural",
    "pt-BR-HumbertoNeural",
    "pt-BR-JulioNeural",
    "pt-BR-LeilaNeural",
    "pt-BR-LeticiaNeural",
    "pt-BR-ManuelaNeural",
    "pt-BR-NicolauNeural",
    "pt-BR-ThalitaNeural",
    "pt-BR-ValerioNeural",
    "pt-BR-YaraNeural",
    "es-ES-AlvaroNeural",
    "es-ES-ElviraNeural",
    "es-MX-DaliaNeural",
    "es-MX-JorgeNeural",
}


def limpar_rate(rate: str) -> str:
    rate = (rate or DEFAULT_RATE).strip()
    if rate in ["+0%", "0%", "-0%"]:
        return "+0%"
    if len(rate) <= 5 and (rate.startswith("+") or rate.startswith("-")) and rate.endswith("%"):
        meio = rate[1:-1]
        if meio.isdigit():
            valor = int(meio)
            if 0 <= valor <= 50:
                return rate
    return DEFAULT_RATE


async def gerar_audio(texto: str, arquivo: str, voice: str, rate: str):
    communicate = edge_tts.Communicate(texto, voice=voice, rate=rate)
    await communicate.save(arquivo)


@app.route("/", methods=["GET", "HEAD"])
def home():
    return "Edge-TTS Bíblia OK"


@app.route("/health", methods=["GET", "HEAD"])
def health():
    return jsonify({"ok": True, "service": "edge-tts-biblia"})


@app.route("/tts", methods=["POST"])
def tts():
    texto = request.form.get("text", "").strip()
    voice = request.form.get("voice", DEFAULT_VOICE).strip() or DEFAULT_VOICE
    rate = limpar_rate(request.form.get("rate", DEFAULT_RATE))

    if not texto:
        return jsonify({"ok": False, "message": "Texto vazio"}), 400

    if len(texto) > 22000:
        return jsonify({"ok": False, "message": "Texto muito longo"}), 413

    if voice not in ALLOWED_VOICES:
        voice = DEFAULT_VOICE

    hash_nome = hashlib.sha256((voice + "|" + rate + "|" + texto).encode("utf-8")).hexdigest()
    arquivo = os.path.join(CACHE_DIR, f"{hash_nome}.mp3")

    if not os.path.exists(arquivo) or os.path.getsize(arquivo) < 1000:
        try:
            asyncio.run(gerar_audio(texto, arquivo, voice, rate))
        except Exception as e:
            return jsonify({"ok": False, "message": "Falha ao gerar áudio", "error": str(e)}), 500

    return send_file(arquivo, mimetype="audio/mpeg", as_attachment=False, download_name="biblia.mp3")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
