"""Run an actual Jupyter training session and preserve every run's outputs."""
import argparse
import json
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
if Path(sys.prefix).resolve() != (BASE / '.venv').resolve():
    raise SystemExit('Use .\\ml_training\\.venv\\Scripts\\python.exe, not the Django interpreter.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, help='Reuse a previous run config.json; a NEW run is always created')
    parser.add_argument('--model', choices=['compare', 'histgb', 'random-forest', 'logistic'])
    parser.add_argument('--features', choices=['submission-only', 'score-assisted'])
    parser.add_argument('--trees', type=int, help='Random Forest trees (20..1000)')
    parser.add_argument('--max-iter', type=int, help='HistGradientBoosting boosting rounds (20..1000)')
    parser.add_argument('--learning-rate', type=float, help='HistGradientBoosting learning rate (0..1]')
    parser.add_argument('--max-leaf-nodes', type=int, help='HistGradientBoosting leaves (2..63)')
    parser.add_argument('--max-depth', type=int, help='Random Forest maximum depth (1..30)')
    parser.add_argument('--min-samples-leaf', type=int, help='Minimum leaf samples (5..200)')
    parser.add_argument('--benchmark', action=argparse.BooleanOptionalAction, default=None,
                        help='Report the REUSED 2014J benchmark; use --no-benchmark for development-only runs')
    args = parser.parse_args()
    from training_session import default_config, validate_config, new_run, write_json, now
    config = default_config()
    try:
        if args.config:
            config = validate_config(json.loads(args.config.read_text(encoding='utf-8-sig')))
        for name in config:
            value = getattr(args, name if name != 'evaluate_benchmark' else 'benchmark', None)
            if value is not None:
                config[name] = value
        config = validate_config(config)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    path = new_run(config)
    print('New research run:', path.name, flush=True)
    print('Settings:', json.dumps(config), flush=True)
    print('Training through Jupyter. Previous runs and frozen models will not be overwritten.', flush=True)
    for name, folder in {'JUPYTER_CONFIG_DIR': '.jupyter/config', 'JUPYTER_DATA_DIR': '.jupyter/data',
                         'JUPYTER_RUNTIME_DIR': '.jupyter/runtime', 'IPYTHONDIR': '.ipython',
                         'MPLCONFIGDIR': '.mpl-cache'}.items():
        target = BASE / folder
        target.mkdir(parents=True, exist_ok=True)
        os.environ[name] = str(target)
    os.environ['EDUGUARD_TRAIN_CONFIG_JSON'] = json.dumps(config)
    os.environ['EDUGUARD_TRAIN_RUN_DIR'] = str(path)
    import nbformat
    from nbclient import NotebookClient
    from ipykernel.kernelspec import install
    from jupyter_client import KernelManager
    from jupyter_client.kernelspec import KernelSpecManager
    if not (BASE / '.venv/share/jupyter/kernels/eduguard-research/kernel.json').is_file():
        install(prefix=str(BASE / '.venv'), kernel_name='eduguard-research', display_name='EduGuard ML Research')
    specs = KernelSpecManager(kernel_dirs=[str(BASE / '.venv/share/jupyter/kernels')])
    manager = KernelManager(kernel_name='eduguard-research', kernel_spec_manager=specs)
    notebook = nbformat.read(BASE / 'oulad_train_session.ipynb', as_version=4)

    def start(cell, cell_index, **kwargs):
        if cell.cell_type == 'code':
            print(f'Jupyter code cell {cell_index + 1}...', flush=True)

    def done(cell, cell_index, **kwargs):
        for output in cell.get('outputs', []):
            if output.output_type == 'stream' and output.get('text'):
                print(output.text.rstrip(), flush=True)

    client = NotebookClient(notebook, km=manager, timeout=600, startup_timeout=60,
        resources={'metadata': {'path': str(BASE)}}, on_cell_start=start, on_cell_executed=done)
    try:
        client.execute()
    except (Exception, KeyboardInterrupt) as exc:
        status = 'interrupted' if isinstance(exc, KeyboardInterrupt) else 'failed'
        write_json(path / 'status.json', {'status': status, 'run_id': path.name,
            'finished_at_pht': now(), 'error': str(exc)})
        print(f'Training {status}. Inspect {path / "training.ipynb"}', file=sys.stderr)
        print(str(exc)[-1500:], file=sys.stderr)
        return 1
    finally:
        nbformat.write(notebook, path / 'training.ipynb')
    from show_training_results import print_result
    result = json.loads((path / 'results.json').read_text(encoding='utf-8'))
    print_result(result, path)
    print('No integration or frozen-model replacement performed.', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
