"""Tests for the Vercel deployment branch of the settings.

Like ``test_production_settings.py``, every assertion here starts a fresh
interpreter, because settings are evaluated once at import. That is the only
honest way to check what ``VERCEL=1`` does, and it is exactly what a real Vercel
deploy does.

These cover the claims the Vercel branch makes: production mode is on, the
deployment hostnames are allowed and trusted for CSRF, the browser origin a form
posts from is trusted, TLS to Neon is required, WhiteNoise is not added (the
Vercel CDN serves static files), and a local checkout is unaffected. The final
test checks the deploy files Vercel reads are present and correct.
"""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANAGE = PROJECT_ROOT / 'manage.py'

# Must satisfy Django's deploy check: >= 50 characters, >= 5 unique characters.
STRONG_SECRET_KEY = 'pytest-deploy-check-key-9f3c1a7e5b2d8046c9f1a3e7b5d20846'

_DUMP_SETTINGS = """
import json
import django

django.setup()
from django.conf import settings

payload = {
    "DEBUG": settings.DEBUG,
    "DB_OPTIONS": settings.DATABASES["default"].get("OPTIONS", {}),
    "MIDDLEWARE": settings.MIDDLEWARE,
    "ALLOWED_HOSTS": settings.ALLOWED_HOSTS,
    "CSRF_TRUSTED_ORIGINS": settings.CSRF_TRUSTED_ORIGINS,
    "STATICFILES_BACKEND": settings.STORAGES["staticfiles"]["BACKEND"],
    "STATIC_ROOT": str(settings.STATIC_ROOT),
}
print("__SETTINGS__" + json.dumps(payload))
"""


def _env(**overrides):
    """A copy of the current environment with every relevant variable pinned.

    ``ll_project.settings`` calls ``load_dotenv(BASE_DIR / '.env')``, and
    ``load_dotenv`` does not override a variable that is already set. Pinning
    each variable here shields the tests from whatever a developer has in
    ``.env`` or their shell, so no assertion depends on the local machine.
    """
    env = os.environ.copy()
    env['DJANGO_SECRET_KEY'] = STRONG_SECRET_KEY
    env['DJANGO_SETTINGS_MODULE'] = 'll_project.settings'
    env['DJANGO_DEBUG'] = 'True'        # the deterministic local default
    env['DJANGO_ALLOWED_HOSTS'] = ''    # no ambient hosts; tests set what they need
    for name in ('STACK', 'DATABASE_URL', 'VERCEL', 'VERCEL_URL',
                 'VERCEL_PROJECT_PRODUCTION_URL', 'DJANGO_CSRF_TRUSTED_ORIGINS'):
        env.pop(name, None)
    env.update(overrides)
    return env


def _settings(**overrides):
    """Return the settings snapshot for a fresh interpreter with these vars."""
    result = subprocess.run(
        [sys.executable, '-c', _DUMP_SETTINGS],
        cwd=PROJECT_ROOT,
        env=_env(**overrides),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    marker = '__SETTINGS__'
    line = next(
        line for line in result.stdout.splitlines() if line.startswith(marker)
    )
    return json.loads(line[len(marker):])


def test_vercel_environment_enables_production_mode():
    data = _settings(
        VERCEL='1',
        VERCEL_URL='maarifa-abc123.vercel.app',
        VERCEL_PROJECT_PRODUCTION_URL='maarifa.vercel.app',
        DATABASE_URL='postgres://user:pw@host:5432/appdb',
    )

    assert data['DEBUG'] is False
    # Neon Postgres, provisioned through Vercel, requires TLS.
    assert data['DB_OPTIONS'].get('sslmode') == 'require'


def test_vercel_allows_and_trusts_its_deployment_hosts():
    data = _settings(
        VERCEL='1',
        VERCEL_URL='maarifa-abc123.vercel.app',
        VERCEL_PROJECT_PRODUCTION_URL='maarifa.vercel.app',
        DATABASE_URL='postgres://user:pw@host:5432/appdb',
    )

    # Both hostnames are allowed: the immutable deployment URL and the stable
    # production alias are different hosts, and a request can arrive at either.
    assert 'maarifa-abc123.vercel.app' in data['ALLOWED_HOSTS']
    assert 'maarifa.vercel.app' in data['ALLOWED_HOSTS']
    # CSRF needs the full https origin a browser posts from, not just the host.
    assert 'https://maarifa-abc123.vercel.app' in data['CSRF_TRUSTED_ORIGINS']
    assert 'https://maarifa.vercel.app' in data['CSRF_TRUSTED_ORIGINS']


def test_vercel_merges_operator_hosts_without_duplicating():
    data = _settings(
        VERCEL='1',
        VERCEL_URL='maarifa.vercel.app',
        DJANGO_ALLOWED_HOSTS='maarifa.vercel.app,custom.example.com',
        DATABASE_URL='postgres://user:pw@host:5432/appdb',
    )

    # The operator's hosts survive and the platform host is not added twice.
    assert data['ALLOWED_HOSTS'].count('maarifa.vercel.app') == 1
    assert 'custom.example.com' in data['ALLOWED_HOSTS']


def test_operator_can_trust_a_custom_csrf_origin():
    data = _settings(
        DJANGO_CSRF_TRUSTED_ORIGINS='https://maarifa.example.com, https://www.maarifa.example.com',
        DJANGO_DEBUG='False',
        DJANGO_ALLOWED_HOSTS='maarifa.example.com',
    )

    assert data['CSRF_TRUSTED_ORIGINS'] == [
        'https://maarifa.example.com',
        'https://www.maarifa.example.com',
    ]


def test_vercel_does_not_add_whitenoise():
    data = _settings(
        VERCEL='1',
        VERCEL_URL='maarifa.vercel.app',
        DATABASE_URL='postgres://user:pw@host:5432/appdb',
    )

    # The Vercel CDN serves collected static files, so WhiteNoise is unnecessary
    # and its manifest storage would only risk a missing-manifest error.
    assert 'whitenoise.middleware.WhiteNoiseMiddleware' not in data['MIDDLEWARE']
    assert data['STATICFILES_BACKEND'] == (
        'django.contrib.staticfiles.storage.StaticFilesStorage'
    )
    assert data['STATIC_ROOT'].endswith('staticfiles')


def test_local_development_is_unaffected_when_vercel_is_unset():
    data = _settings(DJANGO_DEBUG='True')

    assert data['DEBUG'] is True
    assert data['DB_OPTIONS'].get('sslmode') is None
    assert data['CSRF_TRUSTED_ORIGINS'] == []


def test_vercel_deploy_files_are_present_and_correct():
    config = json.loads((PROJECT_ROOT / 'vercel.json').read_text())
    # The function is keyed by the resolved WSGI entrypoint; Vercel reads
    # WSGI_APPLICATION from settings to find it.
    assert 'll_project/wsgi.py' in config['functions']
    assert config['functions']['ll_project/wsgi.py']['maxDuration'] >= 30

    # Vercel reads .python-version; the project pins the version CI tests on.
    assert (PROJECT_ROOT / '.python-version').read_text().strip() == '3.14'
    assert config['buildCommand'] == 'bash bin/vercel_build.sh'
    assert (PROJECT_ROOT / 'bin/vercel_build.sh').is_file()


def test_vercel_can_serialize_settings_before_django_setup():
    """Vercel inspects settings before app setup; settings must be serializable."""
    result = subprocess.run(
        [
            sys.executable,
            '-c',
            (
                'import json; from django.conf import settings; '
                '_ = settings.INSTALLED_APPS; '
                'json.dumps(vars(settings._wrapped), default=str)'
            ),
        ],
        cwd=PROJECT_ROOT,
        env=_env(VERCEL='1'),
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_vercel_build_runs_migrations_only_in_production(tmp_path):
    fake_bin = tmp_path / 'bin'
    fake_bin.mkdir()
    commands_file = tmp_path / 'commands.txt'
    fake_python = fake_bin / 'python'
    fake_python.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$VERCEL_BUILD_COMMANDS_FILE"\n'
    )
    fake_python.chmod(fake_python.stat().st_mode | stat.S_IXUSR)

    def run_build(environment):
        env = os.environ.copy()
        env['PATH'] = f'{fake_bin}{os.pathsep}{env["PATH"]}'
        env['VERCEL_ENV'] = environment
        env['VERCEL_BUILD_COMMANDS_FILE'] = str(commands_file)
        result = subprocess.run(
            ['sh', str(PROJECT_ROOT / 'bin/vercel_build.sh')],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        commands = commands_file.read_text().splitlines()
        commands_file.unlink()
        return commands

    assert run_build('preview') == ['manage.py collectstatic --noinput']
    assert run_build('production') == [
        'manage.py migrate --noinput',
        'manage.py collectstatic --noinput',
    ]
