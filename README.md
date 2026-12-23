# MCP для мониторинга и AWX

Локальная связка Open WebUI, MCP и Qwen3.5-27B-Claude-4.6-Opus-Reasoning-Distilled для диагностики инфраструктуры, проверки доступности экспортеров через VMAgent и запуска существующих AWX Job Templates. Модель и интерфейс размещаются внутри корпоративной сети.

```mermaid
flowchart LR
    U[Администратор] --> UI[Open WebUI]
    UI --> LLM[llama.cpp / Qwen 27B]
    UI --> MCP[MCP Streamable HTTP]
    MCP --> AWX[AWX REST API]
    MCP --> VM[VMAgent targets API]
    AWX --> H[Управляемые серверы]
```

## Развёртывание без GPU

На сервере с 6 vCPU и 15 ГиБ RAM можно запустить Open WebUI и MCP и проверить их соединение. Для полноценной работы с Qwen 27B понадобится GPU-сервер или модернизация текущего. Профиль `gpu` по умолчанию выключен.

### Подготовка проекта на Linux

Требуются работающий Docker Engine и Python 3.11 или новее. Для Linux x86_64 все артефакты для запуска UI и MCP находятся в каталоге `offline/` (около 342 МиБ). В комплект входят официальный Compose v2.40.3, Docker-образы Open WebUI v0.14.3-slim и Python 3.11-slim, 29 зависимостей Python для MCP и совместимый пакет NumPy для старых CPU. Образы разделены на части до 40 МиБ для переноса через Git.

Основной сценарий установки через один скрипт:

```bash
git clone https://github.com/Destian1995/mcp_monitoring_awx.git
cd mcp_monitoring_awx
./deploy.sh
```

Скрипт создаёт `.env` и секрет WebUI, проверяет Docker, устанавливает Compose в пользовательский каталог `~/.docker/cli-plugins` без sudo, проверяет SHA-256 офлайн-комплекта, загружает образы в Docker и собирает MCP из локальных Python-пакетов без доступа к PyPI. Затем запускает Open WebUI и MCP и проверяет готовность обоих сервисов. Для прямого доступа с внутреннего IPv4-адреса добавьте `--bind АДРЕС_СЕРВЕРА`.

При уже доступном `docker compose` установка пропускается. Для Docker 20.10 без Buildx используется штатный сборщик Docker. При наличии офлайн-комплекта режим `--offline` включается автоматически. Для проверки комплекта без запуска Docker выполните `python3 scripts/load-offline.py --verify-only`.

На виртуальных процессорах без x86-64-v2, например QEMU Virtual CPU с урезанным набором инструкций, скрипт автоматически собирает совместимый образ Open WebUI с NumPy 2.3.5. Исходный образ сохраняется. На процессорах, поддерживающих x86-64-v2, используется штатный NumPy из Open WebUI. При миграции на новый CPU совместимая сборка больше не требуется. См. [изменение требований NumPy 2.4](https://numpy.org/doc/2.4/release/2.4.0-notes.html).

Сведения о развёртывании вручную приведены ниже для диагностики и подготовки образов в закрытом контуре.

```bash
cd mcp_monitoring_awx
docker version
docker compose version
bash scripts/init-env.sh
nano .env
```

Укажите реальные внутренние `AWX_URL`, `AWX_TOKEN` и адреса VMAgent. В `.env` также создаётся секрет Open WebUI. Для HTTPS с корпоративным CA поместите публичный CA bundle в `certs/`, например `certs/corp-ca.pem`, с правами чтения для контейнера и укажите `TLS_CA_FILE=/certs/corp-ca.pem`. Проверка TLS включена.

Для мониторинга целей укажите адреса VMAgent через запятую в `VMAGENT_URLS`, без `/targets` и `/api/v1`. При необходимости заполните `VMAGENT_TOKEN` для авторизации на этих адресах. Инструмент `prometheus_targets` опрашивает `/api/v1/targets` всех настроенных VMAgent, показывает источник каждой цели и сообщает об ошибках подключения. Аргумент `search` позволяет найти конкретный экземпляр экспортера по имени сервера или адресу цели.

### Подготовка образов

Офлайн-образ Python используется для локальной сборки MCP. При развёртывании через `deploy.sh` все следующие действия выполняются автоматически. Для ручной проверки:

```bash
bash scripts/install-compose.sh --offline
python3 scripts/load-offline.py
DOCKER_BUILDKIT=0 docker build --network none --pull=false -t mcp-monitoring-awx:local .
```

Compose использует только заранее загруженные образы (`pull_policy: never`). Идентификаторы исходных образов и версии артефактов перечислены в `offline/artifacts.json`, контрольные суммы — в `offline/SHA256SUMS`. Образы и пакеты поставляются в неизменённом виде из официальных источников Docker Hub, GHCR, GitHub Releases и PyPI.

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

При обновлении старого развёртывания Open WebUI 0.14.3 с ошибкой загрузки коннекторов выполните `bash scripts/repair-webui-connector.sh`. Скрипт добавляет обязательное поле `path` в сохранённую конфигурацию `Monitoring AWX` и перезапускает WebUI с обновлённым Compose.

Проверка внутренних API после заполнения `.env`:

```bash
docker compose exec -T mcp python -m monitoring_mcp.check --backends
```

Без доступной локальной модели UI и MCP работают, но генерация ответов и делегирование начнут работать после подключения LLM.

## Пилотная модель на CPU

Для функциональной проверки инструментов AWX и VMAgent можно использовать Qwen3-4B-Instruct-2507 или более лёгкую Qwen3-1.7B в формате GGUF Q4_K_M. На имеющемся сервере без GPU скорость зависит от процессора и доступных инструкций. Профиль `cpu` использует шесть потоков, контекст 16384 токена и один запрос за раз. Режим reasoning отключён для коротких диагностических запросов.

Загрузите [GGUF-файл модели](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/blob/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf) в `models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf`. Подготовьте CPU-образ `ghcr.io/ggml-org/llama.cpp:server` и проверьте его на сервере. Для закрытого контура используйте `docker save` и `docker load`.

Если сервер имеет доступ к GitHub, модель можно загрузить из Release скриптом `bash scripts/download-cpu-model.sh`. Скрипт проверяет SHA-256 каждого фрагмента и собранного GGUF-файла.

Если в корпоративной сети доступен GHCR, скрипт `bash scripts/switch-cpu-model.sh qwen17b-cpu` загрузит лёгкую модель, проверит её SHA-256, переключит CPU-профиль и запустит контейнер. Для возврата к Qwen3 4B используется `bash scripts/switch-cpu-model.sh qwen4b-cpu`.

```bash
docker run --rm --network none ghcr.io/ggml-org/llama.cpp:server --version
docker compose --profile cpu up -d llm-cpu
docker compose logs -f llm-cpu
```

В закрытой сети Compose CPU-профиль использует адрес `http://llm:8080/v1`, а Open WebUI показывает модель `qwen4b-cpu`. Запускайте один из профилей модели (`cpu` или `gpu`), поскольку оба используют этот адрес. В настройках модели выберите Function Calling `Native`, выключите возможность `Builtin Tools` для уменьшения размера входного запроса и активируйте MCP-инструменты `Monitoring AWX` в чате. Для проверки задайте: «Найди в AWX список Job Templates и инвентарей, укажи их имена и ID. Используй инструменты MCP».

## Подключение Qwen 27B после выделения ресурсов

Пилотная конфигурация для одного активного пользователя — 8 vCPU, 32 ГБ RAM и 24 ГБ VRAM. Рекомендуемая конфигурация — 16 vCPU с AVX2, 64 ГБ RAM, 48 ГБ VRAM и 250 ГБ SSD/NVMe. Реальную скорость и доступную длину контекста необходимо проверить нагрузочным тестом.

1. Установите драйвер NVIDIA и NVIDIA Container Toolkit, проверьте `nvidia-smi` и доступ GPU из контейнера.
2. Загрузите на согласованной машине [GGUF Q4_K_M](https://huggingface.co/Jackrong/Qwen3.5-27B-Claude-4.6-Opus-Reasoning-Distilled-GGUF) и проверьте хеш файла. Разместите `Qwen3.5-27B.Q4_K_M.gguf` в `models/` на целевом сервере.
3. Предварительно загрузите `ghcr.io/ggml-org/llama.cpp:server-cuda`. GPU-образ и веса модели в комплект для сервера без GPU не входят. Для закрытого контура перенесите их с согласованной машины через `docker save`/`docker load` и локальный файл GGUF. После проверки закрепите в `LLAMA_IMAGE` точный тег или digest проверенного образа.
4. Запустите GPU-профиль:

```bash
./deploy.sh --gpu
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
| `awx_list_job_templates` | Поиск шаблонов диагностики и деплоя, включая привязанный inventory |
| `awx_job_template_inventory` | Имя и ID инвентаря, заданного в указанном шаблоне AWX |
| `awx_job_template_details` | Детали указанного шаблона, включая проект, плейбук и метаданные используемых credentials |
| `awx_find_resources` | Поиск сущностей AWX по имени, с `resource=auto` для определения типа объекта. Если выбранный раздел пуст, выполняется поиск точного имени в других разделах |
| `awx_resource_details` | Детали объекта по точному имени или ID, включая связи шаблона с плейбуком, проектом, кредами и инвентарём |
| `awx_related_resources` | Плейбуки проекта, узлы workflow, креды шаблона, источники и хосты инвентаря, связанные шаблоны |
| `awx_list_jobs` | Поиск недавних заданий |
| `awx_job_status`, `awx_job_events` | Статус заданий и события для диагностики |
| `prometheus_targets` | Состояние экспортеров на всех настроенных VMAgent, поиск по серверу или адресу цели |
| `awx_launch_job_template` | Запуск разрешённого шаблона AWX |

Термины AWX: `credentials` — учётные данные (креды, учётки), `users` — пользователи самого AWX, `job_templates` — шаблоны заданий с выбранными проектом, плейбуком, инвентарём и кредами. `projects` содержат плейбуки, `inventories` содержат хосты и группы, `inventory_sources` наполняют инвентари, `workflow_job_templates` являются сценариями из связанных узлов. Поиск по имени поддерживает русские и английские названия сущностей. MCP возвращает метаданные используемых credentials и доступное имя пользователя, исключая пароли, токены и приватные ключи.

Для вопроса о связях конкретного шаблона можно вызвать `awx_job_template_details` или передать его имя в `awx_find_resources` с типом `auto`. Поиск вернёт фактический тип объекта, его поля и связи. Если совпали имена разных объектов, результат содержит тип каждого совпадения. Ошибки доступа отдельных разделов возвращаются в `lookup_errors`.

Для деплоя экспортера создайте или проверьте соответствующие Job Templates в AWX, их inventories и credentials. Включите Prompt on launch для поля Limit. Укажите ID этих шаблонов в `AWX_ALLOWED_TEMPLATE_IDS` и установите `AWX_LAUNCH_ENABLED=true` в `.env`, затем примените настройки:

```bash
docker compose up -d --force-recreate mcp
docker compose exec -T mcp python -m monitoring_mcp.check
```

Перед запуском MCP проверяет разрешённый ID шаблона и явный хост или группу inventory. AWX выполняет задание асинхронно. Модель может запросить итоговый статус задания и проверить наличие цели со статусом `up` в VMAgent после его завершения. Доступ AWX выдаётся через соответствующие роли и токен сервисной учётной записи.

Примеры заданий в чате:

- «Проверь доступность экспортеров и перечисли неработающие цели».
- «Найди шаблон диагностики Linux в AWX и проверь состояние последнего задания по его ID».
- «Делегируй проверку целей VMAgent и AWX подагенту и обобщи результаты».
- «Запусти согласованный Job Template Node Exporter для выбранного хоста и проверь результат по ID задания».

## Хранение данных

Репозиторий содержит исходный код, шаблон конфигурации и открытые пакеты для офлайн-развёртывания. `.env`, сертификаты, токены, архивы пользовательских данных, реальные inventories и веса модели хранятся отдельно в корпоративном контуре. Команды запуска используют только локальные сервисы.

Документация: [Open WebUI MCP](https://docs.openwebui.com/features/tools/mcp/), [Sub-agents](https://docs.openwebui.com/features/chat-conversations/chat-features/subagents/), [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md), [AWX API](https://docs.ansible.com/projects/awx/en/latest/rest_api/api_ref.html), [VictoriaMetrics API](https://docs.victoriametrics.com/victoriametrics/url-examples/).
