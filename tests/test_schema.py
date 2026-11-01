import pytest

from evo_harness.schema import SchemaValidationError, validate_schema


def test_required_and_type_are_enforced():
    schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}, "top_k": {"type": "integer"}},
        "required": ["path"],
    }

    with pytest.raises(SchemaValidationError, match="path is required"):
        validate_schema({"top_k": "3"}, schema)

    with pytest.raises(SchemaValidationError, match="top_k must be integer"):
        validate_schema({"path": "a", "top_k": "3"}, schema)


def test_bool_is_not_integer_or_number():
    schema = {"type": "object", "properties": {"n": {"type": "integer"}}}
    with pytest.raises(SchemaValidationError, match="n must be integer"):
        validate_schema({"n": True}, schema)


def test_bounds_enum_length_and_additional_properties():
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "mode": {"enum": ["fast", "quality"], "minLength": 4},
            "count": {"minimum": 1, "maximum": 2},
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": 2,
                "items": {"type": "string", "minLength": 2},
            },
        },
    }

    validate_schema({"mode": "fast", "count": 2, "items": ["ok"]}, schema)

    with pytest.raises(SchemaValidationError, match="bad is not an allowed"):
        validate_schema({"bad": True}, schema)
    with pytest.raises(SchemaValidationError, match="mode must be one of"):
        validate_schema({"mode": "tiny"}, schema)
    with pytest.raises(SchemaValidationError, match="count must be <="):
        validate_schema({"count": 3}, schema)
    with pytest.raises(SchemaValidationError, match="items\\[0\\] length"):
        validate_schema({"items": ["x"]}, schema)
