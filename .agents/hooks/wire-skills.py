#!/usr/bin/env python3
"""Read-only Claude SessionStart projection advisory."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    root = Path(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd()).absolute()
    try:
        result = subprocess.run(
            [sys.executable, '-B', str(root / 'scripts/sync-skills.py'), '--wire-project', '--check-only', '--json'],
            cwd=root, capture_output=True, timeout=30,
        )
        notices = json.loads(result.stdout).get('advisory')
        if notices:
            message = '; '.join(notices) + '. Run harness-aware fit and review changes before applying.'
            print(json.dumps({'systemMessage': message, 'hookSpecificOutput': {
                'hookEventName': 'SessionStart', 'additionalContext': message}}))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
