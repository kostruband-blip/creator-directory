# CHECK-08 — исправления shared pipeline и результаты проверки

**Итог: PARTIAL. Исправления реализованы и проверены локально; live acceptance BLOCKED.**
Это не успешный повтор CHECK-08 и не подтверждение production readiness. Полные Python/Node suites остаются красными с теми же именами падений, что и на базе. Противоречие публикационной отчётности оставлено отдельным OPEN-дефектом.

## 1. База и границы работы

- Ветка: `arena/8ef994e3-creator-directory`.
- Неизменённый HEAD: `acc0bf61a930addbf7caa88f0224a075c8875123`.
- Зафиксированный `origin/main`: `ceb7d93b50ed26887e40c045f6df0e4abb6578c4`; локальная ссылка после работы та же.
- Исторический контроль: run `2026-12-28-kids-6-check-08`, checked SHA `cd5c3aa8f7914dc46a0a5d22cd43ee4aa83772b2`. Этот run не выполнялся и не переписывался.
- Commit / push / merge / deploy: **не выполнялись**. Ветка не создавалась и не переключалась; GitHub/Oracle/Vercel не изменялись. Платных API и live crawl не было.
- Исходный рабочий каталог уже отличался от старого HEAD. Собственные изменения выделены сравнением SHA256 с `baseline.json`, а не приписыванием всего `git status` этой задаче. Индекс Git остался побайтно прежним.
- Все изменения этой задачи — внутри `MegaCatalog-v2/`. Изменены 10 существовавших файлов; добавлены 2 Python-файла и этот пакет документации/логов. Ни один исходный файл не исчез.
- Существующий FAQ patch не изменён. Проверены SHA256 36 защищённых/оговорённых файлов, включая весь `src/lib/`, FAQ4, dispatcher, build-full-cards и publish-run-report: без изменений. Файлы профилей также без изменений. Обsolete tests не восстанавливались. Исторические research artifacts, вход CHECK-08, backup и server-status не изменялись.

Подробности: `verification.json`. Исходная карта, составленная до редактирования: `DATA-FLOW.md`.

## 2. Изменённые файлы и назначение

Все пути ниже относительно `MegaCatalog-v2/`.

| Файл | Изменение |
|---|---|
| `research/automatic_pipeline.py` | Единственный владелец direct→proxy fallback; фактические коды и байты; raw archive каждой попытки; безопасные диагностические ошибки; metadata в legacy automatic collector; исключение конфликтующих версий |
| `research/content_validator.py` | target 404 / авторитетный reader Warning 404 → soft_404; проверка challenge/access-denied, proxy source identity; произвольные цифры в exception не HTTP-код |
| `research/gemini_pipeline.py` | Делегирование fetch; production `_collect_run_pages`; ранняя run directory; архив до extraction; usable/rejected materials; version conflicts; provenance во фрагментах claims/evidence; общий classifier альтернатив |
| `research/use_case_agent.py` | Явные official relationship statements; общий classifier; классификация и архивирование свежих fetch, включая отклонённые; фиксация конфликтов; provenance use-case evidence; проверка допустимости cached semantic reuse |
| `research/source_materials.py` **новый** | Read-only fail-closed проверка текущего run: raw index, bytes/SHA, тело, representation, HTTP/content eligibility, version/quote binding и конфликты |
| `research/semantic_verifier.py` | Проверка источников до чтения cached assessments и до model call; передача version provenance |
| `research/editorial_writer.py` | CLI передаёт редактору только entailed claims с проверенными источниками текущего run |
| `tests/test_check08_flow.py` **новый** | 23 integration/unit tests, включая настоящий `process_one` с mocked urllib, positive/negative alternatives, reuse/integrity, четыре профиля |
| `tests/test_automatic_pipeline_fetch.py` | Обновлены контрактные ожидания soft_404/null URL/sanitized error; добавлено исключение обеих конфликтующих версий |
| `tests/test_source_validation.py` | Тот же запрет evidence при 404 с новым статусом; fallback tests перенесены на низкоуровневый transport mock вместо второго retry-слоя; запрет inferred HTTP-кода из обычной строки |
| `tests/test_sections_and_report.py` | Конфликт canonical URL теперь исключает обе версии, а не молча оставляет первую; 404 остаётся unusable |
| `tests/test_fix_evidence_01.py` | Три verifier tests теперь создают реальный архив/metadata fixture перед проверкой прежних semantic/diagnostic expectations; новый gate не замокан и не отключён |

`docs/check08-fix/`: исходный checksum manifest, prechange map, настоящий отчёт, результаты/логи проверок. Новые временные тестовые материалы и bytecode размещались внутри разрешённого каталога; постоянные cache datasets в Git не добавлялись. Неудачные промежуточные логи этой задачи удалены; исторические артефакты не очищались.

## 3. Data flow и контракты после изменений

### HTTP и eligibility

`urllib → automatic_pipeline.fetch_page → gemini_pipeline._fetch_with_fallback → _collect_run_pages → classify_page → archive → usable source pool → exact quote checks → alternative classifier → dossier/bundle`.

- Gemini wrapper больше не повторяет fallback. На один logical fetch — не более одной direct и одной proxy попытки.
- `target_http_status` — код direct transport; `proxy_http_status` — отдельный код proxy transport. Connection error без фактического кода даёт `null`, а не 403/404 из произвольных цифр. Для совместимости остаётся узкий legacy adapter строки `HTTP Error NNN:`; реальные urllib errors используют `.code`.
- `final_url` — полученный direct URL или reader preamble metadata. Отсутствие metadata — `null`, не исходный URL по догадке. Неизвестная/неподтверждённая proxy identity не даёт evidence. Консервативная same-host проверка может потребовать ручной проверки легитимного cross-domain redirect.
- Target 404 или системный `Warning: Target URL returned error 404` в reader preamble даёт `usable=false`, `content_status=soft_404` до extraction. Logical page учитывается один раз, независимо от числа attempts.
- Статья об HTTP 404 не становится soft-404 только из-за упоминания числа. 403→proxy200 с содержательным, привязанным к источнику телом допускается; challenge/access-denied исключаются.
- Ошибки сохраняются безопасным типом/кодом, не произвольным exception repr с потенциальными credentials.

### Materials, версии и evidence

Primary Gemini run сохраняет `source-materials.json`, `rejected-source-materials.json`, `report.json` и raw archive. Даже при отсутствии usable pages отчёт сохраняется, а extraction/quote checking не вызываются.

Materials содержат `request_id`, `run_id`, `requested_url`, nullable `final_url`, `target_http_status`, `proxy_http_status`, `content_status`, `usable`, `reason`, `source_type`, `content_type`, `raw_http`, `body_sha256`, `material_id`, `via`, `attempts`, URL и текст. `reason` фиксирует причину исключения; отклонённое содержимое — диагностика, не pool источников.

Разные версии одной canonical URL не перезаписываются: тела сохранены отдельно, версии помечены `source_conflict`, обе исключены. Identical-content duplicates также диагностические. Eligibility в raw index относится к моменту получения/первичной классификации; окончательные конфликты отражаются в materials/rejected/report. Read-only reuse учитывает окончательные исключения и не повышает ранее rejected material обратно в usable.

Claim `evidence_spans` несут run/request/material/body/raw reference и координаты фрагмента. Bundle evidence дополнительно получает `material_fragments`: связь не ограничена URL. Отрицательные alternative decisions выполняются до добавления их snippets.

Legacy automatic collector сохраняет попытки в `ITEM/automatic-runs/RUN/raw-http/`; его прежние dossier/bundle/report paths сохранены. Use-case collector записывает отдельные `use-case-fetch-results.json` и `use-case-source-materials.json`, сохраняя eligibility и raw/version references и не заменяя первичный `source-materials.json`.

### Raw archive

- `raw-http/index.jsonl` и совместимый `raw-http/raw-http-manifest.jsonl` — append-only индексы attempts.
- Запись содержит run/request/attempt ID, requested/final/transport URL, via, фактический attempt status и отдельные logical target/proxy codes, allowlisted headers, content type/charset, число сохранённых bytes, полный 64-hex SHA256, body file, время, длительность, outcome/error/fallback reason и первичную eligibility.
- SHA считается по тем же bytes, которые записаны в body file; это не decode→encode round trip. Body creation использует существующие atomic/durability primitives; DurabilityError в primary collector не маскируется под network failure.
- Headers allowlisted; Cookie/Set-Cookie/Authorization/API-key/custom credential headers не сохраняются. Тест включает отрицательные проверки их отсутствия.
- Ограничение чтения остаётся 1.5 MB; при превышении сохраняются полученные ограниченные bytes с `body_truncated=true`, без заявления, что это полное тело ответа. Такие материалы не допускаются к reuse.
- Legacy string adapters явно отмечаются `legacy_utf8_text`, не выдаются за response bytes. Старые 12-character SHA archives не мигрируются и не становятся надёжным основанием свежих claims.

### Reuse / cache / resume

Main Gemini collection всегда загружает новые страницы и создаёт новый run. Production reuse в semantic verifier и editorial CLI требует проверяемые текущие raw bytes, полный SHA256, принадлежность run, совпадение material text и HTTP/content eligibility. При достаточных данных metadata восстанавливается только из единственной подходящей записи текущего run; неоднозначность, отсутствие body, short SHA, explicit rejection, конфликт или cross-run mismatch исключают материал.

Claims проверяются по evidence excerpts и version-bound fragments, а не только по URL. Старые cached `entailed` assessments не обходят проверку источников. При непроверяемом источнике semantic verifier останавливается до model call с `source_materials_unverified: refetch required before semantic reuse`. Use-case reuse дополнительно требует соответствия свежих и сохранённых body hashes и привязки claim ID/quote/source. Старые материалы не переписываются ради прохождения нового gate.

`scripts/replay_run_check.py` и `scripts/independent_semantic_recheck.py` не менялись: это диагностические readers исторических artifacts, не production refetch и не доказательство пригодности старого материала для нового claim. Отдельный ручной producer `koshorts_gemini_run.py` не модернизирован и не использован как замена acceptance; старые bundles без проверяемой provenance fail closed в обновлённом semantic reuse.

### Alternatives

Основной Gemini claim-loop и use-case agent используют один `classify_alternative`.

Явные product/parent/feature/white-label/partner-program statements на usable official/docs/pricing sources дают причины `same_company_product`, `own_feature`, `white_label`, `partner_program` и сохраняемое relationship evidence. Общий parent требует отдельных связанных утверждений о обоих продуктах. При недостатке данных — `ownership_unverified` / `independence_unverified`, а не выдуманное владение. Integration, категория, похожее название или общий vendor/партнёр сами по себе не основание для same-company rejection. Name blacklist отсутствует.

Тесты включают DragonBox/Poio/Drops/Kahoot! Kids/Kahoot! Academy с синтетическими явными ownership statements; это не результаты реального исследования этих продуктов. Negative tests сохраняют независимую альтернативу, в том числе со сходным именем и интеграцией, и принимают то же имя при другом явно указанном владельце. Отдельный integration test подтверждает вызов classifier именно из primary Gemini pipeline. Парсер намеренно консервативный и не является универсальным определителем корпоративного владения: нераспознанные формулировки остаются непроверенными.

## 4. Команды и фактические результаты

Запуск из `MegaCatalog-v2/`, если не оговорено другое. Для Python установлен `PYTHONPATH` на этот каталог, `PYTHONDONTWRITEBYTECODE=1`, `TMPDIR` внутри `node_modules/.cache/check08/tmp`. Полные logs рядом с отчётом. Строка `COMMAND_EXIT` записана wrapper после получения настоящего subprocess return code, не выводится из успешного `tail`.

### CHECK-08 integration/unit

`python3 -u -m unittest discover -s tests -p test_check08_flow.py`

Буквальный хвост `check08-final.log`:

```text
Ran 23 tests in 0.238s

OK

COMMAND_EXIT=0
```

Покрыто: production process_one с direct404→proxy200 Warning→soft404→ноль источников/claims и counter=1; 403 real/challenge; неизвестный direct status; обычная статья404; nullable final URL; полные статусы при двух ошибках; raw bytes/64SHA/headers/run linkage; integrity/reuse/cache refusal; версии; durability; primary alternatives и четырёхпрофильный positive flow.

### Полный Python suite

`python3 -u -m unittest discover -s tests`

Буквальный хвост `python-final.log`:

```text
Ran 547 tests in 8.983s

FAILED (failures=1)

COMMAND_EXIT=1
```

546 PASS, 1 FAIL: `test_r415_item_identity_and_unique_canonical_source_urls`. На воспроизведённой исходной базе — 523 tests, то же 1 FAIL. Добавлено 24 теста: 23 в новом модуле и 1 в automatic-fetch модуле. Имена ошибок/падений совпадают с базой; это не утверждение, что весь suite зелёный.

### Полный Node suite

`node --test tests/*.test.mjs`

Буквальный хвост `node-final.log`:

```text
# tests 159
# suites 0
# pass 151
# fail 8
# cancelled 0
# skipped 0
# todo 0
# duration_ms 3953.691916

COMMAND_EXIT=1
```

На исходной базе с сохранённым FAQ patch — те же 159 tests / 151 PASS / 8 FAIL. Полный список совпадающих имён в `verification.json`: 2 build-static-site, 1 R7-08 Claim reference integrity, 5 stage14-site-generator. Защищённые контракты не ослаблялись для получения PASS.

### FAQ

`node --test tests/faq-sanitize.test.mjs tests/draft-faq-journal.test.mjs`

`faq-final.log`: 24 tests / 24 PASS / 0 FAIL, `COMMAND_EXIT=0`. SHA256 FAQ4 совпадают с исходными.

### Syntax и diff

Из repository root: `python3 -m py_compile "${paths[@]}"`, где `paths` получен `find MegaCatalog-v2` для всех `.py`, исключая `node_modules` и `__pycache__`; `PYTHONPYCACHEPREFIX` внутри разрешённого ignored cache.

Буквальная итоговая строка `py-compile-final.log`:

```text
python3 -m py_compile: files=59 exit=0
```

Из repository root: `git diff --check`.

Буквальная итоговая строка wrapper в `diff-check-final.log` (сама команда не вывела замечаний):

```text
git diff --check: exit=0
```

Так как некоторые starting files уже были untracked относительно старого HEAD/index, дополнительно проверены trailing whitespace во всех фактически изменённых Python-файлах и новых Python-файлах: 0 замечаний. `verification.json` также подтверждает прежний HEAD/main/index, отсутствие удалённых starting files, допустимый каталог изменений и неизменность protected/FAQ/profile files.

### Как воспроизведена база

Read-only `git archive ceb7d93b50ed26887e40c045f6df0e4abb6578c4` распакован во временную директорию внутри `MegaCatalog-v2/`; поверх скопированы только четыре неизменённых файла существующего FAQ patch. Ветка/index не менялись. После baseline suites эта новая временная директория удалена. Итоги: `baseline-python-final.log` и `baseline-node-final.log`.

Первая попытка держать baseline под `node_modules/.cache` была недостоверной для сравнения: Node запрещает type stripping TypeScript под `node_modules`. Она не использована для итоговых counts; исправленное baseline сравнение проведено вне `node_modules` и дало указанные выше результаты.

## 5. Воздействие на профили и live acceptance

| Профиль | Файлы профиля | Production process_one с mocked HTTP/model + raw/evidence reuse | Полный live workflow |
|---|---|---|---|
| kids-products | без изменений | PASS | BLOCKED / NOT RUN |
| kids-stories | без изменений | PASS | BLOCKED / NOT RUN |
| music | без изменений | PASS | BLOCKED / NOT RUN |
| saas | без изменений | PASS | BLOCKED / NOT RUN |

Это проверка общей source/claim цепочки с фактически загруженными profile configs и подменёнными transport/model, не генерация полноценных карточек и не публикация. Общие фиксы не содержат product/profile-specific веток.

**Live external шестикарточный flow: BLOCKED / NOT RUN.** Sandbox outbound allowlist не включает целевые сайты и reader proxy; платные model/API вызовы запрещены условиями задачи. Не заявляется, что выполнена попытка реального crawl или оплачен какой-либо API.

- BitDegree — BLOCKED.
- BusyKid — BLOCKED.
- Cosmic Kids Yoga — BLOCKED.
- Bark Jr — BLOCKED.
- DragonBox — BLOCKED.
- Hopscotch — BLOCKED.

Не выполнены реальный CHECK-08 rerun, live all-profile processing, сравнение новых реальных карточек с историческим CHECK-08, production/external verification, Human Review и публикация. Unit/integration fixtures и baseline suites не заменяют эти результаты. Исторические «24 warnings» / «130 missing final_url» не пересчитаны и не объявлены устранёнными в старых artifacts.

## 6. Отдельный OPEN-дефект публикационной отчётности

`AUTO_APPROVED` / `approved_count` описывают прохождение предыдущих автоматических стадий, но могут сосуществовать с `awaiting subsequent Human Review` и `readyForPublication=false`. Их нельзя представлять как approval на публикацию.

Статус: **OPEN**, не исправлялся в этой задаче согласно последнему сужению scope. Quality Gate, Publication Gate, Human Review, `src/lib/`, `hasLimitCaveat`, end hooks build-full-cards, `_site_origin()`, `MC_SITE_TITLE` и sticky logic не изменены. Для исправления reporting semantics нужен отдельный согласованный scope; нельзя решать его обходом защищённых gates.

## 7. Остаточные ограничения

1. Обязательное внешнее live acceptance не выполнено; итог остаётся PARTIAL/BLOCKED, а не COMPLETE.
2. Один baseline Python FAIL и восемь baseline Node FAIL остаются OPEN; исправления этих защищённых/посторонних проблем не входят в задачу.
3. Исторические short-hash / text-only / неполные archives read-only и ограничены: они требуют refetch или более полной доказуемой provenance, не автоматического «upgrade».
4. Reader ownership/source validation намеренно fail closed. Универсальный parsing корпоративных структур и всех вариантов reader формата не заявляется.
5. Diagnostic replay/recheck и ручной collector не выданы за модернизированный live production workflow. Новые semantic gates могут остановить старые incomplete bundles — это ожидаемый запрос refetch, а не повод обходить проверку.
6. Byte limits/truncation явно диагностируются; полный 64SHA означает SHA сохранённых bytes, не доказательство получения неограниченно большого полного ответа.
7. Многофайловая запись двух JSONL aliases не является общей транзакцией. Ошибки сохранения не дают пригодного fresh material; durable filesystem failures primary collector не превращает в успешный extraction.

**Коммитов нет. Никакая production готовность и публикация не подтверждены.**
