CREATE TABLE api_requests (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT UNSIGNED NOT NULL,
    key_id BIGINT UNSIGNED NOT NULL,
    request_id VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    request_digest BINARY(32) NOT NULL,
    model_id BIGINT UNSIGNED NOT NULL,
    channel_id BIGINT UNSIGNED NOT NULL,
    price_id BIGINT UNSIGNED NOT NULL,
    input_price DECIMAL(20,8) NOT NULL CHECK (input_price >= 0),
    output_price DECIMAL(20,8) NOT NULL CHECK (output_price >= 0),
    multiplier DECIMAL(12,6) NOT NULL CHECK (multiplier > 0),
    input_tokens INT UNSIGNED NULL,
    output_tokens INT UNSIGNED NULL,
    reserve_amount DECIMAL(20,4) NOT NULL CHECK (reserve_amount >= 0),
    charge DECIMAL(20,4) NOT NULL DEFAULT 0 CHECK (charge >= 0),
    status ENUM('reserved', 'dispatching', 'review', 'settled', 'failed') NOT NULL DEFAULT 'reserved',
    upstream_status ENUM('success', 'failure') NULL,
    scenario ENUM('success', 'failure', 'timeout', 'missing_usage', 'overrun') NOT NULL,
    ip_address VARCHAR(45) NULL,
    latency_ms INT UNSIGNED NULL,
    error_code VARCHAR(48) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    resolved_at DATETIME(6) NULL,
    UNIQUE (user_id, request_id),
    INDEX ix_request_time (created_at, id),
    INDEX ix_user_time (user_id, created_at, id),
    INDEX ix_key_time (key_id, created_at, id),
    INDEX ix_channel_time (channel_id, created_at, id),
    INDEX ix_model_time (model_id, created_at, id),
    INDEX ix_status_time (status, created_at, id),
    FOREIGN KEY (key_id, user_id) REFERENCES api_keys(id, user_id),
    FOREIGN KEY (channel_id, model_id) REFERENCES channel_models(channel_id, model_id),
    FOREIGN KEY (price_id) REFERENCES group_model_prices(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE demo_dispatches (
    request_pk BIGINT UNSIGNED NOT NULL PRIMARY KEY,
    status ENUM('success', 'failure', 'unknown') NOT NULL,
    input_tokens INT UNSIGNED NULL,
    output_tokens INT UNSIGNED NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY (request_pk) REFERENCES api_requests(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE quota_ledger (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT UNSIGNED NOT NULL,
    event_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    kind ENUM('recharge', 'redeem', 'adjust', 'charge', 'refund') NOT NULL,
    delta DECIMAL(20,4) NOT NULL,
    balance_before DECIMAL(20,4) NOT NULL CHECK (balance_before >= 0),
    balance_after DECIMAL(20,4) NOT NULL CHECK (balance_after >= 0),
    request_pk BIGINT UNSIGNED NULL,
    operator_id BIGINT UNSIGNED NULL,
    note VARCHAR(255) NOT NULL DEFAULT '',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    INDEX ix_ledger_user_time (user_id, created_at, id),
    INDEX ix_ledger_time (created_at, id),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (request_pk) REFERENCES api_requests(id),
    FOREIGN KEY (operator_id) REFERENCES users(id),
    CHECK (balance_after = balance_before + delta)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE operation_logs (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    actor_id BIGINT UNSIGNED NOT NULL,
    action VARCHAR(48) NOT NULL,
    object_type VARCHAR(32) NOT NULL,
    object_id BIGINT UNSIGNED NOT NULL,
    reason VARCHAR(255) NOT NULL DEFAULT '',
    result VARCHAR(24) NOT NULL DEFAULT 'success',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    INDEX ix_log_time (created_at, id),
    FOREIGN KEY (actor_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
