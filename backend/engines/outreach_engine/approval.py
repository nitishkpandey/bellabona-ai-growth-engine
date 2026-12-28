"""Who may review a draft, and that a decision only counts for the text that was on screen.

The Draft model itself withdraws an approval whenever its text changes. Nothing here can send.
"""

from django.contrib.auth.models import PermissionsMixin

from outreach.models import Draft


def can_review(user: object) -> bool:
    return isinstance(user, PermissionsMixin) and user.has_perm("outreach.review_draft")


def review_shown_text(draft: Draft, user, *, approve: bool) -> bool:
    """Save the decision. False, and nothing saved, if the text differs from the stored draft."""
    shown = {name: getattr(draft, name).replace("\r\n", "\n") for name in Draft.CONTENT}
    if shown != Draft.objects.filter(pk=draft.pk).values(*Draft.CONTENT).get():
        return False
    draft.review(user, approve=approve)
    return True
