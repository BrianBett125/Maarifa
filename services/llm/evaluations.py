"""Offline golden-contract evaluator used as the AI release gate."""

import json
import re
from pathlib import Path
from jsonschema import ValidationError as SchemaValidationError

from .inputs import validate_input
from .schemas import CAPABILITIES, output_schema_for_payload, validate_output

FIXTURE = Path(__file__).resolve().parents[2] / 'contracts' / 'llm' / 'v1' / 'fixtures' / 'valid.json'
G44_CORPUS = Path(__file__).resolve().parents[2] / 'evals' / 'llm' / 'g44_quality.json'


def evaluate_contract_fixtures():
    """Return a per-capability score and failure details without a provider call."""
    cases = json.loads(FIXTURE.read_text(encoding='utf-8'))
    results = {}
    for capability in CAPABILITIES:
        fixture = cases.get(capability)
        if not fixture:
            results[capability] = {'score': 0.0, 'error': 'missing_golden_fixture'}
            continue
        try:
            validate_input(capability, fixture['input'])
            validate_output(capability, fixture['output'])
        except Exception as exc:  # validation failure is a red capability result
            results[capability] = {'score': 0.0, 'error': type(exc).__name__}
        else:
            results[capability] = {'score': 1.0, 'error': None}
    return results


def regression_self_test():
    """Prove that the evaluator rejects a deliberately broken required field."""
    broken = {'key_points': ['Missing required summary.']}
    try:
        validate_output('summarize', broken)
    except SchemaValidationError:
        return True
    return False


def evaluate_live_capabilities():
    """Run one labeled probe per capability through its configured local adapter."""
    from .adapter import ClaudeCodeAdapter
    from .embeddings import FastEmbedAdapter

    probes = {
        'summarize': {'text': 'Gravity attracts objects with mass. More mass increases force. Greater distance weakens it. Earth pulls objects toward its center.', 'max_words': 60},
        'explain': {'concept': 'gravity', 'context': 'Gravity is a pull between objects with mass. More mass creates a stronger pull.', 'level': 'beginner'},
        'categorize': {'text': 'Plant cell biology: cellulose walls and chlorophyll photosynthesis.'},
        'quiz': {'source': 'Chlorophyll absorbs light energy for photosynthesis. Cellulose forms plant cell walls.', 'count': 3, 'types': ['mc', 'open'], 'difficulty': 'easy'},
        'cards': {'source': 'Chlorophyll absorbs light energy for photosynthesis. Cellulose forms plant cell walls.', 'count': 2},
        'embed': {'texts': ['Chlorophyll absorbs light for photosynthesis.', 'Plants use chlorophyll to capture sunlight.', 'Medieval trade routes connected cities.']},
        'grade': {'items': [{'prompt': 'What absorbs light for photosynthesis?', 'rubric': 'Correct: identifies chlorophyll as the light-absorbing pigment.', 'answer': 'Chlorophyll captures the light.'}]},
    }
    providers = {
        'embed': FastEmbedAdapter(),
    }
    results = {}
    for capability in CAPABILITIES:
        if capability in {'recommend', 'gaps', 'objectives'}:
            continue
        payload = probes[capability]
        validate_input(capability, payload)
        adapter = providers.get(capability) or ClaudeCodeAdapter()
        try:
            generated = adapter.generate(capability, payload, output_schema_for_payload(capability, payload))
            output = generated['output']
            validate_output(capability, output, schema=output_schema_for_payload(capability, payload))
            score, detail = _score_probe(capability, payload, output)
            results[capability] = {'score': score, 'error': None, 'details': detail,
                                   'model': generated.get('model', '')}
        except Exception as exc:
            results[capability] = {'score': 0.0, 'error': type(exc).__name__,
                                   'details': {'rubric': 'provider_or_contract_failure'}}
    results.update(evaluate_live_g44_quality())
    return results


def _f1(expected, predicted):
    expected, predicted = set(expected), set(predicted)
    true_positive = len(expected & predicted)
    if not expected and not predicted:
        return 1.0
    precision = true_positive / len(predicted) if predicted else 0.0
    recall = true_positive / len(expected) if expected else 0.0
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _normal_topic(value):
    return ' '.join(re.findall(r'[a-z0-9]+', value.casefold()))


def evaluate_live_g44_quality():
    """Score G4.4 against held-out labels using the plan's three quality metrics."""
    from .adapter import ClaudeCodeAdapter

    corpus = json.loads(G44_CORPUS.read_text(encoding='utf-8'))
    adapter = ClaudeCodeAdapter()
    results = {}

    expected_recommendations, predicted_recommendations = set(), set()
    recommendation_errors = []
    recommendation_models = set()
    for case in corpus['recommendations']:
        payload = case['input']
        try:
            validate_input('recommend', payload)
            generated = adapter.generate('recommend', payload, output_schema_for_payload('recommend', payload))
            if generated.get('model'):
                recommendation_models.add(str(generated['model'])[:120])
            output = generated['output']
            validate_output('recommend', output)
            expected_recommendations.update(tuple(row) for row in case['relevant'])
            predicted_recommendations.update(
                (row['content_type'], row['object_id']) for row in output['recommendations']
            )
        except Exception as exc:
            recommendation_errors.append(type(exc).__name__)
    recommendation_score = _f1(expected_recommendations, predicted_recommendations)
    results['recommendation_relevance'] = {
        'score': 0.0 if recommendation_errors else recommendation_score,
        'error': ','.join(recommendation_errors) or None,
        'model': ','.join(sorted(recommendation_models)),
        'details': {'metric': 'recommendation_relevance_f1', 'cases': len(corpus['recommendations'])},
    }

    gap_matches = gap_fp = gap_fn = 0
    gap_errors = []
    gap_models = set()
    for case in corpus['gaps']:
        payload = case['input']
        try:
            validate_input('gaps', payload)
            generated = adapter.generate('gaps', payload, output_schema_for_payload('gaps', payload))
            if generated.get('model'):
                gap_models.add(str(generated['model'])[:120])
            output = generated['output']
            validate_output('gaps', output)
            expected = {_normal_topic(topic) for topic in case['expected']}
            predicted = {_normal_topic(row['topic']) for row in output['gaps']}
            matched = {
                topic for topic in expected
                if any(all(word in candidate.split() for word in topic.split()) for candidate in predicted)
            }
            gap_matches += len(matched)
            gap_fp += sum(
                not any(all(word in candidate.split() for word in target.split()) for target in expected)
                for candidate in predicted
            )
            gap_fn += len(expected) - len(matched)
        except Exception as exc:
            gap_errors.append(type(exc).__name__)
    gap_score = (2 * gap_matches / (2 * gap_matches + gap_fp + gap_fn)) if 2 * gap_matches + gap_fp + gap_fn else 1.0
    results['gap_agreement'] = {
        'score': 0.0 if gap_errors else gap_score,
        'error': ','.join(gap_errors) or None,
        'model': ','.join(sorted(gap_models)),
        'details': {'metric': 'labeled_topic_f1', 'cases': len(corpus['gaps'])},
    }

    objective_scores, objective_errors = [], []
    objective_models = set()
    for case in corpus['objectives']:
        payload = case['input']
        try:
            validate_input('objectives', payload)
            generated = adapter.generate('objectives', payload, output_schema_for_payload('objectives', payload))
            if generated.get('model'):
                objective_models.add(str(generated['model'])[:120])
            output = generated['output']
            validate_output('objectives', output)
            text = ' '.join(output['objectives']).casefold()
            coverage = sum(
                any(option.casefold() in text for option in concept_group)
                for concept_group in case['concepts']
            ) / len(case['concepts'])
            verb_pattern = re.compile(r'^(?:' + '|'.join(re.escape(verb) for verb in case['verbs']) + r')\b', re.I)
            actionable = sum(bool(verb_pattern.search(objective.strip())) for objective in output['objectives']) / len(output['objectives'])
            objective_scores.append(min(coverage, actionable))
        except Exception as exc:
            objective_errors.append(type(exc).__name__)
            objective_scores.append(0.0)
    results['objectives_quality'] = {
        'score': 0.0 if objective_errors else sum(objective_scores) / len(objective_scores),
        'error': ','.join(objective_errors) or None,
        'model': ','.join(sorted(objective_models)),
        'details': {'metric': 'minimum_concept_coverage_actionability', 'cases': len(corpus['objectives'])},
    }
    return results


def _score_probe(capability, payload, output):
    """Small deterministic rubrics that fail on invalid or materially regressed output."""
    text = json.dumps(output, ensure_ascii=False).casefold()
    if capability == 'summarize':
        facts = [
            ('gravity', 'attract'), ('mass', 'force'), ('distance', 'weaken'), ('earth', 'center'),
        ]
        score = sum(all(token in text for token in group) for group in facts) / len(facts)
        return score, {'rubric': 'required_fact_coverage', 'facts': len(facts)}
    if capability == 'explain':
        facts = [('gravity', 'pull'), ('mass', 'stronger')]
        score = sum(all(token in text for token in group) for group in facts) / len(facts)
        return score, {'rubric': 'source_fact_coverage', 'facts': len(facts)}
    if capability == 'categorize':
        tags = {tag.casefold() for tag in output.get('tags', [])}
        expected = {'plants', 'cells'}
        return len(tags & expected) / len(expected), {'rubric': 'expected_tag_recall'}
    if capability == 'recommend':
        allowed = {(row['content_type'], row['object_id']) for row in payload['recent']}
        rows = output['recommendations']
        valid = bool(rows) and all((row['content_type'], row['object_id']) in allowed for row in rows)
        return float(valid), {'rubric': 'grounded_recommendation_ids', 'count': len(rows)}
    if capability == 'quiz':
        questions = output['questions']
        grounded = all(any(term in (q['prompt_md'] + q.get('explanation_md', '')).casefold()
                           for term in ('chlorophyll', 'cellulose', 'photosynthesis', 'plant'))
                       for q in questions)
        return float(len(questions) >= 3 and grounded), {'rubric': 'count_and_source_grounding'}
    if capability == 'cards':
        cards = output['cards']
        grounded = all(any(term in (card['front_md'] + card['back_md']).casefold()
                           for term in ('chlorophyll', 'cellulose', 'photosynthesis', 'plant'))
                       for card in cards)
        return float(len(cards) >= 2 and grounded), {'rubric': 'count_and_source_grounding'}
    if capability == 'gaps':
        rows = output['gaps']
        weak = [row for row in rows if 'plant' in row['topic'].casefold()]
        strong = [row for row in rows if 'photosynthesis' in row['topic'].casefold()]
        return float(bool(weak) and not strong), {'rubric': 'weak_vs_strong_topic_ranking'}
    if capability == 'objectives':
        objectives = output['objectives']
        actionable = ('describe', 'explain', 'identify', 'compare', 'outline', 'demonstrate', 'analyze', 'analyse')
        covered = sum(any(token in item.casefold() for token in ('photosynthesis', 'chlorophyll', 'light')) for item in objectives)
        verb = any(item.casefold().startswith(actionable) for item in objectives)
        return float(bool(objectives) and covered > 0 and verb), {'rubric': 'coverage_and_actionability'}
    if capability == 'embed':
        vectors = output['vectors']
        if len(vectors) != 3:
            return 0.0, {'rubric': 'semantic_embedding_order'}
        def cosine(left, right):
            return sum(a * b for a, b in zip(left, right)) / max(
                1e-12, (sum(a*a for a in left) * sum(b*b for b in right)) ** 0.5,
            )
        return float(cosine(vectors[0], vectors[1]) > cosine(vectors[0], vectors[2])), {'rubric': 'semantic_embedding_order'}
    if capability == 'grade':
        return float(output['grades'][0]['grade'] == 'correct'), {'rubric': 'labeled_grade_agreement'}
    return 0.0, {'rubric': 'missing'}
