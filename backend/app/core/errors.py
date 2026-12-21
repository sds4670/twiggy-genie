class ServiceError(Exception):
    """Business-rule failure. Same shape is returned by REST and MCP."""

    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(f"{code}: {message}")
