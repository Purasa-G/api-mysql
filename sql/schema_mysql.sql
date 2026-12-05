
/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!50503 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `alembic_version` (
  `version_num` varchar(32) NOT NULL,
  PRIMARY KEY (`version_num`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `api_key_models` (
  `key_id` bigint unsigned NOT NULL,
  `model_id` bigint unsigned NOT NULL,
  PRIMARY KEY (`key_id`,`model_id`),
  KEY `model_id` (`model_id`),
  CONSTRAINT `api_key_models_ibfk_1` FOREIGN KEY (`key_id`) REFERENCES `api_keys` (`id`),
  CONSTRAINT `api_key_models_ibfk_2` FOREIGN KEY (`model_id`) REFERENCES `models` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `api_keys` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `user_id` bigint unsigned NOT NULL,
  `name` varchar(80) NOT NULL,
  `key_prefix` varchar(16) NOT NULL,
  `key_digest` binary(32) NOT NULL,
  `credit_limit` decimal(20,4) NOT NULL,
  `spent` decimal(20,4) NOT NULL DEFAULT '0.0000',
  `reserved` decimal(20,4) NOT NULL DEFAULT '0.0000',
  `status` enum('enabled','disabled') NOT NULL DEFAULT 'enabled',
  `expires_at` datetime(6) NOT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `last_used_at` datetime(6) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `key_digest` (`key_digest`),
  UNIQUE KEY `id` (`id`,`user_id`),
  KEY `user_id` (`user_id`),
  CONSTRAINT `api_keys_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
  CONSTRAINT `api_keys_chk_1` CHECK ((`credit_limit` > 0)),
  CONSTRAINT `api_keys_chk_2` CHECK ((`spent` >= 0)),
  CONSTRAINT `api_keys_chk_3` CHECK ((`reserved` >= 0)),
  CONSTRAINT `api_keys_chk_4` CHECK ((`credit_limit` >= (`spent` + `reserved`)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `api_requests` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `user_id` bigint unsigned NOT NULL,
  `key_id` bigint unsigned NOT NULL,
  `request_id` varchar(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  `request_digest` binary(32) NOT NULL,
  `model_id` bigint unsigned NOT NULL,
  `channel_id` bigint unsigned NOT NULL,
  `price_id` bigint unsigned NOT NULL,
  `input_price` decimal(20,8) NOT NULL,
  `output_price` decimal(20,8) NOT NULL,
  `multiplier` decimal(12,6) NOT NULL,
  `input_tokens` int unsigned DEFAULT NULL,
  `output_tokens` int unsigned DEFAULT NULL,
  `reserve_amount` decimal(20,4) NOT NULL,
  `charge` decimal(20,4) NOT NULL DEFAULT '0.0000',
  `status` enum('reserved','dispatching','review','settled','failed') NOT NULL DEFAULT 'reserved',
  `upstream_status` enum('success','failure') DEFAULT NULL,
  `scenario` enum('success','failure','timeout','missing_usage','overrun') NOT NULL,
  `ip_address` varchar(45) DEFAULT NULL,
  `latency_ms` int unsigned DEFAULT NULL,
  `error_code` varchar(48) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `resolved_at` datetime(6) DEFAULT NULL,
  `dispatch_mode` enum('mock','upstream') NOT NULL DEFAULT 'mock',
  PRIMARY KEY (`id`),
  UNIQUE KEY `user_id` (`user_id`,`request_id`),
  KEY `ix_request_time` (`created_at`,`id`),
  KEY `ix_user_time` (`user_id`,`created_at`,`id`),
  KEY `ix_key_time` (`key_id`,`created_at`,`id`),
  KEY `ix_channel_time` (`channel_id`,`created_at`,`id`),
  KEY `ix_model_time` (`model_id`,`created_at`,`id`),
  KEY `ix_status_time` (`status`,`created_at`,`id`),
  KEY `key_id` (`key_id`,`user_id`),
  KEY `channel_id` (`channel_id`,`model_id`),
  KEY `price_id` (`price_id`),
  CONSTRAINT `api_requests_ibfk_1` FOREIGN KEY (`key_id`, `user_id`) REFERENCES `api_keys` (`id`, `user_id`),
  CONSTRAINT `api_requests_ibfk_2` FOREIGN KEY (`channel_id`, `model_id`) REFERENCES `channel_models` (`channel_id`, `model_id`),
  CONSTRAINT `api_requests_ibfk_3` FOREIGN KEY (`price_id`) REFERENCES `group_model_prices` (`id`),
  CONSTRAINT `api_requests_chk_1` CHECK ((`input_price` >= 0)),
  CONSTRAINT `api_requests_chk_2` CHECK ((`output_price` >= 0)),
  CONSTRAINT `api_requests_chk_3` CHECK ((`multiplier` > 0)),
  CONSTRAINT `api_requests_chk_4` CHECK ((`reserve_amount` >= 0)),
  CONSTRAINT `api_requests_chk_5` CHECK ((`charge` >= 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `channel_models` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `channel_id` bigint unsigned NOT NULL,
  `model_id` bigint unsigned NOT NULL,
  `upstream_model` varchar(100) NOT NULL,
  `active` tinyint(1) NOT NULL DEFAULT '1',
  PRIMARY KEY (`id`),
  UNIQUE KEY `channel_id` (`channel_id`,`model_id`),
  KEY `ix_channel_model_lookup` (`model_id`,`active`),
  CONSTRAINT `channel_models_ibfk_1` FOREIGN KEY (`channel_id`) REFERENCES `channels` (`id`),
  CONSTRAINT `channel_models_ibfk_2` FOREIGN KEY (`model_id`) REFERENCES `models` (`id`)
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `channels` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `code` varchar(48) NOT NULL,
  `name` varchar(100) NOT NULL,
  `provider` varchar(40) NOT NULL,
  `endpoint` varchar(255) NOT NULL,
  `secret_ref` varchar(100) DEFAULT NULL,
  `priority` int unsigned NOT NULL DEFAULT '100',
  `quota_hint` decimal(20,4) DEFAULT NULL,
  `status` enum('enabled','disabled','faulted') NOT NULL DEFAULT 'enabled',
  `scenario` enum('success','failure','timeout','missing_usage','overrun') NOT NULL DEFAULT 'success',
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `code` (`code`),
  CONSTRAINT `channels_chk_1` CHECK ((`quota_hint` >= 0))
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `demo_dispatches` (
  `request_pk` bigint unsigned NOT NULL,
  `status` enum('success','failure','unknown') NOT NULL,
  `input_tokens` int unsigned DEFAULT NULL,
  `output_tokens` int unsigned DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`request_pk`),
  CONSTRAINT `demo_dispatches_ibfk_1` FOREIGN KEY (`request_pk`) REFERENCES `api_requests` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `group_model_prices` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `group_id` bigint unsigned NOT NULL,
  `model_id` bigint unsigned NOT NULL,
  `version` int unsigned NOT NULL,
  `allowed` tinyint(1) NOT NULL,
  `input_price` decimal(20,8) NOT NULL,
  `output_price` decimal(20,8) NOT NULL,
  `multiplier` decimal(12,6) NOT NULL,
  `published_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `group_id` (`group_id`,`model_id`,`version`),
  KEY `model_id` (`model_id`),
  CONSTRAINT `group_model_prices_ibfk_1` FOREIGN KEY (`group_id`) REFERENCES `user_groups` (`id`),
  CONSTRAINT `group_model_prices_ibfk_2` FOREIGN KEY (`model_id`) REFERENCES `models` (`id`),
  CONSTRAINT `group_model_prices_chk_1` CHECK ((`version` > 0)),
  CONSTRAINT `group_model_prices_chk_2` CHECK ((`input_price` >= 0)),
  CONSTRAINT `group_model_prices_chk_3` CHECK ((`output_price` >= 0)),
  CONSTRAINT `group_model_prices_chk_4` CHECK ((`multiplier` > 0))
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `models` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `code` varchar(64) NOT NULL,
  `name` varchar(100) NOT NULL,
  `kind` enum('chat','embedding','image') NOT NULL DEFAULT 'chat',
  `context_length` int unsigned NOT NULL,
  `active` tinyint(1) NOT NULL DEFAULT '1',
  PRIMARY KEY (`id`),
  UNIQUE KEY `code` (`code`),
  CONSTRAINT `models_chk_1` CHECK ((`context_length` > 0))
) ENGINE=InnoDB AUTO_INCREMENT=2 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `operation_logs` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `actor_id` bigint unsigned NOT NULL,
  `action` varchar(48) NOT NULL,
  `object_type` varchar(32) NOT NULL,
  `object_id` bigint unsigned NOT NULL,
  `reason` varchar(255) NOT NULL DEFAULT '',
  `result` varchar(24) NOT NULL DEFAULT 'success',
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  KEY `ix_log_time` (`created_at`,`id`),
  KEY `actor_id` (`actor_id`),
  CONSTRAINT `operation_logs_ibfk_1` FOREIGN KEY (`actor_id`) REFERENCES `users` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `quota_ledger` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `user_id` bigint unsigned NOT NULL,
  `event_key` varchar(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  `kind` enum('recharge','redeem','adjust','charge','refund') NOT NULL,
  `delta` decimal(20,4) NOT NULL,
  `balance_before` decimal(20,4) NOT NULL,
  `balance_after` decimal(20,4) NOT NULL,
  `request_pk` bigint unsigned DEFAULT NULL,
  `operator_id` bigint unsigned DEFAULT NULL,
  `note` varchar(255) NOT NULL DEFAULT '',
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `event_key` (`event_key`),
  KEY `ix_ledger_user_time` (`user_id`,`created_at`,`id`),
  KEY `ix_ledger_time` (`created_at`,`id`),
  KEY `request_pk` (`request_pk`),
  KEY `operator_id` (`operator_id`),
  CONSTRAINT `quota_ledger_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
  CONSTRAINT `quota_ledger_ibfk_2` FOREIGN KEY (`request_pk`) REFERENCES `api_requests` (`id`),
  CONSTRAINT `quota_ledger_ibfk_3` FOREIGN KEY (`operator_id`) REFERENCES `users` (`id`),
  CONSTRAINT `quota_ledger_chk_1` CHECK ((`balance_before` >= 0)),
  CONSTRAINT `quota_ledger_chk_2` CHECK ((`balance_after` >= 0)),
  CONSTRAINT `quota_ledger_chk_3` CHECK ((`balance_after` = (`balance_before` + `delta`)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `recharge_orders` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `order_no` char(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  `user_id` bigint unsigned NOT NULL,
  `amount` decimal(20,4) NOT NULL,
  `status` enum('pending','approved','rejected') NOT NULL DEFAULT 'pending',
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `processed_at` datetime(6) DEFAULT NULL,
  `operator_id` bigint unsigned DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `order_no` (`order_no`),
  KEY `user_id` (`user_id`),
  KEY `operator_id` (`operator_id`),
  CONSTRAINT `recharge_orders_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
  CONSTRAINT `recharge_orders_ibfk_2` FOREIGN KEY (`operator_id`) REFERENCES `users` (`id`),
  CONSTRAINT `recharge_orders_chk_1` CHECK ((`amount` > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `redeem_codes` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `digest` binary(32) NOT NULL,
  `code_prefix` varchar(16) NOT NULL,
  `amount` decimal(20,4) NOT NULL,
  `created_by` bigint unsigned NOT NULL,
  `redeemed_by` bigint unsigned DEFAULT NULL,
  `redeemed_at` datetime(6) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `digest` (`digest`),
  KEY `created_by` (`created_by`),
  KEY `redeemed_by` (`redeemed_by`),
  CONSTRAINT `redeem_codes_ibfk_1` FOREIGN KEY (`created_by`) REFERENCES `users` (`id`),
  CONSTRAINT `redeem_codes_ibfk_2` FOREIGN KEY (`redeemed_by`) REFERENCES `users` (`id`),
  CONSTRAINT `redeem_codes_chk_1` CHECK ((`amount` > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `roles` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `code` varchar(32) NOT NULL,
  `name` varchar(80) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `code` (`code`)
) ENGINE=InnoDB AUTO_INCREMENT=5 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `upstream_dispatches` (
  `request_pk` bigint unsigned NOT NULL,
  `status` enum('in_flight','success','failure','unknown') NOT NULL,
  `input_tokens` int unsigned DEFAULT NULL,
  `output_tokens` int unsigned DEFAULT NULL,
  `error_code` varchar(48) DEFAULT NULL,
  `started_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `expires_at` datetime(6) NOT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`request_pk`),
  CONSTRAINT `upstream_dispatches_ibfk_1` FOREIGN KEY (`request_pk`) REFERENCES `api_requests` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `user_groups` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `code` varchar(32) NOT NULL,
  `name` varchar(80) NOT NULL,
  `max_balance` decimal(20,4) NOT NULL,
  `active` tinyint(1) NOT NULL DEFAULT '1',
  PRIMARY KEY (`id`),
  UNIQUE KEY `code` (`code`),
  CONSTRAINT `user_groups_chk_1` CHECK ((`max_balance` >= 0))
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `users` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `username` varchar(48) NOT NULL,
  `email` varchar(254) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `nickname` varchar(80) NOT NULL,
  `phone` varchar(32) DEFAULT NULL,
  `role_id` bigint unsigned NOT NULL,
  `group_id` bigint unsigned NOT NULL,
  `status` enum('active','restricted','banned') NOT NULL DEFAULT 'active',
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `last_login_at` datetime(6) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `username` (`username`),
  UNIQUE KEY `email` (`email`),
  KEY `role_id` (`role_id`),
  KEY `group_id` (`group_id`),
  CONSTRAINT `users_ibfk_1` FOREIGN KEY (`role_id`) REFERENCES `roles` (`id`),
  CONSTRAINT `users_ibfk_2` FOREIGN KEY (`group_id`) REFERENCES `user_groups` (`id`)
) ENGINE=InnoDB AUTO_INCREMENT=6 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `wallets` (
  `user_id` bigint unsigned NOT NULL,
  `credited` decimal(20,4) NOT NULL DEFAULT '0.0000',
  `spent` decimal(20,4) NOT NULL DEFAULT '0.0000',
  `reserved` decimal(20,4) NOT NULL DEFAULT '0.0000',
  PRIMARY KEY (`user_id`),
  CONSTRAINT `wallets_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `users` (`id`),
  CONSTRAINT `wallets_chk_1` CHECK ((`credited` >= 0)),
  CONSTRAINT `wallets_chk_2` CHECK ((`spent` >= 0)),
  CONSTRAINT `wallets_chk_3` CHECK ((`reserved` >= 0)),
  CONSTRAINT `wallets_chk_4` CHECK ((`credited` >= (`spent` + `reserved`)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;
