"""Small compatibility adapter for the established username POST contract."""

from allauth.account.forms import LoginForm


class MaarifaLoginForm(LoginForm):
    """Accept legacy ``username`` posts while allauth calls the field ``login``."""

    def __init__(self, *args, **kwargs):
        data = kwargs.get("data")
        if data is not None and "username" in data and "login" not in data:
            data = data.copy()
            data["login"] = data["username"]
            kwargs["data"] = data
        super().__init__(*args, **kwargs)
