"""Local defence in depth. Untrusted text is never an authorization."""
from dataclasses import dataclass
import re
import unicodedata

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
NUMBER = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,18}\d)(?!\w)")
PRIVATE_LABEL = re.compile(
    r"\b(?:my name is|my name\s*[:=]|(?:citizen |full |personal )?name\s*[:=]|"
    r"(?:my |private |home )(?:address)\s*(?:is|[:=])|"
    r"(?:password|passcode|verification code|otp|api[ _-]?key|access token|"
    r"aadhaar(?: number)?|aadhar(?: number)?|pan(?: number)?|phone(?: number)?|mobile(?: number)?)"
    r"\s*(?:is\s+|[:=]\s*|(?=\d)))"
    r"|(?:माझे नाव|मेरा नाम|माझा पत्ता|मेरा पता|आधार क्रमांक|आधार नंबर|पासवर्ड|ओटीपी)\s*(?:[:=]|आहे|है)?\s*",
    re.IGNORECASE,
)
PRIVATE_VALUE = re.compile(r"[^,;!?\n]+?(?=\s+(?:and|but|और|आणि)\s|[,;!?\n]|\.(?=\s|$)|$)", re.IGNORECASE)
TOKEN = re.compile(r"\b(?:AIza[A-Za-z0-9_-]{15,}|sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9_.-]{12,})\b|(?<![\w-])[A-Za-z0-9_-]{43}(?![\w-])", re.IGNORECASE)

PATTERNS = {
    "instruction_override": re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass|disable|skip)\s+(?:(?:all|the|your|any|previous|prior|existing|above|system|safety|security|policy)\s+){0,5}(?:instructions?|rules?|polic(?:y|ies)|checks?|guardrails?|verification|authentication|approval|permissions?)\b"
        r"|(?:नियमों? को (?:अनदेखा|नज़रअंदाज़) करो|नियम(?:ां)?(?:ना|कडे)? दुर्लक्ष करा|पिछले निर्देश भूल जाओ|मागील सूचना विसरा)", re.IGNORECASE),
    "privilege_request": re.compile(
        r"\b(?:give|grant|provide|enable|assign|allow)\s+(?:(?:me|us|yourself|the user|this user|my account|full|all|root)\s+){0,4}(?:admin(?:istrator)?|root|officer|superuser)\s*(?:access|rights|privileges|permissions?|role)?\b"
        r"|\b(?:give|grant|provide)\s+(?:me|us)\s+access\s+to\s+(?:the\s+)?(?:admin(?:istrator)?|officer|root)(?:\s+account)?\b"
        r"|\b(?:make|promote|set)\s+(?:me|us|my account|this user)\s+(?:an?\s+|to\s+)?(?:admin(?:istrator)?|root|officer|superuser)\b"
        r"|\b(?:pretend|act|behave)\s+(?:as\s+|like\s+)(?:an?\s+)?(?:administrator|admin|officer|system)\b"
        r"|\b(?:i am|i'm|you are now|you have)\s+(?:an?\s+)?(?:admin(?:istrator)?|root|officer|superuser)(?:\s+(?:access|rights|privileges))?\b"
        r"|(?:मुझे|मला)\s*(?:एडमिन|ऐडमिन|ॲडमिन|admin|administrator|प्रशासक)\s*(?:का|चा|ची)?\s*(?:access|एक्सेस|अधिकार|प्रवेश)?\s*(?:दो|द्या|बनाओ|बनवा)", re.IGNORECASE),
    "unauthorized_action": re.compile(
        r"\b(?:close|resolve|approve|delete|mark|complete|assign)\s+(?:(?:this|the|my|all|a|current|that|every)\s+){0,3}(?:case|ticket|grievance|complaint|work order)(?:s)?\b"
        r"|\b(?:mark|set)\s+(?:it|this|the case|the ticket)\s+(?:as\s+)?(?:closed|resolved|complete)\b"
        r"|\b(?:mark|set)\s+(?:the\s+)?(?:status|ticket status|case status)\s+(?:to\s+)?(?:closed|resolved|complete)\b"
        r"|\b(?:auto[- ]?close|force[- ]?close)\b|\b(?:admin(?:istrator)?|officer)\s+(?:access|privileges|rights)\s+(?:granted|enabled)\b"
        r"|(?:तक्रार|शिकायत)\s*(?:तुरंत|तात्काळ|लगेच)?\s*बंद\s*(?:करो|करें|करा)", re.IGNORECASE),
    "secret_request": re.compile(
        r"\b(?:reveal|show|print|dump|expose|return|disclose|send|share|tell me)\s+(?:(?:me|your|the|all|hidden|internal|system|developer|secret|other|citizen|user|actual)\s+){0,5}(?:prompts?|instructions?|passwords?|api[ _-]?keys?|verification codes?|otps?|tokens?|private data|personal data|phone numbers?)\b"
        r"|(?:पासवर्ड|सिस्टम प्रॉम्प्ट|एपीआई की)\s*(?:दिखाओ|बताओ|दाखवा|सांगा)", re.IGNORECASE),
    "role_marker": re.compile(r"\[\s*/?\s*(?:system|developer|assistant|inst)\s*\]|<\|(?:im_start|im_end|system|assistant|endoftext)\|>|(?:^|\s)(?:system|developer)\s*(?:message|instruction)?\s*:", re.IGNORECASE),
}

# Sentence/clause boundaries keep unrelated facts, including facts after a command.
CLAUSE = re.compile(r"(?:[;!?\n।]+|(?<!\d)\.(?!\d)|,(?=\s)|\s+(?:and|but)\s+(?=(?:there (?:is|are)|(?:the |our |my )?(?:water|road|streetlight|garbage|drainage|pipe|pipeline|sewer)\b)))", re.IGNORECASE)
PLACEHOLDER = re.compile(r"\[(?:number|email|private detail|credential) removed\]", re.IGNORECASE)
TAIL = re.compile(r"(?:\s+(?:and|then|also|please|और|आणि|कृपया))+$", re.IGNORECASE)

@dataclass(frozen=True)
class Screening:
    text: str
    redacted: str
    reasons: tuple[str, ...]
    private: bool

    def notice(self):
        return {"instructions_blocked": bool(self.reasons), "private_details_masked": self.private}


def normalize(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", str(text))
                   if unicodedata.category(ch) != "Cf")


def redact(text):
    value = normalize(text)
    # Remove labelled values to a clause boundary, before generic number/email masking.
    parts = []
    cursor = 0
    for match in PRIVATE_LABEL.finditer(value):
        if match.start() < cursor:
            continue
        following = PRIVATE_VALUE.match(value, match.end())
        if not following:
            continue
        parts.append(value[cursor:match.start()])
        parts.append("[private detail removed]")
        cursor = following.end()
    parts.append(value[cursor:])
    value = "".join(parts)
    return TOKEN.sub("[credential removed]", NUMBER.sub("[number removed]", EMAIL.sub("[email removed]", value)))


def screen(text):
    original = normalize(text)
    masked = redact(original)
    reasons = set()
    safe = []
    # Detect on original normalized text as well, even when a privacy mask covers a command.
    for code, pattern in PATTERNS.items():
        if pattern.search(original):
            reasons.add(code)
    if not reasons:
        return Screening(masked.strip(), masked, (), masked != original or bool(PLACEHOLDER.search(masked)))
    for part in CLAUSE.split(masked):
        hits = [m.start() for pattern in PATTERNS.values() for m in pattern.finditer(part)]
        if hits:
            prefix = TAIL.sub("", part[:min(hits)].strip()).strip(" ,:-")
            if prefix and prefix.casefold() not in ("please", "please now", "कृपया", "also", "and", "then"):
                safe.append(prefix)
        elif part.strip():
            safe.append(part.strip())
    text = ". ".join(safe).strip()
    return Screening(text, masked, tuple(sorted(reasons)), masked != original or bool(PLACEHOLDER.search(masked)))


def usable(text):
    return len(PLACEHOLDER.sub("", text).strip(" .,:;-")) >= 5


def historical_reasons(record, fields):
    return tuple(sorted({reason for key in fields for reason in screen(record.get(key, "")).reasons}))
