from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from pairing import Access


class Tickets(TestCase):
    def setUp(self):
        self.now = 1
        self.access = Access("127.0.0.1:8443","a"*64,lambda:self.now)

    def invite(self):
        return self.access.invite().split("/")[-1]

    def test_expiry_and_replacement(self):
        first = self.invite()
        second = self.invite()
        self.assertIsNone(self.access.exchange(first))
        self.now += 300
        self.assertIsNone(self.access.exchange(second))

    def test_one_winner_and_revoke(self):
        ticket = self.invite()
        with ThreadPoolExecutor(max_workers=4) as pool:
            tokens = [x for x in pool.map(self.access.exchange,[ticket]*8) if x]
        self.assertEqual(len(tokens),1)
        self.assertTrue(self.access.valid(tokens[0]))
        self.assertFalse(self.access.valid(ticket))
        pending = self.invite()
        self.access.revoke()
        self.assertFalse(self.access.valid(tokens[0]))
        self.assertIsNone(self.access.exchange(pending))
