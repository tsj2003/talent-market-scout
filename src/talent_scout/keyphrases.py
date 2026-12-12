"""Identify literal capability phrases in a responsibility or requirement sentence."""

import re
from collections.abc import Iterator

# These are grammatical cues for extracting a source span, including unfamiliar occupations.
_ACTION = re.compile(
    r"\b(?:design|develop|maintain|build|implement|operate|manage|coordinate|conduct|perform|"
    r"lead|monitor|prepare|administer|audit|draft|negotiate|advise|interpret|research|assess|"
    r"forecast|facilitate|evaluate|oversee|execute|deliver|inspect|calibrate|repair|schedule|"
    r"verify|reconcile|review|test|plan|train|coach|publish|install|write|document|track|"
    r"assemble|organize|resolve|supervise|analy[sz]e|measure|source|recruit|apply|"
    r"create|map|improve|optimi[sz]e|model|automate|diagnose|configure|investigate|commission|"
    r"validate|troubleshoot|program|produce|translate|run|deploy|advocate)\b",
    re.I,
)
_QUALIFIER = re.compile(
    r"\b(?:experience|expertise|proficiency|familiarity|knowledge|understanding|command|fluency|"
    r"background|track record|responsible)\s+"
    r"(?:(?:in|with|of|using|to|for)\s+|(?=[\w-]+ing\b))",
    re.I,
)
_EDGE = re.compile(
    r"\s*(?:[,;:()|•]|\.(?=\s|$))\s*|"
    r"\s+\b(?:and/or|and|or|but|with|by|from|for|through|using|that|which|who|while|"
    r"including|within|across|into|during|against|throughout|among|between|under|via|such as|in order to|in|on|to|as|are|is|was|were)\b(?:\s+|$)",
    re.I,
)
_WORD = re.compile(r"[\w+#][\w+#./’'-]*(?<![./’'-])")
_MODIFIER = {
    "the",
    "a",
    "an",
    "our",
    "your",
    "their",
    "its",
    "both",
    "these",
    "this",
    "relevant",
    "proven",
    "strong",
    "solid",
    "excellent",
    "extensive",
    "deep",
    "demonstrated",
    "hands-on",
    "various",
    "complex",
    "multiple",
    "other",
    "new",
    "successful",
    "high-quality",
}
_STOP = _MODIFIER | {
    "i",
    "you",
    "we",
    "they",
    "each",
    "all",
    "be",
    "must",
    "should",
    "will",
    "can",
    "are",
    "is",
    "have",
    "has",
    "what",
    "how",
    "where",
    "when",
    "years",
    "year",
    "more",
    "plus",
    "also",
    "both",
    "and",
    "or",
    "us",
    "my",
    "any",
    "which",
    "someone",
    "help",
    "experience",
    "ability",
    "skills",
    "skill",
    "including",
    "required",
    "preferred",
    "essential",
    "capable",
    "working",
    "independently",
    "adjacent",
    "next",
    "today",
    "current",
    "useful",
    "others",
    "their",
    "several",
    "modern",
    "ideal",
    "work",
}
_COMPOUND_HEAD = re.compile(
    r"(?:[\w-]+(?:ing|tion|ment|ance|ship|metry|graphy|lysis|tics|ware)|"
    r"design|control|quality|strategy|planning|operations|reviews?|contracts?|architecture|"
    r"methods?|research|policy|discovery|systems?|models?|standards?|metrics|instrumentation|"
    r"practices?|procedures?|development|protocols?|outreach|assessment|logistics|engineering)$",
    re.I,
)
_REQUIRED_HEAD = re.compile(
    r"\b(?:skills?|expertise|knowledge|experience)\s+(?:are|is)\s+(?:required|essential|preferred)", re.I
)
_INDUSTRY = re.compile(
    r"\b(?:industry|industries|companies|company|clients?|customers?|vendors?|stakeholders?|"
    r"employers?|teams?|employees?|communities|organizations?|business|workplaces?|environments?|partners?|"
    r"relationships?|domain|context|sectors?|fields?|experience|results?|value|success criteria|effectiveness|"
    r"side of [^ ]+|job description|leadership|today|tomorrow|someone|membership|issues?|motion|way|means)$",
    re.I,
)


def _content_span(text: str, offset: int, *, single_object: bool = False) -> tuple[int, int] | None:
    words = list(_WORD.finditer(text))
    while words and words[0][0].casefold() in _MODIFIER:
        words.pop(0)
    if not 1 <= len(words) <= 6 or any(w[0].casefold() in _STOP for w in words):
        return None
    label = text[words[0].start() : words[-1].end()]
    if _INDUSTRY.search(label) or any(c in label for c in "[]") or len(label) > 68:
        return None
    if len(words) == 1 and label.casefold() in {
        "contributing",
        "leading",
        "bringing",
        "identifying",
        "building",
        "creating",
        "working",
        "using",
        "operating",
        "understanding",
        "setting",
        "review",
        "control",
        "managing",
        "improving",
        "developing",
    }:
        return None
    if len(words) > 1 and words[-1][0].casefold().endswith("ly"):
        return None
    if not single_object and len(words) == 1 and (_COMPOUND_HEAD.fullmatch(label) is None or len(label) < 6):
        return None
    return offset + words[0].start(), offset + words[-1].end()


def _objects(text: str, offset: int, *, single_object: bool = False) -> Iterator[tuple[int, int]]:
    """Emits coordinated objects until the sentence leaves the qualification list."""
    start = 0
    for edge in _EDGE.finditer(text):
        if target := _content_span(text[start : edge.start()], offset + start, single_object=single_object):
            yield target
        if edge[0].strip().casefold() not in {",", "and", "or", "and/or"}:
            return
        start = edge.end()
    if target := _content_span(text[start:], offset + start, single_object=single_object):
        yield target


def capability_spans(passage: str) -> Iterator[tuple[int, int, int]]:
    """Yield (start, end, priority) for bounded exact phrases on the given source line."""
    for qualifier in _QUALIFIER.finditer(passage):
        for start, end in _objects(passage[qualifier.end() :], qualifier.end()):
            value = passage[start:end].casefold()
            if not re.match(r"(?:bringing|helping|working|supporting)\b", value):
                yield start, end, 8
    if required := _REQUIRED_HEAD.search(passage):
        if target := _content_span(passage[: required.start()], 0):
            yield *target, 8
    for action in _ACTION.finditer(passage):
        if action.start() and not (
            re.search(
                r"(?:^|\b)(?:to|will|and|or|can|must|you['’]ll|you'll)\s*$|[,;:]\s*$",
                passage[: action.start()],
                re.I,
            )
        ):
            continue
        for start, end in _objects(passage[action.end() :], action.end(), single_object=True):
            words = passage[start:end].split()
            if len(words) >= 2 and _COMPOUND_HEAD.fullmatch(words[-1]):
                yield start, end, 7
            if (
                (len(words) >= 2 or end == len(passage.rstrip(".!?:; ")))
                and len(passage[action.start() : end].split()) <= 6
                and not _EDGE.search(passage[action.end() : start])
            ):
                yield action.start(), end, 6
    # Short noun phrases in coordinated lists can name an unfamiliar method.
    # A noun after "with" or "for" is often the department served by the role.
    start = 0
    candidate_list = True
    for edge in [*_EDGE.finditer(passage), None]:
        stop = edge.start() if edge else len(passage)
        if candidate_list and (target := _content_span(passage[start:stop], start)):
            words = passage[target[0] : target[1]].split()
            if 2 <= len(words) <= 4 and _COMPOUND_HEAD.fullmatch(words[-1]) and not _ACTION.match(words[0]):
                yield *target, 6
        if edge:
            separator = edge[0].strip().casefold()
            if separator not in {",", "and", "or", "and/or"}:
                candidate_list = separator in {"including", "such as"}
            start = edge.end()
