"""One-time OAuth consent for the local Gemvis agenda (desktop OAuth client)."""
import argparse
import json
import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/calendar.events.readonly"]
DEST = Path.home() / ".gemvis" / "google-agenda.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client_json", type=Path, help="Google Desktop OAuth client JSON")
    args = parser.parse_args()
    if DEST.exists():
        parser.error("Already configured. Revoke the prior grant and remove the local credential file before reconnecting.")
    config = json.loads(args.client_json.read_text(encoding="utf-8"))
    if "installed" not in config:
        parser.error("Use a Desktop app OAuth client.")
    # Reject substituted auth endpoints before opening a browser or sending secrets.
    installed = config["installed"]
    if installed.get("auth_uri") != "https://accounts.google.com/o/oauth2/auth" or installed.get("token_uri") != "https://oauth2.googleapis.com/token":
        parser.error("OAuth client JSON does not use the expected Google endpoints.")
    flow = InstalledAppFlow.from_client_config(config, SCOPES, autogenerate_code_verifier=True)
    credentials = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent")
    if not credentials.refresh_token:
        parser.error("Google did not return an offline refresh token.")
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(DEST, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump({"client_id": credentials.client_id, "client_secret": credentials.client_secret,
                   "refresh_token": credentials.refresh_token}, out)
    print("Google Calendar connected in read-only mode.")


if __name__ == "__main__":
    main()
