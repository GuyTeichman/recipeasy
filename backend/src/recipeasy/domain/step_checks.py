"""Whether a method step says something a scaled recipe may make wrong (#381): a time, a heat, or an amount.

A step's text is never scaled, so "Bake 30 minutes" and "reserve 120 g" stay as written, and the cook is asked to check
them. A step that says none of these ("Shape into balls") reads the same at any scale, and a warning on it only hides
the others.

What is not plain is flagged: any number at all, in digits or words, and any word for a measure or a time ("a splash",
"overnight"). The few numbers known to be neither (`_NEITHER`: "one at a time", "cut in half", "step 2") are taken out
first, each only where what follows leaves no doubt. English and Hebrew words are read, with the French and German for
the commonest times and measures; digits are read in any language, and a text in another script is always flagged.
"""

import re
import unicodedata

from recipeasy.domain.recipe import Step

__all__ = ['says_time_heat_or_amount']

_END = r'\s{0,3}(?:$|[.,;:!?)\]](?!\d))'  # the clause ends here
_HEB = '\u05d0-\u05ea'


def _hebrew(words: str, prefixes: str = 'ושהבכלמ') -> str:
    """Whole Hebrew words, with up to three of the letters that join on in front ("כשעה", "ובשתי")."""
    return rf'(?<![{_HEB}])[{prefixes}]{{0,3}}(?:{words})(?![{_HEB}])'


_NEITHER = re.compile(
    r'(?i)\bone\s+(?:at\s+a\s+time|by\s+one|another)\b'
    rf'|\b(?:in|into)\s+half(?={_END}|\s+(?:and|then|crossw|lengthw|horizontal|vertical|diagonal))'
    rf'|\bsteps?\s+\d{{1,3}}(?={_END}|\s+(?:and|or|over|into?|to|on|with|again|until|is|mix)\b)'
    + '|'
    + _hebrew('אחת אחת|אחד אחד|כל אחד|כל אחת')
    + '|'
    # Thin, not minutes: the two are spelled alike.
    + _hebrew('(?:פרוס|רצוע|שכב)(?:ות דקות|ה דקה)')
    + '|'
    + _hebrew(rf'שלב(?:ים)? \d{{1,3}}(?={_END})')
)

_NUMBERS = (
    'one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|'
    'eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|dozens?|couple|few|'
    r'several|half|a\s+third|thirds|quarter(?!\s+the\b)|quarters\s+of'
)
_TIMES = (
    'seconds|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|nights?|overnight|morning|evening|'
    'heures?|nuit|jours?|secondes|demi|minuten|stunden?|nacht|tage?'
)
_HEATS = (
    r'temperatures?|degrees?|celsius|fahrenheit|gas\s+mark|'
    r'(?:low|medium|high|gentle|moderate|cool|slow|full|maximum|max|hot|warm|fierce|strong)(?:er|est)?[\s-]{1,3}'
    r'(?:heat|flame|oven|setting)|'
    r'(?:on|to)\s+(?:low|medium|high|full)(?![\s-]{1,3}(?:\w{1,9}[\s-]{1,3})?speed)'
)
_MEASURES = (
    'cups?|cupfuls?|tablespoons?|teaspoons?|tbsps?|tsps?|spoonfuls?|ladlefuls?|handfuls?|grams?|grammes?|kilos?|'
    'kilograms?|lit(?:re|er)s?|millilit(?:re|er)s?|ounces?|pints?|quarts?|gallons?|pounds|inch(?:es)?|'
    'centimet(?:re|er)s?|millimet(?:re|er)s?|cuill[eè]res?|tasses?|pinc[ée]es?|esslöffel|teelöffel|tassen?|prise|'
    # Also a verb, a tool, a cake or a thing already in the bowl: an amount only after an article, or with "of".
    r'(?:an?|another)\s+(?:\w{1,20}\s+)?(?:pinch|dash|splash|glug|knob|drop|pound(?!\s+cake)|egg|yolk)|'
    r'(?:pinch|dash|splash|glug|knob|drop|pound|stick|clove|bunch|sprig|can|tin|jar|packet|bag|bottle|glass)'
    r'(?:e?s)?\s+of'
)
_HEBREW = '|'.join(
    (
        _hebrew(
            'אחת|שתי|שתיים|שניים|שלוש|שלושה|שלשה|שלושת|ארבע|ארבעה|ארבעת|חמש|חמישה|חמשה|חמשת|שש|שישה|ששה|שבע|שבעה|'
            'שמונה|תשע|תשעה|עשר|עשרה|עשרים|שלושים|ארבעים|חמישים|שישים|ששים|שבעים|שמונים|תשעים|מאה|מאתיים|מאות|אלף|'
            'חצי|רבע|רבעי|רבעים|שליש|שלישים|חמישית|שמינית|כמה|מספר|זוג|תריסר'
        ),
        _hebrew('ביצה|חלמון', 'ו'),  # with a ה it is the one already named
        _hebrew('אחד', 'ושבכה'),  # with a ל or a מ it is "to combine"
        _hebrew('שני', 'ושבכלמ'),  # with a ה it is "the other", as in the other side
        _hebrew(
            'שעה|שעת|שעות|שעתיים|שעתים|דקה|דקת|דקות|שנייה|שניה|שניות|יום|ימים|יומיים|יומים|יממה|שבוע|שבועות|שבועיים|'
            'חודש|חודשים|חודשיים|לילה|לילות|בוקר|ערב'
        ),
        _hebrew('טמפרטורה|טמפרטורת|מעלה|מעלות'),
        _hebrew('(?:חום|אש|להבה|תנור) (?:נמוכה?|בינונית?|גבוהה?|קטנה|גדולה|חלשה?|חזקה?|עדינה?|מלאה|חם)'),
        _hebrew(
            'כוס|כוסות|כפית|כפיות|כף(?! עץ)|כפות(?! עץ)|גרם|גרמים|קילו|קילוגרם|ליטר|ליטרים|מיליליטר|סנטימטר|סנטימטרים|'
            'קורט|קמצוץ|חופן|חופנים|צרור|טיפה|טיפות|שן שום|שיני שום'
        ),
    )
)
_SAYS = re.compile(rf'(?i)\b(?:{_NUMBERS}|{_TIMES}|{_HEATS}|{_MEASURES})\b|°|{_HEBREW}')


def _plain(text: str) -> str:
    """The text without its marks (Hebrew points; accents stay on their letters) and with single spaces."""
    composed = unicodedata.normalize('NFC', text)
    return ' '.join(''.join(char for char in composed if unicodedata.category(char) != 'Mn').split())


def _other_script(char: str) -> bool:
    """Whether a letter is of a script whose words are not read here: neither Latin nor Hebrew."""
    return char.isalpha() and not char.isascii() and not unicodedata.name(char, '').startswith(('LATIN', 'HEBREW'))


def says_time_heat_or_amount(step: Step) -> bool:
    """Whether the step says a time, a heat or an amount, in its own fields or its text; true when that is unsure."""
    if step.duration_s is not None or step.temperature is not None:
        return True
    text = _NEITHER.sub(' | ', _plain(step.text))
    # Any numeral of any script, fractions included; then the words.
    return any(char.isnumeric() or _other_script(char) for char in text) or _SAYS.search(text) is not None
