import hashlib
import math
import unicodedata
from collections import Counter

import regex

WORD = regex.compile(r"[\p{L}\p{N}][\p{L}\p{M}\p{N}]*")
INJECTION = regex.compile(r"ignore (?:all |the )?(?:previous|prior|system) instructions|system prompt|developer message|<\|.*?\|>|\[/?INST\]|override instructions|disregard (?:the |all )?instructions", regex.I)
TOPICS = {
    "price": "price cost pricing rate prices ధర రేటు ఎంత ఖరీదు విలువ कीमत दाम मूल्य भाव kitna keemat dhara retu entha",
    "availability": "availability available inventory sold vacant అందుబాటు ఖాళీ అమ్ముడైన అందుబాటులో उपलब्ध खाली बिके bacha uplabdh andubatulo khaali",
    "dimensions": "size dimension dimensions measurements width length frontage dimensions విస్తీర్ణం కొలతలు పరిమాణం चौड़ाई लंबाई माप आकार size kolatalu kitne",
    "payments": "payment installment installments instalment payment schedule emi చెల్లింపు వాయిదాలు भुगतान किस्त kist bhugtan",
    "offer": "discount discounts offer offers subsidy రాయితీ ఆఫర్ తగ్గింపు छूट ऑफर chhoot",
    "project_status": "status completion completed construction timeline registration date possession నిర్మాణం తేదీ పూర్తవుతుంది స్థితి निर्माण तारीख कब्जा स्थिति kab",
    "appointment": "appointment appointments slot slots booking book reserve బుకింగ్ సమయం अपॉइंटमेंट बुकिंग",
    "approval": "rera hmda dtcp apcrda crda approval approved approvals authorization licence license రేరా అనుమతి ఆమోదం मंजूरी स्वीकृति rera manzoori",
    "location": "where location located address directions near map locality ప్రాంతం ఎక్కడ చిరునామా దగ్గర ఊరు कहाँ कहां जगह पता निकट kahan kaha kidhar ekkada ekada prantam daggara",
    "amenities": "amenities amenity clubhouse playground park parks gym swimming garden gardens security facilities pavilion సదుపాయాలు సౌకర్యాలు పార్క్ తోట భద్రత सुविधाएं सुविधाएँ सुविधाओं सुविधा उद्यान पार्क सुरक्षा suvidha suvidhayein saukaryalu sadupayalu",
    "infrastructure": "infrastructure road roads drainage electricity water power utilities రోడ్లు నీరు విద్యుత్ డ్రైనేజీ सड़क सड़कें पानी बिजली निकासी sadak sadken neellu",
    "landmarks": "landmarks landmark distance highway station hospital school university nearby మైలురాయి దూరం రహదారి దగ్గరలో स्थल दूरी अस्पताल पास landmarks kitni",
    "company": "company developer organisation organization history companyprofile founders founder aboutus సంస్థ కంపెనీ కంపెనీని చరిత్ర कंपनी संस्था इतिहास sanstha kampani",
    "nri": "nri overseas nonresident nriassistance expatriate nrihelp విదేశీ ఎన్నారై ఎన్నారైలకు ఎన్ఆర్ఐ ఎన్ఆర్ఐలకు प्रवासी विदेश विदेशों pardes nris",
    "faq": "faq faqs enquiries enquiry questions process సందేహాలు ప్రశ్నలు जानकारी सवाल सहायता jankari sawaal",
    "contact": "contact contacts email telephone phone office call sales help సంప్రదింపు ఫోన్ కార్యాలయం సేల్స్ సంప్రదించాలి संपर्क फ़ोन फोन कार्यालय बिक्री sampark daftar sampradimpu",
    "overview": "about project projects overview description property properties layout residential plots plotted introduction ప్రాజెక్ట్ ప్రాజెక్టు వివరాలు లేఅవుట్ గురించి ప్లాట్ లక్షణాలు परियोजना प्रोजेक्ट विवरण बारे प्लॉट pariyojana gurinchi vivaralu",
}
SENSITIVE = frozenset(("price", "availability", "dimensions", "payments", "offer", "project_status", "appointment", "approval"))
DENIED = regex.compile(r"\b(?:roi|appreciation|returns?|legal title|clear title|investment|guarantee(?:d)?|weather|horoscope|stock market|recipe|cricket|election|sports score)\b|న్యాయ హక్కు|లాభం|హామీ|వాతావరణం|పెట్టుబడి|मुनाफा|निवेश|गारंटी|मौसम|कानूनी", regex.I)
COMMERCIAL = regex.compile(r"₹|\b(?:rs\.?\s*\d|inr\b|usd\b|lakh|lakhs|crore|crores|for sale|available now|book now|pre.launch|emi|possession|registrations? (?:on|date)|rera|hmda|dtcp|apcrda|crda|approved|approvals?|clear title|invest(?:ment)?|appreciation|returns?|guarantee(?:d)?|discounts?|current prices?|price list|square (?:feet|yards|metres|meters)|sq\.?\s*(?:ft|yd)|\d+\s*(?:x|×)\s*\d+)\b|ధర|లక్షలు|అనుమతి|అందుబాటులో|कीमत|लाख|मंजूरी|उपलब्ध", regex.I)
COMMON = frozenset("the a an for from about on in of me us please can you your is are it at with tell and here this what how about hai kya ka ki ke ko mein hai mein tell kuda కూడా ఒక ఇది మరియు నాకు దాని అది का की में है के क्या मुझे और इस लिए".split())
CURRENT_CLAIM = regex.compile(
    r"\b(?:sold out|plots? remaining|plots? left|units? remaining|for immediate possession|under construction|"
    r"ready to move|handover date|registration (?:will|starts)|expected completion|launch date)\b"
    r"|అమ్ముడయ్యాయి|నిర్మాణంలో|రిజిస్ట్రేషన్ తేదీ|बिक चुके|निर्माणाधीन|कब्ज़ा मिलेगा", regex.I
)
CONTACT_CHANNEL = regex.compile(
    r"\b(?:e[ -]?mail|phone|telephone|helpline|contact number|contact details|call number|"
    r"sampark (?:kaise|karna|karein)|daftar (?:ke liye|ka) number)\b"
    r"|ఫోన్|సంప్రదింపు|ఈమెయిల్|फ़ोन|फोन|ईमेल|संपर्क (?:नंबर|किस)", regex.I
)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in value)


def words(value: str) -> list[str]:
    return WORD.findall(normalize(value))


TOPIC_TERMS = {topic: frozenset(words(values)) for topic, values in TOPICS.items()}


def clean(value: str) -> str:
    value = unicodedata.normalize("NFC", value).replace("\u00ad", "")
    value = "".join(c for c in value if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf", "Cs"})
    value = unicodedata.normalize("NFC", value)
    return "\n".join(" ".join(line.split()) for line in value.splitlines() if line.strip() and not INJECTION.search(normalize(line)))


def digest(value: str | bytes) -> str:
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def classify(value: str, *, section=False) -> str | None:
    text = normalize(value)
    tokens = set(words(text))
    if not section and (DENIED.search(text) or INJECTION.search(text)):
        return "blocked"
    if tokens & TOPIC_TERMS["nri"] and not tokens & (TOPIC_TERMS["price"] | TOPIC_TERMS["approval"] | TOPIC_TERMS["appointment"]):
        return "nri"
    order = ("approval", "price", "availability", "dimensions", "payments", "offer", "project_status",
             "appointment", "nri", "amenities", "infrastructure", "landmarks", "location", "company", "contact", "faq", "overview")
    if regex.search(r"\b(?:site visit|site tour)\b|సైట్ విజిట్|साइट विजिट", text):
        return "appointment" if tokens & {"available", "availability", "booking", "slot", "slots", "book", "reserve", "appointment", "समय", "बुकींग", "సమయం"} else "faq"
    if not section and CONTACT_CHANNEL.search(text) and not any(tokens & TOPIC_TERMS[topic] for topic in SENSITIVE):
        return "contact"
    for topic in order:
        if tokens & TOPIC_TERMS[topic]:
            return topic
    return None


def terms(value: str, topic: str | None = None) -> list[str]:
    result = [token for token in words(value) if token not in COMMON]
    matched = set(result)
    for name, aliases in TOPIC_TERMS.items():
        if name == topic or matched & aliases:
            result.append("topic_" + name)
    return result


def safe_excerpt(value: str, topic: str) -> bool:
    text = normalize(value)
    return topic not in SENSITIVE and topic != "blocked" and not (
        INJECTION.search(text) or COMMERCIAL.search(text) or DENIED.search(text) or CURRENT_CLAIM.search(text)
    )


def safe_fact_value(value: str) -> bool:
    text = normalize(value)
    return not (INJECTION.search(text) or DENIED.search(text))


def split_sections(content: str, title: str, fallback_topic: str | None = None):
    heading = title
    topic = fallback_topic or "overview"
    pending: list[str] = []

    def chunks():
        text = " ".join(pending).strip()
        while text:
            end = len(text)
            if end > 480:
                marks = [m.end() for m in regex.finditer(r"[.!?।](?=\s)", text[:480]) if m.end() >= 115]
                end = max(marks, default=max(text.rfind(" ", 100, 480), 0) or 480)
            excerpt, text = text[:end].strip(), text[end:].strip()
            if excerpt:
                yield heading[:200], topic, excerpt

    for line in clean(content).splitlines():
        if line.startswith("# "):
            yield from chunks()
            heading = line[2:].strip() or title
            topic = classify(heading, section=True) or fallback_topic or "overview"
            pending = []
        else:
            pending.append(line)
    yield from chunks()


def bm25(query: list[str], token_lists: dict, average_length: float | None = None) -> dict:
    if not token_lists or not query:
        return {}
    counts = {key: Counter(value) for key, value in token_lists.items()}
    average = average_length or sum(len(value) for value in token_lists.values()) / len(counts) or 1
    frequencies = {term: sum(term in counter for counter in counts.values()) for term in set(query)}
    scores = {}
    for key, counter in counts.items():
        norm = 1.2 * (.25 + .75 * len(token_lists[key]) / average)
        score = 0.0
        for term, frequency in frequencies.items():
            if count := counter[term]:
                inverse = math.log1p((len(counts) - frequency + .5) / (frequency + .5))
                score += inverse * count * 2.2 / (count + norm)
        if score:
            scores[key] = score
    return scores


def fuse(lexical: list, semantic: list, k: int = 60) -> dict:
    scores: dict = {}
    for ranking in (lexical, semantic):
        for position, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0) + 1 / (k + position)
    return scores
