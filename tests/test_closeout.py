from tests.fixtures import HttpCase, paper_order


class CloseoutTests(HttpCase):
    def test_finished_report(self):
        edition = self.open_sample()
        east = self.print_grant(self.issue('east', 'EA', ['东线']))['receipt']
        west = self.print_grant(self.issue('west', 'WA', ['西首', '西备']))['receipt']
        reveal = self.review('round_reveal', round_id='morning', reveal_id='show')
        self.assertEqual(reveal, {'status': 'revealed', 'round_id': 'morning', 'edition_id': edition,
                                  'reveal_id': 'show', 'correct_source': '甲'})
        finished = self.review('round_close', round_id='morning', close_id='record')
        self.assertEqual(finished['status'], 'closed')
        report = finished['report']
        self.assertEqual(report['desks'], [{'desk': 'east', 'papers': [east]}, {'desk': 'west', 'papers': [west]}])
        self.assertEqual(report['common_candidates'], ['甲', '乙'])
        self.assertEqual(report['reveal'], reveal)
        self.assertEqual(self.review('round_read', round_id='morning')['phase'], 'closed')
        self.site.restart_review()
        self.site.restart_desk('east')
        self.assertEqual(self.review('report_read', close_id='record'), finished)
        self.assertEqual(self.review('round_close', round_id='morning', close_id='record'), finished)
        self.assertEqual(self.review('round_reveal', round_id='morning', reveal_id='show'), reveal)
        self.assertEqual(self.review('report_read', close_id='absent', status=404)['error'], 'report_not_found')

    def test_per_desk_physical_order(self):
        self.open_sample()
        first = self.issue('east', 'A', ['东线'])
        second = self.issue('east', 'B', ['西宽'])
        self.print_grant(second)
        self.print_grant(first)
        self.print_grant(self.issue('west', 'C', ['西备']))
        self.review('round_reveal', round_id='morning', reveal_id='show')
        first_report = self.review('round_close', round_id='morning', close_id='record')
        self.assertEqual(paper_order(first_report['report']),
                         {'east': [('B', '西宽', 1), ('A', '东线', 2)], 'west': [('C', '西备', 1)]})
        self.site.restart_review()
        self.assertEqual(self.review('report_read', close_id='record'), first_report)

    def test_wait_for_unsettled_paper(self):
        self.open_sample()
        held = self.issue('east', 'wait', ['东线'])
        self.assertEqual(self.review('round_close', round_id='morning', close_id='record', status=409)['error'],
                         'round_not_revealed')
        self.review('round_reveal', round_id='morning', reveal_id='show')
        pending = self.review('round_close', round_id='morning', close_id='record')
        self.assertEqual(pending, {'status': 'pending', 'close_id': 'record', 'waiting': [held['permit']['attempt']]})
        self.assertEqual(self.review('report_read', close_id='record', status=404)['error'], 'report_not_found')
        self.assertEqual(self.review('round_read', round_id='morning')['phase'], 'revealed')
        self.assertEqual(self.issue('west', 'fresh', ['西备'], status=409)['error'], 'round_not_blind')
        self.site.restart_review()
        done = self.print_grant(held)['receipt']
        final = self.review('round_close', round_id='morning', close_id='record')
        self.assertEqual(final['status'], 'closed')
        self.assertEqual(final['report']['desks'], [{'desk': 'east', 'papers': [done]}, {'desk': 'west', 'papers': []}])
        self.assertEqual(final['report']['common_candidates'], ['甲', '乙'])
        self.assertEqual(self.review('report_read', close_id='record'), final)

    def test_voids_are_not_in_closed_report(self):
        edition = self.open_sample()
        self.open_sample('afternoon', edition)
        self.resolve(self.issue('east', 'wait', ['东线']), 'void')
        self.review('round_reveal', round_id='morning', reveal_id='show')
        report = self.review('round_close', round_id='morning', close_id='record')['report']
        self.assertEqual(paper_order(report), {'east': [], 'west': []})
        self.assertEqual(report['common_candidates'], ['甲', '乙', '丙', '丁'])
        self.assertEqual(self.review('round_reveal', round_id='afternoon', reveal_id='show', status=409)['error'],
                         'reveal_conflict')
        self.review('round_reveal', round_id='afternoon', reveal_id='second')
        self.assertEqual(self.review('round_close', round_id='afternoon', close_id='record', status=409)['error'],
                         'close_number_conflict')
