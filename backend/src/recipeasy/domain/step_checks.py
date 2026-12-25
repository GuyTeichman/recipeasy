"""Whether a method step says something a scaled recipe may make wrong (#381): a time, a heat, or an amount.

A step's text is never scaled, so "Bake 30 minutes" and "reserve 120 g" stay as written, and the cook is asked to check
them. A step that says none of these ("Shape into balls") reads the same at any scale, and a warning on it only hides
the others.

What is not plain is flagged: any number at all, in digits or words, and any word for a measure, a vague amount, a time
or a heat ("a splash", "some milk", "overnight", "over low"). The few wordings known to be none of them (`_NEITHER`:
"one at a time", "cut in half", "remove from the heat") are taken out first. The words are English and Hebrew; a text
that shows no sign of being in either is always flagged.
"""

import re
import unicodedata
from functools import lru_cache

from recipeasy.domain.recipe import Step

__all__ = ['says_time_heat_or_amount']

_END = r'\s{0,3}(?:$|[.,;:!?)\]](?!\d))'  # the clause ends here
_HEB = '\u05d0-\u05ea'
_LETTERS = 'ושהבכלמ'  # what joins on in front of a Hebrew word: "כשעה", "ובשתי"


def _prefix(allowed: str) -> str:
    """The letters that may join on in front, in the order Hebrew has them: ו, then ש (or כש), then one of ב, כ, ל, מ,
    or מה, or ה. A ב, כ or ל swallows the ה, so "הבלילה" (the batter) is never ה, ב and "לילה" (night)."""
    and_ = 'ו?' if 'ו' in allowed else ''
    that = ('(?:ש|כש)?' if 'כ' in allowed else 'ש?') if 'ש' in allowed else ''
    last = [letter for letter in 'בכלמ' if letter in allowed]
    last += ['מה'] if 'מ' in allowed and 'ה' in allowed else []
    last += ['ה'] if 'ה' in allowed else []
    return and_ + that + (f'(?:{"|".join(last)})?' if last else '')


def _hebrew(words: str, prefixes: str = _LETTERS) -> str:
    """Whole Hebrew words, with the joining letters `prefixes` allows in front. Not the end of an abbreviation."""
    return rf'(?<![{_HEB}])(?<![{_HEB}][\'"]){_prefix(prefixes)}(?:{words})(?![{_HEB}])'


# --- What is none of them, though its words look it --------------------------------------------

_VESSEL = (
    r'(?:(?:heavy|mixing|frying|serving|heatproof|non|stick|deep|shallow|large|small|clean|dry)[\s-]{1,3}){0,3}'
    r'(?:sized?|bowls?|jugs?|(?:sauce)?pans?|pots?|skillets?|dish(?:es)?|trays?|plates?|sieves?|casseroles?|sided?|'
    r'rimmed|fat|graters?|holes?)\b'
)
_NEITHER = re.compile(
    r'(?i)\b(?:one|(?:a\s+)?(?:little|few|bit)|some)\s+at\s+a\s+time\b'
    r'|\bone\s+(?:by\s+one|another)\b|\blittle\s+by\s+little\b|\bbit\s+by\s+bit\b|\b(?:once|no|any)\s+more\b'
    rf'|\b(?:in|into)\s+half(?={_END}|\s+(?:and|then|crossw|lengthw|horizontal|vertical|diagonal))'
    r'|\bboth\s+(?:sides|ends|hands)\b'
    r'|\bdouble\s+(?:cream|boiler|in\s+(?:size|volume|bulk))\b'
    r'|\b(?:from|off)\s+(?:the\s+)?(?:heat|fire|flame|hob|stove)\b|\bto\s+(?:the\s+)?heat(?=' + _END + r'|\s+and\b)'
    # To heat, not the heat: it opens the sentence, or follows a word that makes it a verb.
    r'|(?:^|[.,;:!?]\s?|\b(?:and|then|or|to|gently|slowly|now|first|meanwhile|just)\s)heat(?=\s)'
    r'|\b(?:low|medium|high|full)(?:[\s-]{1,3}(?:to[\s-]{1,3})?(?:low|medium|high))?[\s-]{1,3}speed\b'
    rf'|\b(?:low|medium|high)[\s-]{{1,3}}{_VESSEL}|'
    + rf'(?<![{_HEB}])ו?ברגע(?=\s?ש)|'
    + '|'.join(
        (
            _hebrew('אחת[ -]אחת|אחד[ -]אחד|כל אחד|כל אחת|מעט[ -]מעט|קצת[ -]קצת|כל עוד|בעוד|בבת אחת|פעם אחת'),
            _hebrew('(?:חותכים|לחתוך|חוצים|לחצות|פורסים|לפרוס|חוצה|חותך) (?:ל?שניים|לשנים|לחצי|לחצאים|לשתיים)'),
            _hebrew('שני (?:ה)?צדדים|שני צדי|שני הצדדים', 'מב'),
            _hebrew('פרוסות ה?דקות|רצועות ה?דקות'),  # thin: in the singular it may be "each slice a minute"
            _hebrew('(?:סוכר|אורז|קמח|צבע) ה?חום|חום[ -](?:בהיר|כהה|זהוב|עמוק)'),  # brown, not heat
            _hebrew('מכבים את ה(?:אש|להבה|חום|תנור)|לכבות את ה(?:אש|להבה|חום|תנור)|מן ה(?:אש|להבה|חום)'),
        )
    )
)
# "The mix from step 2" is a reference; a hob is set to one too.
_STEP = re.compile(
    rf'(?i)\bsteps?\s+\d{{1,3}}(?={_END}|\s+(?:and|or|over|into?|to|on|with|again|until|is|mix)\b)|'
    + _hebrew(rf'(?:שלב|שלבים) \d{{1,3}}(?={_END})')
)
_HOB = re.compile(
    r'(?i)\b(?:cook\w{0,3}|hobs?|induction|stoves?|stovetop|burners?|hotplates?|rings?|dials?|power|heat|simmer\w{0,3}|'
    r'fry\w{0,3}|boil\w{0,3}|setting|set|turn\w{0,3})\b|כיריים|אינדוקציה|כירה|עוצמ|להבה|מבשל|מטגנ|מרתיח|מכוונ'
)

# --- English -----------------------------------------------------------------------------------

_FRACTION = 'half|third|quarter|fifth|sixth|seventh|eighth|ninth|tenth|twelfth'
_NUMBERS = (
    'one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|'
    'eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|dozens?|couple|pairs?|'
    'trio|few|several|both|twice|thrice|double|triple|treble|quadruple|half|'
    rf'(?:an?|last|final)\s+(?:{_FRACTION})|(?:{_FRACTION})s?\s+of|thirds|fifths|sixths|sevenths|eighths|ninths|tenths|'
    r'quarter(?!\s+the\b)'
)
_VAGUE = (
    r'some|more(?!\s+than\b)|plenty|most\s+of|lots?\s+of|an?\s+(?:\w{1,12}\s+)?(?:little|bit|lot|touch)|'
    r'(?:just|with|add|pour|use|in|have|leave)\s+enough|equal\s+parts|extra(?!\s+virgin\b)|as\s+(?:much|many)|amounts?|quantit(?:y|ies)|weights?'
)
_TIMES = (
    r'seconds|secs?|(?:for|in|per|every)\s+a?\s?second|minutes?|mins?|hours?|hourly|hrs?|days?|daily|weeks?|weekend|'
    r'fortnights?|months?|years?|nights?|overnight|tonight|today|tomorrow|mornings?|afternoons?|evenings?|noon|midday|'
    r'midnight|moments?|ages|longer|shorter|awhile|an?\s+(?:\w{1,12}\s+)?while|(?:mon|tues|wednes|thurs|fri|satur|sun)day'
)
_HEATS = (
    r'temps?|temperatures?|degrees?|celsius|fahrenheit|centigrade|gas|heat|flames?|fires?|med|'
    r'(?:on|over|to|at)\s+(?:lo|hi)|med[\s-]{1,3}(?:hi|lo)|low|lowest|medium|high|highest|max|maximum|hottest|coolest|very\s+(?:hot|low|high)|'
    r'(?:hot|warm|cool|slow|moderate|gentle|fierce)[\s,-]{1,3}(?:\w{1,12}[\s,-]{1,3}){0,2}'
    r'(?:ovens?|pans?|oil|skillets?|griddles?|grills?|coals|iron|fire|setting)|(?:full|half|maximum|max)\s+(?:power|blast|gas)'
)
_BY_THE = (
    'pinch|dash|splash|glug|knob|drop|drizzle|squeeze|dollop|hint|smidgen|smidge|sprinkle|sprinkling|dusting|swirl|blob|'
    'slug|shot|scoop|scattering|grind|grinding|twist|lug|sachet|egg|yolk|clove|sprig|rasher|slice'
)
_MEASURES = (
    'cups?|cupfuls?|(?:table|tea|dessert)spoon(?:ful)?s?|tbsps?|tsps?|spoonfuls?|(?:heaped|heaping|level|rounded)\\s+spoons?|'
    r'\w{1,12}(?<!care)(?<!use)(?<!help)(?<!beauti)(?<!color)(?<!colour)(?<!flavor)(?<!flavour)fuls?|'
    'grams?|grammes?|kilos?|kilograms?|kg|mg|lit(?:re|er)s?|millilit(?:re|er)s?|ml|cl|dl|ounces?|oz|lbs?|pints?|quarts?|'
    r'gallons?|pounds|an?\s+(?:\w{1,12}\s+)?pound(?!\s+cake)|inch(?:es)?|cm|mm|centimet(?:re|er)s?|millimet(?:re|er)s?|'
    # Also verbs, tools or things already in the bowl: an amount only after an article, or with "of".
    rf"(?:an?|another)\s+(?:[\w'-]{{1,20}}\s+){{0,3}}(?:{_BY_THE})|"
    rf'(?:{_BY_THE}|spoon|stick|clove|bunch|sprig|can|tin|jar|packet|pack|package|bag|bottle|glass|carton|tub|punnet|'
    r'head|bulb|cube|slice|rasher|strip|wedge|stalk|block|mug|jug|box|tube|portion|serving|batch)(?:e?s)?\s+of|'
    # "A tin tomatoes", "a cinnamon stick"; not the tin a cake is made in.
    r"(?<!line )(?<!lined )(?<!grease )(?<!into )(?<!in )an?\s+(?:[\w'-]{1,20}\s+){0,2}"
    r'(?:tin|can|jar|packet|pack|stick|leaf|sprig|clove|bunch|bulb|head|cube|bottle|carton|tub|sachet)s?\b'
    r'(?![\s-]{1,3}(?:blenders?|mixers?|openers?|liners?|foil|paper|pans?|loaf))|'
    # "A … of" is how much of it, whatever the word.
    r"an?\s+(?:[\w'-]{1,20}\s+){0,2}(?!(?:layers?|sheets?|kind|sort|type|film|bed|piece|back|top|bottom|side|edge)\b)"
    r"[\w'-]{1,20}\s+of"
)

# --- Hebrew: every form (alone, before a noun, plural, with an ending) that is a word of its own -----------------

_LEVEL = (
    'ו?ה?(?:נמוך|נמוכה|בינוני|בינונית|גבוה|גבוהה|קטנה|גדולה|חלש|חלשה|חזק|חזקה|עדין|עדינה|מלאה|חם|חמה|לוהט|לוהטת|'
    'רותח|רותחת)'
)
_HEBREW = '|'.join(
    (
        _hebrew(
            'אחת|שתי|שתים|שתיים|שניים|שנים|שלוש|שלש|שלושה|שלשה|שלושת|שלשת|ארבע|ארבעה|ארבעת|חמש|חמישה|חמשה|חמשת|חמישת|שש|שישה|'
            'ששה|ששת|שישת|שבע|שבעה|שבעת|שמונה|שמנה|שמונת|תשע|תשעה|תשעת|עשר|עשרה|עשרת|עשרות|עשרים|שלושים|שלשים|ארבעים|חמישים|חמשים|שישים|'
            'ששים|שבעים|שמונים|תשעים|מאה|מאת|מאתיים|מאתים|מאות|אלף|אלפיים|אלפים|שניהם|שתיהן|שלושתם|שלושתן|'
            'חצי|חצאי|חצאים|מחצית|שליש|שלישים|רוב|רבע|רבעי|רבעים|'
            '(?:חמיש|שיש|שש|שביע|שמינ|תשיע|עשיר)(?:ית|יות)|פעמיים|פעמים|כפול|כפולה|כפליים|כפלים|ל?הכפיל|מכפיל(?:ים|ה|ות)?|'
            'כמה|מספר|צמד|תריסר|קצת|הרבה|עוד|נוסף|נוספת|נוספים|נוספות|כמות|כמויות|משקל'
        ),
        _hebrew('זוג|זוגות', 'וכש'),  # with a ל and a מ it is "to pour"
        _hebrew('פי|חלק מן|חלק מה[א-ת]{1,12}', 'ו') + '|' + _hebrew('זמן', 'ולהכ'),
        _hebrew('מעט', 'ושהבל'),  # with a כ it is "almost"
        _hebrew('ביצה|ביצת|חלמון|חלבון', 'ו'),  # with a ה it is the one already named
        _hebrew('אחד|אחדים|אחדות', 'ושבכה'),  # with a ל or a מ it is "to combine"
        _hebrew('שני', 'ושבכלמ'),  # with a ה it is "the other", as in the other side
        _hebrew(
            "שעה|שעת|שעות|שעתיים|שעתים|שע'|דקה|דקת|דקות|דקותיים|דקתיים|דק'|שנייה|שניה|שניות|שניית|שנ'|יום|ימים|ימי|יומיים|"
            'יומים|יממה|יממות|שבוע|שבועות|שבועיים|שבת|חודש|חודשים|חודשי|חודשיים|חדש|חדשים|שנה|שנת|שנתיים|לילה|ליל|לילות|'
            'בוקר|צהריים|צהרים|חצות|מחר|מחרת|מחרתיים|רגע|רגעים|רגעי'
        ),
        _hebrew('ערב|מהערב', 'ושהבכ'),  # with a ל or a מ it is "to mix", "mixing"
        _hebrew("טמפרטור(?:ה|ת|ות)|טמפ'?|מעלות|צלזיוס|פרנהייט|עוצמה|עוצמת"),
        _hebrew('חום|אש|להבה|להבות|להבת', 'והבכל'),  # with a מ it is taken off the fire, and with a ש "browned"
        _hebrew(f'(?:מחום|מאש|תנור|מחבת|גריל|שמן|דרגה|דרגת|דרגות) (?:[{_HEB}]{{1,10}} ){{0,2}}{_LEVEL}'),
        _hebrew(f'(?:על|עד) (?:[{_HEB}]{{1,10}} )?(?:ה?(?:נמוך|בינוני|גבוה))'),
        # Without a ב or a ל: "with a spoon", "into the glasses".
        _hebrew('כוס|כוסות|כוסית|כוסיות|כפית|כף(?! עץ)', 'ושכמ'),
        _hebrew(
            'כוסותיים|ספל|ספלים|ספלי|כפיות|כפיתיות|כפיים|'
            "כפות(?! עץ)|כפ'|גרם|גרמים|גר|גר'|ג'|"
            "קילו|קילוגרם|קילוגרמים|ליטר|ליטרים|ל'|"
            '(?:מילי|סנטי|דצי)(?:ליטר|מטר|גרם)(?:ים)?|סנטים?|אונקי(?:ה|ות|ית)|ליבר(?:ה|ות|ת)|'
            # Written with one mark, two, or none.
            '(?:ק["\']?ג|מ["\']ג|מ["\']?ל|ס["\']?מ|מ["\']?מ|ד["\']ל|סמ["\']ק|כ["\'][ספ])|'
            'קורט|קורטוב|קומץ|שלוק|נגיע(?:ה|ת|ות)|קמצוץ|קמצוצי|קמצוצים|חופן|חופנים|חופני|חפנים|חפני|צרור|צרורות|צרורי|טיפה|טיפות|טיפת|טיפונת|'
            "שן שום|שיני שום|אגוד(?:ה|ת|ות)|יחיד(?:ה|ת|ות)|יח'|קצה ה?(?:סכין|כפית)"
        ),
        # Also what something is put into or taken from ("לצנצנת"): an amount when nothing joins on.
        _hebrew(
            "חביל(?:ה|ת|ות)|חפיס(?:ה|ת|ות)|חב'|שקית|שקיות|שקיק|שקיקים|צנצנת|צנצנות|קופס(?:ה|א|ת|אות)|פחית|פחיות|"
            'בקבוק|בקבוקים|בקבוקי|גביע|גביעים|גביעי|מיכל|מיכלים|מיכלי|מכל|קרטון|קרטונים|מקל|מקלות|ענף|ענפים|ענפי|גבעול|'
            'גבעולים|גבעולי|קוביית|קובית',
            'וכ',
        ),
    )
)
_SAYS = re.compile(rf'(?i)\b(?:{_NUMBERS}|{_VAGUE}|{_TIMES}|{_HEATS}|{_MEASURES})\b|°|{_HEBREW}')

# --- Which language ----------------------------------------------------------------------------

# Words that say a text is in English, and are none in German, Dutch, French, Spanish, Italian or Portuguese.
_ENGLISH = re.compile(
    r'(?i)\b(?:the|and|with|until|into|onto|from|then|them|this|that|these|those|together|each|well|off|up|down|out|aside|'
    r'when|if|evenly|gently|slowly|carefully|thoroughly|lightly|through|halfway|before|after|again|immediately|cold|hot|'
    r'smooth|golden|thick|stiff|soft|dough|flour|sugar|eggs?|milk|bowl|stir\w{0,4}|whisk\w{0,3}|knead|bake|'
    r'spread|sprinkle|slice|chop|drain|cool|chill|wash|peel|roll|shape|fold|beat|boil|cover|season|garnish|'
    r'sear|toss|transfer|melt|combine|everything|rinse|wrap|dry|nuts|return|leave|keep|allow|turn|remove|scatter|brush|dust|crush|grate|squeeze|scrape|shake|sift|press|'
    r'mash|finely|roughly|you|your|its|their|by|between|around|mixture|batter|tray|rack|fridge|sides?|onions?|single|layers?|use|blender|blanch|poach|deglaze|braise|steam|reduce|marinate|simmer\w{0,3}|'
    r'overmix|overwork|halve|grease\w{0,1}|whip\w{0,3}|dice|diced|mince\w{0,1}|line|lined|cut|not|tin|tins|cook|fry|'
    r'roast|strain|add|repeat|freeze|enjoy|chilled|rest|'
    r'garlic|cheese|leaves|spoon|foil)\b'
)
# Too short to say, unless every word is one of these: "Serve warm.", "Mix."
_ENGLISH_ONLY = re.compile(
    r'(?i)\W*(?:(?:serve|warm|mix|combine|blend|cook|fry|grill|roast|rest|cut|add|toss|strain|enjoy|repeat|freeze|heat|'
    r'butter|salt|pepper|oil|cream|sauce|cake|in|on|to|over|as|is|it|all|at|once|of|a|or|for|side|top|place|tins?|paste|stock|seal|toast|decorate|vanilla|rice|do|half|serve|blend|grill|oven)\b\W*)+'
)
_WORDS = re.compile(rf'[^\W\d_{_HEB}]{{2,}}')
_HEBREW_LETTER = re.compile(f'[{_HEB}]')


def _other_script(char: str) -> bool:
    """Whether a letter is of a script whose words are not read here: neither Latin nor Hebrew."""
    return char.isalpha() and not char.isascii() and not unicodedata.name(char, '').startswith(('LATIN', 'HEBREW'))


def _readable(text: str) -> bool:
    """Whether the text shows a sign of being in Hebrew or English; true for one with no words."""
    return (
        _HEBREW_LETTER.search(text) is not None
        or _WORDS.search(text) is None
        or _ENGLISH.search(text) is not None
        or _ENGLISH_ONLY.fullmatch(text) is not None
    )


_MARKS = str.maketrans({'״': '"', '“': '"', '”': '"', '׳': "'", '’': "'", '‘': "'", '־': ' '})


def _plain(text: str) -> str:
    """The text without Hebrew points (accents stay on their letters), with plain quotes and single spaces."""
    composed = unicodedata.normalize('NFC', text)
    bare = ''.join(char for char in composed if unicodedata.category(char) not in ('Mn', 'Cf'))
    return ' '.join(bare.translate(_MARKS).replace("''", '"').split())


# A sub-recipe used many times in a tree is scaled each time, its steps the same.
@lru_cache(maxsize=2048)
def _text_says(text: str) -> bool:
    plain = _plain(text)
    if not _readable(plain):
        return True
    if _HOB.search(plain) is None:
        plain = _STEP.sub(' | ', plain)
    plain = _NEITHER.sub(' | ', plain)
    # Any numeral of any script, fractions included; then the words.
    return any(char.isnumeric() or _other_script(char) for char in plain) or _SAYS.search(plain) is not None


def says_time_heat_or_amount(step: Step) -> bool:
    """Whether the step says a time, a heat or an amount, in its own fields or its text; true when that is unsure."""
    return step.duration_s is not None or step.temperature is not None or _text_says(step.text)
