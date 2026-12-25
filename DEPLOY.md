# Deploy permanente — GitHub App Hub

O app é um único processo Python (Flask + SQLite). Qualquer host que rode Python serve.
Escolha **uma** das opções abaixo; todas geram um link HTTPS fixo e instalável como app.

## Opção 1 — Render.com (mais fácil, grátis)

1. Crie uma conta em https://render.com (login com GitHub).
2. Suba este projeto num repositório seu no GitHub:
   ```bash
   cd /workspace/gh-hub
   git init && git add -A && git commit -m "GitHub App Hub"
   gh repo create gh-app-hub --public --source=. --push
   ```
3. No Render: **New → Blueprint** → selecione o repositório. O `render.yaml` já configura
   tudo (build, start, disco de 1 GB em `/var/data`, porta).
4. Adicione o segredo `GITHUB_TOKEN` (opcional, mas recomendado: eleva a cota da API de
   60 para 5.000 req/h e de 10 para 30 buscas/min).
5. Deploy. Seu link fixo será algo como `https://gh-app-hub.onrender.com`.

> Observação: o plano free do Render hiberna após ~15 min sem acesso; a primeira visita
> depois disso demora ~30 s para acordar. Para ficar sempre ativo, use o plano pago ou o Fly.io.

## Opção 2 — Fly.io (Docker, sempre ativo, grátis até certo uso)

```bash
curl -L https://fly.io/install.sh | sh
fly auth signup          # ou: fly auth login
cd /workspace/gh-hub
fly launch --no-deploy   # aceite o fly.toml existente
fly volumes create hub_data --size 1 --region iad
fly secrets set GITHUB_TOKEN=seu_token   # opcional
fly deploy
```
Link fixo: `https://gh-app-hub.fly.dev`.

## Opção 3 — Cloudflare Tunnel nomeado (grátis, link fixo no seu domínio)

Se você tem um domínio no Cloudflare (ou quer usar um subdomínio de um domínio seu):

```bash
cloudflared tunnel login
cloudflared tunnel create gh-hub
cloudflared tunnel route dns gh-hub hub.seudominio.com
cloudflared tunnel run --url http://localhost:8000 gh-hub
```
Para rodar 24/7, instale como serviço (`cloudflared service install`) numa máquina
sempre ligada (VPS, Raspberry Pi, PC em casa).

## Opção 4 — Servidor próprio / VPS

```bash
pip install -r requirements.txt gunicorn
HUB_DB=/var/lib/gh-hub/hub.db GITHUB_TOKEN=... \
  gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 8 wsgi:app
```
Coloque atrás de nginx/Caddy com HTTPS (Let's Encrypt). O `wsgi.py` inicializa o banco
e sobe o coletor automaticamente.

## Variáveis de ambiente

| Variável | Padrão | Efeito |
|---|---|---|
| `PORT` | `8000` | porta HTTP |
| `HUB_DB` | `data/hub.db` | caminho do SQLite (use um volume persistente!) |
| `GITHUB_TOKEN` | — | token pessoal; eleva muito a cota da API |
| `HUB_INTERVAL_MIN` | `10` | minutos entre ciclos do coletor |
| `HUB_SEARCH_BUDGET` | `10` | buscas por ciclo |
| `HUB_PER_PAGE` | `25` | repositórios por busca |
| `HUB_APK_REFRESH` | `10` | repos verificados por ciclo em busca de APK nas releases |
| `HUB_APK_RECHECK_DAYS` | `7` | dias até re-verificar o APK de um repo |

## PWA

Com HTTPS (qualquer opção acima), o botão **Instalar app** aparece na barra superior
e o app pode ser instalado no desktop, Android e iOS (Safari → Compartilhar → Adicionar
à Tela de Início). O service worker (`/sw.js`) dá cache offline do catálogo.
