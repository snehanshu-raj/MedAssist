# Google Calendar credentials

Drop your OAuth **Desktop app** or **Web application** `client_secret.json`
here, or set `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` in `backend/.env`.

Add `http://localhost:8000/api/google/callback` as an authorised redirect URI
in the Google Cloud Console.

`token.json` is written here after you connect. Both files are gitignored —
never commit them.
