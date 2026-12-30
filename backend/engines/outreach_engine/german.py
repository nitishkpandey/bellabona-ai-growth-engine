"""Read plain German statements with fixed rules: refusal, a clear yes, numbers and times."""

import datetime as dt
import re

from .headcount import Places, people_on_site, without_years
from .named_time import NamedTime, Parts, next_date, next_days, settle

# "Rufen Sie mich nicht vor zehn an" names a time and is no refusal.
_DAY = r"(?:(?:mon|diens|donners|frei|sams|sonn)tag|mittwoch)"
_HOUR = (
    r"(?:\d+|halb|viertel|eins?|zwei|drei|vier|fünf|sechs|sieben|acht|neun|\w*zehn|elf|zwölf"
    r"|dem mittag\w*|der mittagspause)"
)
_A_TIME = (  # Not "ab heute", which means from now on.
    rf"(?<!\bab )(?<!\bvon )(?:(?:vor|nach|zwischen|um|bis) {_HOUR}|während der \w+|heute"
    rf"|(?:über)?morgen|{_DAY}s?|vormittags|nachmittags|abends|mittags"
    rf"|am (?:{_DAY}|wochenende|vormittag|nachmittag|abend|morgen|mittag))\b"
)
# "Kein Interesse an Fleisch" turns down one thing. Whether more is meant is asked, not assumed.
_IN_ONE_THING = (
    r"(?! (?:an|für) (?:(?:eine[mnr]?|de[mnr]|kalte\w*|warme\w*|eigene\w*) )*(?:fleisch|fisch"
    r"|frühstück|abendessen|getränk\w*|obst|snacks?|kaffee|kuchen|salat\w*|suppe\w*|dessert\w*"
    r"|nachtisch|buffets?|kantine|betriebsrestaurant|events?|veranstaltung\w*|pizza|sushi"
    r"|sandwich\w*|brötchen|vegan\w*|vegetarisch\w*)\b"
    r"(?![^.;!?]*\b(?:oder|und|noch) (?:mittag\w*|essen|catering|liefer\w*|irgend\w*|sonst\w*)\b))"
)
_REFUSAL = re.compile(
    rf"\bkein(?:e|en|erlei)?\s(?:\w+\s)?(?:interesse|bedarf)\b{_IN_ONE_THING}"
    r"|\bnicht\s(?!nur\b)(?:\w+\s)?interessiert\b"
    r"|\b(?:nicht mehr|nie wieder|nie mehr)\s(?:\w+\s){0,3}"
    r"(?:an|(?:an|ange)rufen|anzurufen|kontaktier\w*|zu kontaktieren|melden|belästig\w*)\b"
    r"|\b(?:ruf\w*|meld\w*|kontaktier\w*)\s(?:\w+\s){0,4}"
    r"(?:nicht (?:mehr|wieder|noch einmal)|nie wieder|nie mehr)\b"
    rf"|\bruf\w*\s(?:(?!{_A_TIME})\w+\s){{0,4}}nicht\s(?!{_A_TIME})(?:\w+\s){{0,2}}an\W*$"
    r"|\bnicht\W+dass\s(?:\w+\s){1,3}(?:anruf\w*|kontaktier\w*|belästig\w*)\b"
    r"|\blass\w* (?:sie )?(?:mich|uns) (?:\w+ )?in ruhe\b"
    r"|\b(?:von|aus) (?:ihrer|der|ihrem|dem) (?:\w*liste|verteiler)\b"
    r"|^\W*(?:nein|nee)\W+(?:vielen )?dank\w*\W*$"
    r"|\bnicht\s(?:\w+\s){0,3}"
    r"(?:weiter(?:zu)?(?:reden|sprechen|machen|telefonieren|führen)|fort(?:zu)?(?:setzen|führen))\b"
    r"|\b(?:beend\w*|abbrech\w*)\s(?:(?!ander)\w+\s){0,3}(?:gespräch|telefonat|anruf)\b"
    r"|(?<!anderes )(?<!anderen )(?<!anderer )\b(?:gespräch|telefonat|anruf)"
    r"\s(?:(?!nicht\b)\w+\s){0,3}(?:beend\w*|abbrech\w*)\b"
    r"|\bleg\w*\s(?:\w+\s){0,2}auf\W*$|\bbrech\w*\s(?:\w+\s){0,3}ab\W*$",
    re.I,
)
# "Bitte legen Sie nicht auf" asks for the opposite of a refusal.
_STAY = re.compile(
    r"\bleg\w*\s(?:\w+\s){0,2}nicht\s(?:\w+\s){0,2}auf\b|\bnicht\s(?:\w+\s)?auflegen\b"
    r"|\bbeend\w*\s(?:\w+\s){0,3}(?:gespräch|telefonat|anruf)\s(?:\w+\s){0,2}nicht\b"
    r"|\b(?:gespräch|telefonat|anruf)\s(?:\w+\s){0,2}nicht\s(?:\w+\s)?(?:beenden|abbrechen)\b"
    r"|\bbrech\w*\s(?:\w+\s){0,3}(?:gespräch|telefonat|anruf)\s(?:\w+\s){0,2}nicht\sab\b"
    r"|\bbleib\w*\s(?:\w+\s){0,2}(?:dran|in der leitung|am apparat)\b",
    re.I,
)
_FILLER = re.compile(
    r"\b(?:bitte|nein|halt|stopp|moment|warten sie|noch|doch|jetzt|(?:ich|wir)(?: werden?)?"
    r"|(?:reden|sprechen|machen|erzählen) sie (?:ruhig |bitte |nur )?weiter)\b",
    re.I,
)
# "Sie dürfen aufnehmen, bis wir das Gespräch beenden" ends nothing now.
_LATER = re.compile(
    r"\b(?:bis|bevor|wenn|sobald|nachdem) (?:ich|wir|sie)\b[^,.!?]*"
    r"\b(?:beend|aufleg|abbrech)\w*",
    re.I,
)
_DOUBLE_NEGATIVE = re.compile(r"\bnicht\b[^.!?]{0,20}\bdass\b|\bnicht (?:etwa )?kein", re.I)
# "We do not want you to call" is a plain refusal, "we do not want you to think" is not.
_UNWANTED = re.compile(
    r"\b(?:möchte\w*|woll\w*|will|wünsch\w*)\b[^.!?]{0,15}\bnicht\W+dass\b"
    r"(?![^.!?]*\b(?:denk|glaub|mein)\w*)",
    re.I,
)
# "No interest in a canteen, but delivery would be good" turns down one thing, not the call.
_ONE_THING = re.compile(
    r"\bkein(?:e|en|erlei)?\s(?:\w+\s)?(?:interesse|bedarf) an\b[^.!?]*?"
    r"(?:[.!?]\s*)?\b(?:aber|sondern|jedoch|dafür)\b(?P<wish>.*)",
    re.I | re.S,
)
# "We do not offer a canteen any more" ends in the same words as "do not call us any more".
_OWN_OFFER = re.compile(
    r"\b(?:biet\w*|kommt|kommen|nehmen|nimmt)\b(?:(?!\bsie\b)[^.,;!?])*?"
    r"\b(?:nicht mehr|nie mehr|nie wieder)\s(?:\w+\s){0,3}an\b",
    re.I,
)
# "No need for breakfast, only for lunch" even names what is wanted. What stands between is only
# the thing: "no interest in this, I am only in a meeting" is a refusal.
_ONLY_THIS = re.compile(
    r"\bkein(?:e|en|erlei)?\s(?:\w+\s)?(?:interesse|bedarf) (?:an|für)"
    r"(?: (?!(?:ihr\w*|dies\w*|so|das|dem|es|ich|wir|sie|ist|sind|bin)\b)\w+){1,3}"
    r",? (?:sondern )?nur (?:noch )?(?=(?:an|am|für|zum) \w)",
    re.I,
)
# "Our canteen is not good enough" is still a canteen, and so is one that closes on Fridays.
_NO_CANTEEN = re.compile(
    r"\bkeine (?:eigene |richtige |echte )?\w*kantine\b"
    r"|(?<!er )\bkantine (?:haben|hatten|bieten|betreiben|gibt) (?:wir|es)(?: \w+){0,4}? nicht"
    r"(?: mehr)?(?: an)?\W*(?:$|[.,;!?])"
    r"|\bkantine (?:ist|wurde|hat|haben wir)\b[^.,;!?]*\b(?:abgeschafft|aufgegeben)\b"
    r"|\bkantine (?:(?:ist|hat) seit|wurde|haben wir)\b"
    r"(?![^.,;!?]*\b(?:heute|gestern|uhr)\b)[^.,;!?]*\bgeschlossen\b",
    re.I,
)
# Not beside a canteen: then the model has to weigh the two.
_OWN_MEAL = (
    r"\b(?:eigene\w*|selbst|sein|ihre?|unsere?)\b[^.,;!?]{0,40}"
    r"\b(?:essen|mittagessen|brot\w*|mahlzeit\w*)\b[^.,;!?]{0,40}"
)
_OWN_FOOD = re.compile(
    r"^(?!.*(?:kantine|casino|restaurant|\b(?:niemand|keiner|kaum|nicht)\b)).*"
    rf"(?:\b(?:bring|nehm|nimm)\w*\b[^.,;!?]{{0,40}}{_OWN_MEAL}\bmit\b"
    rf"|{_OWN_MEAL}\bmit(?:zu)?(?:bring|nehm)\w*)",
    re.I | re.S,
)
_WISH = re.compile(r"\b(?:gut|interessant|spannend|gerne?|passt|passen|super|prima)\b", re.I)
_FAREWELL = re.compile(
    r"\bmach\w* (?:sie )?(?:es |'?s )gut\b|\balles gute?\b"
    r"|\b(?:gerne? )?(?:einen? )?(?:schön|gut)\w* (?:tag|abend|woche|wochenende)\b",
    re.I,
)
# What a statement about the recording mentions. "Aufnehmen" also means taking on suppliers, so
# without one of these words it counts only if it is about this conversation.
_RECORDING = re.compile(
    r"\b(?:auf(?:zu|ge)?zeichn|(?:ton|sprach|audio)?aufnahme|tonspur|(?:ton|audio)datei|mit(?:zu|ge)?schn|tonband|mit(?:zu|ge)?lauf)\w*"
    r"|\b(?:ge)?speicher(?:n|t|e|st|ung)\b",
    re.I,
)
# "Wir speichern nichts" is about their kitchen, "wir speichern das nicht" may be about this call.
_THEIR_STORAGE = re.compile(
    r"(?:^|[.,;:!?])\W*(?:(?:nein|ja|also|hier|bei uns)\W+)*(?:wir|ich) speicher(?:n|e)\b"
    r"(?![^.,;!?]*\b(?:das|dies\w*|es|davon|gespräch\w*|anruf\w*|telefonat\w*|stimme)\b)",
    re.I,
)
_MICROPHONE_OFF = re.compile(
    r"\bmikro(?:fon)?s?\W+(?:bitte\W+)?aus\b"
    r"|\b(?:schalt|mach|stell|dreh)\w*\b(?![^.!?]*\bnicht\b)[^.!?]*\bmikro(?:fon)?s?\b"
    r"[^.!?]*\b(?:ab|aus)\b"
    r"|\bmikro(?:fon)?s?\b(?![^.!?]*\bnicht\b)[^.!?]*"
    r"\b(?:ab|aus)(?:zu|ge)?(?:schalt|mach|stell|dreh)\w*",
    re.I,
)
# "Without the approval of the management" is about their decision, not about this recording.
_OTHERS_CONSENT = re.compile(
    r"\bohne (?:meine |unsere )?(?:einwilligung|zustimmung|einverständnis|erlaubnis)\b"
    r"|\b(?:einwilligung|zustimmung|einverständnis\w*|erlaubnis)\s"
    r"(?:de[rs]|vo[nm]|meine\w*|unsere\w*)\s(?:\w+\s)?"
    r"(?:geschäft\w*|chef\w*|vorstand\w*|betriebsr[aä]t\w*|leitung|personal\w*)"
    r"|(?<!\bmeine )(?<!\bunsere )(?<!\bmein )(?<!\bunser )"
    r"\b(?:einwilligung|zustimmung|einverständnis\w*|erlaubnis)\s(?:vo[nm]|meine[rs]|unsere[rs])\s"
    r"(?!(?:mir|uns|eben|gerade|vorhin|vorher|davor|damals|früher|heute|gestern|anfang|beginn"
    r"|(?:mein|unser)er seite)\b)\w+",
    re.I,
)
_CONSENT = re.compile(
    r"\b(?:einwilligung|zustimmung|einverständnis\w*|erlaubnis)\b",
    re.I,
)
_DISAGREES = re.compile(r"\bnicht\s(?:\w+\s)?einverstanden\b", re.I)
_TAKE_UP = re.compile(
    r"\bauf(?:zu|ge)?(?:nehm|nomm)\w*|\b(?:nehm|nimm)\w*\b[^.!?]*\bauf\s*(?:[.!?,]|$|oder\b)", re.I
)
_RECORDED = re.compile(
    r"\b(?:haben sie|werden wir|wurden wir|werde ich)\b[^.!?]*\baufgenommen\b"
    r"|\b(?:ich|wir)\b[^.!?]*\baufgenommen werden\b|\bnehmen sie\b[^.!?]*\bnicht auf\b"
    r"|\bdas band\b",
    re.I,
)
_SPLIT_VERB = re.compile(  # "Zeichnen Sie das nicht auf."
    r"\b(?:zeichne|schneide)\w*\b[^.!?]*\b(?:auf|mit)\s*(?:[.!?,]|$)", re.I
)
_THIS_CALL = re.compile(
    r"\b(?:sie|mich|das|dies\w*|es|gespräch\w*|telefonat\w*|anruf\w*|stimme|gesagte\w*)\b"
    r"|\baufgenommen werden\b",
    re.I,
)
_BUSINESS = re.compile(
    r"\b(?:\w*(?:lieferant|anbieter|(?<!se)kund|partner|bestellung|preis|kosten|termin|angebot|vertr[aä]g"
    r"|mitarbeit|liste|verteiler)\w*|zeit(?:punkt)?|uhrzeit|tag)\b",
    re.I,
)
_SWITCH_OFF = re.compile(
    r"\b(?:schalt|mach|stell|dreh|lehn|brech)\w*\b[^.!?]*\b(?:ab|aus)\b"
    r"|\b(?:ab|aus)(?:zu|ge)?(?:schalt|mach|stell|dreh|lehn|brech)\w*",
    re.I,
)
_A_RECORDING = r"(?:aufnahme|aufzeichnung|mitschnitt)\b"
_NO_OBJECTION = re.compile(
    r"\bkein\w*\s(?:\w+\s)?(?:problem\w*|einw[aä]nd\w*|bedenken)\b"
    r"|\bnichts (?:dagegen|einzuwenden)\b"
    rf"|\bnicht gegen (?:\w+ )?{_A_RECORDING}"
    rf"|\bnichts gegen (?:\w+ )?{_A_RECORDING}(?: einzuwenden\b)?"
    rf"|\bgegen (?:\w+ )?{_A_RECORDING} (?:habe? ich|haben wir) (?:gar |überhaupt )?nichts\b"
    r"(?: einzuwenden\b)?"
    r"|\bstör\w*\s(?:\w+\s){0,2}nicht\b|\bmacht?\b[^.!?]*\bnichts aus\b|\bnichts gegen\s*[.!]?$"
    r"|\bnichts ausmachen\b|\bnicht dagegen\b|\bvon mir aus\b",
    re.I,
)
# "Lassen Sie die Aufnahme" ends it, "lassen Sie sie laufen" and "ich lasse das zu" do not.
_LEAVE_THE_RECORDING = re.compile(
    rf"\blass\w* (?:sie )?(?:(?:bitte|lieber|doch|mal) )*(?:die|diese) {_A_RECORDING}", re.I
)
_LET_IT_RUN = re.compile(r"laufen\b|\b(?:an|zu|eingeschaltet)\s*(?:[.!?,]|$)", re.I)
_REVOKE = re.compile(
    r"\bnicht (?:mehr|länger) einverstanden\b|\b(?:ich stimme|stimme ich|wir stimmen|stimmen wir)\b"
    r"[^.,;!?]*\bnicht (?:mehr|länger) zu\W*(?:$|[.,;!?])"
    r"|^(?!.*\b(?:vertr[aä]g\w*|bestell\w*|termin\w*|angebot\w*)\b).*\bwiderruf(?:e|en)\b",
    re.I | re.S,
)
_ALL_THAT = r"das(?! mit de[nmr] (?!gespräch|telefonat|anruf|aufnahme|aufzeichnung|mitschnitt)\w)"
_DELETE_ALL = re.compile(
    # "Löschen Sie das mit den sechzig" names something else.
    r"\b(?:lösch|vernicht)\w*\b[^.!?]*"
    rf"\b(?:alles|{_ALL_THAT}|daten|was ich|was wir)\b"
    rf"|\b(?:alles|{_ALL_THAT}|daten)\b[^.!?]*\b(?:lösch|vernicht)\w*",
    re.I,
)
# Beside words that sound like a withdrawal: approval, the person's own microphone, a short
# pause, a note, or taking on others: "Für die Aufnahme neuer Kunden bin ich nicht zuständig".
_MIXED = re.compile(
    r"\bkeine? (?:sorgen?|angst|bange|panik)\b"
    # "Können Sie das löschen? Ich meinte sechzig."
    r"|\b(?:können|könnten|würden) sie (?:bitte )?(?:das|es|dies)(?: bitte)?(?: wieder)? löschen\b"
    r"|\b(?:aufnahme|aufzeichnung|mitschnitt|das|es) (?:ist|geht|passt|wäre|läuft)"
    r"(?: (?!nicht\b|kein)\w+){0,2} (?:in ordnung|okay|ok|gut)\b"
    r"|\b(?:mein|unser)\w* (?:eigene\w* )?mikro\w*"
    r"|\b(?:ich|wir)\b(?:(?!\b(?:sie|ihr)\b)[^.,;!?])*\bmikro\w*"
    r"|\b(?:mich|uns|das|es) (?:nicht )?als (?!überwach)\w+"
    r"|\baufnahme (?:(?:neue|weitere|andere|zusätzliche)\w*"
    r"|in (?:\w+ )?(?:verteiler|liste|kartei|programm|menü|speiseplan|team)"
    r"|von (?:\w+ )?(?:kund\w*|gäst\w*"
    r"|lieferant\w*|allergi\w*|mitarbeit\w*|kolleg\w*|personal|besuch\w*|bestellung\w*))\b"
    r"|\b(?:zustimmung|einwilligung|genehmigung|erlaubnis) für"
    r" (?!(?:das|dies\w*|die aufnahme|die aufzeichnung|den mitschnitt|eine? auf\w*)\b)"
    r"|\bdarf (?:ich|ich das|ich hier) (?:leider )?kein\w*\b|\bich darf\b[^.,;!?]*\bkein\w*\b",
    re.I,
)
# These may be about the recording or about what was said last, so it is asked.
_MAY_REVOKE = re.compile(
    r"\b(?:ich|wir)\b[^.,;!?]*\b(?:nie|niemals|nicht) zugestimmt\b"
    # "Ich bereue, dass ich zugestimmt habe"
    r"|\b(?:bereu\w*|zurücknehmen|(?:nehm\w*|zieh\w*)\b[^.;!?]*\bzurück"
    r"|hätte\w*\b[^.;!?]*\b(?:nicht|nie))\b[^.;!?]*"
    r"\b(?:zugestimmt|zustimm\w*|erlaub\w*|einverstanden|(?:ja|zu)(?:ge)?sag\w*|ja (?:ge)?sag\w*)\b"
    r"|\bja (?:ge)?sag\w*\b[^;!?]*\bnehm\w*\b[^;!?]*\bzurück\b"
    r"|\b(?:nie|niemals|nicht) ja gesagt\b|\bschalten sie (?:das|es|dies)(?: bitte)? (?:ab|aus)\b"
    r"|\b(?:mein|unser|das) ja\b[^.;!?]*\b(?:zurück\w*|fehler|versehen|falsch|ungültig)\b"
    r"|\bstimm\w* (?:ich|wir|dem|da)\b[^.,;!?]*\bnicht zu\W*(?:$|[.,;!?])"
    r"|\b(?:ich stimme|wir stimmen)\b[^.,;!?]*\bnicht zu\W*(?:$|[.,;!?])",
    re.I,
)
# "Ich möchte, dass das gelöscht wird" does not say what.
_MAY_DELETE = re.compile(
    r"\b(?:möcht|will|woll|wünsch)\w*\b(?:(?!\bnicht\b)[^.;!?])*"
    r"\b(?:das|dies\w*|es|alles|\w*daten|gespräch|telefonat|anruf)(?: \w+){0,2}"
    r" (?:gelöscht|vernichtet)\b",
    re.I,
)
# Beside "rufen Sie nicht mehr an" this is only a reason for it.
_UNEASY = re.compile(
    r"\b(?:das|es) (?:ist|wäre) (?:mir|uns)\b[^.,;!?]*\bnicht (?:so |mehr |ganz )?recht\b", re.I
)
# Whose approval is meant is not clear then: "Ohne die Zustimmung der Kollegen geht das nicht."
_OTHER_PEOPLE = re.compile(
    r"\b(?:chef|vorgesetzt|betriebsr[aä]t|vorstand|geschäfts|kolleg|vermieter|eigentümer|personalrat"
    r"|mitarbeite)\w*|\b(?:team|teams|leitung|zentrale)\b",
    re.I,
)
_CHANGED_MIND = re.compile(
    r"\b(?:ich|wir) hab(?:e|en)? (?:es |das )?(?:mir|uns) (?:es |das )?"
    r"(?:doch |jetzt )?anders überlegt\b"
    r"|\b(?:ich|wir) hab(?:e|en)? (?:jetzt |doch )?(?:meine|unsere) meinung geändert\b",
    re.I,
)
_ENDS = (
    r"stopp\w*|aufhören|beende\w*|lösch\w*|vernicht\w*|wider(?:sprech|spruch|sprich|ruf)\w*"
    r"|verbiet\w*|verbot\w*|untersag\w*|verweiger\w*|unterbrech\w*|unterbrich|pausier\w*"
    r"|zurück\w*|entzieh\w*|hör\w*\b[^.!?]*\bauf"
)
_STOPS_IT = re.compile(rf"\b(?:{_ENDS}|(?:bin|sind|wäre) dagegen)\b", re.I)
_NEGATED = re.compile(r"\b(?:nicht|nichts|kein\w*|ohne|nie|niemals)\b", re.I)
# A "not" ends the recording only as a wish, a ban or an order. "Die Aufnahme ist kein Thema" and
# "Darüber haben wir keine Aufzeichnungen" are none.
_FORBIDS = re.compile(
    r"\b(?:gebe|geben|erteile|erteilen|möchte|möchten|will|wollen|wünsche|wünschen|erlaube|erlauben|gestatte|gestatten|darf"
    r"|dürfen|soll|sollen|sollten|bitte|lieber|stimme|bin|sind)\b[^.!?]*\b(?:nicht|kein\w*|ohne)\b"
    r"|\b(?:nehmen|zeichnen|schneiden|speichern) sie\b[^.!?]*\bnicht\b|\bnicht einverstanden\b"
    r"|^\W*(?:ohne|keine?|nicht)\b",
    re.I,
)
_ABOUT_THE_PAST = re.compile(r"\b(?:war|waren|hatte|hatten)\b", re.I)
# What the prospect says about the recording, one part of a sentence at a time.
_PART = re.compile(
    r"[.;:!?]|,(?!\s*(?:dass|was)\b)"
    r"|\b(?:aber|und|denn|weil|bis)\b(?=\s+(?:ich|wir|sie|es|die|der|das|unser\w*|mein\w*)\b)",
    re.I,
)
# "Beenden Sie das" beside a word about the recording is about it. "Ich rufe Sie zurück" is not.
_THAT = re.compile(
    r"\b(?:das|es|dies|alles|damit)\b(?=(?:\s(?:bitte|jetzt|sofort|wieder|doch|lieber))*"
    rf"\s*(?:$|(?:{_ENDS}|ab|aus|auf)\b))",
    re.I,
)
# Where a company keeps its own data. Without a word about this call it is not about the recording.
_THEIR_DATA = re.compile(
    r"\bunsere daten\b(?:(?!\b(?:sie|ihr\w*)\b)[^,.!?])*"
    r"\b(?:cloud|servern?|system\w*|software)\b(?:(?!\b(?:sie|ihr\w*)\b)[^,.!?])*"
    r"\b(?:ge)?speicher\w*(?: werden)?",
    re.I,
)
# Whole sentences that end the recording if it was the last thing mentioned.
_OBJECTS = re.compile(
    r"(?:(?:ja|nein|nee|also|doch|da|dann) )*(?:"
    r"(?:ich|wir) widersprechen?(?: (?:dem|der aufnahme|der aufzeichnung))?"
    r"|(?:dem|da) widersprechen? (?:ich|wir)"
    r"|(?:(?:bitte|sofort|jetzt|gleich|wieder) )*(?:löschen|beenden|stoppen|ausschalten|abbrechen)"
    r"(?: bitte)?)"
)
_POINTS = re.compile(r"\b(?:das|dies|es|sie)\b", re.I)
_CALLS_BACK = re.compile(r"\b(?:ruf|meld|komm)\w*\b[^.,;:!?]*\bzurück\b", re.I)
# "Yes, one moment" asks for time and agrees to nothing yet.
_WAIT = re.compile(
    r"\b(?:(?<!im )moment(?:chen)?|augenblick|sekunden?|sekündchen|minuten?|minütchen|gleich"
    r"|wart\w*)\b",
    re.I,
)
_YES = re.compile(
    r"\b(?:ja|jawohl|passt|einverstanden|bestätig\w*|abgemacht|in ordnung|genau"
    r"|selbstverständlich|natürlich|auf jeden fall)\b",
    re.I,
)
# Any doubt, condition, contrast or question makes a yes unclear.
_DOUBT = re.compile(
    r"\?|\b(?:nein|nee|nicht|kein\w*|aber|allerdings|vielleicht|eventuell|möglicherweise|eher"
    r"|lieber|sondern|wenn|falls|sofern|oder|erst|noch|moment|später|überleg\w*|glaub\w*|denk\w*"
    r"|schau\w*|muss|müsste\w*|könnte\w*|würde\w*|weiß|mal|sehen|unter vorbehalt|statt\w*)\b",
    re.I,
)
# The words a pure confirmation may contain, besides the appointment itself.
# fmt: off
_AGREEMENT = {
    "selbstverständlich", "wunderbar", "bestens", "hervorragend", "absolut", "definitiv",
    "ja", "jawohl", "passt", "passen", "einverstanden", "bestätige", "bestätigt", "abgemacht",
    "in", "ordnung", "genau", "gern", "gerne", "sehr", "gut", "prima", "super", "perfekt",
    "danke", "vielen", "dank", "bitte", "das", "der", "den", "die", "dieser", "diesen",
    "termin", "zeitpunkt", "so", "machen", "wir", "ich", "es", "ist", "geht", "mir", "uns",
    "am", "um", "uhr", "halb", "und", "auch", "natürlich", "klar", "sicher", "dann", "bis",
    "nehme", "nehmen", "damit", "okay", "ok", "klingt", "hört", "sich", "an"
}
# fmt: on
_STRONG_YES = re.compile(r"\bkein problem\b|\bauf jeden fall\b|\balles klar\b", re.I)
# After "May I go on recording?" only these whole sentences are a yes, alone or in a row. A yes
# with anything else beside it, such as an appointment or a condition, is asked about again.
_THE_RECORDING = r"(?:die|der|diese|dieser|ihre) (?:aufnahme|aufzeichnung)"
_WILLINGLY = (
    r"(?:(?:das|es|dies|mich|uns|dieses|gespräch|gerne?|ruhig|bitte|natürlich|weiter|weiterhin) )*"
)
_FULL_YES = (
    r"(?:ja|jawohl|selbstverständlich|natürlich|auf jeden fall)"
    r"|(?:ich bin|bin ich|wir sind) (?:damit )?einverstanden|damit bin ich einverstanden"
    rf"|einverstanden|ich stimme (?:dem |{_THE_RECORDING} )?zu"
    # Without its question mark, "Dürfen Sie das aufnehmen?" must not count as a yes.
    rf"|(?:(?:das )?sie (?:dürfen|können)|das (?:dürfen|können) sie) {_WILLINGLY}"
    r"(?:aufnehmen|aufzeichnen|weiteraufnehmen|weiteraufzeichnen)"
    rf"|(?:nehmen|zeichnen) sie {_WILLINGLY}(?:ruhig|gerne?|bitte) {_WILLINGLY}auf"
    rf"|bitte (?:nehmen|zeichnen) sie {_WILLINGLY}auf"
    rf"|{_THE_RECORDING} (?:darf|kann) (?:gerne? |ruhig )*(?:weiter ?)?laufen"
    rf"|{_THE_RECORDING} ist (?:für mich )?(?:okay|ok|in ordnung|kein problem)"
    rf"|von mir aus ist {_THE_RECORDING} (?:okay|ok|in ordnung|kein problem)"
    rf"|mit {_THE_RECORDING} (?:habe ich|haben wir) (?:gar )?kein problem"
    rf"|lassen sie {_THE_RECORDING} (?:gerne? |ruhig |bitte )*(?:weiter ?)?laufen"
    rf"|(?:ich habe|wir haben) (?:gar )?nichts gegen {_THE_RECORDING}(?: einzuwenden)?"
    rf"|gegen {_THE_RECORDING} (?:habe ich|haben wir) (?:gar )?nichts(?: einzuwenden)?"
)
_BESIDE_A_YES = (  # Polite and harmless, but too little on its own.
    r"danke|vielen dank|bitte|(?:sehr )?gerne?|okay|ok|gut|sehr gut|klar|alles klar|genau|sicher"
    r"|weiter|in ordnung|(?:das ist |das ist gar )?kein problem"
    r"|das (?:ist|geht) (?:für mich )?(?:okay|ok|gut|in ordnung|klar)|das (?:passt|geht)"
    r"|(?:ich habe )?nichts dagegen|dagegen habe ich nichts"
)
_PERMISSION = re.compile(
    rf"(?:(?:{_BESIDE_A_YES}) )*(?:{_FULL_YES})(?: (?:{_FULL_YES}|{_BESIDE_A_YES}))*"
    # Without the yes, "das können Sie machen" may mean ending the call, which was offered too.
    # "Ja, können Sie" may be the start of "Ja, können Sie bitte aufhören?".
    r"|(?:(?:ja|jawohl|natürlich|selbstverständlich|klar) )+"
    r"(?:das (?:dürfen|können) sie|dürfen sie)(?: (?:gerne?|ruhig|natürlich|machen|tun))*"
)
_IT = r"(?:es|das|dies|alles|sie|die aufnahme|die aufzeichnung|den mitschnitt)"
_NOW = (
    r"(?:bitte|jetzt|sofort|damit|lieber|sein|doch|einfach|mit der aufnahme|mit der aufzeichnung)"
)
_ASIDE = r"danke|bitte|hm|also|doch|warten sie|(?:einen )?(?:kleinen )?moment"
_REFUSES = re.compile(
    rf"(?:(?:ja|nein|nee|nö|okay|gut|einverstanden|kein problem|{_ASIDE}) )*(?:"
    rf"(?:hört|hör|hören sie) (?:{_NOW} )*auf(?: {_NOW})*|stopp?|aufhören|beenden|stoppen|löschen"
    rf"|(?:löschen|stoppen|beenden|unterbrechen|pausieren) sie (?:{_NOW} )*{_IT}(?: {_NOW})*"
    rf"|(?:machen|schalten|stellen) sie (?:{_NOW} )*{_IT} (?:{_NOW} )*(?:aus|ab)"
    rf"|lassen sie (?:{_NOW} )*das(?: {_NOW})*|(?:bitte|lieber|besser) nicht|auf keinen fall"
    r"|(?:das|es) (?:möchte|will) ich nicht|ich (?:möchte|will) (?:das|es) (?:lieber )?nicht"
    r"|ich bin (?:damit )?nicht einverstanden|ich bin dagegen|ich stimme (?:dem )?nicht zu"
    r"|ich (?:möchte|will) nicht (?:mehr )?aufgenommen werden)"
)
_ONLY_NO = re.compile(rf"(?:(?:{_ASIDE}) )*(?:nein|nee|nö)(?: (?:nein|nee|nö|{_ASIDE}))*")
# These hold a "not" without being a no.
_NOT_A_NO = re.compile(
    r"\bweiß (?:ich )?(?:\w+ )?nicht\b|\bnicht (?:ganz |so )?sicher\b"
    r"|\b(?:warum|wieso) (?:auch |denn )?nicht\b"
    r"|\bnicht (?:ganz |richtig |gut )?(?:verstanden|verstehen|hören)\b|\bkeine ahnung\b"
    r"|\b(?:verstehe|höre) (?:\w+ ){0,3}nicht\b",
    re.I,
)
_LOOSE_TIME = re.compile(
    r"\b(?:\w*vormittag\w*|\w*nachmittag\w*|\w*abends?|früh\w*|mittags?|woche\w*|monat\w*"
    r"|(?:am|den|der) (?:\d+|\w+ten)|\d+\.)(?!\w)",
    re.I,
)
_NO = re.compile(r"\b(?:nein|nee|nicht|kein\w*|schlecht|ungünstig)\b", re.I)

_UNITS = [
    "null",
    "ein",
    "zwei",
    "drei",
    "vier",
    "fünf",
    "sechs",
    "sieben",
    "acht",
    "neun",
    "zehn",
    "elf",
    "zwölf",
    "dreizehn",
    "vierzehn",
    "fünfzehn",
    "sechzehn",
    "siebzehn",
    "achtzehn",
    "neunzehn",
]
_TENS = ["zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"]
DAYS = ["montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag"]
MONTHS = [
    "januar",
    "februar",
    "märz",
    "april",
    "mai",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "dezember",
]


def after_wish_to_stay(text: str) -> str | None:
    """What is left after "please do not hang up", or None if nobody asked for that."""
    if not _STAY.search(text):
        return None
    rest = _STAY.sub(" ", text)
    return rest if re.search(r"\w", _FILLER.sub(" ", rest)) else ""


def is_refusal(text: str) -> bool:
    text = _ONLY_THIS.sub(" ", _OWN_OFFER.sub(" ", _LATER.sub(" ", _STAY.sub(" ", text))))
    one = _ONE_THING.search(text)
    if one and _WISH.search(_FAREWELL.sub(" ", one["wish"])) and not _NO.search(one["wish"]):
        text = text[: one.start()] + one["wish"]
    reversed_meaning = _DOUBLE_NEGATIVE.search(text) and not _UNWANTED.search(text)
    return bool(_REFUSAL.search(text)) and not reversed_meaning


def brings_own_food(text: str) -> bool:
    """ "Jeder bringt sein eigenes Essen mit". The model hears a canteen in it."""
    return bool(_OWN_FOOD.search(text))


def has_no_canteen(text: str) -> bool:
    """ "We have no canteen any more". The model hears a canteen in it."""
    return bool(_NO_CANTEEN.search(text))


def _mentions_recording(text: str) -> bool:
    if (
        _RECORDING.search(_THEIR_STORAGE.sub(" ", text))
        or _RECORDED.search(text)
        or _SPLIT_VERB.search(text)
    ):
        return True
    # A supplier or an appointment only explains the words of its own clause.
    return any(_means_this_call(part) for part in (text, *re.split(r"[.,:;!?]", text)))


def _means_this_call(text: str) -> bool:
    if _BUSINESS.search(text):
        return False
    about_us = re.search(r"\b(?:wir|uns\w*)\b", text, re.I) and not _THIS_CALL.search(text)
    taken_up = _TAKE_UP.search(text) and not about_us  # "We are not taking anybody on."
    return bool(taken_up or _CONSENT.search(text) or _DELETE_ALL.search(text))


def _parts(text: str):
    """Each part of a statement, with whether the recording is what it talks about.

    "Stop that" means the last thing mentioned: the recording, or the caterer named after it.
    """
    about = False
    for part in _PART.split(text):
        words = re.findall(r"\w+", part)
        if not words:
            continue
        here = _mentions_recording(part)
        about = here or (about and (len(words) <= 2 or bool(_THAT.search(part) or _bare(part))))
        yield part, here, about


def _bare(part: str) -> bool:
    """A whole known sentence that says no, such as "I object"."""
    words = " ".join(re.findall(r"\w+", part.lower()))
    return bool(_REFUSES.fullmatch(words) or _OBJECTS.fullmatch(words))


def _maybe_others(text: str) -> bool:
    """Speaks of an approval, not of the recording itself, and also of other people."""
    itself = _RECORDING.search(text) or _TAKE_UP.search(text) or _DELETE_ALL.search(text)
    return bool(_OTHER_PEOPLE.search(text)) and not itself


def withdraws_recording(text: str) -> bool:
    """A clear wish to end the recording or to take the consent back. Deleting is final.

    One clause that says so is enough, whatever stands beside it. Otherwise something that points
    another way makes it unclear, and then the recording pauses and is asked about.
    """
    if not _sounds_withdrawn(text):
        return False
    clauses = re.split(r"[.,;:!?]+", text)
    return not _mixed(text) or any(_sounds_withdrawn(c) and not _mixed(c) for c in clauses)


def _mixed(text: str) -> bool:
    """Something in it points another way, so nobody can be sure. Then the recording pauses."""
    return bool(_MIXED.search(text))


def _sounds_withdrawn(text: str) -> bool:
    text = _NO_OBJECTION.sub(" ", _THEIR_DATA.sub(" ", text))
    text = _OTHERS_CONSENT.sub(" ", _NOT_A_NO.sub(" ", text))
    revoked = _REVOKE.search(text) and not _BUSINESS.search(text)
    if (revoked or _MICROPHONE_OFF.search(text)) and not _ABOUT_THE_PAST.search(text):
        return True
    if not _mentions_recording(text) or _maybe_others(text):
        return False
    for part, here, about in _parts(text):
        left = _LEAVE_THE_RECORDING.search(part) and not _LET_IT_RUN.search(part)
        ends = bool(left or _STOPS_IT.search(part) or _SWITCH_OFF.search(part))
        if ends and not _NEGATED.search(part) and (left or about or _bare(part)):
            return True  # "You need not stop" is asked about.
        if not ends and _FORBIDS.search(part) and here:
            return True
    return False


def _objects_to_something(text: str) -> bool:
    """A stop or a no beside an approval of the recording. Nobody can be sure what it means."""
    return any(
        _bare(part)
        or _ONLY_NO.fullmatch(" ".join(re.findall(r"\w+", part.lower())))
        or ((_STOPS_IT.search(part) or _SWITCH_OFF.search(part)) and not _NEGATED.search(part))
        or (_FORBIDS.search(part) and _POINTS.search(part))
        for part in _PART.split(text)
    )


def _may_revoke(text: str) -> bool:
    """ "Ich habe es mir anders überlegt" alone. With another day it is about that."""
    if _MAY_REVOKE.search(text) and not _BUSINESS.search(text):
        return True
    if _MAY_DELETE.search(text):
        return True
    if _UNEASY.search(text) and not is_refusal(text):
        return True
    if not _CHANGED_MIND.search(text):
        return False
    return all(
        _bare(part)
        or len(re.findall(r"\w+", _FILLER.sub(" ", part))) <= 1
        or (_FORBIDS.search(part) and _POINTS.search(part))
        or _STOPS_IT.search(part)
        for part in _PART.split(_CHANGED_MIND.sub(" ", text))
    )


def doubts_recording(text: str) -> bool:
    """Speaks about the recording without agreeing to it and without clearly ending it."""
    if _sounds_withdrawn(text):
        return _mixed(text)
    if _may_revoke(text):
        return True
    text = _OTHERS_CONSENT.sub(" ", text)
    said = _NOT_A_NO.sub(" ", _CALLS_BACK.sub(" ", text))
    if _mentions_recording(text) and _objects_to_something(said):
        return True
    if _DISAGREES.search(text) and not _BUSINESS.search(text):
        return True
    # A polite "okay" beside it does not count: only a sentence that approves of it as a whole.
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return any(_mentions_recording(s) and not agrees_to_recording(s) for s in sentences)


def agrees_to_recording(text: str) -> bool:
    """A full yes to the question whether the recording may go on, and nothing else."""
    words = " ".join(re.findall(r"\w+", text.lower()))
    return "?" not in text and len(words.split()) <= 18 and bool(_PERMISSION.fullmatch(words))


def refuses_recording(text: str) -> bool:
    """A no to that question, also behind a polite yes: "Ja, hören Sie auf".

    Like a yes, it has to be a whole known sentence. Anything else is asked about again.
    """
    parts = [" ".join(re.findall(r"\w+", part.lower())) for part in _PART.split(text)]
    mixed = _mixed(text)  # "Stopp, die Aufnahme ist okay": a word on its own is no answer then.
    said = any(_REFUSES.fullmatch(part) and not (mixed and " " not in part) for part in parts)
    said = said or (not mixed and _ONLY_NO.fullmatch(" ".join(part for part in parts if part)))
    return bool(said or withdraws_recording(text) or is_refusal(_NO_OBJECTION.sub(" ", text)))


def asks_to_wait(text: str) -> bool:
    return bool(_WAIT.search(text))


def is_clear_yes(text: str) -> bool:
    """A short yes without any doubt, condition or question."""
    if asks_to_wait(text):
        return False
    plain = _STRONG_YES.sub(" ", text)
    return bool(_YES.search(text)) and not _DOUBT.search(plain) and len(text.split()) <= 14


def _only_yes(text: str, known: set[str]) -> bool:
    words = re.findall(r"[a-zäöüß]+", _STRONG_YES.sub(" ", text).lower())
    return is_clear_yes(text) and all(w in known or _word_number(w) is not None for w in words)


def confirms(text: str) -> bool:
    """A clear yes that says nothing else, apart from repeating the appointment.

    "Yes, that is my job" is a yes to another question, so it must not confirm an appointment.
    """
    return _only_yes(text, _AGREEMENT | {*DAYS, *MONTHS})


def is_no(text: str) -> bool:
    return bool(_NO.search(text))


def leaves_time_open(text: str) -> bool:
    """Mentions a day or time too loosely to know which appointment is meant."""
    half = re.search(r"\bhalb\b(?: (\w+))?", text, re.I)
    without_hour = half and _hour(half[1] or "") is None  # "Um halb" leaves out the hour.
    return bool(_LOOSE_TIME.search(text) or without_hour)


def _hour(word: str) -> int | None:
    return int(word) if word.isdigit() else _word_number(word.lower())


def _word_number(word: str) -> int | None:
    word = {"eins": "ein", "eine": ""}.get(word, word)
    if word in _UNITS:
        return _UNITS.index(word)
    if word in _TENS:
        return 20 + 10 * _TENS.index(word)
    if "hundert" in word:
        before, after = word.split("hundert", 1)
        count = _word_number(before) if before else 1
        rest = _word_number(after.removeprefix("und")) if after else 0
        return None if count is None or rest is None else count * 100 + rest
    for ten in _TENS:
        unit = word.removesuffix(f"und{ten}")
        if unit != word and unit in _UNITS:
            return 20 + 10 * _TENS.index(ten) + _UNITS.index(unit)
    return None


_PEOPLE = re.compile(
    r" (?:(?:der|unserer|feste|aktive) )?"
    r"(?:leute|personen|menschen|köpfe|mitarbeit\w*|beschäftigt\w*|kolleg\w*"
    r"|angestellt\w*)\b"
)
# fmt: off
_ONLY_COUNTS = {
    "wir", "sind", "es", "das", "so", "etwa", "rund", "circa", "ca", "ungefähr", "knapp", "über",
    "fast", "mehr", "als", "insgesamt", "zusammen", "bei", "uns", "hier", "im", "in", "büro",
    "haus", "um", "die", "am", "an", "vor", "ort", "standort", "ja", "also", "wohl", "arbeiten",
    "tag", "haben", "würde", "ich", "sagen", "schätze",
}
# fmt: on


_NOT_IN_BETWEEN = r"(?:(?!\b(?:und|aber|oder|nicht|niemand|kein\w*)\b)[^.,;:!?\d]){0,40}?"
_AT_HOME = (
    r"(?:\b(?:home-?\s?office|(?:zu ?hause|daheim)|remote|mobil|unterwegs|im außendienst"
    r"|auf reisen)\b|\bnicht (?:vor ort|da|hier|am standort|im (?:büro|haus|betrieb))\b)"
)
_SOME_OF_THEM = r"\b(?:davon|darunter|von (?:denen|ihnen))\b"
_PLACES = Places(
    things=re.compile(
        r" (?:(?!(?:in|im|an|am|auf|und|oder|von|vom|pro|für)\b)\w+ )?"
        r"(?:standorte?n?|büros|gebäuden?|häusern?|etagen?|stockwerken?|filialen?|niederlassungen?"
        r"|räumen?|kantinen?|küchen?|abteilungen?|teams?|firmen|unternehmen|gerichten?|menüs?"
        r"|caterer|catering\w*|lieferdiensten?|lieferanten|anbietern?|restaurants?|imbissen?|bäckereien"
        r"|mahlzeiten|schichten?|(?:quadrat|kilo)?metern?)\b"
    ),
    away=re.compile(_NOT_IN_BETWEEN + _AT_HOME),
    here=re.compile(
        _NOT_IN_BETWEEN + r"\b(?:vor ort|im (?:büro|haus|betrieb)|am standort|anwesend)\b"
    ),
    of_them=re.compile(_SOME_OF_THEM),
    just_named=re.compile(_SOME_OF_THEM + r"(?: \w+){0,3} $"),
    share_away=re.compile(
        r"(?:%|\b(?:prozent|hälfte|drittel|viertel|fünftel|(?:die )?meisten|viele|einige)\b)"
        + _NOT_IN_BETWEEN
        + _AT_HOME
    ),
    each=re.compile(r"\b(?:je|jeweils|pro)\b"),
)


def _digits(word: re.Match) -> str:
    number = None if word[0] in ("ein", "eine") else _word_number(word[0])
    return word[0] if number is None or 1900 <= number < 2000 else str(number)


def people_mentioned(text: str) -> set[int]:
    """The people on site, without percentages, times of day, years, periods and other things."""
    text = without_years(text.lower(), _PEOPLE, _ONLY_COUNTS)
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text)
    text = re.sub(r"[a-zäöüß]+", _digits, text)
    text = re.sub(r"\S+\s?(%|(?:prozent)\b)", r" \1", text)
    text = re.sub(r"\S+\s?(?:€|(?:uhr|euro)\b)", " ", text)
    text = re.sub(r"\b(?:seit|jahr|anno) (?:19|20)\d\d\b", " ", text)
    text = re.sub(
        r"(?:\S+ (?:bis|oder|und|von) )?\S+ "
        r"(?:tage?n?|wochen?|monate?n?|jahre?n?|stunden?|minuten?|mal)\b",
        " ",
        text,
    )
    return people_on_site(text, _PLACES)


_MONTH = "|".join(MONTHS)
_NUMBER = r"(\d{1,2}|[a-zäöüß]+)"
_TIMES = [
    re.compile(rf"\b(halb) {_NUMBER}\b()"),
    re.compile(
        rf"(?<![\d.])()\b{_NUMBER}(?:[:.](\d\d))? ?uhr\b"
        rf"(?: (\d\d(?!\. ?(?:\d|{_MONTH}))|[a-zäöüß]+)\b)?"
    ),
    re.compile(r"()\b(\d{1,2}):(\d\d)\b"),
    re.compile(rf"()\bum (?!ein\b){_NUMBER}(?:[:.](\d\d))?\b(?!\.?\d|\. ?(?:{_MONTH}))"),
]
# A two-digit year only directly after the month: "3.3.27", but "3.3. 10 Uhr" is a time.
_DATE = re.compile(
    rf"\b(\d{{1,2}})\. ?(?:({_MONTH})\b|(\d{{1,2}})\b\.?)(?:[ ,]{{0,2}}(\d{{4}})|(\d\d))?(?!\d)"
)
_DAY_ONLY = re.compile(rf"\b(?:am|den|der|dem|zum|(?:{'|'.join(DAYS)}),?) (\d{{1,2}})\.(?!\d)")
# "Until ten o'clock" is a limit, no appointment.
_CLOCK = r"(?:(?:um|gegen) )?(?:halb \w+|\d{1,2}:\d\d|\d{1,2}(?:\.\d\d)? ?uhr|[a-zäöüß]+ uhr)\b"
_LIMIT = re.compile(
    rf"\b(?:bis|ab|nach|vor|spätestens|frühestens) {_CLOCK}"
    rf"|\b(?:ab|nach|vor|spätestens|frühestens) (?:(?:am|dem) )?(?:{'|'.join(DAYS)})\b"
)
_UNTIL = re.compile(
    rf"\bbis (?:(?:zum|um|nächsten|kommenden) )*(?:\d|(?:{'|'.join([*DAYS, *_UNITS[1:]])})\b)"
)
# "Fine, see you on Tuesday" ("bis Dienstag") is a goodbye. It ends the sentence.
_SEE_YOU = re.compile(
    r"(?:\bdann|\b(?:passt|einverstanden|abgemacht|ordnung|gut|dank|danke|wir|klar|perfekt|prima"
    rf"|super)\s*[,.!]) bis (?:(?:zum|nächsten|kommenden) )?(?:{'|'.join(DAYS)})"
    rf"(?:[ ,]+(?:dem|den|der|um|uhr|halb|\d[\d.:]*|{'|'.join([*MONTHS, *_UNITS[1:]])}))*\s*[.!]*$"
)
_CONTRAST = re.compile(r"\b(?:nicht|kein\w*|statt\w*|sondern|lieber|besser)\b")


def _take_times(text: str) -> tuple[set[dt.time], str]:
    """Clock times, and the text without them."""
    found = set()

    def take(match: re.Match) -> str:
        half, hour_text, minute_text, *after = match.groups()
        hour = _hour(hour_text)
        rest = after[0] if after and after[0] else ""
        later = int(rest) if rest.isdigit() else _word_number(rest)
        minute = 30 if half else int(minute_text or later or 0)
        if hour is None or not bool(half) <= hour <= 23 + bool(half) or minute > 59:
            return match[0]
        hour = hour - bool(half) or 12 * bool(half)  # "Halb eins" is half past twelve.
        if 1 <= hour <= 6:
            hour += 12  # Nobody proposes an office appointment at three in the morning.
        found.add(dt.time(hour, minute))
        return f" {rest} " if later is None else " "

    for pattern in _TIMES:
        text = pattern.sub(take, text)
    return found, text


def _take_dates(text: str, current: dt.date, today: dt.date) -> tuple[set[dt.date], bool, str]:
    """Calendar dates, whether one is impossible or incomplete, and the text without them."""
    parts = [
        (int(day), MONTHS.index(name) + 1 if name else int(number), int(year or short or 0))
        for day, name, number, year, short in _DATE.findall(text)
    ]
    text = _DATE.sub(" ", text)
    years = {int(year) for year in re.findall(r"\b20\d\d\b", text)} if parts else set()
    if parts:
        text = re.sub(r"\b20\d\d\b", " ", text)
    found, wrong = set(), False
    for day, month, year in parts:
        year += 2000 if 0 < year < 100 else 0
        if len(years | {year} - {0}) > 1:
            wrong = True  # Two different years.
            continue
        year = year or next(iter(years), 0)
        try:
            date = dt.date(year, month, day) if year else next_date(day, month, current, today)
            found.add(date)
        except ValueError:
            wrong = True
    for day in _DAY_ONLY.findall(text):
        if int(day) == current.day:
            found.add(current)
        else:
            wrong = True  # The month is missing.
    text = _DAY_ONLY.sub(" ", text)
    return found, wrong or bool(re.search(rf"\b(?:{_MONTH})\b", text)), text


def _relative_days(text: str, current: dt.date, today: dt.date) -> tuple[set[dt.date], set[int]]:
    """Days named without a date, and the weekdays among them."""
    weekdays = {n for n, name in enumerate(DAYS) if re.search(rf"\b{name}s?\b", text)}
    next_week = bool(re.search(r"\bnächste\w* woche\b", text))
    found = next_days(weekdays, current, today, next_week)
    if "übermorgen" in text:
        found.add(today + dt.timedelta(2))
    elif not weekdays and re.search(r"(?<!am )(?<!guten )\bmorgen\b", text):
        found.add(today + dt.timedelta(1))
    return found, weekdays


def read_time(text: str, current: dt.datetime, today: dt.date) -> NamedTime:
    """The appointment a statement names. An explicit date always counts as it was said."""
    text = text.lower()
    contrast = bool(_CONTRAST.search(text))
    days, weekdays = _relative_days(text, current.date(), today)
    times, rest = _take_times(text)
    dates, wrong, rest = _take_dates(rest, current.date(), today)
    wrong = wrong or bool(_LIMIT.search(text) or _UNTIL.search(_SEE_YOU.sub(" ", text)))
    words = re.findall(r"[a-zäöüß]+", rest)
    leftover = bool(re.search(r"\d", rest)) or any(
        _word_number(word) is not None for word in words if word not in ("ein", "eine")
    )
    return settle(Parts(times, dates, days, weekdays, wrong, leftover, contrast), current)


def slot_words(slot: dt.datetime) -> str:
    """The appointment as it is spoken, from a time in the campaign's time zone."""
    day, month = DAYS[slot.weekday()].capitalize(), MONTHS[slot.month - 1].capitalize()
    clock = f"{slot.hour} Uhr" + (f" {slot.minute:02}" if slot.minute else "")
    zone = "Sommerzeit" if slot.dst() else "Zeit"
    return f"{day}, der {slot.day}. {month} {slot.year}, um {clock} mitteleuropäischer {zone}"


def price_words(low_cents: int, high_cents: int) -> str:
    low, high = (divmod(cents, 100) for cents in (low_cents, high_cents))
    return " bis ".join(f"{euros} Euro {cents:02}" for euros, cents in (low, high))


_OFFER_ASIDE = r"(?:(?:genau|eigentlich|denn|so|überhaupt|bitte|uns|mir) )*"
_BELLA = r"bell\w*(?:\W+(?:und )?\w+)?"
_OFFER_ENDS = r"(?=\W*(?:$|[.?!]))"
# "Was macht Bella&Bona?". "Was machen Sie mit den Resten?" is about something else.
_ASKS_OFFER = re.compile(
    rf"\bwas {_OFFER_ASIDE}"
    r"(?:macht|machen|bietet|bieten|verkauft|verkaufen|liefert|liefern|tun|tut)"
    rf" (?:sie|{_BELLA}|(?:die|ihre?) (?:firma|unternehmen))"
    rf"(?: (?:genau|eigentlich|denn|so|überhaupt|uns|an))*{_OFFER_ENDS}"
    r"|\bwelche(?:n|s)? (?:leistung|leistungen|service|services|angebote?|produkte?)"
    rf" (?:bieten|haben|verkaufen) sie(?: (?:genau|eigentlich|denn|uns|an))*{_OFFER_ENDS}"
    rf"|\bwas (?:genau |eigentlich )?ist (?:{_BELLA}|ihr (?:angebot|service)){_OFFER_ENDS}"
    r"|\b(?:können|könnten|würden) sie (?:mir|uns) (?:bitte )?(?:noch )?"
    r"(?:etwas |ein bisschen |ein paar )?(?:mehr|details?|einzelheiten|informationen)"
    r"(?: (?:details?|informationen|darüber|dazu))?"
    rf" (?:erzählen|sagen|nennen|geben){_OFFER_ENDS}"
    r"|\b(?:erzählen|sagen|nennen|geben) sie (?:mir|uns) (?:bitte )?(?:noch )?"
    r"(?:etwas |ein bisschen |ein paar )?(?:mehr|details?|einzelheiten|informationen)"
    rf"(?: (?:details?|informationen|darüber|dazu))?{_OFFER_ENDS}"
    r"|\b(?:(?:können|könnten|würden) sie|erzählen sie|sagen sie) (?:mir|uns) (?:bitte )?"
    r"(?:etwas |mehr )+(?:über|zu) (?:ihr\w*|das|die|den) (?:angebot|produkte?|service|firma"
    rf"|unternehmen)(?: (?:erzählen|sagen))?{_OFFER_ENDS}",
    re.I,
)
_ASKS = re.compile(
    r"\?|\b(?:wer|wie\w*|wann|wo|woher|womit|wofür|warum|weshalb|ob|welch\w*|wissen|wüsst\w*)\b"
    r"|\b(?:frag\w*|preis\w*|kost\w*|interessier\w*|sie|ihnen|ihr\w*|man)\b"
    r"|\b(?:und|aber|oder|nur)\s\w+\s(?:es|das|wir)\b",
    re.I,
)
_ABOUT_US = re.compile(r"\b(?:wir|uns|unser\w*|ich|mir|bei uns)\b", re.I)
_ASKS_FIRST = re.compile(r"^(?:was|\w+(?:en|n|nd|e)\s(?:wir|ich)|(?:ist|hat|geht|gibt)\s)", re.I)
_STOPGAP = re.compile(r"(?:ja|nein|also|na ja|naja|hm+|äh+m*|genau|gut|nun|ach|okay|ok)", re.I)


def beside_offer_question(text: str) -> str | None:
    """What else was said beside "Was machen Sie?", or None if that was not asked."""
    rest, asked = _ASKS_OFFER.subn(" ", text)
    if not asked:
        return None
    words = re.sub(
        r"\b(?:ja|okay|ok|und|also|aber|entschuldigung|bitte|hallo|ach|oh)\b", " ", rest, flags=re.I
    )
    return re.sub(r"\W+", " ", words).strip()


_QUESTION = re.compile(
    r"^(?:(?:und|aber|okay|ok|ja|gut|also|danke|entschuldigung|bitte)\W+)*"
    r"(?:wer|wie\w*|was|wann|wo|woher|womit|wofür|warum|weshalb|welch\w*|ist|sind|hat|haben|gibt"
    r"|geht|kann|können|könnte\w*|muss|müssen|darf|dürfen|wird|werden|würden|läuft|kostet"
    r"|bieten|liefern|zeigen|geben|sagen|nennen|erzählen|verraten|schicken)\b",
    re.I,
)
_SOMEBODY_ELSE = re.compile(
    r"\b(?:zuständig\w*|verantwortlich\w*|falsch\w*|lieber|stattdessen|kolleg\w*|personal\w*"
    r"|verwaltung|\w*abteilung|chef\w*|\w*leitung|empfang|sekretariat|zentrale|jemand\w*"
    r"|geschäftsführ\w*|ansprechpartner\w*|person)\b",
    re.I,
)
_COURTESY = re.compile(r"(?:danke|vielen dank|entschuldigung|bitte|hallo|guten tag)", re.I)


def only_asks(text: str) -> bool:
    """Whether every part is a question or request, and none of them points to somebody else."""
    parts = [part.strip(" ,") for part in re.split(r"[.?!;]", text)]
    parts = [p for p in parts if p and not _STOPGAP.fullmatch(p) and not _COURTESY.fullmatch(p)]
    asks = bool(parts) and all(_QUESTION.match(part) for part in parts)
    return asks and not _SOMEBODY_ELSE.search(text)


def may_ask(text: str) -> bool:
    """Whether this can be more than an answer about the own office.

    In doubt it can: speech recognition loses question marks. So every part must speak about
    "us", and none may address the caller or begin like a question.
    """
    parts = [part.strip() for part in re.split(r"[.!;,:]", text)]
    parts = [part for part in parts if part and not _STOPGAP.fullmatch(part)]
    return bool(_ASKS.search(text)) or not all(
        _ABOUT_US.search(part) and not _ASKS_FIRST.match(part) for part in parts
    )
