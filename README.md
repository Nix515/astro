# Astro

Astro is a Flutter control app backed by a FastAPI service, a local SQLite cache, and Supabase knowledge storage. Search follows SQLite, then Supabase, then configured external providers. Google credentials stay on the backend.

## Conversational assistant

Astro includes a signed `/v1/chat` endpoint with account-scoped conversation memory, capped at 100 messages per session and expired after 30 days. Users can clear chat history in the app. The UI offers English, Luganda, Runyoro, and Auto-detect. Auto-detect asks the configured language model to identify the latest message and reply in that language; this is a model instruction, not independently verified language identification, so verify quality with native speakers, especially for Runyoro. Configure an OpenAI-compatible HTTPS chat endpoint with `ASTRO_CHAT_ENDPOINT`, `ASTRO_CHAT_API_KEY`, `ASTRO_CHAT_MODEL`, and an exact `ASTRO_CHAT_ALLOWED_HOSTS` allowlist. When a model is enabled, moderation is required by default: configure `ASTRO_CHAT_MODERATION_ENDPOINT`, `ASTRO_CHAT_MODERATION_API_KEY`, and `ASTRO_CHAT_MODERATION_ALLOWED_HOSTS` (default model `omni-moderation-latest`). A moderation outage blocks the chat request. Confirm the moderation provider explicitly supports Luganda and Runyoro before relying on its judgments. Provider credentials never enter the Flutter app. The model and moderation provider receive user messages; review their language support, data retention, and privacy terms before enabling. Without a model provider, Astro uses database knowledge for English queries and does not pretend to provide automatic or regional-language chat; automatic language detection and broad task completion require the model.

## Beginner Setup Guide

### 1. Install the required tools

Install:

- Git
- Python 3.12
- Flutter stable
- Android Studio (for Android builds)
- A GitHub account
- A Supabase account
- A Render account

Verify Flutter and its available platforms:

```powershell
flutter doctor
flutter doctor -v
```

For Android, accept the Android licenses:

```powershell
flutter doctor --android-licenses
```

For iOS builds, use macOS with Xcode. A Windows PC cannot create or sign a final iOS application.

### 2. Run the backend locally

Open PowerShell in the repository root:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
$env:ASTRO_CORS_ORIGINS="http://localhost:..."
Copy-Item .env.example .env
```

Do not commit `.env` or place `SUPABASE_SERVICE_ROLE_KEY`, Google API keys, SMTP passwords, or device secrets in Flutter.

Start the API:

```powershell
uvicorn astro.app:app --reload --port 8000 --env-file .env
```

Check `http://localhost:8000/health`.

### 3. Configure Supabase

1. Create a Supabase project.
2. Open **SQL Editor**.
3. Run `supabase/migrations/202611260001_astro_knowledge.sql`.
4. In **Project Settings > API**, copy:
   - Project URL
   - `anon` public key
   - `service_role` secret key

Set the project URL and **service-role** key on the backend. Set the project URL and **anon** key in the Flutter build environment. The anon key is designed for client use; never distribute the service-role key.

### 4. Configure Google search and translation

Create a Google Programmable Search Engine and enable:

- Custom Search JSON API
- Cloud Translation API, if translation is required

Set the API keys and search engine ID only as backend environment variables. Billing and quotas may apply.

### 5. Run the Flutter app locally

```powershell
cd frontend
flutter pub get
flutter analyze
flutter test
```

For a mobile emulator, start it in Android Studio before running `flutter run`. For local web, use a fixed port so the backend can allow that exact browser origin. Set this in the backend PowerShell window:

```powershell
$env:ASTRO_CORS_ORIGINS="http://localhost:7357"
```

Then run the Flutter web app:

```powershell
flutter run -d chrome --web-port 7357 --dart-define=ASTRO_API_URL=http://localhost:8000 --dart-define=SUPABASE_URL=https://YOUR-PROJECT.supabase.co --dart-define=SUPABASE_ANON_KEY=YOUR_ANON_KEY
```

The app entrypoint is [frontend/lib/main.dart](frontend/lib/main.dart), and the API client is [frontend/lib/api/astro_client.dart](frontend/lib/api/astro_client.dart).

## Deploy the web app to Render

Render can build the Dockerized Flutter web app and proxy `/api` to FastAPI:

The web image installs the pinned Flutter 3.50.1 SDK (Dart 3.14.0) from Google's official archive and verifies its SHA-256 checksum. It marks only the verified `/opt/flutter` SDK checkout as a Git safe directory because Docker's SDK extraction ownership can differ from the build user. Both the repository-root `Dockerfile` and `frontend/Dockerfile` use that SDK, so the build works whether Render's Docker build context is the repository root or `frontend/`. The `render.yaml` blueprint selects `frontend/`.

1. Push the repository to GitHub.
2. In Render, choose **New > Blueprint**.
3. Select the repository and use `render.yaml`.
4. Render creates `astro-api` and `astro-web`.
5. On `astro-api`, set `SUPABASE_URL`, `SUPABASE_ANON_KEY` (the publishable/anon key), and `SUPABASE_SERVICE_ROLE_KEY`. The backend uses the anon key to verify login sessions and the service-role key only for private knowledge storage.
6. On `astro-web`, set the same `SUPABASE_URL` and `SUPABASE_ANON_KEY`. Render passes these to the Flutter web build so login and registration are enabled. Never put `SUPABASE_SERVICE_ROLE_KEY` on `astro-web`.
7. In Supabase, enable the Email provider under **Authentication > Providers**. If email confirmation is enabled, users must confirm their address before logging in.
8. Set `ASTRO_CORS_ORIGINS` to the exact `astro-web` origin, for example `https://astro-web.onrender.com`.
9. Confirm `/health` on the API service.
10. Open the web service URL.

## Deploy the web app to GitHub Pages

GitHub Pages serves the Flutter static web build. It does not run the Python backend; deploy the backend separately on Render or another HTTPS host.

1. Push the repository to a GitHub repository whose default branch is `main`.
2. Open **Settings > Pages**.
3. Under **Build and deployment > Source**, choose **GitHub Actions**. Do not select **Deploy from a branch**; that publishes the repository README/Jekyll page instead of the Flutter app.
4. Open **Settings > Secrets and variables > Actions**.
5. Add repository variable `ASTRO_API_URL` with the public HTTPS backend URL, for example `https://astro-api.onrender.com`.
6. Add repository variable `SUPABASE_URL` with the project URL.
7. Add repository secret `SUPABASE_ANON_KEY` with the public Supabase anon key.
8. Push a commit to `main` or run **Deploy Flutter web to GitHub Pages** manually.
9. Open the Pages URL shown by the workflow.

The workflow builds the app from `frontend/` and uses GitHub's Pages base path: project sites receive `/<repository>/`, while a custom domain is served from `/`. The backend must include the exact Pages origin in `ASTRO_CORS_ORIGINS`. For a repository site, the origin is `https://YOUR-GITHUB-USERNAME.github.io`; for a custom domain, use `https://your-domain.example`.

If the page is blank or displays the repository README, check that **Settings > Pages > Source** is set to **GitHub Actions**, then inspect the latest **Deploy Flutter web to GitHub Pages** run under the repository's **Actions** tab. A Flutter build made from the repository root is not the Pages artifact; the workflow publishes `frontend/build/web`.

The chat provider variables are optional on Render. Set all four `ASTRO_CHAT_*` values on `astro-api` to enable model-backed chat; leave `ASTRO_CHAT_ENDPOINT` unset to use local knowledge and the safe companion fallback.

## Security operations

- GitHub Actions runs Gitleaks secret scanning on pushes, pull requests, and weekly; pull requests also receive dependency review. The backend CI runs `pip-audit`.
- Keep all production keys in Render secret settings. Rotate and revoke any key that was exposed; deleting it from the latest commit is not enough if it exists in Git history.
- Rotation checklist: replace exposed Supabase service-role, Google, chat-provider, and SMTP credentials with newly issued keys; update Render; redeploy; verify service health; then revoke the old keys. Rotate `ASTRO_DEVICE_KEYS` in Render as well. A signed-in user can revoke database-provisioned device keys by signing out; this does not rotate static keys in `ASTRO_DEVICE_KEYS`.
- Restrict Google keys to only the APIs Astro uses and to server-side use where the provider supports it. Set billing budgets/quotas and alerts.
- Render defaults `ASTRO_TRUST_PROXY` to `0`. Keep that unless you have verified that the hosting proxy replaces forwarding headers and you have tested the resulting client-IP behavior.
- Back up the Render SQLite persistent disk and Supabase to a separate protected storage location. Configure encryption, retention, access controls, and failure alerts in the chosen backup service; Render's persistent disk alone is not a backup.
- Test restoring a backup in an isolated staging environment at least quarterly. Record the backup ID, restore time, and result. Do not test recovery against production.
- Use separate staging and production Supabase projects, API keys, and Render services; only synthetic data belongs in staging.
- Before public launch, arrange a written-scope independent security assessment. Include authentication, account isolation, rate limits, device commands, provider egress, deployment configuration, and backup recovery; retest high-severity fixes.
- Review the detailed operator checklist in `backend/SECURITY_POLICY.md`. A successful CI run is not a penetration test or a guarantee of security.

The Pages build sets `--base-href` to `/<repository-name>/`. If Astro is later hosted at a custom domain at the domain root, change `pages.yml` to use `--base-href "/"`.

## Build an installable Android app

The default build creates a debug-signed APK, not a Play Store production release.

Test APK:

```powershell
cd frontend
flutter build apk --release --dart-define=ASTRO_API_URL=https://YOUR-BACKEND.example --dart-define=SUPABASE_URL=https://YOUR-PROJECT.supabase.co --dart-define=SUPABASE_ANON_KEY=YOUR_ANON_KEY
```

The APK is written to `frontend/build/app/outputs/flutter-apk/app-release.apk`. Send it to an Android phone and enable **Install unknown apps** for the transfer app.

Before Play Store distribution:

1. Change `android.defaultConfig.applicationId` in `frontend/android/app/build.gradle.kts` to a unique reverse-DNS ID.
2. Create a signing keystore in Android Studio or with `keytool`.
3. Configure Gradle signing; never commit the keystore or passwords.
4. Build an App Bundle:

```powershell
flutter build appbundle --release --dart-define=ASTRO_API_URL=https://YOUR-BACKEND.example --dart-define=SUPABASE_URL=https://YOUR-PROJECT.supabase.co --dart-define=SUPABASE_ANON_KEY=YOUR_ANON_KEY
```

The bundle is `frontend/build/app/outputs/bundle/release/app-release.aab`. Upload it in Google Play Console.

## Build an installable iOS app

iOS applications must be built and signed on macOS:

```bash
cd frontend
flutter pub get
flutter build ios --release --dart-define=ASTRO_API_URL=https://YOUR-BACKEND.example --dart-define=SUPABASE_URL=https://YOUR-PROJECT.supabase.co --dart-define=SUPABASE_ANON_KEY=YOUR_ANON_KEY
open ios/Runner.xcworkspace
```

In Xcode:

1. Select **Runner** and open **Signing & Capabilities**.
2. Select your Apple Developer Team.
3. Set a unique Bundle Identifier.
4. Connect an iPhone, select it, and choose **Product > Run** for a local/test install.
5. For App Store distribution, add archive/signing configuration and use **Product > Archive**.
6. Upload through **App Store Connect**.

The microphone permission description is in `frontend/ios/Runner/Info.plist`.

### Hey Astro voice wake

Tap the microphone in Ask Astro to start listening for **“Hey Astro”** while the app is open. Say the wake phrase followed by a request, or say “Hey Astro” and then your request. Tap the mic again to stop listening. This is foreground wake-phrase detection using the device/browser speech-recognition service; it is not an always-on background hotword and can stop when the OS suspends the app. Browser and device language support varies. True background wake requires a dedicated native wake-word engine, explicit platform permissions, battery/privacy review, and separate iOS/Android implementation; it is not enabled by this MVP.

## Deploy

1. Push this repository to GitHub and connect it to Render as a Blueprint using `render.yaml`. The blueprint creates `astro-api` and `astro-web`; pushes to the connected branch can auto-deploy both services.
2. In Render, set the requested secret environment variables on `astro-api`. Use the Supabase project URL and the **service role** key. Do not put that key, Google keys, or device secrets in Flutter or GitHub source.
3. In the Supabase SQL Editor, run `supabase/migrations/202611260001_astro_knowledge.sql`. Keep row-level security enabled; only the backend service role should access this table.
4. Create a Google Programmable Search Engine and enable the Custom Search JSON API. Set `GOOGLE_SEARCH_API_KEY` and `GOOGLE_SEARCH_ENGINE_ID` on the Render API service. Enable Cloud Translation v2 and set `GOOGLE_TRANSLATE_API_KEY` to enable optional query/answer translation. Google may require billing and has quotas.
5. Set `ASTRO_DEVICE_KEYS` on Render to JSON containing individually generated device IDs and secrets (minimum 32 characters), plus each device's scopes, targets, and actions. Example shape:

   ```json
   {"phone-1":{"secret":"GENERATE_A_UNIQUE_RANDOM_SECRET_AT_LEAST_32_CHARS","scopes":["voice:query","device:control"],"targets":["lamp-1"],"actions":["turn_on","turn_off"]}}
   ```

6. Confirm the Render API health check at `/health`, then open the `astro-web` URL. Its `/api` route proxies to the backend, so web requests are same-origin. Device credentials are entered in the app's connection settings and held in memory only.

The API service uses a Render persistent disk for SQLite cache and queued Supabase synchronization. Supabase remains the durable shared knowledge store. Apply schema migrations before expecting Supabase-backed queries to work.

## Language Configuration

The app supports English, Luganda, and Runyoro transcript labels. Translation is optional and server-side. `ASTRO_LANGUAGE_CODES_JSON` maps Astro language IDs to Google Cloud Translation language codes, for example `{"lug":"lg"}`. Add a Runyoro mapping only if the enabled Google provider supports the code; otherwise Astro uses the original query and configured search provider. Translation and speech recognition quality depend on provider/device language support and should be validated with native speakers before production.

The Flutter app requests microphone permission when the user taps a microphone control. Speech recognition uses the platform/browser speech service; browser support and available locales vary. Device commands remain confirmation-gated and require a configured backend device controller before they can execute.

## Local Development

Run the API from `backend/` with `uvicorn astro.app:app --reload --port 8000 --env-file .env`. Run the app from `frontend/` with `flutter pub get` then `flutter run`; set the backend URL in connection settings. Copy `.env.example` to `.env` and replace placeholders. Never commit secrets; `.env` is ignored by Git.