"""Validated shapes for what the model extracts from client notes."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


@dataclass(frozen=True)
class Notice:
    """A warning for the consultant. The code is logged and counted; the message is not."""

    code: str
    message: str
    # 1-based requirement number when the notice is about one requirement.
    requirement: int | None = None

# explicit: the notes state it. inferred: follows clearly from what they state.
# assumption: a guess, which the consultant must confirm.
Kind = Literal["explicit", "inferred", "assumption"]
KINDS = ("explicit", "inferred", "assumption")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeatureRef(_Strict):
    product: str
    feature: str


class Requirement(_Strict):
    text: str = Field(min_length=1)
    quote: str = ""
    kind: Kind
    mandatory: bool
    quantity: int | None = Field(default=None, ge=0)
    quantity_unit: str | None = None
    features: list[FeatureRef] = Field(default_factory=list)
    # Set by code, never by the model: whether the quote appears in the notes.
    quote_found: bool = False


class Question(_Strict):
    question: str = Field(min_length=1)
    why: str = ""


class Extraction(_Strict):
    requirements: list[Requirement]
    unknowns: list[str] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)


def output_schema(catalogue: list[tuple[str, str]]) -> dict:
    """JSON schema the model must follow. Feature names are limited to the catalogue."""
    if catalogue:
        feature_ref = {
            "type": "object",
            "properties": {
                "product": {"type": "string", "enum": sorted({p for p, _ in catalogue})},
                "feature": {"type": "string", "enum": sorted({f for _, f in catalogue})},
            },
            "required": ["product", "feature"],
        }
        features = {"type": "array", "items": feature_ref}
    else:
        features = {"type": "array", "maxItems": 0}
    return {
        "type": "object",
        "properties": {
            "requirements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "quote": {"type": "string"},
                        "kind": {"type": "string", "enum": list(KINDS)},
                        "mandatory": {"type": "boolean"},
                        "quantity": {"type": ["integer", "null"]},
                        "quantity_unit": {"type": ["string", "null"]},
                        "features": features,
                    },
                    "required": ["text", "quote", "kind", "mandatory", "quantity", "quantity_unit", "features"],
                },
            },
            "unknowns": {"type": "array", "items": {"type": "string"}},
            "questions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"question": {"type": "string"}, "why": {"type": "string"}},
                    "required": ["question", "why"],
                },
            },
        },
        "required": ["requirements", "unknowns", "questions"],
    }
