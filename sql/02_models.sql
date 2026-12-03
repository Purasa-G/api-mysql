CREATE TABLE models (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    kind ENUM('chat', 'embedding', 'image') NOT NULL DEFAULT 'chat',
    context_length INT UNSIGNED NOT NULL CHECK (context_length > 0),
    active BOOLEAN NOT NULL DEFAULT TRUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE channels (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(48) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    provider VARCHAR(40) NOT NULL,
    endpoint VARCHAR(255) NOT NULL,
    secret_ref VARCHAR(100) NULL,
    priority INT UNSIGNED NOT NULL DEFAULT 100,
    quota_hint DECIMAL(20,4) NULL CHECK (quota_hint >= 0),
    status ENUM('enabled', 'disabled', 'faulted') NOT NULL DEFAULT 'enabled',
    scenario ENUM('success', 'failure', 'timeout', 'missing_usage', 'overrun') NOT NULL DEFAULT 'success',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE channel_models (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    channel_id BIGINT UNSIGNED NOT NULL,
    model_id BIGINT UNSIGNED NOT NULL,
    upstream_model VARCHAR(100) NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (channel_id, model_id),
    INDEX ix_channel_model_lookup (model_id, active),
    FOREIGN KEY (channel_id) REFERENCES channels(id),
    FOREIGN KEY (model_id) REFERENCES models(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE group_model_prices (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    group_id BIGINT UNSIGNED NOT NULL,
    model_id BIGINT UNSIGNED NOT NULL,
    version INT UNSIGNED NOT NULL CHECK (version > 0),
    allowed BOOLEAN NOT NULL,
    input_price DECIMAL(20,8) NOT NULL CHECK (input_price >= 0),
    output_price DECIMAL(20,8) NOT NULL CHECK (output_price >= 0),
    multiplier DECIMAL(12,6) NOT NULL CHECK (multiplier > 0),
    published_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE (group_id, model_id, version),
    FOREIGN KEY (group_id) REFERENCES user_groups(id),
    FOREIGN KEY (model_id) REFERENCES models(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
