"""Google sign-in for Calendar access.

Google's "enter a code on another device" sign-in doesn't allow Calendar
access, so the first sign-in uses a normal browser once:

* On the Pi's own desktop: ``inkling google-login`` opens the browser.
* From a laptop over SSH: ``ssh -L 8765:localhost:8765 pi@<pi>`` then run
  ``inkling google-login --no-browser`` on the Pi and open the printed link on
  the laptop.

The resulting token (with a long-lived refresh token) is saved next to the
database and refreshed automatically from then on.
"""

from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar"]


class NotSignedIn(RuntimeError):
    pass


def load_credentials(token_path: Path):
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as e:  # pragma: no cover
        raise NotSignedIn("Install inkling[google] for Google Calendar sync") from e
    if not token_path.exists():
        raise NotSignedIn("Not signed in to Google yet. Run: inkling google-login")
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json())
        else:
            raise NotSignedIn("Google sign-in expired. Run: inkling google-login")
    return creds


def login(client_path: Path, token_path: Path, open_browser: bool = True, port: int = 8765):
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not client_path.exists():
        raise SystemExit(
            f"Missing {client_path}.\n"
            "Create a 'Desktop app' OAuth client in Google Cloud Console (APIs & Services > "
            "Credentials), enable the Google Calendar API, download the JSON and save it there."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(client_path), SCOPES)
    creds = flow.run_local_server(port=port, open_browser=open_browser,
                                  authorization_prompt_message="Open this link to sign in to Google:\n{url}\n")
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json())
    token_path.chmod(0o600)
    return creds


def build_service(token_path: Path):
    from googleapiclient.discovery import build

    creds = load_credentials(token_path)
    return build("calendar", "v3", credentials=creds, cache_discovery=False)
