"""Strict temporal input validation shared by the training command/notebook."""
import csv
import hashlib
import json
import math
from datetime import date,datetime
from pathlib import Path

TARGET='next_subject_grade_below_75'
FEATURES=('attendance_rate','current_subject_grade')
COLUMNS=('student_key','subject_key','source_period','source_period_order','source_start','source_end',
    'cutoff_at','school_days','days_present','days_absent','attendance_observed_at','current_subject_grade',
    'grade_observed_at','target_period','target_period_order','target_start','target_end','target_subject_grade','target_observed_at')


def stamp(value):
    parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() is None:raise ValueError('Observation timestamps must include a timezone.')
    return parsed


def number(value,minimum,maximum):
    if isinstance(value,bool):raise ValueError('Boolean is not a grade or attendance count.')
    result=float(value)
    if not math.isfinite(result) or not minimum<=result<=maximum:raise ValueError('A numeric value is missing or outside its supported range.')
    return result


def count(value):
    result=number(value,0,367)
    if int(result)!=result:raise ValueError('Attendance counts must be whole days.')
    return int(result)


def validate_row(row):
    if set(row)!=set(COLUMNS):raise ValueError('Use exactly the documented dataset columns; target grades are never predictors.')
    if any(value is None or not str(value).strip() for value in row.values()):raise ValueError('Missing values are unknown, not zero; complete the source evidence first.')
    start,end,target_start,target_end=(date.fromisoformat(str(row[key])) for key in ['source_start','source_end','target_start','target_end'])
    cutoff,attendance_at,grade_at,target_at=(stamp(str(row[key])) for key in ['cutoff_at','attendance_observed_at','grade_observed_at','target_observed_at'])
    if not start<=end<target_start<=target_end:raise ValueError('The future target period must follow the completed source period.')
    if not end<=cutoff.date()<target_start:raise ValueError('Prediction cutoff must fall after the source period and before the future period.')
    if attendance_at>cutoff or grade_at>cutoff:raise ValueError('Post-cutoff attendance/grades would leak future information.')
    if attendance_at.date()<end or grade_at.date()<end:raise ValueError('The completed-period inputs need observations at or after the source period end.')
    if target_at<=cutoff or target_at.date()<target_end:raise ValueError('The target must be an actual later outcome, observed after its period.')
    source_order=number(row['source_period_order'],1,100);target_order=number(row['target_period_order'],1,100)
    if int(source_order)!=source_order or target_order!=source_order+1:raise ValueError('Use immediately consecutive grading periods.')
    if row['source_period']==row['target_period']:raise ValueError('Current and future periods must have different identities.')
    days,present,absent=(count(row[key]) for key in ['school_days','days_present','days_absent'])
    if not days or present+absent!=days or days>(end-start).days+1:
        raise ValueError('Verified present + absent days must equal the school-day denominator; unknown days cannot be treated as absent.')
    grade=number(row['current_subject_grade'],0,100)
    future=number(row['target_subject_grade'],0,100)
    return {'features':{'attendance_rate':present/days,'current_subject_grade':grade},'label':int(future<75),
        'student_key':str(row['student_key']),'subject_key':str(row['subject_key']),
        'identity':(str(row['student_key']),str(row['subject_key']),str(row['source_period']),str(row['target_period'])),
        'cutoff_at':cutoff,'target_observed_at':target_at}


def load_dataset(csv_path,manifest_path):
    csv_path,manifest_path=Path(csv_path),Path(manifest_path)
    if not csv_path.is_file() or csv_path.stat().st_size>64*1024*1024:raise ValueError('Choose an existing CSV no larger than 64 MB.')
    manifest=json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    if manifest.get('target')!=TARGET or manifest.get('synthetic') is not False:
        raise ValueError('Training requires documented non-synthetic outcomes for the approved future-grade-below-75 target.')
    for key in ['source_url','license','population','attendance_definition','temporal_evidence','grade_scale_reference']:
        if not isinstance(manifest.get(key),str) or not manifest[key].strip():raise ValueError('Document the dataset '+key+' before training.')
    if not manifest['source_url'].startswith('https://'):raise ValueError('Record the original HTTPS dataset source.')
    if manifest.get('attendance_window_verified') is not True or manifest.get('grade_windows_verified') is not True:
        raise ValueError('Verify the attendance and grade observation windows in the original source first.')
    if manifest.get('grade_scale')!='subject_grade_0_100':
        raise ValueError('Use documented 0–100 subject grades. Do not rescale a foreign passing grade into 75 without a justified mapping.')
    digest=hashlib.sha256(csv_path.read_bytes()).hexdigest()
    if manifest.get('dataset_sha256')!=digest:raise ValueError('The dataset checksum does not match its reviewed manifest.')
    rows=[];seen=set()
    with csv_path.open(encoding='utf-8-sig',newline='') as source:
        reader=csv.DictReader(source)
        if not reader.fieldnames or len(reader.fieldnames)!=len(COLUMNS) or set(reader.fieldnames)!=set(COLUMNS):raise ValueError('The CSV headers do not match the attendance/grade contract.')
        for index,row in enumerate(reader,start=2):
            try:validated=validate_row(row)
            except (ValueError,TypeError,OverflowError) as error:raise ValueError(f'CSV row {index}: {error}') from error
            if validated['identity'] in seen:raise ValueError(f'CSV row {index}: duplicate student/subject/period record.')
            seen.add(validated['identity']);rows.append(validated)
    if not rows:raise ValueError('The dataset has no verified training rows.')
    return rows,manifest,digest
