"""Resolve deterministic intake questions and reviewer-supplied search scope."""

import re

from .schemas import HiringRequest, Question, QuestionKey

_AMBIGUOUS_ROLES = frozenset(
    "analyst associate consultant developer designer engineer intern manager officer specialist "
    "staff technician tester worker recruiter administrator architect".split()
)
# A standalone occupation can intentionally replace the one in the initial request.
_STANDALONE_OCCUPATIONS = _AMBIGUOUS_ROLES | frozenset(
    "accountant actuary attorney auditor baker barber buyer carpenter chef chemist chiropractor "
    "copywriter counselor dentist dietitian doctor driver electrician epidemiologist firefighter "
    "journalist lawyer librarian machinist mechanic midwife nurse optometrist paralegal pharmacist "
    "photographer physician physicist pilot plumber programmer psychologist researcher scientist "
    "surgeon surveyor teacher therapist translator veterinarian welder writer".split()
)
_AMBIGUOUS_ANSWERS = frozenset(
    {
        "any",
        "anywhere",
        "anything",
        "anything is fine",
        "does not matter",
        "do not know",
        "idk",
        "na",
        "n/a",
        "no idea",
        "no preference",
        "none",
        "not sure",
        "somewhere",
        "tbd",
        "unknown",
    }
)
_BROAD_LOCATIONS = frozenset(
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|"
    "illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    "mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|"
    "north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|"
    "utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|india|united states|usa|us|u.s.|"
    "canada|australia|united kingdom|uk|france|germany|italy|spain|portugal|switzerland|sweden|norway|"
    "denmark|finland|belgium|netherlands|ireland|poland|austria|greece|czechia|romania|ukraine|"
    "japan|south korea|china|taiwan|thailand|vietnam|philippines|indonesia|malaysia|bangladesh|pakistan|"
    "new zealand|south africa|nigeria|kenya|brazil|argentina|chile|colombia|mexico|israel|egypt|"
    "saudi arabia|united arab emirates|uae|ontario|karnataka|maharashtra|tamil nadu|telangana|gujarat|kerala|"
    "rajasthan|uttar pradesh|west bengal".split("|")
) | frozenset(
    "al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd "
    "oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy".split()
)
_SCOPE_MARKERS = re.compile(
    r"\b(?:state[ -]?wide|province[ -]?wide|nation[ -]?wide|country[ -]?wide|entire|all of|whole|across)\b",
    re.I,
)
_UNSPECIFIED_PLACE = re.compile(
    r"^(?:(?:somewhere|anywhere)|(?:(?:a|an|any|some) )?"
    r"(?:(?:unspecified|unidentified|unknown|particular|nearby|local|major|large|small|other) )?"
    r"(?:city|town|metro(?: area)?|location|place|region|state|country))"
    r"(?:\s+(?:in|near|around)\s+(?P<region>.+))?$",
    re.I,
)
_PLACEHOLDER_ROLE = re.compile(
    r"^(?:(?:a|an|any|some|open|unspecified|generic|other)\s+)?"
    r"(?:[\w -]+\s+)?(?:job|role|position|occupation|opening)s?$"
)
_LEVEL_PREFIX = re.compile(
    r"^(?P<level>entry[- ]level|mid[- ]level|senior (?:staff|principal)|senior|sr\.?|junior|jr\.?|staff|lead|principal|associate)"
    r"(?:\s+|$)",
    re.I,
)
_LEVEL_ALIASES = {"sr": "senior", "jr": "junior", "entry-level": "entry level", "mid-level": "mid level"}
_ROLE_DISCIPLINES = {
    "analyst": {"business", "data", "financial", "finance", "marketing", "research", "security", "systems"},
    "architect": {"cloud", "enterprise", "landscape", "security", "software", "solutions"},
    "designer": {"graphic", "industrial", "interior", "product", "ux", "visual", "web"},
    "developer": {"backend", "front end", "frontend", "full stack", "mobile", "software", "web"},
    "engineer": {
        "aerospace",
        "backend",
        "chemical",
        "civil",
        "cloud",
        "data",
        "electrical",
        "electronics",
        "embedded",
        "frontend",
        "industrial",
        "machine learning",
        "manufacturing",
        "biomedical",
        "nuclear",
        "environmental",
        "mechanical",
        "ml",
        "network",
        "platform",
        "process",
        "quality",
        "reliability",
        "security",
        "software",
        "structural",
        "systems",
        "test",
    },
    "manager": {
        "account",
        "engineering",
        "finance",
        "marketing",
        "operations",
        "product",
        "project",
        "sales",
    },
    "specialist": {"benefits", "communications", "marketing", "operations", "payroll", "recruitment"},
    "technician": {"electrical", "lab", "laboratory", "maintenance", "network"},
}
_TITLE_GROUPS = (
    ("Backend Engineer", "Back-end Engineer", "Backend Developer"),
    ("Data Analyst", "Data Analytics Analyst", "Business Data Analyst"),
    ("Machine Learning Engineer", "ML Engineer"),
    ("Product Manager", "Product Management Specialist"),
    ("Software Engineer", "Software Developer", "Software Development Engineer"),
)
_ALIASES = {name.casefold(): group for group in _TITLE_GROUPS for name in group}


def _key(value: str) -> str:
    return " ".join(value.casefold().replace("’", "'").replace("[redacted]", " ").split()).strip(" .?!,")


def _missing(value: str) -> bool:
    value = value.replace("don't", "do not").replace("doesn't", "does not").replace("i'm ", "i am ")
    value = re.sub(r"^i (?:am )?", "", value)
    return value in _AMBIGUOUS_ANSWERS or sum(character.isalpha() for character in value) < 2


def _split_role(role: str) -> tuple[str, str]:
    match = _LEVEL_PREFIX.match(role)
    if not match:
        return role, ""
    level = match["level"].lower().rstrip(".")
    return role[match.end() :].strip(), _LEVEL_ALIASES.get(level, level)


def search_role(request: HiringRequest) -> tuple[list[str], str]:
    """Keep the supplied title first and filter levels independently of word order in a posting."""
    title, level = _split_role(request.role)
    aliases = _ALIASES.get(_key(title), ())
    return [title, *(name for name in aliases if _key(name) != _key(title))], request.seniority or level


def geography(location: str) -> str:
    place = " ".join(_SCOPE_MARKERS.sub(" ", location).split()).strip(" ,.-()")
    return re.sub(r"^(?:the\s+)?(?:(?:state|province|country) of\s+)?", "", place, flags=re.I)


def _needs_role(role: str) -> bool:
    return (
        _missing(role)
        or role in _AMBIGUOUS_ROLES
        or bool(_PLACEHOLDER_ROLE.fullmatch(role))
        or any(role in disciplines for disciplines in _ROLE_DISCIPLINES.values())
    )


def _needs_location(request: HiringRequest) -> bool:
    location = _key(request.location)
    place = _key(geography(location))
    if place in {"global", "worldwide", "anywhere", "anywhere in the world"}:
        return request.work_mode != "remote"
    return (
        _missing(place)
        or place in {"remote", "local"}
        or bool(_UNSPECIFIED_PLACE.fullmatch(place))
        or (place in _BROAD_LOCATIONS and not _SCOPE_MARKERS.search(location))
    )


def questions_for(request: HiringRequest) -> list[Question]:
    role, _ = _split_role(request.role)
    result = []
    if _needs_role(_key(role)):
        result.append(
            Question(key="role", prompt="What specific job title or discipline should the search use?")
        )
    if _needs_location(request):
        result.append(
            Question(
                key="location",
                prompt="Which city or metro should the search cover? Include the state or country, or name a state or country and confirm statewide or nationwide scope.",
            )
        )
    return result


def apply_answer(request: HiringRequest, key: QuestionKey, answer: str) -> HiringRequest:
    """Merge a partial answer with the last meaningful input for this field."""
    if _missing(_key(answer)):
        return request
    if key == "location":
        if _SCOPE_MARKERS.fullmatch(answer):
            region = geography(request.location)
            unspecific = _UNSPECIFIED_PLACE.fullmatch(region)
            if unspecific and unspecific["region"]:
                region = unspecific["region"]
            if _key(region) not in _BROAD_LOCATIONS:
                return request
            answer = f"{region} {answer}"
        return request.model_copy(update={"location": answer})

    previous_role, previous_level = _split_role(request.role)
    occupation = _key(previous_role)
    title, answer_level = _split_role(answer)
    if _key(title) in _ROLE_DISCIPLINES.get(occupation, set()):
        title = f"{title.upper() if _key(title) in {'ml', 'ux'} else title.title()} {previous_role.title()}"
    elif occupation in _ROLE_DISCIPLINES.get(_key(title), set()):
        title = f"{previous_role} {title.title()}"
    elif _needs_role(_key(title)) and occupation in _ROLE_DISCIPLINES and _key(title) not in _AMBIGUOUS_ROLES:
        # Keep the occupation in scope when an answer still does not specify a job.
        return request
    elif (
        occupation in _AMBIGUOUS_ROLES
        and len(title.split()) == 1
        and _key(title) not in _STANDALONE_OCCUPATIONS
    ):
        # The prompt invites a discipline. Keep the existing occupation for an unfamiliar specialty.
        title = f"{title[:1].upper()}{title[1:]} {previous_role.title()}"
    return request.model_copy(
        update={"role": title, "seniority": answer_level or request.seniority or previous_level}
    )
