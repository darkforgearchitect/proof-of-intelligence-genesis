"""PoI-compatible read-only planning bridge for DeepML R&D specialist roles.

Produces an explicit plan; never invokes an agent, executes commands or approves work.
"""
from __future__ import annotations

from dataclasses import dataclass

ROLE_KEYWORDS = {
    "database": ("postgres", "sql", "database", "migration"),
    "debugger": ("error", "exception", "failure", "bug", "debug"),
    "security": ("security", "authorization", "credential", "secret"),
    "backend": ("rails", "api", "backend"),
    "frontend": ("dashboard", "frontend", "accessibility"),
    "devops": ("kamal", "deployment", "docker", "pipeline"),
    "research": ("research", "experiment", "hypothesis"),
    "qa": ("test", "regression", "coverage"),
    "automation": ("workflow", "automation"),
}

MODEL_ROLES = {
    "orchestrator": "R4C3R/qwen2.5-3b-heretic:latest",
    "architect": "richardyoung/deepseek-r1-0528-qwen3-8b-heretic:latest",
    "database": "richardyoung/deepseek-r1-0528-qwen3-8b-heretic:latest",
    "debugger": "richardyoung/deepseek-r1-0528-qwen3-8b-heretic:latest",
    "security": "richardyoung/deepseek-r1-0528-qwen3-8b-heretic:latest",
    "research": "richardyoung/deepseek-r1-0528-qwen3-8b-heretic:latest",
    "backend": "Maternion/mimo-v2.6-heretic:9b",
    "frontend": "Maternion/mimo-v2.6-heretic:9b",
    "devops": "Maternion/mimo-v2.6-heretic:9b",
    "qa": "Maternion/mimo-v2.6-heretic:9b",
    "automation": "Maternion/mimo-v2.6-heretic:9b",
    "product": "HammerAI/gemma-4-e4b-heretic:latest",
    "reviewer": "richardyoung/deepseek-r1-0528-qwen3-8b-heretic:latest",
}


def delegation_plan(goal: str) -> dict:
    if not isinstance(goal, str) or not goal.strip() or len(goal) > 2000:
        raise ValueError("Goal must be 1..2000 characters")
    text = goal.lower()
    matches = [role for role, words in ROLE_KEYWORDS.items()
               if any(word in text for word in words)]
    roles = list(dict.fromkeys(["orchestrator", "architect"] +
                               (matches or ["product", "backend"]) + ["qa", "reviewer"]))
    return {"goal": goal, "roles": roles,
            "suggested_models": {role: MODEL_ROLES[role] for role in roles},
            "stages": ["evidence", "design", "implementation_review", "verification", "release_review"],
            "execution": "none", "human_identity_assumed": False,
            "requires_separate_authorization": ["code mutation", "privileged operations", "deployment", "security testing"],
            "note": "Model routing is a preference, not a measured model capability or a grant of permission."}
