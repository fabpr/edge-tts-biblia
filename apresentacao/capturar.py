#!/usr/bin/env python3
"""Captura telas das paginas do site para ilustrar os slides.

Funciona tanto com o site publicado quanto com a pasta local.

Exemplos:
    python3 capturar.py --base https://www.adesperanca.com.br \
        / /sobre /agenda /contato -o midia

    python3 capturar.py --pasta ~/Dropbox/sites/igrejawww -o midia

Requer:  pip install playwright  &&  playwright install chromium
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

IGNORAR = {"node_modules", ".git", "vendor", "dist", "build", ".cache"}


def apelido(rotulo: str) -> str:
    """Nome de arquivo legivel a partir do rotulo da pagina."""
    nome = re.sub(r"\.html?$", "", rotulo, flags=re.IGNORECASE)
    nome = re.sub(r"[^a-zA-Z0-9]+", "-", nome).strip("-").lower()
    return (nome or "home")[:60]


def nomes_unicos(rotulos: list[str]) -> list[str]:
    """Garante que duas paginas nunca gravem no mesmo arquivo."""
    saida: list[str] = []
    usados: dict[str, int] = {}
    for rotulo in rotulos:
        base = apelido(rotulo)
        usados[base] = usados.get(base, 0) + 1
        saida.append(base if usados[base] == 1 else f"{base}-{usados[base]}")
    return saida


def main() -> None:
    ap = argparse.ArgumentParser(description="Captura telas das paginas do site.")
    ap.add_argument("caminhos", nargs="*", default=[],
                    help="Caminhos relativos a --base (ex.: / /sobre /agenda)")
    ap.add_argument("--base", help="URL base do site publicado")
    ap.add_argument("--pasta", type=Path, help="Pasta local do site (usa file://)")
    ap.add_argument("-o", "--saida", type=Path, default=Path("midia"))
    ap.add_argument("--largura", type=int, default=1600)
    ap.add_argument("--altura", type=int, default=1000)
    ap.add_argument("--completa", action="store_true",
                    help="Captura a pagina inteira (rolagem) em vez de so a dobra.")
    ap.add_argument("--espera", type=int, default=2500,
                    help="Milissegundos de espera apos carregar (padrao: 2500).")
    args = ap.parse_args()

    if not args.base and not args.pasta:
        raise SystemExit("Informe --base (site publicado) ou --pasta (site local).")

    alvos: list[str] = []
    rotulos: list[str] = []
    if args.pasta:
        raiz = args.pasta.expanduser().resolve()
        if not raiz.is_dir():
            raise SystemExit(f"Pasta nao encontrada: {raiz}")
        html = sorted(
            p for p in raiz.rglob("*")
            if p.suffix.lower() in {".html", ".htm"}
            and not any(parte in IGNORAR for parte in p.parts)
        )
        if not html:
            raise SystemExit(f"Nenhum .html encontrado em {raiz}")
        alvos = [p.as_uri() for p in html]
        rotulos = [str(p.relative_to(raiz)) for p in html]
    else:
        caminhos = args.caminhos or ["/"]
        alvos = [urljoin(args.base.rstrip("/") + "/", c.lstrip("/")) for c in caminhos]
        rotulos = [c.strip("/") or "home" for c in caminhos]

    args.saida.mkdir(parents=True, exist_ok=True)
    executavel = None
    pasta_browsers = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if pasta_browsers and Path(pasta_browsers, "chromium").exists():
        executavel = str(Path(pasta_browsers, "chromium"))

    print(f"Capturando {len(alvos)} pagina(s) em {args.saida}/\n")
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(executable_path=executavel)
        pagina = navegador.new_page(
            viewport={"width": args.largura, "height": args.altura},
            device_scale_factor=2,
        )
        for alvo, nome in zip(alvos, nomes_unicos(rotulos)):
            destino = args.saida / f"{nome}.png"
            try:
                pagina.goto(alvo, wait_until="networkidle", timeout=45000)
            except Exception:
                # networkidle nem sempre acontece (chats, videos); segue mesmo assim
                pass
            pagina.wait_for_timeout(args.espera)
            pagina.screenshot(path=str(destino), full_page=args.completa)
            print(f"- {alvo}\n  -> {destino}")
        navegador.close()

    print("\nPronto. Use estes arquivos no campo 'imagem' das cenas do roteiro.")


if __name__ == "__main__":
    main()
