from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'

    def ready(self):
        from allauth.account.signals import user_signed_up

        from core.rbac import assign_owner_role

        user_signed_up.connect(
            lambda sender, request, user, **kwargs: assign_owner_role(user),
            dispatch_uid='accounts.assign_owner_role_on_signup',
        )
