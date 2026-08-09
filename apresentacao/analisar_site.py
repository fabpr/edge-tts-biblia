#!/usr/bin/env python3
"""Inventaria um site estatico local (ex.: dropbox/sites/igrejawww).

Percorre os arquivos HTML da pasta e extrai o que interessa para escrever o
roteiro da apresentacao: paginas, titulos, menus, secoes, formularios e
integracoes externas (YouTube, mapas, WhatsApp, PIX, doacoes...).

Uso:
    python3 analisar_site.py ~/Dropbox/sites/igrejawww -o analise
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

IGNORAR = {"node_modules", ".git", "vendor", "dist", "build", ".cache"}

INTEGRACOES = {
    "YouTube": r"youtube\.com|youtu\.be|ytimg",
    "Vimeo": r"vimeo\.com",
    "Facebook": r"facebook\.com|fb\.me",
    "Instagram": r"instagram\.com",
    "WhatsApp": r"wa\.me|whatsapp",
    "Google Maps": r"google\.com/maps|maps\.google|maps\.googleapis",
    "Google Forms": r"docs\.google\.com/forms",
    "Google Analytics": r"googletagmanager|google-analytics|gtag\(",
    "PIX / doacoes": r"\bpix\b|doa[cç][aã]o|dizimo|d[ií]zimo|oferta",
    "Spotify": r"spotify\.com",
    "Calendario": r"calendar\.google|fullcalendar|\.ics\b",
    "Bootstrap": r"bootstrap(\.min)?\.(css|js)",
    "jQuery": r"jquery(\.min)?\.js",
}


class Extrator(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.titulo = ""
        self.descricao = ""
        self.links: list[tuple[str, str]] = []
        self.titulos: list[tuple[str, str]] = []
        self.formularios: list[dict] = []
        self.imagens: list[str] = []
        self.iframes: list[str] = []
        self._pilha: list[str] = []
        self._buf: list[str] = []
        self._campos: list[str] = []
        self._em_form = False

    # -- helpers ---------------------------------------------------------
    def _texto(self) -> str:
        return re.sub(r"\s+", " ", "".join(self._buf)).strip()

    def handle_starttag(self, tag: str, attrs_lista) -> None:
        attrs = dict(attrs_lista)
        if tag in {"title", "h1", "h2", "h3", "a"}:
            self._pilha.append(tag)
            self._buf = []
            if tag == "a":
                self._href = attrs.get("href", "")
        elif tag == "meta" and attrs.get("name", "").lower() == "description":
            self.descricao = attrs.get("content", "").strip()
        elif tag == "img":
            if attrs.get("src"):
                self.imagens.append(attrs["src"])
        elif tag == "iframe":
            if attrs.get("src"):
                self.iframes.append(attrs["src"])
        elif tag == "form":
            self._em_form = True
            self._campos = []
            self._acao = attrs.get("action", "")
        elif tag in {"input", "select", "textarea"} and self._em_form:
            nome = attrs.get("name") or attrs.get("placeholder") or attrs.get("type") or tag
            if attrs.get("type") not in {"hidden", "submit", "button"}:
                self._campos.append(nome)

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._em_form:
            self.formularios.append({"acao": self._acao, "campos": self._campos})
            self._em_form = False
        if not self._pilha or self._pilha[-1] != tag:
            return
        self._pilha.pop()
        texto = self._texto()
        self._buf = []
        if not texto:
            return
        if tag == "title":
            self.titulo = texto
        elif tag in {"h1", "h2", "h3"}:
            self.titulos.append((tag, texto))
        elif tag == "a":
            self.links.append((texto, getattr(self, "_href", "")))

    def handle_data(self, data: str) -> None:
        if self._pilha:
            self._buf.append(data)


def analisar_arquivo(caminho: Path, raiz: Path) -> dict:
    bruto = caminho.read_text(encoding="utf-8", errors="replace")
    ex = Extrator()
    try:
        ex.feed(bruto)
    except Exception as e:  # HTML muito quebrado
        print(f"  aviso: erro ao interpretar {caminho.name}: {e}")

    integracoes = sorted(
        nome for nome, padrao in INTEGRACOES.items()
        if re.search(padrao, bruto, re.IGNORECASE)
    )

    internos = [
        (t, h) for t, h in ex.links
        if h and not h.startswith(("http", "mailto:", "tel:", "#", "javascript:"))
    ]
    externos = sorted({h for _, h in ex.links if h.startswith("http")})

    return {
        "arquivo": str(caminho.relative_to(raiz)),
        "titulo": ex.titulo,
        "descricao": ex.descricao,
        "titulos": [{"nivel": n, "texto": t} for n, t in ex.titulos[:40]],
        "links_internos": [{"texto": t, "href": h} for t, h in internos[:60]],
        "links_externos": externos[:40],
        "formularios": ex.formularios,
        "iframes": ex.iframes[:20],
        "qtd_imagens": len(ex.imagens),
        "integracoes": integracoes,
        "tamanho_kb": round(caminho.stat().st_size / 1024, 1),
    }


def gerar_markdown(analise: dict) -> str:
    linhas = [
        f"# Inventario do site — {analise['raiz']}",
        "",
        f"- Paginas HTML: **{len(analise['paginas'])}**",
        f"- Integracoes detectadas: {', '.join(analise['integracoes_globais']) or 'nenhuma'}",
        "",
        "## Paginas",
        "",
    ]
    for p in analise["paginas"]:
        linhas.append(f"### `{p['arquivo']}` — {p['titulo'] or '(sem <title>)'}")
        if p["descricao"]:
            linhas.append(f"> {p['descricao']}")
        linhas.append("")
        if p["titulos"]:
            linhas.append("**Secoes:**")
            for h in p["titulos"][:15]:
                recuo = "  " * (int(h["nivel"][1]) - 1)
                linhas.append(f"{recuo}- {h['texto']}")
            linhas.append("")
        if p["links_internos"]:
            linhas.append("**Links internos (menu e navegacao):**")
            vistos: set[str] = set()
            for l in p["links_internos"]:
                chave = f"{l['texto']}|{l['href']}"
                if chave in vistos:
                    continue
                vistos.add(chave)
                linhas.append(f"- {l['texto'] or '(sem texto)'} -> `{l['href']}`")
            linhas.append("")
        if p["formularios"]:
            linhas.append("**Formularios:**")
            for f in p["formularios"]:
                linhas.append(f"- acao `{f['acao'] or '(sem action)'}` — campos: {', '.join(f['campos']) or '(nenhum)'}")
            linhas.append("")
        if p["integracoes"]:
            linhas.append(f"**Integracoes:** {', '.join(p['integracoes'])}")
            linhas.append("")
        if p["iframes"]:
            linhas.append("**Conteudo incorporado:**")
            for src in p["iframes"]:
                linhas.append(f"- `{src}`")
            linhas.append("")
    return "\n".join(linhas)


def main() -> None:
    ap = argparse.ArgumentParser(description="Inventaria um site estatico local.")
    ap.add_argument("pasta", type=Path, help="Raiz do site (ex.: .../sites/igrejawww)")
    ap.add_argument("-o", "--saida", type=Path, default=Path("analise"),
                    help="Prefixo dos arquivos de saida (.json e .md)")
    args = ap.parse_args()

    raiz = args.pasta.expanduser().resolve()
    if not raiz.is_dir():
        raise SystemExit(f"Pasta nao encontrada: {raiz}")

    arquivos = sorted(
        p for p in raiz.rglob("*")
        if p.suffix.lower() in {".html", ".htm"}
        and not any(parte in IGNORAR for parte in p.parts)
    )
    if not arquivos:
        raise SystemExit(f"Nenhum arquivo .html encontrado em {raiz}")

    print(f"Analisando {len(arquivos)} pagina(s) em {raiz}\n")
    paginas = []
    for arq in arquivos:
        print(f"- {arq.relative_to(raiz)}")
        paginas.append(analisar_arquivo(arq, raiz))

    contagem: Counter[str] = Counter()
    for p in paginas:
        contagem.update(p["integracoes"])

    analise = {
        "raiz": str(raiz),
        "paginas": paginas,
        "integracoes_globais": sorted(contagem),
    }

    json_out = args.saida.with_suffix(".json")
    md_out = args.saida.with_suffix(".md")
    json_out.write_text(json.dumps(analise, ensure_ascii=False, indent=2), encoding="utf-8")
    md_out.write_text(gerar_markdown(analise), encoding="utf-8")

    print(f"\nInventario salvo em:\n  {json_out}\n  {md_out}")
    print("\nUse o relatorio .md para escrever/ajustar o roteiro.json.")


if __name__ == "__main__":
    main()
