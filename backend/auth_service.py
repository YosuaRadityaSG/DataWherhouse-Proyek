"""Layanan Autentikasi & RBAC (Role-Based Access Control) untuk 4 Jenis User Gudang & DW.

Terintegrasi langsung dengan 4 role & user di CockroachDB (db/oltp/03_roles_and_grants.sql):
1. role_admin_gudang    (user_admin)    : Akses penuh OLTP, Master, Kontrak, Transaksi, ETL, & Report
2. role_operator_gudang (user_operator) : Baca master/stok/kapasitas, input & ubah transaksi (tanpa hapus/kontrak/master)
3. role_petugas_checker (user_checker)  : Baca master & transaksi, tulis hanya hasil pemeriksaan barang (trx_pemeriksaan)
4. role_etl_analyst     (user_analyst)  : Read-only OLTP untuk tarik ETL incremental, DQ Lake, & 5 Laporan BI DW
"""

from __future__ import annotations

import base64
from contextvars import ContextVar
import hashlib
import hmac
import json
import os
import time
from typing import Any

from fastapi import HTTPException, Request

_SECRET_KEY = os.getenv("APP_AUTH_SECRET", "warehouse-dw-rbac-secret-2026").encode("utf-8")

# Context variable aktif per-request FastAPI agar koneksi CockroachDB dapat memakai db_user role tsb
ACTIVE_ROLE_CTX: ContextVar[str | None] = ContextVar("ACTIVE_ROLE_CTX", default=None)

ROLE_DEFINITIONS: dict[str, dict[str, Any]] = {
    "admin_gudang": {
        "role": "admin_gudang",
        "label": "Admin Gudang / Manager",
        "db_role": "role_admin_gudang",
        "db_user": "user_admin",
        "demo_password": "AdminGudang#2026",
        "db_grants": "SELECT, INSERT, UPDATE, DELETE pada seluruh tabel OLTP + CREATE schema",
        "description": "Akses penuh untuk mengelola master produk, kontrak sewa, semua transaksi (termasuk hapus), pemeriksaan, ETL, simulasi, dan laporan DW.",
        "permissions": sorted([
            "read_operational",
            "write_products",
            "write_contracts",
            "read_transactions",
            "write_transactions",
            "delete_transactions",
            "write_checks",
            "run_etl",
            "run_spam",
            "read_reports",
            "read_cluster",
        ]),
    },
    "operator_gudang": {
        "role": "operator_gudang",
        "label": "Operator Transaksi Gudang",
        "db_role": "role_operator_gudang",
        "db_user": "user_operator",
        "demo_password": "OperatorGudang#2026",
        "db_grants": "SELECT master/kontrak/cek; SELECT, INSERT, UPDATE transaksi (tanpa DELETE fisik & tanpa ubah master/kontrak)",
        "description": "Mencatat dan memperbarui transaksi Inbound, Booking, dan Shipment serta memantau stok & kapasitas. Tidak dapat menghapus transaksi, mengubah master produk, atau mengelola kontrak.",
        "permissions": sorted([
            "read_operational",
            "read_transactions",
            "write_transactions",
            "read_reports",
            "read_cluster",
        ]),
    },
    "petugas_checker": {
        "role": "petugas_checker",
        "label": "Petugas Pemeriksa / QC",
        "db_role": "role_petugas_checker",
        "db_user": "user_checker",
        "demo_password": "CheckerGudang#2026",
        "db_grants": "SELECT master & transaksi; SELECT, INSERT, UPDATE hanya pada trx_pemeriksaan",
        "description": "Memeriksa dan memverifikasi fisik barang pada transaksi (trx_pemeriksaan). Tidak dapat membuat/mengedit transaksi, produk, maupun kontrak.",
        "permissions": sorted([
            "read_operational",
            "read_transactions",
            "write_checks",
            "read_reports",
            "read_cluster",
        ]),
    },
    "etl_analyst": {
        "role": "etl_analyst",
        "label": "Data Engineer / BI Analyst",
        "db_role": "role_etl_analyst",
        "db_user": "user_analyst",
        "demo_password": "AnalystDW#2026",
        "db_grants": "SELECT (Read-Only) pada seluruh tabel OLTP untuk ekstraksi ETL incremental & BI Reporting",
        "description": "Menjalankan pipeline ETL incremental dari OLTP ke Data Lake & DW serta menganalisis 5 Laporan BI dan Data Quality. Akses OLTP murni read-only.",
        "permissions": sorted([
            "read_operational",
            "read_transactions",
            "run_etl",
            "read_reports",
            "read_cluster",
        ]),
    },
}

USERNAME_TO_ROLE: dict[str, str] = {
    spec["db_user"]: role_key for role_key, spec in ROLE_DEFINITIONS.items()
}


def _sign_payload(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_SECRET_KEY, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_token(token: str) -> dict[str, Any]:
    parts = token.strip().split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=401, detail="Format token autentikasi tidak valid.")
    b64, sig = parts
    expected = hmac.new(_SECRET_KEY, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=401, detail="Signature token tidak valid.")
    pad = "=" * (-len(b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Payload token rusak.") from exc
    if payload.get("exp", 0) < int(time.time()):
        raise HTTPException(status_code=401, detail="Sesi login sudah kedaluwarsa. Silakan login ulang.")
    role_key = payload.get("role")
    if role_key not in ROLE_DEFINITIONS:
        raise HTTPException(status_code=401, detail=f"Role token tidak dikenal: {role_key}")
    return payload


def login_user(username: str, password: str) -> dict[str, Any]:
    uname = (username or "").strip().lower()
    role_key = USERNAME_TO_ROLE.get(uname) or (uname if uname in ROLE_DEFINITIONS else None)
    if not role_key:
        raise HTTPException(
            status_code=401,
            detail=f"User '{username}' tidak terdaftar. Gunakan user_admin, user_operator, user_checker, atau user_analyst.",
        )
    spec = ROLE_DEFINITIONS[role_key]
    if not hmac.compare_digest(password or "", spec["demo_password"]):
        raise HTTPException(status_code=401, detail="Password salah untuk user tersebut.")

    now = int(time.time())
    token = _sign_payload({"role": role_key, "db_user": spec["db_user"], "iat": now, "exp": now + 86400 * 7})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _public_role_view(spec),
    }


def _public_role_view(spec: dict[str, Any], include_demo_password: bool = False) -> dict[str, Any]:
    out = {
        "role": spec["role"],
        "label": spec["label"],
        "db_role": spec["db_role"],
        "db_user": spec["db_user"],
        "db_grants": spec["db_grants"],
        "description": spec["description"],
        "permissions": spec["permissions"],
    }
    if include_demo_password:
        out["demo_password"] = spec["demo_password"]
    return out


def list_roles() -> dict[str, Any]:
    return {
        "roles": [_public_role_view(spec, include_demo_password=True) for spec in ROLE_DEFINITIONS.values()],
    }


def resolve_request_role(request: Request) -> str | None:
    """Membaca role aktif dari Authorization Bearer token atau header X-User-Role.

    Mengembalikan None bila request tidak membawa header autentikasi (kompatibilitas default).
    """
    auth_hdr = request.headers.get("authorization", "").strip()
    if auth_hdr.lower().startswith("bearer "):
        payload = verify_token(auth_hdr[7:].strip())
        return payload["role"]

    role_hdr = request.headers.get("x-user-role", "").strip().lower()
    if role_hdr:
        mapped = USERNAME_TO_ROLE.get(role_hdr, role_hdr)
        if mapped not in ROLE_DEFINITIONS:
            raise HTTPException(status_code=403, detail=f"Role tidak valid: {role_hdr}")
        return mapped

    return None


def get_active_role_spec() -> dict[str, Any]:
    role_key = ACTIVE_ROLE_CTX.get() or "admin_gudang"
    return ROLE_DEFINITIONS[role_key]


def get_active_db_user() -> str | None:
    """Mengembalikan db_user CockroachDB untuk role aktif (None jika tanpa header auth)."""
    role_key = ACTIVE_ROLE_CTX.get()
    if not role_key:
        return None
    return ROLE_DEFINITIONS[role_key]["db_user"]


def required_permission_for_request(method: str, path: str) -> str | None:
    """Memetakan (HTTP method, path) ke permission RBAC yang diwajibkan."""
    m = method.upper()
    if m == "OPTIONS":
        return None
    if path in ("/api/health", "/api/auth/login", "/api/auth/roles", "/api/auth/me"):
        return None
    if path.startswith("/api/cluster"):
        return "read_cluster" if m == "GET" else "run_etl"
    if path.startswith("/api/reports"):
        return "read_reports"
    if path.startswith("/api/dq"):
        return "read_reports"
    if path == "/api/etl/status":
        return "read_reports"
    if path == "/api/etl/run":
        return "run_etl"
    if path in ("/api/spam", "/api/simulate-changes", "/api/oltp/init"):
        return "run_spam"
    if path.startswith("/api/products"):
        return "read_operational" if m == "GET" else "write_products"
    if path.startswith("/api/contracts"):
        return "read_operational" if m == "GET" else "write_contracts"
    if path.startswith("/api/checks"):
        return "read_operational" if m == "GET" else "write_checks"
    if path.startswith("/api/transactions/"):
        if path.endswith("/check"):
            return "read_transactions" if m == "GET" else "write_checks"
        if m == "GET":
            return "read_transactions"
        if m in ("POST", "PUT"):
            return "write_transactions"
        if m == "DELETE":
            return "delete_transactions"
    if path.startswith("/api/stock") or path.startswith("/api/capacity") or path.startswith("/api/oltp/masters"):
        return "read_operational"
    return None


def enforce_rbac(request: Request) -> str | None:
    """Memeriksa izin akses role aktif terhadap endpoint yang diminta."""
    role_key = resolve_request_role(request)
    if role_key is None:
        return None

    perm = required_permission_for_request(request.method, request.url.path)
    if perm is None:
        return role_key

    spec = ROLE_DEFINITIONS[role_key]
    if perm not in spec["permissions"]:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Akses ditolak untuk role '{spec['label']}' ({spec['db_role']} / {spec['db_user']}). "
                f"Endpoint {request.method} {request.url.path} memerlukan izin '{perm}'."
            ),
        )
    return role_key
