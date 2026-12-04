"""隔席轮 /seat_move 端到端演练，对应 SEAT_MOVE.md 的五个值班演练场景。"""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from rounds.http import post_json
from tests.fixtures import sample
from tests.seat_move_fixture import ControlledSite


class SeatMoveCase(unittest.TestCase):
    def setUp(self):
        self.resources = ExitStack()
        self.addCleanup(self.resources.close)
        root = Path(self.resources.enter_context(tempfile.TemporaryDirectory(prefix='seat-move-')))
        self.site = ControlledSite(root, self.resources)
        self.edition_id = self.review('proof_publish', sample())['edition_id']

    def raw(self, url, route, body, *, timeout=15):
        return post_json(url, '/' + route, body, timeout=timeout)

    def review(self, route, body, *, status=200, timeout=15):
        actual, result = self.raw(self.site.review_url, route, body, timeout=timeout)
        self.assertEqual(actual, status, result)
        return result

    def desk(self, name, route, body, *, status=200, timeout=15):
        actual, result = self.raw(self.site.desk_urls[name], route, body, timeout=timeout)
        self.assertEqual(actual, status, result)
        return result

    def open_separated(self, round_id='day'):
        opened = self.review('round_open', {
            'round_id': round_id, 'edition_id': self.edition_id,
            'desks': ['east', 'west'], 'separated': True})
        self.assertEqual(opened['phase'], 'blind')
        self.assertIs(opened['separated'], True)
        return opened

    def open_normal(self, round_id='normal'):
        return self.review('round_open', {
            'round_id': round_id, 'edition_id': self.edition_id, 'desks': ['east', 'west']})

    def issue(self, desk, request_id, alternatives, round_id='day'):
        return self.review('clue_issue', {
            'round_id': round_id, 'desk': desk, 'request_id': request_id,
            'alternatives': alternatives})

    def print_grant(self, grant, desk=None):
        permit = grant['permit']
        return self.desk(desk or permit['desk'], 'paper_print', {'permit': permit})

    def move(self, move_id='M1', visitor='visitor-1', round_id='day', *, status=200):
        return self.review('seat_move', {
            'round_id': round_id, 'move_id': move_id, 'visitor_id': visitor}, status=status)

    def admit(self, departure, desk='west', *, status=200):
        return self.desk(desk, 'seat_move', {'departure': departure}, status=status)

    def move_async(self, move_id, visitor, round_id='day', timeout=20):
        worker = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(worker.shutdown, False)
        future = worker.submit(
            post_json, self.site.review_url, '/seat_move',
            {'round_id': round_id, 'move_id': move_id, 'visitor_id': visitor}, timeout=timeout)
        return future


class TestModeAndContracts(SeatMoveCase):
    def test_separated_mode_fixed_and_status_codes(self):
        self.open_separated('day')
        again = self.review('round_open', {
            'round_id': 'day', 'edition_id': self.edition_id,
            'desks': ['east', 'west'], 'separated': True})
        self.assertIs(again['separated'], True)
        conflict = self.review('round_open', {
            'round_id': 'day', 'edition_id': self.edition_id,
            'desks': ['east', 'west'], 'separated': False}, status=409)
        self.assertEqual(conflict['error'], 'round_conflict')
        bad_flag = self.review('round_open', {
            'round_id': 'flag', 'edition_id': self.edition_id,
            'desks': ['east', 'west'], 'separated': 'true'}, status=400)
        self.assertEqual(bad_flag['error'], 'invalid_separated')
        self.open_normal('plain')
        self.assertEqual(self.move('M', 'v', round_id='plain', status=409)['error'],
                         'seat_move_not_separated')
        missing = self.review('seat_move', {
            'round_id': 'ghost', 'move_id': 'M', 'visitor_id': 'v'}, status=404)
        self.assertEqual(missing['error'], 'round_not_found')
        malformed = self.raw(self.site.review_url, '/seat_move',
                             {'round_id': 'day', 'move_id': 'M'})
        self.assertEqual(malformed[0], 400)
        self.assertEqual(malformed[1]['error'], 'invalid_body')


class TestScenario1Rejection(SeatMoveCase):
    def test_both_papers_leaving_one_source_rejects(self):
        self.open_separated()
        east = self.issue('east', 'E', ['东线'])
        west = self.issue('west', 'W', ['西首'])
        self.assertEqual(east['permit']['clue_id'], '东线')
        self.assertEqual(west['permit']['clue_id'], '西首')
        self.print_grant(east)
        self.print_grant(west)

        result = self.move('M1', 'visitor-a')
        self.assertEqual(result, {'status': 'rejected'})
        self.assertEqual(self.move('M1', 'visitor-a'), {'status': 'rejected'})
        changed = self.move('M1', 'visitor-other', status=409)
        self.assertEqual(changed['error'], 'move_param_conflict')
        # 正式拒绝后可另号申请；状态不变仍拒绝，访客保留东席。
        self.assertEqual(self.move('M2', 'visitor-a'), {'status': 'rejected'})
        east_papers = self.desk('east', 'round_papers', {'round_id': 'day'})['papers']
        self.assertEqual([p['clue_id'] for p in east_papers], ['东线'])
        self.assertEqual(self.review('round_papers', {'round_id': 'day'})['common_candidates'], ['甲'])

    def test_late_east_print_before_ruling_still_rejects(self):
        self.open_separated('race1')
        west = self.issue('west', 'W', ['西首'], 'race1')
        self.print_grant(west)
        east = self.issue('east', 'E', ['东线'], 'race1')
        self.assertEqual(self.desk('east', 'round_papers', {'round_id': 'race1'})['papers'], [])

        with self.site.one_hop('east', '/seat_move', pause=True) as step:
            future = self.move_async('M1', 'visitor-a', 'race1')
            self.assertTrue(step.arrived.wait(5))
            self.assertEqual(self.desk('east', 'round_papers', {'round_id': 'race1'})['papers'], [])
            printed = self.print_grant(east)
            self.assertEqual(printed['receipt']['paper_no'], 1)
            step.release.set()
            status, result = future.result(timeout=15)
        self.assertEqual(status, 200, result)
        self.assertEqual(result['status'], 'rejected')
        hop_status, hop_result = step.response
        self.assertEqual(hop_status, 200)
        self.assertEqual(hop_result['status'], 'rejected')
        self.assertEqual(self.desk('east', 'round_papers', {'round_id': 'race1'})['papers'][0]['clue_id'],
                         '东线')

    def test_dropped_rejection_reply_resumes_to_same_verdict(self):
        self.open_separated('dropr')
        self.print_grant(self.issue('east', 'E', ['东线'], 'dropr'))
        self.print_grant(self.issue('west', 'W', ['西首'], 'dropr'))

        with self.site.one_hop('east', '/seat_move', pause=True, drop=True) as step:
            future = self.move_async('M1', 'visitor-r', 'dropr')
            self.assertTrue(step.arrived.wait(5))
            step.release.set()
            self.assertTrue(step.forwarded.wait(8))
            status, pending = future.result(timeout=15)
        self.assertEqual((status, pending), (200, {'status': 'pending'}))
        self.assertEqual(step.response[1], {'status': 'rejected'})

        self.site.restart_desk('east')
        self.site.restart_review()
        resumed = self.move('M1', 'visitor-r', 'dropr')
        self.assertEqual(resumed, {'status': 'rejected'})
        self.assertEqual(self.move('M1', 'visitor-r', 'dropr'), {'status': 'rejected'})
        self.assertEqual(self.move('M1', 'visitor-changed', 'dropr', status=409)['error'],
                         'move_param_conflict')


class TestScenario2SafeDeparture(SeatMoveCase):
    def test_departure_fixes_east_papers_at_departure_and_admits(self):
        self.open_separated('safe')
        west = self.issue('west', 'W', ['西首'], 'safe')
        self.print_grant(west)
        east_line = self.issue('east', 'E', ['东线'], 'safe')

        first = self.move('M1', 'visitor-a', 'safe')
        self.assertEqual(first['status'], 'departed')
        departure = first['departure']
        self.assertEqual(set(departure),
                         {'round_id', 'move_id', 'visitor_id', 'edition_id', 'east', 'west', 'papers', 'seal'})
        self.assertEqual((departure['round_id'], departure['move_id'], departure['visitor_id']),
                         ('safe', 'M1', 'visitor-a'))
        self.assertEqual((departure['east'], departure['west']), ('east', 'west'))
        self.assertEqual(departure['edition_id'], self.edition_id)
        self.assertEqual(departure['papers'], [])

        # 离席后东台照常印东线；原执复领仍不含这张后出的纸。
        late = self.print_grant(east_line)
        self.assertEqual(late['receipt']['clue_id'], '东线')
        replay = self.move('M1', 'visitor-a', 'safe')
        self.assertEqual(replay, first)
        self.assertEqual(replay['departure']['papers'], [])

        # 成功后同轮另号换席 409，改参也 409。
        self.assertEqual(self.move('M2', 'visitor-a', 'safe', status=409)['error'],
                         'move_already_departed')
        self.assertEqual(self.move('M1', 'visitor-b', 'safe', status=409)['error'],
                         'move_param_conflict')

        admitted = self.admit(departure)
        self.assertEqual(admitted['status'], 'admitted')
        receipt = admitted['receipt']
        self.assertEqual(receipt, {
            'round_id': 'safe', 'move_id': 'M1', 'visitor_id': 'visitor-a',
            'edition_id': self.edition_id, 'east': 'east', 'west': 'west'})
        self.assertEqual(self.admit(departure), admitted)
        self.site.restart_desk('west')
        self.assertEqual(self.admit(departure), admitted)

        tampered = {**departure, 'visitor_id': 'intruder'}
        tampered_reply = self.admit(tampered, status=409)
        self.assertEqual(tampered_reply['error'], 'departure_seal_conflict')
        wrong_desk = self.admit(departure, desk='east', status=409)
        self.assertEqual(wrong_desk['error'], 'departure_wrong_desk')

    def test_outstanding_west_permit_counts_even_if_not_printed(self):
        self.open_separated('unsafe')
        east = self.issue('east', 'E', ['东线'], 'unsafe')
        self.print_grant(east)
        west_permit = self.issue('west', 'W', ['西首'], 'unsafe')
        self.assertEqual(west_permit['status'], 'issued')  # 西台甲丙许可仍可兑现
        result = self.move('M1', 'visitor-a', 'unsafe')
        self.assertEqual(result, {'status': 'rejected'})
        self.assertEqual(self.desk('west', 'round_papers', {'round_id': 'unsafe'})['papers'], [])


class TestScenario3Interleaving(SeatMoveCase):
    def test_inserted_west_application_and_east_print_decide_rejection(self):
        self.open_separated('race3')
        east_beibei = self.issue('east', 'E1', ['西备'], 'race3')
        self.print_grant(east_beibei)
        east_line = self.issue('east', 'E0', ['东线'], 'race3')
        self.assertEqual(east_line['status'], 'issued')

        with self.site.one_hop('east', '/seat_move', pause=True) as step:
            future = self.move_async('M3', 'visitor-c', 'race3')
            self.assertTrue(step.arrived.wait(5))

            # 裁决窗口内插入西首申请：隔席轮西台按本站口径仍可领证。
            west_first = self.issue('west', 'W1', ['西首'], 'race3')
            self.assertEqual(west_first['status'], 'issued')
            self.assertEqual(west_first['permit']['clue_id'], '西首')

            # 插入东线首印：东台现场裁决读真实台账，必须计入。
            printed_line = self.print_grant(east_line)
            self.assertEqual(printed_line['receipt']['paper_no'], 2)

            # 同轮换席待核不阻断西台：对在途口径明确安全的西备仍签发。
            west_backup = self.issue('west', 'W2', ['西备'], 'race3')
            self.assertEqual(west_backup['status'], 'issued')
            self.assertEqual(west_backup['permit']['clue_id'], '西备')

            step.release.set()
            status, result = future.result(timeout=15)
        self.assertEqual(status, 200, result)
        self.assertEqual(result['status'], 'rejected')

        # 拒绝后按独立西席继续发证、出纸，全轮实纸交集仍保留两项。
        self.assertEqual(self.move('M3', 'visitor-c', 'race3'), {'status': 'rejected'})
        west_backup_print = self.print_grant(west_backup)
        self.assertEqual(west_backup_print['receipt']['clue_id'], '西备')
        live = self.review('round_papers', {'round_id': 'race3'})
        self.assertEqual(live['status'], 'live')
        self.assertEqual(live['common_candidates'], ['甲', '乙'])


class TestScenario4DropAndRestart(SeatMoveCase):
    def test_dropped_reply_restart_resume_and_west_admission(self):
        self.open_separated('drop')
        east = self.issue('east', 'E', ['西备'], 'drop')
        self.print_grant(east)
        west = self.issue('west', 'W', ['西首'], 'drop')
        self.print_grant(west)

        with self.site.one_hop('east', '/seat_move', pause=True, drop=True) as step:
            future = self.move_async('M4', 'visitor-d', 'drop')
            self.assertTrue(step.arrived.wait(5))
            step.release.set()
            self.assertTrue(step.forwarded.wait(8))
            status, pending_result = future.result(timeout=15)
        self.assertEqual(status, 200, pending_result)
        self.assertEqual(pending_result, {'status': 'pending'})

        hop_status, hop_result = step.response
        self.assertEqual(hop_status, 200)
        self.assertEqual(hop_result['status'], 'departed')
        original_departure = hop_result['departure']
        self.assertEqual([p['clue_id'] for p in original_departure['papers']], ['西备'])

        # 核实前按公布口径处理西纸：西首已实印，西备在最坏在途口径下仍安全。
        west_backup = self.issue('west', 'W2', ['西备'], 'drop')
        self.assertEqual(west_backup['permit']['clue_id'], '西备')
        self.assertEqual(self.move('M4b', 'visitor-d', 'drop'), {'status': 'pending'})

        # 重开原库（东台与讲评台都用原 sqlite/密钥），原号同参续办取回同一首执。
        self.site.restart_desk('east')
        self.site.restart_review()
        resumed = self.move('M4', 'visitor-d', 'drop')
        self.assertEqual(resumed, hop_result)
        self.assertEqual(resumed['departure'], original_departure)

        # 停讲评台，西台凭原执接纳；重开西台后同执复领同一首执。
        self.site.review_server.close()
        admitted = self.admit(original_departure)
        self.assertEqual(admitted['status'], 'admitted')
        self.assertEqual(admitted['receipt']['move_id'], 'M4')
        self.site.restart_desk('west')
        self.assertEqual(self.admit(original_departure), admitted)

        tampered = {**original_departure, 'edition_id': self.edition_id + 999}
        self.assertEqual(self.admit(tampered, status=409)['error'], 'departure_seal_conflict')
        self.assertEqual(self.admit(original_departure, desk='east', status=409)['error'],
                         'departure_wrong_desk')

        # 另开普通轮：原全局口径、揭晓与原号闭场件照常。
        self.site.restart_review()
        self.open_normal('plain-after')
        e = self.issue('east', 'PE', ['东线'], 'plain-after')
        self.print_grant(e)
        w = self.issue('west', 'PW', ['西首', '西备'], 'plain-after')
        self.print_grant(w)
        reveal = self.review('round_reveal',
                             {'round_id': 'plain-after', 'reveal_id': 'show-plain'})
        self.assertEqual(reveal['correct_source'], '甲')
        closed = self.review('round_close',
                             {'round_id': 'plain-after', 'close_id': 'record-plain'})
        self.assertEqual(closed['status'], 'closed')
        report = self.review('report_read', {'close_id': 'record-plain'})['report']
        self.assertEqual(report['common_candidates'], ['甲', '乙'])
        self.assertEqual([(d['desk'], [p['clue_id'] for p in d['papers']])
                          for d in report['desks']],
                         [('east', ['东线']), ('west', ['西备'])])
        self.assertEqual(self.review('report_read', {'close_id': 'record-plain'}),
                         self.review('report_read', {'close_id': 'record-plain'}))


class TestScenario5RevealAndArchive(SeatMoveCase):
    def test_reveal_stops_new_moves_but_receipt_admits_and_archive_counts_late_paper(self):
        self.open_separated('rev5')
        east_safe = self.issue('east', 'E1', ['西备'], 'rev5')
        self.print_grant(east_safe)
        west_first = self.issue('west', 'W1', ['西首'], 'rev5')
        self.print_grant(west_first)
        east_late_grant = self.issue('east', 'E2', ['东线'], 'rev5')  # 揭晓前领证未印

        departed = self.move('M5', 'visitor-e', 'rev5')
        self.assertEqual(departed['status'], 'departed')
        departure = departed['departure']
        self.assertEqual([p['clue_id'] for p in departure['papers']], ['西备'])

        reveal = self.review('round_reveal', {'round_id': 'rev5', 'reveal_id': 'show5'})
        self.assertEqual(reveal['status'], 'revealed')

        new_application = self.move('M5b', 'visitor-e', 'rev5', status=409)
        self.assertEqual(new_application['error'], 'move_after_reveal')
        self.assertEqual(self.move('M5', 'visitor-e', 'rev5'), departed)

        admitted = self.admit(departure)
        self.assertEqual(admitted['status'], 'admitted')

        # 离席后东台凭揭晓前已领的许可再出纸：整轮实况与闭场件都计入。
        late = self.print_grant(east_late_grant)
        self.assertEqual(late['receipt']['paper_no'], 2)
        live = self.review('round_papers', {'round_id': 'rev5'})
        self.assertEqual(live['common_candidates'], ['甲'])
        papers_by_desk = {d['desk']: [(p['request_id'], p['clue_id'], p['paper_no'])
                                      for p in d['papers']] for d in live['desks']}
        self.assertEqual(papers_by_desk, {
            'east': [('E1', '西备', 1), ('E2', '东线', 2)],
            'west': [('W1', '西首', 1)]})

        closed = self.review('round_close', {'round_id': 'rev5', 'close_id': 'close5'})
        self.assertEqual(closed['status'], 'closed', closed)
        report = closed['report']
        self.assertEqual(report['common_candidates'], ['甲'])
        self.assertEqual([(p['request_id'], p['clue_id'], p['paper_no'])
                          for d in report['desks'] for p in d['papers']],
                         [('E1', '西备', 1), ('E2', '东线', 2), ('W1', '西首', 1)])
        self.assertEqual(self.review('report_read', {'close_id': 'close5'})['report'], report)


class TestPostDepartureWestBasis(SeatMoveCase):
    def test_west_issuance_uses_departure_east_papers(self):
        # 独立西席阶段：西台只有西备实纸时，西首（甲丙）仍可按本站口径签发。
        self.open_separated('before')
        self.print_grant(self.issue('west', 'W1', ['西备'], 'before'))
        pre = self.issue('west', 'W2', ['西首'], 'before')
        self.assertEqual(pre['status'], 'issued')

        # 换席安全组合：东纸东线(甲乙) + 西纸西备(甲乙丙) 合看留甲乙两项。
        self.open_separated('after')
        east_line = self.issue('east', 'E1', ['东线'], 'after')
        self.print_grant(east_line)
        west_backup = self.issue('west', 'W1', ['西备'], 'after')
        west_first_print = self.print_grant(west_backup)
        self.assertEqual(west_first_print['receipt']['paper_no'], 2)  # before 轮已用 1
        moved = self.move('M1', 'visitor-f', 'after')
        self.assertEqual(moved['status'], 'departed')
        self.assertEqual([p['clue_id'] for p in moved['departure']['papers']], ['东线'])

        # 核实成功后西台发证并入离席首执的东纸：西首与东东线求交只剩甲，拒绝。
        blocked = self.issue('west', 'W2', ['西首'], 'after')
        self.assertEqual(blocked, {'status': 'rejected', 'reason': 'no_safe_clue'})
        safe = self.issue('west', 'W3', ['西备'], 'after')
        self.assertEqual(safe['status'], 'issued')
        self.assertEqual(safe['permit']['clue_id'], '西备')
        printed = self.print_grant(safe)
        self.assertEqual(printed['receipt']['paper_no'],
                         west_first_print['receipt']['paper_no'] + 1)
        live = self.review('round_papers', {'round_id': 'after'})
        self.assertEqual(live['common_candidates'], ['甲', '乙'])


if __name__ == '__main__':
    unittest.main()
