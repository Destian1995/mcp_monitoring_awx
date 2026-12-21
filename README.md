# MCP для мониторинга и AWX

Локальная связка Open WebUI, MCP и Qwen3.5-27B-Claude-4.6-Opus-Reasoning-Distilled для диагностики инфраструктуры, анализа Prometheus и запуска существующих AWX Job Templates. Модель и интерфейс размещаются внутри корпоративной сети.

```mermaid
flowchart LR
    U[Администратор] --> UI[Open WebUI]
    UI --> LLM[llama.cpp / Qwen 27B]
    UI --> MCP[MCP Streamable HTTP]
    MCP --> AWX[AWX REST API]
    MCP --> PROM[Prometheus HTTP API]
    AWX --> H[Управляемые серверы]
```

## Развёртывание без GPU

На сервере с 6 vCPU и 15 ГиБ RAM можно запустить Open WebUI и MCP и проверить их соединение. Для полноценной работы с Qwen 27B понадобится GPU-сервер или модернизация текущего. Профиль `gpu` по умолчанию выключен.

### Подготовка проекта на Linux

Требуются работающий Docker Engine и Python 3 для генерации локального секрета UI. Если Compose отсутствует, установочный скрипт автоматически установит официальный Compose v2.40.3 в пользовательский каталог `~/.docker/cli-plugins` с проверкой SHA-256. Для Docker 20.10 без Buildx используется штатный сборщик Docker. Для загрузки модели потребуется выделенное место на диске.

Основной сценарий установки через один скрипт:

```bash
git clone https://github.com/Destian1995/mcp_monitoring_awx.git
cd mcp_monitoring_awx
./deploy.sh
```

Скрипт создаёт `.env` и секрет WebUI, проверяет Docker, подготавливает контейнеры, запускает Open WebUI и MCP и проверяет готовность обоих сервисов. Для прямого доступа с внутреннего IPv4-адреса добавьте `--bind АДРЕС_СЕРВЕРА`. При отсутствии доступа к реестру предварительно загрузите образы и выполните `./deploy.sh --offline`. После оснащения сервера GPU и размещения модели используйте `./deploy.sh --gpu`.

Если GitHub Release недоступен на целевом сервере, перенесите официальный бинарный файл Compose v2.40.3 для архитектуры сервера из [релиза Docker Compose](https://github.com/docker/compose/releases/tag/v2.40.3) и передайте его локальный путь через `COMPOSE_PLUGIN_FILE`. Скрипт проверит контрольную сумму перед установкой. При уже доступном `docker compose` установка пропускается.

Сведения о развёртывании вручную приведены ниже для диагностики и подготовки образов в закрытом контуре.

```bash
cd mcp_monitoring_awx
docker version
docker compose version
bash scripts/init-env.sh
nano .env
```

Укажите реальные внутренние `AWX_URL`, `AWX_TOKEN`, `PROMETHEUS_URL` и, при необходимости, `PROMETHEUS_TOKEN`. В `.env` также создаётся секрет Open WebUI. Для HTTPS с корпоративным CA поместите публичный CA bundle в `certs/`, например `certs/corp-ca.pem`, с правами чтения для контейнера и укажите `TLS_CA_FILE=/certs/corp-ca.pem`. Проверка TLS включена.

### Подготовка образов

Если на целевом сервере разрешён доступ к реестру контейнеров и PyPI, загрузите и соберите образы непосредственно на нём:

```bash
docker pull ghcr.io/open-webui/open-webui:v0.14.3-slim
docker compose build mcp
```

Для закрытого контура подготовьте эти образы на согласованной Linux-машине с доступом к разрешённым источникам. Создайте архив образов и перенесите его в контур по принятому в организации каналу:

```bash
docker save -o mcp-ui-images.tar \
  ghcr.io/open-webui/open-webui:v0.14.3-slim \
  mcp-monitoring-awx:local
```

На целевой машине загрузите перенесённый архив:

```bash
docker load -i mcp-ui-images.tar
```

Compose использует только заранее загруженные образы (`pull_policy: never`).

### Запуск интерфейса и MCP

```bash
docker compose config --quiet
docker compose up -d webui mcp
docker compose ps
docker compose logs --tail=80 webui mcp
docker compose exec -T mcp python -m monitoring_mcp.check
```

По умолчанию интерфейс слушает `127.0.0.1:3000` на сервере. Настройте в PuTTY SSH-туннель через Connection → SSH → Tunnels: Source port `3000`, Destination `127.0.0.1:3000`, тип Local. После подключения откройте в своём браузере `http://127.0.0.1:3000`. При необходимости прямого доступа из внутренней сети задайте `WEBUI_BIND` равным адресу выделенного внутреннего интерфейса и используйте корпоративный HTTPS reverse proxy.

Создайте первый аккаунт администратора. После этого проверьте отключение регистрации новых пользователей в Settings → Authentication. Данные и чаты сохраняются в Docker volume `webui-data`.

В Settings → Integrations → Tools → Connectors уже задан MCP-сервер `Monitoring AWX` с адресом `http://mcp:8000/mcp`. При необходимости выберите MCP (Streamable HTTP), Auth `None`, Connection ID `monitoring_awx`, затем Verify Connection и Save. MCP-порт доступен только в сетях Compose.

Проверка внутренних API после заполнения `.env`:

```bash
docker compose exec -T mcp python -m monitoring_mcp.check --backends
```

Без доступной локальной модели UI и MCP работают, но генерация ответов и делегирование начнут работать после подключения LLM.

## Подключение Qwen 27B после выделения ресурсов

Пилотная конфигурация для одного активного пользователя — 8 vCPU, 32 ГБ RAM и 24 ГБ VRAM. Рекомендуемая конфигурация — 16 vCPU с AVX2, 64 ГБ RAM, 48 ГБ VRAM и 250 ГБ SSD/NVMe. Реальную скорость и доступную длину контекста необходимо проверить нагрузочным тестом.

1. Установите драйвер NVIDIA и NVIDIA Container Toolkit, проверьте `nvidia-smi` и доступ GPU из контейнера.
2. Загрузите на согласованной машине [GGUF Q4_K_M](https://huggingface.co/Jackrong/Qwen3.5-27B-Claude-4.6-Opus-Reasoning-Distilled-GGUF) и проверьте хеш файла. Разместите `Qwen3.5-27B.Q4_K_M.gguf` в `models/` на целевом сервере.
3. Предварительно загрузите `ghcr.io/ggml-org/llama.cpp:server-cuda`. Для закрытого контура перенесите его с согласованной машины через `docker save`/`docker load`. После проверки закрепите в `LLAMA_IMAGE` точный тег или digest проверенного образа.
4. Запустите GPU-профиль:

```bash
docker compose --profile gpu up -d llm webui mcp
docker compose logs --tail=100 llm
```

В Open WebUI должен появиться модельный алиас `qwen27b`. Если модель размещена на отдельном GPU-сервере в корпоративной сети, укажите его внутренний адрес с окончанием `/v1` в `LOCAL_MODEL_URL` перед первым запуском интерфейса. После первого запуска меняйте адрес в Settings → Connections (сохранённые настройки Open WebUI имеют приоритет над переменными окружения). Тип подключения — OpenAI-Compatible, то есть HTTP-интерфейс собственного llama.cpp.

Для пилота установлены контекст 16 384 токена и один слот генерации. Для нескольких одновременных запросов размер KV-кэша и `LLM_CTX_SIZE` подбираются с учётом количества `LLM_PARALLEL` и доступной VRAM.

## Делегирование и инструменты

В модели Open WebUI выберите Function Calling `Native` и включите Builtin Tools → Sub-agents. В обычном сохранённом чате активируйте Tools → Monitoring AWX. Включено делегирование через `delegate_task`, количество фоновых подагентов ограничено одним для пилотной конфигурации. При одном слоте генерации запросы к локальной модели обрабатываются последовательно.

Инструменты MCP:

| Инструмент | Действие |
|---|---|
| `awx_list_inventories`, `awx_list_hosts` | Поиск инвентарей и узлов |
| `awx_list_job_templates` | Поиск шаблонов диагностики и деплоя |
| `awx_list_jobs` | Поиск недавних заданий |
| `awx_job_status`, `awx_job_events` | Статус заданий и события для диагностики |
| `prometheus_query` | Выполнение PromQL |
| `prometheus_targets` | Состояние экспортеров |
| `awx_launch_job_template` | Запуск разрешённого шаблона AWX |

Для деплоя экспортера создайте или проверьте соответствующие Job Templates в AWX, их inventories и credentials. Включите Prompt on launch для поля Limit. Укажите ID этих шаблонов в `AWX_ALLOWED_TEMPLATE_IDS` и установите `AWX_LAUNCH_ENABLED=true` в `.env`, затем примените настройки:

```bash
docker compose up -d --force-recreate mcp
docker compose exec -T mcp python -m monitoring_mcp.check
```

Перед запуском MCP проверяет разрешённый ID шаблона и явный хост или группу inventory. AWX выполняет задание асинхронно. Модель может запросить итоговый статус задания и проверить метрики экспортера после его завершения. Доступ AWX выдаётся через соответствующие роли и токен сервисной учётной записи.

Примеры заданий в чате:

- «Проверь доступность экспортеров и перечисли неработающие цели».
- «Найди шаблон диагностики Linux в AWX и проверь состояние последнего задания по его ID».
- «Делегируй проверку Prometheus и AWX подагенту и обобщи результаты».
- «Запусти согласованный Job Template Node Exporter для выбранного хоста и проверь результат по ID задания».

## Хранение данных

Репозиторий предназначен для распространения исходного кода и шаблона конфигурации. `.env`, сертификаты, токены, архивы, реальные inventories и веса модели хранятся отдельно в корпоративном контуре. Команды запуска используют только локальные сервисы.

Документация: [Open WebUI MCP](https://docs.openwebui.com/features/tools/mcp/), [Sub-agents](https://docs.openwebui.com/features/chat-conversations/chat-features/subagents/), [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md), [AWX API](https://docs.ansible.com/projects/awx/en/latest/rest_api/api_ref.html), [Prometheus API](https://prometheus.io/docs/prometheus/latest/querying/api/).
