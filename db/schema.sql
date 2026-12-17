CREATE DATABASE IF NOT EXISTS inventory_db;
USE inventory_db;
ALTER DATABASE inventory_db CONFIGURE ZONE USING num_replicas = 3, num_voters = 3;

CREATE TABLE IF NOT EXISTS product (
    product_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_name STRING NOT NULL,
    sku STRING UNIQUE NOT NULL,
    selling_price DECIMAL(14,2) CHECK (selling_price >= 0) NOT NULL
);

CREATE TABLE IF NOT EXISTS warehouse (
    warehouse_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    warehouse_name STRING NOT NULL,
    location STRING NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier (
    supplier_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    supplier_name STRING NOT NULL,
    phone STRING NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase (
    purchase_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    supplier_id UUID REFERENCES supplier (supplier_id) NOT NULL,
    warehouse_id UUID REFERENCES warehouse (warehouse_id) NOT NULL,
    purchased_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    purchase_status STRING NOT NULL DEFAULT 'completed' CHECK (purchase_status = 'completed')
);

CREATE TABLE IF NOT EXISTS sale (
    sale_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    warehouse_id UUID REFERENCES warehouse (warehouse_id) NOT NULL,
    sold_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    sale_status STRING NOT NULL DEFAULT 'completed' CHECK (sale_status = 'completed')
);

CREATE TABLE IF NOT EXISTS stock (
    warehouse_id UUID REFERENCES warehouse (warehouse_id) NOT NULL,
    product_id UUID REFERENCES product (product_id) NOT NULL,
    quantity_on_hand INT CHECK (quantity_on_hand >= 0) NOT NULL,
    reorder_level INT DEFAULT 5 CHECK (reorder_level >= 0) NOT NULL,
    PRIMARY KEY (warehouse_id, product_id)
);

CREATE TABLE IF NOT EXISTS purchase_item (
    purchase_id UUID REFERENCES purchase (purchase_id) NOT NULL,
    product_id UUID REFERENCES product (product_id) NOT NULL,
    purchased_qty INT CHECK (purchased_qty > 0) NOT NULL,
    unit_cost DECIMAL(14,2) CHECK (unit_cost >= 0) NOT NULL,
    PRIMARY KEY (purchase_id, product_id)
);

CREATE TABLE IF NOT EXISTS sale_item (
    sale_id UUID REFERENCES sale (sale_id) NOT NULL,
    product_id UUID REFERENCES product (product_id) NOT NULL,
    sold_qty INT CHECK (sold_qty > 0) NOT NULL,
    unit_price DECIMAL(14,2) CHECK (unit_price >= 0) NOT NULL,
    PRIMARY KEY (sale_id, product_id)
);
