import pytest

from core.models import Setting
from core.values import ScopeType, ValueType
from paths.forms import LessonForm

pytestmark = pytest.mark.django_db


def test_default_lesson_estimate_tracks_the_config_setting(user):
    Setting.objects.update_or_create(
        key='paths.default_lesson_minutes', scope_type=ScopeType.GLOBAL,
        scope_id=None,
        defaults={'value': 45, 'value_type': ValueType.INT},
    )
    form = LessonForm(owner=user)
    assert form.fields['estimate_minutes'].initial == 45
