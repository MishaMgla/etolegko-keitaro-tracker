"""Сверка формы ответов fake с фикстурами эмулятора."""

import pytest


def assert_shape(actual: object, expected: object) -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        assert actual.keys() >= expected.keys()
        for key, value in expected.items():
            assert_shape(actual[key], value)
    elif isinstance(expected, list):
        assert isinstance(actual, list)
        assert len(actual) >= len(expected)
        for item, reference in zip(actual, expected, strict=False):
            assert_shape(item, reference)


def test_shape_checks_nested_keys_and_empty_lists() -> None:
    assert_shape(
        {"offers": [{"id": 1, "extra": True}], "filters": []}, {"offers": [{"id": 2}], "filters": []}
    )
    with pytest.raises(AssertionError):
        assert_shape({"offers": [{}]}, {"offers": [{"id": 2}]})
    with pytest.raises(AssertionError):
        assert_shape({"offers": []}, {"offers": [{"id": 2}]})
