# Tầng kiểm thử: phụ huynh gắn con (biệt danh) với robot bằng mã ghép, vào lớp bằng mã lớp;
# giáo viên chỉ thấy bé trong lớp mình; sự kiện robot gửi bằng token được gắn đúng bé.
import secrets

from app.services.auth_service import seed_admin


def login_as(client, db, role):
    username = f"{role}_" + secrets.token_hex(6)
    password = secrets.token_urlsafe(16)
    seed_admin(db, username, password, role)
    tokens = client.post("/api/v1/auth/login", json={"username": username, "password": password}).json()
    return {"Authorization": "Bearer " + tokens["access_token"]}


def make_robot(client, admin_headers):
    robot = client.post("/api/v1/devices", headers=admin_headers, json={"name": "Robot " + secrets.token_hex(3)}).json()
    token = client.post(f"/api/v1/devices/{robot['id']}/token", headers=admin_headers).json()["token"]
    return robot, {"Authorization": "Bearer " + token}


def test_parent_creates_child_pairs_robot_and_joins_class(client, db, admin):
    admin_h, _ = admin
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")

    # Hồ sơ con: chỉ biệt danh + khối lớp, cấm trường lạ (vd tên thật / ảnh)
    assert client.post("/api/v1/students", headers=parent, json={"nickname": "Bin", "grade": 3, "photo": "x"}).status_code == 422
    assert client.post("/api/v1/students", headers=parent, json={"nickname": "Bin", "grade": 6}).status_code == 422
    assert client.post("/api/v1/students", headers=teacher, json={"nickname": "Bin", "grade": 3}).status_code == 403
    child = client.post("/api/v1/students", headers=parent, json={"nickname": " Bin ", "grade": 3}).json()
    assert child["nickname"] == "Bin" and child["robot"] is None and child["classes"] == []

    # Phụ huynh khác không thấy / không sửa được (404, không lộ sự tồn tại)
    assert client.get("/api/v1/students", headers=other_parent).json() == []
    assert client.put(f"/api/v1/students/{child['id']}", headers=other_parent,
                      json={"nickname": "X", "grade": 1}).status_code == 404

    # Ghép robot bằng mã ghép (admin thấy mã ở danh sách robot), không phân biệt hoa thường / gạch nối
    robot, robot_h = make_robot(client, admin_h)
    code = client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["pair_code"]
    assert len(code) == 8
    assert client.post(f"/api/v1/students/{child['id']}/robot", headers=parent,
                       json={"pair_code": "ZZZZ0000"}).status_code == 400
    linked = client.post(f"/api/v1/students/{child['id']}/robot", headers=parent,
                         json={"pair_code": code[:4].lower() + "-" + code[4:]}).json()
    assert linked["robot"]["id"] == robot["id"]
    assert client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["student_nickname"] == "Bin"

    # Robot đã ghép với bé khác -> 409
    other_child = client.post("/api/v1/students", headers=other_parent, json={"nickname": "Na", "grade": 2}).json()
    assert client.post(f"/api/v1/students/{other_child['id']}/robot", headers=other_parent,
                       json={"pair_code": code}).status_code == 409

    # Giáo viên tạo lớp, phụ huynh dùng mã lớp cho con vào lớp
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "3A"}).json()
    assert len(klass["join_code"]) == 6 and klass["student_count"] == 0
    assert client.post("/api/v1/classes", headers=parent, json={"name": "3A"}).status_code == 403
    assert client.get("/api/v1/students", headers=teacher).json() == []
    assert client.post(f"/api/v1/students/{child['id']}/classes", headers=parent,
                       json={"join_code": "NOPE99"}).status_code == 400
    joined = client.post(f"/api/v1/students/{child['id']}/classes", headers=parent,
                         json={"join_code": klass["join_code"].lower()}).json()
    assert joined["classes"] == [{"id": klass["id"], "name": "3A"}]

    # Giáo viên chỉ thấy bé trong lớp mình; giáo viên khác không thấy, không mở được lớp
    assert [s["nickname"] for s in client.get("/api/v1/students", headers=teacher).json()] == ["Bin"]
    assert client.get("/api/v1/students", headers=other_teacher).json() == []
    assert client.get(f"/api/v1/classes/{klass['id']}/students", headers=other_teacher).status_code == 404
    assert client.get("/api/v1/classes", headers=teacher).json()[0]["student_count"] == 1

    # Robot gửi sự kiện bằng token -> gắn với bé; sự kiện cũ không token không gắn ai
    assert client.post("/api/v1/sensor-event", headers=robot_h,
                       json={"event_type": "TU_THE_CO", "detail": "Gập cổ"}).status_code == 200
    assert client.post("/sensor-event", json={"event_type": "TU_THE_CO", "detail": "Không token"}).status_code == 200
    for headers in (parent, teacher):
        data = client.get("/api/v1/student-events", headers=headers).json()
        assert [e["detail"] for e in data["events"]] == ["Gập cổ"]
        assert data["events"][0]["student_nickname"] == "Bin" and data["summary"]["posture_warnings"] == 1
    for headers in (other_parent, other_teacher):
        assert client.get("/api/v1/student-events", headers=headers).json()["events"] == []
    assert client.get(f"/api/v1/student-events?student_id={child['id']}",
                      headers=other_parent).json()["events"] == []

    # Đổi mã lớp: mã cũ hết hiệu lực
    renewed = client.post(f"/api/v1/classes/{klass['id']}/code", headers=teacher).json()
    assert renewed["join_code"] != klass["join_code"]
    assert client.post(f"/api/v1/students/{other_child['id']}/classes", headers=other_parent,
                       json={"join_code": klass["join_code"]}).status_code == 400

    # Giáo viên xóa bé khỏi lớp; phụ huynh bỏ ghép robot rồi xóa hồ sơ
    assert client.delete(f"/api/v1/students/{child['id']}/classes/{klass['id']}", headers=other_teacher).status_code == 404
    assert client.delete(f"/api/v1/students/{child['id']}/classes/{klass['id']}", headers=teacher).status_code == 200
    assert client.get("/api/v1/students", headers=teacher).json() == []
    assert client.delete(f"/api/v1/students/{child['id']}/robot", headers=parent).json()["robot"] is None
    assert client.delete(f"/api/v1/students/{child['id']}", headers=other_parent).status_code == 404
    assert client.delete(f"/api/v1/students/{child['id']}", headers=parent).status_code == 200
    assert client.get("/api/v1/students", headers=parent).json() == []


def test_family_endpoints_require_login(client):
    assert client.get("/api/v1/students").status_code == 401
    assert client.get("/api/v1/classes").status_code == 401
    assert client.get("/api/v1/student-events").status_code == 401


def test_admin_views_classes_but_cannot_change_them(client, db, admin):
    admin_h, _ = admin
    teacher, parent = login_as(client, db, "giao_vien"), login_as(client, db, "phu_huynh")
    assert client.post("/api/v1/classes", headers=admin_h, json={"name": "4B"}).status_code == 403
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "4B"}).json()
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Su", "grade": 4}).json()
    client.post(f"/api/v1/students/{child['id']}/classes", headers=parent, json={"join_code": klass["join_code"]})

    assert any(c["id"] == klass["id"] for c in client.get("/api/v1/classes", headers=admin_h).json())
    assert [s["nickname"] for s in client.get(f"/api/v1/classes/{klass['id']}/students", headers=admin_h).json()] == ["Su"]
    assert client.get(f"/api/v1/classes/{klass['id']}/homework", headers=admin_h).status_code == 200
    assert client.post(f"/api/v1/classes/{klass['id']}/code", headers=admin_h).status_code == 403
    assert client.delete(f"/api/v1/classes/{klass['id']}", headers=admin_h).status_code == 403
    assert client.delete(f"/api/v1/students/{child['id']}/classes/{klass['id']}", headers=admin_h).status_code == 403
    assert client.post(f"/api/v1/classes/{klass['id']}/homework", headers=admin_h, json={"title": "x"}).status_code == 403
    assert client.get("/api/v1/classes", headers=teacher).json()[0]["student_count"] == 1


def test_homework_text_submission_and_teacher_review(client, db):
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "2C"}).json()
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Mít", "grade": 2}).json()
    hw_url = f"/api/v1/classes/{klass['id']}/homework"
    child_hw = f"/api/v1/students/{child['id']}/homework"

    # Đề bài: chữ + link tài liệu; không nhận ảnh, link phải http(s)
    assert client.post(hw_url, headers=teacher, json={"title": "Ảnh", "description": "data:image/png;base64,AAAA"}).status_code == 422
    assert client.post(hw_url, headers=teacher, json={"title": "Bài 1", "resource_url": "javascript:alert(1)"}).status_code == 422
    assert client.post(hw_url, headers=teacher, json={"title": "Bài 1", "image": "x"}).status_code == 422
    assert client.post(hw_url, headers=other_teacher, json={"title": "Bài 1"}).status_code == 404
    hw = client.post(hw_url, headers=teacher, json={
        "title": " So sánh ", "description": "Điền dấu <, >, =", "resource_url": "https://example.edu/de-1",
        "due_date": "2026-12-20"}).json()
    assert hw["title"] == "So sánh" and hw["resource_url"] == "https://example.edu/de-1" and hw["submissions"] == []
    submit = f"{child_hw}/{hw['id']}"

    # Chưa vào lớp -> chưa có bài, không nộp được
    assert client.get(child_hw, headers=parent).json() == []
    assert client.put(submit, headers=parent, json={"answer": "5 < 8"}).status_code == 404
    client.post(f"/api/v1/students/{child['id']}/classes", headers=parent, json={"join_code": klass["join_code"]})
    item = client.get(child_hw, headers=parent).json()[0]
    assert (item["status"], item["answer"], item["class_name"]) == ("todo", "", "2C")

    # Nộp: bắt buộc có chữ, không nhận ảnh; người khác không nộp thay được
    assert client.put(submit, headers=parent, json={"answer": "   "}).status_code == 422
    assert client.put(submit, headers=parent, json={"answer": "data:image/jpeg;base64,/9j/"}).status_code == 422
    assert client.put(submit, headers=parent, json={"answer": "x", "image": "abc"}).status_code == 422
    assert client.put(submit, headers=other_parent, json={"answer": "5 < 8"}).status_code == 404
    assert client.put(submit, headers=teacher, json={"answer": "5 < 8"}).status_code == 403
    assert client.put(submit, headers=parent, json={"answer": "5 < 8"}).status_code == 200
    assert client.put(submit, headers=parent, json={"answer": " 5 < 8, 9 > 4 "}).status_code == 200  # nộp lại
    item = client.get(child_hw, headers=parent).json()[0]
    assert (item["status"], item["answer"]) == ("submitted", "5 < 8, 9 > 4")

    # Giáo viên xem bài nộp và nhận xét; sau khi nhận xét phụ huynh không sửa / rút được nữa
    sub = client.get(hw_url, headers=teacher).json()[0]["submissions"]
    assert [(x["nickname"], x["answer"], x["feedback"]) for x in sub] == [("Mít", "5 < 8, 9 > 4", None)]
    review = f"/api/v1/homework/{hw['id']}/submissions/{child['id']}"
    assert client.put(review, headers=other_teacher, json={"feedback": "Tốt"}).status_code == 404
    assert client.put(review, headers=parent, json={"feedback": "Tốt"}).status_code == 403
    reviewed = client.put(review, headers=teacher, json={"feedback": " Con làm đúng hết, giỏi lắm! "}).json()
    assert reviewed["submissions"][0]["feedback"] == "Con làm đúng hết, giỏi lắm!"
    item = client.get(child_hw, headers=parent).json()[0]
    assert (item["status"], item["feedback"]) == ("reviewed", "Con làm đúng hết, giỏi lắm!")
    assert client.put(submit, headers=parent, json={"answer": "sửa"}).status_code == 409
    assert client.delete(submit, headers=parent).status_code == 409
    assert client.get("/api/v1/homework", headers=teacher).json()[0]["id"] == hw["id"]
    assert client.get("/api/v1/homework", headers=other_teacher).json() == []

    # Rút bài khi chưa nhận xét; bé chưa nộp thì không nhận xét được
    hw2 = client.post(hw_url, headers=teacher, json={"title": "Bài 2"}).json()
    assert client.put(f"/api/v1/homework/{hw2['id']}/submissions/{child['id']}", headers=teacher,
                      json={"feedback": "x"}).status_code == 404
    client.put(f"{child_hw}/{hw2['id']}", headers=parent, json={"answer": "xong"})
    assert client.delete(f"{child_hw}/{hw2['id']}", headers=parent).status_code == 200
    assert [i["status"] for i in client.get(child_hw, headers=parent).json()] == ["todo", "reviewed"]

    assert client.delete(f"/api/v1/homework/{hw['id']}", headers=other_teacher).status_code == 404
    assert client.delete(f"/api/v1/homework/{hw['id']}", headers=teacher).status_code == 200
    assert [i["title"] for i in client.get(child_hw, headers=parent).json()] == ["Bài 2"]


def test_student_warning_stats_only_for_own_child(client, db, admin):
    admin_h, _ = admin
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")
    teacher = login_as(client, db, "giao_vien")
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Tôm", "grade": 1}).json()
    robot, robot_h = make_robot(client, admin_h)
    code = client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["pair_code"]
    client.post(f"/api/v1/students/{child['id']}/robot", headers=parent, json={"pair_code": code})
    for kind in ("TU_THE_CO", "TU_THE_CO", "TU_THE_VAI", "MAT_TAP_TRUNG"):
        client.post("/api/v1/sensor-event", headers=robot_h, json={"event_type": kind, "detail": "x"})

    stats = client.get(f"/api/v1/students/{child['id']}/stats", headers=parent).json()
    assert len(stats["days"]) == 7
    assert stats["totals"] == {"neck": 2, "shoulder": 1, "distance": 0, "attention": 1, "ai": 0}
    assert stats["days"][-1]["neck"] == 2  # hôm nay là ngày cuối
    assert client.get(f"/api/v1/students/{child['id']}/stats", headers=other_parent).status_code == 404
    assert client.get(f"/api/v1/students/{child['id']}/stats", headers=teacher).status_code == 404  # chưa vào lớp của GV
    assert client.get(f"/api/v1/students/{child['id']}/stats?days=60", headers=parent).status_code == 422


def test_class_overview_uses_real_data_in_scope(client, db, admin):
    admin_h, _ = admin
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")
    parent = login_as(client, db, "phu_huynh")
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "5A"}).json()
    other = client.post("/api/v1/classes", headers=other_teacher, json={"name": "5B"}).json()
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Cốm", "grade": 5}).json()
    client.post(f"/api/v1/students/{child['id']}/classes", headers=parent, json={"join_code": klass["join_code"]})
    robot, robot_h = make_robot(client, admin_h)
    code = client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["pair_code"]
    client.post(f"/api/v1/students/{child['id']}/robot", headers=parent, json={"pair_code": code})
    for kind in ("TU_THE_CO", "MAT_TAP_TRUNG", "MAT_TAP_TRUNG"):
        client.post("/api/v1/sensor-event", headers=robot_h, json={"event_type": kind, "detail": "x"})
    db.execute("INSERT INTO learning_events (occurred_at, event_kind, category_label, event_detail, duration_minutes, "
               "robot_id, student_id) VALUES (now(), 'GIAI_TOAN', 'Giải Toán', 'Hỏi: 2 + 3 bằng mấy? ➔ Đáp: Con đếm thử nhé', 5, %s, %s)",
               (robot["id"], child["id"]))
    hw = client.post(f"/api/v1/classes/{klass['id']}/homework", headers=teacher, json={"title": "Bài 1"}).json()
    client.post(f"/api/v1/classes/{klass['id']}/homework", headers=teacher, json={"title": "Bài 2"})
    client.put(f"/api/v1/students/{child['id']}/homework/{hw['id']}", headers=parent, json={"answer": "5"})

    data = client.get("/api/v1/overview", headers=teacher).json()
    [row] = data["students"]
    assert (row["nickname"], row["neck"], row["attention"], row["ai"], row["study_minutes"]) == ("Cốm", 1, 2, 1, 5)
    assert (row["homework_submitted"], row["homework_total"]) == (1, 2) and row["robot"]["id"] == robot["id"]
    assert len(data["daily"]) == 7 and data["daily"][-1]["attention"] == 2 and data["daily"][-1]["posture"] == 1
    assert data["top_questions"] == [{"text": "2 + 3 bằng mấy?", "count": 1}]
    assert client.get(f"/api/v1/overview?class_id={klass['id']}", headers=teacher).json()["students"][0]["id"] == child["id"]

    # Giáo viên khác: không thấy bé, không mở được lớp không phải của mình; phụ huynh không vào được
    assert client.get("/api/v1/overview", headers=other_teacher).json() == {"students": [], "daily": [], "top_questions": []}
    assert client.get(f"/api/v1/overview?class_id={klass['id']}", headers=other_teacher).status_code == 404
    assert client.get(f"/api/v1/overview?class_id={other['id']}", headers=other_teacher).json()["students"] == []
    assert client.get("/api/v1/overview", headers=parent).status_code == 403


def test_parent_sees_child_questions_from_robot(client, db, admin):
    admin_h, _ = admin
    parent, other_parent, teacher = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh"), login_as(client, db, "giao_vien")
    robot, robot_h = make_robot(client, admin_h)
    code = client.get(f"/api/v1/devices/{robot['id']}", headers=admin_h).json()["pair_code"]
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Bin", "grade": 2}).json()
    client.post(f"/api/v1/students/{child['id']}/robot", headers=parent, json={"pair_code": code})

    # Robot chụp trang vở, tự gọi AI rồi báo log (kèm token) -> gắn với bé
    log = {"mode": "DAY_HOC", "question": "Bài 3 làm sao ạ?", "answer": "Con thử đếm lại nhé.", "status": "ok"}
    assert client.post("/api/v1/llm-log", headers=robot_h, json=log).status_code == 200
    assert client.post("/llm-log", json={**log, "question": "Không token"}).status_code == 200  # không gắn ai
    items = client.get(f"/api/v1/students/{child['id']}/questions", headers=parent).json()
    assert [(q["source"], q["question"], q["answer"]) for q in items] == [("robot", "Bài 3 làm sao ạ?", "Con thử đếm lại nhé.")]
    assert client.get(f"/api/v1/students/{child['id']}/stats", headers=parent).json()["totals"]["ai"] == 1
    # Không phải phụ huynh của bé / giáo viên không dạy bé -> 404
    assert client.get(f"/api/v1/students/{child['id']}/questions", headers=other_parent).status_code == 404
    assert client.get(f"/api/v1/students/{child['id']}/questions", headers=teacher).status_code == 404
    assert client.get(f"/api/v1/students/{child['id']}/questions", headers=admin_h).status_code == 200
