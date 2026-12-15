#!/bin/sh
set -eu

# Preview deployments currently share the production DATABASE_URL. Never run
# schema changes from a preview build. Vercel provides VERCEL_ENV at build time.
case "${VERCEL_ENV:-}" in
    production)
        python manage.py migrate --noinput
        ;;
    preview|development)
        ;;
    *)
        echo "VERCEL_ENV must be production, preview, or development" >&2
        exit 2
        ;;
esac

python manage.py collectstatic --noinput
