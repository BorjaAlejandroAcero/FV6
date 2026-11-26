"""Offline Japanese kana and kanji reading candidates."""
import unicodedata

from .phonetic import Candidate

KANA = dict(zip(
    'あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽゔぁぃぅぇぉ',
    ('a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no '
     'ha hi fu he ho ma mi mu me mo ya yu yo ra ri ru re ro wa o n ga gi gu ge go '
     'za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po vu a i u e o').split(),
    strict=True))
for kana, stem in zip('きしちにひみりぎじぢびぴ', 'ky sh ch ny hy my ry gy j j by py'.split(), strict=True):
    for small, vowel in zip('ゃゅょ', 'auo', strict=True):
        KANA[kana + small] = stem + vowel
KANA.update({'ふぁ': 'fa', 'ふぃ': 'fi', 'ふぇ': 'fe', 'ふぉ': 'fo', 'ちぇ': 'che',
             'しぇ': 'she', 'じぇ': 'je', 'てぃ': 'ti', 'でぃ': 'di', 'うぃ': 'wi',
             'うぇ': 'we', 'うぉ': 'wo', 'つぁ': 'tsa', 'つぃ': 'tsi', 'つぇ': 'tse',
             'つぉ': 'tso', 'ゔぁ': 'va', 'ゔぃ': 'vi', 'ゔぇ': 've', 'ゔぉ': 'vo'})
# Candidates for complete handles only. No guessing across arbitrary kanji compounds.
KANJI_NAMES = {'光': ('ひかり', 'こう'), '空': ('そら', 'くう'),
               '白': ('しろ', 'はく'), '黒': ('くろ', 'こく')}
MACRON = str.maketrans('aiueo', 'āīūēō')


class JapaneseConverter:
    system = 'hepburn'

    def supports(self, language_tag: str) -> bool:
        return language_tag.split('-')[0].lower() == 'ja'

    def convert(self, text: str, language_tag: str) -> tuple[Candidate, ...]:
        text = unicodedata.normalize('NFKC', text).strip()
        if not self.supports(language_tag) or not text:
            return ()
        readings = KANJI_NAMES.get(text, (text,))
        ambiguous = len(readings) > 1
        candidates = {}
        for reading in readings:
            value = self.romanize(reading)
            if value:
                for variant in dict.fromkeys(value):
                    candidates[variant] = Candidate(
                        variant, 'ja-Latn', 'Latn', self.system,
                        'kanji_dictionary' if ambiguous else 'kana_rules',
                        0.35 if ambiguous else 0.75, ambiguous, 'ja-1')
        return tuple(candidates.values())

    @staticmethod
    def romanize(reading: str) -> tuple[str, ...]:
        kana = ''.join(chr(ord(c) - 96) if 'ァ' <= c <= 'ヶ' else c for c in reading)
        output = []
        index = 0
        double = False
        while index < len(kana):
            char = kana[index]
            if char == 'っ':
                if double:
                    return ()
                double = True
                index += 1
                continue
            if char == 'ー' and output and output[-1][-1:] in 'aiueo' and not double:
                output.append(output[-1][-1])
                index += 1
                continue
            pair = kana[index:index + 2]
            if pair in KANA and len(pair) == 2:
                token = KANA[pair]
                index += 2
            elif char in KANA:
                token = KANA[char]
                index += 1
            elif not double and (char in ' -_・。？！☆★~' or char.isascii() and char.isalnum()):
                output.append(' ' if char == '・' else char)
                index += 1
                continue
            else:
                return ()
            if double:
                if token[0] in 'aiueon':
                    return ()
                token = ('t' if token.startswith('ch') else token[0]) + token
                double = False
            if output and output[-1] == 'n' and token[0] in 'aiueoy':
                output.append("'")
            output.append(token)
        if double or not any(char in KANA for char in kana):
            return ()
        full = ''.join(output)
        marked = full
        for long, vowel in (('aa', 'a'), ('uu', 'u'), ('ee', 'e'), ('oo', 'o'), ('ou', 'o')):
            marked = marked.replace(long, vowel.translate(MACRON))
        return full, marked
