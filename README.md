# GitHub App Hub

Catálogo vivo de aplicações publicadas em repositórios do GitHub.

O hub se alimenta sozinho: um coletor consulta a API do GitHub em ciclos
periódicos (tópicos, organizações, usuários ou buscas livres), persiste cada
repositório encontrado e acompanha a evolução em estrelas, forks e linguagens.

## Duas formas de rodar

| Modo | Como | Link |
|---|---|---|
| **Backend vivo** | Flask + SQLite + coletor em background | `python3 app.py` → porta 8000 |
| **Site estático** | exporta o catálogo para HTML/JSON | `python3 build_static.py` → `docs/` |

O site estático é o que vai para o **GitHub Pages**: o repositório hospeda o
catálogo em `https://<usuário>.github.io/<repo>/`, com HTTPS, sem servidor e
instalável como app (PWA).

### Atualização automática

O workflow `.github/workflows/pages.yml` roda **a cada 30 minutos** e refaz
tudo sozinho:

1. restaura o banco SQLite do cache (o acervo cresce entre execuções);
2. coleta de novo na API do GitHub (catálogo + compilado de IA);
3. reconstrói o site estático em `docs/`;
4. compila o APK Android e publica em `docs/downloads/app-hub.apk`;
5. commita e republica no GitHub Pages.

Ao clicar no título de qualquer aplicativo (no Catálogo ou no Compilado de IA),
o usuário é redirecionado para a **página dedicada da aplicação**, contendo a
explicação sobre o programa, o **último release** (versão, data e notas de
lançamento) e o botão para baixar o **APK daquele aplicativo**.

### Botão "Baixar APK" (APK do próprio programa)

Quando o programa publica um instalador Android nas releases do GitHub, o card
da listagem exibe um selo discreto **APK** e a página do programa mostra um
quadro destacado com o botão **⬇ Baixar APK** daquele programa — o Android então
abre o instalador dele (pode pedir permissão para instalar de fonte desconhecida,
como em qualquer APK fora da Play Store). O filtro **Só com APK**, junto aos
filtros do catálogo, mostra apenas os instaláveis.

Como o APK é descoberto: a cada ciclo o coletor consulta as 5 releases mais
recentes de um lote de repositórios (orçamento `HUB_APK_REFRESH` por ciclo,
1 requisição de cota "core" por repo; nunca verificados primeiro, depois os
mais antigos, com re-checagem após `HUB_APK_RECHECK_DAYS` dias). Rascunhos são
ignorados; uma release estável com APK vence uma prerelease mais nova, e APK
de prerelease só é usado se nenhuma estável da janela tiver APK. Havendo
vários APKs, vence o mais universal: `universal`/`noarch` primeiro, depois
`arm64-v8a`, depois o sem marca de arquitetura, `armeabi-v7a`, `x86_64` e
`x86` por último; builds `debug`/`unsigned` são evitados. Versão e tamanho
aparecem na dica do botão. A página de IA segue a mesma regra
(`HUB_AI_APK_REFRESH` por execução do `ai_ingest.py`).

## Compilado de IA (LLMs × Modelos de IA)

Página dedicada em `/ia/` (site estático: `.../gh-app-hub/ia/`), alimentada por `ai_ingest.py`
e publicada pelo workflow do GitHub Pages a cada 2 horas.

- **LLMs** — Texto & Chat, Código, Multimodal / VLM, Pequenos (SLM)
- **Modelos de IA** — Imagem & Difusão, Visão Computacional, Áudio & Voz, Vídeo, Embeddings, Aprendizado por Reforço

Fontes: curadoria de repos oficiais (pinados, buscados via `/repos`) + 33 queries na API de busca
com orçamento por execução e rotação round-robin (`ai_state.json` guarda o estado acumulado).
API JSON: `/api/ai` (Flask) ou `docs/data/ai.json` (estático).

## Como funciona

```
GitHub API ──▶ ingest.py (coletor em background, ciclo a cada N min)
                  │  search + persistência direta (sem 1 request por repo)
                  ▼
             data/hub.db (SQLite: apps, snapshots, languages, watch, events)
                  │
        ┌─────────┴─────────┐
        ▼                   ▼
   app.py (Flask)    build_static.py → docs/ (HTML + JSON estático)
```

- **Fontes (watches)** — o que o coletor consulta: `topic`, `query`, `org` ou `user`.
  Editáveis na própria página; cada ciclo rotaciona a fila para cobrir todas.
- **Cotas** — sem token, a API pública permite 10 buscas/min e 60 requisições/hora.
  O coletor gasta as buscas com orçamento (`HUB_SEARCH_BUDGET`, padrão 10) e só
  pede detalhes (languages/README) quando há quota de núcleo.
- **Snapshots** — cada leitura grava estrelas/forks/issues; a página de detalhe
  desenha o histórico.

## Rodar

```bash
pip install -r requirements.txt
PORT=8000 python3 app.py          # http://localhost:8000
```

Variáveis úteis:

| Variável | Padrão | Efeito |
|---|---|---|
| `GITHUB_TOKEN` | — | token pessoal (eleva cota: 5.000 req/h, 30 buscas/min) |
| `PORT` | `8000` | porta do servidor |
| `HUB_INTERVAL_MIN` | `10` | minutos entre ciclos |
| `HUB_SEARCH_BUDGET` | `10` | buscas por ciclo |
| `HUB_PER_PAGE` | `25` | repositórios por busca |
| `HUB_LANG_REFRESH` | `3` | detalhes de linguagem por ciclo |
| `HUB_APK_REFRESH` | `10` | repos verificados por ciclo em busca de APK nas releases |
| `HUB_APK_RECHECK_DAYS` | `7` | dias até re-verificar o APK de um repo |
| `HUB_AI_APK_REFRESH` | `10` | idem, no compilado de IA (`ai_ingest.py`) |
| `HUB_DB` | `data/hub.db` | caminho do SQLite |

## Gerar o site estático

```bash
python3 build_static.py --out docs
```

Saída:

```
docs/index.html                    catálogo (busca, ordenação, filtro de linguagem)
docs/app/<owner>/<repo>/index.html página de detalhe de cada aplicação
docs/data/apps.json                catálogo completo (consumido pelo front)
docs/data/apps/<owner>/<repo>.json detalhe por aplicação (snapshots, linguagens)
docs/data/stats.json               totais e data de geração
docs/downloads/app-hub.apk         aplicativo Android (compilado no CI)
```

### Publicar sem perder apps

O banco SQLite local pode estar defasado em relação ao que o CI já publicou.
Para reescrever o site publicado sem apagar nenhum aplicativo, use:

```bash
python3 publish_static.py           # reconstrói docs/ a partir de docs/data/
```

O script usa `docs/data/apps.json` e `docs/data/apps/<owner>/<repo>.json` como
fonte — que são os dados reais do site — e reescreve apenas as páginas
derivadas (index, `/ia`, detalhes, assets e `sw.js`).

## API (backend vivo)

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/apps?q=&language=&sort=stars\|updated\|new\|name&apk=1` | catálogo (`apk=1`: só com APK) |
| GET | `/api/apps/<owner>/<repo>` | detalhe + snapshots + linguagens |
| POST | `/api/apps` `{"full_name":"owner/repo"}` | adiciona manualmente |
| POST | `/api/apps/<owner>/<repo>/refresh` | atualiza do GitHub |
| DELETE | `/api/apps/<owner>/<repo>` | remove do hub |
| GET/POST | `/api/watch` · DELETE `/api/watch/<id>` | fontes |
| POST | `/api/sync` | roda um ciclo agora |
| GET | `/api/status` | estado do coletor + estatísticas |
| POST | `/api/interval` `{"minutes":30}` | intervalo entre ciclos |
| GET | `/api/events` | últimas atividades |

## PWA

Com HTTPS (GitHub Pages, Render, Fly, Cloudflare Tunnel), o botão **Instalar app**
aparece na barra superior. O service worker (`sw.js`) mantém o catálogo em cache
para uso offline. No iOS/Safari: Compartilhar → Adicionar à Tela de Início.

## Deploy

- **GitHub Pages** — `docs/` já está no repositório; ative Pages em
  Settings → Pages → Source: `main` / `docs`. O workflow publica sozinho.
- **Backend vivo** — veja `DEPLOY.md` (Render, Fly.io, Cloudflare Tunnel, VPS).

## Estrutura

```
app.py         Flask: páginas + API + thread do coletor
ingest.py      Ingestor: busca, orçamento, rotação, snapshots
github_api.py  cliente HTTP da API do GitHub (rate limit, normalização)
db.py          SQLite: apps, languages, snapshots, watch, events, settings
build_static.py  exporta o catálogo para um site estático em docs/
publish_static.py  reconstrói docs/ a partir dos dados já publicados
static_site.js   front-end do site estático (busca, ordenação, gráfico, PWA)
templates/     base, index, app, missing
static/        style.css, app.js, manifest.json, sw.js, ícones
data/hub.db    banco (gerado)
```
