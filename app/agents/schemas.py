"""Structured outputs. `...Out` classes are what the models return; the others are stored."""
from typing import Literal

from pydantic import BaseModel, Field

RequirementKind = Literal["functional", "non_functional", "constraint", "out_of_scope"]
IssueKind = Literal["ambiguity", "contradiction", "gap"]


class Persona(BaseModel):
    name: str
    description: str


class RequirementOut(BaseModel):
    kind: RequirementKind
    title: str
    description: str
    source: str = Field(description="Reference of the specification part, such as C3")


class IssueOut(BaseModel):
    kind: IssueKind
    problem: str
    question: str
    sources: list[str] = Field(description="References such as C3")


class ProfileOut(BaseModel):
    summary: str
    goals: list[str]
    personas: list[Persona]
    requirements: list[RequirementOut]
    issues: list[IssueOut]


class Check(BaseModel):
    passed: bool
    comment: str


class ChecklistOut(BaseModel):
    """One field per item, so that the schema itself refuses an incomplete checklist."""

    coverage: Check
    faithfulness: Check
    classification: Check
    atomicity: Check
    contradictions: Check
    gaps: Check


class ChecklistItem(Check):
    item: str


class Problem(BaseModel):
    target: str
    instruction: str


class CritiqueOut(BaseModel):
    checklist: ChecklistOut
    problems: list[Problem]


class RequirementUpdate(RequirementOut):
    id: str


class RefineOut(BaseModel):
    add: list[RequirementOut]
    update: list[RequirementUpdate]
    remove: list[str]
    add_issues: list[IssueOut]


class Requirement(BaseModel):
    id: str
    kind: RequirementKind
    title: str
    description: str
    section: str


class Issue(BaseModel):
    key: str
    kind: IssueKind
    problem: str
    question: str
    sections: list[str]


class Analysis(BaseModel):
    summary: str = ""
    goals: list[str] = []
    personas: list[Persona] = []
    requirements: list[Requirement] = []
    issues: list[Issue] = []
    guidelines: list[str] = []
    checklist: list[ChecklistItem] = []
    iterations: int = 0


class AnswerOut(BaseModel):
    key: str
    answer: str


class AnswersOut(BaseModel):
    answers: list[AnswerOut]


class EpicOut(BaseModel):
    title: str
    description: str
    requirement_ids: list[str]
    guidelines: list[str]


class EnablerOut(EpicOut):
    pass


class SpikeOut(BaseModel):
    title: str
    question: str
    requirement_ids: list[str]
    guidelines: list[str]


class PlanOut(BaseModel):
    epics: list[EpicOut] = Field(min_length=1)
    enablers: list[EnablerOut]
    spikes: list[SpikeOut]


class Criterion(BaseModel):
    given: str = Field(min_length=3)
    when: str = Field(min_length=3)
    then: str = Field(min_length=3)
    negative: bool = Field(description="True when it describes an error, a refusal or a limit")


class StoryOut(BaseModel):
    title: str = Field(min_length=3)
    persona: str = Field(min_length=2)
    goal: str = Field(min_length=3)
    benefit: str = Field(min_length=3)
    requirement_ids: list[str] = Field(min_length=1)
    needs_negative_case: bool
    acceptance_criteria: list[Criterion] = Field(min_length=2)
    subtasks: list[str] = Field(min_length=1)
    guidelines: list[str]


class StoriesOut(BaseModel):
    stories: list[StoryOut] = Field(min_length=1)


ItemType = Literal["epic", "story", "subtask", "enabler", "spike"]


class ItemData(BaseModel):
    """Content of one backlog item. Fields that do not apply to its type stay empty."""

    title: str = Field(min_length=1, max_length=250)
    description: str = ""
    persona: str = ""
    goal: str = ""
    benefit: str = ""
    acceptance_criteria: list[Criterion] = []
    requirement_ids: list[str] = []
    sections: list[str] = []
    guidelines: list[str] = []

    @property
    def sentence(self) -> str:
        return f"As a {self.persona}, I want {self.goal} so that {self.benefit}." if self.persona else ""


class Item(BaseModel):
    key: str
    parent_key: str | None = None
    type: ItemType
    data: ItemData
