"""Read plain English statements with fixed rules. The same questions as in german.py."""

import datetime as dt
import re

from .headcount import Places, people_on_site, without_years
from .named_time import NamedTime, Parts, next_date, next_days, settle

_NEVER = r"(?:do not|don't|never|please not)"
_CALL = r"(?:call|conversation|phone call|line)"
_STAY = re.compile(
    rf"\b{_NEVER}\s(?:\w+\s){{0,2}}(?:hang up|disconnect"
    rf"|(?:end|finish|stop|cut off|leave) (?:the|this|our) {_CALL})(?: (?:yet|now|on me))*\b"
    rf"|\blet(?:'s| us) not (?:hang up|(?:end|finish|stop) (?:the|this|our) {_CALL})\b"
    r"|\b(?:stay|hold|hang) on the line\b"
    # "I'm not hanging up"
    r"|\b(?:i|we)(?:'m| am|'re| are)?(?: will| wo| did)?(?:n't| not| never)(?: going to| gonna)?"
    rf" (?:hang(?:ing)? up|(?:end|finish|leav|stopp?)(?:e|ing)? (?:the|this|our) {_CALL})\b",
    re.I,
)
_FILLER = re.compile(
    r"\b(?:please|no|wait|just|a|moment|(?:hold|hang) on|yet|now|oh"
    r"|(?:go|carry|keep) (?:on|going|talking)|go ahead|continue)\b",
    re.I,
)
# "Not interested in meat" turns down one thing. Whether more is meant is asked, not assumed.
_IN_ONE_THING = (
    r"(?! in (?:(?:an?|any|the|your|more|hot|cold|own|free) )*(?:meat|fish|pork|beef|breakfasts?"
    r"|dinners?|snacks?|fruit|coffee|drinks?|desserts?|salads?|soups?|sandwich(?:es)?|pizza|sushi"
    r"|vegan|vegetarian|buffets?|events?|canteens?)\b"
    r"(?![^.;!?]*\b(?:or|nor|and) (?:lunch|food|catering|deliver\w*|any\w*)\b))"
)
_REFUSAL = re.compile(
    rf"(?:\bnot|\bnever|n't)\s(?!(?:only|just|merely)\b)(?:\w+\s){{0,2}}interested\b{_IN_ONE_THING}"
    rf"|\bno (?:\w+ )?interest\b{_IN_ONE_THING}"
    r"|\b(?:have|see|got) no need\b"
    r"|\b(?:do not|don't) think\s(?:\w+\s)?(?:we're|we are|i'm|i am)\s(?:\w+\s)?interested\b"
    r"|(?<!\bi )(?<!\bwe )\b(?:do not|don't|never|stop)\s(?:(?:ever|please|you)\s){0,2}"
    r"(?:call|contact|phone|ring|bother|email)(?:ing)?\b"
    # "Don't call before ten" names a time, and "don't call it a canteen" a word.
    r"(?!\s(?:it|that|him|her|them|(?:at )?the (?:door ?)?bell|at the door)\b)"
    r"(?![^.!?]*\b(?:before|until|after|between|on|at|during|today|tomorrow|if|without)\b)"
    r"|(?:\bnot|n't)\s(?:\w+\s)?to be (?:contacted|called|phoned|bothered)\b"
    r"|\b(?:do not|don't) want you to (?:call|contact|phone|ring|bother)\b"
    r"|\b(?:take|remove|delete) (?:me|us|my number|our number) (?:off|from)\b"
    r"|\bleave (?:me|us) alone\b"
    r"|\b(?:end|finish|stop|terminate|close) (?:the|this|our) (?:phone )?(?:call|conversation)\b"
    r"|\b(?:do not|don't) (?:want|wish) to\s(?:\w+\s)?(?:continue|talk|speak|go on|carry on)\b"
    r"|\bhang(?:ing)? up\b"
    r"|^\W*no,? (?:thanks|thank you)\b(?:\W+(?:very much|good ?bye|bye))*\W*$"
    r"|^\W*(?:(?:please )?stop(?: it| now| please| that)*|good ?bye|bye(?: bye)?)\W*$",
    re.I,
)
# "You can record this until we end the call" ends nothing now.
_LATER = re.compile(
    r"\b(?:until|till|before|when|once|after) (?:i|we|you) "
    r"(?:end|finish|stop|close|terminate|hang up)\b[^,.!?]*",
    re.I,
)
_DOUBLE_NEGATIVE = re.compile(
    r"(?:\bnot|n't)\s(?:\w+\s)?that (?:i|we|they|it|there|our)\b[^.!?]{0,20}(?:\bnot|\bno|n't)\b",
    re.I,
)
# "Not interested in a canteen, but delivery would be good" turns down one thing, not the call.
_ONE_THING = re.compile(
    r"\b(?:interested|interest|need) (?:in|for)\b[^.!?]*?(?:[.!?]\s*)?"
    r"\b(?:but|however|though)\b(?P<wish>.*)",
    re.I | re.S,
)
# "No need for breakfast, only for lunch" even names what is wanted. What stands between is only
# the thing: "no interest in this, I'm just in a meeting" is a refusal.
_ONLY_THIS = re.compile(
    r"\b(?:no (?:\w+ )?(?:interest|need)|(?:not|n't) (?:\w+ )?interested) (?:in|for)"
    r"(?: (?!(?:your|this|that|these|it|you|we|i|i'm|we're|is|are|am)\b)\w+){1,3}"
    r",? (?:but )?(?:only|just) (?=(?:in|for) \w)",
    re.I,
)
# "Our canteen is not good enough" is still a canteen, and so is one that closes on Fridays.
_NO_CANTEEN = re.compile(
    r"(?:\bno|\bnot|n't|\bnever|\bwithout)"
    r"(?: (?:longer|have|had|got|offer|any|a|an|our|own|more|staff|company))* canteen\b"
    r"|\bcanteen (?:is|has) (?:now )?(?:gone|been abolished|permanently closed|closed for good)\b"
    r"|\bcanteen (?:was|has been) (?:closed|shut|abolished)\b"
    r"(?! (?:on|at|after|before|every|during|for lunch|today|yesterday)\b)",
    re.I,
)
# Not beside a canteen: then the model has to weigh the two.
_OWN_FOOD = re.compile(
    r"^(?!.*(?:\b(?:canteen|cafeteria|restaurant|nobody|no one|never|not)\b|n't\b))"
    r".*\b(?:bring|take|pack|eat)(?:s|ing)?"
    r" (?:in )?(?:their|our|your|his|her) own (?:\w+ )?(?:lunch|lunches|food|meals?|sandwiches)\b",
    re.I | re.S,
)
_WISH = re.compile(r"\b(?:good|interesting|great|like|love|useful|helpful|works?|suits?)\b", re.I)
_FAREWELL = re.compile(
    r"\b(?:have a )?(?:good|great|nice) (?:day|evening|week|weekend|one)\b", re.I
)

# "Track record" and "for the record" are not about this call.
_RECORDING = re.compile(
    r"\bdo you (?:\w+ )?record\b|\b(?:call|conversation|audio|voice)\b[^.!?]{0,20}"
    r"\b(?:stored|saved)\b|\b(?:save|store) (?:this|that|it)\b"
    r"|\bwant (?:this|that|it) (?:to be )?(?:stored|saved)\b"
    r"|\b(?:recordings?|recorded|recorder|re-record)\b|\b(?:tape|taping|taped)\b|\btranscri\w+"
    r"|(?<!we )(?<!they )\b(?:do not|don't|never|not)\s(?:\w+\s){0,2}record\b"
    r"|\b(?:save|store|keep) (?:(?:this|the|my|our) (?:call|conversation|audio|voice|data)"
    r"|any of (?:this|that|it))\b"
    # "Don't keep anything warm" is about lunch.
    r"|\b(?:save|store|keep) anything\b"
    r"(?! (?:warm|hot|cold|fresh|in (?:the|our|your) (?:fridge|freezer|kitchen))\b)"
    r"|\brecord (?:me|us|this|that|it|the|our|my|what|anything|any)\b|\brecord\W*$",
    re.I,
)
_OTHER_RECORD = re.compile(
    r"\b(?:track|a|on|for the|off the|world) records?\b"
    r"|\b(?:we|they) (?:do not |don't |never )?record\b"
    # What they keep or store themselves: "We don't keep anything in the fridge".
    r"|\b(?:i|we|they) (?:(?:do|can|could|will) not |\w+n't |cannot |never |always |only |just )?"
    r"(?:save|store|keep)\b"
    r"(?! (?:(?:this|the|my) (?:\w+ )?(?:call|conversation|audio|voice)|my data)\b)"
    r"(?:(?!\b(?:you|yours?|record\w*|but|and|so|because|please)\b)[^,.;!?])*"
    # "We don't want to store that in our kitchen."
    r"|\b(?:i|we|they) (?:(?:do not|don't|never) (?:\w+ )?(?:want|like|need|have)"
    r"|(?:would not|wouldn't) (?:want|like)) to (?:save|store|keep) (?:that|this|it|\w*food)"
    r" in (?:the|our|my) (?:\w+ )?(?:kitchen|fridge|freezer|pantry|storeroom)\b",
    re.I,
)
# "I need my manager's approval" is about a purchase.
_CONSENT = re.compile(
    r"\bconsent\b|\bmy (?:permission|approval)\b|\bgive (?:you )?(?:permission|approval)\b", re.I
)
_OTHERS_CONSENT = re.compile(
    r"\bwithout my (?:consent|permission|approval)\b|\bneeds? my approval\b"
    r"|(?<!\bmy )(?<!\bour )\b(?:consent|permission|approval)"
    r"\s(?:from|of|by) (?!me\b|mine\b)\w+(?: \w+)?"
    r"|\b(?:(?!(?:there|that|it|here|what|let)'s)\w+'s?|his|her|their)"
    r" (?:(?!(?:no|my|our|your)\b)\w+ )?(?:consent|permission|approval)\b",
    re.I,
)
_TO_THIS = r"(?: (?:to|with) (?:this|that|it|being recorded))"
_NO_MORE = r"(?: any ?more| any longer)"
_THE_END = r"(?=\W*(?:$|[.,;!?]|(?:now|actually|sorry|please|immediately|at once)\b))"
_MY_YES = r"(?:agreement|consent|permission|approval|yes)"
# Consent taken back without a word about the recording. It is the only thing agreed to so far.
_REVOKES = re.compile(
    # Said by the person and for now: "The landlord revoked our permission" is something else.
    r"(?<!\bif )\b(?:i|we)(?:'d like to| would like to| want to| have to|'m| am| are|'ll| will"
    r"| now| hereby)* (?:revoke|withdraw|retract|take back|revoking|withdrawing|retracting"
    rf"|taking back) (?:my|our) {_MY_YES}"
    rf"(?: to (?:this|that|it|the recording|this call|the call))?{_THE_END}"
    rf"|\b(?:i|we)(?: (?:really|actually))? no longer (?:agree|consent){_TO_THIS}?{_THE_END}"
    rf"|\b(?:i|we) (?:do not|don't) (?:agree|consent){_TO_THIS}?{_NO_MORE}{_TO_THIS}?{_THE_END}",
    re.I,
)
# An order as it stands. "Can you wipe the recording?" is asked about.
_WIPE = re.compile(
    r"(?:^|[.,;:!?]|\bplease\b)\s*wipe (?:the|this|that|my) (?:recording|call|conversation|audio)\b"
    r"(?![^.,;!]*\?)",
    re.I,
)
# Beside words that sound like a withdrawal: approval, the person's own microphone, a short
# pause, or what is to be noted. "Don't record me as the decision maker" is about a note.
_MIXED = re.compile(
    r"\b(?:recording|it|that|this|everything)(?:'s| is| was)(?: (?!not\b|no\b)\w+)?"
    r" (?:fine|okay|ok|good|all right|alright)\b"
    r"|\b(?:my|our) (?:own )?(?:microphone|mic|mike)\b"
    r"|\b(?:i|i'm|i'll|we|we're|we'll|me|us)\b(?:(?!\b(?:you|want|like|prefer)\b)[^.,;!?])*\b(?:microphone|mic|mike)\b"
    r"|\bmut(?:e|ing) (?:me|us|myself|ourselves)\b"
    # "Can you delete that? I meant sixty."
    r"|\b(?:can|could|would|will) you (?:please |just )?(?:delete|erase) (?:that|this|it)\b"
    r"|\brecord (?:me|us|it|that|this|him|her) as (?:an?|the|our|my|your|yes|no)\b"
    r"|\b(?:approval|permission|consent) for"
    r" (?!(?:this|that|it|you|me|any|record\w*|the (?:record\w*|call)|being)\b)",
    re.I,
)
# These may be about the recording or about what was said last, so it is asked.
_MAY_REVOKE = re.compile(
    rf"\b(?:revok|withdraw|retract|cancel|tak)\w* (?:back )?my {_MY_YES}\b"
    r"|\byes\b[^;!?]*\b(?:take|taking) (?:that|it|this) back\b"
    r"|\b(?:i|we) (?:did not|didn't|never) (?:\w+ )?(?:say|said) yes\b"
    r"|\byou (?:do not|don't) have (?:\w+ )?permission\b"
    r"|\b(?:do not|don't) keep (?:this|that|it|any of (?:this|that))\b(?! (?:in|on|at|cold|warm))"
    r"|\b(?:turn|switch|shut) (?:it|that|this) off\b"
    # "I regret saying yes to that", "I take back what I agreed to earlier"
    r"|\b(?:regret\w*|(?:take|took|taking) back|(?:should|would)(?:n't| not| never) have"
    r"|wish (?:i|we)(?: had(?:n't| not| never)?|'d (?:not|never)))\b[^.;!?]*"
    r"\b(?:agree\w*|consent\w*|allow\w*|permi\w+|(?:said|say|saying) yes)\b"
    r"|\b(?:get(?:ting)? rid of|got rid of|scrap|remove|bin|trash|dump|throw away)\b[^.,;!?]*"
    r"\b(?:audio|sound|voice|tape\w*|record\w*)\b"
    r"|\b(?:i|we) (?:do not|don't|did not|didn't|never|cannot|can't)(?: \w+)?"
    r" (?:agreed?|consent(?:ed)?)"
    rf"{_TO_THIS}?{_THE_END}",
    re.I,
)
# Beside "don't call again" this is only a reason for it.
_UNEASY = re.compile(
    r"\b(?:i'm|i am|we're|we are) (?:not|no longer)(?: \w+)? (?:okay|ok|fine|happy|comfortable)"
    rf"{_TO_THIS}{_NO_MORE}?{_THE_END}",
    re.I,
)
# Whose approval is meant is not clear then: "I don't give approval, my boss does."
_OTHER_PEOPLE = re.compile(
    r"\b(?:boss|managers?|management|council|board|landlord|team|colleagues?|directors?|owners?"
    r"|head office)\b",
    re.I,
)
# An order to delete or not to keep something, unless it plainly names a number or food.
_MAY_DELETE = re.compile(
    r"\b(?:delete|erase|destroy)\b[^.,;!?]*\bit\b(?!'| from (?:my|our)\b)"
    r"|\bnothing\b[^.,;!?]* (?:should|must|may|can|shall) be (?:stored|saved|kept)\b"
    # "I want this wiped" does not say what, and "we wipe everything" is about tables.
    r"|(?<!\bi )(?<!\bwe )(?<!\bthey )\bwipe\b[^.,;!?]*"
    r"\b(?:it|that|this|everything|all|data|recording|what (?:i|we))\b(?! down\b)"
    r"|\b(?:i|we)(?:'d| would)? (?:want|like) (?:it|that|this|everything|all of (?:it|that|this))"
    r" (?:to be )?(?:wiped|deleted|erased|destroyed)\b(?! from (?:my|our)\b)"
    r"|\b(?:delete|erase|destroy) (?:that|this)\b"
    r"(?!(?: \w+){0,2} (?:number|figure|date|time|slot|appointment|order)s?\b)"
    r"|(?<!\bi )(?<!\bwe )(?<!\bthey )\b(?:do not|don't|never) (?:save|store|keep) anything\b"
    r"(?! (?:warm|hot|cold|fresh|in (?:the|our|your) (?:fridge|freezer|kitchen))\b)",
    re.I,
)
_YOU_MAY_NOT = re.compile(
    r"\b(?:don't|do not|you (?:can't|cannot|may not|must not|mustn't))\b", re.I
)
_CHANGED_MIND = re.compile(
    r"\b(?:i|we)(?: have|'ve)? changed (?:my|our) minds?(?: about (?:this|that|it))?\b", re.I
)
_MICROPHONE = r"\b(?:microphones?|mics?|mikes?)\b"
_MICROPHONE_OFF = re.compile(
    rf"\b(?:turn|switch|shut|put)(?:ing)?\b[^.!?]*{_MICROPHONE}[^.!?]*\boff\b"
    rf"|\b(?:turn|switch|shut)(?:ing)? (?:off|down) [^.!?]*{_MICROPHONE}"
    rf"|\b(?:mute|stop|disable|close|kill)\b[^.!?]*{_MICROPHONE}"
    rf"|{_MICROPHONE} (?:to be |being )?(?:(?:turned |switched |shut )?off|muted|disabled)\b",
    re.I,
)
_KEEP_ON = re.compile(
    rf"\b{_NEVER}\s(?:\w+\s){{0,2}}(?:(?:turn|switch|shut)\b[^.!?]*\boff|mute|stop|disable)\b", re.I
)
_NO_OBJECTION = re.compile(
    r"\b(?:do not|don't|wouldn't|would not) (?:really )?(?:mind|object)\b"
    r"|\bno (?:problems?|objections?|worries|issues?)\b|\bnothing against\b"
    r"|(?:\bnot|n't) (?:a|any) (?:problem|issue)\b"
    r"|(?:\bnot|n't) object\b"
    r"|\b(?:do not|don't) have (?:any|a) (?:problems?|objections?|issues?)\b",
    re.I,
)
_ENDS = (
    r"stop\w*|delete|erase|destroy|cancel|withdraw\w*|revoke\w*|object|refuse|forbid|pause"
    r"|(?<!the )end|take back|quit|(?:turn|switch|shut|leave)\w*\b[^.!?]*\boff"
)
_STOPS_IT = re.compile(rf"\b(?:{_ENDS})\b", re.I)
_NEGATED = re.compile(r"\b(?:not|never|no|without)\b|n't\b", re.I)
# A "not" ends the recording only as a wish, a ban or an order. "Attendance isn't recorded" is none.
_FORBIDS = re.compile(
    r"\b(?:i|we)(?: really)?(?: do not|(?: would|'d) (?:not|rather not)| don't| wouldn't| won't"
    r"| no longer| never) (?:\w+ )?(?:want|like|agree|consent|wish|allow|permit|be|record)"
    r"|\b(?:you )?(?:may|must|can|should|do)(?: not|n't)\b(?! need)"
    r"|\b(?:don't|cannot|mustn't)\b(?! need)"
    r"(?=[^.!?]*\b(?:record|save|store|keep|tape|permission|consent))"
    r"|^\W*(?:please )?(?:no|not|without|never)\b",
    re.I,
)
_ABOUT_THE_PAST = re.compile(r"\b(?:had|was|were)\b", re.I)
# What the prospect says about the recording, one part of a sentence at a time.
_PART = re.compile(
    r"[.;:!?]|,(?!\s*(?:that|what)\b)|\bbut\b"
    r"|\b(?:and|because|so|until|while)\b(?=\s+(?:i|we|you|they|it|my|our|the)\b)",
    re.I,
)
# "Stop it" beside a word about the recording is about it. "I have to end at three" is not.
_THAT = re.compile(
    # Not "cancel this contract", which names something else.
    rf"\b(?:{_ENDS}) (?:it|everything|all of (?:it|that|this)"
    r"|(?:that|this)(?=\W*$|\s(?:now|please|right|immediately|at|again|and)\b))\b"
    r"|\b(?:turn|switch|shut) (?:it|that|this) off\b|\btake (?:it|that|this) back\b",
    re.I,
)
# Where a company keeps its own data. Without a word about this call it is not about the recording.
_THEIR_DATA = re.compile(
    r"\b(?:save|store|keep)\w* our data\b(?:(?!\byours?\b)[^,.!?])*"
    r"\b(?:cloud|servers?|system|software)\b",
    re.I,
)
# Whole sentences that end the recording if it was the last thing mentioned.
_OBJECTS = re.compile(
    r"(?:(?:no|yes|actually|sorry|well|please) )*"
    r"(?:(?:i|we) (?:object|refuse)(?: to (?:that|it|this))?"
    r"|(?:stop|delete|erase|cancel)(?: now| immediately| at once| right away| please)*)"
)
_POINTS = re.compile(r"\b(?:that|this|it|you)\b", re.I)
_DELETE_ALL = re.compile(
    r"\b(?:delete|erase|destroy)(?: it\b(?!'| from (?:my|our)\b)|\b[^.!?]*"
    r"\b(?:(?:everything|all|data|what (?:i|we))\b"
    # "Delete that last number" names something else.
    rf"|(?:that|this)(?:{_THE_END}|(?= (?:again|at once|immediately|right|for|if|and)\b)"
    r"|(?= (?:whole )?(?:call|conversation|audio|voice)\b))))",
    re.I,
)
# "Yes, just a second" asks for time and agrees to nothing yet.
_WAIT = re.compile(
    r"\b(?:an?|one|two|half an?|another|a few|a couple of) (?:quick |short |little |more )?"
    r"(?:sec(?:ond)?|moment|min(?:ute)?)s?\b|\b(?:hold|hang) on\b|\bbear with (?:me|us)\b|\bwait\b",
    re.I,
)
_YES = re.compile(
    r"\b(?:yes|yeah|yep|yup|sure|certainly|absolutely|definitely|agreed|exactly|of course"
    r"|confirm(?:ed)?|suits (?:me|us)|works for (?:me|us)|that works)\b",
    re.I,
)
# Any doubt, condition, contrast or question makes a yes unclear.
_DOUBT = re.compile(
    r"\?|n't\b|\b(?:no|nope|not|never|but|however|although|maybe|perhaps|possibly|probably"
    r"|rather|instead|if|unless|or|first|later|earlier|think|guess|suppose|believe|hope\w*"
    r"|could|would|should|might|may be|must|have to|need to|let me|moment|wait|check|see"
    r"|depends|before|until|except|provisional\w*|tentative\w*|stop)\b",
    re.I,
)
_POLITE = re.compile(
    r"\bthat(?:'d| would) (?:be (?:fine|great|good|perfect|lovely|ideal)|work|suit)\b", re.I
)
_STRONG_YES = re.compile(r"\bno problem(?: at all)?\b", re.I)
# The words a pure confirmation may contain, besides the appointment itself.
# fmt: off
_AGREEMENT = {
    "yes", "yeah", "yep", "yup", "sure", "certainly", "absolutely", "definitely", "agreed",
    "exactly", "of", "course", "confirm", "confirmed", "i", "we", "that", "this", "the", "it",
    "is", "s", "ll", "works", "work", "suits", "suit", "me", "us", "for", "with", "fine", "good",
    "great", "perfect", "perfectly", "lovely", "ideal", "okay", "ok", "all", "right", "thank",
    "thanks", "you", "very", "much", "please", "date", "time", "slot", "appointment", "day",
    "meeting", "at", "on", "in", "o", "clock", "a", "m", "p", "am", "pm", "and", "past", "half",
    "quarter", "noon", "central", "european", "so", "sounds", "well", "then", "just", "exact",
    "let", "do", "does", "book", "would", "be", "d", "th", "st", "nd", "rd"
}
# fmt: on
# After "May I go on recording?" only these whole sentences are a yes, alone or in a row. A yes
# with anything else beside it, such as an appointment or a condition, is asked about again.
_THE_RECORDING = r"(?:the|this|your) recording"
_GO_ON = r"(?:go|carry|keep)(?: on)?|continue|go ahead and|start"
_WHAT = r"(?: (?:me|us|this|it|that|(?:the|this|our) (?:call|conversation)))?"
_FULL_YES = (
    r"(?:yes|yeah|yep|yup|sure|certainly|absolutely|definitely|of course)"
    rf"|(?:i|we) (?:agree|consent)(?: to {_THE_RECORDING})?|agreed|you have my consent"
    rf"|(?:you (?:may|can) (?:please |still )?)?(?:{_GO_ON}) recording{_WHAT}"
    rf"|(?:you (?:may|can) (?:please |still )?)?continue to record{_WHAT}"
    rf"|you (?:may|can) (?:please |still )?record{_WHAT}"
    rf"|{_THE_RECORDING} is (?:fine|okay|ok|all right|no problem)(?: (?:with|by|for) (?:me|us))?"
    rf"|(?:i m|i am|we re|we are) (?:fine|okay|ok|happy) with {_THE_RECORDING}"
    rf"|(?:i|we) (?:don t|do not) mind {_THE_RECORDING}"
    rf"|(?:i|we) have (?:nothing against|no objections? to|no problem with) {_THE_RECORDING}"
)
_BESIDE_A_YES = (  # Polite and harmless, but too little on its own.
    r"please|thanks|thank you|okay|ok|fine|good|great|perfect|all right|exactly"
    r"|(?:please )?(?:go ahead|go on|continue|carry on|keep going)"
    r"|you (?:may|can) (?:go on|continue)"
    r"|(?:that s |that is |it s |it is )?(?:no|not a) problem(?: at all)?|no objections?"
    r"|(?:that s|that is|it s|it is) (?:perfectly |all )?(?:fine|okay|ok|all right|good)"
    r"(?: (?:with|by|for) (?:me|us))?|that works|(?:i|we) (?:don t|do not) mind"
)
_PERMISSION = re.compile(
    rf"(?:(?:{_BESIDE_A_YES}) )*(?:{_FULL_YES})(?: (?:{_FULL_YES}|{_BESIDE_A_YES}))*"
    # Without the yes, "you can do that" may mean ending the call, which was offered too.
    r"|(?:(?:yes|yeah|yep|yup|sure|certainly|absolutely|definitely|of course) )+"
    r"you (?:may|can)(?: do (?:that|this|it|so))?(?: (?:please|thanks|thank you))*"
)
_IT = r"(?:it|that|this|everything|the recording|recording(?: (?:me|us|this|that|it))?)"
_ASIDE = (
    r"please|thanks|thank you|sorry|well|hm|actually|hold on|wait"
    r"|(?:one|just a|a) moment"
)
_DO_NOT = r"(?:do not|don t)"
_REFUSES = re.compile(
    rf"(?:(?:yes|yeah|sure|okay|ok|agreed|no problem|no|nope|nah|{_ASIDE}) )*(?:"
    rf"(?:i agree to )?stop(?: {_IT})?(?: now)?|(?:delete|erase|wipe|cancel|end) {_IT}"
    rf"|(?:turn|switch) (?:{_IT} off|off {_IT})|leave (?:it|that)"
    rf"|{_DO_NOT}(?: do (?:that|it|this)| record(?: (?:me|us|this|that|it))?)?"
    rf"|(?:i|we) {_DO_NOT} (?:want|like|agree|agree to|consent|consent to)(?: (?:that|this|it))?"
    rf"|(?:i|we) {_DO_NOT} want to be recorded|(?:i d |we d |i would |we would )?rather not"
    r"|(?:better|absolutely|definitely|certainly|please) not|no way)(?: please| thanks)?"
)
_ONLY_NO = re.compile(rf"(?:(?:{_ASIDE}) )*(?:no|nope|nah)(?: (?:no|nope|nah|{_ASIDE}))*")
# These hold a "not" or a "no" without being a no.
_NOT_A_NO = re.compile(
    r"\bnot (?:so |quite |really |entirely )?sure\b|\b(?:don't|do not) (?:really )?know\b"
    r"|\bwhy not\b|\bno idea\b|\bno (?:more |further )?questions\b"
    r"|\b(?:didn't|did not|don't|do not|can't|cannot|couldn't) (?:quite |really )?"
    r"(?:understand|catch|hear|follow)\b",
    re.I,
)
_LOOSE_TIME = re.compile(
    r"\b(?:morning|afternoon|evening|lunchtime|early|late|week|weekend|month|sometime|any ?time"
    r"|whenever|half past|quarter)\b",
    re.I,
)
_NO = re.compile(r"\b(?:no|nope|not|never|bad|unfortunately|afraid)\b|n't\b", re.I)

_UNITS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ORDINALS = [
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
    "eleventh",
    "twelfth",
    "thirteenth",
    "fourteenth",
    "fifteenth",
    "sixteenth",
    "seventeenth",
    "eighteenth",
    "nineteenth",
    "twentieth",
]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]


def _plain(text: str) -> str:
    return text.replace("’", "'")


def after_wish_to_stay(text: str) -> str | None:
    """What is left after "please don't hang up", or None if nobody asked for that."""
    text = _plain(text)
    if not _STAY.search(text):
        return None
    rest = _STAY.sub(" ", text)
    return rest if re.search(r"\w", _FILLER.sub(" ", rest)) else ""


def is_refusal(text: str) -> bool:
    text = _ONLY_THIS.sub(" ", _LATER.sub(" ", _STAY.sub(" ", _plain(text))))
    one = _ONE_THING.search(text)
    if one and _WISH.search(_FAREWELL.sub(" ", one["wish"])) and not _NO.search(one["wish"]):
        text = one["wish"]
    return bool(_REFUSAL.search(text)) and not _DOUBLE_NEGATIVE.search(text)


def brings_own_food(text: str) -> bool:
    """ "Everybody brings their own lunch". The model hears a canteen in it."""
    return bool(_OWN_FOOD.search(_plain(text)))


def has_no_canteen(text: str) -> bool:
    """ "We have no canteen any more". The model hears a canteen in it."""
    return bool(_NO_CANTEEN.search(_plain(text)))


def _mentions_recording(text: str) -> bool:
    text = _OTHERS_CONSENT.sub(" ", _OTHER_RECORD.sub(" ", text))
    return bool(_RECORDING.search(text) or _CONSENT.search(text) or _DELETE_ALL.search(text))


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
    itself = _RECORDING.search(text) or _DELETE_ALL.search(text)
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
    return bool(_MIXED.search(_plain(text)))


def _sounds_withdrawn(text: str) -> bool:
    text = _NO_OBJECTION.sub(" ", _NOT_A_NO.sub(" ", _THEIR_DATA.sub(" ", _plain(text))))
    if _REVOKES.search(text) or _WIPE.search(text):
        return True
    if _MICROPHONE_OFF.search(text):
        return not _KEEP_ON.search(text) and not _ABOUT_THE_PAST.search(text)
    if not _mentions_recording(text) or _maybe_others(text):
        return False
    for part, here, about in _parts(text):
        ends = bool(_STOPS_IT.search(part))
        if ends and not _NEGATED.search(part) and (about or _bare(part)):
            return True  # "You need not stop" is asked about.
        if not ends and _FORBIDS.search(part) and here:
            return True
    return False


def _objects_to_something(text: str) -> bool:
    """A stop or a no beside an approval of the recording. Nobody can be sure what it means."""
    return any(
        _bare(part)
        or _ONLY_NO.fullmatch(" ".join(re.findall(r"\w+", part.lower())))
        or (_STOPS_IT.search(part) and not _NEGATED.search(part))
        or (_FORBIDS.search(part) and _POINTS.search(part))
        for part in _PART.split(text)
    )


def _may_revoke(text: str) -> bool:
    """ "I changed my mind" alone. With "Tuesday is better" it is about something else."""
    if _MAY_REVOKE.search(text) or _MAY_DELETE.search(text):
        return True
    if _UNEASY.search(text) and not is_refusal(text):
        return True
    if not _CHANGED_MIND.search(text):
        return False
    return all(
        _bare(part)
        or len(re.findall(r"\w+", _FILLER.sub(" ", part))) <= 1
        or _YOU_MAY_NOT.search(part)
        or _STOPS_IT.search(part)
        for part in _PART.split(_CHANGED_MIND.sub(" ", text))
    )


def doubts_recording(text: str) -> bool:
    """Speaks about the recording without agreeing to it and without clearly ending it."""
    text = _plain(text)
    if _sounds_withdrawn(text):
        return _mixed(text)
    if _may_revoke(text):
        return True
    if _mentions_recording(text) and _objects_to_something(_NOT_A_NO.sub(" ", text)):
        return True
    # A polite "okay" beside it does not count: only a sentence that approves of it as a whole.
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return any(_mentions_recording(s) and not agrees_to_recording(s) for s in sentences)


def agrees_to_recording(text: str) -> bool:
    """A full yes to the question whether the recording may go on, and nothing else."""
    words = " ".join(re.findall(r"\w+", _plain(text).lower()))
    return "?" not in text and len(words.split()) <= 18 and bool(_PERMISSION.fullmatch(words))


def refuses_recording(text: str) -> bool:
    """A no to that question, also behind a polite yes: "Yes, stop that".

    Like a yes, it has to be a whole known sentence. Anything else is asked about again.
    """
    parts = [" ".join(re.findall(r"\w+", part.lower())) for part in _PART.split(_plain(text))]
    mixed = _mixed(text)  # "Stop, the recording is okay": then a word on its own is no answer.
    said = any(_REFUSES.fullmatch(part) and not (mixed and " " not in part) for part in parts)
    said = said or (not mixed and _ONLY_NO.fullmatch(" ".join(part for part in parts if part)))
    refused = is_refusal(_NO_OBJECTION.sub(" ", _plain(text)))
    return bool(said or refused or withdraws_recording(text))


def asks_to_wait(text: str) -> bool:
    return bool(_WAIT.search(text))


def is_clear_yes(text: str) -> bool:
    """A short yes without any doubt, condition or question."""
    text = _plain(text)
    if asks_to_wait(text):
        return False
    plain = _STRONG_YES.sub(" ", _POLITE.sub(" ", text))
    return bool(_YES.search(text)) and not _DOUBT.search(plain) and len(text.split()) <= 18


def _only_yes(text: str, known: set[str]) -> bool:
    words = re.findall(r"[a-z]+", _STRONG_YES.sub(" ", _plain(text)).lower())
    return is_clear_yes(text) and all(word in known or _is_number(word) for word in words)


def confirms(text: str) -> bool:
    """A clear yes that says nothing else, apart from repeating the appointment.

    "Yes, that is my job" is a yes to another question, so it must not confirm an appointment.
    """
    return _only_yes(text, _AGREEMENT | {*DAYS, *MONTHS})


def is_no(text: str) -> bool:
    return bool(_NO.search(_plain(text)))


def leaves_time_open(text: str) -> bool:
    """Mentions a day or time too loosely to know which appointment is meant."""
    return bool(_LOOSE_TIME.search(text))


def _is_number(word: str) -> bool:
    return word in _UNITS or word in _TENS or word in _ORDINALS or word in ("hundred", "thousand")


def _ordinals_to_digits(text: str) -> str:
    """ "The twenty-ninth" and "the 29th" both become "the 29th"."""
    for ten, tens in ((20, "twenty"), (30, "thirty")):
        for unit, name in enumerate(_ORDINALS[:9], 1):
            text = re.sub(rf"\b{tens}[- ]{name}\b", f"{ten + unit}th", text)
    text = re.sub(r"\bthirtieth\b", "30th", text)
    for number, name in enumerate(_ORDINALS, 1):
        text = re.sub(rf"\b{name}\b", f"{number}th", text)
    return text


_NUMBER_WORDS = "|".join([*_UNITS, *_TENS, "hundred", "thousand"])
_SPOKEN = re.compile(
    rf"\b(?:an? (?=hundred|thousand))?(?:{_NUMBER_WORDS})"
    rf"(?:(?:[- ]| and )(?:{_NUMBER_WORDS}))*\b"
)


def _words_to_digits(text: str) -> str:
    """ "A hundred and twenty" becomes "120". "Ten thirty" stays two numbers: "10 30"."""

    def read(match: re.Match) -> str:
        numbers, total, part, last = [], 0, 0, 0
        started = False
        for word in re.findall(r"[a-z]+", match[0]):
            if word in ("a", "an", "and"):
                continue
            if word in ("hundred", "thousand"):
                if word == "hundred":
                    part = (part or 1) * 100
                else:
                    total, part = (total + (part or 1)) * 1000, 0
                last, started = 1000, True
                continue
            value = _UNITS.index(word) if word in _UNITS else 20 + 10 * _TENS.index(word)
            joins = last >= 100 or (last >= 20 and 0 < value < 10)
            if started and not joins:
                numbers.append(total + part)
                total = part = 0
            part, last, started = part + value, value, True
        return " ".join(map(str, [*numbers, total + part]))

    return _SPOKEN.sub(read, text)


_PEOPLE = re.compile(
    r" (?:(?:of our|active|full-time|office) )?"
    r"(?:people|persons|employees|staff|colleagues|workers|members|heads)\b"
)
# fmt: off
_ONLY_COUNTS = {
    "we", "are", "re", "there", "it", "is", "s", "that", "about", "around", "roughly", "some",
    "approximately", "nearly", "almost", "over", "more", "than", "of", "us", "here", "in", "the",
    "office", "on", "site", "at", "this", "location", "altogether", "total", "yes", "well",
    "have", "ve", "got", "i", "would", "say", "think", "guess",
}
# fmt: on


_NOT_IN_BETWEEN = r"(?:(?!\b(?:and|but|or|not|nobody|none|no)\b|n't\b)[^.,;:!?\d]){0,40}?"
_AT_HOME = (
    r"(?:\b(?:(?:at|from) home|home office|remote(?:ly)?|on the road|in the field)\b"
    r"|(?:n't|\bnot) (?:here|on site|onsite|in the (?:office|building|house))\b)"
)
_SOME_OF_THEM = r"\b(?:of (?:them|those|these|whom|which)|including)\b"
_PLACES = Places(
    things=re.compile(
        r" (?:(?!(?:in|at|on|and|or|of|from|to|per|for|across|over)\b)\w+ )?"
        r"(?:offices|sites|locations|branches|buildings|floors|stor(?:e?y|ies|eys)|rooms|canteens"
        r"|kitchens|departments|teams|companies|meals|lunches|dishes|menus|orders|shifts"
        r"|caterers|suppliers|providers|restaurants|delivery services|snack bars|bakeries"
        r"|(?:square |kilo)?met(?:er|re)s)\b"
    ),
    away=re.compile(_NOT_IN_BETWEEN + _AT_HOME),
    here=re.compile(_NOT_IN_BETWEEN + r"\b(?:on site|onsite|in the (?:office|building|house))\b"),
    of_them=re.compile(_SOME_OF_THEM),
    just_named=re.compile(_SOME_OF_THEM + r"(?: \w+){0,3} $"),
    share_away=re.compile(
        r"(?:%|\b(?:per ?cent|half|thirds?|quarters?|fifths?|most|many|some)\b)"
        + _NOT_IN_BETWEEN
        + _AT_HOME
    ),
    each=re.compile(r"\b(?:each|per|apiece)\b"),
)


def people_mentioned(text: str) -> set[int]:
    """The people on site, without shares, prices, times of day, years, periods and other things."""
    text = without_years(_words_to_digits(_plain(text).lower()), _PEOPLE, _ONLY_COUNTS)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"\b1\b(?!,\d)", " ", text)  # "We have one canteen."
    text = re.sub(r"\S+\s?(%|per ?cent\b)", r" \1", text)
    text = re.sub(r"[€$£]\s?\d[\d.,]*|\S+\s?(?:€|(?:euros?|(?<!per)(?<!per )cents?)\b)", " ", text)
    text = re.sub(r"\b\d{1,2}(?::\d\d)?\s?(?:[ap]\.?\s?m\b\.?|o'?clock\b)", " ", text)
    text = re.sub(r"\b(?:since|in) (?:19|20)\d\d\b", " ", text)
    text = re.sub(
        r"(?:\S+ (?:to|or|and|of|out of|out of the) )?\S+ (?:working )?"
        r"(?:days?|weeks?|months?|years?|hours?|minutes?|times)\b",
        " ",
        text,
    )
    return people_on_site(text, _PLACES)


_MONTH = "|".join(MONTHS)
_AFTER = r"(?:\s?([ap])\.?\s?m\b\.?)?"
_TIMES = [
    re.compile(rf"\b(?:(half)|(quarter|half) (past|to)) (\d{{1,2}})(?: o'?clock\b)?{_AFTER}"),
    re.compile(r"\b(\d{1,2})(?:[:.](\d\d)| (\d\d))?\s?([ap])\.?\s?m\b\.?"),
    re.compile(r"\b(\d{1,2}) o'?clock\b()()()"),
    re.compile(r"\b(\d{1,2}):(\d\d)\b()()"),
    re.compile(r"\bat (\d{1,2})(?:\.(\d\d)| (\d\d))?\b(?!\d|th\b|[./]\d)()"),
]
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_DATES = [
    re.compile(rf"\b{_DAY}(?: day)?(?: of)? ({_MONTH})\b(?:,? (\d{{4}}))?"),
    re.compile(rf"\b({_MONTH}) (?:the )?{_DAY}\b(?![:.]\d)(?:,? (\d{{4}}))?"),
]
# "Until ten o'clock" is a limit, no appointment.
_LIMIT = re.compile(
    r"\b(?:until|till|by|before|after|from|up to|no later than) (?:about |around )?"
    r"(?:(?:half|quarter)(?: past| to)? \d"
    rf"|\d{{1,2}}(?:[:. ]\d\d)?\s?(?:[ap]\.?\s?m\b|o'?clock\b)|\d{{1,2}}:\d\d|noon\b|midday\b"
    rf"|(?:{'|'.join(DAYS)})\b)|\bat the (?:latest|earliest)\b"
)
_CONTRAST = re.compile(r"\b(?:not|instead|rather|better|prefer)\b|n't\b")


def _take_times(text: str) -> tuple[set[dt.time], str]:
    """Clock times, and the text without them."""
    found = set()

    def add(match: re.Match, hour: int, minute: int, half_day: str | None) -> str:
        if hour > 23 or minute > 59 or (half_day and not 1 <= hour <= 12):
            return match[0]
        if half_day:
            hour = hour % 12 + 12 * (half_day == "p")
        elif 1 <= hour <= 6:
            hour += 12  # Nobody proposes an office appointment at three in the morning.
        found.add(dt.time(hour, minute))
        return " "

    def fraction(match: re.Match) -> str:
        alone, part, side, hour, half_day = match.groups()  # "Half two" is half past two.
        minutes = {"half": 30, "quarter": 15}[alone or part]
        if alone or side == "past":
            return add(match, int(hour), minutes, half_day)
        before = int(hour) - 1 or 12
        if half_day and before == 11:  # "Quarter to twelve p.m." is still in the morning.
            half_day = "a" if half_day == "p" else "p"
        return add(match, before, 60 - minutes, half_day)

    def clock(match: re.Match) -> str:
        hour, minute, later, half_day = match.groups()
        return add(match, int(hour), int(minute or later or 0), half_day)

    text, noon = re.subn(r"\b(?:12 )?(?:noon|midday)\b", " ", text)
    if noon:
        found.add(dt.time(12))
    text = _TIMES[0].sub(fraction, text)
    for pattern in _TIMES[1:]:
        text = pattern.sub(clock, text)
    return found, text


def _take_dates(text: str, current: dt.date, today: dt.date) -> tuple[set[dt.date], bool, str]:
    """Calendar dates, whether one is impossible or incomplete, and the text without them."""
    parts = []
    for pattern in _DATES:
        for first, second, year in pattern.findall(text):
            day, month = (first, second) if first.isdigit() else (second, first)
            parts.append((int(day), MONTHS.index(month) + 1, int(year or 0)))
        text = pattern.sub(" ", text)
    found, wrong = set(), bool(re.search(r"\b\d{1,2}[/.-]\d{1,2}\b", text))  # Day or month first?
    for day, month, year in parts:
        try:
            date = dt.date(year, month, day) if year else next_date(day, month, current, today)
            found.add(date)
        except ValueError:
            wrong = True
    for day in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)\b", text):
        if int(day) == current.day:
            found.add(current)
        else:
            wrong = True  # The month is missing.
    text = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)\b", " ", text)
    # "You may" and "may I" are no month.
    alone = re.sub(r"\b(?:you|i|we|they|it|that) may\b|\bmay (?:i|we)\b", " ", text)
    return found, wrong or bool(re.search(rf"\b(?:{_MONTH})\b", alone)), text


def read_time(text: str, current: dt.datetime, today: dt.date) -> NamedTime:
    """The appointment a statement names. An explicit date always counts as it was said."""
    text = _WAIT.sub(" ", _plain(text).lower())  # "A second" is no second of the month.
    text = _words_to_digits(_ordinals_to_digits(text))
    clock = r"(?:\s?[ap]\.?\s?m\b| o'?clock|[:.]\d)"
    text = re.sub(rf"\b(?:that|this|the) 1\b(?!{clock})", " ", text)  # "That one works."
    weekdays = {n for n, name in enumerate(DAYS) if re.search(rf"\b{name}s?\b", text)}
    next_week = bool(re.search(r"\bnext week\b", text))
    days = next_days(weekdays, current.date(), today, next_week)
    if "day after tomorrow" in text:
        days.add(today + dt.timedelta(2))
    elif "tomorrow" in text:
        days.add(today + dt.timedelta(1))
    times, rest = _take_times(text)
    dates, wrong, rest = _take_dates(rest, current.date(), today)
    parts = Parts(
        times=times,
        dates=dates,
        days=days,
        weekdays=weekdays,
        # "The week after" is too rare to guess which one is meant.
        wrong=wrong or "week after" in text or bool(_LIMIT.search(text)),
        leftover=bool(re.search(r"\d", rest)),
        contrast=bool(_CONTRAST.search(text)),
    )
    return settle(parts, current)


def slot_words(slot: dt.datetime) -> str:
    """The appointment as it is spoken, from a time in the campaign's time zone."""
    hour = slot.hour % 12 or 12
    clock = f"{hour}:{slot.minute:02}" if slot.minute else str(hour)
    half_day = "a.m." if slot.hour < 12 else "p.m."
    clock = "12 noon" if (slot.hour, slot.minute) == (12, 0) else f"{clock} {half_day}"
    day, month = DAYS[slot.weekday()].capitalize(), MONTHS[slot.month - 1].capitalize()
    zone = "Central European Summer Time" if slot.dst() else "Central European Time"
    return f"{day}, {slot.day} {month} {slot.year}, at {clock} {zone}"


def price_words(low_cents: int, high_cents: int) -> str:
    low, high = (divmod(cents, 100) for cents in (low_cents, high_cents))
    return " to ".join(f"{euros} euros {cents:02}" for euros, cents in (low, high))


_OFFER_ENDS = r"(?=\W*(?:$|[.?!]))"
_OFFER_ASIDE = r"(?: (?:exactly|actually|then|really|please|for (?:me|us|companies)))*"
# "What does Bella&Bona do?", also when the name was misheard. "What do you do with leftovers?"
# and "What do we do on Fridays?" are about something else.
_ASKS_OFFER = re.compile(
    r"\bwh(?:at|ich) (?:kind of |sort of )?(?:services?|products?) (?:do|does|can) (?:you|your \w+)"
    rf" (?:provide|offer|sell|deliver|have){_OFFER_ASIDE}{_OFFER_ENDS}"
    r"|\bwhat (?:exactly )?(?:is it (?:that )?|(?:do|does|can) )"
    r"(?!(?:we|i|it|that|this|they|people|employees|an?|the|our|my)\b)(?:\w+\W+){1,4}?"
    rf"(?:do|does|offer|provide|sell|deliver){_OFFER_ASIDE}{_OFFER_ENDS}"
    rf"|\bwhat(?:'s| is) (?:bell\w*(?:\W+\w+){{0,2}}|your (?:company|service|offer)){_OFFER_ENDS}"
    r"|\b(?:(?:can|could|would|will) you )?(?:please )?(?:tell|give) (?:me|us) (?:please )?"
    r"(?:(?:some|a few|a bit|a little|the) )?(?:more )?(?:more|details?|information|info)"
    rf"(?: about (?:it|this|that|you|bell\w*(?:\W+\w+){{0,2}}))?{_OFFER_ASIDE}{_OFFER_ENDS}"
    r"|\b(?:(?:can|could|would|will) you )?(?:please )?(?:tell|show) (?:me|us) (?:please )?"
    r"(?:(?:something|a bit|a little|more) )?about"
    rf" (?:your|the) (?:product|service|company|offer)s?{_OFFER_ASIDE}{_OFFER_ENDS}",
    re.I,
)
_ASKS = re.compile(
    r"\?|\b(?:who|what|how|when|where|why|which|whether|if|wonder\w*|know|tell|you\w*)\b"
    r"|\b(?:question\w*|ask\w*|price\w*|cost\w*|interested)\b"
    r"|\b(?:and|but|or|so)\s(?:do|does|did|is|are|can|could|will|would|have|has|should|may)\b",
    re.I,
)
_ABOUT_US = re.compile(r"\b(?:we|us|our|i|my|we're|i'm)\b", re.I)
_ASKS_FIRST = re.compile(
    r"^(?:do|does|did|is|are|can|could|will|would|have|has|should|may)\s", re.I
)
_STOPGAP = re.compile(r"(?:yes|yeah|no|well|oh|um+|uh+|right|okay|ok|so|actually|usually)", re.I)


def beside_offer_question(text: str) -> str | None:
    """What else was said beside "What do you do?", or None if that was not asked."""
    rest, asked = _ASKS_OFFER.subn(" ", text)
    if not asked:
        return None
    words = re.sub(
        r"\b(?:yes|yeah|okay|ok|so|and|sorry|well|please|but|oh|hello|hi)\b", " ", rest, flags=re.I
    )
    return re.sub(r"\W+", " ", words).strip()


_QUESTION = re.compile(
    r"^(?:(?:and|but|so|okay|ok|yes|well|sorry|thanks|thank you|also|please)\W+)*"
    r"(?:who|what|how|when|where|why|which|whose|do|does|did|is|are|can|could|will|would|have|has"
    r"|should|may|give|show|tell|send)\b",
    re.I,
)
_SOMEBODY_ELSE = re.compile(
    r"\b(?:responsible|in charge|wrong|instead|colleague\w*|hr|human resources|manager\w*|boss"
    r"|department|reception|head office|somebody|someone|anyone|person)\b",
    re.I,
)
_COURTESY = re.compile(r"(?:thanks|thank you|sorry|please|hello|hi)", re.I)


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
