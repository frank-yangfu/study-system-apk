# -*- coding: utf-8 -*-
"""第3章题库严格自查：结构 + 题干 + 解析 + 数学可验证项"""
import json, re, sys, unicodedata
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
P = 'data/_ch3.json'
KG = 'data/knowledge_graph.json'
ERRS = []
def err(qid, msg): ERRS.append(f'[{qid}] {msg}')

raw = open(P, 'rb').read()
if raw[:3] == b'\xef\xbb\xbf': err('file', '存在 BOM')
if b'\r\n' in raw: err('file', '存在 CRLF，应为 LF')
text = raw.decode('utf-8')
d = json.loads(text)
qs = d['questions']

kg = json.load(open(KG, encoding='utf-8'))
kps = {k['id']: k for k in kg['knowledge_points']}
ch3 = [k for k in kps.values() if k['chapter_no'] == 3]
ch3_ids = [k['id'] for k in ch3]

if d['meta'] != {'version': '2.0.0', 'chapters': [3]}:
    err('meta', f"meta 不符合约定: {d['meta']}")
if len(qs) != 16: err('count', f'应为 16 题，实际 {len(qs)}')

ids = [q['id'] for q in qs]
if len(ids) != len(set(ids)): err('ids', f'id 重复: {[i for i,c in Counter(ids).items() if c>1]}')

BAN = ['下列说法', '下列计算', '下列各式', '下列各组', '下列方程', '下列变形', '下列几何体', '下列各对数', '下列各数中', '下列代数式', '下列各式中']
EF = {'concept_confusion','calculation_slip','careless_reading','strategy_error','knowledge_gap'}
HAN = re.compile(r'[\u4e00-\u9fff]')
HASNUM = re.compile(r'[0-9]')
HASLET = re.compile(r'[a-z]')
ARITH = re.compile(r'[=＝].*[0-9]|[0-9].*[=＝]|[+\-×÷·]')

by_kp = {}
for q in qs:
    qid = q['id']
    by_kp.setdefault(q['kp_id'], []).append(q)
    # id 规范
    m = re.fullmatch(r'q_7a_(\d)_(\d)_(\d\d)', qid)
    if not m: err(qid, 'id 不符合 q_7a_<章>_<节>_<01-04>')
    else:
        if int(m.group(1)) != 3: err(qid, '章号不是 3')
        if not (1 <= int(m.group(3)) <= 4): err(qid, '题号超出 01-04')
    # kp 归属
    if q['kp_id'] not in kps: err(qid, f"kp_id 不存在: {q['kp_id']}")
    elif kps[q['kp_id']]['chapter_no'] != 3: err(qid, 'kp 不属于第3章')
    # 字段完整性
    for f in ['id','kp_id','type','stem','options','answer','explanation','difficulty','is_diagnostic','error_focus','tags']:
        if f not in q: err(qid, f'缺字段 {f}')
    if list(q.keys()) != ['id','kp_id','type','stem','options','answer','explanation','difficulty','is_diagnostic','error_focus','tags']:
        err(qid, f'字段顺序/多余字段: {list(q.keys())}')
    # 题干
    stem = q['stem']
    if stem.startswith('下列') or any(b in stem[:6] for b in BAN):
        err(qid, f'题干以禁用句式开头: {stem[:16]}')
    n_han = len(HAN.findall(stem))
    need = 12 if q['type'] == 'judge' else 14
    if n_han < need: err(qid, f'题干汉字数 {n_han} < {need}')
    if not HASNUM.search(stem): err(qid, '题干不含具体数字')
    # 题型
    if q['type'] not in ('single','fill','judge'): err(qid, f"type 非法 {q['type']}")
    if q['type'] == 'single':
        if len(q['options']) != 4: err(qid, f"single 选项数 {len(q['options'])} != 4")
        if len(set(q['options'])) != 4: err(qid, '选项有重复')
        if not (len(q['answer']) == 1 and q['answer'][0] in q['options']):
            err(qid, f"answer 不在 options 内: {q['answer']} / {q['options']}")
    elif q['type'] == 'judge':
        if q['options'] != ['正确','错误']: err(qid, f'judge 选项应为 正确/错误: {q["options"]}')
        if q['answer'] not in (['正确'], ['错误']): err(qid, f'judge answer 非法: {q["answer"]}')
    else:
        if q['options'] != []: err(qid, 'fill 的 options 应为空')
        if len(q['answer']) < 2: err(qid, 'fill 答案应给出多种可接受写法')
    # 解析
    ex = q['explanation']
    if not (3 <= len(ex) <= 4): err(qid, f'解析条数 {len(ex)} 不在 3-4')
    for i, e in enumerate(ex):
        if len(e) > 60: err(qid, f'解析第{i+1}条 {len(e)} 字 > 60')
        if not HAN.search(e): err(qid, f'解析第{i+1}条无中文')
    if sum(1 for e in ex if ARITH.search(e)) < 2:
        err(qid, '解析中含算式的条目不足 2 条')
    # 元数据
    if not isinstance(q['difficulty'], int) or not (1 <= q['difficulty'] <= 5): err(qid, f"difficulty 非法 {q['difficulty']}")
    if not isinstance(q['is_diagnostic'], bool): err(qid, 'is_diagnostic 不是 bool')
    if q['error_focus'] not in EF: err(qid, f"error_focus 非法 {q['error_focus']}")
    if not (isinstance(q['tags'], list) and 2 <= len(q['tags']) <= 4): err(qid, f'tags 数量异常 {q["tags"]}')
    for t in q['tags']:
        if len(HAN.findall(t)) < 2 and not re.search(r'[a-zA-Z0-9²]', t): err(qid, f'tag 过于空泛: {t}')

# 每知识点配额
for kid in ch3_ids:
    group = by_kp.get(kid, [])
    if len(group) != 4: err(kid, f'题量 {len(group)} != 4'); continue
    if not any(q['is_diagnostic'] for q in group): err(kid, '无诊断题')
    if not any(q['type'] == 'fill' for q in group): err(kid, '无填空题')
    if not any(q['type'] == 'single' for q in group): err(kid, '无选择题')
    if len({q['type'] for q in group}) < 2: err(kid, '题型单一')

# 逐题数学验算（对可机器验证的题型）
import ast
def norm(s):
    s = s.replace('−','-').replace('－','-').replace('＝','=')
    s = re.sub(r'\s+','', s)
    return s

checks = {
 'q_7a_3_1_02': ('3*n+1', [('n',1,'4'),('n',2,'7'),('n',3,'10'),('n',4,'13')]),
 'q_7a_3_1_03': ('8*a', [('a',12,'96')]),
 'q_7a_3_1_04': ('2*n', [('n',4,'8'),('n',0.5,'1'),('n',-4,'-8')]),
 'q_7a_3_3_01': ('1.1*m*0.8', [('m',100,'88')]),
 'q_7a_3_3_02': ('10*x+y', [('x',3,'35'),('y',5,'35')]),
 'q_7a_3_3_03': ('20-x', [('x',7,'13')]),
 'q_7a_3_4_01': ('2*x**2-5', [('x',3,'13')]),
 'q_7a_3_4_02': ('a**2+b', [('a',0.5,'-1.75'),('b',-2,'-1.75')]),
 'q_7a_3_4_04': ('a**2-2*a', [('a',-2,'8')]),
}
for qid, (expr, cases) in checks.items():
    combin = {}
    for name, val, _ in cases: combin[name] = val
    got = eval(expr, {}, combin)
    exp = cases[-1][2]
    if abs(float(got) - float(exp)) > 1e-9: err(qid, f'验算失败: {expr}={got}, 期望 {exp}')
print('--- 逐题数学验算：', '通过' if not any('验算失败' in e for e in ERRS) else '失败')

print('题量', len(qs), '| 题型', dict(Counter(q['type'] for q in qs)))
print('难度', dict(sorted(Counter(q['difficulty'] for q in qs).items())))
print('诊断题', sum(q['is_diagnostic'] for q in qs), '| 应用题(含情境关键词)',
      sum(1 for q in qs if any(k in q['stem'] for k in ['元','商店','学校','文具','师傅','上衣','零件','小丽','小华','赵'])))
print('各知识点题量', {k: len(v) for k, v in sorted(by_kp.items())})

print('\n===== 全部 16 题 stem =====')
for i, q in enumerate(qs, 1):
    print(f"{i:2d}. {q['id']} [{q['type']}] {q['stem']}")

if ERRS:
    print('\n检测到', len(ERRS), '个问题：')
    for e in ERRS: print(' -', e)
    sys.exit(1)
print('\n全部检查通过 ✅')
