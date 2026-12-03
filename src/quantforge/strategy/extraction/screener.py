# src/quantforge/strategy/extraction/screener.py

"""
Pre-extraction screener.

One cheap LLM call (~300 input tokens) on title + abstract only.
Decides whether a paper is worth running the full 3-call extraction pipeline.

A paper proceeds if it describes an implementable trading strategy with
at least explicit entry rules. Papers that only report findings, test
hypotheses, or propose theoretical models are skipped.

Cost: ~$0.00005 per paper — essentially free compared to full extraction.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

from quantforge.llm.budget import BudgetManager
from quantforge.llm.provider import LLMRequest, LLMProviderError

logger = logging.getLogger(__name__)

SCREENING_SYSTEM_PROMPT = """You are a systematic trading research analyst.
Your task is to decide whether a research paper describes an implementable trading strategy.

You must respond with a valid JSON object only. No preamble, no explanation, no markdown fences.
"""

SCREENING_PROMPT_TEMPLATE = """Assess whether this paper describes an implementable trading strategy.

TITLE: {title}

ABSTRACT:
{abstract}

A paper is worth extracting (proceed=true) if it has AT LEAST TWO of:
- An explicit entry condition or signal (not just a hypothesis)
- A specific asset class and instrument
- Defined data inputs (price, volume, returns, etc.)
- A testable, mechanical rule

A paper should be skipped (proceed=false) if it:
- Only reports factor loadings, regression coefficients, or statistical findings
- Describes market microstructure without trading rules
- Proposes a theoretical model with no implementation
- Tests an existing well-known strategy without meaningful modification
- Is a survey, review, or literature summary

REQUIRED OUTPUT FORMAT (JSON only):
{{
  "proceed": true or false,
  "reason": "<one sentence explaining the decision>",
  "signals_found": ["<signal 1>", "<signal 2>"]
}}"""


@dataclass
class ScreeningResult:
    """Result of the pre-extraction screening call."""
    proceed: bool
    reason: str
    signals_found: list[str]
    input_tokens: int = 0
    output_tokens: int = 0
    success: bool = True
    error: str | None = None

    @classmethod
    def skip(cls, reason: str, error: str | None = None) -> "ScreeningResult":
        """Return a skip result — paper will not be extracted."""
        return cls(
            proceed=False,
            reason=reason,
            signals_found=[],
            success=error is None,
            error=error,
        )

    @classmethod
    def proceed_result(cls, reason: str, signals: list[str]) -> "ScreeningResult":
        """Return a proceed result — paper will be extracted."""
        return cls(
            proceed=True,
            reason=reason,
            signals_found=signals,
        )


# ---------------------------------------------------------------------------
# JSON parsing helpers — tolerant of LLM output drift
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)


def _strip_markdown_fences(text: str) -> str:
    """Remove markdown code fences, keeping the inner content."""
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    if text.lstrip().startswith("```"):
        text = text.lstrip()
        _, _, rest = text.partition("\n")
        return rest.strip()
    return text.strip()


def _extract_json_object(text: str) -> str:
    """Return the first {...} block in text, or raise JSONDecodeError."""
    match = _OBJECT_RE.search(text)
    if not match:
        raise json.JSONDecodeError("No JSON object found in response", text, 0)
    return match.group(0)


def _parse_screening_response(content: str) -> dict:
    """
    Parse JSON from a screening response.

    Handles raw JSON, markdown-fenced JSON, and prose around the JSON.
    """
    if not content or not content.strip():
        raise json.JSONDecodeError("Empty response", content or "", 0)

    candidate = _strip_markdown_fences(content)

    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed
        raise json.JSONDecodeError(
            f"Expected JSON object, got {type(parsed).__name__}", candidate, 0
        )
    except json.JSONDecodeError:
        pass

    object_text = _extract_json_object(candidate)
    return json.loads(object_text)


async def screen_paper(
    title: str,
    abstract: str,
    budget_manager: BudgetManager,
    paper_id: str | None = None,
    max_tokens: int = 200,
) -> ScreeningResult:
    """
    Screen a paper before running full extraction.

    Sends only title + abstract — no PDF content, no sections.
    Returns ScreeningResult.proceed=False to skip extraction entirely.

    Args:
        title: Paper title.
        abstract: Paper abstract text.
        budget_manager: LLM budget manager — call is tracked and budgeted.
        paper_id: For per-paper budget tracking.
        max_tokens: Output token budget — small, this is a binary decision.

    Returns:
        ScreeningResult with proceed flag and reason.
    """
    if not abstract or not abstract.strip():
        logger.info(
            "Paper %s: no abstract — skipping screening, defaulting to proceed",
            paper_id or title[:40],
        )
        return ScreeningResult.proceed_result(
            reason="No abstract available — proceeding without screening.",
            signals=[],
        )

    prompt = SCREENING_PROMPT_TEMPLATE.format(
        title=title,
        abstract=abstract[:1500],  # cap abstract length
    )

    request = LLMRequest(
        system_prompt=SCREENING_SYSTEM_PROMPT,
        prompt=prompt,
        max_tokens=max_tokens,
        temperature=0.0,  # binary decision — fully deterministic
    )

    try:
        response = await budget_manager.call(
            request=request,
            task="strategy_screening",
            paper_id=paper_id,
        )

        parsed = _parse_screening_response(response.content)
        proceed = bool(parsed.get("proceed", False))
        reason = parsed.get("reason", "No reason provided.")
        signals = parsed.get("signals_found", [])

        result = ScreeningResult(
            proceed=proceed,
            reason=reason,
            signals_found=signals,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            success=True,
        )

        logger.info(
            "Screening [%s]: proceed=%s — %s",
            (paper_id or title[:40]),
            proceed,
            reason,
        )
        return result

    except json.JSONDecodeError as e:
        logger.warning(
            "Screening: malformed JSON for paper %s (%s) — retrying once.",
            paper_id, e,
        )
        try:
            retry_request = LLMRequest(
                system_prompt=(
                    "Respond with a single JSON object and nothing else. "
                    "No markdown, no prose, no code fences."
                ),
                prompt=prompt,
                max_tokens=max_tokens,
                temperature=0.0,
            )
            retry_response = await budget_manager.call(
                request=retry_request,
                task="strategy_screening",
                paper_id=paper_id,
            )
            parsed = _parse_screening_response(retry_response.content)
            return ScreeningResult(
                proceed=bool(parsed.get("proceed", False)),
                reason=parsed.get("reason", "No reason provided."),
                signals_found=parsed.get("signals_found", []),
                input_tokens=response.input_tokens + retry_response.input_tokens,
                output_tokens=response.output_tokens + retry_response.output_tokens,
                success=True,
            )
        except (json.JSONDecodeError, LLMProviderError) as e2:
            logger.warning(
                "Screening: retry failed (%s) — defaulting to PROCEED "
                "(fail-open: a parse error is not a reason to skip).",
                e2,
            )
            return ScreeningResult.proceed_result(
                reason="Screening response unparseable after retry; proceeding.",
                signals=[],
            )

    except LLMProviderError as e:
        logger.error("Screening: LLM provider error for paper %s: %s", paper_id, e)
        return ScreeningResult.proceed_result(
            reason="Screening call failed (provider error); proceeding.",
            signals=[],
        )

    except Exception as e:
        logger.error("Screening: unexpected error for paper %s: %s", paper_id, e)
        return ScreeningResult.proceed_result(
            reason="Screening call failed unexpectedly; proceeding.",
            signals=[],
        )