from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .errors import PolicyError


PAYMENT_PATTERN = re.compile(
    r"apple[\s\xa0]*pay|payment|purchase|pay now|付款|支付|扣款",
    re.IGNORECASE,
)


def list_recipes(directory: Path) -> list[str]:
    if not directory.exists():
        return []
    return sorted(path.stem for path in directory.glob("*.json"))


def load_recipe(directory: Path, name: str) -> dict[str, Any]:
    if Path(name).name != name:
        raise PolicyError("Recipe name cannot contain a path")
    path = directory / f"{name}.json"
    if not path.is_file():
        raise PolicyError(f"Recipe not found: {name}")
    with path.open("r", encoding="utf-8") as recipe_file:
        recipe = json.load(recipe_file)
    if not isinstance(recipe, dict):
        raise PolicyError("Recipe must be a JSON object")
    if not isinstance(recipe.get("steps"), list) or not recipe["steps"]:
        raise PolicyError("Recipe must contain a non-empty 'steps' list")
    return recipe


def enforce_action_policy(step: dict[str, Any], approved: bool) -> None:
    risk = str(step.get("risk") or "").casefold()
    needs_approval = (
        risk in {"payment", "purchase", "financial"}
        or step.get("requiresHumanApproval") is True
        or _looks_like_payment_action(step)
    )
    if needs_approval and not approved:
        raise PolicyError(
            "A human approval is required before a payment or purchase action"
        )


def _looks_like_payment_action(step: dict[str, Any]) -> bool:
    operation = str(step.get("op") or "").casefold()
    if operation != "tap":
        return False
    selector = step.get("selector")
    values = [step.get("label"), step.get("text"), step.get("resourceId")]
    if isinstance(selector, str):
        values.append(selector)
    elif isinstance(selector, dict):
        values.extend(selector.values())
    return any(PAYMENT_PATTERN.search(str(value or "")) for value in values)
