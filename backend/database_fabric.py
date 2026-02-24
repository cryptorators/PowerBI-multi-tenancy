"""
Fabric SQL database for storing profiles and tenants.
Uses MSAL interactive browser auth to obtain an access token,
then injects it into pyodbc via SQL_COPT_SS_ACCESS_TOKEN.
"""
import os
import struct
import pyodbc
import msal
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

ODBC_CONNECTION_STRING = os.getenv("ODBC_CONNECTION_STRING")
TENANT_ID = os.getenv("TENANT_ID")

# Use the well-known Azure CLI public client ID for SQL interactive auth.
# This avoids needing to add Azure SQL Database permission to the pbiembedded app registration.
SQL_AUTH_CLIENT_ID = "04b07795-8ddb-461a-bbee-02f9e1bf7b46"

# SQL scope for Fabric / Azure SQL
SQL_SCOPE = "https://database.windows.net//.default"

# pyodbc attribute constant for token injection
SQL_COPT_SS_ACCESS_TOKEN = 1256

# Cache the MSAL public client app and token across calls
_msal_app = None
_cached_token = None


def _get_msal_app():
    global _msal_app
    if _msal_app is None:
        _msal_app = msal.PublicClientApplication(
            SQL_AUTH_CLIENT_ID,
            authority=f"https://login.microsoftonline.com/{TENANT_ID}"
        )
    return _msal_app


def _get_sql_token() -> str:
    """Obtain an Azure AD access token for SQL via browser-based interactive login."""
    global _cached_token

    # Return in-memory cached token if present
    if _cached_token:
        return _cached_token

    app = _get_msal_app()
    scopes = [SQL_SCOPE]

    # Try silent auth first (uses MSAL token cache on disk)
    accounts = app.get_accounts()
    result = None
    if accounts:
        result = app.acquire_token_silent(scopes, account=accounts[0])

    if not result:
        # Opens the default browser for interactive login
        print("Opening browser for SQL authentication...")
        result = app.acquire_token_interactive(scopes=scopes)

    if "access_token" not in result:
        raise Exception(f"Failed to acquire SQL token: {result.get('error_description', result)}")

    _cached_token = result["access_token"]
    return _cached_token


def _build_token_struct(token: str) -> bytes:
    """Pack the token into the binary struct that SQL_COPT_SS_ACCESS_TOKEN expects."""
    token_bytes = token.encode("utf-16-le")
    return struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)


def get_connection():
    """Get a database connection using a browser-obtained Azure AD token."""
    token = _get_sql_token()
    token_struct = _build_token_struct(token)
    return pyodbc.connect(ODBC_CONNECTION_STRING, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct})


def init_db():
    """Initialize database tables."""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Create profiles table
    cursor.execute("""
        IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='profiles' AND xtype='U')
        CREATE TABLE profiles (
            profile_name NVARCHAR(255) PRIMARY KEY,
            profile_id NVARCHAR(255) NOT NULL UNIQUE,
            exclusive BIT DEFAULT 1,
            created_at NVARCHAR(50) NOT NULL
        )
    """)
    
    # Create tenants table
    cursor.execute("""
        IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='tenants' AND xtype='U')
        CREATE TABLE tenants (
            tenant_name NVARCHAR(255) PRIMARY KEY,
            profile_name NVARCHAR(255) NOT NULL,
            workspace_id NVARCHAR(255),
            report_id NVARCHAR(255),
            dataset_id NVARCHAR(255),
            created_at NVARCHAR(50) NOT NULL,
            FOREIGN KEY (profile_name) REFERENCES profiles(profile_name)
        )
    """)
    
    conn.commit()
    conn.close()


# ============ Profile Operations ============

def create_profile(profile_name: str, profile_id: str, exclusive: bool = True) -> dict:
    """Store a new profile in the database."""
    conn = get_connection()
    cursor = conn.cursor()
    
    created_at = datetime.utcnow().isoformat()
    cursor.execute(
        "INSERT INTO profiles (profile_name, profile_id, exclusive, created_at) VALUES (?, ?, ?, ?)",
        (profile_name, profile_id, 1 if exclusive else 0, created_at)
    )
    
    conn.commit()
    conn.close()
    
    return {
        "profile_name": profile_name,
        "profile_id": profile_id,
        "exclusive": exclusive,
        "created_at": created_at
    }


def get_profile(profile_name: str) -> Optional[dict]:
    """Get a profile by name."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM profiles WHERE profile_name = ?", (profile_name,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return {
            "profile_name": row[0],
            "profile_id": row[1],
            "exclusive": bool(row[2]),
            "created_at": row[3]
        }
    return None


def get_profile_by_id(profile_id: str) -> Optional[dict]:
    """Get a profile by its Power BI profile ID."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM profiles WHERE profile_id = ?", (profile_id,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return {
            "profile_name": row[0],
            "profile_id": row[1],
            "exclusive": bool(row[2]),
            "created_at": row[3]
        }
    return None


def get_all_profiles() -> list:
    """Get all profiles from the database."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM profiles ORDER BY created_at DESC")
    rows = cursor.fetchall()
    conn.close()
    
    return [{
        "profile_name": row[0],
        "profile_id": row[1],
        "exclusive": bool(row[2]),
        "created_at": row[3]
    } for row in rows]


def delete_profile(profile_name: str) -> bool:
    """Delete a profile from the database."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("DELETE FROM profiles WHERE profile_name = ?", (profile_name,))
    deleted = cursor.rowcount > 0
    
    conn.commit()
    conn.close()
    
    return deleted


# ============ Tenant Operations ============

def create_tenant(
    tenant_name: str,
    profile_name: str,
    workspace_id: str = None,
    report_id: str = None,
    dataset_id: str = None
) -> dict:
    """Store a new tenant in the database."""
    conn = get_connection()
    cursor = conn.cursor()
    
    created_at = datetime.utcnow().isoformat()
    cursor.execute(
        """INSERT INTO tenants 
           (tenant_name, profile_name, workspace_id, report_id, dataset_id, created_at) 
           VALUES (?, ?, ?, ?, ?, ?)""",
        (tenant_name, profile_name, workspace_id, report_id, dataset_id, created_at)
    )
    
    conn.commit()
    conn.close()
    
    return {
        "tenant_name": tenant_name,
        "profile_name": profile_name,
        "workspace_id": workspace_id,
        "report_id": report_id,
        "dataset_id": dataset_id,
        "created_at": created_at
    }


def get_tenant(tenant_name: str) -> Optional[dict]:
    """Get a tenant by name."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT t.tenant_name, t.profile_name, t.workspace_id, t.report_id, t.dataset_id, t.created_at, p.profile_id 
        FROM tenants t 
        JOIN profiles p ON t.profile_name = p.profile_name 
        WHERE t.tenant_name = ?
    """, (tenant_name,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return {
            "tenant_name": row[0],
            "profile_name": row[1],
            "workspace_id": row[2],
            "report_id": row[3],
            "dataset_id": row[4],
            "created_at": row[5],
            "profile_id": row[6]
        }
    return None


def get_all_tenants() -> list:
    """Get all tenants with their profile info."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT t.tenant_name, t.profile_name, t.workspace_id, t.report_id, t.dataset_id, t.created_at, p.profile_id 
        FROM tenants t 
        JOIN profiles p ON t.profile_name = p.profile_name 
        ORDER BY t.created_at DESC
    """)
    rows = cursor.fetchall()
    conn.close()
    
    return [{
        "tenant_name": row[0],
        "profile_name": row[1],
        "workspace_id": row[2],
        "report_id": row[3],
        "dataset_id": row[4],
        "created_at": row[5],
        "profile_id": row[6]
    } for row in rows]


def update_tenant(tenant_name: str, workspace_id: str = None, report_id: str = None, dataset_id: str = None) -> bool:
    """Update tenant workspace/report/dataset IDs."""
    conn = get_connection()
    cursor = conn.cursor()
    
    updates = []
    params = []
    
    if workspace_id is not None:
        updates.append("workspace_id = ?")
        params.append(workspace_id)
    if report_id is not None:
        updates.append("report_id = ?")
        params.append(report_id)
    if dataset_id is not None:
        updates.append("dataset_id = ?")
        params.append(dataset_id)
    
    if not updates:
        return False
    
    params.append(tenant_name)
    cursor.execute(f"UPDATE tenants SET {', '.join(updates)} WHERE tenant_name = ?", params)
    updated = cursor.rowcount > 0
    
    conn.commit()
    conn.close()
    
    return updated


def delete_tenant(tenant_name: str) -> Optional[dict]:
    """Delete a tenant and return its info (for cleanup)."""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Get tenant info first
    cursor.execute("""
        SELECT t.tenant_name, t.profile_name, t.workspace_id, t.report_id, t.dataset_id, t.created_at, p.profile_id 
        FROM tenants t 
        JOIN profiles p ON t.profile_name = p.profile_name 
        WHERE t.tenant_name = ?
    """, (tenant_name,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        return None
    
    tenant_info = {
        "tenant_name": row[0],
        "profile_name": row[1],
        "workspace_id": row[2],
        "report_id": row[3],
        "dataset_id": row[4],
        "created_at": row[5],
        "profile_id": row[6]
    }
    
    # Delete tenant
    cursor.execute("DELETE FROM tenants WHERE tenant_name = ?", (tenant_name,))
    
    # Check if profile is exclusive and has no more tenants
    cursor.execute("""
        SELECT exclusive, 
               (SELECT COUNT(*) FROM tenants WHERE profile_name = ?) as tenant_count
        FROM profiles WHERE profile_name = ?
    """, (tenant_info["profile_name"], tenant_info["profile_name"]))
    
    profile_row = cursor.fetchone()
    if profile_row and profile_row[0] and profile_row[1] == 0:
        cursor.execute("DELETE FROM profiles WHERE profile_name = ?", (tenant_info["profile_name"],))
        tenant_info["profile_deleted"] = True
    else:
        tenant_info["profile_deleted"] = False
    
    conn.commit()
    conn.close()
    
    return tenant_info


# Initialize database on module load
try:
    init_db()
    print("Fabric SQL database initialized successfully")
except Exception as e:
    print(f"Warning: Could not initialize database: {e}")
    print("Database tables may need to be created manually or on first authenticated request")
