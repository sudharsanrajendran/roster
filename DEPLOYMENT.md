# Deployment guide – Universal Roster Automation

> **Status: test deployment live on Vercel, sign-in off, fictional data only** (section 6, option C).
> The production setup (sign-in + persistent storage) is still to be done; run those steps only after approval. Items marked **[VERIFY]** could not be checked on the development
> machine; items marked **[REVIEW REQUIRED]** need a decision or a security/compliance review.

## 1. What the application is

| Part | Technology | Build / run |
|---|---|---|
| Frontend | React 18 · TypeScript · MUI 6 · Vite 5 (static single-page app) | `npm ci` → `npm run build` → static files in `frontend/dist` |
| Backend | Python 3.11+ (tested 3.14) · FastAPI · Uvicorn · Pandas · OpenPyXL | `pip install -r requirements.txt` → `uvicorn app.main:app` |
| Storage | Local disk: uploads, generated workbooks + backups, `history.json`, `shift_mapping.json`, `employee_mappings.json`, settings | Folders set by `NOC_*_DIR` variables |

The frontend calls the backend at `VITE_API_URL` (empty = same origin). The backend only accepts browser
calls from the origins in `NOC_CORS_ORIGINS`.

## 2. Where to host what

**Frontend → Vercel.** It is a static Vite build; `frontend/vercel.json` is ready.

**Backend → Vercel for testing only.** It runs there (section 6, option C), but Vercel Functions do not
fit this API for real use:

* uploads are stored by one request and read by later requests (analyse → approve → download); Vercel
  function instances do not share a disk, so files would disappear between steps;
* history, saved shift times and saved employee matches are JSON files that must persist;
* the request-body limit of Vercel Functions (about 4.5 MB) is below the app's 20 MB upload limit [VERIFY current limit].

**Recommended for CBTS: Azure** (App Service for Containers, or Azure Container Apps) with an Azure Files
share mounted at `/data`. It supports managed identity, Entra ID sign-in, and keeps the data in the
company tenant. **Simpler alternative:** Render (Docker web service + persistent disk).

Run **one instance with one worker**: the JSON stores are file-based and are not designed for several
instances writing at the same time.

## 3. Sign-in (Microsoft Entra ID)

The hosted app requires a **company Microsoft sign-in**:

* **Frontend:** users see a "Sign in with Microsoft" screen; after sign-in every API call carries an
  access token (MSAL, authorization code flow with PKCE; tokens kept in `sessionStorage`). The header shows
  the signed-in user with a sign-out button.
* **Backend:** every `/api/*` request except `/api/health` must carry a valid Entra ID access token for
  this API: signature (Microsoft's published keys), tenant/issuer, audience, expiry and the
  `access_as_user` scope are checked; optionally an app role. Otherwise the API answers 401/403.
  The interactive API docs (`/docs`) are switched off when sign-in is on.
* **Local use is unchanged:** without the `VITE_AUTH_*` / `NOC_AUTH_*` settings there is no sign-in, as before.
  The Docker image sets `NOC_AUTH_REQUIRED=true`, so a hosted backend **refuses to start** without sign-in settings.

### 3.1 App registration (once, by someone allowed to register apps in the CBTS tenant)

One registration is used for both the web page and the API. **[REVIEW REQUIRED]** your tenant may
require an admin or an approval process for new app registrations.

1. Entra admin center → **App registrations → New registration**. Name `Roster Automation`, *Accounts in
   this organizational directory only*. Note the **Application (client) ID** and **Directory (tenant) ID**.
2. **Authentication → Add a platform → Single-page application**, redirect URIs (exact, including `/redirect.html`):
   * `https://<your-vercel-app>.vercel.app/redirect.html`
   * `http://localhost:5173/redirect.html` (only if sign-in is also tested locally)

   Front-channel logout URL / implicit grant: leave off (not needed).
3. **Expose an API** → Application ID URI → accept `api://<client-id>` → **Add a scope** `access_as_user`
   (Admins and users; display name "Use the Roster Automation").
4. **Manifest**: set `"requestedAccessTokenVersion": 2` (older manifest view: `"accessTokenAcceptedVersion": 2`).
5. **API permissions → Add a permission → My APIs → Roster Automation → `access_as_user`** →
   *Grant admin consent* (or let users consent on first sign-in, if your tenant allows it).
6. Optional, to limit who may use it: **App roles → Create** `Roster.User` (Users/Groups) → Enterprise
   applications → Roster Automation → *Assignment required = Yes* → assign the NOC users/group; then set
   `NOC_AUTH_ALLOWED_ROLES=Roster.User` on the backend.

No client secret or certificate is needed (public SPA client + token validation with public keys).

### 3.2 Values to set

| Where | Variable | Value |
|---|---|---|
| Vercel | `VITE_AUTH_CLIENT_ID` | Application (client) ID |
| Vercel | `VITE_AUTH_TENANT_ID` | Directory (tenant) ID |
| Vercel | `VITE_AUTH_API_SCOPE` | `api://<client-id>/access_as_user` |
| Backend | `NOC_AUTH_TENANT_ID` | Directory (tenant) ID |
| Backend | `NOC_AUTH_AUDIENCE` | `<client-id>,api://<client-id>` (v2 tokens carry the client id) |

These IDs are public identifiers, not secrets – but still set them in the platforms, not in the repository.

**[REVIEW REQUIRED]** Security review of the sign-in code (`backend/app/auth.py`,
`frontend/src/services/auth.ts`) before going live (company standard for security-relevant code).
Rosters contain employee names, IDs and phone numbers (regulated personal data – see the CBTS Data
Classification Policy and AI Acceptable Use Policy: https://connect.cbts.com/redir/44051).

## 4. Environment variables

### Frontend (Vercel → Project → Settings → Environment Variables)

| Name | Required | Example | Notes |
|---|---|---|---|
| `VITE_API_URL` | yes (split hosting) | `https://roster-api.azurewebsites.net` | Backend base URL, no trailing slash, without `/api`. Built into the public bundle – never a secret. Leave empty when the backend serves the frontend itself. |
| `VITE_BACKEND_URL` | no | `http://127.0.0.1:8000` | Local dev server proxy target only. |
| `VITE_AUTH_CLIENT_ID` | yes (hosted) | `<client-id>` | Section 3. All three `VITE_AUTH_*` empty = no sign-in (local use). |
| `VITE_AUTH_TENANT_ID` | yes (hosted) | `<tenant-id>` | 〃 |
| `VITE_AUTH_API_SCOPE` | yes (hosted) | `api://<client-id>/access_as_user` | 〃 |

### Backend (hosting platform → App settings / Environment)

| Name | Required | Example | Notes |
|---|---|---|---|
| `NOC_CORS_ORIGINS` | yes (split hosting) | `https://roster-automation.vercel.app` | Comma-separated allowed browser origins, no trailing slash. |
| `NOC_CORS_ORIGIN_REGEX` | no | `^https://roster-automation-[a-z0-9-]+-team\.vercel\.app$` | Allow Vercel preview deployments. |
| `NOC_DATA_DIR` | yes | `/data/data` | Set in the Dockerfile; keep on the persistent volume. |
| `NOC_UPLOAD_DIR` | yes | `/data/uploads` | 〃 |
| `NOC_OUTPUT_DIR` | yes | `/data/outputs` | 〃 |
| `NOC_MAX_UPLOAD_MB` | no | `20` | Upload size limit. |
| `PORT` | host-dependent | `8000` | Azure App Service: also set `WEBSITES_PORT=8000`. |
| `NOC_AUTH_TENANT_ID` | yes (hosted) | `<tenant-id>` | Section 3. |
| `NOC_AUTH_AUDIENCE` | yes (hosted) | `<client-id>,api://<client-id>` | Comma separated. |
| `NOC_AUTH_SCOPE` | no | `access_as_user` | Default `access_as_user`. |
| `NOC_AUTH_ALLOWED_ROLES` | no | `Roster.User` | Only users with one of these app roles. |
| `NOC_AUTH_REQUIRED` | set in image | `true` | Start-up fails if sign-in is not configured. |

No API keys, passwords, client secrets or connection strings are used by the application. Templates: `backend/.env.sample`,
`frontend/.env.sample`. Never commit a real `.env` file (they are git-ignored).

## 5. GitHub upload (only after approval)

> Your `Downloads` folder is itself a Git repository. **Do not** run `git add` there – create a separate
> repository inside the project folder. Use a **private** repository (company GitHub organisation).

```powershell
cd "<path-to>\noc-roster-automation"
```
```powershell
git init -b main
```
```powershell
git add .
```
```powershell
git status
```
Check the list: about 80 files; no `.xlsx`, no `docs/test-evidence`, no `*.local.json`, no `.env`,
nothing under `backend/uploads`, `backend/outputs`, `backend/data` except `.gitkeep`.
```powershell
git commit -m "Universal Roster Automation: multi-roster support and deployment configuration"
```
With the GitHub CLI (creates a private repository and pushes):
```powershell
gh repo create <org-or-user>/roster-automation --private --source . --remote origin --push
```
Or with an existing empty repository:
```powershell
git remote add origin https://github.com/<org-or-user>/roster-automation.git
```
```powershell
git push -u origin main
```

Kept **only locally** (git-ignored, contain employee data): `docs/test-evidence/` screenshots,
`backend/tests/real_expected.local.json`, `frontend/e2e/e2e_names.local.json`, all workbooks, and the
`backend/uploads|outputs|data` contents.

## 6. Backend deployment

The container is defined in `backend/Dockerfile` (Python 3.14-slim, non-root user, health check,
data under `/data`). **[VERIFY]** Docker was not available on the development machine, so the image
build has not been run; the pinned `requirements.txt` was installed and tested in a clean environment.

### Option A – Azure App Service for Containers (recommended)

Replace the `<…>` values. Run with `az login` (short-lived credentials). [VERIFY] the commands against
your subscription's policies (region, SKU, naming).

```powershell
az group create --name rg-roster-automation --location <region>
```
```powershell
az acr create --resource-group rg-roster-automation --name <acrname> --sku Basic
```
```powershell
az acr build --registry <acrname> --image roster-api:1.0 .\backend
```
```powershell
az storage account create --resource-group rg-roster-automation --name <storageacct> --sku Standard_LRS --kind StorageV2
```
```powershell
az storage share-rm create --resource-group rg-roster-automation --storage-account <storageacct> --name roster-data --quota 5
```
```powershell
az appservice plan create --resource-group rg-roster-automation --name plan-roster --is-linux --sku B1
```
```powershell
az webapp create --resource-group rg-roster-automation --plan plan-roster --name <apiname> --deployment-container-image-name <acrname>.azurecr.io/roster-api:1.0
```
Pull the image with the app's **managed identity** (no registry password):
```powershell
az webapp identity assign --resource-group rg-roster-automation --name <apiname>
```
```powershell
az role assignment create --assignee <principalId-from-previous-output> --role AcrPull --scope $(az acr show --name <acrname> --query id --output tsv)
```
```powershell
az webapp config set --resource-group rg-roster-automation --name <apiname> --generic-configurations '{\"acrUseManagedIdentityCreds\": true}'
```
Mount the file share at `/data` (the storage key is stored by Azure only – never in the repository):
```powershell
az webapp config storage-account add --resource-group rg-roster-automation --name <apiname> --custom-id rosterdata --storage-type AzureFiles --account-name <storageacct> --share-name roster-data --mount-path /data --access-key $(az storage account keys list --resource-group rg-roster-automation --account-name <storageacct> --query [0].value --output tsv)
```
Settings:
```powershell
az webapp config appsettings set --resource-group rg-roster-automation --name <apiname> --settings WEBSITES_PORT=8000 NOC_CORS_ORIGINS=https://<your-vercel-app>.vercel.app NOC_AUTH_TENANT_ID=<tenant-id> NOC_AUTH_AUDIENCE=<client-id>,api://<client-id>
```
Keep a single instance (no scale-out). Then check `https://<apiname>.azurewebsites.net/api/health`.
Do **not** also switch on App Service "Authentication" – sign-in is handled by the app (section 3).

### Option B – Render (simplest)

1. Render → New → Web Service → connect the GitHub repository.
2. Runtime **Docker**, Root Directory `backend`, Dockerfile path `backend/Dockerfile`.
3. Add a **persistent disk** mounted at `/data` (1 GB is plenty). Instances: 1.
4. Environment: `NOC_CORS_ORIGINS=https://<your-vercel-app>.vercel.app`, `NOC_AUTH_TENANT_ID`, `NOC_AUTH_AUDIENCE` (section 3).
5. Health check path: `/api/health`. Deploy and open `https://<service>.onrender.com/api/health`.

### Option C – Vercel (current test deployment; fictional data only)

The backend runs as a Vercel Function (FastAPI preset). Current setup:

| | Website | Backend |
|---|---|---|
| Vercel project | `roster-automation` | `roster-3lo7` |
| Address | https://roster-automation-zeta.vercel.app | https://roster-3lo7.vercel.app |
| Root Directory | `frontend` | `backend` |
| Framework preset | Vite (Node 24.x) | FastAPI (Python 3.12 runtime) |
| Environment (Production) | `VITE_API_URL=https://roster-3lo7.vercel.app` | see below |

Backend environment variables (Vercel → `roster-3lo7` → Settings → Environment Variables):

| Name | Value | Why |
|---|---|---|
| `NOC_DATA_DIR` | `/tmp/noc/data` | Only `/tmp` is writable on Vercel |
| `NOC_UPLOAD_DIR` | `/tmp/noc/uploads` | 〃 |
| `NOC_OUTPUT_DIR` | `/tmp/noc/outputs` | 〃 |
| `NOC_CORS_ORIGINS` | `https://roster-automation-zeta.vercel.app` | Only the website may call the API |
| `NOC_MAX_UPLOAD_MB` | `4` | Stays under Vercel's ~4.5 MB request limit [VERIFY current limit] |

Both projects are connected to the GitHub repository: every push to `main` rebuilds both.
Changing an environment variable needs a redeploy (Deployments → ⋯ → Redeploy, or `vercel redeploy <url>`).

> When setting `/tmp/...` values with the Vercel CLI from Git Bash on Windows, set
> `MSYS_NO_PATHCONV=1` first – otherwise Git Bash silently turns `/tmp/...` into a `C:/...` path and the
> backend fails to start with `Read-only file system: '/var/task/C:'`.

**Limits of this option** – fine for a demo, not for real rosters:

* `/tmp` is per instance and temporary: uploads, generated files, history and saved matches can vanish
  when the function goes idle, and a step can fail with "file not found" if Vercel routes it to another
  instance – upload again in that case.
* Uploads are limited to 4 MB per file.
* **[REVIEW REQUIRED]** Sign-in is off (`NOC_AUTH_REQUIRED` is not set; the Docker image's `true` does not
  apply on Vercel): anyone with the address can use it. Before real data: configure sign-in (section 3)
  and move the backend to persistent storage (option A or B).
* Python 3.12 on Vercel vs 3.14 in development: the live end-to-end test with fictional rosters passed.

## 7. Frontend deployment on Vercel

**Dashboard:**
1. Vercel → Add New → Project → import the GitHub repository.
2. **Root Directory: `frontend`**. Framework preset Vite is detected; build `npm run build`, output `dist`
   (also defined in `frontend/vercel.json`).
3. Environment variables `VITE_API_URL` = backend URL, plus `VITE_AUTH_CLIENT_ID`, `VITE_AUTH_TENANT_ID`,
   `VITE_AUTH_API_SCOPE` (section 3) – Production, and Preview if used. They are built in, so redeploy after changing them.
4. Deploy. Copy the Vercel URL into the backend's `NOC_CORS_ORIGINS` (restart the backend) and into the
   app registration's redirect URIs as `https://<your-vercel-app>.vercel.app/redirect.html`.
   Preview deployments get other URLs: add those redirect URIs too, or test sign-in on Production only.

**CLI alternative:**
```powershell
npm install --global vercel
```
```powershell
cd "<path-to>\noc-roster-automation\frontend"
```
```powershell
vercel link
```
```powershell
vercel env add VITE_API_URL production
```
```powershell
vercel env add VITE_AUTH_CLIENT_ID production
```
```powershell
vercel env add VITE_AUTH_TENANT_ID production
```
```powershell
vercel env add VITE_AUTH_API_SCOPE production
```
```powershell
vercel --prod
```

`vercel.json` adds the single-page-app fallback (so `/history`, `/settings` reload correctly), long
caching for `/assets`, basic security headers, and serves `redirect.html` (the Microsoft sign-in
return page) uncached. `X-Frame-Options` is `SAMEORIGIN` because MSAL renews tokens in a hidden same-site frame.

## 8. Check after deployment (with fictional test files)

1. `https://<backend>/api/health` returns `"status": "ok"`; `https://<backend>/api/history` without
   sign-in returns **401** (proves the API is protected).
2. Open the Vercel URL → **Sign in with Microsoft** → back in the app, your name is shown top right and
   the header shows **API online**.
3. Upload two team rosters + a template → **ANALYZE & UPDATE ROSTER** → preview shows the rows.
4. **Approve & Generate Excel** → **DOWNLOAD UPDATED ROSTERDATA EXCEL** opens a valid workbook.
5. Processing History lists the run; restart the backend and check the history is still there
   (proves the persistent volume works).

## 9. Remaining manual steps and known limitations

* **[REVIEW REQUIRED]** The current Vercel test deployment is open (no sign-in) and keeps data only temporarily –
  fictional rosters only (section 6, option C).
* **[REVIEW REQUIRED]** App registration in the CBTS tenant (section 3.1) and security review of the sign-in code before go-live.
* **[VERIFY]** A real Microsoft sign-in has not been tested yet (needs the app registration). Tested so far:
  token checks with locally signed test tokens, and the sign-in screen and sign-in request in the browser.
* **[REVIEW REQUIRED]** `react-router-dom` 6.30.6 (part of the shipped app) has published advisories
  (open redirect, ReDoS); the fix is the major upgrade to v7 – recommended as a separate, tested change.
  `vite`/`esbuild` advisories affect only the local development server, not the deployed build.
* **[VERIFY]** Build the Docker image once (`docker build ./backend`) or let ACR/Render build it.
* Legacy `.xls` rosters need LibreOffice, which is not in the container; `.xlsx`/`.xlsm` work.
* Uploads are deleted after 24 h, generated files after 30 days (Settings page); backups of templates are kept
  with the outputs.
* The local launcher `start_application.bat` is unchanged in purpose and still works for local use.
