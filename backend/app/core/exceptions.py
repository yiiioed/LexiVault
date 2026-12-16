from fastapi.responses import JSONResponse


class StoreError(Exception):
    def __init__(self, message, status=400, **details):
        self.message, self.status, self.details = message, status, details
        super().__init__(message)


def register_errors(app):
    @app.exception_handler(StoreError)
    async def store_error(request, error):
        return JSONResponse({"message": error.message, **error.details}, status_code=error.status)
