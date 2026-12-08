from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Lang = Literal["it", "en"]
FactKey = Literal["trigger", "people", "inputs", "decisions", "volume_per_week",
                  "minutes_per_case", "heaviest_part", "errors", "delay_cost", "systems"]
NUMERIC_FACTS = {"volume_per_week", "minutes_per_case"}
UNKNOWN = "unknown"


class Facts(BaseModel):
    """value None = not asked yet; UNKNOWN = visitor does not know."""

    trigger: str | None = None
    people: str | None = None
    inputs: str | None = None
    decisions: str | None = None
    volume_per_week: float | Literal["unknown"] | None = None
    minutes_per_case: float | Literal["unknown"] | None = None
    heaviest_part: str | None = None
    errors: str | None = None
    delay_cost: str | None = None
    systems: list[str] | Literal["unknown"] | None = None
    document_types: list[str] = Field(default_factory=list)


class Question(BaseModel):
    fact: FactKey
    text: str
    input: Literal["text", "number", "choice"]
    options: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_options(self):
        if self.input == "choice":
            if not 2 <= len(self.options) <= 5:
                raise ValueError("a choice question needs 2 to 5 options")
        else:
            self.options = []
        return self


class Judgement(BaseModel):
    input: Literal["structured", "known_layout", "free"]
    criteria: Literal["rules", "rules_with_exceptions", "judgement"]
    error_cost: Literal["low", "medium", "high"]
    authority: bool
    ready_made: bool


def all_required(schema: dict) -> None:
    """In the schema sent to the model every field is required: a field with a default here would be
    optional there, and the model may then leave it out instead of answering."""
    schema["required"] = list(schema.get("properties", {}))


class StepDraft(BaseModel):
    model_config = ConfigDict(json_schema_extra=all_required)

    id: str
    title: str
    quote: str
    weight: int
    applies_to_share: float = Field(default=1.0, ge=0.0, le=1.0)
    some_cases: bool = False  # the visitor says the step happens only in some cases (share stated or not)


Role = Literal["rules", "ai", "person"]
Check = Literal["none", "rules", "person_sample", "person_uncertain", "person_all"]


class RoleAssignment(BaseModel):
    rule: int = Field(ge=1, le=6)
    main: Role
    also: Literal["none", "ai_prepares", "ai_draft", "rules_check", "ai_exceptions"]
    check: Check
    remaining_share: float


class Step(BaseModel):
    id: str
    title: str
    quote: str
    weight: int
    applies_to_share: float = Field(ge=0.0, le=1.0)
    judgement: Judgement | None
    role: RoleAssignment | None
    reason: str
    to_verify: bool = False
    some_cases: bool = False  # happens only in some cases; applies_to_share is 1 when no share was stated


class Numbers(BaseModel):
    volume_per_week: float
    minutes_per_case: float
    cases_per_month: float
    hours_today: float
    hours_after_expected: float
    hours_after_cautious: float
    person_cases_share: float


# How other software can connect to a tool the visitor named: a documented way for external programs,
# files to import and export, or not known. A closed answer from the model, never a promise.
Connection = Literal["documented", "files", "unknown"]


class SystemLink(BaseModel):
    name: str
    connection: Connection = "unknown"


class Build(BaseModel):
    points: int
    size: Literal["small", "medium", "large"]
    buy_step_ids: list[str]
    build_step_ids: list[str]
    systems: list[SystemLink] = Field(default_factory=list)  # maps stored before 2026-12-08 have none


class ProcessMap(BaseModel):
    audit_id: str
    lang: Lang
    main_finding: str
    steps: list[Step]
    numbers: Numbers | None
    build: Build
    missing: list[FactKey]
    partner: str | None
