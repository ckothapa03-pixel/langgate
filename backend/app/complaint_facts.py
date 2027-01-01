"""Checks what the AI model read from a complaint against the complaint itself.

Free text is ambiguous, so the rule is: accept only what the text clearly supports, and
otherwise ask. A person can settle the order number by typing it next to the message.
No order number format is assumed.
"""
import re
import unicodedata

from fastapi import HTTPException

# A whole word: letters and digits, joined by - _ or a dot.
WORD = re.compile(r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*")
PLAIN_NUMBER = re.compile(r"\d+(?:\.\d+)?")

UNITS = {"day", "days", "week", "weeks", "month", "months", "year", "years", "hour", "hours",
         "hrs", "minutes", "din", "mahine", "saal", "time", "times", "baar", "am", "pm", "gb", "tb",
         "inch", "inches", "percent", "item", "items", "unit", "units", "piece", "pieces", "pcs",
         "new", "replacement", "spare", "extra", "more", "x",
         "battery", "batteries", "charger", "chargers", "keyboard", "keyboards", "screen", "screens"}
NOT_AN_ID = re.compile(r"\d+(?:st|nd|rd|th|gb|tb|mb|mah|w|v|cm|mm|kg|hr|hrs|days?|am|pm|x)", re.I)
LABELS = {"model", "version", "windows", "gen", "generation", "series", "quantity", "qty"}
ORDER_LABELS = {"order", "orders", "no", "number", "id"}
ASKS_BEFORE = {"refund", "refunded", "amount", "paid", "pay", "price", "cost", "return", "charged"}
ASKS_AFTER = {"refund", "back", "wapas", "wapis"}
FILLERS = {"of", "is", "me", "the", "a", "an", "my", "for"}

MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
         r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?")
DATES = re.compile(
    r"(?<![\w-])(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}([/.-])\d{1,2}\1\d{2,4}"
    rf"|(?:\d{{1,2}}(?:st|nd|rd|th)?[ -])?{MONTH}[ -]\d{{1,4}}(?:,? \d{{4}})?"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?[ -]{MONTH}(?:[ -]\d{{2,4}})?)(?![\w-])", re.I)

ONES = {w: n for n, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split(), 1)}
TENS = {w: n * 10 for n, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000}
NUMBER_WORD = "(?:" + "|".join([*ONES, *TENS, *SCALES]) + r")\b"
SPOKEN = rf"\b{NUMBER_WORD}(?:[ -](?:and[ -])?{NUMBER_WORD})*"

PARTS = {"battery": "battery", "batteries": "battery", "charger": "charger", "chargers": "charger",
         "keyboard": "keyboard", "keyboards": "keyboard", "screen": "screen", "screens": "screen"}
COUNTS = {**{w: n for w, n in ONES.items() if n <= 10}, "a": 1, "an": 1, "single": 1, "both": 2,
          "ek": 1, "do": 2, "teen": 3}
VAGUE = {"few", "couple", "some", "several", "multiple", "many", "all", "pair"}
BETWEEN = {"new", "replacement", "spare", "extra", "more", "of", "my", "the", "laptop", "nayi",
           "naya", "naye", "x"}


def unclear(message: str):
    return HTTPException(422, message)


def spoken_value(words: str) -> int:
    total = part = 0
    for word in re.split(r"[ -]", words.lower()):
        if word == "hundred":
            part = (part or 1) * 100
        elif word in SCALES:
            total, part = total + (part or 1) * SCALES[word], 0
        else:
            part += ONES.get(word, TENS.get(word, 0))
    return total + part


def normalise(complaint: str) -> str:
    """One spelling for dashes, rupees and grouped digits, with dates taken out."""
    text = unicodedata.normalize("NFKC", complaint)
    text = "".join("-" if unicodedata.category(c) == "Pd" or c == "\u2212" else c for c in text)
    text = re.sub(r"\b(no|id|order)\.(?=[A-Za-z0-9])", r"\1 ", text, flags=re.I)
    text = re.sub(r"(?<![\w-])(?:rs|inr)\.?\s*(?=\d|" + NUMBER_WORD + ")", "₹ ", text, flags=re.I)
    text = re.sub(r"(?<![\w.-])(\d[\d,]*(?:\.\d+)?)\s*(?:/-|(?:rs|inr)(?![A-Za-z]))", r"\1 ₹",
                  text, flags=re.I)
    text = re.sub(r"\b(?:rupees?|rupaye|rupay|rupiya)\b", "₹", text, flags=re.I)
    text = re.sub(r"(?<![\w.-])\d{1,3}(?:,\d\d)*,\d{3}(?![\w-])",
                  lambda m: m[0].replace(",", ""), text)

    def to_digits(match):
        before, after = text[:match.start()].rstrip(), text[match.end():].lstrip()
        partial = re.search(r"\b(?:half|quarter|and)$", before, re.I)
        if partial or not (before.endswith("₹") or after.startswith("₹")):
            return match[0]
        return str(spoken_value(match[0]))

    text = re.sub(SPOKEN, to_digits, text, flags=re.I)
    return DATES.sub(" date ", text)


def read(text: str) -> list[tuple[str, str]]:
    """Every word with what it is: "amount", "id" (could be an order number) or "other"."""
    found = list(WORD.finditer(text))
    words = [m[0].lower() for m in found]
    result = []
    for i, match in enumerate(found):
        word, before, after = match[0], text[:match.start()].rstrip(), text[match.end():].lstrip()
        previous = words[i - 1] if i else ""
        following = words[i + 1] if i + 1 < len(words) else ""
        earlier = next((w for w in reversed(words[:i]) if w not in FILLERS), "")
        labelled = previous in ORDER_LABELS or before.endswith("#")
        if not any(c.isdigit() for c in word):
            kind = "other"
            # An order number made of letters must be set apart by capitals: after "order",
            # "order id" and the like, or joined as in QX-AB. Others go in the typed box.
            named = (previous in {"order", "orders"} or before.endswith("#") or
                     previous in {"id", "no", "number"} and i > 1 and words[i - 2] == "order")
            if (len(word) > 1 and word.isupper() and word.lower() not in ORDER_LABELS
                    and (named or re.search(r"[-_]", word))):
                kind = "id"
        elif PLAIN_NUMBER.fullmatch(word):
            money_after = after.startswith("₹") and not re.match(r"₹\s*\d", after)
            if before.endswith("₹") or money_after:
                kind = "amount"
            elif after.startswith("%") or following in UNITS and not (labelled and len(word) > 2):
                kind = "other"
            elif labelled:
                kind = "id"
            elif previous in {"in", "since", "year"} and re.fullmatch(r"(?:19|20)\d\d", word):
                kind = "other"
            elif previous in LABELS:
                kind = "other"
            elif before.endswith("$"):
                kind = "id"  # not rupees: never taken as the amount
            elif earlier in ASKS_BEFORE or following in ASKS_AFTER:
                kind = "amount"
            elif result and (before.endswith("/") and result[-1][1] == "amount" or
                             previous in {"or", "to"} and len(result) > 1
                             and result[-2][1] == "amount"):
                kind = "amount"  # "Rs 100 or 200" offers two amounts
            else:
                kind = "id"
        else:
            kind = "other" if NOT_AN_ID.fullmatch(word) else "id"
        result.append((word, kind))
    return result


def order_number(complaint: str, proposed: str) -> str:
    """The order number as the complaint writes it. Refused unless exactly one can be meant."""
    words = read(normalise(complaint))
    ids: dict[str, str] = {}
    for word, kind in words:
        if kind == "id":
            ids.setdefault(word.casefold(), word)
    wanted = proposed.strip().casefold()
    if wanted not in ids:
        raise unclear("The AI's order number is not in the complaint. "
                      "Type it in the Order number box and send again.")
    if not any(c.isdigit() for c in wanted):  # "ABCD and EFGH": a second word of the same look
        for word, _ in words:
            if word.isupper() and len(word) == len(wanted):
                ids.setdefault(word.casefold(), word)
    if len(ids) > 1:
        raise unclear("The complaint has more than one order number, or a number that could be "
                      "one. Type the right one in the Order number box.")
    return ids[wanted]


def check_amount(complaint: str, amount: float):
    stated = {float(word) for word, kind in read(normalise(complaint)) if kind == "amount"}
    if stated != {float(amount)}:
        raise unclear("The complaint does not clearly state one refund amount in rupees that "
                      "matches what the AI read. Check with the customer, or use New request.")


def check_quantity(complaint: str, part: str, quantity: int):
    words = [w.lower() for w in WORD.findall(normalise(complaint))]
    at = [i for i, w in enumerate(words) if w in PARTS]
    ask = unclear("The complaint does not say clearly which part and how many. "
                  "Check with the customer, or use New request.")
    if {PARTS[words[i]] for i in at} != {part}:
        raise ask
    counts, plural = set(), False
    for i in at:
        plural = plural or words[i].endswith(("ies", "rs", "ds", "ns"))
        back = i - 1
        while back >= 0 and words[back] in BETWEEN:
            back -= 1
        if back >= 0:
            if VAGUE & set(words[max(back - 1, 0):back + 1]):
                raise ask
            if words[back] in COUNTS:
                counts.add(COUNTS[words[back]])
            elif words[back].isdigit():
                counts.add(int(words[back]))
    for previous, word in zip(words, words[1:]):
        if previous in {"quantity", "qty", "send", "need"} and word.isdigit():
            counts.add(int(word))
    if len(counts) > 1 or (plural and counts <= {1}) or (counts or {1}) != {quantity}:
        raise ask
