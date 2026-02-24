# Power BI Multi-Tenant Embedding with Service Principal Profiles

## Project Summary

This project is a **multi-tenant Power BI embedding platform** built for ISVs (Independent Software Vendors) and enterprise teams that need to deliver isolated Power BI reports to many customers from a single Azure AD application.

The core idea is **Service Principal Profiles** — Microsoft's recommended pattern for scaling Power BI embedding beyond the 1,000 service principal limit. Instead of registering a separate Azure AD app per customer, one service principal can own thousands of profiles. Each profile acts as a distinct identity in Power BI, owning its own workspaces and reports with full isolation from other customers.

<img width="1038" height="566" alt="image" src="https://github.com/user-attachments/assets/5ca49e3f-ef5a-4d74-afb2-9a3729ea248f" />


### Tech Stack

| Layer | Technology |
|---|---|
| Backend API | Python 3.13, FastAPI, Uvicorn |
| Power BI Auth | MSAL (ConfidentialClientApplication, client credentials flow) |
| SQL Auth | MSAL (PublicClientApplication, interactive browser flow) |
| Database | Microsoft Fabric SQL Database (via pyodbc + ODBC Driver 18) |
| Frontend | Vanilla HTML/JS served directly by FastAPI |

---

## Application APIs

### FastAPI Backend (http://localhost:8000)

#### Health

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Returns `{"status": "healthy"}`. Used to verify the server is running. |

---

#### Tenant Endpoints

Tenants represent your customers. Each tenant has a dedicated Service Principal Profile, Power BI workspace, and optionally a report.

---

**`GET /api/tenants`**

Returns all onboarded tenants from the Fabric SQL database.

```json
[
  {
    "tenant_name": "acme-corp",
    "profile_name": "acme-corp",
    "profile_id": "891c50ac-...",
    "workspace_id": "db587c5c-...",
    "report_id": "a1b2c3-...",
    "dataset_id": "d4e5f6-...",
    "created_at": "2026-02-18T10:00:00"
  }
]
```

---

**`GET /api/tenants/{tenant_name}`**

Returns a single tenant's details. Returns `404` if not found.

---

**`POST /api/tenants`**

Onboards a new tenant. This is the primary provisioning endpoint. Accepts `{"tenant_name": "acme-corp"}`.

Internally performs three steps in sequence:
1. Creates a Service Principal Profile in Power BI
2. Creates a Power BI workspace owned by that profile
3. Saves the profile + workspace mapping to Fabric SQL

Returns `409` if tenant already exists.

---

**`DELETE /api/tenants/{tenant_name}`**

Fully deprovisions a tenant:
1. Deletes the workspace from Power BI
2. Deletes the Service Principal Profile from Power BI
3. Removes all records from the database

---

**`POST /api/tenants/{tenant_name}/sync-report`**

Auto-discovers reports in the tenant's workspace and saves the first report's `report_id` and `dataset_id` to the database. Use this after manually uploading a `.pbix` file to the workspace in the Fabric portal.

Returns the discovered report name and IDs. Returns `404` if no reports are found in the workspace.

---

**`GET /api/tenants/{tenant_name}/embed-token`**

Generates a Power BI embed token for the tenant's report. Requires `report_id` and `dataset_id` to be populated (via sync-report first).

Returns an embed token, embed URL, and expiration time. Used for building iframe-based embedded report experiences.

---

**`GET /api/tenants/{tenant_name}/workspace`**

Returns detailed workspace information directly from the Power BI API, including all reports and datasets currently in the workspace. Useful for debugging or inspection.

---

#### Profile Endpoints

Profiles are the Service Principal Profile identities registered under your Azure AD app in Power BI.

---

**`GET /api/profiles`**

Returns all profiles stored in the local Fabric SQL database.

---

**`GET /api/profiles/powerbi`**

Returns all profiles directly from the Power BI REST API (live query, not from DB). Useful for verifying what Power BI actually has registered.

---

### Power BI REST APIs (https://api.powerbi.com/v1.0/myorg)

All Power BI API calls use `Authorization: Bearer <token>` with an app-only token obtained via MSAL client credentials flow. Calls acting as a profile include `X-PowerBI-Profile-Id: <profileId>`.

#### Authentication

| Azure AD Endpoint | Purpose |
|---|---|
| `POST https://login.microsoftonline.com/{tenantId}/oauth2/v2.0/token` | Client credentials grant. Returns a Bearer token scoped to `https://analysis.windows.net/powerbi/api/.default`. Called automatically by MSAL; token is cached and reused until expiry. |

---

#### Profile Management

| Method | Power BI API | Header | Description |
|---|---|---|---|
| `POST /profiles` | Creates a Service Principal Profile | No profile header — runs as the bare service principal | Called during tenant onboarding |
| `GET /profiles` | Lists all profiles owned by the service principal | No profile header | Used by `/api/profiles/powerbi` |
| `DELETE /profiles/{profileId}` | Deletes a profile | No profile header | Called during tenant deletion |

---

#### Workspace Management

All workspace calls include `X-PowerBI-Profile-Id` so they execute under the profile identity, not the service principal directly.

| Method | Power BI API | Description |
|---|---|---|
| `POST /groups?workspaceV2=true` | Creates a new workspace. The profile becomes the workspace Admin. | Called during tenant onboarding after profile creation |
| `GET /groups/{groupId}` | Gets workspace metadata | Called by workspace detail endpoint |
| `DELETE /groups/{groupId}` | Deletes a workspace | Called during tenant deletion |
| `POST /groups/{groupId}/users` | Adds a user to a workspace with a specified role | Called post-creation to optionally add ADMIN_USER for portal visibility |
| `POST /groups/{groupId}/AssignToCapacity` | Assigns workspace to a Fabric/Premium capacity | Called post-creation if CAPACITY_ID is set in `.env` |

---

#### Report & Dataset Operations

| Method | Power BI API | Description |
|---|---|---|
| `GET /groups/{groupId}/reports` | Lists all reports in a workspace | Called by sync-report to discover uploaded reports |
| `GET /groups/{groupId}/datasets` | Lists all datasets in a workspace | Called by workspace detail endpoint |
| `GET /groups/{groupId}/reports/{reportId}` | Gets report metadata including embedUrl | Called by embed-token endpoint |
| `POST /groups/{groupId}/imports` | Imports a `.pbix` file into a workspace | Available in code but not exposed via UI currently |

---

#### Embed Token

| Method | Power BI API | Description |
|---|---|---|
| `POST /GenerateToken` | Generates a short-lived embed token (~1 hour) for embedding a report in an iframe | Body includes datasets, reports, and targetWorkspaces. Requires Fabric/Premium capacity. |

---

### Fabric SQL Database

Authentication to Fabric SQL uses a separate MSAL flow — a Public Client Application with `acquire_token_interactive`, which opens a browser tab for the user to sign in with their Microsoft account. The token is cached in memory for the lifetime of the server process.

| Azure AD Endpoint | Purpose |
|---|---|
| `POST https://login.microsoftonline.com/{tenantId}/oauth2/v2.0/token` | Interactive browser auth scoped to `https://database.windows.net//.default`. Uses the well-known Azure CLI public client ID to avoid needing custom API permissions on the app registration. |

The token is injected directly into pyodbc via `SQL_COPT_SS_ACCESS_TOKEN` — no password in the connection string.

---

## Architectural Request Flows

### 1. Tenant Onboarding

```
Browser (onboard.html)
    |
    |  POST /api/tenants  {"tenant_name": "acme-corp"}
    v
FastAPI (main.py)
    |
    |-- Power BI: POST /profiles
    |       Auth: Bearer token (no profile header)
    |       Body: {"displayName": "acme-corp"}
    |       Returns: {"id": "891c50ac-..."}
    |
    |-- Fabric SQL: INSERT INTO profiles
    |
    |-- Power BI: POST /groups?workspaceV2=true
    |       Auth: Bearer token
    |       Header: X-PowerBI-Profile-Id: 891c50ac-...
    |       Body: {"name": "acme-corp"}
    |       Returns: {"id": "db587c5c-..."}
    |
    |-- Power BI: POST /groups/{id}/users        (optional, adds ADMIN_USER)
    |
    |-- Power BI: POST /groups/{id}/AssignToCapacity  (optional, if CAPACITY_ID set)
    |
    |-- Fabric SQL: INSERT INTO tenants
            (tenant_name, profile_name, workspace_id, report_id=NULL, dataset_id=NULL)
    |
    v
Browser <-- 201 {"tenant_name": "acme-corp", "profile_id": "...", "workspace_id": "..."}
```

---

### 2. Report Sync (after manually uploading a .pbix)

```
Browser (index.html -- "Sync Report" button)
    |
    |  POST /api/tenants/acme-corp/sync-report
    v
FastAPI
    |
    |-- Fabric SQL: SELECT tenant WHERE tenant_name = 'acme-corp'
    |
    |-- Power BI: GET /groups/{workspace_id}/reports
    |       Auth: Bearer token
    |       Header: X-PowerBI-Profile-Id: 891c50ac-...
    |       Returns: [{"id": "rpt-123", "datasetId": "ds-456", "name": "Sales Report"}]
    |
    |-- Fabric SQL: UPDATE tenants SET report_id='rpt-123', dataset_id='ds-456'
    |
    v
Browser <-- 200 {"report_id": "rpt-123", "dataset_id": "ds-456", "report_name": "Sales Report"}
        Status badge: "No Report" -> "Ready"
        Button: "Sync Report" -> "View Report"
```

---

### 3. View Report

```
Browser (index.html -- "View Report" button)
    |
    |  Opens new tab:
    |  https://app.powerbi.com/groups/{workspace_id}/reports/{report_id}
    |
    v
Power BI / Fabric Portal
    (user signs in with their own Microsoft account to view)
```

---

### 4. Embed Token Flow (for iframe embedding)

```
Browser
    |
    |  GET /api/tenants/acme-corp/embed-token
    v
FastAPI
    |
    |-- Fabric SQL: SELECT tenant (get workspace_id, report_id, dataset_id, profile_id)
    |
    |-- Power BI: GET /groups/{workspace_id}/reports/{report_id}
    |       Returns: embedUrl
    |
    |-- Power BI: POST /GenerateToken
            Auth: Bearer token
            Header: X-PowerBI-Profile-Id: 891c50ac-...
            Body: {
              "datasets": [{"id": "ds-456"}],
              "reports":  [{"id": "rpt-123"}],
              "targetWorkspaces": [{"id": "db587c5c-..."}]
            }
            Returns: {"token": "H4sI...", "expiration": "2026-02-18T11:00:00Z"}
    |
    v
Browser <-- {"embed_token": "H4sI...", "embed_url": "https://...", "expiration": "..."}
    (use with powerbi-client JS library to render iframe)
```

---

### 5. Tenant Deletion

```
Browser
    |
    |  DELETE /api/tenants/acme-corp
    v
FastAPI
    |
    |-- Power BI: DELETE /groups/{workspace_id}
    |       Header: X-PowerBI-Profile-Id: 891c50ac-...
    |
    |-- Fabric SQL: DELETE FROM tenants WHERE tenant_name = 'acme-corp'
    |-- Fabric SQL: DELETE FROM profiles WHERE profile_name = 'acme-corp'
    |
    |-- Power BI: DELETE /profiles/{profile_id}
            (no profile header -- runs as service principal)
    |
    v
Browser <-- 200 {"message": "Tenant 'acme-corp' deleted successfully"}
```

---

### 6. Azure AD Token Flow (background, all Power BI calls)

```
FastAPI (first API call, then cached for ~1 hour)
    |
    |  MSAL: acquire_token_for_client()
    |  POST https://login.microsoftonline.com/{tenantId}/oauth2/v2.0/token
    |  Body: client_id, client_secret, grant_type=client_credentials
    |        scope=https://analysis.windows.net/powerbi/api/.default
    v
Azure AD
    |
    |-- Validates app registration and secret
        Returns: {"access_token": "eyJ...", "expires_in": 3600}
    |
    v
FastAPI caches token, reuses for all Power BI calls until expiry
```

---

### 7. Fabric SQL Authentication (on server startup)

```
FastAPI startup -> init_db()
    |
    |  MSAL: acquire_token_interactive()
    |  Uses Public Client App (Azure CLI client ID: 04b07795-...)
    |  scope: https://database.windows.net//.default
    v
Browser opens automatically
    |
    |-- User signs in with Microsoft account
        Azure AD validates and returns SQL access token
    |
    v
FastAPI injects token into pyodbc via SQL_COPT_SS_ACCESS_TOKEN
Token cached in memory for the server session
    |
    v
pyodbc connects to Fabric SQL -> creates tables if not exist
```
