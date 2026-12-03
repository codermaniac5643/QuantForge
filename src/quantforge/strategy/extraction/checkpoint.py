# src/quantforge/strategy/extraction/checkpoint.py

"""
Stage checkpointing for the extraction pipeline.

Persists the outputs of Call 1 (routing) and Call 2 (extraction) to
``scratch/checkpoints/<paper_id>/`` so that failures in deterministic
guards, Call 3 (validation), or spec assembly can resume without
re-running the two expensive LLM calls.

Design:
- One file per stage: stage1_routing.json, stage2_extraction.json,
  stage2_manifest.json
- The manifest carries a content hash so stale checkpoints are rejected
  (e.g. if the prompt, model, or section set changes between runs)
- Resume is OPT-IN via env var QUANTFORGE_RESUME=1
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

# Checkpoints live next to scratch/ so they survive test runs.
DEFAULT_CHECKPOINT_ROOT = Path("scratch") / "checkpoints"

# Prompt version — bump manually whenever files under
# llm/prompts/strategy/*.txt change, so stale checkpoints are invalidated.
# (Reading a version from disk is deliberately avoided — the prompt files
# are edited together, so a single bump point is cleaner than hashing them.)
STRATEGY_PROMPT_VERSION = "extraction-v15"

# Bump this when the checkpoint schema itself changes so old files are ignored.
CHECKPOINT_SCHEMA_VERSION = 1


def resume_enabled() -> bool:
    """Checkpoints are opt-in — set QUANTFORGE_RESUME=1 to enable."""
    return os.environ.get("QUANTFORGE_RESUME", "0") == "1"


def checkpoint_root() -> Path:
    """Override via QUANTFORGE_CHECKPOINT_DIR for tests / CI."""
    root = os.environ.get("QUANTFORGE_CHECKPOINT_DIR")
    return Path(root) if root else DEFAULT_CHECKPOINT_ROOT


# ---------------------------------------------------------------------------
# JSON coercion — handle dataclasses, enums, UUID, datetime, set
# ---------------------------------------------------------------------------

def _to_jsonable(obj: Any) -> Any:
    """
    Recursively convert an object to something json.dumps can handle.

    Handles: dataclasses, Pydantic v2 (model_dump), Enum, UUID,
    datetime/date, set/frozenset, tuple, dict, list, primitives.
    """
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, UUID):
        return str(obj)
    if isinstance(obj, (set, frozenset)):
        return sorted(_to_jsonable(v) for v in obj)
    if isinstance(obj, tuple):
        return [_to_jsonable(v) for v in obj]
    if isinstance(obj, list):
        return [_to_jsonable(v) for v in obj]
    if isinstance(obj, dict):
        return {str(k): _to_jsonable(v) for k, v in obj.items()}
    # Pydantic v2
    if hasattr(obj, "model_dump"):
        try:
            return _to_jsonable(obj.model_dump())
        except Exception:  # pragma: no cover — defensive
            pass
    # Pydantic v1 / plain dataclass
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return _to_jsonable(dataclasses.asdict(obj))
    if hasattr(obj, "__dict__"):
        return _to_jsonable(vars(obj))
    raise TypeError(f"Cannot serialise {type(obj).__name__} to JSON")


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

@dataclass
class CheckpointManifest:
    """Lightweight index written alongside the stage files."""
    paper_id: str
    schema_version: int
    created_at: float
    updated_at: float
    stage1_complete: bool = False
    stage2_complete: bool = False
    content_hash: str = ""
    model_name: str | None = None
    prompt_version: str | None = None
    sections_used: list[int] = field(default_factory=list)
    filtered_indices: list[int] = field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


def _compute_content_hash(
    paper_id: str,
    sections_used: list[int],
    filtered_indices: list[int],
    model_name: str | None,
    prompt_version: str | None,
) -> str:
    """
    Stable hash of the inputs that affect Call 1/2 output.

    If any of these change (prompt edited, model upgraded, section set
    altered), the checkpoint is considered stale and Call 1/2 rerun.
    """
    payload = json.dumps(
        {
            "paper_id": paper_id,
            "sections_used": sorted(sections_used),
            "filtered_indices": sorted(filtered_indices),
            "model_name": model_name or "",
            "prompt_version": prompt_version or "",
            "schema_version": CHECKPOINT_SCHEMA_VERSION,
        },
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Atomic write — never leave a half-written checkpoint on crash
# ---------------------------------------------------------------------------

def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_name, path)  # atomic on POSIX
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class ExtractionCheckpoint:
    """
    Manages stage checkpoints for a single paper.

    Usage in pipeline::

        ckpt = ExtractionCheckpoint(paper_id)
        if resume_enabled() and ckpt.can_resume(sections_used, filtered_indices, model, prompt_v):
            routing, extraction = ckpt.load_stage1_stage2()
            # skip Call 1 + Call 2
        else:
            routing = await run_routing(...)
            ckpt.save_stage1(routing, sections_used, filtered_indices, model, prompt_v)
            extraction = await run_extraction(...)
            ckpt.save_stage2(extraction, input_tokens=..., output_tokens=..., cost=...)
    """

    def __init__(self, paper_id: str, root: Path | None = None) -> None:
        self.paper_id = paper_id
        self.root = (root or checkpoint_root()) / paper_id
        self.stage1_path = self.root / "stage1_routing.json"
        self.stage2_path = self.root / "stage2_extraction.json"
        self.manifest_path = self.root / "stage2_manifest.json"

    # ---- introspection ----------------------------------------------------

    def exists(self) -> bool:
        return self.manifest_path.exists()

    def _read_manifest(self) -> CheckpointManifest | None:
        if not self.manifest_path.exists():
            return None
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            return CheckpointManifest(**data)
        except Exception as e:  # pragma: no cover — corrupted manifest
            logger.warning("Checkpoint manifest unreadable for %s: %s", self.paper_id, e)
            return None

    def can_resume(
        self,
        sections_used: list[int],
        filtered_indices: list[int],
        model_name: str | None,
        prompt_version: str | None,
    ) -> bool:
        """True if a complete, non-stale stage1+stage2 checkpoint is available."""
        manifest = self._read_manifest()
        if manifest is None:
            return False
        if manifest.schema_version != CHECKPOINT_SCHEMA_VERSION:
            logger.info(
                "Checkpoint for %s has schema v%d (expected v%d) — ignoring",
                self.paper_id, manifest.schema_version, CHECKPOINT_SCHEMA_VERSION,
            )
            return False
        if not (manifest.stage1_complete and manifest.stage2_complete):
            return False
        if not (self.stage1_path.exists() and self.stage2_path.exists()):
            return False
        expected = _compute_content_hash(
            self.paper_id, sections_used, filtered_indices, model_name, prompt_version,
        )
        if manifest.content_hash != expected:
            logger.info(
                "Checkpoint for %s is stale (hash %s != %s) — Call 1/2 will rerun",
                self.paper_id, manifest.content_hash, expected,
            )
            return False
        return True

    # ---- save -------------------------------------------------------------

    def save_stage1(
        self,
        routing: Any,
        sections_used: list[int],
        filtered_indices: list[int],
        model_name: str | None,
        prompt_version: str | None,
    ) -> None:
        """Persist Call 1 (routing) output."""
        payload = {
            "schema_version": CHECKPOINT_SCHEMA_VERSION,
            "paper_id": self.paper_id,
            "saved_at": time.time(),
            "sections_used": sections_used,
            "filtered_indices": filtered_indices,
            "model_name": model_name,
            "prompt_version": prompt_version,
            "routing": _to_jsonable(routing),
        }
        _atomic_write_json(self.stage1_path, payload)

        manifest = self._read_manifest() or CheckpointManifest(
            paper_id=self.paper_id,
            schema_version=CHECKPOINT_SCHEMA_VERSION,
            created_at=time.time(),
            updated_at=time.time(),
        )
        manifest.stage1_complete = True
        manifest.model_name = model_name
        manifest.prompt_version = prompt_version
        manifest.sections_used = sections_used
        manifest.filtered_indices = filtered_indices
        manifest.content_hash = _compute_content_hash(
            self.paper_id, sections_used, filtered_indices, model_name, prompt_version,
        )
        manifest.updated_at = time.time()
        _atomic_write_json(self.manifest_path, dataclasses.asdict(manifest))
        logger.info(
            "Checkpoint: saved stage 1 (routing) for %s — hash=%s",
            self.paper_id, manifest.content_hash,
        )

    def save_stage2(
        self,
        extraction: Any,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        """Persist Call 2 (extraction) output."""
        payload = {
            "schema_version": CHECKPOINT_SCHEMA_VERSION,
            "paper_id": self.paper_id,
            "saved_at": time.time(),
            "extraction": _to_jsonable(extraction),
        }
        _atomic_write_json(self.stage2_path, payload)

        manifest = self._read_manifest() or CheckpointManifest(
            paper_id=self.paper_id,
            schema_version=CHECKPOINT_SCHEMA_VERSION,
            created_at=time.time(),
            updated_at=time.time(),
        )
        manifest.stage2_complete = True
        manifest.total_input_tokens = input_tokens
        manifest.total_output_tokens = output_tokens
        manifest.total_cost_usd = cost_usd
        manifest.updated_at = time.time()
        _atomic_write_json(self.manifest_path, dataclasses.asdict(manifest))
        logger.info(
            "Checkpoint: saved stage 2 (extraction) for %s — tokens in/out=%d/%d, $%.4f",
            self.paper_id, input_tokens, output_tokens, cost_usd,
        )

    # ---- load -------------------------------------------------------------

    def load_stage1(self) -> dict[str, Any]:
        """Return the raw routing payload as a dict."""
        return json.loads(self.stage1_path.read_text(encoding="utf-8"))["routing"]

    def load_stage2(self) -> dict[str, Any]:
        """Return the raw extraction payload as a dict."""
        return json.loads(self.stage2_path.read_text(encoding="utf-8"))["extraction"]

    def load_manifest(self) -> CheckpointManifest | None:
        return self._read_manifest()

    # ---- maintenance ------------------------------------------------------

    def clear(self) -> None:
        """Delete checkpoint files for this paper (force rerun)."""
        for path in (self.stage1_path, self.stage2_path, self.manifest_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        logger.info("Checkpoint: cleared for %s", self.paper_id)

def _normalise_model_ref(model: str, provider_name: str | None) -> str:
    """'gpt-4o-mini' + 'openai' → 'openai/gpt-4o-mini'; leaves 'openai/...' alone."""
    if "/" in model:
        return model
    return f"{provider_name}/{model}" if provider_name else model


def resolve_model_name(
    llm_config_path: Path = Path("config/llm.json"),
    call: str | None = None,
) -> str:
    """
    Resolve the model used for strategy extraction from llm.json.

    Priority:
      1. strategy_extraction.provider.models[call]  (if `call` given)
      2. strategy_extraction.model
      3. strategy_extraction.provider.model
      4. strategy_extraction.provider.models.routing
    """
    if not llm_config_path.exists():
        raise FileNotFoundError(f"llm.json not found at {llm_config_path}")
    data = json.loads(llm_config_path.read_text(encoding="utf-8"))
    block = data.get("strategy_extraction")
    if not isinstance(block, dict):
        raise ValueError("llm.json is missing 'strategy_extraction' block.")

    provider = block.get("provider") or {}
    models = provider.get("models") or {}

    # 1. Per-call model override
    if call and isinstance(models, dict) and models.get(call):
        return _normalise_model_ref(models[call], provider.get("name"))

    # 2-4. Fallbacks
    for candidate in (
        block.get("model"),
        provider.get("model"),
        models.get("routing") if isinstance(models, dict) else None,
    ):
        if candidate:
            return _normalise_model_ref(candidate, provider.get("name"))

    raise ValueError(
        "llm.json 'strategy_extraction' block has no resolvable model — "
        "add 'strategy_extraction.model' or "
        "'strategy_extraction.provider.models.routing'."
    )  