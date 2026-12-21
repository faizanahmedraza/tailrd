"""Decide what an employer's email says: received, interview, offer or rejection (DE and EN).

Plain rules, no AI: the email text never leaves this computer, and every decision names the
phrase it rests on so the user can check it.
"""

from __future__ import annotations

import re

from tailrd.mail.models import Classification, MailKind, MailMessage

_UMLAUTS = {"ä": "(?:ä|ae)", "ö": "(?:ö|oe)", "ü": "(?:ü|ue)", "ß": "(?:ß|ss)"}


def _rx(pattern: str) -> re.Pattern[str]:
    """Compile a phrase; umlauts also match their ae/oe/ue/ss spelling."""
    for char, alt in _UMLAUTS.items():
        pattern = pattern.replace(char, alt)
    return re.compile(pattern, re.IGNORECASE)


# Words that only name an offer. Hiring-process overviews in receipts use them about the future
# ("details will be set out in your offer letter"), so they count only in a sentence that is
# not about what will, may or would happen.
_MENTION_JOB_OFFER = _rx(r"\b(?:job|employment|formal|written) offer\b")
_MENTION_OFFER_LETTER = _rx(r"\boffer (?:letter|of employment)\b")
_MENTION_EXTEND = _rx(r"\bextend (?:an|the|you an?) offer\b")
_MENTION_CONTRACT = _rx(r"\barbeitsvertrag\b")
_MENTION_ZUSAGE = _rx(r"\bzusage\b")
_MENTIONS = {
    _MENTION_JOB_OFFER,
    _MENTION_OFFER_LETTER,
    _MENTION_EXTEND,
    _MENTION_CONTRACT,
    _MENTION_ZUSAGE,
}
_HEDGE = _rx(
    # "we would like to extend an offer" is a real offer
    r"\b(?:will|would(?! (?:like|love)\b)|may|might|could|can|typically|usually|normally|eventually|any|"
    r"wird|werden|würden?|kann|können|könnte|gegebenenfalls|ggf|in der regel)\b"
)

# (pattern, weight): a kind needs a total weight of 2, so one strong phrase is enough and weak
# hints only count together. Patterns in _SUBJECT_RULES count only in the subject line.
_RULES: dict[MailKind, list[tuple[re.Pattern[str], int]]] = {
    "rejection": [
        (
            _rx(
                r"\b(?:unfortunately|regrettably)\b.{0,90}\b"
                r"(?:we\s+(?:are\s+not|aren't|cannot|can't|will\s+not|won't|have\s+not|haven't|"
                r"could\s+not|couldn't|were\s+not|weren't|do\s+not|don't)\s+"
                r"(?:be\s+)?(?:able\s+to\s+|in\s+a\s+position\s+to\s+|going\s+to\s+)?"
                r"(?:move|moving|moved|proceed|proceeding|proceeded|progress|progressing|progressed|"
                r"advance|advancing|advanced|continue|continuing|continued|invite|inviting|invited|"
                r"offer|offering|offered|select|selecting|selected|consider|considering|considered|"
                r"pursue|pursuing|pursued|shortlist|shortlisting|shortlisted|take\s+your)|"
                r"not\s+(?:be\s+)?(?:moving|proceeding|progressing|advancing|continuing|"
                r"inviting|offering|selecting|pursuing|shortlisting))\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bnot (?:to |be |currently )?(?:move|moving|proceed|proceeding|progress|"
                r"progressing|advance|advancing|continue|continuing|go|going) "
                r"(?:forward|further|ahead|to the next|with your)"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:won't|will not|cannot|can't|unable|not (?:be )?(?:able|in a position)) "
                r"(?:be )?(?:to )?(?:offer|consider|progress|proceed|move|advance|continue|"
                r"invite|take your application|offering|considering|progressing|proceeding|"
                r"moving|advancing|continuing|inviting)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:move|moving|go|going|proceed|proceeding|advance|advancing|continue|"
                # "continue the selection process with other candidates"
                r"continuing) (?:forward |ahead )?(?:(?:the|our|this) [\w-]+ (?:[\w-]+ )?)?"
                r"with (?:other|another|different) "
                r"(?:candidates?|applicants?)"
            ),
            2,
        ),
        (
            # "move forward with candidates whose experience more closely matches": the comparison
            # is needed, since receipts also say "we move forward with candidates who qualify"
            _rx(
                r"\b(?:move|moving|go|going|proceed|proceeding|advance|advancing|continue|"
                r"continuing) (?:forward |ahead )?with (?:the |those |some )?"
                r"(?:candidates|applicants) (?:whose|who|that)\b[^.!?\n]{0,60}"
                r"\b(?:more|better|closer|closely|stronger)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bentschieden\b[^.!?\n]{0,40}\bmit (?:kandidat|bewerber|bewerbenden|personen)"
                r"[^.!?\n]{0,60}\b(?:deren|die)\b[^.!?\n]{0,60}"
                r"\b(?:besser|mehr|eher|näher|genauer|stärker)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:decided|chosen) to (?:pursue|move forward with|proceed with|go with|focus on) "
                r"(?:other|another)"
            ),
            2,
        ),
        (
            _rx(
                r"\bdecided not to (?:proceed|move|progress|continue|advance|invite|pursue|offer)\b"
            ),
            2,
        ),
        (_rx(r"\b(?:have|has|were|was) not been (?:selected|successful|shortlisted|chosen)\b"), 2),
        (_rx(r"\bwe regret to inform\b"), 2),
        (_rx(r"\b(?:position|role|vacancy) has (?:now |already )?been filled\b"), 2),
        (
            _rx(
                r"\b(?:wish you|wishing you) (?:all the best|every success|the best of luck|"
                r"much success) (?:in|with|for) your (?:job search|future|career|endeavou?rs)\b"
            ),
            1,
        ),
        (_rx(r"\b(?:not|isn't|aren't) (?:the right|a) (?:fit|match) (?:for|at this time)\b"), 2),
        (
            _rx(
                r"\b(?:more closely|better) (?:match(?:ed|es)?|align(?:ed|s)?) (?:with )?"
                r"(?:the|our) (?:specific |current )?(?:requirements|role|position|needs)\b"
            ),
            1,
        ),
        (
            _rx(
                r"\bnot (?:to )?(?:take|taking|move|moving|progress|progressing|advance|advancing) "
                r"your (?:application|candidacy|profile) (?:further|forward|ahead|to the next)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:application|candidacy|profile|you) (?:was|were|is|are) (?:unfortunately )?"
                r"not (?:selected|successful|shortlisted|chosen)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bno longer (?:be )?(?:being )?(?:consider(?:ing|ed)|under consideration|"
                r"(?:hiring|recruiting) for)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:decided|chosen) to (?:go|move|proceed|continue) (?:forward |ahead )?with "
                r"(?:someone else|an?(?:other)? (?:[\w-]+ )?(?:candidate|applicant))\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:moved|gone|went|proceeded) (?:forward |ahead )?with "
                r"(?:other|another|different|a different) (?:candidates?|applicants?)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bhave (?:now |already |since |recently )?filled (?:this|the) "
                r"(?:position|role|vacancy)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:position|role|vacancy) (?:has been|is now) (?:closed|cancell?ed|"
                r"put on hold)\b|\b(?:position|role|vacancy) is no longer (?:available|open)\b"
            ),
            2,
        ),
        (_rx(r"\bunsuccessful\b"), 1),
        (_rx(r"\bunfortunately\b"), 1),
        (_rx(r"\bkeep your (?:profile|cv|resume|application) on file\b|\btalent pool\b"), 1),
        (_rx(r"\babsage\b"), 1),  # also in receipts: "you will get a Zu- oder Absage"
        (
            _rx(
                r"\bleider\b.{0,80}\b(?:"
                r"nicht (?:weiter|berücksichtigen|einladen|verfolgen|überzeugen|"
                r"in betracht|in die engere|für (?:sie|dich|die nächste)|zu einem|zum)|"
                r"(?<!noch )keine (?:positive|positiven|gute|guten|zusage|einladung|möglichkeit|berücksichtigung)|"
                r"absage|anderweitig|anders entschieden)\b"
            ),
            2,
        ),
        (_rx(r"\bmüssen (?:wir )?(?:ihnen|dir) leider (?:mitteilen|absagen|eine absage)\b"), 2),
        (_rx(r"\bleider (?:müssen|haben|können|konnten|mussten) wir\b"), 1),
        (
            _rx(r"\bkeine (?:positive|positiven|gute|guten) (?:rückmeldung|nachricht|nachrichten)"),
            2,
        ),
        (_rx(r"\b(?:uns )?(?:leider )?anders entschieden"), 2),
        (_rx(r"\b(?:nicht|keine?) (?:weiter |länger )?(?:berücksichtigen|berücksichtigt)"), 1),
        (_rx(r"\bfür (?:einen |eine )?(?:anderen?|andere) (?:kandidat|bewerber|bewerbung)"), 2),
        (_rx(r"\bnicht in die (?:engere (?:wahl|auswahl)|(?:nächste|finale) (?:runde|phase))"), 2),
        (
            # Not receipts: "Ihre Bewerbung kann ohne Lebenslauf nicht berücksichtigt werden"
            _rx(
                r"\b(?:ihre|deine) bewerbung\b(?:(?!\b(?:ohne|per|erst|unvollst))[^.!?]){0,60}"
                r"\bnicht\b(?:(?!\b(?:ohne|per|sonst)\b)[^.!?]){0,40}\b(?:berücksichtigen|berücksichtigt|"
                r"weiter ?zu ?verfolgen|weiter ?verfolgen|fortzuführen)\b"
            ),
            2,
        ),
        (
            _rx(
                r"prozess\b[^.!?]{0,30}\bnicht\b[^.!?]{0,30}"
                r"\b(?:fort|weiter)(?:zu)?(?:setzen|führen)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:ihnen|dir)\b(?:(?!\bnoch\b)[^.!?]){0,30}\bkeine zusage "
                r"(?:geben|erteilen|machen)\b"
            ),
            2,
        ),
        (_rx(r"\bmüssen (?:wir )?(?:ihnen|dir)\b[^.!?]{0,30}\babsagen\b"), 2),
        (_rx(r"\bgegen (?:dich|(?:ihre|deine) bewerbung) entschieden\b"), 2),
        (
            _rx(
                r"\b(?:ihnen|dir) (?:leider )?(?:die|diese) (?:stelle|position) "
                r"(?:leider |derzeit |aktuell )?nicht anbieten\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:ihr|dein) profil (?:passt|entspricht) (?:leider |derzeit |aktuell )?nicht\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:stelle|position|vakanz)\b[^.!?]{0,40}"
                r"\b(?:intern|inzwischen|mittlerweile|anderweitig) besetzt\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bfür (?:ihren|deinen) weiteren\b[^.!?]{0,50}\bweg wünschen wir (?:ihnen|dir)\b"
                r"[^.!?]{0,20}\b(?:alles gute|viel erfolg)\b"
            ),
            1,
        ),
        (
            _rx(
                r"\b(?:stelle|position|vakanz) (?:wurde |ist )?"
                r"(?:bereits |inzwischen |anderweitig )+besetzt"
            ),
            2,
        ),
        (_rx(r"\bnicht weiter (?:verfolgen|berücksichtigen|in betracht)"), 2),
        (_rx(r"\b(?:gegen sie|nicht für sie) entschieden"), 2),
        (
            _rx(
                r"\b(?:nicht|keine?) (?:zu einem |zum )?"
                r"(?:vorstellungs|bewerbungs|kennenlern)gespräch einladen\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bwünschen (?:ihnen|dir) (?:für (?:ihren|deinen) weiteren |"
                r"auf (?:ihrem|deinem) weiteren )?(?:berufsweg|weg|zukunft) "
                r"(?:alles gute|viel erfolg)\b"
            ),
            1,
        ),
    ],
    "offer": [
        (_rx(r"\bpleased to offer you\b"), 2),
        (_rx(r"\boffer you (?:the|a|this) (?:position|role|job)\b"), 2),
        (_MENTION_JOB_OFFER, 2),
        (_MENTION_OFFER_LETTER, 2),
        (_MENTION_EXTEND, 2),
        (_rx(r"\b(?:would|we'?d) (?:like|love) to offer you\b"), 2),
        (_rx(r"\bvertragsangebot\b"), 2),
        (_MENTION_CONTRACT, 1),
        (_MENTION_ZUSAGE, 1),
        (
            _rx(
                r"\b(?:freuen uns|möchten|würden)\b.{0,80}\b(?:ihnen|dir)\b.{0,60}\b(?:anbieten|angebot)\b"
            ),
            2,
        ),
    ],
    "interview": [
        (
            _rx(
                r"\binvit(?:e|ing) you (?:to|for) (?:an? |the |our )?"
                r"(?:first |second |final |next |short )?"
                r"(?:interview|call|conversation|chat|meeting|assessment)"
            ),
            2,
        ),
        (_rx(r"\binterview (?:invitation|invite|request)\b"), 2),
        (
            _rx(
                r"\b(?:schedule|book|arrange|set up) (?:an? |your |the |our )?"
                r"(?:first |second |final |short )?"
                r"(?:interview|call|video call|meeting|slot)"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:complete|take|invited to|sent you) (?:an? |the |our |your )?"
                r"(?:coding|technical|online) (?:challenge|assessment|test|task)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:phone|video|technical|first|second|final|hr)[- ](?:interview|screen(?:ing)?)\b"
            ),
            1,
        ),
        (_rx(r"\b(?:your availability|pick a time|select a time|when are you available)\b"), 1),
        (_rx(r"\b(?:like|love) to get to know you\b"), 1),
        (_rx(r"\bcalendly\.com|\bgoodtime\.io|\bcal\.com/"), 1),
        (
            _rx(
                r"\beinladung zu[mr]? (?:einem |einer )?(?:persönlichen |ersten |zweiten )?"
                r"(?:vorstellungs|bewerbungs|kennenlern|telefon|video)?(?:gespräch|interview|termin)"
            ),
            2,
        ),
        (_rx(r"\b(?:sie|dich) (?:gerne |gern )?(?:persönlich )?(?:kennenlernen|einladen)"), 2),
        (_rx(r"\b(?:vorstellungs|bewerbungs|kennenlern)gespräch"), 1),
        (_rx(r"\b(?:telefon|video)-?(?:interview|gespräch)"), 1),
        (_rx(r"\b(?:terminvorschl|wann passt es|termin vereinbaren)"), 1),
    ],
    "receipt": [
        (
            _rx(
                r"\b(?:received|receipt of|got) your (?:application|resume|cv|submission|documents)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bthank(?:s| you)(?: so much| very much)? for (?:applying|your application|"
                r"submitting your application|"
                r"your interest in (?:joining|working|the |our ))"
            ),
            2,
        ),
        (
            _rx(
                r"\byour application\b.{0,80}\b(?:(?:has been |was |is )?"
                r"(?:received|submitted|sent|forwarded|delivered|complete|confirmed)|"
                r"is in(?=\s*[.!]|$))\b"
            ),
            2,
        ),
        (_rx(r"\bapplication (?:received|confirmed|confirmation|submitted|sent)\b"), 2),
        (_rx(r"\byou(?:'ve| have)? applied (?:to|for|at)\b"), 2),
        (_rx(r"\bconfirm(?:ing)? receipt of your\b"), 2),
        (
            _rx(
                r"\b(?:(?:we(?:'ll| will)|will) (?:carefully )?review|"
                r"(?:are|is) (?:now |currently |carefully )?reviewing) "
                r"(?:your )?(?:applications?|profile|cv|resume|submission|documents)\b"
            ),
            2,
        ),
        (_rx(r"\bsuccessfully (?:applied|submitted)\b"), 2),
        (_rx(r"\b(?:eingangsbestätigung|bewerbungsbestätigung)\b"), 2),
        (_rx(r"\bexcited about your application\b"), 2),
        (
            _rx(
                r"\b(?:vielen |herzlichen )?danke? für (?:ihre|deine|die einreichung "
                r"(?:ihrer|deiner)|die übermittlung (?:ihrer|deiner)) bewerbung"
            ),
            2,
        ),
        (_rx(r"\beingang (?:ihrer|deiner) bewerbung\b"), 2),
        (
            _rx(
                r"\b(?:werden|wollen) (?:ihre|deine) bewerbung (?:jetzt |nun )?"
                r"(?:ausführlich |sorgfältig |gründlich |genau )?(?:prüfen|sichten)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\bbewerbung\b.{0,80}\b(?:eingegangen|angekommen|erhalten|"
                r"weitergeleitet|übermittelt|bestätigt|eingereicht)\b"
            ),
            2,
        ),
        (
            _rx(
                r"\b(?:ihre|deine) (?:unterlagen|bewerbungsunterlagen)\b.{0,60}\b"
                r"(?:erhalten|eingegangen|angekommen)\b"
            ),
            2,
        ),
        (_rx(r"\bwir prüfen (?:ihre|deine) bewerbung\b"), 2),
    ],
}

_SUBJECT_RULES: dict[MailKind, list[tuple[re.Pattern[str], int]]] = {
    "rejection": [(_rx(r"\babsage\b"), 1)],
    "offer": [(_rx(r"\bzusage\b"), 1), (_rx(r"\boffer\b"), 1)],
    "interview": [(_rx(r"\b(?:interview|einladung)\b"), 1)],
}

# Negation in the same clause blocks positive hits (e.g. "unable to invite you to an interview").
_CLAUSE_NEGATION = _rx(
    r"\b(?:not|no|never|unable|cannot|can't|won't|wouldn't|don't|didn't|without|"
    r"nicht|keine?[nrm]?|ohne)\b"
)
# Conditional sentences in receipts ("If shortlisted, we will invite you to an interview").
# Also after a heading on the same line ("Offer Stage - If successful, we will extend an offer").
_CONDITIONAL_START = _rx(
    r"(?:^|\s[-–—]\s|:\s)\s*(?:if|should|falls|sofern|sobald|bei\s+(?:eignung|positiver))\b"
)
# ...and trailing ones ("will be in touch to arrange an interview if your application aligns").
_CONDITIONAL_AFTER = _rx(
    r"^[^.!?\n]{0,60}?\b(?:if|should|falls|sofern|wenn)\s+(?:"
    r"your\s+(?:application|profile|experience|skills|background|qualifications|cv|resume)|"
    r"you(?:'re|\s+are)?\s+(?:shortlisted|selected|successful)|"
    r"(?:ihre|deine)\s+(?:bewerbung|qualifikation|unterlagen|erfahrung|profil))\b"
)
# "We will write to you if you have not been selected" is a receipt, not a rejection.
_REJECTION_CONDITION = _rx(
    r"\b(?:if|in case|once|until|unless|when|falls|sofern|sobald|wenn|sollten?)\b"
)
# "If you have not heard from us after 2 weeks, ... not be able to move forward": what silence
# would mean, wherever in the sentence it stands.
_IF_SILENT = _rx(
    r"\b(?:if|should|falls|sofern|wenn|sollten?)\b[^.!?\n]{0,60}"
    r"(?:\b(?:not|no|nothing|nichts?|keine)\b|n['\u2019]t\b)[^.!?\n]{0,60}"
    r"\b(?:hear|heard|receive|received|contacted|response|reply|hören|gehört|erhalten|"
    r"rückmeldung|antwort|melden|gemeldet)\b"
)
_CLAUSE_BREAK = re.compile(r"[.!?\n;,]")
_SENTENCE_BREAK = re.compile(r"[.!?\n]")

# Future-tense review promises appear in application receipts, not rejections.
_ACTIVE_REVIEW = _rx(
    r"\b(?:will\s+(?:carefully\s+)?review\s+your\s+application|"
    r"(?:are|is)\s+(?:currently\s+)?reviewing\s+your\s+application|"
    r"(?:will\s+)?(?:be\s+in\s+touch|reach\s+out|contact\s+you)\s+if\b|"
    r"(?:werden|prüfen)\s+(?:ihre|deine)\s+bewerbung\s+(?:sorgfältig\s+)?(?:prüfen|sichten)|"
    r"melden\s+uns\s+(?:so\s+bald|sobald|in\s+kürze|bei\s+(?:ihnen|dir)))\b"
)

# A decision is taken in this order: a rejection that also says "interview" ("after your
# interview, we decided...") is still a rejection; "thank you for applying" opens most rejections.
PRIORITY: tuple[MailKind, ...] = ("rejection", "offer", "interview", "receipt")
THRESHOLD = 2

# Bulk mail: job alerts and newsletters mention companies and "apply" without being a reply.
_BULK = _rx(
    r"\b(?:job alerts?|jobalarm|jobs? for you|recommended jobs|jobempfehlungen|"
    r"new jobs? (?:matching|for)|other jobs? you may be interested in|"
    r"passende jobs|stellenangebote für sie|newsletter)\b"
)
_BULK_SENDER = re.compile(r"^(?:job[-_]?alerts?|jobalarm)(?:[-_.+]|$)", re.IGNORECASE)

# Appended job-recommendation footers in real LinkedIn / Indeed / JOIN / StepStone replies.
# Stripped before classification and company matching so suggested jobs never hijack a reply.
_REC_FOOTER = _rx(
    r"(?:^|\n|\s{2,}|(?<=[.!?])\s+)(?:"
    r"top jobs? looking for your skills|"
    r"jobs? you may be interested in|"
    r"jobs? recommended for you|"
    r"recommended jobs?(?: for you)?|"
    r"more jobs? for you|"
    r"similar jobs?(?: for you)?|"
    r"other jobs? you might like|"
    r"jobs? (?:based on|matching) your|"
    r"top-?jobs? für ihre fähigkeiten|"
    r"passende jobs?|"
    r"ähnliche jobs?|"
    r"weitere jobs? für sie|"
    r"jobempfehlungen"
    r")\b"
)


def is_bulk_sender(address: str) -> bool:
    """True for dedicated job-alert senders (e.g. jobalerts-noreply@linkedin.com)."""
    local = address.strip().partition("@")[0]
    return bool(local and _BULK_SENDER.match(local))


def strip_job_recommendations(body: str) -> str:
    """Drop appended 'Top jobs looking for your skills' / 'Recommended jobs' footers."""
    match = _REC_FOOTER.search(body)
    if match is not None and match.start() >= 40:
        return body[: match.start()].rstrip()
    return body


def _text(message: MailMessage) -> tuple[str, str]:
    subject = re.sub(r"\s+", " ", message.subject).strip()
    body = re.sub(r"\s+", " ", strip_job_recommendations(message.body)).strip()
    return subject, body


def _is_blocked_positive(text: str, start: int, end: int) -> bool:
    """True when a positive match (interview/offer) sits inside a negated or conditional clause."""
    if _CONDITIONAL_AFTER.search(text[end:]):
        return True
    window_start = max(0, start - 90)
    prefix = text[window_start:start]
    clause = _CLAUSE_BREAK.split(prefix)[-1]
    if _CLAUSE_NEGATION.search(clause):
        return True
    sentence = _SENTENCE_BREAK.split(prefix)[-1]
    return bool(_CONDITIONAL_START.search(sentence))


def _is_possible_rejection(text: str, start: int, end: int) -> bool:
    """True when a match only says what happens in case of a rejection, or what silence means."""
    before = _SENTENCE_BREAK.split(text[:start])[-1]
    after = _SENTENCE_BREAK.split(text[end:], maxsplit=1)[0]
    if _IF_SILENT.search(before + text[start:end] + after):
        return True
    clause = _CLAUSE_BREAK.split(text[max(0, start - 90) : start])[-1]
    return bool(_REJECTION_CONDITION.search(clause))


def _is_hedged(text: str, start: int) -> bool:
    """True when the sentence leading up to a match talks about the future or a possibility."""
    sentence = _SENTENCE_BREAK.split(text[max(0, start - 160) : start])[-1]
    return bool(_HEDGE.search(sentence))


def _first_valid_hit(pattern: re.Pattern[str], text: str, kind: MailKind) -> str | None:
    hedge_check = pattern in _MENTIONS
    for hit in pattern.finditer(text):
        if kind in ("interview", "offer") and _is_blocked_positive(text, hit.start(), hit.end()):
            continue
        if kind == "rejection" and _is_possible_rejection(text, hit.start(), hit.end()):
            continue
        if hedge_check and _is_hedged(text, hit.start()):
            continue
        return hit.group(0)
    return None


def classify(message: MailMessage) -> Classification | None:
    """The kind of reply this email is, with the deciding phrase, or None when it is none."""
    if is_bulk_sender(message.sender_address):
        return None
    subject, body = _text(message)
    # Only check the subject for bulk alerts/newsletters: real Indeed/JOIN/LinkedIn confirmation
    # emails often put "Recommended jobs", "Job alerts", or "Newsletter" links in their footer.
    if _BULK.search(subject):
        return None
    full = f"{subject}\n{body}"
    found: dict[MailKind, tuple[int, str]] = {}
    for kind, rules in _RULES.items():
        checks = [(p, w, full) for p, w in rules]
        checks += [(p, w, subject) for p, w in _SUBJECT_RULES.get(kind, [])]
        score, best, evidence = 0, 0, ""
        for pattern, weight, text in checks:
            matched = _first_valid_hit(pattern, text, kind)
            if matched is not None:
                score += weight
                if weight > best:
                    best, evidence = weight, matched
        if score >= THRESHOLD:
            found[kind] = (best, evidence)
    # Weak rejection hints (e.g. "unfortunately, due to high volume..." + "wish you all the best")
    # must not override a receipt that explicitly says the team will review the application.
    if (
        "rejection" in found
        and "receipt" in found
        and found["rejection"][0] < THRESHOLD
        and _ACTIVE_REVIEW.search(body)
    ):
        del found["rejection"]
    for kind in PRIORITY:
        if kind in found:
            return Classification(kind=kind, evidence=found[kind][1][:120])
    return None
