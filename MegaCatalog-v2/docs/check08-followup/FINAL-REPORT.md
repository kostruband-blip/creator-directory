# CHECK-08: публикационная отчётность и проверка сохранённых реальных данных

## Итог

**PARTIAL — не полное выполнение ТЗ.** Выполнен офлайн-проход доступной production-связки по сохранённым данным всех шести карточек. Исправлена отчётная трактовка автоматического/окончательного допуска; защищённые gates не изменены. Новые live fetch/model calls и Human Review не выполнялись. Полные suites сохраняют прежние baseline-падения.

Этот отчёт дополняет, но не переписывает `../check08-fix/FINAL-REPORT.md`: прежний отчёт описывает предыдущую стадию, когда реальные CHECK-08 bodies ещё не были получены. В новом уточнённом ТЗ публикационная отчётность возвращена в scope, а offline saved-data run прямо разрешён.

## 1. База и разделение изменений

- База `origin/main`: `ceb7d93b50ed26887e40c045f6df0e4abb6578c4`.
- Закреплённая ветка: `arena/8ef994e3-creator-directory`.
- HEAD до/после: `acc0bf61a930addbf7caa88f0224a075c8875123`.
- Исходный снимок CHECK-08: `cd5c3aa8f7914dc46a0a5d22cd43ee4aa83772b2`, run `2026-12-28-kids-6-check-08`.
- `baseline.json` зафиксирован перед правками этой стадии. Он включает уже присутствовавшие незакоммиченные CHECK-08/FAQ изменения. Они не приписываются этой стадии повторно.
- Индекс Git неизменён. Создание/переключение веток, worktree add, commit, push, merge, deploy не выполнялись.
- GitHub использовался только на чтение. `server-status` не изменялся; его исторический снимок читался по точному SHA. Скрипт `publish-run-report.py` **не запускался**, поскольку его delivery-часть делает Git/remote mutations. Проверена его чистая отчётная функция и изменён вызов этой функции.
- Все изменения — внутри `MegaCatalog-v2/`. Исходные research artifacts и CHECK-08 inputs не переписывались. Предыдущий отчёт сохранён побайтно.

`verification.json`: 35 защищённых/оговорённых файлов неизменны, включая весь `src/lib/`, FAQ4, dispatcher и build-full-cards; профили неизменны. SHA256 исходного состояния и точные списки — в manifest/verification.

### Файлы, изменённые именно на этой стадии

Пути относительно `MegaCatalog-v2/`.

| Файл | Причина |
|---|---|
| `research/source_materials.py` | Добавлен read-only CLI для существующего trusted_claim_ids: отчётный Node adapter получает результат общего source validator, не создаёт собственную проверку HTTP/evidence |
| `scripts/export-approved-dataset.mjs` | Разделены autoApprovedCount/approvedCount; добавлен Publication Gate status; facts только из повторно проверенных claims; исправлен reader CardVersion.claimIds; удалена повторная заливка facts из cached entailed без provenance |
| `scripts/publish-run-report.py` | approved_count/approved_slugs строятся общим reporting helper, а не количеством автоматических candidates; deployment не означает approval |
| `scripts/batch_maintainer.py` | Те же счётчики допуска; удалена peer-инъекция synthetic alternatives без evidence; отдельно среднее число facts для candidates и окончательно одобренных |
| `scripts/suggest_tabs.py` | Локальный курсор переименован в automatic_candidate_cursor с чтением прежнего state; он больше не называется approved_count. Изменены подписи candidate stage, не правила допуска |

### Новые production/recheck/test файлы

| Файл | Назначение |
|---|---|
| `research/publication_reporting.py` | Чистый Python summary: missing/legacy/непривязанный к версии gate не даёт final approval |
| `scripts/publication-status.mjs` | Reporting adapter существующего защищённого evaluatePublicationGate, без дублирования его admission policy |
| `scripts/review-saved-publication.mjs` | Read-only orchestration существующих source validator, fact-checker, composer (recheck), SEO, Quality и Publication Gate; Human Review читается, не генерируется |
| `scripts/recheck-saved-snapshot.py` | Offline saved-response adapter и orchestration реальных production functions для сохранённых bodies/claims/use-cases; без live/model вызовов |
| `tests/publication-status.test.mjs` | 7 новых tests: Human Review missing/approve/reject/revise, сохранение опубликованной версии, counter parity, deployment separation и production exporter cached-evidence regression |
| `tests/test_publication_reporting.py` | 4 новых tests: legacy/malformed status, missing/corrupt saved response, отсутствие peer alternative injection и shared maintainer counts |

`docs/check08-followup/` содержит prechange flow map, baseline, acquisition helper, GitHub tree/input manifests, реальные derived recheck outputs, comparisons, observation/verification JSON, логи и этот отчёт. `download-inputs.py` — вспомогательная read-only загрузка точного GitHub snapshot, не production crawler.

## 2. Первопричины и контракты

Карта: `DATA-FLOW.md`; предыдущий shared HTTP/source fix описан в `../check08-fix/FINAL-REPORT.md`.

1. `run-draft-pipeline.mjs` заканчивает автоматические SEO/Quality/indexability стадии статусом AUTO_APPROVED. Защищённый Quality Gate уже прямо говорит, что Human Review следует позже. Этот FAQ4-файл не изменён.
2. Exporter ранее считал все AUTO_APPROVED records окончательно approved; status reporter повторял этот count. Теперь final approvedCount/approved_count требует положительного результата существующего Publication Gate, Human Review, verified sources, indexability и совпадения run/version.
3. Exporter имел второй обход: после построения facts он заново заполнял их всеми cached entailed claims. Этот путь удалён; нет обхода повторной валидации источников.
4. В CardVersion используется `claimIds`, а не только optional sections[].claimIds. Старый reader давал пустой facts, после чего cached refill маскировал проблему. Reader исправлен без изменения protected contracts.
5. Найден ещё один генератор неподтверждённых альтернатив: maintainer превращал соседей каталога в alternative facts. Теперь при отсутствии evidence ничего не добавляет; исследования остаются в общем evidence-based classifier.
6. Локальный cursor suggest_tabs не был публикационным допуском. Новое имя отражает назначение; старое state читается для совместимости, но новые state не записывают этот cursor как approved_count.

### Отчётные поля

- `automaticApproved`: пройдены автоматические стадии, не окончательное разрешение.
- `humanReview`: pending / approved / rejected / revisions_requested / conflicting; при invalid input — not_verified.
- `stage`: awaiting_human_review / awaiting_corrections / rejected / ready_for_publication / published.
- `readyForPublication`: строго итог существующего Publication Gate плюс source/indexability validation. Не выводится из AUTO_APPROVED или deployment.
- `published`: наблюдаемый item.publishedVersionId совпадает с текущей CardVersion. Readiness и publication — разные сведения.
- `previousPublishedVersionId`, `nextPublishedVersionId`: при REVISE/REJECT старый published pointer сохраняется; это проверено вызовом настоящего protected gate, не его копией.
- `autoApprovedCount` / `auto_approved_count` отделены от `approvedCount` / `approved_count`; последний — число окончательно допущенных уникальных slug.
- `publicationStatus` содержит привязку runId/CardVersion и результат gate. Legacy dataset без проверяемой записи не получает approval автоматически.
- В exported facts сохраняются evidence/material fragment references. Поля quote/sourceUrl и excerpt/url однозначно указывают на тот же первый excerpt/source для совместимости.

**Граница:** `auto-approved-dataset.json` остаётся датасетом автоматических candidates, а не заменой production release. Это явно записано в `datasetStage`. Legacy `draft-report.publishable` в неизменённом writer по-прежнему относится к автоматической стадии; авторитетный финальный флаг — `publicationStatus.readyForPublication`. Нельзя использовать прежний draft flag или само присутствие в candidate dataset для публикации. Production deployment/release и внешние потребители в этой задаче не запускались; их трактовка legacy flags требует отдельной operational verification.

## 3. Что проверено на реальных данных

### Источник

Точный GitHub snapshot `cd5c3aa8…` доступен, хотя Git-объекта не было в локальном clone. Read-only GitHub tree API и codeload позволили получить сохранённые JSON и bodies, не изменяя refs/index.

- `snapshot-tree.json`, `input-manifest.json`: источник и hashes полученных файлов.
- Выбраны данные только шести requested карточек и соответствующие target-site HTTP rows; unrelated model/API archive rows не использовались.
- Исходные файлы — в ignored cache `node_modules/.cache/check08-followup/input/`; ключевые исходные JSON дополнительно сохранены рядом с derived outputs под именами `*-before.json`. Повторная загрузка — `python3 docs/check08-followup/download-inputs.py` из `MegaCatalog-v2/`.
- Исторический index содержит 12-char SHA, но не содержит headers/run_id. Он не переписан как якобы полноценный новый archive. Проверены существующие размер/prefix; отдельный `observed_sha256` относится к реально прочитанным bytes этой проверки.

### Выполненный путь

Saved HTTP bytes/status → настоящий `automatic_pipeline.fetch_page` → настоящий Gemini `_collect_run_pages` / content_validator / raw writer → usable/rejected materials → `_match_claim_spans` / trusted_claim_ids → существующие use-case/alternative validators → protected fact-checker/composer/SEO/Quality/Publication functions → derived comparison/reports.

- urlopen заменён адаптером **реальных сохранённых ответов**, не придуманными success/error fixtures. Неизвестного ответа нет — фиксируется missing, а не генерируется новый.
- Socket/network заблокированы на время collection. Никаких обращений к исходным сайтам или платным моделям.
- Все 130 URL из исходных fetch_results проверены. Для offline recheck локально поднят только fetch budget до числа сохранённых URL, чтобы проверить архив целиком; production limit не менялся. HTML-discovery не выдавался за новый live discovery.
- Архив содержит повторы URL. Для logical replay используется последний сохранённый ответ не позже original fetched_at; дополнительно проверено точное whitespace-normalized совпадение selected body text с original source-materials и URL identity. Не совпавшая версия исключается как source_version_unverified.
- `archived-attempts-check.json` фиксирует и остальные URL/time кандидаты из архивного index. Их принадлежность исходному request_id не выдумывается: его в старом index нет.
- Проверены **357** архивных записей-попыток: 0 missing/size/prefix integrity failures. Это URL/time candidates, не заявление, что восстановлена изначальная однозначная цепочка всех request IDs.
- Derived archive: **208** actual saved-response attempts, SHA64/bytes/body-file проверены повторным чтением, 0 ошибок. Добавлены origin_snapshot_sha и явные historical_headers_available=false/metadata_origin. Content-Type для transport adapter взят из старого index, не объявлен восстановленным набором original response headers.
- Новый semantic model не вызывался. Сохранённые assessments использовались только после повторной source/quote validation и отмечены как historical, не новые verdicts.
- Human Review в доступных saved files отсутствует. Никаких human approvals не создано.
- Recheck оценивает protected functions на original snapshot evaluation time, не утверждает текущую актуальность будущих/исторических volatile facts.

### Результаты по карточкам

`claims после` — claims с сохраняющейся проверяемой source/quote support. Это не равно supportedCount: semantic assessments могут быть inconclusive.

| Карточка | Sources до→после | Claims до→после | Recorded supported→rechecked supported | SEO / QG | Итог recheck |
|---|---:|---:|---:|---|---|
| BitDegree | 12→4 | 13→13 | 13→13 | APPROVE / APPROVE | awaiting_human_review |
| BusyKid | 4→3 | 27→23 | 25→22 | APPROVE / APPROVE | awaiting_human_review |
| Cosmic Kids Yoga | 14→3 | 17→12 | 13→9 | REVISE / REVISE | awaiting_corrections |
| Bark Jr | 8→4 | 12→12 | 11→11 | REVISE / REVISE | awaiting_corrections |
| DragonBox | 12→9 | 15→5 | 12→5 | REVISE / REVISE | awaiting_corrections |
| Hopscotch | 4→2 | 5→5 | 5→5 | REVISE / REVISE | awaiting_corrections |

Для всех шести: Human Review pending/MISSING, Publication Gate REVISE, readyForPublication=false. Опубликованными по deploy не объявлены.

Итого: **54→25 materials, 89→70 claims, 79→65 supported claims**. Новых model-derived claims не создавалось; нового semantic approval не выдавалось. Полные ID/причины потери поддержки — `dropped-claims.json` и claims before/after каждой карточки.

### 404 и трассировка

`observations.json`:

| Карточка | Original warning404 materials | После |
|---|---:|---:|
| BitDegree | 8 | 0 |
| BusyKid | 1 | 0 |
| Cosmic Kids Yoga | 10 | 0 |
| Bark Jr | 3 | 0 |
| DragonBox | 2 | 0 |
| Hopscotch | 0 | 0 |

Итого **24→0** таких материалов в usable pool. В данном точном snapshot у Hopscotch warning404 materials не обнаружены; результат не подгоняется под формулировку, что они были во всех шести.

- BitDegree `/about`: сохранённый direct **404**, последующий proxy **200**, soft_404, usable=false; исходный 404 не стал 403. Исторический архив также содержит промежуточный proxy403 — он виден в archive checks, а не подменяет direct status.
- В derived fetch_results ключ final_url присутствует во всех **130** записях. **20** значений null честно обозначают неизвестный final URL.
- Всего классифицировано **71** logical soft_404 URL. Это не то же число, что 24 загрязнённых original materials: среди 130 fetch URL были и другие ошибки/попытки, раньше не попавшие в usable materials. Counter не увеличивается за каждую direct/proxy попытку отдельно.

### Alternatives

У DragonBox 10 прежних alternative-claims не прошли повторную проверку. Для Poio/Drops/Kahoot! Kids/Kahoot! Academy дополнительно вызван общий classifier по доступным validated official pages. Это audit candidate inputs из ТЗ, не production blacklist.

- Poio, Drops, Kahoot! Academy: independence_unverified.
- Kahoot! Kids: not_comparable / unverified — достаточного проверяемого сохранённого excerpt для этого кандидата не найдено.
- Ни один результат не подменён бездоказательным same_company_product. Исторические навигационные ссылки и совместные упоминания не выданы за юридическое владение.
- Полное установление актуальных организационных/коммерческих связей всех четырёх продуктов **не выполнено**: требуется достаточный официальный evidence. Это остаётся NOT VERIFIED/BLOCKED для нового внешнего исследования.
- Независимые альтернативы проверены положительными/отрицательными regression tests предыдущего этапа; в этом saved snapshot успешного нового реального независимого кандидата не заявляется.
- Use cases проверены существующим validator; отсутствие нового semantic verifier не заменено lexical approval. Результаты и причины — в use-cases.json каждого recheck.

## 4. Publication reporting на реальных saved outputs

Production exporter запущен только на sandbox-копии derived recheck data. MC_DATA/MC_EXPORTS_DIR указывали на `node_modules/.cache/check08-followup/export-test`, без production writes.

`exporter-real-data-result.json`: три исторических AUTO_APPROVED candidates, **approvedCount=0** и **approved_count=0**. BitDegree сохранил 13 revalidated facts. Для BusyKid/Cosmic Kids старые immutable draft CardVersions ссылаются на потерявшие поддержку claims: exporter не переписывает старую версию и не возвращает cached facts; они требуют recomposition/corrections. Поэтому результат exporter старой CardVersion и diagnostic recompose BusyKid закономерно различается; final publication approval в обоих случаях отсутствует.

`review-saved-publication` и publication-status tests проверяют human APPROVE/REJECT/REVISE и сохранение previous published pointer через существующий protected gate. Это tests с review fixtures, не Human Review реальных шести карточек. Actual production published pointers этих карточек из deployment status не выводились. Не заявляется, что состоялось сохранение/обновление живого release.

## 5. Команды и реальные результаты

Логи — рядом с отчётом. Python запускался с PYTHONPATH на `MegaCatalog-v2`, PYTHONDONTWRITEBYTECODE=1, TMPDIR внутри разрешённого ignored cache. Wrapper записывает настоящий subprocess exit code, а не exit успешного tail.

### Офлайн real-data recheck

Из repository root:

```bash
PYTHONPATH="$PWD/MegaCatalog-v2" PYTHONDONTWRITEBYTECODE=1 python3 MegaCatalog-v2/scripts/recheck-saved-snapshot.py --input MegaCatalog-v2/node_modules/.cache/check08-followup/input/latest/kids-products --out MegaCatalog-v2/docs/check08-followup/recheck-all
```

`recheck-all.log`: 6 карточек, весь перечень 130 URL, `COMMAND_EXIT=0`. Это успешное исполнение доступного offline orchestration, **не APPROVE шести карточек и не live run**.

### Полный Python suite

Из `MegaCatalog-v2/`: `python3 -u -m unittest discover -s tests`.

Буквальный хвост `python-final.log`:

```text
Ran 551 tests in 12.131s

FAILED (failures=1)

COMMAND_EXIT=1
```

550 PASS, 1 прежний FAIL: test_r415_item_identity_and_unique_canonical_source_urls. До этой стадии было 547 tests с тем же 1 FAIL; на pinned base + сохранённом FAQ patch — 523 tests с тем же 1 FAIL. Добавлено 4 новых Python tests; старые expectations этой стадией не изменялись.

### Полный Node suite

Из `MegaCatalog-v2/`: `node --test tests/*.test.mjs`.

Буквальный хвост `node-final.log`:

```text
# tests 166
# suites 0
# pass 158
# fail 8
# cancelled 0
# skipped 0
# todo 0
# duration_ms 7045.790985

COMMAND_EXIT=1
```

Все 8 failing names совпадают с baseline: 2 build-static-site, 1 R7-08 Claim integrity, 5 stage14-site-generator. До этой стадии было 159 tests / 8 FAIL; добавлено 7 tests, все проходят. Protected contracts ради PASS не менялись.

### Целевые проверки

- `node --test tests/publication-status.test.mjs`: **7/7 PASS**, COMMAND_EXIT=0.
- `python3 -u -m unittest discover -s tests -p test_check08_flow.py`: **23/23 PASS**, COMMAND_EXIT=0; включает настоящие collection functions с mocked transport и четыре фактически загруженных profile configs.
- `node --test tests/faq-sanitize.test.mjs tests/draft-faq-journal.test.mjs`: **24/24 PASS**, COMMAND_EXIT=0; FAQ4 byte-identical.

### Syntax / diff

Из repository root: `python3 -m py_compile "${paths[@]}"`, paths — все .py внутри MegaCatalog-v2 кроме node_modules/__pycache__; PYTHONPYCACHEPREFIX внутри ignored cache.

```text
python3 -m py_compile: files=63 exit=0
```

`git diff --check` не вывел замечаний; буквальная итоговая строка wrapper:

```text
git diff --check: exit=0
```

Имена baseline failures сравнены машинно с прежними подтверждёнными pinned-base logs; verification.json содержит true для обоих сравнений. Отдельно проверены 208 derived bodies и разрешённые границы изменений. Известные credential patterns (Google API key / GitHub token / private key) в новых данных/коде не обнаружены; значения секретов не печатались. Это не утверждение универсального DLP для произвольного HTML.

## 6. Остальные профили

| Профиль | Общие затронутые компоненты | Проверка | Совместимость / cache / миграция |
|---|---|---|---|
| kids-products | source validator, exporter/reporting, alternatives/maintainer | real saved CHECK-08 + shared profile regression | Старый AUTO_APPROVED не final approval; непроверяемый raw требует refetch; originals не мигрировались |
| saas | те же shared components | shared production collector regression | Те же правила, без product/profile blacklist; legacy cached entailed не восстанавливает facts |
| kids-stories | те же shared components | shared production collector regression | Additive report fields; legacy cursor читается; protected gate schema неизменна |
| music | те же shared components | shared production collector regression | Та же fail-closed совместимость; полный real all-stage run не выполнялся |

Для последних трёх профилей **не заявляется реальный полный publication flow**. Profile JSON без изменений. AUTO_APPROVED сохраняет automatic-stage значение; consumers, ранее трактовавшие approvedCount как число автоматических candidates, должны перейти на autoApprovedCount. Миграция старых research artifacts и backfill фиктивных headers/run IDs не выполнялись.

## 7. Что заблокировано / не проверено / OPEN

**Фактически выполнено:** shared исправления предыдущего этапа сохранены; reporting callers и maintainer исправлены; реальные сохранённые inputs получены read-only; offline chain проверена для всех шести; derived reports сохранены.

**Проверено тестами:** HTTP/evidence/alternatives regression 23 tests, публикационная семантика 7 Node tests и 4 новых Python tests, FAQ24; compile/diff и integrity checks.

**Проверено на реальных сохранённых данных:** 130 logical URL, 357 archived attempt candidates, source/quote/version revalidation, existing claims, use-case/alternative validation, recomposition, SEO/Quality/Publication Gate, candidate exporter и отчётные counts. Original assessments — только исторические, не новый model verdict.

**BLOCKED / не выполнялось:** live target fetch и URL discovery за пределами сохранённого списка, новые claim extraction/semantic/model calls (сеть/запрет paid API), настоящий Human Review, deploy/remote publication. Ограничение sandbox разрешает GitHub/npm/PyPI, но не целевые сайты/reader proxy; фиктивные live ответы не использованы.

**Остаётся OPEN / NOT VERIFIED:**
1. Полные suites не зелёные: 1 Python + 8 Node baseline failures. Поэтому критерий «все регрессии пройдены» не выполнен.
2. Отсутствующие original headers/run_id/полные hashes нельзя восстановить задним числом. Наблюдаемые полные hashes и derived run metadata явно отделены от исторических.
3. Original request IDs отсутствуют: точное соответствие всех исторических retries исходной logical operation не доказано; replay policy и все URL/time candidates сохранены, неоднозначные material versions исключены.
4. Реальная независимость/ownership каждого DragonBox candidate не доказана полностью; uncertainty не заменена утверждением о принадлежности компании.
5. Старые draft-report flags, candidate dataset и внешние consumers требуют корректной stage-aware трактовки; live operational integration не проверялась. Никакая готовность к production/deploy не заявляется.
6. Реальных Human Review нет; ни одна из шести карточек не получила финального допуска. Предыдущие опубликованные версии проверены на сохранение contract tests, не через изменение живого release.
7. Indexability из original draft отдельно не пересчитывалась новым редактором; SEO/Quality функции вызваны на recomposed checked claims, а historical editorial не выдан за новую model generation.

**Не считать задачу полностью принятой. Коммитов и deployment нет.**
