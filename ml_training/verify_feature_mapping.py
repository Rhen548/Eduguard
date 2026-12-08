"""Deterministic parity fixture for the original OULAD feature builders.
No dataset import, training, student identities or file writes.
"""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
import pandas as pd
from oulad_tuning_features import build_extended_features,EXTENDED_PRIMARY


def main():
    info=pd.DataFrame([{'code_module':'CHECK','code_presentation':'CHECK','id_student':i,'final_result':'Pass'} for i in [1,2,3]])
    registration=pd.DataFrame([{'code_module':'CHECK','code_presentation':'CHECK','id_student':i,'date_registration':0,'date_unregistration':float('nan')} for i in [1,2,3]])
    assessments=pd.DataFrame([{'id_assessment':1,'code_module':'CHECK','code_presentation':'CHECK','assessment_type':'TMA','date':10},
                              {'id_assessment':2,'code_module':'CHECK','code_presentation':'CHECK','assessment_type':'CMA','date':15},
                              {'id_assessment':3,'code_module':'CHECK','code_presentation':'CHECK','assessment_type':'Exam','date':20}])
    submissions=pd.DataFrame([{'id_assessment':1,'id_student':1,'date_submitted':9,'is_banked':0,'score':0},
                             {'id_assessment':2,'id_student':1,'date_submitted':14,'is_banked':0,'score':0},
                             {'id_assessment':1,'id_student':3,'date_submitted':9,'is_banked':0,'score':0}])
    frame,_=build_extended_features(info,registration,assessments,submissions,cutoff=56)
    rows={str(int(row.id_student)):{name:None if pd.isna(row[name]) else float(row[name]) for name in EXTENDED_PRIMARY} for _,row in frame.iterrows()}
    print(json.dumps(rows,allow_nan=False))


if __name__=='__main__':main()
