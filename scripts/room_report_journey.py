import json
import os
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(bob, alice, until, server):
    room = bob.selected()
    session = bob.session()["session"]

    def reports():
        return json.loads(subprocess.check_output([
            "docker", "exec", os.environ["CHATRIX_TEST_CONTAINER"], "python", "-c",
            "import json,sqlite3; print(json.dumps(sqlite3.connect('/data/homeserver.db').execute("
            "'SELECT room_id,user_id,reason FROM room_reports ORDER BY id').fetchall()))",
        ]))

    def membership():
        path = "/rooms/" + quote(room, safe="") + "/state/m.room.member/" + quote(session["user_id"], safe="")
        req = Request(server + "/_matrix/client/v3" + path, headers={
            "Authorization": "Bearer " + alice.session()["session"]["access_token"]})
        with urlopen(req) as response:
            return json.load(response)["membership"]

    bob.type_message("DraftFern")
    bob.press_button("Room info: Encrypted workshop")
    bob.press_button("Report room")
    bob.see("incident", left=800)
    bob.click("Reason", left=800)
    bob.xdo("type", "Cancelled reason")
    bob.press_button("Leave room: off")
    bob.press_button("Cancel report")
    assert reports() == [] and membership() == "join"

    bob.press_button("Report room")
    bob.click("Reason", left=800)
    bob.xdo("type", "Misleading invitations")
    bob.press_button("Send report")
    bob.press_button("Done")
    assert reports() == [[room, session["user_id"], "Misleading invitations"]] and membership() == "join"
    bob.see("DraftFern", left=440)
    print("PASS: cancelling sent no report. A joined member reported the room and stayed in it. Synapse stored the room ID, sender and reason; the draft stayed open.", flush=True)

    bob.press_button("Report room")
    bob.click("Reason", left=800)
    bob.xdo("type", "Invitations continued")
    bob.press_button("Leave room: off")
    bob.press_button("Send report")
    until("leave confirmation after posting the report", lambda: "Confirm leave room" in json.loads(bob.accessible_controls()))
    assert len(reports()) == 2 and reports()[1] == [room, session["user_id"], "Invitations continued"]
    assert membership() == "join"
    bob.press_button("Confirm leave room")
    until("peer sees reporter leave", lambda: membership() == "leave")
    print("PASS: selecting Leave room opened a separate confirmation after Synapse accepted the report. The member left only after confirming.", flush=True)
