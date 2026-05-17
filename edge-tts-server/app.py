from flask import Flask, request, send_file, jsonify, Response
import asyncio
import edge_tts
import hashlib
import os
import re
import html
import tempfile
import subprocess
import time
from pathlib import Path
from contextlib import contextmanager

try:
    import fcntl
except Exception:  # pragma: no cover
    fcntl = None

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = os.environ.get("FFMPEG", "ffmpeg")


app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = Path(os.environ.get("CACHE_DIR", BASE_DIR / "cache"))
TMP_DIR = Path(os.environ.get("TMP_DIR", BASE_DIR / "tmp"))

CACHE_DIR.mkdir(parents=True, exist_ok=True)
TMP_DIR.mkdir(parents=True, exist_ok=True)


VOICES = {
    "pt-BR": "pt-BR-AntonioNeural",
    "pt": "pt-BR-AntonioNeural",
    "es": "es-ES-AlvaroNeural",
    "es-ES": "es-ES-AlvaroNeural",
}

DEFAULT_VOICE = os.environ.get("DEFAULT_VOICE", "pt-BR-AntonioNeural")

MAX_CHARS = int(os.environ.get("MAX_CHARS", "520"))
EDGE_TIMEOUT = int(os.environ.get("EDGE_TIMEOUT", "90"))
RETRIES = int(os.environ.get("EDGE_RETRIES", "5"))

RATE_DEFAULT = os.environ.get("RATE_DEFAULT", "-6%")
PITCH_DEFAULT = os.environ.get("PITCH_DEFAULT", "+0Hz")

# Agora o padrão é ler número dos versículos.
LER_NUMERO_VERSICULO = os.environ.get("LER_NUMERO_VERSICULO", "1") == "1"

# Agora o padrão é ler abertura do capítulo.
LER_ABERTURA_CAPITULO = os.environ.get("LER_ABERTURA_CAPITULO", "1") == "1"

COMPRESS_MP3 = os.environ.get("COMPRESS_MP3", "0") == "1"


def escolher_voz(lang: str = "", voice: str = "") -> str:
    voice = (voice or "").strip()

    if voice:
        return voice

    return VOICES.get((lang or "").strip(), DEFAULT_VOICE)


def limpar_html(texto: str) -> str:
    texto = str(texto or "")

    # Decodifica entidades HTML: &nbsp;, &quot;, &#39;, &amp; etc.
    texto = html.unescape(texto)

    # Remove scripts e estilos.
    texto = re.sub(
        r"<script\b[^>]*>.*?</script>",
        " ",
        texto,
        flags=re.I | re.S
    )

    texto = re.sub(
        r"<style\b[^>]*>.*?</style>",
        " ",
        texto,
        flags=re.I | re.S
    )

    # Remove tags HTML comuns, preservando espaço.
    texto = re.sub(
        r"</?(div|p|br|li|ul|ol|span|sup|sub|strong|b|em|i|small|section|article|header|footer|blockquote)[^>]*>",
        " ",
        texto,
        flags=re.I
    )

    # Remove qualquer outra tag HTML restante.
    texto = re.sub(r"<[^>]+>", " ", texto)

    # Remove caracteres invisíveis e espaços especiais.
    texto = texto.replace("\r", " ")
    texto = texto.replace("\n", " ")
    texto = texto.replace("\u200b", "")
    texto = texto.replace("\ufeff", "")
    texto = texto.replace("\xa0", " ")

    # Remove sobras de tags que às vezes chegam como texto puro:
    # "div i 1. i div", "/i", "/div", etc.
    texto = re.sub(
        r"(^|\s)/?(div|span|i|b|em|strong|sup|sub|p|br|small)(?=\s|$)",
        " ",
        texto,
        flags=re.I
    )

    texto = re.sub(r"\s+", " ", texto).strip()

    return texto


def normalizar_texto_biblico(texto: str) -> str:
    texto = limpar_html(texto)

    if not texto:
        return ""

    # Remove referência bíblica inicial, preservando o primeiro versículo.
    # Exemplo:
    # "Gênesis 2:1-2: Desse modo..." -> "Versículo 1. Desse modo..."
    texto = re.sub(
        r"^\s*([1-3]?\s*[A-Za-zÀ-ÿ]+(?:\s+[A-Za-zÀ-ÿ]+)*)\s+"
        r"(\d{1,3})\s*[:.]\s*(\d{1,3})"
        r"(?:\s*[-–—]\s*\d{1,3})?\s*[:.)-]?\s+",
        lambda m: f"Versículo {m.group(3)}. ",
        texto,
        flags=re.I
    )

    if LER_NUMERO_VERSICULO:
        # 1) Primeiro protege os versículos que JÁ estão escritos como "Versículo 1."
        # para impedir que a regra dos números transforme o "1." de novo.
        protegidos = {}

        def proteger_versiculo(m):
            n = m.group(1)
            chave = f"__VERSICULO_{len(protegidos)}__"
            protegidos[chave] = f"Versículo {n}. "
            return chave + " "

        texto = re.sub(
            r"\b[Vv]ers[íi]culo\s+(\d{1,3})\s*[\.)-]?\s+",
            proteger_versiculo,
            texto
        )

        # 2) Converte "v. 1 texto" em "Versículo 1. texto".
        def converter_v(m):
            n = m.group(1)
            chave = f"__VERSICULO_{len(protegidos)}__"
            protegidos[chave] = f"Versículo {n}. "
            return chave + " "

        texto = re.sub(
            r"\bv\.?\s*(\d{1,3})\s*[\.)-]?\s+",
            converter_v,
            texto,
            flags=re.I
        )

        # 3) Converte apenas numeração crua de versículo:
        # "1. No princípio..." -> "Versículo 1. No princípio..."
        # "... terra. 2. No sétimo dia..." -> "... terra. Versículo 2. No sétimo dia..."
        #
        # IMPORTANTE:
        # não pode mexer em "capítulo 1.", nem no número já protegido.
        def converter_numero(m):
            prefixo = m.group(1)
            n = m.group(2)

            # Se antes do número houver "capítulo", não converter.
            antes = texto[max(0, m.start() - 20):m.start()].lower()
            if "capítulo" in antes or "capitulo" in antes:
                return m.group(0)

            return f"{prefixo}Versículo {n}. "

        texto = re.sub(
            r"(^|[\s“\"'(\[])(\d{1,3})\s*[\.)-]\s+",
            converter_numero,
            texto
        )

        # 4) Restaura os versículos protegidos.
        for chave, valor in protegidos.items():
            texto = texto.replace(chave, valor)

        # 5) Remove duplicações acidentais:
        # "Versículo Versículo 1." -> "Versículo 1."
        texto = re.sub(
            r"\b[Vv]ers[íi]culo\s+Vers[íi]culo\s+(\d{1,3})\.",
            r"Versículo \1.",
            texto
        )

        texto = re.sub(
            r"\b[Vv]ers[íi]culo\s*,\s*vers[íi]culo\s+(\d{1,3})\.",
            r"Versículo \1.",
            texto,
            flags=re.I
        )

    else:
        texto = re.sub(
            r"\b[Vv]ers[íi]culo\s+\d{1,3}\s*[\.)-]?\s*",
            " ",
            texto
        )

        texto = re.sub(
            r"\bv\.?\s*\d{1,3}\s*[\.)-]?\s*",
            " ",
            texto,
            flags=re.I
        )

        texto = re.sub(
            r"(^|[\s“\"'(\[])(\d{1,3})\s*[\.)-]\s+",
            r"\1",
            texto
        )

    # Normalizações finais.
    texto = texto.replace("—", ", ")
    texto = texto.replace("–", "-")

    texto = re.sub(r"\s+([,.;:!?])", r"\1", texto)
    texto = re.sub(r"([,.;:!?])([^\s])", r"\1 \2", texto)
    texto = re.sub(r"\s+", " ", texto).strip()

    return texto


def montar_texto_para_ler(
    texto_original: str,
    livro: str,
    capitulo: str
) -> str:
    texto_limpo = normalizar_texto_biblico(texto_original)

    abertura = ""

    if LER_ABERTURA_CAPITULO and livro and capitulo:
        abertura = f"{livro}, capítulo {capitulo}. "

    texto_para_ler = (abertura + texto_limpo).strip()

    # Evita duplicação se por algum motivo o texto já vier começando com
    # "Gênesis, capítulo 2."
    texto_para_ler = re.sub(
        r"^(.+?,\s*cap[íi]tulo\s+\d{1,3}\.\s*)\1+",
        r"\1",
        texto_para_ler,
        flags=re.I
    )

    return texto_para_ler


def dividir_texto(
    texto: str,
    limite: int = MAX_CHARS,
    ja_normalizado: bool = False
) -> list[str]:
    if not ja_normalizado:
        texto = normalizar_texto_biblico(texto)

    if not texto:
        return []

    # Primeiro quebra por pontuação.
    sentencas = re.split(r"(?<=[.!?;:])\s+", texto)

    partes: list[str] = []
    atual = ""

    def flush():
        nonlocal atual

        if atual.strip():
            partes.append(atual.strip())

        atual = ""

    for s in sentencas:
        s = s.strip()

        if not s:
            continue

        if len(s) > limite:
            flush()

            # Se a sentença for muito grande, quebra por vírgula.
            pedacos = re.split(r"(?<=,)\s+", s)
            bloco = ""

            for p in pedacos:
                p = p.strip()

                if not p:
                    continue

                if len(p) > limite:
                    if bloco:
                        partes.append(bloco.strip())
                        bloco = ""

                    # Se ainda for muito grande, quebra por palavras.
                    palavras = p.split()
                    temp = ""

                    for w in palavras:
                        candidato = (temp + " " + w).strip()

                        if len(candidato) > limite and temp:
                            partes.append(temp.strip())
                            temp = w
                        else:
                            temp = candidato

                    if temp:
                        partes.append(temp.strip())

                else:
                    candidato_bloco = (bloco + " " + p).strip()

                    if len(candidato_bloco) > limite and bloco:
                        partes.append(bloco.strip())
                        bloco = p
                    else:
                        bloco = candidato_bloco

            if bloco:
                partes.append(bloco.strip())

            continue

        candidato = (atual + " " + s).strip()

        if len(candidato) > limite and atual:
            flush()
            atual = s
        else:
            atual = candidato

    flush()

    return [p for p in partes if p]


async def gerar_tts(
    texto: str,
    voz: str,
    arquivo: str,
    rate: str,
    pitch: str
) -> None:
    communicate = edge_tts.Communicate(
        texto,
        voz,
        rate=rate,
        pitch=pitch
    )

    await asyncio.wait_for(
        communicate.save(arquivo),
        timeout=EDGE_TIMEOUT
    )


async def gerar_com_retry(
    texto: str,
    voz: str,
    arquivo: str,
    rate: str,
    pitch: str,
    tentativas: int = RETRIES
) -> None:
    ultimo_erro = None

    for tentativa in range(1, tentativas + 1):
        try:
            if os.path.exists(arquivo):
                os.remove(arquivo)

            await gerar_tts(
                texto,
                voz,
                arquivo,
                rate,
                pitch
            )

            if os.path.exists(arquivo) and os.path.getsize(arquivo) > 1000:
                return

            ultimo_erro = RuntimeError("arquivo MP3 vazio ou pequeno demais")

        except Exception as e:
            ultimo_erro = e

        await asyncio.sleep(min(18, 2 * tentativa))

    raise RuntimeError(
        f"Falha Edge-TTS após {tentativas} tentativas: {ultimo_erro}"
    )


def unir_mp3(lista: list[str], saida: str) -> None:
    if not lista:
        raise RuntimeError("nenhuma parte de áudio foi gerada")

    if len(lista) == 1 and not COMPRESS_MP3:
        os.replace(lista[0], saida)
        lista.clear()
        return

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        delete=False,
        encoding="utf-8"
    ) as arquivo_lista:
        lista_path = arquivo_lista.name

        for mp3 in lista:
            arquivo_lista.write(
                "file '{}'\n".format(str(mp3).replace("'", "'\\''"))
            )

    try:
        if COMPRESS_MP3:
            temp_concat = saida + ".concat.mp3"

            cmd_concat = [
                FFMPEG,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", lista_path,
                "-c", "copy",
                temp_concat
            ]

            subprocess.run(
                cmd_concat,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True
            )

            cmd = [
                FFMPEG,
                "-y",
                "-i", temp_concat,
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

            try:
                os.remove(temp_concat)
            except Exception:
                pass

        else:
            cmd = [
                FFMPEG,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", lista_path,
                "-c", "copy",
                saida
            ]

            subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True
            )

    finally:
        try:
            os.remove(lista_path)
        except Exception:
            pass


@contextmanager
def file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with open(lock_path, "w") as fh:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)

        try:
            yield

        finally:
            if fcntl:
                fcntl.flock(fh, fcntl.LOCK_UN)


def request_payload() -> dict:
    if request.is_json:
        data = request.get_json(silent=True) or {}
    else:
        data = request.form.to_dict() or request.args.to_dict() or {}

    return data


def quer_json() -> bool:
    # Só retorna JSON quando for pedido explicitamente:
    # /tts?format=json
    #
    # Não use o header Accept, porque alguns clientes PHP/cURL enviam
    # application/json e isso faz o endpoint /tts devolver JSON em vez de MP3.
    return request.args.get("format") == "json"


@app.route("/")
def home():
    return "Edge-TTS Bíblia OK"


@app.route("/health")
def health():
    return jsonify({
        "ok": True,
        "cache": str(CACHE_DIR),
        "tmp": str(TMP_DIR),
        "ffmpeg": bool(FFMPEG),
        "ler_numero_versiculo": LER_NUMERO_VERSICULO,
        "ler_abertura_capitulo": LER_ABERTURA_CAPITULO,
    })


@app.route("/debug-normalizar", methods=["GET", "POST"])
def debug_normalizar():
    data = request_payload()

    texto_original = str(data.get("text") or data.get("texto") or "").strip()
    livro = str(data.get("livro") or "").strip()
    capitulo = str(data.get("capitulo") or "").strip()

    texto_limpo = normalizar_texto_biblico(texto_original)
    texto_para_ler = montar_texto_para_ler(
        texto_original,
        livro,
        capitulo
    )

    partes = dividir_texto(
        texto_para_ler,
        ja_normalizado=True
    )

    return jsonify({
        "ok": True,
        "texto_original": texto_original,
        "texto_limpo": texto_limpo,
        "texto_para_ler": texto_para_ler,
        "partes": partes,
    })


@app.route("/tts", methods=["GET", "POST"])
def tts():
    arquivos_partes: list[str] = []
    started = time.time()

    try:
        data = request_payload()

        texto_original = str(data.get("text") or data.get("texto") or "").strip()
        versao = str(data.get("versao") or "").strip().upper()
        livro = str(data.get("livro") or "").strip()
        capitulo = str(data.get("capitulo") or "").strip()
        lang = str(data.get("lang") or "pt-BR").strip()
        voice = str(data.get("voice") or "").strip()
        rate = str(data.get("rate") or RATE_DEFAULT).strip()
        pitch = str(data.get("pitch") or PITCH_DEFAULT).strip()

        if not texto_original:
            return jsonify({
                "ok": False,
                "erro": "Texto vazio"
            }), 400

        voz = escolher_voz(lang, voice)

        texto_para_ler = montar_texto_para_ler(
            texto_original,
            livro,
            capitulo
        )

        partes = dividir_texto(
            texto_para_ler,
            ja_normalizado=True
        )

        if not partes:
            return jsonify({
                "ok": False,
                "erro": "Texto vazio após normalização"
            }), 400

        chave = "|".join([
            versao,
            livro,
            capitulo,
            voz,
            rate,
            pitch,
            texto_para_ler
        ])

        hash_nome = hashlib.sha256(
            chave.encode("utf-8")
        ).hexdigest()

        arquivo_final = CACHE_DIR / f"{hash_nome}.mp3"
        lock_path = CACHE_DIR / f"{hash_nome}.lock"

        with file_lock(lock_path):
            if arquivo_final.exists() and arquivo_final.stat().st_size > 1000:
                if quer_json():
                    return jsonify({
                        "ok": True,
                        "cached": True,
                        "arquivo": arquivo_final.name,
                        "segundos": round(time.time() - started, 2),
                        "texto_para_ler": texto_para_ler,
                    })

                return send_file(
                    str(arquivo_final),
                    mimetype="audio/mpeg",
                    conditional=True,
                    max_age=31536000
                )

            tmp_final = str(TMP_DIR / f"{hash_nome}.{os.getpid()}.tmp.mp3")

            print(
                f"GERANDO {versao} {livro} {capitulo}: "
                f"{len(texto_para_ler)} chars, {len(partes)} partes",
                flush=True
            )

            for idx, parte in enumerate(partes, start=1):
                tmp = tempfile.NamedTemporaryFile(
                    dir=str(TMP_DIR),
                    suffix=f".p{idx}.mp3",
                    delete=False
                )

                tmp.close()

                asyncio.run(
                    gerar_com_retry(
                        parte,
                        voz,
                        tmp.name,
                        rate,
                        pitch
                    )
                )

                arquivos_partes.append(tmp.name)

                # pequena pausa para evitar excesso de chamadas ao Edge-TTS
                time.sleep(0.7)

            unir_mp3(
                arquivos_partes,
                tmp_final
            )

            arquivos_partes.clear()

            if not os.path.exists(tmp_final) or os.path.getsize(tmp_final) <= 1000:
                raise RuntimeError("MP3 final não foi gerado corretamente")

            os.replace(
                tmp_final,
                arquivo_final
            )

        if quer_json():
            return jsonify({
                "ok": True,
                "cached": False,
                "arquivo": arquivo_final.name,
                "partes": len(partes),
                "segundos": round(time.time() - started, 2),
                "texto_para_ler": texto_para_ler,
            })

        return send_file(
            str(arquivo_final),
            mimetype="audio/mpeg",
            conditional=True,
            max_age=31536000
        )

    except Exception as e:
        app.logger.exception("Falha no /tts")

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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))

    app.run(
        host="0.0.0.0",
        port=port
    )
