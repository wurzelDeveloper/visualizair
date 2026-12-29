"""Health check of the container: does the server answer? Any answer will do, also "you need a token".

It runs twice a minute, so it only uses the standard library.
"""

import http.client
import sys
from pathlib import Path

PORT = 8765
#: The server notes its port here, which matters if it was started with --port. A note of a container that was killed may
#: still be there; at its port nobody answers.
NOTES = Path.home() / ".local/share/visualizair/servers"


def answers(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/")
        return connection.getresponse().status < 500
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


ports = [PORT, *(int(file.stem) for file in NOTES.glob("*.json") if file.stem.isdecimal())]
sys.exit(0 if any(map(answers, dict.fromkeys(ports))) else 1)
