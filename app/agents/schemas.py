"""Structured outputs. `...Out` classes are what the models return; the others are stored."""
import re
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


class AnswerWithSources(BaseModel):
    found: bool
    answer: str
    sources: list[str]


class SummaryOut(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)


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


class Placement(BaseModel):
    requirement_id: str
    epic_number: int


class PlacementOut(BaseModel):
    placements: list[Placement]


class Criterion(BaseModel):
    given: str = Field(min_length=3)
    when: str = Field(min_length=3)
    then: str = Field(min_length=3)
    negative: bool = Field(description="True when it describes an error, a refusal or a limit")


Points = Literal[1, 2, 3, 5, 8, 13]
Priority = Literal["must", "should", "could", "wont"]


class StoryOut(BaseModel):
    title: str = Field(min_length=3)
    persona: str = Field(min_length=2)
    goal: str = Field(min_length=3)
    benefit: str = Field(min_length=3)
    requirement_ids: list[str] = Field(min_length=1)
    needs_negative_case: bool
    acceptance_criteria: list[Criterion] = Field(min_length=2)
    subtasks: list[str] = Field(min_length=1)
    points: Points
    points_reason: str = Field(min_length=5)
    priority: Priority
    priority_reason: str = Field(min_length=5)
    guidelines: list[str]


class StoriesOut(BaseModel):
    stories: list[StoryOut] = Field(min_length=1)


class InvestOut(BaseModel):
    key: str
    independent: bool
    negotiable: bool
    valuable: bool
    estimable: bool
    small: bool
    testable: bool
    problem: str = Field(description="What to fix, empty when every criterion is met")


class ReviewOut(BaseModel):
    stories: list[InvestOut]


class RewrittenStory(StoryOut):
    key: str


class RewriteOut(BaseModel):
    stories: list[RewrittenStory] = Field(min_length=1)


class Quality(BaseModel):
    """Result of the quality gate. A story with problems is flagged in the interface."""

    invest: dict[str, bool] = {}
    problems: list[str] = []


ItemType = Literal["epic", "story", "subtask", "enabler", "spike"]


_FRENCH_SUBJECT = re.compile(
    r"(je|tu|il|elle|on|nous|vous|ils|elles|le|la|les|un|une|des|mon|ma|mes|son|sa|ses|leurs?|ce|cette|ces|chaque|tous|toutes)\b"
    r"|[jl]['’]", re.IGNORECASE)


def french_sentence(persona: str, goal: str, benefit: str) -> str:
    """Models give the benefit as an infinitive ("éviter une erreur") or as a clause ("je suis sûr"): both must read well."""
    def join(word: str, text: str) -> str:
        return f"{word[:-1]}'{text}" if text[:1].lower() in "aeiouyéèêàâîôh" else f"{word} {text}"

    reason = f"car ainsi {benefit}" if _FRENCH_SUBJECT.match(benefit) else join("afin de", benefit)
    return f"{join('En tant que', persona)}, je veux {goal}{',' if reason.startswith('car') else ''} {reason}."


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
    points: Points | None = None
    points_reason: str = ""
    priority: Priority | None = None
    priority_reason: str = ""
    quality: Quality | None = None
    language: Literal["en", "fr"] = "en"

    @property
    def sentence(self) -> str:
        if not self.persona:
            return ""
        if self.language == "fr":
            return french_sentence(self.persona, self.goal, self.benefit)
        article = "an" if self.persona[:1].lower() in "aeiou" else "a"
        goal = self.goal if self.goal.lower().startswith("to ") else f"to {self.goal}"
        return f"As {article} {self.persona}, I want {goal} so that {self.benefit}."


class Item(BaseModel):
    key: str
    parent_key: str | None = None
    type: ItemType
    data: ItemData
