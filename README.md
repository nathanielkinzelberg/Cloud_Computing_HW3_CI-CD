# HW3 — CI/CD for the Gym Scheduling App

GitHub Actions pipeline that builds, tests and runs the gym scheduling app: three Flask services and two MongoDB instances.

| Service | Host port | Database |
|---------|-----------|----------|
| register | 5001 | mongo-registry |
| trainer | 5002 | mongo-registry |
| schedule | 5003 | mongo-exercises |

## Running

```bash
cp .env.example .env
# Add your API Ninjas key to .env

docker compose up --build
```

## Testing

Needs a clean database (`docker compose down -v` deletes existing data):

```bash
docker compose down -v
docker compose up -d --build
pytest -v tests/assn3_tests.py
```

The `tests/test_phase*.py` files check each part of the project and are only run locally. They start the containers themselves, and they also delete existing data.

## Pipeline

`.github/workflows/assignment3.yml` runs on every push: `build` → `test` → `scheduling`.
It needs a repository secret named `API_NINJAS_KEY`.

`scripts/log.sh` prints the lines of the `log.txt` output file. `scripts/start_app.sh` starts the containers and waits until they are usable. `scripts/scheduling.py` runs the requests in `schedule.txt` and writes `response.txt`.
