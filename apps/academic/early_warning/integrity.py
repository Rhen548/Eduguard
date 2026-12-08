"""Canonical integrity seals for append-only academic evidence."""
import hashlib
import json
import math
from datetime import datetime, date, timezone
from django.core import signing
from django.core.exceptions import ValidationError


def encode(value):
    if isinstance(value, datetime):
        if value.tzinfo is None: raise ValueError('Evidence timestamps must be timezone-aware.')
        return value.astimezone(timezone.utc).isoformat(timespec='microseconds')
    if isinstance(value, date): return value.isoformat()
    raise TypeError('Unexpected evidence value.')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False,default=encode).encode()).hexdigest()


def seal(record):
    body={field.attname:getattr(record,field.attname) for field in record._meta.concrete_fields if field.name!='content_signature'}
    return signing.Signer(salt='eduguard.early-warning.'+record.__class__.__name__+'.v1').sign(digest(body))


def json_score_matches(left, right):
    """MySQL JSON's decimal rendering can move a binary64 score by an ULP.

    Restrict this to finite unit-interval numbers, within two representable
    floats. Integrity seals still have to match exactly; this is not an HMAC
    tolerance and cannot make a modified signed score valid.
    """
    if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=1 for value in (left,right)):
        return False
    return abs(left-right)<=2*max(math.ulp(left),math.ulp(right))


def _legacy_prediction_body(record, body):
    # Old predictions were sealed before MySQL serialized their JSON. Rebuild
    # only the two duplicated score numbers from their signed FloatFields.
    # Accept only if this reconstruction reproduces the original signed digest.
    if record._meta.label_lower!='academic.earlywarningmodelprediction':return None
    output=body.get('output')
    if not isinstance(output,dict):return None
    pairs={'uncalibrated_model_score':'model_score','research_threshold':'threshold'}
    if not all(json_score_matches(output.get(key),body.get(field)) for key,field in pairs.items()):return None
    return {**body,'output':{**output,**{key:body[field] for key,field in pairs.items()}}}


def verify(record):
    try:
        signer=signing.Signer(salt='eduguard.early-warning.'+record.__class__.__name__+'.v1')
        expected=signer.unsign(record.content_signature)
        body={field.attname:getattr(record,field.attname) for field in record._meta.concrete_fields if field.name!='content_signature'}
        if expected!=digest(body):
            original=_legacy_prediction_body(record,body)
            if original is None or expected!=digest(original):raise signing.BadSignature('Evidence differs from its seal.')
    except (signing.BadSignature,TypeError,ValueError) as error:
        raise ValidationError('Stored Early Warning evidence failed its integrity check.') from error
    return True
