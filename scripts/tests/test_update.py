"""Runs scripts/update.ps1 (on Windows, in Windows PowerShell 5.1) or scripts/update.sh (on Linux) for real (#357).

Each test has a home host of its own in a temporary folder: a clone of a local bare repository with a few releases, a
`.env`, a data dir, backups, and a folder of release files. git, uv, the download and the server are real; the app is a
tiny package that migrates, serves, backs up and restores a one-line "database". Only Task Scheduler and systemd are
replaced (fake_service.py), so nothing here can reach an installed Recipeasy, and no network is used. Run it from the
repo root:

    uv run --no-project --with pytest pytest scripts/tests
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

WINDOWS = sys.platform == 'win32'
HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
SCRIPT = 'update.ps1' if WINDOWS else 'update.sh'
BIN = 'Scripts' if WINDOWS else 'bin'
EXE = '.exe' if WINDOWS else ''
MIGRATIONS = 'backend/src/recipeasy/db/migrations'

OLD = 'v0.1.0'
BAD_LOCK = 'v0.1.1'  # its uv.lock does not match, so `uv sync --locked` refuses it
BROKEN = 'v0.1.2'  # migrates the database, then crashes
SAME_DATABASE = 'v0.1.3'  # brings no migration
NEW = 'v0.2.0'  # the newest release

APP = '''
import json, os, shutil, sys
from pathlib import Path

VERSION = '@VERSION@'
BROKEN = @BROKEN@
KNOWN = len(list((Path(__file__).parent / 'db' / 'migrations').glob('*.sql')))


def open_database(data):
    """Migrate the database (a file with its schema version); one a newer version migrated is refused."""
    path = data / 'recipeasy.db'
    schema = int(path.read_text())
    if schema > KNOWN:
        raise SystemExit(f'the database is at schema {schema}, {VERSION} knows {KNOWN}')
    path.write_text(str(KNOWN))


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from recipeasy.config import Settings
    settings = Settings()
    with (settings.data_dir / 'starts').open('a') as starts:
        starts.write(f"{VERSION} on {(settings.data_dir / 'recipeasy.db').read_text()}\\n")
    open_database(settings.data_dir)
    if BROKEN:
        raise SystemExit('broken')

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'status': 'ok', 'version': VERSION}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    HTTPServer(('127.0.0.1', settings.port), Handler).serve_forever()


def backup():
    from recipeasy.config import Settings
    settings = Settings()
    if settings.backup_dir is None:
        sys.exit(2)
    if os.environ.get('FAKE_BACKUP_FAIL'):
        sys.exit('the backup drive is missing')
    snapshot = settings.backup_dir / f'2026-01-01T00000{len(list(settings.backup_dir.glob("2026*")))}Z'
    shutil.copytree(settings.data_dir, snapshot)
    (snapshot / 'MANIFEST.json').write_text(json.dumps({'app_version': VERSION}))
    (settings.backup_dir / 'latest.txt').write_text(snapshot.name + '\\n')


def shut_out(folder):
    """Leave a folder as the one restored from an elevated console is to the server, without those rights: this user can
    give it back to itself, as an administrator can, but not open a file in it. With administrator rights (GitHub's
    runner has them) nothing needs imitating: it is the administrators' folder, which the user it was made by lost."""
    import ctypes, subprocess
    if ctypes.windll.shell32.IsUserAnAdmin():
        ask = "(Get-Item -LiteralPath $env:FOLDER).GetAccessControl('Owner').Owner"
        command = ['powershell', '-NoProfile', '-Command', ask]
        env = os.environ | {'FOLDER': str(folder)}
        owner = subprocess.run(command, env=env, capture_output=True, text=True).stdout.strip()
        if owner != 'BUILTIN\\\\Administrators':
            sys.exit(f'this test means nothing: the restored folder belongs to {owner}')
        return
    me = f"{os.environ['USERDOMAIN']}\\\\{os.environ['USERNAME']}"
    keep = ['*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F', f'{me}:(CI)(RX,WDAC,WO)', f'{me}:(OI)(IO)(RA,RC,WDAC,WO)']
    grants = [word for entry in keep for word in ('/grant', entry)]
    subprocess.run(['icacls', folder, '/remove', '*S-1-3-4', *grants, '/Q'], check=True, stdout=subprocess.DEVNULL)
    try:
        (folder / 'recipeasy.db').read_text()
    except PermissionError:
        return
    sys.exit('this test means nothing: the restored folder can be read')


def restore():
    import argparse, tempfile
    parser = argparse.ArgumentParser()
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--replace', action='store_true')
    args = parser.parse_args()
    manifest = json.loads((args.snapshot / 'MANIFEST.json').read_text())
    if os.environ.get('FAKE_RESTORE_FAIL'):
        sys.exit('the backup is damaged')
    # As the real one up to 0.7.1: a folder made by mkdtemp, which Windows keeps closed when it is moved into place.
    staging = Path(tempfile.mkdtemp(dir=args.data_dir.parent, prefix='.restoring-'))
    shutil.copytree(args.snapshot, staging, dirs_exist_ok=True, copy_function=shutil.copyfile)
    (staging / 'MANIFEST.json').unlink()
    asides = (Path(f'{args.data_dir}.before-restore-{n}') for n in range(1, 99))
    aside = next(path for path in asides if not path.exists())
    if os.environ.get('FAKE_RESTORE_CUT_SHORT'):  # as one that dies between its two renames
        args.data_dir.rename(aside)
        sys.exit('cut short')
    if args.data_dir.exists():
        if not args.replace:
            sys.exit('not empty')
        args.data_dir.rename(aside)
    staging.rename(args.data_dir)
    if sys.platform == 'win32':
        shut_out(args.data_dir)
    print('Restored a backup of', manifest['app_version'], 'with', VERSION)
'''

CONFIG = """
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class Refused(ValueError):
    # As pydantic's: its message quotes the value, `errors` leaves it out when asked to.
    def __init__(self, name, value, why):
        super().__init__(f'{name}: {why} [input_value={value!r}]')
        self.found = {'loc': (name,), 'msg': why, 'input': value}

    def errors(self, *, include_input=True, include_context=True):
        return [{k: v for k, v in self.found.items() if k != 'input' or include_input}]


class Settings:
    def __init__(self):
        lines = (ROOT / '.env').read_text(encoding='utf-8').splitlines()
        env = dict(line.split('=', 1) for line in lines)
        if @PICKY@ and env.get('RECIPEASY_MODEL', '').endswith('-cloud'):
            raise Refused('model', env['RECIPEASY_MODEL'], 'must run on this PC')
        self.port = int(env['RECIPEASY_PORT'])
        self.data_dir = Path(env['RECIPEASY_DATA_DIR'])
        self.backup_dir = Path(env['RECIPEASY_BACKUP_DIR']) if env.get('RECIPEASY_BACKUP_DIR') else None
"""


def environment(root: Path) -> dict[str, str]:
    """An environment with nothing of this machine's setup: no Recipeasy settings, no git config, no shared cache."""
    # PSModulePath: a PowerShell 7 above us (GitHub's default shell) puts its own modules in it, which 5.1 cannot load.
    dropped = ('RECIPEASY_', 'GIT_', 'VIRTUAL_ENV', 'UV_', 'PSMODULEPATH')
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(dropped)}
    return env | {
        'GIT_CONFIG_GLOBAL': str(root / 'gitconfig'),
        'GIT_CONFIG_NOSYSTEM': '1',
        # Two versions of a file with one size, written in the same second, would share their compiled copy.
        'PYTHONDONTWRITEBYTECODE': '1',
        'UV_CACHE_DIR': str(root / 'uv-cache'),
        'UV_NO_CONFIG': '1',
        'UV_OFFLINE': '1',
        'UV_PYTHON': sys._base_executable,
        'UV_PYTHON_DOWNLOADS': 'never',
    }


@dataclass
class World:
    """What every test's host pulls from: the bare repository and the release files."""

    root: Path
    env: dict[str, str]

    @property
    def origin(self) -> Path:
        return self.root / 'origin.git'

    def run(self, *command: str | Path, cwd: Path) -> str:
        done = subprocess.run(command, cwd=cwd, env=self.env, capture_output=True, text=True)
        assert done.returncode == 0, f'{command}: {done.stdout}{done.stderr}'
        return done.stdout


def write_release(world: World, work: Path, tag: str) -> None:
    """Commit and tag one release of the tiny app, on top of the first, and make its web archive."""
    version = tag[1:]
    if tag != OLD:
        world.run('git', 'checkout', '-q', '--detach', OLD, cwd=work)
    package = work / 'backend' / 'src' / 'recipeasy'
    (work / MIGRATIONS).mkdir(parents=True, exist_ok=True)
    (work / MIGRATIONS / '0001_first.sql').write_text('-- first\n')
    if tag not in (OLD, SAME_DATABASE):
        (work / MIGRATIONS / '0002_new.sql').write_text('-- new\n')
    app = APP.replace('@VERSION@', version).replace('@BROKEN@', str(tag == BROKEN))
    (package / '__init__.py').write_text(app, encoding='utf-8')
    (package / '__main__.py').write_text('from recipeasy import serve\n\nserve()\n')
    (package / 'config.py').write_text(CONFIG.replace('@PICKY@', str(tag != OLD)), encoding='utf-8')
    uv = re.search(r'\d+\.\d+\.\d+', world.run('uv', '--version', cwd=work)).group()
    (work / 'backend' / 'pyproject.toml').write_text(
        f'[project]\nname = "recipeasy"\nversion = "{version}"\nrequires-python = ">=3.11"\n'
        '[project.scripts]\nrecipeasy = "recipeasy:serve"\nrecipeasy-backup = "recipeasy:backup"\n'
        'recipeasy-restore = "recipeasy:restore"\n'
        # The very version of uv, which then builds with what it has built in, without a download.
        f'[build-system]\nrequires = ["uv_build=={uv}"]\nbuild-backend = "uv_build"\n'
    )
    if tag != BAD_LOCK:
        world.run('uv', 'lock', '-q', cwd=work / 'backend')
    (work / '.gitignore').write_text('.env\n.venv/\ndist/\n__pycache__/\n')
    (work / '.gitattributes').write_text('* text=auto eol=lf\n')
    (work / 'scripts').mkdir(exist_ok=True)
    for script in ('update.ps1', 'update.sh'):
        shutil.copy(SCRIPTS / script, work / 'scripts' / script)
        if tag == NEW:
            # A script that differs from the first line on: if the running one changed under itself, it would show.
            path = work / 'scripts' / script
            path.write_text('echo CHANGED-UNDER-ITSELF\n' * 40 + path.read_text(encoding='utf-8'), newline='\n')
    (work / 'scripts' / 'update.sh').chmod(0o755)
    world.run('git', 'add', '-A', cwd=work)
    world.run('git', 'commit', '-q', '-m', tag, cwd=work)
    world.run('git', 'tag', tag, cwd=work)

    folder = world.root / 'releases' / tag
    folder.mkdir(parents=True)
    page = folder / 'index.html'
    page.write_text(tag)
    archive = folder / f'recipeasy-web-{tag}.tar.gz'
    with tarfile.open(archive, 'w:gz') as tar:
        tar.add(page, './index.html')
    page.unlink()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(f'{archive.name}.sha256').write_text(f'{digest}  {archive.name}\n', newline='\n')


@pytest.fixture(scope='session')
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    root = tmp_path_factory.mktemp('world')
    (root / 'gitconfig').write_text('[user]\nname = Test\nemail = test@example.invalid\n[init]\ndefaultBranch = main\n')
    world = World(root, environment(root))
    work = root / 'work'
    world.run('git', 'init', '-q', work, cwd=root)
    for tag in (OLD, BAD_LOCK, BROKEN, SAME_DATABASE, NEW):
        write_release(world, work, tag)
    world.run('git', 'tag', 'v0.3.0-rc1', cwd=work)  # never the newest: a pre-release
    world.run('git', 'clone', '-q', '--bare', work, world.origin, cwd=root)
    return world


def literal(path: Path | str) -> str:
    """A path in PowerShell's quotes; it takes a typographic one for a quote too."""
    return "'" + re.sub("(['\u2018\u2019])", r'\1\1', str(path)) + "'"


@dataclass
class Host:
    """One home host: the checkout, its data, backups and service."""

    world: World
    root: Path
    port: int
    name: str = field(default_factory=lambda: f'recipeasy-test-{uuid.uuid4().hex[:12]}')
    extra: dict[str, str] = field(default_factory=dict)
    suffix: str = ''

    @property
    def repo(self) -> Path:
        return self.root / f"guy's app{self.suffix}"  # a space and a quote, for the commands printed to copy

    @property
    def data(self) -> Path:
        return self.root / f'my data{self.suffix}'

    @property
    def backups(self) -> Path:
        return self.root / f'my backups{self.suffix}'

    @property
    def go_back_file(self) -> Path:
        return self.repo / ('go-back.ps1' if WINDOWS else 'go-back.sh')

    @property
    def state(self) -> Path:
        return self.root / 'service'

    @property
    def releases(self) -> Path:
        return self.root / 'releases'

    @property
    def env(self) -> dict[str, str]:
        bin_dir = self.root / 'bin'
        return (
            self.world.env
            | {
                'FAKE_PYTHON': sys._base_executable,
                'FAKE_SERVICE': str(HERE / 'fake_service.py'),
                'FAKE_SERVICE_DIR': str(self.state),
                'FAKE_SERVICE_NAME': self.name,
                'FAKE_SERVICE_REPO': str(self.repo),
                'REAL_GIT': shutil.which('git'),
                'REAL_UV': shutil.which('uv'),
                'RECIPEASY_SERVICE': self.name,
                'RECIPEASY_RELEASES': self.releases.as_uri(),
                'RECIPEASY_WAIT_SECONDS': '4',
                'PATH': f'{bin_dir}{os.pathsep}{self.world.env["PATH"]}',
            }
            | self.extra
        )

    def shell(self, commands: str, typed: str = '') -> subprocess.CompletedProcess[str]:
        """Run commands as the author would paste them, with the service commands replaced."""
        if WINDOWS:
            file = self.root / 'commands.ps1'
            file.write_text(commands, encoding='utf-8-sig')
            line = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', HERE / 'stubs.ps1', file]
        else:
            line = ['bash', '-c', commands]
        done = subprocess.run(
            line,
            cwd=self.root,
            env=self.env,
            input=typed,
            capture_output=True,
            text=True,
            errors='replace',
            timeout=120,
        )
        print(done.stdout, done.stderr)
        notes = self.state / 'notes'  # the stand-in service's own remarks, kept out of what the script said
        if notes.exists():
            print(notes.read_text(encoding='utf-8'))
        assert 'CHANGED-UNDER-ITSELF' not in done.stdout
        return done

    def go_back(self, command: str, typed: str = 'yes\n') -> tuple[int, str]:
        """Run the one command a failed update printed; only the stand-in for Task Scheduler makes it differ."""
        if WINDOWS:
            assert command.startswith("powershell -ExecutionPolicy Bypass -File '")
            command = command.replace('powershell -ExecutionPolicy Bypass -File', '&')
        done = self.shell(command, typed)
        return done.returncode, done.stdout + done.stderr

    def update(self, tag: str = '') -> tuple[int, str]:
        """Run the update script; its exit code and all it said."""
        script = self.repo / 'scripts' / SCRIPT
        if WINDOWS:
            command = (
                f"& {literal(script)} {tag} -TaskName {self.name} -Releases '{self.releases.as_uri()}' -WaitSeconds 4"
            )
        else:
            command = f'"{script}" {tag}'
        done = self.shell(command)
        return done.returncode, done.stdout + done.stderr

    def answering(self) -> str | None:
        """The version that answers on the port, None if none does."""
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{self.port}/api/health', timeout=2) as reply:
                return 'v' + json.load(reply)['version']
        except OSError:
            return None

    def service(self, action: str) -> None:
        command = [sys._base_executable, HERE / 'fake_service.py', action, self.name]
        subprocess.run(command, env=self.env, check=True)

    @property
    def calls(self) -> list[str]:
        """What was asked of the service since the test began."""
        return (self.state / 'calls').read_text().split()

    @property
    def off(self) -> bool:
        return (self.state / 'off').exists()

    @property
    def schema(self) -> int:
        return int((self.data / 'recipeasy.db').read_text())

    @property
    def starts(self) -> list[str]:
        """Each start of a server, as '<version> on <the database's schema version>'."""
        return (self.data / 'starts').read_text().splitlines()

    def installed(self) -> tuple[str, str]:
        """The versions of the code and of the web app that are in place."""
        code = re.search(r"VERSION = '(.*)'", (self.repo / 'backend/src/recipeasy/__init__.py').read_text()).group(1)
        web = self.repo / 'web'
        assert sorted(p.name for p in web.iterdir()) == ['dist']  # nothing left lying about
        return f'v{code}', (web / 'dist' / 'index.html').read_text()


def wait_for(what, seconds: float = 15):
    """The first true answer of `what`."""
    deadline = time.monotonic() + seconds
    while not (answer := what()):
        assert time.monotonic() < deadline, 'waited too long'
        time.sleep(0.05)
    return answer


SHIMS = {
    'sudo': 'exec "$@"',
    'systemctl': 'exec "$FAKE_PYTHON" "$FAKE_SERVICE" "$@"',
    'git': f"""if [ "$1" = checkout ] && [ -n "$FAKE_GIT_FAIL" ]; then
    case "$FAKE_GIT_FAIL $*" in
        always*|"$FAKE_GIT_FAIL "*" $FAKE_GIT_FAIL") echo '-- half a checkout' > {MIGRATIONS}/0002_new.sql; exit 1 ;;
    esac
fi
exec "$REAL_GIT" "$@\"""",
    'uv': """if [ -n "$FAKE_UV_FAIL" ]; then exit 1; fi
if [ -n "$FAKE_UV_LOSES_WEB_APP" ]; then rm -rf ../web/dist.new; fi
if [ -n "$FAKE_UV_WAIT" ] && [ ! -e "$FAKE_UV_WAIT" ]; then touch "$FAKE_UV_WAIT"; sleep 5; fi
exec "$REAL_UV" "$@\"""",
}


@pytest.fixture
def host(world: World, tmp_path: Path, request: pytest.FixtureRequest):
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        host = Host(world, tmp_path, probe.getsockname()[1], suffix=getattr(request, 'param', ''))
    for folder in (host.data, host.backups, host.state, tmp_path / 'bin'):
        folder.mkdir()
    if not WINDOWS:
        for name, body in SHIMS.items():
            shim = tmp_path / 'bin' / name
            shim.write_text(f'#!/bin/bash\n{body}\n')
            shim.chmod(0o755)
    shutil.copytree(world.root / 'releases', host.releases)
    world.run('git', 'clone', '-q', world.origin, host.repo, cwd=tmp_path)
    world.run('git', 'checkout', '-q', '--detach', OLD, cwd=host.repo)
    env_file = {
        'RECIPEASY_PORT': host.port,
        'RECIPEASY_DATA_DIR': host.data,
        'RECIPEASY_BACKUP_DIR': host.backups,
    }
    (host.repo / '.env').write_text(''.join(f'{k}={v}\n' for k, v in env_file.items()), encoding='utf-8')
    world.run('uv', 'sync', '-q', '--locked', '--no-dev', cwd=host.repo / 'backend')
    (host.repo / 'web' / 'dist').mkdir(parents=True)
    (host.repo / 'web' / 'dist' / 'index.html').write_text(OLD)
    (host.data / 'recipeasy.db').write_text('1')
    (host.state / 'calls').write_text('')
    try:
        host.service('start')
        wait_for(host.answering)
        (host.state / 'calls').write_text('')
        yield host
    finally:
        host.extra = {}
        host.service('stop')


SNAPSHOT = '2026-01-01T000000Z'


def assert_old_is_back(host: Host, said: str) -> None:
    """The previous version, whole, runs on its own database, and the script says so."""
    assert host.answering() == OLD
    assert host.installed() == (OLD, OLD)
    assert host.schema == 1
    assert not host.off
    assert not host.go_back_file.exists()  # there is nothing to go back from
    assert all(start == '0.1.0 on 1' for start in host.starts)
    assert not (host.repo / MIGRATIONS / '0002_new.sql').exists()
    assert f'Recipeasy {OLD} is running, as before the update.' in said
    assert 'This run did not change the database, so it leaves nothing to restore.' in said
    assert SNAPSHOT in said
    assert 'recipeasy-restore' not in said


def test_updates_to_the_newest_release(host: Host) -> None:
    code, said = host.update()
    assert code == 0
    assert said.rstrip().endswith(f'Recipeasy {NEW} is running on port {host.port}.')
    assert host.answering() == NEW
    assert host.installed() == (NEW, NEW)
    assert host.schema == 2
    assert 'not yours to write to' not in said  # the data dir's folder is (#562)
    assert host.starts == ['0.1.0 on 1', '0.2.0 on 1']
    assert not host.off
    assert (host.backups / SNAPSHOT / 'recipeasy.db').read_text() == '1'  # made before the migration
    assert host.calls == (['disable', 'stop', 'enable', 'start'] if WINDOWS else ['disable', 'enable', 'start'])


def test_updates_without_a_backup_folder(host: Host) -> None:
    env = host.repo / '.env'
    env.write_text(env.read_text().split('RECIPEASY_BACKUP_DIR')[0])
    code, said = host.update(NEW)
    assert code == 0
    assert 'updating without one' in said
    assert host.answering() == NEW


@pytest.mark.skipif(WINDOWS, reason='the Pi setup of #562; a read-only mode means nothing to a folder on Windows')
@pytest.mark.skipif(not WINDOWS and os.geteuid() == 0, reason='root writes in any folder')
def test_a_data_dir_in_a_folder_that_is_not_yours_is_warned_of_and_updated(host: Host) -> None:
    # #562: as /mnt/ssd on a Pi set up before it, root's; going back with the backup would need to write there.
    ssd = host.root / 'ssd'
    ssd.mkdir()
    data = ssd / 'recipeasy-data'
    shutil.move(host.data, data)
    env = host.repo / '.env'
    env.write_text(env.read_text().replace(str(host.data), str(data)))
    ssd.chmod(0o555)
    try:
        code, said = host.update(NEW)
    finally:
        ssd.chmod(0o755)
    assert code == 0
    assert f'WARNING: {ssd}, which holds the data dir, is not yours to write to' in said
    import pwd  # Linux only, as the test

    assert f'WARNING:   sudo chown {pwd.getpwuid(os.geteuid()).pw_name} {ssd}' in said  # nothing in either to quote
    # `said` is stdout, then stderr, where the warning goes as update.sh's other warnings do.
    assert f'Recipeasy {NEW} is running on port {host.port}.' in said
    assert host.answering() == NEW
    assert (data / 'recipeasy.db').read_text() == '2'


def test_finishes_an_update_that_was_killed_while_swapping_the_web_app(host: Host) -> None:
    (host.repo / 'web' / 'dist').rename(host.repo / 'web' / 'dist.old')
    host.extra = {'FAKE_SERVICE_FAIL': 'stop'}
    assert host.update()[0] == 1
    assert host.installed() == (OLD, OLD)
    host.extra = {}
    assert host.update()[0] == 0
    assert host.installed() == (NEW, NEW)


def change_a_file(host: Host) -> str:
    with (host.repo / '.gitattributes').open('a') as file:
        file.write('# mine\n')
    return 'local changes'


def lose_the_origin(host: Host) -> str:
    host.world.run('git', 'remote', 'set-url', 'origin', host.root / 'gone', cwd=host.repo)
    return 'git fetch'


def lose_the_download(host: Host) -> str:
    (host.releases / NEW / f'recipeasy-web-{NEW}.tar.gz').unlink()
    return ''


def damage_the_download(host: Host) -> str:
    with (host.releases / NEW / f'recipeasy-web-{NEW}.tar.gz').open('ab') as file:
        file.write(b'x')
    return 'does not match its checksum'


def fail_the_backup(host: Host) -> str:
    host.extra = {'FAKE_BACKUP_FAIL': '1'}
    return 'the backup failed; not updating'


@pytest.mark.parametrize(
    'break_it', [change_a_file, lose_the_origin, lose_the_download, damage_the_download, fail_the_backup]
)
def test_a_failure_before_the_server_is_stopped_leaves_it_alone(host: Host, break_it) -> None:
    reason = break_it(host)
    code, said = host.update()
    assert code != 0
    assert reason in said
    assert f'Nothing was changed: Recipeasy {OLD} is still installed, and the update did not stop it.' in said
    assert host.calls == []
    assert host.answering() == OLD
    assert host.installed() == (OLD, OLD)
    assert host.starts == ['0.1.0 on 1']


def test_refuses_a_release_that_does_not_exist(host: Host) -> None:
    code, said = host.update('v9.9.9')
    assert code == 1
    assert "no release tag 'v9.9.9'" in said
    assert host.calls == []


@pytest.mark.parametrize(
    ('tag', 'extra', 'reason'),
    [
        pytest.param(NEW, {'FAKE_SERVICE_FAIL': 'stop'}, 'stop', id='stop'),
        pytest.param(NEW, {'FAKE_GIT_FAIL': NEW}, 'git checkout', id='checkout-halfway'),
        pytest.param(BAD_LOCK, {}, 'uv sync', id='packages'),
        pytest.param(NEW, {'FAKE_UV_FAIL': '1'}, 'uv sync of the previous version', id='packages-both-ways'),
        pytest.param(NEW, {'FAKE_UV_LOSES_WEB_APP': '1'}, '', id='web-app'),
    ],
)
def test_a_failure_before_the_new_version_starts_brings_the_old_one_back(host: Host, tag, extra, reason) -> None:
    host.extra = extra
    code, said = host.update(tag)
    assert code == 1
    assert 'update: FAILED:' in said
    assert reason in said
    assert_old_is_back(host, said)


@pytest.mark.skipif(not WINDOWS, reason='only Windows refuses to move or replace an open file')
@pytest.mark.parametrize('held', ['web/dist/index.html', 'backend/src/recipeasy/__init__.py'], ids=['web-app', 'code'])
def test_a_file_held_open_brings_the_old_version_back(host: Host, held: str) -> None:
    with (host.repo / held).open():
        code, said = host.update()
    assert code == 1
    assert_old_is_back(host, said)


@pytest.mark.skipif(WINDOWS, reason='a signal; Ctrl+C in PowerShell was tried by hand')
@pytest.mark.parametrize('sent', [signal.SIGINT, getattr(signal, 'SIGHUP', None)], ids=['ctrl-c', 'dropped-connection'])
def test_an_interrupted_update_brings_the_old_version_back(host: Host, sent: signal.Signals) -> None:
    reached = host.root / 'in-uv'
    host.extra = {'FAKE_UV_WAIT': str(reached)}
    script = subprocess.Popen(
        [host.repo / 'scripts' / SCRIPT],
        env=host.env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    wait_for(reached.exists)
    os.killpg(script.pid, sent)
    said, _ = script.communicate(timeout=60)
    assert script.returncode == 130
    assert 'interrupted' in said
    assert_old_is_back(host, said)


def test_a_mix_of_two_versions_is_never_started(host: Host) -> None:
    host.extra = {'FAKE_GIT_FAIL': 'always'}
    code, said = host.update()
    assert code == 1
    assert host.off
    assert host.answering() is None
    assert host.starts == ['0.1.0 on 1']
    assert host.schema == 1
    assert 'Recipeasy is STOPPED' in said
    assert 'The database was not changed, so no backup needs restoring.' in said
    # The commands it prints repair it.
    host.extra = {}
    repaired = host.shell('\n'.join(commands(said)))
    assert repaired.returncode == 0
    assert wait_for(host.answering) == OLD
    assert not host.off
    assert host.starts == ['0.1.0 on 1', '0.1.0 on 1']


def test_a_service_that_was_off_is_not_started_by_a_failed_update(host: Host) -> None:
    host.service('disable')
    host.service('stop')
    code, said = host.update(BAD_LOCK)
    assert code == 1
    assert host.off
    assert host.answering() is None
    assert host.installed() == (OLD, OLD)
    assert 'is off, as it was before this update' in said


def test_a_start_that_fails_once_is_tried_again(host: Host) -> None:
    host.extra = {'FAKE_SERVICE_FAIL': 'start:1'}
    code, said = host.update()
    assert code == 1
    assert 'is on, but it is not known to work' in said
    assert wait_for(host.answering) == NEW
    assert host.starts == ['0.1.0 on 1', '0.2.0 on 1']


def test_a_new_version_that_cannot_be_started_is_not_replaced_by_the_old_one(host: Host) -> None:
    host.extra = {'FAKE_SERVICE_FAIL': 'start'}
    code, said = host.update()
    assert code == 1
    assert f'Recipeasy {NEW} is installed but STOPPED' in said
    assert str(host.backups / SNAPSHOT) in said
    assert host.installed() == (NEW, NEW)
    assert host.starts == ['0.1.0 on 1']


def commands(said: str) -> list[str]:
    """The command lines a failed update printed to copy: the indented ones at its end."""
    return [line.strip() for line in said.split('update: FAILED:')[-1].splitlines() if line.startswith('  ')]


def access(path: Path) -> str:
    """Who may open a folder, as Windows tells it (not whether that is inherited, "(I)"); its mode elsewhere."""
    if not WINDOWS:
        return oct(path.stat().st_mode)
    # The first entry comes after the name, of which icacls writes the letters it lacks as "?".
    said = subprocess.run(['icacls', path.name], cwd=path.parent, capture_output=True, check=True).stdout.decode('oem')
    entries = said[len(path.name) :].replace('(I)', '').splitlines()
    return '\n'.join(sorted(line.strip() for line in entries if ':(' in line))


def owner(path: Path) -> str:
    """The user a folder belongs to, as Windows tells it."""
    ask = "(Get-Item -LiteralPath $env:FOLDER).GetAccessControl('Owner').Owner"
    command = ['powershell', '-NoProfile', '-Command', ask]
    env = {k: v for k, v in os.environ.items() if k.upper() != 'PSMODULEPATH'} | {'FOLDER': str(path)}
    return subprocess.run(command, env=env, capture_output=True, text=True, check=True).stdout.strip()


def assert_gone_back(host: Host, code: int, said: str) -> None:
    assert code == 0
    assert 'Restored a backup of 0.1.0 with 0.1.0' in said
    assert f'Recipeasy {OLD} is running again on port {host.port}.' in said
    assert host.answering() == OLD
    assert host.installed() == (OLD, OLD)
    assert host.schema == 1
    assert not host.off
    assert '0.1.0 on 2' not in host.starts  # never on the newer database


@pytest.mark.parametrize('private', [False, True], ids=['', 'private-data-folder'])
@pytest.mark.parametrize(
    ('host', 'backup'),
    [('', ''), ('', '1'), (' caf\u00e9 \u05e7\u05e4\u05d4 \u2019', '')],
    ids=['', 'its-backup-fails-too', 'not-ascii'],
    indirect=['host'],
)
def test_a_new_version_that_does_not_answer_is_left_on_and_one_command_goes_back(host: Host, backup, private) -> None:
    if private and WINDOWS:
        me = f'{os.environ["USERDOMAIN"]}\\{os.environ["USERNAME"]}'
        command = ['icacls', host.data, '/inheritance:r', '/grant', f'{me}:(OI)(CI)F']
        subprocess.run(command, capture_output=True, check=True)
    before = access(host.data), access(host.data / 'recipeasy.db')
    with (host.repo / '.env').open('a', encoding='utf-8') as env:
        env.write('RECIPEASY_LLM_API_KEY=invented-secret\n')
    code, said = host.update(BROKEN)
    assert code == 1
    assert f'Recipeasy {BROKEN} did not answer on port {host.port}' in said
    assert not host.off
    assert host.installed() == (BROKEN, BROKEN)
    assert host.schema == 2
    assert host.starts == ['0.1.0 on 1', '0.1.2 on 1']  # the old one was not started on the migrated database
    assert 'The backup made before this update: ' in said
    assert SNAPSHOT in said
    written = host.go_back_file.read_text(encoding='utf-8-sig')
    assert f'Goes back from Recipeasy {BROKEN} to {OLD}, with the backup {SNAPSHOT}' in written
    assert 'invented-secret' not in written
    assert host.world.run('git', 'status', '--porcelain', '--untracked-files=no', cwd=host.repo) == ''

    # The console's code page may not have the letters of the path, so the command is put together here.
    if WINDOWS:
        command = go_back_command(host)
        assert 'powershell -ExecutionPolicy Bypass -File ' in commands(said)[-1]
        if command.isascii():
            assert commands(said)[-1] == command
    else:
        command = commands(said)[-1]
    host.extra = {'FAKE_BACKUP_FAIL': backup, 'FAKE_RESTORE_FAIL': '1'}
    code, said = host.go_back(command)
    assert code == 1
    assert 'go-back: STOPPED: the restore' in said
    assert f'Recipeasy {OLD} is installed but STOPPED' in said
    assert 'The data folder is as it was.' in said
    assert host.off
    assert host.installed() == (OLD, OLD)
    assert host.schema == 2
    assert '0.1.0 on 2' not in host.starts

    host.extra = {}
    assert_gone_back(host, *host.go_back(command))
    if WINDOWS:  # no wider, no narrower (elsewhere the restore itself sees to it)
        assert (access(host.data), access(host.data / 'recipeasy.db')) == before
        me = f'{os.environ["USERDOMAIN"]}\\{os.environ["USERNAME"]}'
        assert [owner(host.data).lower(), owner(host.data / 'recipeasy.db').lower()] == [me.lower()] * 2

    # Once more, by mistake, with a day's work since: the file has done its work, and says so.
    assert not host.go_back_file.exists()
    (used,) = used_go_back_files(host)
    (host.data / 'saved since').write_text('a recipe')
    code, said = host.go_back(go_back_command(host, used))
    assert code == 1
    assert 'this file has gone back once already' in said
    assert 'Nothing was changed.' in said
    assert (host.data / 'saved since').read_text() == 'a recipe'
    assert host.answering() == OLD


def go_back_command(host: Host, file: Path | None = None) -> str:
    file = file or host.go_back_file
    if not WINDOWS:
        return f'bash {shlex.quote(str(file))}'
    return f'powershell -ExecutionPolicy Bypass -File {literal(file)}'


def used_go_back_files(host: Host) -> list[Path]:
    """The files to go back with that have done their work, which a successful return renames."""
    return sorted(host.repo.glob('go-back.used-*' + ('.ps1' if WINDOWS else '.sh')))


def test_a_return_that_went_well_retires_its_file(host: Host) -> None:
    host.update(BROKEN)
    # Elsewhere, run by a path relative to where it is started from.
    command = go_back_command(host, None if WINDOWS else host.go_back_file.relative_to(host.root))
    assert_gone_back(host, *host.go_back(command))
    assert not host.go_back_file.exists()
    (used,) = used_go_back_files(host)
    assert f'Goes back from Recipeasy {BROKEN} to {OLD}' in used.read_text(encoding='utf-8-sig')


def test_what_one_return_noted_does_not_change_the_next(host: Host) -> None:
    host.update(BROKEN)
    assert_gone_back(host, *host.go_back(go_back_command(host)))
    code, said = host.update(BROKEN)
    assert code == 1
    assert host.schema == 2
    assert SNAPSHOT not in host.go_back_file.read_text(encoding='utf-8-sig')  # a backup of its own
    code, said = host.go_back(go_back_command(host))
    assert 'restored by a run before' not in said
    assert 'used up' not in said
    assert_gone_back(host, code, said)
    assert len(used_go_back_files(host)) == 2


def test_going_back_again_after_the_restore_does_not_restore_again(host: Host) -> None:
    before = access(host.data)
    host.update(BROKEN)
    host.extra = {'FAKE_SERVICE_FAIL': 'start'}
    code, said = host.go_back(go_back_command(host))
    assert code == 1
    assert 'Restored a backup of 0.1.0 with 0.1.0' in said
    assert f'Recipeasy {OLD} is installed with its data, but its ' in said
    assert host.schema == 1
    if WINDOWS:  # as if cut short before the folder was given back: the run again gives it back all the same
        me = f'{os.environ["USERDOMAIN"]}\\{os.environ["USERNAME"]}'
        command = ['icacls', host.data, '/inheritance:r', '/grant:r', f'{me}:(OI)(CI)F']
        subprocess.run(command, capture_output=True, check=True)
        assert access(host.data) != before
    # Meanwhile the old version cleaned the backup up, and a recipe was saved.
    shutil.rmtree(host.backups / SNAPSHOT)
    (host.data / 'saved since').write_text('a recipe')
    host.extra = {}
    code, said = host.go_back(go_back_command(host))
    assert code == 0
    assert 'Restored' not in said
    assert 'the backup is not at' not in said
    assert 'was restored by a run before' in said
    assert f'Recipeasy {OLD} is running again on port {host.port}.' in said
    assert host.answering() == OLD
    assert host.installed() == (OLD, OLD)
    assert host.schema == 1
    assert (host.data / 'saved since').read_text() == 'a recipe'
    assert '0.1.0 on 2' not in host.starts
    assert access(host.data) == before


@pytest.mark.parametrize('linked', [False, True], ids=['', 'data-folder-is-a-link'])
def test_going_back_again_after_a_restore_cut_short_between_its_renames(host: Host, linked: bool) -> None:
    if linked:  # the folder is moved aside beside where the link leads, and that is the one to name
        real = host.root / 'real data'
        host.data.rename(real)
        if WINDOWS:
            import _winapi

            _winapi.CreateJunction(str(real), str(host.data))
        else:
            host.data.symlink_to(real)
    host.update(BROKEN)
    host.extra = {'FAKE_RESTORE_CUT_SHORT': '1'}
    code, said = host.go_back(go_back_command(host))
    aside = host.root / f'{"real data" if linked else host.data.name}.before-restore-1'
    assert code == 1
    assert 'go-back: STOPPED: the restore' in said
    assert 'The data folder is as it was.' not in said
    assert f'{aside.name}' in said
    assert not host.data.exists()
    host.extra = {}
    code, said = host.go_back(go_back_command(host))
    assert 'a restore before was cut short' in said
    assert f'{aside.name}' in said
    assert_gone_back(host, code, said)
    assert (aside / 'recipeasy.db').read_text() == '2'  # what the newer version left, kept beside it


def test_an_old_folder_moved_aside_is_not_taken_for_a_restore_cut_short(host: Host) -> None:
    (host.root / f'{host.data.name}.before-restore-0').mkdir()  # from a restore long ago
    host.update(BROKEN)
    host.data.rename(host.root / 'moved away by hand')
    code, said = host.go_back(go_back_command(host))
    assert 'cut short' not in said
    assert f'{host.data} is not there' in said
    assert_gone_back(host, code, said)


@pytest.mark.skipif(not WINDOWS, reason='Task Scheduler alone may name its user by number')
def test_a_user_whose_number_names_no_account_is_given_with_a_star(host: Host) -> None:
    host.extra = {'FAKE_TASK_USER_SID': 'S-1-5-21-1-2-3-4242'}  # invented: no account has it
    host.update(BROKEN)
    assert "$user = '*S-1-5-21-1-2-3-4242'" in host.go_back_file.read_text(encoding='utf-8-sig')


@pytest.mark.skipif(not WINDOWS, reason='Task Scheduler alone may name its user by number')
def test_a_task_that_names_its_user_by_number_can_go_back(host: Host) -> None:
    host.extra = {'FAKE_TASK_USER_SID': '1'}
    host.update(BROKEN)
    written = host.go_back_file.read_text(encoding='utf-8-sig')
    me = f'{os.environ["USERDOMAIN"]}\\{os.environ["USERNAME"]}'
    assert f"$user = '{me}'".lower() in written.lower()
    assert_gone_back(host, *host.go_back(go_back_command(host)))
    assert owner(host.data).lower() == me.lower()


def test_going_back_restores_nothing_while_the_old_version_cannot_be_installed(host: Host) -> None:
    host.update(BROKEN)
    origin = host.world.run('git', 'remote', 'get-url', 'origin', cwd=host.repo).strip()
    lose_the_origin(host)
    code, said = host.go_back(go_back_command(host))
    assert code == 1
    assert f'go-back: STOPPED: {OLD} was not installed, so nothing was restored.' in said
    assert f'Nothing was changed: Recipeasy {BROKEN} is still installed' in said
    assert 'Restored' not in said
    assert host.installed() == (BROKEN, BROKEN)
    assert host.schema == 2
    assert not host.off
    host.world.run('git', 'remote', 'set-url', 'origin', origin, cwd=host.repo)
    assert_gone_back(host, *host.go_back(go_back_command(host)))


def test_going_back_can_be_taken_up_after_it_was_killed_halfway(host: Host) -> None:
    host.update(BROKEN)
    host.service('disable')
    host.service('stop')
    host.world.run('git', 'checkout', '-q', '--detach', OLD, cwd=host.repo)
    (host.repo / 'web' / 'dist.new').mkdir()  # the packages and the web app are still the newer version's
    assert_gone_back(host, *host.go_back(go_back_command(host)))


def test_going_back_without_the_backup_at_hand_changes_nothing(host: Host) -> None:
    host.update(BROKEN)
    host.backups.rename(host.root / 'unplugged')
    code, said = host.go_back(go_back_command(host))
    assert code == 1
    assert 'the backup is not at' in said
    assert 'Nothing was changed.' in said
    assert host.installed() == (BROKEN, BROKEN)
    assert not host.off
    (host.root / 'unplugged').rename(host.backups)
    assert_gone_back(host, *host.go_back(go_back_command(host)))


def test_going_back_from_a_version_with_the_same_database_keeps_the_data(host: Host) -> None:
    assert host.update(SAME_DATABASE)[0] == 0
    (host.data / 'saved since').write_text('a recipe')
    code, said = host.go_back(go_back_command(host))
    assert code == 0
    assert 'Restored' not in said
    assert host.answering() == OLD
    assert (host.data / 'saved since').read_text() == 'a recipe'


def test_a_file_to_go_back_with_from_an_earlier_update_does_nothing(host: Host) -> None:
    host.update(SAME_DATABASE)
    kept = host.go_back_file.read_bytes()
    host.update(NEW)
    assert f'Goes back from Recipeasy {NEW} to {SAME_DATABASE}' in host.go_back_file.read_text(encoding='utf-8-sig')
    host.go_back_file.write_bytes(kept)
    code, said = host.go_back(go_back_command(host))
    assert code == 1
    assert 'It is out of date.' in said
    assert 'Nothing was changed.' in said
    assert host.answering() == NEW


def in_a_terminal(host: Host, command: str) -> int:
    """Run a command where a program can ask a question, with nobody there to answer."""
    if WINDOWS:
        file = host.root / 'commands.ps1'
        file.write_text(command, encoding='utf-8-sig')
        # A console of its own with a window that is never shown, also where Windows Terminal is the default terminal
        # (#490). Not CREATE_NO_WINDOW: in a console without a window git's prompt (through bash's /dev/tty) fails at
        # once instead of waiting, so this test would pass even for a script that lets git ask.
        hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)
        line = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', HERE / 'stubs.ps1', file]
        script = subprocess.Popen(line, env=host.env, startupinfo=hidden, creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        import pty

        master, slave = pty.openpty()
        line = ['setsid', '--ctty', '--wait', 'bash', '-c', command]
        script = subprocess.Popen(line, env=host.env, stdin=slave, stdout=subprocess.DEVNULL, stderr=slave)
    try:
        return script.wait(timeout=60)
    except subprocess.TimeoutExpired:
        if WINDOWS:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(script.pid)], capture_output=True)
        script.kill()
        pytest.fail('it waits for an answer')


def update_command(host: Host, tag: str) -> str:
    script = str(host.repo / 'scripts' / SCRIPT)
    if not WINDOWS:
        return f'{shlex.quote(script)} {tag}'
    return f"& {literal(script)} {tag} -TaskName {host.name} -Releases '{host.releases.as_uri()}' -WaitSeconds 4"


@pytest.mark.skipif(not WINDOWS, reason='only on Windows does git ask about a file it cannot replace')
def test_git_does_not_ask_about_a_file_held_open(host: Host) -> None:
    with (host.repo / 'backend/src/recipeasy/__init__.py').open():
        assert in_a_terminal(host, update_command(host, NEW)) == 1
    assert host.answering() == OLD
    assert host.installed() == (OLD, OLD)


def test_git_does_not_ask_for_a_password(host: Host) -> None:
    class Closed(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="invented"')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Closed) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f'http://127.0.0.1:{server.server_port}/x.git'
        host.world.run('git', 'remote', 'set-url', 'origin', origin, cwd=host.repo)
        assert in_a_terminal(host, update_command(host, NEW)) not in (0, None)
        server.shutdown()
    assert host.calls == []
    assert host.answering() == OLD


def refuse_the_settings(host: Host) -> None:
    with (host.repo / '.env').open('a') as env:
        env.write('RECIPEASY_MODEL=invented-secret-cloud\n')


def test_a_setting_the_new_version_refuses_brings_the_old_one_back(host: Host) -> None:
    refuse_the_settings(host)
    code, said = host.update()
    assert code == 1
    assert 'RECIPEASY_MODEL: must run on this PC' in said
    assert 'invented-secret' not in said
    assert 'recipeasy.log' not in said
    assert_old_is_back(host, said)


@pytest.mark.parametrize('version', [BROKEN, SAME_DATABASE])
def test_going_back_needs_no_answer_from_the_version_it_leaves(host: Host, version: str) -> None:
    host.update(version)
    refuse_the_settings(host)
    host.extra = {'FAKE_BACKUP_FAIL': '1'}
    code, said = host.update(OLD)
    assert host.installed() == (OLD, OLD)
    assert 'RECIPEASY_MODEL: must run on this PC' in said
    assert 'invented-secret' not in said
    if version == SAME_DATABASE:  # nothing to restore
        assert code == 0
        assert host.answering() == OLD
        return
    assert code == 3
    assert f'Recipeasy {OLD} is installed but STOPPED' in said
    assert host.off


def test_a_newer_release_is_refused_while_the_installed_one_cannot_read_its_settings(host: Host) -> None:
    host.update(SAME_DATABASE)
    refuse_the_settings(host)
    (host.state / 'calls').write_text('')
    code, said = host.update(NEW)
    assert code == 1
    assert 'RECIPEASY_MODEL: must run on this PC' in said
    assert host.calls == []
    assert host.answering() == SAME_DATABASE


def test_without_a_backup_there_is_no_command_to_go_back(host: Host) -> None:
    env = host.repo / '.env'
    env.write_text(env.read_text().split('RECIPEASY_BACKUP_DIR')[0])
    code, said = host.update(BROKEN)
    assert code == 1
    assert 'There is no backup from before this update' in said
    assert not host.go_back_file.exists()
    code, said = host.update(OLD)
    assert code == 3
    assert f'Recipeasy {OLD} is installed but STOPPED' in said


@pytest.mark.skipif(not WINDOWS, reason='only Windows refuses to delete an open file')
def test_going_back_never_leaves_the_newer_migration_with_the_older_version(host: Host) -> None:
    host.update(BROKEN)
    with (host.repo / MIGRATIONS / '0002_new.sql').open():
        code, said = host.update(OLD)
    assert code == 1
    assert '0002_new.sql' in said
    assert host.installed() == (BROKEN, BROKEN)  # put back whole, and on: the database is its own
    assert not host.off
    assert host.starts == ['0.1.0 on 1', '0.1.2 on 1', '0.1.2 on 2']


@pytest.mark.parametrize('tag', [NEW, BAD_LOCK])
def test_files_the_owner_put_there_are_left_alone(host: Host, tag: str) -> None:
    mine = [host.repo / 'backend/src/recipeasy/notes.txt', host.repo / 'scripts/update-new.ps1']
    for path in mine:
        path.write_text('mine')
    host.update(tag)
    assert host.answering() == (NEW if tag == NEW else OLD)
    assert [path.read_text() for path in mine] == ['mine', 'mine']


def test_a_file_in_the_way_of_the_new_version_stops_the_update_first(host: Host) -> None:
    mine = host.repo / MIGRATIONS / '0002_new.sql'
    mine.write_text('-- mine')
    code, said = host.update()
    assert code == 1
    assert '0002_new.sql' in said
    assert host.calls == []
    assert mine.read_text() == '-- mine'


def test_an_ordinary_update_uses_the_installed_task_and_this_projects_releases() -> None:
    """The defaults, which every other test replaces: the author's call names nothing."""
    text = (SCRIPTS / 'update.ps1').read_text(encoding='ascii')  # 5.1 reads anything else in the system's code page
    installer = (SCRIPTS / 'install-windows-task.ps1').read_text(encoding='utf-8')
    assert "[string]$TaskName = 'Recipeasy'," in text
    assert "[string]$TaskName = 'Recipeasy'," in installer
    assert "[string]$Releases = 'https://github.com/GuyTeichman/recipeasy/releases/download'," in text
