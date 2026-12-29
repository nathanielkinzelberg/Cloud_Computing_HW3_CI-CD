"""The scheduling job: fill the gym with users, run the requests in schedule.txt
and write the results to response.txt. Run from the repository root, against a
running app with an empty database.
"""

import json

import requests

REGISTER_URL = "http://localhost:5001"
TRAINER_URL = "http://localhost:5002"
SCHEDULE_URL = "http://localhost:5003"
ADMIN_KEY = "ytngh52@gb&&ubt8"

CUSTOMERS = ["Dana Levi", "Omer Cohen", "Maya Katz"]
TRAINERS = {
    "Noa Mizrahi": ["25/11/2026", "04/12/2026", "05/12/2026"],
    "Eitan Peretz": ["25/11/2026", "04/12/2026", "05/12/2026", "06/12/2026",
                     "07/12/2026", "08/12/2026"],
    "Tamar Biton": ["25/11/2026", "04/12/2026"],
}


def call(method, url, api_key=None, body=None):
    headers = {"X-Api-Key": api_key} if api_key else {}
    r = requests.request(method, url, headers=headers, json=body, timeout=30)
    print(method, url, r.status_code)       # shown in the job's log on GitHub
    return r


def register(name, role):
    r = call("POST", f"{REGISTER_URL}/register", body={"name": name, "role": role})
    r.raise_for_status()
    return r.json()


def sign_up_trainer(trainer, not_avail):
    body = {"name": trainer["name"], "user-id": trainer["user-id"], "not-avail": not_avail}
    call("POST", f"{TRAINER_URL}/trainers", trainer["API-key"], body).raise_for_status()


def run_exercise(entry):
    """entry: 'exercise: <name>'. Returns the line for response.txt."""
    name = entry.split(":", 1)[1].strip()
    r = call("POST", f"{SCHEDULE_URL}/exercises", ADMIN_KEY, {"name": name})
    # There is no code if the exercise was refused, e.g. unknown to API Ninjas
    code = r.json()["exercise-code"] if r.status_code == 201 else None
    return f"Executed {entry} and exercise-code = {code};"


def run_schedule(entry, customers):
    """entry: 'schedule: <JSON>'. A refused booking (422) is a normal outcome."""
    request = json.loads(entry.split(":", 1)[1])
    customer = customers[request["user-num"] - 1]
    body = {k: request[k] for k in ("date", "period") if k in request}
    call("POST", f"{SCHEDULE_URL}/schedule/{customer['user-id']}/{request['exercise-code']}",
         customer["API-key"], body)
    return f"Executed {entry};"


def main():
    # Line buffering: if something fails, the lines so far are in the file
    with open("response.txt", "w", buffering=1, encoding="utf-8") as out:
        def write(line):
            print(line, file=out)

        def write_get(label, url, api_key):
            write(f"Executed GET {label} {json.dumps(call('GET', url, api_key).json())};")

        customers = [register(name, "cust") for name in CUSTOMERS]
        trainers = [register(name, "trainer") for name in TRAINERS]
        for trainer, not_avail in zip(trainers, TRAINERS.values()):
            sign_up_trainer(trainer, not_avail)

        for i, user in enumerate(customers, 1):
            write(f"Cust-{i} user-id = {user['user-id']};")
        for i, user in enumerate(trainers, 1):
            write(f"Trainer-{i} user-id = {user['user-id']};")

        with open("schedule.txt", encoding="utf-8-sig") as f:
            entries = [line.strip().removesuffix(";").rstrip() for line in f if line.strip()]
        for entry in entries:
            if entry.startswith("exercise:"):
                write(run_exercise(entry))
            elif entry.startswith("schedule:"):
                write(run_schedule(entry, customers))
            else:
                print("Skipped unknown entry:", entry)

        write_get("/exercises output:", f"{SCHEDULE_URL}/exercises", customers[0]["API-key"])
        write_get("/schedule output:", f"{SCHEDULE_URL}/schedule", ADMIN_KEY)
        for trainer in trainers:
            path = f"/trainers/{trainer['user-id']}/appts"
            write_get(f"{path}:", f"{TRAINER_URL}{path}", trainer["API-key"])


if __name__ == "__main__":
    main()
