"""Request a one-time pairing link and hand it to the installed ChatGPT app."""
import subprocess
from urllib.parse import urlencode
from agents import action


def main():
    result = action('status', 'all')
    if result['agents']['codex'] == 'connected':
        print('A client is already paired. Check the host in ChatGPT Remote.')
        return
    token = action('link', 'codex')['link']
    url = 'https://chatgpt.com/codex/pair?' + urlencode({'pairing_code': token})
    launch = subprocess.run(['am', 'start', '--user', '0', '-a', 'android.intent.action.VIEW',
                             '-p', 'com.openai.chatgpt', '-d', url], capture_output=True)
    if launch.returncode or b'Error' in launch.stderr:
        raise SystemExit('Unable to open ChatGPT. Check the installation and try manual pairing.')
    print('Check ChatGPT, then use ./agents.py status to verify pairing.')


if __name__ == '__main__':
    main()
