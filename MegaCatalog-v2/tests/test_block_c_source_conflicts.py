"""Блок C: обнаружение противоречий между источниками ( kids-6-check-04 ).

Воспроизводит реальные дефекты: Curious World (цена + trial + недоступность
подписки, sourceConflicts пуст) и Night Zookeeper (разные возрастные диапазоны).

Тесты по ТЗ §5.6. Локально, без network.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.research_engine import (
    _detect_claim_conflicts,
    _claim_price_triples,
    _claim_age_ranges,
    _claim_is_availability,
)


def _claim(cid, category, statement, src):
    return {"id": cid, "category": category, "statement": statement, "sourceUrls": [src]}


def _conflict_types(conflicts):
    return [(c["conflict_type"], c["severity"], c["status"]) for c in conflicts]


def test_same_plan_two_prices_detected():
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month subscription plan", "https://b.example/review")
    conflicts, marked = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "pricing_value_mismatch"
    assert conflicts[0]["severity"] == "high"
    assert conflicts[0]["status"] == "detected"
    assert conflicts[0]["resolution"] is None
    assert conflicts[0]["subject"] == "monthly_price"
    assert conflicts[0]["claim_a"] == "c1" and conflicts[0]["claim_b"] == "c2"
    assert marked["c1"] == ["c2"]


def test_monthly_and_yearly_not_conflict():
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$64.99 per year subscription plan", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "месячная и годовая цена не должны быть конфликтом"


def test_different_currencies_different_regions_not_conflict():
    # Разные валюты из разных регионов — не противоречие (§5.6.3)
    c1 = _claim("c1", "pricing", "$7.99 per month in the US", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "€8.50 per month in Europe", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "разные валюты из разных регионов не конфликт"


def test_same_conditions_different_currency_conflict():
    # Одинаковые условия, разные валюты — конфликт типа currency
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "€9.99 per month", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "pricing_currency_mismatch"


def test_context_unknown_not_assumed_same():
    # Контекст известен в одном, unknown в другом — неизвестность НЕ
    # подменяется несовместимостью: это недостаток информации, сравнение
    # значений продолжается с пометкой context_status=unknown
    c1 = _claim("c1", "pricing", "$7.99 per month in the US", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts, "разные цены при неполном контексте — конфликт по значению"
    assert conflicts[0]["context_status"] == "unknown"


def test_age_ranges_mismatch_detected():
    c1 = _claim("c1", "audience", "Target audience is ages 5–12+ years", "https://a.example/about")
    c2 = _claim("c2", "audience", "Designed for ages 6–12 years", "https://b.example/review")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Night Zookeeper")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "audience_range_mismatch"


def test_same_age_range_not_conflict():
    c1 = _claim("c1", "audience", "Target audience is ages 6–12 years", "https://a.example/about")
    c2 = _claim("c2", "audience", "Designed for ages 6–12 years", "https://b.example/review")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Night Zookeeper")
    assert conflicts == []


def test_different_products_not_conflict():
    # разные продукты — разные сессии detection, не пересекаются
    c1 = _claim("c1", "audience", "Target audience is ages 5–12+ years", "https://a.example/a")
    c2 = _claim("c2", "audience", "Target audience is ages 3–8 years", "https://b.example/b")
    conflicts_a, _ = _detect_claim_conflicts([c1], "Product A")
    conflicts_b, _ = _detect_claim_conflicts([c2], "Product B")
    assert conflicts_a == [] and conflicts_b == []


def test_availability_vs_pricing_detected():
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "caveat", "Subscription currently unavailable for new sign-ups", "https://b.example/news")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "availability_vs_pricing"
    assert conflicts[0]["severity"] == "high"


def test_conflict_model_fields():
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    for field in ("conflict_id", "category", "subject", "claim_a", "claim_b",
                  "source_a", "source_b", "conflict_type", "severity",
                  "status", "explanation", "resolution"):
        assert field in conflicts[0], f"missing field: {field}"


def test_helpers():
    assert _claim_price_triples("$7.99 per month plan") == [("$", "per month", "7.99")]
    assert _claim_age_ranges("Ages 5–12+ years old") == [(5, 12)]
    assert _claim_is_availability("Subscription currently unavailable") is True
    assert _claim_is_availability("$7.99 per month plan") is False


def test_different_plans_not_conflict():
    # Разные тарифы одного продукта — не противоречие (§5.5)
    c1 = _claim("c1", "pricing", "Basic plan is $7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "Pro plan is $19.99 per month", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "разные тарифы не должны быть конфликтом"


def test_different_regions_not_conflict():
    # Разные регионы — не противоречие
    c1 = _claim("c1", "pricing", "$7.99 per month in the US", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month in Europe", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "разные регионы не должны быть конфликтом"


def test_different_platforms_not_conflict():
    # Разные платформы — не противоречие
    c1 = _claim("c1", "pricing", "$7.99 per month on iOS", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month on Android", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "разные платформы не должны быть конфликтом"


def test_conflicting_claims_are_preserved():
    # Конфликтные claims сохраняются в результате — не удаляются
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    conflicts, marked = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 1
    # оба claim остаются в списке (не удаляются), оба помечены
    assert marked["c1"] == ["c2"] and marked["c2"] == ["c1"]


def test_conflict_explanation_includes_source_notes():
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    source_meta = {
        "https://a.example/pricing": {"type": "official", "publishedAt": "2026-11-01"},
        "https://b.example/pricing": {"type": "review", "publishedAt": "2026-12-01"},
    }
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World", source_meta)
    assert len(conflicts) == 1
    expl = conflicts[0]["explanation"]
    assert "official" in expl and "review" in expl
    assert "2026-11-01" in expl or "2026-12-01" in expl


def test_context_helpers():
    from research.research_engine import _claim_plan_names, _claim_regions, _claim_platforms
    assert "basic" in _claim_plan_names("Basic plan $7.99 per month")
    assert "us" in _claim_regions("$7.99 per month in the US")
    assert "ios" in _claim_platforms("$7.99 per month on iOS")


def test_limit_value_mismatch():
    # ТЗ H.1: одинаковые единица и период, разные значения — конфликт
    c1 = _claim("c1", "limit", "Free plan allows 30 export minutes per month", "https://a.example/limits")
    c2 = _claim("c2", "limit", "Free plan allows 10 export minutes per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "limit_value_mismatch"


def test_date_validity_mismatch():
    c1 = _claim("c1", "pricing", "$7.99 per month as of 2026-01-01", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month as of 2026-11-01", "https://b.example/pricing")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "date_validity_mismatch"


def test_feature_availability_mismatch():
    c1 = _claim("c1", "capability", "The product supports video captions export", "https://a.example/features")
    c2 = _claim("c2", "capability", "The product does not support video captions export", "https://b.example/reviews")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "feature_availability_mismatch"


def test_only_one_region_known_is_unknown():
    # Регион известен только в одном утверждении — unknown (не
    # несовместимость, не автоматическое совпадение)
    from research.research_engine import _claim_context, _contexts_comparable
    c1 = _claim("c1", "pricing", "$7.99 per month in the US", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    st = _contexts_comparable(_claim_context(c1, {}), _claim_context(c2, {}))
    assert st == "unknown", f"ожидается unknown, получен {st}"


def test_only_one_plan_known_is_unknown():
    # Тариф известен только в одном утверждении — unknown
    from research.research_engine import _claim_context, _contexts_comparable
    c1 = _claim("c1", "pricing", "$7.99 per month Basic plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    st = _contexts_comparable(_claim_context(c1, {}), _claim_context(c2, {}))
    assert st == "unknown", f"ожидается unknown, получен {st}"


def test_date_in_text_not_valid_from():
    # Дата упомянута в тексте, но не относится к действию цены:
    # valid_from остаётся пустым, без конструкции «as of»/«с».
    from research.research_engine import _claim_context
    c1 = _claim("c1", "pricing", "$7.99 per month announced on 2026-03-15",
                "https://a.example/pricing")
    ctx = _claim_context(c1, {})
    assert ctx["valid_from"] == [],         "обычная дата в тексте не является датой начала действия цены"


def test_valid_from_requires_explicit_marker():
    # Явное указание начала действия («as of») извлекается в valid_from
    from research.research_engine import _claim_context
    c1 = _claim("c1", "pricing", "$7.99 per month as of 2026-03-15",
                "https://a.example/pricing")
    ctx = _claim_context(c1, {})
    assert "2026-03-15" in ctx["valid_from"]


def test_aggregation_order_independent():
    # Результат не зависит от порядка полей: unknown в одном измерении
    # не переписывается compatible другим измерением.
    from research.research_engine import (
        _claim_context, _contexts_comparable, aggregate_context_status,
        compare_context_value, required_context_fields,
        _CONTEXT_COMPATIBLE, _CONTEXT_INCOMPATIBLE, _CONTEXT_UNKNOWN,
    )
    # region unknown + plan compatible → unknown (не compatible)
    ctx1 = {"category": "pricing", "region": ["us"], "plan": ["basic"], "platform": ["web"]}
    ctx2 = {"category": "pricing", "region": [], "plan": ["basic"], "platform": ["web"]}
    assert _contexts_comparable(ctx1, ctx2) == "unknown"
    assert _contexts_comparable(ctx2, ctx1) == "unknown", "симметрично"
    # region incompatible + plan compatible → incompatible
    ctx3 = {"category": "pricing", "region": ["eu"], "plan": ["basic"], "platform": ["web"]}
    assert _contexts_comparable(ctx1, ctx3) == "incompatible"
    # все измерения известны и совпадают → compatible
    assert _contexts_comparable(ctx1, ctx1) == "compatible"
    # агрегатор: incompatible > unknown > compatible
    assert aggregate_context_status([_CONTEXT_COMPATIBLE, _CONTEXT_UNKNOWN]) == "unknown"
    assert aggregate_context_status([_CONTEXT_UNKNOWN, _CONTEXT_INCOMPATIBLE]) == "incompatible"
    assert aggregate_context_status([_CONTEXT_COMPATIBLE, _CONTEXT_COMPATIBLE]) == "compatible"
    # compare_context_value
    assert compare_context_value(["us"], []) == "unknown"
    assert compare_context_value(["us"], ["us"]) == "compatible"
    assert compare_context_value(["us"], ["eu"]) == "incompatible"
    assert compare_context_value([], []) == "unknown"
    # required_context_fields по категории
    # ТЗ H: для pricing требуются валюта и период оплаты
    assert set(required_context_fields("pricing")) == {
        "region", "plan", "platform", "currency", "billing_period"}
    # ТЗ H: для limit требуются период действия и единица измерения
    assert set(required_context_fields("limit")) == {
        "plan", "platform", "billing_period", "unit"}
    assert required_context_fields("unknown-cat") == ("region", "plan", "platform")


def test_conflict_has_context_status_field():
    # ТЗ B.5: каждый конфликт носит контекстное состояние
    c1 = _claim("c1", "pricing", "$7.99 per month subscription plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month subscription plan", "https://b.example/review")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts, "конфликт цен должен быть обнаружен"
    c = conflicts[0]
    assert "context_status" in c, "поле context_status обязательно"
    assert c["context_status"] in ("compatible", "incompatible", "unknown")
    # Если контекстный признак неизвестен в обоих — недостаток информации
    assert c["context_status"] in ("compatible", "unknown")


def test_incompatible_context_blocks_conflict():
    # ТЗ B.3/B.5: разные условия (несовместимый контекст) — не конфликт.
    # Даты valid_from НЕ входят в блокировку сравнимости (B.3): только
    # region/plan/platform.
    from research.research_engine import _claim_context, _contexts_comparable
    c1 = _claim("c1", "pricing", "$7.99 per month Basic plan", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month Pro plan", "https://b.example/pricing")
    c1["valid_from"] = "2026-01-01"
    c2["valid_from"] = "2026-06-01"
    assert _contexts_comparable(_claim_context(c1, {}), _claim_context(c2, {})) == "incompatible"
    # и соответствующая пара не формирует конфликт по цене
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert conflicts == [], "разные планы — не конфликт"


def test_unknown_context_continues_with_status_marker():
    # ТЗ B.5: неизвестный контекст — недостаток информации, но сравнение
    # значений продолжается и конфликт помечается полем context_status
    from research.research_engine import _claim_context, _contexts_comparable
    c1 = _claim("c1", "pricing", "$7.99 per month", "https://a.example/pricing")
    c2 = _claim("c2", "pricing", "$9.99 per month", "https://b.example/pricing")
    c1["plan_name"] = "Plan X"
    assert _contexts_comparable(_claim_context(c1, {}), _claim_context(c2, {})) == "unknown"
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    if conflicts:
        assert conflicts[0]["context_status"] == "unknown"


def test_conflict_types_registry():
    from research.research_engine import CONFLICT_TYPES
    for t in ("pricing_value_mismatch", "pricing_currency_mismatch",
              "pricing_plan_mismatch", "availability_vs_pricing",
              "limit_value_mismatch", "audience_range_mismatch",
              "platform_availability_mismatch", "feature_availability_mismatch",
              "date_validity_mismatch", "product_identity_mismatch"):
        assert t in CONFLICT_TYPES


def test_pricing_context_extracts_currency_and_period():
    # ТЗ H: валюта и период цены — самостоятельные измерения контекста
    from research.research_engine import _claim_context
    ctx = _claim_context(
        {"id": "c1", "category": "pricing", "statement": "$7.99 per month"}, {})
    assert set(ctx.get("currency", [])) == {"$"}
    assert set(ctx.get("billing_period", [])) == {"month"}


def test_limit_context_extracts_unit():
    # ТЗ H/H.4: единица измерения лимита — измерение контекста.
    # unit — мерная единица (generation), период — billing_period (day).
    from research.research_engine import _claim_context
    ctx = _claim_context(
        {"id": "c1", "category": "limit", "statement": "max 100 generations per day"}, {})
    assert set(ctx.get("unit", [])) == {"generation"}
    assert set(ctx.get("billing_period", [])) == {"day"}


def test_pricing_currency_difference_incompatible():
    # ТЗ H: разные валюты в контекстном измерении — incompatible
    from research.research_engine import (
        _contexts_comparable, _claim_context)
    ctx1 = _claim_context(
        {"id": "c1", "category": "pricing", "statement": "$7.99 per month"}, {})
    ctx2 = _claim_context(
        {"id": "c2", "category": "pricing", "statement": "€7.99 per month"}, {})
    assert _contexts_comparable(ctx1, ctx2) == "incompatible"


def test_pricing_period_difference_incompatible():
    # ТЗ H: month vs year в контекстном измерении — incompatible
    from research.research_engine import (
        _contexts_comparable, _claim_context)
    ctx1 = _claim_context(
        {"id": "c1", "category": "pricing", "statement": "$7.99 per month"}, {})
    ctx2 = _claim_context(
        {"id": "c2", "category": "pricing", "statement": "$79.99 per year"}, {})
    assert _contexts_comparable(ctx1, ctx2) == "incompatible"


def test_limit_unit_difference_incompatible():
    # ТЗ H: day vs month в контекстном измерении — incompatible
    from research.research_engine import (
        _contexts_comparable, _claim_context)
    ctx1 = _claim_context(
        {"id": "c1", "category": "limit", "statement": "max 100 per day"}, {})
    ctx2 = _claim_context(
        {"id": "c2", "category": "limit", "statement": "max 100 per month"}, {})
    assert _contexts_comparable(ctx1, ctx2) == "incompatible"


def test_limit_day_vs_day_conflict():
    # ТЗ H.1: 100/day vs 200/day — потенциальное противоречие
    c1 = _claim("c1", "limit", "The free plan allows 100 generations per day", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 200 generations per day", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "limit_value_mismatch"


def test_limit_day_vs_month_not_conflict():
    # ТЗ H.1: 100/day vs 200/month — разные условия (период), не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 generations per day", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 200 generations per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные периоды — не конфликт"


def test_limit_generations_vs_minutes_not_conflict():
    # ТЗ H.1: 100 generations vs 100 minutes — разные единицы, не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 generations per month", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 100 minutes per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные единицы — не конфликт"


def test_limit_same_value_different_plans_not_conflict():
    # ТЗ H.1: разные тарифы — разные условия, не конфликт
    c1 = _claim("c1", "limit", "The basic plan allows 100 generations per month", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The pro plan allows 200 generations per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные тарифы — не конфликт"


def test_limit_unknown_unit_not_conflict():
    # ТЗ H.1: неизвестная единица — контекст unknown, не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 credits per month", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 200 credits per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "неизвестная единица — не конфликт (unknown)"


def test_limit_unknown_period_not_conflict():
    # ТЗ H.1: неизвестный период — контекст unknown, не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 generations", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 200 generations", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "неизвестный период — не конфликт (unknown)"


def test_limit_exports_per_week_extracted():
    # ТЗ H.2 B: 100 экспортов в неделю — единица export, период week
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("The free plan allows 100 exports per week")
    assert v == "100", f"value={v}"
    assert u == "export", f"unit={u}"
    assert p == "week", f"period={p}"


def test_limit_minutes_per_year_extracted():
    # ТЗ H.2 B: 100 минут в год — единица minute, период year
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("The free plan allows 100 minutes per year")
    assert v == "100", f"value={v}"
    assert u == "minute", f"unit={u}"
    assert p == "year", f"period={p}"


def test_limit_requests_per_day_extracted():
    # ТЗ H.2 B: 100 запросов в сутки — единица request, период day
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("The free plan allows 100 requests в сутки")
    assert v == "100", f"value={v}"
    assert u == "request", f"unit={u}"
    assert p == "day", f"period={p}"


def test_limit_generations_per_subscription_extracted():
    # ТЗ H.2 B: 100 генераций за весь срок подписки — период subscription
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("The free plan allows 100 generations за весь срок подписки")
    assert v == "100", f"value={v}"
    assert u == "generation", f"unit={u}"
    assert p == "subscription", f"period={p}"


def test_limit_generation_singular_plural_same_unit():
    # ТЗ H.2 B: generation и generations — одна единица (нормализация)
    from research.research_engine import _claim_limit_parts
    u1 = _claim_limit_parts("The free plan allows 100 generation per month")[1]
    u2 = _claim_limit_parts("The free plan allows 100 generations per month")[1]
    assert u1 == u2 == "generation", f"u1={u1}, u2={u2}"


def test_limit_generation_vs_export_different_units():
    # ТЗ H.2 B: generation vs export — разные единицы, не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 generations per month", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 100 exports per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные единицы — не конфликт"


def test_limit_minute_vs_generation_different_units():
    # ТЗ H.2 B: minute vs generation — разные единицы, не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 minutes per month", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 100 generations per month", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные единицы — не конфликт"


def test_limit_day_vs_week_different_periods():
    # ТЗ H.2 B: day vs week — разные периоды, не конфликт
    c1 = _claim("c1", "limit", "The free plan allows 100 generations per day", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 200 generations per week", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные периоды — не конфликт"


def test_limit_same_unit_period_different_values_conflict():
    # ТЗ H.2 B: одинаковые нормализованные единица+период, разные значения
    c1 = _claim("c1", "limit", "The free plan allows 100 generations per week", "https://a.example/limits")
    c2 = _claim("c2", "limit", "The free plan allows 200 generations per week", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "limit_value_mismatch"


def test_limit_russian_exports_per_week_extracted():
    # ТЗ H.3 B: 100 экспортов в неделю — реальная русская фраза
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("Безплатный тариф включает 100 экспортов в неделю")
    assert v == "100", f"value={v}"
    assert u == "export", f"unit={u}"
    assert p == "week", f"period={p}"


def test_limit_russian_generations_per_month_extracted():
    # ТЗ H.3 B: 100 генераций в месяц
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("Безплатный тариф включает 100 генераций в месяц")
    assert v == "100", f"value={v}"
    assert u == "generation", f"unit={u}"
    assert p == "month", f"period={p}"


def test_limit_russian_requests_per_day_extracted():
    # ТЗ H.3 B: 100 запросов в сутки
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("Безплатный тариф включает 100 запросов в сутки")
    assert v == "100", f"value={v}"
    assert u == "request", f"unit={u}"
    assert p == "day", f"period={p}"


def test_limit_russian_minutes_per_year_extracted():
    # ТЗ H.3 B: 100 минут в год
    from research.research_engine import _claim_limit_parts
    v, u, p = _claim_limit_parts("Безплатный тариф включает 100 минут в год")
    assert v == "100", f"value={v}"
    assert u == "minute", f"unit={u}"
    assert p == "year", f"period={p}"


def test_limit_russian_case_forms_same_unit():
    # ТЗ H.3 B: русские падежные формы одной единицы — одна единица
    from research.research_engine import _claim_limit_parts
    u1 = _claim_limit_parts("Включает 100 экспорт в месяц")[1]
    u2 = _claim_limit_parts("Включает 100 экспортов в месяц")[1]
    u3 = _claim_limit_parts("Включает 100 экспорта в месяц")[1]
    assert u1 == u2 == u3 == "export", f"u1={u1}, u2={u2}, u3={u3}"


def test_limit_russian_day_vs_week_not_conflict():
    # ТЗ H.3 B: русские периоды day vs week — разные условия, не конфликт
    c1 = _claim("c1", "limit", "Безплатный тариф включает 100 генераций в день", "https://a.example/limits")
    c2 = _claim("c2", "limit", "Безплатный тариф включает 200 генераций в неделю", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) == 0, "разные русские периоды — не конфликт"


def test_limit_russian_same_unit_period_conflict():
    # ТЗ H.3 B: одинаковые русские единица+период, разные значения — конфликт
    c1 = _claim("c1", "limit", "Безплатный тариф включает 100 генераций в неделю", "https://a.example/limits")
    c2 = _claim("c2", "limit", "Безплатный тариф включает 200 генераций в неделю", "https://b.example/limits")
    conflicts, _ = _detect_claim_conflicts([c1, c2], "Curious World")
    assert len(conflicts) >= 1
    assert conflicts[0]["conflict_type"] == "limit_value_mismatch"


def test_audience_context_without_platform_unknown_not_supported():
    # ТЗ H: unknown не превращается в supported — контекст без platform
    from research.research_engine import _claim_context, compare_context_value
    ctx = _claim_context(
        {"id": "c1", "category": "audience", "statement": "for ages 3-8"}, {})
    assert compare_context_value(ctx.get("platform"), []) == "unknown"


if __name__ == "__main__":
    for fn in [
        test_same_plan_two_prices_detected,
        test_monthly_and_yearly_not_conflict,
        test_different_currencies_different_regions_not_conflict,
        test_same_conditions_different_currency_conflict,
        test_context_unknown_not_assumed_same,
        test_age_ranges_mismatch_detected,
        test_same_age_range_not_conflict,
        test_different_products_not_conflict,
        test_availability_vs_pricing_detected,
        test_conflict_model_fields,
        test_helpers,
        test_different_plans_not_conflict,
        test_different_regions_not_conflict,
        test_different_platforms_not_conflict,
        test_conflicting_claims_are_preserved,
        test_conflict_explanation_includes_source_notes,
        test_context_helpers,
        test_aggregation_order_independent,
        test_only_one_region_known_is_unknown,
        test_only_one_plan_known_is_unknown,
        test_date_in_text_not_valid_from,
        test_valid_from_requires_explicit_marker,
        test_conflict_has_context_status_field,
        test_incompatible_context_blocks_conflict,
        test_unknown_context_continues_with_status_marker,
        test_limit_value_mismatch,
        test_date_validity_mismatch,
        test_feature_availability_mismatch,
        test_conflict_types_registry,
    test_pricing_context_extracts_currency_and_period,
    test_limit_context_extracts_unit,
    test_pricing_currency_difference_incompatible,
    test_pricing_period_difference_incompatible,
    test_limit_unit_difference_incompatible,
    test_limit_day_vs_day_conflict,
    test_limit_day_vs_month_not_conflict,
    test_limit_generations_vs_minutes_not_conflict,
    test_limit_same_value_different_plans_not_conflict,
    test_limit_unknown_unit_not_conflict,
    test_limit_unknown_period_not_conflict,
    test_limit_exports_per_week_extracted,
    test_limit_minutes_per_year_extracted,
    test_limit_requests_per_day_extracted,
    test_limit_generations_per_subscription_extracted,
    test_limit_generation_singular_plural_same_unit,
    test_limit_generation_vs_export_different_units,
    test_limit_minute_vs_generation_different_units,
    test_limit_day_vs_week_different_periods,
    test_limit_same_unit_period_different_values_conflict,
    test_limit_russian_exports_per_week_extracted,
    test_limit_russian_generations_per_month_extracted,
    test_limit_russian_requests_per_day_extracted,
    test_limit_russian_minutes_per_year_extracted,
    test_limit_russian_case_forms_same_unit,
    test_limit_russian_day_vs_week_not_conflict,
    test_limit_russian_same_unit_period_conflict,
    test_audience_context_without_platform_unknown_not_supported,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK C TESTS PASSED")
