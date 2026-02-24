"""
FastAPI backend for Power BI Multi-Tenant Embedding with Service Principal Profiles.
"""
import os
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Optional
from dotenv import load_dotenv

import database_fabric as db
import powerbi_service as pbi

load_dotenv()

app = FastAPI(
    title="Power BI Multi-Tenant API",
    description="API for managing Power BI embedded multi-tenancy using service principal profiles",
    version="1.0.0"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files from frontend/public
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend" / "public"
print(f"Frontend directory: {FRONTEND_DIR} (exists: {FRONTEND_DIR.exists()})")
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


# ============ Request/Response Models ============

class OnboardTenantRequest(BaseModel):
    tenant_name: str


class TenantResponse(BaseModel):
    tenant_name: str
    profile_name: str
    profile_id: str
    workspace_id: Optional[str] = None
    report_id: Optional[str] = None
    dataset_id: Optional[str] = None
    created_at: str


class ProfileResponse(BaseModel):
    profile_name: str
    profile_id: str
    exclusive: bool
    created_at: str


class EmbedTokenResponse(BaseModel):
    embed_token: str
    embed_url: str
    report_id: str
    expiration: str


# ============ Health Check ============

@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "Power BI Multi-Tenant API"}


# ============ Tenant Endpoints ============

@app.get("/api/tenants", response_model=list[TenantResponse])
def list_tenants():
    """Get all onboarded tenants."""
    tenants = db.get_all_tenants()
    return tenants


@app.get("/api/tenants/{tenant_name}", response_model=TenantResponse)
def get_tenant(tenant_name: str):
    """Get a specific tenant by name."""
    tenant = db.get_tenant(tenant_name)
    if not tenant:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_name}' not found")
    return tenant


@app.post("/api/tenants", response_model=TenantResponse, status_code=201)
def onboard_tenant(request: OnboardTenantRequest):
    """
    Onboard a new tenant.
    
    This will:
    1. Create a new service principal profile in Power BI
    2. Create a new workspace under that profile's identity
    3. Store the mapping in the database
    """
    tenant_name = request.tenant_name.strip()
    
    if not tenant_name:
        raise HTTPException(status_code=400, detail="Tenant name is required")
    
    # Check if tenant already exists
    existing = db.get_tenant(tenant_name)
    if existing:
        raise HTTPException(status_code=409, detail=f"Tenant '{tenant_name}' already exists")
    
    try:
        # Step 1: Create service principal profile
        profile_result = pbi.create_profile(tenant_name)
        profile_id = profile_result["id"]
        
        # Store profile in database
        db.create_profile(
            profile_name=tenant_name,
            profile_id=profile_id,
            exclusive=True
        )
        
        # Step 2: Create workspace as the profile
        workspace_result = pbi.create_workspace(tenant_name, profile_id)
        workspace_id = workspace_result["id"]
        
        # Step 3: Store tenant in database
        tenant = db.create_tenant(
            tenant_name=tenant_name,
            profile_name=tenant_name,
            workspace_id=workspace_id
        )
        
        # Add profile_id to response
        tenant["profile_id"] = profile_id
        
        return tenant
        
    except Exception as e:
        # Cleanup on failure
        try:
            profile = db.get_profile(tenant_name)
            if profile:
                pbi.delete_profile(profile["profile_id"])
                db.delete_profile(tenant_name)
        except:
            pass
        
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/tenants/{tenant_name}")
def delete_tenant(tenant_name: str):
    """
    Delete a tenant and its associated resources.
    
    This will:
    1. Delete the workspace from Power BI
    2. Delete the profile from Power BI (if exclusive)
    3. Remove records from the database
    """
    tenant = db.get_tenant(tenant_name)
    if not tenant:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_name}' not found")
    
    try:
        # Delete workspace from Power BI
        if tenant.get("workspace_id") and tenant.get("profile_id"):
            try:
                pbi.delete_workspace(tenant["workspace_id"], tenant["profile_id"])
            except Exception:
                pass  # Workspace might already be deleted
        
        # Delete from database (this also handles profile deletion if exclusive)
        deleted_info = db.delete_tenant(tenant_name)
        
        # If profile was marked for deletion, delete from Power BI
        if deleted_info and deleted_info.get("profile_deleted") and tenant.get("profile_id"):
            try:
                pbi.delete_profile(tenant["profile_id"])
            except Exception:
                pass  # Profile might already be deleted
        
        return {"message": f"Tenant '{tenant_name}' deleted successfully"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tenants/{tenant_name}/embed-token", response_model=EmbedTokenResponse)
def get_embed_token(tenant_name: str):
    """
    Get an embed token for viewing a tenant's report.
    
    Requires that the tenant has a report and dataset configured.
    """
    tenant = db.get_tenant(tenant_name)
    if not tenant:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_name}' not found")
    
    if not tenant.get("report_id") or not tenant.get("dataset_id"):
        raise HTTPException(
            status_code=400, 
            detail=f"Tenant '{tenant_name}' does not have a report configured. Import a PBIX file first."
        )
    
    try:
        # Get embed URL
        embed_url = pbi.get_report_embed_url(
            tenant["workspace_id"],
            tenant["report_id"],
            tenant["profile_id"]
        )
        
        # Generate embed token
        token_result = pbi.generate_embed_token(
            tenant["workspace_id"],
            tenant["report_id"],
            tenant["dataset_id"],
            tenant["profile_id"]
        )
        
        return {
            "embed_token": token_result["token"],
            "embed_url": embed_url,
            "report_id": tenant["report_id"],
            "expiration": token_result["expiration"]
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/tenants/{tenant_name}/sync-report")
def sync_report(tenant_name: str):
    """Auto-discover the first report in the tenant's workspace and save report_id + dataset_id."""
    tenant = db.get_tenant(tenant_name)
    if not tenant:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_name}' not found")
    if not tenant.get("workspace_id"):
        raise HTTPException(status_code=400, detail="Tenant workspace not configured")

    try:
        reports = pbi.get_reports_in_workspace(tenant["workspace_id"], tenant["profile_id"])
        if not reports:
            raise HTTPException(status_code=404, detail="No reports found in workspace. Upload a .pbix file first.")

        report = reports[0]
        report_id = report["id"]
        dataset_id = report.get("datasetId", "")

        db.update_tenant(tenant_name, report_id=report_id, dataset_id=dataset_id)

        return {
            "message": f"Report synced for tenant '{tenant_name}'",
            "report_id": report_id,
            "dataset_id": dataset_id,
            "report_name": report.get("name", "")
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tenants/{tenant_name}/workspace")
def get_tenant_workspace_details(tenant_name: str):
    """Get detailed workspace info including reports and datasets."""
    tenant = db.get_tenant(tenant_name)
    if not tenant:
        raise HTTPException(status_code=404, detail=f"Tenant '{tenant_name}' not found")
    
    if not tenant.get("workspace_id"):
        raise HTTPException(status_code=400, detail="Tenant workspace not configured")
    
    try:
        workspace = pbi.get_workspace(tenant["workspace_id"], tenant["profile_id"])
        reports = pbi.get_reports_in_workspace(tenant["workspace_id"], tenant["profile_id"])
        datasets = pbi.get_datasets_in_workspace(tenant["workspace_id"], tenant["profile_id"])
        
        return {
            "workspace": workspace,
            "reports": reports,
            "datasets": datasets
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ============ Profile Endpoints ============

@app.get("/api/profiles", response_model=list[ProfileResponse])
def list_profiles():
    """Get all profiles from the local database."""
    return db.get_all_profiles()


@app.get("/api/profiles/powerbi")
def list_powerbi_profiles():
    """Get all profiles directly from Power BI API."""
    try:
        profiles = pbi.get_profiles()
        return profiles
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ============ HTML Page Routes ============

@app.get("/")
def serve_index():
    """Serve the main page."""
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/index.html")
def serve_index_html():
    """Serve the main page (explicit path)."""
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/onboard.html")
def serve_onboard():
    """Serve the onboard page."""
    return FileResponse(FRONTEND_DIR / "onboard.html")


@app.get("/embed.html")
def serve_embed():
    """Serve the embed page."""
    return FileResponse(FRONTEND_DIR / "embed.html")


@app.get("/app.js")
def serve_app_js():
    """Serve the JavaScript file."""
    return FileResponse(FRONTEND_DIR / "app.js", media_type="application/javascript")


# ============ Run with Uvicorn ============

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
