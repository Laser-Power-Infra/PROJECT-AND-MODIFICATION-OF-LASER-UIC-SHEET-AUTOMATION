"""Only needed if you have credentials.json but no token.json (run once on a PC with a browser):
    pip install google-auth-oauthlib
    python auth.py
Log in with an account that can EDIT the sheet -> writes secrets/token.json."""
from google_auth_oauthlib.flow import InstalledAppFlow

from common import SECRETS
from gsheet import SCOPES

old = SECRETS / "token.json"
if old.exists():
    old.replace(SECRETS / "token.old.json")   # keep the previous token
flow = InstalledAppFlow.from_client_secrets_file(str(SECRETS / "credentials.json"), SCOPES)
creds = flow.run_local_server(port=0, prompt="select_account consent", open_browser=False,
                              authorization_prompt_message="OPEN THIS LINK TO LOGIN: {url}")
(SECRETS / "token.json").write_text(creds.to_json())
print("saved", SECRETS / "token.json")
