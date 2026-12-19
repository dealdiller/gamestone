# Gamestone: как устроено от А до Я

Этот документ объясняет проект целиком: что он делает, из чего состоит, как запустить, что делает
каждая тестовая проверка и где в коде смотреть. Читать по порядку — каждая секция опирается на
предыдущую. Короткая версия для запуска — в `README.md`.

---

## 1. Что это за программа

Gamestone автоматизирует создание связки «аккаунт Microsoft → аккаунт Steam → Steam Guard».
Один запуск = одна задача = один ящик, один логин Steam, один аутентификатор.

Есть **три источника данных** в таблице задач, и их нельзя путать:

| `source` | Что значит | Откуда берётся |
| --- | --- | --- |
| `simulation` | Учебная задача. Ничего внешнего не происходит | Локальные симуляторы в коде |
| `live` | Внешняя задача. Реальные запросы к Microsoft и Steam | Celery-воркер, браузер/HTTP |
| `gamestone` | Импорт готового результата извне | `POST /api/gamestone/submit/` |

**Ключевая идея всей конструкции:** демо и реальная регистрация различаются не флагом, а значением
`details.source` у строки. Симулятор никогда не трогает `live`-строку, и наоборот. Это решение
принято в `WorkflowOrchestrator.run_full_cycle` (`infra/backend/app/services/workflow_orchestrator.py:37`).

---

## 2. Запуск за пять команд

Нужны Docker с Compose, Make, curl и OpenSSL. На Mac с Colima профиль `gamestone` поднимается сам.

```sh
git clone --branch codex/infra https://github.com/dealdiller/gamestone.git
cd gamestone
make infra-check     # собрать образ, миграции, запустить API и Celery
make infra-test      # прогнать 31 проверку бэкенда
cd frontend && npm test   # 7 проверок интерфейса
```

Панель открывается на `http://127.0.0.1:8000/`. Для разработки интерфейса отдельно:
`cd frontend && npm ci && npm run dev` → `http://127.0.0.1:3001/`.

### Что происходит при `make infra-check`

1. `infra/.env.local` создаёт `scripts/configure-infra.sh`, если файла нет. Там секреты: пароль
   базы, `SECRET_CIPHER_KEY`, токен импорта.
2. Поднимается PostgreSQL 14 (`127.0.0.1:5432`) и Redis 7 (`127.0.0.1:6379`), оба только локально.
3. Контейнер `migrate` применяет Alembic-миграции и выходит.
4. `celery_worker` и `fastapi_backend` стартуют из одного образа `gamestone-accounts-runtime:local`
   и ждут, пока Redis и миграции станут здоровыми.
5. `curl` проверяет `/healthz`, `/docs` и `/`.

**Важно:** код бэкенда монтируется в контейнер как `./backend:/app:ro`. То есть правки Python
подхватываются сразу, но только если контейнер перезапустить:
`docker compose --env-file infra/.env.local -f infra/docker-compose.yml restart fastapi_backend`.
Правки зависимостей требуют полной пересборки: `make infra-check`.

---

## 3. Инфраструктура: три контейнера

```
Браузер ──> fastapi_backend (uvicorn, порт 8000)
                    │
                    ├──> PostgreSQL  (таблица pairing, pairing_event)
                    ├──> Redis       (очередь задач, база 0)
                    └──> Redis       (сессии входа Steam, база 1)
                    │
                    └──> celery_worker  ← читает очередь, выполняет шаги
```

Все три контейнера собраны из одного Dockerfile (`infra/backend/Dockerfile`). Он двухэтапный:

- **этап `ui`** — `npm test && npm run build` в `frontend`, результат кладётся в `/ui/out`;
- **этап `runtime`** — Python 3.13, зависимости из `requirements.txt`, код в `/app`,
  собранный фронтенд в `/srv/frontend`.

Фронтенд **не отдельный сервис**. FastAPI раздаёт его статикой в конце `main.py:91`:

```python
if Path("/srv/frontend/index.html").is_file():
    app.mount("/", StaticFiles(directory="/srv/frontend", html=True), name="ui")
```

Поэтому `:8000` отдаёт и API, и панель. Порт `3001` — это `next dev` для разработки, он в список
разрешённых адресов возврата OpenID не входит.

### Безопасность контейнера

- `fastapi_backend` запускается под пользователем `10001:10001`, а не root;
- `/tmp/gamestone-captcha` — отдельный том, туда пишутся картинки капчи;
- журнал доступа Uvicorn отключён, чтобы пароли не оседали в логах;
- `TrustedHostMiddleware` пропускает только `fastapi_backend` и адреса из `steam.ORIGINS`.

---

## 4. Данные: одна таблица и её история

Миграция `0001_pairing.py` создаёт две таблицы. Модель — `infra/backend/app/models/pairing.py`.

### `pairing` — сама задача

| Поле | Тип | Зачем |
| --- | --- | --- |
| `id` | UUID | Публичный идентификатор задачи |
| `status` | строка | Текущий этап, см. список ниже |
| `attempt` | int | Номер попытки: 1, 2, 3… |
| `email` | строка | Ящик, который регистрируем |
| `password_encrypted` | текст | Пароль, зашифрованный AES-256-GCM |
| `steam_id` | строка | SteamID после регистрации |
| `steam_guard_r_code_encrypted` | текст | Код восстановления Steam Guard |
| `ma_file_url` | текст | Ссылка на maFiles |
| `details` | JSONB | Всё остальное: `source`, `fail_once`, `captcha`, `steam_account` |
| `created_at` / `updated_at` | timestamptz | Время создания и последнего изменения |

Поле `details` в базе называется `metadata`, а в Python — `details`, потому что `metadata`
занято SQLAlchemy (`pairing.py:45`).

### `pairing_event` — история

Одна строка на каждое изменение статуса, с номером попытки и причиной. `cascade="all, delete-orphan"`
означает: удалили задачу — история удалилась вместе с ней.

### Статусы

```
NEW → PENDING_EMAIL_CREATION → PENDING_STEAM_CREATION → PENDING_2FA_BINDING → SIMULATED
                                  ↑
WAITING_CAPTCHA (только live) ────┘
```

Статусы ошибок: `FAILED_QUEUE`, `FAILED_EMAIL_CREATION`, `FAILED_STEAM_CREATION`, `FAILED_2FA_BINDING`.
`READY` — легаси, демо его больше не выдаёт, он остался для старых записей.

### Свойства модели

Три свойства в `pairing.py` решают больше, чем кажется:

- **`guard_status`** (`pairing.py:63`) — вернёт `LIVE`, только если `source == "live"` **и**
  `details.binding_status == "LIVE"`. Импорт со статусом `READY` никогда не считается привязкой.
  Это защита от того, что чужой отправитель назовёт задачу готовой.
- **`can_retry`** (`pairing.py:74`) — повтор доступен только при статусе `FAILED_*` и источнике
  `simulation` или `live`. Импорт трогать нельзя.
- **`source`** (`pairing.py:59`) — просто чтение `details["source"]`.

---

## 5. Шифрование: где хранятся пароли

`infra/backend/app/security/encryption_handler.py`, ключ `SECRET_CIPHER_KEY` из `.env.local`.

- Алгоритм **AES-256-GCM**, 32 байта ключа в Base64.
- Каждое значение шифруется **отдельным случайным nonce**.
- Контекст привязывает шифртекст к записи и полю: `f"{task_id}:password"` и `f"{task_id}:guard"`.
  Подменить пароль другой задачи не выйдет — расшифровка упадёт.
- Открыто хранится: email, `steam_id`, статусы, `ma_file_url`.
- Потеря ключа = потеря всех паролей. Резервную копию `.env.local` держат отдельно от базы.

Тест `test_workflow.py` проверяет это на всех ответах: `assertNotIn(self.secret[7:24], raw)` —
если пароль утечёт в JSON, тест упадёт.

---

## 6. Как выполняется задача: два оркестратора

### Точка входа

```
POST /api/v1/tasks/new
   └─ create_new_task()          (controllers/tasks.py:49)
        ├─ создаёт строку Pairing со статусом NEW
        ├─ шифрует пароль
        └─ dispatch() → publish() → Redis
                                    ↓
                            celery_worker
                                    ↓
                        run_full_cycle()  (celery_app.py:36)
                                    ↓
                        WorkflowOrchestrator.run_full_cycle()
                          ├─ source == "live"     → LiveWorkflowOrchestrator
                          └─ source == "simulation" → _run_simulation
```

### Симулятор (`workflow_orchestrator.py:52`)

Идёт по списку шагов `self.steps`: `EMAIL → STEAM → GUARD`. Каждый шаг:

1. берёт строку `with_for_update=True` — блокировка от параллельных доставок;
2. проверяет, что `attempt` совпадает с номером в очереди. Старая доставка игнорируется;
3. если `fail_once` совпал с именем шага — запись получает `FAILED_*` с причиной `simulation`;
4. иначе вызывает симулятор внутри `begin_nested()` — **частичная запись откатывается**;
5. для последнего шага требует явного подтверждения: результат обязан равняться `Status.SIMULATED`,
   иначе `UnconfirmedBinding` → `FAILED_2FA_BINDING`.

Задержка между шагами (`time.sleep(delay)`) вынесена **за пределы транзакции** — иначе блокировка
держалась бы все две секунды.

### Внешний цикл (`live_workflow_orchestrator.py`)

Тот же скелет, но шаги реальные:

| Шаг | Модуль | Что делает |
| --- | --- | --- |
| `EMAIL` | `outlook_registrator.py` / `outlook_signup_creator.py` | Создаёт ящик через Firstmail или Microsoft signup |
| `CAPTCHA` | `outlook_signup_creator.py` | Ждёт решение капчи оператором, потом `CreateAccount` |
| `STEAM` | `steam_account_creator.py` | `createaccount` на steamcommunity, ждёт код из письма |
| `GUARD` | `steam_guard_creator.py` | `add_authenticator`, генерирует код, собирает maFile |

Выбор между Firstmail и Microsoft signup — функция `_use_signup()` (`live_workflow_orchestrator.py:119`),
она читает `OUTLOOK_REGISTRAR`. По умолчанию Firstmail.

### Почему каждый шаг в своей транзакции

Если шаг упал, строка помечается `FAILED_*`, и **повторная доставка не повторит уже сделанное**.
Если бы всё было в одной транзакции, падение на третьем шаге отменило бы первые два.

### Восстановление после падения

`celery_app.py:50` — при старте воркера он ищет симуляции в статусах `NEW`/`EMAIL`/`STEAM`/`GUARD`
и перезапускает их. `WAITING_CAPTCHA` **исключён намеренно**: там ждёт человека, и воркер не должен
дёргать задачу.

---

## 7. API: все эндпоинты

| Метод | Путь | Что делает |
| --- | --- | --- |
| GET | `/healthz` | Проверка PostgreSQL и Redis; 503 при сбое |
| POST | `/api/v1/tasks/new` | Создать задачу. Поля: `email`, `mode`, `count`, `password`, `simulate_failure` |
| GET | `/api/v1/tasks` | Список, параметры `limit`, `offset` |
| GET | `/api/v1/tasks/{id}/status` | Статус, `guard_status`, история `logs`, `activity`, `captcha` |
| GET | `/api/v1/tasks/{id}/captcha-image` | JPEG капчи для оператора |
| POST | `/api/v1/tasks/{id}/captcha` | Отправить символы капчи |
| POST | `/api/v1/tasks/{id}/retry` | Повтор после ошибки |
| POST | `/api/gamestone/submit/` | Импорт готового результата |
| POST | `/api/v1/steam/login` | Адрес входа Steam |
| GET | `/api/v1/steam/callback` | Возврат из Steam, проверка подписи |
| GET | `/api/v1/steam/session` | Подтверждённый SteamID или `null` |
| POST | `/api/v1/steam/logout` | Завершить сеанс |

Интерактивная документация — на `http://127.0.0.1:8000/docs`.

### Про `mode` в `POST /api/v1/tasks/new`

```json
{ "email": "atlas", "mode": "demo", "count": 1 }
```

- `mode: "demo"` (по умолчанию) — строка получает `source: "simulation"`;
- `mode: "live"` — строка получает `source: "live"`, но только если в окружении стоит
  `LIVE_REGISTRATION=1`. Иначе — 422 «Внешний режим отключён» (`schemas.py:30`).

Имя получает нумерацию: `atlas` → `atlas1@example.test`. Домен всегда `example.test`, потому что
это зарезервированный для тестов домен.

---

## 8. Интерфейс

`frontend/src/app/page.jsx` — главная страница, `frontend/src/components/` — компоненты.

| Файл | Что внутри |
| --- | --- |
| `NewTaskDialog.jsx` | Диалог создания: имя ящика, `mode`, количество, «Ошибка при первой попытке» |
| `TaskStatusCard.jsx` | Карточка задачи: бейдж статуса, панель «Как это происходит», капча, история |
| `state-report.mjs` | Логика без React: классификация статусов, фильтр, CSV |
| `tasks.js` | Тонкий клиент API поверх axios |
| `ReportButton.jsx` | Кнопка «Отчёт CSV» |
| `SteamAccount.jsx` | Подтверждение SteamID через OpenID |

**`state-report.mjs` вынесен отдельно намеренно** — его функции чистые и тестируются без браузера
(`npm test`). Там же живёт правило «статус не менялся 5 минут» → `review`. Это подсказка оператору,
она **не пишется в базу** и не запускает повтор.

### Как читать бейджи

- `В работе` — идёт один из шагов;
- `Проверить` — результат неоднозначен или задача стоит без движения 5+ минут;
- `Симуляция завершена` — учебный результат;
- `Импортировано` — привезено извне;
- `Ошибка` — `FAILED_*`, рядом кнопка «Повторить задачу».

`READY` у симуляции означает «учебный результат», у импорта — «полученная запись». Отсюда правило:
**всегда смотрите `source` вместе со `status`**.

---

## 9. Тесты: что каждый отвечает

Запуск: `make infra-test` (бэкенд) и `cd frontend && npm test` (интерфейс).

### Бэкенд — 31 проверка в 4 файлах

**`tests/test_workflow.py` — 10 проверок.** Главный файл. Поднимает реальный API внутри контейнера
и ходит по нему через `urlopen`. Каждый тест владеет своим уникальным ящиком `qa-<hex>@example.test`
и убирает его в `tearDown`.

| Проверка | Что ломает, если сломать |
| --- | --- |
| `test_worker_and_retry` | Полный цикл: `NEW → FAILED_STEAM → retry → SIMULATED`. Повторная доставка и повторный запуск не дублируют события и не ротируют секреты |
| `test_ingestion` | Импорт: 401 без ключа, 422 на мусоре, 201 при успехе, 409 на повтор UUID. Пароль и код не хранятся открыто |
| `test_guard_never_treats_an_import_or_random_value_as_a_binding` | `guard_status` не врёт: случайный код и импорт не считаются привязкой |
| `test_demo_cannot_call_providers_even_when_keys_are_set` | Демо не ходит в сеть даже с ключами: `HTTPSConnection` подменяется и должен остаться нетронутым |
| `test_missing_or_unrelated_guard_result_fails_and_rolls_back` | Откат: частичная запись шага не остаётся, `binding_status` не появляется |
| `test_queue_failure_is_visible_and_no_secret_in_message` | Очередь недоступна → 503 и `FAILED_QUEUE`, пароль не в сообщении |
| `test_missing_and_invalid_data` | 404, 422, лишние поля в теле запроса |
| `test_live_mode_creates_live_row` | `mode: "live"` создаёт строку с `source: "live"` |
| `test_activity_shows_visual_steps_for_live` | Панель «Как это происходит» отдаёт шаги `email` и `captcha` |
| `test_stale_delivery_and_service_error` | Старая доставка не двигает новую попытку; ошибка сервиса не утекает в журнал |

**`tests/test_live_cycle.py` — 5 проверок.** Внешний цикл: переходы статусов, шифрование пароля
провайдера, пропуск `live`-строки симулятором, отключение режима, остановка на упавшем шаге.

**`tests/test_providers.py` — 12 проверок.** HTTP-клиенты против локального сервера внутри
контейнера: заголовок авторизации, отмена до сети, отсутствие повтора при редиректе, «неполный
результат не считается созданием», шифрование с привязкой к записи, отсутствие утечек секретов.

**`tests/test_steam_openid.py` — 4 проверки.** Вход через Steam: проверка адреса провайдера,
подписанные поля, время ответа, повторный ответ отклоняется, отказ при неподписанных claim.

### Интерфейс — 7 проверок

`frontend/tests/state-report.test.mjs`, запускается `node --test`. Проверяет чистые функции:
классификацию статусов, фильтр строк, окно выборки, CSV, `needsAttention`.

**Правило:** сборка Docker запускает `npm test` перед сборкой фронтенда (`Dockerfile`, этап `ui`).
То есть сломать тесты интерфейса и собрать образ не выйдет.

---

## 10. Внешние сервисы: что реально работает

| Сервис | Что нужно | Статус |
| --- | --- | --- |
| Firstmail | `FIRSTMAIL_USERNAME`, `FIRSTMAIL_API_KEY` | Проверен формат, поддержка создания ящика не подтверждена |
| Microsoft signup | браузер, капча оператора | Работает до капчи, обход Аркоса не решён |
| Steam `createaccount` | форма steamcommunity | Реализован, живьём не прогонялся целиком |
| Steam Guard | сессия и код из письма | Реализован, код TOTP считается локально |
| Steam OpenID | действие владельца | Работает |

### Антифрод Microsoft: что уже выяснено

Путь регистрации: `signup.live.com` → `POST /api/v1.0/risk/initialize` → `iframe.hsprotect.net`
собирает `px3`/`pxde` → `POST /api/v1.0/risk/verify` → пазл в `iframe.arkoselabs.com` → второй
`risk/verify` → `POST /API/CreateAccount`.

Коды ошибок: `1349` — нет завершённого `risk/verify`, `1350` — флоу начат, но не закончен,
`1346` FraudBlocked, `AADSTS7005116` — 403 на `risk/verify`.

**Узкое место:** сам пазл — кросс-доменный iframe Arkose Labs. В автоматическом Chromium он видит
`navigator.webdriver` и режет кнопку, а спруф `webdriver` + отключённый флаг автоматизации приводит
к 403. Варианты обхода: ключ 2captcha (модуль `solve_arkose_2captcha` в рабочую копию не перенесён,
его нужно писать заново), реальный Chrome через CDP, человек в цикле.

---

## 11. Известные ограничения

- **Стенд локальный.** Одна задача на пользователя, разграничения доступа нет.
- **PostgreSQL 14** — поддержка закончилась 12 ноября 2026 года.
- **Экспорт** (`controllers/export_controller.py`) умеет отдавать расшифрованные секреты по ключу
  отправителя. Механизм отдельный, доступ к нему не разграничен.
- **Живой цикл до конца не прогонялся** — упирался в капчу Microsoft. Шаги Steam и Guard реализованы
  и покрыты тестами, но end-to-end вживую не подтверждены.
- **`mode: "live"` требует `LIVE_REGISTRATION=1`** в `infra/.env.local`, иначе 422.

---

## 12. Как объяснить это за минуту

> Gamestone — локальная панель, которая создаёт связку «почта + Steam + Steam Guard». Есть демо-режим:
> он гоняет задачи по локальным симуляторам и ничего не трогает в интернете. Есть внешний режим:
> он реально регистрирует ящик на Microsoft, потом аккаунт Steam и подключает аутентификатор.
>
> Разница — в поле `source` у строки задачи. Симулятор и внешний цикл видят разные строки и не
> пересекаются. Задачи идут через Redis в Celery-воркер, каждый шаг — в своей транзакции, поэтому
> падение на середине не отменяет сделанное. Пароли и коды лежат в базе зашифрованными AES-256-GCM,
> каждый со своим nonce и контекстом записи.
>
> Тестов три слоя: бэкенд ходит по реальному API внутри контейнера, фронтенд проверяет чистые
> функции классификации статусов, а Docker-сборка не даст собрать образ со сломанными тестами.

---

## 13. Куда смотреть дальше

| Вопрос | Файл |
| --- | --- |
| Как создаётся задача | `infra/backend/app/controllers/tasks.py` |
| Как идёт цикл | `infra/backend/app/services/workflow_orchestrator.py` |
| Как идёт внешний цикл | `infra/backend/app/services/live_workflow_orchestrator.py` |
| Схема БД | `infra/backend/app/models/pairing.py` |
| Шифрование | `infra/backend/app/security/encryption_handler.py` |
| Схемы ответов API | `infra/backend/app/schemas.py` |
| Логика интерфейса | `frontend/src/components/state-report.mjs` |
| Контейнеры | `infra/docker-compose.yml`, `infra/backend/Dockerfile` |