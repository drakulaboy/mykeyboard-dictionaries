"""
Removes pieces of words («кла», «клав», «телеф») from a 📚 full dictionary pack. A word of the pack goes when
  - it is not in the keyboard's built-in list (assets/dict/<lang>.txt),
  - Hunspell (assets/morph/<lang>.aff/.dic, the same suffix check as the keyboard's Morph) does not know it, and
  - a longer word of the built-in list starts with it.
Such a "word" stopped «Пробел дописывает слово» and was offered in the strip. Next-word lines of removed words go too.

    python tools/clean_pack_fragments.py ru <path to MyKeyboard project>
Writes packs/<lang>_full.zip with the version raised and updates index.json (size, sha256, version);
the removed words are listed in packs/<lang>_removed_fragments.txt (not published).
"""
import hashlib
import io
import json
import os
import re
import sys
import zipfile

ENDINGS = ('а', 'я', 'у', 'ю', 'е', 'и', 'ы', 'о', 'ом', 'ем', 'ой', 'ей', 'ам', 'ям', 'ах', 'ях', 'ами', 'ями',
           'ов', 'ев', 'ый', 'ий', 'ая', 'ое', 'ые', 'ых', 'им', 'ым', 'ую', 'ть', 'л', 'ла', 'ли', 'ет', 'ют', 'ят')
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def norm(s):
    return s.replace('ё', 'е').replace('Ё', 'Е').replace('’', "'").replace('ʼ', "'").replace('́', '')


class Morph:
    def __init__(self, aff, dic):
        self.by_add = {}
        self.max_add = 0
        for line in io.open(aff, encoding='utf-8', errors='replace'):
            if not line.startswith('SFX '):
                continue
            p = line.split()
            if len(p) < 5 or len(p[1]) != 1:
                continue
            strip = '' if p[2] == '0' else norm(p[2])
            add = p[3].split('/')[0]
            add = '' if add == '0' else norm(add)
            cond = None if p[4] == '.' else norm(p[4])
            try:
                pat = None if cond is None else re.compile('(?:' + cond + ')$')
            except re.error:
                continue
            self.by_add.setdefault(add, []).append((p[1], strip, pat))
            self.max_add = max(self.max_add, len(add))
        self.flags = {}
        for i, s in enumerate(io.open(dic, encoding='utf-8', errors='replace')):
            s = s.strip()
            if not s or (i == 0 and s.isdigit()):
                continue
            s = s.split('\t')[0]
            stem, _, fl = s.partition('/')
            stem = norm(stem).lower()
            self.flags[stem] = self.flags.get(stem, '') + fl

    def known(self, w):
        w = norm(w).lower()
        if '-' in w:
            return all(len(x) <= 1 or self._known(x) for x in w.split('-') if x)
        return self._known(w)

    def _known(self, w):
        if w in self.flags:
            return True
        for n in range(1, min(self.max_add, len(w) - 1) + 1):
            rules = self.by_add.get(w[-n:])
            if not rules:
                continue
            base = w[:-n]
            for flag, strip, pat in rules:
                stem = base + strip
                if pat is not None and not pat.search(stem):
                    continue
                f = self.flags.get(stem)
                if f is not None and flag in f:
                    return True
        return False


def first_token(line):
    line = line.strip()
    if not line:
        return ''
    return re.split(r'[\t ]', line, 1)[0].lower()


def main():
    lang = sys.argv[1]
    project = sys.argv[2]
    assets = os.path.join(project, 'app', 'src', 'main', 'assets')
    core = set()
    for line in io.open(os.path.join(assets, 'dict', lang + '.txt'), encoding='utf-8'):
        t = first_token(line)
        if t:
            core.add(norm(t))
    sorted_core = sorted(core)
    import bisect

    def prefix_of_core(w):
        i = bisect.bisect_right(sorted_core, w)
        return i < len(sorted_core) and sorted_core[i].startswith(w) and sorted_core[i] != w

    morph = Morph(os.path.join(assets, 'morph', lang + '.aff'), os.path.join(assets, 'morph', lang + '.dic'))
    zpath = os.path.join(HERE, 'packs', lang + '_full.zip')
    with zipfile.ZipFile(zpath) as z:
        files = {n: z.read(n) for n in z.namelist()}
    removed = []
    gone = set()
    for name in list(files):
        if not re.search(r'_words(_spoken)?_extra\.txt$', name):
            continue
        out = []
        for line in files[name].decode('utf-8').split('\n'):
            w = first_token(line)
            nw = norm(w)
            # a longer word that the main list has with a usual ending («вампиризм» → «вампиризма») is real
            if w and len(w) >= 2 and nw not in core and prefix_of_core(nw) and not morph.known(w)                     and (len(nw) <= 4 or not any(nw + e in core for e in ENDINGS)):
                removed.append((name, w))
                gone.add(w)
                continue
            out.append(line)
        files[name] = '\n'.join(out).encode('utf-8')
    for name in list(files):
        if not name.endswith('_next_extra.txt'):
            continue
        out = []
        for line in files[name].decode('utf-8').split('\n'):
            toks = line.split(' ')
            if toks and toks[0].lower() in gone:
                continue
            kept = [toks[0]] + [t for t in toks[1:] if t.lower() not in gone] if toks else toks
            if len(kept) < 2 and line.strip():
                continue
            out.append(' '.join(kept))
        files[name] = '\n'.join(out).encode('utf-8')
    info = json.loads(files['pack.json'].decode('utf-8'))
    info['version'] = int(info.get('version', 1)) + 1
    files['pack.json'] = json.dumps(info, ensure_ascii=False, indent=1).encode('utf-8')
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(n, b)
    data = open(zpath, 'rb').read()
    ip = os.path.join(HERE, 'index.json')
    idx = json.load(io.open(ip, encoding='utf-8'))
    for e in idx['packs']:
        if e['lang'] == lang:
            e['version'] = info['version']
            e['size'] = len(data)
            e['sha256'] = hashlib.sha256(data).hexdigest()
    io.open(ip, 'w', encoding='utf-8', newline='\n').write(json.dumps(idx, ensure_ascii=False, indent=1) + '\n')
    with io.open(os.path.join(HERE, 'packs', lang + '_removed_fragments.txt'), 'w', encoding='utf-8') as f:
        for n, w in removed:
            f.write(w + '\t' + n + '\n')
    print(lang, 'removed', len(removed), 'version', info['version'], 'size', len(data))


if __name__ == '__main__':
    main()
