from flask import Flask, request, send_file, jsonify
import edge_tts
import hashlib
import os
import asyncio
import tempfile
import subprocess
import imageio_ffmpeg
import time
import re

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
MAX_CHARS = 1200
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

# Altere para True se quiser que leia "Versículo 1..."
LER_NUMERO_VERSICULO = False


def escolher_voz(lang="", voice=""):
    if voice:
        return voice
    return VOICES.get(lang, DEFAULT_VOICE)


def normalizar_texto_biblico(texto):
    texto = texto.replace("\r", " ").replace("\n", " ")
    texto = re.sub(r"\s+", " ", texto).strip()

    # Remove caracteres invisíveis
    texto = texto.replace("\u200b", "").replace("\ufeff", "")

    # Remove marcadores tipo "1.", "2.", "31." no início dos versículos
    if LER_NUMERO_VERSICULO:
        texto = re.sub(
            r"(^|\s)(\d{1,3})[\.\)]\s+",
            lambda m: f" Versículo {m.group(2)}. ",
            texto
        )
    else:
        texto = re.sub(
            r"(^|\s)(\d{1,3})[\.\)]\s+",
            " ",
            texto
        )

    texto = re.sub(r"\s+", " ", texto).strip()

    return texto


def dividir_texto(texto, limite=MAX_CHARS):
    texto = normalizar_texto_biblico(texto)

    # Divide por pontuação real, não por número de versículo
    sentencas = re.split(r"(?<=[.!?;:])\s+", texto)

    partes = []
    atual = ""

    for s in sentencas:
        s = s.strip()
        if not s:
            continue

        if len(atual) + len(s) + 1 > limite:
            if atual.strip():
                partes.append(atual.strip())
            atual = s
        else:
            atual = (atual + " " + s).strip()

    if atual.strip():
        partes.append(atual.strip())

    return partes


async def gerar_tts(texto, voz, arquivo):
    communicate = edge_tts.Communicate(
        texto,
        voz,
        rate="-5%",
        pitch="+0Hz"
    )
    await communicate.save(arquivo)


async def gerar_com_retry(texto, voz, arquivo, tentativas=3):
    ultimo_erro = None

    for tentativa in range(tentativas):
        try:
            await gerar_tts(texto, voz, arquivo)

            if os.path.exists(arquivo) and os.path.getsize(arquivo) > 1000:
                return

        except Exception as e:
            ultimo_erro = e
            await asyncio.sleep(2)

    raise Exception(f"Falha Edge-TTS: {ultimo_erro}")


def unir_mp3(lista, saida):
    arquivo_lista = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        delete=False
    )

    for mp3 in lista:
        arquivo_lista.write(f"file '{mp3}'\n")

    arquivo_lista.close()

    cmd = [
        FFMPEG,
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", arquivo_lista.name,
        "-c", "copy",
        saida
    ]

    subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True
    )

    os.remove(arquivo_lista.name)


def comprimir_mp3(entrada, saida):
    cmd = [
        FFMPEG,
        "-y",
        "-i", entrada,
        "-ac", "1",
        "-ar", "24000",
        "-b:a", "48k",
        saida
    ]

    subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True
    )


@app.route("/")
def home():
    return "Edge-TTS Bíblia OK"


@app.route("/tts", methods=["POST"])
def tts():
    arquivos_partes = []
    unido = None

    try:
        texto_original = request.form.get("text", "").strip()
        versao = request.form.get("versao", "").strip()
        livro = request.form.get("livro", "").strip()
        capitulo = request.form.get("capitulo", "").strip()
        lang = request.form.get("lang", "pt-BR").strip()
        voice = request.form.get("voice", "").strip()

        if not texto_original:
            return jsonify({
                "ok": False,
                "erro": "Texto vazio"
            }), 400

        voz = escolher_voz(lang, voice)
        texto_limpo = normalizar_texto_biblico(texto_original)

        chave = "|".join([
            versao,
            livro,
            capitulo,
            voz,
            texto_limpo
        ])

        hash_nome = hashlib.md5(
            chave.encode("utf-8")
        ).hexdigest()

        arquivo_final = os.path.join(
            CACHE_DIR,
            f"{hash_nome}.mp3"
        )

        if os.path.exists(arquivo_final):
            print("CACHE HIT:", livro, capitulo)
            return send_file(arquivo_final, mimetype="audio/mpeg")

        print("GERANDO:", livro, capitulo)

        partes = dividir_texto(texto_limpo)

        for parte in partes:
            arq = tempfile.NamedTemporaryFile(
                suffix=".mp3",
                delete=False
            )
            arq.close()

            asyncio.run(
                gerar_com_retry(
                    parte,
                    voz,
                    arq.name
                )
            )

            arquivos_partes.append(arq.name)
            time.sleep(1.2)

        unido_tmp = tempfile.NamedTemporaryFile(
            suffix=".mp3",
            delete=False
        )
        unido = unido_tmp.name
        unido_tmp.close()

        unir_mp3(arquivos_partes, unido)
        comprimir_mp3(unido, arquivo_final)

        return send_file(arquivo_final, mimetype="audio/mpeg")

    except Exception as e:
        return jsonify({
            "ok": False,
            "erro": str(e)
        }), 500

    finally:
        for arq in arquivos_partes:
            try:
                if os.path.exists(arq):
                    os.remove(arq)
            except Exception:
                pass

        try:
            if unido and os.path.exists(unido):
                os.remove(unido)
        except Exception:
            pass


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
