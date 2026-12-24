"""Cut text into words for full-text search.

Postgres reads `app/risk/engine.py` as one file name and `riskVeto` as one word, so a search for
"engine" or "veto" would miss them. Here an identifier gives its parts and itself: risk_veto becomes
risk, veto and riskveto. Documents and questions go through the same function.
"""

import re

_TOKEN = re.compile(r"[^\W_]+(?:[-_./:@]+[^\W_]+)*")
_JOINT = re.compile(r"[-_./:@]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# Longer chains are paths and addresses. Nobody types those as one word.
_LONGEST_NAME = 4
# Longer than a SHA-256 in hexadecimal. Such strings are data, and nobody searches for them.
_LONGEST_WORD = 64

# Words that say nothing about the subject. The first list is the one Postgres uses for English. It
# has none for Indonesian, and its Indonesian stemmer would keep "the" and match every document.
_ENGLISH_FILLERS = """
i me my myself we our ours ourselves you your yours yourself yourselves he him his himself she her
hers herself it its itself they them their theirs themselves what which who whom this that these
those am is are was were be been being have has had having do does did doing a an the and but if
or because as until while of at by for with about against between into through during before after
above below to from up down in out on off over under again further then once here there when where
why how all any both each few more most other some such no nor not only own same so than too very
s t can will just don should now
"""
_INDONESIAN_FILLERS = """
ada adalah agar akan aku anda antara apa apakah atau bagaimana bagi bahwa beberapa berapa bila
bisa boleh bukan cara dalam dan dapat dari daripada dengan di dia dimana harus hingga ia ini itu
jadi jangan jika juga kalau kami kamu kapan karena ke kemudian kenapa ketika kita lagi lain lalu
lebih lewat maka mana masih mengapa menjadi menurut mereka namun oleh pada para per pernah saat
saja sampai sangat saya sebagai sebuah secara sedang sejak seluruh semua seperti serta setelah
siapa suatu sudah supaya tanpa tapi telah tentang tersebut tetapi tiap tidak untuk yaitu yang
"""
_FILLERS = frozenset(f"{_ENGLISH_FILLERS} {_INDONESIAN_FILLERS}".split())


def is_filler(word: str) -> bool:
    return word.lower() in _FILLERS


def words(text: str) -> list[str]:
    found = []
    for token in _TOKEN.findall(text):
        parts = [part for part in _JOINT.split(token) if part]
        found += [part.lower() for part in parts if len(part) > 1 or part.isdigit()]
        if 1 < len(parts) <= _LONGEST_NAME:
            found.append("".join(parts).lower())
    return [w for w in found if len(w) <= _LONGEST_WORD and w not in _FILLERS]
