from research.gemini_dispatcher import _retry_seconds

tests = [
    ('retryDelay', '"retryDelay": "17s"', 17),
    ('retrydelay', '"retrydelay": "23s"', 23),
    ('retry in', 'retry in 31s', 31),
]

for name, value, expected in tests:
    actual = _retry_seconds(value)
    print(name, actual, 'PASS' if actual == expected else 'FAIL')
    assert actual == expected
