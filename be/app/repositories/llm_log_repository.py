# Tầng repository: ghi và đọc log gọi LLM (văn bản + số), không có cột ảnh.
def insert(connection, source, mode, question, answer, status, provider=None, model=None,
           input_tokens=0, output_tokens=0, image_tokens=0, latency_ms=None, cost_usd=None, session_id=None):
    return connection.execute(
        "INSERT INTO llm_call_logs (occurred_at, call_source, learning_mode, question_text, answer_text, call_status, "
        "provider_name, model_name, input_tokens, output_tokens, image_tokens, latency_ms, cost_usd, session_id) "
        "VALUES (clock_timestamp(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING llm_log_id",
        (source, mode, question, answer, status, provider, model,
         input_tokens, output_tokens, image_tokens, latency_ms, cost_usd, session_id),
    ).fetchone()["llm_log_id"]


def conversation_history(connection, session_id):
    """Năm lượt thành công gần nhất của một phiên, trả theo thứ tự cũ → mới."""
    return connection.execute(
        "SELECT question, answer FROM ("
        "SELECT llm_log_id, question_text AS question, answer_text AS answer FROM llm_call_logs "
        "WHERE session_id = %s AND call_status = 'ok' "
        "AND occurred_at >= clock_timestamp() - INTERVAL '30 minutes' "
        "ORDER BY llm_log_id DESC LIMIT 5"
        ") AS recent ORDER BY llm_log_id ASC",
        (session_id,),
    ).fetchall()


def latest(connection, limit, offset):
    return connection.execute(
        "SELECT llm_log_id AS id, occurred_at AS timestamp, learning_mode AS mode, question_text AS question, "
        "answer_text AS answer, call_status AS status, provider_name AS provider, model_name AS model, "
        "input_tokens, output_tokens, image_tokens, latency_ms, cost_usd "
        "FROM llm_call_logs ORDER BY llm_log_id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()
