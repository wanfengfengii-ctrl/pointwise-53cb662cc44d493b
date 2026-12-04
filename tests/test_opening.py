from rounds.http import initialize_project
from tests.fixtures import HttpCase, sample


class OpeningTests(HttpCase):
    def test_freeze_and_open(self):
        old = self.review('proof_publish', **sample())
        self.assertEqual(old['status'], 'frozen')
        self.assertEqual([p['candidates'] for p in old['previews']],
                         [['甲', '乙'], ['甲', '丙'], ['甲', '乙', '丙'], ['甲', '乙', '丙', '丁']])
        self.open_sample(edition_id=old['edition_id'])
        next_proof = sample()
        next_proof['clues'][0]['supports'] = ['丙', '甲']
        new = self.review('proof_publish', **next_proof)
        self.assertNotEqual(new['edition_id'], old['edition_id'])
        self.site.restart_review()
        original = self.review('round_read', round_id='morning')
        self.assertEqual(original['edition_id'], old['edition_id'])
        self.assertEqual(original['previews'], old['previews'])
        self.assertEqual(original['desks'], ['east', 'west'])
        self.open_sample('afternoon', new['edition_id'])
        self.assertEqual(self.review('round_read', round_id='afternoon')['previews'][0]['candidates'], ['甲', '丙'])
        self.assertEqual(self.issue('east', 'E', ['东线'])['permit']['supports'], ['甲', '乙'])
        self.assertEqual(self.review('round_open', round_id='morning', edition_id=old['edition_id'],
                                     desks=['east', 'west'])['phase'], 'blind')
        self.assertEqual(self.review('round_open', status=409, round_id='morning', edition_id=new['edition_id'],
                                     desks=['east', 'west'])['error'], 'round_conflict')

    def test_invalid_proof(self):
        invalid = sample()
        invalid['clues'][0]['supports'] = ['甲', '戊']
        self.assertEqual(self.review('proof_publish', status=400, **invalid)['error'], 'unknown_support')
        self.assertEqual(self.review('round_open', status=404, round_id='bad', edition_id=1,
                                     desks=['east', 'west'])['error'], 'edition_not_found')
        self.assertEqual(self.review('round_read', status=404, round_id='bad')['error'], 'round_not_found')
        self.assertEqual(self.open_sample(), 1)

    def test_correct_source_required(self):
        invalid = sample()
        invalid['clues'][0]['supports'] = ['乙', '丙']
        self.assertEqual(self.review('proof_publish', status=400, **invalid)['error'], 'correct_source_excluded')
        invalid['correct_source'] = '戊'
        self.assertEqual(self.review('proof_publish', status=400, **invalid)['error'], 'unknown_correct_source')
        self.assertEqual(self.review('round_open', status=404, round_id='bad', edition_id=1,
                                     desks=['east', 'west'])['error'], 'edition_not_found')

    def test_invalid_roster(self):
        edition = self.review('proof_publish', **sample())['edition_id']
        self.assertEqual(self.review('round_open', status=400, round_id='bad', edition_id=edition,
                                     desks=['east', 'east'])['error'], 'duplicate_desk')
        self.assertEqual(self.review('round_open', status=404, round_id='bad', edition_id=edition,
                                     desks=['east', 'north'])['error'], 'desk_not_configured')
        self.assertEqual(self.review('round_read', status=404, round_id='bad')['error'], 'round_not_found')

    def test_reinit_preserves_local_data(self):
        seed = initialize_project(self.site.root)
        local = sample()
        local['clues'][0]['text'] = '值班员登记的原句。'
        edition = self.review('proof_publish', **local)['edition_id']
        self.open_sample(edition_id=edition)
        original = self.print_grant(self.issue('east', 'E', ['东线']))
        self.review('round_reveal', round_id='morning', reveal_id='show')
        archived = self.review('round_close', round_id='morning', close_id='record')
        self.assertEqual(archived['status'], 'closed')
        self.assertEqual(initialize_project(self.site.root), seed)
        self.site.restart_review()
        self.site.restart_desk('east')
        self.assertEqual(self.review('round_read', round_id='morning')['edition_id'], edition)
        self.assertEqual(self.review('clue_lookup', round_id='morning', request_id='E'), original)
        self.assertEqual(original['receipt']['text'], '值班员登记的原句。')
        self.assertEqual(self.review('report_read', close_id='record'), archived)
        self.open_sample('afternoon', edition)
        new = self.print_grant(self.issue('east', 'E', ['东线'], 'afternoon'))
        self.assertEqual(new['receipt']['paper_no'], 2)
