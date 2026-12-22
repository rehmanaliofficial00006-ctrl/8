# JXE Music Bot for Railway

One service runs the HTML dashboard and the Python music bot. The dashboard starts with no bot accounts. Use one always-on instance with a persistent volume. No Vercel project or external database is needed.

## Deploy

1. Extract the ZIP. Run `python generate_keys.py` locally with Python 3. This uses only the standard library. It prints two new random values. Keep both in a password manager. Never commit them or paste them into chat.
2. Put the extracted files in the root of a **private** GitHub repository. Include Dockerfile and the static folder. Do not upload the ZIP, accounts.txt, devices.json, keys or .env files.
3. In Railway create a project from this repository. Railway detects Dockerfile. Leave the start command unset. The container starts `python server.py`, binds to the provided PORT, and includes FFmpeg and Node.js.
4. In service Variables, use the raw editor to paste both lines from step 1, including the final equals sign in DATA_KEY. ADMIN_KEY unlocks the dashboard. DATA_KEY encrypts the saved accounts. Keep DATA_KEY unchanged across deploys. If you lose it you cannot recover saved credentials.
5. Attach a volume at `/data` to the service. Railway supplies RAILWAY_VOLUME_MOUNT_PATH automatically. The server refuses to run on Railway without a volume. Use one replica and keep serverless sleep off. Set the health check path to `/health`.
6. Apply changes and deploy. If the first build started before the variables or volume were set, redeploy after configuring them. Under Settings → Networking → Public Networking, choose Generate Domain. Open the HTTPS link.

## Connect a bot

Enter ADMIN_KEY to unlock the dashboard. Enter your own guest bot UID and its guest password, then choose **Add & connect**. This is the same UID and password format used in the original accounts.txt. Do not enter a social login password. Each new account starts connecting immediately. The list refreshes every 10 seconds. Click Lock dashboard on shared devices.

- Connecting means the initial login is underway. Online means the game connection is open. Busy means a bot is occupied.
- Retrying indicates a connection or authentication failure. Check credentials, networking and game client compatibility. Rejected means automatic retries stopped. Remove and re-add to replace incorrect credentials.
- Remove disconnects the bot and deletes its saved login. Device metadata may remain in devices.json. Volume backups may contain older data.
- Invite an online bot to your squad. Type `/play on top` to play the first YouTube match. Use `/search <title>` to choose a result, `/play 1` to replay a playlist item, or `/stop` to stop music. Playlists are temporary.
- The web health check confirms the service is running. It does not verify login, YouTube access or voice. Live playback requires working outbound network access including UDP, and compatible third-party services.

## Operation and testing

The browser keeps the admin key in page memory. API requests use a bearer header. The server never sends saved passwords back to the dashboard. The encrypted login file is accounts.enc. Device metadata is separate. Limit Railway project and log access. Rotate ADMIN_KEY independently if needed.

Use the supplied Dockerfile for Railway. The original main.py standalone launcher and JXE_XT.py are not dashboard entry points. The alternate launcher is included for offline regression tests and is excluded from the deployed image. The dashboard does not expose the standalone /join or /status endpoints.

Offline test suite with Python 3.12, FFmpeg and dependencies installed:

```sh
python -m pip install -r requirements.txt
python -m unittest -v
```

Railway documentation — [Dockerfile](https://docs.railway.com/builds/dockerfiles), [volumes](https://docs.railway.com/volumes), [networking](https://docs.railway.com/networking/public-networking).
