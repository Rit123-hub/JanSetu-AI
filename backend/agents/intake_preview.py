from backend.schemas.grievance import Complaint
from backend.core import input_guard

# Temporary demonstration vocabulary, not the official category master.
RULES = {
    "Water supply": ("water", "pipeline", "pipe", "पाणी", "पाईप", "पानी"),
    "Sanitation": ("garbage", "rubbish", "waste", "drainage", "कचरा", "नाली"),
    "Roads": ("pothole", "road", "रस्ता", "सड़क"),
    "Street lighting": ("streetlight", "street light", "दिवा", "स्ट्रीट लाइट"),
}
SENSITIVE_HINTS = ("harassment", "assault", "corruption", "bribe", "छळ", "भ्रष्टाचार", "उत्पीड़न")

def preview(data: Complaint):
    screened = input_guard.screen(data.complaint)
    locality = input_guard.screen(data.locality)
    complaint = screened.text.casefold()
    matches = [category for category, terms in RULES.items() if any(t in complaint for t in terms)]
    sensitive = any(t in complaint for t in SENSITIVE_HINTS)
    return {
        "category_hint": matches[0] if len(matches) == 1 and not sensitive else "Needs classification",
        "review": "Restricted review suggested" if sensitive else "Manual review required",
        "method": "Local keyword rules (not an LLM or official policy decision)",
        "locality": locality.redacted,
        "complaint": screened.redacted,
        "security_notice": {"instructions_blocked": bool(screened.reasons or locality.reasons),
                            "private_details_masked": screened.private or locality.private},
    }
