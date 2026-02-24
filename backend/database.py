"""
SQLite database for storing profiles and tenants.
"""
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent / "app_data.db"


def get_connection():
    """Get a database connection."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initialize database tables."""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Create profiles table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS profiles (
            profile_name TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL UNIQUE,
            exclusive INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        )
    """)
    
    # Create tenants table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tenants (
            tenant_name TEXT PRIMARY KEY,
            profile_name TEXT NOT NULL,
            workspace_id TEXT,
            report_id TEXT,
            dataset_id TEXT,
            created_at TEXT NOT NULL,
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
        return dict(row)
    return None


def get_profile_by_id(profile_id: str) -> Optional[dict]:
    """Get a profile by its Power BI profile ID."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM profiles WHERE profile_id = ?", (profile_id,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return dict(row)
    return None


def get_all_profiles() -> list:
    """Get all profiles from the database."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM profiles ORDER BY created_at DESC")
    rows = cursor.fetchall()
    conn.close()
    
    return [dict(row) for row in rows]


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
        SELECT t.*, p.profile_id 
        FROM tenants t 
        JOIN profiles p ON t.profile_name = p.profile_name 
        WHERE t.tenant_name = ?
    """, (tenant_name,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return dict(row)
    return None


def get_all_tenants() -> list:
    """Get all tenants with their profile info."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT t.*, p.profile_id 
        FROM tenants t 
        JOIN profiles p ON t.profile_name = p.profile_name 
        ORDER BY t.created_at DESC
    """)
    rows = cursor.fetchall()
    conn.close()
    
    return [dict(row) for row in rows]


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
        SELECT t.*, p.profile_id 
        FROM tenants t 
        JOIN profiles p ON t.profile_name = p.profile_name 
        WHERE t.tenant_name = ?
    """, (tenant_name,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        return None
    
    tenant_info = dict(row)
    
    # Delete tenant
    cursor.execute("DELETE FROM tenants WHERE tenant_name = ?", (tenant_name,))
    
    # If profile is exclusive, delete it too
    cursor.execute("""
        SELECT exclusive, 
               (SELECT COUNT(*) FROM tenants WHERE profile_name = ?) as tenant_count
        FROM profiles WHERE profile_name = ?
    """, (tenant_info["profile_name"], tenant_info["profile_name"]))
    
    profile_row = cursor.fetchone()
    if profile_row and profile_row["exclusive"] and profile_row["tenant_count"] == 0:
        cursor.execute("DELETE FROM profiles WHERE profile_name = ?", (tenant_info["profile_name"],))
        tenant_info["profile_deleted"] = True
    else:
        tenant_info["profile_deleted"] = False
    
    conn.commit()
    conn.close()
    
    return tenant_info


# Initialize database on module load
init_db()
