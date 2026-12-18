from django.core.management.base import BaseCommand, CommandError

from core.config import settings as app_settings
from services.llm.evaluations import (
    evaluate_contract_fixtures, evaluate_live_capabilities, regression_self_test,
)
from services.llm.models import AIQualityRun


class Command(BaseCommand):
    help = 'Evaluate versioned AI contract fixtures or live probes and fail below configured thresholds.'

    def add_arguments(self, parser):
        parser.add_argument('--self-test', action='store_true', help='Verify a broken required output fails evaluation.')
        parser.add_argument('--live', action='store_true', help='Run labeled probes through the configured local model adapters.')

    def handle(self, *args, **options):
        if options['self_test'] and not regression_self_test():
            raise CommandError('AI evaluation regression self-test did not detect invalid output.')
        results = evaluate_live_capabilities() if options['live'] else evaluate_contract_fixtures()
        failures = []
        quality_defaults = {
            'recommendation_relevance': 0.8,
            'gap_agreement': 0.7,
            'objectives_quality': 0.85,
        }
        for capability, result in results.items():
            raw_threshold = app_settings.get(
                f'ai.eval.threshold.{capability}',
                default=quality_defaults.get(capability, 1.0),
            )
            try:
                threshold = min(1.0, max(0.0, float(raw_threshold)))
            except (TypeError, ValueError, OverflowError):
                threshold = 1.0
            passed = result['score'] >= threshold
            AIQualityRun.objects.create(
                capability=capability, score=result['score'], threshold=threshold,
                passed=passed, details={
                    **result.get('details', {}), 'error': result['error'],
                    'suite': 'live_probe' if options['live'] else 'offline_contract_fixture',
                    'model': result.get('model', ''),
                },
            )
            self.stdout.write(
                f'{capability}: {result["score"]:.3f} / {threshold:.3f} '
                f'{"PASS" if passed else "FAIL"}'
            )
            if not passed:
                failures.append(capability)
        if failures:
            raise CommandError('Capabilities below their configured threshold: ' + ', '.join(failures))
        label = 'AI live quality probes' if options['live'] else 'AI capability contract fixtures'
        self.stdout.write(self.style.SUCCESS(f'All {label} pass.'))
