# backup-proof

[English version](README.md) | [Страница проекта](https://websanya.github.io/backup-proof/ru/)

[![CI](https://github.com/websanya/backup-proof/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/websanya/backup-proof/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/websanya/backup-proof)](https://github.com/websanya/backup-proof/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](pyproject.toml)

Небольшая Python-утилита, которая проверяет бэкапы Restic по последнему снимку, ищет внутри обязательные файлы и находит локальные конфиги, измененные уже после создания снимка.

Код выхода `0` от `restic backup` означает только то, что команда завершилась. Он не доказывает, что конкретный дамп базы попал внутрь снимка, что таймер отработал по расписанию и что никто не правил `/etc/app/config.yaml` через три часа после ночного запуска. `backup-proof` проверяет все три условия и отдает структурированный JSON, метрики для Prometheus textfile collector и опциональный пинг в Healthchecks.

## Что проверяет утилита

1. Свежесть снимка. Вызывает `restic snapshots --json` (с фильтрами `host` и `tags`, если они заданы), берет самый свежий снимок по метке времени и возвращает `stale` при превышении `max_age_seconds` (по умолчанию `108000`, 30 часов) или `no_snapshot`, если снимков нет.
2. Расхождение с локальным маркером (опционально). Если указан `last_ok_file`, сравнивает время изменения файла со временем снимка и возвращает `stale`, если маркер пропал или разошелся больше чем на `max_skew_seconds` (по умолчанию `300`).
3. Наличие обязательных файлов внутри снимка. Вызывает `restic ls --json <snapshot_id> -- <paths...>` и убеждается, что каждый путь из `required_paths` присутствует именно как обычный файл (`type == "file"`). Если файла нет или вместо него каталог, выставляется статус `missing_paths`.
4. Изменение локальных конфигов после снимка. Проверяет `mtime` каждого пути из `watch_mtime_paths` и переводит статус в `config_newer`, если файл обновился позже последнего снимка.

При одновременном срабатывании нескольких условий приоритет статусов такой: `error`, `no_snapshot`, `stale`, `missing_paths`, `config_newer`, `ok`. Диагностические поля (`missing_paths`, `config_newer_paths`, `age_seconds`, `snapshot_id`) при этом заполняются целиком, чтобы сразу видеть всю картину.

## Чего утилита не делает

- `backup-proof` не запускает сами бэкапы, не чистит репозиторий и не заменяет `restic check --read-data`. Целостность блоков репозитория нужно проверять отдельно.
- Утилита не расшифровывает и не восстанавливает содержимое файлов. Она доказывает именно наличие файла нужного пути в свежем снимке и отсутствие более свежих правок локально.
- Требуется Linux или macOS с Python 3.12+ и установленным `restic`. Сторонних runtime-зависимостей нет.

## Установка

Установка из релизного wheel в отдельное виртуальное окружение:

```bash
python3 -m venv /opt/backup-proof/venv
/opt/backup-proof/venv/bin/pip install backup-proof-0.1.0-py3-none-any.whl
```

Для локальной разработки:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
make check
```

## Конфигурация

Скопируйте [`backup-proof.example.toml`](backup-proof.example.toml) в `/etc/backup-proof/config.toml`:

```toml
restic_bin = "restic"
restic_args = ["--no-lock"]
host = "app-server-01"
tags = ["nightly"]
max_age_seconds = 108000
last_ok_file = "/var/lib/backup-job/last-ok"
max_skew_seconds = 300
timeout_seconds = 120

required_paths = [
  "/etc/app/config.yaml",
  "/var/backups/postgres/latest.sql.gz",
]

watch_mtime_paths = [
  "/etc/app/config.yaml",
  "/etc/systemd/system/app.service",
]
```

Переменные `RESTIC_REPOSITORY`, `RESTIC_PASSWORD_FILE` и ключи хранилища держите в отдельном `EnvironmentFile` с правами `0600`, а не в TOML-конфиге.

## Запуск

Вывод JSON в stdout:

```bash
backup-proof --config /etc/backup-proof/config.toml --format json
```

Одновременная запись JSON (для Zabbix или своих сборщиков) и файла метрик Prometheus для `node_exporter`:

```bash
backup-proof \
  --config /etc/backup-proof/config.toml \
  --format json \
  --output /var/lib/backup-proof/status.json \
  --textfile /var/lib/node_exporter/textfile_collector/backup_proof.prom
```

Основные флаги:

- `--format json|prom` задает формат вывода в stdout или `--output` (по умолчанию `json`).
- `--compact` выводит JSON в одну строку.
- `--output <path>` атомарно записывает результат с правами `0644`.
- `--textfile <path>` атомарно записывает метрики Prometheus независимо от `--format`.
- `--healthchecks-url <url>` переопределяет адрес пинга из конфига; `--no-notify` отключает отправку пинга.

Коды возврата:

- `0` при успешной проверке (`ok == true`)
- `1` при любом сбое проверки (`stale`, `missing_paths`, `config_newer`, `no_snapshot`, `error`)
- `2` при ошибке конфигурации или аргументов CLI

## Интеграция с systemd

Готовые юниты лежат в [`systemd/backup-proof.service`](systemd/backup-proof.service) и [`systemd/backup-proof.timer`](systemd/backup-proof.timer). Сервис запускается от непривилегированного пользователя с `ProtectSystem=strict`, `PrivateTmp=yes` и правом записи только в `/var/lib/backup-proof` и `/var/lib/node_exporter/textfile_collector`.

---

[Поддержать разработку backup-proof на Boosty](https://boosty.to/websanya)

## Лицензия

MIT, см. [LICENSE](LICENSE).
