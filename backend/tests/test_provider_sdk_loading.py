"""Anthropic's SDK loads only for a call to Claude (#368), not for a server that never makes one."""

import os
import subprocess
import sys

# The settings cut off from a developer's .env, as `settings_isolation` does for the other tests.
START_THE_APP = """
import sys
from recipeasy.config import Settings
Settings.model_config['env_file'] = None
from recipeasy.main import create_app
create_app()
print('anthropic' in sys.modules)
"""


def test_an_app_with_no_model_never_loads_the_sdk():
    # A new process: this one may have loaded the SDK for another test. Its environment is the isolated one.
    done = subprocess.run(
        [sys.executable, '-c', START_THE_APP], env=dict(os.environ), capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'False'
