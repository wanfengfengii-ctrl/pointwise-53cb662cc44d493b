import http.client
import json

from tests.fixtures import HttpCase, paper_order, sample


class PaperTests(HttpCase):
    def test_same_receipt_after_restart(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线', '西宽'])
        self.site.drop_after_print.add('east')
        with self.assertRaises(http.client.RemoteDisconnected):
            self.print_grant(east)
        self.assertEqual(self.site.forwarded_dropped_prints, 1)
        original = self.desk('east', 'round_papers', round_id='morning')['papers'][0]
        self.site.restart_desk('east')
        self.site.restart_review()
        self.assertEqual(self.print_grant(east), {'status': 'printed', 'receipt': original})
        self.assertEqual(self.issue('east', 'E', ['西宽'], status=409)['error'], 'request_conflict')
        self.assertEqual(self.review('clue_lookup', round_id='morning', request_id='E')['receipt'], original)
        self.assertEqual(self.issue('east', 'E', ['东线', '西宽'])['receipt'], original)
        self.assertEqual(self.desk('east', 'round_papers', round_id='morning')['papers'], [original])

    def test_cross_desk_lost_reply(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        self.site.blocked_queries.add('east')
        self.site.drop_after_print.add('east')
        with self.assertRaises(http.client.RemoteDisconnected):
            self.print_grant(east)
        self.assertEqual(self.site.forwarded_dropped_prints, 1)
        self.assertEqual(self.resolve(east)['status'], 'pending')
        west = self.issue('west', 'W', ['西首', '西备'])
        west_paper = self.print_grant(west)['receipt']
        live = self.live()
        actual = {'west_clue': west_paper['clue_id'], 'common_candidates': live['common_candidates']}
        expected = {'west_clue': '西备', 'common_candidates': ['甲', '乙']}
        self.assertEqual(actual, expected)
        self.site.restart_desk('east')
        self.site.restart_review()
        self.site.blocked_queries.clear()
        replay = self.print_grant(east)['receipt']
        self.assertEqual(self.resolve(east)['receipt'], replay)
        self.assertEqual(replay, live['desks'][0]['papers'][0])
        downstream_expected = {'east': [('E', '东线', 1)], 'west': [('W', '西备', 1)]}
        downstream_actual = paper_order(self.live())
        self.assertEqual(downstream_actual, downstream_expected)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'v5.cross_desk_lost_reply',
            'input': {'proof': sample(), 'east': ['东线'], 'west': ['西首', '西备']},
            'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
            'code_paths': ['issue/exposure.py', 'issue/candidates.py', 'paper/printing.py', 'paper/receipts.py'],
            'oracle': '东线甲乙与西首甲丙求交只留甲，与西备甲乙丙求交保留甲乙。两台各一张，重投东台不增纸。',
        }, ensure_ascii=False, sort_keys=True))

    def test_ordered_parameter_conflict(self):
        self.open_sample()
        west = self.issue('west', 'W', ['西首', '西备'])
        original = self.print_grant(west)
        self.assertEqual(self.issue('west', 'W', ['西备', '西首'], status=409)['error'], 'request_conflict')
        self.assertEqual(self.issue('east', 'W', ['西首', '西备'], status=409)['error'], 'request_conflict')
        self.assertEqual(self.issue('west', 'W', ['西首', '西备']), original)
        self.assertEqual(paper_order(self.live())['west'], [('W', '西首', 1)])

    def test_round_receipt_view(self):
        edition = self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        receipt = self.print_grant(east)['receipt']
        self.assertEqual(receipt, {
            'round_id': 'morning', 'desk': 'east', 'request_id': 'E', 'attempt': east['permit']['attempt'],
            'edition_id': edition, 'clue_id': '东线', 'text': '左缘可见两次套准痕。', 'supports': ['甲', '乙'],
            'paper_no': 1,
        })
        self.issue('west', 'W', ['西备'])
        self.assertEqual(self.live()['desks'], [{'desk': 'east', 'papers': [receipt]}, {'desk': 'west', 'papers': []}])
        self.assertEqual(self.desk('east', 'round_papers', round_id='other')['papers'], [])

    def test_void_delayed_print(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        self.assertEqual(self.resolve(east)['status'], 'pending')
        self.assertEqual(self.desk('west', 'paper_print', permit=east['permit'], status=409)['error'], 'wrong_desk')
        terminal = self.resolve(east, 'void')
        self.assertEqual(terminal['status'], 'voided')
        self.assertEqual(terminal['receipt']['attempt'], east['permit']['attempt'])
        self.assertNotIn('paper_no', terminal['receipt'])
        west = self.issue('west', 'W', ['西首', '西备'])
        self.assertEqual(self.print_grant(west)['receipt']['clue_id'], '西首')
        self.site.restart_desk('east')
        self.assertEqual(self.print_grant(east, status=409)['error'], 'attempt_voided')
        self.assertEqual(self.resolve(east), terminal)
        live = self.live()
        self.assertEqual(paper_order(live), {'east': [], 'west': [('W', '西首', 1)]})
        self.assertEqual(live['common_candidates'], ['甲', '丙'])
        next_paper = self.print_grant(self.issue('east', 'E2', ['西宽']))
        self.assertEqual(next_paper['receipt']['paper_no'], 1)

    def test_printed_wins(self):
        self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        original = self.print_grant(east)
        self.assertEqual(self.resolve(east, 'void'), original)
        self.assertEqual(self.print_grant(east), original)
        self.assertEqual(self.issue('west', 'W', ['西首'])['status'], 'rejected')
        self.assertEqual(paper_order(self.live())['east'], [('E', '东线', 1)])
