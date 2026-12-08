"""Read saved training accuracy/history without training or changing files."""
import argparse
import json
from pathlib import Path

RUNS = Path(__file__).resolve().parent / 'runs'


def saved_runs():
    if not RUNS.exists():
        return []
    records = []
    for path in sorted(RUNS.iterdir()):
        if not path.is_dir():
            continue
        status = {'status': 'incomplete'}
        if (path / 'status.json').is_file():
            status = json.loads((path / 'status.json').read_text(encoding='utf-8'))
        result = None
        if status['status'] == 'completed' and (path / 'results.json').is_file():
            result = json.loads((path / 'results.json').read_text(encoding='utf-8'))
        records.append((path, status, result))
    return records


def main_metric(result):
    preferred = 'reused_2014J_benchmark' if result['config']['evaluate_benchmark'] else 'validation_threshold_selection'
    return next(row for row in result['metrics'] if row['partition'] == preferred and row['threshold_type'] == 'validation_F1')


def print_result(result, path):
    print('\nTRAINING COMPLETED - ' + result['run_id'])
    print('Model:', result['selected_model'], '| Features:', result['config']['features'])
    print(f'Research threshold: {result["threshold"]:.6f}')
    for row in result['metrics']:
        if row['threshold_type'] not in ['validation_F1', 'baseline_0.5']:
            continue
        print('\n' + row['partition'] + ' / ' + row['model'])
        print(f'Accuracy:          {row["accuracy"]:.2%}')
        print(f'Balanced accuracy: {row["balanced_accuracy"]:.2%}')
        print(f'Precision:         {row["precision"]:.2%}')
        print(f'Recall:            {row["recall"]:.2%}')
        print(f'F1:                {row["f1"]:.4f}')
        print(f'ROC AUC:           {row["roc_auc"]:.4f}')
        print(f'Average precision: {row["average_precision"]:.4f}')
        print(f'False alerts:      {row["false_positive"]}')
        print(f'Missed outcomes:   {row["false_negative"]}')
    print('\nValidation was used to select the threshold. The benchmark, if shown, is REUSED.')
    print('Same data/settings usually give the same result; rerunning does not guarantee improvement.')
    print('Saved notebook:', path / 'training.ipynb')
    print('Readable report:', path / 'REPORT.md')
    print('Machine-readable results:', path / 'results.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', action='store_true', help='Show all run statuses and comparable labeled metrics')
    parser.add_argument('--run', help='Read a particular run ID')
    args = parser.parse_args()
    records = saved_runs()
    if args.history:
        print('Run | Status | Model | Features | Accuracy | Precision | Recall | F1 | Partition')
        for path, status, result in records:
            if result:
                row = main_metric(result)
                print(f'{path.name} | completed | {result["selected_model"]} | {result["config"]["features"]} | '
                      f'{row["accuracy"]:.2%} | {row["precision"]:.2%} | {row["recall"]:.2%} | '
                      f'{row["f1"]:.4f} | {row["partition"]}')
            else:
                print(f'{path.name} | {status["status"]}')
        if not records:
            print('No session runs yet. Run train_oulad.py first.')
        return 0
    complete = [(path, result) for path, _, result in records if result]
    if args.run:
        complete = [(path, result) for path, result in complete if path.name == args.run]
    if not complete:
        parser.error('No matching completed run. Use --history to inspect statuses.')
    path, result = max(complete, key=lambda entry: entry[1]['finished_at_pht'])
    print_result(result, path)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
