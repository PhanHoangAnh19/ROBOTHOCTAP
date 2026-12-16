# Tầng service: bầu chọn ban cán sự lớp.
# - Giáo viên của lớp: tạo / đóng / mở lại / xóa cuộc bầu chọn, thêm / xóa chức danh; xem số phiếu.
# - Admin: chỉ xem. Phụ huynh: bỏ phiếu thay con (bé phải đang trong lớp), xem kết quả khi đã đóng.
# - Phiếu kín: không API nào trả về "bé nào bầu cho ai", trừ phiếu của chính con mình.
from collections import defaultdict

from app.common.exceptions import BusinessError
from app.repositories import announcement_repository, election_repository as repo
from app.services.family_service import _NOT_FOUND, _own_class, _own_student

DEFAULT_POSITIONS = ("Lớp trưởng", "Lớp phó học tập", "Lớp phó văn thể mỹ")


def _build(connection, rows, voter_id=None):
    """Ghép chức danh, ứng viên, số phiếu. voter_id = bé của phụ huynh (ẩn kết quả khi còn mở, kèm phiếu của bé)."""
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    positions = defaultdict(list)
    for p in repo.positions_of(connection, ids):
        positions[p["election_id"]].append(p)
    candidates = defaultdict(list)
    for c in repo.candidates_of(connection, {r["class_id"] for r in rows}):
        candidates[c["class_id"]].append({"id": c["id"], "nickname": c["nickname"]})
    votes = {(t["position_id"], t["candidate_id"]): t["votes"] for t in repo.tallies(connection, ids)}
    voted = {v["election_id"]: v["n"] for v in repo.voted_counts(connection, ids)}
    mine = ({v["position_id"]: v["candidate_id"] for v in repo.votes_of_voter(connection, voter_id, ids)}
            if voter_id else {})

    out = []
    for r in rows:
        show = voter_id is None or r["status"] == "closed"
        cands = candidates[r["class_id"]]
        items = []
        for p in positions[r["id"]]:
            results = None
            if show:
                results = sorted(({**c, "votes": votes.get((p["id"], c["id"]), 0)} for c in cands),
                                 key=lambda x: (-x["votes"], x["nickname"].lower()))
            items.append({"id": p["id"], "name": p["name"], "results": results, "my_vote": mine.get(p["id"])})
        out.append({**{k: r[k] for k in ("id", "class_id", "class_name", "title", "status", "created_at", "closed_at")},
                    "voter_count": len(cands), "voted_count": voted.get(r["id"], 0),
                    "candidates": cands, "positions": items})
    return out


def _clean_names(names):
    seen, out = set(), []
    for name in names:
        name = " ".join(name.split())
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    if not out:
        raise BusinessError("invalid", "Cần ít nhất một chức danh")
    return out


# ── Giáo viên / admin ───────────────────────────────────────────────────────
def class_elections(connection, session, class_id):
    _own_class(connection, session, class_id)
    return _build(connection, repo.elections_of_class(connection, class_id))


def _own_election(connection, session, election_id):
    row = repo.get_election(connection, election_id)
    if not row:
        raise BusinessError("not_found", _NOT_FOUND)
    _own_class(connection, session, row["class_id"], manage=True)
    return row


def _one(connection, election_id):
    return _build(connection, [repo.get_election(connection, election_id)])[0]


def create_election(connection, session, class_id, data):
    _own_class(connection, session, class_id, manage=True)
    names = _clean_names(data.get("positions") or DEFAULT_POSITIONS)
    election_id = repo.insert_election(connection, class_id, " ".join(data["title"].split()))
    for name in names:
        repo.insert_position(connection, election_id, name)
    election = _one(connection, election_id)
    # Báo cho phụ huynh trong lớp (hiện chấm đỏ ở mục Thông báo) để vào bầu thay con
    announcement_repository.insert(connection, session["account_id"], {
        "audience": "lop", "class_id": class_id, "student_id": None, "category": "khac", "absent_date": None,
        "title": f"Lớp {election['class_name']}: {election['title']}"[:120],
        "body": "Phụ huynh vào mục \"Con của tôi\" → tab \"Bầu chọn\" để bầu thay con: "
                + ", ".join(p["name"] for p in election["positions"]) + ".",
    })
    return election


def add_position(connection, session, election_id, name):
    _own_election(connection, session, election_id)
    name = _clean_names([name])[0]
    if repo.position_name_taken(connection, election_id, name):
        raise BusinessError("conflict", "Chức danh này đã có")
    repo.insert_position(connection, election_id, name)
    return _one(connection, election_id)


def delete_position(connection, session, election_id, position_id):
    _own_election(connection, session, election_id)
    position = repo.get_position(connection, position_id)
    if not position or position["election_id"] != election_id:
        raise BusinessError("not_found", _NOT_FOUND)
    if repo.count_positions(connection, election_id) <= 1:
        raise BusinessError("invalid", "Cần giữ lại ít nhất một chức danh")
    repo.delete_position(connection, position_id)
    return _one(connection, election_id)


def set_status(connection, session, election_id, status):
    _own_election(connection, session, election_id)
    repo.set_status(connection, election_id, status)
    return _one(connection, election_id)


def delete_election(connection, session, election_id):
    _own_election(connection, session, election_id)
    repo.delete_election(connection, election_id)
    return {"status": "ok"}


# ── Phụ huynh ──────────────────────────────────────────────────────────────
def student_elections(connection, session, student_id):
    _own_student(connection, session, student_id)
    return _build(connection, repo.elections_of_student(connection, student_id), voter_id=student_id)


def vote(connection, session, student_id, election_id, position_id, candidate_id):
    _own_student(connection, session, student_id)
    election = repo.get_election(connection, election_id)
    position = repo.get_position(connection, position_id)
    if (not election or not repo.in_class(connection, election["class_id"], student_id)
            or not position or position["election_id"] != election_id):
        raise BusinessError("not_found", _NOT_FOUND)
    if election["status"] != "open":
        raise BusinessError("conflict", "Cuộc bầu chọn đã kết thúc")
    if candidate_id is None:
        repo.delete_vote(connection, position_id, student_id)
    elif repo.in_class(connection, election["class_id"], candidate_id):
        repo.save_vote(connection, position_id, student_id, candidate_id)
    else:
        raise BusinessError("not_found", "Bạn được bầu không có trong lớp")
    return _build(connection, [election], voter_id=student_id)[0]
