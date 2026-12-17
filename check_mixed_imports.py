"""Small deterministic mixed active/archive migration examples."""
from random import Random
from contextlib import closing
from unittest import TestCase
import json
from inventory import connect,snapshot
from recovery import preview_legacy,recover,export,fingerprint

verify=TestCase()
rng=Random(20003)
for i in range(50):
    ids=rng.sample(range(-1000,1000),40)
    rng.shuffle(ids)
    data=dict(spools=[],archived_spools=[],prints=[])
    masses={}
    for pos,key in enumerate(ids):
        grams=rng.randrange(0,100001)
        masses[key]=grams
        row=dict(id=key,brand='Sample',material='PLA',cost_per_kg=80,
                 label_weight=1000,weight_used=(100000-grams)/100)
        if pos%2:
            row["remaining_g"]=grams/100
        if pos%3==0:
            row["archived"]=True
            data['archived_spools'].append(row)
            if pos%2:
                data['spools'].append(row)
        else:
            data['spools'].append(row)
    for j in range(60):
        a,b=rng.sample(ids,2)
        data["prints"].append(dict(id=j+1,status="finished",title=f'Sample {j}',filament_grams=20,
             slot_breakdown=[dict(spool_id=a,grams=5),dict(spool_id=b,grams=15)],cost_pln=1.6,
             completed_at='2026-01-01T10:00:00Z'))
    with closing(connect(':memory:')) as db,closing(connect(':memory:')) as other:
        view=preview_legacy(db,json.dumps(data))
        mapping=view['report']['spool_ids']
        recover(db,view['document'],True)
        recover(other,export(db),True)
        verify.assertEqual(fingerprint(db),fingerprint(other))
        rows=snapshot(other)
        reels={r['id']:r for r in rows['reels']}
        for pos,key in enumerate(ids):
            r=reels[mapping[str(key)]]
            verify.assertEqual(round(r['grams']*100),masses[key])
            verify.assertEqual(bool(r['archived']),pos%3==0)
        jobs={job['title']:job for job in rows['jobs']}
        for p in data['prints']:
            expected={mapping[str(line['spool_id'])]:line['grams'] for line in p['slot_breakdown']}
            verify.assertEqual({line['reel_id']:line['grams'] for line in jobs[p['title']]['usage']},expected)
print('50 inventories, 2000 spools, 3000 jobs, 6000 associations passed')
