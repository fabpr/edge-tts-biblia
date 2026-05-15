from flask import Flask, request, send_file, jsonify

import edge_tts

import hashlib

import os

import asyncio

import tempfile

import subprocess

import imageio_ffmpeg

import time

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

MAX_CHARS = 2800

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

def escolher_voz(lang="", voice=""):

    if voice:

        return voice

    return VOICES.get(lang, DEFAULT_VOICE)

def dividir_texto(texto, limite=MAX_CHARS):

    partes = []

    atual = ""

    frases = texto.split(". ")

    for frase in frases:

        frase = frase.strip()

        if not frase:

            continue

        frase += ". "

        if len(atual) + len(frase) > limite:

            if atual.strip():

                partes.append(atual.strip())

            atual = frase

        else:

            atual += frase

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

        mode='w',

        suffix='.txt',

        delete=False

    )

    for mp3 in lista:

        arquivo_lista.write(f"file '{mp3}'\n")

    arquivo_lista.close()

    cmd = [

        FFMPEG,

        '-y',

        '-f', 'concat',

        '-safe', '0',

        '-i', arquivo_lista.name,

        '-c', 'copy',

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

        '-y',

        '-i', entrada,

        '-ac', '1',

        '-ar', '24000',

        '-b:a', '48k',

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

    try:

        texto = request.form.get("text", "").strip()

        versao = request.form.get("versao", "").strip()

        livro = request.form.get("livro", "").strip()

        capitulo = request.form.get("capitulo", "").strip()

        lang = request.form.get("lang", "pt-BR").strip()

        voice = request.form.get("voice", "").strip()

        if not texto:

            return jsonify({

                "ok": False,

                "erro": "Texto vazio"

            }), 400

        voz = escolher_voz(lang, voice)

        chave = "|".join([

            versao,

            livro,

            capitulo,

            voz,

            texto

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

            return send_file(

                arquivo_final,

                mimetype="audio/mpeg"

            )

        print("GERANDO:", livro, capitulo)

        partes = dividir_texto(texto)

        arquivos_partes = []

        for i, parte in enumerate(partes):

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

            time.sleep(1)

        unido = tempfile.NamedTemporaryFile(

            suffix=".mp3",

            delete=False

        )

        unido.close()

        unir_mp3(

            arquivos_partes,

            unido.name

        )

        comprimir_mp3(

            unido.name,

            arquivo_final

        )

        for arq in arquivos_partes:

            try:

                os.remove(arq)

            except:

                pass

        try:

            os.remove(unido.name)

        except:

            pass

        return send_file(

            arquivo_final,

            mimetype="audio/mpeg"

        )

    except Exception as e:

        return jsonify({

            "ok": False,

            "erro": str(e)

        }), 500

if __name__ == "__main__":

    app.run(

        host="0.0.0.0",

        port=10000

    
