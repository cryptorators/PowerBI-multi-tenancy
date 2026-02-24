"""
Power BI REST API service using service principal profiles.
"""
import os
import httpx
from msal import ConfidentialClientApplication
from dotenv import load_dotenv
from typing import Optional

load_dotenv()

# Configuration
TENANT_ID = os.getenv("TENANT_ID")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
SERVICE_PRINCIPAL_OBJECT_ID = os.getenv("SERVICE_PRINCIPAL_OBJECT_ID")
ADMIN_USER = os.getenv("ADMIN_USER", "")
CAPACITY_ID = os.getenv("CAPACITY_ID", "")

# Power BI API endpoints
POWER_BI_API_URL = "https://api.powerbi.com/v1.0/myorg"
AUTHORITY_URL = f"https://login.microsoftonline.com/{TENANT_ID}"
SCOPE = ["https://analysis.windows.net/powerbi/api/.default"]

# MSAL client (singleton)
_msal_app = None


def _get_msal_app():
    """Get or create MSAL confidential client application."""
    global _msal_app
    if _msal_app is None:
        _msal_app = ConfidentialClientApplication(
            CLIENT_ID,
            authority=AUTHORITY_URL,
            client_credential=CLIENT_SECRET
        )
    return _msal_app


def get_access_token() -> str:
    """
    Acquire access token using client credentials flow.
    Returns the access token string.
    """
    app = _get_msal_app()
    result = app.acquire_token_for_client(scopes=SCOPE)
    
    if "access_token" in result:
        return result["access_token"]
    else:
        error = result.get("error_description", result.get("error", "Unknown error"))
        raise Exception(f"Failed to acquire token: {error}")


def _get_headers(profile_id: Optional[str] = None) -> dict:
    """
    Get headers for Power BI API calls.
    If profile_id is provided, includes X-PowerBI-Profile-Id header.
    """
    token = get_access_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    
    if profile_id:
        headers["X-PowerBI-Profile-Id"] = profile_id
    
    return headers


# ============ Profile Operations ============

def create_profile(display_name: str) -> dict:
    """
    Create a new service principal profile.
    
    POST https://api.powerbi.com/v1.0/myorg/profiles
    Body: {"displayName": "..."}
    
    Returns: {"id": "...", "displayName": "..."}
    """
    headers = _get_headers()  # No profile_id - runs as service principal
    
    response = httpx.post(
        f"{POWER_BI_API_URL}/profiles",
        headers=headers,
        json={"displayName": display_name},
        timeout=30.0
    )
    
    if response.status_code in [200, 201]:
        return response.json()
    else:
        raise Exception(f"Failed to create profile: {response.status_code} - {response.text}")


def get_profiles() -> list:
    """
    Get all service principal profiles.
    
    GET https://api.powerbi.com/v1.0/myorg/profiles
    
    Returns: {"value": [{"id": "...", "displayName": "..."}, ...]}
    """
    headers = _get_headers()  # No profile_id - runs as service principal
    
    response = httpx.get(
        f"{POWER_BI_API_URL}/profiles",
        headers=headers,
        timeout=30.0
    )
    
    if response.status_code == 200:
        return response.json().get("value", [])
    else:
        raise Exception(f"Failed to get profiles: {response.status_code} - {response.text}")


def delete_profile(profile_id: str) -> bool:
    """
    Delete a service principal profile.
    
    DELETE https://api.powerbi.com/v1.0/myorg/profiles/{profileId}
    """
    headers = _get_headers()  # No profile_id - runs as service principal
    
    response = httpx.delete(
        f"{POWER_BI_API_URL}/profiles/{profile_id}",
        headers=headers,
        timeout=30.0
    )
    
    return response.status_code == 200


# ============ Workspace Operations ============

def create_workspace(name: str, profile_id: str) -> dict:
    """
    Create a new workspace as a service principal profile.
    The profile will be Admin of the workspace.
    
    POST https://api.powerbi.com/v1.0/myorg/groups
    Headers: X-PowerBI-Profile-Id: {profileId}
    Body: {"name": "..."}
    """
    headers = _get_headers(profile_id)  # Execute as profile
    
    print(f"=== CREATE WORKSPACE DEBUG ===")
    print(f"Workspace name: {name}")
    print(f"Profile ID: {profile_id}")
    print(f"X-PowerBI-Profile-Id header: {headers.get('X-PowerBI-Profile-Id')}")
    
    response = httpx.post(
        f"{POWER_BI_API_URL}/groups?workspaceV2=true",
        headers=headers,
        json={"name": name},
        timeout=30.0
    )
    
    print(f"Response Status: {response.status_code}")
    print(f"Response Headers: {dict(response.headers)}")
    print(f"Response Body: {response.text}")
    print(f"=== END DEBUG ===")
    
    if response.status_code in [200, 201]:
        workspace = response.json()
        workspace_id = workspace["id"]
        
        # Optionally add admin user for visibility
        if ADMIN_USER:
            try:
                add_workspace_user(workspace_id, ADMIN_USER, "Admin", profile_id)
            except Exception:
                pass  # Non-critical, continue
        
        # Optionally assign to capacity
        if CAPACITY_ID:
            try:
                assign_to_capacity(workspace_id, CAPACITY_ID, profile_id)
            except Exception:
                pass  # Non-critical, continue
        
        return workspace
    else:
        raise Exception(f"Failed to create workspace: {response.status_code} - {response.text}")


def get_workspace(workspace_id: str, profile_id: str) -> dict:
    """
    Get workspace details.
    
    GET https://api.powerbi.com/v1.0/myorg/groups/{groupId}
    """
    headers = _get_headers(profile_id)
    
    response = httpx.get(
        f"{POWER_BI_API_URL}/groups/{workspace_id}",
        headers=headers,
        timeout=30.0
    )
    
    if response.status_code == 200:
        return response.json()
    else:
        raise Exception(f"Failed to get workspace: {response.status_code} - {response.text}")


def delete_workspace(workspace_id: str, profile_id: str) -> bool:
    """
    Delete a workspace.
    
    DELETE https://api.powerbi.com/v1.0/myorg/groups/{groupId}
    """
    headers = _get_headers(profile_id)
    
    response = httpx.delete(
        f"{POWER_BI_API_URL}/groups/{workspace_id}",
        headers=headers,
        timeout=30.0
    )
    
    return response.status_code == 200


def add_workspace_user(workspace_id: str, email: str, role: str, profile_id: str) -> bool:
    """
    Add a user to a workspace.
    
    POST https://api.powerbi.com/v1.0/myorg/groups/{groupId}/users
    """
    headers = _get_headers(profile_id)
    
    response = httpx.post(
        f"{POWER_BI_API_URL}/groups/{workspace_id}/users",
        headers=headers,
        json={
            "emailAddress": email,
            "groupUserAccessRight": role
        },
        timeout=30.0
    )
    
    return response.status_code == 200


def assign_to_capacity(workspace_id: str, capacity_id: str, profile_id: str) -> bool:
    """
    Assign workspace to a premium capacity.
    
    POST https://api.powerbi.com/v1.0/myorg/groups/{groupId}/AssignToCapacity
    """
    headers = _get_headers(profile_id)
    
    response = httpx.post(
        f"{POWER_BI_API_URL}/groups/{workspace_id}/AssignToCapacity",
        headers=headers,
        json={"capacityId": capacity_id},
        timeout=30.0
    )
    
    return response.status_code == 200


# ============ Report/Dataset Operations ============

def get_reports_in_workspace(workspace_id: str, profile_id: str) -> list:
    """
    Get all reports in a workspace.
    
    GET https://api.powerbi.com/v1.0/myorg/groups/{groupId}/reports
    """
    headers = _get_headers(profile_id)
    
    response = httpx.get(
        f"{POWER_BI_API_URL}/groups/{workspace_id}/reports",
        headers=headers,
        timeout=30.0
    )
    
    if response.status_code == 200:
        return response.json().get("value", [])
    else:
        raise Exception(f"Failed to get reports: {response.status_code} - {response.text}")


def get_datasets_in_workspace(workspace_id: str, profile_id: str) -> list:
    """
    Get all datasets in a workspace.
    
    GET https://api.powerbi.com/v1.0/myorg/groups/{groupId}/datasets
    """
    headers = _get_headers(profile_id)
    
    response = httpx.get(
        f"{POWER_BI_API_URL}/groups/{workspace_id}/datasets",
        headers=headers,
        timeout=30.0
    )
    
    if response.status_code == 200:
        return response.json().get("value", [])
    else:
        raise Exception(f"Failed to get datasets: {response.status_code} - {response.text}")


def import_pbix(workspace_id: str, pbix_path: str, display_name: str, profile_id: str) -> dict:
    """
    Import a PBIX file into a workspace.
    
    POST https://api.powerbi.com/v1.0/myorg/groups/{groupId}/imports?datasetDisplayName={name}
    """
    headers = _get_headers(profile_id)
    # Remove Content-Type for multipart
    del headers["Content-Type"]
    
    with open(pbix_path, "rb") as f:
        files = {"file": (display_name + ".pbix", f, "application/octet-stream")}
        
        response = httpx.post(
            f"{POWER_BI_API_URL}/groups/{workspace_id}/imports?datasetDisplayName={display_name}&nameConflict=CreateOrOverwrite",
            headers=headers,
            files=files,
            timeout=120.0
        )
    
    if response.status_code in [200, 202]:
        return response.json()
    else:
        raise Exception(f"Failed to import PBIX: {response.status_code} - {response.text}")


# ============ Embed Token Operations ============

def generate_embed_token(workspace_id: str, report_id: str, dataset_id: str, profile_id: str) -> dict:
    """
    Generate an embed token for a report.

    For Fabric F-SKU capacity, the global GenerateToken endpoint must be used
    with targetWorkspaces included so Power BI can locate the entities.
    POST https://api.powerbi.com/v1.0/myorg/GenerateToken
    Headers: X-PowerBI-Profile-Id: {profileId}
    """
    headers = _get_headers(profile_id)

    body = {
        "datasets": [{"id": dataset_id}],
        "reports": [{"id": report_id}],
        "targetWorkspaces": [{"id": workspace_id}]
    }

    response = httpx.post(
        f"{POWER_BI_API_URL}/GenerateToken",
        headers=headers,
        json=body,
        timeout=30.0
    )

    if response.status_code == 200:
        return response.json()
    else:
        raise Exception(f"Failed to generate embed token: {response.status_code} - {response.text}")


def get_report_embed_url(workspace_id: str, report_id: str, profile_id: str) -> str:
    """
    Get the embed URL for a report.
    
    GET https://api.powerbi.com/v1.0/myorg/groups/{groupId}/reports/{reportId}
    """
    headers = _get_headers(profile_id)
    
    response = httpx.get(
        f"{POWER_BI_API_URL}/groups/{workspace_id}/reports/{report_id}",
        headers=headers,
        timeout=30.0
    )
    
    if response.status_code == 200:
        return response.json().get("embedUrl", "")
    else:
        raise Exception(f"Failed to get report: {response.status_code} - {response.text}")
