"""Layanan Monitoring Cluster 3-Node CockroachDB, TLS Secure, Optimasi Index, dan Audit RBAC Live."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
import psycopg

from backend.auth_service import ROLE_DEFINITIONS
from etl.config import ConfigurationError, get_settings
from etl.db_init import ALL_OLTP_TABLES, get_oltp_connection


def get_cluster_status() -> dict[str, Any]:
    """Mengambil status real-time cluster 3-node CockroachDB, TLS, volume data, index STORING, Composite PK, dan roles."""
    cfg = get_settings()
    if not cfg.is_cockroach_configured:
        return {
            "connected": False,
            "tls_secure": cfg.is_tls_secure,
            "sslmode": cfg.cockroach_sslmode,
            "configured_hosts": cfg.effective_hosts,
            "message": "Konfigurasi CockroachDB di .env belum diisi.",
            "nodes": [],
            "live_nodes": 0,
            "total_nodes": 0,
            "meets_cluster_criteria": False,
            "oltp_row_counts": [],
            "total_oltp_rows": 0,
            "meets_1m_criteria": False,
            "storing_indexes": [],
            "composite_pks": [],
            "db_roles": [],
        }

    try:
        with get_oltp_connection(cfg) as conn:
            conn.execute("SET allow_unsafe_internals = true")
            nodes_raw = conn.execute(
                """
                SELECT node_id, address, sql_address, is_live, locality
                FROM crdb_internal.gossip_nodes
                ORDER BY node_id
                """
            ).fetchall()
            nodes = [
                {
                    "node_id": int(r[0]),
                    "address": r[1],
                    "sql_address": r[2],
                    "is_live": bool(r[3]),
                    "locality": r[4] or "-",
                }
                for r in nodes_raw
            ]
            live_nodes = sum(1 for n in nodes if n["is_live"])
            total_nodes = len(nodes)

            # Hitung jumlah baris OLTP per tabel aktif
            oltp_counts = []
            total_rows = 0
            for tbl in ALL_OLTP_TABLES:
                try:
                    cnt = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                except Exception:
                    cnt = 0
                oltp_counts.append({"table_name": tbl, "row_count": cnt})
                total_rows += cnt

            # Daftar Covering Index STORING
            storing_raw = conn.execute(
                """
                SELECT table_name, index_name, COUNT(*) AS total_cols
                FROM information_schema.statistics
                WHERE table_schema = 'public' AND index_name LIKE '%storing%'
                GROUP BY table_name, index_name
                ORDER BY table_name, index_name
                """
            ).fetchall()
            storing_indexes = [
                {"table_name": r[0], "index_name": r[1], "total_cols": int(r[2])}
                for r in storing_raw
            ]

            # Daftar Composite Primary Key (> 1 kolom PK)
            cpk_raw = conn.execute(
                """
                SELECT table_name, array_agg(column_name ORDER BY ordinal_position) AS pk_cols
                FROM information_schema.key_column_usage
                WHERE table_schema = 'public' AND constraint_name LIKE '%pkey'
                GROUP BY table_name
                HAVING COUNT(*) > 1
                ORDER BY table_name
                """
            ).fetchall()
            composite_pks = [
                {"table_name": r[0], "pk_columns": list(r[1])}
                for r in cpk_raw
            ]

            # Daftar Roles CockroachDB
            roles_raw = conn.execute("SHOW ROLES").fetchall()
            db_roles = [
                {
                    "username": r[0],
                    "options": list(r[1]) if r[1] else [],
                    "member_of": list(r[2]) if r[2] else [],
                }
                for r in roles_raw
                if r[0].startswith(("role_", "user_")) or r[0] == "root"
            ]

            # Sample EXPLAIN untuk membuktikan penggunaan index STORING & Composite PK
            explain_storing = [
                r[0]
                for r in conn.execute(
                    "EXPLAIN SELECT sku, kode_lokasi, qty FROM trx_inbound_detail WHERE is_deleted = false AND sku = 'SKU-0001' AND kode_lokasi = 'LOC-JKT-A01'"
                ).fetchall()
            ]
            explain_composite_pk = [
                r[0]
                for r in conn.execute(
                    "EXPLAIN SELECT id, sku, qty FROM trx_inbound_detail WHERE header_id = '00000000-0000-0000-0000-000000000000'"
                ).fetchall()
            ]

        return {
            "connected": True,
            "tls_secure": cfg.is_tls_secure,
            "sslmode": cfg.cockroach_sslmode,
            "configured_hosts": cfg.effective_hosts,
            "database": cfg.cockroach_database,
            "nodes": nodes,
            "live_nodes": live_nodes,
            "total_nodes": total_nodes,
            "meets_cluster_criteria": total_nodes >= 3 and live_nodes >= 2,
            "oltp_row_counts": oltp_counts,
            "total_oltp_rows": total_rows,
            "meets_1m_criteria": total_rows >= 1_000_000,
            "storing_indexes": storing_indexes,
            "composite_pks": composite_pks,
            "db_roles": db_roles,
            "explain_storing": explain_storing,
            "explain_composite_pk": explain_composite_pk,
        }
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        return {
            "connected": False,
            "tls_secure": cfg.is_tls_secure,
            "sslmode": cfg.cockroach_sslmode,
            "configured_hosts": cfg.effective_hosts,
            "message": str(exc),
            "nodes": [],
            "live_nodes": 0,
            "total_nodes": 0,
            "meets_cluster_criteria": False,
            "oltp_row_counts": [],
            "total_oltp_rows": 0,
            "meets_1m_criteria": False,
            "storing_indexes": [],
            "composite_pks": [],
            "db_roles": [],
        }


def verify_live_db_rbac() -> dict[str, Any]:
    """Menguji langsung hak akses GRANT/REVOKE keempat user role di CockroachDB (rollback agar tanpa efek samping)."""
    cfg = get_settings()
    if not cfg.is_cockroach_configured:
        raise HTTPException(status_code=503, detail="CockroachDB belum terkonfigurasi.")

    results = []
    for role_key, spec in ROLE_DEFINITIONS.items():
        db_user = spec["db_user"]
        db_pass = spec["demo_password"]
        entry: dict[str, Any] = {
            "role": role_key,
            "label": spec["label"],
            "db_role": spec["db_role"],
            "db_user": db_user,
            "connected": False,
            "checks": {},
        }
        try:
            with get_oltp_connection(cfg, db_user=db_user, db_password=db_pass) as conn:
                entry["connected"] = True

                def _probe(sql: str) -> str:
                    try:
                        conn.execute(sql)
                        conn.rollback()
                        return "DIIZINKAN"
                    except psycopg.errors.InsufficientPrivilege:
                        conn.rollback()
                        return "DITOLAK (permission denied)"
                    except Exception as err:
                        conn.rollback()
                        return f"ERROR: {err}"

                entry["checks"] = {
                    "select_master": _probe("SELECT 1 FROM master_warehouse LIMIT 1"),
                    "insert_master": _probe(
                        "INSERT INTO master_warehouse (kode_warehouse, nama_warehouse, kota, alamat) "
                        "VALUES ('WH-PROBE-RBAC', 'Probe', 'Probe', 'Probe')"
                    ),
                    "insert_transaksi": _probe(
                        "INSERT INTO trx_inbound_header (no_dokumen) VALUES ('INB-PROBE-RBAC')"
                    ),
                    "delete_transaksi": _probe(
                        "DELETE FROM trx_inbound_header WHERE no_dokumen = 'INB-PROBE-RBAC-NONE'"
                    ),
                    "insert_pemeriksaan": _probe(
                        "INSERT INTO trx_pemeriksaan (trx_type, header_id, hasil, hasil_otomatis, diperiksa_oleh) "
                        "VALUES ('inbound', '00000000-0000-0000-0000-000000000000', 'SESUAI', 'LOLOS', 'Probe')"
                    ),
                }
        except Exception as exc:
            entry["error"] = str(exc)
        results.append(entry)

    return {"tested_at_roles": len(results), "results": results}
