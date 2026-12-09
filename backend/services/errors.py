class ServiceError(Exception):
    """Lỗi có thông báo hiển thị được cho người dùng."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class NotConfigured(ServiceError):
    def __init__(self, message: str):
        super().__init__("not_configured", message, 503)


class Cancelled(Exception):
    pass
