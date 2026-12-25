import unittest
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from itertools import combinations
from random import Random
from volab.forecast import Example,label_window_support

def row(i,j,root="SPY",split="holdout"):
    base=datetime(2022,11,1,tzinfo=timezone.utc)
    a,b=(base+timedelta(days=k) for k in (i,j))
    return Example(a.date().isoformat(),root,a.isoformat(),"2022-12-01",b.isoformat(),split,(0.,)*5,1.,1.)

class LabelSupportTest(unittest.TestCase):
    def test_overlap_and_disjoint_witness(self):
        xs=[row(i,i+5) for i in range(10)]
        result=label_window_support(xs)["holdout"]["SPY"]
        self.assertEqual(result["rows"],10)
        self.assertEqual(result["overlapping_pairs"],30)
        self.assertEqual(result["max_nonoverlapping"],2)
        self.assertEqual(result["witness_dates"],["2022-11-01","2022-11-06"])
        self.assertEqual(label_window_support(xs+[row(0,5,"KO")])["holdout"]["KO"]["rows"],1)

    def test_greedy_matches_exhaustive_and_invalid(self):
        rng=Random(55)
        for _ in range(40):
            starts=rng.sample(range(20),7)
            intervals=[(i,i+rng.randrange(1,8)) for i in starts]
            r=label_window_support([row(i,j) for i,j in intervals])["holdout"]["SPY"]
            pair=lambda a,b: max(a[0],b[0])<min(a[1],b[1])
            self.assertEqual(r["overlapping_pairs"],sum(pair(a,b) for a,b in combinations(intervals,2)))
            self.assertEqual(r["max_nonoverlapping"],max(len(s) for k in range(8) for s in combinations(intervals,k) if not any(pair(a,b) for a,b in combinations(s,2))))
        with self.assertRaises(ValueError): label_window_support([row(0,0)])
        with self.assertRaises(ValueError): label_window_support([row(0,4),row(0,5)])
