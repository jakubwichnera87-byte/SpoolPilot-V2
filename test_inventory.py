from unittest import TestCase
from inventory import connect, change, snapshot


class Inventory(TestCase):
    def setUp(self):
        self.db = connect(':memory:')
        self.addCleanup(self.db.close)
        self.reel = dict(name='A', material='PLA', grams=608, color='#000000',
                         slot='A1', tare=184, price='80.00')
        change(self.db,'add',self.reel)
        self.job = dict(id=1,version=1,title='Wydruk',grams=125,wh=250,rate='1.20',request_id='j1')

    def test_retry(self):
        for _ in range(2):
            change(self.db,'job',self.job)
        state = snapshot(self.db)
        self.assertEqual(len(state['jobs']),1)
        self.assertEqual(state['reels'][0]['grams'],483)
        self.assertEqual(state['jobs'][0]['material_cost'],1000)
        self.assertEqual(state['jobs'][0]['power_cost'],30)

    def test_occupied(self):
        with self.assertRaises(ValueError):
            change(self.db,'add',self.reel)

    def test_insufficient(self):
        with self.assertRaises(ValueError):
            change(self.db,'job',dict(self.job,grams=609))
        self.assertFalse(snapshot(self.db)['jobs'])

    def test_concurrent(self):
        change(self.db,'job',self.job)
        with self.assertRaises(ValueError):
            change(self.db,'edit',dict(self.reel,id=1,version=1))

    def test_bad_values(self):
        for x in [-1,0.5,'NaN','Infinity','1e999999999']:
            with self.assertRaises(ValueError):
                change(self.db,'job',dict(self.job,grams=x))
