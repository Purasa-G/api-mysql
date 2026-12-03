CREATE TABLE api_keys (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT UNSIGNED NOT NULL,
    name VARCHAR(80) NOT NULL,
    key_prefix VARCHAR(16) NOT NULL,
    key_digest BINARY(32) NOT NULL UNIQUE,
    credit_limit DECIMAL(20,4) NOT NULL CHECK (credit_limit > 0),
    spent DECIMAL(20,4) NOT NULL DEFAULT 0 CHECK (spent >= 0),
    reserved DECIMAL(20,4) NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    status ENUM('enabled', 'disabled') NOT NULL DEFAULT 'enabled',
    expires_at DATETIME(6) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    last_used_at DATETIME(6) NULL,
    UNIQUE (id, user_id),
    FOREIGN KEY (user_id) REFERENCES users(id),
    CHECK (credit_limit >= spent + reserved)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE api_key_models (
    key_id BIGINT UNSIGNED NOT NULL,
    model_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (key_id, model_id),
    FOREIGN KEY (key_id) REFERENCES api_keys(id),
    FOREIGN KEY (model_id) REFERENCES models(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE recharge_orders (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    order_no CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    user_id BIGINT UNSIGNED NOT NULL,
    amount DECIMAL(20,4) NOT NULL CHECK (amount > 0),
    status ENUM('pending','approved','rejected') NOT NULL DEFAULT 'pending',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    processed_at DATETIME(6) NULL,
    operator_id BIGINT UNSIGNED NULL,
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (operator_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE redeem_codes (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    digest BINARY(32) NOT NULL UNIQUE,
    code_prefix VARCHAR(16) NOT NULL,
    amount DECIMAL(20,4) NOT NULL CHECK (amount > 0),
    created_by BIGINT UNSIGNED NOT NULL,
    redeemed_by BIGINT UNSIGNED NULL,
    redeemed_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY (created_by) REFERENCES users(id),
    FOREIGN KEY (redeemed_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
