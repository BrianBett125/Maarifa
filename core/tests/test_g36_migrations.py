from importlib import import_module

import pytest

from core.models import FeatureFlag, Permission, Role, Setting
from core.values import ScopeType

pytestmark = pytest.mark.django_db


class HistoricalApps:
    def get_model(self, app_label, model_name):
        return {
            ('core', 'Setting'): Setting,
            ('core', 'FeatureFlag'): FeatureFlag,
            ('core', 'Permission'): Permission,
            ('core', 'Role'): Role,
        }[(app_label, model_name)]


def test_g36_seed_defaults_flags_permissions_and_roles():
    assert Setting.objects.get(
        key='quizzes.max_questions', scope_type=ScopeType.GLOBAL, scope_id=None,
    ).value == 100
    assert FeatureFlag.objects.get(key='quizzes').enabled is False
    assert FeatureFlag.objects.get(key='self_assessment').enabled is False
    assert Permission.objects.filter(
        codename__in=('quiz.view', 'quiz.manage', 'self_assessment.manage')
    ).count() == 3
    owner = Role.objects.get(name='owner')
    assert set(owner.permissions.values_list('codename', flat=True)) >= {
        'quiz.view', 'quiz.manage', 'self_assessment.manage',
    }
    viewer = Role.objects.get(name='viewer')
    assert set(viewer.permissions.values_list('codename', flat=True)) >= {
        'quiz.view', 'self_assessment.manage',
    }


def test_g36_migration_seed_is_idempotent_and_reverse_preserves_operator_values():
    migration = import_module('core.migrations.0033_g36_quiz_defaults')
    setting = Setting.objects.get(
        key='quizzes.max_questions', scope_type=ScopeType.GLOBAL, scope_id=None,
    )
    setting.value = 70
    setting.description = 'Operator question cap'
    setting.save(update_fields=['value', 'description', 'updated_at'])
    quizzes = FeatureFlag.objects.get(key='quizzes')
    quizzes.enabled = True
    quizzes.rollout = {'percentage': 25}
    quizzes.save(update_fields=['enabled', 'rollout', 'updated_at'])

    migration.seed(HistoricalApps(), None)
    migration.unseed(HistoricalApps(), None)

    setting.refresh_from_db()
    quizzes.refresh_from_db()
    assert (setting.value, setting.description) == (70, 'Operator question cap')
    assert (quizzes.enabled, quizzes.rollout) == (True, {'percentage': 25})
    assert not Permission.objects.filter(
        codename__in=('quiz.view', 'quiz.manage', 'self_assessment.manage')
    ).exists()
