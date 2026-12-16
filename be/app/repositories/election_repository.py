# Tầng repository: bầu chọn ban cán sự lớp (cuộc bầu chọn, chức danh, phiếu bầu).
# Phiếu chỉ được tính khi cả người bầu và ứng viên VẪN đang trong lớp (bé rời lớp thì phiếu liên quan không tính).
_ELECTION = ("e.election_id AS id, e.class_id, c.class_name, e.title, e.status, e.created_at, e.closed_at "
             "FROM elections e JOIN classes c ON c.class_id = e.class_id")
_IN_CLASS = ("EXISTS (SELECT 1 FROM class_students cs WHERE cs.class_id = e.class_id AND cs.student_id = v.voter_student_id) "
             "AND EXISTS (SELECT 1 FROM class_students cs WHERE cs.class_id = e.class_id "
             "AND cs.student_id = v.candidate_student_id)")
_VOTES = ("FROM election_votes v JOIN election_positions p ON p.position_id = v.position_id "
          "JOIN elections e ON e.election_id = p.election_id")


def insert_election(connection, class_id, title):
    return connection.execute("INSERT INTO elections (class_id, title) VALUES (%s, %s) RETURNING election_id",
                              (class_id, title)).fetchone()["election_id"]


def get_election(connection, election_id):
    return connection.execute(f"SELECT {_ELECTION} WHERE e.election_id = %s", (election_id,)).fetchone()


def elections_of_class(connection, class_id):
    return connection.execute(f"SELECT {_ELECTION} WHERE e.class_id = %s ORDER BY e.election_id DESC",
                              (class_id,)).fetchall()


def elections_of_student(connection, student_id):
    return connection.execute(
        f"SELECT {_ELECTION} WHERE e.class_id IN (SELECT class_id FROM class_students WHERE student_id = %s) "
        "ORDER BY e.election_id DESC", (student_id,),
    ).fetchall()


def set_status(connection, election_id, status):
    connection.execute(
        "UPDATE elections SET status = %s, closed_at = CASE WHEN %s = 'closed' THEN CURRENT_TIMESTAMP END "
        "WHERE election_id = %s", (status, status, election_id))


def delete_election(connection, election_id):
    connection.execute("DELETE FROM elections WHERE election_id = %s", (election_id,))


# ── Chức danh ──────────────────────────────────────────────────────────────
def position_name_taken(connection, election_id, name):
    return connection.execute(
        "SELECT 1 AS ok FROM election_positions WHERE election_id = %s AND lower(name) = lower(%s)",
        (election_id, name)).fetchone() is not None


def insert_position(connection, election_id, name):
    connection.execute(
        "INSERT INTO election_positions (election_id, name, sort_order) "
        "VALUES (%s, %s, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM election_positions WHERE election_id = %s))",
        (election_id, name, election_id))


def get_position(connection, position_id):
    return connection.execute("SELECT position_id AS id, election_id, name FROM election_positions WHERE position_id = %s",
                              (position_id,)).fetchone()


def count_positions(connection, election_id):
    return connection.execute("SELECT COUNT(*) AS n FROM election_positions WHERE election_id = %s",
                              (election_id,)).fetchone()["n"]


def delete_position(connection, position_id):
    connection.execute("DELETE FROM election_positions WHERE position_id = %s", (position_id,))


def positions_of(connection, election_ids):
    return connection.execute(
        "SELECT position_id AS id, election_id, name FROM election_positions WHERE election_id = ANY(%s) "
        "ORDER BY sort_order, position_id", (list(election_ids),)).fetchall()


# ── Ứng viên & phiếu ───────────────────────────────────────────────────────
def candidates_of(connection, class_ids):
    return connection.execute(
        "SELECT cs.class_id, s.student_id AS id, s.nickname FROM class_students cs "
        "JOIN students s ON s.student_id = cs.student_id WHERE cs.class_id = ANY(%s) ORDER BY s.nickname, s.student_id",
        (list(class_ids),)).fetchall()


def in_class(connection, class_id, student_id):
    return connection.execute("SELECT 1 AS ok FROM class_students WHERE class_id = %s AND student_id = %s",
                              (class_id, student_id)).fetchone() is not None


def tallies(connection, election_ids):
    return connection.execute(
        f"SELECT v.position_id, v.candidate_student_id AS candidate_id, COUNT(*) AS votes {_VOTES} "
        f"WHERE e.election_id = ANY(%s) AND {_IN_CLASS} GROUP BY v.position_id, v.candidate_student_id",
        (list(election_ids),)).fetchall()


def voted_counts(connection, election_ids):
    return connection.execute(
        f"SELECT e.election_id, COUNT(DISTINCT v.voter_student_id) AS n {_VOTES} "
        f"WHERE e.election_id = ANY(%s) AND {_IN_CLASS} GROUP BY e.election_id",
        (list(election_ids),)).fetchall()


def votes_of_voter(connection, student_id, election_ids):
    return connection.execute(
        f"SELECT v.position_id, v.candidate_student_id AS candidate_id {_VOTES} "
        "WHERE v.voter_student_id = %s AND e.election_id = ANY(%s)", (student_id, list(election_ids))).fetchall()


def save_vote(connection, position_id, voter_id, candidate_id):
    connection.execute(
        "INSERT INTO election_votes (position_id, voter_student_id, candidate_student_id) VALUES (%s, %s, %s) "
        "ON CONFLICT (position_id, voter_student_id) "
        "DO UPDATE SET candidate_student_id = EXCLUDED.candidate_student_id, voted_at = CURRENT_TIMESTAMP",
        (position_id, voter_id, candidate_id))


def delete_vote(connection, position_id, voter_id):
    connection.execute("DELETE FROM election_votes WHERE position_id = %s AND voter_student_id = %s",
                       (position_id, voter_id))
