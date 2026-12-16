import re
from typing import Any

_COMPARATIVES = re.compile(r'\b(higher|lower|more|less|better|ranked)\b', re.IGNORECASE)
_FIELDS = re.compile(
    r'\b(draft value|points over replacement|injury risk|'
    r'survival probability|position rank|projected points)\b',
    re.IGNORECASE,
)
_HIGHER = re.compile(r'\b(higher|more|better)\b', re.IGNORECASE)
_LOWER = re.compile(r'\b(lower|less)\b', re.IGNORECASE)
_SOFT_PHRASES = [
    "top-tier", "elite", "top-ranked", "current round",
    "stage of the draft", "minimal", "significant",
]


def _sent_values(sent_comparisons: dict) -> list[float]:
    vals: list[float] = []
    for v in sent_comparisons.values():
        if isinstance(v, dict):
            vals.extend(float(x) for x in v.values())
        elif isinstance(v, (int, float)):
            vals.append(float(v))
    return vals


def check_grounding(
    text: str,
    sent_comparisons: dict[str, Any],
    pick_name: str,
    alt_name: str,
    known_names: list[str],
) -> dict:
    hard: list[str] = []
    soft: list[str] = []

    # Hard 1: numbers not within ±0.05 of any sent value.
    # Strip player names first so digits embedded in names (e.g. "Player WR #7") are excluded.
    _name_re = re.compile(
        r'(?:' + re.escape(pick_name) + r'|' + re.escape(alt_name) + r')',
        re.IGNORECASE,
    )
    scrubbed = _name_re.sub('', text)
    allowed = _sent_values(sent_comparisons)
    seen_nums: set[str] = set()
    for m in re.finditer(r'\b\d+(?:\.\d+)?', scrubbed):
        if m.end() < len(scrubbed) and scrubbed[m.end()] == '-':
            continue  # skip hyphenated tokens like "12-team"
        raw = m.group()
        if raw in seen_nums:
            continue
        seen_nums.add(raw)
        if not any(abs(float(raw) - v) <= 0.05 for v in allowed):
            hard.append(f"ungrounded number {raw!r}")

    # Hard 2: unauthorized player names
    allowed_names = {pick_name.lower(), alt_name.lower()}
    for name in known_names:
        if name.lower() in allowed_names:
            continue
        if re.search(r'\b' + re.escape(name) + r'\b', text, re.IGNORECASE):
            hard.append(f"unauthorized name {name!r}")

    # Hard 3: comparative about a field not in sent_comparisons
    sent_fields = {k.lower() for k in sent_comparisons}
    flagged_fields: set[str] = set()
    for fm in _FIELDS.finditer(text):
        field = fm.group().lower()
        if field in sent_fields or field in flagged_fields:
            continue
        window = text[max(0, fm.start() - 60): fm.end() + 60]
        if _COMPARATIVES.search(window):
            hard.append(f"comparative about unsent field {field!r}")
            flagged_fields.add(field)

    # Hard 4: directional errors — resolve subject by clause, not nearest name
    _CLAUSE_SPLIT = re.compile(r'\b(because|while|although|but)\b|[;,]', re.IGNORECASE)
    _PRONOUN = re.compile(r'\b(he|his|him)\b', re.IGNORECASE)
    _RELATIONAL = re.compile(
        re.escape(pick_name) + r'.{1,20}over.{1,20}' + re.escape(alt_name), re.IGNORECASE
    )

    def _clauses(sentence: str) -> list[str]:
        parts, prev = [], 0
        for m in _CLAUSE_SPLIT.finditer(sentence):
            parts.append(sentence[prev:m.start()])
            prev = m.end()
        parts.append(sentence[prev:])
        return [p.strip() for p in parts if p.strip()]

    def _subject_in_clause(clause: str, sentence: str) -> str | None:
        """Return pick_name, alt_name, or None as the subject of a directional claim."""
        pick_re = re.compile(re.escape(pick_name), re.IGNORECASE)
        alt_re = re.compile(re.escape(alt_name), re.IGNORECASE)
        pick_m = pick_re.search(clause)
        alt_m = alt_re.search(clause)
        if pick_m and alt_m:
            return pick_name if pick_m.start() < alt_m.start() else alt_name
        if pick_m:
            return pick_name
        if alt_m:
            return alt_name
        # Pronoun fallback: subject is first player name in the whole sentence
        if _PRONOUN.search(clause):
            sp = pick_re.search(sentence)
            sa = alt_re.search(sentence)
            if sp and sa:
                return pick_name if sp.start() < sa.start() else alt_name
            if sp:
                return pick_name
            if sa:
                return alt_name
        return None

    flagged_dirs: set[str] = set()
    for field, vals in sent_comparisons.items():
        if not isinstance(vals, dict):
            continue
        pick_v = vals.get(pick_name)
        alt_v = vals.get(alt_name)
        if pick_v is None or alt_v is None:
            continue
        pick_higher = float(pick_v) > float(alt_v)

        for sentence in re.split(r'(?<=[.!?])\s+', text):
            if not re.search(re.escape(field), sentence, re.IGNORECASE):
                continue
            # Skip pure relational clauses ("X over Y") with no field-level claim
            if _RELATIONAL.search(sentence) and not _FIELDS.search(
                re.sub(re.escape(pick_name) + r'.{1,20}over.{1,20}' + re.escape(alt_name),
                       '', sentence, flags=re.IGNORECASE)
            ):
                continue
            for clause in _clauses(sentence):
                if not re.search(re.escape(field), clause, re.IGNORECASE):
                    continue
                has_higher = bool(_HIGHER.search(clause))
                has_lower = bool(_LOWER.search(clause))
                if not (has_higher or has_lower):
                    continue
                subject = _subject_in_clause(clause, sentence)
                if subject is None:
                    continue
                key = f"{subject}:{field}"
                if key in flagged_dirs:
                    continue
                subject_is_pick = subject == pick_name
                if subject_is_pick:
                    wrong = (has_higher and not pick_higher) or (has_lower and pick_higher)
                else:
                    wrong = (has_higher and pick_higher) or (has_lower and not pick_higher)
                if wrong:
                    direction = "higher" if has_higher else "lower"
                    hard.append(
                        f"direction error: {subject!r} claimed {direction} {field!r}"
                        f" but data disagrees"
                    )
                    flagged_dirs.add(key)

    # Soft flags
    tl = text.lower()
    for phrase in _SOFT_PHRASES:
        if phrase in tl:
            soft.append(f"vague phrase {phrase!r}")

    return {"grounded": len(hard) == 0, "hard_flags": hard, "soft_flags": soft}
