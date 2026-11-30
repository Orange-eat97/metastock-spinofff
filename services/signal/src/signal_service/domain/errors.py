class ServiceError(Exception):
    def __init__(self, code, message, status=422, details=None):
        super().__init__(message)
        self.status=status
        self.body={"code":code,"message":message,"details":details or {}}
