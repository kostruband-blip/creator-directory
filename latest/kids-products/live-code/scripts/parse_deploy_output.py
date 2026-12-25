#!/usr/bin/env python3
"""FIX-2: парсинг вывода `vercel --prod` в deployment_id / deployment_url.

Vercel CLI печатает при успешном деплое строки вида:

    Inspect         https://vercel.com/<scope>/<project>/<id>
    Production      https://<project>-<hash>-<scope>.vercel.app

Из строки `Inspect` берётся последний сегмент пути как deployment_id, из
строки `Production` — URL как deployment_url. ANSI escape-последовательности
удаляются до парсинга. Если какая-либо из строк отсутствует — соответствующее
значение пусто (в .last-deploy-status.json записывается null, ничего не
выдумывается).

Считывает вывод из stdin, на stdout печатает "<deployment_id>\\t<deployment_url>".
"""
import re
import sys

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_URL = re.compile(r"https?://\S+")


def parse(output):
    """Return (deployment_id, deployment_url) — None для отсутствующих строк."""
    clean = _ANSI.sub("", output or "")
    dep_id = None
    dep_url = None
    for line in clean.splitlines():
        s = line.strip()
        if not s:
            continue
        m = _URL.search(s)
        if not m:
            continue
        url = m.group(0)
        if s.startswith("Production"):
            dep_url = url
        elif s.startswith("Inspect"):
            dep_id = url.rstrip("/").rsplit("/", 1)[-1]
    return dep_id, dep_url


if __name__ == "__main__":
    _id, _url = parse(sys.stdin.read())
    print(f"{_id or ''}\t{_url or ''}")
