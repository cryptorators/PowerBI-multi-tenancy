# Power BI Multi-Tenant Embedding with Service Principal Profiles

A demonstration application showing how to implement multi-tenancy in Power BI Embedded using Service Principal Profiles. This approach enables ISVs to scale beyond the 1000-workspace limit while maintaining data isolation between customer tenants.

## Architecture

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   Browser    │────►│   Express    │────►│   FastAPI    │────►│  Power BI    │
│  (HTML/JS)   │     │  (Node.js)   │     │  (Python)    │     │  REST API    │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
                                                │
                                                ▼
                                         ┌──────────────┐
                                         │   SQLite     │
                                         │   Database   │
                                         └──────────────┘
```

**Key Concept:** Each service principal profile acts as an isolated identity in Power BI. One Azure AD service principal creates many profiles, each owning one customer's workspace.

## Features

- **Tenant Onboarding**: Create new customer tenants with dedicated workspaces
- **Profile Management**: Automatic service principal profile creation per tenant
- **Workspace Isolation**: Each tenant gets their own Power BI workspace
- **Embed Reports**: Generate embed tokens scoped to each tenant's profile
- **Tenant List**: View all onboarded tenants and their status

## Prerequisites

Before running this application, you need to set up the following in Azure/Power BI:

### 1. Create Azure AD App Registration

1. Go to [Azure Portal](https://portal.azure.com) → Azure Active Directory → App registrations
2. Click "New registration"
3. Name: `Power BI Embedding Tenant Manager`
4. Supported account types: "Accounts in this organizational directory only"
5. Click "Register"

**Collect these values:**
- **Tenant ID**: Found on the Overview page (Directory ID)
- **Client ID**: Found on the Overview page (Application ID)

**Create a Client Secret:**
1. Go to "Certificates & secrets" → "New client secret"
2. Add description, select expiry, click "Add"
3. Copy the **Value** immediately (you won't see it again)

**Get Service Principal Object ID:**
1. On the app's Overview page, click "Managed application in local directory"
2. Copy the **Object ID** from the Properties page

### 2. Create Security Group

1. Go to Azure Portal → Azure Active Directory → Groups
2. Click "New group"
3. Group type: Security
4. Group name: `Power BI Apps`
5. Click "Create"
6. Open the group → Members → Add members
7. Add your `Power BI Embedding Tenant Manager` application

### 3. Configure Power BI Tenant Settings

1. Go to [Power BI Admin Portal](https://app.powerbi.com/admin-portal/tenantSettings)
2. Enable these settings for the "Power BI Apps" security group:

**Developer settings:**
- ✅ Allow service principals to use Power BI APIs
- ✅ Allow service principals to create and use profiles

**Workspace settings:**
- ✅ Create workspaces (set to "The entire organization")

**Integration settings (optional):**
- ✅ Map and filled map visuals (if your reports use maps)

> ⏳ Settings may take up to 15 minutes to apply

## Project Structure

```
PBIserviceprincipalProfile/
├── backend/
│   ├── main.py              # FastAPI application with API routes
│   ├── powerbi_service.py   # Power BI REST API wrapper
│   ├── database.py          # SQLite database operations
│   ├── requirements.txt     # Python dependencies
│   ├── .env.example         # Environment template
│   └── .env                 # Your configuration (create this)
├── frontend/
│   ├── server.js            # Express server
│   ├── package.json         # Node.js dependencies
│   └── public/
│       ├── index.html       # Tenant list dashboard
│       ├── onboard.html     # Onboard new tenant form
│       ├── embed.html       # Embedded report viewer
│       └── app.js           # Shared JavaScript utilities
└── README.md
```

## Setup

### 1. Configure Environment Variables

```bash
cd backend
cp .env.example .env
```

Edit `.env` with your values:

```env
# Required
TENANT_ID=your-azure-ad-tenant-id
CLIENT_ID=your-app-client-id
CLIENT_SECRET=your-app-client-secret
SERVICE_PRINCIPAL_OBJECT_ID=your-sp-object-id

# Optional
ADMIN_USER=your-email@domain.com    # Added as workspace admin for visibility
CAPACITY_ID=                         # Premium capacity ID (leave empty if none)
FRONTEND_URL=http://localhost:3000
```

### 2. Install Dependencies & Run Backend

```bash
cd backend
pip install -r requirements.txt
python main.py
```

Or with uvicorn directly:
```bash
uvicorn main:app --reload --port 8000
```

The API will be available at `http://localhost:8000`

### 3. Install Dependencies & Run Frontend

```bash
cd frontend
npm install
npm start
```

The frontend will be available at `http://localhost:3000`

## Usage

### Onboard a New Tenant

1. Navigate to `http://localhost:3000`
2. Click "Onboard New Tenant"
3. Enter a tenant name (e.g., "Contoso")
4. Click "Onboard Tenant"

This will:
- Create a service principal profile named "Contoso" in Power BI
- Create a workspace named "Contoso" owned by that profile
- Store the mapping in the local SQLite database

### View Onboarded Tenants

The home page shows all onboarded tenants with:
- Tenant name
- Workspace ID
- Status (Ready/No Report)
- Creation date
- Actions (View Report, Delete)

### View Embedded Report

After importing a PBIX file to a tenant's workspace:
1. Click "View Report" on the tenant row
2. The report will be embedded using a token generated with the tenant's profile identity

### Add Reports to a Tenant Workspace

Currently, reports must be added manually or via the API:

**Manual (Power BI Service):**
1. Log in to Power BI with the ADMIN_USER account
2. Navigate to the tenant's workspace
3. Upload/import your PBIX file

**Via API (future enhancement):**
The backend has `import_pbix()` function ready - just needs a POST endpoint

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/tenants` | List all tenants |
| `POST` | `/api/tenants` | Onboard new tenant |
| `GET` | `/api/tenants/{name}` | Get tenant details |
| `DELETE` | `/api/tenants/{name}` | Delete tenant |
| `GET` | `/api/tenants/{name}/embed-token` | Get embed token |
| `GET` | `/api/tenants/{name}/workspace` | Get workspace details |
| `GET` | `/api/profiles` | List profiles (database) |
| `GET` | `/api/profiles/powerbi` | List profiles (Power BI API) |

## How Service Principal Profiles Work

1. **Parent Service Principal**: Your Azure AD app registration creates one service principal
2. **Child Profiles**: The service principal creates "profiles" via the Power BI REST API
3. **Profile Identity**: API calls with `X-PowerBI-Profile-Id` header execute as that profile
4. **Workspace Ownership**: Each profile creates/owns its own workspace(s)
5. **Data Isolation**: Profiles cannot access each other's workspaces

```
Service Principal (Azure AD)
    │
    ├── Profile: Contoso    ──► Workspace: Contoso    ──► Reports, Datasets
    ├── Profile: Fabrikam   ──► Workspace: Fabrikam   ──► Reports, Datasets
    └── Profile: Acme       ──► Workspace: Acme       ──► Reports, Datasets
```

## Troubleshooting

### "Failed to acquire token"
- Verify TENANT_ID, CLIENT_ID, CLIENT_SECRET in `.env`
- Ensure client secret hasn't expired

### "Failed to create profile"
- Ensure "Allow service principals to create and use profiles" is enabled
- Ensure app is a member of the security group
- Wait 15 minutes for settings to propagate

### "Failed to create workspace"
- Ensure "Create workspaces" setting allows the security group
- Verify SERVICE_PRINCIPAL_OBJECT_ID is correct

### "Backend unavailable"
- Ensure FastAPI backend is running on port 8000
- Check for Python import errors in terminal

## References

- [Microsoft Docs: Service Principal Profiles for Multi-Tenancy](https://learn.microsoft.com/en-us/power-bi/developer/embedded/embed-multi-tenancy)
- [Power BI REST API: Profiles](https://docs.microsoft.com/en-us/rest/api/power-bi/profiles)
- [GitHub: AppOwnsDataMultiTenant Sample](https://github.com/PowerBiDevCamp/AppOwnsDataMultiTenant)

## License

MIT
