-- Demo database for database-utility-lab.
-- Every record is fictional dummy data: no real people, no credentials.
-- Load it with:  sqlite3 examples/demo.db < examples/dummy.sql

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS products;
DROP TABLE IF EXISTS customers;
DROP VIEW IF EXISTS v_customer_totals;

CREATE TABLE customers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name   TEXT    NOT NULL,
    email       TEXT    NOT NULL UNIQUE,
    city        TEXT,
    signup_date TEXT    NOT NULL DEFAULT (date('now'))
);

CREATE TABLE products (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    sku      TEXT    NOT NULL UNIQUE,
    name     TEXT    NOT NULL,
    price    REAL    NOT NULL CHECK (price >= 0),
    in_stock INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers (id) ON DELETE CASCADE,
    ordered_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    status      TEXT    NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'paid', 'shipped', 'cancelled'))
);

CREATE TABLE order_items (
    order_id   INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products (id),
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, product_id)
);

CREATE INDEX idx_orders_customer ON orders (customer_id);
CREATE INDEX idx_orders_status ON orders (status);
CREATE UNIQUE INDEX idx_products_sku ON products (sku);

INSERT INTO customers (full_name, email, city, signup_date) VALUES
    ('Ada Dummy',      'ada.dummy@example.com',   'Bekasi',    '2025-01-12'),
    ('Budi Contoh',    'budi.contoh@example.com', 'Jakarta',   '2025-02-03'),
    ('Citra Fiktif',   'citra.fiktif@example.com', 'Bandung',  '2025-03-21');

INSERT INTO products (sku, name, price, in_stock) VALUES
    ('SKU-001', 'Notebook A5',      4.50, 1),
    ('SKU-002', 'Gel Pen (black)',  1.25, 1),
    ('SKU-003', 'USB-C Cable 1m',  9.90, 0);

INSERT INTO orders (customer_id, ordered_at, status) VALUES
    (1, '2025-04-01 10:15:00', 'paid'),
    (1, '2025-04-05 16:40:00', 'shipped'),
    (2, '2025-04-06 09:05:00', 'pending'),
    (3, '2025-04-08 13:30:00', 'cancelled');

INSERT INTO order_items (order_id, product_id, quantity) VALUES
    (1, 1, 2),
    (1, 2, 5),
    (2, 3, 1),
    (3, 2, 3),
    (4, 1, 1);

CREATE VIEW v_customer_totals AS
    SELECT c.id AS customer_id,
           c.full_name,
           count(o.id) AS order_count
      FROM customers c
      LEFT JOIN orders o ON o.customer_id = c.id
     GROUP BY c.id, c.full_name;
