"""Start AuditFlow with python -m app."""

from multiprocessing import set_start_method

from .main import main


if __name__ == "__main__":
    set_start_method("spawn")
    main()
