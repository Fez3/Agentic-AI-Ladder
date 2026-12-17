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

    # Hard 4: directional errors — tokenize names then split/resolve on placeholders.
    # Full-name occurrences → __PICK__ / __ALT__ (not pronoun-gated).
    # Surname-alias occurrences → __PICKX__ / __ALTX__ (pronoun-gated: a surname
    # token AFTER the first pronoun in its clause is object-position and suppressed,
    # so "higher than Cole's 42.3" resolves via pronoun, not via "Cole").
    _CLAUSE_SPLIT = re.compile(r'\b(because|while|although|but)\b|[;,]', re.IGNORECASE)
    _PRONOUN      = re.compile(r'\b(he|his|him)\b', re.IGNORECASE)
    _CONNECTOR    = re.compile(r'\s+(?:and|or)\s+', re.IGNORECASE)
    _TOK_PICK_F   = re.compile(r'__PICK__')
    _TOK_ALT_F    = re.compile(r'__ALT__')
    _TOK_PICK_S   = re.compile(r'__PICKX__')
    _TOK_ALT_S    = re.compile(r'__ALTX__')
    _TOK_REL      = re.compile(
        r'(?:__PICK__|__PICKX__).{1,20}over.{1,20}(?:__ALT__|__ALTX__)',
        re.IGNORECASE,
    )

    pick_sn = _surname(pick_name)
    alt_sn  = _surname(alt_name)
    _surnames_ambiguous = pick_sn.lower() == alt_sn.lower()

    def _build_tok(t: str) -> str:
        # Full names with possessive first, then bare; surname aliases last.
        t = re.sub(re.escape(pick_name) + r"'s\b", "__PICK__'s", t, flags=re.IGNORECASE)
        t = re.sub(re.escape(pick_name),             "__PICK__",   t, flags=re.IGNORECASE)
        t = re.sub(re.escape(alt_name)  + r"'s\b", "__ALT__'s",  t, flags=re.IGNORECASE)
        t = re.sub(re.escape(alt_name),              "__ALT__",    t, flags=re.IGNORECASE)
        if not _surnames_ambiguous:
            t = re.sub(r'\b' + re.escape(pick_sn) + r"'s\b", "__PICKX__'s", t, flags=re.IGNORECASE)
            t = re.sub(r'\b' + re.escape(pick_sn) + r'\b',    "__PICKX__",   t, flags=re.IGNORECASE)
            t = re.sub(r'\b' + re.escape(alt_sn)  + r"'s\b", "__ALTX__'s",  t, flags=re.IGNORECASE)
            t = re.sub(r'\b' + re.escape(alt_sn)  + r'\b',    "__ALTX__",    t, flags=re.IGNORECASE)
        return t

    tok_text = _build_tok(text)

    def _first_in_tok(s: str) -> str | None:
        pf = _TOK_PICK_F.search(s)
        af = _TOK_ALT_F.search(s)
        ps = _TOK_PICK_S.search(s)
        as_ = _TOK_ALT_S.search(s)
        pick_pos = min((m.start() for m in (pf, ps) if m), default=None)
        alt_pos  = min((m.start() for m in (af, as_) if m), default=None)
        if pick_pos is not None and alt_pos is not None:
            return pick_name if pick_pos < alt_pos else alt_name
        if pick_pos is not None: return pick_name
        if alt_pos  is not None: return alt_name
        return None

    def _clauses(sentence: str) -> list[str]:
        parts, prev = [], 0
        for m in _CLAUSE_SPLIT.finditer(sentence):
            parts.append(sentence[prev:m.start()])
            prev = m.end()
        parts.append(sentence[prev:])
        return [p.strip() for p in parts if p.strip()]

    def _subject_of_clause(clause: str, sentence: str, prev_subj: str | None) -> str | None:
        # Full-name tokens take priority regardless of pronouns.
        pf = _TOK_PICK_F.search(clause)
        af = _TOK_ALT_F.search(clause)
        if pf and af:
            return pick_name if pf.start() < af.start() else alt_name
        if pf: return pick_name
        if af: return alt_name

        # Surname tokens: only use if the surname appears BEFORE the first pronoun.
        # A surname after a pronoun is object-position ("higher than Cole's 42.3")
        # and is suppressed; fall through to pronoun resolution instead.
        ps  = _TOK_PICK_S.search(clause)
        as_ = _TOK_ALT_S.search(clause)
        pron_m = _PRONOUN.search(clause)

        if ps or as_:
            if pron_m:
                pron_pos = pron_m.start()
                before: list[tuple[int, str]] = []
                if ps  and ps.start()  < pron_pos: before.append((ps.start(),  pick_name))
                if as_ and as_.start() < pron_pos: before.append((as_.start(), alt_name))
                if before:
                    return min(before)[1]
                return _first_in_tok(sentence)
            else:
                if ps and as_:
                    return pick_name if ps.start() < as_.start() else alt_name
                if ps:  return pick_name
                return alt_name

        if pron_m:
            return _first_in_tok(sentence)
        return prev_subj

    flagged_dirs: set[str] = set()
    for field, vals in sent_comparisons.items():
        if not isinstance(vals, dict):
            continue
        pick_v = vals.get(pick_name)
        alt_v  = vals.get(alt_name)
        if pick_v is None or alt_v is None:
            continue
        pick_higher = float(pick_v) > float(alt_v)

        sentences = re.split(r'(?<=[a-z)])\.\s+|[!?]\s+', tok_text)
        prev_subj: str | None = None
        for sentence in sentences:
            if not re.search(re.escape(field), sentence, re.IGNORECASE):
                s_subj = _first_in_tok(sentence)
                if s_subj:
                    prev_subj = s_subj
                continue
            stripped = re.sub(
                r'(?:__PICK__|__PICKX__).{1,20}over.{1,20}(?:__ALT__|__ALTX__)',
                '', sentence, flags=re.IGNORECASE,
            )
            if _TOK_REL.search(sentence) and not _FIELDS.search(stripped):
                s_subj = _first_in_tok(sentence)
                if s_subj:
                    prev_subj = s_subj
                continue
            for clause in _clauses(sentence):
                if not re.search(re.escape(field), clause, re.IGNORECASE):
                    continue
                _parts = _CONNECTOR.split(clause)
                _field_part = " ".join(
                    p for p in _parts if re.search(re.escape(field), p, re.IGNORECASE)
                ) or clause
                has_higher = bool(_HIGHER.search(_field_part))
                has_lower  = bool(_LOWER.search(_field_part))
                if not (has_higher or has_lower):
                    continue
                subject = _subject_of_clause(clause, sentence, prev_subj)
                if subject is None:
                    continue
                key = f"{subject}:{field}"
                if key in flagged_dirs:
                    continue
                subject_is_pick = (subject == pick_name)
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
            s_subj = _first_in_tok(sentence)
            if s_subj:
                prev_subj = s_subj

    # Soft flags
    tl = text.lower()
    for phrase in _SOFT_PHRASES:
        if phrase in tl:
            soft.append(f"vague phrase {phrase!r}")

    return {"grounded": len(hard) == 0, "hard_flags": hard, "soft_flags": soft}
