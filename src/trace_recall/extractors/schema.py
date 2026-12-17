"""Production Experience Extraction JSON Schema for Structured Output."""

from typing import Any

EXPERIENCE_EXTRACTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "experiences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "subjects": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "owner": {
                                    "type": "string",
                                    "enum": ["USER", "SELF", "SHARED", "THIRD_PARTY", "UNKNOWN"]
                                },
                                "confidence": {"type": "number"},
                                "evidence": {"type": ["string", "null"]}
                            },
                            "required": ["owner", "confidence"]
                        }
                    },
                    "words": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "word": {"type": "string"},
                                "weight": {"type": "number"}
                            },
                            "required": ["word", "weight"]
                        }
                    }
                },
                "required": ["text", "subjects", "words"]
            }
        },
        "fact_candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject_owner": {
                        "type": "string",
                        "enum": ["USER", "SELF", "SHARED", "THIRD_PARTY", "UNKNOWN"]
                    },
                    "attribute": {"type": "string"},
                    "fact_text": {"type": "string"},
                    "evidence": {"type": "string"},
                    "confidence": {"type": "number"}
                },
                "required": ["subject_owner", "attribute", "fact_text", "evidence", "confidence"]
            }
        }
    },
    "required": ["experiences"]
}

EXPERIENCE_EXTRACTION_RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "experience_extraction",
        "schema": EXPERIENCE_EXTRACTION_JSON_SCHEMA
    }
}
