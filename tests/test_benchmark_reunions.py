import unittest
import json
from pathlib import Path

from benchmark_reunions import score
from evaluate_extraction import checks_for
from extraction_structuree import build_project


class BenchmarkScoringTest(unittest.TestCase):
    def test_numeric_value_invented_for_explicitly_unknown_field_is_penalized(self):
        result = score([
            {'field': 'cycle_s', 'expected': 40, 'actual': 40, 'passed': True},
            {'field': 'va_s', 'expected': None, 'actual': 0, 'passed': False}])
        self.assertEqual(result['accuracy'], .5)
        self.assertEqual(result['invented_fields'], 1)

    def test_saved_development_model_responses(self):
        fixtures = json.loads((Path(__file__).parent / 'benchmark_development_responses.json').read_text(encoding='utf8'))
        self.assertGreaterEqual(len(fixtures), 3)
        for fixture in fixtures:
            case = fixture['case']
            with self.subTest(case=case['name']):
                project, notes, _ = build_project({'segments': [{'text': t} for t in case['segments']]}, fixture['facts'])
                self.assertEqual([c for c in checks_for(case, project, notes) if not c['passed']], [])

    def test_unknown_defaults_cannot_inflate_accuracy(self):
        checks = [{'field': 'cycle_s', 'expected': 30, 'actual': None, 'passed': False}]
        checks += [{'field': 'va_s_non_mentionne', 'expected': None, 'actual': None, 'passed': True}] * 20
        result = score(checks)
        self.assertEqual(result['accuracy'], 0)
        self.assertEqual(result['missing'], 1)

    def test_zero_is_measured_and_invention_is_reported(self):
        result = score([
            {'field': 'stock_avant', 'expected': 0, 'actual': 0, 'passed': True},
            {'field': 'va_s_non_mentionne', 'expected': None, 'actual': 10, 'passed': False},
            {'field': 'cycle_s', 'expected': 30, 'actual': 40, 'passed': False}])
        self.assertEqual(result['total'], 3)
        self.assertAlmostEqual(result['accuracy'], 1 / 3)
        self.assertEqual(result['wrong'], 1)
        self.assertEqual(result['invented_fields'], 1)
