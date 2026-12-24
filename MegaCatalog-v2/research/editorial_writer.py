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
        'Оформи JSON: {"lead":"2 естественных предложения — что это и для кого",'
        '"pros":["до 3 коротких разговорных пунктов"],"tradeoffs":["до 3 конкретных нюансов или ограничений"],'
        '"verdict":"1-2 практичных предложения — кому подойдёт и кому стоит подумать"],'
        '"faq":[{"q":"вопрос, который действительно задают","a":"простой ответ"}]}\n'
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
    dr_fp = run_dir / "draft-report.json"
    if not dr_fp.exists():
        raise SystemExit(0)
    rep = json.loads(dr_fp.read_text(encoding="utf-8"))
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    sem = json.loads((run_dir / "semantic-assessments.json").read_text(encoding="utf-8"))
    sup = [c for c in bundle["claims"] if sem.get("assessments", {}).get(c["id"], {}).get("verdict") == "entailed"]
    write_editorial(run_dir, sup, rep["itemName"], len(bundle["sources"]), rep["evaluatedAt"][:10])
