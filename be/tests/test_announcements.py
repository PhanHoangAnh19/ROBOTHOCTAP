# Tầng kiểm thử: thông báo. Giáo viên gửi cho lớp mình -> chỉ phụ huynh có con trong lớp nhận;
# admin gửi cho tất cả / theo vai trò; phụ huynh chỉ đọc; số chưa đọc giảm khi đánh dấu đã đọc.
import secrets

from tests.test_auth_family import login_as

URL = "/api/v1/announcements"
# Database thật có thể đã có thông báo gửi "tất cả phụ huynh" / "tất cả giáo viên": chỉ xét tin do test tạo (có TAG).
TAG = " #" + secrets.token_hex(3)


def titles(client, headers):
    return [a["title"].removesuffix(TAG) for a in client.get(URL, headers=headers).json() if a["title"].endswith(TAG)]


def unread(client, headers):
    return sum(1 for a in client.get(URL, headers=headers).json() if a["title"].endswith(TAG) and not a["is_read"])


def test_announcements_scope_read_state_and_permissions(client, db, admin):
    admin_h, _ = admin
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")

    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "3A"}).json()
    other_class = client.post("/api/v1/classes", headers=other_teacher, json={"name": "3B"}).json()
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Bin", "grade": 3}).json()
    client.post(f"/api/v1/students/{child['id']}/classes", headers=parent, json={"join_code": klass["join_code"]})

    # Giáo viên gửi cho lớp mình; không gửi được cho lớp khác (404) hay cho toàn trường (403); phụ huynh không gửi được
    note = {"category": "nghi_hoc", "audience": "lop", "class_id": klass["id"], "title": " Nghỉ học thứ 6" + TAG + " ", "body": "Trường họp"}
    sent = client.post(URL, headers=teacher, json=note)
    assert sent.status_code == 200, sent.text
    assert sent.json()["title"] == "Nghỉ học thứ 6" + TAG and sent.json()["class_name"] == "3A" and sent.json()["mine"]
    assert client.post(URL, headers=teacher, json={**note, "class_id": other_class["id"]}).status_code == 404
    assert client.post(URL, headers=teacher, json={**note, "audience": "tat_ca", "class_id": None}).status_code == 403
    assert client.post(URL, headers=parent, json=note).status_code == 403
    # Chỉ chữ: không nhận ảnh, không nhận loại lạ / trường lạ
    assert client.post(URL, headers=teacher, json={**note, "body": "data:image/png;base64,AAAA"}).status_code == 422
    assert client.post(URL, headers=teacher, json={**note, "category": "xyz"}).status_code == 422
    assert client.post(URL, headers=teacher, json={**note, "image": "x"}).status_code == 422

    # Admin gửi cho riêng phụ huynh và cho tất cả
    assert client.post(URL, headers=admin_h, json={"category": "khac", "audience": "phu_huynh", "title": "Họp phụ huynh" + TAG}).status_code == 200
    assert client.post(URL, headers=admin_h, json={"category": "hoc_online", "audience": "tat_ca", "title": "Học online" + TAG}).status_code == 200

    # Phạm vi nhận
    assert titles(client, parent) == ["Học online", "Họp phụ huynh", "Nghỉ học thứ 6"]
    assert titles(client, other_parent) == ["Học online", "Họp phụ huynh"]
    assert titles(client, teacher) == ["Học online", "Nghỉ học thứ 6"]
    assert titles(client, other_teacher) == ["Học online"]
    assert {"Học online", "Họp phụ huynh", "Nghỉ học thứ 6"} <= set(titles(client, admin_h))

    # Chưa đọc: không tính thông báo của chính mình; đánh dấu đã đọc -> 0
    assert unread(client, parent) == 3 and unread(client, teacher) == 1
    assert client.get(URL + "/unread-count", headers=parent).json()["unread"] >= 3
    assert client.post(URL + "/read", headers=parent).json() == {"unread": 0}
    assert client.get(URL + "/unread-count", headers=parent).json()["unread"] == 0
    assert unread(client, parent) == 0 and all(a["is_read"] for a in client.get(URL, headers=parent).json())
    assert unread(client, other_parent) == 2

    # Xóa: người gửi hoặc admin; giáo viên khác / phụ huynh không xóa được
    ann_id = sent.json()["id"]
    assert client.delete(f"{URL}/{ann_id}", headers=other_teacher).status_code == 404
    assert client.delete(f"{URL}/{ann_id}", headers=parent).status_code == 404
    assert client.delete(f"{URL}/{ann_id}", headers=teacher).status_code == 200
    assert "Nghỉ học thứ 6" not in titles(client, parent)


def test_parent_sends_absence_request_teacher_replies(client, db, admin):
    admin_h, _ = admin
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "2A"}).json()
    other_class = client.post("/api/v1/classes", headers=other_teacher, json={"name": "2B"}).json()
    child = client.post("/api/v1/students", headers=parent, json={"nickname": "Bin", "grade": 2}).json()
    stranger = client.post("/api/v1/students", headers=other_parent, json={"nickname": "Na", "grade": 2}).json()
    client.post(f"/api/v1/students/{child['id']}/classes", headers=parent, json={"join_code": klass["join_code"]})
    client.post(f"/api/v1/students/{stranger['id']}/classes", headers=other_parent, json={"join_code": klass["join_code"]})

    msg = {"category": "xin_nghi", "audience": "giao_vien_lop", "class_id": klass["id"], "student_id": child["id"],
           "absent_date": "2026-12-19", "title": "Xin nghỉ học cho bé Bin" + TAG, "body": "Con bị sốt."}
    # Phải đúng con của mình, con phải ở trong lớp đó; xin nghỉ phải có ngày; không gửi được cho cả lớp
    assert client.post(URL, headers=parent, json={**msg, "student_id": stranger["id"]}).status_code == 404
    assert client.post(URL, headers=parent, json={**msg, "class_id": other_class["id"]}).status_code == 404
    assert client.post(URL, headers=parent, json={**msg, "absent_date": None}).status_code == 400
    assert client.post(URL, headers=parent, json={**msg, "category": "nghi_hoc"}).status_code == 400
    assert client.post(URL, headers=parent, json={**msg, "body": "data:image/jpeg;base64,AAAA"}).status_code == 422
    # Giáo viên / admin không gửi đơn xin nghỉ
    assert client.post(URL, headers=teacher, json=msg).status_code == 400
    sent = client.post(URL, headers=parent, json=msg)
    assert sent.status_code == 200, sent.text
    data = sent.json()
    assert data["student_nickname"] == "Bin" and data["absent_date"] == "2026-12-19" and data["mine"] and not data["can_reply"]

    # Chỉ giáo viên của lớp thấy; phụ huynh khác cùng lớp không thấy
    assert titles(client, teacher) == ["Xin nghỉ học cho bé Bin"] and unread(client, teacher) == 1
    assert client.get(URL, headers=teacher).json()[0]["can_reply"]
    assert titles(client, other_teacher) == [] and titles(client, other_parent) == []
    assert "Xin nghỉ học cho bé Bin" in titles(client, admin_h)
    assert unread(client, parent) == 0

    # Trả lời: chỉ giáo viên của lớp; phụ huynh thấy câu trả lời và tin hiện chưa đọc lại
    path = f"{URL}/{data['id']}/reply"
    assert client.put(path, headers=other_teacher, json={"reply": "x"}).status_code == 404
    assert client.put(path, headers=parent, json={"reply": "x"}).status_code == 403
    replied = client.put(path, headers=teacher, json={"reply": " Cô đã nhận, chúc con mau khỏe. "})
    assert replied.status_code == 200 and replied.json()["reply"] == "Cô đã nhận, chúc con mau khỏe."
    assert unread(client, parent) == 1
    mine = client.get(URL, headers=parent).json()[0]
    assert mine["reply"] == "Cô đã nhận, chúc con mau khỏe." and not mine["is_read"]
    client.post(URL + "/read", headers=parent)
    assert unread(client, parent) == 0

    # Phụ huynh rút (xóa) tin của mình
    assert client.delete(f"{URL}/{data['id']}", headers=other_parent).status_code == 404
    assert client.delete(f"{URL}/{data['id']}", headers=parent).status_code == 200
    assert titles(client, teacher) == []


def test_new_accounts_do_not_get_old_announcements(client, db, admin):
    admin_h, _ = admin
    old_parent = login_as(client, db, "phu_huynh")
    assert client.post(URL, headers=admin_h, json={"category": "khac", "audience": "tat_ca", "title": "Cũ" + TAG}).status_code == 200
    # Test chạy trong một giao dịch nên mọi giờ tạo trùng nhau: lùi giờ thông báo cho giống "gửi từ hôm qua"
    db.execute("UPDATE announcements SET created_at = created_at - interval '1 day' WHERE title = %s", ("Cũ" + TAG,))
    old_id = client.get("/api/v1/auth/me", headers=old_parent).json()["id"]
    db.execute("UPDATE admin_accounts SET created_at = created_at - interval '2 day' WHERE account_id = %s", (old_id,))
    # Tài khoản tạo SAU thông báo: không nhận thông báo cũ; tài khoản có trước vẫn nhận
    new_parent, new_teacher = login_as(client, db, "phu_huynh"), login_as(client, db, "giao_vien")
    assert "Cũ" in titles(client, old_parent)
    assert "Cũ" not in titles(client, new_parent) and "Cũ" not in titles(client, new_teacher)
    assert unread(client, new_parent) == 0
    # Thông báo gửi sau khi tạo tài khoản thì nhận bình thường
    client.post(URL, headers=admin_h, json={"category": "khac", "audience": "tat_ca", "title": "Mới" + TAG})
    assert titles(client, new_parent) == ["Mới"] and titles(client, old_parent)[:2] == ["Mới", "Cũ"]


def test_teacher_sends_private_announcement_to_one_child_parent(client, db, admin):
    admin_h, _ = admin
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "1A"}).json()
    bin_ = client.post("/api/v1/students", headers=parent, json={"nickname": "Bin", "grade": 1}).json()
    na = client.post("/api/v1/students", headers=other_parent, json={"nickname": "Na", "grade": 1}).json()
    for h, c in ((parent, bin_), (other_parent, na)):
        client.post(f"/api/v1/students/{c['id']}/classes", headers=h, json={"join_code": klass["join_code"]})

    note = {"category": "khac", "audience": "rieng", "student_id": bin_["id"], "title": "Riêng Bin" + TAG, "body": "Con quên áo."}
    assert client.post(URL, headers=teacher, json={**note, "student_id": None}).status_code == 400
    assert client.post(URL, headers=other_teacher, json=note).status_code == 404  # bé không ở lớp mình
    assert client.post(URL, headers=parent, json=note).status_code == 403
    sent = client.post(URL, headers=teacher, json=note)
    assert sent.status_code == 200, sent.text
    assert sent.json()["student_nickname"] == "Bin" and sent.json()["audience"] == "rieng"
    assert titles(client, parent) == ["Riêng Bin"] and titles(client, other_parent) == []
    assert titles(client, other_teacher) == [] and "Riêng Bin" in titles(client, teacher)
    # Admin gửi riêng cho bé bất kỳ
    assert client.post(URL, headers=admin_h, json={**note, "student_id": na["id"], "title": "Riêng Na" + TAG}).status_code == 200
    assert titles(client, other_parent) == ["Riêng Na"]
