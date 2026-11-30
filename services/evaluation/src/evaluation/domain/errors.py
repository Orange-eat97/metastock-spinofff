class ServiceError(Exception):
    def __init__(self, code, message, http_status=422, details=None):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status
        self.details = details or {}

    def as_dict(self):
        return dict(code=self.code, message=self.message, details=self.details)
