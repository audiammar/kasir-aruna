import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import CashierHandler, CashierServer, initialize_database


class CashierServerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_directory.name) / "test-aruna.db"
        initialize_database(database_path)
        self.httpd = CashierServer(("127.0.0.1", 0), CashierHandler)
        self.httpd.database_path = database_path
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = "http://127.0.0.1:%s" % self.httpd.server_port

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temporary_directory.cleanup()

    def request(self, method, path, payload=None):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={"Content-Type": "application/json"} if body is not None else {},
        )
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        return response.code, json.loads(response.read().decode("utf-8"))

    def first_product_id(self):
        status, response = self.request("GET", "/api/products")
        self.assertEqual(status, 200)
        self.assertEqual(len(response["products"]), 1)
        return response["products"][0]["id"]

    def test_insufficient_stock_does_not_change_stock_or_create_reservation(self):
        product_id = self.first_product_id()
        status, response = self.request(
            "POST",
            "/api/reservations",
            {"product_id": product_id, "quantity": 8, "customer": "Pelanggan Uji"},
        )

        self.assertEqual(status, 409)
        self.assertEqual(response["code"], "STOK_TIDAK_CUKUP")
        self.assertEqual(response["available"], 5)
        _, products = self.request("GET", "/api/products")
        _, reservations = self.request("GET", "/api/reservations")
        self.assertEqual(products["products"][0]["stock"], 5)
        self.assertEqual(reservations["reservations"], [])

    def test_valid_reservation_reduces_stock_and_is_listed(self):
        product_id = self.first_product_id()
        status, response = self.request(
            "POST",
            "/api/reservations",
            {"product_id": product_id, "quantity": 2, "customer": "Pelanggan Uji"},
        )

        self.assertEqual(status, 201)
        self.assertEqual(response["reservation"]["status"], "TERKONFIRMASI")
        self.assertEqual(response["stock"], 3)
        _, products = self.request("GET", "/api/products")
        _, reservations = self.request("GET", "/api/reservations")
        self.assertEqual(products["products"][0]["stock"], 3)
        self.assertEqual(len(reservations["reservations"]), 1)

    def test_parallel_reservations_cannot_sell_more_than_available_stock(self):
        product_id = self.first_product_id()

        def reserve(number):
            return self.request(
                "POST",
                "/api/reservations",
                {"product_id": product_id, "quantity": 2, "customer": "Pelanggan %s" % number},
            )[0]

        with ThreadPoolExecutor(max_workers=5) as executor:
            statuses = list(executor.map(reserve, range(5)))

        self.assertEqual(statuses.count(201), 2)
        self.assertEqual(statuses.count(409), 3)
        _, products = self.request("GET", "/api/products")
        _, reservations = self.request("GET", "/api/reservations")
        self.assertEqual(products["products"][0]["stock"], 1)
        self.assertEqual(len(reservations["reservations"]), 2)

    def test_multi_menu_order_is_rejected_if_any_menu_lacks_stock(self):
        coffee_id = self.first_product_id()
        _, created = self.request(
            "POST",
            "/api/products",
            {"code": "DRK-01", "name": "Es Kopi Susu", "description": "", "stock": 1},
        )

        status, response = self.request(
            "POST",
            "/api/orders",
            {
                "customer": "Pelanggan Uji",
                "items": [
                    {"product_id": coffee_id, "quantity": 2},
                    {"product_id": created["product"]["id"], "quantity": 3},
                ],
            },
        )

        self.assertEqual(status, 409)
        self.assertEqual(response["code"], "STOK_TIDAK_CUKUP")
        self.assertEqual(response["rejected"][0]["product_name"], "Es Kopi Susu")
        self.assertEqual(response["rejected"][0]["available"], 1)
        _, products = self.request("GET", "/api/products")
        stocks = {product["id"]: product["stock"] for product in products["products"]}
        self.assertEqual(stocks[coffee_id], 5)
        self.assertEqual(stocks[created["product"]["id"]], 1)
        _, reservations = self.request("GET", "/api/reservations")
        self.assertEqual(reservations["reservations"], [])
        _, orders = self.request("GET", "/api/orders")
        self.assertEqual(orders["orders"], [])

    def test_multi_menu_order_with_no_available_items_changes_nothing(self):
        product_id = self.first_product_id()
        status, response = self.request(
            "POST",
            "/api/orders",
            {"customer": "Pelanggan Uji", "items": [{"product_id": product_id, "quantity": 8}]},
        )

        self.assertEqual(status, 409)
        self.assertEqual(response["code"], "STOK_TIDAK_CUKUP")
        self.assertEqual(response["rejected"][0]["available"], 5)
        _, products = self.request("GET", "/api/products")
        _, reservations = self.request("GET", "/api/reservations")
        _, orders = self.request("GET", "/api/orders")
        self.assertEqual(products["products"][0]["stock"], 5)
        self.assertEqual(reservations["reservations"], [])
        self.assertEqual(orders["orders"], [])

    def test_multi_menu_order_reserves_all_items_when_stock_is_sufficient(self):
        coffee_id = self.first_product_id()
        _, created = self.request(
            "POST",
            "/api/products",
            {"code": "DRK-01", "name": "Es Kopi Susu", "description": "", "stock": 2},
        )

        status, response = self.request(
            "POST",
            "/api/orders",
            {
                "customer": "Pelanggan Uji",
                "items": [
                    {"product_id": coffee_id, "quantity": 2},
                    {"product_id": created["product"]["id"], "quantity": 1},
                ],
            },
        )

        self.assertEqual(status, 201)
        self.assertEqual(response["status"], "TERKONFIRMASI")
        self.assertEqual(len(response["items"]), 2)
        _, products = self.request("GET", "/api/products")
        stocks = {product["id"]: product["stock"] for product in products["products"]}
        self.assertEqual(stocks[coffee_id], 3)
        self.assertEqual(stocks[created["product"]["id"]], 1)
        _, reservations = self.request("GET", "/api/reservations")
        self.assertEqual(len(reservations["reservations"]), 2)
        self.assertTrue(all(item["order_id"] == response["order_id"] for item in reservations["reservations"]))

    def test_existing_database_migrates_without_losing_reservations(self):
        database_path = Path(self.temporary_directory.name) / "legacy-aruna.db"
        with closing(sqlite3.connect(database_path)) as connection:
            connection.executescript(
                """
                CREATE TABLE products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    stock INTEGER NOT NULL CHECK (stock >= 0),
                    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE reservations (
                    id TEXT PRIMARY KEY,
                    product_id INTEGER NOT NULL,
                    product_code TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    customer TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    status TEXT NOT NULL CHECK (status = 'TERKONFIRMASI'),
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (product_id) REFERENCES products(id)
                );
                INSERT INTO products (id, code, name, stock, created_at)
                    VALUES (1, 'OLD-01', 'Menu Lama', 4, '2026-01-01T00:00:00+00:00');
                INSERT INTO reservations
                    (id, product_id, product_code, product_name, customer, quantity, status, created_at)
                    VALUES ('AR-OLD', 1, 'OLD-01', 'Menu Lama', 'Pelanggan Lama', 1,
                            'TERKONFIRMASI', '2026-01-02T00:00:00+00:00');
                """
            )

        initialize_database(database_path)

        with closing(sqlite3.connect(database_path)) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(reservations)")}
            reservation = connection.execute(
                "SELECT id, customer, order_id FROM reservations WHERE id = 'AR-OLD'"
            ).fetchone()
            orders_table = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'orders'"
            ).fetchone()
        self.assertIn("order_id", columns)
        self.assertEqual(reservation, ("AR-OLD", "Pelanggan Lama", None))
        self.assertIsNotNone(orders_table)

    def test_catalog_supports_create_update_and_soft_delete(self):
        status, response = self.request(
            "POST",
            "/api/products",
            {"code": "BRG-02", "name": "Kopi Robusta", "description": "Roast medium", "stock": 9},
        )
        self.assertEqual(status, 201)
        product_id = response["product"]["id"]

        status, response = self.request(
            "PUT",
            "/api/products/%s" % product_id,
            {"code": "BRG-02", "name": "Kopi Robusta Aruna", "description": "", "stock": 7},
        )
        self.assertEqual(status, 200)
        self.assertEqual(response["product"]["stock"], 7)
        self.assertEqual(response["product"]["name"], "Kopi Robusta Aruna")

        status, _ = self.request("DELETE", "/api/products/%s" % product_id)
        self.assertEqual(status, 200)
        _, products = self.request("GET", "/api/products")
        self.assertEqual(len(products["products"]), 1)


if __name__ == "__main__":
    unittest.main()
