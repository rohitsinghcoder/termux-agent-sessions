"""Hand a temporary link to the installed ChatGPT app."""
import argparse
import subprocess
from urllib.parse import urlencode

from agents import action


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true',
                        help='Request another link even if a client is already paired')
    args = parser.parse_args(argv)
    try:
        if not args.force and action('status', 'all')['agents']['codex'] == 'connected':
            print('Already paired. Use --force to add or re-pair a device.')
            return
        token = action('link', 'codex')['link']
        url = 'https://chatgpt.com/codex/pair?' + urlencode({'pairing_code': token})
        launch = subprocess.run(['am', 'start', '--user', '0', '-a', 'android.intent.action.VIEW',
                                 '-p', 'com.openai.chatgpt', '-d', url], capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        parser.exit(1, 'Pairing timed out. Check the host and try again.\n')
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f'Pairing failed. {exc}\n')
    if launch.returncode or b'Error' in launch.stderr or b'Error' in launch.stdout:
        parser.exit(1, 'Unable to open ChatGPT. Check the installation or try manual pairing.\n')
    print('Check ChatGPT, then use ./agents.py status to verify pairing.')


if __name__ == '__main__':
    main()
