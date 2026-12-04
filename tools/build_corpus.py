"""
Builds a «Корпус» pack for My Keyboard: words.txt (most frequent first) and next.txt
("word next1 next2 ..." and "a_b next ..." lines), zipped with pack.json.

Sources (all open licences, attribution in the pack):
  Leipzig Corpora Collection  <lang>-words.txt, <lang>-co_n.txt (neighbour pairs, w1 then w2)
  FrequencyWords (OpenSubtitles 2018)  xx_full.txt
  Tatoeba sentences  xxx_sentences.tsv.bz2

usage: build_corpus.py LANG LEIPZIG_PREFIX FW_FULL TATOEBA_BZ2 OUT_DIR
"""
import bz2
import collections
import json
import math
import re
import sys
import zipfile

lang, lp, fw_path, tat_path, out_dir = sys.argv[1:6]

ALPHA = {
    "ru": "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    "en": "abcdefghijklmnopqrstuvwxyz",
}[lang]
WORD = re.compile("^[" + ALPHA + "]+(?:[-'’][" + ALPHA + "]+)*$" if lang == "en"
                  else "^[" + ALPHA + "]+(?:-[" + ALPHA + "]+)*$")
TOKEN = re.compile("[" + ALPHA + ALPHA.upper() + "]+(?:[-'’][" + ALPHA + ALPHA.upper() + "]+)*")


def ok(w):
    lw = w.lower().replace("’", "'")
    if not WORD.match(lw):
        return False
    if len(lw) == 1 and lang == "ru" and lw not in "авикосуяж":
        return False
    if len(lw) == 1 and lang == "en" and lw not in "ai":
        return False
    # stutters and letter runs (ааа, ммм)
    if re.search(r"(.)\1\1", lw):
        return False
    return True


# ---- Leipzig words: case forms and counts ----
lz_ids = {}
lz_forms = collections.defaultdict(collections.Counter)
lz_total = 0
for line in open(lp + "-words.txt", encoding="utf-8"):
    p = line.rstrip("\n").split("\t")
    if len(p) < 3:
        continue
    w, n = p[1], int(p[2])
    lz_ids[p[0]] = w
    if not ok(w):
        continue
    lz_forms[w.lower()][w] += n
    lz_total += n

# ---- FrequencyWords ----
fw = collections.Counter()
fw_total = 0
for line in open(fw_path, encoding="utf-8"):
    p = line.split()
    if len(p) != 2:
        continue
    w, n = p[0], int(p[1])
    if not ok(w):
        continue
    fw[w.lower()] += n
    fw_total += n

# ---- merged score: the two shares averaged; rare forms dropped ----
score = {}
for lw in set(lz_forms) | set(fw):
    a = sum(lz_forms[lw].values()) if lw in lz_forms else 0
    b = fw.get(lw, 0)
    # seen enough in at least one source (a single web hit or a few subtitle lines are mostly noise)
    if a < 3 and b < 8:
        continue
    if a == 0 and b < 30:
        continue
    score[lw] = (a / lz_total + b / fw_total) / 2


def shown(lw):
    """the case the web corpus writes the word in (proper names keep their capital)"""
    forms = lz_forms.get(lw)
    if not forms:
        return lw
    total = sum(forms.values())
    if forms.get(lw, 0) >= total * 0.3:
        return lw
    best, n = forms.most_common(1)[0]
    # all-caps forms are headlines and abbreviations: the capitalised form instead, if there is one
    if best.isupper() and len(best) > 1:
        cap = lw[:1].upper() + lw[1:]
        return cap if forms.get(cap, 0) > 0 else lw
    return best


# cut-off fragments (кла, клав: half-typed words in subtitles and web text): weakly attested
# words that are only the start of a more frequent word go
import bisect
alls = sorted(score)
frag = 0
for lw in list(score):
    a = sum(lz_forms[lw].values()) if lw in lz_forms else 0
    b = fw.get(lw, 0)
    if a >= 5 or b >= 40 or len(lw) > 6:
        continue
    i = bisect.bisect_right(alls, lw)
    if i < len(alls) and alls[i].startswith(lw):
        # a longer word with this start exists: is any of them more frequent?
        j = i
        while j < len(alls) and alls[j].startswith(lw):
            if score.get(alls[j], 0) > score[lw]:
                del score[lw]
                frag += 1
                break
            j += 1
print("fragments dropped", frag)

CAP = 260000
ranked = sorted(score, key=lambda w: -score[w])[:CAP]
words_out = [shown(w) for w in ranked]
keep = set(ranked)

# ---- next words: Leipzig neighbour pairs + Tatoeba sentences ----
nxt = collections.defaultdict(collections.Counter)
for line in open(lp + "-co_n.txt", encoding="utf-8"):
    p = line.split("\t")
    if len(p) < 3:
        continue
    a, b = lz_ids.get(p[0]), lz_ids.get(p[1])
    if a is None or b is None:
        continue
    la, lb = a.lower(), b.lower()
    if la in keep and lb in keep:
        nxt[la][shown(lb)] += int(p[2])

two = collections.defaultdict(collections.Counter)
sentences = 0
with bz2.open(tat_path, "rt", encoding="utf-8") as f:
    for line in f:
        p = line.rstrip("\n").split("\t")
        if len(p) < 3:
            continue
        sentences += 1
        # a sentence break is not a pair: split on the marks first
        for part in re.split(r"[.!?;:…\"«»()]", p[2]):
            toks = [t.lower().replace("’", "'") for t in TOKEN.findall(part)]
            for i in range(len(toks) - 1):
                if toks[i] in keep and toks[i + 1] in keep:
                    # a sentence pair counts like a few web pairs: Tatoeba is small but clean
                    nxt[toks[i]][shown(toks[i + 1])] += 3
            for i in range(len(toks) - 2):
                if toks[i] in keep and toks[i + 1] in keep and toks[i + 2] in keep:
                    two[toks[i] + "_" + toks[i + 1]][shown(toks[i + 2])] += 1

next_lines = []
for w in ranked:
    c = nxt.get(w)
    if not c:
        continue
    best = [x for x, n in c.most_common(10) if n >= 2][:8]
    if best:
        next_lines.append(w + " " + " ".join(best))
for k, c in sorted(two.items(), key=lambda kv: -sum(kv[1].values())):
    best = [x for x, n in c.most_common(6) if n >= 2][:5]
    if best:
        next_lines.append(k + " " + " ".join(best))

names = {"ru": "Корпус: русский (Leipzig + субтитры + Tatoeba)",
         "en": "Corpus: English (Leipzig + subtitles + Tatoeba)"}
pack = {"lang": lang, "kind": "corpus", "name": names[lang], "version": 1}
lic = """«Корпус» word lists for My Keyboard
Licence: Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)
https://creativecommons.org/licenses/by-sa/4.0/

Sources:
1. Leipzig Corpora Collection, Universität Leipzig (CC BY 4.0): %s
   https://wortschatz.uni-leipzig.de/en/download
   D. Goldhahn, T. Eckart, U. Quasthoff: Building Large Monolingual Dictionaries at the
   Leipzig Corpora Collection: From 100 to 200 Languages. LREC 2012.
2. FrequencyWords, Hermit Dave, from OpenSubtitles 2018 (CC BY-SA 4.0)
   https://github.com/hermitdave/FrequencyWords  http://www.opensubtitles.org/
3. Tatoeba sentences, for the next-word tables (CC BY 2.0 FR)  https://tatoeba.org/

Changes: the frequencies of sources 1 and 2 were normalised and averaged; only words of the
alphabet's letters were kept, rare forms dropped; the case is taken from the web corpus.
Next words: Leipzig neighbour pairs plus word pairs and triples of Tatoeba sentences.
""" % lp.replace("\\", "/").split("/")[-1]

zp = out_dir + "/" + lang + "_corpus.zip"
with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    z.writestr("pack.json", json.dumps(pack, ensure_ascii=False, indent=1))
    z.writestr("words.txt", "\n".join(words_out) + "\n")
    z.writestr("next.txt", "\n".join(next_lines) + "\n")
    z.writestr("LICENSE.txt", lic)
print(lang, "words", len(words_out), "next", len(next_lines), "tatoeba sentences", sentences, "->", zp)
