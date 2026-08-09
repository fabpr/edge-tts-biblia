#!/usr/bin/env python3
"""Gera um video narrado (MP4) a partir de um roteiro JSON.

Cada cena do roteiro vira um slide renderizado com Pillow, narrado com
edge-tts (mesma engine ja usada pelo edge-tts-server) e montado com ffmpeg.

Uso:
    python3 gerar_video.py roteiro.json -o apresentacao.mp4

Modo previa (sem rede / sem narracao real, so o tempo estimado de leitura):
    python3 gerar_video.py roteiro.json --tts nenhum -o previa.mp4
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    import imageio_ffmpeg

    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:  # pragma: no cover - fallback para ffmpeg do sistema
    FFMPEG = os.environ.get("FFMPEG", "ffmpeg")


# --------------------------------------------------------------------------
# Fontes
# --------------------------------------------------------------------------

CANDIDATOS_FONTE = {
    "bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
    "regular": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
}


def _achar_fonte(estilo: str) -> str:
    for caminho in CANDIDATOS_FONTE[estilo]:
        if Path(caminho).exists():
            return caminho
    raise SystemExit(
        f"Nenhuma fonte '{estilo}' encontrada. Instale as fontes DejaVu ou Liberation."
    )


def fonte(estilo: str, tamanho: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_achar_fonte(estilo), tamanho)


# --------------------------------------------------------------------------
# Modelo do roteiro
# --------------------------------------------------------------------------


@dataclass
class Marca:
    nome: str = "Igreja"
    site: str = ""
    fundo: str = "#0B2545"
    fundo2: str = "#134074"
    destaque: str = "#F4A261"
    texto: str = "#FFFFFF"
    texto_suave: str = "#C9D6E5"
    logo: str | None = None


@dataclass
class Cena:
    id: str
    layout: str = "topicos"
    titulo: str = ""
    subtitulo: str = ""
    topicos: list[str] = field(default_factory=list)
    imagem: str | None = None
    narracao: str = ""
    rodape: str = ""


@dataclass
class Roteiro:
    titulo: str
    voz: str
    velocidade: str
    largura: int
    altura: int
    fps: int
    marca: Marca
    cenas: list[Cena]

    @classmethod
    def carregar(cls, caminho: Path) -> "Roteiro":
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        marca = Marca(**dados.get("marca", {}))
        cenas = [Cena(**c) for c in dados["cenas"]]
        if not cenas:
            raise SystemExit("O roteiro nao contem nenhuma cena.")
        res = dados.get("resolucao", [1920, 1080])
        return cls(
            titulo=dados.get("titulo", "Apresentacao"),
            voz=dados.get("voz", "pt-BR-AntonioNeural"),
            velocidade=dados.get("velocidade", "+0%"),
            largura=int(res[0]),
            altura=int(res[1]),
            fps=int(dados.get("fps", 30)),
            marca=marca,
            cenas=cenas,
        )


# --------------------------------------------------------------------------
# Desenho dos slides
# --------------------------------------------------------------------------


def _hex_rgb(cor: str) -> tuple[int, int, int]:
    cor = cor.lstrip("#")
    return tuple(int(cor[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _gradiente(largura: int, altura: int, topo: str, base: str) -> Image.Image:
    """Gradiente vertical suave, desenhado pequeno e ampliado (mais rapido)."""
    c1, c2 = _hex_rgb(topo), _hex_rgb(base)
    faixa = Image.new("RGB", (1, altura))
    px = faixa.load()
    for y in range(altura):
        t = y / max(altura - 1, 1)
        px[0, y] = tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))  # type: ignore[assignment]
    return faixa.resize((largura, altura), Image.BILINEAR)


def _quebrar(texto: str, fnt: ImageFont.FreeTypeFont, largura_max: int) -> list[str]:
    """Quebra o texto respeitando a largura em pixels."""
    palavras = texto.split()
    linhas: list[str] = []
    atual = ""
    for palavra in palavras:
        teste = f"{atual} {palavra}".strip()
        if fnt.getlength(teste) <= largura_max or not atual:
            atual = teste
        else:
            linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    return linhas


def _cantos_arredondados(img: Image.Image, raio: int) -> Image.Image:
    mascara = Image.new("L", img.size, 0)
    ImageDraw.Draw(mascara).rounded_rectangle([0, 0, *img.size], radius=raio, fill=255)
    saida = img.convert("RGBA")
    saida.putalpha(mascara)
    return saida


def _colar_captura(
    base: Image.Image, caminho: Path, caixa: tuple[int, int, int, int], raio: int = 18
) -> None:
    """Encaixa a captura de tela dentro da caixa preservando a proporcao."""
    shot = Image.open(caminho).convert("RGB")
    cx, cy, cw, ch = caixa
    escala = min(cw / shot.width, ch / shot.height)
    nova = (max(int(shot.width * escala), 1), max(int(shot.height * escala), 1))
    shot = shot.resize(nova, Image.LANCZOS)
    shot = _cantos_arredondados(shot, raio)

    px = cx + (cw - shot.width) // 2
    py = cy + (ch - shot.height) // 2

    sombra = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(sombra).rounded_rectangle(
        [px + 6, py + 10, px + shot.width + 6, py + shot.height + 10],
        radius=raio,
        fill=(0, 0, 0, 130),
    )
    sombra = sombra.filter(ImageFilter.GaussianBlur(18))
    base.alpha_composite(sombra)
    base.alpha_composite(shot, (px, py))


def desenhar_slide(cena: Cena, r: Roteiro, raiz: Path, destino: Path) -> None:
    L, A = r.largura, r.altura
    m = r.marca
    base = _gradiente(L, A, m.fundo2, m.fundo).convert("RGBA")
    d = ImageDraw.Draw(base)

    margem = int(L * 0.07)
    dest_rgb = _hex_rgb(m.destaque)

    # Barra de acento no topo
    d.rectangle([0, 0, L, 8], fill=dest_rgb)

    imagem = None
    if cena.imagem:
        candidato = (raiz / cena.imagem).resolve()
        if candidato.exists():
            imagem = candidato
        else:
            print(f"  aviso: imagem nao encontrada, ignorando: {cena.imagem}")

    if cena.layout == "capa":
        f_tit = fonte("bold", int(A * 0.075))
        f_sub = fonte("regular", int(A * 0.033))
        linhas = _quebrar(cena.titulo, f_tit, L - 2 * margem)
        alt_tit = len(linhas) * int(f_tit.size * 1.18)
        y = (A - alt_tit) // 2 - int(A * 0.06)
        for linha in linhas:
            d.text((margem, y), linha, font=f_tit, fill=_hex_rgb(m.texto))
            y += int(f_tit.size * 1.18)
        d.rectangle([margem, y + 18, margem + int(L * 0.10), y + 26], fill=dest_rgb)
        if cena.subtitulo:
            y += 60
            for linha in _quebrar(cena.subtitulo, f_sub, L - 2 * margem):
                d.text((margem, y), linha, font=f_sub, fill=_hex_rgb(m.texto_suave))
                y += int(f_sub.size * 1.35)

    elif cena.layout == "captura" and imagem:
        f_tit = fonte("bold", int(A * 0.048))
        y = margem
        for linha in _quebrar(cena.titulo, f_tit, L - 2 * margem):
            d.text((margem, y), linha, font=f_tit, fill=_hex_rgb(m.texto))
            y += int(f_tit.size * 1.2)
        topo = y + 24
        _colar_captura(base, imagem, (margem, topo, L - 2 * margem, A - topo - margem))

    else:  # "topicos" (com ou sem captura ao lado)
        f_tit = fonte("bold", int(A * 0.050))
        f_top = fonte("regular", int(A * 0.030))
        col = int(L * 0.46) if imagem else L - 2 * margem

        y = margem
        for linha in _quebrar(cena.titulo, f_tit, col):
            d.text((margem, y), linha, font=f_tit, fill=_hex_rgb(m.texto))
            y += int(f_tit.size * 1.2)
        d.rectangle([margem, y + 14, margem + int(L * 0.07), y + 21], fill=dest_rgb)
        y += 60

        for topico in cena.topicos:
            linhas = _quebrar(topico, f_top, col - 46)
            d.ellipse(
                [margem + 4, y + f_top.size * 0.38, margem + 18, y + f_top.size * 0.38 + 14],
                fill=dest_rgb,
            )
            for i, linha in enumerate(linhas):
                d.text((margem + 46, y), linha, font=f_top, fill=_hex_rgb(m.texto))
                y += int(f_top.size * 1.32)
            y += int(f_top.size * 0.45)

        if imagem:
            cx = margem + col + int(L * 0.04)
            _colar_captura(base, imagem, (cx, margem, L - cx - margem, A - 2 * margem))

    # Rodape
    rodape = cena.rodape or m.site
    if rodape:
        f_rod = fonte("regular", int(A * 0.021))
        d.text(
            (margem, A - margem // 2 - f_rod.size),
            rodape,
            font=f_rod,
            fill=_hex_rgb(m.texto_suave),
        )

    base.convert("RGB").save(destino, "PNG")


# --------------------------------------------------------------------------
# Narracao
# --------------------------------------------------------------------------


def _patch_ssl_edge_tts() -> None:
    """Permite usar um CA bundle proprio (proxies corporativos)."""
    ca = os.environ.get("EDGE_TTS_CA") or os.environ.get("SSL_CERT_FILE")
    if not ca or not Path(ca).exists():
        return
    import ssl

    import edge_tts.communicate as ec

    ec._SSL_CTX = ssl.create_default_context(cafile=ca)


async def _sintetizar(texto: str, voz: str, velocidade: str, destino: Path) -> None:
    import edge_tts

    com = edge_tts.Communicate(texto, voz, rate=velocidade)
    await com.save(str(destino))


def narrar(cena: Cena, r: Roteiro, destino: Path, modo: str) -> float:
    """Gera o audio da cena e devolve a duracao em segundos."""
    texto = cena.narracao.strip()

    if modo == "nenhum" or not texto:
        # Previa: silencio proporcional ao tempo de leitura (~2,6 palavras/s).
        palavras = len(texto.split())
        segundos = max(3.0, palavras / 2.6 + 1.0)
        _rodar(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", f"anullsrc=r=24000:cl=mono:d={segundos:.2f}",
                "-c:a", "libmp3lame", "-q:a", "9", str(destino),
            ]
        )
        return segundos

    _patch_ssl_edge_tts()
    asyncio.run(_sintetizar(texto, r.voz, r.velocidade, destino))
    if not destino.exists() or destino.stat().st_size == 0:
        raise SystemExit(
            f"Falha ao gerar narracao da cena '{cena.id}'. "
            "Verifique a conexao com a internet (edge-tts usa WebSocket)."
        )
    return duracao_audio(destino)


def duracao_audio(caminho: Path) -> float:
    saida = subprocess.run(
        [FFMPEG, "-i", str(caminho), "-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    ultimo = None
    for m in re.finditer(r"time=(\d+):(\d+):(\d+\.?\d*)", saida):
        ultimo = m
    if not ultimo:
        raise SystemExit(f"Nao foi possivel medir a duracao de {caminho}")
    h, mi, s = ultimo.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


# --------------------------------------------------------------------------
# Montagem
# --------------------------------------------------------------------------


def _rodar(cmd: list[str]) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stderr[-3000:])
        raise SystemExit(f"ffmpeg falhou: {' '.join(cmd[:6])} ...")


def montar_segmento(
    png: Path, audio: Path, dur: float, r: Roteiro, destino: Path, pausa: float
) -> None:
    total = dur + pausa
    fade = 0.4
    vf = (
        f"fps={r.fps},format=yuv420p,"
        f"fade=t=in:st=0:d={fade},fade=t=out:st={max(total - fade, 0):.3f}:d={fade}"
    )
    _rodar(
        [
            FFMPEG, "-y",
            "-loop", "1", "-t", f"{total:.3f}", "-i", str(png),
            "-i", str(audio),
            "-af", f"apad=pad_dur={pausa + 0.05:.2f},atrim=0:{total:.3f},aformat=sample_rates=48000:channel_layouts=stereo",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-tune", "stillimage",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", f"{total:.3f}",
            str(destino),
        ]
    )


def escrever_srt(cenas: list[Cena], duracoes: list[float], destino: Path) -> None:
    def ts(seg: float) -> str:
        h, resto = divmod(seg, 3600)
        m, s = divmod(resto, 60)
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)):03d}"

    linhas: list[str] = []
    t = 0.0
    n = 1
    for cena, dur in zip(cenas, duracoes):
        texto = cena.narracao.strip()
        if not texto:
            t += dur
            continue
        # Divide a narracao em blocos legiveis, proporcionais ao audio.
        blocos = [b.strip() for b in re.split(r"(?<=[.!?])\s+", texto) if b.strip()]
        total_chars = sum(len(b) for b in blocos) or 1
        inicio = t
        for bloco in blocos:
            fatia = dur * len(bloco) / total_chars
            for parte in textwrap.wrap(bloco, 84) or [bloco]:
                sub = fatia * len(parte) / max(len(bloco), 1)
                linhas.append(
                    f"{n}\n{ts(inicio)} --> {ts(inicio + sub)}\n{parte}\n"
                )
                inicio += sub
                n += 1
        t += dur
    destino.write_text("\n".join(linhas), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Gera o video narrado da apresentacao.")
    ap.add_argument("roteiro", type=Path)
    ap.add_argument("-o", "--saida", type=Path, default=Path("apresentacao.mp4"))
    ap.add_argument(
        "--tts",
        choices=["edge", "nenhum"],
        default="edge",
        help="'edge' gera a narracao real; 'nenhum' gera uma previa silenciosa.",
    )
    ap.add_argument(
        "--pausa",
        type=float,
        default=0.9,
        help="Segundos de respiro no fim de cada cena (padrao: 0.9).",
    )
    ap.add_argument("--manter-temp", action="store_true")
    ap.add_argument(
        "--somente-slides",
        action="store_true",
        help="So renderiza os PNGs dos slides, sem audio nem video.",
    )
    args = ap.parse_args()

    r = Roteiro.carregar(args.roteiro)
    raiz = args.roteiro.resolve().parent
    args.saida.parent.mkdir(parents=True, exist_ok=True)

    tmp = Path(tempfile.mkdtemp(prefix="apresentacao_"))
    slides_dir = raiz / "slides" if args.somente_slides else tmp
    slides_dir.mkdir(parents=True, exist_ok=True)

    try:
        print(f"Roteiro: {r.titulo}  ({len(r.cenas)} cenas, voz {r.voz})")
        segmentos: list[Path] = []
        duracoes: list[float] = []

        for i, cena in enumerate(r.cenas, 1):
            print(f"[{i}/{len(r.cenas)}] {cena.id} — {cena.titulo[:60]}")
            png = slides_dir / f"cena_{i:02d}.png"
            desenhar_slide(cena, r, raiz, png)
            if args.somente_slides:
                continue

            mp3 = tmp / f"cena_{i:02d}.mp3"
            dur = narrar(cena, r, mp3, args.tts)
            seg = tmp / f"seg_{i:02d}.mp4"
            montar_segmento(png, mp3, dur, r, seg, args.pausa)
            segmentos.append(seg)
            duracoes.append(dur + args.pausa)
            print(f"      narracao {dur:5.1f}s")

        if args.somente_slides:
            print(f"\nSlides gerados em: {slides_dir}")
            return

        lista = tmp / "lista.txt"
        lista.write_text(
            "\n".join(f"file '{s}'" for s in segmentos) + "\n", encoding="utf-8"
        )
        _rodar(
            [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(lista),
             "-c", "copy", str(args.saida)]
        )

        srt = args.saida.with_suffix(".srt")
        escrever_srt(r.cenas, duracoes, srt)

        total = sum(duracoes)
        tam = args.saida.stat().st_size / 1e6
        print(f"\nPronto: {args.saida}  ({total/60:.1f} min, {tam:.1f} MB)")
        print(f"Legendas: {srt}")
    finally:
        if args.manter_temp:
            print(f"Temporarios em: {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
