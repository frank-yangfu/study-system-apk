
import json, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
p = r"data/_ch2.json"
raw = open(p,'rb').read()
assert not raw.startswith(b'\xef\xbb\xbf'), "BOM found"
d = json.loads(raw.decode('utf-8'))
qs = d['questions']
kg = json.load(open('data/knowledge_graph.json', encoding='utf-8'))
kps = {k['id']: k for k in kg['knowledge_points']}
ch2 = [k for k in kps if kps[k]['chapter_no']==2]
errs = []
ids = set()
BAN = ['下列说法','下列计算','下列各式','下列各组','下列方程','下列变形','下列几何体','下列各对数','下列各数中']
han = re.compile(r'[\u4e00-\u9fff]')
calc = re.compile(r'[0-9]\s*=\s*[-+×÷()（）\d]|[-+×÷]\s*[0-9(（]|=\s*[-\u2013\u2014]?\d')
for q in qs:
    qid = q['id']
    if qid in ids: errs.append(qid+" duplicate id")
    ids.add(qid)
    if q['kp_id'] not in kps: errs.append(qid+" kp not found "+q['kp_id'])
    elif kps[q['kp_id']]['chapter_no'] != 2: errs.append(qid+" kp not ch2")
    stem = q['stem']
    for b in BAN:
        if stem.startswith(b): errs.append(qid+" banned start: "+b)
    nh = len(han.findall(stem))
    need = 12 if q['type']=='judge' else 14
    if nh < need: errs.append("%s stem only %d hanzi (<%d)" % (qid, nh, need))
    if not re.search(r'[0-9]|[a-zA-Z]', stem): errs.append(qid+" no numeric/letter condition")
    if q['type'] == 'single':
        if len(q['options']) != 4: errs.append(qid+" options != 4")
        if q['answer'][0] not in q['options']: errs.append(qid+" answer not in options: "+repr(q['answer']))
        if len(q['answer']) != 1: errs.append(qid+" single should have 1 answer")
    if q['type'] == 'judge':
        if q['options'] != ['正确','错误']: errs.append(qid+" judge options wrong")
        if q['answer'][0] not in ['正确','错误']: errs.append(qid+" judge answer wrong")
    if q['type'] == 'fill':
        if q['options']: errs.append(qid+" fill has options")
        if not q['answer']: errs.append(qid+" fill no answer")
    ex = q['explanation']
    if not (3 <= len(ex) <= 4): errs.append(qid+" explanation count %d" % len(ex))
    for i,e in enumerate(ex):
        if len(e) > 60: errs.append("%s exp[%d] len %d > 60" % (qid,i,len(e)))
    ncalc = sum(1 for e in ex if calc.search(e))
    if ncalc < 2: errs.append("%s only %d explanation items contain arithmetic" % (qid,ncalc))
    if not (1 <= q['difficulty'] <= 5): errs.append(qid+" difficulty bad")
    if q['error_focus'] not in ['concept_confusion','calculation_slip','careless_reading','strategy_error','knowledge_gap']:
        errs.append(qid+" error_focus bad "+q['error_focus'])
    if not q['tags']: errs.append(qid+" no tags")
print("questions:", len(qs), "| ch2 kps:", len(ch2))
from collections import Counter
for k in sorted(ch2):
    sub = [q for q in qs if q['kp_id']==k]
    nfill = sum(1 for q in sub if q['type']=='fill')
    ndiag = sum(1 for q in sub if q['is_diagnostic'])
    ts = Counter(q['type'] for q in sub)
    app = [q['id'] for q in sub if '生活情境应用' in q['tags']]
    if len(sub)!=4: errs.append(k+" has %d questions (need 4)" % len(sub))
    if nfill < 1: errs.append(k+" no fill")
    if ndiag < 1: errs.append(k+" no diagnostic")
    if not app: errs.append(k+" no life-context application")
    print("  %s: n=%d fill=%d diag=%d types=%s app=%s" % (k,len(sub),nfill,ndiag,dict(ts),app))
print("--- ERRORS ---")
if errs:
    for e in errs: print(" x", e)
else:
    print(" none OK")
print()
print("=== ALL STEMS ===")
for q in qs:
    print("%s [%s][d%d][%s] %s" % (q['id'], q['type'], q['difficulty'], 'DIAG' if q['is_diagnostic'] else '    ', q['stem']))
    if q['type']=='single': print("        options:", q['options'], " -> ", q['answer'][0])
    else: print("        answer:", q['answer'])
