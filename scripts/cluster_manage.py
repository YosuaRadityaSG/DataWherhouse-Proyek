"""Manajer Cluster CockroachDB 3-Node Secure (TLS tanpa --insecure).

Mendukung setup otomatis CA, sertifikat node, sertifikat client (root + 4 role user),
menjalankan 3 node pada 1 mesin (port SQL 26257, 26258, 26259) atau lintas host,
uji failover (mematikan 1 node sehingga 2 node tetap aktif), dan update .env.

Penggunaan:
    python scripts/cluster_manage.py setup
    python scripts/cluster_manage.py status
    python scripts/cluster_manage.py stop --nodes 3
    python scripts/cluster_manage.py start --nodes 3
    python scripts/cluster_manage.py stop
    python scripts/cluster_manage.py write-env
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CLUSTER_DIR = PROJECT_ROOT / "cluster"

NODE_SPECS = {
    1: {"sql_port": 26257, "http_port": 8081},
    2: {"sql_port": 26258, "http_port": 8082},
    3: {"sql_port": 26259, "http_port": 8083},
}

ROLE_CLIENT_USERS = [
    "root",
    "user_admin",
    "user_operator",
    "user_checker",
    "user_analyst",
]


def _cockroach_bin() -> str:
    exe = shutil.which("cockroach")
    if not exe:
        raise RuntimeError(
            "Binary 'cockroach' tidak ditemukan di PATH. Pastikan CockroachDB sudah terpasang."
        )
    return exe


def _run(cmd: list[str], check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        check=check,
        text=True,
        capture_output=capture,
    )


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _detect_local_ips() -> list[str]:
    ips = {"127.0.0.1", "localhost"}
    try:
        hostname = socket.gethostname()
        ips.add(hostname)
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ips)


def create_certs(cluster_dir: Path, extra_hosts: list[str] | None = None, force: bool = False) -> None:
    """Membuat CA, sertifikat node, dan sertifikat client untuk root + seluruh user role."""
    crdb = _cockroach_bin()
    certs_dir = cluster_dir / "certs"
    safe_dir = cluster_dir / "my-safe-directory"
    ca_key = safe_dir / "ca.key"

    if force and certs_dir.exists():
        shutil.rmtree(certs_dir)
    if force and safe_dir.exists():
        shutil.rmtree(safe_dir)

    certs_dir.mkdir(parents=True, exist_ok=True)
    safe_dir.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(safe_dir, 0o700)

    if not (certs_dir / "ca.crt").exists():
        print("[1/3] Membuat sertifikat CA (Certificate Authority)...")
        _run([
            crdb, "cert", "create-ca",
            f"--certs-dir={certs_dir}",
            f"--ca-key={ca_key}",
        ])

    if not (certs_dir / "node.crt").exists():
        hosts = sorted(set(_detect_local_ips() + (extra_hosts or [])))
        print(f"[2/3] Membuat sertifikat Node untuk host: {', '.join(hosts)}...")
        _run([
            crdb, "cert", "create-node",
            *hosts,
            f"--certs-dir={certs_dir}",
            f"--ca-key={ca_key}",
        ])

    print("[3/3] Membuat sertifikat Client TLS untuk root dan seluruh user role...")
    for user in ROLE_CLIENT_USERS:
        cert_file = certs_dir / f"client.{user}.crt"
        key_file = certs_dir / f"client.{user}.key"
        if not cert_file.exists():
            _run([
                crdb, "cert", "create-client", user,
                f"--certs-dir={certs_dir}",
                f"--ca-key={ca_key}",
            ])
        if os.name != "nt" and key_file.exists():
            os.chmod(key_file, 0o600)


def _join_list(bind_host: str) -> str:
    return ",".join(f"{bind_host}:{spec['sql_port']}" for spec in NODE_SPECS.values())


def start_nodes(cluster_dir: Path, node_ids: list[int], bind_host: str = "127.0.0.1") -> None:
    """Menjalankan node CockroachDB terpilih dalam mode secure (TLS)."""
    crdb = _cockroach_bin()
    certs_dir = cluster_dir / "certs"
    if not (certs_dir / "node.crt").exists():
        raise RuntimeError(
            f"Sertifikat belum ada di {certs_dir}. Jalankan 'python scripts/cluster_manage.py setup' dulu."
        )

    join_str = _join_list(bind_host)
    logs_dir = cluster_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    for nid in node_ids:
        spec = NODE_SPECS[nid]
        port = spec["sql_port"]
        http_port = spec["http_port"]
        store_dir = cluster_dir / f"node{nid}"
        store_dir.mkdir(parents=True, exist_ok=True)
        pid_file = cluster_dir / f"node{nid}.pid"

        if _port_open(bind_host, port):
            print(f"  [Node {nid}] Sudah berjalan di {bind_host}:{port} (HTTP :{http_port})")
            continue

        log_path = logs_dir / f"node{nid}.log"
        cmd = [
            crdb, "start",
            f"--certs-dir={certs_dir}",
            f"--store={store_dir}",
            f"--listen-addr={bind_host}:{port}",
            f"--http-addr={bind_host}:{http_port}",
            f"--join={join_str}",
            "--cache=.10",
            "--max-sql-memory=.10",
            f"--pid-file={pid_file}",
            "--background",
        ]
        print(f"  [Node {nid}] Menyalakan node secure di {bind_host}:{port} (Admin UI https://{bind_host}:{http_port})...")
        with log_path.open("ab") as log_f:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=log_f,
                stderr=subprocess.STDOUT,
                check=False,
            )
        if proc.returncode != 0:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-1000:]
            raise RuntimeError(f"Gagal menyalakan Node {nid} (exit {proc.returncode}):\n{tail}")


def init_cluster(cluster_dir: Path, bind_host: str = "127.0.0.1") -> None:
    """Inisialisasi cluster 3 node (idempoten)."""
    crdb = _cockroach_bin()
    certs_dir = cluster_dir / "certs"
    # Tunggu port Node 1 terbuka
    for _ in range(30):
        if _port_open(bind_host, NODE_SPECS[1]["sql_port"]):
            break
        time.sleep(0.5)

    proc = _run(
        [
            crdb, "init",
            f"--certs-dir={certs_dir}",
            f"--host={bind_host}:{NODE_SPECS[1]['sql_port']}",
        ],
        check=False,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode == 0:
        print("Cluster CockroachDB 3-node berhasil diinisialisasi (TLS secure aktif).")
    elif "already been initialized" in out.lower():
        print("Cluster CockroachDB sudah terinisialisasi sebelumnya.")
    else:
        raise RuntimeError(f"Gagal init cluster:\n{out}")

    # Tunggu seluruh 3 node bergabung & live
    print("Menunggu seluruh 3 node aktif & sinkron...")
    for _ in range(40):
        st = get_status_output(cluster_dir, bind_host)
        if st and st.count("\ttrue\ttrue") >= 3 or (st and sum(1 for ln in st.splitlines()[1:] if "\ttrue" in ln) >= 3):
            break
        time.sleep(0.5)


def stop_nodes(cluster_dir: Path, node_ids: list[int], bind_host: str = "127.0.0.1") -> None:
    """Menghentikan node CockroachDB terpilih secara bersih."""
    for nid in node_ids:
        pid_file = cluster_dir / f"node{nid}.pid"
        pid: int | None = None
        if pid_file.exists():
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
            except ValueError:
                pid = None

        if pid is not None:
            try:
                os.kill(pid, signal.SIGTERM)
                print(f"  [Node {nid}] Mengirim SIGTERM ke PID {pid}...")
                for _ in range(30):
                    if not _port_open(bind_host, NODE_SPECS[nid]["sql_port"], timeout=0.2):
                        break
                    time.sleep(0.3)
                pid_file.unlink(missing_ok=True)
                print(f"  [Node {nid}] Berhenti.")
                continue
            except ProcessLookupError:
                pid_file.unlink(missing_ok=True)
            except OSError as exc:
                print(f"  [Node {nid}] Peringatan kill PID {pid}: {exc}")

        if not _port_open(bind_host, NODE_SPECS[nid]["sql_port"], timeout=0.2):
            print(f"  [Node {nid}] Sudah tidak aktif.")
        else:
            # Fallback drain via cockroach node drain
            crdb = _cockroach_bin()
            certs_dir = cluster_dir / "certs"
            _run(
                [
                    crdb, "node", "drain", str(nid),
                    f"--certs-dir={certs_dir}",
                    f"--host={bind_host}:{NODE_SPECS[nid]['sql_port']}",
                ],
                check=False,
            )
            print(f"  [Node {nid}] Drained.")


def get_status_output(cluster_dir: Path, bind_host: str = "127.0.0.1") -> str | None:
    """Mengambil output 'cockroach node status' melalui node pertama yang sedang hidup."""
    crdb = _cockroach_bin()
    certs_dir = cluster_dir / "certs"
    for nid, spec in NODE_SPECS.items():
        if _port_open(bind_host, spec["sql_port"], timeout=0.4):
            proc = _run(
                [
                    crdb, "node", "status",
                    f"--certs-dir={certs_dir}",
                    f"--host={bind_host}:{spec['sql_port']}",
                ],
                check=False,
            )
            if proc.returncode == 0:
                return proc.stdout
    return None


def write_env_file(cluster_dir: Path, bind_host: str = "127.0.0.1", database: str = "warehouse_oltp") -> Path:
    """Menulis file .env dengan konfigurasi 3-node secure cluster (TLS verify-full)."""
    env_path = PROJECT_ROOT / ".env"
    rel_certs = os.path.relpath(cluster_dir / "certs", PROJECT_ROOT).replace("\\", "/")
    hosts_str = ",".join(f"{bind_host}:{spec['sql_port']}" for spec in NODE_SPECS.values())

    content = f"""# Konfigurasi Lingkungan Proyek Data Warehouse Gudang (3-Node Secure Cluster)
# Dibuat oleh scripts/cluster_manage.py

# ==========================================================
# 1. SUMBER OLTP: CockroachDB 3-Node Secure Cluster (Tanpa --insecure)
# ==========================================================
COCKROACH_HOST={bind_host}
COCKROACH_PORT=26257
COCKROACH_HOSTS={hosts_str}
COCKROACH_USER=root
COCKROACH_PASSWORD=
COCKROACH_DATABASE={database}
COCKROACH_SSLMODE=verify-full
COCKROACH_SSLROOTCERT=./{rel_certs}/ca.crt
COCKROACH_SSLCERT=./{rel_certs}/client.root.crt
COCKROACH_SSLKEY=./{rel_certs}/client.root.key
COCKROACH_CERTS_DIR=./{rel_certs}

# ==========================================================
# 2. DATA LAKE & DATA WAREHOUSE: DuckDB (file terpisah)
# ==========================================================
DUCKDB_LAKE_PATH=./data/warehouse_lake.duckdb
DUCKDB_DW_PATH=./data/warehouse_dw.duckdb

# ==========================================================
# 3. APLIKASI BACKEND (FastAPI) & FRONTEND (React + Vite)
# ==========================================================
BACKEND_HOST=0.0.0.0
BACKEND_PORT=8000
CORS_ORIGINS=*
"""
    env_path.write_text(content, encoding="utf-8")
    return env_path


def _parse_nodes(nodes_arg: str | None) -> list[int]:
    if not nodes_arg:
        return [1, 2, 3]
    out = []
    for part in nodes_arg.split(","):
        n = int(part.strip())
        if n not in NODE_SPECS:
            raise ValueError(f"Node ID tidak valid: {n} (pilih 1, 2, atau 3)")
        out.append(n)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Manajer Cluster CockroachDB 3-Node Secure (TLS)")
    parser.add_argument(
        "action",
        choices=["setup", "start", "stop", "status", "write-env", "serve"],
        help="Aksi cluster yang dijalankan",
    )
    parser.add_argument("--dir", default=str(DEFAULT_CLUSTER_DIR), help="Direktori data & sertifikat cluster")
    parser.add_argument("--bind-host", default="127.0.0.1", help="IP bind host (default: 127.0.0.1)")
    parser.add_argument("--extra-hosts", default="", help="IP/hostname LAN tambahan untuk sertifikat node (pisahkan koma)")
    parser.add_argument("--nodes", default=None, help="Daftar node ID untuk start/stop, mis. '1,2' atau '3'")
    parser.add_argument("--force-certs", action="store_true", help="Buat ulang sertifikat TLS")
    parser.add_argument("--database", default="warehouse_oltp", help="Nama database OLTP (default: warehouse_oltp)")
    args = parser.parse_args()

    cluster_dir = Path(args.dir).resolve()
    extra = [h.strip() for h in args.extra_hosts.split(",") if h.strip()]

    if args.action == "setup":
        create_certs(cluster_dir, extra_hosts=extra, force=args.force_certs)
        start_nodes(cluster_dir, [1, 2, 3], bind_host=args.bind_host)
        init_cluster(cluster_dir, bind_host=args.bind_host)
        env_p = write_env_file(cluster_dir, bind_host=args.bind_host, database=args.database)
        print(f"File .env diperbarui: {env_p}")
        out = get_status_output(cluster_dir, bind_host=args.bind_host)
        if out:
            print("\n=== STATUS CLUSTER 3-NODE SECURE ===")
            print(out)
    elif args.action == "start":
        start_nodes(cluster_dir, _parse_nodes(args.nodes), bind_host=args.bind_host)
        time.sleep(1.0)
        out = get_status_output(cluster_dir, bind_host=args.bind_host)
        if out:
            print(out)
    elif args.action == "stop":
        stop_nodes(cluster_dir, _parse_nodes(args.nodes), bind_host=args.bind_host)
    elif args.action == "status":
        out = get_status_output(cluster_dir, bind_host=args.bind_host)
        if out:
            print(out)
        else:
            print("Tidak ada node CockroachDB cluster yang sedang aktif.", file=sys.stderr)
            sys.exit(1)
    elif args.action == "write-env":
        env_p = write_env_file(cluster_dir, bind_host=args.bind_host, database=args.database)
        print(f"File .env ditulis: {env_p}")
    elif args.action == "serve":
        if not (cluster_dir / "certs" / "node.crt").exists():
            create_certs(cluster_dir, extra_hosts=extra, force=args.force_certs)
        start_nodes(cluster_dir, _parse_nodes(args.nodes), bind_host=args.bind_host)
        init_cluster(cluster_dir, bind_host=args.bind_host)
        write_env_file(cluster_dir, bind_host=args.bind_host, database=args.database)
        out = get_status_output(cluster_dir, bind_host=args.bind_host)
        if out:
            print(out, flush=True)
        print("Cluster 3-node secure berjalan. Tekan Ctrl+C untuk menghentikan seluruh node.", flush=True)
        try:
            while True:
                time.sleep(5)
        except KeyboardInterrupt:
            stop_nodes(cluster_dir, _parse_nodes(args.nodes), bind_host=args.bind_host)


if __name__ == "__main__":
    main()
