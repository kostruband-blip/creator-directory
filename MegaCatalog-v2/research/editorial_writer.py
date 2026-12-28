import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content
from scripts.pipeline_guards import parse_json_resilient

def write_editorial(run_dir: Path, supported_claims: list[dict], item_name: str, sources_count: int, checked_date: str) -> dict:
    facts = [{"cat": c["category"], "text": c["statement"]} for c in supported_claims]
    prompt = (
        f"Ты опытный редактор каталога family-friendly продуктов. Напиши для '{item_name}' "
        "естественный, тёплый, практичный текст для родителей — будто объясняешь сервис "
        "знакомому человеку. Используй ТОЛЬКО факты ниже: не придумывай числа, цены, функции "
        "и утверждения. Избегай маркетинговых шаблонов и механичных слов («позиция каталога», "
        "«представляет собой», «обеспечивает», «предназначен»). Каждая мысль — своя, конкретная, "
        "разговорная; не повторяй один факт в lead, tradeoffs, verdict и faq.\n"
        "TRADEOFFS: каждое ограничение опиши так, как это понимает родитель в практическом "
        "смысле — что это значит для семьи в быту, строго по факту (не добавляй оценок и "
        "не выдумывай последствий, которых в фактах нет).\n"
        "FAQ: вопросы должны быть живыми, как их реально задают родители — по разным аспектам: "
        "цена/оплата, возраст и лимиты, настройка или начало использования. Ответ — прямой и "
        "простой, строго по факту из списка.\n"
        'Оформи JSON: {"lead":"2 естественных предложения — что это и для кого",'
        '"pros":["до 3 коротких разговорных пунктов"],"tradeoffs":["до 3 конкретных нюансов или ограничений, с практической расшифровкой"],'
        '"verdict":"1-2 практичных предложения — кому подойдёт и кому стоит подумать"],'
        '"faq":[{"q":"живой вопрос родителя (цена, возраст/лимиты, настройка)","a":"простой ответ по факту"}]} — faq обязательно 2-3 вопроса по разным аспектам, каждый по отдельному факту из списка.\n'
        + json.dumps(facts, ensure_ascii=False)
    )
    data, res = None, {}
    for _att in range(2):
        res = generate_content(
            prompt,
            temperature=0.3,
            max_output_tokens=4096,
            system_instruction="Return valid JSON only, in natural warm Russian, no template phrases.",
        )
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", res["text"].strip())
        try:
            parsed = parse_json_resilient(raw)
            data = parsed[0] if isinstance(parsed, list) and parsed else parsed
            if isinstance(data, dict):
                break
        except json.JSONDecodeError:
            if _att == 1:
                raise
    # D.6: очистка зачинов в начале lead. Модель часто начинает lead с
    # разговорных вводных «Слушай, / Смотри, / Знаешь, / Понимаешь,» — они
    # нарушают лаконичность каталога. Удаляем их с начала lead (с запятой
    # или без), не трогая остальный текст.
    _lead = str(data.get("lead") or "")
    _cleaned = re.sub(
        r"^\s*(?:Слушай[,.]?|Смотри[,.]?|Знаешь[,.]?|Понимаешь[,.]?|Так[,.]?|Итак[,.]?)\s*",
        "",
        _lead,
    )
    if _cleaned != _lead:
        data["lead"] = _cleaned.strip()

    lbl = "\u0414\u0430\u043d\u043d\u044b\u0435 \u0441\u0432\u0435\u0440\u0435\u043d\u044b \u0441 \u043f\u0435\u0440\u0432\u043e\u0438\u0441\u0442\u043e\u0447\u043d\u0438\u043a\u0430\u043c\u0438"
    on_lbl = "\u043d\u0430"
    data["disclosure"] = f"{lbl} ({sources_count}) {on_lbl} {checked_date}."
    data["model"] = res.get("model")
    out = run_dir / "editorial.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"EDITORIAL_OK {item_name}: model={res.get('model')} -> {out.name}", flush=True)
    return data

if __name__ == "__main__":
    slug = sys.argv[1]
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research" / slug / "gemini-runs"
    run_dir = sorted(base.iterdir())[-1]
    # Прямо из dossier (stage4-dossier.json) — он создаётся до вызова этого
    # скрипта pipeline'ом. draft-report.json записывается ПОСЛЕ генерации
    # editorial, поэтому для новой карточки его может ещё не быть.
    item_name, checked_date = None, ""
    dossier_fp = run_dir / "stage4-dossier.json"
    if dossier_fp.exists():
        ds = json.loads(dossier_fp.read_text(encoding="utf-8"))
        # AUD-09: schema gate до использования содержимого.
        from scripts.schema_version import validate_artifact_version
        validate_artifact_version(ds, "dossier")
        item_name = (ds.get("item") or {}).get("name")
    dr_fp = run_dir / "draft-report.json"
    if not item_name and dr_fp.exists():
        rep = json.loads(dr_fp.read_text(encoding="utf-8"))
        item_name = rep.get("itemName")
    # Дата проверки: evaluatedAt из draft-report, иначе дату из имени
    # run-директории (timestamp в формате YYYYMMDD-HHMMSS-...).
    if not checked_date and dr_fp.exists():
        rep = json.loads(dr_fp.read_text(encoding="utf-8"))
        checked_date = str(rep.get("evaluatedAt") or "")[:10]
    if not checked_date:
        m = re.search(r"(\d{8})", run_dir.name)
        if m:
            checked_date = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}"
    if not item_name:
        raise SystemExit(0)
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    # AUD-09: schema gate до использования содержимого.
    from scripts.schema_version import validate_artifact_version as _avv
    _avv(bundle, "evidence-store")
    sem = json.loads((run_dir / "semantic-assessments.json").read_text(encoding="utf-8"))
    from research.source_materials import trusted_claim_ids
    trusted, _ = trusted_claim_ids(bundle, run_dir)
    sup = [c for c in bundle["claims"] if c["id"] in trusted and sem.get("assessments", {}).get(c["id"], {}).get("verdict") == "entailed"]
    write_editorial(run_dir, sup, item_name, len(bundle["sources"]), checked_date)
