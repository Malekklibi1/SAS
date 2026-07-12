-- PostgreSQL schema for a single-database tenant pool.
-- Every tenant-owned table has tenant_id, tenant indexes, composite foreign keys,
-- and Row Level Security policies that use app.current_tenant.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$ BEGIN
  CREATE TYPE subscription_tier AS ENUM ('Light', 'Pro', 'Full');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE worker_role AS ENUM ('waiter', 'cashier', 'admin');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE order_status AS ENUM ('pending_verification', 'pending', 'cooking', 'served', 'paid');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

ALTER TYPE order_status ADD VALUE IF NOT EXISTS 'pending_verification';

DO $$ BEGIN
  CREATE TYPE order_lifecycle_status AS ENUM (
    'pending_verification',
    'verified_by_server',
    'in_kitchen',
    'ready',
    'partially_paid',
    'completed',
    'cancelled'
  );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE order_item_status AS ENUM ('pending', 'cooking', 'served', 'canceled');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE stock_adjustment_reason AS ENUM ('waste', 'spoilage', 'theft', 'manual_recount');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE shift_status AS ENUM ('open', 'closed');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE print_job_type AS ENUM ('kitchen_order', 'client_receipt');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE print_status AS ENUM ('pending', 'sent', 'failed');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE payment_method AS ENUM ('cash', 'digital');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE table_alert_type AS ENUM (
    'call_waiter',
    'request_bill',
    'request_charger_ios',
    'request_charger_android'
  );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE alert_status AS ENUM ('pending', 'resolved');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  CREATE TYPE parking_alert_type AS ENUM ('chingal_approaching', 'blocking_car');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS tenants (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  business_name VARCHAR(180) NOT NULL,
  slug VARCHAR(80) NOT NULL UNIQUE,
  router_bssid VARCHAR(32),
  public_ip_address VARCHAR(64),
  wifi_ssid VARCHAR(120),
  wifi_password VARCHAR(120),
  menu_version INTEGER NOT NULL DEFAULT 1 CHECK (menu_version > 0),
  subscription_tier subscription_tier NOT NULL DEFAULT 'Light',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE tenants ADD COLUMN IF NOT EXISTS router_bssid VARCHAR(32);
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS public_ip_address VARCHAR(64);
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS wifi_ssid VARCHAR(120);
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS wifi_password VARCHAR(120);
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS menu_version INTEGER NOT NULL DEFAULT 1;

DO $$ BEGIN
  ALTER TABLE tenants ADD CONSTRAINT ck_tenants_menu_version_positive CHECK (menu_version > 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS tenant_admins (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  email VARCHAR(255) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  full_name VARCHAR(160) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_tenant_admin_email UNIQUE (tenant_id, email),
  CONSTRAINT uq_tenant_admins_tenant_id_id UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS cash_shifts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  user_id UUID NOT NULL,
  opening_cash NUMERIC(10,3) NOT NULL CHECK (opening_cash >= 0),
  closing_cash_calculated NUMERIC(10,3) CHECK (closing_cash_calculated IS NULL OR closing_cash_calculated >= 0),
  closing_cash_actual NUMERIC(10,3) CHECK (closing_cash_actual IS NULL OR closing_cash_actual >= 0),
  shift_status shift_status NOT NULL DEFAULT 'open',
  opened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  closed_at TIMESTAMPTZ,
  z_report_payload TEXT,
  z_report_hash VARCHAR(128),
  CONSTRAINT uq_cash_shifts_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_cash_shifts_user_same_tenant
    FOREIGN KEY (tenant_id, user_id)
    REFERENCES tenant_admins(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT ck_cash_shifts_closed_report_complete
    CHECK (
      (shift_status = 'open' AND closed_at IS NULL)
      OR
      (
        shift_status = 'closed'
        AND closed_at IS NOT NULL
        AND closing_cash_calculated IS NOT NULL
        AND closing_cash_actual IS NOT NULL
        AND z_report_hash IS NOT NULL
      )
    )
);

ALTER TABLE cash_shifts ADD COLUMN IF NOT EXISTS closing_cash_calculated NUMERIC(10,3);
ALTER TABLE cash_shifts ADD COLUMN IF NOT EXISTS closing_cash_actual NUMERIC(10,3);
ALTER TABLE cash_shifts ADD COLUMN IF NOT EXISTS z_report_payload TEXT;
ALTER TABLE cash_shifts ADD COLUMN IF NOT EXISTS z_report_hash VARCHAR(128);

CREATE TABLE IF NOT EXISTS prepaid_subscriptions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  credits_remaining_days INTEGER NOT NULL CHECK (credits_remaining_days >= 0),
  trial_ends_at TIMESTAMPTZ,
  hard_lock_date TIMESTAMPTZ,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_prepaid_subscriptions_tenant UNIQUE (tenant_id),
  CONSTRAINT uq_prepaid_subscriptions_tenant_id_id UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS restaurant_tables (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  table_number VARCHAR(32) NOT NULL,
  qr_code_secure_token VARCHAR(96) NOT NULL UNIQUE,
  has_power_outlet BOOLEAN NOT NULL DEFAULT false,
  is_quiet_zone BOOLEAN NOT NULL DEFAULT false,
  is_screen_view BOOLEAN NOT NULL DEFAULT false,
  minimum_spend_amount NUMERIC(10,3) NOT NULL DEFAULT 0.000
    CHECK (minimum_spend_amount >= 0),
  minimum_spend_expires_at TIMESTAMPTZ,
  CONSTRAINT uq_restaurant_table_number UNIQUE (tenant_id, table_number),
  CONSTRAINT uq_restaurant_tables_tenant_id_id UNIQUE (tenant_id, id)
);

ALTER TABLE restaurant_tables ADD COLUMN IF NOT EXISTS has_power_outlet BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE restaurant_tables ADD COLUMN IF NOT EXISTS is_quiet_zone BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE restaurant_tables ADD COLUMN IF NOT EXISTS is_screen_view BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE restaurant_tables ADD COLUMN IF NOT EXISTS minimum_spend_amount NUMERIC(10,3) NOT NULL DEFAULT 0.000;
ALTER TABLE restaurant_tables ADD COLUMN IF NOT EXISTS minimum_spend_expires_at TIMESTAMPTZ;

DO $$ BEGIN
  ALTER TABLE restaurant_tables ADD CONSTRAINT ck_restaurant_tables_minimum_spend
    CHECK (minimum_spend_amount >= 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS table_alerts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  table_id UUID NOT NULL,
  alert_type table_alert_type NOT NULL,
  status alert_status NOT NULL DEFAULT 'pending',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  resolved_at TIMESTAMPTZ,
  CONSTRAINT uq_table_alerts_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_table_alerts_table_same_tenant
    FOREIGN KEY (tenant_id, table_id)
    REFERENCES restaurant_tables(tenant_id, id)
    ON DELETE CASCADE
);

ALTER TABLE table_alerts ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS parking_alerts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  alert_type parking_alert_type NOT NULL,
  message TEXT NOT NULL CHECK (length(trim(message)) > 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_parking_alerts_tenant_id_id UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS menu_categories (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  name VARCHAR(120) NOT NULL CHECK (length(trim(name)) > 0),
  description VARCHAR(300),
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_menu_categories_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_menu_categories_tenant_name UNIQUE (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS menu_items (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  category_id UUID NOT NULL,
  name VARCHAR(160) NOT NULL,
  description VARCHAR(700),
  price NUMERIC(10,3) NOT NULL CHECK (price >= 0),
  dynamic_price NUMERIC(10,3) CHECK (dynamic_price IS NULL OR dynamic_price >= 0),
  promo_label VARCHAR(180),
  promo_expires_at TIMESTAMPTZ,
  vat_rate NUMERIC(5,4) NOT NULL DEFAULT 0.0700 CHECK (vat_rate >= 0 AND vat_rate <= 1),
  stock_quantity INTEGER NOT NULL DEFAULT 0 CHECK (stock_quantity >= 0),
  low_stock_threshold INTEGER NOT NULL DEFAULT 5 CHECK (low_stock_threshold >= 0),
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
  is_available BOOLEAN NOT NULL DEFAULT true,
  is_deleted BOOLEAN NOT NULL DEFAULT false,
  deleted_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_menu_items_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_menu_items_category_same_tenant
    FOREIGN KEY (tenant_id, category_id)
    REFERENCES menu_categories(tenant_id, id)
    ON DELETE RESTRICT
);

ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS category_id UUID;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS dynamic_price NUMERIC(10,3);
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS promo_label VARCHAR(180);
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS promo_expires_at TIMESTAMPTZ;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS vat_rate NUMERIC(5,4) NOT NULL DEFAULT 0.0700;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS low_stock_threshold INTEGER NOT NULL DEFAULT 5;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS sort_order INTEGER NOT NULL DEFAULT 0;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE menu_items ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

-- Existing installations already FORCE RLS. The owning migration role temporarily
-- bypasses it inside this transaction so legacy items can receive a category.
BEGIN;
ALTER TABLE menu_categories NO FORCE ROW LEVEL SECURITY;
ALTER TABLE menu_items NO FORCE ROW LEVEL SECURITY;

INSERT INTO menu_categories (tenant_id, name, description, sort_order)
SELECT id, 'Non classés', 'Articles importés avant la gestion des catégories.', 0
FROM tenants
ON CONFLICT (tenant_id, name) DO NOTHING;

UPDATE menu_items AS item
SET category_id = category.id
FROM menu_categories AS category
WHERE item.tenant_id = category.tenant_id
  AND category.name = 'Non classés'
  AND item.category_id IS NULL;

ALTER TABLE menu_items ALTER COLUMN category_id SET NOT NULL;

DO $$ BEGIN
  ALTER TABLE menu_items ADD CONSTRAINT ck_menu_items_dynamic_price_positive
    CHECK (dynamic_price IS NULL OR dynamic_price >= 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE menu_items ADD CONSTRAINT fk_menu_items_category_same_tenant
    FOREIGN KEY (tenant_id, category_id)
    REFERENCES menu_categories(tenant_id, id)
    ON DELETE RESTRICT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE menu_items ADD CONSTRAINT ck_menu_items_name_nonempty
    CHECK (length(trim(name)) > 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE menu_items ADD CONSTRAINT ck_menu_items_vat_rate
    CHECK (vat_rate >= 0 AND vat_rate <= 1);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE menu_items ADD CONSTRAINT ck_menu_items_low_stock_threshold
    CHECK (low_stock_threshold >= 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE menu_items ADD CONSTRAINT ck_menu_items_sort_order_positive
    CHECK (sort_order >= 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

ALTER TABLE menu_categories FORCE ROW LEVEL SECURITY;
ALTER TABLE menu_items FORCE ROW LEVEL SECURITY;
COMMIT;

CREATE TABLE IF NOT EXISTS ai_growth_insights (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  insight_type VARCHAR(50) NOT NULL
    CHECK (insight_type IN ('dynamic_pricing_event', 'inventory_liquidation', 'smart_upsell')),
  trigger_context JSONB NOT NULL,
  recommended_action TEXT NOT NULL,
  potential_revenue_gain NUMERIC(10,3) NOT NULL CHECK (potential_revenue_gain >= 0),
  status VARCHAR(20) NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'applied', 'dismissed')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  applied_at TIMESTAMPTZ,
  CONSTRAINT uq_ai_growth_insights_tenant_id_id UNIQUE (tenant_id, id)
);

ALTER TABLE ai_growth_insights ADD COLUMN IF NOT EXISTS applied_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS event_calendars (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  event_name TEXT NOT NULL CHECK (length(trim(event_name)) > 0),
  event_time TIMESTAMPTZ NOT NULL,
  base_multiplier NUMERIC(3,2) NOT NULL DEFAULT 1.00 CHECK (base_multiplier > 0),
  CONSTRAINT uq_event_calendars_tenant_id_id UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS workers (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  full_name VARCHAR(160) NOT NULL,
  pin_code VARCHAR(255) NOT NULL,
  assigned_role worker_role NOT NULL,
  geo_lat NUMERIC(9,6) NOT NULL CHECK (geo_lat BETWEEN -90 AND 90),
  geo_long NUMERIC(9,6) NOT NULL CHECK (geo_long BETWEEN -180 AND 180),
  CONSTRAINT uq_workers_tenant_id_id UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS attendance_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  worker_id UUID NOT NULL,
  clock_in_time TIMESTAMPTZ NOT NULL DEFAULT now(),
  clock_out_time TIMESTAMPTZ,
  is_valid_gps BOOLEAN NOT NULL DEFAULT false,
  is_manual_override BOOLEAN NOT NULL DEFAULT false,
  device_signature VARCHAR(255),
  suspicious_device_flags TEXT,
  override_reason VARCHAR(500),
  CONSTRAINT uq_attendance_logs_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT fk_attendance_worker_same_tenant
    FOREIGN KEY (tenant_id, worker_id)
    REFERENCES workers(tenant_id, id)
    ON DELETE CASCADE
);

ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS is_manual_override BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS device_signature VARCHAR(255);
ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS suspicious_device_flags TEXT;
ALTER TABLE attendance_logs ADD COLUMN IF NOT EXISTS override_reason VARCHAR(500);
DO $$ BEGIN
  ALTER TABLE attendance_logs ADD CONSTRAINT uq_attendance_logs_tenant_id_id UNIQUE (tenant_id, id);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS public_order_sessions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  table_id UUID NOT NULL,
  session_token_hash VARCHAR(128) NOT NULL,
  client_fingerprint_hash VARCHAR(128) NOT NULL,
  issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  last_used_at TIMESTAMPTZ,
  order_count INTEGER NOT NULL DEFAULT 0 CHECK (order_count >= 0),
  failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
  is_revoked BOOLEAN NOT NULL DEFAULT false,
  CONSTRAINT uq_public_order_sessions_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT uq_public_order_sessions_token_hash UNIQUE (tenant_id, session_token_hash),
  CONSTRAINT fk_public_order_sessions_table_same_tenant
    FOREIGN KEY (tenant_id, table_id)
    REFERENCES restaurant_tables(tenant_id, id)
    ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS orders (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  table_id UUID NOT NULL,
  cash_shift_id UUID,
  public_session_id UUID,
  client_order_id VARCHAR(96),
  subtotal_amount NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (subtotal_amount >= 0),
  tax_stamp_amount NUMERIC(10,3) NOT NULL DEFAULT 1.000 CHECK (tax_stamp_amount >= 0),
  total_amount NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_amount >= 0),
  total_ht NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_ht >= 0),
  total_tva NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_tva >= 0),
  total_fodec NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_fodec >= 0),
  total_ttc NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_ttc >= 0),
  is_verified_by_manager BOOLEAN NOT NULL DEFAULT false,
  verified_by_manager_id UUID,
  verified_at TIMESTAMPTZ,
  lifecycle_status order_lifecycle_status NOT NULL DEFAULT 'pending_verification',
  assigned_server_id UUID,
  client_tracking_hash VARCHAR(64),
  parent_order_id JSONB,
  sub_invoice_id JSONB NOT NULL DEFAULT '[]'::jsonb,
  last_known_table_id UUID,
  table_transfer_log JSONB NOT NULL DEFAULT '[]'::jsonb,
  modification_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
  state_version INTEGER NOT NULL DEFAULT 1 CHECK (state_version > 0),
  lifecycle_updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  order_status order_status NOT NULL DEFAULT 'pending_verification',
  payment_method payment_method NOT NULL DEFAULT 'cash',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT fk_orders_table_same_tenant
    FOREIGN KEY (tenant_id, table_id)
    REFERENCES restaurant_tables(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_orders_public_session_same_tenant
    FOREIGN KEY (tenant_id, public_session_id)
    REFERENCES public_order_sessions(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_orders_verified_manager_same_tenant
    FOREIGN KEY (tenant_id, verified_by_manager_id)
    REFERENCES tenant_admins(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_orders_cash_shift_same_tenant
    FOREIGN KEY (tenant_id, cash_shift_id)
    REFERENCES cash_shifts(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_orders_assigned_server_same_tenant
    FOREIGN KEY (tenant_id, assigned_server_id)
    REFERENCES workers(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_orders_last_table_same_tenant
    FOREIGN KEY (tenant_id, last_known_table_id)
    REFERENCES restaurant_tables(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT uq_orders_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT ck_orders_total_ttc_matches_components
    CHECK (total_ttc = total_ht + total_tva + total_fodec + tax_stamp_amount),
  CONSTRAINT ck_orders_legacy_totals_match
    CHECK (total_amount = total_ttc AND subtotal_amount = total_ht)
);

ALTER TABLE orders ADD COLUMN IF NOT EXISTS public_session_id UUID;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS cash_shift_id UUID;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS client_order_id VARCHAR(96);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS subtotal_amount NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (subtotal_amount >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS tax_stamp_amount NUMERIC(10,3) NOT NULL DEFAULT 1.000 CHECK (tax_stamp_amount >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS total_amount NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_amount >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS total_ht NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_ht >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS total_tva NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_tva >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS total_fodec NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_fodec >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS total_ttc NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (total_ttc >= 0);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS is_verified_by_manager BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS verified_by_manager_id UUID;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment_method payment_method NOT NULL DEFAULT 'cash';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS lifecycle_status order_lifecycle_status NOT NULL DEFAULT 'pending_verification';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS assigned_server_id UUID;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS client_tracking_hash VARCHAR(64);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS parent_order_id JSONB;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS sub_invoice_id JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS last_known_table_id UUID;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS table_transfer_log JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS modification_flags JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS state_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS lifecycle_updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE orders NO FORCE ROW LEVEL SECURITY;

ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_total_matches_subtotal_plus_tax;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_total_ttc_matches_components;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_legacy_totals_match;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_order_status;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_payment_method;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS fk_orders_public_session_same_tenant;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS fk_orders_verified_manager_same_tenant;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS fk_orders_cash_shift_same_tenant;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS fk_orders_assigned_server_same_tenant;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS fk_orders_last_table_same_tenant;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_lifecycle_status;
ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_state_version_positive;

UPDATE orders
SET
  total_ht = CASE WHEN total_ht = 0 THEN subtotal_amount ELSE total_ht END,
  total_tva = COALESCE(total_tva, 0),
  total_fodec = COALESCE(total_fodec, 0),
  tax_stamp_amount = COALESCE(tax_stamp_amount, 1.000),
  total_ttc = CASE
    WHEN total_ttc = 0 THEN subtotal_amount + COALESCE(total_tva, 0) + COALESCE(total_fodec, 0) + COALESCE(tax_stamp_amount, 1.000)
    ELSE total_ttc
  END;

UPDATE orders
SET subtotal_amount = total_ht,
    total_amount = total_ttc
WHERE subtotal_amount <> total_ht OR total_amount <> total_ttc;

UPDATE orders
SET lifecycle_status = CASE order_status::text
  WHEN 'pending_verification' THEN 'pending_verification'::order_lifecycle_status
  WHEN 'pending' THEN 'verified_by_server'::order_lifecycle_status
  WHEN 'cooking' THEN 'in_kitchen'::order_lifecycle_status
  WHEN 'served' THEN 'ready'::order_lifecycle_status
  WHEN 'paid' THEN 'completed'::order_lifecycle_status
  ELSE lifecycle_status
END
WHERE state_version = 1;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT fk_orders_public_session_same_tenant
    FOREIGN KEY (tenant_id, public_session_id)
    REFERENCES public_order_sessions(tenant_id, id)
    ON DELETE RESTRICT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT fk_orders_verified_manager_same_tenant
    FOREIGN KEY (tenant_id, verified_by_manager_id)
    REFERENCES tenant_admins(tenant_id, id)
    ON DELETE RESTRICT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT fk_orders_cash_shift_same_tenant
    FOREIGN KEY (tenant_id, cash_shift_id)
    REFERENCES cash_shifts(tenant_id, id)
    ON DELETE RESTRICT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT fk_orders_assigned_server_same_tenant
    FOREIGN KEY (tenant_id, assigned_server_id)
    REFERENCES workers(tenant_id, id)
    ON DELETE RESTRICT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT fk_orders_last_table_same_tenant
    FOREIGN KEY (tenant_id, last_known_table_id)
    REFERENCES restaurant_tables(tenant_id, id)
    ON DELETE RESTRICT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT ck_orders_total_ttc_matches_components
    CHECK (total_ttc = total_ht + total_tva + total_fodec + tax_stamp_amount);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT ck_orders_legacy_totals_match
    CHECK (total_amount = total_ttc AND subtotal_amount = total_ht);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT ck_orders_payment_method
    CHECK (payment_method IN ('cash', 'digital'));
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT ck_order_status
    CHECK (order_status IN ('pending_verification', 'pending', 'cooking', 'served', 'paid'));
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT ck_orders_lifecycle_status
    CHECK (lifecycle_status IN (
      'pending_verification', 'verified_by_server', 'in_kitchen', 'ready',
      'partially_paid', 'completed', 'cancelled'
    ));
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
  ALTER TABLE orders ADD CONSTRAINT ck_orders_state_version_positive
    CHECK (state_version > 0);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS ix_orders_tenant_lifecycle_updated
  ON orders(tenant_id, lifecycle_status, lifecycle_updated_at DESC);
CREATE INDEX IF NOT EXISTS ix_orders_tenant_assigned_server
  ON orders(tenant_id, assigned_server_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_orders_tenant_tracking_hash
  ON orders(tenant_id, client_tracking_hash)
  WHERE client_tracking_hash IS NOT NULL;

CREATE TABLE IF NOT EXISTS order_items (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  order_id UUID NOT NULL,
  menu_item_id UUID NOT NULL,
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  unit_price_ht NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (unit_price_ht >= 0),
  tva_rate NUMERIC(5,4) NOT NULL DEFAULT 0.0700 CHECK (tva_rate >= 0),
  fodec_rate NUMERIC(5,4) NOT NULL DEFAULT 0.0100 CHECK (fodec_rate >= 0),
  special_instructions VARCHAR(500),
  item_status order_item_status NOT NULL DEFAULT 'pending',
  CONSTRAINT fk_order_items_order_same_tenant
    FOREIGN KEY (tenant_id, order_id)
    REFERENCES orders(tenant_id, id)
    ON DELETE CASCADE,
  CONSTRAINT fk_order_items_menu_item_same_tenant
    FOREIGN KEY (tenant_id, menu_item_id)
    REFERENCES menu_items(tenant_id, id)
    ON DELETE RESTRICT
);

ALTER TABLE order_items ADD COLUMN IF NOT EXISTS unit_price_ht NUMERIC(10,3) NOT NULL DEFAULT 0 CHECK (unit_price_ht >= 0);
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS tva_rate NUMERIC(5,4) NOT NULL DEFAULT 0.0700 CHECK (tva_rate >= 0);
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS fodec_rate NUMERIC(5,4) NOT NULL DEFAULT 0.0100 CHECK (fodec_rate >= 0);
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS special_instructions VARCHAR(500);
ALTER TABLE order_items ADD COLUMN IF NOT EXISTS item_status order_item_status NOT NULL DEFAULT 'pending';

DO $$ BEGIN
  IF EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_name = 'order_items' AND column_name = 'unit_price'
  ) THEN
    UPDATE order_items SET unit_price_ht = unit_price WHERE unit_price_ht = 0;
  END IF;
END $$;

ALTER TABLE order_items DROP COLUMN IF EXISTS unit_price;

CREATE TABLE IF NOT EXISTS stock_adjustments (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  menu_item_id UUID NOT NULL,
  quantity_changed NUMERIC(10,3) NOT NULL CHECK (quantity_changed <> 0),
  reason stock_adjustment_reason NOT NULL,
  manager_id UUID NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT fk_stock_adjustments_menu_item_same_tenant
    FOREIGN KEY (tenant_id, menu_item_id)
    REFERENCES menu_items(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_stock_adjustments_manager_same_tenant
    FOREIGN KEY (tenant_id, manager_id)
    REFERENCES tenant_admins(tenant_id, id)
    ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS manager_overrides (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  worker_id UUID NOT NULL,
  manager_id UUID NOT NULL,
  attendance_log_id UUID NOT NULL,
  reason VARCHAR(500) NOT NULL,
  severity VARCHAR(24) NOT NULL DEFAULT 'severe',
  device_signature VARCHAR(255),
  suspicious_device_flags TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT fk_manager_overrides_worker_same_tenant
    FOREIGN KEY (tenant_id, worker_id)
    REFERENCES workers(tenant_id, id)
    ON DELETE CASCADE,
  CONSTRAINT fk_manager_overrides_manager_same_tenant
    FOREIGN KEY (tenant_id, manager_id)
    REFERENCES tenant_admins(tenant_id, id)
    ON DELETE RESTRICT,
  CONSTRAINT fk_manager_overrides_attendance_same_tenant
    FOREIGN KEY (tenant_id, attendance_log_id)
    REFERENCES attendance_logs(tenant_id, id)
    ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS print_queue (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  job_type print_job_type NOT NULL,
  binary_payload TEXT NOT NULL,
  print_status print_status NOT NULL DEFAULT 'pending',
  retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
  error_log TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  sent_at TIMESTAMPTZ,
  CONSTRAINT uq_print_queue_tenant_id_id UNIQUE (tenant_id, id)
);

ALTER TABLE print_queue ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE print_queue ADD COLUMN IF NOT EXISTS error_log TEXT;
ALTER TABLE print_queue ADD COLUMN IF NOT EXISTS next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE print_queue ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_tenant_admins_tenant_id ON tenant_admins(tenant_id);
CREATE INDEX IF NOT EXISTS ix_restaurant_tables_tenant_id ON restaurant_tables(tenant_id);
CREATE INDEX IF NOT EXISTS ix_restaurant_tables_tenant_workspace
  ON restaurant_tables(tenant_id, has_power_outlet, is_quiet_zone);
CREATE INDEX IF NOT EXISTS ix_restaurant_tables_tenant_screen
  ON restaurant_tables(tenant_id, is_screen_view);
CREATE INDEX IF NOT EXISTS ix_restaurant_tables_tenant_minimum_expiry
  ON restaurant_tables(tenant_id, minimum_spend_expires_at);
CREATE INDEX IF NOT EXISTS ix_table_alerts_tenant_status_created
  ON table_alerts(tenant_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_table_alerts_tenant_table_status
  ON table_alerts(tenant_id, table_id, status);
CREATE INDEX IF NOT EXISTS ix_parking_alerts_tenant_type_created
  ON parking_alerts(tenant_id, alert_type, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_menu_categories_tenant_sort
  ON menu_categories(tenant_id, is_active, sort_order);
CREATE INDEX IF NOT EXISTS ix_menu_items_tenant_id_available ON menu_items(tenant_id, is_available);
CREATE INDEX IF NOT EXISTS ix_menu_items_tenant_category_sort
  ON menu_items(tenant_id, category_id, is_deleted, sort_order);
CREATE INDEX IF NOT EXISTS ix_menu_items_tenant_promo ON menu_items(tenant_id, promo_expires_at);
CREATE INDEX IF NOT EXISTS ix_ai_growth_insights_tenant_status_created
  ON ai_growth_insights(tenant_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ai_growth_insights_tenant_type_status
  ON ai_growth_insights(tenant_id, insight_type, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_growth_insights_tenant_dedupe
  ON ai_growth_insights(tenant_id, (trigger_context ->> 'dedupe_key'))
  WHERE trigger_context ? 'dedupe_key';
CREATE INDEX IF NOT EXISTS ix_event_calendars_tenant_time
  ON event_calendars(tenant_id, event_time);
CREATE INDEX IF NOT EXISTS ix_workers_tenant_id_role ON workers(tenant_id, assigned_role);
CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_shifts_one_open_per_tenant
  ON cash_shifts(tenant_id)
  WHERE shift_status = 'open';
CREATE INDEX IF NOT EXISTS ix_cash_shifts_tenant_status_opened
  ON cash_shifts(tenant_id, shift_status, opened_at DESC);
CREATE INDEX IF NOT EXISTS ix_attendance_logs_tenant_id_worker_open
  ON attendance_logs(tenant_id, worker_id, clock_out_time);
CREATE INDEX IF NOT EXISTS ix_prepaid_subscriptions_tenant_active
  ON prepaid_subscriptions(tenant_id, is_active);
CREATE INDEX IF NOT EXISTS ix_public_order_sessions_tenant_table
  ON public_order_sessions(tenant_id, table_id);
CREATE INDEX IF NOT EXISTS ix_orders_tenant_id_status_created
  ON orders(tenant_id, order_status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_orders_tenant_shift_status
  ON orders(tenant_id, cash_shift_id, order_status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_orders_tenant_client_order_id
  ON orders(tenant_id, client_order_id)
  WHERE client_order_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_order_items_tenant_id_order_id
  ON order_items(tenant_id, order_id);
CREATE INDEX IF NOT EXISTS ix_order_items_tenant_id_menu_item_id
  ON order_items(tenant_id, menu_item_id);
CREATE INDEX IF NOT EXISTS ix_stock_adjustments_tenant_item_created
  ON stock_adjustments(tenant_id, menu_item_id, created_at);
CREATE INDEX IF NOT EXISTS ix_manager_overrides_tenant_worker_created
  ON manager_overrides(tenant_id, worker_id, created_at);
CREATE INDEX IF NOT EXISTS ix_print_queue_tenant_status_next
  ON print_queue(tenant_id, print_status, next_attempt_at);

-- Row Level Security blocks accidental application bugs from becoming tenant leaks.
-- The API sets app.current_tenant with SELECT set_config('app.current_tenant', '<uuid>', true).
ALTER TABLE tenant_admins ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_admins FORCE ROW LEVEL SECURITY;
ALTER TABLE restaurant_tables ENABLE ROW LEVEL SECURITY;
ALTER TABLE restaurant_tables FORCE ROW LEVEL SECURITY;
ALTER TABLE table_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE table_alerts FORCE ROW LEVEL SECURITY;
ALTER TABLE parking_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE parking_alerts FORCE ROW LEVEL SECURITY;
ALTER TABLE menu_categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE menu_categories FORCE ROW LEVEL SECURITY;
ALTER TABLE menu_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE menu_items FORCE ROW LEVEL SECURITY;
ALTER TABLE ai_growth_insights ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_growth_insights FORCE ROW LEVEL SECURITY;
ALTER TABLE event_calendars ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_calendars FORCE ROW LEVEL SECURITY;
ALTER TABLE workers ENABLE ROW LEVEL SECURITY;
ALTER TABLE workers FORCE ROW LEVEL SECURITY;
ALTER TABLE cash_shifts ENABLE ROW LEVEL SECURITY;
ALTER TABLE cash_shifts FORCE ROW LEVEL SECURITY;
ALTER TABLE attendance_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance_logs FORCE ROW LEVEL SECURITY;
ALTER TABLE prepaid_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE prepaid_subscriptions FORCE ROW LEVEL SECURITY;
ALTER TABLE public_order_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public_order_sessions FORCE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders FORCE ROW LEVEL SECURITY;
ALTER TABLE order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE order_items FORCE ROW LEVEL SECURITY;
ALTER TABLE stock_adjustments ENABLE ROW LEVEL SECURITY;
ALTER TABLE stock_adjustments FORCE ROW LEVEL SECURITY;
ALTER TABLE manager_overrides ENABLE ROW LEVEL SECURITY;
ALTER TABLE manager_overrides FORCE ROW LEVEL SECURITY;
ALTER TABLE print_queue ENABLE ROW LEVEL SECURITY;
ALTER TABLE print_queue FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_admins_isolation ON tenant_admins;
DROP POLICY IF EXISTS restaurant_tables_isolation ON restaurant_tables;
DROP POLICY IF EXISTS table_alerts_isolation ON table_alerts;
DROP POLICY IF EXISTS parking_alerts_isolation ON parking_alerts;
DROP POLICY IF EXISTS menu_categories_isolation ON menu_categories;
DROP POLICY IF EXISTS menu_items_isolation ON menu_items;
DROP POLICY IF EXISTS ai_growth_insights_isolation ON ai_growth_insights;
DROP POLICY IF EXISTS event_calendars_isolation ON event_calendars;
DROP POLICY IF EXISTS workers_isolation ON workers;
DROP POLICY IF EXISTS cash_shifts_isolation ON cash_shifts;
DROP POLICY IF EXISTS attendance_logs_isolation ON attendance_logs;
DROP POLICY IF EXISTS prepaid_subscriptions_isolation ON prepaid_subscriptions;
DROP POLICY IF EXISTS public_order_sessions_isolation ON public_order_sessions;
DROP POLICY IF EXISTS orders_isolation ON orders;
DROP POLICY IF EXISTS order_items_isolation ON order_items;
DROP POLICY IF EXISTS stock_adjustments_isolation ON stock_adjustments;
DROP POLICY IF EXISTS manager_overrides_isolation ON manager_overrides;
DROP POLICY IF EXISTS print_queue_isolation ON print_queue;

CREATE POLICY tenant_admins_isolation ON tenant_admins
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY restaurant_tables_isolation ON restaurant_tables
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY table_alerts_isolation ON table_alerts
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY parking_alerts_isolation ON parking_alerts
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY menu_categories_isolation ON menu_categories
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY menu_items_isolation ON menu_items
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY ai_growth_insights_isolation ON ai_growth_insights
  FOR ALL
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY event_calendars_isolation ON event_calendars
  FOR ALL
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY workers_isolation ON workers
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY cash_shifts_isolation ON cash_shifts
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY attendance_logs_isolation ON attendance_logs
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY prepaid_subscriptions_isolation ON prepaid_subscriptions
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY public_order_sessions_isolation ON public_order_sessions
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY orders_isolation ON orders
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY order_items_isolation ON order_items
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY stock_adjustments_isolation ON stock_adjustments
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY manager_overrides_isolation ON manager_overrides
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

CREATE POLICY print_queue_isolation ON print_queue
  USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
