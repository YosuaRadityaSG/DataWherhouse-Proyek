"""Aplikasi Utama Backend FastAPI untuk Proyek Data Warehouse Gudang."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from backend.auth_service import (
    ACTIVE_ROLE_CTX,
    _public_role_view,
    enforce_rbac,
    get_active_role_spec,
    list_roles,
    login_user,
)
from backend.cluster_service import get_cluster_status, verify_live_db_rbac
from backend.etl_service import get_dq_summary, get_etl_status, trigger_etl
from backend.oltp_service import (
    check_oltp_health,
    create_transaction,
    get_master_options,
    get_transaction_detail,
    init_oltp_tables_endpoint,
    list_transactions,
    run_master_change_simulation,
    run_spam_generator,
    soft_delete_transaction,
    update_transaction,
)
from backend.report_service import (
    export_fact_table_csv,
    export_report_csv,
    get_dw_overview,
    get_report_filters,
    list_fact_tables,
    query_fact_table,
    query_transaction_report,
)
from backend.warehouse_service import (
    create_contract,
    create_product,
    delete_contract,
    export_capacity_csv,
    export_contracts_csv,
    export_stock_items_csv,
    get_capacity_report,
    get_checks_overview,
    get_contract,
    get_stock_item_detail,
    get_transaction_check,
    list_contracts,
    list_products,
    list_stock_items,
    preview_check,
    submit_transaction_check,
    update_contract,
    update_product,
)
from backend.schemas import (
    CheckSubmitPayload,
    ContractPayload,
    LoginPayload,
    ProductPayload,
    SimulateChangesRequest,
    SpamRequest,
    TransactionPayload,
    TriggerETLRequest,
)
from etl.config import get_settings
from etl.db_init import init_dw_schema, init_lake_schema


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cfg = get_settings()
    init_lake_schema(cfg)
    init_dw_schema(cfg)
    yield


settings = get_settings()
app = FastAPI(
    title="API Data Warehouse Gudang (Warehouse DW)",
    description="REST API OLTP CRUD (CockroachDB), Kontrol ETL/DQ (DuckDB Lake), dan Report (DuckDB DW Star Schema).",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def rbac_middleware(request: Request, call_next):
    try:
        role_key = enforce_rbac(request)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    token = ACTIVE_ROLE_CTX.set(role_key)
    try:
        return await call_next(request)
    finally:
        ACTIVE_ROLE_CTX.reset(token)


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "OK",
        "oltp": check_oltp_health(),
        "tls_secure": cfg.is_tls_secure,
        "sslmode": cfg.cockroach_sslmode,
        "hosts_configured": cfg.effective_hosts,
        "active_role": _public_role_view(get_active_role_spec()),
        "duckdb_lake_path": str(cfg.duckdb_lake_path),
        "duckdb_dw_path": str(cfg.duckdb_dw_path),
    }


# =============================================================================
# ENDPOINT AUTENTIKASI RBAC & STATUS CLUSTER 3-NODE SECURE
# =============================================================================


@app.get("/api/auth/roles")
def api_auth_roles() -> dict[str, Any]:
    return list_roles()


@app.post("/api/auth/login")
def api_auth_login(payload: LoginPayload) -> dict[str, Any]:
    return login_user(payload.username, payload.password)


@app.get("/api/auth/me")
def api_auth_me() -> dict[str, Any]:
    return {"user": _public_role_view(get_active_role_spec())}


@app.get("/api/cluster/status")
def api_cluster_status() -> dict[str, Any]:
    return get_cluster_status()


@app.post("/api/cluster/verify-rbac")
def api_cluster_verify_rbac() -> dict[str, Any]:
    return verify_live_db_rbac()


# =============================================================================
# ENDPOINT OLTP (CockroachDB) - Master Options, CRUD 5 Transaksi, & Spam
# =============================================================================


@app.post("/api/oltp/init")
def api_init_oltp() -> dict[str, Any]:
    return init_oltp_tables_endpoint()


@app.get("/api/oltp/masters")
def api_oltp_masters() -> dict[str, Any]:
    return get_master_options()


@app.get("/api/transactions/{trx_type}")
def api_list_transactions(
    trx_type: str,
    search: str | None = Query(default=None),
    warehouse: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return list_transactions(trx_type=trx_type, search=search, warehouse=warehouse, limit=limit, offset=offset)


# =============================================================================
# ENDPOINT OPERASIONAL GUDANG (Produk, Stok per Item, Kapasitas, Kontrak, Pengecekan)
# =============================================================================


@app.get("/api/products")
def api_list_products(
    search: str | None = Query(default=None),
    kategori: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return list_products(search=search, kategori=kategori, limit=limit, offset=offset)


@app.post("/api/products", status_code=201)
def api_create_product(payload: ProductPayload) -> dict[str, Any]:
    return create_product(payload.model_dump())


@app.put("/api/products/{sku}")
def api_update_product(sku: str, payload: ProductPayload) -> dict[str, Any]:
    return update_product(sku, payload.model_dump())


@app.get("/api/stock/items/export.csv")
def api_stock_items_export_csv(
    search: str | None = Query(default=None),
    kode_warehouse: str | None = Query(default=None),
):
    csv_content = export_stock_items_csv(search=search, kode_warehouse=kode_warehouse)
    headers = {"Content-Disposition": 'attachment; filename="stok_per_item.csv"'}
    return StreamingResponse(iter([csv_content]), media_type="text/csv", headers=headers)


@app.get("/api/stock/items")
def api_stock_items(
    search: str | None = Query(default=None),
    kode_warehouse: str | None = Query(default=None),
) -> dict[str, Any]:
    return list_stock_items(search=search, kode_warehouse=kode_warehouse)


@app.get("/api/stock/items/{sku}")
def api_stock_item_detail(sku: str) -> dict[str, Any]:
    return get_stock_item_detail(sku)


@app.get("/api/capacity/export.csv")
def api_capacity_export_csv(kode_warehouse: str | None = Query(default=None)):
    csv_content = export_capacity_csv(kode_warehouse=kode_warehouse)
    headers = {"Content-Disposition": 'attachment; filename="kapasitas_gudang.csv"'}
    return StreamingResponse(iter([csv_content]), media_type="text/csv", headers=headers)


@app.get("/api/capacity")
def api_capacity(kode_warehouse: str | None = Query(default=None)) -> dict[str, Any]:
    return get_capacity_report(kode_warehouse=kode_warehouse)


@app.get("/api/contracts/export.csv")
def api_contracts_export_csv(
    search: str | None = Query(default=None),
    status: str | None = Query(default=None),
    kode_warehouse: str | None = Query(default=None),
):
    csv_content = export_contracts_csv(search=search, status=status, kode_warehouse=kode_warehouse)
    headers = {"Content-Disposition": 'attachment; filename="kontrak_penyimpanan.csv"'}
    return StreamingResponse(iter([csv_content]), media_type="text/csv", headers=headers)


@app.get("/api/contracts")
def api_list_contracts(
    search: str | None = Query(default=None),
    status: str | None = Query(default=None),
    kode_warehouse: str | None = Query(default=None),
) -> dict[str, Any]:
    return list_contracts(search=search, status=status, kode_warehouse=kode_warehouse)


@app.get("/api/contracts/{contract_id}")
def api_get_contract(contract_id: str) -> dict[str, Any]:
    return get_contract(contract_id)


@app.post("/api/contracts", status_code=201)
def api_create_contract(payload: ContractPayload) -> dict[str, Any]:
    return create_contract(payload.model_dump())


@app.put("/api/contracts/{contract_id}")
def api_update_contract(contract_id: str, payload: ContractPayload) -> dict[str, Any]:
    return update_contract(contract_id, payload.model_dump())


@app.delete("/api/contracts/{contract_id}")
def api_delete_contract(contract_id: str) -> dict[str, Any]:
    return delete_contract(contract_id)


@app.get("/api/checks")
def api_checks_overview(limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
    return get_checks_overview(limit=limit)


@app.post("/api/checks/preview/{trx_type}")
def api_check_preview(
    trx_type: str,
    payload: TransactionPayload,
    header_id: str | None = Query(default=None),
) -> dict[str, Any]:
    return preview_check(trx_type, payload.header, payload.details, header_id=header_id)


@app.get("/api/transactions/{trx_type}/{header_id}/check")
def api_get_transaction_check(trx_type: str, header_id: str) -> dict[str, Any]:
    return get_transaction_check(trx_type, header_id)


@app.post("/api/transactions/{trx_type}/{header_id}/check", status_code=201)
def api_submit_transaction_check(trx_type: str, header_id: str, payload: CheckSubmitPayload) -> dict[str, Any]:
    return submit_transaction_check(trx_type, header_id, payload.model_dump())


@app.get("/api/transactions/{trx_type}/{header_id}")
def api_get_transaction(trx_type: str, header_id: str) -> dict[str, Any]:
    return get_transaction_detail(trx_type=trx_type, header_id=header_id)


@app.post("/api/transactions/{trx_type}", status_code=201)
def api_create_transaction(trx_type: str, payload: TransactionPayload) -> dict[str, Any]:
    return create_transaction(trx_type=trx_type, header_data=payload.header, details_data=payload.details)


@app.put("/api/transactions/{trx_type}/{header_id}")
def api_update_transaction(trx_type: str, header_id: str, payload: TransactionPayload) -> dict[str, Any]:
    return update_transaction(
        trx_type=trx_type,
        header_id=header_id,
        header_data=payload.header,
        details_data=payload.details,
    )


@app.delete("/api/transactions/{trx_type}/{header_id}")
def api_delete_transaction(trx_type: str, header_id: str) -> dict[str, Any]:
    return soft_delete_transaction(trx_type=trx_type, header_id=header_id)


@app.post("/api/spam")
def api_spam_generator(req: SpamRequest | None = Body(default=None)) -> dict[str, Any]:
    body = req or SpamRequest()
    return run_spam_generator(
        trx_type=body.trx_type,
        count_per_trx=body.count_per_trx,
        dirty_ratio=body.dirty_ratio,
    )


@app.post("/api/simulate-changes")
def api_simulate_changes(req: SimulateChangesRequest | None = Body(default=None)) -> dict[str, Any]:
    body = req or SimulateChangesRequest()
    return run_master_change_simulation(
        new_trx_per_type=body.new_trx_per_type,
        dirty_ratio=body.dirty_ratio,
    )


# =============================================================================
# ENDPOINT KONTROL ETL & DATA QUALITY (DuckDB Lake + Rekonsiliasi)
# =============================================================================


@app.post("/api/etl/run")
def api_etl_run(req: TriggerETLRequest | None = Body(default=None)) -> dict[str, Any]:
    body = req or TriggerETLRequest()
    return trigger_etl(force_reprocess=body.force_reprocess)


@app.get("/api/etl/status")
def api_etl_status() -> dict[str, Any]:
    return get_etl_status()


@app.get("/api/dq/summary")
def api_dq_summary(
    source_table: str | None = Query(default=None),
    rule_code: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return get_dq_summary(source_table=source_table, rule_code=rule_code, limit=limit)


# =============================================================================
# ENDPOINT REPORT (MEMBACA HANYA DARI DUCKDB DATA WAREHOUSE)
# =============================================================================


@app.get("/api/reports/filters")
def api_report_filters() -> dict[str, Any]:
    return get_report_filters()


@app.get("/api/reports/overview")
def api_report_overview() -> dict[str, Any]:
    return get_dw_overview()


@app.get("/api/reports/facts")
def api_report_facts_list() -> dict[str, Any]:
    return list_fact_tables()


@app.get("/api/reports/facts/{fact_name}/export.csv")
def api_report_fact_export_csv(
    fact_name: str,
    search: str | None = Query(default=None),
):
    csv_content = export_fact_table_csv(fact_name=fact_name, search=search)
    headers = {
        "Content-Disposition": f'attachment; filename="{fact_name}.csv"',
    }
    return StreamingResponse(iter([csv_content]), media_type="text/csv", headers=headers)


@app.get("/api/reports/facts/{fact_name}")
def api_report_fact_detail(
    fact_name: str,
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return query_fact_table(fact_name=fact_name, search=search, limit=limit, offset=offset)


@app.get("/api/reports/{trx_type}")
def api_report_trx(
    trx_type: str,
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    kode_warehouse: str | None = Query(default=None),
    sku: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return query_transaction_report(
        trx_type=trx_type,
        start_date=start_date,
        end_date=end_date,
        kode_warehouse=kode_warehouse,
        sku=sku,
        status=status,
        search=search,
        limit=limit,
        offset=offset,
    )


@app.get("/api/reports/{trx_type}/export.csv")
def api_report_export_csv(
    trx_type: str,
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    kode_warehouse: str | None = Query(default=None),
    sku: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
):
    csv_content = export_report_csv(
        trx_type=trx_type,
        start_date=start_date,
        end_date=end_date,
        kode_warehouse=kode_warehouse,
        sku=sku,
        status=status,
        search=search,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="report_{trx_type}.csv"',
    }
    return StreamingResponse(iter([csv_content]), media_type="text/csv", headers=headers)
