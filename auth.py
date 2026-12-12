# Run once on your own computer, then copy token.json to the server.
from google_auth_oauthlib.flow import InstalledAppFlow

flow = InstalledAppFlow.from_client_secrets_file(
    "client_secret.json", ["https://www.googleapis.com/auth/youtube.upload"])
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
open("token.json", "w").write(creds.to_json())
print("Saved token.json")
