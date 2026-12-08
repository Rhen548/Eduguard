from django.db.models import Q


def teacher_section_access(user, prefix=""):
    """Section-level monitoring access; this does not grant grade-editing rights."""
    return Q(**{f"{prefix}adviser": user}) | Q(**{
        f"{prefix}teaching_assignments__teacher": user,
        f"{prefix}teaching_assignments__is_active": True,
        f"{prefix}teaching_assignments__subject__is_active": True,
    })
