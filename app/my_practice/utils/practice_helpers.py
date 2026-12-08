"""
Practice-related utility functions for multi-practice support.
"""


def switch_practice(request, practice_slug):
    """
    Switch current practice by slug.

    Args:
        request: HttpRequest
        practice_slug: URL slug of practice to switch to

    Returns:
        True if successful, False if practice not found or user has no access
    """
    from ..models import Practice

    if not request.user.is_authenticated:
        return False

    practice = Practice.objects.filter(
        slug=practice_slug, users=request.user, is_active=True
    ).first()

    if practice:
        request.session["current_practice_slug"] = practice.slug
        request.current_practice = practice
        return True

    return False


def get_user_practices(user):
    """
    Get all practices a user has access to.

    Args:
        user: User instance

    Returns:
        QuerySet of Practice objects (ordered by ownership, then name)
    """
    if not user.is_authenticated:
        return []

    return user.practices.filter(is_active=True).order_by("-memberships__is_owner", "name")


def is_practice_owner(user, practice):
    """
    Check if user is owner of practice.

    Args:
        user: User instance
        practice: Practice instance

    Returns:
        bool: True if user owns practice
    """
    if not user.is_authenticated or not practice:
        return False

    from ..models import UserPractice

    return UserPractice.objects.filter(user=user, practice=practice, is_owner=True).exists()
