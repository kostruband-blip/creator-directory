# Limitations — run 20261228-pr166

Честный список ограничений (без имитаций и обходов).

1. **Model-semantic перепроверка недоступна бесплатно.** Semantic verdicts в
   production получены платной моделью (`gemini-3.5-flash-lite`). Бесплатный
   независимый механизм — детерминированный (цитата в странице, числа, связи);
   он реализован и доказан. Model-суждение (entailed/contradicted как оценка
   смысла) не воспроизводится и не имитируется → категория
   `not_recomputable_free`. → AUD-08 = PARTIAL.

2. **Raw HTTP bodies отсутствуют в корпусе.** Прогон-источник kids-6-check-06
   предшествует `write_raw_http`: сохранены извлечённые тексты страниц
   (source-materials.json), но не bodies/headers/статусы. Replay от
   HTTP-уровня невозможен; kids-6 НЕ объявляется воспроизводимым.

3. **Live acquisition заблокирован средой.** TLS к content-сайтам закрыт
   allowlist-фильтром окружения (handshake EOF). Прогон с сохранением bodies
   (write_raw_http в реальной сети) требует среды без блокировки. Механизм
   проверен fault-injection тестами (13), но не живым прогоном.

4. **Непустой AUTO_APPROVED dataset недоступен.** Все 6 items корпуса
   QUARANTINED по реальным причинам (pricing coverage, seo REVISE).
   Production-экспорт даёт items=[] — это честное поведение гейтов.
   Демонстрация карточек из непустого dataset на реальных данных требует
   платного Gemini-прогона с APPROVE. build-full-cards воспроизведён на
   реальном (пустом по items) dataset ×2 byte-identical; непустой путь
   покрыт юнит-тестами кода, но НЕ production replay.

5. **I18N uk/en требует Gemini ключей.** build-full-cards: uk/en fallback
   ru (I18N_WARN). Бесплатный путь — fallback, задокументирован в логах.

6. **Baseline failures (не регрессии, подтверждены на base):**
   Python: test_r415_item_identity_and_unique_canonical_source_urls (1);
   Node: 8 failures (R7-08, build-static-site, stage14-site-generator ×5,
   buildAndWriteStaticSite).

7. **use-case-research ERROR ×6** — baseline-поведение replay-этапа
   (сохранённые verifier-ответы дают partial/insufficient). Вне scope приёмки;
   отдельная задача.

8. **Schema-version отсутствует в dataset артефакте** (legacy статус валидации)
   — exporter не пишет `schema_version`; структурная валидация пройдена.

9. **request_id: фрагильность без дефекта** — error-path пересоздаёт id по
   идентичным входам; предложение по устранению дублирования НЕ применено
   (требует отдельного согласования).
