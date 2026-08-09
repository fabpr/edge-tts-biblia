# Apresentação em vídeo narrado — site da igreja

Pipeline para produzir um vídeo narrado (MP4 + legendas SRT) que apresenta o
site **www.adesperanca.com.br** aos membros da igreja.

A narração usa o **edge-tts** — a mesma engine já usada pelo `edge-tts-server`
deste repositório — e a montagem usa **ffmpeg**.

---

## Por que o roteiro vem com marcadores `<<...>>`

O conteúdo do site (`dropbox/sites/igrejawww`) **não faz parte deste
repositório**, e o domínio `www.adesperanca.com.br` está bloqueado pela
política de rede do ambiente remoto onde este código foi escrito. Por isso o
`roteiro.exemplo.json` traz a **estrutura e o arco narrativo prontos**, mas com
marcadores no lugar das funcionalidades concretas — em vez de descrições
inventadas, que soariam bem e estariam erradas.

O passo 1 abaixo preenche esses marcadores a partir do site real.

---

## Instalação

```bash
pip install -r requirements.txt
playwright install chromium      # só na primeira vez
```

## Passo 1 — Inventariar o site

Lê a pasta local do site e gera um relatório com páginas, menus, seções,
formulários e integrações (YouTube, WhatsApp, mapas, doações...).

```bash
python3 analisar_site.py ~/Dropbox/sites/igrejawww -o analise
```

Saída: `analise.json` (dados) e `analise.md` (relatório legível).
Use o `analise.md` para escrever o roteiro definitivo.

## Passo 2 — Capturar as telas

Do site publicado:

```bash
python3 capturar.py --base https://www.adesperanca.com.br \
    / /sobre /agenda /contato -o midia
```

Ou direto da pasta local, sem depender do site no ar:

```bash
python3 capturar.py --pasta ~/Dropbox/sites/igrejawww -o midia
```

Acrescente `--completa` para capturar a página inteira com rolagem.

## Passo 3 — Escrever o roteiro

```bash
cp roteiro.exemplo.json roteiro.json
```

Edite o `roteiro.json` substituindo **todos** os marcadores `<<...>>` pelo
conteúdo real levantado no passo 1, e apontando cada `imagem` para um arquivo
gerado no passo 2.

Cada cena aceita:

| campo | efeito |
|---|---|
| `layout` | `capa`, `topicos` ou `captura` |
| `titulo` / `subtitulo` | textos do slide |
| `topicos` | lista de bullets (layout `topicos`) |
| `imagem` | captura de tela ao lado (`topicos`) ou em destaque (`captura`) |
| `narracao` | texto falado — **escreva com acentuação correta** |
| `rodape` | sobrescreve o rodapé padrão |

Dicas de narração:

- Escreva como se estivesse falando com um membro, não lendo um manual.
- Acentos e pontuação guiam a prosódia do TTS; vírgulas viram pausas.
- Endereços saem melhor soletrados: `w w w ponto adesperança ponto com ponto br`.
- Vozes pt-BR disponíveis: `pt-BR-AntonioNeural` (masculina),
  `pt-BR-FranciscaNeural`, `pt-BR-ThalitaNeural` (femininas).
- Ajuste o ritmo com `"velocidade": "-10%"` se a leitura ficar corrida.

## Passo 4 — Prévia rápida (sem narração)

Valida tempo, textos e imagens em segundos, sem usar a rede:

```bash
python3 gerar_video.py roteiro.json --tts nenhum -o previa.mp4
```

Só os slides, para revisar como imagens:

```bash
python3 gerar_video.py roteiro.json --somente-slides
```

## Passo 5 — Gerar o vídeo final

```bash
python3 gerar_video.py roteiro.json -o apresentacao.mp4
```

Gera `apresentacao.mp4` (1920×1080, H.264/AAC) e `apresentacao.srt` com as
legendas sincronizadas — importante para quem assiste sem som no celular.

---

## Requisitos de rede

O `edge-tts` fala com o serviço da Microsoft por **WebSocket**
(`wss://speech.platform.bing.com`). Proxies corporativos costumam bloquear o
upgrade de WebSocket ou interceptar o TLS:

- **Erro de certificado**: aponte o CA do proxy com
  `export EDGE_TTS_CA=/caminho/ca-bundle.crt`.
- **Erro 403 no handshake**: o proxy não permite WebSocket. Rode o passo 5 em
  uma rede sem esse bloqueio — os passos 1 a 4 funcionam offline.

## Publicação

O MP4 gerado sobe direto para YouTube ou WhatsApp. Ao publicar no YouTube,
envie também o `.srt` como faixa de legendas.
