#!/usr/bin/env python3
"""Local-network cashier app for Toko Aruna. Uses only Python's standard library."""

import argparse
import json
import logging
import socket
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import webbrowser


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "aruna.db"
MAX_BODY_SIZE = 64 * 1024


def connect_database(path=DATABASE):
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def database_connection(path=DATABASE):
    connection = connect_database(path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(path=DATABASE):
    with database_connection(path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL COLLATE NOCASE UNIQUE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                stock INTEGER NOT NULL CHECK (stock >= 0),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reservations (
                id TEXT PRIMARY KEY,
                order_id TEXT,
                product_id INTEGER NOT NULL,
                product_code TEXT NOT NULL,
                product_name TEXT NOT NULL,
                customer TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                status TEXT NOT NULL CHECK (status = 'TERKONFIRMASI'),
                created_at TEXT NOT NULL,
                FOREIGN KEY (product_id) REFERENCES products(id)
            );
            CREATE INDEX IF NOT EXISTS reservations_created_at_idx
                ON reservations(created_at DESC);
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                customer TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('TERKONFIRMASI', 'SEBAGIAN', 'DITOLAK')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                product_code TEXT NOT NULL DEFAULT '',
                product_name TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                available_stock INTEGER NOT NULL CHECK (available_stock >= 0),
                status TEXT NOT NULL CHECK (status IN ('TERKONFIRMASI', 'STOK_TIDAK_CUKUP', 'PRODUK_TIDAK_DITEMUKAN')),
                FOREIGN KEY (order_id) REFERENCES orders(id)
            );
            CREATE INDEX IF NOT EXISTS orders_created_at_idx ON orders(created_at DESC);
            CREATE INDEX IF NOT EXISTS order_items_order_id_idx ON order_items(order_id);
            """
        )
        reservation_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(reservations)")
        }
        if "order_id" not in reservation_columns:
            connection.execute("ALTER TABLE reservations ADD COLUMN order_id TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS reservations_order_id_idx ON reservations(order_id)"
        )
        count = connection.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count == 0:
            connection.execute(
                """INSERT INTO products (code, name, description, stock, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    "BRG-01",
                    "Biji Kopi Arabika Aruna 250g",
                    "Biji kopi pilihan dengan karakter rasa khas Aruna.",
                    5,
                    utc_now(),
                ),
            )


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_product(payload):
    if not isinstance(payload, dict):
        raise ValueError("Data produk tidak valid.")
    code = payload.get("code")
    name = payload.get("name")
    description = payload.get("description", "")
    stock = payload.get("stock")
    if not isinstance(code, str) or not code.strip() or len(code.strip()) > 24:
        raise ValueError("Kode produk wajib diisi (maksimal 24 karakter).")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        raise ValueError("Nama produk wajib diisi (maksimal 100 karakter).")
    if not isinstance(description, str) or len(description.strip()) > 240:
        raise ValueError("Deskripsi maksimal 240 karakter.")
    if type(stock) is not int or stock < 0:
        raise ValueError("Stok harus berupa bilangan bulat nol atau lebih.")
    return code.strip(), name.strip(), description.strip(), stock


def create_reservation(path, payload):
    if not isinstance(payload, dict):
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Data reservasi tidak valid."}
    product_id = payload.get("product_id")
    quantity = payload.get("quantity")
    customer = payload.get("customer")
    if type(product_id) is not int or product_id <= 0:
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Produk tidak valid."}
    if type(quantity) is not int or quantity <= 0:
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Jumlah harus bilangan bulat lebih dari 0."}
    if not isinstance(customer, str) or not customer.strip() or len(customer.strip()) > 80:
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Nama pelanggan wajib diisi (maksimal 80 karakter)."}

    connection = connect_database(path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        product = connection.execute(
            "SELECT id, code, name, stock FROM products WHERE id = ? AND active = 1",
            (product_id,),
        ).fetchone()
        if product is None:
            connection.rollback()
            return 404, {"code": "PRODUK_TIDAK_DITEMUKAN", "message": "Produk tidak ditemukan atau sudah dinonaktifkan."}
        if product["stock"] < quantity:
            connection.rollback()
            return 409, {
                "code": "STOK_TIDAK_CUKUP",
                "message": "Stok tidak mencukupi. Stok tidak berubah dan reservasi tidak dibuat.",
                "available": product["stock"],
            }

        reservation = {
            "id": "AR-" + uuid.uuid4().hex[:10].upper(),
            "product_id": product["id"],
            "product_code": product["code"],
            "product_name": product["name"],
            "customer": customer.strip(),
            "quantity": quantity,
            "status": "TERKONFIRMASI",
            "created_at": utc_now(),
        }
        connection.execute(
            "UPDATE products SET stock = stock - ? WHERE id = ?",
            (quantity, product["id"]),
        )
        connection.execute(
            """INSERT INTO reservations
               (id, product_id, product_code, product_name, customer, quantity, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                reservation["id"],
                reservation["product_id"],
                reservation["product_code"],
                reservation["product_name"],
                reservation["customer"],
                reservation["quantity"],
                reservation["status"],
                reservation["created_at"],
            ),
        )
        connection.commit()
        return 201, {"reservation": reservation, "stock": product["stock"] - quantity}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def create_order(path, payload):
    if not isinstance(payload, dict):
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Data pesanan tidak valid."}
    customer = payload.get("customer")
    items = payload.get("items")
    if not isinstance(customer, str) or not customer.strip() or len(customer.strip()) > 80:
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Nama pelanggan wajib diisi (maksimal 80 karakter)."}
    if not isinstance(items, list) or not items or len(items) > 50:
        return 400, {"code": "DATA_TIDAK_VALID", "message": "Pesanan harus berisi 1 sampai 50 menu."}

    product_ids = set()
    normalized_items = []
    for item in items:
        if not isinstance(item, dict):
            return 400, {"code": "DATA_TIDAK_VALID", "message": "Data menu pesanan tidak valid."}
        product_id = item.get("product_id")
        quantity = item.get("quantity")
        if type(product_id) is not int or product_id <= 0:
            return 400, {"code": "DATA_TIDAK_VALID", "message": "Menu pesanan tidak valid."}
        if product_id in product_ids:
            return 400, {"code": "DATA_TIDAK_VALID", "message": "Setiap menu hanya boleh muncul satu kali di keranjang."}
        if type(quantity) is not int or quantity <= 0:
            return 400, {"code": "DATA_TIDAK_VALID", "message": "Jumlah setiap menu harus bilangan bulat lebih dari 0."}
        product_ids.add(product_id)
        normalized_items.append({"product_id": product_id, "quantity": quantity})

    connection = connect_database(path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        rejected = []
        checked_items = []

        for item in normalized_items:
            product = connection.execute(
                "SELECT id, code, name, stock FROM products WHERE id = ? AND active = 1",
                (item["product_id"],),
            ).fetchone()
            if product is None:
                rejected_item = {
                    "product_id": item["product_id"],
                    "product_name": "Menu tidak tersedia",
                    "requested": item["quantity"],
                    "available": 0,
                    "reason": "PRODUK_TIDAK_DITEMUKAN",
                }
                rejected.append(rejected_item)
                continue
            if product["stock"] < item["quantity"]:
                rejected.append({
                    "product_id": product["id"],
                    "product_code": product["code"],
                    "product_name": product["name"],
                    "requested": item["quantity"],
                    "available": product["stock"],
                    "reason": "STOK_TIDAK_CUKUP",
                })
                continue
            checked_items.append({"item": item, "product": product})

        if rejected:
            connection.rollback()
            has_stock_shortage = any(item["reason"] == "STOK_TIDAK_CUKUP" for item in rejected)
            return 409, {
                "code": "STOK_TIDAK_CUKUP" if has_stock_shortage else "MENU_TIDAK_TERSEDIA",
                "message": "Pesanan belum dibuat. Periksa stok dan ubah jumlah atau hapus menu yang tidak tersedia.",
                "rejected": rejected,
            }

        order_id = "ORD-" + uuid.uuid4().hex[:10].upper()
        created_at = utc_now()
        connection.execute(
            "INSERT INTO orders (id, customer, status, created_at) VALUES (?, ?, ?, ?)",
            (order_id, customer.strip(), "TERKONFIRMASI", created_at),
        )
        accepted = []
        for checked in checked_items:
            item = checked["item"]
            product = checked["product"]
            reservation_id = "AR-" + uuid.uuid4().hex[:10].upper()
            reservation = {
                "id": reservation_id,
                "order_id": order_id,
                "product_id": product["id"],
                "product_code": product["code"],
                "product_name": product["name"],
                "customer": customer.strip(),
                "quantity": item["quantity"],
                "status": "TERKONFIRMASI",
                "created_at": created_at,
                "stock": product["stock"] - item["quantity"],
            }
            connection.execute(
                "UPDATE products SET stock = stock - ? WHERE id = ?",
                (item["quantity"], product["id"]),
            )
            connection.execute(
                """INSERT INTO reservations
                   (id, order_id, product_id, product_code, product_name, customer,
                    quantity, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    reservation["id"],
                    reservation["order_id"],
                    reservation["product_id"],
                    reservation["product_code"],
                    reservation["product_name"],
                    reservation["customer"],
                    reservation["quantity"],
                    reservation["status"],
                    reservation["created_at"],
                ),
            )
            connection.execute(
                """INSERT INTO order_items
                   (order_id, product_code, product_name, quantity, available_stock, status)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    order_id,
                    product["code"],
                    product["name"],
                    item["quantity"],
                    product["stock"],
                    "TERKONFIRMASI",
                ),
            )
            accepted.append(reservation)

        connection.commit()
        return 201, {
            "order_id": order_id,
            "customer": customer.strip(),
            "status": "TERKONFIRMASI",
            "items": accepted,
            "rejected": [],
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def product_to_dict(row):
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "description": row["description"],
        "stock": row["stock"],
        "created_at": row["created_at"],
    }


def reservation_to_dict(row):
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "product_code": row["product_code"],
        "product_name": row["product_name"],
        "customer": row["customer"],
        "quantity": row["quantity"],
        "status": row["status"],
        "created_at": row["created_at"],
        "order_id": row["order_id"],
    }


class CashierHandler(BaseHTTPRequestHandler):
    server_version = "ArunaCashier/1.0"

    def log_message(self, format_string, *args):
        logging.info("%s - %s", self.address_string(), format_string % args)

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError as error:
            raise ValueError("Ukuran data tidak valid.") from error
        if length < 0 or length > MAX_BODY_SIZE:
            raise ValueError("Ukuran data terlalu besar.")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Format data tidak valid.") from error

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/":
                return self.send_file(ROOT / "index.html", "text/html; charset=utf-8")
            if path == "/api/products":
                with database_connection(self.server.database_path) as connection:
                    rows = connection.execute(
                        "SELECT id, code, name, description, stock, created_at "
                        "FROM products WHERE active = 1 ORDER BY name COLLATE NOCASE"
                    ).fetchall()
                return self.send_json(200, {"products": [product_to_dict(row) for row in rows]})
            if path == "/api/reservations":
                with database_connection(self.server.database_path) as connection:
                    rows = connection.execute(
                        "SELECT id, product_id, product_code, product_name, customer, quantity, status, created_at, order_id "
                        "FROM reservations ORDER BY created_at DESC, rowid DESC LIMIT 200"
                    ).fetchall()
                return self.send_json(200, {"reservations": [reservation_to_dict(row) for row in rows]})
            if path == "/api/orders":
                with database_connection(self.server.database_path) as connection:
                    order_rows = connection.execute(
                        "SELECT id, customer, status, created_at FROM orders ORDER BY created_at DESC, rowid DESC LIMIT 200"
                    ).fetchall()
                    orders = []
                    for order in order_rows:
                        item_rows = connection.execute(
                            """SELECT product_code, product_name, quantity, available_stock, status
                               FROM order_items WHERE order_id = ? ORDER BY id""",
                            (order["id"],),
                        ).fetchall()
                        orders.append({
                            "id": order["id"],
                            "customer": order["customer"],
                            "status": order["status"],
                            "created_at": order["created_at"],
                            "items": [dict(row) for row in item_rows],
                        })
                    legacy_rows = connection.execute(
                        """SELECT id, customer, product_code, product_name, quantity, status, created_at
                           FROM reservations WHERE order_id IS NULL
                           ORDER BY created_at DESC, rowid DESC LIMIT 200"""
                    ).fetchall()
                orders.extend({
                    "id": row["id"],
                    "customer": row["customer"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "items": [{
                        "product_code": row["product_code"],
                        "product_name": row["product_name"],
                        "quantity": row["quantity"],
                        "available_stock": None,
                        "status": row["status"],
                    }],
                } for row in legacy_rows)
                orders.sort(key=lambda order: order["created_at"], reverse=True)
                return self.send_json(200, {"orders": orders[:200]})
            return self.send_json(404, {"code": "TIDAK_DITEMUKAN", "message": "Halaman tidak ditemukan."})
        except sqlite3.Error:
            logging.exception("Database read failed")
            return self.send_json(500, {"code": "KESALAHAN_SERVER", "message": "Data gagal dibaca dari database."})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            payload = self.read_json()
            if path == "/api/reservations":
                status, result = create_reservation(self.server.database_path, payload)
                return self.send_json(status, result)
            if path == "/api/orders":
                status, result = create_order(self.server.database_path, payload)
                return self.send_json(status, result)
            if path == "/api/products":
                code, name, description, stock = validate_product(payload)
                with database_connection(self.server.database_path) as connection:
                    cursor = connection.execute(
                        """INSERT INTO products (code, name, description, stock, created_at)
                           VALUES (?, ?, ?, ?, ?)""",
                        (code, name, description, stock, utc_now()),
                    )
                    row = connection.execute(
                        "SELECT id, code, name, description, stock, created_at FROM products WHERE id = ?",
                        (cursor.lastrowid,),
                    ).fetchone()
                return self.send_json(201, {"product": product_to_dict(row)})
            return self.send_json(404, {"code": "TIDAK_DITEMUKAN", "message": "Alamat tidak ditemukan."})
        except ValueError as error:
            return self.send_json(400, {"code": "DATA_TIDAK_VALID", "message": str(error)})
        except sqlite3.IntegrityError as error:
            if "products.code" in str(error):
                return self.send_json(409, {"code": "KODE_SUDAH_DIGUNAKAN", "message": "Kode produk tersebut sudah digunakan."})
            logging.exception("Database constraint failed")
            return self.send_json(409, {"code": "DATA_BENTROK", "message": "Data bertentangan dengan catatan yang sudah ada."})
        except sqlite3.Error:
            logging.exception("Database write failed")
            return self.send_json(500, {"code": "KESALAHAN_SERVER", "message": "Data gagal disimpan ke database."})

    def do_PUT(self):
        path = urlparse(self.path).path
        product_id = self.product_id_from_path(path)
        if product_id is None:
            return self.send_json(404, {"code": "TIDAK_DITEMUKAN", "message": "Produk tidak ditemukan."})
        try:
            code, name, description, stock = validate_product(self.read_json())
            with database_connection(self.server.database_path) as connection:
                cursor = connection.execute(
                    """UPDATE products SET code = ?, name = ?, description = ?, stock = ?
                       WHERE id = ? AND active = 1""",
                    (code, name, description, stock, product_id),
                )
                if cursor.rowcount == 0:
                    return self.send_json(404, {"code": "PRODUK_TIDAK_DITEMUKAN", "message": "Produk tidak ditemukan atau sudah dinonaktifkan."})
                row = connection.execute(
                    "SELECT id, code, name, description, stock, created_at FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone()
            return self.send_json(200, {"product": product_to_dict(row)})
        except ValueError as error:
            return self.send_json(400, {"code": "DATA_TIDAK_VALID", "message": str(error)})
        except sqlite3.IntegrityError as error:
            if "products.code" in str(error):
                return self.send_json(409, {"code": "KODE_SUDAH_DIGUNAKAN", "message": "Kode produk tersebut sudah digunakan."})
            logging.exception("Database constraint failed")
            return self.send_json(409, {"code": "DATA_BENTROK", "message": "Perubahan produk tidak dapat disimpan."})
        except sqlite3.Error:
            logging.exception("Database update failed")
            return self.send_json(500, {"code": "KESALAHAN_SERVER", "message": "Perubahan produk gagal disimpan."})

    def do_DELETE(self):
        product_id = self.product_id_from_path(urlparse(self.path).path)
        if product_id is None:
            return self.send_json(404, {"code": "TIDAK_DITEMUKAN", "message": "Produk tidak ditemukan."})
        try:
            with database_connection(self.server.database_path) as connection:
                cursor = connection.execute(
                    "UPDATE products SET active = 0 WHERE id = ? AND active = 1",
                    (product_id,),
                )
            if cursor.rowcount == 0:
                return self.send_json(404, {"code": "PRODUK_TIDAK_DITEMUKAN", "message": "Produk tidak ditemukan atau sudah dinonaktifkan."})
            return self.send_json(200, {"message": "Produk dinonaktifkan."})
        except sqlite3.Error:
            logging.exception("Database update failed")
            return self.send_json(500, {"code": "KESALAHAN_SERVER", "message": "Produk gagal dinonaktifkan."})

    @staticmethod
    def product_id_from_path(path):
        prefix = "/api/products/"
        if not path.startswith(prefix):
            return None
        value = path[len(prefix):]
        if not value.isdecimal():
            return None
        return int(value)

    def send_file(self, path, content_type):
        try:
            body = path.read_bytes()
        except OSError:
            logging.exception("Static file read failed")
            return self.send_json(500, {"code": "KESALAHAN_SERVER", "message": "File aplikasi gagal dibaca."})
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


class CashierServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def discover_lan_addresses():
    addresses = set()
    try:
        for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = result[4][0]
            if not address.startswith("127.") and not address.startswith("169.254."):
                addresses.add(address)
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 80))
            address = probe.getsockname()[0]
            if not address.startswith("127.") and not address.startswith("169.254."):
                addresses.add(address)
        finally:
            probe.close()
    except OSError:
        pass
    return sorted(addresses)


def main():
    parser = argparse.ArgumentParser(description="Jalankan server kasir Aruna di jaringan toko.")
    parser.add_argument("--host", default="0.0.0.0", help="Alamat untuk diikat (default: semua adapter jaringan).")
    parser.add_argument("--port", type=int, default=8765, help="Port HTTP (default: 8765).")
    parser.add_argument("--database", default=str(DATABASE), help="Lokasi file SQLite.")
    parser.add_argument("--open-browser", action="store_true", help="Buka aplikasi pada browser komputer server.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port harus antara 1 dan 65535.")

    database_path = Path(args.database).expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    initialize_database(database_path)

    try:
        server = CashierServer((args.host, args.port), CashierHandler)
    except OSError as error:
        parser.error("Tidak dapat membuka port %s: %s" % (args.port, error))
    server.database_path = database_path

    print("Kasir Aruna aktif. Database: %s" % database_path, flush=True)
    print("Di komputer ini: http://127.0.0.1:%s" % args.port, flush=True)
    addresses = discover_lan_addresses()
    for address in addresses:
        print("Di perangkat lain pada Wi-Fi/LAN toko: http://%s:%s" % (address, args.port), flush=True)
    if not addresses:
        print("Alamat LAN tidak terdeteksi; gunakan alamat IP komputer ini dan port %s." % args.port, flush=True)
    print("Jaga server hanya pada jaringan toko yang dipercaya. Tekan Ctrl+C untuk berhenti.", flush=True)
    if args.open_browser:
        webbrowser.open("http://127.0.0.1:%s" % args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main()
