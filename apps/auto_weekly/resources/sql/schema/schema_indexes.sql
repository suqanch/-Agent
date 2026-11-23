SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME, SEQ_IN_INDEX
FROM information_schema.statistics
WHERE table_schema=%s AND table_name=%s
ORDER BY INDEX_NAME, SEQ_IN_INDEX
