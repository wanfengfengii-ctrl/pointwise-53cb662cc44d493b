from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from rounds.http import post_json
from tests.fixtures import HttpCase, paper_order


class HttpFlowTests(HttpCase):
    def test_full_walkthrough_with_disconnected_review(self):
        edition = self.open_sample()
        east = self.issue('east', 'E', ['东线'])
        west = self.issue('west', 'W', ['西首', '西备'])
        self.site.review_server.close()
        first = self.print_grant(west)['receipt']
        second = self.print_grant(east)['receipt']
        self.assertEqual((first['clue_id'], second['clue_id']), ('西备', '东线'))
        self.site.restart_review()
        self.assertEqual(self.live()['common_candidates'], ['甲', '乙'])
        self.assertEqual(self.review('clue_lookup', round_id='morning', request_id='E')['receipt'], second)
        self.review('round_reveal', round_id='morning', reveal_id='show')
        result = self.review('round_close', round_id='morning', close_id='record')
        self.assertEqual(result['report']['edition_id'], edition)
        self.assertEqual(paper_order(result['report']), {'east': [('E', '东线', 1)], 'west': [('W', '西备', 1)]})
        self.assertEqual(self.review('report_read', close_id='record'), result)

    def test_permit_contents_and_attempt_scope(self):
        edition = self.open_sample()
        self.open_sample('afternoon', edition)
        east = self.issue('east', 'E', ['东线'])['permit']
        changed = {**east, 'text': '替换句子'}
        self.assertEqual(self.desk('east', 'paper_print', status=409, permit=changed)['error'], 'invalid_permit')
        self.assertEqual(self.review('paper_resolve', round_id='afternoon', desk='east', attempt=east['attempt'],
                                     action='void', status=409)['error'], 'attempt_scope_conflict')
        self.assertEqual(self.review('paper_resolve', round_id='morning', desk='west', attempt=east['attempt'],
                                     action='void', status=409)['error'], 'attempt_scope_conflict')
        self.assertEqual(self.desk('east', 'round_papers', round_id='morning')['papers'], [])
        self.assertEqual(self.desk('east', 'paper_print', permit=east)['receipt']['clue_id'], '东线')
        self.assertEqual(self.review('round_read', status=400, round_id='morning', extra=True)['error'], 'invalid_body')

    def test_concurrent_grants_cannot_both_exclude_to_one_source(self):
        self.open_sample()
        barrier = Barrier(2)

        def submit(desk, alternative):
            barrier.wait(timeout=5)
            return post_json(self.site.review_url, '/clue_issue', {
                'round_id': 'morning', 'desk': desk, 'request_id': desk, 'alternatives': [alternative],
            })

        with ThreadPoolExecutor(max_workers=2) as executor:
            east = executor.submit(submit, 'east', '东线')
            west = executor.submit(submit, 'west', '西首')
            responses = [east.result(timeout=10), west.result(timeout=10)]
        self.assertEqual([code for code, _ in responses], [200, 200])
        self.assertCountEqual([body['status'] for _, body in responses], ['issued', 'pending'])
        issued = next(body for _, body in responses if body['status'] == 'issued')
        self.print_grant(issued)
        self.assertEqual(len(self.live()['common_candidates']), 2)
