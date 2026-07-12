-- Development-only seed data for local verification.
-- Demo manager login: manager@demo.tn / Admin123!
-- Demo worker PIN: 1234
-- Demo QR path: /table/1?qr_token=demo-table-1-secure-token-please-rotate

DO $$
DECLARE
  v_tenant_id UUID;
  v_table_id UUID;
  v_worker_id UUID;
  v_manager_id UUID;
  v_food_category_id UUID;
  v_drink_category_id UUID;
  v_dessert_category_id UUID;
BEGIN
  INSERT INTO tenants (
    business_name,
    slug,
    subscription_tier,
    router_bssid,
    public_ip_address,
    wifi_ssid,
    wifi_password
  )
  VALUES (
    'Cafe Demo Tunis',
    'demo',
    'Full',
    'aa:bb:cc:dd:ee:ff',
    '41.231.0.10',
    'CafeDemo-Fibre',
    'Tunis2026'
  )
  ON CONFLICT (slug)
  DO UPDATE SET
    business_name = EXCLUDED.business_name,
    subscription_tier = EXCLUDED.subscription_tier,
    router_bssid = EXCLUDED.router_bssid,
    public_ip_address = EXCLUDED.public_ip_address,
    wifi_ssid = EXCLUDED.wifi_ssid,
    wifi_password = EXCLUDED.wifi_password
  RETURNING id INTO v_tenant_id;

  PERFORM set_config('app.current_tenant', v_tenant_id::text, true);

  DELETE FROM print_queue WHERE tenant_id = v_tenant_id;
  DELETE FROM ai_growth_insights WHERE tenant_id = v_tenant_id;
  DELETE FROM event_calendars WHERE tenant_id = v_tenant_id;
  DELETE FROM table_alerts WHERE tenant_id = v_tenant_id;
  DELETE FROM parking_alerts WHERE tenant_id = v_tenant_id;
  DELETE FROM manager_overrides WHERE tenant_id = v_tenant_id;
  DELETE FROM attendance_logs WHERE tenant_id = v_tenant_id;
  DELETE FROM order_items WHERE tenant_id = v_tenant_id;
  DELETE FROM orders WHERE tenant_id = v_tenant_id;
  DELETE FROM public_order_sessions WHERE tenant_id = v_tenant_id;
  DELETE FROM cash_shifts WHERE tenant_id = v_tenant_id;
  DELETE FROM prepaid_subscriptions WHERE tenant_id = v_tenant_id;
  DELETE FROM stock_adjustments WHERE tenant_id = v_tenant_id;
  DELETE FROM menu_items WHERE tenant_id = v_tenant_id;
  DELETE FROM menu_categories WHERE tenant_id = v_tenant_id;
  DELETE FROM workers WHERE tenant_id = v_tenant_id;
  DELETE FROM restaurant_tables WHERE tenant_id = v_tenant_id;
  DELETE FROM tenant_admins WHERE tenant_id = v_tenant_id;

  INSERT INTO tenant_admins (tenant_id, email, password_hash, full_name)
  VALUES (v_tenant_id, 'manager@demo.tn', crypt('Admin123!', gen_salt('bf')), 'Demo Manager')
  RETURNING id INTO v_manager_id;

  INSERT INTO prepaid_subscriptions (
    tenant_id,
    credits_remaining_days,
    trial_ends_at,
    hard_lock_date,
    is_active
  )
  VALUES (v_tenant_id, 90, now() + interval '14 days', now() + interval '90 days', true);

  INSERT INTO cash_shifts (tenant_id, user_id, opening_cash, shift_status)
  VALUES (v_tenant_id, v_manager_id, 120.000, 'open');

  INSERT INTO restaurant_tables (
    tenant_id,
    table_number,
    qr_code_secure_token,
    has_power_outlet,
    is_quiet_zone,
    is_screen_view
  )
  VALUES (v_tenant_id, '1', 'demo-table-1-secure-token-please-rotate', true, true, true)
  RETURNING id INTO v_table_id;

  INSERT INTO event_calendars (tenant_id, event_name, event_time, base_multiplier)
  VALUES (v_tenant_id, 'Derby de Tunis', now() + interval '2 hours', 1.35);

  INSERT INTO menu_categories (tenant_id, name, description, sort_order)
  VALUES (v_tenant_id, 'Cuisine tunisienne', 'Plats et casse-croûtes de la maison.', 0)
  RETURNING id INTO v_food_category_id;

  INSERT INTO menu_categories (tenant_id, name, description, sort_order)
  VALUES (v_tenant_id, 'Boissons', 'Cafés et boissons fraîches.', 1)
  RETURNING id INTO v_drink_category_id;

  INSERT INTO menu_categories (tenant_id, name, description, sort_order)
  VALUES (v_tenant_id, 'Desserts', 'Douceurs à partager.', 2)
  RETURNING id INTO v_dessert_category_id;

  INSERT INTO menu_items (
    tenant_id,
    category_id,
    name,
    description,
    price,
    stock_quantity,
    low_stock_threshold,
    sort_order,
    is_available
  )
  VALUES
    (v_tenant_id, v_food_category_id, 'Ojja Merguez', 'Tomato, peppers, egg, and merguez sausage.', 18.500, 9, 5, 0, true),
    (v_tenant_id, v_food_category_id, 'Brik Thon', 'Crisp malsouka pastry with tuna, egg, and capers.', 7.500, 4, 5, 1, true),
    (v_tenant_id, v_drink_category_id, 'Citronnade Maison', 'Fresh Tunisian lemonade.', 5.000, 18, 5, 0, true),
    (v_tenant_id, v_drink_category_id, 'Café Direct', 'Traditional Tunisian direct coffee.', 3.200, 20, 8, 1, true),
    (v_tenant_id, v_dessert_category_id, 'Fondant Chocolat', 'Warm chocolate fondant.', 8.500, 12, 4, 0, true);

  INSERT INTO workers (tenant_id, full_name, pin_code, assigned_role, geo_lat, geo_long)
  VALUES (v_tenant_id, 'Amina Ben Salem', crypt('1234', gen_salt('bf')), 'waiter', 36.806500, 10.181500)
  RETURNING id INTO v_worker_id;

  INSERT INTO attendance_logs (tenant_id, worker_id, is_valid_gps)
  VALUES (v_tenant_id, v_worker_id, true);

  INSERT INTO orders (
    tenant_id,
    table_id,
    subtotal_amount,
    total_ht,
    total_tva,
    total_fodec,
    tax_stamp_amount,
    total_amount,
    total_ttc,
    is_verified_by_manager,
    order_status,
    created_at
  )
  VALUES
    (v_tenant_id, v_table_id, 30.000, 30.000, 2.100, 0.300, 1.000, 33.400, 33.400, true, 'paid', now() - interval '2 days'),
    (v_tenant_id, v_table_id, 41.500, 41.500, 2.905, 0.415, 1.000, 45.820, 45.820, true, 'paid', now() - interval '1 day'),
    (v_tenant_id, v_table_id, 17.500, 17.500, 1.225, 0.175, 1.000, 19.900, 19.900, true, 'paid', now());
END $$;
