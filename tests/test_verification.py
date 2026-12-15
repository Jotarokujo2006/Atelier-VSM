import copy
import unittest

from extraction_structuree import build_project
from verification_vsm import apply_decisions, build_review


class VerificationTest(unittest.TestCase):
    def setUp(self):
        self.rows = [{'text': 'Au polissage, le cycle est de 35 secondes selon un relevé et de 42 secondes selon un autre relevé. Le stock avant polissage est de 0 pièce.', 'start': 12, 'end': 24}]
        facts = [dict(champ='cycle_s', etape='polissage', valeur=v, unite='secondes', statut='actuel',
                      sources=[1], preuve=self.rows[0]['text']) for v in (35, 42)]
        self.project, notes, grounded = build_project({'segments': self.rows}, facts)
        self.review = build_review(self.project, grounded, self.rows, notes)
        self.issue = next(i for i in self.review['issues'] if i['target'].get('champ') == 'cycle_s')

    def decisions(self, chosen='unknown'):
        return [{'id': i['id'], 'status': chosen if i['id'] == self.issue['id'] else 'unknown'} for i in self.review['issues']]

    def test_conflict_retains_alternatives_and_timestamps_without_filling_field(self):
        self.assertIsNone(self.project['etapes'][0]['cycle_s'])
        self.assertEqual(self.issue['kind'], 'conflict')
        self.assertEqual({s['value'] for s in self.issue['sources']}, {35, 42})
        self.assertTrue(all(s['start'] == 12 and s['end'] == 24 for s in self.issue['sources']))
        self.assertEqual(self.project['etapes'][0]['stock_avant'], 0)
        self.assertFalse(any(i['target'].get('champ') == 'stock_avant' for i in self.review['issues']))

    def test_publication_requires_explicit_answers(self):
        with self.assertRaisesRegex(ValueError, 'Répondre'):
            apply_decisions(self.review, [], self.project, 7, approved=True)

    def test_human_can_choose_supported_or_manual_value_with_audit(self):
        self.project['etapes'][0]['cycle_s'] = 38
        result = apply_decisions(self.review, self.decisions('resolved'), self.project, 7, approved=True)
        issue = next(i for i in result['issues'] if i['id'] == self.issue['id'])
        self.assertEqual((issue['status'], issue['confirmed_value']), ('resolved', 38))
        self.assertTrue(any(h['user_id'] == 7 and h['value'] == 38 for h in result['history']))
        self.assertEqual(self.issue['status'], 'pending')

    def test_unknown_is_explicit_and_never_becomes_zero(self):
        result = apply_decisions(self.review, self.decisions(), self.project, 7, approved=True)
        self.assertIsNone(self.project['etapes'][0]['cycle_s'])
        self.assertTrue(all(i['status'] == 'unknown' for i in result['issues']))

    def test_zero_can_be_confirmed(self):
        self.project['etapes'][0]['cycle_s'] = 0
        result = apply_decisions(self.review, self.decisions('resolved'), self.project, 7, approved=True)
        self.assertEqual(next(i for i in result['issues'] if i['id'] == self.issue['id'])['confirmed_value'], 0)

    def test_change_after_confirmation_reopens_question(self):
        self.project['etapes'][0]['cycle_s'] = 35
        result = apply_decisions(self.review, self.decisions('resolved'), self.project, 7, approved=True)
        self.project['etapes'][0]['cycle_s'] = 42
        with self.assertRaisesRegex(ValueError, 'Répondre'):
            apply_decisions(result, [], self.project, 7, approved=True)

    def test_unknown_cannot_hide_a_filled_value(self):
        self.project['etapes'][0]['cycle_s'] = 35
        with self.assertRaisesRegex(ValueError, 'Effacer'):
            apply_decisions(self.review, self.decisions(), self.project, 7)

    def test_unknown_issue_and_repeated_decisions_are_rejected(self):
        with self.assertRaises(ValueError):
            apply_decisions(self.review, [{'id': 'fake', 'status': 'resolved'}], self.project, 7)
        decision = {'id': self.issue['id'], 'status': 'unknown'}
        with self.assertRaises(ValueError):
            apply_decisions(self.review, [decision, decision], self.project, 7)

    def test_retouche_requires_human_acknowledgement(self):
        review = build_review(self.project, [], self.rows, ['Branche de retouche à vérifier, non représentée.'])
        self.assertTrue(any(i['kind'] == 'structure' and i['target'].get('champ') == 'retouche' for i in review['issues']))

    def test_output_scope_does_not_cancel_zero_input(self):
        rows = [{'text': 'Les étapes sont lavage puis séchage. Avant séchage, le stock est 0 pièce et l’attente 0 minute. Après séchage, 11 pièces attendent l’expédition pendant 18 minutes.'}]
        f = dict(champ='stock_avant', etape='séchage', valeur=11, unite='pièces', statut='actuel',
                 sources=[1], preuve='Après séchage, 11 pièces attendent l’expédition pendant 18 minutes.')
        p, _, _ = build_project({'segments': rows}, [f])
        self.assertEqual((p['etapes'][1]['stock_avant'], p['etapes'][1]['attente_avant_min']), (0, 0))
        self.assertEqual((p['sortie']['stock'], p['sortie']['attente_min']), (11, 18))

    def test_duration_cannot_be_an_operation(self):
        text = 'Les étapes sont découpe puis emballage. Je suis Lina, responsable de l’emballage. Notre cycle est 32 secondes.'
        f = dict(champ='cycle_s', etape='32 secondes', valeur=32, unite='secondes', statut='actuel', sources=[1], preuve='Notre cycle est 32 secondes.')
        p, _, _ = build_project({'segments': [{'text': text}]}, [f])
        self.assertEqual([s['nom'] for s in p['etapes']], ['découpe', 'emballage'])
        self.assertEqual(p['etapes'][1]['cycle_s'], 32)


if __name__ == '__main__':
    unittest.main()
