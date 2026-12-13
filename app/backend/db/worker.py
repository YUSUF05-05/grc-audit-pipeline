"""Handle database requests through the generic computation interface."""

from model.src.stream import JSONValue, Request

from .database import Database


class DatabaseWorker:
    def __init__(self, database: Database) -> None:
        self._database = database

    def input(self, request: Request, payload: JSONValue) -> tuple[Request, JSONValue]:
        return request, payload

    def process(self, prepared_input: tuple[Request, JSONValue], rules: None = None) -> JSONValue:
        request, payload = prepared_input
        match request.operation:
            case "save_progress":
                self._database.save_progress(request.job_id, payload)
            case "save_result":
                self._database.save_result(request.job_id, payload)
            case "get_status":
                return self._database.get_status(request.job_id)
            case "get_result":
                return self._database.get_result(request.job_id)
            case _:
                raise ValueError(f"Unknown database operation {request.operation!r}.")
        return None

    def output(self, result: JSONValue) -> JSONValue:
        return result
