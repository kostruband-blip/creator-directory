"""Read-only discovery collector for the legacy Creator Directory."""
import json
from pathlib import Path
from urllib.parse import urlsplit

from discovery.candidate_queue import CandidateQueue


def load_source_record(source_path, candidate_id):
    """Load exactly one record by id; never modify the source file."""
    source_path = Path(source_path)
    data = json.loads(source_path.read_text(encoding="utf-8-sig"))
    records = data.get("tools", [])
    if not isinstance(records, list):
        raise ValueError("Source field 'tools' must be a list")

    matches = [
        item for item in records
        if isinstance(item, dict) and item.get("id") == candidate_id
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one record for id={candidate_id!r}; found {len(matches)}"
        )

    record = matches[0]
    name = record.get("name")
    url = record.get("url")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Candidate name is missing")
    if not isinstance(url, str):
        raise ValueError("Candidate URL is missing")

    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Candidate URL must be an absolute HTTP(S) URL")

    return record


def collect_one(source_path, candidate_id, queue=None):
    """Read one source record and enqueue it as unverified discovery data."""
    record = load_source_record(source_path, candidate_id)
    if queue is None:
        queue = CandidateQueue()
    result = queue.enqueue(
        url=record["url"],
        name=record["name"],
        origin=f"creator-directory:{Path(source_path).resolve()}",
        discovered_data={"source_record": record, "verification": "unverified"},
    )
    return result
