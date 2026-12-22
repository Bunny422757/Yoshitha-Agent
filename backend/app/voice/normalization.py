import re
import unicodedata

SQUARE_YARDS = re.compile(r"\b(?:sq\.?\s*(?:yds?|yards?)|square\s+yards?)\b", re.I)
RUPEES = re.compile(r"₹\s*(\d+(?:,\d+)*(?:\.\d+)?)")
UNITS = {"te-IN": ("చదరపు గజాలు", "రూపాయలు"), "hi-IN": ("वर्ग गज", "रुपये")}


def for_synthesis(text, language):
    """Adjust speech units without changing figures, dates or project names."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    if language in UNITS:
        area, currency = UNITS[language]
        text = SQUARE_YARDS.sub(area, text)
        text = RUPEES.sub(lambda match: f"{match[1]} {currency}", text)
    return text
