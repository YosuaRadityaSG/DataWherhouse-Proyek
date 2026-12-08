"""Skema Pydantic request/response untuk CRUD OLTP, Kontrol ETL, Spam Generator, dan Report DW."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class TransactionPayload(BaseModel):
    """Payload fleksibel header + detail untuk 5 jenis transaksi OLTP.

    Menggunakan dictionary agar kolom longgar TEXT/STRING untuk data kotor maupun bersih
    dapat dikirim langsung ke CockroachDB.
    """

    header: dict[str, Any]
    details: list[dict[str, Any]] = Field(..., min_length=1)


class SpamRequest(BaseModel):
    trx_type: Literal["all", "inbound", "booking", "shipment"] = "all"
    count_per_trx: int = Field(default=20, ge=1, le=500)
    dirty_ratio: float = Field(default=0.75, ge=0.0, le=1.0)


class SimulateChangesRequest(BaseModel):
    new_trx_per_type: int = Field(default=5, ge=1, le=100)
    dirty_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class TriggerETLRequest(BaseModel):
    force_reprocess: bool = False


class ProductPayload(BaseModel):
    """Tambah / ubah master produk (barang titipan)."""

    sku: str | None = Field(default=None, max_length=40)
    nama_produk: str = Field(..., min_length=2, max_length=120)
    kode_kategori: str = Field(..., min_length=1, max_length=40)
    satuan_standar: str = Field(default="PCS", min_length=1, max_length=20)
    berat_kg: float = Field(..., gt=0, le=100000)
    status_aktif: Literal["AKTIF", "NONAKTIF"] = "AKTIF"


class ContractPayload(BaseModel):
    """Kontrak jasa penyimpanan gudang (tarif bulanan + masa berlaku)."""

    no_kontrak: str | None = Field(default=None, max_length=40)
    kode_customer: str = Field(..., min_length=1)
    kode_warehouse: str = Field(..., min_length=1)
    tanggal_mulai: str = Field(..., description="YYYY-MM-DD")
    tanggal_selesai: str | None = Field(default=None, description="YYYY-MM-DD; boleh kosong jika durasi_bulan diisi")
    durasi_bulan: int | None = Field(default=None, ge=1, le=120)
    tarif_bulanan: float = Field(default=30_000_000, gt=0)
    kapasitas_unit: int = Field(default=0, ge=0)
    status_kontrak: Literal["AKTIF", "DIBATALKAN"] = "AKTIF"
    catatan: str | None = None


class CheckItemResult(BaseModel):
    line_no: int
    qty_diperiksa: str | None = None
    sesuai: bool = True
    catatan: str | None = None


class CheckSubmitPayload(BaseModel):
    """Hasil pengecekan barang oleh petugas untuk 1 transaksi."""

    hasil: Literal["SESUAI", "TIDAK_SESUAI"]
    diperiksa_oleh: str = Field(..., min_length=2, max_length=80)
    catatan: str | None = None
    items: list[CheckItemResult] = Field(default_factory=list)


class LoginPayload(BaseModel):
    """Kredensial login role pengguna (user_admin / user_operator / user_checker / user_analyst)."""

    username: str = Field(..., min_length=2, max_length=60)
    password: str = Field(..., min_length=2, max_length=120)
