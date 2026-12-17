# Tầng kiểm thử: bầu chọn ban cán sự lớp. Giáo viên tạo / thêm / xóa chức danh / đóng / mở lại;
# phụ huynh bỏ phiếu thay con (đổi được, chỉ khi còn mở, chỉ bé trong lớp); phiếu kín; admin chỉ xem.
from tests.test_auth_family import login_as


def setup_class(client, db):
    teacher, other_teacher = login_as(client, db, "giao_vien"), login_as(client, db, "giao_vien")
    parent, other_parent = login_as(client, db, "phu_huynh"), login_as(client, db, "phu_huynh")
    klass = client.post("/api/v1/classes", headers=teacher, json={"name": "4A"}).json()
    kids = {}
    for headers, name in ((parent, "Bin"), (parent, "Na"), (other_parent, "Tý")):
        kid = client.post("/api/v1/students", headers=headers, json={"nickname": name, "grade": 4}).json()
        client.post(f"/api/v1/students/{kid['id']}/classes", headers=headers, json={"join_code": klass["join_code"]})
        kids[name] = kid["id"]
    return teacher, other_teacher, parent, other_parent, klass, kids


def test_teacher_manages_election_and_positions(client, db, admin):
    admin_h, _ = admin
    teacher, other_teacher, parent, _, klass, kids = setup_class(client, db)
    url = f"/api/v1/classes/{klass['id']}/elections"

    created = client.post(url, headers=teacher, json={})
    assert created.status_code == 200, created.text
    e = created.json()
    assert e["title"] == "Bầu ban cán sự lớp" and e["status"] == "open"
    assert [p["name"] for p in e["positions"]] == ["Lớp trưởng", "Lớp phó học tập", "Lớp phó văn thể mỹ"]
    assert {c["nickname"] for c in e["candidates"]} == {"Bin", "Na", "Tý"} and e["voter_count"] == 3

    custom = client.post(url, headers=teacher, json={"title": " Bầu tổ trưởng ", "positions": ["Tổ trưởng", " tổ  trưởng", "Tổ phó"]}).json()
    assert custom["title"] == "Bầu tổ trưởng" and [p["name"] for p in custom["positions"]] == ["Tổ trưởng", "Tổ phó"]

    # Chỉ giáo viên của lớp quản lý; admin chỉ xem; phụ huynh không xem danh sách của lớp
    assert client.post(url, headers=other_teacher, json={}).status_code == 404
    assert client.post(url, headers=admin_h, json={}).status_code == 403
    assert client.post(url, headers=parent, json={}).status_code == 403
    assert len(client.get(url, headers=admin_h).json()) == 2
    assert client.get(url, headers=other_teacher).status_code == 404
    assert client.get(url, headers=parent).status_code == 403

    # Thêm / xóa chức danh; không trùng tên, giữ ít nhất 1
    eid = e["id"]
    added = client.post(f"/api/v1/elections/{eid}/positions", headers=teacher, json={"name": "Sao đỏ"})
    assert added.status_code == 200 and added.json()["positions"][-1]["name"] == "Sao đỏ"
    assert client.post(f"/api/v1/elections/{eid}/positions", headers=teacher, json={"name": "sao đỏ"}).status_code == 409
    assert client.post(f"/api/v1/elections/{eid}/positions", headers=other_teacher, json={"name": "X"}).status_code == 404
    assert client.post(f"/api/v1/elections/{eid}/positions", headers=teacher, json={"name": "data:image/png;base64,AAAA"}).status_code == 422
    pid = added.json()["positions"][-1]["id"]
    assert len(client.delete(f"/api/v1/elections/{eid}/positions/{pid}", headers=teacher).json()["positions"]) == 3
    assert client.delete(f"/api/v1/elections/{custom['id']}/positions/{pid}", headers=teacher).status_code == 404
    only = custom["positions"]
    client.delete(f"/api/v1/elections/{custom['id']}/positions/{only[1]['id']}", headers=teacher)
    assert client.delete(f"/api/v1/elections/{custom['id']}/positions/{only[0]['id']}", headers=teacher).status_code == 400

    # Xóa cuộc bầu chọn
    assert client.delete(f"/api/v1/elections/{custom['id']}", headers=other_teacher).status_code == 404
    assert client.delete(f"/api/v1/elections/{custom['id']}", headers=teacher).status_code == 200
    assert [x["id"] for x in client.get(url, headers=teacher).json()] == [eid]


def test_parents_vote_secretly_and_see_results_after_close(client, db):
    teacher, _, parent, other_parent, klass, kids = setup_class(client, db)
    e = client.post(f"/api/v1/classes/{klass['id']}/elections", headers=teacher, json={"positions": ["Lớp trưởng", "Lớp phó"]}).json()
    leader, deputy = (p["id"] for p in e["positions"])
    vote_url = lambda sid: f"/api/v1/students/{sid}/elections/{e['id']}/votes"

    # Phụ huynh thấy cuộc bầu chọn của lớp con; khi còn mở thì chưa thấy kết quả
    # Tạo cuộc bầu chọn -> phụ huynh trong lớp nhận thông báo
    notes = [a for a in client.get("/api/v1/announcements", headers=parent).json() if a["class_id"] == klass["id"]]
    assert notes and notes[0]["title"] == "Lớp 4A: Bầu ban cán sự lớp" and "Lớp trưởng, Lớp phó" in notes[0]["body"]
    mine = client.get(f"/api/v1/students/{kids['Bin']}/elections", headers=parent).json()
    assert [x["id"] for x in mine] == [e["id"]] and all(p["results"] is None for p in mine[0]["positions"])

    # Bỏ phiếu, đổi phiếu; mỗi bé một phiếu cho mỗi chức danh
    r = client.put(vote_url(kids["Bin"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Na"]})
    assert r.status_code == 200, r.text and r.json()["positions"][0]["my_vote"] == kids["Na"]
    r = client.put(vote_url(kids["Bin"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Tý"]})
    assert r.json()["positions"][0]["my_vote"] == kids["Tý"] and r.json()["positions"][0]["results"] is None
    client.put(vote_url(kids["Na"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Tý"]})
    client.put(vote_url(kids["Tý"]), headers=other_parent, json={"position_id": leader, "candidate_id": kids["Bin"]})
    client.put(vote_url(kids["Tý"]), headers=other_parent, json={"position_id": deputy, "candidate_id": kids["Na"]})
    # Bỏ chọn
    client.put(vote_url(kids["Tý"]), headers=other_parent, json={"position_id": deputy, "candidate_id": None})

    # Không bầu thay con người khác, không bầu cho bé ngoài lớp, không dùng chức danh của cuộc khác
    assert client.put(vote_url(kids["Tý"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Bin"]}).status_code == 404
    outsider = client.post("/api/v1/students", headers=parent, json={"nickname": "Ngoài", "grade": 4}).json()
    assert client.put(vote_url(kids["Bin"]), headers=parent, json={"position_id": leader, "candidate_id": outsider["id"]}).status_code == 404
    assert client.put(vote_url(outsider["id"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Bin"]}).status_code == 404
    assert client.put(vote_url(kids["Bin"]), headers=teacher, json={"position_id": leader, "candidate_id": kids["Bin"]}).status_code == 403
    assert client.get(f"/api/v1/students/{kids['Tý']}/elections", headers=parent).status_code == 404

    # Giáo viên thấy số phiếu, không thấy ai bầu ai
    staff = client.get(f"/api/v1/classes/{klass['id']}/elections", headers=teacher).json()[0]
    assert staff["voted_count"] == 3
    res = {c["nickname"]: c["votes"] for c in staff["positions"][0]["results"]}
    assert res == {"Tý": 2, "Bin": 1, "Na": 0} and staff["positions"][0]["results"][0]["nickname"] == "Tý"
    assert all(p["my_vote"] is None for p in staff["positions"])
    assert all(set(c) == {"id", "nickname", "votes"} for p in staff["positions"] for c in p["results"])

    # Đóng: không bầu nữa, phụ huynh thấy kết quả; mở lại thì bầu tiếp được
    closed = client.post(f"/api/v1/elections/{e['id']}/close", headers=teacher).json()
    assert closed["status"] == "closed" and closed["closed_at"]
    assert client.put(vote_url(kids["Bin"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Na"]}).status_code == 409
    seen = client.get(f"/api/v1/students/{kids['Na']}/elections", headers=parent).json()[0]
    assert seen["positions"][0]["results"][0] == {"id": kids["Tý"], "nickname": "Tý", "votes": 2}
    assert seen["positions"][0]["my_vote"] == kids["Tý"]
    assert client.post(f"/api/v1/elections/{e['id']}/reopen", headers=teacher).json()["status"] == "open"
    assert client.put(vote_url(kids["Bin"]), headers=parent, json={"position_id": leader, "candidate_id": kids["Na"]}).status_code == 200

    # Bé rời lớp: phiếu của bé và phiếu bầu cho bé không còn được tính
    client.delete(f"/api/v1/students/{kids['Tý']}/classes/{klass['id']}", headers=other_parent)
    after = client.get(f"/api/v1/classes/{klass['id']}/elections", headers=teacher).json()[0]
    # Na từng bầu cho Tý -> phiếu đó không tính, chỉ còn Bin đã bầu
    assert after["voter_count"] == 2 and after["voted_count"] == 1
    assert {c["nickname"]: c["votes"] for c in after["positions"][0]["results"]} == {"Na": 1, "Bin": 0}
