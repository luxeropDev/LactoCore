# База данных и ERD

LactoCore хранит все данные в PostgreSQL 16. Схема описана моделями SQLAlchemy 2.0 в [`backend/app/models/`](../backend/app/models) и версионируется миграциями Alembic в [`backend/alembic/versions/`](../backend/alembic/versions). Диаграммы ниже составлены по этим моделям вручную и сверены с ними; при изменении модели обновляйте и миграцию, и соответствующую диаграмму.

- [Обзор](#обзор)
- [Животные и идентификация](#1-животные-и-идентификация)
- [Воспроизводство, отёлы, продуктивность](#2-воспроизводство-отёлы-продуктивность)
- [Ветеринария и безопасность молока](#3-ветеринария-и-безопасность-молока)
- [Импорт и качество данных](#4-импорт-и-качество-данных)
- [ML и AI-ассистент](#5-ml-и-ai-ассистент)
- [Пользователи, права и аудит](#6-пользователи-права-и-аудит)
- [Ключевые решения](#ключевые-решения)
- [Индексы и ограничения](#индексы-и-ограничения)
- [Миграции](#миграции)

## Обзор

35 таблиц в шести областях (плюс служебная `alembic_version`). Центральная сущность — `animals`: к нему ссылаются все события учёта, идентификаторы, ограничения на молоко, замечания и ML-результаты.

```mermaid
flowchart LR
    subgraph Identity["Животные и идентификация"]
        animals[(animals)]
        animal_identifiers
        bulls
        breeds
        technological_groups
    end
    subgraph Events["События учёта"]
        inseminations --> ultrasound_results
        calvings --> calves
        lactations
        milk_measurements
        group_movements
        animal_departures
    end
    subgraph Vet["Ветеринария и молоко"]
        veterinary_records --> milk_restrictions
        veterinary_events
        medications
    end
    subgraph Import["Импорт и качество"]
        import_jobs --> import_source_records
        import_jobs --> import_errors
        anomaly_records
        animal_merges
    end
    subgraph ML["ML и AI"]
        ml_models --> ml_predictions --> ml_feedback
        ai_conversations --> ai_messages
        ai_query_logs
    end
    subgraph Ops["Пользователи и операции"]
        users --- roles
        audit_logs
        background_jobs
        task_marks
        app_settings
    end
    Events --> animals
    Vet --> animals
    Identity --- animals
    anomaly_records --> animals
    ml_predictions --> animals
    import_jobs -.->|source_job_id| Events
```

## 1. Животные и идентификация

```mermaid
erDiagram
    animals ||--o{ animal_identifiers : "история номеров"
    animals }o--o| animals : "mother_id"
    animals }o--o| animals : "merged_into_id"
    animals }o--o| bulls : "father_bull_id"
    animals }o--o| breeds : "breed_id"
    animals }o--o| technological_groups : "current_group_id"
    bulls }o--o| breeds : "breed_id"

    animals {
        int id PK
        string public_token UK "QR-проверка"
        string inzh "нормализованный ИНЖ"
        string inzh_raw
        string inzh_status "valid|repaired|malformed|missing|duplicate"
        string inventory_number "текущий инв. №, не уникален"
        string name
        string sex "F|M"
        int breed_id FK
        date birth_date
        int mother_id FK
        int father_bull_id FK
        string origin_type "own|purchase|import"
        date arrival_date
        int current_group_id FK
        string status "active|departed|sold|culled|dead|merged"
        int merged_into_id FK
        date departure_date
        bool needs_review
        int source_job_id FK
        json raw "исходная строка"
    }
    animal_identifiers {
        int id PK
        int animal_id FK
        string id_type "inzh|inventory|foreign"
        string value
        string value_raw
        date valid_from
        date valid_to
        bool is_current
    }
    bulls {
        int id PK
        string code
        string name
        string match_key
        int breed_id FK
    }
    breeds {
        int id PK
        string code UK
        string name UK
        json aliases
    }
    technological_groups {
        int id PK
        string code UK
        string name UK
        string category "lactating|dry|hospital|young|heifer|other"
        int sort_order
        json aliases
    }
```

## 2. Воспроизводство, отёлы, продуктивность

Все таблицы событий (а также `animals` и `bulls`) содержат поля происхождения (`source_job_id` → `import_jobs.id`, `source_sheet`, `source_row`, `raw`) и, кроме УЗИ, результат сопоставления с животным (`inventory_raw`, `inzh_raw`, `resolution_status`, `resolution_confidence`, `resolution_note`). На диаграммах они опущены.

```mermaid
erDiagram
    animals ||--o{ inseminations : ""
    inseminations ||--o{ ultrasound_results : "insemination_id"
    animals ||--o{ ultrasound_results : ""
    bulls ||--o{ inseminations : "bull_id"
    animals ||--o{ calvings : ""
    calvings ||--o{ calves : "calving_id"
    calves }o--o| animals : "calf_animal_id"
    animals ||--o{ lactations : ""
    calvings ||--o| lactations : "calving_id"
    animals ||--o{ milk_measurements : ""
    animals ||--o{ group_movements : ""
    technological_groups ||--o{ group_movements : "from/to_group_id"
    animals ||--o{ animal_departures : ""

    inseminations {
        int id PK
        int animal_id FK "NULL = не сопоставлено"
        date event_date
        int bull_id FK
        string bull_raw
        string semen_type
        string technician
        string resolution_status
    }
    ultrasound_results {
        int id PK
        int animal_id FK
        int insemination_id FK
        date exam_date
        string result "pregnant|open|doubtful"
    }
    calvings {
        int id PK
        int animal_id FK
        date event_date
        int lactation_number
        string course "normal|assisted|difficult|caesarean"
        bool has_complications
        int calf_count
    }
    calves {
        int id PK
        int calving_id FK
        string sex
        float weight_kg
        string inventory_number
        bool is_alive
        int calf_animal_id FK
    }
    lactations {
        int id PK
        int animal_id FK
        int number
        int calving_id FK
        date start_date
        date end_date
    }
    milk_measurements {
        int id PK
        int animal_id FK
        date event_date
        int lactation_number "рассчитан по отёлам"
        int lactation_number_raw
        int days_in_milk
        float milk_kg
        float fat_pct
        float protein_pct
        float scc_thousand
        bool is_valid
    }
    group_movements {
        int id PK
        int animal_id FK
        date event_date
        int from_group_id FK
        int to_group_id FK
        string reason
    }
    animal_departures {
        int id PK
        int animal_id FK
        date event_date
        string departure_type "sold|culled|dead|other"
        string reason
    }
```

## 3. Ветеринария и безопасность молока

```mermaid
erDiagram
    animals ||--o{ veterinary_records : ""
    animals ||--o{ milk_restrictions : ""
    veterinary_records ||--o{ milk_restrictions : "vet_record_id"
    users ||--o{ milk_restrictions : "created_by_id"
    animals ||--o{ veterinary_events : "scope = animal"
    technological_groups ||--o{ veterinary_events : "scope = group"

    veterinary_records {
        int id PK
        int animal_id FK
        date event_date
        string diagnosis
        string diagnosis_category
        string treatment
        string medication
        int duration_days
        date end_date
        string outcome
    }
    milk_restrictions {
        int id PK
        int animal_id FK
        int vet_record_id FK
        string medication
        date start_date
        date end_date "NULL = до снятия ветврачом"
        text basis "основание срока (инструкция)"
        string status "active|lifted|cancelled"
        json history
    }
    veterinary_events {
        int id PK
        date event_date
        string event_type "vaccination|exam|treatment|test|other"
        string title
        string scope "animal|group|herd"
        int animal_id FK
        int group_id FK
        int animals_count
    }
    medications {
        int id PK
        string name UK
        int milk_withdrawal_days "только с источником"
        text source
        bool verified
    }
```

`medications` — справочник хозяйства без внешних ключей: срок выведения в нём только подсказывается в форме, ограничение всегда создаёт ветврач.

## 4. Импорт и качество данных

```mermaid
erDiagram
    import_jobs ||--o{ import_source_records : "job_id"
    import_jobs ||--o{ import_errors : "job_id"
    import_jobs ||--o{ animals : "source_job_id"
    users ||--o{ import_jobs : "user_id"
    animals ||--o{ anomaly_records : "animal_id"
    users ||--o{ anomaly_records : "assigned_to / resolved_by"
    animals ||--o{ animal_merges : "source_id"
    animals ||--o{ animal_merges : "target_id"
    users ||--o{ animal_merges : "user_id"

    import_jobs {
        int id PK
        string filename
        string file_hash "SHA-256 книги"
        bool is_demo
        string status "previewed|running|completed|failed|cancelled"
        json preview
        json summary
    }
    import_source_records {
        int id PK
        int job_id FK
        string sheet
        int row_number
        string row_hash "идемпотентность"
        string status "imported|review|skipped|duplicate|error"
        string entity_type
        int entity_id
        json raw
    }
    import_errors {
        int id PK
        int job_id FK
        string level "error|warning|info"
        string code
        string sheet
        int row_number
        text message
    }
    anomaly_records {
        int id PK
        string fingerprint UK
        string code "правило"
        string category
        string severity "critical|high|medium|low"
        string title
        text description
        int animal_id FK
        string status "open|reviewed|resolved|dismissed|obsolete"
        text resolution_note
    }
    animal_merges {
        int id PK
        int source_id FK "дубликат"
        int target_id FK "основная запись"
        string status "done|undone"
        json moved "для точной отмены"
        text note
    }
```

`import_source_records.entity_id` и `anomaly_records.entity_id` — полиморфные ссылки (тип в `entity_type`), без внешнего ключа.

## 5. ML и AI-ассистент

```mermaid
erDiagram
    ml_models ||--o{ ml_predictions : "model_id"
    animals ||--o{ ml_predictions : "animal_id"
    milk_measurements ||--o{ ml_predictions : "measurement_id"
    ml_predictions }o--o| anomaly_records : "anomaly_id"
    ml_predictions ||--o{ ml_feedback : "prediction_id"
    ml_models ||--o{ ml_feedback : "model_id"
    users ||--o{ ml_feedback : "user_id"
    users ||--o{ ai_conversations : "user_id"
    ai_conversations ||--o{ ai_messages : "conversation_id"
    users ||--o{ ai_query_logs : "user_id"

    ml_models {
        int id PK
        string name "yield_forecast|udder_risk|milk_anomaly"
        int version
        string status "training|evaluated|ready|deployed|archived|failed"
        string data_origin "real|synthetic_demo|mixed|empty"
        json metrics
        json gate "проверка качества"
        string artifact_sha256
    }
    ml_predictions {
        int id PK
        int model_id FK
        int animal_id FK
        int measurement_id FK
        date as_of
        float value
        float lower
        float upper
        bool flagged
        json explanation "TreeSHAP"
    }
    ml_feedback {
        int id PK
        int prediction_id FK
        int model_id FK
        string verdict "confirmed|false_positive|data_error|unsure"
    }
    ai_conversations {
        string id PK "UUID"
        int user_id FK
        string title
        json state "структурированный контекст"
    }
    ai_messages {
        int id PK
        string conversation_id FK
        string role "user|assistant"
        text content
        json payload
    }
    ai_query_logs {
        int id PK
        int user_id FK
        text question
        string skill
        float confidence
        json trace "без ключей и строк данных"
    }
```

Файлы моделей (артефакты joblib) хранятся вне БД — в каталоге `ML_ARTIFACT_DIR` (том `ml` в Docker); `ml_models.artifact_sha256` защищает от подмены.

## 6. Пользователи, права и аудит

```mermaid
erDiagram
    users }o--o{ roles : "user_roles"
    users ||--o{ audit_logs : "user_id"
    users ||--o{ background_jobs : "created_by_id"
    users ||--o{ task_marks : "user_id"

    users {
        int id PK
        string username UK
        string full_name
        string password_hash "bcrypt"
        bool is_active
        int token_version "отзыв токенов"
    }
    roles {
        int id PK
        string code UK "zootech|vet|operator|manager"
        string name
    }
    audit_logs {
        int id PK
        int user_id FK
        string action
        string entity_type
        string entity_id
        json meta
        datetime created_at
    }
    background_jobs {
        int id PK
        string kind "seed.import|ml.train|ml.infer|quality.rescan"
        string status "queued|running|done|failed|cancelled"
        string dedupe_key
        int progress
        datetime heartbeat_at
    }
    task_marks {
        int id PK
        string task_key
        string status "done|dismissed"
    }
    app_settings {
        string key PK
        json value
    }
```

Матрица прав (роль → разрешения) хранится не в БД, а в коде: [`backend/app/core/permissions.py`](../backend/app/core/permissions.py). Таблица `roles` нужна для назначения ролей пользователям.

## Ключевые решения

- **Внутренний идентификатор не зависит от бизнес-номеров.** `animals.id` — суррогатный ключ. ИНЖ используется как основной внешний идентификатор только если корректен; инвентарный номер не уникален (номера переиспользуются), поэтому уникальных ограничений на них нет.
- **История идентификаторов.** `animal_identifiers` хранит каждое значение ИНЖ, инв. № и иностранного номера с периодом действия; смена номера закрывает старую запись, а не перезаписывает её.
- **Происхождение каждой строки.** События хранят задание импорта, лист, строку и исходные значения (`raw`), а также результат сопоставления с животным. Неоднозначные события остаются с `animal_id = NULL` и выносятся на ручную проверку.
- **Идемпотентный импорт.** `import_source_records (sheet, row_hash)` и естественные ключи событий не дают повторной загрузке создать дубли.
- **Объединение без потери данных.** Дубликат получает `status = 'merged'` и `merged_into_id`; перенесённые id сохраняются в `animal_merges.moved` для точной отмены.
- **Каскады.** Удаление животного каскадно удаляет его события (`ON DELETE CASCADE`); ссылки на пользователей и задания импорта обнуляются (`SET NULL`), чтобы история не терялась при удалении учётной записи.
- **JSON-поля** (`raw`, `preview`, `summary`, `metrics`, `explanation`, `state`) хранят полуструктурированные данные, которые не участвуют в связях: исходные строки книги, отчёты, метрики моделей.

## Индексы и ограничения

| Таблица | Ограничения и индексы |
|---|---|
| `animals` | PK; UNIQUE `public_token`; индексы `inzh`, `inzh_status`, `inventory_number`, `name`, `birth_date`, `status`, `breed_id`, `current_group_id`, `mother_id`, `father_bull_id`, `merged_into_id`, `needs_review` |
| `animal_identifiers` | индекс `(id_type, value)` — поиск по историческим номерам |
| события (`inseminations`, `calvings`, `milk_measurements`, …) | индексы `animal_id`, `event_date`, `resolution_status`, `source_job_id`; `milk_measurements (animal_id, event_date)` |
| `anomaly_records` | UNIQUE `fingerprint` (одно замечание на факт); индекс `(animal_id, status)` |
| `ml_models` | UNIQUE `(name, version)` |
| `ml_predictions` | UNIQUE `(model_id, measurement_id)`; индекс `(animal_id, model_name, as_of)` |
| `import_source_records` | индекс `(sheet, row_hash)` |
| `audit_logs` | индекс `(action, created_at)` — ограничение попыток входа считается по нему |
| `users`, `roles`, `breeds`, `technological_groups`, `medications` | UNIQUE на `username` / `code` / `name` |

## Миграции

| Ревизия | Содержание |
|---|---|
| `0001_initial_schema` | Пользователи и роли, справочники, животные и идентификаторы, все журналы событий, импорт, замечания, аудит, журнал запросов ассистента, настройки |
| `0002_ml_platform_jobs_merges_medications` | Реестр ML-моделей, прогнозы и обратная связь, очередь фоновых задач, объединение дублей, справочник препаратов, отметки задач, `animals.merged_into_id` |
| `0003_ai_assistant_conversations` | Диалоги и сообщения ассистента, поля трассировки в `ai_query_logs` |

Правила:

- Миграции применяются автоматически при старте контейнера `backend` (`alembic upgrade head`); локально — `python -m alembic upgrade head` из `backend/`.
- Новая модель или поле → новая ревизия (`python -m alembic revision --autogenerate -m "…"`), проверенная вручную. Применённые ревизии не редактируются.
- CI проверяет цикл `upgrade head → downgrade base → upgrade head` на пустой базе.
- Имена таблиц не переименовываются ради косметики: это потребовало бы миграции данных у развёрнутых экземпляров.
