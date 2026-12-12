"""Extract source-verifiable skills from candidate qualifications and duties."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from functools import lru_cache

from .privacy import mask_text
from .schemas import Posting, SkillEvidence, SkillMention, SkillObservation

_ALIAS_GROUPS = {
    "PostgreSQL": ("PostgreSQL", "Postgres"),
    "JavaScript": ("JavaScript", "JS", "ECMAScript"),
    "TypeScript": ("TypeScript",),
    "Node.js": ("Node.js", "NodeJS"),
    "React": ("React", "React.js", "ReactJS"),
    "Python": ("Python",),
    "Go": ("Golang", "Go language"),
    "Rust": ("Rust",),
    "Java": ("Java",),
    "C++": ("C++",),
    "C#": ("C#",),
    "SQL": ("SQL",),
    "MySQL": ("MySQL",),
    "Redis": ("Redis",),
    "Kubernetes": ("Kubernetes", "K8s"),
    "Docker": ("Docker",),
    "AWS": ("AWS", "Amazon Web Services"),
    "Azure": ("Azure", "Microsoft Azure"),
    "Google Cloud": ("Google Cloud", "GCP"),
    "Terraform": ("Terraform",),
    "CI/CD": ("CI/CD", "continuous integration", "continuous delivery"),
    "REST APIs": ("REST API", "REST APIs", "RESTful APIs"),
    "GraphQL": ("GraphQL",),
    "Distributed systems": ("distributed systems",),
    "System design": ("system design",),
    "Data modeling": ("data modeling", "data modelling"),
    "Machine learning": ("machine learning",),
    "PyTorch": ("PyTorch",),
    "LLMs": ("LLMs", "large language models"),
    "Snowflake": ("Snowflake",),
    "BigQuery": ("BigQuery",),
    "dbt": ("dbt",),
    "Tableau": ("Tableau",),
    "Power BI": ("Power BI",),
    "Excel": ("Microsoft Excel",),
    "Apache Spark": ("Apache Spark", "PySpark"),
    "ETL": ("ETL", "ELT"),
    "Airflow": ("Airflow",),
    "Figma": ("Figma",),
    "Accessibility": ("accessibility", "WCAG"),
    "A/B testing": ("A/B testing",),
    "Data analysis": ("data analysis", "data analytics"),
    "Compilers": ("compiler", "compilers", "compilation"),
    "OAuth": ("OAuth", "OAuth2", "OAuth 2.0"),
    "IAM": ("IAM", "Identity and Access Management"),
    "Kafka": ("Kafka",),
    "Flink": ("Flink",),
    "Kotlin": ("Kotlin",),
    "Swift": ("Swift",),
    "Security architecture": ("security architecture",),
    "Threat modeling": ("threat modeling", "threat modelling"),
    "Incident response": ("incident response",),
    "Data pipelines": ("data pipelines",),
    "Interaction design": ("interaction design",),
    "Visual design": ("visual design",),
    "User research": ("user research", "UX research"),
    "Prototyping": ("prototyping",),
    "Design systems": ("design systems",),
    "Usability testing": ("usability testing",),
    "Financial modeling": ("financial modeling", "financial modelling"),
    "Financial reporting": ("financial reporting",),
    "Forecasting": ("forecasting",),
    "Reconciliation": ("account reconciliation", "bank reconciliation"),
    "Inventory management": ("inventory management",),
    "Demand planning": ("demand planning",),
    "Process improvement": ("process improvement",),
    "Clinical assessment": ("clinical assessment",),
    "Quality assurance": ("quality assurance",),
    "Experiment design": ("experiment design", "experimental design"),
    "Statistical analysis": ("statistical analysis",),
    "Version control": ("version control",),
    "Git": ("Git",),
    "Linux": ("Linux",),
    "Networking": ("computer networking", "network engineering"),
    "Unit testing": ("unit testing",),
    "Salesforce": ("Salesforce",),
    "Illustrator": ("Adobe Illustrator",),
    "CAD": ("CAD", "computer-aided design"),
    "Stakeholder management": ("stakeholder management",),
    "Project management": ("project management",),
    "Contract negotiation": ("contract negotiation",),
    "Root cause analysis": ("root cause analysis", "root-cause analysis"),
    "Documentation": ("technical documentation",),
    "Customer discovery": ("customer discovery",),
    "Go-to-market strategy": ("go-to-market strategy",),
}
_BY_ALIAS = {alias.casefold(): name for name, aliases in _ALIAS_GROUPS.items() for alias in aliases}

# Keep source spans intact. Older snapshots flattened list items and headings onto one line.
_HEADING = re.compile(
    r"\b(?P<qual>minimum qualifications|preferred qualifications|basic qualifications|"
    r"(?:what (?:you['’]ll|you will) (?:do|bring|achieve|need))|what we(?:['’]re| are) looking for|"
    r"you might thrive in this role if you|in this role,? you will|skills you['’]ll need to bring|"
    r"your responsibilities|key responsibilities|required skills|qualifications(?=\s*[:\n])|"
    r"requirements(?=\s*[:\n])|responsibilities(?=\s*[:\n]))\b|"
    r"\b(?P<role>about (?:the|this) role|the opportunity)\b|"
    r"\b(?P<background>who we are|about (?:the team|us|our company|the company)|"
    r"our benefits|what we offer|equal opportunity employer|compensation and benefits)\b",
    re.I,
)
_BREAK = re.compile(r"(?:\n+|\s+[-•]\s+|(?<=[.!?])\s+(?=[A-Z*])|;\s+)")
_DUTY = re.compile(
    r"\b(?:you['’](?:ll|ve)|you (?:will|have|can|are)|experience (?:with|in|as|building|using)|"
    r"expertise|proficien\w*|know(?:ledge)? (?:of|how)|familiar(?:ity)? with|"
    r"required|essential|responsib\w*|skills? (?:include|in)|qualified|demonstrated|"
    r"build|develop|own|maintain|design|implement|analy[sz]e|manage|deploy|operate|"
    r"coordinate|conduct|perform|lead|monitor|prepare|administer|audit|draft|negotiate|advise|"
    r"interpret|research|translate|assess|forecast|facilitate|evaluate|oversee|execute|drive|deliver)\b",
    re.I,
)
_CONTEXT = re.compile(
    r"^(?:we (?:are|offer|provide|build|use|believe)|our (?:company|customers|clients|platform|product|team)\b|"
    r"(?:the |our )?(?:customer|client)s? (?:are|use|include)|benefits?\b|"
    r"(?:we['’]re|we are) (?:building|proud)|(?:as an? )?equal opportunity)\b",
    re.I,
)
_NOT_SKILL = re.compile(
    r"\b(?:teams?|customers?|clients?|employees?|candidates?|benefits?|degree|experience|requirements?|"
    r"skills?|engineers?|years?|salar(?:y|ies)|workflows?|opportunities|products?|"
    r"companies|industries|markets?|organizations?|startups?|workplaces?|results?|outcomes?|"
    r"goals?|objectives?|employers?|locations?|needs|functions?)$|"
    r"^(?:work closely|work with|ability to|you will|must have|familiar with|build and|strong|excellent)\b",
    re.I,
)
_NEGATED = re.compile(
    r"\b(?:no (?:prior )?(?:(?:experience|knowledge|expertise) (?:with|in|of) )?|"
    r"without (?:prior )?(?:(?:experience|knowledge) (?:with|in|of) )?|"
    r"(?:do(?:es)? not|don['’]t|needn['’]t) (?:need|require|use|know|have)\b)[^.;:]*$",
    re.I,
)
_NEGATED_AFTER = re.compile(
    r"^[^.;:]{0,65}?\b(?:is |are )?(?:not (?:required|necessary|needed|mandatory)|optional only)\b", re.I
)
_VOCAB = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(alias) for alias in sorted(_BY_ALIAS, key=len, reverse=True))
    + r")(?!\w)",
    re.I,
)


def _sections(description: str) -> Iterator[tuple[str, str]]:
    start = 0
    section = "unknown"
    for heading in _HEADING.finditer(description):
        yield section, description[start : heading.start()]
        section = heading.lastgroup or "unknown"
        start = heading.end()
    yield section, description[start:]


@lru_cache(maxsize=512)
def _passages(description: str) -> tuple[str, ...]:
    # Older captures cut text at 2,200 characters and newer ones at 8,000. An
    # unfinished trailing clause can turn a partial word into a fictitious skill.
    if len(description) in {2200, 8000} and description[-1].isalnum():
        cut = max(description.rfind(marker) for marker in (",", ".", ";", "\n", " - "))
        description = description[: cut + 1] if cut >= 0 else description.rsplit(" ", 1)[0]
    result: list[str] = []
    for section, body in _sections(description):
        for source in _BREAK.split(body):
            passage = source.strip(" \r\n\t:-•")
            if section == "background" or not passage or _CONTEXT.search(passage):
                continue
            if section == "qual" or _DUTY.search(passage):
                result.append(passage)
    return tuple(result)


def _positive(passage: str, start: int, end: int) -> bool:
    # A negated list can cover multiple items; a new clause can introduce a positive skill.
    before = re.split(r"\b(?:but|however|whereas)\b|[;.!?]", passage[:start], flags=re.I)[-1]
    after = re.split(r"\b(?:but|however|whereas)\b|[;.!?]", passage[end:], flags=re.I)[0]
    transformed_inputs = re.search(r"\b(?:translat\w*|convert\w*|distill\w*|turn\w*)\b", before, re.I)
    input_head = re.search(r"\b(?:needs|priorities|constraints|issues|requests|inputs)\s+into\b", after, re.I)
    if transformed_inputs and input_head and " into " not in before.casefold():
        return False
    return not (_NEGATED.search(before) or _NEGATED_AFTER.search(after))


@lru_cache(maxsize=1024)
def _word(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", re.I)


def _window(passage: str, start: int, end: int) -> str:
    words = list(re.finditer(r"\S+", passage))
    if len(words) < 3:
        return ""
    first = next(i for i, word in enumerate(words) if word.end() > start)
    last = next(i for i, word in enumerate(words) if word.end() >= end)
    if last - first >= 8:
        return ""
    lo = max(0, min(first - 2, len(words) - 8))
    hi = min(len(words), max(lo + 8, last + 1))
    lo = max(lo, hi - 8)
    quote = passage[words[lo].start() : words[hi - 1].end()]
    return quote if len(quote) <= 280 else ""


_LIST_INTRO = re.compile(
    r"\b(?:experience (?:with|in)|proficien(?:t|cy) in|knowledge of|familiar(?:ity)? with|"
    r"(?:tools|techniques|methods|languages|frameworks) (?:such as|like|including)|"
    r"expertise in|skills include)\s+(?:tools (?:like|such as)\s+)?"
    r"(?:(?:one or more of|at least one of|any of|the following)\s+)?",
    re.I,
)
_LIST_END = re.compile(
    r"\.(?=\s|$)|[;:]|,?\s+(?:(?:and|or) (?:can|will|must|are|should|have|you|other)|"
    r"ideally|coupled with|including|especially|where|which|who|with (?:a|an|the|direct)|such as|"
    r"to (?:build|automate|scale|clarify|draft|support|deliver|develop|accelerate|make|improve)|"
    r"owning|ensuring|in order to|responsible for)\b",
    re.I,
)
_NOUN_PHRASE = re.compile(r"[\w+#.-]+(?:[ /-]+[\w+#.-]+){0,3}")
_BAD_ITEM = re.compile(
    r"\b(?:and|or|how|our|their|your|these|that|which|the|a|an|with|for|you|we|"
    r"is|are|have|having|may|must|will|such|etc|other|similar|related|equivalent|"
    r"familiar|experience|preferred|required|years|ability|helpful|bonus|both|one|from|"
    r"least|across|within|complex$|relevant$|enterprise$|adopted|integrating)\b",
    re.I,
)


_GENERIC = re.compile(
    r"^(?:systems?|platforms?|tools?|technolog(?:y|ies)|frameworks?|applications?|environments?|"
    r"methods?|models?|solutions?|operations?|process(?:es)?|industr(?:y|ies)|business needs|"
    r"industry trends|competitor landscape|building|negotiating|qualifying|board|one|two|"
    r"fast[- ]paced|stakeholders?|customers?|leadership|technical|design|data|AI|management|"
    r"maintenance|web|legal|professionalism|enthusiasm|dedication|attention to detail|self.starter|"
    r"ownership|team player|detail.oriented|adaptability|curiosity|integrity|"
    r"[^,]+ (?:organizations|teams|roles|environments))$",
    re.I,
)


def _listed_skills(passage: str) -> Iterator[tuple[str, int, int]]:
    """Recognize compact noun phrases in an explicit list of candidate qualifications."""
    for intro in _LIST_INTRO.finditer(passage):
        if re.search(
            r"\b(?:workplace|customer|employee|user|guest|shopping)\s+$", passage[: intro.start()], re.I
        ):
            continue
        remaining = _LIST_END.split(passage[intro.end() :], maxsplit=1)[0]
        if "," not in remaining:
            continue
        for raw in re.split(r",\s*(?:and |or )?|\s+(?:and/or|or|and)\s+", remaining, flags=re.I):
            name = raw.strip(" \t.")
            if not _NOUN_PHRASE.fullmatch(name) or _BAD_ITEM.search(name):
                break
            if _NOT_SKILL.search(name) or _GENERIC.fullmatch(name):
                continue
            if len(name) < 2 or not any(c.isalpha() for c in name):
                continue
            start = intro.end() + remaining.index(raw) + raw.index(name)
            end = start + len(name)
            # Known skills inside a longer phrase are already counted by the vocabulary pass.
            if not _positive(passage, start, end) or _VOCAB.search(name):
                continue
            yield (name.capitalize() if name.islower() else name), start, end


_DUTY_LABEL = re.compile(r"^([\w][\w &/+–-]{2,65}):\s+(?=\S)")
_COMPETENCY_HEAD = re.compile(
    r"(?:\b(?:analysis|analytics|research|strategy|design|control|assurance|review|operations|"
    r"compliance|development|communication|relations|coordination|assessment|production|"
    r"procurement|planning|outreach|delivery|implementation|administration|training|"
    r"measurement|acquisition|engagement)|(?:ing|ment|tion))$",
    re.I,
)


def _header_skill(passage: str) -> SkillEvidence | None:
    label = _DUTY_LABEL.match(passage)
    if label is None or not _DUTY.search(passage[label.end() :]):
        return None
    name = label[1].strip()
    if (
        len(name.split()) > 5
        or not _COMPETENCY_HEAD.search(name)
        or _NOT_SKILL.search(name)
        or _GENERIC.fullmatch(name)
    ):
        return None
    if not _positive(passage, *label.span(1)) or not (quote := _window(passage, *label.span(1))):
        return None
    return SkillEvidence(skill=_BY_ALIAS.get(name.casefold(), name), quote=quote)


def _dictionary(description: str) -> dict[str, SkillEvidence]:
    found: dict[str, SkillEvidence] = {}
    for passage in _passages(description):
        if header := _header_skill(passage):
            found.setdefault(header.skill, header)
        for match in _VOCAB.finditer(passage):
            canonical = _BY_ALIAS[match.group().casefold()]
            if canonical not in found and _positive(passage, *match.span()):
                if quote := _window(passage, *match.span()):
                    found[canonical] = SkillEvidence(skill=canonical, quote=quote)
        for name, start, end in _listed_skills(passage):
            if name not in found and (quote := _window(passage, start, end)):
                found[name] = SkillEvidence(skill=name, quote=quote)
    return found


_QUALIFICATION = re.compile(
    r"\b(?:experience|expertise|proficien\w*|knowledge|familiar\w*|demonstrated|skilled|fluency|"
    r"background in|track record|hands.on|technical foundation|certification|have built)\b",
    re.I,
)
_LOW_SIGNAL = re.compile(
    r"\b(?:equal opportunity|years of experience as|team player|work closely|fast.paced|"
    r"excited to|looking for someone|we believe|thrive in|great opportunity)\b",
    re.I,
)


def qualification_excerpt(description: str, byte_budget: int = 1000) -> str:
    """Alternate concrete duties and qualifications, preserving verbatim source lines."""
    qualifications: list[tuple[int, str]] = []
    duties: list[tuple[int, str]] = []
    for passage in _passages(description):
        if len(passage.split()) < 3 or _LOW_SIGNAL.search(passage):
            continue
        # Divide lengthy paragraphs on source punctuation, preserving descriptions
        # of unfamiliar disciplines whose names need not occur in the vocabulary.
        pieces = re.split(r"(?<=[,;:])\s+(?=.{65})", passage) if len(passage) > 270 else [passage]
        for piece in pieces:
            if len(piece.split()) < 3:
                continue
            if len(piece) > 270:
                piece = piece[:270].rsplit(" ", 1)[0]
            named = bool(_VOCAB.search(piece))
            enumerated = "," in piece or " and " in piece
            duty = bool(_DUTY.search(piece))
            score = int(named) + int(enumerated) + int(duty) + int(35 <= len(piece) <= 225)
            if qual := _QUALIFICATION.search(piece):
                qualifications.append((score + int(qual.start() < 30), piece))
            else:
                duties.append((score, piece))
    ordered = [sorted(group, key=lambda row: -row[0]) for group in (qualifications, duties)]
    selected: list[str] = []
    used = 0
    for index in range(max(map(len, ordered))):
        for group in ordered:
            if index >= len(group):
                continue
            piece = group[index][1]
            width = len(piece.encode("utf-8")) + 1
            if piece not in selected and used + width <= byte_budget:
                used += width
                selected.append(piece)
    return "\n".join(selected)


_QUALIFIER_FORMS = {
    "proficiency": ("proficiency in", "proficiency with", "proficient in", "proficient with"),
    "fluency": ("fluency in", "fluent in"),
    "expertise": ("expertise in", "expertise with"),
}


def _skill_forms(name: str) -> tuple[str, tuple[str, ...]]:
    canonical = _BY_ALIAS.get(name.casefold())
    if canonical:
        return canonical, _ALIAS_GROUPS[canonical]
    for qualifier, prefixes in _QUALIFIER_FORMS.items():
        suffix = f" {qualifier}"
        stem = name[: -len(suffix)] if name.casefold().endswith(suffix) else ""
        for prefix in prefixes:
            if name.casefold().startswith(prefix + " "):
                stem = name[len(prefix) + 1 :]
                break
        if stem and len(stem.split()) <= 4:
            canonical = stem + suffix
            return canonical, (canonical, *(f"{prefix} {stem}" for prefix in prefixes))
    return name, (name,)


def _proposal(description: str, mention: SkillMention, *, selected_lines: bool) -> SkillEvidence | None:
    name = " ".join(mention.skill.split()).strip(".,:;")
    if (
        len(name) < 2
        or not any(c.isalpha() for c in name)
        or _NOT_SKILL.search(name)
        or _GENERIC.fullmatch(name)
    ):
        return None
    quote = mention.quote
    word_count = len(quote.split())
    if not 2 <= word_count <= 8 or mask_text(quote) != quote or mask_text(name) != name:
        return None
    canonical, forms = _skill_forms(name)
    # A selected excerpt can omit its original heading. The graph always grounds
    # the resulting expanded quote again against the complete retained posting.
    passages = description.splitlines() if selected_lines else _passages(description)
    for passage in passages:
        for literal in re.finditer(re.escape(quote), passage):
            if (literal.start() > 0 and passage[literal.start() - 1].isalnum() and quote[0].isalnum()) or (
                literal.end() < len(passage) and passage[literal.end()].isalnum() and quote[-1].isalnum()
            ):
                continue
            for form in forms:
                for match in _word(form).finditer(passage):
                    if not _positive(passage, *match.span()):
                        continue
                    inside = literal.start() <= match.start() and literal.end() >= match.end()
                    if inside and word_count >= 3:
                        return SkillEvidence(skill=canonical, quote=quote)
                    # A short or reordered source fragment must overlap a complete
                    # substantive word of this verified skill expression.
                    words = {
                        token[0].casefold()
                        for token in re.finditer(r"\b[\w+#.-]+\b", match[0])
                        if literal.start() <= match.start() + token.start()
                        and match.start() + token.end() <= literal.end()
                    }
                    words -= {
                        "proficiency",
                        "proficient",
                        "fluency",
                        "fluent",
                        "expertise",
                        "with",
                        "in",
                        "the",
                        "a",
                    }
                    if not words or (word_count >= 3 and not inside and len(forms) == 1):
                        continue
                    expanded = _window(
                        passage, min(literal.start(), match.start()), max(literal.end(), match.end())
                    )
                    if expanded and quote in expanded and _word(form).search(expanded):
                        return SkillEvidence(skill=canonical, quote=expanded)
    return None


def ground_proposals(
    description: str, mentions: Iterable[SkillMention], *, selected_lines: bool = False
) -> list[SkillEvidence]:
    accepted: dict[str, SkillEvidence] = {}
    for mention in mentions:
        if item := _proposal(description, mention, selected_lines=selected_lines):
            accepted.setdefault(item.skill.casefold(), item)
    return list(accepted.values())


def evidence_by_post(
    postings: Iterable[Posting], observations: Iterable[SkillObservation]
) -> dict[str, list[SkillEvidence]]:
    proposed: dict[str, list[SkillMention]] = defaultdict(list)
    for row in observations:
        proposed[row.posting_id].extend(row.skills)
    records: dict[str, dict[str, SkillEvidence]] = {}
    spelling: dict[str, str] = {}
    for post in postings:
        accepted = _dictionary(post.description)
        for item in ground_proposals(post.description, proposed[post.id]):
            # A stated proficiency level does not make a known technology a second skill.
            stem, _, qualifier = item.skill.casefold().rpartition(" ")
            label = _BY_ALIAS.get(stem, item.skill) if qualifier in _QUALIFIER_FORMS else item.skill
            accepted.setdefault(label, item.model_copy(update={"skill": label}))
        records[post.id] = {item.skill.casefold(): item for item in accepted.values()}
        for key, item in records[post.id].items():
            spelling[key] = min(item.skill, spelling.get(key, item.skill))
    return {
        key: [item.model_copy(update={"skill": spelling[name]}) for name, item in sorted(items.items())]
        for key, items in records.items()
    }


def skills_by_post(
    postings: Iterable[Posting], observations: Iterable[SkillObservation]
) -> dict[str, set[str]]:
    return {
        key: {item.skill for item in items} for key, items in evidence_by_post(postings, observations).items()
    }
