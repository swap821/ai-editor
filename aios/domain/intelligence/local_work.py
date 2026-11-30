"""The route and durable approval contract for Local-only Work."""

import re

from aios.domain.capabilities.digest import payload_digest

LOCAL_WORK_ROUTE = "/api/generate/local"
LOCAL_WORK_STOP_ROUTE = LOCAL_WORK_ROUTE + "/{turn_id}/stop"
LOCAL_WORK_CONTRACT = payload_digest(
    {"route": LOCAL_WORK_ROUTE, "inference": "local-only"}
)

_NO_TOOLS = re.compile(
    r"(?:^|[.!?]\s+|\n)\s*(?:(?:do not|don['’]t) use (?:any )?tools|no tools)[.!]?\s*$",
    re.IGNORECASE,
)
_SUPPLIED_LIST = re.compile(
    r"\s*(?:write|draft|give me|make|produce)\s+(?:a|an|the)\s+"
    r"(?:[\w-]+\s+){0,5}(?:checklist|list|outline)\s+(?:with|using)\s+"
    r"(?:exactly\s+)?(?:these|the following)\s+(?:items|points)\s*:"
    r"\s*([\w][\w \t,-]{0,240})[.!]?\s*",
    re.IGNORECASE,
)
_WORKSPACE_TERMS = re.compile(
    r"\b(?:files?|folders?|directories|repo(?:sitory)?|workspace|project|"
    r"tool[s]?|commands?|execute|read|save|run)\b",
    re.IGNORECASE,
)


def requests_reply_without_tools(directive: str) -> bool:
    """Recognize a standalone trailing opt-out without interpreting quoted prose."""
    return bool(_NO_TOOLS.search(directive))


def requests_list_from_supplied_items(directive: str) -> bool:
    """Allow a direct list only with inline items and no workspace reference."""
    match = _SUPPLIED_LIST.fullmatch(directive)
    if match is None or _WORKSPACE_TERMS.search(directive):
        return False
    items = match.group(1).split(",")
    return len(items) > 1 and all(item.strip() for item in items)
