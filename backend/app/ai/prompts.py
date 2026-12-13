"""Load versioned prompt files from app/prompts/<task>.md and register their output schemas."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.ai.schemas import (
    AccountBriefOutput,
    CallNotesOutput,
    ContentDraftOutput,
    NextBestActionOutput,
    OutreachPersonalizeOutput,
    ProposalDraftOutput,
    RegSummarizeOutput,
    ReplyClassifyOutput,
    SignalScoreOutput,
    TenderExtractOutput,
    TenderFilterOutput,
    TenderGoNoGoOutput,
    TenderScoreOutput,
)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# task_id -> output schema. A task needs both an entry here and a prompt file.
TASK_SCHEMAS: dict[str, type[BaseModel]] = {
    "tender_filter": TenderFilterOutput,
    "tender_extract": TenderExtractOutput,
    "tender_score": TenderScoreOutput,
    "tender_go_no_go": TenderGoNoGoOutput,
    "reg_summarize": RegSummarizeOutput,
    "next_best_action": NextBestActionOutput,
    "signal_score": SignalScoreOutput,
    "account_brief": AccountBriefOutput,
    "call_notes": CallNotesOutput,
    "proposal_draft": ProposalDraftOutput,
    "outreach_personalize": OutreachPersonalizeOutput,
    "reply_classify": ReplyClassifyOutput,
    "content_draft": ContentDraftOutput,
}

_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_VAR = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


@dataclass(frozen=True)
class PromptSpec:
    task_id: str
    version: str
    purpose: str  # fast | long
    temperature: float
    system: str
    user_template: str
    schema: type[BaseModel]

    def render(self, inputs: dict[str, Any]) -> str:
        def repl(m: re.Match[str]) -> str:
            key = m.group(1)
            if key not in inputs:
                raise KeyError(f"Prompt '{self.task_id}' needs input '{key}'")
            return str(inputs[key])

        return _VAR.sub(repl, self.user_template)

    def json_schema(self) -> dict[str, Any]:
        return self.schema.model_json_schema()


def _parse_front_matter(raw: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in raw.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta


@lru_cache
def load_prompt(task_id: str) -> PromptSpec:
    if task_id not in TASK_SCHEMAS:
        raise KeyError(f"Unknown AI task '{task_id}'")
    text = (PROMPTS_DIR / f"{task_id}.md").read_text(encoding="utf-8")
    m = _FRONT_MATTER.match(text)
    if not m:
        raise ValueError(f"Prompt file for '{task_id}' has no front matter")
    meta = _parse_front_matter(m.group(1))
    body = text[m.end() :]
    if "## User" not in body:
        raise ValueError(f"Prompt file for '{task_id}' has no '## User' section")
    system_part, user_part = body.split("## User", 1)
    system = system_part.replace("## System", "", 1).strip()
    return PromptSpec(
        task_id=task_id,
        version=meta.get("version", "1"),
        purpose=meta.get("purpose", "fast"),
        temperature=float(meta.get("temperature", "0.1")),
        system=system,
        user_template=user_part.strip(),
        schema=TASK_SCHEMAS[task_id],
    )
