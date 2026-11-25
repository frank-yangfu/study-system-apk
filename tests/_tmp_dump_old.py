# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
d = json.load(open('data/questions.json', encoding='utf-8'))
for q in d['questions']:
    if any(q['kp_id'].startswith('cnm_j_7a_%d_' % n) for n in (4, 5, 6)):
        print(q['id'], q['type'], q['kp_id'], '|', q['stem'], '|', q['options'], '|', q['answer'], '| diag=', q['is_diagnostic'], q['difficulty'])
