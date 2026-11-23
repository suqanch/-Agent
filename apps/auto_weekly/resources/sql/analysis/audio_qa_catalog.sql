-- Directory only. Account membership is NOT proof of exclusive tenant ownership.
SELECT q.account_id, q.stat_date, q.industry, q.first_category, q.question,
       COUNT(*) AS result_rows
FROM audio_analysis_qa_results q
WHERE q.stat_date>=%s AND q.stat_date<%s
  AND EXISTS (SELECT 1 FROM call_record_analyze_result m
              WHERE {scope} AND m.account_id=q.account_id)
GROUP BY q.account_id, q.stat_date, q.industry, q.first_category, q.question
ORDER BY q.account_id, q.stat_date, q.first_category, q.question
