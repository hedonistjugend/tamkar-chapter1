#!/usr/bin/env python3
"""Regenerate /workspace/tamkar-site/index.html from template.html + chapter1_en.md (+ icons, portraits).
Usage: python3 build.py [--md PATH]        (local only; never pushes anything)
"""
import re, json, shutil, sys, os, glob, collections
from pathlib import Path
from PIL import Image
import numpy as np

HERE = Path(__file__).resolve().parent
WC = Path('/workspace/tamkar-web-content')
MD = WC / 'chapter1_en.md'
if '--md' in sys.argv: MD = Path(sys.argv[sys.argv.index('--md') + 1])
warn = []
def W(m): warn.append(m); print('WARN:', m)

# ---------------------------------------------------------------- items
NAMES = {  # id: (card name, popup name)
 'pot': ('Pots', 'pots'), 'fish': ('Fish', 'fish'), 'old_fish': ("Yesterday's fish", "yesterday's fish"),
 'barley': ('Barley', 'barley'), 'silver': ('Silver', 'silver'), 'weights': ('Weights', 'weights'),
 'wool': ('Wool', 'wool'), 'dates': ('Dates', 'dates'), 'tablet': ('Clay tablet', 'clay tablet'),
 'promise': ('Promise', 'promise'), 'scales': ('Scales', 'scales'), 'grain': ('Grain', 'grain'),
 'silver_wire': ('Silver wire', 'silver wire'),
}
ITEM_RE = re.compile(r"([a-z_][a-z_0-9]*)\s*[x×]\s*(\d+(?:\.\d+)?)", re.I)
def items(s):
    out = []
    for m in ITEM_RE.finditer(s):
        n = float(m.group(2)); n = int(n) if n == int(n) else n
        out.append([m.group(1).lower(), n])
    return out

# ---------------------------------------------------------------- parsing
STATUS = {'refused': 'refused', 'accepted': 'accepted', 'declined': 'refused', 'rejected': 'refused'}
def segs(body, strip_tamkar=False):
    d, flags = {}, []
    for p in [x.strip() for x in body.split('|')]:
        m = re.match(r'^([A-Za-z ]+?)\s*:\s*(.*)$', p)
        key = m.group(1).lower() if m else ''
        if strip_tamkar: key = re.sub(r'^tamkar\s+', '', key)
        if m and key in ('gives', 'gets', 'wants', 'with', 'note'): d[key] = m.group(2)
        elif p.lower() in STATUS: flags.append(STATUS[p.lower()])
        else: d.setdefault('_head', p)
    return d, flags

def parse_tag(raw, speaker):
    """-> ('snap',{...}) | ('beat',{card?, d?}) | None"""
    m = re.match(r'^\s*(INV|OFFER|TRADE|GAIN|LOSE|PRICE)\b\s*(.*)$', raw.strip(), re.S | re.I)
    if not m: W(f'unknown tag {{{raw}}}'); return None
    verb, body = m.group(1).upper(), m.group(2)
    if verb == 'INV':
        body = re.sub(r'^[A-Za-z]+\s*:', '', body)
        its = items(body); c = {}; o = []
        for i, n in its:
            if i not in c: o.append(i)
            c[i] = c.get(i, 0) + n
        return 'snap', {'c': c, 'o': o}
    if verb in ('GAIN', 'LOSE'):
        sign = 1 if verb == 'GAIN' else -1
        return 'beat', {'d': [[i, sign * n] for i, n in items(body)]}
    if verb == 'PRICE':
        who, _, rest = body.partition(':')
        return 'beat', {'card': {'kind': 'price', 'state': 'price', 'who': who.strip(), 'give': [], 'get': [], 'row': items(rest)}}
    d, flags = segs(body, strip_tamkar=(verb == 'TRADE'))
    state = flags[0] if flags else None
    if verb == 'TRADE':
        give, get = items(d.get('gives', '')), items(d.get('gets', ''))
        who = d.get('with', '').strip()
        st = state or 'accepted'
        delta = [[i, -n] for i, n in give] + [[i, n] for i, n in get]
        if any(i == 'promise' for i, _ in get) and st == 'accepted': st = 'promise'
        return 'beat', {'card': {'kind': 'trade', 'state': st, 'who': who, 'give': give, 'get': get, 'note': d.get('note', '')}, 'd': delta}
    # OFFER <Who> gives: A | wants: B [| refused|accepted]
    head = d.get('_head', '')
    mm = re.match(r'^(.*?)\s+gives\s*:\s*(.*)$', head, re.I)
    if not mm:
        mm2 = re.match(r'^(.*?)\s*:\s*(.*)$', head)
        W(f'OFFER without "<Who> gives:" -> {raw}'); return None
    who, gives = mm.group(1).strip(), items(mm.group(2))
    wants = items(d.get('wants', ''))
    # OFFER cards are always from the OFFERER's point of view: left = what the offerer GIVES, right = what the offerer WANTS
    # (Tamkar as offerer: left = YOU GIVE, right = YOU GET; header 'TAMKAR OFFERS')
    return 'beat', {'card': {'kind': 'offer', 'state': state or 'pending', 'who': who, 'tam': who.lower() == 'tamkar', 'give': gives, 'get': wants, 'note': ''}}

LINE_NAR = re.compile(r'^\(Narration(?:\|([A-Za-z_]+(?::[A-Za-z_]+)?))?\)\s*(.*)$')
LINE_SPK = re.compile(r'^\[([A-Za-z]+)(?::([A-Za-z_]+))?\]\s*(.*)$')

def parse_md(text):
    """v4: '## Scene' headings no longer create steps (title cards are gone). Tags that followed such a heading
    (e.g. the scene {INV} snapshot) wait in `pending` and join the next step. {TIME ...} is its own step;
    {SRC Label | url} attaches to the step directly above it."""
    steps, scene, cur_title, pending, boundary = [], None, '', [], False
    legend_done = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line: continue
        if line.startswith('# '): continue
        if line.startswith('---'):
            if scene == 'legend': legend_done = True; scene = None
            continue
        if line.startswith('## '):
            t = line[3:].strip()
            if t.lower().startswith('legend'): scene = 'legend'; continue
            scene = None; cur_title = t; boundary = True
            continue                                   # v4: no scene title card
        if scene == 'legend': continue
        if line.startswith('{'):
            tags = re.findall(r'\{([^{}]*)\}', line)
            for tg in tags:
                mt = re.match(r'^\s*TIME\b\s*(.*)$', tg, re.S | re.I)
                ms = re.match(r'^\s*SRC\b\s*(.*)$', tg, re.S | re.I)
                if mt:
                    steps.append({'t': 'time', 'text': mt.group(1).strip(), 'scene': cur_title, 'tags': pending}); pending = []
                    boundary = False
                elif ms:
                    body = ms.group(1); lab, _, url = body.rpartition('|')
                    lab, url = lab.strip(), url.strip()
                    if not lab or not re.match(r'^https?://', url): W(f'bad SRC tag {{{tg}}} (want {{SRC Label | https://url}})'); continue
                    if not steps: W(f'SRC before any step: {{{tg}}}'); continue
                    if steps[-1]['t'] == 'line' and steps[-1].get('who'): W(f'SRC attached to a dialogue step: {{{tg}}}')
                    steps[-1].setdefault('src', []).append([lab, url])
                else:
                    if steps and not boundary: steps[-1]['tags'].append(tg)
                    else: pending.append(tg)
            continue
        m = LINE_NAR.match(line)
        if m:
            steps.append({'t': 'line', 'who': '', 'port': (m.group(1) or 'keep').lower(), 'text': m.group(2), 'scene': cur_title, 'tags': pending}); pending = []; boundary = False; continue
        m = LINE_SPK.match(line)
        if m:
            sp, emo = m.group(1), (m.group(2) or 'neutral').lower()
            steps.append({'t': 'line', 'who': sp, 'port': f'{sp.lower()}:{emo}', 'text': m.group(3), 'scene': cur_title, 'tags': pending}); pending = []; boundary = False; continue
        if legend_done or steps: W(f'unparsed line ignored: {line[:70]}')
    if pending: W(f'{len(pending)} tag(s) after the last step ignored')
    return steps

# ---------------------------------------------------------------- inventory simulation (also used for checks)
def apply(st, i, n):
    c = dict(st['c']); o = list(st['o']); was = c.get(i, 0); now = max(0, round(was + n, 4))
    if now > 0:
        c[i] = now
        if not was: o.append(i)
    else:
        c.pop(i, None)
        if i in o: o.remove(i)
    return {'c': c, 'o': o}

def build_steps(md_text):
    raw = parse_md(md_text)
    steps = []; st = {'c': {}, 'o': []}
    focus = None; tem = 'neutral'
    scene_inv = {}
    for k, s in enumerate(raw):
        out = {'t': s['t']}
        if s['t'] == 'time': out.update(text=s['text'], scene=s['scene'])
        else:
            out.update(who=s['who'], text=s['text'], scene=s['scene'])
            if s.get('src'): out['src'] = s['src']
            p = s['port']
            if p == 'keep': pass
            elif p == 'none': focus = None
            else:
                a, _, e = p.partition(':'); focus = (a, e or 'neutral')
            if focus and focus[0] == 'tamkar': tem = focus[1]
            out['focus'] = list(focus) if focus else None
            out['tem'] = tem
        snap, beats = None, []
        for tg in s['tags']:
            r = parse_tag(tg, s.get('who', ''))
            if not r: continue
            if r[0] == 'snap':
                snap = r[1]; beats.append({'snap': r[1]})
            else: beats.append(r[1])
        for b in beats:
            if 'snap' in b:
                if s['t'] == 'line' or True:
                    # compare snapshot with replayed state (informational check)
                    if st['c'] and (st['c'] != b['snap']['c'] or st['o'] != b['snap']['o']):
                        if st['c'] != b['snap']['c'] or sorted(st['o']) != sorted(b['snap']['o']):
                            W(f"INV snapshot differs from replay at '{(s.get('text') or s.get('title'))[:40]}': replay={st['c']} snap={b['snap']['c']}")
                        else: W(f"INV snapshot slot order differs from first-acquisition replay (kept replay order): replay={st['o']} snapshot={b['snap']['o']}")
                    sc_ = b['snap']['c']; b['snap']['o'] = [i for i in st['o'] if i in sc_] + [i for i in b['snap']['o'] if i not in st['o']]
                    st = {'c': dict(b['snap']['c']), 'o': list(b['snap']['o'])}
            else:
                for i, n in b.get('d', []):
                    if st['c'].get(i, 0) + n < -1e-9: W(f"negative inventory for {i} at '{s.get('text','')[:40]}'")
                    st = apply(st, i, n)
                if any(i == 'promise' and n > 0 for i, n in b.get('d', [])): b['reveal'] = True
        out['beats'] = beats
        out['_state'] = st
        steps.append(out)
    return steps

# ---------------------------------------------------------------- assets
def icon_dirs():
    cands = [WC / 'inventory' / 'icons']
    for p in sorted(WC.rglob('*')):
        if p.is_dir() and re.search(r'icons?$|items$', p.name) and 'placeholder' not in p.name and p not in cands and 'site' not in str(p): cands.append(p)
    return [d for d in cands if d.is_dir()] + [WC / 'inventory' / 'icons_placeholder']

def copy_icons(ids):
    out = HERE / 'img' / 'items'
    if out.exists(): shutil.rmtree(out)
    out.mkdir(parents=True)
    dirs = icon_dirs(); src = {}
    for i in sorted(ids):
        done = False
        for d in dirs:
            ph = 'placeholder' in d.name
            one = d / (f'{i}.png' if ph else f'{i}@1x.png'); four = d / f'{i}@4x.png'; big = d / f'{i}.png'
            if not one.exists() and big.exists() and not ph:
                im = Image.open(big).convert('RGBA'); one_im = im.resize((32, 32), Image.NEAREST)
                one_im.save(out / f'{i}.png')
            elif one.exists(): shutil.copy(one, out / f'{i}.png')
            else: continue
            if four.exists(): shutil.copy(four, out / f'{i}@4x.png')
            else: Image.open(out / f'{i}.png').resize((128, 128), Image.NEAREST).save(out / f'{i}@4x.png')
            src[i] = str(d.relative_to(WC)); done = True; break
        if not done: W(f'no icon for {i}')
    det = None
    for d in dirs:
        if (d / 'promise_detail_128.png').exists():
            shutil.copy(d / 'promise_detail_128.png', out / 'promise_detail.png'); det = 'img/items/promise_detail.png'; break
    return src, det

def build_portraits():
    """Pixelate every portrait the same way (pix.pixelate factor 5 -> 144x192) and share one palette per character."""
    sys.path.insert(0, str(WC)); import pix
    out = HERE / 'img' / 'portraits'
    if out.exists(): shutil.rmtree(out)
    out.mkdir(parents=True)
    groups = collections.defaultdict(dict)
    for f in sorted((WC / 'portraits').glob('*_*.png')):
        m = re.match(r'^([a-z]+)_([a-z_]+)\.png$', f.name)
        if m and m.group(1) != 'contact': groups[m.group(1)][m.group(2)] = f
    P = {}
    for ch, em in groups.items():
        smalls = {}
        for e, f in em.items():
            im = Image.open(f).convert('RGBA')
            if im.size[0] > 300: small, _ = pix.pixelate(im, 5, colors=256, outline=False)
            else: small = im
            smalls[e] = small
        # shared palette per character => faces swap without colour flicker
        mosaic = np.concatenate([np.asarray(s.convert('RGB')).reshape(-1, 3) for s in smalls.values()])
        side = int(np.ceil(np.sqrt(len(mosaic)))); pad = np.zeros((side * side, 3), np.uint8); pad[:len(mosaic)] = mosaic
        pal = Image.fromarray(pad.reshape(side, side, 3)).quantize(colors=56, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        P[ch] = {}
        for e, s in smalls.items():
            q = s.convert('RGB').quantize(palette=pal, dither=Image.Dither.NONE).convert('RGBA'); q.putalpha(s.split()[3].point(lambda v: 255 if v >= 128 else 0))
            q.save(out / f'{ch}_{e}.png'); P[ch][e] = f'img/portraits/{ch}_{e}.png'
    return P

# ---------------------------------------------------------------- main
def main():
    steps = build_steps(MD.read_text())
    used = set(NAMES)
    for s in steps:
        for b in s['beats']:
            for i, _ in b.get('d', []): used.add(i)
            if 'snap' in b: used |= set(b['snap']['c'])
            c = b.get('card')
            if c: used |= {i for i, _ in c['give'] + c['get'] + c.get('row', [])}
    for i in used - set(NAMES): W(f'unknown item id {i} (no display name)')
    icon_src, detail = copy_icons(used)
    P = build_portraits()
    # sanity: referenced portraits exist
    for s in steps:
        f = s.get('focus')
        if f and (f[0] not in P or f[1] not in P[f[0]]): W(f"portrait missing: {f[0]}:{f[1]}")
    items_out = {i: {'name': NAMES.get(i, (i, i))[0], 'pop': NAMES.get(i, (i, i))[1], 'icon': f'img/items/{i}.png', 'icon4': f'img/items/{i}@4x.png'} for i in sorted(used) if i in icon_src}
    for s in steps: s.pop('_state', None)
    data = {'steps': steps, 'items': items_out, 'portraits': P, 'detail': detail}
    tpl = (HERE / 'template.html').read_text()
    tpl = re.sub(r'U\((-?[\d.]+)\)', r'calc(\1*var(--u))', tpl)
    html = tpl.replace('/*__DATA__*/null', json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    (HERE / 'index.html').write_text(html)
    n_tags = sum(len(s['beats']) for s in steps)
    print(f'steps={len(steps)} beats={n_tags} items={len(items_out)} icons from: {sorted(set(icon_src.values()))} portraits={sum(len(v) for v in P.values())} warnings={len(warn)}')
    # per-scene inventory report
    st = {'c': {}, 'o': []}
    for s in steps:
        for b in s['beats']:
            if 'snap' in b: st = b['snap']
            else:
                for i, n in b.get('d', []): st = apply(st, i, n)
        if s['t'] == 'scene' or s is steps[-1]: pass
    print('final inventory:', st['c'])
if __name__ == '__main__': main()
