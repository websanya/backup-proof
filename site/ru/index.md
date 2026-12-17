# backup-proof

Python 3.12+ CLI без сторонних зависимостей для проверки свежести снимков Restic, наличия обязательных файлов внутри снимка и дрейфа локальных конфигов.

- Страница проекта: https://websanya.github.io/backup-proof/ru/
- Репозиторий: https://github.com/websanya/backup-proof
- Версия: 0.1.0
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
