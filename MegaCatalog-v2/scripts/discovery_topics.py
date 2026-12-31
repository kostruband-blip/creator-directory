"""Саморасширяющийся пул поисковых подтем для enqueue_batch (discovery-topics.json).

Файл лежит рядом с очередью. Каждая запись: topic, runs, generated, added,
empty_streak, status ("active" | "exhausted"). Выбор детерминирован: наименьший
runs, затем порядок в списке. Запись атомарна: временный файл в том же каталоге
и os.replace.
"""
import json
from urllib.parse import urlsplit
import os
import re
import tempfile
from pathlib import Path

SCHEMA = "discovery-topics-v1"
TOPICS_CAP = 100              # потолок числа активных подтем
MIN_ACTIVE = 5                # ниже этого порога выполняется расширение
EXPAND_MAX = 8                # сколько новых подтем просим за одно расширение
EXHAUST_EMPTY_STREAK = 2      # два запуска подряд с added == 0
EXHAUST_MIN_RUNS = 3
EXHAUST_MIN_RATIO = 0.15      # added / generated при runs >= 3
MAX_TOPIC_LEN = 160

# Стартовый набор узких подтем профиля kids-products: ниша × возраст × задача.
SEED_TOPICS = (
    "чтение и фонетика × 4–6 лет × учить буквы и звуки",
    "математика и логика × 6–10 лет × тренировка счёта и задач",
    "программирование для детей × 7–12 лет × первые шаги в коде",
    "робототехника для детей × 7–12 лет × сборка и программирование роботов",
    "детские аудиокниги × 4–8 лет × слушать сказки и истории",
    "детские подкасты × 4–8 лет × познавательные выпуски для малышей",
    "родительский контроль × 6–12 лет × ограничение экранного времени",
    "безопасные детские устройства × 4–10 лет × планшеты и часы с контролем",
    "иностранные языки для детей × 5–10 лет × изучать английский через игру",
    "музыка для детей × 4–8 лет × учить ноты и ритм",
    "рисование для детей × 4–10 лет × творческие уроки",
    "научные наборы по подписке × 7–12 лет × опыты и эксперименты",
    "творческие наборы по подписке × 4–8 лет × поделки и мастерство",
    "семейные трекеры дел × 6–12 лет × задачи по дому",
    "карманные деньги для детей × 6–12 лет × учёт и копилка",
    "настольные игры для детей × 4–8 лет × развитие внимания",
    "развивающие игры для детей × 3–6 лет × мелкая моторика",
)


def seeded_pool():
    return {"schema": SCHEMA, "items": [new_item(t) for t in SEED_TOPICS]}


def new_item(topic):
    return {"topic": topic, "runs": 0, "generated": 0, "added": 0,
            "empty_streak": 0, "status": "active"}


def load_pool(path):
    """Читает пул; при отсутствии или повреждении файла возвращает стартовый набор."""
    path = Path(path)
    if not path.exists():
        return seeded_pool()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get("items") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            raise ValueError("items_not_list")
        for it in items:
            if not isinstance(it, dict) or not isinstance(it.get("topic"), str):
                raise ValueError("bad_item")
            for key in ("runs", "generated", "added", "empty_streak"):
                if not isinstance(it.get(key), int):
                    raise ValueError("bad_counter")
            if it.get("status") not in ("active", "exhausted"):
                raise ValueError("bad_status")
        return {"schema": SCHEMA, "items": items}
    except (ValueError, OSError, json.JSONDecodeError):
        print("DISCOVERY_TOPICS_RESET: invalid file, seeded defaults")
        return seeded_pool()


def save_pool(path, pool):
    """Атомарная запись: временный файл в том же каталоге, затем os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(pool, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def active_count(items):
    return sum(1 for it in items if it["status"] == "active")


def pick_next(items):
    """Индекс следующей активной подтемы: наименьший runs, затем порядок списка."""
    best = None
    for idx, it in enumerate(items):
        if it["status"] != "active":
            continue
        if best is None or it["runs"] < items[best]["runs"]:
            best = idx
    return best


def record_run(item, generated, added):
    """Обновляет счётчики подтемы по итогам запуска и возвращает новый статус."""
    item["runs"] += 1
    item["generated"] += int(generated)
    item["added"] += int(added)
    item["empty_streak"] = item["empty_streak"] + 1 if added == 0 else 0
    if item["empty_streak"] >= EXHAUST_EMPTY_STREAK:
        item["status"] = "exhausted"
    elif (item["runs"] >= EXHAUST_MIN_RUNS and item["generated"] > 0
          and item["added"] / item["generated"] < EXHAUST_MIN_RATIO):
        item["status"] = "exhausted"
    return item["status"]


def word_key(text):
    """Нормализованное множество слов (регистр и знаки препинания не важны)."""
    return frozenset(re.findall(r"\w+", str(text).lower()))


def clean_topic(value):
    text = " ".join(str(value or "").split())
    if not text or len(text) > MAX_TOPIC_LEN:
        return None
    return text if word_key(text) else None


def filter_expansion(items, candidates, room):
    """Отбрасывает пустые, слишком длинные, дубликаты и перефразировки.

    Сравнение идёт по нормализованному множеству слов со всеми существующими
    подтемами (включая exhausted). Возвращает не больше min(EXPAND_MAX, room).
    """
    limit = min(EXPAND_MAX, max(0, room))
    seen = {word_key(it["topic"]) for it in items}
    added = []
    for raw in candidates:
        if len(added) >= limit:
            break
        text = clean_topic(raw)
        if text is None:
            continue
        key = word_key(text)
        if key in seen:
            continue
        seen.add(key)
        added.append(text)
    return added


def extract_candidates(parsed):
    """Строки из ответа расширения: список строк или объектов с полем topic."""
    if isinstance(parsed, dict):
        parsed = parsed.get("topics") or parsed.get("items") or []
    if not isinstance(parsed, list):
        return []
    out = []
    for item in parsed:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("topic"), str):
            out.append(item["topic"])
    return out


def _site(host):
    host = str(host or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def official_discontinuation(item):
    """True ТОЛЬКО при прямом официальном заявлении о снятии линейки с производства.

    Нужны: item["discontinued"] is True и https-источник заявления
    (item["discontinuation_source_url"]) на том же сайте, что и кандидат
    (или его поддомене). Отсутствие цены или карточки в каталоге снятием
    не считается.
    """
    if not isinstance(item, dict) or item.get("discontinued") is not True:
        return False
    try:
        src = urlsplit(str(item.get("discontinuation_source_url") or "").strip())
        cand = urlsplit(str(item.get("url") or "").strip())
    except ValueError:
        return False
    if src.scheme != "https" or not src.hostname or not cand.hostname:
        return False
    a, b = _site(src.hostname), _site(cand.hostname)
    return a == b or a.endswith("." + b)


def priority_key(item):
    """Сортировка кандидатов: сначала с открытой справкой/техспецификациями (https)."""
    if isinstance(item, dict):
        try:
            if urlsplit(str(item.get("help_or_specs_url") or "").strip()).scheme == "https":
                return 0
        except ValueError:
            pass
    return 1


def expansion_prompt(exclude_topics, count):
    listed = json.dumps(sorted(exclude_topics), ensure_ascii=False)
    return (
        f"НОВЫЕ ПОДТЕМЫ ДЛЯ ПОИСКА. Предложи {count} новых узких поисковых подтем для детского "
        "каталога (профиль kids-products) в формате «ниша × возраст × задача». "
        "Каждая подтема — самостоятельный продукт, приложение или подписка без подстраниц "
        "уже существующих брендов. Не повторяй и не перефразируй подтемы из списка исключений. "
        "Предпочитай подтемы с действующими продуктами, у которых открыта официальная справка "
        "или техспецификации. Линейку считай снятой с производства только при прямом официальном "
        "заявлении; отсутствие цены или карточки в каталоге снятием не является. "
        f"Исключения: {listed}. "
        'Return JSON array of strings only: ["...", "..."]'
    )
