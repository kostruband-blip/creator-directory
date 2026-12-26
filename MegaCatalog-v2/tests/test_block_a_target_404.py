"""Блок A: регрессионные тесты обработки HTTP 404 и fallback ( kids-6-check-04 ).

Воспроизводит реальные дефекты из запуска kids-6-check-04:
- Sago Mini World: fallback-прокси вернул 200, но текст явно сообщает,
  что целевой URL вернул 404 (Error 404—Not Found) — страница должна
  отклониться как evidence source.
- Explicit target 404: содержательный текст fallback не оправдывает
  ошибку целевого URL.

Тест локальный: без network, без платных API.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.content_validator import classify_page, _has_target_error_message


def _page(text, target=None, proxy=None, html=""):
    return {"text": text, "target_http_status": target, "proxy_http_status": proxy, "html": html}


def test_sago_404_text_fallback_rejected():
    """Sago Mini World /payment: fallback 200, текст с Error 404—Not Found."""
    text = (
        "Title: 404 URL Source: https://sagomini.com/payment "
        "Warning: Target URL returned error 404: Not Found "
        "Markdown Content: [Piknik](https://playpiknik.com/) [School](https://sagomini.com/school/) "
        "## Error 404—Not Found Sorry! The page requested does no longer exist "
        "or is temporarily unavailable. Double-check the address you have written."
    )
    r = classify_page(_page(text, target=403, proxy=200))
    assert r["usable"] is False, "404-ошибочный текст fallback должен быть rejected"
    assert r["content_status"] != "valid_content"


def test_target_404_with_substantive_fallback_rejected():
    """Target 404 + proxy 200 + содержательный текст — reject."""
    text = (
        "A documentation page with substantial real content about the product, "
        "its features, pricing plans, and how users can get started with the service."
    )
    r = classify_page(_page(text, target=404, proxy=200))
    assert r["usable"] is False, "явный target 404 не оправдывает fallback-200"
    assert r["reason"] == "target_http_404_explicit"


def test_target_403_with_real_content_accepted():
    """403 ≠ 404: реальное содержимое fallback при 403 допускается."""
    text = (
        "A real page about the product with many details, features, and pricing "
        "information that users need to know before making a decision about the service."
    )
    r = classify_page(_page(text, target=403, proxy=200))
    assert r["usable"] is True, "403 + реальное содержание должно быть accepted"


def test_target_200_valid_content_accepted():
    text = (
        "A normal product page with substantial content, features, and pricing "
        "details available for users to read and understand."
    )
    r = classify_page(_page(text, target=200, proxy=None))
    assert r["usable"] is True
    assert r["content_status"] == "valid_content"


def test_target_error_message_in_text_without_target_status():
    """Текст с явным сообщением об ошибке целевого URL — reject даже без target-status."""
    text = (
        "Title: 404 Warning: Target URL returned error 404: Not Found "
        "Error 404—Not Found Sorry! The page requested does no longer exist."
    )
    r = classify_page(_page(text, target=None, proxy=200))
    assert r["usable"] is False, "явное сообщение об ошибке целевого URL → rejected"


def test_has_target_error_message_helper():
    assert _has_target_error_message("Target URL returned error 404: Not Found") is True
    assert _has_target_error_message("## Error 404—Not Found") is True
    assert _has_target_error_message("Title: 404") is True
    assert _has_target_error_message("A normal page about the product features and pricing") is False


if __name__ == "__main__":
    for fn in [
        test_sago_404_text_fallback_rejected,
        test_target_404_with_substantive_fallback_rejected,
        test_target_403_with_real_content_accepted,
        test_target_200_valid_content_accepted,
        test_target_error_message_in_text_without_target_status,
        test_has_target_error_message_helper,
    ]:
        fn()
        print("PASS", fn.__name__)
    print("ALL BLOCK A TESTS PASSED")
