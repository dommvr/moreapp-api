import os, time, json, sqlite3
from dotenv import load_dotenv
import requests
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

load_dotenv()

BASE = "https://api.moreapp.com/api/v1.0"
API_KEY = os.environ["API_KEY"]
WARSAW = ZoneInfo("Europe/Warsaw")


def epoch_ms_now():
    return int(time.time() * 1000)


def init_db():
    con = sqlite3.connect("sync.db")
    con.execute("""CREATE TABLE IF NOT EXISTS state(
        form_id TEXT PRIMARY KEY,
        last_pull_ms INTEGER NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS seen(
        submission_id TEXT PRIMARY KEY
    )""")
    con.commit()
    return con


def get_last_pull_ms(con, form_id: str) -> int:
    row = con.execute("SELECT last_pull_ms FROM state WHERE form_id=?", (form_id,)).fetchone()
    if not row:
        # first run: choose how far back you want
        return epoch_ms_now() - 7 * 24 * 3600 * 1000
    return int(row[0])


def set_last_pull_ms(con, form_id: str, ms: int):
    con.execute("""INSERT INTO state(form_id,last_pull_ms) VALUES(?,?)
                   ON CONFLICT(form_id) DO UPDATE SET last_pull_ms=excluded.last_pull_ms""",
                (form_id, ms))
    con.commit()


def mark_seen(con, submission_id: str) -> bool:
    # returns True if newly inserted, False if already seen
    try:
        con.execute("INSERT INTO seen(submission_id) VALUES(?)", (submission_id,))
        con.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def list_submissions(customer_id: int, form_id: str, page: int, start_ms: int):
    url = f"{BASE}/customers/{customer_id}/forms/{form_id}/submissions/filter/{page}"
    body = {
        "pageSize": 500,
        "sort": [{"key": "info.date", "direction": 1}],
        "query": [{
            "path": "info.date",
            "type": "date",
            "value": {"start": start_ms}
        }]
    }
    r = requests.post(url, headers={"X-Api-Key": API_KEY}, json=body, timeout=60)
    r.raise_for_status()
    return r.json()


def get_submission(customer_id: int, submission_id: str):
    url = f"{BASE}/customers/{customer_id}/submissions/{submission_id}"
    r = requests.get(url, headers={"X-Api-Key": API_KEY}, timeout=60)
    r.raise_for_status()
    return r.json()


def epoch_ms_to_warsaw(epoch_ms: int) -> tuple[datetime, datetime]:
    """
    Convert epoch milliseconds to aware datetimes in UTC and Europe/Warsaw.
    """
    # epoch_ms is milliseconds since 1970-01-01T00:00:00Z
    utc_dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
    warsaw_dt = utc_dt.astimezone(WARSAW)
    return warsaw_dt.isoformat()


def run_pull(customer_id: int, form_id: str, use_get_single: bool = False):
    con = init_db()
    last_pull = get_last_pull_ms(con, form_id)

    # small safety overlap so you don’t miss delayed writes
    start_ms = max(0, last_pull - 5 * 60 * 1000)

    page = 0
    newest_seen_ms = last_pull

    while True:
        payload = list_submissions(customer_id, form_id, page, start_ms)
        elements = payload.get("elements", [])
        if not elements:
            break

        for item in elements:
            sid = item["id"]
            # list endpoint should include info.date; if not, fall back to get_single
            date_str = item.get("info", {}).get("date")  # often ISO string
            # If you need epoch-ms ordering reliably, parse ISO -> epoch here.

            if not mark_seen(con, sid):
                continue  # already processed

            full = get_submission(customer_id, sid) if use_get_single else item

            # Extract what you want:
            info = full.get("info", {})
            submitted_at = info.get("date")
            user_id = info.get("userId")

            data = full.get("data", {})
            tryb_pracy = data.get("trybPracy")

            out_data = dict()
            out_data["user"] = user_id
            out_data["time"] = epoch_ms_to_warsaw(submitted_at)
            out_data["tryb_pracy"] = tryb_pracy

            print(out_data)
            #print(sid, submitted_at, user_id)
            print(json.dumps(item["data"], indent=2, ensure_ascii=False)[:4000])
            #print(tryb_pracy)

            # Update newest_seen_ms if you parse submitted_at to ms

        page += 1

    set_last_pull_ms(con, form_id, epoch_ms_now())
    con.close()


if __name__ == "__main__":
    run_pull(customer_id=208919, form_id="6992049934d8ca7b74e87c79")