"""The keyboard of THIS PC, read from its layout. **Generated.**

Do not edit. Run `python tools/build_layout_table.py > src/deskrtc/layout.py`
and commit what comes out. `tests/test_keys.py` runs the generator again and
compares, so a hand-written change fails the suite.

Source: us(altgr-intl), model pc105, options ''.
164 characters, 17 dead keys, 439 composed pairs.

The rules that USE these tables are in `keys.py`, and the design is section
24 of the specification.
"""

#: Character to keysym, one call each.
DIRECT = {
    ' ': 0x0020,  # SPACE
    '!': 0x0021,  # EXCLAMATION MARK
    '"': 0x0022,  # QUOTATION MARK
    '#': 0x0023,  # NUMBER SIGN
    '$': 0x0024,  # DOLLAR SIGN
    '%': 0x0025,  # PERCENT SIGN
    '&': 0x0026,  # AMPERSAND
    "'": 0x0027,  # APOSTROPHE
    '(': 0x0028,  # LEFT PARENTHESIS
    ')': 0x0029,  # RIGHT PARENTHESIS
    '*': 0x002a,  # ASTERISK
    '+': 0x002b,  # PLUS SIGN
    ',': 0x002c,  # COMMA
    '-': 0x002d,  # HYPHEN-MINUS
    '.': 0x002e,  # FULL STOP
    '/': 0x002f,  # SOLIDUS
    '0': 0x0030,  # DIGIT ZERO
    '1': 0x0031,  # DIGIT ONE
    '2': 0x0032,  # DIGIT TWO
    '3': 0x0033,  # DIGIT THREE
    '4': 0x0034,  # DIGIT FOUR
    '5': 0x0035,  # DIGIT FIVE
    '6': 0x0036,  # DIGIT SIX
    '7': 0x0037,  # DIGIT SEVEN
    '8': 0x0038,  # DIGIT EIGHT
    '9': 0x0039,  # DIGIT NINE
    ':': 0x003a,  # COLON
    ';': 0x003b,  # SEMICOLON
    '<': 0x003c,  # LESS-THAN SIGN
    '=': 0x003d,  # EQUALS SIGN
    '>': 0x003e,  # GREATER-THAN SIGN
    '?': 0x003f,  # QUESTION MARK
    '@': 0x0040,  # COMMERCIAL AT
    'A': 0x0041,  # LATIN CAPITAL LETTER A
    'B': 0x0042,  # LATIN CAPITAL LETTER B
    'C': 0x0043,  # LATIN CAPITAL LETTER C
    'D': 0x0044,  # LATIN CAPITAL LETTER D
    'E': 0x0045,  # LATIN CAPITAL LETTER E
    'F': 0x0046,  # LATIN CAPITAL LETTER F
    'G': 0x0047,  # LATIN CAPITAL LETTER G
    'H': 0x0048,  # LATIN CAPITAL LETTER H
    'I': 0x0049,  # LATIN CAPITAL LETTER I
    'J': 0x004a,  # LATIN CAPITAL LETTER J
    'K': 0x004b,  # LATIN CAPITAL LETTER K
    'L': 0x004c,  # LATIN CAPITAL LETTER L
    'M': 0x004d,  # LATIN CAPITAL LETTER M
    'N': 0x004e,  # LATIN CAPITAL LETTER N
    'O': 0x004f,  # LATIN CAPITAL LETTER O
    'P': 0x0050,  # LATIN CAPITAL LETTER P
    'Q': 0x0051,  # LATIN CAPITAL LETTER Q
    'R': 0x0052,  # LATIN CAPITAL LETTER R
    'S': 0x0053,  # LATIN CAPITAL LETTER S
    'T': 0x0054,  # LATIN CAPITAL LETTER T
    'U': 0x0055,  # LATIN CAPITAL LETTER U
    'V': 0x0056,  # LATIN CAPITAL LETTER V
    'W': 0x0057,  # LATIN CAPITAL LETTER W
    'X': 0x0058,  # LATIN CAPITAL LETTER X
    'Y': 0x0059,  # LATIN CAPITAL LETTER Y
    'Z': 0x005a,  # LATIN CAPITAL LETTER Z
    '[': 0x005b,  # LEFT SQUARE BRACKET
    '\\': 0x005c,  # REVERSE SOLIDUS
    ']': 0x005d,  # RIGHT SQUARE BRACKET
    '^': 0x005e,  # CIRCUMFLEX ACCENT
    '_': 0x005f,  # LOW LINE
    '`': 0x0060,  # GRAVE ACCENT
    'a': 0x0061,  # LATIN SMALL LETTER A
    'b': 0x0062,  # LATIN SMALL LETTER B
    'c': 0x0063,  # LATIN SMALL LETTER C
    'd': 0x0064,  # LATIN SMALL LETTER D
    'e': 0x0065,  # LATIN SMALL LETTER E
    'f': 0x0066,  # LATIN SMALL LETTER F
    'g': 0x0067,  # LATIN SMALL LETTER G
    'h': 0x0068,  # LATIN SMALL LETTER H
    'i': 0x0069,  # LATIN SMALL LETTER I
    'j': 0x006a,  # LATIN SMALL LETTER J
    'k': 0x006b,  # LATIN SMALL LETTER K
    'l': 0x006c,  # LATIN SMALL LETTER L
    'm': 0x006d,  # LATIN SMALL LETTER M
    'n': 0x006e,  # LATIN SMALL LETTER N
    'o': 0x006f,  # LATIN SMALL LETTER O
    'p': 0x0070,  # LATIN SMALL LETTER P
    'q': 0x0071,  # LATIN SMALL LETTER Q
    'r': 0x0072,  # LATIN SMALL LETTER R
    's': 0x0073,  # LATIN SMALL LETTER S
    't': 0x0074,  # LATIN SMALL LETTER T
    'u': 0x0075,  # LATIN SMALL LETTER U
    'v': 0x0076,  # LATIN SMALL LETTER V
    'w': 0x0077,  # LATIN SMALL LETTER W
    'x': 0x0078,  # LATIN SMALL LETTER X
    'y': 0x0079,  # LATIN SMALL LETTER Y
    'z': 0x007a,  # LATIN SMALL LETTER Z
    '{': 0x007b,  # LEFT CURLY BRACKET
    '|': 0x007c,  # VERTICAL LINE
    '}': 0x007d,  # RIGHT CURLY BRACKET
    '~': 0x007e,  # TILDE
    '¡': 0x00a1,  # INVERTED EXCLAMATION MARK
    '¢': 0x00a2,  # CENT SIGN
    '£': 0x00a3,  # POUND SIGN
    '¤': 0x00a4,  # CURRENCY SIGN
    '¥': 0x00a5,  # YEN SIGN
    '¦': 0x00a6,  # BROKEN BAR
    '§': 0x00a7,  # SECTION SIGN
    '©': 0x00a9,  # COPYRIGHT SIGN
    '«': 0x00ab,  # LEFT-POINTING DOUBLE ANGLE QUOTATION MARK
    '¬': 0x00ac,  # NOT SIGN
    '®': 0x00ae,  # REGISTERED SIGN
    '°': 0x00b0,  # DEGREE SIGN
    '±': 0x00b1,  # PLUS-MINUS SIGN
    '²': 0x00b2,  # SUPERSCRIPT TWO
    '³': 0x00b3,  # SUPERSCRIPT THREE
    'µ': 0x00b5,  # MICRO SIGN
    '¶': 0x00b6,  # PILCROW SIGN
    '·': 0x00b7,  # MIDDLE DOT
    '¹': 0x00b9,  # SUPERSCRIPT ONE
    '»': 0x00bb,  # RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK
    '¼': 0x00bc,  # VULGAR FRACTION ONE QUARTER
    '½': 0x00bd,  # VULGAR FRACTION ONE HALF
    '¾': 0x00be,  # VULGAR FRACTION THREE QUARTERS
    '¿': 0x00bf,  # INVERTED QUESTION MARK
    'Á': 0x00c1,  # LATIN CAPITAL LETTER A WITH ACUTE
    'Ä': 0x00c4,  # LATIN CAPITAL LETTER A WITH DIAERESIS
    'Å': 0x00c5,  # LATIN CAPITAL LETTER A WITH RING ABOVE
    'Æ': 0x00c6,  # LATIN CAPITAL LETTER AE
    'Ç': 0x00c7,  # LATIN CAPITAL LETTER C WITH CEDILLA
    'É': 0x00c9,  # LATIN CAPITAL LETTER E WITH ACUTE
    'Ë': 0x00cb,  # LATIN CAPITAL LETTER E WITH DIAERESIS
    'Í': 0x00cd,  # LATIN CAPITAL LETTER I WITH ACUTE
    'Ï': 0x00cf,  # LATIN CAPITAL LETTER I WITH DIAERESIS
    'Ð': 0x00d0,  # LATIN CAPITAL LETTER ETH
    'Ñ': 0x00d1,  # LATIN CAPITAL LETTER N WITH TILDE
    'Ó': 0x00d3,  # LATIN CAPITAL LETTER O WITH ACUTE
    'Ö': 0x00d6,  # LATIN CAPITAL LETTER O WITH DIAERESIS
    '×': 0x00d7,  # MULTIPLICATION SIGN
    'Ø': 0x00d8,  # LATIN CAPITAL LETTER O WITH STROKE
    'Ú': 0x00da,  # LATIN CAPITAL LETTER U WITH ACUTE
    'Ü': 0x00dc,  # LATIN CAPITAL LETTER U WITH DIAERESIS
    'Þ': 0x00de,  # LATIN CAPITAL LETTER THORN
    'ß': 0x00df,  # LATIN SMALL LETTER SHARP S
    'á': 0x00e1,  # LATIN SMALL LETTER A WITH ACUTE
    'ä': 0x00e4,  # LATIN SMALL LETTER A WITH DIAERESIS
    'å': 0x00e5,  # LATIN SMALL LETTER A WITH RING ABOVE
    'æ': 0x00e6,  # LATIN SMALL LETTER AE
    'ç': 0x00e7,  # LATIN SMALL LETTER C WITH CEDILLA
    'é': 0x00e9,  # LATIN SMALL LETTER E WITH ACUTE
    'ë': 0x00eb,  # LATIN SMALL LETTER E WITH DIAERESIS
    'í': 0x00ed,  # LATIN SMALL LETTER I WITH ACUTE
    'ï': 0x00ef,  # LATIN SMALL LETTER I WITH DIAERESIS
    'ð': 0x00f0,  # LATIN SMALL LETTER ETH
    'ñ': 0x00f1,  # LATIN SMALL LETTER N WITH TILDE
    'ó': 0x00f3,  # LATIN SMALL LETTER O WITH ACUTE
    'ö': 0x00f6,  # LATIN SMALL LETTER O WITH DIAERESIS
    '÷': 0x00f7,  # DIVISION SIGN
    'ø': 0x00f8,  # LATIN SMALL LETTER O WITH STROKE
    'ú': 0x00fa,  # LATIN SMALL LETTER U WITH ACUTE
    'ü': 0x00fc,  # LATIN SMALL LETTER U WITH DIAERESIS
    'þ': 0x00fe,  # LATIN SMALL LETTER THORN
    'Œ': 0x13bc,  # LATIN CAPITAL LIGATURE OE
    'œ': 0x13bd,  # LATIN SMALL LIGATURE OE
    '‘': 0x0ad0,  # LEFT SINGLE QUOTATION MARK
    '’': 0x0ad1,  # RIGHT SINGLE QUOTATION MARK
    '“': 0x0ad2,  # LEFT DOUBLE QUOTATION MARK
    '”': 0x0ad3,  # RIGHT DOUBLE QUOTATION MARK
    '€': 0x20ac,  # EURO SIGN
    '™': 0x0ac9,  # TRADE MARK SIGN
}

#: Name of a dead key to its keysym.
DEAD = {
    'dead_abovedot': 0xfe56,
    'dead_abovering': 0xfe58,
    'dead_acute': 0xfe51,
    'dead_belowdot': 0xfe60,
    'dead_breve': 0xfe55,
    'dead_caron': 0xfe5a,
    'dead_cedilla': 0xfe5b,
    'dead_circumflex': 0xfe52,
    'dead_diaeresis': 0xfe57,
    'dead_doubleacute': 0xfe59,
    'dead_grave': 0xfe50,
    'dead_hook': 0xfe61,
    'dead_horn': 0xfe62,
    'dead_macron': 0xfe54,
    'dead_ogonek': 0xfe5c,
    'dead_stroke': 0xfe63,
    'dead_tilde': 0xfe53,
}

#: Character to the (dead key, base character) pair that types it.
#: Read from /usr/share/X11/locale/en_US.UTF-8/Compose.
COMPOSED = {
    '¯': ('dead_macron', ' '),  # MACRON
    '¸': ('dead_cedilla', ' '),  # CEDILLA
    'À': ('dead_grave', 'A'),  # LATIN CAPITAL LETTER A WITH GRAVE
    'Â': ('dead_circumflex', 'A'),  # LATIN CAPITAL LETTER A WITH CIRCUMFLEX
    'Ã': ('dead_tilde', 'A'),  # LATIN CAPITAL LETTER A WITH TILDE
    'È': ('dead_grave', 'E'),  # LATIN CAPITAL LETTER E WITH GRAVE
    'Ê': ('dead_circumflex', 'E'),  # LATIN CAPITAL LETTER E WITH CIRCUMFLEX
    'Ì': ('dead_grave', 'I'),  # LATIN CAPITAL LETTER I WITH GRAVE
    'Î': ('dead_circumflex', 'I'),  # LATIN CAPITAL LETTER I WITH CIRCUMFLEX
    'Ò': ('dead_grave', 'O'),  # LATIN CAPITAL LETTER O WITH GRAVE
    'Ô': ('dead_circumflex', 'O'),  # LATIN CAPITAL LETTER O WITH CIRCUMFLEX
    'Õ': ('dead_tilde', 'O'),  # LATIN CAPITAL LETTER O WITH TILDE
    'Ù': ('dead_grave', 'U'),  # LATIN CAPITAL LETTER U WITH GRAVE
    'Û': ('dead_circumflex', 'U'),  # LATIN CAPITAL LETTER U WITH CIRCUMFLEX
    'Ý': ('dead_acute', 'Y'),  # LATIN CAPITAL LETTER Y WITH ACUTE
    'à': ('dead_grave', 'a'),  # LATIN SMALL LETTER A WITH GRAVE
    'â': ('dead_circumflex', 'a'),  # LATIN SMALL LETTER A WITH CIRCUMFLEX
    'ã': ('dead_tilde', 'a'),  # LATIN SMALL LETTER A WITH TILDE
    'è': ('dead_grave', 'e'),  # LATIN SMALL LETTER E WITH GRAVE
    'ê': ('dead_circumflex', 'e'),  # LATIN SMALL LETTER E WITH CIRCUMFLEX
    'ì': ('dead_grave', 'i'),  # LATIN SMALL LETTER I WITH GRAVE
    'î': ('dead_circumflex', 'i'),  # LATIN SMALL LETTER I WITH CIRCUMFLEX
    'ò': ('dead_grave', 'o'),  # LATIN SMALL LETTER O WITH GRAVE
    'ô': ('dead_circumflex', 'o'),  # LATIN SMALL LETTER O WITH CIRCUMFLEX
    'õ': ('dead_tilde', 'o'),  # LATIN SMALL LETTER O WITH TILDE
    'ù': ('dead_grave', 'u'),  # LATIN SMALL LETTER U WITH GRAVE
    'û': ('dead_circumflex', 'u'),  # LATIN SMALL LETTER U WITH CIRCUMFLEX
    'ý': ('dead_acute', 'y'),  # LATIN SMALL LETTER Y WITH ACUTE
    'ÿ': ('dead_diaeresis', 'y'),  # LATIN SMALL LETTER Y WITH DIAERESIS
    'Ā': ('dead_macron', 'A'),  # LATIN CAPITAL LETTER A WITH MACRON
    'ā': ('dead_macron', 'a'),  # LATIN SMALL LETTER A WITH MACRON
    'Ă': ('dead_breve', 'A'),  # LATIN CAPITAL LETTER A WITH BREVE
    'ă': ('dead_breve', 'a'),  # LATIN SMALL LETTER A WITH BREVE
    'Ą': ('dead_ogonek', 'A'),  # LATIN CAPITAL LETTER A WITH OGONEK
    'ą': ('dead_ogonek', 'a'),  # LATIN SMALL LETTER A WITH OGONEK
    'Ć': ('dead_acute', 'C'),  # LATIN CAPITAL LETTER C WITH ACUTE
    'ć': ('dead_acute', 'c'),  # LATIN SMALL LETTER C WITH ACUTE
    'Ĉ': ('dead_circumflex', 'C'),  # LATIN CAPITAL LETTER C WITH CIRCUMFLEX
    'ĉ': ('dead_circumflex', 'c'),  # LATIN SMALL LETTER C WITH CIRCUMFLEX
    'Ċ': ('dead_abovedot', 'C'),  # LATIN CAPITAL LETTER C WITH DOT ABOVE
    'ċ': ('dead_abovedot', 'c'),  # LATIN SMALL LETTER C WITH DOT ABOVE
    'Č': ('dead_caron', 'C'),  # LATIN CAPITAL LETTER C WITH CARON
    'č': ('dead_caron', 'c'),  # LATIN SMALL LETTER C WITH CARON
    'Ď': ('dead_caron', 'D'),  # LATIN CAPITAL LETTER D WITH CARON
    'ď': ('dead_caron', 'd'),  # LATIN SMALL LETTER D WITH CARON
    'Đ': ('dead_stroke', 'D'),  # LATIN CAPITAL LETTER D WITH STROKE
    'đ': ('dead_stroke', 'd'),  # LATIN SMALL LETTER D WITH STROKE
    'Ē': ('dead_macron', 'E'),  # LATIN CAPITAL LETTER E WITH MACRON
    'ē': ('dead_macron', 'e'),  # LATIN SMALL LETTER E WITH MACRON
    'Ĕ': ('dead_breve', 'E'),  # LATIN CAPITAL LETTER E WITH BREVE
    'ĕ': ('dead_breve', 'e'),  # LATIN SMALL LETTER E WITH BREVE
    'Ė': ('dead_abovedot', 'E'),  # LATIN CAPITAL LETTER E WITH DOT ABOVE
    'ė': ('dead_abovedot', 'e'),  # LATIN SMALL LETTER E WITH DOT ABOVE
    'Ę': ('dead_ogonek', 'E'),  # LATIN CAPITAL LETTER E WITH OGONEK
    'ę': ('dead_ogonek', 'e'),  # LATIN SMALL LETTER E WITH OGONEK
    'Ě': ('dead_caron', 'E'),  # LATIN CAPITAL LETTER E WITH CARON
    'ě': ('dead_caron', 'e'),  # LATIN SMALL LETTER E WITH CARON
    'Ĝ': ('dead_circumflex', 'G'),  # LATIN CAPITAL LETTER G WITH CIRCUMFLEX
    'ĝ': ('dead_circumflex', 'g'),  # LATIN SMALL LETTER G WITH CIRCUMFLEX
    'Ğ': ('dead_breve', 'G'),  # LATIN CAPITAL LETTER G WITH BREVE
    'ğ': ('dead_breve', 'g'),  # LATIN SMALL LETTER G WITH BREVE
    'Ġ': ('dead_abovedot', 'G'),  # LATIN CAPITAL LETTER G WITH DOT ABOVE
    'ġ': ('dead_abovedot', 'g'),  # LATIN SMALL LETTER G WITH DOT ABOVE
    'Ģ': ('dead_cedilla', 'G'),  # LATIN CAPITAL LETTER G WITH CEDILLA
    'ģ': ('dead_cedilla', 'g'),  # LATIN SMALL LETTER G WITH CEDILLA
    'Ĥ': ('dead_circumflex', 'H'),  # LATIN CAPITAL LETTER H WITH CIRCUMFLEX
    'ĥ': ('dead_circumflex', 'h'),  # LATIN SMALL LETTER H WITH CIRCUMFLEX
    'Ħ': ('dead_stroke', 'H'),  # LATIN CAPITAL LETTER H WITH STROKE
    'ħ': ('dead_stroke', 'h'),  # LATIN SMALL LETTER H WITH STROKE
    'Ĩ': ('dead_tilde', 'I'),  # LATIN CAPITAL LETTER I WITH TILDE
    'ĩ': ('dead_tilde', 'i'),  # LATIN SMALL LETTER I WITH TILDE
    'Ī': ('dead_macron', 'I'),  # LATIN CAPITAL LETTER I WITH MACRON
    'ī': ('dead_macron', 'i'),  # LATIN SMALL LETTER I WITH MACRON
    'Ĭ': ('dead_breve', 'I'),  # LATIN CAPITAL LETTER I WITH BREVE
    'ĭ': ('dead_breve', 'i'),  # LATIN SMALL LETTER I WITH BREVE
    'Į': ('dead_ogonek', 'I'),  # LATIN CAPITAL LETTER I WITH OGONEK
    'į': ('dead_ogonek', 'i'),  # LATIN SMALL LETTER I WITH OGONEK
    'İ': ('dead_abovedot', 'I'),  # LATIN CAPITAL LETTER I WITH DOT ABOVE
    'ı': ('dead_abovedot', 'i'),  # LATIN SMALL LETTER DOTLESS I
    'Ĵ': ('dead_circumflex', 'J'),  # LATIN CAPITAL LETTER J WITH CIRCUMFLEX
    'ĵ': ('dead_circumflex', 'j'),  # LATIN SMALL LETTER J WITH CIRCUMFLEX
    'Ķ': ('dead_cedilla', 'K'),  # LATIN CAPITAL LETTER K WITH CEDILLA
    'ķ': ('dead_cedilla', 'k'),  # LATIN SMALL LETTER K WITH CEDILLA
    'Ĺ': ('dead_acute', 'L'),  # LATIN CAPITAL LETTER L WITH ACUTE
    'ĺ': ('dead_acute', 'l'),  # LATIN SMALL LETTER L WITH ACUTE
    'Ļ': ('dead_cedilla', 'L'),  # LATIN CAPITAL LETTER L WITH CEDILLA
    'ļ': ('dead_cedilla', 'l'),  # LATIN SMALL LETTER L WITH CEDILLA
    'Ľ': ('dead_caron', 'L'),  # LATIN CAPITAL LETTER L WITH CARON
    'ľ': ('dead_caron', 'l'),  # LATIN SMALL LETTER L WITH CARON
    'Ŀ': ('dead_abovedot', 'L'),  # LATIN CAPITAL LETTER L WITH MIDDLE DOT
    'ŀ': ('dead_abovedot', 'l'),  # LATIN SMALL LETTER L WITH MIDDLE DOT
    'Ł': ('dead_stroke', 'L'),  # LATIN CAPITAL LETTER L WITH STROKE
    'ł': ('dead_stroke', 'l'),  # LATIN SMALL LETTER L WITH STROKE
    'Ń': ('dead_acute', 'N'),  # LATIN CAPITAL LETTER N WITH ACUTE
    'ń': ('dead_acute', 'n'),  # LATIN SMALL LETTER N WITH ACUTE
    'Ņ': ('dead_cedilla', 'N'),  # LATIN CAPITAL LETTER N WITH CEDILLA
    'ņ': ('dead_cedilla', 'n'),  # LATIN SMALL LETTER N WITH CEDILLA
    'Ň': ('dead_caron', 'N'),  # LATIN CAPITAL LETTER N WITH CARON
    'ň': ('dead_caron', 'n'),  # LATIN SMALL LETTER N WITH CARON
    'Ō': ('dead_macron', 'O'),  # LATIN CAPITAL LETTER O WITH MACRON
    'ō': ('dead_macron', 'o'),  # LATIN SMALL LETTER O WITH MACRON
    'Ŏ': ('dead_breve', 'O'),  # LATIN CAPITAL LETTER O WITH BREVE
    'ŏ': ('dead_breve', 'o'),  # LATIN SMALL LETTER O WITH BREVE
    'Ő': ('dead_doubleacute', 'O'),  # LATIN CAPITAL LETTER O WITH DOUBLE ACUTE
    'ő': ('dead_doubleacute', 'o'),  # LATIN SMALL LETTER O WITH DOUBLE ACUTE
    'Ŕ': ('dead_acute', 'R'),  # LATIN CAPITAL LETTER R WITH ACUTE
    'ŕ': ('dead_acute', 'r'),  # LATIN SMALL LETTER R WITH ACUTE
    'Ŗ': ('dead_cedilla', 'R'),  # LATIN CAPITAL LETTER R WITH CEDILLA
    'ŗ': ('dead_cedilla', 'r'),  # LATIN SMALL LETTER R WITH CEDILLA
    'Ř': ('dead_caron', 'R'),  # LATIN CAPITAL LETTER R WITH CARON
    'ř': ('dead_caron', 'r'),  # LATIN SMALL LETTER R WITH CARON
    'Ś': ('dead_acute', 'S'),  # LATIN CAPITAL LETTER S WITH ACUTE
    'ś': ('dead_acute', 's'),  # LATIN SMALL LETTER S WITH ACUTE
    'Ŝ': ('dead_circumflex', 'S'),  # LATIN CAPITAL LETTER S WITH CIRCUMFLEX
    'ŝ': ('dead_circumflex', 's'),  # LATIN SMALL LETTER S WITH CIRCUMFLEX
    'Ş': ('dead_cedilla', 'S'),  # LATIN CAPITAL LETTER S WITH CEDILLA
    'ş': ('dead_cedilla', 's'),  # LATIN SMALL LETTER S WITH CEDILLA
    'Š': ('dead_caron', 'S'),  # LATIN CAPITAL LETTER S WITH CARON
    'š': ('dead_caron', 's'),  # LATIN SMALL LETTER S WITH CARON
    'Ţ': ('dead_cedilla', 'T'),  # LATIN CAPITAL LETTER T WITH CEDILLA
    'ţ': ('dead_cedilla', 't'),  # LATIN SMALL LETTER T WITH CEDILLA
    'Ť': ('dead_caron', 'T'),  # LATIN CAPITAL LETTER T WITH CARON
    'ť': ('dead_caron', 't'),  # LATIN SMALL LETTER T WITH CARON
    'Ŧ': ('dead_stroke', 'T'),  # LATIN CAPITAL LETTER T WITH STROKE
    'ŧ': ('dead_stroke', 't'),  # LATIN SMALL LETTER T WITH STROKE
    'Ũ': ('dead_tilde', 'U'),  # LATIN CAPITAL LETTER U WITH TILDE
    'ũ': ('dead_tilde', 'u'),  # LATIN SMALL LETTER U WITH TILDE
    'Ū': ('dead_macron', 'U'),  # LATIN CAPITAL LETTER U WITH MACRON
    'ū': ('dead_macron', 'u'),  # LATIN SMALL LETTER U WITH MACRON
    'Ŭ': ('dead_breve', 'U'),  # LATIN CAPITAL LETTER U WITH BREVE
    'ŭ': ('dead_breve', 'u'),  # LATIN SMALL LETTER U WITH BREVE
    'Ů': ('dead_abovering', 'U'),  # LATIN CAPITAL LETTER U WITH RING ABOVE
    'ů': ('dead_abovering', 'u'),  # LATIN SMALL LETTER U WITH RING ABOVE
    'Ű': ('dead_doubleacute', 'U'),  # LATIN CAPITAL LETTER U WITH DOUBLE ACUTE
    'ű': ('dead_doubleacute', 'u'),  # LATIN SMALL LETTER U WITH DOUBLE ACUTE
    'Ų': ('dead_ogonek', 'U'),  # LATIN CAPITAL LETTER U WITH OGONEK
    'ų': ('dead_ogonek', 'u'),  # LATIN SMALL LETTER U WITH OGONEK
    'Ŵ': ('dead_circumflex', 'W'),  # LATIN CAPITAL LETTER W WITH CIRCUMFLEX
    'ŵ': ('dead_circumflex', 'w'),  # LATIN SMALL LETTER W WITH CIRCUMFLEX
    'Ŷ': ('dead_circumflex', 'Y'),  # LATIN CAPITAL LETTER Y WITH CIRCUMFLEX
    'ŷ': ('dead_circumflex', 'y'),  # LATIN SMALL LETTER Y WITH CIRCUMFLEX
    'Ÿ': ('dead_diaeresis', 'Y'),  # LATIN CAPITAL LETTER Y WITH DIAERESIS
    'Ź': ('dead_acute', 'Z'),  # LATIN CAPITAL LETTER Z WITH ACUTE
    'ź': ('dead_acute', 'z'),  # LATIN SMALL LETTER Z WITH ACUTE
    'Ż': ('dead_abovedot', 'Z'),  # LATIN CAPITAL LETTER Z WITH DOT ABOVE
    'ż': ('dead_abovedot', 'z'),  # LATIN SMALL LETTER Z WITH DOT ABOVE
    'Ž': ('dead_caron', 'Z'),  # LATIN CAPITAL LETTER Z WITH CARON
    'ž': ('dead_caron', 'z'),  # LATIN SMALL LETTER Z WITH CARON
    'ƀ': ('dead_stroke', 'b'),  # LATIN SMALL LETTER B WITH STROKE
    'Ɓ': ('dead_hook', 'B'),  # LATIN CAPITAL LETTER B WITH HOOK
    'Ƈ': ('dead_hook', 'C'),  # LATIN CAPITAL LETTER C WITH HOOK
    'ƈ': ('dead_hook', 'c'),  # LATIN SMALL LETTER C WITH HOOK
    'Ɗ': ('dead_hook', 'D'),  # LATIN CAPITAL LETTER D WITH HOOK
    'Ƒ': ('dead_hook', 'F'),  # LATIN CAPITAL LETTER F WITH HOOK
    'ƒ': ('dead_hook', 'f'),  # LATIN SMALL LETTER F WITH HOOK
    'Ɠ': ('dead_hook', 'G'),  # LATIN CAPITAL LETTER G WITH HOOK
    'Ɨ': ('dead_stroke', 'I'),  # LATIN CAPITAL LETTER I WITH STROKE
    'Ƙ': ('dead_hook', 'K'),  # LATIN CAPITAL LETTER K WITH HOOK
    'ƙ': ('dead_hook', 'k'),  # LATIN SMALL LETTER K WITH HOOK
    'Ɲ': ('dead_hook', 'N'),  # LATIN CAPITAL LETTER N WITH LEFT HOOK
    'Ơ': ('dead_horn', 'O'),  # LATIN CAPITAL LETTER O WITH HORN
    'ơ': ('dead_horn', 'o'),  # LATIN SMALL LETTER O WITH HORN
    'Ƥ': ('dead_hook', 'P'),  # LATIN CAPITAL LETTER P WITH HOOK
    'ƥ': ('dead_hook', 'p'),  # LATIN SMALL LETTER P WITH HOOK
    'Ƭ': ('dead_hook', 'T'),  # LATIN CAPITAL LETTER T WITH HOOK
    'ƭ': ('dead_hook', 't'),  # LATIN SMALL LETTER T WITH HOOK
    'Ư': ('dead_horn', 'U'),  # LATIN CAPITAL LETTER U WITH HORN
    'ư': ('dead_horn', 'u'),  # LATIN SMALL LETTER U WITH HORN
    'Ʋ': ('dead_hook', 'V'),  # LATIN CAPITAL LETTER V WITH HOOK
    'Ƶ': ('dead_stroke', 'Z'),  # LATIN CAPITAL LETTER Z WITH STROKE
    'ƶ': ('dead_stroke', 'z'),  # LATIN SMALL LETTER Z WITH STROKE
    'ƻ': ('dead_stroke', '2'),  # LATIN LETTER TWO WITH STROKE
    'Ǎ': ('dead_caron', 'A'),  # LATIN CAPITAL LETTER A WITH CARON
    'ǎ': ('dead_caron', 'a'),  # LATIN SMALL LETTER A WITH CARON
    'Ǐ': ('dead_caron', 'I'),  # LATIN CAPITAL LETTER I WITH CARON
    'ǐ': ('dead_caron', 'i'),  # LATIN SMALL LETTER I WITH CARON
    'Ǒ': ('dead_caron', 'O'),  # LATIN CAPITAL LETTER O WITH CARON
    'ǒ': ('dead_caron', 'o'),  # LATIN SMALL LETTER O WITH CARON
    'Ǔ': ('dead_caron', 'U'),  # LATIN CAPITAL LETTER U WITH CARON
    'ǔ': ('dead_caron', 'u'),  # LATIN SMALL LETTER U WITH CARON
    'Ǖ': ('dead_macron', 'Ü'),  # LATIN CAPITAL LETTER U WITH DIAERESIS AND MACRON
    'ǖ': ('dead_macron', 'ü'),  # LATIN SMALL LETTER U WITH DIAERESIS AND MACRON
    'Ǘ': ('dead_acute', 'Ü'),  # LATIN CAPITAL LETTER U WITH DIAERESIS AND ACUTE
    'ǘ': ('dead_acute', 'ü'),  # LATIN SMALL LETTER U WITH DIAERESIS AND ACUTE
    'Ǚ': ('dead_caron', 'Ü'),  # LATIN CAPITAL LETTER U WITH DIAERESIS AND CARON
    'ǚ': ('dead_caron', 'ü'),  # LATIN SMALL LETTER U WITH DIAERESIS AND CARON
    'Ǜ': ('dead_grave', 'Ü'),  # LATIN CAPITAL LETTER U WITH DIAERESIS AND GRAVE
    'ǜ': ('dead_grave', 'ü'),  # LATIN SMALL LETTER U WITH DIAERESIS AND GRAVE
    'Ǟ': ('dead_macron', 'Ä'),  # LATIN CAPITAL LETTER A WITH DIAERESIS AND MACRON
    'ǟ': ('dead_macron', 'ä'),  # LATIN SMALL LETTER A WITH DIAERESIS AND MACRON
    'Ǣ': ('dead_macron', 'Æ'),  # LATIN CAPITAL LETTER AE WITH MACRON
    'ǣ': ('dead_macron', 'æ'),  # LATIN SMALL LETTER AE WITH MACRON
    'Ǥ': ('dead_stroke', 'G'),  # LATIN CAPITAL LETTER G WITH STROKE
    'ǥ': ('dead_stroke', 'g'),  # LATIN SMALL LETTER G WITH STROKE
    'Ǧ': ('dead_caron', 'G'),  # LATIN CAPITAL LETTER G WITH CARON
    'ǧ': ('dead_caron', 'g'),  # LATIN SMALL LETTER G WITH CARON
    'Ǩ': ('dead_caron', 'K'),  # LATIN CAPITAL LETTER K WITH CARON
    'ǩ': ('dead_caron', 'k'),  # LATIN SMALL LETTER K WITH CARON
    'Ǫ': ('dead_ogonek', 'O'),  # LATIN CAPITAL LETTER O WITH OGONEK
    'ǫ': ('dead_ogonek', 'o'),  # LATIN SMALL LETTER O WITH OGONEK
    'ǰ': ('dead_caron', 'j'),  # LATIN SMALL LETTER J WITH CARON
    'Ǵ': ('dead_acute', 'G'),  # LATIN CAPITAL LETTER G WITH ACUTE
    'ǵ': ('dead_acute', 'g'),  # LATIN SMALL LETTER G WITH ACUTE
    'Ǹ': ('dead_grave', 'N'),  # LATIN CAPITAL LETTER N WITH GRAVE
    'ǹ': ('dead_grave', 'n'),  # LATIN SMALL LETTER N WITH GRAVE
    'Ǻ': ('dead_acute', 'Å'),  # LATIN CAPITAL LETTER A WITH RING ABOVE AND ACUTE
    'ǻ': ('dead_acute', 'å'),  # LATIN SMALL LETTER A WITH RING ABOVE AND ACUTE
    'Ǽ': ('dead_acute', 'Æ'),  # LATIN CAPITAL LETTER AE WITH ACUTE
    'ǽ': ('dead_acute', 'æ'),  # LATIN SMALL LETTER AE WITH ACUTE
    'Ǿ': ('dead_acute', 'Ø'),  # LATIN CAPITAL LETTER O WITH STROKE AND ACUTE
    'ǿ': ('dead_acute', 'ø'),  # LATIN SMALL LETTER O WITH STROKE AND ACUTE
    'Ȟ': ('dead_caron', 'H'),  # LATIN CAPITAL LETTER H WITH CARON
    'ȟ': ('dead_caron', 'h'),  # LATIN SMALL LETTER H WITH CARON
    'Ȥ': ('dead_hook', 'Z'),  # LATIN CAPITAL LETTER Z WITH HOOK
    'ȥ': ('dead_hook', 'z'),  # LATIN SMALL LETTER Z WITH HOOK
    'Ȧ': ('dead_abovedot', 'A'),  # LATIN CAPITAL LETTER A WITH DOT ABOVE
    'ȧ': ('dead_abovedot', 'a'),  # LATIN SMALL LETTER A WITH DOT ABOVE
    'Ȩ': ('dead_cedilla', 'E'),  # LATIN CAPITAL LETTER E WITH CEDILLA
    'ȩ': ('dead_cedilla', 'e'),  # LATIN SMALL LETTER E WITH CEDILLA
    'Ȫ': ('dead_macron', 'Ö'),  # LATIN CAPITAL LETTER O WITH DIAERESIS AND MACRON
    'ȫ': ('dead_macron', 'ö'),  # LATIN SMALL LETTER O WITH DIAERESIS AND MACRON
    'Ȯ': ('dead_abovedot', 'O'),  # LATIN CAPITAL LETTER O WITH DOT ABOVE
    'ȯ': ('dead_abovedot', 'o'),  # LATIN SMALL LETTER O WITH DOT ABOVE
    'Ȳ': ('dead_macron', 'Y'),  # LATIN CAPITAL LETTER Y WITH MACRON
    'ȳ': ('dead_macron', 'y'),  # LATIN SMALL LETTER Y WITH MACRON
    'ȷ': ('dead_abovedot', 'j'),  # LATIN SMALL LETTER DOTLESS J
    'Ⱥ': ('dead_stroke', 'A'),  # LATIN CAPITAL LETTER A WITH STROKE
    'Ȼ': ('dead_stroke', 'C'),  # LATIN CAPITAL LETTER C WITH STROKE
    'ȼ': ('dead_stroke', 'c'),  # LATIN SMALL LETTER C WITH STROKE
    'Ƀ': ('dead_stroke', 'B'),  # LATIN CAPITAL LETTER B WITH STROKE
    'Ʉ': ('dead_stroke', 'U'),  # LATIN CAPITAL LETTER U BAR
    'Ɇ': ('dead_stroke', 'E'),  # LATIN CAPITAL LETTER E WITH STROKE
    'ɇ': ('dead_stroke', 'e'),  # LATIN SMALL LETTER E WITH STROKE
    'Ɉ': ('dead_stroke', 'J'),  # LATIN CAPITAL LETTER J WITH STROKE
    'ɉ': ('dead_stroke', 'j'),  # LATIN SMALL LETTER J WITH STROKE
    'Ɍ': ('dead_stroke', 'R'),  # LATIN CAPITAL LETTER R WITH STROKE
    'ɍ': ('dead_stroke', 'r'),  # LATIN SMALL LETTER R WITH STROKE
    'Ɏ': ('dead_stroke', 'Y'),  # LATIN CAPITAL LETTER Y WITH STROKE
    'ɏ': ('dead_stroke', 'y'),  # LATIN SMALL LETTER Y WITH STROKE
    'ɓ': ('dead_hook', 'b'),  # LATIN SMALL LETTER B WITH HOOK
    'ɗ': ('dead_hook', 'd'),  # LATIN SMALL LETTER D WITH HOOK
    'ɠ': ('dead_hook', 'g'),  # LATIN SMALL LETTER G WITH HOOK
    'ɦ': ('dead_hook', 'h'),  # LATIN SMALL LETTER H WITH HOOK
    'ɨ': ('dead_stroke', 'i'),  # LATIN SMALL LETTER I WITH STROKE
    'ɱ': ('dead_hook', 'm'),  # LATIN SMALL LETTER M WITH HOOK
    'ɲ': ('dead_hook', 'n'),  # LATIN SMALL LETTER N WITH LEFT HOOK
    'ɼ': ('dead_hook', 'r'),  # LATIN SMALL LETTER R WITH LONG LEG
    'ʂ': ('dead_hook', 's'),  # LATIN SMALL LETTER S WITH HOOK
    'ʉ': ('dead_stroke', 'u'),  # LATIN SMALL LETTER U BAR
    'ʋ': ('dead_hook', 'v'),  # LATIN SMALL LETTER V WITH HOOK
    'ʠ': ('dead_hook', 'q'),  # LATIN SMALL LETTER Q WITH HOOK
    'ˇ': ('dead_caron', ' '),  # CARON
    '˘': ('dead_breve', ' '),  # BREVE
    '˙': ('dead_abovedot', ' '),  # DOT ABOVE
    '˛': ('dead_ogonek', ' '),  # OGONEK
    '˝': ('dead_doubleacute', ' '),  # DOUBLE ACUTE ACCENT
    '̉': ('dead_hook', ' '),  # COMBINING HOOK ABOVE
    '̛': ('dead_horn', ' '),  # COMBINING HORN
    '̣': ('dead_belowdot', ' '),  # COMBINING DOT BELOW
    '̈́': ('dead_diaeresis', "'"),  # COMBINING GREEK DIALYTIKA TONOS
    'ᵽ': ('dead_stroke', 'p'),  # LATIN SMALL LETTER P WITH STROKE
    'Ḃ': ('dead_abovedot', 'B'),  # LATIN CAPITAL LETTER B WITH DOT ABOVE
    'ḃ': ('dead_abovedot', 'b'),  # LATIN SMALL LETTER B WITH DOT ABOVE
    'Ḅ': ('dead_belowdot', 'B'),  # LATIN CAPITAL LETTER B WITH DOT BELOW
    'ḅ': ('dead_belowdot', 'b'),  # LATIN SMALL LETTER B WITH DOT BELOW
    'Ḉ': ('dead_acute', 'Ç'),  # LATIN CAPITAL LETTER C WITH CEDILLA AND ACUTE
    'ḉ': ('dead_acute', 'ç'),  # LATIN SMALL LETTER C WITH CEDILLA AND ACUTE
    'Ḋ': ('dead_abovedot', 'D'),  # LATIN CAPITAL LETTER D WITH DOT ABOVE
    'ḋ': ('dead_abovedot', 'd'),  # LATIN SMALL LETTER D WITH DOT ABOVE
    'Ḍ': ('dead_belowdot', 'D'),  # LATIN CAPITAL LETTER D WITH DOT BELOW
    'ḍ': ('dead_belowdot', 'd'),  # LATIN SMALL LETTER D WITH DOT BELOW
    'Ḑ': ('dead_cedilla', 'D'),  # LATIN CAPITAL LETTER D WITH CEDILLA
    'ḑ': ('dead_cedilla', 'd'),  # LATIN SMALL LETTER D WITH CEDILLA
    'Ḗ': ('dead_macron', 'É'),  # LATIN CAPITAL LETTER E WITH MACRON AND ACUTE
    'ḗ': ('dead_macron', 'é'),  # LATIN SMALL LETTER E WITH MACRON AND ACUTE
    'Ḟ': ('dead_abovedot', 'F'),  # LATIN CAPITAL LETTER F WITH DOT ABOVE
    'ḟ': ('dead_abovedot', 'f'),  # LATIN SMALL LETTER F WITH DOT ABOVE
    'Ḡ': ('dead_macron', 'G'),  # LATIN CAPITAL LETTER G WITH MACRON
    'ḡ': ('dead_macron', 'g'),  # LATIN SMALL LETTER G WITH MACRON
    'Ḣ': ('dead_abovedot', 'H'),  # LATIN CAPITAL LETTER H WITH DOT ABOVE
    'ḣ': ('dead_abovedot', 'h'),  # LATIN SMALL LETTER H WITH DOT ABOVE
    'Ḥ': ('dead_belowdot', 'H'),  # LATIN CAPITAL LETTER H WITH DOT BELOW
    'ḥ': ('dead_belowdot', 'h'),  # LATIN SMALL LETTER H WITH DOT BELOW
    'Ḧ': ('dead_diaeresis', 'H'),  # LATIN CAPITAL LETTER H WITH DIAERESIS
    'ḧ': ('dead_diaeresis', 'h'),  # LATIN SMALL LETTER H WITH DIAERESIS
    'Ḩ': ('dead_cedilla', 'H'),  # LATIN CAPITAL LETTER H WITH CEDILLA
    'ḩ': ('dead_cedilla', 'h'),  # LATIN SMALL LETTER H WITH CEDILLA
    'Ḯ': ('dead_acute', 'Ï'),  # LATIN CAPITAL LETTER I WITH DIAERESIS AND ACUTE
    'ḯ': ('dead_acute', 'ï'),  # LATIN SMALL LETTER I WITH DIAERESIS AND ACUTE
    'Ḱ': ('dead_acute', 'K'),  # LATIN CAPITAL LETTER K WITH ACUTE
    'ḱ': ('dead_acute', 'k'),  # LATIN SMALL LETTER K WITH ACUTE
    'Ḳ': ('dead_belowdot', 'K'),  # LATIN CAPITAL LETTER K WITH DOT BELOW
    'ḳ': ('dead_belowdot', 'k'),  # LATIN SMALL LETTER K WITH DOT BELOW
    'Ḷ': ('dead_belowdot', 'L'),  # LATIN CAPITAL LETTER L WITH DOT BELOW
    'ḷ': ('dead_belowdot', 'l'),  # LATIN SMALL LETTER L WITH DOT BELOW
    'Ḿ': ('dead_acute', 'M'),  # LATIN CAPITAL LETTER M WITH ACUTE
    'ḿ': ('dead_acute', 'm'),  # LATIN SMALL LETTER M WITH ACUTE
    'Ṁ': ('dead_abovedot', 'M'),  # LATIN CAPITAL LETTER M WITH DOT ABOVE
    'ṁ': ('dead_abovedot', 'm'),  # LATIN SMALL LETTER M WITH DOT ABOVE
    'Ṃ': ('dead_belowdot', 'M'),  # LATIN CAPITAL LETTER M WITH DOT BELOW
    'ṃ': ('dead_belowdot', 'm'),  # LATIN SMALL LETTER M WITH DOT BELOW
    'Ṅ': ('dead_abovedot', 'N'),  # LATIN CAPITAL LETTER N WITH DOT ABOVE
    'ṅ': ('dead_abovedot', 'n'),  # LATIN SMALL LETTER N WITH DOT ABOVE
    'Ṇ': ('dead_belowdot', 'N'),  # LATIN CAPITAL LETTER N WITH DOT BELOW
    'ṇ': ('dead_belowdot', 'n'),  # LATIN SMALL LETTER N WITH DOT BELOW
    'Ṍ': ('dead_tilde', 'Ó'),  # LATIN CAPITAL LETTER O WITH TILDE AND ACUTE
    'ṍ': ('dead_tilde', 'ó'),  # LATIN SMALL LETTER O WITH TILDE AND ACUTE
    'Ṏ': ('dead_tilde', 'Ö'),  # LATIN CAPITAL LETTER O WITH TILDE AND DIAERESIS
    'ṏ': ('dead_tilde', 'ö'),  # LATIN SMALL LETTER O WITH TILDE AND DIAERESIS
    'Ṓ': ('dead_macron', 'Ó'),  # LATIN CAPITAL LETTER O WITH MACRON AND ACUTE
    'ṓ': ('dead_macron', 'ó'),  # LATIN SMALL LETTER O WITH MACRON AND ACUTE
    'Ṕ': ('dead_acute', 'P'),  # LATIN CAPITAL LETTER P WITH ACUTE
    'ṕ': ('dead_acute', 'p'),  # LATIN SMALL LETTER P WITH ACUTE
    'Ṗ': ('dead_abovedot', 'P'),  # LATIN CAPITAL LETTER P WITH DOT ABOVE
    'ṗ': ('dead_abovedot', 'p'),  # LATIN SMALL LETTER P WITH DOT ABOVE
    'Ṙ': ('dead_abovedot', 'R'),  # LATIN CAPITAL LETTER R WITH DOT ABOVE
    'ṙ': ('dead_abovedot', 'r'),  # LATIN SMALL LETTER R WITH DOT ABOVE
    'Ṛ': ('dead_belowdot', 'R'),  # LATIN CAPITAL LETTER R WITH DOT BELOW
    'ṛ': ('dead_belowdot', 'r'),  # LATIN SMALL LETTER R WITH DOT BELOW
    'Ṡ': ('dead_abovedot', 'S'),  # LATIN CAPITAL LETTER S WITH DOT ABOVE
    'ṡ': ('dead_abovedot', 's'),  # LATIN SMALL LETTER S WITH DOT ABOVE
    'Ṣ': ('dead_belowdot', 'S'),  # LATIN CAPITAL LETTER S WITH DOT BELOW
    'ṣ': ('dead_belowdot', 's'),  # LATIN SMALL LETTER S WITH DOT BELOW
    'Ṫ': ('dead_abovedot', 'T'),  # LATIN CAPITAL LETTER T WITH DOT ABOVE
    'ṫ': ('dead_abovedot', 't'),  # LATIN SMALL LETTER T WITH DOT ABOVE
    'Ṭ': ('dead_belowdot', 'T'),  # LATIN CAPITAL LETTER T WITH DOT BELOW
    'ṭ': ('dead_belowdot', 't'),  # LATIN SMALL LETTER T WITH DOT BELOW
    'Ṹ': ('dead_tilde', 'Ú'),  # LATIN CAPITAL LETTER U WITH TILDE AND ACUTE
    'ṹ': ('dead_tilde', 'ú'),  # LATIN SMALL LETTER U WITH TILDE AND ACUTE
    'Ṽ': ('dead_tilde', 'V'),  # LATIN CAPITAL LETTER V WITH TILDE
    'ṽ': ('dead_tilde', 'v'),  # LATIN SMALL LETTER V WITH TILDE
    'Ṿ': ('dead_belowdot', 'V'),  # LATIN CAPITAL LETTER V WITH DOT BELOW
    'ṿ': ('dead_belowdot', 'v'),  # LATIN SMALL LETTER V WITH DOT BELOW
    'Ẁ': ('dead_grave', 'W'),  # LATIN CAPITAL LETTER W WITH GRAVE
    'ẁ': ('dead_grave', 'w'),  # LATIN SMALL LETTER W WITH GRAVE
    'Ẃ': ('dead_acute', 'W'),  # LATIN CAPITAL LETTER W WITH ACUTE
    'ẃ': ('dead_acute', 'w'),  # LATIN SMALL LETTER W WITH ACUTE
    'Ẅ': ('dead_diaeresis', 'W'),  # LATIN CAPITAL LETTER W WITH DIAERESIS
    'ẅ': ('dead_diaeresis', 'w'),  # LATIN SMALL LETTER W WITH DIAERESIS
    'Ẇ': ('dead_abovedot', 'W'),  # LATIN CAPITAL LETTER W WITH DOT ABOVE
    'ẇ': ('dead_abovedot', 'w'),  # LATIN SMALL LETTER W WITH DOT ABOVE
    'Ẉ': ('dead_belowdot', 'W'),  # LATIN CAPITAL LETTER W WITH DOT BELOW
    'ẉ': ('dead_belowdot', 'w'),  # LATIN SMALL LETTER W WITH DOT BELOW
    'Ẋ': ('dead_abovedot', 'X'),  # LATIN CAPITAL LETTER X WITH DOT ABOVE
    'ẋ': ('dead_abovedot', 'x'),  # LATIN SMALL LETTER X WITH DOT ABOVE
    'Ẍ': ('dead_diaeresis', 'X'),  # LATIN CAPITAL LETTER X WITH DIAERESIS
    'ẍ': ('dead_diaeresis', 'x'),  # LATIN SMALL LETTER X WITH DIAERESIS
    'Ẏ': ('dead_abovedot', 'Y'),  # LATIN CAPITAL LETTER Y WITH DOT ABOVE
    'ẏ': ('dead_abovedot', 'y'),  # LATIN SMALL LETTER Y WITH DOT ABOVE
    'Ẑ': ('dead_circumflex', 'Z'),  # LATIN CAPITAL LETTER Z WITH CIRCUMFLEX
    'ẑ': ('dead_circumflex', 'z'),  # LATIN SMALL LETTER Z WITH CIRCUMFLEX
    'Ẓ': ('dead_belowdot', 'Z'),  # LATIN CAPITAL LETTER Z WITH DOT BELOW
    'ẓ': ('dead_belowdot', 'z'),  # LATIN SMALL LETTER Z WITH DOT BELOW
    'ẗ': ('dead_diaeresis', 't'),  # LATIN SMALL LETTER T WITH DIAERESIS
    'ẘ': ('dead_abovering', 'w'),  # LATIN SMALL LETTER W WITH RING ABOVE
    'ẙ': ('dead_abovering', 'y'),  # LATIN SMALL LETTER Y WITH RING ABOVE
    'Ạ': ('dead_belowdot', 'A'),  # LATIN CAPITAL LETTER A WITH DOT BELOW
    'ạ': ('dead_belowdot', 'a'),  # LATIN SMALL LETTER A WITH DOT BELOW
    'Ả': ('dead_hook', 'A'),  # LATIN CAPITAL LETTER A WITH HOOK ABOVE
    'ả': ('dead_hook', 'a'),  # LATIN SMALL LETTER A WITH HOOK ABOVE
    'Ấ': ('dead_circumflex', 'Á'),  # LATIN CAPITAL LETTER A WITH CIRCUMFLEX AND ACUTE
    'ấ': ('dead_circumflex', 'á'),  # LATIN SMALL LETTER A WITH CIRCUMFLEX AND ACUTE
    'Ắ': ('dead_breve', 'Á'),  # LATIN CAPITAL LETTER A WITH BREVE AND ACUTE
    'ắ': ('dead_breve', 'á'),  # LATIN SMALL LETTER A WITH BREVE AND ACUTE
    'Ẹ': ('dead_belowdot', 'E'),  # LATIN CAPITAL LETTER E WITH DOT BELOW
    'ẹ': ('dead_belowdot', 'e'),  # LATIN SMALL LETTER E WITH DOT BELOW
    'Ẻ': ('dead_hook', 'E'),  # LATIN CAPITAL LETTER E WITH HOOK ABOVE
    'ẻ': ('dead_hook', 'e'),  # LATIN SMALL LETTER E WITH HOOK ABOVE
    'Ẽ': ('dead_tilde', 'E'),  # LATIN CAPITAL LETTER E WITH TILDE
    'ẽ': ('dead_tilde', 'e'),  # LATIN SMALL LETTER E WITH TILDE
    'Ế': ('dead_circumflex', 'É'),  # LATIN CAPITAL LETTER E WITH CIRCUMFLEX AND ACUTE
    'ế': ('dead_circumflex', 'é'),  # LATIN SMALL LETTER E WITH CIRCUMFLEX AND ACUTE
    'Ỉ': ('dead_hook', 'I'),  # LATIN CAPITAL LETTER I WITH HOOK ABOVE
    'ỉ': ('dead_hook', 'i'),  # LATIN SMALL LETTER I WITH HOOK ABOVE
    'Ị': ('dead_belowdot', 'I'),  # LATIN CAPITAL LETTER I WITH DOT BELOW
    'ị': ('dead_belowdot', 'i'),  # LATIN SMALL LETTER I WITH DOT BELOW
    'Ọ': ('dead_belowdot', 'O'),  # LATIN CAPITAL LETTER O WITH DOT BELOW
    'ọ': ('dead_belowdot', 'o'),  # LATIN SMALL LETTER O WITH DOT BELOW
    'Ỏ': ('dead_hook', 'O'),  # LATIN CAPITAL LETTER O WITH HOOK ABOVE
    'ỏ': ('dead_hook', 'o'),  # LATIN SMALL LETTER O WITH HOOK ABOVE
    'Ố': ('dead_circumflex', 'Ó'),  # LATIN CAPITAL LETTER O WITH CIRCUMFLEX AND ACUTE
    'ố': ('dead_circumflex', 'ó'),  # LATIN SMALL LETTER O WITH CIRCUMFLEX AND ACUTE
    'Ớ': ('dead_horn', 'Ó'),  # LATIN CAPITAL LETTER O WITH HORN AND ACUTE
    'ớ': ('dead_horn', 'ó'),  # LATIN SMALL LETTER O WITH HORN AND ACUTE
    'Ụ': ('dead_belowdot', 'U'),  # LATIN CAPITAL LETTER U WITH DOT BELOW
    'ụ': ('dead_belowdot', 'u'),  # LATIN SMALL LETTER U WITH DOT BELOW
    'Ủ': ('dead_hook', 'U'),  # LATIN CAPITAL LETTER U WITH HOOK ABOVE
    'ủ': ('dead_hook', 'u'),  # LATIN SMALL LETTER U WITH HOOK ABOVE
    'Ứ': ('dead_horn', 'Ú'),  # LATIN CAPITAL LETTER U WITH HORN AND ACUTE
    'ứ': ('dead_horn', 'ú'),  # LATIN SMALL LETTER U WITH HORN AND ACUTE
    'Ỳ': ('dead_grave', 'Y'),  # LATIN CAPITAL LETTER Y WITH GRAVE
    'ỳ': ('dead_grave', 'y'),  # LATIN SMALL LETTER Y WITH GRAVE
    'Ỵ': ('dead_belowdot', 'Y'),  # LATIN CAPITAL LETTER Y WITH DOT BELOW
    'ỵ': ('dead_belowdot', 'y'),  # LATIN SMALL LETTER Y WITH DOT BELOW
    'Ỷ': ('dead_hook', 'Y'),  # LATIN CAPITAL LETTER Y WITH HOOK ABOVE
    'ỷ': ('dead_hook', 'y'),  # LATIN SMALL LETTER Y WITH HOOK ABOVE
    'Ỹ': ('dead_tilde', 'Y'),  # LATIN CAPITAL LETTER Y WITH TILDE
    'ỹ': ('dead_tilde', 'y'),  # LATIN SMALL LETTER Y WITH TILDE
    '⁰': ('dead_circumflex', '0'),  # SUPERSCRIPT ZERO
    '⁴': ('dead_circumflex', '4'),  # SUPERSCRIPT FOUR
    '⁵': ('dead_circumflex', '5'),  # SUPERSCRIPT FIVE
    '⁶': ('dead_circumflex', '6'),  # SUPERSCRIPT SIX
    '⁷': ('dead_circumflex', '7'),  # SUPERSCRIPT SEVEN
    '⁸': ('dead_circumflex', '8'),  # SUPERSCRIPT EIGHT
    '⁹': ('dead_circumflex', '9'),  # SUPERSCRIPT NINE
    '⁺': ('dead_circumflex', '+'),  # SUPERSCRIPT PLUS SIGN
    '⁻': ('dead_circumflex', '-'),  # SUPERSCRIPT MINUS
    '⁼': ('dead_circumflex', '='),  # SUPERSCRIPT EQUALS SIGN
    '⁽': ('dead_circumflex', '('),  # SUPERSCRIPT LEFT PARENTHESIS
    '⁾': ('dead_circumflex', ')'),  # SUPERSCRIPT RIGHT PARENTHESIS
    '₀': ('dead_caron', '0'),  # SUBSCRIPT ZERO
    '₁': ('dead_caron', '1'),  # SUBSCRIPT ONE
    '₂': ('dead_caron', '2'),  # SUBSCRIPT TWO
    '₃': ('dead_caron', '3'),  # SUBSCRIPT THREE
    '₄': ('dead_caron', '4'),  # SUBSCRIPT FOUR
    '₅': ('dead_caron', '5'),  # SUBSCRIPT FIVE
    '₆': ('dead_caron', '6'),  # SUBSCRIPT SIX
    '₇': ('dead_caron', '7'),  # SUBSCRIPT SEVEN
    '₈': ('dead_caron', '8'),  # SUBSCRIPT EIGHT
    '₉': ('dead_caron', '9'),  # SUBSCRIPT NINE
    '₊': ('dead_caron', '+'),  # SUBSCRIPT PLUS SIGN
    '₋': ('dead_caron', '-'),  # SUBSCRIPT MINUS
    '₌': ('dead_caron', '='),  # SUBSCRIPT EQUALS SIGN
    '₍': ('dead_caron', '('),  # SUBSCRIPT LEFT PARENTHESIS
    '₎': ('dead_caron', ')'),  # SUBSCRIPT RIGHT PARENTHESIS
    '≃': ('dead_tilde', '='),  # ASYMPTOTICALLY EQUAL TO
    '≠': ('dead_stroke', '='),  # NOT EQUAL TO
    '≮': ('dead_stroke', '<'),  # NOT LESS-THAN
    '≯': ('dead_stroke', '>'),  # NOT GREATER-THAN
    '≲': ('dead_tilde', '<'),  # LESS-THAN OR EQUIVALENT TO
    '≳': ('dead_tilde', '>'),  # GREATER-THAN OR EQUIVALENT TO
    '⨥': ('dead_belowdot', '+'),  # PLUS SIGN WITH DOT BELOW
    '⨪': ('dead_belowdot', '-'),  # MINUS SIGN WITH DOT BELOW
    '⩦': ('dead_belowdot', '='),  # EQUALS SIGN WITH DOT BELOW
    'Ᵽ': ('dead_stroke', 'P'),  # LATIN CAPITAL LETTER P WITH STROKE
    'ⱥ': ('dead_stroke', 'a'),  # LATIN SMALL LETTER A WITH STROKE
    'Ɱ': ('dead_hook', 'M'),  # LATIN CAPITAL LETTER M WITH HOOK
    'Ⱳ': ('dead_hook', 'W'),  # LATIN CAPITAL LETTER W WITH HOOK
    'ⱳ': ('dead_hook', 'w'),  # LATIN SMALL LETTER W WITH HOOK
}
