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
_NAME_SUFFIXES = re.compile(r'\b(Jr|Sr|II|III|IV)\.?$', re.IGNORECASE)


def _surname(name: str) -> str:
    """Return the surname (last token after dropping generational suffixes)."""
    tokens = name.strip().split()
    while tokens and _NAME_SUFFIXES.match(tokens[-1]):
        tokens.pop()
    return tokens[-1] if tokens else name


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

    # Hard 2: unauthorized player names (full names only — surname aliases are not checked
    # here to avoid false positives on common words like "Brown" or "Cook").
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

    pick_sn = _surname(pick_name)
    alt_sn = _surname(alt_name)
    # If pick and alt share a surname, don't use surname aliases (ambiguity guard).
    _surnames_ambiguous = pick_sn.lower() == alt_sn.lower()

    pick_re = re.compile(re.escape(pick_name), re.IGNORECASE)
    alt_re = re.compile(re.escape(alt_name), re.IGNORECASE)
    # Possessive-aware surname patterns: "Hale" or "Hale's"
    if not _surnames_ambiguous:
        pick_sn_re = re.compile(r'\b' + re.escape(pick_sn) + r"(?:'s)?\b", re.IGNORECASE)
        alt_sn_re = re.compile(r'\b' + re.escape(alt_sn) + r"(?:'s)?\b", re.IGNORECASE)
    else:
        pick_sn_re = None
        alt_sn_re = None

    def _first_player_in(s: str) -> str | None:
        """Return pick_name or alt_name for whichever appears first (full name or surname)."""
        pick_full = pick_re.search(s)
        alt_full = alt_re.search(s)
        pick_pos = pick_full.start() if pick_full else None
        alt_pos = alt_full.start() if alt_full else None
        if not _surnames_ambiguous:
            pick_sn_m = pick_sn_re.search(s)
            alt_sn_m = alt_sn_re.search(s)
            if pick_sn_m and (pick_pos is None or pick_sn_m.start() < pick_pos):
                pick_pos = pick_sn_m.start()
            if alt_sn_m and (alt_pos is None or alt_sn_m.start() < alt_pos):
                alt_pos = alt_sn_m.start()
        if pick_pos is not None and alt_pos is not None:
            return pick_name if pick_pos < alt_pos else alt_name
        if pick_pos is not None:
            return pick_name
        if alt_pos is not None:
            return alt_name
        return None

    def _clauses(sentence: str) -> list[str]:
        parts, prev = [], 0
        for m in _CLAUSE_SPLIT.finditer(sentence):
            parts.append(sentence[prev:m.start()])
            prev = m.end()
        parts.append(sentence[prev:])
        return [p.strip() for p in parts if p.strip()]

    def _subject_in_clause(clause: str, sentence: str, prev_subject: str | None) -> str | None:
        """Return pick_name, alt_name, or None as the subject of a directional claim.

        Resolution order:
        1. Full name in clause (earlier position wins)
        2. Surname alias in clause — only when no pronoun (avoids object-position matches
           like 'higher than Cole's 42.3' being read as subject)
        3. Pronoun in clause → first player in sentence (full name or surname)
        4. Previous sentence's subject (carry-forward)
        """
        pick_m = pick_re.search(clause)
        alt_m = alt_re.search(clause)
        if pick_m and alt_m:
            return pick_name if pick_m.start() < alt_m.start() else alt_name
        if pick_m:
            return pick_name
        if alt_m:
            return alt_name

        # Surname aliases — skip when pronoun present to avoid object-position confusion
        if not _surnames_ambiguous and not _PRONOUN.search(clause):
            pick_sn_m = pick_sn_re.search(clause)
            alt_sn_m = alt_sn_re.search(clause)
            if pick_sn_m and alt_sn_m:
                return pick_name if pick_sn_m.start() < alt_sn_m.start() else alt_name
            if pick_sn_m:
                return pick_name
            if alt_sn_m:
                return alt_name

        # Pronoun fallback: first resolved player in the sentence
        if _PRONOUN.search(clause):
            first = _first_player_in(sentence)
            if first:
                return first

        return prev_subject

    # Connector pattern to split clauses into field-specific sub-phrases.
    # "higher X and lower Y" is split so comparatives don't bleed across fields.
    _CONNECTOR = re.compile(r'\s+(?:and|or)\s+', re.IGNORECASE)

    flagged_dirs: set[str] = set()
    for field, vals in sent_comparisons.items():
        if not isinstance(vals, dict):
            continue
        pick_v = vals.get(pick_name)
        alt_v = vals.get(alt_name)
        if pick_v is None or alt_v is None:
            continue
        pick_higher = float(pick_v) > float(alt_v)

        # Only split on "." when preceded by a lowercase letter or ")" so that
        # single-letter player initials ("J.", "C.") are not treated as sentence ends.
        sentences = re.split(r'(?<=[a-z)])\.\s+|[!?]\s+', text)
        prev_subject: str | None = None
        for sentence in sentences:
            if not re.search(re.escape(field), sentence, re.IGNORECASE):
                # Still update prev_subject for pronoun carry-forward
                s_subj = _first_player_in(sentence)
                if s_subj:
                    prev_subject = s_subj
                continue
            # Skip pure relational clauses ("X over Y") with no field-level claim
            if _RELATIONAL.search(sentence) and not _FIELDS.search(
                re.sub(re.escape(pick_name) + r'.{1,20}over.{1,20}' + re.escape(alt_name),
                       '', sentence, flags=re.IGNORECASE)
            ):
                s_subj = _first_player_in(sentence)
                if s_subj:
                    prev_subject = s_subj
                continue
            for clause in _clauses(sentence):
                if not re.search(re.escape(field), clause, re.IGNORECASE):
                    continue
                # Isolate comparatives to the sub-phrase containing this field.
                # "higher draft value ... and lower injury risk" splits so
                # "lower" from injury risk doesn't infect the draft value check.
                _parts = _CONNECTOR.split(clause)
                _field_part = " ".join(
                    p for p in _parts if re.search(re.escape(field), p, re.IGNORECASE)
                ) or clause
                has_higher = bool(_HIGHER.search(_field_part))
                has_lower = bool(_LOWER.search(_field_part))
                if not (has_higher or has_lower):
                    continue
                subject = _subject_in_clause(clause, sentence, prev_subject)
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
            s_subj = _first_player_in(sentence)
            if s_subj:
                prev_subject = s_subj

    # Soft flags
    tl = text.lower()
    for phrase in _SOFT_PHRASES:
        if phrase in tl:
            soft.append(f"vague phrase {phrase!r}")

    return {"grounded": len(hard) == 0, "hard_flags": hard, "soft_flags": soft}
