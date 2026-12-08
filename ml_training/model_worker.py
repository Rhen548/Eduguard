"""Trusted final-model worker. Reads seven features from stdin; writes JSON only.
No Django connection, school/student identifiers, training or file writes.
"""
from pathlib import Path
import sys
import json

# -I omits the script directory; restore only this trusted local module path.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from research_predict import score_payload


def main():
    try:
        raw=sys.stdin.read(65537)
        if len(raw)>65536:raise ValueError('Input is too large.')
        payload=json.loads(raw,parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Non-finite input.')))
        if not isinstance(payload,dict) or set(payload)!={'cutoff_day','features'}:raise ValueError('Only cutoff_day and the seven feature values are accepted.')
        result=score_payload(payload,use_final=True)
        print(json.dumps(result,allow_nan=False))
    except Exception:
        print(json.dumps({'status':'model_unavailable','research_only':True}))
        return 2
    return 0


if __name__=='__main__':raise SystemExit(main())
