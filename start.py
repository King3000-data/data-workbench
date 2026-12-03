"""Start Data Workbench.

    py start.py                 open Data Studio in its own window (the usual way)
    py start.py --open FILE     open Data Studio with a file already loaded
    py start.py --console       run in this console and open a normal browser tab (for troubleshooting)
    py start.py --shortcut      add Data Workbench to the Desktop and Start menu

The first start creates a private Python environment (.venv) in this folder and installs
the packages in requirements.txt. Later starts skip that unless something is missing.
Processing is local; the internet is only used once, to download those packages.
"""
from pathlib import Path
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
# The Python environment lives outside OneDrive/Desktop folders: syncing and scanning thousands of
# package files there makes every start slow.
VENV = (Path(os.environ['LOCALAPPDATA']) / 'JaredKing' / 'DataWorkbench' / 'venv') if os.name == 'nt' and os.environ.get('LOCALAPPDATA') else ROOT / '.venv'
PYTHON = VENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
MIN_PYTHON = (3, 10)
# name -> (lowest, below) versions; must agree with requirements.txt
PACKAGES = {'pandas': ((2, 2, 0), (3, 0, 0)), 'openpyxl': ((3, 1, 0), (4, 0, 0)), 'xlrd': ((2, 0, 0), (3, 0, 0)), 'ftfy': ((6, 3, 1), (7, 0, 0))}
QUIET = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# Speed-ups and the SQL view (duckdb): the app works without them (falls back to openpyxl), so a failed install never blocks a start.
OPTIONAL = {'python_calamine': 'python-calamine>=0.2,<1', 'xlsxwriter': 'xlsxwriter>=3.1,<4', 'duckdb': 'duckdb>=1.1,<3'}


LOGS = ROOT / 'logs'  # startup messages only (no data), kept beside the app for troubleshooting


def say(message):
    try:
        print(message, flush=True)
    except Exception:
        pass
    try:
        LOGS.mkdir(exist_ok=True)
        from datetime import datetime
        with open(LOGS / 'start.log', 'a', encoding='utf-8') as f:
            f.write(datetime.now().strftime('%Y-%m-%d %H:%M:%S  ') + str(message) + '\n')
    except OSError:
        pass


def run(command, timeout=900):
    try:
        p = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout, creationflags=QUIET)
        return p.returncode == 0, (p.stdout + p.stderr)[-6000:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


def pythons():
    """Python installations to try for creating the environment, best first."""
    found = [[sys.executable]]
    if os.name == 'nt':
        found += [['py', '-3.13'], ['py', '-3.12'], ['py', '-3.11'], ['py', '-3'], ['python']]
        local = Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Python'
        found += [[str(p)] for p in sorted(local.glob('Python3*/python.exe'), reverse=True)]
    else:
        found += [['python3'], ['python']]
    seen, out = set(), []
    for cmd in found:
        if tuple(cmd) not in seen:
            seen.add(tuple(cmd))
            out.append(cmd)
    return out


def missing_packages(python):
    check = ('import importlib, importlib.metadata, json, re\n'
             f'limits = {PACKAGES!r}\nmissing = []\n'
             'for name, (low, high) in limits.items():\n'
             '    try:\n'
             '        importlib.import_module(name)\n'
             '        v = tuple((([int(x) for x in re.findall(r"[0-9]+", importlib.metadata.version(name))[:3]]) + [0, 0, 0])[:3])\n'
             '        assert low <= v < high\n'
             '    except Exception:\n'
             '        missing.append(name)\n'
             'print(json.dumps(missing))')
    ok, out = run([str(python), '-c', check], timeout=120)
    try:
        return json.loads(out.strip().splitlines()[-1]) if ok else list(PACKAGES)
    except (ValueError, IndexError):
        return list(PACKAGES)


def prepare():
    """Create .venv and install packages when needed. Returns the environment's python."""
    errors = []
    if Path(sys.prefix).resolve() == VENV.resolve():  # started from the shortcut, already inside .venv
        import importlib.util
        if all(importlib.util.find_spec(m) for m in PACKAGES):
            add_optional(Path(sys.executable))
            return Path(sys.executable)
    if not PYTHON.exists():
        say('Setting up Data Workbench for the first time (this takes a minute)…')
        for cmd in pythons():
            ok, log = run([*cmd, '-c', f'import sys; assert sys.version_info >= {MIN_PYTHON!r}'], timeout=60)
            if not ok:
                errors.append(log)
                continue
            ok, log = run([*cmd, '-m', 'venv', str(VENV)])
            errors.append(log)
            if ok and PYTHON.exists():
                break
        if not PYTHON.exists():
            raise SystemExit('Could not create the Python environment. Install Python 3.11 or newer from python.org '
                             '(tick "tcl/tk" and "Add to PATH"), then start again.\n' + '\n'.join(errors)[-2000:])
    missing = missing_packages(PYTHON)
    if missing:
        say('Installing ' + ', '.join(missing) + ' (needs internet, once)…')
        run([str(PYTHON), '-m', 'ensurepip', '--upgrade'])
        for extra in ([], ['--prefer-binary', '--force-reinstall']):
            ok, log = run([str(PYTHON), '-m', 'pip', 'install', '--disable-pip-version-check', *extra, '-r', str(ROOT / 'requirements.txt')])
            errors.append(log)
            if ok and not missing_packages(PYTHON):
                break
        else:
            raise SystemExit('The required packages could not be installed. Check your internet connection and try again.\n'
                             + '\n'.join(errors)[-3000:])
    add_optional(PYTHON)
    return PYTHON


def add_optional(python):
    """Install the speed-up packages once per environment; ignore failures (offline, blocked)."""
    marker = VENV / 'optional-packages-tried.txt'
    wanted = sorted(OPTIONAL)
    try:
        if marker.exists() and marker.read_text().split() == wanted:
            return
    except OSError:
        return
    ok, _ = run([str(python), '-c', 'import ' + ', '.join(wanted)], timeout=60)
    if not ok:
        say('Adding faster Excel reading and writing (needs internet, once)…')
        ok, log = run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '--prefer-binary', *OPTIONAL.values()], timeout=300)
        say('Done.' if ok else 'Skipped the speed-ups (no internet?); everything still works, Excel is just slower.')
    try:
        marker.write_text(' '.join(wanted))
    except OSError:
        pass




def app_dir():
    return Path(os.environ.get('APPDATA', Path.home() / '.config')) / 'JaredKing' / 'DataWorkbench'


def windowed(python):
    """pythonw.exe runs without a console window on Windows."""
    w = python.with_name('pythonw.exe') if os.name == 'nt' else python
    return w if w.exists() else python


def make_shortcuts(python, quiet=False):
    """Desktop and Start menu shortcuts that open Data Workbench in its own window."""
    if os.name != 'nt':
        return []
    icon = ROOT / 'workbench' / 'studio' / 'web' / 'icon.ico'
    target = windowed(python)
    made = []
    places = [Path(os.environ.get('USERPROFILE', Path.home())) / 'Desktop',
              Path(os.environ.get('APPDATA', '')) / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs']
    try:  # OneDrive can move the Desktop
        out = subprocess.run(['powershell', '-NoProfile', '-Command', "[Environment]::GetFolderPath('Desktop')"],
                             capture_output=True, text=True, timeout=30, creationflags=QUIET).stdout.strip()
        if out:
            places[0] = Path(out)
    except (OSError, subprocess.TimeoutExpired):
        pass
    for folder, name, args in [(places[0], 'Data Workbench', ''), (places[1], 'Data Workbench', '')]:
        if not folder.is_dir():
            continue
        link = folder / (name + '.lnk')
        script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{link}');$s.TargetPath='{target}';"
                  "$s.Arguments='\"{start}\"{args}';$s.WorkingDirectory='{root}';$s.IconLocation='{icon}';$s.Description='Data Workbench';$s.Save()"
                  ).format(link=str(link).replace("'", "''"), target=str(target).replace("'", "''"), start=str(ROOT / 'start.py').replace("'", "''"),
                           args=args, root=str(ROOT).replace("'", "''"), icon=str(icon).replace("'", "''"))
        ok, log = run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script], timeout=60)
        if ok:
            made.append(str(link))
    if made and not quiet:
        say('Added shortcuts: ' + ', '.join(made))
    return made


def tell(message, error=False):
    """Console message, or a small dialog when started from a shortcut (no console)."""
    say(message)
    if sys.stdout is not None and sys.stdout.isatty():
        return
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        (messagebox.showerror if error else messagebox.showinfo)('Data Workbench', message)
        root.destroy()
    except Exception:
        pass


def run_here(argv):
    """Inside .venv (no console): run Data Studio in this process and open its window."""
    LOGS.mkdir(exist_ok=True)
    if sys.stdout is None or not sys.stdout.isatty():  # pythonw: keep messages in a log
        sys.stdout = sys.stderr = open(LOGS / 'studio.log', 'a', encoding='utf-8', buffering=1)
    marker = app_dir() / 'shortcuts_offered'
    try:
        # the icon points at this folder: made again when the app or the folder moves (a restored backup, a new PC)
        stale = marker.read_text(encoding='utf-8').strip() != f'{Path(sys.executable).resolve()}|{ROOT.resolve()}'
    except OSError:
        stale = True
    if os.name == 'nt' and stale:
        import threading

        def shortcuts():
            made = make_shortcuts(Path(sys.executable), quiet=True)
            try:
                marker.parent.mkdir(parents=True, exist_ok=True)
                if made:
                    marker.write_text(f'{Path(sys.executable).resolve()}|{ROOT.resolve()}', encoding='utf-8')
            except OSError:
                pass
        threading.Thread(target=shortcuts, daemon=True).start()
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
        # compiled Python files go beside the environment, not into OneDrive (no syncing or re-scanning them each start)
        sys.pycache_prefix = str(Path(os.environ['LOCALAPPDATA']) / 'JaredKing' / 'DataWorkbench' / 'pycache')
    import time
    t0 = time.time()
    from workbench.studio.__main__ import main as studio
    say(f'Loaded in {time.time() - t0:.1f}s')
    extra = [a for a in argv if a != '--console']
    return studio(extra if '--console' in argv else ['--app-window', *extra])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    say(f'--- start.py {" ".join(argv)} with Python {sys.version.split()[0]} at {sys.executable}')
    if sys.version_info < MIN_PYTHON:
        raise SystemExit('Data Workbench needs Python 3.10 or newer (3.11+ recommended).')
    windowless = sys.stdout is None or not sys.stdout.isatty()
    if os.name == 'nt' and windowless and not PYTHON.exists() and Path(sys.prefix).resolve() != VENV.resolve():
        # Started from an old shortcut before setup: show setup progress in a console instead.
        subprocess.Popen(['cmd', '/c', 'start', '', str(ROOT / 'Start Data Workbench.bat'), *argv], cwd=ROOT)
        return 0
    try:
        python = prepare()
    except SystemExit as exc:
        tell(str(exc), error=True)
        return 1
    if '--shortcut' in argv:  # before anything else, so it works from the app's own Python too
        made = make_shortcuts(python, quiet=True)
        if made:
            tell('Added the Data Workbench icon to your Desktop and Start menu. Double-click it to open the app.')
        else:
            tell("Couldn't add the Data Workbench icon. Start the app with Start Data Workbench.bat instead.", error=True)
        return 0 if made else 1
    if Path(sys.prefix).resolve() == VENV.resolve():
        return run_here(argv)
    if '--console' in argv:
        try:
            return subprocess.call([str(python), str(ROOT / 'start.py'), *argv], cwd=ROOT)
        except KeyboardInterrupt:
            return 0
    # Hand over to the environment's windowless Python and let this console close.
    flags = (getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)) if os.name == 'nt' else 0
    subprocess.Popen([str(windowed(python)), str(ROOT / 'start.py'), *argv], cwd=ROOT, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=os.name != 'nt')
    say('Opening Data Workbench…')
    return 0


if __name__ == '__main__':
    try:
        code = main()
    except Exception:
        import traceback
        tell('Data Workbench could not start.\n\n' + traceback.format_exc()[-2500:], error=True)
        code = 1
    sys.exit(code)
