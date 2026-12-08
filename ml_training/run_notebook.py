"""Execute the research notebook with this folder's isolated Jupyter kernel."""
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
EXPECTED_ENV = (BASE / '.venv').resolve()
if Path(sys.prefix).resolve() != EXPECTED_ENV:
    raise SystemExit('Use ml_training\\.venv\\Scripts\\python.exe to run this file.')

# Keep Jupyter runtime/configuration files inside the research folder.
for name, folder in {
    'JUPYTER_CONFIG_DIR': '.jupyter/config',
    'JUPYTER_DATA_DIR': '.jupyter/data',
    'JUPYTER_RUNTIME_DIR': '.jupyter/runtime',
    'IPYTHONDIR': '.ipython',
    'MPLCONFIGDIR': '.mpl-cache',
}.items():
    target = BASE / folder
    target.mkdir(parents=True, exist_ok=True)
    os.environ[name] = str(target)

import nbformat
from nbclient import NotebookClient
from ipykernel.kernelspec import install
from jupyter_client import KernelManager
from jupyter_client.kernelspec import KernelSpecManager

install(prefix=str(EXPECTED_ENV), kernel_name='eduguard-research',
        display_name='EduGuard ML Research')
specs = KernelSpecManager(kernel_dirs=[str(EXPECTED_ENV / 'share/jupyter/kernels')])
manager = KernelManager(kernel_name='eduguard-research', kernel_spec_manager=specs)
path = (BASE / (sys.argv[1] if len(sys.argv) > 1 else 'oulad_early_warning.ipynb')).resolve()
if path.parent != BASE or path.suffix != '.ipynb':
    raise SystemExit('Choose an .ipynb file directly inside ml_training.')
notebook = nbformat.read(path, as_version=4)

def progress(cell, cell_index):
    if cell.cell_type == 'code':
        print(f'Running code cell {cell_index + 1}...', flush=True)

client = NotebookClient(notebook, km=manager, timeout=600, startup_timeout=60,
                        resources={'metadata': {'path': str(BASE)}},
                        on_cell_start=progress)
try:
    client.execute()
finally:
    nbformat.write(notebook, path)
print(f'Notebook execution completed: {path.name}. Read its saved outputs.', flush=True)
