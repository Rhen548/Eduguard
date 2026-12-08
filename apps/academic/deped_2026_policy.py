"""Versioned, source-verified SY 2026–2027 policy; activation is explicit."""
from decimal import Decimal

SOURCE='https://www.deped.gov.ph/wp-content/uploads/DO_s2026_015r.pdf'
NAME='DepEd DO 015 s.2026 — SY 2026-2027 Grades 4-10'
MINIMA=['0.00','4.68','9.35','14.01','18.68','23.35','28.01','32.68','37.34','42.01','46.67','51.34','56.01','60.67','65.34',
    '70.00','71.18','72.36','73.54','74.72','75.90','77.08','78.26','79.44','80.62','81.80','82.98','84.16','85.34','86.52','87.70','88.88','90.06','91.24','92.42','93.60','94.78','95.96','97.14','98.32','99.50']
TABLE=[{'minimum':float(Decimal(value)),'grade':60+i} for i,value in enumerate(MINIMA)]
SCOPE={'school_year':'2026-2027','minimum_grade':4,'maximum_grade':10,'source':SOURCE,'annex':'D, Table 4, printed page 37 (PDF page 40)',
    'verified_pdf_sha256':'fe166a6f217d91b0d4e1e9eeb4d7974701823436799cd161f07ea9fd69b16aa9'}


def activate(actor):
    from django.db import transaction
    from django.core.exceptions import ValidationError,PermissionDenied
    from .models import GradePolicy
    from .views import user_role
    if not actor.is_active or user_role(actor)!='admin':raise PermissionDenied
    weights={'LANGUAGE':[20,50,30],'MATH_SCIENCE':[20,50,30],'SKILLS':[20,60,20],'GRADE_4_10':[20,50,30]}
    with transaction.atomic():
        list(GradePolicy.objects.select_for_update().values_list('pk',flat=True))
        policy,created=GradePolicy.objects.get_or_create(name=NAME,defaults={'weights':weights,'transmutation':TABLE,
            'passing_grade':75,'created_by':actor,'applicability':SCOPE,'reference':SOURCE+' — Annex D, Table 4. User approved activation on 17 November 2026. Historical gradebooks are retained.'})
        if policy.weights!=weights or policy.transmutation!=TABLE or policy.applicability!=SCOPE:
            raise ValidationError('The existing policy version differs from the verified source. Review before activation.')
        GradePolicy.objects.exclude(pk=policy.pk).filter(is_default=True).update(is_default=False)
        GradePolicy.objects.filter(pk=policy.pk).update(is_default=True)
    return policy,created
