#!/usr/bin/env python3
"""Generate and verify static SEO/GEO pages for backup-proof."""

from __future__ import annotations

import argparse
import html
import json
import pathlib
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"

BASE_URL = "https://websanya.github.io/backup-proof"
HUB_URL = "https://websanya.github.io/"
REPO_URL = "https://github.com/websanya/backup-proof"
RELEASE_URL = f"{REPO_URL}/releases"
VERSION = "0.1.0"
LASTMOD = "2026-12-18"

CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "style-src 'self'; "
    "script-src 'self'; "
    "font-src 'self'; "
    "base-uri 'self'; "
    "form-action 'none';"
)

PERSON_LD: dict[str, Any] = {
    "@type": "Person",
    "@id": "https://websanya.ru/#author",
    "name": "Alexander Goncharov",
    "alternateName": "websanya",
    "url": "https://websanya.ru",
    "sameAs": [
        "https://github.com/websanya",
        "https://websanya.github.io/",
        "https://t.me/websanya_echo",
    ],
}


def _json_ld(data: dict[str, Any]) -> str:
    raw = json.dumps(data, ensure_ascii=False, indent=2)
    return raw.replace("</", "<\\/")


def _render_page(lang: str) -> str:
    is_ru = lang == "ru"
    prefix = "../" if is_ru else ""
    canonical = f"{BASE_URL}/ru/" if is_ru else f"{BASE_URL}/"
    alt_href = f"{prefix}index.html" if is_ru else "ru/"
    alt_label = "EN" if is_ru else "RU"
    og_image = f"{BASE_URL}/og-image-ru.png" if is_ru else f"{BASE_URL}/og-image.png"
    og_locale = "ru_RU" if is_ru else "en_US"
    og_alt = "en_US" if is_ru else "ru_RU"

    if is_ru:
        title = "backup-proof · Проверка снимков Restic, обязательных файлов и дрейфа конфигов"
        desc = (
            "Python CLI без сторонних зависимостей для проверки свежести снимков Restic, "
            "наличия обязательных файлов внутри снимка и правок локальных конфигов. "
            "Отдает JSON, метрики Prometheus и пинги Healthchecks."
        )
        skip_text = "Перейти к содержимому"
        hub_label = "Все проекты"
        theme_labels = ("Тема: авто", "Тема: светлая", "Тема: темная")
        eyebrow = f"Python 3.12+ · Stdlib only · v{VERSION}"
        h1 = "Доказательство того, что Restic-бэкап действительно актуален"
        lead = (
            "Код выхода 0 от restic backup говорит только о завершении процесса. "
            "backup-proof проверяет свежесть снимка, наличие нужных файлов внутри него "
            "и отсутствие локальных правок, сделанных уже после снимка."
        )
        cta_repo = "Открыть на GitHub"
        cta_release = "Релизы и SHA256"
        meta_items = (
            "0 сторонних зависимостей",
            "JSON + Prometheus textfile",
            "Healthchecks без редиректов",
            "Лицензия MIT",
        )
        sec_checks = "Что именно проверяется"
        checks = (
            (
                "stale / no_snapshot",
                "Свежесть снимка",
                "Вызывает restic snapshots --json с фильтрами host и tags, выбирает самый "
                "свежий снимок по метке времени и сверяет его с max_age_seconds (по умолчанию 30 ч).",
            ),
            (
                "last_ok_skew",
                "Сверка с локальным маркером",
                "Если задан last_ok_file, сравнивает mtime файла с меткой снимка "
                "в окне max_skew_seconds, чтобы поймать расхождение между таймером и репозиторием.",
            ),
            (
                "missing_paths",
                "Файлы внутри снимка",
                "Выполняет restic ls --json и убеждается, что каждый путь из required_paths "
                "присутствует в снимке именно как обычный файл, а не пропал и не подменен каталогом.",
            ),
            (
                "config_newer",
                "Дрейф локальных конфигов",
                "Сравнивает mtime локальных файлов из watch_mtime_paths со временем снимка. "
                "Если конфиг поправили после ночного бэкапа, проверка сразу поднимет флаг.",
            ),
        )
        sec_quick = "Быстрый старт"
        copy_lbl = "Копировать"
        copied_lbl = "Скопировано"
        code_install_title = "Установка и запуск в один проход (JSON + Prometheus textfile)"
        code_install = (
            "python3 -m venv /opt/backup-proof/venv\n"
            "/opt/backup-proof/venv/bin/pip install backup-proof-0.1.0-py3-none-any.whl\n\n"
            "/opt/backup-proof/venv/bin/backup-proof \\\n"
            "  --config /etc/backup-proof/config.toml \\\n"
            "  --format json \\\n"
            "  --output /var/lib/backup-proof/status.json \\\n"
            "  --textfile /var/lib/node_exporter/textfile_collector/backup_proof.prom"
        )
        code_cfg_title = "/etc/backup-proof/config.toml"
        code_cfg = (
            'restic_bin = "restic"\n'
            'restic_args = ["--no-lock"]\n'
            'host = "app-server-01"\n'
            'tags = ["nightly"]\n'
            "max_age_seconds = 108000\n"
            'last_ok_file = "/var/lib/backup-job/last-ok"\n'
            "max_skew_seconds = 300\n\n"
            "required_paths = [\n"
            '  "/etc/app/config.yaml",\n'
            '  "/var/backups/postgres/latest.sql.gz",\n'
            "]\n\n"
            "watch_mtime_paths = [\n"
            '  "/etc/app/config.yaml",\n'
            '  "/etc/systemd/system/app.service",\n'
            "]"
        )
        sec_exit = "Статусы и коды выхода"
        th_status = "Статус"
        th_code = "Код выхода"
        th_meaning = "Когда срабатывает"
        rows = (
            ("ok", "0", "Снимок свежий, все required_paths на месте, локальные конфиги не новее снимка."),
            ("config_newer", "1", "Один или несколько файлов из watch_mtime_paths изменялись после снимка."),
            ("missing_paths", "1", "Часть путей из required_paths отсутствует в снимке или не является файлом."),
            ("stale", "1", "Снимок старше max_age_seconds или last_ok_file разошелся больше max_skew_seconds."),
            ("no_snapshot", "1", "В репозитории нет ни одного снимка, подходящего под фильтры host/tags."),
            ("error", "1 / 2", "Ошибка запуска restic или недоступный локальный файл (код 2 при невалидном конфиге)."),
        )
        sec_faq = "Частые вопросы"
        faqs = (
            (
                "Заменяет ли backup-proof команду restic check --read-data?",
                "Нет. backup-proof доказывает свежесть снимка, присутствие обязательных файлов "
                "и отсутствие более свежих правок локальных конфигов. Целостность блоков репозитория "
                "по-прежнему проверяет периодический restic check.",
            ),
            (
                "Куда класть RESTIC_REPOSITORY и пароль репозитория?",
                "В отдельный EnvironmentFile с правами 0600 для systemd или через LoadCredential. "
                "В TOML-конфиг пароли и ключи хранилища не добавляются.",
            ),
            (
                "Можно ли отдавать метрики одновременно в Zabbix и Prometheus?",
                "Да. Флаг --output записывает JSON для Zabbix или своих агентов, а --textfile "
                "в тот же запуск атомарно обновляет .prom файл для node_exporter.",
            ),
        )
        footer_note = "Автор: Александр Гончаров (websanya). Лицензия MIT."
        footer_links = (
            (HUB_URL, "Хаб проектов"),
            (REPO_URL, "GitHub"),
            (f"{BASE_URL}/ru/index.md", "Markdown"),
            (f"{BASE_URL}/llms.txt", "llms.txt"),
        )
    else:
        title = "backup-proof · Verify Restic snapshots, required files, and config drift"
        desc = (
            "Zero-dependency Python 3.12+ CLI that verifies Restic snapshot freshness, "
            "checks required files inside the snapshot, and flags local config drift. "
            "Outputs JSON, Prometheus textfile metrics, and Healthchecks pings."
        )
        skip_text = "Skip to content"
        hub_label = "All projects"
        theme_labels = ("Theme: auto", "Theme: light", "Theme: dark")
        eyebrow = f"Python 3.12+ · Stdlib only · v{VERSION}"
        h1 = "Proof that your Restic backup actually holds what matters"
        lead = (
            "Exit code 0 from restic backup only means the command finished. "
            "backup-proof checks snapshot freshness, confirms required files exist inside the snapshot, "
            "and flags local configs modified after that snapshot was taken."
        )
        cta_repo = "View on GitHub"
        cta_release = "Releases & SHA256"
        meta_items = (
            "Zero runtime deps",
            "JSON + Prometheus textfile",
            "No-redirect Healthchecks",
            "MIT License",
        )
        sec_checks = "What it verifies"
        checks = (
            (
                "stale / no_snapshot",
                "Snapshot freshness",
                "Queries restic snapshots --json with optional host and tag filters, selects "
                "the newest snapshot by timestamp, and checks it against max_age_seconds (default 30h).",
            ),
            (
                "last_ok_skew",
                "Local marker alignment",
                "When last_ok_file is set, compares its mtime with the snapshot timestamp "
                "within max_skew_seconds so timer failures and repo drift surface immediately.",
            ),
            (
                "missing_paths",
                "Required files in snapshot",
                "Runs restic ls --json and verifies every path in required_paths exists "
                "as a regular file inside the snapshot, not missing and not replaced by a directory.",
            ),
            (
                "config_newer",
                "Local config drift",
                "Checks local mtime for every path in watch_mtime_paths against the snapshot "
                "timestamp and flags edits made after the last backup completed.",
            ),
        )
        sec_quick = "Quick start"
        copy_lbl = "Copy"
        copied_lbl = "Copied"
        code_install_title = "Install and write JSON + Prometheus textfile in one pass"
        code_install = (
            "python3 -m venv /opt/backup-proof/venv\n"
            "/opt/backup-proof/venv/bin/pip install backup-proof-0.1.0-py3-none-any.whl\n\n"
            "/opt/backup-proof/venv/bin/backup-proof \\\n"
            "  --config /etc/backup-proof/config.toml \\\n"
            "  --format json \\\n"
            "  --output /var/lib/backup-proof/status.json \\\n"
            "  --textfile /var/lib/node_exporter/textfile_collector/backup_proof.prom"
        )
        code_cfg_title = "/etc/backup-proof/config.toml"
        code_cfg = (
            'restic_bin = "restic"\n'
            'restic_args = ["--no-lock"]\n'
            'host = "app-server-01"\n'
            'tags = ["nightly"]\n'
            "max_age_seconds = 108000\n"
            'last_ok_file = "/var/lib/backup-job/last-ok"\n'
            "max_skew_seconds = 300\n\n"
            "required_paths = [\n"
            '  "/etc/app/config.yaml",\n'
            '  "/var/backups/postgres/latest.sql.gz",\n'
            "]\n\n"
            "watch_mtime_paths = [\n"
            '  "/etc/app/config.yaml",\n'
            '  "/etc/systemd/system/app.service",\n'
            "]"
        )
        sec_exit = "Statuses and exit codes"
        th_status = "Status"
        th_code = "Exit code"
        th_meaning = "Condition"
        rows = (
            ("ok", "0", "Snapshot is fresh, all required_paths exist as files, and no watched config is newer."),
            ("config_newer", "1", "One or more paths in watch_mtime_paths were modified after the snapshot."),
            ("missing_paths", "1", "One or more required_paths are absent from the snapshot or not regular files."),
            ("stale", "1", "Snapshot age exceeds max_age_seconds or last_ok_file skew exceeds max_skew_seconds."),
            ("no_snapshot", "1", "Repository returned no snapshots matching the configured host and tags."),
            ("error", "1 / 2", "Restic invocation or local stat failed (exit 2 for invalid TOML or CLI arguments)."),
        )
        sec_faq = "FAQ"
        faqs = (
            (
                "Does backup-proof replace restic check --read-data?",
                "No. backup-proof verifies snapshot recency, required file presence, and local "
                "config drift. Keep periodic restic check runs for repository pack integrity.",
            ),
            (
                "Where should RESTIC_REPOSITORY and repository passwords live?",
                "Keep them in a root-readable systemd EnvironmentFile (0600) or LoadCredential. "
                "The TOML config holds only paths, thresholds, and non-secret options.",
            ),
            (
                "Can I feed both Zabbix and Prometheus from a single run?",
                "Yes. Pass --output for structured JSON (Zabbix or custom agents) and --textfile "
                "for an atomic .prom file consumed by node_exporter.",
            ),
        )
        footer_note = "Built by Alexander Goncharov (websanya). MIT License."
        footer_links = (
            (HUB_URL, "Project hub"),
            (REPO_URL, "GitHub"),
            (f"{BASE_URL}/index.md", "Markdown"),
            (f"{BASE_URL}/llms.txt", "llms.txt"),
        )

    ld_graph: dict[str, Any] = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "SoftwareApplication",
                "name": "backup-proof",
                "applicationCategory": "DeveloperApplication",
                "operatingSystem": "Linux, macOS",
                "softwareVersion": VERSION,
                "license": "https://opensource.org/licenses/MIT",
                "url": canonical,
                "codeRepository": REPO_URL,
                "description": desc,
                "author": {"@id": "https://websanya.ru/#author"},
                "inLanguage": lang,
            },
            PERSON_LD,
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "websanya OSS", "item": HUB_URL},
                    {"@type": "ListItem", "position": 2, "name": "backup-proof", "item": canonical},
                ],
            },
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q,
                        "acceptedAnswer": {"@type": "Answer", "text": a},
                    }
                    for q, a in faqs
                ],
            },
        ],
    }

    checks_html = "\n".join(
        f"""        <article class="card">
          <span class="status-tag">{html.escape(tag)}</span>
          <h3>{html.escape(heading)}</h3>
          <p>{html.escape(body)}</p>
        </article>"""
        for tag, heading, body in checks
    )

    rows_html = "\n".join(
        f"""            <tr>
              <td><code>{html.escape(st)}</code></td>
              <td><code>{html.escape(code)}</code></td>
              <td>{html.escape(meaning)}</td>
            </tr>"""
        for st, code, meaning in rows
    )

    faq_html = "\n".join(
        f"""        <details class="faq">
          <summary>{html.escape(q)}</summary>
          <p>{html.escape(a)}</p>
        </details>"""
        for q, a in faqs
    )

    meta_html = "\n".join(f"        <span>{html.escape(m)}</span>" for m in meta_items)
    footer_links_html = "\n".join(
        f'          <a href="{html.escape(href)}">{html.escape(label)}</a>' for href, label in footer_links
    )

    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="{CSP}">
  <meta name="referrer" content="no-referrer">
  <meta id="meta-theme-color" name="theme-color" content="#f4ede0">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(desc)}">
  <link rel="canonical" href="{canonical}">
  <link rel="alternate" hreflang="en" href="{BASE_URL}/">
  <link rel="alternate" hreflang="ru" href="{BASE_URL}/ru/">
  <link rel="alternate" hreflang="x-default" href="{BASE_URL}/">
  <link rel="icon" href="{prefix}favicon.svg" type="image/svg+xml">
  <link rel="icon" href="{prefix}favicon-48x48.png" sizes="48x48" type="image/png">
  <link rel="apple-touch-icon" href="{prefix}apple-touch-icon.png">
  <link rel="manifest" href="{prefix}site.webmanifest">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="backup-proof">
  <meta property="og:title" content="{html.escape(title)}">
  <meta property="og:description" content="{html.escape(desc)}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{og_image}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:locale" content="{og_locale}">
  <meta property="og:locale:alternate" content="{og_alt}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(title)}">
  <meta name="twitter:description" content="{html.escape(desc)}">
  <meta name="twitter:image" content="{og_image}">
  <script src="{prefix}theme-init.js"></script>
  <link rel="stylesheet" href="{prefix}styles.css">
  <script type="application/ld+json">
{_json_ld(ld_graph)}
  </script>
</head>
<body>
  <a class="skip-link" href="#main">{html.escape(skip_text)}</a>
  <header class="topbar">
    <div class="wrap topbar-inner">
      <a class="brand" href="{canonical}">
        <img class="brand-mark" src="{prefix}favicon.svg" alt="" width="28" height="28">
        <span>backup-proof</span>
      </a>
      <nav class="nav-controls" aria-label="Site navigation">
        <a class="pill-link" href="{HUB_URL}">{html.escape(hub_label)}</a>
        <a class="pill-link" href="{REPO_URL}">GitHub</a>
        <a class="pill-link" href="{alt_href}" hreflang="{alt_label.lower()}">{alt_label}</a>
        <button
          id="theme-toggle"
          class="theme-btn"
          type="button"
          data-label-system="{html.escape(theme_labels[0])}"
          data-label-light="{html.escape(theme_labels[1])}"
          data-label-dark="{html.escape(theme_labels[2])}"
        >{html.escape(theme_labels[0])}</button>
      </nav>
    </div>
  </header>

  <main id="main" class="wrap">
    <div class="hero">
      <p class="eyebrow">{html.escape(eyebrow)}</p>
      <h1>{html.escape(h1)}</h1>
      <p class="lead">{html.escape(lead)}</p>
      <div class="cta-row">
        <a class="btn btn-primary" href="{REPO_URL}">{html.escape(cta_repo)}</a>
        <a class="btn btn-secondary" href="{RELEASE_URL}">{html.escape(cta_release)}</a>
      </div>
      <div class="meta-strip">
{meta_html}
      </div>
    </div>

    <section aria-labelledby="sec-checks">
      <h2 id="sec-checks">{html.escape(sec_checks)}</h2>
      <div class="grid-2">
{checks_html}
      </div>
    </section>

    <section aria-labelledby="sec-quick">
      <h2 id="sec-quick">{html.escape(sec_quick)}</h2>
      <div class="code-card">
        <div class="code-head">
          <span>{html.escape(code_install_title)}</span>
          <button
            class="copy-btn"
            type="button"
            data-copy-target="code-install"
            data-copy-label="{html.escape(copy_lbl)}"
            data-copied-label="{html.escape(copied_lbl)}"
          >{html.escape(copy_lbl)}</button>
        </div>
        <pre><code id="code-install">{html.escape(code_install)}</code></pre>
      </div>
      <div class="code-card">
        <div class="code-head">
          <span>{html.escape(code_cfg_title)}</span>
          <button
            class="copy-btn"
            type="button"
            data-copy-target="code-cfg"
            data-copy-label="{html.escape(copy_lbl)}"
            data-copied-label="{html.escape(copied_lbl)}"
          >{html.escape(copy_lbl)}</button>
        </div>
        <pre><code id="code-cfg">{html.escape(code_cfg)}</code></pre>
      </div>
    </section>

    <section aria-labelledby="sec-exit">
      <h2 id="sec-exit">{html.escape(sec_exit)}</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{html.escape(th_status)}</th>
              <th>{html.escape(th_code)}</th>
              <th>{html.escape(th_meaning)}</th>
            </tr>
          </thead>
          <tbody>
{rows_html}
          </tbody>
        </table>
      </div>
    </section>

    <section aria-labelledby="sec-faq">
      <h2 id="sec-faq">{html.escape(sec_faq)}</h2>
      <div class="faq-list">
{faq_html}
      </div>
    </section>
  </main>

  <footer>
    <div class="wrap footer-inner">
      <span>{html.escape(footer_note)}</span>
      <div class="footer-links">
{footer_links_html}
      </div>
    </div>
  </footer>
  <script src="{prefix}app.js" defer></script>
</body>
</html>
"""


def _render_404() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="{CSP}">
  <meta name="robots" content="noindex, follow">
  <meta id="meta-theme-color" name="theme-color" content="#f4ede0">
  <title>404 · backup-proof</title>
  <link rel="icon" href="/backup-proof/favicon.svg" type="image/svg+xml">
  <script src="/backup-proof/theme-init.js"></script>
  <link rel="stylesheet" href="/backup-proof/styles.css">
</head>
<body>
  <main class="wrap hero">
    <p class="eyebrow">HTTP 404</p>
    <h1>Page not found</h1>
    <p class="lead">The requested path does not exist on this site.</p>
    <div class="cta-row">
      <a class="btn btn-primary" href="/backup-proof/">English home</a>
      <a class="btn btn-secondary" href="/backup-proof/ru/">Русская версия</a>
    </div>
  </main>
</body>
</html>
"""


def _render_llms_txt() -> str:
    return f"""# backup-proof

> Zero-dependency Python 3.12+ CLI that proves Restic backups are fresh, contain required files, and have no newer local config edits.

## Canonical pages

- English overview: {BASE_URL}/
- Russian overview: {BASE_URL}/ru/
- Markdown (EN): {BASE_URL}/index.md
- Markdown (RU): {BASE_URL}/ru/index.md
- Source repository: {REPO_URL}
- Project hub: {HUB_URL}

## Core checks

- Snapshot freshness against `max_age_seconds` via `restic snapshots --json`.
- Optional alignment with `last_ok_file` mtime within `max_skew_seconds`.
- Required regular-file presence inside the latest snapshot via `restic ls --json`.
- Local config drift check comparing `watch_mtime_paths` against snapshot time.

## Output formats

- Structured JSON (`--format json`, `--output`, `schema_version = 1`).
- Prometheus textfile exposition (`--format prom`, `--textfile`).
- Healthchecks ping (`--healthchecks-url`) with HTTP redirects disabled.
"""


def _render_index_md(lang: str) -> str:
    if lang == "ru":
        return f"""# backup-proof

Python 3.12+ CLI без сторонних зависимостей для проверки свежести снимков Restic, наличия обязательных файлов внутри снимка и дрейфа локальных конфигов.

- Страница проекта: {BASE_URL}/ru/
- Репозиторий: {REPO_URL}
- Версия: {VERSION}
- Лицензия: MIT

## Проверки

1. Свежесть снимка (`restic snapshots --json`, порог `max_age_seconds`).
2. Совпадение с локальным маркером `last_ok_file` в окне `max_skew_seconds`.
3. Присутствие всех `required_paths` как обычных файлов внутри снимка (`restic ls --json`).
4. Отсутствие локальных правок `watch_mtime_paths` новее снимка (`config_newer`).

## Вывод

- JSON (`--format json`, `--output`) для Zabbix и скриптов.
- Prometheus textfile (`--format prom`, `--textfile`) для `node_exporter`.
- Пинг Healthchecks (`--healthchecks-url`) без следования редиректам.
"""
    return f"""# backup-proof

Zero-dependency Python 3.12+ CLI that verifies Restic snapshot freshness, required files inside the snapshot, and local config drift.

- Project page: {BASE_URL}/
- Repository: {REPO_URL}
- Version: {VERSION}
- License: MIT

## Checks

1. Snapshot freshness (`restic snapshots --json`, threshold `max_age_seconds`).
2. Optional `last_ok_file` mtime alignment within `max_skew_seconds`.
3. Required regular-file presence inside the snapshot (`restic ls --json`).
4. Local `watch_mtime_paths` drift detection (`config_newer`).

## Outputs

- Structured JSON (`--format json`, `--output`) for Zabbix and custom scripts.
- Prometheus textfile metrics (`--format prom`, `--textfile`) for `node_exporter`.
- Healthchecks pings (`--healthchecks-url`) with HTTP redirects disabled.
"""


def _render_sitemap() -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
        xmlns:xhtml="http://www.w3.org/1999/xhtml">
  <url>
    <loc>{BASE_URL}/</loc>
    <lastmod>{LASTMOD}</lastmod>
    <xhtml:link rel="alternate" hreflang="en" href="{BASE_URL}/"/>
    <xhtml:link rel="alternate" hreflang="ru" href="{BASE_URL}/ru/"/>
    <xhtml:link rel="alternate" hreflang="x-default" href="{BASE_URL}/"/>
  </url>
  <url>
    <loc>{BASE_URL}/ru/</loc>
    <lastmod>{LASTMOD}</lastmod>
    <xhtml:link rel="alternate" hreflang="en" href="{BASE_URL}/"/>
    <xhtml:link rel="alternate" hreflang="ru" href="{BASE_URL}/ru/"/>
    <xhtml:link rel="alternate" hreflang="x-default" href="{BASE_URL}/"/>
  </url>
</urlset>
"""


def _render_robots() -> str:
    return f"""User-agent: *
Allow: /

Sitemap: {BASE_URL}/sitemap.xml
"""


def build_artifacts() -> dict[pathlib.Path, str]:
    return {
        SITE / "index.html": _render_page("en"),
        SITE / "ru" / "index.html": _render_page("ru"),
        SITE / "404.html": _render_404(),
        SITE / "llms.txt": _render_llms_txt(),
        SITE / "index.md": _render_index_md("en"),
        SITE / "ru" / "index.md": _render_index_md("ru"),
        SITE / "sitemap.xml": _render_sitemap(),
        SITE / "robots.txt": _render_robots(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or verify backup-proof static site files.")
    parser.add_argument("--check", action="store_true", help="Fail if generated files differ from disk.")
    args = parser.parse_args(argv)

    artifacts = build_artifacts()
    if args.check:
        mismatches: list[str] = []
        for path, expected in artifacts.items():
            if not path.exists() or path.read_text(encoding="utf-8") != expected:
                mismatches.append(str(path.relative_to(ROOT)))
        if mismatches:
            print("Site artifacts out of date:", ", ".join(mismatches), file=sys.stderr)
            return 1
        print(f"OK: {len(artifacts)} site artifacts match build-site.py")
        return 0

    for path, content in artifacts.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    print(f"Built {len(artifacts)} site artifacts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
