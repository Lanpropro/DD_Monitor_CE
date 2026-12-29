"""One anonymous standard JSON POST, identical to the third check in V1."""
from follow_probe import main


if __name__ == "__main__":
    raise SystemExit(main(json_only=True))
