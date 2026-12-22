import json
import os
import re
import sys
from pathlib import Path
from research.gemini_dispatcher import generate_content

ALLOWED = {"entailed", "inconclusive", "contradicted"}


def verify_run_dir(run_dir: Path) -> Path:
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    ev_map = {e["id"]: e["excerpt"] for e in bundle["evidence"]}
    rows = [
        {
            "id": c["id"],
            "cat": c["category"],
            "statement": c["statement"],
            "excerpt": " | ".join(ev_map.get(i, "") for i in c["evidenceIds"]),
        }
        for c in bundle["claims"]
    ]
    prompt = (
        "For each item, check if statement is strictly entailed by excerpt alone. "
        "Mark as inconclusive if statement adds any number, currency amount, UI menu path, or condition absent from excerpt, "
        "or if a single user review complaint is generalized as a universal fact about the product without attribution to a reviewer. "
        'Return JSON only: {"results":[{"id":"...","verdict":"entailed|inconclusive|contradicted","reason":"short Russian note"}]}\n'
        + json.dumps(rows, ensure_ascii=False)
    )
    res = generate_content(
        prompt,
        temperature=0.0,
        max_output_tokens=4096,
        system_instruction="Return valid JSON only.",
    )
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", res["text"].strip())
    parsed = json.loads(raw) if raw else {}
    items = parsed if isinstance(parsed, list) else (parsed.get("results") or [] if isinstance(parsed, dict) else [])
    by_id = {r["id"]: r for r in items if isinstance(r, dict) and r.get("id")}

    assessments = {}
    counts = {}
    for c in bundle["claims"]:
        cid = c["id"]
        rec = by_id.get(cid) or {}
        verdict = rec.get("verdict") if rec.get("verdict") in ALLOWED else "inconclusive"
        reason = str(rec.get("reason") or "")
        ex_text = " ".join(ev_map.get(i, "") for i in c["evidenceIds"])
        ex_nums = {n.replace(",", "") for n in re.findall(r"\d+(?:[.,]\d+)?", ex_text)}
        st_nums = {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", c["statement"])}
        ex_norm = {n.replace(",", ".") for n in ex_nums}
        missing_nums = sorted(st_nums - ex_norm)
        if verdict == "entailed" and missing_nums:
            verdict = "inconclusive"
            reason = f"missing_numbers_in_excerpt:{','.join(missing_nums)}"
        assessments[cid] = {"verdict": verdict, "reason": reason}
        counts[verdict] = counts.get(verdict, 0) + 1

    out_path = run_dir / "semantic-assessments.json"
    out_path.write_text(
        json.dumps({"model": res.get("model"), "counts": counts, "assessments": assessments}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"{run_dir.parent.parent.name} ({run_dir.name}): model={res.get('model')} counts={counts} -> {out_path.name}", flush=True)
    return out_path


def main() -> None:
    slugs = sys.argv[1:] or ["rev", "shotcut", "veed-io"]
    base = Path(os.environ.get("MC_DATA") or (Path(os.environ["LOCALAPPDATA"]) / "MegaCatalog-v2")) / "research"
    for slug in slugs:
        runs = sorted((base / slug / "gemini-runs").iterdir())
        if runs:
            verify_run_dir(runs[-1])


if __name__ == "__main__":
    main()
