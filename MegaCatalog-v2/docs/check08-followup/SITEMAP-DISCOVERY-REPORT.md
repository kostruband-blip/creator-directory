# Sitemap Discovery — реализация и границы проверки

## Итог: PARTIAL, полная приёмка не заявляется

Реализована общая интеграция Discovery в существующий collector. Это не параллельный исследовательский pipeline: selected URLs проходят прежние Fetch, validation, raw archive, material/quote validators и downstream gates.

**Два существенных незакрытых пункта:**

1. Нет подтверждённого прогона на реальном официальном Sitemap исследуемого сервиса. В полном историческом HTTP-индексе CHECK-08 таких ответов нет. Сетевой allowlist среды не допускает обращения к исходным сайтам. Искусственные XML используются только в тестах.
2. Coverage Planning динамически выбирает страницы по недостающим *предполагаемым* категориям и учитывает результаты content validation. После extraction записывается фактическая quote-level поддержка claims. **Повторный цикл Fetch/extraction по результатам окончательного Fact Check пока не реализован.** Найденная страница никогда не отмечает направление подтверждённым фактом.

Полные suites также сохраняют прежние baseline failures. Ни новые approvals, ни публикация шести карточек не заявляются.

## 1. Исходное состояние, ветка и ограничения

- Текущая ветка: `arena/8ef994e3-creator-directory`, статус сессии `pr_open`.
- HEAD до/после: `acc0bf61a930addbf7caa88f0224a075c8875123`; это также указанная Arena база текущей рабочей ветки.
- Локальный `origin/main`: `ceb7d93b50ed26887e40c045f6df0e4abb6578c4`; refs не обновлялись и не переписывались.
- Исходный CHECK-08: `2026-12-28-kids-6-check-08`, immutable SHA `cd5c3aa8f7914dc46a0a5d22cd43ee4aa83772b2`.
- До правок создан `sitemap/baseline.json`: статус и SHA файлов, включая уже существовавшие незакоммиченные изменения. Прежние CHECK-08/FAQ правки и многочисленные dirty storefront-файлы за пределами MegaCatalog-v2 не приписываются этой работе и не переписывались.
- Новая ветка/worktree не требовались. Commit/push/merge/deploy не выполнялись; Git index и HEAD не изменены.
- Постоянные изменения этой задачи находятся только в `MegaCatalog-v2/`. Защищённые файлы сохранены относительно начала этой задачи, включая уже существовавшие изменения в них.
- `server-status`, historical artifacts и предыдущий отчёт не изменялись. GitHub использован только на чтение для получения полного оригинального index blob.

Предварительная карта интеграции до изменения кода — `sitemap/DESIGN.md`.

## 2. Архитектура до изменений

В `research/gemini_pipeline.py`:

- `_collect_candidate_urls(item, record)` возвращает `list[str]`: initial URL, profile `url_suffixes`, локализованный base-path, `external_sources`, `record.tg`, `record.extra_urls`.
- `_collect_run_pages(...)` вызывает `_fetch_with_fallback()` → `automatic_pipeline.fetch_page()`. Последний — единственный владелец direct/proxy retries.
- После Fetch выполняются `classify_page`, raw archive, conflict/duplicate detection, сохранение usable/rejected materials.
- HTML discovery выполнялось только на первой пригодной странице, по URL keywords, максимум 8 ссылок; Fetch — максимум 16 URL.
- `process_one` выбирает материалы по profile passes, вызывает прежний `_ask_pass`, затем `_match_claim_spans`. Фрагменты связываются с material/request/run/body SHA; `_enrich_bundle_provenance` переносит provenance в Evidence.
- `source_materials.load_run_materials` повторно проверяет сохранённые bytes/hash/run/version/status и rejected IDs. URL или cached usable/entailed сами по себе не дают допуска.
- SEO/Quality/Human/Publication остаются downstream. Их admission policy не меняется.

Sitemap и robots discovery в исследовательском collector не было. Генерация собственной sitemap витрины к этой функции не относилась.

## 3. Новая архитектура

```text
existing initial/profile/input URLs
    + robots.txt -> declared/standard maps -> nested XML/gzip
    -> disk-backed URL registry
    -> conservative normalization + origin-preserving dedup
    -> explainable classification/ranking + candidate coverage
    -> existing fetch_page (guarded direct mode)
    -> existing validation/archive/conflict/material pipeline
    -> validated-page HTML links -> bounded reprioritization
    -> existing extraction/quote validation/bundle
    -> existing Fact Check/SEO/Quality/Human/Publication
```

`robots.txt` и XML — **discovery resources, usable=false**, не source evidence. Они никогда не передаются в extraction как страницы с фактами.

Опциональный `discovery` объект загружается тем же `_active_profile`. Общие defaults — в shared component; четыре активных профиля явно включают функцию. `MC_SITEMAP_DISCOVERY=0` позволяет выбрать прежний collector; `1` — включить новый. Без ключа у неизвестного/старого профиля действует совместимый default `enabled=false`.

## 4. Изменённые файлы и причины

Пути относительно `MegaCatalog-v2/`.

| Файл | Изменение этой задачи |
|---|---|
| `research/sitemap_discovery.py` — новый | robots parser/policy, bounded sitemap walk, registry, classification/ranking, coverage diagnostics, HTML metadata/links, optional local classifier hook |
| `research/discovery_safety.py` — новый | URL safety/normalization, public-IP DNS validation, DNS-pinned connections, guarded redirects; транспортная политика для существующего Fetch, не второй retry owner |
| `research/automatic_pipeline.py` | Resource mode для robots/XML в прежнем Fetch; configurable bounded size/timeout, guarded direct-only mode; redirect responses включены в прежний raw attempt archive; legacy fallback сохранён |
| `research/gemini_pipeline.py` | Discovery queue в `_collect_run_pages`; новый provenance в pages/materials/spans/exported fragments; candidate/fetch counters; quote-level coverage после существующего validators |
| `profiles/{kids-products,saas,kids-stories,music}.json` | Только additive `discovery.enabled=true`, base budget16, extra budget8; старые profile rules/passes сохранены |
| `scripts/audit-sitemap-snapshot.py` — новый | Read-only аудит реальных CHECK-08 URLs/сохранённых HTML, без изготовления ответов robots и без нового network/model research |
| `tests/test_sitemap_discovery.py` — новый | 26 изолированных unit/integration tests |
| `tests/test_check08_flow.py` | Только fixture isolation в FlowTests.setUp: старые transport fixtures не содержат robots/XML, поэтому этот прежний suite явно тестирует legacy/proxy mode. Все прежние assertions сохранены |

Новые материалы отчётности находятся в `docs/check08-followup/sitemap/`; они не заменяют исторический CHECK-08 или `recheck-all/` предыдущей работы. Точный список изменённых существующих файлов — `sitemap/verification.json`. Прежние другие dirty файлы сохранены.

## 5. Форматы данных

На каждый run сохраняются:

- `discovery.sqlite`: disk-backed `urls`, `origins`, hint cache и диагностические duplicate keys. Существующая per-run DB не перезаписывается повторным запуском.
- `discovery-urls.jsonl`: единая запись на normalized URL.
- `discovery-origins.jsonl`: **все** источники обнаружения потоково; в URL row до 64 inline origins, `origins_total` и ссылка на полный origins file. Никакая provenance сверх 64 не уничтожается.
- `discovery-files.json`: результат каждого обработанного robots/Sitemap resource, ошибки/status/lineage/raw reference; excluded map references тоже диагностируются.
- `discovery-events.jsonl`: invalid references без печати потенциальных credentials, циклы, дубликаты, лимиты, причины остановки.
- `discovery-duplicate-groups.jsonl`: possible trailing-slash aliases, общий observed canonical/final URL; автоматически не объединяются.
- `discovery-coverage.json`, `discovery-config.json`.
- Прежний `raw-http/index.jsonl` и `.body` используются для HTTP resources и выбранных HTML; отдельного упрощённого архива нет.

URL row содержит требуемые `url_id`, `run_id`, original `requested_url`, `normalized_url`, `source_origin`, `source_sitemap_url`, `discovery_method`, `lastmod`, timestamp, classification/stage, relevance score/reasons, fetch priority/status, exclusion reason. Дополнительно: expected categories, depth, metadata, selected score/reasons, наблюдаемые final/canonical/body SHA.

Поддержаны методы `initial_url`, `robots_sitemap`, `sitemap_index`, `standard_sitemap`, `profile_path`, `input_url`, `html_internal_link`. Вложенная карта сохраняет parent в file diagnostics, а URL — непосредственный source Sitemap; цепочка не теряется.

**Нормализация:** lower/IDNA host, стандартные порты, fragment removal, Unicode percent encoding, unreserved escapes и dot segments. Query значения/порядок, reserved escapes, trailing/repeated slashes, язык/регион/вариант плана не схлопываются произвольно. Опасные/credential-bearing URL не записываются как открытый raw input; остаётся диагностическая причина. HTML canonical — наблюдение, а не основание доказательного merge. Конфликтующие тексты с одним официальным declared canonical исключаются из materials.

## 6. robots.txt

Используется фактический initial origin, HTTP или HTTPS; редиректы проверяются до подключения. Допустимые official/www/subdomain origins имеют собственную robots policy. Внешний Sitemap host должен быть явно разрешён конфигурацией.

Парсер поддерживает:

- UTF-8/BOM, response charset с безопасным fallback;
- комментарии, несколько `Sitemap`, повторяющиеся ссылки;
- применимые User-agent группы; наиболее специфичный agent, объединение равных групп;
- `Allow`/`Disallow`, `*`, `$`, наиболее длинное правило; Allow выигрывает равную длину;
- пустой или comments-only robots как корректный файл без правил.

`Sitemap` не даёт разрешения обхода.

Политика с отдельным фактическим статусом:

| Фактический результат | Решение |
|---|---|
| Валидный robots200 | Применить разобранные правила |
| 404/410 | `missing_no_rules`; нет выдуманной Allow directive; разрешение пробовать публичные URL — явно выбранная policy отсутствующего файла |
| 401/403 | denied; proxy не используется для обхода |
| Timeout/connection failure/5xx/HTML/challenge/некорректный текст200 | unknown, fail closed |
| Лимит robots origins/time | unknown, диагностика, без выдуманного HTTP-кода |

Отсутствие *архивного ответа* в offline audit — `MISSING_IN_SNAPSHOT`, а не HTTP404.

## 7. Sitemap Discovery и parsing

Сначала robots directives; дополнительно `/sitemap.xml`, `/sitemap_index.xml`, `/sitemap-index.xml`. Ошибка одного адреса не отменяет остальные.

- XML `urlset` / `sitemapindex`, namespaces, вложенные карты, gzip magic bytes.
- `loc`, `lastmod`, применимые `changefreq` / `priority` сохраняются как hints. Они не подтверждают факты и не доказывают актуальность страницы.
- `ElementTree.iterparse` с очищением entries/root. Нет загрузки HTML всех найденных URL.
- Ограничены compressed и expanded bytes, число maps/URL, queue/depth/time. XML buffer ограничен; это не неограниченный DOM.
- DTD/ENTITY и скрывающие их UTF-16/32 NUL-последовательности отклоняются; external entity resolution не используется.
- Отдельный плохой/пустой `loc` не уничтожает соседние корректные URL. При синтаксической поломке XML уже прочитанные entries остаются, file status явно partial/invalid.
- Циклы/повторные карты не скачиваются снова; их origin фиксируется в events.
- Внешние page URLs из Sitemap регистрируются, но не становятся official evidence и по умолчанию исключаются. Явные исходные independent/input URLs сохраняются отдельно и проверяют собственный robots.

## 8. Большие списки и ограничения ресурсов

Default limits:

| Параметр | Default |
|---|---:|
| max_sitemaps | 32 actual map fetch attempts |
| max_sitemap_depth | 4 |
| max_file_bytes | 4 000 000 |
| max_uncompressed_bytes | 16 000 000 |
| max_urls | 100 000 |
| base_fetch_budget / additional_fetch_budget | 16 / 8 |
| max_link_depth / max_links_per_page | 2 / 200 |
| max_robots_origins | 8 |
| max_parallel_requests | 1, serial |
| request_timeout_seconds | 20 |
| max_elapsed_seconds | 180 |
| max_model_batches / model_batch_size | 0 / 20 |

Числовые настройки имеют hard caps. Sitemap registry не ограничивается первыми 10/20/50 URL: unit test обрабатывает 20 001 URL и выбирает pricing URL в самом конце. HTML Fetch ограничен независимо от размера registry.

При hard cap сохраняются partial status и причина; нельзя считать такой реестр полным Sitemap сайта. Wall-time budget проверяется между операциями; текущая блокирующая операция имеет собственный socket timeout. **Системный DNS resolver не имеет отдельного hard deadline в этом коде** — см. ограничения.

Реестр на SQLite, экспорт JSONL потоковый. Детерминированная classification cache ограничена 4096 entries. Объём HTTP/XML и metadata ограничен. Параллельность намеренно serial, не скрытый pool.

Дополнительная проверка parser на уже существовавшем `repository sitemap.xml`: 374 539 bytes, **567 entries**, около **0.054 s**, peak Python tracemalloc **574 095 bytes**. Источник/hash и измерение — `existing-project-sitemap-result.json`. Это карта нашей витрины, **не** Sitemap одного из шести сервисов и **не** выполнение real-official-site acceptance criterion. Репозиторный исходный файл не изменялся; искусственный XML вместо него не генерировался.

## 9. Классификация

Все 23 типа представлены в общем taxonomy: homepage, product_overview, features, pricing, plans, limits, faq, documentation, help_center, integrations, alternatives, comparison, audience, use_cases, security, terms, privacy, blog, news, careers, community, other, unknown.

Первичная оценка использует path/slug и доступную metadata. После validated HTML уточняется по title, description, H1, breadcrumb labels, anchor text, language и canonical observations. Непонятные paths остаются unknown; система не делает вид, что знает содержимое opaque URL по одному loc.

Blog/news/careers получают lower priority. `/blog/price-of-change` не превращается автоматически в pricing. `pricing` classification — ожидание содержания, не evidence о тарифах. Lastmod хранится, но не выдаётся за подтверждённую свежесть.

## 10. Ranking и Coverage Planning

Scoring — объяснимые policy weights, не вероятности:

- базовое значение10;
- тип, связанный с исследуемой категорией: +20;
- доступная текстовая metadata: +10;
- homepage: +20;
- blog/news/careers: −15;
- profile category priority: до +10;
- незакрытое предполагаемое направление: +25 за категорию;
- initial URL идёт первым;
- bounded exploration unknown URL: базовый bonus5 и дополнительные exploration slots, в том числе в extra budget.

В registry сохраняются признаки/причины, selected score, gap categories и использование base/extra budget. Отбор пересчитывается после validation и HTML expansion, а не берёт первые entries файла.

Направления используют прежние claim categories: capability, pricing, limit, audience, alternative, caveat. Coverage разделяет candidates/eligible candidates, validated checked pages и quote-matched claim_support. Поддержавший quote span связывается с material/url_id/claim_id; статус прямо называется `quote_matched_not_semantic_approval`. Наличие страницы не закрывает semantic coverage.

Есть optional caller-supplied free/local classifier hook: ограниченные batches/output, failure diagnostics, per-run SQLite hint cache с classifier version и точными входами. По умолчанию calls=0, Gemini client/paid fallback не добавлен. Model hint может влиять только на выбор кандидата, не на admission evidence. **Долговременный cross-process/cross-run model cache и автоматическое подключение Gemini к этому hook не реализованы.**

Дополнительные Fetch сверх16 допускаются до hard budget24 (default), при этом отсутствие фактов/бюджет не скрываются. Но окончательный fact-aware second research cycle остаётся OPEN, как указано в начале отчёта.

## 11. Fetch, редиректы и безопасность

Используется `automatic_pipeline.fetch_page`, а не отдельный crawler/client. Расширен существующий `_fetch_page_direct` параметрами resource kind, network policy, bytes/timeout.

Guarded mode:

- только HTTP(S), без userinfo, внутренних hostnames, небезопасных портов/credential query;
- проверка DNS всех returned addresses, запрет private/loopback/link-local/reserved/multicast/unsafe embedded IPv4;
- сокет соединяется с проверенным IP, а TLS продолжает проверять исходное hostname/SNI;
- никакие environment proxies не применяются;
- каждый redirect URL проверяется до follow; отдельный cap на редиректы и их body;
- полученные redirect responses добавляются в существующий attempt archive с конкретным transport_url;
- unsafe/oversized redirect не следует дальше;
- ошибки не превращаются в successful source.

**Proxy в guarded Discovery mode отключён осознанно:** невозможно локально гарантировать DNS/redirect/robots поведение удалённого reader proxy. Это не обход запрета, а fail-closed отказ. Старый legacy Fetch/fallback owner, target/proxy status separation и прежние CHECK-08 tests сохранены. Для возвращения proxy в guarded mode требуется отдельно доказанный безопасный контракт proxy, а не простое включение fallback.

В final report сохранены nullable target/proxy/final URL, request/run IDs, attempts и raw references. Robots-denied/static candidates не считаются actual page Fetch; добавлены `not_fetched_candidates` и `attempted_page_urls`, не переименовывающие legacy counters.

## 12. Source Materials, Claims и cache

Materials сохраняют прежний exact text/raw SHA contract и новые `url_id`, discovery method, source Sitemap/source origin. Raw archive получает discovery linkage. В spans и exported `material_fragments` передаются url/request/run/material/body/offsets и Sitemap origin.

Не менялись правила допуска soft404/Warning404/CAPTCHA/errors, exact quote validation, source conflicts, alternative evidence или Publication Gate. Canonical conflicts и duplicate text остаются rejected, rejected list не позволяет восстановить их из cache.

Legacy cached usable/entailed не даёт approval. Новая Discovery DB не импортирует старые source materials; repeated same-run initialization fails closed. Existing trusted source loader по-прежнему проверяет raw bytes/hash/run/version. Classification hints не переносят фактический evidence между runs.

## 13. Тесты и команды

Команды запускались из `MegaCatalog-v2/`, с PYTHONPATH на него, PYTHONDONTWRITEBYTECODE=1 и финальным TMPDIR в ignored cache внутри MegaCatalog-v2. Исходные expectations не ослаблялись. Окончательный полный прогон — без глобального MC_SITEMAP_DISCOVERY=0: четыре profile defaults включены; старые CHECK-08 mocks изолированы своим fixture setup, enabled Discovery имеет отдельные integration tests.

| Команда | Результат |
|---|---|
| `python3 -u -m unittest discover -s tests -p test_sitemap_discovery.py` | **26 PASS**, exit0 |
| `python3 -u -m unittest discover -s tests -p test_check08_flow.py` | **23 PASS**, exit0 |
| `node --test tests/publication-status.test.mjs` | **7 PASS**, exit0 |
| `node --test tests/faq-sanitize.test.mjs tests/draft-faq-journal.test.mjs` | **24 PASS**, exit0 |
| `python3 -u -m unittest discover -s tests` | **577 tests, 576 PASS / 1 FAIL**, exit1 |
| `node --test tests/*.test.mjs` | **166 tests, 158 PASS / 8 FAIL**, exit1 |
| `python3 -m py_compile` для всех .py вне node_modules/__pycache__ | **67 files**, exit0 |
| `git diff --check` | exit0 |

Логи с настоящими subprocess exit codes — `sitemap/*.log`; команды/статусы — `sitemap/test-results.json`.

Python failure: `test_r415_item_identity_and_unique_canonical_source_urls` — прежний ValueError-not-raised. Node failures: те же 8 failing names, что до этой задачи. Сравнение names машинное, `verification.json`. До новых tests Python551/1 FAIL; добавлено26 PASS. Старые failures не исправлялись изменением protected gates или ожиданий.

Проверены robots groups/Allow/wildcards/missing/403/5xx/connection/HTML/empty; XML/index/gzip/XXE/limits; invalid loc, duplicates/origins; nested partial failures; 20 001 URL; conservative normalization; metadata ranking; bounded classifier failures/cache; depth; dynamic extra budget; canonical conflict fail-closed; DNS/IP guard; запрещённый redirect до второго socket; redirect raw archive; enabled collection на четырёх профилях; trace Sitemap → material → exact claim span; revalidated material cache.

Это synthetic unit/integration coverage, **не новый сетевой сбор сайтов**.

## 14. Реальные данные шести карточек

Полный immutable index получен read-only из GitHub blob `3a663678310ecda01d06c8868608ebd764790b34`, связанного с точным snapshot tree. Проверено **1178 rows**, **0 robots/Sitemap request records**. SHA/index audit сохранён. Все **498** первоначально загруженных input files повторно проверены: 0 hash mismatches.

Аудит использует исходные URLs и ранее exact-body-validated saved HTML, не делает новых HTTP/model запросов. В per-card outputs есть original run/snapshot/commit, input hash, registry, score/reasons, отбор/исключения, coverage и явные пустые new_fetch_results/new_source_materials/new_claims. Source Materials ссылаются на прежние recheck files и отмечены `saved_CHECK08_material_not_new_fetch`.

| Карточка | Старые URL | Новый registry | Новые HTML-кандидаты, все | Из них fetch-eligible по scope | Новые Sitemap URLs |
|---|---:|---:|---:|---:|---:|
| BitDegree | 23 | 152 | 129 | 115 | 0 |
| BusyKid | 17 | 55 | 38 | 23 | 0 |
| Cosmic Kids Yoga | 21 | 84 | 63 | 52 | 0 |
| Bark Jr | 18 | 125 | 107 | 86 | 0 |
| DragonBox | 35 | 334 | 299 | 159 | 0 |
| Hopscotch | 16 | 99 | 83 | 75 | 0 |

HTML counts включают навигационные/неприоритетные страницы и exclusions; это **не число новых релевантных evidence pages**. По каждой записи есть classification/reasons. Robots eligibility и фактическую полезность новых URLs подтвердить без новых ответов нельзя. `selected_if_network_available` — план, не факт Fetch.

Для всех шести: robots/Sitemap **MISSING_IN_SNAPSHOT**, новый сетевой сбор **BLOCKED**, новые подтверждённые claims **0 / не исследованы**, новое фактическое покрытие не заявлено. Старые CHECK-08 HTTP metadata не выданы за новое Sitemap acquisition.

Воспроизведение из repository root после загрузки исходных artifacts:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 MegaCatalog-v2/scripts/audit-sitemap-snapshot.py \
  --input MegaCatalog-v2/node_modules/.cache/check08-followup/input/latest/kids-products/raw \
  --derived MegaCatalog-v2/docs/check08-followup/recheck-all \
  --index MegaCatalog-v2/node_modules/.cache/check08-followup/full-original-index.jsonl \
  --out MegaCatalog-v2/docs/check08-followup/sitemap/check08-audit \
  --commit acc0bf61a930addbf7caa88f0224a075c8875123
```

Output directory должен быть новым: аудит не перезаписывает существующий run. Сохранённый результат текущего запуска уже находится в указанном каталоге.

Дополнительно повторён прежний offline production replay всех сохранённых CHECK-08 URL в новом ignored output, **без Sitemap mode**; `legacy-recheck.log`, `legacy-recheck-summary.json`. Итоги прежние:

| Карточка | Materials | Claims с source/quote support | Итог |
|---|---:|---:|---|
| BitDegree | 4 | 13 | awaiting_human_review |
| BusyKid | 3 | 23 | awaiting_human_review |
| Cosmic Kids Yoga | 3 | 12 | awaiting_corrections |
| Bark Jr | 4 | 12 | awaiting_corrections |
| DragonBox | 9 | 5 | awaiting_corrections |
| Hopscotch | 2 | 5 | awaiting_corrections |

Это regression сохранённого пути, не новый Sitemap run. У всех readyForPublication=false; Human Review не создан. Альтернативы/ownership не переопределялись.

## 15. Все затронутые профили

| Профиль | Config | Enabled shared collector integration | Старые форматы/cache/gates |
|---|---|---|---|
| kids-products | enabled,16+8 | PASS, synthetic + реальный saved HTML audit | source/raw/claim regressions PASS; новые site fetch BLOCKED |
| saas | enabled,16+8 | PASS, synthetic | прежние profile paths/external inputs сохранены; каждому origin свой robots |
| kids-stories | enabled,16+8 | PASS, synthetic | BOM/правила/passes сохранены; shared trace/cache checks |
| music | enabled,16+8 | PASS, synthetic | BOM/правила/passes сохранены; shared trace/cache checks |

На последних трёх профилях не выполнялся новый полный реальный research/publication flow. Gate regression — существующие protected-function tests; новый material format additive. Нет исключений по названиям брендов или шести карточек.

## 16. Производительность и безопасность: ограничения

- Серийный bounded crawl выбран вместо неконтролируемого parallel downloading.
- 100k registry — resource cap, не обещание полной индексации сайтов любого размера; превышение помечается partial.
- XML читается в bounded response buffer, затем iterparse; не обещается constant-memory parsing бесконечного response.
- DNS проверяется и соединение pinned, но system getaddrinfo может блокировать дольше общего soft deadline; отдельный interruptible DNS timeout не реализован.
- Невозможно узнать назначение всех opaque URLs из loc/lastmod без metadata или выборочного Fetch. Не утверждается семантическая полнота словаря.
- Бюджет Fetch24 не гарантирует фактическое покрытие всех claim categories; gaps сохраняются, модель не заполняет их догадками.
- Разрешённый внешний Sitemap host требует explicit config; page URLs не становятся official из-за внешнего Sitemap.
- Guarded proxy contract не реализован, поэтому proxy выключен, а не ослабляет robots/SSRF.
- Secret scan — известные credential patterns в новых файлах/логах и изменённых файлах; 0 findings. Это не универсальный DLP для произвольного HTML. Cookies/auth/custom sensitive headers не архивируются, credential URLs исключаются.

## 17. Состояние реализации и проверки

| Тип результата | Состояние |
|---|---|
| Реализовано | robots/Sitemap/index/gzip, bounded registry, deterministic metadata ranking, candidate coverage/exploration, HTML expansion, shared Fetch/material/span integration, network policy |
| Проверено unit-тестами | Да, в новом suite26 tests; synthetic XML явно обозначен |
| Проверено интеграционно | Да, production collector/Fetch/validation/archive/material/span functions на mocked transport; 4 профиля |
| Проверено на реальных saved CHECK-08 | Да: полный index inventory, original URL/HTML audit, hash checks; повторный legacy offline replay |
| Проверено на реальном official-service Sitemap | **Нет** |
| Проверено новым сетевым сбором | **Нет — BLOCKED allowlist** |
| Проверено локальным parser на existing project Sitemap | Да, 567 entries, не замена official-site acceptance |
| Final Fact Check-driven replan | **Не реализован** |
| Настоящий Human Review / публикация | Не выполнялись |
| Все suites зелёные | Нет: прежние 1 Python +8 Node failures |

## 18. Неустранённые пункты и следующая проверка

До полной приёмки нужны:

1. Разрешённый доступ к официальным robots/Sitemap либо настоящие сохранённые ответы с проверяемым происхождением. Проверить реальный index/gzip/large-map walk и весь новый candidate → fetched evidence → claims путь.
2. Закрыть fact-aware replan после quote/semantic results в рамках единого production orchestration и общего бюджета. Нельзя приравнивать уже реализованный candidate coverage к этому этапу.
3. Отдельно оценить долговременный model classification cache, если такой optional classifier действительно подключается; сейчас только bounded per-run cache/version и детерминированный process cache.
4. Проверить strict robots/fail-closed/default-enabled режим на реальных сайтах всех профилей, включая www/subdomain redirects и влияние отказа от remote proxy.
5. Закрыть прежние baseline failures отдельной согласованной работой; gates/expectations не ослаблять.
6. При требовании жёсткого wall-clock deadline дополнить отдельно ограниченным DNS resolution.

`git diff --check` проходит; защищённые компоненты и immutable inputs не изменены. **PARTIAL; no commit/push/merge/deploy.**
