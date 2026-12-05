ALTER TABLE api_requests ADD COLUMN dispatch_mode ENUM('mock', 'upstream') NOT NULL DEFAULT 'mock';

CREATE TABLE upstream_dispatches (
    request_pk BIGINT UNSIGNED NOT NULL PRIMARY KEY,
    status ENUM('in_flight', 'success', 'failure', 'unknown') NOT NULL,
    input_tokens INT UNSIGNED NULL,
    output_tokens INT UNSIGNED NULL,
    error_code VARCHAR(48) NULL,
    started_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    expires_at DATETIME(6) NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    FOREIGN KEY (request_pk) REFERENCES api_requests(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
