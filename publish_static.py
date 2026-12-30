"""Reconstrói o site publicado (docs/) a partir dos dados que já estão em docs/.

O banco SQLite local pode estar defasado em relação ao que o CI publicou
(438 apps aqui vs 803 no site). Este script usa `docs/data/apps.json` e
`docs/data/apps/<owner>/<repo>.json` como fonte — que são os dados reais do
site — e reescreve apenas as páginas derivadas (index, /ia, detalhes, assets,
sw.js). Nenhum app é perdido.

Uso:
    python3 publish_static.py            # reconstrói docs/ in-place
    python3 publish_static.py --out DIR  # reconstrói para outra pasta
"""
import argparse
import json
import os
import shutil

import build_static as bs

BASE = os.path.dirname(os.path.abspath(__file__))


def load_catalogue(docs):
    with open(os.path.join(docs, "data", "apps.json"), encoding="utf-8") as f:
        items = json.load(f).get("items", [])
    with open(os.path.join(docs, "data", "stats.json"), encoding="utf-8") as f:
        stats = json.load(f)
    return items, stats


def rebuild(out):
    out = os.path.abspath(out)
    docs = out
    items, stats = load_catalogue(docs)
    if not items:
        raise SystemExit("data/apps.json vazio — nada para publicar")

    # 1) detalhes: reescreve só as páginas que já existem, a partir do JSON de cada app
    n_detail = 0
    growth_map = {}
    for a in items:
        full = a["full_name"]
        jp = os.path.join(docs, "data", "apps", f"{full}.json")
        page = os.path.join(docs, "app", full, "index.html")
        if not os.path.isfile(jp):
            continue
        with open(jp, encoding="utf-8") as f:
            detail = json.load(f)
        detail.pop("status", None)
        sg = bs.compute_star_growth(detail.get("snapshots") or [])
        if sg > 0:
            growth_map[full] = sg
            a["sg"] = sg
        # dados antigos podem não ter os campos de APK/release no JSON de detalhe:
        # completa a partir do item do catálogo, sem quebrar a reconstrução
        for k in ("apk_url", "apk_name", "apk_size", "apk_version", "apk_checked_at",
                  "release_tag", "release_name", "release_body", "release_date",
                  "release_url", "release_prerelease", "release_assets", "android_stores"):
            if not detail.get(k) and a.get(k):
                detail[k] = a[k]
        os.makedirs(os.path.dirname(page), exist_ok=True)
        bs.build_detail(docs, detail)
        n_detail += 1

    # 2) índice compacto (3G/4G/5G) + listagem + assets + IA + feed + pré-render
    bs.build_compact_index(docs, items, growth_map=growth_map)
    bs.build_index(docs, stats, items)
    bs.build_assets(docs)
    bs.build_ai(docs, apk_map={a["full_name"]: a for a in items if a.get("apk_url") or a.get("release_tag")})
    bs.build_feed(docs, items, generated_at=stats.get("generated_at"))
    bs.build_collections(docs, items)
    bs.build_downloads_page(docs)
    bs.build_courses_page(docs)
    bs.build_legal_pages(docs)
    n_urls = bs.build_seo_files(docs, items)
    bs.prerender(docs)
    open(os.path.join(docs, ".nojekyll"), "w").close()

    print(f"publish_static: {len(items)} apps, {n_detail} páginas de detalhe, "
          f"{n_urls} URLs no sitemap, páginas legais, IA e assets atualizados em {docs}")
    return docs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(BASE, "docs"))
    args = ap.parse_args()
    rebuild(args.out)


if __name__ == "__main__":
    main()
