SELECT w.user_id, w.credited - w.spent AS book_balance,
       COALESCE(SUM(l.delta), 0) AS ledger_balance
FROM wallets AS w
LEFT JOIN quota_ledger AS l ON l.user_id = w.user_id
GROUP BY w.user_id, w.credited, w.spent
HAVING book_balance <> ledger_balance;

SELECT w.user_id, w.reserved, COALESCE(SUM(a.reserve_amount), 0) AS pending_reserve
FROM wallets AS w
LEFT JOIN api_requests AS a ON a.user_id = w.user_id
    AND a.status IN ('reserved', 'dispatching', 'review')
GROUP BY w.user_id, w.reserved
HAVING reserved <> pending_reserve;

SELECT status, COUNT(*) AS calls, COALESCE(SUM(input_tokens), 0) AS input_tokens,
       COALESCE(SUM(output_tokens), 0) AS output_tokens, COALESCE(SUM(charge), 0) AS gross_charge
FROM api_requests
WHERE created_at >= UTC_TIMESTAMP() - INTERVAL 30 DAY
GROUP BY status;
