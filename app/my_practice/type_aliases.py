"""Type aliases shared across the app.

``StrOrPromise`` is the type of a string that may be translated lazily: what
``gettext_lazy`` returns at class-definition time (``success_message``, choice
labels, ``page_title``) as well as a plain ``str``. Annotate such attributes
with it instead of ``str``, which mypy rejects for a lazy string.

django-stubs-ext ships the same alias, but it is a dev-only dependency and
this one has to import at runtime too.
"""

from typing import TYPE_CHECKING, TypeAlias

from django.utils.functional import Promise

if TYPE_CHECKING:
    from django.utils.functional import _StrPromise

    StrOrPromise: TypeAlias = str | _StrPromise
else:
    StrOrPromise: TypeAlias = str | Promise
