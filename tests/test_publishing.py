from tests.fixtures import HttpCase, paper_order


class PublishingTests(HttpCase):
    def test_first_safe_clue(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        self.print_grant(east)
        self.resolve(east)
        west = self.issue('west', 'W', ['西首', '西备'])
        self.assertEqual(west['permit']['clue_id'], '西备')
        self.print_grant(west)
        live = self.live()
        self.assertEqual(live['common_candidates'], ['甲', '乙'])
        self.assertEqual(paper_order(live), {'east': [('E', '东线', 1)], 'west': [('W', '西备', 1)]})

    def test_request_priority(self):
        edition = self.open_sample()
        for round_id, choices, expected in (
            ('morning', ['西首', '西宽', '西备'], '西宽'),
            ('afternoon', ['西首', '西备', '西宽'], '西备'),
        ):
            with self.subTest(round_id=round_id):
                if round_id == 'afternoon':
                    self.open_sample(round_id, edition)
                self.print_grant(self.issue('east', 'E', ['东线'], round_id))
                west = self.print_grant(self.issue('west', 'W', choices, round_id))
                self.assertEqual(west['receipt']['clue_id'], expected)
                self.assertEqual(len(paper_order(self.live(round_id))['west']), 1)

    def test_no_safe_clue(self):
        self.open_sample()
        self.print_grant(self.issue('east', 'E', ['东线']))
        self.assertEqual(self.issue('west', 'W', ['西首']), {'status': 'rejected', 'reason': 'no_safe_clue'})
        self.assertEqual(self.issue('west', 'empty', [])['status'], 'rejected')
        self.assertEqual(self.issue('west', 'unknown', ['未登记'], status=400)['error'], 'unknown_clue')
        self.assertEqual(paper_order(self.live()), {'east': [('E', '东线', 1)], 'west': []})

    def test_pending_then_reject(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        self.assertEqual(self.issue('west', 'W', ['西首'])['status'], 'pending')
        self.assertEqual(self.review('clue_lookup', round_id='morning', request_id='W')['status'], 'pending')
        self.assertEqual(paper_order(self.live()), {'east': [], 'west': []})
        self.print_grant(east)
        self.resolve(east)
        self.site.restart_review()
        self.assertEqual(self.issue('west', 'W', ['西首'])['status'], 'rejected')
        self.assertEqual(paper_order(self.live()), {'east': [('E', '东线', 1)], 'west': []})

    def test_pending_then_allow(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        self.assertEqual(self.issue('west', 'W', ['西首'])['status'], 'pending')
        self.assertEqual(self.issue('west', 'other', ['西首', '西备'])['permit']['clue_id'], '西备')
        terminated = self.resolve(east, 'void')
        self.assertEqual(terminated['status'], 'voided')
        self.site.restart_review()
        west = self.issue('west', 'W', ['西首'])
        self.assertEqual(west['permit']['clue_id'], '西首')
        self.assertEqual(self.issue('west', 'W', ['西首']), west)
        self.print_grant(west)
        self.assertEqual(self.live()['common_candidates'], ['甲', '丙'])

    def test_other_round_progress(self):
        edition = self.open_sample()
        self.open_sample('afternoon', edition)
        self.issue('east', 'E', ['东线'])
        self.site.blocked_queries.add('east')
        self.assertEqual(self.issue('west', 'W', ['西首'])['status'], 'pending')
        other = self.print_grant(self.issue('west', 'W', ['西首'], 'afternoon'))
        self.assertEqual(other['receipt']['round_id'], 'afternoon')
        self.assertEqual(self.live('afternoon')['common_candidates'], ['甲', '丙'])
        self.assertEqual(paper_order(self.live()), {'east': [], 'west': []})
