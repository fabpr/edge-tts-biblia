#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Linka referências bíblicas em PDF usando PyMuPDF.
Uso:
  python tools/linkar_pdf_referencias.py entrada.pdf saida.pdf --trecho-url https://www.fabiano.med.br/biblia/trecho.php
"""
import argparse
import re
import sys
from urllib.parse import urlencode
import fitz  # PyMuPDF

BOOKS = r"""
(?:
G[eê]n(?:esis)?|Gn|[ÊE]x(?:odo)?|Ex|Lv|Lev(?:[íi]tico)?|Nm|N[uú]m(?:eros)?|Dt|Deut(?:eron[oô]mio)?|
Js|Josu[eé]|Jz|Ju[ií]zes|Rt|Rute|1\s*Sm|2\s*Sm|1\s*Samuel|2\s*Samuel|1\s*Rs|2\s*Rs|1\s*Reis|2\s*Reis|
1\s*Cr|2\s*Cr|1\s*Cr[oô]nicas|2\s*Cr[oô]nicas|Ed|Esdras|Ne|Neemias|Et|Ester|J[oó]|Sl|Salmos?|Pv|Prov[eé]rbios|Ec|Eclesiastes|Ct|Cantares|C[aâ]ntico(?:s)?|
Is|Isa[ií]as|Jr|Jeremias|Lm|Lamenta[cç][oõ]es|Ez|Ezequiel|Dn|Daniel|Os|Oseias|Jl|Joel|Am|Am[oó]s|Ob|Obadias|Jn|Jonas|Mq|Miqueias|Na|Naum|Hc|Habacuque|Sf|Sofonias|Ag|Ageu|Zc|Zacarias|Ml|Malaquias|
Mt|Mateus|Mc|Marcos|Lc|Lucas|Jo|Jo[aã]o|At|Atos|Rm|Romanos|1\s*Co|2\s*Co|1\s*Cor[ií]ntios|2\s*Cor[ií]ntios|Gl|G[aá]latas|Ef|Ef[eé]sios|Fp|Filipenses|Cl|Colossenses|1\s*Ts|2\s*Ts|1\s*Tessalonicenses|2\s*Tessalonicenses|1\s*Tm|2\s*Tm|1\s*Tim[oó]teo|2\s*Tim[oó]teo|Tt|Tito|Fm|Filemom|Hb|Hebreus|Tg|Tiago|1\s*Pe|2\s*Pe|1\s*Pedro|2\s*Pedro|1\s*Jo|2\s*Jo|3\s*Jo|1\s*Jo[aã]o|2\s*Jo[aã]o|3\s*Jo[aã]o|Jd|Judas|Ap|Apocalipse
)
""".replace("\n", "")

REF_RE = re.compile(
    rf"\b{BOOKS}\s+\d{{1,3}}(?:[.:]\d{{1,3}}(?:\s*[-–—]\s*\d{{1,3}})?(?:\s*,\s*\d{{1,3}}(?:\s*[-–—]\s*\d{{1,3}})?)*)?\b",
    re.IGNORECASE | re.UNICODE,
)


def normalize_ref(ref: str) -> str:
    ref = re.sub(r"\s+", " ", ref.strip())
    ref = ref.replace("–", "-").replace("—", "-")
    return ref


def link_pdf(input_pdf: str, output_pdf: str, trecho_url: str) -> int:
    doc = fitz.open(input_pdf)
    total = 0
    for page in doc:
        text = page.get_text("text") or ""
        refs = []
        seen = set()
        for m in REF_RE.finditer(text):
            ref = normalize_ref(m.group(0))
            key = ref.lower()
            if key not in seen:
                refs.append(ref)
                seen.add(key)
        for ref in refs:
            # O search_for encontra as caixas do texto visível no PDF. Não altera o layout.
            rects = page.search_for(ref)
            if not rects and ":" in ref:
                rects = page.search_for(ref.replace(":", "."))
            if not rects and "." in ref:
                rects = page.search_for(ref.replace(".", ":"))
            url = trecho_url + "?" + urlencode({"ref": ref})
            for rect in rects:
                page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": url})
                total += 1
    doc.save(output_pdf, garbage=4, deflate=True)
    doc.close()
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input_pdf")
    ap.add_argument("output_pdf")
    ap.add_argument("--trecho-url", required=True)
    args = ap.parse_args()
    total = link_pdf(args.input_pdf, args.output_pdf, args.trecho_url)
    print(f"links_criados={total}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
