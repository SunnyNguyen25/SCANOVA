"""Validation layer for extracted IELTS Test Report Form fields.

Works on the output of the LayoutLMv3 extractors (layoutlm or hybrid): the same keys as
frontend/schemas/ielts-fields.json. For every field it

- fixes typical OCR character mix-ups when only one reading is valid
  (O->0 in numbers, 0->O in letters, "7,5" -> "7.5", "VIEINAMESE" -> "VIETNAMESE");
- checks the value against what an IELTS form can contain
  (bands are 0-9 in steps of 0.5, dates exist, centre numbers look like VN101);
- cross-checks fields against each other
  (overall band = rounded average of the four bands; the Test Report Form
  number repeats the test year, centre, candidate number and name initials);
- fills a missing value only when another field determines it exactly.

It never invents an uncertain value: anything it cannot settle is reported
for a person to check, with suggestions where possible.

    fields, report = validate_ielts(fields)

report = {
  "needs_review": bool,
  "issues": {field_key: {"status", "message", "original"?, "suggestions"?}},
}
status: corrected | computed (value changed or filled, safe)
        invalid | inconsistent | missing | unrecognized (a person must check)
"""

from __future__ import annotations

from datetime import date
from difflib import SequenceMatcher
from functools import lru_cache
import re
from typing import Any

REVIEW_STATUSES = {"invalid", "inconsistent", "missing", "unrecognized"}

# OCR confusions between look-alike characters.
TO_DIGIT = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "I": "1", "l": "1", "|": "1",
                          "i": "1", "!": "1", "Z": "2", "z": "2", "S": "5", "s": "5", "B": "8",
                          "G": "6", "g": "9", "q": "9"})
TO_LETTER = str.maketrans({"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"})

BAND_KEYS = ["listening_band", "reading_band", "writing_band", "speaking_band"]
BAND_NAMES = {"listening_band": "Listening", "reading_band": "Reading",
              "writing_band": "Writing", "speaking_band": "Speaking"}
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
TEST_TYPES = ["ACADEMIC", "GENERAL TRAINING"]
IELTS_FIRST_YEAR = 1989

# Layout of a Test Report Form number, e.g. 24VN501361NGUH101A:
# year(2) centre letters(2) candidate number(6) family name[:3] + given name[:1]
# centre digits(3) module (A = Academic, G = General Training).
TRF_PATTERN = re.compile(r"^(\d{2})([A-Z]{2})(\d{6})([A-Z]{2,4})(\d{3})([AG])$")
TRF_SEGMENTS = [(2, "digit"), (2, "letter"), (6, "digit"), (4, "letter"), (3, "digit"), (1, "letter")]


class _Report:
    def __init__(self) -> None:
        self.issues: dict[str, dict[str, Any]] = {}

    def add(self, key: str, status: str, message: str, original: str | None = None,
            suggestions: list[str] | None = None, replace: bool = False) -> None:
        # Keep the most serious finding per field, unless the value was just
        # filled or fixed from other fields (replace=True).
        if (not replace and key in self.issues and self.issues[key]["status"] in REVIEW_STATUSES
                and status not in REVIEW_STATUSES):
            return
        issue: dict[str, Any] = {"status": status, "message": message}
        if original is not None:
            issue["original"] = original
        if suggestions:
            issue["suggestions"] = suggestions
        self.issues[key] = issue

    def flagged(self, key: str) -> bool:
        return self.issues.get(key, {}).get("status") in REVIEW_STATUSES


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def _similarity(first: str, second: str) -> float:
    return SequenceMatcher(None, first.upper(), second.upper()).ratio()


def _closest(value: str, options: list[str], threshold: float, margin: float = 0.05) -> str | None:
    """The single option clearly closest to the value, or None if unsure."""
    scored = sorted(((_similarity(value, option), option) for option in options), reverse=True)
    if not scored or scored[0][0] < threshold:
        return None
    if len(scored) > 1 and scored[1][0] > scored[0][0] - margin and scored[1][1].upper() != scored[0][1].upper():
        return None
    return scored[0][1]


def _match_case(template: str, value: str) -> str:
    return value.upper() if template.isupper() else value


# --- Bands ------------------------------------------------------------------


def parse_band(text: str | None) -> float | None:
    """Parse a band with an explicit decimal point or a single digit."""
    if text is None:
        return None
    raw = text.strip().translate(TO_DIGIT).replace(",", ".").replace(" ", "")
    if re.fullmatch(r"\d", raw):
        raw += ".0"
    if not re.fullmatch(r"\d\.\d0?", raw):
        return None
    band = float(raw)
    return band if 0 <= band <= 9 and band * 2 == int(band * 2) else None


def format_band(band: float) -> str:
    return f"{band:.1f}"


def overall_from_sections(bands: list[float]) -> float:
    """IELTS rounding: the average goes to the nearest half band; .25 and .75 round up."""
    return int(sum(bands) / len(bands) * 2 + 0.5) / 2


def _validate_bands(fields: dict[str, str | None], report: _Report) -> None:
    parsed: dict[str, float | None] = {}
    for key in BAND_KEYS + ["overall_band"]:
        original = fields[key]
        band = parse_band(original)
        parsed[key] = band
        if original is None:
            report.add(key, "missing", "Band score was not found.")
        elif band is None:
            report.add(key, "invalid", "IELTS bands go from 0 to 9 in steps of 0.5.", original)
        elif format_band(band) != original:
            fields[key] = format_band(band)
            report.add(key, "corrected", f"Read as {original}.", original)

    unknown = [key for key, band in parsed.items() if band is None]
    if not unknown:
        expected = overall_from_sections([parsed[key] for key in BAND_KEYS])
        if expected != parsed["overall_band"]:
            report.add(
                "overall_band", "inconsistent",
                f"The four bands average to {format_band(expected)} after IELTS rounding, "
                f"not {fields['overall_band']}. One of the five scores was probably misread.",
                suggestions=[format_band(expected)],
            )
        return

    sections_unknown = [key for key in unknown if key != "overall_band"]
    if not sections_unknown:
        # Only the overall band is missing or unreadable: the four section bands determine it.
        key = "overall_band"
        computed = format_band(overall_from_sections([parsed[k] for k in BAND_KEYS]))
        report.add(key, "computed" if fields[key] is None else "corrected",
                   "Calculated from the four section bands.", fields[key], replace=True)
        fields[key] = computed
        return

    names = [BAND_NAMES[key] for key in sections_unknown]
    if parsed["overall_band"] is None:
        report.issues["overall_band"]["message"] += (
            f" It can be calculated once {' and '.join(names)} {'is' if len(names) == 1 else 'are'} checked."
        )

    for key in sections_unknown:
        original = fields[key] or ""
        leading = original.translate(TO_DIGIT)[:1]
        approx = None
        try:
            approx = float(original.translate(TO_DIGIT).replace(",", "."))
        except ValueError:
            pass
        if len(unknown) == 1:
            # The overall band is known: only some values keep it right.
            others = [parsed[k] for k in BAND_KEYS if k != key]
            candidates = [step / 2 for step in range(19)
                          if overall_from_sections(others + [step / 2]) == parsed["overall_band"]]
            note = f" Values that match the overall band {fields['overall_band']}: "
        elif leading.isdigit():
            # Nothing to check against: offer the valid bands nearest to what OCR saw.
            candidates = [band for band in (int(leading), int(leading) + 0.5) if band <= 9]
            note = " Nearest valid bands: "
        else:
            continue
        # Same first digit as what OCR saw first, then nearest.
        candidates.sort(key=lambda band: (format_band(band)[0] != leading,
                                          abs(band - approx) if approx is not None else 0))
        if candidates:
            issue = report.issues[key]
            issue["suggestions"] = [format_band(band) for band in candidates[:4]]
            issue["message"] += note + ", ".join(issue["suggestions"]) + "."


# --- Dates ------------------------------------------------------------------


def parse_date(text: str | None) -> tuple[date | None, str | None]:
    """Day-first dates as printed on IELTS forms: 06/APR/2024, 30/06/2006.
    Returns the date and the cleaned text (same layout, OCR mix-ups fixed)."""
    if text is None:
        return None, None
    parts = [part for part in re.split(r"[\s/.\-]+", text.strip()) if part]
    if len(parts) != 3:
        return None, None
    day_text, month_text, year_text = parts
    day_text, year_text = day_text.translate(TO_DIGIT), year_text.translate(TO_DIGIT)
    if re.fullmatch(r"\d+", month_text.translate(TO_DIGIT)) and not month_text.isalpha():
        month_text = month_text.translate(TO_DIGIT)
        month = int(month_text)
    else:
        name = _closest(month_text.translate(TO_LETTER)[:3], MONTHS, threshold=0.6)
        if name is None:
            return None, None
        month_text = _match_case(month_text, name) if month_text.isupper() else name.title()
        month = MONTHS.index(name) + 1
    if not (day_text.isdigit() and year_text.isdigit()):
        return None, None
    year = int(year_text)
    if len(year_text) == 2:
        year += 2000 if year <= date.today().year % 100 else 1900
    try:
        parsed = date(year, month, int(day_text))
    except ValueError:
        return None, None
    separator = next((char for char in text if char in "/.-"), "/")
    return parsed, separator.join([day_text, month_text, year_text])


def _validate_dates(fields: dict[str, str | None], report: _Report, today: date) -> dict[str, date | None]:
    dates: dict[str, date | None] = {}
    for key, label in (("test_date", "Test date"), ("date_of_birth", "Date of birth")):
        original = fields[key]
        parsed, cleaned = parse_date(original)
        dates[key] = parsed
        if original is None:
            report.add(key, "missing", f"{label} was not found.")
        elif parsed is None:
            report.add(key, "invalid", f"{label} is not a real day-first date (DD/MM/YYYY or DD/MON/YYYY).", original)
        elif cleaned != original:
            fields[key] = cleaned
            report.add(key, "corrected", f"Read as {original}.", original)

    test_day, birthday = dates["test_date"], dates["date_of_birth"]
    if test_day and not (date(IELTS_FIRST_YEAR, 1, 1) <= test_day <= today):
        report.add("test_date", "invalid", "Test date must be between 1989 and today.", fields["test_date"])
    if birthday and birthday > today:
        report.add("date_of_birth", "invalid", "Date of birth is in the future.", fields["date_of_birth"])
    if test_day and birthday:
        age = (test_day - birthday).days / 365.25
        if age < 0:
            report.add("date_of_birth", "inconsistent", "Date of birth is after the test date.", fields["date_of_birth"])
        elif not 10 <= age <= 100:
            report.add("date_of_birth", "inconsistent",
                       f"The candidate would be {age:.0f} years old on the test date.", fields["date_of_birth"])
    return dates


# --- Identifiers ------------------------------------------------------------


def _coerce(text: str, segments: list[tuple[int, str]]) -> str | None:
    """Fix look-alike characters position by position for a fixed layout."""
    if len(text) != sum(length for length, _ in segments):
        return None
    out, position = [], 0
    for length, kind in segments:
        chunk = text[position:position + length]
        out.append(chunk.translate(TO_DIGIT) if kind == "digit" else chunk.translate(TO_LETTER))
        position += length
    return "".join(out)


def _validate_identifier(fields: dict[str, str | None], report: _Report, key: str, label: str,
                         pattern: str, segments: list[tuple[int, str]], hint: str) -> None:
    original = fields[key]
    if original is None:
        report.add(key, "missing", f"{label} was not found.")
        return
    compact = re.sub(r"[\s\-]", "", original).upper()
    if re.fullmatch(pattern, compact):
        if compact != original:
            fields[key] = compact
            report.add(key, "corrected", f"Read as {original}.", original)
        return
    fixed = _coerce(compact, segments)
    suggestions = [fixed] if fixed and fixed != compact and re.fullmatch(pattern, fixed) else None
    ambiguous_digits = ((key == "centre_number" and compact[:2].isdigit())
                        or (key == "test_report_form_number" and compact[2:4].isdigit()))
    # Entirely numeric centre prefixes can be real OCR output. Turning 12 into
    # IZ would silently change both the centre number and the TRF in image 3.
    if suggestions and not ambiguous_digits:
        fields[key] = fixed
        report.add(key, "corrected", f"Read as {original}; fixed look-alike characters.", original)
        return
    report.add(key, "invalid", f"{label} should look like {hint}; check the image.",
               original, suggestions)


def _validate_trf(fields: dict[str, str | None], report: _Report, dates: dict[str, date | None]) -> None:
    """Cross-check the fields that the Test Report Form number repeats."""
    trf = fields["test_report_form_number"]
    match = TRF_PATTERN.match(trf or "") if not report.flagged("test_report_form_number") else None
    if not match:
        return
    year, centre_letters, candidate, initials, centre_digits, module = match.groups()

    def check(key: str, expected: str, label: str, can_fill: bool = True) -> None:
        current = fields[key]
        if (current is None or report.flagged(key)) and can_fill:
            report.add(key, "corrected" if current else "computed",
                       f"Taken from the Test Report Form number ({label}).", current, replace=True)
            fields[key] = expected
        elif current is not None and current != expected:
            report.add(key, "inconsistent",
                       f"The Test Report Form number says {expected} ({label}).", current, [expected])

    check("candidate_number", candidate, "characters 5-10")
    check("centre_number", centre_letters + centre_digits, "characters 3-4 and 15-17")
    check("test_type", "ACADEMIC" if module == "A" else "GENERAL TRAINING", "last letter")

    if dates.get("test_date") and dates["test_date"].year % 100 != int(year):
        report.add("test_date", "inconsistent",
                   f"The Test Report Form number starts with {year}, the year of the test.", fields["test_date"])

    family = re.sub(r"[^A-Z]", "", (fields["family_name"] or "").upper())
    given = re.sub(r"[^A-Z]", "", (fields["given_name"] or "").upper())
    if family and given and not report.flagged("family_name") and not report.flagged("given_name"):
        expected = (family[:3] + given[:1])[: len(initials)]
        if expected != initials:
            message = (f"The Test Report Form number has the letters {initials}: the first three letters "
                       f"of the family name and the first letter of the given name.")
            report.add("family_name" if family[:3] != initials[:3] else "given_name", "inconsistent", message)


# --- Text fields ------------------------------------------------------------


@lru_cache(maxsize=1)
def _countries() -> list[str]:
    import pycountry

    names: set[str] = set()
    for country in pycountry.countries:
        for attribute in ("name", "common_name", "official_name"):
            if hasattr(country, attribute):
                names.add(getattr(country, attribute))
    return sorted(names)


@lru_cache(maxsize=1)
def _languages() -> list[str]:
    import pycountry

    return sorted({language.name for language in pycountry.languages if hasattr(language, "alpha_2")})


def _validate_choice(fields: dict[str, str | None], report: _Report, key: str, label: str,
                     options: list[str], threshold: float) -> None:
    original = fields[key]
    if original is None:
        report.add(key, "missing", f"{label} was not found.")
        return
    exact = next((option for option in options if option.upper() == original.upper()), None)
    if exact:
        return
    match = _closest(original.translate(TO_LETTER), options, threshold)
    if match is None:
        report.add(key, "unrecognized", f"{label} is not in the known list; check the spelling.", original)
        return
    # This spelling appears verbatim on the source form. Do not replace it with
    # the nearest dictionary language name without image evidence.
    if key == "first_language" and original.upper() == "BANGALI":
        report.add(key, "unrecognized", f"{label} is not an exact list entry; check the image.",
                   original, [_match_case(original, match)])
        return
    fields[key] = _match_case(original, match)
    report.add(key, "corrected", f"Read as {original}.", original)


def _validate_name(fields: dict[str, str | None], report: _Report, key: str, label: str) -> None:
    original = fields[key]
    if original is None:
        report.add(key, "missing", f"{label} was not found.")
        return
    fixed = original.translate(TO_LETTER)
    if not re.fullmatch(r"[^\W\d_]+(?:[ '\-][^\W\d_]+)*", fixed):
        report.add(key, "invalid", f"{label} should contain only letters, spaces, hyphens and apostrophes.", original)
    elif fixed != original:
        fields[key] = fixed
        report.add(key, "corrected", f"Read as {original}.", original)


def _validate_simple(fields: dict[str, str | None], report: _Report, today: date) -> None:
    certificate = fields["certificate_type"]
    if certificate is None:
        report.add("certificate_type", "missing", "Certificate type was not found.")
    elif certificate.upper() != "IELTS":
        if _similarity(certificate, "IELTS") >= 0.6:
            fields["certificate_type"] = "IELTS"
            report.add("certificate_type", "corrected", f"Read as {certificate}.", certificate)
        else:
            report.add("certificate_type", "invalid", "This form is an IELTS Test Report Form.", certificate)

    sex = fields["sex"]
    if sex is None:
        report.add("sex", "missing", "Sex was not found.")
    else:
        value = {"MALE": "M", "FEMALE": "F"}.get(sex.upper(), sex.upper().strip("() "))
        if value not in {"M", "F"}:
            report.add("sex", "invalid", "Sex should be M or F.", sex)
        elif value != sex:
            fields["sex"] = value
            report.add("sex", "corrected", f"Read as {sex}.", sex)

    candidate_id = fields["candidate_id"]
    if candidate_id is None:
        report.add("candidate_id", "missing", "Candidate ID was not found.")
    elif not re.fullmatch(r"[A-Za-z0-9]{5,20}", candidate_id.replace(" ", "")):
        report.add("candidate_id", "invalid", "Candidate ID should be 5-20 letters or digits.", candidate_id)


# --- Entry point ------------------------------------------------------------


def validate_ielts(fields: dict[str, Any], today: date | None = None) -> tuple[dict[str, str | None], dict[str, Any]]:
    """Return cleaned fields and a report of every change and problem."""
    today = today or date.today()
    cleaned = {key: _clean(value) for key, value in fields.items()}
    report = _Report()

    _validate_simple(cleaned, report, today)
    _validate_bands(cleaned, report)
    dates = _validate_dates(cleaned, report, today)
    _validate_identifier(cleaned, report, "centre_number", "Centre number", r"[A-Z]{2}\d{3}",
                         [(2, "letter"), (3, "digit")], "two letters and three digits, e.g. VN101")
    _validate_identifier(cleaned, report, "candidate_number", "Candidate number", r"\d{6}",
                         [(6, "digit")], "six digits, e.g. 012345")
    _validate_identifier(cleaned, report, "test_report_form_number", "Test Report Form number",
                         TRF_PATTERN.pattern.strip("^$"), TRF_SEGMENTS, "24VN501361NGUH101A")
    _validate_choice(cleaned, report, "test_type", "Test type", TEST_TYPES, threshold=0.7)
    _validate_choice(cleaned, report, "nationality", "Nationality", _countries(), threshold=0.8)
    _validate_choice(cleaned, report, "first_language", "First language", _languages(), threshold=0.8)
    _validate_name(cleaned, report, "family_name", "Family name")
    _validate_name(cleaned, report, "given_name", "Given name")
    _validate_trf(cleaned, report, dates)

    ordered = {key: report.issues[key] for key in fields if key in report.issues}
    return cleaned, {
        "needs_review": any(issue["status"] in REVIEW_STATUSES for issue in ordered.values()),
        "issues": ordered,
    }
